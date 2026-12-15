/**
 * K线 v2 筹码分布纯数学与画布渲染单测（Node 原生测试，零 DOM 依赖）。
 * 运行：node --test app/plugins/kline/tests/js/v2_chips.test.mjs
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  calcDailyChips, calcVisibleVpvr, calcChipProfitSeries,
  resolveChipTargetIdx, resolveChipsSnapshot, aggregateIntradayChips,
} from '../../frontend/v2/chips_calc.js?v=0.9.72';
import { createDailyChipsCanvas, drawDailyChips, drawIntradayChipsOverlay } from '../../frontend/v2/chips_render.js?v=0.9.72';
import { createIndPanel } from '../../frontend/v2/ind_panel.js?v=0.9.72';
import { createKlineStore } from '../../frontend/v2/store.js?v=0.9.72';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const V2_DIR = path.resolve(HERE, '../../frontend/v2');

function makePalette() {
  return {
    mode: 'dark', isDark: true,
    up: 'crimson', down: 'seagreen', accent: 'royalblue', warn: 'gold',
    purple: 'mediumpurple', signalMain: 'palevioletred', fg: 'white', fgStrong: 'white', dim: 'gray',
    card: 'slategray', lineSoft: 'dimgray', bg: 'black',
  };
}

function makeMockCanvas(w, h) {
  const ops = [];
  const stack = [];
  const ctx = {
    globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textAlign: '', textBaseline: '',
    save() { stack.push(this.globalAlpha); ops.push({ op: 'save' }); },
    restore() { this.globalAlpha = stack.pop(); ops.push({ op: 'restore' }); },
    setTransform() {}, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, setLineDash() {},
    fillRect(x, y, rw, rh) { ops.push({ op: 'fillRect', x, y, w: rw, h: rh, col: this.fillStyle, a: this.globalAlpha }); },
    strokeRect(x, y, rw, rh) { ops.push({ op: 'strokeRect', x, y, w: rw, h: rh }); },
    fillText(text, x, y) { ops.push({ op: 'fillText', text, x, y }); },
    measureText(s) { return { width: String(s || '').length * 6 }; },
  };
  return {
    width: w, height: h, clientWidth: w, clientHeight: h,
    style: {}, parentElement: { clientWidth: w, clientHeight: h },
    getContext: () => ctx,
    ops,
    stackDepth: () => stack.length,
    finalAlpha: () => ctx.globalAlpha,
  };
}

test('calcDailyChips: strict mass conservation across narrow, flat, wide & 0.001-tick ETF bars', () => {
  // 5x price span -> step ~ 0.27, then inject ultra-narrow bar (span 0.02 < step) and flat limit-up bar
  const bars = [
    { open: 10, high: 10.2, low: 9.8, close: 10, volume: 1000, turnover: 5, t8: '20260101' },
    { open: 50, high: 50.5, low: 49.5, close: 50, volume: 1000, turnover: 5, t8: '20260102' },
    // Ultra-narrow bar sitting between grid points (old code dropped it or blew up 20x!)
    { open: 20.11, high: 20.12, low: 20.10, close: 20.11, volume: 1000, turnover: 50, t8: '20260103' },
    // Flat limit-up bar
    { open: 30.0, high: 30.0, low: 30.0, close: 30.0, volume: 1000, turnover: 10, t8: '20260104' },
  ];
  const res = calcDailyChips(bars);
  assert.equal(res.priceBins.length, 150);
  const sum = res.chipPct.reduce((a, b) => a + b, 0);
  assert.ok(Math.abs(sum - 1) < 1e-9, `chipPct sum must be 1, got ${sum}`);
  // The narrow bar at 20.11 had 50% turnover -> must carry substantial mass around 20.11 (not 0 and not 99%)
  let massNear20 = 0;
  for (let i = 0; i < res.priceBins.length; i += 1) {
    if (res.priceBins[i] >= 19.5 && res.priceBins[i] <= 20.7) massNear20 += res.chipPct[i];
  }
  assert.ok(massNear20 > 0.50 && massNear20 < 0.88, `narrow bar mass should be conserved (~0.70), got ${massNear20}`);

  // 0.001-precision ETF bars spanning [0.850, 0.980] must utilize all 150 bins (no 0.01 step clamp)
  const etf = Array.from({ length: 40 }, (_, i) => {
    const c = +(0.85 + i * 0.003).toFixed(3);
    return { open: c, high: +(c + 0.004).toFixed(3), low: +(c - 0.004).toFixed(3), close: c, volume: 1e6, amount: 1e6 * c, t8: `202602${String(i + 1).padStart(2, '0')}` };
  });
  const vpvr = calcVisibleVpvr(etf, 0, etf.length - 1);
  assert.equal(vpvr.mode, 'vpvr');
  assert.equal(vpvr.priceBins.length, 150);
  assert.ok(vpvr.priceBins[1] - vpvr.priceBins[0] < 0.002, 'ETF step must be sub-0.01');
  assert.ok(Math.abs(vpvr.chipPct.reduce((a, b) => a + b, 0) - 1) < 1e-9);
});

test('calcDailyChips: single null turnover does not trigger whole-window fallback; exponential decay preserves history', () => {
  const mk = (withNull) => Array.from({ length: 80 }, (_, i) => ({
    open: 10 + i * 0.1, high: 10.5 + i * 0.1, low: 9.5 + i * 0.1, close: 10.2 + i * 0.1,
    volume: 1e6, turnover: (withNull && i === 20) ? null : 8.0, t8: `202601${String(i + 1).padStart(2, '0')}`,
  }));
  const clean = calcDailyChips(mk(false));
  const withNull = calcDailyChips(mk(true));
  assert.ok(Math.abs(clean.avgCost - withNull.avgCost) < 0.05, `single null bar should barely move avgCost: ${clean.avgCost} vs ${withNull.avgCost}`);
  assert.equal(withNull.basis, 'float');

  // Weekly 120% turnover bar must NOT wipe out all historical chips
  const wk = [
    { open: 10, high: 11, low: 9, close: 10, volume: 1e7, turnover: 40, t8: '20260102' },
    { open: 20, high: 21, low: 19, close: 20, volume: 3e7, turnover: 120, t8: '20260109' },
  ];
  const wChips = calcDailyChips(wk, 1, { period: 'w' });
  let oldMass = 0;
  for (let i = 0; i < wChips.priceBins.length; i += 1) {
    if (wChips.priceBins[i] <= 12) oldMass += wChips.chipPct[i];
  }
  assert.ok(oldMass > 0.08, `120% weekly bar must not wipe out prior chips (got ${oldMass})`);
});

test('calcDailyChips: freeFloatRatio, decay, vwapPos, true mean avgCost & interpolated quantiles', () => {
  // Old chips at 10, recent chips at 20 -> higher freeFloatRatio & decay shift avgCost closer to 20
  const bars = [];
  for (let i = 0; i < 60; i += 1) {
    const p = i < 30 ? 10 : 20;
    bars.push({ open: p - 0.5, high: p + 1, low: p - 1, close: p + 0.5, volume: 1e6, turnover: 1.0, t8: `202601${String(i + 1).padStart(2, '0')}` });
  }
  const cTotal = calcDailyChips(bars, null, { useFreeFloat: false });
  const cFree = calcDailyChips(bars, null, { useFreeFloat: true, freeFloatRatio: 2.5 });
  const cFast = calcDailyChips(bars, null, { useFreeFloat: false, decay: 1.5 });
  assert.ok(cFree.avgCost > cTotal.avgCost + 0.5, 'freeFloatRatio > 1 must accelerate decay toward recent price');
  assert.equal(cFree.basis, 'free_float');
  assert.ok(cFast.avgCost > cTotal.avgCost + 0.2, 'higher decay must shift cost toward recent price');

  // True weighted mean verification
  const weightedMean = cTotal.priceBins.reduce((s, p, i) => s + p * cTotal.chipPct[i], 0);
  assert.ok(Math.abs(cTotal.avgCost - weightedMean) < 1e-9, 'avgCost must equal true weighted mean');
  assert.ok(cTotal.p05 <= cTotal.p15 && cTotal.p15 <= cTotal.medianCost && cTotal.medianCost <= cTotal.p85 && cTotal.p85 <= cTotal.p95);
  assert.ok(cTotal.con70 <= cTotal.con90 + 1e-9);

  // vwapPos shifts cost center within a wide bar
  const wideBar = [{ open: 15, high: 20, low: 10, close: 15, volume: 1e6, turnover: 10, t8: '20260101' }];
  const vLo = calcDailyChips(wideBar, 0, { vwapPos: [0.15] });
  const vHi = calcDailyChips(wideBar, 0, { vwapPos: [0.85] });
  assert.ok(vHi.avgCost > vLo.avgCost + 1.5, `vwapPos must pull avgCost: lo=${vLo.avgCost}, hi=${vHi.avgCost}`);
});

test('resolveChipTargetIdx, resolveChipsSnapshot cache & calcChipProfitSeries parity', () => {
  const daily = Array.from({ length: 100 }, (_, i) => {
    const d = new Date(2026, 0, 1 + i);
    const pad = (x) => (x < 10 ? '0' + x : String(x));
    const t8 = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}`;
    const c = 10 + Math.sin(i * 0.2) * 2 + i * 0.05;
    return { open: c - 0.2, high: c + 0.5, low: c - 0.5, close: c, volume: 1e6, amount: 1e6 * c, turnover: 3.0, t8 };
  });
  const target = daily[75].t8;
  assert.equal(resolveChipTargetIdx(daily, target), 75);

  // Cache hit returns identical object reference (zero recomputation on pan/zoom)
  const s1 = resolveChipsSnapshot({ kd: daily, chipsMeta: null, key: 99, period: 'd', isEtf: false, tools: { chipDecay: 1, chipBasis: 'free', chipDist: 'hybrid' }, cache: null });
  const s2 = resolveChipsSnapshot({ kd: daily, chipsMeta: null, key: 99, period: 'd', isEtf: false, tools: { chipDecay: 1, chipBasis: 'free', chipDist: 'hybrid' }, cache: s1 });
  assert.strictEqual(s1, s2, 'unchanged snapshot must hit cache with zero recomputation');
  assert.ok(s1.ghostChips && Array.isArray(s1.ghostChips.priceBins), 'daily CYQ snapshot must include 10-day ghostChips');
  assert.notEqual(s1.ghostChips.avgCost, s1.chips.avgCost, 'ghostChips reflects 10-bar-earlier cost distribution');
  const sEtf = resolveChipsSnapshot({ kd: daily, chipsMeta: null, key: 99, period: 'd', isEtf: true, vr: { from: 40, to: 99 }, tools: {}, cache: null });
  assert.equal(sEtf.ghostChips, null, 'ETF VPVR snapshot omits ghostChips cleanly');

  // calcChipProfitSeries tracks calcDailyChips.winner closely
  const series = calcChipProfitSeries(daily);
  const lastWin = calcDailyChips(daily, 99).winner * 100;
  assert.ok(Math.abs(series[99] - lastWin) < 8, `profit series (${series[99]}) should align with CYQ winner (${lastWin.toFixed(1)})`);
});

test('chips_render: drawDailyChips rich/legacy & drawIntradayChipsOverlay balanced canvas state', () => {
  const pal = makePalette();
  const cv = makeMockCanvas(640, 320);
  const bars = Array.from({ length: 60 }, (_, i) => ({
    open: 10 + i * 0.1, high: 10.6 + i * 0.1, low: 9.4 + i * 0.1, close: 10.2 + i * 0.1,
    volume: 1e6, turnover: 3.5, t8: `202601${String(i + 1).padStart(2, '0')}`,
  }));
  const chips = calcDailyChips(bars);
  const ok = drawDailyChips(cv, chips, bars[59].close, (p) => 280 - (p - 9) * 25, pal, { paneH: 300, priceScaleW: 70 });
  assert.equal(ok, true);
  assert.equal(cv.style.right, '0px', 'daily chips must anchor flush right behind price-scale text');
  assert.equal(cv.style.zIndex, '0', 'daily chips must sit beneath LC K-lines and price-scale layer');
  assert.equal(cv.stackDepth(), 0);
  assert.equal(cv.finalAlpha(), 1);
  const cvW = parseFloat(cv.style.width);
  const textOps = cv.ops.filter((o) => o.op === 'fillText');
  const texts = textOps.map((o) => o.text);
  assert.ok(texts.some((t) => t.includes('70%')), 'rich summary card must render 70% cost range');
  assert.ok(texts.some((t) => t.includes('峰')), 'rich summary card must render POC peak');
  assert.ok(textOps.every((o) => o.x <= cvW - 72), 'stats card text must stay left of right price-scale ruler');

  // Legacy minimal chipsData compatibility
  const cv2 = makeMockCanvas(500, 200);
  assert.equal(drawDailyChips(cv2, { priceBins: [10, 11, 12], chipPct: [0.2, 0.5, 0.3], close: 11, avgCost: 10.8, winner: 0.7 }, 11, (p) => 180 - p * 10, pal), true);
  assert.equal(cv2.style.right, '0px');
  assert.equal(cv2.style.zIndex, '0');
  assert.equal(cv2.stackDepth(), 0);
  assert.equal(createDailyChipsCanvas(null), null);

  // createDailyChipsCanvas mounts at z-index:0 / right:0 and inserts before existing chart children
  const prevDoc = globalThis.document;
  const created = [];
  globalThis.document = {
    createElement(tag) { const el = { tag, className: '', style: { cssText: '' } }; created.push(el); return el; },
  };
  try {
    const first = { tag: 'DIV', className: 'tv-lightweight-charts' };
    const inserted = [];
    const host = { firstChild: first, insertBefore(node, ref) { inserted.push([node, ref]); }, appendChild() { throw new Error('should insertBefore firstChild'); } };
    const mounted = createDailyChipsCanvas(host);
    assert.equal(inserted.length, 1);
    assert.strictEqual(inserted[0][0], mounted);
    assert.strictEqual(inserted[0][1], first);
    assert.ok(mounted.style.cssText.includes('z-index:0') && mounted.style.cssText.includes('right:0'));
  } finally {
    if (prevDoc === undefined) delete globalThis.document;
    else globalThis.document = prevDoc;
  }

  // Intraday chips aggregation & overlay
  const agg = aggregateIntradayChips({
    vp: { buckets: [{ p: 10.0, v: 200 }, { p: 10.2, v: 900 }] },
    ticks: { rows: [[0, 10000, 300], [5, 10200, 800], [20, 10500, 1200]] },
  }, 10, 10.1);
  assert.equal(agg.pocPrice, 10.2);
  assert.equal(agg.totalV, 1100);
  const icv = makeMockCanvas(600, 300);
  const layout = { compact: false, priceRect: { x: 40, y: 20, w: 500, h: 200 }, mainRect: { x: 40, y: 20, w: 500, h: 200 }, priceToY: (p) => 200 - (p - 9.5) * 100 };
  assert.equal(drawIntradayChipsOverlay(icv.getContext('2d'), layout, { vp: { buckets: [{ p: 10.0, v: 200 }, { p: 10.2, v: 900 }] } }, 10.1, null, pal), true);
  assert.equal(icv.stackDepth(), 0);
  assert.equal(icv.finalAlpha(), 1);
});

test('chips_render: Ghost Migration Ridge (glass) vs classic histogram fallback', () => {
  const pal = makePalette();
  const makeRichCanvas = (w, h) => {
    const ops = []; const stack = [];
    const ctx = {
      globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textAlign: '', textBaseline: '',
      save() { stack.push(this.globalAlpha); },
      restore() { this.globalAlpha = stack.pop(); },
      setTransform() {}, clearRect() {}, beginPath() {}, closePath() {}, moveTo() {}, lineTo() {},
      quadraticCurveTo() {}, rect() {}, clip() { ops.push({ op: 'clip' }); },
      arc(x, y, r) { ops.push({ op: 'arc', x, y, r }); },
      setLineDash(d) { ops.push({ op: 'dash', d }); },
      createLinearGradient(x0, y0, x1, y1) { const stops = []; const g = { stops, addColorStop(t, c) { stops.push([t, c]); } }; ops.push({ op: 'grad', x0, x1, g }); return g; },
      fill() { ops.push({ op: 'fill', col: this.fillStyle, a: this.globalAlpha }); },
      stroke() { ops.push({ op: 'stroke', col: this.strokeStyle, a: this.globalAlpha }); },
      fillRect(x, y, rw, rh) { ops.push({ op: 'fillRect', x, y, w: rw, h: rh, col: this.fillStyle, a: this.globalAlpha }); },
      strokeRect(x, y, rw, rh) { ops.push({ op: 'strokeRect', x, y, w: rw, h: rh }); },
      fillText(text, x, y) { ops.push({ op: 'fillText', text, x, y }); },
      measureText(s) { return { width: String(s || '').length * 6 }; },
    };
    return { width: w, height: h, clientWidth: w, clientHeight: h, style: {}, parentElement: { clientWidth: w, clientHeight: h }, getContext: () => ctx, ops, stackDepth: () => stack.length, finalAlpha: () => ctx.globalAlpha };
  };
  const bars = Array.from({ length: 60 }, (_, i) => ({
    open: 10 + i * 0.15, high: 10.6 + i * 0.15, low: 9.4 + i * 0.15, close: 10.2 + i * 0.15,
    volume: 1e6, turnover: 4.0, t8: `202601${String(i + 1).padStart(2, '0')}`,
  }));
  const chips = calcDailyChips(bars, 59);
  const ghostChips = calcDailyChips(bars, 49);

  // Styled glass mode with 10-day ghost silhouette + migration delta
  const cvG = makeRichCanvas(640, 320);
  assert.equal(drawDailyChips(cvG, chips, bars[59].close, (p) => 280 - (p - 9) * 20, pal, { paneH: 300, priceScaleW: 70, style: 'glass', ghostChips }), true);
  assert.equal(cvG.stackDepth(), 0);
  assert.equal(cvG.finalAlpha(), 1);
  assert.ok(cvG.ops.some((o) => o.op === 'grad'), 'styled contour must use horizontal fade gradients');
  assert.ok(cvG.ops.some((o) => o.op === 'dash' && Array.isArray(o.d) && o.d[0] === 3.5), 'ghost contour must render dashed silhouette');
  assert.ok(cvG.ops.some((o) => o.op === 'arc'), 'styled mode renders POC & avgCost orbs');
  assert.equal(cvG.ops.filter((o) => o.op === 'strokeRect').length, 0, 'glass capsule must use rounded path (no strokeRect)');
  const gTexts = cvG.ops.filter((o) => o.op === 'fillText').map((o) => o.text);
  assert.ok(gTexts.some((t) => t.includes('↑+') || t.includes('↓')), 'glass capsule must display avgCost migration delta');
  assert.ok(cvG.ops.some((o) => o.op === 'stroke' && o.col === pal.signalMain), 'profit contour must use soft signalMain distinct from candle up red');
  assert.equal(cvG.ops.some((o) => o.op === 'stroke' && o.col === pal.up), false, 'profit contour must not reuse bullish candle up red');

  // Classic mode preserves original solid histogram + rectangular stats card
  const cvC = makeRichCanvas(640, 320);
  assert.equal(drawDailyChips(cvC, chips, bars[59].close, (p) => 280 - (p - 9) * 20, pal, { paneH: 300, priceScaleW: 70, style: 'classic', ghostChips }), true);
  assert.equal(cvC.stackDepth(), 0);
  assert.equal(cvC.finalAlpha(), 1);
  assert.ok(cvC.ops.some((o) => o.op === 'fillRect'), 'classic mode preserves solid fillRect bars');
  assert.ok(cvC.ops.some((o) => o.op === 'strokeRect'), 'classic mode preserves rectangular stats card');
  const classicProfitBars = cvC.ops.filter((o) => o.op === 'fillRect' && o.col === pal.signalMain);
  assert.ok(classicProfitBars.length > 0, 'classic profit bars must use soft signalMain');
  assert.ok(classicProfitBars.every((o) => o.a <= 0.65), 'classic profit bars must use softened translucent alpha');
  assert.equal(cvC.ops.some((o) => o.op === 'fillRect' && o.col === pal.up), false, 'classic profit bars must not reuse bullish candle up red');
});

test('chips toggle moved out of ind_panel layers to floating top-right K-line FAB', () => {
  const st = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
  const prevDoc = globalThis.document;
  const pop = { id: 'klv2-popover', className: 'klv2-pop', hidden: true, dataset: {}, style: {}, innerHTML: '', querySelectorAll: () => [], getBoundingClientRect: () => ({ width: 280, height: 280 }) };
  globalThis.document = { getElementById: (id) => (id === 'klv2-popover' ? pop : null), createElement: () => pop, body: { appendChild() {} }, addEventListener() {}, removeEventListener() {} };
  try {
    const panel = createIndPanel(st, null, {});
    panel.openLayers(null);
    assert.equal(pop.innerHTML.includes('data-tk="chips"'), false, '日线筹码 checkbox must be removed from Layers settings popover');
    assert.equal(pop.innerHTML.includes('日线筹码'), false);
    st.applySettings({ tools: { chips: true } }, { persist: false, remote: false });
    assert.equal(panel.hasActiveLayers(), false, 'toggling daily chips alone must not light up Layers dot');
    st.applySettings({ tools: { dn: true } }, { persist: false, remote: false });
    assert.equal(panel.hasActiveLayers(), true);
    panel.destroy();
  } finally {
    if (prevDoc === undefined) delete globalThis.document;
    else globalThis.document = prevDoc;
  }
  const chromeSrc = fs.readFileSync(path.join(V2_DIR, 'host_chrome.js'), 'utf8');
  const cssSrc = fs.readFileSync(path.join(V2_DIR, 'styles.js'), 'utf8');
  assert.ok(chromeSrc.includes('class="klv2-chips-fab" data-act="toggle-chips"'), 'host_chrome must mount floating chips FAB inside #klv2CandlePane');
  assert.ok(cssSrc.includes('.klv2-chips-fab{position:absolute;top:6px;right:78px;z-index:61;'), 'floating chips FAB must float above chart layers at z-index:61');
  assert.ok(cssSrc.includes('.klv2-candle-pane>.tv-lightweight-charts{position:relative;z-index:1}'), 'LC chart container must stack above z-index:0 daily chips');
});

test('store: independent tools.chips vs tools.intradayChips & legacy migration', () => {
  const mem = {};
  const ls = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); } };
  const s = createKlineStore({ storage: ls });
  assert.equal(s.get().settings.tools.chips, false);
  assert.equal(s.get().settings.tools.intradayChips, false);
  s.applySettings({ tools: { chips: true } });
  assert.equal(s.get().settings.tools.chips, true);
  assert.equal(s.get().settings.tools.intradayChips, false, 'toggling daily chips must not toggle intradayChips');

  // Legacy saved settings with only tools.chips=true migrate once to intradayChips=true
  const mem2 = { kline_lc_settings_v1: JSON.stringify({ tools: { chips: true } }) };
  const ls2 = { getItem: (k) => (k in mem2 ? mem2[k] : null), setItem: (k, v) => { mem2[k] = String(v); } };
  const s2 = createKlineStore({ storage: ls2 });
  assert.equal(s2.get().settings.tools.chips, true);
  assert.equal(s2.get().settings.tools.intradayChips, true);
});

test('static guards: chips_calc.js & chips_render.js obey all v2 contracts', () => {
  for (const name of ['chips_calc.js', 'chips_render.js']) {
    const src = fs.readFileSync(path.join(V2_DIR, name), 'utf8');
    assert.ok(src.split('\n').length <= 600, `${name} exceeds 600L`);
    assert.deepEqual(src.match(/#[0-9a-fA-F]{3,8}\b/g) || [], [], `${name} has raw hex`);
    assert.deepEqual(src.match(/rgba?\([^)]*\)/g) || [], [], `${name} has raw rgb/rgba`);
    const imps = [...src.matchAll(/from\s+['"](\.[^'"]+)['"]/g)].map((m) => m[1]);
    imps.forEach((sp) => assert.ok(sp.endsWith('?v=0.9.72'), `${name} import missing ?v=0.9.72: ${sp}`));
  }
});
