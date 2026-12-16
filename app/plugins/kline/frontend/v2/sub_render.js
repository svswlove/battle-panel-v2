/**
 * K线 v2 副图高质感图元与通用渐变胶囊绘制库（纯 ESM，零裸色值，Node 可导入）。
 */
import { withCanvasAlpha } from './theme.js?v=0.9.72';
import {
  aCircle, aFill, aStroke, barSpacing, clamp, collectRuns, drawOrb, fillVGrad, getPal, makePrimitive, quadTo, roundRectPath, strokeLine, strokeSmoothDepthRun, visibleBounds,
} from './candle_trend_render.js?v=0.9.72';
import { isNeedleSignal } from './indicators_calc.js?v=0.9.72';

export function capBarPath(ctx, x, y, w, h, r, dirUp) {
  const rad = Math.min(r, w * 0.5, h);
  ctx.beginPath();
  if (rad <= 0.4) {
    if (typeof ctx.rect === 'function') ctx.rect(x, y, w, h);
    else { ctx.moveTo(x, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + h); ctx.lineTo(x, y + h); ctx.closePath(); }
    return;
  }
  if (dirUp) {
    ctx.moveTo(x, y + h); ctx.lineTo(x, y + rad); quadTo(ctx, x, y, x + rad, y);
    ctx.lineTo(x + w - rad, y); quadTo(ctx, x + w, y, x + w, y + rad); ctx.lineTo(x + w, y + h);
  } else {
    ctx.moveTo(x, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + h - rad);
    quadTo(ctx, x + w, y + h, x + w - rad, y + h); ctx.lineTo(x + rad, y + h); quadTo(ctx, x, y + h, x, y + h - rad);
  }
  ctx.closePath();
}

export function fillCapGrad(ctx, x, y, w, h, r, dirUp, col, hiA, loA) {
  const hh = Math.max(1, h), ww = Math.max(1, w);
  fillVGrad(ctx, () => capBarPath(ctx, x, y, ww, hh, r, dirUp), y, y + hh, col, dirUp ? hiA : loA, dirUp ? loA : hiA);
}

function strokeInsetCap(ctx, x, y, w, h, r, style, lw, alpha) {
  const ins = lw * 0.5, prevLw = ctx.lineWidth;
  aStroke(ctx, alpha, style, lw, () => capBarPath(ctx, x + ins, y + ins, w - lw, Math.max(1, h - lw), Math.max(0, r - ins), true));
  ctx.lineWidth = prevLw;
}

export function drawHollowCapBar(ctx, x, y, w, h, r, color, lw, fillTopA, fillBotA, strokeA) {
  if (!(w > 0) || !(h > 0)) return;
  if (w < Math.max(2.5, lw * 2.5)) { fillCapGrad(ctx, x, y, w, h, r, true, color, Math.max(fillTopA, 0.72), Math.max(fillBotA, 0.24)); return; }
  fillCapGrad(ctx, x, y, w, h, r, true, color, fillTopA, fillBotA);
  strokeInsetCap(ctx, x, y, w, h, r, color, lw, strokeA);
}

export function drawDualCapBar(ctx, x, y, w, h, r, topCol, botCol, lw, fillA, strokeA) {
  if (!(w > 0) || !(h > 0)) return;
  const hasG = typeof ctx.createLinearGradient === 'function', cap = () => capBarPath(ctx, x, y, w, h, r, true);
  let g = botCol;
  if (hasG) { g = ctx.createLinearGradient(0, y, 0, y + h); g.addColorStop(0, topCol); g.addColorStop(0.30, topCol); g.addColorStop(0.70, botCol); g.addColorStop(1, botCol); }
  aFill(ctx, fillA, g, cap);
  if (hasG) { const hi = ctx.createLinearGradient(0, y, 0, y + h); hi.addColorStop(0, topCol); hi.addColorStop(0.55, 'transparent'); aFill(ctx, 0.22, hi, cap); }
  if (w > lw) strokeInsetCap(ctx, x, y, w, h, r, g, lw, strokeA);
}

export function drawSmoothLineRuns(ctx, values, n, i0, i1, ts, series, hr, vr, col, alpha, lwPx, opts) {
  const o = opts || {}, runs = collectRuns(values, n, i0, i1, ts, series, hr, vr);
  if (!runs.length) return;
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  if (o.dash?.length) ctx.setLineDash(o.dash);
  runs.forEach((run, r) => {
    const isLast = r === runs.length - 1, orbR = isLast && o.orbR > 0 ? o.orbR * hr : 0;
    if (o.depth && o.bmW > 0) {
      strokeSmoothDepthRun(ctx, run, col, o.bmW, {
        minA: o.minA ?? alpha * 0.42, maxA: alpha, minW: lwPx, maxW: o.maxW ?? lwPx * 1.45,
        hr, halo: o.halo, haloT: 0.55, haloA: 0.14, haloW: 2.2, exp: 1.45, tail: false, orbR, isDark: o.isDark !== false,
      });
    } else {
      if (run.length >= 2) {
        aStroke(ctx, alpha, col, Math.max(1, lwPx * hr), () => {
          ctx.beginPath(); ctx.moveTo(run[0].x, run[0].y);
          for (let k = 1; k < run.length - 1; k += 1) quadTo(ctx, run[k].x, run[k].y, (run[k].x + run[k + 1].x) * 0.5, (run[k].y + run[k + 1].y) * 0.5);
          ctx.lineTo(run[run.length - 1].x, run[run.length - 1].y);
        });
      }
      const last = run[run.length - 1];
      if (orbR > 0 && (!o.bmW || last.x <= o.bmW + 8)) drawOrb(ctx, last.x, last.y, orbR, col, o.isDark !== false);
    }
  });
  ctx.restore();
}

function drawDashRule(ctx, y, w, hr, col, alpha) {
  ctx.save(); ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(4 * hr))]);
  withCanvasAlpha(ctx, alpha, () => strokeLine(ctx, 0, Math.round(y) + 0.5, w, Math.round(y) + 0.5, col));
  ctx.restore();
}

export function createSmoothLinesPrimitive(opts) {
  return makePrimitive((S) => [{
    zOrder: () => 'normal',
    renderer: () => ({
      draw(target) {
        const ts = S.chart?.timeScale(), n = Number(S.count) || (Array.isArray(S.bars) ? S.bars.length : 0);
        if (!ts || !S.series || !S.enabled || !S.lines?.length || !n) return;
        const pal = getPal(S), [i0, i1] = visibleBounds(ts, n);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          ctx.save();
          if (S.bands?.length === 2) {
            const yHi = S.series.priceToCoordinate(S.bands[1]), yLo = S.series.priceToCoordinate(S.bands[0]), yMid = S.series.priceToCoordinate((S.bands[0] + S.bands[1]) * 0.5);
            if (yHi != null && yHi * vr > 0) withCanvasAlpha(ctx, 0.055, () => { ctx.fillStyle = pal.up; ctx.fillRect(0, 0, bm.width, yHi * vr); });
            if (yLo != null && yLo * vr < bm.height) withCanvasAlpha(ctx, 0.055, () => { ctx.fillStyle = pal.down; ctx.fillRect(0, yLo * vr, bm.width, bm.height - yLo * vr); });
            if (yMid != null) drawDashRule(ctx, yMid * vr, bm.width, hr, pal.grid, 0.55);
          }
          S.lines.forEach((ln) => Array.isArray(ln?.values) && drawSmoothLineRuns(ctx, ln.values, n, i0, i1, ts, S.series, hr, vr, ln.color || pal.accent, ln.alpha ?? 0.68, ln.width || 1.2, {
            orbR: ln.orb ? 1.5 : 0, bmW: bm.width, isDark: pal.isDark,
          }));
          ctx.restore();
        });
      },
    }),
  }], opts);
}

function fillVFeather(ctx, pathFn, yTop, yBot, col, coreA) {
  if (!(coreA > 0.004) || !(yBot > yTop + 0.4)) return;
  if (typeof ctx.createLinearGradient === 'function') {
    const g = ctx.createLinearGradient(0, yTop, 0, yBot);
    g.addColorStop(0, 'transparent'); g.addColorStop(0.12, col); g.addColorStop(0.88, col); g.addColorStop(1, 'transparent');
    aFill(ctx, coreA, g, pathFn);
  } else aFill(ctx, coreA * 0.65, col, pathFn);
}

export function createKdjCraftPrimitive(opts) {
  const ready = (S) => S.chart && S.series && S.enabled && S.kdj && S.bars?.length && S.chart.timeScale();
  return makePrimitive((S) => [
    {
      zOrder: () => 'bottom',
      renderer: () => ({
        draw(target) {
          const ts = ready(S); if (!ts) return;
          const pal = getPal(S), [i0, i1] = visibleBounds(ts, S.bars.length), sh = S.kdj.stochShort || [], lg = S.kdj.stochLong || [];
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            const yAt = (v, fb) => { const p = S.series.priceToCoordinate(v); return p == null ? fb : p * vr; };
            const y50 = yAt(50, bm.height * 0.5), pw = Math.max(2.5, Math.round(barSpacing(ts) * hr * 0.56)), rad = pw * 0.5, dk = pal.isDark;
            ctx.save(); drawDashRule(ctx, y50, bm.width, hr, pal.grid, 0.55);
            for (let i = i0; i <= i1; i += 1) {
              const l = lg[i], s = sh[i]; if (!Number.isFinite(l) || !Number.isFinite(s) || Math.abs(l - s) < 3) continue;
              const x = ts.logicalToCoordinate(i); if (x == null) continue;
              const bx = x * hr; if (bx < -pw || bx > bm.width + pw) continue;
              const diff = l - s, yL = yAt(l, y50), yS = yAt(s, y50), yTop = Math.min(yL, yS), yBot = Math.max(yL, yS);
              const bh = Math.max(2 * vr, yBot - yTop), st = clamp(Math.abs(diff) / 70, 0.22, 1);
              const [col, coreA] = diff >= 55 ? [pal.up, (dk ? 0.24 : 0.20) + st * (dk ? 0.22 : 0.20)]
                : (diff >= 0 ? [pal.warn, (dk ? 0.14 : 0.12) + st * (dk ? 0.16 : 0.14)] : [pal.down, (dk ? 0.09 : 0.07) + st * (dk ? 0.10 : 0.09)]);
              fillVFeather(ctx, () => roundRectPath(ctx, bx - rad, yTop, pw, bh, rad), yTop, yBot, col, coreA);
              if (diff >= 55) { const ar = Math.max(1.3, 1.4 * hr); aCircle(ctx, 0.62, pal.warn, bx, yL, ar); aCircle(ctx, 0.68, pal.up, bx, yS, ar); }
              if (isNeedleSignal(s, l)) {
                withCanvasAlpha(ctx, 0.78, () => { ctx.lineWidth = Math.max(1.5, 1.6 * hr); strokeLine(ctx, bx, yL, bx, yS, pal.up); });
                drawOrb(ctx, bx, yS, 2.4 * hr, pal.up, dk);
              }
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
          const ts = ready(S); if (!ts) return;
          const pal = getPal(S), n = S.bars.length, [i0, i1] = visibleBounds(ts, n);
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            drawSmoothLineRuns(ctx, S.kdj.k, n, i0, i1, ts, S.series, hr, vr, pal.white, pal.isDark ? 0.78 : 0.74, 1.2, { bmW: bm.width });
            drawSmoothLineRuns(ctx, S.kdj.d, n, i0, i1, ts, S.series, hr, vr, pal.warn, pal.isDark ? 0.74 : 0.70, 1.2, { bmW: bm.width });
            drawSmoothLineRuns(ctx, S.kdj.j, n, i0, i1, ts, S.series, hr, vr, pal.signalMain, 0.94, 1.25, {
              depth: true, minA: 0.55, maxW: 1.85, halo: true, orbR: 1.9, bmW: bm.width, isDark: pal.isDark,
            });
          });
        },
      }),
    },
  ], opts);
}

export function createBrickCraftPrimitive(opts) {
  return makePrimitive((S) => [{
    zOrder: () => 'normal',
    renderer: () => ({
      draw(target) {
        const ts = S.chart?.timeScale(); if (!ts || !S.series || !S.enabled || !S.candles?.length) return;
        const pal = getPal(S), [i0, i1] = visibleBounds(ts, S.candles.length);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          const bw = Math.max(2, Math.round(barSpacing(ts) * hr * 0.66)), rad = Math.min(2 * hr, bw * 0.34);
          ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
          for (let i = i0; i <= i1; i += 1) {
            const c = S.candles[i], x = c ? ts.logicalToCoordinate(i) : null; if (x == null) continue;
            const bx = x * hr; if (bx < -bw || bx > bm.width + bw) continue;
            const yO = S.series.priceToCoordinate(c.open), yC = S.series.priceToCoordinate(c.close); if (yO == null || yC == null) continue;
            const topY = Math.min(yO, yC) * vr, bh = Math.max(1.5 * vr, Math.abs(yC - yO) * vr), up = c.close >= c.open, col = up ? pal.up : pal.down;
            fillCapGrad(ctx, bx - bw * 0.5, topY, bw, bh, rad, up, col, 0.86, 0.44);
            aStroke(ctx, 0.84, col, null, () => capBarPath(ctx, bx - bw * 0.5, topY, bw, bh, rad, up));
          }
          ctx.restore();
        });
      },
    }),
  }], opts);
}
