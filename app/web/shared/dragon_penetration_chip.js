// 多指数龙队穿透率 · 单图时空筹码共振舱（含雾面穿透率山体蒙版 & 单向红绿底图量柱）
import { esc, num, fmtNum, pct, clsSign } from './format.js';

export const CHIP_SVG = { W: 960, H: 300, PAD_L: 52, PLOT_W: 624, SEP_X: 690, WALL_X: 704, WALL_W: 240, PAD_T: 22, PAD_B: 22, LEFT_MAX_X: 684 };
const NICE_STEPS = [5, 10, 20, 25, 50, 100, 150, 200, 250, 500];
const SRC_LABELS = { dual_official: '沪深双官档', official_sse: '上交所官档', official_szse: '深交所官档', sse_plus_sz_mv_ratio: '沪官+深估', quarterly_anchor: '季报锚点' };
const sCls = (v) => clsSign(v, 'dp-up', 'dp-down');
const fYi = (v, d = 1) => { const n = num(v); return n === null ? '—' : `${n.toFixed(d)}亿`; };
const fSignedYi = (v, d = 2) => { const n = num(v); return n === null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(d)}亿`; };
const fPctPlain = (v, d = 2) => { const n = num(v); return n === null ? '—' : `${n.toFixed(d)}%`; };
const fmtShortDt = (d) => String(d || '').slice(2, 10).replace(/-/g, '/');

export function formatSrcTag(pt, isCarryAnchor = false) {
  if (!pt) return '官档';
  if (isCarryAnchor) return `季报锚 ${fmtShortDt(pt.d)}`;
  if (pt.anchor) return '季报锚点';
  const raw = String(pt.src || '').trim().split(/\s+/)[0];
  return SRC_LABELS[raw] || (raw && !/^[a-z0-9_]+$/i.test(raw) ? raw : '官档');
}

function findPrevOnOrBefore(sorted, dateStr) {
  if (!sorted?.length || !dateStr) return null;
  let lo = 0, hi = sorted.length - 1, ans = -1;
  while (lo <= hi) { const mid = (lo + hi) >> 1; if (String(sorted[mid].d || '') <= dateStr) { ans = mid; lo = mid + 1; } else hi = mid - 1; }
  return ans >= 0 ? sorted[ans] : null;
}

function buildLinePath(vals, xAt, yAt) {
  let d = '', open = false;
  for (let i = 0; i < vals.length; i += 1) {
    const v = vals[i];
    if (v === null || !Number.isFinite(v)) { open = false; continue; }
    d += `${open ? ' L ' : 'M '}${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`; open = true;
  }
  return d;
}

function buildAreaPath(vals, xAt, yAt, baseY) {
  let d = '', seg = [];
  const flush = () => {
    if (!seg.length) return;
    d += `M ${seg[0][0]},${seg[0][1]}`;
    for (let k = 1; k < seg.length; k += 1) d += ` L ${seg[k][0]},${seg[k][1]}`;
    d += ` L ${seg[seg.length - 1][0]},${baseY.toFixed(1)} L ${seg[0][0]},${baseY.toFixed(1)} Z `; seg = [];
  };
  for (let i = 0; i < vals.length; i += 1) {
    const v = vals[i];
    if (v === null || !Number.isFinite(v)) { flush(); continue; }
    seg.push([xAt(i).toFixed(1), yAt(v).toFixed(1)]);
  }
  flush(); return d.trim();
}

export function deriveDailyFlows(pts, prevBeforeWindowPt = null) {
  const out = [];
  let prev = prevBeforeWindowPt || null;
  for (let i = 0; i < pts.length; i += 1) {
    const pt = pts[i];
    if (!pt) { out.push(null); continue; }
    if (pt.anchor) { out.push(null); prev = pt; continue; }
    const exact = num(pt.flow);
    if (exact !== null) out.push(Math.abs(exact) < 0.01 ? 0 : Number(exact.toFixed(2)));
    else if (!prev || prev.anchor) out.push(null);
    else {
      const aum = num(pt.aum), pAum = num(prev.aum), idx = num(pt.idx), pIdx = num(prev.idx);
      const raw = (aum !== null && pAum !== null && idx !== null && pIdx !== null && pIdx > 0) ? (aum - pAum * (idx / pIdx)) : null;
      out.push(raw === null ? null : (Math.abs(raw) < 0.01 ? 0 : Number(raw.toFixed(2))));
    }
    prev = pt;
  }
  return out;
}

export function buildFlowBarsSvg({ flows, xAt, plotW, barTop, barH, compact = false }) {
  if (!Array.isArray(flows) || !flows.length || barH <= 2) return '';
  const posVals = [];
  let maxAbs = 0;
  for (let i = 0; i < flows.length; i += 1) {
    const f = flows[i];
    if (f === null || Math.abs(f) < 0.01) continue;
    const af = Math.abs(f);
    if (af > maxAbs) maxAbs = af;
    if (f > 0) posVals.push(f);
  }
  if (maxAbs <= 0) return '';
  const baseY = barTop + barH;
  const posMean = posVals.length ? posVals.reduce((a, b) => a + b, 0) / posVals.length : Infinity;
  const barW = Math.max(1.2, Math.min(compact ? 4.2 : 6.4, (plotW / Math.max(flows.length, 1)) * 0.66));
  let svg = '';
  for (let li = 0; li < flows.length; li += 1) {
    const f = flows[li];
    if (f === null || Math.abs(f) < 0.01) continue;
    const isUp = f > 0, isSurge = isUp && posVals.length >= 2 && f > posMean * 2.0;
    const h = Math.max(1.4, (Math.abs(f) / maxAbs) * barH);
    const x = (xAt(li) - barW / 2).toFixed(1), y = (baseY - h).toFixed(1);
    const cls = `dp-flow-bar ${isUp ? 'dp-flow-up' : 'dp-flow-dn'}${compact ? ' is-compact' : ''}${isSurge ? ' is-surge' : ''}`;
    const fo = compact ? (isSurge ? '0.82' : '0.38') : (isSurge ? '0.70' : '0.34');
    svg += `<rect class="${cls}" data-dp-li="${li}" x="${x}" y="${y}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="0.8" fill-opacity="${fo}"/>`;
  }
  return svg;
}

function pickNiceStep(minIdx, maxIdx) {
  let bestIn = null, bestInDiff = Infinity, bestAny = NICE_STEPS[0], bestAnyDiff = Infinity;
  for (const s of NICE_STEPS) {
    const lo = Math.floor(minIdx / s) * s, hi = Math.floor(maxIdx / s) * s;
    const cnt = Math.floor((hi - lo) / s) + 1, diff = Math.abs(cnt - 12);
    if (cnt >= 8 && cnt <= 16 && diff < bestInDiff) { bestIn = s; bestInDiff = diff; }
    if (diff < bestAnyDiff) { bestAny = s; bestAnyDiff = diff; }
  }
  return bestIn !== null ? bestIn : bestAny;
}

export function computeChipModel(pts, flows, plotW = CHIP_SVG.PLOT_W) {
  let Q = 0, M = 0, C = null, lastValidC = null, maxQ = 0, maxMv = 0, lastZeroLi = -1;
  let firstIdx = null, lastIdx = null, lastPt = null, lastLi = -1, netFlowSum = 0;
  const costs = new Array(pts.length).fill(null), mvs = new Array(pts.length).fill(0);
  const validFlows = [], posEntries = [], idxVals = [];
  for (let li = 0; li < pts.length; li += 1) {
    const pt = pts[li], idx = pt ? num(pt.idx) : null, f = flows[li];
    if (idx !== null && idx > 0) { if (firstIdx === null) firstIdx = idx; lastIdx = idx; lastPt = pt; lastLi = li; idxVals.push(idx); }
    if (idx !== null && idx > 0 && f !== null) {
      netFlowSum += f; validFlows.push(f);
      if (f > 0) { posEntries.push({ li, idx, flow: f }); Q += f / idx; M += f; C = Q > 0 ? M / Q : C; if (Q > maxQ) maxQ = Q; }
      else {
        Q = Math.max(0, Q + f / idx);
        if (Q <= 1e-9) { Q = 0; M = 0; C = null; lastZeroLi = li; } else M = C !== null ? Q * C : 0;
      }
      if (C !== null) lastValidC = C;
      costs[li] = C;
    } else if (C !== null && idx !== null && idx > 0) costs[li] = C;
    const mv = idx !== null && idx > 0 ? Q * idx : 0;
    mvs[li] = mv; if (mv > maxMv) maxMv = mv;
  }
  if (maxQ === 0 && firstIdx !== null) {
    C = lastValidC = firstIdx;
    for (let li = 0; li < pts.length; li += 1) if (pts[li] && num(pts[li].idx) > 0) costs[li] = firstIdx;
  } else if (pts.length >= 10 && maxMv > 0) {
    const dust = maxMv * 0.02;
    for (let li = 0; li < pts.length; li += 1) if ((Q > 0 && li <= lastZeroLi) || mvs[li] < dust) costs[li] = null;
  }
  const lastCost = Q > 0 ? (C ?? lastValidC ?? firstIdx) : (maxQ === 0 ? firstIdx : null), flow5d = validFlows.length ? validFlows.slice(-5).reduce((a, b) => a + b, 0) : null;
  const retainedMv = lastIdx !== null ? Q * lastIdx : 0, pnlYi = (Q > 0 && lastIdx !== null && lastCost !== null) ? Q * (lastIdx - lastCost) : 0;
  const pnlPct = (Q > 0 && lastIdx !== null && lastCost !== null && lastCost > 0) ? ((lastIdx / lastCost) - 1) * 100 : null;
  const minIdx = idxVals.length ? Math.min(...idxVals) : 0, maxIdx = idxVals.length ? Math.max(...idxVals) : 1, step = idxVals.length ? pickNiceStep(minIdx, maxIdx) : 50;
  const loBin = Math.floor(minIdx / step) * step, hiBin = Math.floor(maxIdx / step) * step, binCount = idxVals.length ? Math.floor((hiBin - loBin) / step) + 1 : 0;
  const bins = Array.from({ length: binCount }, (_, bi) => ({ bi, lo: loBin + bi * step, hi: loBin + (bi + 1) * step, mid: loBin + (bi + 0.5) * step, addYi: 0, hitLis: [], isPeak: false, isCurrent: false, pctShare: 0 }));
  const findBin = (px) => (!bins.length || px === null || !Number.isFinite(px) ? -1 : Math.max(0, Math.min(bins.length - 1, Math.floor((Math.floor(px / step) * step - loBin) / step))));
  let totalAddYi = 0;
  for (const e of posEntries) { const bi = findBin(e.idx); if (bi >= 0) { bins[bi].addYi += e.flow; bins[bi].hitLis.push(e.li); totalAddYi += e.flow; } }
  let maxAdd = 0, peakBi = -1;
  bins.forEach((b) => { b.addYi = Number(b.addYi.toFixed(2)); b.pctShare = totalAddYi > 0 ? (b.addYi / totalAddYi) * 100 : 0; if (b.addYi > maxAdd) { maxAdd = b.addYi; peakBi = b.bi; } });
  if (peakBi >= 0) bins[peakBi].isPeak = true;
  const curBi = findBin(lastIdx); if (curBi >= 0) bins[curBi].isCurrent = true;
  const byFlowDesc = posEntries.slice().sort((a, b) => b.flow - a.flow);
  const keepCap = Math.min(18, Math.max(1, Math.ceil(posEntries.length * 0.16))), maxPos = byFlowDesc[0]?.flow || 1;
  const pxPerStep = pts.length <= 1 ? plotW : plotW / (pts.length - 1), picked = [];
  for (const cand of byFlowDesc) {
    if (picked.length >= keepCap) break;
    if (picked.some((p) => Math.abs(p.li - cand.li) * pxPerStep < 9)) continue;
    picked.push({ ...cand, r: Number((2.2 + 3.0 * Math.sqrt(Math.min(1, cand.flow / maxPos))).toFixed(2)) });
  }
  const addDots = picked.sort((a, b) => a.li - b.li);
  return { costs, lastIdx, lastPt, lastLi, lastCost, flow5d, netFlowSum: validFlows.length ? netFlowSum : null, retainedMv, pnlYi, pnlPct, devPct: pnlPct, totalAddYi, step, bins, peakBi, maxAdd, addDots, findBin };
}

export function buildChipChart({ idxId, idxObj, idxMap, masterDates, zoomStart, zoomEnd, showFlowBars = true, showPenMask = true, liveSpot = null }) {
  const { W, H, PAD_L, PLOT_W: plotW, SEP_X, WALL_X, WALL_W, PAD_T, PAD_B } = CHIP_SVG;
  const plotH = H - PAD_T - PAD_B, plotBottom = H - PAD_B;
  const dates = masterDates.slice(zoomStart, zoomEnd + 1), n = dates.length;
  const pts = dates.map((d) => idxMap?.byDate.get(d) || null);
  const prevPt = (zoomStart > 0 && idxMap) ? (idxMap.byDate.get(masterDates[zoomStart - 1]) || findPrevOnOrBefore(idxMap.sorted, masterDates[zoomStart - 1])) : null;
  const flows = deriveDailyFlows(pts, prevPt);
  const model = computeChipModel(pts, flows, plotW);
  const livePx = num(liveSpot?.price);
  const hasLiveSpot = livePx !== null && livePx > 0;
  const liveBi = hasLiveSpot ? model.findBin(livePx) : -1;
  if (liveBi >= 0 && model.bins[liveBi]) model.bins[liveBi].isLive = true;
  const idxVals = pts.map((p) => (p ? num(p.idx) : null)), penVals = pts.map((p) => (p ? num(p.p) : null));
  const priceSamples = [...idxVals, ...model.costs, ...(hasLiveSpot ? [livePx] : [])].filter((v) => v !== null && Number.isFinite(v));
  if (model.bins.length) priceSamples.push(model.bins[0].lo, model.bins[model.bins.length - 1].hi);
  const rawMin = priceSamples.length ? Math.min(...priceSamples) : 0, rawMax = priceSamples.length ? Math.max(...priceSamples) : 1;
  const span = Math.max(rawMax - rawMin, Math.max(Math.abs(rawMax) * 0.02, 1));
  const pLo = rawMin - span * 0.04, pHi = rawMax + span * 0.04;
  const xAt = (li) => PAD_L + (n <= 1 ? plotW / 2 : (plotW * li) / (n - 1));
  const yPrice = (v) => PAD_T + plotH * (1 - (v - pLo) / Math.max(pHi - pLo, 1e-6));

  let penMaskSvg = '';
  const cleanPen = penVals.filter((v) => v !== null && Number.isFinite(v));
  if (showPenMask && cleanPen.length) {
    const pMin = Math.min(...cleanPen), pMax = Math.max(...cleanPen), pSpan = Math.max(pMax - pMin, Math.max(pMax * 0.06, 0.2));
    const penLo = Math.max(0, pMin - pSpan * 0.14), penHi = pMax + pSpan * 0.14;
    const yPen = (v) => PAD_T + plotH * (1 - (v - penLo) / Math.max(penHi - penLo, 1e-6));
    const gid = `dp-pen-g-${String(idxId || 'x').replace(/[^a-z0-9]/gi, '')}`;
    const areaD = buildAreaPath(penVals, xAt, yPen, plotBottom), lineD = buildLinePath(penVals, xAt, yPen);
    const ticks = [pMax, (pMax + pMin) / 2, pMin].map((v) => `<text class="dp-pen-tick" x="${PAD_L + plotW - 3}" y="${(yPen(v) - 2).toFixed(1)}" text-anchor="end">${esc(v.toFixed(2))}%</text>`).join('');
    penMaskSvg = `<defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="var(--purple-300)" stop-opacity="0.24"/><stop offset="100%" stop-color="var(--purple-300)" stop-opacity="0.02"/></linearGradient></defs>${areaD ? `<path class="dp-pen-area" d="${areaD}" fill="url(#${gid})"/>` : ''}${lineD ? `<path class="dp-pen-line" d="${lineD}"/>` : ''}${ticks}`;
  }

  let gridSvg = '', xTicksSvg = '';
  for (let k = 0; k <= 5; k += 1) {
    const r = k / 5, v = pHi - (pHi - pLo) * r, y = yPrice(v).toFixed(1);
    gridSvg += `<line class="dp-chip-grid" x1="${PAD_L}" y1="${y}" x2="${PAD_L + plotW}" y2="${y}"/><text class="dp-axis-lbl" x="${PAD_L - 6}" y="${(Number(y) + 3).toFixed(1)}" text-anchor="end">${esc(Math.round(v).toLocaleString('en-US'))}</text>`;
  }
  const tickCount = Math.min(6, n);
  for (let t = 0; t < tickCount; t += 1) {
    const li = tickCount === 1 ? 0 : Math.round((t * (n - 1)) / (tickCount - 1));
    xTicksSvg += `<text class="dp-axis-lbl" x="${xAt(li).toFixed(1)}" y="${H - 4}" text-anchor="middle">${esc(String(dates[li] || '').slice(5, 10))}</text>`;
  }
  const flowH = plotH * 0.34;
  const flowSvg = showFlowBars ? buildFlowBarsSvg({ flows, xAt, plotW, barTop: plotBottom - flowH, barH: flowH, compact: false }) : '';
  const bandHlSvg = `<rect class="dp-band-hl" x="${PAD_L}" y="0" width="${WALL_X + WALL_W - PAD_L}" height="0" hidden/>`;
  const pricePath = buildLinePath(idxVals, xAt, yPrice), costPath = buildLinePath(model.costs, xAt, yPrice);
  const dotsSvg = model.addDots.map((d) => `<circle class="dp-chip-dot" data-dp-li="${d.li}" cx="${xAt(d.li).toFixed(1)}" cy="${yPrice(d.idx).toFixed(1)}" r="${d.r}"/>`).join('');
  let endDotsSvg = '';
  if (model.lastLi >= 0 && model.lastIdx !== null) {
    const lx = xAt(model.lastLi).toFixed(1);
    endDotsSvg += `<circle class="dp-chip-end-price" cx="${lx}" cy="${yPrice(model.lastIdx).toFixed(1)}" r="3.2"/>`;
    if (model.costs[model.lastLi] !== null) endDotsSvg += `<circle class="dp-chip-end-cost" cx="${lx}" cy="${yPrice(model.costs[model.lastLi]).toFixed(1)}" r="3"/>`;
  }
  const linesSvg = (pricePath ? `<path class="dp-chip-price-line" d="${pricePath}"/>` : '') + (costPath ? `<path class="dp-chip-cost-line" d="${costPath}"/>` : '') + endDotsSvg;
  const sepSvg = `<line class="dp-chip-sep" x1="${SEP_X}" y1="${PAD_T}" x2="${SEP_X}" y2="${plotBottom}"/>`;
  const leftUnitSvg = `<text class="dp-chip-wall-sub" x="${PAD_L + plotW}" y="13" text-anchor="end">单位 点${showPenMask && cleanPen.length ? ' / 紫山 穿透率%' : ''}</text>`;
  const wallHdrSvg = `<text class="dp-chip-wall-hd" x="${WALL_X}" y="13">累计加仓 (亿元)</text><text class="dp-chip-wall-sub" x="${WALL_X + WALL_W}" y="13" text-anchor="end">每档 ${esc(String(model.step))} 点 · 点击钉住</text>`;
  const maxBarW = WALL_W - 48;
  const wallRowsSvg = model.bins.map((b) => {
    const yMid = yPrice(b.mid), yTop = yPrice(b.hi), yBot = yPrice(b.lo);
    if (yMid < PAD_T - 4 || yMid > plotBottom + 4) return '';
    const rowH = Math.max(7, Math.abs(yBot - yTop)), barH = Math.max(3.5, Math.min(rowH - 2.5, rowH * 0.76));
    const barW = b.addYi > 0 && model.maxAdd > 0 ? Math.max(3, (b.addYi / model.maxAdd) * maxBarW) : 0;
    const cls = `dp-chip-bar${b.isPeak ? ' is-peak' : ''}${b.isCurrent ? ' is-current' : ''}${b.isLive ? ' is-live' : ''}`;
    const vCls = `dp-chip-val${b.isPeak ? ' is-peak' : (b.isCurrent ? ' is-current' : '')}`;
    return `<g class="dp-chip-row" data-dp-bin="${b.bi}" tabindex="0" role="button" aria-label="${esc(`${b.lo}至${b.hi}档 累计加仓${b.addYi.toFixed(1)}亿`)}"><rect class="dp-chip-hit" x="${WALL_X}" y="${(yMid - rowH / 2).toFixed(1)}" width="${WALL_W}" height="${rowH.toFixed(1)}"/>${barW > 0 ? `<rect class="${cls}" x="${WALL_X}" y="${(yMid - barH / 2).toFixed(1)}" width="${barW.toFixed(1)}" height="${barH.toFixed(1)}" rx="2.5"/>` : ''}${b.addYi > 0 ? `<text class="${vCls}" x="${(WALL_X + barW + 5).toFixed(1)}" y="${(yMid + 3).toFixed(1)}">${esc(b.addYi.toFixed(1))}</text>` : ''}</g>`;
  }).join('');
  let liveSvg = '';
  if (hasLiveSpot) {
    const ly = yPrice(livePx), dev = (model.lastCost && model.lastCost > 0) ? ((livePx / model.lastCost - 1) * 100) : null;
    const txt = `⚡ ${liveSpot?.tag || '盘中现价'} ${fmtNum(livePx, 1)}${dev !== null ? ` (距成本 ${pct(dev, 2)})` : ''}`;
    const boxW = Math.min(plotW - 12, Math.max(128, txt.length * 7.6 + 16)), boxX = PAD_L + plotW - boxW - 4, above = ly > PAD_T + 22;
    const boxY = Math.max(PAD_T + 2, Math.min(plotBottom - 18, above ? ly - 18 : ly + 3));
    liveSvg = `<g class="dp-chip-live" data-dp-chip-live="1"><line class="dp-chip-live-line" x1="${PAD_L}" y1="${ly.toFixed(1)}" x2="${WALL_X + WALL_W}" y2="${ly.toFixed(1)}"/><rect class="dp-chip-live-bg" x="${boxX.toFixed(1)}" y="${boxY.toFixed(1)}" width="${boxW.toFixed(1)}" height="16.5" rx="4"/><text class="dp-chip-live-lbl" x="${(boxX + boxW - 6).toFixed(1)}" y="${(boxY + 11.8).toFixed(1)}" text-anchor="end">${esc(txt)}</text></g>`;
  }
  const overlaySvg = `<rect class="dp-brush-rect" x="0" y="${PAD_T}" width="0" height="${plotH}" hidden/><line class="dp-brush-l dp-brush-edge" x1="0" y1="${PAD_T}" x2="0" y2="${plotBottom}" hidden/><line class="dp-brush-r dp-brush-edge" x1="0" y1="${PAD_T}" x2="0" y2="${plotBottom}" hidden/><line class="dp-cross-x" x1="0" y1="${PAD_T}" x2="0" y2="${plotBottom}" hidden/><circle class="dp-cross-dot-l dp-cross-dot-price" cx="0" cy="0" r="4" hidden/><circle class="dp-cross-dot-r dp-cross-dot-cost" cx="0" cy="0" r="3.4" hidden/>`;
  const svgHtml = `<svg class="dp-svg dp-svg-chip" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc((idxObj?.short_name || idxId) + '成本筹码与龙队穿透率共振图')}">${penMaskSvg}${flowSvg}${gridSvg}${xTicksSvg}${bandHlSvg}${dotsSvg}${linesSvg}${sepSvg}${leftUnitSvg}${wallHdrSvg}${wallRowsSvg}${liveSvg}${overlaySvg}</svg>`;
  return { svgHtml, ctx: { isChip: true, idxId, idxObj, idxMap, isGradeC: String(idxObj?.precision_grade || 'A').toUpperCase() === 'C', caliber: 'main', compact: false, dates, pts, flows, model, liveSpot: hasLiveSpot ? { ...liveSpot, price: livePx, liveBi } : null, zoomStart, zoomEnd, W, H_MAIN: H, totalH: H, PAD_L, PAD_R: W - PAD_L - plotW, PAD_T, PAD_B, plotW, plotH, SEP_X, WALL_X, WALL_W, xAt, yPrice, yLeft: yPrice, yRight: yPrice } };
}

export function renderChipKpis(idxObj, liveKpiHtml, model, dates, gradeBadgeHtml) {
  const lt = idxObj?.latest || {}, curPen = model?.lastPt?.p ?? lt.pen_pct, closeVal = model?.lastIdx ?? lt.index_close;
  const spanSub = dates?.length ? `${fmtShortDt(dates[0])}–${fmtShortDt(dates[dates.length - 1])}` : '—';
  return '<div class="dp-kpis" data-dp-chip-kpis="1">'
    + `<div class="dp-kpi"><div class="dp-kpi-k"><span>收盘点位</span><span>${esc(idxObj?.index_code || '—')}</span></div><div class="dp-kpi-v dp-kpi-price">${esc(fmtNum(closeVal, 2))}</div><div class="dp-kpi-sub">穿透 ${esc(fPctPlain(curPen, 2))} ${gradeBadgeHtml}</div></div>`
    + `<div class="dp-kpi"><div class="dp-kpi-k"><span>滚动成本(点)</span></div><div class="dp-kpi-v dp-kpi-cost">${esc(fmtNum(model?.lastCost, 2))}</div><div class="dp-kpi-sub">偏离 <span class="${sCls(model?.devPct)}">${esc(pct(model?.devPct, 2))}</span></div></div>`
    + `<div class="dp-kpi"><div class="dp-kpi-k"><span>近5日净申购</span></div><div class="dp-kpi-v ${sCls(model?.flow5d)}">${esc(fSignedYi(model?.flow5d, 1))}</div><div class="dp-kpi-sub">留存 ${esc(fYi(model?.retainedMv, 0))}</div></div>`
    + `<div class="dp-kpi"><div class="dp-kpi-k"><span>区间净增仓</span></div><div class="dp-kpi-v ${sCls(model?.netFlowSum)}">${esc(fSignedYi(model?.netFlowSum, 1))}</div><div class="dp-kpi-sub">${esc(spanSub)}</div></div>`
    + `<div class="dp-kpi"><div class="dp-kpi-k"><span>新增浮盈亏</span></div><div class="dp-kpi-v ${sCls(model?.pnlYi)}">${esc(fSignedYi(model?.pnlYi, 1))}</div><div class="dp-kpi-sub">浮盈率 <span class="${sCls(model?.pnlPct)}">${esc(pct(model?.pnlPct, 2))}</span></div></div>`
    + `${liveKpiHtml}</div>`;
}

function applyChipBand(ref, bi) {
  const bin = bi != null ? ref?.ctx?.model?.bins?.[bi] : null;
  if (!bin) {
    ref?.bandHl?.setAttribute('hidden', '');
    ref?.chipDots?.forEach((el) => el.classList.remove('is-band-hit'));
    ref?.flowBars?.forEach((el) => el.classList.remove('is-band-hit')); return null;
  }
  const hitSet = new Set(bin.hitLis);
  ref.chipDots?.forEach((el) => el.classList.toggle('is-band-hit', hitSet.has(Number(el.getAttribute('data-dp-li')))));
  ref.flowBars?.forEach((el) => el.classList.toggle('is-band-hit', hitSet.has(Number(el.getAttribute('data-dp-li')))));
  if (ref.bandHl) {
    const y1 = ref.ctx.yPrice(bin.hi), y2 = ref.ctx.yPrice(bin.lo);
    ref.bandHl.setAttribute('y', Math.min(y1, y2).toFixed(1));
    ref.bandHl.setAttribute('height', Math.max(4, Math.abs(y2 - y1)).toFixed(1));
    ref.bandHl.removeAttribute('hidden');
  }
  return bin;
}

export function applyChipPin(ref, pinnedBin) {
  if (!ref) return;
  const bin = applyChipBand(ref, pinnedBin);
  ref.chipRows?.forEach((el) => el.classList.toggle('is-pinned', Boolean(bin) && Number(el.getAttribute('data-dp-bin')) === pinnedBin));
  if (ref.pinPill) { ref.pinPill.hidden = !bin; ref.pinPill.textContent = bin ? `📌 已钉住 ${bin.lo}–${bin.hi} (${bin.hitLis.length}日) ×` : ''; }
}

export function clearChipHover(ref, pinnedBin = null) { if (ref) { ref.chipRows?.forEach((el) => el.classList.remove('is-hover')); applyChipBand(ref, pinnedBin); } }

export function syncChipBinHover(ref, bi, placeTip, tipRow, pinnedBin = null) {
  const bin = applyChipBand(ref, bi);
  if (!bin) return;
  [ref.cross, ref.dotL, ref.dotR].forEach((el) => el?.setAttribute('hidden', ''));
  ref.chipRows?.forEach((el) => el.classList.toggle('is-hover', Number(el.getAttribute('data-dp-bin')) === bi));
  const tagText = pinnedBin === bi ? '已钉住 · 点击取消' : '筹码档位 · 点击钉住';
  const rows = [tipRow('价格区间', `${bin.lo} ~ ${bin.hi}`), tipRow('累计加仓', fYi(bin.addYi, 2)), tipRow('筹码占比', fPctPlain(bin.pctShare, 1)), tipRow('加仓天数', `${bin.hitLis.length} 日`)];
  placeTip(ref.tipEl, ref.ctx.WALL_X, ref.ctx.W, `<div class="dp-tip-dt"><span class="dp-tip-date">${esc(`${bin.lo}–${bin.hi}`)}</span><span class="dp-meta-tag">${tagText}</span></div>${rows.join('')}`);
}
