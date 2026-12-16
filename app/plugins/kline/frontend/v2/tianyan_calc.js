/**
 * K线 v2 知行天眼副图计算、模式解析与高质感图元（纯 ESM，零裸色值，Node 可导入）。
 */
import { aText, collectRuns, getPal, makePrimitive, visibleBounds } from './candle_trend_render.js?v=0.9.72';
import { drawSmoothLineRuns } from './sub_render.js?v=0.9.72';
import { fillBelowRun } from './tianyan_floor.js?v=0.9.72';
import { isEtfCode, isGlobalIndex, isMarketIndex, isStockCode, isTiIndex } from './store.js?v=0.9.72';

export const TIANYAN_MODES = Object.freeze(['auto', 'l2', 'kline']);
export const TIANYAN_STATUS_L2 = '部分验证';
export const TIANYAN_STATUS_KLINE = '仅观察';

const finite = (v) => (v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);
const normD8 = (t) => String(t ?? '').replace(/\D/g, '').slice(0, 8);

export const normalizeTianyanMode = (raw) => { const s = String(raw || '').trim().toLowerCase(); return TIANYAN_MODES.includes(s) ? s : 'auto'; };

export function canFetchTianyanL2(code, period) {
  const c = String(code || '').trim().toUpperCase();
  if (String(period || '').toLowerCase() !== 'd' || !(c.endsWith('.SH') || c.endsWith('.SZ'))) return false;
  return !(isTiIndex(c) || isMarketIndex(c) || isGlobalIndex(c)) && (isStockCode(c) || isEtfCode(c));
}

export function inferVolHandsScale(bars) {
  const arr = Array.isArray(bars) ? bars : [], ratios = [];
  for (let i = arr.length - 1; i >= 0 && ratios.length < 5; i -= 1) {
    const v = finite(arr[i]?.volume), c = finite(arr[i]?.close), a = finite(arr[i]?.amount);
    if (v > 0 && c > 0 && a > 0) ratios.push(v / (a / c));
  }
  if (!ratios.length) return 0.01;
  const med = ratios.sort((x, y) => x - y)[Math.floor(ratios.length / 2)];
  return (med >= 0.002 && med <= 0.05) ? 1.0 : 0.01;
}

export function calcTianyan26(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [], n = arr.length, o = opts || {};
  const period = Math.max(1, Math.floor(Number(o.period) || 26));
  const volScale = o.volScale != null && Number.isFinite(Number(o.volScale)) ? Number(o.volScale) : inferVolHandsScale(arr);
  const sma = new Array(n).fill(null), delta = new Array(n).fill(0), values = new Array(n).fill(0);
  let y = null, acc = 0;
  for (let i = 0; i < n; i += 1) {
    const c = finite(arr[i]?.close), v = finite(arr[i]?.volume);
    if (c != null) { y = y === null ? c : (c + (period - 1) * y) / period; sma[i] = y; }
    const prevC = i >= 1 ? finite(arr[i - 1]?.close) : null;
    if (i >= 1 && c > 0 && v > 0 && prevC != null && y != null) {
      if (c > prevC && c > y) delta[i] = (v * volScale) / c;
      else if (c < prevC && c < y) delta[i] = -(v * volScale) / c;
    }
    acc += delta[i]; values[i] = acc;
  }
  return { values, delta, sma, period, volScale };
}

export function alignTianyanL2(bars, payload) {
  const arr = Array.isArray(bars) ? bars : [], n = arr.length;
  const values = new Array(n).fill(null), dailyRatio = new Array(n).fill(null);
  if (!n || !payload || typeof payload !== 'object' || !Array.isArray(payload.dates)) {
    return { values, dailyRatio, covered: 0, available: false, intradayPatched: false, asofDate: null, cahSource: 'none', reason: 'no_payload' };
  }
  const map = Object.create(null), vs = Array.isArray(payload.values) ? payload.values : [], rs = Array.isArray(payload.daily_ratio) ? payload.daily_ratio : [];
  payload.dates.forEach((d, j) => { const d8 = normD8(d); if (d8.length === 8) map[d8] = { v: finite(vs[j]), r: finite(rs[j]) }; });
  let covered = 0;
  arr.forEach((b, i) => {
    const hit = map[normD8(b?.t8 || b?.t)];
    if (hit) { values[i] = hit.v; dailyRatio[i] = hit.r; if (hit.v != null) covered += 1; }
  });
  return {
    values, dailyRatio, covered, available: Boolean(payload.available && covered > 0),
    intradayPatched: Boolean(payload.intraday_patched), asofDate: payload.asof_date || null,
    cahSource: payload.cah_source || 'none', reason: payload.reason || '',
  };
}

export function resolveTianyanSeries(bars, l2Payload, opts) {
  const arr = Array.isArray(bars) ? bars : [], o = opts || {};
  const code = String(o.code || '').trim().toUpperCase(), period = String(o.period || 'd').toLowerCase();
  const mode = normalizeTianyanMode(o.mode), periodN = Math.max(1, Math.floor(Number(o.periodN) || 26)), l2Loading = Boolean(o.l2Loading);
  const l2 = (period === 'd' && l2Payload) ? alignTianyanL2(arr, l2Payload) : null;
  const mk = (activeKind, fallbackReason, extra) => Object.assign({
    requestedMode: mode, activeKind, fallbackReason, values: new Array(arr.length).fill(null),
    delta: null, sma: null, dailyRatio: null, intradayPatched: false, asofDate: null,
    statusTag: o.statusLabel || (activeKind === 'kline' ? TIANYAN_STATUS_KLINE : TIANYAN_STATUS_L2),
  }, extra);
  const mkRed = (fb) => { const r = calcTianyan26(arr, { period: periodN }); return mk('kline', fb, { values: r.values, delta: r.delta, sma: r.sma }); };
  const mkL2 = () => mk('l2', '', { values: l2.values, dailyRatio: l2.dailyRatio, intradayPatched: l2.intradayPatched, asofDate: l2.asofDate });
  if (mode === 'kline') return mkRed('');
  if (mode === 'l2') {
    if (period !== 'd') return mk('unavailable', '仅支持沪深日线');
    return l2?.covered > 0 ? mkL2() : mk('unavailable', l2Loading ? 'L2加载中…' : (!canFetchTianyanL2(code, period) ? '该标的无L2数据' : 'L2暂不可用'));
  }
  return (period === 'd' && l2?.covered > 0) ? mkL2() : mkRed(period === 'w' ? '周线自动' : (period !== 'd' ? '非日线自动' : (l2Loading ? 'L2加载中' : '无L2自动')));
}

export function createTianyanPrimitive(opts) {
  const init = Object.assign({ enabled: true, style: 'glass', activeKind: 'kline', values: [], fallbackReason: '' }, opts || {});
  return makePrimitive((S) => [{
    zOrder: () => 'normal',
    renderer: () => ({
      draw(target) {
        if (!S.chart || !S.series || !S.enabled) return;
        const ts = S.chart.timeScale(); if (!ts) return;
        const pal = getPal(S), vals = Array.isArray(S.values) ? S.values : [], n = vals.length, [i0, i1] = visibleBounds(ts, n);
        target.useBitmapCoordinateSpace(({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: bm }) => {
          ctx.save();
          if (S.activeKind === 'unavailable') {
            ctx.font = `${Math.max(11, Math.round(12 * vr))}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
            aText(ctx, 0.78, pal.dim, `天眼·L2 不可用（${S.fallbackReason || '暂无数据'}）· 可在指标设置切自动或K线版`, bm.width * 0.5, bm.height * 0.5);
          } else if (n && i1 >= i0 && S.style !== 'classic' && (S.activeKind === 'l2' || S.activeKind === 'kline')) {
            const isL2 = S.activeKind === 'l2';
            const areaA = isL2 ? (pal.isDark ? 0.17 : 0.13) : (pal.isDark ? 0.13 : 0.10);
            collectRuns(vals, n, i0, i1, ts, S.series, hr, vr).forEach((run) => fillBelowRun(ctx, run, bm.height, isL2 ? pal.pPurple : pal.up, areaA));
            drawSmoothLineRuns(ctx, vals, n, i0, i1, ts, S.series, hr, vr, isL2 ? pal.purple : pal.up, isL2 ? 0.94 : 0.92, 1.55, {
              depth: true, minA: isL2 ? 0.56 : 0.55, maxW: isL2 ? 2.05 : 2.0, halo: true, orbR: 1.9, bmW: bm.width, isDark: pal.isDark,
            });
          }
          ctx.restore();
        });
      },
    }),
  }], init);
}

const fmtRedAxis = (v) => {
  const n = Number(v); if (!Number.isFinite(n)) return '';
  const a = Math.abs(n);
  return a >= 1e8 ? (n / 1e8).toFixed(2) + '亿' : (a >= 1e4 ? (n / 1e4).toFixed(1) + '万' : n.toFixed(0));
};

export function createTianyanSubHandle({ LC, addSub, lineOpts, attachP, getPal: readPal, doc, getStyle, getKd, pi }) {
  const pal0 = readPal(), sLine = addSub(LC.LineSeries, lineOpts(pal0.purple, 2, { priceScaleId: 'right' }), pi);
  const prims = [], pr = attachP(sLine, createTianyanPrimitive({ palette: pal0, doc }), prims);
  let lastFmtKind = '';
  const update = (d) => {
    const pal = readPal(), kd = getKd(), ty = d?.tianyan || { activeKind: 'kline', values: [] }, cs = getStyle(), isL2 = ty.activeKind === 'l2';
    const patch = { color: (cs !== 'classic' || ty.activeKind === 'unavailable') ? 'transparent' : (isL2 ? pal.purple : pal.up) };
    if (lastFmtKind !== ty.activeKind) {
      lastFmtKind = ty.activeKind;
      patch.priceFormat = { type: 'custom', formatter: isL2 ? (v) => (Number.isFinite(Number(v)) ? Number(v).toFixed(2) : '') : fmtRedAxis };
    }
    sLine.applyOptions(patch);
    sLine.setData(kd.map((b, i) => { const v = ty.values?.[i]; return Number.isFinite(v) ? { time: b.time, value: v } : { time: b.time }; }));
    pr.update({ enabled: true, palette: pal, style: cs, activeKind: ty.activeKind, values: ty.values || [], fallbackReason: ty.fallbackReason || '' });
  };
  return { series: [sLine], prims, markersApi: null, update };
}

export { createTianyanFloorPrimitive } from './tianyan_floor.js?v=0.9.72';
