/** K线 v2 临时覆盖参数控制器（零 localStorage 写盘）。 */
import { VIEW_MODES, normalizePeriod } from './store.js?v=0.9.72';

export function createTempOverride(store) {
  let tempRestore = null;

  function captureIfNeeded() {
    if (tempRestore || !store || typeof store.get !== 'function') return;
    const cur = store.get() || {};
    tempRestore = { viewMode: cur.viewMode || 'single', period: cur.period || 'd', lastCandlePeriod: cur.lastCandlePeriod || 'd' };
  }

  function restoreNow() {
    if (!tempRestore) return null;
    const snap = tempRestore;
    tempRestore = null;
    if (store && typeof store.set === 'function') store.set(snap);
    return snap;
  }

  function resolveOpen(opt) {
    const o = opt || {};
    const fMode = (o.forceMode && VIEW_MODES.includes(o.forceMode)) ? o.forceMode : null;
    const fPeriod = o.forcePeriod ? normalizePeriod(o.forcePeriod, null) : null;
    if (fMode || fPeriod) {
      captureIfNeeded();
      return { isTemp: true, viewMode: fMode || o.viewMode || null, period: fPeriod || o.period || null };
    }
    return { isTemp: false, restored: restoreNow(), viewMode: o.viewMode || null, period: o.period || null };
  }

  return {
    resolveOpen,
    onClose: restoreNow,
    hasPendingRestore: () => !!tempRestore,
    getSnapshot: () => (tempRestore ? { ...tempRestore } : null),
  };
}
