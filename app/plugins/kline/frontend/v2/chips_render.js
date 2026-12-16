/**
 * K线 v2 筹码分布画布绘制层（纯 ESM，零裸色值，零 createRadialGradient，Node 可导入）。
 */
import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { aCircle, aFill, aStroke, quadTo, roundRectPath, strokeLine } from './candle_trend_render.js?v=0.9.72';
import { aggregateIntradayChips } from './chips_calc.js?v=0.9.72';

const okNum = (x) => typeof x === 'number' && Number.isFinite(x);
const fmtP = (v) => (!okNum(v) ? '—' : v.toFixed(v < 5 ? 3 : 2));
const profitColOf = (pal) => pal.signalMain || pal.up;
const safeClipRect = (ctx, x, y, w, h) => {
  if (typeof ctx.clip !== 'function' || typeof ctx.rect !== 'function') return false;
  ctx.beginPath(); ctx.rect(x, y, Math.max(0, w), Math.max(0, h)); ctx.clip(); return true;
};
const fillRectA = (ctx, x, y, w, h, col, a) => withCanvasAlpha(ctx, a, () => { ctx.fillStyle = col; ctx.fillRect(x, y, Math.max(1, w), Math.max(0.8, h)); });
const strokeSegA = (ctx, x1, y1, x2, y2, col, a, dash) => { ctx.save(); if (dash?.length) ctx.setLineDash(dash); withCanvasAlpha(ctx, a, () => strokeLine(ctx, x1, y1, x2, y2, col)); ctx.restore(); };
const drawBoxFrame = (ctx, x, y, w, h, r, pal, isClassic, fillA, strokeA) => {
  if (isClassic) {
    fillRectA(ctx, x, y, w, h, pal.card, fillA);
    withCanvasAlpha(ctx, strokeA, () => { ctx.strokeStyle = pal.lineSoft; ctx.lineWidth = 1; ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1); });
  } else {
    aFill(ctx, fillA, pal.card, () => roundRectPath(ctx, x, y, w, h, r));
    aStroke(ctx, strokeA, pal.lineSoft, 1, () => roundRectPath(ctx, x + 0.5, y + 0.5, w - 1, h - 1, r));
  }
};
const safeOrb = (ctx, x, y, r, col, pal) => {
  if (typeof ctx.arc !== 'function' || typeof ctx.fill !== 'function') return;
  [[r * 2.4, pal.isDark ? 0.22 : 0.18, col], [r, 0.96, col], [r * 0.44, pal.isDark ? 0.85 : 0.72, pal.fgStrong]].forEach(([rad, a, c]) => aCircle(ctx, a, c, x, y, rad));
};
function smooth3(arr) {
  const n = arr.length, out = new Float64Array(n); let maxSm = 0;
  for (let i = 0; i < n; i += 1) { out[i] = (arr[i > 0 ? i - 1 : i] || 0) * 0.22 + (arr[i] || 0) * 0.56 + (arr[i < n - 1 ? i + 1 : i] || 0) * 0.22; if (out[i] > maxSm) maxSm = out[i]; }
  return { smooth: out, maxSm };
}
function buildContourPath(ctx, pts, rightEdge, closeToEdge) {
  ctx.beginPath();
  if (closeToEdge) { ctx.moveTo(rightEdge, pts[0].y); ctx.lineTo(pts[0].x, pts[0].y); } else ctx.moveTo(pts[0].x, pts[0].y);
  for (let i = 1; i < pts.length - 1; i += 1) quadTo(ctx, pts[i].x, pts[i].y, (pts[i].x + pts[i + 1].x) * 0.5, (pts[i].y + pts[i + 1].y) * 0.5);
  const last = pts[pts.length - 1]; ctx.lineTo(last.x, last.y);
  if (closeToEdge) { ctx.lineTo(rightEdge, last.y); ctx.closePath?.(); }
}
function hFadeGrad(ctx, xFrom, xTo, col, midStop) {
  if (typeof ctx.createLinearGradient !== 'function') return col;
  const g = ctx.createLinearGradient(xFrom, 0, xTo, 0);
  g.addColorStop(0, col); if (midStop > 0 && midStop < 1) g.addColorStop(midStop, col); g.addColorStop(1, 'transparent');
  return g;
}
function medianDy(ys) {
  const diffs = []; for (let i = 1; i < ys.length; i += 1) { const d = Math.abs(ys[i] - ys[i - 1]); if (d > 0.01) diffs.push(d); }
  return diffs.length ? diffs.sort((a, b) => a - b)[Math.floor(diffs.length / 2)] : 2;
}

function paintSplitContour(ctx, pts, rightEdge, maxBarW, clipX, clipW, yTop, yBot, yc, pal, opts) {
  const { rimTop, rimBot, fillTop, fillBot, lw, coreRange } = opts, profitCol = profitColOf(pal);
  const paintZone = (cTop, cBot, col, rimA, fillA, useClip) => {
    ctx.save();
    if (useClip && !safeClipRect(ctx, clipX, cTop, clipW, Math.max(0, cBot - cTop))) { ctx.restore(); return; }
    const g = hFadeGrad(ctx, rightEdge, rightEdge - maxBarW, col, 0.65);
    aFill(ctx, fillA, g, () => buildContourPath(ctx, pts, rightEdge, true));
    if (useClip && coreRange) { ctx.save(); if (safeClipRect(ctx, clipX, coreRange[0], clipW, coreRange[1])) aFill(ctx, fillA * 0.55, g, () => buildContourPath(ctx, pts, rightEdge, true)); ctx.restore(); }
    aStroke(ctx, rimA, col, lw, () => buildContourPath(ctx, pts, rightEdge, false));
    ctx.restore();
  };
  if (yc != null && typeof ctx.clip === 'function' && typeof ctx.rect === 'function') {
    const yC = Math.max(yTop, Math.min(yBot, yc));
    paintZone(yTop, yC, pal.accent, rimTop, fillTop, true); paintZone(yC, yBot, profitCol, rimBot, fillBot, true);
  } else paintZone(yTop, yBot, profitCol, rimBot, fillBot, false);
}

function drawClassicBars(ctx, vis, maxV, maxBarW, rightEdge, bh, close, isPocFn, pocExtra, pal) {
  const profitCol = profitColOf(pal);
  vis.forEach((it) => {
    const len = maxV > 0 ? (it.v / maxV) * maxBarW : 0; if (!(len > 0.3)) return;
    const isPoc = isPocFn(it), isProfit = close != null && it.p <= close;
    fillRectA(ctx, rightEdge - len, it.y - bh * 0.5, len, bh, isProfit ? profitCol : pal.accent, isProfit ? (isPoc ? 0.62 : 0.32) : (isPoc ? 0.66 : 0.36));
    if (isPoc) strokeSegA(ctx, rightEdge - len, it.y, rightEdge + pocExtra, it.y, pal.warn, 0.65, [2, 2]);
  });
}

export function createDailyChipsCanvas(containerEl) {
  if (typeof document === 'undefined' || !containerEl) return null;
  const cv = document.createElement('canvas');
  cv.className = 'klv2-daily-chips'; cv.style.cssText = 'position:absolute;top:0;right:0;pointer-events:none;z-index:0;display:none;';
  if (typeof containerEl.insertBefore === 'function' && containerEl.firstChild) containerEl.insertBefore(cv, containerEl.firstChild);
  else containerEl.appendChild?.(cv);
  return cv;
}

function drawContourLayer(ctx, chipsData, close, priceToY, rightEdge, maxBarW, H, pal, isGhost, psW) {
  const bins = chipsData.priceBins || [], { smooth, maxSm } = smooth3(chipsData.chipPct || []); if (!(maxSm > 0)) return false;
  const pts = [];
  bins.forEach((p, i) => { const y = priceToY(p); if (y != null && y >= -4 && y <= H + 4) pts.push({ x: rightEdge - (smooth[i] / maxSm) * maxBarW, y, p }); });
  if (pts.length < 2) return false;
  if (isGhost) {
    ctx.save(); aFill(ctx, pal.isDark ? 0.05 : 0.04, pal.dim, () => buildContourPath(ctx, pts, rightEdge, true));
    ctx.setLineDash([3.5, 3]); aStroke(ctx, pal.isDark ? 0.30 : 0.25, pal.dim, 1.1, () => buildContourPath(ctx, pts, rightEdge, false));
    ctx.restore(); return true;
  }
  const ycRaw = priceToY(close), y85 = okNum(chipsData.p85) ? priceToY(chipsData.p85) : null, y15 = okNum(chipsData.p15) ? priceToY(chipsData.p15) : null;
  const coreRange = (y85 != null && y15 != null) ? [Math.min(y85, y15), Math.abs(y15 - y85)] : null;
  paintSplitContour(ctx, pts, rightEdge, maxBarW, 0, rightEdge + 2, 0, H + 2, ycRaw ?? H, pal, {
    rimTop: pal.isDark ? 0.56 : 0.50, rimBot: pal.isDark ? 0.54 : 0.48, fillTop: pal.isDark ? 0.16 : 0.12, fillBot: pal.isDark ? 0.15 : 0.11, lw: 1.3, coreRange,
  });
  if (coreRange) {
    const topY = Math.max(0, coreRange[0]), botY = Math.min(H, coreRange[0] + coreRange[1]);
    if (botY > topY + 1) aFill(ctx, 0.58, pal.purple, () => roundRectPath(ctx, rightEdge - 2.5, topY, 2.5, botY - topY, 1.5));
  }
  const pocPt = pts.reduce((a, b) => (b.x < a.x ? b : a), pts[0]), yPoc = okNum(chipsData.pocPrice) ? (priceToY(chipsData.pocPrice) ?? pocPt.y) : pocPt.y;
  if (yPoc >= 0 && yPoc <= H) {
    const xEnd = Math.max(2, pocPt.x - 36);
    strokeSegA(ctx, rightEdge, yPoc, xEnd, yPoc, hFadeGrad(ctx, pocPt.x, xEnd, pal.warn, 0), 0.58, [3, 3]);
    safeOrb(ctx, pocPt.x, yPoc, 2.5, pal.warn, pal);
  }
  if (ycRaw != null && ycRaw >= 0 && ycRaw <= H) strokeSegA(ctx, rightEdge, ycRaw, Math.max(2, rightEdge - maxBarW * 1.12), ycRaw, hFadeGrad(ctx, rightEdge, Math.max(2, rightEdge - maxBarW * 1.12), pal.warn, 0), 0.42, [3, 3]);
  const ya = okNum(chipsData.avgCost) ? priceToY(chipsData.avgCost) : null;
  if (ya != null && ya >= 0 && ya <= H) {
    const avgEnd = Math.max(6, Math.min(rightEdge - 24, rightEdge - (psW || 0) - 14));
    ctx.save(); ctx.lineWidth = 1.5; strokeSegA(ctx, rightEdge, ya, avgEnd, ya, pal.purple, 0.78, null); ctx.restore();
    safeOrb(ctx, avgEnd, ya, 2.0, pal.purple, pal);
  }
  return true;
}

function drawStatsBox(ctx, W, H, cd, ghostChips, pal, psW, bottomPad, isClassic) {
  const hasRich = okNum(cd.p15) && okNum(cd.p85) && okNum(cd.con70), availW = Math.max(0, W - (psW || 0) - 4);
  if (!(H >= 115 && availW >= 110 && hasRich)) {
    const parts = [...(okNum(cd.winner) ? ['获利 ' + (cd.winner * 100).toFixed(0) + '%'] : []), ...(okNum(cd.avgCost) ? ['均 ' + fmtP(cd.avgCost)] : [])];
    if (!parts.length) return;
    ctx.save(); ctx.fillStyle = pal.dim; ctx.font = '10px sans-serif'; ctx.textAlign = 'right'; ctx.textBaseline = 'top';
    ctx.fillText(parts.join(' · '), Math.max(40, availW - 4), Math.min(H - 14, 24)); ctx.restore(); return;
  }
  const tag = cd.mode === 'vpvr' ? '区间VPVR' : (cd.basis === 'free_float' ? '自由CYQ' : '总流CYQ');
  const hasCov = cd.mode === 'cyq' && okNum(cd.coverage) && cd.coverage < 0.85, winVal = okNum(cd.winner) ? Math.max(0, Math.min(1, cd.winner)) : 0;
  const cardW = Math.min(156, Math.max(110, availW - 2)), cx = Math.max(2, availW - cardW);
  ctx.save(); ctx.textBaseline = 'middle';
  const putRow = (y, padX, lf, lCol, lt, rf, rCol, rt) => {
    ctx.font = lf; ctx.textAlign = 'left'; ctx.fillStyle = lCol; ctx.fillText(lt, cx + padX, y);
    if (rt) { ctx.font = rf; ctx.textAlign = 'right'; ctx.fillStyle = rCol; ctx.fillText(rt, cx + cardW - padX, y); }
  };
  if (isClassic) {
    const lines = [
      [tag + (hasCov ? (' · 覆' + Math.round(cd.coverage * 100) + '%') : ''), okNum(cd.winner) ? ('获利 ' + (cd.winner * 100).toFixed(0) + '%') : '', pal.dim, cd.winner >= 0.5 ? pal.up : pal.down, '600 9.5px sans-serif'],
      ['均 ' + fmtP(cd.avgCost), okNum(cd.pocPrice) ? ('峰 ' + fmtP(cd.pocPrice)) : '', pal.purple, pal.warn, '9.5px sans-serif'],
      ['70% ' + fmtP(cd.p15) + '-' + fmtP(cd.p85), (cd.con70 * 100).toFixed(1) + '%', pal.dim, pal.fg, '9.5px sans-serif'],
    ];
    if (H >= 158 && okNum(cd.p05) && okNum(cd.p95) && okNum(cd.con90)) lines.push(['90% ' + fmtP(cd.p05) + '-' + fmtP(cd.p95), (cd.con90 * 100).toFixed(1) + '%', pal.dim, pal.fg, '9.5px sans-serif']);
    const cardH = lines.length * 13 + 8, cy = Math.max(4, H - cardH - (bottomPad || 6));
    drawBoxFrame(ctx, cx, cy, cardW, cardH, 0, pal, true, 0.86, 0.9);
    lines.forEach(([lt, rt, lc, rc, f], li) => putRow(cy + 10.5 + li * 13, 5, f, lc, lt, f, rc, rt));
  } else {
    const show70 = H >= 148, cardH = show70 ? 54 : 41, cy = Math.max(4, H - cardH - (bottomPad || 6));
    const delta = (ghostChips && okNum(ghostChips.avgCost) && okNum(cd.avgCost)) ? (cd.avgCost - ghostChips.avgCost) : null;
    const deltaTxt = (delta != null && Math.abs(delta) >= 0.05) ? ((delta > 0 ? ' ↑+' : ' ↓') + delta.toFixed(1)) : '';
    drawBoxFrame(ctx, cx, cy, cardW, cardH, 8, pal, false, pal.isDark ? 0.78 : 0.86, 0.65);
    const bx = cx + 7, by = cy + 6, bw = Math.max(20, cardW - 14);
    aFill(ctx, 0.30, pal.accent, () => roundRectPath(ctx, bx, by, bw, 3.2, 1.6));
    aFill(ctx, 0.82, profitColOf(pal), () => roundRectPath(ctx, bx, by, Math.max(2, bw * winVal), 3.2, 1.6));
    putRow(cy + 18, 7, '600 9.5px sans-serif', winVal >= 0.5 ? pal.up : pal.down, '获利 ' + Math.round(winVal * 100) + '%', '9px sans-serif', pal.dim, tag + (hasCov ? ('·' + Math.round(cd.coverage * 100) + '%') : ''));
    putRow(cy + 31, 7, '9.5px sans-serif', pal.purple, '均 ' + fmtP(cd.avgCost) + deltaTxt, '9.5px sans-serif', pal.warn, okNum(cd.pocPrice) ? ('峰 ' + fmtP(cd.pocPrice)) : '');
    if (show70) putRow(cy + 44, 7, '9px sans-serif', pal.dim, '70% ' + fmtP(cd.p15) + '-' + fmtP(cd.p85), '9px sans-serif', pal.fg, (cd.con70 * 100).toFixed(1) + '%');
  }
  ctx.restore();
}

export function drawDailyChips(canvas, chipsData, barClose, priceToY, palette, opts) {
  if (!canvas || typeof canvas.getContext !== 'function') return false;
  if (!chipsData?.priceBins?.length || typeof priceToY !== 'function') { if (canvas.style) canvas.style.display = 'none'; return false; }
  const pal = palette || readPalette(), o = opts || {}, dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
  const hostW = canvas.parentElement?.clientWidth || canvas.clientWidth || 640, hostH = canvas.parentElement?.clientHeight || canvas.clientHeight || 320;
  const psW = Math.max(64, Math.ceil(Number(o.priceScaleW) || 0) + 2), plotW = Math.max(60, hostW - psW);
  const W = Math.min(hostW, psW + Math.min(plotW, Math.max(114, Math.min(156, Math.round(plotW * 0.18)))));
  const H = Math.max(40, o.paneH > 0 ? Math.min(hostH, Math.round(o.paneH)) : hostH), bottomPad = o.reserveBottom ? 22 : 6;
  const pw = Math.round(W * dpr), ph = Math.round(H * dpr);
  if (canvas.width !== pw) canvas.width = pw; if (canvas.height !== ph) canvas.height = ph;
  if (canvas.style) Object.entries({ right: '0px', zIndex: '0', width: W + 'px', height: H + 'px', display: 'block' }).forEach(([k, v]) => { if (canvas.style[k] !== v) canvas.style[k] = v; });
  const ctx = canvas.getContext('2d'); if (!ctx) return false;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
  const close = Number.isFinite(Number(barClose)) ? Number(barClose) : Number(chipsData.close);
  if (o.style === 'classic') {
    const pct = chipsData.chipPct || [], vis = [], ys = [];
    let maxPct = 0, pocIdx = okNum(chipsData.pocIdx) ? chipsData.pocIdx : -1;
    pct.forEach((v, i) => { if (v > maxPct) { maxPct = v; if (pocIdx < 0) pocIdx = i; } });
    chipsData.priceBins.forEach((p, i) => { const y = priceToY(p); if (y != null && y >= 0 && y <= H) { vis.push({ i, p, y, v: pct[i] || 0 }); ys.push(y); } });
    const dy = medianDy(ys), bh = Math.max(1, Math.min(6, dy >= 2 ? (dy - 0.5) : Math.max(1, dy * 0.92)));
    if (okNum(chipsData.p15) && okNum(chipsData.p85)) {
      const y85 = priceToY(chipsData.p85), y15 = priceToY(chipsData.p15);
      if (y85 != null && y15 != null) { const topY = Math.max(0, Math.min(y85, y15)), botY = Math.min(H, Math.max(y85, y15)); if (botY > topY + 1) fillRectA(ctx, W - 3, topY, 2, botY - topY, pal.purple, 0.55); }
    }
    drawClassicBars(ctx, vis, maxPct, Math.max(16, W - 8), W - 2, bh, close, (it) => it.i === pocIdx, 1, pal);
    const yc = priceToY(close); if (yc != null && yc >= 0 && yc <= H) strokeSegA(ctx, 0, yc, W - 2, yc, pal.warn, 0.58, [4, 3]);
    const ya = priceToY(chipsData.avgCost); if (ya != null && ya >= 0 && ya <= H) strokeSegA(ctx, 0, ya, W - 2, ya, pal.purple, 0.78, null);
    drawStatsBox(ctx, W, H, chipsData, null, pal, psW, bottomPad, true);
    return true;
  }
  const maxBarW = Math.max(16, W - 8), rightEdge = W - 2;
  if (o.ghostChips?.priceBins?.length >= 2) drawContourLayer(ctx, o.ghostChips, close, priceToY, rightEdge, maxBarW, H, pal, true, psW);
  drawContourLayer(ctx, chipsData, close, priceToY, rightEdge, maxBarW, H, pal, false, psW);
  drawStatsBox(ctx, W, H, chipsData, o.ghostChips || null, pal, psW, bottomPad, false);
  return true;
}

export function drawIntradayChipsOverlay(ctx, layout, chips, curPrice, hoverSlot, pal, opts) {
  const agg = aggregateIntradayChips(chips, hoverSlot, curPrice); if (!agg) return false;
  const { buckets, maxV, pocPrice, winner } = agg, pr = layout.priceRect;
  const plotRightX = layout.mainRect.x + layout.mainRect.w - 1, rulerW = okNum(layout.padR) ? Math.max(0, layout.padR) : 0;
  const rightX = (okNum(layout.w) && layout.w > plotRightX) ? (layout.w - 2) : plotRightX;
  const maxW = Math.min(110 + rulerW, layout.mainRect.w * 0.22 + rulerW), isClassic = !!(opts?.style === 'classic'), vis = [], ys = [];
  buckets.forEach((b) => { const y = layout.priceToY(b.p); if (y != null && y >= pr.y && y <= pr.y + pr.h) { vis.push({ p: b.p, v: b.v, y }); ys.push(y); } });
  if (!vis.length) return false;
  if (isClassic || vis.length < 2) {
    const dy = medianDy(ys);
    drawClassicBars(ctx, vis, maxV, maxW, rightX, Math.max(1, Math.min(4, dy >= 2 ? (dy - 0.4) : Math.max(1, dy * 0.9))), curPrice, (it) => Math.abs(it.p - pocPrice) < 1e-6, 0, pal);
  } else {
    const { smooth, maxSm } = smooth3(vis.map((v) => v.v)), pts = vis.map((v, idx) => ({ x: rightX - (smooth[idx] / (maxSm || 1)) * maxW, y: v.y, p: v.p }));
    paintSplitContour(ctx, pts, rightX, maxW, pr.x, Math.max(pr.w, rightX - pr.x) + 2, pr.y, pr.y + pr.h, curPrice != null ? layout.priceToY(curPrice) : null, pal, {
      rimTop: pal.isDark ? 0.54 : 0.48, rimBot: pal.isDark ? 0.52 : 0.46, fillTop: pal.isDark ? 0.15 : 0.11, fillBot: pal.isDark ? 0.14 : 0.10, lw: 1.2, coreRange: null,
    });
    const pocPt = pts.reduce((a, b) => (b.x < a.x ? b : a), pts[0]), yPoc = layout.priceToY(pocPrice) ?? pocPt.y;
    if (yPoc >= pr.y && yPoc <= pr.y + pr.h) { strokeSegA(ctx, rightX, yPoc, Math.max(pr.x, pocPt.x - 24), yPoc, pal.warn, 0.56, [2.5, 2.5]); safeOrb(ctx, pocPt.x, yPoc, 2.2, pal.warn, pal); }
  }
  if (!layout.compact && pr.h >= 120 && maxW >= 72) {
    const txt = (okNum(winner) ? ('获利 ' + Math.round(winner * 100) + '% · ') : '') + '峰 ' + fmtP(pocPrice);
    ctx.save(); ctx.font = '9.5px sans-serif';
    const tw = (ctx.measureText ? ctx.measureText(txt).width : txt.length * 6) + 12, ph = 16;
    drawBoxFrame(ctx, plotRightX - tw - 2, pr.y + pr.h - ph - 4, tw, ph, 8, pal, isClassic, isClassic ? 0.84 : (pal.isDark ? 0.76 : 0.84), isClassic ? 0.85 : 0.62);
    ctx.fillStyle = pal.dim; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    ctx.fillText(txt, plotRightX - 8, pr.y + pr.h - ph * 0.5 - 3.5); ctx.restore();
  }
  return true;
}
