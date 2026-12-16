/**
 * K线 v2 主图高质感蜡烛与均线图元（纯 ESM，零裸色值，Node 可导入）。
 */
import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { drawMaGalaxyRiver, drawStarfieldBackdrop, readKlineThemeCaps } from './galaxy_river.js?v=0.9.72';

export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
export const getPal = (S) => S?.palette || readPalette(S?.doc);
export const quadTo = (ctx, cx, cy, x, y) => {
  if (typeof ctx.quadraticCurveTo === 'function') ctx.quadraticCurveTo(cx, cy, x, y);
  else ctx.lineTo(x, y);
};
export const aFill = (ctx, a, col, pathFn) => withCanvasAlpha(ctx, a, () => { ctx.fillStyle = col; pathFn(); ctx.fill?.(); });
export const aStroke = (ctx, a, col, lw, pathFn) => withCanvasAlpha(ctx, a, () => { ctx.strokeStyle = col; if (lw != null) ctx.lineWidth = lw; pathFn(); ctx.stroke(); });
export const aCircle = (ctx, a, col, x, y, r, strokeLw) => withCanvasAlpha(ctx, a, () => {
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
  if (strokeLw != null) { ctx.strokeStyle = col; ctx.lineWidth = strokeLw; ctx.stroke(); } else { ctx.fillStyle = col; ctx.fill(); }
});
export const aText = (ctx, a, col, txt, x, y) => withCanvasAlpha(ctx, a, () => { ctx.fillStyle = col; ctx.fillText(txt, x, y); });
export const strokeLine = (ctx, x1, y1, x2, y2, col) => { ctx.strokeStyle = col; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); };
export const barSpacing = (ts) => { const a = ts.logicalToCoordinate(0), b = ts.logicalToCoordinate(1); return (a == null || b == null) ? 6 : Math.max(1, Math.abs(b - a)); };
export function visibleBounds(ts, n) {
  if (!n) return [0, -1];
  const r = ts.getVisibleLogicalRange?.();
  return (!r || !Number.isFinite(r.from) || !Number.isFinite(r.to)) ? [0, n - 1] : [clamp(Math.floor(r.from) - 3, 0, n - 1), clamp(Math.ceil(r.to) + 3, 0, n - 1)];
}
export function roundRectPath(ctx, x, y, w, h, r) {
  const rad = Math.min(Math.max(0, r), w * 0.5, h * 0.5);
  ctx.beginPath();
  if (rad <= 0.4) {
    if (typeof ctx.rect === 'function') ctx.rect(x, y, w, h);
    else { ctx.moveTo(x, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + h); ctx.lineTo(x, y + h); ctx.closePath?.(); }
    return;
  }
  ctx.moveTo(x + rad, y); ctx.lineTo(x + w - rad, y); quadTo(ctx, x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad); quadTo(ctx, x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h); quadTo(ctx, x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad); quadTo(ctx, x, y, x + rad, y); ctx.closePath?.();
}
export function fillVGrad(ctx, pathFn, yTop, yBot, col, topA, botA) {
  const lo = Math.min(topA, botA), diff = Math.abs(topA - botA);
  if (lo > 0.005) aFill(ctx, lo, col, pathFn);
  if (diff <= 0.01) return;
  if (typeof ctx.createLinearGradient === 'function') {
    const g = ctx.createLinearGradient(0, topA >= botA ? yTop : yBot, 0, topA >= botA ? yBot : yTop);
    g.addColorStop(0, col); g.addColorStop(1, 'transparent'); aFill(ctx, diff, g, pathFn);
  } else aFill(ctx, diff * 0.5, col, pathFn);
}
export const drawOrb = (ctx, x, y, r, col, isDark) => [[r * 3.0, isDark ? 0.14 : 0.12], [r * 1.85, isDark ? 0.28 : 0.24], [r, 0.94]].forEach(([rad, a]) => aCircle(ctx, a, col, x, y, rad));
export function collectRuns(values, n, i0, i1, ts, series, hr, vr) {
  const runs = []; let cur = [];
  for (let i = i0; i <= i1 && i < n; i += 1) {
    const v = values?.[i], x = Number.isFinite(v) ? ts.logicalToCoordinate(i) : null, y = x != null ? series.priceToCoordinate(v) : null;
    if (y != null) cur.push({ i, x: x * hr, y: y * vr, v });
    else if (cur.length) { runs.push(cur); cur = []; }
  }
  if (cur.length) runs.push(cur);
  return runs;
}
export function subCurve(ctx, run, k) {
  const m = run.length, p = run[k];
  const x0 = k === 0 ? run[0].x : (run[k - 1].x + p.x) * 0.5, y0 = k === 0 ? run[0].y : (run[k - 1].y + p.y) * 0.5;
  const x1 = k === m - 2 ? run[m - 1].x : (p.x + run[k + 1].x) * 0.5, y1 = k === m - 2 ? run[m - 1].y : (p.y + run[k + 1].y) * 0.5;
  ctx.beginPath(); ctx.moveTo(x0, y0);
  if (m === 2) ctx.lineTo(run[1].x, run[1].y);
  else if (k === 0) ctx.lineTo(x1, y1);
  else quadTo(ctx, p.x, p.y, x1, y1);
}
export function makePrimitive(viewsFactory, initOpts, extra) {
  const S = Object.assign({ chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: false, style: 'glass' }, initOpts || {});
  const views = viewsFactory(S), req = () => { if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } };
  const api = {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews: () => views, getState: () => S,
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); req(); },
    setPhase(p) { S.phase = Number(p) || 0; req(); },
    setPalette(pal) { S.palette = pal || null; req(); },
  };
  return extra ? Object.assign(api, extra(S, req)) : api;
}

export function strokeSmoothDepthRun(ctx, run, col, bmW, cfg) {
  if (!run.length) return;
  const last = run[run.length - 1], exp = cfg.exp || 1.55;
  if (run.length >= 2) {
    ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    for (let k = 0; k <= run.length - 2; k += 1) {
      const f = Math.pow(clamp(run[k].x / Math.max(1, bmW), 0, 1), exp);
      const a = cfg.minA + f * (cfg.maxA - cfg.minA), lw = (cfg.minW + f * (cfg.maxW - cfg.minW)) * cfg.hr;
      if (cfg.halo && f > (cfg.haloT ?? 0.52)) aStroke(ctx, a * (cfg.haloA ?? 0.15), col, lw + (cfg.haloW ?? 2.5) * cfg.hr, () => subCurve(ctx, run, k));
      aStroke(ctx, a, col, lw, () => subCurve(ctx, run, k));
    }
    if (run.length >= 3 && cfg.tail !== false) {
      const pPrev = run[run.length - 2], f = Math.pow(clamp(last.x / Math.max(1, bmW), 0, 1), exp);
      aStroke(ctx, cfg.minA + f * (cfg.maxA - cfg.minA), col, (cfg.minW + f * (cfg.maxW - cfg.minW)) * cfg.hr, () => {
        ctx.beginPath(); ctx.moveTo((pPrev.x + last.x) * 0.5, (pPrev.y + last.y) * 0.5); ctx.lineTo(last.x, last.y);
      });
    }
    ctx.restore();
  }
  if (cfg.orbR > 0 && last.x <= bmW + 8) drawOrb(ctx, last.x, last.y, cfg.orbR, col, cfg.isDark);
}

const slopePctAt = (values, idx) => { const cur = values[idx], prev = values[Math.max(0, idx - 3)]; return (cur == null || prev == null || !(Math.abs(prev) > 0.0001)) ? 0 : ((cur - prev) / Math.abs(prev)) * 100; };

function strokeSlopeRun(ctx, run, values, pal, bmW, lwPx, baseA, hr, orbR) {
  if (!run.length) return;
  if (run.length >= 2) {
    ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.lineWidth = lwPx * hr;
    for (let k = 0; k < run.length - 1; k += 1) {
      const s = slopePctAt(values, run[k].i), mag = clamp(Math.abs(s) / 0.55, 0, 1);
      const dFocus = 0.74 + 0.26 * Math.pow(clamp(run[k].x / Math.max(1, bmW), 0, 1), 1.3), flatA = baseA * dFocus * (1 - mag * 0.85);
      if (flatA > 0.02) aStroke(ctx, flatA, pal.dim, null, () => subCurve(ctx, run, k));
      if (mag > 0.05) aStroke(ctx, baseA * dFocus * mag, s >= 0 ? pal.up : pal.down, null, () => subCurve(ctx, run, k));
    }
    ctx.restore();
  }
  const last = run[run.length - 1], sLast = slopePctAt(values, last.i);
  if (orbR > 0 && last.x <= bmW + 8) drawOrb(ctx, last.x, last.y, orbR, sLast >= 0.08 ? pal.up : (sLast <= -0.08 ? pal.down : pal.dim), pal.isDark);
}

const readyMain = (S) => S.chart && S.series && S.enabled && S.style !== 'classic' && S.bars?.length && S.chart.timeScale();

export function createStyledCandlesPrimitive(opts) {
  return makePrimitive((S) => [{
    zOrder: () => 'normal',
    renderer: () => ({
      draw(target) {
        const ts = readyMain(S); if (!ts) return;
        const bars = S.bars, pal = getPal(S), [i0, i1] = visibleBounds(ts, bars.length);
        const avgOf = (a, b) => { let s = 0, c = 0; for (let i = a; i <= b; i += 1) if (bars[i]?.amount > 0) { s += bars[i].amount; c += 1; } return c ? s / c : 0; };
        const avgAmt = avgOf(i0, i1) || avgOf(0, bars.length - 1);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          const bw = Math.max(2, Math.round(barSpacing(ts) * hr * 0.66)), rad = bw >= 4.5 * hr ? Math.min(2.2 * hr, bw * 0.34) : 0.9 * hr, isVol = S.style === 'vol';
          ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
          let lastRight = null, lastCy = null, lastCol = null;
          for (let i = i0; i <= i1; i += 1) {
            const b = bars[i], x = b ? ts.logicalToCoordinate(i) : null; if (x == null) continue;
            const bx = x * hr; if (bx < -bw || bx > bm.width + bw) continue;
            const yO = S.series.priceToCoordinate(b.open), yC = S.series.priceToCoordinate(b.close), yH = S.series.priceToCoordinate(b.high), yL = S.series.priceToCoordinate(b.low);
            if (yO == null || yC == null || yH == null || yL == null) continue;
            const topY = Math.min(yO, yC) * vr, botY = Math.max(yO, yC) * vr, bh = Math.max(1.4 * vr, botY - topY);
            const yh = yH * vr, yl = yL * vr, left = bx - bw * 0.5, up = b.close >= b.open, col = up ? pal.up : pal.down;
            const pathFn = () => roundRectPath(ctx, left, topY, bw, bh, rad);
            const wicks = (a) => withCanvasAlpha(ctx, a, () => { if (yh < topY) strokeLine(ctx, bx, yh, bx, topY, col); if (yl > botY) strokeLine(ctx, bx, botY, bx, yl, col); });
            if (isVol) {
              const relV = avgAmt > 0 && b.amount > 0 ? clamp(b.amount / avgAmt, 0.35, 2.6) : 1, iv = clamp((relV - 0.45) / 1.4, 0, 1);
              wicks(0.48 + iv * 0.42);
              if (relV >= 1.25) aFill(ctx, 0.18 * iv, col, () => roundRectPath(ctx, left - 1.5 * hr, topY - 1.5 * vr, bw + 3 * hr, bh + 3 * vr, rad + hr));
              aFill(ctx, up ? (0.22 + iv * 0.72) : (0.34 + iv * 0.62), col, pathFn);
              aStroke(ctx, 0.64 + iv * 0.34, col, null, pathFn);
            } else {
              wicks(pal.isDark ? 0.64 : 0.62);
              fillVGrad(ctx, pathFn, topY, botY, col, up ? (pal.isDark ? 0.38 : 0.36) : 0.86, up ? 0.12 : (pal.isDark ? 0.54 : 0.56));
              aStroke(ctx, up ? 0.94 : 0.88, col, null, pathFn);
              if (up && bh >= 4.5 * vr) withCanvasAlpha(ctx, 0.56, () => strokeLine(ctx, left + hr, topY + 0.8 * vr, left + bw - hr, topY + 0.8 * vr, col));
            }
            lastRight = left + bw; lastCy = yC * vr; lastCol = col;
          }
          if (lastRight != null && lastCy != null && lastRight < bm.width) {
            ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(3 * hr))]);
            withCanvasAlpha(ctx, 0.34, () => strokeLine(ctx, lastRight, lastCy, bm.width, lastCy, lastCol));
          }
          ctx.restore();
        });
      },
    }),
  }], opts);
}

export function createTrendLinesPrimitive(opts) {
  return makePrimitive((S) => [
    {
      zOrder: () => 'bottom',
      renderer: () => ({
        draw(target) {
          const ts = readyMain(S); if (!ts) return;
          const bars = S.bars, pal = getPal(S), caps = S.galaxyCaps || readKlineThemeCaps(S.doc), [i0, i1] = visibleBounds(ts, bars.length);
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            if (caps.canvasBg === 'starfield') drawStarfieldBackdrop(ctx, bm, pal, hr, vr, S.phase || 0);
            if (caps.cloud === 'galaxy') { drawMaGalaxyRiver(ctx, S, ts, pal, hr, vr, bm, i0, i1, S.phase || 0); return; }
            if (S.style !== 'glass' || !S.showYellow || !S.showWhite || !Array.isArray(S.yellow) || !Array.isArray(S.white)) return;
            ctx.save();
            for (let i = i0; i < i1 && i < bars.length - 1; i += 1) {
              const y0 = S.yellow[i], w0 = S.white[i], y1 = S.yellow[i + 1], w1 = S.white[i + 1];
              if (![y0, w0, y1, w1].every(Number.isFinite)) continue;
              const x0 = ts.logicalToCoordinate(i), x1 = ts.logicalToCoordinate(i + 1); if (x0 == null || x1 == null) continue;
              const bx0 = x0 * hr, bx1 = x1 * hr;
              if ((bx0 < -40 && bx1 < -40) || (bx0 > bm.width + 40 && bx1 > bm.width + 40)) continue;
              const pY0 = S.series.priceToCoordinate(y0), pW0 = S.series.priceToCoordinate(w0), pY1 = S.series.priceToCoordinate(y1), pW1 = S.series.priceToCoordinate(w1);
              if (pY0 == null || pW0 == null || pY1 == null || pW1 == null) continue;
              const fx = Math.pow(clamp(((bx0 + bx1) * 0.5) / Math.max(1, bm.width), 0, 1), 1.25);
              aFill(ctx, (pal.isDark ? 0.045 : 0.036) + fx * (pal.isDark ? 0.075 : 0.056), (w0 + w1) >= (y0 + y1) ? pal.up : pal.down, () => {
                ctx.beginPath(); ctx.moveTo(bx0, pW0 * vr); ctx.lineTo(bx1, pW1 * vr); ctx.lineTo(bx1, pY1 * vr); ctx.lineTo(bx0, pY0 * vr); ctx.closePath();
              });
            }
            ctx.restore();
          });
        },
      }),
    },
    {
      zOrder: () => 'normal',
      renderer: () => ({
        draw(target) {
          const ts = readyMain(S); if (!ts) return;
          const bars = S.bars, pal = getPal(S), [i0, i1] = visibleBounds(ts, bars.length);
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            const drawYW = (vals, isY) => collectRuns(vals, bars.length, i0, i1, ts, S.series, hr, vr).forEach((run, r, arr) => {
              const isLast = r === arr.length - 1;
              if (S.style === 'vol') strokeSlopeRun(ctx, run, vals, pal, bm.width, isY ? 1.9 : 1.35, isY ? 0.90 : 0.76, hr, isLast ? (isY ? 2.1 : 1.9) * hr : 0);
              else strokeSmoothDepthRun(ctx, run, isY ? pal.line1 : pal.white, bm.width, {
                minA: isY ? 0.34 : 0.28, maxA: isY ? 0.90 : 0.80, minW: isY ? 0.95 : 0.9, maxW: isY ? 1.85 : 1.55,
                hr, halo: true, orbR: isLast ? (isY ? 2.2 : 2.0) * hr : 0, isDark: pal.isDark,
              });
            });
            if (S.showYellow && Array.isArray(S.yellow)) drawYW(S.yellow, true);
            if (S.showWhite && Array.isArray(S.white)) drawYW(S.white, false);
            (S.maLines || []).forEach((ml) => {
              if (!Array.isArray(ml?.values)) return;
              const maxW = Math.max(1.3, (Number(ml.width) || 1) * 1.15);
              collectRuns(ml.values, bars.length, i0, i1, ts, S.series, hr, vr).forEach((run, r, arr) => strokeSmoothDepthRun(ctx, run, ml.color || pal.accent, bm.width, {
                minA: 0.32, maxA: 0.84, minW: 0.9, maxW, hr, halo: false, orbR: r === arr.length - 1 ? 1.7 * hr : 0, isDark: pal.isDark,
              }));
            });
          });
        },
      }),
    },
  ], opts);
}
