/** K线 v2 公开入口门面与按需脚本装载器（唯一引擎 v2）。 */
import { createKlineStore } from './store.js?v=0.9.72';
import { sharedCache } from './data_cache.js?v=0.9.72';
import { createKlineHost } from './host.js?v=0.9.72';

const VER = '0.9.72';
const RETIRED_ENGINE_KEYS = Object.freeze(['v2.kline.engine', 'kline_engine']);
export const VENDOR_SCRIPTS = Object.freeze([
  Object.freeze({ key: 'lc', global: 'LightweightCharts', src: `/plugins/kline/frontend/vendor/lightweight-charts.standalone.production.js?v=${VER}` }),
  Object.freeze({ key: 'lc-drawing', global: 'LightweightChartsDrawing', src: `/plugins/kline/frontend/vendor/lightweight-charts-drawing.umd.js?v=${VER}` }),
]);
let _vendorPromise = null, _store = null, _host = null;

export function cleanupLegacyEngineStorage(storage) {
  try {
    const ls = storage || (typeof localStorage !== 'undefined' ? localStorage : null);
    if (ls?.getItem && ls?.removeItem) RETIRED_ENGINE_KEYS.forEach((k) => { if (ls.getItem(k) != null) ls.removeItem(k); });
  } catch (e) {}
}
function loadScriptOnce(spec) {
  if (typeof document === 'undefined' || (typeof window !== 'undefined' && window[spec.global])) return Promise.resolve();
  const fail = () => new Error(`${spec.src} 装载失败`), exist = document.querySelector(`script[data-kline-v2-vendor="${spec.key}"]`);
  if (exist) {
    if (exist.dataset.state === 'done') return Promise.resolve();
    if (exist.dataset.state === 'error') { exist.remove?.(); }
    else return new Promise((res, rej) => { exist.addEventListener('load', () => res(), { once: true }); exist.addEventListener('error', () => rej(fail()), { once: true }); });
  }
  return new Promise((res, rej) => {
    const s = Object.assign(document.createElement('script'), { async: false, src: spec.src });
    s.setAttribute('data-kline-v2-vendor', spec.key); s.dataset.state = 'loading';
    s.onload = () => { s.dataset.state = 'done'; res(); }; s.onerror = () => { s.dataset.state = 'error'; rej(fail()); };
    document.head.appendChild(s);
  });
}
async function ensureVendors() {
  if (typeof document === 'undefined' || (typeof window !== 'undefined' && window.LightweightCharts && window.LightweightChartsDrawing)) return true;
  if (!_vendorPromise) _vendorPromise = (async () => { await Promise.all(VENDOR_SCRIPTS.map((spec) => loadScriptOnce(spec))); if (typeof window !== 'undefined' && !window.LightweightCharts) throw new Error('LightweightCharts 未就绪'); return true; })().catch((err) => { _vendorPromise = null; throw err; });
  return _vendorPromise;
}
function ensureHost() {
  if (_host) { const el = typeof document !== 'undefined' ? document.getElementById('klineModal') : null; if (!el || !el.classList.contains('klv2')) { try { _host.destroy(); } catch (e) {} _host = null; } }
  if (!_host) { _store = createKlineStore(); _host = createKlineHost(_store, sharedCache); }
  return _host;
}
export async function openKlineV2(opt) {
  const o = opt || {}, code = String(o.code || '').trim(), lc = code.toLowerCase();
  if (!code || lc === 'null' || lc === 'undefined') throw new Error('openKline 需要 code');
  cleanupLegacyEngineStorage(); await ensureVendors(); return ensureHost().open(o);
}
export function closeKlineV2() { try { _host?.close(); } catch (e) {} }
export async function mountEmbeddedV2(rootEl, opt) {
  const o = opt || {}; cleanupLegacyEngineStorage(); await ensureVendors();
  const host = createKlineHost(createKlineStore(o.storeOpts || {}), o.dataCache || sharedCache, { embedded: true, container: rootEl, customDrawer: o.customDrawer || null, chromePolicy: o.chromePolicy || null, keyPolicy: o.keyPolicy || null, timeFormatter: o.timeFormatter || null, tickMarkFormatter: o.tickMarkFormatter || null, onSubmitOrder: o.onSubmitOrder || null, onSubmitCondOrder: o.onSubmitCondOrder || null, onSubmitAlert: o.onSubmitAlert || null });
  if (o.code) host.open(o);
  return host;
}
export default { openKlineV2, closeKlineV2, mountEmbeddedV2 };
