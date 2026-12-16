/** K线 v2 主图指标图元绘制库（BOLL / 超级趋势 / 缠论，含 classic 与 craft）。纯 ESM，零裸色值，Node 可导入。 */
import { withCanvasAlpha } from './theme.js?v=0.9.72';
import { aCircle, aFill, aStroke, aText, clamp, drawOrb, fillQuad, makeBmPrimitive, roundRectPath, strokeLine, visibleBounds } from './candle_trend_render.js?v=0.9.72';
import { drawSmoothLineRuns } from './sub_render.js?v=0.9.72';

const makeXY = (S, ts) => [(idx) => (S.times[idx] == null ? null : ts.timeToCoordinate(S.times[idx])), (p) => S.series.priceToCoordinate(p)];
const fillRectA = (ctx, x, y, w, h, col, a) => withCanvasAlpha(ctx, a, () => { ctx.fillStyle = col; ctx.fillRect(x, y, Math.max(1, w), Math.max(1, h)); });
const strokeRectA = (ctx, x, y, w, h, col, a) => withCanvasAlpha(ctx, a, () => { ctx.strokeStyle = col; ctx.strokeRect(x, y, Math.max(1, w), Math.max(1, h)); });
const triPath = (ctx, x, y, rx, ry, up) => { const s = up ? 1 : -1; ctx.beginPath(); ctx.moveTo(x, y - s * ry); ctx.lineTo(x - rx, y + s * ry * 0.65); ctx.lineTo(x + rx, y + s * ry * 0.65); ctx.closePath(); };

export function createBollCraftPrimitive(opts) {
  const ready = (S) => (S.enabled && S.boll && S.bars?.length ? S.chart?.timeScale() : null);
  return makeBmPrimitive([
    ['normal', (ctx, S, pal, hr, vr, bm, ts) => {
      const b = S.boll, n = S.bars.length, [i0, i1] = visibleBounds(ts, n); if (i1 < i0) return;
      const aBand = pal.isDark ? 0.58 : 0.52, orb = { orbR: 1.8, bmW: bm.width, isDark: pal.isDark };
      if (Array.isArray(b.mid)) drawSmoothLineRuns(ctx, b.mid, n, i0, i1, ts, S.series, hr, vr, S.cMid || pal.dim, pal.isDark ? 0.48 : 0.42, 1.1, { dash: [Math.round(3 * hr), Math.round(3.5 * hr)] });
      if (Array.isArray(b.up)) drawSmoothLineRuns(ctx, b.up, n, i0, i1, ts, S.series, hr, vr, S.cUp || pal.cyan, aBand, 1.25, orb);
      if (Array.isArray(b.dn)) drawSmoothLineRuns(ctx, b.dn, n, i0, i1, ts, S.series, hr, vr, S.cDn || pal.cyan, aBand, 1.25, orb);
    }],
    ['bottom', (ctx, S, pal, hr, vr, _bm, ts) => {
      const b = S.boll, n = S.bars.length; if (!Array.isArray(b.up) || !Array.isArray(b.dn)) return;
      const [i0, i1] = visibleBounds(ts, n); if (i1 <= i0) return;
      const cBase = S.cUp || pal.cyan, bw = new Array(n);
      for (let i = Math.max(0, i0 - 20); i <= i1; i += 1) if (Number.isFinite(b.up[i]) && Number.isFinite(b.dn[i])) bw[i] = Math.abs(b.up[i] - b.dn[i]) / Math.max(1e-6, Math.abs(b.mid?.[i] || ((b.up[i] + b.dn[i]) * 0.5)));
      ctx.save();
      for (let i = i0; i < i1; i += 1) {
        const u0 = b.up[i], d0 = b.dn[i], u1 = b.up[i + 1], d1 = b.dn[i + 1]; if (u0 == null || d0 == null || u1 == null || d1 == null) continue;
        const x0 = ts.logicalToCoordinate(i), x1 = ts.logicalToCoordinate(i + 1), yU0 = S.series.priceToCoordinate(u0), yD0 = S.series.priceToCoordinate(d0), yU1 = S.series.priceToCoordinate(u1), yD1 = S.series.priceToCoordinate(d1);
        if (x0 == null || x1 == null || yU0 == null || yD0 == null || yU1 == null || yD1 == null) continue;
        let min20 = Infinity; for (let k = Math.max(0, i - 19); k <= i; k += 1) if (bw[k] != null && bw[k] < min20) min20 = bw[k];
        const sq = bw[i] != null && Number.isFinite(min20) && bw[i] <= min20 * 1.12;
        fillQuad(ctx, sq ? pal.warn : cBase, sq ? (pal.isDark ? 0.088 : 0.072) : (pal.isDark ? 0.055 : 0.044), x0 * hr, yU0 * vr, x1 * hr, yU1 * vr, yD1 * vr, yD0 * vr);
      }
      ctx.restore();
    }],
  ], opts, ready);
}

export function drawSupertrendMoat(ctx, S, ts, pal, hr, vr, bm) {
  if (!Array.isArray(S.segments) || !Array.isArray(S.times) || !Array.isArray(S.bars)) return;
  const moatA = (pal.isDark ? 0.16 : 0.14) * (S.alpha == null ? 1 : clamp(Number(S.alpha) || 1, 0.05, 1)), hasGrad = typeof ctx.createLinearGradient === 'function';
  ctx.save();
  S.segments.forEach((seg) => {
    const col = seg.dir === 1 ? pal.up : pal.down;
    for (let i = seg.from; i < seg.to; i += 1) {
      const v0 = seg.values[i], v1 = seg.values[i + 1], b0 = S.bars[i], b1 = S.bars[i + 1], t0 = S.times[i], t1 = S.times[i + 1];
      if (v0 == null || v1 == null || !b0 || !b1 || t0 == null || t1 == null) continue;
      const x0 = ts.timeToCoordinate(t0), x1 = ts.timeToCoordinate(t1); if (x0 == null || x1 == null || Math.max(x0, x1) * hr < -20 || Math.min(x0, x1) * hr > bm.width + 20) continue;
      const ys0 = S.series.priceToCoordinate(v0), ys1 = S.series.priceToCoordinate(v1), ym0 = S.series.priceToCoordinate((b0.open + b0.close) * 0.5), ym1 = S.series.priceToCoordinate((b1.open + b1.close) * 0.5);
      if (ys0 == null || ys1 == null || ym0 == null || ym1 == null) continue;
      let fill = col;
      if (hasGrad) { fill = ctx.createLinearGradient(0, (ys0 + ys1) * 0.5 * vr, 0, (ym0 + ym1) * 0.5 * vr); fill.addColorStop(0, col); fill.addColorStop(1, 'transparent'); }
      fillQuad(ctx, fill, hasGrad ? moatA : moatA * 0.5, x0 * hr, ys0 * vr, x1 * hr, ys1 * vr, ym1 * vr, ym0 * vr);
    }
  });
  ctx.restore();
}

export function drawSupertrendCraft(ctx, S, ts, pal, hr, vr, bm, classic = false) {
  const uA = S.alpha == null ? 1 : clamp(Number(S.alpha) || 1, 0.05, 1);
  ctx.save(); ctx.lineCap = ctx.lineJoin = 'round';
  (S.segments || []).forEach((seg, s) => {
    const col = classic ? (seg.dir === 1 ? pal.down : pal.up) : (seg.dir === 1 ? pal.up : pal.down), pts = [];
    for (let i = seg.from; i <= seg.to; i += 1) {
      const x = S.times[i] != null && seg.values[i] != null ? ts.timeToCoordinate(S.times[i]) : null, y = x != null ? S.series.priceToCoordinate(seg.values[i]) : null;
      if (y != null) pts.push({ x: x * hr, y: y * vr });
    }
    if (classic) {
      if (pts.length >= 2) aStroke(ctx, uA, col, Math.max(1, Math.round(1.5 * hr)), () => { ctx.beginPath(); ctx.moveTo(Math.round(pts[0].x), Math.round(pts[0].y)); for (let k = 1; k < pts.length; k += 1) ctx.lineTo(Math.round(pts[k].x), Math.round(pts[k].y)); });
      return;
    }
    for (let k = 0; k < pts.length - 1; k += 1) {
      const f = Math.pow(clamp(pts[k].x / Math.max(1, bm.width), 0, 1), 1.35), a = (0.48 + f * 0.44) * uA, lw = (1.3 + f * 0.85) * hr;
      if (f > 0.55) withCanvasAlpha(ctx, a * 0.16, () => { ctx.lineWidth = lw + 2.2 * hr; strokeLine(ctx, pts[k].x, pts[k].y, pts[k + 1].x, pts[k + 1].y, col); });
      withCanvasAlpha(ctx, a, () => { ctx.lineWidth = lw; strokeLine(ctx, pts[k].x, pts[k].y, pts[k + 1].x, pts[k + 1].y, col); });
    }
    if (s === S.segments.length - 1 && pts.length) drawOrb(ctx, pts[pts.length - 1].x, pts[pts.length - 1].y, 2.2 * hr, col, pal.isDark);
  });
  const r = Math.max(2, Math.round(2.6 * Math.min(hr, vr)));
  (S.dots || []).forEach((d) => {
    const t = d.time ?? S.times[d.i], x = t != null && d.price != null ? ts.timeToCoordinate(t) : null, y = x != null ? S.series.priceToCoordinate(d.price) : null; if (y == null) return;
    const cx = x * hr, cy = (d.dir === 1 ? y + 10 : y - 10) * vr, col = d.dir === 1 ? pal.up : pal.down;
    if (classic) aCircle(ctx, 1, col, Math.round(cx), Math.round(cy), r);
    else { aCircle(ctx, 0.42 * uA, col, cx, cy, 5.6 * hr, Math.max(1, 1.1 * hr)); drawOrb(ctx, cx, cy, 2.4 * hr, col, pal.isDark); }
  });
  ctx.restore();
}

export function drawChanlunBackdrop(ctx, S, ts, pal, hr, vr, _bm, slot, classic = false) {
  const [xOf, yOf] = makeXY(S, ts);
  const drawBox = (sIdx, eIdx, pHi, pLo, padX, minS, col, fillA, radFn, edgeA, edgeLw, extra, fullRect) => {
    const x0 = xOf(sIdx), x1 = xOf(eIdx), y0 = yOf(pHi), y1 = yOf(pLo); if (x0 == null || x1 == null || y0 == null || y1 == null) return;
    const bx = (Math.min(x0, x1) - padX) * hr, bw = Math.max(minS, (Math.abs(x1 - x0) + padX * 2) * hr), by = Math.min(y0, y1) * vr, bh = Math.max(minS, Math.abs(y1 - y0) * vr);
    if (classic) { fillRectA(ctx, Math.round(bx), Math.round(by), Math.round(bw), Math.round(bh), col, fillA); if (edgeA) strokeRectA(ctx, Math.round(bx) + 0.5, Math.round(by) + 0.5, Math.max(1, Math.round(bw) - 1), Math.max(1, Math.round(bh) - 1), col, edgeA); }
    else { aFill(ctx, fillA, col, () => roundRectPath(ctx, bx, by, bw, bh, radFn(bw, bh))); if (edgeA) withCanvasAlpha(ctx, edgeA, () => { ctx.lineWidth = edgeLw; strokeLine(ctx, bx, by, bx + bw, by, col); strokeLine(ctx, bx, by + bh, bx + bw, by + bh, col); }); }
    extra?.(bx, by, bw, bh, fullRect);
  };
  ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
  const hw = Math.min(clamp(Number(S.mergeWidth) || 14, 2, 30) / 2, slot * (classic ? 0.45 : 0.42));
  (S.merges || []).forEach((mg) => drawBox(mg.s, mg.e, mg.hi, mg.lo, hw, 2, mg.dir === 1 ? pal.up : pal.down, classic ? 0.14 : 0.095, () => 2 * hr));
  (S.bands || []).forEach((bd) => {
    const col = bd.dir === 1 ? pal.up : pal.down, conf = bd.confirmed !== false;
    ctx.save(); if (classic && !conf) ctx.setLineDash([Math.round(3 * hr), Math.round(3 * hr)]);
    drawBox(bd.s, bd.e, bd.vah, bd.val, 0, 1, col, classic ? (conf ? 0.055 : 0.032) : (conf ? 0.048 : 0.028), () => 3 * hr, classic ? (conf ? 0.2 : 0.14) : (conf ? 0.20 : 0.12), Math.max(1, hr), (bx, _by, bw) => {
      const py = yOf(bd.poc); if (py == null) return;
      ctx.save(); ctx.setLineDash([Math.round((classic ? 4 : 3.5) * hr), Math.round((classic ? 3 : 3.5) * hr)]);
      withCanvasAlpha(ctx, classic ? (conf ? 0.55 : 0.38) : (conf ? 0.45 : 0.28), () => strokeLine(ctx, bx, py * vr, bx + bw, py * vr, col)); ctx.restore();
    });
    ctx.restore();
  });
  (S.boxes || []).forEach((b, idx, arr) => {
    const isLast = idx === arr.length - 1, col = b.kind === 'seg' ? pal.chanBox : pal.down;
    drawBox(b.s, b.e, b.zg, b.zd, 0, 2, col, classic ? 0.07 : (isLast ? (pal.isDark ? 0.105 : 0.082) : (pal.isDark ? 0.044 : 0.036)), (bw, bh) => Math.min(4 * hr, bw * 0.15, bh * 0.25), classic ? 0.55 : (isLast ? 0.68 : 0.28), (isLast ? 1.4 : 1.0) * hr, (bx, by, bw, bh) => {
      if (classic || !isLast || bw < 48 * hr) return;
      ctx.font = Math.max(8, Math.round(8.5 * Math.min(hr, vr))) + 'px sans-serif'; ctx.textAlign = 'right';
      ctx.textBaseline = 'bottom'; aText(ctx, 0.76, col, 'ZG', bx + bw - 3 * hr, by - 2 * vr);
      ctx.textBaseline = 'top'; aText(ctx, 0.76, col, 'ZD', bx + bw - 3 * hr, by + bh + 2 * vr);
    });
  });
  ctx.restore();
}

export function drawChanlunCraft(ctx, S, ts, pal, hr, vr, bm, slot, classic = false) {
  if (classic) drawChanlunBackdrop(ctx, S, ts, pal, hr, vr, bm, slot, true);
  const [xOf, yOf] = makeXY(S, ts);
  ctx.save(); ctx.lineCap = ctx.lineJoin = 'round';
  const drawChain = (list, col, isSeg) => {
    const n = list.length; let lastEnd = null; if (!isSeg) ctx.lineWidth = Math.max(1, Math.round((classic ? 1.2 : 1) * hr));
    list.forEach((u, idx) => {
      const x0 = xOf(u.startIdx), x1 = xOf(u.endIdx), y0 = yOf(u.startPrice), y1 = yOf(u.endPrice); if (x0 == null || x1 == null || y0 == null || y1 == null) return;
      const pend = u.confirmed === false || u.tentative === true, isRecent = idx >= n - 2;
      if (isSeg) ctx.lineWidth = (classic ? 2 : (isRecent ? 2.0 : 1.45)) * hr;
      ctx.setLineDash(pend ? [Math.round((isSeg || classic ? 4 : 3) * hr), Math.round(3 * hr)] : []);
      const a = classic ? (pend ? 0.72 : 1) : (isSeg ? (pend ? 0.62 : (isRecent ? 0.90 : 0.46)) : (pend ? 0.42 : (0.26 + (n > 1 ? idx / (n - 1) : 1) * 0.34)));
      withCanvasAlpha(ctx, a, () => strokeLine(ctx, x0 * hr, y0 * vr, x1 * hr, y1 * vr, col));
      if (!classic && !isSeg) aCircle(ctx, 0.44, col, x1 * hr, y1 * vr, 1.6 * hr);
      lastEnd = { x: x1 * hr, y: y1 * vr };
    });
    ctx.setLineDash([]); if (!classic && isSeg && lastEnd) drawOrb(ctx, lastEnd.x, lastEnd.y, 2.2 * hr, col, pal.isDark);
  };
  if (S.showPens !== false && S.pens?.length) drawChain(S.pens, pal.chanPen, false);
  if (S.showSegs !== false && S.segs?.length) drawChain(S.segs, pal.chanSeg, true);
  const fr = classic ? clamp(slot * 0.34, 2.4, 5) : clamp(slot * 0.24, 1.8, 3.2) * hr;
  (S.fractals || []).forEach((fc) => {
    const fx = xOf(fc.i), fy = yOf(fc.price); if (fx == null || fy == null) return;
    const isTop = fc.kind === 'top', col = isTop ? pal.up : pal.down;
    if (classic) aFill(ctx, fc.confirmed ? 1 : 0.45, col, () => triPath(ctx, fx * hr, (isTop ? fy - fr * 1.2 : fy + fr * 1.2) * vr, fr * hr, fr * vr, !isTop));
    else aCircle(ctx, fc.confirmed ? 0.72 : 0.34, col, fx * hr, (isTop ? fy - 4.5 : fy + 4.5) * vr, fr);
  });
  [S.bspSeg, S.bspPen].forEach((list) => {
    if (!list?.length) return;
    ctx.font = `${classic ? 'bold' : '600'} ${Math.max(8, Math.round(9 * Math.min(hr, vr)))}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    list.forEach((ev) => {
      const ex = xOf(ev.i), ey = yOf(ev.price); if (ex == null || ey == null) return;
      const isBuy = ev.side === 'buy', col = isBuy ? pal.up : pal.down, pend = ev.confirmed === false, txt = ev.kind + (ev.left ? '左' : '右') + (pend ? '?' : ''), cx = ex * hr, py = ey * vr;
      if (classic) {
        const br = clamp(slot * 0.3, 2.4, 4.5), cy = (isBuy ? ey + br * 1.8 : ey - br * 1.8) * vr;
        withCanvasAlpha(ctx, pend ? 0.92 : 1, () => {
          ctx.fillStyle = ctx.strokeStyle = col; ctx.lineWidth = Math.max(1, Math.round(hr * 1.1));
          triPath(ctx, cx, cy, br * hr, br * vr, isBuy); if (pend) ctx.stroke(); else ctx.fill();
          const tw = (ctx.measureText ? ctx.measureText(txt).width : txt.length * 7 * hr) + 6 * hr, th = 11 * vr, ty = (isBuy ? ey + br * 2.4 : ey - br * 2.4 - 11) * vr;
          fillRectA(ctx, Math.round(cx - tw / 2), Math.round(ty), Math.round(tw), Math.round(th), pal.card2, 0.92);
          if (pend) { ctx.save(); ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(2 * hr))]); strokeRectA(ctx, Math.round(cx - tw / 2) + 0.5, Math.round(ty) + 0.5, Math.max(1, Math.round(tw) - 1), Math.max(1, Math.round(th) - 1), col, 1); ctx.restore(); }
          ctx.fillStyle = col; ctx.fillText(txt, Math.round(cx), Math.round(ty + th * 0.55));
        });
      } else {
        const tw = (ctx.measureText ? ctx.measureText(txt).width : txt.length * 6.5 * hr) + 10 * hr, th = 14 * vr, ty = isBuy ? (py + 9 * vr) : (py - 9 * vr - th);
        const pill = () => roundRectPath(ctx, cx - tw * 0.5, ty, tw, th, th * 0.5);
        withCanvasAlpha(ctx, 0.45, () => { ctx.lineWidth = Math.max(1, hr); strokeLine(ctx, cx, py, cx, isBuy ? ty : (ty + th), col); });
        aFill(ctx, 0.58, pal.card2, pill); aFill(ctx, pal.isDark ? 0.22 : 0.14, col, pill);
        ctx.save(); if (pend) ctx.setLineDash([Math.round(2.5 * hr), Math.round(2 * hr)]); aStroke(ctx, pend ? 0.56 : 0.68, col, Math.max(1, hr), pill); ctx.restore();
        aText(ctx, pend ? 0.88 : 0.96, col, txt, cx, ty + th * 0.52);
      }
    });
  });
  ctx.restore();
}
