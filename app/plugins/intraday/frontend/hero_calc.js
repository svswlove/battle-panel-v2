/** intraday 卡 · Hero 双大窗纯计算与 SVG 路径层（无 DOM / 无 fetch / 零裸色）。 */
import { finite } from './indexgrid_calc.js';

export const HERO_W = 600, HERO_H = 196, HERO_ML = 48, HERO_MR = 12, HERO_MT = 12, HERO_MB = 22, HERO_VOL_H = 38;
export const FULL_PLOT_H = HERO_H - HERO_MT - HERO_MB, LEFT_PRICE_H = FULL_PLOT_H - HERO_VOL_H - 6, LEFT_VOL_TOP = HERO_MT + LEFT_PRICE_H + 6;
export const MIN_RANGE_SPAN = 0.4, RANGE_PAD_RATIO = 0.10, ASHARE_SLOTS = 241;
export const ASIAN_START_MIN = 480, ASIAN_END_MIN = 900, ASIAN_SPAN_MIN = 420, ASHARE_OPEN_MIN = 570;

export const AMV_ALL_CODE = 'AMV_ALL';
export const HERO_ASHARE_SPECS = [
  ['880008.SH', '全A', 'var(--accent)', true],
  ['AMV_ALL', '全A活跃', 'var(--mf-yellow)', true],
].map(([ts, name, tone, defaultOn]) => ({ ts, name, tone, defaultOn, virtual: ts === AMV_ALL_CODE }));
export const ASIAN_SPECS = [['^N225', '日本', 'var(--up)'], ['^KS11', '韩国', 'var(--cyan-300)'], ['NQ=F', '纳指期货', 'var(--mf-orange)']].map(([code, name, tone]) => ({ code, name, tone }));
export const US_SPECS = [['^IXIC', '纳斯达克', 'var(--accent)'], ['^GSPC', '标普500', 'var(--cyan-300)'], ['^DJI', '道琼斯', 'var(--purple-300)']].map(([code, name, tone]) => ({ code, name, tone }));

const clamp01 = (v) => Math.max(0, Math.min(1, v));
const pad2 = (n) => (n < 10 ? '0' : '') + n;

export function hmToMin(hhmm) {
  const m = /^(\d{1,2}):(\d{2})/.exec(String(hhmm || '').trim());
  if (!m) return null;
  const hh = Number(m[1]), mm = Number(m[2]);
  return (hh >= 0 && hh <= 23 && mm >= 0 && mm <= 59) ? hh * 60 + mm : null;
}
export const minToHm = (mins) => { const m = Math.max(0, Math.min(1439, Math.round(mins))); return `${pad2(Math.floor(m / 60))}:${pad2(m % 60)}`; };
export const asianX = (hhmm, plotL, plotW) => { const m = hmToMin(hhmm); return m == null ? null : plotL + clamp01((m - ASIAN_START_MIN) / ASIAN_SPAN_MIN) * plotW; };
export const slotX = (idx, count, plotL, plotW) => plotL + clamp01(idx / (Math.max(2, count || ASHARE_SLOTS) - 1)) * plotW;
export const asianTimeAtX = (vbX, plotL, plotW) => minToHm(ASIAN_START_MIN + clamp01((vbX - plotL) / (plotW || 1)) * ASIAN_SPAN_MIN);
export const slotAtX = (vbX, plotL, plotW, count) => Math.round(clamp01((vbX - plotL) / (plotW || 1)) * (Math.max(2, count || ASHARE_SLOTS) - 1));

export function aShareSlotToTime(slotIdx, slots) {
  if (Array.isArray(slots) && slots[slotIdx]) return String(slots[slotIdx]);
  const i = Math.max(0, Math.min(ASHARE_SLOTS - 1, Math.round(slotIdx || 0)));
  return minToHm(i <= 120 ? 570 + i : 780 + (i - 120));
}

export function timeToAShareSlot(hhmm, slots) {
  const m = hmToMin(hhmm);
  if (m == null) return { slot: 0, phase: 'pre' };
  if (Array.isArray(slots) && slots.length) { const exact = slots.indexOf(minToHm(m)); if (exact >= 0) return { slot: exact, phase: 'live' }; }
  if (m < 570) return { slot: 0, phase: 'pre' };
  if (m <= 690) return { slot: m - 570, phase: 'live' };
  if (m < 780) return { slot: 120, phase: 'lunch' };
  return m <= 900 ? { slot: 120 + (m - 780), phase: 'live' } : { slot: ASHARE_SLOTS - 1, phase: 'post' };
}

export function tightRange(arrays, minSpan = MIN_RANGE_SPAN, padRatio = RANGE_PAD_RATIO) {
  let minV = Infinity, maxV = -Infinity;
  (arrays || []).forEach((arr) => (arr || []).forEach((v) => { const n = finite(v); if (n != null) { if (n < minV) minV = n; if (n > maxV) maxV = n; } }));
  const floorSpan = minSpan > 0 ? minSpan : MIN_RANGE_SPAN, ratio = padRatio >= 0 ? padRatio : RANGE_PAD_RATIO;
  if (!isFinite(minV) || !isFinite(maxV)) { const h = Math.ceil((floorSpan / 2) * 100) / 100; return { lo: -h, hi: h }; }
  let baseLo = minV, baseHi = maxV;
  if (baseHi - baseLo < floorSpan) { const mid = (baseLo + baseHi) / 2; baseLo = mid - floorSpan / 2; baseHi = mid + floorSpan / 2; }
  const pad = (baseHi - baseLo) * ratio;
  let lo = Math.floor((baseLo - pad) * 100) / 100, hi = Math.ceil((baseHi + pad) * 100) / 100;
  if (hi <= lo) { lo = Math.round((baseLo - floorSpan / 2) * 100) / 100; hi = Math.round((baseHi + floorSpan / 2) * 100) / 100; }
  return { lo, hi };
}

export function yAtRange(val, range, plotT, plotH) {
  const r = (range && typeof range === 'object') ? range : { lo: -0.5, hi: 0.5 }, span = r.hi - r.lo;
  return span > 0 ? plotT + plotH * (1 - clamp01((Number(val) - r.lo) / span)) : plotT + plotH / 2;
}

export function slotLinePath(vals, range, plotL, plotW, plotT, plotH) {
  const arr = vals || [], n = arr.length;
  if (n < 2) return '';
  let d = '', pen = false;
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) { pen = false; continue; }
    d += `${pen ? 'L' : 'M'}${slotX(i, n, plotL, plotW).toFixed(1)} ${yAtRange(v, range, plotT, plotH).toFixed(1)} `; pen = true;
  }
  return d.trim();
}

export function slotAreaPath(vals, range, plotL, plotW, plotT, plotH, baseY) {
  const arr = vals || [], n = arr.length;
  if (n < 2) return '';
  const floorY = baseY != null ? baseY : plotT + plotH;
  const segs = [];
  let run = [];
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) { if (run.length >= 2) segs.push(run); run = []; continue; }
    run.push([slotX(i, n, plotL, plotW), yAtRange(v, range, plotT, plotH)]);
  }
  if (run.length >= 2) segs.push(run);
  return segs.map((pts) => `M${pts.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join('L')}L${pts[pts.length - 1][0].toFixed(1)} ${floorY.toFixed(1)}L${pts[0][0].toFixed(1)} ${floorY.toFixed(1)}Z`).join(' ');
}

export function asianPointsPath(points, range, plotL, plotW, plotT, plotH) {
  const arr = points || [];
  if (arr.length < 2) return '';
  let d = '', prevMin = null;
  for (let i = 0; i < arr.length; i += 1) {
    const pt = arr[i], v = pt ? finite(pt.pct) : null, m = pt ? hmToMin(pt.t) : null;
    if (v == null || m == null || m < ASIAN_START_MIN || m > ASIAN_END_MIN) { prevMin = null; continue; }
    d += `${prevMin == null || (m - prevMin) > 5 ? 'M' : 'L'}${asianX(pt.t, plotL, plotW).toFixed(1)} ${yAtRange(v, range, plotT, plotH).toFixed(1)} `;
    prevMin = m;
  }
  return d.trim();
}

export function lookupPointAtTime(points, hhmm, maxDiffMin = 3) {
  const target = hmToMin(hhmm), arr = points || [];
  if (target == null || !arr.length) return null;
  let best = null, bestD = Infinity;
  for (let i = 0; i < arr.length; i += 1) {
    const pt = arr[i], m = pt ? hmToMin(pt.t) : null, v = pt ? finite(pt.pct) : null;
    if (m == null || v == null) continue;
    const d = Math.abs(m - target);
    if (d < bestD) { bestD = d; best = { t: pt.t, pct: v }; }
  }
  return bestD <= maxDiffMin ? best : null;
}

export function heroVolBars(primarySeries, secondarySeries, basePrimary, plotL, plotW, volTop, volH) {
  const pick = (x) => (x?.ok && x.maxAmt > 0 ? x : null);
  const s = pick(primarySeries) || pick(secondarySeries), top = s ? finite(s.maxAmt) : null, amts = s?.amt || [], n = amts.length;
  if (!s || !(top > 0) || !n) return { up: '', down: '', ratio: null };
  const cum = s.cum || [], closes = s.close || [], base = Array.isArray(basePrimary) ? basePrimary : null, up = [], down = [], bottomY = volTop + volH;
  for (let i = 0; i < n; i += 1) {
    const a = finite(amts[i]);
    if (a == null || a <= 0) continue;
    let isUp = true;
    if (base && finite(cum[i]) != null && finite(base[i]) > 0) isUp = cum[i] >= base[i];
    else if (i > 0 && finite(closes[i]) != null && finite(closes[i - 1]) != null) isUp = closes[i] >= closes[i - 1];
    (isUp ? up : down).push(`M${slotX(i, n, plotL, plotW).toFixed(1)} ${bottomY.toFixed(1)}V${(bottomY - Math.max(0.8, (a / top) * volH)).toFixed(1)}`);
  }
  const curCum = finite(s.lastCum), bVal = base ? finite(base[s.filled > 0 ? s.filled - 1 : 0]) : null;
  return { up: up.join(' '), down: down.join(' '), ratio: (curCum != null && bVal != null && bVal > 0) ? Math.round((curCum / bVal) * 100) / 100 : null };
}

export function buildAmvAllSeries(summary, slots) {
  if (!summary?.ok || !Array.isArray(summary.all_series)) return null;
  const bySlot = new Map();
  summary.all_series.forEach((pt) => {
    const v = pt ? finite(pt.all) : null;
    if (v == null || !pt.t) return;
    const mapped = timeToAShareSlot(pt.t, slots);
    if (mapped.slot >= 0 && mapped.slot < ASHARE_SLOTS) bySlot.set(mapped.slot, v);
  });
  const pts = Array.from(bySlot.entries()).sort((a, b) => a[0] - b[0]).map(([slot, v]) => ({ slot, v }));
  if (!pts.length) return null;
  const pcts = new Array(ASHARE_SLOTS).fill(null);
  for (let k = 0; k < pts.length; k += 1) {
    pcts[pts[k].slot] = pts[k].v;
    if (k + 1 < pts.length) {
      const a = pts[k], b = pts[k + 1], span = b.slot - a.slot;
      for (let s = a.slot + 1; s < b.slot; s += 1) pcts[s] = a.v + ((b.v - a.v) * (s - a.slot)) / span;
    }
  }
  return { ok: true, virtual: true, date: String(summary.date || ''), pct: pcts, lastPct: pts[pts.length - 1].v, filled: pts.length };
}
