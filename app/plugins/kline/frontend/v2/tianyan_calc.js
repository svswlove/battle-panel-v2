/**
 * K线 v2 知行天眼副图计算、模式解析与高质感图元（纯 ESM，零裸色值，Node 可导入）。
 * 支持三档模式：自动（日线优先 L2 紫线，周线/非日线/无 L2 自动切 K 线红线）、L2 紫线、K 线红线。
 */

import { readPalette, withCanvasAlpha } from './theme.js?v=0.9.72';
import { drawSmoothLineRuns } from './sub_render.js?v=0.9.72';
import { isEtfCode, isGlobalIndex, isMarketIndex, isStockCode, isTiIndex } from './store.js?v=0.9.72';

export const TIANYAN_MODES = Object.freeze(['auto', 'l2', 'kline']);
export const TIANYAN_STATUS_L2 = '部分验证';
export const TIANYAN_STATUS_KLINE = '仅观察';

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const finite = (v) => (v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);
const normD8 = (t) => String(t == null ? '' : t).replace(/\D/g, '').slice(0, 8);
const getPal = (S) => (S && S.palette) || readPalette(S && S.doc);

export function normalizeTianyanMode(raw) {
  const s = String(raw || '').trim().toLowerCase();
  return TIANYAN_MODES.indexOf(s) >= 0 ? s : 'auto';
}

/** 仅沪深日线个股与 ETF 支持 L2 .cah 紫线（北交所/指数/全球/周线/分钟线自动降级或提示不可用）。 */
export function canFetchTianyanL2(code, period) {
  const c = String(code || '').trim().toUpperCase();
  if (String(period || '').toLowerCase() !== 'd') return false;
  if (!c || !(c.endsWith('.SH') || c.endsWith('.SZ'))) return false;
  if (isTiIndex(c) || isMarketIndex(c) || isGlobalIndex(c)) return false;
  return isStockCode(c) || isEtfCode(c);
}

/**
 * 推断 bars[].volume → 手 的缩放因子：
 *   - 本地日线 / eltdx 日线：volume 为股（v/(amt/c) ≈ 1.0）→ ×0.01 转手；
 *   - eltdx 周线：volume 实际为手（v/(amt/c) ≈ 0.01）→ ×1.0 保持手。
 */
export function inferVolHandsScale(bars) {
  const arr = Array.isArray(bars) ? bars : [];
  const ratios = [];
  for (let i = arr.length - 1; i >= 0 && ratios.length < 5; i -= 1) {
    const b = arr[i];
    if (!b) continue;
    const v = finite(b.volume);
    const c = finite(b.close);
    const a = finite(b.amount);
    if (v != null && c != null && a != null && v > 0 && c > 0 && a > 0) {
      const impliedShares = a / c;
      if (impliedShares > 0) ratios.push(v / impliedShares);
    }
  }
  if (!ratios.length) return 0.01;
  ratios.sort((x, y) => x - y);
  const med = ratios[Math.floor(ratios.length / 2)];
  return (med >= 0.002 && med <= 0.05) ? 1.0 : 0.01;
}

/** 纯量价「天眼(26)」红线：M=SMA(C,N,1)；C>prevC且C>M → +VOL(手)/C；C<prevC且C<M → -VOL(手)/C；其余 0；SUM(Δ,0)。 */
export function calcTianyan26(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [];
  const n = arr.length;
  const o = opts || {};
  const period = Math.max(1, Math.floor(Number(o.period) || 26));
  const volScale = o.volScale != null && Number.isFinite(Number(o.volScale)) ? Number(o.volScale) : inferVolHandsScale(arr);
  const sma = new Array(n).fill(null);
  const delta = new Array(n).fill(0);
  const values = new Array(n).fill(0);
  if (!n) return { values, delta, sma, period, volScale };

  let y = null;
  let acc = 0;
  for (let i = 0; i < n; i += 1) {
    const b = arr[i];
    const c = b ? finite(b.close) : null;
    const v = b ? finite(b.volume) : null;
    if (c != null) {
      y = y === null ? c : (c + (period - 1) * y) / period;
      sma[i] = y;
    }
    const prevC = i >= 1 && arr[i - 1] ? finite(arr[i - 1].close) : null;
    if (i >= 1 && c != null && prevC != null && y != null && v != null && c > 0 && v > 0) {
      const volHands = v * volScale;
      if (c > prevC && c > y) delta[i] = volHands / c;
      else if (c < prevC && c < y) delta[i] = -volHands / c;
    }
    acc += delta[i];
    values[i] = acc;
  }
  return { values, delta, sma, period, volScale };
}

/** 按 8 位交易日把后端 `/api/p/kline/tianyan/{code}` L2 紫线对齐到 K 线 bars。 */
export function alignTianyanL2(bars, payload) {
  const arr = Array.isArray(bars) ? bars : [];
  const n = arr.length;
  const values = new Array(n).fill(null);
  const dailyRatio = new Array(n).fill(null);
  if (!n || !payload || typeof payload !== 'object' || !Array.isArray(payload.dates)) {
    return {
      values, dailyRatio, covered: 0, available: false,
      intradayPatched: false, asofDate: null, cahSource: 'none', reason: 'no_payload',
    };
  }
  const map = Object.create(null);
  const ds = payload.dates;
  const vs = Array.isArray(payload.values) ? payload.values : [];
  const rs = Array.isArray(payload.daily_ratio) ? payload.daily_ratio : [];
  for (let j = 0; j < ds.length; j += 1) {
    const d8 = normD8(ds[j]);
    if (d8.length === 8) map[d8] = { v: finite(vs[j]), r: finite(rs[j]) };
  }
  let covered = 0;
  for (let i = 0; i < n; i += 1) {
    const d8 = normD8(arr[i] && (arr[i].t8 || arr[i].t));
    const hit = d8 ? map[d8] : null;
    if (hit) {
      values[i] = hit.v;
      dailyRatio[i] = hit.r;
      if (hit.v != null) covered += 1;
    }
  }
  return {
    values,
    dailyRatio,
    covered,
    available: Boolean(payload.available && covered > 0),
    intradayPatched: Boolean(payload.intraday_patched),
    asofDate: payload.asof_date || null,
    cahSource: payload.cah_source || 'none',
    reason: payload.reason || '',
  };
}

/** 解析当前周期/标的/模式下的最终天眼副图序列与图例状态。 */
export function resolveTianyanSeries(bars, l2Payload, opts) {
  const arr = Array.isArray(bars) ? bars : [];
  const o = opts || {};
  const code = String(o.code || '').trim().toUpperCase();
  const period = String(o.period || 'd').toLowerCase();
  const mode = normalizeTianyanMode(o.mode);
  const periodN = Math.max(1, Math.floor(Number(o.periodN) || 26));
  const l2Loading = Boolean(o.l2Loading);
  const tagL2 = o.statusLabel || TIANYAN_STATUS_L2;
  const tagKline = o.statusLabel || TIANYAN_STATUS_KLINE;

  const l2 = (period === 'd' && l2Payload) ? alignTianyanL2(arr, l2Payload) : null;
  if (mode === 'kline') {
    const red = calcTianyan26(arr, { period: periodN });
    return {
      requestedMode: mode, activeKind: 'kline', fallbackReason: '',
      values: red.values, delta: red.delta, sma: red.sma, dailyRatio: null,
      intradayPatched: false, asofDate: null, statusTag: tagKline,
    };
  }
  if (mode === 'l2') {
    if (period !== 'd') {
      return {
        requestedMode: mode, activeKind: 'unavailable', fallbackReason: '仅支持沪深日线',
        values: new Array(arr.length).fill(null), delta: null, sma: null, dailyRatio: null,
        intradayPatched: false, asofDate: null, statusTag: tagL2,
      };
    }
    if (l2 && l2.covered > 0) {
      return {
        requestedMode: mode, activeKind: 'l2', fallbackReason: '',
        values: l2.values, delta: null, sma: null, dailyRatio: l2.dailyRatio,
        intradayPatched: l2.intradayPatched, asofDate: l2.asofDate, statusTag: tagL2,
      };
    }
    const reason = l2Loading ? 'L2加载中…' : (!canFetchTianyanL2(code, period) ? '该标的无L2数据' : 'L2暂不可用');
    return {
      requestedMode: mode, activeKind: 'unavailable', fallbackReason: reason,
      values: new Array(arr.length).fill(null), delta: null, sma: null, dailyRatio: null,
      intradayPatched: false, asofDate: null, statusTag: tagL2,
    };
  }
  // auto mode: 日线有 L2 紫线优先 L2，否则自动无缝切 K 线红线
  if (period === 'd' && l2 && l2.covered > 0) {
    return {
      requestedMode: mode, activeKind: 'l2', fallbackReason: '',
      values: l2.values, delta: null, sma: null, dailyRatio: l2.dailyRatio,
      intradayPatched: l2.intradayPatched, asofDate: l2.asofDate, statusTag: tagL2,
    };
  }
  const red = calcTianyan26(arr, { period: periodN });
  const fb = period === 'w'
    ? '周线自动'
    : (period !== 'd' ? '非日线自动' : (l2Loading ? 'L2加载中' : '无L2自动'));
  return {
    requestedMode: mode, activeKind: 'kline', fallbackReason: fb,
    values: red.values, delta: red.delta, sma: red.sma, dailyRatio: null,
    intradayPatched: false, asofDate: null, statusTag: tagKline,
  };
}

function visibleBounds(ts, n) {
  if (!n) return [0, -1];
  const r = typeof ts.getVisibleLogicalRange === 'function' ? ts.getVisibleLogicalRange() : null;
  return (!r || !Number.isFinite(r.from) || !Number.isFinite(r.to))
    ? [0, n - 1]
    : [clamp(Math.floor(r.from) - 3, 0, n - 1), clamp(Math.ceil(r.to) + 3, 0, n - 1)];
}

const quadTo = (ctx, cx, cy, x, y) => { if (typeof ctx.quadraticCurveTo === 'function') ctx.quadraticCurveTo(cx, cy, x, y); else ctx.lineTo(x, y); };

/** 严格在曲线下方绘制平滑贝塞尔纵向渐变遮罩（锚定至面板底边 bmH，永不向上悬垂）。 */
function drawBelowAreaRuns(ctx, values, n, i0, i1, ts, series, hr, vr, bmH, fillCol, topAlpha) {
  if (!n || i1 < i0 || !(topAlpha > 0.002)) return;
  const runs = [];
  let cur = [];
  for (let i = i0; i <= i1 && i < n; i += 1) {
    const v = values ? values[i] : null;
    if (v == null || !Number.isFinite(v)) { if (cur.length >= 2) runs.push(cur); cur = []; continue; }
    const x = ts.logicalToCoordinate(i);
    const y = series.priceToCoordinate(v);
    if (x == null || y == null) { if (cur.length >= 2) runs.push(cur); cur = []; continue; }
    cur.push({ x: x * hr, y: y * vr });
  }
  if (cur.length >= 2) runs.push(cur);
  for (let r = 0; r < runs.length; r += 1) {
    const run = runs[r];
    let yMin = bmH;
    for (let k = 0; k < run.length; k += 1) if (run[k].y < yMin) yMin = run[k].y;
    let fill = fillCol;
    if (typeof ctx.createLinearGradient === 'function' && bmH > yMin + 1) {
      const g = ctx.createLinearGradient(0, yMin, 0, bmH);
      g.addColorStop(0, fillCol);
      g.addColorStop(1, 'transparent');
      fill = g;
    }
    withCanvasAlpha(ctx, topAlpha, () => {
      ctx.fillStyle = fill;
      ctx.beginPath();
      ctx.moveTo(run[0].x, run[0].y);
      for (let k = 1; k < run.length - 1; k += 1) {
        quadTo(ctx, run[k].x, run[k].y, (run[k].x + run[k + 1].x) * 0.5, (run[k].y + run[k + 1].y) * 0.5);
      }
      ctx.lineTo(run[run.length - 1].x, run[run.length - 1].y);
      ctx.lineTo(run[run.length - 1].x, bmH);
      ctx.lineTo(run[0].x, bmH);
      ctx.closePath();
      ctx.fill();
    });
  }
}

/** 天眼副图高质感图元（紫线/红线严格下方柔光渐变，无正负零轴切割，零裸色值）。 */
export function createTianyanPrimitive(opts) {
  const S = Object.assign({
    chart: null, series: null, requestUpdate: null, palette: null, doc: null,
    enabled: true, style: 'glass', activeKind: 'kline', values: [], fallbackReason: '',
  }, opts || {});
  const views = [{
    zOrder: () => 'normal',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series || !S.enabled) return;
        const pal = getPal(S);
        const vals = Array.isArray(S.values) ? S.values : [];
        const n = vals.length;
        const ts = S.chart.timeScale();
        if (!ts) return;
        const [i0, i1] = visibleBounds(ts, n);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          ctx.save();
          if (S.activeKind === 'unavailable') {
            ctx.font = `${Math.max(11, Math.round(12 * vr))}px sans-serif`;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            withCanvasAlpha(ctx, 0.78, () => {
              ctx.fillStyle = pal.dim;
              ctx.fillText(`天眼·L2 不可用（${S.fallbackReason || '暂无数据'}）· 可在指标设置切自动或K线版`, bm.width * 0.5, bm.height * 0.5);
            });
            ctx.restore();
            return;
          }
          if (!n || i1 < i0) { ctx.restore(); return; }
          const fancy = S.style !== 'classic';
          if (S.activeKind === 'l2' && fancy) {
            drawBelowAreaRuns(ctx, vals, n, i0, i1, ts, S.series, hr, vr, bm.height, pal.pPurple, pal.isDark ? 0.17 : 0.13);
            drawSmoothLineRuns(ctx, vals, n, i0, i1, ts, S.series, hr, vr, pal.purple, 0.94, 1.55, {
              depth: true, minA: 0.56, maxW: 2.05, halo: true, orbR: 1.9, bmW: bm.width, isDark: pal.isDark,
            });
          } else if (S.activeKind === 'kline' && fancy) {
            drawBelowAreaRuns(ctx, vals, n, i0, i1, ts, S.series, hr, vr, bm.height, pal.up, pal.isDark ? 0.13 : 0.10);
            drawSmoothLineRuns(ctx, vals, n, i0, i1, ts, S.series, hr, vr, pal.up, 0.92, 1.55, {
              depth: true, minA: 0.55, maxW: 2.0, halo: true, orbR: 1.9, bmW: bm.width, isDark: pal.isDark,
            });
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
    getState() { return S; },
  };
}

function fmtRedAxis(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return '';
  const a = Math.abs(n);
  if (a >= 1e8) return (n / 1e8).toFixed(2) + '亿';
  if (a >= 1e4) return (n / 1e4).toFixed(1) + '万';
  return n.toFixed(0);
}

/** 构造天眼副图 LC series + primitive 句柄（供 chart_candle.js 委托调用，保持 chart_candle <= 600 行）。 */
export function createTianyanSubHandle({ LC, addSub, lineOpts, attachP, getPal: readPal, doc, getStyle, getKd, pi }) {
  const pal0 = readPal();
  const sLine = addSub(LC.LineSeries, lineOpts(pal0.purple, 2, { priceScaleId: 'right' }), pi);
  const prims = [];
  const pr = attachP(sLine, createTianyanPrimitive({ palette: pal0, doc }), prims);
  let lastFmtKind = '';
  const update = (d) => {
    const pal = readPal();
    const kd = getKd();
    const ty = (d && d.tianyan) || { activeKind: 'kline', values: [] };
    const cs = getStyle();
    const fancy = cs !== 'classic';
    const isL2 = ty.activeKind === 'l2';
    const baseCol = isL2 ? pal.purple : pal.up;
    const optsPatch = { color: (fancy || ty.activeKind === 'unavailable') ? 'transparent' : baseCol };
    if (lastFmtKind !== ty.activeKind) {
      lastFmtKind = ty.activeKind;
      optsPatch.priceFormat = isL2
        ? { type: 'custom', formatter: (v) => (Number.isFinite(Number(v)) ? Number(v).toFixed(2) : '') }
        : { type: 'custom', formatter: fmtRedAxis };
    }
    sLine.applyOptions(optsPatch);
    sLine.setData(kd.map((b, i) => {
      const v = ty.values ? ty.values[i] : null;
      return (v == null || !Number.isFinite(v)) ? { time: b.time } : { time: b.time, value: v };
    }));
    pr.update({
      enabled: true, palette: pal, style: cs,
      activeKind: ty.activeKind, values: ty.values || [], fallbackReason: ty.fallbackReason || '',
    });
  };
  return { series: [sLine], prims, markersApi: null, update };
}

export { createTianyanFloorPrimitive } from './tianyan_floor.js?v=0.9.72';
