/**
 * K线 v2 主图高质感指标图元库（BOLL 琉璃呼吸通道 / 超级趋势光轨护城河 / 缠论建筑蓝图层级）。
 * 纯 ESM，零裸色值，零 createRadialGradient，Node 可导入。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { drawOrb } from './candle_trend_render.js?v=0.9.72';
import { drawSmoothLineRuns } from './sub_render.js?v=0.9.72';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const getPal = (S) => (S && S.palette) || readPalette(S && S.doc);
const quadTo = (ctx, cx, cy, x, y) => { if (typeof ctx.quadraticCurveTo === 'function') ctx.quadraticCurveTo(cx, cy, x, y); else ctx.lineTo(x, y); };

function visibleBounds(ts, n) {
  if (!n) return [0, -1];
  const r = typeof ts.getVisibleLogicalRange === 'function' ? ts.getVisibleLogicalRange() : null;
  return (!r || !Number.isFinite(r.from) || !Number.isFinite(r.to)) ? [0, n - 1] : [clamp(Math.floor(r.from) - 3, 0, n - 1), clamp(Math.ceil(r.to) + 3, 0, n - 1)];
}

function roundRectPath(ctx, x, y, w, h, r) {
  const rad = Math.min(Math.max(0, r), w * 0.5, h * 0.5);
  ctx.beginPath();
  if (rad <= 0.4) { ctx.rect(x, y, w, h); return; }
  ctx.moveTo(x + rad, y); ctx.lineTo(x + w - rad, y); quadTo(ctx, x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad); quadTo(ctx, x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h); quadTo(ctx, x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad); quadTo(ctx, x, y, x + rad, y); ctx.closePath();
}

function strokeLine(ctx, x1, y1, x2, y2, col) {
  ctx.strokeStyle = col; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
}

// ================================================================ 1. BOLL 琉璃呼吸通道

export function createBollCraftPrimitive(opts) {
  const S = Object.assign({ chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: false }, opts || {});
  const drawBottom = (target) => {
    const ts = S.chart && S.chart.timeScale(); const b = S.boll; const n = Array.isArray(S.bars) ? S.bars.length : 0;
    if (!S.enabled || !ts || !b || !n || !Array.isArray(b.up) || !Array.isArray(b.dn)) return;
    const pal = getPal(S); const [i0, i1] = visibleBounds(ts, n); if (i1 <= i0) return;
    const cBase = S.cUp || pal.cyan; const sqFrom = Math.max(0, i0 - 20);
    const bw = new Array(n);
    for (let i = sqFrom; i <= i1; i += 1) {
      const u = b.up[i]; const d = b.dn[i]; const m = b.mid ? b.mid[i] : null;
      if (u != null && d != null && Number.isFinite(u) && Number.isFinite(d)) bw[i] = Math.abs(u - d) / Math.max(1e-6, Math.abs(m || ((u + d) * 0.5)));
    }
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      ctx.save();
      for (let i = i0; i < i1; i += 1) {
        const u0 = b.up[i]; const d0 = b.dn[i]; const u1 = b.up[i + 1]; const d1 = b.dn[i + 1];
        if (u0 == null || d0 == null || u1 == null || d1 == null) continue;
        const x0 = ts.logicalToCoordinate(i); const x1 = ts.logicalToCoordinate(i + 1);
        const yU0 = S.series.priceToCoordinate(u0); const yD0 = S.series.priceToCoordinate(d0);
        const yU1 = S.series.priceToCoordinate(u1); const yD1 = S.series.priceToCoordinate(d1);
        if (x0 == null || x1 == null || yU0 == null || yD0 == null || yU1 == null || yD1 == null) continue;
        let min20 = Infinity;
        for (let k = Math.max(0, i - 19); k <= i; k += 1) if (bw[k] != null && bw[k] < min20) min20 = bw[k];
        const sq = bw[i] != null && Number.isFinite(min20) && bw[i] <= min20 * 1.12;
        const col = sq ? pal.warn : cBase;
        const alpha = sq ? (pal.isDark ? 0.088 : 0.072) : (pal.isDark ? 0.055 : 0.044);
        withCanvasAlpha(ctx, alpha, () => {
          ctx.fillStyle = col; ctx.beginPath();
          ctx.moveTo(x0 * hr, yU0 * vr); ctx.lineTo(x1 * hr, yU1 * vr);
          ctx.lineTo(x1 * hr, yD1 * vr); ctx.lineTo(x0 * hr, yD0 * vr); ctx.closePath(); ctx.fill();
        });
      }
      ctx.restore();
    });
  };
  const drawNormal = (target) => {
    const ts = S.chart && S.chart.timeScale(); const b = S.boll; const n = Array.isArray(S.bars) ? S.bars.length : 0;
    if (!S.enabled || !ts || !b || !n) return;
    const pal = getPal(S); const [i0, i1] = visibleBounds(ts, n); if (i1 < i0) return;
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
      const aBand = pal.isDark ? 0.58 : 0.52; const aMid = pal.isDark ? 0.48 : 0.42;
      if (Array.isArray(b.mid)) drawSmoothLineRuns(ctx, b.mid, n, i0, i1, ts, S.series, hr, vr, S.cMid || pal.dim, aMid, 1.1, { dash: [Math.round(3 * hr), Math.round(3.5 * hr)] });
      if (Array.isArray(b.up)) drawSmoothLineRuns(ctx, b.up, n, i0, i1, ts, S.series, hr, vr, S.cUp || pal.cyan, aBand, 1.25, { orbR: 1.8, bmW: bm.width, isDark: pal.isDark });
      if (Array.isArray(b.dn)) drawSmoothLineRuns(ctx, b.dn, n, i0, i1, ts, S.series, hr, vr, S.cDn || pal.cyan, aBand, 1.25, { orbR: 1.8, bmW: bm.width, isDark: pal.isDark });
    });
  };
  const normalView = { zOrder: () => 'normal', renderer: () => ({ draw: drawNormal }) };
  const bottomView = { zOrder: () => 'bottom', renderer: () => ({ draw: drawBottom }) };
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews() { return [normalView, bottomView]; },
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* 忽略 */ } } },
    setPalette(pal) { S.palette = pal || null; if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* 忽略 */ } } },
    getState() { return S; },
  };
}

// ================================================================ 2. 超级趋势：光轨护城河

export function drawSupertrendMoat(ctx, S, ts, pal, hr, vr, bm) {
  if (!Array.isArray(S.segments) || !Array.isArray(S.times) || !Array.isArray(S.bars)) return;
  const uA = S.alpha == null ? 1 : clamp(Number(S.alpha) || 1, 0.05, 1);
  const moatA = (pal.isDark ? 0.16 : 0.14) * uA;
  const hasGrad = typeof ctx.createLinearGradient === 'function';
  ctx.save();
  for (let s = 0; s < S.segments.length; s += 1) {
    const seg = S.segments[s]; const col = seg.dir === 1 ? pal.up : pal.down;
    for (let i = seg.from; i < seg.to; i += 1) {
      const v0 = seg.values[i]; const v1 = seg.values[i + 1];
      const b0 = S.bars[i]; const b1 = S.bars[i + 1]; const t0 = S.times[i]; const t1 = S.times[i + 1];
      if (v0 == null || v1 == null || !b0 || !b1 || t0 == null || t1 == null) continue;
      const x0 = ts.timeToCoordinate(t0); const x1 = ts.timeToCoordinate(t1);
      if (x0 == null || x1 == null || Math.max(x0, x1) * hr < -20 || Math.min(x0, x1) * hr > bm.width + 20) continue;
      const ys0 = S.series.priceToCoordinate(v0); const ys1 = S.series.priceToCoordinate(v1);
      const ym0 = S.series.priceToCoordinate((b0.open + b0.close) * 0.5);
      const ym1 = S.series.priceToCoordinate((b1.open + b1.close) * 0.5);
      if (ys0 == null || ys1 == null || ym0 == null || ym1 == null) continue;
      const px0 = x0 * hr; const px1 = x1 * hr;
      const pyS0 = ys0 * vr; const pyS1 = ys1 * vr; const pyM0 = ym0 * vr; const pyM1 = ym1 * vr;
      let fill = col;
      if (hasGrad) {
        const g = ctx.createLinearGradient(0, (pyS0 + pyS1) * 0.5, 0, (pyM0 + pyM1) * 0.5);
        g.addColorStop(0, col); g.addColorStop(1, 'transparent'); fill = g;
      }
      withCanvasAlpha(ctx, hasGrad ? moatA : moatA * 0.5, () => {
        ctx.fillStyle = fill; ctx.beginPath();
        ctx.moveTo(px0, pyS0); ctx.lineTo(px1, pyS1); ctx.lineTo(px1, pyM1); ctx.lineTo(px0, pyM0); ctx.closePath(); ctx.fill();
      });
    }
  }
  ctx.restore();
}

export function drawSupertrendCraft(ctx, S, ts, pal, hr, vr, bm) {
  const uA = S.alpha == null ? 1 : clamp(Number(S.alpha) || 1, 0.05, 1);
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  if (Array.isArray(S.segments)) {
    const lastSeg = S.segments.length - 1;
    for (let s = 0; s < S.segments.length; s += 1) {
      const seg = S.segments[s]; const col = seg.dir === 1 ? pal.up : pal.down;
      const pts = [];
      for (let i = seg.from; i <= seg.to; i += 1) {
        const v = seg.values[i]; const t = S.times[i];
        if (v == null || t == null) continue;
        const x = ts.timeToCoordinate(t); const y = S.series.priceToCoordinate(v);
        if (x != null && y != null) pts.push({ x: x * hr, y: y * vr });
      }
      for (let k = 0; k < pts.length - 1; k += 1) {
        const f = Math.pow(clamp(pts[k].x / Math.max(1, bm.width), 0, 1), 1.35);
        const a = (0.48 + f * 0.44) * uA; const lw = (1.3 + f * 0.85) * hr;
        if (f > 0.55) withCanvasAlpha(ctx, a * 0.16, () => { ctx.lineWidth = lw + 2.2 * hr; strokeLine(ctx, pts[k].x, pts[k].y, pts[k + 1].x, pts[k + 1].y, col); });
        withCanvasAlpha(ctx, a, () => { ctx.lineWidth = lw; strokeLine(ctx, pts[k].x, pts[k].y, pts[k + 1].x, pts[k + 1].y, col); });
      }
      if (s === lastSeg && pts.length) drawOrb(ctx, pts[pts.length - 1].x, pts[pts.length - 1].y, 2.2 * hr, col, pal.isDark);
    }
  }
  if (Array.isArray(S.dots)) {
    for (let i = 0; i < S.dots.length; i += 1) {
      const d = S.dots[i]; const t = d.time != null ? d.time : S.times[d.i];
      if (t == null || d.price == null) continue;
      const x = ts.timeToCoordinate(t); const y = S.series.priceToCoordinate(d.price);
      if (x == null || y == null) continue;
      const cx = x * hr; const cy = (d.dir === 1 ? y + 10 : y - 10) * vr;
      const col = d.dir === 1 ? pal.up : pal.down;
      withCanvasAlpha(ctx, 0.42 * uA, () => {
        ctx.strokeStyle = col; ctx.lineWidth = Math.max(1, 1.1 * hr);
        ctx.beginPath(); ctx.arc(cx, cy, 5.6 * hr, 0, Math.PI * 2); ctx.stroke();
      });
      drawOrb(ctx, cx, cy, 2.4 * hr, col, pal.isDark);
    }
  }
  ctx.restore();
}

// ================================================================ 3. 缠论：建筑蓝图层级

export function drawChanlunBackdrop(ctx, S, ts, pal, hr, vr, bm, slot) {
  const xOf = (idx) => { const t = S.times[idx]; return t == null ? null : ts.timeToCoordinate(t); };
  const yOf = (p) => S.series.priceToCoordinate(p);
  const has = (a) => Array.isArray(a) && a.length > 0;
  ctx.save();
  if (has(S.merges)) {
    const hw = Math.min(Math.max(2, Math.min(30, Number(S.mergeWidth) || 14)) / 2, slot * 0.42);
    S.merges.forEach((mg) => {
      const x0 = xOf(mg.s); const x1 = xOf(mg.e); const yh = yOf(mg.hi); const yl = yOf(mg.lo);
      if (x0 == null || x1 == null || yh == null || yl == null) return;
      const bx = (Math.min(x0, x1) - hw) * hr; const bw = Math.max(2, (Math.abs(x1 - x0) + hw * 2) * hr);
      const by = Math.min(yh, yl) * vr; const bh = Math.max(2, Math.abs(yl - yh) * vr);
      withCanvasAlpha(ctx, 0.095, () => { ctx.fillStyle = mg.dir === 1 ? pal.up : pal.down; roundRectPath(ctx, bx, by, bw, bh, 2 * hr); ctx.fill(); });
    });
  }
  if (has(S.bands)) {
    S.bands.forEach((bd) => {
      const x0 = xOf(bd.s); const x1 = xOf(bd.e); const yT = yOf(bd.vah); const yB = yOf(bd.val);
      if (x0 == null || x1 == null || yT == null || yB == null) return;
      const col = bd.dir === 1 ? pal.up : pal.down; const conf = bd.confirmed !== false;
      const bx = Math.min(x0, x1) * hr; const bw = Math.max(1, Math.abs(x1 - x0) * hr);
      const by = Math.min(yT, yB) * vr; const bh = Math.max(1, Math.abs(yB - yT) * vr);
      withCanvasAlpha(ctx, conf ? 0.048 : 0.028, () => { ctx.fillStyle = col; roundRectPath(ctx, bx, by, bw, bh, 3 * hr); ctx.fill(); });
      ctx.lineWidth = Math.max(1, hr);
      withCanvasAlpha(ctx, conf ? 0.20 : 0.12, () => { strokeLine(ctx, bx, by, bx + bw, by, col); strokeLine(ctx, bx, by + bh, bx + bw, by + bh, col); });
      const py = yOf(bd.poc);
      if (py != null) {
        ctx.save(); ctx.setLineDash([Math.round(3.5 * hr), Math.round(3.5 * hr)]);
        withCanvasAlpha(ctx, conf ? 0.45 : 0.28, () => strokeLine(ctx, bx, py * vr, bx + bw, py * vr, col));
        ctx.restore();
      }
    });
  }
  if (has(S.boxes)) {
    const lastBox = S.boxes.length - 1;
    S.boxes.forEach((b, idx) => {
      const x0 = xOf(b.s); const x1 = xOf(b.e); const yT = yOf(b.zg); const yB = yOf(b.zd);
      if (x0 == null || x1 == null || yT == null || yB == null) return;
      const isLast = idx === lastBox; const col = b.kind === 'seg' ? pal.chanBox : pal.down;
      const bx = Math.min(x0, x1) * hr; const bw = Math.max(2, Math.abs(x1 - x0) * hr);
      const by = Math.min(yT, yB) * vr; const bh = Math.max(2, Math.abs(yB - yT) * vr);
      const fillA = isLast ? (pal.isDark ? 0.105 : 0.082) : (pal.isDark ? 0.044 : 0.036);
      withCanvasAlpha(ctx, fillA, () => { ctx.fillStyle = col; roundRectPath(ctx, bx, by, bw, bh, Math.min(4 * hr, bw * 0.15, bh * 0.25)); ctx.fill(); });
      ctx.lineWidth = (isLast ? 1.4 : 1.0) * hr;
      withCanvasAlpha(ctx, isLast ? 0.68 : 0.28, () => { strokeLine(ctx, bx, by, bx + bw, by, col); strokeLine(ctx, bx, by + bh, bx + bw, by + bh, col); });
      if (isLast && bw >= 48 * hr) {
        ctx.font = Math.max(8, Math.round(8.5 * Math.min(hr, vr))) + 'px sans-serif';
        ctx.textAlign = 'right'; ctx.textBaseline = 'bottom';
        withCanvasAlpha(ctx, 0.76, () => { ctx.fillStyle = col; ctx.fillText('ZG', bx + bw - 3 * hr, by - 2 * vr); });
        ctx.textBaseline = 'top';
        withCanvasAlpha(ctx, 0.76, () => { ctx.fillStyle = col; ctx.fillText('ZD', bx + bw - 3 * hr, by + bh + 2 * vr); });
      }
    });
  }
  ctx.restore();
}

export function drawChanlunCraft(ctx, S, ts, pal, hr, vr, bm, slot) {
  const xOf = (idx) => { const t = S.times[idx]; return t == null ? null : ts.timeToCoordinate(t); };
  const yOf = (p) => S.series.priceToCoordinate(p);
  const has = (a) => Array.isArray(a) && a.length > 0;
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  if (S.showPens !== false && has(S.pens)) {
    const n = S.pens.length; ctx.lineWidth = Math.max(1, 1.0 * hr);
    S.pens.forEach((u, idx) => {
      const x0 = xOf(u.startIdx); const x1 = xOf(u.endIdx); const y0 = yOf(u.startPrice); const y1 = yOf(u.endPrice);
      if (x0 == null || x1 == null || y0 == null || y1 == null) return;
      const pend = u.confirmed === false || u.tentative === true;
      const age = n > 1 ? idx / (n - 1) : 1;
      ctx.setLineDash(pend ? [Math.round(3 * hr), Math.round(3 * hr)] : []);
      withCanvasAlpha(ctx, pend ? 0.42 : (0.26 + age * 0.34), () => strokeLine(ctx, x0 * hr, y0 * vr, x1 * hr, y1 * vr, pal.chanPen));
      withCanvasAlpha(ctx, 0.44, () => { ctx.fillStyle = pal.chanPen; ctx.beginPath(); ctx.arc(x1 * hr, y1 * vr, 1.6 * hr, 0, Math.PI * 2); ctx.fill(); });
    });
    ctx.setLineDash([]);
  }
  if (S.showSegs !== false && has(S.segs)) {
    const n = S.segs.length; let lastEnd = null;
    S.segs.forEach((u, idx) => {
      const x0 = xOf(u.startIdx); const x1 = xOf(u.endIdx); const y0 = yOf(u.startPrice); const y1 = yOf(u.endPrice);
      if (x0 == null || x1 == null || y0 == null || y1 == null) return;
      const pend = u.confirmed === false || u.tentative === true; const isRecent = idx >= n - 2;
      ctx.lineWidth = (isRecent ? 2.0 : 1.45) * hr;
      ctx.setLineDash(pend ? [Math.round(4 * hr), Math.round(3 * hr)] : []);
      withCanvasAlpha(ctx, pend ? 0.62 : (isRecent ? 0.90 : 0.46), () => strokeLine(ctx, x0 * hr, y0 * vr, x1 * hr, y1 * vr, pal.chanSeg));
      lastEnd = { x: x1 * hr, y: y1 * vr };
    });
    ctx.setLineDash([]);
    if (lastEnd) drawOrb(ctx, lastEnd.x, lastEnd.y, 2.2 * hr, pal.chanSeg, pal.isDark);
  }
  if (has(S.fractals)) {
    const fr = clamp(slot * 0.24, 1.8, 3.2) * hr;
    S.fractals.forEach((fc) => {
      const fx = xOf(fc.i); const fy = yOf(fc.price); if (fx == null || fy == null) return;
      const isTop = fc.kind === 'top'; const cy = (isTop ? fy - 4.5 : fy + 4.5) * vr;
      withCanvasAlpha(ctx, fc.confirmed ? 0.72 : 0.34, () => {
        ctx.fillStyle = isTop ? pal.up : pal.down;
        ctx.beginPath(); ctx.arc(fx * hr, cy, fr, 0, Math.PI * 2); ctx.fill();
      });
    });
  }
  const drawBsp = (list) => {
    if (!has(list)) return;
    ctx.font = '600 ' + Math.max(8, Math.round(9 * Math.min(hr, vr))) + 'px sans-serif';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    list.forEach((ev) => {
      const ex = xOf(ev.i); const ey = yOf(ev.price); if (ex == null || ey == null) return;
      const isBuy = ev.side === 'buy'; const col = isBuy ? pal.up : pal.down; const pend = ev.confirmed === false;
      const txt = ev.kind + (ev.left ? '左' : '右') + (pend ? '?' : '');
      const tw = (ctx.measureText ? ctx.measureText(txt).width : txt.length * 6.5 * hr) + 10 * hr;
      const th = 14 * vr; const cx = ex * hr; const py = ey * vr;
      const ty = isBuy ? (py + 9 * vr) : (py - 9 * vr - th); const stemEnd = isBuy ? ty : (ty + th);
      ctx.lineWidth = Math.max(1, hr);
      withCanvasAlpha(ctx, 0.45, () => strokeLine(ctx, cx, py, cx, stemEnd, col));
      withCanvasAlpha(ctx, 0.58, () => { ctx.fillStyle = pal.card2; roundRectPath(ctx, cx - tw * 0.5, ty, tw, th, th * 0.5); ctx.fill(); });
      withCanvasAlpha(ctx, pal.isDark ? 0.22 : 0.14, () => { ctx.fillStyle = col; roundRectPath(ctx, cx - tw * 0.5, ty, tw, th, th * 0.5); ctx.fill(); });
      ctx.save(); if (pend) ctx.setLineDash([Math.round(2.5 * hr), Math.round(2 * hr)]);
      withCanvasAlpha(ctx, pend ? 0.56 : 0.68, () => { ctx.strokeStyle = col; ctx.lineWidth = Math.max(1, hr); roundRectPath(ctx, cx - tw * 0.5, ty, tw, th, th * 0.5); ctx.stroke(); });
      ctx.restore();
      withCanvasAlpha(ctx, pend ? 0.88 : 0.96, () => { ctx.fillStyle = col; ctx.fillText(txt, cx, ty + th * 0.52); });
    });
  };
  drawBsp(S.bspSeg); drawBsp(S.bspPen); ctx.restore();
}
