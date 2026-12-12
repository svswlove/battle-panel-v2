/**
 * K线 v2 纯数学指标计算库（纯 ESM，零 DOM，零裸色值，Node 可直接单测）。
 * 口径与 legacy/kline_lc.js 逐项对齐。
 */

import { amtLimitPct } from './store.js?v=0.9.72';

const EPS = 1e-4;
const U_SEG = [[30, 0.18], [90, 0.27], [90, 0.28], [30, 0.27]];
const okNum = (x) => typeof x === 'number' && Number.isFinite(x);
const numOr0 = (x) => (x == null || x === '' || Number.isNaN(+x) ? 0 : +x);
const numOrNull = (x) => (x == null || x === '' || Number.isNaN(+x) ? null : +x);
const emaStep = (v, prev, n) => prev + (2 / (n + 1)) * (v - prev);
const smaWeight = (v, prev, s, n) => (prev == null ? v : (n * v + (s - n) * prev) / s);

// ================= 时间与 K 线规整 =================

export function toTs(t) {
  if (t == null) return null;
  const s = String(t).replace(/\D/g, ''); if (s.length < 8) return null;
  const dt = new Date(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8), s.length >= 12 ? +s.slice(8, 10) : 0, s.length >= 12 ? +s.slice(10, 12) : 0, s.length >= 14 ? +s.slice(12, 14) : 0);
  return Number.isNaN(dt.getTime()) ? null : dt.getTime();
}
export function toTsMinute(date8, hhmm) {
  const d = String(date8 || '').replace(/\D/g, ''); const t = String(hhmm || '').replace(/\D/g, '');
  if (d.length !== 8 || t.length < 4) return null;
  const mo = +d.slice(4, 6) - 1; const da = +d.slice(6, 8); const h = +t.slice(0, 2); const mi = +t.slice(2, 4); const se = t.length >= 6 ? +t.slice(4, 6) : 0;
  if (h > 23 || mi > 59 || se > 59 || mo < 0 || mo > 11 || da < 1 || da > 31) return null;
  const dt = new Date(+d.slice(0, 4), mo, da, h, mi, se); return Number.isNaN(dt.getTime()) ? null : dt.getTime();
}
export function lcTime(ms) {
  if (ms == null) return null;
  const d = new Date(ms);
  return Number.isNaN(d.getTime()) ? null : Math.floor(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds()) / 1000);
}

function buildMfMap(bars, mfPayload) {
  const map = Object.create(null);
  if (!mfPayload || typeof mfPayload !== 'object') return map;
  if (!Array.isArray(mfPayload['主力资金']) && !Array.isArray(mfPayload['占成交'])) return mfPayload;
  const A = (a) => (Array.isArray(a) ? a : []);
  const k1 = A(mfPayload['主力资金']); const k2 = A(mfPayload['主买']);
  const k3 = A(mfPayload['占成交']); const k4 = A(mfPayload['占流通']); const k5 = A(mfPayload.q);
  for (let i = 0; i < bars.length; i += 1) {
    const d8 = bars[i] ? String(bars[i].t || '').replace(/\D/g, '').slice(0, 8) : '';
    if (d8.length !== 8) continue;
    const row = { mfMain: numOrNull(k1[i]), mfBuy: numOrNull(k2[i]), mfZc: numOrNull(k3[i]), mfZlt: numOrNull(k4[i]), mfQ: numOrNull(k5[i]) };
    map[d8] = (row.mfMain != null || row.mfZc != null || row.mfZlt != null) ? row : null;
  }
  return map;
}

export function toKLineData(bars, mfPayload) {
  if (!Array.isArray(bars)) return [];
  const mfMap = buildMfMap(bars, mfPayload);
  const out = [];
  for (let i = 0; i < bars.length; i += 1) {
    const b = bars[i]; if (!b) continue;
    const ts = b.timestamp != null ? numOrNull(b.timestamp) : toTs(b.t);
    if (ts == null) continue;
    const d8 = String(b.t8 || b.t || '').replace(/\D/g, '').slice(0, 8);
    const mf = (d8 && mfMap[d8]) ? mfMap[d8] : (b.mf || null);
    out.push({
      timestamp: ts, time: lcTime(ts),
      open: numOr0(b.o != null ? b.o : b.open), high: numOr0(b.h != null ? b.h : b.high),
      low: numOr0(b.l != null ? b.l : b.low), close: numOr0(b.c != null ? b.c : b.close),
      volume: numOr0(b.v != null ? b.v : b.volume),
      yellow: numOrNull(b.yellow), white: numOrNull(b.white), amv: numOrNull(b.amv), amvMa: numOrNull(b.amvMa), amvWhite: numOrNull(b.amvWhite),
      amount: numOrNull(b.amount), turnover: numOrNull(b.turnover), amp: numOrNull(b.amp), chg: numOrNull(b.chg),
      mf, mfMain: mf ? mf.mfMain : null, mfBuy: mf ? mf.mfBuy : null, mfZc: mf ? mf.mfZc : null, mfZlt: mf ? mf.mfZlt : null, mfQ: mf ? mf.mfQ : null,
      t8: String(b.t8 != null ? b.t8 : (b.t != null ? b.t : '')),
    });
  }
  out.sort((a, b) => a.timestamp - b.timestamp);
  return out;
}

// ================= MA / 黄白线 / BOLL / 超级趋势 =================

export function calcMA(bars, period, field) {
  const arr = Array.isArray(bars) ? bars : []; const n = Math.max(1, Math.floor(Number(period) || 1));
  const f = field || 'close'; const out = new Array(arr.length).fill(null); let sum = 0;
  for (let i = 0; i < arr.length; i += 1) {
    const v = arr[i] && arr[i][f] != null ? Number(arr[i][f]) : 0; sum += Number.isFinite(v) ? v : 0;
    if (i >= n) { const old = arr[i - n] && arr[i - n][f] != null ? Number(arr[i - n][f]) : 0; sum -= Number.isFinite(old) ? old : 0; }
    if (i >= n - 1) out[i] = sum / n;
  }
  return out;
}
export function calcYellowWhite(bars) {
  const arr = Array.isArray(bars) ? bars : []; const L = arr.length;
  const white = new Array(L).fill(null); const yellow = new Array(L).fill(null);
  const m14 = calcMA(arr, 14, 'close'); const m28 = calcMA(arr, 28, 'close');
  const m57 = calcMA(arr, 57, 'close'); const m114 = calcMA(arr, 114, 'close');
  let e1 = 0; let e2 = 0;
  for (let i = 0; i < L; i += 1) {
    e1 = i === 0 ? arr[i].close : emaStep(arr[i].close, e1, 10); e2 = i === 0 ? e1 : emaStep(e1, e2, 10); white[i] = e2;
    if (m14[i] != null && m28[i] != null && m57[i] != null && m114[i] != null) yellow[i] = (m14[i] + m28[i] + m57[i] + m114[i]) / 4;
  }
  return { yellow, white };
}
export function calcBOLL(bars, period, mult) {
  const arr = Array.isArray(bars) ? bars : []; const n = Math.max(1, Math.floor(Number(period) || 20));
  const k = mult === undefined ? 2 : Number(mult); const mid = calcMA(arr, n, 'close');
  const up = new Array(arr.length).fill(null); const dn = new Array(arr.length).fill(null);
  for (let i = 0; i < arr.length; i += 1) {
    if (mid[i] == null) continue;
    let s = 0; for (let j = i - n + 1; j <= i; j += 1) s += (arr[j].close - mid[i]) ** 2;
    const sd = Math.sqrt(s / n); up[i] = mid[i] + k * sd; dn[i] = mid[i] - k * sd;
  }
  return { mid, up, dn };
}
export function calcSupertrend(bars, opts) {
  const arr = Array.isArray(bars) ? bars : []; const o = opts || {}; const n = arr.length;
  const period = Math.max(1, Math.floor(Number(o.period) || 10)); const mult = o.mult === undefined ? 3 : Number(o.mult);
  const src = o.src === undefined ? 0 : Number(o.src); const atrAlgo = o.atrAlgo === undefined ? 1 : Number(o.atrAlgo);
  const tr = arr.map((b, i) => (i === 0 ? b.high - b.low : Math.max(b.high - b.low, Math.abs(b.high - arr[i - 1].close), Math.abs(b.low - arr[i - 1].close))));
  const atr = new Array(n).fill(null);
  if (atrAlgo === 0) { for (let i = period - 1; i < n; i += 1) { let s = 0; for (let j = i - period + 1; j <= i; j += 1) s += tr[j]; atr[i] = s / period; } }
  else if (n >= period) {
    let prev = 0; for (let i = 0; i < period; i += 1) prev += tr[i];
    prev /= period; atr[period - 1] = prev;
    for (let i = period; i < n; i += 1) { prev = (prev * (period - 1) + tr[i]) / period; atr[i] = prev; }
  }
  const lower = new Array(n).fill(null); const upper = new Array(n).fill(null);
  const dir = new Array(n).fill(1); const upLine = new Array(n).fill(null); const dnLine = new Array(n).fill(null);
  const dots = []; const flips = []; let d = 1; let pl = null; let pu = null;
  for (let i = 0; i < n; i += 1) {
    const b = arr[i]; const av = atr[i];
    const basis = src === 0 ? (b.high + b.low) * 0.5 : (src === 1 ? b.close : (b.high + b.open + b.low + b.close) * 0.25);
    if (av === null) { dir[i] = d; continue; }
    const ru = basis + av * mult; const rl = basis - av * mult;
    const fl = pl === null ? rl : (arr[i - 1].close >= pl ? Math.max(rl, pl) : rl);
    const fu = pl === null ? ru : (arr[i - 1].close <= pu ? Math.min(ru, pu) : ru);
    if (d === 1 && b.close < fl) d = -1; else if (d === -1 && b.close > fu) d = 1;
    pl = fl; pu = fu; lower[i] = fl; upper[i] = fu; dir[i] = d;
    if (d === 1) upLine[i] = fl; else dnLine[i] = fu;
    if (i > 0 && dir[i] !== dir[i - 1]) { flips.push(i); dots.push({ i, dir: d, price: d === 1 ? fl : fu }); }
  }
  const segments = []; let start = -1; let curDir = null;
  const pushSeg = (sd, from, to) => { const values = new Array(n).fill(null); for (let k = from; k <= to; k += 1) values[k] = sd === 1 ? lower[k] : upper[k]; segments.push({ dir: sd, from, to, values }); };
  for (let i = 0; i < n; i += 1) {
    const dv = dir[i]; const val = dv === 1 ? lower[i] : upper[i];
    if (val == null) { if (start >= 0) { pushSeg(curDir, start, i - 1); start = -1; curDir = null; } continue; }
    if (start < 0) { start = i; curDir = dv; } else if (dv !== curDir) { pushSeg(curDir, start, i - 1); start = i; curDir = dv; }
  }
  if (start >= 0) pushSeg(curDir, start, n - 1);
  return { lower, upper, dir, upLine, dnLine, dots, flips, segments };
}

// ================= KDJ / MACD / RSI / 砖形图 / AMV 分位 =================

function stochRange(bars, i, n, useHigh) {
  if (i < n - 1) return null;
  let lo = Infinity; let hi = -Infinity;
  for (let a = i - n + 1; a <= i; a += 1) {
    if (bars[a].low < lo) lo = bars[a].low;
    const hv = useHigh ? bars[a].high : bars[a].close;
    if (hv > hi) hi = hv;
  }
  return (!Number.isFinite(lo) || !Number.isFinite(hi)) ? null : ((bars[i].close - lo) / (hi - lo + EPS)) * 100;
}

export const isNeedleSignal = (sh, lg) => (sh != null && lg != null && Number.isFinite(sh) && Number.isFinite(lg) && ((lg >= 85 && sh <= 30) || (lg >= 80 && sh <= 20)));

export function calcKDJ(bars, opts) {
  const arr = Array.isArray(bars) ? bars : []; const o = opts || {};
  const rsvN = Math.max(1, Number(o.rsv) || 9); const shortN = Math.max(1, Number(o.short) || 3); const longN = Math.max(1, Number(o.long) || 21);
  const L = arr.length;
  const k = new Array(L).fill(null); const d = new Array(L).fill(null); const j = new Array(L).fill(null);
  const stochShort = new Array(L).fill(null); const stochLong = new Array(L).fill(null); const signals = [];
  for (let i = 0; i < L; i += 1) {
    stochShort[i] = stochRange(arr, i, shortN, false); stochLong[i] = stochRange(arr, i, longN, false);
    const rv = stochRange(arr, i, rsvN, true);
    if (rv != null) {
      const K = (((i > 0 && k[i - 1] != null) ? k[i - 1] : 50) * 2 + rv) / 3;
      const D = (((i > 0 && d[i - 1] != null) ? d[i - 1] : 50) * 2 + K) / 3;
      k[i] = K; d[i] = D; j[i] = 3 * K - 2 * D;
    }
    if (isNeedleSignal(stochShort[i], stochLong[i])) signals.push({ idx: i, time: arr[i].time, label: 'B' });
  }
  return { k, d, j, stochShort, stochLong, signals };
}
export function calcIntradayKDJ(bars, opts) {
  const arr = Array.isArray(bars) ? bars : []; const o = opts || {}; const L = arr.length;
  const n = Math.max(1, Math.floor(Number(o.n) || 9)); const m1 = Math.max(1, Number(o.m1) || 3); const m2 = Math.max(1, Number(o.m2) || 3);
  const k = new Array(L).fill(null); const d = new Array(L).fill(null); const j = new Array(L).fill(null);
  let prevK = 50; let prevD = 50; let prevRsv = null;
  for (let i = 0; i < L; i += 1) {
    const c = numOrNull(arr[i]?.close); if (c == null) continue;
    let lo = Infinity; let hi = -Infinity;
    for (let a = Math.max(0, i - n + 1); a <= i; a += 1) {
      const ba = arr[a]; if (!ba) continue;
      const ca = numOrNull(ba.close); const la = numOrNull(ba.low) ?? ca; const ha = numOrNull(ba.high) ?? ca;
      if (la != null && la < lo) lo = la; if (ha != null && ha > hi) hi = ha;
    }
    const rsv = (Number.isFinite(lo) && Number.isFinite(hi) && hi > lo) ? ((c - lo) / (hi - lo)) * 100 : (prevRsv ?? 50);
    prevRsv = rsv; prevK = ((m1 - 1) * prevK + rsv) / m1; prevD = ((m2 - 1) * prevD + prevK) / m2;
    k[i] = prevK; d[i] = prevD; j[i] = 3 * prevK - 2 * prevD;
  }
  return { k, d, j };
}
export function calcMACD(bars, opts) {
  const arr = Array.isArray(bars) ? bars : []; const o = opts || {};
  const fast = Math.max(1, Number(o.fast) || 12); const slow = Math.max(1, Number(o.slow) || 26); const sigN = Math.max(1, Number(o.signal) || 9);
  const L = arr.length;
  const dif = new Array(L).fill(null); const dea = new Array(L).fill(null);
  const histRaw = new Array(L).fill(null); const hist = new Array(L).fill(null);
  const cross = new Array(L).fill(false); const signals = [];
  let ef = 0; let es = 0;
  for (let i = 0; i < L; i += 1) {
    const c = arr[i].close;
    ef = i === 0 ? c : emaStep(c, ef, fast); es = i === 0 ? c : emaStep(c, es, slow);
    const m = ef - es; const dv = (i === 0 || dea[i - 1] == null) ? m : emaStep(m, dea[i - 1], sigN);
    dif[i] = m; dea[i] = dv; histRaw[i] = m - dv; hist[i] = (m - dv) * 2;
    if (i > 0 && dif[i - 1] != null) {
      if (dif[i - 1] < 0 && m > 0) { cross[i] = true; signals.push({ idx: i, time: arr[i].time, dir: 1, label: '多' }); }
      else if (dif[i - 1] > 0 && m < 0) { cross[i] = true; signals.push({ idx: i, time: arr[i].time, dir: -1, label: '空' }); }
    }
  }
  return { dif, dea, hist, histRaw, cross, signals };
}

export function calcRSI(bars, periods) {
  const arr = Array.isArray(bars) ? bars : [];
  const ps = Array.isArray(periods) && periods.length ? periods : [6, 12, 24];
  return ps.map((s) => {
    const out = new Array(arr.length).fill(null);
    if (s < 1 || arr.length < 2) return out;
    let gain = null; let loss = null;
    for (let i = 1; i < arr.length; i += 1) {
      const ch = arr[i].close - arr[i - 1].close;
      gain = smaWeight(Math.max(ch, 0), gain, s, 1); loss = smaWeight(Math.abs(ch), loss, s, 1);
      out[i] = i >= s ? (loss === 0 ? 100 : (gain / loss) * 100) : null;
    }
    return out;
  });
}

export function calcBrick(bars) {
  const arr = Array.isArray(bars) ? bars : []; const L = arr.length;
  const values = new Array(L).fill(null);
  let v2 = null; let v4 = null; let v5 = null;
  for (let i = 0; i < L; i += 1) {
    let hi = -Infinity; let lo = Infinity;
    for (let x = Math.max(0, i - 3); x <= i; x += 1) { if (arr[x].high > hi) hi = arr[x].high; if (arr[x].low < lo) lo = arr[x].low; }
    const span = hi - lo;
    v2 = smaWeight(span === 0 ? 0 : ((hi - arr[i].close) / span) * 100 - 90, v2, 4, 1);
    v4 = smaWeight(span === 0 ? 0 : ((arr[i].close - lo) / span) * 100, v4, 6, 1);
    v5 = smaWeight(v4, v5, 6, 1);
    const b = v5 - v2;
    values[i] = Math.max(0, (b > 4 ? b : 0) - 4);
  }
  const candles = values.map((v, i) => { const pv = (i > 0 && values[i - 1] != null) ? values[i - 1] : v; return { time: arr[i].time, open: pv, high: Math.max(pv, v), low: Math.min(pv, v), close: v }; });
  const rising = values.map((v, i) => (i > 0 && values[i - 1] < v ? 1 : 0));
  const reversals = []; const streaks = []; let run = 1; let dir = null;
  for (let i = 1; i < L; i += 1) {
    if (i >= 2 && rising[i - 1] === 0 && rising[i] === 1 && (values[i - 2] - values[i - 1]) > 0 && (values[i] - values[i - 1]) > ((values[i - 2] - values[i - 1]) * 2) / 3) {
      reversals.push({ idx: i, time: arr[i].time, label: 'B' });
    }
    const step = values[i] > values[i - 1] ? 1 : (values[i] < values[i - 1] ? -1 : 0);
    if (step === 0) { run = 1; dir = null; continue; }
    run = step === dir ? run + 1 : 1; dir = step;
    if (run % 4 === 0) streaks.push({ idx: i, time: arr[i].time, count: run, dir, label: String(run) });
  }
  return { values, candles, reversals, streaks };
}

export function calcAmvPct(bars, opts) {
  const arr = Array.isArray(bars) ? bars : []; const o = opts || {};
  const win = Math.max(20, Number(o.window) || 250); const minS = Math.max(1, Number(o.minSamples) || 20);
  const smoothN = o.smooth === undefined ? 3 : Math.max(1, Number(o.smooth) || 1);
  const xs = arr.map((b) => (b && b.amv != null && Number.isFinite(Number(b.amv)) ? Number(b.amv) : null));
  const n = xs.length; const N = Math.min(win, n - 1); const raw = new Array(n).fill(null);
  if (N >= minS) {
    for (let i = 1; i < n; i += 1) {
      const x = xs[i]; if (x == null) continue;
      let ss = 0; let cnt = 0;
      for (let k = 1; k <= Math.min(N, i); k += 1) { const y = xs[i - k]; if (y != null) { cnt += 1; if (x > y) ss += 1; else if (x < y) ss -= 1; } }
      if (cnt >= minS) raw[i] = 50 + (50 * ss) / cnt;
    }
  }
  const smoothed = raw.map((v, i) => {
    if (v == null) return null;
    let s = 0; let c = 0;
    for (let k = Math.max(0, i - smoothN + 1); k <= i; k += 1) if (raw[k] != null) { s += raw[k]; c += 1; }
    return c ? s / c : null;
  });
  return { raw, smoothed };
}

export function amvStateRatio(amv, ma10, white) {
  if (amv == null || ma10 == null || white == null) return { state: null, t: null };
  const lo = Math.min(ma10, white); const hi = Math.max(ma10, white); const span = hi - lo;
  if (!(span > 0)) return amv >= hi ? { state: 'bull', t: 1 } : { state: 'bear', t: 0 };
  const t = (amv - lo) / span;
  return t <= 0 ? { state: 'bear', t: 0 } : (t >= 1 ? { state: 'bull', t: 1 } : { state: 'mid', t });
}

// ================= 动能K 染色 =================

function dnSma(x, n, m) {
  const out = new Array(x.length).fill(null);
  let s = 0; while (s < x.length && !okNum(x[s])) s += 1;
  if (s >= x.length) return out;
  out[s] = x[s]; const a = m / n;
  for (let i = s + 1; i < x.length; i += 1) if (out[i - 1] !== null && okNum(x[i])) out[i] = a * x[i] + (1 - a) * out[i - 1];
  return out;
}
function dnEma(x, n) {
  const out = new Array(x.length).fill(null); const a = 2 / (Math.max(1, n) + 1); let prev = null;
  for (let i = 0; i < x.length; i += 1) { if (!okNum(x[i])) { prev = null; continue; } prev = prev === null ? x[i] : prev + a * (x[i] - prev); out[i] = prev; }
  return out;
}
function dnRollFull(x, n, isMax) {
  const out = new Array(x.length).fill(null); const N = Math.max(1, Math.floor(n));
  for (let i = N - 1; i < x.length; i += 1) {
    let best = null; let bad = false;
    for (let k = i - N + 1; k <= i; k += 1) { if (!okNum(x[k])) { bad = true; break; } if (best === null || (isMax ? x[k] > best : x[k] < best)) best = x[k]; }
    if (!bad) out[i] = best;
  }
  return out;
}
function dnRollStep(x, n, kind, shift) {
  const out = new Array(x.length).fill(null); const N = Math.max(1, Math.floor(n)); const sh = shift || 0;
  for (let i = 0; i < x.length; i += 1) {
    const e = i - sh; if (e < 0) continue;
    let cnt = 0; let sum = 0; let best = null;
    for (let k = Math.max(0, e - N + 1); k <= e; k += 1) { if (!okNum(x[k])) continue; cnt += 1; sum += x[k]; if (best === null || x[k] > best) best = x[k]; }
    if (cnt) out[i] = kind === 'mean' ? sum / cnt : (kind === 'sum' ? sum : best);
  }
  return out;
}
function dnHhvBars(x, n) {
  const out = new Array(x.length).fill(null); const N = Math.max(1, Math.floor(n));
  for (let i = 0; i < x.length; i += 1) {
    let best = null; let bj = -1;
    for (let k = i; k >= Math.max(0, i - N + 1); k -= 1) if (okNum(x[k]) && (best === null || x[k] > best)) { best = x[k]; bj = k; }
    if (bj >= 0) out[i] = i - bj;
  }
  return out;
}

export function calcDongnengK(kd) {
  const L = (kd && kd.length) ? kd.length : 0;
  if (!L) return { base: [], xd: [], sig: [] };
  const o = kd.map((b) => (b && okNum(b.open) ? b.open : null)); const h = kd.map((b) => (b && okNum(b.high) ? b.high : null));
  const lo = kd.map((b) => (b && okNum(b.low) ? b.low : null)); const c = kd.map((b) => (b && okNum(b.close) ? b.close : null));
  const v = kd.map((b) => (b && okNum(b.volume) ? b.volume : null));
  const lc = c.map((_, i) => (i > 0 ? c[i - 1] : null));
  const diff = c.map((ci, i) => (okNum(ci) && okNum(lc[i]) ? ci - lc[i] : null));
  const s1 = dnSma(diff.map((d) => (okNum(d) ? Math.max(d, 0) : null)), 3, 1);
  const s2 = dnSma(diff.map((d) => (okNum(d) ? Math.abs(d) : null)), 3, 1);
  const rsi3 = s1.map((x, i) => (x === null || s2[i] === null ? null : (s2[i] === 0 ? 0 : (x / s2[i]) * 100)));
  const llv9 = dnRollFull(lo, 9, false); const hhv9 = dnRollFull(h, 9, true);
  const rsv = c.map((ci, i) => (!okNum(ci) || llv9[i] === null || hhv9[i] === null ? null : (hhv9[i] === llv9[i] ? 50 : ((ci - llv9[i]) / (hhv9[i] - llv9[i])) * 100)));
  const kv = dnSma(rsv, 3, 1); const dv = dnSma(kv, 3, 1);
  const jv = kv.map((x, i) => (x === null || dv[i] === null ? null : 3 * x - 2 * dv[i]));
  const n1 = jv.map((x, i) => (okNum(x) && i > 0 && okNum(jv[i - 1]) ? x - jv[i - 1] : null));
  const n2 = rsi3.map((x, i) => (okNum(x) && i > 0 && okNum(rsi3[i - 1]) ? x - rsi3[i - 1] : null));
  const vp = v.map((_, i) => (i > 0 ? v[i - 1] : null));
  const volSlope = (1.2 - 1.0) / (6.0 - 2.5);
  const base = new Array(L); const xd = new Array(L);
  for (let i = 0; i < L; i += 1) {
    const vr = (okNum(v[i]) && okNum(vp[i])) ? (vp[i] === 0 ? 1 : v[i] / vp[i]) : null;
    const yang = Boolean(okNum(c[i]) && okNum(o[i]) && okNum(lc[i]) && c[i] > o[i] && c[i] > lc[i]);
    const sd = (okNum(h[i]) && okNum(o[i]) && okNum(lc[i])) ? h[i] - Math.min(o[i], lc[i]) : null;
    const us = (okNum(sd) && okNum(h[i]) && okNum(c[i])) ? (sd === 0 ? 0 : (h[i] - c[i]) / sd) : null;
    const vm = (yang && okNum(vr) && vr >= 2.5) ? (vr >= 6 ? 1.2 : 1.0 + volSlope * (vr - 2.5)) : 1;
    const sc = (yang && okNum(us)) ? (0.70 - us) * 1.3 : 1;
    base[i] = (okNum(n1[i]) && okNum(n2[i])) ? ((n1[i] + n2[i]) / 2) * sc * vm : null;
    const xd3 = (okNum(n1[i]) && okNum(n2[i]) && i > 0 && okNum(n1[i - 1]) && okNum(n2[i - 1])) ? ((n1[i] + n2[i]) - (n1[i - 1] + n2[i - 1])) : null;
    xd[i] = (yang && okNum(xd3) && xd3 > 0) ? (xd3 / 2) * sc * vm : 0;
  }
  const maV3 = dnRollStep(v, 3, 'mean', 1); const maV10 = dnRollStep(v, 10, 'mean', 1); const vday = dnHhvBars(v, 30);
  const m14 = dnRollStep(c, 14, 'mean', 0); const m28 = dnRollStep(c, 28, 'mean', 0);
  const m57 = dnRollStep(c, 57, 'mean', 0); const m114 = dnRollStep(c, 114, 'mean', 0);
  const dynY = c.map((_, i) => (okNum(m14[i]) && okNum(m28[i]) && okNum(m57[i]) && okNum(m114[i]) ? (m14[i] + m28[i] + m57[i] + m114[i]) / 4 : null));
  const dynW = dnEma(dnEma(c, 10), 10);
  const hhvV40 = dnRollStep(v, 40, 'max', 0); const hhvC30 = dnRollStep(c, 30, 'max', 0);
  const sig = c.map((c0, i) => {
    const kk = vday[i]; let ng = null;
    if (okNum(kk) && i - kk - 1 >= 0 && okNum(c[i - kk]) && okNum(c[i - kk - 1]) && okNum(o[i - kk])) ng = c[i - kk] >= c[i - kk - 1] || c[i - kk] >= o[i - kk];
    const glFar = ng === false && okNum(kk) && kk >= 12; const notGlT = ng === true;
    const y = dynY[i]; const yp = i > 0 ? dynY[i - 1] : null; const w = dynW[i]; const wp = i > 0 ? dynW[i - 1] : null;
    const c1 = lc[i]; const vv = v[i]; const vp0 = vp[i]; const m3 = maV3[i]; const m10 = maV10[i];
    const t1 = Boolean((okNum(y) && okNum(yp) && y >= yp * 0.999) || (okNum(w) && okNum(wp) && w >= wp) || (okNum(c0) && okNum(c1) && okNum(w) && okNum(wp) && c0 > w && c1 <= wp) || (okNum(c0) && okNum(c1) && okNum(y) && okNum(yp) && c0 > y && c1 <= yp));
    const t2 = okNum(c0) && okNum(w) ? c0 >= w : false;
    const v2x = okNum(vv) && okNum(vp0) && okNum(c0) && okNum(c1) && okNum(m3) && vp0 !== 0 && c1 !== 0 && m3 !== 0 && (vv / vp0 > 1.8) && (c0 > c1) && (((c0 - c1) / c1) * 100 > 3.5) && (vv / m3 > 1.4);
    const v4x = okNum(vv) && okNum(vp0) && vp0 !== 0 && vv / vp0 > 3.6;
    const v8x = okNum(vv) && okNum(vp0) && vp0 !== 0 && okNum(c0) && okNum(o[i]) && vv / vp0 > 8 && c0 > o[i];
    const hiOk = (okNum(base[i]) && base[i] > 30) || (okNum(xd[i]) && xd[i] > 40);
    const loOk = ((okNum(base[i]) && base[i] > 13) || (okNum(xd[i]) && xd[i] > 18)) && ((okNum(vv) && okNum(hhvV40[i]) && vv === hhvV40[i]) || (okNum(c0) && okNum(hhvC30[i]) && c0 === hhvC30[i]));
    const ek2 = okNum(vv) && okNum(vp0) && vv > vp0 * 1.5 && okNum(m3) && vv > m3 && ((okNum(base[i]) && base[i] >= 35) || (okNum(xd[i]) && xd[i] >= 45)) && t2 && (notGlT || glFar);
    const ek1 = okNum(vv) && okNum(vp0) && vv > vp0 && okNum(m10) && vv > m10 && ((okNum(base[i]) && base[i] >= 40) || (okNum(xd[i]) && xd[i] >= 50)) && t1 && notGlT;
    return Boolean(ek1 || ek2 || (v2x && (hiOk || loOk) && notGlT) || (v4x && ((okNum(base[i]) && base[i] > 20) || (okNum(xd[i]) && xd[i] > 20))) || (v8x && ((okNum(base[i]) && base[i] > 10) || (okNum(xd[i]) && xd[i] > 15))));
  });
  return { base, xd, sig };
}

// ================= 通达信 5 色成交额柱 / 虚拟成交量 / 筹码分布 =================

export function classifyAmountBar(bar, prevBar, prevPrevBar, code) {
  const limP = amtLimitPct(code); const pc = prevBar ? prevBar.close : null;
  const zt = pc != null && pc > 0 && bar.close >= (Math.round(pc * (1 + limP) * 100) / 100) * 0.998;
  const dt = pc != null && pc > 0 && bar.close <= (Math.round(pc * (1 - limP) * 100) / 100) * 1.001;
  const fakeBear = bar.close < bar.open && pc != null && bar.close > pc;
  const fakeBull = bar.close > bar.open && pc != null && bar.close < pc;
  let kind = 'bear'; let token = 'amtGreen'; let hollow = false; let topBandToken = null;
  if (zt) { kind = 'zt'; token = 'amtGold'; hollow = true; } else if (dt) { kind = 'dt'; token = 'amtPurple'; }
  else if (fakeBear) { kind = 'fakeBear'; token = 'amtGreen'; hollow = true; topBandToken = 'amtRed'; } else if (fakeBull) { kind = 'fakeBull'; token = 'amtRed'; hollow = true; topBandToken = 'amtGreen'; }
  else if (bar.close === pc && bar.close === bar.open) { kind = 'flat'; token = 'amtGray'; hollow = true; } else if (bar.close >= bar.open && (pc == null || bar.close >= pc)) { kind = 'bull'; token = 'amtRed'; hollow = true; }
  else if (bar.close <= bar.open && (pc == null || bar.close <= pc)) { kind = 'bear'; token = 'amtGreen'; } else if (bar.close >= bar.open) { kind = 'bull'; token = 'amtRed'; hollow = true; }
  const v = bar.amount == null ? 0 : bar.amount; const pa = (prevBar && prevBar.amount != null && prevBar.amount > 0) ? prevBar.amount : null;
  const ppa = (prevPrevBar && prevPrevBar.amount != null && prevPrevBar.amount > 0) ? prevPrevBar.amount : null; const ratio = pa != null ? v / pa : null;
  const halfVol = ratio != null && ratio <= 0.51; const doubleVol = ratio != null && ratio >= 1.8 && (bar.close >= bar.open || (pc != null && bar.close >= pc));
  const doubleDoubleVol = Boolean(doubleVol && pa != null && ppa != null && pa / ppa >= 1.8 && (prevBar.close >= prevBar.open || (prevPrevBar.close != null && prevBar.close >= prevPrevBar.close)));
  return { kind, token, hollow, topBandToken, halfVol, doubleVol, doubleDoubleVol, prevAmount: pa, prevPrevAmount: ppa };
}
export function classifyAmountSeries(bars, code) {
  const arr = Array.isArray(bars) ? bars : [];
  return arr.map((b, i) => classifyAmountBar(b, i > 0 ? arr[i - 1] : null, i > 1 ? arr[i - 2] : null, code));
}

export function tradedMinutesOf(now) {
  const d = now instanceof Date ? now : new Date(now == null ? Date.now() : now);
  if (d.getDay() === 0 || d.getDay() === 6) return null;
  const m = d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
  return (m < 570 || m >= 900) ? null : (m <= 690 ? m - 570 : (m < 780 ? 120 : 120 + (m - 780)));
}
export function uShapeProgress(hhmm) {
  const v = Number(String(hhmm || '').replace(/\D/g, '').slice(0, 4));
  if (!(v >= 930)) return null;
  const t = Math.floor(v / 100) * 60 + (v % 100);
  let left = Math.max(0, Math.min(240, t <= 690 ? t - 570 : (t < 780 ? 120 : 120 + (t - 780))));
  let acc = 0;
  for (let i = 0; i < U_SEG.length && left > 0; i += 1) { const use = Math.min(left, U_SEG[i][0]); acc += (U_SEG[i][1] * use) / U_SEG[i][0]; left -= use; }
  return acc;
}
export function buildIntradayVolProfile(payload) {
  const pts = (payload && payload.points) || []; const slots = (payload && payload.session && payload.session.slots) || [];
  if (!pts.length || !slots.length) return null;
  const by = Object.create(null);
  pts.forEach((x) => { const t = String((x && x.t) || '').replace(/\D/g, '').slice(0, 4); if (t.length === 4) by[t] = (by[t] || 0) + (Number(x.volume) || 0); });
  let tot = 0; const sl = []; const cum = [];
  slots.forEach((s) => { const t = String(s || '').replace(/\D/g, '').slice(0, 4); if (t.length === 4) { sl.push(t); tot += by[t] || 0; cum.push(tot); } });
  return tot > 0 ? { slots: sl, cum: cum.map((x) => x / tot) } : null;
}
export function mergeIntradayVolProfiles(list) {
  const valid = (Array.isArray(list) ? list : []).filter((p) => p && Array.isArray(p.slots) && p.slots.length);
  if (!valid.length) return null;
  const slots = valid[0].slots;
  const cum = slots.map((_, i) => { let s = 0; let c = 0; valid.forEach((p) => { if (p.cum[i] != null) { s += p.cum[i]; c += 1; } }); return c ? s / c : null; });
  return { slots, cum };
}
export function calcVirtualVolume(bars, opts) {
  const o = opts || {};
  if ((o.period || 'd') !== 'd' || !Array.isArray(bars) || !bars.length) return null;
  const now = o.now instanceof Date ? o.now : new Date(o.now == null ? Date.now() : o.now);
  const pad = (x) => (x < 10 ? '0' + x : String(x));
  const today8 = '' + now.getFullYear() + pad(now.getMonth() + 1) + pad(now.getDate());
  const last = bars[bars.length - 1];
  if (String((last && (last.t8 || last.t)) || '').replace(/\D/g, '').slice(0, 8) !== today8) return null;
  const tm = tradedMinutesOf(now); if (tm == null) return null;
  const lin = tm / 240; if (!(lin >= 1 / 48 && lin < 1)) return null;
  const hhmm = pad(now.getHours()) + pad(now.getMinutes());
  let prog = null; let source = 'linear';
  const prof = o.profile || (Array.isArray(o.historyPayloads) ? mergeIntradayVolProfiles(o.historyPayloads.map(buildIntradayVolProfile)) : null);
  if (prof && prof.slots) {
    const v = Number(hhmm); let idx = -1;
    for (let i = 0; i < prof.slots.length; i += 1) { if (Number(prof.slots[i]) <= v) idx = i; else break; }
    if (idx >= 0 && prof.cum[idx] > 0.02 && prof.cum[idx] < 0.999) { prog = prof.cum[idx]; source = 'profile'; }
  }
  if (prog == null) { const up = uShapeProgress(hhmm); if (up != null && up > 0.02 && up < 0.999) { prog = up; source = 'u_shape'; } }
  if (prog == null) { prog = lin; source = 'linear'; }
  if (!(prog > 0.02) || prog >= 0.999) return null;
  const amt = numOrNull(last.amount);
  return { idx: bars.length - 1, progress: prog, estimatedAmount: amt != null ? amt / prog : null, source };
}

export { calcDailyChips } from './chips_calc.js?v=0.9.72';
