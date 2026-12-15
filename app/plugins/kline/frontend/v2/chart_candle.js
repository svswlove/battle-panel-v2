/**
 * K线 v2 持久化单例 LightweightCharts v5 蜡烛图引擎（纯 ESM，零裸色值，Node 可导入）。
 * 同模板切换标的/翻页严格原地 setData + primitive.update + setMarkers，零拆建、零闪烁。
 */

import { readPalette } from './theme.js?v=0.9.72';
import { createGalaxyTicker, readKlineThemeCaps } from './galaxy_river.js?v=0.9.72';
import { MINUTE_PERIODS } from './store.js?v=0.9.72';
import {
  buildIntradayVolProfile, calcAmvPct, calcBOLL, calcBrick, calcDongnengK,
  calcKDJ, calcMA, calcMACD, calcRSI, calcSupertrend, calcVirtualVolume,
  classifyAmountSeries, lcTime, mergeIntradayVolProfiles, toKLineData, toTs,
} from './indicators_calc.js?v=0.9.72';
import { resolveChipsSnapshot } from './chips_calc.js?v=0.9.72';
import { calcChanlun } from './chanlun_calc.js?v=0.9.72';
import { buildCandleHudIndicators, calcBullBearMetrics, createSubLegend, createTugWidget, reconcileAmvMa, reconcileYellowWhite } from './sub_legend.js?v=0.9.72';
import {
  createAmountBarsPrimitive, createAmvGradientPrimitive, createBgBandsPrimitive, createBollCraftPrimitive, createBrickCraftPrimitive,
  createBsFramePrimitive, createChanlunPrimitive, createDailyChipsCanvas, createDongnengPrimitive,
  createKdjCraftPrimitive, createMacdHistPrimitive, createSmoothLinesPrimitive,
  createStyledCandlesPrimitive, createSupertrendPrimitive, createTrendLinesPrimitive, createXdxrPrimitive,
  drawDailyChips, resolveColor,
} from './primitives.js?v=0.9.72';
import { createHelperLinesPrimitive } from './overlay_lines.js?v=0.9.72';
import { createTianyanSubHandle, resolveTianyanSeries } from './tianyan_calc.js?v=0.9.72';
const PANE_SOLO_MIN = 30; const RM_MIN_PX = 6;
const getLC = () => ((typeof window !== 'undefined' && window.LightweightCharts) ? window.LightweightCharts : null);
const paneGroupKey = (p) => (MINUTE_PERIODS.indexOf(p) >= 0 ? 'm' : (p === 'w' ? 'w' : 'd'));
const safe = (fn) => { try { return fn(); } catch (e) { return undefined; } };
const lineData = (arr, kd) => kd.map((b, i) => { const v = arr ? arr[i] : null; return (v == null || !Number.isFinite(v)) ? { time: b.time } : { time: b.time, value: v }; });
const tightAutoscale = (s) => { safe(() => s.applyOptions({ autoscaleInfoProvider: (o) => { const r = o(); return (!r || !r.priceRange) ? r : { priceRange: r.priceRange, margins: { above: 0, below: 0 } }; } })); return s; };
const lcTimeToDate8 = (sec) => {
  const d = sec == null ? null : new Date(sec * 1000); if (!d || Number.isNaN(d.getTime())) return null;
  const p = (n) => (n < 10 ? '0' + n : String(n)); return '' + d.getUTCFullYear() + p(d.getUTCMonth() + 1) + p(d.getUTCDate());
};
function fmtAmountAxis(v) { const n = Number(v); if (!Number.isFinite(n)) return ''; return Math.abs(n) >= 1e8 ? (n / 1e8).toFixed(2) + '亿' : (Math.abs(n) >= 1e4 ? (n / 1e4).toFixed(0) + '万' : n.toFixed(0)); }
const normCanvasBg = (v) => ((v === 'dots' || v === 'none' || v === 'grid') ? v : 'horz');
const normChartStyle = (v) => ((v === 'vol' || v === 'classic') ? v : 'glass');
const gridOpts = (pal, LC, bg) => {
  const st = LC.LineStyle ? (LC.LineStyle.SparseDotted ?? LC.LineStyle.Dotted ?? 4) : 4; const m = normCanvasBg(bg);
  return { vertLines: m === 'grid' ? { visible: true, color: pal.grid, style: st } : { visible: false }, horzLines: (m === 'horz' || m === 'grid') ? { visible: true, color: pal.grid, style: st } : { visible: false } };
};
const chartOpts = (pal, LC, w, h, canvasBg, timeFmt, tickFmt) => ({
  width: w, height: h, localization: timeFmt ? { locale: 'zh-CN', timeFormatter: timeFmt } : { locale: 'zh-CN' },
  layout: { background: { type: 'solid', color: 'transparent' }, textColor: pal.dim, attributionLogo: false, panes: { separatorColor: pal.grid, separatorHoverColor: pal.line, enableResize: true } },
  grid: gridOpts(pal, LC, canvasBg), rightPriceScale: { borderColor: pal.grid, scaleMargins: { top: 0.11, bottom: 0.08 } },
  timeScale: Object.assign({ borderColor: pal.grid, rightOffset: 4, barSpacing: 8, minBarSpacing: 0.5, timeVisible: false, secondsVisible: false }, tickFmt ? { tickMarkFormatter: tickFmt } : {}),
  crosshair: { mode: LC.CrosshairMode ? LC.CrosshairMode.Normal : 0, vertLine: { color: pal.dim, labelBackgroundColor: pal.tag, labelVisible: false }, horzLine: { color: pal.dim, labelBackgroundColor: pal.tag } },
});
const candleOpts = (pal, hollow, hide) => (hide ? { upColor: 'transparent', downColor: 'transparent', borderVisible: false, borderUpColor: 'transparent', borderDownColor: 'transparent', wickUpColor: 'transparent', wickDownColor: 'transparent', priceLineVisible: false, lastValueVisible: hollow } : { upColor: hollow ? 'transparent' : pal.up, downColor: pal.down, borderVisible: true, borderUpColor: pal.up, borderDownColor: pal.down, wickUpColor: pal.up, wickDownColor: pal.down, priceLineVisible: false, lastValueVisible: hollow });
const lineOpts = (color, width, extra) => Object.assign({ color, lineWidth: width || 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, extra || {}), mainLineOpts = (color, width) => lineOpts(color, width, { autoscaleInfoProvider: () => null });

export function createCandleChart(containerEl, store, dataCache, callbacks) {
  const cb = callbacks || {};
  const doc = (containerEl && containerEl.ownerDocument) || (typeof document !== 'undefined' ? document : null);
  const LC = getLC();
  if (!containerEl || !LC || typeof LC.createChart !== 'function') {
    const noop = () => {};
    return { setData: noop, setBg: noop, setChipDailyData: noop, setTianyanData: noop, resetTugPos: noop, setTrades: noop, setXdxr: noop, setExtraLines: noop, setPreviewLine: noop, clearPreviewLine: noop, setHideCostPill: noop, setHelperHover: noop, hitTestHelper: () => null, setTimeFormatter: noop, setAnchorDate: noop, toggleAlertLine: noop, applyTheme: noop, fitDefaultBars: noop, resetView: noop, resize: noop, getRightAxisWidth: () => 68, getMainPaneHeight: () => 360, getIndicatorsAt: () => null, getLastPrice: () => null, priceAtY: () => null, yOfPrice: () => null, timeAtX: () => null, getLcHandle: () => ({ chart: null, candleSeries: null, bars: [], containerEl }), destroy: noop };
  }

  let pal = readPalette(doc); let destroyed = false; let kd = [];
  let barsByTime = Object.create(null); let idxByTime = Object.create(null); let lastInd = null;
  let curCode = ''; let curPeriod = 'd'; let moreLeft = true; let loadingMore = false; let stitched = false;
  let suppressRangeUntil = 0; let paneRebuildAt = 0; let paneSolo = -1; let paneSoloSaved = null;
  let rawTrades = []; let rawXdxr = [];
  let extraLinesData = []; let previewSpec = null; let hideCostPill = false; const alertOpenMap = Object.create(null);
  let curTimeFmt = typeof cb.timeFormatter === 'function' ? cb.timeFormatter : null;
  let curTickFmt = typeof cb.tickMarkFormatter === 'function' ? cb.tickMarkFormatter : null;
  let lastChipsIdx = undefined; let activeSubKeys = []; let activeRsiCount = 0; let chipsMeta = null; let chipDailyKd = null; let chipDailyMeta = null; let chipCache = null; let tianyanPayload = null; let tianyanLoading = false;
  const volProfileCache = new Map(); const subPool = new Map(); const mainPool = { ma: [], ma2: [], boll: [] };
  const stGet = () => (store && typeof store.get === 'function' ? store.get() : null);
  const settingsOf = () => (stGet() && stGet().settings) || { main: {}, sub: {}, tools: {}, bg: {} };
  const bgStyleOf = () => normCanvasBg(settingsOf().tools?.canvasBg); const chartStyleOf = () => normChartStyle(settingsOf().tools?.chartStyle);

  const w0 = containerEl.clientWidth || 800; const h0 = containerEl.clientHeight || 420;
  let lastW = w0; let lastH = h0;
  const chart = LC.createChart(containerEl, chartOpts(pal, LC, w0, h0, bgStyleOf(), curTimeFmt, curTickFmt));
  const applyCanvasBg = () => { const m = bgStyleOf(); safe(() => chart.applyOptions({ grid: gridOpts(pal, LC, m) })); if (containerEl.dataset) { containerEl.dataset.canvasBg = m; containerEl.dataset.chartStyle = chartStyleOf(); } };
  if (containerEl.dataset) { containerEl.dataset.canvasBg = bgStyleOf(); containerEl.dataset.chartStyle = chartStyleOf(); }
  const sCandle = chart.addSeries(LC.CandlestickSeries, candleOpts(pal, true, chartStyleOf() !== 'classic'), 0);
  const sYellow = chart.addSeries(LC.LineSeries, mainLineOpts(pal.line1, 1), 0); const sWhite = chart.addSeries(LC.LineSeries, mainLineOpts(pal.white, 1), 0);
  const bgPrim = createBgBandsPrimitive({ palette: pal, doc, enabled: false }); const candlePrim = createStyledCandlesPrimitive({ palette: pal, doc, enabled: false }); const bollPrim = createBollCraftPrimitive({ palette: pal, doc, enabled: false });
  const trendPrim = createTrendLinesPrimitive({ palette: pal, doc, enabled: false }); const chanPrim = createChanlunPrimitive({ palette: pal, doc, enabled: false });
  const stPrim = createSupertrendPrimitive({ palette: pal, doc, enabled: false }); const dnPrim = createDongnengPrimitive({ palette: pal, doc, enabled: false });
  const xdxrPrim = createXdxrPrimitive({ palette: pal, doc, enabled: true }); const bsPrim = createBsFramePrimitive({ palette: pal, doc, enabled: true });
  const helperPrim = createHelperLinesPrimitive({ palette: pal, doc });
  [bgPrim, bollPrim, candlePrim, trendPrim, chanPrim, stPrim, dnPrim, xdxrPrim, bsPrim, helperPrim].forEach((pr) => safe(() => sCandle.attachPrimitive(pr)));
  const galaxyTicker = createGalaxyTicker(doc, containerEl, (ph) => trendPrim.setPhase(ph));
  const chipsCanvas = createDailyChipsCanvas(containerEl);
  const subLeg = createSubLegend(containerEl); const tugW = createTugWidget(containerEl); let lastVirt = null; let lastHoverIdx = null;
  let anchorDate8 = null; const anchorEl = doc ? Object.assign(doc.createElement('div'), { className: 'klv2-anchor-line' }) : null;
  if (anchorEl) containerEl.appendChild(anchorEl);
  function positionAnchor() {
    if (!anchorEl) return;
    const bar = (anchorDate8 && kd.length) ? kd.find((b) => String(b.t8 || '').replace(/\D/g, '').slice(0, 8) === anchorDate8) : null;
    const x = bar ? safe(() => chart.timeScale().timeToCoordinate(bar.time)) : null;
    if (x == null || x < 0 || x > (containerEl.clientWidth || 0)) { anchorEl.style.display = 'none'; return; }
    anchorEl.style.left = Math.round(x) + 'px'; anchorEl.style.display = 'block';
  }

  const addSub = (type, opts, pi) => tightAutoscale(chart.addSeries(type, opts, pi));
  const mkMarkers = (s) => (typeof LC.createSeriesMarkers === 'function' ? safe(() => LC.createSeriesMarkers(s, [])) : null);
  const indexBars = (arr) => { kd = arr; barsByTime = Object.create(null); idxByTime = Object.create(null); kd.forEach((b, i) => { barsByTime[b.time] = b; idxByTime[b.time] = i; }); };

  function paneHeightsNow() { const hs = safe(() => chart.panes().map((p) => (p.getHeight ? Number(p.getHeight()) : 0) || 0)); return (!hs || !hs.length || hs.some((x) => !(x > 0))) ? null : hs; }
  function paneHit(clientY) {
    const hs = paneHeightsNow(); if (!hs) return { idx: -1, nearSep: false };
    const y = clientY - containerEl.getBoundingClientRect().top; let acc = 0; let idx = -1; let nearSep = false;
    for (let i = 0; i < hs.length; i += 1) { if (y >= acc && y < acc + hs[i]) idx = i; acc += hs[i]; if (i < hs.length - 1 && Math.abs(y - acc) <= 8) nearSep = true; }
    return { idx, nearSep };
  }
  function applyPaneRatios() {
    const arr = settingsOf().tools && settingsOf().tools.paneRatios && settingsOf().tools.paneRatios[paneGroupKey(curPeriod)];
    if (!Array.isArray(arr) || !arr.length) return;
    safe(() => {
      const panes = chart.panes(); const sum = arr.reduce((a, b) => a + (b > 0 ? b : 0), 0); if (!panes.length || !(sum > 0)) return;
      const norm = arr.map((x) => (x > 0 ? x : 0) / sum).slice(0, panes.length);
      while (norm.length < panes.length) norm.push(norm[norm.length - 1] || (1 / panes.length));
      const s2 = norm.reduce((a, b) => a + b, 0); if (s2 > 0) norm.forEach((v, i) => safe(() => panes[i].setStretchFactor(v / s2)));
    });
  }
  let applyRaf = 0; let chipsRaf = 0; let chipsTimer = 0; let roRaf = 0;
  const raf = (fn) => (typeof requestAnimationFrame === 'function' ? requestAnimationFrame(fn) : setTimeout(fn, 16));
  const cancelRaf = (id) => { if (id) (typeof cancelAnimationFrame === 'function' ? cancelAnimationFrame(id) : clearTimeout(id)); };
  const queueChipsRedraw = (idx) => { if (destroyed || !chipsCanvas) return; cancelRaf(chipsRaf); chipsRaf = raf(() => { chipsRaf = 0; if (!destroyed) redrawDailyChips(idx === undefined ? lastChipsIdx : idx, true); }); };
  const settleChipsRedraw = (idx) => { if (destroyed || !chipsCanvas) return; queueChipsRedraw(idx); clearTimeout(chipsTimer); chipsTimer = setTimeout(() => { chipsTimer = 0; if (!destroyed) redrawDailyChips(idx === undefined ? lastChipsIdx : idx, true); }, 60); };
  const syncSubLeg = (idx) => {
    if (idx !== undefined) lastHoverIdx = idx;
    subLeg.update({ panes: paneHeightsNow(), keys: activeSubKeys, solo: paneSolo, kd, ind: lastInd, idx: lastHoverIdx, virt: lastVirt, chartStyle: chartStyleOf() });
    const bgCfg = settingsOf().bg || {}; const showTug = !!(bgCfg.on && bgCfg.tug !== false && lastInd?.bullBear?.tug?.length && paneSolo < 0);
    const ti = (lastHoverIdx == null || lastHoverIdx < 0 || lastHoverIdx >= kd.length) ? (kd.length - 1) : lastHoverIdx;
    tugW.update(showTug ? lastInd.bullBear.tug[ti] : null, showTug);
    if (!bgCfg.on || bgCfg.anchors === false || paneSolo >= 0) tugW.setTip(null);
  };
  const schedulePaneRatios = () => { applyPaneRatios(); cancelRaf(applyRaf); applyRaf = raf(() => { applyRaf = 0; if (!destroyed && paneSolo < 0) { applyPaneRatios(); queueChipsRedraw(); syncSubLeg(); } }); };
  function togglePaneSolo(pi) {
    const panes = chart.panes(); if (pi <= 0 || !panes.length || pi >= panes.length) return false;
    const setVis = (i, on) => safe(() => (panes[i].getSeries() || []).forEach((s) => s.applyOptions({ visible: !!on })));
    if (paneSolo === pi) {
      const saved = paneSoloSaved; paneSolo = -1; paneSoloSaved = null;
      for (let j = 1; j < panes.length; j += 1) setVis(j, true);
      if (saved && saved.length === panes.length) saved.forEach((h, i) => safe(() => panes[i].setStretchFactor(Math.max(1, h)))); else applyPaneRatios();
      settleChipsRedraw(); raf(() => { if (!destroyed) syncSubLeg(); }); return true;
    }
    const hs = paneHeightsNow(); if (!hs || hs.length !== panes.length) return false;
    const targetH = Math.max(PANE_SOLO_MIN, hs.reduce((a, b) => a + b, 0) - hs[0] - PANE_SOLO_MIN * Math.max(0, panes.length - 2));
    paneSoloSaved = hs.slice(); paneSolo = pi;
    for (let k = 0; k < panes.length; k += 1) { safe(() => panes[k].setStretchFactor(k === 0 ? hs[0] : (k === pi ? targetH : PANE_SOLO_MIN))); if (k > 0 && k !== pi) setVis(k, false); }
    settleChipsRedraw(); raf(() => { if (!destroyed) syncSubLeg(); }); return true;
  }
  function syncLinePool(poolKey, specs) {
    const arr = mainPool[poolKey];
    if (arr.length === specs.length) { specs.forEach((sp, i) => { arr[i].applyOptions({ color: sp.color, lineWidth: sp.width || 1, visible: true }); arr[i].setData(lineData(sp.values, kd)); }); return; }
    while (arr.length) safe(() => chart.removeSeries(arr.pop()));
    specs.forEach((sp) => { const s = chart.addSeries(LC.LineSeries, mainLineOpts(sp.color, sp.width || 1), 0); s.setData(lineData(sp.values, kd)); arr.push(s); });
  }

  function computeIndicators() {
    const cfg = settingsOf(); const main = cfg.main || {}; const sub = cfg.sub || {};
    const yw = reconcileYellowWhite(kd, stitched);
    const mapMa = (m) => ((m && m.enabled) ? (m.lines || []).filter((l) => l.visible !== false).map((l) => ({
      label: l.label, color: resolveColor(l.color, pal, doc), width: l.width || 1, values: calcMA(kd, l.period),
    })) : []);
    const rsiLines = (sub.rsi && sub.rsi.enabled) ? (sub.rsi.lines || []).filter((l) => l.visible !== false) : [];
    return {
      yellow: yw.yellow, white: yw.white, amvMa: reconcileAmvMa(kd),
      ma: mapMa(main.ma), ma2: mapMa(main.ma2),
      boll: (main.boll && main.boll.enabled) ? calcBOLL(kd, main.boll.period, main.boll.multiplier) : null,
      supertrend: (main.supertrend && main.supertrend.enabled) ? calcSupertrend(kd, main.supertrend) : null,
      chanlun: (main.chanlun && main.chanlun.enabled) ? calcChanlun(kd, main.chanlun) : null,
      dn: (cfg.tools && cfg.tools.dn) ? calcDongnengK(kd) : null,
      bullBear: cfg.bg?.on ? calcBullBearMetrics(kd, yw.yellow, yw.white, { chipsMeta, tools: cfg.tools }) : null,
      amountMA10: calcMA(kd, 10, 'amount'), amountMA20: calcMA(kd, 20, 'amount'),
      kdj: calcKDJ(kd, sub.kdjP), brick: calcBrick(kd), macd: calcMACD(kd, sub.macdP),
      amvPct: calcAmvPct(kd), rsiLines, rsi: rsiLines.length ? calcRSI(kd, rsiLines.map((l) => l.period)) : [],
      tianyan: resolveTianyanSeries(kd, tianyanPayload, { code: curCode, period: curPeriod, mode: sub.tianyanP?.mode, periodN: sub.tianyanP?.period, l2Loading: tianyanLoading }),
    };
  }

  function updateMainIndicators(ind) {
    const cfg = settingsOf(); const main = cfg.main || {}; const dt = main.defaultTrend || {}; const dtL = dt.lines || [];
    const cs = chartStyleOf(); const fancy = cs !== 'classic';
    const showY = dt.enabled !== false && (!dtL[0] || dtL[0].visible !== false); const showW = dt.enabled !== false && (!dtL[1] || dtL[1].visible !== false);
    safe(() => sCandle.applyOptions(candleOpts(pal, true, fancy)));
    sYellow.applyOptions({ color: fancy ? 'transparent' : pal.line1, visible: showY }); sWhite.applyOptions({ color: fancy ? 'transparent' : pal.white, visible: showW });
    sYellow.setData(lineData(ind.yellow, kd)); sWhite.setData(lineData(ind.white, kd));
    const poolOf = (arr) => (fancy ? arr.map((sp) => Object.assign({}, sp, { color: 'transparent' })) : arr);
    syncLinePool('ma', poolOf(ind.ma)); syncLinePool('ma2', poolOf(ind.ma2));
    const bc = (main.boll && main.boll.colors) || {}; const bw = (main.boll && main.boll.widths) || {};
    const bUpC = resolveColor(bc.upper || pal.cyan, pal, doc); const bMidC = resolveColor(bc.middle || pal.dim, pal, doc); const bDnC = resolveColor(bc.lower || pal.cyan, pal, doc);
    syncLinePool('boll', poolOf(ind.boll ? [{ color: bUpC, width: bw.upper || 1, values: ind.boll.up }, { color: bMidC, width: bw.middle || 1, values: ind.boll.mid }, { color: bDnC, width: bw.lower || 1, values: ind.boll.dn }] : []));
    bollPrim.update({ enabled: !!(fancy && ind.boll), palette: pal, bars: kd, boll: ind.boll, cUp: bUpC, cMid: bMidC, cDn: bDnC });
    const times = kd.map((b) => b.time);
    stPrim.update(ind.supertrend ? { enabled: true, style: cs, palette: pal, bars: kd, times, segments: ind.supertrend.segments, dots: ind.supertrend.dots.map((d) => ({ i: d.i, time: times[d.i], price: d.price, dir: d.dir })), alpha: main.supertrend.alpha } : { enabled: false, segments: [], dots: [] });
    const chCfg = main.chanlun || {};
    chanPrim.update(ind.chanlun ? { enabled: true, style: cs, palette: pal, times, pens: ind.chanlun.pens, segs: ind.chanlun.segs, showPens: chCfg.showPens !== false, showSegs: chCfg.showSegs !== false, boxes: ind.chanlun.boxes, bands: ind.chanlun.bands, merges: ind.chanlun.merges, mergeWidth: chCfg.mergeWidth || 14, fractals: ind.chanlun.fractals, bspSeg: ind.chanlun.bspSeg, bspPen: ind.chanlun.bspPen } : { enabled: false, pens: [], segs: [], boxes: [], bands: [], merges: [], fractals: [], bspSeg: [], bspPen: [] });
    dnPrim.update({ enabled: !!ind.dn, style: cs, palette: pal, bars: kd, sig: ind.dn ? ind.dn.sig : [] });
    const bgCfg = cfg.bg || {}; bgPrim.update({ enabled: !!bgCfg.on, showAnchors: bgCfg.anchors !== false, palette: pal, bars: kd, climaxes: ind.bullBear?.climaxes });
    candlePrim.update({ enabled: fancy, style: cs, palette: pal, bars: kd });
    trendPrim.update({ enabled: fancy, style: cs, palette: pal, bars: kd, yellow: ind.yellow, white: ind.white, showYellow: showY, showWhite: showW, maLines: ind.ma.concat(ind.ma2), galaxyCaps: readKlineThemeCaps(doc) });
    galaxyTicker.sync();
  }

  function ensureVolProfile() {
    if (!dataCache || typeof dataCache.getIntradayMulti !== 'function' || curPeriod !== 'd' || !curCode || (stGet() && stGet().isTi) || volProfileCache.has(curCode)) return;
    volProfileCache.set(curCode, null);
    const codeAt = curCode;
    dataCache.getIntradayMulti(codeAt, 4, { scope: 'vol_profile' }).then((m) => {
      if (destroyed || !m || !Array.isArray(m.days)) return;
      const prof = mergeIntradayVolProfiles(m.days.slice(0, -1).map((d) => buildIntradayVolProfile({ points: d.points, session: m.session })));
      if (!prof) return;
      volProfileCache.set(codeAt, prof);
      if (curCode === codeAt && curPeriod === 'd' && subPool.has('amount') && lastInd) subPool.get('amount').update(lastInd);
    }).catch(() => {});
  }

  const DEFAULT_SUB_ORDER = ['amount', 'amv', 'kdj', 'brick', 'macd', 'rsi', 'tianyan'];
  function wantSubList(ind) {
    const sub = settingsOf().sub || {};
    const order = Array.isArray(sub.paneOrder) ? sub.paneOrder : DEFAULT_SUB_ORDER;
    return order.filter((k) => {
      if (DEFAULT_SUB_ORDER.indexOf(k) < 0) return false;
      if (k === 'rsi') return !!(sub.rsi && sub.rsi.enabled && ind.rsiLines.length);
      if (!sub[k]) return false;
      if (k === 'amv') return curPeriod === 'd' && kd.some((b) => b.amv != null);
      return true;
    });
  }

  const attachP = (s, pr, arr) => { safe(() => s.attachPrimitive(pr)); arr.push(pr); return pr; };
  function createSubHandle(key, pi, ind) {
    const off = { priceScaleId: 'right', priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    const rOpt = { priceScaleId: 'right' }; const dashed = LC.LineStyle ? LC.LineStyle.Dashed : 2;
    const series = []; const prims = []; let markersApi = null; let update = () => {};
    if (key === 'amount') {
      const hs = addSub(LC.HistogramSeries, Object.assign({ base: 0, priceFormat: { type: 'custom', formatter: fmtAmountAxis } }, off), pi);
      const m10 = addSub(LC.LineSeries, lineOpts(pal.line2, 1, rOpt), pi); const m20 = addSub(LC.LineSeries, lineOpts(pal.mfOrange, 1, rOpt), pi);
      const pr = attachP(hs, createAmountBarsPrimitive({ palette: pal, doc }), prims); const mPr = attachP(hs, createSmoothLinesPrimitive({ palette: pal, doc }), prims);
      series.push(hs, m10, m20);
      update = (d) => {
        const cs = chartStyleOf(); const fancy = cs !== 'classic';
        hs.setData(kd.map((b) => ({ time: b.time, value: b.amount == null ? 0 : b.amount, color: 'transparent' })));
        m10.applyOptions({ color: fancy ? 'transparent' : pal.line2 }); m20.applyOptions({ color: fancy ? 'transparent' : pal.mfOrange });
        m10.setData(lineData(d.amountMA10, kd)); m20.setData(lineData(d.amountMA20, kd));
        const virt = calcVirtualVolume(kd, { period: curPeriod, profile: volProfileCache.get(curCode) || null }); lastVirt = virt;
        if (virt && !volProfileCache.has(curCode)) ensureVolProfile();
        pr.update({ palette: pal, style: cs, code: curCode, bars: kd, classified: classifyAmountSeries(kd, curCode), virt });
        mPr.update({ enabled: fancy, palette: pal, bars: kd, lines: [{ values: d.amountMA10, color: pal.line2, alpha: 0.76, width: 1.2 }, { values: d.amountMA20, color: pal.mfOrange, alpha: 0.72, width: 1.15 }] }); syncSubLeg();
      };
    } else if (key === 'amv') {
      const sB = addSub(LC.LineSeries, lineOpts('transparent', 2, rOpt), pi);
      const sM = addSub(LC.LineSeries, lineOpts(pal.warn, 1, Object.assign({ lineStyle: dashed }, rOpt)), pi); const sW = addSub(LC.LineSeries, lineOpts(pal.white, 1, rOpt), pi);
      const pr = attachP(sB, createAmvGradientPrimitive({ palette: pal, doc }), prims); series.push(sB, sM, sW);
      update = (d) => {
        const cs = chartStyleOf(); const fancy = cs !== 'classic'; const ac = (settingsOf().sub && settingsOf().sub.amvC) || {};
        const cM = resolveColor(ac.ma || pal.warn, pal, doc); const cW = resolveColor(ac.white || pal.white, pal, doc);
        sM.applyOptions({ color: fancy ? 'transparent' : cM }); sW.applyOptions({ color: fancy ? 'transparent' : cW });
        sB.setData(lineData(kd.map((b) => b.amv), kd)); sM.setData(lineData(d.amvMa, kd)); sW.setData(lineData(kd.map((b) => b.amvWhite), kd));
        pr.update({ palette: pal, style: cs, times: kd.map((b) => b.time), amv: kd.map((b) => b.amv), ma10: d.amvMa, white: kd.map((b) => b.amvWhite), pct: d.amvPct.smoothed, cUp: pal.up, cDown: pal.down, cMa: cM, cWhite: cW });
      };
    } else if (key === 'kdj') {
      const sJ = addSub(LC.LineSeries, lineOpts(pal.signalMain, 2, Object.assign({ priceFormat: { type: 'custom', formatter: (v) => Number(v).toFixed(0) } }, rOpt)), pi);
      const sS = addSub(LC.LineSeries, lineOpts(pal.cyan, 1, rOpt), pi); const sL = addSub(LC.LineSeries, lineOpts(pal.warn, 1, rOpt), pi);
      const refLines = [85, 30, 13].map((lv) => safe(() => sJ.createPriceLine({ price: lv, color: pal.dim, lineWidth: 1, lineStyle: dashed, axisLabelVisible: false, title: '' }))).filter(Boolean);
      const kPr = attachP(sJ, createKdjCraftPrimitive({ palette: pal, doc }), prims); markersApi = mkMarkers(sJ); series.push(sJ, sS, sL);
      update = (d) => {
        const cs = chartStyleOf(); const fancy = cs !== 'classic';
        sJ.applyOptions({ color: fancy ? 'transparent' : pal.signalMain }); sS.applyOptions({ color: fancy ? 'transparent' : pal.cyan }); sL.applyOptions({ color: fancy ? 'transparent' : pal.warn });
        refLines.forEach((rl) => safe(() => rl.applyOptions({ lineVisible: !fancy })));
        sJ.setData(lineData(d.kdj.j, kd)); sS.setData(lineData(fancy ? d.kdj.k : d.kdj.stochShort, kd)); sL.setData(lineData(fancy ? d.kdj.d : d.kdj.stochLong, kd));
        kPr.update({ enabled: fancy, style: cs, palette: pal, bars: kd, kdj: d.kdj });
        if (markersApi) markersApi.setMarkers(d.kdj.signals.map((sg) => ({ time: sg.time, position: 'belowBar', color: fancy ? pal.up : pal.cyan, shape: 'square', size: 0, text: sg.label })));
      };
    } else if (key === 'brick') {
      const bs = addSub(LC.CandlestickSeries, candleOpts(pal, false, chartStyleOf() !== 'classic'), pi);
      const bPr = attachP(bs, createBrickCraftPrimitive({ palette: pal, doc }), prims); markersApi = mkMarkers(bs); series.push(bs);
      update = (d) => {
        const cs = chartStyleOf(); const fancy = cs !== 'classic';
        bs.applyOptions(candleOpts(pal, false, fancy)); bs.setData(d.brick.candles);
        bPr.update({ enabled: fancy, style: cs, palette: pal, bars: kd, candles: d.brick.candles });
        if (markersApi) markersApi.setMarkers(d.brick.reversals.map((r) => ({ time: r.time, position: 'aboveBar', color: pal.warn, shape: 'square', size: 0, text: r.label })).concat(d.brick.streaks.map((s) => ({ time: s.time, position: 'aboveBar', color: s.dir === 1 ? pal.up : pal.down, shape: 'square', size: 0, text: s.label }))).sort((a, b) => a.time - b.time));
      };
    } else if (key === 'macd') {
      const hs = addSub(LC.HistogramSeries, Object.assign({ base: 0 }, off), pi);
      const sDif = addSub(LC.LineSeries, lineOpts(pal.accent, 1, rOpt), pi); const sDea = addSub(LC.LineSeries, lineOpts(pal.warn, 1, rOpt), pi);
      const pr = attachP(hs, createMacdHistPrimitive({ palette: pal, doc }), prims); markersApi = mkMarkers(hs); series.push(hs, sDif, sDea);
      update = (d) => {
        const cs = chartStyleOf(); const fancy = cs !== 'classic';
        hs.setData(kd.map((b, i) => ({ time: b.time, value: d.macd.hist[i] == null ? 0 : d.macd.hist[i], color: 'transparent' })));
        sDif.applyOptions({ color: fancy ? 'transparent' : pal.accent }); sDea.applyOptions({ color: fancy ? 'transparent' : pal.warn });
        sDif.setData(lineData(d.macd.dif, kd)); sDea.setData(lineData(d.macd.dea, kd));
        pr.update({ palette: pal, style: cs, bars: kd, times: kd.map((b) => b.time), hist: d.macd.hist, dif: d.macd.dif, dea: d.macd.dea });
        if (markersApi) markersApi.setMarkers(d.macd.signals.map((sg) => ({ time: sg.time, position: sg.dir === 1 ? 'belowBar' : 'aboveBar', color: sg.dir === 1 ? pal.up : pal.down, shape: 'square', size: 0, text: sg.label })));
      };
    } else if (key === 'rsi') {
      (ind.rsiLines || []).forEach((l) => series.push(addSub(LC.LineSeries, lineOpts(resolveColor(l.color, pal, doc), 1, rOpt), pi)));
      const rPr = series[0] ? attachP(series[0], createSmoothLinesPrimitive({ palette: pal, doc }), prims) : null;
      update = (d) => {
        const fancy = chartStyleOf() !== 'classic';
        (d.rsiLines || []).forEach((l, i) => { if (series[i]) { series[i].applyOptions({ color: fancy ? 'transparent' : resolveColor(l.color, pal, doc) }); series[i].setData(lineData(d.rsi[i], kd)); } });
        if (rPr) rPr.update({ enabled: fancy, palette: pal, bars: kd, bands: [30, 70], lines: (d.rsiLines || []).map((l, i) => ({ values: d.rsi[i], color: resolveColor(l.color, pal, doc), alpha: 0.76, width: 1.25, orb: true })) });
      };
    } else if (key === 'tianyan') { const h = createTianyanSubHandle({ LC, addSub, lineOpts, attachP, getPal: () => pal, doc, getStyle: chartStyleOf, getKd: () => kd, pi }); series.push(...h.series); prims.push(...h.prims); update = h.update; }
    safe(() => chart.priceScale('right', pi).applyOptions({ autoScale: true, scaleMargins: key === 'amount' ? { top: 0.08, bottom: 0.06 } : { top: 0.14, bottom: 0.14 } }));
    return { key, paneIndex: pi, series, prims, markersApi, update };
  }

  function clearSubs() {
    paneSolo = -1; paneSoloSaved = null;
    subPool.forEach((h) => { if (h.markersApi) safe(() => h.markersApi.setMarkers([])); h.series.forEach((s) => safe(() => chart.removeSeries(s))); });
    subPool.clear(); activeSubKeys = []; activeRsiCount = 0;
    safe(() => { const ps = chart.panes(); for (let i = ps.length - 1; i >= 1; i -= 1) chart.removePane(i); });
  }
  function syncSubs(ind) {
    if (!kd.length) { clearSubs(); return; }
    const want = wantSubList(ind); const rsiCnt = want.indexOf('rsi') >= 0 ? ind.rsiLines.length : 0;
    if (want.length === activeSubKeys.length && want.every((k, i) => k === activeSubKeys[i]) && rsiCnt === activeRsiCount) { activeSubKeys.forEach((k) => { const h = subPool.get(k); if (h) h.update(ind); }); return; }
    clearSubs(); activeSubKeys = want.slice(); activeRsiCount = rsiCnt;
    want.forEach((k, idx) => { const h = createSubHandle(k, idx + 1, ind); subPool.set(k, h); h.update(ind); });
    paneRebuildAt = Date.now(); schedulePaneRatios();
  }

  function redrawDailyChips(idx, force) {
    if (!chipsCanvas) return;
    const tools = settingsOf().tools || {}; const st = stGet() || {};
    if (!tools.chips || (curPeriod !== 'd' && curPeriod !== 'w') || st.isTi || st.isIndex || st.isMarketIndex || !kd.length) { chipsCanvas.style.display = 'none'; lastChipsIdx = undefined; chipCache = null; return; }
    const key = Math.max(0, Math.min(kd.length - 1, idx == null ? kd.length - 1 : idx));
    if (!force && key === lastChipsIdx) return;
    lastChipsIdx = key;
    const vr = safe(() => chart.timeScale().getVisibleLogicalRange());
    const snap = resolveChipsSnapshot({ kd, chipsMeta, dailyKd: chipDailyKd, dailyMeta: chipDailyMeta, key, period: curPeriod, isEtf: !!st.isEtf, vr, tools, cache: chipCache });
    if (!snap || !snap.chips) { chipsCanvas.style.display = 'none'; return; }
    chipCache = snap;
    const hs = paneHeightsNow(); const psW = safe(() => Math.max(0, ...chart.panes().map((_, i) => { const ps = chart.priceScale('right', i); return (ps && typeof ps.width === 'function') ? (Number(ps.width()) || 0) : 0; }))) || 0;
    drawDailyChips(chipsCanvas, snap.chips, kd[key] && kd[key].close, (p) => sCandle.priceToCoordinate(p), pal, { paneH: hs && hs[0] > 0 ? hs[0] : 0, priceScaleW: psW, style: chartStyleOf(), ghostChips: snap.ghostChips });
  }
  function refreshTradesPrim() {
    const on = (settingsOf().tools || {}).bs !== false; const markers = [];
    if (on && kd.length && rawTrades.length) {
      const byDay = Object.create(null);
      kd.forEach((b) => { const d8 = String(b.t8 || '').replace(/\D/g, '').slice(0, 8); if (d8) byDay[d8] = b.time; });
      rawTrades.forEach((tr) => {
        const tm = byDay[String(tr.date || tr.t || '').replace(/\D/g, '').slice(0, 8)];
        if (tm != null) markers.push({ time: tm, side: tr.side, mode: tr.mode || 'paper', text: String(tr.side || '').toUpperCase() === 'BUY' ? 'B' : 'S' });
      });
    }
    bsPrim.update({ enabled: on, palette: pal, markers, barsByTime });
  }
  function refreshXdxrPrim() {
    const on = (settingsOf().tools || {}).adjust !== false;
    const evs = on ? rawXdxr.map((e) => { const ts = e.time != null ? e.time : lcTime(toTs(e.date)); return ts == null ? null : Object.assign({ time: ts }, e); }).filter(Boolean) : [];
    xdxrPrim.update({ enabled: on, palette: pal, events: evs });
  }
  function fitDefaultBars(count) {
    if (!kd.length) return;
    const vis = Math.max(5, Math.min(2000, Number(count) || (stGet() && stGet().visibleBars) || 60));
    suppressRangeUntil = Date.now() + 350;
    safe(() => chart.timeScale().setVisibleLogicalRange({ from: Math.max(-2, kd.length - vis), to: kd.length + 3 }));
  }
  function renderAll(opts) {
    const o = opts || {};
    const cw = containerEl.clientWidth || 0, ch = containerEl.clientHeight || 0;
    if (cw > 0 && ch > 0 && (Math.abs(cw - lastW) > 1 || Math.abs(ch - lastH) > 1)) applySize(true);
    sCandle.setData(kd.map((b) => ({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close })));
    safe(() => chart.timeScale().applyOptions({ timeVisible: MINUTE_PERIODS.indexOf(curPeriod) >= 0, secondsVisible: false }));
    lastInd = computeIndicators(); updateMainIndicators(lastInd); syncSubs(lastInd);
    refreshTradesPrim(); refreshXdxrPrim(); syncHelperPrim();
    if (!o.preserveRange && !o.soft) fitDefaultBars();
    lastChipsIdx = undefined; queueChipsRedraw(null); positionAnchor(); syncSubLeg(null);
    raf(() => { if (!destroyed) { syncSubLeg(); cb.onViewportChange?.(); } });
  }

  function setData(payload, opts) {
    if (destroyed) return;
    const o = opts || {};
    const nextCode = String(o.code != null ? o.code : ((payload && payload.code) || (stGet() && stGet().code) || curCode)); if (nextCode !== curCode) { tianyanPayload = null; tianyanLoading = false; } curCode = nextCode;
    curPeriod = String(o.period != null ? o.period : ((payload && payload.period) || (stGet() && stGet().period) || curPeriod));
    const raw = Array.isArray(payload) ? payload : ((payload && Array.isArray(payload.bars)) ? payload.bars : []);
    const mf = (payload && !Array.isArray(payload)) ? payload.mf : null;
    const parsed = (raw.length && raw[0] && raw[0].time != null && raw[0].timestamp != null) ? raw.slice() : toKLineData(raw, mf);
    if (o.appendOlder) {
      if (o.failed || !kd.length) { loadingMore = false; return; }
      const vr = chart.timeScale().getVisibleLogicalRange(); const seen = new Set(kd.map((b) => b.time)); const add = parsed.filter((b) => !seen.has(b.time));
      loadingMore = false; moreLeft = (o.hasMore !== undefined ? !!o.hasMore : (payload && payload.has_more !== false)) && add.length > 0;
      if (!add.length) return;
      stitched = true; indexBars(add.concat(kd).sort((a, b) => a.time - b.time)); suppressRangeUntil = Date.now() + 450; renderAll({ preserveRange: true });
      if (vr && Number.isFinite(vr.from) && Number.isFinite(vr.to)) {
        const nf = vr.from + add.length; safe(() => chart.timeScale().setVisibleLogicalRange({ from: nf, to: vr.to + add.length }));
        if (moreLeft && nf < Math.max(120, Math.floor(Math.max(10, vr.to - vr.from) * 2)) && typeof cb.onNeedMoreLeft === 'function') {
          const oldest = String(kd[0].t8 || '').replace(/\D/g, '').slice(0, 8); if (oldest.length === 8) { loadingMore = true; cb.onNeedMoreLeft(oldest); }
        }
      }
      return;
    }
    stitched = false; chipsMeta = (payload && !Array.isArray(payload) && payload.chips_meta) || null; chipCache = null; indexBars(parsed);
    moreLeft = o.hasMore !== undefined ? !!o.hasMore : (payload && payload.has_more !== false);
    loadingMore = false; renderAll(o);
  }

  function syncHelperPrim() {
    const filtered = extraLinesData.map((it) => {
      const isAlert = it.kind === 'alert' && it.dp_id;
      const vis = isAlert ? (it.visible !== undefined ? !!it.visible : alertOpenMap[String(it.dp_id)] !== false) : (it.visible !== false);
      return Object.assign({}, it, { visible: vis });
    });
    helperPrim.update({
      lines: filtered, preview: previewSpec, hideCostPill,
      lastPrice: kd.length ? kd[kd.length - 1].close : null, palette: pal,
    });
  }
  function setExtraLines(lines) {
    extraLinesData = (Array.isArray(lines) ? lines : []).filter((x) => x && Number.isFinite(Number(x.price)) && Number(x.price) > 0).slice(0, 16);
    syncHelperPrim();
  }
  function setPreviewLine(price, side, label) {
    const p = Number(price); if (!Number.isFinite(p) || p <= 0) { clearPreviewLine(); return; }
    const s = side || 'preview', lb = label || p.toFixed(2);
    if (previewSpec && previewSpec.price === p && previewSpec.side === s && previewSpec.label === lb) return;
    previewSpec = { price: p, side: s, label: lb };
    syncHelperPrim();
  }
  const clearPreviewLine = () => { if (previewSpec) { previewSpec = null; syncHelperPrim(); } };
  const setHideCostPill = (on) => { const n = !!on; if (hideCostPill === n) return; hideCostPill = n; syncHelperPrim(); };
  const setHelperHover = (id) => { helperPrim.setHover(id || null); };
  function setTimeFormatter(fn, tickFn) {
    curTimeFmt = typeof fn === 'function' ? fn : null;
    curTickFmt = typeof tickFn === 'function' ? tickFn : null;
    safe(() => chart.applyOptions({
      localization: curTimeFmt ? { locale: 'zh-CN', timeFormatter: curTimeFmt } : { locale: 'zh-CN', timeFormatter: undefined },
      timeScale: { tickMarkFormatter: curTickFmt || undefined },
    }));
  }
  function applyTheme() {
    pal = readPalette(doc); safe(() => chart.applyOptions(chartOpts(pal, LC, containerEl.clientWidth || w0, containerEl.clientHeight || h0, bgStyleOf(), curTimeFmt, curTickFmt)));
    applyCanvasBg(); safe(() => sCandle.applyOptions(candleOpts(pal, true, chartStyleOf() !== 'classic')));
    [bgPrim, bollPrim, candlePrim, trendPrim, chanPrim, stPrim, dnPrim, xdxrPrim, bsPrim, helperPrim].forEach((pr) => pr.setPalette(pal));
    trendPrim.update({ galaxyCaps: readKlineThemeCaps(doc) }); galaxyTicker.sync();
    if (kd.length && lastInd) { updateMainIndicators(lastInd); subPool.forEach((h) => h.update(lastInd)); lastChipsIdx = undefined; redrawDailyChips(null, true); queueChipsRedraw(); syncSubLeg(); }
    syncHelperPrim();
  }

  const canDragHit = (h) => !!(h && !h.locked && (h.raw?.draggable !== undefined ? h.raw.draggable : h.kind === 'cost'));
  chart.subscribeCrosshairMove((param) => {
    if (destroyed) return;
    const hHit = (param && param.point) ? helperPrim.hitTest(param.point.y, 7, param.point.x) : null;
    if (containerEl.style) containerEl.style.cursor = canDragHit(hHit) ? 'ns-resize' : '';
    helperPrim.setHover(hHit ? hHit.id : null); cb.onHelperLineHover?.(hHit);
    if (!param || param.time == null || !param.point) { redrawDailyChips(null); syncSubLeg(null); tugW.setTip(null); cb.onCrosshair?.(null); return; }
    const idx = idxByTime[param.time]; const bar = barsByTime[param.time]; redrawDailyChips(idx); syncSubLeg(idx);
    const bgCfg = settingsOf().bg || {}, cl = (bgCfg.on && bgCfg.anchors !== false && paneSolo < 0 && lastInd?.bullBear?.tug?.[idx]) ? lastInd.bullBear.tug[idx].climax : null;
    const dotY = (cl && bar) ? (sCandle.priceToCoordinate(cl.dir > 0 ? bar.low : bar.high) + (cl.dir > 0 ? 6.5 : -6.5)) : null;
    tugW.setTip(cl && Number.isFinite(dotY) && Math.abs(param.point.y - dotY) <= 28 ? { x: param.point.x, y: dotY, dir: cl.dir, label: cl.label, meta: cl.meta } : null);
    if (typeof cb.onCrosshair === 'function' && bar) {
      cb.onCrosshair({ time: param.time, idx, bar, prevBar: idx > 0 ? kd[idx - 1] : null, x: param.point.x, y: param.point.y, price: sCandle.coordinateToPrice(param.point.y), indicators: buildCandleHudIndicators(lastInd, idx) });
    }
  });
  chart.subscribeClick((param) => {
    if (destroyed || !param || !param.point) return;
    const hs = paneHeightsNow(); if (hs && hs.length > 1 && param.point.y >= hs[0]) return;
    const hit = xdxrPrim.hitTest(param.point.x, param.point.y); if (hit && typeof cb.onClickXdxr === 'function') cb.onClickXdxr(hit, param.point.x, param.point.y);
  });
  chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
    if (destroyed || !kd.length) return;
    queueChipsRedraw(); positionAnchor(); cb.onViewportChange?.();
    if (Date.now() < suppressRangeUntil || !moreLeft || loadingMore || !range) return;
    const vis = Number.isFinite(range.to) ? Math.max(10, range.to - range.from) : 60;
    if (range.from < Math.max(120, Math.floor(vis * 2)) && typeof cb.onNeedMoreLeft === 'function') {
      const oldest = String(kd[0].t8 || '').replace(/\D/g, '').slice(0, 8);
      if (oldest.length === 8) { loadingMore = true; cb.onNeedMoreLeft(oldest); }
    }
  });

  let rmDown = null; let rmDrag = false; let rmLastWasDrag = false; let rmCommitted = false; let lDown = null;
  const pickPoint = (e) => {
    const r = containerEl.getBoundingClientRect(); const x = e.clientX - r.left; const y = e.clientY - r.top;
    const ts = chart.timeScale(); let t = safe(() => ts.coordinateToTime(x)); let bar = t != null ? barsByTime[t] : null;
    if (!bar && kd.length) {
      const lg = safe(() => ts.coordinateToLogical(x));
      if (lg != null && Number.isFinite(lg)) { const i = Math.max(0, Math.min(kd.length - 1, Math.round(lg))); bar = kd[i]; t = bar ? bar.time : t; }
    }
    return { x, y, clientX: e.clientX, clientY: e.clientY, time: t, idx: t != null ? idxByTime[t] : -1, bar, price: sCandle.coordinateToPrice(y) };
  };
  const d8OfPt = (pt) => (pt && pt.bar && pt.bar.t8 ? String(pt.bar.t8).replace(/\D/g, '').slice(0, 8) : lcTimeToDate8(pt && pt.time));
  const rangeSummary = (a, b) => {
    const i0 = Math.min(Math.max(0, a.idx), Math.max(0, b.idx)); const i1 = Math.max(Math.max(0, a.idx), Math.max(0, b.idx));
    let hi = -Infinity; let lo = Infinity; let vol = 0; let amt = 0;
    for (let i = i0; i <= i1 && i < kd.length; i += 1) { hi = Math.max(hi, kd[i].high); lo = Math.min(lo, kd[i].low); vol += kd[i].volume || 0; amt += kd[i].amount || 0; }
    return { start: a, end: b, barsCount: Math.max(1, i1 - i0 + 1), deltaPrice: (a.price != null && b.price != null) ? (b.price - a.price) : null, pctChange: (a.price > 0 && b.price != null) ? ((b.price / a.price - 1) * 100) : null, high: Number.isFinite(hi) ? hi : null, low: Number.isFinite(lo) ? lo : null, totalVol: vol, totalAmt: amt };
  };
  const isUiTarget = (t) => !!(t && t.closest && t.closest('.klv2-hud, .klv2-labels, .klv2-tug-widget, .klv2-cost-handle, .klv2-drag-bar, .klv2-drag-strip, .klv2-tpsl-card, button'));
  const onDblClick = (e) => {
    if (destroyed || !containerEl.contains(e.target) || isUiTarget(e.target)) return;
    const pi = paneHit(e.clientY).idx;
    if (pi > 0) { e.preventDefault(); e.stopPropagation(); togglePaneSolo(pi); return; }
    if (pi !== 0 || typeof cb.onDblClickCandle !== 'function' || !kd.length || (typeof cb.isDrawingActive === 'function' && cb.isDrawingActive())) return;
    const d8 = d8OfPt(pickPoint(e)); if (d8) { e.preventDefault(); cb.onDblClickCandle(d8); }
  };
  const onCtxMenu = (e) => { if (isUiTarget(e.target)) return; e.preventDefault(); e.stopPropagation(); if (!rmLastWasDrag && typeof cb.onRightClick === 'function') cb.onRightClick(Object.assign(pickPoint(e), { event: e })); };
  const onPtrDown = (e) => {
    if (e.button === 0) {
      const lineDown = cb.onHelperLinePointerDown || cb.onCostLinePointerDown;
      if (!isUiTarget(e.target) && !(typeof cb.isDrawingActive === 'function' && cb.isDrawingActive()) && paneHit(e.clientY).idx === 0 && typeof lineDown === 'function') {
        const rect = containerEl.getBoundingClientRect(), hHit = helperPrim.hitTest(e.clientY - rect.top, 7, e.clientX - rect.left);
        if (canDragHit(hHit) && lineDown(e, hHit)) { e.preventDefault(); e.stopPropagation(); lDown = null; return; }
      }
      lDown = isUiTarget(e.target) ? null : { x: e.clientX, y: e.clientY }; if (rmCommitted && typeof cb.onRangeDrag === 'function') { rmCommitted = false; cb.onRangeDrag({ phase: 'clear' }); } return;
    }
    if (e.button !== 2 || isUiTarget(e.target)) return;
    e.preventDefault(); rmDown = pickPoint(e); rmDrag = false; safe(() => containerEl.setPointerCapture(e.pointerId));
  };
  const onPtrMove = (e) => {
    if (!rmDown) return;
    const cur = pickPoint(e); if (!rmDrag && Math.abs(cur.x - rmDown.x) + Math.abs(cur.y - rmDown.y) >= RM_MIN_PX) rmDrag = true;
    if (rmDrag && typeof cb.onRangeDrag === 'function') cb.onRangeDrag(Object.assign({ phase: 'move' }, rangeSummary(rmDown, cur)));
  };
  const onPtrUp = (e) => {
    if (e.button === 0 && lDown) {
      const ld = lDown; lDown = null;
      if (Math.hypot(e.clientX - ld.x, e.clientY - ld.y) <= 4 && typeof cb.onClickCandle === 'function' && kd.length && !(typeof cb.isDrawingActive === 'function' && cb.isDrawingActive()) && paneHit(e.clientY).idx === 0) {
        const pt = pickPoint(e); if (!xdxrPrim.hitTest(pt.x, pt.y)) { const d8 = d8OfPt(pt); if (d8) cb.onClickCandle(d8); }
      }
      return;
    }
    if (!rmDown) return;
    const start = rmDown; const wasDrag = rmDrag; rmDown = null; rmDrag = false; rmLastWasDrag = wasDrag;
    safe(() => containerEl.releasePointerCapture(e.pointerId));
    if (wasDrag) { rmCommitted = true; if (typeof cb.onRangeDrag === 'function') cb.onRangeDrag(Object.assign({ phase: 'end' }, rangeSummary(start, pickPoint(e)))); }
    else if (rmCommitted) { rmCommitted = false; if (typeof cb.onRangeDrag === 'function') cb.onRangeDrag({ phase: 'clear' }); }
  };
  [['contextmenu', onCtxMenu], ['pointerdown', onPtrDown], ['pointermove', onPtrMove], ['pointerup', onPtrUp]].forEach(([ev, fn]) => containerEl.addEventListener(ev, fn));
  if (doc) doc.addEventListener('dblclick', onDblClick, true); else containerEl.addEventListener('dblclick', onDblClick);

  let sepArmed = false; let sepDownH = null;
  const onDocDown = (e) => { if (!containerEl.contains(e.target) || isUiTarget(e.target)) return; const hit = paneHit(e.clientY); if (paneSolo >= 0 && hit.nearSep) { e.preventDefault(); e.stopPropagation(); sepArmed = false; return; } sepArmed = hit.nearSep; sepDownH = sepArmed ? paneHeightsNow() : null; };
  const onDocUp = () => {
    if (!sepArmed) return;
    sepArmed = false; const prev = sepDownH; sepDownH = null;
    if (paneSolo >= 0 || Date.now() - paneRebuildAt < 600) return;
    const key = paneGroupKey(curPeriod); const h1 = paneHeightsNow();
    if (!h1 || (prev && prev.length === h1.length && !h1.some((v, i) => Math.abs(v - prev[i]) > 1))) return;
    settleChipsRedraw(); syncSubLeg();
    setTimeout(() => {
      if (destroyed || paneSolo >= 0) return;
      const h2 = paneHeightsNow(); if (!h2 || h2.length !== h1.length || h2.some((v, i) => Math.abs(v - h1[i]) > 1)) return;
      const sum = h2.reduce((a, b) => a + b, 0);
      if (sum > 0 && store?.applySettings) store.applySettings({ tools: { paneRatios: { [key]: h2.map((x) => Number((x / sum).toFixed(6))) } } });
    }, 120);
  };
  if (doc) { doc.addEventListener('pointerdown', onDocDown, true); doc.addEventListener('pointerup', onDocUp, true); }
  function applySize(silent) {
    if (destroyed) return;
    const rect = typeof containerEl.getBoundingClientRect === 'function' ? containerEl.getBoundingClientRect() : null;
    const w = Math.floor(containerEl.clientWidth || (rect ? rect.width : 0) || 0);
    const h = Math.floor(containerEl.clientHeight || (rect ? rect.height : 0) || 0);
    if (!(w > 0 && h > 0)) return;
    lastW = w; lastH = h;
    safe(() => (typeof chart.resize === 'function' ? chart.resize(w, h) : chart.applyOptions({ width: w, height: h })));
    if (!silent) { queueChipsRedraw(lastChipsIdx); positionAnchor(); syncSubLeg(); tugW.reposition(); cb.onViewportChange?.(); }
  }
  function getRightAxisWidth() {
    const pw = safe(() => chart.priceScale('right', 0).width());
    if (Number.isFinite(pw) && pw > 24) return Math.ceil(pw);
    const cw = containerEl.clientWidth || 0, tw = safe(() => chart.timeScale().width());
    if (cw > 0 && Number.isFinite(tw) && cw - tw > 24 && cw - tw < 160) return Math.ceil(cw - tw);
    return 68;
  }
  const ro = (typeof ResizeObserver === 'function') ? new ResizeObserver(() => { if (destroyed || roRaf) return; roRaf = raf(() => { roRaf = 0; applySize(false); }); }) : null;
  if (ro) ro.observe(containerEl);
  const unsubStore = (store && typeof store.on === 'function') ? store.on('settings', () => { if (destroyed) return; applyCanvasBg(); if (kd.length) renderAll({ preserveRange: true }); }) : () => {};

  return {
    setData, setExtraLines, setPreviewLine, clearPreviewLine, setHideCostPill, setHelperHover, setTimeFormatter, applyTheme, fitDefaultBars,
    resize: () => applySize(false), getRightAxisWidth, getMainPaneHeight: () => { const hs = paneHeightsNow(); return (hs && hs[0] > 24) ? hs[0] : (containerEl.clientHeight || 360); },
    setBg() {}, resetTugPos: () => tugW.resetPos(),
    setChipDailyData(code, payload) { if (code !== curCode) return; chipDailyKd = (payload && Array.isArray(payload.bars)) ? toKLineData(payload.bars, null) : null; chipDailyMeta = (payload && payload.chips_meta) || null; chipCache = null; queueChipsRedraw(); }, setTianyanData(code, payload, loading) { if (code !== curCode) return; tianyanPayload = payload || null; tianyanLoading = !!loading; if (kd.length && lastInd) { const s = settingsOf().sub || {}; lastInd.tianyan = resolveTianyanSeries(kd, tianyanPayload, { code: curCode, period: curPeriod, mode: s.tianyanP?.mode, periodN: s.tianyanP?.period, l2Loading: tianyanLoading }); subPool.get('tianyan')?.update(lastInd); syncSubLeg(); } },
    setTrades(trades) { rawTrades = Array.isArray(trades) ? trades : ((trades && Array.isArray(trades.points)) ? trades.points : []); refreshTradesPrim(); },
    setXdxr(events) { rawXdxr = Array.isArray(events) ? events : ((events && Array.isArray(events.events)) ? events.events : []); refreshXdxrPrim(); },
    setAnchorDate(d8) { anchorDate8 = d8 ? String(d8).replace(/\D/g, '').slice(0, 8) : null; positionAnchor(); },
    toggleAlertLine(dpId, force) { if (!dpId) return; const k = String(dpId); alertOpenMap[k] = typeof force === 'boolean' ? force : (alertOpenMap[k] === false); syncHelperPrim(); },
    resetView() { fitDefaultBars(); }, getIndicatorsAt: (idx) => buildCandleHudIndicators(lastInd, idx), getLastPrice: () => (kd.length ? kd[kd.length - 1].close : null), priceAtY: (y) => (sCandle ? sCandle.coordinateToPrice(y) : null),
    yOfPrice: (p) => (sCandle ? sCandle.priceToCoordinate(p) : null), timeAtX: (x) => (chart ? chart.timeScale().coordinateToTime(x) : null),
    hitTestHelper: (y, x) => helperPrim.hitTest(y, 8, x),
    getLcHandle: () => ({ chart, candleSeries: sCandle, bars: kd, containerEl }),
    destroy() {
      if (destroyed) return;
      destroyed = true; galaxyTicker.destroy(); cancelRaf(applyRaf); cancelRaf(chipsRaf); cancelRaf(roRaf); clearTimeout(chipsTimer); unsubStore();
      if (ro) safe(() => ro.disconnect());
      [['contextmenu', onCtxMenu], ['pointerdown', onPtrDown], ['pointermove', onPtrMove], ['pointerup', onPtrUp]].forEach(([ev, fn]) => containerEl.removeEventListener(ev, fn));
      if (doc) { doc.removeEventListener('dblclick', onDblClick, true); doc.removeEventListener('pointerdown', onDocDown, true); doc.removeEventListener('pointerup', onDocUp, true); } else containerEl.removeEventListener('dblclick', onDblClick);
      if (chipsCanvas && chipsCanvas.parentNode) chipsCanvas.parentNode.removeChild(chipsCanvas);
      if (anchorEl && anchorEl.parentNode) anchorEl.parentNode.removeChild(anchorEl);
      tugW.destroy(); subLeg.destroy(); safe(() => chart.remove());
    },
  };
}
