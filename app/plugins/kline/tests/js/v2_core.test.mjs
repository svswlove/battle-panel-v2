/**
 * K线 v2 基础层与纯数学引擎 Node 单测套件（零 DOM 依赖）。
 * 运行：node --test app/plugins/kline/tests/js/v2_core.test.mjs
 */

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  COLOR_TOKENS, VOL_DIFF_ALPHAS, readThemeMode, isDarkTheme, volDiffAlphas,
  readCssToken, readPalette, paletteSignature, withCanvasAlpha, cssColorMix, watchTheme,
} from '../../frontend/v2/theme.js?v=0.9.72';
import {
  LS_KEYS, SUB_KEYS, TPL_GLYPHS, createKlineStore, isTiIndex, isMarketIndex, isEtfCode, isStockCode,
  amtLimitPct, normalizePeriod, mergeSettingsInto, createDefaultSettings,
  isTplEnabled, enabledTplIndices, nextEnabledTplIndex, formatTplCycleHint,
} from '../../frontend/v2/store.js?v=0.9.72';
import { createKlineKeyHandler } from '../../frontend/v2/host.js?v=0.9.72';
import {
  SLOT_N, defaultSlots, isTradingHours, ratioText,
  buildIntradayVolSeries, avgBaseCum, computeVolDiff, createDataCache,
} from '../../frontend/v2/data_cache.js?v=0.9.72';
import {
  toTs, toTsMinute, lcTime, toKLineData, calcYellowWhite, calcMA, calcBOLL,
  calcSupertrend, calcKDJ, calcMACD, calcRSI, calcBrick, calcAmvPct, amvStateRatio,
  calcDongnengK, classifyAmountBar, calcVirtualVolume, uShapeProgress, tradedMinutesOf,
  calcDailyChips,
} from '../../frontend/v2/indicators_calc.js?v=0.9.72';
import {
  vpReadStat, chanMergeBars, chanFindFractals, chanBuildPens, chanBuildSegments,
  chanBuildPivots, chanClassifyTrend, chanFindBSP, calcChanlun,
} from '../../frontend/v2/chanlun_calc.js?v=0.9.72';
import * as IG from '../../../intraday/frontend/indexgrid_calc.js';
import { buildIntradayIndex } from '../../frontend/compare_model.js';
import { buildScoreModel } from '../../frontend/v2/drawer_score.js?v=0.9.72';
import { renderBoardStrip } from '../../frontend/v2/split_info.js?v=0.9.72';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const V2_DIR = path.resolve(HERE, '../../frontend/v2');
const THEMES_CSS = path.resolve(HERE, '../../../../web/themes.css');

function makeStorage(seed) {
  const m = Object.assign({}, seed || {});
  return {
    getItem: (k) => (Object.prototype.hasOwnProperty.call(m, k) ? m[k] : null),
    setItem: (k, v) => { m[k] = String(v); },
    dump: () => Object.assign({}, m),
  };
}

function makeWaveBars(n, opts) {
  const o = opts || {};
  const startDate = new Date(2025, 0, 2);
  const out = [];
  for (let i = 0; i < n; i += 1) {
    const dt = new Date(startDate.getTime() + i * 86400000);
    const pad = (x) => (x < 10 ? '0' + x : String(x));
    const t = `${dt.getFullYear()}${pad(dt.getMonth() + 1)}${pad(dt.getDate())}`;
    const wave = Math.sin(i * 0.42) * 4 + Math.cos(i * 0.13) * 2.5 + (o.drift || 0) * i;
    const base = 20 + wave;
    const open = +(base - 0.3 * Math.cos(i)).toFixed(2);
    const close = +(base + 0.35 * Math.sin(i * 0.7)).toFixed(2);
    const high = +(Math.max(open, close) + 0.6 + (i % 3) * 0.15).toFixed(2);
    const low = +(Math.min(open, close) - 0.6 - ((i + 1) % 3) * 0.15).toFixed(2);
    const volume = 100000 + (i % 7) * 25000;
    const amount = +(volume * close).toFixed(2);
    out.push({ t, o: open, h: high, l: low, c: close, v: volume, amount, turnover: 2.5 + (i % 5) * 0.4, amv: 100 + i * 0.5 + Math.sin(i * 0.3) * 5 });
  }
  return toKLineData(out);
}

// ================================================================ 1. theme.js

test('theme: every COLOR_TOKENS entry exists in themes.css and volDiffAlphas matches spec', () => {
  const css = fs.readFileSync(THEMES_CSS, 'utf8');
  const defined = new Set([...css.matchAll(/(--[a-z0-9-]+)\s*:/g)].map((m) => m[1]));
  for (const [k, tok] of Object.entries(COLOR_TOKENS)) {
    assert.ok(defined.has(tok), `COLOR_TOKENS.${k} (${tok}) missing from themes.css`);
  }
  assert.deepEqual(volDiffAlphas('dark'), { peak: 0.16, mid: 0.03, stroke: 0.30, cell: 0.13 });
  assert.deepEqual(volDiffAlphas('light'), { peak: 0.11, mid: 0.02, stroke: 0.24, cell: 0.10 });
  assert.deepEqual(volDiffAlphas('eyecare'), { peak: 0.12, mid: 0.02, stroke: 0.25, cell: 0.10 });
  assert.deepEqual(volDiffAlphas('unknown'), VOL_DIFF_ALPHAS.dark);
  const copy = volDiffAlphas('dark');
  copy.peak = 0.99;
  assert.equal(VOL_DIFF_ALPHAS.dark.peak, 0.16);
});

test('theme: readPalette resolves CSS vars & nested var() chains without DOM globals', () => {
  const vars = {
    '--up': 'crimson',
    '--down': 'seagreen',
    '--accent': 'var(--brand-ref)',
    '--brand-ref': 'royalblue',
    '--bg': 'black',
    '--card': 'slategray',
    '--fg': 'white',
    '--line': 'gray',
  };
  const mockDoc = {
    documentElement: { getAttribute: (k) => (k === 'data-theme' ? 'light' : '') },
    defaultView: { getComputedStyle: () => ({ getPropertyValue: (n) => vars[n] || '' }) },
  };
  assert.equal(readThemeMode(mockDoc), 'light');
  assert.equal(isDarkTheme(mockDoc), false);
  const pal = readPalette(mockDoc);
  assert.equal(pal.mode, 'light');
  assert.equal(pal.up, 'crimson');
  assert.equal(pal.down, 'seagreen');
  assert.equal(pal.accent, 'royalblue');
  assert.equal(pal.amtRed, 'crimson');
  assert.equal(pal.amtGreen, 'seagreen');
  assert.equal(pal.warn, 'var(--warn)');
  assert.deepEqual(pal.volDiff, { peak: 0.11, mid: 0.02, stroke: 0.24, cell: 0.10 });
  assert.ok(paletteSignature(pal).startsWith('light|black|slategray'));
  assert.equal(cssColorMix('--up', 25), 'color-mix(in srgb, var(--up) 25%, transparent)');
  assert.equal(readCssToken({ getPropertyValue: () => 'var(--a)' }, '--a'), '');

  // Node fallback without doc
  const nodePal = readPalette();
  assert.equal(nodePal.mode, 'dark');
  assert.equal(nodePal.up, 'var(--up)');
});

test('theme: withCanvasAlpha nests alpha and restores even on exception', () => {
  const stack = [];
  const ctx = {
    globalAlpha: 0.8,
    save() { stack.push(this.globalAlpha); },
    restore() { this.globalAlpha = stack.pop(); },
  };
  let innerA = null;
  withCanvasAlpha(ctx, 0.5, () => {
    innerA = ctx.globalAlpha;
    assert.ok(Math.abs(innerA - 0.4) < 1e-9);
  });
  assert.equal(ctx.globalAlpha, 0.8);
  assert.throws(() => {
    withCanvasAlpha(ctx, 0.25, () => {
      assert.ok(Math.abs(ctx.globalAlpha - 0.2) < 1e-9);
      throw new Error('boom');
    });
  }, /boom/);
  assert.equal(ctx.globalAlpha, 0.8);
});

test('theme: watchTheme observes theme changes and deduplicates', () => {
  let theme = 'dark';
  let observerCb = null;
  let disconnected = false;
  const origMO = globalThis.MutationObserver;
  globalThis.MutationObserver = class {
    constructor(cb) { observerCb = cb; }
    observe() {}
    disconnect() { disconnected = true; }
  };
  try {
    const mockDoc = {
      documentElement: { getAttribute: () => theme },
      defaultView: { getComputedStyle: () => ({ getPropertyValue: (n) => (n === '--bg' ? theme : '') }) },
    };
    const seen = [];
    const unsub = watchTheme((p, m) => seen.push(m), mockDoc);
    observerCb();
    assert.equal(seen.length, 0);
    theme = 'eyecare';
    observerCb();
    assert.deepEqual(seen, ['eyecare']);
    observerCb();
    assert.deepEqual(seen, ['eyecare']);
    unsub();
    assert.equal(disconnected, true);
  } finally {
    globalThis.MutationObserver = origMO;
  }
});

// ================================================================ 2. store.js

test('store: confirmed defaults, persistence, and tab auto-switch without opening closed drawer', () => {
  const storage = makeStorage();
  const store = createKlineStore({ storage });
  const st = store.get();

  assert.equal(st.leftListOpen, false);
  assert.equal(st.rightDrawerOpen, false);
  assert.equal(st.rightDrawerTab, 'score');
  assert.equal(st.rightKlineTab, 'score');
  assert.equal(st.volDiffOn, true);
  assert.equal(st.volDiffBase, 'prev');
  assert.equal(st.viewMode, 'single');
  assert.equal(st.splitLayout, 'lr');
  assert.equal(st.lastCandlePeriod, 'd');
  assert.equal(st.drawRailOpen, true);
  assert.equal(st.visibleBars, 60);

  // Switch d -> t while right drawer is CLOSED: tab switches to 'quote', drawer stays CLOSED
  store.switchStock('600519.SH', '贵州茅台');
  store.setPeriod('t');
  assert.equal(store.get().rightDrawerOpen, false);
  assert.equal(store.get().rightDrawerTab, 'quote');

  // Switch t -> m15: tab restores to 'score', drawer stays CLOSED, lastCandlePeriod updated
  store.setPeriod('m15');
  assert.equal(store.get().rightDrawerOpen, false);
  assert.equal(store.get().rightDrawerTab, 'score');
  assert.equal(store.get().lastCandlePeriod, 'm15');

  // Space toggle: m15 -> t -> m15
  store.toggleIntradayCandle();
  assert.equal(store.get().period, 't');
  assert.equal(store.get().rightDrawerTab, 'quote');
  store.toggleIntradayCandle();
  assert.equal(store.get().period, 'm15');
  assert.equal(store.get().rightDrawerTab, 'score');

  // User opens right drawer on 'f10' tab during candle period -> remembered across period switches & restarts
  store.toggleRightDrawer('f10');
  assert.equal(store.get().rightDrawerOpen, true);
  assert.equal(store.get().rightDrawerTab, 'f10');
  assert.equal(store.get().rightKlineTab, 'f10');
  assert.equal(storage.dump()[LS_KEYS.rightOpen], '1');
  assert.equal(storage.dump()[LS_KEYS.rightTab], 'f10');

  store.setPeriod('t');
  assert.equal(store.get().rightDrawerOpen, true);
  assert.equal(store.get().rightDrawerTab, 'quote');
  store.setPeriod('d');
  assert.equal(store.get().rightDrawerOpen, true);
  assert.equal(store.get().rightDrawerTab, 'f10');

  // Clicking active tab closes drawer and persists '0' while retaining remembered tab
  store.toggleRightDrawer('f10');
  assert.equal(store.get().rightDrawerOpen, false);
  assert.equal(storage.dump()[LS_KEYS.rightOpen], '0');
  assert.equal(storage.dump()[LS_KEYS.rightTab], 'f10');

  // Persist left list, draw rail, volDiff, rightTab
  store.toggleLeftList(true);
  store.toggleDrawRail(false);
  store.setVolDiff(false, 'ma5');
  store.setVisibleBars(120);
  store.setMarks({ cost: false });

  const store2 = createKlineStore({ storage });
  assert.equal(store2.get().leftListOpen, true);
  assert.equal(store2.get().rightDrawerOpen, false);
  assert.equal(store2.get().rightDrawerTab, 'f10');
  assert.equal(store2.get().rightKlineTab, 'f10');
  assert.equal(store2.get().drawRailOpen, false);
  assert.equal(store2.get().volDiffOn, false);
  assert.equal(store2.get().volDiffBase, 'ma5');
  assert.equal(store2.get().visibleBars, 120);
  assert.equal(store2.get().marks.cost, false);
  assert.equal(store2.get().marks.bs, true);
});

test('store: classifiers, .TI guards, list navigation, dual templates & remote settings sync', async () => {
  assert.equal(isTiIndex('881126.TI'), true);
  assert.equal(isMarketIndex('881126.TI'), false);
  assert.equal(isMarketIndex('000001.SH'), true);
  assert.equal(isMarketIndex('399006.SZ'), true);
  assert.equal(isMarketIndex('899050.BJ'), true);
  assert.equal(isMarketIndex('000300.CSI'), true);
  assert.equal(isEtfCode('510300.SH'), true);
  assert.equal(isEtfCode('159915.SZ'), true);
  assert.equal(isEtfCode('600519.SH'), false);
  assert.equal(isStockCode('600519.SH'), true);
  assert.equal(isStockCode('688981.SH'), true);
  assert.equal(isStockCode('300750.SZ'), true);
  assert.equal(isStockCode('920001.BJ'), true);
  assert.equal(isStockCode('899050.BJ'), false);
  assert.equal(isStockCode('510300.SH'), false);
  assert.equal(amtLimitPct('600519.SH'), 0.1);
  assert.equal(amtLimitPct('300750.SZ'), 0.2);
  assert.equal(amtLimitPct('688981.SH'), 0.2);
  assert.equal(amtLimitPct('830799.BJ'), 0.3);
  assert.equal(normalizePeriod('intraday'), 't');
  assert.equal(normalizePeriod('weekly'), 'w');

  // Legacy settings migration (retired bg field ignored cleanly)
  const migrated = mergeSettingsInto(createDefaultSettings(), {
    main: { ma: { enabled: true } },
    tools: { paneRatios: [0.5, 0.25, 0.25], tianyanFloor: true },
    bg: { mode: 'l3' },
  });
  assert.equal(migrated.main.ma.enabled, true);
  assert.deepEqual(migrated.tools.paneRatios.d, [0.5, 0.25, 0.25]);
  assert.deepEqual(migrated.tools.paneRatios.w, [0.5, 0.25, 0.25]);
  assert.deepEqual(migrated.tools.paneRatios.t, []);
  assert.equal(migrated.tools.tianyanFloor, true);
  assert.equal('bg' in migrated, false);

  // Store actions + remote GET/PUT merge
  const storage = makeStorage();
  let remoteDoc = { keepOtherKey: 42, kline_lc: { ts: 100, tools: { tianyanFloor: true } }, annotations: { labels: { '600519.SH': [{ text: '龙头', color: 'c', shape: 'fill' }] } } };
  const calls = [];
  const mockFetch = async (url, init) => {
    calls.push({ url, method: (init && init.method) || 'GET' });
    if (init && init.method === 'PUT') {
      remoteDoc = JSON.parse(init.body);
      return { ok: true, status: 200, json: async () => ({ ok: true }) };
    }
    return { ok: true, status: 200, json: async () => remoteDoc };
  };
  const store = createKlineStore({ storage, fetch: mockFetch, debounceMs: 5 });
  store.switchStock('600519.SH', '贵州茅台', { period: 't', list: [{ code: '600519.SH', name: '贵州茅台' }, { code: '881126.TI', name: '半导体' }] });
  assert.equal(store.get().period, 't');
  assert.equal(store.navList(1), true);
  assert.equal(store.get().code, '881126.TI');
  assert.equal(store.get().period, 'd'); // .TI downgraded from t -> d
  assert.equal(store.setPeriod('t'), false);
  assert.equal(store.navList(1), false); // boundary clamp

  await store.loadRemoteSettings();
  assert.equal(store.get().settings.tools.tianyanFloor, true);
  assert.ok(JSON.parse(storage.dump()[LS_KEYS.labels])['600519.SH'].length === 1);

  store.switchTpl(1);
  assert.equal(store.get().activeTpl, 1);
  assert.equal(store.get().settings.tpl.saved.length, 3);
  store.switchTpl(2);
  assert.equal(store.get().activeTpl, 2);
  store.switchTpl(3);
  assert.equal(store.get().activeTpl, 2);
  const capped = mergeSettingsInto(createDefaultSettings(), {
    tpl: { active: 3, saved: [{ sub: { kdj: false } }, { sub: { macd: false } }, { sub: { rsi: { enabled: true } } }, { sub: { brick: true } }] },
  });
  assert.equal(capped.tpl.saved.length, 3);
  assert.equal(capped.tpl.saved[2].sub.rsi.enabled, true);
  assert.equal(capped.tpl.active, 0);
  await store.flushRemoteSettings();
  assert.equal(remoteDoc.keepOtherKey, 42);
  assert.equal(remoteDoc.kline_lc.tpl.active, 2);
  assert.equal(remoteDoc.kline_lc.tpl.saved.length, 3);
  assert.ok(calls.some((c) => c.method === 'PUT'));
});

// ================================================================ 3. data_cache.js

test('data_cache: LRU eviction, include_mf=0, in-flight dedup, SWR, and AbortController scopes', async () => {
  let now = 1_700_000_000_000;
  let seq = 0;
  const urls = [];
  const resolvers = [];
  const mockFetch = (url, init) => {
    urls.push(url);
    return new Promise((resolve, reject) => {
      const id = ++seq;
      if (init && init.signal) {
        init.signal.addEventListener('abort', () => reject(Object.assign(new Error('Aborted'), { name: 'AbortError' })), { once: true });
      }
      resolvers.push({
        url, id,
        finish: (body) => resolve({ ok: true, status: 200, json: async () => body }),
      });
    });
  };

  const cache = createDataCache(mockFetch, { maxEntries: 16, now: () => now, isTrading: () => true });

  // 1) In-flight dedup + include_mf=0
  const p1 = cache.getCandle('600519.SH', 'd', { includeMf: false });
  const p2 = cache.getCandle('600519.SH', 'd', { includeMf: false });
  assert.equal(urls.length, 1);
  assert.ok(urls[0].includes('include_mf=0'));
  resolvers.shift().finish({ bars: [{ t: '20260101', c: 100 }], seq: 1 });
  const [r1, r2] = await Promise.all([p1, p2]);
  assert.equal(r1.seq, 1);
  assert.equal(r2.seq, 1);

  // 2) Fresh hit (0 network calls)
  const r3 = await cache.getCandle('600519.SH', 'd', { includeMf: false });
  assert.equal(r3.seq, 1);
  assert.equal(urls.length, 1);

  // 3) SWR: advance past 15s trading TTL but within 120s stale window
  now += 30_000;
  let revalidated = null;
  const r4 = await cache.getCandle('600519.SH', 'd', { includeMf: false, onRevalidate: (v) => { revalidated = v; } });
  assert.equal(r4.seq, 1); // returns stale immediately
  assert.equal(urls.length, 2); // background fetch launched
  resolvers.shift().finish({ bars: [{ t: '20260101', c: 105 }], seq: 2 });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(revalidated.seq, 2);
  const r5 = await cache.getCandle('600519.SH', 'd', { includeMf: false });
  assert.equal(r5.seq, 2);

  // 4) AbortController per-caller isolation & abortScope
  const ac1 = new AbortController();
  const pa = cache.getQuote5('000001.SZ', { signal: ac1.signal, scope: 'main' });
  const pb = cache.getQuote5('000001.SZ', { scope: 'main' });
  ac1.abort();
  await assert.rejects(pa, { name: 'AbortError' });
  resolvers.shift().finish({ price: 12.3 });
  assert.equal((await pb).price, 12.3);

  const pc = cache.getF10('000001.SZ', { scope: 'drawer' });
  cache.abortScope('drawer');
  await assert.rejects(pc, { name: 'AbortError' });

  // 5) Batch scores warm individual getScore cache
  const bsP = cache.getBatchScores(['600519.SH', '300750.SZ', '881126.TI']);
  const lastRes = resolvers.pop();
  assert.ok(lastRes.url.includes('/api/p/score/hints_map?codes=300750%2C600519'));
  lastRes.finish({ available: true, asof: '2026-01-01', map: { '600519': [1, 2, [], ['核心'], '', 88.5, 'S'] }, cards: { '600519': { rank: 1 } } });
  await bsP;
  const urlCountBefore = urls.length;
  const s600 = await cache.getScore('600519.SH');
  assert.equal(urls.length, urlCountBefore); // hit cache!
  assert.equal(s600.hit[5], 88.5);

  // 6) Bounded LRU eviction (maxEntries = 16)
  const lruUrls = [];
  const lruCache = createDataCache(async (url) => {
    lruUrls.push(url);
    return { ok: true, status: 200, json: async () => ({ url }) };
  }, { maxEntries: 16 });
  for (let i = 0; i < 16; i += 1) await lruCache.getXdxr(`6000${String(i).padStart(2, '0')}.SH`);
  assert.equal(lruCache.stats().size, 16);
  // Touch entry 0 so entry 1 becomes least-recently-used
  await lruCache.getXdxr('600000.SH');
  assert.equal(lruUrls.length, 16);
  // Insert 17th entry -> evicts entry 1, keeps entry 0
  await lruCache.getXdxr('600099.SH');
  assert.equal(lruCache.stats().size, 16);
  await lruCache.getXdxr('600000.SH');
  assert.equal(lruUrls.length, 17); // 600000 still cached
  await lruCache.getXdxr('600001.SH');
  assert.equal(lruUrls.length, 18); // 600001 was evicted and refetched

  // 7) P0 regression: getIntraday normalizes prev_close <-> pre_close & buildIntradayIndex accepts both
  const intraCache = createDataCache(async (url) => ({
    ok: true, status: 200,
    json: async () => (url.includes('600499')
      ? { ok: true, date: '20261209', prev_close: 12.93, session: { slots: ['09:30'] }, points: [{ t: '09:30', close: 13.0 }] }
      : { ok: true, date: '20261209', pre_close: 15.5, session: { slots: ['09:30'] }, points: [{ t: '09:30', close: 15.6 }] }),
  }));
  const dPrev = await intraCache.getIntraday('600499.SH');
  assert.equal(dPrev.prev_close, 12.93);
  assert.equal(dPrev.pre_close, 12.93);
  const dPre = await intraCache.getIntraday('600519.SH');
  assert.equal(dPre.pre_close, 15.5);
  assert.equal(dPre.prev_close, 15.5);
  assert.equal(buildIntradayIndex({ prev_close: 12.93, session: { slots: ['09:30'] }, points: [{ t: '09:30', close: 13.0 }] }).pre, 12.93);
  assert.equal(buildIntradayIndex({ pre_close: 15.5, session: { slots: ['09:30'] }, points: [{ t: '09:30', close: 15.6 }] }).pre, 15.5);

  // 8) softLive bypasses client LRU without appending refresh=1, and !includeMf omits mf_lookback
  const softUrls = [];
  const softCache = createDataCache(async (url) => {
    softUrls.push(url);
    return { ok: true, status: 200, json: async () => ({ ok: true, date: '20261210', prev_close: 10, bars: [], points: [] }) };
  });
  await softCache.getIntraday('600519.SH');
  await softCache.getIntraday('600519.SH', { softLive: true });
  await softCache.getIntraday('600519.SH', { force: true });
  assert.equal(softUrls.length, 3);
  assert.equal(softUrls[1].includes('refresh=1'), false, 'softLive must not send refresh=1');
  assert.equal(softUrls[2].includes('refresh=1'), true, 'manual force must send refresh=1');
  await softCache.getCandle('600519.SH', 'd', { includeMf: false, mfLookback: 20 });
  await softCache.getCandle('600519.SH', 'd', { includeMf: false });
  assert.equal(softUrls.length, 4, '!includeMf must share cache key regardless of mfLookback');
  assert.equal(softUrls[3].includes('mf_lookback='), false, '!includeMf must omit mf_lookback');
  await softCache.getCandle('600519.SH', 'd', { includeMf: true, mfLookback: 20, softLive: true });
  assert.equal(softUrls[4].includes('mf_lookback=20'), true);
  assert.equal(softUrls[4].includes('refresh=1'), false);

  // 9) New v2 UX defaults: infoDensity, intradaySub/Order, splitDateLock, overview tab
  const stUx = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
  assert.equal(stUx.get().settings.tools.infoDensity, 'standard');
  assert.deepEqual(stUx.get().settings.tools.intradaySub, ['vol']);
  assert.deepEqual(stUx.get().settings.tools.intradaySubOrder, ['vol', 'macd', 'kdj']);
  assert.equal(stUx.get().settings.tools.splitDateLock, false);
  assert.equal(stUx.get().settings.sub.amount, true);
  assert.equal(stUx.get().settings.sub.macd, true);
  assert.equal(stUx.get().settings.sub.kdj, true);
  assert.equal(stUx.get().settings.sub.amv, false);
  assert.equal(stUx.get().settings.sub.brick, false);
  assert.equal(stUx.get().settings.sub.rsi.enabled, false);
  assert.deepEqual(stUx.get().settings.sub.paneOrder.slice(0, 3), ['amount', 'macd', 'kdj']);
  assert.equal(stUx.get().rightDrawerTab, 'score');
  assert.equal(stUx.setRightDrawerTab('overview'), true);
  assert.equal(stUx.get().rightDrawerTab, 'overview');
});

test('data_cache: intraday vol baseline (1d prev + 5d ma5), maskByClose, ratioText & unit symmetry', async () => {
  assert.equal(defaultSlots().length, SLOT_N);
  assert.equal(isTradingHours(new Date(2026, 3, 8, 10, 30)), true); // Wed 10:30
  assert.equal(isTradingHours(new Date(2026, 3, 8, 12, 0)), false); // Wed 12:00 lunch
  assert.equal(isTradingHours(new Date(2026, 3, 11, 10, 30)), false); // Sat
  assert.equal(ratioText(150, 100), '×1.50');
  assert.equal(ratioText(150, 0), '—');

  const slots = defaultSlots();
  const makeDay = (date, mult, withAmt) => ({
    date, prev_close: 10,
    points: [
      { t: '09:30', close: 10.1, avg: 10.05, amount: withAmt ? 100 * mult : 0, volume: 10 * mult },
      { t: '09:31', close: 10.2, avg: 10.1, amount: withAmt ? 200 * mult : 0, volume: 20 * mult },
    ],
  });
  const today = buildIntradayVolSeries({
    date: '20260408', prev_close: 10, session: { slots },
    points: [
      { t: '09:30', close: 10.2, avg: 10.1, amount: 150, volume: 15 },
      { t: '09:31', close: 10.3, avg: 10.2, amount: 300, volume: 30 },
    ],
  });
  const days6 = [
    makeDay('20260401', 1, true), makeDay('20260402', 2, true),
    makeDay('20260403', 3, true), makeDay('20260406', 4, true),
    makeDay('20260407', 2, true), makeDay('20260408', 9, true),
  ];
  const prevBase = avgBaseCum(days6, '20260408', { slots, maxDays: 1 });
  assert.deepEqual(prevBase.dates, ['20260407']);
  const diff1 = computeVolDiff(today, prevBase);
  assert.equal(diff1.unit, 'amount');
  assert.equal(diff1.diff[0], 150 - 200); // -50
  assert.equal(diff1.diff[1], 450 - 600); // -150
  assert.equal(diff1.diff[2], null); // maskByClose blocks future slots
  assert.equal(diff1.maxAbs, 150);
  assert.equal(diff1.ratioText, '×0.75');

  // 5-day avg: mult average of [1,2,3,4,2] = 2.4 -> slot0=240, slot1=720
  const ma5Base = avgBaseCum(days6, '20260408', { slots, maxDays: 5 });
  assert.equal(ma5Base.count, 5);
  assert.ok(Math.abs(ma5Base.cumAmt[1] - 720) < 1e-6);

  // Symmetry guard: baseline lacks amount -> BOTH sides fall back to volume
  const noAmtBase = avgBaseCum([makeDay('20260407', 2, false)], '20260408', { slots, maxDays: 1 });
  const diffSym = computeVolDiff(today, noAmtBase);
  assert.equal(diffSym.unit, 'volume');
  assert.equal(diffSym.lastToday, 45);
  assert.equal(diffSym.lastBase, 60);
  assert.equal(diffSym.ratioText, '×0.75');

  // Parity against intraday/frontend/indexgrid_calc.js
  const igToday = IG.buildSeries({ ok: true, date: '20260408', pre_close: 10, session: { slots }, points: [
    { t: '09:30', close: 10.2, avg: 10.1, amount: 150, volume: 15 },
    { t: '09:31', close: 10.3, avg: 10.2, amount: 300, volume: 30 },
  ] });
  const igBase = IG.cumBySlot({ ok: true, date: '20260407', pre_close: 10, session: { slots }, points: makeDay('20260407', 2, true).points });
  const igDiffs = IG.maskByClose(IG.diffSeries(igToday.cum, igBase), igToday.close);
  assert.deepEqual(diff1.diff, igDiffs);
  assert.equal(diff1.maxAbs, IG.maxAbsOf(igDiffs));
  assert.equal(diff1.ratioText, IG.ratioText(igToday.lastCum, igBase[igToday.filled - 1]));

  // getVolBaseline via cache: .TI skipped, 'ma5' requests days=6
  const requested = [];
  const cache = createDataCache(async (url) => {
    requested.push(url);
    return { ok: true, status: 200, json: async () => ({ session: { slots }, days: days6 }) };
  });
  assert.equal(await cache.getVolBaseline('881126.TI', '20260408', 'prev'), null);
  assert.equal(requested.length, 0);
  const b5 = await cache.getVolBaseline('600519.SH', '20260408', 'ma5');
  assert.ok(requested[0].includes('days=6'));
  assert.equal(b5.count, 5);
});

// ================================================================ 4. indicators_calc.js

test('indicators: toTs, toKLineData, YellowWhite, MA, BOLL, Supertrend, KDJ, MACD, RSI, Brick', () => {
  const ts = toTs('20260408');
  assert.ok(ts > 0);
  assert.ok(lcTime(ts) > 0);
  assert.ok(toTsMinute('20260408', '09:35') > toTsMinute('20260408', '09:30'));

  const kd = makeWaveBars(140, { drift: 0.05 });
  assert.equal(kd.length, 140);

  // Yellow/White parity: yellow null until index 113, white always finite
  const yw = calcYellowWhite(kd);
  assert.equal(yw.yellow[112], null);
  assert.ok(Number.isFinite(yw.yellow[113]));
  assert.equal(yw.white[0], kd[0].close);

  // MA & BOLL
  const ma5 = calcMA(kd, 5);
  assert.equal(ma5[3], null);
  const expMa5 = (kd[0].close + kd[1].close + kd[2].close + kd[3].close + kd[4].close) / 5;
  assert.ok(Math.abs(ma5[4] - expMa5) < 1e-9);
  const boll = calcBOLL(kd, 20, 2);
  assert.ok(boll.up[25] > boll.mid[25] && boll.mid[25] > boll.dn[25]);

  // Supertrend RMA & SMA + disconnected segments
  const st = calcSupertrend(kd, { period: 10, mult: 2, src: 0, atrAlgo: 1 });
  const stSma = calcSupertrend(kd, { period: 10, mult: 2, src: 2, atrAlgo: 0 });
  assert.ok(st.segments.length >= 2);
  assert.ok(stSma.segments.length >= 1);
  for (const seg of st.segments) {
    for (let i = 0; i < kd.length; i += 1) {
      if (i < seg.from || i > seg.to) assert.equal(seg.values[i], null);
      else assert.ok(Number.isFinite(seg.values[i]));
    }
  }
  assert.equal(st.flips.length, st.dots.length);

  // KDJ / MACD / RSI / Brick
  const kdj = calcKDJ(kd, { rsv: 9, short: 3, long: 21 });
  assert.equal(kdj.k[7], null);
  assert.ok(Number.isFinite(kdj.j[10]));
  const macd = calcMACD(kd, { fast: 12, slow: 26, signal: 9 });
  assert.ok(Math.abs(macd.hist[40] - macd.histRaw[40] * 2) < 1e-9);
  assert.ok(macd.signals.length >= 1);
  const rsi = calcRSI(kd, [6, 12, 24]);
  assert.equal(rsi.length, 3);
  assert.equal(rsi[0][5], null);
  assert.ok(rsi[0][6] >= 0 && rsi[0][6] <= 100);
  // RSI edge cases: rising -> 100, falling -> 0, flat (0/0) -> 50, short series -> all null, missing close -> no NaN
  const mkSeq = (closes) => closes.map((c, idx) => ({ time: idx + 1, open: c, high: c, low: c, close: c, volume: 1 }));
  const rsiUp = calcRSI(mkSeq([10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25]), [6, 12, 24]);
  assert.equal(rsiUp[0][6], 100);
  assert.equal(rsiUp[1][12], 100);
  assert.equal(rsiUp[2][15], null);
  const rsiDn = calcRSI(mkSeq([25, 24, 23, 22, 21, 20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10]), [6, 12, 24]);
  assert.equal(rsiDn[0][6], 0);
  assert.equal(rsiDn[1][12], 0);
  const rsiFlat = calcRSI(mkSeq(Array(15).fill(10)), [6, 12, 24]);
  assert.equal(rsiFlat[0][6], 50);
  assert.equal(rsiFlat[1][12], 50);
  const rsiShort = calcRSI(mkSeq([10, 11, 12]), [6, 12, 24]);
  assert.ok(rsiShort.every((arr) => arr.every((v) => v === null)));
  const rsiGap = calcRSI([{ close: 10 }, { close: 11 }, { close: null }, { close: 12 }, { close: 13 }, { close: 14 }, { close: 15 }, { close: 16 }], [6]);
  assert.ok(rsiGap[0].every((v) => v === null || Number.isFinite(v)));
  const brick = calcBrick(kd);
  assert.equal(brick.values.length, kd.length);
  assert.equal(brick.candles.length, kd.length);
});

test('indicators: AMV pct, Dongneng-K, TDX 5-color amount bars, virtual volume & daily chips', () => {
  const kd = makeWaveBars(140, { drift: 0.08 });
  const amv = calcAmvPct(kd);
  assert.equal(amv.raw[19], null);
  assert.ok(amv.raw[30] >= 0 && amv.raw[30] <= 100);
  assert.ok(Number.isFinite(amv.smoothed[35]));
  assert.deepEqual(amvStateRatio(12, 10, 8), { state: 'bull', t: 1 });
  assert.deepEqual(amvStateRatio(6, 10, 8), { state: 'bear', t: 0 });
  assert.equal(amvStateRatio(9, 10, 8).state, 'mid');

  // Dongneng-K: inject strong breakout bar
  const dnBars = makeWaveBars(60);
  const last = dnBars[dnBars.length - 1];
  const prev = dnBars[dnBars.length - 2];
  last.open = prev.close * 1.01;
  last.low = prev.close * 1.005;
  last.close = prev.close * 1.095;
  last.high = last.close;
  last.volume = prev.volume * 9;
  const dn = calcDongnengK(dnBars);
  assert.equal(dn.sig.length, dnBars.length);
  assert.equal(dn.sig[dn.sig.length - 1], true);

  // TDX 5-color amount bar classification + half/double/doubleDouble
  const b0 = { open: 10, close: 10, amount: 100 };
  const b1 = { open: 10, close: 10.5, amount: 200 }; // double
  const b2 = { open: 10.6, close: 11.55, amount: 400 }; // zt (10%) + doubleDouble
  const c2 = classifyAmountBar(b2, b1, b0, '600519.SH');
  assert.equal(c2.kind, 'zt');
  assert.equal(c2.token, 'amtGold');
  assert.equal(c2.hollow, true);
  assert.equal(c2.doubleVol, true);
  assert.equal(c2.doubleDoubleVol, true);
  // On 300750.SZ (20% limit), +10% is NOT zt
  assert.equal(classifyAmountBar(b2, b1, b0, '300750.SZ').kind, 'bull');
  // dt, fakeBear, fakeBull, flat, halfVol
  assert.equal(classifyAmountBar({ open: 9.5, close: 9.0, amount: 50 }, b0, null, '600519.SH').kind, 'dt');
  assert.equal(classifyAmountBar({ open: 10.4, close: 10.2, amount: 50 }, b0, null, '600519.SH').kind, 'fakeBear');
  assert.equal(classifyAmountBar({ open: 9.6, close: 9.8, amount: 50 }, b0, null, '600519.SH').kind, 'fakeBull');
  const half = classifyAmountBar({ open: 10, close: 10, amount: 40 }, b0, null, '600519.SH');
  assert.equal(half.kind, 'flat');
  assert.equal(half.halfVol, true);

  // Virtual volume
  assert.equal(tradedMinutesOf(new Date(2026, 3, 8, 10, 0)), 30);
  assert.equal(tradedMinutesOf(new Date(2026, 3, 8, 12, 0)), 120);
  assert.equal(uShapeProgress('1000'), 0.18);
  const vBars = [{ t8: '20260408', close: 10, amount: 180 }];
  const vv = calcVirtualVolume(vBars, { now: new Date(2026, 3, 8, 10, 0) });
  assert.equal(vv.source, 'u_shape');
  assert.ok(Math.abs(vv.estimatedAmount - 1000) < 1e-6);
  assert.equal(calcVirtualVolume(vBars, { now: new Date(2026, 3, 8, 9, 32) }), null); // first 5 mins

  // Daily chips
  const chips = calcDailyChips(kd);
  assert.equal(chips.priceBins.length, 150);
  const sumPct = chips.chipPct.reduce((a, b) => a + b, 0);
  assert.ok(Math.abs(sumPct - 1) < 1e-6);
  assert.ok(chips.winner >= 0 && chips.winner <= 1);
  assert.ok(chips.con70 <= chips.con90 + 1e-9);
});

// ================================================================ 5. chanlun_calc.js

test('chanlun: K-merge, fractals, pens, segs (0-3), pivots, pen value zones & BSP anchors', () => {
  // Upward inclusion merge check
  const mBars = [
    { o: 9, h: 10, l: 8, c: 9.5 },
    { o: 9.5, h: 12, l: 9, c: 11 },
    { o: 10.5, h: 11.5, l: 9.5, c: 10.8 }, // contained in bar 1 during uptrend
  ];
  const merged = chanMergeBars(mBars);
  assert.equal(merged.length, 2);
  assert.equal(merged[1].cnt, 2);
  assert.equal(merged[1].mh, 12);
  assert.equal(merged[1].ml, 9.5);
  assert.equal(merged[1].dir, 1);

  // Build synthetic zigzag with clear multi-pivot downtrend -> B1/B2/B3
  const zigzag = [];
  const pivotsPrices = [
    30, 26, 29, 25, 28, 24, // pivot 1 around 25-28
    22, 18, 21, 17, 20, 16, // pivot 2 around 17-20 (lower -> downtrend)
    13, 17, 14.5, 22, 20.5, 25, // new low (B1), higher low (B2), break & pullback above zg (B3)
  ];
  let day = 0;
  for (let w = 0; w < pivotsPrices.length - 1; w += 1) {
    const a = pivotsPrices[w];
    const b = pivotsPrices[w + 1];
    const steps = 6;
    for (let s = 0; s < steps; s += 1) {
      const p = a + ((b - a) * s) / steps;
      const dt = new Date(2025, 0, 2 + day);
      const pad = (x) => (x < 10 ? '0' + x : String(x));
      zigzag.push({
        t: `${dt.getFullYear()}${pad(dt.getMonth() + 1)}${pad(dt.getDate())}`,
        o: +(p - 0.1).toFixed(2), h: +(p + 0.35).toFixed(2),
        l: +(p - 0.35).toFixed(2), c: +(p + 0.1).toFixed(2),
        v: 100000 + (day % 4) * 15000,
      });
      day += 1;
    }
  }
  const kd = toKLineData(zigzag);
  const fracs = chanFindFractals(kd);
  assert.ok(fracs.length >= 10);
  const pens0 = chanBuildPens(kd, { brk: false });
  const pens1 = chanBuildPens(kd, { brk: true });
  assert.ok(pens0.length >= 8 && pens1.length >= pens0.length);

  for (const segAlgo of [0, 1, 2, 3]) {
    const segs = chanBuildSegments(pens0, { version: segAlgo });
    assert.ok(Array.isArray(segs));
  }
  const resAll = calcChanlun(kd, {
    penAlgo: 0, segAlgo: 2, boxAlgo: 0,
    boxPen: true, boxSeg: true, penValue: true, penValueN: 3,
    showMerge: true, showFractal: true, showSegBSP: true, showPenBSP: true,
    bspRange: 'all', bspAnchor: 'extreme',
  });
  assert.ok(resAll.boxes.length >= 1);
  assert.ok(resAll.bands.length >= 1);
  for (const b of resAll.bands) {
    assert.ok(b.val <= b.poc && b.poc <= b.vah);
  }
  assert.ok(resAll.bspPen.length >= 1);
  assert.ok(['up', 'down', 'flat'].includes(resAll.trend));
  assert.equal(chanClassifyTrend([{ zg: 20, zd: 18 }, { zg: 25, zd: 22 }]), 'up');
  assert.equal(chanClassifyTrend([{ zg: 25, zd: 22 }, { zg: 20, zd: 18 }]), 'down');

  // Verify bspAnchor='confirm' shifts confirmed event to confirmIdx & close price
  const resConf = calcChanlun(kd, {
    showPenBSP: true, bspRange: 'all', bspAnchor: 'confirm',
  });
  const confirmedEv = resConf.bspPen.find((e) => e.confirmIdx != null && e.confirmIdx < kd.length);
  if (confirmedEv) {
    assert.equal(confirmedEv.i, confirmedEv.confirmIdx);
    assert.equal(confirmedEv.price, kd[confirmedEv.confirmIdx].close);
    assert.equal(confirmedEv.anchor, 'confirm');
  }
  const vp = vpReadStat(kd.slice(0, 12), 20, 32, 70, 0.01);
  assert.ok(vp && vp.val <= vp.poc && vp.poc <= vp.vah);
  assert.ok(chanFindBSP([], []).events.length === 0);
  assert.equal(chanBuildPivots(pens0, { level: 'pen', version: 1, maxUnits: 4 }).length >= 1, true);
});

// ================================================================ 6. Static Guards

test('static guards: line budgets, zero raw hex/rgb, ?v=0.9.72 imports, no write substrings', () => {
  const limits = {
    'theme.js': 220, 'store.js': 320, 'data_cache.js': 420,
    'indicators_calc.js': 520, 'chanlun_calc.js': 520,
  };
  const banned = [
    '.write_text(', '.write_bytes(', '.mkdir(', '.touch(', '.unlink(', '.rmdir(',
    'os.remove(', 'json.dump(', '.to_sql(', 'INSERT INTO', 'UPDATE ', 'DELETE FROM',
    'DROP TABLE', 'CREATE TABLE', 'requests.post', 'subprocess.',
  ];
  for (const [file, maxLines] of Object.entries(limits)) {
    const src = fs.readFileSync(path.join(V2_DIR, file), 'utf8');
    const lines = src.split(/\r?\n/).length;
    assert.ok(lines <= maxLines, `${file} has ${lines} lines (limit ${maxLines})`);
    assert.deepEqual(src.match(/#[0-9a-fA-F]{3,8}\b/g) || [], [], `${file} must have zero raw hex`);
    assert.deepEqual(src.match(/rgba?\([^)]*\)/g) || [], [], `${file} must have zero raw rgb/rgba`);
    const imps = [...src.matchAll(/from\s+['"](\.[^'"]+)['"]/g)].map((m) => m[1]);
    for (const spec of imps) {
      assert.ok(spec.endsWith('?v=0.9.72'), `${file} import ${spec} missing ?v=0.9.72`);
    }
    for (const tok of banned) {
      assert.ok(!src.includes(tok), `${file} contains banned substring "${tok}"`);
    }
  }
});

// ================================================================ 7. Mainline Primary vs Associated Display

test('drawer_score & split_info: primary sector mainline vs stronger associated mainline', () => {
  const hitBase = [0, 3, [['bad', '出货冷却期']], [], '高位出货', 28.7, 'D', 0.0, 108, 'red'];

  // 1) 常山北明同构：主属 IT服务=B，关联 数据安全=B（同级不重复渲染关联主线，且不误显 S主线）
  const m1 = buildScoreModel('000158.SZ', {
    hit: hitBase,
    asof: '2026-12-11',
    card: {
      sector_code: '881271.TI', sector_name: 'IT服务',
      mainline_grade: 'B', sector_mainline_grade: 'B', sector_mainline_label: '观察',
      best_mainline_code: '885942.TI', best_mainline_name: '数据安全', best_mainline_grade: 'B',
      mainline_ver: 'v3',
    },
  });
  assert.equal(m1.mainlineBadge, 'B主线');
  assert.equal(m1.assocMainline, null);
  const el1 = { hidden: true, innerHTML: '', dataset: {} };
  renderBoardStrip(el1, { industry_detail: [{ name: 'IT服务', code: '881271.TI' }] }, m1, 'standard');
  assert.ok(el1.innerHTML.includes('B主线 #108'));
  assert.ok(!el1.innerHTML.includes('S主线'));

  // 2) 泸州老窖同构：主属 白酒=D（非主线不显 D主线），关联 啤酒概念=S（严格更强，独立可点胶囊）
  const m2 = buildScoreModel('000568.SZ', {
    hit: [3, 1, [], ['走势流畅'], '', 72.0, 'A', 80.5, 12, 'core'],
    asof: '2026-12-11',
    card: {
      sector_code: '881273.TI', sector_name: '白酒',
      mainline_grade: 'D', sector_mainline_grade: 'D',
      best_mainline_code: '885001.TI', best_mainline_name: '啤酒概念', best_mainline_grade: 'S', best_mainline_label: '拥挤',
      mainline_ver: 'v3',
    },
  });
  assert.equal(m2.mainlineBadge, '');
  assert.equal(m2.assocMainline?.chipText, '啤酒概念·S主线');
  const el2 = { hidden: true, innerHTML: '', dataset: {} };
  renderBoardStrip(el2, { industry_detail: [{ name: '白酒', code: '881273.TI' }] }, m2, 'standard');
  assert.ok(!el2.innerHTML.includes('D主线'));
  assert.ok(el2.innerHTML.includes('#12'));
  assert.ok(el2.innerHTML.includes('data-bcode="885001.TI"'));
  assert.ok(el2.innerHTML.includes('啤酒概念·S主线'));

  // 3) 万科A同构：主属 房地产=C（显示 C走坏），关联 装配式建筑=B（严格更强）
  const m3 = buildScoreModel('000002.SZ', {
    hit: [1, 0, [], [], '', 40.0, 'C', 30.0, 20, 'tail'],
    card: {
      sector_code: '881153.TI', sector_name: '房地产',
      sector_mainline_grade: 'C',
      best_mainline_code: '885760.TI', best_mainline_name: '装配式建筑', best_mainline_grade: 'B',
    },
  });
  assert.equal(m3.mainlineBadge, 'C走坏');
  assert.equal(m3.assocMainline?.chipText, '装配式建筑·B主线');

  // 4) 旧字段兼容（无 sector_mainline_grade 时回退 mainline_grade）
  const m4 = buildScoreModel('300750.SZ', {
    hit: [4, 2, [], [], '', 86.0, 'S', 82.0, 1, 'core'],
    card: { sector_name: '电池', mainline_grade: 'S' },
  });
  assert.equal(m4.mainlineBadge, 'S主线');
  assert.equal(m4.assocMainline, null);
});

// ================================================================ 8. MF Retirement & Keyboard Scheme A

test('store: SUB_KEYS excludes mf and mergeSettingsInto strips legacy mf:true / paneOrder mf', () => {
  assert.equal(SUB_KEYS.includes('mf'), false);
  const def = createDefaultSettings();
  assert.equal(def.sub.mf, false);
  assert.equal(def.sub.paneOrder.includes('mf'), false);

  const legacy = {
    sub: { mf: true, paneOrder: ['amount', 'mf', 'amv', 'kdj', 'brick', 'macd', 'rsi'] },
    tpl: {
      active: 1,
      saved: [
        { sub: { mf: true, paneOrder: ['mf', 'amount'] } },
        { sub: { mf: true, paneOrder: ['macd', 'mf', 'amv'] } },
      ],
    },
  };
  const merged = mergeSettingsInto(createDefaultSettings(), legacy);
  assert.equal(merged.sub.mf, false);
  assert.equal(merged.sub.paneOrder.includes('mf'), false);
  for (const slot of merged.tpl.saved) {
    assert.equal(slot.sub.mf, false);
    assert.equal(slot.sub.paneOrder.includes('mf'), false);
    assert.equal(slot.sub.paneOrder.length, SUB_KEYS.length);
  }
});

test('host keyboard scheme A: kbdWizard=0 (G/Alt+G compare with split memory, Ctrl+M noop) & kbdWizard=1 (bare g->search, Alt+G->compare)', () => {
  const store = createKlineStore({ storage: makeStorage() });
  store.openStock({ code: '600519.SH', name: '贵州茅台', period: 'd' });

  let wizard = false;
  const searches = [];
  const toasts = [];
  const periods = [];
  let refreshes = 0;

  const handler = createKlineKeyHandler({
    store,
    isKbdWizard: () => wizard,
    chrome: {
      openSearch: (q) => searches.push(q),
      showToast: (m) => toasts.push(m),
      isSearchOpen: () => false, closeSearch: () => {},
      isMinutePopOpen: () => false, closePopovers: () => {},
    },
    doc: null, win: null, embedded: true,
    selectPeriod: (p) => { periods.push(p); store.setPeriod(p); },
    cyclePeriod: () => {}, navStock: () => {},
    refresh: () => { refreshes += 1; }, close: () => {}, closeDrawingPop: () => false,
    toggleSplitFocus: () => {},
    overlays: { isMenuOpen: () => false, closeMenus: () => {} },
    indPanel: { isOpen: () => false, close: () => {} },
    drawings: { getActiveTool: () => null, setActiveTool: () => {}, hasActiveMode: () => false, clearRange: () => {}, undo: () => false, redo: () => false, deleteSelected: () => 0 },
    compareView: { isPopoverOpen: () => false, closePopovers: () => {}, pageBy: () => {}, toggleIntraday: () => {} },
    addons: { isPopoverOpen: () => false, closePopovers: () => {} },
    candleChart: { resetView: () => {} },
  });

  const fire = (spec) => {
    const ev = Object.assign({
      key: '', code: '', ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: null,
      prevented: false, stopped: false,
      preventDefault() { this.prevented = true; },
      stopImmediatePropagation() { this.stopped = true; },
    }, spec);
    handler(ev);
    return ev;
  };

  // --- kbdWizard = 0 ---
  wizard = false;
  // Ctrl+M must be a no-op
  const cm = fire({ key: 'm', ctrlKey: true });
  assert.equal(cm.prevented, false);
  assert.equal(store.get().viewMode, 'single');

  // Bare 'g': single -> compare -> single
  fire({ key: 'g' });
  assert.equal(store.get().viewMode, 'compare');
  assert.ok(toasts.at(-1).includes('(G 返回)'));
  fire({ key: 'g' });
  assert.equal(store.get().viewMode, 'single');

  // Split memory: split -> compare -> split (via g and Alt+G)
  store.setViewMode('split');
  fire({ key: 'g' });
  assert.equal(store.get().viewMode, 'compare');
  fire({ key: 'g', altKey: true });
  assert.equal(store.get().viewMode, 'split');

  // --- kbdWizard = 1 ---
  wizard = true;
  searches.length = 0;
  // Bare 'g' opens search with 'g' and does NOT switch viewMode
  const bg = fire({ key: 'g' });
  assert.equal(bg.prevented, true);
  assert.deepEqual(searches, ['g']);
  assert.equal(store.get().viewMode, 'split');

  // Alt+G toggles compare (preserving split memory) and toast hints Alt+G
  const ag = fire({ key: 'g', altKey: true });
  assert.equal(ag.prevented, true);
  assert.equal(ag.stopped, true);
  assert.equal(store.get().viewMode, 'compare');
  assert.ok(toasts.at(-1).includes('(Alt+G 返回)'));

  // macOS Option+G fallback via ev.code === 'KeyG' returns to split
  const macAg = fire({ key: '©', code: 'KeyG', altKey: true });
  assert.equal(macAg.prevented, true);
  assert.equal(store.get().viewMode, 'split');

  // Alt+R still triggers refresh in wizard mode; Ctrl+M still noop
  fire({ key: 'r', altKey: true });
  assert.equal(refreshes, 1);
  const cm2 = fire({ key: 'm', ctrlKey: true });
  assert.equal(cm2.prevented, false);
});

// ================================================================ 9. Indicator Template Disable / Restore & Cycling

test('store: 3 indicator templates (3rd closed by default), right-click toggle, lossless config preservation & abnormal snapshot fallback', async () => {
  assert.deepEqual(TPL_GLYPHS, ['①', '②', '③']);
  const def = createDefaultSettings();
  assert.deepEqual(def.tpl.saved.map((s) => s.enabled), [true, true, false]);
  assert.deepEqual(enabledTplIndices(def.tpl.saved), [0, 1]);
  assert.equal(formatTplCycleHint(def.tpl.saved), 'K线指标与模板 (Tab/右键切①/②)');

  // 1) Legacy snapshot without enabled field defaults slots [0,1,2] to [true, true, false]
  const legacySnap = {
    ts: 120,
    tpl: {
      active: 1,
      saved: [
        { main: { ma: { enabled: true } } },
        { main: { boll: { enabled: true, period: 26, multiplier: 2.5 } }, sub: { rsi: { enabled: true } } },
        { sub: { tianyan: true, tianyanP: { mode: 'l2' } } },
      ],
    },
  };
  const mLegacy = mergeSettingsInto(createDefaultSettings(), legacySnap);
  assert.deepEqual(mLegacy.tpl.saved.map((s, i) => isTplEnabled(s, i)), [true, true, false]);
  assert.equal(mLegacy.tpl.active, 1);
  assert.equal(mLegacy.tpl.saved[2].sub.tianyan, true);

  // 2) Abnormal snapshot: all 3 disabled -> auto-restores slot 0 to enabled & active=0
  const mAllOff = mergeSettingsInto(createDefaultSettings(), {
    tpl: { active: 2, saved: [{ enabled: false }, { enabled: false }, { enabled: false }] },
  });
  assert.deepEqual(mAllOff.tpl.saved.map((s) => s.enabled), [true, false, false]);
  assert.equal(mAllOff.tpl.active, 0);

  // 3) Abnormal snapshot: active points to disabled slot -> falls back to first enabled slot
  const mActOff1 = mergeSettingsInto(createDefaultSettings(), {
    tpl: { active: 1, saved: [{ enabled: true }, { enabled: false }, { enabled: true }] },
  });
  assert.equal(mActOff1.tpl.active, 0);
  const mActOff2 = mergeSettingsInto(createDefaultSettings(), {
    tpl: { active: 0, saved: [{ enabled: false }, { enabled: false }, { enabled: true, sub: { brick: true } }] },
  });
  assert.equal(mActOff2.tpl.active, 2);
  assert.equal(mActOff2.sub.brick, true);

  // 4) Lossless disable/restore + active auto-advance + last-remaining guard + localStorage & remote persistence
  const storage = makeStorage();
  let remoteDoc = { kline_lc: { ts: 10 } };
  const mockFetch = async (_url, init) => {
    if (init?.method === 'PUT') {
      remoteDoc = JSON.parse(init.body);
      return { ok: true, status: 200, json: async () => ({ ok: true }) };
    }
    return { ok: true, status: 200, json: async () => remoteDoc };
  };
  const notices = [];
  const store = createKlineStore({ storage, fetch: mockFetch, debounceMs: 5 });
  store.on('notice', (msg) => notices.push(msg));

  // Right-click light up template ③ first, then customize template ② (index 1)
  assert.equal(store.toggleTplEnabled(2), true);
  assert.deepEqual(store.get().settings.tpl.saved.map((s) => s.enabled), [true, true, true]);
  assert.equal(store.get().activeTpl, 0, 'lighting up template ③ in-place keeps current active template ①');

  // Customize template ② (index 1): mainOrder, boll params, rsi, paneOrder
  store.switchTpl(1);
  assert.equal(store.get().activeTpl, 1);
  const savedCustom = JSON.parse(JSON.stringify(store.get().settings.tpl.saved));
  savedCustom[1].main.boll.enabled = true;
  savedCustom[1].main.boll.period = 28;
  savedCustom[1].main.boll.multiplier = 2.4;
  savedCustom[1].main.mainOrder = ['boll', 'defaultTrend', 'ma', 'ma2', 'supertrend', 'chanlun'];
  savedCustom[1].sub.rsi.enabled = true;
  savedCustom[1].sub.tianyan = true;
  savedCustom[1].sub.tianyanP.mode = 'l2';
  savedCustom[1].sub.tianyanP.period = 34;
  savedCustom[1].sub.paneOrder = ['rsi', 'tianyan', 'amount', 'macd', 'kdj', 'amv', 'brick'];
  store.applySettings({ tpl: { active: 1, saved: savedCustom } });
  assert.equal(store.get().settings.main.boll.period, 28);

  // Disabling currently active template ② auto-advances focus to template ③ (index 2)
  assert.equal(store.setTplEnabled(1, false), true);
  assert.equal(store.get().activeTpl, 2);
  assert.equal(store.get().settings.tpl.saved[1].enabled, false);
  assert.equal(store.get().settings.main.boll.enabled, false, 'active main switched to template ③');
  // switchTpl with respectDisabled=true refuses disabled slot
  store.switchTpl(1, { respectDisabled: true });
  assert.equal(store.get().activeTpl, 2);

  // Disabling inactive template ① keeps current active template ③
  assert.equal(store.setTplEnabled(0, false), true);
  assert.equal(store.get().activeTpl, 2);
  assert.deepEqual(enabledTplIndices(store.get().settings.tpl.saved), [2]);
  assert.equal(formatTplCycleHint(store.get().settings.tpl.saved), 'K线指标（当前仅模板③点亮，展开菜单右键可点亮其他模板）');

  // Cannot disable the last remaining enabled template ③
  assert.equal(store.setTplEnabled(2, false), false);
  assert.equal(store.toggleTplEnabled(2), false);
  assert.equal(store.get().settings.tpl.saved[2].enabled, true);
  assert.ok(notices.some((m) => m.includes('至少保留')));

  // Persist to localStorage & remote, reload into fresh store, then re-enable template ② and verify config intact
  await store.flushRemoteSettings();
  assert.equal(remoteDoc.kline_lc.tpl.saved[1].enabled, false);
  assert.equal(remoteDoc.kline_lc.tpl.saved[1].main.boll.period, 28);

  const storeReloaded = createKlineStore({ storage, remoteSync: false });
  assert.equal(storeReloaded.get().activeTpl, 2);
  assert.deepEqual(storeReloaded.get().settings.tpl.saved.map((s) => s.enabled), [false, false, true]);

  assert.equal(storeReloaded.setTplEnabled(1, true, { activate: true }), true);
  assert.equal(storeReloaded.get().activeTpl, 1);
  assert.equal(storeReloaded.get().settings.tpl.saved[1].enabled, true);
  assert.equal(storeReloaded.get().settings.main.boll.enabled, true);
  assert.equal(storeReloaded.get().settings.main.boll.period, 28);
  assert.equal(storeReloaded.get().settings.main.boll.multiplier, 2.4);
  assert.equal(storeReloaded.get().settings.main.mainOrder[0], 'boll');
  assert.equal(storeReloaded.get().settings.sub.rsi.enabled, true);
  assert.equal(storeReloaded.get().settings.sub.tianyan, true);
  assert.equal(storeReloaded.get().settings.sub.tianyanP.mode, 'l2');
  assert.equal(storeReloaded.get().settings.sub.tianyanP.period, 34);
  assert.equal(storeReloaded.get().settings.sub.paneOrder[0], 'rsi');
  assert.equal(storeReloaded.setTplEnabled(null, false), false);
  assert.equal(storeReloaded.setTplEnabled('', false), false);
});

test('host Tab key & store.cycleTpl: skips disabled templates and stays put when only 1 template enabled', () => {
  const store = createKlineStore({ storage: makeStorage(), remoteSync: false });
  store.openStock({ code: '600519.SH', name: '贵州茅台', period: 'd' });
  const toasts = [];
  const handler = createKlineKeyHandler({
    store,
    isKbdWizard: () => false,
    chrome: {
      openSearch: () => {}, showToast: (m, kind) => toasts.push({ m, kind }),
      isSearchOpen: () => false, closeSearch: () => {}, isMinutePopOpen: () => false, closePopovers: () => {},
    },
    doc: null, win: null, embedded: true,
    selectPeriod: (p) => store.setPeriod(p), cyclePeriod: () => {}, navStock: () => {},
    refresh: () => {}, close: () => {}, closeDrawingPop: () => false, toggleSplitFocus: () => {},
    overlays: { isMenuOpen: () => false, closeMenus: () => {} },
    indPanel: { isOpen: () => false, close: () => {} },
    drawings: { getActiveTool: () => null, setActiveTool: () => {}, hasActiveMode: () => false, clearRange: () => {}, undo: () => false, redo: () => false, deleteSelected: () => 0 },
    compareView: { isPopoverOpen: () => false, closePopovers: () => {}, pageBy: () => {}, toggleIntraday: () => {} },
    addons: { isPopoverOpen: () => false, closePopovers: () => {} },
    candleChart: { resetView: () => {} },
  });
  const pressTab = (shiftKey = false) => {
    const ev = { key: 'Tab', code: 'Tab', ctrlKey: false, metaKey: false, altKey: false, shiftKey, prevented: false, preventDefault() { this.prevented = true; }, stopImmediatePropagation() {} };
    handler(ev);
    return ev;
  };

  // By default template ③ is off -> Tab cycles ① -> ② -> ①; then light up ③ and extinguish ② -> ① -> ③ -> ①
  assert.deepEqual(enabledTplIndices(store.get().settings.tpl.saved), [0, 1]);
  pressTab();
  assert.equal(store.get().activeTpl, 1);
  pressTab();
  assert.equal(store.get().activeTpl, 0);

  assert.equal(store.setTplEnabled(2, true), true);
  assert.equal(store.setTplEnabled(1, false), true);
  assert.equal(store.get().activeTpl, 0);
  assert.equal(formatTplCycleHint(store.get().settings.tpl.saved), 'K线指标与模板 (Tab/右键切①/③)');
  assert.equal(nextEnabledTplIndex(store.get().settings.tpl.saved, 0), 2);
  assert.equal(nextEnabledTplIndex(store.get().settings.tpl.saved, 2), 0);

  assert.equal(pressTab().prevented, true);
  assert.equal(store.get().activeTpl, 2);
  assert.deepEqual(toasts.at(-1), { m: '已切换K线指标模板③', kind: 'ok' });

  pressTab();
  assert.equal(store.get().activeTpl, 0);
  assert.deepEqual(toasts.at(-1), { m: '已切换K线指标模板①', kind: 'ok' });

  pressTab(true);
  assert.equal(store.get().activeTpl, 2);
  pressTab(true);
  assert.equal(store.get().activeTpl, 0);

  // Disable template ③ too (only ① left) -> Tab stays on ① with light warn toast
  assert.equal(store.setTplEnabled(2, false), true);
  assert.equal(store.get().activeTpl, 0);
  pressTab();
  assert.equal(store.get().activeTpl, 0);
  assert.deepEqual(toasts.at(-1), { m: '当前仅启用指标模板①', kind: 'warn' });

  // Intraday single mode ignores Tab; split mode allows Tab
  store.setTplEnabled(2, true);
  store.setPeriod('t');
  toasts.length = 0;
  pressTab();
  assert.equal(store.get().activeTpl, 0);
  assert.equal(toasts.length, 0);
  store.setViewMode('split');
  pressTab();
  assert.equal(store.get().activeTpl, 2);
});
