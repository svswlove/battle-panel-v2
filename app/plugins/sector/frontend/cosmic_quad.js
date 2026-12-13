/**
 * 板块四象图 · 星河天体图鉴薄代理层（唯一事实源：app/web/shared/quad_celestial.js）。
 *
 * 保留既有导出名兼容旧调用方与单测，内部全部委托共享层，杜绝第二份口径或几何实现。
 */

import { esc } from './board.js';
import {
  CELESTIAL_KINDS,
  readQuadrantFxMode,
  isCelestialThemeActive,
  classifyCelestials,
  renderCelestialDefs,
  renderCelestialBubble,
  formatCelestialTip,
  renderCelestialLegendHtml,
} from '../../../web/shared/quad_celestial.js';

export {
  CELESTIAL_KINDS,
  readQuadrantFxMode,
  isCelestialThemeActive,
  classifyCelestials,
  renderCelestialDefs,
  renderCelestialBubble,
  formatCelestialTip,
  renderCelestialLegendHtml,
};

function keyOf(r) {
  return String((r && r.side) || 'in') + '|' + String((r && r.code) || '');
}

/** 将板块四象图点位与 flowMap 归一化为共享 QuadItem（纯物理量，缺字段统一为 null）。 */
export function toSectorQuadItem(p, flowMap = null, medWeight = null) {
  const r = (p && p.r) || {};
  const fm = (flowMap && r.code && flowMap[r.code]) || {};
  const amvPct = r.pct != null ? r.pct : (fm.amv_pct != null ? fm.amv_pct : null);
  const realPct = r.realPct != null
    ? r.realPct
    : (r.real_pct != null ? r.real_pct : (fm.real_pct != null ? fm.real_pct : null));
  const diverge = r.diverge != null
    ? r.diverge
    : (fm.diverge != null
      ? fm.diverge
      : (amvPct != null && realPct != null ? Number((Number(amvPct) - Number(realPct)).toFixed(2)) : null));
  const flow = r.flow != null ? r.flow : (fm.main != null ? Number(fm.main) / 1e4 : null);
  const bull = r.bull != null ? r.bull : (fm.bull != null ? fm.bull : null);
  const rankDelta = (r.rank != null && r.rankPrev != null) ? (Number(r.rankPrev) - Number(r.rank)) : null;
  const weightRatio = p && p.rt != null
    ? p.rt
    : (medWeight != null && Number(medWeight) > 0 && r.weight != null
      ? Number(r.weight) / Number(medWeight)
      : null);

  return {
    id: keyOf(r),
    code: r.code || '',
    name: r.name || r.code || '',
    cx: p ? p.cx : 0,
    cy: p ? p.cy : 0,
    r: p ? p.rr : 8,
    fill: (p && p.fill) || 'var(--dim)',
    side: r.side || 'in',
    isExit: Boolean(r.isExit),
    weight: r.weight != null ? r.weight : null,
    weightRatio,
    dw: r.dw != null ? r.dw : null,
    amvPct,
    pricePct: realPct,
    excessY: null,
    diverge,
    flow,
    bull,
    isNew: Boolean(r.isNew),
    isReentry: Boolean(r.isReentry),
    flipped: Boolean(r.flipped),
    rankDelta,
    surgeDy: null,
    surgeDx: null,
  };
}

/** 兼容旧名：当前主题是否启用星河四象天体特效（只读 data-quadrant-fx）。 */
export function isBlackholeThemeActive(doc) {
  return isCelestialThemeActive(doc);
}

/**
 * 兼容旧名：基于共享分类器选出吸金黑洞（传 allKinds:true 时返回完整 4+1 映射）。
 * 自动继承共享层 amvPct >= 1.0 & pricePct >= 0 护栏（杜绝大跌日绿球误判黑洞）。
 */
export function pickBlackholeKeys(pts, opts = {}) {
  if (!Array.isArray(pts) || !pts.length) return new Map();
  const medWeight = opts.medWeight != null ? opts.medWeight : null;
  const items = pts.map((p) => toSectorQuadItem(p, opts.flowMap || null, medWeight));
  const map = classifyCelestials(items, {
    mode: 'sector',
    period: opts.period != null ? opts.period : 1,
    isIndexLayer: Boolean(opts.isIndexLayer),
    poolSize: opts.poolSize != null ? opts.poolSize : items.length,
    medWeight,
    yP95: null,
    maxActive: opts.maxActive,
  });
  if (opts.allKinds) return map;
  const out = new Map();
  map.forEach((info, id) => {
    if (info && info.kind === 'blackhole') out.set(id, info);
  });
  return out;
}

/** 兼容旧名：转发共享层实例隔离 <defs>（首参传 scopeId 字符串；兼容旧 2 参数组首参）。 */
export function renderBlackholeDefs(scopeOrPts, activeKinds) {
  const scopeId = typeof scopeOrPts === 'string' ? scopeOrPts : 'sector';
  return renderCelestialDefs(scopeId, activeKinds);
}

/** 兼容旧名：转发共享层天体气泡渲染，保留 .vq-b / .vq-ring / data-vkey / data-nocard 契约。 */
export function renderBlackholeBubble(p, info, dashAttr, ariaLabel, hostOpts = {}) {
  const item = toSectorQuadItem(p, hostOpts.flowMap || null, hostOpts.medWeight || null);
  const resolvedInfo = (info && info.kind)
    ? info
    : { kind: 'blackhole', rank: (info && info.rank) || 1, power: (info && info.power) || 1 };
  const rr = Math.max(4, Number(item.r) || 8);
  const pinR = (rr + (resolvedInfo.kind === 'blackhole' ? 4.5 : 3.5)).toFixed(1);
  const cx = (Number(item.cx) || 0).toFixed(1);
  const cy = (Number(item.cy) || 0).toFixed(1);
  const pinRingHtml = hostOpts.pinRingHtml != null
    ? hostOpts.pinRingHtml
    : ('<circle class="vq-ring" cx="' + cx + '" cy="' + cy + '" r="' + pinR
      + '" fill="none" style="stroke:var(--accent)" stroke-width="1.4" stroke-dasharray="3 2"/>');
  return renderCelestialBubble(item, resolvedInfo, {
    scopeId: hostOpts.scopeId || 'sector',
    plotClipId: hostOpts.plotClipId || '',
    wrapperClass: hostOpts.wrapperClass || 'vq-b',
    wrapperAttrs: hostOpts.wrapperAttrs || ('data-vkey="' + esc(item.id) + '" data-nocard'),
    dashAttr: dashAttr || '',
    pinRingHtml,
    ariaLabel: ariaLabel || item.name,
    exitMark: Boolean(item.isExit),
  });
}
