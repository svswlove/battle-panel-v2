/**
 * K线 v2 主图底部「天眼地平线」高质感图元（纯 ESM，零裸色值，零 shadowBlur，Node 可导入）。
 * 在主图底部 ~16.5% 独立大气层带内绘制：远山叠影（慢速 EMA 幽影）+ 下方丝绸流岚（永不向上遮罩）
 * + 斜率呼吸脊线 + 经回测验证的 L2 顶背离琥珀微光提示 + 十字线联动微环 + 右下角无打扰水印签。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { drawOrb } from './candle_trend_render.js?v=0.9.72';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const finite = (v) => (v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);
const getPal = (S) => (S && S.palette) || readPalette(S && S.doc);
const quadTo = (ctx, cx, cy, x, y) => { if (typeof ctx.quadraticCurveTo === 'function') ctx.quadraticCurveTo(cx, cy, x, y); else ctx.lineTo(x, y); };

function visibleBounds(ts, n) {
  if (!n) return [0, -1];
  const r = typeof ts.getVisibleLogicalRange === 'function' ? ts.getVisibleLogicalRange() : null;
  return (!r || !Number.isFinite(r.from) || !Number.isFinite(r.to))
    ? [0, n - 1]
    : [clamp(Math.floor(r.from) - 3, 0, n - 1), clamp(Math.ceil(r.to) + 3, 0, n - 1)];
}

/** 计算天眼地平线的慢速 EMA 序列（构成「远山叠影」背景山脊，纯函数）。 */
export function computeHorizonEma(values, period = 12) {
  const arr = Array.isArray(values) ? values : [];
  const n = arr.length;
  const out = new Array(n).fill(null);
  const p = Math.max(2, Math.floor(Number(period) || 12));
  const k = 2 / (p + 1);
  let ema = null;
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) continue;
    ema = ema === null ? v : (ema + k * (v - ema));
    out[i] = ema;
  }
  return out;
}

/** 识别经回测验证的 L2 波段顶背离微光区间（仅 L2 紫线生效，K 线红线严格静默，纯函数）。 */
export function detectTopDivergenceFlags(bars, values, ema, activeKind, lookback = 15) {
  const arr = Array.isArray(bars) ? bars : [];
  const vals = Array.isArray(values) ? values : [];
  const n = Math.min(arr.length, vals.length);
  const flags = new Array(n).fill(false);
  if (activeKind !== 'l2' || n <= lookback) return flags;
  const lb = Math.max(5, Math.floor(Number(lookback) || 15));
  for (let i = lb; i < n; i += 1) {
    const cNow = finite(arr[i] && arr[i].close);
    const cPrev = finite(arr[i - lb] && arr[i - lb].close);
    const vNow = finite(vals[i]);
    const vPrev = finite(vals[i - lb]);
    const eNow = Array.isArray(ema) ? finite(ema[i]) : null;
    if (cNow == null || cPrev == null || !(cPrev > 0) || vNow == null || vPrev == null) continue;
    if ((cNow / cPrev - 1) < 0.05) continue;
    let hi = -Infinity;
    let lo = Infinity;
    for (let j = i - lb; j <= i; j += 1) {
      const bj = arr[j];
      const h = finite(bj && (bj.high != null ? bj.high : bj.close));
      const l = finite(bj && (bj.low != null ? bj.low : bj.close));
      if (h != null && h > hi) hi = h;
      if (l != null && l < lo) lo = l;
    }
    const rng = hi - lo;
    if (rng > 0 && (cNow - lo) / rng < 0.35) continue;
    if (vNow < vPrev - 0.12 && (eNow == null || vNow < eNow)) flags[i] = true;
  }
  return flags;
}

/** 计算主图底部地平线带的几何边界（严格占底端 ~16.5%，过矮面板自动隐藏，纯函数）。 */
export function computeFloorBandGeometry(bmH, vr = 1) {
  const h = Number(bmH) || 0;
  const r = Math.max(0.5, Number(vr) || 1);
  if (h < 110 * r) return null;
  const floorY = h - 2 * r;
  const bandH = clamp(h * 0.155, 34 * r, 72 * r);
  const bandTop = floorY - bandH;
  const yTop = bandTop + bandH * 0.10;
  const yBot = floorY - Math.max(4 * r, bandH * 0.12);
  return { floorY, bandH, bandTop, yTop, yBot };
}

/** 将可见区间内的天眼序列与慢速 EMA 映射到主图底部带坐标，返回分段轨迹与索引查找表（纯函数）。 */
export function mapVisibleFloorRuns(values, ema, bars, n, i0, i1, ts, hr, vr, bmH, activeKind) {
  const geom = computeFloorBandGeometry(bmH, vr);
  if (!geom || !n || i1 < i0 || !ts) return { geom, runs: [], emaRuns: [], byIdx: Object.create(null), lastPt: null };
  let vMin = Infinity;
  let vMax = -Infinity;
  for (let i = i0; i <= i1 && i < n; i += 1) {
    const v = finite(values && values[i]);
    if (v != null) { if (v < vMin) vMin = v; if (v > vMax) vMax = v; }
    const ev = finite(ema && ema[i]);
    if (ev != null) { if (ev < vMin) vMin = ev; if (ev > vMax) vMax = ev; }
  }
  if (!Number.isFinite(vMin) || !Number.isFinite(vMax)) {
    return { geom, runs: [], emaRuns: [], byIdx: Object.create(null), lastPt: null };
  }
  const span = vMax - vMin;
  const flat = span < 1e-9;
  const mapY = (v) => (flat
    ? geom.yTop + (geom.yBot - geom.yTop) * 0.55
    : geom.yBot - ((v - vMin) / span) * (geom.yBot - geom.yTop));

  const divs = detectTopDivergenceFlags(bars, values, ema, activeKind, 15);
  const runs = [];
  const emaRuns = [];
  let cur = [];
  let curE = [];
  const byIdx = Object.create(null);
  let lastPt = null;

  for (let i = i0; i <= i1 && i < n; i += 1) {
    const lx = ts.logicalToCoordinate(i);
    if (lx == null) {
      if (cur.length) { runs.push(cur); cur = []; }
      if (curE.length) { emaRuns.push(curE); curE = []; }
      continue;
    }
    const x = lx * hr;
    const v = finite(values && values[i]);
    const ev = finite(ema && ema[i]);
    if (ev != null) curE.push({ i, x, y: mapY(ev), v: ev });
    else if (curE.length) { emaRuns.push(curE); curE = []; }

    if (v != null) {
      const prevV = finite(values && values[Math.max(0, i - 3)]);
      const slope = prevV != null ? (v - prevV) : 0;
      const pt = { i, x, y: mapY(v), v, slope, div: !!divs[i] };
      cur.push(pt);
      byIdx[i] = pt;
      lastPt = pt;
    } else if (cur.length) {
      runs.push(cur);
      cur = [];
    }
  }
  if (cur.length) runs.push(cur);
  if (curE.length) emaRuns.push(curE);
  return { geom, runs, emaRuns, byIdx, lastPt };
}

function traceSmoothAreaBelow(ctx, run, floorY) {
  const m = run.length;
  ctx.beginPath();
  ctx.moveTo(run[0].x, run[0].y);
  for (let k = 1; k < m - 1; k += 1) {
    quadTo(ctx, run[k].x, run[k].y, (run[k].x + run[k + 1].x) * 0.5, (run[k].y + run[k + 1].y) * 0.5);
  }
  ctx.lineTo(run[m - 1].x, run[m - 1].y);
  ctx.lineTo(run[m - 1].x, floorY);
  ctx.lineTo(run[0].x, floorY);
  ctx.closePath();
}

function fillBelowRun(ctx, run, floorY, col, alpha) {
  if (!run || run.length < 2 || !(alpha > 0.002)) return;
  let yMin = floorY;
  for (let k = 0; k < run.length; k += 1) if (run[k].y < yMin) yMin = run[k].y;
  let fill = col;
  if (typeof ctx.createLinearGradient === 'function' && floorY > yMin + 1) {
    const g = ctx.createLinearGradient(0, yMin, 0, floorY);
    g.addColorStop(0, col);
    g.addColorStop(1, 'transparent');
    fill = g;
  }
  withCanvasAlpha(ctx, alpha, () => {
    ctx.fillStyle = fill;
    traceSmoothAreaBelow(ctx, run, floorY);
    ctx.fill();
  });
}

function strokeSimpleRun(ctx, run, col, alpha, lw) {
  if (!run || run.length < 2 || !(alpha > 0.002)) return;
  withCanvasAlpha(ctx, alpha, () => {
    ctx.strokeStyle = col;
    ctx.lineWidth = lw;
    ctx.beginPath();
    ctx.moveTo(run[0].x, run[0].y);
    for (let k = 1; k < run.length - 1; k += 1) {
      quadTo(ctx, run[k].x, run[k].y, (run[k].x + run[k + 1].x) * 0.5, (run[k].y + run[k + 1].y) * 0.5);
    }
    ctx.lineTo(run[run.length - 1].x, run[run.length - 1].y);
    ctx.stroke();
  });
}

function subCurve(ctx, run, k) {
  const m = run.length;
  const p = run[k];
  const x0 = k === 0 ? run[0].x : (run[k - 1].x + p.x) * 0.5;
  const y0 = k === 0 ? run[0].y : (run[k - 1].y + p.y) * 0.5;
  const x1 = k === m - 2 ? run[m - 1].x : (p.x + run[k + 1].x) * 0.5;
  const y1 = k === m - 2 ? run[m - 1].y : (p.y + run[k + 1].y) * 0.5;
  ctx.beginPath();
  ctx.moveTo(x0, y0);
  if (m === 2) ctx.lineTo(run[1].x, run[1].y);
  else if (k === 0) ctx.lineTo(x1, y1);
  else quadTo(ctx, p.x, p.y, x1, y1);
}

function fmtCompactVal(v, isL2) {
  const n = finite(v);
  if (n == null) return '';
  if (isL2) return (n > 0 ? '+' : '') + n.toFixed(2);
  const a = Math.abs(n);
  if (a >= 1e8) return (n / 1e8).toFixed(1) + '亿';
  if (a >= 1e4) return (n / 1e4).toFixed(0) + '万';
  return n.toFixed(0);
}

/** 构造主图底部「天眼地平线」图元（zOrder='bottom'，零裸色值，零 K 线遮挡）。 */
export function createTianyanFloorPrimitive(opts) {
  const S = Object.assign({
    chart: null, series: null, requestUpdate: null, palette: null, doc: null,
    enabled: false, style: 'glass', activeKind: 'kline', values: [], bars: [],
    fallbackReason: '', intradayPatched: false, hoverIdx: null,
  }, opts || {});

  const views = [{
    zOrder: () => 'bottom',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series || !S.enabled) return;
        const ts = S.chart.timeScale();
        if (!ts) return;
        const pal = getPal(S);
        const vals = Array.isArray(S.values) ? S.values : [];
        const n = vals.length;
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          const geom = computeFloorBandGeometry(bm.height, vr);
          if (!geom) return;
          ctx.save();
          if (S.activeKind === 'unavailable') {
            ctx.font = `${Math.max(9, Math.round(9.5 * vr))}px sans-serif`;
            ctx.textAlign = 'right';
            ctx.textBaseline = 'bottom';
            withCanvasAlpha(ctx, 0.52, () => {
              ctx.fillStyle = pal.dim;
              ctx.fillText(`天眼·L2 不可用（${S.fallbackReason || '暂无数据'}）`, bm.width - 8 * hr, geom.floorY - 5 * vr);
            });
            ctx.restore();
            return;
          }
          if (!n) { ctx.restore(); return; }
          const [i0, i1] = visibleBounds(ts, n);
          if (i1 < i0) { ctx.restore(); return; }
          const ema = computeHorizonEma(vals, 12);
          const mapped = mapVisibleFloorRuns(vals, ema, S.bars, n, i0, i1, ts, hr, vr, bm.height, S.activeKind);
          if (!mapped.runs.length) { ctx.restore(); return; }

          const fancy = S.style !== 'classic';
          const isL2 = S.activeKind === 'l2';
          const spineCol = isL2 ? pal.purple : pal.up;
          const fillCol = isL2 ? pal.pPurple : pal.up;
          const ghostCol = isL2 ? pal.pPurple500 : pal.up;

          // 0. 极细地平基线微光
          withCanvasAlpha(ctx, 0.32, () => {
            ctx.strokeStyle = pal.grid;
            ctx.lineWidth = Math.max(0.5, 0.75 * vr);
            ctx.beginPath();
            ctx.moveTo(0, Math.round(geom.floorY) + 0.5);
            ctx.lineTo(bm.width, Math.round(geom.floorY) + 0.5);
            ctx.stroke();
          });

          // 1. 远山叠影（12期慢速 EMA 幽影，仅琉璃/量能质感绘制）
          if (fancy) {
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';
            const ghostFillA = pal.isDark ? 0.042 : 0.032;
            const ghostLineA = pal.isDark ? 0.18 : 0.15;
            for (let r = 0; r < mapped.emaRuns.length; r += 1) {
              fillBelowRun(ctx, mapped.emaRuns[r], geom.floorY, ghostCol, ghostFillA);
              strokeSimpleRun(ctx, mapped.emaRuns[r], ghostCol, ghostLineA, Math.max(0.7, 0.75 * hr));
            }
          }

          // 2. 流岚丝绸底影（严格向下至 floorY，永不向上遮罩）
          const mistA = fancy
            ? (isL2 ? (pal.isDark ? 0.115 : 0.085) : (pal.isDark ? 0.085 : 0.065))
            : 0.05;
          for (let r = 0; r < mapped.runs.length; r += 1) {
            fillBelowRun(ctx, mapped.runs[r], geom.floorY, fillCol, mistA);
          }

          // 3. 潮汐斜率呼吸脊线 + L2 顶背离琥珀微光
          ctx.lineCap = 'round';
          ctx.lineJoin = 'round';
          for (let r = 0; r < mapped.runs.length; r += 1) {
            const run = mapped.runs[r];
            if (run.length < 2) continue;
            if (!fancy) {
              strokeSimpleRun(ctx, run, spineCol, 0.65, Math.max(1, 1.15 * hr));
              continue;
            }
            for (let k = 0; k < run.length - 1; k += 1) {
              const p = run[k];
              const f = Math.pow(clamp(p.x / Math.max(1, bm.width), 0, 1), 1.35);
              const rising = p.slope >= 0;
              const a = rising ? (0.30 + f * 0.42) : (0.20 + f * 0.24);
              const lw = (rising ? (0.95 + f * 0.72) : (0.85 + f * 0.45)) * hr;
              if (p.div) {
                withCanvasAlpha(ctx, 0.18, () => {
                  ctx.strokeStyle = pal.warn;
                  ctx.lineWidth = lw + 2.4 * hr;
                  subCurve(ctx, run, k);
                  ctx.stroke();
                });
                withCanvasAlpha(ctx, 0.64, () => {
                  ctx.strokeStyle = pal.warn;
                  ctx.lineWidth = lw;
                  subCurve(ctx, run, k);
                  ctx.stroke();
                });
                if (k === 0 || !run[k - 1].div) {
                  withCanvasAlpha(ctx, 0.88, () => {
                    ctx.fillStyle = pal.warn;
                    ctx.beginPath();
                    ctx.arc(p.x, p.y, Math.max(1.5, 1.9 * hr), 0, Math.PI * 2);
                    ctx.fill();
                  });
                }
              } else {
                if (rising && f > 0.55) {
                  withCanvasAlpha(ctx, a * 0.15, () => {
                    ctx.strokeStyle = spineCol;
                    ctx.lineWidth = lw + 2.0 * hr;
                    subCurve(ctx, run, k);
                    ctx.stroke();
                  });
                }
                withCanvasAlpha(ctx, a, () => {
                  ctx.strokeStyle = spineCol;
                  ctx.lineWidth = lw;
                  subCurve(ctx, run, k);
                  ctx.stroke();
                });
              }
            }
          }

          // 4. 末端呼吸光珠 + 十字线联动微环
          const lastPt = mapped.lastPt;
          if (fancy && lastPt && lastPt.x <= bm.width + 8) {
            drawOrb(ctx, lastPt.x, lastPt.y, 1.75 * hr, lastPt.div ? pal.warn : spineCol, pal.isDark);
          }
          const hoverPt = (S.hoverIdx != null && mapped.byIdx[S.hoverIdx]) ? mapped.byIdx[S.hoverIdx] : null;
          if (hoverPt) {
            const hCol = hoverPt.div ? pal.warn : spineCol;
            withCanvasAlpha(ctx, 0.26, () => {
              ctx.strokeStyle = hCol;
              ctx.lineWidth = Math.max(1, hr);
              ctx.beginPath();
              ctx.moveTo(hoverPt.x, hoverPt.y + 3 * vr);
              ctx.lineTo(hoverPt.x, geom.floorY);
              ctx.stroke();
            });
            withCanvasAlpha(ctx, 0.86, () => {
              ctx.strokeStyle = hCol;
              ctx.lineWidth = Math.max(1, 1.2 * hr);
              ctx.beginPath();
              ctx.arc(hoverPt.x, hoverPt.y, Math.max(2.2, 2.8 * hr), 0, Math.PI * 2);
              ctx.stroke();
            });
            withCanvasAlpha(ctx, 0.94, () => {
              ctx.fillStyle = hCol;
              ctx.beginPath();
              ctx.arc(hoverPt.x, hoverPt.y, Math.max(1, 1.1 * hr), 0, Math.PI * 2);
              ctx.fill();
            });
          }

          // 5. 右下角无打扰微型水印签
          const ap = hoverPt || lastPt;
          if (ap) {
            const arrow = ap.slope > 1e-6 ? '↗' : (ap.slope < -1e-6 ? '↘' : '→');
            const vTxt = fmtCompactVal(ap.v, isL2);
            const fb = (!isL2 && S.fallbackReason) ? (' · ' + S.fallbackReason) : '';
            const baseTxt = `${isL2 ? '天眼·L2' : '天眼·K线'}${fb} ${arrow}${vTxt ? ' ' + vTxt : ''}`;
            const rx = bm.width - 8 * hr;
            const ry = geom.floorY - 5 * vr;
            ctx.font = `${Math.max(9, Math.round(9.5 * vr))}px sans-serif`;
            ctx.textAlign = 'right';
            ctx.textBaseline = 'bottom';
            if (ap.div) {
              const divTxt = ' · 顶背离';
              const divW = ctx.measureText ? ctx.measureText(divTxt).width : 38 * hr;
              withCanvasAlpha(ctx, 0.78, () => {
                ctx.fillStyle = pal.warn;
                ctx.fillText(divTxt, rx, ry);
              });
              withCanvasAlpha(ctx, 0.58, () => {
                ctx.fillStyle = spineCol;
                ctx.fillText(baseTxt, rx - divW, ry);
              });
            } else {
              withCanvasAlpha(ctx, 0.58, () => {
                ctx.fillStyle = spineCol;
                ctx.fillText(baseTxt, rx, ry);
              });
            }
          }
          ctx.restore();
        });
      },
    }),
  }];

  return {
    attached(p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
    detached() { S.chart = null; S.series = null; S.requestUpdate = null; },
    paneViews() { return views; },
    update(next) { if (next && typeof next === 'object') Object.assign(S, next); if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } },
    setPalette(pal) { S.palette = pal || null; if (S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} } },
    setHover(idx) {
      const next = (idx != null && Number.isFinite(Number(idx))) ? Number(idx) : null;
      if (S.hoverIdx === next) return;
      S.hoverIdx = next;
      if (S.enabled && S.requestUpdate) { try { S.requestUpdate(); } catch (e) {} }
    },
    getState() { return S; },
  };
}
