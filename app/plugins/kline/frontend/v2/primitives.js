/** K线 v2 LightweightCharts v5 图元库与右侧筹码画布（纯 ESM，零裸色值，Node 可导入）。 */
import { withCanvasAlpha } from './theme.js?v=0.9.72';
import { amvStateRatio, classifyAmountSeries } from './indicators_calc.js?v=0.9.72';
import { aCircle, aFill, aStroke, barSpacing, clamp, fillQuad, makeBmPrimitive, strokeLine } from './candle_trend_render.js?v=0.9.72';
import { capBarPath, drawDualCapBar, drawHollowCapBar, drawSmoothLineRuns, fillCapGrad } from './sub_render.js?v=0.9.72';
import { createBollCraftPrimitive, drawChanlunBackdrop, drawChanlunCraft, drawSupertrendCraft, drawSupertrendMoat } from './main_ind_render.js?v=0.9.72';
import { paintCandleTradeMarkers, resolveColor } from './overlay_lines.js?v=0.9.72';

export { resolveColor };
const SUB_A = 0.70, isCraft = (S) => S.style === 'glass' || S.style === 'vol';
const avgAmt = (bars) => { let s = 0, c = 0; (bars || []).forEach((b) => { if (b?.amount > 0) { s += b.amount; c += 1; } }); return c ? s / c : 0; };
const mainPaneH = (ch, fb) => { try { const h = ch?.panes?.()?.[0]?.getHeight?.(); if (h > 0) return h; } catch {} return fb; };
const fillRectA = (ctx, x, y, w, h, col, a) => withCanvasAlpha(ctx, a, () => { ctx.fillStyle = col; ctx.fillRect(x, y, Math.max(1, w), Math.max(1, h)); });
const strokeRectA = (ctx, x, y, w, h, col, a) => withCanvasAlpha(ctx, a, () => { ctx.strokeStyle = col; ctx.strokeRect(x, y, Math.max(1, w), Math.max(1, h)); });

export function createAmountBarsPrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, _bm, ts) => {
    const bars = S.bars, y0 = bars?.length ? S.series.priceToCoordinate(0) : null; if (y0 == null) return;
    const classified = S.classified?.length === bars.length ? S.classified : classifyAmountSeries(bars, S.code || '');
    const bw = Math.max(1, Math.round(barSpacing(ts) * hr * 0.9)), base = Math.round(y0 * vr), half = Math.floor(bw / 2);
    const ypix = (v) => { const y = S.series.priceToCoordinate(v ?? 0); return y == null ? null : Math.round(y * vr); };
    const band = (x, hi, lo, col, ins = 0) => { const yH = ypix(hi), yL = ypix(lo); if (yH != null && yL != null) fillRectA(ctx, x + ins, Math.min(yH, yL), Math.max(1, bw - ins * 2), Math.abs(yL - yH), col, SUB_A); };
    const virt = S.virt, vProg = virt ? (virt.progress ?? virt.p) : null, fancy = isCraft(S), isVol = S.style === 'vol', avgA = isVol ? avgAmt(bars) : 0;
    const capR = Math.min(2 * hr, bw * 0.36), lw = Math.max(1, Math.round(1.15 * hr));
    ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
    for (let i = 0; i < bars.length; i += 1) {
      const b = bars[i], x = ts.timeToCoordinate(b.time), v = b.amount ?? 0, top = x != null ? ypix(v) : null; if (top == null) continue;
      const left = Math.round(x * hr) - half, h = Math.max(1, base - top);
      if (virt && i === virt.idx && v > 0 && vProg > 0.02 && vProg < 0.999) {
        const yv = ypix(virt.estimatedAmount ?? (v / vProg));
        if (yv != null && yv < top - 1) {
          const vh = base - yv, dash = [Math.max(2, Math.round(3 * hr)), Math.max(2, Math.round(3 * hr))];
          if (fancy) {
            aFill(ctx, 0.16, pal.line2, () => capBarPath(ctx, left, yv, bw, vh, capR, true));
            ctx.save(); ctx.setLineDash(dash); aStroke(ctx, 0.85, pal.line2, lw, () => capBarPath(ctx, left + lw * 0.5, yv + lw * 0.5, Math.max(1, bw - lw), Math.max(1, vh - lw), Math.max(0, capR - lw * 0.5), true)); ctx.restore();
          } else { fillRectA(ctx, left, yv, bw, vh, pal.line2, 0.16); ctx.save(); ctx.setLineDash(dash); strokeRectA(ctx, left, yv, bw, vh, pal.line2, 0.85); ctx.restore(); }
        }
      }
      const cls = classified[i], col = pal[cls.token] || pal.amtGreen, relV = (isVol && avgA > 0 && v > 0) ? (v / avgA) : 1;
      if (fancy) {
        if (cls.topBandToken) drawDualCapBar(ctx, left, top, bw, h, capR, pal[cls.topBandToken] || pal.amtRed, col, lw, isVol ? (relV >= 1.25 ? 0.80 : 0.44) : 0.68, isVol ? (relV >= 1.25 ? 0.96 : 0.78) : 0.92);
        else if (cls.hollow) {
          const [fTop, fBot, stA] = cls.kind === 'zt' ? [isVol ? (relV >= 1.25 ? 0.56 : 0.30) : 0.44, 0.10, 0.96] : (cls.kind === 'flat' ? [0.22, 0.04, 0.78] : [isVol ? (relV >= 1.25 ? 0.44 : 0.18) : 0.30, 0.05, isVol ? (relV >= 1.25 ? 0.96 : 0.78) : 0.92]);
          drawHollowCapBar(ctx, left, top, bw, h, capR, col, lw, fTop, fBot, stA);
        } else fillCapGrad(ctx, left, top, bw, h, capR, true, col, isVol ? (avgA > 0 && v >= avgA * 1.3 ? 0.90 : 0.50) : 0.78, 0.24);
      } else { (cls.hollow ? strokeRectA : fillRectA)(ctx, left, top, bw, h, col, SUB_A); if (cls.topBandToken) band(left, v * 0.97, v * 0.80, pal[cls.topBandToken] || pal.amtRed); }
      const tIns = fancy ? lw : 0;
      if (cls.halfVol) band(left, v * 0.49, v * 0.51, pal.amtGray, tIns);
      if (cls.doubleVol && cls.prevAmount != null) band(left, cls.prevAmount * 1.02, cls.prevAmount, pal.amtRed, tIns);
      if (cls.doubleDoubleVol && cls.prevPrevAmount != null) band(left, cls.prevPrevAmount * 1.02, cls.prevPrevAmount, pal.amtRed, tIns);
    }
    ctx.restore();
  }, opts);
}

export function createAmvGradientPrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    const stops = [[0, pal.accent], [0.35, pal.cyan], [0.65, pal.warn], [1, pal.mfOrange]], mh = bm.height, fancy = isCraft(S);
    ctx.save();
    if (S.pct?.length && mh > 0) {
      let px = null, py = null;
      for (let i = 0; i < S.pct.length; i += 1) {
        const p = S.pct[i], lx = Number.isFinite(p) ? ts.logicalToCoordinate(i) : null; if (lx == null) { px = py = null; continue; }
        const x = lx * hr, y = mh * (1 - clamp(p, 0, 100) / 100);
        if (px != null && S.pct[i - 1] != null) {
          const t = clamp(((p + S.pct[i - 1]) * 0.5) / 100, 0, 1), a = fancy ? (0.055 + t * 0.095) : (0.10 + t * 0.16);
          const si = stops.findIndex((st, idx) => idx > 0 && t <= st[0]), lo = stops[si > 0 ? si - 1 : 0], hi = stops[si > 0 ? si : stops.length - 1];
          const f = hi[0] > lo[0] ? clamp((t - lo[0]) / (hi[0] - lo[0]), 0, 1) : 0;
          if (f <= 0.02 || f >= 0.98) fillQuad(ctx, f >= 0.98 ? hi[1] : lo[1], a, px, py, x, y, mh, mh);
          else { fillQuad(ctx, lo[1], a * (1 - f), px, py, x, y, mh, mh); fillQuad(ctx, hi[1], a * f, px, py, x, y, mh, mh); }
        }
        px = x; py = y;
      }
    }
    if (Array.isArray(S.times) && Array.isArray(S.amv)) {
      const cUp = S.cUp || pal.up, cDown = S.cDown || pal.down;
      ctx.lineWidth = Math.max(1, Math.round(2 * hr)); ctx.lineJoin = ctx.lineCap = 'round';
      for (let i = 1; i < S.times.length; i += 1) {
        const a = S.amv[i - 1], b = S.amv[i]; if (a == null || b == null) continue;
        let st = amvStateRatio(b, S.ma10?.[i], S.white?.[i]); if (st.t == null) st = amvStateRatio(a, S.ma10?.[i - 1], S.white?.[i - 1]); if (st.t == null) continue;
        const x1 = ts.timeToCoordinate(S.times[i - 1]), x2 = ts.timeToCoordinate(S.times[i]), y1 = S.series.priceToCoordinate(a), y2 = S.series.priceToCoordinate(b);
        if (x1 == null || x2 == null || y1 == null || y2 == null) continue;
        const p1x = Math.round(x1 * hr), p1y = Math.round(y1 * vr), p2x = Math.round(x2 * hr), p2y = Math.round(y2 * vr);
        if (st.t <= 0 || st.t >= 1) strokeLine(ctx, p1x, p1y, p2x, p2y, st.t >= 1 ? cUp : cDown);
        else { strokeLine(ctx, p1x, p1y, p2x, p2y, cDown); withCanvasAlpha(ctx, st.t, () => strokeLine(ctx, p1x, p1y, p2x, p2y, cUp)); }
      }
      if (fancy) {
        const n = S.times.length;
        if (Array.isArray(S.ma10)) drawSmoothLineRuns(ctx, S.ma10, n, 0, n - 1, ts, S.series, hr, vr, S.cMa || pal.warn, 0.62, 1.1, { dash: [Math.round(3 * hr), Math.round(3 * hr)] });
        if (Array.isArray(S.white)) drawSmoothLineRuns(ctx, S.white, n, 0, n - 1, ts, S.series, hr, vr, S.cWhite || pal.white, 0.58, 1.1, { orbR: 1.5, bmW: bm.width, isDark: pal.isDark });
      }
    }
    ctx.restore();
  }, opts);
}

export function createMacdHistPrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    const y0 = (Array.isArray(S.times) && Array.isArray(S.hist)) ? S.series.priceToCoordinate(0) : null; if (y0 == null) return;
    const bw = Math.max(1, Math.floor(barSpacing(ts) * hr)), y0r = Math.round(y0 * vr), fancy = isCraft(S), isVol = S.style === 'vol', bars = S.bars || [], avgA = isVol ? avgAmt(bars) : 0;
    ctx.save();
    if (fancy) withCanvasAlpha(ctx, 0.65, () => strokeLine(ctx, 0, y0r + 0.5, bm.width, y0r + 0.5, pal.grid));
    for (let i = 0; i < S.times.length; i += 1) {
      const f = S.hist[i]; if (!Number.isFinite(f)) continue;
      const x = ts.timeToCoordinate(S.times[i]), yb = S.series.priceToCoordinate(f); if (x == null || yb == null) continue;
      const prev = i > 0 ? S.dif?.[i - 1] : null, cur = S.dif?.[i], cross = prev != null && cur != null && ((prev < 0 && cur > 0) || (prev > 0 && cur < 0));
      const w = Math.max(1, Math.floor(Math.max(1, bw * (cross ? 0.88 : (fancy ? 0.48 : 0.32))) / 2) * 2), ybr = Math.round(yb * vr), col = f >= 0 ? pal.up : pal.down;
      if (fancy) {
        const exp = Math.abs(f) >= (i > 0 && S.hist[i - 1] != null ? Math.abs(S.hist[i - 1]) : 0), relV = (isVol && avgA > 0 && bars[i]?.amount > 0) ? (bars[i].amount / avgA) : 1;
        fillCapGrad(ctx, Math.round(x * hr) - Math.floor(w / 2), Math.min(y0r, ybr), w, Math.abs(ybr - y0r), Math.min(1.6 * hr, w * 0.42), f >= 0, col, exp ? (isVol && relV >= 1.25 ? 0.94 : 0.86) : 0.46, exp ? 0.30 : 0.18);
      } else fillRectA(ctx, Math.round(x * hr) - Math.floor(w / 2), Math.min(y0r, ybr), w, Math.abs(ybr - y0r), col, 0.85);
    }
    if (fancy && Array.isArray(S.dif) && Array.isArray(S.dea)) {
      const n = S.times.length;
      for (let i = 0; i < n - 1; i += 1) {
        const d0 = S.dif[i], e0 = S.dea[i], d1 = S.dif[i + 1], e1 = S.dea[i + 1]; if (d0 == null || e0 == null || d1 == null || e1 == null) continue;
        const x0 = ts.logicalToCoordinate(i), x1 = ts.logicalToCoordinate(i + 1), yd0 = S.series.priceToCoordinate(d0), ye0 = S.series.priceToCoordinate(e0), yd1 = S.series.priceToCoordinate(d1), ye1 = S.series.priceToCoordinate(e1);
        if (x0 != null && x1 != null && yd0 != null && ye0 != null && yd1 != null && ye1 != null) fillQuad(ctx, (d0 + d1) >= (e0 + e1) ? pal.up : pal.down, 0.07, x0 * hr, yd0 * vr, x1 * hr, yd1 * vr, ye1 * vr, ye0 * vr);
      }
      drawSmoothLineRuns(ctx, S.dif, n, 0, n - 1, ts, S.series, hr, vr, pal.accent, 0.90, 1.35, { orbR: 1.6, bmW: bm.width, isDark: pal.isDark });
      drawSmoothLineRuns(ctx, S.dea, n, 0, n - 1, ts, S.series, hr, vr, pal.warn, 0.80, 1.2, { orbR: 1.5, bmW: bm.width, isDark: pal.isDark });
    }
    ctx.restore();
  }, opts);
}

export function createChanlunPrimitive(opts) {
  const has = (a) => Array.isArray(a) && a.length > 0;
  const ready = (S, ts) => {
    if (!has(S.times) || S.enabled === false) return null;
    const showPens = S.showPens !== false && has(S.pens), showSegs = S.showSegs !== false && has(S.segs);
    return (!has(S.merges) && !has(S.fractals) && !has(S.bands) && !has(S.boxes) && !showPens && !showSegs && !has(S.bspSeg) && !has(S.bspPen)) ? null : barSpacing(ts);
  };
  return makeBmPrimitive([
    ['normal', (ctx, S, pal, hr, vr, bm, ts) => { const slot = ready(S, ts); if (slot != null) drawChanlunCraft(ctx, S, ts, pal, hr, vr, bm, slot, !isCraft(S)); }],
    ['bottom', (ctx, S, pal, hr, vr, bm, ts) => { const slot = isCraft(S) ? ready(S, ts) : null; if (slot != null) drawChanlunBackdrop(ctx, S, ts, pal, hr, vr, bm, slot, false); }],
  ], opts);
}

export function createDongnengPrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, _bm, ts) => {
    const bars = S.bars; if (S.enabled === false || !Array.isArray(bars) || !Array.isArray(S.sig)) return;
    const fancy = isCraft(S), sp = barSpacing(ts), fb = Math.max(1, sp / 2), bw = Math.max(3, Math.round(sp * hr * 0.68)), rad = Math.min(2.2 * hr, bw * 0.34);
    ctx.save();
    for (let i = 0; i < bars.length; i += 1) {
      if (!S.sig[i]) continue;
      const x = ts.logicalToCoordinate(i), yO = S.series.priceToCoordinate(bars[i].open), yC = S.series.priceToCoordinate(bars[i].close); if (x == null || yO == null || yC == null) continue;
      const top = Math.min(yO, yC) * vr, bh = Math.max(2.5 * vr, Math.abs(yC - yO) * vr);
      if (fancy) {
        const cx = x * hr, left = cx - bw * 0.5;
        aFill(ctx, 0.26, pal.warn, () => capBarPath(ctx, left - 1.6 * hr, top - 1.6 * vr, bw + 3.2 * hr, bh + 3.2 * vr, rad + hr, true));
        aFill(ctx, 0.94, pal.dnMark, () => capBarPath(ctx, left, top, bw, bh, rad, true));
        aStroke(ctx, 0.96, pal.mfYellow, Math.max(1.5, 1.5 * hr), () => capBarPath(ctx, left, top, bw, bh, rad, true));
        aCircle(ctx, 0.96, pal.mfYellow, cx, top - 3.5 * vr, Math.max(1.8, 1.8 * hr));
      } else {
        const xn = ts.logicalToCoordinate(i + 1), xp = ts.logicalToCoordinate(i - 1);
        const l = xp != null ? (xp + x) / 2 : (xn != null ? x - (xn - x) / 2 : x - fb), r = xn != null ? (xn + x) / 2 : (xp != null ? x + (x - xp) / 2 : x + fb);
        const wpx = Math.max(2, Math.round((r - l) * hr * 0.92));
        ctx.fillStyle = pal.dnMark; ctx.fillRect(Math.round(x * hr) - Math.floor(wpx / 2), Math.round(top), wpx, Math.max(2, Math.round(bh)));
      }
    }
    ctx.restore();
  }, opts);
}

export function createSupertrendPrimitive(opts) {
  return makeBmPrimitive([
    ['normal', (ctx, S, pal, hr, vr, bm, ts) => { if (S.enabled !== false && Array.isArray(S.times)) drawSupertrendCraft(ctx, S, ts, pal, hr, vr, bm, !isCraft(S)); }],
    ['bottom', (ctx, S, pal, hr, vr, bm, ts) => { if (S.enabled !== false && isCraft(S) && Array.isArray(S.times)) drawSupertrendMoat(ctx, S, ts, pal, hr, vr, bm); }],
  ], opts);
}

export function createXdxrPrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    if (S.enabled === false || !S.events?.length) return;
    const r = Math.max(5, Math.round(7 * Math.min(hr, vr))), paneH = mainPaneH(S.chart, bm.height / vr), y = Math.round((paneH - 10) * vr); S._hitY = paneH - 10;
    ctx.save(); ctx.font = Math.max(8, Math.round(9 * vr)) + 'px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    S.events.forEach((ev) => { const x = ts.timeToCoordinate(ev.time); if (x != null) { const vx = Math.round(x * hr); aCircle(ctx, 1, pal.pPurple500, vx, y, r); ctx.fillStyle = pal.isDark ? pal.fgStrong : pal.accentOn; ctx.fillText('复', vx, y + Math.round(vr * 0.5)); } });
    ctx.restore();
  }, opts, null, (S) => ({
    hitTest(x, y) {
      if (S.enabled === false || !S.chart || !Array.isArray(S.events) || S._hitY == null || Math.abs(y - S._hitY) > 12) return null;
      const ts = S.chart.timeScale(); return S.events.find((ev) => { const ex = ts.timeToCoordinate(ev.time); return ex != null && Math.abs(x - ex) <= 10; }) || null;
    },
  }));
}

export function createBsFramePrimitive(opts) {
  return makeBmPrimitive([['top', (ctx, S, pal, hr, vr, bm, ts) => {
    if (S.enabled === false || !S.markers?.length) return;
    const hpr = hr || 1, vpr = vr || 1;
    paintCandleTradeMarkers(ctx, { markers: S.markers, barsByTime: S.barsByTime, ts, series: S.series, palette: pal, doc: S.doc, hr: hpr, vr: vpr, wCss: bm ? bm.width / hpr : 800, paneH: mainPaneH(S.chart, bm ? bm.height / vpr : 360) });
  }]], opts);
}

export { createDailyChipsCanvas, drawDailyChips } from './chips_render.js?v=0.9.72';
export { createStyledCandlesPrimitive, createTrendLinesPrimitive } from './candle_trend_render.js?v=0.9.72';
export { createBrickCraftPrimitive, createKdjCraftPrimitive, createSmoothLinesPrimitive } from './sub_render.js?v=0.9.72';
export { createBollCraftPrimitive };
export { createStructPrimitive } from './struct_render.js?v=0.9.72';
