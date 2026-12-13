// 壳层盘面只读锚点采样器与星河巡航前台/交互退出桥接（零裸色、零 DOM 写入）

const SHIELD_CARD_SEL = '.card, .pv-card, .dash-card, .kpi, [class*="-card"], section';
const BULL_NODE_SEL = '.up, .is-up, .viz-up, .dx-up, .rv-six-up, .rvp-up';
const DOWN_NODE_SEL = '.down, .is-down, .viz-down, .dx-down, .rv-six-down, .rvp-down';
const BH_NODE_SEL = '.vq-bh, [data-celestial="blackhole"]';

export function isForegroundActive() {
  if (typeof document === 'undefined') return true;
  if (document.visibilityState !== 'visible') return false;
  if (typeof document.hasFocus === 'function') return !!document.hasFocus();
  return true;
}

export function readCruiseIdle() {
  return 30;
}

export function emitCruiseRecord(detail) {
  if (!detail || typeof document === 'undefined') return;
  const sc = Number(detail.score) || 0;
  const pk = Number(detail.peakScore) || 0;
  const r = detail.reason;
  const allow = sc > 0 || pk > 0 || r === 'leverage_wipeout' || r === 'blackhole_boom' || r === 'a_kill' || r === 'storm_drain';
  if (!allow) return;
  try {
    document.dispatchEvent(new CustomEvent('panel:cruise-record', { detail }));
  } catch (err) { /* 忽略非标准环境 */ }
}

export function bindInteractExit(onInteract) {
  if (typeof document === 'undefined' || typeof onInteract !== 'function') return function () {};
  const handler = function () { onInteract('input'); };
  const opts = { passive: true, capture: true };
  document.addEventListener('pointerdown', handler, opts);
  document.addEventListener('keydown', handler, opts);
  document.addEventListener('wheel', handler, opts);
  return function () {
    document.removeEventListener('pointerdown', handler, opts);
    document.removeEventListener('keydown', handler, opts);
    document.removeEventListener('wheel', handler, opts);
  };
}

function inViewport(r, vw, vh) {
  return r.right > 12 && r.left < vw - 12 && r.bottom > 12 && r.top < vh - 12;
}

export function sampleStageAnchors(stageEl) {
  const out = { shields: [], bullNodes: [], bhNodes: [], downCount: 0 };
  if (!stageEl || typeof stageEl.querySelectorAll !== 'function' || typeof window === 'undefined') return out;
  const vw = Math.max(320, window.innerWidth || 1280);
  const vh = Math.max(240, window.innerHeight || 720);

  const cards = stageEl.querySelectorAll(SHIELD_CARD_SEL);
  for (let i = 0; i < cards.length && out.shields.length < 6; i += 1) {
    const node = cards[i];
    if (!node || typeof node.getBoundingClientRect !== 'function') continue;
    const r = node.getBoundingClientRect();
    if (r.width < 160 || r.height < 72 || r.width > vw * 0.85 || r.height > vh * 0.82) continue;
    if (!inViewport(r, vw, vh)) continue;
    const x = Math.max(8, r.left), y = Math.max(8, r.top);
    const w = Math.min(vw - 8, r.right) - x, h = Math.min(vh - 8, r.bottom) - y;
    if (w >= 140 && h >= 64) {
      out.shields.push({ x, y, w, h, key: 's_' + Math.round(x / 16) + '_' + Math.round(y / 16) });
    }
  }

  const bulls = stageEl.querySelectorAll(BULL_NODE_SEL);
  const step = Math.max(1, Math.floor(bulls.length / 18));
  for (let i = 0; i < bulls.length && out.bullNodes.length < 6; i += step) {
    const node = bulls[i];
    if (!node || typeof node.getBoundingClientRect !== 'function') continue;
    const r = node.getBoundingClientRect();
    if (r.width < 18 || r.height < 10 || !inViewport(r, vw, vh)) continue;
    const cx = r.left + r.width * 0.5, cy = r.top + r.height * 0.5;
    out.bullNodes.push({ cx, cy, key: 'b_' + Math.round(cx / 24) + '_' + Math.round(cy / 24) });
  }

  const bhs = stageEl.querySelectorAll(BH_NODE_SEL);
  for (let i = 0; i < bhs.length && out.bhNodes.length < 3; i += 1) {
    const node = bhs[i];
    if (!node || typeof node.getBoundingClientRect !== 'function') continue;
    const r = node.getBoundingClientRect();
    if (r.width < 16 || r.height < 16 || !inViewport(r, vw, vh)) continue;
    const cx = r.left + r.width * 0.5, cy = r.top + r.height * 0.5;
    const rad = Math.max(14, Math.min(48, Math.max(r.width, r.height) * 0.5));
    const rawName = (node.getAttribute && (node.getAttribute('data-celestial-name') || node.getAttribute('aria-label'))) || '';
    const name = String(rawName).trim().split(/[\s，,｜|]+/)[0] || '吸金主线';
    out.bhNodes.push({ cx, cy, r: rad, key: 'bh_' + Math.round(cx / 20) + '_' + Math.round(cy / 20), name });
  }
  const downs = stageEl.querySelectorAll(DOWN_NODE_SEL);
  const dStep = Math.max(1, Math.floor(downs.length / 24));
  for (let i = 0; i < downs.length; i += dStep) {
    const node = downs[i];
    if (!node || typeof node.getBoundingClientRect !== 'function') continue;
    const r = node.getBoundingClientRect();
    if (r.width >= 12 && r.height >= 8 && inViewport(r, vw, vh)) out.downCount += 1;
  }
  return out;
}
