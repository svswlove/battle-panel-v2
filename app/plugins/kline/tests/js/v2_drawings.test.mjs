/**
 * K线 v2 划线工具与毛玻璃样式系统单测（Node 原生测试，零 DOM 依赖）。
 * 运行：node --test app/plugins/kline/tests/js/v2_drawings.test.mjs
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { DRAW_TOOLS, createDrawingController } from '../../frontend/v2/drawings.js?v=0.9.68';
import {
  DRAW_ACT_SVGS, DRAW_TOOL_SVGS, buildFibLevels, buildRangeInfoHtml, calcVpProfile, paintRangeVpGlass, vpStyleConfig,
} from '../../frontend/v2/drawings_ui.js?v=0.9.68';
import { enhanceDrawingScenes } from '../../frontend/v2/drawings_craft.js?v=0.9.68';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const V2_DIR = path.resolve(HERE, '../../frontend/v2');

function makePal() {
  return {
    isDark: true, accent: 'royalblue', warn: 'gold', up: 'crimson', down: 'seagreen',
    purple: 'mediumpurple', cyan: 'cyan', mfOrange: 'darkorange', fg: 'white', dim: 'gray',
    card2: 'dimgray', line: 'slategray',
  };
}

test('DRAW_TOOLS: 10 tools with crisp SVG icons, zero raw emojis & preserved legacy IDs', () => {
  assert.equal(DRAW_TOOLS.length, 10);
  const ids = DRAW_TOOLS.map((t) => t.id);
  for (const req of ['trend-line', 'hsegment', 'horizontal-ray', 'ray', 'parallel-channel', 'rectangle', 'pct-line', 'trend-angle', 'text', 'fixed-range-volume-profile']) {
    assert.ok(ids.includes(req), `missing tool ${req}`);
    assert.ok(DRAW_TOOL_SVGS[req]?.includes('<svg '), `${req} must use SVG icon`);
  }
  DRAW_TOOLS.forEach((t) => {
    assert.ok(t.icon.includes('<svg ') && t.icon.includes('currentColor'), `${t.id} icon must be theme-adaptive SVG`);
    assert.ok(t.group === 'line' || t.group === 'zone' || t.group === 'note');
  });
  for (const act of ['label', 'magnet', 'pin', 'undo', 'visible', 'visible-off', 'clear', 'collapse', 'expand', 'lock']) {
    assert.ok(DRAW_ACT_SVGS[act]?.includes('<svg '), `missing action SVG: ${act}`);
  }
});

test('buildFibLevels & vpStyleConfig: Fib/Pct presets and amber POC + dashed VAH/VAL', () => {
  const pal = makePal();
  const fib = buildFibLevels('fib', pal, pal.accent);
  assert.deepEqual(fib.map((l) => l.coeff), [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]);
  assert.equal(fib[2].color, pal.warn, '38.2% golden level highlighted with pal.warn');
  assert.equal(fib[4].color, pal.warn, '61.8% golden level highlighted with pal.warn');

  const pct = buildFibLevels('pct', pal, pal.accent);
  assert.deepEqual(pct.map((l) => l.coeff), [0, 0.25, 0.333, 0.5, 0.667, 1]);
  assert.equal(pct[3].color, pal.warn, '50% midline highlighted with pal.warn');

  const vp = vpStyleConfig('fixed-range-volume-profile', [{ price: 10 }, { price: 12 }], {}, pal, () => 48, null);
  assert.equal(vp.poc.color, pal.warn, 'VP POC must use amber pal.warn');
  assert.equal(vp.poc.style, 'solid');
  assert.equal(vp.vah.style, 'dashed');
  assert.equal(vp.val.style, 'dashed');
  assert.equal(vp.rows, 48);
});

test('paintRangeVpGlass: balanced canvas state with linear gradient bars and amber POC', () => {
  const pal = makePal();
  const ops = []; const stack = [];
  const ctx = {
    globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textAlign: '',
    save() { stack.push(this.globalAlpha); },
    restore() { this.globalAlpha = stack.pop(); },
    setTransform() {}, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, clip() {}, rect() {},
    setLineDash(d) { ops.push({ op: 'dash', d }); },
    createLinearGradient(x0, y0, x1, y1) { const stops = []; const g = { stops, addColorStop(t, c) { stops.push([t, c]); } }; ops.push({ op: 'grad', g }); return g; },
    fillRect(x, y, w, h) { ops.push({ op: 'fillRect', col: this.fillStyle, a: this.globalAlpha }); },
    stroke() { ops.push({ op: 'stroke', col: this.strokeStyle, a: this.globalAlpha }); },
    arc() { ops.push({ op: 'arc' }); },
    fill() { ops.push({ op: 'fill' }); },
    fillText(t) { ops.push({ op: 'text', t, col: this.fillStyle }); },
  };
  const cv = { width: 0, height: 0, getContext: () => ctx };
  const rBox = { querySelector: () => cv };
  const okHalf = paintRangeVpGlass(rBox, {
    rows: 4, up: [10, 50, 30, 5], dn: [5, 20, 40, 10], maxV: 70,
    pLo: 10, pHi: 14, poc: 12.1, vah: 13.0, val: 11.2, vaFrom: 1, vaTo: 2,
  }, 240, 160, pal, 0.5);
  assert.equal(okHalf, true);
  assert.equal(stack.length, 0);
  assert.equal(ctx.globalAlpha, 1);

  const ok = paintRangeVpGlass(rBox, {
    rows: 4, up: [10, 50, 30, 5], dn: [5, 20, 40, 10], maxV: 70,
    pLo: 10, pHi: 14, poc: 12.1, vah: 13.0, val: 11.2, vaFrom: 1, vaTo: 2,
  }, 240, 160, pal, 1);
  assert.equal(ok, true);
  assert.equal(stack.length, 0);
  assert.equal(ctx.globalAlpha, 1);
  assert.ok(ops.some((o) => o.op === 'grad'), 'range VP bars use horizontal fade gradients');
  assert.ok(ops.some((o) => o.op === 'stroke' && o.col === pal.warn), 'POC line uses pal.warn');
  assert.ok(ops.some((o) => o.op === 'arc'), 'POC line renders anchor orb');

  const prof = calcVpProfile([
    { open: 10, high: 12, low: 9.8, close: 11.5, volume: 1000 },
    { open: 11.5, high: 13.2, low: 11, close: 12.8, volume: 1600 },
  ], { lo: 9.8, hi: 13.2 }, 12);
  assert.ok(prof && prof.poc >= 9.8 && prof.poc <= 13.2);
  const html = buildRangeInfoHtml([
    { open: 10, high: 12, low: 9.8, close: 11.5, volume: 1000, amount: 1.2e8 },
    { open: 11.5, high: 13.2, low: 11, close: 12.8, volume: 1600, amount: 2.1e8 },
  ], 0, 1, prof, (v) => String(v), (a) => String(a), '测试提示文案');
  assert.ok(html.includes('区间筹码') && html.includes('klv2-ri-up') && html.includes('主峰 POC') && html.includes('70% VA') && html.includes('测试提示文案'));
});

test('createDrawingController: symGroup persistence, hsegment lock, undo/redo, pin & clone', () => {
  const listeners = { add: [], update: [], change: [], remove: [], textEdit: [] };
  let seq = 0; let dmInst = null;
  class MockDM {
    constructor() { this.list = []; this.pending = []; this.cursor = null; this.spec = null; this.coords = { timeToBarIndex: (t) => t, barIndexToTime: (i) => i }; dmInst = this; }
    on(ev, fn) { (listeners[ev] || (listeners[ev] = [])).push(fn); return () => {}; }
    shown() { return true; }
    setTool(k) { this.spec = k ? { kind: k } : null; }
    setMagnet() {}
    redraw() {}
    paneSize() { return { w: 600, h: 360 }; }
    drawings() { return this.list; }
    get(id) { return this.list.find((d) => d.id === id) || null; }
    add(d) {
      const n = Object.assign({ id: 'd' + (++seq), style: {} }, d);
      this.list = [...this.list, n];
      listeners.add.forEach((fn) => fn(n));
      listeners.change.forEach((fn) => fn());
      return n.id;
    }
    update(nx) {
      const prev = this.get(nx.id);
      if (!prev) return;
      this.list = this.list.map((d) => (d.id === nx.id ? nx : d));
      listeners.update.forEach((fn) => fn(nx, prev));
      listeners.change.forEach((fn) => fn());
    }
    remove(id) {
      const prev = this.get(id);
      if (!prev) return;
      this.list = this.list.filter((d) => d.id !== id);
      listeners.remove.forEach((fn) => fn(prev));
      listeners.change.forEach((fn) => fn());
    }
    clear() { this.list = []; }
    exportJSON() { return JSON.stringify(this.list); }
    importJSON(s) { this.list = JSON.parse(s || '[]'); }
    destroy() {}
  }

  const prevWin = globalThis.window; const prevDoc = globalThis.document;
  const vpSpec = { kind: 'fixed-range-volume-profile', pointCount: 2, isBbox: true };
  globalThis.window = { LightweightChartsDrawing: { DrawingManager: MockDM, OVERLAY_SPECS: { 'fixed-range-volume-profile': vpSpec }, defaultStyleFor: () => ({}), setDefaultStyleOverride() {} } };
  const makeEl = () => ({ style: {}, className: '', classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, dataset: {}, hidden: false, setAttribute() {}, addEventListener() {}, removeEventListener() {}, append() {}, remove() {}, querySelector: () => null, getBoundingClientRect: () => ({ left: 0, top: 0, width: 600, height: 360 }) });
  globalThis.document = { createElement: makeEl, createElementNS: () => makeEl(), addEventListener() {}, removeEventListener() {}, getElementById: () => null };
  try {
    let histEvents = 0;
    const fakeStore = { get: () => ({ code: '603893.SH', period: 'd', isTi: false }), on: () => () => {}, syncAnnotations() {} };
    const ctrl = createDrawingController(fakeStore, null, null, { onHistoryChange: () => { histEvents += 1; } });
    const pane = makeEl();
    const bars = [
      { time: 10, open: 20, high: 24, low: 18, close: 22, volume: 100 },
      { time: 20, open: 22, high: 26, low: 20, close: 25, volume: 150 },
    ];
    const attached = ctrl.attach({ chart: { timeScale: () => ({}), panes: () => [{ getHeight: () => 360 }] }, candleSeries: {}, bars, containerEl: pane }, pane);
    assert.equal(attached, true);
    assert.equal(vpSpec.isBbox, false, 'attach() must disable isBbox on fixed-range-volume-profile so handles never flip');

    // 0) gestureEnd normalizes right-to-left VP points to t0 <= t1 with mid-price handles
    const vpid = dmInst.add({ kind: 'fixed-range-volume-profile', points: [{ time: 20, price: 26 }, { time: 10, price: 18 }], style: {} });
    (listeners.gestureEnd || []).forEach((fn) => fn());
    const normVp = dmInst.get(vpid);
    assert.equal(normVp.points[0].time, 10, 'VP left anchor must stay at t0');
    assert.equal(normVp.points[1].time, 20, 'VP right anchor must stay at t1');
    assert.equal(normVp.points[0].price, 22, 'VP anchors must sit cleanly at range mid-price');
    assert.equal(normVp.points[1].price, 22);
    dmInst.clear();

    // 1) hsegment strictly snaps horizontally when one endpoint price changes
    const hid = dmInst.add({ kind: 'trend-line', __ddTool: 'hsegment', points: [{ time: 10, price: 20 }, { time: 20, price: 20 }], style: {} });
    dmInst.update(Object.assign({}, dmInst.get(hid), { points: [{ time: 10, price: 20 }, { time: 20, price: 25 }] }));
    assert.equal(dmInst.get(hid).points[0].price, 25, 'hsegment must keep both endpoints strictly horizontal');
    assert.equal(dmInst.get(hid).points[1].price, 25);

    // 2) Undo & Redo restore prior drawing states cleanly
    assert.equal(ctrl.canUndo(), true);
    assert.ok(histEvents >= 1);
    assert.equal(ctrl.undo(), true);
    assert.equal(dmInst.get(hid).points[0].price, 20);
    assert.equal(ctrl.redo(), true);
    assert.equal(dmInst.get(hid).points[0].price, 25);

    // 3) Clone & lock toggle
    ctrl.updateDrawing(hid, { locked: true });
    assert.equal(dmInst.get(hid).locked, true);
    ctrl.cloneDrawing(hid);
    assert.equal(dmInst.drawings().length, 2, 'cloneDrawing must duplicate drawing');
    assert.equal(dmInst.drawings()[1].locked, false, 'cloned drawing starts unlocked');

    // 4) symGroup rebuilds symmetry link across save/loadForCode
    dmInst.clear();
    const a1 = dmInst.add({ kind: 'ray', __ddTool: 'trend-angle', symGroup: 'sg_1', points: [{ time: 10, price: 100 }, { time: 15, price: 110 }], style: {} });
    const a2 = dmInst.add({ kind: 'ray', __ddTool: 'trend-angle', symGroup: 'sg_1', points: [{ time: 10, price: 100 }, { time: 5, price: 110 }], style: {} });
    ctrl.saveForCode('603893.SH');
    ctrl.loadForCode('603893.SH');
    assert.equal(dmInst.drawings().length, 2);
    // Updating lock on one arm propagates to both arms via rebuilt symGroup!
    ctrl.updateDrawing(a1, { locked: true });
    assert.equal(dmInst.get(a1).locked, true);
    assert.equal(dmInst.get(a2).locked, true, 'symGroup link must survive reload');

    // 5) Pin continuous-draw mode
    assert.equal(ctrl.setPin(true), true);
    assert.equal(ctrl.setPin(false), false);
    ctrl.destroy();
  } finally {
    if (prevWin === undefined) delete globalThis.window; else globalThis.window = prevWin;
    if (prevDoc === undefined) delete globalThis.document; else globalThis.document = prevDoc;
  }
});

test('right-click range VP: persists on pan/outside-click, tracks chart pan, dismisses only on VP click or period/page change', () => {
  const prevWin = globalThis.window; const prevDoc = globalThis.document;
  const hostEv = {}; const docEv = {}; const storeEv = {}; let rangeCb = null;
  let panOffset = 0;
  const makeEl = (tag) => {
    const cls = new Set(); const children = []; const evMap = {};
    const el = {
      tagName: tag || 'DIV', id: '', style: {}, className: '', dataset: {}, hidden: false, clientWidth: 600, clientHeight: 360,
      classList: { add: (...a) => a.forEach((c) => cls.add(c)), remove: (...a) => a.forEach((c) => cls.delete(c)), toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)), contains: (c) => cls.has(c) },
      setAttribute() {}, addEventListener(ev, fn) { (evMap[ev] || (evMap[ev] = [])).push(fn); if (el === pane) (hostEv[ev] || (hostEv[ev] = [])).push(fn); }, removeEventListener() {},
      _ev: evMap, closest(sel) { return sel === '#kVpLock' && el.id === 'kVpLock' ? el : null; },
      append(...els) { children.push(...els); }, appendChild(c) { children.push(c); return c; }, remove() {},
      querySelector(sel) { return sel === 'canvas' ? children.find((c) => c.tagName === 'canvas') || null : null; },
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 600, height: 360 }),
      getContext: () => ({ setTransform() {}, clearRect() {}, save() {}, restore() {}, beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, fill() {}, stroke() {}, fillRect() {}, arc() {}, setLineDash() {}, fillText() {}, clip() {}, rect() {}, createLinearGradient: () => ({ addColorStop() {} }) }),
    };
    return el;
  };
  const pane = makeEl('DIV');
  const createdEls = [];
  globalThis.document = {
    createElement: (t) => { const e = makeEl(t); createdEls.push(e); return e; },
    createElementNS: () => makeEl('svg'),
    addEventListener(ev, fn) { (docEv[ev] || (docEv[ev] = [])).push(fn); },
    removeEventListener() {},
    getElementById: () => null,
  };
  let dmRef = null;
  class MinDM {
    constructor() { this.list = []; this.pending = []; this.cursor = null; dmRef = this; }
    on() { return () => {}; } shown() { return true; } setTool() {} setMagnet() {} redraw() {}
    paneSize() { return { w: 600, h: 360 }; } panePoint(e) { return { x: e.clientX, y: e.clientY }; } hitTopmost() { return null; }
    add(d) { const n = Object.assign({ id: 'd' + (this.list.length + 1), style: {} }, d); this.list.push(n); return n.id; }
    drawings() { return this.list; } clear() { this.list = []; } exportJSON() { return JSON.stringify(this.list); } destroy() {}
  }
  globalThis.window = {
    LightweightChartsDrawing: {
      DrawingManager: MinDM, OVERLAY_SPECS: {}, defaultStyleFor: () => ({}), setDefaultStyleOverride() {},
      finishPlacement: (kind, pts) => ({ kind, points: pts, style: {} }),
    },
  };
  try {
    const fakeStore = {
      get: () => ({ code: '603893.SH', period: 'd', isTi: false }),
      on: (ev, fn) => { (storeEv[ev] || (storeEv[ev] = [])).push(fn); return () => {}; },
      syncAnnotations() {},
    };
    const bars = Array.from({ length: 10 }, (_, i) => ({ time: 1000 + i * 86400, open: 20 + i, high: 22 + i, low: 19 + i, close: 21 + i, volume: 1000 }));
    const ts = {
      coordinateToLogical: (x) => (x - 100 - panOffset) / 20,
      logicalToCoordinate: (i) => 100 + i * 20 + panOffset,
      subscribeVisibleLogicalRangeChange: (fn) => { rangeCb = fn; },
      unsubscribeVisibleLogicalRangeChange: () => { rangeCb = null; },
    };
    const sC = { priceToCoordinate: (p) => 300 - (p - 15) * 10 };
    const toasts = [];
    const ctrl = createDrawingController(fakeStore, null, null, { onToast: (m) => toasts.push(m) });
    ctrl.attach({ chart: { timeScale: () => ts, panes: () => [{ getHeight: () => 360 }] }, candleSeries: sC, bars, containerEl: pane }, pane);
    const rBox = createdEls.find((e) => e.className === 'klv2-range-box');
    const vpLock = createdEls.find((e) => e.id === 'kVpLock');
    const fire = (map, ev, payload) => (map[ev] || []).forEach((fn) => fn(Object.assign({ preventDefault() {}, stopPropagation() {} }, payload)));

    // 1) Right-click drag from bar 2 (x=140) to bar 6 (x=220)
    fire(hostEv, 'pointerdown', { button: 2, clientX: 140, clientY: 120 });
    fire(hostEv, 'pointermove', { button: 2, buttons: 2, clientX: 220, clientY: 220 });
    fire(hostEv, 'pointerup', { button: 2, clientX: 220, clientY: 220 });
    assert.equal(rBox.style.display, 'block');
    assert.equal(ctrl.hasActiveMode(), true);
    const leftBeforePan = parseFloat(rBox.style.left);

    // 2) Left-click outside VP must NOT dismiss it
    fire(docEv, 'pointerdown', { button: 0, clientX: 30, clientY: 30 });
    fire(hostEv, 'pointerdown', { button: 0, clientX: 30, clientY: 30 });
    fire(hostEv, 'pointerup', { button: 0, clientX: 30, clientY: 30 });
    assert.equal(rBox.style.display, 'block', 'outside click must keep range VP open');

    // 3) Chart pan repositions rBox along with K-lines
    panOffset = 60;
    assert.ok(typeof rangeCb === 'function');
    rangeCb();
    assert.equal(parseFloat(rBox.style.left), leftBeforePan + 60, 'range VP must follow chart pan');

    // 4) Dragging (>4px) starting inside VP must NOT dismiss it
    const insideX = parseFloat(rBox.style.left) + 20;
    const insideY = parseFloat(rBox.style.top) + 20;
    fire(hostEv, 'pointerdown', { button: 0, clientX: insideX, clientY: insideY });
    fire(hostEv, 'pointerup', { button: 0, clientX: insideX + 35, clientY: insideY });
    assert.equal(rBox.style.display, 'block', 'panning from inside VP must not dismiss it');

    // 4b) Hovering POC/VA line opens #kVpLock and clicking #kVpLock adds a horizontal-ray without dismissing rBox
    const boxLeft = parseFloat(rBox.style.left); const boxTop = parseFloat(rBox.style.top); const boxH = parseFloat(rBox.style.height);
    for (let yy = boxTop; yy <= boxTop + boxH; yy += 4) {
      fire(hostEv, 'pointermove', { buttons: 0, clientX: boxLeft + 20, clientY: yy, target: pane });
      if (vpLock.classList.contains('is-open')) break;
    }
    assert.equal(vpLock.classList.contains('is-open'), true, '#kVpLock must open on POC/VA hover');
    const lockX = parseFloat(vpLock.style.left) + 8; const lockY = parseFloat(vpLock.style.top) + 8;
    fire(hostEv, 'pointerdown', { button: 0, clientX: lockX, clientY: lockY, target: vpLock });
    fire(hostEv, 'pointerup', { button: 0, clientX: lockX, clientY: lockY, target: vpLock });
    fire(vpLock._ev, 'click', { button: 0, clientX: lockX, clientY: lockY, target: vpLock });
    assert.equal(dmRef.drawings().length, 1, 'clicking #kVpLock must add a horizontal-ray drawing');
    assert.equal(dmRef.drawings()[0].kind, 'horizontal-ray');
    assert.ok(toasts.some((m) => m.includes('水平射线')), 'clicking #kVpLock must show confirmation toast');
    assert.equal(rBox.style.display, 'block', 'clicking #kVpLock must keep range VP open');

    // 5) Clicking (<=4px) directly on VP MUST dismiss it
    fire(hostEv, 'pointerdown', { button: 0, clientX: insideX, clientY: insideY });
    fire(hostEv, 'pointerup', { button: 0, clientX: insideX + 1, clientY: insideY + 1 });
    assert.equal(rBox.style.display, 'none', 'clicking directly on VP must dismiss it');

    // 6) Re-create VP and verify period:change clears it
    fire(hostEv, 'pointerdown', { button: 2, clientX: 200, clientY: 120 });
    fire(hostEv, 'pointermove', { button: 2, buttons: 2, clientX: 280, clientY: 220 });
    fire(hostEv, 'pointerup', { button: 2, clientX: 280, clientY: 220 });
    assert.equal(rBox.style.display, 'block');
    (storeEv['period:change'] || []).forEach((fn) => fn({ period: 'w' }));
    assert.equal(rBox.style.display, 'none', 'period:change must dismiss range VP');

    ctrl.destroy();
  } finally {
    if (prevWin === undefined) delete globalThis.window; else globalThis.window = prevWin;
    if (prevDoc === undefined) delete globalThis.document; else globalThis.document = prevDoc;
  }
});

test('enhanceDrawingScenes: silk halos, luminous orbs, rounded glass boxes, Fib pills & text accent bar', () => {
  const pal = makePal();
  pal.card = 'darkslategray'; pal.bg = 'black';
  const drawings = [
    { id: '1', kind: 'trend-line', __ddTool: 'trend-line', style: { color: pal.accent } },
    { id: '2', kind: 'trend-line', __ddTool: 'hsegment', style: { color: pal.cyan } },
    { id: '3', kind: 'horizontal-ray', __ddTool: 'horizontal-ray', style: { color: pal.warn } },
    { id: '4', kind: 'rectangle', __ddTool: 'rectangle', style: { color: pal.accent } },
    { id: '5', kind: 'parallel-channel', __ddTool: 'parallel-channel', style: { color: pal.purple } },
    { id: '6', kind: 'fib-retracement', __ddTool: 'pct-line', style: { color: pal.accent } },
    { id: '7', kind: 'text', __ddTool: 'text', style: { color: pal.warn } },
    { id: '8', kind: 'fixed-range-volume-profile', style: {} },
  ];
  const entries = [
    { selected: false, hoveredAnchor: -1, scene: [{ t: 'line', a: { x: 20, y: 100 }, b: { x: 180, y: 40 }, stroke: pal.accent, strokeWidth: 1.6 }] },
    { selected: false, hoveredAnchor: -1, scene: [{ t: 'line', a: { x: 20, y: 80 }, b: { x: 180, y: 80 }, stroke: pal.cyan, strokeWidth: 1.6 }] },
    { selected: false, hoveredAnchor: -1, scene: [{ t: 'line', a: { x: 40, y: 60 }, b: { x: 500, y: 60 }, stroke: pal.warn, strokeWidth: 1.6, dash: '6 4' }] },
    { selected: false, hoveredAnchor: -1, scene: [{ t: 'rect', x: 50, y: 40, w: 120, h: 80, fill: pal.accent, fillOpacity: 0.2, stroke: pal.accent, strokeWidth: 1.5 }] },
    { selected: false, hoveredAnchor: -1, scene: [{ t: 'polygon', pts: [{ x: 10, y: 10 }, { x: 90, y: 10 }, { x: 90, y: 60 }, { x: 10, y: 60 }], fill: pal.purple, fillOpacity: 0.2 }, { t: 'line', a: { x: 10, y: 10 }, b: { x: 90, y: 10 }, stroke: pal.purple, strokeWidth: 1.5 }, { t: 'line', a: { x: 10, y: 35 }, b: { x: 90, y: 35 }, stroke: pal.purple, strokeWidth: 1.5 }, { t: 'line', a: { x: 10, y: 60 }, b: { x: 90, y: 60 }, stroke: pal.purple, strokeWidth: 1.5 }] },
    { selected: false, hoveredAnchor: -1, scene: [{ t: 'rect', x: 20, y: 40, w: 200, h: 30, fill: pal.warn, fillOpacity: 0.2, inert: true }, { t: 'line', a: { x: 20, y: 40 }, b: { x: 220, y: 40 }, stroke: pal.warn, strokeWidth: 1.2 }, { t: 'text', x: 24, y: 40, text: '61.8% (200.00)', fontSize: 11, fill: pal.warn, anchor: 'start' }, { t: 'line', a: { x: 20, y: 120 }, b: { x: 220, y: 40 }, stroke: pal.dim, strokeWidth: 2, inert: true }] },
    { selected: false, hoveredAnchor: -1, scene: [{ t: 'rect', x: 60, y: 30, w: 72, h: 24, fill: pal.card }, { t: 'rect', x: 59, y: 29, w: 74, h: 26, fill: 'none', stroke: pal.line, inert: true }, { t: 'text', x: 66, y: 42, text: '突破位', fill: pal.fg }] },
    { selected: false, hoveredAnchor: -1, scene: [{ t: 'rect', x: 10, y: 10, w: 80, h: 80, fill: pal.up }] },
  ];
  const dm = { drawings: () => drawings, shown: () => true };
  const res = enhanceDrawingScenes(entries, dm, pal);
  assert.equal(res.length, entries.length);
  // trend-line: silk halo + luminous orbs
  assert.ok(res[0].scene.some((i) => i.t === 'line' && i.inert && i.strokeWidth > 4), 'trend-line must have silk halo');
  assert.ok(res[0].scene.filter((i) => i.t === 'circle').length >= 6, 'trend-line must have 2 luminous endpoint orbs');
  // hsegment: vertical end ticks
  assert.ok(res[1].scene.filter((i) => i.t === 'line' && i.inert && i.a.x === i.b.x).length === 2, 'hsegment must have vertical end ticks');
  // horizontal-ray: origin beacon orb
  assert.ok(res[2].scene.filter((i) => i.t === 'circle').length === 3, 'horizontal-ray must have origin beacon orb');
  // rectangle: rounded rx=6 + 4 corner brackets + dashed 50% midline
  assert.ok(res[3].scene.some((i) => i.t === 'rect' && i.rx === 6), 'rectangle must have rounded corners');
  assert.equal(res[3].scene.filter((i) => i.t === 'polyline').length, 4, 'rectangle must have 4 corner brackets');
  assert.ok(res[3].scene.some((i) => i.t === 'line' && i.dash === '3 4'), 'rectangle must have 50% equilibrium midline');
  // parallel-channel: midline dashed + rail orbs
  assert.ok(res[4].scene.some((i) => i.t === 'line' && i.dash === '4 4' && i.strokeWidth === 1), 'channel midline must be refined dashed');
  assert.ok(res[4].scene.filter((i) => i.t === 'circle').length >= 12, 'channel must have rail endpoint orbs');
  // fib-retracement: frosted label pill behind text + golden halo
  assert.ok(res[5].scene.some((i) => i.t === 'rect' && i.rx === 4 && i.fill === pal.card), 'fib labels must have frosted pill backing');
  assert.ok(res[5].scene.some((i) => i.t === 'line' && i.inert && i.stroke === pal.warn && i.strokeWidth > 4), 'fib golden level must have silk halo');
  // text: rounded rx=6 + left accent bar
  assert.ok(res[6].scene.some((i) => i.t === 'rect' && i.rx === 6), 'text card must have rounded corners');
  assert.ok(res[6].scene.some((i) => i.t === 'rect' && i.w === 2.5 && i.fill === pal.warn), 'text card must have colored left accent bar');
  // fixed-range-volume-profile: untouched
  assert.strictEqual(res[7], entries[7], 'VP drawing must pass through untouched');
});

test('static guards: drawings.js, drawings_ui.js & drawings_craft.js obey all v2 contracts', () => {
  const limits = { 'drawings_ui.js': 350, 'drawings.js': 580, 'drawings_craft.js': 280 };
  for (const [name, maxL] of Object.entries(limits)) {
    const src = fs.readFileSync(path.join(V2_DIR, name), 'utf8');
    const lines = src.split('\n').length;
    assert.ok(lines <= maxL, `${name} exceeds ${maxL}L: ${lines}`);
    assert.deepEqual(src.match(/#[0-9a-fA-F]{3,8}\b/g) || [], [], `${name} contains raw hex`);
    assert.deepEqual(src.match(/rgba?\([^)]*\)/g) || [], [], `${name} contains raw rgb/rgba`);
    assert.equal(src.includes('createRadialGradient'), false, `${name} must not call createRadialGradient`);
    const imps = [...src.matchAll(/from\s+['"](\.[^'"]+)['"]/g)].map((m) => m[1]);
    imps.forEach((sp) => assert.ok(sp.endsWith('?v=0.9.68'), `${name} import missing ?v=0.9.68: ${sp}`));
  }
});
