/** intraday 卡 · 宽基 ETF 分时监控 × 龙队穿透速览（三栏一体卡纯计算与 SVG 构建，零 DOM / 零裸色）。 */
import { esc, num, pct } from './format.js';

export const TOTAL_SLOTS = 240;
export const MIDDAY_SLOT = 120;
export const CORE_STRIP_ORDER = ['000300.SH', '000016.SH', '000905.SH', '000852.SH', '000688.SH', '399006.SZ'];
export const PEN_RANK_ORDER = ['all_a', ...CORE_STRIP_ORDER];
export const STAGE_GEO = { W: 500, H: 184, ML: 8, MR: 50, MT: 10, MB: 20 };

const isFin = (v) => v != null && v !== '' && Number.isFinite(Number(v));
const nVal = (v) => (isFin(v) ? Number(v) : null);

export function fmtYiOrWan(yiVal, empty = '—') {
  const v = nVal(yiVal);
  if (v === null) return empty;
  if (Math.abs(v) >= 1) return `${v.toFixed(2)}亿`;
  const wan = v * 10000;
  return wan >= 100 ? `${wan.toFixed(0)}万` : `${wan.toFixed(1)}万`;
}

export const fmtRatioX = (v, empty = '—') => { const n = nVal(v); return n === null ? empty : `${n.toFixed(1)}×`; };
export const fmtBpSigned = (v, empty = '—') => { const n = nVal(v); return n === null ? empty : `${n > 0 ? '+' : ''}${n.toFixed(1)}bp`; };
export const fmtShortMd = (iso) => { const s = String(iso || '').replace(/\D/g, ''); return s.length >= 8 ? `${s.slice(4, 6)}/${s.slice(6, 8)}` : ''; };
export const toneCls = (v) => { const n = nVal(v); return n === null || n === 0 ? '' : (n > 0 ? 'is-up' : 'is-dn'); };

export function stableIndexEtfs(idxObj) {
  const list = Array.isArray(idxObj?.etfs) ? idxObj.etfs.slice() : [];
  return list.sort((a, b) => (nVal(b?.avg20_yi) ?? 0) - (nVal(a?.avg20_yi) ?? 0) || String(a?.code || '').localeCompare(String(b?.code || '')));
}

export function pickDefaultSelection(intraDoc) {
  const indices = intraDoc?.indices || {};
  let best = null;
  for (const idxId of CORE_STRIP_ORDER) {
    for (const e of stableIndexEtfs(indices[idxId])) {
      const sc = Number(e?.surge_count) || 0, sa = nVal(e?.surge_amt_yi) ?? 0, pr = nVal(e?.peak_ratio) ?? 0;
      if (sc > 0) {
        const score = sa * 10 + pr;
        if (!best || score > best.score) best = { kind: 'etf', idxId, etfCode: String(e.code), score };
      }
    }
  }
  if (best) return { kind: best.kind, idxId: best.idxId, etfCode: best.etfCode };
  const fbIdx = CORE_STRIP_ORDER.find((id) => indices[id]) || '000300.SH';
  const fbEtf = stableIndexEtfs(indices[fbIdx])[0];
  return fbEtf ? { kind: 'etf', idxId: fbIdx, etfCode: String(fbEtf.code) } : { kind: 'basket', idxId: fbIdx, etfCode: '' };
}

export function buildStripSvg(etf, filledCount) {
  const mAmt = Array.isArray(etf?.m_amt) ? etf.m_amt : [];
  const mBase = Array.isArray(etf?.m_base) ? etf.m_base : [];
  const segs = Array.isArray(etf?.surge_segments) ? etf.surge_segments : [];
  const n = Math.min(TOTAL_SLOTS, Math.max(mAmt.length, Number(filledCount) || 0));
  const surgeMap = new Uint8Array(TOTAL_SLOTS);
  segs.forEach((sg) => {
    const s = Math.max(0, Number(sg.s) || 0), e = Math.min(TOTAL_SLOTS - 1, Number(sg.e) || 0), code = sg.protect ? 2 : 1;
    for (let k = s; k <= e; k += 1) if (code > surgeMap[k]) surgeMap[k] = code;
  });
  const paths = { t1: '', t2: '', t3: '', warn: '', up: '' };
  const addRect = (key, k) => { paths[key] += `M${k},0h0.88v6h-0.88Z`; };
  for (let k = 0; k < n; k += 1) {
    const a = nVal(mAmt[k]) ?? 0, b = nVal(mBase[k]) ?? 0;
    const r = b > 1e-6 ? a / b : 0;
    if (surgeMap[k] === 2) addRect('up', k);
    else if (surgeMap[k] === 1 || (a >= 0.06 && r >= 2.2)) addRect('warn', k);
    else if (r >= 1.35) addRect('t3', k);
    else if (r >= 0.72) addRect('t2', k);
    else addRect('t1', k);
  }
  return `<svg class="dps-strip-svg" viewBox="0 0 ${TOTAL_SLOTS} 6" preserveAspectRatio="none" aria-hidden="true">`
    + `<rect class="dps-st-trk" x="0" y="0" width="${TOTAL_SLOTS}" height="6" rx="1"/>`
    + (n > 0 && n < TOTAL_SLOTS ? `<rect class="dps-st-reach" x="0" y="0" width="${n}" height="6"/>` : '')
    + (paths.t1 ? `<path class="dps-st-t1" d="${paths.t1}"/>` : '')
    + (paths.t2 ? `<path class="dps-st-t2" d="${paths.t2}"/>` : '')
    + (paths.t3 ? `<path class="dps-st-t3" d="${paths.t3}"/>` : '')
    + (paths.warn ? `<path class="dps-st-warn" d="${paths.warn}"/>` : '')
    + (paths.up ? `<path class="dps-st-up" d="${paths.up}"/>` : '')
    + `<line class="dps-st-mid" x1="${MIDDAY_SLOT}" y1="0" x2="${MIDDAY_SLOT}" y2="6"/>`
    + '<line class="dps-strip-cur" x1="0" y1="0" x2="0" y2="6" hidden/></svg>';
}

export function buildPulseRailSvg(pulseNodes, indices) {
  const nodes = Array.isArray(pulseNodes) ? pulseNodes : [];
  const segCaps = [];
  for (const idxId of CORE_STRIP_ORDER) {
    for (const e of (indices?.[idxId]?.etfs || [])) {
      for (const sg of (e?.surge_segments || [])) {
        const s = Math.max(0, Number(sg.s) || 0), end = Math.min(TOTAL_SLOTS - 1, Number(sg.e) || 0);
        if (end >= s) segCaps.push({ s, w: Math.max(1.6, end - s + 1), prot: !!sg.protect });
      }
    }
  }
  const capsSvg = segCaps.slice(0, 80).map((c) => `<rect class="dps-pr-seg${c.prot ? ' is-up' : ''}" x="${c.s.toFixed(1)}" y="5.8" width="${c.w.toFixed(1)}" height="4.4" rx="2.2"/>`).join('');
  const dotsSvg = nodes.map((nd) => {
    const sl = Math.max(2, Math.min(TOTAL_SLOTS - 2, Number(nd.slot) || 0));
    const tip = `${nd.t || ''} · ${nd.etf_code || ''} 放量 ${fmtRatioX(nd.ratio)} (${fmtYiOrWan(nd.amt_yi)})`;
    return `<g class="dps-pr-node${nd.protect ? ' is-up' : ''}" data-dps-pulse-slot="${sl}" data-dps-pulse-idx="${esc(nd.index_id || '')}" data-dps-pulse-etf="${esc(nd.etf_code || '')}"><title>${esc(tip)}</title><circle cx="${sl.toFixed(1)}" cy="8" r="3.1"/></g>`;
  }).join('');
  return `<svg class="dps-pulse-svg" viewBox="0 0 ${TOTAL_SLOTS} 16" preserveAspectRatio="none" role="img" aria-label="宽基ETF放量共振时间轴">`
    + `<line class="dps-pr-line" x1="0" y1="8" x2="${TOTAL_SLOTS}" y2="8"/>`
    + `<line class="dps-st-mid" x1="${MIDDAY_SLOT}" y1="2" x2="${MIDDAY_SLOT}" y2="14"/>`
    + `${capsSvg}${dotsSvg}</svg>`;
}

function buildBasketTarget(idxId, idxObj, times) {
  const bars = Array.isArray(idxObj?.bars) ? idxObj.bars : [];
  const mPct = bars.map((b) => nVal(b?.e ?? b?.i));
  const refPct = bars.map((b) => nVal(b?.i));
  const mAmt = bars.map((b) => nVal(b?.a) ?? 0);
  const mBase = bars.map((b) => nVal(b?.b) ?? 0);
  const mPrem = bars.map((b) => nVal(b?.p));
  const minFloor = idxId === 'all_a' ? 0.8 : 0.2;
  const hits = [];
  for (let k = 0; k < mAmt.length; k += 1) {
    const r = mBase[k] > 1e-6 ? mAmt[k] / mBase[k] : 0;
    if (mAmt[k] >= minFloor && r >= 2.0) hits.push({ k, a: mAmt[k], r, prot: (mPrem[k] != null && mPrem[k] > 0) || String(times[k] || '') >= '14:30' });
  }
  const segs = [];
  hits.forEach((h) => {
    const prev = segs[segs.length - 1];
    const sameHalf = prev && ((prev.e < MIDDAY_SLOT && h.k < MIDDAY_SLOT) || (prev.e >= MIDDAY_SLOT && h.k >= MIDDAY_SLOT));
    if (sameHalf && h.k - prev.e <= 3) { prev.e = h.k; prev.t1 = times[h.k] || ''; prev.peak_r = Math.max(prev.peak_r, h.r); prev.amt_yi += h.a; prev.protect = prev.protect || h.prot; }
    else segs.push({ s: h.k, e: h.k, t0: times[h.k] || '', t1: times[h.k] || '', peak_r: h.r, amt_yi: h.a, protect: h.prot });
  });
  const sm = idxObj?.summary || {}, lastIdx = bars.length - 1, lb = lastIdx >= 0 ? bars[lastIdx] : null;
  const lastR = lb && (nVal(lb.b) ?? 0) > 1e-6 ? (nVal(lb.a) ?? 0) / nVal(lb.b) : null;
  return {
    isBasket: true, idxId, code: idxObj?.index_code || (idxId === 'all_a' ? '880008.SH' : idxId),
    tsCode: idxObj?.index_code || (idxId === 'all_a' ? '880008.SH' : idxId),
    title: `${idxObj?.short_name || idxObj?.name || idxId} · 核心ETF篮子`,
    badge: `${idxObj?.etf_count || (idxObj?.etfs?.length || 0)}只合力`,
    price: null, prevClose: null, pct: nVal(sm.basket_pct ?? sm.idx_pct), idxPct: nVal(sm.idx_pct),
    premBp: nVal(sm.prem_bp), cumAmtYi: nVal(sm.amt_yi), cumRatio: nVal(sm.cum_ratio),
    lastMinAmtYi: lb ? nVal(lb.a) : null, lastMinRatio: lastR,
    peakRatio: nVal(sm.peak_min_ratio), peakT: sm.peak_min_t || '',
    segs, mPct, refPct, mAmt, mBase, mPrem,
  };
}

export function resolveFocusTarget(intraDoc, sel) {
  const indices = intraDoc?.indices || {}, times = Array.isArray(intraDoc?.times) ? intraDoc.times : [];
  const idxId = indices[sel?.idxId] ? sel.idxId : (CORE_STRIP_ORDER.find((id) => indices[id]) || '000300.SH');
  const idxObj = indices[idxId];
  if (!idxObj) return null;
  if (sel?.kind === 'basket' || idxId === 'all_a') return buildBasketTarget(idxId, idxObj, times);
  const etfs = stableIndexEtfs(idxObj);
  const etf = etfs.find((e) => String(e.code) === String(sel?.etfCode)) || etfs[0];
  if (!etf) return buildBasketTarget(idxId, idxObj, times);
  const idxBars = Array.isArray(idxObj.bars) ? idxObj.bars : [];
  const refPct = idxBars.map((b) => nVal(b?.i));
  const mPct = Array.isArray(etf.m_pct) ? etf.m_pct : [];
  const mAmt = Array.isArray(etf.m_amt) ? etf.m_amt : [];
  const mBase = Array.isArray(etf.m_base) ? etf.m_base : [];
  const mPrem = mPct.map((ep, k) => (isFin(ep) && isFin(refPct[k]) ? Number(((Number(ep) - Number(refPct[k])) * 100).toFixed(1)) : null));
  return {
    isBasket: false, idxId, code: etf.code, tsCode: etf.ts_code || etf.code,
    title: etf.name || etf.code, badge: etf.code,
    price: nVal(etf.price), prevClose: nVal(etf.prev_close), pct: nVal(etf.pct),
    idxPct: nVal(idxObj.summary?.idx_pct), premBp: nVal(etf.prem_bp),
    cumAmtYi: nVal(etf.amt_yi), cumRatio: nVal(etf.ratio),
    lastMinAmtYi: nVal(etf.last_min_amt_yi), lastMinRatio: nVal(etf.last_min_ratio),
    peakRatio: nVal(etf.peak_ratio), peakT: etf.peak_t || '',
    segs: Array.isArray(etf.surge_segments) ? etf.surge_segments : [],
    mPct, refPct, mAmt, mBase, mPrem,
  };
}

export function buildFocusStageSvg(target, times) {
  const { W, H, ML, MR, MT, MB } = STAGE_GEO;
  const plotW = W - ML - MR, plotH = H - MT - MB, priceH = plotH * 0.68, volH = plotH * 0.30, baseY = MT + plotH;
  const xAt = (k) => ML + ((k + 0.5) / TOTAL_SLOTS) * plotW;
  const pctSamples = [...(target?.mPct || []), ...(target?.refPct || [])].filter(isFin).map(Number);
  let lo = pctSamples.length ? Math.min(...pctSamples) : -0.8, hi = pctSamples.length ? Math.max(...pctSamples) : 0.8;
  if (lo > -0.15 && lo <= 0.35) lo = Math.min(lo, 0);
  if (hi < 0.15 && hi >= -0.35) hi = Math.max(hi, 0);
  const span = Math.max(hi - lo, 0.5);
  lo -= span * 0.12; hi += span * 0.12;
  const yPct = (v) => MT + ((hi - v) / Math.max(hi - lo, 1e-6)) * priceH;

  const amts = (target?.mAmt || []).map((v) => nVal(v) ?? 0);
  const maxAmt = Math.max(0.02, ...amts) * 1.08;
  const yVol = (a) => (a <= 0 ? baseY : baseY - Math.pow(Math.min(1, a / maxAmt), 0.78) * volH);

  const surgeLookup = new Uint8Array(TOTAL_SLOTS);
  const bandsSvg = (target?.segs || []).map((sg) => {
    const s = Math.max(0, Number(sg.s) || 0), e = Math.min(TOTAL_SLOTS - 1, Number(sg.e) || 0), code = sg.protect ? 2 : 1;
    for (let k = s; k <= e; k += 1) if (code > surgeLookup[k]) surgeLookup[k] = code;
    const x0 = ML + (s / TOTAL_SLOTS) * plotW, w = Math.max(2.2, ((e - s + 1) / TOTAL_SLOTS) * plotW);
    return `<rect class="dps-band${sg.protect ? ' is-up' : ''}" x="${x0.toFixed(1)}" y="${MT}" width="${w.toFixed(1)}" height="${plotH}"/>`;
  }).join('');

  let gridSvg = '';
  [0, 0.33, 0.67, 1].forEach((f) => {
    const v = hi - (hi - lo) * f, y = (MT + priceH * f).toFixed(1);
    gridSvg += `<line class="dps-grid-line" x1="${ML}" y1="${y}" x2="${ML + plotW}" y2="${y}"/>`
      + `<text class="dps-ax-lbl" x="${ML + plotW + 4}" y="${(Number(y) + 3).toFixed(1)}">${esc(`${v > 0.005 ? '+' : ''}${v.toFixed(2)}%`)}</text>`;
  });
  if (lo <= 0 && hi >= 0) {
    const y0 = yPct(0).toFixed(1);
    gridSvg += `<line class="dps-zero-line" x1="${ML}" y1="${y0}" x2="${ML + plotW}" y2="${y0}"/>`;
  }
  const midX = (ML + (MIDDAY_SLOT / TOTAL_SLOTS) * plotW).toFixed(1);
  gridSvg += `<line class="dps-mid-line" x1="${midX}" y1="${MT}" x2="${midX}" y2="${baseY}"/>`;

  const lineOf = (arr) => {
    let d = '', open = false;
    for (let k = 0; k < Math.min(arr.length, TOTAL_SLOTS); k += 1) {
      const v = nVal(arr[k]);
      if (v === null) { open = false; continue; }
      d += `${open ? 'L' : 'M'}${xAt(k).toFixed(1)},${yPct(v).toFixed(1)}`; open = true;
    }
    return d;
  };
  const refPath = !target?.isBasket ? lineOf(target?.refPct || []) : '';
  const mainPath = lineOf(target?.mPct || []);

  const barW = Math.max(1.1, (plotW / TOTAL_SLOTS) * 0.72);
  let vNorm = '', vWarn = '', vUp = '';
  for (let k = 0; k < Math.min(amts.length, TOTAL_SLOTS); k += 1) {
    const a = amts[k]; if (a <= 0) continue;
    const y = yVol(a), h = Math.max(1.1, baseY - y), x = (xAt(k) - barW / 2).toFixed(1);
    const seg = `M${x},${y.toFixed(1)}h${barW.toFixed(1)}v${h.toFixed(1)}h-${barW.toFixed(1)}Z`;
    if (surgeLookup[k] === 2) vUp += seg;
    else if (surgeLookup[k] === 1) vWarn += seg;
    else vNorm += seg;
  }

  const xLabels = [[0, 'start', '09:30'], [0.25, 'middle', '10:30'], [0.5, 'middle', '11:30 / 13:00'], [0.75, 'middle', '14:00'], [1, 'end', '15:00']]
    .map(([f, anc, txt]) => `<text class="dps-ax-lbl" x="${(ML + plotW * f).toFixed(1)}" y="${H - 4}" text-anchor="${anc}">${txt}</text>`).join('');

  const svg = `<svg class="dps-stage-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(target?.title || '宽基ETF')}分时走势与放量时段">`
    + `${bandsSvg}${gridSvg}`
    + (vNorm ? `<path class="dps-vbar" d="${vNorm}"/>` : '')
    + (vWarn ? `<path class="dps-vbar is-warn" d="${vWarn}"/>` : '')
    + (vUp ? `<path class="dps-vbar is-up" d="${vUp}"/>` : '')
    + (refPath ? `<path class="dps-ref-line" d="${refPath}"/>` : '')
    + (mainPath ? `<path class="dps-main-line" d="${mainPath}"/>` : '')
    + `<line class="dps-cross-v" x1="0" y1="${MT}" x2="0" y2="${baseY}" hidden/>`
    + '<circle class="dps-cross-dot" cx="0" cy="0" r="3.1" hidden/>'
    + `${xLabels}</svg>`;

  return { svg, geo: { W, H, ML, MR, MT, MB, plotW, plotH, xAt, yPct, times: Array.isArray(times) ? times : [] } };
}
