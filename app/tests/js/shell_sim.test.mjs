import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  SIM_SS_KEY,
  SIM_UNIVERSE_LS_KEY,
  DEFAULT_LOCKED_PLUGINS,
  AUTOPLAY_SPEEDS,
  AUTOPLAY_CFG,
  isSimPluginEnabled,
  shouldInterceptSimUrl,
  shouldAttachUniverseHeader,
  isReplayOrderMutationPath,
  normalizeSimSession,
  buildClockChangeDetail,
  createSimFetchWrapper,
  createSimShellBridge,
} from '../../web/shell_sim.js';
import {
  SPACE_LONG_PRESS_MS,
  shouldBailOutHotkey,
  createSimHotkeyController,
} from '../../web/shell_sim_hotkeys.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const APP_DIR = dirname(dirname(HERE));

function makeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    _map: map,
  };
}

function makeMockClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (c) => set.add(c),
    remove: (c) => set.delete(c),
    contains: (c) => set.has(c),
    toggle: (c, force) => {
      if (force === undefined) {
        if (set.has(c)) { set.delete(c); return false; }
        set.add(c); return true;
      }
      if (force) set.add(c); else set.delete(c);
      return !!force;
    },
  };
}

function makeMockNode(tag = 'div', { id = '', className = '', dataset = {}, title = '', attrs = {} } = {}) {
  const attrMap = new Map(Object.entries(attrs));
  const listeners = new Map();
  const children = [];
  const styleMap = new Map();
  const cl = makeMockClassList(className ? className.split(/\s+/).filter(Boolean) : []);
  const node = {
    tagName: tag.toUpperCase(),
    id,
    get className() { return Array.from(cl_items()).join(' '); },
    set className(v) {
      for (const x of Array.from(cl_items())) cl.remove(x);
      String(v || '').split(/\s+/).filter(Boolean).forEach((c) => cl.add(c));
    },
    classList: cl,
    dataset: Object.assign({}, dataset),
    title,
    hidden: false,
    textContent: '',
    innerHTML: '',
    offsetHeight: 44,
    parentNode: null,
    children,
    style: {
      setProperty: (k, v) => styleMap.set(k, String(v)),
      getPropertyValue: (k) => styleMap.get(k) || '',
      removeProperty: (k) => styleMap.delete(k),
      _map: styleMap,
    },
    getBoundingClientRect: () => ({ height: node.offsetHeight, width: 1200, top: 0, left: 0 }),
    getAttribute: (k) => (attrMap.has(k) ? attrMap.get(k) : null),
    setAttribute: (k, v) => attrMap.set(k, String(v)),
    removeAttribute: (k) => attrMap.delete(k),
    appendChild(child) {
      if (child.parentNode && child.parentNode.children) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
      }
      child.parentNode = node;
      children.push(child);
      return child;
    },
    remove() {
      if (node.parentNode && node.parentNode.children) {
        const idx = node.parentNode.children.indexOf(node);
        if (idx >= 0) node.parentNode.children.splice(idx, 1);
      }
      node.parentNode = null;
    },
    querySelector(sel) { return node.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const match = (n) => {
        if (sel.startsWith('.')) {
          const parts = sel.slice(1).split('.');
          return parts.every((c) => n.classList.contains(c));
        }
        if (sel.startsWith('#')) return n.id === sel.slice(1);
        return false;
      };
      const walk = (cur) => {
        for (const ch of cur.children) {
          if (match(ch)) out.push(ch);
          walk(ch);
        }
      };
      walk(node);
      return out;
    },
    closest(sel) {
      let cur = node;
      while (cur) {
        if (sel.split(',').some((s) => {
          const t = s.trim();
          if (t === '[hidden]') return cur.hidden === true;
          if (t.startsWith('.')) return t.slice(1).split('.').every((c) => cur.classList && cur.classList.contains(c));
          if (t.startsWith('#')) return cur.id === t.slice(1);
          return cur.tagName && cur.tagName.toLowerCase() === t.toLowerCase();
        })) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    addEventListener(type, fn, capture = false) {
      const key = type + ':' + (capture ? '1' : '0');
      if (!listeners.has(key)) listeners.set(key, []);
      listeners.get(key).push(fn);
    },
    removeEventListener(type, fn, capture = false) {
      const key = type + ':' + (capture ? '1' : '0');
      const arr = listeners.get(key);
      if (!arr) return;
      const i = arr.indexOf(fn);
      if (i >= 0) arr.splice(i, 1);
    },
    _listeners: listeners,
    _emit(type, ev, capture = false) {
      const arr = listeners.get(type + ':' + (capture ? '1' : '0')) || [];
      for (const fn of arr.slice()) fn(ev);
    },
  };
  function cl_items() {
    // helper to read current classList tokens cleanly
    return ['rail-btn', 'is-sim-locked', 'rail-sim-sep', 'rail-lock-ico', 'sim-hud', 'is-turbo', 'sim-alert-pop'].filter((c) => cl.contains(c));
  }
  return node;
}

function makeMockRailBtn(cardKey, label, origIdx, extraDs = {}) {
  const ds = Object.assign({ cardKey }, extraDs);
  if (origIdx !== undefined) ds.navOrigIdx = String(origIdx);
  return makeMockNode('button', { className: 'rail-btn', dataset: ds, title: label, attrs: { 'aria-label': label } });
}

function makeMockEnv({ fetchImpl, storageInit = {}, origin = 'http://localhost:8810', withDom = false } = {}) {
  const dispatched = [];
  const docDispatched = [];
  const docAttrs = new Map();
  const rootStyles = new Map();
  const winListeners = new Map();
  const docListeners = new Map();
  const storage = makeStorage(storageInit);
  const body = withDom ? makeMockNode('body') : null;
  const roInstances = [];
  class MockRO {
    constructor(cb) { this.cb = cb; this.observed = []; this.disconnected = false; roInstances.push(this); }
    observe(target) { this.observed.push(target); }
    disconnect() { this.disconnected = true; }
    trigger() { this.cb(); }
  }
  const win = {
    fetch: fetchImpl,
    ResizeObserver: withDom ? MockRO : undefined,
    dispatchEvent: (ev) => { dispatched.push(ev); return true; },
    addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener: (t, fn) => {
      const arr = winListeners.get(t);
      if (arr) { const i = arr.indexOf(fn); if (i >= 0) arr.splice(i, 1); }
    },
    _emit: (t, ev) => { for (const fn of (winListeners.get(t) || []).slice()) fn(ev); },
    _listeners: winListeners,
  };
  const doc = {
    body,
    hidden: false,
    visibilityState: 'visible',
    activeElement: null,
    documentElement: {
      setAttribute: (k, v) => docAttrs.set(k, String(v)),
      getAttribute: (k) => (docAttrs.has(k) ? docAttrs.get(k) : null),
      removeAttribute: (k) => docAttrs.delete(k),
      style: {
        setProperty: (k, v) => rootStyles.set(k, String(v)),
        getPropertyValue: (k) => rootStyles.get(k) || '',
        removeProperty: (k) => rootStyles.delete(k),
      },
    },
    createElement: withDom ? ((tag) => makeMockNode(tag)) : (() => null),
    querySelectorAll: (sel) => (body ? body.querySelectorAll(sel) : []),
    dispatchEvent: (ev) => { docDispatched.push(ev); return true; },
    addEventListener: (t, fn) => { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
    removeEventListener: (t, fn) => {
      const arr = docListeners.get(t);
      if (arr) { const i = arr.indexOf(fn); if (i >= 0) arr.splice(i, 1); }
    },
    _emit: (t, ev) => { for (const fn of (docListeners.get(t) || []).slice()) fn(ev); },
    _listeners: docListeners,
  };
  const loc = { origin, reloadCalled: 0, reload() { this.reloadCalled += 1; } };
  return { win, doc, storage, loc, dispatched, docDispatched, docAttrs, rootStyles, roInstances };
}

test('shouldInterceptSimUrl filters same-origin /api/* and exempts /api/p/sim/', () => {
  const origin = 'http://localhost:8810';
  assert.equal(shouldInterceptSimUrl('/api/p/sector/board', origin), true);
  assert.equal(shouldInterceptSimUrl('/api/health', origin), true);
  assert.equal(shouldInterceptSimUrl('http://localhost:8810/api/p/kline/bars?code=600519.SH', origin), true);
  assert.equal(shouldInterceptSimUrl(new URL('http://localhost:8810/api/panic'), origin), true);
  assert.equal(shouldInterceptSimUrl(new Request('http://localhost:8810/api/p/review/latest'), origin), true);
  assert.equal(shouldInterceptSimUrl('/api/p/sim/replay/step', origin), false);
  assert.equal(shouldInterceptSimUrl('/api/p/sim/replay/active?session_id=s1', origin), false);
  assert.equal(shouldInterceptSimUrl('/api/p/sim', origin), false);
  assert.equal(shouldInterceptSimUrl('/_plugins', origin), false);
  assert.equal(shouldInterceptSimUrl('https://example.com/api/p/sector/board', origin), false);
});

test('shouldAttachUniverseHeader matches ledger/order/condition/trades and skips other APIs', () => {
  const origin = 'http://localhost:8810';
  assert.equal(shouldAttachUniverseHeader('/api/ledger?mode=paper', origin), true);
  assert.equal(shouldAttachUniverseHeader('/api/order/submit', origin), true);
  assert.equal(shouldAttachUniverseHeader('/api/condition/add', origin), true);
  assert.equal(shouldAttachUniverseHeader('/api/trades/recent', origin), true);
  assert.equal(shouldAttachUniverseHeader('/api/paper_account', origin), true);
  assert.equal(shouldAttachUniverseHeader('/api/p/sector/board', origin), false);
  assert.equal(shouldAttachUniverseHeader('/api/p/sim/universes', origin), false);
  assert.equal(shouldAttachUniverseHeader('https://evil.test/api/ledger', origin), false);
});

test('fetch interceptor injects X-Sim-* in replay, X-Sim-Universe in live non-default universe, and zero headers when default', async () => {
  const calls = [];
  const origFetch = async (input, init) => {
    calls.push({ input, init, argLen: init === undefined ? 1 : 2 });
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  };
  const env = makeMockEnv({ fetchImpl: origFetch });
  const bridge = createSimShellBridge({ el: {}, state: {}, env });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);

  // Live default universe ('') -> untouched passthrough
  await env.win.fetch('/api/ledger?mode=paper');
  assert.equal(calls[0].init, undefined);

  // Live non-default experiment universe -> X-Sim-Universe attached to ledger/order/condition/trades only
  bridge.setActiveUniverse('exp_alpha');
  assert.equal(bridge.getActiveUniverse(), 'exp_alpha');
  await env.win.fetch('/api/ledger?mode=paper', { headers: { Accept: 'application/json' } });
  assert.equal(calls[1].init.headers.get('X-Sim-Universe'), 'exp_alpha');
  assert.equal(calls[1].init.headers.get('Accept'), 'application/json');
  await env.win.fetch('/api/order/buy', { method: 'POST' });
  assert.equal(calls[2].init.headers.get('X-Sim-Universe'), 'exp_alpha');
  await env.win.fetch('/api/condition/list');
  assert.equal(calls[3].init.headers.get('X-Sim-Universe'), 'exp_alpha');
  await env.win.fetch('/api/trades/history');
  assert.equal(calls[4].init.headers.get('X-Sim-Universe'), 'exp_alpha');
  await env.win.fetch('/api/paper_account');
  assert.equal(calls[5].init.headers.get('X-Sim-Universe'), 'exp_alpha');
  // Explicit per-request X-Sim-Universe (e.g. K-line temporary ledger override or 'paper' default) must be preserved
  await env.win.fetch('/api/ledger?mode=paper', { headers: { 'X-Sim-Universe': 'exp_beta' } });
  assert.equal(calls[6].init.headers.get('X-Sim-Universe'), 'exp_beta', '显式请求头 X-Sim-Universe 不应被全局账本覆盖');
  await env.win.fetch('/api/order/place', { method: 'POST', headers: { 'X-Sim-Universe': 'paper' } });
  assert.equal(calls[7].init.headers.get('X-Sim-Universe'), 'paper', '显式切回主模拟盘 paper 不应被全局账本覆盖');
  await env.win.fetch('/api/p/sector/board');
  assert.equal(calls[8].init, undefined, '非账本路由不附带 X-Sim-Universe');

  // Reset universe to empty -> zero header attachment
  bridge.setActiveUniverse('');
  await env.win.fetch('/api/ledger?mode=paper');
  assert.equal(calls[9].init, undefined);

  // Pluggable listUniverses / createUniverse helpers on bridge
  const listed = await bridge.listUniverses('live_paper');
  assert.equal(Array.isArray(listed), true);
  assert.equal(calls[10].input, '/api/p/sim/universes?mode=live_paper');
  await bridge.createUniverse({ name: '测试', initial_cash: 500000 });
  assert.equal(calls[11].input, '/api/p/sim/universes');
  assert.deepEqual(JSON.parse(calls[11].init.body), { mode: 'live_paper', set_active: false, name: '测试', initial_cash: 500000 });

  // Replay mode attaches X-Sim-* headers and exempts /api/p/sim/*
  bridge.enterReplay({ session_id: 'tm_20261203', as_of_date: '20261203', as_of_time: '10:30:00', reveal: false, window_tier: 'full_fidelity' });
  await env.win.fetch('/api/p/sector/board?date=latest', { headers: { Accept: 'application/json', 'X-Test': '1' } });
  const c1 = calls[calls.length - 1];
  assert.equal(c1.init.cache, 'no-store');
  assert.equal(c1.init.headers.get('X-Sim-Session'), 'tm_20261203');
  assert.equal(c1.init.headers.get('X-Sim-Date'), '20261203');
  assert.equal(c1.init.headers.get('X-Sim-Time'), '10:30:00');
  assert.equal(c1.init.headers.get('X-Sim-Reveal'), '0');
  assert.equal(c1.init.headers.get('X-Test'), '1');

  await env.win.fetch('/api/p/sim/replay/step', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
  assert.equal(calls[calls.length - 1].init.cache, undefined);

  await bridge.exitReplay();
  await env.win.fetch('/api/p/sector/board');
  assert.equal(calls[calls.length - 1].init, undefined);
});

test('disabled or absent sim plugin has 0 requests, 0 fetch wrapping, 0 hotkey listeners, and 0 rail mutations', async () => {
  const calls = [];
  const origFetch = async (input, init) => { calls.push({ input, init }); return new Response('{}', { status: 200 }); };
  const stale = JSON.stringify({ session_id: 'old_1', as_of_date: '20261201', as_of_time: '10:00:00' });
  const env = makeMockEnv({ fetchImpl: origFetch, storageInit: { [SIM_SS_KEY]: stale }, withDom: true });
  const railTabs = makeMockNode('div', { id: 'rail-tabs' });
  const b0 = makeMockRailBtn('dashboard::dashboard.main', '仪表盘', 0);
  const b1 = makeMockRailBtn('concept::concept.main', '概念', 1);
  railTabs.appendChild(b0); railTabs.appendChild(b1);
  let appendCalls = 0;
  const origAppend = railTabs.appendChild;
  railTabs.appendChild = (ch) => { appendCalls += 1; return origAppend.call(railTabs, ch); };

  const bridge = createSimShellBridge({ el: { railTabs }, state: {}, env });
  assert.equal(isSimPluginEnabled([{ id: 'dashboard', enabled: true }]), false);
  assert.equal(isSimPluginEnabled([{ id: 'sim', enabled: false }]), false);

  const enabled = await bridge.syncPluginEnabled([{ id: 'dashboard', enabled: true }, { id: 'sim', enabled: false }]);
  assert.equal(enabled, false);
  assert.equal(calls.length, 0);
  assert.equal(env.win.fetch, origFetch);
  assert.equal(env.win.__v2SimShell, undefined);
  assert.equal(env.storage.getItem(SIM_SS_KEY), null);
  assert.equal(env.doc._listeners.get('keydown')?.length || 0, 0, '禁用 sim 时不挂热键监听');
  assert.equal(env.win._listeners.get('blur')?.length || 0, 0);
  assert.equal(appendCalls, 0, '禁用 sim 时不动侧栏 DOM');
  assert.equal(env.doc.body.children.length, 0, '禁用 sim 时不创建 HUD');
  assert.equal(env.rootStyles.has('--sim-hud-h'), false);
  assert.equal(bridge.enterReplay({ session_id: 'x', as_of_date: '20261201' }), null);
  assert.deepEqual(await bridge.listUniverses(), [], '禁用 sim 时 listUniverses 零请求返回空数组');
  assert.equal(calls.length, 0);
});

test('rail locks sink 5 locked tabs to bottom with separator + 🔒, block clicks in capture, auto-switch locked active tab, and restore exact order', async () => {
  const env = makeMockEnv({ fetchImpl: async () => new Response('{"ok":true}', { status: 200 }), withDom: true });
  const railTabs = makeMockNode('div', { id: 'rail-tabs' });
  const specs = [
    ['dashboard::dashboard.main', '仪表盘'],
    ['alert::alert.main', '预警'],
    ['concept::concept.main', '概念'],
    ['intraday::intraday.main', '盘中'],
    ['selection::selection.main', '选股'],
    ['ops::ops.main', '后台'],
    ['sim::sim.main', '模拟道场'],
  ];
  const btns = specs.map(([k, l], i) => {
    const b = makeMockRailBtn(k, l, i);
    railTabs.appendChild(b);
    return b;
  });
  const selected = [];
  const navSyncCalls = [];
  const toasts = [];
  const state = { active: { key: 'concept::concept.main', card: null } };
  const bridge = createSimShellBridge({
    el: { railTabs },
    state,
    selectCard: (k) => { selected.push(k); state.active = { key: k, card: null }; },
    syncNavActive: (k, opts) => navSyncCalls.push({ k, opts }),
    toast: (m) => toasts.push(m),
    env,
  });

  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's_rail', as_of_date: '20261203', as_of_time: '10:00:00' });

  // alert & selection unlocked; concept & ops locked and sunk after .rail-sim-sep
  const orderInReplay = railTabs.children.map((ch) => (ch.classList.contains('rail-sim-sep') ? 'SEP' : ch.dataset.cardKey));
  assert.deepEqual(orderInReplay, [
    'dashboard::dashboard.main',
    'alert::alert.main',
    'intraday::intraday.main',
    'selection::selection.main',
    'sim::sim.main',
    'SEP',
    'concept::concept.main',
    'ops::ops.main',
  ]);
  assert.equal(btns[1].classList.contains('is-sim-locked'), false, 'alert 应已解封');
  assert.equal(btns[4].classList.contains('is-sim-locked'), false, 'selection 应已解封');
  assert.equal(btns[2].classList.contains('is-sim-locked'), true);
  assert.equal(btns[2].querySelector('.rail-lock-ico')?.textContent, '🔒');
  assert.equal(btns[5].querySelector('.rail-lock-ico')?.textContent, '🔒');
  assert.deepEqual(selected, ['dashboard::dashboard.main'], '当前处于锁定页时自动切回仪表盘');
  assert.ok(navSyncCalls.some((c) => c.opts && c.opts.immediate === true), '应 immediate 同步 rail-ink');

  // Capture-phase click interception blocks locked button
  let prevented = false, stopped = false, immStopped = false;
  railTabs._emit('click', {
    target: btns[2],
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
    stopImmediatePropagation: () => { immStopped = true; },
  }, true);
  assert.equal(prevented, true);
  assert.equal(stopped, true);
  assert.equal(immStopped, true);
  assert.ok(toasts.some((t) => t.includes('时光机防剧透已锁定')));

  // Exit replay -> removes sep & lock icon, restores exact original order, immediate syncNavActive
  navSyncCalls.length = 0;
  await bridge.exitReplay({ notifyBackend: false });
  const orderAfterExit = railTabs.children.map((ch) => ch.dataset.cardKey);
  assert.deepEqual(orderAfterExit, specs.map(([k]) => k));
  assert.equal(railTabs.querySelector('.rail-sim-sep'), null);
  assert.equal(btns[2].classList.contains('is-sim-locked'), false);
  assert.equal(btns[2].querySelector('.rail-lock-ico'), null);
  assert.equal(btns[2].title, '概念');
  assert.ok(navSyncCalls.some((c) => c.opts && c.opts.immediate === true));
});

test('hotkeys state machine: Space short press play/pause, Space >=280ms Turbo & exact restore on release/blur/visibility, ArrowRight & Shift+ArrowRight, priority & bail-out', () => {
  const timers = new Map();
  let tid = 0;
  const setTimer = (fn, ms) => { const id = ++tid; timers.set(id, { fn, ms }); return id; };
  const clearTimer = (id) => { timers.delete(id); };
  const fireAllTimers = () => {
    for (const [id, rec] of Array.from(timers.entries())) { timers.delete(id); rec.fn(); }
  };

  const env = makeMockEnv({ withDom: true });
  const ctl = createSimHotkeyController({ win: env.win, doc: env.doc, setTimer, clearTimer });
  const log = [];
  let hudState = { playing: false, speed: 1 };
  const hudHandler = {
    isActive: () => true,
    togglePlay: () => { hudState.playing = !hudState.playing; log.push(['hud:toggle', hudState.playing]); },
    getState: () => Object.assign({}, hudState),
    enterTurbo: (prev) => log.push(['hud:enterTurbo', prev]),
    exitTurbo: (prev) => { hudState = Object.assign({}, prev); log.push(['hud:exitTurbo', prev]); },
    step: (opts) => log.push(['hud:step', opts]),
  };
  ctl.registerHandler(10, hudHandler);

  const mkKey = (key, extra = {}) => {
    const ev = Object.assign({ key, code: key === ' ' ? 'Space' : key, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } }, extra);
    return ev;
  };

  // 1) Short Space (<280ms) -> togglePlay, no Turbo
  const evDown1 = mkKey(' ');
  env.doc._emit('keydown', evDown1);
  assert.equal(evDown1.defaultPrevented, true);
  assert.equal(ctl.getPhase(), 'SPACE_ARMED');
  assert.equal(timers.get(1).ms, SPACE_LONG_PRESS_MS);
  env.doc._emit('keyup', mkKey(' '));
  assert.equal(ctl.getPhase(), 'IDLE');
  assert.equal(timers.size, 0);
  assert.deepEqual(log.pop(), ['hud:toggle', true]);

  // 2) Long Space (>=280ms) while playing at 2x -> enters Turbo, keyup restores { playing: true, speed: 2 }
  hudState = { playing: true, speed: 2 };
  env.doc._emit('keydown', mkKey(' '));
  fireAllTimers();
  assert.equal(ctl.getPhase(), 'TURBO');
  assert.deepEqual(log.pop(), ['hud:enterTurbo', { playing: true, speed: 2 }]);
  env.doc._emit('keyup', mkKey(' '));
  assert.equal(ctl.getPhase(), 'IDLE');
  assert.deepEqual(log.pop(), ['hud:exitTurbo', { playing: true, speed: 2 }]);
  assert.deepEqual(hudState, { playing: true, speed: 2 });

  // 3) Long Space while paused -> blur restores { playing: false, speed: 0.5 }
  hudState = { playing: false, speed: 0.5 };
  env.doc._emit('keydown', mkKey(' '));
  fireAllTimers();
  assert.equal(ctl.getPhase(), 'TURBO');
  env.win._emit('blur', {});
  assert.equal(ctl.getPhase(), 'IDLE');
  assert.deepEqual(log.pop(), ['hud:exitTurbo', { playing: false, speed: 0.5 }]);

  // 4) Long Space -> visibilitychange(hidden) restores state
  env.doc._emit('keydown', mkKey(' '));
  fireAllTimers();
  assert.equal(ctl.getPhase(), 'TURBO');
  env.doc.hidden = true; env.doc.visibilityState = 'hidden';
  env.doc._emit('visibilitychange', {});
  assert.equal(ctl.getPhase(), 'IDLE');
  assert.equal(log.pop()[0], 'hud:exitTurbo');
  env.doc.hidden = false; env.doc.visibilityState = 'visible';

  // 5) ArrowRight & Shift+ArrowRight
  env.doc._emit('keydown', mkKey('ArrowRight'));
  assert.deepEqual(log.pop(), ['hud:step', { fast: false, multiplier: 1 }]);
  env.doc._emit('keydown', mkKey('ArrowRight', { shiftKey: true }));
  assert.deepEqual(log.pop(), ['hud:step', { fast: true, multiplier: 10 }]);

  // 6) Priority preemption (Dojo prio=20 > HUD prio=10)
  let dojoActive = true;
  const dojoHandler = { isActive: () => dojoActive, step: (o) => log.push(['dojo:step', o]) };
  const unregDojo = ctl.registerHandler(20, dojoHandler);
  env.doc._emit('keydown', mkKey('ArrowRight'));
  assert.deepEqual(log.pop(), ['dojo:step', { fast: false, multiplier: 1 }]);
  dojoActive = false;
  env.doc._emit('keydown', mkKey('ArrowRight'));
  assert.deepEqual(log.pop(), ['hud:step', { fast: false, multiplier: 1 }]);
  unregDojo();

  // 7) Bail-out guards: input, modal, v2_note, modifiers, Shift+Space
  const inputNode = makeMockNode('input');
  assert.equal(shouldBailOutHotkey(mkKey(' ', { target: inputNode }), { doc: env.doc, win: env.win }), true);
  assert.equal(shouldBailOutHotkey(mkKey(' ', { ctrlKey: true }), { doc: env.doc, win: env.win }), true);
  const evShiftSpace = mkKey(' ', { shiftKey: true });
  env.doc._emit('keydown', evShiftSpace);
  assert.equal(evShiftSpace.defaultPrevented, false, 'Shift+Space 放行给 K 线');

  const modal = makeMockNode('div', { id: 'klv2-search' });
  env.doc.body.appendChild(modal);
  assert.equal(shouldBailOutHotkey(mkKey(' '), { doc: env.doc, win: env.win }), true);
  modal.hidden = true;
  assert.equal(shouldBailOutHotkey(mkKey(' '), { doc: env.doc, win: env.win }), false);

  env.win.__v2Note = { isOn: () => true };
  assert.equal(shouldBailOutHotkey(mkKey(' '), { doc: env.doc, win: env.win }), true);
  env.win.__v2Note = { isOn: () => false };

  ctl.destroy();
  assert.equal(ctl.isAttached(), false);
});

test('Chrono HUD mounts on document.body with --sim-hud-h, handles triggered_alerts auto_pause + K-line jump, jump_anomaly, and upgraded clock detail', async () => {
  const posted = [];
  const env = makeMockEnv({
    withDom: true,
    fetchImpl: async (url, init) => {
      const body = init && init.body ? JSON.parse(init.body) : null;
      posted.push({ url, body });
      if (url.endsWith('/step')) {
        return new Response(JSON.stringify({
          ok: true,
          auto_pause: true,
          triggered_alerts: [{ ts_code: '600519.SH', name: '贵州茅台', message: '突破1500', trigger_price: 1502.5, hit_time: '10:31' }],
          session: { session_id: 's9', as_of_date: '20261203', as_of_time: '10:31:00', reveal: false },
        }), { status: 200 });
      }
      if (url.endsWith('/jump_anomaly')) {
        return new Response(JSON.stringify({
          ok: true,
          session: { session_id: 's9', as_of_date: '20261203', as_of_time: '10:42:00', reveal: false },
        }), { status: 200 });
      }
      if (url.endsWith('/reveal')) {
        return new Response(JSON.stringify({
          ok: true,
          session: { session_id: 's9', as_of_date: '20261203', as_of_time: '15:00:00', reveal: true },
        }), { status: 200 });
      }
      if (url.endsWith('/next_day')) {
        return new Response(JSON.stringify({
          ok: true,
          session: { session_id: 's9', as_of_date: '20261204', as_of_time: '09:25:00', reveal: false },
        }), { status: 200 });
      }
      return new Response('{"ok":true}', { status: 200 });
    },
  });
  const bridge = createSimShellBridge({ el: { main: makeMockNode('main') }, state: {}, env });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's9', as_of_date: '20261203', as_of_time: '10:30:00' });

  // HUD mounted on document.body + --sim-hud-h set
  const hud = env.doc.body.querySelector('#sim-chrono-hud');
  assert.ok(hud, 'HUD 应挂载在 document.body');
  assert.equal(env.rootStyles.get('--sim-hud-h'), '44px');
  hud.offsetHeight = 52;
  env.roInstances[0].trigger();
  assert.equal(env.rootStyles.get('--sim-hud-h'), '52px');

  // Upgraded clock detail on enter
  const d0 = env.dispatched[0].detail;
  assert.equal(d0.session.as_of_time, '10:30:00');
  assert.equal(d0.prev, null);
  assert.equal(d0.dateChanged, true);
  assert.equal(d0.timeChanged, true);
  assert.equal(d0.silent, true);

  // Start autoplay, then trigger step returning triggered_alerts + auto_pause
  bridge.toggleAutoplay();
  await bridge.step({ minutes: 1 });
  const d1 = env.dispatched[1].detail;
  assert.equal(d1.dateChanged, false, '同日 1m 步进 dateChanged 应为 false');
  assert.equal(d1.timeChanged, true);
  assert.equal(d1.revealChanged, false);
  assert.equal(d1.silent, true);

  // Alert popup created on document.body and clicking code dispatches panel:open-kline
  const alertPop = env.doc.body.querySelector('#sim-alert-toast');
  assert.ok(alertPop && alertPop.hidden === false);
  assert.match(alertPop.innerHTML, /贵州茅台/);
  const fakeCodeBtn = makeMockNode('button', { dataset: { simAlertCode: '600519.SH', simAlertName: '贵州茅台' } });
  fakeCodeBtn.closest = (s) => (s === '[data-sim-alert-code]' ? fakeCodeBtn : null);
  alertPop._emit('click', { target: fakeCodeBtn });
  assert.equal(env.docDispatched.length, 1);
  assert.equal(env.docDispatched[0].type, 'panel:open-kline');
  assert.deepEqual(env.docDispatched[0].detail, { code: '600519.SH', name: '贵州茅台' });

  // jumpAnomaly posts to /api/p/sim/replay/jump_anomaly
  await bridge.jumpAnomaly();
  assert.equal(posted[1].url, '/api/p/sim/replay/jump_anomaly');
  assert.equal(bridge.getSession().as_of_time, '10:42:00');

  // reveal & nextDay update detail flags accurately
  await bridge.reveal();
  assert.equal(env.dispatched[3].detail.revealChanged, true);
  await bridge.nextDay();
  assert.equal(env.dispatched[4].detail.dateChanged, true);
  assert.equal(bridge.getSession().as_of_date, '20261204');

  // Exit replay cleans --sim-hud-h
  await bridge.exitReplay({ notifyBackend: false });
  assert.equal(env.rootStyles.has('--sim-hud-h'), false);
  assert.equal(env.dispatched[5].detail.session, null);
  assert.equal(env.dispatched[5].detail.dateChanged, true);
});

test('bridge Space hold triggers Turbo fast:true step and release calls /replay/flush restoring prior state', async () => {
  const calls = [];
  let minute = 30;
  const env = makeMockEnv({
    withDom: true,
    fetchImpl: async (url, init) => {
      const body = init && init.body ? JSON.parse(init.body) : null;
      calls.push({ url, body });
      if (url.endsWith('/step')) {
        minute += (body && body.minutes) || 1;
        return new Response(JSON.stringify({
          ok: true,
          session: { session_id: 's_tb', as_of_date: '20261203', as_of_time: '10:' + String(minute).padStart(2, '0') + ':00', reveal: false },
        }), { status: 200 });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    },
  });
  const bridge = createSimShellBridge({ el: {}, state: {}, env });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's_tb', as_of_date: '20261203', as_of_time: '10:30:00' });

  // Hold Space >= 280ms -> enters Turbo, immediately posts fast:true step
  const downEv = { key: ' ', code: 'Space', defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  env.doc._emit('keydown', downEv);
  await new Promise((r) => setTimeout(r, SPACE_LONG_PRESS_MS + 60));
  assert.equal(bridge.isTurbo(), true);
  assert.ok(calls.some((c) => c.url === '/api/p/sim/replay/step' && c.body && c.body.minutes === 1 && c.body.fast === true), 'Turbo 应带 fast:true 步进');

  // Release Space -> exits Turbo, posts /replay/flush, returns to paused state
  const upEv = { key: ' ', code: 'Space', defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  env.doc._emit('keyup', upEv);
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(bridge.isTurbo(), false);
  assert.ok(calls.some((c) => c.url === '/api/p/sim/replay/flush' && c.body && c.body.session_id === 's_tb'), '退出 Turbo 应调 /replay/flush');

  bridge.destroy();
});

test('panel:dashboard-slot dispatcher is silent when sim disabled, lazy-loads dashboard_slot.js once when enabled, and replays last mounted slot', async () => {
  let lazyLoads = 0;
  const env = makeMockEnv({ fetchImpl: async () => new Response('{}', { status: 200 }), withDom: true });
  let triggerLazyRegister = null;
  env.loadDashboardSlot = async () => {
    lazyLoads += 1;
    if (triggerLazyRegister) triggerLazyRegister();
  };
  const bridge = createSimShellBridge({ el: {}, state: {}, env });
  const slotEl = makeMockNode('div', { className: 'db-ext-slot' });
  slotEl.hidden = true;

  // Disabled sim: ignored with zero side effects, zero lazy import & zero listener attached
  await bridge.syncPluginEnabled([{ id: 'dashboard', enabled: true }]);
  assert.equal(env.doc._listeners.get('panel:dashboard-slot')?.length || 0, 0);
  bridge.handleDashboardSlot({ detail: { action: 'mount', slotEl, refresh: () => {} } });
  assert.equal(slotEl.hidden, true);
  assert.equal(lazyLoads, 0, 'sim 禁用时绝不触发懒加载');
  assert.equal(bridge.getDashboardSlot(), null);

  // Enabled sim: dashboard mounts BEFORE sim opens -> auto lazy-loads dashboard_slot.js once & replays lastDashSlot
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  assert.equal(env.doc._listeners.get('panel:dashboard-slot')?.length, 1);
  const seen = [];
  let unreg = null;
  triggerLazyRegister = () => {
    unreg = env.win.__v2SimShell.registerDashboardSlot((d) => {
      seen.push(d.action);
      if (d.action === 'mount') d.slotEl.hidden = false;
    });
  };
  const refreshFn = () => 'ok';
  const mountEv = { detail: { action: 'mount', slotEl, refresh: refreshFn } };
  // Simulate both shell.js forward and doc listener seeing same event -> deduplicated to 1 dispatch & 1 lazy load
  bridge.handleDashboardSlot(mountEv);
  env.doc._emit('panel:dashboard-slot', mountEv);
  await Promise.resolve();
  assert.equal(lazyLoads, 1, '空提供者时仅懒加载一次');
  assert.deepEqual(seen, ['mount']);
  assert.equal(slotEl.hidden, false);

  // Subsequent mount does NOT trigger lazy load again
  env.doc._emit('panel:dashboard-slot', { detail: { action: 'unmount', slotEl, refresh: refreshFn } });
  assert.deepEqual(seen, ['mount', 'unmount']);
  assert.equal(bridge.getDashboardSlot(), null);
  env.doc._emit('panel:dashboard-slot', { detail: { action: 'mount', slotEl, refresh: refreshFn } });
  assert.equal(lazyLoads, 1);
  if (unreg) unreg();

  // Disabling sim hides & cleans slot and detaches listener
  slotEl.hidden = false; slotEl.textContent = 'injected';
  await bridge.syncPluginEnabled([]);
  assert.equal(slotEl.hidden, true);
  assert.equal(slotEl.textContent, '');
  assert.equal(env.doc._listeners.get('panel:dashboard-slot')?.length || 0, 0);
});

test('replay POST /api/order/{place,cancel} & /api/condition/{add,cancel} silently syncs Chrono HUD equity/pnl/positions without page clock event', async () => {
  assert.equal(isReplayOrderMutationPath('/api/order/place', 'http://localhost:8810'), true);
  assert.equal(isReplayOrderMutationPath('/api/order/cancel', 'http://localhost:8810'), true);
  assert.equal(isReplayOrderMutationPath('/api/condition/add', 'http://localhost:8810'), true);
  assert.equal(isReplayOrderMutationPath('/api/condition/cancel', 'http://localhost:8810'), true);
  assert.equal(isReplayOrderMutationPath('/api/ledger?mode=paper', 'http://localhost:8810'), false);

  const calls = [];
  let activeCalls = 0;
  const env = makeMockEnv({
    withDom: true,
    fetchImpl: async (url, init) => {
      calls.push({ url, method: (init && init.method) || 'GET' });
      if (String(url).startsWith('/api/p/sim/replay/active')) {
        activeCalls += 1;
        return new Response(JSON.stringify({
          ok: true,
          active: true,
          session: {
            session_id: 's_ord',
            as_of_date: '20261203',
            as_of_time: '10:30:00',
            account: { equity: 502500, day_pnl_pct: 0.5, position_count: activeCalls },
          },
        }), { status: 200 });
      }
      if (url === '/api/order/place' && init && init.body === 'FAIL') return new Response('bad', { status: 400 });
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    },
  });
  const bridge = createSimShellBridge({ el: {}, state: {}, env });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's_ord', as_of_date: '20261203', as_of_time: '10:30:00', account: { equity: 500000, day_pnl_pct: 0, position_count: 0 } });
  assert.equal(env.dispatched.length, 1);

  // POST /api/order/place (200) -> silently fetches /replay/active and updates session & HUD without dispatching panel:sim-clock-change
  await env.win.fetch('/api/order/place', { method: 'POST', body: '{}' });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(activeCalls, 1);
  assert.equal(bridge.getSession().ledger_positions, 1);
  assert.equal(bridge.getSession().ledger_equity, 502500);
  assert.equal(bridge.getSession().ledger_day_pnl_pct, 0.5);
  assert.equal(env.dispatched.length, 1, '静默同步 HUD 绝不触发全页 panel:sim-clock-change 重刷');

  // POST /api/condition/add (200) -> also syncs HUD silently
  await env.win.fetch('/api/condition/add', { method: 'POST', body: '{}' });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(activeCalls, 2);
  assert.equal(bridge.getSession().ledger_positions, 2);
  assert.equal(env.dispatched.length, 1);

  // Failed POST (400) and GET do NOT trigger sync
  await env.win.fetch('/api/order/place', { method: 'POST', body: 'FAIL' });
  await env.win.fetch('/api/order/place');
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(activeCalls, 2);
});

test('boot recovers persisted replay session only when backend /api/p/sim/replay/active confirms', async () => {
  const cached = JSON.stringify({ session_id: 's_boot', as_of_date: '20261203', as_of_time: '10:00:00' });
  const callsA = [];
  const envA = makeMockEnv({
    storageInit: { [SIM_SS_KEY]: cached },
    fetchImpl: async (url) => {
      callsA.push(url);
      return new Response(JSON.stringify({ ok: true, active: true, session: { session_id: 's_boot', as_of_date: '20261203', as_of_time: '10:15:00', reveal: false } }), { status: 200 });
    },
  });
  const bridgeA = createSimShellBridge({ el: {}, state: {}, env: envA });
  await bridgeA.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  assert.equal(callsA.length, 1);
  assert.equal(bridgeA.isReplay(), true);
  assert.equal(bridgeA.getSession().as_of_time, '10:15:00');

  const callsB = [];
  const envB = makeMockEnv({
    storageInit: { [SIM_SS_KEY]: cached },
    fetchImpl: async (url) => { callsB.push(url); return new Response('not found', { status: 404 }); },
  });
  const bridgeB = createSimShellBridge({ el: {}, state: {}, env: envB });
  await bridgeB.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  assert.equal(bridgeB.isReplay(), false);
  assert.equal(envB.storage.getItem(SIM_SS_KEY), null);
  assert.equal(callsB.some((u) => String(u).includes('/replay/stop')), false);
});

test('exitReplay posts /api/p/sim/replay/stop before reload and tolerates network failure', async () => {
  const order = [];
  const env = makeMockEnv({
    fetchImpl: async (url, init) => { order.push({ kind: 'fetch', url, method: init && init.method, body: init && init.body }); return new Response('{"ok":true}', { status: 200 }); },
  });
  env.loc.reload = () => { order.push({ kind: 'reload', ss: env.storage.getItem(SIM_SS_KEY), mode: env.doc.documentElement.getAttribute('data-sim-mode') }); };
  const bridge = createSimShellBridge({ el: {}, state: {}, env });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's_stop', as_of_date: '20261203', as_of_time: '14:30:00' });
  await bridge.exitReplay({ hardReload: true });
  assert.equal(order.length, 2);
  assert.equal(order[0].url, '/api/p/sim/replay/stop');
  assert.deepEqual(JSON.parse(order[0].body), { session_id: 's_stop' });
  assert.equal(order[1].kind, 'reload');
  assert.equal(order[1].ss, null);

  const envErr = makeMockEnv({ fetchImpl: async () => { throw new Error('offline'); } });
  const bridgeErr = createSimShellBridge({ el: {}, state: {}, env: envErr });
  await bridgeErr.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridgeErr.enterReplay({ session_id: 's_err', as_of_date: '20261203', as_of_time: '11:00:00' });
  await bridgeErr.exitReplay({ hardReload: true });
  assert.equal(bridgeErr.isReplay(), false);
  assert.equal(envErr.loc.reloadCalled, 1);
});

test('createSimFetchWrapper preserves Request headers and respects live fast-path', async () => {
  const seen = [];
  const rawFetch = async (input, init) => { seen.push({ input, init }); return { ok: true }; };
  let replay = true;
  const wrapped = createSimFetchWrapper({
    rawFetch,
    isEnabled: () => true,
    isReplay: () => replay,
    getSession: () => normalizeSimSession({ session_id: 'r1', as_of_date: '20261205', as_of_time: '11:00', reveal: false }),
    getOrigin: () => 'http://localhost:8810',
  });
  const req = new Request('http://localhost:8810/api/p/thermometer/latest', { headers: { 'X-Caller': 'ok' } });
  await wrapped(req);
  assert.equal(seen[0].init.headers.get('X-Caller'), 'ok');
  assert.equal(seen[0].init.headers.get('X-Sim-Session'), 'r1');
  assert.equal(seen[0].init.headers.get('X-Sim-Time'), '11:00:00');
  replay = false;
  await wrapped('/api/p/thermometer/latest');
  assert.equal(seen[1].init, undefined);
});

test('shell_sim.js and shell_sim_hotkeys.js obey line budgets, 1m config, 4-item lock list, and zero-raw-color rules', () => {
  const simSrc = readFileSync(join(APP_DIR, 'web', 'shell_sim.js'), 'utf-8');
  const hkSrc = readFileSync(join(APP_DIR, 'web', 'shell_sim_hotkeys.js'), 'utf-8');
  assert.ok(simSrc.split(/\r?\n/).length <= 520, `shell_sim.js 行数超 520: ${simSrc.split(/\r?\n/).length}`);
  assert.ok(hkSrc.split(/\r?\n/).length <= 200, `shell_sim_hotkeys.js 行数超 200: ${hkSrc.split(/\r?\n/).length}`);
  for (const [name, src] of [['shell_sim.js', simSrc], ['shell_sim_hotkeys.js', hkSrc]]) {
    assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(src), false, `${name} 禁止裸 hex`);
    assert.equal(/\b(?:rgba?|hsla?)\(\s*\d/.test(src), false, `${name} 禁止裸 rgb/rgba/hsl`);
    assert.equal(src.includes('::-webkit-scrollbar'), false, `${name} 禁止私写 ::-webkit-scrollbar`);
  }
  assert.deepEqual(DEFAULT_LOCKED_PLUGINS, ['concept', 'valuation', 'ops', 'daxiao']);
  assert.deepEqual(AUTOPLAY_SPEEDS, [0.5, 1, 2]);
  assert.equal(AUTOPLAY_CFG[0.5].minutes, 1);
  assert.equal(AUTOPLAY_CFG[0.5].delayMs, 2400);
  assert.equal(AUTOPLAY_CFG[1].minutes, 1);
  assert.equal(AUTOPLAY_CFG[1].delayMs, 1200);
  assert.equal(AUTOPLAY_CFG[2].delayMs, 600);
  assert.equal(AUTOPLAY_CFG[4], undefined);
  assert.equal(AUTOPLAY_CFG.turbo.delayMs, 120);
  assert.equal(AUTOPLAY_CFG.turbo.fast, true);
  assert.match(simSrc, /切换倍速（0\.5x \/ 1x \/ 2x）/);

  const dSame = buildClockChangeDetail(
    { session_id: 's1', as_of_date: '20261203', as_of_time: '09:31:00', reveal: false },
    { session_id: 's1', as_of_date: '20261203', as_of_time: '09:30:00', reveal: false },
  );
  assert.equal(dSame.dateChanged, false);
  assert.equal(dSame.timeChanged, true);
  assert.equal(dSame.revealChanged, false);
  assert.equal(dSame.silent, true);
});

test('V3 shell_sim_hotkeys blocks K-line v2 ctxmenu, popover, drag-bar, and tpsl-card', () => {
  const env = makeMockEnv({ withDom: true });
  const mkKey = (key) => ({ key, code: key === ' ' ? 'Space' : key, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } });
  const cases = [
    makeMockNode('div', { id: 'klv2-ctxmenu' }),
    makeMockNode('div', { className: 'klv2-ctxmenu' }),
    makeMockNode('div', { id: 'klv2-popover' }),
    makeMockNode('div', { className: 'klv2-drag-bar' }),
    makeMockNode('div', { className: 'klv2-tpsl-card' }),
  ];
  for (const node of cases) {
    env.doc.body.appendChild(node);
    assert.equal(shouldBailOutHotkey(mkKey(' '), { doc: env.doc, win: env.win }), true, 'Space blocked by K-line overlay');
    assert.equal(shouldBailOutHotkey(mkKey('ArrowRight'), { doc: env.doc, win: env.win }), true, 'ArrowRight blocked by K-line overlay');
    node.hidden = true;
    assert.equal(shouldBailOutHotkey(mkKey(' '), { doc: env.doc, win: env.win }), false);
    node.remove();
  }
});

test('V3 shell_sim teardownBridge unmounts dashSlotHandlers & cleans .sim-modal-scrim, serializes flush/step, and guards monotonic clock', async () => {
  const events = [];
  let releaseFlush = null;
  let activeRes = { session_id: 's_v3', as_of_date: '20261203', as_of_time: '10:30:00', reveal: false, account: { equity: 500000, position_count: 1 } };
  let releaseActive = null;

  const env = makeMockEnv({
    withDom: true,
    fetchImpl: async (url) => {
      if (String(url).endsWith('/replay/flush')) {
        events.push('flush:start');
        await new Promise((r) => { releaseFlush = r; });
        events.push('flush:end');
        return new Response('{"ok":true}', { status: 200 });
      }
      if (String(url).endsWith('/replay/step')) {
        events.push('step:start');
        return new Response(JSON.stringify({ ok: true, session: { session_id: 's_v3', as_of_date: '20261203', as_of_time: '10:31:00', reveal: false } }), { status: 200 });
      }
      if (String(url).startsWith('/api/p/sim/replay/active')) {
        await new Promise((r) => { releaseActive = r; });
        return new Response(JSON.stringify({ ok: true, active: true, session: activeRes }), { status: 200 });
      }
      return new Response('{"ok":true}', { status: 200 });
    },
  });
  const bridge = createSimShellBridge({ el: {}, state: {}, env });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's_v3', as_of_date: '20261203', as_of_time: '10:30:00', reveal: false });

  // 1) Serialize flush + step (no concurrent overlap)
  const flushP = bridge.flush();
  const stepP = bridge.step({ minutes: 1 });
  await Promise.resolve();
  assert.deepEqual(events, ['flush:start'], 'step must wait for in-flight flush');
  releaseFlush();
  await Promise.all([flushP, stepP]);
  assert.deepEqual(events, ['flush:start', 'flush:end', 'step:start']);
  assert.equal(bridge.getSession().as_of_time, '10:31:00');

  // 2) Monotonic clock guard in refreshHudLedgerSilent prevents old response from rolling clock back
  const ordP = env.win.fetch('/api/order/place', { method: 'POST', body: '{}' });
  await ordP;
  await new Promise((r) => setTimeout(r, 10));
  assert.ok(releaseActive, 'order mutation should kick silent active fetch');
  // Session advances to 10:35:00 while /replay/active (still at 10:30:00) is in flight
  bridge.updateSession({ as_of_time: '10:35:00' }, { silent: true });
  releaseActive();
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(bridge.getSession().as_of_time, '10:35:00', 'stale /replay/active must NOT roll HUD clock backwards');

  // 3) teardownBridge(true) dispatches unmount to dashSlotHandlers and removes .sim-modal-scrim
  const actions = [];
  const slotEl = makeMockNode('div', { className: 'db-ext-slot' });
  bridge.handleDashboardSlot({ detail: { action: 'mount', slotEl } });
  bridge.registerDashboardSlot((d) => actions.push(d.action));
  const scrim = makeMockNode('div', { className: 'sim-modal-scrim' });
  env.doc.body.appendChild(scrim);
  assert.equal(env.doc.body.querySelectorAll('.sim-modal-scrim').length, 1);
  await bridge.syncPluginEnabled([]);
  assert.ok(actions.includes('unmount'), 'teardownBridge(true) must notify dashSlotHandlers with unmount');
  assert.equal(env.doc.body.querySelectorAll('.sim-modal-scrim').length, 0, 'teardownBridge(true) must clean .sim-modal-scrim');
});

test('composite data-group-keys locks only when all plugins locked, and railUtilTabs locks ops in-place without moving into railTabs', async () => {
  const env = makeMockEnv({ fetchImpl: async () => new Response('{"ok":true}', { status: 200 }), withDom: true });
  const railTabs = makeMockNode('div', { id: 'rail-tabs' });
  const railUtilTabs = makeMockNode('div', { id: 'rail-util-tabs' });

  const bIntraday = makeMockRailBtn('intraday::intraday.main', '盘中', 0, {
    groupKeys: 'intraday::intraday.main,event::event.main',
  });
  const bDaxiao = makeMockRailBtn('daxiao::daxiao.main', '估值', 1, {
    groupKeys: 'daxiao::daxiao.main,valuation::valuation.main',
  });
  const bDash = makeMockRailBtn('dashboard::dashboard.main', '模拟道场', 2, {
    groupKeys: 'dashboard::dashboard.main,sim::sim.main',
  });
  railTabs.appendChild(bIntraday);
  railTabs.appendChild(bDaxiao);
  railTabs.appendChild(bDash);

  const bAlert = makeMockRailBtn('alert::alert.main', '预警', 0);
  const bOps = makeMockRailBtn('ops::ops.main', '后台', 1);
  railUtilTabs.appendChild(bAlert);
  railUtilTabs.appendChild(bOps);

  const toasts = [];
  const state = { active: { key: 'intraday::intraday.main', card: null } };
  const bridge = createSimShellBridge({
    el: { railTabs, railUtilTabs },
    state,
    selectCard: (k) => { state.active = { key: k, card: null }; },
    syncNavActive: () => {},
    toast: (m) => toasts.push(m),
    env,
  });

  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's_comp', as_of_date: '20261203', as_of_time: '10:00:00' });

  // Composite group with partial lock (intraday unlocked, event locked) stays unlocked;
  // composite group with all locked (daxiao + valuation) locks and sinks after .rail-sim-sep.
  assert.equal(bIntraday.classList.contains('is-sim-locked'), false, 'intraday+event 复合组含未锁定成员，应保持解锁');
  assert.equal(bDaxiao.classList.contains('is-sim-locked'), true, 'daxiao+valuation 全员锁定，应锁定');
  assert.equal(bDaxiao.querySelector('.rail-lock-ico')?.textContent, '🔒');
  const mainOrder = railTabs.children.map((ch) => (ch.classList.contains('rail-sim-sep') ? 'SEP' : ch.dataset.cardKey));
  assert.deepEqual(mainOrder, [
    'intraday::intraday.main',
    'dashboard::dashboard.main',
    'SEP',
    'daxiao::daxiao.main',
  ]);

  // railUtilTabs locks ops in-place, never moves it into #rail-tabs, never inserts .rail-sim-sep
  assert.equal(bAlert.classList.contains('is-sim-locked'), false, 'alert 保持解锁');
  assert.equal(bOps.classList.contains('is-sim-locked'), true, 'ops 应在底部工具区原地锁定');
  assert.equal(bOps.querySelector('.rail-lock-ico')?.textContent, '🔒');
  assert.equal(bOps.parentNode, railUtilTabs, 'ops 不得被拉入 #rail-tabs');
  assert.deepEqual(railUtilTabs.children.map((ch) => ch.dataset.cardKey), ['alert::alert.main', 'ops::ops.main']);
  assert.equal(railUtilTabs.querySelector('.rail-sim-sep'), null);

  // Capture-phase click on locked bottom button is blocked with toast
  let prevented = false, stopped = false, immStopped = false;
  railUtilTabs._emit('click', {
    target: bOps,
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
    stopImmediatePropagation: () => { immStopped = true; },
  }, true);
  assert.equal(prevented, true);
  assert.equal(stopped, true);
  assert.equal(immStopped, true);
  assert.ok(toasts.some((t) => t.includes('时光机防剧透已锁定')));

  // Exit replay restores both containers cleanly
  await bridge.exitReplay({ notifyBackend: false });
  assert.equal(bDaxiao.classList.contains('is-sim-locked'), false);
  assert.equal(bOps.classList.contains('is-sim-locked'), false);
  assert.equal(bOps.querySelector('.rail-lock-ico'), null);
  assert.deepEqual(railTabs.children.map((ch) => ch.dataset.cardKey), [
    'intraday::intraday.main',
    'daxiao::daxiao.main',
    'dashboard::dashboard.main',
  ]);
  assert.deepEqual(railUtilTabs.children.map((ch) => ch.dataset.cardKey), ['alert::alert.main', 'ops::ops.main']);
});

test('activeUniverse persists in localStorage across refresh and deleteUniverse clears it', async () => {
  const ls = makeStorage();
  const seenCalls = [];
  const fetchImpl = async (url, init) => {
    seenCalls.push({ url: String(url), method: (init && init.method) || 'GET', headers: init && init.headers });
    return {
      ok: true,
      status: 200,
      async json() { return { ok: true, archived: true }; },
      async text() { return JSON.stringify({ ok: true, archived: true }); },
    };
  };

  // First session: user selects universe u_exp
  const env1 = makeMockEnv({ fetchImpl });
  const b1 = createSimShellBridge({ env: { win: env1.win, doc: env1.doc, storage: env1.storage, localStorage: ls, loc: env1.loc } });
  await b1.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  b1.setActiveUniverse('u_exp');
  assert.equal(ls.getItem(SIM_UNIVERSE_LS_KEY), 'u_exp');
  b1.destroy();

  // Simulated page reload: new bridge restores u_exp synchronously before first /api/ledger request
  const env2 = makeMockEnv({ fetchImpl });
  const b2 = createSimShellBridge({ env: { win: env2.win, doc: env2.doc, storage: env2.storage, localStorage: ls, loc: env2.loc } });
  await b2.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  assert.equal(b2.getActiveUniverse(), 'u_exp');

  await env2.win.fetch('/api/ledger?mode=paper');
  const ledgerCall = seenCalls.find((c) => c.url.includes('/api/ledger'));
  assert.ok(ledgerCall && ledgerCall.headers);
  assert.equal(new Headers(ledgerCall.headers).get('X-Sim-Universe'), 'u_exp');

  // deleteUniverse posts to /delete and clears activeUniverse + localStorage
  await b2.deleteUniverse('u_exp');
  assert.ok(seenCalls.some((c) => c.url === '/api/p/sim/universe/u_exp/delete' && c.method === 'POST'));
  assert.equal(b2.getActiveUniverse(), '');
  assert.equal(ls.getItem(SIM_UNIVERSE_LS_KEY), null);
  b2.destroy();
});

test('replay locks #rail-notes, #rail-note-btn and .un-fab, closes active notes UI, blocks clicks with toast, and restores cleanly on exit or disable', async () => {
  const env = makeMockEnv({ fetchImpl: async () => new Response('{"ok":true}', { status: 200 }), withDom: true });
  const railNotes = makeMockNode('button', { id: 'rail-notes', className: 'rail-btn', title: '标注清单', attrs: { 'aria-label': '标注清单' } });
  const railNoteBtn = makeMockNode('button', { id: 'rail-note-btn', className: 'rail-btn', title: '标注模式', attrs: { 'aria-label': '标注模式' } });
  const fabBtn = makeMockNode('button', { className: 'un-fab', title: '悬浮标注', attrs: { 'aria-label': '悬浮标注' } });
  env.doc.body.appendChild(railNotes);
  env.doc.body.appendChild(railNoteBtn);
  env.doc.body.appendChild(fabBtn);

  let panelClosed = 0;
  let noteModeArgs = [];
  env.win.__v2NotesPanel = { close: () => { panelClosed += 1; } };
  env.win.__v2Note = { setMode: (v) => { noteModeArgs.push(v); } };
  const toasts = [];
  const bridge = createSimShellBridge({
    el: { railNotes },
    state: {},
    toast: (m) => toasts.push(m),
    env,
  });

  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's_note', as_of_date: '20261203', as_of_time: '10:00:00' });

  assert.equal(panelClosed >= 1, true, '进入回放应自动关闭标注清单');
  assert.deepEqual(noteModeArgs.slice(-1), [false], '进入回放应自动退出标注模式');
  for (const btn of [railNotes, railNoteBtn, fabBtn]) {
    assert.equal(btn.classList.contains('is-sim-locked'), true);
    assert.equal(btn.getAttribute('aria-disabled'), 'true');
  }
  assert.equal(railNotes.querySelector('.rail-lock-ico')?.textContent, '🔒');
  assert.equal(railNoteBtn.querySelector('.rail-lock-ico')?.textContent, '🔒');

  // Capture-phase click interception blocks #rail-notes & toasts lock message
  let prevented = false, stopped = false, immStopped = false;
  railNotes._emit('click', {
    target: railNotes,
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
    stopImmediatePropagation: () => { immStopped = true; },
  }, true);
  assert.equal(prevented, true);
  assert.equal(stopped, true);
  assert.equal(immStopped, true);
  assert.ok(toasts.includes('🔒 全景模拟模式下已锁定标注功能'));

  // Exit replay -> 100% clean restore, zero DOM residue
  await bridge.exitReplay({ notifyBackend: false });
  for (const btn of [railNotes, railNoteBtn, fabBtn]) {
    assert.equal(btn.classList.contains('is-sim-locked'), false);
    assert.equal(btn.getAttribute('aria-disabled'), null);
    assert.equal(btn.querySelector('.rail-lock-ico'), null);
    assert.equal(btn._listeners.get('click:1')?.length || 0, 0);
  }
  assert.equal(railNotes.title, '标注清单');
  assert.equal(railNotes.getAttribute('aria-label'), '标注清单');

  // Re-enter replay then disable sim -> also cleanly restored
  bridge.enterReplay({ session_id: 's_note2', as_of_date: '20261203', as_of_time: '10:05:00' });
  assert.equal(railNotes.classList.contains('is-sim-locked'), true);
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: false }]);
  assert.equal(railNotes.classList.contains('is-sim-locked'), false);
  assert.equal(railNotes.getAttribute('aria-disabled'), null);
  assert.equal(railNotes.querySelector('.rail-lock-ico'), null);
});
