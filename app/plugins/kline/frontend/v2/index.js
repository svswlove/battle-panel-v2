/**
 * K线 v2 公开入口门面、引擎路由（默认 v2）与按需轻量脚本装载器（纯 ESM，Node 可导入）。
 * 仅按需装载 LightweightCharts v5 与本地画线扩展两份静态库，零额外重依赖，零裸色值。
 */

import { createKlineStore } from './store.js?v=0.9.68';
import { sharedCache } from './data_cache.js?v=0.9.68';
import { createKlineHost } from './host.js?v=0.9.68';

const VER = '0.9.68';
const LS_ENGINE = 'v2.kline.engine';
const LS_ENGINE_COMPAT = 'kline_engine';
const PORTAL_IDS = Object.freeze(['klv2-popover', 'klv2-ctxmenu', 'klv2-search', 'klv2-dialog', 'klv2-toast']);

export const VENDOR_SCRIPTS = Object.freeze([
  Object.freeze({ key: 'lc', global: 'LightweightCharts', src: `/plugins/kline/frontend/vendor/lightweight-charts.standalone.production.js?v=${VER}` }),
  Object.freeze({ key: 'lc-drawing', global: 'LightweightChartsDrawing', src: `/plugins/kline/frontend/vendor/lightweight-charts-drawing.umd.js?v=${VER}` }),
]);

let _vendorPromise = null;
let _store = null;
let _host = null;
let _legacyOpener = null;

function readQueryEngine() {
  try {
    if (typeof window === 'undefined' || !window.location || !window.location.search) return '';
    const v = String(new URLSearchParams(window.location.search).get('kline_engine') || '').trim().toLowerCase();
    return (v === 'legacy' || v === 'v2') ? v : '';
  } catch (e) { return ''; }
}
function readStorageEngine() {
  try {
    if (typeof localStorage === 'undefined') return '';
    const primary = String(localStorage.getItem(LS_ENGINE) || '').trim().toLowerCase();
    if (primary === 'legacy' || primary === 'v2') return primary;
    const compat = String(localStorage.getItem(LS_ENGINE_COMPAT) || '').trim().toLowerCase();
    return (compat === 'legacy' || compat === 'v2') ? compat : '';
  } catch (e) { return ''; }
}

/** 判定当前是否启用 v2 引擎：?kline_engine > localStorage['v2.kline.engine'] > 默认 'v2'。 */
export function isV2EngineEnabled() {
  const q = readQueryEngine();
  if (q) return q === 'v2';
  const stored = readStorageEngine();
  if (stored) return stored === 'v2';
  return true;
}

/** 持久化引擎偏好（'v2' | 'legacy'），同步兼容键供图层面板即时读取。 */
export function setV2Engine(mode) {
  const norm = String(mode || '').trim().toLowerCase() === 'legacy' ? 'legacy' : 'v2';
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(LS_ENGINE, norm);
      localStorage.setItem(LS_ENGINE_COMPAT, norm);
    }
  } catch (e) { /* 忽略受限存储 */ }
  return norm;
}

/** 注册旧版打开钩子，供工作台内「切回旧版」无缝续看当前标的。 */
export function registerLegacyFallback(fn) {
  _legacyOpener = typeof fn === 'function' ? fn : null;
}

if (typeof window !== 'undefined') {
  window.__KLINE_SET_ENGINE = setV2Engine;
}

function loadScriptOnce(spec) {
  if (typeof document === 'undefined') return Promise.resolve();
  if (typeof window !== 'undefined' && window[spec.global]) return Promise.resolve();
  const sel = `script[data-kline-v2-vendor="${spec.key}"], script[data-kline-legacy="${spec.key}"]`;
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

function clearLegacyModalDom() {
  if (typeof document === 'undefined') return;
  const el = document.getElementById('klineModal');
  if (el && !el.classList.contains('klv2')) {
    try { if (typeof window !== 'undefined' && window.KLineApp && typeof window.KLineApp.close === 'function') window.KLineApp.close(); } catch (e) {}
    try { if (typeof window !== 'undefined' && window.__v2Overlay && typeof window.__v2Overlay.pop === 'function') window.__v2Overlay.pop('kline'); } catch (e) {}
    if (el.parentNode) el.parentNode.removeChild(el);
    ['kChartShield', 'kline-legacy-boot-tip'].forEach((id) => {
      const n = document.getElementById(id);
      if (n && n.parentNode) n.parentNode.removeChild(n);
    });
  }
}

/** 切回旧版前彻底清理 v2 宿主与传送门 DOM，确保与旧版 #klineModal 零冲突。 */
export function teardownV2Dom() {
  if (_host) {
    try { _host.destroy(); } catch (e) {}
    _host = null;
  }
  _store = null;
  if (typeof document === 'undefined') return;
  const modal = document.getElementById('klineModal');
  if (modal && modal.classList.contains('klv2') && modal.parentNode) modal.parentNode.removeChild(modal);
  PORTAL_IDS.forEach((id) => {
    const n = document.getElementById(id);
    if (n && n.parentNode) n.parentNode.removeChild(n);
  });
}

function handleSwitchEngine(mode, snap) {
  const norm = setV2Engine(mode);
  if (norm === 'legacy') {
    teardownV2Dom();
    if (_legacyOpener && snap && snap.code) {
      Promise.resolve(_legacyOpener({
        code: snap.code, name: snap.name || '', period: snap.period || null, list: snap.list || null,
      })).catch(() => {});
    }
  }
}

function ensureHost() {
  clearLegacyModalDom();
  if (_host) {
    const el = typeof document !== 'undefined' ? document.getElementById('klineModal') : null;
    if (!el || !el.classList.contains('klv2')) {
      try { _host.destroy(); } catch (e) {}
      _host = null;
    }
  }
  if (!_host) {
    _store = createKlineStore();
    _host = createKlineHost(_store, sharedCache, { onSwitchEngine: handleSwitchEngine });
  }
  return _host;
}

/** 打开 K 线 v2 全视口工作台（兼容旧版 openKline({ api, code, name, period, list }) 入参）。 */
export async function openKlineV2(opt) {
  const o = opt || {};
  const code = String(o.code || '').trim();
  const lc = code.toLowerCase();
  if (!code || lc === 'null' || lc === 'undefined') throw new Error('openKline 需要 code');
  await ensureVendors();
  const host = ensureHost();
  return host.open(o);
}

/** 关闭 K 线 v2 工作台（未打开时静默返回）。 */
export function closeKlineV2() {
  try { if (_host) _host.close(); } catch (e) {}
}

/** 嵌入式挂载 K 线 v2 工作台（用于 ?card=kline.main 或容器直嵌）。 */
export async function mountEmbeddedV2(rootEl, opt) {
  await ensureVendors();
  const store = createKlineStore();
  const host = createKlineHost(store, sharedCache, { embedded: true, container: rootEl, onSwitchEngine: handleSwitchEngine });
  if (opt && opt.code) host.open(opt);
  return host;
}

export default { openKlineV2, closeKlineV2, mountEmbeddedV2, isV2EngineEnabled, setV2Engine, teardownV2Dom };
