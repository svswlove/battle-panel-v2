// 面板 v2 壳 · 可插拔时光机桥（顶层 Chrono HUD、1m 平滑步进、Space/→ 热键、侧栏沉底锁标与宇宙头透传）
// 铁律：仅在 /_plugins 中存在已启用的 sim 插件时激活；禁用/卸载时零请求、零 DOM 残留、零监听、原样透传 fetch。
import { createSimHotkeyController } from './shell_sim_hotkeys.js';

export const SIM_SS_KEY = 'v2.sim.replaySession';
export const SIM_UNIVERSE_LS_KEY = 'v2.sim.activeUniverse';
export const DEFAULT_LOCKED_PLUGINS = ['concept', 'valuation', 'ops', 'daxiao'];
export const AUTOPLAY_SPEEDS = [0.5, 1, 2];
export const AUTOPLAY_CFG = { 0.5: { minutes: 1, delayMs: 2400 }, 1: { minutes: 1, delayMs: 1200 }, 2: { minutes: 1, delayMs: 600 }, turbo: { minutes: 1, delayMs: 120, fast: true } };
const HUD_ID = 'sim-chrono-hud', ALERT_POP_ID = 'sim-alert-toast', SEP_CLS = 'rail-sim-sep', LOCK_ICO_CLS = 'rail-lock-ico';
const NOTE_LOCK_MSG = '🔒 全景模拟模式下已锁定标注功能';
const TIER_LABELS = { full_fidelity: '满血20日', campaign_65d: '65日战役', dojo_2y: '2年道场' };
const JSON_HEADERS = { Accept: 'application/json', 'Content-Type': 'application/json' };
const HUD_MARKUP = '<div class="sim-hud-meta"><span class="sim-hud-badge">REPLAY</span><span class="sim-hud-turbo-ind" data-sim-field="turbo" hidden>⚡ TURBO</span>'
  + '<span class="sim-hud-clock" data-sim-field="clock">—</span><span class="sim-hud-phase" data-sim-field="phase">盘中</span><span class="sim-hud-tier" data-sim-field="tier">时光回放</span></div>'
  + '<div class="sim-hud-steps"><button type="button" class="sim-hud-btn" data-sim-step="1" title="单步推进 1 分钟（→）">+1m</button><button type="button" class="sim-hud-btn" data-sim-step="5">+5m</button>'
  + '<button type="button" class="sim-hud-btn" data-sim-target="10:00:00">10:00</button><button type="button" class="sim-hud-btn" data-sim-target="13:00:00">13:00</button>'
  + '<button type="button" class="sim-hud-btn" data-sim-target="14:30:00">14:30</button><button type="button" class="sim-hud-btn" data-sim-target="15:00:00">15:00</button>'
  + '<button type="button" class="sim-hud-btn is-anomaly" data-sim-act="jump_anomaly" title="跳转至下一次异动分钟">⚡异动</button>'
  + '<span class="sim-hud-playgrp"><button type="button" class="sim-hud-btn" data-sim-act="autoplay" aria-pressed="false" title="播放/暂停（短按 Space）">▶ 自动</button>'
  + '<button type="button" class="sim-hud-btn is-speed" data-sim-act="speed" title="切换倍速（0.5x / 1x / 2x）">1x</button>'
  + '<button type="button" class="sim-hud-btn is-turbo" data-sim-act="turbo" aria-pressed="false" title="极速流逝 +1m/120ms（长按 Space）">⚡</button></span></div>'
  + '<div class="sim-hud-flow"><button type="button" class="sim-hud-btn is-reveal" data-sim-act="reveal">🔓 破壁揭晓</button><button type="button" class="sim-hud-btn is-next" data-sim-act="next_day" disabled>⏭ 下一日</button></div>'
  + '<div class="sim-hud-right"><button type="button" class="sim-hud-ledger" data-sim-act="open_sim" title="前往模拟道场查看战役账本">'
  + '<span class="sim-hud-kv">净值 <b data-sim-field="equity">—</b></span><span class="sim-hud-kv" data-sim-field="pnl">—</span><span class="sim-hud-kv">持仓 <b data-sim-field="pos">0</b></span></button>'
  + '<button type="button" class="sim-hud-exit" data-sim-act="exit">⏏ 返回实盘</button></div>';

export const isSimPluginEnabled = (plugins) => Array.isArray(plugins) && plugins.some((p) => !!(p && p.id === 'sim' && p.enabled !== false));
export function normalizeSimTime(raw) {
  const s = String(raw || '').trim();
  if (/^\d{2}:\d{2}:\d{2}$/.test(s)) return s;
  if (/^\d{2}:\d{2}$/.test(s)) return s + ':00';
  const d = s.replace(/\D/g, '');
  return d.length === 4 ? (d.slice(0, 2) + ':' + d.slice(2, 4) + ':00') : (d.length >= 6 ? (d.slice(0, 2) + ':' + d.slice(2, 4) + ':' + d.slice(4, 6)) : '09:30:00');
}
export const formatSimDate = (d8) => { const s = String(d8 || '').replace(/\D/g, '').slice(0, 8); return s.length === 8 ? (s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8)) : (s || '----'); };
export function phaseMetaOf(asOfTime, reveal, overrideLabel) {
  if (reveal) return { cls: 'is-reveal', label: '已揭晓' };
  const t = normalizeSimTime(asOfTime), cls = t >= '15:00:00' ? 'is-close' : (t < '09:30:00' ? 'is-pre' : 'is-live');
  return { cls, label: overrideLabel ? String(overrideLabel) : (t < '09:30:00' ? '盘前' : (t < '15:00:00' ? '盘中' : '已收盘')) };
}
const finiteOrNull = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const fmtEquity = (v) => { const n = finiteOrNull(v); return n === null ? '—' : (Math.abs(n) >= 1e5 ? ((n / 1e4).toFixed(2) + '万') : n.toFixed(Math.abs(n) >= 100 ? 0 : 3)); };
const fmtPct = (v) => { const n = finiteOrNull(v); return n === null ? '—' : ((n > 0 ? '+' : '') + n.toFixed(2) + '%'); };
const escHtml = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export function normalizeSimSession(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const s = (raw.session && typeof raw.session === 'object') ? Object.assign({}, raw, raw.session) : raw;
  const sessionId = String(s.session_id || s.id || s.uid || '').trim(), asOfDate = String(s.as_of_date || s.trade_date || s.date || '').replace(/\D/g, '').slice(0, 8);
  if (!sessionId && !asOfDate) return null;
  const asOfTime = normalizeSimTime(s.as_of_time || s.sim_time || s.time || '09:30:00'), reveal = Boolean(s.reveal || s.revealed || s.is_revealed);
  const locked = Array.isArray(s.locked_plugins) ? s.locked_plugins.map((x) => String(x || '').trim()).filter(Boolean) : DEFAULT_LOCKED_PLUGINS.slice();
  const acct = (s.account && typeof s.account === 'object') ? s.account : ((s.ledger && typeof s.ledger === 'object') ? s.ledger : s);
  const equity = finiteOrNull(acct.nav ?? acct.equity ?? acct.total_equity ?? acct.total_assets ?? s.nav ?? s.equity);
  const dayPnlPct = finiteOrNull(acct.day_pnl_pct ?? acct.daily_pnl_pct ?? acct.pnl_pct ?? acct.return_pct ?? s.day_pnl_pct ?? s.pnl_pct);
  let posCount = finiteOrNull(acct.position_count ?? acct.positions_count ?? s.position_count ?? s.positions_count);
  if (posCount === null) { const pos = acct.positions ?? s.positions; posCount = Array.isArray(pos) ? pos.length : (pos && typeof pos === 'object' ? Object.keys(pos).length : 0); }
  const tierKey = String(s.window_tier || s.fidelity || s.tier || '').trim(), tierLabel = String(s.window_label || s.tier_label || TIER_LABELS[tierKey] || '时光回放').trim();
  const phase = phaseMetaOf(asOfTime, reveal, s.phase_label);
  return Object.assign({}, s, {
    session_id: sessionId, as_of_date: asOfDate, as_of_time: asOfTime, reveal, locked_plugins: locked, tier_label: tierLabel, phase_label: phase.label, phase_cls: phase.cls,
    can_next_day: s.can_next_day != null ? Boolean(s.can_next_day) : reveal, ledger_equity: equity, ledger_day_pnl_pct: dayPnlPct, ledger_positions: Math.max(0, Math.round(posCount || 0)),
  });
}
export function buildClockChangeDetail(nextSess, prevSess) {
  const cur = nextSess ? Object.assign({}, nextSess) : null, prev = prevSess ? Object.assign({}, prevSess) : null;
  const curD = cur ? cur.as_of_date : '', prevD = prev ? prev.as_of_date : '', curT = cur ? cur.as_of_time : '', prevT = prev ? prev.as_of_time : '';
  return { session: cur, prev, dateChanged: curD !== prevD || (!!cur !== !!prev) || ((cur ? cur.session_id : '') !== (prev ? prev.session_id : '')), timeChanged: curT !== prevT || curD !== prevD || (!!cur !== !!prev), revealChanged: (cur ? !!cur.reveal : false) !== (prev ? !!prev.reveal : false), silent: true };
}

function parseSameOriginPath(input, baseOrigin) {
  const rawUrl = typeof input === 'string' ? input : (input instanceof URL ? input.href : (input && typeof input.url === 'string' ? input.url : ''));
  if (!rawUrl) return null;
  const origin = (baseOrigin && baseOrigin !== 'null') ? baseOrigin : 'http://localhost';
  try { const parsed = new URL(rawUrl, origin); return parsed.origin === origin ? (parsed.pathname || '') : null; } catch (err) { return null; }
}
export function shouldInterceptSimUrl(input, baseOrigin) { const p = parseSameOriginPath(input, baseOrigin); return !!p && p.startsWith('/api/') && p !== '/api/p/sim' && !p.startsWith('/api/p/sim/'); }
export function shouldAttachUniverseHeader(input, baseOrigin) { const p = parseSameOriginPath(input, baseOrigin); return !!p && /^\/api\/(?:ledger|order|condition|trades|paper_account)(?:\/|$)/.test(p); }
export function isReplayOrderMutationPath(input, baseOrigin) { const p = parseSameOriginPath(input, baseOrigin); return !!p && /^\/api\/(?:order\/(?:place|cancel)|condition\/(?:add|cancel))(?:\/|$)/.test(p); }
function cloneMergedHeaders(input, init) {
  const h = new Headers();
  if (input && typeof input === 'object' && input.headers) new Headers(input.headers).forEach((v, k) => h.set(k, v));
  if (init && init.headers) new Headers(init.headers).forEach((v, k) => h.set(k, v));
  return h;
}
export function buildSimHeaders(session, input, init) {
  const h = cloneMergedHeaders(input, init);
  if (session.session_id) h.set('X-Sim-Session', String(session.session_id));
  if (session.as_of_date) h.set('X-Sim-Date', String(session.as_of_date));
  if (session.as_of_time) h.set('X-Sim-Time', String(session.as_of_time));
  h.set('X-Sim-Reveal', session.reveal ? '1' : '0');
  return h;
}
export function createSimFetchWrapper({ rawFetch, isEnabled, isReplay, getSession, getUniverse, getOrigin, onReplayOrderMutation }) {
  return function simInterceptedFetch(input, init) {
    if (!isEnabled()) return arguments.length < 2 ? rawFetch(input) : rawFetch(input, init);
    const origin = typeof getOrigin === 'function' ? getOrigin() : 'http://localhost';
    if (isReplay()) {
      const sess = getSession();
      if (!sess || !shouldInterceptSimUrl(input, origin)) return arguments.length < 2 ? rawFetch(input) : rawFetch(input, init);
      const method = String((init && init.method) || (input && typeof input === 'object' && input.method) || 'GET').toUpperCase();
      const prom = rawFetch(input, Object.assign({}, init || {}, { headers: buildSimHeaders(sess, input, init), cache: 'no-store' }));
      if (method === 'POST' && typeof onReplayOrderMutation === 'function' && isReplayOrderMutationPath(input, origin)) {
        Promise.resolve(prom).then((res) => { if (res && res.ok) onReplayOrderMutation(); }).catch(() => {});
      }
      return prom;
    }
    const uid = typeof getUniverse === 'function' ? String(getUniverse() || '').trim() : '';
    if (!uid || !shouldAttachUniverseHeader(input, origin)) return arguments.length < 2 ? rawFetch(input) : rawFetch(input, init);
    const headers = cloneMergedHeaders(input, init); if (!headers.has('X-Sim-Universe')) headers.set('X-Sim-Universe', uid);
    return rawFetch(input, Object.assign({}, init || {}, { headers, cache: 'no-store' }));
  };
}

export function createSimShellBridge({ el, state, selectCard, syncNavActive, toast, env } = {}) {
  const cfgEnv = env || {}, notify = typeof toast === 'function' ? toast : () => {};
  const win = cfgEnv.win !== undefined ? cfgEnv.win : (typeof window !== 'undefined' ? window : null);
  const doc = cfgEnv.doc !== undefined ? cfgEnv.doc : (typeof document !== 'undefined' ? document : null);
  const storage = cfgEnv.storage !== undefined ? cfgEnv.storage : (typeof sessionStorage !== 'undefined' ? sessionStorage : null);
  const ls = cfgEnv.localStorage !== undefined ? cfgEnv.localStorage : ((win && win.localStorage) ? win.localStorage : (typeof localStorage !== 'undefined' ? localStorage : null));
  const loc = cfgEnv.loc !== undefined ? cfgEnv.loc : (typeof location !== 'undefined' ? location : null);
  let simEnabled = false, session = null, activeUniverse = '', railModified = false, hudEl = null, hudRO = null, alertEl = null, alertTimer = null, lastDashSlot = null;
  let busy = false, hudLocking = false, lastHudH = 0, exiting = false, pendingFlush = false, pendingPlayKick = 0, hudLedgerSyncing = false, flushInflight = null;
  let autoPlaying = false, autoSpeed = 1, turboActive = false, turboPrev = null, autoTimer = null, playGen = 0, lastClockPromises = [];
  let origFetch = null, wrappedFetch = null, railClickBound = false, utilClickBound = false, dashSlotBound = false, dashSlotLoaded = false, hotkeyCtl = null, unregHudHotkeys = null;
  const cacheClearers = new Set(), dashSlotHandlers = new Set(), noteLockEls = new Set();
  const getOrigin = () => ((loc && loc.origin && loc.origin !== 'null') ? loc.origin : 'http://localhost');
  const isReplay = () => simEnabled && !!session, getSession = () => (session ? Object.assign({}, session) : null), getActiveUniverse = () => activeUniverse;
  const isCardLocked = (cardKey) => !!(isReplay() && session && cardKey && (session.locked_plugins || DEFAULT_LOCKED_PLUGINS).includes(String(cardKey).split('::')[0]));

  function setRootStyle(prop, val) {
    const st = doc && doc.documentElement && doc.documentElement.style; if (!st) return;
    if (val == null) { if (typeof st.removeProperty === 'function') st.removeProperty(prop); } else if (typeof st.setProperty === 'function') st.setProperty(prop, val);
  }
  function syncHudHeight() {
    if (!isReplay() || !hudEl || hudEl.hidden) { if (lastHudH) { lastHudH = 0; setRootStyle('--sim-hud-h', null); } return; }
    const r = typeof hudEl.getBoundingClientRect === 'function' ? hudEl.getBoundingClientRect() : null;
    const h = Math.ceil((r && r.height) || hudEl.offsetHeight || 42);
    if (h !== lastHudH) { lastHudH = h; setRootStyle('--sim-hud-h', h + 'px'); }
  }
  function rawFetchCall(input, init) {
    const fn = cfgEnv.fetch || origFetch || (win && win.fetch);
    if (typeof fn !== 'function') return Promise.reject(new Error('fetch unavailable'));
    return cfgEnv.fetch ? (arguments.length < 2 ? fn(input) : fn(input, init)) : (arguments.length < 2 ? fn.call(win, input) : fn.call(win, input, init));
  }
  const postJson = (url, body) => rawFetchCall(url, { method: 'POST', headers: JSON_HEADERS, cache: 'no-store', body: JSON.stringify(body || {}) });
  const persistSession = (sess) => { if (!storage) return; try { if (sess) storage.setItem(SIM_SS_KEY, JSON.stringify(sess)); else storage.removeItem(SIM_SS_KEY); } catch (err) { /* 忽略 */ } };
  const readStoredSession = () => { if (!storage) return null; try { const raw = storage.getItem(SIM_SS_KEY); return raw ? normalizeSimSession(JSON.parse(raw)) : null; } catch (err) { return null; } };
  const persistUniverse = (uid) => { if (!ls) return; try { const c = String(uid || '').trim(); if (c) ls.setItem(SIM_UNIVERSE_LS_KEY, c); else ls.removeItem(SIM_UNIVERSE_LS_KEY); } catch (err) { /* 忽略 */ } };
  const readStoredUniverse = () => { if (!ls) return ''; try { return String(ls.getItem(SIM_UNIVERSE_LS_KEY) || '').trim(); } catch (err) { return ''; } };
  async function fetchActiveSession(sid) {
    const res = await rawFetchCall('/api/p/sim/replay/active' + (sid ? ('?session_id=' + encodeURIComponent(sid)) : ''), { headers: { Accept: 'application/json' }, cache: 'no-store' });
    if (!res || !res.ok) return null;
    const data = await res.json();
    return (data && data.active !== false && data.ok !== false) ? normalizeSimSession(data.session || data) : null;
  }
  const simClockKey = (s) => (!s ? '' : ((s.as_of_date || '') + '|' + normalizeSimTime(s.as_of_time) + '|' + (s.reveal ? '1' : '0')));
  async function refreshHudLedgerSilent() {
    if (!isReplay() || !session || hudLedgerSyncing) return;
    const sid = session.session_id; hudLedgerSyncing = true;
    try { const liveSess = await fetchActiveSession(sid); if (liveSess && isReplay() && session && session.session_id === sid && simClockKey(liveSess) >= simClockKey(session)) updateSession(liveSess, { silent: true }); }
    catch (err) { /* 静默同步失败不打扰下单 */ } finally { hudLedgerSyncing = false; }
  }
  function installFetchInterceptor() {
    if (!win || wrappedFetch || typeof (cfgEnv.fetch || win.fetch) !== 'function') return;
    origFetch = win.fetch;
    const boundBase = cfgEnv.fetch || function (i, o) { return arguments.length < 2 ? origFetch.call(win, i) : origFetch.call(win, i, o); };
    wrappedFetch = createSimFetchWrapper({ rawFetch: boundBase, isEnabled: () => simEnabled, isReplay, getSession, getUniverse: getActiveUniverse, getOrigin, onReplayOrderMutation: refreshHudLedgerSilent });
    win.fetch = wrappedFetch;
  }
  const uninstallFetchInterceptor = () => { if (win && wrappedFetch && win.fetch === wrappedFetch && origFetch) win.fetch = origFetch; wrappedFetch = null; origFetch = null; };
  function clearFrontendCaches(detail) {
    cacheClearers.forEach((fn) => { try { fn(detail); } catch (err) { /* 忽略 */ } });
    if (win && Array.isArray(win.__v2SimCacheClearers)) win.__v2SimCacheClearers.forEach((fn) => { try { if (typeof fn === 'function') fn(detail); } catch (err) { /* 忽略 */ } });
  }
  function emitClockChange(nextSess, prevSess) {
    const detail = buildClockChangeDetail(nextSess, prevSess), promises = [];
    Object.defineProperty(detail, '_track', { value: (p) => { if (p && typeof p.then === 'function') promises.push(p); }, enumerable: false });
    clearFrontendCaches(detail);
    if (win && typeof win.dispatchEvent === 'function' && typeof CustomEvent === 'function') win.dispatchEvent(new CustomEvent('panel:sim-clock-change', { detail }));
    lastClockPromises = promises;
    return detail;
  }

  const clearAutoTimer = () => { if (autoTimer) { clearTimeout(autoTimer); autoTimer = null; } };
  function flushReplay() {
    if (!isReplay() || !session) return Promise.resolve(null);
    if (busy) { pendingFlush = true; return Promise.resolve(null); }
    pendingFlush = false;
    const p = postJson('/api/p/sim/replay/flush', { session_id: session.session_id }).catch(() => null);
    flushInflight = p.finally(() => { if (flushInflight === p) flushInflight = null; });
    return flushInflight;
  }
  function stopAutoplay({ flush = true } = {}) {
    const wasTurbo = turboActive; autoPlaying = false; turboActive = false; turboPrev = null; pendingPlayKick = 0;
    playGen += 1; clearAutoTimer(); renderHud(); if (wasTurbo && flush) flushReplay();
  }
  function scheduleNextAutoStep(gen, overrideDelayMs) {
    if (gen !== playGen || (!autoPlaying && !turboActive) || !isReplay() || !session) { if (gen === playGen) stopAutoplay({ flush: true }); return; }
    if (session.reveal || session.as_of_time >= '15:00:00') { stopAutoplay({ flush: true }); notify('已到达 15:00 收盘，自动推进已暂停'); return; }
    const cfg = turboActive ? AUTOPLAY_CFG.turbo : (AUTOPLAY_CFG[autoSpeed] || AUTOPLAY_CFG[1]); clearAutoTimer();
    autoTimer = setTimeout(async () => {
      autoTimer = null; if (gen !== playGen || (!autoPlaying && !turboActive) || !isReplay()) return;
      const data = await step(cfg.fast ? { minutes: cfg.minutes, fast: true } : { minutes: cfg.minutes });
      if (!data || gen !== playGen || (!autoPlaying && !turboActive)) { if (!data && gen === playGen) stopAutoplay({ flush: true }); return; }
      if (lastClockPromises.length) await Promise.race([Promise.allSettled(lastClockPromises.slice()), new Promise((r) => setTimeout(r, 180))]);
      if (gen === playGen && (autoPlaying || turboActive)) scheduleNextAutoStep(gen);
    }, overrideDelayMs != null ? overrideDelayMs : cfg.delayMs);
  }
  function toggleAutoplay() {
    if (!isReplay()) return;
    if (autoPlaying || turboActive) { stopAutoplay({ flush: true }); return; }
    if (session && (session.reveal || session.as_of_time >= '15:00:00')) { notify('当前已收盘，可直接破壁揭晓'); return; }
    autoPlaying = true; playGen += 1; renderHud(); scheduleNextAutoStep(playGen);
  }
  function enterTurbo(prev) {
    if (!isReplay() || !session || session.reveal || session.as_of_time >= '15:00:00') return;
    turboPrev = (prev && typeof prev === 'object') ? Object.assign({}, prev) : { playing: autoPlaying && !turboActive, speed: autoSpeed };
    turboActive = true; autoPlaying = true; playGen += 1; clearAutoTimer(); renderHud();
    if (busy) pendingPlayKick = playGen; else scheduleNextAutoStep(playGen, 0);
  }
  function exitTurbo(prev) {
    if (!turboActive) return;
    const restore = (prev && typeof prev === 'object') ? prev : turboPrev;
    turboActive = false; turboPrev = null; pendingPlayKick = 0; playGen += 1; clearAutoTimer(); flushReplay();
    if (restore && AUTOPLAY_CFG[restore.speed]) autoSpeed = restore.speed;
    if (restore && restore.playing && isReplay() && session && !session.reveal && session.as_of_time < '15:00:00') {
      autoPlaying = true; renderHud(); if (busy) pendingPlayKick = playGen; else scheduleNextAutoStep(playGen);
    } else { autoPlaying = false; renderHud(); }
  }
  const cycleSpeed = () => { autoSpeed = AUTOPLAY_SPEEDS[(AUTOPLAY_SPEEDS.indexOf(autoSpeed) + 1) % AUTOPLAY_SPEEDS.length]; renderHud(); };
  const hideAlertPopup = () => { if (alertTimer) { clearTimeout(alertTimer); alertTimer = null; } if (alertEl) alertEl.hidden = true; };

  function buildHudAlertHtml(alerts, paused) {
    const rows = alerts.slice(0, 5).map((a) => {
      const code = String(a.ts_code || a.code || '').trim(), name = String(a.name || a.stock_name || code || '标的').trim();
      const px = finiteOrNull(a.trigger_price ?? a.price), tm = String(a.hit_time || a.time || (session ? session.as_of_time.slice(0, 5) : ''));
      const btn = code ? ('<button type="button" class="sim-alert-code" data-sim-alert-code="' + escHtml(code) + '" data-sim-alert-name="' + escHtml(name) + '">' + escHtml(name) + ' <em>' + escHtml(code) + '</em></button>') : ('<span class="sim-alert-name">' + escHtml(name) + '</span>');
      return '<div class="sim-alert-row">' + btn + '<span class="sim-alert-msg">' + escHtml(String(a.message || a.reason || a.summary || a.rule_type || '命中预警条件')) + (px !== null ? (' · ¥' + px.toFixed(2)) : '') + '</span>' + (tm ? ('<span class="sim-alert-tm">' + escHtml(tm.slice(0, 5)) + '</span>') : '') + '</div>';
    }).join('');
    return '<div class="sim-alert-hd"><span class="sim-alert-title">🔔 模拟预警触发 (' + alerts.length + ')</span>' + (paused ? '<span class="sim-alert-paused">已自动暂停</span>' : '') + '<button type="button" class="sim-alert-x" data-sim-alert-close="1" aria-label="关闭">✕</button></div><div class="sim-alert-body">' + rows + '</div>';
  }
  function showTriggeredAlerts(alerts, paused) {
    if (!Array.isArray(alerts) || !alerts.length) return;
    const f = alerts[0] || {}, host = doc && doc.body;
    const fallback = '🔔 模拟预警触发：' + (f.name || f.stock_name || f.ts_code || f.code || '') + ' ' + (f.message || f.reason || f.rule_type || '') + (paused ? '（已自动暂停）' : '');
    if (!host || typeof doc.createElement !== 'function') { notify(fallback); return; }
    if (!alertEl) {
      const box = doc.createElement('div'); if (!box) { notify(fallback); return; }
      box.id = ALERT_POP_ID; box.className = 'sim-alert-pop'; box.hidden = true; box.setAttribute('data-un', '1'); box.setAttribute('role', 'alert');
      if (typeof box.addEventListener === 'function') box.addEventListener('click', (ev) => {
        if (ev.target && ev.target.closest && ev.target.closest('[data-sim-alert-close]')) { hideAlertPopup(); return; }
        const jb = ev.target && ev.target.closest ? ev.target.closest('[data-sim-alert-code]') : null;
        if (jb && doc && typeof doc.dispatchEvent === 'function' && typeof CustomEvent === 'function' && jb.dataset.simAlertCode) doc.dispatchEvent(new CustomEvent('panel:open-kline', { detail: { code: jb.dataset.simAlertCode, name: jb.dataset.simAlertName || '' }, bubbles: true, cancelable: true }));
      });
      host.appendChild(box); alertEl = box;
    }
    alertEl.innerHTML = buildHudAlertHtml(alerts, paused); alertEl.hidden = false;
    if (alertTimer) clearTimeout(alertTimer); alertTimer = setTimeout(hideAlertPopup, 9000);
  }

  function buildLockIcon() { const ico = doc && typeof doc.createElement === 'function' ? doc.createElement('span') : null; if (ico) { ico.className = LOCK_ICO_CLS; ico.setAttribute('aria-hidden', 'true'); ico.textContent = '🔒'; } return ico; }
  function isBtnLocked(btn, lockedSet) {
    if (btn && btn.dataset && btn.dataset.groupKeys) { const pids = String(btn.dataset.groupKeys).split(',').map((k) => k.trim().split('::')[0]).filter(Boolean); return pids.length > 0 && pids.every((pid) => lockedSet.has(pid)); }
    const pid = ((btn && btn.dataset && btn.dataset.cardKey) || '').split('::')[0]; return !!pid && lockedSet.has(pid);
  }
  function applyBtnLockState(btn, shouldLock, noteHint) {
    const pid = ((btn && btn.dataset && btn.dataset.cardKey) || '').split('::')[0], ds = btn && btn.dataset;
    if (shouldLock) {
      if (ds) {
        if (ds.simOrigTitle === undefined) ds.simOrigTitle = btn.title || '';
        if (ds.simOrigLabel === undefined) ds.simOrigLabel = (typeof btn.getAttribute === 'function' ? btn.getAttribute('aria-label') : '') || btn.title || '';
        if (noteHint && ds.simOrigAriaDis === undefined) ds.simOrigAriaDis = (typeof btn.getAttribute === 'function' && btn.getAttribute('aria-disabled') != null) ? String(btn.getAttribute('aria-disabled')) : '';
        ds.simLocked = '1';
      }
      const hint = noteHint || ('🔒 ' + ((ds && ds.simOrigLabel) || pid) + '（时光机防剧透已锁定）');
      if (btn.classList) btn.classList.add('is-sim-locked');
      btn.title = hint; if (typeof btn.setAttribute === 'function') { btn.setAttribute('aria-label', hint); if (noteHint) btn.setAttribute('aria-disabled', 'true'); }
      if ((!noteHint || (btn.classList && btn.classList.contains('rail-btn'))) && typeof btn.querySelector === 'function' && typeof btn.appendChild === 'function' && !btn.querySelector('.' + LOCK_ICO_CLS)) { const ico = buildLockIcon(); if (ico) btn.appendChild(ico); }
      return;
    }
    if (btn.classList) btn.classList.remove('is-sim-locked');
    const ico = typeof btn.querySelector === 'function' ? btn.querySelector('.' + LOCK_ICO_CLS) : null; if (ico && typeof ico.remove === 'function') ico.remove();
    if (!ds) return; delete ds.simLocked;
    if (ds.simOrigTitle !== undefined) { btn.title = ds.simOrigTitle; delete ds.simOrigTitle; }
    if (ds.simOrigLabel !== undefined && typeof btn.setAttribute === 'function') { btn.setAttribute('aria-label', ds.simOrigLabel); delete ds.simOrigLabel; }
    if (ds.simOrigAriaDis !== undefined) { if (ds.simOrigAriaDis) btn.setAttribute('aria-disabled', ds.simOrigAriaDis); else if (typeof btn.removeAttribute === 'function') btn.removeAttribute('aria-disabled'); delete ds.simOrigAriaDis; }
  }
  function onNoteLockClick(ev) {
    if (!isReplay()) return;
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault(); if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation(); if (ev && typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
    notify(NOTE_LOCK_MSG);
  }
  function syncNoteLocks(active) {
    if (!active && !noteLockEls.size) return;
    if (!active) { Array.from(noteLockEls).forEach((b) => { if (typeof b.removeEventListener === 'function') b.removeEventListener('click', onNoteLockClick, true); applyBtnLockState(b, false); }); noteLockEls.clear(); return; }
    if (win && win.__v2NotesPanel && typeof win.__v2NotesPanel.close === 'function') { try { win.__v2NotesPanel.close(); } catch (err) { /* 忽略 */ } }
    if (win && win.__v2Note && typeof win.__v2Note.setMode === 'function') { try { win.__v2Note.setMode(false); } catch (err) { /* 忽略 */ } }
    const out = new Set(), add = (n) => { if (n && typeof n === 'object') out.add(n); };
    if (el) { add(el.railNotes); add(el.railNote); add(el.railNoteBtn); }
    if (doc && typeof doc.getElementById === 'function') { add(doc.getElementById('rail-notes')); add(doc.getElementById('rail-note-btn')); }
    if (doc && typeof doc.querySelectorAll === 'function') ['#rail-notes', '#rail-note-btn', '.un-fab'].forEach((s) => { try { Array.from(doc.querySelectorAll(s)).forEach(add); } catch (err) { /* 忽略 */ } });
    out.forEach((b) => { applyBtnLockState(b, true, NOTE_LOCK_MSG); if (!noteLockEls.has(b) && typeof b.addEventListener === 'function') { b.addEventListener('click', onNoteLockClick, true); noteLockEls.add(b); } });
  }
  function syncRailLocks() {
    const active = isReplay() && !!session; syncNoteLocks(active);
    const wrap = el && el.railTabs; if (!wrap || typeof wrap.querySelectorAll !== 'function') return;
    const oldSep = typeof wrap.querySelector === 'function' ? wrap.querySelector('.' + SEP_CLS) : null;
    if (!active && !railModified && !oldSep) return;
    const lockedSet = new Set(active ? (session.locked_plugins || DEFAULT_LOCKED_PLUGINS) : []);
    const btns = Array.from(wrap.querySelectorAll('.rail-btn')), unlocked = [], locked = [];
    for (let i = 0; i < btns.length; i++) { const btn = btns[i], shouldLock = active && isBtnLocked(btn, lockedSet); if (btn.dataset && btn.dataset.navOrigIdx === undefined) btn.dataset.navOrigIdx = String(i); applyBtnLockState(btn, shouldLock); (shouldLock ? locked : unlocked).push(btn); }
    if (el.railUtilTabs && typeof el.railUtilTabs.querySelectorAll === 'function') Array.from(el.railUtilTabs.querySelectorAll('.rail-btn')).forEach((b) => applyBtnLockState(b, active && isBtnLocked(b, lockedSet)));
    if (oldSep && typeof oldSep.remove === 'function') oldSep.remove();
    const byOrig = (a, b) => Number((a.dataset && a.dataset.navOrigIdx) || 0) - Number((b.dataset && b.dataset.navOrigIdx) || 0);
    if (typeof wrap.appendChild === 'function') {
      if (active) {
        unlocked.sort(byOrig).forEach((b) => wrap.appendChild(b));
        if (locked.length) { const sep = doc && typeof doc.createElement === 'function' ? doc.createElement('div') : null; if (sep) { sep.className = SEP_CLS; sep.setAttribute('role', 'separator'); sep.setAttribute('aria-hidden', 'true'); wrap.appendChild(sep); } locked.sort(byOrig).forEach((b) => wrap.appendChild(b)); }
      } else btns.slice().sort(byOrig).forEach((b) => wrap.appendChild(b));
    }
    railModified = active;
    if (active && state && state.active && state.active.key && isCardLocked(state.active.key) && typeof selectCard === 'function') { const target = unlocked.find((b) => b.dataset && b.dataset.cardKey === 'dashboard::dashboard.main') || unlocked[0]; selectCard((target && target.dataset && target.dataset.cardKey) || 'dashboard::dashboard.main'); notify('🔒 时光机防剧透已锁定当前页，已切换至仪表盘'); }
    if (typeof syncNavActive === 'function') syncNavActive(null, { immediate: true });
  }
  function onRailClick(ev) {
    if (!isReplay()) return;
    const btn = ev && ev.target && typeof ev.target.closest === 'function' ? ev.target.closest('.rail-btn.is-sim-locked') : null; if (!btn) return;
    if (typeof ev.preventDefault === 'function') ev.preventDefault(); if (typeof ev.stopPropagation === 'function') ev.stopPropagation(); if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
    notify('🔒 「' + ((btn.dataset && btn.dataset.simOrigLabel) || '该页面') + '」时光机防剧透已锁定');
  }
  function bindRailClick(on) {
    const wrap = el && el.railTabs, utilWrap = el && el.railUtilTabs;
    if (wrap && on && !railClickBound && typeof wrap.addEventListener === 'function') { wrap.addEventListener('click', onRailClick, true); railClickBound = true; }
    else if (wrap && !on && railClickBound && typeof wrap.removeEventListener === 'function') { wrap.removeEventListener('click', onRailClick, true); railClickBound = false; }
    if (utilWrap && on && !utilClickBound && typeof utilWrap.addEventListener === 'function') { utilWrap.addEventListener('click', onRailClick, true); utilClickBound = true; }
    else if (utilWrap && !on && utilClickBound && typeof utilWrap.removeEventListener === 'function') { utilWrap.removeEventListener('click', onRailClick, true); utilClickBound = false; }
  }
  function openSimCard() {
    if (typeof selectCard !== 'function') return;
    const pool = (state && ((state.allCards && state.allCards.length) ? state.allCards : state.cards)) || [];
    const target = pool.find((c) => c && (c.key === 'sim::sim.main' || c.pluginId === 'sim'));
    selectCard(target ? target.key : 'sim::sim.main');
  }
  function ensureHud() {
    const host = (doc && doc.body) || (el && el.main);
    if (hudEl || !doc || !host || typeof doc.createElement !== 'function') return hudEl;
    const bar = doc.createElement('div'); if (!bar) return null;
    bar.id = HUD_ID; bar.className = 'sim-hud'; bar.hidden = true; bar.innerHTML = HUD_MARKUP;
    bar.setAttribute('data-un', '1'); bar.setAttribute('role', 'region'); bar.setAttribute('aria-label', '时光机时空控制栏');
    bar.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('button') : null; if (!btn || btn.disabled) return;
      if (btn.dataset.simStep) { stopAutoplay({ flush: busy }); step({ minutes: Number(btn.dataset.simStep) }); return; }
      if (btn.dataset.simTarget) { stopAutoplay({ flush: busy }); step({ target_time: btn.dataset.simTarget }); return; }
      const act = btn.dataset.simAct;
      if (act === 'autoplay') toggleAutoplay(); else if (act === 'speed') cycleSpeed();
      else if (act === 'turbo') { if (turboActive) exitTurbo(turboPrev); else enterTurbo(); }
      else if (act === 'jump_anomaly') { stopAutoplay({ flush: busy }); jumpAnomaly(); }
      else if (act === 'reveal') { stopAutoplay({ flush: busy }); reveal(); }
      else if (act === 'next_day') { stopAutoplay({ flush: busy }); nextDay(); }
      else if (act === 'open_sim') openSimCard(); else if (act === 'exit') exitReplay({ hardReload: true });
    });
    if (typeof host.appendChild === 'function') host.appendChild(bar); else if (typeof host.insertBefore === 'function') host.insertBefore(bar, host.firstChild);
    hudEl = bar;
    const RO = (win && win.ResizeObserver) || (typeof ResizeObserver === 'function' ? ResizeObserver : null);
    if (RO) { hudRO = new RO(syncHudHeight); try { hudRO.observe(bar); } catch (err) { /* 忽略 */ } }
    return hudEl;
  }

  function renderHud() {
    const active = isReplay() && session;
    if (doc && doc.documentElement) { if (active) { if (doc.documentElement.getAttribute('data-sim-mode') !== 'replay') doc.documentElement.setAttribute('data-sim-mode', 'replay'); } else doc.documentElement.removeAttribute('data-sim-mode'); }
    if (!active) { if (hudEl) { hudEl.hidden = true; hudEl.classList.remove('is-turbo'); } lastHudH = 0; setRootStyle('--sim-hud-h', null); return; }
    const bar = ensureHud(); if (!bar) return;
    if (bar.hidden) bar.hidden = false; bar.classList.toggle('is-turbo', turboActive);
    const q = (sel) => bar.querySelector(sel), setTxt = (sel, txt) => { const n = q(sel); if (n && n.textContent !== txt) n.textContent = txt; return n; };
    const setCls = (n, c) => { if (n && n.className !== c) n.className = c; }, setDis = (n, d) => { if (n && Boolean(n.disabled) !== Boolean(d)) n.disabled = Boolean(d); };
    const turboInd = q('[data-sim-field="turbo"]'); if (turboInd && turboInd.hidden !== !turboActive) turboInd.hidden = !turboActive;
    setTxt('[data-sim-field="clock"]', formatSimDate(session.as_of_date) + ' ' + session.as_of_time.slice(0, 5));
    setCls(setTxt('[data-sim-field="phase"]', session.phase_label), 'sim-hud-phase ' + (session.phase_cls || ''));
    setTxt('[data-sim-field="tier"]', session.tier_label || '时光回放'); setTxt('[data-sim-field="equity"]', fmtEquity(session.ledger_equity));
    setCls(setTxt('[data-sim-field="pnl"]', fmtPct(session.ledger_day_pnl_pct)), 'sim-hud-kv' + (session.ledger_day_pnl_pct > 0 ? ' is-up' : (session.ledger_day_pnl_pct < 0 ? ' is-down' : '')));
    setTxt('[data-sim-field="pos"]', String(session.ledger_positions || 0));
    const closed = session.as_of_time >= '15:00:00', playing = autoPlaying || turboActive, lk = hudLocking;
    for (const b of bar.querySelectorAll('[data-sim-step],[data-sim-target],[data-sim-act="jump_anomaly"]')) setDis(b, lk || session.reveal || closed);
    const autoBtn = q('[data-sim-act="autoplay"]'), spdBtn = q('[data-sim-act="speed"]'), turboBtn = q('[data-sim-act="turbo"]'), revBtn = q('[data-sim-act="reveal"]'), nextBtn = q('[data-sim-act="next_day"]');
    if (autoBtn) { setDis(autoBtn, (lk && !playing) || session.reveal || closed); autoBtn.classList.toggle('is-playing', playing); autoBtn.setAttribute('aria-pressed', String(playing)); const at = playing ? '⏸ 暂停' : '▶ 自动'; if (autoBtn.textContent !== at) autoBtn.textContent = at; }
    if (spdBtn) { setDis(spdBtn, lk && !autoPlaying); const st = autoSpeed + 'x'; if (spdBtn.textContent !== st) spdBtn.textContent = st; }
    if (turboBtn) { setDis(turboBtn, session.reveal || closed); turboBtn.classList.toggle('is-active', turboActive); turboBtn.setAttribute('aria-pressed', String(turboActive)); }
    if (revBtn) { setDis(revBtn, lk || session.reveal); revBtn.classList.toggle('is-ready', closed && !session.reveal); revBtn.classList.toggle('is-done', session.reveal); const rt = session.reveal ? '🔓 已揭晓' : '🔓 破壁揭晓'; if (revBtn.textContent !== rt) revBtn.textContent = rt; }
    if (nextBtn) { setDis(nextBtn, lk || !session.can_next_day); const nt = session.can_next_day ? '推进至下一交易日 09:25' : '请先在 15:00 后破壁揭晓当日'; if (nextBtn.title !== nt) nextBtn.title = nt; }
    syncHudHeight();
  }

  async function postSimReplay(endpoint, body) {
    if (!isReplay() || !session || busy) return null;
    const blocking = endpoint !== 'step';
    busy = true; if (blocking) { hudLocking = true; renderHud(); }
    try {
      if (flushInflight) await flushInflight;
      if (!isReplay() || !session) return null;
      const res = await postJson('/api/p/sim/replay/' + endpoint, Object.assign({ session_id: session.session_id }, body || {}));
      const text = await res.text();
      let data = null; try { data = text ? JSON.parse(text) : null; } catch (err) { data = null; }
      if (!res.ok) { notify('时光机请求失败：' + ((data && (data.detail || data.error)) || text || ('HTTP ' + res.status))); return null; }
      const next = normalizeSimSession((data && data.session) || data);
      if (next) updateSession(next);
      if (data && Array.isArray(data.triggered_alerts) && data.triggered_alerts.length) {
        const shouldPause = data.auto_pause === true || (data.auto_pause !== false && (!session || session.auto_pause !== false));
        if (shouldPause) stopAutoplay({ flush: true });
        showTriggeredAlerts(data.triggered_alerts, shouldPause);
      }
      if (data && (data.notice || data.breakpoint_msg || data.message)) notify(String(data.notice || data.breakpoint_msg || data.message));
      return data;
    } catch (err) { notify('时光机通信异常：' + (err && err.message ? err.message : String(err))); return null; }
    finally {
      const wasLock = hudLocking; busy = false; hudLocking = false; if (wasLock) renderHud();
      if (pendingFlush && isReplay() && session) { pendingFlush = false; flushReplay(); }
      if (pendingPlayKick && pendingPlayKick === playGen && (autoPlaying || turboActive)) { const g = pendingPlayKick; pendingPlayKick = 0; scheduleNextAutoStep(g, 0); }
    }
  }

  const step = (params) => postSimReplay('step', params), jumpAnomaly = (params) => postSimReplay('jump_anomaly', params);
  const reveal = (params) => postSimReplay('reveal', params).then((d) => { if (d && !d.notice && !d.message) notify('🔓 已破壁揭晓当日复盘与后市视角'); return d; });
  const nextDay = (params) => postSimReplay('next_day', params).then((d) => { if (d && !d.notice && !d.message && session) notify('⏭ 已推进至下一交易日 ' + formatSimDate(session.as_of_date)); return d; });
  function applySession(norm, opts) {
    const prev = getSession(); session = norm; persistSession(session); bindRailClick(true); renderHud(); syncRailLocks();
    if (!opts || !opts.silent) emitClockChange(getSession(), prev);
    return getSession();
  }
  const enterReplay = (raw, opts) => (!simEnabled ? null : ((raw = normalizeSimSession(raw)) ? applySession(raw, opts) : null));
  const updateSession = (patch, opts) => (!simEnabled ? null : (!session ? enterReplay(patch, opts)
    : ((patch = normalizeSimSession((patch && typeof patch === 'object') ? Object.assign({}, session, patch.session || patch) : session)) ? applySession(patch, opts) : null)));
  function setActiveUniverse(uid) {
    activeUniverse = simEnabled ? String(uid || '').trim() : ''; if (simEnabled) persistUniverse(activeUniverse);
    if (simEnabled && win && typeof win.dispatchEvent === 'function' && typeof CustomEvent === 'function') win.dispatchEvent(new CustomEvent('panel:sim-universe-change', { detail: { universe: activeUniverse } }));
    return activeUniverse;
  }
  async function exitReplay(opts) {
    if (exiting) return;
    const prev = getSession(), wasReplay = !!prev, notifyBackend = !opts || opts.notifyBackend !== false;
    stopAutoplay({ flush: false }); hideAlertPopup();
    if (simEnabled && notifyBackend && wasReplay) { exiting = true; try { await postJson('/api/p/sim/replay/stop', prev.session_id ? { session_id: prev.session_id } : {}); } catch (err) { /* 忽略 */ } finally { exiting = false; } }
    session = null; persistSession(null); renderHud(); syncRailLocks();
    if (opts && opts.hardReload && loc && typeof loc.reload === 'function') { clearFrontendCaches(buildClockChangeDetail(null, prev)); loc.reload(); return; }
    if (wasReplay) { if (!opts || opts.silent !== true) notify('✓ 已退出时光机，恢复实盘模式'); emitClockChange(null, prev); }
  }
  function installHotkeys() {
    if (hotkeyCtl) return;
    hotkeyCtl = createSimHotkeyController({ win, doc });
    unregHudHotkeys = hotkeyCtl.registerHandler(10, {
      isActive: () => isReplay() && !!session, togglePlay: toggleAutoplay, getState: () => ({ playing: autoPlaying && !turboActive, speed: autoSpeed }), enterTurbo, exitTurbo,
      step: (opts) => { if (!isReplay() || !session || busy) return; if (session.reveal || session.as_of_time >= '15:00:00') { notify('当前已收盘，可直接破壁揭晓'); return; } stopAutoplay({ flush: false }); step({ minutes: (opts && opts.fast) ? 10 : 1 }); },
    });
  }
  function lazyLoadDashSlot() {
    dashSlotLoaded = true;
    try { const p = cfgEnv.loadDashboardSlot ? cfgEnv.loadDashboardSlot() : import('/plugins/sim/frontend/dashboard_slot.js'); Promise.resolve(p).catch(() => { dashSlotLoaded = false; }); } catch (err) { dashSlotLoaded = false; }
  }
  function handleDashboardSlot(evOrDetail) {
    if (!simEnabled || !evOrDetail || typeof evOrDetail !== 'object') return;
    const isEv = evOrDetail.detail !== undefined; if (isEv) { if (evOrDetail._v2DashHandled) return; evOrDetail._v2DashHandled = true; }
    const detail = isEv ? evOrDetail.detail : evOrDetail; if (!detail || typeof detail !== 'object') return;
    lastDashSlot = detail.action === 'unmount' ? null : detail;
    if (detail.action !== 'unmount' && !dashSlotHandlers.size) { if (!dashSlotLoaded) lazyLoadDashSlot(); return; }
    dashSlotHandlers.forEach((fn) => { try { fn(detail); } catch (err) { /* 忽略 */ } });
  }
  const bindDashSlot = (on) => {
    if (!doc) return;
    if (on && !dashSlotBound && typeof doc.addEventListener === 'function') { doc.addEventListener('panel:dashboard-slot', handleDashboardSlot); dashSlotBound = true; }
    else if (!on && dashSlotBound && typeof doc.removeEventListener === 'function') { doc.removeEventListener('panel:dashboard-slot', handleDashboardSlot); dashSlotBound = false; }
  };
  const registerDashboardSlot = (fn) => { if (!simEnabled || typeof fn !== 'function') return () => {}; dashSlotHandlers.add(fn); if (lastDashSlot) { try { fn(lastDashSlot); } catch (err) { /* 忽略 */ } } return () => { dashSlotHandlers.delete(fn); }; };
  function teardownBridge(clearDom) {
    stopAutoplay({ flush: false }); hideAlertPopup();
    if (unregHudHotkeys) { unregHudHotkeys(); unregHudHotkeys = null; } if (hotkeyCtl) { hotkeyCtl.destroy(); hotkeyCtl = null; }
    uninstallFetchInterceptor(); bindRailClick(false); bindDashSlot(false); syncNoteLocks(false); setRootStyle('--sim-hud-h', null);
    if (hudRO) { hudRO.disconnect(); hudRO = null; }
    if (clearDom) {
      const slotEl = lastDashSlot && lastDashSlot.slotEl ? lastDashSlot.slotEl : null;
      dashSlotHandlers.forEach((fn) => { try { fn({ action: 'unmount', slotEl }); } catch (err) { /* 忽略 */ } });
      const scrimRoot = (doc && typeof doc.querySelectorAll === 'function') ? doc : (doc && doc.body && typeof doc.body.querySelectorAll === 'function' ? doc.body : null);
      if (scrimRoot) { try { Array.from(scrimRoot.querySelectorAll('.sim-modal-scrim')).forEach((n) => { if (n && typeof n.remove === 'function') n.remove(); }); } catch (err) { /* 忽略 */ } }
      if (doc && doc.documentElement) doc.documentElement.removeAttribute('data-sim-mode');
      if (hudEl && hudEl.parentNode) hudEl.remove(); if (alertEl && alertEl.parentNode) alertEl.remove();
      if (slotEl) { slotEl.hidden = true; slotEl.textContent = ''; }
      hudEl = null; alertEl = null; lastDashSlot = null; dashSlotLoaded = false; dashSlotHandlers.clear();
    }
    if (win && win.__v2SimShell === publicApi) delete win.__v2SimShell;
  }
  const listUniverses = (mode = 'live_paper') => (!simEnabled ? Promise.resolve([]) : rawFetchCall('/api/p/sim/universes?mode=' + encodeURIComponent(mode), { headers: { Accept: 'application/json' }, cache: 'no-store' }).then((r) => (r && r.ok ? r.json() : null)).then((d) => (Array.isArray(d && d.universes) ? d.universes : (Array.isArray(d) ? d : []))).catch(() => []));
  const createUniverse = (body) => (!simEnabled ? Promise.reject(new Error('多账本插件未启用')) : postJson('/api/p/sim/universes', Object.assign({ mode: 'live_paper', set_active: false }, body || {})).then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error((d && (d.detail || d.error)) || ('HTTP ' + r.status)); return (d && d.universe) || d; }));
  const deleteUniverse = (uid) => { const t = String(uid || '').trim(); return (!simEnabled || !t) ? Promise.reject(new Error(simEnabled ? '缺少实验舱 ID' : '多账本插件未启用')) : postJson('/api/p/sim/universe/' + encodeURIComponent(t) + '/delete', {}).then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error((d && (d.detail || d.error)) || ('HTTP ' + r.status)); if (activeUniverse === t) setActiveUniverse(''); return d; }); };
  const publicApi = {
    enterReplay, updateSession, exitReplay, isReplay, getSession, isCardLocked, step, jumpAnomaly, flush: flushReplay,
    reveal, nextDay, toggleAutoplay, stopAutoplay, isTurbo: () => turboActive, setActiveUniverse, getActiveUniverse, listUniverses, createUniverse, deleteUniverse,
    registerDashboardSlot, getDashboardSlot: () => lastDashSlot,
    registerHotkeyHandler: (p, h) => (hotkeyCtl ? hotkeyCtl.registerHandler(p, h) : () => {}),
    unregisterHotkeyHandler: (h) => { if (hotkeyCtl) hotkeyCtl.unregisterHandler(h); },
    registerCacheClearer: (fn) => { if (typeof fn === 'function') cacheClearers.add(fn); },
  };
  async function syncPluginEnabled(plugins) {
    if (!isSimPluginEnabled(plugins)) { simEnabled = false; activeUniverse = ''; session = null; persistSession(null); teardownBridge(true); syncRailLocks(); return false; }
    simEnabled = true; installFetchInterceptor(); if (!activeUniverse) activeUniverse = readStoredUniverse(); installHotkeys(); bindRailClick(true); bindDashSlot(true);
    if (win) win.__v2SimShell = publicApi;
    if (session) { renderHud(); syncRailLocks(); return true; }
    const cached = readStoredSession(); if (!cached) return true;
    try { const liveSess = await fetchActiveSession(cached.session_id); if (liveSess) enterReplay(liveSess, { silent: true }); else await exitReplay({ notifyBackend: false, silent: true }); }
    catch (err) { await exitReplay({ notifyBackend: false, silent: true }); }
    return true;
  }
  return Object.assign({}, publicApi, { syncPluginEnabled, syncRailLocks, handleDashboardSlot, destroy: () => teardownBridge(false) });
}
