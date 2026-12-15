import test from 'node:test';
import assert from 'node:assert/strict';
import { createKeepAlivePool, playSubtabEnter } from '../../web/shell_keepalive.js';

function makeMockHost(key) {
  let removed = false;
  const attrs = new Map();
  return {
    hidden: false,
    dataset: { cardKey: key },
    parentNode: {},
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); },
    remove() { removed = true; this.parentNode = null; },
    get _removed() { return removed; },
  };
}

const PARENT_MAP = {
  'daxiao::daxiao.main': 'daxiao::daxiao.main',
  'valuation::valuation.main': 'daxiao::daxiao.main',
  'intraday::intraday.main': 'intraday::intraday.main',
  'event::event.main': 'intraday::intraday.main',
  'watchlist::watchlist.main': 'watchlist::watchlist.main',
};
const resolveParentKey = (k) => PARENT_MAP[k] || k;

test('sameGroup detects sibling cards in the same composite group only', () => {
  const pool = createKeepAlivePool();
  assert.equal(pool.sameGroup('daxiao::daxiao.main', 'valuation::valuation.main', resolveParentKey), true);
  assert.equal(pool.sameGroup('intraday::intraday.main', 'event::event.main', resolveParentKey), true);
  assert.equal(pool.sameGroup('daxiao::daxiao.main', 'daxiao::daxiao.main', resolveParentKey), false);
  assert.equal(pool.sameGroup('daxiao::daxiao.main', 'watchlist::watchlist.main', resolveParentKey), false);
  assert.equal(pool.sameGroup('daxiao::daxiao.main', 'event::event.main', resolveParentKey), false);
});

test('park and restore preserve host DOM, scrollTop, and lifecycle hooks', async () => {
  const pool = createKeepAlivePool();
  const events = [];
  const hostA = makeMockHost('daxiao::daxiao.main');
  const hostB = makeMockHost('valuation::valuation.main');
  const cardA = {
    onDeactivate: () => events.push('deact:A'),
    onActivate: () => events.push('act:A'),
    unmount: () => events.push('unmount:A'),
  };
  const cardB = {
    onDeactivate: () => events.push('deact:B'),
    onActivate: () => events.push('act:B'),
    unmount: () => events.push('unmount:B'),
  };
  const state = { active: { key: 'daxiao::daxiao.main', card: cardA, host: hostA }, singleCard: false };
  const el = { stage: { scrollTop: 340 }, empty: { hidden: false }, title: { textContent: '' }, sub: { textContent: '' } };

  // Park A when switching to B
  assert.equal(pool.park(state, el.stage.scrollTop, resolveParentKey), true);
  assert.equal(state.active, null);
  assert.equal(hostA.hidden, true);
  assert.equal(hostA.getAttribute('aria-hidden'), 'true');
  assert.equal(hostA.dataset.keepAlive, '1');
  assert.equal(pool.has('daxiao::daxiao.main'), true);

  // B becomes active
  state.active = { key: 'valuation::valuation.main', card: cardB, host: hostB };
  el.stage.scrollTop = 120;

  let synced = 0;
  let stopped = 0;
  let started = null;
  const ok = pool.restore(
    { key: 'daxiao::daxiao.main', title: '大霄观测', pluginName: '大霄观测', pluginId: 'daxiao' },
    state,
    el,
    {
      resolveParentKey,
      stopRefreshTimer: () => { stopped += 1; },
      startRefreshTimer: (c) => { started = c; },
      syncNavActive: () => { synced += 1; },
      persistActiveCard: () => {},
      runSilent: (fn) => fn(),
      isReplay: () => false,
      isOffHours: () => false,
    },
  );
  assert.equal(ok, true);
  assert.equal(state.active.key, 'daxiao::daxiao.main');
  assert.equal(state.active.host, hostA);
  assert.equal(hostA.hidden, false);
  assert.equal(hostA.getAttribute('aria-hidden'), null);
  assert.equal(hostA.dataset.keepAlive, undefined);
  assert.equal(el.stage.scrollTop, 340);
  assert.equal(hostB.hidden, true);
  assert.equal(pool.has('valuation::valuation.main'), true);
  assert.equal(stopped, 1);
  assert.equal(started, cardA);
  assert.equal(synced, 1);
  assert.deepEqual(events, ['deact:A', 'deact:B', 'act:A']);

  // Leaving the group flushes and unmounts parked B
  await pool.flushAll();
  assert.equal(pool.size(), 0);
  assert.equal(hostB._removed, true);
  assert.deepEqual(events, ['deact:A', 'deact:B', 'act:A', 'unmount:B']);
});

test('dropKey unmounts and removes a single parked sibling', async () => {
  const pool = createKeepAlivePool();
  let unmounted = false;
  const host = makeMockHost('sim::sim.main');
  const state = { active: { key: 'sim::sim.main', card: { unmount: () => { unmounted = true; } }, host } };
  pool.park(state, 0, () => 'dashboard::dashboard.main');
  assert.equal(pool.size(), 1);
  await pool.dropKey('sim::sim.main');
  assert.equal(unmounted, true);
  assert.equal(host._removed, true);
  assert.equal(pool.size(), 0);
});

test('playSubtabEnter applies directional class, respects fxOff, and cleans up', async () => {
  const classes = new Set();
  const host = {
    offsetWidth: 100,
    classList: {
      add: (...xs) => xs.forEach((x) => classes.add(x)),
      remove: (...xs) => xs.forEach((x) => classes.delete(x)),
    },
  };
  assert.equal(playSubtabEnter(host, 1, () => true), false);
  assert.equal(classes.size, 0);

  assert.equal(playSubtabEnter(host, 1, () => false), true);
  assert.equal(classes.has('is-subtab-enter-r'), true);
  assert.equal(classes.has('is-subtab-enter-l'), false);

  assert.equal(playSubtabEnter(host, -1, () => false), true);
  assert.equal(classes.has('is-subtab-enter-l'), true);
  assert.equal(classes.has('is-subtab-enter-r'), false);

  await new Promise((r) => setTimeout(r, 300));
  assert.equal(classes.size, 0);
});
