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
  if (vals.length < 2) return { amv: '', ma10: '' };
  const all = vals.concat(mas), mn = Math.min(...all), rg = (Math.max(...all) - mn) || 1;
  const path = (arr) => arr.map((v, i) => `${i ? 'L' : 'M'}${((i / (vals.length - 1)) * 100).toFixed(1)},${(22 - ((v - mn) / rg) * 20).toFixed(1)}`).join(' ');
  return { amv: path(vals), ma10: path(mas) };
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

export function buildDetailChart(seriesDoc, klineDoc) {
  const sr = seriesDoc && !seriesDoc.error && !seriesDoc.__error ? seriesDoc : null;
  const dates = Array.isArray(sr?.dates) ? sr.dates : [];
  const amv = dates.map((_, i) => (isFin(sr.amv?.[i]) ? Number(sr.amv[i]) / 10 : null));
  const ma = dates.map((_, i) => (isFin(sr.ma?.[i]) ? Number(sr.ma[i]) / 10 : null));
  const validAmv = amv.filter((v) => v != null);
  if (!dates.length || validAmv.length < 2) return { ok: false, svgHtml: '', n: 0, dates: [], amv: [], ma: [], close: [], plotL: 48, plotW: 462 };

  const kBars = Array.isArray(klineDoc?.bars) ? klineDoc.bars : [];
  const kMap = new Map();
  kBars.forEach((b) => {
    const d8 = normD8(b?.t ?? b?.date);
    const c = isFin(b?.c) ? Number(b.c) : (isFin(b?.close) ? Number(b.close) : null);
    if (d8 && c != null) kMap.set(d8, c);
  });
  const close = dates.map((d) => (kMap.has(normD8(d)) ? kMap.get(normD8(d)) : null));
  const validClose = close.filter((v) => v != null);

  const W = 560, H = 190, ML = 48, MR = 50, MT = 14, MB = 22;
  const plotW = W - ML - MR, plotH = H - MT - MB, n = dates.length;
  const allAmv = validAmv.concat(ma.filter((v) => v != null));
  let aLo = Math.min(...allAmv), aHi = Math.max(...allAmv);
  const aPad = (aHi - aLo) * 0.10 || 1;
  aLo -= aPad; aHi += aPad;

  let cLo = 0, cHi = 1;
  if (validClose.length >= 2) {
    cLo = Math.min(...validClose); cHi = Math.max(...validClose);
    const cPad = (cHi - cLo) * 0.10 || 1;
    cLo -= cPad; cHi += cPad;
  }

  const X = (i) => ML + (n <= 1 ? plotW / 2 : (i / (n - 1)) * plotW);
  const YA = (v) => MT + plotH * (1 - (v - aLo) / ((aHi - aLo) || 1));
  const YC = (v) => MT + plotH * (1 - (v - cLo) / ((cHi - cLo) || 1));

  const grid = [0, 0.5, 1].map((f) => {
    const y = MT + plotH * f, av = aHi - (aHi - aLo) * f;
    const rTxt = validClose.length >= 2 ? `<text class="iamv-ytx iamv-ytx-r" x="${W - MR + 5}" y="${(y + 3).toFixed(1)}" text-anchor="start">${num(cHi - (cHi - cLo) * f, 0)}</text>` : '';
    return `<line class="iamv-grid" x1="${ML}" y1="${y.toFixed(1)}" x2="${W - MR}" y2="${y.toFixed(1)}"/>`
      + `<text class="iamv-ytx" x="${ML - 5}" y="${(y + 3).toFixed(1)}" text-anchor="end">${num(av, 0)}亿</text>${rTxt}`;
  }).join('');

  const barW = Math.max(1.5, Math.min(6, (plotW / Math.max(1, n)) * 0.62));
  const baseY = MT + plotH;
  const bars = amv.map((v, i) => {
    if (v == null) return '';
    const m = ma[i], cls = (m != null && v < m) ? 'iamv-bar-dn' : 'iamv-bar-up';
    const y = YA(v), h = Math.max(1, baseY - y);
    return `<rect class="${cls}" x="${(X(i) - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="1"/>`;
  }).join('');

  const pAmv = linePath(amv, X, YA);
  const pMa = linePath(ma, X, YA);
  const pClose = validClose.length >= 2 ? linePath(close, X, YC) : '';
  const xLabels = [0, Math.floor((n - 1) / 2), n - 1]
    .filter((v, idx, arr) => arr.indexOf(v) === idx)
    .map((idx, pos, arr) => {
      const anchor = pos === 0 ? 'start' : (pos === arr.length - 1 ? 'end' : 'middle');
      return `<text class="iamv-xtx" x="${X(idx).toFixed(1)}" y="${H - 5}" text-anchor="${anchor}">${esc(String(dates[idx] || '').slice(5))}</text>`;
    }).join('');

  const svgHtml = `<svg class="iamv-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="近60日AMV与MA10趋势图">`
    + `${grid}${bars}`
    + (pMa ? `<path class="iamv-ln-ma" d="${pMa}"/>` : '')
    + (pAmv ? `<path class="iamv-ln-amv" d="${pAmv}"/>` : '')
    + (pClose ? `<path class="iamv-ln-close" d="${pClose}"/>` : '')
    + `${xLabels}<g class="iamv-cross" hidden><line class="iamv-cross-v" x1="0" y1="${MT}" x2="0" y2="${baseY}"/></g></svg>`;

  return { ok: true, n, dates, amv, ma, close, plotL: ML, plotW, viewW: W, svgHtml };
}
