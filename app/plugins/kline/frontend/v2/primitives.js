/**
 * K线 v2 LightweightCharts v5 图元库与右侧筹码画布（纯 ESM，零裸色值，Node 可导入）。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { amvStateRatio, classifyAmountSeries } from './indicators_calc.js?v=0.9.72';
import { capBarPath, drawDualCapBar, drawHollowCapBar, drawSmoothLineRuns, fillCapGrad } from './sub_render.js?v=0.9.72';
import { createBollCraftPrimitive, drawChanlunBackdrop, drawChanlunCraft, drawSupertrendCraft, drawSupertrendMoat } from './main_ind_render.js?v=0.9.72';
import { paintCandleTradeMarkers, resolveColor } from './overlay_lines.js?v=0.9.72';

const SUB_BAR_ALPHA = 0.70;
const getPal = (S) => S?.palette || readPalette(S?.doc);
const isCraft = (S) => S.style === 'glass' || S.style === 'vol';
const barSpacing = (ts) => { const a = ts.logicalToCoordinate(0), b = ts.logicalToCoordinate(1); return (a == null || b == null) ? 6 : Math.max(1, Math.abs(b - a)); };
const avgAmount = (bars) => { let s = 0, c = 0; (bars || []).forEach((b) => { if (b?.amount > 0) { s += b.amount; c += 1; } }); return c ? s / c : 0; };
const mainPaneH = (chart, fallback) => { try { const p0 = chart?.panes?.()?.[0]; if (p0?.getHeight?.() > 0) return p0.getHeight(); } catch {} return fallback; };

export { resolveColor };

function makeBmPrimitive(drawFn, initOpts, zOrder, bottomFn) {
  const S = { chart: null, series: null, requestUpdate: null, palette: null, doc: null, ...(initOpts || {}) };
  const req = () => { try { S.requestUpdate?.(); } catch {} };
  const wrap = (fn) => (t) => { const ts = S.chart?.timeScale?.(); if (S.series && ts) t.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => fn(ctx, S, getPal(S), hr, vr, bm, ts)); };
  const mk = (z, fn) => ({ zOrder: () => z, renderer: () => ({ draw: wrap(fn) }) });
  const views = bottomFn ? [mk(zOrder || 'normal', drawFn), mk('bottom', bottomFn)] : [mk(zOrder || 'normal', drawFn)];
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews: () => views, update(next) { if (next && typeof next === 'object') Object.assign(S, next); req(); },
    setPalette(pal) { S.palette = pal || null; req(); }, getState: () => S,
  };
}
const fillRectA = (ctx, x, y, w, h, col, alpha) => withCanvasAlpha(ctx, alpha, () => { ctx.fillStyle = col; ctx.fillRect(x, y, Math.max(1, w), Math.max(1, h)); });
const strokeRectA = (ctx, x, y, w, h, col, alpha) => withCanvasAlpha(ctx, alpha, () => { ctx.strokeStyle = col; ctx.strokeRect(x, y, Math.max(1, w), Math.max(1, h)); });
const strokeSeg = (ctx, x1, y1, x2, y2, col) => { ctx.strokeStyle = col; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); };
const fillDot = (ctx, x, y, r, col) => { ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); };
const triPath = (ctx, x, y, rx, ry, up) => { const s = up ? 1 : -1; ctx.beginPath(); ctx.moveTo(x, y - s * ry); ctx.lineTo(x - rx, y + s * ry * 0.65); ctx.lineTo(x + rx, y + s * ry * 0.65); ctx.closePath(); };
const drawPctTrap = (ctx, x0, y0, x1, y1, base, col, alpha) => withCanvasAlpha(ctx, alpha, () => { ctx.fillStyle = col; ctx.beginPath(); ctx.moveTo(x0, base); ctx.lineTo(x0, y0); ctx.lineTo(x1, y1); ctx.lineTo(x1, base); ctx.closePath(); ctx.fill(); });

// ---- 1. 成交额 5 色柱 + 虚拟量 ----
export function createAmountBarsPrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, _bm, ts) => {
    const bars = S.bars, y0 = Array.isArray(bars) && bars.length ? S.series.priceToCoordinate(0) : null; if (y0 == null) return;
    const classified = S.classified?.length === bars.length ? S.classified : classifyAmountSeries(bars, S.code || '');
    const bw = Math.max(1, Math.round(barSpacing(ts) * hr * 0.9)), base = Math.round(y0 * vr), half = Math.floor(bw / 2);
    const ypix = (v) => { const y = S.series.priceToCoordinate(v ?? 0); return y == null ? null : Math.round(y * vr); };
    const band = (x, hi, lo, col, ins = 0) => { const yH = ypix(hi), yL = ypix(lo); if (yH != null && yL != null) fillRectA(ctx, x + ins, Math.min(yH, yL), Math.max(1, bw - ins * 2), Math.abs(yL - yH), col, SUB_BAR_ALPHA); };
    const virt = S.virt || null, vProg = virt ? (virt.progress ?? virt.p) : null, fancy = isCraft(S), isVol = S.style === 'vol', avgA = isVol ? avgAmount(bars) : 0;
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
            withCanvasAlpha(ctx, 0.16, () => { ctx.fillStyle = pal.line2; capBarPath(ctx, left, yv, bw, vh, capR, true); ctx.fill(); });
            ctx.save(); ctx.setLineDash(dash);
            withCanvasAlpha(ctx, 0.85, () => { ctx.strokeStyle = pal.line2; ctx.lineWidth = lw; capBarPath(ctx, left + lw * 0.5, yv + lw * 0.5, Math.max(1, bw - lw), Math.max(1, vh - lw), Math.max(0, capR - lw * 0.5), true); ctx.stroke(); });
            ctx.restore();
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
      } else {
        if (cls.hollow) strokeRectA(ctx, left, top, bw, h, col, SUB_BAR_ALPHA); else fillRectA(ctx, left, top, bw, h, col, SUB_BAR_ALPHA);
        if (cls.topBandToken) band(left, v * 0.97, v * 0.80, pal[cls.topBandToken] || pal.amtRed);
      }
      const tIns = fancy ? lw : 0;
      if (cls.halfVol) band(left, v * 0.49, v * 0.51, pal.amtGray, tIns);
      if (cls.doubleVol && cls.prevAmount != null) band(left, cls.prevAmount * 1.02, cls.prevAmount, pal.amtRed, tIns);
      if (cls.doubleDoubleVol && cls.prevPrevAmount != null) band(left, cls.prevPrevAmount * 1.02, cls.prevPrevAmount, pal.amtRed, tIns);
    }
    ctx.restore();
  }, opts);
}

// ---- 2. 活跃市值染色 + 250日分位背景 ----
export function createAmvGradientPrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    const stops = [[0, pal.accent], [0.35, pal.cyan], [0.65, pal.warn], [1, pal.mfOrange]], mh = bm.height, fancy = isCraft(S);
    ctx.save();
    if (Array.isArray(S.pct) && S.pct.length && mh > 0) {
      let px = null, py = null;
      for (let i = 0; i < S.pct.length; i += 1) {
        const p = S.pct[i], lx = (p != null && Number.isFinite(p)) ? ts.logicalToCoordinate(i) : null;
        if (lx == null) { px = null; py = null; continue; }
        const x = lx * hr, y = mh * (1 - Math.max(0, Math.min(100, p)) / 100);
        if (px != null && S.pct[i - 1] != null) {
          const t = Math.max(0, Math.min(1, ((p + S.pct[i - 1]) * 0.5) / 100)), alpha = fancy ? (0.055 + t * 0.095) : (0.10 + t * 0.16);
          let lo = stops[0], hi = stops[stops.length - 1];
          for (let s = 1; s < stops.length; s += 1) if (t <= stops[s][0]) { lo = stops[s - 1]; hi = stops[s]; break; }
          const f = hi[0] > lo[0] ? Math.max(0, Math.min(1, (t - lo[0]) / (hi[0] - lo[0]))) : 0;
          if (f <= 0.02) drawPctTrap(ctx, px, py, x, y, mh, lo[1], alpha);
          else if (f >= 0.98) drawPctTrap(ctx, px, py, x, y, mh, hi[1], alpha);
          else { drawPctTrap(ctx, px, py, x, y, mh, lo[1], alpha * (1 - f)); drawPctTrap(ctx, px, py, x, y, mh, hi[1], alpha * f); }
        }
        px = x; py = y;
      }
    }
    if (Array.isArray(S.times) && Array.isArray(S.amv)) {
      const cUp = S.cUp || pal.up, cDown = S.cDown || pal.down;
      ctx.lineWidth = Math.max(1, Math.round(2 * hr)); ctx.lineJoin = 'round'; ctx.lineCap = 'round';
      for (let i = 1; i < S.times.length; i += 1) {
        const a = S.amv[i - 1], b = S.amv[i]; if (a == null || b == null) continue;
        let st = amvStateRatio(b, S.ma10?.[i], S.white?.[i]); if (st.t == null) st = amvStateRatio(a, S.ma10?.[i - 1], S.white?.[i - 1]); if (st.t == null) continue;
        const x1 = ts.timeToCoordinate(S.times[i - 1]), x2 = ts.timeToCoordinate(S.times[i]), y1 = S.series.priceToCoordinate(a), y2 = S.series.priceToCoordinate(b);
        if (x1 == null || x2 == null || y1 == null || y2 == null) continue;
        const p1x = Math.round(x1 * hr), p1y = Math.round(y1 * vr), p2x = Math.round(x2 * hr), p2y = Math.round(y2 * vr);
        if (st.t <= 0) strokeSeg(ctx, p1x, p1y, p2x, p2y, cDown);
        else if (st.t >= 1) strokeSeg(ctx, p1x, p1y, p2x, p2y, cUp);
        else { strokeSeg(ctx, p1x, p1y, p2x, p2y, cDown); withCanvasAlpha(ctx, st.t, () => strokeSeg(ctx, p1x, p1y, p2x, p2y, cUp)); }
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

// ---- 3. MACD 动态宽度柱 ----
export function createMacdHistPrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    const y0 = (Array.isArray(S.times) && Array.isArray(S.hist)) ? S.series.priceToCoordinate(0) : null; if (y0 == null) return;
    const bw = Math.max(1, Math.floor(barSpacing(ts) * hr)), y0r = Math.round(y0 * vr), fancy = isCraft(S), isVol = S.style === 'vol', bars = S.bars || [], avgA = isVol ? avgAmount(bars) : 0;
    ctx.save();
    if (fancy) withCanvasAlpha(ctx, 0.65, () => strokeSeg(ctx, 0, y0r + 0.5, bm.width, y0r + 0.5, pal.grid));
    for (let i = 0; i < S.times.length; i += 1) {
      const f = S.hist[i]; if (f == null || !Number.isFinite(f)) continue;
      const x = ts.timeToCoordinate(S.times[i]), yb = S.series.priceToCoordinate(f); if (x == null || yb == null) continue;
      const prev = i > 0 ? S.dif?.[i - 1] : null, cur = S.dif?.[i], cross = prev != null && cur != null && ((prev < 0 && cur > 0) || (prev > 0 && cur < 0));
      const w = Math.max(1, Math.floor(Math.max(1, bw * (cross ? 0.88 : (fancy ? 0.48 : 0.32))) / 2) * 2), ybr = Math.round(yb * vr);
      if (fancy) {
        const exp = Math.abs(f) >= (i > 0 && S.hist[i - 1] != null ? Math.abs(S.hist[i - 1]) : 0), relV = (isVol && avgA > 0 && bars[i]?.amount > 0) ? (bars[i].amount / avgA) : 1;
        fillCapGrad(ctx, Math.round(x * hr) - Math.floor(w / 2), Math.min(y0r, ybr), w, Math.abs(ybr - y0r), Math.min(1.6 * hr, w * 0.42), f >= 0, f >= 0 ? pal.up : pal.down, exp ? (isVol && relV >= 1.25 ? 0.94 : 0.86) : 0.46, exp ? 0.30 : 0.18);
      } else fillRectA(ctx, Math.round(x * hr) - Math.floor(w / 2), Math.min(y0r, ybr), w, Math.abs(ybr - y0r), f >= 0 ? pal.up : pal.down, 0.85);
    }
    if (fancy && Array.isArray(S.dif) && Array.isArray(S.dea)) {
      const n = S.times.length;
      for (let i = 0; i < n - 1; i += 1) {
        const d0 = S.dif[i], e0 = S.dea[i], d1 = S.dif[i + 1], e1 = S.dea[i + 1]; if (d0 == null || e0 == null || d1 == null || e1 == null) continue;
        const x0 = ts.logicalToCoordinate(i), x1 = ts.logicalToCoordinate(i + 1), yd0 = S.series.priceToCoordinate(d0), ye0 = S.series.priceToCoordinate(e0), yd1 = S.series.priceToCoordinate(d1), ye1 = S.series.priceToCoordinate(e1);
        if (x0 != null && x1 != null && yd0 != null && ye0 != null && yd1 != null && ye1 != null) withCanvasAlpha(ctx, 0.07, () => { ctx.fillStyle = (d0 + d1) >= (e0 + e1) ? pal.up : pal.down; ctx.beginPath(); ctx.moveTo(x0 * hr, yd0 * vr); ctx.lineTo(x1 * hr, yd1 * vr); ctx.lineTo(x1 * hr, ye1 * vr); ctx.lineTo(x0 * hr, ye0 * vr); ctx.closePath(); ctx.fill(); });
      }
      drawSmoothLineRuns(ctx, S.dif, n, 0, n - 1, ts, S.series, hr, vr, pal.accent, 0.90, 1.35, { orbR: 1.6, bmW: bm.width, isDark: pal.isDark });
      drawSmoothLineRuns(ctx, S.dea, n, 0, n - 1, ts, S.series, hr, vr, pal.warn, 0.80, 1.2, { orbR: 1.5, bmW: bm.width, isDark: pal.isDark });
    }
    ctx.restore();
  }, opts);
}

// ---- 5. 缠论全要素图元 ----
export function createChanlunPrimitive(opts) {
  const has = (a) => Array.isArray(a) && a.length > 0;
  const ready = (S, ts) => {
    if (!has(S.times) || S.enabled === false) return null;
    const showPens = S.showPens !== false && has(S.pens), showSegs = S.showSegs !== false && has(S.segs);
    return (!has(S.merges) && !has(S.fractals) && !has(S.bands) && !has(S.boxes) && !showPens && !showSegs && !has(S.bspSeg) && !has(S.bspPen)) ? null : { showPens, showSegs, slot: barSpacing(ts) };
  };
  return makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    const r = ready(S, ts); if (!r) return;
    if (isCraft(S)) return drawChanlunCraft(ctx, S, ts, pal, hr, vr, bm, r.slot);
    const { showPens, showSegs, slot } = r;
    const xOf = (idx) => { const t = S.times[idx]; return t == null ? null : ts.timeToCoordinate(t); }, yOf = (p) => S.series.priceToCoordinate(p);
    const rectOf = (sI, eI, pA, pB) => { const x0 = xOf(sI), x1 = xOf(eI), yT = yOf(pA), yB = yOf(pB); return (x0 != null && x1 != null && yT != null && yB != null) ? [Math.round(Math.min(x0, x1) * hr), Math.round(Math.min(yT, yB) * vr), Math.max(1, Math.round(Math.abs(x1 - x0) * hr)), Math.max(1, Math.round(Math.abs(yB - yT) * vr))] : null; };
    ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
    if (has(S.merges)) {
      const hw = Math.min(Math.max(2, Math.min(30, Number(S.mergeWidth) || 14)) / 2, slot * 0.45);
      S.merges.forEach((mg) => { const x0 = xOf(mg.s), x1 = xOf(mg.e), yh = yOf(mg.hi), yl = yOf(mg.lo); if (x0 != null && x1 != null && yh != null && yl != null) fillRectA(ctx, Math.round((Math.min(x0, x1) - hw) * hr), Math.round(Math.min(yh, yl) * vr), Math.max(2, Math.round((Math.abs(x1 - x0) + hw * 2) * hr)), Math.round(Math.abs(yl - yh) * vr), mg.dir === 1 ? pal.up : pal.down, 0.14); });
    }
    if (has(S.bands)) S.bands.forEach((bd) => {
      const rc = rectOf(bd.s, bd.e, bd.vah, bd.val); if (!rc) return;
      const [bx, by, bw, bh] = rc, bCol = bd.dir === 1 ? pal.up : pal.down, conf = bd.confirmed !== false;
      fillRectA(ctx, bx, by, bw, bh, bCol, conf ? 0.055 : 0.032);
      ctx.save(); if (!conf) ctx.setLineDash([Math.round(3 * hr), Math.round(3 * hr)]);
      strokeRectA(ctx, bx + 0.5, by + 0.5, Math.max(1, bw - 1), Math.max(1, bh - 1), bCol, conf ? 0.2 : 0.14); ctx.restore();
      const py = yOf(bd.poc); if (py != null) { ctx.save(); ctx.setLineDash([Math.round(4 * hr), Math.round(3 * hr)]); withCanvasAlpha(ctx, conf ? 0.55 : 0.38, () => strokeSeg(ctx, bx, Math.round(py * vr), bx + bw, Math.round(py * vr), bCol)); ctx.restore(); }
    });
    if (has(S.boxes)) S.boxes.forEach((b) => {
      const rc = rectOf(b.s, b.e, b.zg, b.zd); if (!rc) return;
      const [bx, by, bw, bh] = rc, col = b.kind === 'seg' ? pal.chanBox : pal.down;
      fillRectA(ctx, bx, by, bw, bh, col, 0.07); strokeRectA(ctx, bx + 0.5, by + 0.5, Math.max(1, bw - 1), Math.max(1, bh - 1), col, 0.55);
    });
    const drawChains = (list, col, lw) => {
      ctx.save(); ctx.lineWidth = Math.max(1, Math.round(lw * hr));
      list.forEach((u) => { const x0 = xOf(u.startIdx), x1 = xOf(u.endIdx), y0 = yOf(u.startPrice), y1 = yOf(u.endPrice); if (x0 == null || x1 == null || y0 == null || y1 == null) return; const pend = u.confirmed === false || u.tentative === true; ctx.setLineDash(pend ? [Math.round(4 * hr), Math.round(3 * hr)] : []); withCanvasAlpha(ctx, pend ? 0.72 : 1, () => strokeSeg(ctx, Math.round(x0 * hr), Math.round(y0 * vr), Math.round(x1 * hr), Math.round(y1 * vr), col)); });
      ctx.restore();
    };
    if (showPens) drawChains(S.pens, pal.chanPen, 1.2); if (showSegs) drawChains(S.segs, pal.chanSeg, 2);
    if (has(S.fractals)) {
      const fr = Math.max(2.4, Math.min(5, slot * 0.34));
      S.fractals.forEach((fc) => { const fx = xOf(fc.i), fy = yOf(fc.price); if (fx == null || fy == null) return; const isTop = fc.kind === 'top'; withCanvasAlpha(ctx, fc.confirmed ? 1 : 0.45, () => { ctx.fillStyle = isTop ? pal.up : pal.down; triPath(ctx, fx * hr, (isTop ? fy - fr * 1.2 : fy + fr * 1.2) * vr, fr * hr, fr * vr, !isTop); ctx.fill(); }); });
    }
    const drawBsp = (list) => {
      if (!has(list)) return;
      ctx.font = `bold ${Math.max(9, Math.round(9 * Math.min(hr, vr)))}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      list.forEach((ev) => {
        const ex = xOf(ev.i), ey = yOf(ev.price); if (ex == null || ey == null) return;
        const isBuy = ev.side === 'buy', bcol = isBuy ? pal.up : pal.down, br = Math.max(2.4, Math.min(4.5, slot * 0.3)), pend = ev.confirmed === false, cx = ex * hr, cy = (isBuy ? ey + br * 1.8 : ey - br * 1.8) * vr;
        withCanvasAlpha(ctx, pend ? 0.92 : 1, () => {
          ctx.fillStyle = bcol; ctx.strokeStyle = bcol; ctx.lineWidth = Math.max(1, Math.round(hr * 1.1));
          triPath(ctx, cx, cy, br * hr, br * vr, isBuy); if (pend) ctx.stroke(); else ctx.fill();
          const txt = ev.kind + (ev.left ? '左' : '右') + (pend ? '?' : ''), tw = (ctx.measureText ? ctx.measureText(txt).width : txt.length * 7 * hr) + 6 * hr, th = 11 * vr, ty = (isBuy ? ey + br * 2.4 : ey - br * 2.4 - 11) * vr;
          fillRectA(ctx, Math.round(cx - tw / 2), Math.round(ty), Math.round(tw), Math.round(th), pal.card2, 0.92);
          if (pend) { ctx.save(); ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(2 * hr))]); ctx.strokeRect(Math.round(cx - tw / 2) + 0.5, Math.round(ty) + 0.5, Math.max(1, Math.round(tw) - 1), Math.max(1, Math.round(th) - 1)); ctx.restore(); }
          ctx.fillStyle = bcol; ctx.fillText(txt, Math.round(cx), Math.round(ty + th * 0.55));
        });
      });
    };
    drawBsp(S.bspSeg); drawBsp(S.bspPen); ctx.restore();
  }, opts, 'normal', (ctx, S, pal, hr, vr, bm, ts) => { const r = isCraft(S) ? ready(S, ts) : null; if (r) drawChanlunBackdrop(ctx, S, ts, pal, hr, vr, bm, r.slot); });
}

// ---- 6. 动能K / 超级趋势 / 复权 / 买卖点 ----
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
        withCanvasAlpha(ctx, 0.26, () => { ctx.fillStyle = pal.warn; capBarPath(ctx, left - 1.6 * hr, top - 1.6 * vr, bw + 3.2 * hr, bh + 3.2 * vr, rad + hr, true); ctx.fill(); });
        withCanvasAlpha(ctx, 0.94, () => { ctx.fillStyle = pal.dnMark; capBarPath(ctx, left, top, bw, bh, rad, true); ctx.fill(); });
        withCanvasAlpha(ctx, 0.96, () => { ctx.strokeStyle = pal.mfYellow; ctx.lineWidth = Math.max(1.5, 1.5 * hr); capBarPath(ctx, left, top, bw, bh, rad, true); ctx.stroke(); });
        withCanvasAlpha(ctx, 0.96, () => fillDot(ctx, cx, top - 3.5 * vr, Math.max(1.8, 1.8 * hr), pal.mfYellow));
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
  return makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    if (S.enabled === false || !Array.isArray(S.times)) return;
    if (isCraft(S)) return drawSupertrendCraft(ctx, S, ts, pal, hr, vr, bm);
    const alpha = S.alpha == null ? 1 : Math.max(0.05, Math.min(1, Number(S.alpha) || 1));
    ctx.save();
    if (Array.isArray(S.segments)) {
      ctx.lineWidth = Math.max(1, Math.round(1.5 * hr)); ctx.lineJoin = 'round'; ctx.lineCap = 'round';
      S.segments.forEach((seg) => withCanvasAlpha(ctx, alpha, () => {
        ctx.strokeStyle = seg.dir === 1 ? pal.down : pal.up; ctx.beginPath(); let on = false;
        for (let i = seg.from; i <= seg.to; i += 1) {
          const v = seg.values[i], t = S.times[i], x = (v != null && t != null) ? ts.timeToCoordinate(t) : null, y = x != null ? S.series.priceToCoordinate(v) : null;
          if (x == null || y == null) { on = false; continue; }
          if (!on) { ctx.moveTo(Math.round(x * hr), Math.round(y * vr)); on = true; } else ctx.lineTo(Math.round(x * hr), Math.round(y * vr));
        }
        ctx.stroke();
      }));
    }
    if (Array.isArray(S.dots)) {
      const r = Math.max(2, Math.round(2.6 * Math.min(hr, vr)));
      S.dots.forEach((d) => { const t = d.time ?? S.times[d.i], x = (t != null && d.price != null) ? ts.timeToCoordinate(t) : null, y = x != null ? S.series.priceToCoordinate(d.price) : null; if (x != null && y != null) fillDot(ctx, Math.round(x * hr), Math.round((d.dir === 1 ? y + 10 : y - 10) * vr), r, d.dir === 1 ? pal.up : pal.down); });
    }
    ctx.restore();
  }, opts, 'normal', (ctx, S, pal, hr, vr, bm, ts) => { if (S.enabled !== false && isCraft(S) && Array.isArray(S.times)) drawSupertrendMoat(ctx, S, ts, pal, hr, vr, bm); });
}

export function createXdxrPrimitive(opts) {
  const prim = makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    if (S.enabled === false || !Array.isArray(S.events) || !S.events.length) return;
    const r = Math.max(5, Math.round(7 * Math.min(hr, vr))), paneH = mainPaneH(S.chart, bm.height / vr), y = Math.round((paneH - 10) * vr); S._hitY = paneH - 10;
    ctx.save(); ctx.font = Math.max(8, Math.round(9 * vr)) + 'px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    S.events.forEach((ev) => { const x = ts.timeToCoordinate(ev.time); if (x != null) { const vx = Math.round(x * hr); fillDot(ctx, vx, y, r, pal.pPurple500); ctx.fillStyle = pal.isDark ? pal.fgStrong : pal.accentOn; ctx.fillText('复', vx, y + Math.round(vr * 0.5)); } });
    ctx.restore();
  }, opts);
  prim.hitTest = (x, y) => {
    const S = prim.getState(); if (S.enabled === false || !S.chart || !Array.isArray(S.events) || S._hitY == null || Math.abs(y - S._hitY) > 12) return null;
    const ts = S.chart.timeScale(); for (const ev of S.events) { const ex = ts.timeToCoordinate(ev.time); if (ex != null && Math.abs(x - ex) <= 10) return ev; } return null;
  };
  return prim;
}

export function createBsFramePrimitive(opts) {
  return makeBmPrimitive((ctx, S, pal, hr, vr, bm, ts) => {
    if (S.enabled === false || !Array.isArray(S.markers) || !S.markers.length) return;
    const hpr = hr || 1, vpr = vr || 1;
    paintCandleTradeMarkers(ctx, { markers: S.markers, barsByTime: S.barsByTime, ts, series: S.series, palette: pal, doc: S.doc, hr: hpr, vr: vpr, wCss: bm ? bm.width / hpr : 800, paneH: mainPaneH(S.chart, bm ? bm.height / vpr : 360) });
  }, opts, 'top');
}

export { createDailyChipsCanvas, drawDailyChips } from './chips_render.js?v=0.9.72';
export { createStyledCandlesPrimitive, createTrendLinesPrimitive } from './candle_trend_render.js?v=0.9.72';
export { createBrickCraftPrimitive, createKdjCraftPrimitive, createSmoothLinesPrimitive } from './sub_render.js?v=0.9.72';
export { createBollCraftPrimitive };
