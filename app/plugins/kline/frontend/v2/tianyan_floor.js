/**
 * K线 v2 主图底部「天眼地平线」高质感图元（纯 ESM，零裸色值，零 shadowBlur，Node 可导入）。
 */
import { withCanvasAlpha } from './theme.js?v=0.9.72';
import {
  aCircle, aFill, aStroke, aText, clamp, drawOrb, getPal, makePrimitive, quadTo, strokeLine, subCurve, visibleBounds,
} from './candle_trend_render.js?v=0.9.72';

const finite = (v) => (v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);

export function computeHorizonEma(values, period = 12) {
  const arr = Array.isArray(values) ? values : [], out = new Array(arr.length).fill(null);
  const k = 2 / (Math.max(2, Math.floor(Number(period) || 12)) + 1);
  let ema = null;
  for (let i = 0; i < arr.length; i += 1) {
    const v = finite(arr[i]);
    if (v != null) { ema = ema === null ? v : (ema + k * (v - ema)); out[i] = ema; }
  }
  return out;
}

export function detectTopDivergenceFlags(bars, values, ema, activeKind, lookback = 15) {
  const arr = Array.isArray(bars) ? bars : [], vals = Array.isArray(values) ? values : [];
  const n = Math.min(arr.length, vals.length), flags = new Array(n).fill(false);
  if (activeKind !== 'l2' || n <= lookback) return flags;
  const lb = Math.max(5, Math.floor(Number(lookback) || 15));
  for (let i = lb; i < n; i += 1) {
    const cNow = finite(arr[i]?.close), cPrev = finite(arr[i - lb]?.close), vNow = finite(vals[i]), vPrev = finite(vals[i - lb]);
    const eNow = Array.isArray(ema) ? finite(ema[i]) : null;
    if (cNow == null || cPrev == null || !(cPrev > 0) || vNow == null || vPrev == null || (cNow / cPrev - 1) < 0.05) continue;
    let hi = -Infinity, lo = Infinity;
    for (let j = i - lb; j <= i; j += 1) {
      const bj = arr[j], h = finite(bj?.high ?? bj?.close), l = finite(bj?.low ?? bj?.close);
      if (h != null && h > hi) hi = h;
      if (l != null && l < lo) lo = l;
    }
    if (hi > lo && (cNow - lo) / (hi - lo) < 0.35) continue;
    if (vNow < vPrev - 0.12 && (eNow == null || vNow < eNow)) flags[i] = true;
  }
  return flags;
}

export function computeFloorBandGeometry(bmH, vr = 1) {
  const h = Number(bmH) || 0, r = Math.max(0.5, Number(vr) || 1);
  if (h < 110 * r) return null;
  const floorY = h - 2 * r, bandH = clamp(h * 0.155, 34 * r, 72 * r), bandTop = floorY - bandH;
  return { floorY, bandH, bandTop, yTop: bandTop + bandH * 0.10, yBot: floorY - Math.max(4 * r, bandH * 0.12) };
}

export function mapVisibleFloorRuns(values, ema, bars, n, i0, i1, ts, hr, vr, bmH, activeKind) {
  const geom = computeFloorBandGeometry(bmH, vr), empty = { geom, runs: [], emaRuns: [], byIdx: Object.create(null), lastPt: null };
  if (!geom || !n || i1 < i0 || !ts) return empty;
  let vMin = Infinity, vMax = -Infinity;
  const upd = (x) => { if (x != null) { if (x < vMin) vMin = x; if (x > vMax) vMax = x; } };
  for (let i = i0; i <= i1 && i < n; i += 1) { upd(finite(values?.[i])); upd(finite(ema?.[i])); }
  if (!Number.isFinite(vMin) || !Number.isFinite(vMax)) return empty;
  const span = vMax - vMin, mapY = (v) => (span < 1e-9 ? geom.yTop + (geom.yBot - geom.yTop) * 0.55 : geom.yBot - ((v - vMin) / span) * (geom.yBot - geom.yTop));
  const divs = detectTopDivergenceFlags(bars, values, ema, activeKind, 15), runs = [], emaRuns = [], byIdx = Object.create(null);
  let cur = [], curE = [], lastPt = null;
  const flush = () => { if (cur.length) { runs.push(cur); cur = []; } };
  const flushE = () => { if (curE.length) { emaRuns.push(curE); curE = []; } };
  for (let i = i0; i <= i1 && i < n; i += 1) {
    const lx = ts.logicalToCoordinate(i); if (lx == null) { flush(); flushE(); continue; }
    const x = lx * hr, v = finite(values?.[i]), ev = finite(ema?.[i]);
    if (ev != null) curE.push({ i, x, y: mapY(ev), v: ev }); else flushE();
    if (v != null) {
      const prevV = finite(values?.[Math.max(0, i - 3)]);
      const pt = { i, x, y: mapY(v), v, slope: prevV != null ? (v - prevV) : 0, div: !!divs[i] };
      cur.push(pt); byIdx[i] = pt; lastPt = pt;
    } else flush();
  }
  flush(); flushE();
  return { geom, runs, emaRuns, byIdx, lastPt };
}

function traceSmoothRun(ctx, run) {
  ctx.beginPath(); ctx.moveTo(run[0].x, run[0].y);
  for (let k = 1; k < run.length - 1; k += 1) quadTo(ctx, run[k].x, run[k].y, (run[k].x + run[k + 1].x) * 0.5, (run[k].y + run[k + 1].y) * 0.5);
  ctx.lineTo(run[run.length - 1].x, run[run.length - 1].y);
}

export function fillBelowRun(ctx, run, floorY, col, alpha) {
  if (!run || run.length < 2 || !(alpha > 0.002)) return;
  let yMin = floorY;
  for (let k = 0; k < run.length; k += 1) if (run[k].y < yMin) yMin = run[k].y;
  let fill = col;
  if (typeof ctx.createLinearGradient === 'function' && floorY > yMin + 1) {
    fill = ctx.createLinearGradient(0, yMin, 0, floorY); fill.addColorStop(0, col); fill.addColorStop(1, 'transparent');
  }
  aFill(ctx, alpha, fill, () => { traceSmoothRun(ctx, run); ctx.lineTo(run[run.length - 1].x, floorY); ctx.lineTo(run[0].x, floorY); ctx.closePath(); });
}

const strokeSimpleRun = (ctx, run, col, a, lw) => { if (run?.length >= 2 && a > 0.002) aStroke(ctx, a, col, lw, () => traceSmoothRun(ctx, run)); };
const fmtCompactVal = (v, isL2) => {
  const n = finite(v); if (n == null) return '';
  if (isL2) return (n > 0 ? '+' : '') + n.toFixed(2);
  const a = Math.abs(n);
  return a >= 1e8 ? (n / 1e8).toFixed(1) + '亿' : (a >= 1e4 ? (n / 1e4).toFixed(0) + '万' : n.toFixed(0));
};

export function createTianyanFloorPrimitive(opts) {
  const init = Object.assign({ enabled: false, style: 'glass', activeKind: 'kline', values: [], bars: [], fallbackReason: '', intradayPatched: false, hoverIdx: null }, opts || {});
  return makePrimitive((S) => [{
    zOrder: () => 'bottom',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series || !S.enabled) return;
        const ts = S.chart.timeScale(); if (!ts) return;
        const pal = getPal(S), vals = Array.isArray(S.values) ? S.values : [], n = vals.length;
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          const geom = computeFloorBandGeometry(bm.height, vr); if (!geom) return;
          ctx.save();
          if (S.activeKind === 'unavailable') {
            ctx.font = `${Math.max(9, Math.round(9.5 * vr))}px sans-serif`; ctx.textAlign = 'right'; ctx.textBaseline = 'bottom';
            aText(ctx, 0.52, pal.dim, `天眼·L2 不可用（${S.fallbackReason || '暂无数据'}）`, bm.width - 8 * hr, geom.floorY - 5 * vr);
            ctx.restore(); return;
          }
          const [i0, i1] = visibleBounds(ts, n);
          const mapped = (n && i1 >= i0) ? mapVisibleFloorRuns(vals, computeHorizonEma(vals, 12), S.bars, n, i0, i1, ts, hr, vr, bm.height, S.activeKind) : null;
          if (!mapped?.runs.length) { ctx.restore(); return; }

          const fancy = S.style !== 'classic', isL2 = S.activeKind === 'l2';
          const spineCol = isL2 ? pal.purple : pal.up, fillCol = isL2 ? pal.pPurple : pal.up, ghostCol = isL2 ? pal.pPurple500 : pal.up;
          withCanvasAlpha(ctx, 0.32, () => { ctx.lineWidth = Math.max(0.5, 0.75 * vr); strokeLine(ctx, 0, Math.round(geom.floorY) + 0.5, bm.width, Math.round(geom.floorY) + 0.5, pal.grid); });
          ctx.lineCap = 'round'; ctx.lineJoin = 'round';
          if (fancy) mapped.emaRuns.forEach((er) => { fillBelowRun(ctx, er, geom.floorY, ghostCol, pal.isDark ? 0.042 : 0.032); strokeSimpleRun(ctx, er, ghostCol, pal.isDark ? 0.18 : 0.15, Math.max(0.7, 0.75 * hr)); });
          const mistA = fancy ? (isL2 ? (pal.isDark ? 0.115 : 0.085) : (pal.isDark ? 0.085 : 0.065)) : 0.05;
          mapped.runs.forEach((run) => {
            fillBelowRun(ctx, run, geom.floorY, fillCol, mistA);
            if (run.length < 2) return;
            if (!fancy) { strokeSimpleRun(ctx, run, spineCol, 0.65, Math.max(1, 1.15 * hr)); return; }
            for (let k = 0; k < run.length - 1; k += 1) {
              const p = run[k], f = Math.pow(clamp(p.x / Math.max(1, bm.width), 0, 1), 1.35), rising = p.slope >= 0;
              const a = rising ? (0.30 + f * 0.42) : (0.20 + f * 0.24), lw = (rising ? (0.95 + f * 0.72) : (0.85 + f * 0.45)) * hr;
              if (p.div) {
                aStroke(ctx, 0.18, pal.warn, lw + 2.4 * hr, () => subCurve(ctx, run, k));
                aStroke(ctx, 0.64, pal.warn, lw, () => subCurve(ctx, run, k));
                if (k === 0 || !run[k - 1].div) aCircle(ctx, 0.88, pal.warn, p.x, p.y, Math.max(1.5, 1.9 * hr));
              } else {
                if (rising && f > 0.55) aStroke(ctx, a * 0.15, spineCol, lw + 2.0 * hr, () => subCurve(ctx, run, k));
                aStroke(ctx, a, spineCol, lw, () => subCurve(ctx, run, k));
              }
            }
          });

          const lastPt = mapped.lastPt, hoverPt = S.hoverIdx != null ? mapped.byIdx[S.hoverIdx] : null;
          if (fancy && lastPt && lastPt.x <= bm.width + 8) drawOrb(ctx, lastPt.x, lastPt.y, 1.75 * hr, lastPt.div ? pal.warn : spineCol, pal.isDark);
          if (hoverPt) {
            const hCol = hoverPt.div ? pal.warn : spineCol;
            withCanvasAlpha(ctx, 0.26, () => { ctx.lineWidth = Math.max(1, hr); strokeLine(ctx, hoverPt.x, hoverPt.y + 3 * vr, hoverPt.x, geom.floorY, hCol); });
            aCircle(ctx, 0.86, hCol, hoverPt.x, hoverPt.y, Math.max(2.2, 2.8 * hr), Math.max(1, 1.2 * hr));
            aCircle(ctx, 0.94, hCol, hoverPt.x, hoverPt.y, Math.max(1, 1.1 * hr));
          }
          const ap = hoverPt || lastPt;
          if (ap) {
            const arrow = ap.slope > 1e-6 ? '↗' : (ap.slope < -1e-6 ? '↘' : '→'), vTxt = fmtCompactVal(ap.v, isL2);
            const baseTxt = `${isL2 ? '天眼·L2' : '天眼·K线'}${(!isL2 && S.fallbackReason) ? (' · ' + S.fallbackReason) : ''} ${arrow}${vTxt ? ' ' + vTxt : ''}`;
            const rx = bm.width - 8 * hr, ry = geom.floorY - 5 * vr;
            ctx.font = `${Math.max(9, Math.round(9.5 * vr))}px sans-serif`; ctx.textAlign = 'right'; ctx.textBaseline = 'bottom';
            let off = 0;
            if (ap.div) { const divTxt = ' · 顶背离'; off = ctx.measureText ? ctx.measureText(divTxt).width : 38 * hr; aText(ctx, 0.78, pal.warn, divTxt, rx, ry); }
            aText(ctx, 0.58, spineCol, baseTxt, rx - off, ry);
          }
          ctx.restore();
        });
      },
    }),
  }], init, (S, req) => ({
    setHover(idx) {
      const next = (idx != null && Number.isFinite(Number(idx))) ? Number(idx) : null;
      if (S.hoverIdx !== next) { S.hoverIdx = next; if (S.enabled) req(); }
    },
  }));
}
