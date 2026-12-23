import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { MAIN_KEYS, createDefaultSettings, createKlineStore, mergeSettingsInto } from '../../frontend/v2/store.js?v=0.9.72';
import { createIndPanel } from '../../frontend/v2/ind_panel.js?v=0.9.72';
import { buildCandleHudIndicators } from '../../frontend/v2/sub_legend.js?v=0.9.72';
import { createStructPrimitive } from '../../frontend/v2/primitives.js?v=0.9.72';
import {
  calcCausalAtr, calcStructLines, detectKeyLevels,
  detectUnfilledGaps, extractCausalPivots,
} from '../../frontend/v2/struct_calc.js?v=0.9.72';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const V2_DIR = path.resolve(HERE, '../../frontend/v2');

function mkBar(i, o, h, l, c, v = 100000, a = null) {
  return { time: 1700000000 + i * 86400, open: o, high: h, low: l, close: c, volume: v, amount: a != null ? a : v * c };
}

test('struct_calc: unfilled gaps shrink causally, remove closed gaps, and respect 0.001 ETF ticks', () => {
  const bars = [
    mkBar(0, 10.0, 10.2, 9.9, 10.1),
    mkBar(1, 10.6, 10.9, 10.5, 10.8),
    mkBar(2, 10.8, 11.0, 10.35, 10.9),
    mkBar(3, 11.3, 11.6, 11.2, 11.5),
    mkBar(4, 11.4, 11.5, 10.95, 11.1),
  ];
  const atr = calcCausalAtr(bars, 14);
  const gaps = detectUnfilledGaps(bars, atr, { isEtf: false });
  assert.equal(gaps.length, 1);
  assert.equal(gaps[0].dir, 'up');
  assert.ok(Math.abs(gaps[0].lo - 10.2) < 1e-6);
  assert.ok(Math.abs(gaps[0].hi - 10.35) < 1e-6);
  assert.ok(gaps[0].fillPct > 0.4 && gaps[0].fillPct < 0.6);

  const etfBars = [
    mkBar(0, 1.000, 1.002, 0.998, 1.001),
    mkBar(1, 1.007, 1.010, 1.006, 1.009),
  ];
  const etfGaps = detectUnfilledGaps(etfBars, calcCausalAtr(etfBars), { isEtf: true });
  assert.equal(etfGaps.length, 1);
  assert.ok(Math.abs(etfGaps[0].lo - 1.002) < 1e-6);
});

test('struct_calc: monotonic-stack N日破 / N日未破 & post-climax-volume defense floor (including .TI zero-vol amount fallback)', () => {
  const bars = [];
  for (let i = 0; i < 60; i += 1) {
    let h = 22.2 + Math.sin(i * 0.3) * 0.25, l = h - 0.45, c = h - 0.15, v = 100000;
    if (i === 5) { h = 26.0; l = 24.5; c = 25.2; }
    if (i === 15) { h = 23.0; l = 22.0; c = 22.6; }
    if (i === 44) { h = 22.6; l = 21.8; c = 22.4; v = 420000; }
    if (i === 47) { h = 21.5; l = 20.8; c = 21.1; }
    if (i === 50) { h = 23.5; l = 22.4; c = 23.3; }
    if (i > 50) { h = 23.2; l = 22.5; c = 22.9; }
    bars.push(mkBar(i, c - 0.1, h, l, c, v));
  }
  const levels = detectKeyLevels(bars, { minBreak: 20 });
  assert.ok(levels.some((lv) => lv.kind === 'unbroken' && lv.price === 26.0 && lv.label === '54日未破'));
  assert.ok(levels.some((lv) => lv.kind === 'broken' && lv.price === 23.0 && lv.label === '35日破'));
  assert.ok(levels.some((lv) => lv.kind === 'climaxFloor' && Math.abs(lv.price - 20.8) < 1e-6));

  const tiBars = bars.map((b) => ({ ...b, volume: 0, amount: b.amount }));
  const tiLevels = detectKeyLevels(tiBars, { minBreak: 20 });
  assert.ok(tiLevels.some((lv) => lv.kind === 'climaxFloor' && Math.abs(lv.price - 20.8) < 1e-6));
});

test('struct_calc: >=3 touch causal downward resistance line & polarity flip (收在原压上)', () => {
  const lineAt = (i) => 30.0 - 0.10 * (i - 10);
  const makeSeries = (endBar, breakoutAt = -1) => {
    const arr = [];
    for (let i = 0; i <= endBar; i += 1) {
      const y = lineAt(i);
      let h = y - 1.2 - 0.4 * Math.abs(Math.sin(i * 0.5)), c = h - 0.3, l = c - 0.4;
      if (i === 10 || i === 28 || i === 46) { h = y; c = y - 0.35; l = c - 0.4; }
      if (breakoutAt > 0 && i >= breakoutAt) { c = y + 0.65; h = c + 0.3; l = y + 0.1; }
      arr.push(mkBar(i, c - 0.1, h, l, c));
    }
    return arr;
  };

  const resActive = calcStructLines(makeSeries(60, -1));
  const nearR = resActive.lines.find((l) => l.kind === 'nearRes');
  assert.ok(nearR, 'must detect >=3 touch active nearRes');
  assert.equal(nearR.touches.length, 3);
  assert.ok(Math.abs(nearR.projPrice - lineAt(60)) < 1e-4);

  const resFlip = calcStructLines(makeSeries(68, 62));
  const flipL = resFlip.lines.find((l) => l.kind === 'flip');
  assert.ok(flipL, 'must convert broken >=3 touch resistance into polarity flip support');
  assert.equal(flipL.breakIdx, 62);
  assert.ok(Math.abs(flipL.projPrice - lineAt(68)) < 1e-4);
  assert.equal(resFlip.summary.supLabel, '转撑');
});

test('struct_calc: strict replay causality (append-only confirmed pivots, zero lookahead)', () => {
  const full = [];
  for (let i = 0; i < 90; i += 1) {
    const base = 50 - i * 0.08 + Math.sin(i * 0.55) * 2.4;
    full.push(mkBar(i, base, base + 0.8, base - 0.7, base + 0.2));
  }
  let prevHighIds = [];
  for (let m = 25; m <= 90; m += 1) {
    const { highs } = extractCausalPivots(full.slice(0, m), 3, 240, 36);
    const ids = highs.map((p) => `${p.i}:${p.p.toFixed(4)}`);
    for (const oldId of prevHighIds) assert.ok(ids.includes(oldId), `confirmed pivot ${oldId} vanished at bar ${m}`);
    prevHighIds = ids;
  }
});

test('store & ind_panel: 模板③ preset, tightened virgin migration, activeTpl flat patch, chipsOpen/helper dodge & HUD isHist', () => {
  assert.ok(MAIN_KEYS.includes('struct'));
  const def = createDefaultSettings();
  assert.deepEqual(def.tpl.saved.map((s) => s.enabled), [true, true, false]);
  assert.equal(def.tpl.saved[0].main.struct.enabled, false);
  assert.equal(def.tpl.saved[2].main.struct.enabled, true);
  assert.equal(def.tpl.saved[2].main.defaultTrend.enabled, false);
  assert.equal(def.tpl.saved[2].sub.kdj, false);

  const preStructSnap = {
    ts: 1700000000,
    tpl: {
      active: 0,
      saved: [
        { enabled: true, main: { defaultTrend: { enabled: true }, ma: { enabled: true } }, sub: { amount: true, kdj: true, macd: true } },
        { enabled: true, main: { defaultTrend: { enabled: true }, boll: { enabled: true } }, sub: { amount: true, kdj: true, macd: true } },
        { enabled: false, main: { defaultTrend: { enabled: true }, ma: { enabled: false }, boll: { enabled: false } }, sub: { amount: true, kdj: true, macd: true } },
      ],
    },
  };
  const migrated = mergeSettingsInto(createDefaultSettings(), preStructSnap);
  assert.equal(migrated.tpl.saved[2].enabled, false);
  assert.equal(migrated.tpl.saved[2].main.struct.enabled, true);
  assert.equal(migrated.tpl.saved[1].main.boll.enabled, true);

  const customPreSnap = JSON.parse(JSON.stringify(preStructSnap));
  customPreSnap.tpl.saved[2].main.defaultTrend.enabled = false;
  const keptCustom = mergeSettingsInto(createDefaultSettings(), customPreSnap);
  assert.equal(keptCustom.tpl.saved[2].main.struct.enabled, false);
  assert.equal(keptCustom.tpl.saved[2].sub.kdj, true);

  const userTurnedOffSnap = JSON.parse(JSON.stringify(migrated));
  userTurnedOffSnap.tpl.saved[2].main.struct.enabled = false;
  userTurnedOffSnap.tpl.saved[2].main.defaultTrend.enabled = true;
  const reloaded = mergeSettingsInto(createDefaultSettings(), userTurnedOffSnap);
  assert.equal(reloaded.tpl.saved[2].main.struct.enabled, false);
  assert.equal(reloaded.tpl.saved[2].main.defaultTrend.enabled, true);

  const prevDoc = globalThis.document;
  let pop = null;
  globalThis.document = {
    documentElement: {},
    body: { appendChild(el) { pop = el; return el; } },
    getElementById: (id) => (id === 'klv2-popover' ? pop : null),
    createElement: () => ({ id: '', className: '', hidden: true, innerHTML: '', style: {}, dataset: {}, setAttribute() {}, querySelector: () => null, querySelectorAll: () => [] }),
    addEventListener() {}, removeEventListener() {},
  };
  try {
    const store = createKlineStore({ storage: { getItem: () => null, setItem: () => {} }, remoteSync: false });
    store.setTplEnabled(2, true, { activate: true });
    assert.equal(store.get().activeTpl, 2);
    store.applySettings({ main: { ma: { enabled: true } } });
    assert.equal(store.get().settings.tpl.saved[2].main.ma.enabled, true);
    assert.equal(store.get().settings.tpl.saved[0].main.ma.enabled, false);

    const panel = createIndPanel(store);
    panel.openIndicators({ getBoundingClientRect: () => ({ left: 80, bottom: 36 }), contains: () => false });
    assert.ok(pop.innerHTML.includes('结构划线（撑压/缺口）'));
    pop.onclick({ stopPropagation() {}, target: { closest: () => ({ dataset: { act: 'param', k: 'struct' }, disabled: false }) } });
    assert.ok(pop.innerHTML.includes('未补缺口带') && pop.innerHTML.includes('最少触点'));
    pop.onchange({ target: { dataset: { p: 'srck', k: 'struct', f: 'showGaps' }, checked: false } });
    pop.onchange({ target: { dataset: { p: 'srnum', k: 'struct', f: 'minTouches' }, value: '4' } });
    assert.equal(store.get().settings.main.struct.showGaps, false);
    assert.equal(store.get().settings.main.struct.minTouches, 4);
    panel.destroy();
  } finally {
    if (prevDoc === undefined) delete globalThis.document; else globalThis.document = prevDoc;
  }

  const sampleBars = Array.from({ length: 70 }, (_, i) => mkBar(i, 20 - i * 0.05, 20.6 - i * 0.05, 19.4 - i * 0.05, 20.1 - i * 0.05));
  sampleBars[10].high = 24.0; sampleBars[28].high = 22.2; sampleBars[46].high = 20.4;
  sampleBars[64].close = 19.5; sampleBars[64].high = 19.8; sampleBars[64].low = 19.2;
  const stData = calcStructLines(sampleBars);
  const hudHist = buildCandleHudIndicators({ yellow: [20, 21], white: [20, 21], struct: stData }, 0);
  const hudLatest = buildCandleHudIndicators({ yellow: [20, 21], white: [20, 21], struct: stData }, 1);
  assert.equal(hudHist.struct.isHist, true);
  assert.equal(hudLatest.struct.isHist, false);

  const textXsNoChips = [], textXsWithChips = [];
  const makeCtx = (xs) => ({
    globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textAlign: '', textBaseline: '',
    save() {}, restore() {}, beginPath() {}, closePath() {}, moveTo() {}, lineTo() {}, quadraticCurveTo() {}, rect() {}, arc() {},
    setLineDash() {}, fill() {}, stroke() {}, fillText(txt, x) { if (/压|撑|未破|守低/.test(String(txt))) xs.push(x); },
    measureText: (s) => ({ width: s.length * 6 }),
  });
  const prim = createStructPrimitive({ enabled: true });
  prim.attached({
    chart: { panes: () => [{ getHeight: () => 360 }], timeScale: () => ({ logicalToCoordinate: (i) => (i - 25) * 12, getVisibleLogicalRange: () => ({ from: 25, to: 70 }) }) },
    series: { priceToCoordinate: (p) => 300 - (p - 15) * 20 },
    requestUpdate() {},
  });
  prim.update({ enabled: true, style: 'glass', bars: sampleBars, struct: stData, isEtf: false, chipsOpen: false, helperPrices: [] });
  prim.paneViews().forEach((v) => v.renderer().draw({ useBitmapCoordinateSpace: (fn) => fn({ context: makeCtx(textXsNoChips), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 640, height: 360 } }) }));
  prim.update({ enabled: true, style: 'glass', bars: sampleBars, struct: stData, isEtf: false, chipsOpen: true, helperPrices: [] });
  prim.paneViews().forEach((v) => v.renderer().draw({ useBitmapCoordinateSpace: (fn) => fn({ context: makeCtx(textXsWithChips), horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 640, height: 360 } }) }));
  assert.ok(textXsNoChips.length >= 1 && textXsWithChips.length >= 1);
  assert.ok(textXsWithChips[0] < textXsNoChips[0] - 100, 'chipsOpen must shift struct pills left clear of daily chips wall');
});

test('static guards: struct_calc.js & struct_render.js obey line budgets, zero raw colors & ?v=0.9.72 imports', () => {
  for (const [name, maxL] of [['struct_calc.js', 260], ['struct_render.js', 220], ['store.js', 320]]) {
    const src = fs.readFileSync(path.join(V2_DIR, name), 'utf8');
    const lines = src.split(/\r?\n/).length;
    assert.ok(lines <= maxL, `${name} exceeds ${maxL}L: ${lines}`);
    assert.deepEqual(src.match(/#[0-9a-fA-F]{3,8}\b/g) || [], [], `${name} must have zero raw hex`);
    assert.deepEqual(src.match(/rgba?\([^)]*\)/g) || [], [], `${name} must have zero raw rgb/rgba`);
    const imps = [...src.matchAll(/from\s+['"](\.[^'"]+)['"]/g)].map((m) => m[1]);
    for (const spec of imps) assert.ok(spec.endsWith('?v=0.9.72'), `${name} import ${spec} missing ?v=0.9.72`);
  }
});
