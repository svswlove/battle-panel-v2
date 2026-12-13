// 模拟道场 · 模式二：原生 kline v2 嵌入式 K线/分时训练道场主控（零阻路大厅、Space/→播控、成本线拖止盈止损）
import { mountEmbeddedV2 } from '/plugins/kline/frontend/v2/index.js?v=0.9.72';
import { buildDojoMistakePayload, buildDojoOverlays, createDojoDataCache, mergeDojoTrades } from './dojo_data_cache.js';
import { FALLBACK_SCENARIOS, createDojoConsole, renderSeatArenaHtml } from './dojo_console.js';
import { LOGIC_TAGS, emitToast, extractErrorMessage, getSimShell, isTypingTarget, numOrNull } from './helpers.js';

const LAST_DOJO_KEY = 'v2.sim.lastDojoUid';
const SPEEDS = [1, 2, 4];
const SPEED_MS = { 1: 1100, 2: 550, 4: 240, turbo: 110 };
const isSeatMode = (s) => !!(s && (s.multi_stock || s.scenario === 'mainline_seat' || (Array.isArray(s.candidates) && s.candidates.length > 0)));
const readLastUid = () => { try { return typeof sessionStorage !== 'undefined' ? (sessionStorage.getItem(LAST_DOJO_KEY) || '') : ''; } catch (e) { return ''; } };
const saveLastUid = (uid) => { try { if (typeof sessionStorage !== 'undefined') { if (uid) sessionStorage.setItem(LAST_DOJO_KEY, uid); else sessionStorage.removeItem(LAST_DOJO_KEY); } } catch (e) {} };
const hasBlockingPop = () => typeof document !== 'undefined' && ['#s-panel', '#ctx-menu', '#klv2-search', '#klv2-dialog', '.sim-modal-scrim:not([hidden])']
  .some((sel) => { const n = document.querySelector(sel); return !!(n && !n.hidden && n.style.display !== 'none'); });

export function createDojoView({ container, api, onMistakeSaved }) {
  let scenarios = FALLBACK_SCENARIOS.slice(), session = null, revealData = null, pendingConfirm = null;
  let blindMode = true, filterFlat = true, trainView = 'kline', basePosPct = 0, initCash = 500000;
  let selectedLogic = LOGIC_TAGS[0].id, stopLossInput = '', seatAlloc = {};
  let autoPlay = false, autoSpeed = 1, turboActive = false, turboPrev = null, playTimer = null, playGen = 0;
  let busy = false, tabActive = false, klineHost = null, klineMounted = false, unregShellHotkeys = null;
  let lastKlineTrades = [], lastIntraTrades = [], lastIntraDate = '';

  const isBlindActive = () => Boolean(session && session.blind !== false && !session.revealed);
  const isIntradayView = () => trainView === 'intraday' || trainView === 'split';
  const getRv = () => revealData || (session && (session.reveal_report || session.reveal)) || null;
  const getUid = () => String((session && (session.uid || session.session_id)) || '');
  const postDojo = (sub, body) => api.post('/dojo/' + encodeURIComponent(getUid()) + sub, body || {});

  function stopAuto() { autoPlay = false; turboActive = false; turboPrev = null; playGen += 1; if (playTimer) { clearTimeout(playTimer); playTimer = null; } }
  function destroyKline() { if (klineHost) { try { klineHost.destroy(); } catch (e) {} klineHost = null; } klineMounted = false; }

  function syncHostVisuals() {
    if (!klineHost || !session || isSeatMode(session)) return;
    const blind = isBlindActive(), ov = buildDojoOverlays(session, blind, stopLossInput);
    klineHost.setBlindMask(blind, ov.meta); klineHost.setHeaderMeta(ov.meta);
    klineHost.setCostOverlay(ov.costOverlay); klineHost.setExtraLines(ov.extraLines);
    klineHost.setTrades(mergeDojoTrades(lastKlineTrades, lastIntraTrades, lastIntraDate));
    klineHost.setPreviewLine(ov.previewPrice, ov.previewPrice ? 'sl' : null, ov.previewPrice ? ('1R止损 ' + ov.previewPrice.toFixed(2)) : '');
  }

  const dataCache = createDojoDataCache(() => ({
    uid: getUid(), blindActive: isBlindActive(), revealed: Boolean(session && session.revealed),
    realCode: (!isBlindActive() && session && ((session.real_info && session.real_info.ts_code) || session.display_code)) || '',
    includePostReveal: Boolean(session && session.revealed),
    onData(kind, data) {
      if (!data || typeof data !== 'object') return;
      if (kind === 'kline') lastKlineTrades = Array.isArray(data.trades) ? data.trades : [];
      else if (kind === 'intraday') { lastIntraTrades = Array.isArray(data.trades) ? data.trades : []; lastIntraDate = String(data.date || '').replace(/\D/g, '').slice(0, 8); }
      if (klineHost) klineHost.setTrades(mergeDojoTrades(lastKlineTrades, lastIntraTrades, lastIntraDate));
    },
  }), api);

  const dojoConsole = createDojoConsole({
    getModel: () => ({ session, revealData: getRv(), pendingConfirm, scenarios, blindMode, filterFlat, trainView, basePosPct, initCash, selectedLogic, stopLossInput, autoPlay, autoSpeed, turboActive, busy }),
    actions: {
      onNextRandom: () => startSession({ scenario: 'random_blind', blind: blindMode }),
      onStartFreeStock: ({ tsCode, startDate }) => startSession({ scenario: 'random_blind', blind: blindMode, mode: isIntradayView() ? trainView : (blindMode ? 'blind' : 'free'), train_view: trainView, ts_code: tsCode, start_date: startDate || undefined }),
      onStartScenario: (scId) => startSession({ scenario: scId, blind: blindMode }),
      onToggleBlind: (on) => { blindMode = !!on; startSession({ scenario: (session && session.scenario) || 'random_blind', blind: blindMode, train_view: trainView }); },
      onToggleFilterFlat: (on) => { filterFlat = !!on; dojoConsole.render(); },
      onSwitchView: (v) => switchTrainView(v),
      onToggleBasePos: (pct) => { basePosPct = Number(pct) || 0; startIntradaySession(); },
      onStep: (mult) => { stopAuto(); stepByMode(mult); },
      onTogglePlay: toggleAutoPlay,
      onCycleSpeed: () => { autoSpeed = SPEEDS[(SPEEDS.indexOf(autoSpeed) + 1) % SPEEDS.length]; dojoConsole.render(); },
      onToggleTurbo: () => (turboActive ? exitTurbo(turboPrev) : enterTurbo()),
      onCheckpoint: saveCheckpoint,
      onRestore: restoreCheckpoint,
      onReveal: revealDojo,
      onPass: () => { stopAuto(); stepDojo(isIntradayView() ? { minutes: 5, pass_action: true } : { step: '1d', pass_action: true }); },
      onSelectLogic: (id) => { selectedLogic = id; dojoConsole.render(); },
      onStopLossChange: (val) => { stopLossInput = String(val || ''); const px = numOrNull(stopLossInput); if (klineHost) klineHost.setPreviewLine(px > 0 ? px : null, px > 0 ? 'sl' : null, px > 0 ? ('1R止损 ' + px.toFixed(2)) : ''); },
      onOrder: (side, ratio, force) => submitDojoOrder({ side, position_pct: ratio, order_type: 'market' }, force),
      onForceOrder: () => { if (pendingConfirm) submitDojoOrder(pendingConfirm.req, true); },
      onCancelConfirm: () => { pendingConfirm = null; dojoConsole.render(); },
      onCancelCond: cancelCondOrder,
      onSaveMistake: saveToMistakeBook,
    },
  });

  function startIntradaySession() {
    const ri = (!blindMode && session && !session.blind && session.real_info) || null;
    return startSession({ scenario: 'random_blind', blind: blindMode, mode: trainView === 'split' ? 'split' : 'intraday', train_view: trainView, ts_code: ri ? ri.ts_code : undefined, start_date: ri ? ri.start_date : undefined, base_pos_pct: basePosPct });
  }
  function switchTrainView(nextView) {
    trainView = nextView || 'kline';
    if (isIntradayView() && (!session || session.revealed || session.train_view === 'kline')) { startIntradaySession(); return; }
    if (klineHost && session && !isSeatMode(session)) {
      syncHostVisuals();
      if (trainView === 'split') klineHost.setViewMode('split');
      else { klineHost.setViewMode('single'); klineHost.setPeriod(trainView === 'intraday' ? 't' : 'd'); }
      syncHostVisuals();
    }
    dojoConsole.render();
  }
  async function ensureKlineMounted() {
    if (!container || !session || isSeatMode(session)) return false;
    if (klineMounted && klineHost && container.querySelector('.sim-dojo-kline-wrap')) return false;
    destroyKline();
    container.innerHTML = '<div class="sim-dojo-shell"><div class="sim-dojo-bar">'
      + '<span class="sim-muted">⌨ 热键：<b class="sim-mono">Space</b> 播停 · <b class="sim-mono">长按Space</b> ⚡Turbo · <b class="sim-mono">→/Shift+→</b> 步进 · <b class="sim-mono">B/S/F</b> 下单 · <b class="sim-mono">P</b> 存档 · <b class="sim-mono">R</b> 换票</span>'
      + '<button type="button" class="sim-btn mini" data-bar-act="seat">👑 主线多票卡位</button></div>'
      + '<div class="sim-dojo-kline-wrap" data-slot="kline-host"></div></div>';
    container.querySelector('[data-bar-act="seat"]')?.addEventListener('click', () => startSession({ scenario: 'mainline_seat' }));
    klineHost = await mountEmbeddedV2(container.querySelector('[data-slot="kline-host"]'), {
      dataCache, storeOpts: { remoteSync: false, readUserPrefsOnce: true },
      customDrawer: { width: 320, lockOpen: true, keepInSplit: true, mount: (el, hApi) => dojoConsole.mount(el, hApi) },
      chromePolicy: { hideWatch: true, hideCompare: true, hideBack: true, hideSearch: true, blindMask: isBlindActive() },
      keyPolicy: { disableSpace: true, onArrowRight: (ev) => { if (!tabActive || !session || session.revealed) return; stopAuto(); stepByMode(ev && ev.shiftKey ? 10 : 1); } },
      onSubmitOrder: async ({ side, price, qty, order_type }) => submitDojoOrder({ side: String(side || 'BUY').toUpperCase(), price, qty, order_type: order_type || 'limit' }, false),
      onSubmitCondOrder: async ({ type, trigger_price, qty }) => { if (!getUid()) return; const res = await postDojo('/cond_order', { type, trigger_price, qty, note: 'kline_cost_drag' }); if (res && res.session) session = res.session; syncHostVisuals(); dojoConsole.render(); },
      code: isBlindActive() ? (getUid() || 'DOJO') : (session.display_code || getUid() || 'DOJO'), name: session.display_name || '盲测标的',
      period: trainView === 'intraday' ? 't' : 'd', viewMode: trainView === 'split' ? 'split' : 'single',
    });
    klineMounted = true;
    const st = klineHost.getStore && klineHost.getStore();
    if (st && typeof st.applySettings === 'function') st.applySettings({ tools: { cost: true, tpsl: true, bs: true } });
    syncHostVisuals(); return true;
  }
  async function startSession(extra = {}) {
    if (busy) return;
    stopAuto(); busy = true; revealData = null; pendingConfirm = null; seatAlloc = {}; stopLossInput = '';
    lastKlineTrades = []; lastIntraTrades = []; dataCache.invalidate(); dojoConsole.render();
    try {
      const tv = extra.train_view || trainView, bl = extra.blind !== undefined ? !!extra.blind : !!blindMode;
      const mode = extra.mode || (tv === 'intraday' || tv === 'split' ? tv : (bl ? 'blind' : 'free'));
      if (klineHost && bl) klineHost.setBlindMask(true, { name: '盲测标的', code: '', badge: '双盲 · 加载中' });
      const res = await api.post('/dojo/start', Object.assign({ scenario: extra.scenario || 'random_blind', blind: bl, mode, train_view: tv, filter_flat: filterFlat, base_pos_pct: isIntradayView() ? basePosPct : 0, initial_cash: initCash }, extra, { blind: bl }));
      session = (res && res.session) || res;
      if (session && !isSeatMode(session)) saveLastUid(getUid());
      if (isSeatMode(session)) { destroyKline(); renderSeatArena(); }
      else {
        const freshly = await ensureKlineMounted();
        if (!freshly) {
          syncHostVisuals();
          klineHost.setViewMode(trainView === 'split' ? 'split' : 'single');
          klineHost.setCode(isBlindActive() ? (getUid() || 'DOJO') : (session.display_code || getUid()), session.display_name || '盲测标的', { period: trainView === 'intraday' ? 't' : 'd' });
          syncHostVisuals(); await klineHost.refresh(false); syncHostVisuals();
        }
        dojoConsole.render();
      }
      emitToast('🥋 道场开局：' + ((session && (session.display_name || session.scenario_name)) || '就绪'));
    } catch (err) { emitToast('道场开局失败：' + extractErrorMessage(err)); }
    finally { busy = false; dojoConsole.render(); }
  }
  async function stepDojo(stepSpec) {
    if (!session || busy || session.revealed) return false;
    busy = true; pendingConfirm = null; dojoConsole.render();
    try {
      const res = await postDojo('/step', stepSpec);
      session = (res && res.session) || Object.assign({}, session, res);
      const evs = (res && res.events) || [];
      evs.forEach((e) => { if (e && e.type === 'cond_executed') emitToast('🎯 ' + (e.detail || '条件单触发成交')); });
      if (stepSpec.pass_action) emitToast('🛑 已记录克制空仓 PASS');
      const ended = evs.some((e) => e && e.type === 'end_of_session') || session.can_step === false;
      dataCache.invalidateLive(); syncHostVisuals();
      if (klineHost) await klineHost.refresh({ soft: true });
      if (ended && !getRv()) { busy = false; await revealDojo(); return false; }
      return !session.revealed;
    } catch (err) { stopAuto(); emitToast('步进失败：' + extractErrorMessage(err)); return false; }
    finally { busy = false; dojoConsole.render(); }
  }

  const stepByMode = (mult) => (!session || session.revealed) ? Promise.resolve(false)
    : (isIntradayView() ? stepDojo({ minutes: mult >= 10 ? 10 : 1 }) : stepDojo({ step: mult >= 10 ? '5d' : '1d' }));

  function scheduleAuto(gen, overrideMs) {
    if (gen !== playGen || (!autoPlay && !turboActive) || !session || session.revealed) {
      if (gen === playGen) { stopAuto(); dojoConsole.render(); }
      return;
    }
    playTimer = setTimeout(async () => {
      playTimer = null;
      if (gen !== playGen || (!autoPlay && !turboActive)) return;
      const ok = await stepByMode(1);
      if (ok && gen === playGen && (autoPlay || turboActive)) scheduleAuto(gen);
      else if (gen === playGen) { stopAuto(); dojoConsole.render(); }
    }, overrideMs != null ? overrideMs : (turboActive ? SPEED_MS.turbo : (SPEED_MS[autoSpeed] || 1100)));
  }
  function toggleAutoPlay() {
    if (!session || session.revealed) return;
    if (autoPlay || turboActive) { stopAuto(); dojoConsole.render(); return; }
    autoPlay = true; playGen += 1; dojoConsole.render(); scheduleAuto(playGen, 0);
  }
  function enterTurbo(prev) {
    if (!session || session.revealed) return;
    turboPrev = prev || { playing: autoPlay && !turboActive, speed: autoSpeed };
    turboActive = true; autoPlay = true; playGen += 1;
    if (playTimer) { clearTimeout(playTimer); playTimer = null; }
    dojoConsole.render(); scheduleAuto(playGen, 0);
  }
  function exitTurbo(prev) {
    if (!turboActive) return;
    const restore = prev || turboPrev;
    turboActive = false; turboPrev = null; playGen += 1;
    if (playTimer) { clearTimeout(playTimer); playTimer = null; }
    if (restore && SPEEDS.includes(restore.speed)) autoSpeed = restore.speed;
    autoPlay = Boolean(restore && restore.playing && session && !session.revealed);
    dojoConsole.render();
    if (autoPlay) scheduleAuto(playGen);
  }
  async function submitDojoOrder(req, forceOverride) {
    if (!session || busy || session.revealed) return;
    const body = Object.assign({ order_type: 'market', logic_tag: selectedLogic, in_plan: selectedLogic !== '计划外试探', stop_loss_1r: numOrNull(stopLossInput), force_override: !!forceOverride }, req);
    busy = true; dojoConsole.render();
    try {
      const res = await postDojo('/order', body);
      if (res && res.session) session = res.session;
      if (res && res.needs_confirm && !forceOverride) { pendingConfirm = { req, discipline: res.discipline || {} }; emitToast('🚨 触发纪律红线！请补设 1R 止损或强制确认'); }
      else if (res && res.ok === false) { pendingConfirm = null; emitToast('⚠ ' + ((res.match && res.match.reason) || res.reason || '撮合未成交')); }
      else { pendingConfirm = null; emitToast('✓ 道场' + (body.side === 'BUY' ? '买入' : '卖出') + '成交'); dataCache.invalidateLive(); syncHostVisuals(); if (klineHost) await klineHost.refresh({ soft: true }); }
    } catch (err) { emitToast('道场下单失败：' + extractErrorMessage(err)); }
    finally { busy = false; dojoConsole.render(); }
  }
  async function runSimplePost(sub, okMsg, errPrefix, fullReload) {
    if (!getUid()) return null;
    try {
      const res = await postDojo(sub, {});
      if (res && res.session) session = res.session;
      if (fullReload) { revealData = null; pendingConfirm = null; dataCache.invalidate(); }
      syncHostVisuals();
      if (fullReload && klineHost) await klineHost.refresh(false);
      dojoConsole.render();
      emitToast(typeof okMsg === 'function' ? okMsg(res) : okMsg);
      return res;
    } catch (err) { emitToast(errPrefix + extractErrorMessage(err)); return null; }
  }
  function cancelCondOrder(cid) { return cid && runSimplePost('/cond_order/' + encodeURIComponent(cid) + '/cancel', '✓ 已撤销条件单', '撤单失败：', false); }
  function saveCheckpoint() { return !busy && session && !session.revealed && runSimplePost('/checkpoint', (r) => '💾 已存档：' + ((r && r.checkpoint && r.checkpoint.label) || '快照已保存'), '存档失败：', false); }
  async function restoreCheckpoint() {
    if (!getUid() || busy) return;
    stopAuto(); busy = true;
    try { await runSimplePost('/restore', (r) => '↩ 已回档至：' + ((r && r.restored && r.restored.label) || '最近存档点'), '回档失败：', true); }
    finally { busy = false; dojoConsole.render(); }
  }
  async function revealDojo(allocations) {
    if (!getUid()) return;
    stopAuto(); busy = true; dojoConsole.render();
    try {
      const res = await postDojo('/reveal', allocations ? { allocations } : {});
      revealData = (res && (res.reveal || res.reveal_report)) || res;
      session = (res && res.session) || Object.assign({}, session, { revealed: true });
      pendingConfirm = null; saveLastUid('');
      if (isSeatMode(session)) renderSeatArena();
      else {
        dataCache.invalidate();
        if (klineHost && session.display_code) klineHost.setCode(session.display_code, session.display_name || session.display_code);
        syncHostVisuals();
        if (klineHost) await klineHost.refresh(false);
      }
      emitToast('🔓 真相已揭晓！后续真实走势已解锁至图表');
    } catch (err) { emitToast('揭晓失败：' + extractErrorMessage(err)); }
    finally { busy = false; dojoConsole.render(); }
  }
  async function saveToMistakeBook() {
    const body = buildDojoMistakePayload(getUid(), getRv());
    if (!body) { emitToast('当前会话暂无标的编码'); return; }
    try { await api.post('/mistakes', body); emitToast('📥 已收入个人错题本'); if (typeof onMistakeSaved === 'function') onMistakeSaved(); }
    catch (err) { emitToast('收入错题本失败：' + extractErrorMessage(err)); }
  }
  function renderSeatArena() {
    container.innerHTML = renderSeatArenaHtml(session, seatAlloc, getRv());
    container.onclick = async (ev) => {
      const btn = ev.target.closest('button');
      if (!btn || btn.disabled || btn.dataset.openKline) return;
      if (btn.dataset.seat) { seatAlloc[btn.dataset.seat] = Number(btn.dataset.pct || 0); renderSeatArena(); }
      else if (btn.dataset.seatAct === 'submit') {
        const alloc = {};
        Object.entries(seatAlloc).forEach(([k, v]) => { if (Number(v) > 0) alloc[k] = Number(v) / 100; });
        if (!Object.keys(alloc).length) { emitToast('请至少为 1 只候选股分配仓位'); return; }
        await postDojo('/step', { step: '5d', allocations: alloc }); await revealDojo(alloc);
      } else if (btn.dataset.seatAct === 'mistake') saveToMistakeBook();
      else if (btn.dataset.seatAct === 'again') startSession({ scenario: 'mainline_seat' });
      else if (btn.dataset.seatAct === 'back') startSession({ scenario: 'random_blind' });
    };
  }
  function onCaptureKeyDown(ev) {
    if (!tabActive || !session || isSeatMode(session) || isTypingTarget(ev) || hasBlockingPop() || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const k = String(ev.key || '').toLowerCase();
    const stop = () => { ev.preventDefault(); ev.stopImmediatePropagation(); };
    if (k === 'r') { stop(); startSession({ scenario: 'random_blind' }); return; }
    if (session.revealed) return;
    if (k === 'b') { stop(); submitDojoOrder({ side: 'BUY', position_pct: ev.shiftKey ? 1 : 0.5, order_type: 'market' }, false); }
    else if (k === 's') { stop(); submitDojoOrder({ side: 'SELL', position_pct: 0.5, order_type: 'market' }, false); }
    else if (k === 'f') { stop(); submitDojoOrder({ side: 'SELL', position_pct: 1, order_type: 'market' }, false); }
    else if (k === 'p') { stop(); saveCheckpoint(); }
    else if (/^[1-5]$/.test(k)) { const tag = LOGIC_TAGS[Number(k) - 1]; if (tag) { stop(); selectedLogic = tag.id; dojoConsole.render(); } }
  }
  if (typeof document !== 'undefined') document.addEventListener('keydown', onCaptureKeyDown, true);
  const shell = getSimShell();
  if (shell && typeof shell.registerHotkeyHandler === 'function') {
    unregShellHotkeys = shell.registerHotkeyHandler(20, {
      isActive: () => tabActive && !!session && !isSeatMode(session) && !session.revealed,
      togglePlay: () => toggleAutoPlay(),
      getState: () => ({ playing: autoPlay && !turboActive, speed: autoSpeed }),
      enterTurbo: (prev) => enterTurbo(prev),
      exitTurbo: (prev) => exitTurbo(prev),
      step: (opts) => { stopAuto(); stepByMode(opts && opts.fast ? 10 : 1); },
      fastStep: () => { stopAuto(); stepByMode(10); },
    });
  }
  async function load() {
    api.get('/dojo/scenarios').then((res) => {
      const items = (res && (res.scenarios || res.items)) || [];
      if (Array.isArray(items) && items.length) {
        scenarios = items.map((it) => { const fb = FALLBACK_SCENARIOS.find((x) => x.id === (it.id || it.scenario)) || {}; return { id: it.id || it.scenario, icon: fb.icon || '🥋', title: it.name || fb.title || it.id, desc: it.summary || fb.desc || '' }; });
        dojoConsole.render();
      }
    }).catch(() => {});
    if (session && !isSeatMode(session)) { await ensureKlineMounted(); return; }
    const savedUid = readLastUid();
    if (savedUid) {
      try {
        const res = await api.get('/dojo/' + encodeURIComponent(savedUid));
        const restored = res && res.session;
        if (restored && !restored.revealed && !isSeatMode(restored)) {
          session = restored; trainView = restored.train_view || 'kline'; blindMode = restored.blind !== false;
          await ensureKlineMounted(); dojoConsole.render(); return;
        }
      } catch (e) { saveLastUid(''); }
    }
    await startSession({ scenario: 'random_blind' });
  }
  return {
    load,
    setActive(on) { tabActive = Boolean(on); if (!tabActive) stopAuto(); },
    startMistakeRetest: (mistakeId) => startSession({ scenario: 'mistake_retest', mistake_id: mistakeId, blind: true }),
    hasActiveSession: () => !!session,
    destroy() {
      stopAuto();
      if (unregShellHotkeys) { unregShellHotkeys(); unregShellHotkeys = null; }
      if (typeof document !== 'undefined') document.removeEventListener('keydown', onCaptureKeyDown, true);
      dataCache.abortScope('main'); destroyKline();
    },
  };
}
