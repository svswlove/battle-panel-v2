/**
 * K线 v2 全视口工作台主控与零卡顿数据管线（纯 ESM，零裸色值，Node 可导入）。
 * 编排 Chrome、LC v5 蜡烛图、Canvas 分时图、多股并列、画线/右键/指标浮层、4 右抽屉与全量快捷键。
 */

import { injectV2Css } from './styles.js?v=0.9.72';
import { watchTheme } from './theme.js?v=0.9.72';
import { isCandlePeriod, isIntradayPeriod, isTiIndex, MINUTE_PERIODS } from './store.js?v=0.9.72';
import { buildIntradayVolSeries, computeVolDiff, isTradingHours } from './data_cache.js?v=0.9.72';
import { createCandleChart } from './chart_candle.js?v=0.9.72';
import { createIntradayChart } from './chart_intraday.js?v=0.9.72';
import { createCompareView } from './compare_view.js?v=0.9.72';
import { createDrawingController } from './drawings.js?v=0.9.72';
import { createOverlayController } from './overlays.js?v=0.9.72';
import { createIndPanel } from './ind_panel.js?v=0.9.72';
import { mountQuoteDrawer } from './drawer_quote.js?v=0.9.72';
import { buildScoreModel, mountScoreDrawer, renderHudScoreChip } from './drawer_score.js?v=0.9.72';
import { mountF10Drawer } from './drawer_f10.js?v=0.9.72';
import { mountOrderDrawer } from './drawer_order.js?v=0.9.72';
import { dispatchOpenSector, mountOverviewPanel, renderBoardStrip } from './split_info.js?v=0.9.72';
import { createHostChrome, describeIntradayEmpty, fmtDate8 } from './host_chrome.js?v=0.9.72';
import { createHostAddons, fetchCandleProgressive } from './host_addons.js?v=0.9.72';

const PERIOD_CYCLE = Object.freeze(['t', 'd', 'w', 'm60', 'm30', 'm15', 'm5', 'm1']);
const ALT_PERIODS = Object.freeze({ 1: 't', 2: 't5', 3: 'd', 4: 'w', 5: 'm60', 6: 'm30', 7: 'm15', 8: 'm5', 9: 'm1' });
const SPLIT_DEF = Object.freeze({ lr: 0.58, rv: 0.46, tb: 0.45 });
const KBD_LS_KEY = 'v2.kline.kbdWizard';
const todayStr8 = () => { const d = new Date(); const p = (n) => (n < 10 ? '0' + n : '' + n); return '' + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()); };

const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const lsGet = (k) => { try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; } catch (e) { return null; } };
const lsSet = (k, v) => { try { if (typeof localStorage !== 'undefined') localStorage.setItem(k, String(v)); } catch (e) {} };
const isEditable = (el) => !!(el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName || '')));
const candleSig = (p) => { const a = p?.bars || [], l = a[a.length - 1]; return [a.length, l?.t || l?.date, l?.c, l?.v, p?.mf?.['主力资金']?.length || p?.mf?.main?.length || 0].join('|'); };
const intradaySig = (p) => {
  if (!p) return '';
  if (Array.isArray(p.days)) return 'm|' + p.days.length + '|' + p.days.map((d) => (d.date || '') + ':' + (d.points?.length || 0)).join(',');
  const pts = p.points || [], l = pts[pts.length - 1], auc = p.auction || [], la = auc[auc.length - 1];
  return [p.date || '', pts.length, l?.t, l?.close, l?.volume, auc.length, la?.t, la?.price].join('|');
};

export function createKlineKeyHandler(d) {
  let lastNonCmpMode = 'single';
  const isWizard = () => (d.isKbdWizard ? d.isKbdWizard() : lsGet(KBD_LS_KEY) === '1');
  const toggleCompare = () => {
    const st = d.store.get(), next = st.viewMode === 'compare' ? lastNonCmpMode : (lastNonCmpMode = st.viewMode === 'split' ? 'split' : 'single', 'compare');
    d.store.setViewMode(next);
    d.chrome.showToast(next === 'compare' ? `已进入多股并列模式 (${isWizard() ? 'Alt+G' : 'G'} 返回)` : (next === 'split' ? '已返回分屏模式' : '已返回单图模式'), 'ok');
  };
  const letterKeys = { d: () => d.selectPeriod('d'), w: () => d.selectPeriod('w'), t: () => d.selectPeriod('t'), l: () => d.store.toggleLeftList(), i: () => d.store.toggleRightDrawer(), s: () => d.store.setViewMode(d.store.get().viewMode === 'split' ? 'single' : 'split'), g: toggleCompare, f: () => d.store.toggleFocus(), r: () => d.refresh(true) };
  const bracketKeys = { '[': () => d.cyclePeriod(-1), ']': () => d.cyclePeriod(1) };
  return function onKeyDown(ev) {
    const st = d.store.get(); if (!st.open) return;
    const ov = d.win && d.win.__v2Overlay;
    if (!d.embedded && ov && typeof ov.top === 'function' && ov.top() !== 'kline') return;
    if ((ev.ctrlKey || ev.metaKey) && String(ev.key || '').toLowerCase() === 'k') { ev.preventDefault(); ev.stopImmediatePropagation(); return d.chrome.openSearch(''); }
    if (ev.key === 'Escape') {
      ev.preventDefault(); ev.stopImmediatePropagation();
      const dlg = d.doc?.getElementById?.('klv2-dialog');
      if (d.chrome.isSearchOpen()) return d.chrome.closeSearch();
      if (dlg && !dlg.hidden) return d.overlays.closeMenus();
      if (d.drawings.getActiveTool()) return d.drawings.setActiveTool(null);
      if (d.overlays.isMenuOpen() || d.indPanel.isOpen() || d.chrome.isMinutePopOpen() || d.compareView.isPopoverOpen() || d.addons.isPopoverOpen() || d.closeDrawingPop()) { d.overlays.closeMenus(); d.indPanel.close(); d.chrome.closePopovers(); d.compareView.closePopovers(); d.addons.closePopovers(); return; }
      if (d.drawings.hasActiveMode()) { d.drawings.clearRange(); try { d.win?.__KLINE_DRAW?.clearSelection?.(); } catch (e) {} return; }
      if (st.focusMode) return d.store.toggleFocus(false);
      if (st.leftListOpen) return d.store.toggleLeftList(false);
      if (((d.win && d.win.innerWidth) || 1440) < 1100 && st.viewMode !== 'split' && st.rightDrawerOpen) return d.store.toggleRightDrawer();
      if (!d.embedded) d.close();
      return;
    }
    if (isEditable(ev.target)) return;
    const k = ev.key, kl = String(k || '').toLowerCase();
    if (ev.altKey && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey) {
      if (ALT_PERIODS[k]) { ev.preventDefault(); return d.selectPeriod(ALT_PERIODS[k]); }
      const ak = /^[a-z]$/i.test(k) ? kl : (/^Key([A-Z])$/.test(ev.code || '') ? ev.code.slice(3).toLowerCase() : '');
      if (ak && letterKeys[ak]) { ev.preventDefault(); ev.stopImmediatePropagation(); letterKeys[ak](); return; }
    }
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && (kl === 'z' || kl === 'y')) { const ok = (kl === 'y' || ev.shiftKey) ? d.drawings.redo() : d.drawings.undo(); if (ok) { ev.preventDefault(); d.chrome.showToast((kl === 'y' || ev.shiftKey) ? '已重做划线' : '已撤回划线', 'ok'); } return; }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (k === 'ArrowUp' || k === 'PageUp') { ev.preventDefault(); if (st.viewMode === 'compare') d.compareView.pageBy(-1); else d.navStock(-1, !!ev.repeat); return; }
    if (k === 'ArrowDown' || k === 'PageDown') { ev.preventDefault(); if (st.viewMode === 'compare') d.compareView.pageBy(1); else d.navStock(1, !!ev.repeat); return; }
    if (k === ' ') { ev.preventDefault(); if (st.viewMode === 'compare') d.compareView.toggleIntraday(); else if (st.viewMode === 'split') d.toggleSplitFocus(); else d.store.toggleIntradayCandle(); return; }
    if (k === '/' || /^[0-9]$/.test(k)) { ev.preventDefault(); return d.chrome.openSearch(k === '/' ? '' : k); }
    if (k === 'Tab') { ev.preventDefault(); if (isIntradayPeriod(st.period) && st.viewMode !== 'split') return; const n = Number(st.activeTpl) === 1 ? 0 : 1; d.store.switchTpl(n); d.chrome.showToast('已切换K线指标模板' + (n === 1 ? '②' : '①'), 'ok'); return; }
    if (k === 'Delete' || k === 'Backspace') { if (d.drawings.deleteSelected() > 0) { ev.preventDefault(); d.chrome.showToast('划线已删除', 'ok'); } return; }
    if (k === 'Home') { ev.preventDefault(); return d.candleChart.resetView(); }
    if (isWizard() && /^[a-z]$/i.test(k)) { ev.preventDefault(); return d.chrome.openSearch(k); }
    const fn = letterKeys[kl] || bracketKeys[k];
    if (fn) { ev.preventDefault(); fn(); }
  };
}

export function createKlineHost(store, dataCache, opts) {
  const cfg = opts || {}, doc = cfg.doc || (typeof document !== 'undefined' ? document : null);
  if (!doc) {
    const noop = () => {};
    return { open: noop, close: noop, refresh: noop, mountEmbedded: noop, destroy: noop, getStore: () => store, getChrome: () => null };
  }
  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null), embedded = !!cfg.embedded;
  injectV2Css(doc);

  let destroyed = false, remoteLoaded = false, opening = false, syncingCmpPeriod = false, loadSeq = 0, liveTick = 0;
  let liveTimer = 0, prefetchTimer = 0, repeatTimer = 0, repeatCoalescing = false, cmpMounted = false, lastCmpListKey = '';
  let focusedPane = 'candle', drawMagnet = false, drawPin = false, drawVisible = true;
  let lastCandleSig = '', lastCandleKey = '', lastCandleHasChips = false, lastIntraSig = '', lastIntraKey = '';
  let lastIntraPayload = null, curVolDiff = null, lastAlerts = [], lastOrderCtx = null, lastTrades = null;
  let lastDefaultCandle = null, lastDefaultIntra = null, lastBoards = null, lastScoreModel = null, preSplitTab = null, lastVisKey = '', pendingLoad = null;
  const cleanups = [];

  const stNow = () => store.get();
  const readSplitRatio = (lay) => { const r = Number(lsGet('v2.kline.splitRatio.' + lay)); return (Number.isFinite(r) && r >= 0.22 && r <= 0.76) ? r : (SPLIT_DEF[lay] || 0.5); };
  const saveSplitRatio = (lay, r) => lsSet('v2.kline.splitRatio.' + lay, r.toFixed(4));
  const openRightTab = (tab) => { const st = stNow(); store.setRightDrawerTab(tab); if (!st.rightDrawerOpen && st.viewMode !== 'split') store.toggleRightDrawer(tab); chrome.syncAll(); };
  const openSectorChip = (code, name) => { if (!dispatchOpenSector(doc, code, name)) chrome.showToast('无法打开板块：' + (name || code), 'warn'); };
  const renderBoardsNow = () => {
    const st = stNow(), dens = st.settings?.tools?.infoDensity || 'standard';
    renderBoardStrip(chrome.els.candleBoards, lastBoards, lastScoreModel, dens);
    renderBoardStrip(chrome.els.intraBoards, lastBoards, lastScoreModel, dens);
    if (st.open && (st.viewMode === 'split' || isIntradayPeriod(st.period))) intradayChart?.repaint?.();
  };
  const queueLoad = (opts) => {
    pendingLoad = Object.assign(pendingLoad || {}, opts || {});
    Promise.resolve().then(() => { if (destroyed || !pendingLoad) return; const o = pendingLoad; pendingLoad = null; loadCurrent(o); });
  };
  const setPreviewAll = (price, side, label) => {
    if (price != null && Number.isFinite(Number(price)) && Number(price) > 0) { candleChart.setPreviewLine(price, side, label); intradayChart.setPreviewLine(price, side, label); }
    else { candleChart.clearPreviewLine(); intradayChart.clearPreviewLine(); }
  };
  const handlePickOrder = (info) => {
    const o = info || {}; openRightTab('order'); orderDrawer.prefill(o);
    if (o.price > 0) setPreviewAll(o.price, o.side || o.tab || 'buy', (o.side === 'sell' ? '卖出 ' : '买入 ') + Number(o.price).toFixed(2));
  };
  function syncExtraLines() {
    const st = stNow(), t = st.settings?.tools || {}, mk = st.marks || {}, lines = [], cost = lastTrades?.cost;
    if ((t.cost || mk.cost) && cost) {
      if (num(cost.paper) > 0) lines.push({ price: Number(cost.paper), color: 'var(--warn)', label: '纸盘成本 ' + Number(cost.paper).toFixed(2), kind: 'cost' });
      if (num(cost.live) > 0) lines.push({ price: Number(cost.live), color: 'var(--accent)', label: '实盘成本 ' + Number(cost.live).toFixed(2), kind: 'cost' });
    }
    if (lastOrderCtx && (t.tpsl || mk.order || mk.cond)) {
      if (mk.order) (lastOrderCtx.orders || []).filter((o) => o.ts_code === st.code && (o.status === 'REPORTED' || o.status === 'PARTIAL') && num(o.limit_price) > 0)
        .forEach((o) => lines.push({ price: Number(o.limit_price), color: o.side === 'BUY' ? 'var(--up)' : 'var(--down)', label: (o.side === 'BUY' ? '买单 ' : '卖单 ') + Number(o.limit_price).toFixed(2), kind: 'order' }));
      if (t.tpsl || mk.cond) (lastOrderCtx.conditions || []).filter((c) => c.code === st.code && c.status === 'ACTIVE' && num(c.trigger?.price) > 0)
        .forEach((c) => lines.push({ price: Number(c.trigger.price), color: 'var(--purple-300)', label: '条件 ' + Number(c.trigger.price).toFixed(2), kind: 'cond' }));
    }
    if (t.alerts !== false && lastAlerts.length) lastAlerts.filter((a) => a.kind === 'price' && num(a.price) > 0 && a.enabled)
      .forEach((a) => lines.push({ price: Number(a.price), color: 'var(--mf-orange)', label: (a.op === '>' ? '突破 ' : '跌破 ') + Number(a.price).toFixed(2), kind: 'alert', dp_id: a.dp_id, visible: addons ? addons.isAlertVisible(a.dp_id) : true }));
    candleChart.setExtraLines(lines); intradayChart.setExtraLines(lines);
  }
  function updatePaneFocusUi() {
    const sp = stNow().viewMode === 'split';
    chrome.els.intradayPane.classList.toggle('is-focused', sp && focusedPane === 'intraday');
    chrome.els.candlePane.classList.toggle('is-focused', sp && focusedPane === 'candle');
  }
  function applySplitRatio() {
    const st = stNow();
    if (st.viewMode !== 'split') { chrome.els.candlePane.style.flex = ''; chrome.els.splitRight.style.flex = ''; chrome.els.splitInfo.style.flex = ''; chrome.els.intradayPane.style.flex = ''; return updatePaneFocusUi(); }
    const rl = readSplitRatio(st.splitLayout === 'tb' ? 'tb' : 'lr'), rv = readSplitRatio('rv');
    chrome.els.candlePane.style.flex = '0 0 ' + (rl * 100).toFixed(2) + '%'; chrome.els.splitRight.style.flex = '1 1 0';
    chrome.els.splitInfo.style.flex = '0 0 ' + (rv * 100).toFixed(2) + '%'; chrome.els.intradayPane.style.flex = '1 1 0';
    updatePaneFocusUi();
  }

  // 1. Chrome DOM Skeleton
  const chrome = createHostChrome(store, dataCache, {
    doc, embedded, container: cfg.container || null,
    hasActiveLayers: () => indPanel.hasActiveLayers(),
    onClose: () => close(),
    onHistToday: () => { store.set({ intradayDate: null }); candleChart.setAnchorDate(null); },
    onToggleSplitLock: () => { const n = !stNow().settings?.tools?.splitDateLock; store.applySettings({ tools: { splitDateLock: n } }); chrome.showToast(n ? '已锁定复盘日期：切股保持同一日分时' : '已解锁日期：切股自动回今日分时', 'ok'); },
    onOpenSector: openSectorChip,
    onToggleBoardExpand: () => renderBoardsNow(),
    onSelectPeriod: (p) => selectPeriod(p),
    onSelectMode: (m) => store.setViewMode(m),
    onToggleSplitLayout: () => { const nl = stNow().splitLayout === 'tb' ? 'lr' : 'tb'; store.setViewMode('split', nl); chrome.showToast(nl === 'tb' ? '分屏切换：上下布局' : '分屏切换：左K线 + 右上信息 + 右下分时', 'ok'); },
    onOpenInd: (a) => { overlays.closeMenus(); const st = stNow(); if (isIntradayPeriod(st.period) && st.viewMode !== 'split') indPanel.openIntradayIndicators(a); else indPanel.openIndicators(a); },
    onOpenIntraInd: (a) => { overlays.closeMenus(); indPanel.openIntradayIndicators(a); },
    onOpenLayers: (a) => { overlays.closeMenus(); indPanel.openLayers(a); },
    onSwitchTpl: () => { const st = stNow(); if (isIntradayPeriod(st.period) && st.viewMode !== 'split') return; const n = Number(st.activeTpl) === 1 ? 0 : 1; store.switchTpl(n); chrome.showToast('已切换K线指标模板' + (n === 1 ? '②' : '①'), 'ok'); },
    onOpenWatch: (a) => { indPanel.close(); overlays.openWatchPopover(a); },
    onRefresh: () => refresh(true),
    onToggleList: () => store.toggleLeftList(),
    onToggleRight: () => store.toggleRightDrawer(),
    onToggleFocus: (f) => store.toggleFocus(f),
    onSelectStock: (c, nm) => { const st = stNow(); const keepD = (st.viewMode === 'split' && st.settings?.tools?.splitDateLock && st.intradayDate) ? st.intradayDate : null; store.switchStock(c, nm, keepD ? { intradayDate: keepD } : undefined); },
    onPickSearch: (it) => { if (stNow().viewMode === 'compare') store.setViewMode('single'); store.switchStock(it.code, it.name || it.code); },
    onSelectRightTab: (tab) => { store.setRightDrawerTab(tab); if (!stNow().rightDrawerOpen && stNow().viewMode !== 'split') store.toggleRightDrawer(tab); },
    onSelectDrawTool: (id) => drawings.setActiveTool(drawings.getActiveTool() === id ? null : id),
    onDrawAction: (act) => {
      const syncD = () => chrome.setDrawState({ tool: drawings.getActiveTool(), magnet: drawMagnet, pin: drawPin, visible: drawVisible, canUndo: drawings.canUndo() });
      if (act === 'label') overlays.openLabelDialog(null);
      else if (act === 'magnet') { drawMagnet = drawings.setMagnet(!drawMagnet); syncD(); }
      else if (act === 'pin') { drawPin = drawings.setPin(!drawPin); syncD(); chrome.showToast(drawPin ? '连续画线已开启' : '连续画线已关闭', 'ok'); }
      else if (act === 'undo') { if (drawings.undo()) chrome.showToast('已撤回划线', 'ok'); }
      else if (act === 'visible') { drawVisible = drawings.setVisible(!drawVisible); syncD(); }
      else if (act === 'clear') { drawings.clearCode(); chrome.showToast('已清空本票画线', 'ok'); }
      else if (act === 'collapse') store.toggleDrawRail();
    },
    onToggleVolDiff: () => { const n = !stNow().volDiffOn; store.setVolDiff(n); chrome.showToast(n ? '已开启成交量对比背景' : '已隐藏成交量对比背景', 'ok'); },
    onToggleVolDiffBase: () => { const n = stNow().volDiffBase === 'ma5' ? 'prev' : 'ma5'; store.setVolDiff(undefined, n); chrome.showToast('量比基准：' + (n === 'ma5' ? '较5日均' : '较昨日'), 'ok'); },
  });

  // 2. Capture-Phase 7-Layer Escape & Full Keyboard Engine (registered before sub-controllers)
  const closeDrawingPop = () => { const pop = doc.getElementById('klv2-popover'); if (pop && !pop.hidden && pop.dataset.owner === 'drawings') { pop.hidden = true; pop.innerHTML = ''; pop.dataset.owner = ''; return true; } return false; };
  function navStock(delta, isRepeat) {
    const st = stNow(), keepD = (st.viewMode === 'split' && st.settings?.tools?.splitDateLock && st.intradayDate) ? st.intradayDate : null;
    if (!store.navList(delta)) return;
    if (keepD && stNow().intradayDate !== keepD) store.set({ intradayDate: keepD });
    chrome.syncListActive();
    if (isRepeat) { repeatCoalescing = true; if (repeatTimer) clearTimeout(repeatTimer); repeatTimer = setTimeout(() => { repeatTimer = 0; repeatCoalescing = false; loadCurrent({ force: false }); }, 40); }
  }
  const selectPeriod = (p) => { if (stNow().viewMode === 'compare') { const cp = isIntradayPeriod(p) ? 'intraday' : p; compareView.setPeriod(cp); syncCompareHeaderPeriod(cp); } else store.setPeriod(p); };
  const cyclePeriod = (dir) => { const st = stNow(), list = st.isTi ? ['d', 'w'] : PERIOD_CYCLE, i = list.indexOf(st.period); selectPeriod(list[((i < 0 ? 0 : i) + dir + list.length) % list.length]); };
  const onKeyDown = createKlineKeyHandler({
    store, chrome, doc, win, embedded, selectPeriod, cyclePeriod, navStock, refresh, close, closeDrawingPop,
    toggleSplitFocus: () => { focusedPane = focusedPane === 'intraday' ? 'candle' : 'intraday'; updatePaneFocusUi(); },
    get overlays() { return overlays; }, get indPanel() { return indPanel; }, get drawings() { return drawings; },
    get compareView() { return compareView; }, get addons() { return addons; }, get candleChart() { return candleChart; },
  });
  doc.addEventListener('keydown', onKeyDown, true);
  cleanups.push(() => doc.removeEventListener('keydown', onKeyDown, true));

  // 3. Sub-controllers (IndPanel, Overlays, Charts, Drawings, Compare, 4 Right Drawers)
  const indPanel = createIndPanel(store, dataCache, {
    onResetTugPos: () => { candleChart.resetTugPos?.(); chrome.showToast('已重置多空拔河微条位置', 'ok'); },
  });
  const overlays = createOverlayController(store, dataCache, {
    onToast: (m, k) => chrome.showToast(m, k), onWatchChange: (on) => chrome.setWatchActive(on),
    onAlertsChange: (list) => { lastAlerts = Array.isArray(list) ? list : []; addons?.setAlerts?.(lastAlerts); syncExtraLines(); },
    onOrder: handlePickOrder, onResetView: () => candleChart.resetView(),
  });
  overlays.mount(chrome.els.stage);

  function syncCompareHeaderPeriod(cp) {
    const sp = cp === 'intraday' ? 't' : cp;
    if (!sp) return;
    const patch = { period: sp };
    if (isCandlePeriod(sp)) { patch.lastCandlePeriod = sp; if (MINUTE_PERIODS.indexOf(sp) >= 0) patch.minutePick = sp; }
    syncingCmpPeriod = true;
    try { store.set(patch); chrome.syncAll(); } finally { syncingCmpPeriod = false; }
  }

  const candleChart = createCandleChart(chrome.els.candlePane, store, dataCache, {
    onCrosshair: (info) => {
      const st = stNow();
      if (st.viewMode === 'compare' || (st.viewMode === 'single' && isIntradayPeriod(st.period))) return;
      addons?.onCrosshair?.(info); if (!info) { if (lastDefaultCandle) chrome.renderCandleHud(lastDefaultCandle.bar, lastDefaultCandle.prev, lastDefaultCandle.ind, st.settings); return; }
      chrome.renderCandleHud(info.bar, info.prevBar, info.indicators, st.settings);
    },
    isDrawingActive: () => !!drawings.getActiveTool(),
    onClickCandle: (date8) => {
      const st = stNow(); if (st.viewMode !== 'split' || st.isTi || !date8) return;
      const kd = candleChart.getLcHandle()?.bars || []; const lastD8 = kd.length ? String(kd[kd.length - 1].t8 || '').replace(/\D/g, '').slice(0, 8) : '';
      const nextD = (date8 === lastD8 && date8 === todayStr8()) ? null : date8;
      if (nextD !== st.intradayDate) { store.set({ intradayDate: nextD }); candleChart.setAnchorDate(nextD); }
    },
    onDblClickCandle: (date8) => { if (!date8 || stNow().isTi) return; if (stNow().viewMode === 'split') { store.set({ intradayDate: date8 }); candleChart.setAnchorDate(date8); } else store.setPeriod('t', { intradayDate: date8 }); },
    onClickXdxr: (ev, x, y) => overlays.showXdxrTip(ev, x, y),
    onNeedMoreLeft: (oldest) => {
      const st = stNow(), codeAt = st.code, p = isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd');
      dataCache.getCandleMore(codeAt, p, oldest, { includeMf: false, limit: 240, scope: 'more' }).then((res) => {
        if (destroyed || stNow().code !== codeAt) return;
        if ((isCandlePeriod(stNow().period) ? stNow().period : (stNow().lastCandlePeriod || 'd')) !== p || !res) { candleChart.setData(null, { appendOlder: true, failed: true }); return; }
        candleChart.setData(res, { appendOlder: true, code: codeAt, period: p }); updateCandleFootNote(res.notice);
      }).catch(() => { if (!destroyed) candleChart.setData(null, { appendOlder: true, failed: true }); });
    },
  });
  const intradayChart = createIntradayChart(chrome.els.intradayPane, store, dataCache, {
    onCrosshair: (info) => {
      const st = stNow();
      if (st.viewMode === 'compare' || (st.viewMode === 'single' && !isIntradayPeriod(st.period))) return;
      if (!info) { if (lastDefaultIntra) chrome.renderIntradayHud(lastDefaultIntra, curVolDiff, st); return; }
      chrome.renderIntradayHud(info, curVolDiff, st);
    },
    onRightClick: (info) => overlays.openContextMenu(info.event, { price: info.price, x: info.clientX, y: info.clientY, period: isIntradayPeriod(stNow().period) ? stNow().period : 't' }),
  });
  const drawings = createDrawingController(store, dataCache, () => candleChart, {
    onToolChange: (tool) => chrome.setDrawState({ tool, magnet: drawMagnet, pin: drawPin, visible: drawVisible, canUndo: drawings.canUndo() }),
    onHistoryChange: (hs) => chrome.setDrawState({ tool: drawings.getActiveTool(), magnet: drawMagnet, pin: drawPin, visible: drawVisible, canUndo: !!(hs && hs.canUndo) }),
    onToast: (m, k) => chrome.showToast(m, k),
    onContextMenu: (ev, info) => overlays.openContextMenu(ev, Object.assign({}, info, { period: isCandlePeriod(stNow().period) ? stNow().period : (stNow().lastCandlePeriod || 'd') })),
  });
  drawings.attach(candleChart.getLcHandle(), chrome.els.candlePane);
  const addons = createHostAddons({ store, chrome, candleChart, overlays, dataCache, onSyncExtraLines: syncExtraLines });

  const compareView = createCompareView(chrome.els.comparePane, store, dataCache, {
    onSelectStock: (code, name, sortedList) => { store.setViewMode('single'); store.switchStock(code, name, { list: sortedList }); },
    onPeriodChange: (cp) => { if (stNow().viewMode === 'compare') syncCompareHeaderPeriod(cp); },
    onToast: (m, k) => chrome.showToast(m, k), onProgress: (b) => chrome.setBusy(b, false),
  });
  const overviewDrawer = mountOverviewPanel(chrome.els.panels.overview, store, dataCache, { onOpenSector: openSectorChip, onSwitchTab: (tab) => store.setRightDrawerTab(tab) });
  const quoteDrawer = mountQuoteDrawer(chrome.els.panels.quote, store, dataCache, { onPickPrice: handlePickOrder });
  const scoreDrawer = mountScoreDrawer(chrome.els.panels.score, store, dataCache);
  const f10Drawer = mountF10Drawer(chrome.els.panels.f10, store, dataCache);
  const orderDrawer = mountOrderDrawer(chrome.els.panels.order, store, dataCache, {
    onPreviewPrice: setPreviewAll, onClearPreview: () => setPreviewAll(null, null, ''),
    onToast: (m, k) => chrome.showToast(m, k), onDataChanged: (ctx) => { lastOrderCtx = ctx; syncExtraLines(); },
  });

  // 4. Split-Pane Resizers (Left/Right + Right-Top/Bottom) & Pane Focus
  const resizer = chrome.els.resizer, vResizer = chrome.els.vResizer; let splitDrag = null;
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
  const onResUp = (ev) => { if (!splitDrag) return; const { layout, ratio, el } = splitDrag; splitDrag = null; el.classList.remove('is-drag'); try { el.releasePointerCapture(ev.pointerId); } catch (e) {} if (ratio != null) saveSplitRatio(layout, ratio); };
  const onResDbl = () => { const l = stNow().splitLayout === 'tb' ? 'tb' : 'lr'; saveSplitRatio(l, SPLIT_DEF[l]); applySplitRatio(); };
  const onVResDbl = () => { saveSplitRatio('rv', SPLIT_DEF.rv); applySplitRatio(); };
  const onIntraFocus = () => { if (stNow().viewMode === 'split') { focusedPane = 'intraday'; updatePaneFocusUi(); } };
  const onCandleFocus = () => { if (stNow().viewMode === 'split') { focusedPane = 'candle'; updatePaneFocusUi(); } };
  [['pointerdown', onResDown], ['pointermove', onResMove], ['pointerup', onResUp], ['dblclick', onResDbl]].forEach(([e, f]) => { resizer.addEventListener(e, f); cleanups.push(() => resizer.removeEventListener(e, f)); });
  [['pointerdown', onVResDown], ['pointermove', onResMove], ['pointerup', onResUp], ['dblclick', onVResDbl]].forEach(([e, f]) => { vResizer.addEventListener(e, f); cleanups.push(() => vResizer.removeEventListener(e, f)); });
  chrome.els.intradayPane.addEventListener('pointerdown', onIntraFocus); chrome.els.candlePane.addEventListener('pointerdown', onCandleFocus);
  cleanups.push(() => { chrome.els.intradayPane.removeEventListener('pointerdown', onIntraFocus); chrome.els.candlePane.removeEventListener('pointerdown', onCandleFocus); });

  // 5. Zero-Lag Data Pipeline (AbortScope + SWR + Non-blocking VolDiff & Overlays + Neighbor Prefetch)
  const schedulePrefetch = () => {
    if (prefetchTimer) clearTimeout(prefetchTimer);
    prefetchTimer = setTimeout(() => {
      prefetchTimer = 0; const st = stNow();
      if (!destroyed && st.open && st.viewMode !== 'compare' && st.list.length && st.listIdx >= 0) dataCache.prefetchNeighbors(st.list, st.listIdx, st.period, { includeMf: false });
    }, 200);
  };
  const updateCandleFootNote = (notice) => {
    const st = stNow(), kd = candleChart.getLcHandle()?.bars || [];
    if (!kd.length || (st.viewMode === 'single' && isIntradayPeriod(st.period))) return;
    const last = kd[kd.length - 1];
    chrome.setFootNote(`前复权 · ${kd.length}根 · 至 ${last.t8 ? fmtDate8(last.t8) : (last.t || '')}${notice ? ' · ' + notice : ''}`);
  };
  function paintCandlePayload(code, period, data, opts) {
    const st = stNow();
    if (data?.period_unavailable) { if (st.viewMode === 'single') chrome.setNotice('该周期暂不可用', data.unavailable_reason || '暂无数据', '切至日线', () => store.setPeriod('d')); return; }
    if (!Array.isArray(data?.bars) || !data.bars.length) {
      if (st.viewMode === 'single') chrome.setNotice('暂无 K 线数据', (data && (data.unavailable_reason || data.notice)) || (code + ' 该周期无数据'), period !== 'd' ? '切至日线' : '', () => store.setPeriod('d'));
      return;
    }
    if (st.viewMode === 'single') chrome.setNotice('', '');
    if (data && data.boards) { lastBoards = data.boards; overviewDrawer.setBoards(code, data.boards); renderBoardsNow(); }
    candleChart.setData(data, { code, period, soft: !!(opts && opts.soft), preserveRange: !!(opts && opts.preserveRange) });
    candleChart.setAnchorDate(st.viewMode === 'split' ? st.intradayDate : null);
    const kd = candleChart.getLcHandle()?.bars || [];
    if (kd.length) {
      const last = kd[kd.length - 1], prev = kd.length > 1 ? kd[kd.length - 2] : null;
      const pct = prev && prev.close > 0 ? ((last.close / prev.close - 1) * 100) : null;
      if (st.viewMode === 'single') chrome.updateQuote(last.close, pct);
      overviewDrawer.setLiveQuote(code, { last: last.close, change_pct: pct, pre_close: prev ? prev.close : null, turnover: last.turnover });
      lastDefaultCandle = { bar: last, prev, ind: candleChart.getIndicatorsAt(kd.length - 1) || { yellow: last.yellow, white: last.white } };
      addons.onCandleData(kd, lastDefaultCandle.ind); chrome.renderCandleHud(last, prev, lastDefaultCandle.ind, st.settings); updateCandleFootNote(data.notice);
    }
  }
  function loadCandleOverlays(code, period, seq) {
    const st = stNow(), t = st.settings?.tools || {};
    if (!st.isTi && (t.bs !== false || t.cost)) dataCache.getTrades(code, { scope: 'main_aux' }).then((tr) => { if (!destroyed && seq === loadSeq) { lastTrades = tr; candleChart.setTrades(tr); syncExtraLines(); } }).catch(() => {});
    else { lastTrades = null; candleChart.setTrades([]); }
    if (period === 'd' && !st.isTi && t.adjust !== false) dataCache.getXdxr(code, { scope: 'main_aux' }).then((xd) => { if (!destroyed && seq === loadSeq) candleChart.setXdxr(xd); }).catch(() => {});
    else candleChart.setXdxr([]);
  }
  function syncIntradayOverlays(code, isMulti, seq) {
    const st = stNow();
    if (!isMulti && !st.intradayDate && st.settings?.tools?.intradayChips) {
      Promise.all([dataCache.getVolumeProfile(code, { scope: 'main_aux' }).catch(() => null), dataCache.getVolumeTicks(code, { scope: 'main_aux' }).catch(() => null)])
        .then(([vp, tk]) => { if (!destroyed && seq === loadSeq) intradayChart.setChips(vp, tk); });
    } else intradayChart.setChips(null, null);
    if (!isMulti && st.marks?.bs) dataCache.getTrades(code, { scope: 'main_aux' }).then((tr) => { if (!destroyed && seq === loadSeq) intradayChart.setTrades(tr); }).catch(() => {});
    else intradayChart.setTrades([]);
  }
  const clearIntraEmpty = (title, body) => { lastDefaultIntra = null; curVolDiff = null; intradayChart.setVolDiff(null); chrome.renderIntradayHud(null); intradayChart.setData(null, { emptyTitle: title, emptyText: body }); };
  const resetHistToday = () => { store.set({ intradayDate: null }); candleChart.setAnchorDate(null); };
  function paintIntradayPayload(code, period, data, seq) {
    const st = stNow(), isMulti = period === 't5' && !st.intradayDate;
    lastIntraPayload = data;
    const pre = num(data?.prev_close ?? data?.pre_close);
    const hasPts = Array.isArray(data?.points) && data.points.length > 0;
    const hasAuction = !isMulti && Array.isArray(data?.auction) && data.auction.length > 0 && pre > 0;
    const empty = !data || data.ok === false || (isMulti ? (!Array.isArray(data.days) || !data.days.length) : (!hasPts && !hasAuction));
    if (empty) {
      const info = describeIntradayEmpty(data, st.intradayDate);
      clearIntraEmpty(info.title, info.body);
      if (st.viewMode === 'single') { chrome.setFootNote(''); if (info.isHist) chrome.setNotice(info.title, info.body, '回今日分时', resetHistToday, '切至日线', () => store.setPeriod('d')); else chrome.setNotice(info.title, info.body, '切至日线', () => store.setPeriod('d')); }
      return;
    }
    if (st.viewMode === 'single') chrome.setNotice('', '');
    intradayChart.setData(data, { showAuction: !isMulti });
    const ser = isMulti ? buildIntradayVolSeries(data.days[data.days.length - 1]) : buildIntradayVolSeries(data);
    const isPreOpen = !isMulti && hasAuction && (ser.filled === 0 || (ser.filled <= 2 && ser.maxVol === 0 && ser.maxAmt === 0));
    if (isPreOpen) {
      const a = data.auction[data.auction.length - 1], ap = num(a?.price), apct = (ap > 0 && pre > 0) ? ((ap / pre - 1) * 100) : null;
      if (ap > 0) chrome.updateQuote(ap, apct);
      lastDefaultIntra = { inAuction: true, time: String(a?.t || '').slice(-8), price: ap, pct: apct, matched: a?.matched != null ? a.matched : a?.volume, unmatched: a?.unmatched, unDir: a?.un_dir };
      chrome.renderIntradayHud(lastDefaultIntra, null, st);
    } else if (ser.lastIdx >= 0) {
      chrome.updateQuote(ser.lastClose, ser.lastPct);
      overviewDrawer.setLiveQuote(code, { last: ser.lastClose, change_pct: ser.lastPct, pre_close: ser.pre });
      lastDefaultIntra = { inAuction: false, slotIdx: ser.lastIdx, time: ser.slots[ser.lastIdx], price: ser.lastClose, pct: ser.lastPct, avg: ser.avg[ser.lastIdx] != null && ser.pre > 0 ? ser.pre * (1 + ser.avg[ser.lastIdx] / 100) : null, cumAmt: ser.lastCumAmt };
      chrome.renderIntradayHud(lastDefaultIntra, curVolDiff, st);
    }
    if (st.viewMode === 'single') {
      const dTxt = fmtDate8(data.date || st.intradayDate || ser.date || '');
      chrome.setFootNote(isMulti ? `5日分时 · ${data.days.length}日` : (isPreOpen ? (dTxt ? `竞价 · ${dTxt} · ${data.auction.length}笔` : '') : (dTxt ? `分时 · ${dTxt} · ${ser.filled}点` : '')));
    }
    if (!isMulti && !isTiIndex(code) && !isPreOpen) {
      const todayD = String(data.date || st.intradayDate || '').replace(/\D/g, '').slice(0, 8);
      dataCache.getVolBaseline(code, todayD, st.volDiffBase, { historical: !!st.intradayDate, scope: 'main_base' }).then((base) => {
        if (destroyed || seq !== loadSeq || stNow().code !== code) return;
        curVolDiff = base ? computeVolDiff(ser, base) : null; intradayChart.setVolDiff(curVolDiff);
        if (lastDefaultIntra) chrome.renderIntradayHud(lastDefaultIntra, curVolDiff, stNow());
      }).catch(() => {});
    } else { curVolDiff = null; intradayChart.setVolDiff(null); }
    syncIntradayOverlays(code, isMulti, seq);
  }
  async function loadCurrent(opts) {
    pendingLoad = null;
    const o = opts || {}, st = stNow();
    if (destroyed || !st.open || !st.code) return;
    chrome.syncAll(); applySplitRatio();
    const visKey = st.viewMode + '|' + (st.viewMode === 'single' ? (isIntradayPeriod(st.period) ? 'i' : 'c') : 'b');
    if (visKey !== lastVisKey && !o.soft) {
      lastVisKey = visKey;
      if (st.viewMode === 'compare') chrome.pulsePane(chrome.els.comparePane);
      else if (st.viewMode === 'split') { chrome.pulsePane(chrome.els.candlePane); chrome.pulsePane(chrome.els.intradayPane); }
      else chrome.pulsePane(isIntradayPeriod(st.period) ? chrome.els.intradayPane : chrome.els.candlePane);
    }
    if (st.viewMode === 'compare') {
      const src = st.list.length ? st.list : [{ code: st.code, name: st.name }], lk = src.map((x) => x.code).join(',');
      if (!cmpMounted || o.force || lk !== lastCmpListKey) { cmpMounted = true; lastCmpListKey = lk; await compareView.mount(src, { focusCode: st.code, period: isIntradayPeriod(st.period) ? 'intraday' : st.period }); }
      else compareView.setFocusCode(st.code);
      return;
    }
    if (cmpMounted) { cmpMounted = false; lastCmpListKey = ''; compareView.unmount(); }
    const seq = ++loadSeq, code = st.code;
    if (!o.soft) { dataCache.abortScope('main'); dataCache.abortScope('main_base'); dataCache.abortScope('main_aux'); dataCache.abortScope('vol_profile'); chrome.setBusy(true, false); if (st.viewMode === 'single' && isIntradayPeriod(st.period)) chrome.setFootNote(''); }
    const showIntra = (st.viewMode === 'split' || isIntradayPeriod(st.period)) && !o.onlyCandle, showCandle = (st.viewMode === 'split' || isCandlePeriod(st.period)) && !o.onlyIntraday;
    const cPeriod = isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd'), iPeriod = isIntradayPeriod(st.period) ? st.period : 't';
    const tasks = [];

    if (showCandle) {
      const chipsOn = !!(st.settings?.tools?.chips) && !st.isTi && !st.isMarketIndex;
      lastCandleHasChips = chipsOn;
      const paintSoft = (d, k) => { if (destroyed || seq !== loadSeq || stNow().code !== code) return; const sig = candleSig(d); if (sig === lastCandleSig && k === lastCandleKey) return; lastCandleSig = sig; lastCandleKey = k; paintCandlePayload(code, cPeriod, d, { soft: true, preserveRange: true }); };
      tasks.push(fetchCandleProgressive(dataCache, code, cPeriod, { limit: (cPeriod === 'd' && chipsOn) ? 480 : 240, includeMf: false, includeChipsMeta: chipsOn, isTi: st.isTi, soft: !!o.soft, force: !!o.force, softLive: !!o.softLive }, {
        onRevalidate: paintSoft,
        onMain: (data, key) => {
          if (destroyed || seq !== loadSeq) return false;
          const sig = candleSig(data); if (o.soft && sig === lastCandleSig && key === lastCandleKey) return true;
          lastCandleSig = sig; lastCandleKey = key; paintCandlePayload(code, cPeriod, data, { soft: !!o.soft, preserveRange: !!o.soft }); loadCandleOverlays(code, cPeriod, seq);
          if (cPeriod === 'w' && chipsOn && !st.isEtf) dataCache.getCandle(code, 'd', { limit: 480, includeMf: false, includeChipsMeta: true, scope: 'main_aux' }).then((dRes) => { if (!destroyed && seq === loadSeq && stNow().code === code) candleChart.setChipDailyData?.(code, dRes); }).catch(() => {});
          return true;
        },
      }).catch((err) => { if (err?.name !== 'AbortError' && !destroyed && seq === loadSeq && st.viewMode === 'single') chrome.setNotice('K 线加载失败', err.message || String(err), '重试', () => refresh(true)); }));
    }
    if (showIntra) {
      if (st.isTi) {
        clearIntraEmpty('板块指数不支持分时', '请切换至日线或周线查看');
        if (st.viewMode === 'single') chrome.setNotice('板块指数不支持分时', '请切换至日线或周线查看', '切至日线', () => store.setPeriod('d'));
      } else {
        const iKey = code + '|' + iPeriod + '|' + (st.intradayDate || '');
        if (iKey !== lastIntraKey) { curVolDiff = null; intradayChart.setVolDiff(null); }
        const req = (iPeriod === 't5' && !st.intradayDate)
          ? dataCache.getIntradayMulti(code, 5, { scope: 'main', force: !!o.force, softLive: !!o.softLive })
          : dataCache.getIntraday(code, {
            date: st.intradayDate || '', scope: 'main', force: !!o.force, softLive: !!o.softLive,
            onRevalidate: (fresh) => { if (destroyed || seq !== loadSeq || stNow().code !== code) return; const sig = intradaySig(fresh); if (sig === lastIntraSig && iKey === lastIntraKey) return; lastIntraSig = sig; lastIntraKey = iKey; paintIntradayPayload(code, iPeriod, fresh, seq); },
          });
        tasks.push(req.then((data) => {
          if (destroyed || seq !== loadSeq) return;
          const sig = intradaySig(data); if (o.soft && sig === lastIntraSig && iKey === lastIntraKey) return;
          lastIntraSig = sig; lastIntraKey = iKey; paintIntradayPayload(code, iPeriod, data, seq);
        }).catch((err) => {
          if (err?.name === 'AbortError' || destroyed || seq !== loadSeq) return;
          const msg = err.message || String(err);
          clearIntraEmpty('分时加载失败', msg);
          if (st.viewMode === 'single') chrome.setNotice('分时加载失败', msg, '重试', () => refresh(true), st.intradayDate ? '回今日分时' : '', resetHistToday);
        }));
      }
    }
    if (!o.soft) {
      renderHudScoreChip(chrome.els.candleHudScore, code, dataCache, () => openRightTab('score'));
      renderHudScoreChip(chrome.els.intraHudScore, code, dataCache, () => openRightTab('score'));
      if (dataCache?.getScore) dataCache.getScore(code, { scope: 'main_aux' }).then((sr) => { if (!destroyed && seq === loadSeq && stNow().code === code) { lastScoreModel = buildScoreModel(code, sr); renderBoardsNow(); } }).catch(() => {});
    }
    await Promise.all(tasks);
    if (!destroyed && seq === loadSeq) { chrome.setBusy(false); syncExtraLines(); if (!o.soft) schedulePrefetch(); }
  }

  // 6. Live Auto-Refresh (3s Intraday / 30s Candle) & Subscriptions
  const stopLive = () => { if (liveTimer) { clearInterval(liveTimer); liveTimer = 0; } };
  function startLive() {
    stopLive(); liveTick = 0;
    liveTimer = setInterval(() => {
      const st = stNow(); if (destroyed || !st.open || doc.hidden || st.viewMode === 'compare' || !isTradingHours()) return;
      liveTick += 1;
      const needI = (st.viewMode === 'split' || st.period === 't') && !st.intradayDate && !st.isTi;
      const needC = (st.viewMode === 'split' || isCandlePeriod(st.period)) && (liveTick % 10 === 0);
      if (needI || needC) loadCurrent({ soft: true, softLive: true, onlyIntraday: needI && !needC, onlyCandle: needC && !needI });
    }, 3000);
  }
  cleanups.push(
    store.on('stock:change', () => { lastDefaultCandle = null; lastDefaultIntra = null; curVolDiff = null; lastIntraPayload = null; lastBoards = null; lastScoreModel = null; chrome.els.candleBoards.dataset.expanded = '0'; chrome.els.intraBoards.dataset.expanded = '0'; renderBoardsNow(); chrome.syncAll(); chrome.syncListActive(); if (!opening && !repeatCoalescing) queueLoad({ force: false }); }),
    store.on('viewMode', (mode) => {
      indPanel.close();
      if (mode === 'split') { preSplitTab = stNow().rightDrawerTab; if (stNow().rightDrawerTab !== 'overview') store.setRightDrawerTab('overview'); }
      else if (preSplitTab && stNow().rightDrawerTab === 'overview') { store.setRightDrawerTab(preSplitTab); preSplitTab = null; }
      candleChart.setAnchorDate(mode === 'split' ? stNow().intradayDate : null);
      if (!opening && !syncingCmpPeriod) queueLoad({ force: false });
    }),
    store.on(['period:change', 'intradayDate', 'splitLayout'], () => { indPanel.close(); candleChart.setAnchorDate(stNow().viewMode === 'split' ? stNow().intradayDate : null); if (!opening && !syncingCmpPeriod) queueLoad({ force: false }); }),
    store.on(['leftListOpen', 'rightDrawerOpen', 'rightDrawerTab', 'drawRailOpen', 'focusMode', 'activeTpl', 'kbdWizard'], () => { chrome.syncAll(); if (stNow().leftListOpen) chrome.renderList(false); }),
    store.on(['volDiffOn', 'volDiffBase'], () => {
      const st = stNow();
      if (!lastIntraPayload || st.isTi || st.period === 't5') return;
      const ser = buildIntradayVolSeries(lastIntraPayload), todayD = String(lastIntraPayload.date || st.intradayDate || '').replace(/\D/g, '').slice(0, 8);
      dataCache.getVolBaseline(st.code, todayD, st.volDiffBase, { historical: !!st.intradayDate, scope: 'main_base' }).then((base) => {
        if (destroyed || stNow().code !== st.code) return;
        curVolDiff = base ? computeVolDiff(ser, base) : null; intradayChart.setVolDiff(curVolDiff);
        if (lastDefaultIntra) chrome.renderIntradayHud(lastDefaultIntra, curVolDiff, stNow());
      }).catch(() => {});
    }),
    store.on('visibleBars', (n) => candleChart.fitDefaultBars(n)),
    store.on(['settings', 'marks'], () => {
      const st = stNow(); chrome.syncAll(); syncExtraLines(); renderBoardsNow();
      if (opening || !st.open || !st.code || st.viewMode === 'compare') return;
      const chipsOn = !!(st.settings?.tools?.chips) && !st.isTi && !st.isMarketIndex;
      if (chipsOn && !lastCandleHasChips && (st.viewMode === 'split' || isCandlePeriod(st.period))) loadCurrent({ force: false, soft: true, onlyCandle: true });
      else loadCandleOverlays(st.code, isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd'), loadSeq);
      if (lastIntraPayload && !st.isTi && (st.viewMode === 'split' || isIntradayPeriod(st.period))) syncIntradayOverlays(st.code, st.period === 't5' && !st.intradayDate, loadSeq);
    }),
    store.on('reload', (o) => refresh(!!(o && o.force))),
    store.on('notice', (msg) => chrome.showToast(msg, 'warn')),
    watchTheme(() => { candleChart.applyTheme(); intradayChart.applyTheme(); addons.applyTheme(); }, doc),
  );

  // 7. Public Lifecycle API
  function open(opt) {
    const o = opt || {}, ov = addons.resolveOpen(o), cur = stNow(), code = String(o.code || cur.code || '').trim();
    if (!code) return false;
    const nextList = Array.isArray(o.list) && o.list.length ? o.list : (cur.open && cur.list.length ? cur.list : []);
    const nextMode = ov.viewMode || (cur.open && cur.viewMode === 'compare' ? 'single' : (cur.viewMode || 'single'));
    if (!embedded) { chrome.root.style.display = 'flex'; win?.__v2Overlay?.push?.('kline'); }
    opening = true;
    try { store.openStock({ code, name: o.name || '', list: nextList, period: ov.period, intradayDate: o.intradayDate, viewMode: nextMode }); } finally { opening = false; }
    if (!remoteLoaded) { remoteLoaded = true; store.loadRemoteSettings?.(); }
    chrome.syncAll(); if (stNow().leftListOpen) chrome.renderList(false);
    startLive(); loadCurrent({ force: false }); return true;
  }
  function close() {
    if (repeatTimer) { clearTimeout(repeatTimer); repeatTimer = 0; }
    if (prefetchTimer) { clearTimeout(prefetchTimer); prefetchTimer = 0; }
    repeatCoalescing = false; stopLive(); ['main', 'main_base', 'main_aux', 'vol_profile', 'more'].forEach((s) => dataCache.abortScope(s));
    chrome.setBusy(false); chrome.closeSearch(); chrome.closePopovers(); overlays.closeMenus(); indPanel.close(); addons.onClose(); drawings.setActiveTool(null); drawings.clearRange();
    if (cmpMounted) { cmpMounted = false; lastCmpListKey = ''; compareView.unmount(); }
    store.close(); if (!embedded) { chrome.root.style.display = 'none'; win?.__v2Overlay?.pop?.('kline'); }
  }
  function refresh(force) {
    const st = stNow(); if (!st.open) return Promise.resolve();
    if (st.viewMode === 'compare') return compareView.refresh(!!force);
    if (force) { dataCache.invalidate(st.code); drawings.clearRange(); }
    const drawers = { overview: overviewDrawer, quote: quoteDrawer, score: scoreDrawer, f10: f10Drawer, order: orderDrawer };
    if ((st.rightDrawerOpen || st.viewMode === 'split') && drawers[st.rightDrawerTab]) drawers[st.rightDrawerTab].refresh(!!force);
    if (st.leftListOpen) chrome.renderList(!!force);
    return loadCurrent({ force: !!force });
  }
  function destroy() {
    if (destroyed) return;
    destroyed = true; close(); cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
    [overviewDrawer, quoteDrawer, scoreDrawer, f10Drawer, orderDrawer, compareView].forEach((d) => d.unmount());
    [drawings, overlays, indPanel, candleChart, intradayChart, chrome, addons].forEach((d) => d.destroy());
  }
  function mountEmbedded(el, opt) { const sub = createKlineHost(store, dataCache, Object.assign({}, cfg, { embedded: true, container: el })); if (opt && opt.code) sub.open(opt); return sub; }
  return { open, close, refresh, mountEmbedded, destroy, getStore: () => store, getChrome: () => chrome };
}
