// ============================================================================
// 多指数龙队穿透率 · 3×3 同步矩阵 & 主交易日历纯计算与渲染模块
// 仅相对导入同目录 format.js；零裸色值；浏览器与 Node jsdom 双通。
// ============================================================================

import { esc, num, fmtNum, pct, pp, clsSign, code6 } from './format.js';

export const MIN_ZOOM_DAYS = 15;

export const MATRIX_SVG = {
  W: 420,
  H: 156,
  PAD_L: 40,
  PAD_R: 42,
  PAD_T: 10,
  PAD_B: 20,
};

export const SINGLE_SVG = {
  W: 860,
  H_MAIN: 250,
  H_L2: 58,
  PAD_L: 50,
  PAD_R: 54,
  PAD_T: 16,
  PAD_B: 26,
};

export const GRADE_META = {
  A: { label: 'A官档', cls: 'dp-grade-a' },
  B: { label: 'B双官', cls: 'dp-grade-b' },
  C: { label: 'C季报+日更', cls: 'dp-grade-c' },
};

export function fmtPctPlain(v, d = 2, empty = '—') {
  const n = num(v);
  return n === null ? empty : n.toFixed(d) + '%';
}

export function fmtYi(v, d = 1, empty = '—') {
  const n = num(v);
  return n === null ? empty : n.toFixed(d) + '亿';
}

export function fmtSignedYi(v, d = 2, empty = '—') {
  const n = num(v);
  if (n === null) return empty;
  return (n > 0 ? '+' : '') + n.toFixed(d) + '亿';
}

export function signCls(v) {
  return clsSign(v, 'dp-up', 'dp-down');
}

export function gradeBadge(grade) {
  const g = String(grade || 'A').toUpperCase().slice(0, 1);
  const meta = GRADE_META[g] || GRADE_META.A;
  return '<span class="dp-grade ' + meta.cls + '">' + esc(meta.label) + '</span>';
}

export function isGradeCIndex(idxId, idxObj) {
  const grade = String((idxObj && idxObj.precision_grade) || 'A').toUpperCase();
  return grade === 'C';
}

export function pickSeriesVal(pt, caliber) {
  if (!pt) return null;
  if (caliber === 'alt') return num(pt.p_alt);
  if (caliber === 'sh') return num(pt.p_sh);
  return num(pt.p);
}

export function normalizeStyleBreakdown(raw) {
  if (!raw) return [];
  if (Array.isArray(raw)) {
    return raw.map((x) => ({
      name: x.name || x.label || x.style || '—',
      share: num(x.share_pct != null ? x.share_pct : (x.pct != null ? x.pct : x.weight_pct)),
      aum: num(x.aum_yi != null ? x.aum_yi : x.aum),
      chg5d: num(x.chg_5d_yi != null ? x.chg_5d_yi : (x.flow_5d_yi != null ? x.flow_5d_yi : x.chg_5d)),
      chg1d: num(x.chg_1d_yi != null ? x.chg_1d_yi : x.chg_1d),
    }));
  }
  if (typeof raw === 'object') {
    return Object.entries(raw).map(([k, v]) => {
      const o = (v && typeof v === 'object') ? v : {};
      return {
        name: o.name || o.label || k,
        share: num(o.share_pct != null ? o.share_pct : (o.pct != null ? o.pct : o.weight_pct)),
        aum: num(o.aum_yi != null ? o.aum_yi : o.aum),
        chg5d: num(o.chg_5d_yi != null ? o.chg_5d_yi : (o.flow_5d_yi != null ? o.flow_5d_yi : o.chg_5d)),
        chg1d: num(o.chg_1d_yi != null ? o.chg_1d_yi : o.chg_1d),
      };
    });
  }
  return [];
}

/**
 * 构建全指数并集升序主交易日历 masterDates，并为每个指数建立 O(1) 日期映射与有序点列。
 */
export function buildMasterCalendar(indices, order) {
  const dateSet = new Set();
  const indexMaps = Object.create(null);
  const ids = Array.isArray(order) && order.length ? order : Object.keys(indices || {});

  ids.forEach((id) => {
    const it = indices && indices[id];
    const raw = (it && Array.isArray(it.series)) ? it.series : [];
    const sorted = raw
      .filter((pt) => pt && pt.d)
      .slice()
      .sort((a, b) => String(a.d).localeCompare(String(b.d)));
    const byDate = new Map();
    const prevByDate = new Map();
    let prev = null;
    sorted.forEach((pt) => {
      const dt = String(pt.d);
      dateSet.add(dt);
      byDate.set(dt, pt);
      if (prev) prevByDate.set(dt, prev);
      prev = pt;
    });
    indexMaps[id] = { byDate, prevByDate, sorted };
  });

  const dates = Array.from(dateSet).sort((a, b) => a.localeCompare(b));
  return { dates, indexMaps };
}

export function clampWindow(start, end, total, minDays = MIN_ZOOM_DAYS) {
  if (total <= 0) return { start: 0, end: 0 };
  const minSpan = Math.min(total, Math.max(1, minDays));
  let s = Math.round(start);
  let e = Math.round(end);
  if (s > e) { const t = s; s = e; e = t; }
  if (e - s + 1 < minSpan) {
    const mid = Math.round((s + e) / 2);
    s = mid - Math.floor((minSpan - 1) / 2);
    e = s + minSpan - 1;
  }
  if (s < 0) {
    e -= s;
    s = 0;
  }
  if (e > total - 1) {
    const over = e - (total - 1);
    s = Math.max(0, s - over);
    e = total - 1;
  }
  return { start: s, end: e };
}

export function computePresetWindow(total, rangeId, rangeSpecs) {
  if (total <= 0) return { start: 0, end: 0 };
  const spec = (rangeSpecs || []).find((r) => r.id === rangeId);
  if (!spec || !spec.days || total <= spec.days) {
    return { start: 0, end: total - 1 };
  }
  return { start: Math.max(0, total - spec.days), end: total - 1 };
}

export function zoomWindowAt(start, end, total, frac, factor, minDays = MIN_ZOOM_DAYS) {
  if (total <= 1) return { start: 0, end: Math.max(0, total - 1) };
  const span = Math.max(1, end - start + 1);
  const f = Math.max(0, Math.min(1, Number.isFinite(frac) ? frac : 0.5));
  const minSpan = Math.min(total, Math.max(1, minDays));
  let newSpan = Math.round(span * factor);
  if (factor < 1 && newSpan >= span) newSpan = span - 1;
  if (factor > 1 && newSpan <= span) newSpan = span + 1;
  newSpan = Math.max(minSpan, Math.min(total, newSpan));
  const center = start + f * (span - 1);
  const newStart = Math.round(center - f * (newSpan - 1));
  const newEnd = newStart + newSpan - 1;
  return clampWindow(newStart, newEnd, total, minDays);
}

/**
 * 右键从右往左拉动缩小视图：根据拖动占比 dragFrac 平滑扩大时间窗口，拉幅 ≥65% 直接恢复全量视角。
 */
export function zoomOutWindowByDrag(start, end, total, midFrac, dragFrac, minDays = MIN_ZOOM_DAYS) {
  if (total <= 1) return { start: 0, end: Math.max(0, total - 1), isFull: true };
  if (start <= 0 && end >= total - 1) {
    return { start: 0, end: total - 1, isFull: true };
  }
  const f = Math.max(0, Math.min(1, Number.isFinite(dragFrac) ? dragFrac : 0.25));
  if (f >= 0.65) {
    return { start: 0, end: total - 1, isFull: true };
  }
  const factor = 1.35 + f * 2.8;
  const next = zoomWindowAt(start, end, total, midFrac, factor, minDays);
  return {
    start: next.start,
    end: next.end,
    isFull: next.start === 0 && next.end === total - 1,
  };
}

export function panWindowBy(start, end, total, deltaIdx) {
  if (total <= 1) return { start: 0, end: Math.max(0, total - 1) };
  const span = end - start + 1;
  let s = Math.round(start + deltaIdx);
  s = Math.max(0, Math.min(total - span, s));
  return { start: s, end: s + span - 1 };
}

/**
 * 二分查找 <= dateStr 的最近一点（C 级创业板在历史非锚点日自动回退至最近季报锚点）。
 */
export function findLatestOnOrBefore(sorted, dateStr) {
  if (!sorted || !sorted.length || !dateStr) return null;
  let lo = 0;
  let hi = sorted.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const md = String(sorted[mid].d || '');
    if (md <= dateStr) {
      ans = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return ans >= 0 ? sorted[ans] : null;
}

export function lookupPointAt(idxMap, dateStr, isGradeC) {
  if (!idxMap || !dateStr) return { pt: null, prevPt: null, isCarryAnchor: false };
  const exact = idxMap.byDate.get(dateStr) || null;
  if (exact) {
    return {
      pt: exact,
      prevPt: idxMap.prevByDate.get(dateStr) || null,
      isCarryAnchor: false,
    };
  }
  if (isGradeC) {
    const fallback = findLatestOnOrBefore(idxMap.sorted, dateStr);
    if (fallback) {
      return {
        pt: fallback,
        prevPt: null,
        isCarryAnchor: true,
      };
    }
  }
  return { pt: null, prevPt: null, isCarryAnchor: false };
}

export function computeExtent(vals, padRatio = 0.08) {
  const clean = vals.filter((v) => v !== null && Number.isFinite(v));
  if (!clean.length) return { lo: 0, hi: 1 };
  let lo = Math.min(...clean);
  let hi = Math.max(...clean);
  if (hi - lo < 1e-6) {
    const pad = Math.max(Math.abs(hi) * 0.05, 0.2);
    lo -= pad;
    hi += pad;
  } else {
    const span = hi - lo;
    lo -= span * padRatio;
    hi += span * padRatio;
  }
  return { lo, hi };
}

/**
 * 计算跟随当前可见窗口 [zoomStart, zoomEnd] 在最左侧精确重合对齐的双轴范围：
 * 保证 yLeft(p0) === yRight(c0)，同时左右两条曲线均完整落在绘图区内且留足上下呼吸边距。
 */
export function computeLeftAlignedExtents(
  mainVals,
  extraLeftVals,
  rightVals,
  padRatio = 0.1,
  carryLeftVal = null,
) {
  const n = Math.max(mainVals.length, rightVals.length);
  const leftAll = [];
  mainVals.forEach((v) => { if (v !== null && Number.isFinite(v)) leftAll.push(v); });
  (extraLeftVals || []).forEach((v) => { if (v !== null && Number.isFinite(v)) leftAll.push(v); });
  if (carryLeftVal !== null && Number.isFinite(carryLeftVal)) leftAll.push(carryLeftVal);

  const rightAll = [];
  rightVals.forEach((v) => { if (v !== null && Number.isFinite(v)) rightAll.push(v); });

  if (!leftAll.length || !rightAll.length) {
    return {
      leftExt: computeExtent(leftAll, padRatio),
      rightExt: computeExtent(rightAll, padRatio),
      alignInfo: null,
    };
  }

  let li0 = -1;
  let p0 = null;
  let c0 = null;
  for (let i = 0; i < n; i += 1) {
    const lv = i < mainVals.length ? mainVals[i] : null;
    const rv = i < rightVals.length ? rightVals[i] : null;
    if (lv !== null && Number.isFinite(lv) && rv !== null && Number.isFinite(rv)) {
      li0 = i;
      p0 = lv;
      c0 = rv;
      break;
    }
  }
  if (li0 < 0) {
    const firstLIdx = mainVals.findIndex((v) => v !== null && Number.isFinite(v));
    const firstRIdx = rightVals.findIndex((v) => v !== null && Number.isFinite(v));
    p0 = carryLeftVal !== null && Number.isFinite(carryLeftVal)
      ? carryLeftVal
      : (firstLIdx >= 0 ? mainVals[firstLIdx] : leftAll[0]);
    c0 = firstRIdx >= 0 ? rightVals[firstRIdx] : rightAll[0];
    li0 = firstRIdx >= 0 ? firstRIdx : 0;
  }

  const pMax = Math.max(...leftAll);
  const pMin = Math.min(...leftAll);
  const pUp = Math.max(0, pMax - p0);
  const pDn = Math.max(0, p0 - pMin);
  const pSpan = Math.max(pUp + pDn, Math.max(Math.abs(p0) * 0.04, 0.2));
  const pUpPad = pUp + pSpan * padRatio;
  const pDnPad = pDn + pSpan * padRatio;

  const cMax = Math.max(...rightAll);
  const cMin = Math.min(...rightAll);
  const cUp = Math.max(0, cMax - c0);
  const cDn = Math.max(0, c0 - cMin);
  const cSpan = Math.max(cUp + cDn, Math.max(Math.abs(c0) * 0.02, 1.0));
  const cUpPad = cUp + cSpan * padRatio;
  const cDnPad = cDn + cSpan * padRatio;

  const aP = pDnPad / (pUpPad + pDnPad);
  const aC = cDnPad / (cUpPad + cDnPad);
  const aMin = Math.min(aP, aC);
  const aMax = Math.max(aP, aC);
  const anchorFrac = aMax / (1 - aMin + aMax);

  const sL = Math.max(pUpPad / (1 - anchorFrac), pDnPad / anchorFrac);
  const sR = Math.max(cUpPad / (1 - anchorFrac), cDnPad / anchorFrac);

  return {
    leftExt: { lo: p0 - anchorFrac * sL, hi: p0 + (1 - anchorFrac) * sL },
    rightExt: { lo: c0 - anchorFrac * sR, hi: c0 + (1 - anchorFrac) * sR },
    alignInfo: { li0, p0, c0, anchorFrac },
  };
}

function buildLinePath(pts, xAt, yAt, valFn) {
  let d = '';
  let open = false;
  for (let i = 0; i < pts.length; i += 1) {
    const v = valFn(pts[i]);
    if (v === null) { open = false; continue; }
    const x = xAt(i).toFixed(1);
    const y = yAt(v).toFixed(1);
    d += (open ? ' L ' : 'M ') + x + ',' + y;
    open = true;
  }
  return d;
}

function buildStepPath(pts, xAt, yAt, valFn, carryVal) {
  let d = '';
  let lastY = null;
  if (carryVal !== null && carryVal !== undefined && pts.length > 0) {
    const x0 = xAt(0).toFixed(1);
    const y0 = yAt(carryVal).toFixed(1);
    d += 'M ' + x0 + ',' + y0;
    lastY = y0;
  }
  for (let i = 0; i < pts.length; i += 1) {
    const v = valFn(pts[i]);
    if (v === null) continue;
    const x = xAt(i).toFixed(1);
    const y = yAt(v).toFixed(1);
    if (lastY === null) {
      d += 'M ' + x + ',' + y;
    } else {
      d += ' H ' + x + ' V ' + y;
    }
    lastY = y;
  }
  return d;
}

/**
 * 构建对齐主交易日历窗口 [zoomStart, zoomEnd] 的双轴 SVG 内容与几何上下文。
 */
export function buildAlignedChart({
  idxId,
  idxObj,
  idxMap,
  masterDates,
  zoomStart,
  zoomEnd,
  caliber = 'main',
  showShOverlay = false,
  compact = false,
}) {
  const isGradeC = isGradeCIndex(idxId, idxObj);
  const dates = masterDates.slice(zoomStart, zoomEnd + 1);
  const n = dates.length;
  const pts = dates.map((d) => (idxMap ? (idxMap.byDate.get(d) || null) : null));

  const W = compact ? MATRIX_SVG.W : SINGLE_SVG.W;
  const H_MAIN = compact ? MATRIX_SVG.H : SINGLE_SVG.H_MAIN;
  const PAD_L = compact ? MATRIX_SVG.PAD_L : SINGLE_SVG.PAD_L;
  const PAD_R = compact ? MATRIX_SVG.PAD_R : SINGLE_SVG.PAD_R;
  const PAD_T = compact ? MATRIX_SVG.PAD_T : SINGLE_SVG.PAD_T;
  const PAD_B = compact ? MATRIX_SVG.PAD_B : SINGLE_SVG.PAD_B;

  const l2RawObj = !compact && isGradeC ? (idxObj && idxObj.l2_proxy) : null;
  const l2Raw = Array.isArray(l2RawObj)
    ? l2RawObj
    : (l2RawObj && Array.isArray(l2RawObj.series) ? l2RawObj.series : []);
  const hasL2 = !compact && isGradeC && l2Raw.length > 0;
  const totalH = H_MAIN + (hasL2 ? SINGLE_SVG.H_L2 + 12 : 0);
  const plotW = W - PAD_L - PAD_R;
  const plotH = H_MAIN - PAD_T - PAD_B;

  // Grade C carry-in anchor strictly before window start (only for honest dashed reference level)
  let carryAnchorVal = null;
  if (isGradeC && idxMap && dates.length > 0) {
    const firstDate = dates[0];
    const before = findLatestOnOrBefore(idxMap.sorted, firstDate);
    if (before && String(before.d) < firstDate && (before.anchor || String(before.d) < '2026-12-10')) {
      carryAnchorVal = num(before.p);
    }
  }

  const showSh = !isGradeC && caliber !== 'sh' && showShOverlay && pts.some((pt) => pt && num(pt.p_sh) !== null);
  const mainVals = pts.map((pt) => (pt ? pickSeriesVal(pt, caliber) : null));
  const shVals = showSh ? pts.map((pt) => (pt ? num(pt.p_sh) : null)) : [];
  const idxVals = pts.map((pt) => (pt ? num(pt.idx) : null));

  const { leftExt, rightExt, alignInfo: rawAlign } = computeLeftAlignedExtents(
    mainVals,
    shVals,
    idxVals,
    compact ? 0.12 : 0.1,
    carryAnchorVal,
  );
  const xAt = (li) => PAD_L + (n <= 1 ? plotW / 2 : (plotW * li) / (n - 1));
  const yLeft = (v) => PAD_T + plotH * (1 - (v - leftExt.lo) / (leftExt.hi - leftExt.lo));
  const yRight = (v) => PAD_T + plotH * (1 - (v - rightExt.lo) / (rightExt.hi - rightExt.lo));

  let alignInfo = null;
  let alignBaseSvg = '';
  let alignOriginSvg = '';
  if (rawAlign) {
    const x0 = xAt(rawAlign.li0);
    const y0 = yLeft(rawAlign.p0);
    alignInfo = { ...rawAlign, x0, y0 };
    alignBaseSvg = '<line class="dp-align-base" x1="' + PAD_L + '" y1="' + y0.toFixed(1)
      + '" x2="' + (W - PAD_R) + '" y2="' + y0.toFixed(1) + '"/>';
    alignOriginSvg = '<circle class="dp-align-origin" data-dp-align-origin="1" data-dp-align-y0="'
      + y0.toFixed(2) + '" cx="' + x0.toFixed(1) + '" cy="' + y0.toFixed(1)
      + '" r="' + (compact ? '2.6' : '3.2') + '"/>';
  }

  // Gridlines + Y ticks
  const ySteps = compact ? 3 : 4;
  const tickFont = compact ? 9 : 10;
  let gridSvg = '';
  for (let k = 0; k <= ySteps; k += 1) {
    const ratio = k / ySteps;
    const y = (PAD_T + plotH * ratio).toFixed(1);
    const lv = leftExt.hi - (leftExt.hi - leftExt.lo) * ratio;
    const rv = rightExt.hi - (rightExt.hi - rightExt.lo) * ratio;
    gridSvg += '<line x1="' + PAD_L + '" y1="' + y + '" x2="' + (W - PAD_R) + '" y2="' + y
      + '" stroke="var(--line-soft)" stroke-width="1" stroke-dasharray="2 3"/>'
      + '<text x="' + (PAD_L - 4) + '" y="' + (Number(y) + 3).toFixed(1)
      + '" text-anchor="end" fill="var(--dim)" font-size="' + tickFont + '" font-family="var(--font-num)">'
      + esc(lv.toFixed(compact ? 1 : 2) + '%') + '</text>'
      + '<text x="' + (W - PAD_R + 4) + '" y="' + (Number(y) + 3).toFixed(1)
      + '" text-anchor="start" fill="var(--dim)" font-size="' + tickFont + '" font-family="var(--font-num)">'
      + esc(rv.toFixed(0)) + '</text>';
  }

  // X ticks
  const maxXTicks = compact ? 3 : 6;
  const tickCount = Math.min(maxXTicks, n);
  let xTicksSvg = '';
  for (let t = 0; t < tickCount; t += 1) {
    const li = tickCount === 1 ? 0 : Math.round((t * (n - 1)) / (tickCount - 1));
    const x = xAt(li).toFixed(1);
    const dt = String(dates[li] || '');
    const label = compact ? dt.slice(2, 10) : dt.slice(0, 10);
    xTicksSvg += '<text x="' + x + '" y="' + (H_MAIN - 4)
      + '" text-anchor="middle" fill="var(--dim)" font-size="' + tickFont + '" font-family="var(--font-num)">'
      + esc(label) + '</text>';
  }

  // Index close line (right axis)
  const idxPath = buildLinePath(pts, xAt, yRight, (pt) => (pt ? num(pt.idx) : null));
  let seriesSvg = '';
  if (idxPath) {
    seriesSvg += '<path d="' + idxPath + '" fill="none" stroke="var(--dp-idx-accent, var(--mf-orange))" stroke-width="'
      + (compact ? '1.2' : '1.4') + '" opacity="0.72"/>';
  }

  // Main penetration line(s)
  if (isGradeC) {
    const anchorStep = buildStepPath(
      pts,
      xAt,
      yLeft,
      (pt) => (pt && (pt.anchor || String(pt.d || '') < '2026-12-10') ? num(pt.p) : null),
      carryAnchorVal,
    );
    if (anchorStep) {
      seriesSvg += '<path d="' + anchorStep + '" fill="none" stroke="var(--warn)" stroke-width="'
        + (compact ? '1.5' : '1.8') + '" stroke-dasharray="4 3"/>';
    }
    const dailySolid = buildLinePath(
      pts,
      xAt,
      yLeft,
      (pt) => (pt && !pt.anchor && String(pt.d || '') >= '2026-12-10' ? num(pt.p) : null),
    );
    if (dailySolid) {
      seriesSvg += '<path d="' + dailySolid + '" fill="none" stroke="var(--accent)" stroke-width="'
        + (compact ? '1.9' : '2.2') + '"/>';
    }
    pts.forEach((pt, li) => {
      if (!pt) return;
      const v = num(pt.p);
      if (v === null) return;
      const cx = xAt(li).toFixed(1);
      const cy = yLeft(v).toFixed(1);
      if (pt.anchor) {
        seriesSvg += '<circle cx="' + cx + '" cy="' + cy + '" r="' + (compact ? '3.1' : '3.8')
          + '" fill="var(--warn)" stroke="var(--card)" stroke-width="1.2"/>';
      } else if (String(pt.d || '') >= '2026-12-10') {
        seriesSvg += '<circle cx="' + cx + '" cy="' + cy + '" r="' + (compact ? '1.9' : '2.2')
          + '" fill="var(--accent)"/>';
      }
    });
  } else {
    const strokeColor = caliber === 'alt'
      ? 'var(--dp-alt-accent, var(--purple-300))'
      : (caliber === 'sh' ? 'var(--dp-sh-accent, var(--cyan-300))' : 'var(--accent)');
    const mainPath = buildLinePath(pts, xAt, yLeft, (pt) => (pt ? pickSeriesVal(pt, caliber) : null));
    if (mainPath) {
      seriesSvg += '<path d="' + mainPath + '" fill="none" stroke="' + strokeColor + '" stroke-width="'
        + (compact ? '1.8' : '2.1') + '"/>';
    }
    if (showSh) {
      const shPath = buildLinePath(pts, xAt, yLeft, (pt) => (pt ? num(pt.p_sh) : null));
      if (shPath) {
        seriesSvg += '<path d="' + shPath + '" fill="none" stroke="var(--dp-sh-accent, var(--cyan-300))" stroke-width="1.5" stroke-dasharray="5 3"/>';
      }
    }
  }

  // Mini L2 proxy bars for Grade C (single chart only)
  let l2Svg = '';
  if (hasL2) {
    const l2Top = H_MAIN + 8;
    const l2Mid = l2Top + SINGLE_SVG.H_L2 / 2;
    const l2ByDate = new Map();
    l2Raw.forEach((r) => {
      const dt = String(r.d || r.date || '');
      const val = num(r.main_yi != null ? r.main_yi : (r.net_yi != null ? r.net_yi : (r.val != null ? r.val : r.v)));
      if (dt && val !== null) l2ByDate.set(dt, val);
    });
    const vals = dates.map((d) => (l2ByDate.has(d) ? l2ByDate.get(d) : null));
    const maxAbs = Math.max(1e-6, ...vals.filter((v) => v !== null).map((v) => Math.abs(v)));
    const barW = Math.max(1.5, Math.min(8, (plotW / Math.max(n, 1)) * 0.65));
    l2Svg += '<line x1="' + PAD_L + '" y1="' + l2Mid.toFixed(1) + '" x2="' + (W - PAD_R) + '" y2="' + l2Mid.toFixed(1)
      + '" stroke="var(--line-soft)" stroke-width="1"/>'
      + '<text x="' + (PAD_L - 6) + '" y="' + (l2Mid + 3).toFixed(1)
      + '" text-anchor="end" fill="var(--dim)" font-size="9">L2代理</text>';
    vals.forEach((v, li) => {
      if (v === null) return;
      const h = Math.max(1.2, (Math.abs(v) / maxAbs) * (SINGLE_SVG.H_L2 / 2 - 4));
      const x = (xAt(li) - barW / 2).toFixed(1);
      const y = (v >= 0 ? l2Mid - h : l2Mid).toFixed(1);
      const fill = v >= 0 ? 'var(--up)' : 'var(--down)';
      l2Svg += '<rect x="' + x + '" y="' + y + '" width="' + barW.toFixed(1) + '" height="' + h.toFixed(1)
        + '" fill="' + fill + '" opacity="0.78"/>';
    });
  }

  const plotBottom = H_MAIN - PAD_B;
  const overlaySvg = '<rect class="dp-brush-rect" x="0" y="' + PAD_T + '" width="0" height="' + plotH + '" hidden/>'
    + '<line class="dp-brush-l dp-brush-edge" x1="0" y1="' + PAD_T + '" x2="0" y2="' + plotBottom + '" hidden/>'
    + '<line class="dp-brush-r dp-brush-edge" x1="0" y1="' + PAD_T + '" x2="0" y2="' + plotBottom + '" hidden/>'
    + '<line class="dp-cross-x" x1="0" y1="' + PAD_T + '" x2="0" y2="' + plotBottom
    + '" stroke="var(--dim)" stroke-width="1" stroke-dasharray="3 3" hidden/>'
    + '<circle class="dp-cross-dot-l" cx="0" cy="0" r="' + (compact ? '3.4' : '4')
    + '" fill="var(--accent)" stroke="var(--card)" stroke-width="1.4" hidden/>'
    + '<circle class="dp-cross-dot-r" cx="0" cy="0" r="' + (compact ? '2.8' : '3.2')
    + '" fill="var(--dp-idx-accent, var(--mf-orange))" stroke="var(--card)" stroke-width="1.2" hidden/>';

  const svgHtml = '<svg class="dp-svg" viewBox="0 0 ' + W + ' ' + totalH
    + '" role="img" aria-label="' + esc(((idxObj && idxObj.short_name) || idxId) + '龙队穿透率双轴趋势图') + '">'
    + gridSvg + alignBaseSvg + xTicksSvg + seriesSvg + alignOriginSvg + l2Svg + overlaySvg
    + '</svg>';

  return {
    svgHtml,
    ctx: {
      idxId,
      idxObj,
      idxMap,
      isGradeC,
      caliber,
      compact,
      dates,
      pts,
      zoomStart,
      zoomEnd,
      W,
      H_MAIN,
      totalH,
      PAD_L,
      PAD_R,
      PAD_T,
      PAD_B,
      plotW,
      plotH,
      leftExt,
      rightExt,
      alignInfo,
      xAt,
      yLeft,
      yRight,
    },
  };
}

/**
 * 格式化矩阵小卡顶部读数（常态最新值 / 悬停联动日期值）。
 */
export function formatMatrixReadout(idxObj, lookupRes, hoverDate, isGradeC, caliber = 'main') {
  if (!hoverDate) {
    const lt = (idxObj && idxObj.latest) || {};
    const pen = caliber === 'alt'
      ? (lt.pen_alt_pct != null ? lt.pen_alt_pct : lt.pen_pct)
      : (caliber === 'sh' ? (lt.pen_sh_pct != null ? lt.pen_sh_pct : lt.pen_pct) : lt.pen_pct);
    return '<span class="dp-mr-left">'
      + '<span class="dp-mr-pen">' + esc(fmtPctPlain(pen, 2)) + '</span>'
      + '<span class="dp-mr-chg ' + signCls(lt.chg_1d_pp) + '">' + esc(pp(lt.chg_1d_pp, 2)) + '</span>'
      + '</span>'
      + '<span class="dp-mr-right">'
      + '<span class="dp-mr-idx">' + esc(fmtNum(lt.index_close, 1)) + '</span>'
      + '</span>';
  }

  const pt = lookupRes && lookupRes.pt;
  const prevPt = lookupRes && lookupRes.prevPt;
  const isCarry = Boolean(lookupRes && lookupRes.isCarryAnchor);
  if (!pt) {
    return '<span class="dp-mr-left"><span class="dp-mr-pen">—</span></span>'
      + '<span class="dp-mr-right"><span class="dp-mr-date">' + esc(hoverDate.slice(2)) + '</span></span>';
  }

  const val = pickSeriesVal(pt, caliber);
  const prevVal = prevPt ? pickSeriesVal(prevPt, caliber) : null;
  const chgPp = (val !== null && prevVal !== null && !isCarry) ? (val - prevVal) : null;

  const idxClose = num(pt.idx);
  const prevIdx = prevPt ? num(prevPt.idx) : null;
  const idxPct = (idxClose !== null && prevIdx !== null && prevIdx > 0 && !isCarry)
    ? ((idxClose / prevIdx - 1) * 100)
    : null;

  let midHtml = '';
  if (isGradeC && (isCarry || pt.anchor)) {
    midHtml = '<span class="dp-mr-anchor">锚 ' + esc(String(pt.d || '').slice(2)) + '</span>';
  } else if (chgPp !== null) {
    midHtml = '<span class="dp-mr-chg ' + signCls(chgPp) + '">' + esc(pp(chgPp, 2)) + '</span>';
  }

  return '<span class="dp-mr-left">'
    + '<span class="dp-mr-pen">' + esc(fmtPctPlain(val, 2)) + '</span>'
    + midHtml
    + '</span>'
    + '<span class="dp-mr-right">'
    + '<span class="dp-mr-idx">' + esc(fmtNum(idxClose, 1)) + '</span>'
    + (idxPct !== null ? ('<span class="' + signCls(idxPct) + '">' + esc(pct(idxPct, 1)) + '</span>') : '')
    + '<span class="dp-mr-date">' + esc(hoverDate.slice(5)) + '</span>'
    + '</span>';
}

/**
 * 渲染矩阵第 3 行跨 2 格综合速览卡（全A四象限 + 异动哨兵速览 + 交互操作提示）。
 */
export function renderMatrixOverviewCard(allAObj, sentinel) {
  const quads = normalizeStyleBreakdown(allAObj && allAObj.style_breakdown);
  const totalShare = quads.reduce((acc, q) => acc + (q.share || 0), 0) || 100;
  const quadBar = quads.length
    ? '<div class="dp-quad-bar">' + quads.map((q, i) => {
      const w = ((q.share || 0) / totalShare) * 100;
      return '<div class="dp-quad-seg dp-quad-seg-' + (i % 4) + '" style="width:' + w.toFixed(2)
        + '%" title="' + esc(q.name + ' ' + fmtPctPlain(q.share, 1)) + '"></div>';
    }).join('') + '</div>'
    : '';

  const quadCells = quads.length
    ? '<div class="dp-ov-quad-mini">' + quads.map((q, i) => '<div class="dp-ov-quad-cell">'
      + '<span><span class="dp-quad-dot dp-quad-seg-' + (i % 4) + '"></span>' + esc(q.name) + '</span>'
      + '<span><b>' + esc(fmtPctPlain(q.share, 1)) + '</b> '
      + '<span class="' + signCls(q.chg5d) + '">' + esc(fmtSignedYi(q.chg5d, 1)) + '</span></span>'
      + '</div>').join('') + '</div>'
    : '<div class="dp-dim" style="font-size:11px">暂无四象限结构数据</div>';

  const sn = sentinel || {};
  const watches = Array.isArray(sn.watch_indices) ? sn.watch_indices.slice(0, 2) : [];
  const anomalies = Array.isArray(sn.anomalies) ? sn.anomalies : [];
  const vs = sn.volume_surges && typeof sn.volume_surges === 'object' ? sn.volume_surges : {};
  const surgeItems = Array.isArray(vs.items) ? vs.items : [];
  const vsModeLabel = vs.mode === 'live'
    ? ('盘中实时 ' + (vs.asof || ''))
    : (vs.mode === 'postclose' ? ('收盘定格 ' + (vs.asof || '')) : (sn.as_of || '—'));

  const surgeMini = surgeItems.length
    ? '<div class="dp-surge-list">' + surgeItems.slice(0, 3).map((it) => {
      const lead = it.lead_etf || {};
      const isHigh = it.level === 'high';
      const leadCode = lead.code ? esc(lead.code) : '';
      const leadTs = lead.ts_code || lead.code || '';
      const mainTag = Array.isArray(it.tags) && it.tags.length ? it.tags[0] : '';
      const pctStr = it.idx_pct != null ? pct(it.idx_pct, 1) : '';
      return '<div class="dp-surge-item' + (isHigh ? ' is-high' : '') + '"'
        + ' data-dp-surge-item="' + esc(it.index_id || '') + '"'
        + ' data-dp-select-idx="' + esc(it.index_id || '') + '"'
        + ' title="点击联动查看 ' + esc(it.short_name || '') + ' 跟踪ETF明细">'
        + '<span class="dp-surge-main">'
        + '<span class="dp-surge-badge' + (isHigh ? ' is-high' : '') + '">' + esc(it.badge || '放量') + '</span>'
        + '<b>' + esc(it.short_name || it.index_id || '—') + '</b>'
        + '<span class="dp-surge-tag">' + esc(mainTag) + '</span>'
        + (leadCode
          ? '<span class="dp-surge-etf" data-open-kline="' + esc(leadTs) + '" title="打开 ' + esc(lead.name || leadCode) + ' K线">'
            + esc(fmtYi(lead.amt_yi, 1)) + '</span>'
          : '')
        + '</span>'
        + '<span class="dp-surge-meta">'
        + (pctStr ? '<span class="' + signCls(it.idx_pct) + '">' + esc(pctStr) + '</span>' : '')
        + '<span class="dp-dim">' + esc(it.direction_tag || '') + '</span>'
        + '</span>'
        + '</div>';
    }).join('') + '</div>'
    : (vs.mode !== 'historical'
      ? '<div class="dp-dim" style="font-size:11px">✓ 核心宽基'
        + (vs.mode === 'live' ? '盘中' : '当日') + '暂无集中放量异动</div>'
      : '');

  const watchMini = watches.length
    ? watches.map((w) => '<div class="dp-ov-quad-cell">'
      + '<span><b>' + esc(w.name || w.id || '观察') + '</b></span>'
      + '<span>' + esc(fmtPctPlain(w.pen_pct, 2)) + ' · ' + esc(fmtYi(w.aum_yi, 0)) + '</span>'
      + '</div>').join('')
    : '<div class="dp-dim" style="font-size:11px">暂无常态观察池</div>';

  const anomMini = anomalies.length
    ? '<div class="dp-anom-item" style="padding:4px 7px;font-size:11px">⚠ ' + esc(String(anomalies.length))
      + ' 条非核心宽基放量/净申购异动，详见下方哨兵雷达</div>'
    : (!surgeItems.length
      ? '<div class="dp-dim" style="font-size:11px">✓ 当前无非核心宽基放量 / 净申购异动</div>'
      : '');

  return '<div class="dp-mcard-overview" data-dp-overview="1">'
    + '<div class="dp-ov-top">'
    + '<div class="dp-ov-block">'
    + '<div class="dp-ov-hd"><span>全A 龙队宽基风格四象限</span><span class="dp-card-sub">占比 · 近5日流向</span></div>'
    + quadBar
    + quadCells
    + '</div>'
    + '<div class="dp-ov-block">'
    + '<div class="dp-ov-hd"><span>异动哨兵速览</span><span class="dp-card-sub">' + esc(vsModeLabel) + '</span></div>'
    + '<div class="dp-ov-sentinel">' + surgeMini + watchMini + anomMini + '</div>'
    + '</div>'
    + '</div>'
    + '<div class="dp-ov-tips">'
    + '<span><span class="dp-kbd">右键左→右</span>放大选区</span>'
    + '<span><span class="dp-kbd">右键右→左</span>缩小视图</span>'
    + '<span><span class="dp-kbd">左键拖动</span>平移窗口</span>'
    + '<span><span class="dp-kbd">缩放</span>左侧双线自动对齐</span>'
    + '<span><span class="dp-kbd">双击</span>重置视角</span>'
    + '<span><span class="dp-kbd">点卡头</span>联动ETF明细</span>'
    + '</div>'
    + '</div>';
}

/**
 * Wave 3B QA 修复：盘中实时脉冲优先匹配当前选中指数 top_etfs 的龙头 ETF，再回退全市场首个可用 ETF。
 */
export function pickLiveEtfForIndex(idxObj, live) {
  if (!live || !live.available) return null;
  const liveEtfs = Array.isArray(live.etfs) ? live.etfs : [];
  if (!liveEtfs.length) return null;

  const topEtfs = Array.isArray(idxObj && idxObj.top_etfs) ? idxObj.top_etfs : [];
  if (topEtfs.length) {
    const liveBy6 = new Map();
    liveEtfs.forEach((le) => {
      const c6 = code6(le && le.code);
      if (c6 && !liveBy6.has(c6)) liveBy6.set(c6, le);
    });
    for (let i = 0; i < topEtfs.length; i += 1) {
      const c6 = code6(topEtfs[i] && topEtfs[i].code);
      if (c6 && liveBy6.has(c6)) {
        return { etf: liveBy6.get(c6), matchedIndex: true, totalCount: liveEtfs.length };
      }
    }
  }
  return { etf: liveEtfs[0], matchedIndex: false, totalCount: liveEtfs.length };
}
