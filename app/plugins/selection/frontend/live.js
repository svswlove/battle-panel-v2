// 选股卡盘中现算（分离式按钮 + 锚定范围浮层 + 脚本轮询）、盘中实时涨幅/量比覆盖与累计涨幅同步
import { LIVE_GROUPS, LS_LIVE, LIVE_POLL_MS, LIVE_TIMEOUT_MS } from './css.js';
import { esc, errText, now, numCell, gapWarnBadge, dispatchToast, mountAnchoredMenu } from './cells.js';
import { isHistoricalPeriod, trackingOfRow, sincePctHtml } from './history.js';

export const LIVE_QUOTE_MS = 10000, LIVE_IDLE_MS = 120000;
const CORE_GROUPS = ['B1', 'B2', 'B3', '砖形图'], SOLID_PHASES = new Set(['post_close_solidified', 'non_trading', 'pre_open']);
const isReplayNow = () => { try { return !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay()); } catch (e) { return false; } };
export const isTradingNow = () => { const d = new Date(), wd = d.getDay(), hm = d.getHours() * 100 + d.getMinutes(); return wd !== 0 && wd !== 6 && ((hm >= 925 && hm <= 1135) || (hm >= 1255 && hm <= 1505)); };
export const formatHHMM = (asof) => { const s = String(asof || '').trim(), m = s.match(/(\d{2}:\d{2})/); return m ? m[1] : s; };

export function syncLiveMeta(S, doc) {
  const meta = (doc && doc.meta) || {};
  Object.assign(S, { livePhase: String(meta.live_phase || ''), liveFrozen: !!meta.frozen_close, liveApplied: !!meta.live_pct_applied, liveAt: meta.live_asof ? String(meta.live_asof) : '' });
}

export function liveBadgeHtml(S) {
  const meta = ((S.mode === 'etf' ? S.etf : S.data) || {}).meta || {};
  const phase = S.livePhase || String(meta.live_phase || ''), applied = !!(S.liveApplied || meta.live_pct_applied);
  const asof = S.liveAt || String(meta.live_asof || ''), ts = formatHHMM(asof) ? ` ${esc(formatHHMM(asof))}` : '';
  if (phase === 'intraday') return (applied || asof) ? `<b class="sel-live">盘中实时${ts}</b>` : '';
  if (phase === 'post_close_transition') return `<b class="sel-live">收盘实时(待固化)${ts}</b>`;
  if (SOLID_PHASES.has(phase)) return '<b class="sel-live is-solid">盘后固化</b>';
  if (phase === 'post_close') return applied ? `<b class="sel-live">收盘实时(待固化)${ts}</b>` : '<b class="sel-live is-solid">盘后固化</b>';
  return asof ? `<b class="sel-live">${isTradingNow() ? '盘中实时' : '收盘实时(待固化)'}${ts}</b>` : '';
}

export function createLiveController({ S, api, div, showToast, setStatus, prefsPayload, load, paintStat, armAction, loadEtf, loadPc }) {
  let spinTimer = null, pollTimer = null, unmountMenu = null, liveKick = 0, liveLast = 0, quoteAt = 0, quoteSeq = 0, simBusy = false, simPending = null;
  const clearRunTimers = () => { if (spinTimer) { clearInterval(spinTimer); spinTimer = null; } if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };
  const getScope = () => ((S.liveScope && S.liveScope.length) ? S.liveScope.slice() : LIVE_GROUPS.slice());
  const scopeTextOf = (sc) => (sc.length === LIVE_GROUPS.length ? `全部 ${sc.length} 组` : sc.join('/'));
  const idleBtnLabel = (sc) => (sc.length === LIVE_GROUPS.length ? '盘中现算' : `盘中现算 (${sc.length}/${LIVE_GROUPS.length})`);

  const syncLiveBtn = () => {
    const btnEl = S.el.btnLive, cfgEl = S.el.btnLiveCfg, sc = getScope(), replay = isReplayNow(), hist = isHistoricalPeriod(S);
    if (btnEl) {
      if (!S.liveBusy && btnEl.getAttribute('data-arm') !== '1') btnEl.textContent = idleBtnLabel(sc);
      btnEl.disabled = !!S.liveBusy || replay || hist;
      btnEl.title = replay ? '回放态禁跑实盘现算（仅实盘可用）'
        : hist ? '当前正在浏览历史选股期次，请先点顶栏「回最新」再跑盘中现算'
          : `按当前行情重算全市场选股（当前范围：${scopeTextOf(sc)}，约 2~3 分钟；点击右侧 ▾ 调整范围，产物不覆盖盘后快照）`;
    }
    if (cfgEl) { cfgEl.disabled = !!S.liveBusy || replay || hist; cfgEl.classList.toggle('open', !!S.liveMenu); cfgEl.setAttribute('aria-expanded', S.liveMenu ? 'true' : 'false'); }
  };
  const notifyReplayBlocked = () => { showToast('回放态禁跑实盘现算'); dispatchToast('回放态禁跑实盘现算', 'warn'); syncLiveBtn(); };
  const notifyHistBlocked = () => { showToast('请先回最新期再跑盘中现算'); syncLiveBtn(); };
  const resetArmOnLiveBtn = () => {
    const btnEl = S.el.btnLive;
    if (!btnEl || btnEl.getAttribute('data-arm') !== '1') return;
    if (S.armTimer) { clearTimeout(S.armTimer); S.armTimer = null; }
    if (typeof S.armReset === 'function') return S.armReset();
    btnEl.setAttribute('data-arm', '0');
    const baseCls = btnEl.getAttribute('data-idle-cls');
    if (baseCls) btnEl.className = baseCls; else btnEl.classList.remove('armed');
  };
  const closeLiveMenu = () => {
    if (unmountMenu) { unmountMenu(); unmountMenu = null; }
    S.liveMenu = null;
    if (!S.alive) { clearRunTimers(); if (liveKick) { clearTimeout(liveKick); liveKick = 0; } S.liveBusy = false; return; }
    syncLiveBtn();
  };

  const startLiveRefresh = async () => {
    if (S.liveBusy || !S.alive) return;
    if (isReplayNow()) return notifyReplayBlocked();
    if (isHistoricalPeriod(S)) return notifyHistBlocked();
    const scopeText = scopeTextOf(getScope()), btnEl = S.el.btnLive, cfgEl = S.el.btnLiveCfg, t0 = now();
    S.liveBusy = true;
    const setBtn = () => { if (!S.alive) clearRunTimers(); else if (btnEl) btnEl.textContent = `现算中 ${Math.round((now() - t0) / 1000)}s`; };
    const setBusyDom = (on) => {
      if (btnEl) { btnEl.disabled = on; btnEl.classList.remove('armed'); btnEl.classList.toggle('is-live', on); btnEl.setAttribute('data-arm', '0'); }
      if (cfgEl) cfgEl.disabled = on;
      if (!on) syncLiveBtn();
    };
    setBusyDom(true); setBtn(); spinTimer = setInterval(setBtn, 1000);
    const before = String(((S.data || {}).meta || {}).generated_at || '');
    const fail = (msg) => { clearRunTimers(); S.liveBusy = false; setBusyDom(false); if (S.alive) setStatus(msg, 'err'); };
    const trigger = await api.post('/api/shell/run-script', { name: 'selection_live_refresh' }).catch((e) => ({ __error: errText(e) }));
    if (!S.alive) { clearRunTimers(); S.liveBusy = false; return; }
    if (trigger && trigger.__error) return fail(`触发盘中现算失败：${trigger.__error}`);
    if (trigger && trigger.ok === false && trigger.reason !== 'busy') return fail(`触发失败：${trigger.detail || JSON.stringify(trigger)}`);
    setStatus(`盘中现算已启动（${trigger && trigger.reason === 'busy' ? '接续上一次在跑的' : '后台计算中'}，范围 ${scopeText}），预计 2~3 分钟；算完本页自动刷新。`, 'ok');
    const deadline = now() + LIVE_TIMEOUT_MS;
    pollTimer = setInterval(async () => {
      if (!S.alive) { clearRunTimers(); return; }
      if (now() > deadline) return fail('盘中现算超时（>10 分钟未见新产物）——查「运行」页 ops_script.log');
      const j = await api.get('/api/selection_live').catch(() => null), gen = String(((j || {}).meta || {}).generated_at || '');
      if (!S.alive || !gen || gen === before) { if (!S.alive) clearRunTimers(); return; }
      clearRunTimers(); S.liveBusy = false; setBusyDom(false);
      setStatus(`盘中结果已就绪（${gen}），正在重载…`, 'ok'); await load();
    }, LIVE_POLL_MS);
  };

  const liveRefresh = async (skipConfirm) => {
    if (S.liveBusy) return;
    if (isReplayNow()) { closeLiveMenu(); return notifyReplayBlocked(); }
    if (isHistoricalPeriod(S)) { closeLiveMenu(); return notifyHistBlocked(); }
    closeLiveMenu();
    const sc = getScope(), shortScope = sc.length === LIVE_GROUPS.length ? `全部${sc.length}组` : `${sc.length}组`, btnEl = S.el.btnLive;
    if (!skipConfirm && typeof armAction === 'function' && btnEl) {
      const baseCls = btnEl.getAttribute('data-idle-cls') || btnEl.className.replace(/\s*\barmed\b/g, '').trim() || 'sel-btn sel-split-main';
      btnEl.setAttribute('data-idle-cls', baseCls);
      let started = null;
      armAction(btnEl, idleBtnLabel(sc), `确认现算(${shortScope})？`, baseCls, () => { started = startLiveRefresh(); });
      if (started) await started;
      return;
    }
    await startLiveRefresh();
  };

  const commitScope = (draft) => {
    const next = LIVE_GROUPS.filter((g) => draft.has(g));
    if (!next.length) { showToast('至少勾选一个分组'); return null; }
    S.liveScope = next; try { localStorage.setItem(LS_LIVE, JSON.stringify(next)); } catch (e) { /* ignore */ }
    api.post('/api/selection_prefs', prefsPayload()).catch(() => {}); resetArmOnLiveBtn(); return next;
  };

  const openLiveMenu = (anchorEl, y) => {
    if (S.liveBusy) return;
    if (isReplayNow()) return notifyReplayBlocked();
    if (isHistoricalPeriod(S)) return notifyHistBlocked();
    if (S.liveMenu) return closeLiveMenu();
    const draft = new Set(getScope()), m = div('sel-menu');
    m.setAttribute('role', 'dialog'); m.setAttribute('aria-label', '盘中现算范围');
    m.innerHTML = '<div class="sel-menu-h">盘中现算范围<span class="sel-menu-sub" data-live-cnt></span></div><div class="sel-menu-quick"><button type="button" class="sel-preset" data-mquick="all">全选</button><button type="button" class="sel-preset" data-mquick="core">核心(B1/B2/B3/砖)</button></div>'
      + LIVE_GROUPS.map((g) => `<label class="sel-menu-i"><input type="checkbox" data-live-g="${esc(g)}"${draft.has(g) ? ' checked' : ''}><span>${esc(g)}</span></label>`).join('')
      + '<div class="sel-menu-f"><button type="button" class="sel-btn" data-mact="save">仅保存范围</button><button type="button" class="sel-btn primary" data-mact="go">开始现算</button></div>';
    const syncMenu = () => {
      const cntEl = m.querySelector('[data-live-cnt]'), bAll = m.querySelector('[data-mquick="all"]'), bCore = m.querySelector('[data-mquick="core"]');
      if (cntEl) cntEl.textContent = `已选 ${draft.size} / ${LIVE_GROUPS.length} 组 · 约 2~3 分钟`;
      if (bAll) bAll.classList.toggle('on', draft.size === LIVE_GROUPS.length);
      if (bCore) bCore.classList.toggle('on', draft.size === CORE_GROUPS.length && CORE_GROUPS.every((g) => draft.has(g)));
    };
    unmountMenu = mountAnchoredMenu(m, anchorEl, y, closeLiveMenu, S.el.btnLiveCfg);
    syncMenu(); S.liveMenu = m; syncLiveBtn();
    m.addEventListener('change', (ev) => {
      const g = ev.target && ev.target.getAttribute ? ev.target.getAttribute('data-live-g') : '';
      if (!g) return;
      draft[ev.target.checked ? 'add' : 'delete'](g); syncMenu();
    });
    m.addEventListener('click', (ev) => {
      const t = ev.target && ev.target.closest ? ev.target : null, qBtn = t && t.closest('[data-mquick]');
      if (qBtn) {
        draft.clear(); (qBtn.getAttribute('data-mquick') === 'core' ? CORE_GROUPS : LIVE_GROUPS).forEach((g) => draft.add(g));
        m.querySelectorAll('input[data-live-g]').forEach((cb) => { cb.checked = draft.has(cb.getAttribute('data-live-g')); });
        return syncMenu();
      }
      const act = t && t.closest('[data-mact]') && t.closest('[data-mact]').getAttribute('data-mact');
      const saved = (act === 'save' || act === 'go') ? commitScope(draft) : null;
      if (!saved) return;
      closeLiveMenu();
      if (act === 'save') showToast(`已保存现算范围：${scopeTextOf(saved)}`); else liveRefresh(true);
    });
  };

  const isSolidOffHours = () => !!(S.liveFrozen || SOLID_PHASES.has(S.livePhase || ''));
  const isSlowPoll = () => (isSolidOffHours() ? true : ((S.livePhase === 'intraday' || S.livePhase === 'post_close_transition') ? false : !isTradingNow()));

  const liveQuotes = async (force) => {
    if (!S.alive || !S.el.rows) return;
    const replay = isReplayNow(), histPeriod = isHistoricalPeriod(S);
    if ((!force && replay) || (!force && quoteAt > 0 && isSolidOffHours()) || (isSlowPoll() && !force && Date.now() - quoteAt < LIVE_IDLE_MS)) return;
    quoteAt = Date.now();
    const nodes = S.el.rows.querySelectorAll('[data-code]');
    if (!nodes.length) return;
    const mySeq = ++quoteSeq, j = await api.get('/api/selection_quotes?codes=' + encodeURIComponent(Array.from(nodes, (n) => n.getAttribute('data-code')).join(','))).catch(() => null);
    if (!S.alive || !j || mySeq !== quoteSeq) return;
    const q = j.quotes || {}, asof = j.asof || '', prevPhase = S.livePhase, prevFrozen = S.liveFrozen, respPhase = String(j.phase || '');
    if (j.frozen_close !== undefined) S.liveFrozen = !!j.frozen_close;
    if (respPhase && (replay || S.livePhase !== 'post_close_solidified')) {
      S.livePhase = respPhase === 'post_close' ? 'post_close_transition' : (['intraday', 'non_trading', 'pre_open'].includes(respPhase) ? respPhase : S.livePhase);
    }
    const solidified = !replay && !histPeriod && S.livePhase === 'post_close_solidified', trading = S.livePhase === 'intraday' || (!S.livePhase && isTradingNow());
    const finOpt = (v) => (v != null && v !== '' && isFinite(Number(v))) ? Number(v) : null;
    let hit = 0;
    for (const node of nodes) {
      const code = node.getAttribute('data-code'), row = q[code];
      if (!row) continue;
      const domAlive = node.isConnected !== false, rowObj = (S.view || []).find((x) => x && x.code === code) || null;
      if (row.suspended === true) {
        S.livePct[code] = { ...(S.livePct[code] || {}), suspended: true, last: null, asof };
        if (domAlive) { const spEl = node.querySelector('[data-k="since_pct"]'); if (spEl) spEl.innerHTML = sincePctHtml(null); }
        hit += 1; continue;
      }
      const pct = Number(row.pct), last = Number(row.last), pre = Number(row.pre);
      if (!isFinite(pct) || !isFinite(last) || !isFinite(pre)) continue;
      const pct5m = finOpt(row.pct_5m), vr = finOpt(row.vr), vol = Number(row.vol || 0), amt = Number(row.amount || 0);
      if (histPeriod) {
        S.livePct[code] = { last, pre, asof };
        if (rowObj && last > 0) rowObj.curr_price = last;
        if (domAlive) {
          const pxEl = node.querySelector('[data-k="price"]'), spEl = node.querySelector('[data-k="since_pct"]');
          if (pxEl && last > 0) pxEl.innerHTML = numCell(last, 2, false);
          if (spEl) spEl.innerHTML = sincePctHtml(trackingOfRow(rowObj || { code }, S).sincePct);
        }
        hit += 1; continue;
      }
      if (!solidified) {
        S.livePct[code] = { pct, pct_5m: pct5m, last, pre, vr, vol, asof };
        if (rowObj) {
          rowObj.pct = pct; rowObj.pct_5m = pct5m;
          if (last > 0) { if ('price' in rowObj) rowObj.price = last; if ('close' in rowObj) rowObj.close = last; rowObj.curr_price = last; }
          if (vr != null) rowObj[S.mode === 'etf' ? 'ratio' : 'vol_ratio'] = vr;
          if (S.mode === 'etf' && isFinite(amt) && amt > 0) rowObj.amount_yi = Math.round((amt / 1e8) * 100) / 100;
        }
        if (domAlive) {
          const cell = node.querySelector('[data-k="pct"]'), pxEl = node.querySelector('[data-k="price"]'), vc = node.querySelector('[data-k="vr"]'), amtEl = S.mode === 'etf' && node.querySelector('.c-amt'), spEl = S.mode !== 'etf' && node.querySelector('[data-k="since_pct"]');
          if (cell) { cell.innerHTML = numCell(pct, 2, true) + (S.viewMode === 'card' ? '' : gapWarnBadge(rowObj, pct)); cell.title = `${trading ? '实时 ' : '收盘 '}${last.toFixed(2)}（昨收 ${pre.toFixed(2)}）· ${asof}`; }
          if (pxEl && last > 0) pxEl.innerHTML = numCell(last, S.mode === 'etf' && last < 10 ? 3 : 2, false);
          if (vc && vr != null) { vc.innerHTML = numCell(vr, 2, false); vc.title = `${trading ? '盘中实时量比' : '全日量比'}（累计 ${vol.toFixed(0)} 手 / 前20日均量）· ${asof}`; }
          if (amtEl && isFinite(amt) && amt > 0) amtEl.innerHTML = numCell(amt / 1e8, 2, false);
          if (amtEl && !vc && amtEl.nextElementSibling && vr != null) amtEl.nextElementSibling.innerHTML = numCell(vr, 2, false);
          if (spEl) spEl.innerHTML = sincePctHtml(trackingOfRow(rowObj || { code }, S).sincePct);
        }
      } else if (pct5m != null) S.livePct[code] = { ...(S.livePct[code] || {}), pct_5m: pct5m, asof };
      const p5c = domAlive && node.querySelector('[data-k="pct_5m"]');
      if (p5c) { const disp5 = pct5m != null ? pct5m : (rowObj ? rowObj.pct_5m : null); p5c.innerHTML = numCell(disp5, 2, true); p5c.title = disp5 != null ? `近5分钟涨速 · ${asof}` : ''; }
      hit += 1;
    }
    if (hit || prevPhase !== S.livePhase || prevFrozen !== S.liveFrozen) {
      if (hit && !solidified && !histPeriod) S.liveApplied = true;
      if (hit && asof) S.liveAt = asof;
      S.html.stat = '';
      if (S.mode === 'etf' && typeof S.paintEtfStat === 'function') S.paintEtfStat(); else paintStat();
    }
  };

  const onSimClockChange = async (ev) => {
    if (!S.alive) return;
    syncLiveBtn();
    if (typeof S.syncPcReplayState === 'function') S.syncPcReplayState();
    const next = { dateChanged: !!(ev && ev.dateChanged), revealChanged: !!(ev && ev.revealChanged) };
    if (simBusy) { simPending = { dateChanged: !!(simPending && simPending.dateChanged) || next.dateChanged, revealChanged: !!(simPending && simPending.revealChanged) || next.revealChanged }; return; }
    simBusy = true;
    try {
      for (let cur = next; cur && S.alive; cur = simPending, simPending = null) {
        if (cur.dateChanged || cur.revealChanged) {
          quoteSeq += 1;
          S.pcMeta = null; S.pcRows = null; S.pcMappedRows = [];
          if (S.mode === 'etf') { S.data = null; if (typeof loadEtf === 'function') await loadEtf(true, true); }
          else if (S.mode === 'pc') { S.etf = null; S.simKeepScroll = true; try { await load(); if (!S.pcMeta && typeof loadPc === 'function') await loadPc(true, true); } finally { S.simKeepScroll = false; } }
          else { S.etf = null; S.simKeepScroll = true; try { await load(); } finally { S.simKeepScroll = false; } }
        } else await liveQuotes(true);
      }
    } finally { simBusy = false; }
  };
  const kickLive = () => {
    if (!S.alive || isReplayNow() || isSlowPoll()) return;
    if (liveKick) clearTimeout(liveKick);
    liveKick = setTimeout(() => { liveKick = 0; const t = Date.now(); if (t - liveLast < 2000) return; liveLast = t; liveQuotes(); }, 220);
  };
  S.closeLiveMenu = closeLiveMenu; S.syncLiveBtn = syncLiveBtn;
  return { openLiveMenu, closeLiveMenu, liveRefresh, liveQuotes, kickLive, syncLiveBtn, onSimClockChange };
}
