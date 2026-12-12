/**
 * K线 v2 副图高质感图元与通用渐变胶囊绘制库（纯 ESM，零裸色值，Node 可导入）。
 * 覆盖：胶囊渐变柱、平滑曲线、KDJ（标准K/D/J + 单针差值背景板）、砖型图柔光砖、RSI/成交额平滑线。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { drawOrb } from './candle_trend_render.js?v=0.9.72';
import { isNeedleSignal } from './indicators_calc.js?v=0.9.72';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const getPal = (S) => (S && S.palette) || readPalette(S && S.doc);

function barSpacing(ts) { const a = ts.logicalToCoordinate(0); const b = ts.logicalToCoordinate(1); return (a == null || b == null) ? 6 : Math.max(1, Math.abs(b - a)); }
function visibleBounds(ts, n) {
  if (!n) return [0, -1];
  const r = typeof ts.getVisibleLogicalRange === 'function' ? ts.getVisibleLogicalRange() : null;
  return (!r || !Number.isFinite(r.from) || !Number.isFinite(r.to)) ? [0, n - 1] : [clamp(Math.floor(r.from) - 3, 0, n - 1), clamp(Math.ceil(r.to) + 3, 0, n - 1)];
}
const quadTo = (ctx, cpx, cpy, x, y) => { if (typeof ctx.quadraticCurveTo === 'function') ctx.quadraticCurveTo(cpx, cpy, x, y); else ctx.lineTo(x, y); };

/** 构造圆顶（dirUp=true）或圆底（dirUp=false）胶囊矩形路径。 */
export function capBarPath(ctx, x, y, w, h, r, dirUp) {
  const rad = Math.min(r, w * 0.5, h);
  ctx.beginPath();
  if (rad <= 0.4) { if (typeof ctx.rect === 'function') ctx.rect(x, y, w, h); else { ctx.moveTo(x, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + h); ctx.lineTo(x, y + h); ctx.closePath(); } return; }
  if (dirUp) {
    ctx.moveTo(x, y + h); ctx.lineTo(x, y + rad); quadTo(ctx, x, y, x + rad, y);
    ctx.lineTo(x + w - rad, y); quadTo(ctx, x + w, y, x + w, y + rad); ctx.lineTo(x + w, y + h);
  } else {
    ctx.moveTo(x, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + h - rad);
    quadTo(ctx, x + w, y + h, x + w - rad, y + h); ctx.lineTo(x + rad, y + h);
    quadTo(ctx, x, y + h, x, y + h - rad);
  }
  ctx.closePath();
}

/** 绘制垂直透明度渐变胶囊柱（零裸色值，双遍 withCanvasAlpha + linearGradient）。 */
export function fillCapGrad(ctx, x, y, w, h, r, dirUp, col, hiA, loA) {
  const hh = Math.max(1, h); const ww = Math.max(1, w);
  const pathFn = () => capBarPath(ctx, x, y, ww, hh, r, dirUp);
  const lo = Math.min(hiA, loA); const diff = Math.abs(hiA - loA);
  if (lo > 0.005) withCanvasAlpha(ctx, lo, () => { ctx.fillStyle = col; pathFn(); ctx.fill(); });
  if (diff > 0.01 && typeof ctx.createLinearGradient === 'function') {
    const y0 = dirUp ? y : (y + hh); const y1 = dirUp ? (y + hh) : y;
    const g = ctx.createLinearGradient(0, y0, 0, y1);
    g.addColorStop(0, col); g.addColorStop(1, 'transparent');
    withCanvasAlpha(ctx, diff, () => { ctx.fillStyle = g; pathFn(); ctx.fill(); });
  } else if (diff > 0.01) withCanvasAlpha(ctx, diff * 0.5, () => { ctx.fillStyle = col; pathFn(); ctx.fill(); });
}

/** 绘制圆顶琉璃空心柱（柔和渐变内填 + 内缩圆角描边）。 */
export function drawHollowCapBar(ctx, x, y, w, h, r, color, lw, fillTopA, fillBotA, strokeA) {
  if (!(w > 0) || !(h > 0)) return;
  if (w < Math.max(2.5, lw * 2.5)) { fillCapGrad(ctx, x, y, w, h, r, true, color, Math.max(fillTopA, 0.72), Math.max(fillBotA, 0.24)); return; }
  fillCapGrad(ctx, x, y, w, h, r, true, color, fillTopA, fillBotA);
  const ins = lw * 0.5; const prevLw = ctx.lineWidth;
  withCanvasAlpha(ctx, strokeA, () => { ctx.strokeStyle = color; ctx.lineWidth = lw; capBarPath(ctx, x + ins, y + ins, w - lw, Math.max(1, h - lw), Math.max(0, r - ins), true); ctx.stroke(); });
  ctx.lineWidth = prevLw;
}

/** 绘制双色纵向渐变圆顶胶囊柱（假阴真阳/假阳真阴）。 */
export function drawDualCapBar(ctx, x, y, w, h, r, topCol, botCol, lw, fillA, strokeA) {
  if (!(w > 0) || !(h > 0)) return;
  const hasG = typeof ctx.createLinearGradient === 'function'; let g = botCol;
  if (hasG) { g = ctx.createLinearGradient(0, y, 0, y + h); g.addColorStop(0, topCol); g.addColorStop(0.30, topCol); g.addColorStop(0.70, botCol); g.addColorStop(1, botCol); }
  withCanvasAlpha(ctx, fillA, () => { ctx.fillStyle = g; capBarPath(ctx, x, y, w, h, r, true); ctx.fill(); });
  if (hasG) { const hi = ctx.createLinearGradient(0, y, 0, y + h); hi.addColorStop(0, topCol); hi.addColorStop(0.55, 'transparent'); withCanvasAlpha(ctx, 0.22, () => { ctx.fillStyle = hi; capBarPath(ctx, x, y, w, h, r, true); ctx.fill(); }); }
  if (w > lw) { const ins = lw * 0.5; const prevLw = ctx.lineWidth; withCanvasAlpha(ctx, strokeA, () => { ctx.strokeStyle = g; ctx.lineWidth = lw; capBarPath(ctx, x + ins, y + ins, w - lw, Math.max(1, h - lw), Math.max(0, r - ins), true); ctx.stroke(); }); ctx.lineWidth = prevLw; }
}

function collectLineRuns(values, n, i0, i1, ts, series, hr, vr) {
  const runs = []; let cur = [];
  for (let i = i0; i <= i1 && i < n; i += 1) {
    const v = values ? values[i] : null;
    if (v == null || !Number.isFinite(v)) { if (cur.length) { runs.push(cur); cur = []; } continue; }
    const x = ts.logicalToCoordinate(i); const y = series.priceToCoordinate(v);
    if (x == null || y == null) { if (cur.length) { runs.push(cur); cur = []; } continue; }
    cur.push({ x: x * hr, y: y * vr });
  }
  if (cur.length) runs.push(cur);
  return runs;
}

/** 平滑二次贝塞尔中点曲线绘制（支持可选虚线、末端亮珠与近重远轻聚焦）。 */
export function drawSmoothLineRuns(ctx, values, n, i0, i1, ts, series, hr, vr, col, alpha, lwPx, opts) {
  const o = opts || {};
  const runs = collectLineRuns(values, n, i0, i1, ts, series, hr, vr);
  if (!runs.length) return;
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  if (o.dash && o.dash.length) ctx.setLineDash(o.dash);
  for (let r = 0; r < runs.length; r += 1) {
    const run = runs[r];
    if (run.length >= 2) {
      if (o.depth && o.bmW > 0) {
        const minA = o.minA != null ? o.minA : alpha * 0.42;
        const maxW = o.maxW != null ? o.maxW : lwPx * 1.45;
        for (let k = 0; k < run.length - 1; k += 1) {
          const t = clamp(run[k].x / Math.max(1, o.bmW), 0, 1);
          const f = Math.pow(t, 1.45);
          const a = minA + f * (alpha - minA);
          const lw = (lwPx + f * (maxW - lwPx)) * hr;
          const x0 = k === 0 ? run[0].x : (run[k - 1].x + run[k].x) * 0.5;
          const y0 = k === 0 ? run[0].y : (run[k - 1].y + run[k].y) * 0.5;
          const x1 = k === run.length - 2 ? run[run.length - 1].x : (run[k].x + run[k + 1].x) * 0.5;
          const y1 = k === run.length - 2 ? run[run.length - 1].y : (run[k].y + run[k + 1].y) * 0.5;
          if (o.halo && f > 0.55) {
            withCanvasAlpha(ctx, a * 0.14, () => {
              ctx.strokeStyle = col; ctx.lineWidth = lw + 2.2 * hr;
              ctx.beginPath(); ctx.moveTo(x0, y0); quadTo(ctx, run[k].x, run[k].y, x1, y1); ctx.stroke();
            });
          }
          withCanvasAlpha(ctx, a, () => {
            ctx.strokeStyle = col; ctx.lineWidth = lw;
            ctx.beginPath(); ctx.moveTo(x0, y0); quadTo(ctx, run[k].x, run[k].y, x1, y1); ctx.stroke();
          });
        }
      } else {
        withCanvasAlpha(ctx, alpha, () => {
          ctx.strokeStyle = col; ctx.lineWidth = Math.max(1, lwPx * hr);
          ctx.beginPath(); ctx.moveTo(run[0].x, run[0].y);
          for (let k = 1; k < run.length - 1; k += 1) {
            quadTo(ctx, run[k].x, run[k].y, (run[k].x + run[k + 1].x) * 0.5, (run[k].y + run[k + 1].y) * 0.5);
          }
          ctx.lineTo(run[run.length - 1].x, run[run.length - 1].y);
          ctx.stroke();
        });
      }
    }
    const last = run[run.length - 1];
    if (r === runs.length - 1 && o.orbR > 0 && (!o.bmW || last.x <= o.bmW + 8)) {
      drawOrb(ctx, last.x, last.y, o.orbR * hr, col, o.isDark !== false);
    }
  }
  ctx.restore();
}

function makeSubPrimitive(viewsFactory, initOpts) {
  const S = Object.assign({ chart: null, series: null, requestUpdate: null, palette: null, doc: null, enabled: false, style: 'glass' }, initOpts || {});
  const views = viewsFactory(S);
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews() { return views; },
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* ignore */ } } },
    setPalette(pal) { S.palette = pal || null; if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* ignore */ } } },
    getState() { return S; },
  };
}

/** 副图通用平滑曲线与可选超买超卖带图元（成交额 MA10/20、RSI）。 */
export function createSmoothLinesPrimitive(opts) {
  return makeSubPrimitive((S) => [{
    zOrder: () => 'normal',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series || !S.enabled || !Array.isArray(S.lines) || !S.lines.length) return;
        const ts = S.chart.timeScale(); const n = Number(S.count) || (Array.isArray(S.bars) ? S.bars.length : 0);
        if (!ts || !n) return;
        const pal = getPal(S);
        const [i0, i1] = visibleBounds(ts, n);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          ctx.save();
          if (Array.isArray(S.bands) && S.bands.length === 2) {
            const yHi = S.series.priceToCoordinate(S.bands[1]); const yLo = S.series.priceToCoordinate(S.bands[0]);
            const yMid = S.series.priceToCoordinate((S.bands[0] + S.bands[1]) * 0.5);
            if (yHi != null && yHi * vr > 0) withCanvasAlpha(ctx, 0.055, () => { ctx.fillStyle = pal.up; ctx.fillRect(0, 0, bm.width, yHi * vr); });
            if (yLo != null && yLo * vr < bm.height) withCanvasAlpha(ctx, 0.055, () => { ctx.fillStyle = pal.down; ctx.fillRect(0, yLo * vr, bm.width, bm.height - yLo * vr); });
            if (yMid != null) {
              ctx.save(); ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(4 * hr))]);
              withCanvasAlpha(ctx, 0.55, () => { ctx.strokeStyle = pal.grid; ctx.beginPath(); ctx.moveTo(0, Math.round(yMid * vr) + 0.5); ctx.lineTo(bm.width, Math.round(yMid * vr) + 0.5); ctx.stroke(); });
              ctx.restore();
            }
          }
          for (let i = 0; i < S.lines.length; i += 1) {
            const ln = S.lines[i]; if (!ln || !Array.isArray(ln.values)) continue;
            drawSmoothLineRuns(ctx, ln.values, n, i0, i1, ts, S.series, hr, vr, ln.color || pal.accent, ln.alpha != null ? ln.alpha : 0.68, ln.width || 1.2, {
              orbR: ln.orb ? 1.5 : 0, bmW: bm.width, isDark: pal.isDark,
            });
          }
          ctx.restore();
        });
      },
    }),
  }], opts);
}

function pillPath(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w * 0.5, h * 0.5);
  ctx.beginPath();
  if (rad <= 0.4) { ctx.rect(x, y, w, h); return; }
  ctx.moveTo(x + rad, y); ctx.lineTo(x + w - rad, y); quadTo(ctx, x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad); quadTo(ctx, x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h); quadTo(ctx, x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad); quadTo(ctx, x, y, x + rad, y); ctx.closePath();
}

function fillVFeather(ctx, pathFn, yTop, yBot, col, coreA) {
  if (!(coreA > 0.004) || !(yBot > yTop + 0.4)) return;
  if (typeof ctx.createLinearGradient === 'function') {
    const g = ctx.createLinearGradient(0, yTop, 0, yBot);
    g.addColorStop(0, 'transparent'); g.addColorStop(0.12, col); g.addColorStop(0.88, col); g.addColorStop(1, 'transparent');
    withCanvasAlpha(ctx, coreA, () => { ctx.fillStyle = g; pathFn(); ctx.fill(); });
  } else withCanvasAlpha(ctx, coreA * 0.65, () => { ctx.fillStyle = col; pathFn(); ctx.fill(); });
}

/** KDJ 定制高质感图元：底层零平滑真实长短坐标「竖向丝光单针柱」（快速洗盘零衰减）+ 前景标准丝滑 K/D/J。 */
export function createKdjCraftPrimitive(opts) {
  return makeSubPrimitive((S) => [
    {
      zOrder: () => 'bottom',
      renderer: () => ({
        draw(target) {
          if (!S.chart || !S.series || !S.enabled || !S.kdj) return;
          const ts = S.chart.timeScale(); const bars = S.bars;
          if (!ts || !Array.isArray(bars) || !bars.length) return;
          const pal = getPal(S);
          const [i0, i1] = visibleBounds(ts, bars.length);
          const sh = S.kdj.stochShort || []; const lg = S.kdj.stochLong || [];
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            const yAt = (v, fb) => { const p = S.series.priceToCoordinate(v); return p == null ? fb : p * vr; };
            const y50 = yAt(50, bm.height * 0.5);
            const pw = Math.max(2.5, Math.round(barSpacing(ts) * hr * 0.56));
            const rad = pw * 0.5;
            ctx.save();
            // Whisper 50 midline only (80/20 bands removed)
            ctx.save(); ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(4 * hr))]);
            withCanvasAlpha(ctx, 0.55, () => {
              ctx.strokeStyle = pal.grid; ctx.beginPath(); ctx.moveTo(0, Math.round(y50) + 0.5); ctx.lineTo(bm.width, Math.round(y50) + 0.5); ctx.stroke();
            });
            ctx.restore();
            // Zero-smoothing per-bar vertical luminous silk pills strictly between raw stochLong[i] & stochShort[i]
            for (let i = i0; i <= i1; i += 1) {
              const l = lg[i]; const s = sh[i];
              if (l == null || s == null || !Number.isFinite(l) || !Number.isFinite(s)) continue;
              const diff = l - s;
              if (Math.abs(diff) < 3) continue;
              const x = ts.logicalToCoordinate(i); if (x == null) continue;
              const bx = x * hr; if (bx < -pw || bx > bm.width + pw) continue;
              const yL = yAt(l, y50); const yS = yAt(s, y50);
              const yTop = Math.min(yL, yS); const yBot = Math.max(yL, yS);
              const bh = Math.max(2 * vr, yBot - yTop);
              const strength = clamp(Math.abs(diff) / 70, 0.22, 1);
              let col; let coreA;
              if (diff >= 55) { col = pal.up; coreA = pal.isDark ? (0.24 + strength * 0.22) : (0.20 + strength * 0.20); }
              else if (diff >= 0) { col = pal.warn; coreA = pal.isDark ? (0.14 + strength * 0.16) : (0.12 + strength * 0.14); }
              else { col = pal.down; coreA = pal.isDark ? (0.09 + strength * 0.10) : (0.07 + strength * 0.09); }
              fillVFeather(ctx, () => pillPath(ctx, bx - pw * 0.5, yTop, pw, bh, rad), yTop, yBot, col, coreA);
              if (diff >= 55) {
                const ar = Math.max(1.3, 1.4 * hr);
                withCanvasAlpha(ctx, 0.62, () => { ctx.fillStyle = pal.warn; ctx.beginPath(); ctx.arc(bx, yL, ar, 0, Math.PI * 2); ctx.fill(); });
                withCanvasAlpha(ctx, 0.68, () => { ctx.fillStyle = pal.up; ctx.beginPath(); ctx.arc(bx, yS, ar, 0, Math.PI * 2); ctx.fill(); });
              }
              if (isNeedleSignal(s, l)) {
                withCanvasAlpha(ctx, 0.78, () => {
                  ctx.strokeStyle = pal.up; ctx.lineWidth = Math.max(1.5, 1.6 * hr);
                  ctx.beginPath(); ctx.moveTo(bx, yL); ctx.lineTo(bx, yS); ctx.stroke();
                });
                drawOrb(ctx, bx, yS, 2.4 * hr, pal.up, pal.isDark);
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
          if (!S.chart || !S.series || !S.enabled || !S.kdj) return;
          const ts = S.chart.timeScale(); const bars = S.bars;
          if (!ts || !Array.isArray(bars) || !bars.length) return;
          const pal = getPal(S);
          const [i0, i1] = visibleBounds(ts, bars.length);
          target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
            drawSmoothLineRuns(ctx, S.kdj.k, bars.length, i0, i1, ts, S.series, hr, vr, pal.white, pal.isDark ? 0.78 : 0.74, 1.2, { bmW: bm.width });
            drawSmoothLineRuns(ctx, S.kdj.d, bars.length, i0, i1, ts, S.series, hr, vr, pal.warn, pal.isDark ? 0.74 : 0.70, 1.2, { bmW: bm.width });
            drawSmoothLineRuns(ctx, S.kdj.j, bars.length, i0, i1, ts, S.series, hr, vr, pal.signalMain, 0.94, 1.25, {
              depth: true, minA: 0.55, maxW: 1.85, halo: true, orbR: 1.9, bmW: bm.width, isDark: pal.isDark,
            });
          });
        },
      }),
    },
  ], opts);
}

/** 砖型图高质感圆角渐变砖图元。 */
export function createBrickCraftPrimitive(opts) {
  return makeSubPrimitive((S) => [{
    zOrder: () => 'normal',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series || !S.enabled || !Array.isArray(S.candles) || !S.candles.length) return;
        const ts = S.chart.timeScale(); if (!ts) return;
        const pal = getPal(S);
        const [i0, i1] = visibleBounds(ts, S.candles.length);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          const bw = Math.max(2, Math.round(barSpacing(ts) * hr * 0.66));
          const rad = Math.min(2 * hr, bw * 0.34);
          ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
          for (let i = i0; i <= i1; i += 1) {
            const c = S.candles[i]; if (!c) continue;
            const x = ts.logicalToCoordinate(i); if (x == null) continue;
            const bx = x * hr; if (bx < -bw || bx > bm.width + bw) continue;
            const yO = S.series.priceToCoordinate(c.open); const yC = S.series.priceToCoordinate(c.close);
            if (yO == null || yC == null) continue;
            const topY = Math.min(yO, yC) * vr; const bh = Math.max(1.5 * vr, Math.abs(yC - yO) * vr);
            const up = c.close >= c.open; const col = up ? pal.up : pal.down;
            fillCapGrad(ctx, bx - bw * 0.5, topY, bw, bh, rad, up, col, 0.86, 0.44);
            withCanvasAlpha(ctx, 0.84, () => { ctx.strokeStyle = col; capBarPath(ctx, bx - bw * 0.5, topY, bw, bh, rad, up); ctx.stroke(); });
          }
          ctx.restore();
        });
      },
    }),
  }], opts);
}
