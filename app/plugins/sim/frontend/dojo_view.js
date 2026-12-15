// 模拟道场 · 原生 kline v2 嵌入式训练道场主控（K线/分时独立实例、双锁不吞单、交互让步、零事前止损阻断）
import { mountEmbeddedV2 } from '/plugins/kline/frontend/v2/index.js?v=0.9.72';
import { buildDojoMistakePayload, buildDojoOverlays, createDojoDataCache, mergeDojoTrades } from './dojo_data_cache.js';
import { FALLBACK_SCENARIOS, createDojoConsole, renderSeatArenaHtml } from './dojo_console.js';
import { LOGIC_TAGS, emitToast, extractErrorMessage, getSimShell, isTypingTarget } from './helpers.js';

const SPEEDS = [1, 2, 4];
const SPEED_MS = { 1: 1100, 2: 550, 4: 240, turbo_kline: 160, turbo_intraday: 110 };
const BLOCKING_SELS = [
  '#s-panel', '#ctx-menu', '#klv2-search', '#klv2-dialog',
  '#klv2-ctxmenu', '.klv2-ctxmenu', '#klv2-popover',
  '.klv2-drag-bar', '.klv2-tpsl-card', '.sim-modal-scrim:not([hidden])',
];
const isSeatMode = (s) => !!(s && (s.multi_stock || s.scenario === 'mainline_seat' || (Array.isArray(s.candidates) && s.candidates.length > 0)));
const hasBlockingPop = () => typeof document !== 'undefined' && BLOCKING_SELS.some((sel) => {
  const list = document.querySelectorAll(sel);
  for (let i = 0; i < list.length; i += 1) {
    const n = list[i];
    if (n && !n.hidden && n.style.display !== 'none' && !n.closest('[hidden]')) return true;
  }
  return false;
});

export function createDojoView({ container, api, fixedMode = 'kline', storageKey, onMistakeSaved }) {
  const mode = fixedMode === 'intraday' ? 'intraday' : 'kline';
  const isIntraday = mode === 'intraday';
  const lastKey = storageKey || ('v2.sim.lastDojoUid.' + mode);

  const readLastUid = () => { try { return typeof sessionStorage !== 'undefined' ? (sessionStorage.getItem(lastKey) || '') : ''; } catch (e) { return ''; } };
  const saveLastUid = (uid) => { try { if (typeof sessionStorage !== 'undefined') { if (uid) sessionStorage.setItem(lastKey, uid); else sessionStorage.removeItem(lastKey); } } catch (e) {} };

  let scenarios = FALLBACK_SCENARIOS.slice(), session = null, revealData = null;
  let blindMode = true, filterFlat = true, basePosPct = 0, initCash = 500000;
  let selectedLogic = '', seatAlloc = {};
  let autoPlay = false, autoSpeed = 1, turboActive = false, turboPrev = null, playTimer = null, playGen = 0;
  let stepping = false, stepPromise = null, ordering = false, starting = false;
  let tabActive = false, destroyed = false, sessionGen = 0;
  let klineHost = null, klineMounted = false, lastAppliedBlind = null, unregShellHotkeys = null;
  let lastKlineTrades = [], lastIntraTrades = [], lastIntraDate = '';

  const isBlindActive = () => Boolean(session && session.blind !== false && !session.revealed);
  const isChartInteracting = () => Boolean(klineHost && typeof klineHost.isInteracting === 'function' && klineHost.isInteracting());
  const getRv = () => revealData || (session && (session.reveal_report || session.reveal)) || null;
  const getUid = () => String((session && (session.uid || session.session_id)) || '');
  const postDojo = (sub, body) => api.post('/dojo/' + encodeURIComponent(getUid()) + sub, body || {});

  function stopAuto() {
    autoPlay = false; turboActive = false; turboPrev = null; playGen += 1;
    if (playTimer) { clearTimeout(playTimer); playTimer = null; }
  }
  function destroyKline() {
    if (klineHost) { try { klineHost.destroy(); } catch (e) {} klineHost = null; }
    klineMounted = false; lastAppliedBlind = null;
  }

  function syncHostVisuals(opts = {}) {
    if (destroyed || !klineHost || !session || isSeatMode(session)) return;
    const blind = isBlindActive();
    const ov = buildDojoOverlays(session, blind);
    if (opts.forceBlind || blind !== lastAppliedBlind) {
      lastAppliedBlind = blind;
      klineHost.setBlindMask(blind, ov.meta);
    }
    klineHost.setHeaderMeta(ov.meta);
    klineHost.setCostOverlay(ov.costOverlay);
    klineHost.setExtraLines(ov.extraLines);
    klineHost.setTrades(mergeDojoTrades(lastKlineTrades, lastIntraTrades, lastIntraDate));
  }

  const dataCache = createDojoDataCache(() => ({
    uid: getUid(), blindActive: isBlindActive(), revealed: Boolean(session && session.revealed),
    realCode: (!isBlindActive() && session && ((session.real_info && session.real_info.ts_code) || session.display_code)) || '',
    includePostReveal: Boolean(session && session.revealed),
    onData(kind, data) {
      if (destroyed || !data || typeof data !== 'object') return;
      if (kind === 'kline') lastKlineTrades = Array.isArray(data.trades) ? data.trades : [];
      else if (kind === 'intraday') {
        lastIntraTrades = Array.isArray(data.trades) ? data.trades : [];
        lastIntraDate = String(data.date || '').replace(/\D/g, '').slice(0, 8);
      }
    },
  }), api);

  const dojoConsole = createDojoConsole({
    getModel: () => ({
      fixedMode: mode, session, revealData: getRv(), scenarios, blindMode, filterFlat,
      basePosPct, initCash, selectedLogic, autoPlay, autoSpeed, turboActive, stepping, ordering, starting,
    }),
    actions: {
      onNextRandom: () => startSession({ scenario: 'random_blind', blind: blindMode }),
      onStartFreeStock: ({ tsCode, startDate }) => startSession({
        scenario: 'random_blind', blind: blindMode, ts_code: tsCode, start_date: startDate || undefined,
      }),
      onStartScenario: (scId) => startSession({ scenario: scId, blind: blindMode }),
      onToggleBlind: (on) => {
        blindMode = !!on;
        startSession({ scenario: (session && session.scenario) || 'random_blind', blind: blindMode });
      },
      onToggleFilterFlat: (on) => { filterFlat = !!on; dojoConsole.render(); },
      onToggleBasePos: (pct) => {
        basePosPct = Number(pct) || 0;
        const ri = (!blindMode && session && !session.blind && session.real_info) || null;
        startSession({
          scenario: 'random_blind', blind: blindMode,
          ts_code: ri ? ri.ts_code : undefined, start_date: ri ? ri.start_date : undefined, base_pos_pct: basePosPct,
        });
      },
      onStep: (mult) => { stopAuto(); stepByMode(mult); },
      onTogglePlay: toggleAutoPlay,
      onCycleSpeed: () => { autoSpeed = SPEEDS[(SPEEDS.indexOf(autoSpeed) + 1) % SPEEDS.length]; dojoConsole.render(); },
      onToggleTurbo: () => (turboActive ? exitTurbo(turboPrev) : enterTurbo()),
      onCheckpoint: saveCheckpoint,
      onRestore: restoreCheckpoint,
      onReveal: revealDojo,
      onPass: () => { if (!isIntraday) { stopAuto(); stepDojo({ step: '1d', pass_action: true }); } },
      onSelectLogic: (id) => { selectedLogic = (selectedLogic === id) ? '' : id; dojoConsole.render(); },
      onOrder: (side, ratio) => submitDojoOrder({ side, position_pct: ratio, order_type: 'market' }),
      onCancelCond: cancelCondOrder,
      onSaveMistake: saveToMistakeBook,
    },
  });

  async function ensureKlineMounted(myGen) {
    if (destroyed || myGen !== sessionGen || !container || !session || isSeatMode(session)) return false;
    if (klineMounted && klineHost && container.querySelector('.sim-dojo-kline-wrap')) return false;
    destroyKline();
    container.innerHTML = '<div class="sim-dojo-shell"><div class="sim-dojo-kline-wrap" data-slot="kline-host"></div></div>';
    const hostEl = container.querySelector('[data-slot="kline-host"]');
    const mounted = await mountEmbeddedV2(hostEl, {
      dataCache, storeOpts: { remoteSync: false, readUserPrefsOnce: true },
      customDrawer: { width: 320, lockOpen: true, keepInSplit: true, mount: (el, hApi) => dojoConsole.mount(el, hApi) },
      chromePolicy: { hideWatch: true, hideCompare: true, hideBack: true, hideSearch: true, hideSplit: true, blindMask: isBlindActive() },
      keyPolicy: {
        isActive: () => !destroyed && tabActive,
        disableSpace: true,
        onArrowRight: (ev) => {
          if (destroyed || !tabActive || !session || session.revealed || hasBlockingPop() || isChartInteracting()) return;
          stopAuto();
          if (isIntraday) stepByMode(ev && ev.shiftKey ? 10 : 1);
          else if (!ev || !ev.shiftKey) stepByMode(1);
        },
      },
      onSubmitOrder: async ({ side, price, qty, order_type }) => submitDojoOrder({
        side: String(side || 'BUY').toUpperCase(), price, qty, order_type: order_type || 'limit',
      }),
      onSubmitCondOrder: async ({ type, trigger_price, qty }) => submitCondOrder({ type, trigger_price, qty }),
      code: isBlindActive() ? (getUid() || 'DOJO') : (session.display_code || getUid() || 'DOJO'),
      name: session.display_name || '盲测标的',
      period: isIntraday ? 't' : 'd',
      viewMode: 'single',
    });
    if (destroyed || myGen !== sessionGen) {
      try { mounted.destroy(); } catch (e) {}
      return false;
    }
    klineHost = mounted;
    klineMounted = true;
    const st = klineHost.getStore && klineHost.getStore();
    if (st && typeof st.applySettings === 'function') st.applySettings({ tools: { cost: true, tpsl: true, bs: true } });
    syncHostVisuals({ forceBlind: true });
    return true;
  }

  async function startSession(extra = {}) {
    if (destroyed || starting) return;
    stopAuto();
    if (stepPromise) { try { await stepPromise; } catch (e) {} }
    if (destroyed) return;
    const myGen = ++sessionGen;
    starting = true; revealData = null; seatAlloc = {};
    lastKlineTrades = []; lastIntraTrades = []; dataCache.invalidate();
    dojoConsole.render();
    try {
      const bl = extra.blind !== undefined ? !!extra.blind : !!blindMode;
      const reqMode = isIntraday ? 'intraday' : (bl ? 'blind' : 'free');
      if (klineHost && bl) {
        lastAppliedBlind = true;
        klineHost.setBlindMask(true, { name: '盲测标的', code: '', badge: isIntraday ? '双盲分时 · 加载中' : '双盲 · 加载中' });
      }
      const payload = Object.assign({
        scenario: extra.scenario || 'random_blind',
        blind: bl,
        mode: reqMode,
        train_view: mode,
        t_plus_zero: isIntraday,
        filter_flat: filterFlat,
        base_pos_pct: isIntraday ? basePosPct : 0,
        initial_cash: initCash,
      }, extra, { blind: bl, mode: reqMode, train_view: mode, t_plus_zero: isIntraday });
      const res = await api.post('/dojo/start', payload);
      if (destroyed || myGen !== sessionGen) return;
      session = (res && res.session) || res;
      if (session && !isSeatMode(session)) saveLastUid(getUid());
      if (isSeatMode(session)) {
        destroyKline();
        renderSeatArena();
      } else {
        const freshly = await ensureKlineMounted(myGen);
        if (destroyed || myGen !== sessionGen) return;
        if (!freshly && klineHost) {
          klineHost.setViewMode('single');
          klineHost.setCode(
            isBlindActive() ? (getUid() || 'DOJO') : (session.display_code || getUid()),
            session.display_name || '盲测标的',
            { period: isIntraday ? 't' : 'd' },
          );
          syncHostVisuals({ forceBlind: true });
          await klineHost.refresh(false);
          if (destroyed || myGen !== sessionGen) return;
          syncHostVisuals();
        }
        dojoConsole.render();
      }
      emitToast((isIntraday ? '⚡ 分时训练开局：' : '📈 K线训练开局：') + ((session && (session.display_name || session.scenario_name)) || '就绪'));
    } catch (err) {
      if (!destroyed && myGen === sessionGen) emitToast('道场开局失败：' + extractErrorMessage(err));
    } finally {
      if (myGen === sessionGen) { starting = false; if (!destroyed) dojoConsole.render(); }
    }
  }

  async function stepDojo(stepSpec) {
    if (destroyed || !session || stepping || starting || ordering || session.revealed) return false;
    const myGen = sessionGen;
    stepping = true;
    const task = (async () => {
      try {
        const res = await postDojo('/step', stepSpec);
        if (destroyed || myGen !== sessionGen) return false;
        session = (res && res.session) || Object.assign({}, session, res);
        const evs = (res && res.events) || [];
        evs.forEach((e) => {
          if (e && e.type === 'cond_executed') emitToast('🎯 ' + (e.detail || '条件单触发成交'));
          else if (e && e.type === 'limit_filled') emitToast('✓ ' + (e.detail || '限价挂单已成交'));
        });
        if (stepSpec.pass_action) emitToast('🛑 已记录克制空仓 PASS');
        const ended = evs.some((e) => e && e.type === 'end_of_session') || session.can_step === false;
        dataCache.invalidateLive();
        if (klineHost) await klineHost.refresh({ soft: true });
        if (destroyed || myGen !== sessionGen) return false;
        syncHostVisuals();
        dojoConsole.render();
        if (ended && !getRv()) {
          stepping = false;
          if (stepPromise === task) stepPromise = null;
          await revealDojo();
          return false;
        }
        return !session.revealed;
      } catch (err) {
        if (!destroyed && myGen === sessionGen) {
          stopAuto();
          emitToast('步进失败：' + extractErrorMessage(err));
        }
        return false;
      } finally {
        stepping = false;
        if (stepPromise === task) stepPromise = null;
        if (!destroyed && myGen === sessionGen) dojoConsole.render();
      }
    })();
    stepPromise = task;
    return task;
  }

  const stepByMode = (mult) => {
    if (destroyed || !session || session.revealed) return Promise.resolve(false);
    return isIntraday ? stepDojo({ minutes: mult >= 10 ? 10 : 1 }) : stepDojo({ step: '1d' });
  };

  function scheduleAuto(gen, overrideMs) {
    if (destroyed || !tabActive || gen !== playGen || (!autoPlay && !turboActive) || !session || session.revealed) {
      if (gen === playGen) { stopAuto(); if (!destroyed) dojoConsole.render(); }
      return;
    }
    const turboMs = isIntraday ? SPEED_MS.turbo_intraday : SPEED_MS.turbo_kline;
    const delay = overrideMs != null ? overrideMs : (turboActive ? turboMs : (SPEED_MS[autoSpeed] || 1100));
    playTimer = setTimeout(async () => {
      playTimer = null;
      if (destroyed || !tabActive || gen !== playGen || (!autoPlay && !turboActive)) return;
      if (ordering || starting || hasBlockingPop() || isChartInteracting()) {
        scheduleAuto(gen, 250);
        return;
      }
      const ok = await stepByMode(1);
      if (destroyed || gen !== playGen) return;
      if (ok && (autoPlay || turboActive)) scheduleAuto(gen);
      else if (!ok) { stopAuto(); dojoConsole.render(); }
    }, delay);
  }

  function toggleAutoPlay() {
    if (destroyed || !session || session.revealed) return;
    if (autoPlay || turboActive) { stopAuto(); dojoConsole.render(); return; }
    autoPlay = true; playGen += 1; dojoConsole.render(); scheduleAuto(playGen, 0);
  }
  function enterTurbo(prev) {
    if (destroyed || !session || session.revealed) return;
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
    autoPlay = Boolean(restore && restore.playing && session && !session.revealed && tabActive && !destroyed);
    if (!destroyed) dojoConsole.render();
    if (autoPlay) scheduleAuto(playGen);
  }

  async function submitDojoOrder(req) {
    if (destroyed || !session || starting || session.revealed) return false;
    if (autoPlay || turboActive) { stopAuto(); dojoConsole.render(); }
    if (stepPromise) { try { await stepPromise; } catch (e) {} }
    if (destroyed || !session || starting || ordering || session.revealed) return false;
    const myGen = sessionGen;
    const body = Object.assign({
      order_type: 'market',
      logic_tag: selectedLogic,
      in_plan: selectedLogic !== '计划外试探',
    }, req);
    ordering = true; dojoConsole.render();
    try {
      const res = await postDojo('/order', body);
      if (destroyed || myGen !== sessionGen) return false;
      if (res && res.session) session = res.session;
      if (res && res.ok === false) {
        emitToast('⚠ ' + ((res.match && res.match.reason) || res.reason || '撮合未成交'));
        return false;
      }
      const status = String((res && (res.status || (res.match && res.match.status))) || 'OK').toUpperCase();
      const sideTxt = String(body.side || 'BUY').toUpperCase() === 'BUY' ? '买入' : '卖出';
      emitToast(status === 'PENDING' ? ('✓ 限价' + sideTxt + '已挂单排队') : ('✓ ' + sideTxt + '已成交'));
      dataCache.invalidateLive();
      if (klineHost) await klineHost.refresh({ soft: true });
      if (destroyed || myGen !== sessionGen) return false;
      syncHostVisuals();
      return true;
    } catch (err) {
      if (!destroyed) emitToast('道场下单失败：' + extractErrorMessage(err));
      return false;
    } finally {
      ordering = false;
      if (!destroyed && myGen === sessionGen) dojoConsole.render();
    }
  }

  async function submitCondOrder({ type, trigger_price, qty }) {
    if (destroyed || !getUid() || starting || (session && session.revealed)) return false;
    if (autoPlay || turboActive) { stopAuto(); dojoConsole.render(); }
    if (stepPromise) { try { await stepPromise; } catch (e) {} }
    if (destroyed || !getUid() || ordering || (session && session.revealed)) return false;
    const myGen = sessionGen;
    ordering = true;
    try {
      const res = await postDojo('/cond_order', { type, trigger_price, qty, note: 'kline_cost_drag' });
      if (destroyed || myGen !== sessionGen) return false;
      if (res && res.ok === false) { emitToast('⚠ ' + (res.reason || '条件单设置失败')); return false; }
      if (res && res.session) session = res.session;
      syncHostVisuals();
      dojoConsole.render();
      return true;
    } catch (err) {
      if (!destroyed) emitToast('设置条件单失败：' + extractErrorMessage(err));
      return false;
    } finally {
      ordering = false;
      if (!destroyed && myGen === sessionGen) dojoConsole.render();
    }
  }

  async function runSimplePost(sub, okMsg, errPrefix, fullReload) {
    if (destroyed || !getUid()) return null;
    const myGen = sessionGen;
    try {
      const res = await postDojo(sub, {});
      if (destroyed || myGen !== sessionGen) return null;
      if (res && res.session) session = res.session;
      if (fullReload) { revealData = null; dataCache.invalidate(); }
      if (fullReload && klineHost) await klineHost.refresh(false);
      if (destroyed || myGen !== sessionGen) return null;
      syncHostVisuals({ forceBlind: !!fullReload });
      if (!destroyed && myGen === sessionGen) {
        dojoConsole.render();
        emitToast(typeof okMsg === 'function' ? okMsg(res) : okMsg);
      }
      return res;
    } catch (err) {
      if (!destroyed) emitToast(errPrefix + extractErrorMessage(err));
      return null;
    }
  }

  function cancelCondOrder(cid) { return cid && runSimplePost('/cond_order/' + encodeURIComponent(cid) + '/cancel', '✓ 已撤销条件单', '撤单失败：', false); }
  async function saveCheckpoint() {
    if (destroyed || starting || ordering || !session || session.revealed) return null;
    if (stepPromise) { try { await stepPromise; } catch (e) {} }
    if (destroyed || !session || session.revealed) return null;
    return runSimplePost('/checkpoint', (r) => '💾 已存档：' + ((r && r.checkpoint && r.checkpoint.label) || '快照已保存'), '存档失败：', false);
  }
  async function restoreCheckpoint() {
    if (destroyed || !getUid() || starting || ordering) return;
    stopAuto();
    if (stepPromise) { try { await stepPromise; } catch (e) {} }
    if (destroyed || !getUid()) return;
    starting = true; dojoConsole.render();
    try { await runSimplePost('/restore', (r) => '↩ 已回档至：' + ((r && r.restored && r.restored.label) || '最近存档点'), '回档失败：', true); }
    finally { starting = false; if (!destroyed) dojoConsole.render(); }
  }
  async function revealDojo(allocations) {
    if (destroyed || !getUid() || starting) return;
    stopAuto();
    if (stepPromise) { try { await stepPromise; } catch (e) {} }
    if (destroyed || !getUid()) return;
    const myGen = sessionGen;
    starting = true; dojoConsole.render();
    try {
      const res = await postDojo('/reveal', allocations ? { allocations } : {});
      if (destroyed || myGen !== sessionGen) return;
      revealData = (res && (res.reveal || res.reveal_report)) || res;
      session = (res && res.session) || Object.assign({}, session, { revealed: true });
      saveLastUid('');
      if (isSeatMode(session)) renderSeatArena();
      else {
        dataCache.invalidate();
        if (klineHost && session.display_code) klineHost.setCode(session.display_code, session.display_name || session.display_code);
        syncHostVisuals({ forceBlind: true });
        if (klineHost) await klineHost.refresh(false);
        if (!destroyed && myGen === sessionGen) syncHostVisuals();
      }
      if (!destroyed && myGen === sessionGen) emitToast('🔓 真相已揭晓！后续真实走势已解锁至图表');
    } catch (err) {
      if (!destroyed) emitToast('揭晓失败：' + extractErrorMessage(err));
    } finally {
      if (myGen === sessionGen) { starting = false; if (!destroyed) dojoConsole.render(); }
    }
  }
  async function saveToMistakeBook() {
    const body = buildDojoMistakePayload(getUid(), getRv());
    if (!body) { emitToast('当前会话暂无标的编码'); return; }
    try { await api.post('/mistakes', body); emitToast('📥 已收入个人错题本'); if (typeof onMistakeSaved === 'function') onMistakeSaved(); }
    catch (err) { emitToast('收入错题本失败：' + extractErrorMessage(err)); }
  }
  function renderSeatArena() {
    if (destroyed || !container) return;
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
    if (destroyed || !tabActive || !session || (container && container.closest && container.closest('[hidden]')) || isSeatMode(session) || isTypingTarget(ev) || hasBlockingPop() || isChartInteracting() || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const k = String(ev.key || '').toLowerCase();
    const stop = () => { ev.preventDefault(); ev.stopImmediatePropagation(); };
    if (k === 'r') { stop(); startSession({ scenario: 'random_blind' }); return; }
    if (session.revealed) return;
    if (k === 'b') { stop(); submitDojoOrder({ side: 'BUY', position_pct: ev.shiftKey ? 1 : 0.5, order_type: 'market' }); }
    else if (k === 's') { stop(); submitDojoOrder({ side: 'SELL', position_pct: 0.5, order_type: 'market' }); }
    else if (k === 'f') { stop(); submitDojoOrder({ side: 'SELL', position_pct: 1, order_type: 'market' }); }
    else if (k === 'p') { stop(); saveCheckpoint(); }
    else if (/^[1-5]$/.test(k)) { const tag = LOGIC_TAGS[Number(k) - 1]; if (tag) { stop(); selectedLogic = (selectedLogic === tag.id) ? '' : tag.id; dojoConsole.render(); } }
  }
  if (typeof document !== 'undefined') document.addEventListener('keydown', onCaptureKeyDown, true);
  const shell = getSimShell();
  if (shell && typeof shell.registerHotkeyHandler === 'function') {
    unregShellHotkeys = shell.registerHotkeyHandler(20, {
      isActive: () => !destroyed && tabActive && !!session && !isSeatMode(session) && !session.revealed && !hasBlockingPop() && !isChartInteracting(),
      togglePlay: () => {
        if (isIntraday) { toggleAutoPlay(); return; }
        if (autoPlay || turboActive) { stopAuto(); dojoConsole.render(); }
        else stepByMode(1);
      },
      getState: () => ({ playing: autoPlay && !turboActive, speed: autoSpeed }),
      enterTurbo: (prev) => enterTurbo(prev),
      exitTurbo: (prev) => exitTurbo(prev),
      step: (opts) => {
        if (hasBlockingPop() || isChartInteracting()) return;
        stopAuto();
        stepByMode(isIntraday && opts && opts.fast ? 10 : 1);
      },
      fastStep: () => {
        if (!isIntraday || hasBlockingPop() || isChartInteracting()) return;
        stopAuto();
        stepByMode(10);
      },
    });
  }
  async function load() {
    if (destroyed) return;
    api.get('/dojo/scenarios').then((res) => {
      if (destroyed) return;
      const items = (res && (res.scenarios || res.items)) || [];
      if (Array.isArray(items) && items.length) {
        scenarios = items.map((it) => {
          const fb = FALLBACK_SCENARIOS.find((x) => x.id === (it.id || it.scenario)) || {};
          return { id: it.id || it.scenario, icon: fb.icon || '🥋', title: it.name || fb.title || it.id, desc: it.summary || fb.desc || '' };
        });
        dojoConsole.render();
      }
    }).catch(() => {});
    if (session && !isSeatMode(session)) { await ensureKlineMounted(sessionGen); return; }
    const savedUid = readLastUid();
    if (savedUid) {
      const myGen = ++sessionGen;
      try {
        const res = await api.get('/dojo/' + encodeURIComponent(savedUid));
        if (destroyed || myGen !== sessionGen) return;
        const restored = res && res.session;
        const rView = String((restored && restored.train_view) || 'kline');
        const modeOk = isIntraday ? (rView === 'intraday' || rView === 'split') : (rView === 'kline');
        if (restored && !restored.revealed && !isSeatMode(restored) && modeOk) {
          session = restored;
          blindMode = restored.blind !== false;
          basePosPct = (isIntraday && restored.t_cost && restored.t_cost.enabled) ? 50 : 0;
          await ensureKlineMounted(myGen);
          if (!destroyed && myGen === sessionGen) dojoConsole.render();
          return;
        }
      } catch (e) { saveLastUid(''); }
    }
    if (!destroyed) await startSession({ scenario: 'random_blind' });
  }
  return {
    load,
    setActive(on) {
      tabActive = Boolean(on);
      if (!tabActive) { stopAuto(); if (!destroyed) dojoConsole.render(); }
      else if (klineMounted && typeof window !== 'undefined' && typeof requestAnimationFrame === 'function') {
        requestAnimationFrame(() => { if (!destroyed && tabActive) window.dispatchEvent(new Event('resize')); });
      }
    },
    startMistakeRetest: (mistakeId) => startSession({ scenario: 'mistake_retest', mistake_id: mistakeId, blind: true }),
    hasActiveSession: () => !!session,
    destroy() {
      destroyed = true;
      sessionGen += 1;
      stopAuto();
      if (unregShellHotkeys) { unregShellHotkeys(); unregShellHotkeys = null; }
      if (typeof document !== 'undefined') document.removeEventListener('keydown', onCaptureKeyDown, true);
      dataCache.abortScope('main');
      destroyKline();
    },
  };
}
