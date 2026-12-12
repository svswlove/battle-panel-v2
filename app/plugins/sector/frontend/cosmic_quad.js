/**
 * 板块四象图 · 宇宙主题「吸金大黑洞」渲染模块（纯 SVG + GPU CSS，零 JS rAF、零裸色）。
 * 仅在主题声明 `ui.quadrantFx = "blackhole"`（即 html[data-quadrant-fx="blackhole"]）时生效。
 */

function keyOf(r) {
  return r.side + '|' + r.code;
}

/** 判断当前主题是否开启四象黑洞特效（绝不写死主题名）。 */
export function isBlackholeThemeActive(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  const root = d && d.documentElement;
  if (!root || typeof root.getAttribute !== 'function') return false;
  try {
    return String(root.getAttribute('data-quadrant-fx') || '').trim().toLowerCase() === 'blackhole';
  } catch (e) {
    return false;
  }
}

/**
 * 选出四象图中吸金最强的 1~3 个板块（前 10% 榜/指数、非退出、区间权重净增 dw > 0）。
 * 综合权重净增与主力净流入排序，返回 Map<vkey, { rank: 1|2|3, power: 0..1 }>。
 */
export function pickBlackholeKeys(pts, { maxCount = 3 } = {}) {
  const out = new Map();
  if (!Array.isArray(pts) || !pts.length) return out;
  const cands = pts.filter((p) => (
    p && p.r && !p.r.isExit
    && (p.r.side === 'in' || p.r.side === 'all')
    && Number(p.r.dw) > 0
  ));
  if (!cands.length) return out;

  const maxDw = Math.max.apply(null, cands.map((p) => Number(p.r.dw) || 0)) || 1;
  const scored = cands.map((p) => {
    const dwNorm = (Number(p.r.dw) || 0) / maxDw;
    const fl = Number(p.r.flow);
    const flowBonus = Number.isFinite(fl) && fl > 0 ? Math.min(1.2, Math.log1p(fl) * 0.25) : 0;
    const quadBonus = p.q === '领先' ? 0.35 : (p.q === '改善' ? 0.15 : 0);
    return { p, score: dwNorm * 1.4 + flowBonus + quadBonus };
  }).sort((a, b) => b.score - a.score);

  const topScore = scored[0].score || 1;
  const limit = Math.max(1, Math.min(3, Number(maxCount) || 3));
  for (let i = 0; i < Math.min(limit, scored.length); i += 1) {
    const it = scored[i];
    out.set(keyOf(it.p.r), {
      rank: i + 1,
      power: Math.max(0.45, Math.min(1, it.score / topScore)),
    });
  }
  return out;
}

/** 复用型黑洞 SVG 渐变定义（100% 语义 token，零裸色）。 */
export function renderBlackholeDefs(pts, bhMap) {
  if (!bhMap || !bhMap.size) return '';
  return '<radialGradient id="vqBhHalo" cx="50%" cy="50%" r="50%">'
    + '<stop offset="0%" style="stop-color:var(--bg);stop-opacity:0.95"/>'
    + '<stop offset="42%" style="stop-color:var(--up-solid);stop-opacity:0.46"/>'
    + '<stop offset="68%" style="stop-color:var(--purple-300);stop-opacity:0.22"/>'
    + '<stop offset="100%" style="stop-color:var(--accent);stop-opacity:0"/>'
    + '</radialGradient>'
    + '<radialGradient id="vqBhCore" cx="50%" cy="50%" r="50%">'
    + '<stop offset="0%" style="stop-color:var(--bg);stop-opacity:1"/>'
    + '<stop offset="76%" style="stop-color:var(--bg);stop-opacity:0.98"/>'
    + '<stop offset="100%" style="stop-color:var(--card);stop-opacity:0.92"/>'
    + '</radialGradient>';
}

/** 渲染单个「吸金大黑洞」气泡（保留 .vq-b / .vq-ring / data-vkey / data-nocard 完整交互契约）。 */
export function renderBlackholeBubble(p, info, dashAttr, ariaLabel) {
  const k = keyOf(p.r);
  const cx = p.cx.toFixed(1);
  const cy = p.cy.toFixed(1);
  const rr = Math.max(8, p.rr);
  const rank = (info && info.rank) || 1;
  const haloR = (rr * (rank === 1 ? 2.1 : 1.85)).toFixed(1);
  const diskRx = (rr * 1.62).toFixed(1);
  const diskRy = (rr * 0.54).toFixed(1);
  const diskRx2 = (rr * 1.32).toFixed(1);
  const diskRy2 = (rr * 0.44).toFixed(1);
  const arcR = (rr * 1.24).toFixed(1);
  const coreR = (rr * 0.80).toFixed(1);
  const photonR = (rr * 0.96).toFixed(1);
  const pinR = (rr + 4.5).toFixed(1);

  return '<g class="vq-b vq-bh vq-bh-r' + rank + '" data-vkey="' + k + '" data-nocard tabindex="0" role="button"'
    + ' aria-label="' + ariaLabel + '">'
    + '<circle class="vq-bh-halo" cx="' + cx + '" cy="' + cy + '" r="' + haloR + '" fill="url(#vqBhHalo)"/>'
    + '<g class="vq-bh-tilt" transform="translate(' + cx + ' ' + cy + ') rotate(-24)">'
    + '<g class="vq-bh-spin">'
    + '<ellipse class="vq-bh-disk" cx="0" cy="0" rx="' + diskRx + '" ry="' + diskRy + '" fill="none" style="stroke:var(--up-solid)" stroke-width="2.1" stroke-dasharray="14 6 5 7" opacity="0.82"/>'
    + '<ellipse class="vq-bh-disk2" cx="0" cy="0" rx="' + diskRx2 + '" ry="' + diskRy2 + '" fill="none" style="stroke:var(--warn)" stroke-width="1.35" stroke-dasharray="9 7" opacity="0.72"/>'
    + '<circle class="vq-bh-arc" cx="0" cy="0" r="' + arcR + '" fill="none" style="stroke:var(--accent)" stroke-width="1.05" stroke-dasharray="6 11" opacity="0.58"/>'
    + '</g></g>'
    + '<circle class="vq-ring" cx="' + cx + '" cy="' + cy + '" r="' + pinR + '" fill="none" style="stroke:var(--accent)" stroke-width="1.4" stroke-dasharray="3 2"/>'
    + '<circle class="vq-bh-photon" cx="' + cx + '" cy="' + cy + '" r="' + photonR + '" fill="none" style="stroke:' + p.fill + '" stroke-width="2.1"' + (dashAttr || '') + '/>'
    + '<circle class="vq-bh-core" cx="' + cx + '" cy="' + cy + '" r="' + coreR + '" fill="url(#vqBhCore)" style="stroke:var(--warn)" stroke-opacity="0.58" stroke-width="1"/>'
    + '</g>';
}
