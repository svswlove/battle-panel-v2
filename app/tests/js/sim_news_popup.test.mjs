import test from 'node:test';
import assert from 'node:assert/strict';

import {
  COOLDOWN_A_MS,
  MAX_VISIBLE_ITEMS,
  buildReplayNewsPopupHtml,
  createReplayNewsPopupController,
  filterIncomingItems,
} from '../../plugins/sim/frontend/replay_news_pop.js';
import { newsTopBarHtml } from '../../plugins/event/frontend/news_view.js';
import { heroHtml } from '../../plugins/event/frontend/schedule_view.js';
import { timelineDetailHtml } from '../../plugins/event/frontend/timeline_view.js';
import { createSimShellBridge } from '../../web/shell_sim.js';

function makeStorage(init = {}) {
  const m = new Map(Object.entries(init));
  return {
    getItem: (k) => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
    removeItem: (k) => m.delete(k),
  };
}

function makeFakeDom() {
  const dispatched = [];
  const head = { children: [], appendChild(n) { this.children.push(n); return n; } };
  const body = {
    children: [],
    appendChild(n) { n.parentNode = body; this.children.push(n); return n; },
  };
  const makeEl = (tag) => {
    const cls = new Set(), listeners = new Map(), attrs = new Map();
    const el = {
      tagName: String(tag || 'div').toUpperCase(),
      id: '',
      hidden: false,
      innerHTML: '',
      textContent: '',
      parentNode: null,
      classList: {
        add: (...cs) => cs.forEach((c) => cls.add(c)),
        remove: (...cs) => cs.forEach((c) => cls.delete(c)),
        toggle: (c, f) => { const on = f === undefined ? !cls.has(c) : Boolean(f); if (on) cls.add(c); else cls.delete(c); return on; },
        contains: (c) => cls.has(c),
      },
      setAttribute: (k, v) => attrs.set(k, String(v)),
      getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
      addEventListener: (t, fn) => { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
      removeEventListener: (t, fn) => { const a = listeners.get(t); if (a) { const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); } },
      remove() { if (el.parentNode?.children) { const i = el.parentNode.children.indexOf(el); if (i >= 0) el.parentNode.children.splice(i, 1); } el.parentNode = null; },
      _emit: (t, ev) => { for (const fn of (listeners.get(t) || []).slice()) fn(ev); },
      _listeners: listeners,
    };
    return el;
  };
  const doc = {
    head,
    body,
    createElement: makeEl,
    getElementById: (id) => [...head.children, ...body.children].find((n) => n.id === id) || null,
    dispatchEvent: (ev) => { dispatched.push(ev); return true; },
  };
  return { doc, dispatched };
}

test('replay_news_pop aggregates up to 3 items, enforces 4s A-grade cooldown, bypasses S-grade, suppresses A in Turbo, and cleans up DOM/timers', () => {
  let now = 10_000;
  const timers = new Map();
  let nextTid = 1;
  const { doc, dispatched } = makeFakeDom();
  const ls = makeStorage({ 'v2.sim.newsPopupPrefs': JSON.stringify({ popupMode: 'sa', autoPause: 'mine_s' }) });

  const ctl = createReplayNewsPopupController({
    doc,
    ls,
    nowFn: () => now,
    setTimer: (fn, ms) => { const id = nextTid++; timers.set(id, { fn, ms }); return id; },
    clearTimer: (id) => timers.delete(id),
  });

  // 1. 4 条同时到达 -> 合并为单浮层最多展示 3 条 + "+1 条新快讯"
  const batch4 = [
    { uid: 'a1', grade: 'A', mine: false, time: '10:01', source_ts: 100, title_show: '常规重点1', codes: ['600519'], names: ['贵州茅台'] },
    { uid: 'a2', grade: 'A', mine: true, time: '10:01', source_ts: 101, title_show: '我的票重点2', codes: ['000858'], names: ['五粮液'] },
    { uid: 'a3', grade: 'A', mine: false, time: '10:01', source_ts: 102, title_show: '常规重点3', codes: [] },
    { uid: 'a4', grade: 'A', mine: false, time: '10:01', source_ts: 103, title_show: '常规重点4', codes: [] },
  ];
  const r1 = ctl.show(batch4);
  assert.equal(r1.shown, true);
  assert.equal(r1.count, 4);
  assert.equal(MAX_VISIBLE_ITEMS, 3);
  const popEl = ctl.getElement();
  assert.ok(popEl && !popEl.hidden);
  assert.match(popEl.innerHTML, /\+1 条新快讯/);
  assert.equal(timers.size, 1);

  // 2. <4s 内新到 A 级快讯：合入当前未关闭浮层（不重开入场计时）
  now += 1500;
  const r2 = ctl.show([{ uid: 'a5', grade: 'A', mine: false, time: '10:02', source_ts: 105, title_show: '冷却期合并A' }]);
  assert.equal(r2.cooldownMerged, true);
  assert.equal(r2.count, 5);
  assert.match(popEl.innerHTML, /\+2 条新快讯/);

  // 若用户在冷却期内手动关掉了弹窗，<4s 内的普通 A 级直接静默抑制防闪烁，但 S 级免冷却立即弹出！
  ctl.hide();
  now += 500;
  assert.ok(1500 + 500 < COOLDOWN_A_MS);
  const rSuppressed = ctl.show([{ uid: 'a6', grade: 'A', mine: false, time: '10:02', source_ts: 106, title_show: '应被冷却抑制' }]);
  assert.equal(rSuppressed.shown, false);
  assert.equal(rSuppressed.suppressedByCooldown, true);

  const rSBypass = ctl.show([{ uid: 's1', grade: 'S', mine: true, time: '10:03', source_ts: 110, title_show: '央行重磅降准', codes: ['000858'], names: ['五粮液'] }], { paused: true });
  assert.equal(rSBypass.shown, true);
  assert.equal(rSBypass.pinned, true);
  assert.equal(timers.size, 0, '触发自动暂停时常驻，不挂自动消失定时器');
  assert.match(popEl.innerHTML, /已自动暂停/);

  // 3. Turbo 极速模式（fast=true）：抑制 A 级，仅保留 S 级
  assert.deepEqual(
    filterIncomingItems(
      [{ uid: 't_a', grade: 'A', mine: true, title_show: 'A' }, { uid: 't_s', grade: 'S', mine: false, title_show: 'S' }],
      { popupMode: 'sa', autoPause: 'mine_s' },
      { fast: true },
    ).map((x) => x.uid),
    ['t_s'],
  );

  // 4. 快捷交互：点股票胶囊派发 panel:open-kline；点标题派发 panel:open-card 跳事件页详情
  popEl._emit('click', {
    target: {
      closest: (sel) => (sel === '[data-sim-news-code]' ? { getAttribute: (k) => (k === 'data-sim-news-code' ? '000858.SZ' : '五粮液') } : null),
    },
  });
  assert.equal(dispatched.at(-1)?.type, 'panel:open-kline');
  assert.deepEqual(dispatched.at(-1)?.detail, { code: '000858.SZ', name: '五粮液' });

  popEl._emit('click', {
    target: {
      closest: (sel) => (sel === '[data-sim-news-uid]' ? { getAttribute: () => 's1' } : null),
    },
  });
  assert.equal(dispatched.at(-1)?.type, 'panel:open-card');
  assert.deepEqual(dispatched.at(-1)?.detail, { cardId: 'event.main', args: { tab: 'news', openNewsUid: 's1' } });

  // 5. 销毁后 DOM 与定时器零残留
  ctl.destroy();
  assert.equal(timers.size, 0);
  assert.equal(doc.getElementById('sim-news-pop'), null);
});

test('shell_sim bridge stops autoplay on news_auto_paused and forwards triggered_news to registered popup', async () => {
  const newsEvents = [];
  const bridge = createSimShellBridge({
    el: {},
    state: { cards: [], allCards: [] },
    env: {
      win: { addEventListener() {}, removeEventListener() {}, dispatchEvent() {} },
      doc: { addEventListener() {}, removeEventListener() {}, documentElement: { getAttribute() { return null; }, setAttribute() {}, removeAttribute() {}, style: {} } },
      storage: makeStorage(),
      localStorage: makeStorage({ 'v2.sim.newsPopupPrefs': JSON.stringify({ popupMode: 'mine_s_plus', autoPause: 'all_s' }) }),
      fetch: async (url, init) => {
        if (String(url).endsWith('/replay/step')) {
          const body = JSON.parse(init.body);
          assert.equal(body.news_popup_mode, 'mine_s_plus');
          assert.equal(body.news_auto_pause, 'all_s');
          return new Response(JSON.stringify({
            ok: true,
            session: { session_id: 's_np', as_of_date: '20250122', as_of_time: '10:03:00', reveal: false },
            news_auto_paused: true,
            triggered_news: [{ uid: 'cls:1003', grade: 'S', time: '10:03', title_show: '央行降准' }],
          }), { status: 200 });
        }
        return new Response('{"ok":true}', { status: 200 });
      },
    },
  });
  await bridge.syncPluginEnabled([{ id: 'sim', enabled: true }]);
  bridge.registerNewsPopup((p) => newsEvents.push(p));
  bridge.enterReplay({ session_id: 's_np', as_of_date: '20250122', as_of_time: '10:00:00', reveal: false });
  await bridge.step({ minutes: 5 });
  assert.equal(newsEvents.length, 1);
  assert.equal(newsEvents[0].action, 'show');
  assert.equal(newsEvents[0].paused, true);
  assert.equal(newsEvents[0].items[0].uid, 'cls:1003');
  await bridge.exitReplay({ notifyBackend: false, silent: true });
  assert.equal(newsEvents.at(-1)?.action, 'clear');
});

test('event frontend replay views hide remote ingest controls and mask Tab 2 post-hoc conclusion before reveal while keeping nodes browsable', () => {
  const topHtml = newsTopBarHtml(
    { date: '20250122', meta: { date: '20250122', latest_date: '20250122', dates: ['20250122', '20250121'], health: { replay: true, as_of_hm: '10:15' } } },
    { scope: 'sa' },
    { replay: true, timeHm: '10:15' },
  );
  assert.doesNotMatch(topHtml, /抓取最新/);
  assert.match(topHtml, /REPLAY · 截至/);
  assert.match(topHtml, /10:15/);

  const hHtml = heroHtml({ tab: 'news', sim: { replay: true, timeHm: '10:15' }, news: { meta: { counts: { all: 6 }, health: { replay: true } } }, tl: { data: { events: [{}] } }, sched: {} });
  assert.doesNotMatch(hHtml, /data-sched-act="toggle-pop"/);
  assert.match(hHtml, /事件时间轴/);

  const tlHtml = timelineDetailHtml(
    {
      id: 'e1', name: '算力基建', topic: '算力', status: '待观察', causal_masked: true,
      start: '2025-01-10', start_precision: 'day', last: '2025-01-20', last_precision: 'day',
      days_ago: 2, node_count: 1, conclusion: '', targets: [{ code: '000858', name: '五粮液' }],
      nodes: [{ date: '2025-01-10', precision: 'day', type: '政策', title: '立项节点', fact: '公开立项' }],
    },
    { today: '2025-01-22', replay: true, revealed: false },
    0,
  );
  assert.match(tlHtml, /时光机因果防剧透/);
  assert.match(tlHtml, /立项节点/);
  assert.match(buildReplayNewsPopupHtml([{ uid: 'u1', grade: 'S', mine: true, time: '10:03', title_show: '标题' }], { paused: true }), /已自动暂停/);
});

test('dojo_view createDojoView initializes cleanly for both kline and intraday without TDZ ReferenceError', async () => {
  const fs = await import('node:fs');
  const path = await import('node:path');
  const url = await import('node:url');
  const vm = await import('node:vm');
  if (typeof vm.SourceTextModule !== 'function') return;

  const here = path.dirname(url.fileURLToPath(import.meta.url));
  const appDir = path.resolve(here, '..', '..');
  const ctx = vm.createContext({ console, setTimeout, clearTimeout, URLSearchParams, encodeURIComponent, Math, Date, Object, Array, Map, Set, String, Number, Boolean, Promise, RegExp });
  const cache = new Map();

  async function loadMod(absPath) {
    const clean = path.normalize(absPath);
    if (cache.has(clean)) return cache.get(clean);
    const code = fs.readFileSync(clean, 'utf-8');
    const m = new vm.SourceTextModule(code, { identifier: clean, context: ctx });
    cache.set(clean, m);
    await m.link(async (spec, ref) => {
      const sp = spec.split('?')[0].split('#')[0];
      if (sp.startsWith('/plugins/kline/')) {
        const stub = new vm.SyntheticModule(['mountEmbeddedV2'], function () {
          this.setExport('mountEmbeddedV2', async () => ({ destroy() {}, setBlindMask() {}, setHeaderMeta() {}, setCostOverlay() {}, setExtraLines() {}, setTrades() {}, getStore: () => ({ applySettings() {} }) }));
        }, { context: ctx });
        return stub;
      }
      const target = sp.startsWith('/plugins/')
        ? path.join(appDir, sp.slice(1))
        : (sp.startsWith('/web/') ? path.join(appDir, sp.slice(1)) : path.resolve(path.dirname(ref.identifier), sp));
      return loadMod(target);
    });
    await m.evaluate();
    return m;
  }

  const dojoMod = await loadMod(path.join(appDir, 'plugins', 'sim', 'frontend', 'dojo_view.js'));
  const fakeApi = { get: async () => ({}), post: async () => ({}) };
  const kView = dojoMod.namespace.createDojoView({ container: { innerHTML: '', querySelector: () => null }, api: fakeApi, fixedMode: 'kline' });
  const iView = dojoMod.namespace.createDojoView({ container: { innerHTML: '', querySelector: () => null }, api: fakeApi, fixedMode: 'intraday' });
  assert.equal(typeof kView.load, 'function');
  assert.equal(typeof iView.load, 'function');
  kView.destroy();
  iView.destroy();
});
