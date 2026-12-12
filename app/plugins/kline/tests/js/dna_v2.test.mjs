import test from 'node:test';
import assert from 'node:assert/strict';

import { createDefaultSettings, createKlineStore } from '../../frontend/v2/store.js?v=0.9.72';
import { createDataCache } from '../../frontend/v2/data_cache.js?v=0.9.72';
import {
  normDate8, fmtDate8, fmtSignedPct, shouldFetchDnaOverlay,
  buildDnaMarkerPoints, createDnaMarkersPrimitive, createDnaOverlay,
} from '../../frontend/v2/dna_overlay.js?v=0.9.72';
import { buildComparisonSvg, renderEvidenceCardHtml } from '../../frontend/v2/dna_evidence.js?v=0.9.72';
import { buildDnaViewModel, mountDnaSection } from '../../frontend/v2/dna_section.js?v=0.9.72';
import { createHostAddons } from '../../frontend/v2/host_addons.js?v=0.9.72';

function sampleDnaPayload(overrides) {
  return Object.assign({
    ok: true,
    available: true,
    code: '300750.SZ',
    code6: '300750',
    asof: '2026-12-11',
    source: 'daily_dna',
    summary: {
      r3_tox: 0.72,
      r3_score: 72,
      r1_pct: 68.5,
      r2_pct: 41.2,
      badge: '高危恶庄',
      level: 'bad',
      sec_vol_pct: 84.0,
      sec_vol_badge: '高波板块',
      idio_akill_120: 3,
      victim_akill_120: 2,
      idio_fbrk_250: 4,
      drift_alarm: true,
      verdict: '近半年多次独立A杀，冲高回落特征显著，建议谨慎追高。',
    },
    markers: [
      { d: '2026-11-05', t: 'akill', label: '独立A杀', r5: -11.4, l2_r5: 1.8 },
      { d: '20261112', t: 'fbrk', label: '假突破', r5: -4.2, l2_r5: 2.1 },
      { d: '20261112', t: 'akill', label: '叠加A杀', r5: -9.0, l2_r5: 0.5 },
      { d: '20260101', t: 'akill', label: '不在窗内', r5: -8.0, l2_r5: 0.0 },
    ],
    box250: { low: 140.5, high: 260.0, close: 212.2, amp_pct: 85.1, pos_pct: 60.0 },
    impulses: [
      { d: '20261010', ret1: 6.2, t1: -1.1, t3: -4.5, t5: -8.2, akill: true },
      { d: '20261101', ret1: 5.4, t1: 1.2, t3: 2.0, t5: 3.1, akill: false },
      { d: '20261105', ret1: 8.1, t1: -3.2, t3: -7.5, t5: -11.4, akill: true },
      { d: '20261120', ret1: 5.9, t1: 0.4, t3: -1.0, t5: -2.3, akill: false },
      { d: '20261202', ret1: 7.3, t1: -2.0, t3: -5.1, t5: -6.8, akill: true },
      { d: '20261209', ret1: 6.8, t1: 1.5, t3: 0.2, t5: null, akill: false },
    ],
    m5: {
      requested: false,
      available: false,
      status: 'skipped',
      n_bars: 0,
      n_days: 0,
      spike_fade_rate: null,
      down_vol_share: null,
      disguised_flag: false,
      note: '',
    },
  }, overrides || {});
}

test('store: default tools.dna is false and toggles cleanly via applySettings', () => {
  const def = createDefaultSettings();
  assert.equal(def.tools.dna, false);
  const mem = {};
  const ls = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); } };
  const store = createKlineStore({ storage: ls });
  assert.equal(store.get().settings.tools.dna, false);
  store.applySettings({ tools: { dna: true } }, { remote: false });
  assert.equal(store.get().settings.tools.dna, true);
  store.applySettings({ tools: { dna: false } }, { remote: false });
  assert.equal(store.get().settings.tools.dna, false);
});

test('data_cache: getDna hits /api/p/kline/dna/<code>?include_5m=0|1 and skips non-stock codes', async () => {
  const calls = [];
  const fakeFetch = async (url) => {
    calls.push(url);
    const inc5m = url.includes('include_5m=1');
    return {
      ok: true,
      status: 200,
      json: async () => sampleDnaPayload({ m5: { requested: inc5m, available: inc5m, status: inc5m ? 'ok' : 'skipped', n_bars: inc5m ? 480 : 0, n_days: inc5m ? 10 : 0, spike_fade_rate: inc5m ? 0.65 : null, down_vol_share: inc5m ? 0.58 : null, disguised_flag: inc5m, note: '' } }),
    };
  };
  const cache = createDataCache(fakeFetch);

  // Non-stock codes return null without hitting fetch
  assert.equal(await cache.getDna('000001.SH'), null);
  assert.equal(await cache.getDna('510300.SH'), null);
  assert.equal(await cache.getDna('885001.TI'), null);
  assert.equal(calls.length, 0);

  // Daily DNA (include_5m=0) + cache hit
  const r1 = await cache.getDna('300750.SZ');
  assert.equal(r1.available, true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0], '/api/p/kline/dna/300750.SZ?include_5m=0');

  const r1Cached = await cache.getDna('300750.SZ');
  assert.equal(r1Cached.code, '300750.SZ');
  assert.equal(calls.length, 1, 'second call should hit LRU cache');

  // On-demand 5m deep check (include_5m=1)
  const r2 = await cache.getDna('300750.SZ', { include5m: true, force: true });
  assert.equal(r2.m5.requested, true);
  assert.equal(r2.m5.available, true);
  assert.equal(calls.length, 2);
  assert.equal(calls[1], '/api/p/kline/dna/300750.SZ?include_5m=1');
});

test('dna_overlay: pure guards, marker mapping, primitive drawing above high, and hitTest', () => {
  assert.equal(normDate8('2026-11-05'), '20261105');
  assert.equal(fmtDate8('20261105'), '2026-11-05');
  assert.equal(fmtSignedPct(8.24), '+8.2%');
  assert.equal(fmtSignedPct(-11.4), '-11.4%');
  assert.equal(fmtSignedPct(null), '—');

  assert.equal(shouldFetchDnaOverlay({ code: '300750.SZ', period: 'd', settings: { tools: { dna: true } } }), true);
  assert.equal(shouldFetchDnaOverlay({ code: '300750.SZ', period: 'd', settings: { tools: { dna: false } } }), false);
  assert.equal(shouldFetchDnaOverlay({ code: '300750.SZ', period: 'w', settings: { tools: { dna: true } } }), false);
  assert.equal(shouldFetchDnaOverlay({ code: '300750.SZ', period: 't', settings: { tools: { dna: true } } }), false);
  assert.equal(shouldFetchDnaOverlay({ code: '000001.SH', period: 'd', settings: { tools: { dna: true } } }), false);

  const bars = [
    { time: 1700000000, t8: '20261105', high: 200.5, low: 190.0 },
    { time: 1700086400, t8: '20261112', high: 210.0, low: 198.0 },
  ];
  const pts = buildDnaMarkerPoints(sampleDnaPayload().markers, bars);
  assert.equal(pts.length, 3, 'unmatched date 20260101 is skipped');
  assert.equal(pts[0].t, 'akill');
  assert.equal(pts[0].high, 200.5);
  assert.equal(pts[0].stackIdx, 0);
  assert.equal(pts[1].t, 'fbrk');
  assert.equal(pts[1].stackIdx, 0);
  assert.equal(pts[2].t, 'akill');
  assert.equal(pts[2].stackIdx, 1, 'second marker on same date stacks above first');

  // Verify primitive draws ABOVE bar high and hitTests accurately
  const drawOps = [];
  const prim = createDnaMarkersPrimitive({ enabled: true, points: pts, palette: { down: 'DOWN', warn: 'WARN' } });
  prim.attached({
    chart: { timeScale: () => ({ timeToCoordinate: (t) => (t === 1700000000 ? 100 : 200) }) },
    series: { priceToCoordinate: (p) => (p === 200.5 ? 120 : 100) },
    requestUpdate: () => {},
  });
  const fakeCtx = {
    globalAlpha: 1,
    save: () => {},
    restore: () => {},
    beginPath: () => {},
    moveTo: (x, y) => drawOps.push(['M', x, y]),
    lineTo: (x, y) => drawOps.push(['L', x, y]),
    closePath: () => {},
    fill: () => drawOps.push(['F', fakeCtx.fillStyle]),
  };
  prim.paneViews()[0].renderer().draw({
    useBitmapCoordinateSpace: (cb) => cb({ context: fakeCtx, horizontalPixelRatio: 1, verticalPixelRatio: 1 }),
  });
  assert.ok(drawOps.some((op) => op[0] === 'F' && op[1] === 'DOWN'));
  assert.ok(drawOps.some((op) => op[0] === 'F' && op[1] === 'WARN'));

  // bar 1 high is at y=120, marker should sit above it at y=107
  const hit = prim.hitTest(102, 108);
  assert.ok(hit);
  assert.equal(hit.date8, '20261105');
  assert.equal(hit.t, 'akill');
  assert.equal(hit.r5, -11.4);
  assert.equal(hit.l2_r5, 1.8);
  assert.equal(prim.hitTest(400, 400), null);
});

test('dna_overlay: DOM-free Node controller only fetches when tools.dna=true & daily stock', async () => {
  const mem = {};
  const ls = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); } };
  const store = createKlineStore({ storage: ls });
  let dnaFetches = 0;
  const cache = createDataCache(async () => {
    dnaFetches += 1;
    return { ok: true, status: 200, json: async () => sampleDnaPayload() };
  });

  const ov = createDnaOverlay(store, null, null, cache);
  store.openStock({ code: '300750.SZ', period: 'd' });
  await ov.onStockChange('300750.SZ');
  assert.equal(dnaFetches, 0, 'must not fetch when tools.dna is false');
  assert.equal(ov.getPrimitive().getState().enabled, false);

  // Turn on tools.dna -> triggers fetch
  store.applySettings({ tools: { dna: true } }, { remote: false });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(dnaFetches, 1, 'must fetch once when tools.dna turns on for daily stock');
  assert.equal(ov.getPrimitive().getState().enabled, true);

  // Switch to weekly -> disables primitive without extra fetch
  store.setPeriod('w');
  assert.equal(ov.getPrimitive().getState().enabled, false);
  assert.equal(dnaFetches, 1);

  ov.destroy();
});

test('dna_overlay: deactivating tools.dna or switching period never aborts shared in-flight getDna', async () => {
  const mem = {};
  const ls = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); } };
  const store = createKlineStore({ storage: ls });
  let aborted = false;
  let resolveFetch = null;
  const cache = createDataCache((url, init) => new Promise((resolve, reject) => {
    if (init && init.signal) {
      init.signal.addEventListener('abort', () => {
        aborted = true;
        const e = new Error('Aborted'); e.name = 'AbortError';
        reject(e);
      }, { once: true });
    }
    resolveFetch = () => resolve({ ok: true, status: 200, json: async () => sampleDnaPayload() });
  }));

  store.applySettings({ tools: { dna: true } }, { remote: false });
  const ov = createDnaOverlay(store, null, null, cache);
  store.openStock({ code: '600400.SH', period: 'd' });
  const pOv = ov.onStockChange('600400.SH');
  const pSec = cache.getDna('600400.SH', { include5m: false, scope: 'dna_drawer' });

  // Switch to intraday and toggle dna off while fetch is still in-flight
  store.setPeriod('t');
  store.applySettings({ tools: { dna: false } }, { remote: false });
  assert.equal(aborted, false, 'dna_overlay deactivation must not abort shared inflight getDna');

  resolveFetch();
  const [rSec] = await Promise.all([pSec, pOv]);
  assert.equal(rSec.available, true);
  ov.destroy();
});

test('dna_section: sec_vol_pct 0..1 fraction and 0..100 normalization + calm sector badge', () => {
  const calmVm = buildDnaViewModel('600400.SH', sampleDnaPayload({
    code: '600400.SH',
    summary: {
      r3_tox: 0.4817,
      r3_score: 51.8,
      badge: '',
      level: 'clean',
      sec_vol_pct: 0.2713,
      sec_vol_badge: '',
      idio_akill_120: 3,
      victim_akill_120: 5,
      idio_fbrk_250: 4,
      drift_alarm: false,
      verdict: '总体股性正常（健康分 52/100）',
    },
  }));
  assert.ok(Math.abs(calmVm.secVolPct100 - 27.13) < 1e-6);
  assert.equal(calmVm.isHighVolSec, false);
  assert.equal(calmVm.secVolCls, 'mut');
  assert.equal(calmVm.badge, '偶有抽风');

  const highFracVm = buildDnaViewModel('603160.SH', sampleDnaPayload({
    code: '603160.SH',
    summary: {
      r3_tox: 0.0016,
      r3_score: 99.8,
      badge: '',
      level: 'clean',
      sec_vol_pct: 0.9824,
      sec_vol_badge: '高波板块',
      idio_akill_120: 0,
      victim_akill_120: 7,
      idio_fbrk_250: 0,
      drift_alarm: false,
      verdict: '个股股性干净',
    },
  }));
  assert.ok(Math.abs(highFracVm.secVolPct100 - 98.24) < 1e-6);
  assert.equal(highFracVm.isHighVolSec, true);
  assert.equal(highFracVm.secVolCls, 'warn');
  assert.equal(highFracVm.badge, '清白良民');

  const legacyPctVm = buildDnaViewModel('300750.SZ', sampleDnaPayload());
  assert.equal(legacyPctVm.secVolPct100, 84);
  assert.equal(legacyPctVm.isHighVolSec, true);
  assert.equal(legacyPctVm.secVolCls, 'warn');
});

test('dna_section: buildDnaViewModel separates dual badges, formats drift, box250, top-5 impulses & 5m', () => {
  const vm = buildDnaViewModel('300750.SZ', sampleDnaPayload());
  assert.equal(vm.available, true);
  assert.equal(vm.r3ScoreText, '72/100');
  assert.equal(vm.badge, '吃人屠夫');
  assert.equal(vm.levelCls, 'bad');
  assert.equal(vm.secVolBadge, '高波板块');
  assert.equal(vm.secVolCls, 'warn');
  assert.equal(vm.driftText, '近半年独立A杀 3 次；另有 2 次大盘/板块连累已免责');
  assert.equal(vm.driftAlarm, true);
  assert.equal(vm.box250.posClamped, 60);
  assert.equal(vm.impulses.length, 5, 'should cap to recent 5 impulses');
  assert.equal(vm.impulses[0].d, '20261209', 'sorted descending by date');

  // Unavailable fallback
  const emptyVm = buildDnaViewModel('600519.SH', { ok: true, available: false });
  assert.equal(emptyVm.available, false);
  assert.equal(emptyVm.r3ScoreText, '—/100');

  // DOM-free Node guard for mountDnaSection & createHostAddons
  const noopSec = mountDnaSection(null, null, null);
  assert.equal(typeof noopSec.load, 'function');
  assert.equal(typeof noopSec.unmount, 'function');

  const store = createKlineStore();
  const addons = createHostAddons({ store, chrome: null, candleChart: null, overlays: null, dataCache: createDataCache() });
  addons.onCandleData([], null);
  addons.onCrosshair(null);
  addons.applyTheme();
  addons.onClose();
  addons.destroy();
});

test('dna_evidence: 3-line SVG chart, 20日假突破 label, zero raw colors & graceful fallback', () => {
  const hit = {
    date8: '20261112',
    sDate8: '20261105',
    t: 'fbrk',
    label: '20日假突破',
    r5: -5.2,
    l2_r5: 1.4,
    mkt_r5: 0.6,
    excess_r5: -6.6,
    sector_name: '物流',
    s_close: 18.92,
    ref_price: 18.6,
    ref_label: '20日前高',
    below_ref_pct: -3.2,
    curve: {
      dates: ['20261103', '20261104', '20261105', '20261106', '20261110', '20261111', '20261112'],
      t0_i: 2,
      t5_i: 6,
      stock: [-0.5, 0.0, 4.2, 2.1, -1.0, -2.5, -3.1],
      sector: [-0.2, 0.0, 0.4, 0.8, 1.1, 1.3, 1.4],
      market: [-0.1, 0.0, 0.2, 0.3, 0.4, 0.5, 0.6],
    },
  };
  const svg = buildComparisonSvg(hit.curve, 'fbrk');
  assert.ok(svg.includes('<svg') && svg.includes('var(--up)') && svg.includes('var(--accent)') && svg.includes('var(--dim)'));
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(svg), false, 'SVG must have zero raw hex');

  const hoverHtml = renderEvidenceCardHtml(hit, { pinned: false });
  assert.ok(hoverHtml.includes('20日假突破'));
  assert.ok(hoverHtml.includes('点击固定'));
  assert.ok(hoverHtml.includes('物流'));
  assert.ok(hoverHtml.includes('18.60'));

  const pinnedHtml = renderEvidenceCardHtml(hit, { pinned: true });
  assert.ok(pinnedHtml.includes('data-dna-close="1"'));

  // Graceful fallback when curve & sDate8 absent
  const legacyHtml = renderEvidenceCardHtml({ date8: '20261105', t: 'akill', label: '独立A杀', r5: -9.0, l2_r5: 0.5 }, { pinned: false });
  assert.ok(legacyHtml.includes('独立A杀') && legacyHtml.includes('-9.0%'));
});

test('dna_overlay: relaxed candle-column hitTest, span highlight draw, and click-to-pin lifecycle', () => {
  const bars = [
    { time: 1700000000, t8: '20261101', high: 195.0, low: 188.0 },
    { time: 1700086400, t8: '20261102', high: 196.0, low: 189.0 },
    { time: 1700172800, t8: '20261103', high: 197.0, low: 190.0 },
    { time: 1700259200, t8: '20261104', high: 198.0, low: 191.0 },
    { time: 1700345600, t8: '20261105', high: 200.5, low: 192.0 },
    { time: 1700432000, t8: '20261110', high: 201.0, low: 185.0 },
  ];
  const pts = buildDnaMarkerPoints([
    { d: '20261110', s_d: '20261101', t: 'akill', label: '独立A杀', r5: -9.0, l2_r5: 0.8, ref_price: 194.0, ref_label: '起爆开盘' },
  ], bars);
  assert.equal(pts.length, 1);
  assert.equal(pts[0].sDate8, '20261101');
  assert.equal(pts[0].sTime, 1700000000);

  const prim = createDnaMarkersPrimitive({
    enabled: true,
    points: pts,
    activeKey: pts[0].key,
    palette: { down: 'DOWN', warn: 'WARN' },
  });
  prim.attached({
    chart: { timeScale: () => ({ timeToCoordinate: (t) => (t === 1700000000 ? 80 : 180) }) },
    series: { priceToCoordinate: (p) => (p >= 200 ? 100 : (p >= 190 ? 130 : 160)) },
    requestUpdate: () => {},
  });
  let rectCount = 0;
  let strokeCount = 0;
  const fakeCtx = {
    globalAlpha: 1,
    save: () => {},
    restore: () => {},
    setLineDash: () => {},
    fillRect: () => { rectCount += 1; },
    beginPath: () => {},
    moveTo: () => {},
    lineTo: () => {},
    closePath: () => {},
    fill: () => {},
    stroke: () => { strokeCount += 1; },
    fillText: () => {},
  };
  prim.paneViews()[0].renderer().draw({
    useBitmapCoordinateSpace: (cb) => cb({ context: fakeCtx, horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: { width: 600, height: 400 } }),
  });
  assert.ok(rectCount >= 1, 'active event draws translucent [T0..T+5] span band');
  assert.ok(strokeCount >= 2, 'active event draws span boundaries and horizontal ref_price defense line');

  // Candle-body hit (x=182, y=145 is between high=100 and low=160, well below icon y=87)
  const bodyHit = prim.hitTest(182, 145);
  assert.ok(bodyHit && bodyHit.date8 === '20261110', 'hovering on candle body hits marker');

  // Divergence view model check in dna_section
  const dvVm = buildDnaViewModel('600400.SH', sampleDnaPayload({
    divergence: {
      available: true,
      sector_name: '物流',
      decouple_pct: 84.6,
      corr_sector: 0.21,
      weird_dump_120: 4,
      weird_spike_120: 3,
      weird_days_120: 7,
      strong_resist_120: 1,
      tag: '独行怪庄',
      level: 'bad',
    },
  }));
  assert.equal(dvVm.divergence.available, true);
  assert.equal(dvVm.divergence.tag, '独行怪庄');
  assert.equal(dvVm.divergence.levelCls, 'bad');
  assert.equal(dvVm.divergence.weirdDays120, 7);
});
