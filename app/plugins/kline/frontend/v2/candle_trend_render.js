/**
 * K线 v2 主图高质感蜡烛与均线图元（纯 ESM，零裸色值，Node 可导入）。
 * 支持 glass（琉璃丝带：琉璃渐变K + ③④柔焦丝带均线）与 vol（量能色温：量能呼吸K + ②斜率色温均线）。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { drawMaGalaxyRiver, drawStarfieldBackdrop, readKlineThemeCaps } from './galaxy_river.js?v=0.9.72';
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const getPal = (S) => (S && S.palette) || readPalette(S && S.doc);
function barSpacing(ts) { const a = ts.logicalToCoordinate(0); const b = ts.logicalToCoordinate(1); return (a == null || b == null) ? 6 : Math.max(1, Math.abs(b - a)); }
function visibleBounds(ts, n) {
  if (!n) return [0, -1];
  const r = typeof ts.getVisibleLogicalRange === 'function' ? ts.getVisibleLogicalRange() : null;
  return (!r || !Number.isFinite(r.from) || !Number.isFinite(r.to)) ? [0, n - 1] : [clamp(Math.floor(r.from) - 3, 0, n - 1), clamp(Math.ceil(r.to) + 3, 0, n - 1)];
}
const quadTo = (ctx, cpx, cpy, x, y) => { if (typeof ctx.quadraticCurveTo === 'function') ctx.quadraticCurveTo(cpx, cpy, x, y); else ctx.lineTo(x, y); };
function roundRectPath(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w * 0.5, h * 0.5);
  ctx.beginPath();
  if (rad <= 0.4) { ctx.rect(x, y, w, h); return; }
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y); quadTo(ctx, x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad); quadTo(ctx, x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h); quadTo(ctx, x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad); quadTo(ctx, x, y, x + rad, y);
  ctx.closePath();
}
function fillVGrad(ctx, pathFn, yTop, yBot, col, topA, botA) {
  const lo = Math.min(topA, botA);
  const diff = Math.abs(topA - botA);
  if (lo > 0.005) withCanvasAlpha(ctx, lo, () => { ctx.fillStyle = col; pathFn(); ctx.fill(); });
  if (diff > 0.01 && typeof ctx.createLinearGradient === 'function') {
    const g = ctx.createLinearGradient(0, topA >= botA ? yTop : yBot, 0, topA >= botA ? yBot : yTop);
    g.addColorStop(0, col); g.addColorStop(1, 'transparent');
    withCanvasAlpha(ctx, diff, () => { ctx.fillStyle = g; pathFn(); ctx.fill(); });
  } else if (diff > 0.01) {
    withCanvasAlpha(ctx, diff * 0.5, () => { ctx.fillStyle = col; pathFn(); ctx.fill(); });
  }
}

export function drawOrb(ctx, x, y, r, col, isDark) {
  [[r * 3.0, isDark ? 0.14 : 0.12], [r * 1.85, isDark ? 0.28 : 0.24], [r, 0.94]].forEach(([rad, a]) => {
    withCanvasAlpha(ctx, a, () => { ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, rad, 0, Math.PI * 2); ctx.fill(); });
  });
}

function collectRuns(values, n, i0, i1, ts, series, hr, vr) {
  const runs = []; let cur = [];
  for (let i = i0; i <= i1 && i < n; i += 1) {
    const v = values ? values[i] : null;
    if (v == null || !Number.isFinite(v)) { if (cur.length) { runs.push(cur); cur = []; } continue; }
    const x = ts.logicalToCoordinate(i); const y = series.priceToCoordinate(v);
    if (x == null || y == null) { if (cur.length) { runs.push(cur); cur = []; } continue; }
    cur.push({ i, x: x * hr, y: y * vr, v });
  }
  if (cur.length) runs.push(cur);
  return runs;
}

function subCurve(ctx, run, k) {
  const m = run.length;
  const p = run[k];
  const x0 = k === 0 ? run[0].x : (run[k - 1].x + p.x) * 0.5;
  const y0 = k === 0 ? run[0].y : (run[k - 1].y + p.y) * 0.5;
  const x1 = k === m - 2 ? run[m - 1].x : (p.x + run[k + 1].x) * 0.5;
  const y1 = k === m - 2 ? run[m - 1].y : (p.y + run[k + 1].y) * 0.5;
  ctx.beginPath(); ctx.moveTo(x0, y0);
  if (m === 2) ctx.lineTo(run[1].x, run[1].y);
  else if (k === 0) ctx.lineTo(x1, y1);
  else quadTo(ctx, p.x, p.y, x1, y1);
}

function strokeSmoothDepthRun(ctx, run, col, bmW, cfg) {
  if (!run.length) return;
  if (run.length === 1) {
    if (cfg.orbR > 0 && run[0].x <= bmW + 8) drawOrb(ctx, run[0].x, run[0].y, cfg.orbR, col, cfg.isDark);
    return;
  }
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  const lastIdx = run.length - 2;
  for (let k = 0; k <= lastIdx; k += 1) {
    const f = Math.pow(clamp(run[k].x / Math.max(1, bmW), 0, 1), 1.55);
    const a = cfg.minA + f * (cfg.maxA - cfg.minA); const lw = (cfg.minW + f * (cfg.maxW - cfg.minW)) * cfg.hr;
    if (cfg.halo && f > 0.52) withCanvasAlpha(ctx, a * 0.15, () => { ctx.strokeStyle = col; ctx.lineWidth = lw + 2.5 * cfg.hr; subCurve(ctx, run, k); ctx.stroke(); });
    withCanvasAlpha(ctx, a, () => { ctx.strokeStyle = col; ctx.lineWidth = lw; subCurve(ctx, run, k); ctx.stroke(); });
  }
  if (run.length >= 3) {
    const pPrev = run[run.length - 2]; const pLast = run[run.length - 1];
    const f = Math.pow(clamp(pLast.x / Math.max(1, bmW), 0, 1), 1.55);
    withCanvasAlpha(ctx, cfg.minA + f * (cfg.maxA - cfg.minA), () => {
      ctx.strokeStyle = col; ctx.lineWidth = (cfg.minW + f * (cfg.maxW - cfg.minW)) * cfg.hr;
      ctx.beginPath(); ctx.moveTo((pPrev.x + pLast.x) * 0.5, (pPrev.y + pLast.y) * 0.5); ctx.lineTo(pLast.x, pLast.y); ctx.stroke();
    });
  }
  ctx.restore();
  const last = run[run.length - 1];
  if (cfg.orbR > 0 && last.x <= bmW + 8) drawOrb(ctx, last.x, last.y, cfg.orbR, col, cfg.isDark);
}

function slopePctAt(values, idx) {
  const cur = values[idx]; const prev = values[Math.max(0, idx - 3)];
  if (cur == null || prev == null || !(Math.abs(prev) > 0.0001)) return 0;
  return ((cur - prev) / Math.abs(prev)) * 100;
}

function strokeSlopeRun(ctx, run, values, pal, bmW, lwPx, baseA, hr, orbR) {
  if (!run.length) return;
  if (run.length === 1) {
    const s = slopePctAt(values, run[0].i);
    const col = s >= 0.08 ? pal.up : (s <= -0.08 ? pal.down : pal.dim);
    if (orbR > 0 && run[0].x <= bmW + 8) drawOrb(ctx, run[0].x, run[0].y, orbR, col, pal.isDark);
    return;
  }
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.lineWidth = lwPx * hr;
  for (let k = 0; k < run.length - 1; k += 1) {
    const s = slopePctAt(values, run[k].i); const mag = clamp(Math.abs(s) / 0.55, 0, 1);
    const dFocus = 0.74 + 0.26 * Math.pow(clamp(run[k].x / Math.max(1, bmW), 0, 1), 1.3);
    const flatA = baseA * dFocus * (1 - mag * 0.85);
    if (flatA > 0.02) withCanvasAlpha(ctx, flatA, () => { ctx.strokeStyle = pal.dim; subCurve(ctx, run, k); ctx.stroke(); });
    if (mag > 0.05) withCanvasAlpha(ctx, baseA * dFocus * mag, () => { ctx.strokeStyle = s >= 0 ? pal.up : pal.down; subCurve(ctx, run, k); ctx.stroke(); });
  }
  ctx.restore();
  const last = run[run.length - 1];
  const sLast = slopePctAt(values, last.i);
  const orbCol = sLast >= 0.08 ? pal.up : (sLast <= -0.08 ? pal.down : pal.dim);
  if (orbR > 0 && last.x <= bmW + 8) drawOrb(ctx, last.x, last.y, orbR, orbCol, pal.isDark);
}

function makeMultiPrimitive(viewsFactory, initOpts) {
  const S = Object.assign({ chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: false, style: 'glass' }, initOpts || {});
  const views = viewsFactory(S);
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews() { return views; },
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* ignore */ } } },
    setPhase(p) { S.phase = Number(p) || 0; if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* ignore */ } } },
    setPalette(pal) { S.palette = pal || null; if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* ignore */ } } },
    getState() { return S; },
  };
}

/** 主图高质感蜡烛图元：glass（琉璃微光）与 vol（量能呼吸）。 */
export function createStyledCandlesPrimitive(opts) {
  return makeMultiPrimitive((S) => [{
    zOrder: () => 'normal',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series || !S.enabled || S.style === 'classic') return;
        const bars = S.bars; const ts = S.chart.timeScale();
        if (!ts || !Array.isArray(bars) || !bars.length) return;
        const pal = getPal(S);
        const [i0, i1] = visibleBounds(ts, bars.length);
        let amtSum = 0; let amtCnt = 0;
        for (let i = i0; i <= i1; i += 1) { const a = bars[i] && bars[i].amount; if (a > 0) { amtSum += a; amtCnt += 1; } }
        if (!amtCnt) { for (let i = 0; i < bars.length; i += 1) { const a = bars[i] && bars[i].amount; if (a > 0) { amtSum += a; amtCnt += 1; } } }
        const avgAmt = amtCnt > 0 ? (amtSum / amtCnt) : 0;
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          const sp = barSpacing(ts);
          const bw = Math.max(2, Math.round(sp * hr * 0.66));
          const rad = bw >= 4.5 * hr ? Math.min(2.2 * hr, bw * 0.34) : 0.9 * hr;
          const isVol = S.style === 'vol';
          ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
          let lastRight = null; let lastCy = null; let lastCol = null;
          for (let i = i0; i <= i1; i += 1) {
            const b = bars[i]; if (!b) continue;
            const x = ts.logicalToCoordinate(i); if (x == null) continue;
            const bx = x * hr; if (bx < -bw || bx > bm.width + bw) continue;
            const yO = S.series.priceToCoordinate(b.open); const yC = S.series.priceToCoordinate(b.close);
            const yH = S.series.priceToCoordinate(b.high); const yL = S.series.priceToCoordinate(b.low);
            if (yO == null || yC == null || yH == null || yL == null) continue;
            const topY = Math.min(yO, yC) * vr; const botY = Math.max(yO, yC) * vr;
            const bh = Math.max(1.4 * vr, botY - topY);
            const yh = yH * vr; const yl = yL * vr;
            const left = bx - bw * 0.5; const up = b.close >= b.open; const col = up ? pal.up : pal.down;
            const pathFn = () => roundRectPath(ctx, left, topY, bw, bh, rad);
            if (isVol) {
              const relV = avgAmt > 0 && b.amount > 0 ? clamp(b.amount / avgAmt, 0.35, 2.6) : 1;
              const iv = clamp((relV - 0.45) / 1.4, 0, 1);
              withCanvasAlpha(ctx, 0.48 + iv * 0.42, () => {
                ctx.strokeStyle = col;
                if (yh < topY) { ctx.beginPath(); ctx.moveTo(bx, yh); ctx.lineTo(bx, topY); ctx.stroke(); }
                if (yl > botY) { ctx.beginPath(); ctx.moveTo(bx, botY); ctx.lineTo(bx, yl); ctx.stroke(); }
              });
              if (relV >= 1.25) {
                withCanvasAlpha(ctx, 0.18 * iv, () => {
                  ctx.fillStyle = col; roundRectPath(ctx, left - 1.5 * hr, topY - 1.5 * vr, bw + 3 * hr, bh + 3 * vr, rad + hr); ctx.fill();
                });
              }
              withCanvasAlpha(ctx, up ? (0.22 + iv * 0.72) : (0.34 + iv * 0.62), () => { ctx.fillStyle = col; pathFn(); ctx.fill(); });
              withCanvasAlpha(ctx, 0.64 + iv * 0.34, () => { ctx.strokeStyle = col; pathFn(); ctx.stroke(); });
            } else {
              withCanvasAlpha(ctx, pal.isDark ? 0.64 : 0.62, () => {
                ctx.strokeStyle = col;
                if (yh < topY) { ctx.beginPath(); ctx.moveTo(bx, yh); ctx.lineTo(bx, topY); ctx.stroke(); }
                if (yl > botY) { ctx.beginPath(); ctx.moveTo(bx, botY); ctx.lineTo(bx, yl); ctx.stroke(); }
              });
              if (up) {
                fillVGrad(ctx, pathFn, topY, botY, col, pal.isDark ? 0.38 : 0.36, 0.12);
                withCanvasAlpha(ctx, 0.94, () => { ctx.strokeStyle = col; pathFn(); ctx.stroke(); });
                if (bh >= 4.5 * vr) {
                  withCanvasAlpha(ctx, 0.56, () => {
                    ctx.strokeStyle = col; ctx.beginPath(); ctx.moveTo(left + hr, topY + 0.8 * vr); ctx.lineTo(left + bw - hr, topY + 0.8 * vr); ctx.stroke();
                  });
                }
              } else {
                fillVGrad(ctx, pathFn, topY, botY, col, 0.86, pal.isDark ? 0.54 : 0.56);
                withCanvasAlpha(ctx, 0.88, () => { ctx.strokeStyle = col; pathFn(); ctx.stroke(); });
              }
            }
            lastRight = left + bw; lastCy = yC * vr; lastCol = col;
          }
          if (lastRight != null && lastCy != null && lastRight < bm.width) {
            ctx.save(); ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(3 * hr))]);
            withCanvasAlpha(ctx, 0.34, () => {
              ctx.strokeStyle = lastCol; ctx.beginPath(); ctx.moveTo(lastRight, lastCy); ctx.lineTo(bm.width, lastCy); ctx.stroke();
            });
            ctx.restore();
          }
          ctx.restore();
        });
      },
    }),
  }], opts);
}

/** 主图高质感黄白线与 MA/MA2 图元：glass（底层丝带+柔焦曲线）与 vol（斜率色温+MA柔焦）。 */
export function createTrendLinesPrimitive(opts) {
  return makeMultiPrimitive((S) => [
    {
      zOrder: () => 'bottom',
      renderer: () => ({
        draw(target) {
          if (!S.chart || !S.series || !S.enabled || S.style === 'classic') return;
          const bars = S.bars; const ts = S.chart.timeScale();
          if (!ts || !Array.isArray(bars) || !bars.length) return;
          const pal = getPal(S);
          const caps = S.galaxyCaps || readKlineThemeCaps(S.doc);
          const isGalaxy = caps.cloud === 'galaxy';
          const isStarBg = caps.canvasBg === 'starfield';
          const [i0, i1] = visibleBounds(ts, bars.length);
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            if (isStarBg) drawStarfieldBackdrop(ctx, bm, pal, hr, vr, S.phase || 0);
            if (isGalaxy) {
              drawMaGalaxyRiver(ctx, S, ts, pal, hr, vr, bm, i0, i1, S.phase || 0);
              return;
            }
            if (S.style !== 'glass' || !S.showYellow || !S.showWhite || !Array.isArray(S.yellow) || !Array.isArray(S.white)) return;
            ctx.save();
            for (let i = i0; i < i1 && i < bars.length - 1; i += 1) {
              const y0 = S.yellow[i]; const w0 = S.white[i]; const y1 = S.yellow[i + 1]; const w1 = S.white[i + 1];
              if (y0 == null || w0 == null || y1 == null || w1 == null || !Number.isFinite(y0) || !Number.isFinite(w0) || !Number.isFinite(y1) || !Number.isFinite(w1)) continue;
              const x0 = ts.logicalToCoordinate(i); const x1 = ts.logicalToCoordinate(i + 1);
              if (x0 == null || x1 == null) continue;
              const bx0 = x0 * hr; const bx1 = x1 * hr;
              if ((bx0 < -40 && bx1 < -40) || (bx0 > bm.width + 40 && bx1 > bm.width + 40)) continue;
              const pY0 = S.series.priceToCoordinate(y0); const pW0 = S.series.priceToCoordinate(w0);
              const pY1 = S.series.priceToCoordinate(y1); const pW1 = S.series.priceToCoordinate(w1);
              if (pY0 == null || pW0 == null || pY1 == null || pW1 == null) continue;
              const fx = Math.pow(clamp(((bx0 + bx1) * 0.5) / Math.max(1, bm.width), 0, 1), 1.25);
              const baseA = (pal.isDark ? 0.045 : 0.036) + fx * (pal.isDark ? 0.075 : 0.056);
              withCanvasAlpha(ctx, baseA, () => {
                ctx.fillStyle = (w0 + w1) >= (y0 + y1) ? pal.up : pal.down;
                ctx.beginPath(); ctx.moveTo(bx0, pW0 * vr); ctx.lineTo(bx1, pW1 * vr);
                ctx.lineTo(bx1, pY1 * vr); ctx.lineTo(bx0, pY0 * vr); ctx.closePath(); ctx.fill();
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
          if (!S.chart || !S.series || !S.enabled || S.style === 'classic') return;
          const bars = S.bars; const ts = S.chart.timeScale();
          if (!ts || !Array.isArray(bars) || !bars.length) return;
          const pal = getPal(S);
          const [i0, i1] = visibleBounds(ts, bars.length);
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            const drawYW = (vals, isYellow) => {
              const runs = collectRuns(vals, bars.length, i0, i1, ts, S.series, hr, vr);
              for (let r = 0; r < runs.length; r += 1) {
                const isLast = r === runs.length - 1;
                if (S.style === 'vol') {
                  strokeSlopeRun(ctx, runs[r], vals, pal, bm.width, isYellow ? 1.9 : 1.35, isYellow ? 0.90 : 0.76, hr, isLast ? (isYellow ? 2.1 * hr : 1.9 * hr) : 0);
                } else {
                  strokeSmoothDepthRun(ctx, runs[r], isYellow ? pal.line1 : pal.white, bm.width, {
                    minA: isYellow ? 0.34 : 0.28, maxA: isYellow ? 0.90 : 0.80,
                    minW: isYellow ? 0.95 : 0.9, maxW: isYellow ? 1.85 : 1.55, hr, halo: true,
                    orbR: isLast ? (isYellow ? 2.2 * hr : 2.0 * hr) : 0, isDark: pal.isDark,
                  });
                }
              }
            };
            if (S.showYellow && Array.isArray(S.yellow)) drawYW(S.yellow, true);
            if (S.showWhite && Array.isArray(S.white)) drawYW(S.white, false);
            if (Array.isArray(S.maLines)) {
              for (let m = 0; m < S.maLines.length; m += 1) {
                const ml = S.maLines[m]; if (!ml || !Array.isArray(ml.values)) continue;
                const runs = collectRuns(ml.values, bars.length, i0, i1, ts, S.series, hr, vr);
                const maxW = Math.max(1.3, (Number(ml.width) || 1) * 1.15);
                for (let r = 0; r < runs.length; r += 1) {
                  strokeSmoothDepthRun(ctx, runs[r], ml.color || pal.accent, bm.width, {
                    minA: 0.32, maxA: 0.84, minW: 0.9, maxW, hr, halo: false,
                    orbR: r === runs.length - 1 ? 1.7 * hr : 0, isDark: pal.isDark,
                  });
                }
              }
            }
          });
        },
      }),
    },
  ], opts);
}
