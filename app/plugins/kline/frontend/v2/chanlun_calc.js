/**
 * K线 v2 缠论纯数学引擎（纯 ESM，零 DOM，零裸色值，Node 可直接单测）。
 * 口径与 legacy/kline_lc.js 缠论与 _vpReadStat 逐行一致。
 */

const CHAN_INF = Infinity;

function isMerged(arr) { return !!(arr && arr.length && arr[0] && arr[0].mk === 1); }
function penHigh(p) { return Math.max(p.startPrice, p.endPrice); }
function penLow(p) { return Math.min(p.startPrice, p.endPrice); }

function toBars(x) {
  if (!x) return [];
  if (Array.isArray(x)) return x;
  if (Array.isArray(x.o) && typeof x.n === 'number') {
    const out = new Array(x.n);
    for (let i = 0; i < x.n; i += 1) {
      out[i] = { t: '', o: +x.o[i], h: +x.h[i], l: +x.l[i], c: +x.c[i], v: +(x.v ? x.v[i] : 0) };
    }
    return out;
  }
  return [];
}

/** 价值区统计（对应 legacy/kline_lc.js::_vpReadStat：带宽=跨度/40，钳在 [pip, 跨度/15]）。 */
export function vpReadStat(bars, loRaw, hiRaw, vaPct, pip) {
  const lo = +loRaw; const hi = +hiRaw;
  if (!(hi > lo) || !Array.isArray(bars) || !bars.length) return null;
  const span = hi - lo;
  const bw = Math.max(Math.max(1e-9, +pip || 0.01), Math.min(span / 15, span / 40));
  const rows = Math.max(1, Math.ceil(span / bw - 1e-9));
  const step = span / rows;
  const vols = new Array(rows).fill(0);
  let total = 0;
  for (let j = 0; j < bars.length; j += 1) {
    const b = bars[j]; const v = +b.volume || 0;
    if (!(v > 0)) continue;
    let bl = +b.low; let bh = +b.high;
    if (!(bh >= bl)) continue;
    bl = Math.max(lo, Math.min(hi, bl)); bh = Math.max(lo, Math.min(hi, bh));
    if (!(bh >= bl)) continue;
    const k1 = Math.max(0, Math.min(rows - 1, Math.floor((bl - lo) / step)));
    const k2 = Math.max(0, Math.min(rows - 1, Math.floor((bh - lo) / step)));
    const bspan = bh - bl;
    if (!(bspan > 0)) { vols[k1] += v; total += v; continue; }
    for (let k = k1; k <= k2; k += 1) {
      const a = lo + k * step;
      const ov = Math.min(bh, a + step) - Math.max(bl, a);
      if (ov > 0) { const vv = (v * ov) / bspan; vols[k] += vv; total += vv; }
    }
  }
  if (!(total > 0)) return null;
  let poc = 0; let maxV = 0;
  for (let i = 0; i < rows; i += 1) if (vols[i] > maxV) { maxV = vols[i]; poc = i; }
  const pct = Math.max(1, Math.min(100, +vaPct || 70));
  let from = poc; let to = poc; let cum = vols[poc];
  const target = (total * pct) / 100;
  while (cum < target && (from > 0 || to < rows - 1)) {
    const upV = to < rows - 1 ? vols[to + 1] : -1;
    const dnV = from > 0 ? vols[from - 1] : -1;
    if (upV >= dnV) { to += 1; cum += upV; } else { from -= 1; cum += dnV; }
  }
  while (from < poc && !(vols[from] > 0)) from += 1;
  while (to > poc && !(vols[to] > 0)) to -= 1;
  return {
    poc: lo + (poc + 0.5) * step, vah: lo + (to + 1) * step, val: lo + from * step,
    vaCum: cum, vaTarget: target, total, rows, step, pocIdx: poc, fromIdx: from, toIdx: to,
  };
}

/** 1. K 线包含关系合并。 */
export function chanMergeBars(barsLike) {
  const bars = toBars(barsLike);
  const out = [];
  for (let k = 0; k < bars.length; k += 1) {
    const b = bars[k];
    const h = +(b.h !== undefined ? b.h : b.high); const l = +(b.l !== undefined ? b.l : b.low);
    const o = +(b.o !== undefined ? b.o : b.open); const c = +(b.c !== undefined ? b.c : b.close);
    if (!Number.isFinite(h) || !Number.isFinite(l)) continue;
    if (!out.length) { out.push({ mk: 1, i: k, e: k, mh: h, ml: l, hiIdx: k, loIdx: k, dir: 0, cnt: 1 }); continue; }
    const last = out[out.length - 1];
    const contained = (last.mh >= h && last.ml <= l) || (last.mh <= h && last.ml >= l);
    if (!contained) { out.push({ mk: 1, i: k, e: k, mh: h, ml: l, hiIdx: k, loIdx: k, dir: 0, cnt: 1 }); continue; }
    const up = out.length >= 2 ? (last.mh > out[out.length - 2].mh) : (c >= o);
    if (up) {
      if (h > last.mh) { last.mh = h; last.hiIdx = k; }
      if (l > last.ml) { last.ml = l; last.loIdx = k; }
      last.dir = 1;
    } else {
      if (h < last.mh) { last.mh = h; last.hiIdx = k; }
      if (l < last.ml) { last.ml = l; last.loIdx = k; }
      last.dir = -1;
    }
    last.e = k; last.cnt += 1;
  }
  return out;
}

/** 2. 顶底分型识别。 */
export function chanFindFractals(mergedOrBars) {
  const merged = isMerged(mergedOrBars) ? mergedOrBars : chanMergeBars(mergedOrBars);
  const out = [];
  for (let i = 1; i + 1 < merged.length; i += 1) {
    const a = merged[i - 1]; const b = merged[i]; const c = merged[i + 1];
    let kind = null; let price = 0; let lo = 0; let hi = 0; let priceIdx = 0;
    if (b.mh > a.mh && b.mh > c.mh) {
      kind = 'top'; price = b.mh; priceIdx = b.hiIdx; lo = Math.max(a.ml, c.ml); hi = b.mh;
    } else if (b.ml < a.ml && b.ml < c.ml) {
      kind = 'bottom'; price = b.ml; priceIdx = b.loIdx; lo = b.ml; hi = Math.min(a.mh, c.mh);
    } else continue;
    const nx = merged[i + 2];
    out.push({ kind, mi: i, priceIdx, price, timeIdx: c.i, zoneLo: lo, zoneHi: hi, confirmIdx: nx ? nx.i : CHAN_INF, confirmed: !!nx });
  }
  return out;
}

/** 3. 笔划分（penAlgo: 0=严笔 / 1=brk 突破成笔）。 */
export function chanBuildPens(mergedOrBars, opts) {
  const o = opts || {};
  const breakMode = !!o.brk;
  const merged = isMerged(mergedOrBars) ? mergedOrBars : chanMergeBars(mergedOrBars);
  const fracs = o.fractals || chanFindFractals(merged);
  const minGap = o.minGap === undefined ? 2 : o.minGap;
  const seq = [];
  for (let fi = 0; fi < fracs.length; fi += 1) {
    const f = Object.assign({}, fracs[fi]);
    if (!seq.length) { f.pushConfirm = f.confirmIdx; seq.push(f); continue; }
    const last = seq[seq.length - 1];
    if (f.kind === last.kind) {
      if (f.kind === 'top' ? f.price > last.price : f.price < last.price) { f.pushConfirm = last.pushConfirm; seq[seq.length - 1] = f; }
      continue;
    }
    if (!(f.kind === 'top' ? f.price > last.price : f.price < last.price)) continue;
    const gapOk = (f.mi - last.mi) >= minGap;
    const brk = !gapOk && breakMode && seq.length >= 2
      && (f.kind === 'top' ? f.price > seq[seq.length - 2].price : f.price < seq[seq.length - 2].price);
    if (gapOk || brk) { f.pushConfirm = f.confirmIdx; seq.push(f); }
  }
  const pens = [];
  for (let k = 0; k + 1 < seq.length; k += 1) {
    const s = seq[k]; const e = seq[k + 1]; const third = k + 2 < seq.length ? seq[k + 2] : null;
    const eConf = third ? third.pushConfirm : CHAN_INF;
    pens.push({
      dir: s.kind === 'bottom' ? 1 : -1, startIdx: s.priceIdx, startPrice: s.price, endIdx: e.priceIdx, endPrice: e.price,
      high: Math.max(s.price, e.price), low: Math.min(s.price, e.price), startMi: s.mi, endMi: e.mi,
      startConfirm: e.pushConfirm, endConfirm: eConf, confirmIdx: eConf, confirmed: !!third && eConf !== CHAN_INF,
    });
  }
  if (breakMode && seq.length >= 2 && merged.length) {
    const tail = merged[merged.length - 1]; const lastPen = pens[pens.length - 1];
    const anchor2 = seq[seq.length - 2]; const topF = seq[seq.length - 1];
    if (lastPen && tail) {
      if (lastPen.dir === 1 && tail.ml < anchor2.price) {
        pens.push({ dir: -1, startIdx: topF.priceIdx, startPrice: topF.price, endIdx: tail.e, endPrice: tail.ml,
          high: topF.price, low: tail.ml, startMi: topF.mi, endMi: merged.length - 1,
          startConfirm: topF.confirmIdx, endConfirm: CHAN_INF, confirmIdx: CHAN_INF, confirmed: false });
      } else if (lastPen.dir === -1 && tail.mh > anchor2.price) {
        pens.push({ dir: 1, startIdx: topF.priceIdx, startPrice: topF.price, endIdx: tail.e, endPrice: tail.mh,
          high: tail.mh, low: topF.price, startMi: topF.mi, endMi: merged.length - 1,
          startConfirm: topF.confirmIdx, endConfirm: CHAN_INF, confirmIdx: CHAN_INF, confirmed: false });
      }
    }
  }
  return pens;
}

// ================= 4. 线段划分（segAlgo 0..3） =================

function mergeFeature(elems) {
  const out = [];
  for (let k = 0; k < elems.length; k += 1) {
    const e = elems[k];
    if (!out.length) { out.push({ hi: e.hi, lo: e.lo, pi: e.pi, pe: e.pe, pEnd: e.pEnd, pushConfirm: e.pEnd }); continue; }
    const last = out[out.length - 1];
    if (!((last.hi >= e.hi && last.lo <= e.lo) || (last.hi <= e.hi && last.lo >= e.lo))) {
      out.push({ hi: e.hi, lo: e.lo, pi: e.pi, pe: e.pe, pEnd: e.pEnd, pushConfirm: e.pEnd }); continue;
    }
    const up = k >= 2 ? (elems[k - 1].hi > elems[k - 2].hi) : (e.hi > last.hi);
    if (up) { last.hi = Math.max(last.hi, e.hi); last.lo = Math.max(last.lo, e.lo); }
    else { last.hi = Math.min(last.hi, e.hi); last.lo = Math.min(last.lo, e.lo); }
    last.pe = e.pe; last.pEnd = e.pEnd;
  }
  return out;
}

function collectFeature(pens, from, d) {
  const out = [];
  for (let k = from; k < pens.length; k += 2) {
    if (pens[k].dir !== d || !(pens[k].endConfirm < CHAN_INF)) break;
    out.push({ hi: penHigh(pens[k]), lo: penLow(pens[k]), pi: k, pe: k, pEnd: pens[k].endConfirm });
  }
  return out;
}

function reverseFractal(pens, peakElem, dir) {
  const raw = collectFeature(pens, peakElem.pi + 1, dir);
  if (raw.length < 3) return { ok: false, pEnd: CHAN_INF };
  const mm = mergeFeature(raw);
  for (let j = 1; j + 1 < mm.length; j += 1) {
    const a = mm[j - 1]; const b = mm[j]; const c = mm[j + 1];
    if (!(dir === 1 ? (b.hi > a.hi && b.hi > c.hi) : (b.lo < a.lo && b.lo < c.lo))) continue;
    return c.pushConfirm < CHAN_INF ? { ok: true, pEnd: c.pushConfirm } : { ok: false, pEnd: CHAN_INF };
  }
  return { ok: false, pEnd: CHAN_INF };
}

function nextFractalConfirm(m, fromIdx, wantTop) {
  for (let j = fromIdx + 1; j + 1 < m.length; j += 1) {
    const a = m[j - 1]; const b = m[j]; const c = m[j + 1];
    if (!(wantTop ? (b.hi > a.hi && b.hi > c.hi) : (b.lo < a.lo && b.lo < c.lo))) continue;
    return c.pushConfirm < CHAN_INF ? c.pushConfirm : null;
  }
  return null;
}

function fractalEnd(pens, start, dir, mode) {
  const wantTop = dir === 1;
  const raw = collectFeature(pens, start + 1, -dir);
  if (raw.length < 3) return null;
  const m = mergeFeature(raw);
  for (let fi = 0; fi + 1 < m.length; fi += 1) {
    const b = m[fi]; const c = m[fi + 1];
    if (!(c.pushConfirm < CHAN_INF)) continue;
    const a = fi > 0 ? m[fi - 1] : null;
    if (!a && b.pi === b.pe) continue;
    if (!(wantTop ? (b.hi > c.hi && (!a || b.hi > a.hi)) : (b.lo < c.lo && (!a || b.lo < a.lo)))) continue;
    const endPen = b.pi - 1;
    if (endPen < start + 2) continue;
    let conf = c.pushConfirm;
    if (mode <= 1) {
      const gap = a ? (wantTop ? (b.lo > a.hi) : (b.hi < a.lo)) : false;
      if (gap) {
        const nc = nextFractalConfirm(m, fi, wantTop);
        if (nc === null) continue;
        if (nc > conf) conf = nc;
      } else {
        const rf = reverseFractal(pens, b, dir);
        if (!rf.ok) continue;
        if (rf.pEnd > conf) conf = rf.pEnd;
      }
    }
    return { endPen, conf };
  }
  return null;
}

function makeSeg(dir, startPen, endPen, sp, ep, pens, conf) {
  let hi = -CHAN_INF; let lo = CHAN_INF;
  for (let k = startPen; k <= endPen; k += 1) {
    if (pens[k].high > hi) hi = pens[k].high;
    if (pens[k].low < lo) lo = pens[k].low;
  }
  return {
    dir, startPen, endPen, startIdx: sp.startIdx, startPrice: sp.startPrice,
    endIdx: ep.endIdx, endPrice: ep.endPrice, high: hi, low: lo,
    confirmIdx: conf, confirmed: conf !== CHAN_INF, pens: pens.slice(startPen, endPen + 1),
  };
}

export function chanBuildSegments(pens, opts) {
  const mode = (opts && opts.version !== undefined) ? (+opts.version | 0) : 2;
  const segs = [];
  if (!pens || pens.length < 3) return segs;
  let start = 0; let dir = pens[0].dir; let guard = 0;
  while (start + 2 < pens.length && guard < 5000) {
    guard += 1;
    let built = fractalEnd(pens, start, dir, mode);
    if (!built && mode === 3) {
      for (let q = start + 3; q < pens.length; q += 1) {
        if (!(pens[q].endConfirm < CHAN_INF)) break;
        if (pens[q].dir === dir) continue;
        if (dir === 1 ? pens[q].endPrice < pens[start].startPrice - 1e-12 : pens[q].endPrice > pens[start].startPrice + 1e-12) {
          built = { endPen: q - 1, conf: pens[q].confirmIdx }; break;
        }
      }
    }
    if (!built) break;
    let c2 = built.conf;
    if (segs.length && c2 < segs[segs.length - 1].confirmIdx) c2 = segs[segs.length - 1].confirmIdx;
    if (c2 < pens[start].startConfirm) c2 = pens[start].startConfirm;
    segs.push(makeSeg(dir, start, built.endPen, pens[start], pens[built.endPen], pens, c2));
    start = built.endPen + 1; dir = -dir;
  }
  const lastConf = segs.length ? segs[segs.length - 1].endPen + 1 : 0;
  if (pens.length > lastConf + 2) {
    const d0 = pens[lastConf].dir; let tail = pens.length - 1;
    while (tail > lastConf && pens[tail].dir !== d0) tail -= 1;
    if (tail >= lastConf + 2) {
      const ts = makeSeg(d0, lastConf, tail, pens[lastConf], pens[tail], pens, CHAN_INF);
      ts.tentative = true; segs.push(ts);
    }
  }
  return segs;
}

// ================= 5. 中枢 / 趋势 / 1-2-3 买卖点 / 汇总 =================

export function chanBuildPivots(units, opts) {
  const o = opts || {};
  const level = o.level || 'seg';
  const version = o.version === undefined ? 0 : (+o.version | 0);
  const maxUnits = o.maxUnits === undefined ? 9 : o.maxUnits;
  const out = [];
  if (!units || units.length < 3) return out;
  let i = 0;
  while (i + 2 < units.length) {
    const zg = Math.min(units[i].high, units[i + 1].high, units[i + 2].high);
    const zd = Math.max(units[i].low, units[i + 1].low, units[i + 2].low);
    if (!(zg > zd)) { i += 1; continue; }
    let j = i + 2;
    while (j + 1 < units.length) {
      const u = units[j + 1];
      if (!(u.low < zg && u.high > zd)) break;
      if (version === 1 && (j + 2 - i) >= maxUnits) break;
      j += 1;
    }
    out.push({
      level, zg, zd, startUnit: i, endUnit: j, startIdx: units[i].startIdx, endIdx: units[j].endIdx,
      confirmIdx: units[i + 2].confirmIdx, endConfirmIdx: j + 1 < units.length ? units[j + 1].confirmIdx : CHAN_INF,
      open: j >= units.length - 1, is3rdEnd: j + 1 < units.length,
    });
    i = j + 1;
  }
  for (let q = 0; q < out.length; q += 1) out[q].index = q;
  return out;
}

export function chanClassifyTrend(pivots) {
  if (!pivots || pivots.length < 2) return 'flat';
  const a = pivots[pivots.length - 2]; const b = pivots[pivots.length - 1];
  return b.zd > a.zg ? 'up' : (b.zg < a.zd ? 'down' : 'flat');
}

export function chanFindBSP(segments, pivots) {
  const res = { events: [], current: [], trend: 'flat' };
  if (!segments || !segments.length) return res;
  const pv = pivots || [];
  const pivotsBefore = (k) => { const out = []; for (let i = 0; i < pv.length && pv[i].endUnit < k; i += 1) out.push(pv[i]); return out; };
  const extremeBefore = (k, isLow) => {
    let v = isLow ? CHAN_INF : -CHAN_INF;
    for (let i = 0; i < k; i += 1) { const x = isLow ? segments[i].low : segments[i].high; if (isLow ? x < v : x > v) v = x; }
    return v;
  };
  let b1 = null; let s1 = null;
  const b3Used = Object.create(null); const s3Used = Object.create(null);
  for (let k = 0; k < segments.length; k += 1) {
    const seg = segments[k]; const ps = pivotsBefore(k);
    const p = ps.length ? ps[ps.length - 1] : null;
    const trend = chanClassifyTrend(ps); const isBuy = seg.dir === -1; const segConf = seg.confirmIdx;
    const emit = (kind, price, left) => res.events.push({
      kind, segIdx: k, idx: seg.endIdx, price, side: isBuy ? 'buy' : 'sell',
      level: 'seg', pivotIdx: p ? p.index : -1, left,
      right: !left && segConf !== CHAN_INF && segConf != null, confirmIdx: segConf,
    });
    const madeNew = trend === (isBuy ? 'down' : 'up')
      && (isBuy ? (seg.low < extremeBefore(p ? p.startUnit : k, true)) : (seg.high > extremeBefore(p ? p.startUnit : k, false)));
    if (madeNew) {
      if (isBuy) { b1 = { k, low: seg.low }; emit('B1', seg.low, true); }
      else { s1 = { k, high: seg.high }; emit('S1', seg.high, true); }
    } else if (isBuy && b1) {
      if (seg.low > b1.low) { emit('B2', seg.low, false); b1 = null; } else { b1 = { k, low: seg.low }; emit('B1', seg.low, true); }
    } else if (!isBuy && s1) {
      if (seg.high < s1.high) { emit('S2', seg.high, false); s1 = null; } else { s1 = { k, high: seg.high }; emit('S1', seg.high, true); }
    }
    if (p) {
      if (isBuy && !b3Used[p.index] && seg.low > p.zg) { b3Used[p.index] = 1; emit('B3', seg.low, false); }
      else if (!isBuy && !s3Used[p.index] && seg.high < p.zd) { s3Used[p.index] = 1; emit('S3', seg.high, false); }
    }
  }
  res.trend = chanClassifyTrend(pv);
  const lastK = segments.length - 1;
  res.current = res.events.filter((e) => e.segIdx === lastK);
  return res;
}

export function chanlunCompute(barsLike, params) {
  const bars = toBars(barsLike);
  const p = Object.assign({ pen_version: 0, seg_version: 2, box_version: 0 }, params || {});
  const merged = chanMergeBars(bars);
  const fractals = chanFindFractals(merged);
  const pens = chanBuildPens(merged, { fractals, brk: +p.pen_version === 1 });
  const segments = chanBuildSegments(pens, { version: +p.seg_version });
  const pivots = chanBuildPivots(segments, { level: 'seg', version: +p.box_version });
  const penPivots = chanBuildPivots(pens, { level: 'pen', version: +p.box_version });
  const bsp = chanFindBSP(segments, pivots);
  const penBsp = chanFindBSP(pens, penPivots);
  return { bars, merged, fractals, pens, segments, pivots, penPivots, bsp, penBsp, trend: chanClassifyTrend(pivots), params: p };
}

/** 完整缠论输出（笔/线段折线、中枢框、笔价值区 VAH/POC/VAL、合并K、分型与 1/2/3 买卖点）。 */
export function calcChanlun(kd, cfg) {
  const arr = Array.isArray(kd) ? kd : []; const c = cfg || {}; const n = arr.length;
  const barsLike = arr.map((k) => ({ t: String(k.t8 || k.timestamp || ''), o: k.open, h: k.high, l: k.low, c: k.close, v: k.volume == null ? 0 : k.volume }));
  let segV = c.segAlgo == null ? 2 : (+c.segAlgo | 0);
  if (segV < 0 || segV > 3) segV = 2;
  const algo = { pen_version: (+c.penAlgo | 0) === 1 ? 1 : 0, seg_version: segV, box_version: (+c.boxAlgo | 0) === 1 ? 1 : 0 };
  const st = chanlunCompute(barsLike, algo);
  const penLine = new Array(n).fill(null); const segLine = new Array(n).fill(null);
  st.pens.forEach((p2) => { if (p2.startIdx >= 0 && p2.startIdx < n) penLine[p2.startIdx] = p2.startPrice; if (p2.endIdx >= 0 && p2.endIdx < n) penLine[p2.endIdx] = p2.endPrice; });
  st.segments.forEach((s2) => { if (s2.startIdx >= 0 && s2.startIdx < n) segLine[s2.startIdx] = s2.startPrice; if (s2.endIdx >= 0 && s2.endIdx < n) segLine[s2.endIdx] = s2.endPrice; });
  const boxes = [];
  if (c.boxPen !== false) st.penPivots.forEach((p3) => boxes.push({ s: p3.startIdx, e: p3.endIdx, zg: p3.zg, zd: p3.zd, kind: 'pen' }));
  if (c.boxSeg !== false) st.pivots.forEach((p3) => boxes.push({ s: p3.startIdx, e: p3.endIdx, zg: p3.zg, zd: p3.zd, kind: 'seg' }));
  const bands = [];
  if (c.penValue) {
    const pn = Math.max(2, Math.min(10, +c.penValueN || 3));
    st.pens.filter((p4) => p4 && p4.startIdx != null && p4.endIdx != null).slice(-pn).forEach((p4) => {
      const s4 = Math.max(0, Math.min(n - 1, +p4.startIdx)); const e4 = Math.max(0, Math.min(n - 1, +p4.endIdx));
      if (!(e4 > s4)) return;
      const pb = []; let blo = Infinity; let bhi = -Infinity;
      for (let q4 = s4; q4 <= e4; q4 += 1) {
        const k4 = arr[q4]; if (!k4) continue;
        const lo4 = +k4.low; const hi4 = +k4.high; const v4 = +k4.volume || 0;
        if (!(hi4 >= lo4) || !(v4 > 0)) continue;
        pb.push({ low: lo4, high: hi4, volume: v4 });
        if (lo4 < blo) blo = lo4; if (hi4 > bhi) bhi = hi4;
      }
      if (!pb.length || !(bhi > blo)) return;
      const rd = vpReadStat(pb, blo, bhi, 70, 0.01);
      if (rd) bands.push({ s: s4, e: e4, dir: +p4.dir || 1, confirmed: p4.confirmed === true, vah: rd.vah, poc: rd.poc, val: rd.val });
    });
  }
  const merges = c.showMerge ? st.merged.filter((m) => m.cnt >= 2).map((m) => ({ s: m.i, e: m.e, dir: m.dir, hi: m.mh, lo: m.ml })) : [];
  const fractals = c.showFractal ? st.fractals.map((f) => ({ i: f.timeIdx, price: f.price, kind: f.kind, confirmed: f.confirmed === true })) : [];
  const bspPick = (r) => (!r ? [] : (String(c.bspRange || 'last') === 'all' ? r.events : r.current));
  const bspAnchor = String(c.bspAnchor || 'extreme') === 'confirm' ? 'confirm' : 'extreme';
  const mapBsp = (list) => list.map((e) => {
    const conf = (e.confirmIdx === CHAN_INF || e.confirmIdx == null) ? null : (e.confirmIdx | 0);
    let bi = e.idx; let bprice = e.price; let pending = conf == null;
    if (bspAnchor === 'confirm' && conf != null && conf >= 0 && conf < n) {
      bi = conf; if (arr[conf] && arr[conf].close != null && Number.isFinite(+arr[conf].close)) bprice = +arr[conf].close;
      pending = false;
    }
    return { i: bi, price: bprice, kind: e.kind, side: e.side, left: !!e.left, confirmed: !pending, pending, anchor: bspAnchor, confirmIdx: conf };
  });
  const bspSeg = c.showSegBSP ? mapBsp(bspPick(st.bsp)) : [];
  const bspPen = c.showPenBSP ? mapBsp(bspPick(st.penBsp)) : [];
  return {
    st, pens: st.pens, segs: st.segments, penLine, segLine, boxes, bands, merges, fractals, bspSeg, bspPen, trend: st.trend, algo,
    counts: {
      merged: st.merged.length, fractals: st.fractals.length, pens: st.pens.length, segs: st.segments.length,
      penPivots: st.penPivots.length, segPivots: st.pivots.length, merges: merges.length, bspSeg: bspSeg.length, bspPen: bspPen.length,
    },
  };
}
