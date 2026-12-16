// 壳层盘面只读锚点采样器与星河巡航前台/交互退出桥接（零裸色、零 DOM 写入）

const SHIELD_CARD_SEL = '.card, .pv-card, .dash-card, .kpi, [class*="-card"], section';
const BULL_NODE_SEL = '.up, .is-up, .viz-up, .dx-up, .rv-six-up, .rvp-up';
const DOWN_NODE_SEL = '.down, .is-down, .viz-down, .dx-down, .rv-six-down, .rvp-down';
const BH_NODE_SEL = '.vq-bh, [data-celestial="blackhole"]';
const FORCE_REASONS = new Set(['leverage_wipeout', 'blackhole_boom', 'a_kill', 'storm_drain']);

export const isForegroundActive = () =>
  typeof document === 'undefined' || (document.visibilityState === 'visible' && (typeof document.hasFocus !== 'function' || !!document.hasFocus()));

export const readCruiseIdle = () => 30;

export function emitCruiseRecord(detail) {
  if (!detail || typeof document === 'undefined') return;
  if (!((Number(detail.score) || 0) > 0 || (Number(detail.peakScore) || 0) > 0 || FORCE_REASONS.has(detail.reason))) return;
  try { document.dispatchEvent(new CustomEvent('panel:cruise-record', { detail })); } catch {}
}

export function bindInteractExit(onInteract) {
  if (typeof document === 'undefined' || typeof onInteract !== 'function') return () => {};
  const handler = () => onInteract('input'), opts = { passive: true, capture: true };
  const evs = ['pointerdown', 'keydown', 'wheel'];
  evs.forEach((ev) => document.addEventListener(ev, handler, opts));
  return () => evs.forEach((ev) => document.removeEventListener(ev, handler, opts));
}

const inViewport = (r, vw, vh) => r.right > 12 && r.left < vw - 12 && r.bottom > 12 && r.top < vh - 12;

export function sampleStageAnchors(stageEl) {
  const out = { shields: [], bullNodes: [], bhNodes: [], downCount: 0 };
  if (typeof stageEl?.querySelectorAll !== 'function' || typeof window === 'undefined') return out;
  const vw = Math.max(320, window.innerWidth || 1280), vh = Math.max(240, window.innerHeight || 720);

  for (const node of stageEl.querySelectorAll(SHIELD_CARD_SEL)) {
    if (out.shields.length >= 6) break;
    const r = node?.getBoundingClientRect?.();
    if (!r || r.width < 160 || r.height < 72 || r.width > vw * 0.85 || r.height > vh * 0.82 || !inViewport(r, vw, vh)) continue;
    const x = Math.max(8, r.left), y = Math.max(8, r.top), w = Math.min(vw - 8, r.right) - x, h = Math.min(vh - 8, r.bottom) - y;
    if (w >= 140 && h >= 64) out.shields.push({ x, y, w, h, key: `s_${Math.round(x / 16)}_${Math.round(y / 16)}` });
  }

  const bulls = stageEl.querySelectorAll(BULL_NODE_SEL), step = Math.max(1, Math.floor(bulls.length / 18));
  for (let i = 0; i < bulls.length && out.bullNodes.length < 6; i += step) {
    const r = bulls[i]?.getBoundingClientRect?.();
    if (!r || r.width < 18 || r.height < 10 || !inViewport(r, vw, vh)) continue;
    const cx = r.left + r.width * 0.5, cy = r.top + r.height * 0.5;
    out.bullNodes.push({ cx, cy, key: `b_${Math.round(cx / 24)}_${Math.round(cy / 24)}` });
  }

  for (const node of stageEl.querySelectorAll(BH_NODE_SEL)) {
    if (out.bhNodes.length >= 3) break;
    const r = node?.getBoundingClientRect?.();
    if (!r || r.width < 16 || r.height < 16 || !inViewport(r, vw, vh)) continue;
    const cx = r.left + r.width * 0.5, cy = r.top + r.height * 0.5;
    const rawName = node.getAttribute?.('data-celestial-name') || node.getAttribute?.('aria-label') || '';
    const name = String(rawName).trim().split(/[\s，,｜|]+/)[0] || '吸金主线';
    out.bhNodes.push({ cx, cy, r: Math.max(14, Math.min(48, Math.max(r.width, r.height) * 0.5)), key: `bh_${Math.round(cx / 20)}_${Math.round(cy / 20)}`, name });
  }

  const downs = stageEl.querySelectorAll(DOWN_NODE_SEL), dStep = Math.max(1, Math.floor(downs.length / 24));
  for (let i = 0; i < downs.length; i += dStep) {
    const r = downs[i]?.getBoundingClientRect?.();
    if (r && r.width >= 12 && r.height >= 8 && inViewport(r, vw, vh)) out.downCount += 1;
  }
  return out;
}
