/**
 * K线 v2 公开入口门面与按需轻量脚本装载器（纯 ESM，Node 可导入）。
 * 旧版弹窗引擎已于 2026-12-11 彻底退役，本模块为唯一 K 线弹窗引擎；
 * 仅按需装载 LightweightCharts v5 与本地画线扩展两份静态库，零额外重依赖，零裸色值。
 */

import { createKlineStore } from './store.js?v=0.9.72';
import { sharedCache } from './data_cache.js?v=0.9.72';
import { createKlineHost } from './host.js?v=0.9.72';

const VER = '0.9.72';
const RETIRED_ENGINE_KEYS = Object.freeze(['v2.kline.engine', 'kline_engine']);

export const VENDOR_SCRIPTS = Object.freeze([
  Object.freeze({ key: 'lc', global: 'LightweightCharts', src: `/plugins/kline/frontend/vendor/lightweight-charts.standalone.production.js?v=${VER}` }),
  Object.freeze({ key: 'lc-drawing', global: 'LightweightChartsDrawing', src: `/plugins/kline/frontend/vendor/lightweight-charts-drawing.umd.js?v=${VER}` }),
]);

let _vendorPromise = null;
let _store = null;
let _host = null;

/** 清理浏览器中遗留的旧版引擎切换键（不在模块顶层执行，保持 Node import 零副作用）。 */
export function cleanupLegacyEngineStorage(storage) {
  try {
    const ls = storage || (typeof localStorage !== 'undefined' ? localStorage : null);
    if (!ls || typeof ls.getItem !== 'function' || typeof ls.removeItem !== 'function') return;
    for (const k of RETIRED_ENGINE_KEYS) {
      if (ls.getItem(k) != null) ls.removeItem(k);
    }
  } catch (e) { /* 忽略受限存储 */ }
}

function loadScriptOnce(spec) {
  if (typeof document === 'undefined') return Promise.resolve();
  if (typeof window !== 'undefined' && window[spec.global]) return Promise.resolve();
  const sel = `script[data-kline-v2-vendor="${spec.key}"]`;
  const exist = document.querySelector(sel);
  if (exist) {
    if (exist.dataset.state === 'done') return Promise.resolve();
    if (exist.dataset.state === 'error') return Promise.reject(new Error(`${spec.src} 装载失败`));
    return new Promise((resolve, reject) => {
      exist.addEventListener('load', () => resolve(), { once: true });
      exist.addEventListener('error', () => reject(new Error(`${spec.src} 装载失败`)), { once: true });
    });
  }
  return new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.setAttribute('data-kline-v2-vendor', spec.key);
    s.dataset.state = 'loading';
    s.async = false;
    s.src = spec.src;
    s.onload = () => { s.dataset.state = 'done'; resolve(); };
    s.onerror = () => { s.dataset.state = 'error'; reject(new Error(`${spec.src} 装载失败`)); };
    document.head.appendChild(s);
  });
}

async function ensureVendors() {
  if (typeof document === 'undefined') return true;
  if (typeof window !== 'undefined' && window.LightweightCharts && window.LightweightChartsDrawing) return true;
  if (!_vendorPromise) {
    _vendorPromise = (async () => {
      for (const spec of VENDOR_SCRIPTS) await loadScriptOnce(spec);
      if (typeof window !== 'undefined' && !window.LightweightCharts) throw new Error('LightweightCharts 未就绪');
      return true;
    })().catch((err) => { _vendorPromise = null; throw err; });
  }
  return _vendorPromise;
}

function ensureHost() {
  if (_host) {
    const el = typeof document !== 'undefined' ? document.getElementById('klineModal') : null;
    if (!el || !el.classList.contains('klv2')) {
      try { _host.destroy(); } catch (e) {}
      _host = null;
    }
  }
  if (!_host) {
    _store = createKlineStore();
    _host = createKlineHost(_store, sharedCache);
  }
  return _host;
}

/** 打开 K 线 v2 全视口工作台（兼容 openKline({ api, code, name, period, list }) 入参）。 */
export async function openKlineV2(opt) {
  const o = opt || {};
  const code = String(o.code || '').trim();
  const lc = code.toLowerCase();
  if (!code || lc === 'null' || lc === 'undefined') throw new Error('openKline 需要 code');
  cleanupLegacyEngineStorage();
  await ensureVendors();
  const host = ensureHost();
  return host.open(o);
}

/** 关闭 K 线 v2 工作台（未打开时静默返回）。 */
export function closeKlineV2() {
  try { if (_host) _host.close(); } catch (e) {}
}

/**
 * 嵌入式挂载 K 线 v2 工作台（通用复用入口，零 sim 耦合）。
 * 支持 5 项标准扩展钩子：
 *   - opts.dataCache: 外部数据源适配器（默认回退 sharedCache）
 *   - opts.storeOpts: 状态存储隔离选项（如 { remoteSync: false, readUserPrefsOnce: true }）
 *   - opts.customDrawer: { width, lockOpen, keepInSplit, mount(el, hostApi) -> { update, unmount } }
 *   - opts.chromePolicy: { hideWatch, hideCompare, hideBack, hideSearch, blindMask }
 *   - opts.keyPolicy: { disableSpace, onArrowRight }
 * 以及可选 timeFormatter / tickMarkFormatter / onSubmitOrder / onSubmitCondOrder / onSubmitAlert。
 */
export async function mountEmbeddedV2(rootEl, opt) {
  const o = opt || {};
  cleanupLegacyEngineStorage();
  await ensureVendors();
  const store = createKlineStore(o.storeOpts || {});
  const cache = o.dataCache || sharedCache;
  const host = createKlineHost(store, cache, {
    embedded: true,
    container: rootEl,
    customDrawer: o.customDrawer || null,
    chromePolicy: o.chromePolicy || null,
    keyPolicy: o.keyPolicy || null,
    timeFormatter: o.timeFormatter || null,
    tickMarkFormatter: o.tickMarkFormatter || null,
    onSubmitOrder: o.onSubmitOrder || null,
    onSubmitCondOrder: o.onSubmitCondOrder || null,
    onSubmitAlert: o.onSubmitAlert || null,
  });
  if (o.code) host.open(o);
  return host;
}

export default { openKlineV2, closeKlineV2, mountEmbeddedV2 };
