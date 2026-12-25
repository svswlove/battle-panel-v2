/** K线 v2 工作台扩展组装器、辅助线合成器与回放单飞合并节流器。 */
import { createTempOverride } from './temp_override.js?v=0.9.72';
import { createAlertsBar } from './alerts_bar.js?v=0.9.72';
import { createNewsBulb } from './news_bulb.js?v=0.9.72';
import { createDnaOverlay } from './dna_overlay.js?v=0.9.72';
import { createArenaMarksAddon } from './arena_marks.js?v=0.9.72';
import { mountQuoteDrawer } from './drawer_quote.js?v=0.9.72';
import { mountScoreDrawer } from './drawer_score.js?v=0.9.72';
import { mountF10Drawer } from './drawer_f10.js?v=0.9.72';
import { mountOrderDrawer } from './drawer_order.js?v=0.9.72';
import { mountOverviewPanel } from './split_info.js?v=0.9.72';
import { canDragHelperLine, isHelperLineLocked } from './helper_line_drag.js?v=0.9.72';
import { isCandlePeriod } from './store.js?v=0.9.72';
import { canFetchTianyanL2, normalizeTianyanMode } from './tianyan_calc.js?v=0.9.72';
import { lsGet, lsSet, num } from './theme.js?v=0.9.72';

const SPLIT_DEF = Object.freeze({ lr: 0.58, rv: 0.46, tb: 0.45 });

export function resolvePrimaryCost(ctx) {
  const { state, lastTrades, lastOrderCtx, externalCost } = ctx || {};
  if (externalCost && num(externalCost.price) > 0) return { price: Number(externalCost.price), qty: Math.max(0, Math.floor(Number(externalCost.qty) || 0)), availableQty: Math.max(0, Math.floor(Number(externalCost.availableQty ?? externalCost.qty) || 0)), label: externalCost.label || '成本' };
  const pos = state?.code ? lastOrderCtx?.account?.positions?.[state.code] : null;
  const posC = num(pos?.cost_price) > 0 ? Number(pos.cost_price) : null, paperC = num(lastTrades?.cost?.paper) > 0 ? Number(lastTrades.cost.paper) : null, liveC = num(lastTrades?.cost?.live) > 0 ? Number(lastTrades.cost.live) : null;
  const price = posC || paperC || liveC; if (!(price > 0)) return null;
  const qty = pos ? Math.max(0, Math.floor(Number(pos.qty) || 0)) : 0;
  return { price, qty, availableQty: num(pos?.available_qty) != null ? Math.max(0, Math.floor(Number(pos.available_qty))) : qty, label: (!posC && !paperC && liveC) ? '实盘成本' : '成本' };
}
export function buildHelperLines(ctx) {
  const { state, lastTrades, lastOrderCtx, lastAlerts, externalCost, externalExtraLines, addons } = ctx || {};
  const st = state || {}, t = st.settings?.tools || {}, mk = st.marks || {}, lines = [];
  if (t.cost || mk.cost) {
    if (externalCost && num(externalCost.price) > 0) { const p = Number(externalCost.price); lines.push({ id: 'cost:ext', kind: 'cost', price: p, label: `${externalCost.label || '成本'} ${p.toFixed(2)}` }); }
    else {
      const cost = lastTrades?.cost, pos = st.code ? lastOrderCtx?.account?.positions?.[st.code] : null;
      const pPaper = num(pos?.cost_price) > 0 ? Number(pos.cost_price) : (num(cost?.paper) > 0 ? Number(cost.paper) : null);
      if (pPaper > 0) lines.push({ id: 'cost:paper', kind: 'cost', price: pPaper, label: `成本 ${pPaper.toFixed(2)}` });
      if (num(cost?.live) > 0) { const pLive = Number(cost.live); lines.push({ id: 'cost:live', kind: 'cost', price: pLive, label: `实盘成本 ${pLive.toFixed(2)}`, forcePill: pPaper > 0 }); }
    }
  }
  if (lastOrderCtx && mk.order !== false) (lastOrderCtx.orders || []).filter((o) => o.ts_code === st.code && (o.status === 'REPORTED' || o.status === 'PARTIAL') && num(o.limit_price) > 0).forEach((o) => {
    const p = Number(o.limit_price), isBuy = String(o.side || '').toUpperCase() === 'BUY', remQty = Math.max(0, (Number(o.qty) || 0) - (Number(o.filled_qty) || 0)) || Math.max(100, Number(o.qty) || 100);
    lines.push({ id: `ord:${o.paper_order_id || p}`, kind: 'order', side: isBuy ? 'buy' : 'sell', price: p, label: `${isBuy ? '委买 ' : '委卖 '}${p.toFixed(2)}`, order_id: o.paper_order_id || '', qty: remQty, order_type: o.order_type || 'limit' });
  });
  if (lastOrderCtx && (t.tpsl || mk.cond)) (lastOrderCtx.conditions || []).filter((c) => c.code === st.code && c.status === 'ACTIVE' && num(c.trigger?.price) > 0).forEach((c) => {
    const p = Number(c.trigger.price), tp = ['take_profit', 'breakout_buy', 'rebound_buy'].includes(c.type), sl = ['stop_loss', 'trailing_sell', 'breakeven_stop'].includes(c.type);
    lines.push({ id: `cond:${c.cond_id || p}`, kind: 'tpsl', condType: c.type, side: tp ? 'tp' : (sl ? 'sl' : ''), price: p, label: `${c.type === 'take_profit' ? '止盈 ' : (c.type === 'stop_loss' ? '止损 ' : '条件 ')}${p.toFixed(2)}`, cond_id: c.cond_id || '', qty: Math.max(100, Number(c.qty) || 100), order_type: c.order_type || 'market', confirm_count: c.confirm_count, valid_until: c.valid_until, buffer_atr: c.buffer_atr });
  });
  if (t.alerts !== false && Array.isArray(lastAlerts)) lastAlerts.filter((a) => a?.kind === 'price' && num(a.price) > 0 && a.enabled).forEach((a) => {
    const p = Number(a.price);
    lines.push({ id: `alert:${a.dp_id || p}`, kind: 'alert', price: p, label: `${a.op === '>' ? '突破 ' : '跌破 '}${p.toFixed(2)}`, dp_id: a.dp_id || '', raw_kind: a.raw_kind || (a.op === '>' ? 'PRICE_ABOVE' : 'PRICE_BELOW'), op: a.op || (a.raw_kind === 'PRICE_ABOVE' ? '>' : '<'), visible: addons ? addons.isAlertVisible(a.dp_id) : true });
  });
  (Array.isArray(externalExtraLines) ? externalExtraLines : []).forEach((ln, idx) => { if (ln && num(ln.price) > 0) lines.push({ id: `ext:${idx}`, ...ln }); });
  const draggingId = ctx?.draggingLineId ? String(ctx.draggingLineId) : '';
  return lines.map((ln) => { const locked = isHelperLineLocked(st, ln); return { ...ln, visible: (draggingId && String(ln.id) === draggingId) ? false : (ln.visible !== false), locked, draggable: !locked && canDragHelperLine(ln) }; });
}
export function createLatestRunner(taskFn) {
  let running = false, queued = false, lastArg = null, hasArg = false;
  async function pump() { if (running) return; running = true; try { while (queued) { queued = false; const arg = hasArg ? lastArg : undefined; hasArg = false; lastArg = null; await taskFn(arg); } } finally { running = false; } }
  return { trigger(arg) { lastArg = arg; hasArg = true; queued = true; return pump(); }, cancel() { queued = false; hasArg = false; lastArg = null; } };
}
export function mountRightDrawers(opts) {
  const { chrome, store, dataCache, customDrawerCfg, openSectorChip, handlePickOrder, setPreviewAll, onOrderPreview, onOrderClearPreview, onOrderData, getLastPrice } = opts || {};
  const noop = () => {}, stub = { refresh: () => Promise.resolve(), prefill: noop, setExternalPrice: noop, setBoards: noop, setLiveQuote: noop, getOrderHeaders: () => ({}), syncFallbackPrice: () => false, resetTempLedger: noop, unmount: noop };
  if (customDrawerCfg) return { overview: stub, quote: stub, score: stub, f10: stub, order: stub };
  const p = chrome.els.panels;
  return {
    overview: mountOverviewPanel(p.overview, store, dataCache, { onOpenSector: openSectorChip, onSwitchTab: (tab) => store.setRightDrawerTab(tab) }),
    quote: mountQuoteDrawer(p.quote, store, dataCache, { onPickPrice: handlePickOrder }), score: mountScoreDrawer(p.score, store, dataCache), f10: mountF10Drawer(p.f10, store, dataCache),
    order: mountOrderDrawer(p.order, store, dataCache, { onPreviewPrice: onOrderPreview || setPreviewAll, onClearPreview: onOrderClearPreview || (() => setPreviewAll(null, null, '')), onToast: (m, k) => chrome.showToast(m, k), onDataChanged: (ctx) => onOrderData?.(ctx), getLastPrice }),
  };
}
export function bindSplitLayout(opts) {
  const { chrome, stNow, keepSplitDrawer } = opts || {}, { candlePane, splitRight, splitInfo, intradayPane, resizer, vResizer, stage } = chrome.els;
  let focusedPane = 'candle', splitDrag = null;
  const readR = (lay) => { const r = Number(lsGet(`v2.kline.splitRatio.${lay}`)); return (Number.isFinite(r) && r >= 0.22 && r <= 0.76) ? r : (SPLIT_DEF[lay] || 0.5); };
  const saveR = (lay, r) => lsSet(`v2.kline.splitRatio.${lay}`, r.toFixed(4));
  const updatePaneFocusUi = () => { const sp = stNow().viewMode === 'split'; intradayPane.classList.toggle('is-focused', sp && focusedPane === 'intraday'); candlePane.classList.toggle('is-focused', sp && focusedPane === 'candle'); };
  const applySplitRatio = () => {
    const st = stNow();
    if (st.viewMode !== 'split') { [candlePane, splitRight, splitInfo, intradayPane].forEach((el) => { el.style.flex = ''; }); return updatePaneFocusUi(); }
    candlePane.style.flex = `0 0 ${(readR(st.splitLayout === 'tb' ? 'tb' : 'lr') * 100).toFixed(2)}%`; splitRight.style.flex = intradayPane.style.flex = '1 1 0';
    splitInfo.style.flex = keepSplitDrawer ? '0 0 0' : `0 0 ${(readR('rv') * 100).toFixed(2)}%`; updatePaneFocusUi();
  };
  const startDrag = (el, layout) => (ev) => { if (ev.button !== 0 || stNow().viewMode !== 'split') return; ev.preventDefault(); splitDrag = { layout: layout || (stNow().splitLayout === 'tb' ? 'tb' : 'lr'), el }; el.classList.add('is-drag'); try { el.setPointerCapture(ev.pointerId); } catch {} };
  const onResMove = (ev) => {
    if (!splitDrag) return;
    if (splitDrag.layout === 'rv') { const rect = splitRight.getBoundingClientRect(); splitDrag.ratio = Math.max(0.22, Math.min(0.72, (ev.clientY - rect.top) / Math.max(1, rect.height))); splitInfo.style.flex = `0 0 ${(splitDrag.ratio * 100).toFixed(2)}%`; }
    else { const rect = stage.getBoundingClientRect(); splitDrag.ratio = Math.max(0.28, Math.min(0.76, splitDrag.layout === 'tb' ? ((ev.clientY - rect.top) / Math.max(1, rect.height)) : ((ev.clientX - rect.left) / Math.max(1, rect.width)))); candlePane.style.flex = `0 0 ${(splitDrag.ratio * 100).toFixed(2)}%`; }
  };
  const onResUp = (ev) => { if (!splitDrag) return; const { layout, ratio, el } = splitDrag; splitDrag = null; el.classList.remove('is-drag'); try { el.releasePointerCapture(ev.pointerId); } catch {} if (ratio != null) saveR(layout, ratio); };
  const offs = [], bind = (el, ev, fn) => { el.addEventListener(ev, fn); offs.push(() => el.removeEventListener(ev, fn)); };
  [[resizer, null, () => { const l = stNow().splitLayout === 'tb' ? 'tb' : 'lr'; saveR(l, SPLIT_DEF[l]); applySplitRatio(); }], [vResizer, 'rv', () => { saveR('rv', SPLIT_DEF.rv); applySplitRatio(); }]].forEach(([el, lay, dbl]) => { bind(el, 'pointerdown', startDrag(el, lay)); bind(el, 'pointermove', onResMove); bind(el, 'pointerup', onResUp); bind(el, 'dblclick', dbl); });
  bind(intradayPane, 'pointerdown', () => { if (stNow().viewMode === 'split') { focusedPane = 'intraday'; updatePaneFocusUi(); } });
  bind(candlePane, 'pointerdown', () => { if (stNow().viewMode === 'split') { focusedPane = 'candle'; updatePaneFocusUi(); } });
  return { applySplitRatio, updatePaneFocusUi, toggleFocus: () => { focusedPane = focusedPane === 'intraday' ? 'candle' : 'intraday'; updatePaneFocusUi(); }, cleanup: () => offs.splice(0).forEach((fn) => { try { fn(); } catch {} }) };
}
export function bindSimClockRefresh(opts) {
  const { win, chrome, dataCache, drawers, stNow, isDestroyed, loadCurrent, resetHistToday, skip } = opts || {};
  if (!win?.addEventListener || skip) return () => {};
  const runner = createLatestRunner(async (detail) => {
    let st = stNow(); if (isDestroyed() || !st.open || !st.code || st.viewMode === 'compare') return;
    const sameDay = detail?.dateChanged === false && !detail.revealChanged;
    if (!sameDay && detail?.session && st.intradayDate && !st.settings?.tools?.splitDateLock && typeof resetHistToday === 'function') {
      resetHistToday(); st = stNow();
    }
    if (sameDay) dataCache.invalidateLive?.(st.code); else dataCache.invalidate?.(st.code);
    await loadCurrent({ soft: true, softLive: true });
    if (st.rightDrawerOpen || st.viewMode === 'split') { if (st.rightDrawerTab === 'overview') drawers.overview.refresh(false); else if (st.rightDrawerTab === 'quote') drawers.quote.refresh(false); else if (st.rightDrawerTab === 'order') drawers.order.refresh(false); else if (st.rightDrawerTab === 'f10' && !sameDay) drawers.f10.refresh(false); }
  });
  const onSimClock = (ev) => { chrome.syncAll(); const st = stNow(); if (!isDestroyed() && st.open && st.viewMode !== 'compare') { const detail = ev?.detail || null; detail?._track?.(runner.trigger(detail)); } };
  win.addEventListener('panel:sim-clock-change', onSimClock);
  return () => { runner.cancel(); win.removeEventListener('panel:sim-clock-change', onSimClock); };
}
export function buildHostApi(d) {
  const interacting = () => Boolean(d.isInteracting ? d.isInteracting() : (d.overlayDrag?.isActive?.() || d.overlays?.isMenuOpen?.()));
  return {
    getStore: () => d.store, setCode: (code, name, o) => (!d.stNow().open ? d.open({ code, name, ...(o || {}) }) : d.store.switchStock(code, name, o)),
    setPeriod: (p, po) => d.selectPeriod(p, po), setViewMode: (m, lay) => d.store.setViewMode(m, lay), setTrades: (tr) => d.applyExternalTrades(tr), setExtraLines: (lns) => d.applyExternalLines(lns),
    setPreviewLine: (p, side, lbl) => { if (!interacting()) d.setPreviewAll(p, side, lbl); }, isInteracting: interacting, setHeaderMeta: (meta) => d.chrome.setHeaderMeta(meta),
    setBlindMask: (on, meta) => d.setBlindMask(on, meta), setCostOverlay: (info) => d.applyExternalCost(info), setTimeFormatter: (fn, tickFn) => d.applyTimeFormatter(fn, tickFn),
    refresh: (soft) => { const st = d.stNow(); if (!st.open) return Promise.resolve(); if (soft === false || (soft && typeof soft === 'object' && soft.soft === false)) return d.refresh(true); d.dataCache.invalidateLive?.(st.code); return d.loadCurrent({ soft: true, softLive: true, ...(soft && typeof soft === 'object' ? soft : {}) }); },
    resetView: () => d.candleChart.resetView(), showToast: (m, k) => d.chrome.showToast(m, k),
  };
}
export function createNoopHost(store) {
  const noop = () => {}, api = { getStore: () => store, setCode: noop, setPeriod: noop, setViewMode: noop, setTrades: noop, setExtraLines: noop, setPreviewLine: noop, isInteracting: () => false, setHeaderMeta: noop, setBlindMask: noop, setCostOverlay: noop, setTimeFormatter: noop, refresh: () => Promise.resolve(), resetView: noop, showToast: noop };
  return { ...api, open: noop, close: noop, mountEmbedded: noop, destroy: noop, getChrome: () => null, api };
}
export function fetchCandleProgressive(dataCache, code, period, opts, handlers) {
  const o = opts || {}, h = handlers || {}, incMf = !!o.includeMf, incCm = !!o.includeChipsMeta, fullOpts = { limit: o.limit, includeMf: incMf, includeChipsMeta: incCm, mfLookback: o.mfLookback };
  const splitMf = incMf && period === 'd' && !o.isTi && !o.soft && !o.force && !dataCache.hasCandle?.(code, period, fullOpts);
  const reqMf = !splitMf && incMf, mainKey = `${code}|${period}|${reqMf ? 1 : 0}|${incCm ? 1 : 0}`, fullKey = `${code}|${period}|1|${incCm ? 1 : 0}`;
  return dataCache.getCandle(code, period, { ...fullOpts, includeMf: reqMf, scope: 'main', force: !!o.force, softLive: !!o.softLive, onRevalidate: (fresh) => h.onRevalidate?.(fresh, mainKey) }).then((data) => {
    if (splitMf && (typeof h.onMain !== 'function' || h.onMain(data, mainKey) !== false)) dataCache.getCandle(code, period, { ...fullOpts, includeMf: true, scope: 'main_aux' }).then((fd) => h.onMf?.(fd, fullKey)).catch(() => {});
    else if (!splitMf) h.onMain?.(data, mainKey);
    return data;
  });
}
export function createHostAddons(deps) {
  const { store, chrome, candleChart, intradayChart, overlays, dataCache, onSyncExtraLines, initialBlindMask, skipRemoteAddons } = deps || {};
  let blindMask = !!initialBlindMask, tySeq = 0, tyLoadedKey = '', tyLoadedData = null;
  const tempOv = createTempOverride(store), cleanups = [];
  const alertsBar = createAlertsBar(store, chrome, candleChart, { onVisibilityChange: () => onSyncExtraLines?.(), onDeleteAlert: (dpId) => overlays?.delAlert?.(dpId) });
  const newsBulb = createNewsBulb(store, chrome, candleChart), dnaOverlay = createDnaOverlay(store, chrome, candleChart, dataCache), arenaMarks = createArenaMarksAddon(store, chrome, candleChart, { intradayChart }), mods = [alertsBar, newsBulb, dnaOverlay, arenaMarks];
  const resetTy = () => { tySeq += 1; tyLoadedKey = ''; tyLoadedData = null; dataCache?.abortScope?.('tianyan'); };
  if (blindMask || skipRemoteAddons) { newsBulb.setMarkersEnabled?.(false); alertsBar.setMasterVisible?.(false); arenaMarks.setBlindMuted?.(true); }
  function syncTianyan(force) {
    const st = store?.get?.(); if (!st?.open || !st.code) return;
    if (force && !blindMask && !skipRemoteAddons) arenaMarks.onStockChange(st.code);
    if (blindMask) { candleChart?.setTianyanData?.(st.code, null, false); return; }
    const sub = st.settings?.sub || {}, wantTy = Boolean(sub.tianyan || st.settings?.tools?.tianyanFloor), mode = normalizeTianyanMode(sub.tianyanP?.mode);
    const cPeriod = isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd'), loadedRecs = tyLoadedKey.startsWith(`${st.code}|`) ? (Number(tyLoadedKey.split('|')[1]) || 0) : 0;
    if (!wantTy || mode === 'kline' || !canFetchTianyanL2(st.code, cPeriod) || !dataCache?.getTianyan) { candleChart?.setTianyanData?.(st.code, loadedRecs > 0 ? tyLoadedData : null, false); return; }
    const wantRecs = (candleChart?.getLcHandle?.()?.bars?.length || 0) > 680 ? 1400 : 700, key = `${st.code}|${wantRecs}`;
    if (!force && tyLoadedData && loadedRecs >= wantRecs) { candleChart?.setTianyanData?.(st.code, tyLoadedData, false); return; }
    const seq = ++tySeq, codeAt = st.code; candleChart?.setTianyanData?.(codeAt, loadedRecs > 0 ? tyLoadedData : null, true);
    dataCache.getTianyan(codeAt, { records: wantRecs, scope: 'tianyan', force: !!force }).then((res) => { if (seq === tySeq && store?.get?.()?.code === codeAt) { tyLoadedKey = key; tyLoadedData = res || null; candleChart?.setTianyanData?.(codeAt, tyLoadedData, false); } }).catch((err) => { if (err?.name !== 'AbortError' && seq === tySeq && store?.get?.()?.code === codeAt) candleChart?.setTianyanData?.(codeAt, null, false); });
  }
  if (store?.on) cleanups.push(store.on('stock:change', (info) => { resetTy(); if (info?.code && !blindMask && !skipRemoteAddons) { newsBulb.onStockChange(info.code); dnaOverlay.onStockChange(info.code); arenaMarks.onStockChange(info.code); } }), store.on(['settings', 'period:change'], () => syncTianyan(false)));
  try { const chart = candleChart?.getLcHandle?.()?.chart; if (chart?.subscribeClick) { const onClick = (p) => { if (p?.point && !blindMask) { newsBulb.onChartClick(p.point.x, p.point.y); dnaOverlay.onChartClick(p.point.x, p.point.y); } }; chart.subscribeClick(onClick); cleanups.push(() => { try { chart.unsubscribeClick(onClick); } catch {} }); } } catch {}
  return {
    resolveOpen: (opt) => tempOv.resolveOpen(opt), isAlertVisible: (dpId) => alertsBar.isPriceLineVisible(dpId),
    hitTestMaTag: (x, y) => (blindMask ? null : alertsBar.hitTestMaTag(x, y)), setAlerts: (list) => alertsBar.setAlerts(list), syncTianyan,
    setBlindMask(on) {
      blindMask = !!on;
      if (blindMask) { resetTy(); candleChart?.setTianyanData?.(store?.get?.()?.code || '', null, false); mods.forEach((m) => m.close()); newsBulb.setMarkersEnabled?.(false); alertsBar.setMasterVisible?.(false); arenaMarks.setBlindMuted?.(true); }
      else { arenaMarks.setBlindMuted?.(!!skipRemoteAddons); if (!skipRemoteAddons) { newsBulb.setMarkersEnabled?.(true); alertsBar.setMasterVisible?.(true); const c = store?.get?.()?.code; if (c) { newsBulb.onStockChange(c); dnaOverlay.onStockChange(c); arenaMarks.onStockChange(c); } } syncTianyan(false); }
    },
    onCandleData(bars, ind) { alertsBar.setCandleContext(bars, ind); newsBulb.onCandleData(blindMask ? [] : bars); dnaOverlay.onCandleData(blindMask ? [] : bars); arenaMarks.onCandleData(blindMask ? [] : bars); syncTianyan(false); },
    onCrosshair(info) { const x = (!info || blindMask) ? null : info.x, y = (!info || blindMask) ? null : info.y; newsBulb.onCrosshairMove(x, y); dnaOverlay.onCrosshairMove(x, y); arenaMarks.onCrosshairMove(x, y); },
    onIntraCrosshair(info) { const x = (!info || blindMask) ? null : info.x, y = (!info || blindMask) ? null : info.y; arenaMarks.onIntraCrosshairMove?.(x, y); },
    isPopoverOpen: () => mods.some((m) => m.isOpen()), closePopovers: () => { const was = mods.some((m) => m.isOpen()); mods.forEach((m) => m.close()); return was; },
    applyTheme: () => mods.forEach((m) => m.applyTheme()),
    onClose: () => { tySeq += 1; dataCache?.abortScope?.('tianyan'); mods.forEach((m) => m.close()); tempOv.onClose(); },
    destroy: () => { tySeq += 1; dataCache?.abortScope?.('tianyan'); cleanups.splice(0).forEach((fn) => { try { fn(); } catch {} }); mods.forEach((m) => m.destroy()); },
  };
}
