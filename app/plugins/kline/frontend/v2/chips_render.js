/**
 * K线 v2 筹码分布画布绘制层（纯 ESM，零裸色值，零 createRadialGradient，Node 可导入）。
 * 琉璃/量能模式启用「迁移幽灵轮廓」（平滑样条 + 10 日前幽灵虚影 + 70% 核心亮带 + 悬浮毛玻璃胶囊）；
 * 经典模式（style === 'classic'）100% 保留原有通达信实心柱与统计方框。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { aggregateIntradayChips } from './chips_calc.js?v=0.9.72';

const okNum = (x) => typeof x === 'number' && Number.isFinite(x);
const fmtP = (v) => (!okNum(v) ? '—' : v.toFixed(v < 5 ? 3 : 2));
const profitColOf = (pal) => pal.signalMain || pal.up;
const quadTo = (ctx, cx, cy, x, y) => { if (typeof ctx.quadraticCurveTo === 'function') ctx.quadraticCurveTo(cx, cy, x, y); else ctx.lineTo(x, y); };
const safeClose = (ctx) => { if (typeof ctx.closePath === 'function') ctx.closePath(); };
const safeFill = (ctx) => { if (typeof ctx.fill === 'function') ctx.fill(); };

function fillRectA(ctx, x, y, w, h, col, alpha) {
  withCanvasAlpha(ctx, alpha, () => { ctx.fillStyle = col; ctx.fillRect(x, y, Math.max(1, w), Math.max(0.8, h)); });
}
function strokeSegA(ctx, x1, y1, x2, y2, col, alpha, dash) {
  ctx.save();
  if (dash && dash.length) ctx.setLineDash(dash);
  withCanvasAlpha(ctx, alpha, () => {
    ctx.strokeStyle = col; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
  });
  ctx.restore();
}
function roundRectPath(ctx, x, y, w, h, r) {
  const rad = Math.min(Math.max(0, r), w * 0.5, h * 0.5);
  ctx.beginPath();
  if (rad <= 0.4) {
    if (typeof ctx.rect === 'function') ctx.rect(x, y, w, h);
    else { ctx.moveTo(x, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + h); ctx.lineTo(x, y + h); safeClose(ctx); }
    return;
  }
  ctx.moveTo(x + rad, y); ctx.lineTo(x + w - rad, y); quadTo(ctx, x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad); quadTo(ctx, x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h); quadTo(ctx, x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad); quadTo(ctx, x, y, x + rad, y); safeClose(ctx);
}
function safeOrb(ctx, x, y, r, col, pal) {
  if (typeof ctx.arc !== 'function' || typeof ctx.fill !== 'function') return;
  const rings = [[r * 2.4, pal.isDark ? 0.22 : 0.18, col], [r, 0.96, col], [r * 0.44, pal.isDark ? 0.85 : 0.72, pal.fgStrong]];
  rings.forEach(([rad, a, c]) => withCanvasAlpha(ctx, a, () => {
    ctx.fillStyle = c; ctx.beginPath(); ctx.arc(x, y, rad, 0, Math.PI * 2); ctx.fill();
  }));
}
function safeClipRect(ctx, x, y, w, h) {
  if (typeof ctx.clip !== 'function' || typeof ctx.rect !== 'function') return false;
  ctx.beginPath(); ctx.rect(x, y, Math.max(0, w), Math.max(0, h)); ctx.clip();
  return true;
}
function smooth3(arr) {
  const n = arr.length;
  const out = new Float64Array(n);
  let maxSm = 0;
  for (let i = 0; i < n; i += 1) {
    const a = i > 0 ? (arr[i - 1] || 0) : (arr[i] || 0);
    const b = arr[i] || 0;
    const c = i < n - 1 ? (arr[i + 1] || 0) : (arr[i] || 0);
    out[i] = a * 0.22 + b * 0.56 + c * 0.22;
    if (out[i] > maxSm) maxSm = out[i];
  }
  return { smooth: out, maxSm };
}
function buildContourPath(ctx, pts, rightEdge, closeToEdge) {
  ctx.beginPath();
  if (closeToEdge) { ctx.moveTo(rightEdge, pts[0].y); ctx.lineTo(pts[0].x, pts[0].y); }
  else ctx.moveTo(pts[0].x, pts[0].y);
  for (let i = 1; i < pts.length - 1; i += 1) {
    quadTo(ctx, pts[i].x, pts[i].y, (pts[i].x + pts[i + 1].x) * 0.5, (pts[i].y + pts[i + 1].y) * 0.5);
  }
  const last = pts[pts.length - 1];
  ctx.lineTo(last.x, last.y);
  if (closeToEdge) { ctx.lineTo(rightEdge, last.y); safeClose(ctx); }
}
function hFadeGrad(ctx, xFrom, xTo, col, midStop) {
  if (typeof ctx.createLinearGradient !== 'function') return col;
  const g = ctx.createLinearGradient(xFrom, 0, xTo, 0);
  g.addColorStop(0, col);
  if (midStop > 0 && midStop < 1) g.addColorStop(midStop, col);
  g.addColorStop(1, 'transparent');
  return g;
}
function medianDy(ys) {
  if (ys.length < 2) return 2;
  const diffs = [];
  for (let i = 1; i < ys.length; i += 1) { const d = Math.abs(ys[i] - ys[i - 1]); if (d > 0.01) diffs.push(d); }
  if (!diffs.length) return 2;
  diffs.sort((a, b) => a - b);
  return diffs[Math.floor(diffs.length / 2)];
}

/** 创建右侧日/周/VPVR 筹码叠加画布（挂载于主图容器底层 z-index:0，位于 K 线与右侧标尺文字之下）。 */
export function createDailyChipsCanvas(containerEl) {
  if (typeof document === 'undefined' || !containerEl) return null;
  const cv = document.createElement('canvas');
  cv.className = 'klv2-daily-chips';
  cv.style.cssText = 'position:absolute;top:0;right:0;pointer-events:none;z-index:0;display:none;';
  if (typeof containerEl.insertBefore === 'function' && containerEl.firstChild) containerEl.insertBefore(cv, containerEl.firstChild);
  else if (typeof containerEl.appendChild === 'function') containerEl.appendChild(cv);
  return cv;
}

function drawContourLayer(ctx, chipsData, close, priceToY, rightEdge, maxBarW, H, pal, isGhost, psW) {
  const bins = chipsData.priceBins || [];
  const { smooth, maxSm } = smooth3(chipsData.chipPct || []);
  if (!(maxSm > 0)) return false;
  const pts = [];
  for (let i = 0; i < bins.length; i += 1) {
    const y = priceToY(bins[i]);
    if (y == null || y < -4 || y > H + 4) continue;
    pts.push({ x: rightEdge - (smooth[i] / maxSm) * maxBarW, y, p: bins[i] });
  }
  if (pts.length < 2) return false;

  if (isGhost) {
    ctx.save();
    withCanvasAlpha(ctx, pal.isDark ? 0.05 : 0.04, () => {
      ctx.fillStyle = pal.dim; buildContourPath(ctx, pts, rightEdge, true); safeFill(ctx);
    });
    ctx.setLineDash([3.5, 3]); ctx.lineWidth = 1.1;
    withCanvasAlpha(ctx, pal.isDark ? 0.30 : 0.25, () => {
      ctx.strokeStyle = pal.dim; buildContourPath(ctx, pts, rightEdge, false); ctx.stroke();
    });
    ctx.restore();
    return true;
  }

  const profitCol = profitColOf(pal);
  const ycRaw = priceToY(close);
  const yc = ycRaw == null ? H : Math.max(0, Math.min(H, ycRaw));
  const y85 = okNum(chipsData.p85) ? priceToY(chipsData.p85) : null;
  const y15 = okNum(chipsData.p15) ? priceToY(chipsData.p15) : null;
  const hasCore = y85 != null && y15 != null;

  const paintZone = (cTop, cBot, col, rimA, fillA, useClip) => {
    ctx.save();
    if (useClip && !safeClipRect(ctx, 0, cTop, rightEdge + 2, Math.max(0, cBot - cTop))) { ctx.restore(); return; }
    const g = hFadeGrad(ctx, rightEdge, rightEdge - maxBarW, col, 0.65);
    withCanvasAlpha(ctx, fillA, () => { ctx.fillStyle = g; buildContourPath(ctx, pts, rightEdge, true); safeFill(ctx); });
    if (useClip && hasCore) {
      ctx.save();
      if (safeClipRect(ctx, 0, Math.min(y85, y15), rightEdge + 2, Math.abs(y15 - y85))) {
        withCanvasAlpha(ctx, fillA * 0.55, () => { ctx.fillStyle = g; buildContourPath(ctx, pts, rightEdge, true); safeFill(ctx); });
      }
      ctx.restore();
    }
    ctx.lineWidth = 1.3;
    withCanvasAlpha(ctx, rimA, () => { ctx.strokeStyle = col; buildContourPath(ctx, pts, rightEdge, false); ctx.stroke(); });
    ctx.restore();
  };

  if (typeof ctx.clip === 'function' && typeof ctx.rect === 'function') {
    paintZone(0, yc, pal.accent, pal.isDark ? 0.56 : 0.50, pal.isDark ? 0.16 : 0.12, true);
    paintZone(yc, H + 2, profitCol, pal.isDark ? 0.54 : 0.48, pal.isDark ? 0.15 : 0.11, true);
  } else {
    paintZone(0, H, profitCol, pal.isDark ? 0.54 : 0.48, pal.isDark ? 0.15 : 0.11, false);
  }

  // 70% 价值核心区右缘细光轨
  if (hasCore) {
    const topY = Math.max(0, Math.min(y85, y15));
    const botY = Math.min(H, Math.max(y85, y15));
    if (botY > topY + 1) {
      withCanvasAlpha(ctx, 0.58, () => {
        ctx.fillStyle = pal.purple; roundRectPath(ctx, rightEdge - 2.5, topY, 2.5, botY - topY, 1.5); safeFill(ctx);
      });
    }
  }

  // 主筹峰 POC 亮珠与短渐变导引虚线
  const pocPt = pts.reduce((a, b) => (b.x < a.x ? b : a), pts[0]);
  const yPoc = okNum(chipsData.pocPrice) ? (priceToY(chipsData.pocPrice) ?? pocPt.y) : pocPt.y;
  if (yPoc >= 0 && yPoc <= H) {
    const xEnd = Math.max(2, pocPt.x - 36);
    strokeSegA(ctx, rightEdge, yPoc, xEnd, yPoc, hFadeGrad(ctx, pocPt.x, xEnd, pal.warn, 0), 0.58, [3, 3]);
    safeOrb(ctx, pocPt.x, yPoc, 2.5, pal.warn, pal);
  }

  // 现价微虚线（仅横跨筹码区并向左淡出）
  if (ycRaw != null && ycRaw >= 0 && ycRaw <= H) {
    const xEnd = Math.max(2, rightEdge - maxBarW * 1.12);
    strokeSegA(ctx, rightEdge, ycRaw, xEnd, ycRaw, hFadeGrad(ctx, rightEdge, xEnd, pal.warn, 0), 0.42, [3, 3]);
  }

  // 平均成本右缘短紫标 + 微珠（微珠落在标尺左侧内缘，避开价格数字）
  const ya = okNum(chipsData.avgCost) ? priceToY(chipsData.avgCost) : null;
  if (ya != null && ya >= 0 && ya <= H) {
    const avgEnd = Math.max(6, Math.min(rightEdge - 24, rightEdge - (psW || 0) - 14));
    ctx.save(); ctx.lineWidth = 1.5;
    strokeSegA(ctx, rightEdge, ya, avgEnd, ya, pal.purple, 0.78, null);
    ctx.restore();
    safeOrb(ctx, avgEnd, ya, 2.0, pal.purple, pal);
  }
  return true;
}

function drawGlassStatsCapsule(ctx, W, H, chipsData, ghostChips, pal, psW, bottomPad) {
  const hasRich = okNum(chipsData.p15) && okNum(chipsData.p85) && okNum(chipsData.con70);
  const availW = Math.max(0, W - (psW || 0) - 4);
  if (!(H >= 115 && availW >= 110 && hasRich)) {
    ctx.save();
    ctx.fillStyle = pal.dim; ctx.font = '10px sans-serif'; ctx.textAlign = 'right'; ctx.textBaseline = 'top';
    const parts = [];
    if (okNum(chipsData.winner)) parts.push('获利 ' + (chipsData.winner * 100).toFixed(0) + '%');
    if (okNum(chipsData.avgCost)) parts.push('均 ' + fmtP(chipsData.avgCost));
    if (parts.length) ctx.fillText(parts.join(' · '), Math.max(40, availW - 4), Math.min(H - 14, 24));
    ctx.restore();
    return;
  }

  const show70 = H >= 148;
  const cardW = Math.min(156, Math.max(110, availW - 2)); const cardH = show70 ? 54 : 41;
  const cx = Math.max(2, availW - cardW); const cy = Math.max(4, H - cardH - (bottomPad || 6));
  const tag = chipsData.mode === 'vpvr' ? '区间VPVR' : (chipsData.basis === 'free_float' ? '自由CYQ' : '总流CYQ');
  const covTxt = (chipsData.mode === 'cyq' && okNum(chipsData.coverage) && chipsData.coverage < 0.85)
    ? ('·' + Math.round(chipsData.coverage * 100) + '%') : '';
  const winVal = okNum(chipsData.winner) ? Math.max(0, Math.min(1, chipsData.winner)) : 0;
  const delta = (ghostChips && okNum(ghostChips.avgCost) && okNum(chipsData.avgCost)) ? (chipsData.avgCost - ghostChips.avgCost) : null;
  const deltaTxt = (delta != null && Math.abs(delta) >= 0.05) ? ((delta > 0 ? ' ↑+' : ' ↓') + delta.toFixed(1)) : '';

  ctx.save();
  withCanvasAlpha(ctx, pal.isDark ? 0.78 : 0.86, () => { ctx.fillStyle = pal.card; roundRectPath(ctx, cx, cy, cardW, cardH, 8); safeFill(ctx); });
  withCanvasAlpha(ctx, 0.65, () => { ctx.strokeStyle = pal.lineSoft; ctx.lineWidth = 1; roundRectPath(ctx, cx + 0.5, cy + 0.5, cardW - 1, cardH - 1, 8); ctx.stroke(); });

  // 顶部迷你获利/套牢进度条（与筹码峰色号一致）
  const bx = cx + 7; const by = cy + 6; const bw = Math.max(20, cardW - 14);
  withCanvasAlpha(ctx, 0.30, () => { ctx.fillStyle = pal.accent; roundRectPath(ctx, bx, by, bw, 3.2, 1.6); safeFill(ctx); });
  withCanvasAlpha(ctx, 0.82, () => { ctx.fillStyle = profitColOf(pal); roundRectPath(ctx, bx, by, Math.max(2, bw * winVal), 3.2, 1.6); safeFill(ctx); });

  ctx.textBaseline = 'middle';
  // Row 1: 获利 xx% + 标签
  ctx.font = '600 9.5px sans-serif';
  ctx.textAlign = 'left'; ctx.fillStyle = winVal >= 0.5 ? pal.up : pal.down;
  ctx.fillText('获利 ' + Math.round(winVal * 100) + '%', cx + 7, cy + 18);
  ctx.font = '9px sans-serif';
  ctx.textAlign = 'right'; ctx.fillStyle = pal.dim;
  ctx.fillText(tag + covTxt, cx + cardW - 7, cy + 18);

  // Row 2: 均 xxx ↑+x.x + 峰 xxx
  ctx.font = '9.5px sans-serif';
  ctx.textAlign = 'left'; ctx.fillStyle = pal.purple;
  ctx.fillText('均 ' + fmtP(chipsData.avgCost) + deltaTxt, cx + 7, cy + 31);
  if (okNum(chipsData.pocPrice)) {
    ctx.textAlign = 'right'; ctx.fillStyle = pal.warn;
    ctx.fillText('峰 ' + fmtP(chipsData.pocPrice), cx + cardW - 7, cy + 31);
  }

  // Row 3: 70% 集中区间与窄度
  if (show70) {
    ctx.font = '9px sans-serif';
    ctx.textAlign = 'left'; ctx.fillStyle = pal.dim;
    ctx.fillText('70% ' + fmtP(chipsData.p15) + '-' + fmtP(chipsData.p85), cx + 7, cy + 44);
    ctx.textAlign = 'right'; ctx.fillStyle = pal.fg;
    ctx.fillText((chipsData.con70 * 100).toFixed(1) + '%', cx + cardW - 7, cy + 44);
  }
  ctx.restore();
}

function drawClassicDailyChips(ctx, chipsData, close, priceToY, W, H, pal, psW, bottomPad) {
  const pct = chipsData.chipPct || [];
  let maxPct = 0; let pocIdx = okNum(chipsData.pocIdx) ? chipsData.pocIdx : -1;
  for (let i = 0; i < pct.length; i += 1) { if (pct[i] > maxPct) { maxPct = pct[i]; if (pocIdx < 0) pocIdx = i; } }
  const vis = []; const ys = [];
  for (let i = 0; i < chipsData.priceBins.length; i += 1) {
    const p = chipsData.priceBins[i]; const y = priceToY(p);
    if (y == null || y < 0 || y > H) continue;
    vis.push({ i, p, y, v: pct[i] || 0 }); ys.push(y);
  }
  const dy = medianDy(ys);
  const bh = Math.max(1, Math.min(6, dy >= 2 ? (dy - 0.5) : Math.max(1, dy * 0.92)));
  const maxBarW = Math.max(16, W - 8); const rightEdge = W - 2;
  const profitCol = profitColOf(pal);

  if (okNum(chipsData.p15) && okNum(chipsData.p85)) {
    const y85 = priceToY(chipsData.p85); const y15 = priceToY(chipsData.p15);
    if (y85 != null && y15 != null) {
      const topY = Math.max(0, Math.min(y85, y15)); const botY = Math.min(H, Math.max(y85, y15));
      if (botY > topY + 1) fillRectA(ctx, W - 3, topY, 2, botY - topY, pal.purple, 0.55);
    }
  }
  for (let j = 0; j < vis.length; j += 1) {
    const it = vis[j]; const len = maxPct > 0 ? (it.v / maxPct) * maxBarW : 0;
    if (!(len > 0.3)) continue;
    const isPoc = it.i === pocIdx; const isProfit = it.p <= close;
    const col = isProfit ? profitCol : pal.accent;
    const barA = isProfit ? (isPoc ? 0.62 : 0.32) : (isPoc ? 0.66 : 0.36);
    fillRectA(ctx, rightEdge - len, it.y - bh * 0.5, len, bh, col, barA);
    if (isPoc) strokeSegA(ctx, rightEdge - len, it.y, rightEdge + 1, it.y, pal.warn, 0.65, [2, 2]);
  }
  const yc = priceToY(close);
  if (yc != null && yc >= 0 && yc <= H) strokeSegA(ctx, 0, yc, W - 2, yc, pal.warn, 0.58, [4, 3]);
  const ya = priceToY(chipsData.avgCost);
  if (ya != null && ya >= 0 && ya <= H) strokeSegA(ctx, 0, ya, W - 2, ya, pal.purple, 0.78, null);

  const hasRich = okNum(chipsData.p15) && okNum(chipsData.p85) && okNum(chipsData.con70);
  const availW = Math.max(0, W - (psW || 0) - 4);
  if (H >= 115 && availW >= 110 && hasRich) {
    const lines = [];
    const tag = chipsData.mode === 'vpvr' ? '区间VPVR' : (chipsData.basis === 'free_float' ? '自由CYQ' : '总流CYQ');
    const winTxt = okNum(chipsData.winner) ? ('获利 ' + (chipsData.winner * 100).toFixed(0) + '%') : '';
    const covTxt = (chipsData.mode === 'cyq' && okNum(chipsData.coverage) && chipsData.coverage < 0.85) ? (' · 覆' + Math.round(chipsData.coverage * 100) + '%') : '';
    lines.push({ left: tag + covTxt, right: winTxt, rightCol: (chipsData.winner >= 0.5 ? pal.up : pal.down), bold: true });
    lines.push({ left: '均 ' + fmtP(chipsData.avgCost), right: okNum(chipsData.pocPrice) ? ('峰 ' + fmtP(chipsData.pocPrice)) : '', leftCol: pal.purple, rightCol: pal.warn });
    lines.push({ left: '70% ' + fmtP(chipsData.p15) + '-' + fmtP(chipsData.p85), right: (chipsData.con70 * 100).toFixed(1) + '%' });
    if (H >= 158 && okNum(chipsData.p05) && okNum(chipsData.p95) && okNum(chipsData.con90)) {
      lines.push({ left: '90% ' + fmtP(chipsData.p05) + '-' + fmtP(chipsData.p95), right: (chipsData.con90 * 100).toFixed(1) + '%' });
    }
    const lh = 13; const padX = 5; const padY = 4;
    const cardH = lines.length * lh + padY * 2; const cardW = Math.min(156, Math.max(110, availW - 2));
    const cx = Math.max(2, availW - cardW); const cy = Math.max(4, H - cardH - (bottomPad || 6));
    fillRectA(ctx, cx, cy, cardW, cardH, pal.card, 0.86);
    withCanvasAlpha(ctx, 0.9, () => { ctx.strokeStyle = pal.lineSoft; ctx.lineWidth = 1; ctx.strokeRect(cx + 0.5, cy + 0.5, cardW - 1, cardH - 1); });
    ctx.save(); ctx.textBaseline = 'middle';
    for (let li = 0; li < lines.length; li += 1) {
      const ln = lines[li]; const ty = cy + padY + li * lh + lh * 0.5;
      ctx.font = (ln.bold ? '600 ' : '') + '9.5px sans-serif';
      ctx.textAlign = 'left'; ctx.fillStyle = ln.leftCol || pal.dim; ctx.fillText(ln.left, cx + padX, ty);
      if (ln.right) { ctx.textAlign = 'right'; ctx.fillStyle = ln.rightCol || pal.fg; ctx.fillText(ln.right, cx + cardW - padX, ty); }
    }
    ctx.restore();
  } else {
    drawGlassStatsCapsule(ctx, W, H, chipsData, null, pal, psW, bottomPad);
  }
}

/** 绘制日/周 CYQ 或 ETF VPVR 筹码分布（贴右缘、位于 K 线与右侧标尺文字之下；默认迁移幽灵轮廓，classic 保留原版柱状）。 */
export function drawDailyChips(canvas, chipsData, barClose, priceToY, palette, opts) {
  if (!canvas || typeof canvas.getContext !== 'function') return false;
  if (!chipsData || !Array.isArray(chipsData.priceBins) || !chipsData.priceBins.length || typeof priceToY !== 'function') {
    if (canvas.style) canvas.style.display = 'none';
    return false;
  }
  const pal = palette || readPalette();
  const o = opts || {};
  const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
  const hostW = (canvas.parentElement && canvas.parentElement.clientWidth) || canvas.clientWidth || 640;
  const hostH = (canvas.parentElement && canvas.parentElement.clientHeight) || canvas.clientHeight || 320;
  const psW = Math.max(64, Math.ceil(Number(o.priceScaleW) || 0) + 2);
  const plotW = Math.max(60, hostW - psW);
  const plotSpan = Math.min(plotW, Math.max(114, Math.min(156, Math.round(plotW * 0.18))));
  const W = Math.min(hostW, psW + plotSpan);
  const H = Math.max(40, o.paneH > 0 ? Math.min(hostH, Math.round(o.paneH)) : hostH);
  const bottomPad = o.reserveBottom ? 22 : 6;
  const pw = Math.round(W * dpr);
  const ph = Math.round(H * dpr);
  if (canvas.width !== pw) canvas.width = pw;
  if (canvas.height !== ph) canvas.height = ph;
  if (canvas.style) {
    const wStr = W + 'px';
    const hStr = H + 'px';
    if (canvas.style.right !== '0px') canvas.style.right = '0px';
    if (canvas.style.zIndex !== '0') canvas.style.zIndex = '0';
    if (canvas.style.width !== wStr) canvas.style.width = wStr;
    if (canvas.style.height !== hStr) canvas.style.height = hStr;
    if (canvas.style.display !== 'block') canvas.style.display = 'block';
  }
  const ctx = canvas.getContext('2d');
  if (!ctx) return false;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);

  const close = Number.isFinite(Number(barClose)) ? Number(barClose) : Number(chipsData.close);
  if (o.style === 'classic') {
    drawClassicDailyChips(ctx, chipsData, close, priceToY, W, H, pal, psW, bottomPad);
    return true;
  }
  const maxBarW = Math.max(16, W - 8); const rightEdge = W - 2;
  if (o.ghostChips && Array.isArray(o.ghostChips.priceBins) && o.ghostChips.priceBins.length >= 2) {
    drawContourLayer(ctx, o.ghostChips, close, priceToY, rightEdge, maxBarW, H, pal, true, psW);
  }
  drawContourLayer(ctx, chipsData, close, priceToY, rightEdge, maxBarW, H, pal, false, psW);
  drawGlassStatsCapsule(ctx, W, H, chipsData, o.ghostChips || null, pal, psW, bottomPad);
  return true;
}

/** 分时主图右侧筹码峰底层（贴右缘延伸至涨幅标尺文字之下，位于分时折线之下；classic 保留原版柱状）。 */
export function drawIntradayChipsOverlay(ctx, layout, chips, curPrice, hoverSlot, pal, opts) {
  const agg = aggregateIntradayChips(chips, hoverSlot, curPrice);
  if (!agg) return false;
  const { buckets, maxV, pocPrice, winner } = agg;
  const pr = layout.priceRect;
  const plotRightX = layout.mainRect.x + layout.mainRect.w - 1;
  const rulerW = okNum(layout.padR) ? Math.max(0, layout.padR) : 0;
  const rightX = (okNum(layout.w) && layout.w > plotRightX) ? (layout.w - 2) : plotRightX;
  const maxW = Math.min(110 + rulerW, layout.mainRect.w * 0.22 + rulerW);
  const isClassic = !!(opts && opts.style === 'classic');
  const profitCol = profitColOf(pal);

  const vis = []; const ys = [];
  for (let i = 0; i < buckets.length; i += 1) {
    const b = buckets[i]; const y = layout.priceToY(b.p);
    if (y == null || y < pr.y || y > pr.y + pr.h) continue;
    vis.push({ p: b.p, v: b.v, y }); ys.push(y);
  }
  if (!vis.length) return false;

  if (isClassic || vis.length < 2) {
    const dy = medianDy(ys);
    const bh = Math.max(1, Math.min(4, dy >= 2 ? (dy - 0.4) : Math.max(1, dy * 0.9)));
    for (let i = 0; i < vis.length; i += 1) {
      const it = vis[i]; const len = Math.max(1, (it.v / maxV) * maxW);
      const isPoc = Math.abs(it.p - pocPrice) < 1e-6;
      const isProfit = curPrice != null && it.p <= curPrice;
      const col = isProfit ? profitCol : pal.accent;
      const barA = isProfit ? (isPoc ? 0.62 : 0.32) : (isPoc ? 0.66 : 0.36);
      fillRectA(ctx, rightX - len, it.y - bh * 0.5, len, bh, col, barA);
      if (isPoc) strokeSegA(ctx, rightX - len, it.y, rightX, it.y, pal.warn, 0.65, [2, 2]);
    }
  } else {
    const { smooth, maxSm } = smooth3(vis.map((v) => v.v));
    const pts = vis.map((v, idx) => ({ x: rightX - (smooth[idx] / (maxSm || 1)) * maxW, y: v.y, p: v.p }));
    const yc = curPrice != null ? layout.priceToY(curPrice) : null;
    const clipW = Math.max(pr.w, rightX - pr.x) + 2;
    const paint = (cTop, cBot, col, rimA, fillA, useClip) => {
      ctx.save();
      if (useClip && !safeClipRect(ctx, pr.x, cTop, clipW, Math.max(0, cBot - cTop))) { ctx.restore(); return; }
      const g = hFadeGrad(ctx, rightX, rightX - maxW, col, 0.65);
      withCanvasAlpha(ctx, fillA, () => { ctx.fillStyle = g; buildContourPath(ctx, pts, rightX, true); safeFill(ctx); });
      ctx.lineWidth = 1.2;
      withCanvasAlpha(ctx, rimA, () => { ctx.strokeStyle = col; buildContourPath(ctx, pts, rightX, false); ctx.stroke(); });
      ctx.restore();
    };
    if (yc != null && typeof ctx.clip === 'function' && typeof ctx.rect === 'function') {
      paint(pr.y, Math.max(pr.y, Math.min(pr.y + pr.h, yc)), pal.accent, pal.isDark ? 0.54 : 0.48, pal.isDark ? 0.15 : 0.11, true);
      paint(Math.max(pr.y, Math.min(pr.y + pr.h, yc)), pr.y + pr.h, profitCol, pal.isDark ? 0.52 : 0.46, pal.isDark ? 0.14 : 0.10, true);
    } else {
      paint(pr.y, pr.y + pr.h, profitCol, pal.isDark ? 0.52 : 0.46, pal.isDark ? 0.14 : 0.10, false);
    }
    const pocPt = pts.reduce((a, b) => (b.x < a.x ? b : a), pts[0]);
    const yPoc = layout.priceToY(pocPrice) ?? pocPt.y;
    if (yPoc >= pr.y && yPoc <= pr.y + pr.h) {
      strokeSegA(ctx, rightX, yPoc, Math.max(pr.x, pocPt.x - 24), yPoc, pal.warn, 0.56, [2.5, 2.5]);
      safeOrb(ctx, pocPt.x, yPoc, 2.2, pal.warn, pal);
    }
  }

  if (!layout.compact && pr.h >= 120 && maxW >= 72) {
    const txt = (okNum(winner) ? ('获利 ' + Math.round(winner * 100) + '% · ') : '') + '峰 ' + fmtP(pocPrice);
    ctx.save(); ctx.font = '9.5px sans-serif';
    const tw = (ctx.measureText ? ctx.measureText(txt).width : txt.length * 6) + 12;
    const ph = 16; const px = plotRightX - tw - 2; const py = pr.y + pr.h - ph - 4;
    if (isClassic) {
      fillRectA(ctx, px, py, tw, ph, pal.card, 0.84);
      withCanvasAlpha(ctx, 0.85, () => { ctx.strokeStyle = pal.lineSoft; ctx.lineWidth = 1; ctx.strokeRect(px + 0.5, py + 0.5, tw - 1, ph - 1); });
    } else {
      withCanvasAlpha(ctx, pal.isDark ? 0.76 : 0.84, () => { ctx.fillStyle = pal.card; roundRectPath(ctx, px, py, tw, ph, 8); safeFill(ctx); });
      withCanvasAlpha(ctx, 0.62, () => { ctx.strokeStyle = pal.lineSoft; ctx.lineWidth = 1; roundRectPath(ctx, px + 0.5, py + 0.5, tw - 1, ph - 1, 8); ctx.stroke(); });
    }
    ctx.fillStyle = pal.dim; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    ctx.fillText(txt, plotRightX - 8, py + ph * 0.5 + 0.5);
    ctx.restore();
  }
  return true;
}
