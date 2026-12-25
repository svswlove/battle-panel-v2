/** intraday 卡 · 宽基指数 AMV 迁移视图 · 纯计算与 SVG 图表层（无 DOM / 无 fetch / 零裸色）。 */
import { num, esc } from './format.js';

export const AMV_PERIODS = [1, 3, 5, 10, 20];
export const AMV_DEFAULT_WIN = 3;
export const DP_POOL_MAP = {
  ALL: 'all_a',
  '880008.SH': 'all_a',
  '000300.SH': '000300.SH',
  '000016.SH': '000016.SH',
  '000905.SH': '000905.SH',
  '000852.SH': '000852.SH',
  '000688.SH': '000688.SH',
  '399006.SZ': '399006.SZ',
};

export const klineCodeOf = (code) => (code === 'ALL' ? '880008.SH' : code);
export const dpIdOf = (code) => DP_POOL_MAP[code] || null;
const isFin = (v) => v != null && v !== '' && isFinite(Number(v));
const normD8 = (s) => String(s || '').replace(/\D/g, '').slice(0, 8);
const round2 = (v) => Math.round(v * 100) / 100;

function sparkFromWeight(weightMat, totalArr, j, dayB, span = 30) {
  if (!Array.isArray(weightMat) || !Array.isArray(totalArr) || j < 0 || dayB < 0) return { amv: '', ma10: '' };
  const lo = Math.max(0, dayB - span + 1);
  const vals = [], mas = [];
  let last = null;
  for (let d = lo; d <= dayB; d += 1) {
    const w = weightMat[d]?.[j], tot = totalArr[d];
    const v = (isFin(w) && isFin(tot)) ? (Number(w) / 1e6) * Number(tot) : last;
    if (v == null) continue;
    last = v; vals.push(v);
    const a = Math.max(0, vals.length - 10);
    let s = 0;
    for (let k = a; k < vals.length; k += 1) s += vals[k];
    mas.push(s / (vals.length - a));
  }
  if (vals.length < 2) return { amv: '', ma10: '', isBull: null };
  const all = vals.concat(mas), mn = Math.min(...all), rg = (Math.max(...all) - mn) || 1;
  const path = (arr) => arr.map((v, i) => `${i ? 'L' : 'M'}${((i / (vals.length - 1)) * 100).toFixed(1)},${(22 - ((v - mn) / rg) * 20).toFixed(1)}`).join(' ');
  return { amv: path(vals), ma10: path(mas), isBull: vals[vals.length - 1] >= mas[mas.length - 1] };
}

export function buildIndexRows(catalog, rankRecent, boardFlow, winN) {
  const rr = rankRecent && typeof rankRecent === 'object' ? rankRecent : {};
  const dates = Array.isArray(rr.dates) ? rr.dates : [];
  const rrCodes = Array.isArray(rr.codes) ? rr.codes : [];
  const rrNames = Array.isArray(rr.names) ? rr.names : [];
  const weight = Array.isArray(rr.weight) ? rr.weight : [];
  const total = Array.isArray(rr.total) ? rr.total : [];
  const dayB = dates.length - 1;
  const win = Math.max(1, Number(winN) || AMV_DEFAULT_WIN);
  const dayA = Math.max(0, dayB - win);
  const idxByCode = new Map(rrCodes.map((c, i) => [c, i]));
  const catList = (Array.isArray(catalog?.index) && catalog.index.length)
    ? catalog.index
    : rrCodes.map((code, i) => ({ code, name: rrNames[i] || code, exclude: false }));

  const apMap = boardFlow?.amv_pct || {};
  const rpMap = boardFlow?.real_pct || {};
  const dvMap = boardFlow?.diverge || {};
  const fmMap = boardFlow?.flow_main || {};
  const blMap = boardFlow?.bull || {};
  const out = [];

  for (const meta of catList) {
    if (!meta || meta.exclude || !meta.code) continue;
    const code = String(meta.code);
    const j = idxByCode.has(code) ? idxByCode.get(code) : -1;
    const wCur = (j >= 0 && dayB >= 0 && isFin(weight[dayB]?.[j])) ? Number(weight[dayB][j]) : null;
    const wBase = (j >= 0 && dayA >= 0 && isFin(weight[dayA]?.[j])) ? Number(weight[dayA][j]) : null;
    const weightPct = wCur == null ? null : wCur / 1e4;
    const dwPp = (wCur != null && wBase != null) ? (wCur - wBase) / 1e4 : null;
    const amvPct = isFin(apMap[code]) ? Number(apMap[code]) : null;
    const realPct = isFin(rpMap[code]) ? Number(rpMap[code]) : null;
    const diverge = isFin(dvMap[code]) ? Number(dvMap[code]) : ((amvPct != null && realPct != null) ? round2(amvPct - realPct) : null);
    const flowMain = isFin(fmMap[code]) ? Number(fmMap[code]) : null;
    const bull = blMap[code] != null ? blMap[code] : null;
    out.push({
      code,
      klineCode: klineCodeOf(code),
      name: meta.name || rrNames[j] || code,
      weightPct,
      dwPp,
      amvPct,
      realPct,
      diverge,
      flowMain,
      bull,
      dpId: dpIdOf(code),
      fallbackSpark: sparkFromWeight(weight, total, j, dayB, 30),
    });
  }
  return out;
}

export function sortIndexRows(rows, sortKey = 'dw', sortDir = -1) {
  const arr = Array.isArray(rows) ? rows.slice() : [];
  const dir = sortDir === 1 ? 1 : -1;
  const fieldMap = { weight: 'weightPct', dw: 'dwPp', amv_pct: 'amvPct', real_pct: 'realPct', diverge: 'diverge' };
  arr.sort((a, b) => {
    if ((a.code === 'ALL') !== (b.code === 'ALL')) return a.code === 'ALL' ? -1 : 1;
    if (sortKey === 'name') return dir * String(a.name || '').localeCompare(String(b.name || ''), 'zh');
    const fk = fieldMap[sortKey] || 'dwPp';
    const va = isFin(a[fk]) ? Number(a[fk]) : null;
    const vb = isFin(b[fk]) ? Number(b[fk]) : null;
    if (va == null && vb == null) return 0;
    if (va == null) return 1;
    if (vb == null) return -1;
    return (va - vb) * dir;
  });
  return arr;
}

export function formatRegimeBadge(summaryDoc) {
  const state = String(summaryDoc?.regime?.state || '').trim();
  const capPct = isFin(summaryDoc?.position_cap?.final_pct) ? Math.round(Number(summaryDoc.position_cap.final_pct)) : null;
  if (!state && capPct == null) return { ok: false, text: '风控状态待加载', cls: '' };
  const label = state === '多' ? '大盘多头' : (state === '空' ? '大盘空头' : (state ? `大盘${state}` : '大盘风控'));
  const cls = state === '多' ? 'is-bull' : (state === '空' ? 'is-bear' : 'is-trans');
  const text = capPct != null ? `${label} · 仓位上限 ${capPct}%` : label;
  return { ok: true, text, cls };
}

function linePath(vals, X, Y) {
  let d = '', pen = false;
  for (let i = 0; i < vals.length; i += 1) {
    const v = vals[i];
    if (v == null || !isFinite(v)) { pen = false; continue; }
    d += `${pen ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)} `;
    pen = true;
  }
  return d.trim();
}

export function applyLiveOverlay(rows, rankRecent, boardFlow, winN, amvLive, quotes, klineMap, opts = {}) {
  const arr = Array.isArray(rows) ? rows : [];
  const rr = rankRecent && typeof rankRecent === 'object' ? rankRecent : {};
  const dates = Array.isArray(rr.dates) ? rr.dates : [];
  const rrCodes = Array.isArray(rr.codes) ? rr.codes : [];
  const weight = Array.isArray(rr.weight) ? rr.weight : [];
  const total = Array.isArray(rr.total) ? rr.total : [];
  const dayB = dates.length - 1, win = Math.max(1, Number(winN) || AMV_DEFAULT_WIN);
  const dbLastD8 = dayB >= 0 ? normD8(dates[dayB]) : '';
  const liveD8 = normD8(amvLive?.trade_date || amvLive?.asof);
  const inReplay = opts.isReplay != null ? !!opts.isReplay : (typeof window !== 'undefined' && !!window.__v2SimShell?.isReplay?.());
  const isLive = opts.forceLive != null ? !!opts.forceLive : Boolean(!inReplay && liveD8 && dbLastD8 && liveD8 > dbLastD8);
  if (!isLive || !amvLive) return { rows: arr, liveMode: false, asof: dates[dayB] || '' };

  const liveAllAmv = isFin(amvLive?.all?.amv) ? Number(amvLive.all.amv) : null;
  const liveIdxMap = new Map();
  if (amvLive?.all && isFin(amvLive.all.amv_pct)) liveIdxMap.set('ALL', { amv: liveAllAmv, amv_pct: Number(amvLive.all.amv_pct) });
  (Array.isArray(amvLive?.indices) ? amvLive.indices : []).forEach((it) => {
    const c = it?.code ? String(it.code).trim().toUpperCase() : '';
    if (c) liveIdxMap.set(c, { amv: isFin(it.amv) ? Number(it.amv) : null, amv_pct: isFin(it.amv_pct) ? Number(it.amv_pct) : null });
  });
  const quotePctMap = new Map();
  (Array.isArray(quotes) ? quotes : []).forEach((q) => {
    const c = q?.code ? String(q.code).trim().toUpperCase() : '';
    const v = isFin(q?.change_pct) ? Number(q.change_pct) : (isFin(q?.pct) ? Number(q.pct) : null);
    if (c && v != null) { quotePctMap.set(c, v); if (c === '880008.SH') quotePctMap.set('ALL', v); }
  });
  if (boardFlow?.real_pct_live && boardFlow?.real_pct) {
    Object.entries(boardFlow.real_pct).forEach(([c, v]) => { if (isFin(v) && !quotePctMap.has(c)) quotePctMap.set(c, Number(v)); });
  }
  const idxByCode = new Map(rrCodes.map((c, i) => [c, i]));
  const baseIdx = Math.max(0, dayB - (win - 1));
  const baseD8 = dates[baseIdx] ? normD8(dates[baseIdx]) : '';
  const overlaid = arr.map((r) => {
    const j = idxByCode.has(r.code) ? idxByCode.get(r.code) : -1;
    const lr = liveIdxMap.get(r.code) || null;
    let weightPct = r.weightPct, dwPp = r.dwPp, amvPct = r.amvPct, realPct = r.realPct;
    if (r.code === 'ALL') { weightPct = 100; dwPp = 0; }
    else if (lr?.amv != null && lr.amv > 0 && liveAllAmv != null && liveAllAmv > 0) {
      weightPct = (lr.amv / liveAllAmv) * 100;
      if (j >= 0 && isFin(weight[baseIdx]?.[j])) dwPp = weightPct - Number(weight[baseIdx][j]) / 1e4;
    }
    if (lr?.amv_pct != null) {
      if (win === 1) amvPct = round2(lr.amv_pct);
      else if (j >= 0 && isFin(weight[dayB]?.[j]) && isFin(total[dayB]) && isFin(weight[baseIdx]?.[j]) && isFin(total[baseIdx])) {
        const aCur = (Number(weight[dayB][j]) / 1e6) * Number(total[dayB]);
        const aBase = (Number(weight[baseIdx][j]) / 1e6) * Number(total[baseIdx]);
        if (aCur > 0 && aBase > 0) amvPct = round2(((aCur / aBase) * (1 + lr.amv_pct / 100) - 1) * 100);
      }
    }
    const q1 = quotePctMap.has(r.code) ? quotePctMap.get(r.code) : (quotePctMap.has(r.klineCode) ? quotePctMap.get(r.klineCode) : null);
    if (q1 != null) {
      if (win === 1) realPct = round2(q1);
      else {
        const kb = klineMap?.get?.(r.klineCode);
        const cBase = kb && baseD8 ? kb.get(baseD8) : null;
        const cPrev = kb && dbLastD8 ? kb.get(dbLastD8) : null;
        if (cBase > 0 && cPrev > 0) realPct = round2(((cPrev * (1 + q1 / 100)) / cBase - 1) * 100);
        else if (isFin(r.realPct)) realPct = round2(((1 + Number(r.realPct) / 100) * (1 + q1 / 100) - 1) * 100);
      }
    }
    const diverge = (amvPct != null && realPct != null) ? round2(amvPct - realPct) : r.diverge;
    return { ...r, weightPct, dwPp, amvPct, realPct, diverge };
  });
  return { rows: overlaid, liveMode: true, asof: String(amvLive.asof || liveD8) };
}

function ribbonPaths(amv, ma, X, Y) {
  const n = Math.min(amv.length, ma.length), valid = (k) => amv[k] != null && ma[k] != null && isFinite(amv[k]) && isFinite(ma[k]);
  const cross = (k0, k1) => {
    const d0 = amv[k0] - ma[k0], t = d0 / ((d0 - (amv[k1] - ma[k1])) || 1e-9);
    return [X(k0) + (X(k1) - X(k0)) * t, Y(amv[k0] + (amv[k1] - amv[k0]) * t)];
  };
  let up = '', dn = '';
  for (let i = 0; i < n;) {
    if (!valid(i)) { i += 1; continue; }
    const tag = amv[i] >= ma[i] ? 1 : -1;
    let j = i;
    while (j + 1 < n && valid(j + 1) && (amv[j + 1] >= ma[j + 1] ? 1 : -1) === tag) j += 1;
    const A = [], B = [];
    if (i > 0 && valid(i - 1)) { const p = cross(i - 1, i); A.push(p); B.push(p); }
    for (let k = i; k <= j; k += 1) { A.push([X(k), Y(amv[k])]); B.push([X(k), Y(ma[k])]); }
    if (j + 1 < n && valid(j + 1)) { const p = cross(j, j + 1); A.push(p); B.push(p); }
    if (A.length >= 2) {
      const seg = `M${A.map((q) => `${q[0].toFixed(1)},${q[1].toFixed(1)}`).join('L')}L${B.slice().reverse().map((q) => `${q[0].toFixed(1)},${q[1].toFixed(1)}`).join('L')}Z`;
      if (tag > 0) up += seg; else dn += seg;
    }
    i = j + 1;
  }
  return { up, dn };
}

function areaBelow(vals, X, Y, baseY) {
  const segs = [];
  let run = [];
  for (let i = 0; i < vals.length; i += 1) {
    const v = vals[i];
    if (v == null || !isFinite(v)) { if (run.length >= 2) segs.push(run); run = []; continue; }
    run.push([X(i), Y(v)]);
  }
  if (run.length >= 2) segs.push(run);
  return segs.map((pts) => `M${pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join('L')}L${pts[pts.length - 1][0].toFixed(1)},${baseY.toFixed(1)}L${pts[0][0].toFixed(1)},${baseY.toFixed(1)}Z`).join(' ');
}

export function buildDetailChart(seriesDoc, klineDoc) {
  const sr = seriesDoc && !seriesDoc.error && !seriesDoc.__error ? seriesDoc : null;
  const dates = Array.isArray(sr?.dates) ? sr.dates : [];
  const amv = dates.map((_, i) => (isFin(sr.amv?.[i]) ? Number(sr.amv[i]) / 10 : null));
  const ma = dates.map((_, i) => (isFin(sr.ma?.[i]) ? Number(sr.ma[i]) / 10 : null));
  const validAmv = amv.filter((v) => v != null);
  if (!dates.length || validAmv.length < 2) return { ok: false, svgHtml: '', n: 0, dates: [], amv: [], ma: [], close: [], plotL: 48, plotW: 498 };

  const kBars = Array.isArray(klineDoc?.bars) ? klineDoc.bars : [];
  const kMap = new Map();
  kBars.forEach((b) => {
    const d8 = normD8(b?.t ?? b?.date);
    const c = isFin(b?.c) ? Number(b.c) : (isFin(b?.close) ? Number(b.close) : null);
    if (d8 && c != null) kMap.set(d8, c);
  });
  const close = dates.map((d) => (kMap.has(normD8(d)) ? kMap.get(normD8(d)) : null));
  const validClose = close.filter((v) => v != null);

  const W = 560, H = 232, ML = 48, MR = 14, MT = 18, topH = 108, botT = 146, botH = 60, plotW = W - ML - MR, n = dates.length;
  const allAmv = validAmv.concat(ma.filter((v) => v != null));
  let aLo = Math.min(...allAmv), aHi = Math.max(...allAmv);
  const aPad = (aHi - aLo) * 0.12 || 1;
  aLo -= aPad; aHi += aPad;

  let cLo = 0, cHi = 1;
  if (validClose.length >= 2) {
    cLo = Math.min(...validClose); cHi = Math.max(...validClose);
    const cPad = (cHi - cLo) * 0.14 || 1;
    cLo -= cPad; cHi += cPad;
  }

  const X = (i) => ML + (n <= 1 ? plotW / 2 : (i / (n - 1)) * plotW);
  const YA = (v) => MT + topH * (1 - (v - aLo) / ((aHi - aLo) || 1));
  const YC = (v) => botT + botH * (1 - (v - cLo) / ((cHi - cLo) || 1));

  const topGrid = [0, 0.5, 1].map((f) => {
    const y = MT + topH * f, av = aHi - (aHi - aLo) * f;
    return `<line class="iamv-grid" x1="${ML}" y1="${y.toFixed(1)}" x2="${W - MR}" y2="${y.toFixed(1)}"/>`
      + `<text class="iamv-ytx" x="${ML - 5}" y="${(y + 3).toFixed(1)}" text-anchor="end">${num(av, 0)}亿</text>`;
  }).join('');
  const rib = ribbonPaths(amv, ma, X, YA);
  const pAmv = linePath(amv, X, YA), pMa = linePath(ma, X, YA);
  let lastIdx = -1;
  for (let i = n - 1; i >= 0; i -= 1) if (amv[i] != null) { lastIdx = i; break; }
  const lastV = lastIdx >= 0 ? amv[lastIdx] : null, lastM = lastIdx >= 0 ? ma[lastIdx] : null;
  const isBull = lastV != null && lastM != null ? lastV >= lastM : true;
  const bias = (lastV != null && lastM != null && lastM > 0) ? (lastV / lastM - 1) * 100 : null;
  const biasSvg = bias == null ? '' : `<text class="iamv-panel-lbl ${bias >= 0 ? 'iamv-bias-up' : 'iamv-bias-dn'}" x="${W - MR}" y="${MT - 5}" text-anchor="end">${bias >= 0 ? '高于 MA10 +' : '低于 MA10 '}${bias.toFixed(1)}%</text>`;
  const endDot = lastIdx >= 0 ? `<circle class="iamv-end-dot ${isBull ? 'is-bull' : 'is-bear'}" cx="${X(lastIdx).toFixed(1)}" cy="${YA(lastV).toFixed(1)}" r="2.8"/>` : '';

  const botGrid = validClose.length >= 2 ? [0, 1].map((f) => {
    const y = botT + botH * f, cv = cHi - (cHi - cLo) * f;
    return `<line class="iamv-grid" x1="${ML}" y1="${y.toFixed(1)}" x2="${W - MR}" y2="${y.toFixed(1)}"/>`
      + `<text class="iamv-ytx" x="${ML - 5}" y="${(y + 3).toFixed(1)}" text-anchor="end">${num(cv, 0)}</text>`;
  }).join('') : '';
  const pClose = validClose.length >= 2 ? linePath(close, X, YC) : '';
  const cArea = validClose.length >= 2 ? areaBelow(close, X, YC, botT + botH) : '';
  const botSvg = validClose.length >= 2
    ? `<line class="iamv-div-line" x1="${ML}" y1="${(botT - 10).toFixed(1)}" x2="${W - MR}" y2="${(botT - 10).toFixed(1)}"/>`
      + `<text class="iamv-panel-lbl" x="${ML}" y="${(botT - 3).toFixed(1)}">指数收盘价</text>${botGrid}`
      + (cArea ? `<defs><linearGradient id="iamv-cl-grad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--chart-1)" stop-opacity="0.18"/><stop offset="100%" stop-color="var(--chart-1)" stop-opacity="0.01"/></linearGradient></defs><path class="iamv-cl-area" d="${cArea}" fill="url(#iamv-cl-grad)"/>` : '')
      + `<path class="iamv-ln-close" d="${pClose}"/>`
    : '';

  const xLabels = [0, Math.floor((n - 1) / 2), n - 1]
    .filter((v, idx, arr) => arr.indexOf(v) === idx)
    .map((idx, pos, arr) => {
      const anchor = pos === 0 ? 'start' : (pos === arr.length - 1 ? 'end' : 'middle');
      return `<text class="iamv-xtx" x="${X(idx).toFixed(1)}" y="${H - 5}" text-anchor="${anchor}">${esc(String(dates[idx] || '').slice(5))}</text>`;
    }).join('');

  const svgHtml = `<svg class="iamv-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="近60日AMV多空丝带与指数收盘价双联图">`
    + `<text class="iamv-panel-lbl" x="${ML}" y="${MT - 5}">AMV 活跃市值 / MA10</text>${biasSvg}${topGrid}`
    + (rib.up ? `<path class="iamv-band-up" d="${rib.up}"/>` : '')
    + (rib.dn ? `<path class="iamv-band-dn" d="${rib.dn}"/>` : '')
    + (pMa ? `<path class="iamv-ln-ma" d="${pMa}"/>` : '')
    + (pAmv ? `<path class="iamv-ln-amv ${isBull ? 'is-bull' : 'is-bear'}" d="${pAmv}"/>` : '')
    + `${endDot}${botSvg}${xLabels}<g class="iamv-cross" hidden><line class="iamv-cross-v" x1="0" y1="${MT}" x2="0" y2="${botT + botH}"/></g></svg>`;

  return { ok: true, n, dates, amv, ma, close, plotL: ML, plotW, viewW: W, svgHtml };
}
