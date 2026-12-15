/**
 * K线 v2 全视口工作台主控与零卡顿数据管线（纯 ESM，零裸色值，Node 可导入）。
 * 编排 Chrome、LC v5 蜡烛图、Canvas 1~10 日连续分时图、多股并列、画线/右键/指标浮层、4 右抽屉与全量防冲突快捷键。
 */

import { injectV2Css } from './styles.js?v=0.9.72';
import { watchTheme } from './theme.js?v=0.9.72';
import { isCandlePeriod, isGlobalIndex, isIntradayPeriod, isTiIndex, MINUTE_PERIODS } from './store.js?v=0.9.72';
import { buildIntradayVolSeries, computeVolDiff, isTradingHours } from './data_cache.js?v=0.9.72';
import { createCandleChart } from './chart_candle.js?v=0.9.72';
import { createIntradayChart } from './chart_intraday.js?v=0.9.72';
import { createIntradayTapeStore, stepTradingDay } from './intraday_zoom.js?v=0.9.72';
import { createCompareView } from './compare_view.js?v=0.9.72';
import { createDrawingController } from './drawings.js?v=0.9.72';
import { createOverlayController } from './overlays.js?v=0.9.72';
import { createIndPanel } from './ind_panel.js?v=0.9.72';
import { buildScoreModel, renderHudScoreChip } from './drawer_score.js?v=0.9.72';
import { dispatchOpenSector, renderBoardStrip } from './split_info.js?v=0.9.72';
import { createHostChrome, describeIntradayEmpty, fmtDate8 } from './host_chrome.js?v=0.9.72';
import { bindSimClockRefresh, bindSplitLayout, buildHelperLines, buildHostApi, createHostAddons, createNoopHost, fetchCandleProgressive, mountRightDrawers, resolvePrimaryCost } from './host_addons.js?v=0.9.72';
import { createOverlayDragController } from './overlay_drag.js?v=0.9.72';
import { createHelperLineDragController, isHelperLineLocked } from './helper_line_drag.js?v=0.9.72';

const PERIOD_CYCLE = Object.freeze(['t', 'd', 'w', 'm60', 'm30', 'm15', 'm5', 'm1']), ALT_PERIODS = Object.freeze({ 1: 't', 2: 't5', 3: 'd', 4: 'w', 5: 'm60', 6: 'm30', 7: 'm15', 8: 'm5', 9: 'm1' }), KBD_LS_KEY = 'v2.kline.kbdWizard';
const todayStr8 = () => { const d = new Date(), p = (n) => (n < 10 ? '0' + n : '' + n); return '' + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()); };
const normD8 = (v) => String(v || '').replace(/\D/g, '').slice(0, 8), num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const lsGet = (k) => { try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; } catch (e) { return null; } };
const isEditable = (el) => !!(el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName || '') || el.closest?.('input,textarea,select,[contenteditable],[contenteditable="true"]')));
const isElHidden = (el, doc) => !!(el && (el.isConnected === false || el.hidden || el.style?.display === 'none' || el.closest?.('[hidden]') || (typeof el.getClientRects === 'function' && el.getClientRects().length === 0 && (Object.prototype.hasOwnProperty.call(el, 'getClientRects') || !doc?.body || typeof doc.body.getClientRects !== 'function' || doc.body.getClientRects().length > 0))));
const candleSig = (p) => { const a = p?.bars || [], l = a[a.length - 1]; return [a.length, l?.t || l?.date, l?.c, l?.v, p?.mf?.['主力资金']?.length || p?.mf?.main?.length || 0].join('|'); };
const intradaySig = (p) => (!p ? '' : (Array.isArray(p.days) ? ('m|' + p.days.length + '|' + p.days.map((d) => (d.date || '') + ':' + (d.points?.length || 0)).join(',')) : (() => { const pts = p.points || [], l = pts[pts.length - 1], auc = p.auction || [], la = auc[auc.length - 1]; return [p.date || '', pts.length, l?.t, l?.close, l?.volume, auc.length, la?.t, la?.price].join('|'); })()));

export function createKlineKeyHandler(d) {
  let lastNonCmpMode = 'single';
  const isWizard = () => (d.isKbdWizard ? d.isKbdWizard() : lsGet(KBD_LS_KEY) === '1');
  const hasOpenFloat = () => { const dlg = d.doc?.getElementById?.('klv2-dialog'); return Boolean(d.chrome?.isSearchOpen?.() || (dlg && !dlg.hidden) || d.overlays?.isMenuOpen?.() || d.indPanel?.isOpen?.() || d.chrome?.isMinutePopOpen?.() || d.compareView?.isPopoverOpen?.() || d.addons?.isPopoverOpen?.() || d.overlayDrag?.isActive?.() || d.helperDrag?.isActive?.()); };
  const toggleCompare = () => {
    if (d.chrome?.getChromePolicy?.().hideCompare) return;
    const st = d.store.get(), next = st.viewMode === 'compare' ? lastNonCmpMode : (lastNonCmpMode = st.viewMode === 'split' ? 'split' : 'single', 'compare');
    d.store.setViewMode(next); d.chrome.showToast(next === 'compare' ? `已进入多股并列模式 (${isWizard() ? 'Alt+G' : 'G'} 返回)` : (next === 'split' ? '已返回分屏模式' : '已返回单图模式'), 'ok');
  };
  const letterKeys = { d: () => d.selectPeriod('d'), w: () => d.selectPeriod('w'), t: () => d.selectPeriod('t'), l: () => d.store.toggleLeftList(), i: () => d.store.toggleRightDrawer(), s: () => { if (!d.chrome?.getChromePolicy?.().hideSplit) d.store.setViewMode(d.store.get().viewMode === 'split' ? 'single' : 'split'); }, g: toggleCompare, f: () => d.store.toggleFocus(), r: () => d.refresh(true) };
  const bracketKeys = { '[': () => d.cyclePeriod(-1), ']': () => d.cyclePeriod(1) };
  return function onKeyDown(ev) {
    const st = d.store.get(); if (!st.open) return;
    const ov = d.win && d.win.__v2Overlay;
    if (d.embedded) { if ((typeof d.keyPolicy?.isActive === 'function' && !d.keyPolicy.isActive()) || (ov && typeof ov.top === 'function' && ov.top()) || isElHidden(d.chrome?.root, d.doc)) return; }
    else if (ov && typeof ov.top === 'function' && ov.top() !== 'kline') return;
    if ((ev.ctrlKey || ev.metaKey) && String(ev.key || '').toLowerCase() === 'k') { ev.preventDefault(); ev.stopImmediatePropagation(); return d.chrome.openSearch(''); }
    if (ev.key === 'Escape') {
      ev.preventDefault(); ev.stopImmediatePropagation();
      const dlg = d.doc?.getElementById?.('klv2-dialog');
      if (d.helperDrag?.isActive?.()) return d.helperDrag.cancel(); if (d.overlayDrag?.isActive?.() || d.overlayDrag?.hasLinkedPreview?.()) return d.overlayDrag.cancelAll();
      if (d.chrome.isSearchOpen()) return d.chrome.closeSearch();
      if (dlg && !dlg.hidden) return d.overlays.closeMenus();
      if (d.drawings.getActiveTool()) return d.drawings.setActiveTool(null);
      if (d.overlays.isMenuOpen() || d.indPanel.isOpen() || d.chrome.isMinutePopOpen() || d.compareView.isPopoverOpen() || d.addons.isPopoverOpen() || d.closeDrawingPop()) { d.overlays.closeMenus(); d.indPanel.close(); d.chrome.closePopovers(); d.compareView.closePopovers(); d.addons.closePopovers(); return; }
      if (d.drawings.hasActiveMode()) { d.drawings.clearRange(); try { d.win?.__KLINE_DRAW?.clearSelection?.(); } catch (e) {} return; }
      if (st.focusMode) return d.store.toggleFocus(false);
      if (st.leftListOpen) return d.store.toggleLeftList(false);
      if (((d.win && d.win.innerWidth) || 1440) < 1100 && st.viewMode !== 'split' && st.rightDrawerOpen) return d.store.toggleRightDrawer();
      if (!d.embedded) d.close(); return;
    }
    if (isEditable(ev.target) || (d.doc && isEditable(d.doc.activeElement))) return;
    const k = ev.key, kl = String(k || '').toLowerCase();
    if (ev.altKey && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey) {
      if (ALT_PERIODS[k]) { ev.preventDefault(); return d.selectPeriod(ALT_PERIODS[k]); }
      const ak = /^[a-z]$/i.test(k) ? kl : (/^Key([A-Z])$/.test(ev.code || '') ? ev.code.slice(3).toLowerCase() : '');
      if (ak && letterKeys[ak]) { ev.preventDefault(); ev.stopImmediatePropagation(); letterKeys[ak](); return; }
    }
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && (kl === 'z' || kl === 'y')) { const ok = (kl === 'y' || ev.shiftKey) ? d.drawings.redo() : d.drawings.undo(); if (ok) { ev.preventDefault(); d.chrome.showToast((kl === 'y' || ev.shiftKey) ? '已重做划线' : '已撤回划线', 'ok'); } return; }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (k === 'ArrowUp' || k === 'PageUp') { if (hasOpenFloat()) return; ev.preventDefault(); if (st.viewMode === 'compare') d.compareView.pageBy(-1); else d.navStock(-1, !!ev.repeat); return; }
    if (k === 'ArrowDown' || k === 'PageDown') { if (hasOpenFloat()) return; ev.preventDefault(); if (st.viewMode === 'compare') d.compareView.pageBy(1); else d.navStock(1, !!ev.repeat); return; }
    if (k === 'ArrowRight' && typeof d.keyPolicy?.onArrowRight === 'function') { ev.preventDefault(); d.keyPolicy.onArrowRight(ev); return; }
    if ((k === 'ArrowLeft' || k === 'ArrowRight') && !d.customDrawer && !d.keyPolicy?.onArrowRight && !hasOpenFloat() && st.viewMode !== 'compare' && ((st.viewMode === 'single' && isIntradayPeriod(st.period)) || (st.viewMode === 'split' && !!d.isSplitIntraFocused?.())) && !st.isTi) { ev.preventDefault(); ev.stopImmediatePropagation(); d.stepIntradayDay?.(k === 'ArrowLeft' ? -1 : 1, !!ev.repeat); return; }
    if (k === ' ') { if ((d.keyPolicy?.disableSpace || d.win?.__v2SimShell?.isReplay?.()) && !ev.shiftKey) return; ev.preventDefault(); if (st.viewMode === 'compare') d.compareView.toggleIntraday(); else if (st.viewMode === 'split') d.toggleSplitFocus(); else d.store.toggleIntradayCandle(); return; }
    if (k === '/' || /^[0-9]$/.test(k)) { ev.preventDefault(); return d.chrome.openSearch(k === '/' ? '' : k); }
    if (k === 'Tab') { ev.preventDefault(); if (isIntradayPeriod(st.period) && st.viewMode !== 'split') return; const n = Number(st.activeTpl) === 1 ? 0 : 1; d.store.switchTpl(n); d.chrome.showToast('已切换K线指标模板' + (n === 1 ? '②' : '①'), 'ok'); return; }
    if (k === 'Delete' || k === 'Backspace') { if (d.drawings.deleteSelected() > 0) { ev.preventDefault(); d.chrome.showToast('划线已删除', 'ok'); } return; }
    if (k === 'Home') { ev.preventDefault(); return d.candleChart.resetView(); }
    if (isWizard() && /^[a-z]$/i.test(k)) { ev.preventDefault(); return d.chrome.openSearch(k); }
    const fn = letterKeys[kl] || bracketKeys[k]; if (fn) { ev.preventDefault(); fn(); }
  };
}

export function createKlineHost(store, dataCache, opts) {
  const cfg = opts || {}, doc = cfg.doc || (typeof document !== 'undefined' ? document : null);
  if (!doc) return createNoopHost(store);
  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null), embedded = !!cfg.embedded;
  const customDrawerCfg = cfg.customDrawer || null, keyPolicy = cfg.keyPolicy || null, keepSplitDrawer = !!(customDrawerCfg && customDrawerCfg.keepInSplit !== false);
  injectV2Css(doc);
  let destroyed = false, remoteLoaded = false, opening = false, syncingCmpPeriod = false, loadSeq = 0, liveTick = 0, liveTimer = 0, prefetchTimer = 0, repeatTimer = 0, dayStepTimer = 0, repeatCoalescing = false, stepInFlight = false, lastStepTs = 0, cmpMounted = false, lastCmpListKey = '';
  let drawMagnet = false, drawPin = false, drawVisible = true, pendingWheelDays = 0, blindMaskOn = !!(cfg.chromePolicy && cfg.chromePolicy.blindMask), lastCandleSig = '', lastCandleKey = '', lastCandleHasChips = false, lastIntraSig = '', lastIntraKey = '';
  let lastIntraPayload = null, curVolDiff = null, lastAlerts = [], lastOrderCtx = null, lastTrades = null, lastDefaultCandle = null, lastDefaultIntra = null, lastBoards = null, lastScoreModel = null, preSplitTab = null, lastVisKey = '', pendingLoad = null;
  let externalTrades = null, externalExtraLines = null, externalCost = null, customDrawerHandle = null, customTimeFmt = typeof cfg.timeFormatter === 'function' ? cfg.timeFormatter : null, customTickFmt = typeof cfg.tickMarkFormatter === 'function' ? cfg.tickMarkFormatter : null;
  let indPanel = null, overlays = null, candleChart = null, intradayChart = null, drawings = null, addons = null, overlayDrag = null, helperDrag = null, curHelperLines = [], compareView = null, drawers = null, splitCtl = null, resizeRaf1 = 0, resizeRaf2 = 0;
  const tape = createIntradayTapeStore(dataCache), cleanups = [];

  const stNow = () => store.get();
  const isReplayNow = () => !!(win && win.__v2SimShell && typeof win.__v2SimShell.isReplay === 'function' && win.__v2SimShell.isReplay());
  const isSpaceDelegated = () => !!(keyPolicy?.disableSpace || isReplayNow());
  const openRightTab = (tab) => { if (customDrawerCfg) return; const st = stNow(); store.setRightDrawerTab(tab); if (!st.rightDrawerOpen && st.viewMode !== 'split') store.toggleRightDrawer(tab); chrome.syncAll(); };
  const openSectorChip = (code, name) => { if (!dispatchOpenSector(doc, code, name)) chrome.showToast('无法打开板块：' + (name || code), 'warn'); };
  const renderBoardsNow = () => { chrome.els.intraBoards.hidden = true; chrome.els.intraHudScore.hidden = true; if (blindMaskOn) { chrome.els.candleBoards.hidden = true; return; } renderBoardStrip(chrome.els.candleBoards, lastBoards, lastScoreModel, stNow().settings?.tools?.infoDensity || 'standard'); };
  const queueLoad = (o) => { pendingLoad = Object.assign(pendingLoad || {}, o || {}); Promise.resolve().then(() => { if (destroyed || !pendingLoad) return; const x = pendingLoad; pendingLoad = null; loadCurrent(x); }); };
  const setPreviewAll = (price, side, label) => { if (price != null && Number.isFinite(Number(price)) && Number(price) > 0) { candleChart?.setPreviewLine?.(price, side, label); intradayChart?.setPreviewLine?.(price, side, label); } else { candleChart?.clearPreviewLine?.(); intradayChart?.clearPreviewLine?.(); } };
  const getLastPriceNow = () => { const st = stNow(); return (isIntradayPeriod(st.period) && st.viewMode !== 'split') ? (intradayChart?.getLastPrice?.() || candleChart?.getLastPrice?.()) : (candleChart?.getLastPrice?.() || intradayChart?.getLastPrice?.()); };
  const effectiveTimeFmt = () => (customTimeFmt || (!blindMaskOn ? null : (t) => { const bars = candleChart?.getLcHandle?.()?.bars || [], i = bars.findIndex((b) => b && b.time === t); return i >= 0 ? ('Day ' + (i + 1)) : 'Day'; }));
  const formatBarDate = (bar) => (!bar ? '' : (customTimeFmt ? String(customTimeFmt(bar.time) || '') : (blindMaskOn ? (() => { const i = (candleChart?.getLcHandle?.()?.bars || []).indexOf(bar); return i >= 0 ? ('Day ' + (i + 1)) : '盲测'; })() : '')));
  const handlePickOrder = (info) => {
    const o = info || {}, pane = isIntradayPeriod(stNow().period) ? 'intraday' : 'candle';
    if (customDrawerCfg) {
      if (o.tab === 'cond') overlayDrag?.startDragAdjust?.({ mode: 'cond', condType: o.condType || 'stop_loss', price: o.price || getLastPriceNow(), side: o.side, pane });
      else if (o.tab === 'list') { if (typeof customDrawerCfg.onOpenOrders === 'function') customDrawerCfg.onOpenOrders(o); else chrome.showToast('请在右侧控制台查看委托与条件单记录', 'ok'); }
      else if (o.price > 0) overlayDrag?.startDragAdjust?.({ mode: 'order', price: o.price, side: o.side === 'sell' ? 'sell' : 'buy', pane });
      return;
    }
    openRightTab('order'); drawers?.order?.prefill?.(o);
  };
  const cancelResize = () => { const cAF = win?.cancelAnimationFrame || clearTimeout; if (resizeRaf1) { cAF(resizeRaf1); resizeRaf1 = 0; } if (resizeRaf2) { cAF(resizeRaf2); resizeRaf2 = 0; } };
  const resizeAll = () => { if (destroyed || !stNow().open) return; candleChart?.resize?.(); intradayChart?.repaint?.(); overlayDrag?.reposition?.(); };
  const scheduleResize = () => { cancelResize(); const rAF = win?.requestAnimationFrame || ((fn) => setTimeout(fn, 16)); resizeRaf1 = rAF(() => { resizeRaf1 = 0; resizeAll(); resizeRaf2 = rAF(() => { resizeRaf2 = 0; resizeAll(); }); }); };
  const primaryCostIdOf = (st) => (externalCost && num(externalCost.price) > 0 ? 'cost:ext' : ((lastOrderCtx?.account?.positions?.[st.code]?.cost_price > 0 || lastTrades?.cost?.paper > 0) ? 'cost:paper' : 'cost:live')), isPrimaryCostLocked = () => { const st = stNow(); return isHelperLineLocked(st, { id: primaryCostIdOf(st), kind: 'cost' }); };
  function syncExtraLines() {
    if (!candleChart || !intradayChart || !overlayDrag) return;
    const st = stNow(), t = st.settings?.tools || {}, mk = st.marks || {}, lines = (curHelperLines = buildHelperLines({ state: st, lastTrades, lastOrderCtx, lastAlerts, externalCost, externalExtraLines, addons, draggingLineId: helperDrag?.getDraggingId?.() }));
    overlayDrag.syncCostHandles(resolvePrimaryCost({ state: st, lastTrades, lastOrderCtx, externalCost }), !isPrimaryCostLocked() && !!(t.cost || mk.cost) && !!(st.open && st.viewMode !== 'compare'));
    const hidePill = overlayDrag.hasCostHandle(); candleChart.setHideCostPill(hidePill); intradayChart.setHideCostPill(hidePill); candleChart.setExtraLines(lines); intradayChart.setExtraLines(lines);
    if (overlayDrag.hasLinkedPreview?.()) overlayDrag.reposition();
  }
  function syncIntraHudAndFoot(activeSer) {
    const st = stNow(), dc = intradayChart?.getDayCount?.() || 1, ser = activeSer || intradayChart?.getActiveSeries?.(), isMulti = !!(ser && ser.days > 1 && dc > 1);
    if (lastDefaultIntra) {
      const info = (isMulti && ser.lastIdx >= 0) ? { inAuction: false, isMultiDay: true, dayCount: ser.days, slotIdx: ser.lastIdx, time: ser.times[ser.lastIdx], date: ser.dates[ser.lastIdx] || ser.date, price: ser.close[ser.lastIdx], pct: ser.pct[ser.lastIdx], avg: ser.avg[ser.lastIdx], cumAmt: ser.cumAmt[ser.lastIdx] } : Object.assign({}, lastDefaultIntra, { isMultiDay: false, dayCount: 1 });
      chrome.renderIntradayHud(info, isMulti ? null : curVolDiff, st);
    }
    if (st.viewMode === 'single' && isIntradayPeriod(st.period) && ser && ser.ok) {
      if (isMulti) { const d0 = ser.dayDates?.[0] || '', d1 = ser.dayDates?.[ser.dayDates.length - 1] || ''; chrome.setFootNote((!blindMaskOn && d0 && d1) ? `${ser.days}日分时 · ${fmtDate8(d0)} ~ ${fmtDate8(d1)}` : `${ser.days}日分时`); }
      else { const dTxt = blindMaskOn ? '' : fmtDate8(ser.date || st.intradayDate || ''), preOpen = ser.isPreOpenPlaceholder || (ser.auction?.length > 0 && ser.filled === 0); chrome.setFootNote(preOpen ? (dTxt ? `竞价 · ${dTxt} · ${ser.auction.length}笔` : '') : (dTxt ? `分时 · ${dTxt} · ${ser.filled}点` : `分时 · ${ser.filled}点`)); }
    }
    if (st.viewMode === 'split') chrome.syncAll();
  }
  const syncTapeToChart = (code, anchor) => { const sl = tape.sliceForAnchor(code, anchor); if (sl) intradayChart.setMultiTape(sl); };
  const kickPrefetch = (code, anchor) => { if (!customDrawerCfg && !blindMaskOn) tape.maybePrefetchOlder(code, anchor, () => { if (!destroyed && stNow().code === code) { syncTapeToChart(code, stNow().intradayDate || lastIntraPayload?.date || ''); syncIntraHudAndFoot(); } }); };
  function commitDayAnchor(code, nextD, anchor8, hitDay) {
    lastStepTs = Date.now();
    repeatCoalescing = true; try { store.set({ intradayDate: nextD }); candleChart.setAnchorDate(stNow().viewMode === 'split' ? nextD : null); chrome.syncAll(); } finally { repeatCoalescing = false; }
    if (hitDay) {
      lastIntraPayload = hitDay; intradayChart.setData(hitDay, { multiTape: tape.sliceForAnchor(code, anchor8), showAuction: !isGlobalIndex(code), keepDayCount: true });
      const s1 = buildIntradayVolSeries(hitDay);
      if (s1.lastIdx >= 0) { chrome.updateQuote(s1.lastClose, s1.lastPct); lastDefaultIntra = { inAuction: false, slotIdx: s1.lastIdx, time: s1.slots[s1.lastIdx], date: s1.date, price: s1.lastClose, pct: s1.lastPct, avg: s1.avg[s1.lastIdx] != null && s1.pre > 0 ? s1.pre * (1 + s1.avg[s1.lastIdx] / 100) : null, cumAmt: s1.lastCumAmt }; }
      syncIntraHudAndFoot(); drawers?.order?.syncFallbackPrice?.();
    }
    kickPrefetch(code, anchor8);
  }
  function applyDayStep(code, res, isRepeat) {
    if (!res.changed) { if (res.atStart && !isRepeat) chrome.showToast('已到最早可查分时交易日', 'warn'); return false; }
    const nextD = res.intradayDate, anchor8 = nextD || res.resolvedDate, dc = intradayChart?.getDayCount?.() || 1;
    if (dc > 1 && tape.hasWindow(code, anchor8, dc)) { commitDayAnchor(code, nextD, anchor8, tape.getDay(code, anchor8)); return true; }
    if (dc > 1 && dataCache?.getIntradayMulti) {
      stepInFlight = true;
      const fail = () => { commitDayAnchor(code, nextD, anchor8, null); loadCurrent({ force: false, keepDayCount: true }); };
      dataCache.getIntradayMulti(code, 10, { end: anchor8, scope: 'step_multi' }).then((md) => {
        if (destroyed || stNow().code !== code) return;
        tape.mergeTape(code, md, { end: anchor8, askDays: 10 });
        const hit = tape.getDay(code, anchor8); if (hit) commitDayAnchor(code, nextD, anchor8, hit); else fail();
      }).catch((err) => { if (err?.name !== 'AbortError' && !destroyed && stNow().code === code) fail(); }).finally(() => { stepInFlight = false; });
      return true;
    }
    commitDayAnchor(code, nextD, anchor8, tape.getDay(code, anchor8));
    if (dayStepTimer) { clearTimeout(dayStepTimer); dayStepTimer = 0; }
    if (isRepeat) dayStepTimer = setTimeout(() => { dayStepTimer = 0; if (!destroyed) loadCurrent({ force: false, keepDayCount: true }); }, 60); else loadCurrent({ force: false, keepDayCount: true });
    return true;
  }
  function stepIntradayDay(delta, isRepeat) {
    const st = stNow();
    if (destroyed || !st.open || !st.code || st.isTi || customDrawerCfg || blindMaskOn || stepInFlight || (isRepeat && Date.now() - lastStepTs < 180)) return false;
    const code = st.code, curAnchor = st.intradayDate || normD8(lastIntraPayload?.date) || null, res = stepTradingDay(tape.getKnownCal(code, lastIntraPayload?.date), curAnchor, delta);
    if (!res.changed && delta < 0 && !tape.hasFullCal(code) && dataCache?.getCandle) {
      stepInFlight = true;
      tape.ensureCal(code, lastIntraPayload?.date).then((full) => { stepInFlight = false; if (!destroyed && stNow().code === code) applyDayStep(code, stepTradingDay(full, stNow().intradayDate || normD8(lastIntraPayload?.date) || null, delta), isRepeat); }).catch(() => { stepInFlight = false; });
      return true;
    }
    return applyDayStep(code, res, isRepeat);
  }

  // 1. Chrome DOM Skeleton
  const chrome = createHostChrome(store, dataCache, {
    doc, embedded, container: cfg.container || null, chromePolicy: cfg.chromePolicy || null, customDrawer: customDrawerCfg,
    isSpaceDelegated, formatBarDate, getIntraDayCount: () => intradayChart?.getDayCount?.() || 1, hasActiveLayers: () => indPanel.hasActiveLayers(),
    onClose: () => close(), onHistToday: () => { store.set({ intradayDate: null }); candleChart.setAnchorDate(null); },
    onToggleSplitLock: () => { const n = !stNow().settings?.tools?.splitDateLock; store.applySettings({ tools: { splitDateLock: n } }); chrome.showToast(n ? '已锁定复盘日期：切股保持同一日分时' : '已解锁日期：切股自动回今日分时', 'ok'); },
    onOpenSector: openSectorChip, onToggleBoardExpand: () => renderBoardsNow(), onSelectPeriod: (p) => selectPeriod(p), onSelectMode: (m) => store.setViewMode(m),
    onToggleSplitLayout: () => { const nl = stNow().splitLayout === 'tb' ? 'lr' : 'tb'; store.setViewMode('split', nl); chrome.showToast(nl === 'tb' ? '分屏切换：上下布局' : '分屏切换：左K线 + 右上信息 + 右下分时', 'ok'); },
    onOpenInd: (a) => { overlays.closeMenus(); const st = stNow(); if (isIntradayPeriod(st.period) && st.viewMode !== 'split') indPanel.openIntradayIndicators(a); else indPanel.openIndicators(a); },
    onOpenIntraInd: (a) => { overlays.closeMenus(); indPanel.openIntradayIndicators(a); }, onOpenLayers: (a) => { overlays.closeMenus(); indPanel.openLayers(a); },
    onSwitchTpl: () => { const st = stNow(); if (isIntradayPeriod(st.period) && st.viewMode !== 'split') return; const n = Number(st.activeTpl) === 1 ? 0 : 1; store.switchTpl(n); chrome.showToast('已切换K线指标模板' + (n === 1 ? '②' : '①'), 'ok'); },
    onOpenWatch: (a) => { indPanel.close(); overlays.openWatchPopover(a); }, onRefresh: () => refresh(true),
    onToggleList: () => store.toggleLeftList(), onToggleRight: () => store.toggleRightDrawer(), onToggleFocus: (f) => store.toggleFocus(f),
    onSelectStock: (c, nm) => { const st = stNow(), keepD = (st.viewMode === 'split' && st.settings?.tools?.splitDateLock && st.intradayDate) ? st.intradayDate : null; store.switchStock(c, nm, keepD ? { intradayDate: keepD } : undefined); },
    onPickSearch: (it) => { if (stNow().viewMode === 'compare') store.setViewMode('single'); store.switchStock(it.code, it.name || it.code); },
    onSelectRightTab: (tab) => { store.setRightDrawerTab(tab); if (!stNow().rightDrawerOpen && stNow().viewMode !== 'split') store.toggleRightDrawer(tab); },
    onSelectDrawTool: (id) => drawings.setActiveTool(drawings.getActiveTool() === id ? null : id),
    onDrawAction: (act) => {
      const syncD = () => chrome.setDrawState({ tool: drawings.getActiveTool(), magnet: drawMagnet, pin: drawPin, visible: drawVisible, canUndo: drawings.canUndo() });
      if (act === 'label') overlays.openLabelDialog(null); else if (act === 'magnet') { drawMagnet = drawings.setMagnet(!drawMagnet); syncD(); }
      else if (act === 'pin') { drawPin = drawings.setPin(!drawPin); syncD(); chrome.showToast(drawPin ? '连续画线已开启' : '连续画线已关闭', 'ok'); }
      else if (act === 'undo') { if (drawings.undo()) chrome.showToast('已撤回划线', 'ok'); } else if (act === 'visible') { drawVisible = drawings.setVisible(!drawVisible); syncD(); }
      else if (act === 'clear') { drawings.clearCode(); chrome.showToast('已清空本票画线', 'ok'); } else if (act === 'collapse') store.toggleDrawRail();
    },
    onToggleVolDiff: () => { const n = !stNow().volDiffOn; store.setVolDiff(n); chrome.showToast(n ? '已开启成交量对比背景' : '已隐藏成交量对比背景', 'ok'); },
    onToggleVolDiffBase: () => { const n = stNow().volDiffBase === 'ma5' ? 'prev' : 'ma5'; store.setVolDiff(undefined, n); chrome.showToast('量比基准：' + (n === 'ma5' ? '较5日均' : '较昨日'), 'ok'); },
  });

  // 2. Capture-Phase 7-Layer Escape & Full Keyboard Engine
  const closeDrawingPop = () => { const pop = doc.getElementById('klv2-popover'); if (pop && !pop.hidden && pop.dataset.owner === 'drawings') { pop.hidden = true; pop.innerHTML = ''; pop.dataset.owner = ''; return true; } return false; };
  function navStock(delta, isRepeat) {
    const st = stNow(), keepD = (st.viewMode === 'split' && st.settings?.tools?.splitDateLock && st.intradayDate) ? st.intradayDate : null;
    if (!store.navList(delta)) return;
    if (keepD && stNow().intradayDate !== keepD) store.set({ intradayDate: keepD });
    chrome.syncListActive();
    if (isRepeat) { repeatCoalescing = true; if (repeatTimer) clearTimeout(repeatTimer); repeatTimer = setTimeout(() => { repeatTimer = 0; repeatCoalescing = false; loadCurrent({ force: false }); }, 40); }
  }
  const selectPeriod = (p, po) => {
    if (stNow().viewMode === 'compare') { const cp = isIntradayPeriod(p) ? 'intraday' : p; compareView.setPeriod(cp); syncCompareHeaderPeriod(cp); return; }
    if (p === 't5') { intradayChart?.setDayCount?.(5, { silent: true }); store.setPeriod('t', po); syncIntraHudAndFoot(); return; }
    if (p === 't' && stNow().period === 't' && !po) return;
    store.setPeriod(p, po);
  };
  const cyclePeriod = (dir) => { const st = stNow(), list = st.isTi ? ['d', 'w'] : PERIOD_CYCLE, i = list.indexOf(st.period === 't5' ? 't' : st.period); selectPeriod(list[((i < 0 ? 0 : i) + dir + list.length) % list.length]); };
  const onKeyDown = createKlineKeyHandler({
    store, chrome, doc, win, embedded, keyPolicy, customDrawer: customDrawerCfg, selectPeriod, cyclePeriod, navStock, stepIntradayDay,
    isSplitIntraFocused: () => Boolean(chrome.els.intradayPane?.classList?.contains?.('is-focused')), refresh, close, closeDrawingPop, toggleSplitFocus: () => splitCtl.toggleFocus(),
    get overlays() { return overlays; }, get indPanel() { return indPanel; }, get drawings() { return drawings; }, get compareView() { return compareView; }, get addons() { return addons; }, get candleChart() { return candleChart; }, get overlayDrag() { return overlayDrag; }, get helperDrag() { return helperDrag; },
  });
  doc.addEventListener('keydown', onKeyDown, true); cleanups.push(() => doc.removeEventListener('keydown', onKeyDown, true));

  // 3. Sub-controllers
  const refreshOrderCtx = () => { if (customDrawerCfg) { syncExtraLines(); return Promise.resolve(); } const s = stNow(); if ((s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'order') return drawers?.order?.refresh?.(true); return typeof fetch === 'function' ? fetch('/api/order/list', { cache: 'no-store', headers: drawers?.order?.getOrderHeaders?.() || {} }).then((r) => (r.ok ? r.json() : null)).then((j) => { if (!destroyed && j) { lastOrderCtx = { orders: j.orders || [], conditions: j.conditions || [], account: j.account || null }; syncExtraLines(); } }).catch(() => {}) : Promise.resolve(); }, onHelperDown = (pane, ev, hit) => (!hit || hit.locked ? false : (hit.kind === 'cost' ? (overlayDrag?.beginCostDragFromLine?.(pane, ev) || false) : (helperDrag?.beginLineDrag?.(pane, ev, hit) || false)));
  indPanel = createIndPanel(store, dataCache, { onResetTugPos: () => { candleChart.resetTugPos?.(); chrome.showToast('已重置多空拔河微条位置', 'ok'); } });
  overlays = createOverlayController(store, dataCache, {
    onToast: (m, k) => chrome.showToast(m, k), onWatchChange: (on) => chrome.setWatchActive(on),
    onAlertsChange: (list) => { lastAlerts = Array.isArray(list) ? list : []; addons?.setAlerts?.(lastAlerts); syncExtraLines(); },
    onOrder: handlePickOrder, onResetView: () => candleChart.resetView(),
    onPreviewLine: setPreviewAll, onClearPreview: () => { if (!overlayDrag?.isActive?.() && !helperDrag?.isActive?.() && !overlayDrag?.restoreLinkedPreview?.()) setPreviewAll(null, null, ''); },
    onDragAdjust: (o) => overlayDrag?.startDragAdjust?.(o), onSelectDrawTool: (id) => drawings.setActiveTool(id),
    onClearDrawings: () => { drawings.clearCode(); chrome.showToast('已清空本票画线', 'ok'); },
    onOpenSettings: () => indPanel.openLayers(chrome.els.layersBtn), onSubmitAlert: cfg.onSubmitAlert || null, getHelperLines: () => curHelperLines, onCancelOrder: (id) => helperDrag?.cancelOrder?.(id), onCancelCond: (id) => helperDrag?.cancelCond?.(id),
    getLastPrice: getLastPriceNow, getChromePolicy: () => chrome.getChromePolicy(), getHeaderName: () => chrome.getHeaderName(), skipRemoteAlerts: () => !!(customDrawerCfg || blindMaskOn),
  });
  function syncCompareHeaderPeriod(cp) {
    const sp = cp === 'intraday' ? 't' : cp; if (!sp) return;
    const patch = { period: sp };
    if (isCandlePeriod(sp)) { patch.lastCandlePeriod = sp; if (MINUTE_PERIODS.indexOf(sp) >= 0) patch.minutePick = sp; }
    syncingCmpPeriod = true; try { store.set(patch); chrome.syncAll(); } finally { syncingCmpPeriod = false; }
  }
  candleChart = createCandleChart(chrome.els.candlePane, store, dataCache, {
    timeFormatter: effectiveTimeFmt(), tickMarkFormatter: customTickFmt,
    onCrosshair: (info) => {
      const st = stNow(); if (st.viewMode === 'compare' || (st.viewMode === 'single' && isIntradayPeriod(st.period))) return;
      addons?.onCrosshair?.(info); if (!info) { if (lastDefaultCandle) chrome.renderCandleHud(lastDefaultCandle.bar, lastDefaultCandle.prev, lastDefaultCandle.ind, st.settings); return; }
      chrome.renderCandleHud(info.bar, info.prevBar, info.indicators, st.settings);
    },
    onHelperLineHover: (hit) => overlayDrag?.setCostHover?.(!!(hit && !hit.locked && hit.kind === 'cost')),
    onHelperLinePointerDown: (ev, hit) => onHelperDown('candle', ev, hit),
    onRightClick: (pt) => overlays.openContextMenu(pt.event, { price: pt.price, bar: pt.bar, pane: 'candle', period: isCandlePeriod(stNow().period) ? stNow().period : (stNow().lastCandlePeriod || 'd'), hitLine: (() => { const h = candleChart.hitTestHelper?.(pt.y, pt.x); return (h && h.inPill) ? h : (addons?.hitTestMaTag?.(pt.x, pt.y) || h || null); })() }),
    onViewportChange: () => overlayDrag?.reposition?.(), isDrawingActive: () => !!drawings.getActiveTool(),
    onClickCandle: (date8) => {
      const st = stNow(); if (st.viewMode !== 'split' || st.isTi || !date8) return;
      const kd = candleChart.getLcHandle()?.bars || [], lastD8 = kd.length ? normD8(kd[kd.length - 1].t8) : '';
      const nextD = (date8 === lastD8 && date8 === todayStr8()) ? null : date8;
      if (nextD !== st.intradayDate) { store.set({ intradayDate: nextD }); candleChart.setAnchorDate(nextD); }
    },
    onDblClickCandle: (date8) => { if (!date8 || stNow().isTi) return; if (stNow().viewMode === 'split') { store.set({ intradayDate: date8 }); candleChart.setAnchorDate(date8); } else store.setPeriod('t', { intradayDate: date8 }); },
    onClickXdxr: (ev, x, y) => { if (!blindMaskOn) overlays.showXdxrTip(ev, x, y); },
    onNeedMoreLeft: (oldest) => {
      const st = stNow(), codeAt = st.code, p = isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd');
      dataCache.getCandleMore(codeAt, p, oldest, { includeMf: false, limit: 240, scope: 'more' }).then((res) => {
        if (destroyed || stNow().code !== codeAt) return;
        if ((isCandlePeriod(stNow().period) ? stNow().period : (stNow().lastCandlePeriod || 'd')) !== p || !res) { candleChart.setData(null, { appendOlder: true, failed: true }); return; }
        if (p === 'd') tape.recordCal(codeAt, (res.bars || []).map((b) => b?.t8 || b?.t || b?.date));
        candleChart.setData(res, { appendOlder: true, code: codeAt, period: p }); updateCandleFootNote(res.notice);
      }).catch(() => { if (!destroyed) candleChart.setData(null, { appendOlder: true, failed: true }); });
    },
  });
  intradayChart = createIntradayChart(chrome.els.intradayPane, store, dataCache, {
    onCrosshair: (info) => {
      const st = stNow(); if (st.viewMode === 'compare' || (st.viewMode === 'single' && !isIntradayPeriod(st.period))) return;
      if (!info) { syncIntraHudAndFoot(); return; }
      chrome.renderIntradayHud(info, info.isMultiDay ? null : curVolDiff, st);
    },
    onHelperLineHover: (hit) => overlayDrag?.setCostHover?.(!!(hit && !hit.locked && hit.kind === 'cost')),
    onHelperLinePointerDown: (ev, hit) => onHelperDown('intraday', ev, hit),
    onDayCountChange: (_dc, ser) => { const st = stNow(); if (!st.isTi) { syncIntradayOverlays(st.code, _dc > 1, loadSeq); if (_dc === 1 && lastIntraPayload && !Array.isArray(lastIntraPayload.auction)) loadCurrent({ force: false, soft: true, onlyIntraday: true, keepDayCount: true }); } syncIntraHudAndFoot(ser); },
    onNeedMultiTape: (wantD) => {
      const st = stNow(); if (customDrawerCfg || st.isTi || !dataCache?.getIntradayMulti) return;
      pendingWheelDays = Math.min(10, Math.max(2, Number(wantD) || 2));
      const anchor = st.intradayDate || '', code = st.code;
      dataCache.getIntradayMulti(code, 10, { end: anchor || undefined, scope: 'main_multi' }).then((md) => {
        if (destroyed || stNow().code !== code) return;
        tape.mergeTape(code, md, { end: anchor || undefined, askDays: 10 }); syncTapeToChart(code, anchor); kickPrefetch(code, anchor || lastIntraPayload?.date || '');
        if (pendingWheelDays > 1) { const t = Math.min(pendingWheelDays, intradayChart.getMaxDays()); pendingWheelDays = 0; if (t > 1) intradayChart.setDayCount(t); }
      }).catch(() => {});
    },
    onStepDay: (customDrawerCfg || blindMaskOn) ? null : (delta) => stepIntradayDay(delta, false),
    onViewportChange: () => overlayDrag?.reposition?.(),
    onRightClick: (info) => overlays.openContextMenu(info.event, { price: info.price, x: info.clientX, y: info.clientY, pane: 'intraday', period: 't', hitLine: intradayChart.hitTestHelper?.(info.y, info.x) || null }),
  });
  drawings = createDrawingController(store, dataCache, () => candleChart, {
    onToolChange: (tool) => chrome.setDrawState({ tool, magnet: drawMagnet, pin: drawPin, visible: drawVisible, canUndo: drawings.canUndo() }),
    onHistoryChange: (hs) => chrome.setDrawState({ tool: drawings.getActiveTool(), magnet: drawMagnet, pin: drawPin, visible: drawVisible, canUndo: !!(hs && hs.canUndo) }),
    onToast: (m, k) => chrome.showToast(m, k),
    onContextMenu: (ev, info) => overlays.openContextMenu(ev, Object.assign({}, info, { pane: 'candle', period: isCandlePeriod(stNow().period) ? stNow().period : (stNow().lastCandlePeriod || 'd'), hitLine: (() => { const h = candleChart.hitTestHelper?.(info.y, info.x); return (h && h.inPill) ? h : (addons?.hitTestMaTag?.(info.x, info.y) || h || null); })() })),
  });
  drawings.attach(candleChart.getLcHandle(), chrome.els.candlePane);
  addons = createHostAddons({ store, chrome, candleChart, overlays, dataCache, onSyncExtraLines: syncExtraLines, initialBlindMask: blindMaskOn, skipRemoteAddons: !!customDrawerCfg });
  overlayDrag = createOverlayDragController({
    doc, embedded, isActive: keyPolicy?.isActive, isCostLocked: isPrimaryCostLocked, candlePane: chrome.els.candlePane, intradayPane: chrome.els.intradayPane, candleChart, intradayChart,
    getState: stNow, getLastPrice: getLastPriceNow, getAvailCash: () => lastOrderCtx?.account?.available_cash || 0, getOrderHeaders: () => drawers?.order?.getOrderHeaders?.() || {},
    onBeforeOpen: () => { helperDrag?.cancel?.(); overlays?.closeMenus?.({ keepPreview: true }); }, onPreviewLine: setPreviewAll, onClearPreview: () => setPreviewAll(null, null, ''),
    onLinkedPriceChange: (px) => { if (!customDrawerCfg) drawers?.order?.setExternalPrice?.(px); },
    onCostHoverChange: (on) => { const cid = on ? primaryCostIdOf(stNow()) : null; candleChart.setHelperHover(cid); intradayChart.setHelperHover(cid); },
    onAddAlert: (tp, ex) => overlays.addAlert(tp, ex), onSubmitOrder: cfg.onSubmitOrder || null, onSubmitCondOrder: cfg.onSubmitCondOrder || null,
    onSubmitAlert: cfg.onSubmitAlert || null, onToast: (m, k) => chrome.showToast(m, k),
    onOrderSubmitted: () => refreshOrderCtx(), onCostTagContextMenu: (ev, pane, ci) => { const cid = primaryCostIdOf(stNow()), lb = (ci.label || '成本') + ' ' + Number(ci.price).toFixed(2); overlays.openContextMenu(ev, { price: ci.price, pane, hitLine: { id: cid, kind: 'cost', price: ci.price, cleanLabel: lb, pillText: lb, inPill: true, raw: { id: cid, kind: 'cost', price: ci.price, label: lb } } }); },
  });
  helperDrag = createHelperLineDragController({ doc, embedded, isActive: keyPolicy?.isActive, candlePane: chrome.els.candlePane, intradayPane: chrome.els.intradayPane, candleChart, intradayChart, getState: stNow, getLastPrice: getLastPriceNow, getOrderHeaders: () => drawers?.order?.getOrderHeaders?.() || {}, getAlerts: () => lastAlerts, onBeforeDrag: () => { overlays?.closeMenus?.(); overlayDrag?.cancelAll?.(); }, onPreviewLine: setPreviewAll, onClearPreview: () => { if (!overlayDrag?.restoreLinkedPreview?.()) setPreviewAll(null, null, ''); }, onSyncLines: syncExtraLines, onOptimisticAlertUpdate: (dpId, patch) => overlays?.updateAlertLocal?.(dpId, patch), onOptimisticOrderUpdate: (oid, px) => { (lastOrderCtx?.orders || []).forEach((o) => { if (o.paper_order_id === oid) o.limit_price = px; }); }, onOptimisticCondUpdate: (cid, px) => { (lastOrderCtx?.conditions || []).forEach((c) => { if (c.cond_id === cid && c.trigger) c.trigger.price = px; }); }, onReloadAlerts: (c) => overlays?.loadAlerts?.(c), onRefreshOrders: refreshOrderCtx, onToast: (m, k) => chrome.showToast(m, k) });
  compareView = createCompareView(chrome.els.comparePane, store, dataCache, {
    onSelectStock: (code, name, sortedList) => { store.setViewMode('single'); store.switchStock(code, name, { list: sortedList }); },
    onPeriodChange: (cp) => { if (stNow().viewMode === 'compare') syncCompareHeaderPeriod(cp); },
    onToast: (m, k) => chrome.showToast(m, k), onProgress: (b) => chrome.setBusy(b, false),
  });
  drawers = mountRightDrawers({ chrome, store, dataCache, customDrawerCfg, openSectorChip, handlePickOrder, setPreviewAll, getLastPrice: getLastPriceNow, onOrderPreview: (p, side, lbl) => { setPreviewAll(p, side, lbl); overlayDrag?.syncLinkedPreview?.(p > 0 ? { price: p, side, label: lbl } : null); }, onOrderClearPreview: () => { overlayDrag?.clearLinkedPreview?.(false); setPreviewAll(null, null, ''); }, onOrderData: (ctx) => { lastOrderCtx = ctx; syncExtraLines(); } });
  splitCtl = bindSplitLayout({ chrome, stNow, keepSplitDrawer }); cleanups.push(() => splitCtl.cleanup()); overlays.mount(chrome.els.stage);

  // 5. Zero-Lag Data Pipeline
  const schedulePrefetch = () => { if (prefetchTimer) clearTimeout(prefetchTimer); prefetchTimer = setTimeout(() => { prefetchTimer = 0; const st = stNow(); if (!destroyed && st.open && st.viewMode !== 'compare' && st.list.length && st.listIdx >= 0) dataCache.prefetchNeighbors(st.list, st.listIdx, st.period, { includeMf: false }); }, 200); };
  const updateCandleFootNote = (notice) => {
    const st = stNow(), kd = candleChart.getLcHandle()?.bars || [];
    if (!kd.length || (st.viewMode === 'single' && isIntradayPeriod(st.period))) return;
    const last = kd[kd.length - 1], tail = blindMaskOn ? '' : ` · 至 ${last.t8 ? fmtDate8(last.t8) : (last.t || '')}`;
    chrome.setFootNote(`${isGlobalIndex(st.code) ? '' : '前复权 · '}${kd.length}根${tail}${notice ? ' · ' + notice : ''}`);
  };
  function paintCandlePayload(code, period, data, pOpts) {
    const st = stNow();
    if (data?.period_unavailable) { if (st.viewMode === 'single') chrome.setNotice('该周期暂不可用', data.unavailable_reason || '暂无数据', '切至日线', () => store.setPeriod('d')); return; }
    if (!Array.isArray(data?.bars) || !data.bars.length) { if (st.viewMode === 'single') chrome.setNotice('暂无 K 线数据', (data && (data.unavailable_reason || data.notice)) || (code + ' 该周期无数据'), period !== 'd' ? '切至日线' : '', () => store.setPeriod('d')); return; }
    if (period === 'd') tape.recordCal(code, data.bars.map((b) => b?.t8 || b?.t || b?.date), true);
    if (st.viewMode === 'single') chrome.setNotice('', '');
    if (data && data.boards) { lastBoards = data.boards; drawers.overview.setBoards(code, data.boards); renderBoardsNow(); }
    candleChart.setData(data, { code, period, soft: !!(pOpts && pOpts.soft), preserveRange: !!(pOpts && pOpts.preserveRange) });
    candleChart.setAnchorDate(st.viewMode === 'split' ? st.intradayDate : null);
    const kd = candleChart.getLcHandle()?.bars || [];
    if (kd.length) {
      const last = kd[kd.length - 1], prev = kd.length > 1 ? kd[kd.length - 2] : null, pct = prev && prev.close > 0 ? ((last.close / prev.close - 1) * 100) : null;
      if (st.viewMode === 'single') chrome.updateQuote(last.close, pct);
      drawers.overview.setLiveQuote(code, { last: last.close, change_pct: pct, pre_close: prev ? prev.close : null, turnover: last.turnover });
      lastDefaultCandle = { bar: last, prev, ind: candleChart.getIndicatorsAt(kd.length - 1) || { yellow: last.yellow, white: last.white } };
      addons.onCandleData(kd, lastDefaultCandle.ind); chrome.renderCandleHud(last, prev, lastDefaultCandle.ind, st.settings); updateCandleFootNote(data.notice); drawers?.order?.syncFallbackPrice?.();
    }
  }
  function loadCandleOverlays(code, period, seq) {
    const st = stNow(), t = st.settings?.tools || {}, mk = st.marks || {};
    if (externalTrades !== null) { candleChart.setTrades(externalTrades); syncExtraLines(); }
    else if (!customDrawerCfg && !st.isTi && !isGlobalIndex(code) && (t.bs !== false || t.cost || mk.cost)) dataCache.getTrades(code, { scope: 'main_aux' }).then((tr) => { if (!destroyed && seq === loadSeq) { lastTrades = tr; candleChart.setTrades(tr); syncExtraLines(); } }).catch(() => {});
    else { lastTrades = null; candleChart.setTrades([]); }
    if (!blindMaskOn && period === 'd' && !st.isTi && !isGlobalIndex(code) && t.adjust !== false) dataCache.getXdxr(code, { scope: 'main_aux' }).then((xd) => { if (!destroyed && seq === loadSeq) candleChart.setXdxr(xd); }).catch(() => {});
    else candleChart.setXdxr([]);
  }
  function syncIntradayOverlays(code, isMulti, seq) {
    const st = stNow();
    if (!isMulti && !st.intradayDate && !isGlobalIndex(code) && st.settings?.tools?.intradayChips) {
      Promise.all([dataCache.getVolumeProfile(code, { scope: 'main_aux' }).catch(() => null), dataCache.getVolumeTicks(code, { scope: 'main_aux' }).catch(() => null)]).then(([vp, tk]) => { if (!destroyed && seq === loadSeq) intradayChart.setChips(vp, tk); });
    } else intradayChart.setChips(null, null);
    if (externalTrades !== null) intradayChart.setTrades(externalTrades);
    else if (!customDrawerCfg && !isGlobalIndex(code) && st.marks?.bs) dataCache.getTrades(code, { scope: 'main_aux' }).then((tr) => { if (!destroyed && seq === loadSeq) intradayChart.setTrades(tr); }).catch(() => {});
    else intradayChart.setTrades([]);
  }
  const clearIntraEmpty = (title, body) => { lastDefaultIntra = null; curVolDiff = null; intradayChart.setVolDiff(null); chrome.renderIntradayHud(null); intradayChart.setData(null, { emptyTitle: title, emptyText: body, keepDayCount: true }); };
  const resetHistToday = () => { store.set({ intradayDate: null }); candleChart.setAnchorDate(null); };
  function paintIntradayPayload(code, data, seq, paintOpts) {
    const st = stNow(), isSoft = !!(paintOpts && paintOpts.soft), keepDc = !!(paintOpts && paintOpts.keepDayCount);
    lastIntraPayload = data; if (data?.date) tape.recordCal(code, [data.date]);
    const pre = num(data?.prev_close ?? data?.pre_close), hasPts = Array.isArray(data?.points) && data.points.length > 0, hasAuction = Array.isArray(data?.auction) && data.auction.length > 0 && pre > 0;
    if (!data || data.ok === false || (!hasPts && !hasAuction)) {
      const info = describeIntradayEmpty(data, st.intradayDate); clearIntraEmpty(info.title, info.body);
      if (st.viewMode === 'single') { chrome.setFootNote(''); if (info.isHist) chrome.setNotice(info.title, info.body, '回今日分时', resetHistToday, '切至日线', () => store.setPeriod('d')); else chrome.setNotice(info.title, info.body, '切至日线', () => store.setPeriod('d')); }
      return;
    }
    if (st.viewMode === 'single') chrome.setNotice('', '');
    const sl = tape.sliceForAnchor(code, st.intradayDate || data.date || '');
    intradayChart.setData(data, Object.assign({ showAuction: !isGlobalIndex(code), soft: isSoft, preserveCrosshair: isSoft, keepDayCount: keepDc }, sl ? { multiTape: sl } : null));
    const ser = buildIntradayVolSeries(data), isPreOpen = hasAuction && (ser.filled === 0 || (ser.filled <= 2 && ser.maxVol === 0 && ser.maxAmt === 0));
    if (isPreOpen) {
      const a = data.auction[data.auction.length - 1], ap = num(a?.price), apct = (ap > 0 && pre > 0) ? ((ap / pre - 1) * 100) : null;
      if (ap > 0) chrome.updateQuote(ap, apct);
      lastDefaultIntra = { inAuction: true, time: String(a?.t || '').slice(-8), price: ap, pct: apct, matched: a?.matched != null ? a.matched : a?.volume, unmatched: a?.unmatched, unDir: a?.un_dir };
    } else if (ser.lastIdx >= 0) {
      chrome.updateQuote(ser.lastClose, ser.lastPct); drawers.overview.setLiveQuote(code, { last: ser.lastClose, change_pct: ser.lastPct, pre_close: ser.pre });
      lastDefaultIntra = { inAuction: false, slotIdx: ser.lastIdx, time: ser.slots[ser.lastIdx], date: ser.date, price: ser.lastClose, pct: ser.lastPct, avg: ser.avg[ser.lastIdx] != null && ser.pre > 0 ? ser.pre * (1 + ser.avg[ser.lastIdx] / 100) : null, cumAmt: ser.lastCumAmt };
    }
    syncIntraHudAndFoot(); drawers?.order?.syncFallbackPrice?.();
    if (!isTiIndex(code) && !isPreOpen && !isSoft && dataCache?.getVolBaseline) {
      dataCache.getVolBaseline(code, normD8(data.date || st.intradayDate || ''), st.volDiffBase, { historical: !!st.intradayDate, scope: 'main_base' }).then((base) => {
        if (destroyed || seq !== loadSeq || stNow().code !== code) return;
        curVolDiff = base ? computeVolDiff(ser, base) : null; intradayChart.setVolDiff(curVolDiff); syncIntraHudAndFoot();
      }).catch(() => {});
    } else if (isTiIndex(code) || isPreOpen) { curVolDiff = null; intradayChart.setVolDiff(null); }
    syncIntradayOverlays(code, intradayChart.getDayCount() > 1, seq);
  }
  async function loadCurrent(loadOpts) {
    pendingLoad = null; const o = loadOpts || {}, st = stNow();
    if (destroyed || !st.open || !st.code) return;
    chrome.syncAll(); splitCtl.applySplitRatio();
    const visKey = st.viewMode + '|' + (st.viewMode === 'single' ? (isIntradayPeriod(st.period) ? 'i' : 'c') : 'b');
    if (visKey !== lastVisKey && !o.soft) {
      lastVisKey = visKey;
      if (st.viewMode === 'compare') chrome.pulsePane(chrome.els.comparePane);
      else if (st.viewMode === 'split') { chrome.pulsePane(chrome.els.candlePane); chrome.pulsePane(chrome.els.intradayPane); }
      else chrome.pulsePane(isIntradayPeriod(st.period) ? chrome.els.intradayPane : chrome.els.candlePane);
    }
    if (st.viewMode === 'compare') {
      const src = st.list.length ? st.list : [{ code: st.code, name: st.name }], lk = src.map((x) => x.code).join(',');
      if (!cmpMounted || o.force || lk !== lastCmpListKey) { cmpMounted = true; lastCmpListKey = lk; await compareView.mount(src, { focusCode: st.code, period: isIntradayPeriod(st.period) ? 'intraday' : st.period }); } else compareView.setFocusCode(st.code);
      return;
    }
    if (cmpMounted) { cmpMounted = false; lastCmpListKey = ''; compareView.unmount(); }
    const seq = ++loadSeq, code = st.code;
    if (!o.soft) { ['main', 'main_multi', 'main_base', 'main_aux', 'vol_profile'].forEach((s) => dataCache.abortScope(s)); chrome.setBusy(true, false); if (st.viewMode === 'single' && isIntradayPeriod(st.period) && !lastIntraPayload) chrome.setFootNote(''); }
    const showIntra = (st.viewMode === 'split' || isIntradayPeriod(st.period)) && !o.onlyCandle, showCandle = (st.viewMode === 'split' || isCandlePeriod(st.period)) && !o.onlyIntraday;
    const cPeriod = isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd'), tasks = [];

    if (showCandle) {
      const chipsOn = !!(st.settings?.tools?.chips) && !st.isTi && !st.isMarketIndex; lastCandleHasChips = chipsOn;
      const paintSoft = (d, k) => { if (destroyed || seq !== loadSeq || stNow().code !== code) return; const sig = candleSig(d); if (sig === lastCandleSig && k === lastCandleKey) return; lastCandleSig = sig; lastCandleKey = k; paintCandlePayload(code, cPeriod, d, { soft: true, preserveRange: true }); };
      tasks.push(fetchCandleProgressive(dataCache, code, cPeriod, { limit: (cPeriod === 'd' && chipsOn) ? 480 : 240, includeMf: false, includeChipsMeta: chipsOn, isTi: st.isTi, soft: !!o.soft, force: !!o.force, softLive: !!o.softLive }, {
        onRevalidate: paintSoft,
        onMain: (data, key) => {
          if (destroyed || seq !== loadSeq) return false;
          const sig = candleSig(data); if (o.soft && sig === lastCandleSig && key === lastCandleKey) return true;
          lastCandleSig = sig; lastCandleKey = key; paintCandlePayload(code, cPeriod, data, { soft: !!o.soft, preserveRange: !!o.soft }); loadCandleOverlays(code, cPeriod, seq);
          if (cPeriod === 'w' && chipsOn && !st.isEtf) dataCache.getCandle(code, 'd', { limit: 480, includeMf: false, includeChipsMeta: true, scope: 'main_aux' }).then((dRes) => { if (!destroyed && seq === loadSeq && stNow().code === code) { tape.recordCal(code, (dRes?.bars || []).map((b) => b?.t8 || b?.t)); candleChart.setChipDailyData?.(code, dRes); } }).catch(() => {});
          return true;
        },
      }).catch((err) => { if (err?.name !== 'AbortError' && !destroyed && seq === loadSeq && st.viewMode === 'single') chrome.setNotice('K 线加载失败', err.message || String(err), '重试', () => refresh(true)); }));
    }
    if (showIntra) {
      if (st.isTi) {
        clearIntraEmpty('板块指数不支持分时', '请切换至日线或周线查看');
        if (st.viewMode === 'single') chrome.setNotice('板块指数不支持分时', '请切换至日线或周线查看', '切至日线', () => store.setPeriod('d'));
      } else {
        const anchor = st.intradayDate || '', iKey = code + '|t|' + anchor, keepDc = o.keepDayCount !== false;
        if (iKey !== lastIntraKey && !o.soft) { curVolDiff = null; intradayChart.setVolDiff(null); }
        tasks.push(dataCache.getIntraday(code, {
          date: anchor, scope: 'main', force: !!o.force, softLive: !!o.softLive,
          onRevalidate: (fresh) => { if (destroyed || seq !== loadSeq || stNow().code !== code) return; const sig = intradaySig(fresh); if (sig === lastIntraSig && iKey === lastIntraKey) return; lastIntraSig = sig; lastIntraKey = iKey; paintIntradayPayload(code, fresh, seq, { soft: true, keepDayCount: true }); },
        }).then((data) => {
          if (destroyed || seq !== loadSeq) return;
          const sig = intradaySig(data); if (o.soft && sig === lastIntraSig && iKey === lastIntraKey) return;
          lastIntraSig = sig; lastIntraKey = iKey; paintIntradayPayload(code, data, seq, { soft: !!o.soft, keepDayCount: keepDc });
        }).catch((err) => {
          if (err?.name === 'AbortError' || destroyed || seq !== loadSeq) return;
          const msg = err.message || String(err); clearIntraEmpty('分时加载失败', msg);
          if (st.viewMode === 'single') chrome.setNotice('分时加载失败', msg, '重试', () => refresh(true), st.intradayDate ? '回今日分时' : '', resetHistToday);
        }));
        if (!customDrawerCfg && dataCache?.getIntradayMulti) {
          const sl = tape.sliceForAnchor(code, anchor), needM = !!o.force || (!(o.softLive && !anchor && sl) && (!sl || sl.days.length < 10 || (anchor && sl.end !== normD8(anchor))));
          if (needM) dataCache.getIntradayMulti(code, 10, { end: anchor || undefined, scope: 'main_multi', force: !!o.force }).then((md) => {
            if (destroyed || stNow().code !== code) return;
            const curA = stNow().intradayDate || lastIntraPayload?.date || '';
            tape.mergeTape(code, md, { end: anchor || undefined, askDays: 10 }); syncTapeToChart(code, curA); kickPrefetch(code, curA);
            if (pendingWheelDays > 1) { const t = Math.min(pendingWheelDays, intradayChart.getMaxDays()); pendingWheelDays = 0; if (t > 1) intradayChart.setDayCount(t); }
            syncIntraHudAndFoot(); drawers?.order?.syncFallbackPrice?.();
          }).catch(() => {});
          else if (sl) { intradayChart.setMultiTape(sl); kickPrefetch(code, anchor || lastIntraPayload?.date || ''); }
          if (!blindMaskOn && (!showCandle || cPeriod !== 'd')) tape.ensureCal(code, lastIntraPayload?.date);
        }
      }
    }
    if (!o.soft && !blindMaskOn) {
      chrome.els.intraBoards.hidden = true; chrome.els.intraHudScore.hidden = true; renderHudScoreChip(chrome.els.candleHudScore, code, dataCache, () => openRightTab('score'));
      if (dataCache?.getScore) dataCache.getScore(code, { scope: 'main_aux' }).then((sr) => { if (!destroyed && seq === loadSeq && stNow().code === code) { lastScoreModel = buildScoreModel(code, sr); renderBoardsNow(); } }).catch(() => {});
    }
    await Promise.all(tasks);
    if (!destroyed && seq === loadSeq) { if (!o.soft) chrome.setBusy(false); syncExtraLines(); customDrawerHandle?.update?.(stNow()); if (!o.soft) schedulePrefetch(); }
  }
  // 6. Live Auto-Refresh, Replay Sync & Subscriptions
  const stopLive = () => { if (liveTimer) { clearInterval(liveTimer); liveTimer = 0; } };
  function startLive() {
    stopLive(); liveTick = 0; if (customDrawerCfg) return;
    liveTimer = setInterval(() => {
      const st = stNow(); if (destroyed || !st.open || doc.hidden || st.viewMode === 'compare' || isReplayNow() || !isTradingHours()) return;
      liveTick += 1; const needI = (st.viewMode === 'split' || isIntradayPeriod(st.period)) && !st.intradayDate && !st.isTi, needC = (st.viewMode === 'split' || isCandlePeriod(st.period)) && (liveTick % 10 === 0);
      if (needI || needC) loadCurrent({ soft: true, softLive: true, onlyIntraday: needI && !needC, onlyCandle: needC && !needI });
    }, 3000);
  }
  if (win && typeof win.addEventListener === 'function' && !customDrawerCfg) { const onSimReset = (ev) => { if (!ev?.detail || ev.detail.dateChanged !== false || ev.detail.revealChanged) tape.clearAll(); }; win.addEventListener('panel:sim-clock-change', onSimReset); cleanups.push(() => win.removeEventListener('panel:sim-clock-change', onSimReset)); }
  cleanups.push(bindSimClockRefresh({ win, chrome, dataCache, drawers, stNow, isDestroyed: () => destroyed, loadCurrent, skip: !!customDrawerCfg }));
  cleanups.push(
    store.on('stock:change', () => {
      ['main_cal', 'prefetch_multi', 'step_multi'].forEach((s) => dataCache.abortScope(s)); stepInFlight = false; lastStepTs = 0; pendingWheelDays = 0;
      tape.resetTape(stNow().code); intradayChart.setMultiTape(null); intradayChart.setDayCount(1, { silent: true });
      lastDefaultCandle = null; lastDefaultIntra = null; curVolDiff = null; lastIntraPayload = null; lastBoards = null; lastScoreModel = null;
      chrome.els.candleBoards.dataset.expanded = '0'; renderBoardsNow(); chrome.syncAll(); chrome.syncListActive();
      if (!opening && !repeatCoalescing) queueLoad({ force: false, keepDayCount: false });
    }),
    store.on('viewMode', (mode) => {
      indPanel.close();
      if (mode === 'split') { preSplitTab = stNow().rightDrawerTab; if (stNow().rightDrawerTab !== 'overview') store.setRightDrawerTab('overview', { persist: false }); }
      else if (preSplitTab && stNow().rightDrawerTab === 'overview') { store.setRightDrawerTab(preSplitTab, { persist: false }); preSplitTab = null; }
      candleChart.setAnchorDate(mode === 'split' ? stNow().intradayDate : null); if (!opening && !syncingCmpPeriod && !repeatCoalescing) queueLoad({ force: false }); scheduleResize();
    }),
    store.on(['period:change', 'intradayDate', 'splitLayout'], () => {
      if (stNow().period === 't5') { intradayChart.setDayCount(5, { silent: true }); store.set({ period: 't' }); return; }
      indPanel.close(); candleChart.setAnchorDate(stNow().viewMode === 'split' ? stNow().intradayDate : null);
      if (!opening && !syncingCmpPeriod && !repeatCoalescing) queueLoad({ force: false, keepDayCount: true }); scheduleResize();
    }),
    store.on(['leftListOpen', 'rightDrawerOpen', 'rightDrawerTab', 'drawRailOpen', 'focusMode', 'activeTpl', 'kbdWizard'], () => { chrome.syncAll(); if (stNow().leftListOpen) chrome.renderList(false); scheduleResize(); }),
    store.on(['volDiffOn', 'volDiffBase'], () => {
      const st = stNow(); if (!lastIntraPayload || st.isTi) return;
      const ser = buildIntradayVolSeries(lastIntraPayload);
      dataCache.getVolBaseline(st.code, normD8(lastIntraPayload.date || st.intradayDate || ''), st.volDiffBase, { historical: !!st.intradayDate, scope: 'main_base' }).then((base) => {
        if (destroyed || stNow().code !== st.code) return;
        curVolDiff = base ? computeVolDiff(ser, base) : null; intradayChart.setVolDiff(curVolDiff); syncIntraHudAndFoot();
      }).catch(() => {});
    }),
    store.on('visibleBars', (n) => candleChart.fitDefaultBars(n)),
    store.on(['settings', 'marks'], () => {
      const st = stNow(); chrome.syncAll(); syncExtraLines(); renderBoardsNow();
      if (opening || !st.open || !st.code || st.viewMode === 'compare') return;
      const chipsOn = !!(st.settings?.tools?.chips) && !st.isTi && !st.isMarketIndex;
      if (chipsOn && !lastCandleHasChips && (st.viewMode === 'split' || isCandlePeriod(st.period))) loadCurrent({ force: false, soft: true, onlyCandle: true });
      else loadCandleOverlays(st.code, isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd'), loadSeq);
      if (lastIntraPayload && !st.isTi && (st.viewMode === 'split' || isIntradayPeriod(st.period))) syncIntradayOverlays(st.code, intradayChart.getDayCount() > 1, loadSeq);
    }),
    store.on('reload', (o) => refresh(!!(o && o.force))), store.on('notice', (msg) => chrome.showToast(msg, 'warn')),
    watchTheme(() => { candleChart.applyTheme(); intradayChart.applyTheme(); addons.applyTheme(); }, doc),
  );

  // 7. Public Lifecycle API & HostApi
  function setBlindMask(on, meta) {
    blindMaskOn = !!on; chrome.setBlindMask(blindMaskOn, meta); addons.setBlindMask(blindMaskOn);
    candleChart.setTimeFormatter(effectiveTimeFmt(), customTickFmt); overlays.renderLabels(); renderBoardsNow();
    const st = stNow(); if (!st.open || !st.code) return;
    loadCandleOverlays(st.code, isCandlePeriod(st.period) ? st.period : (st.lastCandlePeriod || 'd'), loadSeq);
    if (!blindMaskOn) {
      chrome.els.intraBoards.hidden = true; chrome.els.intraHudScore.hidden = true; renderHudScoreChip(chrome.els.candleHudScore, st.code, dataCache, () => openRightTab('score'));
      if (dataCache?.getScore) dataCache.getScore(st.code, { scope: 'main_aux' }).then((sr) => { if (!destroyed && stNow().code === st.code) { lastScoreModel = buildScoreModel(st.code, sr); renderBoardsNow(); } }).catch(() => {});
    }
    if (lastDefaultCandle) chrome.renderCandleHud(lastDefaultCandle.bar, lastDefaultCandle.prev, lastDefaultCandle.ind, st.settings);
    updateCandleFootNote('');
  }
  function open(opt) {
    const o = opt || {}, ov = addons.resolveOpen(o), cur = stNow(), code = String(o.code || cur.code || '').trim(); if (!code) return false;
    const initDays = ov.period === 't5' ? 5 : 1, nextPeriod = ov.period === 't5' ? 't' : ov.period;
    const nextList = Array.isArray(o.list) && o.list.length ? o.list : (cur.open && cur.list.length ? cur.list : []), nextMode = ov.viewMode || (cur.open && cur.viewMode === 'compare' ? 'single' : (cur.viewMode || 'single'));
    if (!embedded) { chrome.root.style.display = 'flex'; win?.__v2Overlay?.push?.('kline'); }
    opening = true; try { store.openStock({ code, name: o.name || '', list: nextList, period: nextPeriod, intradayDate: o.intradayDate, viewMode: nextMode }); intradayChart.setDayCount(initDays, { silent: true }); } finally { opening = false; }
    if (!remoteLoaded) { remoteLoaded = true; store.loadRemoteSettings?.(); }
    chrome.syncAll(); if (stNow().leftListOpen) chrome.renderList(false); startLive(); loadCurrent({ force: false, keepDayCount: true }); scheduleResize(); return true;
  }
  function close() {
    cancelResize(); if (repeatTimer) { clearTimeout(repeatTimer); repeatTimer = 0; } if (dayStepTimer) { clearTimeout(dayStepTimer); dayStepTimer = 0; } if (prefetchTimer) { clearTimeout(prefetchTimer); prefetchTimer = 0; }
    repeatCoalescing = false; stepInFlight = false; lastStepTs = 0; stopLive(); ['main', 'main_multi', 'prefetch_multi', 'step_multi', 'main_cal', 'main_base', 'main_aux', 'vol_profile', 'more'].forEach((s) => dataCache.abortScope(s));
    chrome.setBusy(false); chrome.closeSearch(); chrome.closePopovers(); overlays.closeMenus(); indPanel.close(); helperDrag.cancel(); overlayDrag.cancelAll(); drawers?.order?.resetTempLedger?.(); addons.onClose(); drawings.setActiveTool(null); drawings.clearRange();
    if (cmpMounted) { cmpMounted = false; lastCmpListKey = ''; compareView.unmount(); }
    store.close(); if (!embedded) { chrome.root.style.display = 'none'; win?.__v2Overlay?.pop?.('kline'); }
  }
  function refresh(force) {
    const st = stNow(); if (!st.open) return Promise.resolve();
    if (force && typeof force === 'object' && force.soft) { dataCache.invalidateLive?.(st.code); return loadCurrent(Object.assign({ soft: true, softLive: true }, force)); }
    if (st.viewMode === 'compare') return compareView.refresh(!!force);
    if (force) { ['prefetch_multi', 'step_multi'].forEach((s) => dataCache.abortScope(s)); stepInFlight = false; dataCache.invalidate(st.code); tape.clearAll(st.code); drawings.clearRange(); addons.syncTianyan?.(true); }
    if (!customDrawerCfg && (st.rightDrawerOpen || st.viewMode === 'split') && drawers[st.rightDrawerTab]) drawers[st.rightDrawerTab].refresh(!!force);
    if (st.leftListOpen) chrome.renderList(!!force);
    return loadCurrent({ force: !!force, keepDayCount: true });
  }
  const hostApi = buildHostApi({
    store, chrome, dataCache, candleChart, stNow, open, selectPeriod, setPreviewAll, setBlindMask, refresh, loadCurrent,
    isInteracting: () => Boolean(overlays?.isMenuOpen?.() || overlayDrag?.isActive?.() || helperDrag?.isActive?.()),
    applyExternalTrades: (tr) => { externalTrades = tr == null ? null : tr; candleChart.setTrades(tr || []); intradayChart.setTrades(tr || []); syncExtraLines(); },
    applyExternalLines: (lns) => { externalExtraLines = Array.isArray(lns) ? lns : null; syncExtraLines(); },
    applyExternalCost: (info) => { externalCost = info && num(info.price) > 0 ? info : null; syncExtraLines(); },
    applyTimeFormatter: (fn, tickFn) => { customTimeFmt = typeof fn === 'function' ? fn : null; customTickFmt = typeof tickFn === 'function' ? tickFn : null; candleChart.setTimeFormatter(effectiveTimeFmt(), customTickFmt); },
  });
  if (customDrawerCfg && typeof customDrawerCfg.mount === 'function' && chrome.els.customDrawerBody) { customDrawerHandle = customDrawerCfg.mount(chrome.els.customDrawerBody, hostApi) || null; scheduleResize(); }
  function destroy() {
    if (destroyed) return; destroyed = true; close(); cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
    try { customDrawerHandle?.unmount?.(); } catch (e) {} customDrawerHandle = null;
    [drawers.overview, drawers.quote, drawers.score, drawers.f10, drawers.order, compareView].forEach((d) => d.unmount());
    [helperDrag, overlayDrag, drawings, overlays, indPanel, candleChart, intradayChart, chrome, addons].forEach((d) => d.destroy());
  }
  function mountEmbedded(el, opt) { const sub = createKlineHost(store, dataCache, Object.assign({}, cfg, { embedded: true, container: el })); if (opt && opt.code) sub.open(opt); return sub; }
  return Object.assign({}, hostApi, { open, close, refresh, stepIntradayDay, mountEmbedded, destroy, getStore: () => store, getChrome: () => chrome, getIntradayChart: () => intradayChart, api: hostApi });
}