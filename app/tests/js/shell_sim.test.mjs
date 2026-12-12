import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  SIM_SS_KEY,
  DEFAULT_LOCKED_PLUGINS,
  isSimPluginEnabled,
  shouldInterceptSimUrl,
  normalizeSimSession,
  createSimFetchWrapper,
  createSimShellBridge,
} from '../../web/shell_sim.js';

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

function makeMockClassList() {
  const set = new Set();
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

function makeMockRailBtn(cardKey, label) {
  const attrs = new Map([['aria-label', label]]);
  return {
    dataset: { cardKey },
    title: label,
    classList: makeMockClassList(),
    getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
    setAttribute: (k, v) => attrs.set(k, String(v)),
    removeAttribute: (k) => attrs.delete(k),
  };
}

function makeMockEnv({ fetchImpl, storageInit = {}, origin = 'http://localhost:8810' } = {}) {
  const dispatched = [];
  const docAttrs = new Map();
  const storage = makeStorage(storageInit);
  const win = {
    fetch: fetchImpl,
    dispatchEvent: (ev) => { dispatched.push(ev); return true; },
  };
  const doc = {
    documentElement: {
      setAttribute: (k, v) => docAttrs.set(k, String(v)),
      getAttribute: (k) => (docAttrs.has(k) ? docAttrs.get(k) : null),
      removeAttribute: (k) => docAttrs.delete(k),
    },
    createElement: () => null,
  };
  const loc = { origin, reloadCalled: 0, reload() { this.reloadCalled += 1; } };
  return { win, doc, storage, loc, dispatched, docAttrs };
}

test('shouldInterceptSimUrl filters same-origin /api/* and exempts /api/p/sim/', () => {
  const origin = 'http://localhost:8810';
  assert.equal(shouldInterceptSimUrl('/api/p/sector/board', origin), true);
  assert.equal(shouldInterceptSimUrl('/api/health', origin), true);
  assert.equal(shouldInterceptSimUrl('http://localhost:8810/api/p/kline/bars?code=600519.SH', origin), true);
  assert.equal(shouldInterceptSimUrl(new URL('http://localhost:8810/api/panic'), origin), true);
  assert.equal(shouldInterceptSimUrl(new Request('http://localhost:8810/api/p/review/latest'), origin), true);

  // Exempt /api/p/sim/*
  assert.equal(shouldInterceptSimUrl('/api/p/sim/replay/step', origin), false);
  assert.equal(shouldInterceptSimUrl('/api/p/sim/replay/active?session_id=s1', origin), false);
  assert.equal(shouldInterceptSimUrl('http://localhost:8810/api/p/sim/universes', origin), false);
  assert.equal(shouldInterceptSimUrl('/api/p/sim', origin), false);

  // Exempt non-api and cross-origin
  assert.equal(shouldInterceptSimUrl('/_plugins', origin), false);
  assert.equal(shouldInterceptSimUrl('/static/shell.js', origin), false);
  assert.equal(shouldInterceptSimUrl('https://example.com/api/p/sector/board', origin), false);
});

test('fetch interceptor injects X-Sim-* headers in replay, exempts /api/p/sim/, and restores passthrough on exit', async () => {
  const calls = [];
  const origFetch = async (input, init) => {
    calls.push({ input, init, argLen: init === undefined ? 1 : 2 });
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  };
  const env = makeMockEnv({ fetchImpl: origFetch });
  const railBtns = [
    makeMockRailBtn('dashboard::dashboard.main', '仪表盘'),
    makeMockRailBtn('concept::concept.main', '概念'),
    makeMockRailBtn('ops::ops.main', '后台'),
  ];
  const el = { railTabs: { querySelectorAll: () => railBtns, addEventListener() {}, removeEventListener() {} } };
  const state = { active: { key: 'sector::sector.board', card: null } };
  const toasts = [];
  const bridge = createSimShellBridge({ el, state, toast: (m) => toasts.push(m), env });

  // Enable sim plugin (no cached session -> zero network calls)
  const ok = await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  assert.equal(ok, true);
  assert.equal(calls.length, 0);
  assert.ok(env.win.__v2SimShell);

  // Live mode passthrough: untouched arguments, no headers added
  await env.win.fetch('/api/p/sector/board');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].input, '/api/p/sector/board');
  assert.equal(calls[0].init, undefined);

  // Enter replay mode
  const sess = bridge.enterReplay({
    session_id: 'tm_20261203',
    as_of_date: '20261203',
    as_of_time: '10:30:00',
    reveal: false,
    window_tier: 'full_fidelity',
  });
  assert.equal(bridge.isReplay(), true);
  assert.equal(sess.phase_label, '盘中');
  assert.equal(sess.tier_label, '满血20日');
  assert.equal(env.docAttrs.get('data-sim-mode'), 'replay');
  assert.equal(railBtns[0].classList.contains('is-sim-locked'), false);
  assert.equal(railBtns[1].classList.contains('is-sim-locked'), true);
  assert.match(railBtns[1].title, /时光机防剧透已锁定/);
  assert.equal(railBtns[2].classList.contains('is-sim-locked'), true);

  // Replay fetch to normal /api/* gets headers + cache no-store + preserves caller headers
  await env.win.fetch('/api/p/sector/board?date=latest', { headers: { Accept: 'application/json', 'X-Test': '1' } });
  const c1 = calls[calls.length - 1];
  assert.equal(c1.init.cache, 'no-store');
  assert.equal(c1.init.headers.get('X-Sim-Session'), 'tm_20261203');
  assert.equal(c1.init.headers.get('X-Sim-Date'), '20261203');
  assert.equal(c1.init.headers.get('X-Sim-Time'), '10:30:00');
  assert.equal(c1.init.headers.get('X-Sim-Reveal'), '0');
  assert.equal(c1.init.headers.get('Accept'), 'application/json');
  assert.equal(c1.init.headers.get('X-Test'), '1');

  // Replay fetch to /api/p/sim/* is strictly exempt
  await env.win.fetch('/api/p/sim/replay/step', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
  const cSim = calls[calls.length - 1];
  assert.equal(cSim.init.headers['X-Sim-Session'], undefined);
  assert.equal(cSim.init.cache, undefined);

  // Replay fetch with reveal=true sets X-Sim-Reveal: 1
  bridge.updateSession({ as_of_time: '15:00:00', reveal: true });
  await env.win.fetch('/api/p/review/latest');
  const cRev = calls[calls.length - 1];
  assert.equal(cRev.init.headers.get('X-Sim-Time'), '15:00:00');
  assert.equal(cRev.init.headers.get('X-Sim-Reveal'), '1');

  // Exit replay -> notifies backend /replay/stop, restores live passthrough, clears sessionStorage, removes locks & data-sim-mode
  await bridge.exitReplay();
  assert.equal(bridge.isReplay(), false);
  assert.equal(env.storage.getItem(SIM_SS_KEY), null);
  assert.equal(env.doc.documentElement.getAttribute('data-sim-mode'), null);
  assert.equal(railBtns[1].classList.contains('is-sim-locked'), false);
  assert.equal(railBtns[1].title, '概念');
  const stopCall = calls.find((c) => c.input === '/api/p/sim/replay/stop');
  assert.ok(stopCall, 'exitReplay 默认应通知 POST /api/p/sim/replay/stop');
  assert.equal(stopCall.init.method, 'POST');
  assert.deepEqual(JSON.parse(stopCall.init.body), { session_id: 'tm_20261203' });

  await env.win.fetch('/api/p/sector/board');
  const cAfter = calls[calls.length - 1];
  assert.equal(cAfter.init, undefined);
});

test('disabled or absent sim plugin stays completely dormant with zero requests and zero fetch wrapping', async () => {
  const calls = [];
  const origFetch = async (input, init) => {
    calls.push({ input, init });
    return new Response('{}', { status: 200 });
  };
  const stale = JSON.stringify({ session_id: 'old_1', as_of_date: '20261201', as_of_time: '10:00:00' });
  const env = makeMockEnv({ fetchImpl: origFetch, storageInit: { [SIM_SS_KEY]: stale } });
  const bridge = createSimShellBridge({ el: {}, state: {}, env });

  assert.equal(isSimPluginEnabled([{ id: 'dashboard', enabled: true }]), false);
  assert.equal(isSimPluginEnabled([{ id: 'sim', enabled: false }]), false);

  const enabled = await bridge.syncPluginEnabled([
    { id: 'dashboard', enabled: true },
    { id: 'sim', enabled: false },
  ]);
  assert.equal(enabled, false);
  assert.equal(calls.length, 0, '禁用 sim 时绝不发任何请求');
  assert.equal(env.win.fetch, origFetch, '禁用 sim 时不篡改 window.fetch');
  assert.equal(env.win.__v2SimShell, undefined, '禁用 sim 时不暴露全局桥');
  assert.equal(env.storage.getItem(SIM_SS_KEY), null, '应静默清理陈旧回放缓存');
  assert.equal(bridge.enterReplay({ session_id: 'x', as_of_date: '20261201' }), null);
  assert.equal(bridge.isReplay(), false);
});

test('boot recovers persisted replay session only when backend /api/p/sim/replay/active confirms', async () => {
  const cached = JSON.stringify({ session_id: 's_boot', as_of_date: '20261203', as_of_time: '10:00:00' });

  // Case A: backend confirms active session
  const callsA = [];
  const envA = makeMockEnv({
    storageInit: { [SIM_SS_KEY]: cached },
    fetchImpl: async (url) => {
      callsA.push(url);
      return new Response(JSON.stringify({
        ok: true,
        active: true,
        session: { session_id: 's_boot', as_of_date: '20261203', as_of_time: '10:15:00', reveal: false },
      }), { status: 200 });
    },
  });
  const bridgeA = createSimShellBridge({ el: {}, state: {}, env: envA });
  await bridgeA.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  assert.equal(callsA.length, 1);
  assert.match(callsA[0], /\/api\/p\/sim\/replay\/active\?session_id=s_boot/);
  assert.equal(bridgeA.isReplay(), true);
  assert.equal(bridgeA.getSession().as_of_time, '10:15:00');

  // Case B: backend returns 404 -> silently cleans sessionStorage without calling /replay/stop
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

test('exitReplay posts /api/p/sim/replay/stop before reload, supports notifyBackend=false and network failure tolerance', async () => {
  const order = [];
  const env = makeMockEnv({
    fetchImpl: async (url, init) => {
      order.push({ kind: 'fetch', url, method: init && init.method, body: init && init.body });
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    },
  });
  env.loc.reload = () => { order.push({ kind: 'reload', ss: env.storage.getItem(SIM_SS_KEY), mode: env.doc.documentElement.getAttribute('data-sim-mode') }); };

  const bridge = createSimShellBridge({ el: {}, state: {}, env });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's_stop', as_of_date: '20261203', as_of_time: '14:30:00' });

  await bridge.exitReplay({ hardReload: true });
  assert.equal(order.length, 2);
  assert.equal(order[0].kind, 'fetch');
  assert.equal(order[0].url, '/api/p/sim/replay/stop');
  assert.equal(order[0].method, 'POST');
  assert.deepEqual(JSON.parse(order[0].body), { session_id: 's_stop' });
  assert.equal(order[1].kind, 'reload');
  assert.equal(order[1].ss, null);
  assert.equal(order[1].mode, null);

  // notifyBackend: false skips backend call
  bridge.enterReplay({ session_id: 's_silent', as_of_date: '20261203', as_of_time: '10:00:00' });
  await bridge.exitReplay({ notifyBackend: false });
  assert.equal(order.length, 2);
  assert.equal(bridge.isReplay(), false);
  assert.equal(env.storage.getItem(SIM_SS_KEY), null);

  // Backend error does not block exit or reload
  const envErr = makeMockEnv({
    fetchImpl: async () => { throw new Error('offline'); },
  });
  const bridgeErr = createSimShellBridge({ el: {}, state: {}, env: envErr });
  await bridgeErr.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridgeErr.enterReplay({ session_id: 's_err', as_of_date: '20261203', as_of_time: '11:00:00' });
  await bridgeErr.exitReplay({ hardReload: true });
  assert.equal(bridgeErr.isReplay(), false);
  assert.equal(envErr.storage.getItem(SIM_SS_KEY), null);
  assert.equal(envErr.loc.reloadCalled, 1);
});

test('step / reveal / nextDay post to /api/p/sim/replay/*, update session, and emit panel:sim-clock-change', async () => {
  const posted = [];
  const env = makeMockEnv({
    fetchImpl: async (url, init) => {
      const body = init && init.body ? JSON.parse(init.body) : null;
      posted.push({ url, body });
      if (url.endsWith('/step')) {
        return new Response(JSON.stringify({
          ok: true,
          session: { session_id: 's9', as_of_date: '20261203', as_of_time: '15:00:00', reveal: false },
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
      return new Response('{}', { status: 404 });
    },
  });
  const bridge = createSimShellBridge({ el: {}, state: {}, env });
  let cacheClears = 0;
  bridge.registerCacheClearer(() => { cacheClears += 1; });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.enterReplay({ session_id: 's9', as_of_date: '20261203', as_of_time: '14:30:00' });

  await bridge.step({ minutes: 30 });
  assert.equal(posted[0].url, '/api/p/sim/replay/step');
  assert.deepEqual(posted[0].body, { session_id: 's9', minutes: 30 });
  assert.equal(bridge.getSession().as_of_time, '15:00:00');

  await bridge.reveal();
  assert.equal(posted[1].url, '/api/p/sim/replay/reveal');
  assert.equal(bridge.getSession().reveal, true);
  assert.equal(bridge.getSession().can_next_day, true);

  await bridge.nextDay();
  assert.equal(posted[2].url, '/api/p/sim/replay/next_day');
  assert.equal(bridge.getSession().as_of_date, '20261204');
  assert.equal(bridge.getSession().reveal, false);
  assert.equal(env.dispatched.length, 4);
  assert.equal(cacheClears, 4);

  // Disabling sim later restores original fetch cleanly
  const prevFetch = env.win.fetch;
  assert.notEqual(prevFetch, undefined);
  await bridge.syncPluginEnabled([]);
  assert.equal(env.win.__v2SimShell, undefined);
  assert.equal(bridge.isReplay(), false);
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
  assert.equal(seen[0].init.cache, 'no-store');

  replay = false;
  await wrapped('/api/p/thermometer/latest');
  assert.equal(seen[1].init, undefined);
});

test('shell_sim.js obeys line budget and theme zero-raw-color rules', () => {
  const src = readFileSync(join(APP_DIR, 'web', 'shell_sim.js'), 'utf-8');
  const lines = src.split(/\r?\n/);
  assert.ok(lines.length <= 450, `shell_sim.js 行数超 450: ${lines.length}`);
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(src), false, '禁止裸 hex');
  assert.equal(/\b(?:rgba?|hsla?)\(\s*\d/.test(src), false, '禁止裸 rgb/rgba/hsl');
  assert.equal(src.includes('::-webkit-scrollbar'), false, '禁止私写 ::-webkit-scrollbar');
  assert.deepEqual(DEFAULT_LOCKED_PLUGINS, ['concept', 'valuation', 'ops', 'alert', 'selection', 'event', 'daxiao']);
});
