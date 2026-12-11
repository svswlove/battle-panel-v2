/**
 * K线 v2 筹码分布纯数学引擎（纯 ESM，零 DOM，零裸色值，Node 可直接单测）。
 * 覆盖：质量守恒 CYQ（指数换手衰减 + 自由流通倍率 + 前复权 VWAP 混合分布）、ETF 可视区间 VPVR、
 * 周线日频截面映射、多空博弈统一获利序列、分时逐笔筹码聚合与零重算快照缓存。
 */

const okNum = (x) => typeof x === 'number' && Number.isFinite(x);
const clamp = (v, lo, hi) => (v < lo ? lo : (v > hi ? hi : v));
const d8Of = (b) => String((b && (b.t8 || b.t)) || '').replace(/\D/g, '').slice(0, 8);

function barOHLC(bar) {
  const c0 = bar && okNum(bar.close) && bar.close > 0 ? bar.close : 0;
  if (!(c0 > 0)) return null;
  const o0 = okNum(bar.open) && bar.open > 0 ? bar.open : c0;
  let h0 = okNum(bar.high) && bar.high > 0 ? bar.high : c0;
  let l0 = okNum(bar.low) && bar.low > 0 ? bar.low : c0;
  if (h0 < l0) { const t = h0; h0 = l0; l0 = t; }
  return { o0, h0, l0, c0 };
}

/** 严格质量守恒地将单根 K 线质量 mass 分配到价格网格 dist 上。 */
function addBarMass(dist, prices, lo, step, bins, bar, mass, vwapPosVal, distModel, triW, bodyW) {
  if (!(mass > 0)) return;
  const p = barOHLC(bar);
  if (!p) return;
  const { o0, h0, l0, c0 } = p;
  const span = h0 - l0;
  const mid = (okNum(vwapPosVal) && vwapPosVal >= 0 && vwapPosVal <= 1 && span > 1e-12)
    ? (l0 + vwapPosVal * span)
    : clamp((o0 + c0 + h0 + l0) * 0.25, l0, h0);

  if (span < step) {
    const pos = clamp((mid - lo) / step, 0, bins - 1);
    const k0 = Math.floor(pos);
    const k1 = Math.min(bins - 1, k0 + 1);
    const f = pos - k0;
    dist[k0] += mass * (1 - f);
    dist[k1] += mass * f;
    return;
  }

  const kLo = Math.max(0, Math.floor((l0 - lo) / step));
  const kHi = Math.min(bins - 1, Math.ceil((h0 - lo) / step));
  const half = step * 0.5;
  const bLoBody = Math.min(o0, c0);
  const bHiBody = Math.max(o0, c0);
  let triSum = 0; let bodySum = 0; let uniSum = 0;

  for (let k = kLo; k <= kHi; k += 1) {
    const segLo = Math.max(l0, prices[k] - half);
    const segHi = Math.min(h0, prices[k] + half);
    const dw = segHi - segLo;
    if (!(dw > 0)) { triW[k] = 0; bodyW[k] = 0; continue; }
    uniSum += dw;
    if (distModel === 'uniform') { triW[k] = dw; bodyW[k] = 0; continue; }
    const pm = (segLo + segHi) * 0.5;
    const rawTri = pm <= mid
      ? (mid > l0 ? (pm - l0) / (mid - l0) : 1)
      : (h0 > mid ? (h0 - pm) / (h0 - mid) : 1);
    const tw = (0.02 + 0.98 * Math.max(0, rawTri)) * dw;
    triW[k] = tw; triSum += tw;
    if (distModel === 'hybrid' && bHiBody > bLoBody) {
      const bw = Math.max(0, Math.min(segHi, bHiBody) - Math.max(segLo, bLoBody));
      bodyW[k] = bw; bodySum += bw;
    } else {
      bodyW[k] = 0;
    }
  }

  if (distModel === 'uniform') {
    if (uniSum > 0) { const sc = mass / uniSum; for (let k = kLo; k <= kHi; k += 1) dist[k] += triW[k] * sc; return; }
  } else if (triSum > 0) {
    const useBody = distModel === 'hybrid' && bodySum > 0;
    let wSum = 0;
    for (let k = kLo; k <= kHi; k += 1) {
      const w = useBody ? (0.65 * (triW[k] / triSum) + 0.35 * (bodyW[k] / bodySum)) : (triW[k] / triSum);
      triW[k] = w; wSum += w;
    }
    if (wSum > 0) { const sc = mass / wSum; for (let k = kLo; k <= kHi; k += 1) dist[k] += triW[k] * sc; return; }
  }
  const pos = clamp((mid - lo) / step, 0, bins - 1);
  const k0 = Math.floor(pos); const k1 = Math.min(bins - 1, k0 + 1); const f = pos - k0;
  dist[k0] += mass * (1 - f); dist[k1] += mass * f;
}

/** 计算网格上的连续获利比例、加权均成本、插值分位与主筹峰。 */
function summarizeDist(prices, dist, step, lo, hi, close, extra) {
  const bins = prices.length;
  let sum = 0;
  for (let k = 0; k < bins; k += 1) sum += dist[k];
  if (!(sum > 0)) return null;

  const pct = new Float64Array(bins);
  const half = step * 0.5;
  let avgCost = 0; let winner = 0; let pocIdx = 0; let pocPct = -1;
  for (let k = 0; k < bins; k += 1) {
    const pk = dist[k] / sum;
    pct[k] = pk;
    avgCost += prices[k] * pk;
    if (pk > pocPct) { pocPct = pk; pocIdx = k; }
    const bLo = prices[k] - half; const bHi = prices[k] + half;
    if (bHi <= close) winner += pk;
    else if (bLo < close) winner += pk * ((close - bLo) / step);
  }
  winner = clamp(winner, 0, 1);

  const quant = (q) => {
    let acc = 0;
    for (let k = 0; k < bins; k += 1) {
      const pk = pct[k];
      if (acc + pk >= q) {
        const frac = pk > 0 ? clamp((q - acc) / pk, 0, 1) : 0.5;
        return clamp(prices[k] + (frac - 0.5) * step, lo, hi);
      }
      acc += pk;
    }
    return hi;
  };
  const p05 = quant(0.05); const p15 = quant(0.15); const p50 = quant(0.5);
  const p85 = quant(0.85); const p95 = quant(0.95);
  return Object.assign({
    priceBins: Array.from(prices),
    chipPct: Array.from(pct),
    close,
    winner,
    avgCost,
    medianCost: p50,
    pocIdx,
    pocPrice: prices[pocIdx],
    pocPct,
    p05, p15, p85, p95,
    con70: (p85 + p15) > 0 ? (p85 - p15) / (p85 + p15) : 0,
    con90: (p95 + p05) > 0 ? (p95 - p05) / (p95 + p05) : 0,
  }, extra || {});
}

function buildTurnoverFe(arr, startFloor, endIdx, decay, ffRatio) {
  const len = endIdx - startFloor + 1;
  const fe = new Float64Array(len);
  const ratios = [];
  let hasAnyTo = false;
  for (let i = startFloor; i <= endIdx; i += 1) {
    const b = arr[i];
    if (b && okNum(b.turnover) && b.turnover > 0) {
      hasAnyTo = true;
      if (okNum(b.volume) && b.volume > 0) ratios.push(b.turnover / b.volume);
    }
  }
  if (hasAnyTo) {
    ratios.sort((x, y) => x - y);
    const medRatio = ratios.length ? ratios[Math.floor(ratios.length / 2)] : 0;
    for (let i = startFloor; i <= endIdx; i += 1) {
      const b = arr[i];
      let rawTo = 0;
      if (b && okNum(b.turnover) && b.turnover >= 0) rawTo = (b.turnover / 100) * ffRatio;
      else if (b && okNum(b.volume) && b.volume > 0 && medRatio > 0) rawTo = ((b.volume * medRatio) / 100) * ffRatio;
      fe[i - startFloor] = rawTo > 0 ? (1 - Math.exp(-decay * rawTo)) : 0;
    }
    return { fe, hasAnyTo: true, fallbackFloor: startFloor };
  }
  const fbFloor = Math.max(startFloor, endIdx - 209);
  let sumVol = 0; const fbLen = endIdx - fbFloor + 1;
  for (let i = fbFloor; i <= endIdx; i += 1) { const v = arr[i]?.volume; if (okNum(v) && v > 0) sumVol += v; }
  for (let i = fbFloor; i <= endIdx; i += 1) {
    const v = okNum(arr[i]?.volume) && arr[i].volume > 0 ? arr[i].volume : 0;
    const rawTo = sumVol > 0 ? (v / sumVol) : (1 / Math.max(1, fbLen));
    fe[i - startFloor] = rawTo > 0 ? (1 - Math.exp(-decay * rawTo)) : 0;
  }
  return { fe, hasAnyTo: false, fallbackFloor: fbFloor };
}

/** 日/周 CYQ 筹码分布（指数衰减 + 严格质量守恒 + 自由流通倍率 + 前复权 VWAP）。 */
export function calcDailyChips(bars, idx, opts) {
  const arr = Array.isArray(bars) ? bars : [];
  if (!arr.length) return null;
  const o = opts || {};
  const bins = Math.max(2, Math.floor(Number(o.bins) || 150));
  const maxWin = Math.max(1, Math.floor(Number(o.win) || 480));
  const decay = clamp(okNum(Number(o.decay)) ? Number(o.decay) : 1.0, 0.5, 2.0);
  const useFF = o.useFreeFloat !== false;
  const ffRaw = Number(o.freeFloatRatio);
  const ffRatio = (useFF && Number.isFinite(ffRaw) && ffRaw > 1) ? clamp(ffRaw, 1, 6) : 1;
  const distModel = (o.distModel === 'triangle' || o.distModel === 'uniform') ? o.distModel : 'hybrid';
  const vwapPos = Array.isArray(o.vwapPos) ? o.vwapPos : null;

  const a = idx == null ? arr.length - 1 : clamp(Math.floor(Number(idx)), 0, arr.length - 1);
  const startFloor = Math.max(0, a - maxWin + 1);
  const { fe, hasAnyTo, fallbackFloor } = buildTurnoverFe(arr, startFloor, a, decay, ffRatio);

  let surv = 1;
  let startIdx = a;
  for (let i = a; i >= fallbackFloor; i -= 1) {
    startIdx = i;
    surv *= (1 - fe[i - startFloor]);
    if (a - i + 1 >= 60 && surv < 0.005) break;
  }

  let hi = -Infinity; let lo = Infinity;
  for (let i = startIdx; i <= a; i += 1) {
    const p = barOHLC(arr[i]);
    if (!p) continue;
    if (p.h0 > hi) hi = p.h0;
    if (p.l0 < lo) lo = p.l0;
  }
  if (!Number.isFinite(hi) || !Number.isFinite(lo)) return null;
  if (hi <= lo) { const pad = Math.max(0.01, lo * 0.01); lo = Math.max(1e-6, lo - pad); hi += pad; }

  const step = Math.max(1e-6, (hi - lo) / (bins - 1));
  const prices = new Float64Array(bins);
  const dist = new Float64Array(bins);
  const triW = new Float64Array(bins);
  const bodyW = new Float64Array(bins);
  for (let q = 0; q < bins; q += 1) prices[q] = lo + step * q;

  for (let i = startIdx; i <= a; i += 1) {
    const f = fe[i - startFloor];
    const keep = 1 - f;
    for (let k = 0; k < bins; k += 1) dist[k] *= keep;
    if (f > 0) addBarMass(dist, prices, lo, step, bins, arr[i], f, vwapPos ? vwapPos[i] : null, distModel, triW, bodyW);
  }

  const close = arr[a] && okNum(arr[a].close) ? arr[a].close : prices[Math.floor(bins / 2)];
  return summarizeDist(prices, dist, step, lo, hi, close, {
    mode: 'cyq',
    coverage: hasAnyTo ? clamp(1 - surv, 0, 1) : 1,
    usedBars: a - startIdx + 1,
    basis: (hasAnyTo && ffRatio > 1.001) ? 'free_float' : (hasAnyTo ? 'float' : 'volume'),
    decay,
  });
}

/** ETF / 可视区间成交分布（VPVR）：不做换手衰减，严格按区间成交额/量叠加。 */
export function calcVisibleVpvr(bars, fromIdx, toIdx, opts) {
  const arr = Array.isArray(bars) ? bars : [];
  if (!arr.length) return null;
  const o = opts || {};
  const bins = Math.max(2, Math.floor(Number(o.bins) || 150));
  const distModel = (o.distModel === 'triangle' || o.distModel === 'uniform') ? o.distModel : 'hybrid';
  const vwapPos = Array.isArray(o.vwapPos) ? o.vwapPos : null;
  const i0 = clamp(Math.floor(Number(fromIdx ?? 0)), 0, arr.length - 1);
  const i1 = clamp(Math.floor(Number(toIdx ?? (arr.length - 1))), i0, arr.length - 1);

  let hi = -Infinity; let lo = Infinity; let useAmt = false;
  for (let i = i0; i <= i1; i += 1) {
    const p = barOHLC(arr[i]);
    if (!p) continue;
    if (p.h0 > hi) hi = p.h0;
    if (p.l0 < lo) lo = p.l0;
    if (okNum(arr[i].amount) && arr[i].amount > 0) useAmt = true;
  }
  if (!Number.isFinite(hi) || !Number.isFinite(lo)) return null;
  if (hi <= lo) { const pad = Math.max(0.005, lo * 0.01); lo = Math.max(1e-6, lo - pad); hi += pad; }

  const step = Math.max(1e-6, (hi - lo) / (bins - 1));
  const prices = new Float64Array(bins);
  const dist = new Float64Array(bins);
  const triW = new Float64Array(bins);
  const bodyW = new Float64Array(bins);
  for (let q = 0; q < bins; q += 1) prices[q] = lo + step * q;

  for (let i = i0; i <= i1; i += 1) {
    const b = arr[i];
    const w = useAmt ? (okNum(b?.amount) && b.amount > 0 ? b.amount : 0) : (okNum(b?.volume) && b.volume > 0 ? b.volume : 1);
    if (w > 0) addBarMass(dist, prices, lo, step, bins, b, w, vwapPos ? vwapPos[i] : null, distModel, triW, bodyW);
  }
  const refIdx = o.refIdx != null ? clamp(Math.floor(Number(o.refIdx)), 0, arr.length - 1) : i1;
  const close = arr[refIdx] && okNum(arr[refIdx].close) ? arr[refIdx].close : prices[Math.floor(bins / 2)];
  return summarizeDist(prices, dist, step, lo, hi, close, {
    mode: 'vpvr', coverage: 1, usedBars: i1 - i0 + 1, basis: useAmt ? 'amount' : 'volume', decay: 0,
  });
}

/** 单次前向递推获利比例序列（0..100，供多空博弈 dChip 与筹码峰统一口径）。 */
export function calcChipProfitSeries(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [];
  const n = arr.length;
  const out = new Array(n).fill(50);
  if (!n) return out;
  const o = opts || {};
  const tools = o.tools || {};
  const meta = o.chipsMeta || {};
  const decay = clamp(okNum(Number(o.decay ?? tools.chipDecay)) ? Number(o.decay ?? tools.chipDecay) : 1.0, 0.5, 2.0);
  const useFF = (o.useFreeFloat !== undefined ? o.useFreeFloat : tools.chipBasis !== 'total');
  const ffRaw = Number(o.freeFloatRatio ?? meta.free_float_ratio);
  const ffRatio = (useFF && Number.isFinite(ffRaw) && ffRaw > 1) ? clamp(ffRaw, 1, 6) : 1;
  const vwapPos = Array.isArray(o.vwapPos) ? o.vwapPos : (Array.isArray(meta.vwap_pos) ? meta.vwap_pos : null);

  let hasTo = false; let hi = -Infinity; let lo = Infinity;
  for (let i = 0; i < n; i += 1) {
    const b = arr[i];
    if (b && okNum(b.turnover) && b.turnover > 0) hasTo = true;
    const p = barOHLC(b);
    if (p) { if (p.h0 > hi) hi = p.h0; if (p.l0 < lo) lo = p.l0; }
  }
  if (!hasTo || !Number.isFinite(hi) || !Number.isFinite(lo)) {
    let amtSum = 0; let amtCnt = 0;
    for (let i = 0; i < n; i += 1) if (okNum(arr[i]?.amount) && arr[i].amount > 0) { amtSum += arr[i].amount; amtCnt += 1; }
    const avgAmt = amtCnt > 0 ? amtSum / amtCnt : 1;
    for (let i = 0; i < n; i += 1) {
      const c = okNum(arr[i]?.close) ? arr[i].close : 0;
      let pw = 0; let tw = 0;
      for (let k = Math.max(0, i - 59); k <= i; k += 1) {
        const bk = arr[k] || {};
        const w = (okNum(bk.amount) && bk.amount > 0 ? bk.amount : avgAmt) * Math.pow(0.97, i - k);
        const bc = okNum(bk.close) ? bk.close : 0;
        const bh = okNum(bk.high) ? bk.high : bc; const bl = okNum(bk.low) ? bk.low : bc;
        const share = bh > bl ? clamp((c - bl) / (bh - bl), 0, 1) : (bc < c ? 1 : (bc === c ? 0.5 : 0));
        pw += share * w; tw += w;
      }
      out[i] = Math.round(clamp(tw > 0 ? (pw / tw) * 100 : 50, 3, 97));
    }
    return out;
  }

  if (hi <= lo) { const pad = Math.max(0.01, lo * 0.01); lo = Math.max(1e-6, lo - pad); hi += pad; }
  const bins = 120;
  const step = Math.max(1e-6, (hi - lo) / (bins - 1));
  const half = step * 0.5;
  const prices = new Float64Array(bins);
  const dist = new Float64Array(bins);
  const triW = new Float64Array(bins);
  const bodyW = new Float64Array(bins);
  for (let q = 0; q < bins; q += 1) prices[q] = lo + step * q;
  const { fe } = buildTurnoverFe(arr, 0, n - 1, decay, ffRatio);

  for (let i = 0; i < n; i += 1) {
    const f = fe[i]; const keep = 1 - f;
    for (let k = 0; k < bins; k += 1) dist[k] *= keep;
    if (f > 0) addBarMass(dist, prices, lo, step, bins, arr[i], f, vwapPos ? vwapPos[i] : null, 'hybrid', triW, bodyW);
    let sum = 0; let win = 0;
    const c = okNum(arr[i]?.close) ? arr[i].close : 0;
    for (let k = 0; k < bins; k += 1) {
      const dk = dist[k]; sum += dk;
      const bLo = prices[k] - half; const bHi = prices[k] + half;
      if (bHi <= c) win += dk; else if (bLo < c) win += dk * ((c - bLo) / step);
    }
    out[i] = Math.round(clamp(sum > 0 ? (win / sum) * 100 : 50, 3, 97));
  }
  return out;
}

/** 周线目标日期 YYYYMMDD -> 日线序列中最后一个 <= 该日期的索引。 */
export function resolveChipTargetIdx(dailyBars, targetDate8) {
  if (!Array.isArray(dailyBars) || !dailyBars.length) return -1;
  const tgt = String(targetDate8 || '').replace(/\D/g, '').slice(0, 8);
  if (tgt.length !== 8) return dailyBars.length - 1;
  let lo = 0; let hi = dailyBars.length - 1; let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const d = d8Of(dailyBars[mid]);
    if (d && d <= tgt) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans >= 0 ? ans : 0;
}

/** 统一筹码快照解析与缓存（支持日线 CYQ / 周线日频截面 CYQ / ETF 可视区间 VPVR）。 */
export function resolveChipsSnapshot(ctx) {
  const { kd, chipsMeta, dailyKd, dailyMeta, key, period, isEtf, vr, tools, cache } = ctx || {};
  if (!Array.isArray(kd) || !kd.length) return null;
  const t = tools || {};
  const decay = clamp(okNum(Number(t.chipDecay)) ? Number(t.chipDecay) : 1.0, 0.5, 2.0);
  const useFF = t.chipBasis !== 'total';
  const distModel = (t.chipDist === 'triangle' || t.chipDist === 'uniform') ? t.chipDist : 'hybrid';
  const vFrom = isEtf && vr && Number.isFinite(vr.from) ? clamp(Math.floor(vr.from), 0, kd.length - 1) : 0;
  const vTo = isEtf && vr && Number.isFinite(vr.to) ? clamp(Math.ceil(vr.to), vFrom, kd.length - 1) : (kd.length - 1);
  const useDailyForW = period === 'w' && !isEtf && Array.isArray(dailyKd) && dailyKd.length > 0;
  const srcKd = useDailyForW ? dailyKd : kd;
  const srcMeta = useDailyForW ? dailyMeta : chipsMeta;
  const targetIdx = useDailyForW ? resolveChipTargetIdx(dailyKd, d8Of(kd[key])) : key;
  const sig = [period, isEtf ? 1 : 0, targetIdx, key, isEtf ? vFrom : 0, isEtf ? vTo : 0, decay, useFF ? 1 : 0, distModel].join('|');

  if (cache && cache.sig === sig && cache.srcKd === srcKd && cache.srcMeta === srcMeta && cache.kd === kd) return cache;
  const vwapPos = (srcMeta && Array.isArray(srcMeta.vwap_pos) && srcMeta.vwap_pos.length === srcKd.length) ? srcMeta.vwap_pos : null;
  const cyqOpts = {
    decay, useFreeFloat: useFF, freeFloatRatio: srcMeta?.free_float_ratio, distModel, vwapPos, period: useDailyForW ? 'd' : period,
  };
  const chips = isEtf
    ? calcVisibleVpvr(kd, vFrom, vTo, { refIdx: key, distModel, vwapPos })
    : calcDailyChips(srcKd, targetIdx, cyqOpts);
  let ghostChips = null;
  if (!isEtf && chips) {
    const ghostIdx = targetIdx - ((period === 'w' && !useDailyForW) ? 2 : 10);
    if (ghostIdx >= 5) ghostChips = calcDailyChips(srcKd, ghostIdx, cyqOpts);
  }
  return chips ? { sig, srcKd, srcMeta, kd, chips, ghostChips } : null;
}

/** 分时逐笔/价位筹码聚合（返回桶、主筹峰 POC、成交均价与获利占比）。 */
export function aggregateIntradayChips(chips, hoverSlot, curPrice) {
  if (!chips) return null;
  let buckets = null;
  if (chips.ticks && Array.isArray(chips.ticks.rows) && chips.ticks.rows.length && hoverSlot != null) {
    const agg = new Map();
    const rows = chips.ticks.rows;
    for (let i = 0; i < rows.length; i += 1) {
      const row = rows[i];
      if (row && row[0] <= hoverSlot && row[2] > 0) {
        const p = row[1] / 1000;
        agg.set(p, (agg.get(p) || 0) + row[2]);
      }
    }
    buckets = Array.from(agg.entries()).map(([p, v]) => ({ p, v })).sort((a, b) => a.p - b.p);
  } else if (chips.vp && Array.isArray(chips.vp.buckets)) {
    buckets = chips.vp.buckets;
  }
  if (!buckets || !buckets.length) return null;
  let maxV = 0; let totalV = 0; let pvSum = 0; let winV = 0; let pocPrice = buckets[0].p; let pocVol = 0;
  for (let i = 0; i < buckets.length; i += 1) {
    const b = buckets[i];
    if (!(b && b.v > 0)) continue;
    totalV += b.v; pvSum += b.p * b.v;
    if (b.v > maxV) { maxV = b.v; pocPrice = b.p; pocVol = b.v; }
    if (curPrice != null && b.p <= curPrice) winV += b.v;
  }
  if (!(maxV > 0) || !(totalV > 0)) return null;
  return { buckets, maxV, totalV, pocPrice, pocVol, avgPrice: pvSum / totalV, winner: curPrice != null ? winV / totalV : null };
}
