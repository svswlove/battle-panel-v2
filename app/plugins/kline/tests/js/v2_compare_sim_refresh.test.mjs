// K线 v2 多股并列模式（compare_view）回放时钟零闪烁同步刷新单测（Node 原生 node:test，零浏览器/零网络）。
import test from 'node:test';
import assert from 'node:assert/strict';

const CMP_URL = new URL('../../frontend/v2/compare_view.js?v=0.9.72', import.meta.url);
const ADDONS_URL = new URL('../../frontend/v2/host_addons.js?v=0.9.72', import.meta.url);

function makeFakeCanvasCtx() {
  const ops = [];
  const base = {
    ops,
    clearRect() { ops.push('clear'); },
    stroke() { ops.push('stroke'); },
    measureText(s) { return { width: String(s || '').length * 6 }; },
    createLinearGradient() { return { addColorStop() {} }; },
    globalAlpha: 1, strokeStyle: '', fillStyle: '', lineWidth: 1, lineJoin: 'miter',
    font: '', textAlign: 'left', textBaseline: 'top',
  };
  return new Proxy(base, {
    get(target, prop) {
      if (prop in target) return target[prop];
      return () => {};
    },
  });
}

function makeClassList(el) {
  const set = new Set();
  return {
    add(...cs) { cs.forEach((c) => c && set.add(c)); el._syncCls(); },
    remove(...cs) { cs.forEach((c) => set.delete(c)); el._syncCls(); },
    toggle(c, force) {
      const on = force === undefined ? !set.has(c) : !!force;
      if (on) set.add(c); else set.delete(c);
      el._syncCls();
      return on;
    },
    contains(c) { return set.has(c); },
    _set: set,
  };
}

function makeEl(tag, doc) {
  const listeners = new Map();
  const el = {
    tagName: String(tag || 'DIV').toUpperCase(),
    ownerDocument: doc,
    parentNode: null,
    children: [],
    dataset: {},
    style: { cssText: '' },
    hidden: false,
    textContent: '',
    title: '',
    width: 300,
    height: 180,
    clientWidth: 300,
    clientHeight: 180,
    _attrs: new Map(),
    _html: '',
    _ctx: null,
    _syncCls() { this._className = Array.from(this.classList._set).join(' '); },
    set className(v) {
      this.classList._set.clear();
      String(v || '').split(/\s+/).filter(Boolean).forEach((c) => this.classList._set.add(c));
      this._className = String(v || '');
    },
    get className() { return this._className || ''; },
    setAttribute(k, v) { this._attrs.set(k, String(v)); },
    getAttribute(k) { return this._attrs.has(k) ? this._attrs.get(k) : null; },
    append(...nodes) { nodes.forEach((n) => this.appendChild(n)); },
    appendChild(n) { if (!n) return n; n.parentNode = this; this.children.push(n); return n; },
    removeChild(n) { const i = this.children.indexOf(n); if (i >= 0) this.children.splice(i, 1); n.parentNode = null; return n; },
    contains(t) { if (t === this) return true; return this.children.some((c) => c.contains && c.contains(t)); },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, new Set()); listeners.get(t).add(fn); },
    removeEventListener(t, fn) { listeners.get(t)?.delete(fn); },
    dispatchEvent(ev) {
      const set = listeners.get(ev.type);
      if (set) Array.from(set).forEach((fn) => fn(ev));
      return true;
    },
    getBoundingClientRect() { return { left: 0, top: 0, width: 300, height: 180, right: 300, bottom: 180 }; },
    getContext() { if (!this._ctx) this._ctx = makeFakeCanvasCtx(); return this._ctx; },
    closest(sel) {
      let cur = this;
      while (cur) {
        if (matchesSel(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const ch of n.children || []) {
          if (matchesSel(ch, sel)) out.push(ch);
          walk(ch);
        }
      };
      walk(this);
      return out;
    },
  };
  el.classList = makeClassList(el);
  Object.defineProperty(el, 'innerHTML', {
    get() { return el._html; },
    set(val) {
      el._html = String(val || '');
      el.children = [];
      if (el.classList.contains('klv2-cmp-grid') && el._html.includes('klv2-cmp-card')) {
        const re = /data-code="([^"]+)"/g;
        let m;
        while ((m = re.exec(el._html)) !== null) {
          const code = m[1];
          const card = makeEl('div', doc);
          card.className = 'klv2-cmp-card' + (el._html.includes(`is-focus" data-code="${code}"`) ? ' is-focus' : '');
          card.dataset.code = code;
          const badge = makeEl('span', doc); badge.className = 'klv2-cmp-badge'; badge.hidden = true;
          const px = makeEl('span', doc); px.className = 'klv2-cmp-px';
          const pct = makeEl('span', doc); pct.className = 'klv2-cmp-pct';
          const star = makeEl('button', doc); star.setAttribute('data-cmp-star', '1');
          const plot = makeEl('div', doc); plot.className = 'klv2-cmp-plot';
          const cv = makeEl('canvas', doc); cv.className = 'klv2-cmp-cv';
          const cur = makeEl('span', doc); cur.className = 'klv2-cmp-cur';
          const ro = makeEl('div', doc); ro.className = 'klv2-cmp-ro'; ro.hidden = true;
          const msg = makeEl('div', doc); msg.className = 'klv2-cmp-msg';
          const tm = makeEl('div', doc); tm.className = 'klv2-cmp-time'; tm.hidden = true;
          plot.append(cv, cur, ro, msg);
          card.append(badge, px, pct, star, plot, tm);
          el.appendChild(card);
        }
      } else if (el._html.includes('data-cmp-refresh')) {
        const rb = makeEl('button', doc); rb.setAttribute('data-cmp-refresh', '1');
        el.appendChild(rb);
      }
    },
  });
  return el;
}

function matchesSel(el, sel) {
  if (!el || !sel) return false;
  if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
  const attr = /^\[([^\]]+)\]$/.exec(sel);
  if (attr) return el.getAttribute(attr[1]) != null;
  return false;
}

function makeFakeEnv() {
  const winListeners = new Map();
  let replayFlag = false;
  const win = {
    innerWidth: 1440,
    innerHeight: 900,
    devicePixelRatio: 1,
    __v2SimShell: { isReplay: () => replayFlag },
    setReplay(on) { replayFlag = !!on; },
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, new Set()); winListeners.get(t).add(fn); },
    removeEventListener(t, fn) { winListeners.get(t)?.delete(fn); },
    listenerCount(t) { return winListeners.get(t)?.size || 0; },
    dispatchSimClock(detail) {
      const promises = [];
      const d = Object.assign({}, detail || {});
      Object.defineProperty(d, '_track', { value: (p) => { if (p && typeof p.then === 'function') promises.push(p); }, enumerable: false });
      const ev = { type: 'panel:sim-clock-change', detail: d };
      Array.from(winListeners.get('panel:sim-clock-change') || []).forEach((fn) => fn(ev));
      return Promise.all(promises);
    },
    getComputedStyle() {
      return {
        getPropertyValue(k) {
          const map = { '--up': '#e11d48', '--down': '#059669', '--fg': '#111111', '--dim': '#666666', '--grid': '#cccccc', '--line': '#dddddd', '--warn': '#d97706', '--accent': '#2563eb', '--bg': '#ffffff', '--card': '#fafafa' };
          return map[k] || '#888888';
        },
      };
    },
  };
  const doc = {
    defaultView: win,
    hidden: false,
    documentElement: makeEl('html', null),
    body: null,
    createElement(tag) { return makeEl(tag, doc); },
    addEventListener() {},
    removeEventListener() {},
  };
  doc.documentElement.ownerDocument = doc;
  doc.body = makeEl('body', doc);
  const stage = makeEl('div', doc);
  doc.body.appendChild(stage);
  return { win, doc, stage };
}

function makeIntradayPayload(date, pre, pts) {
  return {
    ok: true,
    date,
    prev_close: pre,
    pre_close: pre,
    points: pts.map(([t, close, vol, amt]) => ({ t, close, avg: close, volume: vol || 1000, amount: amt || close * 1000 })),
    auction: [],
  };
}

const { createCompareView } = await import(CMP_URL.href);
const { bindSimClockRefresh } = await import(ADDONS_URL.href);

test('同日回放分钟推进：精准失效可见 pageCodes live 缓存、零 DOM 重建、零加载遮罩、保留焦点与十字线并原地更新读数', async () => {
  const { win, stage } = makeFakeEnv();
  win.setReplay(true);

  let step = 0;
  const invLiveCodes = [];
  let invAllCount = 0;
  const intradayCalls = [];
  const baseCalls = [];
  const busyEvents = [];

  const cache = {
    abortScope() {},
    invalidateLive(code) { invLiveCodes.push(code); },
    invalidate() { invAllCount += 1; },
    async getIntraday(code, opts) {
      intradayCalls.push({ code, opts });
      const basePx = code === '000001.SZ' ? 10 : (code === '600519.SH' ? 100 : 50);
      const pts = [['09:30', basePx * 1.01, 1000, basePx * 1000]];
      if (step >= 1) pts.push(['09:31', basePx * 1.03, 1500, basePx * 1500]);
      return makeIntradayPayload('20261201', basePx, pts);
    },
    async getVolBaseline(code) {
      baseCalls.push(code);
      return { cumAmt: new Array(241).fill(10000), cumVol: new Array(241).fill(1000), hasAmount: true };
    },
    async getBatchScores() { return { available: false, map: {} }; },
  };

  const store = { get: () => ({ code: '600519.SH', volDiffOn: true, volDiffBase: 'prev' }), on: () => () => {} };
  const cmp = createCompareView(stage, store, cache, { onProgress: (b) => busyEvents.push(b) });

  await cmp.mount([
    { code: '000001.SZ', name: '平安银行' },
    { code: '600519.SH', name: '贵州茅台' },
    { code: '300750.SZ', name: '宁德时代' },
  ], { focusCode: '600519.SH', period: 'intraday' });

  const gridEl = stage.querySelector('.klv2-cmp-grid');
  const cardsBefore = gridEl.querySelectorAll('.klv2-cmp-card');
  assert.equal(cardsBefore.length, 3);
  assert.equal(cardsBefore[0].querySelector('.klv2-cmp-px').textContent, '10.10');
  assert.equal(cardsBefore[1].classList.contains('is-focus'), true, '焦点卡片初始高亮');

  // 模拟用户在第 0 个单元格移动十字线
  const plot0 = cardsBefore[0].querySelector('.klv2-cmp-plot');
  gridEl.dispatchEvent({ type: 'pointermove', target: plot0, clientX: 60 });
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(cardsBefore[0].classList.contains('is-cur'), true, '十字线激活');

  const busyTrueBefore = busyEvents.filter(Boolean).length;
  intradayCalls.length = 0;

  // 触发同日分钟推进
  step = 1;
  await win.dispatchSimClock({ dateChanged: false, timeChanged: true, revealChanged: false });

  assert.deepEqual(invLiveCodes, ['000001.SZ', '600519.SH', '300750.SZ'], '同日仅精准失效当前可见 pageCodes 的 live 缓存');
  assert.equal(invAllCount, 0, '同日不清空全量缓存');
  assert.equal(intradayCalls.length, 3);
  assert.ok(intradayCalls.every((c) => c.opts.softLive === true && c.opts.force === false), '同日走 softLive 软拉取');
  assert.equal(busyEvents.filter(Boolean).length, busyTrueBefore, '同日步进绝不触发加载遮罩');

  const cardsAfter = gridEl.querySelectorAll('.klv2-cmp-card');
  assert.equal(cardsAfter[0], cardsBefore[0], '单元格 DOM 绝不重建');
  assert.equal(cardsAfter[1], cardsBefore[1], '单元格 DOM 绝不重建');
  assert.equal(cardsAfter[1].classList.contains('is-focus'), true, '焦点卡片保持不丢失');
  assert.equal(cardsAfter[0].classList.contains('is-cur'), true, '十字线保持不跳丢');

  // 移开指针看最新读数已更新到 09:31（10.30 / +3.00%）
  gridEl.dispatchEvent({ type: 'pointerleave' });
  assert.equal(cardsAfter[0].querySelector('.klv2-cmp-px').textContent, '10.30');
  assert.equal(cardsAfter[0].querySelector('.klv2-cmp-pct').textContent, '+3.00%');

  cmp.unmount();
});

test('跨日与破壁揭晓：失效完整缓存并刷新当前页（含分时量比基准）', async () => {
  const { win, stage } = makeFakeEnv();
  win.setReplay(true);

  let curDate = '20261201';
  let curPx = 10.20;
  let invAllCount = 0;
  const baseCalls = [];

  const cache = {
    abortScope() {},
    invalidateLive() {},
    invalidate() { invAllCount += 1; },
    async getIntraday() { return makeIntradayPayload(curDate, 10, [['09:30', curPx, 1000, 10200]]); },
    async getVolBaseline(code, d8) { baseCalls.push(code + '@' + d8); return { cumAmt: new Array(241).fill(10000), cumVol: new Array(241).fill(1000), hasAmount: true }; },
    async getBatchScores() { return { available: false, map: {} }; },
  };
  const store = { get: () => ({ code: '000001.SZ', volDiffOn: true, volDiffBase: 'prev' }), on: () => () => {} };
  const cmp = createCompareView(stage, store, cache, {});
  await cmp.mount([{ code: '000001.SZ', name: '平安银行' }], { period: 'intraday' });

  const cardBefore = stage.querySelector('.klv2-cmp-card');
  baseCalls.length = 0;

  // 1) 跨日
  curDate = '20261202'; curPx = 10.80;
  await win.dispatchSimClock({ dateChanged: true, timeChanged: true, revealChanged: false });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(invAllCount, 1, '跨日触发完整缓存失效');
  assert.equal(stage.querySelector('.klv2-cmp-card'), cardBefore, '跨日亦不重建单元格 DOM');
  assert.equal(cardBefore.querySelector('.klv2-cmp-px').textContent, '10.80');
  assert.ok(baseCalls.includes('000001.SZ@20261202'), '跨日重拉新交易日量比基准');

  // 2) 破壁揭晓（revealChanged: true）
  curPx = 10.95;
  await win.dispatchSimClock({ dateChanged: false, timeChanged: false, revealChanged: true });
  assert.equal(invAllCount, 2, '破壁揭晓触发完整缓存失效');
  assert.equal(cardBefore.querySelector('.klv2-cmp-px').textContent, '10.95');

  cmp.unmount();
});

test('单飞合并（2x/Turbo 快速步进）：中间过期请求被合并，绝不丢尾帧', async () => {
  const { win, stage } = makeFakeEnv();
  win.setReplay(true);

  let wave = 0;
  let clockMinute = 30;
  const seenMinutes = [];
  const gates = [];

  const cache = {
    abortScope() {},
    invalidateLive() {},
    invalidate() {},
    getIntraday() {
      const m = clockMinute;
      if (wave === 0) return Promise.resolve(makeIntradayPayload('20261201', 10, [['09:30', 10.0, 1000, 10000]]));
      seenMinutes.push(m);
      return new Promise((resolve) => {
        gates.push(() => resolve(makeIntradayPayload('20261201', 10, [['09:' + m, 10 + m * 0.01, 1000, 10000]])));
      });
    },
    async getVolBaseline() { return null; },
    async getBatchScores() { return { available: false, map: {} }; },
  };
  const store = { get: () => ({ code: '000001.SZ', volDiffOn: false }), on: () => () => {} };
  const cmp = createCompareView(stage, store, cache, {});
  await cmp.mount([{ code: '000001.SZ', name: '平安银行' }], { period: 'intraday' });
  wave = 1;

  // 连续触发 4 次快速步进（31 -> 32 -> 33 -> 34），首波挂起中
  clockMinute = 31; const p1 = win.dispatchSimClock({ dateChanged: false, revealChanged: false });
  clockMinute = 32; const p2 = win.dispatchSimClock({ dateChanged: false, revealChanged: false });
  clockMinute = 33; const p3 = win.dispatchSimClock({ dateChanged: false, revealChanged: false });
  clockMinute = 34; const p4 = win.dispatchSimClock({ dateChanged: false, revealChanged: false });

  assert.equal(gates.length, 1, '首波执行期间不会并发堆积后续请求');
  gates.shift()(); // 放行 09:31
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(gates.length, 1, '首波结束后仅补跑一次尾帧');
  gates.shift()(); // 放行尾帧 09:34
  await Promise.all([p1, p2, p3, p4]);

  assert.deepEqual(seenMinutes, [31, 34], '中间 32/33 被单飞合并，尾帧 34 必达');
  assert.equal(stage.querySelector('.klv2-cmp-px').textContent, '10.34');

  cmp.unmount();
});

test('回放态暂停实盘 liveTimer、退出恢复，unmount 彻底清理监听器与定时器', async () => {
  const { win, stage } = makeFakeEnv();
  const origSet = globalThis.setInterval;
  const origClr = globalThis.clearInterval;
  const activeTimers = new Set();
  let nextId = 100;
  globalThis.setInterval = (fn, ms) => { const id = ++nextId; activeTimers.add(id); return id; };
  globalThis.clearInterval = (id) => { activeTimers.delete(id); };

  try {
    let fetchCount = 0;
    const cache = {
      abortScope() {}, invalidateLive() {}, invalidate() {},
      async getIntraday() { fetchCount += 1; return makeIntradayPayload('20261201', 10, [['09:30', 10.1, 1000, 10100]]); },
      async getVolBaseline() { return null; },
      async getBatchScores() { return { available: false, map: {} }; },
    };
    const store = { get: () => ({ code: '000001.SZ', volDiffOn: false }), on: () => () => {} };
    const cmp = createCompareView(stage, store, cache, {});

    // 1. 实盘挂载 -> 启动 liveTimer
    win.setReplay(false);
    await cmp.mount([{ code: '000001.SZ', name: '平安银行' }], { period: 'intraday' });
    assert.equal(activeTimers.size, 1, '实盘态分时模式启动 liveTimer');
    assert.equal(win.listenerCount('panel:sim-clock-change'), 1);

    // 2. 进入回放 -> 暂停 liveTimer
    win.setReplay(true);
    await win.dispatchSimClock({ dateChanged: true, revealChanged: false });
    assert.equal(activeTimers.size, 0, '进入回放态暂停实盘 liveTimer');

    // 3. 退出回放 -> 恢复 liveTimer
    win.setReplay(false);
    await win.dispatchSimClock({ dateChanged: true, revealChanged: false });
    assert.equal(activeTimers.size, 1, '退出回放态恢复实盘 liveTimer');

    // 4. unmount -> 彻底清理定时器与监听器
    cmp.unmount();
    assert.equal(activeTimers.size, 0, 'unmount 清理 liveTimer');
    assert.equal(win.listenerCount('panel:sim-clock-change'), 0, 'unmount 移除 sim-clock 监听器');

    const before = fetchCount;
    await win.dispatchSimClock({ dateChanged: false, revealChanged: false });
    assert.equal(fetchCount, before, 'unmount 后不再响应 sim-clock 事件');
  } finally {
    globalThis.setInterval = origSet;
    globalThis.clearInterval = origClr;
  }
});

test('host_addons::bindSimClockRefresh 在 compare 模式下跳过重复 loadCurrent，single 模式正常触发并透传 _track', async () => {
  const { win } = makeFakeEnv();
  let mode = 'compare';
  let syncCalls = 0;
  let loadCalls = 0;
  const chrome = { syncAll: () => { syncCalls += 1; } };
  const dataCache = { invalidateLive() {}, invalidate() {} };
  const drawers = { quote: { refresh() {} }, order: { refresh() {} }, f10: { refresh() {} } };

  const unsub = bindSimClockRefresh({
    win, chrome, dataCache, drawers,
    stNow: () => ({ open: true, code: '000001.SZ', viewMode: mode, rightDrawerOpen: false }),
    isDestroyed: () => false,
    loadCurrent: async () => { loadCalls += 1; },
  });

  await win.dispatchSimClock({ dateChanged: false, revealChanged: false });
  assert.equal(syncCalls, 1);
  assert.equal(loadCalls, 0, 'compare 模式由 compare_view 独占处理，bindSimClockRefresh 不重复调 loadCurrent');

  mode = 'single';
  await win.dispatchSimClock({ dateChanged: false, revealChanged: false });
  assert.equal(syncCalls, 2);
  assert.equal(loadCalls, 1, 'single 模式正常走 loadCurrent 软刷新');

  unsub();
  assert.equal(win.listenerCount('panel:sim-clock-change'), 0);
});

test('分页与 K 线周期：第 2 页同日推进仅失效第 2 页可见股且页码不跳丢；日线周期透传 softLive', async () => {
  const { win, stage } = makeFakeEnv();
  win.setReplay(true);

  const invLiveCodes = [];
  const candleCalls = [];
  const codes = Array.from({ length: 10 }, (_, i) => ({ code: `60000${i}.SH`, name: `股${i}` }));

  const cache = {
    abortScope() {},
    invalidateLive(c) { invLiveCodes.push(c); },
    invalidate() {},
    async getIntraday(code) { return makeIntradayPayload('20261201', 10, [['09:30', 10.2, 1000, 10200]]); },
    async getCandle(code, p, opts) {
      candleCalls.push({ code, p, opts });
      return { bars: [{ date: '20261201', open: 10, high: 11, low: 9.8, close: 10.5, volume: 1000, amount: 10500 }] };
    },
    async getVolBaseline() { return null; },
    async getBatchScores() { return { available: false, map: {} }; },
  };
  const store = { get: () => ({ code: '600000.SH', volDiffOn: false }), on: () => () => {} };
  const cmp = createCompareView(stage, store, cache, {});
  await cmp.mount(codes, { period: 'intraday' });

  // 翻到第 2 页（默认每页 6 只 -> 第 2 页为 600006..600009）
  assert.equal(cmp.pageBy(1), true);
  await new Promise((r) => setTimeout(r, 15));
  const page2Before = stage.querySelectorAll('.klv2-cmp-card').map((c) => c.dataset.code);
  assert.equal(page2Before.length, 4);

  invLiveCodes.length = 0;
  await win.dispatchSimClock({ dateChanged: false, revealChanged: false });
  assert.deepEqual(invLiveCodes, page2Before, '仅失效第 2 页当前可见标的，不碰第 1 页');
  assert.deepEqual(stage.querySelectorAll('.klv2-cmp-card').map((c) => c.dataset.code), page2Before, '页码与可见标的保持不变');

  // 切到日线周期，确认同日推进给 getCandle 透传 softLive: true
  cmp.setPeriod('d');
  await new Promise((r) => setTimeout(r, 15));
  candleCalls.length = 0;
  await win.dispatchSimClock({ dateChanged: false, revealChanged: false });
  assert.equal(candleCalls.length, page2Before.length);
  assert.ok(candleCalls.every((x) => x.p === 'd' && x.opts.softLive === true), '日线周期同日推进透传 softLive: true');

  cmp.unmount();
});
