/**
 * K线 v2 纯数学指标计算库（纯 ESM，零 DOM，零裸色值，Node 可直接单测）。
 */
import { amtLimitPct } from './store.js?v=0.9.72';

const EPS = 1e-4, U_SEG = [[30, 0.18], [90, 0.27], [90, 0.28], [30, 0.27]];
const okNum = (x) => typeof x === 'number' && Number.isFinite(x);
const numOr0 = (x) => (x == null || x === '' || Number.isNaN(+x) ? 0 : +x);
const numOrNull = (x) => (x == null || x === '' || Number.isNaN(+x) ? null : +x);
const emaStep = (v, prev, n) => prev + (2 / (n + 1)) * (v - prev);
const smaWeight = (v, prev, s, n) => (prev == null ? v : (n * v + (s - n) * prev) / s);
const mkArr = (n, v = null) => new Array(n).fill(v);
const digits = (x) => String(x || '').replace(/\D/g, '');
const tradingMin = (m) => (m <= 690 ? m - 570 : (m < 780 ? 120 : 120 + (m - 780)));

export function toTs(t) {
  if (t == null) return null;
  const s = digits(t); if (s.length < 8) return null;
  const dt = new Date(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8), s.length >= 12 ? +s.slice(8, 10) : 0, s.length >= 12 ? +s.slice(10, 12) : 0, s.length >= 14 ? +s.slice(12, 14) : 0);
  return Number.isNaN(dt.getTime()) ? null : dt.getTime();
}
export function toTsMinute(date8, hhmm) {
  const d = digits(date8), t = digits(hhmm); if (d.length !== 8 || t.length < 4) return null;
  const mo = +d.slice(4, 6) - 1, da = +d.slice(6, 8), h = +t.slice(0, 2), mi = +t.slice(2, 4), se = t.length >= 6 ? +t.slice(4, 6) : 0;
  if (h > 23 || mi > 59 || se > 59 || mo < 0 || mo > 11 || da < 1 || da > 31) return null;
  const dt = new Date(+d.slice(0, 4), mo, da, h, mi, se);
  return Number.isNaN(dt.getTime()) ? null : dt.getTime();
}
export function lcTime(ms) {
  if (ms == null) return null;
  const d = new Date(ms);
  return Number.isNaN(d.getTime()) ? null : Math.floor(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds()) / 1000);
}

function buildMfMap(bars, p) {
  const map = Object.create(null); if (!p || typeof p !== 'object') return map;
  if (!Array.isArray(p['主力资金']) && !Array.isArray(p['占成交'])) return p;
  const [k1, k2, k3, k4, k5] = ['主力资金', '主买', '占成交', '占流通', 'q'].map((k) => (Array.isArray(p[k]) ? p[k] : []));
  bars.forEach((b, i) => {
    const d8 = b ? digits(b.t).slice(0, 8) : ''; if (d8.length !== 8) return;
    const row = { mfMain: numOrNull(k1[i]), mfBuy: numOrNull(k2[i]), mfZc: numOrNull(k3[i]), mfZlt: numOrNull(k4[i]), mfQ: numOrNull(k5[i]) };
    map[d8] = (row.mfMain != null || row.mfZc != null || row.mfZlt != null) ? row : null;
  });
  return map;
}

export function toKLineData(bars, mfPayload) {
  if (!Array.isArray(bars)) return [];
  const mfMap = buildMfMap(bars, mfPayload), out = [];
  bars.forEach((b) => {
    if (!b) return;
    const ts = b.timestamp != null ? numOrNull(b.timestamp) : toTs(b.t); if (ts == null) return;
    const d8 = digits(b.t8 || b.t).slice(0, 8), mf = (d8 && mfMap[d8]) || b.mf || null;
    out.push({
      timestamp: ts, time: lcTime(ts), open: numOr0(b.o ?? b.open), high: numOr0(b.h ?? b.high), low: numOr0(b.l ?? b.low),
      close: numOr0(b.c ?? b.close), volume: numOr0(b.v ?? b.volume), yellow: numOrNull(b.yellow), white: numOrNull(b.white),
      amv: numOrNull(b.amv), amvMa: numOrNull(b.amvMa), amvWhite: numOrNull(b.amvWhite), amount: numOrNull(b.amount),
      turnover: numOrNull(b.turnover), amp: numOrNull(b.amp), chg: numOrNull(b.chg), mf,
      mfMain: mf?.mfMain ?? null, mfBuy: mf?.mfBuy ?? null, mfZc: mf?.mfZc ?? null, mfZlt: mf?.mfZlt ?? null, mfQ: mf?.mfQ ?? null, t8: String(b.t8 ?? b.t ?? ''),
    });
  });
  return out.sort((a, b) => a.timestamp - b.timestamp);
}

export function calcMA(bars, period, field) {
  const arr = Array.isArray(bars) ? bars : [], n = Math.max(1, Math.floor(Number(period) || 1)), f = field || 'close';
  const out = mkArr(arr.length), valAt = (k) => { const v = arr[k]?.[f] != null ? Number(arr[k][f]) : 0; return Number.isFinite(v) ? v : 0; };
  let sum = 0;
  for (let i = 0; i < arr.length; i += 1) { sum += valAt(i); if (i >= n) sum -= valAt(i - n); if (i >= n - 1) out[i] = sum / n; }
  return out;
}
export function calcYellowWhite(bars) {
  const arr = Array.isArray(bars) ? bars : [], L = arr.length, white = mkArr(L), yellow = mkArr(L);
  const [m14, m28, m57, m114] = [14, 28, 57, 114].map((p) => calcMA(arr, p, 'close'));
  let e1 = 0, e2 = 0;
  for (let i = 0; i < L; i += 1) {
    e1 = i === 0 ? arr[i].close : emaStep(arr[i].close, e1, 10); e2 = i === 0 ? e1 : emaStep(e1, e2, 10); white[i] = e2;
    if (m14[i] != null && m28[i] != null && m57[i] != null && m114[i] != null) yellow[i] = (m14[i] + m28[i] + m57[i] + m114[i]) / 4;
  }
  return { yellow, white };
}
export function calcBOLL(bars, period, mult) {
  const arr = Array.isArray(bars) ? bars : [], n = Math.max(1, Math.floor(Number(period) || 20)), k = mult ?? 2;
  const mid = calcMA(arr, n, 'close'), up = mkArr(arr.length), dn = mkArr(arr.length);
  for (let i = 0; i < arr.length; i += 1) {
    if (mid[i] == null) continue;
    let s = 0; for (let j = i - n + 1; j <= i; j += 1) s += (arr[j].close - mid[i]) ** 2;
    const sd = Math.sqrt(s / n); up[i] = mid[i] + k * sd; dn[i] = mid[i] - k * sd;
  }
  return { mid, up, dn };
}
export function calcSupertrend(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [], o = opts || {}, n = arr.length;
  const period = Math.max(1, Math.floor(Number(o.period) || 10)), mult = o.mult === undefined ? 3 : Number(o.mult);
  const src = o.src === undefined ? 0 : Number(o.src), atrAlgo = o.atrAlgo === undefined ? 1 : Number(o.atrAlgo);
  const tr = arr.map((b, i) => (i === 0 ? b.high - b.low : Math.max(b.high - b.low, Math.abs(b.high - arr[i - 1].close), Math.abs(b.low - arr[i - 1].close))));
  const atr = mkArr(n);
  if (atrAlgo === 0) { for (let i = period - 1; i < n; i += 1) { let s = 0; for (let j = i - period + 1; j <= i; j += 1) s += tr[j]; atr[i] = s / period; } }
  else if (n >= period) {
    let prev = 0; for (let i = 0; i < period; i += 1) prev += tr[i];
    prev /= period; atr[period - 1] = prev;
    for (let i = period; i < n; i += 1) { prev = (prev * (period - 1) + tr[i]) / period; atr[i] = prev; }
  }
  const lower = mkArr(n), upper = mkArr(n), dir = mkArr(n, 1), upLine = mkArr(n), dnLine = mkArr(n), dots = [], flips = [], segments = [];
  let d = 1, pl = null, pu = null, start = -1, curDir = null;
  for (let i = 0; i < n; i += 1) {
    const b = arr[i], av = atr[i], basis = src === 0 ? (b.high + b.low) * 0.5 : (src === 1 ? b.close : (b.high + b.open + b.low + b.close) * 0.25);
    if (av === null) { dir[i] = d; continue; }
    const ru = basis + av * mult, rl = basis - av * mult;
    const fl = pl === null ? rl : (arr[i - 1].close >= pl ? Math.max(rl, pl) : rl), fu = pl === null ? ru : (arr[i - 1].close <= pu ? Math.min(ru, pu) : ru);
    if (d === 1 && b.close < fl) d = -1; else if (d === -1 && b.close > fu) d = 1;
    pl = fl; pu = fu; lower[i] = fl; upper[i] = fu; dir[i] = d;
    if (d === 1) upLine[i] = fl; else dnLine[i] = fu;
    if (i > 0 && dir[i] !== dir[i - 1]) { flips.push(i); dots.push({ i, dir: d, price: d === 1 ? fl : fu }); }
  }
  const pushSeg = (sd, from, to) => { const values = mkArr(n); for (let k = from; k <= to; k += 1) values[k] = sd === 1 ? lower[k] : upper[k]; segments.push({ dir: sd, from, to, values }); };
  for (let i = 0; i < n; i += 1) {
    const dv = dir[i], val = dv === 1 ? lower[i] : upper[i];
    if (val == null) { if (start >= 0) { pushSeg(curDir, start, i - 1); start = -1; curDir = null; } }
    else if (start < 0) { start = i; curDir = dv; }
    else if (dv !== curDir) { pushSeg(curDir, start, i - 1); start = i; curDir = dv; }
  }
  if (start >= 0) pushSeg(curDir, start, n - 1);
  return { lower, upper, dir, upLine, dnLine, dots, flips, segments };
}

function stochRange(bars, i, n, useHigh) {
  if (i < n - 1) return null;
  let lo = Infinity, hi = -Infinity;
  for (let a = i - n + 1; a <= i; a += 1) { if (bars[a].low < lo) lo = bars[a].low; const hv = useHigh ? bars[a].high : bars[a].close; if (hv > hi) hi = hv; }
  return (!Number.isFinite(lo) || !Number.isFinite(hi)) ? null : ((bars[i].close - lo) / (hi - lo + EPS)) * 100;
}
export const isNeedleSignal = (sh, lg) => (okNum(sh) && okNum(lg) && ((lg >= 85 && sh <= 30) || (lg >= 80 && sh <= 20)));

export function calcKDJ(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [], o = opts || {}, L = arr.length;
  const rsvN = Math.max(1, Number(o.rsv) || 9), shortN = Math.max(1, Number(o.short) || 3), longN = Math.max(1, Number(o.long) || 21);
  const k = mkArr(L), d = mkArr(L), j = mkArr(L), stochShort = mkArr(L), stochLong = mkArr(L), signals = [];
  for (let i = 0; i < L; i += 1) {
    stochShort[i] = stochRange(arr, i, shortN, false); stochLong[i] = stochRange(arr, i, longN, false);
    const rv = stochRange(arr, i, rsvN, true);
    if (rv != null) { k[i] = (((k[i - 1] ?? 50) * 2) + rv) / 3; d[i] = (((d[i - 1] ?? 50) * 2) + k[i]) / 3; j[i] = 3 * k[i] - 2 * d[i]; }
    if (isNeedleSignal(stochShort[i], stochLong[i])) signals.push({ idx: i, time: arr[i].time, label: 'B' });
  }
  return { k, d, j, stochShort, stochLong, signals };
}
export function calcIntradayKDJ(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [], o = opts || {}, L = arr.length;
  const n = Math.max(1, Math.floor(Number(o.n) || 9)), m1 = Math.max(1, Number(o.m1) || 3), m2 = Math.max(1, Number(o.m2) || 3);
  const k = mkArr(L), d = mkArr(L), j = mkArr(L);
  let prevK = 50, prevD = 50, prevRsv = null;
  for (let i = 0; i < L; i += 1) {
    const c = numOrNull(arr[i]?.close); if (c == null) continue;
    let lo = Infinity, hi = -Infinity;
    for (let a = Math.max(0, i - n + 1); a <= i; a += 1) {
      const ba = arr[a]; if (!ba) continue;
      const ca = numOrNull(ba.close), la = numOrNull(ba.low) ?? ca, ha = numOrNull(ba.high) ?? ca;
      if (la != null && la < lo) lo = la; if (ha != null && ha > hi) hi = ha;
    }
    prevRsv = (Number.isFinite(lo) && Number.isFinite(hi) && hi > lo) ? ((c - lo) / (hi - lo)) * 100 : (prevRsv ?? 50);
    prevK = ((m1 - 1) * prevK + prevRsv) / m1; prevD = ((m2 - 1) * prevD + prevK) / m2;
    k[i] = prevK; d[i] = prevD; j[i] = 3 * prevK - 2 * prevD;
  }
  return { k, d, j };
}
export function calcMACD(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [], o = opts || {}, L = arr.length;
  const fast = Math.max(1, Number(o.fast) || 12), slow = Math.max(1, Number(o.slow) || 26), sigN = Math.max(1, Number(o.signal) || 9);
  const dif = mkArr(L), dea = mkArr(L), histRaw = mkArr(L), hist = mkArr(L), cross = mkArr(L, false), signals = [];
  let ef = 0, es = 0;
  for (let i = 0; i < L; i += 1) {
    const c = arr[i].close; ef = i === 0 ? c : emaStep(c, ef, fast); es = i === 0 ? c : emaStep(c, es, slow);
    const m = ef - es, dv = (i === 0 || dea[i - 1] == null) ? m : emaStep(m, dea[i - 1], sigN);
    dif[i] = m; dea[i] = dv; histRaw[i] = m - dv; hist[i] = (m - dv) * 2;
    if (i > 0 && dif[i - 1] != null && ((dif[i - 1] < 0 && m > 0) || (dif[i - 1] > 0 && m < 0))) {
      const dir = m > 0 ? 1 : -1; cross[i] = true; signals.push({ idx: i, time: arr[i].time, dir, label: dir === 1 ? '多' : '空' });
    }
  }
  return { dif, dea, hist, histRaw, cross, signals };
}
export function calcRSI(bars, periods) {
  const arr = Array.isArray(bars) ? bars : [], ps = periods?.length ? periods : [6, 12, 24];
  return ps.map((s) => {
    const out = mkArr(arr.length); if (s < 1 || arr.length < 2) return out;
    let gain = null, loss = null;
    for (let i = 1; i < arr.length; i += 1) {
      const ch = arr[i].close - arr[i - 1].close;
      gain = smaWeight(Math.max(ch, 0), gain, s, 1); loss = smaWeight(Math.abs(ch), loss, s, 1);
      out[i] = i >= s ? (loss === 0 ? 100 : (gain / loss) * 100) : null;
    }
    return out;
  });
}
export function calcBrick(bars) {
  const arr = Array.isArray(bars) ? bars : [], L = arr.length, values = mkArr(L);
  let v2 = null, v4 = null, v5 = null;
  for (let i = 0; i < L; i += 1) {
    let hi = -Infinity, lo = Infinity;
    for (let x = Math.max(0, i - 3); x <= i; x += 1) { if (arr[x].high > hi) hi = arr[x].high; if (arr[x].low < lo) lo = arr[x].low; }
    const span = hi - lo;
    v2 = smaWeight(span === 0 ? 0 : ((hi - arr[i].close) / span) * 100 - 90, v2, 4, 1);
    v4 = smaWeight(span === 0 ? 0 : ((arr[i].close - lo) / span) * 100, v4, 6, 1);
    v5 = smaWeight(v4, v5, 6, 1);
    const b = v5 - v2; values[i] = Math.max(0, (b > 4 ? b : 0) - 4);
  }
  const candles = values.map((v, i) => { const pv = values[i - 1] ?? v; return { time: arr[i].time, open: pv, high: Math.max(pv, v), low: Math.min(pv, v), close: v }; });
  const rising = values.map((v, i) => (i > 0 && values[i - 1] < v ? 1 : 0)), reversals = [], streaks = [];
  let run = 1, dir = null;
  for (let i = 1; i < L; i += 1) {
    if (i >= 2 && rising[i - 1] === 0 && rising[i] === 1 && (values[i - 2] - values[i - 1]) > 0 && (values[i] - values[i - 1]) > ((values[i - 2] - values[i - 1]) * 2) / 3) reversals.push({ idx: i, time: arr[i].time, label: 'B' });
    const step = values[i] > values[i - 1] ? 1 : (values[i] < values[i - 1] ? -1 : 0);
    if (step === 0) { run = 1; dir = null; continue; }
    run = step === dir ? run + 1 : 1; dir = step;
    if (run % 4 === 0) streaks.push({ idx: i, time: arr[i].time, count: run, dir, label: String(run) });
  }
  return { values, candles, reversals, streaks };
}
export function calcAmvPct(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [], o = opts || {}, win = Math.max(20, Number(o.window) || 250);
  const minS = Math.max(1, Number(o.minSamples) || 20), smoothN = o.smooth === undefined ? 3 : Math.max(1, Number(o.smooth) || 1);
  const xs = arr.map((b) => (b?.amv != null && Number.isFinite(Number(b.amv)) ? Number(b.amv) : null)), n = xs.length, N = Math.min(win, n - 1), raw = mkArr(n);
  if (N >= minS) {
    for (let i = 1; i < n; i += 1) {
      const x = xs[i]; if (x == null) continue;
      let ss = 0, cnt = 0; for (let k = 1; k <= Math.min(N, i); k += 1) { const y = xs[i - k]; if (y != null) { cnt += 1; ss += x > y ? 1 : (x < y ? -1 : 0); } }
      if (cnt >= minS) raw[i] = 50 + (50 * ss) / cnt;
    }
  }
  return { raw, smoothed: raw.map((v, i) => { if (v == null) return null; let s = 0, c = 0; for (let k = Math.max(0, i - smoothN + 1); k <= i; k += 1) if (raw[k] != null) { s += raw[k]; c += 1; } return c ? s / c : null; }) };
}
export function amvStateRatio(amv, ma10, white) {
  if (amv == null || ma10 == null || white == null) return { state: null, t: null };
  const lo = Math.min(ma10, white), hi = Math.max(ma10, white), span = hi - lo;
  if (!(span > 0)) return amv >= hi ? { state: 'bull', t: 1 } : { state: 'bear', t: 0 };
  const t = (amv - lo) / span;
  return t <= 0 ? { state: 'bear', t: 0 } : (t >= 1 ? { state: 'bull', t: 1 } : { state: 'mid', t });
}

function dnSma(x, n, m) {
  const out = mkArr(x.length); let s = 0; while (s < x.length && !okNum(x[s])) s += 1;
  if (s >= x.length) return out;
  out[s] = x[s]; const a = m / n;
  for (let i = s + 1; i < x.length; i += 1) if (out[i - 1] !== null && okNum(x[i])) out[i] = a * x[i] + (1 - a) * out[i - 1];
  return out;
}
function dnEma(x, n) {
  const out = mkArr(x.length), a = 2 / (Math.max(1, n) + 1); let prev = null;
  for (let i = 0; i < x.length; i += 1) { if (!okNum(x[i])) { prev = null; continue; } prev = prev === null ? x[i] : prev + a * (x[i] - prev); out[i] = prev; }
  return out;
}
function dnRoll(x, n, kind, shift = 0) {
  const out = mkArr(x.length), N = Math.max(1, Math.floor(n)), full = kind === 'fmax' || kind === 'fmin';
  for (let i = full ? N - 1 : 0; i < x.length; i += 1) {
    const e = i - shift; if (e < 0) continue;
    let cnt = 0, sum = 0, best = null, bj = -1, bad = false;
    for (let k = e; k >= Math.max(0, e - N + 1); k -= 1) {
      if (!okNum(x[k])) { if (full) { bad = true; break; } continue; }
      cnt += 1; sum += x[k]; if (best === null || (kind === 'fmin' ? x[k] < best : x[k] > best)) { best = x[k]; bj = k; }
    }
    if (!bad && cnt) out[i] = kind === 'mean' ? sum / cnt : (kind === 'bars' ? e - bj : best);
  }
  return out;
}

export function calcDongnengK(kd) {
  const L = kd?.length || 0; if (!L) return { base: [], xd: [], sig: [] };
  const [o, h, lo, c, v] = ['open', 'high', 'low', 'close', 'volume'].map((f) => kd.map((b) => (b && okNum(b[f]) ? b[f] : null)));
  const lc = c.map((_, i) => (i > 0 ? c[i - 1] : null)), vp = v.map((_, i) => (i > 0 ? v[i - 1] : null));
  const deltaOf = (a) => a.map((x, i) => (okNum(x) && i > 0 && okNum(a[i - 1]) ? x - a[i - 1] : null));
  const diff = deltaOf(c), s1 = dnSma(diff.map((d) => (okNum(d) ? Math.max(d, 0) : null)), 3, 1), s2 = dnSma(diff.map((d) => (okNum(d) ? Math.abs(d) : null)), 3, 1);
  const rsi3 = s1.map((x, i) => (x === null || s2[i] === null ? null : (s2[i] === 0 ? 0 : (x / s2[i]) * 100)));
  const llv9 = dnRoll(lo, 9, 'fmin'), hhv9 = dnRoll(h, 9, 'fmax');
  const rsv = c.map((ci, i) => (!okNum(ci) || llv9[i] === null || hhv9[i] === null ? null : (hhv9[i] === llv9[i] ? 50 : ((ci - llv9[i]) / (hhv9[i] - llv9[i])) * 100)));
  const kv = dnSma(rsv, 3, 1), dv = dnSma(kv, 3, 1), n1 = deltaOf(kv.map((x, i) => (x === null || dv[i] === null ? null : 3 * x - 2 * dv[i]))), n2 = deltaOf(rsi3);
  const base = new Array(L), xd = new Array(L), volSlope = 0.2 / 3.5;
  for (let i = 0; i < L; i += 1) {
    const vr = (okNum(v[i]) && okNum(vp[i])) ? (vp[i] === 0 ? 1 : v[i] / vp[i]) : null;
    const yang = Boolean(okNum(c[i]) && okNum(o[i]) && okNum(lc[i]) && c[i] > o[i] && c[i] > lc[i]);
    const sd = (okNum(h[i]) && okNum(o[i]) && okNum(lc[i])) ? h[i] - Math.min(o[i], lc[i]) : null;
    const us = (okNum(sd) && okNum(h[i]) && okNum(c[i])) ? (sd === 0 ? 0 : (h[i] - c[i]) / sd) : null;
    const vm = (yang && okNum(vr) && vr >= 2.5) ? (vr >= 6 ? 1.2 : 1.0 + volSlope * (vr - 2.5)) : 1, sc = (yang && okNum(us)) ? (0.70 - us) * 1.3 : 1;
    base[i] = (okNum(n1[i]) && okNum(n2[i])) ? ((n1[i] + n2[i]) / 2) * sc * vm : null;
    const xd3 = (okNum(n1[i]) && okNum(n2[i]) && i > 0 && okNum(n1[i - 1]) && okNum(n2[i - 1])) ? ((n1[i] + n2[i]) - (n1[i - 1] + n2[i - 1])) : null;
    xd[i] = (yang && okNum(xd3) && xd3 > 0) ? (xd3 / 2) * sc * vm : 0;
  }
  const maV3 = dnRoll(v, 3, 'mean', 1), maV10 = dnRoll(v, 10, 'mean', 1), vday = dnRoll(v, 30, 'bars');
  const [m14, m28, m57, m114] = [14, 28, 57, 114].map((p) => dnRoll(c, p, 'mean'));
  const dynY = c.map((_, i) => (okNum(m14[i]) && okNum(m28[i]) && okNum(m57[i]) && okNum(m114[i]) ? (m14[i] + m28[i] + m57[i] + m114[i]) / 4 : null));
  const dynW = dnEma(dnEma(c, 10), 10), hhvV40 = dnRoll(v, 40, 'max'), hhvC30 = dnRoll(c, 30, 'max');
  const sig = c.map((c0, i) => {
    const kk = vday[i]; let ng = null;
    if (okNum(kk) && i - kk - 1 >= 0 && okNum(c[i - kk]) && okNum(c[i - kk - 1]) && okNum(o[i - kk])) ng = c[i - kk] >= c[i - kk - 1] || c[i - kk] >= o[i - kk];
    const glFar = ng === false && okNum(kk) && kk >= 12, notGlT = ng === true;
    const y = dynY[i], yp = i > 0 ? dynY[i - 1] : null, w = dynW[i], wp = i > 0 ? dynW[i - 1] : null, c1 = lc[i], vv = v[i], vp0 = vp[i], m3 = maV3[i], m10 = maV10[i], bi = base[i], xi = xd[i];
    const bx = (tb, tx, eq) => (okNum(bi) && (eq ? bi >= tb : bi > tb)) || (okNum(xi) && (eq ? xi >= tx : xi > tx));
    const t1 = Boolean((okNum(y) && okNum(yp) && y >= yp * 0.999) || (okNum(w) && okNum(wp) && w >= wp) || (okNum(c0) && okNum(c1) && ((okNum(w) && okNum(wp) && c0 > w && c1 <= wp) || (okNum(y) && okNum(yp) && c0 > y && c1 <= yp))));
    const vrOk = okNum(vv) && okNum(vp0) && vp0 !== 0;
    const v2x = vrOk && okNum(c0) && okNum(c1) && okNum(m3) && c1 !== 0 && m3 !== 0 && vv / vp0 > 1.8 && c0 > c1 && ((c0 - c1) / c1) * 100 > 3.5 && vv / m3 > 1.4;
    const loOk = bx(13, 18) && ((okNum(vv) && okNum(hhvV40[i]) && vv === hhvV40[i]) || (okNum(c0) && okNum(hhvC30[i]) && c0 === hhvC30[i]));
    const ek2 = okNum(vv) && okNum(vp0) && vv > vp0 * 1.5 && okNum(m3) && vv > m3 && bx(35, 45, true) && okNum(c0) && okNum(w) && c0 >= w && (notGlT || glFar);
    const ek1 = okNum(vv) && okNum(vp0) && vv > vp0 && okNum(m10) && vv > m10 && bx(40, 50, true) && t1 && notGlT;
    return Boolean(ek1 || ek2 || (v2x && (bx(30, 40) || loOk) && notGlT) || (vrOk && vv / vp0 > 3.6 && bx(20, 20)) || (vrOk && okNum(c0) && okNum(o[i]) && vv / vp0 > 8 && c0 > o[i] && bx(10, 15)));
  });
  return { base, xd, sig };
}

export function classifyAmountBar(bar, prevBar, prevPrevBar, code) {
  const limP = amtLimitPct(code), pc = prevBar ? prevBar.close : null;
  const zt = pc > 0 && bar.close >= (Math.round(pc * (1 + limP) * 100) / 100) * 0.998, dt = pc > 0 && bar.close <= (Math.round(pc * (1 - limP) * 100) / 100) * 1.001;
  const fakeBear = bar.close < bar.open && pc != null && bar.close > pc, fakeBull = bar.close > bar.open && pc != null && bar.close < pc;
  const [kind, token, hollow, topBandToken] = zt ? ['zt', 'amtGold', true, null] : dt ? ['dt', 'amtPurple', false, null]
    : fakeBear ? ['fakeBear', 'amtGreen', true, 'amtRed'] : fakeBull ? ['fakeBull', 'amtRed', true, 'amtGreen']
    : (bar.close === pc && bar.close === bar.open) ? ['flat', 'amtGray', true, null]
    : (bar.close >= bar.open && (pc == null || bar.close >= pc)) ? ['bull', 'amtRed', true, null]
    : (bar.close <= bar.open && (pc == null || bar.close <= pc)) ? ['bear', 'amtGreen', false, null]
    : bar.close >= bar.open ? ['bull', 'amtRed', true, null] : ['bear', 'amtGreen', false, null];
  const v = bar.amount ?? 0, pa = prevBar?.amount > 0 ? prevBar.amount : null, ppa = prevPrevBar?.amount > 0 ? prevPrevBar.amount : null;
  const ratio = pa != null ? v / pa : null, halfVol = ratio != null && ratio <= 0.51;
  const doubleVol = ratio != null && ratio >= 1.8 && (bar.close >= bar.open || (pc != null && bar.close >= pc));
  const doubleDoubleVol = Boolean(doubleVol && pa != null && ppa != null && pa / ppa >= 1.8 && (prevBar.close >= prevBar.open || (prevPrevBar.close != null && prevBar.close >= prevPrevBar.close)));
  return { kind, token, hollow, topBandToken, halfVol, doubleVol, doubleDoubleVol, prevAmount: pa, prevPrevAmount: ppa };
}
export const classifyAmountSeries = (bars, code) => (Array.isArray(bars) ? bars : []).map((b, i, a) => classifyAmountBar(b, a[i - 1] || null, a[i - 2] || null, code));

export function tradedMinutesOf(now) {
  const d = now instanceof Date ? now : new Date(now ?? Date.now());
  if (d.getDay() === 0 || d.getDay() === 6) return null;
  const m = d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
  return (m < 570 || m >= 900) ? null : tradingMin(m);
}
export function uShapeProgress(hhmm) {
  const v = Number(digits(hhmm).slice(0, 4)); if (!(v >= 930)) return null;
  let left = Math.max(0, Math.min(240, tradingMin(Math.floor(v / 100) * 60 + (v % 100)))), acc = 0;
  for (let i = 0; i < U_SEG.length && left > 0; i += 1) { const use = Math.min(left, U_SEG[i][0]); acc += (U_SEG[i][1] * use) / U_SEG[i][0]; left -= use; }
  return acc;
}
export function buildIntradayVolProfile(payload) {
  const pts = payload?.points || [], slots = payload?.session?.slots || []; if (!pts.length || !slots.length) return null;
  const by = Object.create(null); pts.forEach((x) => { const t = digits(x?.t).slice(0, 4); if (t.length === 4) by[t] = (by[t] || 0) + (Number(x.volume) || 0); });
  let tot = 0; const sl = [], cum = []; slots.forEach((s) => { const t = digits(s).slice(0, 4); if (t.length === 4) { sl.push(t); tot += by[t] || 0; cum.push(tot); } });
  return tot > 0 ? { slots: sl, cum: cum.map((x) => x / tot) } : null;
}
export function mergeIntradayVolProfiles(list) {
  const valid = (Array.isArray(list) ? list : []).filter((p) => p?.slots?.length);
  return valid.length ? { slots: valid[0].slots, cum: valid[0].slots.map((_, i) => { let s = 0, c = 0; valid.forEach((p) => { if (p.cum[i] != null) { s += p.cum[i]; c += 1; } }); return c ? s / c : null; }) } : null;
}
export function calcVirtualVolume(bars, opts) {
  const o = opts || {}; if ((o.period || 'd') !== 'd' || !bars?.length) return null;
  const now = o.now instanceof Date ? o.now : new Date(o.now ?? Date.now()), pad = (x) => (x < 10 ? '0' + x : String(x));
  const last = bars[bars.length - 1], today8 = '' + now.getFullYear() + pad(now.getMonth() + 1) + pad(now.getDate());
  if (digits(last?.t8 || last?.t).slice(0, 8) !== today8) return null;
  const tm = tradedMinutesOf(now), lin = tm != null ? tm / 240 : 0; if (!(lin >= 1 / 48 && lin < 1)) return null;
  const hhmm = pad(now.getHours()) + pad(now.getMinutes());
  let prog = null, source = 'linear';
  const prof = o.profile || (Array.isArray(o.historyPayloads) ? mergeIntradayVolProfiles(o.historyPayloads.map(buildIntradayVolProfile)) : null);
  if (prof?.slots) {
    const v = Number(hhmm); let idx = -1;
    for (let i = 0; i < prof.slots.length; i += 1) { if (Number(prof.slots[i]) <= v) idx = i; else break; }
    if (idx >= 0 && prof.cum[idx] > 0.02 && prof.cum[idx] < 0.999) { prog = prof.cum[idx]; source = 'profile'; }
  }
  if (prog == null) { const up = uShapeProgress(hhmm); if (up > 0.02 && up < 0.999) { prog = up; source = 'u_shape'; } }
  if (prog == null) { prog = lin; source = 'linear'; }
  if (!(prog > 0.02) || prog >= 0.999) return null;
  const amt = numOrNull(last.amount);
  return { idx: bars.length - 1, progress: prog, estimatedAmount: amt != null ? amt / prog : null, source };
}

export { calcDailyChips } from './chips_calc.js?v=0.9.72';
