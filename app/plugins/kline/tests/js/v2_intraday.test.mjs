/**
 * K线 v2 分时 Canvas 引擎、图元与静态契约 Node 单测套件（零 DOM 依赖）。
 * 运行：node --test app/plugins/kline/tests/js/v2_intraday.test.mjs
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { readPalette } from '../../frontend/v2/theme.js?v=0.9.72';
import {
  SLOT_N, buildIntradayVolSeries, computeVolDiff, defaultSlots,
} from '../../frontend/v2/data_cache.js?v=0.9.72';
import {
  computeIntradayBounds, computeIntradayLayout, createIntradayChart,
  normalizeIntradayPayload, paintIntradayCanvas, splitZeroSegments,
} from '../../frontend/v2/chart_intraday.js?v=0.9.72';
import { calcIntradayKDJ, isNeedleSignal } from '../../frontend/v2/indicators_calc.js?v=0.9.72';
import { createCandleChart } from '../../frontend/v2/chart_candle.js?v=0.9.72';
import { createIndPanel } from '../../frontend/v2/ind_panel.js?v=0.9.72';
import { describeIntradayEmpty } from '../../frontend/v2/host_chrome.js?v=0.9.72';
import { createKlineStore } from '../../frontend/v2/store.js?v=0.9.72';
import { buildCandleHudIndicators, buildSubLegendRows, calcBullBearMetrics, createTugWidget, reconcileAmvMa, reconcileYellowWhite } from '../../frontend/v2/sub_legend.js?v=0.9.72';
import {
  createAmountBarsPrimitive, createAmvGradientPrimitive, createBgBandsPrimitive,
  createBollCraftPrimitive, createBrickCraftPrimitive, createChanlunPrimitive, createDailyChipsCanvas,
  createDongnengPrimitive, createKdjCraftPrimitive, createMacdHistPrimitive,
  createSmoothLinesPrimitive, createStyledCandlesPrimitive, createSupertrendPrimitive,
  createTrendLinesPrimitive, drawDailyChips, resolveColor,
} from '../../frontend/v2/primitives.js?v=0.9.72';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const V2_DIR = path.resolve(HERE, '../../frontend/v2');

function makePalette(mode) {
  const vars = {
    '--up': 'crimson', '--up-solid': 'red', '--up-bg': 'pink', '--up-on': 'maroon', '--up-ink': 'salmon',
    '--down': 'seagreen', '--down-solid': 'green', '--down-bg': 'lightgreen', '--down-on': 'darkgreen', '--down-ink': 'mediumseagreen',
    '--accent': 'royalblue', '--accent-solid': 'blue', '--accent-bg': 'lightblue', '--accent-on': 'navy', '--accent-ink': 'skyblue',
    '--warn': 'gold', '--warn-solid': 'orange', '--warn-bg': 'khaki', '--warn-on': 'olive', '--warn-ink': 'goldenrod',
    '--danger': 'tomato', '--danger-solid': 'firebrick', '--danger-bg': 'mistyrose', '--danger-on': 'darkred', '--danger-ink': 'coral',
    '--fg': 'white', '--fg-strong': 'snow', '--dim': 'gray',
    '--bg': 'black', '--card': 'dimgray', '--card2': 'darkgray', '--card3': 'silver', '--line': 'slategray', '--line-soft': 'lightgray',
    '--mf-orange': 'darkorange', '--mf-yellow': 'yellow',
    '--bg-layer-stock': 'wheat', '--bg-layer-l3': 'plum', '--bg-layer-l2': 'cornflowerblue',
    '--purple-300': 'mediumpurple', '--cyan-300': 'cyan', '--p-purple-300': 'orchid', '--p-purple-500': 'blueviolet', '--p-cyan-300': 'turquoise',
    '--signal-main': 'hotpink', '--signal-repair': 'palevioletred', '--signal-weak': 'lightslategray', '--signal-down': 'steelblue', '--signal-anom': 'mediumturquoise',
    '--temp-cool': 'seagreen', '--temp-mid': 'yellowgreen', '--temp-warm': 'gold', '--temp-hot': 'coral', '--temp-very-hot': 'crimson',
  };
  return readPalette({
    documentElement: { getAttribute: (k) => (k === 'data-theme' ? (mode || 'dark') : '') },
    defaultView: { getComputedStyle: () => ({ getPropertyValue: (n) => vars[n] || '' }) },
  });
}

function makeMockCanvas(w, h) {
  const ops = [];
  const stateStack = [];
  let state = { globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, lineDash: [] };
  const ctx = {
    get globalAlpha() { return state.globalAlpha; },
    set globalAlpha(v) { state.globalAlpha = Number(v); },
    get fillStyle() { return state.fillStyle; },
    set fillStyle(v) { state.fillStyle = v; },
    get strokeStyle() { return state.strokeStyle; },
    set strokeStyle(v) { state.strokeStyle = v; },
    get lineWidth() { return state.lineWidth; },
    set lineWidth(v) { state.lineWidth = v; },
    font: '10px sans-serif', textAlign: 'left', textBaseline: 'alphabetic', lineJoin: 'miter', lineCap: 'butt',
    save() { stateStack.push(Object.assign({}, state)); ops.push({ op: 'save' }); },
    restore() { assert.ok(stateStack.length > 0, 'restore underflow'); state = stateStack.pop(); ops.push({ op: 'restore' }); },
    setTransform() {},
    clearRect(x, y, cw, ch) { ops.push({ op: 'clearRect', x, y, cw, ch }); },
    beginPath() { ops.push({ op: 'beginPath' }); },
    closePath() {},
    moveTo(x, y) { ops.push({ op: 'moveTo', x, y }); },
    lineTo(x, y) { ops.push({ op: 'lineTo', x, y }); },
    quadraticCurveTo(cpx, cpy, x, y) { ops.push({ op: 'quadraticCurveTo', cpx, cpy, x, y }); },
    arc(x, y, r) { ops.push({ op: 'arc', x, y, r }); },
    fill() { ops.push({ op: 'fill', style: state.fillStyle, alpha: state.globalAlpha }); },
    stroke() { ops.push({ op: 'stroke', style: state.strokeStyle, alpha: state.globalAlpha, width: state.lineWidth, dash: state.lineDash.slice() }); },
    fillRect(x, y, rw, rh) { ops.push({ op: 'fillRect', x, y, rw, rh, style: state.fillStyle, alpha: state.globalAlpha }); },
    strokeRect(x, y, rw, rh) { ops.push({ op: 'strokeRect', x, y, rw, rh, style: state.strokeStyle, alpha: state.globalAlpha }); },
    fillText(text, x, y) { ops.push({ op: 'fillText', text: String(text), x, y, style: state.fillStyle, alpha: state.globalAlpha }); },
    measureText(text) { return { width: String(text).length * 6 }; },
    setLineDash(arr) { state.lineDash = Array.isArray(arr) ? arr.slice() : []; },
    createLinearGradient(x0, y0, x1, y1) {
      const stops = [];
      const g = { kind: 'gradient', x0, y0, x1, y1, stops, addColorStop(o, c) { stops.push([o, c]); } };
      ops.push({ op: 'createLinearGradient', g });
      return g;
    },
  };
  return {
    width: w, height: h, clientWidth: w, clientHeight: h, style: {},
    getContext: (t) => (t === '2d' ? ctx : null),
    ops,
    stackDepth: () => stateStack.length,
    finalAlpha: () => state.globalAlpha,
  };
}

function makeSampleIntraday(opts) {
  const o = opts || {};
  const slots = defaultSlots();
  const pre = o.preClose || 100;
  const count = o.count || 200;
  const points = [];
  for (let i = 0; i < count; i += 1) {
    const wave = Math.sin((i / 40) * Math.PI) * 3.2;
    const close = +(pre * (1 + wave / 100)).toFixed(3);
    const avg = i === 10 && o.injectAvgOutlier ? 999 : +(pre * (1 + (wave * 0.5) / 100)).toFixed(3);
    const volume = 10000 + (i % 9) * 1800;
    const amount = +(volume * close * (o.amtScale || 1)).toFixed(1);
    points.push({ t: slots[i], close, avg, volume, amount });
  }
  const auction = o.auction !== undefined ? o.auction : [
    { t: '20261209 09:15:03', price: 100.5, matched: 5000, unmatched: 12000, un_dir: 1 },
    { t: '20261209 09:20:00', price: 99.8, matched: 8000, unmatched: 6000, un_dir: -1 },
    { t: '20261209 09:25:00', price: 100.2, matched: 15000, unmatched: 0, un_dir: null },
  ];
  return { code: '600519.SH', date: o.date || '20261209', prev_close: pre, session: { slots }, points, auction };
}

// ================================================================ 1. computeIntradayLayout

test('computeIntradayLayout: 241-slot geometry & priceAtY/priceToY roundtrip accuracy', () => {
  const lay = computeIntradayLayout(900, 420, { preClose: 123.45, halfPct: 4.5, subPanes: ['vol'] });
  assert.ok(lay);
  assert.equal(lay.slotsPerDay, SLOT_N);
  assert.equal(lay.totalSlots, 241);
  assert.equal(lay.padT, 62, 'non-compact H>=260 reserves 62px HUD headroom');
  assert.equal(computeIntradayLayout(600, 220, { preClose: 100, halfPct: 2 }).padT, 34, 'non-compact H<260 reserves 34px headroom');
  const cmpLay = computeIntradayLayout(320, 180, { compact: true, preClose: 100, halfPct: 2 });
  assert.equal(cmpLay.padT, 6, 'compact keeps 6px padT');
  assert.equal(cmpLay.padL, 46, 'compact W>=220 reserves 46px padL for +/-20.00%');
  assert.deepEqual(lay.lunchIndices, [120]);
  assert.deepEqual(lay.dayDividers, []);
  assert.ok(Math.abs(lay.slotToX(0) - lay.mainRect.x) < 1e-9);
  assert.ok(Math.abs(lay.slotToX(240) - (lay.mainRect.x + lay.mainRect.w)) < 1e-9);
  assert.ok(Math.abs(lay.slotToX(120) - (lay.mainRect.x + lay.mainRect.w * 0.5)) < 1e-9);

  for (let i = 0; i < 241; i += 1) {
    assert.equal(lay.xToSlot(lay.slotToX(i)), i, `xToSlot roundtrip failed at slot ${i}`);
  }
  assert.equal(lay.xToSlot(lay.mainRect.x - 20), null);
  assert.equal(lay.xToSlot(lay.mainRect.x + lay.mainRect.w + 20), null);

  // Price & percentage roundtrip accuracy
  assert.ok(Math.abs(lay.priceToY(lay.preClose) - lay.midY) < 1e-9);
  assert.ok(Math.abs(lay.priceToY(lay.hi) - lay.priceRect.y) < 1e-9);
  assert.ok(Math.abs(lay.priceToY(lay.lo) - (lay.priceRect.y + lay.priceRect.h)) < 1e-9);
  [lay.lo, 119.1, lay.preClose, 125.88, lay.hi].forEach((p) => {
    const y = lay.priceToY(p);
    const back = lay.priceAtY(y);
    assert.ok(Math.abs(back - p) < 1e-9, `price roundtrip drift: ${p} -> ${back}`);
  });
  [-4.5, -1.25, 0, 2.75, 4.5].forEach((pc) => {
    const back = lay.pctAtY(lay.pctToY(pc));
    assert.ok(Math.abs(back - pc) < 1e-9, `pct roundtrip drift: ${pc} -> ${back}`);
  });
});

test('computeIntradayLayout: 5D multi-day geometry & multi sub-band layout', () => {
  const lay = computeIntradayLayout(960, 480, {
    days: 5, preClose: 50, halfPct: 6, subPanes: ['vol', 'macd', 'kdj'],
  });
  assert.ok(lay);
  assert.equal(lay.days, 5);
  assert.equal(lay.totalSlots, 5 * SLOT_N);
  assert.equal(lay.showAuction, false);
  assert.equal(lay.auctionRect, null);
  assert.equal(lay.auctionZones, null);
  assert.deepEqual(lay.dayDividers, [241, 482, 723, 964]);
  assert.deepEqual(lay.lunchIndices, [120, 361, 602, 843, 1084]);
  [0, 120, 241, 602, 1204].forEach((s) => assert.equal(lay.xToSlot(lay.slotToX(s)), s));

  const { priceRect, subRects } = lay;
  assert.ok(subRects.vol && subRects.macd && subRects.kdj);
  assert.ok(subRects.vol.y > priceRect.y + priceRect.h);
  assert.ok(subRects.macd.y > subRects.vol.y + subRects.vol.h);
  assert.ok(subRects.kdj.y > subRects.macd.y + subRects.macd.h);
  assert.ok(subRects.kdj.y + subRects.kdj.h <= lay.h - lay.timeH);
});

test('computeIntradayLayout: 09:15-09:25 3-zone TDX call auction geometry', () => {
  const full = computeIntradayLayout(800, 400, { preClose: 20, halfPct: 5, subPanes: ['vol'] });
  assert.equal(full.showAuction, true);
  assert.ok(full.auctionRect && full.auctionZones);
  const az = full.auctionZones;
  // Shared exact priceToY vertical span with main chart
  assert.equal(az.price.y, full.mainRect.y);
  assert.equal(az.price.h, full.mainRect.h);
  // Strictly left of main chart
  assert.ok(full.auctionRect.x + full.auctionRect.w < full.mainRect.x);
  assert.equal(full.inAuctionX(full.auctionRect.x + 10), true);
  assert.equal(full.inAuctionX(full.mainRect.x + 10), false);
  // Top inverted unmatched & bottom matched zones cleanly partition volBand without overlap
  assert.equal(az.unmatchedTop.y, full.subRects.vol.y);
  assert.equal(az.unmatchedTop.y + az.unmatchedTop.h, az.matchedBot.y);
  assert.equal(az.matchedBot.y + az.matchedBot.h, az.volBand.y + az.volBand.h);
  assert.ok(az.unmatchedTop.h > 0 && az.matchedBot.h > 0);
  // Compact compare cell omits auction strip
  const cmp = computeIntradayLayout(320, 180, { compact: true, preClose: 20, halfPct: 5 });
  assert.equal(cmp.showAuction, false);
  assert.equal(cmp.auctionZones, null);
});

// ================================================================ 2. splitZeroSegments

test('splitZeroSegments: exact linear zero-crossing interpolation & gap handling', () => {
  const midY = 100;
  // Cross from +2 at x=0 to -6 at x=80 -> crossing at t = 2 / 8 = 0.25 -> x = 20
  const pts = [
    { x: 0, y: 80, pct: 2 },
    { x: 80, y: 160, pct: -6 },
    { x: 160, y: 140, pct: -4 },
    { x: 240, y: 60, pct: 4 }, // crossing from -4 to +4 -> t = 0.5 -> x = 200
    null,
    { x: 300, y: 90, pct: 1 },
    { x: 340, y: 70, pct: 3 },
  ];
  const { up, down } = splitZeroSegments(pts, midY);
  assert.equal(up.length, 3);
  assert.equal(down.length, 1);
  assert.deepEqual(up[0], [{ x: 0, y: 80 }, { x: 20, y: 100 }]);
  assert.deepEqual(down[0], [{ x: 20, y: 100 }, { x: 80, y: 160 }, { x: 160, y: 140 }, { x: 200, y: 100 }]);
  assert.deepEqual(up[1], [{ x: 200, y: 100 }, { x: 240, y: 60 }]);
  assert.deepEqual(up[2], [{ x: 300, y: 90 }, { x: 340, y: 70 }]);
});

// ================================================================ 3. paintIntradayCanvas smoke & Z-order

test('paintIntradayCanvas: full chart Z-order, volDiff backdrop, auction, VWAP guard, chips & sub-bands', () => {
  const pal = makePalette('dark');
  const today = makeSampleIntraday({ date: '20261209', amtScale: 1.35, injectAvgOutlier: true });
  const prev = makeSampleIntraday({ date: '20261208', amtScale: 1.0, count: 241 });
  const volDiff = computeVolDiff(buildIntradayVolSeries(today), buildIntradayVolSeries(prev));
  assert.equal(volDiff.valid, true);

  const cv = makeMockCanvas(860, 420);
  const res = paintIntradayCanvas(cv, today, {
    palette: pal, width: 860, height: 420, dpr: 2,
    volDiff, volDiffOn: true, subPanes: ['vol', 'macd', 'kdj'],
    extraLines: [{ price: 101.2, label: '成本 101.20', color: 'var(--warn)' }],
    previewLine: { price: 99.5, side: 'buy', label: '买 99.50' },
    overlays: [{ pct: new Array(241).fill(0.8), color: 'var(--accent)' }],
    showChips: true,
    chips: { vp: { buckets: [{ p: 99.5, v: 500 }, { p: 100.5, v: 900 }] }, ticks: { rows: [[10, 100500, 400], [50, 99500, 700]] } },
    trades: [{ date: '20261209', t: '10:00', price: 101.0, side: 'BUY', mode: 'paper' }],
    crosshair: { x: 400, y: 150, slotIdx: 60 },
  });
  assert.ok(res && res.layout && res.series.ok);
  assert.equal(cv.stackDepth(), 0, 'save/restore must be balanced');
  assert.equal(cv.finalAlpha(), 1, 'globalAlpha must restore to 1');
  // VWAP outlier (999) was filtered out by 0.8..1.2 guard -> bounds stay tight (< 10%)
  assert.ok(res.layout.halfPct < 10, `VWAP outlier leaked into bounds: ${res.layout.halfPct}`);

  // Verify strict bottom-to-top Z-order:
  // volDiff gradient fill < 0.00% dashed midline < dashed previewLine < yellow VWAP avg < solid red/green price stroke
  const idxVolGrad = cv.ops.findIndex((o) => o.op === 'fill' && o.style && o.style.kind === 'gradient');
  const idxMidline = cv.ops.findIndex((o) => o.op === 'stroke' && o.style === pal.line && o.dash.length === 2);
  const idxPreview = cv.ops.findIndex((o) => o.op === 'stroke' && o.style === pal.up && o.dash.length === 2);
  const idxAvg = cv.ops.findIndex((o) => o.op === 'stroke' && o.style === pal.warn && Math.abs(o.alpha - 0.9) < 0.01);
  const idxPriceUp = cv.ops.findIndex((o) => o.op === 'stroke' && o.style === pal.up && o.alpha === 1 && o.dash.length === 0 && o.width >= 1.5);
  assert.ok(idxVolGrad >= 0, 'expected volDiff gradient fill');
  assert.ok(idxMidline > idxVolGrad, '0% midline must paint above volDiff backdrop');
  assert.ok(idxPreview > idxMidline, 'preview/extra dashed line must paint above 0% midline');
  assert.ok(idxAvg > idxPreview, 'VWAP avg must paint above dashed extra lines');
  assert.ok(idxPriceUp > idxAvg, 'solid red/green price line must paint above VWAP avg');

  const texts = cv.ops.filter((o) => o.op === 'fillText').map((o) => o.text);
  assert.ok(texts.includes('+放量') && texts.includes('-缩量'), 'expected volDiff watermarks');
  const vdUpOp = cv.ops.find((o) => o.op === 'fillText' && o.text === '+放量');
  const vdDnOp = cv.ops.find((o) => o.op === 'fillText' && o.text === '-缩量');
  assert.equal(vdUpOp.x, res.layout.mainRect.x + res.layout.mainRect.w - 6, '+放量 must sit at right edge of mainRect clear of opening surge');
  assert.equal(vdDnOp.x, res.layout.mainRect.x + res.layout.mainRect.w - 6, '-缩量 must sit at right edge of mainRect clear of opening surge');
  assert.ok(texts.includes('11:30·13:00'), 'expected lunch seam label');
  assert.ok(texts.includes('B'), 'expected trade marker');
});

test('paintIntradayCanvas: compact compare cell, historical empty auction & 5D multi-day smoke', () => {
  const pal = makePalette('light');
  const today = makeSampleIntraday({ date: '20261209', amtScale: 0.7 });
  const prev = makeSampleIntraday({ date: '20261208', amtScale: 1.0, count: 241 });
  const volDiff = computeVolDiff(buildIntradayVolSeries(today), buildIntradayVolSeries(prev));

  // Compact cell: solid volDiff fill (no gradient), no auction strip
  const cvCmp = makeMockCanvas(300, 170);
  const rCmp = paintIntradayCanvas(cvCmp, today, { palette: pal, width: 300, height: 170, compact: true, volDiff });
  assert.equal(rCmp.layout.showAuction, false);
  assert.equal(cvCmp.ops.filter((o) => o.op === 'createLinearGradient').length, 0);
  assert.equal(cvCmp.stackDepth(), 0);

  // Historical empty auction renders muted note
  const hist = makeSampleIntraday({ date: '20240102', auction: [] });
  const cvHist = makeMockCanvas(720, 360);
  paintIntradayCanvas(cvHist, hist, { palette: pal, width: 720, height: 360 });
  assert.ok(cvHist.ops.some((o) => o.op === 'fillText' && o.text.includes('无竞价数据')));
  assert.equal(cvHist.stackDepth(), 0);

  // 5D multi-day payload
  const multi = {
    session: { slots: defaultSlots() },
    days: ['20261203', '20261204', '20261205', '20261208', '20261209'].map((d) => ({
      date: d, prev_close: 100, points: makeSampleIntraday({ date: d, count: 241 }).points,
    })),
  };
  const norm5 = normalizeIntradayPayload(multi);
  assert.equal(norm5.days, 5);
  assert.equal(norm5.totalSlots, 5 * SLOT_N);
  const cv5 = makeMockCanvas(840, 380);
  const r5 = paintIntradayCanvas(cv5, multi, { palette: pal, width: 840, height: 380 });
  assert.equal(r5.layout.days, 5);
  assert.ok(cv5.ops.some((o) => o.op === 'fillText' && o.text === '12-09'));
  assert.equal(cv5.stackDepth(), 0);
});

test('paintIntradayCanvas: pre-open auction-only, zero-vol placeholder & 2-slot volDiff spike guard', () => {
  const pal = makePalette('dark');
  const auction = [
    { t: '20261210 09:15:00', price: 101.0, matched: 100, unmatched: 50, un_dir: 1 },
    { t: '20261210 09:20:00', price: 101.5, matched: 240, unmatched: 10, un_dir: 1 },
  ];

  // 1) Auction-only payload (points: []) must render instead of empty error
  const aucOnly = { date: '20261210', prev_close: 100, session: { slots: defaultSlots() }, points: [], auction };
  const normA = normalizeIntradayPayload(aucOnly);
  assert.equal(normA.ok, true);
  assert.equal(normA.isPreOpenPlaceholder, true);
  const cvA = makeMockCanvas(720, 360);
  const rA = paintIntradayCanvas(cvA, aucOnly, { palette: pal, width: 720, height: 360 });
  assert.ok(rA && rA.layout);
  const txtA = cvA.ops.filter((o) => o.op === 'fillText').map((o) => o.text);
  assert.ok(txtA.includes('竞价 09:15-25'), 'expected auction header tag');
  assert.ok(txtA.some((t) => t.includes('集合竞价中')), 'expected pre-open waiting hint');

  // 2) Pre-09:25 zero-vol placeholder (09:30 & 09:31, vol=0, amt=0) skips continuous stroke
  const zeroPh = {
    date: '20261210', prev_close: 100, session: { slots: defaultSlots() }, auction,
    points: [
      { t: '09:30', close: 100, avg: 100, volume: 0, amount: 0 },
      { t: '09:31', close: 100, avg: 100, volume: 0, amount: 0 },
    ],
  };
  const normZ = normalizeIntradayPayload(zeroPh);
  assert.equal(normZ.ok, true);
  assert.equal(normZ.isPreOpenPlaceholder, true);
  const cvZ = makeMockCanvas(720, 360);
  paintIntradayCanvas(cvZ, zeroPh, { palette: pal, width: 720, height: 360 });
  assert.equal(cvZ.ops.some((o) => o.op === 'stroke' && o.style === pal.up && o.width >= 1.5), false);
  assert.ok(cvZ.ops.some((o) => o.op === 'fillText' && o.text.includes('集合竞价中')));

  // 3) 09:25-09:29 matched 2-slot payload skips degenerate volDiff spike and shows match wait hint
  const matched2 = {
    date: '20261210', prev_close: 100, session: { slots: defaultSlots() }, auction,
    points: [
      { t: '09:30', close: 101.5, avg: 101.5, volume: 0, amount: 0 },
      { t: '09:31', close: 101.5, avg: 101.5, volume: 5000, amount: 507500 },
    ],
  };
  const prev = makeSampleIntraday({ date: '20261209', amtScale: 1.0, count: 241 });
  const vd2 = computeVolDiff(buildIntradayVolSeries(matched2), buildIntradayVolSeries(prev));
  const cvM = makeMockCanvas(720, 360);
  paintIntradayCanvas(cvM, matched2, { palette: pal, width: 720, height: 360, volDiff: vd2 });
  assert.equal(cvM.ops.filter((o) => o.op === 'createLinearGradient').length, 0, 'must skip 2-slot volDiff spike');
  assert.equal(cvM.ops.some((o) => o.op === 'fillText' && o.text === '+放量'), false);
  assert.ok(cvM.ops.some((o) => o.op === 'fillText' && o.text.includes('竞价已撮合')));

  // 4) Intraday MACD & KDJ sub-panes render inline numeric readouts
  const full = makeSampleIntraday({ date: '20261210', count: 120 });
  const cvSub = makeMockCanvas(800, 460);
  paintIntradayCanvas(cvSub, full, { palette: pal, width: 800, height: 460, subPanes: ['vol', 'macd', 'kdj'] });
  const subTxt = cvSub.ops.filter((o) => o.op === 'fillText').map((o) => o.text);
  assert.ok(subTxt.includes('MACD') && subTxt.some((t) => t.startsWith('DIF ')) && subTxt.some((t) => t.startsWith('DEA ')), 'expected color-coded intraday MACD readout');
  assert.ok(subTxt.includes('KDJ(9,3,3)') && subTxt.some((t) => t.startsWith('K ')) && subTxt.some((t) => t.startsWith('D ')) && subTxt.some((t) => t.startsWith('J ')), 'expected standard intraday KDJ(9,3,3) readout');
  assert.equal(subTxt.some((t) => t.startsWith('短 ') || t.startsWith('长 ')), false, 'intraday KDJ must not render custom K-line 短/长');
});

test('sub_legend: buildCandleHudIndicators & buildSubLegendRows cover all 7 sub-panes and solo mode', () => {
  const ind = {
    yellow: [100, 101], white: [102, 104],
    ma: [{ label: 'MA5', color: 'var(--accent)', values: [101, 103] }],
    ma2: [],
    boll: { up: [110, 112], mid: [100, 102], dn: [90, 92] },
    supertrend: { dir: [1, -1], lower: [95, null], upper: [null, 109] },
    chanlun: { pens: [1, 2, 3], segs: [1] },
    amountMA10: [5e8, 6e8], amountMA20: [4e8, 5e8],
    amvPct: { smoothed: [55, 68.4] },
    kdj: { j: [80, 92.3], stochShort: [70, 81.2], stochLong: [60, 74.5] },
    brick: { values: [1.2, 2.5], candles: [{ open: 1, close: 1.2 }, { open: 1.2, close: 2.5 }] },
    macd: { dif: [1.1, 1.5], dea: [0.9, 1.2], hist: [0.4, -0.3] },
    rsiLines: [{ label: 'RSI6', period: 6, color: 'var(--signal-main)' }],
    rsi: [[58, 64.2]],
  };
  const hud = buildCandleHudIndicators(ind, 1);
  assert.equal(hud.yellow, 101);
  assert.equal(hud.white, 104);
  assert.equal(hud.ma[0].val, 103);
  assert.equal(hud.boll.up, 112);
  assert.equal(hud.supertrend.dir, -1);
  assert.equal(hud.supertrend.val, 109);
  assert.deepEqual(hud.chanlun, { pens: 3, segs: 1 });

  const kd = [
    { amount: 3e8, amv: 1000, amvMa: 990, amvWhite: 980, mfMain: 5000, mfBuy: 2000, mfZc: 4.1, mfZlt: 0.8, mfQ: 1.2 },
    { amount: 8e8, amv: 1050, amvMa: 1010, amvWhite: 995, mfMain: -12000, mfBuy: 3500, mfZc: 6.2, mfZlt: 1.1, mfQ: 1.9 },
  ];
  const keys = ['amount', 'amv', 'kdj', 'brick', 'macd', 'rsi'];
  const panes = [260, 60, 60, 60, 60, 60, 60];
  const rows = buildSubLegendRows({ panes, keys, solo: -1, kd, ind, idx: 1, virt: { idx: 1, progress: 0.5 } });
  assert.equal(rows.length, 6);
  assert.equal(rows[0].top, 263);
  assert.equal(rows[1].top, 323);
  assert.ok(rows[0].parts.some((p) => p.label === '虚拟' && p.val === '16.00亿'));
  assert.ok(rows[2].parts.some((p) => p.label === 'KDJ'));
  assert.ok(rows[4].parts.some((p) => p.label === 'DIF' && p.color === 'var(--accent)'));
  const soloRows = buildSubLegendRows({ panes, keys, solo: 3, kd, ind, idx: 1 });
  assert.equal(soloRows.length, 1);
  assert.equal(soloRows[0].key, 'kdj');
  assert.equal(soloRows[0].solo, true);
});

// ================================================================ 4. Primitives + Node-safe hosts + Static guards

test('primitives & chart hosts: Node-safe imports and bitmap smoke rendering', () => {
  const pal = makePalette('eyecare');
  assert.equal(resolveColor('var(--up)', pal), pal.up);
  assert.equal(resolveColor('warn', pal), pal.warn);
  assert.equal(createDailyChipsCanvas(null), null);

  // Headless chart constructors return safe no-op handles in Node
  const candle = createCandleChart(null);
  assert.equal(candle.priceAtY(10), null);
  assert.deepEqual(candle.getLcHandle().bars, []);
  candle.destroy();

  const intra = createIntradayChart(null);
  assert.equal(intra.priceAtY(10), null);
  intra.destroy();

  // Smoke-draw primitives against mock LC bitmap target
  const cv = makeMockCanvas(400, 200);
  const mockTarget = {
    useBitmapCoordinateSpace(fn) {
      fn({ context: cv.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 400, height: 200 } });
    },
  };
  const mockChart = {
    timeScale: () => ({ logicalToCoordinate: (i) => 20 + i * 10, timeToCoordinate: (t) => 20 + (t - 1000) * 10 }),
    panes: () => [{ getHeight: () => 200 }],
  };
  const mockSeries = { priceToCoordinate: (p) => 180 - p * 2 };
  const bars = [
    { time: 1000, t8: '20261208', open: 10, high: 12, low: 9, close: 11, amount: 1e6 },
    { time: 1001, t8: '20261209', open: 11, high: 13, low: 10, close: 12.1, amount: 2.5e6 },
  ];
  const prims = [
    createAmountBarsPrimitive({ palette: pal, code: '600519.SH', bars }),
    createAmvGradientPrimitive({ palette: pal, times: [1000, 1001], amv: [50, 60], ma10: [45, 55], white: [40, 50], pct: [30, 75] }),
    createMacdHistPrimitive({ palette: pal, times: [1000, 1001], hist: [-1.2, 2.4], dif: [-0.3, 0.5] }),
    createChanlunPrimitive({ palette: pal, times: [1000, 1001], boxes: [{ s: 0, e: 1, zg: 12, zd: 10, kind: 'seg' }], pens: [{ startIdx: 0, startPrice: 9, endIdx: 1, endPrice: 13, confirmed: true }] }),
    createBgBandsPrimitive({ palette: pal, bars, yellow: [10, 10.5], white: [11, 12], thrust: [0.6, 0.8], climaxes: [0, 1] }),
    createDongnengPrimitive({ palette: pal, bars, sig: [false, true] }),
  ];
  prims.forEach((pr) => {
    pr.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
    pr.paneViews()[0].renderer().draw(mockTarget);
  });
  const drawn = drawDailyChips(cv, { priceBins: [10, 11, 12], chipPct: [0.2, 0.5, 0.3], close: 11, avgCost: 10.8, winner: 0.7 }, 11, (p) => 180 - p * 2, pal);
  assert.equal(drawn, true);
  assert.equal(cv.style.right, '64px', 'daily chips must clear LC right price scale by >= 64px');
  drawDailyChips(cv, { priceBins: [10, 11, 12], chipPct: [0.2, 0.5, 0.3], close: 11, avgCost: 10.8, winner: 0.7 }, 11, (p) => 180 - p * 2, pal, { priceScaleW: 74, paneH: 180 });
  assert.equal(cv.style.right, '76px', 'daily chips must adapt when LC right price scale exceeds 64px');
  assert.equal(cv.stackDepth(), 0);
  assert.equal(cv.finalAlpha(), 1);
});

test('createCandleChart: persistent LC v5 singleton updates strictly in-place on same-template switch', () => {
  const counts = { createChart: 0, addSeries: 0, removeSeries: 0, removePane: 0, setMarkers: 0, setVisibleRange: [], subMargins: {}, series: [] };
  const panes = [{ getHeight: () => 260, getSeries: () => [], setStretchFactor: () => {} }];
  let visRange = { from: 0, to: 40 };
  const makeSeries = (type, opts, pi) => {
    while (panes.length <= pi) panes.push({ getHeight: () => 70, getSeries: () => [], setStretchFactor: () => {} });
    const s = {
      type, pi, opts: Object.assign({}, opts || {}), data: [], prims: [], priceLines: [],
      setData(d) { this.data = d; },
      applyOptions(o) { Object.assign(this.opts, o || {}); },
      attachPrimitive(p) { this.prims.push(p); p.attached({ chart: mockChart, series: s, requestUpdate: () => {} }); },
      createPriceLine(o) { const h = Object.assign({ applyOptions() {} }, o); this.priceLines.push(h); return h; },
      removePriceLine(h) { const i = this.priceLines.indexOf(h); if (i >= 0) this.priceLines.splice(i, 1); },
      coordinateToPrice: (y) => 100 - y * 0.1,
      priceToCoordinate: (p) => (100 - p) * 10,
    };
    counts.series.push(s);
    return s;
  };
  const mockChart = {
    applyOptions() {},
    addSeries(t, o, pi) { counts.addSeries += 1; return makeSeries(t, o, pi || 0); },
    removeSeries() { counts.removeSeries += 1; },
    removePane(i) { counts.removePane += 1; panes.splice(i, 1); },
    panes: () => panes,
    priceScale: (_id, pi) => ({ applyOptions(o) { if (pi > 0 && o && o.scaleMargins) counts.subMargins[pi] = o.scaleMargins; }, width: () => 68 }),
    timeScale: () => ({
      applyOptions() {},
      getVisibleLogicalRange: () => visRange,
      setVisibleLogicalRange: (r) => { visRange = r; counts.setVisibleRange.push(r); },
      subscribeVisibleLogicalRangeChange() {},
      coordinateToTime: (x) => 1000 + Math.round(x),
    }),
    subscribeCrosshairMove() {},
    subscribeClick() {},
    remove() {},
  };
  const prevWin = globalThis.window;
  globalThis.window = {
    LightweightCharts: {
      createChart() { counts.createChart += 1; return mockChart; },
      CandlestickSeries: 'C', LineSeries: 'L', HistogramSeries: 'H',
      CrosshairMode: { Normal: 0 }, LineStyle: { Dashed: 2 },
      createSeriesMarkers() { return { setMarkers() { counts.setMarkers += 1; } }; },
    },
  };
  try {
    const container = {
      clientWidth: 800, clientHeight: 500, ownerDocument: null,
      addEventListener() {}, removeEventListener() {},
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 500 }),
      contains: () => false,
    };
    // Deterministic strictly increasing YYYYMMDD bars
    const genDays = (startMs, n, base) => Array.from({ length: n }, (_, i) => {
      const dt = new Date(startMs + i * 86400000);
      const p2 = (x) => (x < 10 ? '0' + x : String(x));
      return {
        t: `${dt.getFullYear()}${p2(dt.getMonth() + 1)}${p2(dt.getDate())}`,
        o: base + i * 0.1, h: base + i * 0.1 + 1, l: base + i * 0.1 - 1, c: base + i * 0.1 + 0.3,
        v: 10000 + i * 200, amount: 5e6 + i * 1e5, amv: 100 + i, amvMa: 98 + i, amvWhite: 96 + i,
      };
    });
    const fakeStore = {
      _style: 'classic',
      _legacyMf: false,
      get() {
        return {
          code: '600519.SH', period: 'd', isTi: false, isIndex: false, visibleBars: 30,
          settings: {
            main: { defaultTrend: { enabled: true, lines: [{ color: '#7C4DFF', visible: true }, { color: '#F9A825', visible: true }] }, ma: { enabled: false, lines: [] }, ma2: { enabled: false, lines: [] }, boll: { enabled: false }, supertrend: { enabled: false }, chanlun: { enabled: false } },
            sub: this._legacyMf
              ? { amount: true, amv: true, mf: true, kdj: true, brick: true, macd: true, rsi: { enabled: false, lines: [] }, paneOrder: ['amount', 'amv', 'mf', 'kdj', 'brick', 'macd', 'rsi'] }
              : { amount: true, amv: true, kdj: true, brick: true, macd: true, rsi: { enabled: false, lines: [] }, paneOrder: ['amount', 'amv', 'kdj', 'brick', 'macd', 'rsi'] },
            tools: { chips: false, adjust: true, bs: true, dn: false, chartStyle: this._style, paneRatios: { d: [], w: [], t: [], m: [] } },
            bg: { on: false, levels: { l2: true, l3: false, stock: false } },
          },
        };
      },
      on: () => () => {},
    };
    const host = createCandleChart(container, fakeStore, null, {});
    host.setData({ code: '600519.SH', period: 'd', bars: genDays(Date.UTC(2025, 2, 1), 40, 100), has_more: true });
    const afterFirst = Object.assign({}, counts);
    assert.equal(counts.createChart, 1);
    assert.ok(afterFirst.addSeries > 5);
    // Non-amount sub-panes (amv/kdj/brick/macd -> panes 2..5) use 0.14/0.14 margins to avoid border tick collisions
    for (let pi = 2; pi <= 5; pi += 1) assert.deepEqual(counts.subMargins[pi], { top: 0.14, bottom: 0.14 });
    assert.equal(counts.subMargins[6], undefined, 'retired mf pane must not be created');
    // Classic mode: legacy stale defaultTrend colors (#7C4DFF / #F9A825) must NEVER override yellow/white theme colors
    assert.equal(counts.series[1].opts.color, 'var(--warn)', 'sYellow must always use pal.line1 in classic');
    assert.equal(counts.series[2].opts.color, 'var(--fg)', 'sWhite must always use pal.white in classic');
    const amtLines = counts.series.filter((s) => s.pi === 1 && s.type === 'L');
    assert.equal(amtLines[0].opts.color, 'var(--accent)', 'amount MA10 must use pal.line2 in classic');
    assert.equal(amtLines[1].opts.color, 'var(--mf-orange)', 'amount MA20 must use pal.mfOrange in classic');
    const macdLines = counts.series.filter((s) => s.pi === 5 && s.type === 'L');
    assert.equal(macdLines[0].opts.color, 'var(--accent)', 'MACD DIF must use pal.accent in classic');
    assert.equal(macdLines[1].opts.color, 'var(--warn)', 'MACD DEA must use pal.warn in classic');
    // Legacy persisted settings containing sub.mf=true & paneOrder with 'mf' must NEVER create an mf sub-pane
    fakeStore._legacyMf = true;
    host.setData({ code: '600519.SH', period: 'd', bars: genDays(Date.UTC(2025, 2, 1), 40, 100), has_more: true });
    assert.equal(panes.length, 6, 'legacy sub.mf=true & paneOrder containing mf must still yield 1 main + 5 sub panes');
    assert.equal(counts.subMargins[6], undefined, 'legacy mf config must not allocate pane 6');
    fakeStore._legacyMf = false;

    // Switch to flagship glass style -> native series become transparent while craft primitives activate in-place
    fakeStore._style = 'glass';
    host.applyTheme();
    assert.equal(counts.series[1].opts.color, 'transparent', 'sYellow delegates to trendPrim in glass');
    assert.equal(counts.series[2].opts.color, 'transparent', 'sWhite delegates to trendPrim in glass');
    assert.equal(amtLines[0].opts.color, 'transparent', 'amount MA10 delegates to smoothLinesPrim in glass');
    assert.equal(macdLines[0].opts.color, 'transparent', 'MACD DIF delegates to macdPrim in glass');
    assert.ok(counts.series[0].prims.some((p) => p.getState && p.getState().style === 'glass' && p.getState().enabled === true));
    fakeStore._style = 'classic';
    host.applyTheme();

    // Switch to another stock with identical template -> ZERO teardown, ZERO addSeries!
    host.setData({ code: '000001.SZ', period: 'd', bars: genDays(Date.UTC(2025, 2, 1), 40, 20), has_more: true });
    assert.equal(counts.createChart, 1);
    assert.equal(counts.addSeries, afterFirst.addSeries, 'same-template stock switch must not recreate series');
    assert.equal(counts.removeSeries, afterFirst.removeSeries, 'same-template stock switch must not remove series');
    assert.equal(counts.removePane, afterFirst.removePane, 'same-template stock switch must not tear down panes');

    // Append older history -> ZERO teardown & range shifted by +added & seamless yellow/white
    const prevFrom = visRange.from;
    host.setData({ bars: genDays(Date.UTC(2025, 1, 10), 10, 18), has_more: false }, { appendOlder: true });
    assert.equal(counts.removePane, afterFirst.removePane);
    assert.equal(host.getLcHandle().bars.length, 50);
    assert.equal(visRange.from, prevFrom + 10);
    // Failed appendOlder unlocks loadingMore without throwing
    host.setData(null, { appendOlder: true, failed: true });

    // Multi-chunk stitch reconciliation: 113-bar null yellow gap in middle chunk is 100% eliminated
    const stitchedBars = Array.from({ length: 480 }, (_, i) => ({
      close: 40 + Math.sin(i / 15) * 5 + i * 0.05,
      yellow: (i >= 240 && i < 353) ? null : (i >= 113 ? 42 : null),
      white: 41 + i * 0.04,
      amv: 100 + i * 0.2,
      amvMa: (i >= 240 && i < 249) ? null : 100 + i * 0.2,
    }));
    const rec = reconcileYellowWhite(stitchedBars, true);
    for (let i = 113; i < 480; i += 1) assert.ok(Number.isFinite(rec.yellow[i]), `yellow[${i}] must be finite after stitch`);
    const recAmv = reconcileAmvMa(stitchedBars);
    for (let i = 9; i < 480; i += 1) assert.ok(Number.isFinite(recAmv[i]), `amvMa[${i}] must be finite after stitch`);

    // Extra API smoke
    host.setBg({ l2: { items: { '20250301': '多' } } });
    host.setTrades([{ date: '20250305', side: 'BUY', mode: 'paper' }]);
    host.setXdxr([{ date: '20250306', fenhong: 10 }]);
    host.setExtraLines([{ price: 22.5, label: '成本' }, { kind: 'alert', dp_id: 'a1', price: 25 }]);
    host.setPreviewLine(21.5, 'buy', '买 21.50');
    host.clearPreviewLine();
    host.applyTheme();
    host.resetView();
    assert.equal(host.priceAtY(100), 90);
    assert.equal(host.yOfPrice(90), 100);
    assert.equal(host.timeAtX(5), 1005);
    host.destroy();
  } finally {
    if (prevWin === undefined) delete globalThis.window;
    else globalThis.window = prevWin;
  }
});

test('createIndPanel: separates K-line indicators and Intraday indicators completely', () => {
  const prevDoc = globalThis.document;
  const pop = {
    id: 'klv2-popover', className: 'klv2-pop', hidden: true, dataset: {}, style: {}, innerHTML: '',
    querySelectorAll: () => [], getBoundingClientRect: () => ({ width: 280, height: 220 }),
  };
  globalThis.document = {
    getElementById: (id) => (id === 'klv2-popover' ? pop : null),
    createElement: () => pop,
    body: { appendChild() {} },
    addEventListener() {}, removeEventListener() {},
  };
  try {
    const st = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
    const panel = createIndPanel(st, null, {});
    assert.equal(typeof panel.openIntradayIndicators, 'function');
    panel.openIndicators(null);
    assert.ok(pop.innerHTML.includes('K线指标') && pop.innerHTML.includes('模板①') && pop.innerHTML.includes('主图指标'));
    assert.ok(!pop.innerHTML.includes('分时副图'), 'K-line popover must not mix intraday sub-panes');
    panel.openIntradayIndicators(null);
    assert.ok(pop.innerHTML.includes('分时指标') && pop.innerHTML.includes('分时副图') && pop.innerHTML.includes('同刻量比背景'));
    assert.ok(!pop.innerHTML.includes('模板①') && !pop.innerHTML.includes('主图指标') && !pop.innerHTML.includes('副图指标'), 'Intraday popover must not mix K-line templates or indicators');
    panel.destroy();
  } finally {
    if (prevDoc === undefined) delete globalThis.document;
    else globalThis.document = prevDoc;
  }
});

test('static contract: line budgets, zero raw hex/rgba, ?v=0.9.72 imports, no banned write substrings', () => {
  const limits = {
    'primitives.js': 540, 'chart_candle.js': 550, 'chart_intraday.js': 550,
    'candle_trend_render.js': 320, 'sub_render.js': 320, 'main_ind_render.js': 320,
  };
  const banned = [
    '.write_text(', '.write_bytes(', '.mkdir(', '.touch(', '.unlink(', '.rmdir(',
    'os.remove(', 'os.rename(', 'json.dump(', 'INSERT INTO', 'UPDATE ', 'DELETE FROM',
    'DROP TABLE', 'CREATE TABLE', 'requests.post', 'subprocess.',
  ];
  for (const [name, maxLines] of Object.entries(limits)) {
    const src = fs.readFileSync(path.join(V2_DIR, name), 'utf8');
    const lines = src.split('\n').length;
    assert.ok(lines <= maxLines, `${name} exceeds line limit: ${lines} > ${maxLines}`);
    assert.deepEqual(src.match(/#[0-9a-fA-F]{3,8}\b/g) || [], [], `${name} contains raw hex`);
    assert.deepEqual(src.match(/rgba?\([^)]*\)/g) || [], [], `${name} contains raw rgb/rgba`);
    const imports = [...src.matchAll(/from\s+['"](\.[^'"]+)['"]/g)].map((m) => m[1]);
    imports.forEach((spec) => assert.ok(spec.endsWith('?v=0.9.72'), `${name} import missing ?v=0.9.72: ${spec}`));
    banned.forEach((tok) => assert.equal(src.includes(tok), false, `${name} contains banned substring ${tok}`));
  }
});

test('compare_view & host: no silent watchlist takeover on 1-stock list, focus-page jump & list-change remount', () => {
  const cmpSrc = fs.readFileSync(path.join(V2_DIR, 'compare_view.js'), 'utf8');
  const hostSrc = fs.readFileSync(path.join(V2_DIR, 'host.js'), 'utf8');
  assert.ok(hostSrc.trimEnd().split('\n').length <= 600, `host.js exceeds 600L budget: ${hostSrc.trimEnd().split('\n').length}`);
  assert.ok(cmpSrc.trimEnd().split('\n').length <= 600, `compare_view.js exceeds 600L budget: ${cmpSrc.trimEnd().split('\n').length}`);
  const mountSlice = cmpSrc.slice(cmpSrc.indexOf('async function mount('), cmpSrc.indexOf('function unmount('));
  assert.equal(mountSlice.includes('fetchFallbackPool'), false, 'compare_view.mount must not silently pull watchlist fallback');
  assert.ok(mountSlice.includes('当前页仅1只'), '1-stock list should surface explicit hint');
  assert.ok(cmpSrc.includes('if (focusOnMount && focusCode)'), 'compare_view must jump to focusCode page on mount');
  assert.ok(hostSrc.includes('lk !== lastCmpListKey'), 'host must remount compareView when st.list changes');
});

test('historical intraday: null prev_close fallback, centered empty state & describeIntradayEmpty', () => {
  const pal = makePalette('dark');
  // 1) Non-empty points with null prev_close falls back to first point open/close instead of blanking out
  const noPre = {
    code: '600570.SH', date: '20200608', prev_close: null, session: { slots: defaultSlots() }, auction: [],
    points: [
      { t: '09:30', open: 84.34, close: 84.34, avg: 84.34, volume: 0, amount: 0 },
      { t: '09:31', open: 84.50, close: 84.80, avg: 84.60, volume: 10000, amount: 846000 },
      { t: '15:00', open: 85.52, close: 85.52, avg: 85.41, volume: 128000, amount: 10946560 },
    ],
  };
  const norm = normalizeIntradayPayload(noPre);
  assert.equal(norm.ok, true);
  assert.equal(norm.preFallback, true);
  assert.equal(norm.preClose, 84.34);
  const cvOk = makeMockCanvas(720, 360);
  const rOk = paintIntradayCanvas(cvOk, noPre, { palette: pal, width: 720, height: 360 });
  assert.ok(rOk && rOk.layout && rOk.series.ok);
  assert.equal(cvOk.stackDepth(), 0);

  // 2) Truly empty payload renders centered title + wrapped body (clear of top-left HUD, never at 12,12)
  const cvEmpty = makeMockCanvas(600, 300);
  const rEmpty = paintIntradayCanvas(cvEmpty, null, {
    palette: pal, width: 600, height: 300, padT: 48,
    emptyTitle: '暂无历史分时（2003-06-09）',
    emptyText: '2003-06-09 暂无历史分时数据（eltdx 服务器未收录该日分钟数据，或当日停牌/非交易日）',
  });
  assert.equal(rEmpty.layout, null);
  assert.equal(cvEmpty.stackDepth(), 0);
  assert.equal(cvEmpty.finalAlpha(), 1);
  const texts = cvEmpty.ops.filter((o) => o.op === 'fillText');
  assert.ok(texts.length >= 2, 'expected title + body lines');
  assert.ok(texts.some((o) => o.text === '暂无历史分时（2003-06-09）'));
  assert.ok(texts.every((o) => o.x === 300 && o.y >= 48), 'empty state must be centered and clear of top HUD');

  // 3) describeIntradayEmpty covers historical with/without reason and today empty
  const h1 = describeIntradayEmpty({ date: '20030609', reason: '2003-06-09 暂无历史分时数据' }, '20030609');
  assert.equal(h1.isHist, true);
  assert.equal(h1.title, '暂无历史分时（2003-06-09）');
  assert.ok(h1.body.includes('2003-06-09'));
  const h2 = describeIntradayEmpty({ date: '20030609' }, '20030609');
  assert.ok(h2.body.includes('eltdx'));
  const t0 = describeIntradayEmpty(null, null);
  assert.equal(t0.isHist, false);
  assert.equal(t0.title, '暂无分时数据');

  // 4) Line budgets for host_chrome.js & styles.js
  for (const [f, lim] of [['host_chrome.js', 600], ['styles.js', 600]]) {
    const n = fs.readFileSync(path.join(V2_DIR, f), 'utf8').trimEnd().split('\n').length;
    assert.ok(n <= lim, `${f} exceeds ${lim}L budget: ${n}`);
  }
});

test('calcIntradayKDJ: standard KDJ(9,3,3) math, flat-price guard & high/low preservation', () => {
  assert.deepEqual(calcIntradayKDJ([]), { k: [], d: [], j: [] });

  // 1) Flat-price guard: constant close returns 50 (never 0) across all bars
  const flatBars = Array.from({ length: 12 }, () => ({ close: 10 }));
  const flat = calcIntradayKDJ(flatBars);
  for (let i = 0; i < flatBars.length; i += 1) {
    assert.equal(flat.k[i], 50, `flat k[${i}] must stay 50`);
    assert.equal(flat.d[i], 50, `flat d[${i}] must stay 50`);
    assert.equal(flat.j[i], 50, `flat j[${i}] must stay 50`);
  }

  // 2) Exact math & high/low usage (bar 1 high=12 keeps RSV=50; without high it would be 100)
  const hlBars = [
    { close: 10, high: 10, low: 10 },
    { close: 11, high: 12, low: 10 },
    { close: 12, high: 12, low: 11 },
  ];
  const res = calcIntradayKDJ(hlBars);
  assert.equal(res.k[0], 50);
  assert.equal(res.k[1], 50);
  assert.equal(res.d[1], 50);
  assert.equal(res.j[1], 50);
  assert.ok(Math.abs(res.k[2] - 200 / 3) < 1e-9);
  assert.ok(Math.abs(res.d[2] - 500 / 9) < 1e-9);
  assert.ok(Math.abs(res.j[2] - 800 / 9) < 1e-9);

  // Close-only bars diverge at bar 1 because high falls back to close (11) -> RSV=100 -> K=200/3
  const closeOnly = calcIntradayKDJ([{ close: 10 }, { close: 11 }, { close: 12 }]);
  assert.ok(Math.abs(closeOnly.k[1] - 200 / 3) < 1e-9);

  // 3) Limit-up flat streak carries prevRsv (100) instead of collapsing to 0
  const limitUp = hlBars.concat(Array.from({ length: 12 }, () => ({ close: 12, high: 12, low: 12 })));
  const lu = calcIntradayKDJ(limitUp);
  assert.ok(lu.k[lu.k.length - 1] > 99 && lu.d[lu.d.length - 1] > 97 && lu.j[lu.j.length - 1] > 99);

  // 4) buildIntradayVolSeries & normalizeIntradayPayload preserve high/low with close fallback
  const slots = defaultSlots();
  const payload = {
    date: '20261210', prev_close: 10, session: { slots },
    points: [
      { t: '09:30', close: 10.1, high: 10.4, low: 9.9, volume: 100, amount: 1010 },
      { t: '09:31', close: 10.2, volume: 120, amount: 1224 },
    ],
  };
  const vs = buildIntradayVolSeries(payload);
  assert.equal(vs.high[0], 10.4);
  assert.equal(vs.low[0], 9.9);
  assert.equal(vs.high[1], 10.2);
  assert.equal(vs.low[1], 10.2);
  const norm = normalizeIntradayPayload(payload);
  assert.equal(norm.high[0], 10.4);
  assert.equal(norm.low[0], 9.9);
  assert.equal(norm.high[1], 10.2);
  assert.equal(norm.low[1], 10.2);
});

test('intraday KDJ(9,3,3) canvas rendering & sub-pane double-click solo zoom', () => {
  const pal = makePalette('dark');
  const sample = makeSampleIntraday({ date: '20261210', count: 160 });

  // 1) Layout soloSub geometry
  const layNorm = computeIntradayLayout(800, 460, { preClose: 100, halfPct: 4, subPanes: ['vol', 'macd', 'kdj'] });
  const laySolo = computeIntradayLayout(800, 460, { preClose: 100, halfPct: 4, subPanes: ['vol', 'macd', 'kdj'], soloSub: 'kdj' });
  assert.equal(layNorm.soloSub, null);
  assert.equal(laySolo.soloSub, 'kdj');
  assert.deepEqual(Object.keys(laySolo.subRects), ['kdj']);
  assert.ok(laySolo.subRects.kdj.h > layNorm.subRects.kdj.h * 2, `solo height ${laySolo.subRects.kdj.h} must exceed 2x normal ${layNorm.subRects.kdj.h}`);
  assert.ok(laySolo.subRects.kdj.h >= 80 && laySolo.priceRect.h >= 64);
  assert.ok(laySolo.auctionZones && laySolo.auctionZones.volBand.y >= laySolo.priceRect.y);
  // Ignored in compact or unknown key
  assert.equal(computeIntradayLayout(320, 180, { compact: true, subPanes: ['vol', 'kdj'], soloSub: 'kdj' }).soloSub, null);
  assert.equal(computeIntradayLayout(800, 460, { subPanes: ['vol'], soloSub: 'kdj' }).soloSub, null);

  // 2) Normal vs solo paint output
  const cvNorm = makeMockCanvas(800, 460);
  paintIntradayCanvas(cvNorm, sample, { palette: pal, width: 800, height: 460, subPanes: ['vol', 'macd', 'kdj'] });
  const normTxt = cvNorm.ops.filter((o) => o.op === 'fillText').map((o) => o.text);
  assert.ok(normTxt.includes('KDJ(9,3,3)') && normTxt.some((t) => t.startsWith('K ')) && normTxt.some((t) => t.startsWith('D ')) && normTxt.some((t) => t.startsWith('J ')));
  assert.equal(normTxt.some((t) => t.startsWith('短 ') || t.startsWith('长 ')), false);
  assert.equal(normTxt.includes('[双击还原]'), false);

  const cvSolo = makeMockCanvas(800, 460);
  const resSolo = paintIntradayCanvas(cvSolo, sample, { palette: pal, width: 800, height: 460, subPanes: ['vol', 'macd', 'kdj'], soloSub: 'kdj' });
  assert.equal(resSolo.layout.soloSub, 'kdj');
  assert.equal(cvSolo.stackDepth(), 0);
  assert.equal(cvSolo.finalAlpha(), 1);
  const soloTexts = cvSolo.ops.filter((o) => o.op === 'fillText');
  assert.ok(soloTexts.some((o) => o.text === '[双击还原]' && o.style === pal.accent), 'expected [双击还原] badge in accent');
  assert.ok(soloTexts.some((o) => o.text === 'KDJ(9,3,3)'));
  assert.ok(soloTexts.some((o) => o.text === '20') && soloTexts.some((o) => o.text === '50') && soloTexts.some((o) => o.text === '80'), 'expected 20/50/80 KDJ reference ticks');
  assert.equal(soloTexts.some((o) => o.text === 'MACD' || o.text === '成交量'), false, 'hidden sub-panes must not paint legends');

  // 3) Interactive createIntradayChart dblclick toggle, auto-reset, clearSolo & destroy cleanup
  const listeners = new Map();
  const mockCv = makeMockCanvas(800, 460);
  mockCv.className = '';
  mockCv.getBoundingClientRect = () => ({ left: 10, top: 20, width: 800, height: 460 });
  mockCv.addEventListener = (ev, fn) => { if (!listeners.has(ev)) listeners.set(ev, new Set()); listeners.get(ev).add(fn); };
  mockCv.removeEventListener = (ev, fn) => { listeners.get(ev)?.delete(fn); };
  const fakeDoc = {
    createElement: () => mockCv,
    documentElement: { getAttribute: () => 'dark' },
    defaultView: { getComputedStyle: () => ({ getPropertyValue: () => '' }) },
  };
  const container = {
    ownerDocument: fakeDoc,
    appendChild(el) { el.parentNode = container; },
    removeChild(el) { el.parentNode = null; },
  };
  const st = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
  st.applySettings({ tools: { intradaySub: ['vol', 'macd', 'kdj'] } });
  const chart = createIntradayChart(container, st, null, {});
  chart.setData(sample, { palette: pal, width: 800, height: 460 });
  assert.equal(chart.getSolo(), null);

  const fireDbl = (x, y) => {
    let prevented = false, stopped = false;
    const ev = { clientX: 10 + x, clientY: 20 + y, preventDefault() { prevented = true; }, stopPropagation() { stopped = true; } };
    (listeners.get('dblclick') || []).forEach((fn) => fn(ev));
    return { prevented, stopped };
  };
  const kdjR = layNorm.subRects.kdj;
  // Double-click at separator/legend tolerance (y = r.y - 3) enters solo
  const hit1 = fireDbl(kdjR.x + 40, kdjR.y - 3);
  assert.equal(hit1.prevented, true);
  assert.equal(hit1.stopped, true);
  assert.equal(chart.getSolo(), 'kdj');
  // Second double-click inside solo KDJ restores normal layout
  const hit2 = fireDbl(laySolo.subRects.kdj.x + 40, laySolo.subRects.kdj.y + 40);
  assert.equal(hit2.prevented, true);
  assert.equal(chart.getSolo(), null);
  // Solo MACD then remove MACD from store settings -> auto-resets soloSub to null
  fireDbl(layNorm.subRects.macd.x + 40, layNorm.subRects.macd.y + 10);
  assert.equal(chart.getSolo(), 'macd');
  st.applySettings({ tools: { intradaySub: ['vol', 'kdj'] } });
  assert.equal(chart.getSolo(), null);
  // Solo vol (recomputed 2-pane layout) then clearSolo()
  const lay2 = computeIntradayLayout(800, 460, { preClose: 100, halfPct: 4, subPanes: ['vol', 'kdj'] });
  fireDbl(lay2.subRects.vol.x + 40, lay2.subRects.vol.y + 10);
  assert.equal(chart.getSolo(), 'vol');
  chart.clearSolo();
  assert.equal(chart.getSolo(), null);
  chart.destroy();
  assert.equal(listeners.get('dblclick')?.size || 0, 0, 'destroy must remove dblclick listener');
});

test('calcBullBearMetrics: thrust, climax anchors, 4-dim tug & no-MF graceful reweight', () => {
  assert.deepEqual(calcBullBearMetrics([], [], []), { thrust: [], climaxes: [], tug: [] });

  // Construct bars: calm base -> bullish climax -> bearish climax
  const bars = [
    { open: 10.0, high: 10.2, low: 9.8, close: 10.0, amount: 1e8, mfMain: 100 },
    { open: 10.0, high: 10.3, low: 9.9, close: 10.1, amount: 1e8, mfMain: 200 },
    { open: 10.1, high: 10.4, low: 10.0, close: 10.2, amount: 1e8, mfMain: 300 },
    // Bull climax: high volume (>= 1.25x avg), strong close (CLV > 0.52), positive mfMain, c >= o
    { open: 10.2, high: 11.0, low: 10.1, close: 10.95, amount: 3.2e8, mfMain: 4200 },
    // Neutral low-volume bar
    { open: 10.9, high: 11.1, low: 10.8, close: 10.95, amount: 0.6e8, mfMain: 50 },
    // Bear climax: high volume, long upper wick & weak close (CLV < -0.45), negative mfMain
    { open: 10.95, high: 11.6, low: 10.1, close: 10.15, amount: 3.4e8, mfMain: -4800 },
  ];
  const yellow = [9.8, 9.9, 10.0, 10.1, 10.2, 10.6];
  const white = [10.0, 10.1, 10.2, 10.6, 10.7, 10.3];

  const m = calcBullBearMetrics(bars, yellow, white);
  assert.equal(m.thrust.length, bars.length);
  assert.equal(m.climaxes.length, bars.length);
  assert.equal(m.tug.length, bars.length);
  for (let i = 0; i < bars.length; i += 1) {
    assert.ok(m.thrust[i] >= -1 && m.thrust[i] <= 1, `thrust[${i}] out of range`);
    const t = m.tug[i];
    assert.equal(t.bull + t.bear, 100, `tug[${i}] bull+bear must equal 100`);
    assert.ok(t.bull >= 6 && t.bull <= 94, `tug[${i}].bull clamped [6,94]`);
    assert.equal(t.hasMf, true);
    assert.ok(Number.isFinite(t.dCandle) && Number.isFinite(t.dMf) && Number.isFinite(t.dChip) && Number.isFinite(t.dTrend));
  }
  assert.equal(m.climaxes[3], 1, 'high-vol bullish breakout must emit +1 climax');
  assert.equal(m.climaxes[4], 0, 'low-vol bar must not emit climax');
  assert.equal(m.climaxes[5], -1, 'high-vol rejection bar must emit -1 climax');
  assert.ok(m.thrust[3] > 0.3, 'bullish climax bar should have positive thrust');
  assert.ok(m.tug[3].bull > m.tug[5].bull, 'bullish bar must score higher tug.bull than bearish bar');

  // Graceful reweight when mfMain is absent & yellow/white are null
  const noMfBars = bars.map(({ mfMain: _drop, ...rest }) => rest);
  const mNoMf = calcBullBearMetrics(noMfBars, null, null);
  assert.equal(mNoMf.tug.length, bars.length);
  for (const t of mNoMf.tug) {
    assert.equal(t.hasMf, false);
    assert.equal(t.dMf, null);
    assert.equal(t.bull + t.bear, 100);
    assert.ok(Number.isFinite(t.dCandle) && Number.isFinite(t.dChip) && Number.isFinite(t.dTrend));
  }
  assert.equal(mNoMf.climaxes[3], 1, 'no-MF bull climax still detected via price/vol');
  assert.equal(mNoMf.climaxes[5], -1, 'no-MF bear climax still detected via price/vol');
});

test('createBgBandsPrimitive: whisper-soft breathing cloud polygons + climax anchors (zero ribbon rects)', () => {
  const palDark = makePalette('dark');
  const palLight = makePalette('light');
  const bars = [
    { time: 1000, low: 9.5, high: 10.5 },
    { time: 1001, low: 10.0, high: 11.2 },
    { time: 1002, low: 10.4, high: 11.6 },
    { time: 1003, low: 9.2, high: 10.8 },
  ];
  const yellow = [10.0, 10.1, 10.6, 10.7];
  const white = [10.4, 10.8, 10.2, 9.8]; // seg 0 bull (w>=y), seg 1 bull (21.0>=20.7), seg 2 bear (20.0<21.3)
  const thrust = [0.8, 0.9, -0.5, -0.9];
  const climaxes = [0, 1, 0, -1];
  const mockChart = { timeScale: () => ({ logicalToCoordinate: (i) => 30 + i * 24 }), panes: () => [{ getHeight: () => 220 }] };
  const mockSeries = { priceToCoordinate: (p) => 200 - p * 10 };

  const runDraw = (opts) => {
    const cv = makeMockCanvas(400, 220);
    const prim = createBgBandsPrimitive(Object.assign({ palette: palDark, bars, yellow, white, thrust, climaxes }, opts));
    assert.equal(prim.paneViews()[0].zOrder(), 'bottom', 'breathing cloud must paint strictly behind candles');
    prim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
    prim.paneViews()[0].renderer().draw({
      useBitmapCoordinateSpace(fn) {
        fn({ context: cv.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 400, height: 220 } });
      },
    });
    assert.equal(cv.stackDepth(), 0, 'save/restore must be balanced');
    assert.equal(cv.finalAlpha(), 1, 'globalAlpha must restore to 1');
    return cv;
  };

  // 1) Anchors only (breathing cloud retired to avoid colliding with glass silk ribbon): ZERO fillRects, 2 climax dots (outer halo + core = 4 arcs)
  const cv = runDraw({ enabled: true, showAnchors: true });
  assert.equal(cv.ops.filter((o) => o.op === 'fillRect').length, 0, 'must NEVER emit old bottom ribbon fillRects');
  const arcs = cv.ops.filter((o) => o.op === 'arc');
  assert.equal(arcs.length, 4, 'expected 2 climax dots x (halo + core)');
  assert.ok(arcs[0].y > mockSeries.priceToCoordinate(bars[1].low), 'bull climax dot sits below bar low');
  assert.ok(arcs[2].y < mockSeries.priceToCoordinate(bars[3].high), 'bear climax dot sits above bar high');
  const fills = cv.ops.filter((o) => o.op === 'fill');
  assert.equal(fills.length, 4);
  assert.equal(fills[1].style, palDark.up);
  assert.equal(fills[3].style, palDark.down);
  assert.ok(Math.abs(fills[1].alpha - 0.94) < 1e-6);

  // Anchors off / disabled -> 0 ops
  assert.equal(runDraw({ palette: palLight, enabled: true, showAnchors: false }).ops.length, 0);
  assert.equal(runDraw({ enabled: false }).ops.length, 0);
});

test('createTugWidget: Node-safe no-op, DOM render, drag persistence, flip-up & resetPos', () => {
  // 1) Node-safe no-op when container is null
  const noop = createTugWidget(null);
  assert.equal(noop.el, null);
  noop.update({ bull: 60, bear: 40 }, true);
  noop.resetPos();
  noop.reposition();
  noop.destroy();

  // 2) Mock DOM + storage for drag, persistence, flip-up, and reset
  const storeMap = new Map();
  const storage = {
    getItem: (k) => (storeMap.has(k) ? storeMap.get(k) : null),
    setItem: (k, v) => { storeMap.set(k, String(v)); },
    removeItem: (k) => { storeMap.delete(k); },
  };
  const makeMockEl = () => {
    const cls = new Set();
    const evs = new Map();
    let htmlSets = 0;
    let htmlVal = '';
    return {
      className: '', hidden: false, dataset: {}, style: {}, offsetWidth: 152, offsetHeight: 34, parentNode: null,
      get innerHTML() { return htmlVal; },
      set innerHTML(v) { htmlSets += 1; htmlVal = v; },
      get htmlSets() { return htmlSets; },
      setAttribute(k, v) { if (k === 'data-el') this.dataset.el = v; },
      classList: {
        toggle(c, on) { if (on) cls.add(c); else cls.delete(c); },
        contains(c) { return cls.has(c); },
      },
      addEventListener(ev, fn) { if (!evs.has(ev)) evs.set(ev, new Set()); evs.get(ev).add(fn); },
      removeEventListener(ev, fn) { evs.get(ev)?.delete(fn); },
      fire(ev, e) { (evs.get(ev) || []).forEach((fn) => fn(e)); },
      listenerCount(ev) { return evs.get(ev)?.size || 0; },
      setPointerCapture() {}, releasePointerCapture() {},
    };
  };
  const docEvs = new Map();
  const fakeDoc = {
    createElement: () => makeMockEl(),
    addEventListener(ev, fn) { if (!docEvs.has(ev)) docEvs.set(ev, new Set()); docEvs.get(ev).add(fn); },
    removeEventListener(ev, fn) { docEvs.get(ev)?.delete(fn); },
  };
  const container = {
    clientWidth: 800, clientHeight: 400, ownerDocument: fakeDoc,
    appendChild(el) { el.parentNode = container; },
    removeChild(el) { el.parentNode = null; },
  };

  const w = createTugWidget(container, { storage });
  assert.equal(w.el.className, 'klv2-tug-widget');
  assert.equal(w.el.dataset.el, 'tugWidget');
  assert.equal(w.el.hidden, true);

  // Update renders compact pill + 4-dim breakdown, dedupes identical snapshots
  const snap = { bull: 74, bear: 26, dCandle: 72, dMf: 84, hasMf: true, dChip: 81, dTrend: 66 };
  w.update(snap, true);
  assert.equal(w.el.hidden, false);
  assert.ok(w.el.innerHTML.includes('多 <b>74</b>') && w.el.innerHTML.includes('<b>26</b> 空'));
  assert.ok(w.el.innerHTML.includes('width:74%') && w.el.innerHTML.includes('width:26%'));
  assert.ok(w.el.innerHTML.includes('承接') && w.el.innerHTML.includes('主力') && w.el.innerHTML.includes('81%'));
  const setsAfter1 = w.el.htmlSets;
  w.update(Object.assign({}, snap), true);
  assert.equal(w.el.htmlSets, setsAfter1, 'identical tug snapshot must not thrash DOM');
  // Without MF shows em-dash
  w.update({ bull: 52, bear: 48, dCandle: 55, dMf: null, hasMf: false, dChip: 50, dTrend: 51 }, true);
  assert.ok(w.el.innerHTML.includes('主力 <b>—</b>'));

  // Default placement sits near top-right clear of price scale & daily chips label (cw - pw - 78 = 570, top = 44)
  assert.equal(w.el.style.left, '570px');
  assert.equal(w.el.style.top, '44px');
  assert.equal(w.el.classList.contains('is-flip-up'), false);

  // Simulate pointer drag down to bottom-left (triggers .is-drag, .is-flip-up & persists rx/ry)
  let stopped = false;
  w.el.fire('pointerdown', { button: 0, pointerId: 1, clientX: 600, clientY: 40, preventDefault() {}, stopPropagation() { stopped = true; } });
  assert.equal(stopped, true, 'pointerdown must stopPropagation so chart does not pan');
  assert.equal(w.el.classList.contains('is-drag'), true);
  w.el.fire('pointermove', { pointerId: 1, clientX: 80, clientY: 320, preventDefault() {}, stopPropagation() {} });
  assert.equal(w.el.classList.contains('is-flip-up'), true, 'near bottom edge must set .is-flip-up');
  w.el.fire('pointerup', { pointerId: 1, stopPropagation() {} });
  assert.equal(w.el.classList.contains('is-drag'), false);
  const saved = JSON.parse(storage.getItem('v2.kline.tugPos'));
  assert.ok(saved && saved.rx >= 0 && saved.rx < 0.2 && saved.ry > 0.65, 'persisted relative rx/ry position');

  // New instance restores persisted position
  const w2 = createTugWidget(container, { storage });
  w2.update(snap, true);
  assert.equal(w2.el.style.left, w.el.style.left);
  assert.equal(w2.el.style.top, w.el.style.top);
  assert.equal(w2.el.classList.contains('is-flip-up'), true);
  w2.destroy();

  // resetPos clears storage and snaps back to default position
  w.resetPos();
  assert.equal(storage.getItem('v2.kline.tugPos'), null);
  assert.equal(w.el.style.left, '570px');
  assert.equal(w.el.style.top, '44px');
  assert.equal(w.el.classList.contains('is-flip-up'), false);

  // Hide + destroy cleanup
  w.update(null, false);
  assert.equal(w.el.hidden, true);
  w.destroy();
  assert.equal(w.el.parentNode, null);
  assert.equal(w.el.listenerCount('pointerdown'), 0);
});

test('canvasBg backdrop presets, store defaults & ind_panel 1+3 combo controls', () => {
  // 1) Store defaults & canvasBg sanitization
  const st = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
  assert.equal(st.get().settings.tools.canvasBg, 'horz');
  assert.deepEqual(st.get().settings.bg, { on: false, anchors: true, tug: true, levels: { l2: true, l3: false, stock: false } });
  st.applySettings({ tools: { canvasBg: 'invalid_val' } });
  assert.equal(st.get().settings.tools.canvasBg, 'horz');

  // 2) createCandleChart applies horz/dots/none/grid LC grid options + container.dataset.canvasBg
  let initGrid = null;
  let lastGrid = null;
  const mockChart = {
    applyOptions(o) { if (o && o.grid) lastGrid = o.grid; },
    addSeries: () => ({ setData() {}, applyOptions() {}, attachPrimitive() {}, createPriceLine: () => ({ applyOptions() {} }), removePriceLine() {}, coordinateToPrice: () => 10, priceToCoordinate: () => 50 }),
    removeSeries() {}, removePane() {},
    panes: () => [{ getHeight: () => 300, getSeries: () => [], setStretchFactor: () => {} }],
    priceScale: () => ({ applyOptions() {}, width: () => 64 }),
    timeScale: () => ({ applyOptions() {}, getVisibleLogicalRange: () => ({ from: 0, to: 40 }), setVisibleLogicalRange() {}, subscribeVisibleLogicalRangeChange() {}, coordinateToTime: () => 1000 }),
    subscribeCrosshairMove() {}, subscribeClick() {}, remove() {},
  };
  const prevWin = globalThis.window;
  globalThis.window = {
    LightweightCharts: {
      createChart(_el, o) { initGrid = o.grid; return mockChart; },
      CandlestickSeries: 'C', LineSeries: 'L', HistogramSeries: 'H',
      CrosshairMode: { Normal: 0 }, LineStyle: { Dotted: 1, Dashed: 2, SparseDotted: 4 },
      createSeriesMarkers: () => ({ setMarkers() {} }),
    },
  };
  try {
    const container = {
      clientWidth: 800, clientHeight: 420, dataset: {}, ownerDocument: null,
      addEventListener() {}, removeEventListener() {},
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 420 }),
      contains: () => false,
    };
    const host = createCandleChart(container, st, null, {});
    assert.equal(container.dataset.canvasBg, 'horz');
    assert.equal(initGrid.vertLines.visible, false, 'default horz backdrop disables vertical gridlines');
    assert.equal(initGrid.horzLines.visible, true, 'default horz backdrop keeps horizontal guides');
    assert.equal(initGrid.horzLines.style, 4, 'uses SparseDotted style');

    st.applySettings({ tools: { canvasBg: 'dots' } });
    assert.equal(container.dataset.canvasBg, 'dots');
    assert.equal(lastGrid.vertLines.visible, false);
    assert.equal(lastGrid.horzLines.visible, false, 'dots hides LC horizontal lines');

    st.applySettings({ tools: { canvasBg: 'none' } });
    assert.equal(container.dataset.canvasBg, 'none');
    assert.equal(lastGrid.vertLines.visible, false);
    assert.equal(lastGrid.horzLines.visible, false, 'none hides both LC gridlines');

    st.applySettings({ tools: { canvasBg: 'grid' } });
    assert.equal(container.dataset.canvasBg, 'grid');
    assert.equal(lastGrid.vertLines.visible, true);
    assert.equal(lastGrid.horzLines.visible, true);

    assert.equal(typeof host.resetTugPos, 'function');
    host.resetTugPos();
    host.setBg(null);
    host.destroy();
  } finally {
    if (prevWin === undefined) delete globalThis.window;
    else globalThis.window = prevWin;
  }

  // 3) ind_panel layers popover renders Bull-Bear 1+3 Combo & Canvas Backdrop controls + handlers
  const prevDoc = globalThis.document;
  const pop = {
    id: 'klv2-popover', className: 'klv2-pop', hidden: true, dataset: {}, style: {}, innerHTML: '',
    querySelectorAll: () => [], getBoundingClientRect: () => ({ width: 280, height: 280 }),
  };
  globalThis.document = {
    getElementById: (id) => (id === 'klv2-popover' ? pop : null),
    createElement: () => pop, body: { appendChild() {} }, addEventListener() {}, removeEventListener() {},
  };
  try {
    let resetCalls = 0;
    const panel = createIndPanel(st, null, { onResetTugPos: () => { resetCalls += 1; } });
    panel.openLayers(null);
    assert.ok(pop.innerHTML.includes('多空博弈（锚点 + 拔河）'));
    assert.ok(pop.innerHTML.includes('开启多空博弈'));
    assert.equal(pop.innerHTML.includes('呼吸云（黄白线间）'), false, 'redundant breathing cloud control must be removed');
    assert.ok(pop.innerHTML.includes('强博弈锚点'));
    assert.ok(pop.innerHTML.includes('拔河微条（可拖动）'));
    assert.ok(pop.innerHTML.includes('重置拔河位置'));
    assert.ok(pop.innerHTML.includes('画布背景') && pop.innerHTML.includes('点阵'));
    assert.equal(pop.innerHTML.includes('多空共振灯带'), false, 'old ribbon copy must be removed');

    // Clicking canvasBg preset & tug_reset button
    pop.onclick({ stopPropagation() {}, target: { closest: () => ({ dataset: { act: 'cbg', v: 'dots' } }) } });
    assert.equal(st.get().settings.tools.canvasBg, 'dots');
    pop.onclick({ stopPropagation() {}, target: { closest: () => ({ dataset: { act: 'tug_reset' } }) } });
    assert.equal(resetCalls, 1);

    // Toggling bg_on and bg_part updates bg & hasActiveLayers
    assert.equal(panel.hasActiveLayers(), false);
    pop.onchange({ target: { dataset: { act: 'bg_on' }, checked: true } });
    assert.equal(st.get().settings.bg.on, true);
    assert.equal(panel.hasActiveLayers(), true);
    pop.onchange({ target: { dataset: { act: 'bg_part', part: 'anchors' }, checked: false } });
    assert.equal(st.get().settings.bg.on, true);
    pop.onchange({ target: { dataset: { act: 'bg_part', part: 'tug' }, checked: false } });
    assert.equal(st.get().settings.bg.on, false, 'unchecking both parts auto-disables bg.on');
    panel.destroy();
  } finally {
    if (prevDoc === undefined) delete globalThis.document;
    else globalThis.document = prevDoc;
  }

  // 4) Guard against old rejected Regime Ribbon / .klv2-regime-pill leftovers & tug stacking context
  for (const f of ['sub_legend.js', 'primitives.js', 'chart_candle.js', 'ind_panel.js', 'host_chrome.js', 'host.js', 'styles.js']) {
    const src = fs.readFileSync(path.join(V2_DIR, f), 'utf8');
    assert.equal(src.includes('klv2-regime-pill'), false, `${f} must not retain rejected .klv2-regime-pill`);
    assert.equal(src.includes('buildRegimeReadout'), false, `${f} must not retain rejected buildRegimeReadout`);
  }
  const cssSrc = fs.readFileSync(path.join(V2_DIR, 'styles.js'), 'utf8');
  assert.ok(cssSrc.includes('#klv2CandlePane{isolation:isolate;'), '#klv2CandlePane must isolate LC z-index:50 separators');
  assert.ok(cssSrc.includes('.klv2-tug-widget{position:absolute;z-index:60;'), '.klv2-tug-widget must sit above LC pane separators');
  assert.ok(cssSrc.includes('.klv2-climax-tip{position:absolute;z-index:62;'), '.klv2-climax-tip must float above tug & separators');
});

test('climaxReasons & createTugWidget.setTip: pure objective facts, zero subjective narrative & tooltip clamping', () => {
  const base = Array.from({ length: 12 }, (_, i) => ({ open: 20, high: 20.4, low: 19.8, close: 20.1, amount: 2e8, mfMain: 100 }));
  // Bar 12: high-vol long lower wick with positive MF -> 量 + 主力 + 下影 %
  base.push({ open: 20.0, high: 20.3, low: 18.8, close: 20.15, amount: 6e8, mfMain: 4500 });
  // Bar 13: high-vol high close without long lower wick -> 量 + 主力 + 收位 %
  base.push({ open: 20.2, high: 21.6, low: 20.15, close: 21.55, amount: 7e8, mfMain: 8000 });
  // Bar 14: high-vol long upper wick with negative MF -> 量 + 主力 + 上影 %
  base.push({ open: 21.4, high: 22.8, low: 21.2, close: 21.5, amount: 6.5e8, mfMain: -5200 });
  // Bar 15: high-vol low close with negative MF -> 量 + 主力 + 收位 %
  base.push({ open: 21.4, high: 21.45, low: 19.9, close: 19.95, amount: 6.5e8, mfMain: -6800 });

  const y = base.map(() => 20.0), w = base.map(() => 20.2);
  const res = calcBullBearMetrics(base, y, w);
  assert.equal(res.climaxReasons[0], null, 'normal bar has null climaxReason');
  assert.equal(res.tug[0].climax, null);
  assert.equal(res.climaxReasons[12].dir, 1);
  assert.match(res.climaxReasons[12].label, /^量 \d+\.\dx$/);
  assert.ok(res.climaxReasons[12].meta.includes('主力 +') && res.climaxReasons[12].meta.includes('下影 '), res.climaxReasons[12].meta);
  assert.match(res.climaxReasons[13].label, /^量 \d+\.\dx$/);
  assert.ok(res.climaxReasons[13].meta.includes('主力 +') && res.climaxReasons[13].meta.includes('收位 '), res.climaxReasons[13].meta);
  assert.equal(res.climaxReasons[14].dir, -1);
  assert.ok(res.climaxReasons[14].meta.includes('主力 -') && res.climaxReasons[14].meta.includes('上影 '), res.climaxReasons[14].meta);
  assert.equal(res.climaxReasons[15].dir, -1);
  assert.ok(res.climaxReasons[15].meta.includes('主力 -') && res.climaxReasons[15].meta.includes('收位 '), res.climaxReasons[15].meta);
  assert.deepEqual(res.tug[13].climax, res.climaxReasons[13]);

  // Zero subjective narrative words allowed
  const bannedWords = ['反攻', '承接', '强攻', '派发', '砸盘', '压制', '抛压'];
  for (const r of res.climaxReasons) {
    if (!r) continue;
    for (const bw of bannedWords) {
      assert.equal((r.label + ' ' + r.meta).includes(bw), false, `must not contain subjective word "${bw}"`);
    }
  }

  // DOM tooltip & detail row check
  const children = [];
  const makeEl = () => {
    const cls = new Set();
    return {
      className: '', dataset: {}, style: {}, hidden: false, innerHTML: '', offsetWidth: 160, offsetHeight: 26, parentNode: null,
      setAttribute() {}, addEventListener() {}, removeEventListener() {},
      classList: { toggle(k, on) { if (on) cls.add(k); else cls.delete(k); }, add(k) { cls.add(k); }, remove(k) { cls.delete(k); }, contains(k) { return cls.has(k); } },
    };
  };
  const container = {
    clientWidth: 800, clientHeight: 420,
    ownerDocument: { createElement: makeEl, addEventListener() {}, removeEventListener() {} },
    appendChild(n) { n.parentNode = container; children.push(n); },
    removeChild(n) { n.parentNode = null; const i = children.indexOf(n); if (i >= 0) children.splice(i, 1); },
  };
  const tw = createTugWidget(container);
  assert.equal(children.length, 2, 'appends tugWidget and climaxTip');
  const tipEl = children[1];
  assert.equal(tipEl.hidden, true);
  tw.update(res.tug[13], true);
  assert.ok(tw.el.innerHTML.includes('klv2-tug-climax') && tw.el.innerHTML.includes(res.climaxReasons[13].label) && tw.el.innerHTML.includes('收位 '));
  tw.setTip({ x: 760, y: 200, dir: 1, label: '量 2.5x', meta: '主力 +0.80亿 · 收位 97%' });
  assert.equal(tipEl.hidden, false);
  assert.equal(tipEl.classList.contains('is-up'), true);
  assert.ok(tipEl.innerHTML.includes('量 2.5x') && tipEl.innerHTML.includes('主力 +0.80亿 · 收位 97%'));
  assert.ok(parseInt(tipEl.style.left, 10) <= 800 - 160 - 72, 'climax tip must clear right price scale');
  assert.equal(tipEl.style.top, '210px');
  tw.setTip(null);
  assert.equal(tipEl.hidden, true);
  tw.destroy();
  assert.equal(children.length, 0);
});

test('chartStyle craft primitives: glass/vol candles, silk/slope MAs, KDJ single-needle backdrop & store/UI', () => {
  const pal = makePalette('dark');
  const cv = makeMockCanvas(480, 240);
  const target = {
    useBitmapCoordinateSpace(fn) {
      fn({ context: cv.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 480, height: 240 } });
    },
  };
  const mockChart = {
    timeScale: () => ({
      logicalToCoordinate: (i) => 20 + i * 24,
      timeToCoordinate: (t) => 20 + (t - 1000) * 24,
      getVisibleLogicalRange: () => ({ from: 0, to: 10 }),
    }),
  };
  const mockSeries = { priceToCoordinate: (p) => 220 - p * 2 };
  const bars = [
    { time: 1000, open: 20, high: 22, low: 19, close: 21.5, amount: 3e8 },
    { time: 1001, open: 21.5, high: 22.2, low: 20.4, close: 20.6, amount: 2e8 },
    { time: 1002, open: 20.6, high: 23.0, low: 20.2, close: 22.8, amount: 8e8 },
    { time: 1003, open: 22.8, high: 24.0, low: 22.5, close: 23.8, amount: 9e8 },
  ];
  const yellow = [20.1, 20.3, 20.7, 21.3];
  const white = [20.4, 20.5, 21.2, 22.0];
  const maLines = [{ color: pal.accent, width: 1, values: [null, 20.8, 21.5, 22.2] }];

  // 1) Styled candles (glass + vol + classic no-op)
  const cPrim = createStyledCandlesPrimitive({ palette: pal, enabled: true, style: 'glass', bars });
  cPrim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
  cPrim.paneViews()[0].renderer().draw(target);
  assert.ok(cv.ops.some((o) => o.op === 'createLinearGradient'), 'glass candle uses vertical gradient');
  assert.equal(cv.stackDepth(), 0);
  assert.equal(cv.finalAlpha(), 1);
  cPrim.update({ style: 'vol' });
  cPrim.paneViews()[0].renderer().draw(target);
  assert.equal(cv.stackDepth(), 0);
  const opsBeforeClassic = cv.ops.length;
  cPrim.update({ enabled: false, style: 'classic' });
  cPrim.paneViews()[0].renderer().draw(target);
  assert.equal(cv.ops.length, opsBeforeClassic, 'classic disables styled candle primitive');

  // 2) Trend lines (glass silk ribbon + depth MAs, vol slope temperature + depth MAs)
  const tPrim = createTrendLinesPrimitive({ palette: pal, enabled: true, style: 'glass', bars, yellow, white, showYellow: true, showWhite: true, cloudActive: false, maLines });
  tPrim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
  assert.equal(tPrim.paneViews().length, 2);
  assert.equal(tPrim.paneViews()[0].zOrder(), 'bottom');
  assert.equal(tPrim.paneViews()[1].zOrder(), 'normal');
  tPrim.paneViews().forEach((v) => v.renderer().draw(target));
  assert.ok(cv.ops.some((o) => o.op === 'quadraticCurveTo'), 'trend lines use smooth quadratic curves');
  assert.ok(cv.ops.some((o) => o.op === 'arc'), 'trend lines draw terminal luminous orbs');
  tPrim.update({ style: 'vol', cloudActive: true });
  tPrim.paneViews().forEach((v) => v.renderer().draw(target));
  assert.equal(cv.stackDepth(), 0);
  assert.equal(cv.finalAlpha(), 1);

  // 3) KDJ craft primitive (bottom zero-smoothing vertical silk pills, ZERO 80/20 fillRects + B trigger + normal smooth K/D/J)
  assert.equal(isNeedleSignal(30, 85), true);
  assert.equal(isNeedleSignal(20, 80), true);
  assert.equal(isNeedleSignal(25, 82), false);
  assert.equal(isNeedleSignal(31, 90), false);
  assert.equal(isNeedleSignal(15, 79), false);
  const kdj = {
    k: [42, 48, 36, 55], d: [45, 46, 42, 48], j: [36, 52, 24, 69],
    stochShort: [30, 20, 22, 40], stochLong: [80, 80, 90, 95],
    signals: [{ idx: 1, time: 1001, label: 'B' }, { idx: 2, time: 1002, label: 'B' }],
  };
  const cvK = makeMockCanvas(480, 240);
  const kTarget = { useBitmapCoordinateSpace(fn) { fn({ context: cvK.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 480, height: 240 } }); } };
  const kPrim = createKdjCraftPrimitive({ palette: pal, enabled: true, style: 'glass', bars, kdj });
  kPrim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
  assert.equal(kPrim.paneViews()[0].zOrder(), 'bottom');
  assert.equal(kPrim.paneViews()[1].zOrder(), 'normal');
  kPrim.paneViews().forEach((v) => v.renderer().draw(kTarget));
  assert.equal(cvK.ops.filter((o) => o.op === 'fillRect').length, 0, 'KDJ must not render 80/20 overbought/oversold fillRects');
  const kGrads = cvK.ops.filter((o) => o.op === 'createLinearGradient' && o.g.stops.length === 4);
  assert.ok(kGrads.length >= 4, 'KDJ vertical silk pills use 4-stop vertical gradient');
  // Bar 0: diff=50 (<55) uses pal.warn; Bar 3: diff=55 (>=55) uses pal.up
  assert.equal(kGrads[0].g.stops[1][1], pal.warn, 'diff=50 (<55) uses pal.warn');
  assert.equal(kGrads[3].g.stops[1][1], pal.up, 'diff=55 (>=55) uses pal.up');
  // 1-day rapid washout spike (long=90 -> y=40, short=22 -> y=176) must span exact unsmoothed coordinates
  assert.ok(kGrads.some((o) => o.g.y0 === mockSeries.priceToCoordinate(90) && o.g.y1 === mockSeries.priceToCoordinate(22)), 'rapid washout pill must not be smoothed/attenuated');
  assert.equal(cvK.stackDepth(), 0);
  assert.equal(cvK.finalAlpha(), 1);

  // 3b) Dongneng-K in glass/vol draws unmistakable golden border + aura (never swallowed by solid red vol candles)
  const cvDn = makeMockCanvas(480, 240);
  const dnTarget = { useBitmapCoordinateSpace(fn) { fn({ context: cvDn.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 480, height: 240 } }); } };
  const dnPrim = createDongnengPrimitive({ palette: pal, enabled: true, style: 'vol', bars, sig: [false, false, true, false] });
  dnPrim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
  dnPrim.paneViews()[0].renderer().draw(dnTarget);
  assert.ok(cvDn.ops.some((o) => o.op === 'stroke' && o.style === pal.mfYellow), 'styled Dongneng-K must stroke luminous golden border');
  assert.ok(cvDn.ops.some((o) => o.op === 'arc'), 'styled Dongneng-K must draw top golden beacon dot');
  assert.equal(cvDn.stackDepth(), 0);
  dnPrim.update({ style: 'classic' });
  dnPrim.paneViews()[0].renderer().draw(dnTarget);
  assert.ok(cvDn.ops.some((o) => o.op === 'fillRect'), 'classic Dongneng-K preserves solid fillRect');

  // 4) Brick + SmoothLines + upgraded amount/amv/macd primitives in glass & vol modes
  const bPrim = createBrickCraftPrimitive({ palette: pal, enabled: true, style: 'glass', bars, candles: bars });
  const smPrim = createSmoothLinesPrimitive({ palette: pal, enabled: true, bars, bands: [30, 70], lines: [{ values: [40, 55, 62, 74], color: pal.accent, orb: true }] });
  const aPrim = createAmountBarsPrimitive({ palette: pal, style: 'vol', code: '600570.SH', bars });
  const amvPrim = createAmvGradientPrimitive({ palette: pal, style: 'glass', times: [1000, 1001, 1002, 1003], amv: [50, 54, 58, 62], ma10: [48, 50, 52, 55], white: [45, 47, 50, 53], pct: [30, 50, 70, 82] });
  const mcPrim = createMacdHistPrimitive({ palette: pal, style: 'glass', bars, times: [1000, 1001, 1002, 1003], hist: [-0.4, -0.2, 0.3, 0.7], dif: [-0.2, -0.1, 0.2, 0.5], dea: [-0.1, -0.05, 0.05, 0.15] });
  [bPrim, smPrim, aPrim, amvPrim, mcPrim].forEach((pr) => {
    pr.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
    pr.paneViews().forEach((v) => v.renderer().draw(target));
  });
  assert.equal(cv.stackDepth(), 0);
  assert.equal(cv.finalAlpha(), 1);

  // 5) Sub-legend KDJ readout: styled mode shows K/D/J + 长/短 + 单针B (no 针差), classic shows J/短/长
  const rowsGlass = buildSubLegendRows({ panes: [200, 80], keys: ['kdj'], solo: -1, kd: bars, ind: { kdj }, idx: 2, chartStyle: 'glass' });
  const labelsGlass = rowsGlass[0].parts.map((p) => p.label);
  assert.deepEqual(labelsGlass, ['KDJ', 'K', 'D', 'J', '长', '短', '单针B']);
  assert.equal(rowsGlass[0].parts[4].val, '90.0');
  assert.equal(rowsGlass[0].parts[5].val, '22.0');
  // Second trigger rule (long>=80 && short<=20) also emits 单针B, whereas (long=80, short=30) does not
  const rowsRule2 = buildSubLegendRows({ panes: [200, 80], keys: ['kdj'], solo: -1, kd: bars, ind: { kdj }, idx: 1, chartStyle: 'glass' });
  assert.ok(rowsRule2[0].parts.some((p) => p.label === '单针B'), 'long>=80 && short<=20 triggers 单针B');
  const rowsNoTrig = buildSubLegendRows({ panes: [200, 80], keys: ['kdj'], solo: -1, kd: bars, ind: { kdj }, idx: 0, chartStyle: 'glass' });
  assert.equal(rowsNoTrig[0].parts.some((p) => p.label === '单针B'), false, 'long=80 && short=30 must not trigger 单针B');
  const rowsClassic = buildSubLegendRows({ panes: [200, 80], keys: ['kdj'], solo: -1, kd: bars, ind: { kdj }, idx: 2, chartStyle: 'classic' });
  assert.deepEqual(rowsClassic[0].parts.map((p) => p.label), ['KDJ', 'J', '短', '长']);

  // 6) Store default + validation + ind_panel 图表质感 control
  const st = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
  assert.equal(st.get().settings.tools.chartStyle, 'glass');
  st.applySettings({ tools: { chartStyle: 'bogus' } }, { persist: false, remote: false });
  assert.equal(st.get().settings.tools.chartStyle, 'glass');
  st.applySettings({ tools: { chartStyle: 'vol' } }, { persist: false, remote: false });
  assert.equal(st.get().settings.tools.chartStyle, 'vol');

  const prevDoc = globalThis.document;
  const pop = { id: 'klv2-popover', className: 'klv2-pop', hidden: true, dataset: {}, style: {}, innerHTML: '', querySelectorAll: () => [], getBoundingClientRect: () => ({ width: 300, height: 320 }) };
  globalThis.document = { getElementById: (id) => (id === 'klv2-popover' ? pop : null), createElement: () => pop, body: { appendChild() {} }, addEventListener() {}, removeEventListener() {} };
  try {
    const panel = createIndPanel(st, null, {});
    panel.openLayers(null);
    assert.ok(pop.innerHTML.includes('图表质感') && pop.innerHTML.includes('琉璃丝带') && pop.innerHTML.includes('量能色温') && pop.innerHTML.includes('经典'));
    pop.onclick({ stopPropagation() {}, target: { closest: () => ({ dataset: { act: 'cstyle', v: 'classic' } }) } });
    assert.equal(st.get().settings.tools.chartStyle, 'classic');
    panel.destroy();
  } finally {
    if (prevDoc === undefined) delete globalThis.document;
    else globalThis.document = prevDoc;
  }
});

test('main-chart craft indicators: BOLL breathing channel, Supertrend moat & Chanlun blueprint hierarchy', () => {
  const pal = makePalette('dark');
  const bars = [
    { time: 1000, open: 20, high: 21, low: 19.5, close: 20.6, amount: 2e8 },
    { time: 1001, open: 20.6, high: 21.8, low: 20.2, close: 21.4, amount: 3e8 },
    { time: 1002, open: 21.4, high: 22.0, low: 21.0, close: 21.7, amount: 2.8e8 },
    { time: 1003, open: 21.7, high: 22.2, low: 21.2, close: 21.9, amount: 2.5e8 },
  ];
  const times = bars.map((b) => b.time);
  const mockChart = {
    timeScale: () => ({
      logicalToCoordinate: (i) => 60 + i * 70,
      timeToCoordinate: (t) => 60 + (t - 1000) * 70,
      getVisibleLogicalRange: () => ({ from: 0, to: 3 }),
    }),
  };
  const mockSeries = { priceToCoordinate: (p) => 220 - (p - 18) * 30 };

  // 1) BOLL breathing channel (normal + bottom, squeeze shift to pal.warn)
  const cvBoll = makeMockCanvas(480, 260);
  const tBoll = { useBitmapCoordinateSpace(fn) { fn({ context: cvBoll.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 480, height: 260 } }); } };
  const bollPrim = createBollCraftPrimitive({
    palette: pal, enabled: true, bars,
    boll: { up: [22.2, 22.4, 22.1, 22.05], mid: [20.5, 21.0, 21.4, 21.6], dn: [18.8, 19.6, 20.7, 21.15] },
  });
  bollPrim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
  assert.equal(bollPrim.paneViews()[0].zOrder(), 'normal');
  assert.equal(bollPrim.paneViews()[1].zOrder(), 'bottom');
  bollPrim.paneViews().forEach((v) => v.renderer().draw(tBoll));
  assert.ok(cvBoll.ops.some((o) => o.op === 'fill' && o.style === pal.warn), 'BOLL bandwidth squeeze shifts fill to pal.warn');
  assert.ok(cvBoll.ops.some((o) => o.op === 'stroke' && o.style === pal.cyan), 'BOLL draws smooth upper/lower rails');
  assert.equal(cvBoll.stackDepth(), 0);
  assert.equal(cvBoll.finalAlpha(), 1);

  // 2) Supertrend light-rail moat (styled uses A-share pal.up/pal.down + bottom gradient moat; classic preserves legacy)
  const cvSt = makeMockCanvas(480, 260);
  const tSt = { useBitmapCoordinateSpace(fn) { fn({ context: cvSt.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 480, height: 260 } }); } };
  const stPrim = createSupertrendPrimitive({
    palette: pal, enabled: true, style: 'glass', bars, times, alpha: 0.9,
    segments: [{ dir: 1, from: 0, to: 3, values: [19.2, 19.6, 20.1, 20.5] }],
    dots: [{ i: 1, time: 1001, price: 19.6, dir: 1 }],
  });
  stPrim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
  assert.equal(stPrim.paneViews()[0].zOrder(), 'normal', 'paneViews()[0] stays normal for legacy smoke compatibility');
  assert.equal(stPrim.paneViews()[1].zOrder(), 'bottom');
  stPrim.paneViews().forEach((v) => v.renderer().draw(tSt));
  assert.ok(cvSt.ops.some((o) => o.op === 'createLinearGradient'), 'Supertrend bottom moat paints vertical linear gradient');
  assert.ok(cvSt.ops.some((o) => o.op === 'stroke' && o.style === pal.up), 'styled bull Supertrend rail uses A-share pal.up');
  assert.ok(cvSt.ops.filter((o) => o.op === 'arc').length >= 2, 'Supertrend draws ripple ring + orb flip dot');
  assert.equal(cvSt.stackDepth(), 0);
  assert.equal(cvSt.finalAlpha(), 1);

  const cvStClassic = makeMockCanvas(480, 260);
  const tStC = { useBitmapCoordinateSpace(fn) { fn({ context: cvStClassic.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 480, height: 260 } }); } };
  stPrim.update({ style: 'classic' });
  stPrim.paneViews().forEach((v) => v.renderer().draw(tStC));
  assert.equal(cvStClassic.ops.filter((o) => o.op === 'createLinearGradient').length, 0, 'classic Supertrend skips moat gradient');
  assert.ok(cvStClassic.ops.some((o) => o.op === 'stroke' && o.style === pal.down), 'classic Supertrend preserves legacy color');

  // 3) Chanlun architectural blueprint (styled: frameless boxes w/ zero strokeRect + ZG/ZD labels + rounded BSP pills; classic: strokeRect boxes)
  const chanData = {
    palette: pal, enabled: true, style: 'glass', times,
    boxes: [{ s: 0, e: 3, zg: 21.8, zd: 20.4, kind: 'seg' }],
    pens: [{ startIdx: 0, endIdx: 2, startPrice: 19.5, endPrice: 22.0, confirmed: true }],
    segs: [{ startIdx: 0, endIdx: 3, startPrice: 19.5, endPrice: 21.9, confirmed: true }],
    fractals: [{ i: 2, price: 22.0, kind: 'top', confirmed: true }],
    bspSeg: [{ i: 1, price: 20.2, side: 'buy', kind: '1B', left: false, confirmed: true }],
  };
  const cvCh = makeMockCanvas(480, 260);
  const tCh = { useBitmapCoordinateSpace(fn) { fn({ context: cvCh.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 480, height: 260 } }); } };
  const chPrim = createChanlunPrimitive(chanData);
  chPrim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
  assert.equal(chPrim.paneViews()[0].zOrder(), 'normal');
  assert.equal(chPrim.paneViews()[1].zOrder(), 'bottom');
  chPrim.paneViews().forEach((v) => v.renderer().draw(tCh));
  assert.equal(cvCh.ops.filter((o) => o.op === 'strokeRect').length, 0, 'styled Chanlun boxes must be frameless (no strokeRect)');
  const chTexts = cvCh.ops.filter((o) => o.op === 'fillText').map((o) => o.text);
  assert.ok(chTexts.includes('ZG') && chTexts.includes('ZD'), 'styled latest Chanlun pivot shows ZG/ZD micro-labels');
  assert.ok(chTexts.includes('1B右'), 'styled Chanlun renders BSP pill label');
  assert.equal(cvCh.stackDepth(), 0);
  assert.equal(cvCh.finalAlpha(), 1);

  const cvChC = makeMockCanvas(480, 260);
  const tChC = { useBitmapCoordinateSpace(fn) { fn({ context: cvChC.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 480, height: 260 } }); } };
  chPrim.update({ style: 'classic' });
  chPrim.paneViews().forEach((v) => v.renderer().draw(tChC));
  assert.ok(cvChC.ops.some((o) => o.op === 'strokeRect'), 'classic Chanlun preserves original strokeRect boxes');
});

test('createAmountBarsPrimitive: glass/vol rounded hollow bull & dual-color fakeBear/fakeBull vs classic strokeRect', () => {
  const pal = makePalette('dark');
  // 0: bull (c>o), 1: fakeBear (c<o && c>prevC), 2: fakeBull (c>o && c<prevC), 3: bear (c<o && c<prevC)
  const bars = [
    { time: 1000, open: 10.0, high: 10.6, low: 9.9, close: 10.4, amount: 1e8 },
    { time: 1001, open: 10.9, high: 11.0, low: 10.5, close: 10.6, amount: 1.5e8 },
    { time: 1002, open: 10.1, high: 10.5, low: 10.0, close: 10.4, amount: 1.2e8 },
    { time: 1003, open: 10.3, high: 10.4, low: 9.8, close: 9.9, amount: 2.2e8 },
  ];
  const mockChart = {
    timeScale: () => ({
      logicalToCoordinate: (i) => 40 + i * 20,
      timeToCoordinate: (t) => 40 + (t - 1000) * 20,
    }),
  };
  const mockSeries = { priceToCoordinate: (v) => 180 - (v / 3e8) * 140 };
  const mkTarget = (cv) => ({
    useBitmapCoordinateSpace(fn) {
      fn({ context: cv.getContext('2d'), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 320, height: 200 } });
    },
  });

  // 1) glass mode: bull uses rounded stroke + gradient fill (zero strokeRect); fakeBear/fakeBull use 4-stop dual gradient
  const cvGlass = makeMockCanvas(320, 200);
  const prim = createAmountBarsPrimitive({ palette: pal, style: 'glass', code: '600519.SH', bars, virt: { idx: 3, progress: 0.5 } });
  prim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });
  prim.paneViews()[0].renderer().draw(mkTarget(cvGlass));
  assert.equal(cvGlass.ops.filter((o) => o.op === 'strokeRect').length, 0, 'glass amount bars & virt must not use sharp strokeRect');
  assert.ok(cvGlass.ops.some((o) => o.op === 'quadraticCurveTo'), 'glass amount bars must draw rounded capBarPath');
  assert.ok(cvGlass.ops.some((o) => o.op === 'stroke' && o.style === pal.amtRed), 'glass bull bar strokes with rounded path');
  const dualGrads = cvGlass.ops.filter((o) => o.op === 'createLinearGradient' && o.g.stops.length === 4);
  assert.equal(dualGrads.length, 2, 'fakeBear & fakeBull must each create a 4-stop dual vertical gradient');
  assert.deepEqual(dualGrads[0].g.stops.map((s) => s[1]), [pal.amtRed, pal.amtRed, pal.amtGreen, pal.amtGreen], 'fakeBear gradient is top amtRed -> bot amtGreen');
  assert.deepEqual(dualGrads[1].g.stops.map((s) => s[1]), [pal.amtGreen, pal.amtGreen, pal.amtRed, pal.amtRed], 'fakeBull gradient is top amtGreen -> bot amtRed');
  assert.ok(cvGlass.ops.some((o) => o.op === 'stroke' && o.style && o.style.kind === 'gradient'), 'dual cap bar strokes with dual gradient');
  assert.equal(cvGlass.ops.filter((o) => o.op === 'fillRect').length, 0, 'glass fakeBear/fakeBull must not draw legacy top-block fillRect');
  assert.equal(cvGlass.stackDepth(), 0);
  assert.equal(cvGlass.finalAlpha(), 1);

  // 2) vol mode: same rounded hollow + dual gradient contract with zero strokeRect & balanced stack
  const cvVol = makeMockCanvas(320, 200);
  prim.update({ style: 'vol', virt: null });
  prim.paneViews()[0].renderer().draw(mkTarget(cvVol));
  assert.equal(cvVol.ops.filter((o) => o.op === 'strokeRect').length, 0, 'vol amount bars must not use sharp strokeRect');
  assert.equal(cvVol.ops.filter((o) => o.op === 'createLinearGradient' && o.g.stops.length === 4).length, 2);
  assert.equal(cvVol.stackDepth(), 0);
  assert.equal(cvVol.finalAlpha(), 1);

  // 3) classic mode: preserves sharp strokeRect for hollow bars and top-block fillRect for fakeBear/fakeBull
  const cvClassic = makeMockCanvas(320, 200);
  prim.update({ style: 'classic' });
  prim.paneViews()[0].renderer().draw(mkTarget(cvClassic));
  assert.ok(cvClassic.ops.filter((o) => o.op === 'strokeRect').length >= 3, 'classic mode keeps sharp strokeRect for bull/fakeBear/fakeBull');
  assert.ok(cvClassic.ops.some((o) => o.op === 'fillRect' && o.style === pal.amtRed), 'classic fakeBear keeps top-block fillRect');
  assert.equal(cvClassic.stackDepth(), 0);
  assert.equal(cvClassic.finalAlpha(), 1);
});
