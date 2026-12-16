// 板块四象图 · 星河天体图鉴薄代理层（唯一事实源：app/web/shared/quad_celestial.js）

import { esc } from './board.js';
import {
  CELESTIAL_KINDS, readQuadrantFxMode, isCelestialThemeActive, classifyCelestials,
  renderCelestialDefs, renderCelestialBubble, formatCelestialTip, renderCelestialLegendHtml,
} from '../../../web/shared/quad_celestial.js';

export {
  CELESTIAL_KINDS, readQuadrantFxMode, isCelestialThemeActive, classifyCelestials,
  renderCelestialDefs, renderCelestialBubble, formatCelestialTip, renderCelestialLegendHtml,
};

const keyOf = (r) => `${(r && r.side) || 'in'}|${(r && r.code) || ''}`;
const firstNonNull = (...vals) => {
  for (const v of vals) if (v != null) return v;
  return null;
};

export function toSectorQuadItem(p, flowMap = null, medWeight = null) {
  const r = (p && p.r) || {};
  const fm = (flowMap && r.code && flowMap[r.code]) || {};
  const amvPct = firstNonNull(r.pct, fm.amv_pct);
  const pricePct = firstNonNull(r.realPct, r.real_pct, fm.real_pct);
  const diverge = firstNonNull(r.diverge, fm.diverge,
    amvPct != null && pricePct != null ? Number((Number(amvPct) - Number(pricePct)).toFixed(2)) : null);
  const weightRatio = p && p.rt != null ? p.rt
    : (medWeight != null && Number(medWeight) > 0 && r.weight != null ? Number(r.weight) / Number(medWeight) : null);

  return {
    id: keyOf(r), code: r.code || '', name: r.name || r.code || '',
    cx: p ? p.cx : 0, cy: p ? p.cy : 0, r: p ? p.rr : 8,
    fill: (p && p.fill) || 'var(--dim)', side: r.side || 'in', isExit: Boolean(r.isExit),
    weight: r.weight ?? null, weightRatio, dw: r.dw ?? null, amvPct, pricePct,
    excessY: null, diverge,
    flow: r.flow != null ? r.flow : (fm.main != null ? Number(fm.main) / 1e4 : null),
    bull: firstNonNull(r.bull, fm.bull),
    isNew: Boolean(r.isNew), isReentry: Boolean(r.isReentry), flipped: Boolean(r.flipped),
    rankDelta: (r.rank != null && r.rankPrev != null) ? (Number(r.rankPrev) - Number(r.rank)) : null,
    surgeDy: null, surgeDx: null,
  };
}

export const isBlackholeThemeActive = (doc) => isCelestialThemeActive(doc);

export function pickBlackholeKeys(pts, opts = {}) {
  if (!Array.isArray(pts) || !pts.length) return new Map();
  const medWeight = opts.medWeight ?? null;
  const items = pts.map((p) => toSectorQuadItem(p, opts.flowMap || null, medWeight));
  const map = classifyCelestials(items, {
    mode: 'sector', period: opts.period ?? 1, isIndexLayer: Boolean(opts.isIndexLayer),
    poolSize: opts.poolSize ?? items.length, medWeight, yP95: null, maxActive: opts.maxActive,
  });
  if (opts.allKinds) return map;
  const out = new Map();
  map.forEach((info, id) => { if (info && info.kind === 'blackhole') out.set(id, info); });
  return out;
}

export function renderBlackholeDefs(scopeOrPts, activeKinds) {
  return renderCelestialDefs(typeof scopeOrPts === 'string' ? scopeOrPts : 'sector', activeKinds);
}

export function renderBlackholeBubble(p, info, dashAttr, ariaLabel, hostOpts = {}) {
  const item = toSectorQuadItem(p, hostOpts.flowMap || null, hostOpts.medWeight || null);
  const resolved = (info && info.kind) ? info : { kind: 'blackhole', rank: (info && info.rank) || 1, power: (info && info.power) || 1 };
  const pinR = (Math.max(4, Number(item.r) || 8) + (resolved.kind === 'blackhole' ? 4.5 : 3.5)).toFixed(1);
  const pinRingHtml = hostOpts.pinRingHtml ?? `<circle class="vq-ring" cx="${(Number(item.cx) || 0).toFixed(1)}" cy="${(Number(item.cy) || 0).toFixed(1)}" r="${pinR}" fill="none" style="stroke:var(--accent)" stroke-width="1.4" stroke-dasharray="3 2"/>`;
  return renderCelestialBubble(item, resolved, {
    scopeId: hostOpts.scopeId || 'sector', plotClipId: hostOpts.plotClipId || '',
    wrapperClass: hostOpts.wrapperClass || 'vq-b',
    wrapperAttrs: hostOpts.wrapperAttrs || `data-vkey="${esc(item.id)}" data-nocard`,
    dashAttr: dashAttr || '', pinRingHtml, ariaLabel: ariaLabel || item.name, exitMark: Boolean(item.isExit),
  });
}
