// ============================================================================
// 多指数龙队穿透率 · 盘中分时追踪纯计算与 SVG 渲染模块
// 仅相对导入同目录 format.js；零裸色值；浏览器与 Node jsdom 双通。
// ============================================================================

import { esc, num, pct, clsSign, code6 } from './format.js';

export const INTRA_SETTINGS_KEY = 'v2.dp.intraSettings';

export const SURGE_THRESH_OPTIONS = [1.8, 2.0, 2.5, 3.0];

export const DEFAULT_INTRA_SETTINGS = Object.freeze({
  granularity: '5m',   // '1m' | '5m'
  showPremium: true,   // 叠加 ETF-指数分时溢价差 (bp)
  showBaseline: true,  // 叠加 5日同分均额基线虚线
  showCumRatio: true,  // 显示累计折算量比徽标
  showBanner: true,    // 盘中异动顶部横幅提醒
  surgeThresh: 2.0,    // 突击放量标红阈值 (1.8 / 2.0 / 2.5 / 3.0)
});

const MATRIX_GEO = {
  W: 420,
  H: 156,
  PAD_L: 40,
  PAD_R: 42,
  PAD_T: 10,
  PAD_B: 20,
};

const SINGLE_GEO = {
  W: 860,
  H: 250,
  PAD_L: 50,
  PAD_R: 54,
  PAD_T: 16,
  PAD_B: 26,
};

function sanitizeSettings(raw) {
  const src = (raw && typeof raw === 'object') ? raw : {};
  const gran = src.granularity === '1m' ? '1m' : '5m';
  const th = Number(src.surgeThresh);
  const surgeThresh = SURGE_THRESH_OPTIONS.includes(th) ? th : DEFAULT_INTRA_SETTINGS.surgeThresh;
  return {
    granularity: gran,
    showPremium: src.showPremium === undefined ? true : Boolean(src.showPremium),
    showBaseline: src.showBaseline === undefined ? true : Boolean(src.showBaseline),
    showCumRatio: src.showCumRatio === undefined ? true : Boolean(src.showCumRatio),
    showBanner: src.showBanner === undefined ? true : Boolean(src.showBanner),
    surgeThresh,
  };
}

export function readIntraSettings() {
  try {
    if (typeof localStorage === 'undefined') return { ...DEFAULT_INTRA_SETTINGS };
    const raw = localStorage.getItem(INTRA_SETTINGS_KEY);
    if (!raw) return { ...DEFAULT_INTRA_SETTINGS };
    return sanitizeSettings(JSON.parse(raw));
  } catch (e) {
    return { ...DEFAULT_INTRA_SETTINGS };
  }
}

export function writeIntraSettings(next) {
  const clean = sanitizeSettings(next);
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(INTRA_SETTINGS_KEY, JSON.stringify(clean));
    }
  } catch (e) { /* ignore */ }
  return clean;
}

function pad2(n) {
  return n < 10 ? ('0' + n) : String(n);
}

/**
 * 构建完整 A 股交易时段槽位表（固定 09:31–15:00）：
 * - '1m': 240 槽（午休分割在 index 119 -> 11:30）
 * - '5m': 48 槽（每 5 分钟一槽，标签取末分钟如 09:35, 09:40 ... 11:30, 13:05 ... 15:00，午休分割在 index 23）
 */
export function buildFullSessionSlots(granularity = '5m') {
  const mins = [];
  const segs = [
    [9, 31, 59],
    [10, 0, 59],
    [11, 0, 30],
    [13, 1, 59],
    [14, 0, 59],
    [15, 0, 0],
  ];
  segs.forEach(([h, m0, m1]) => {
    for (let m = m0; m <= m1; m += 1) {
      mins.push(pad2(h) + ':' + pad2(m));
    }
  });
  if (granularity === '1m') {
    return { slots: mins, middayIdx: 119, step: 1 };
  }
  const slots5 = [];
  for (let i = 0; i < mins.length; i += 5) {
    slots5.push(mins[Math.min(i + 4, mins.length - 1)]);
  }
  return { slots: slots5, middayIdx: 23, step: 5 };
}

function fmtYiCompact(v, d = 1) {
  const n = num(v);
  return n === null ? '—' : n.toFixed(d) + '亿';
}

function fmtRatio(v) {
  const n = num(v);
  return n === null ? '—' : n.toFixed(1) + 'x';
}

function fmtBp(v) {
  const n = num(v);
  if (n === null) return '—';
  return (n > 0 ? '+' : '') + n.toFixed(1) + 'bp';
}

function signCls(v) {
  return clsSign(v, 'dp-up', 'dp-down');
}

function classifySlotTag(t, idxPct, prevIdxPct) {
  if (t >= '14:30') return '尾盘抢筹';
  const drop = (idxPct !== null && prevIdxPct !== null) ? (idxPct - prevIdxPct) : 0;
  if ((idxPct !== null && idxPct <= -0.3) || drop <= -0.25) return '急跌护盘';
  if ((idxPct !== null && idxPct >= 0.4) || drop >= 0.25) return '放量拉升';
  return '突击放量';
}

/**
 * 将后端 1 分钟原始序列按 granularity ('1m' | '5m') 聚合并按 surgeThresh 实时打标。
 */
export function aggregateIntradayBars(times, rawBars, granularity = '5m', surgeThresh = 2.0, idxId = '') {
  const { slots, middayIdx, step } = buildFullSessionSlots(granularity);
  const tArr = Array.isArray(times) ? times : [];
  const bArr = Array.isArray(rawBars) ? rawBars : [];
  const nRaw = Math.min(tArr.length, bArr.length);
  const minAmt = idxId === 'all_a'
    ? (granularity === '1m' ? 1.5 : 4.0)
    : (granularity === '1m' ? 0.25 : 0.8);

  const buckets = new Array(slots.length).fill(null);
  let lastValidSlot = -1;
  let prevIdxPct = null;

  if (step === 1) {
    const mapIdx = new Map();
    slots.forEach((s, idx) => mapIdx.set(s, idx));
    for (let k = 0; k < nRaw; k += 1) {
      const si = mapIdx.get(tArr[k]);
      if (si === undefined) continue;
      const b = bArr[k] || {};
      const a = num(b.a) ?? 0;
      const base = num(b.b) ?? 0;
      const ratio = base > 1e-6 ? (a / base) : 0;
      const idxPct = num(b.i);
      const etfPct = num(b.e);
      const premBp = num(b.p);
      const isSurge = a >= minAmt && ratio >= surgeThresh;
      const tag = isSurge ? classifySlotTag(slots[si], idxPct, prevIdxPct) : '';
      buckets[si] = {
        slotIdx: si,
        t: slots[si],
        a,
        b: base,
        ratio,
        i: idxPct,
        e: etfPct,
        p: premBp,
        isSurge,
        isProtect: isSurge && (tag === '急跌护盘' || tag === '尾盘抢筹'),
        tag,
      };
      if (idxPct !== null) prevIdxPct = idxPct;
      if (si > lastValidSlot) lastValidSlot = si;
    }
  } else {
    // 5 分钟聚合：按完整 240 槽索引 floor(mi / 5) 归桶
    const minsMap = new Map();
    buildFullSessionSlots('1m').slots.forEach((m, idx) => minsMap.set(m, idx));
    const acc = new Map();
    for (let k = 0; k < nRaw; k += 1) {
      const mi = minsMap.get(tArr[k]);
      if (mi === undefined) continue;
      const si = Math.floor(mi / 5);
      let g = acc.get(si);
      if (!g) {
        g = { a: 0, b: 0, i: null, e: null, p: null };
        acc.set(si, g);
      }
      const b = bArr[k] || {};
      g.a += num(b.a) ?? 0;
      g.b += num(b.b) ?? 0;
      if (num(b.i) !== null) g.i = num(b.i);
      if (num(b.e) !== null) g.e = num(b.e);
      if (num(b.p) !== null) g.p = num(b.p);
    }
    const keys = Array.from(acc.keys()).sort((x, y) => x - y);
    keys.forEach((si) => {
      const g = acc.get(si);
      const ratio = g.b > 1e-6 ? (g.a / g.b) : 0;
      const isSurge = g.a >= minAmt && ratio >= surgeThresh;
      const tag = isSurge ? classifySlotTag(slots[si], g.i, prevIdxPct) : '';
      buckets[si] = {
        slotIdx: si,
        t: slots[si],
        a: Number(g.a.toFixed(3)),
        b: Number(g.b.toFixed(3)),
        ratio,
        i: g.i,
        e: g.e,
        p: g.p,
        isSurge,
        isProtect: isSurge && (tag === '急跌护盘' || tag === '尾盘抢筹'),
        tag,
      };
      if (g.i !== null) prevIdxPct = g.i;
      if (si > lastValidSlot) lastValidSlot = si;
    });
  }

  return { slots, middayIdx, buckets, lastValidSlot };
}

/**
 * 基于当前设置的粒度与放量阈值，从 6 大核心指数实时合成放量异动时间轴（倒序）。
 */
export function buildIntradayTimeline(indices, order, times, settings) {
  const gran = settings.granularity || '5m';
  const thresh = Number(settings.surgeThresh) || 2.0;
  const events = [];
  (order || []).forEach((id) => {
    if (id === 'all_a') return;
    const idxObj = indices && indices[id];
    if (!idxObj || !Array.isArray(idxObj.bars)) return;
    const agg = aggregateIntradayBars(times, idxObj.bars, gran, thresh, id);
    const leadEtf = Array.isArray(idxObj.etfs) && idxObj.etfs.length ? idxObj.etfs[0] : null;
    agg.buckets.forEach((bk) => {
      if (!bk || !bk.isSurge) return;
      events.push({
        t: bk.t,
        slotIdx: bk.slotIdx,
        index_id: id,
        short_name: idxObj.short_name || idxObj.name || id,
        amt_yi: Number(bk.a.toFixed(2)),
        base_yi: Number(bk.b.toFixed(2)),
        ratio: Number(bk.ratio.toFixed(2)),
        idx_pct: bk.i,
        prem_bp: bk.p,
        tag: bk.tag || '突击放量',
        isProtect: bk.isProtect,
        lead_code: leadEtf ? leadEtf.code : '',
      });
    });
  });
  events.sort((a, b) => {
    if (a.t !== b.t) return b.t.localeCompare(a.t);
    if (a.ratio !== b.ratio) return b.ratio - a.ratio;
    return b.amt_yi - a.amt_yi;
  });
  return events.slice(0, 12);
}

function symmetricExtent(vals, minHalf = 0.4, pad = 1.15) {
  const clean = vals.filter((v) => v !== null && Number.isFinite(v));
  if (!clean.length) return { lo: -minHalf, hi: minHalf };
  const maxAbs = Math.max(minHalf, ...clean.map((v) => Math.abs(v))) * pad;
  return { lo: -maxAbs, hi: maxAbs };
}

function buildPolylinePath(buckets, getter, xAt, yFn) {
  let d = '';
  let penDown = false;
  for (let i = 0; i < buckets.length; i += 1) {
    const bk = buckets[i];
    const v = bk ? getter(bk) : null;
    if (v === null || !Number.isFinite(v)) {
      penDown = false;
      continue;
    }
    const x = xAt(i).toFixed(1);
    const y = yFn(v).toFixed(1);
    d += (penDown ? ' L' : 'M') + x + ',' + y;
    penDown = true;
  }
  return d;
}

/**
 * 构建盘中分时追踪双轴 + 成交额柱 SVG（矩阵小图与单图精研同源）。
 */
export function buildIntradayChart({ idxId, idxObj, times, settings, compact = true }) {
  const geo = compact ? MATRIX_GEO : SINGLE_GEO;
  const { W, H, PAD_L, PAD_R, PAD_T, PAD_B } = geo;
  const plotW = W - PAD_L - PAD_R;
  const plotH = H - PAD_T - PAD_B;
  const barZoneH = plotH * 0.44;
  const barBaseY = PAD_T + plotH;

  const gran = settings.granularity || '5m';
  const thresh = Number(settings.surgeThresh) || 2.0;
  const agg = aggregateIntradayBars(times, idxObj && idxObj.bars, gran, thresh, idxId);
  const { slots, middayIdx, buckets } = agg;
  const nSlots = slots.length;

  const xAt = (i) => PAD_L + (nSlots <= 1 ? 0 : ((i + 0.5) / nSlots) * plotW);
  const barW = Math.max(1.2, (plotW / Math.max(nSlots, 1)) * (gran === '1m' ? 0.72 : 0.68));

  // 计算三条轴范围：右轴=指数涨跌(%)，左轴=溢价差(bp)，底部柱=成交额(亿)
  const idxExt = symmetricExtent(buckets.map((bk) => (bk ? bk.i : null)), 0.45, 1.15);
  const premExt = symmetricExtent(buckets.map((bk) => (bk ? bk.p : null)), 12.0, 1.18);
  const amtVals = [];
  buckets.forEach((bk) => {
    if (!bk) return;
    amtVals.push(bk.a);
    if (settings.showBaseline && bk.b > 0) amtVals.push(bk.b);
  });
  const maxAmt = Math.max(0.5, ...(amtVals.length ? amtVals : [1.0])) * 1.12;

  const yIdx = (v) => PAD_T + ((idxExt.hi - v) / Math.max(idxExt.hi - idxExt.lo, 1e-6)) * plotH;
  const yPrem = (v) => PAD_T + ((premExt.hi - v) / Math.max(premExt.hi - premExt.lo, 1e-6)) * plotH;
  const yAmt = (v) => {
    if (v <= 0) return barBaseY;
    const norm = Math.pow(Math.min(1, v / Math.max(maxAmt, 1e-6)), 0.72);
    return barBaseY - norm * barZoneH;
  };
  const tickFont = compact ? '9' : '10';

  // 网格 + 0% 中轴 + 午休 11:30 竖线
  let gridHtml = '';
  const gridTicks = compact ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1];
  gridTicks.forEach((f) => {
    const y = (PAD_T + f * plotH).toFixed(1);
    const isZero = Math.abs(f - 0.5) < 1e-6;
    gridHtml += '<line class="' + (isZero ? 'dp-intra-zero' : 'dp-grid-line')
      + '" x1="' + PAD_L + '" y1="' + y + '" x2="' + (W - PAD_R) + '" y2="' + y + '"></line>';
    const rv = idxExt.hi - f * (idxExt.hi - idxExt.lo);
    const rvStr = (rv > 0.005 ? '+' : '') + rv.toFixed(compact ? 1 : 2) + '%';
    gridHtml += '<text class="dp-axis-lbl dp-axis-lbl-r" font-size="' + tickFont + '" x="' + (W - PAD_R + 4) + '" y="' + (Number(y) + 3).toFixed(1) + '">'
      + esc(rvStr) + '</text>';
    if (settings.showPremium) {
      const lv = premExt.hi - f * (premExt.hi - premExt.lo);
      const lvStr = (lv > 0.05 ? '+' : '') + Math.round(lv) + 'bp';
      gridHtml += '<text class="dp-axis-lbl" font-size="' + tickFont + '" x="' + (PAD_L - 4) + '" y="' + (Number(y) + 3).toFixed(1) + '" text-anchor="end">'
        + esc(lvStr) + '</text>';
    } else if (f === 1 || f === 0.5) {
      const av = f === 1 ? 0 : (maxAmt * 0.5);
      gridHtml += '<text class="dp-axis-lbl" font-size="' + tickFont + '" x="' + (PAD_L - 4) + '" y="' + (Number(y) + 3).toFixed(1) + '" text-anchor="end">'
        + esc(av.toFixed(1) + '亿') + '</text>';
    }
  });

  const midX = ((xAt(middayIdx) + xAt(Math.min(middayIdx + 1, nSlots - 1))) / 2).toFixed(1);
  gridHtml += '<line class="dp-intra-midday" x1="' + midX + '" y1="' + PAD_T + '" x2="' + midX + '" y2="' + barBaseY + '"></line>';

  // X 轴固定时间标签
  const xMarks = [
    { i: 0, lbl: '09:30' },
    { i: middayIdx, lbl: '11:30' },
    { i: nSlots - 1, lbl: '15:00' },
  ];
  let xAxisHtml = '';
  xMarks.forEach((mk, idx) => {
    const anchor = idx === 0 ? 'start' : (idx === xMarks.length - 1 ? 'end' : 'middle');
    const x = idx === 0 ? PAD_L : (idx === xMarks.length - 1 ? (W - PAD_R) : Number(midX));
    xAxisHtml += '<text class="dp-axis-lbl" font-size="' + tickFont + '" x="' + x.toFixed(1) + '" y="' + (H - 5) + '" text-anchor="' + anchor + '">'
      + esc(mk.lbl) + '</text>';
  });

  // 成交额柱状图
  let barsHtml = '';
  for (let i = 0; i < nSlots; i += 1) {
    const bk = buckets[i];
    if (!bk || bk.a <= 0) continue;
    const x = (xAt(i) - barW / 2).toFixed(1);
    const y = yAmt(bk.a);
    const h = Math.max(1.2, barBaseY - y);
    let cls = 'dp-intra-bar';
    if (bk.isProtect) cls += ' is-surge is-protect';
    else if (bk.isSurge) cls += ' is-surge';
    barsHtml += '<rect class="' + cls + '" x="' + x + '" y="' + y.toFixed(1)
      + '" width="' + barW.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="0.6"></rect>';
  }

  // 可选 5 日同分基线虚线
  let baseLineHtml = '';
  if (settings.showBaseline) {
    const bd = buildPolylinePath(buckets, (bk) => (bk.b > 0 ? bk.b : null), xAt, yAmt);
    if (bd) {
      baseLineHtml = '<path class="dp-intra-base" d="' + bd + '"></path>';
    }
  }

  // 指数分时主线（橙色）
  const idxPath = buildPolylinePath(buckets, (bk) => bk.i, xAt, yIdx);
  const idxLineHtml = idxPath ? ('<path class="dp-intra-idx" d="' + idxPath + '"></path>') : '';

  // 可选 ETF-指数溢价差曲线（蓝色）
  let premLineHtml = '';
  if (settings.showPremium) {
    const pd = buildPolylinePath(buckets, (bk) => bk.p, xAt, yPrem);
    if (pd) {
      premLineHtml = '<path class="dp-intra-prem" d="' + pd + '"></path>';
    }
  }

  // 同步十字线 & 高亮点（初始隐藏）
  const crossHtml = ''
    + '<line class="dp-cross-x" x1="0" y1="' + PAD_T + '" x2="0" y2="' + barBaseY + '" hidden></line>'
    + '<circle class="dp-cross-dot-r" cx="0" cy="0" r="' + (compact ? '3' : '3.6') + '" hidden></circle>'
    + '<circle class="dp-cross-dot-l" cx="0" cy="0" r="' + (compact ? '2.8' : '3.4') + '" hidden></circle>';

  const svgHtml = '<div class="dp-svg-wrap dp-svg-wrap-intra" data-dp-svg-wrap="1" data-dp-chart-id="' + esc(idxId) + '">'
    + '<svg class="dp-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc((idxObj && idxObj.name) || idxId) + '盘中分时追踪">'
    + gridHtml
    + barsHtml
    + baseLineHtml
    + idxLineHtml
    + premLineHtml
    + crossHtml
    + xAxisHtml
    + '</svg>'
    + (compact ? '' : '<div class="dp-tooltip" data-dp-tip="1" hidden></div>')
    + '</div>';

  return {
    svgHtml,
    ctx: {
      isIntraday: true,
      idxId,
      idxObj,
      compact,
      W,
      H,
      PAD_L,
      PAD_R,
      PAD_T,
      PAD_B,
      plotW,
      plotH,
      slots,
      buckets,
      xAt,
      yIdx,
      yPrem,
      yAmt,
      showPremium: Boolean(settings.showPremium),
    },
  };
}

/**
 * 格式化盘中追踪卡头动态读数（悬停时显示指定槽位明细，默认显示当日实时汇总）。
 */
export function formatIntradayReadout(idxObj, bucket, settings) {
  const showRatio = !settings || settings.showCumRatio !== false;
  if (bucket) {
    const idxCls = signCls(bucket.i);
    const premCls = signCls(bucket.p);
    const surgeTag = bucket.isSurge
      ? ('<span class="dp-intra-pill' + (bucket.isProtect ? ' is-protect' : '') + '">' + esc(bucket.tag || '突击') + '</span>')
      : '';
    return '<span class="dp-mcard-dt">' + esc(bucket.t) + '</span>'
      + '<span class="dp-mcard-pen">' + esc(fmtYiCompact(bucket.a, 2)) + '</span>'
      + (showRatio ? ('<span class="dp-mcard-chg ' + (bucket.isSurge ? 'dp-up' : 'dp-dim') + '">' + esc(fmtRatio(bucket.ratio)) + '</span>') : '')
      + '<span class="dp-mcard-chg ' + idxCls + '">' + esc(pct(bucket.i, 2)) + '</span>'
      + (settings && settings.showPremium ? ('<span class="dp-mcard-idx ' + premCls + '">' + esc(fmtBp(bucket.p)) + '</span>') : '')
      + surgeTag;
  }

  const sm = (idxObj && idxObj.summary) || {};
  const idxCls = signCls(sm.idx_pct);
  const premCls = signCls(sm.prem_bp);
  const ratioCls = (num(sm.cum_ratio) !== null && num(sm.cum_ratio) >= 1.5) ? 'dp-up' : 'dp-dim';
  return '<span class="dp-mcard-pen">' + esc(fmtYiCompact(sm.amt_yi, 1)) + '</span>'
    + (showRatio ? ('<span class="dp-mcard-chg ' + ratioCls + '">量比' + esc(fmtRatio(sm.cum_ratio)) + '</span>') : '')
    + '<span class="dp-mcard-chg ' + idxCls + '">指' + esc(pct(sm.idx_pct, 2)) + '</span>'
    + (settings && settings.showPremium ? ('<span class="dp-mcard-idx ' + premCls + '">' + esc(fmtBp(sm.prem_bp)) + '</span>') : '');
}

/**
 * 渲染盘中异动页内顶部横幅（归并最新一波同槽位突击事件，可一键定位十字线或暂隐当前波次）。
 */
export function renderIntradayAlertBanner(timeline, meta, settings, dismissedKey = '') {
  if (!settings || settings.showBanner === false) return '';
  const events = Array.isArray(timeline) ? timeline : [];
  if (!events.length) return '';
  const latestT = events[0].t;
  const wave = events.filter((ev) => ev.t === latestT).slice(0, 3);
  if (!wave.length) return '';

  const waveKey = ((meta && meta.date) || '') + '|' + latestT + '|' + wave.map((e) => e.index_id).join(',');
  if (dismissedKey && dismissedKey === waveKey) return '';

  const isProtect = wave.some((e) => e.isProtect);
  const badgeText = wave.length >= 2 ? (wave.length + '指共振') : (wave[0].tag || '突击放量');
  const summaryParts = wave.map((ev) => (
    '<span class="dp-intra-banner-chip">'
    + '<b>' + esc(ev.short_name) + '</b> '
    + esc(fmtRatio(ev.ratio)) + '(' + esc(fmtYiCompact(ev.amt_yi, 1)) + ')'
    + ' <span class="' + signCls(ev.idx_pct) + '">' + esc(pct(ev.idx_pct, 2)) + '</span>'
    + '</span>'
  )).join('<span class="dp-dim">·</span>');

  const lead = wave[0];
  return '<div class="dp-intra-banner' + (isProtect ? ' is-protect' : '') + '" data-dp-intra-banner="1" role="status">'
    + '<div class="dp-intra-banner-main">'
    + '<span class="dp-intra-banner-icon">⚡</span>'
    + '<span class="dp-intra-pill' + (isProtect ? ' is-protect' : '') + '">' + esc(badgeText) + '</span>'
    + '<span class="dp-mcard-dt">' + esc(latestT) + '</span>'
    + '<span class="dp-intra-banner-items">' + summaryParts + '</span>'
    + '</div>'
    + '<div class="dp-intra-banner-acts">'
    + '<button type="button" class="dp-btn dp-btn-outline dp-btn-xs"'
    + ' data-dp-banner-jump="' + esc(String(lead.slotIdx != null ? lead.slotIdx : 0)) + '"'
    + ' data-dp-banner-idx="' + esc(lead.index_id) + '">定位该时刻</button>'
    + '<button type="button" class="dp-btn dp-btn-outline dp-btn-xs"'
    + ' data-dp-banner-dismiss="' + esc(waveKey) + '" title="暂隐本波异动提醒（出现新异动将重新提醒）">×</button>'
    + '</div>'
    + '</div>';
}

/**
 * 渲染盘中追踪底行右侧（span 2）综合看板：左=盘中四象限实时资金分布，右=突击放量异动时间轴。
 */
export function renderIntradayMatrixOverview(quadrants, timeline, meta, settings) {
  const quads = Array.isArray(quadrants) ? quadrants : [];
  const quadHtml = quads.length
    ? ('<div class="dp-ov-quad-mini">'
      + quads.map((q) => {
        const pCls = signCls(q.idx_pct);
        const rStr = num(q.cum_ratio) !== null ? (q.cum_ratio.toFixed(1) + 'x') : '—';
        return '<div class="dp-ov-quad-cell">'
          + '<span class="dp-ov-q-left"><span>' + esc(q.name) + '</span> <b>' + esc(q.share_pct != null ? (q.share_pct.toFixed(0) + '%') : '—') + '</b></span>'
          + '<span class="dp-ov-q-right"><span class="dp-dim">' + esc(fmtYiCompact(q.amt_yi, 0)) + '·' + esc(rStr) + '</span>'
          + ' <span class="' + pCls + '">' + esc(pct(q.idx_pct, 1)) + '</span></span>'
          + '</div>';
      }).join('')
      + '</div>')
    : '<div class="dp-dim">暂无四象限分时汇总</div>';

  const events = Array.isArray(timeline) ? timeline : [];
  const gran = (settings && settings.granularity) || '5m';
  const thresh = (settings && settings.surgeThresh) || 2.0;
  const tlHtml = events.length
    ? ('<div class="dp-intra-tl">'
      + events.slice(0, 4).map((ev) => {
        const cls = 'dp-surge-item' + (ev.isProtect ? ' is-high' : '');
        const bCls = 'dp-surge-badge' + (ev.isProtect ? ' is-high' : '');
        const pCls = signCls(ev.idx_pct);
        return '<div class="' + cls + '" data-dp-select-idx="' + esc(ev.index_id) + '" data-dp-intra-ev="1"'
          + ' title="点击切换底部 ETF 成交明细">'
          + '<span class="dp-surge-main">'
          + '<span class="dp-mcard-dt">' + esc(ev.t) + '</span>'
          + '<span class="' + bCls + '">' + esc(ev.tag) + '</span>'
          + '<span class="dp-intra-ev-name">' + esc(ev.short_name) + '</span>'
          + '<span class="dp-surge-tag">' + esc(fmtYiCompact(ev.amt_yi, 1)) + ' (' + esc(fmtRatio(ev.ratio)) + ')</span>'
          + '</span>'
          + '<span class="dp-surge-meta">'
          + '<span class="' + pCls + '">' + esc(pct(ev.idx_pct, 2)) + '</span>'
          + '<span class="dp-dim">' + esc(fmtBp(ev.prem_bp)) + '</span>'
          + '</span>'
          + '</div>';
      }).join('')
      + '</div>')
    : '<div class="dp-dim">当前 ' + esc(gran) + ' / ≥' + esc(String(thresh)) + 'x 暂无显著突击放量脉冲</div>';

  const baseLbl = (meta && meta.baseline_source === '5d_same_min') ? '5日同分基线' : '20日U型基线';
  return '<div class="dp-mcard-overview" data-dp-overview="1" data-dp-intra-overview="1">'
    + '<div class="dp-ov-top">'
    + '<div class="dp-ov-block">'
    + '<div class="dp-ov-hd"><span>盘中宽基资金四象限</span><span class="dp-dim">核心19只ETF实时成交</span></div>'
    + quadHtml
    + '</div>'
    + '<div class="dp-ov-block dp-ov-sentinel">'
    + '<div class="dp-ov-hd"><span>突击放量时间轴</span><span class="dp-dim">' + esc(gran) + ' · ≥' + esc(String(thresh)) + 'x · ' + esc(baseLbl) + '</span></div>'
    + tlHtml
    + '</div>'
    + '</div>'
    + '<div class="dp-ov-tips">'
    + '<span><span class="dp-kbd">悬停</span>7图同步分钟十字线</span>'
    + '<span><span class="dp-kbd">右键指数</span>打开K线/自选菜单</span>'
    + '<span><span class="dp-kbd">柱红/橙</span>超阈值突击放量</span>'
    + '<span><span class="dp-kbd">蓝线</span>ETF−指数溢价(bp)</span>'
    + '</div>'
    + '</div>';
}

/**
 * 渲染盘中追踪底部 ETF 篮子实时成交明细表（保留右键菜单交互）。
 */
export function renderIntradayEtfTable(idxObj, meta) {
  const etfs = (idxObj && Array.isArray(idxObj.etfs)) ? idxObj.etfs : [];
  const title = (idxObj && (idxObj.name || idxObj.short_name)) || '全A';
  const rowsHtml = etfs.length
    ? etfs.slice(0, 15).map((e) => {
      const c6 = code6(e.code || e.ts_code);
      const ts = e.ts_code || c6;
      const nm = e.name || c6;
      const rCls = (num(e.ratio) !== null && num(e.ratio) >= 1.8) ? 'dp-up' : 'dp-dim';
      return '<tr data-ctx="stock" data-code="' + esc(ts) + '" data-name="' + esc(nm) + '">'
        + '<td><span class="dp-etf-code" data-open-kline="' + esc(ts) + '" data-open-name="' + esc(nm) + '" data-code="' + esc(ts) + '">' + esc(c6) + '</span></td>'
        + '<td>' + esc(nm) + '</td>'
        + '<td>' + esc(e.index_name || title) + '</td>'
        + '<td class="dp-num"><b>' + esc(fmtYiCompact(e.amt_yi, 2)) + '</b></td>'
        + '<td class="dp-num dp-dim">' + esc(fmtYiCompact(e.avg20_yi, 1)) + '</td>'
        + '<td class="dp-num ' + rCls + '">' + esc(fmtRatio(e.ratio)) + '</td>'
        + '<td class="dp-num ' + signCls(e.pct) + '">' + esc(pct(e.pct, 2)) + '</td>'
        + '<td class="dp-num ' + signCls(e.prem_bp) + '">' + esc(fmtBp(e.prem_bp)) + '</td>'
        + '</tr>';
    }).join('')
    : '<tr><td colspan="8" class="dp-dim">暂无成分 ETF 盘中分时明细</td></tr>';

  const asof = (meta && meta.asof) || '—';
  const dateStr = (meta && meta.date) || '';
  return '<div class="dp-card dp-intra-etf-card" data-dp-bottom="1" data-dp-etf-card="1">'
    + '<div class="dp-card-hd">'
    + '<span class="dp-card-title">' + esc(title) + ' · 汇金核心 ETF 篮子实时成交（' + esc(String(etfs.length)) + '只）</span>'
    + '<span class="dp-card-sub">' + esc(dateStr) + ' 截至 ' + esc(asof) + ' · 表格支持右键跳K线</span>'
    + '</div>'
    + '<div class="dp-tbl-wrap"><table class="dp-tbl">'
    + '<thead><tr>'
    + '<th>代码</th><th>名称</th><th>归属指数</th>'
    + '<th class="dp-num">当日成交</th><th class="dp-num">20日均额</th>'
    + '<th class="dp-num">折算量比</th><th class="dp-num">涨跌幅</th><th class="dp-num">相对溢价</th>'
    + '</tr></thead>'
    + '<tbody>' + rowsHtml + '</tbody>'
    + '</table></div>'
    + '</div>';
}
