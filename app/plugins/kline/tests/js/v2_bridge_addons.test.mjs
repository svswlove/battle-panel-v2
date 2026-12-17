import test from 'node:test';
import assert from 'node:assert/strict';

import { createKlineStore } from '../../frontend/v2/store.js?v=0.9.72';
import { createHostAddons, fetchCandleProgressive } from '../../frontend/v2/host_addons.js?v=0.9.72';
import { createDataCache } from '../../frontend/v2/data_cache.js?v=0.9.72';
import { createTempOverride } from '../../frontend/v2/temp_override.js?v=0.9.72';
import {
  computeMaAlertPoints, createMaAlertPrimitive, createAlertsBar,
} from '../../frontend/v2/alerts_bar.js?v=0.9.72';
import {
  isImportantNews, extractNewsDate8, groupImportantNewsByDate,
  buildNewsMarkerPoints, createNewsMarkersPrimitive, createNewsBulb,
} from '../../frontend/v2/news_bulb.js?v=0.9.72';

test('temp_override: preserves user mode/period in memory and restores on close or normal open', () => {
  const mem = {};
  let writes = 0;
  const ls = {
    getItem: (k) => (k in mem ? mem[k] : null),
    setItem: (k, v) => { writes += 1; mem[k] = String(v); },
  };
  const store = createKlineStore({ storage: ls });
  store.setViewMode('split');
  store.setPeriod('m15');
  const writesBefore = writes;

  const ov = createTempOverride(store);
  const r1 = ov.resolveOpen({ forceMode: 'compare', forcePeriod: 'd' });
  assert.equal(r1.isTemp, true);
  assert.equal(r1.viewMode, 'compare');
  assert.equal(r1.period, 'd');
  assert.equal(ov.hasPendingRestore(), true);
  assert.equal(writes, writesBefore, 'temp override must not write localStorage');

  store.openStock({ code: '600519.SH', viewMode: r1.viewMode, period: r1.period });
  assert.equal(store.get().viewMode, 'compare');
  assert.equal(store.get().period, 'd');

  // Close restores original viewMode / period / lastCandlePeriod
  ov.onClose();
  assert.equal(ov.hasPendingRestore(), false);
  assert.equal(store.get().viewMode, 'split');
  assert.equal(store.get().period, 'm15');
  assert.equal(store.get().lastCandlePeriod, 'm15');

  // Re-enter temp override, then normal open without force* auto-restores
  const r2 = ov.resolveOpen({ forceMode: 'compare', forcePeriod: 'w' });
  store.openStock({ code: '000001.SZ', viewMode: r2.viewMode, period: r2.period });
  assert.equal(store.get().viewMode, 'compare');
  assert.equal(store.get().period, 'w');

  const r3 = ov.resolveOpen({ code: '300750.SZ' });
  assert.equal(r3.isTemp, false);
  assert.equal(ov.hasPendingRestore(), false);
  assert.equal(store.get().viewMode, 'split');
  assert.equal(store.get().period, 'm15');
});

test('alerts_bar: computes MA alert points and manages master/per-item price line visibility', () => {
  const bars = [];
  for (let i = 0; i < 20; i += 1) {
    bars.push({ time: 1700000000 + i * 86400, t8: '202611' + String(i + 1).padStart(2, '0'), close: 10 + i * 0.5, white: 14, yellow: 16 });
  }
  const alerts = [
    { dp_id: 'a1', kind: 'price', raw_kind: 'PRICE_BELOW', price: 18.5, op: '<', enabled: true },
    { dp_id: 'a2', kind: 'line', raw_kind: 'LINE_BELOW', line: 'white', enabled: true },
    { dp_id: 'a3', kind: 'line', raw_kind: 'MA_ABOVE', ma: 'ma5', enabled: true },
    { dp_id: 'a4', kind: 'line', raw_kind: 'LINE_BELOW', line: 'yellow', enabled: false },
  ];
  const pts = computeMaAlertPoints(alerts, bars, null);
  assert.equal(pts.length, 2);
  assert.equal(pts[0].lineKey, 'white');
  assert.equal(pts[0].price, 14);
  assert.ok(pts[0].distPct > 0);
  assert.equal(pts[1].lineKey, 'ma5');
  assert.equal(pts[1].label, '站上MA5');

  const prim = createMaAlertPrimitive({ points: pts });
  assert.equal(prim.paneViews().length, 1);
  assert.equal(prim.getState().points.length, 2);

  let visChanges = 0;
  const bar = createAlertsBar(null, null, null, { onVisibilityChange: () => { visChanges += 1; } });
  assert.equal(bar.isPriceLineVisible('a1'), true, 'price alert line defaults ON');
  bar.toggleAlertVisible('a1');
  assert.equal(bar.isPriceLineVisible('a1'), false);
  bar.toggleAlertVisible('a1');
  assert.equal(bar.isPriceLineVisible('a1'), true);
  bar.setMasterVisible(false);
  assert.equal(bar.isPriceLineVisible('a1'), false);
  bar.setMasterVisible(true);
  assert.equal(bar.isPriceLineVisible('a1'), true);
  assert.equal(visChanges, 4);
});

test('news_bulb: filters important news, builds markers, hitTests, and fetches /api/p/news/list', async () => {
  assert.equal(isImportantNews({ importance: 3, major: 0 }), true);
  assert.equal(isImportantNews({ importance: 1, major: 1 }), true);
  assert.equal(isImportantNews({ importance: 2, major: 0 }), false);
  assert.equal(isImportantNews({ importance: 2, major: 0, stock_important: true }), true);
  assert.equal(extractNewsDate8({ trade_date: '2026-12-10' }), '20261210');

  const rows = [
    { uid: 'u1', trade_date: '20261209', title_show: '重大合同中标', importance: 3, major: 0 },
    { uid: 'u2', trade_date: '20261209', title_show: '必看政策利好', importance: 2, major: 1 },
    { uid: 'u3', trade_date: '20261210', title_show: '普通研报', importance: 1, major: 0 },
  ];
  const groups = groupImportantNewsByDate(rows);
  assert.equal(groups.length, 1);
  assert.equal(groups[0].date8, '20261209');
  assert.equal(groups[0].count, 2);
  assert.equal(groups[0].isMajor, true);

  const bars = [
    { time: 1700000000, t8: '20261209', low: 10.2 },
    { time: 1700086400, t8: '20261210', low: 10.5 },
  ];
  const mpts = buildNewsMarkerPoints(groups, bars);
  assert.equal(mpts.length, 1);
  assert.equal(mpts[0].date8, '20261209');

  const prim = createNewsMarkersPrimitive({ points: mpts });
  prim.getState().screenPts = [{ x: 100, y: 200, pt: mpts[0] }];
  const hit = prim.hitTest(103, 204);
  assert.ok(hit && hit.date8 === '20261209' && hit.count === 2);
  assert.equal(prim.hitTest(200, 300), null);

  const called = [];
  const bulb = createNewsBulb(null, null, null, {
    fetch: async (url) => {
      called.push(url);
      return { ok: true, json: async () => ({ rows }) };
    },
  });
  bulb.onCandleData(bars);
  const res = await bulb.onStockChange('600519.SH');
  assert.equal(res.length, 3);
  assert.equal(called.length, 1);
  assert.equal(called[0], '/api/p/news/list?code=600519.SH&days=30&view=all&hide_noise=true&limit=40');
  assert.equal(bulb.getNewsPrimitive().getState().points.length, 1);
});

test('fetchCandleProgressive: cold daily stock paints include_mf=0 first then backfills mf, warm skips split', async () => {
  const urls = [];
  const cache = createDataCache(async (url) => {
    urls.push(url);
    const hasMf = !url.includes('include_mf=0');
    return {
      ok: true, status: 200,
      json: async () => ({
        bars: [{ t: '20261211', o: 10, h: 11, l: 9.8, c: 10.5, v: 1000 }],
        mf: hasMf ? { '主力资金': [12.3], source: 'cache' } : null,
      }),
    };
  });

  const events = [];
  await fetchCandleProgressive(cache, '601816.SH', 'd', { limit: 240, includeMf: true, includeChipsMeta: false, isTi: false }, {
    onMain: (d, k) => { events.push(['main', k, d.mf != null]); },
    onMf: (d, k) => { events.push(['mf', k, d.mf != null]); },
  });
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(urls.length, 2);
  assert.ok(urls[0].includes('include_mf=0'));
  assert.ok(!urls[1].includes('include_mf=0'));
  assert.deepEqual(events, [['main', '601816.SH|d|0|0', false], ['mf', '601816.SH|d|1|0', true]]);
  assert.equal(cache.hasCandle('601816.SH', 'd', { limit: 240, includeMf: true, includeChipsMeta: false }), true);

  // Second call hits warm full LRU directly (0 extra network calls, single onMain with mf)
  const events2 = [];
  await fetchCandleProgressive(cache, '601816.SH', 'd', { limit: 240, includeMf: true, includeChipsMeta: false, isTi: false }, {
    onMain: (d, k) => { events2.push(['main', k, d.mf != null]); },
    onMf: (d, k) => { events2.push(['mf', k, d.mf != null]); },
  });
  assert.equal(urls.length, 2);
  assert.deepEqual(events2, [['main', '601816.SH|d|1|0', true]]);
});
