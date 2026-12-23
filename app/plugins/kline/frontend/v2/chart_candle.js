/** K线 v2 持久化单例 LightweightCharts v5 蜡烛图引擎。 */
import { d8Of, mkEl, rafRun, rafStop, readPalette } from './theme.js?v=0.9.72';
import { createGalaxyTicker, readKlineThemeCaps } from './galaxy_river.js?v=0.9.72';
import { MINUTE_PERIODS } from './store.js?v=0.9.72';
import { buildIntradayVolProfile, calcAmvPct, calcBOLL, calcBrick, calcDongnengK, calcKDJ, calcMA, calcMACD, calcRSI, calcSupertrend, calcVirtualVolume, classifyAmountSeries, lcTime, mergeIntradayVolProfiles, toKLineData, toTs } from './indicators_calc.js?v=0.9.72';
import { resolveChipsSnapshot } from './chips_calc.js?v=0.9.72';
import { calcChanlun } from './chanlun_calc.js?v=0.9.72';
import { calcStructLines } from './struct_calc.js?v=0.9.72';
import { buildCandleHudIndicators, createSubLegend, reconcileAmvMa, reconcileYellowWhite } from './sub_legend.js?v=0.9.72';
import { createAmountBarsPrimitive, createAmvGradientPrimitive, createBollCraftPrimitive, createBrickCraftPrimitive, createBsFramePrimitive, createChanlunPrimitive, createDailyChipsCanvas, createDongnengPrimitive, createKdjCraftPrimitive, createMacdHistPrimitive, createSmoothLinesPrimitive, createStructPrimitive, createStyledCandlesPrimitive, createSupertrendPrimitive, createTrendLinesPrimitive, createXdxrPrimitive, drawDailyChips, resolveColor } from './primitives.js?v=0.9.72';
import { createHelperLinesPrimitive, resolveCandleTradeMarkers } from './overlay_lines.js?v=0.9.72';
import { createTianyanFloorPrimitive, createTianyanSubHandle, pickTianyanFlowBars, resolveTianyanSeries } from './tianyan_calc.js?v=0.9.72';

const PANE_SOLO_MIN = 30, RM_MIN_PX = 6, DEFAULT_SUB_ORDER = ['amount', 'amv', 'kdj', 'brick', 'macd', 'rsi', 'tianyan'];
const getLC = () => (typeof window !== 'undefined' && window.LightweightCharts) || null, paneGroupKey = (p) => (MINUTE_PERIODS.includes(p) ? 'm' : (p === 'w' ? 'w' : 'd'));
const safe = (fn) => { try { return fn(); } catch { return undefined; } }, lineData = (arr, kd) => kd.map((b, i) => (Number.isFinite(arr?.[i]) ? { time: b.time, value: arr[i] } : { time: b.time }));
const tightAutoscale = (s) => { safe(() => s.applyOptions({ autoscaleInfoProvider: (o) => { const r = o(); return r?.priceRange ? { priceRange: r.priceRange, margins: { above: 0, below: 0 } } : r; } })); return s; };
const lcTimeToDate8 = (sec) => { const d = sec == null ? null : new Date(sec * 1000); if (!d || Number.isNaN(d.getTime())) return null; const p = (n) => (n < 10 ? '0' + n : String(n)); return `${d.getUTCFullYear()}${p(d.getUTCMonth() + 1)}${p(d.getUTCDate())}`; };
const fmtAmountAxis = (v) => { const n = Number(v); if (!Number.isFinite(n)) return ''; return Math.abs(n) >= 1e8 ? `${(n / 1e8).toFixed(2)}亿` : (Math.abs(n) >= 1e4 ? `${(n / 1e4).toFixed(0)}万` : n.toFixed(0)); };
const normCanvasBg = (v) => ((v === 'dots' || v === 'none' || v === 'grid') ? v : 'horz'), normChartStyle = (v) => ((v === 'vol' || v === 'classic') ? v : 'glass');
const gridOpts = (pal, LC, bg) => { const st = LC.LineStyle?.SparseDotted ?? LC.LineStyle?.Dotted ?? 4, m = normCanvasBg(bg); return { vertLines: m === 'grid' ? { visible: true, color: pal.grid, style: st } : { visible: false }, horzLines: (m === 'horz' || m === 'grid') ? { visible: true, color: pal.grid, style: st } : { visible: false } }; };
const chartOpts = (pal, LC, w, h, canvasBg, timeFmt, tickFmt) => ({
  width: w, height: h, localization: timeFmt ? { locale: 'zh-CN', timeFormatter: timeFmt } : { locale: 'zh-CN' },
  layout: { background: { type: 'solid', color: 'transparent' }, textColor: pal.dim, attributionLogo: false, panes: { separatorColor: pal.grid, separatorHoverColor: pal.line, enableResize: true } },
  grid: gridOpts(pal, LC, canvasBg), rightPriceScale: { borderColor: pal.grid, scaleMargins: { top: 0.11, bottom: 0.08 } },
  timeScale: { borderColor: pal.grid, rightOffset: 4, barSpacing: 8, minBarSpacing: 0.5, timeVisible: false, secondsVisible: false, ...(tickFmt ? { tickMarkFormatter: tickFmt } : {}) },
  crosshair: { mode: LC.CrosshairMode ? LC.CrosshairMode.Normal : 0, vertLine: { color: pal.dim, labelBackgroundColor: pal.tag, labelVisible: false }, horzLine: { color: pal.dim, labelBackgroundColor: pal.tag } },
});
const candleOpts = (pal, hollow, hide) => (hide ? { upColor: 'transparent', downColor: 'transparent', borderVisible: false, borderUpColor: 'transparent', borderDownColor: 'transparent', wickUpColor: 'transparent', wickDownColor: 'transparent', priceLineVisible: false, lastValueVisible: hollow } : { upColor: hollow ? 'transparent' : pal.up, downColor: pal.down, borderVisible: true, borderUpColor: pal.up, borderDownColor: pal.down, wickUpColor: pal.up, wickDownColor: pal.down, priceLineVisible: false, lastValueVisible: hollow });
const lineOpts = (color, width, extra) => ({ color, lineWidth: width || 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, ...(extra || {}) }), mainLineOpts = (color, width) => lineOpts(color, width, { autoscaleInfoProvider: () => null });

export function createCandleChart(containerEl, store, dataCache, callbacks) {
  const cb = callbacks || {}, doc = containerEl?.ownerDocument || (typeof document !== 'undefined' ? document : null), LC = getLC();
  if (!containerEl || !LC?.createChart) {
    const noop = () => {}, rNull = () => null;
    return { setData: noop, patchLiveBar: noop, setChipDailyData: noop, setTianyanData: noop, setTrades: noop, setXdxr: noop, setExtraLines: noop, setPreviewLine: noop, clearPreviewLine: noop, setHideCostPill: noop, setHelperHover: noop, hitTestHelper: rNull, setTimeFormatter: noop, setAnchorDate: noop, toggleAlertLine: noop, applyTheme: noop, fitDefaultBars: noop, resetView: noop, resize: noop, getRightAxisWidth: () => 68, getMainPaneHeight: () => 360, getIndicatorsAt: rNull, getLastPrice: rNull, priceAtY: rNull, yOfPrice: rNull, timeAtX: rNull, getLcHandle: () => ({ chart: null, candleSeries: null, bars: [], containerEl }), destroy: noop };
  }
  let pal = readPalette(doc), destroyed = false, kd = [], barsByTime = Object.create(null), idxByTime = Object.create(null), lastInd = null, curCode = '', curPeriod = 'd', moreLeft = true, loadingMore = false, stitched = false, suppressRangeUntil = 0, paneRebuildAt = 0, paneSolo = -1, paneSoloSaved = null;
  let rawTrades = [], rawXdxr = [], extraLinesData = [], previewSpec = null, hideCostPill = false, lastChipsIdx, activeSubKeys = [], activeRsiCount = 0, chipsMeta = null, chipDailyKd = null, chipDailyMeta = null, chipCache = null, tianyanPayload = null, tianyanLoading = false, lastVirt = null, lastHoverIdx = null, anchorDate8 = null;
  let curTimeFmt = typeof cb.timeFormatter === 'function' ? cb.timeFormatter : null, curTickFmt = typeof cb.tickMarkFormatter === 'function' ? cb.tickMarkFormatter : null, applyRaf = 0, chipsRaf = 0, chipsTimer = 0, roRaf = 0, rmDown = null, rmDrag = false, rmLastWasDrag = false, rmCommitted = false, lDown = null, sepArmed = false, sepDownH = null;
  const alertOpenMap = Object.create(null), volProfileCache = new Map(), subPool = new Map(), mainPool = { ma: [], ma2: [], boll: [] }, stGet = () => store?.get?.() || null, settingsOf = () => stGet()?.settings || { main: {}, sub: {}, tools: {} };
  const bgStyleOf = () => normCanvasBg(settingsOf().tools?.canvasBg), chartStyleOf = () => normChartStyle(settingsOf().tools?.chartStyle), setLine = (s, col, arr, fancy, extra) => { s.applyOptions({ color: fancy ? 'transparent' : col, ...(extra || {}) }); s.setData(lineData(arr, kd)); };
  const maybeMoreLeft = (from, to) => { if (moreLeft && !loadingMore && typeof cb.onNeedMoreLeft === 'function' && kd.length && from < Math.max(120, Math.floor(Math.max(10, Number.isFinite(to) ? to - from : 60) * 2))) { const oldest = d8Of(kd[0].t8); if (oldest.length === 8) { loadingMore = true; cb.onNeedMoreLeft(oldest); } } };
  const w0 = containerEl.clientWidth || 800, h0 = containerEl.clientHeight || 420; let lastW = w0, lastH = h0;
  const chart = LC.createChart(containerEl, chartOpts(pal, LC, w0, h0, bgStyleOf(), curTimeFmt, curTickFmt));
  const applyCanvasBg = () => { const m = bgStyleOf(); safe(() => chart.applyOptions({ grid: gridOpts(pal, LC, m) })); if (containerEl.dataset) { containerEl.dataset.canvasBg = m; containerEl.dataset.chartStyle = chartStyleOf(); } };
  if (containerEl.dataset) { containerEl.dataset.canvasBg = bgStyleOf(); containerEl.dataset.chartStyle = chartStyleOf(); }
  const sCandle = chart.addSeries(LC.CandlestickSeries, candleOpts(pal, true, chartStyleOf() !== 'classic'), 0), sYellow = chart.addSeries(LC.LineSeries, mainLineOpts(pal.line1, 1), 0), sWhite = chart.addSeries(LC.LineSeries, mainLineOpts(pal.white, 1), 0);
  const pInit = (fn, on = false) => fn({ palette: pal, doc, enabled: on }), candlePrim = pInit(createStyledCandlesPrimitive), bollPrim = pInit(createBollCraftPrimitive), trendPrim = pInit(createTrendLinesPrimitive), structPrim = pInit(createStructPrimitive), chanPrim = pInit(createChanlunPrimitive), stPrim = pInit(createSupertrendPrimitive), dnPrim = pInit(createDongnengPrimitive), xdxrPrim = pInit(createXdxrPrimitive, true), bsPrim = pInit(createBsFramePrimitive, true), tyFloorPrim = pInit(createTianyanFloorPrimitive), helperPrim = createHelperLinesPrimitive({ palette: pal, doc });
  const ALL_PRIMS = [tyFloorPrim, bollPrim, candlePrim, trendPrim, structPrim, chanPrim, stPrim, dnPrim, xdxrPrim, bsPrim, helperPrim]; ALL_PRIMS.forEach((pr) => safe(() => sCandle.attachPrimitive(pr)));
  const galaxyTicker = createGalaxyTicker(doc, containerEl, (ph) => trendPrim.setPhase(ph)), chipsCanvas = createDailyChipsCanvas(containerEl), subLeg = createSubLegend(containerEl), anchorEl = doc ? mkEl('div', 'klv2-anchor-line', null, doc) : null;
  if (anchorEl) containerEl.appendChild(anchorEl);
  const positionAnchor = () => { if (!anchorEl) return; const bar = (anchorDate8 && kd.length) ? kd.find((b) => d8Of(b.t8) === anchorDate8) : null, x = bar ? safe(() => chart.timeScale().timeToCoordinate(bar.time)) : null; if (x == null || x < 0 || x > (containerEl.clientWidth || 0)) { anchorEl.style.display = 'none'; return; } anchorEl.style.left = `${Math.round(x)}px`; anchorEl.style.display = 'block'; };
  const addSub = (type, opts, pi) => tightAutoscale(chart.addSeries(type, opts, pi)), mkMarkers = (s) => (typeof LC.createSeriesMarkers === 'function' ? safe(() => LC.createSeriesMarkers(s, [])) : null);
  const indexBars = (arr) => { kd = arr; barsByTime = Object.create(null); idxByTime = Object.create(null); kd.forEach((b, i) => { barsByTime[b.time] = b; idxByTime[b.time] = i; }); };
  const paneHeightsNow = () => { const hs = safe(() => chart.panes().map((p) => Number(p.getHeight?.()) || 0)); return (!hs?.length || hs.some((x) => !(x > 0))) ? null : hs; };
  const paneHit = (clientY) => { const hs = paneHeightsNow(); if (!hs) return { idx: -1, nearSep: false }; const y = clientY - containerEl.getBoundingClientRect().top; let acc = 0, idx = -1, nearSep = false; for (let i = 0; i < hs.length; i += 1) { if (y >= acc && y < acc + hs[i]) idx = i; acc += hs[i]; if (i < hs.length - 1 && Math.abs(y - acc) <= 8) nearSep = true; } return { idx, nearSep }; };
  const applyPaneRatios = () => {
    const arr = settingsOf().tools?.paneRatios?.[paneGroupKey(curPeriod)]; if (!Array.isArray(arr) || !arr.length) return;
    safe(() => { const panes = chart.panes(), sum = arr.reduce((a, b) => a + (b > 0 ? b : 0), 0); if (!panes.length || !(sum > 0)) return; const norm = arr.map((x) => (x > 0 ? x : 0) / sum).slice(0, panes.length); while (norm.length < panes.length) norm.push(norm[norm.length - 1] || (1 / panes.length)); const s2 = norm.reduce((a, b) => a + b, 0); if (s2 > 0) norm.forEach((v, i) => safe(() => panes[i].setStretchFactor(v / s2))); });
  };
  const queueChipsRedraw = (idx) => { if (!destroyed && chipsCanvas) { rafStop(chipsRaf); chipsRaf = rafRun(() => { chipsRaf = 0; if (!destroyed) redrawDailyChips(idx === undefined ? lastChipsIdx : idx, true); }); } };
  const settleChipsRedraw = (idx) => { if (!destroyed && chipsCanvas) { queueChipsRedraw(idx); clearTimeout(chipsTimer); chipsTimer = setTimeout(() => { chipsTimer = 0; if (!destroyed) redrawDailyChips(idx === undefined ? lastChipsIdx : idx, true); }, 60); } };
  const syncSubLeg = (idx) => { if (idx !== undefined) lastHoverIdx = idx; subLeg.update({ panes: paneHeightsNow(), keys: activeSubKeys, solo: paneSolo, kd, ind: lastInd, idx: lastHoverIdx, virt: lastVirt, chartStyle: chartStyleOf() }); };
  const schedulePaneRatios = () => { applyPaneRatios(); rafStop(applyRaf); applyRaf = rafRun(() => { applyRaf = 0; if (!destroyed && paneSolo < 0) { applyPaneRatios(); queueChipsRedraw(); syncSubLeg(); } }); };
  function togglePaneSolo(pi) {
    const panes = chart.panes(); if (pi <= 0 || !panes.length || pi >= panes.length) return false;
    const setVis = (i, on) => safe(() => (panes[i].getSeries() || []).forEach((s) => s.applyOptions({ visible: !!on })));
    if (paneSolo === pi) {
      const saved = paneSoloSaved; paneSolo = -1; paneSoloSaved = null; for (let j = 1; j < panes.length; j += 1) setVis(j, true);
      if (saved?.length === panes.length) saved.forEach((h, i) => safe(() => panes[i].setStretchFactor(Math.max(1, h)))); else applyPaneRatios();
    } else {
      const hs = paneHeightsNow(); if (!hs || hs.length !== panes.length) return false;
      const targetH = Math.max(PANE_SOLO_MIN, hs.reduce((a, b) => a + b, 0) - hs[0] - PANE_SOLO_MIN * Math.max(0, panes.length - 2)); paneSoloSaved = hs.slice(); paneSolo = pi;
      for (let k = 0; k < panes.length; k += 1) { safe(() => panes[k].setStretchFactor(k === 0 ? hs[0] : (k === pi ? targetH : PANE_SOLO_MIN))); if (k > 0 && k !== pi) setVis(k, false); }
    }
    settleChipsRedraw(); rafRun(() => { if (!destroyed) syncSubLeg(); }); return true;
  }
  const syncLinePool = (poolKey, specs) => {
    const arr = mainPool[poolKey];
    if (arr.length === specs.length) { specs.forEach((sp, i) => { arr[i].applyOptions({ color: sp.color, lineWidth: sp.width || 1, visible: true }); arr[i].setData(lineData(sp.values, kd)); }); return; }
    while (arr.length) safe(() => chart.removeSeries(arr.pop()));
    specs.forEach((sp) => { const s = chart.addSeries(LC.LineSeries, mainLineOpts(sp.color, sp.width || 1), 0); s.setData(lineData(sp.values, kd)); arr.push(s); });
  };
  function computeIndicators() {
    const cfg = settingsOf(), main = cfg.main || {}, sub = cfg.sub || {}, yw = reconcileYellowWhite(kd, stitched), mapMa = (m) => (m?.enabled ? (m.lines || []).filter((l) => l.visible !== false).map((l) => ({ label: l.label, color: resolveColor(l.color, pal, doc), width: l.width || 1, values: calcMA(kd, l.period) })) : []);
    const rsiLines = sub.rsi?.enabled ? (sub.rsi.lines || []).filter((l) => l.visible !== false) : [];
    return { yellow: yw.yellow, white: yw.white, amvMa: reconcileAmvMa(kd), ma: mapMa(main.ma), ma2: mapMa(main.ma2), boll: main.boll?.enabled ? calcBOLL(kd, main.boll.period, main.boll.multiplier) : null, supertrend: main.supertrend?.enabled ? calcSupertrend(kd, main.supertrend) : null, chanlun: main.chanlun?.enabled ? calcChanlun(kd, main.chanlun) : null, struct: main.struct?.enabled ? calcStructLines(kd, { ...main.struct, isEtf: !!stGet()?.isEtf }) : null, dn: cfg.tools?.dn ? calcDongnengK(kd) : null, amountMA10: calcMA(kd, 10, 'amount'), amountMA20: calcMA(kd, 20, 'amount'), kdj: calcKDJ(kd, sub.kdjP), brick: calcBrick(kd), macd: calcMACD(kd, sub.macdP), amvPct: calcAmvPct(kd), rsiLines, rsi: rsiLines.length ? calcRSI(kd, rsiLines.map((l) => l.period)) : [], tianyan: resolveTianyanSeries(kd, tianyanPayload, { code: curCode, period: curPeriod, mode: sub.tianyanP?.mode, periodN: sub.tianyanP?.period, l2Loading: tianyanLoading }) };
  }
  const syncTianyanFloor = (ind) => { const ty = ind?.tianyan || { activeKind: 'kline', values: [] }; tyFloorPrim.update({ enabled: !!settingsOf().tools?.tianyanFloor, style: chartStyleOf(), palette: pal, bars: kd, flowBars: pickTianyanFlowBars(ty), activeKind: ty.activeKind, values: ty.values || [], fallbackReason: ty.fallbackReason || '', intradayPatched: !!ty.intradayPatched }); };
  function updateMainIndicators(ind) {
    const main = settingsOf().main || {}, dt = main.defaultTrend || {}, dtL = dt.lines || [], cs = chartStyleOf(), fancy = cs !== 'classic', showY = dt.enabled !== false && dtL[0]?.visible !== false, showW = dt.enabled !== false && dtL[1]?.visible !== false;
    safe(() => sCandle.applyOptions(candleOpts(pal, true, fancy))); setLine(sYellow, pal.line1, ind.yellow, fancy, { visible: showY }); setLine(sWhite, pal.white, ind.white, fancy, { visible: showW });
    const poolOf = (arr) => (fancy ? arr.map((sp) => ({ ...sp, color: 'transparent' })) : arr); syncLinePool('ma', poolOf(ind.ma)); syncLinePool('ma2', poolOf(ind.ma2));
    const bc = main.boll?.colors || {}, bw = main.boll?.widths || {}, bUpC = resolveColor(bc.upper || pal.cyan, pal, doc), bMidC = resolveColor(bc.middle || pal.dim, pal, doc), bDnC = resolveColor(bc.lower || pal.cyan, pal, doc);
    syncLinePool('boll', poolOf(ind.boll ? [{ color: bUpC, width: bw.upper || 1, values: ind.boll.up }, { color: bMidC, width: bw.middle || 1, values: ind.boll.mid }, { color: bDnC, width: bw.lower || 1, values: ind.boll.dn }] : []));
    bollPrim.update({ enabled: !!(fancy && ind.boll), palette: pal, bars: kd, boll: ind.boll, cUp: bUpC, cMid: bMidC, cDn: bDnC });
    const times = kd.map((b) => b.time), chCfg = main.chanlun || {};
    stPrim.update(ind.supertrend ? { enabled: true, style: cs, palette: pal, bars: kd, times, segments: ind.supertrend.segments, dots: ind.supertrend.dots.map((d) => ({ i: d.i, time: times[d.i], price: d.price, dir: d.dir })), alpha: main.supertrend.alpha } : { enabled: false, segments: [], dots: [] });
    chanPrim.update(ind.chanlun ? { enabled: true, style: cs, palette: pal, times, pens: ind.chanlun.pens, segs: ind.chanlun.segs, showPens: chCfg.showPens !== false, showSegs: chCfg.showSegs !== false, boxes: ind.chanlun.boxes, bands: ind.chanlun.bands, merges: ind.chanlun.merges, mergeWidth: chCfg.mergeWidth || 14, fractals: ind.chanlun.fractals, bspSeg: ind.chanlun.bspSeg, bspPen: ind.chanlun.bspPen } : { enabled: false, pens: [], segs: [], boxes: [], bands: [], merges: [], fractals: [], bspSeg: [], bspPen: [] });
    const stNow = stGet() || {}, chipsOpen = !!(settingsOf().tools?.chips && (curPeriod === 'd' || curPeriod === 'w') && !stNow.isTi && !stNow.isIndex && !stNow.isMarketIndex);
    const helperPrices = extraLinesData.filter((x) => x && x.visible !== false).map((x) => Number(x.price)).filter(Number.isFinite);
    structPrim.update(ind.struct ? { enabled: true, style: cs, palette: pal, bars: kd, struct: ind.struct, isEtf: !!stNow.isEtf, chipsOpen, helperPrices } : { enabled: false, struct: null });
    dnPrim.update({ enabled: !!ind.dn, style: cs, palette: pal, bars: kd, sig: ind.dn ? ind.dn.sig : [] }); candlePrim.update({ enabled: fancy, style: cs, palette: pal, bars: kd });
    trendPrim.update({ enabled: fancy, style: cs, palette: pal, bars: kd, yellow: ind.yellow, white: ind.white, showYellow: showY, showWhite: showW, maLines: ind.ma.concat(ind.ma2), galaxyCaps: readKlineThemeCaps(doc) });
    syncTianyanFloor(ind); galaxyTicker.sync();
  }
  const ensureVolProfile = () => {
    if (!dataCache?.getIntradayMulti || curPeriod !== 'd' || !curCode || stGet()?.isTi || volProfileCache.has(curCode)) return;
    volProfileCache.set(curCode, null); const codeAt = curCode;
    dataCache.getIntradayMulti(codeAt, 4, { scope: 'vol_profile' }).then((m) => { if (destroyed || !Array.isArray(m?.days)) return; const prof = mergeIntradayVolProfiles(m.days.slice(0, -1).map((d) => buildIntradayVolProfile({ points: d.points, session: m.session }))); if (!prof) return; volProfileCache.set(codeAt, prof); if (curCode === codeAt && curPeriod === 'd' && subPool.has('amount') && lastInd) subPool.get('amount').update(lastInd); }).catch(() => {});
  };
  const wantSubList = (ind) => { const sub = settingsOf().sub || {}, order = Array.isArray(sub.paneOrder) ? sub.paneOrder : DEFAULT_SUB_ORDER; return order.filter((k) => DEFAULT_SUB_ORDER.includes(k) && (k === 'rsi' ? !!(sub.rsi?.enabled && ind.rsiLines.length) : (!!sub[k] && (k !== 'amv' || (curPeriod === 'd' && kd.some((b) => b.amv != null)))))); };
  const attachP = (s, pr, arr) => { safe(() => s.attachPrimitive(pr)); arr.push(pr); return pr; };
  function createSubHandle(key, pi, ind) {
    const off = { priceScaleId: 'right', priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, rOpt = { priceScaleId: 'right' }, dashed = LC.LineStyle ? LC.LineStyle.Dashed : 2, series = [], prims = [];
    let markersApi = null, update = () => {};
    if (key === 'amount') {
      const hs = addSub(LC.HistogramSeries, { base: 0, priceFormat: { type: 'custom', formatter: fmtAmountAxis }, ...off }, pi), m10 = addSub(LC.LineSeries, lineOpts(pal.line2, 1, rOpt), pi), m20 = addSub(LC.LineSeries, lineOpts(pal.mfOrange, 1, rOpt), pi);
      const pr = attachP(hs, createAmountBarsPrimitive({ palette: pal, doc }), prims), mPr = attachP(hs, createSmoothLinesPrimitive({ palette: pal, doc }), prims); series.push(hs, m10, m20);
      update = (d) => {
        const cs = chartStyleOf(), fancy = cs !== 'classic'; hs.setData(kd.map((b) => ({ time: b.time, value: b.amount ?? 0, color: 'transparent' }))); setLine(m10, pal.line2, d.amountMA10, fancy); setLine(m20, pal.mfOrange, d.amountMA20, fancy);
        const virt = calcVirtualVolume(kd, { period: curPeriod, profile: volProfileCache.get(curCode) || null }); lastVirt = virt; if (virt && !volProfileCache.has(curCode)) ensureVolProfile();
        pr.update({ palette: pal, style: cs, code: curCode, bars: kd, classified: classifyAmountSeries(kd, curCode), virt });
        mPr.update({ enabled: fancy, palette: pal, bars: kd, lines: [{ values: d.amountMA10, color: pal.line2, alpha: 0.76, width: 1.2 }, { values: d.amountMA20, color: pal.mfOrange, alpha: 0.72, width: 1.15 }] }); syncSubLeg();
      };
    } else if (key === 'amv') {
      const sB = addSub(LC.LineSeries, lineOpts('transparent', 2, rOpt), pi), sM = addSub(LC.LineSeries, lineOpts(pal.warn, 1, { lineStyle: dashed, ...rOpt }), pi), sW = addSub(LC.LineSeries, lineOpts(pal.white, 1, rOpt), pi), pr = attachP(sB, createAmvGradientPrimitive({ palette: pal, doc }), prims); series.push(sB, sM, sW);
      update = (d) => {
        const cs = chartStyleOf(), fancy = cs !== 'classic', ac = settingsOf().sub?.amvC || {}, cM = resolveColor(ac.ma || pal.warn, pal, doc), cW = resolveColor(ac.white || pal.white, pal, doc);
        sB.setData(lineData(kd.map((b) => b.amv), kd)); setLine(sM, cM, d.amvMa, fancy); setLine(sW, cW, kd.map((b) => b.amvWhite), fancy);
        pr.update({ palette: pal, style: cs, times: kd.map((b) => b.time), amv: kd.map((b) => b.amv), ma10: d.amvMa, white: kd.map((b) => b.amvWhite), pct: d.amvPct.smoothed, cUp: pal.up, cDown: pal.down, cMa: cM, cWhite: cW });
      };
    } else if (key === 'kdj') {
      const sJ = addSub(LC.LineSeries, lineOpts(pal.signalMain, 2, { priceFormat: { type: 'custom', formatter: (v) => Number(v).toFixed(0) }, ...rOpt }), pi), sS = addSub(LC.LineSeries, lineOpts(pal.cyan, 1, rOpt), pi), sL = addSub(LC.LineSeries, lineOpts(pal.warn, 1, rOpt), pi);
      const refLines = [85, 30, 13].map((lv) => safe(() => sJ.createPriceLine({ price: lv, color: pal.dim, lineWidth: 1, lineStyle: dashed, axisLabelVisible: false, title: '' }))).filter(Boolean), kPr = attachP(sJ, createKdjCraftPrimitive({ palette: pal, doc }), prims); markersApi = mkMarkers(sJ); series.push(sJ, sS, sL);
      update = (d) => {
        const cs = chartStyleOf(), fancy = cs !== 'classic'; refLines.forEach((rl) => safe(() => rl.applyOptions({ lineVisible: !fancy })));
        setLine(sJ, pal.signalMain, d.kdj.j, fancy); setLine(sS, pal.cyan, fancy ? d.kdj.k : d.kdj.stochShort, fancy); setLine(sL, pal.warn, fancy ? d.kdj.d : d.kdj.stochLong, fancy);
        kPr.update({ enabled: fancy, style: cs, palette: pal, bars: kd, kdj: d.kdj }); markersApi?.setMarkers(d.kdj.signals.map((sg) => ({ time: sg.time, position: 'belowBar', color: fancy ? pal.up : pal.cyan, shape: 'square', size: 0, text: sg.label })));
      };
    } else if (key === 'brick') {
      const bs = addSub(LC.CandlestickSeries, candleOpts(pal, false, chartStyleOf() !== 'classic'), pi), bPr = attachP(bs, createBrickCraftPrimitive({ palette: pal, doc }), prims); markersApi = mkMarkers(bs); series.push(bs);
      update = (d) => {
        const cs = chartStyleOf(), fancy = cs !== 'classic'; bs.applyOptions(candleOpts(pal, false, fancy)); bs.setData(d.brick.candles); bPr.update({ enabled: fancy, style: cs, palette: pal, bars: kd, candles: d.brick.candles });
        markersApi?.setMarkers([...d.brick.reversals.map((r) => ({ time: r.time, position: 'aboveBar', color: pal.warn, shape: 'square', size: 0, text: r.label })), ...d.brick.streaks.map((s) => ({ time: s.time, position: 'aboveBar', color: s.dir === 1 ? pal.up : pal.down, shape: 'square', size: 0, text: s.label }))].sort((a, b) => a.time - b.time));
      };
    } else if (key === 'macd') {
      const hs = addSub(LC.HistogramSeries, { base: 0, ...off }, pi), sDif = addSub(LC.LineSeries, lineOpts(pal.accent, 1, rOpt), pi), sDea = addSub(LC.LineSeries, lineOpts(pal.warn, 1, rOpt), pi), pr = attachP(hs, createMacdHistPrimitive({ palette: pal, doc }), prims); markersApi = mkMarkers(hs); series.push(hs, sDif, sDea);
      update = (d) => {
        const cs = chartStyleOf(), fancy = cs !== 'classic'; hs.setData(kd.map((b, i) => ({ time: b.time, value: d.macd.hist[i] ?? 0, color: 'transparent' }))); setLine(sDif, pal.accent, d.macd.dif, fancy); setLine(sDea, pal.warn, d.macd.dea, fancy);
        pr.update({ palette: pal, style: cs, bars: kd, times: kd.map((b) => b.time), hist: d.macd.hist, dif: d.macd.dif, dea: d.macd.dea });
        markersApi?.setMarkers(d.macd.signals.map((sg) => ({ time: sg.time, position: sg.dir === 1 ? 'belowBar' : 'aboveBar', color: sg.dir === 1 ? pal.up : pal.down, shape: 'square', size: 0, text: sg.label })));
      };
    } else if (key === 'rsi') {
      (ind.rsiLines || []).forEach((l) => { const rs = addSub(LC.LineSeries, lineOpts(resolveColor(l.color, pal, doc), 1, { priceFormat: { type: 'custom', formatter: (v) => Number(v).toFixed(0) }, ...rOpt }), pi); safe(() => rs.applyOptions({ autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }) })); series.push(rs); });
      const refLines = series[0] ? [30, 50, 70].map((lv) => safe(() => series[0].createPriceLine({ price: lv, color: pal.dim, lineWidth: 1, lineStyle: dashed, axisLabelVisible: false, title: '' }))).filter(Boolean) : [];
      const rPr = series[0] ? attachP(series[0], createSmoothLinesPrimitive({ palette: pal, doc }), prims) : null;
      update = (d) => { const fancy = chartStyleOf() !== 'classic'; refLines.forEach((rl) => safe(() => rl.applyOptions({ lineVisible: !fancy }))); (d.rsiLines || []).forEach((l, i) => { if (series[i]) setLine(series[i], resolveColor(l.color, pal, doc), d.rsi[i], fancy); }); rPr?.update({ enabled: fancy, palette: pal, bars: kd, bands: [30, 70], lines: (d.rsiLines || []).map((l, i) => ({ values: d.rsi[i], color: resolveColor(l.color, pal, doc), alpha: 0.76, width: 1.25, orb: true })) }); };
    } else if (key === 'tianyan') {
      const h = createTianyanSubHandle({ LC, addSub, lineOpts, attachP, getPal: () => pal, doc, getStyle: chartStyleOf, getKd: () => kd, pi }); series.push(...h.series); prims.push(...h.prims); update = h.update;
    }
    safe(() => chart.priceScale('right', pi).applyOptions({ autoScale: true, scaleMargins: key === 'amount' ? { top: 0.08, bottom: 0.06 } : { top: 0.14, bottom: 0.14 } }));
    return { key, paneIndex: pi, series, prims, markersApi, update };
  }
  const clearSubs = () => { paneSolo = -1; paneSoloSaved = null; subPool.forEach((h) => { if (h.markersApi) safe(() => h.markersApi.setMarkers([])); h.series.forEach((s) => safe(() => chart.removeSeries(s))); }); subPool.clear(); activeSubKeys = []; activeRsiCount = 0; safe(() => { const ps = chart.panes(); for (let i = ps.length - 1; i >= 1; i -= 1) chart.removePane(i); }); };
  const syncSubs = (ind) => {
    if (!kd.length) return clearSubs();
    const want = wantSubList(ind), rsiCnt = want.includes('rsi') ? ind.rsiLines.length : 0;
    if (want.length === activeSubKeys.length && want.every((k, i) => k === activeSubKeys[i]) && rsiCnt === activeRsiCount) { activeSubKeys.forEach((k) => subPool.get(k)?.update(ind)); return; }
    clearSubs(); activeSubKeys = want.slice(); activeRsiCount = rsiCnt; want.forEach((k, idx) => { const h = createSubHandle(k, idx + 1, ind); subPool.set(k, h); h.update(ind); }); paneRebuildAt = Date.now(); schedulePaneRatios();
  };
  function redrawDailyChips(idx, force) {
    if (!chipsCanvas) return;
    const tools = settingsOf().tools || {}, st = stGet() || {};
    if (!tools.chips || (curPeriod !== 'd' && curPeriod !== 'w') || st.isTi || st.isIndex || st.isMarketIndex || !kd.length) { chipsCanvas.style.display = 'none'; lastChipsIdx = undefined; chipCache = null; return; }
    const key = Math.max(0, Math.min(kd.length - 1, idx ?? (kd.length - 1))); if (!force && key === lastChipsIdx) return;
    lastChipsIdx = key; const snap = resolveChipsSnapshot({ kd, chipsMeta, dailyKd: chipDailyKd, dailyMeta: chipDailyMeta, key, period: curPeriod, isEtf: !!st.isEtf, vr: safe(() => chart.timeScale().getVisibleLogicalRange()), tools, cache: chipCache });
    if (!snap?.chips) { chipsCanvas.style.display = 'none'; return; }
    chipCache = snap; const hs = paneHeightsNow(), psW = safe(() => Math.max(0, ...chart.panes().map((_, i) => Number(chart.priceScale('right', i)?.width?.()) || 0))) || 0;
    drawDailyChips(chipsCanvas, snap.chips, kd[key]?.close, (p) => sCandle.priceToCoordinate(p), pal, { paneH: hs?.[0] > 0 ? hs[0] : 0, priceScaleW: psW, style: chartStyleOf(), ghostChips: snap.ghostChips, reserveBottom: !!tools.tianyanFloor });
  }
  const refreshTradesPrim = () => { const on = settingsOf().tools?.bs !== false; bsPrim.update({ enabled: on, palette: pal, markers: (on && kd.length && rawTrades.length) ? resolveCandleTradeMarkers(rawTrades, kd, curPeriod) : [], barsByTime }); };
  const refreshXdxrPrim = () => { const on = settingsOf().tools?.adjust !== false; xdxrPrim.update({ enabled: on, palette: pal, events: on ? rawXdxr.map((e) => { const ts = e.time ?? lcTime(toTs(e.date)); return ts == null ? null : { time: ts, ...e }; }).filter(Boolean) : [] }); };
  const fitDefaultBars = (count) => { if (!kd.length) return; const vis = Math.max(5, Math.min(2000, Number(count) || stGet()?.visibleBars || 60)); suppressRangeUntil = Date.now() + 350; safe(() => chart.timeScale().setVisibleLogicalRange({ from: Math.max(-2, kd.length - vis), to: kd.length + 3 })); };
  function renderAll(opts) {
    const o = opts || {}, cw = containerEl.clientWidth || 0, ch = containerEl.clientHeight || 0; if (cw > 0 && ch > 0 && (Math.abs(cw - lastW) > 1 || Math.abs(ch - lastH) > 1)) applySize(true);
    sCandle.setData(kd.map((b) => ({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close })));
    safe(() => chart.timeScale().applyOptions({ timeVisible: MINUTE_PERIODS.includes(curPeriod), secondsVisible: false }));
    lastInd = computeIndicators(); updateMainIndicators(lastInd); syncSubs(lastInd); refreshTradesPrim(); refreshXdxrPrim(); syncHelperPrim();
    if (!o.preserveRange && !o.soft) fitDefaultBars();
    lastChipsIdx = undefined; queueChipsRedraw(null); positionAnchor(); syncSubLeg(null); rafRun(() => { if (!destroyed) { syncSubLeg(); cb.onViewportChange?.(); } });
  }
  function setData(payload, opts) {
    if (destroyed) return;
    const o = opts || {}, nextCode = String(o.code ?? payload?.code ?? stGet()?.code ?? curCode); if (nextCode !== curCode) { tianyanPayload = null; tianyanLoading = false; }
    curCode = nextCode; curPeriod = String(o.period ?? payload?.period ?? stGet()?.period ?? curPeriod);
    const raw = Array.isArray(payload) ? payload : (Array.isArray(payload?.bars) ? payload.bars : []), mf = !Array.isArray(payload) ? payload?.mf : null, parsed = (raw.length && raw[0]?.time != null && raw[0]?.timestamp != null) ? raw.slice() : toKLineData(raw, mf);
    if (o.appendOlder) {
      if (o.failed || !kd.length) { loadingMore = false; return; }
      const vr = chart.timeScale().getVisibleLogicalRange(), seen = new Set(kd.map((b) => b.time)), add = parsed.filter((b) => !seen.has(b.time));
      loadingMore = false; moreLeft = (o.hasMore !== undefined ? !!o.hasMore : payload?.has_more !== false) && add.length > 0; if (!add.length) return;
      stitched = true; indexBars(add.concat(kd).sort((a, b) => a.time - b.time)); suppressRangeUntil = Date.now() + 450; renderAll({ preserveRange: true });
      if (vr && Number.isFinite(vr.from) && Number.isFinite(vr.to)) { const nf = vr.from + add.length; safe(() => chart.timeScale().setVisibleLogicalRange({ from: nf, to: vr.to + add.length })); maybeMoreLeft(nf, vr.to + add.length); }
      return;
    }
    stitched = false; chipsMeta = (!Array.isArray(payload) && payload?.chips_meta) || null; chipCache = null; indexBars(parsed); moreLeft = o.hasMore !== undefined ? !!o.hasMore : payload?.has_more !== false; loadingMore = false; renderAll(o);
  }
  const syncHelperPrim = () => {
    const visLines = extraLinesData.map((it) => ({ ...it, visible: (it.kind === 'alert' && it.dp_id) ? (it.visible !== undefined ? !!it.visible : alertOpenMap[String(it.dp_id)] !== false) : (it.visible !== false) }));
    helperPrim.update({ lines: visLines, preview: previewSpec, hideCostPill, lastPrice: kd.length ? kd[kd.length - 1].close : null, palette: pal });
    if (lastInd?.struct) structPrim.update({ helperPrices: visLines.filter((x) => x.visible).map((x) => Number(x.price)).filter(Number.isFinite) });
  };
  const setExtraLines = (lines) => { extraLinesData = (Array.isArray(lines) ? lines : []).filter((x) => x && Number.isFinite(Number(x.price)) && Number(x.price) > 0).slice(0, 16); syncHelperPrim(); };
  const clearPreviewLine = () => { if (previewSpec) { previewSpec = null; syncHelperPrim(); } };
  const setPreviewLine = (price, side, label) => { const p = Number(price); if (!Number.isFinite(p) || p <= 0) return clearPreviewLine(); const s = side || 'preview', lb = label || p.toFixed(2); if (previewSpec?.price === p && previewSpec.side === s && previewSpec.label === lb) return; previewSpec = { price: p, side: s, label: lb }; syncHelperPrim(); };
  const setHideCostPill = (on) => { if (hideCostPill !== !!on) { hideCostPill = !!on; syncHelperPrim(); } }, setHelperHover = (id) => helperPrim.setHover(id || null);
  const setTimeFormatter = (fn, tickFn) => { curTimeFmt = typeof fn === 'function' ? fn : null; curTickFmt = typeof tickFn === 'function' ? tickFn : null; safe(() => chart.applyOptions({ localization: { locale: 'zh-CN', timeFormatter: curTimeFmt || undefined }, timeScale: { tickMarkFormatter: curTickFmt || undefined } })); };
  function applyTheme() {
    pal = readPalette(doc); safe(() => chart.applyOptions(chartOpts(pal, LC, containerEl.clientWidth || w0, containerEl.clientHeight || h0, bgStyleOf(), curTimeFmt, curTickFmt)));
    applyCanvasBg(); safe(() => sCandle.applyOptions(candleOpts(pal, true, chartStyleOf() !== 'classic'))); ALL_PRIMS.forEach((pr) => pr.setPalette(pal)); trendPrim.update({ galaxyCaps: readKlineThemeCaps(doc) }); galaxyTicker.sync();
    if (kd.length && lastInd) { updateMainIndicators(lastInd); subPool.forEach((h) => h.update(lastInd)); lastChipsIdx = undefined; redrawDailyChips(null, true); queueChipsRedraw(); syncSubLeg(); }
    syncHelperPrim();
  }
  const canDragHit = (h) => !!(h && !h.locked && (h.raw?.draggable !== undefined ? h.raw.draggable : h.kind === 'cost'));
  chart.subscribeCrosshairMove((param) => {
    if (destroyed) return;
    const hHit = param?.point ? helperPrim.hitTest(param.point.y, 7, param.point.x) : null;
    if (containerEl.style) containerEl.style.cursor = canDragHit(hHit) ? 'ns-resize' : '';
    helperPrim.setHover(hHit ? hHit.id : null); cb.onHelperLineHover?.(hHit);
    if (!param || param.time == null || !param.point) { tyFloorPrim.setHover(null); redrawDailyChips(null); syncSubLeg(null); cb.onCrosshair?.(null); return; }
    const idx = idxByTime[param.time], bar = barsByTime[param.time]; tyFloorPrim.setHover(idx); redrawDailyChips(idx); syncSubLeg(idx);
    if (bar) cb.onCrosshair?.({ time: param.time, idx, bar, prevBar: idx > 0 ? kd[idx - 1] : null, x: param.point.x, y: param.point.y, price: sCandle.coordinateToPrice(param.point.y), indicators: buildCandleHudIndicators(lastInd, idx) });
  });
  chart.subscribeClick((param) => { if (destroyed || !param?.point) return; const hs = paneHeightsNow(); if (hs?.length > 1 && param.point.y >= hs[0]) return; const hit = xdxrPrim.hitTest(param.point.x, param.point.y); if (hit) cb.onClickXdxr?.(hit, param.point.x, param.point.y); });
  chart.timeScale().subscribeVisibleLogicalRangeChange((range) => { if (destroyed || !kd.length) return; queueChipsRedraw(); positionAnchor(); cb.onViewportChange?.(); if (Date.now() >= suppressRangeUntil && range) maybeMoreLeft(range.from, range.to); });
  const pickPoint = (e) => {
    const r = containerEl.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, ts = chart.timeScale(); let t = safe(() => ts.coordinateToTime(x)), bar = t != null ? barsByTime[t] : null;
    if (!bar && kd.length) { const lg = safe(() => ts.coordinateToLogical(x)); if (Number.isFinite(lg)) { bar = kd[Math.max(0, Math.min(kd.length - 1, Math.round(lg)))]; t = bar?.time ?? t; } }
    return { x, y, clientX: e.clientX, clientY: e.clientY, time: t, idx: t != null ? idxByTime[t] : -1, bar, price: sCandle.coordinateToPrice(y) };
  };
  const d8OfPt = (pt) => (pt?.bar?.t8 ? d8Of(pt.bar.t8) : lcTimeToDate8(pt?.time));
  const rangeSummary = (a, b) => {
    const i0 = Math.min(Math.max(0, a.idx), Math.max(0, b.idx)), i1 = Math.max(Math.max(0, a.idx), Math.max(0, b.idx)); let hi = -Infinity, lo = Infinity, vol = 0, amt = 0;
    for (let i = i0; i <= i1 && i < kd.length; i += 1) { hi = Math.max(hi, kd[i].high); lo = Math.min(lo, kd[i].low); vol += kd[i].volume || 0; amt += kd[i].amount || 0; }
    return { start: a, end: b, barsCount: Math.max(1, i1 - i0 + 1), deltaPrice: (a.price != null && b.price != null) ? (b.price - a.price) : null, pctChange: (a.price > 0 && b.price != null) ? ((b.price / a.price - 1) * 100) : null, high: Number.isFinite(hi) ? hi : null, low: Number.isFinite(lo) ? lo : null, totalVol: vol, totalAmt: amt };
  };
  const isUiTarget = (t) => !!t?.closest?.('.klv2-hud, .klv2-labels, .klv2-cost-handle, .klv2-drag-bar, .klv2-drag-strip, .klv2-tpsl-card, button');
  const hitCandleBar = (pt) => {
    const b = pt?.bar; if (!b || pt.idx < 0 || !Number.isFinite(pt.x) || !Number.isFinite(pt.y)) return false;
    const ts = chart.timeScale(), cx = safe(() => ts.logicalToCoordinate(pt.idx)) ?? safe(() => ts.timeToCoordinate(b.time));
    const xPrev = pt.idx > 0 ? safe(() => ts.logicalToCoordinate(pt.idx - 1)) : null, xNext = pt.idx < kd.length - 1 ? safe(() => ts.logicalToCoordinate(pt.idx + 1)) : null;
    const step = (Number.isFinite(cx) && Number.isFinite(xNext)) ? Math.abs(xNext - cx) : (Number.isFinite(cx) && Number.isFinite(xPrev)) ? Math.abs(cx - xPrev) : 12;
    const halfW = Math.max(4, Math.min(18, step * 0.55));
    if (!Number.isFinite(cx) || Math.abs(pt.x - cx) > halfW) return false;
    const yHi = safe(() => sCandle.priceToCoordinate(b.high)), yLo = safe(() => sCandle.priceToCoordinate(b.low));
    if (!Number.isFinite(yHi) || !Number.isFinite(yLo)) return false;
    const yTop = Math.min(yHi, yLo) - 10, yBot = Math.max(yHi, yLo) + 10;
    return pt.y >= yTop && pt.y <= yBot;
  };
  const onDblClick = (e) => {
    if (destroyed || !containerEl.contains(e.target) || isUiTarget(e.target)) return;
    const pi = paneHit(e.clientY).idx; if (pi > 0) { e.preventDefault(); e.stopPropagation(); togglePaneSolo(pi); return; }
    if (pi !== 0 || typeof cb.onDblClickCandle !== 'function' || !kd.length || cb.isDrawingActive?.()) return;
    const pt = pickPoint(e); if (!hitCandleBar(pt)) return;
    const d8 = d8OfPt(pt); if (d8) { e.preventDefault(); cb.onDblClickCandle(d8); }
  };
  const onCtxMenu = (e) => { if (!isUiTarget(e.target)) { e.preventDefault(); e.stopPropagation(); if (!rmLastWasDrag) cb.onRightClick?.({ ...pickPoint(e), event: e }); } };
  const onPtrDown = (e) => {
    if (e.button === 0) {
      const lineDown = cb.onHelperLinePointerDown || cb.onCostLinePointerDown;
      if (!isUiTarget(e.target) && !cb.isDrawingActive?.() && paneHit(e.clientY).idx === 0 && typeof lineDown === 'function') {
        const rect = containerEl.getBoundingClientRect(), hHit = helperPrim.hitTest(e.clientY - rect.top, 7, e.clientX - rect.left);
        if (canDragHit(hHit) && lineDown(e, hHit)) { e.preventDefault(); e.stopPropagation(); lDown = null; return; }
      }
      lDown = isUiTarget(e.target) ? null : { x: e.clientX, y: e.clientY }; if (rmCommitted) { rmCommitted = false; cb.onRangeDrag?.({ phase: 'clear' }); } return;
    }
    if (e.button !== 2 || isUiTarget(e.target)) return;
    e.preventDefault(); rmDown = pickPoint(e); rmDrag = false; safe(() => containerEl.setPointerCapture(e.pointerId));
  };
  const onPtrMove = (e) => { if (!rmDown) return; const cur = pickPoint(e); if (!rmDrag && Math.abs(cur.x - rmDown.x) + Math.abs(cur.y - rmDown.y) >= RM_MIN_PX) rmDrag = true; if (rmDrag) cb.onRangeDrag?.({ phase: 'move', ...rangeSummary(rmDown, cur) }); };
  const onPtrUp = (e) => {
    if (e.button === 0 && lDown) { const ld = lDown; lDown = null; if (Math.hypot(e.clientX - ld.x, e.clientY - ld.y) <= 4 && typeof cb.onClickCandle === 'function' && kd.length && !cb.isDrawingActive?.() && paneHit(e.clientY).idx === 0) { const pt = pickPoint(e); if (!xdxrPrim.hitTest(pt.x, pt.y)) { const d8 = d8OfPt(pt); if (d8) cb.onClickCandle(d8); } } return; }
    if (!rmDown) return;
    const start = rmDown, wasDrag = rmDrag; rmDown = null; rmDrag = false; rmLastWasDrag = wasDrag; safe(() => containerEl.releasePointerCapture(e.pointerId));
    if (wasDrag) { rmCommitted = true; cb.onRangeDrag?.({ phase: 'end', ...rangeSummary(start, pickPoint(e)) }); } else if (rmCommitted) { rmCommitted = false; cb.onRangeDrag?.({ phase: 'clear' }); }
  };
  const elEvs = [['contextmenu', onCtxMenu], ['pointerdown', onPtrDown], ['pointermove', onPtrMove], ['pointerup', onPtrUp]]; elEvs.forEach(([ev, fn]) => containerEl.addEventListener(ev, fn));
  if (doc) doc.addEventListener('dblclick', onDblClick, true); else containerEl.addEventListener('dblclick', onDblClick);
  const onDocDown = (e) => { if (!containerEl.contains(e.target) || isUiTarget(e.target)) return; const hit = paneHit(e.clientY); if (paneSolo >= 0 && hit.nearSep) { e.preventDefault(); e.stopPropagation(); sepArmed = false; return; } sepArmed = hit.nearSep; sepDownH = sepArmed ? paneHeightsNow() : null; };
  const onDocUp = () => {
    if (!sepArmed) return;
    sepArmed = false; const prev = sepDownH; sepDownH = null; if (paneSolo >= 0 || Date.now() - paneRebuildAt < 600) return;
    const key = paneGroupKey(curPeriod), h1 = paneHeightsNow(); if (!h1 || (prev?.length === h1.length && !h1.some((v, i) => Math.abs(v - prev[i]) > 1))) return;
    settleChipsRedraw(); syncSubLeg();
    setTimeout(() => { if (destroyed || paneSolo >= 0) return; const h2 = paneHeightsNow(); if (!h2 || h2.length !== h1.length || h2.some((v, i) => Math.abs(v - h1[i]) > 1)) return; const sum = h2.reduce((a, b) => a + b, 0); if (sum > 0) store?.applySettings?.({ tools: { paneRatios: { [key]: h2.map((x) => Number((x / sum).toFixed(6))) } } }); }, 120);
  };
  if (doc) { doc.addEventListener('pointerdown', onDocDown, true); doc.addEventListener('pointerup', onDocUp, true); }
  function applySize(silent) {
    if (destroyed) return;
    const rect = containerEl.getBoundingClientRect?.(), w = Math.floor(containerEl.clientWidth || rect?.width || 0), h = Math.floor(containerEl.clientHeight || rect?.height || 0); if (!(w > 0 && h > 0)) return;
    lastW = w; lastH = h; safe(() => (typeof chart.resize === 'function' ? chart.resize(w, h) : chart.applyOptions({ width: w, height: h })));
    if (!silent) { queueChipsRedraw(lastChipsIdx); positionAnchor(); syncSubLeg(); cb.onViewportChange?.(); }
  }
  const getRightAxisWidth = () => { const pw = safe(() => chart.priceScale('right', 0).width()); if (Number.isFinite(pw) && pw > 24) return Math.ceil(pw); const cw = containerEl.clientWidth || 0, tw = safe(() => chart.timeScale().width()); return (cw > 0 && Number.isFinite(tw) && cw - tw > 24 && cw - tw < 160) ? Math.ceil(cw - tw) : 68; };
  const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(() => { if (!destroyed && !roRaf) roRaf = rafRun(() => { roRaf = 0; applySize(false); }); }) : null; ro?.observe(containerEl);
  const unsubStore = store?.on?.('settings', () => { if (!destroyed) { applyCanvasBg(); if (kd.length) renderAll({ preserveRange: true }); } }) || (() => {});
  function patchLiveBar(rawBar) {
    if (destroyed || !rawBar || curPeriod !== 'd') return null;
    const parsed = toKLineData([rawBar], null)[0];
    if (!parsed) return null;
    const last = kd.length ? kd[kd.length - 1] : null, pD8 = d8Of(parsed.t8);
    if (last && d8Of(last.t8) === pD8) {
      Object.assign(last, { open: parsed.open, high: parsed.high, low: parsed.low, close: parsed.close, volume: parsed.volume, amount: parsed.amount, yellow: null, white: null });
    } else if (!last || pD8 > d8Of(last.t8)) {
      indexBars(kd.concat([parsed]));
    } else return null;
    const cur = kd[kd.length - 1];
    safe(() => sCandle.update({ time: cur.time, open: cur.open, high: cur.high, low: cur.low, close: cur.close }));
    lastInd = computeIndicators(); updateMainIndicators(lastInd);
    activeSubKeys.forEach((k) => subPool.get(k)?.update(lastInd));
    syncHelperPrim(); queueChipsRedraw(null); syncSubLeg(null);
    return { bar: cur, prev: kd.length > 1 ? kd[kd.length - 2] : null, ind: buildCandleHudIndicators(lastInd, kd.length - 1) };
  }
  return {
    setData, patchLiveBar, setExtraLines, setPreviewLine, clearPreviewLine, setHideCostPill, setHelperHover, setTimeFormatter, applyTheme, fitDefaultBars,
    resize: () => applySize(false), getRightAxisWidth, getMainPaneHeight: () => { const hs = paneHeightsNow(); return hs?.[0] > 24 ? hs[0] : (containerEl.clientHeight || 360); },
    setChipDailyData(code, payload) { if (code !== curCode) return; chipDailyKd = Array.isArray(payload?.bars) ? toKLineData(payload.bars, null) : null; chipDailyMeta = payload?.chips_meta || null; chipCache = null; queueChipsRedraw(); },
    setTianyanData(code, payload, loading) { if (code !== curCode) return; tianyanPayload = payload || null; tianyanLoading = !!loading; if (kd.length && lastInd) { const s = settingsOf().sub || {}; lastInd.tianyan = resolveTianyanSeries(kd, tianyanPayload, { code: curCode, period: curPeriod, mode: s.tianyanP?.mode, periodN: s.tianyanP?.period, l2Loading: tianyanLoading }); subPool.get('tianyan')?.update(lastInd); syncTianyanFloor(lastInd); syncSubLeg(); } },
    setTrades(t) { rawTrades = Array.isArray(t) ? t : (Array.isArray(t?.points) ? t.points : []); refreshTradesPrim(); },
    setXdxr(e) { rawXdxr = Array.isArray(e) ? e : (Array.isArray(e?.events) ? e.events : []); refreshXdxrPrim(); },
    setAnchorDate(d8) { anchorDate8 = d8 ? d8Of(d8) : null; positionAnchor(); },
    toggleAlertLine(dpId, force) { if (!dpId) return; const k = String(dpId); alertOpenMap[k] = typeof force === 'boolean' ? force : (alertOpenMap[k] === false); syncHelperPrim(); },
    resetView: () => fitDefaultBars(), getIndicatorsAt: (idx) => buildCandleHudIndicators(lastInd, idx), getLastPrice: () => (kd.length ? kd[kd.length - 1].close : null),
    priceAtY: (y) => sCandle?.coordinateToPrice(y) ?? null, yOfPrice: (p) => sCandle?.priceToCoordinate(p) ?? null, timeAtX: (x) => chart?.timeScale().coordinateToTime(x) ?? null,
    hitTestHelper: (y, x) => helperPrim.hitTest(y, 8, x), getLcHandle: () => ({ chart, candleSeries: sCandle, bars: kd, containerEl }),
    destroy() {
      if (destroyed) return;
      destroyed = true; galaxyTicker.destroy(); rafStop(applyRaf); rafStop(chipsRaf); rafStop(roRaf); clearTimeout(chipsTimer); unsubStore();
      if (ro) safe(() => ro.disconnect()); elEvs.forEach(([ev, fn]) => containerEl.removeEventListener(ev, fn));
      if (doc) { doc.removeEventListener('dblclick', onDblClick, true); doc.removeEventListener('pointerdown', onDocDown, true); doc.removeEventListener('pointerup', onDocUp, true); } else containerEl.removeEventListener('dblclick', onDblClick);
      chipsCanvas?.parentNode?.removeChild(chipsCanvas); anchorEl?.parentNode?.removeChild(anchorEl); subLeg.destroy(); safe(() => chart.remove());
    },
  };
}
