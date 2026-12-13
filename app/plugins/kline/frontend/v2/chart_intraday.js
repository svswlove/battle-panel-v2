/**
 * K线 v2 零依赖高分屏 2D Canvas 分时引擎（纯 ESM，零裸色值，Node 可导入）。
 * 单图分时（t / t5）、分屏分时、多股并列对比格共用同一套纯几何与绘制函数。
 */

import { readPalette, volDiffAlphas, withCanvasAlpha } from './theme.js?v=0.9.72';
import { SLOT_N, buildIntradayVolSeries, defaultSlots, ratioText } from './data_cache.js?v=0.9.72';
import { calcIntradayKDJ, calcMACD } from './indicators_calc.js?v=0.9.72';
import { resolveColor } from './primitives.js?v=0.9.72';
import { drawIntradayChipsOverlay } from './chips_render.js?v=0.9.72';
import { helperLineSpec, paintHelperLines } from './overlay_lines.js?v=0.9.72';

const MIN_HALF_PCT = 0.5;
const finite = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
const line = (ctx, x1, y1, x2, y2) => { ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); };
const fmtCompactAmt = (v) => { const n = finite(v); if (n == null) return ''; const a = Math.abs(n); return a >= 1e8 ? (n / 1e8).toFixed(2) + '亿' : (a >= 1e4 ? (n / 1e4).toFixed(1) + '万' : n.toFixed(0)); };

/** 统一规范单日 (/api/intraday) 与多日 (/api/intraday_multi) 分时载荷。 */
export function normalizeIntradayPayload(payload) {
  const p = (payload && typeof payload === 'object') ? payload : {};
  const baseSlots = (p.session && Array.isArray(p.session.slots) && p.session.slots.length) ? p.session.slots : defaultSlots();
  const spd = baseSlots.length || SLOT_N;
  const isMulti = Array.isArray(p.days) && p.days.length > 0 && !Array.isArray(p.points);
  const daysArr = isMulti ? p.days : [p];
  const days = Math.max(1, daysArr.length); const totalSlots = days * spd;
  const close = new Array(totalSlots).fill(null), high = new Array(totalSlots).fill(null), low = new Array(totalSlots).fill(null), pct = new Array(totalSlots).fill(null), avg = new Array(totalSlots).fill(null), avgPct = new Array(totalSlots).fill(null);
  const vol = new Array(totalSlots).fill(0), amt = new Array(totalSlots).fill(0), cumAmt = new Array(totalSlots).fill(0), cumVol = new Array(totalSlots).fill(0);
  const times = new Array(totalSlots), dates = new Array(totalSlots);
  let preClose = finite(daysArr[0] && (daysArr[0].prev_close != null ? daysArr[0].prev_close : daysArr[0].pre_close));
  let preFallback = false;
  if (!(preClose > 0)) {
    for (let d = 0; d < daysArr.length && !(preClose > 0); d += 1) {
      const pts = Array.isArray(daysArr[d]?.points) ? daysArr[d].points : [];
      for (let j = 0; j < pts.length; j += 1) { const fp = finite(pts[j]?.open) > 0 ? finite(pts[j].open) : finite(pts[j]?.close); if (fp > 0) { preClose = fp; preFallback = true; break; } }
    }
  }
  let lastIdx = -1, filled = 0, maxVol = 0, maxAmt = 0;
  daysArr.forEach((day, dIdx) => {
    const s = buildIntradayVolSeries(day, { slots: baseSlots });
    if (preClose == null && s.pre != null) preClose = s.pre;
    const basePre = preClose || s.pre; const off = dIdx * spd;
    for (let i = 0; i < spd; i += 1) {
      const k = off + i; times[k] = baseSlots[i]; dates[k] = s.date || '';
      close[k] = s.close[i]; high[k] = s.high[i]; low[k] = s.low[i]; vol[k] = s.vol[i]; amt[k] = s.amt[i]; cumAmt[k] = s.cumAmt[i]; cumVol[k] = s.cumVol[i];
      if (vol[k] > maxVol) maxVol = vol[k]; if (amt[k] > maxAmt) maxAmt = amt[k];
      if (s.close[i] != null && basePre > 0) { pct[k] = (s.close[i] / basePre - 1) * 100; filled += 1; lastIdx = k; }
      if (s.avg[i] != null && s.pre > 0) { const av = s.pre * (1 + s.avg[i] / 100); avg[k] = av; avgPct[k] = basePre > 0 ? (av / basePre - 1) * 100 : s.avg[i]; }
    }
  });
  const auction = (!isMulti && Array.isArray(p.auction)) ? p.auction.filter((a) => a && finite(a.price) > 0) : [];
  const dayDates = daysArr.map((d) => String((d && d.date) || ''));
  const isPreOpenPlaceholder = !isMulti && auction.length > 0 && filled <= 2 && maxVol === 0 && maxAmt === 0;
  return {
    ok: (filled > 0 || auction.length > 0) && preClose != null && preClose > 0, isMulti, days, slotsPerDay: spd, totalSlots,
    preClose, preFallback, close, high, low, pct, avg, avgPct, vol, amt, cumAmt, cumVol, times, dates, dayDates, auction, lastIdx, filled, maxVol, maxAmt, isPreOpenPlaceholder, date: dayDates[dayDates.length - 1] || '',
  };
}

/** 计算对称涨跌幅半幅（含均价异常守卫、集合竞价与外部叠加线极值）。 */
export function computeIntradayBounds(series, opts) {
  const o = opts || {}; const pre = finite(o.preClose != null ? o.preClose : (series && series.preClose));
  if (!(pre > 0)) return null;
  let maxPct = 0;
  const touch = (v) => { const n = finite(v); if (n != null && Math.abs(n) > maxPct) maxPct = Math.abs(n); };
  if (series) {
    (series.pct || []).forEach(touch); (series.avgPct || []).forEach(touch);
    if (o.includeAuction !== false && Array.isArray(series.auction)) series.auction.forEach((a) => { const ap = finite(a && a.price); if (ap > 0) touch((ap / pre - 1) * 100); });
  }
  if (Array.isArray(o.overlays)) o.overlays.forEach((ov) => (ov && ov.pct || []).forEach(touch));
  const floor = finite(o.minHalfPct) || MIN_HALF_PCT;
  const halfPct = finite(o.halfPct) || Math.max(floor, Math.ceil(Math.max(floor, maxPct * 1.08) * 100) / 100);
  const span = pre * (halfPct / 100);
  return { preClose: pre, halfPct, lo: pre - span, hi: pre + span, span };
}

/** 分时几何布局纯函数（含 241 槽 / 5D / 09:15–09:25 三区竞价条 / 副图带 / 精确解析坐标映射）。 */
export function computeIntradayLayout(w, h, opts) {
  const W = finite(w); const H = finite(h); if (!(W > 0) || !(H > 0)) return null;
  const o = opts || {}; const compact = !!o.compact;
  const days = Math.max(1, Math.floor(Number(o.days) || 1));
  const slotsPerDay = Math.max(2, Math.floor(Number(o.slotsPerDay) || SLOT_N));
  const totalSlots = Math.max(2, Math.floor(Number(o.totalSlots) || (days * slotsPerDay)));
  const showAuction = o.showAuction !== undefined ? (!!o.showAuction && days === 1) : (!compact && days === 1 && W >= 360);
  const auctionGap = showAuction ? 4 : 0;
  const auctionWidth = showAuction ? Math.max(48, Math.min(Math.round(W * 0.28), Math.round(finite(o.auctionWidth) || Math.min(180, Math.max(78, W * 0.16))))) : 0;
  const subPanes = Array.isArray(o.subPanes) ? o.subPanes.slice() : (o.showVol === false ? [] : ['vol']);
  const soloSub = (!compact && typeof o.soloSub === 'string' && subPanes.includes(o.soloSub)) ? o.soloSub : null;
  const visSubs = soloSub ? [soloSub] : subPanes;
  const showTimeAxis = o.showTimeAxis !== undefined ? !!o.showTimeAxis : (H >= 72);
  const padL = o.padL != null ? Number(o.padL) : (compact ? (W < 220 ? 4 : 46) : 58);
  const padR = o.padR != null ? Number(o.padR) : (compact ? 4 : 54);
  const padT = o.padT != null ? Number(o.padT) : (compact ? 6 : (H >= 260 ? 62 : 34));
  const padB = o.padB != null ? Number(o.padB) : (compact ? 2 : 4);
  const timeH = showTimeAxis ? (compact ? 14 : 18) : 0;
  const availH = Math.max(24, H - padT - padB - timeH);
  const subGap = compact ? 4 : 6;
  const subFrac = visSubs.length === 1 ? (compact ? 0.22 : 0.20) : (visSubs.length === 2 ? 0.16 : 0.14);
  const maxSoloH = Math.max(24, availH - subGap - 64);
  const eachSubH = soloSub ? Math.min(maxSoloH, Math.max(80, Math.round(availH * 0.58))) : (visSubs.length ? Math.max(compact ? 16 : 24, Math.min(90, Math.round(availH * subFrac))) : 0);
  const priceH = Math.max(24, availH - (visSubs.length ? visSubs.length * (eachSubH + subGap) : 0));

  const plotX = padL, plotW = Math.max(16, W - padL - padR), mainX = plotX + auctionWidth + auctionGap, mainW = Math.max(12, W - padR - mainX);
  const priceRect = { x: plotX, y: padT, w: plotW, h: priceH }, auctionRect = showAuction ? { x: plotX, y: padT, w: auctionWidth, h: priceH } : null, mainRect = { x: mainX, y: padT, w: mainW, h: priceH };
  const subRects = Object.create(null); let curY = padT + priceH + subGap;
  visSubs.forEach((k) => { subRects[k] = { x: mainX, y: curY, w: mainW, h: eachSubH }; curY += eachSubH + subGap; });
  let auctionZones = null;
  if (showAuction) {
    const vzY = subRects.vol ? subRects.vol.y : (padT + Math.round(priceH * 0.76)), vzH = subRects.vol ? subRects.vol.h : Math.max(16, priceH - Math.round(priceH * 0.76)), halfV = vzH * 0.5;
    auctionZones = { price: { x: plotX, y: padT, w: auctionWidth, h: priceH }, unmatchedTop: { x: plotX, y: vzY, w: auctionWidth, h: halfV }, matchedBot: { x: plotX, y: vzY + halfV, w: auctionWidth, h: vzH - halfV }, volBand: { x: plotX, y: vzY, w: auctionWidth, h: vzH } };
  }
  const preClose = finite(o.preClose) || 100; const halfPct = finite(o.halfPct) || 2;
  const span = preClose * (halfPct / 100);
  const lo = finite(o.lo) != null ? finite(o.lo) : (preClose - span);
  const hi = finite(o.hi) != null ? finite(o.hi) : (preClose + span);
  const range = (hi - lo) || 1; const midY = priceRect.y + priceRect.h * 0.5;
  const slotToX = (idx) => mainRect.x + (totalSlots > 1 ? (idx / (totalSlots - 1)) * mainRect.w : mainRect.w * 0.5);
  const xToSlot = (x) => { const xv = finite(x); return (xv == null || xv < mainRect.x - 4 || xv > mainRect.x + mainRect.w + 4) ? null : Math.round(Math.max(0, Math.min(1, (xv - mainRect.x) / mainRect.w)) * (totalSlots - 1)); };
  const auctionIndexToX = (i, count) => (!auctionRect ? null : auctionRect.x + 2 + ((Math.max(1, count || 1) > 1) ? (i / (count - 1)) * Math.max(1, auctionRect.w - 4) : (auctionRect.w - 4) * 0.5));
  const inAuctionX = (x) => !!(auctionRect && x >= auctionRect.x && x <= auctionRect.x + auctionRect.w);
  const priceToY = (p) => { const v = finite(p); return v == null ? null : priceRect.y + ((hi - v) / range) * priceRect.h; };
  const priceAtY = (y) => { const yy = finite(y); return yy == null ? null : hi - ((yy - priceRect.y) / priceRect.h) * range; };
  const pctToY = (pc) => { const v = finite(pc); return v == null ? null : priceToY(preClose * (1 + v / 100)); };
  const pctAtY = (y) => { const p = priceAtY(y); return p == null ? null : (p / preClose - 1) * 100; };
  const lunchIndices = []; const dayDividers = [];
  for (let d = 0; d < days; d += 1) { lunchIndices.push(d * slotsPerDay + Math.floor((slotsPerDay - 1) / 2)); if (d > 0) dayDividers.push(d * slotsPerDay); }
  return {
    w: W, h: H, compact, days, slotsPerDay, totalSlots, showAuction, auctionWidth, showTimeAxis,
    padL, padR, padT, padB, timeH, priceRect, auctionRect, auctionZones, mainRect, subRects, subPanes, soloSub,
    midY, preClose, halfPct, lo, hi, lunchIndices, dayDividers,
    slotToX, xToSlot, auctionIndexToX, inAuctionX, priceToY, priceAtY, pctToY, pctAtY,
  };
}

/** 计算单日分时 X 轴时间刻度：A 股保持原 5 刻度，外盘按真实时段等分采样 5 刻度。 */
export function computeIntradayTimeTicks(series) {
  const times = Array.isArray(series && series.times) ? series.times : [];
  const n = Math.max(0, Number(series && series.slotsPerDay) || times.length);
  if (!n || times[0] === '09:30') {
    return [[0, '09:30', 'left'], [60, '10:30', 'center'], [120, '11:30·13:00', 'center'], [180, '14:00', 'center'], [240, '15:00', 'right']];
  }
  const last = n - 1, seen = new Set();
  return [[0, 'left'], [0.25, 'center'], [0.5, 'center'], [0.75, 'center'], [1, 'right']].reduce((acc, [frac, al]) => {
    const idx = Math.round(last * frac);
    if (!seen.has(idx) && times[idx]) { seen.add(idx); acc.push([idx, String(times[idx]), al]); }
    return acc;
  }, []);
}

/** 红绿双段分时折线切分（零轴处按线性比例精确插值交点，零断层）。 */
export function splitZeroSegments(points, midY) {
  const up = []; const down = []; let curUp = null; let curDn = null;
  const pushPt = (side, pt, fresh) => {
    const seg = side === 'up' ? ((fresh || !curUp) ? (curUp = [], up.push(curUp), curUp) : curUp) : ((fresh || !curDn) ? (curDn = [], down.push(curDn), curDn) : curDn);
    const last = seg[seg.length - 1]; if (!last || last.x !== pt.x || last.y !== pt.y) seg.push(pt);
  };
  const arr = Array.isArray(points) ? points : [];
  for (let i = 0; i < arr.length - 1; i += 1) {
    const a = arr[i]; const b = arr[i + 1];
    if (!a || !b || a.pct == null || b.pct == null) { curUp = null; curDn = null; continue; }
    const aUp = a.pct >= 0; const bUp = b.pct >= 0;
    if (aUp && bUp) { pushPt('up', { x: a.x, y: a.y }, !curUp); pushPt('up', { x: b.x, y: b.y }, false); curDn = null; continue; }
    if (!aUp && !bUp) { pushPt('down', { x: a.x, y: a.y }, !curDn); pushPt('down', { x: b.x, y: b.y }, false); curUp = null; continue; }
    const denom = Math.abs(a.pct) + Math.abs(b.pct);
    const cross = { x: a.x + (b.x - a.x) * (denom > 0 ? Math.abs(a.pct) / denom : 0.5), y: midY };
    const first = aUp ? 'up' : 'down'; const second = aUp ? 'down' : 'up';
    pushPt(first, { x: a.x, y: a.y }, !(first === 'up' ? curUp : curDn)); pushPt(first, cross, false);
    if (first === 'up') curUp = null; else curDn = null;
    pushPt(second, cross, true); pushPt(second, { x: b.x, y: b.y }, false);
  }
  return { up, down };
}

function strokeSegs(ctx, segs, color, width) {
  if (!segs.length) return;
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
  segs.forEach((seg) => {
    if (seg.length < 2) return;
    ctx.beginPath(); ctx.moveTo(seg[0].x, seg[0].y);
    for (let i = 1; i < seg.length; i += 1) ctx.lineTo(seg[i].x, seg[i].y);
    ctx.stroke();
  });
}

function drawVolDiffBackdrop(ctx, layout, volDiff, pal, compact) {
  if (!volDiff || !volDiff.valid || !Array.isArray(volDiff.diff)) return;
  const alphas = volDiffAlphas(pal.mode); const diff = volDiff.diff;
  const n = Math.min(diff.length, layout.totalSlots);
  let first = -1; let last = -1; let hasUp = false; let hasDn = false;
  for (let i = 0; i < n; i += 1) { const v = finite(diff[i]); if (v == null) continue; if (first < 0) first = i; last = i; if (v > 0) hasUp = true; if (v < 0) hasDn = true; }
  if (first < 0 || last <= first || last < 2) return;
  const maxAbs = Math.max(finite(volDiff.maxAbs) || 0, (last < 15 && finite(volDiff.lastBase) > 0) ? volDiff.lastBase * 0.05 : 0);
  if (!(maxAbs > 0)) return;
  const { midY, priceRect } = layout; const halfH = priceRect.h * 0.5;
  const yOfDiff = (v) => midY - Math.max(-1, Math.min(1, v / maxAbs)) * halfH;
  const paintSide = (isUp) => {
    const col = isUp ? pal.up : pal.down; const clamp = (v) => (isUp ? Math.max(0, v) : Math.min(0, v));
    const traceArea = () => {
      ctx.beginPath(); ctx.moveTo(layout.slotToX(first), midY);
      for (let i = first; i <= last; i += 1) { const v = finite(diff[i]); if (v != null) ctx.lineTo(layout.slotToX(i), yOfDiff(clamp(v))); }
      ctx.lineTo(layout.slotToX(last), midY); ctx.closePath();
    };
    if (compact) { withCanvasAlpha(ctx, alphas.cell, () => { ctx.fillStyle = col; traceArea(); ctx.fill(); }); return; }
    const edgeY = isUp ? priceRect.y : (priceRect.y + priceRect.h);
    const fadeA = Math.max(0, Math.min(1, (alphas.peak - alphas.mid) / Math.max(0.01, 1 - alphas.mid)));
    withCanvasAlpha(ctx, alphas.mid, () => { ctx.fillStyle = col; traceArea(); ctx.fill(); });
    withCanvasAlpha(ctx, fadeA, () => { const g = ctx.createLinearGradient(0, edgeY, 0, midY); g.addColorStop(0, col); g.addColorStop(1, 'transparent'); ctx.fillStyle = g; traceArea(); ctx.fill(); });
    withCanvasAlpha(ctx, alphas.stroke, () => {
      ctx.strokeStyle = col; ctx.lineWidth = 1; ctx.beginPath(); let on = false;
      for (let i = first; i <= last; i += 1) { const v = finite(diff[i]); if (v == null) { on = false; continue; } const x = layout.slotToX(i); const y = yOfDiff(clamp(v)); if (!on) { ctx.moveTo(x, y); on = true; } else ctx.lineTo(x, y); }
      ctx.stroke();
    });
  };
  if (hasUp) paintSide(true); if (hasDn) paintSide(false);
  if (!compact && layout.w >= 420) {
    withCanvasAlpha(ctx, 0.45, () => {
      ctx.fillStyle = pal.dim; ctx.font = '10px sans-serif'; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      const lx = layout.mainRect.x + layout.mainRect.w - 6;
      ctx.fillText('+放量', lx, midY - 9); ctx.fillText('-缩量', lx, midY + 9);
    });
  }
}

function drawCallAuction(ctx, layout, auction, preClose, pal) {
  const az = layout.auctionZones; if (!az) return;
  withCanvasAlpha(ctx, pal.isDark ? 0.04 : 0.03, () => { ctx.fillStyle = pal.fg; ctx.fillRect(az.price.x, az.price.y, az.price.w, az.price.h); });
  withCanvasAlpha(ctx, 0.6, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, az.price.x + az.price.w + 2, az.price.y, az.price.x + az.price.w + 2, az.volBand.y + az.volBand.h); });
  if (!auction || !auction.length) {
    withCanvasAlpha(ctx, 0.65, () => { ctx.fillStyle = pal.dim; ctx.font = '10px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText('该日无竞价数据', az.price.x + az.price.w * 0.5, az.price.y + Math.min(24, az.price.h * 0.25)); });
    return;
  }
  const n = auction.length;
  ctx.save(); ctx.strokeStyle = pal.fg; ctx.lineWidth = 1.1; ctx.setLineDash([2, 2]); ctx.beginPath();
  for (let i = 0; i < n; i += 1) { const y = layout.priceToY(auction[i].price); if (y != null) { if (i === 0) ctx.moveTo(layout.auctionIndexToX(i, n), y); else ctx.lineTo(layout.auctionIndexToX(i, n), y); } }
  ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle = pal.fg;
  for (let i = 0; i < n; i += 1) { const y = layout.priceToY(auction[i].price); if (y != null) { ctx.beginPath(); ctx.arc(layout.auctionIndexToX(i, n), y, 1.5, 0, Math.PI * 2); ctx.fill(); } }
  ctx.restore();
  let maxSum = 0;
  auction.forEach((a) => { const s = Math.max(0, finite(a.matched != null ? a.matched : a.volume) || 0) + Math.max(0, finite(a.unmatched) || 0); if (s > maxSum) maxSum = s; });
  if (!(maxSum > 0)) return;
  const vb = az.volBand; const bw = Math.max(1, Math.min(3, ((vb.w - 4) / Math.max(n, 1)) * 0.72)); const botY = vb.y + vb.h;
  for (let i = 0; i < n; i += 1) {
    const a = auction[i]; const x = layout.auctionIndexToX(i, n);
    const m = Math.max(0, finite(a.matched != null ? a.matched : a.volume) || 0); const u = Math.max(0, finite(a.unmatched) || 0);
    const col = a.un_dir === 1 ? pal.up : (a.un_dir === -1 ? pal.down : (u > 0 ? pal.dim : (a.price >= preClose ? pal.up : pal.down)));
    if (m > 0) { const mh = Math.max(1, (m / maxSum) * vb.h); withCanvasAlpha(ctx, 0.82, () => { ctx.fillStyle = col; ctx.fillRect(x - bw * 0.5, botY - mh, bw, mh); }); }
    if (u > 0) { const uh = Math.max(1, (u / maxSum) * vb.h); withCanvasAlpha(ctx, 0.72, () => { ctx.fillStyle = col; ctx.fillRect(x - bw * 0.5, vb.y, bw, uh); }); }
  }
}

function drawSubBands(ctx, layout, series, pal, hoverSlot) {
  const { subRects, totalSlots } = layout; const bw = Math.max(1, (layout.mainRect.w / Math.max(totalSlots, 1)) * 0.64);
  const drawLeg = (key, x, y, items) => withCanvasAlpha(ctx, 0.88, () => {
    const list = (!layout.compact && layout.soloSub === key) ? items.concat([['[双击还原]', pal.accent]]) : items;
    ctx.font = '10px sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; let cx = x;
    list.forEach(([txt, col]) => { if (!txt) return; ctx.fillStyle = col; ctx.fillText(txt, cx, y); cx += (ctx.measureText ? ctx.measureText(txt).width : txt.length * 6) + 7; });
  });
  const atSlot = (hoverSlot != null && series.close[hoverSlot] != null) ? hoverSlot : series.lastIdx;
  if (subRects.vol) {
    const r = subRects.vol; const topH = (!layout.compact && r.h >= 28) ? 13 : 0; const py = r.y + topH; const ph = Math.max(8, r.h - topH);
    withCanvasAlpha(ctx, 0.7, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, layout.priceRect.x, r.y - 2, r.x + r.w, r.y - 2); });
    const src = series.maxAmt > 0 ? series.amt : series.vol;
    const pos = src.filter((v) => v > 0).sort((a, b) => a - b);
    const maxV = pos.length ? pos[pos.length - 1] : 0; const p95 = pos.length ? pos[Math.min(pos.length - 1, Math.floor(pos.length * 0.95))] : 0;
    const norm = Math.max(p95, maxV * 0.25) || 1; let prevC = series.preClose; let atCol = pal.dim;
    for (let i = 0; i < totalSlots; i += 1) {
      const c = series.close[i];
      if (c != null) {
        const col = c >= prevC ? pal.up : pal.down; if (i === atSlot) atCol = col;
        if (src[i] > 0) { const bh = Math.max(1, Math.min(ph, (src[i] / norm) * ph)); withCanvasAlpha(ctx, 0.82, () => { ctx.fillStyle = col; ctx.fillRect(layout.slotToX(i) - bw * 0.5, py + ph - bh, bw, bh); }); }
        prevC = c;
      }
    }
    if (!layout.compact && r.w >= 140) {
      const av = atSlot >= 0 ? finite(src[atSlot]) : null;
      const vt = av == null ? '' : (series.maxAmt > 0 ? (av >= 1e8 ? (av / 1e8).toFixed(2) + '亿' : (av >= 1e4 ? (av / 1e4).toFixed(1) + '万' : Math.round(av) + '')) : (Math.round(av / 100) + '手'));
      drawLeg('vol', r.x + 4, r.y + 1, [['成交量', pal.dim], [vt, atCol]]);
    }
  }
  const contBars = []; const contIdx = [];
  for (let i = 0; i < totalSlots; i += 1) if (series.close[i] != null) { const c = series.close[i], hi = finite(series.high?.[i]), lo = finite(series.low?.[i]); contBars.push({ open: c, high: hi ?? c, low: lo ?? c, close: c, time: i }); contIdx.push(i); }
  let atK = contIdx.indexOf(atSlot); if (atK < 0) atK = contIdx.length - 1;
  const oscLine = (vals, yMap, col, lw) => {
    ctx.strokeStyle = col; ctx.lineWidth = lw || 1; ctx.beginPath(); let on = false;
    for (let k = 0; k < vals.length; k += 1) { const v = finite(vals[k]); if (v == null) { on = false; continue; } const x = layout.slotToX(contIdx[k]); const y = yMap(v); if (!on) { ctx.moveTo(x, y); on = true; } else ctx.lineTo(x, y); }
    ctx.stroke();
  };
  const fmtV = (v, d) => (finite(v) == null ? '—' : Number(v).toFixed(d));
  if (subRects.macd && contBars.length > 1) {
    const r = subRects.macd; const topH = (!layout.compact && r.h >= 28) ? 13 : 0; const py = r.y + topH; const ph = Math.max(10, r.h - topH);
    const m = calcMACD(contBars); let maxA = 0.001;
    withCanvasAlpha(ctx, 0.55, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, layout.priceRect.x, r.y - 2, r.x + r.w, r.y - 2); });
    m.dif.concat(m.dea, m.hist).forEach((v) => { if (v != null && Math.abs(v) > maxA) maxA = Math.abs(v); });
    const yM = (v) => py + ph * 0.5 - (v / (maxA * 1.1)) * (ph * 0.48); const y0 = yM(0);
    withCanvasAlpha(ctx, 0.5, () => { ctx.strokeStyle = pal.line; line(ctx, r.x, y0, r.x + r.w, y0); });
    for (let k = 0; k < m.hist.length; k += 1) { const v = finite(m.hist[k]); if (v == null) continue; const y = yM(v); withCanvasAlpha(ctx, 0.78, () => { ctx.fillStyle = v >= 0 ? pal.up : pal.down; ctx.fillRect(layout.slotToX(contIdx[k]) - bw * 0.4, Math.min(y, y0), Math.max(1, bw * 0.8), Math.max(1, Math.abs(y - y0))); }); }
    oscLine(m.dif, yM, pal.accent, 1); oscLine(m.dea, yM, pal.warn, 1);
    if (!layout.compact && atK >= 0) { const hv = finite(m.hist[atK]); drawLeg('macd', r.x + 4, r.y + 1, [['MACD', pal.dim], ['DIF ' + fmtV(m.dif[atK], 2), pal.accent], ['DEA ' + fmtV(m.dea[atK], 2), pal.warn], ['柱 ' + fmtV(hv, 2), (hv != null && hv < 0) ? pal.down : pal.up]]); }
  }
  if (subRects.kdj && contBars.length > 0) {
    const r = subRects.kdj; const topH = (!layout.compact && r.h >= 28) ? 13 : 0; const py = r.y + topH; const ph = Math.max(10, r.h - topH);
    const kd = calcIntradayKDJ(contBars);
    withCanvasAlpha(ctx, 0.55, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, layout.priceRect.x, r.y - 2, r.x + r.w, r.y - 2); });
    let loK = 0, hiK = 100; kd.j.forEach((v) => { if (v != null) { if (v < loK) loK = v; if (v > hiK) hiK = v; } });
    loK = Math.max(-25, loK < 0 ? loK - 4 : 0); hiK = Math.min(125, hiK > 100 ? hiK + 4 : 100);
    const yK = (v) => py + ((hiK - Math.max(loK, Math.min(hiK, v))) / Math.max(1, hiK - loK)) * ph;
    [20, 50, 80].forEach((lv) => {
      const yv = yK(lv);
      withCanvasAlpha(ctx, lv === 50 ? 0.28 : 0.4, () => { ctx.strokeStyle = pal.dim; ctx.setLineDash([3, 3]); line(ctx, r.x, yv, r.x + r.w, yv); ctx.setLineDash([]); });
      if (!layout.compact && layout.padR >= 24 && (ph >= 34 || lv !== 50)) withCanvasAlpha(ctx, 0.65, () => { ctx.fillStyle = pal.dim; ctx.font = '9px sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(String(lv), r.x + r.w + 6, yv); });
    });
    oscLine(kd.k, yK, pal.fg, 1.1); oscLine(kd.d, yK, pal.warn, 1.1); oscLine(kd.j, yK, pal.signalMain, 1.2);
    if (!layout.compact && atK >= 0) drawLeg('kdj', r.x + 4, r.y + 1, [['KDJ(9,3,3)', pal.dim], ['K ' + fmtV(kd.k[atK], 1), pal.fg], ['D ' + fmtV(kd.d[atK], 1), pal.warn], ['J ' + fmtV(kd.j[atK], 1), pal.signalMain]]);
  }
}

function drawIntradayChips(ctx, layout, chips, curPrice, hoverSlot, pal) {
  drawIntradayChipsOverlay(ctx, layout, chips, curPrice, hoverSlot, pal);
}

function drawEmptyState(ctx, W, H, pal, o) {
  const title = String(o.emptyTitle || '').trim(), body = String(o.emptyText || (title ? '' : '暂无分时数据')).trim();
  const cx = W * 0.5, cy = Math.max((finite(o.padT) || (o.compact ? 8 : 44)) + 28, H * 0.5);
  ctx.save(); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  if (o.compact) { ctx.fillStyle = pal.dim; ctx.font = '11px sans-serif'; ctx.fillText(title || body || '暂无分时数据', cx, H * 0.5); ctx.restore(); return; }
  const maxW = Math.max(120, W - 48), lines = []; ctx.font = '11px sans-serif';
  body.split('\n').forEach((seg) => {
    let cur = ''; for (const ch of seg) { const nxt = cur + ch; if (cur && (ctx.measureText ? ctx.measureText(nxt).width : nxt.length * 11) > maxW) { lines.push(cur); cur = ch; } else cur = nxt; }
    if (cur) lines.push(cur);
  });
  let y = cy - ((title ? 22 : 0) + lines.length * 17) * 0.5;
  if (title) { ctx.font = '600 13px sans-serif'; ctx.fillStyle = pal.fg; withCanvasAlpha(ctx, 0.86, () => ctx.fillText(title, cx, y + 8)); y += 22; }
  ctx.font = '11px sans-serif'; ctx.fillStyle = pal.dim; lines.forEach((ln) => { ctx.fillText(ln, cx, y + 7); y += 17; });
  ctx.restore();
}

/** 高分屏分时画布主绘制函数（单图 / 分屏 / 并列对比格统一入口，严守自底向上 Z 序）。 */
export function paintIntradayCanvas(canvas, payload, opts) {
  if (!canvas || typeof canvas.getContext !== 'function') return null;
  const o = opts || {}, pal = o.palette || readPalette(o.doc), dpr = finite(o.dpr) || (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
  const W = finite(o.width) || canvas.clientWidth || canvas.width || 600, H = finite(o.height) || canvas.clientHeight || canvas.height || 300;
  if (canvas.width !== Math.round(W * dpr)) canvas.width = Math.round(W * dpr);
  if (canvas.height !== Math.round(H * dpr)) canvas.height = Math.round(H * dpr);
  const ctx = canvas.getContext('2d'); if (!ctx) return null;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);

  const series = (payload && Array.isArray(payload.close) && payload.slotsPerDay) ? payload : normalizeIntradayPayload(payload);
  if (!series.ok) { drawEmptyState(ctx, W, H, pal, o); return { layout: null, series }; }
  const bounds = computeIntradayBounds(series, Object.assign({}, o, { includeAuction: (o.showAuction !== false && !o.compact) || series.filled === 0 || series.isPreOpenPlaceholder }));
  const layout = bounds ? computeIntradayLayout(W, H, Object.assign({}, o, { days: series.days, slotsPerDay: series.slotsPerDay, totalSlots: series.totalSlots, preClose: bounds.preClose, halfPct: bounds.halfPct, lo: bounds.lo, hi: bounds.hi })) : null;
  if (!layout) return { layout: null, series };
  const { priceRect: pr, mainRect: mr, midY, compact } = layout;

  // 1. 柔和网格 + 11:30·13:00 午休缝 + 多日分隔线
  const singleTicks = series.days === 1 ? computeIntradayTimeTicks(series) : null;
  const isCnSession = !series.times.length || series.times[0] === '09:30';
  ctx.save(); ctx.strokeStyle = pal.grid; ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i += 1) line(ctx, pr.x, pr.y + (pr.h * i) / 4, pr.x + pr.w, pr.y + (pr.h * i) / 4);
  (singleTicks ? singleTicks.map((t) => t[0]) : layout.dayDividers).forEach((s) => line(ctx, layout.slotToX(s), pr.y, layout.slotToX(s), pr.y + pr.h));
  if (isCnSession) withCanvasAlpha(ctx, 0.65, () => { ctx.strokeStyle = pal.line; layout.lunchIndices.forEach((idx) => line(ctx, layout.slotToX(idx), pr.y, layout.slotToX(idx), pr.y + pr.h)); });
  ctx.restore();

  // 2. 分时成交量对比背景板
  if (!series.isMulti && !series.isPreOpenPlaceholder && o.volDiffOn !== false && o.volDiff) drawVolDiffBackdrop(ctx, layout, o.volDiff, pal, compact);

  // 3. 0.00% 昨收虚线中轴
  ctx.save(); ctx.setLineDash([4, 4]);
  withCanvasAlpha(ctx, 0.85, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, pr.x, midY, pr.x + pr.w, midY); });
  ctx.restore();

  // 4. 成本/委托/止盈止损/预警/预览虚线（统一克制主题化系统）+ 叠加对比线
  paintHelperLines(ctx, {
    lines: o.extraLines, preview: o.previewLine, hoverId: o.hoverLineId,
    lastPrice: series.lastIdx >= 0 ? series.close[series.lastIdx] : series.preClose,
    hideCostPill: !!o.hideCostPill, palette: pal, doc: o.doc, hr: 1, vr: 1,
    xLeft: mr.x, xRight: mr.x + mr.w, yMin: pr.y, yMax: pr.y + pr.h,
    priceToY: layout.priceToY,
  });
  (Array.isArray(o.overlays) ? o.overlays : []).forEach((ov) => {
    if (!ov || !Array.isArray(ov.pct)) return;
    ctx.save(); ctx.strokeStyle = resolveColor(ov.color || pal.accent, pal, o.doc); ctx.lineWidth = 1.2; ctx.beginPath(); let on = false;
    for (let i = 0; i < Math.min(ov.pct.length, layout.totalSlots); i += 1) { const y = layout.pctToY(ov.pct[i]); if (y == null) { on = false; continue; } if (!on) { ctx.moveTo(layout.slotToX(i), y); on = true; } else ctx.lineTo(layout.slotToX(i), y); }
    ctx.stroke(); ctx.restore();
  });

  // 5. 黄色均价线（含 0.8..1.2×close 异常守卫） + 6. 红绿跨零双段分时价格线
  if (!series.isPreOpenPlaceholder) {
    ctx.save();
    withCanvasAlpha(ctx, 0.9, () => {
      ctx.strokeStyle = pal.warn; ctx.lineWidth = compact ? 1.0 : 1.2; ctx.beginPath(); let on = false;
      for (let i = 0; i < layout.totalSlots; i += 1) { const y = layout.pctToY(series.avgPct[i]); if (y == null) { on = false; continue; } if (!on) { ctx.moveTo(layout.slotToX(i), y); on = true; } else ctx.lineTo(layout.slotToX(i), y); }
      ctx.stroke();
    });
    ctx.restore();
    const linePts = new Array(layout.totalSlots);
    for (let i = 0; i < layout.totalSlots; i += 1) linePts[i] = series.pct[i] == null ? null : { x: layout.slotToX(i), y: layout.pctToY(series.pct[i]), pct: series.pct[i] };
    const segs = splitZeroSegments(linePts, midY);
    strokeSegs(ctx, segs.up, pal.up, compact ? 1.4 : 1.6); strokeSegs(ctx, segs.down, pal.down, compact ? 1.4 : 1.6);
    if (series.filled === 1 && series.lastIdx >= 0 && linePts[series.lastIdx]) {
      const p0 = linePts[series.lastIdx];
      ctx.fillStyle = p0.pct >= 0 ? pal.up : pal.down; ctx.beginPath(); ctx.arc(p0.x, p0.y, 2, 0, Math.PI * 2); ctx.fill();
    }
  }
  if (!series.isMulti) {
    const preWait = series.filled === 0 || series.isPreOpenPlaceholder;
    const matchWait = !compact && !preWait && series.auction.length > 0 && series.filled <= 2 && series.maxVol > 0;
    const hint = preWait ? (compact ? (mr.w >= 48 ? '竞价中' : '') : (mr.w >= 180 ? '集合竞价中 (09:15–09:25)，09:30 开盘后绘制连续分时' : '')) : (matchWait && mr.w >= 180 ? '竞价已撮合，等待 09:30 连续开盘' : '');
    if (hint) withCanvasAlpha(ctx, 0.72, () => { ctx.fillStyle = pal.dim; ctx.font = compact ? '10px sans-serif' : '12px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(hint, mr.x + mr.w * 0.5, midY - 14); });
  }

  // 7. 左侧 09:15–09:25 三区集合竞价条 + 8. 副图 + 9. 右侧筹码 + 10. 买卖点 + 11. 轴与十字线
  if (layout.showAuction) drawCallAuction(ctx, layout, series.auction, bounds.preClose, pal);
  drawSubBands(ctx, layout, series, pal, o.crosshair && o.crosshair.slotIdx != null ? o.crosshair.slotIdx : series.lastIdx);
  if (o.showChips && o.chips && !compact) {
    const at = (o.crosshair && o.crosshair.slotIdx != null) ? o.crosshair.slotIdx : series.lastIdx;
    drawIntradayChips(ctx, layout, o.chips, at >= 0 ? series.close[at] : null, o.crosshair ? o.crosshair.slotIdx : null, pal);
  }
  if (Array.isArray(o.trades) && o.trades.length && !compact) {
    o.trades.forEach((tr) => {
      if (series.date && tr.date && String(tr.date).replace(/\D/g, '').slice(0, 8) !== series.date) return;
      const idx = tr.t ? series.times.indexOf(String(tr.t).slice(0, 5)) : -1; const y = layout.priceToY(tr.price); if (idx < 0 || y == null) return;
      const x = layout.slotToX(idx); const isBuy = String(tr.side || '').toUpperCase() === 'BUY'; const col = isBuy ? pal.up : pal.down;
      ctx.save(); ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1;
      if (tr.mode === 'paper') ctx.setLineDash([3, 2]);
      ctx.strokeRect(x - 8, y - 7, 16, 14); ctx.setLineDash([]);
      ctx.font = 'bold 10px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(isBuy ? 'B' : 'S', x, y + 0.5); ctx.restore();
    });
  }
  ctx.save(); ctx.font = '10px sans-serif'; ctx.textBaseline = 'middle';
  (compact ? [0, 2, 4] : [0, 1, 2, 3, 4]).forEach((step) => {
    const frac = step / 4; const y = pr.y + pr.h * frac; const pc = bounds.halfPct * (1 - 2 * frac);
    const pctTxt = (pc > 0 ? '+' : '') + pc.toFixed(2) + '%';
    ctx.fillStyle = pc > 0.001 ? pal.up : (pc < -0.001 ? pal.down : pal.dim);
    if (compact) {
      if (layout.padL >= 30) { ctx.textAlign = 'right'; ctx.fillText(pctTxt, layout.padL - 3, y); }
      else { ctx.textAlign = 'left'; ctx.fillText(pctTxt, pr.x + 3, step === 0 ? pr.y + 7 : (step === 4 ? pr.y + pr.h - 7 : y)); }
    } else {
      const ty = step === 0 ? pr.y + 4 : y;
      ctx.textAlign = 'right'; ctx.fillText((bounds.preClose * (1 + pc / 100)).toFixed(2), layout.padL - 6, ty);
      ctx.textAlign = 'left'; ctx.fillText(pctTxt, W - layout.padR + 6, ty);
    }
  });
  if (layout.showTimeAxis) {
    const ty = H - layout.padB - 2; ctx.fillStyle = pal.dim; ctx.textBaseline = 'bottom';
    if (layout.showAuction && layout.auctionRect && layout.auctionRect.w >= 54) { ctx.textAlign = 'center'; ctx.fillText(layout.auctionRect.w >= 86 ? '竞价 09:15-25' : '09:15-25', layout.auctionRect.x + layout.auctionRect.w * 0.5, ty); }
    if (series.days === 1) {
      (singleTicks || []).forEach(([s, lbl, al]) => { ctx.textAlign = al; ctx.fillText(lbl, layout.slotToX(s), ty); });
    } else {
      series.dayDates.forEach((d8, di) => { ctx.textAlign = 'center'; ctx.fillText(d8.length >= 8 ? (d8.slice(4, 6) + '-' + d8.slice(6, 8)) : d8, layout.slotToX(di * series.slotsPerDay + Math.floor(series.slotsPerDay / 2)), ty); });
    }
  }
  if (o.crosshair && o.crosshair.x != null && o.crosshair.y != null) {
    const ch = o.crosshair; ctx.setLineDash([4, 3]);
    withCanvasAlpha(ctx, 0.75, () => {
      ctx.strokeStyle = pal.dim; ctx.lineWidth = 1; line(ctx, ch.x, pr.y, ch.x, H - layout.timeH);
      if (ch.y >= pr.y && ch.y <= pr.y + pr.h) line(ctx, pr.x, ch.y, pr.x + pr.w, ch.y);
    });
    ctx.setLineDash([]);
    if (ch.slotIdx != null && series.pct[ch.slotIdx] != null) {
      ctx.fillStyle = series.pct[ch.slotIdx] >= 0 ? pal.up : pal.down;
      ctx.beginPath(); ctx.arc(layout.slotToX(ch.slotIdx), layout.pctToY(series.pct[ch.slotIdx]), 3, 0, Math.PI * 2); ctx.fill();
    }
  }
  ctx.restore();
  return { layout, series };
}

/** 持久化单例 Canvas 分时宿主（支持单图 / 分屏，零 HQChart / jQuery）。 */
export function createIntradayChart(containerEl, store, dataCache, callbacks) {
  const cb = callbacks || {}, doc = (containerEl && containerEl.ownerDocument) || (typeof document !== 'undefined' ? document : null);
  if (!containerEl || !doc) { const noop = () => {}; return { setData: noop, setVolDiff: noop, setChips: noop, setTrades: noop, setExtraLines: noop, setPreviewLine: noop, clearPreviewLine: noop, setHideCostPill: noop, setHelperHover: noop, clearSolo: noop, getSolo: () => null, getLastPrice: () => null, getRightAxisWidth: () => 56, applyTheme: noop, priceAtY: () => null, yOfPrice: () => null, resize: noop, repaint: noop, destroy: noop }; }
  const canvas = doc.createElement('canvas'); canvas.className = 'klv2-pane-canvas'; canvas.style.cssText = 'display:block;width:100%;height:100%;'; containerEl.appendChild(canvas);
  let pal = readPalette(doc), destroyed = false, inRepaint = false, curPayload = null, curOpts = {}, curVolDiff = null, curChips = null, curTrades = [], curExtraLines = [], curPreview = null, curCross = null, soloSub = null, lastRes = null, hoverLineId = null, hideCostPill = false;
  const stGet = () => (store && typeof store.get === 'function' ? store.get() : null);
  const hitTestHelper = (y) => {
    const lay = lastRes && lastRes.layout; if (!lay || y == null || !curExtraLines.length) return null;
    let best = null; let bestD = 8;
    curExtraLines.forEach((ln) => {
      const sp = helperLineSpec(ln, pal, doc, null); if (!sp || !sp.visible) return;
      const ly = lay.priceToY(sp.price); if (ly == null) return;
      const d = Math.abs(ly - y); if (d <= 7 && d < bestD) { bestD = d; best = { id: sp.id, kind: sp.kind, price: sp.price, y: ly, raw: ln }; }
    });
    return best;
  };
  const repaint = () => {
    if (destroyed || inRepaint) return;
    inRepaint = true;
    try {
      const st = stGet() || {}, cfgSub = st.settings?.tools?.intradaySub, subPanes = Array.isArray(curOpts.subPanes) ? curOpts.subPanes : (Array.isArray(cfgSub) ? cfgSub : ['vol']);
      if (soloSub && !subPanes.includes(soloSub)) soloSub = null;
      let dynPadT = curOpts.padT;
      if (dynPadT == null && !curOpts.compact && typeof containerEl.querySelector === 'function' && typeof canvas.getBoundingClientRect === 'function') {
        const hud = containerEl.querySelector('.klv2-hud');
        if (hud && !hud.hidden && typeof hud.getBoundingClientRect === 'function') {
          const hr = hud.getBoundingClientRect(), cr = canvas.getBoundingClientRect();
          if (hr.height > 0 && cr.height > 0 && hr.bottom > cr.top) dynPadT = Math.min(Math.round(cr.height * 0.36), Math.max(26, Math.ceil(hr.bottom - cr.top) + 6));
        }
      }
      lastRes = paintIntradayCanvas(canvas, curPayload, Object.assign({}, curOpts, dynPadT != null ? { padT: dynPadT } : {}, {
        doc, palette: pal, subPanes, soloSub, volDiff: curVolDiff || curOpts.volDiff || null, volDiffOn: st.volDiffOn !== false, chips: curChips,
        showChips: !!(curOpts.showChips || (st.settings && st.settings.tools && st.settings.tools.intradayChips)),
        trades: curTrades, extraLines: curExtraLines, previewLine: curPreview, hoverLineId, hideCostPill, crosshair: curCross,
      }));
      cb.onViewportChange?.();
    } finally {
      inRepaint = false;
    }
  };
  const emitCross = (x, y) => {
    if (!lastRes || !lastRes.layout || !lastRes.series) return;
    const { layout, series } = lastRes;
    if (layout.inAuctionX(x) && series.auction.length) {
      const n = series.auction.length, ai = Math.max(0, Math.min(n - 1, Math.round(((x - layout.auctionRect.x) / Math.max(1, layout.auctionRect.w)) * (n - 1))));
      const a = series.auction[ai]; curCross = { x: layout.auctionIndexToX(ai, n), y, auctionIdx: ai, slotIdx: null }; repaint();
      if (typeof cb.onCrosshair === 'function') cb.onCrosshair({ inAuction: true, auctionIdx: ai, time: String(a.t || '').slice(-8), date: series.date, price: a.price, pct: layout.preClose > 0 ? (a.price / layout.preClose - 1) * 100 : null, matched: a.matched != null ? a.matched : a.volume, unmatched: a.unmatched, unDir: a.un_dir, x, y });
      return;
    }
    const slot = layout.xToSlot(x);
    if (slot == null) { curCross = null; repaint(); if (typeof cb.onCrosshair === 'function') cb.onCrosshair(null); return; }
    curCross = { x: layout.slotToX(slot), y, slotIdx: slot, auctionIdx: null }; repaint();
    if (typeof cb.onCrosshair === 'function') {
      const vd = curVolDiff, td = vd && vd.cum ? vd.cum[slot] : null, bs = vd && vd.base ? vd.base[slot] : null;
      cb.onCrosshair({ inAuction: false, slotIdx: slot, time: series.times[slot] || '', date: series.dates[slot] || series.date, price: series.close[slot], pct: series.pct[slot], avg: series.avg[slot], volume: series.vol[slot], amount: series.amt[slot], cumAmt: series.cumAmt[slot], cumVol: series.cumVol[slot], cumAmtText: fmtCompactAmt(series.cumAmt[slot]), volDiffRatio: (td != null && bs > 0) ? (td / bs) : null, volDiffRatioText: ratioText(td, bs), volDiffDelta: vd && vd.diff ? vd.diff[slot] : null, volDiffUnit: vd ? vd.unit : 'amount', x, y });
    }
  };
  const onMove = (e) => {
    const r = canvas.getBoundingClientRect(); const x = e.clientX - r.left; const y = e.clientY - r.top;
    const hHit = hitTestHelper(y); const nextId = hHit ? hHit.id : null;
    if (nextId !== hoverLineId) { hoverLineId = nextId; cb.onHelperLineHover?.(hHit); }
    emitCross(x, y);
  };
  const onLeave = () => {
    const hadH = hoverLineId != null; hoverLineId = null;
    if (hadH) cb.onHelperLineHover?.(null);
    if (!curCross && !hadH) return;
    curCross = null; repaint(); if (typeof cb.onCrosshair === 'function') cb.onCrosshair(null);
  };
  const onPtrDown = (e) => {
    if (e.button !== 0 || typeof cb.onCostLinePointerDown !== 'function') return;
    const r = canvas.getBoundingClientRect(); const hHit = hitTestHelper(e.clientY - r.top);
    if (hHit && hHit.kind === 'cost' && cb.onCostLinePointerDown(e, hHit)) { e.preventDefault(); e.stopPropagation(); }
  };
  const onCtx = (e) => {
    e.preventDefault(); e.stopPropagation();
    const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, layout = lastRes && lastRes.layout, series = lastRes && lastRes.series, slot = layout ? layout.xToSlot(x) : null;
    if (typeof cb.onRightClick === 'function') cb.onRightClick({ price: layout ? layout.priceAtY(y) : null, x, y, clientX: e.clientX, clientY: e.clientY, time: (series && slot != null) ? (series.times[slot] || '') : '', event: e });
  };
  const onDbl = (e) => {
    const lay = lastRes && lastRes.layout; if (!lay || lay.compact || !lay.subRects) return;
    const r0 = canvas.getBoundingClientRect(), x = e.clientX - r0.left, y = e.clientY - r0.top;
    const hit = Object.keys(lay.subRects).find((k) => { const r = lay.subRects[k]; return r && x >= r.x && x <= r.x + r.w && y >= r.y - 4 && y <= r.y + r.h; });
    if (!hit) return;
    soloSub = soloSub === hit ? null : hit; e.preventDefault(); e.stopPropagation(); repaint();
  };
  canvas.addEventListener('pointerdown', onPtrDown); canvas.addEventListener('pointermove', onMove); canvas.addEventListener('pointerleave', onLeave); canvas.addEventListener('contextmenu', onCtx); canvas.addEventListener('dblclick', onDbl);
  let roRaf = 0;
  const scheduleRepaint = () => { if (roRaf || destroyed) return; roRaf = (typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 16))(() => { roRaf = 0; if (!destroyed) repaint(); }); };
  const ro = (typeof ResizeObserver === 'function') ? new ResizeObserver(scheduleRepaint) : null; if (ro) ro.observe(containerEl);
  const unsub = (store && typeof store.on === 'function') ? store.on(['volDiffOn', 'volDiffBase', 'settings'], () => { if (!destroyed) repaint(); }) : () => {};
  return {
    setData(payload, opts) { curPayload = payload; curOpts = Object.assign({}, curOpts, { emptyTitle: '', emptyText: '' }, opts || {}); if (!(opts && (opts.soft || opts.preserveCrosshair))) curCross = null; repaint(); },
    setVolDiff(volDiff) { curVolDiff = volDiff || null; repaint(); },
    setChips(vp, ticks) { curChips = (vp || ticks) ? { vp: vp || null, ticks: ticks || null } : null; repaint(); },
    setTrades(trades) { curTrades = Array.isArray(trades) ? trades : ((trades && Array.isArray(trades.points)) ? trades.points : []); repaint(); },
    setExtraLines(lines) { curExtraLines = Array.isArray(lines) ? lines : []; repaint(); },
    setPreviewLine(price, side, label) {
      const p = finite(price);
      const next = (p > 0) ? { price: p, side: side || 'preview', label: label || p.toFixed(2) } : null;
      if ((!curPreview && !next) || (curPreview && next && curPreview.price === next.price && curPreview.side === next.side && curPreview.label === next.label)) return;
      curPreview = next; repaint();
    },
    clearPreviewLine() { if (!curPreview) return; curPreview = null; repaint(); },
    setHideCostPill(on) { const n = !!on; if (hideCostPill === n) return; hideCostPill = n; repaint(); },
    setHelperHover(id) { const next = id || null; if (hoverLineId !== next) { hoverLineId = next; repaint(); } },
    getLastPrice() { const s = lastRes && lastRes.series; return (s && s.lastIdx >= 0 && s.close[s.lastIdx] > 0) ? s.close[s.lastIdx] : (s && s.preClose > 0 ? s.preClose : null); },
    getRightAxisWidth: () => (lastRes && lastRes.layout && Number.isFinite(lastRes.layout.padR) ? Math.ceil(lastRes.layout.padR) : 56),
    clearSolo() { if (soloSub != null) { soloSub = null; repaint(); } }, getSolo: () => soloSub, applyTheme() { pal = readPalette(doc); repaint(); },
    priceAtY: (y) => (lastRes && lastRes.layout ? lastRes.layout.priceAtY(y) : null), yOfPrice: (p) => (lastRes && lastRes.layout ? lastRes.layout.priceToY(p) : null), resize: repaint, repaint,
    destroy() {
      if (destroyed) return;
      destroyed = true; unsub(); if (roRaf && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(roRaf);
      if (ro) { try { ro.disconnect(); } catch (e) {} }
      canvas.removeEventListener('pointerdown', onPtrDown); canvas.removeEventListener('pointermove', onMove); canvas.removeEventListener('pointerleave', onLeave); canvas.removeEventListener('contextmenu', onCtx); canvas.removeEventListener('dblclick', onDbl);
      if (canvas.parentNode) canvas.parentNode.removeChild(canvas);
    },
  };
}
