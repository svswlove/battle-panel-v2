/**
 * K线 v2 缠论纯数学引擎（纯 ESM，零 DOM，零裸色值，Node 可直接单测）。
 */
const INF = Infinity;
const isMerged = (arr) => !!(arr?.[0]?.mk === 1);
const isContained = (aHi, aLo, bHi, bLo) => (aHi >= bHi && aLo <= bLo) || (aHi <= bHi && aLo >= bLo);
const toBars = (x) => (!x ? [] : Array.isArray(x) ? x
  : (Array.isArray(x.o) && typeof x.n === 'number' ? Array.from({ length: x.n }, (_, i) => ({ t: '', o: +x.o[i], h: +x.h[i], l: +x.l[i], c: +x.c[i], v: +(x.v ? x.v[i] : 0) })) : []));

export function vpReadStat(bars, loRaw, hiRaw, vaPct, pip) {
  const lo = +loRaw, hi = +hiRaw; if (!(hi > lo) || !bars?.length) return null;
  const span = hi - lo, bw = Math.max(Math.max(1e-9, +pip || 0.01), Math.min(span / 15, span / 40));
  const rows = Math.max(1, Math.ceil(span / bw - 1e-9)), step = span / rows, vols = new Array(rows).fill(0);
  let total = 0;
  for (let j = 0; j < bars.length; j += 1) {
    const b = bars[j], v = +b.volume || 0; if (!(v > 0)) continue;
    let bl = +b.low, bh = +b.high; if (!(bh >= bl)) continue;
    bl = Math.max(lo, Math.min(hi, bl)); bh = Math.max(lo, Math.min(hi, bh)); if (!(bh >= bl)) continue;
    const k1 = Math.max(0, Math.min(rows - 1, Math.floor((bl - lo) / step))), k2 = Math.max(0, Math.min(rows - 1, Math.floor((bh - lo) / step)));
    const bspan = bh - bl;
    if (!(bspan > 0)) { vols[k1] += v; total += v; continue; }
    for (let k = k1; k <= k2; k += 1) {
      const a = lo + k * step, ov = Math.min(bh, a + step) - Math.max(bl, a);
      if (ov > 0) { const vv = (v * ov) / bspan; vols[k] += vv; total += vv; }
    }
  }
  if (!(total > 0)) return null;
  let poc = 0, maxV = 0;
  for (let i = 0; i < rows; i += 1) if (vols[i] > maxV) { maxV = vols[i]; poc = i; }
  const target = (total * Math.max(1, Math.min(100, +vaPct || 70))) / 100;
  let from = poc, to = poc, cum = vols[poc];
  while (cum < target && (from > 0 || to < rows - 1)) {
    const upV = to < rows - 1 ? vols[to + 1] : -1, dnV = from > 0 ? vols[from - 1] : -1;
    if (upV >= dnV) { to += 1; cum += upV; } else { from -= 1; cum += dnV; }
  }
  while (from < poc && !(vols[from] > 0)) from += 1;
  while (to > poc && !(vols[to] > 0)) to -= 1;
  return { poc: lo + (poc + 0.5) * step, vah: lo + (to + 1) * step, val: lo + from * step, vaCum: cum, vaTarget: target, total, rows, step, pocIdx: poc, fromIdx: from, toIdx: to };
}

export function chanMergeBars(barsLike) {
  const bars = toBars(barsLike), out = [];
  for (let k = 0; k < bars.length; k += 1) {
    const b = bars[k], h = +(b.h ?? b.high), l = +(b.l ?? b.low), o = +(b.o ?? b.open), c = +(b.c ?? b.close);
    if (!Number.isFinite(h) || !Number.isFinite(l)) continue;
    const last = out[out.length - 1];
    if (!last || !isContained(last.mh, last.ml, h, l)) { out.push({ mk: 1, i: k, e: k, mh: h, ml: l, hiIdx: k, loIdx: k, dir: 0, cnt: 1 }); continue; }
    const up = out.length >= 2 ? (last.mh > out[out.length - 2].mh) : (c >= o);
    if (up ? h > last.mh : h < last.mh) { last.mh = h; last.hiIdx = k; }
    if (up ? l > last.ml : l < last.ml) { last.ml = l; last.loIdx = k; }
    last.dir = up ? 1 : -1; last.e = k; last.cnt += 1;
  }
  return out;
}

export function chanFindFractals(mergedOrBars) {
  const merged = isMerged(mergedOrBars) ? mergedOrBars : chanMergeBars(mergedOrBars), out = [];
  for (let i = 1; i + 1 < merged.length; i += 1) {
    const a = merged[i - 1], b = merged[i], c = merged[i + 1], nx = merged[i + 2];
    const isTop = b.mh > a.mh && b.mh > c.mh, isBot = !isTop && b.ml < a.ml && b.ml < c.ml;
    if (isTop || isBot) out.push({
      kind: isTop ? 'top' : 'bottom', mi: i, priceIdx: isTop ? b.hiIdx : b.loIdx, price: isTop ? b.mh : b.ml,
      timeIdx: c.i, zoneLo: isTop ? Math.max(a.ml, c.ml) : b.ml, zoneHi: isTop ? b.mh : Math.min(a.mh, c.mh),
      confirmIdx: nx ? nx.i : INF, confirmed: !!nx,
    });
  }
  return out;
}

export function chanBuildPens(mergedOrBars, opts) {
  const o = opts || {}, breakMode = !!o.brk, minGap = o.minGap ?? 2;
  const merged = isMerged(mergedOrBars) ? mergedOrBars : chanMergeBars(mergedOrBars), fracs = o.fractals || chanFindFractals(merged), seq = [];
  for (let fi = 0; fi < fracs.length; fi += 1) {
    const f = { ...fracs[fi] }, last = seq[seq.length - 1];
    if (!last) { f.pushConfirm = f.confirmIdx; seq.push(f); continue; }
    const better = (ref) => (f.kind === 'top' ? f.price > ref.price : f.price < ref.price);
    if (f.kind === last.kind) { if (better(last)) { f.pushConfirm = last.pushConfirm; seq[seq.length - 1] = f; } continue; }
    if (better(last) && ((f.mi - last.mi) >= minGap || (breakMode && seq.length >= 2 && better(seq[seq.length - 2])))) { f.pushConfirm = f.confirmIdx; seq.push(f); }
  }
  const mkPen = (dir, sIdx, sP, eIdx, eP, sMi, eMi, sConf, eConf, confirmed) => ({
    dir, startIdx: sIdx, startPrice: sP, endIdx: eIdx, endPrice: eP, high: Math.max(sP, eP), low: Math.min(sP, eP),
    startMi: sMi, endMi: eMi, startConfirm: sConf, endConfirm: eConf, confirmIdx: eConf, confirmed,
  });
  const pens = [];
  for (let k = 0; k + 1 < seq.length; k += 1) {
    const s = seq[k], e = seq[k + 1], third = seq[k + 2] || null, eConf = third ? third.pushConfirm : INF;
    pens.push(mkPen(s.kind === 'bottom' ? 1 : -1, s.priceIdx, s.price, e.priceIdx, e.price, s.mi, e.mi, e.pushConfirm, eConf, !!third && eConf !== INF));
  }
  if (breakMode && seq.length >= 2 && merged.length) {
    const tail = merged[merged.length - 1], lastPen = pens[pens.length - 1], a2 = seq[seq.length - 2], topF = seq[seq.length - 1];
    if (lastPen && tail) {
      if (lastPen.dir === 1 && tail.ml < a2.price) pens.push(mkPen(-1, topF.priceIdx, topF.price, tail.e, tail.ml, topF.mi, merged.length - 1, topF.confirmIdx, INF, false));
      else if (lastPen.dir === -1 && tail.mh > a2.price) pens.push(mkPen(1, topF.priceIdx, topF.price, tail.e, tail.mh, topF.mi, merged.length - 1, topF.confirmIdx, INF, false));
    }
  }
  return pens;
}

function mergeFeature(elems) {
  const out = [];
  for (let k = 0; k < elems.length; k += 1) {
    const e = elems[k], last = out[out.length - 1];
    if (!last || !isContained(last.hi, last.lo, e.hi, e.lo)) { out.push({ ...e, pushConfirm: e.pEnd }); continue; }
    const up = k >= 2 ? (elems[k - 1].hi > elems[k - 2].hi) : (e.hi > last.hi);
    last.hi = up ? Math.max(last.hi, e.hi) : Math.min(last.hi, e.hi); last.lo = up ? Math.max(last.lo, e.lo) : Math.min(last.lo, e.lo);
    last.pe = e.pe; last.pEnd = e.pEnd;
  }
  return out;
}
function collectFeature(pens, from, d) {
  const out = [];
  for (let k = from; k < pens.length && pens[k].dir === d && pens[k].endConfirm < INF; k += 2) {
    out.push({ hi: Math.max(pens[k].startPrice, pens[k].endPrice), lo: Math.min(pens[k].startPrice, pens[k].endPrice), pi: k, pe: k, pEnd: pens[k].endConfirm });
  }
  return out;
}
function scanFeatureFractal(m, startJ, wantTop) {
  for (let j = startJ; j + 1 < m.length; j += 1) {
    const a = m[j - 1], b = m[j], c = m[j + 1];
    if (wantTop ? (b.hi > a.hi && b.hi > c.hi) : (b.lo < a.lo && b.lo < c.lo)) return c.pushConfirm < INF ? c.pushConfirm : null;
  }
  return null;
}

function fractalEnd(pens, start, dir, mode) {
  const wantTop = dir === 1, raw = collectFeature(pens, start + 1, -dir); if (raw.length < 3) return null;
  const m = mergeFeature(raw);
  for (let fi = 0; fi + 1 < m.length; fi += 1) {
    const b = m[fi], c = m[fi + 1], a = fi > 0 ? m[fi - 1] : null;
    if (!(c.pushConfirm < INF) || (!a && b.pi === b.pe)) continue;
    if (!(wantTop ? (b.hi > c.hi && (!a || b.hi > a.hi)) : (b.lo < c.lo && (!a || b.lo < a.lo)))) continue;
    const endPen = b.pi - 1; if (endPen < start + 2) continue;
    let conf = c.pushConfirm;
    if (mode <= 1) {
      const gap = a ? (wantTop ? b.lo > a.hi : b.hi < a.lo) : false;
      const r2 = gap ? null : collectFeature(pens, b.pi + 1, dir);
      const extra = gap ? scanFeatureFractal(m, fi + 1, wantTop) : (r2.length >= 3 ? scanFeatureFractal(mergeFeature(r2), 1, wantTop) : null);
      if (extra === null) continue;
      if (extra > conf) conf = extra;
    }
    return { endPen, conf };
  }
  return null;
}

function makeSeg(dir, startPen, endPen, pens, conf) {
  const sp = pens[startPen], ep = pens[endPen]; let hi = -INF, lo = INF;
  for (let k = startPen; k <= endPen; k += 1) { if (pens[k].high > hi) hi = pens[k].high; if (pens[k].low < lo) lo = pens[k].low; }
  return { dir, startPen, endPen, startIdx: sp.startIdx, startPrice: sp.startPrice, endIdx: ep.endIdx, endPrice: ep.endPrice, high: hi, low: lo, confirmIdx: conf, confirmed: conf !== INF, pens: pens.slice(startPen, endPen + 1) };
}

export function chanBuildSegments(pens, opts) {
  const mode = opts?.version !== undefined ? (+opts.version | 0) : 2, segs = [];
  if (!pens || pens.length < 3) return segs;
  let start = 0, dir = pens[0].dir, guard = 0;
  while (start + 2 < pens.length && guard < 5000) {
    guard += 1;
    let built = fractalEnd(pens, start, dir, mode);
    if (!built && mode === 3) {
      for (let q = start + 3; q < pens.length && pens[q].endConfirm < INF; q += 1) {
        if (pens[q].dir !== dir && (dir === 1 ? pens[q].endPrice < pens[start].startPrice - 1e-12 : pens[q].endPrice > pens[start].startPrice + 1e-12)) {
          built = { endPen: q - 1, conf: pens[q].confirmIdx }; break;
        }
      }
    }
    if (!built) break;
    segs.push(makeSeg(dir, start, built.endPen, pens, Math.max(built.conf, pens[start].startConfirm, segs.length ? segs[segs.length - 1].confirmIdx : -INF)));
    start = built.endPen + 1; dir = -dir;
  }
  const lastConf = segs.length ? segs[segs.length - 1].endPen + 1 : 0;
  if (pens.length > lastConf + 2) {
    const d0 = pens[lastConf].dir; let tail = pens.length - 1;
    while (tail > lastConf && pens[tail].dir !== d0) tail -= 1;
    if (tail >= lastConf + 2) { const ts = makeSeg(d0, lastConf, tail, pens, INF); ts.tentative = true; segs.push(ts); }
  }
  return segs;
}

export function chanBuildPivots(units, opts) {
  const o = opts || {}, level = o.level || 'seg', version = o.version === undefined ? 0 : (+o.version | 0), maxUnits = o.maxUnits ?? 9, out = [];
  if (!units || units.length < 3) return out;
  for (let i = 0; i + 2 < units.length;) {
    const zg = Math.min(units[i].high, units[i + 1].high, units[i + 2].high), zd = Math.max(units[i].low, units[i + 1].low, units[i + 2].low);
    if (!(zg > zd)) { i += 1; continue; }
    let j = i + 2;
    while (j + 1 < units.length && units[j + 1].low < zg && units[j + 1].high > zd && !(version === 1 && (j + 2 - i) >= maxUnits)) j += 1;
    out.push({
      index: out.length, level, zg, zd, startUnit: i, endUnit: j, startIdx: units[i].startIdx, endIdx: units[j].endIdx,
      confirmIdx: units[i + 2].confirmIdx, endConfirmIdx: j + 1 < units.length ? units[j + 1].confirmIdx : INF, open: j >= units.length - 1, is3rdEnd: j + 1 < units.length,
    });
    i = j + 1;
  }
  return out;
}

export function chanClassifyTrend(pivots) {
  if (!pivots || pivots.length < 2) return 'flat';
  const a = pivots[pivots.length - 2], b = pivots[pivots.length - 1];
  return b.zd > a.zg ? 'up' : (b.zg < a.zd ? 'down' : 'flat');
}

export function chanFindBSP(segments, pivots) {
  const res = { events: [], current: [], trend: 'flat' }; if (!segments?.length) return res;
  const pv = pivots || [], used3 = { buy: Object.create(null), sell: Object.create(null) };
  let b1 = null, s1 = null;
  for (let k = 0; k < segments.length; k += 1) {
    const seg = segments[k], ps = pv.filter((x) => x.endUnit < k), p = ps[ps.length - 1] || null;
    const trend = chanClassifyTrend(ps), isBuy = seg.dir === -1, val = isBuy ? seg.low : seg.high;
    const emit = (kind, left) => res.events.push({
      kind, segIdx: k, idx: seg.endIdx, price: val, side: isBuy ? 'buy' : 'sell', level: 'seg',
      pivotIdx: p ? p.index : -1, left, right: !left && seg.confirmIdx !== INF && seg.confirmIdx != null, confirmIdx: seg.confirmIdx,
    });
    let ext = isBuy ? INF : -INF;
    for (let i = 0; i < (p ? p.startUnit : k); i += 1) { const x = isBuy ? segments[i].low : segments[i].high; if (isBuy ? x < ext : x > ext) ext = x; }
    if (trend === (isBuy ? 'down' : 'up') && (isBuy ? val < ext : val > ext)) {
      if (isBuy) b1 = { k, val }; else s1 = { k, val };
      emit(isBuy ? 'B1' : 'S1', true);
    } else if (isBuy && b1) {
      if (val > b1.val) { emit('B2', false); b1 = null; } else { b1 = { k, val }; emit('B1', true); }
    } else if (!isBuy && s1) {
      if (val < s1.val) { emit('S2', false); s1 = null; } else { s1 = { k, val }; emit('S1', true); }
    }
    if (p) {
      const side = isBuy ? 'buy' : 'sell';
      if (!used3[side][p.index] && (isBuy ? val > p.zg : val < p.zd)) { used3[side][p.index] = 1; emit(isBuy ? 'B3' : 'S3', false); }
    }
  }
  res.trend = chanClassifyTrend(pv);
  res.current = res.events.filter((e) => e.segIdx === segments.length - 1);
  return res;
}

export function chanlunCompute(barsLike, params) {
  const bars = toBars(barsLike), p = { pen_version: 0, seg_version: 2, box_version: 0, ...(params || {}) };
  const merged = chanMergeBars(bars), fractals = chanFindFractals(merged);
  const pens = chanBuildPens(merged, { fractals, brk: +p.pen_version === 1 });
  const segments = chanBuildSegments(pens, { version: +p.seg_version });
  const pivots = chanBuildPivots(segments, { level: 'seg', version: +p.box_version });
  const penPivots = chanBuildPivots(pens, { level: 'pen', version: +p.box_version });
  return { bars, merged, fractals, pens, segments, pivots, penPivots, bsp: chanFindBSP(segments, pivots), penBsp: chanFindBSP(pens, penPivots), trend: chanClassifyTrend(pivots), params: p };
}

export function calcChanlun(kd, cfg) {
  const arr = Array.isArray(kd) ? kd : [], c = cfg || {}, n = arr.length;
  const barsLike = arr.map((k) => ({ t: String(k.t8 || k.timestamp || ''), o: k.open, h: k.high, l: k.low, c: k.close, v: k.volume ?? 0 }));
  let segV = c.segAlgo == null ? 2 : (+c.segAlgo | 0); if (segV < 0 || segV > 3) segV = 2;
  const algo = { pen_version: (+c.penAlgo | 0) === 1 ? 1 : 0, seg_version: segV, box_version: (+c.boxAlgo | 0) === 1 ? 1 : 0 };
  const st = chanlunCompute(barsLike, algo);
  const fillLine = (list) => {
    const ln = new Array(n).fill(null);
    list.forEach((u) => { if (u.startIdx >= 0 && u.startIdx < n) ln[u.startIdx] = u.startPrice; if (u.endIdx >= 0 && u.endIdx < n) ln[u.endIdx] = u.endPrice; });
    return ln;
  };
  const boxes = [
    ...(c.boxPen !== false ? st.penPivots.map((p) => ({ s: p.startIdx, e: p.endIdx, zg: p.zg, zd: p.zd, kind: 'pen' })) : []),
    ...(c.boxSeg !== false ? st.pivots.map((p) => ({ s: p.startIdx, e: p.endIdx, zg: p.zg, zd: p.zd, kind: 'seg' })) : []),
  ];
  const bands = [];
  if (c.penValue) {
    const pn = Math.max(2, Math.min(10, +c.penValueN || 3));
    st.pens.filter((p) => p?.startIdx != null && p?.endIdx != null).slice(-pn).forEach((p4) => {
      const s4 = Math.max(0, Math.min(n - 1, +p4.startIdx)), e4 = Math.max(0, Math.min(n - 1, +p4.endIdx));
      if (!(e4 > s4)) return;
      const pb = []; let blo = INF, bhi = -INF;
      for (let q4 = s4; q4 <= e4; q4 += 1) {
        const k4 = arr[q4]; if (!k4) continue;
        const lo4 = +k4.low, hi4 = +k4.high, v4 = +k4.volume || 0;
        if (hi4 >= lo4 && v4 > 0) { pb.push({ low: lo4, high: hi4, volume: v4 }); if (lo4 < blo) blo = lo4; if (hi4 > bhi) bhi = hi4; }
      }
      const rd = (pb.length && bhi > blo) ? vpReadStat(pb, blo, bhi, 70, 0.01) : null;
      if (rd) bands.push({ s: s4, e: e4, dir: +p4.dir || 1, confirmed: p4.confirmed === true, vah: rd.vah, poc: rd.poc, val: rd.val });
    });
  }
  const merges = c.showMerge ? st.merged.filter((m) => m.cnt >= 2).map((m) => ({ s: m.i, e: m.e, dir: m.dir, hi: m.mh, lo: m.ml })) : [];
  const fractals = c.showFractal ? st.fractals.map((f) => ({ i: f.timeIdx, price: f.price, kind: f.kind, confirmed: f.confirmed === true })) : [];
  const bspAnchor = String(c.bspAnchor || 'extreme') === 'confirm' ? 'confirm' : 'extreme';
  const mapBsp = (r) => (!r ? [] : (String(c.bspRange || 'last') === 'all' ? r.events : r.current)).map((e) => {
    const conf = (e.confirmIdx === INF || e.confirmIdx == null) ? null : (e.confirmIdx | 0);
    let bi = e.idx, bprice = e.price, pending = conf == null;
    if (bspAnchor === 'confirm' && conf != null && conf >= 0 && conf < n) { bi = conf; if (Number.isFinite(+arr[conf]?.close)) bprice = +arr[conf].close; pending = false; }
    return { i: bi, price: bprice, kind: e.kind, side: e.side, left: !!e.left, confirmed: !pending, pending, anchor: bspAnchor, confirmIdx: conf };
  });
  const bspSeg = c.showSegBSP ? mapBsp(st.bsp) : [], bspPen = c.showPenBSP ? mapBsp(st.penBsp) : [];
  return {
    st, pens: st.pens, segs: st.segments, penLine: fillLine(st.pens), segLine: fillLine(st.segments),
    boxes, bands, merges, fractals, bspSeg, bspPen, trend: st.trend, algo,
    counts: { merged: st.merged.length, fractals: st.fractals.length, pens: st.pens.length, segs: st.segments.length, penPivots: st.penPivots.length, segPivots: st.pivots.length, merges: merges.length, bspSeg: bspSeg.length, bspPen: bspPen.length },
  };
}
