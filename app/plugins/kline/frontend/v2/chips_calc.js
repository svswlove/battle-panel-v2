/**
 * K线 v2 筹码分布纯数学引擎（纯 ESM，零 DOM，零裸色值，Node 可直接单测）。
 */
const okNum = (x) => typeof x === 'number' && Number.isFinite(x);
const clamp = (v, lo, hi) => (v < lo ? lo : (v > hi ? hi : v));
const d8Of = (b) => String(b?.t8 || b?.t || '').replace(/\D/g, '').slice(0, 8);
const normModel = (m) => ((m === 'triangle' || m === 'uniform') ? m : 'hybrid');
const parseDecay = (v) => clamp(okNum(Number(v)) ? Number(v) : 1.0, 0.5, 2.0);
const parseFF = (useFF, raw) => { const n = Number(raw); return (useFF && Number.isFinite(n) && n > 1) ? clamp(n, 1, 6) : 1; };

function barOHLC(bar) {
  const c0 = bar && okNum(bar.close) && bar.close > 0 ? bar.close : 0; if (!(c0 > 0)) return null;
  const o0 = okNum(bar.open) && bar.open > 0 ? bar.open : c0;
  let h0 = okNum(bar.high) && bar.high > 0 ? bar.high : c0, l0 = okNum(bar.low) && bar.low > 0 ? bar.low : c0;
  if (h0 < l0) [h0, l0] = [l0, h0];
  return { o0, h0, l0, c0 };
}

function initGrid(arr, i0, i1, bins, minPad) {
  let hi = -Infinity, lo = Infinity, hasTo = false, useAmt = false;
  for (let i = i0; i <= i1; i += 1) {
    const b = arr[i], p = barOHLC(b);
    if (b && okNum(b.turnover) && b.turnover > 0) hasTo = true;
    if (b && okNum(b.amount) && b.amount > 0) useAmt = true;
    if (p) { if (p.h0 > hi) hi = p.h0; if (p.l0 < lo) lo = p.l0; }
  }
  if (!Number.isFinite(hi) || !Number.isFinite(lo)) return null;
  if (hi <= lo) { const pad = Math.max(minPad, lo * 0.01); lo = Math.max(1e-6, lo - pad); hi += pad; }
  const step = Math.max(1e-6, (hi - lo) / (bins - 1)), prices = new Float64Array(bins);
  for (let q = 0; q < bins; q += 1) prices[q] = lo + step * q;
  return { lo, hi, step, prices, dist: new Float64Array(bins), triW: new Float64Array(bins), bodyW: new Float64Array(bins), hasTo, useAmt };
}

function addPointMass(dist, lo, step, bins, mid, mass) {
  const pos = clamp((mid - lo) / step, 0, bins - 1), k0 = Math.floor(pos), f = pos - k0;
  dist[k0] += mass * (1 - f); dist[Math.min(bins - 1, k0 + 1)] += mass * f;
}

function addBarMass(g, bins, bar, mass, vwapPosVal, distModel) {
  if (!(mass > 0)) return;
  const p = barOHLC(bar); if (!p) return;
  const { o0, h0, l0, c0 } = p, { lo, step, prices, dist, triW, bodyW } = g, span = h0 - l0;
  const mid = (okNum(vwapPosVal) && vwapPosVal >= 0 && vwapPosVal <= 1 && span > 1e-12) ? (l0 + vwapPosVal * span) : clamp((o0 + c0 + h0 + l0) * 0.25, l0, h0);
  if (span < step) return addPointMass(dist, lo, step, bins, mid, mass);
  const kLo = Math.max(0, Math.floor((l0 - lo) / step)), kHi = Math.min(bins - 1, Math.ceil((h0 - lo) / step));
  const half = step * 0.5, bLo = Math.min(o0, c0), bHi = Math.max(o0, c0);
  let triSum = 0, bodySum = 0, uniSum = 0;
  for (let k = kLo; k <= kHi; k += 1) {
    const segLo = Math.max(l0, prices[k] - half), segHi = Math.min(h0, prices[k] + half), dw = segHi - segLo;
    if (!(dw > 0)) { triW[k] = 0; bodyW[k] = 0; continue; }
    uniSum += dw;
    if (distModel === 'uniform') { triW[k] = dw; bodyW[k] = 0; continue; }
    const pm = (segLo + segHi) * 0.5;
    const rawTri = pm <= mid ? (mid > l0 ? (pm - l0) / (mid - l0) : 1) : (h0 > mid ? (h0 - pm) / (h0 - mid) : 1);
    const tw = (0.02 + 0.98 * Math.max(0, rawTri)) * dw; triW[k] = tw; triSum += tw;
    const bw = (distModel === 'hybrid' && bHi > bLo) ? Math.max(0, Math.min(segHi, bHi) - Math.max(segLo, bLo)) : 0;
    bodyW[k] = bw; bodySum += bw;
  }
  if (distModel === 'uniform' && uniSum > 0) { const sc = mass / uniSum; for (let k = kLo; k <= kHi; k += 1) dist[k] += triW[k] * sc; return; }
  if (distModel !== 'uniform' && triSum > 0) {
    const useBody = distModel === 'hybrid' && bodySum > 0; let wSum = 0;
    for (let k = kLo; k <= kHi; k += 1) { const w = useBody ? (0.65 * (triW[k] / triSum) + 0.35 * (bodyW[k] / bodySum)) : (triW[k] / triSum); triW[k] = w; wSum += w; }
    if (wSum > 0) { const sc = mass / wSum; for (let k = kLo; k <= kHi; k += 1) dist[k] += triW[k] * sc; return; }
  }
  addPointMass(dist, lo, step, bins, mid, mass);
}

function stepDecay(g, bins, f, bar, vwapPosVal, distModel) {
  const keep = 1 - f;
  for (let k = 0; k < bins; k += 1) g.dist[k] *= keep;
  if (f > 0) addBarMass(g, bins, bar, f, vwapPosVal, distModel);
}

function summarizeDist(g, close, extra) {
  const { prices, dist, step, lo, hi } = g, bins = prices.length;
  let sum = 0; for (let k = 0; k < bins; k += 1) sum += dist[k];
  if (!(sum > 0)) return null;
  const pct = new Float64Array(bins), half = step * 0.5;
  let avgCost = 0, winner = 0, pocIdx = 0, pocPct = -1;
  for (let k = 0; k < bins; k += 1) {
    const pk = dist[k] / sum; pct[k] = pk; avgCost += prices[k] * pk;
    if (pk > pocPct) { pocPct = pk; pocIdx = k; }
    const bLo = prices[k] - half;
    if (prices[k] + half <= close) winner += pk; else if (bLo < close) winner += pk * ((close - bLo) / step);
  }
  const quant = (q) => {
    let acc = 0;
    for (let k = 0; k < bins; k += 1) {
      const pk = pct[k];
      if (acc + pk >= q) return clamp(prices[k] + ((pk > 0 ? clamp((q - acc) / pk, 0, 1) : 0.5) - 0.5) * step, lo, hi);
      acc += pk;
    }
    return hi;
  };
  const p05 = quant(0.05), p15 = quant(0.15), p50 = quant(0.5), p85 = quant(0.85), p95 = quant(0.95);
  return Object.assign({
    priceBins: Array.from(prices), chipPct: Array.from(pct), close, winner: clamp(winner, 0, 1),
    avgCost, medianCost: p50, pocIdx, pocPrice: prices[pocIdx], pocPct, p05, p15, p85, p95,
    con70: (p85 + p15) > 0 ? (p85 - p15) / (p85 + p15) : 0, con90: (p95 + p05) > 0 ? (p95 - p05) / (p95 + p05) : 0,
  }, extra || {});
}

function buildTurnoverFe(arr, startFloor, endIdx, decay, ffRatio) {
  const fe = new Float64Array(endIdx - startFloor + 1), ratios = [];
  let hasAnyTo = false;
  for (let i = startFloor; i <= endIdx; i += 1) {
    const b = arr[i];
    if (b && okNum(b.turnover) && b.turnover > 0) { hasAnyTo = true; if (okNum(b.volume) && b.volume > 0) ratios.push(b.turnover / b.volume); }
  }
  if (hasAnyTo) {
    const med = ratios.length ? ratios.sort((x, y) => x - y)[Math.floor(ratios.length / 2)] : 0;
    for (let i = startFloor; i <= endIdx; i += 1) {
      const b = arr[i];
      const rawTo = (b && okNum(b.turnover) && b.turnover >= 0) ? (b.turnover / 100) * ffRatio
        : (b && okNum(b.volume) && b.volume > 0 && med > 0 ? ((b.volume * med) / 100) * ffRatio : 0);
      fe[i - startFloor] = rawTo > 0 ? (1 - Math.exp(-decay * rawTo)) : 0;
    }
    return { fe, hasAnyTo: true, fallbackFloor: startFloor };
  }
  const fbFloor = Math.max(startFloor, endIdx - 209), fbLen = endIdx - fbFloor + 1;
  let sumVol = 0;
  for (let i = fbFloor; i <= endIdx; i += 1) if (okNum(arr[i]?.volume) && arr[i].volume > 0) sumVol += arr[i].volume;
  for (let i = fbFloor; i <= endIdx; i += 1) {
    const v = okNum(arr[i]?.volume) && arr[i].volume > 0 ? arr[i].volume : 0;
    const rawTo = sumVol > 0 ? (v / sumVol) : (1 / Math.max(1, fbLen));
    fe[i - startFloor] = rawTo > 0 ? (1 - Math.exp(-decay * rawTo)) : 0;
  }
  return { fe, hasAnyTo: false, fallbackFloor: fbFloor };
}

export function calcDailyChips(bars, idx, opts) {
  const arr = Array.isArray(bars) ? bars : []; if (!arr.length) return null;
  const o = opts || {}, bins = Math.max(2, Math.floor(Number(o.bins) || 150)), maxWin = Math.max(1, Math.floor(Number(o.win) || 480));
  const decay = parseDecay(o.decay), ffRatio = parseFF(o.useFreeFloat !== false, o.freeFloatRatio);
  const distModel = normModel(o.distModel), vwapPos = Array.isArray(o.vwapPos) ? o.vwapPos : null;
  const a = idx == null ? arr.length - 1 : clamp(Math.floor(Number(idx)), 0, arr.length - 1), startFloor = Math.max(0, a - maxWin + 1);
  const { fe, hasAnyTo, fallbackFloor } = buildTurnoverFe(arr, startFloor, a, decay, ffRatio);
  let surv = 1, startIdx = a;
  for (let i = a; i >= fallbackFloor; i -= 1) { startIdx = i; surv *= (1 - fe[i - startFloor]); if (a - i + 1 >= 60 && surv < 0.005) break; }
  const g = initGrid(arr, startIdx, a, bins, 0.01); if (!g) return null;
  for (let i = startIdx; i <= a; i += 1) stepDecay(g, bins, fe[i - startFloor], arr[i], vwapPos?.[i] ?? null, distModel);
  const close = arr[a] && okNum(arr[a].close) ? arr[a].close : g.prices[Math.floor(bins / 2)];
  return summarizeDist(g, close, {
    mode: 'cyq', coverage: hasAnyTo ? clamp(1 - surv, 0, 1) : 1, usedBars: a - startIdx + 1,
    basis: (hasAnyTo && ffRatio > 1.001) ? 'free_float' : (hasAnyTo ? 'float' : 'volume'), decay,
  });
}

export function calcVisibleVpvr(bars, fromIdx, toIdx, opts) {
  const arr = Array.isArray(bars) ? bars : []; if (!arr.length) return null;
  const o = opts || {}, bins = Math.max(2, Math.floor(Number(o.bins) || 150)), distModel = normModel(o.distModel);
  const vwapPos = Array.isArray(o.vwapPos) ? o.vwapPos : null;
  const i0 = clamp(Math.floor(Number(fromIdx ?? 0)), 0, arr.length - 1), i1 = clamp(Math.floor(Number(toIdx ?? (arr.length - 1))), i0, arr.length - 1);
  const g = initGrid(arr, i0, i1, bins, 0.005); if (!g) return null;
  for (let i = i0; i <= i1; i += 1) {
    const b = arr[i], w = g.useAmt ? (okNum(b?.amount) && b.amount > 0 ? b.amount : 0) : (okNum(b?.volume) && b.volume > 0 ? b.volume : 1);
    if (w > 0) addBarMass(g, bins, b, w, vwapPos?.[i] ?? null, distModel);
  }
  const refIdx = o.refIdx != null ? clamp(Math.floor(Number(o.refIdx)), 0, arr.length - 1) : i1;
  const close = arr[refIdx] && okNum(arr[refIdx].close) ? arr[refIdx].close : g.prices[Math.floor(bins / 2)];
  return summarizeDist(g, close, { mode: 'vpvr', coverage: 1, usedBars: i1 - i0 + 1, basis: g.useAmt ? 'amount' : 'volume', decay: 0 });
}

export function calcChipProfitSeries(bars, opts) {
  const arr = Array.isArray(bars) ? bars : [], n = arr.length, out = new Array(n).fill(50); if (!n) return out;
  const o = opts || {}, tools = o.tools || {}, meta = o.chipsMeta || {};
  const decay = parseDecay(o.decay ?? tools.chipDecay), ffRatio = parseFF(o.useFreeFloat !== undefined ? o.useFreeFloat : tools.chipBasis !== 'total', o.freeFloatRatio ?? meta.free_float_ratio);
  const vwapPos = Array.isArray(o.vwapPos) ? o.vwapPos : (Array.isArray(meta.vwap_pos) ? meta.vwap_pos : null);
  const g = initGrid(arr, 0, n - 1, 120, 0.01);
  if (!g || !g.hasTo) {
    let amtSum = 0, amtCnt = 0;
    for (let i = 0; i < n; i += 1) if (okNum(arr[i]?.amount) && arr[i].amount > 0) { amtSum += arr[i].amount; amtCnt += 1; }
    const avgAmt = amtCnt > 0 ? amtSum / amtCnt : 1;
    for (let i = 0; i < n; i += 1) {
      const c = okNum(arr[i]?.close) ? arr[i].close : 0; let pw = 0, tw = 0;
      for (let k = Math.max(0, i - 59); k <= i; k += 1) {
        const bk = arr[k] || {}, w = (okNum(bk.amount) && bk.amount > 0 ? bk.amount : avgAmt) * Math.pow(0.97, i - k);
        const bc = okNum(bk.close) ? bk.close : 0, bh = okNum(bk.high) ? bk.high : bc, bl = okNum(bk.low) ? bk.low : bc;
        pw += (bh > bl ? clamp((c - bl) / (bh - bl), 0, 1) : (bc < c ? 1 : (bc === c ? 0.5 : 0))) * w; tw += w;
      }
      out[i] = Math.round(clamp(tw > 0 ? (pw / tw) * 100 : 50, 3, 97));
    }
    return out;
  }
  const { fe } = buildTurnoverFe(arr, 0, n - 1, decay, ffRatio), half = g.step * 0.5;
  for (let i = 0; i < n; i += 1) {
    stepDecay(g, 120, fe[i], arr[i], vwapPos?.[i] ?? null, 'hybrid');
    let sum = 0, win = 0; const c = okNum(arr[i]?.close) ? arr[i].close : 0;
    for (let k = 0; k < 120; k += 1) {
      const dk = g.dist[k], bLo = g.prices[k] - half; sum += dk;
      if (g.prices[k] + half <= c) win += dk; else if (bLo < c) win += dk * ((c - bLo) / g.step);
    }
    out[i] = Math.round(clamp(sum > 0 ? (win / sum) * 100 : 50, 3, 97));
  }
  return out;
}

export function resolveChipTargetIdx(dailyBars, targetDate8) {
  if (!Array.isArray(dailyBars) || !dailyBars.length) return -1;
  const tgt = String(targetDate8 || '').replace(/\D/g, '').slice(0, 8); if (tgt.length !== 8) return dailyBars.length - 1;
  let lo = 0, hi = dailyBars.length - 1, ans = -1;
  while (lo <= hi) { const mid = (lo + hi) >> 1, d = d8Of(dailyBars[mid]); if (d && d <= tgt) { ans = mid; lo = mid + 1; } else hi = mid - 1; }
  return ans >= 0 ? ans : 0;
}

export function resolveChipsSnapshot(ctx) {
  const { kd, chipsMeta, dailyKd, dailyMeta, key, period, isEtf, vr, tools, cache } = ctx || {};
  if (!Array.isArray(kd) || !kd.length) return null;
  const t = tools || {}, decay = parseDecay(t.chipDecay), useFF = t.chipBasis !== 'total', distModel = normModel(t.chipDist);
  const vFrom = isEtf && Number.isFinite(vr?.from) ? clamp(Math.floor(vr.from), 0, kd.length - 1) : 0;
  const vTo = isEtf && Number.isFinite(vr?.to) ? clamp(Math.ceil(vr.to), vFrom, kd.length - 1) : (kd.length - 1);
  const useDailyForW = period === 'w' && !isEtf && dailyKd?.length > 0;
  const srcKd = useDailyForW ? dailyKd : kd, srcMeta = useDailyForW ? dailyMeta : chipsMeta;
  const targetIdx = useDailyForW ? resolveChipTargetIdx(dailyKd, d8Of(kd[key])) : key;
  const sig = [period, isEtf ? 1 : 0, targetIdx, key, isEtf ? vFrom : 0, isEtf ? vTo : 0, decay, useFF ? 1 : 0, distModel].join('|');
  if (cache && cache.sig === sig && cache.srcKd === srcKd && cache.srcMeta === srcMeta && cache.kd === kd) return cache;
  const vwapPos = (Array.isArray(srcMeta?.vwap_pos) && srcMeta.vwap_pos.length === srcKd.length) ? srcMeta.vwap_pos : null;
  const cyqOpts = { decay, useFreeFloat: useFF, freeFloatRatio: srcMeta?.free_float_ratio, distModel, vwapPos, period: useDailyForW ? 'd' : period };
  const chips = isEtf ? calcVisibleVpvr(kd, vFrom, vTo, { refIdx: key, distModel, vwapPos }) : calcDailyChips(srcKd, targetIdx, cyqOpts);
  let ghostChips = null;
  if (!isEtf && chips) {
    const ghostIdx = targetIdx - ((period === 'w' && !useDailyForW) ? 2 : 10);
    if (ghostIdx >= 5) ghostChips = calcDailyChips(srcKd, ghostIdx, cyqOpts);
  }
  return chips ? { sig, srcKd, srcMeta, kd, chips, ghostChips } : null;
}

export function aggregateIntradayChips(chips, hoverSlot, curPrice) {
  if (!chips) return null;
  let buckets = null;
  if (chips.ticks?.rows?.length && hoverSlot != null) {
    const agg = new Map();
    chips.ticks.rows.forEach((row) => { if (row && row[0] <= hoverSlot && row[2] > 0) { const p = row[1] / 1000; agg.set(p, (agg.get(p) || 0) + row[2]); } });
    buckets = Array.from(agg.entries()).map(([p, v]) => ({ p, v })).sort((a, b) => a.p - b.p);
  } else if (Array.isArray(chips.vp?.buckets)) buckets = chips.vp.buckets;
  if (!buckets?.length) return null;
  let maxV = 0, totalV = 0, pvSum = 0, winV = 0, pocPrice = buckets[0].p, pocVol = 0;
  for (let i = 0; i < buckets.length; i += 1) {
    const b = buckets[i]; if (!(b?.v > 0)) continue;
    totalV += b.v; pvSum += b.p * b.v;
    if (b.v > maxV) { maxV = b.v; pocPrice = b.p; pocVol = b.v; }
    if (curPrice != null && b.p <= curPrice) winV += b.v;
  }
  return (maxV > 0 && totalV > 0) ? { buckets, maxV, totalV, pocPrice, pocVol, avgPrice: pvSum / totalV, winner: curPrice != null ? winV / totalV : null } : null;
}
