// 面板 v2 壳 · 可插拔时光机桥（仅在 /_plugins 存在已启用的 sim 插件时激活；禁用时零请求/零 DOM/原样透传 fetch）
import { createSimHotkeyController } from './shell_sim_hotkeys.js';
import { createSimLedgerPopover } from './shell_sim_ledger.js';

export const SIM_SS_KEY = 'v2.sim.replaySession', SIM_UNIVERSE_LS_KEY = 'v2.sim.activeUniverse', DEFAULT_LOCKED_PLUGINS = ['concept', 'valuation', 'ops', 'daxiao'], AUTOPLAY_SPEEDS = [0.5, 1, 2];
export const AUTOPLAY_CFG = { 0.5: { minutes: 1, delayMs: 2400 }, 1: { minutes: 1, delayMs: 1200 }, 2: { minutes: 1, delayMs: 600 }, turbo: { minutes: 1, delayMs: 120, fast: true } };
const HUD_ID = 'sim-chrono-hud', ALERT_POP_ID = 'sim-alert-toast', SEP_CLS = 'rail-sim-sep', LOCK_ICO_CLS = 'rail-lock-ico', NOTE_LOCK_MSG = '🔒 全景模拟模式下已锁定标注功能';
const JSON_HEADERS = { Accept: 'application/json', 'Content-Type': 'application/json' }, TIER_LABELS = { full_fidelity: '满血20日', campaign_65d: '65日战役', dojo_2y: '2年道场' };
const HUD_MARKUP = '<div class="sim-hud-meta"><span class="sim-hud-badge">REPLAY</span><span class="sim-hud-turbo-ind" data-sim-field="turbo" hidden>⚡ TURBO</span><span class="sim-hud-clock" data-sim-field="clock">—</span><span class="sim-hud-phase" data-sim-field="phase">盘中</span><span class="sim-hud-tier" data-sim-field="tier">时光回放</span></div>'
  + '<div class="sim-hud-steps"><button type="button" class="sim-hud-btn" data-sim-step="1" title="单步推进 1 分钟（→）">+1m</button><button type="button" class="sim-hud-btn" data-sim-step="5">+5m</button>' + ['10:00', '13:00', '14:30', '15:00'].map((t) => `<button type="button" class="sim-hud-btn" data-sim-target="${t}:00">${t}</button>`).join('') + '<button type="button" class="sim-hud-btn is-anomaly" data-sim-act="jump_anomaly" title="跳转至下一次异动分钟">⚡异动</button><span class="sim-hud-playgrp"><button type="button" class="sim-hud-btn" data-sim-act="autoplay" aria-pressed="false" title="播放/暂停（短按 Space）">▶ 自动</button><button type="button" class="sim-hud-btn is-speed" data-sim-act="speed" title="切换倍速（0.5x / 1x / 2x）">1x</button><button type="button" class="sim-hud-btn is-turbo" data-sim-act="turbo" aria-pressed="false" title="极速流逝 +1m/120ms（长按 Space）">⚡</button></span></div>'
  + '<div class="sim-hud-flow"><button type="button" class="sim-hud-btn is-reveal" data-sim-act="reveal">🔓 破壁揭晓</button><button type="button" class="sim-hud-btn is-next" data-sim-act="next_day" disabled>⏭ 下一日</button></div><div class="sim-hud-right"><button type="button" class="sim-hud-ledger" data-sim-act="open_sim" aria-expanded="false" aria-haspopup="dialog" title="查看持仓总览（点击标的切换分时/K线）"><span class="sim-hud-kv">净值 <b data-sim-field="equity">—</b></span><span class="sim-hud-kv" data-sim-field="pnl">—</span><span class="sim-hud-kv">持仓 <b data-sim-field="pos">0</b></span></button><button type="button" class="sim-hud-exit" data-sim-act="exit">⏏ 返回实盘</button></div>';

export const isSimPluginEnabled = (plugins) => Array.isArray(plugins) && plugins.some((p) => !!(p && p.id === 'sim' && p.enabled !== false));
export const normalizeSimTime = (raw) => { const s = String(raw || '').trim(); if (/^\d{2}:\d{2}:\d{2}$/.test(s)) return s; if (/^\d{2}:\d{2}$/.test(s)) return s + ':00'; const d = s.replace(/\D/g, ''); return d.length === 4 ? `${d.slice(0, 2)}:${d.slice(2, 4)}:00` : (d.length >= 6 ? `${d.slice(0, 2)}:${d.slice(2, 4)}:${d.slice(4, 6)}` : '09:30:00'); };
export const formatSimDate = (d8) => { const s = String(d8 || '').replace(/\D/g, '').slice(0, 8); return s.length === 8 ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : (s || '----'); };
export const phaseMetaOf = (asOfTime, reveal, overrideLabel) => { if (reveal) return { cls: 'is-reveal', label: '已揭晓' }; const t = normalizeSimTime(asOfTime); return { cls: t >= '15:00:00' ? 'is-close' : (t < '09:30:00' ? 'is-pre' : 'is-live'), label: overrideLabel ? String(overrideLabel) : (t < '09:30:00' ? '盘前' : (t < '15:00:00' ? '盘中' : '已收盘')) }; };
const finiteOrNull = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const fmtEquity = (v) => { const n = finiteOrNull(v); return n === null ? '—' : (Math.abs(n) >= 1e5 ? `${(n / 1e4).toFixed(2)}万` : n.toFixed(Math.abs(n) >= 100 ? 0 : 3)); }, fmtPct = (v) => { const n = finiteOrNull(v); return n === null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(2)}%`; };
const escHtml = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])), stopEv = (ev) => { ev?.preventDefault?.(); ev?.stopPropagation?.(); ev?.stopImmediatePropagation?.(); };
const stGet = (st, k) => { try { return st?.getItem?.(k) ?? null; } catch (_) { return null; } }, stSet = (st, k, v) => { try { if (v) st?.setItem?.(k, v); else st?.removeItem?.(k); } catch (_) {} }, safeEach = (col, fn) => col?.forEach((x) => { try { fn(x); } catch (_) {} });
export function normalizeSimSession(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const s = (raw.session && typeof raw.session === 'object') ? { ...raw, ...raw.session } : raw;
  const sessionId = String(s.session_id || s.id || s.uid || '').trim(), asOfDate = String(s.as_of_date || s.trade_date || s.date || '').replace(/\D/g, '').slice(0, 8);
  if (!sessionId && !asOfDate) return null;
  const asOfTime = normalizeSimTime(s.as_of_time || s.sim_time || s.time || '09:30:00'), reveal = Boolean(s.reveal || s.revealed || s.is_revealed);
  const locked = Array.isArray(s.locked_plugins) ? s.locked_plugins.map((x) => String(x || '').trim()).filter(Boolean) : DEFAULT_LOCKED_PLUGINS.slice();
  const acct = (s.account && typeof s.account === 'object') ? s.account : ((s.ledger && typeof s.ledger === 'object') ? s.ledger : s);
  const equity = finiteOrNull(acct.nav ?? acct.equity ?? acct.total_equity ?? acct.total_assets ?? s.nav ?? s.equity), dayPnlPct = finiteOrNull(acct.day_pnl_pct ?? acct.daily_pnl_pct ?? acct.pnl_pct ?? acct.return_pct ?? s.day_pnl_pct ?? s.pnl_pct);
  let posCount = finiteOrNull(acct.position_count ?? acct.positions_count ?? s.position_count ?? s.positions_count);
  if (posCount === null) { const pos = acct.positions ?? s.positions; posCount = Array.isArray(pos) ? pos.length : (pos && typeof pos === 'object' ? Object.keys(pos).length : 0); }
  const tierLabel = String(s.window_label || s.tier_label || TIER_LABELS[String(s.window_tier || s.fidelity || s.tier || '').trim()] || '时光回放').trim(), phase = phaseMetaOf(asOfTime, reveal, s.phase_label);
  return { ...s, session_id: sessionId, as_of_date: asOfDate, as_of_time: asOfTime, reveal, locked_plugins: locked, tier_label: tierLabel, phase_label: phase.label, phase_cls: phase.cls, can_next_day: s.can_next_day != null ? Boolean(s.can_next_day) : reveal, ledger_equity: equity, ledger_day_pnl_pct: dayPnlPct, ledger_positions: Math.max(0, Math.round(posCount || 0)) };
}
export const buildClockChangeDetail = (nextSess, prevSess) => {
  const cur = nextSess ? { ...nextSess } : null, prev = prevSess ? { ...prevSess } : null, curD = cur?.as_of_date || '', prevD = prev?.as_of_date || '', curT = cur?.as_of_time || '', prevT = prev?.as_of_time || '';
  return { session: cur, prev, dateChanged: curD !== prevD || (!!cur !== !!prev) || ((cur?.session_id || '') !== (prev?.session_id || '')), timeChanged: curT !== prevT || curD !== prevD || (!!cur !== !!prev), revealChanged: Boolean(cur?.reveal) !== Boolean(prev?.reveal), silent: true };
};
const parseSameOriginPath = (input, baseOrigin) => { const rawUrl = typeof input === 'string' ? input : (input instanceof URL ? input.href : (typeof input?.url === 'string' ? input.url : '')), origin = (baseOrigin && baseOrigin !== 'null') ? baseOrigin : 'http://localhost'; if (!rawUrl) return null; try { const p = new URL(rawUrl, origin); return p.origin === origin ? (p.pathname || '') : null; } catch (_) { return null; } };
export const shouldInterceptSimUrl = (i, o) => { const p = parseSameOriginPath(i, o); return !!p && p.startsWith('/api/') && p !== '/api/p/sim' && !p.startsWith('/api/p/sim/'); };
export const shouldAttachUniverseHeader = (i, o) => { const p = parseSameOriginPath(i, o); return !!p && /^\/api\/(?:ledger|order|condition|trades|paper_account)(?:\/|$)/.test(p); };
export const isReplayOrderMutationPath = (i, o) => { const p = parseSameOriginPath(i, o); return !!p && /^\/api\/(?:order\/(?:place|cancel)|condition\/(?:add|cancel))(?:\/|$)/.test(p); };
const cloneMergedHeaders = (input, init) => { const h = new Headers(); if (input && typeof input === 'object' && input.headers) new Headers(input.headers).forEach((v, k) => h.set(k, v)); if (init?.headers) new Headers(init.headers).forEach((v, k) => h.set(k, v)); return h; };
export const buildSimHeaders = (s, i, o) => { const h = cloneMergedHeaders(i, o); if (s.session_id) h.set('X-Sim-Session', String(s.session_id)); if (s.as_of_date) h.set('X-Sim-Date', String(s.as_of_date)); if (s.as_of_time) h.set('X-Sim-Time', String(s.as_of_time)); h.set('X-Sim-Reveal', s.reveal ? '1' : '0'); return h; };
export function createSimFetchWrapper({ rawFetch, isEnabled, isReplay, getSession, getUniverse, getOrigin, onReplayOrderMutation }) {
  return function simInterceptedFetch(input, init) {
    const pass = () => (arguments.length < 2 ? rawFetch(input) : rawFetch(input, init));
    if (!isEnabled()) return pass();
    const origin = typeof getOrigin === 'function' ? getOrigin() : 'http://localhost';
    if (isReplay()) {
      const sess = getSession(); if (!sess || !shouldInterceptSimUrl(input, origin)) return pass();
      const method = String(init?.method || (typeof input === 'object' && input?.method) || 'GET').toUpperCase(), prom = rawFetch(input, { ...(init || {}), headers: buildSimHeaders(sess, input, init), cache: 'no-store' });
      if (method === 'POST' && typeof onReplayOrderMutation === 'function' && isReplayOrderMutationPath(input, origin)) Promise.resolve(prom).then((res) => { if (res?.ok) onReplayOrderMutation(); }).catch(() => {});
      return prom;
    }
    const uid = typeof getUniverse === 'function' ? String(getUniverse() || '').trim() : ''; if (!uid || !shouldAttachUniverseHeader(input, origin)) return pass();
    const headers = cloneMergedHeaders(input, init); if (!headers.has('X-Sim-Universe')) headers.set('X-Sim-Universe', uid);
    return rawFetch(input, { ...(init || {}), headers, cache: 'no-store' });
  };
}

export function createSimShellBridge({ el, state, selectCard, syncNavActive, toast, env } = {}) {
  const cfgEnv = env || {}, notify = typeof toast === 'function' ? toast : () => {}, pick = (k, fb) => (cfgEnv[k] !== undefined ? cfgEnv[k] : fb);
  const win = pick('win', typeof window !== 'undefined' ? window : null), doc = pick('doc', typeof document !== 'undefined' ? document : null);
  const storage = pick('storage', typeof sessionStorage !== 'undefined' ? sessionStorage : null), loc = pick('loc', typeof location !== 'undefined' ? location : null), ls = pick('localStorage', win?.localStorage || (typeof localStorage !== 'undefined' ? localStorage : null));
  let simEnabled = false, session = null, activeUniverse = '', railModified = false, hudEl = null, hudRO = null, alertEl = null, alertTimer = null, lastDashSlot = null;
  let busy = false, hudLocking = false, lastHudH = 0, exiting = false, pendingFlush = false, pendingPlayKick = 0, hudLedgerSyncing = false, flushInflight = null;
  let autoPlaying = false, autoSpeed = 1, turboActive = false, turboPrev = null, autoTimer = null, playGen = 0, lastClockPromises = [];
  let origFetch = null, wrappedFetch = null, railClickBound = false, utilClickBound = false, dashSlotBound = false, dashSlotLoaded = false, newsPopLoaded = false, pendingNewsPop = null, hotkeyCtl = null, unregHudHotkeys = null, ledgerPop = null;
  const cacheClearers = new Set(), dashSlotHandlers = new Set(), newsPopHandlers = new Set(), noteLockEls = new Set();

  const getOrigin = () => ((loc?.origin && loc.origin !== 'null') ? loc.origin : 'http://localhost');
  const isReplay = () => simEnabled && !!session, getSession = () => (session ? { ...session } : null), getActiveUniverse = () => activeUniverse;
  const isCardLocked = (k) => !!(isReplay() && session && k && (session.locked_plugins || DEFAULT_LOCKED_PLUGINS).includes(String(k).split('::')[0]));
  const emitWin = (type, detail) => { if (typeof CustomEvent === 'function') win?.dispatchEvent?.(new CustomEvent(type, { detail })); };
  const setRootStyle = (p, v) => { const st = doc?.documentElement?.style; if (st) (v == null ? st.removeProperty?.(p) : st.setProperty?.(p, v)); };
  const syncHudHeight = () => { if (!isReplay() || !hudEl || hudEl.hidden) { if (lastHudH) { lastHudH = 0; setRootStyle('--sim-hud-h', null); } return; } const h = Math.ceil(hudEl.getBoundingClientRect?.().height || hudEl.offsetHeight || 42); if (h !== lastHudH) { lastHudH = h; setRootStyle('--sim-hud-h', `${h}px`); } };
  function rawFetchCall(input, init) { const fn = cfgEnv.fetch || origFetch || win?.fetch; return typeof fn !== 'function' ? Promise.reject(new Error('fetch unavailable')) : (cfgEnv.fetch ? (arguments.length < 2 ? fn(input) : fn(input, init)) : (arguments.length < 2 ? fn.call(win, input) : fn.call(win, input, init))); }
  const postJson = (url, body) => rawFetchCall(url, { method: 'POST', headers: JSON_HEADERS, cache: 'no-store', body: JSON.stringify(body || {}) });
  const postJsonChecked = (url, body) => postJson(url, body).then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d?.detail || d?.error || ('HTTP ' + r.status)); return d; });
  const persistSession = (sess) => stSet(storage, SIM_SS_KEY, sess ? JSON.stringify(sess) : '');
  const readStoredSession = () => { const r = stGet(storage, SIM_SS_KEY); try { return r ? normalizeSimSession(JSON.parse(r)) : null; } catch (_) { return null; } };
  const simClockKey = (s) => (!s ? '' : `${s.as_of_date || ''}|${normalizeSimTime(s.as_of_time)}|${s.reveal ? '1' : '0'}`);
  const fetchActiveSession = async (sid) => { const res = await rawFetchCall('/api/p/sim/replay/active' + (sid ? `?session_id=${encodeURIComponent(sid)}` : ''), { headers: { Accept: 'application/json' }, cache: 'no-store' }); const data = res?.ok ? await res.json() : null; return (data && data.active !== false && data.ok !== false) ? normalizeSimSession(data.session || data) : null; };
  const refreshHudLedgerSilent = async () => { if (!isReplay() || !session || hudLedgerSyncing) return; const sid = session.session_id; hudLedgerSyncing = true; try { const live = await fetchActiveSession(sid); if (live && isReplay() && session?.session_id === sid && simClockKey(live) >= simClockKey(session)) updateSession(live, { silent: true }); } catch (_) {} finally { hudLedgerSyncing = false; } };
  const installFetchInterceptor = () => { if (!win || wrappedFetch || typeof (cfgEnv.fetch || win.fetch) !== 'function') return; origFetch = win.fetch; const rawFetch = cfgEnv.fetch || function (i, o) { return arguments.length < 2 ? origFetch.call(win, i) : origFetch.call(win, i, o); }; win.fetch = wrappedFetch = createSimFetchWrapper({ rawFetch, isEnabled: () => simEnabled, isReplay, getSession, getUniverse: getActiveUniverse, getOrigin, onReplayOrderMutation: refreshHudLedgerSilent }); };
  const clearFrontendCaches = (detail) => { safeEach(cacheClearers, (fn) => fn(detail)); if (Array.isArray(win?.__v2SimCacheClearers)) safeEach(win.__v2SimCacheClearers, (fn) => typeof fn === 'function' && fn(detail)); };
  const emitClockChange = (nextSess, prevSess) => { const detail = buildClockChangeDetail(nextSess, prevSess), promises = []; Object.defineProperty(detail, '_track', { value: (p) => { if (typeof p?.then === 'function') promises.push(p); }, enumerable: false }); clearFrontendCaches(detail); emitWin('panel:sim-clock-change', detail); lastClockPromises = promises; return detail; };
  const clearAutoTimer = () => { if (autoTimer) { clearTimeout(autoTimer); autoTimer = null; } };
  const flushReplay = () => { if (!isReplay() || !session) return Promise.resolve(null); if (busy) { pendingFlush = true; return Promise.resolve(null); } pendingFlush = false; const p = postJson('/api/p/sim/replay/flush', { session_id: session.session_id }).catch(() => null); return (flushInflight = p.finally(() => { if (flushInflight === p) flushInflight = null; })); };
  const stopAutoplay = ({ flush = true } = {}) => { const wasTurbo = turboActive; autoPlaying = turboActive = false; turboPrev = null; pendingPlayKick = 0; playGen += 1; clearAutoTimer(); renderHud(); if (wasTurbo && flush) flushReplay(); };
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
    }, overrideDelayMs ?? cfg.delayMs);
  }
  const toggleAutoplay = () => { if (!isReplay()) return; if (autoPlaying || turboActive) { stopAutoplay({ flush: true }); return; } if (session && (session.reveal || session.as_of_time >= '15:00:00')) { notify('当前已收盘，可直接破壁揭晓'); return; } autoPlaying = true; playGen += 1; renderHud(); scheduleNextAutoStep(playGen); };
  const enterTurbo = (prev) => { if (!isReplay() || !session || session.reveal || session.as_of_time >= '15:00:00') return; turboPrev = (prev && typeof prev === 'object') ? { ...prev } : { playing: autoPlaying && !turboActive, speed: autoSpeed }; turboActive = autoPlaying = true; playGen += 1; clearAutoTimer(); renderHud(); if (busy) pendingPlayKick = playGen; else scheduleNextAutoStep(playGen, 0); };
  const exitTurbo = (prev) => { if (!turboActive) return; const r = (prev && typeof prev === 'object') ? prev : turboPrev; turboActive = false; turboPrev = null; pendingPlayKick = 0; playGen += 1; clearAutoTimer(); flushReplay(); if (r && AUTOPLAY_CFG[r.speed]) autoSpeed = r.speed; if (r?.playing && isReplay() && session && !session.reveal && session.as_of_time < '15:00:00') { autoPlaying = true; renderHud(); if (busy) pendingPlayKick = playGen; else scheduleNextAutoStep(playGen); } else { autoPlaying = false; renderHud(); } };
  const cycleSpeed = () => { autoSpeed = AUTOPLAY_SPEEDS[(AUTOPLAY_SPEEDS.indexOf(autoSpeed) + 1) % AUTOPLAY_SPEEDS.length]; renderHud(); }, hideAlertPopup = () => { if (alertTimer) { clearTimeout(alertTimer); alertTimer = null; } if (alertEl) alertEl.hidden = true; };

  function showTriggeredAlerts(alerts, paused) {
    if (!Array.isArray(alerts) || !alerts.length) return;
    const f = alerts[0] || {}, host = doc?.body, fb = `🔔 模拟预警触发：${f.name || f.stock_name || f.ts_code || f.code || ''} ${f.message || f.reason || f.rule_type || ''}${paused ? '（已自动暂停）' : ''}`;
    if (!host || !doc?.createElement) { notify(fb); return; }
    if (!alertEl) {
      const box = doc.createElement('div'); if (!box) { notify(fb); return; }
      box.id = ALERT_POP_ID; box.className = 'sim-alert-pop'; box.hidden = true; box.setAttribute('data-un', '1'); box.setAttribute('role', 'alert');
      box.addEventListener?.('click', (ev) => { if (ev.target?.closest?.('[data-sim-alert-close]')) { hideAlertPopup(); return; } const jb = ev.target?.closest?.('[data-sim-alert-code]'); if (jb?.dataset.simAlertCode && typeof CustomEvent === 'function') doc.dispatchEvent?.(new CustomEvent('panel:open-kline', { detail: { code: jb.dataset.simAlertCode, name: jb.dataset.simAlertName || '' }, bubbles: true, cancelable: true })); });
      host.appendChild(box); alertEl = box;
    }
    const rows = alerts.slice(0, 5).map((a) => {
      const code = String(a.ts_code || a.code || '').trim(), name = String(a.name || a.stock_name || code || '标的').trim(), px = finiteOrNull(a.trigger_price ?? a.price), tm = String(a.hit_time || a.time || (session ? session.as_of_time.slice(0, 5) : ''));
      const btn = code ? `<button type="button" class="sim-alert-code" data-sim-alert-code="${escHtml(code)}" data-sim-alert-name="${escHtml(name)}">${escHtml(name)} <em>${escHtml(code)}</em></button>` : `<span class="sim-alert-name">${escHtml(name)}</span>`;
      return `<div class="sim-alert-row">${btn}<span class="sim-alert-msg">${escHtml(String(a.message || a.reason || a.summary || a.rule_type || '命中预警条件'))}${px !== null ? ` · ¥${px.toFixed(2)}` : ''}</span>${tm ? `<span class="sim-alert-tm">${escHtml(tm.slice(0, 5))}</span>` : ''}</div>`;
    }).join('');
    alertEl.innerHTML = `<div class="sim-alert-hd"><span class="sim-alert-title">🔔 模拟预警触发 (${alerts.length})</span>${paused ? '<span class="sim-alert-paused">已自动暂停</span>' : ''}<button type="button" class="sim-alert-x" data-sim-alert-close="1" aria-label="关闭">✕</button></div><div class="sim-alert-body">${rows}</div>`;
    alertEl.hidden = false; if (alertTimer) clearTimeout(alertTimer); alertTimer = setTimeout(hideAlertPopup, 9000);
  }
  const isBtnLocked = (btn, lockedSet) => { if (btn?.dataset?.groupKeys) { const pids = String(btn.dataset.groupKeys).split(',').map((k) => k.trim().split('::')[0]).filter(Boolean); return pids.length > 0 && pids.every((p) => lockedSet.has(p)); } const pid = (btn?.dataset?.cardKey || '').split('::')[0]; return !!pid && lockedSet.has(pid); };
  function applyBtnLockState(btn, shouldLock, noteHint) {
    const pid = (btn?.dataset?.cardKey || '').split('::')[0], ds = btn?.dataset;
    if (shouldLock) {
      if (ds) { ds.simOrigTitle ??= btn.title || ''; ds.simOrigLabel ??= btn.getAttribute?.('aria-label') || btn.title || ''; if (noteHint && ds.simOrigAriaDis === undefined) ds.simOrigAriaDis = btn.getAttribute?.('aria-disabled') != null ? String(btn.getAttribute('aria-disabled')) : ''; ds.simLocked = '1'; }
      const hint = noteHint || `🔒 ${ds?.simOrigLabel || pid}（时光机防剧透已锁定）`;
      btn.classList?.add('is-sim-locked'); btn.title = hint; btn.setAttribute?.('aria-label', hint); if (noteHint) btn.setAttribute?.('aria-disabled', 'true');
      if ((!noteHint || btn.classList?.contains('rail-btn')) && !btn.querySelector?.(`.${LOCK_ICO_CLS}`) && btn.appendChild) { const ico = doc?.createElement?.('span'); if (ico) { ico.className = LOCK_ICO_CLS; ico.setAttribute('aria-hidden', 'true'); ico.textContent = '🔒'; btn.appendChild(ico); } }
      return;
    }
    btn.classList?.remove('is-sim-locked'); btn.querySelector?.(`.${LOCK_ICO_CLS}`)?.remove?.(); if (!ds) return; delete ds.simLocked;
    if (ds.simOrigTitle !== undefined) { btn.title = ds.simOrigTitle; delete ds.simOrigTitle; } if (ds.simOrigLabel !== undefined) { btn.setAttribute?.('aria-label', ds.simOrigLabel); delete ds.simOrigLabel; }
    if (ds.simOrigAriaDis !== undefined) { if (ds.simOrigAriaDis) btn.setAttribute?.('aria-disabled', ds.simOrigAriaDis); else btn.removeAttribute?.('aria-disabled'); delete ds.simOrigAriaDis; }
  }
  const onNoteLockClick = (ev) => { if (!isReplay()) return; stopEv(ev); notify(NOTE_LOCK_MSG); };
  function syncNoteLocks(active) {
    if (!active && !noteLockEls.size) return;
    if (!active) { noteLockEls.forEach((b) => { b.removeEventListener?.('click', onNoteLockClick, true); applyBtnLockState(b, false); }); noteLockEls.clear(); return; }
    try { win?.__v2NotesPanel?.close?.(); } catch (_) {} try { win?.__v2Note?.setMode?.(false); } catch (_) {}
    const out = new Set(), add = (n) => { if (n && typeof n === 'object') out.add(n); };
    [el?.railNotes, el?.railNote, el?.railNoteBtn, doc?.getElementById?.('rail-notes'), doc?.getElementById?.('rail-note-btn')].forEach(add);
    ['#rail-notes', '#rail-note-btn', '.un-fab'].forEach((s) => { try { Array.from(doc?.querySelectorAll?.(s) || []).forEach(add); } catch (_) {} });
    out.forEach((b) => { applyBtnLockState(b, true, NOTE_LOCK_MSG); if (!noteLockEls.has(b) && b.addEventListener) { b.addEventListener('click', onNoteLockClick, true); noteLockEls.add(b); } });
  }
  function syncRailLocks() {
    const active = isReplay() && !!session; syncNoteLocks(active); const wrap = el?.railTabs; if (!wrap?.querySelectorAll) return;
    const oldSep = wrap.querySelector?.(`.${SEP_CLS}`) || null; if (!active && !railModified && !oldSep) return;
    const lockedSet = new Set(active ? (session.locked_plugins || DEFAULT_LOCKED_PLUGINS) : []), btns = Array.from(wrap.querySelectorAll('.rail-btn')), unlocked = [], locked = [];
    btns.forEach((b, i) => { const lk = active && isBtnLocked(b, lockedSet); if (b.dataset) b.dataset.navOrigIdx ??= String(i); applyBtnLockState(b, lk); (lk ? locked : unlocked).push(b); });
    Array.from(el?.railUtilTabs?.querySelectorAll?.('.rail-btn') || []).forEach((b) => applyBtnLockState(b, active && isBtnLocked(b, lockedSet)));
    oldSep?.remove?.(); const byOrig = (a, b) => Number(a.dataset?.navOrigIdx || 0) - Number(b.dataset?.navOrigIdx || 0);
    if (wrap.appendChild) {
      if (active) { unlocked.sort(byOrig).forEach((b) => wrap.appendChild(b)); if (locked.length) { const sep = doc?.createElement?.('div'); if (sep) { sep.className = SEP_CLS; sep.setAttribute('role', 'separator'); sep.setAttribute('aria-hidden', 'true'); wrap.appendChild(sep); } locked.sort(byOrig).forEach((b) => wrap.appendChild(b)); } }
      else btns.slice().sort(byOrig).forEach((b) => wrap.appendChild(b));
    }
    railModified = active;
    if (active && state?.active?.key && isCardLocked(state.active.key) && typeof selectCard === 'function') { const target = unlocked.find((b) => b.dataset?.cardKey === 'dashboard::dashboard.main') || unlocked[0]; selectCard(target?.dataset?.cardKey || 'dashboard::dashboard.main'); notify('🔒 时光机防剧透已锁定当前页，已切换至仪表盘'); }
    syncNavActive?.(null, { immediate: true });
  }
  const onRailClick = (ev) => { const b = isReplay() ? ev?.target?.closest?.('.rail-btn.is-sim-locked') : null; if (!b) return; stopEv(ev); notify(`🔒 「${b.dataset?.simOrigLabel || '该页面'}」时光机防剧透已锁定`); };
  const toggleEv = (t, type, fn, cap, cur, on) => { if (!t) return cur; if (on && !cur) { t.addEventListener?.(type, fn, cap); return true; } if (!on && cur) { t.removeEventListener?.(type, fn, cap); return false; } return cur; };
  const bindRailClick = (on) => { railClickBound = toggleEv(el?.railTabs, 'click', onRailClick, true, railClickBound, on); utilClickBound = toggleEv(el?.railUtilTabs, 'click', onRailClick, true, utilClickBound, on); };
  const openSimDojo = () => { const pool = (state?.allCards?.length ? state.allCards : state?.cards) || []; selectCard?.(pool.find((c) => c && (c.key === 'sim::sim.main' || c.pluginId === 'sim'))?.key || 'sim::sim.main'); };
  const buildHumanLedgerAccounts = () => (session ? [{ id: 'human', name: '我', isHuman: true, positions: Array.isArray(session.positions) ? session.positions : [], cond_orders: Array.isArray(session.cond_orders) ? session.cond_orders : [], pending_orders: Array.isArray(session.pending_orders) ? session.pending_orders : [] }] : []);
  const ensureLedgerPop = () => (ledgerPop || (ledgerPop = createSimLedgerPopover({ win, doc, popId: 'sim-ledger-popover-human', onOpenKline: (code, name) => { if (code && typeof CustomEvent === 'function') doc?.dispatchEvent?.(new CustomEvent('panel:open-kline', { detail: { code, name: name || '' }, bubbles: true, cancelable: true })); }, onOpenDojo: openSimDojo })));
  if (win && !win.__createSimLedgerPopover) win.__createSimLedgerPopover = createSimLedgerPopover;
  function ensureHud() {
    const host = doc?.body || el?.main; if (hudEl || !doc?.createElement || !host) return hudEl;
    const bar = doc.createElement('div'); if (!bar) return null;
    bar.id = HUD_ID; bar.className = 'sim-hud'; bar.hidden = true; bar.innerHTML = HUD_MARKUP; bar.setAttribute('data-un', '1'); bar.setAttribute('role', 'region'); bar.setAttribute('aria-label', '时光机时空控制栏');
    bar.addEventListener('click', (ev) => {
      const btn = ev.target?.closest?.('button'); if (!btn || btn.disabled) return;
      if (btn.dataset.simStep) { stopAutoplay({ flush: busy }); step({ minutes: Number(btn.dataset.simStep) }); return; }
      if (btn.dataset.simTarget) { stopAutoplay({ flush: busy }); step({ target_time: btn.dataset.simTarget }); return; }
      ({ autoplay: toggleAutoplay, speed: cycleSpeed, turbo: () => (turboActive ? exitTurbo(turboPrev) : enterTurbo()), jump_anomaly: () => { stopAutoplay({ flush: busy }); jumpAnomaly(); }, reveal: () => { stopAutoplay({ flush: busy }); reveal(); }, next_day: () => { stopAutoplay({ flush: busy }); nextDay(); }, exit: () => exitReplay({ hardReload: true }), open_sim: () => { ensureLedgerPop().toggle(btn, buildHumanLedgerAccounts(), { title: '我的模拟持仓' }); } })[btn.dataset.simAct]?.();
    });
    if (host.appendChild) host.appendChild(bar); else host.insertBefore?.(bar, host.firstChild);
    hudEl = bar; const RO = win?.ResizeObserver || (typeof ResizeObserver === 'function' ? ResizeObserver : null); if (RO) { hudRO = new RO(syncHudHeight); try { hudRO.observe(bar); } catch (_) {} }
    return hudEl;
  }
  function renderHud() {
    const active = isReplay() && session;
    if (doc?.documentElement) { if (active) { if (doc.documentElement.getAttribute('data-sim-mode') !== 'replay') doc.documentElement.setAttribute('data-sim-mode', 'replay'); } else doc.documentElement.removeAttribute('data-sim-mode'); }
    if (!active) { ledgerPop?.close?.(); if (hudEl) { hudEl.hidden = true; hudEl.classList.remove('is-turbo'); } lastHudH = 0; setRootStyle('--sim-hud-h', null); return; }
    const bar = ensureHud(); if (!bar) return; if (bar.hidden) bar.hidden = false; bar.classList.toggle('is-turbo', turboActive);
    const q = (s) => bar.querySelector(s), setTxt = (s, t) => { const n = q(s); if (n && n.textContent !== t) n.textContent = t; return n; }, setCls = (n, c) => { if (n && n.className !== c) n.className = c; }, setDis = (n, d) => { if (n && Boolean(n.disabled) !== Boolean(d)) n.disabled = Boolean(d); };
    const turboInd = q('[data-sim-field="turbo"]'); if (turboInd && turboInd.hidden !== !turboActive) turboInd.hidden = !turboActive;
    setTxt('[data-sim-field="clock"]', `${formatSimDate(session.as_of_date)} ${session.as_of_time.slice(0, 5)}`); setCls(setTxt('[data-sim-field="phase"]', session.phase_label), `sim-hud-phase ${session.phase_cls || ''}`);
    setTxt('[data-sim-field="tier"]', session.tier_label || '时光回放'); setTxt('[data-sim-field="equity"]', fmtEquity(session.ledger_equity)); setTxt('[data-sim-field="pos"]', String(session.ledger_positions || 0));
    setCls(setTxt('[data-sim-field="pnl"]', fmtPct(session.ledger_day_pnl_pct)), `sim-hud-kv${session.ledger_day_pnl_pct > 0 ? ' is-up' : (session.ledger_day_pnl_pct < 0 ? ' is-down' : '')}`);
    const closed = session.as_of_time >= '15:00:00', playing = autoPlaying || turboActive, lk = hudLocking;
    for (const b of bar.querySelectorAll('[data-sim-step],[data-sim-target],[data-sim-act="jump_anomaly"]')) setDis(b, lk || session.reveal || closed);
    const [autoBtn, spdBtn, turboBtn, revBtn, nextBtn] = ['autoplay', 'speed', 'turbo', 'reveal', 'next_day'].map((a) => q(`[data-sim-act="${a}"]`));
    if (autoBtn) { setDis(autoBtn, (lk && !playing) || session.reveal || closed); autoBtn.classList.toggle('is-playing', playing); autoBtn.setAttribute('aria-pressed', String(playing)); autoBtn.textContent = playing ? '⏸ 暂停' : '▶ 自动'; }
    if (spdBtn) { setDis(spdBtn, lk && !autoPlaying); spdBtn.textContent = `${autoSpeed}x`; }
    if (turboBtn) { setDis(turboBtn, session.reveal || closed); turboBtn.classList.toggle('is-active', turboActive); turboBtn.setAttribute('aria-pressed', String(turboActive)); }
    if (revBtn) { setDis(revBtn, lk || session.reveal); revBtn.classList.toggle('is-ready', closed && !session.reveal); revBtn.classList.toggle('is-done', session.reveal); revBtn.textContent = session.reveal ? '🔓 已揭晓' : '🔓 破壁揭晓'; }
    if (nextBtn) { setDis(nextBtn, lk || !session.can_next_day); nextBtn.title = session.can_next_day ? '推进至下一交易日 09:25' : '请先在 15:00 后破壁揭晓当日'; }
    if (ledgerPop?.isOpen?.()) ledgerPop.update(buildHumanLedgerAccounts(), { title: '我的模拟持仓' });
    syncHudHeight();
  }

  const readNewsPrefs = () => { const r = stGet(ls, 'v2.sim.newsPopupPrefs'); try { const d = r ? JSON.parse(r) : null; return { pm: d?.popupMode || 'mine_s_plus', ap: d?.autoPause || 'mine_s' }; } catch (_) { return { pm: 'mine_s_plus', ap: 'mine_s' }; } }, lazyLoadNewsPop = () => { if (newsPopLoaded) return; newsPopLoaded = true; try { const p = cfgEnv.loadNewsPopup ? cfgEnv.loadNewsPopup() : import('/plugins/sim/frontend/replay_news_pop.js'); Promise.resolve(p).catch(() => { newsPopLoaded = false; }); } catch (_) { newsPopLoaded = false; } };
  const dispatchNewsPop = (p) => { if (!simEnabled) return; if (p?.action === 'show') pendingNewsPop = p; else if (p?.action === 'clear' || p?.action === 'destroy') pendingNewsPop = null; if (p?.action === 'show' && !newsPopHandlers.size) lazyLoadNewsPop(); safeEach(newsPopHandlers, (fn) => fn(p)); }, registerNewsPopup = (fn) => { if (!simEnabled || typeof fn !== 'function') return () => {}; newsPopHandlers.add(fn); if (pendingNewsPop) { try { fn(pendingNewsPop); } catch (_) {} } return () => newsPopHandlers.delete(fn); };
  async function postSimReplay(endpoint, body) {
    if (!isReplay() || !session || busy) return null;
    busy = true; if (endpoint !== 'step') { hudLocking = true; renderHud(); }
    try {
      if (flushInflight) await flushInflight; if (!isReplay() || !session) return null;
      const np = endpoint === 'step' ? readNewsPrefs() : null, reqBody = np ? { news_popup_mode: np.pm, news_auto_pause: np.ap, ...(body || {}) } : (body || {});
      const res = await postJson(`/api/p/sim/replay/${endpoint}`, { session_id: session.session_id, ...reqBody }), text = await res.text();
      let data = null; try { data = text ? JSON.parse(text) : null; } catch (_) {}
      if (!res.ok) { notify('时光机请求失败：' + (data?.detail || data?.error || text || ('HTTP ' + res.status))); return null; }
      const next = normalizeSimSession(data?.session || data); if (next) updateSession(next);
      if (Array.isArray(data?.triggered_alerts) && data.triggered_alerts.length) { const p = data.auto_pause === true || (data.auto_pause !== false && session?.auto_pause !== false); if (p) stopAutoplay({ flush: true }); showTriggeredAlerts(data.triggered_alerts, p); }
      if (data?.news_auto_paused === true) stopAutoplay({ flush: true }); if (Array.isArray(data?.triggered_news) && data.triggered_news.length) dispatchNewsPop({ action: 'show', items: data.triggered_news, paused: Boolean(data.news_auto_paused), fast: Boolean(reqBody?.fast || turboActive) });
      if (data && (data.notice || data.breakpoint_msg || data.message)) notify(String(data.notice || data.breakpoint_msg || data.message));
      return data;
    } catch (err) { notify('时光机通信异常：' + (err?.message || String(err))); return null; }
    finally { const wasLock = hudLocking; busy = hudLocking = false; if (wasLock) renderHud(); if (pendingFlush && isReplay() && session) { pendingFlush = false; flushReplay(); } if (pendingPlayKick && pendingPlayKick === playGen && (autoPlaying || turboActive)) { const g = pendingPlayKick; pendingPlayKick = 0; scheduleNextAutoStep(g, 0); } }
  }
  const step = (p) => postSimReplay('step', p), jumpAnomaly = (p) => postSimReplay('jump_anomaly', p), reveal = (p) => postSimReplay('reveal', p).then((d) => { if (d && !d.notice && !d.message) notify('🔓 已破壁揭晓当日复盘与后市视角'); return d; }), nextDay = (p) => { dispatchNewsPop({ action: 'clear' }); return postSimReplay('next_day', p).then((d) => { if (d && !d.notice && !d.message && session) notify(`⏭ 已推进至下一交易日 ${formatSimDate(session.as_of_date)}`); return d; }); };
  const applySession = (norm, opts) => { const prev = getSession(); session = norm; persistSession(session); bindRailClick(true); renderHud(); syncRailLocks(); if (!opts?.silent) emitClockChange(getSession(), prev); return getSession(); }, enterReplay = (raw, opts) => (!simEnabled ? null : ((raw = normalizeSimSession(raw)) ? applySession(raw, opts) : null));
  const updateSession = (patch, opts) => (!simEnabled ? null : (!session ? enterReplay(patch, opts) : ((patch = normalizeSimSession((patch && typeof patch === 'object') ? { ...session, ...(patch.session || patch) } : session)) ? applySession(patch, opts) : null))), setActiveUniverse = (uid) => { activeUniverse = simEnabled ? String(uid || '').trim() : ''; if (simEnabled) { stSet(ls, SIM_UNIVERSE_LS_KEY, activeUniverse); emitWin('panel:sim-universe-change', { universe: activeUniverse }); } return activeUniverse; };
  async function exitReplay(opts) {
    if (exiting) return; const prev = getSession(), wasReplay = !!prev; stopAutoplay({ flush: false }); hideAlertPopup(); dispatchNewsPop({ action: 'clear' });
    if (simEnabled && opts?.notifyBackend !== false && wasReplay) { exiting = true; try { await postJson('/api/p/sim/replay/stop', prev.session_id ? { session_id: prev.session_id } : {}); } catch (_) {} finally { exiting = false; } }
    session = null; persistSession(null); renderHud(); syncRailLocks();
    if (opts?.hardReload && typeof loc?.reload === 'function') { clearFrontendCaches(buildClockChangeDetail(null, prev)); loc.reload(); return; }
    if (wasReplay) { if (opts?.silent !== true) notify('✓ 已退出时光机，恢复实盘模式'); emitClockChange(null, prev); }
  }
  const lazyLoadDashSlot = () => { dashSlotLoaded = true; try { const p = cfgEnv.loadDashboardSlot ? cfgEnv.loadDashboardSlot() : import('/plugins/sim/frontend/dashboard_slot.js'); Promise.resolve(p).catch(() => { dashSlotLoaded = false; }); } catch (_) { dashSlotLoaded = false; } }, registerDashboardSlot = (fn) => { if (!simEnabled || typeof fn !== 'function') return () => {}; dashSlotHandlers.add(fn); if (lastDashSlot) { try { fn(lastDashSlot); } catch (_) {} } return () => dashSlotHandlers.delete(fn); };
  function handleDashboardSlot(evOrDetail) {
    if (!simEnabled || !evOrDetail || typeof evOrDetail !== 'object') return;
    const isEv = evOrDetail.detail !== undefined; if (isEv) { if (evOrDetail._v2DashHandled) return; evOrDetail._v2DashHandled = true; }
    const detail = isEv ? evOrDetail.detail : evOrDetail; if (!detail || typeof detail !== 'object') return;
    lastDashSlot = detail.action === 'unmount' ? null : detail;
    if (detail.action !== 'unmount' && !dashSlotHandlers.size) { if (!dashSlotLoaded) lazyLoadDashSlot(); return; }
    safeEach(dashSlotHandlers, (fn) => fn(detail));
  }
  function teardownBridge(clearDom) {
    stopAutoplay({ flush: false }); hideAlertPopup(); ledgerPop?.destroy?.(); ledgerPop = null; dispatchNewsPop({ action: clearDom ? 'destroy' : 'clear' }); unregHudHotkeys?.(); unregHudHotkeys = null; hotkeyCtl?.destroy(); hotkeyCtl = null;
    if (win && wrappedFetch && win.fetch === wrappedFetch && origFetch) win.fetch = origFetch; wrappedFetch = origFetch = null;
    bindRailClick(false); dashSlotBound = toggleEv(doc, 'panel:dashboard-slot', handleDashboardSlot, false, dashSlotBound, false); syncNoteLocks(false); setRootStyle('--sim-hud-h', null); hudRO?.disconnect(); hudRO = null;
    if (clearDom) {
      const slotEl = lastDashSlot?.slotEl || null, root = doc?.querySelectorAll ? doc : (doc?.body?.querySelectorAll ? doc.body : null);
      safeEach(dashSlotHandlers, (fn) => fn({ action: 'unmount', slotEl }));
      if (root) { try { Array.from(root.querySelectorAll('.sim-modal-scrim')).forEach((n) => n?.remove?.()); } catch (_) {} }
      doc?.documentElement?.removeAttribute?.('data-sim-mode'); hudEl?.remove?.(); alertEl?.remove?.(); if (slotEl) { slotEl.hidden = true; slotEl.textContent = ''; }
      hudEl = alertEl = lastDashSlot = pendingNewsPop = null; dashSlotLoaded = newsPopLoaded = false; dashSlotHandlers.clear(); newsPopHandlers.clear();
    }
    if (win?.__v2SimShell === publicApi) delete win.__v2SimShell;
  }
  const listUniverses = (mode = 'live_paper') => (!simEnabled ? Promise.resolve([]) : rawFetchCall(`/api/p/sim/universes?mode=${encodeURIComponent(mode)}`, { headers: { Accept: 'application/json' }, cache: 'no-store' }).then((r) => (r?.ok ? r.json() : null)).then((d) => (Array.isArray(d?.universes) ? d.universes : (Array.isArray(d) ? d : []))).catch(() => [])), createUniverse = (body) => (!simEnabled ? Promise.reject(new Error('多账本插件未启用')) : postJsonChecked('/api/p/sim/universes', { mode: 'live_paper', set_active: false, ...(body || {}) }).then((d) => d?.universe || d));
  const deleteUniverse = (uid) => { const t = String(uid || '').trim(); return (!simEnabled || !t) ? Promise.reject(new Error(simEnabled ? '缺少实验舱 ID' : '多账本插件未启用')) : postJsonChecked(`/api/p/sim/universe/${encodeURIComponent(t)}/delete`, {}).then((d) => { if (activeUniverse === t) setActiveUniverse(''); return d; }); };
  const publicApi = { enterReplay, updateSession, exitReplay, isReplay, getSession, isCardLocked, step, jumpAnomaly, flush: flushReplay, reveal, nextDay, toggleAutoplay, stopAutoplay, isTurbo: () => turboActive, setActiveUniverse, getActiveUniverse, listUniverses, createUniverse, deleteUniverse, registerDashboardSlot, getDashboardSlot: () => lastDashSlot, registerNewsPopup, registerHotkeyHandler: (p, h) => (hotkeyCtl ? hotkeyCtl.registerHandler(p, h) : () => {}), unregisterHotkeyHandler: (h) => hotkeyCtl?.unregisterHandler(h), registerCacheClearer: (fn) => { if (typeof fn === 'function') cacheClearers.add(fn); } };
  async function syncPluginEnabled(plugins) {
    if (!isSimPluginEnabled(plugins)) { simEnabled = false; activeUniverse = ''; session = null; persistSession(null); teardownBridge(true); syncRailLocks(); return false; }
    simEnabled = true; installFetchInterceptor(); if (!activeUniverse) activeUniverse = String(stGet(ls, SIM_UNIVERSE_LS_KEY) || '').trim();
    if (!hotkeyCtl) { hotkeyCtl = createSimHotkeyController({ win, doc }); unregHudHotkeys = hotkeyCtl.registerHandler(10, { isActive: () => isReplay() && !!session, togglePlay: toggleAutoplay, getState: () => ({ playing: autoPlaying && !turboActive, speed: autoSpeed }), enterTurbo, exitTurbo, step: (o) => { if (!isReplay() || !session || busy) return; if (session.reveal || session.as_of_time >= '15:00:00') { notify('当前已收盘，可直接破壁揭晓'); return; } stopAutoplay({ flush: false }); step({ minutes: o?.fast ? 10 : 1 }); } }); }
    bindRailClick(true); dashSlotBound = toggleEv(doc, 'panel:dashboard-slot', handleDashboardSlot, false, dashSlotBound, true); if (win) win.__v2SimShell = publicApi;
    if (session) { renderHud(); syncRailLocks(); return true; }
    const cached = readStoredSession(); if (!cached) return true;
    try { const live = await fetchActiveSession(cached.session_id); if (live) enterReplay(live, { silent: true }); else await exitReplay({ notifyBackend: false, silent: true }); } catch (_) { await exitReplay({ notifyBackend: false, silent: true }); }
    return true;
  }
  return { ...publicApi, syncPluginEnabled, syncRailLocks, handleDashboardSlot, destroy: () => teardownBridge(false) };
}
