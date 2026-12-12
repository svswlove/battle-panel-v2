/**
 * K线 v2 LightweightCharts v5 图元库与右侧筹码画布（纯 ESM，零裸色值，Node 可导入）。
 * 所有透明叠层均经 theme.js::withCanvasAlpha 控制，绝不手拼透明色字符串。
 */

import { COLOR_TOKENS, readCssToken, readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { amvStateRatio, classifyAmountSeries } from './indicators_calc.js?v=0.9.72';
import { capBarPath, drawSmoothLineRuns, fillCapGrad } from './sub_render.js?v=0.9.72';
import { createBollCraftPrimitive, drawChanlunBackdrop, drawChanlunCraft, drawSupertrendCraft, drawSupertrendMoat } from './main_ind_render.js?v=0.9.72';

const SUB_BAR_ALPHA = 0.70;
const TOKEN_TO_KEY = Object.create(null);
Object.keys(COLOR_TOKENS).forEach((k) => { TOKEN_TO_KEY[COLOR_TOKENS[k]] = k; });

const getPal = (S) => (S && S.palette) || readPalette(S && S.doc);

/** 将主题键名或 CSS 变量引用解析为 Canvas/LC 可直接消费的具体颜色值。 */
export function resolveColor(raw, pal, doc) {
  const p = pal || readPalette(doc);
  if (!raw) return p.fg;
  if (Object.prototype.hasOwnProperty.call(p, raw) && typeof p[raw] === 'string') return p[raw];
  const s = String(raw).trim();
  const m = /^var\(\s*(--[\w-]+)\s*(?:,([^)]+))?\)$/.exec(s);
  if (!m) return s;
  const key = TOKEN_TO_KEY[m[1]];
  if (key && p[key]) return p[key];
  const d = doc || (typeof document !== 'undefined' ? document : null);
  const win = d ? (d.defaultView || (typeof window !== 'undefined' ? window : null)) : null;
  if (d && d.documentElement && win && typeof win.getComputedStyle === 'function') {
    const resolved = readCssToken(win.getComputedStyle(d.documentElement), m[1]);
    if (resolved) return resolved;
  }
  return p.fg;
}

function barSpacing(ts) {
  const a = ts.logicalToCoordinate(0); const b = ts.logicalToCoordinate(1);
  return (a == null || b == null) ? 6 : Math.max(1, Math.abs(b - a));
}

const isCraft = (S) => S.style === 'glass' || S.style === 'vol';
function makeBasePrimitive(drawFn, initOpts, zOrder, bottomFn) {
  const S = Object.assign({ chart: null, series: null, requestUpdate: null, palette: null, doc: null }, initOpts || {});
  const mk = (z, fn) => ({ zOrder: () => z, renderer: () => ({ draw: (t) => { if (S.chart && S.series) fn(t, S); } }) });
  const views = bottomFn ? [mk(zOrder || 'normal', drawFn), mk('bottom', bottomFn)] : [mk(zOrder || 'normal', drawFn)];
  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews() { return views; },
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* 忽略 */ } } },
    setPalette(pal) { S.palette = pal || null; if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) { /* 忽略 */ } } },
    getState() { return S; },
  };
}
function fillRectA(ctx, x, y, w, h, col, alpha) { withCanvasAlpha(ctx, alpha, () => { ctx.fillStyle = col; ctx.fillRect(x, y, Math.max(1, w), Math.max(1, h)); }); }
function strokeRectA(ctx, x, y, w, h, col, alpha) { withCanvasAlpha(ctx, alpha, () => { ctx.strokeStyle = col; ctx.strokeRect(x, y, Math.max(1, w), Math.max(1, h)); }); }
function strokeSeg(ctx, x1, y1, x2, y2, col) { ctx.strokeStyle = col; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); }
function triPath(ctx, x, y, rx, ry, up) {
  ctx.beginPath();
  if (up) { ctx.moveTo(x, y - ry); ctx.lineTo(x - rx, y + ry * 0.65); ctx.lineTo(x + rx, y + ry * 0.65); }
  else { ctx.moveTo(x, y + ry); ctx.lineTo(x - rx, y - ry * 0.65); ctx.lineTo(x + rx, y - ry * 0.65); }
  ctx.closePath();
}
function drawPctTrap(ctx, x0, y0, x1, y1, base, col, alpha) {
  withCanvasAlpha(ctx, alpha, () => {
    ctx.fillStyle = col; ctx.beginPath(); ctx.moveTo(x0, base); ctx.lineTo(x0, y0); ctx.lineTo(x1, y1); ctx.lineTo(x1, base); ctx.closePath(); ctx.fill();
  });
}

// ================================================================ 1. 成交额 5 色柱 + 虚拟量

export function createAmountBarsPrimitive(opts) {
  return makeBasePrimitive((target, S) => {
    const bars = S.bars; const ts = S.chart.timeScale();
    if (!ts || !Array.isArray(bars) || !bars.length) return;
    const pal = getPal(S);
    const classified = (S.classified && S.classified.length === bars.length) ? S.classified : classifyAmountSeries(bars, S.code || '');
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      const y0 = S.series.priceToCoordinate(0); if (y0 == null) return;
      const bw = Math.max(1, Math.round(barSpacing(ts) * hr * 0.9));
      const base = Math.round(y0 * vr); const half = Math.floor(bw / 2);
      const ypix = (v) => { const y = S.series.priceToCoordinate(v == null ? 0 : v); return y == null ? null : Math.round(y * vr); };
      const band = (x, hi, lo, col) => { const yH = ypix(hi); const yL = ypix(lo); if (yH != null && yL != null) fillRectA(ctx, x, Math.min(yH, yL), bw, Math.abs(yL - yH), col, SUB_BAR_ALPHA); };
      const virt = S.virt || null; const vProg = virt ? (virt.progress != null ? virt.progress : virt.p) : null;
      const fancy = S.style === 'glass' || S.style === 'vol'; const isVol = S.style === 'vol';
      let avgA = 0; if (isVol) { let s = 0; let c = 0; bars.forEach((b) => { if (b?.amount > 0) { s += b.amount; c += 1; } }); avgA = c ? s / c : 0; }
      const capR = Math.min(2 * hr, bw * 0.36);
      ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
      for (let i = 0; i < bars.length; i += 1) {
        const b = bars[i]; const x = ts.timeToCoordinate(b.time); if (x == null) continue;
        const left = Math.round(x * hr) - half; const v = b.amount == null ? 0 : b.amount;
        const top = ypix(v); if (top == null) continue;
        const h = Math.max(1, base - top);
        if (virt && i === virt.idx && v > 0 && vProg > 0.02 && vProg < 0.999) {
          const yv = ypix(virt.estimatedAmount != null ? virt.estimatedAmount : (v / vProg));
          if (yv != null && yv < top - 1) {
            fillRectA(ctx, left, yv, bw, base - yv, pal.line2, 0.16);
            ctx.save(); ctx.setLineDash([Math.max(2, Math.round(3 * hr)), Math.max(2, Math.round(3 * hr))]);
            strokeRectA(ctx, left, yv, bw, base - yv, pal.line2, 0.85); ctx.restore();
          }
        }
        const cls = classified[i]; const col = pal[cls.token] || pal.amtGreen;
        if (cls.hollow) strokeRectA(ctx, left, top, bw, h, col, SUB_BAR_ALPHA);
        else if (fancy) fillCapGrad(ctx, left, top, bw, h, capR, true, col, isVol ? (avgA > 0 && v >= avgA * 1.3 ? 0.90 : 0.50) : 0.78, 0.24);
        else fillRectA(ctx, left, top, bw, h, col, SUB_BAR_ALPHA);
        if (cls.topBandToken) band(left, v * 0.97, v * 0.80, pal[cls.topBandToken] || pal.amtRed);
        if (cls.halfVol) band(left, v * 0.49, v * 0.51, pal.amtGray);
        if (cls.doubleVol && cls.prevAmount != null) band(left, cls.prevAmount * 1.02, cls.prevAmount, pal.amtRed);
        if (cls.doubleDoubleVol && cls.prevPrevAmount != null) band(left, cls.prevPrevAmount * 1.02, cls.prevPrevAmount, pal.amtRed);
      }
      ctx.restore();
    });
  }, opts);
}

// ---- 2. 活跃市值染色 + 250日分位背景 ----
export function createAmvGradientPrimitive(opts) {
  return makeBasePrimitive((target, S) => {
    const ts = S.chart.timeScale(); if (!ts) return;
    const pal = getPal(S);
    const stops = [[0.00, pal.accent], [0.35, pal.cyan], [0.65, pal.warn], [1.00, pal.mfOrange]];
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
      const mh = bm.height; const fancy = S.style === 'glass' || S.style === 'vol';
      ctx.save();
      if (Array.isArray(S.pct) && S.pct.length && mh > 0) {
        const yPct = (p) => mh * (1 - Math.max(0, Math.min(100, p)) / 100);
        let px = null; let py = null;
        for (let i = 0; i < S.pct.length; i += 1) {
          const p = S.pct[i]; const lx = (p != null && Number.isFinite(p)) ? ts.logicalToCoordinate(i) : null;
          if (lx == null) { px = null; py = null; continue; }
          const x = lx * hr; const y = yPct(p);
          if (px != null && S.pct[i - 1] != null) {
            const t = Math.max(0, Math.min(1, ((p + S.pct[i - 1]) * 0.5) / 100));
            const alpha = fancy ? (0.055 + t * 0.095) : (0.10 + t * 0.16);
            let lo = stops[0]; let hi = stops[stops.length - 1];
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
        const cUp = S.cUp || pal.up; const cDown = S.cDown || pal.down;
        ctx.lineWidth = Math.max(1, Math.round(2 * hr)); ctx.lineJoin = 'round'; ctx.lineCap = 'round';
        for (let i = 1; i < S.times.length; i += 1) {
          const a = S.amv[i - 1]; const b = S.amv[i]; if (a == null || b == null) continue;
          let st = amvStateRatio(b, S.ma10 && S.ma10[i], S.white && S.white[i]);
          if (st.t == null) st = amvStateRatio(a, S.ma10 && S.ma10[i - 1], S.white && S.white[i - 1]);
          if (st.t == null) continue;
          const x1 = ts.timeToCoordinate(S.times[i - 1]); const x2 = ts.timeToCoordinate(S.times[i]);
          const y1 = S.series.priceToCoordinate(a); const y2 = S.series.priceToCoordinate(b);
          if (x1 == null || x2 == null || y1 == null || y2 == null) continue;
          const p1x = Math.round(x1 * hr); const p1y = Math.round(y1 * vr); const p2x = Math.round(x2 * hr); const p2y = Math.round(y2 * vr);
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
    });
  }, opts);
}

// ---- 3. 主力动向柱 + 主买细柱 ----
export function createMfBarsPrimitive(opts) {
  return makeBasePrimitive((target, S) => {
    const ts = S.chart.timeScale(); if (!ts) return;
    const pal = getPal(S);
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
      ctx.save();
      if (S.note) {
        withCanvasAlpha(ctx, 0.65, () => {
          ctx.fillStyle = pal.dim; ctx.font = Math.max(9, Math.round(12 * Math.min(hr, vr))) + 'px sans-serif';
          ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
          ctx.fillText(S.note, Math.round(bm.width / 2), Math.round(bm.height / 2));
        });
        ctx.restore(); return;
      }
      const y0 = S.series.priceToCoordinate(0);
      if (!Array.isArray(S.times) || y0 == null) { ctx.restore(); return; }
      const sp = barSpacing(ts); const fancy = S.style === 'glass' || S.style === 'vol'; const isVol = S.style === 'vol';
      const mw = Math.max(1, Math.round(sp * hr * (fancy ? 0.78 : 0.82))); const tw = Math.max(1, Math.round(sp * hr * (fancy ? 0.28 : 0.34)));
      const mHalf = Math.floor(mw / 2); const tHalf = Math.floor(tw / 2); const y0r = Math.round(y0 * vr);
      const mvArr = S.mainVals || []; const bvArr = S.buyVals || []; const bars = S.bars || [];
      let avgA = 0; if (isVol && bars.length) { let s = 0; let c = 0; bars.forEach((b) => { if (b?.amount > 0) { s += b.amount; c += 1; } }); avgA = c ? s / c : 0; }
      if (fancy) withCanvasAlpha(ctx, 0.65, () => strokeSeg(ctx, 0, y0r + 0.5, bm.width, y0r + 0.5, pal.grid));
      for (let i = 0; i < S.times.length; i += 1) {
        const x = ts.timeToCoordinate(S.times[i]); if (x == null) continue;
        const cx = Math.round(x * hr); const mv = mvArr[i];
        const relV = (isVol && avgA > 0 && bars[i]?.amount > 0) ? (bars[i].amount / avgA) : 1;
        if (mv != null && Number.isFinite(mv)) {
          const ym = S.series.priceToCoordinate(mv);
          if (ym != null) {
            const top = Math.round(Math.min(ym, y0) * vr); const bh = Math.round(Math.abs(y0 - ym) * vr);
            if (fancy) fillCapGrad(ctx, cx - mHalf, top, mw, bh, Math.min(2 * hr, mw * 0.35), mv >= 0, mv >= 0 ? pal.up : pal.down, isVol ? (relV >= 1.25 ? 0.90 : 0.54) : 0.80, 0.24);
            else fillRectA(ctx, cx - mHalf, top, mw, bh, mv >= 0 ? pal.up : pal.down, SUB_BAR_ALPHA);
          }
        }
        const bv = bvArr[i];
        if (bv != null && Number.isFinite(bv)) {
          const yb = S.series.priceToCoordinate(bv);
          if (yb != null) {
            const top = Math.round(Math.min(yb, y0) * vr); const bh = Math.max(1, Math.round(Math.abs(y0 - yb) * vr));
            if (fancy) fillCapGrad(ctx, cx - tHalf, top, tw, bh, Math.min(1.4 * hr, tw * 0.45), bv >= 0, pal.mfYellow, 0.86, 0.42);
            else { ctx.fillStyle = pal.mfYellow; ctx.fillRect(cx - tHalf, top, tw, bh); }
          }
        }
      }
      ctx.restore();
    });
  }, opts);
}

// ---- 4. MACD 动态宽度柱 ----
export function createMacdHistPrimitive(opts) {
  return makeBasePrimitive((target, S) => {
    const ts = S.chart.timeScale(); if (!ts || !Array.isArray(S.times) || !Array.isArray(S.hist)) return;
    const pal = getPal(S);
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
      const y0 = S.series.priceToCoordinate(0); if (y0 == null) return;
      const bw = Math.max(1, Math.floor(barSpacing(ts) * hr)); const y0r = Math.round(y0 * vr);
      const fancy = S.style === 'glass' || S.style === 'vol'; const isVol = S.style === 'vol'; const bars = S.bars || [];
      let avgA = 0; if (isVol && bars.length) { let s = 0; let c = 0; bars.forEach((b) => { if (b?.amount > 0) { s += b.amount; c += 1; } }); avgA = c ? s / c : 0; }
      ctx.save();
      if (fancy) withCanvasAlpha(ctx, 0.65, () => strokeSeg(ctx, 0, y0r + 0.5, bm.width, y0r + 0.5, pal.grid));
      for (let i = 0; i < S.times.length; i += 1) {
        const f = S.hist[i]; if (f == null || !Number.isFinite(f)) continue;
        const x = ts.timeToCoordinate(S.times[i]); const yb = S.series.priceToCoordinate(f);
        if (x == null || yb == null) continue;
        const prev = i > 0 && S.dif ? S.dif[i - 1] : null; const cur = S.dif ? S.dif[i] : null;
        const cross = prev != null && cur != null && ((prev < 0 && cur > 0) || (prev > 0 && cur < 0));
        const w = Math.max(1, Math.floor(Math.max(1, bw * (cross ? 0.88 : (fancy ? 0.48 : 0.32))) / 2) * 2);
        const ybr = Math.round(yb * vr);
        if (fancy) {
          const prevH = i > 0 && S.hist[i - 1] != null ? Math.abs(S.hist[i - 1]) : 0; const exp = Math.abs(f) >= prevH;
          const relV = (isVol && avgA > 0 && bars[i]?.amount > 0) ? (bars[i].amount / avgA) : 1;
          fillCapGrad(ctx, Math.round(x * hr) - Math.floor(w / 2), Math.min(y0r, ybr), w, Math.abs(ybr - y0r), Math.min(1.6 * hr, w * 0.42), f >= 0, f >= 0 ? pal.up : pal.down, exp ? (isVol && relV >= 1.25 ? 0.94 : 0.86) : 0.46, exp ? 0.30 : 0.18);
        } else fillRectA(ctx, Math.round(x * hr) - Math.floor(w / 2), Math.min(y0r, ybr), w, Math.abs(ybr - y0r), f >= 0 ? pal.up : pal.down, 0.85);
      }
      if (fancy && Array.isArray(S.dif) && Array.isArray(S.dea)) {
        const n = S.times.length;
        for (let i = 0; i < n - 1; i += 1) {
          const d0 = S.dif[i]; const e0 = S.dea[i]; const d1 = S.dif[i + 1]; const e1 = S.dea[i + 1];
          if (d0 == null || e0 == null || d1 == null || e1 == null) continue;
          const x0 = ts.logicalToCoordinate(i); const x1 = ts.logicalToCoordinate(i + 1);
          const yd0 = S.series.priceToCoordinate(d0); const ye0 = S.series.priceToCoordinate(e0);
          const yd1 = S.series.priceToCoordinate(d1); const ye1 = S.series.priceToCoordinate(e1);
          if (x0 == null || x1 == null || yd0 == null || ye0 == null || yd1 == null || ye1 == null) continue;
          withCanvasAlpha(ctx, 0.07, () => {
            ctx.fillStyle = (d0 + d1) >= (e0 + e1) ? pal.up : pal.down;
            ctx.beginPath(); ctx.moveTo(x0 * hr, yd0 * vr); ctx.lineTo(x1 * hr, yd1 * vr); ctx.lineTo(x1 * hr, ye1 * vr); ctx.lineTo(x0 * hr, ye0 * vr); ctx.closePath(); ctx.fill();
          });
        }
        drawSmoothLineRuns(ctx, S.dif, n, 0, n - 1, ts, S.series, hr, vr, pal.accent, 0.90, 1.35, { orbR: 1.6, bmW: bm.width, isDark: pal.isDark });
        drawSmoothLineRuns(ctx, S.dea, n, 0, n - 1, ts, S.series, hr, vr, pal.warn, 0.80, 1.2, { orbR: 1.5, bmW: bm.width, isDark: pal.isDark });
      }
      ctx.restore();
    });
  }, opts);
}

// ---- 5. 缠论全要素图元 ----
export function createChanlunPrimitive(opts) {
  const ready = (S) => {
    const ts = S.chart.timeScale(); if (!ts || !Array.isArray(S.times) || !S.times.length || S.enabled === false) return null;
    const has = (a) => Array.isArray(a) && a.length > 0;
    const showPens = S.showPens !== false && has(S.pens); const showSegs = S.showSegs !== false && has(S.segs);
    if (!has(S.merges) && !has(S.fractals) && !has(S.bands) && !has(S.boxes) && !showPens && !showSegs && !has(S.bspSeg) && !has(S.bspPen)) return null;
    return { ts, has, showPens, showSegs, slot: barSpacing(ts), pal: getPal(S) };
  };
  return makeBasePrimitive((target, S) => {
    const r = ready(S); if (!r) return;
    const { ts, has, showPens, showSegs, slot, pal } = r;
    if (isCraft(S)) { target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => drawChanlunCraft(ctx, S, ts, pal, hr, vr, bm, slot)); return; }
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      const xOf = (idx) => { const t = S.times[idx]; return t == null ? null : ts.timeToCoordinate(t); };
      const yOf = (p) => S.series.priceToCoordinate(p);
      ctx.save(); ctx.lineWidth = Math.max(1, Math.round(hr));
      if (has(S.merges)) {
        const hw = Math.min(Math.max(2, Math.min(30, Number(S.mergeWidth) || 14)) / 2, slot * 0.45);
        S.merges.forEach((mg) => {
          const x0 = xOf(mg.s); const x1 = xOf(mg.e); const yh = yOf(mg.hi); const yl = yOf(mg.lo);
          if (x0 != null && x1 != null && yh != null && yl != null) {
            fillRectA(ctx, Math.round((Math.min(x0, x1) - hw) * hr), Math.round(Math.min(yh, yl) * vr),
              Math.max(2, Math.round((Math.abs(x1 - x0) + hw * 2) * hr)), Math.round(Math.abs(yl - yh) * vr), mg.dir === 1 ? pal.up : pal.down, 0.14);
          }
        });
      }
      if (has(S.bands)) {
        S.bands.forEach((bd) => {
          const x0 = xOf(bd.s); const x1 = xOf(bd.e); const yT = yOf(bd.vah); const yB = yOf(bd.val);
          if (x0 == null || x1 == null || yT == null || yB == null) return;
          const bCol = bd.dir === 1 ? pal.up : pal.down; const conf = bd.confirmed !== false;
          const bx = Math.round(Math.min(x0, x1) * hr); const bw = Math.max(1, Math.round(Math.abs(x1 - x0) * hr));
          const by = Math.round(Math.min(yT, yB) * vr); const bh = Math.max(1, Math.round(Math.abs(yB - yT) * vr));
          fillRectA(ctx, bx, by, bw, bh, bCol, conf ? 0.055 : 0.032);
          ctx.save(); if (!conf) ctx.setLineDash([Math.round(3 * hr), Math.round(3 * hr)]);
          strokeRectA(ctx, bx + 0.5, by + 0.5, Math.max(1, bw - 1), Math.max(1, bh - 1), bCol, conf ? 0.2 : 0.14); ctx.restore();
          const py = yOf(bd.poc);
          if (py != null) {
            ctx.save(); ctx.setLineDash([Math.round(4 * hr), Math.round(3 * hr)]);
            withCanvasAlpha(ctx, conf ? 0.55 : 0.38, () => strokeSeg(ctx, bx, Math.round(py * vr), bx + bw, Math.round(py * vr), bCol));
            ctx.restore();
          }
        });
      }
      if (has(S.boxes)) {
        S.boxes.forEach((b) => {
          const x0 = xOf(b.s); const x1 = xOf(b.e); const yT = yOf(b.zg); const yB = yOf(b.zd);
          if (x0 == null || x1 == null || yT == null || yB == null) return;
          const col = b.kind === 'seg' ? pal.chanBox : pal.down;
          const bx = Math.round(Math.min(x0, x1) * hr); const bw = Math.max(1, Math.round(Math.abs(x1 - x0) * hr));
          const by = Math.round(Math.min(yT, yB) * vr); const bh = Math.max(1, Math.round(Math.abs(yB - yT) * vr));
          fillRectA(ctx, bx, by, bw, bh, col, 0.07); strokeRectA(ctx, bx + 0.5, by + 0.5, Math.max(1, bw - 1), Math.max(1, bh - 1), col, 0.55);
        });
      }
      const drawChains = (list, col, lw) => {
        ctx.save(); ctx.lineWidth = Math.max(1, Math.round(lw * hr));
        list.forEach((u) => {
          const x0 = xOf(u.startIdx); const x1 = xOf(u.endIdx); const y0 = yOf(u.startPrice); const y1 = yOf(u.endPrice);
          if (x0 == null || x1 == null || y0 == null || y1 == null) return;
          const pend = u.confirmed === false || u.tentative === true;
          ctx.setLineDash(pend ? [Math.round(4 * hr), Math.round(3 * hr)] : []);
          withCanvasAlpha(ctx, pend ? 0.72 : 1, () => strokeSeg(ctx, Math.round(x0 * hr), Math.round(y0 * vr), Math.round(x1 * hr), Math.round(y1 * vr), col));
        });
        ctx.restore();
      };
      if (showPens) drawChains(S.pens, pal.chanPen, 1.2);
      if (showSegs) drawChains(S.segs, pal.chanSeg, 2);
      if (has(S.fractals)) {
        const fr = Math.max(2.4, Math.min(5, slot * 0.34));
        S.fractals.forEach((fc) => {
          const fx = xOf(fc.i); const fy = yOf(fc.price); if (fx == null || fy == null) return;
          const isTop = fc.kind === 'top';
          withCanvasAlpha(ctx, fc.confirmed ? 1 : 0.45, () => {
            ctx.fillStyle = isTop ? pal.up : pal.down;
            triPath(ctx, fx * hr, (isTop ? fy - fr * 1.2 : fy + fr * 1.2) * vr, fr * hr, fr * vr, !isTop); ctx.fill();
          });
        });
      }
      const drawBsp = (list) => {
        if (!has(list)) return;
        ctx.font = 'bold ' + Math.max(9, Math.round(9 * Math.min(hr, vr))) + 'px sans-serif';
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        list.forEach((ev) => {
          const ex = xOf(ev.i); const ey = yOf(ev.price); if (ex == null || ey == null) return;
          const isBuy = ev.side === 'buy'; const bcol = isBuy ? pal.up : pal.down;
          const br = Math.max(2.4, Math.min(4.5, slot * 0.3)); const pend = ev.confirmed === false;
          const cx = ex * hr; const cy = (isBuy ? ey + br * 1.8 : ey - br * 1.8) * vr;
          withCanvasAlpha(ctx, pend ? 0.92 : 1, () => {
            ctx.fillStyle = bcol; ctx.strokeStyle = bcol; ctx.lineWidth = Math.max(1, Math.round(hr * 1.1));
            triPath(ctx, cx, cy, br * hr, br * vr, isBuy); if (pend) ctx.stroke(); else ctx.fill();
            const txt = ev.kind + (ev.left ? '左' : '右') + (pend ? '?' : '');
            const tw = (ctx.measureText ? ctx.measureText(txt).width : txt.length * 7 * hr) + 6 * hr;
            const th = 11 * vr; const ty = (isBuy ? ey + br * 2.4 : ey - br * 2.4 - 11) * vr;
            fillRectA(ctx, Math.round(cx - tw / 2), Math.round(ty), Math.round(tw), Math.round(th), pal.card2, 0.92);
            if (pend) {
              ctx.save(); ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(2 * hr))]);
              ctx.strokeRect(Math.round(cx - tw / 2) + 0.5, Math.round(ty) + 0.5, Math.max(1, Math.round(tw) - 1), Math.max(1, Math.round(th) - 1));
              ctx.restore();
            }
            ctx.fillStyle = bcol; ctx.fillText(txt, Math.round(cx), Math.round(ty + th * 0.55));
          });
        });
      };
      drawBsp(S.bspSeg); drawBsp(S.bspPen); ctx.restore();
    });
  }, opts, 'normal', (target, S) => {
    if (!isCraft(S)) return;
    const r = ready(S); if (r) target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => drawChanlunBackdrop(ctx, S, r.ts, r.pal, hr, vr, bm, r.slot));
  });
}

// ---- 6. 多空博弈：强博弈锚点（呼吸云已由琉璃丝带统一承担） ----
export function createBgBandsPrimitive(opts) {
  return makeBasePrimitive((target, S) => {
    const ts = S.chart.timeScale(); const bars = S.bars;
    if (S.enabled === false || S.showAnchors === false || !ts || !Array.isArray(bars) || !bars.length || !Array.isArray(S.climaxes)) return;
    const pal = getPal(S);
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
      const r = Math.max(2.2, 2.5 * hr);
      ctx.save();
      for (let i = 0; i < bars.length; i += 1) {
        const dir = S.climaxes[i]; if (!dir) continue;
        const x = ts.logicalToCoordinate(i); if (x == null) continue;
        const bx = x * hr; if (bx < -20 || bx > bm.width + 20) continue;
        const py = S.series.priceToCoordinate(dir > 0 ? bars[i].low : bars[i].high); if (py == null) continue;
        const cy = (py + (dir > 0 ? 6.5 : -6.5)) * vr; const col = dir > 0 ? pal.up : pal.down;
        withCanvasAlpha(ctx, 0.24, () => { ctx.fillStyle = col; ctx.beginPath(); ctx.arc(bx, cy, r * 1.9, 0, Math.PI * 2); ctx.fill(); });
        withCanvasAlpha(ctx, 0.94, () => { ctx.fillStyle = col; ctx.beginPath(); ctx.arc(bx, cy, r, 0, Math.PI * 2); ctx.fill(); });
      }
      ctx.restore();
    });
  }, opts, 'bottom');
}

// ---- 7. 动能K / 超级趋势 / 复权 / 买卖点 ----
export function createDongnengPrimitive(opts) {
  return makeBasePrimitive((target, S) => {
    const ts = S.chart.timeScale(); const bars = S.bars;
    if (S.enabled === false || !ts || !Array.isArray(bars) || !Array.isArray(S.sig)) return;
    const pal = getPal(S); const fancy = S.style === 'glass' || S.style === 'vol';
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      const sp = barSpacing(ts); const fb = Math.max(1, sp / 2);
      const bw = Math.max(3, Math.round(sp * hr * 0.68)); const rad = Math.min(2.2 * hr, bw * 0.34);
      ctx.save();
      for (let i = 0; i < bars.length; i += 1) {
        if (!S.sig[i]) continue;
        const x = ts.logicalToCoordinate(i); if (x == null) continue;
        const yO = S.series.priceToCoordinate(bars[i].open); const yC = S.series.priceToCoordinate(bars[i].close);
        if (yO == null || yC == null) continue;
        const top = Math.min(yO, yC) * vr; const bh = Math.max(2.5 * vr, Math.abs(yC - yO) * vr);
        if (fancy) {
          const cx = x * hr; const left = cx - bw * 0.5;
          withCanvasAlpha(ctx, 0.26, () => { ctx.fillStyle = pal.warn; capBarPath(ctx, left - 1.6 * hr, top - 1.6 * vr, bw + 3.2 * hr, bh + 3.2 * vr, rad + hr, true); ctx.fill(); });
          withCanvasAlpha(ctx, 0.94, () => { ctx.fillStyle = pal.dnMark; capBarPath(ctx, left, top, bw, bh, rad, true); ctx.fill(); });
          withCanvasAlpha(ctx, 0.96, () => { ctx.strokeStyle = pal.mfYellow; ctx.lineWidth = Math.max(1.5, 1.5 * hr); capBarPath(ctx, left, top, bw, bh, rad, true); ctx.stroke(); });
          withCanvasAlpha(ctx, 0.96, () => { ctx.fillStyle = pal.mfYellow; ctx.beginPath(); ctx.arc(cx, top - 3.5 * vr, Math.max(1.8, 1.8 * hr), 0, Math.PI * 2); ctx.fill(); });
        } else {
          const xn = ts.logicalToCoordinate(i + 1); const xp = ts.logicalToCoordinate(i - 1);
          const l = xp != null ? (xp + x) / 2 : (xn != null ? x - (xn - x) / 2 : x - fb);
          const r = xn != null ? (xn + x) / 2 : (xp != null ? x + (x - xp) / 2 : x + fb);
          const wpx = Math.max(2, Math.round((r - l) * hr * 0.92));
          ctx.fillStyle = pal.dnMark; ctx.fillRect(Math.round(x * hr) - Math.floor(wpx / 2), Math.round(top), wpx, Math.max(2, Math.round(bh)));
        }
      }
      ctx.restore();
    });
  }, opts);
}

export function createSupertrendPrimitive(opts) {
  return makeBasePrimitive((target, S) => {
    const ts = S.chart.timeScale(); if (S.enabled === false || !ts || !Array.isArray(S.times)) return;
    const pal = getPal(S);
    if (isCraft(S)) { target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => drawSupertrendCraft(ctx, S, ts, pal, hr, vr, bm)); return; }
    const alpha = S.alpha == null ? 1 : Math.max(0.05, Math.min(1, Number(S.alpha) || 1));
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      ctx.save();
      if (Array.isArray(S.segments)) {
        ctx.lineWidth = Math.max(1, Math.round(1.5 * hr)); ctx.lineJoin = 'round'; ctx.lineCap = 'round';
        S.segments.forEach((seg) => withCanvasAlpha(ctx, alpha, () => {
          ctx.strokeStyle = seg.dir === 1 ? pal.down : pal.up; ctx.beginPath(); let on = false;
          for (let i = seg.from; i <= seg.to; i += 1) {
            const v = seg.values[i]; const t = S.times[i];
            if (v == null || t == null) { on = false; continue; }
            const x = ts.timeToCoordinate(t); const y = S.series.priceToCoordinate(v);
            if (x == null || y == null) { on = false; continue; }
            if (!on) { ctx.moveTo(Math.round(x * hr), Math.round(y * vr)); on = true; } else ctx.lineTo(Math.round(x * hr), Math.round(y * vr));
          }
          ctx.stroke();
        }));
      }
      if (Array.isArray(S.dots)) {
        const r = Math.max(2, Math.round(2.6 * Math.min(hr, vr)));
        S.dots.forEach((d) => {
          const t = d.time != null ? d.time : S.times[d.i]; if (t == null || d.price == null) return;
          const x = ts.timeToCoordinate(t); const y = S.series.priceToCoordinate(d.price);
          if (x == null || y == null) return;
          ctx.fillStyle = d.dir === 1 ? pal.up : pal.down;
          ctx.beginPath(); ctx.arc(Math.round(x * hr), Math.round((d.dir === 1 ? y + 10 : y - 10) * vr), r, 0, Math.PI * 2); ctx.fill();
        });
      }
      ctx.restore();
    });
  }, opts, 'normal', (target, S) => {
    if (S.enabled === false || !isCraft(S)) return;
    const ts = S.chart.timeScale(); if (ts && Array.isArray(S.times)) target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => drawSupertrendMoat(ctx, S, ts, getPal(S), hr, vr, bm));
  });
}

export function createXdxrPrimitive(opts) {
  const prim = makeBasePrimitive((target, S) => {
    const ts = S.chart.timeScale(); if (S.enabled === false || !ts || !Array.isArray(S.events) || !S.events.length) return;
    const pal = getPal(S);
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
      const r = Math.max(5, Math.round(7 * Math.min(hr, vr)));
      let paneH = bm.height / vr;
      try { const p0 = S.chart.panes()[0]; if (p0 && p0.getHeight && p0.getHeight() > 0) paneH = p0.getHeight(); } catch (e) { /* 忽略 */ }
      const y = Math.round((paneH - 10) * vr); S._hitY = paneH - 10;
      ctx.save(); ctx.font = Math.max(8, Math.round(9 * vr)) + 'px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      S.events.forEach((ev) => {
        const x = ts.timeToCoordinate(ev.time); if (x == null) return;
        const vx = Math.round(x * hr);
        ctx.fillStyle = pal.pPurple500; ctx.beginPath(); ctx.arc(vx, y, r, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = pal.isDark ? pal.fgStrong : pal.accentOn; ctx.fillText('复', vx, y + Math.round(vr * 0.5));
      });
      ctx.restore();
    });
  }, opts);
  prim.hitTest = (x, y) => {
    const S = prim.getState();
    if (S.enabled === false || !S.chart || !Array.isArray(S.events) || S._hitY == null || Math.abs(y - S._hitY) > 12) return null;
    const ts = S.chart.timeScale();
    for (let i = 0; i < S.events.length; i += 1) { const ex = ts.timeToCoordinate(S.events[i].time); if (ex != null && Math.abs(x - ex) <= 10) return S.events[i]; }
    return null;
  };
  return prim;
}

export function createBsFramePrimitive(opts) {
  return makeBasePrimitive((target, S) => {
    const ts = S.chart.timeScale(); if (S.enabled === false || !ts || !Array.isArray(S.markers) || !S.markers.length) return;
    const pal = getPal(S);
    target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      const bw = Math.round(18 * hr); const bh = Math.round(15 * vr);
      ctx.save(); ctx.font = Math.max(9, Math.round(10.5 * vr)) + 'px sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineWidth = Math.max(1, Math.round(hr));
      S.markers.forEach((m) => {
        const x = ts.timeToCoordinate(m.time); const bar = S.barsByTime && S.barsByTime[m.time]; if (x == null || !bar) return;
        const yH = S.series.priceToCoordinate(bar.high); const yL = S.series.priceToCoordinate(bar.low);
        if (yH == null || yL == null) return;
        const isBuy = String(m.side || '').toUpperCase() === 'BUY'; const col = isBuy ? pal.up : pal.down;
        const cx = Math.round(x * hr); const cy = isBuy ? Math.round(yL * vr) + Math.round(bh * 0.9) : Math.round(yH * vr) - Math.round(bh * 0.9);
        ctx.setLineDash(m.mode === 'paper' ? [Math.round(3 * hr), Math.round(2 * hr)] : []);
        ctx.strokeStyle = col; ctx.strokeRect(cx - Math.floor(bw / 2), cy - Math.floor(bh / 2), bw, bh);
        ctx.fillStyle = col; ctx.fillText(m.text || (isBuy ? 'B' : 'S'), cx, cy + Math.round(vr * 0.5));
      });
      ctx.restore();
    });
  }, opts);
}

// ---- 8. 右侧日/周筹码叠加画布与高质感主/副图图元转口 ----
export { createDailyChipsCanvas, drawDailyChips } from './chips_render.js?v=0.9.72';
export { createStyledCandlesPrimitive, createTrendLinesPrimitive } from './candle_trend_render.js?v=0.9.72';
export { createBrickCraftPrimitive, createKdjCraftPrimitive, createSmoothLinesPrimitive } from './sub_render.js?v=0.9.72';
export { createBollCraftPrimitive };
