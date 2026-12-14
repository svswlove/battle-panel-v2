// ============================================================================
// 情绪温度计 · 前端入口（projects/panel-v2，import 期零 DOM 副作用）
// ----------------------------------------------------------------------------
// 布局：Hero 弧形玻璃温度计仪表 + 伴随 KPI/操作姿态 Bento + 维度拆解 250 日分位标尺 Bento
//       + 近 60 日趋势 SVG（玻璃渐变面积填充 + 冰点/过热区间带 + 悬浮十字详情）+ 预警与动作。
// 只读各 owner 接口，不重算情绪分、不重算恐慌广度，缺数据一律标「缺」，不补值、不填 0。
// 两处口径：
//   1. 恐慌广度 `panic_score` 低值=恐慌、越高越热，与情绪指数同向；
//   2. 恐慌口径断点：此前三项口径 / 此后四项含量能，断点两侧不连线比较。
// ============================================================================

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

const LIVE_POLL_MS = 60000;
const SYNC_POLL_MS = 1500;
const SYNC_TIMEOUT_MS = 30000;
let activeCleanup = null;

/** 生成三份轻快照的 mtime 指纹，用于判断白名单补齐脚本是否落盘完成。 */
function snapshotSignature(meta) {
  const files = (meta && meta.snapshots && meta.snapshots.files) || {};
  return ['index_880008', 'margin_market', 'dragon_market']
    .map((k) => {
      const f = files[k] || {};
      return k + ':' + (f.exists ? '1' : '0') + ':' + String(f.mtime || 0);
    })
    .join('|');
}

/** 根据 meta.snapshots 与 dims.sentiment_rows 生成缺数据引导模型（健康态返回 null）。 */
function buildGuideModel(meta, dims, today) {
  const missingSnaps = (meta && meta.snapshots && Array.isArray(meta.snapshots.missing))
    ? meta.snapshots.missing : [];
  const snapLabels = missingSnaps.map((x) => x && (x.label || x.file || x.key)).filter(Boolean);
  const rows = dims && num(dims.sentiment_rows);
  const shortHistory = !today || (rows !== null && rows < 20);
  if (!shortHistory && snapLabels.length === 0) return null;

  const parts = [];
  if (snapLabels.length > 0) {
    parts.push('缺少温度计轻快照（' + snapLabels.join('、') + '），点「补齐轻快照」约 1–4 秒自动联网补齐。');
  }
  if (shortHistory) {
    const nDesc = rows !== null ? ('当前仅 ' + rows + ' 日样本') : '当前缺少全市场历史日线';
    parts.push(nDesc + '，完整 250 日分位请在引导页 /setup 执行「19 步联网初始化」或在右下角托盘执行「立即执行盘后日更」。');
  }
  return {
    title: snapLabels.length > 0 ? '轻快照待补齐' : '历史样本不足',
    message: parts.join(' '),
    canSync: Boolean((meta && meta.refresh_script) || snapLabels.length > 0),
    missingSnaps: snapLabels,
    shortHistory,
  };
}

function emitToast(text) {
  if (typeof document === 'undefined') return;
  const CE = (typeof window !== 'undefined' && typeof window.CustomEvent === 'function')
    ? window.CustomEvent
    : (typeof CustomEvent === 'function' ? CustomEvent : null);
  if (!CE) return;
  try {
    document.dispatchEvent(new CE('panel:toast', { detail: { text } }));
  } catch (_) {
    // 非浏览器/测试环境忽略 toast 派发异常
  }
}

export default {
  cards: [{
    id: 'thermometer.main',
    title: '情绪温度计',
    slot: 'main',
    order: 74,
    async mount(host, ctx) {
      if (this._thm && typeof this._thm.dispose === 'function') {
        this._thm.dispose();
        this._thm = null;
      }
      injectStyle();
      const root = el('div', 'thm-root');
      root.setAttribute('translate', 'no');
      root.classList.add('notranslate');
      host.append(root);

      const bar = el('div', 'thm-bar');
      const stamp = el('span', 'thm-bar-stamp', '读数读取中…');
      const hint = el('span', null, '只读接口 · 不重算分数');
      const grow = el('span', 'thm-grow');
      const btn = el('button', 'thm-btn', '刷新');
      btn.type = 'button';
      const syncBtn = el('button', 'thm-btn is-ghost', '补齐轻快照');
      syncBtn.type = 'button';
      syncBtn.title = '联网补齐 880008 日线、全市场两融与龙虎榜轻快照（约 1–4 秒，不重拉全 A K 线）';
      bar.append(stamp, hint, grow, btn, syncBtn);
      root.append(bar);

      let hasPainted = false;
      let loadSeq = 0;
      let alive = true;
      let inFlight = false;
      let pollTimer = null;
      let snapPollTimer = null;
      let syncBusy = false;
      let latestMeta = null;

      function clearPollTimer() {
        if (pollTimer !== null) {
          clearInterval(pollTimer);
          pollTimer = null;
        }
      }

      function clearSyncTimer() {
        if (snapPollTimer !== null) {
          clearInterval(snapPollTimer);
          snapPollTimer = null;
        }
      }

      function setSyncState(busy, text) {
        syncBusy = busy;
        syncBtn.disabled = busy;
        syncBtn.textContent = text || (busy ? '补齐中…' : '补齐轻快照');
      }

      function mountGuideBar(guide) {
        const old = root.querySelector('.thm-guide-bar');
        if (old) old.remove();
        if (!guide) return;
        const box = el('div', 'thm-guide-bar');
        const txt = el('div', 'thm-guide-text');
        txt.append(el('b', null, guide.title + '：'), document.createTextNode(guide.message));
        box.append(txt);
        if (guide.canSync) {
          const quickBtn = el('button', 'thm-btn is-ghost', syncBusy ? '补齐中…' : '立即补齐轻快照');
          quickBtn.type = 'button';
          quickBtn.disabled = syncBusy;
          quickBtn.addEventListener('click', () => triggerSyncSnapshots());
          box.append(quickBtn);
        }
        bar.insertAdjacentElement('afterend', box);
      }

      async function triggerSyncSnapshots() {
        if (!alive || syncBusy) return;
        const scriptKey = (latestMeta && latestMeta.refresh_script) || 'thermometer_refresh';
        const baseSig = snapshotSignature(latestMeta);
        const startedAt = Date.now();
        setSyncState(true, '补齐中…');
        hint.textContent = '正在联网补齐温度计轻快照…';
        let r = null;
        try {
          r = await ctx.api.post('/api/shell/run-script', { name: scriptKey });
        } catch (err) {
          setSyncState(false, '补齐轻快照');
          hint.textContent = '只读接口 · 不重算分数';
          emitToast('轻快照补齐不可用：' + (err && err.message ? err.message : String(err)));
          return;
        }
        if (!r || !r.ok) {
          if (r && r.reason === 'busy') {
            emitToast('轻快照正在后台补齐中，请稍候…');
          } else {
            setSyncState(false, '补齐轻快照');
            hint.textContent = '只读接口 · 不重算分数';
            emitToast('轻快照补齐未启动：' + ((r && r.detail) || '请求失败'));
            return;
          }
        }
        clearSyncTimer();
        snapPollTimer = setInterval(async () => {
          if (!alive) { clearSyncTimer(); return; }
          const elapsed = Date.now() - startedAt;
          let m = null;
          try { m = await ctx.api.get('/meta'); } catch (_) { m = null; }
          const nextSig = m ? snapshotSignature(m) : baseSig;
          const changed = Boolean(m && nextSig !== baseSig);
          const timedOut = elapsed >= SYNC_TIMEOUT_MS;
          if (changed || timedOut) {
            clearSyncTimer();
            setSyncState(false, '补齐轻快照');
            await load({ silent: true });
            emitToast(changed ? '温度计轻快照已补齐并刷新' : '已重新读取温度计快照（若仍缺失请检查网络或日更日志）');
            return;
          }
          setSyncState(true, '补齐中 ' + Math.max(1, Math.round(elapsed / 1000)) + 's');
        }, SYNC_POLL_MS);
      }

      function syncPollTimer(shouldPoll) {
        clearPollTimer();
        if (!alive || !shouldPoll) return;
        pollTimer = setInterval(() => {
          if (!alive) {
            clearPollTimer();
            return;
          }
          if (inFlight) return;
          load({ silent: true });
        }, LIVE_POLL_MS);
      }

      function showLoading(silent) {
        if (hasPainted) {
          if (!silent) hint.textContent = '刷新读数中…';
          return;
        }
        if (silent) return;
        const box = el('div', 'thm-loading');
        box.append(el('i', 'thm-spin'), el('span', null, '正在读取市场情绪与恐慌分位…'));
        root.textContent = '';
        root.append(bar, box);
      }

      function showMessage(text) {
        const msg = el('div', 'thm-msg');
        msg.textContent = text;
        root.textContent = '';
        root.append(bar, msg);
      }

      async function load(opts) {
        if (!alive) return;
        const silent = !!(opts && opts.silent);
        const manual = !!(opts && opts.manual);
        const seq = ++loadSeq;
        inFlight = true;
        showLoading(silent);
        try {
          let emotion = null;
          let panic = null;
          let meta = null;
          let emotionErr = null;
          let panicErr = null;
          await Promise.all([
            ctx.api.get('/api/p/emotion/payload?history_days=' + EMOTION_WINDOW)
              .then((v) => { emotion = v; })
              .catch((err) => { emotionErr = err; }),
            ctx.api.get('/api/panic')
              .then((v) => { panic = v; })
              .catch((err) => { panicErr = err; }),
            ctx.api.get('/meta')
              .then((v) => { meta = v; })
              .catch(() => { meta = null; }),
          ]);
          if (!alive || seq !== loadSeq) {
            if (!alive) clearPollTimer();
            return;
          }

          let dims = null;
          let dimsErr = null;
          try {
            const params = new URLSearchParams();
            const set = (k, v) => { const n = num(v); if (n !== null) params.set(k, String(n)); };
            const todayDate = emotion && emotion.today ? normDate8(emotion.today.date || emotion.asof) : '';
            const panicFresh = !!(panic && todayDate && normDate8(panic.trade_date) === todayDate);
            if (emotion && emotion.today) {
              set('promo_rate', emotion.today.promotion_2b);
              set('promo_base', emotion.today.promotion_base);
              if (emotion.today.promotion_label) {
                params.set('promo_label', String(emotion.today.promotion_label));
              }
            }
            if (panic && panicFresh) {
              const items = {};
              for (const it of (panic.items || [])) items[it.key] = it;
              if (items.median) { set('panic_median', items.median.value); set('panic_median_q', items.median.percentile); }
              if (items.amount) { set('panic_amount', items.amount.value); set('panic_amount_q', items.amount.percentile); }
            }
            const qs = params.toString();
            dims = await ctx.api.get('/dims' + (qs ? '?' + qs : ''));
          } catch (err) {
            dimsErr = err;
          }
          if (!alive || seq !== loadSeq) {
            if (!alive) clearPollTimer();
            return;
          }

          latestMeta = meta;
          const today = (emotion && emotion.today) || null;
          if (!today) {
            clearPollTimer();
            showMessage(
              '情绪指数取不到，本页不出读数（缺数据不填 0）。\n'
              + '接口：GET /api/p/emotion/payload?history_days=60\n'
              + '原因：' + (emotionErr ? String(emotionErr.message || emotionErr) : '返回里没有 today') + '\n'
              + '补数据：检查 data/track_pool.db::sentiment 是否有 ts=\'close\' 行，或检查 kline 日线与 stock_names.json；新用户请先在引导页 /setup 执行「19 步联网初始化」或在右下角托盘点击「立即执行盘后日更」。'
            );
            mountGuideBar(buildGuideModel(meta, dims, null));
            return;
          }

          const hist = (emotion.history || []).slice(-EMOTION_WINDOW);
          const pdates = {};
          for (const p of ((panic && panic.series) || [])) pdates[p.date] = p;
          if (panic && today && normDate8(panic.trade_date) === normDate8(today.date) && num(panic.value) !== null) {
            pdates[today.date] = { ...(pdates[today.date] || {}), date: today.date, value: panic.value };
            if (panic.trade_date && panic.trade_date !== today.date) {
              pdates[panic.trade_date] = { ...(pdates[panic.trade_date] || {}), date: panic.trade_date, value: panic.value };
            }
          }

          const prev = hist.length > 1 ? hist[hist.length - 2] : null;
          const live = resolveLiveState(emotion, today);
          const shouldPoll = Boolean(live.isLive || live.livePhase === 'PREOPEN');
          hasPainted = true;
          activeCleanup = renderThermometer({
            root, bar, stamp, hint,
            d: { emotion, panic, meta, today, hist, prev, pdates, panicErr, dims, dimsErr },
            calm: () => { if (activeCleanup) { activeCleanup(); activeCleanup = null; } },
          });
          mountGuideBar(buildGuideModel(meta, dims, today));
          syncPollTimer(shouldPoll);
          if (manual) {
            emitToast(live.isLive ? '情绪温度计已刷新（实时）' : '情绪温度计已刷新');
          }
        } finally {
          if (seq === loadSeq) inFlight = false;
        }
      }

      syncBtn.addEventListener('click', function () { triggerSyncSnapshots(); });
      btn.addEventListener('click', function () { load({ manual: true }); });
      this._thm = {
        load,
        dispose() {
          alive = false;
          clearPollTimer();
          clearSyncTimer();
        },
      };
      await load();
    },

    async onSimClockChange(ev) {
      if (!ev || (!ev.dateChanged && !ev.revealChanged)) return;
      if (!this._thm || typeof this._thm.load !== 'function') return;
      await this._thm.load({ silent: true });
    },

    async unmount() {
      if (this._thm) {
        this._thm.dispose();
        this._thm = null;
      }
      if (activeCleanup) {
        activeCleanup();
        activeCleanup = null;
      }
    },
  }],
};
