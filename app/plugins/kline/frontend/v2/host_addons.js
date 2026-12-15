/**
 * K线 v2 工作台扩展组装器、克制辅助线合成器与回放单飞合并节流器（纯 ESM，零裸色值，Node 可导入）。
 * 统一挂载 temp_override、alerts_bar、news_bulb、dna_overlay，支持双盲遮罩即时显隐与零 sim 耦合。
 */

import { createTempOverride } from './temp_override.js?v=0.9.72';
import { createAlertsBar } from './alerts_bar.js?v=0.9.72';
import { createNewsBulb } from './news_bulb.js?v=0.9.72';
import { createDnaOverlay } from './dna_overlay.js?v=0.9.72';
import { mountQuoteDrawer } from './drawer_quote.js?v=0.9.72';
import { mountScoreDrawer } from './drawer_score.js?v=0.9.72';
import { mountF10Drawer } from './drawer_f10.js?v=0.9.72';
import { mountOrderDrawer } from './drawer_order.js?v=0.9.72';
import { mountOverviewPanel } from './split_info.js?v=0.9.72';
import { canDragHelperLine, isHelperLineLocked } from './helper_line_drag.js?v=0.9.72';
import { isCandlePeriod } from './store.js?v=0.9.72';
import { canFetchTianyanL2, normalizeTianyanMode } from './tianyan_calc.js?v=0.9.72';

const SPLIT_DEF = Object.freeze({ lr: 0.58, rv: 0.46, tb: 0.45 });
const lsGet = (k) => { try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; } catch (e) { return null; } };
const lsSet = (k, v) => { try { if (typeof localStorage !== 'undefined') localStorage.setItem(k, String(v)); } catch (e) {} };

const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));

/** 解析当前标的的主持仓成本信息（供成本线渲染与拖拽止盈止损手柄共用，纯函数）。 */
export function resolvePrimaryCost(ctx) {
  const { state, lastTrades, lastOrderCtx, externalCost } = ctx || {};
  if (externalCost && num(externalCost.price) > 0) {
    return {
      price: Number(externalCost.price),
      qty: Math.max(0, Math.floor(Number(externalCost.qty) || 0)),
      availableQty: Math.max(0, Math.floor(Number(externalCost.availableQty ?? externalCost.qty) || 0)),
      label: externalCost.label || '成本',
    };
  }
  const code = state?.code || '';
  const pos = code && lastOrderCtx?.account?.positions ? lastOrderCtx.account.positions[code] : null;
  const posCost = pos && num(pos.cost_price) > 0 ? Number(pos.cost_price) : null;
  const trCost = lastTrades?.cost || null;
  const paperC = trCost && num(trCost.paper) > 0 ? Number(trCost.paper) : null;
  const liveC = trCost && num(trCost.live) > 0 ? Number(trCost.live) : null;
  const price = posCost || paperC || liveC;
  if (!(price > 0)) return null;
  const qty = pos ? Math.max(0, Math.floor(Number(pos.qty) || 0)) : 0;
  const avail = pos && num(pos.available_qty) != null ? Math.max(0, Math.floor(Number(pos.available_qty))) : qty;
  const label = (!posCost && !paperC && liveC) ? '实盘成本' : '成本';
  return { price, qty, availableQty: avail, label };
}

/** 构建克制、主题一致的辅助线列表（成本 / 委托 / 止盈止损 / 预警 / 外部注入线，纯函数）。 */
export function buildHelperLines(ctx) {
  const { state, lastTrades, lastOrderCtx, lastAlerts, externalCost, externalExtraLines, addons } = ctx || {};
  const st = state || {}, t = st.settings?.tools || {}, mk = st.marks || {}, lines = [];
  const showCost = !!(t.cost || mk.cost);
  const showOrder = mk.order !== false;
  const showTpsl = !!(t.tpsl || mk.cond);
  const showAlerts = t.alerts !== false;

  if (showCost) {
    if (externalCost && num(externalCost.price) > 0) {
      const p = Number(externalCost.price);
      lines.push({ id: 'cost:ext', kind: 'cost', price: p, label: (externalCost.label || '成本') + ' ' + p.toFixed(2) });
    } else {
      const cost = lastTrades?.cost;
      const pos = st.code && lastOrderCtx?.account?.positions ? lastOrderCtx.account.positions[st.code] : null;
      const pPaper = (pos && num(pos.cost_price) > 0) ? Number(pos.cost_price) : (cost && num(cost.paper) > 0 ? Number(cost.paper) : null);
      if (pPaper > 0) lines.push({ id: 'cost:paper', kind: 'cost', price: pPaper, label: '成本 ' + pPaper.toFixed(2) });
      if (cost && num(cost.live) > 0) {
        const pLive = Number(cost.live);
        lines.push({ id: 'cost:live', kind: 'cost', price: pLive, label: '实盘成本 ' + pLive.toFixed(2), forcePill: pPaper > 0 });
      }
    }
  }
  if (lastOrderCtx && (showOrder || showTpsl)) {
    if (showOrder) {
      (lastOrderCtx.orders || []).filter((o) => o.ts_code === st.code && (o.status === 'REPORTED' || o.status === 'PARTIAL') && num(o.limit_price) > 0)
        .forEach((o) => {
          const p = Number(o.limit_price);
          const isBuy = String(o.side || '').toUpperCase() === 'BUY';
          const remQty = Math.max(0, (Number(o.qty) || 0) - (Number(o.filled_qty) || 0)) || Math.max(100, Number(o.qty) || 100);
          lines.push({
            id: 'ord:' + (o.paper_order_id || p), kind: 'order', side: isBuy ? 'buy' : 'sell', price: p,
            label: (isBuy ? '委买 ' : '委卖 ') + p.toFixed(2),
            order_id: o.paper_order_id || '', qty: remQty, order_type: o.order_type || 'limit',
          });
        });
    }
    if (showTpsl) {
      (lastOrderCtx.conditions || []).filter((c) => c.code === st.code && c.status === 'ACTIVE' && num(c.trigger?.price) > 0)
        .forEach((c) => {
          const p = Number(c.trigger.price);
          const tp = c.type === 'take_profit' || c.type === 'breakout_buy' || c.type === 'rebound_buy';
          const sl = c.type === 'stop_loss' || c.type === 'trailing_sell' || c.type === 'breakeven_stop';
          const pfx = c.type === 'take_profit' ? '止盈 ' : (c.type === 'stop_loss' ? '止损 ' : '条件 ');
          lines.push({
            id: 'cond:' + (c.cond_id || p), kind: 'tpsl', condType: c.type, side: tp ? 'tp' : (sl ? 'sl' : ''), price: p,
            label: pfx + p.toFixed(2),
            cond_id: c.cond_id || '', qty: Math.max(100, Number(c.qty) || 100), order_type: c.order_type || 'market',
            confirm_count: c.confirm_count, valid_until: c.valid_until, buffer_atr: c.buffer_atr,
          });
        });
    }
  }
  if (showAlerts && Array.isArray(lastAlerts) && lastAlerts.length) {
    lastAlerts.filter((a) => a && a.kind === 'price' && num(a.price) > 0 && a.enabled)
      .forEach((a) => {
        const p = Number(a.price);
        lines.push({
          id: 'alert:' + (a.dp_id || p), kind: 'alert', price: p,
          label: (a.op === '>' ? '突破 ' : '跌破 ') + p.toFixed(2),
          dp_id: a.dp_id || '', raw_kind: a.raw_kind || (a.op === '>' ? 'PRICE_ABOVE' : 'PRICE_BELOW'),
          op: a.op || (a.raw_kind === 'PRICE_ABOVE' ? '>' : '<'),
          visible: addons ? addons.isAlertVisible(a.dp_id) : true,
        });
      });
  }
  if (Array.isArray(externalExtraLines) && externalExtraLines.length) {
    externalExtraLines.forEach((ln, idx) => {
      if (ln && num(ln.price) > 0) lines.push(Object.assign({ id: 'ext:' + idx }, ln));
    });
  }
  const draggingId = ctx?.draggingLineId ? String(ctx.draggingLineId) : '';
  return lines.map((ln) => {
    const locked = isHelperLineLocked(st, ln);
    const vis = (draggingId && String(ln.id) === draggingId) ? false : (ln.visible !== false);
    return Object.assign({}, ln, { visible: vis, locked, draggable: !locked && canDragHelperLine(ln) });
  });
}

/** 单飞最新优先合并节流器（供回放 1m 高速步进零堆积使用，永不丢尾帧）。 */
export function createLatestRunner(taskFn) {
  let running = false;
  let queued = false;
  let lastArg = null;
  let hasArg = false;
  async function pump() {
    if (running) return;
    running = true;
    try {
      while (queued) {
        queued = false;
        const arg = hasArg ? lastArg : undefined;
        hasArg = false; lastArg = null;
        await taskFn(arg);
      }
    } finally {
      running = false;
    }
  }
  return {
    trigger(arg) { lastArg = arg; hasArg = true; queued = true; return pump(); },
    cancel() { queued = false; hasArg = false; lastArg = null; },
  };
}

/** 挂载右侧 5 抽屉（传入 customDrawer 时返回空桩，跳过全部轮询定时器）。 */
export function mountRightDrawers(opts) {
  const { chrome, store, dataCache, customDrawerCfg, openSectorChip, handlePickOrder, setPreviewAll, onOrderPreview, onOrderClearPreview, onOrderData, getLastPrice } = opts || {};
  const stub = { refresh: () => Promise.resolve(), prefill: () => {}, setExternalPrice: () => {}, setBoards: () => {}, setLiveQuote: () => {}, getOrderHeaders: () => ({}), syncFallbackPrice: () => false, resetTempLedger: () => {}, unmount: () => {} };
  if (customDrawerCfg) return { overview: stub, quote: stub, score: stub, f10: stub, order: stub };
  return {
    overview: mountOverviewPanel(chrome.els.panels.overview, store, dataCache, { onOpenSector: openSectorChip, onSwitchTab: (tab) => store.setRightDrawerTab(tab) }),
    quote: mountQuoteDrawer(chrome.els.panels.quote, store, dataCache, { onPickPrice: handlePickOrder }),
    score: mountScoreDrawer(chrome.els.panels.score, store, dataCache),
    f10: mountF10Drawer(chrome.els.panels.f10, store, dataCache),
    order: mountOrderDrawer(chrome.els.panels.order, store, dataCache, {
      onPreviewPrice: onOrderPreview || setPreviewAll,
      onClearPreview: onOrderClearPreview || (() => setPreviewAll(null, null, '')),
      onToast: (m, k) => chrome.showToast(m, k), onDataChanged: (ctx) => onOrderData?.(ctx),
      getLastPrice,
    }),
  };
}

/** 绑定分屏拖拽调节条与双面板焦点切换，返回 { applySplitRatio, updatePaneFocusUi, getFocused, toggleFocus, cleanup }。 */
export function bindSplitLayout(opts) {
  const { chrome, stNow, keepSplitDrawer } = opts || {};
  let focusedPane = 'candle';
  let splitDrag = null;
  const readR = (lay) => { const r = Number(lsGet('v2.kline.splitRatio.' + lay)); return (Number.isFinite(r) && r >= 0.22 && r <= 0.76) ? r : (SPLIT_DEF[lay] || 0.5); };
  const saveR = (lay, r) => lsSet('v2.kline.splitRatio.' + lay, r.toFixed(4));
  const updatePaneFocusUi = () => {
    const sp = stNow().viewMode === 'split';
    chrome.els.intradayPane.classList.toggle('is-focused', sp && focusedPane === 'intraday');
    chrome.els.candlePane.classList.toggle('is-focused', sp && focusedPane === 'candle');
  };
  const applySplitRatio = () => {
    const st = stNow();
    if (st.viewMode !== 'split') {
      chrome.els.candlePane.style.flex = ''; chrome.els.splitRight.style.flex = '';
      chrome.els.splitInfo.style.flex = ''; chrome.els.intradayPane.style.flex = '';
      return updatePaneFocusUi();
    }
    const rl = readR(st.splitLayout === 'tb' ? 'tb' : 'lr'), rv = readR('rv');
    chrome.els.candlePane.style.flex = '0 0 ' + (rl * 100).toFixed(2) + '%';
    chrome.els.splitRight.style.flex = '1 1 0';
    chrome.els.splitInfo.style.flex = keepSplitDrawer ? '0 0 0' : ('0 0 ' + (rv * 100).toFixed(2) + '%');
    chrome.els.intradayPane.style.flex = '1 1 0';
    updatePaneFocusUi();
  };
  const resizer = chrome.els.resizer, vResizer = chrome.els.vResizer;
  const onResDown = (ev) => { if (ev.button !== 0 || stNow().viewMode !== 'split') return; ev.preventDefault(); splitDrag = { layout: stNow().splitLayout === 'tb' ? 'tb' : 'lr', el: resizer }; resizer.classList.add('is-drag'); try { resizer.setPointerCapture(ev.pointerId); } catch (e) {} };
  const onVResDown = (ev) => { if (ev.button !== 0 || stNow().viewMode !== 'split') return; ev.preventDefault(); splitDrag = { layout: 'rv', el: vResizer }; vResizer.classList.add('is-drag'); try { vResizer.setPointerCapture(ev.pointerId); } catch (e) {} };
  const onResMove = (ev) => {
    if (!splitDrag) return;
    if (splitDrag.layout === 'rv') {
      const rect = chrome.els.splitRight.getBoundingClientRect();
      splitDrag.ratio = Math.max(0.22, Math.min(0.72, (ev.clientY - rect.top) / Math.max(1, rect.height)));
      chrome.els.splitInfo.style.flex = '0 0 ' + (splitDrag.ratio * 100).toFixed(2) + '%';
    } else {
      const rect = chrome.els.stage.getBoundingClientRect();
      const raw = splitDrag.layout === 'tb' ? ((ev.clientY - rect.top) / Math.max(1, rect.height)) : ((ev.clientX - rect.left) / Math.max(1, rect.width));
      splitDrag.ratio = Math.max(0.28, Math.min(0.76, raw));
      chrome.els.candlePane.style.flex = '0 0 ' + (splitDrag.ratio * 100).toFixed(2) + '%';
    }
  };
  const onResUp = (ev) => { if (!splitDrag) return; const { layout, ratio, el } = splitDrag; splitDrag = null; el.classList.remove('is-drag'); try { el.releasePointerCapture(ev.pointerId); } catch (e) {} if (ratio != null) saveR(layout, ratio); };
  const onResDbl = () => { const l = stNow().splitLayout === 'tb' ? 'tb' : 'lr'; saveR(l, SPLIT_DEF[l]); applySplitRatio(); };
  const onVResDbl = () => { saveR('rv', SPLIT_DEF.rv); applySplitRatio(); };
  const onIntraFocus = () => { if (stNow().viewMode === 'split') { focusedPane = 'intraday'; updatePaneFocusUi(); } };
  const onCandleFocus = () => { if (stNow().viewMode === 'split') { focusedPane = 'candle'; updatePaneFocusUi(); } };
  const offs = [];
  [['pointerdown', onResDown], ['pointermove', onResMove], ['pointerup', onResUp], ['dblclick', onResDbl]].forEach(([e, f]) => { resizer.addEventListener(e, f); offs.push(() => resizer.removeEventListener(e, f)); });
  [['pointerdown', onVResDown], ['pointermove', onResMove], ['pointerup', onResUp], ['dblclick', onVResDbl]].forEach(([e, f]) => { vResizer.addEventListener(e, f); offs.push(() => vResizer.removeEventListener(e, f)); });
  chrome.els.intradayPane.addEventListener('pointerdown', onIntraFocus);
  chrome.els.candlePane.addEventListener('pointerdown', onCandleFocus);
  offs.push(() => { chrome.els.intradayPane.removeEventListener('pointerdown', onIntraFocus); chrome.els.candlePane.removeEventListener('pointerdown', onCandleFocus); });
  return {
    applySplitRatio, updatePaneFocusUi,
    toggleFocus: () => { focusedPane = focusedPane === 'intraday' ? 'candle' : 'intraday'; updatePaneFocusUi(); },
    cleanup: () => offs.splice(0).forEach((fn) => { try { fn(); } catch (e) {} }),
  };
}

/** 监听 panel:sim-clock-change 驱动回放态零闪烁软刷新（单飞合并节流），返回取消订阅函数。 */
export function bindSimClockRefresh(opts) {
  const { win, chrome, dataCache, drawers, stNow, isDestroyed, loadCurrent, skip } = opts || {};
  if (!win || typeof win.addEventListener !== 'function' || skip) return () => {};
  const runner = createLatestRunner(async (detail) => {
    const st = stNow();
    if (isDestroyed() || !st.open || !st.code || st.viewMode === 'compare') return;
    const sameDay = detail && detail.dateChanged === false && !detail.revealChanged;
    if (sameDay) dataCache.invalidateLive?.(st.code);
    else dataCache.invalidate?.(st.code);
    await loadCurrent({ soft: true, softLive: true });
    if (st.rightDrawerOpen || st.viewMode === 'split') {
      if (st.rightDrawerTab === 'quote') drawers.quote.refresh(false);
      else if (st.rightDrawerTab === 'order') drawers.order.refresh(false);
      else if (st.rightDrawerTab === 'f10' && !sameDay) drawers.f10.refresh(false);
    }
  });
  const onSimClock = (ev) => {
    chrome.syncAll();
    const st = stNow();
    if (!isDestroyed() && st.open && st.viewMode !== 'compare') {
      const detail = ev?.detail || null;
      const p = runner.trigger(detail);
      detail?._track?.(p);
    }
  };
  win.addEventListener('panel:sim-clock-change', onSimClock);
  return () => { runner.cancel(); win.removeEventListener('panel:sim-clock-change', onSimClock); };
}

/** 构造通用嵌入式 hostApi（供 customDrawer 与外部调用方复用，零 sim 耦合）。 */
export function buildHostApi(d) {
  const interacting = () => Boolean(d.isInteracting ? d.isInteracting() : (d.overlayDrag?.isActive?.() || d.overlays?.isMenuOpen?.()));
  return {
    getStore: () => d.store,
    setCode: (code, name, o) => (!d.stNow().open ? d.open(Object.assign({ code, name }, o || {})) : d.store.switchStock(code, name, o)),
    setPeriod: (p, po) => d.selectPeriod(p, po),
    setViewMode: (m, lay) => d.store.setViewMode(m, lay),
    setTrades: (tr) => d.applyExternalTrades(tr),
    setExtraLines: (lns) => d.applyExternalLines(lns),
    setPreviewLine: (p, side, lbl) => { if (interacting()) return; d.setPreviewAll(p, side, lbl); },
    isInteracting: interacting,
    setHeaderMeta: (meta) => d.chrome.setHeaderMeta(meta),
    setBlindMask: (on, meta) => d.setBlindMask(on, meta),
    setCostOverlay: (info) => d.applyExternalCost(info),
    setTimeFormatter: (fn, tickFn) => d.applyTimeFormatter(fn, tickFn),
    refresh: (soft) => {
      const st = d.stNow(); if (!st.open) return Promise.resolve();
      if (soft === false) return d.refresh(true);
      if (soft && typeof soft === 'object') {
        if (soft.soft === false) return d.refresh(true);
        d.dataCache.invalidateLive?.(st.code);
        return d.loadCurrent(Object.assign({ soft: true, softLive: true }, soft));
      }
      d.dataCache.invalidateLive?.(st.code);
      return d.loadCurrent({ soft: true, softLive: true });
    },
    resetView: () => d.candleChart.resetView(),
    showToast: (m, k) => d.chrome.showToast(m, k),
  };
}

/** 构造 Node 无 DOM 环境下的完整空宿主桩（含全量 hostApi 签名）。 */
export function createNoopHost(store) {
  const noop = () => {};
  const api = {
    getStore: () => store, setCode: noop, setPeriod: noop, setViewMode: noop,
    setTrades: noop, setExtraLines: noop, setPreviewLine: noop, isInteracting: () => false, setHeaderMeta: noop,
    setBlindMask: noop, setCostOverlay: noop, setTimeFormatter: noop,
    refresh: () => Promise.resolve(), resetView: noop, showToast: noop,
  };
  return Object.assign({}, api, { open: noop, close: noop, mountEmbedded: noop, destroy: noop, getChrome: () => null, api });
}

export function fetchCandleProgressive(dataCache, code, period, opts, handlers) {
  const o = opts || {}, h = handlers || {};
  const incMf = !!o.includeMf, incCm = !!o.includeChipsMeta;
  const fullOpts = { limit: o.limit, includeMf: incMf, includeChipsMeta: incCm, mfLookback: o.mfLookback };
  const splitMf = incMf && period === 'd' && !o.isTi && !o.soft && !o.force
    && !(typeof dataCache.hasCandle === 'function' && dataCache.hasCandle(code, period, fullOpts));
  const reqMf = !splitMf && incMf;
  const mainKey = code + '|' + period + '|' + (reqMf ? 1 : 0) + '|' + (incCm ? 1 : 0);
  const fullKey = code + '|' + period + '|1|' + (incCm ? 1 : 0);
  return dataCache.getCandle(code, period, Object.assign({}, fullOpts, {
    includeMf: reqMf, scope: 'main', force: !!o.force, softLive: !!o.softLive,
    onRevalidate: (fresh) => { if (typeof h.onRevalidate === 'function') h.onRevalidate(fresh, mainKey); },
  })).then((data) => {
    const alive = typeof h.onMain === 'function' ? h.onMain(data, mainKey) !== false : true;
    if (splitMf && alive) {
      dataCache.getCandle(code, period, Object.assign({}, fullOpts, { includeMf: true, scope: 'main_aux' }))
        .then((fullData) => { if (typeof h.onMf === 'function') h.onMf(fullData, fullKey); })
        .catch(() => {});
    }
    return data;
  });
}

export function createHostAddons(deps) {
  const { store, chrome, candleChart, overlays, dataCache, onSyncExtraLines, initialBlindMask, skipRemoteAddons } = deps || {};
  let blindMask = !!initialBlindMask;
  let tySeq = 0; let tyLoadedKey = ''; let tyLoadedData = null;
  const tempOv = createTempOverride(store);
  const alertsBar = createAlertsBar(store, chrome, candleChart, {
    onVisibilityChange: () => onSyncExtraLines?.(),
    onDeleteAlert: (dpId) => overlays?.delAlert?.(dpId),
  });
  const newsBulb = createNewsBulb(store, chrome, candleChart);
  const dnaOverlay = createDnaOverlay(store, chrome, candleChart, dataCache);
  const cleanups = [];

  if (blindMask || skipRemoteAddons) {
    newsBulb.setMarkersEnabled?.(false);
    alertsBar.setMasterVisible?.(false);
  }

  function syncTianyan(force) {
    const st = store?.get?.();
    if (!st || !st.open || !st.code) return;
    if (blindMask) {
      candleChart?.setTianyanData?.(st.code, null, false);
      return;
    }
    const sub = st.settings?.sub || {};
    const tools = st.settings?.tools || {};
    const wantTianyan = Boolean(sub.tianyan || tools.tianyanFloor);
    const mode = normalizeTianyanMode(sub.tianyanP?.mode);
    const cPeriod = isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd');
    const loadedRecs = tyLoadedKey.startsWith(st.code + '|') ? (Number(tyLoadedKey.split('|')[1]) || 0) : 0;
    if (!wantTianyan || mode === 'kline' || !canFetchTianyanL2(st.code, cPeriod) || !dataCache?.getTianyan) {
      candleChart?.setTianyanData?.(st.code, loadedRecs > 0 ? tyLoadedData : null, false);
      return;
    }
    const barsLen = candleChart?.getLcHandle?.()?.bars?.length || 0;
    const wantRecs = barsLen > 680 ? 1400 : 700;
    const key = st.code + '|' + wantRecs;
    if (!force && tyLoadedData && loadedRecs >= wantRecs) {
      candleChart?.setTianyanData?.(st.code, tyLoadedData, false);
      return;
    }
    const seq = ++tySeq;
    const codeAt = st.code;
    candleChart?.setTianyanData?.(codeAt, loadedRecs > 0 ? tyLoadedData : null, true);
    dataCache.getTianyan(codeAt, { records: wantRecs, scope: 'tianyan', force: !!force }).then((res) => {
      if (seq !== tySeq || store?.get?.()?.code !== codeAt) return;
      tyLoadedKey = key; tyLoadedData = res || null;
      candleChart?.setTianyanData?.(codeAt, tyLoadedData, false);
    }).catch((err) => {
      if (err && err.name === 'AbortError') return;
      if (seq !== tySeq || store?.get?.()?.code !== codeAt) return;
      candleChart?.setTianyanData?.(codeAt, null, false);
    });
  }

  if (store && typeof store.on === 'function') {
    cleanups.push(store.on('stock:change', (info) => {
      tySeq += 1; tyLoadedKey = ''; tyLoadedData = null;
      dataCache?.abortScope?.('tianyan');
      if (info && info.code && !blindMask && !skipRemoteAddons) {
        newsBulb.onStockChange(info.code);
        dnaOverlay.onStockChange(info.code);
      }
    }));
    cleanups.push(store.on(['settings', 'period:change'], () => { syncTianyan(false); }));
  }

  try {
    const chart = candleChart?.getLcHandle?.()?.chart;
    if (chart && typeof chart.subscribeClick === 'function') {
      const onChartClick = (param) => {
        if (!param || !param.point || blindMask) return;
        newsBulb.onChartClick(param.point.x, param.point.y);
        dnaOverlay.onChartClick(param.point.x, param.point.y);
      };
      chart.subscribeClick(onChartClick);
      cleanups.push(() => { try { chart.unsubscribeClick(onChartClick); } catch (e) {} });
    }
  } catch (e) {}

  return {
    resolveOpen: (opt) => tempOv.resolveOpen(opt),
    isAlertVisible: (dpId) => alertsBar.isPriceLineVisible(dpId),
    hitTestMaTag: (x, y) => (blindMask ? null : alertsBar.hitTestMaTag(x, y)),
    setAlerts: (list) => alertsBar.setAlerts(list),
    setBlindMask(on) {
      blindMask = !!on;
      if (blindMask) {
        tySeq += 1; tyLoadedKey = ''; tyLoadedData = null;
        dataCache?.abortScope?.('tianyan');
        candleChart?.setTianyanData?.(store?.get?.()?.code || '', null, false);
        alertsBar.close(); newsBulb.close(); dnaOverlay.close();
        newsBulb.setMarkersEnabled?.(false);
        alertsBar.setMasterVisible?.(false);
      } else {
        if (!skipRemoteAddons) {
          newsBulb.setMarkersEnabled?.(true);
          alertsBar.setMasterVisible?.(true);
          const code = store?.get?.()?.code;
          if (code) { newsBulb.onStockChange(code); dnaOverlay.onStockChange(code); }
        }
        syncTianyan(false);
      }
    },
    onCandleData(bars, ind) {
      alertsBar.setCandleContext(bars, ind);
      newsBulb.onCandleData(blindMask ? [] : bars);
      dnaOverlay.onCandleData(blindMask ? [] : bars);
      syncTianyan(false);
    },
    syncTianyan,
    onCrosshair(info) {
      if (!info || blindMask) {
        newsBulb.onCrosshairMove(null, null);
        dnaOverlay.onCrosshairMove(null, null);
      } else {
        newsBulb.onCrosshairMove(info.x, info.y);
        dnaOverlay.onCrosshairMove(info.x, info.y);
      }
    },
    isPopoverOpen: () => alertsBar.isOpen() || newsBulb.isOpen() || dnaOverlay.isOpen(),
    closePopovers() {
      const was = alertsBar.isOpen() || newsBulb.isOpen() || dnaOverlay.isOpen();
      alertsBar.close(); newsBulb.close(); dnaOverlay.close();
      return was;
    },
    applyTheme() {
      alertsBar.applyTheme(); newsBulb.applyTheme(); dnaOverlay.applyTheme();
    },
    onClose() {
      tySeq += 1; dataCache?.abortScope?.('tianyan');
      alertsBar.close(); newsBulb.close(); dnaOverlay.close(); tempOv.onClose();
    },
    destroy() {
      tySeq += 1; dataCache?.abortScope?.('tianyan');
      cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
      alertsBar.destroy(); newsBulb.destroy(); dnaOverlay.destroy();
    },
  };
}
