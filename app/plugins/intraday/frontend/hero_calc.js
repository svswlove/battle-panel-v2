/**
 * intraday 卡 · Hero 双大窗纯计算与 SVG 路径层（无 DOM / 无 fetch / 零裸色）。
 *
 * 承担：
 *   1. 左大窗（A股：6 大核心指数自由开关 + 底部半透明量比/成交额柱）的紧贴非对称 Y 轴与折线；
 *   2. 右大窗（美日韩：实时 08:00–15:00 同轴 vs 美股 0%–100% 进度）的满高绘图与折线；
 *   3. 双向时间轴联动（左窗 241 槽位 ↔ 右窗北京时间 HH:MM 或 0%–100% 进度）。
 */

export const HERO_W = 600;
export const HERO_H = 196;
export const HERO_ML = 48;
export const HERO_MR = 12;
export const HERO_MT = 12;
export const HERO_MB = 22;
export const HERO_VOL_H = 38;
export const FULL_PLOT_H = HERO_H - HERO_MT - HERO_MB;
export const LEFT_PRICE_H = FULL_PLOT_H - HERO_VOL_H - 6;
export const LEFT_VOL_TOP = HERO_MT + LEFT_PRICE_H + 6;
export const MIN_RANGE_SPAN = 0.4;
export const RANGE_PAD_RATIO = 0.10;
export const ASHARE_SLOTS = 241;

export const ASIAN_START_MIN = 8 * 60;       // 08:00
export const ASIAN_END_MIN = 15 * 60;        // 15:00
export const ASIAN_SPAN_MIN = ASIAN_END_MIN - ASIAN_START_MIN; // 420
export const ASHARE_OPEN_MIN = 9 * 60 + 30;  // 09:30

/** 左大窗 A 股 6 大核心指标（全A、沪深300 默认开，其余按需点击加载） */
export const HERO_ASHARE_SPECS = [
  { ts: '880008.SH', name: '全A', tone: 'var(--accent)', defaultOn: true },
  { ts: '000016.SH', name: '上证50', tone: 'var(--mf-orange)', defaultOn: false },
  { ts: '000300.SH', name: '沪深300', tone: 'var(--cyan-300)', defaultOn: true },
  { ts: '000905.SH', name: '中证500', tone: 'var(--purple-300)', defaultOn: false },
  { ts: '399006.SZ', name: '创业板', tone: 'var(--up)', defaultOn: false },
  { ts: '000688.SH', name: '科创板', tone: 'var(--warn)', defaultOn: false },
];

/** 右大窗 · 实时模式（08:00–15:00 北京时间同轴） */
export const ASIAN_SPECS = [
  { code: '^N225', name: '日本', tone: 'var(--up)' },
  { code: '^KS11', name: '韩国', tone: 'var(--cyan-300)' },
  { code: 'NQ=F', name: '纳指期货', tone: 'var(--mf-orange)' },
];

/** 右大窗 · 美股模式（仅美股三大指数，绝不塞入日韩） */
export const US_SPECS = [
  { code: '^IXIC', name: '纳斯达克', tone: 'var(--accent)' },
  { code: '^GSPC', name: '标普500', tone: 'var(--cyan-300)' },
  { code: '^DJI', name: '道琼斯', tone: 'var(--purple-300)' },
];

const finite = (v) => {
  if (v == null || v === '') return null;
  const n = Number(v);
  return isFinite(n) ? n : null;
};

const pad2 = (n) => (n < 10 ? '0' : '') + n;

/** "HH:MM" → 分钟数；非法返回 null */
export function hmToMin(hhmm) {
  const s = String(hhmm || '').trim();
  const m = /^(\d{1,2}):(\d{2})/.exec(s);
  if (!m) return null;
  const hh = Number(m[1]);
  const mm = Number(m[2]);
  if (hh < 0 || hh > 23 || mm < 0 || mm > 59) return null;
  return hh * 60 + mm;
}

/** 分钟数 → "HH:MM" */
export function minToHm(mins) {
  const m = Math.max(0, Math.min(23 * 60 + 59, Math.round(mins)));
  return pad2(Math.floor(m / 60)) + ':' + pad2(m % 60);
}

/** 亚盘同轴 X 像素（08:00–15:00 映射到 plotL..plotL+plotW） */
export function asianX(hhmm, plotL, plotW) {
  const m = hmToMin(hhmm);
  if (m == null) return null;
  const frac = Math.max(0, Math.min(1, (m - ASIAN_START_MIN) / ASIAN_SPAN_MIN));
  return plotL + frac * plotW;
}

/** 槽位 X 像素（0..n-1 映射到 plotL..plotL+plotW） */
export function slotX(idx, count, plotL, plotW) {
  const n = Math.max(2, count || ASHARE_SLOTS);
  const frac = Math.max(0, Math.min(1, idx / (n - 1)));
  return plotL + frac * plotW;
}

/** 左窗槽位 → 北京时间 HH:MM */
export function aShareSlotToTime(slotIdx, slots) {
  if (Array.isArray(slots) && slots[slotIdx]) return String(slots[slotIdx]);
  const i = Math.max(0, Math.min(ASHARE_SLOTS - 1, Math.round(slotIdx || 0)));
  if (i <= 120) return minToHm(9 * 60 + 30 + i);
  return minToHm(13 * 60 + (i - 120));
}

/** 北京时间 HH:MM → 左窗对应槽位与交易时段标记 */
export function timeToAShareSlot(hhmm, slots) {
  const m = hmToMin(hhmm);
  if (m == null) return { slot: 0, phase: 'pre' };
  const s = minToHm(m);
  if (Array.isArray(slots) && slots.length) {
    const exact = slots.indexOf(s);
    if (exact >= 0) return { slot: exact, phase: 'live' };
  }
  if (m < 9 * 60 + 30) return { slot: 0, phase: 'pre' };
  if (m <= 11 * 60 + 30) return { slot: m - (9 * 60 + 30), phase: 'live' };
  if (m < 13 * 60) return { slot: 120, phase: 'lunch' };
  if (m === 13 * 60) return { slot: 120, phase: 'live' };
  if (m <= 15 * 60) return { slot: 120 + (m - 13 * 60), phase: 'live' };
  return { slot: ASHARE_SLOTS - 1, phase: 'post' };
}

/** 右窗实时同轴 viewBox X → 北京时间 HH:MM */
export function asianTimeAtX(vbX, plotL, plotW) {
  const frac = Math.max(0, Math.min(1, (vbX - plotL) / (plotW || 1)));
  return minToHm(ASIAN_START_MIN + frac * ASIAN_SPAN_MIN);
}

/** viewBox X → 槽位索引（0..count-1） */
export function slotAtX(vbX, plotL, plotW, count) {
  const n = Math.max(2, count || ASHARE_SLOTS);
  const frac = Math.max(0, Math.min(1, (vbX - plotL) / (plotW || 1)));
  return Math.round(frac * (n - 1));
}

/**
 * 紧贴非对称 Y 轴范围：贴合真实 [min, max]，跨度不低于 minSpan（默认 0.4%），
 * 上下各留 padRatio（默认 10%）边距，不强制以 0 对称。
 */
export function tightRange(arrays, minSpan = MIN_RANGE_SPAN, padRatio = RANGE_PAD_RATIO) {
  let minV = Infinity;
  let maxV = -Infinity;
  (arrays || []).forEach((arr) => {
    (arr || []).forEach((v) => {
      const n = finite(v);
      if (n != null) {
        if (n < minV) minV = n;
        if (n > maxV) maxV = n;
      }
    });
  });
  const floorSpan = (minSpan > 0 ? minSpan : MIN_RANGE_SPAN);
  const ratio = (padRatio >= 0 ? padRatio : RANGE_PAD_RATIO);
  if (!isFinite(minV) || !isFinite(maxV)) {
    const half = Math.ceil((floorSpan / 2) * 100) / 100;
    return { lo: -half, hi: half };
  }
  let baseLo = minV;
  let baseHi = maxV;
  const rawSpan = baseHi - baseLo;
  if (rawSpan < floorSpan) {
    const mid = (baseLo + baseHi) / 2;
    baseLo = mid - floorSpan / 2;
    baseHi = mid + floorSpan / 2;
  }
  const pad = (baseHi - baseLo) * ratio;
  let lo = Math.floor((baseLo - pad) * 100) / 100;
  let hi = Math.ceil((baseHi + pad) * 100) / 100;
  if (hi <= lo) {
    lo = Math.round((baseLo - floorSpan / 2) * 100) / 100;
    hi = Math.round((baseHi + floorSpan / 2) * 100) / 100;
  }
  return { lo, hi };
}

/** 按非对称范围 {lo, hi} 将数值映射到 plotT..plotT+plotH */
export function yAtRange(val, range, plotT, plotH) {
  const r = (range && typeof range === 'object') ? range : { lo: -0.5, hi: 0.5 };
  const span = r.hi - r.lo;
  if (!(span > 0)) return plotT + plotH / 2;
  const frac = Math.max(0, Math.min(1, (Number(val) - r.lo) / span));
  return plotT + plotH * (1 - frac);
}

/** 槽位序列 → 连续折线 SVG path（缺值断开，不插值） */
export function slotLinePath(vals, range, plotL, plotW, plotT, plotH) {
  const arr = vals || [];
  const n = arr.length;
  if (n < 2) return '';
  let d = '';
  let pen = false;
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) { pen = false; continue; }
    const x = slotX(i, n, plotL, plotW).toFixed(1);
    const y = yAtRange(v, range, plotT, plotH).toFixed(1);
    d += (pen ? 'L' : 'M') + x + ' ' + y + ' ';
    pen = true;
  }
  return d.trim();
}

/** 北京时间点列 [{t, pct}] → 亚盘同轴折线 SVG path（>5min 断档则断笔） */
export function asianPointsPath(points, range, plotL, plotW, plotT, plotH) {
  const arr = points || [];
  if (arr.length < 2) return '';
  let d = '';
  let prevMin = null;
  for (let i = 0; i < arr.length; i += 1) {
    const pt = arr[i];
    const v = pt ? finite(pt.pct) : null;
    const m = pt ? hmToMin(pt.t) : null;
    if (v == null || m == null || m < ASIAN_START_MIN || m > ASIAN_END_MIN) {
      prevMin = null;
      continue;
    }
    const x = asianX(pt.t, plotL, plotW);
    const y = yAtRange(v, range, plotT, plotH);
    const brk = prevMin == null || (m - prevMin) > 5;
    d += (brk ? 'M' : 'L') + x.toFixed(1) + ' ' + y.toFixed(1) + ' ';
    prevMin = m;
  }
  return d.trim();
}

/** 在 [{t, pct}] 中按 HH:MM 查找精确或邻近（±3min 内）点值 */
export function lookupPointAtTime(points, hhmm, maxDiffMin) {
  const target = hmToMin(hhmm);
  const arr = points || [];
  if (target == null || !arr.length) return null;
  const lim = maxDiffMin == null ? 3 : maxDiffMin;
  let best = null;
  let bestD = Infinity;
  for (let i = 0; i < arr.length; i += 1) {
    const pt = arr[i];
    const m = pt ? hmToMin(pt.t) : null;
    const v = pt ? finite(pt.pct) : null;
    if (m == null || v == null) continue;
    const d = Math.abs(m - target);
    if (d < bestD) { bestD = d; best = { t: pt.t, pct: v }; }
  }
  return bestD <= lim ? best : null;
}

/** 左大窗底部半透明量比/成交额对比柱（今日分钟额归一化，按量比或涨跌分色） */
export function heroVolBars(primarySeries, secondarySeries, basePrimary, plotL, plotW, volTop, volH) {
  const s = (primarySeries && primarySeries.ok && primarySeries.maxAmt > 0)
    ? primarySeries
    : ((secondarySeries && secondarySeries.ok && secondarySeries.maxAmt > 0) ? secondarySeries : null);
  if (!s) return { up: '', down: '', ratio: null };
  const amts = s.amt || [];
  const cum = s.cum || [];
  const closes = s.close || [];
  const n = amts.length;
  const top = finite(s.maxAmt);
  if (!(top > 0) || !n) return { up: '', down: '', ratio: null };
  const base = Array.isArray(basePrimary) ? basePrimary : null;
  const up = [];
  const down = [];
  const bottomY = volTop + volH;
  for (let i = 0; i < n; i += 1) {
    const a = finite(amts[i]);
    if (a == null || a <= 0) continue;
    const x = slotX(i, n, plotL, plotW).toFixed(1);
    const barH = Math.max(0.8, (a / top) * volH);
    const cmd = 'M' + x + ' ' + bottomY.toFixed(1) + 'V' + (bottomY - barH).toFixed(1);
    let isUp = true;
    if (base && finite(cum[i]) != null && finite(base[i]) > 0) {
      isUp = cum[i] >= base[i];
    } else if (i > 0 && finite(closes[i]) != null && finite(closes[i - 1]) != null) {
      isUp = closes[i] >= closes[i - 1];
    }
    (isUp ? up : down).push(cmd);
  }
  const at = s.filled > 0 ? s.filled - 1 : 0;
  const curCum = finite(s.lastCum);
  const bVal = base ? finite(base[at]) : null;
  const ratio = (curCum != null && bVal != null && bVal > 0) ? Math.round((curCum / bVal) * 100) / 100 : null;
  return { up: up.join(' '), down: down.join(' '), ratio: ratio };
}
