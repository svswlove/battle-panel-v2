/**
 * K线 v2 临时覆盖参数控制器（纯 ESM，零 localStorage 写盘，Node 可直接单测）。
 * 当外部传入 forceMode / forcePeriod（如多股并列看日线）时，仅在内存保存原
 * { viewMode, period, lastCandlePeriod }，并在 close() 或下次无 force* 正常打开时自动恢复。
 */

import { VIEW_MODES, normalizePeriod } from './store.js?v=0.9.68';

export function createTempOverride(store) {
  let tempRestore = null;

  function captureIfNeeded() {
    if (tempRestore || !store || typeof store.get !== 'function') return;
    const cur = store.get() || {};
    tempRestore = {
      viewMode: cur.viewMode || 'single',
      period: cur.period || 'd',
      lastCandlePeriod: cur.lastCandlePeriod || 'd',
    };
  }

  function restoreNow() {
    if (!tempRestore) return null;
    const snap = tempRestore;
    tempRestore = null;
    if (store && typeof store.set === 'function') {
      store.set({
        viewMode: snap.viewMode,
        period: snap.period,
        lastCandlePeriod: snap.lastCandlePeriod,
      });
    }
    return snap;
  }

  /**
   * 在 host.open(opt) 之前调用：
   * - 若含有效 forceMode / forcePeriod：保存原状态到内存并返回覆写后的 { viewMode, period }；
   * - 若不含 force*：自动恢复先前的 tempRestore，再返回原始参数。
   */
  function resolveOpen(opt) {
    const o = opt || {};
    const fMode = (o.forceMode && VIEW_MODES.indexOf(o.forceMode) >= 0) ? o.forceMode : null;
    const fPeriod = o.forcePeriod ? normalizePeriod(o.forcePeriod, null) : null;
    if (fMode || fPeriod) {
      captureIfNeeded();
      return {
        isTemp: true,
        viewMode: fMode || o.viewMode || null,
        period: fPeriod || o.period || null,
      };
    }
    const restored = restoreNow();
    return {
      isTemp: false,
      restored,
      viewMode: o.viewMode || null,
      period: o.period || null,
    };
  }

  function onClose() {
    return restoreNow();
  }

  return {
    resolveOpen,
    onClose,
    hasPendingRestore: () => !!tempRestore,
    getSnapshot: () => (tempRestore ? Object.assign({}, tempRestore) : null),
  };
}
