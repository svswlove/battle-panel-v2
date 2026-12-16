/**
 * K线 v2 主图高质感指标图元库（BOLL / 超级趋势 / 缠论）。纯 ESM，零裸色值，Node 可导入。
 */
import { withCanvasAlpha } from './theme.js?v=0.9.72';
import {
  aCircle, aFill, aStroke, aText, clamp, drawOrb, getPal, makePrimitive, roundRectPath, strokeLine, visibleBounds,
} from './candle_trend_render.js?v=0.9.72';
import { drawSmoothLineRuns } from './sub_render.js?v=0.9.72';

const fillQuad = (ctx, col, a, x0, y0a, x1, y1a, y1b, y0b) => aFill(ctx, a, col, () => {
  ctx.beginPath(); ctx.moveTo(x0, y0a); ctx.lineTo(x1, y1a); ctx.lineTo(x1, y1b); ctx.lineTo(x0, y0b); ctx.closePath();
});
const makeXY = (S, ts) => [(idx) => (S.times[idx] == null ? null : ts.timeToCoordinate(S.times[idx])), (p) => S.series.priceToCoordinate(p)];

export function createBollCraftPrimitive(opts) {
  const ready = (S) => S.enabled && S.boll && S.bars?.length && S.chart?.timeScale();
  return makePrimitive((S) => [
    {
      zOrder: () => 'normal',
      renderer: () => ({
        draw(target) {
          const ts = ready(S); if (!ts) return;
          const b = S.boll, n = S.bars.length, pal = getPal(S), [i0, i1] = visibleBounds(ts, n); if (i1 < i0) return;
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            const aBand = pal.isDark ? 0.58 : 0.52, orb = { orbR: 1.8, bmW: bm.width, isDark: pal.isDark };
            if (Array.isArray(b.mid)) drawSmoothLineRuns(ctx, b.mid, n, i0, i1, ts, S.series, hr, vr, S.cMid || pal.dim, pal.isDark ? 0.48 : 0.42, 1.1, { dash: [Math.round(3 * hr), Math.round(3.5 * hr)] });
            if (Array.isArray(b.up)) drawSmoothLineRuns(ctx, b.up, n, i0, i1, ts, S.series, hr, vr, S.cUp || pal.cyan, aBand, 1.25, orb);
            if (Array.isArray(b.dn)) drawSmoothLineRuns(ctx, b.dn, n, i0, i1, ts, S.series, hr, vr, S.cDn || pal.cyan, aBand, 1.25, orb);
          });
        },
      }),
    },
    {
      zOrder: () => 'bottom',
      renderer: () => ({
        draw(target) {
          const ts = ready(S); if (!ts) return;
          const b = S.boll, n = S.bars.length; if (!Array.isArray(b.up) || !Array.isArray(b.dn)) return;
          const pal = getPal(S), [i0, i1] = visibleBounds(ts, n); if (i1 <= i0) return;
          const cBase = S.cUp || pal.cyan, bw = new Array(n);
          for (let i = Math.max(0, i0 - 20); i <= i1; i += 1) {
            if (Number.isFinite(b.up[i]) && Number.isFinite(b.dn[i])) bw[i] = Math.abs(b.up[i] - b.dn[i]) / Math.max(1e-6, Math.abs(b.mid?.[i] || ((b.up[i] + b.dn[i]) * 0.5)));
          }
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
            ctx.save();
            for (let i = i0; i < i1; i += 1) {
              const u0 = b.up[i], d0 = b.dn[i], u1 = b.up[i + 1], d1 = b.dn[i + 1];
              if (u0 == null || d0 == null || u1 == null || d1 == null) continue;
              const x0 = ts.logicalToCoordinate(i), x1 = ts.logicalToCoordinate(i + 1);
              const yU0 = S.series.priceToCoordinate(u0), yD0 = S.series.priceToCoordinate(d0), yU1 = S.series.priceToCoordinate(u1), yD1 = S.series.priceToCoordinate(d1);
              if (x0 == null || x1 == null || yU0 == null || yD0 == null || yU1 == null || yD1 == null) continue;
              let min20 = Infinity; for (let k = Math.max(0, i - 19); k <= i; k += 1) if (bw[k] != null && bw[k] < min20) min20 = bw[k];
              const sq = bw[i] != null && Number.isFinite(min20) && bw[i] <= min20 * 1.12;
              fillQuad(ctx, sq ? pal.warn : cBase, sq ? (pal.isDark ? 0.088 : 0.072) : (pal.isDark ? 0.055 : 0.044), x0 * hr, yU0 * vr, x1 * hr, yU1 * vr, yD1 * vr, yD0 * vr);
            }
            ctx.restore();
          });
        },
      }),
    },
  ], opts);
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
      const x0 = ts.timeToCoordinate(t0), x1 = ts.timeToCoordinate(t1);
      if (x0 == null || x1 == null || Math.max(x0, x1) * hr < -20 || Math.min(x0, x1) * hr > bm.width + 20) continue;
      const ys0 = S.series.priceToCoordinate(v0), ys1 = S.series.priceToCoordinate(v1), ym0 = S.series.priceToCoordinate((b0.open + b0.close) * 0.5), ym1 = S.series.priceToCoordinate((b1.open + b1.close) * 0.5);
      if (ys0 == null || ys1 == null || ym0 == null || ym1 == null) continue;
      let fill = col;
      if (hasGrad) { fill = ctx.createLinearGradient(0, (ys0 + ys1) * 0.5 * vr, 0, (ym0 + ym1) * 0.5 * vr); fill.addColorStop(0, col); fill.addColorStop(1, 'transparent'); }
      fillQuad(ctx, fill, hasGrad ? moatA : moatA * 0.5, x0 * hr, ys0 * vr, x1 * hr, ys1 * vr, ym1 * vr, ym0 * vr);
    }
  });
  ctx.restore();
}

export function drawSupertrendCraft(ctx, S, ts, pal, hr, vr, bm) {
  const uA = S.alpha == null ? 1 : clamp(Number(S.alpha) || 1, 0.05, 1);
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  (S.segments || []).forEach((seg, s) => {
    const col = seg.dir === 1 ? pal.up : pal.down, pts = [];
    for (let i = seg.from; i <= seg.to; i += 1) {
      const x = S.times[i] != null && seg.values[i] != null ? ts.timeToCoordinate(S.times[i]) : null;
      const y = x != null ? S.series.priceToCoordinate(seg.values[i]) : null;
      if (y != null) pts.push({ x: x * hr, y: y * vr });
    }
    for (let k = 0; k < pts.length - 1; k += 1) {
      const f = Math.pow(clamp(pts[k].x / Math.max(1, bm.width), 0, 1), 1.35), a = (0.48 + f * 0.44) * uA, lw = (1.3 + f * 0.85) * hr;
      if (f > 0.55) withCanvasAlpha(ctx, a * 0.16, () => { ctx.lineWidth = lw + 2.2 * hr; strokeLine(ctx, pts[k].x, pts[k].y, pts[k + 1].x, pts[k + 1].y, col); });
      withCanvasAlpha(ctx, a, () => { ctx.lineWidth = lw; strokeLine(ctx, pts[k].x, pts[k].y, pts[k + 1].x, pts[k + 1].y, col); });
    }
    if (s === S.segments.length - 1 && pts.length) drawOrb(ctx, pts[pts.length - 1].x, pts[pts.length - 1].y, 2.2 * hr, col, pal.isDark);
  });
  (S.dots || []).forEach((d) => {
    const t = d.time ?? S.times[d.i], x = t != null && d.price != null ? ts.timeToCoordinate(t) : null, y = x != null ? S.series.priceToCoordinate(d.price) : null;
    if (y == null) return;
    const cx = x * hr, cy = (d.dir === 1 ? y + 10 : y - 10) * vr, col = d.dir === 1 ? pal.up : pal.down;
    aCircle(ctx, 0.42 * uA, col, cx, cy, 5.6 * hr, Math.max(1, 1.1 * hr));
    drawOrb(ctx, cx, cy, 2.4 * hr, col, pal.isDark);
  });
  ctx.restore();
}

export function drawChanlunBackdrop(ctx, S, ts, pal, hr, vr, bm, slot) {
  const [xOf, yOf] = makeXY(S, ts);
  const drawBox = (sIdx, eIdx, pHi, pLo, padX, minS, col, fillA, radFn, edgeA, edgeLw, extra) => {
    const x0 = xOf(sIdx), x1 = xOf(eIdx), y0 = yOf(pHi), y1 = yOf(pLo);
    if (x0 == null || x1 == null || y0 == null || y1 == null) return;
    const bx = (Math.min(x0, x1) - padX) * hr, bw = Math.max(minS, (Math.abs(x1 - x0) + padX * 2) * hr), by = Math.min(y0, y1) * vr, bh = Math.max(minS, Math.abs(y1 - y0) * vr);
    aFill(ctx, fillA, col, () => roundRectPath(ctx, bx, by, bw, bh, radFn(bw, bh)));
    if (edgeA) withCanvasAlpha(ctx, edgeA, () => { ctx.lineWidth = edgeLw; strokeLine(ctx, bx, by, bx + bw, by, col); strokeLine(ctx, bx, by + bh, bx + bw, by + bh, col); });
    extra?.(bx, by, bw, bh);
  };
  ctx.save();
  const hw = Math.min(Math.max(2, Math.min(30, Number(S.mergeWidth) || 14)) / 2, slot * 0.42);
  (S.merges || []).forEach((mg) => drawBox(mg.s, mg.e, mg.hi, mg.lo, hw, 2, mg.dir === 1 ? pal.up : pal.down, 0.095, () => 2 * hr));
  (S.bands || []).forEach((bd) => {
    const col = bd.dir === 1 ? pal.up : pal.down, conf = bd.confirmed !== false;
    drawBox(bd.s, bd.e, bd.vah, bd.val, 0, 1, col, conf ? 0.048 : 0.028, () => 3 * hr, conf ? 0.20 : 0.12, Math.max(1, hr), (bx, _by, bw) => {
      const py = yOf(bd.poc); if (py == null) return;
      ctx.save(); ctx.setLineDash([Math.round(3.5 * hr), Math.round(3.5 * hr)]);
      withCanvasAlpha(ctx, conf ? 0.45 : 0.28, () => strokeLine(ctx, bx, py * vr, bx + bw, py * vr, col));
      ctx.restore();
    });
  });
  (S.boxes || []).forEach((b, idx, arr) => {
    const isLast = idx === arr.length - 1, col = b.kind === 'seg' ? pal.chanBox : pal.down;
    drawBox(b.s, b.e, b.zg, b.zd, 0, 2, col, isLast ? (pal.isDark ? 0.105 : 0.082) : (pal.isDark ? 0.044 : 0.036), (bw, bh) => Math.min(4 * hr, bw * 0.15, bh * 0.25), isLast ? 0.68 : 0.28, (isLast ? 1.4 : 1.0) * hr, (bx, by, bw, bh) => {
      if (!isLast || bw < 48 * hr) return;
      ctx.font = Math.max(8, Math.round(8.5 * Math.min(hr, vr))) + 'px sans-serif'; ctx.textAlign = 'right';
      ctx.textBaseline = 'bottom'; aText(ctx, 0.76, col, 'ZG', bx + bw - 3 * hr, by - 2 * vr);
      ctx.textBaseline = 'top'; aText(ctx, 0.76, col, 'ZD', bx + bw - 3 * hr, by + bh + 2 * vr);
    });
  });
  ctx.restore();
}

export function drawChanlunCraft(ctx, S, ts, pal, hr, vr, bm, slot) {
  const [xOf, yOf] = makeXY(S, ts);
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  const drawChain = (list, col, isSeg) => {
    const n = list.length; let lastEnd = null;
    if (!isSeg) ctx.lineWidth = Math.max(1, hr);
    list.forEach((u, idx) => {
      const x0 = xOf(u.startIdx), x1 = xOf(u.endIdx), y0 = yOf(u.startPrice), y1 = yOf(u.endPrice);
      if (x0 == null || x1 == null || y0 == null || y1 == null) return;
      const pend = u.confirmed === false || u.tentative === true, isRecent = idx >= n - 2;
      if (isSeg) ctx.lineWidth = (isRecent ? 2.0 : 1.45) * hr;
      ctx.setLineDash(pend ? [Math.round((isSeg ? 4 : 3) * hr), Math.round(3 * hr)] : []);
      withCanvasAlpha(ctx, isSeg ? (pend ? 0.62 : (isRecent ? 0.90 : 0.46)) : (pend ? 0.42 : (0.26 + (n > 1 ? idx / (n - 1) : 1) * 0.34)), () => strokeLine(ctx, x0 * hr, y0 * vr, x1 * hr, y1 * vr, col));
      if (!isSeg) aCircle(ctx, 0.44, col, x1 * hr, y1 * vr, 1.6 * hr);
      lastEnd = { x: x1 * hr, y: y1 * vr };
    });
    ctx.setLineDash([]);
    if (isSeg && lastEnd) drawOrb(ctx, lastEnd.x, lastEnd.y, 2.2 * hr, col, pal.isDark);
  };
  if (S.showPens !== false && S.pens?.length) drawChain(S.pens, pal.chanPen, false);
  if (S.showSegs !== false && S.segs?.length) drawChain(S.segs, pal.chanSeg, true);
  const fr = clamp(slot * 0.24, 1.8, 3.2) * hr;
  (S.fractals || []).forEach((fc) => {
    const fx = xOf(fc.i), fy = yOf(fc.price); if (fx == null || fy == null) return;
    const isTop = fc.kind === 'top';
    aCircle(ctx, fc.confirmed ? 0.72 : 0.34, isTop ? pal.up : pal.down, fx * hr, (isTop ? fy - 4.5 : fy + 4.5) * vr, fr);
  });
  [S.bspSeg, S.bspPen].forEach((list) => {
    if (!list?.length) return;
    ctx.font = '600 ' + Math.max(8, Math.round(9 * Math.min(hr, vr))) + 'px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    list.forEach((ev) => {
      const ex = xOf(ev.i), ey = yOf(ev.price); if (ex == null || ey == null) return;
      const isBuy = ev.side === 'buy', col = isBuy ? pal.up : pal.down, pend = ev.confirmed === false;
      const txt = ev.kind + (ev.left ? '左' : '右') + (pend ? '?' : '');
      const tw = (ctx.measureText ? ctx.measureText(txt).width : txt.length * 6.5 * hr) + 10 * hr, th = 14 * vr, cx = ex * hr, py = ey * vr;
      const ty = isBuy ? (py + 9 * vr) : (py - 9 * vr - th), pill = () => roundRectPath(ctx, cx - tw * 0.5, ty, tw, th, th * 0.5);
      withCanvasAlpha(ctx, 0.45, () => { ctx.lineWidth = Math.max(1, hr); strokeLine(ctx, cx, py, cx, isBuy ? ty : (ty + th), col); });
      aFill(ctx, 0.58, pal.card2, pill); aFill(ctx, pal.isDark ? 0.22 : 0.14, col, pill);
      ctx.save(); if (pend) ctx.setLineDash([Math.round(2.5 * hr), Math.round(2 * hr)]);
      aStroke(ctx, pend ? 0.56 : 0.68, col, Math.max(1, hr), pill); ctx.restore();
      aText(ctx, pend ? 0.88 : 0.96, col, txt, cx, ty + th * 0.52);
    });
  });
  ctx.restore();
}
