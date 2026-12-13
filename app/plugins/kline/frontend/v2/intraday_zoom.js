/**
 * K线 v2 分时缩放与平移视窗数学算子、局部 Y 轴自适应、高密度分钟刻度与副图/背景辅助绘制（纯 ESM，零裸色值，Node 可导入）。
 */

import { volDiffAlphas, withCanvasAlpha } from './theme.js?v=0.9.72';
import { calcIntradayKDJ, calcMACD } from './indicators_calc.js?v=0.9.72';

const finite = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
const line = (ctx, x1, y1, x2, y2) => { ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); };
const fmtMD = (d8) => {
  const s = String(d8 || '').replace(/\D/g, '');
  return s.length >= 8 ? (s.slice(4, 6) + '-' + s.slice(6, 8)) : String(d8 || '');
};
const parseHM = (t) => {
  const m = /^(\d{1,2}):(\d{2})/.exec(String(t || '').trim());
  return m ? (Number(m[1]) * 60 + Number(m[2])) : null;
};

/** 判断视窗是否处于局部缩放态。 */
export function isZoomedView(view, totalSlots) {
  const n = Math.floor(Number(totalSlots) || 0);
  if (!view || n <= 2) return false;
  const s = finite(view.start), e = finite(view.end);
  if (s == null || e == null) return false;
  return s > 0 || e < n - 1;
}

/** 夹紧分时缩放区间至 [0, totalSlots - 1]，覆盖全区间时归一返回 null。 */
export function clampZoomView(view, totalSlots, minSpan = 24) {
  const n = Math.floor(Number(totalSlots) || 0);
  if (!view || n <= 2) return null;
  let s = finite(view.start), e = finite(view.end);
  if (s == null || e == null) return null;
  s = Math.round(s); e = Math.round(e);
  if (s > e) { const t = s; s = e; e = t; }
  const effMin = Math.min(n, Math.max(12, Math.round(Number(minSpan) || 24)));
  const count = e - s + 1;
  if (count >= n) return null;
  if (count < effMin) {
    const mid = (s + e) * 0.5;
    s = Math.round(mid - (effMin - 1) * 0.5);
    e = s + effMin - 1;
  }
  if (s < 0) { e -= s; s = 0; }
  if (e > n - 1) { s = Math.max(0, s - (e - (n - 1))); e = n - 1; }
  if (s <= 0 && e >= n - 1) return null;
  return { start: s, end: e };
}

/** 光标比例锚定平滑指数缩放（向上 deltaY < 0 放大至 minSpan，向下 deltaY > 0 缩小回全宽返回 null）。 */
export function zoomIntradayView(curView, totalSlots, deltaY, anchorFrac, minSpan = 24) {
  const n = Math.floor(Number(totalSlots) || 0);
  if (n <= 2) return null;
  const effMin = Math.min(n, Math.max(12, Math.round(Number(minSpan) || 24)));
  const base = isZoomedView(curView, n) ? (clampZoomView(curView, n, effMin) || { start: 0, end: n - 1 }) : { start: 0, end: n - 1 };
  const dy = finite(deltaY);
  if (!dy) return clampZoomView(base, n, effMin);
  const curCount = base.end - base.start + 1;
  if (dy > 0 && curCount >= n) return null;
  const clampedDy = Math.max(-360, Math.min(360, dy));
  let nextCount = Math.round(curCount * Math.exp(clampedDy * 0.0022));
  if (Math.abs(dy) >= 10) {
    if (dy < 0 && nextCount > curCount - 2) nextCount = curCount - 2;
    if (dy > 0 && nextCount < curCount + 2) nextCount = curCount + 2;
  }
  nextCount = Math.max(effMin, Math.min(n, nextCount));
  if (nextCount >= n) return null;
  const frac = Math.max(0, Math.min(1, finite(anchorFrac) != null ? Number(anchorFrac) : 0.5));
  const anchorSlot = base.start + frac * (base.end - base.start);
  const nextSpanIdx = nextCount - 1;
  let s = Math.round(anchorSlot - frac * nextSpanIdx);
  let e = s + nextSpanIdx;
  if (s < 0) { e -= s; s = 0; }
  if (e > n - 1) { s = Math.max(0, s - (e - (n - 1))); e = n - 1; }
  return clampZoomView({ start: s, end: e }, n, effMin);
}

/** 缩放态浮点槽位平滑平移（保留亚槽位余数 remainder，慢拖 1px 丝滑无跳帧）。 */
export function panIntradayView(curView, totalSlots, deltaSlotsFloat) {
  const n = Math.floor(Number(totalSlots) || 0);
  if (!isZoomedView(curView, n)) return { view: null, remainder: 0 };
  const s0 = Math.max(0, Math.min(n - 1, Math.round(Number(curView.start) || 0)));
  const e0 = Math.max(s0 + 1, Math.min(n - 1, Math.round(Number(curView.end) || 0)));
  if (s0 <= 0 && e0 >= n - 1) return { view: null, remainder: 0 };
  const d = finite(deltaSlotsFloat) || 0;
  const spanIdx = e0 - s0;
  const step = Math.trunc(d);
  let rem = d - step;
  if (step === 0) {
    if ((s0 <= 0 && rem < 0) || (e0 >= n - 1 && rem > 0)) rem = 0;
    return { view: { start: s0, end: e0 }, remainder: rem };
  }
  let s = s0 + step;
  if (s < 0) { s = 0; rem = 0; }
  if (s + spanIdx > n - 1) { s = (n - 1) - spanIdx; rem = 0; }
  return { view: { start: s, end: s + spanIdx }, remainder: rem };
}

/** 缩放窗口局部 Y 轴自适应（未缩放 100% 走原对称 bounds；缩放后扫描可见极值并留 12% 呼吸边距）。 */
export function computeZoomedBounds(series, view, baseBoundsFn, opts) {
  const o = opts || {};
  const base = typeof baseBoundsFn === 'function' ? baseBoundsFn(series, o) : null;
  if (!base || !series || !isZoomedView(view, series.totalSlots)) return base;
  const pre = base.preClose;
  const s = Math.max(0, Math.floor(Number(view.start) || 0));
  const e = Math.min(series.totalSlots - 1, Math.ceil(Number(view.end) || 0));
  let minP = Infinity, maxP = -Infinity, hits = 0;
  const touchP = (v) => {
    const p = finite(v);
    if (p != null && p > 0) {
      if (p < minP) minP = p;
      if (p > maxP) maxP = p;
      hits += 1;
    }
  };
  for (let i = s; i <= e; i += 1) {
    const c = finite(series.close?.[i]);
    if (c != null && c > 0) {
      touchP(c);
      touchP(series.high?.[i]);
      touchP(series.low?.[i]);
    }
    const av = finite(series.avg?.[i]);
    if (av != null && av > 0 && (c == null || (av >= c * 0.8 && av <= c * 1.2))) touchP(av);
  }
  if (Array.isArray(o.overlays)) {
    o.overlays.forEach((ov) => {
      const arr = ov && ov.pct;
      if (!Array.isArray(arr)) return;
      for (let i = s; i <= Math.min(e, arr.length - 1); i += 1) {
        const pc = finite(arr[i]);
        if (pc != null) touchP(pre * (1 + pc / 100));
      }
    });
  }
  if (!hits || !(minP <= maxP)) return base;
  const rawSpan = Math.max(0, maxP - minP);
  const minSpan = Math.max(pre * 0.003, 0.02);
  let lo = minP - rawSpan * 0.12;
  let hi = maxP + rawSpan * 0.12;
  if (hi - lo < minSpan) {
    const mid = (minP + maxP) * 0.5;
    lo = mid - minSpan * 0.5;
    hi = mid + minSpan * 0.5;
  }
  if (lo <= 0) {
    lo = Math.max(0.0001, minP * 0.5);
    hi = Math.max(hi, lo + minSpan);
  }
  const span = (hi - lo) * 0.5;
  const halfPct = (span / pre) * 100;
  return { preClose: pre, halfPct, lo, hi, span, asymmetric: true };
}

/** 缩放态高密度自适应分钟级 / 多日 X 轴刻度（4~8 个不重叠刻度，优先吸附 5/10/15/30/60m）。 */
export function computeZoomedTimeTicks(series, view, plotWidth) {
  const total = Math.max(2, Math.floor(Number(series && series.totalSlots) || 241));
  const spd = Math.max(2, Math.floor(Number(series && series.slotsPerDay) || total));
  const days = Math.max(1, Math.floor(Number(series && series.days) || 1));
  const times = Array.isArray(series && series.times) ? series.times : [];
  const dates = Array.isArray(series && series.dates) ? series.dates : [];
  const dayDates = Array.isArray(series && series.dayDates) ? series.dayDates : [];
  const vStart = Math.max(0, Math.min(total - 1, Math.floor(Number(view && view.start) || 0)));
  const vEnd = Math.max(vStart + 1, Math.min(total - 1, view && view.end != null ? Math.ceil(Number(view.end)) : (total - 1)));
  const span = Math.max(1, vEnd - vStart);
  const spanSlots = span + 1;
  const W = Math.max(160, finite(plotWidth) || 600);
  const alignOf = (idx) => {
    const f = (idx - vStart) / span;
    return f <= 0.04 ? 'left' : (f >= 0.96 ? 'right' : 'center');
  };
  const dividers = [];
  for (let d = 1; d < days; d += 1) {
    const dv = d * spd;
    if (dv >= vStart && dv <= vEnd) dividers.push(dv);
  }

  // 多日分时且可见跨度 > 1.4 天：显示各可见日的 MM-DD + 跨日分隔竖线
  if (days > 1 && spanSlots > spd * 1.4) {
    const out = [];
    const d0 = Math.floor(vStart / spd), d1 = Math.floor(vEnd / spd);
    let lastPx = -1e9;
    for (let d = d0; d <= d1; d += 1) {
      const ovS = Math.max(vStart, d * spd), ovE = Math.min(vEnd, (d + 1) * spd - 1);
      if (ovE <= ovS) continue;
      const mid = Math.round((ovS + ovE) * 0.5);
      const px = ((mid - vStart) / span) * W;
      if (px - lastPx < 48) continue;
      const lbl = fmtMD(dayDates[d] || dates[mid] || '');
      if (lbl) { out.push([mid, lbl, alignOf(mid)]); lastPx = px; }
    }
    out.dividers = dividers;
    out.mode = 'days';
    return out;
  }

  // 分钟级高密度刻度：优先吸附 5m / 10m / 15m / 30m / 60m 整点
  const isCn = !times.length || times[0] === '09:30';
  const minGapPx = days > 1 ? Math.min(82, W / 5.2) : Math.min(58, W / 5.5);
  const target = Math.max(4, Math.min(8, Math.round(W / (days > 1 ? 108 : 88))));
  const steps = [5, 10, 15, 30, 60];
  let best = null, bestScore = Infinity;

  for (let si = 0; si < steps.length; si += 1) {
    const st = steps[si];
    const picked = [];
    let lastPx = -1e9;
    for (let i = vStart; i <= vEnd; i += 1) {
      const inDay = i % spd;
      const hm = parseHM(times[i]);
      if (hm == null) continue;
      const match = (st === 60 && isCn) ? (inDay % 60 === 0) : (hm % st === 0);
      if (!match) continue;
      const px = ((i - vStart) / span) * W;
      if (px - lastPx < minGapPx) continue;
      picked.push(i);
      lastPx = px;
    }
    if (!picked.length) continue;
    const cnt = picked.length;
    const penalty = cnt < 4 ? (4 - cnt) * 3.5 : (cnt > 8 ? (cnt - 8) * 3 : 0);
    const score = penalty + Math.abs(cnt - target) + si * 0.05;
    if (score < bestScore) { bestScore = score; best = picked; }
    if (cnt >= 4 && cnt <= 8) break;
  }

  if (!best || best.length < 3) {
    best = [];
    const nTicks = Math.max(4, Math.min(6, Math.floor(W / 96)));
    for (let k = 0; k < nTicks; k += 1) {
      const idx = vStart + Math.round((span * k) / Math.max(1, nTicks - 1));
      if (!best.includes(idx)) best.push(idx);
    }
  }

  let prevDay = -1;
  const out = best.map((idx) => {
    const dIdx = Math.floor(idx / spd);
    const tTxt = String(times[idx] || '');
    let lbl = tTxt;
    if (days > 1 && dIdx !== prevDay) {
      const md = fmtMD(dates[idx] || dayDates[dIdx] || '');
      if (md) lbl = md + ' ' + tTxt;
      prevDay = dIdx;
    }
    return [idx, lbl, alignOf(idx)];
  });
  out.dividers = dividers;
  out.mode = 'minutes';
  return out;
}

function tracePill(ctx, x, y, w, h, r) {
  const rad = Math.max(0, Math.min(r, w * 0.5, h * 0.5));
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad);
  ctx.quadraticCurveTo(x, y, x + rad, y);
  ctx.closePath();
}

/** 兼容无 ctx.clip 极简 Mock Canvas 的安全矩形裁剪。 */
export function clipPlotRect(ctx, x, y, w, h) {
  if (!ctx || typeof ctx.clip !== 'function') return;
  ctx.beginPath();
  if (typeof ctx.rect === 'function') ctx.rect(x, y, w, h);
  else {
    ctx.moveTo(x, y); ctx.lineTo(x + w, y);
    ctx.lineTo(x + w, y + h); ctx.lineTo(x, y + h);
    ctx.closePath();
  }
  ctx.clip();
}

/** 右上角轻量缩放状态胶囊（点击可一键复位全览，仅用 pal 语义色）。 */
export function drawZoomBadge(ctx, layout, series, view, pal) {
  if (!ctx || !layout || layout.compact || !series || !pal || !isZoomedView(view, layout.totalSlots)) return null;
  const mr = layout.mainRect;
  if (!mr || mr.w < 140 || mr.h < 36) return null;
  const spd = Math.max(2, series.slotsPerDay || layout.totalSlots);
  const s = Math.max(0, Math.min(series.totalSlots - 1, view.start));
  const e = Math.max(s, Math.min(series.totalSlots - 1, view.end));
  const t0 = String(series.times?.[s] || ''), t1 = String(series.times?.[e] || '');
  let rangeTxt = `${t0}–${t1}`;
  if (series.days > 1) {
    const d0 = fmtMD(series.dates?.[s] || series.dayDates?.[Math.floor(s / spd)] || '');
    const d1 = fmtMD(series.dates?.[e] || series.dayDates?.[Math.floor(e / spd)] || '');
    if (d0 && d1 && d0 !== d1) rangeTxt = `${d0} ${t0}–${d1} ${t1}`;
    else if (d0) rangeTxt = `${d0} ${t0}–${t1}`;
  }
  const label = mr.w >= 320 ? `🔍 ${rangeTxt} · 双击/点击还原` : `🔍 ${rangeTxt} · 还原`;
  ctx.save();
  ctx.font = '11px sans-serif';
  const tw = ctx.measureText ? ctx.measureText(label).width : label.length * 7;
  const bw = Math.min(mr.w - 12, Math.ceil(tw + 16)), bh = 20;
  const bx = mr.x + mr.w - bw - 8, by = mr.y + 6;
  withCanvasAlpha(ctx, 0.88, () => {
    ctx.fillStyle = pal.card2 || pal.card || pal.bg;
    tracePill(ctx, bx, by, bw, bh, 10);
    ctx.fill();
  });
  withCanvasAlpha(ctx, 0.55, () => {
    ctx.strokeStyle = pal.accent || pal.line;
    ctx.lineWidth = 1;
    tracePill(ctx, bx, by, bw, bh, 10);
    ctx.stroke();
  });
  withCanvasAlpha(ctx, 0.94, () => {
    ctx.fillStyle = pal.accent || pal.fg;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(label, bx + bw * 0.5, by + bh * 0.5 + 0.5);
  });
  ctx.restore();
  return { x: bx, y: by, w: bw, h: bh };
}

/** 分时同刻量比对比背景板。 */
export function drawVolDiffBackdrop(ctx, layout, volDiff, pal, compact) {
  if (!volDiff || !volDiff.valid || !Array.isArray(volDiff.diff)) return;
  const alphas = volDiffAlphas(pal.mode), diff = volDiff.diff;
  const n = Math.min(diff.length, layout.totalSlots);
  let first = -1, last = -1, hasUp = false, hasDn = false;
  for (let i = 0; i < n; i += 1) {
    const v = finite(diff[i]);
    if (v == null) continue;
    if (first < 0) first = i;
    last = i;
    if (v > 0) hasUp = true;
    if (v < 0) hasDn = true;
  }
  if (first < 0 || last <= first || last < 2) return;
  const maxAbs = Math.max(finite(volDiff.maxAbs) || 0, (last < 15 && finite(volDiff.lastBase) > 0) ? volDiff.lastBase * 0.05 : 0);
  if (!(maxAbs > 0)) return;
  const { midY, priceRect } = layout, halfH = priceRect.h * 0.5;
  const yOfDiff = (v) => midY - Math.max(-1, Math.min(1, v / maxAbs)) * halfH;
  const i0 = layout.isZoomed ? Math.max(first, layout.viewStart - 1) : first;
  const i1 = layout.isZoomed ? Math.min(last, layout.viewEnd + 1) : last;
  if (i1 <= i0) return;
  const paintSide = (isUp) => {
    const col = isUp ? pal.up : pal.down, clamp = (v) => (isUp ? Math.max(0, v) : Math.min(0, v));
    const traceArea = () => {
      ctx.beginPath(); ctx.moveTo(layout.slotToX(i0), midY);
      for (let i = i0; i <= i1; i += 1) { const v = finite(diff[i]); if (v != null) ctx.lineTo(layout.slotToX(i), yOfDiff(clamp(v))); }
      ctx.lineTo(layout.slotToX(i1), midY); ctx.closePath();
    };
    if (compact) { withCanvasAlpha(ctx, alphas.cell, () => { ctx.fillStyle = col; traceArea(); ctx.fill(); }); return; }
    const edgeY = isUp ? priceRect.y : (priceRect.y + priceRect.h);
    const fadeA = Math.max(0, Math.min(1, (alphas.peak - alphas.mid) / Math.max(0.01, 1 - alphas.mid)));
    withCanvasAlpha(ctx, alphas.mid, () => { ctx.fillStyle = col; traceArea(); ctx.fill(); });
    withCanvasAlpha(ctx, fadeA, () => { const g = ctx.createLinearGradient(0, edgeY, 0, midY); g.addColorStop(0, col); g.addColorStop(1, 'transparent'); ctx.fillStyle = g; traceArea(); ctx.fill(); });
    withCanvasAlpha(ctx, alphas.stroke, () => {
      ctx.strokeStyle = col; ctx.lineWidth = 1; ctx.beginPath(); let on = false;
      for (let i = i0; i <= i1; i += 1) {
        const v = finite(diff[i]);
        if (v == null) { on = false; continue; }
        const x = layout.slotToX(i), y = yOfDiff(clamp(v));
        if (!on) { ctx.moveTo(x, y); on = true; } else ctx.lineTo(x, y);
      }
      ctx.stroke();
    });
  };
  if (hasUp) paintSide(true);
  if (hasDn) paintSide(false);
  if (!compact && layout.w >= 420) {
    withCanvasAlpha(ctx, 0.45, () => {
      ctx.fillStyle = pal.dim; ctx.font = '10px sans-serif'; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      const lx = layout.mainRect.x + layout.mainRect.w - 6;
      ctx.fillText('+放量', lx, midY - 9); ctx.fillText('-缩量', lx, midY + 9);
    });
  }
}

/** 左侧 09:15–09:25 三区集合竞价条。 */
export function drawCallAuction(ctx, layout, auction, preClose, pal) {
  const az = layout.auctionZones; if (!az) return;
  withCanvasAlpha(ctx, pal.isDark ? 0.04 : 0.03, () => { ctx.fillStyle = pal.fg; ctx.fillRect(az.price.x, az.price.y, az.price.w, az.price.h); });
  withCanvasAlpha(ctx, 0.6, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, az.price.x + az.price.w + 2, az.price.y, az.price.x + az.price.w + 2, az.volBand.y + az.volBand.h); });
  if (!auction || !auction.length) {
    withCanvasAlpha(ctx, 0.65, () => { ctx.fillStyle = pal.dim; ctx.font = '10px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText('该日无竞价数据', az.price.x + az.price.w * 0.5, az.price.y + Math.min(24, az.price.h * 0.25)); });
    return;
  }
  const n = auction.length;
  ctx.save();
  if (layout.isZoomed) clipPlotRect(ctx, az.price.x, az.price.y, az.price.w, az.price.h);
  ctx.strokeStyle = pal.fg; ctx.lineWidth = 1.1; ctx.setLineDash([2, 2]); ctx.beginPath();
  for (let i = 0; i < n; i += 1) { const y = layout.priceToY(auction[i].price); if (y != null) { if (i === 0) ctx.moveTo(layout.auctionIndexToX(i, n), y); else ctx.lineTo(layout.auctionIndexToX(i, n), y); } }
  ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle = pal.fg;
  for (let i = 0; i < n; i += 1) { const y = layout.priceToY(auction[i].price); if (y != null) { ctx.beginPath(); ctx.arc(layout.auctionIndexToX(i, n), y, 1.5, 0, Math.PI * 2); ctx.fill(); } }
  ctx.restore();
  let maxSum = 0;
  auction.forEach((a) => { const s = Math.max(0, finite(a.matched != null ? a.matched : a.volume) || 0) + Math.max(0, finite(a.unmatched) || 0); if (s > maxSum) maxSum = s; });
  if (!(maxSum > 0)) return;
  const vb = az.volBand, bw = Math.max(1, Math.min(3, ((vb.w - 4) / Math.max(n, 1)) * 0.72)), botY = vb.y + vb.h;
  for (let i = 0; i < n; i += 1) {
    const a = auction[i], x = layout.auctionIndexToX(i, n);
    const m = Math.max(0, finite(a.matched != null ? a.matched : a.volume) || 0), u = Math.max(0, finite(a.unmatched) || 0);
    const col = a.un_dir === 1 ? pal.up : (a.un_dir === -1 ? pal.down : (u > 0 ? pal.dim : (a.price >= preClose ? pal.up : pal.down)));
    if (m > 0) { const mh = Math.max(1, (m / maxSum) * vb.h); withCanvasAlpha(ctx, 0.82, () => { ctx.fillStyle = col; ctx.fillRect(x - bw * 0.5, botY - mh, bw, mh); }); }
    if (u > 0) { const uh = Math.max(1, (u / maxSum) * vb.h); withCanvasAlpha(ctx, 0.72, () => { ctx.fillStyle = col; ctx.fillRect(x - bw * 0.5, vb.y, bw, uh); }); }
  }
}

/** 分时副图带（vol / macd / kdj），支持缩放态可见区间自适应柱宽（<=14px）、局部极值归一与安全裁剪。 */
export function drawSubBands(ctx, layout, series, pal, hoverSlot) {
  const { subRects, totalSlots, isZoomed } = layout;
  const vStart = isZoomed ? layout.viewStart : 0, vEnd = isZoomed ? layout.viewEnd : (totalSlots - 1);
  const visCount = Math.max(1, vEnd - vStart + 1);
  const bw = Math.min(14, Math.max(1, (layout.mainRect.w / visCount) * 0.64));
  const drawLeg = (key, x, y, items) => withCanvasAlpha(ctx, 0.88, () => {
    const list = (!layout.compact && layout.soloSub === key) ? items.concat([['[双击还原]', pal.accent]]) : items;
    ctx.font = '10px sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; let cx = x;
    list.forEach(([txt, col]) => { if (!txt) return; ctx.fillStyle = col; ctx.fillText(txt, cx, y); cx += (ctx.measureText ? ctx.measureText(txt).width : txt.length * 6) + 7; });
  });
  let fallbackSlot = series.lastIdx;
  if (isZoomed && (fallbackSlot < vStart || fallbackSlot > vEnd)) {
    for (let i = vEnd; i >= vStart; i -= 1) { if (series.close[i] != null) { fallbackSlot = i; break; } }
  }
  const atSlot = (hoverSlot != null && series.close[hoverSlot] != null) ? hoverSlot : fallbackSlot;

  if (subRects.vol) {
    const r = subRects.vol, topH = (!layout.compact && r.h >= 28) ? 13 : 0, py = r.y + topH, ph = Math.max(8, r.h - topH);
    withCanvasAlpha(ctx, 0.7, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, layout.priceRect.x, r.y - 2, r.x + r.w, r.y - 2); });
    const src = series.maxAmt > 0 ? series.amt : series.vol;
    const winSlice = isZoomed ? src.slice(vStart, vEnd + 1).filter((v) => v > 0) : null;
    const pos = (winSlice && winSlice.length ? winSlice : src.filter((v) => v > 0)).sort((a, b) => a - b);
    const maxV = pos.length ? pos[pos.length - 1] : 0, p95 = pos.length ? pos[Math.min(pos.length - 1, Math.floor(pos.length * 0.95))] : 0;
    const norm = Math.max(p95, maxV * 0.25) || 1;
    let prevC = series.preClose, atCol = pal.dim;
    for (let i = 0; i < vStart; i += 1) { if (series.close[i] != null) prevC = series.close[i]; }
    if (isZoomed) { ctx.save(); clipPlotRect(ctx, r.x, r.y, r.w, r.h); }
    for (let i = vStart; i <= vEnd; i += 1) {
      const c = series.close[i];
      if (c != null) {
        const col = c >= prevC ? pal.up : pal.down;
        if (i === atSlot) atCol = col;
        if (src[i] > 0) {
          const bh = Math.max(1, Math.min(ph, (src[i] / norm) * ph));
          withCanvasAlpha(ctx, 0.82, () => { ctx.fillStyle = col; ctx.fillRect(layout.slotToX(i) - bw * 0.5, py + ph - bh, bw, bh); });
        }
        prevC = c;
      }
    }
    if (isZoomed) ctx.restore();
    if (!layout.compact && r.w >= 140) {
      const av = atSlot >= 0 ? finite(src[atSlot]) : null;
      const vt = av == null ? '' : (series.maxAmt > 0 ? (av >= 1e8 ? (av / 1e8).toFixed(2) + '亿' : (av >= 1e4 ? (av / 1e4).toFixed(1) + '万' : Math.round(av) + '')) : (Math.round(av / 100) + '手'));
      drawLeg('vol', r.x + 4, r.y + 1, [['成交量', pal.dim], [vt, atCol]]);
    }
  }

  const contBars = [], contIdx = [];
  for (let i = 0; i < totalSlots; i += 1) {
    if (series.close[i] != null) {
      const c = series.close[i], hi = finite(series.high?.[i]), lo = finite(series.low?.[i]);
      contBars.push({ open: c, high: hi ?? c, low: lo ?? c, close: c, time: i });
      contIdx.push(i);
    }
  }
  let atK = contIdx.indexOf(atSlot);
  if (atK < 0) atK = contIdx.length - 1;
  const oscLine = (vals, yMap, col, lw) => {
    ctx.strokeStyle = col; ctx.lineWidth = lw || 1; ctx.beginPath(); let on = false;
    for (let k = 0; k < vals.length; k += 1) {
      const idx = contIdx[k];
      if (isZoomed && (idx < vStart - 1 || idx > vEnd + 1)) { on = false; continue; }
      const v = finite(vals[k]);
      if (v == null) { on = false; continue; }
      const x = layout.slotToX(idx), y = yMap(v);
      if (!on) { ctx.moveTo(x, y); on = true; } else ctx.lineTo(x, y);
    }
    ctx.stroke();
  };
  const fmtV = (v, d) => (finite(v) == null ? '—' : Number(v).toFixed(d));

  if (subRects.macd && contBars.length > 1) {
    const r = subRects.macd, topH = (!layout.compact && r.h >= 28) ? 13 : 0, py = r.y + topH, ph = Math.max(10, r.h - topH);
    const m = calcMACD(contBars);
    withCanvasAlpha(ctx, 0.55, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, layout.priceRect.x, r.y - 2, r.x + r.w, r.y - 2); });
    let maxA = 0, visHits = 0;
    for (let k = 0; k < contIdx.length; k += 1) {
      if (isZoomed && (contIdx[k] < vStart || contIdx[k] > vEnd)) continue;
      [m.dif[k], m.dea[k], m.hist[k]].forEach((v) => { if (v != null && Number.isFinite(v)) { visHits += 1; if (Math.abs(v) > maxA) maxA = Math.abs(v); } });
    }
    if (!visHits) m.dif.concat(m.dea, m.hist).forEach((v) => { if (v != null && Math.abs(v) > maxA) maxA = Math.abs(v); });
    maxA = Math.max(0.001, maxA);
    const yM = (v) => py + ph * 0.5 - (v / (maxA * 1.1)) * (ph * 0.48), y0 = yM(0);
    if (isZoomed) { ctx.save(); clipPlotRect(ctx, r.x, r.y, r.w, r.h); }
    withCanvasAlpha(ctx, 0.5, () => { ctx.strokeStyle = pal.line; line(ctx, r.x, y0, r.x + r.w, y0); });
    for (let k = 0; k < m.hist.length; k += 1) {
      const idx = contIdx[k];
      if (isZoomed && (idx < vStart || idx > vEnd)) continue;
      const v = finite(m.hist[k]); if (v == null) continue;
      const y = yM(v);
      withCanvasAlpha(ctx, 0.78, () => { ctx.fillStyle = v >= 0 ? pal.up : pal.down; ctx.fillRect(layout.slotToX(idx) - bw * 0.4, Math.min(y, y0), Math.max(1, bw * 0.8), Math.max(1, Math.abs(y - y0))); });
    }
    oscLine(m.dif, yM, pal.accent, 1); oscLine(m.dea, yM, pal.warn, 1);
    if (isZoomed) ctx.restore();
    if (!layout.compact && atK >= 0) {
      const hv = finite(m.hist[atK]);
      drawLeg('macd', r.x + 4, r.y + 1, [['MACD', pal.dim], ['DIF ' + fmtV(m.dif[atK], 2), pal.accent], ['DEA ' + fmtV(m.dea[atK], 2), pal.warn], ['柱 ' + fmtV(hv, 2), (hv != null && hv < 0) ? pal.down : pal.up]]);
    }
  }

  if (subRects.kdj && contBars.length > 0) {
    const r = subRects.kdj, topH = (!layout.compact && r.h >= 28) ? 13 : 0, py = r.y + topH, ph = Math.max(10, r.h - topH);
    const kd = calcIntradayKDJ(contBars);
    withCanvasAlpha(ctx, 0.55, () => { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; line(ctx, layout.priceRect.x, r.y - 2, r.x + r.w, r.y - 2); });
    let loK = 0, hiK = 100;
    for (let k = 0; k < kd.j.length; k += 1) {
      if (isZoomed && (contIdx[k] < vStart || contIdx[k] > vEnd)) continue;
      const v = kd.j[k];
      if (v != null) { if (v < loK) loK = v; if (v > hiK) hiK = v; }
    }
    loK = Math.max(-25, loK < 0 ? loK - 4 : 0); hiK = Math.min(125, hiK > 100 ? hiK + 4 : 100);
    const yK = (v) => py + ((hiK - Math.max(loK, Math.min(hiK, v))) / Math.max(1, hiK - loK)) * ph;
    [20, 50, 80].forEach((lv) => {
      const yv = yK(lv);
      withCanvasAlpha(ctx, lv === 50 ? 0.28 : 0.4, () => { ctx.strokeStyle = pal.dim; ctx.setLineDash([3, 3]); line(ctx, r.x, yv, r.x + r.w, yv); ctx.setLineDash([]); });
      if (!layout.compact && layout.padR >= 24 && (ph >= 34 || lv !== 50)) {
        withCanvasAlpha(ctx, 0.65, () => { ctx.fillStyle = pal.dim; ctx.font = '9px sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(String(lv), r.x + r.w + 6, yv); });
      }
    });
    if (isZoomed) { ctx.save(); clipPlotRect(ctx, r.x, r.y, r.w, r.h); }
    oscLine(kd.k, yK, pal.fg, 1.1); oscLine(kd.d, yK, pal.warn, 1.1); oscLine(kd.j, yK, pal.signalMain, 1.2);
    if (isZoomed) ctx.restore();
    if (!layout.compact && atK >= 0) drawLeg('kdj', r.x + 4, r.y + 1, [['KDJ(9,3,3)', pal.dim], ['K ' + fmtV(kd.k[atK], 1), pal.fg], ['D ' + fmtV(kd.d[atK], 1), pal.warn], ['J ' + fmtV(kd.j[atK], 1), pal.signalMain]]);
  }
}

/** 分时空状态居中提示。 */
export function drawEmptyState(ctx, W, H, pal, o) {
  const title = String(o.emptyTitle || '').trim(), body = String(o.emptyText || (title ? '' : '暂无分时数据')).trim();
  const cx = W * 0.5, cy = Math.max((finite(o.padT) || (o.compact ? 8 : 44)) + 28, H * 0.5);
  ctx.save(); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  if (o.compact) { ctx.fillStyle = pal.dim; ctx.font = '11px sans-serif'; ctx.fillText(title || body || '暂无分时数据', cx, H * 0.5); ctx.restore(); return; }
  const maxW = Math.max(120, W - 48), lines = []; ctx.font = '11px sans-serif';
  body.split('\n').forEach((seg) => {
    let cur = '';
    for (const ch of seg) {
      const nxt = cur + ch;
      if (cur && (ctx.measureText ? ctx.measureText(nxt).width : nxt.length * 11) > maxW) { lines.push(cur); cur = ch; } else cur = nxt;
    }
    if (cur) lines.push(cur);
  });
  let y = cy - ((title ? 22 : 0) + lines.length * 17) * 0.5;
  if (title) { ctx.font = '600 13px sans-serif'; ctx.fillStyle = pal.fg; withCanvasAlpha(ctx, 0.86, () => ctx.fillText(title, cx, y + 8)); y += 22; }
  ctx.font = '11px sans-serif'; ctx.fillStyle = pal.dim; lines.forEach((ln) => { ctx.fillText(ln, cx, y + 7); y += 17; });
  ctx.restore();
}

/** 分时买卖点 B/S 标记绘制（兼容单日与多日缩放视窗）。 */
export function drawIntradayTrades(ctx, layout, series, trades, pal) {
  if (!Array.isArray(trades) || !trades.length || layout.compact) return;
  const pr = layout.priceRect;
  trades.forEach((tr) => {
    const d8 = tr.date ? String(tr.date).replace(/\D/g, '').slice(0, 8) : '';
    if (!series.isMulti && series.date && d8 && d8 !== series.date) return;
    const hm = tr.t ? String(tr.t).slice(0, 5) : '';
    let idx = -1;
    if (hm) {
      if (series.isMulti && d8) { for (let k = 0; k < series.totalSlots; k += 1) { if (series.dates[k] === d8 && series.times[k] === hm) { idx = k; break; } } }
      else idx = series.times.indexOf(hm);
    }
    const y = layout.priceToY(tr.price);
    if (idx < layout.viewStart || idx > layout.viewEnd || y == null || y < pr.y || y > pr.y + pr.h) return;
    const x = layout.slotToX(idx), isBuy = String(tr.side || '').toUpperCase() === 'BUY', col = isBuy ? pal.up : pal.down;
    ctx.save(); ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1;
    if (tr.mode === 'paper') ctx.setLineDash([3, 2]);
    ctx.strokeRect(x - 8, y - 7, 16, 14); ctx.setLineDash([]);
    ctx.font = 'bold 10px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(isBuy ? 'B' : 'S', x, y + 0.5); ctx.restore();
  });
}
