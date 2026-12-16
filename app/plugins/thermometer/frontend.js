// 情绪温度计 · 前端入口（projects/panel-v2，import 期零 DOM 副作用）
import { injectStyle } from './frontend/css.js';
import {
  EMOTION_WINDOW, num, pctRank, burstRate, splitSegments, decide, bandOf,
  heroZoneOf, buildGaugeGeometry, buildDimRulerModel, buildPrevComparisonModel,
  normDate8, fmtSignedPct, resolveLiveState, el,
} from './frontend/helpers.js';
import { extractZtLiveProgress, resolveBurstState } from './frontend/live_panels.js';
import { renderThermometer } from './frontend/sections.js';

export {
  num, pctRank, burstRate, splitSegments, decide, bandOf,
  heroZoneOf, buildGaugeGeometry, buildDimRulerModel, buildPrevComparisonModel,
  normDate8, fmtSignedPct, resolveLiveState, extractZtLiveProgress, resolveBurstState,
  snapshotSignature, buildGuideModel,
};

const LIVE_POLL_MS = 60000, SYNC_POLL_MS = 1500, SYNC_TIMEOUT_MS = 30000;
let activeCleanup = null;

function snapshotSignature(meta) {
  const files = (meta && meta.snapshots && meta.snapshots.files) || {};
  return ['index_880008', 'margin_market', 'dragon_market'].map((k) => { const f = files[k] || {}; return `${k}:${f.exists ? '1' : '0'}:${String(f.mtime || 0)}`; }).join('|');
}

function buildGuideModel(meta, dims, today) {
  const missingSnaps = (meta && meta.snapshots && Array.isArray(meta.snapshots.missing)) ? meta.snapshots.missing : [];
  const snapLabels = missingSnaps.map((x) => x && (x.label || x.file || x.key)).filter(Boolean);
  const rows = dims && num(dims.sentiment_rows), shortHistory = !today || (rows !== null && rows < 20);
  if (!shortHistory && !snapLabels.length) return null;
  const parts = [];
  if (snapLabels.length) parts.push(`缺少温度计轻快照（${snapLabels.join('、')}），点「补齐轻快照」约 1–4 秒自动联网补齐。`);
  if (shortHistory) parts.push(`${rows !== null ? `当前仅 ${rows} 日样本` : '当前缺少全市场历史日线'}，完整 250 日分位请在引导页 /setup 执行「19 步联网初始化」或在右下角托盘执行「立即执行盘后日更」。`);
  return { title: snapLabels.length ? '轻快照待补齐' : '历史样本不足', message: parts.join(' '), canSync: Boolean((meta && meta.refresh_script) || snapLabels.length), missingSnaps: snapLabels, shortHistory };
}

function emitToast(text) {
  if (typeof document === 'undefined') return;
  const CE = (typeof window !== 'undefined' && typeof window.CustomEvent === 'function') ? window.CustomEvent : (typeof CustomEvent === 'function' ? CustomEvent : null);
  if (CE) try { document.dispatchEvent(new CE('panel:toast', { detail: { text } })); } catch (_) {}
}

export default {
  cards: [{
    id: 'thermometer.main', title: '情绪温度计', slot: 'main', order: 74,
    async mount(host, ctx) {
      if (this._thm && typeof this._thm.dispose === 'function') { this._thm.dispose(); this._thm = null; }
      injectStyle();
      const root = el('div', 'thm-root notranslate');
      root.setAttribute('translate', 'no');
      host.append(root);

      const bar = el('div', 'thm-bar'), stamp = el('span', 'thm-bar-stamp', '读数读取中…'), hint = el('span', null, '只读接口 · 不重算分数');
      const btn = Object.assign(el('button', 'thm-btn', '刷新'), { type: 'button' });
      const syncBtn = Object.assign(el('button', 'thm-btn is-ghost', '补齐轻快照'), { type: 'button', title: '联网补齐 880008 日线、全市场两融与龙虎榜轻快照（约 1–4 秒，不重拉全 A K 线）' });
      bar.append(stamp, hint, el('span', 'thm-grow'), btn, syncBtn);
      root.append(bar);

      let hasPainted = false, loadSeq = 0, alive = true, inFlight = false;
      let pollTimer = null, snapPollTimer = null, syncBusy = false, latestMeta = null;
      const clearPoll = () => { if (pollTimer !== null) { clearInterval(pollTimer); pollTimer = null; } };
      const clearSync = () => { if (snapPollTimer !== null) { clearInterval(snapPollTimer); snapPollTimer = null; } };
      const setSyncState = (busy, text) => { syncBusy = busy; syncBtn.disabled = busy; syncBtn.textContent = text || (busy ? '补齐中…' : '补齐轻快照'); };

      function mountGuideBar(guide) {
        root.querySelector('.thm-guide-bar')?.remove();
        if (!guide) return;
        const box = el('div', 'thm-guide-bar'), txt = el('div', 'thm-guide-text');
        txt.append(el('b', null, guide.title + '：'), document.createTextNode(guide.message));
        box.append(txt);
        if (guide.canSync) {
          const qb = Object.assign(el('button', 'thm-btn is-ghost', syncBusy ? '补齐中…' : '立即补齐轻快照'), { type: 'button', disabled: syncBusy });
          qb.addEventListener('click', triggerSyncSnapshots); box.append(qb);
        }
        bar.insertAdjacentElement('afterend', box);
      }

      async function triggerSyncSnapshots() {
        if (!alive || syncBusy) return;
        const scriptKey = (latestMeta && latestMeta.refresh_script) || 'thermometer_refresh', baseSig = snapshotSignature(latestMeta), startedAt = Date.now();
        setSyncState(true, '补齐中…'); hint.textContent = '正在联网补齐温度计轻快照…';
        let r = null;
        try { r = await ctx.api.post('/api/shell/run-script', { name: scriptKey }); }
        catch (err) { setSyncState(false, '补齐轻快照'); hint.textContent = '只读接口 · 不重算分数'; return emitToast('轻快照补齐不可用：' + (err && err.message ? err.message : String(err))); }
        if (!r || !r.ok) {
          if (r && r.reason === 'busy') emitToast('轻快照正在后台补齐中，请稍候…');
          else { setSyncState(false, '补齐轻快照'); hint.textContent = '只读接口 · 不重算分数'; return emitToast('轻快照补齐未启动：' + ((r && r.detail) || '请求失败')); }
        }
        clearSync();
        snapPollTimer = setInterval(async () => {
          if (!alive) return clearSync();
          const elapsed = Date.now() - startedAt;
          let m = null; try { m = await ctx.api.get('/meta'); } catch (_) {}
          const changed = Boolean(m && snapshotSignature(m) !== baseSig);
          if (changed || elapsed >= SYNC_TIMEOUT_MS) {
            clearSync(); setSyncState(false, '补齐轻快照'); await load({ silent: true });
            return emitToast(changed ? '温度计轻快照已补齐并刷新' : '已重新读取温度计快照（若仍缺失请检查网络或日更日志）');
          }
          setSyncState(true, `补齐中 ${Math.max(1, Math.round(elapsed / 1000))}s`);
        }, SYNC_POLL_MS);
      }

      const syncPollTimer = (shouldPoll) => {
        clearPoll();
        if (alive && shouldPoll) pollTimer = setInterval(() => { if (!alive) clearPoll(); else if (!inFlight) load({ silent: true }); }, LIVE_POLL_MS);
      };

      async function load(opts) {
        if (!alive) return;
        const silent = !!(opts && opts.silent), manual = !!(opts && opts.manual), seq = ++loadSeq;
        inFlight = true;
        if (hasPainted) { if (!silent) hint.textContent = '刷新读数中…'; }
        else if (!silent) {
          const box = el('div', 'thm-loading'); box.append(el('i', 'thm-spin'), el('span', null, '正在读取市场情绪与恐慌分位…'));
          root.textContent = ''; root.append(bar, box);
        }
        try {
          let emotion = null, panic = null, meta = null, emotionErr = null, panicErr = null;
          await Promise.all([
            ctx.api.get('/api/p/emotion/payload?history_days=' + EMOTION_WINDOW).then((v) => { emotion = v; }).catch((e) => { emotionErr = e; }),
            ctx.api.get('/api/panic').then((v) => { panic = v; }).catch((e) => { panicErr = e; }),
            ctx.api.get('/meta').then((v) => { meta = v; }).catch(() => { meta = null; }),
          ]);
          if (!alive || seq !== loadSeq) { if (!alive) clearPoll(); return; }

          let dims = null, dimsErr = null;
          try {
            const params = new URLSearchParams(), set = (k, v) => { const n = num(v); if (n !== null) params.set(k, String(n)); };
            const todayDate = emotion && emotion.today ? normDate8(emotion.today.date || emotion.asof) : '';
            if (emotion && emotion.today) {
              set('promo_rate', emotion.today.promotion_2b); set('promo_base', emotion.today.promotion_base);
              if (emotion.today.promotion_label) params.set('promo_label', String(emotion.today.promotion_label));
            }
            if (panic && todayDate && normDate8(panic.trade_date) === todayDate) {
              const items = Object.fromEntries((panic.items || []).map((it) => [it.key, it]));
              if (items.median) { set('panic_median', items.median.value); set('panic_median_q', items.median.percentile); }
              if (items.amount) { set('panic_amount', items.amount.value); set('panic_amount_q', items.amount.percentile); }
            }
            dims = await ctx.api.get('/dims' + (params.toString() ? '?' + params.toString() : ''));
          } catch (err) { dimsErr = err; }
          if (!alive || seq !== loadSeq) { if (!alive) clearPoll(); return; }

          latestMeta = meta;
          const today = (emotion && emotion.today) || null;
          if (!today) {
            clearPoll(); root.textContent = '';
            root.append(bar, el('div', 'thm-msg',
              `情绪指数取不到，本页不出读数（缺数据不填 0）。\n接口：GET /api/p/emotion/payload?history_days=60\n原因：${emotionErr ? String(emotionErr.message || emotionErr) : '返回里没有 today'}\n补数据：检查 data/track_pool.db::sentiment 是否有 ts='close' 行，或检查 kline 日线与 stock_names.json；新用户请先在引导页 /setup 执行「19 步联网初始化」或在右下角托盘点击「立即执行盘后日更」。`));
            return mountGuideBar(buildGuideModel(meta, dims, null));
          }
          const hist = (emotion.history || []).slice(-EMOTION_WINDOW), pdates = Object.fromEntries(((panic && panic.series) || []).map((p) => [p.date, p]));
          if (panic && normDate8(panic.trade_date) === normDate8(today.date) && num(panic.value) !== null) {
            [today.date, panic.trade_date].filter(Boolean).forEach((d) => { pdates[d] = { ...(pdates[d] || {}), date: d, value: panic.value }; });
          }
          const prev = hist.length > 1 ? hist[hist.length - 2] : null, live = resolveLiveState(emotion, today);
          hasPainted = true;
          activeCleanup = renderThermometer({ root, bar, stamp, hint, d: { emotion, panic, meta, today, hist, prev, pdates, panicErr, dims, dimsErr }, calm: () => { if (activeCleanup) { activeCleanup(); activeCleanup = null; } } });
          mountGuideBar(buildGuideModel(meta, dims, today));
          syncPollTimer(Boolean(live.isLive || live.livePhase === 'PREOPEN'));
          if (manual) emitToast(live.isLive ? '情绪温度计已刷新（实时）' : '情绪温度计已刷新');
        } finally { if (seq === loadSeq) inFlight = false; }
      }

      syncBtn.addEventListener('click', triggerSyncSnapshots);
      btn.addEventListener('click', () => load({ manual: true }));
      this._thm = { load, dispose() { alive = false; clearPoll(); clearSync(); } };
      await load();
    },
    async onSimClockChange(ev) { if (ev && (ev.dateChanged || ev.revealChanged) && this._thm && typeof this._thm.load === 'function') await this._thm.load({ silent: true }); },
    async unmount() { if (this._thm) { this._thm.dispose(); this._thm = null; } if (activeCleanup) { activeCleanup(); activeCleanup = null; } },
  }],
};
