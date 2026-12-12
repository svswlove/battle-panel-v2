// 面板 v2 壳 · 可插拔时光机桥（Chrono HUD、同源 /api/* fetch 拦截、Tier C 侧栏锁标与会话恢复）
// 铁律：仅在 /_plugins 中存在已启用的 sim 插件时激活；禁用/卸载时零请求、零 DOM 残留、原样透传 fetch。

export const SIM_SS_KEY = 'v2.sim.replaySession';
export const DEFAULT_LOCKED_PLUGINS = ['concept', 'valuation', 'ops', 'alert', 'selection', 'event', 'daxiao'];

const HUD_ID = 'sim-chrono-hud';
const AUTOPLAY_CFG = { 1: { minutes: 5, delayMs: 2500 }, 3: { minutes: 15, delayMs: 1400 } };
const TIER_LABELS = { full_fidelity: '满血20日', campaign_65d: '65日战役', dojo_2y: '2年道场' };

const HUD_MARKUP = '<div class="sim-hud-meta"><span class="sim-hud-badge">REPLAY</span>'
  + '<span class="sim-hud-clock" data-sim-field="clock">—</span><span class="sim-hud-phase" data-sim-field="phase">盘中</span>'
  + '<span class="sim-hud-tier" data-sim-field="tier">时光回放</span></div><div class="sim-hud-steps">'
  + '<button type="button" class="sim-hud-btn" data-sim-step="5">+5m</button>'
  + '<button type="button" class="sim-hud-btn" data-sim-step="15">+15m</button>'
  + '<button type="button" class="sim-hud-btn" data-sim-step="30">+30m</button>'
  + '<button type="button" class="sim-hud-btn" data-sim-target="14:30:00">跳14:30</button>'
  + '<button type="button" class="sim-hud-btn" data-sim-target="15:00:00">15:00收盘</button>'
  + '<button type="button" class="sim-hud-btn" data-sim-act="autoplay" aria-pressed="false">▶ 自动</button>'
  + '<button type="button" class="sim-hud-btn is-speed" data-sim-act="speed" title="切换自动推进倍速">1x</button></div>'
  + '<div class="sim-hud-flow"><button type="button" class="sim-hud-btn is-reveal" data-sim-act="reveal">🔓 破壁揭晓</button>'
  + '<button type="button" class="sim-hud-btn is-next" data-sim-act="next_day" disabled>⏭ 下一日</button></div>'
  + '<div class="sim-hud-right"><button type="button" class="sim-hud-ledger" data-sim-act="open_sim" title="前往模拟道场查看战役账本">'
  + '<span class="sim-hud-kv">净值 <b data-sim-field="equity">—</b></span><span class="sim-hud-kv" data-sim-field="pnl">—</span>'
  + '<span class="sim-hud-kv">持仓 <b data-sim-field="pos">0</b></span></button>'
  + '<button type="button" class="sim-hud-exit" data-sim-act="exit">⏏ 返回实盘</button></div>';

export function isSimPluginEnabled(plugins) {
  return Array.isArray(plugins) && plugins.some((p) => !!(p && p.id === 'sim' && p.enabled !== false));
}

export function normalizeSimTime(raw) {
  const s = String(raw || '').trim();
  if (/^\d{2}:\d{2}:\d{2}$/.test(s)) return s;
  if (/^\d{2}:\d{2}$/.test(s)) return s + ':00';
  const d = s.replace(/\D/g, '');
  if (d.length === 4) return d.slice(0, 2) + ':' + d.slice(2, 4) + ':00';
  if (d.length >= 6) return d.slice(0, 2) + ':' + d.slice(2, 4) + ':' + d.slice(4, 6);
  return '09:30:00';
}

export function formatSimDate(d8) {
  const s = String(d8 || '').replace(/\D/g, '').slice(0, 8);
  return s.length === 8 ? (s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8)) : (s || '----');
}

export function phaseMetaOf(asOfTime, reveal, overrideLabel) {
  if (reveal) return { cls: 'is-reveal', label: '已揭晓' };
  const t = normalizeSimTime(asOfTime);
  const cls = t >= '15:00:00' ? 'is-close' : (t < '09:30:00' ? 'is-pre' : 'is-live');
  if (overrideLabel) return { cls, label: String(overrideLabel) };
  return { cls, label: t < '09:30:00' ? '盘前' : (t < '15:00:00' ? '盘中' : '已收盘') };
}

function finiteOrNull(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function normalizeSimSession(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const s = (raw.session && typeof raw.session === 'object') ? Object.assign({}, raw, raw.session) : raw;
  const sessionId = String(s.session_id || s.id || s.uid || '').trim();
  const asOfDate = String(s.as_of_date || s.trade_date || s.date || '').replace(/\D/g, '').slice(0, 8);
  if (!sessionId && !asOfDate) return null;

  const asOfTime = normalizeSimTime(s.as_of_time || s.sim_time || s.time || '09:30:00');
  const reveal = Boolean(s.reveal || s.revealed || s.is_revealed);
  const locked = Array.isArray(s.locked_plugins)
    ? s.locked_plugins.map((x) => String(x || '').trim()).filter(Boolean) : DEFAULT_LOCKED_PLUGINS.slice();
  const acct = (s.account && typeof s.account === 'object') ? s.account
    : ((s.ledger && typeof s.ledger === 'object') ? s.ledger : s);
  const equity = finiteOrNull(acct.nav ?? acct.equity ?? acct.total_equity ?? acct.total_assets ?? s.nav ?? s.equity);
  const dayPnlPct = finiteOrNull(acct.day_pnl_pct ?? acct.daily_pnl_pct ?? acct.pnl_pct ?? acct.return_pct ?? s.day_pnl_pct ?? s.pnl_pct);
  let posCount = finiteOrNull(acct.position_count ?? acct.positions_count ?? s.position_count ?? s.positions_count);
  if (posCount === null) {
    const pos = acct.positions ?? s.positions;
    posCount = Array.isArray(pos) ? pos.length : (pos && typeof pos === 'object' ? Object.keys(pos).length : 0);
  }
  const tierKey = String(s.window_tier || s.fidelity || s.tier || '').trim();
  const tierLabel = String(s.window_label || s.tier_label || TIER_LABELS[tierKey] || '时光回放').trim();
  const phase = phaseMetaOf(asOfTime, reveal, s.phase_label);

  return Object.assign({}, s, {
    session_id: sessionId, as_of_date: asOfDate, as_of_time: asOfTime, reveal,
    locked_plugins: locked, tier_label: tierLabel, phase_label: phase.label, phase_cls: phase.cls,
    can_next_day: s.can_next_day != null ? Boolean(s.can_next_day) : reveal,
    ledger_equity: equity, ledger_day_pnl_pct: dayPnlPct,
    ledger_positions: Math.max(0, Math.round(posCount || 0)),
  });
}

export function shouldInterceptSimUrl(input, baseOrigin) {
  const rawUrl = typeof input === 'string' ? input
    : (input instanceof URL ? input.href : (input && typeof input.url === 'string' ? input.url : ''));
  if (!rawUrl) return false;
  const origin = (baseOrigin && baseOrigin !== 'null') ? baseOrigin : 'http://localhost';
  let parsed;
  try { parsed = new URL(rawUrl, origin); } catch (err) { return false; }
  if (parsed.origin !== origin) return false;
  const p = parsed.pathname || '';
  return p.startsWith('/api/') && p !== '/api/p/sim' && !p.startsWith('/api/p/sim/');
}

export function buildSimHeaders(session, input, init) {
  const headers = new Headers();
  if (input && typeof input === 'object' && input.headers) new Headers(input.headers).forEach((v, k) => { headers.set(k, v); });
  if (init && init.headers) new Headers(init.headers).forEach((v, k) => { headers.set(k, v); });
  if (session.session_id) headers.set('X-Sim-Session', String(session.session_id));
  if (session.as_of_date) headers.set('X-Sim-Date', String(session.as_of_date));
  if (session.as_of_time) headers.set('X-Sim-Time', String(session.as_of_time));
  headers.set('X-Sim-Reveal', session.reveal ? '1' : '0');
  return headers;
}
export function createSimFetchWrapper({ rawFetch, isEnabled, isReplay, getSession, getOrigin }) {
  return function simInterceptedFetch(input, init) {
    if (!isEnabled() || !isReplay()) return arguments.length < 2 ? rawFetch(input) : rawFetch(input, init);
    const sess = getSession();
    const origin = typeof getOrigin === 'function' ? getOrigin() : 'http://localhost';
    if (!sess || !shouldInterceptSimUrl(input, origin)) return arguments.length < 2 ? rawFetch(input) : rawFetch(input, init);
    return rawFetch(input, Object.assign({}, init || {}, { headers: buildSimHeaders(sess, input, init), cache: 'no-store' }));
  };
}
function fmtEquity(v) {
  const n = finiteOrNull(v);
  if (n === null) return '—';
  return Math.abs(n) >= 1e5 ? ((n / 1e4).toFixed(2) + '万') : n.toFixed(Math.abs(n) >= 100 ? 0 : 3);
}
function fmtPct(v) { const n = finiteOrNull(v); return n === null ? '—' : ((n > 0 ? '+' : '') + n.toFixed(2) + '%'); }

export function createSimShellBridge({ el, state, selectCard, toast, env } = {}) {
  const cfgEnv = env || {};
  const win = cfgEnv.win !== undefined ? cfgEnv.win : (typeof window !== 'undefined' ? window : null);
  const doc = cfgEnv.doc !== undefined ? cfgEnv.doc : (typeof document !== 'undefined' ? document : null);
  const storage = cfgEnv.storage !== undefined ? cfgEnv.storage : (typeof sessionStorage !== 'undefined' ? sessionStorage : null);
  const loc = cfgEnv.loc !== undefined ? cfgEnv.loc : (typeof location !== 'undefined' ? location : null);
  const notify = typeof toast === 'function' ? toast : () => {};

  let simEnabled = false, session = null, hudEl = null, busy = false, exiting = false;
  let autoPlaying = false, autoSpeed = 1, autoTimer = null;
  let origFetch = null, wrappedFetch = null, railClickBound = false;
  const cacheClearers = new Set();

  const getOrigin = () => ((loc && loc.origin && loc.origin !== 'null') ? loc.origin : 'http://localhost');
  const isReplay = () => simEnabled && !!session;
  const getSession = () => (session ? Object.assign({}, session) : null);

  function rawFetchCall(input, init) {
    const fn = cfgEnv.fetch || origFetch || (win && win.fetch);
    if (typeof fn !== 'function') return Promise.reject(new Error('fetch unavailable'));
    if (cfgEnv.fetch) return arguments.length < 2 ? fn(input) : fn(input, init);
    return arguments.length < 2 ? fn.call(win, input) : fn.call(win, input, init);
  }
  function persistSession(sess) {
    if (!storage) return;
    try { if (sess) storage.setItem(SIM_SS_KEY, JSON.stringify(sess)); else storage.removeItem(SIM_SS_KEY); } catch (err) { /* 忽略 */ }
  }
  function readStoredSession() {
    if (!storage) return null;
    try { const raw = storage.getItem(SIM_SS_KEY); return raw ? normalizeSimSession(JSON.parse(raw)) : null; } catch (err) { return null; }
  }
  function installFetchInterceptor() {
    if (!win || wrappedFetch) return;
    if (typeof (cfgEnv.fetch || win.fetch) !== 'function') return;
    origFetch = win.fetch;
    const boundBase = cfgEnv.fetch || function (i, o) { return arguments.length < 2 ? origFetch.call(win, i) : origFetch.call(win, i, o); };
    wrappedFetch = createSimFetchWrapper({ rawFetch: boundBase, isEnabled: () => simEnabled, isReplay, getSession, getOrigin });
    win.fetch = wrappedFetch;
  }
  function uninstallFetchInterceptor() {
    if (win && wrappedFetch && win.fetch === wrappedFetch && origFetch) win.fetch = origFetch;
    wrappedFetch = null; origFetch = null;
  }
  function clearFrontendCaches() {
    const snap = getSession();
    cacheClearers.forEach((fn) => { try { fn(snap); } catch (err) { /* 忽略 */ } });
    if (win && Array.isArray(win.__v2SimCacheClearers)) {
      win.__v2SimCacheClearers.forEach((fn) => { try { if (typeof fn === 'function') fn(snap); } catch (err) { /* 忽略 */ } });
    }
  }
  function emitClockChange(detail) {
    clearFrontendCaches();
    if (win && typeof win.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      win.dispatchEvent(new CustomEvent('panel:sim-clock-change', { detail }));
    }
  }
  function stopAutoplay() {
    autoPlaying = false;
    if (autoTimer) { clearTimeout(autoTimer); autoTimer = null; }
    renderHud();
  }

  function scheduleNextAutoStep() {
    if (!autoPlaying || !isReplay() || !session) { stopAutoplay(); return; }
    if (session.reveal || session.as_of_time >= '15:00:00') {
      stopAutoplay(); notify('已到达 15:00 收盘，自动推进已暂停'); return;
    }
    const cfg = AUTOPLAY_CFG[autoSpeed] || AUTOPLAY_CFG[1];
    autoTimer = setTimeout(async () => {
      autoTimer = null;
      if (!autoPlaying || !isReplay()) return;
      const ok = await step({ minutes: cfg.minutes });
      if (ok && autoPlaying) scheduleNextAutoStep(); else stopAutoplay();
    }, cfg.delayMs);
  }

  function toggleAutoplay() {
    if (!isReplay()) return;
    if (autoPlaying) { stopAutoplay(); return; }
    if (session && (session.reveal || session.as_of_time >= '15:00:00')) {
      notify('当前已收盘，可直接破壁揭晓'); return;
    }
    autoPlaying = true; renderHud(); scheduleNextAutoStep();
  }

  function syncRailLocks() {
    const wrap = el && el.railTabs;
    if (!wrap || typeof wrap.querySelectorAll !== 'function') return;
    const lockedSet = new Set(isReplay() && session ? (session.locked_plugins || DEFAULT_LOCKED_PLUGINS) : []);
    for (const btn of wrap.querySelectorAll('.rail-btn')) {
      const pid = ((btn.dataset && btn.dataset.cardKey) || '').split('::')[0];
      if (isReplay() && !!pid && lockedSet.has(pid)) {
        if (!btn.dataset.simOrigTitle) btn.dataset.simOrigTitle = btn.title || '';
        if (!btn.dataset.simOrigLabel) btn.dataset.simOrigLabel = btn.getAttribute('aria-label') || btn.title || '';
        const hint = (btn.dataset.simOrigLabel || pid) + '（时光机防剧透已锁定）';
        btn.classList.add('is-sim-locked'); btn.dataset.simLocked = '1';
        btn.title = hint; btn.setAttribute('aria-label', hint);
      } else {
        btn.classList.remove('is-sim-locked');
        if (btn.dataset) {
          delete btn.dataset.simLocked;
          if (btn.dataset.simOrigTitle !== undefined) { btn.title = btn.dataset.simOrigTitle; delete btn.dataset.simOrigTitle; }
          if (btn.dataset.simOrigLabel !== undefined) { btn.setAttribute('aria-label', btn.dataset.simOrigLabel); delete btn.dataset.simOrigLabel; }
        }
      }
    }
  }

  function onRailClick(ev) {
    if (!isReplay()) return;
    const btn = ev && ev.target && typeof ev.target.closest === 'function' ? ev.target.closest('.rail-btn.is-sim-locked') : null;
    if (btn) notify('🔒 「' + ((btn.dataset && btn.dataset.simOrigLabel) || '该页面') + '」处于时光机防剧透锁定态');
  }

  function bindRailClick(on) {
    const wrap = el && el.railTabs;
    if (!wrap) return;
    if (on && !railClickBound && typeof wrap.addEventListener === 'function') { wrap.addEventListener('click', onRailClick); railClickBound = true; }
    else if (!on && railClickBound && typeof wrap.removeEventListener === 'function') { wrap.removeEventListener('click', onRailClick); railClickBound = false; }
  }

  function openSimCard() {
    if (typeof selectCard !== 'function') return;
    const pool = state && ((state.allCards && state.allCards.length) ? state.allCards : state.cards) || [];
    const target = pool.find((c) => c && (c.key === 'sim::sim.main' || c.pluginId === 'sim'));
    selectCard(target ? target.key : 'sim::sim.main');
  }

  function ensureHud() {
    if (hudEl || !doc || !el || !el.main) return hudEl;
    const bar = doc.createElement('div');
    if (!bar) return null;
    bar.id = HUD_ID; bar.className = 'sim-hud'; bar.hidden = true;
    bar.setAttribute('data-un', '1'); bar.setAttribute('role', 'region'); bar.setAttribute('aria-label', '时光机时空控制栏');
    bar.innerHTML = HUD_MARKUP;
    bar.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('button') : null;
      if (!btn || btn.disabled) return;
      if (btn.dataset.simStep) { stopAutoplay(); step({ minutes: Number(btn.dataset.simStep) }); return; }
      if (btn.dataset.simTarget) { stopAutoplay(); step({ target_time: btn.dataset.simTarget }); return; }
      const act = btn.dataset.simAct;
      if (act === 'autoplay') toggleAutoplay();
      else if (act === 'speed') { autoSpeed = autoSpeed === 1 ? 3 : 1; renderHud(); }
      else if (act === 'reveal') { stopAutoplay(); reveal(); }
      else if (act === 'next_day') { stopAutoplay(); nextDay(); }
      else if (act === 'open_sim') openSimCard();
      else if (act === 'exit') exitReplay({ hardReload: true });
    });
    el.main.insertBefore(bar, el.main.firstChild);
    hudEl = bar;
    return hudEl;
  }

  function renderHud() {
    const active = isReplay() && session;
    if (doc && doc.documentElement) {
      if (active) doc.documentElement.setAttribute('data-sim-mode', 'replay');
      else doc.documentElement.removeAttribute('data-sim-mode');
    }
    if (!active) { if (hudEl) hudEl.hidden = true; return; }
    const bar = ensureHud();
    if (!bar) return;
    bar.hidden = false;

    const q = (sel) => bar.querySelector(sel);
    const setTxt = (sel, txt) => { const n = q(sel); if (n) n.textContent = txt; return n; };
    setTxt('[data-sim-field="clock"]', formatSimDate(session.as_of_date) + ' ' + session.as_of_time.slice(0, 5));
    const phaseEl = setTxt('[data-sim-field="phase"]', session.phase_label);
    if (phaseEl) phaseEl.className = 'sim-hud-phase ' + (session.phase_cls || '');
    setTxt('[data-sim-field="tier"]', session.tier_label || '时光回放');
    setTxt('[data-sim-field="equity"]', fmtEquity(session.ledger_equity));
    const pnlEl = setTxt('[data-sim-field="pnl"]', fmtPct(session.ledger_day_pnl_pct));
    if (pnlEl) {
      const pv = session.ledger_day_pnl_pct;
      pnlEl.className = 'sim-hud-kv' + (pv > 0 ? ' is-up' : (pv < 0 ? ' is-down' : ''));
    }
    setTxt('[data-sim-field="pos"]', String(session.ledger_positions || 0));

    const closed = session.as_of_time >= '15:00:00';
    for (const b of bar.querySelectorAll('[data-sim-step],[data-sim-target]')) b.disabled = busy || session.reveal || closed;
    const autoBtn = q('[data-sim-act="autoplay"]');
    if (autoBtn) {
      autoBtn.disabled = busy || session.reveal || closed;
      autoBtn.classList.toggle('is-playing', autoPlaying);
      autoBtn.setAttribute('aria-pressed', autoPlaying ? 'true' : 'false');
      autoBtn.textContent = autoPlaying ? '⏸ 暂停' : '▶ 自动';
    }
    const spdBtn = q('[data-sim-act="speed"]');
    if (spdBtn) { spdBtn.disabled = busy; spdBtn.textContent = autoSpeed + 'x'; }
    const revBtn = q('[data-sim-act="reveal"]');
    if (revBtn) {
      revBtn.disabled = busy || session.reveal;
      revBtn.classList.toggle('is-ready', closed && !session.reveal);
      revBtn.classList.toggle('is-done', session.reveal);
      revBtn.textContent = session.reveal ? '🔓 已揭晓' : '🔓 破壁揭晓';
    }
    const nextBtn = q('[data-sim-act="next_day"]');
    if (nextBtn) {
      nextBtn.disabled = busy || !session.can_next_day;
      nextBtn.title = session.can_next_day ? '推进至下一交易日 09:25' : '请先在 15:00 后破壁揭晓当日';
    }
  }

  async function postSimReplay(endpoint, body) {
    if (!isReplay() || !session || busy) return null;
    busy = true; renderHud();
    try {
      const res = await rawFetchCall('/api/p/sim/replay/' + endpoint, {
        method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        cache: 'no-store', body: JSON.stringify(Object.assign({ session_id: session.session_id }, body || {})),
      });
      const text = await res.text();
      let data = null;
      try { data = text ? JSON.parse(text) : null; } catch (err) { data = null; }
      if (!res.ok) { notify('时光机请求失败：' + ((data && (data.detail || data.error)) || text || ('HTTP ' + res.status))); return null; }
      const next = normalizeSimSession((data && data.session) || data);
      if (next) updateSession(next);
      if (data && (data.notice || data.breakpoint_msg || data.message)) notify(String(data.notice || data.breakpoint_msg || data.message));
      return data;
    } catch (err) {
      notify('时光机通信异常：' + (err && err.message ? err.message : String(err)));
      return null;
    } finally { busy = false; renderHud(); }
  }

  const step = (params) => postSimReplay('step', params);
  const reveal = (params) => postSimReplay('reveal', params).then((data) => {
    if (data && !data.notice && !data.message) notify('🔓 已破壁揭晓当日复盘与后市视角');
    return data;
  });
  const nextDay = (params) => postSimReplay('next_day', params).then((data) => {
    if (data && !data.notice && !data.message && session) notify('⏭ 已推进至下一交易日 ' + formatSimDate(session.as_of_date));
    return data;
  });

  function applySession(norm, opts) {
    session = norm; persistSession(session); bindRailClick(true); renderHud(); syncRailLocks();
    if (!opts || !opts.silent) emitClockChange(getSession());
    return getSession();
  }

  const enterReplay = (raw, opts) => {
    if (!simEnabled) return null;
    const norm = normalizeSimSession(raw);
    return norm ? applySession(norm, opts) : null;
  };

  const updateSession = (patch, opts) => {
    if (!simEnabled) return null;
    if (!session) return enterReplay(patch, opts);
    const merged = (patch && typeof patch === 'object') ? Object.assign({}, session, patch.session || patch) : session;
    const norm = normalizeSimSession(merged);
    return norm ? applySession(norm, opts) : null;
  };

  async function exitReplay(opts) {
    if (exiting) return;
    const prev = session;
    const wasReplay = !!prev;
    const notifyBackend = !opts || opts.notifyBackend !== false;
    stopAutoplay();
    if (simEnabled && notifyBackend && wasReplay) {
      exiting = true;
      try {
        const body = prev.session_id ? JSON.stringify({ session_id: prev.session_id }) : '{}';
        await rawFetchCall('/api/p/sim/replay/stop', {
          method: 'POST',
          headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
          cache: 'no-store',
          body,
        });
      } catch (err) { /* 后端通知失败不阻断退出回放 */ }
      finally { exiting = false; }
    }
    session = null; persistSession(null); renderHud(); syncRailLocks();
    if (opts && opts.hardReload && loc && typeof loc.reload === 'function') { clearFrontendCaches(); loc.reload(); return; }
    if (wasReplay) { if (!opts || opts.silent !== true) notify('✓ 已退出时光机，恢复实盘模式'); emitClockChange(null); }
  }

  const publicApi = {
    enterReplay, updateSession, exitReplay, isReplay, getSession, step, reveal, nextDay,
    registerCacheClearer: (fn) => { if (typeof fn === 'function') cacheClearers.add(fn); },
  };

  async function syncPluginEnabled(plugins) {
    if (!isSimPluginEnabled(plugins)) {
      simEnabled = false; stopAutoplay(); session = null; persistSession(null);
      uninstallFetchInterceptor(); bindRailClick(false); syncRailLocks();
      if (doc && doc.documentElement) doc.documentElement.removeAttribute('data-sim-mode');
      if (hudEl && hudEl.parentNode) hudEl.remove();
      hudEl = null;
      if (win && win.__v2SimShell === publicApi) delete win.__v2SimShell;
      return false;
    }
    simEnabled = true; installFetchInterceptor(); bindRailClick(true);
    if (win) win.__v2SimShell = publicApi;
    if (session) { renderHud(); syncRailLocks(); return true; }
    const cached = readStoredSession();
    if (!cached) return true;
    try {
      const qs = cached.session_id ? ('?session_id=' + encodeURIComponent(cached.session_id)) : '';
      const res = await rawFetchCall('/api/p/sim/replay/active' + qs, { headers: { Accept: 'application/json' }, cache: 'no-store' });
      if (!res.ok) { await exitReplay({ notifyBackend: false, silent: true }); return true; }
      const data = await res.json();
      const liveSess = (data && data.active !== false && data.ok !== false) ? normalizeSimSession(data.session || data) : null;
      if (liveSess) enterReplay(liveSess, { silent: true }); else await exitReplay({ notifyBackend: false, silent: true });
    } catch (err) { await exitReplay({ notifyBackend: false, silent: true }); }
    return true;
  }

  function destroy() {
    stopAutoplay(); uninstallFetchInterceptor(); bindRailClick(false);
    if (win && win.__v2SimShell === publicApi) delete win.__v2SimShell;
  }

  return Object.assign({}, publicApi, { syncPluginEnabled, syncRailLocks, destroy });
}
