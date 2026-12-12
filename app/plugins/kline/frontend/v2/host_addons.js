/**
 * K线 v2 工作台扩展组装器（纯 ESM，零裸色值，Node 可导入）。
 * 统一挂载 temp_override、alerts_bar 与 news_bulb，保持 host.js 精简。
 */

import { createTempOverride } from './temp_override.js?v=0.9.68';
import { createAlertsBar } from './alerts_bar.js?v=0.9.68';
import { createNewsBulb } from './news_bulb.js?v=0.9.68';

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
  const { store, chrome, candleChart, overlays, onSyncExtraLines } = deps || {};
  const tempOv = createTempOverride(store);
  const alertsBar = createAlertsBar(store, chrome, candleChart, {
    onVisibilityChange: () => onSyncExtraLines?.(),
    onDeleteAlert: (dpId) => overlays?.delAlert?.(dpId),
  });
  const newsBulb = createNewsBulb(store, chrome, candleChart);
  const cleanups = [];

  if (store && typeof store.on === 'function') {
    cleanups.push(store.on('stock:change', (info) => {
      if (info && info.code) newsBulb.onStockChange(info.code);
    }));
  }

  try {
    const chart = candleChart?.getLcHandle?.()?.chart;
    if (chart && typeof chart.subscribeClick === 'function') {
      const onChartClick = (param) => {
        if (!param || !param.point) return;
        newsBulb.onChartClick(param.point.x, param.point.y);
      };
      chart.subscribeClick(onChartClick);
      cleanups.push(() => { try { chart.unsubscribeClick(onChartClick); } catch (e) {} });
    }
  } catch (e) {}

  return {
    resolveOpen: (opt) => tempOv.resolveOpen(opt),
    isAlertVisible: (dpId) => alertsBar.isPriceLineVisible(dpId),
    setAlerts: (list) => alertsBar.setAlerts(list),
    onCandleData(bars, ind) {
      alertsBar.setCandleContext(bars, ind);
      newsBulb.onCandleData(bars);
    },
    onCrosshair(info) {
      if (!info) newsBulb.onCrosshairMove(null, null);
      else newsBulb.onCrosshairMove(info.x, info.y);
    },
    isPopoverOpen: () => alertsBar.isOpen() || newsBulb.isOpen(),
    closePopovers() {
      const was = alertsBar.isOpen() || newsBulb.isOpen();
      alertsBar.close();
      newsBulb.close();
      return was;
    },
    applyTheme() {
      alertsBar.applyTheme();
      newsBulb.applyTheme();
    },
    onClose() {
      alertsBar.close();
      newsBulb.close();
      tempOv.onClose();
    },
    destroy() {
      cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
      alertsBar.destroy();
      newsBulb.destroy();
    },
  };
}
