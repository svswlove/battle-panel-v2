/**
 * K线 v2 知行天眼副图纯函数、模式切换与图例单元测试（Node 原生 ESM，零网络）。
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  SUB_KEYS,
  createDefaultSettings,
  createKlineStore,
  mergeSettingsInto,
} from '../../frontend/v2/store.js?v=0.9.72';
import {
  alignTianyanL2,
  calcTianyan26,
  canFetchTianyanL2,
  createTianyanPrimitive,
  createTianyanSubHandle,
  inferVolHandsScale,
  pickTianyanFlowBars,
  resolveTianyanSeries,
} from '../../frontend/v2/tianyan_calc.js?v=0.9.72';
import {
  computeFloorBandGeometry,
  computeHorizonEma,
  createTianyanFloorPrimitive,
  detectTopDivergenceFlags,
  mapVisibleFloorRuns,
} from '../../frontend/v2/tianyan_floor.js?v=0.9.72';
import { createDataCache } from '../../frontend/v2/data_cache.js?v=0.9.72';
import { createHostAddons } from '../../frontend/v2/host_addons.js?v=0.9.72';
import { createCandleChart } from '../../frontend/v2/chart_candle.js?v=0.9.72';
import { buildSubLegendRows } from '../../frontend/v2/sub_legend.js?v=0.9.72';

test('calcTianyan26 matches Python zhixing_tianyan formula & handles daily(股) vs weekly(手)', () => {
  const closes = new Array(30).fill(10.0).concat([11.0, 10.5, 9.0, 9.5, 8.5]);
  // Daily bars: volume in 股 (100000 股 = 1000 手), amount = close * volume
  const dailyBars = closes.map((c, i) => ({
    t8: String(20260101 + i),
    close: c,
    volume: 100000,
    amount: c * 100000,
  }));
  assert.equal(inferVolHandsScale(dailyBars), 0.01);
  const resD = calcTianyan26(dailyBars, { period: 26 });
  assert.ok(Math.abs(resD.sma[29] - 10.0) < 1e-9);
  assert.ok(Math.abs(resD.delta[30] - (1000 / 11.0)) < 1e-9);
  assert.equal(resD.delta[31], 0); // down above SMA26 -> flat
  assert.ok(Math.abs(resD.delta[32] - (-1000 / 9.0)) < 1e-9);
  assert.equal(resD.delta[33], 0); // up below SMA26 -> flat
  assert.ok(Math.abs(resD.delta[34] - (-1000 / 8.5)) < 1e-9);

  // Weekly bars from eltdx: volume already in 手 (1000 手), amount = close * 1000 * 100
  const weeklyBars = closes.map((c, i) => ({
    t8: String(20260101 + i),
    close: c,
    volume: 1000,
    amount: c * 1000 * 100,
  }));
  assert.equal(inferVolHandsScale(weeklyBars), 1.0);
  const resW = calcTianyan26(weeklyBars, { period: 26 });
  assert.ok(Math.abs(resW.values[34] - resD.values[34]) < 1e-9);
});

test('canFetchTianyanL2 & resolveTianyanSeries auto/l2/kline mode switching', () => {
  assert.equal(canFetchTianyanL2('600309.SH', 'd'), true);
  assert.equal(canFetchTianyanL2('512480.SH', 'd'), true);
  assert.equal(canFetchTianyanL2('600309.SH', 'w'), false);
  assert.equal(canFetchTianyanL2('430047.BJ', 'd'), false);
  assert.equal(canFetchTianyanL2('000001.SH', 'd'), false);
  assert.equal(canFetchTianyanL2('886108.TI', 'd'), false);

  const bars = [
    { t8: '20261211', close: 10, volume: 100000, amount: 1e6 },
    { t8: '20261214', close: 11, volume: 120000, amount: 1.32e6 },
    { t8: '20261215', close: 11.5, volume: 150000, amount: 1.725e6 },
  ];
  const l2Payload = {
    available: true,
    dates: ['20261211', '20261214', '20261215'],
    values: [-0.83, -0.79, -0.72],
    daily_ratio: [-0.01, 0.04, 0.07],
    intraday_patched: true,
    asof_date: '20261215',
    cah_source: 'cache',
  };

  // Auto + daily + L2 present -> L2 purple
  const rAutoD = resolveTianyanSeries(bars, l2Payload, { code: '600309.SH', period: 'd', mode: 'auto' });
  assert.equal(rAutoD.activeKind, 'l2');
  assert.equal(rAutoD.intradayPatched, true);
  assert.equal(rAutoD.values[2], -0.72);

  // Auto + weekly -> K-line red fallback with 周线自动
  const rAutoW = resolveTianyanSeries(bars, l2Payload, { code: '600309.SH', period: 'w', mode: 'auto' });
  assert.equal(rAutoW.activeKind, 'kline');
  assert.equal(rAutoW.fallbackReason, '周线自动');

  // Auto + BJ (no L2) -> K-line red fallback
  const rAutoBj = resolveTianyanSeries(bars, null, { code: '430047.BJ', period: 'd', mode: 'auto' });
  assert.equal(rAutoBj.activeKind, 'kline');
  assert.equal(rAutoBj.fallbackReason, '无L2自动');

  // Forced L2 + weekly -> unavailable
  const rL2W = resolveTianyanSeries(bars, l2Payload, { code: '600309.SH', period: 'w', mode: 'l2' });
  assert.equal(rL2W.activeKind, 'unavailable');
  assert.equal(rL2W.fallbackReason, '仅支持沪深日线');

  // Forced K-line + daily -> K-line red even if L2 present
  const rK = resolveTianyanSeries(bars, l2Payload, { code: '600309.SH', period: 'd', mode: 'kline' });
  assert.equal(rK.activeKind, 'kline');
  assert.equal(rK.fallbackReason, '');

  const al = alignTianyanL2(bars, l2Payload);
  assert.equal(al.covered, 3);
});

test('store persists sub.tianyan and sub.tianyanP.mode while keeping mf retired', () => {
  assert.ok(SUB_KEYS.includes('tianyan'));
  assert.equal(SUB_KEYS.includes('mf'), false);
  const def = createDefaultSettings();
  assert.equal(def.sub.tianyan, false);
  assert.equal(def.sub.tianyanP.mode, 'auto');

  const merged = mergeSettingsInto(createDefaultSettings(), {
    sub: { tianyan: true, tianyanP: { mode: 'kline' }, mf: true },
  });
  assert.equal(merged.sub.tianyan, true);
  assert.equal(merged.sub.tianyanP.mode, 'kline');
  assert.equal(merged.sub.mf, false);

  // Invalid mode falls back to auto
  const bad = mergeSettingsInto(createDefaultSettings(), {
    sub: { tianyanP: { mode: 'invalid_xyz' } },
  });
  assert.equal(bad.sub.tianyanP.mode, 'auto');

  const mem = {};
  const ls = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); } };
  const st = createKlineStore({ storage: ls, remoteSync: false });
  st.applySettings({ sub: { tianyan: true, tianyanP: { mode: 'l2' } } });
  assert.equal(st.get().settings.sub.tianyan, true);
  assert.equal(st.get().settings.sub.tianyanP.mode, 'l2');
});

test('sub_legend renders L2 purple, K-line red, and unavailable Tianyan readouts', () => {
  const kd = [{ time: 1 }, { time: 2 }];
  const rowsL2 = buildSubLegendRows({
    panes: [240, 90], keys: ['tianyan'], solo: -1, kd, idx: 1,
    ind: {
      tianyan: {
        activeKind: 'l2', values: [-0.8, -0.72], dailyRatio: [0.01, 0.052],
        intradayPatched: true, statusTag: '未验证',
      },
    },
  });
  assert.equal(rowsL2.length, 1);
  assert.equal(rowsL2[0].parts[0].label, '天眼·L2');
  assert.equal(rowsL2[0].parts[0].val, '-0.72');
  assert.equal(rowsL2[0].parts[1].label, '日比');
  assert.equal(rowsL2[0].parts[1].val, '+5.2%');
  assert.equal(rowsL2[0].parts[2].label, '盘中');

  const rowsK = buildSubLegendRows({
    panes: [240, 90], keys: ['tianyan'], solo: -1, kd, idx: 1,
    ind: {
      tianyan: {
        activeKind: 'kline', values: [12000, 12000], delta: [12000, 0],
        fallbackReason: '周线自动', statusTag: '未验证',
      },
    },
  });
  assert.equal(rowsK[0].parts[0].label, '天眼·K线');
  assert.equal(rowsK[0].parts[1].val, '平');
  assert.equal(rowsK[0].parts[2].label, '周线自动');

  const rowsUn = buildSubLegendRows({
    panes: [240, 90], keys: ['tianyan'], solo: -1, kd, idx: 1,
    ind: { tianyan: { activeKind: 'unavailable', fallbackReason: '仅支持沪深日线' } },
  });
  assert.equal(rowsUn[0].parts[0].val, '仅支持沪深日线');
});

test('data_cache never coalesces onto an already-aborted inflight entry', async () => {
  let calls = 0;
  const cache = createDataCache((url, opts) => {
    calls += 1;
    const myCall = calls;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (opts?.signal?.aborted) {
          const e = new Error('Aborted'); e.name = 'AbortError';
          return reject(e);
        }
        resolve({ ok: true, json: async () => ({ call: myCall, available: true, dates: ['20261215'], values: [-0.5] }) });
      }, 15);
      opts?.signal?.addEventListener('abort', () => {
        clearTimeout(timer);
        const e = new Error('Aborted'); e.name = 'AbortError';
        reject(e);
      });
    });
  });

  const p1 = cache.getTianyan('000001.SZ', { records: 700, scope: 'main_aux' });
  cache.abortScope('main_aux');
  // Immediately start a second request before p1's async .finally() runs
  const p2 = cache.getTianyan('000001.SZ', { records: 700, scope: 'tianyan' });
  await assert.rejects(p1, (e) => e && e.name === 'AbortError');
  const res2 = await p2;
  assert.equal(calls, 2);
  assert.equal(res2.call, 2);
  assert.equal(res2.available, true);
});

test('host_addons auto-switch d->w->d, new stock w->d with main_aux abort, 1400-bar retention, floor-only & blindMask', async () => {
  const mem = {};
  const ls = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); } };
  const store = createKlineStore({ storage: ls, remoteSync: false });
  store.applySettings({ sub: { tianyan: true, tianyanP: { mode: 'auto' } } });

  const tianyanFetches = [];
  const dataCache = createDataCache((url, opts) => {
    tianyanFetches.push(String(url));
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (opts?.signal?.aborted) { const e = new Error('Aborted'); e.name = 'AbortError'; return reject(e); }
        const code = String(url).split('/tianyan/')[1].split('?')[0];
        resolve({
          ok: true,
          json: async () => ({
            code: decodeURIComponent(code), available: true,
            dates: ['20261211', '20261214', '20261215'],
            values: [-0.82, -0.71, -0.64], daily_ratio: [-0.02, 0.04, 0.03], intraday_patched: true,
          }),
        });
      }, 12);
      opts?.signal?.addEventListener('abort', () => { clearTimeout(timer); const e = new Error('Aborted'); e.name = 'AbortError'; reject(e); });
    });
  });

  const bars = [
    { t8: '20261211', close: 10, volume: 1e5, amount: 1e6 },
    { t8: '20261214', close: 11, volume: 1.2e5, amount: 1.32e6 },
    { t8: '20261215', close: 11.5, volume: 1.4e5, amount: 1.61e6 },
  ];
  let curCode = ''; let curPeriod = 'd'; let tyPayload = null; let tyLoading = false; let kd = [];
  const currentResolved = () => resolveTianyanSeries(kd, tyPayload, {
    code: curCode, period: curPeriod, mode: store.get().settings.sub.tianyanP.mode, l2Loading: tyLoading,
  });
  const candleChart = {
    getLcHandle: () => ({ chart: null, bars: kd }),
    setData(nextBars, o) {
      if (o.code !== curCode) { tyPayload = null; tyLoading = false; }
      curCode = o.code; curPeriod = o.period; kd = nextBars;
    },
    setTianyanData(code, payload, loading) {
      if (code !== curCode) return;
      tyPayload = payload || null; tyLoading = !!loading;
    },
  };
  const addons = createHostAddons({ store, chrome: { els: {} }, candleChart, overlays: {}, dataCache, onSyncExtraLines: () => {} });
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  // 1. Open Stock A on d -> wait -> d->w->d stays L2 without wiping payload
  store.openStock({ code: '600309.SH', name: '万华化学', period: 'd' });
  candleChart.setData(bars, { code: '600309.SH', period: 'd' });
  addons.onCandleData(bars, {});
  await wait(35);
  assert.equal(currentResolved().activeKind, 'l2');

  store.setPeriod('w');
  dataCache.abortScope('main_aux');
  candleChart.setData(bars, { code: '600309.SH', period: 'w' });
  addons.onCandleData(bars, {});
  assert.equal(currentResolved().activeKind, 'kline');
  assert.equal(currentResolved().fallbackReason, '周线自动');

  store.setPeriod('d');
  dataCache.abortScope('main_aux');
  candleChart.setData(bars, { code: '600309.SH', period: 'd' });
  assert.equal(currentResolved().activeKind, 'l2', 'w->d must immediately resolve L2 without waiting');

  // 2. Switch to new stock 000001.SZ while on w, then switch w->d while loadCurrent aborts main_aux
  store.setPeriod('w');
  store.switchStock('000001.SZ', '平安银行');
  candleChart.setData(bars, { code: '000001.SZ', period: 'w' });
  addons.onCandleData(bars, {});
  assert.equal(currentResolved().activeKind, 'kline');

  store.setPeriod('d');
  // Simulate host.js::loadCurrent immediately aborting main_aux + cached candle hitting onCandleData
  dataCache.abortScope('main_aux');
  candleChart.setData(bars, { code: '000001.SZ', period: 'd' });
  addons.onCandleData(bars, {});
  await wait(40);
  assert.equal(currentResolved().activeKind, 'l2', 'new stock w->d must not be killed by main_aux abort');

  // 3. Scrolled > 680 bars (1400 records) -> switch w (240 bars) -> switch d: no downgrade refetch
  const bigBars = new Array(720).fill(null).map((_, idx) => ({ t8: idx === 719 ? '20261215' : '20250101', close: 10, volume: 1e5, amount: 1e6 }));
  candleChart.setData(bigBars, { code: '000001.SZ', period: 'd' });
  addons.onCandleData(bigBars, {});
  await wait(35);
  const fetchesBeforeW = tianyanFetches.length;
  store.setPeriod('w');
  candleChart.setData(bars, { code: '000001.SZ', period: 'w' });
  addons.onCandleData(bars, {});
  store.setPeriod('d');
  candleChart.setData(bars, { code: '000001.SZ', period: 'd' });
  addons.onCandleData(bars, {});
  await wait(30);
  assert.equal(tianyanFetches.length, fetchesBeforeW, 'must reuse 1400-record cache without downgrade refetch');
  assert.equal(currentResolved().activeKind, 'l2');

  // 4. Floor-only mode (sub.tianyan = false, tools.tianyanFloor = true) still fetches L2 on new stock
  store.applySettings({ sub: { tianyan: false }, tools: { tianyanFloor: true } });
  store.switchStock('300750.SZ', '宁德时代');
  candleChart.setData(bars, { code: '300750.SZ', period: 'd' });
  addons.onCandleData(bars, {});
  await wait(35);
  assert.equal(currentResolved().activeKind, 'l2', 'tools.tianyanFloor alone must trigger L2 fetch');

  // 5. blindMask clears L2 and restores when unmasked
  addons.setBlindMask(true);
  assert.equal(tyPayload, null);
  addons.setBlindMask(false);
  await wait(35);
  assert.equal(currentResolved().activeKind, 'l2');
  addons.destroy();
});

test('createTianyanPrimitive draws shading strictly below negative curve down to bm.height (never up to y=0)', () => {
  const fills = [];
  let dashCalls = 0;
  let curPath = [];
  const ctx = {
    globalAlpha: 1,
    save() {}, restore() {},
    setLineDash(arr) { if (Array.isArray(arr) && arr.length) dashCalls += 1; },
    beginPath() { curPath = []; },
    moveTo(x, y) { curPath.push({ op: 'M', x, y }); },
    lineTo(x, y) { curPath.push({ op: 'L', x, y }); },
    quadraticCurveTo(cx, cy, x, y) { curPath.push({ op: 'Q', x, y }); },
    closePath() { curPath.push({ op: 'Z' }); },
    fill() { fills.push(curPath.slice()); },
    stroke() {},
    arc() {},
    createLinearGradient(x0, y0, x1, y1) { return { x0, y0, x1, y1, addColorStop() {} }; },
  };
  const pal = { isDark: true, purple: 'var(--purple-300)', pPurple: 'var(--p-purple-300)', up: 'var(--up)', down: 'var(--down)', dim: 'var(--dim)', grid: 'var(--line-soft)' };
  const pr = createTianyanPrimitive({ palette: pal, enabled: true, style: 'glass', activeKind: 'l2', values: [-1.5, -1.2, -0.8] });
  const chart = { timeScale: () => ({ getVisibleLogicalRange: () => ({ from: 0, to: 2 }), logicalToCoordinate: (i) => 20 + i * 30 }) };
  // All negative values map to y=70..50; y=0 would be at y=10 (above the curve!)
  const series = { priceToCoordinate: (v) => (v === 0 ? 10 : (50 - v * 15)) };
  pr.attached({ chart, series, requestUpdate: () => {} });
  const target = { useBitmapCoordinateSpace: (fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 200, height: 100 } }) };
  pr.paneViews()[0].renderer().draw(target);

  assert.equal(dashCalls, 0, 'must not draw a dashed y=0 axis line');
  assert.ok(fills.length >= 1, 'must draw below-curve area fill');
  const areaPath = fills[0];
  const ys = areaPath.filter((p) => p.y != null).map((p) => p.y);
  assert.ok(ys.includes(100), 'area fill must anchor to bm.height (100)');
  assert.ok(Math.min(...ys) >= 50, 'area fill must never extend above the curve toward y=0 (10)');
});

test('createTianyanPrimitive draws bottom single-sided red/green flow bars for L2, K-line, classic, and skips unavailable/zero', () => {
  const pal = { isDark: true, purple: 'var(--purple-300)', pPurple: 'var(--p-purple-300)', up: 'var(--up)', down: 'var(--down)', dim: 'var(--dim)', grid: 'var(--line-soft)' };
  const runDraw = (spec, bmH = 100) => {
    const fills = [];
    const rects = [];
    const gradStops = [];
    let curPath = [];
    let lastGrad = null;
    const ctx = {
      globalAlpha: 1,
      fillStyle: null,
      save() {}, restore() {},
      setLineDash() {},
      beginPath() { curPath = []; },
      moveTo(x, y) { curPath.push({ op: 'M', x, y }); },
      lineTo(x, y) { curPath.push({ op: 'L', x, y }); },
      quadraticCurveTo(cx, cy, x, y) { curPath.push({ op: 'Q', x, y }); },
      rect(x, y, w, h) { curPath.push({ op: 'R', x, y, w, h }); },
      closePath() { curPath.push({ op: 'Z' }); },
      fill() { fills.push({ style: this.fillStyle, alpha: this.globalAlpha, path: curPath.slice(), stops: lastGrad ? lastGrad.stops.slice() : null }); lastGrad = null; },
      fillRect(x, y, w, h) { rects.push({ style: this.fillStyle, alpha: this.globalAlpha, x, y, w, h }); },
      stroke() {},
      arc() {},
      fillText() {},
      createLinearGradient(x0, y0, x1, y1) {
        const g = { x0, y0, x1, y1, stops: [], addColorStop(off, col) { this.stops.push({ off, col }); gradStops.push({ off, col }); } };
        lastGrad = g;
        return g;
      },
    };
    const pr = createTianyanPrimitive({ palette: pal, enabled: true, ...spec });
    const count = Math.max(1, (spec.values || []).length);
    const chart = { timeScale: () => ({ getVisibleLogicalRange: () => ({ from: 0, to: count - 1 }), logicalToCoordinate: (i) => 20 + i * 24 }) };
    const series = { priceToCoordinate: (v) => 50 - v * 10 };
    pr.attached({ chart, series, requestUpdate: () => {} });
    const target = { useBitmapCoordinateSpace: (fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 200, height: bmH } }) };
    pr.paneViews()[0].renderer().draw(target);
    return { fills, rects, gradStops };
  };

  // 1. L2 glass mode: positive (pal.up) & negative (pal.down) single-sided bars anchored to bm.height (100), <= 38% height
  const l2Res = runDraw({ style: 'glass', activeKind: 'l2', values: [-1.0, -0.5, 0.2, 0.4], bars: [0.05, -0.10, 0, null] });
  const barFills = l2Res.fills.filter((f) => f.stops && f.stops.some((s) => s.col === pal.up || s.col === pal.down));
  assert.equal(barFills.length, 2, 'must draw exactly 2 bars (skipping 0 and null)');
  assert.ok(barFills[0].stops.some((s) => s.col === pal.up), 'positive dailyRatio must use pal.up');
  assert.ok(barFills[1].stops.some((s) => s.col === pal.down), 'negative dailyRatio must use pal.down');
  // Bars must be drawn BEFORE the area fill (behind the line)
  const areaIdx = l2Res.fills.findIndex((f) => f.stops && f.stops.some((s) => s.col === pal.pPurple));
  assert.ok(areaIdx > 1, 'bars must be drawn behind the L2 area fill and line');
  // Heights strictly anchored to bottom=100 and capped within 38% band (y >= 62)
  barFills.forEach((bf) => {
    const ys = bf.path.filter((p) => p.y != null).map((p) => p.y);
    assert.equal(Math.max(...ys), 100, 'bar must anchor at bottom edge bm.height');
    assert.ok(Math.min(...ys) >= 62, 'bar height must stay within lower <=38% band');
  });

  // 2. K-line vol mode: delta bars drawn with pal.up / pal.down
  const kRes = runDraw({ style: 'vol', activeKind: 'kline', values: [100, 50, 80], bars: [1000, -500, 200] });
  const kBars = kRes.fills.filter((f) => f.stops && (f.stops[0].col === pal.up || f.stops[0].col === pal.down));
  // Note: the area fill also uses pal.up, so check the first 3 fills which are the bars
  assert.ok(kBars.length >= 3, 'K-line mode must draw delta bars');
  assert.ok(kBars[0].stops.some((s) => s.col === pal.up));
  assert.ok(kBars[1].stops.some((s) => s.col === pal.down));

  // 3. Classic mode fallback: uses fillRect anchored at bm.height
  const cRes = runDraw({ style: 'classic', activeKind: 'l2', values: [0.1, 0.2], bars: [0.04, -0.02] });
  assert.equal(cRes.rects.length, 2, 'classic mode must draw bars via fillRect');
  assert.equal(cRes.rects[0].style, pal.up);
  assert.equal(cRes.rects[0].y + cRes.rects[0].h, 100);
  assert.equal(cRes.rects[1].style, pal.down);
  assert.equal(cRes.rects[1].y + cRes.rects[1].h, 100);

  // 4. Unavailable mode skips bar drawing completely
  const unRes = runDraw({ style: 'glass', activeKind: 'unavailable', values: [1, 2], bars: [0.5, -0.5] });
  assert.equal(unRes.fills.length, 0);
  assert.equal(unRes.rects.length, 0);

  // 5. Empty / all-zero / single-bar edge cases
  const zeroRes = runDraw({ style: 'classic', activeKind: 'l2', values: [1, 2], bars: [0, null] });
  assert.equal(zeroRes.rects.length, 0, 'all-zero/null bars must draw nothing');
  const oneRes = runDraw({ style: 'classic', activeKind: 'l2', values: [1], bars: [-0.03] });
  assert.equal(oneRes.rects.length, 1, 'single bar must render cleanly');
  assert.equal(oneRes.rects[0].h, 34, 'single non-zero bar fills max 34% band');
});

test('tianyan_floor pure helpers, L2-only divergence detection, bottom zOrder & store persistence', () => {
  const def = createDefaultSettings();
  assert.equal(def.tools.tianyanFloor, false);
  const merged = mergeSettingsInto(createDefaultSettings(), { tools: { tianyanFloor: true } });
  assert.equal(merged.tools.tianyanFloor, true);

  const ema = computeHorizonEma([1, 2, 3, 4, 5], 3);
  assert.equal(ema.length, 5);
  assert.equal(ema[0], 1);
  assert.ok(ema[4] > 3 && ema[4] < 5);

  // Build 22 bars: price rises +12% while L2 Tianyan rolls over from +0.4 to -0.3
  const bars = [];
  const vals = [];
  for (let i = 0; i < 22; i += 1) {
    const c = 10 + i * 0.1;
    bars.push({ open: c - 0.05, high: c + 0.1, low: c - 0.1, close: c });
    vals.push(i < 8 ? (0.1 + i * 0.05) : (0.45 - (i - 8) * 0.06));
  }
  const ema12 = computeHorizonEma(vals, 12);
  const divL2 = detectTopDivergenceFlags(bars, vals, ema12, 'l2', 15);
  assert.equal(divL2[21], true, 'L2 top divergence must fire when price rises >=5% and Tianyan falls below EMA12');
  const divKline = detectTopDivergenceFlags(bars, vals, ema12, 'kline', 15);
  assert.equal(divKline.some(Boolean), false, 'K-line mode must never fire L2 divergence whisper');

  assert.equal(computeFloorBandGeometry(90, 1), null, 'too-short pane hides floor band');
  const geom = computeFloorBandGeometry(400, 1);
  assert.ok(geom && geom.floorY === 398 && geom.bandH >= 36 && geom.bandH <= 78);

  const ts = { getVisibleLogicalRange: () => ({ from: 0, to: 21 }), logicalToCoordinate: (i) => 10 + i * 10 };
  const mapped = mapVisibleFloorRuns(vals, ema12, bars, 22, 0, 21, ts, 1, 1, 400, 'l2');
  assert.equal(mapped.runs.length, 1);
  assert.equal(mapped.runs[0].length, 22);
  assert.ok(mapped.runs[0].every((p) => p.y >= geom.yTop - 1e-6 && p.y <= geom.yBot + 1e-6));

  // Primitive smoke draw: zOrder === 'bottom', fills anchored at floorY, hover ring renders without error
  const fills = [];
  let texts = [];
  let curPath = [];
  const ctx = {
    globalAlpha: 1,
    save() {}, restore() {},
    beginPath() { curPath = []; },
    moveTo(x, y) { curPath.push({ x, y }); },
    lineTo(x, y) { curPath.push({ x, y }); },
    quadraticCurveTo(cx, cy, x, y) { curPath.push({ x, y }); },
    closePath() {},
    fill() { fills.push(curPath.slice()); },
    stroke() {},
    arc() {},
    measureText: (s) => ({ width: String(s).length * 6 }),
    fillText(s) { texts.push(String(s)); },
    createLinearGradient(x0, y0, x1, y1) { return { x0, y0, x1, y1, addColorStop() {} }; },
  };
  const pal = {
    isDark: true, purple: 'var(--purple-300)', pPurple: 'var(--p-purple-300)', pPurple500: 'var(--p-purple-500)',
    up: 'var(--up)', warn: 'var(--warn)', dim: 'var(--dim)', grid: 'var(--line-soft)',
  };
  const floorPr = createTianyanFloorPrimitive({
    palette: pal, enabled: true, style: 'glass', activeKind: 'l2', values: vals, bars, hoverIdx: 21,
  });
  assert.equal(floorPr.paneViews()[0].zOrder(), 'bottom');
  floorPr.attached({ chart: { timeScale: () => ts }, series: {}, requestUpdate: () => {} });
  floorPr.paneViews()[0].renderer().draw({
    useBitmapCoordinateSpace: (fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 320, height: 400 } }),
  });
  assert.ok(fills.some((p) => p.some((pt) => pt.y === geom.floorY)), 'floor fills must anchor strictly down to floorY');
  assert.ok(texts.some((t) => t.includes('天眼·L2')), 'corner watermark must render');
  assert.ok(texts.some((t) => t.includes('顶背离')), 'divergence suffix must render on L2 divergence bar');
});

test('createTianyanFloorPrimitive draws single-sided red/green flow bars anchored at floorY behind curves', () => {
  const pal = {
    isDark: true, purple: 'var(--purple-300)', pPurple: 'var(--p-purple-300)', pPurple500: 'var(--p-purple-500)',
    up: 'var(--up)', down: 'var(--down)', warn: 'var(--warn)', dim: 'var(--dim)', grid: 'var(--line-soft)',
  };
  const runFloor = (spec, bmH = 400) => {
    const fills = [];
    const rects = [];
    let curPath = [];
    let lastGrad = null;
    const ctx = {
      globalAlpha: 1, fillStyle: null,
      save() {}, restore() {},
      beginPath() { curPath = []; },
      moveTo(x, y) { curPath.push({ op: 'M', x, y }); },
      lineTo(x, y) { curPath.push({ op: 'L', x, y }); },
      quadraticCurveTo(cx, cy, x, y) { curPath.push({ op: 'Q', x, y }); },
      rect(x, y, w, h) { curPath.push({ op: 'R', x, y, w, h }); },
      closePath() { curPath.push({ op: 'Z' }); },
      fill() { fills.push({ style: this.fillStyle, alpha: this.globalAlpha, path: curPath.slice(), stops: lastGrad ? lastGrad.stops.slice() : null }); lastGrad = null; },
      fillRect(x, y, w, h) { rects.push({ style: this.fillStyle, alpha: this.globalAlpha, x, y, w, h }); },
      stroke() {}, arc() {}, fillText() {}, measureText: (s) => ({ width: String(s).length * 6 }),
      createLinearGradient(x0, y0, x1, y1) {
        const g = { x0, y0, x1, y1, stops: [], addColorStop(off, col) { this.stops.push({ off, col }); } };
        lastGrad = g;
        return g;
      },
    };
    const count = Math.max(1, (spec.values || []).length);
    const ts = { getVisibleLogicalRange: () => ({ from: 0, to: count - 1 }), logicalToCoordinate: (i) => 20 + i * 24 };
    const pr = createTianyanFloorPrimitive({ palette: pal, enabled: true, ...spec });
    pr.attached({ chart: { timeScale: () => ts }, series: {}, requestUpdate: () => {} });
    pr.paneViews()[0].renderer().draw({
      useBitmapCoordinateSpace: (fn) => fn({ context: ctx, horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 320, height: bmH } }),
    });
    return { fills, rects, geom: computeFloorBandGeometry(bmH, 1) };
  };

  const bars = [{ close: 10 }, { close: 10.5 }, { close: 10.2 }, { close: 10.8 }];
  // 1. L2 glass mode: positive (pal.up) & negative (pal.down) bars anchored at floorY, strictly inside bandH, behind EMA/mist fills
  const l2 = runFloor({ style: 'glass', activeKind: 'l2', values: [-0.8, -0.4, -0.5, -0.2], bars, flowBars: [0.06, -0.12, 0, null] });
  const barFills = l2.fills.filter((f) => f.stops && f.stops.some((s) => s.col === pal.up || s.col === pal.down));
  assert.equal(barFills.length, 2, 'must draw exactly 2 flow bars (skipping 0 and null)');
  assert.ok(barFills[0].stops.some((s) => s.col === pal.up));
  assert.ok(barFills[1].stops.some((s) => s.col === pal.down));
  const mistIdx = l2.fills.findIndex((f) => f.stops && f.stops.some((s) => s.col === pal.pPurple));
  assert.ok(mistIdx > 1, 'floor flow bars must draw behind L2 mist & spine curve');
  barFills.forEach((bf) => {
    const ys = bf.path.filter((p) => p.y != null).map((p) => p.y);
    assert.equal(Math.max(...ys), l2.geom.floorY, 'floor flow bars must anchor strictly at floorY');
    assert.ok(Math.min(...ys) >= l2.geom.bandTop, 'floor flow bars must never spill above floor bandTop');
  });

  // 2. K-line classic mode: fillRect anchored at floorY with red/green
  const kc = runFloor({ style: 'classic', activeKind: 'kline', values: [100, 60, 90, 90], bars, flowBars: [500, -250, 120, 0] });
  assert.equal(kc.rects.length, 3);
  assert.equal(kc.rects[0].style, pal.up);
  assert.equal(kc.rects[1].style, pal.down);
  assert.equal(kc.rects[0].y + kc.rects[0].h, kc.geom.floorY);
  assert.ok(kc.rects[0].y >= kc.geom.bandTop);

  // 3. Unavailable mode skips flow bars
  const un = runFloor({ style: 'glass', activeKind: 'unavailable', values: [1, 2], bars: bars.slice(0, 2), flowBars: [0.2, -0.3] });
  assert.equal(un.fills.length, 0);
  assert.equal(un.rects.length, 0);

  // 4. vol style + shorter/longer flowBars length mismatch + too-short pane (geom == null)
  const volRes = runFloor({ style: 'vol', activeKind: 'kline', values: [100, 60, 90, 90], bars, flowBars: [400, -200] });
  const volBars = volRes.fills.filter((f) => f.stops && (f.stops[0].col === pal.up || f.stops[0].col === pal.down));
  assert.ok(volBars.length >= 2, 'vol style with shorter flowBars must render cleanly without out-of-bounds');
  const longerRes = runFloor({ style: 'classic', activeKind: 'l2', values: [0.1, 0.2], bars: bars.slice(0, 2), flowBars: [0.05, -0.02, 0.09, 0.12] });
  assert.equal(longerRes.rects.length, 2, 'longer flowBars must clamp to values length');
  const tinyRes = runFloor({ style: 'glass', activeKind: 'l2', values: [0.1, 0.2], bars: bars.slice(0, 2), flowBars: [0.05, -0.02] }, 80);
  assert.equal(tinyRes.geom, null);
  assert.equal(tinyRes.fills.length, 0, 'too-short pane (geom == null) must draw nothing');

  // 5. pickTianyanFlowBars & createTianyanSubHandle wiring
  assert.deepEqual(pickTianyanFlowBars({ activeKind: 'l2', dailyRatio: [0.1, -0.2], delta: [9] }), [0.1, -0.2]);
  assert.deepEqual(pickTianyanFlowBars({ activeKind: 'kline', dailyRatio: [0.1], delta: [9, -3] }), [9, -3]);
  assert.deepEqual(pickTianyanFlowBars({ activeKind: 'unavailable', dailyRatio: [0.1], delta: [9] }), []);
  assert.deepEqual(pickTianyanFlowBars(null), []);
  let lastPrState = null;
  const subH = createTianyanSubHandle({
    LC: { LineSeries: 'L' },
    addSub: () => ({ applyOptions() {}, setData() {} }),
    lineOpts: () => ({}),
    attachP: (_s, pr) => ({ update(next) { lastPrState = next; return pr.update(next); } }),
    getPal: () => pal,
    doc: null,
    getStyle: () => 'glass',
    getKd: () => [{ time: 1 }, { time: 2 }],
    pi: 1,
  });
  subH.update({ tianyan: { activeKind: 'l2', values: [0.1, 0.2], dailyRatio: [0.04, -0.02] } });
  assert.deepEqual(lastPrState.bars, [0.04, -0.02]);
  subH.update({ tianyan: { activeKind: 'kline', values: [10, 20], delta: [10, 10] } });
  assert.deepEqual(lastPrState.bars, [10, 10]);
});

test('createCandleChart keeps standard K-line scaleMargins (zero lifting) when tools.tianyanFloor is toggled ON', () => {
  const st = createKlineStore({ storage: { getItem: () => null, setItem: () => {} }, remoteSync: false });
  st.applySettings({ tools: { tianyanFloor: true } });
  let initMargins = null;
  const psCalls = [];
  const mockChart = {
    applyOptions() {},
    addSeries: () => ({ setData() {}, applyOptions() {}, attachPrimitive() {}, createPriceLine: () => ({ applyOptions() {} }), removePriceLine() {}, coordinateToPrice: () => 10, priceToCoordinate: () => 50 }),
    removeSeries() {}, removePane() {},
    panes: () => [{ getHeight: () => 300, getSeries: () => [], setStretchFactor: () => {} }],
    priceScale: (_id, pi) => ({ applyOptions(o) { psCalls.push({ pi, o }); }, width: () => 64 }),
    timeScale: () => ({ applyOptions() {}, getVisibleLogicalRange: () => ({ from: 0, to: 40 }), setVisibleLogicalRange() {}, subscribeVisibleLogicalRangeChange() {}, coordinateToTime: () => 1000 }),
    subscribeCrosshairMove() {}, subscribeClick() {}, remove() {},
  };
  const prevWin = globalThis.window;
  globalThis.window = {
    LightweightCharts: {
      createChart(_el, o) { initMargins = o.rightPriceScale.scaleMargins; return mockChart; },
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
    const chart = createCandleChart(container, st, null, {});
    assert.deepEqual(initMargins, { top: 0.11, bottom: 0.08 }, 'initial main-pane scaleMargins must not lift K-lines');
    chart.setData([
      { t: '20261211', o: 10, h: 11, l: 9.5, c: 10.5, v: 1e5, amount: 1e6 },
      { t: '20261214', o: 10.5, h: 11.2, l: 10, c: 11, v: 1.2e5, amount: 1.3e6 },
    ], { code: '600309.SH', period: 'd' });
    st.applySettings({ tools: { tianyanFloor: false } });
    st.applySettings({ tools: { tianyanFloor: true } });
    const lifted = psCalls.filter((c) => (c.pi === 0 || c.pi === undefined) && c.o?.scaleMargins && c.o.scaleMargins.bottom > 0.08);
    assert.equal(lifted.length, 0, 'toggling tianyanFloor must never enlarge main-pane bottom scaleMargin');
    chart.destroy();
  } finally {
    if (prevWin === undefined) delete globalThis.window;
    else globalThis.window = prevWin;
  }
});
