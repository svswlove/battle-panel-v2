/**
 * K 线插件 · 多股并列对比浮窗（原生 ES module，零外部依赖）
 * ----------------------------------------------------------------------------
 * 场景：从任意标的列表把多只股票摆在同一张网格里，同周期对比走势、同步拖动游标对拍。
 *
 * 设计取舍（与 intraday/frontend/indexgrid.js 同款观感，但绘图复用 kline 既有 canvas）：
 *   1. 不重写画图：蜡烛直接复用 frontend.js::drawDaily，分时复用 drawIntraday(cv, d, null)；
 *      游标竖线用绝对定位 DOM 元素（.kcmp-cur），pointermove 只改 left + 格头读数，绝不重画蜡烛。
 *   2. 跨格游标按**自右端对齐**（j = nOther - (nRef - i)）：个股停牌/次新导致根数不等时，
 *      最新交易日永远对齐在右侧；早于某票上市日的游标位直接标越界，不强行吸附到首根编造数据。
 *   3. 限并发 3 + 单格容错：避免同时打爆 eltdx 单连接；单票失败只在该格展示原因，不动其余格。
 *   4. import 期零 DOM 副作用（样式在 openCompare 时按 id 去重注入），纯函数直接给 node 单测调用。
 */

import { drawDaily, drawIntraday } from '../frontend.js?v=0.9.67';
import { GEOM } from './marks.js?v=0.9.67';
import { injectCompareCss } from './compare.css.js?v=0.9.67';

export const MODAL_ID = 'klineCompare';
export const OVERLAY_KEY = 'compare';
export const COLS_KEY = 'kcmp_cols';
export const PERIOD_KEY = 'kcmp_period';

export const COLS_DEFAULT = 3;
export const DEFAULT_PERIOD = 'd';
export const DEFAULT_CODES = 6;
export const MAX_CODES = 9;
export const CONCURRENCY = 3;
export const CANDLE_LIMIT = 240;
export const BG_LIMIT = 120;

/**
 * 周期表：compat 为空表示走分时接口（api.get('/intraday/' + code)），
 * 非空表示走绝对路径 GET /api/kline/{code}?period={compat}&limit=240。
 */
export const PERIODS = [
  { key: 'intraday', label: '分时', compat: null },
  { key: 'd', label: '日线', compat: 'd' },
  { key: 'w', label: '周线', compat: 'w' },
  { key: 'm5', label: '5分', compat: 'm5' },
  { key: 'm15', label: '15分', compat: 'm15' },
  { key: 'm30', label: '30分', compat: 'm30' },
  { key: 'm60', label: '60分', compat: 'm60' },
];

const PERIOD_ALIASES = {
  t: 'intraday',
  daily: 'd',
  weekly: 'w',
};

let _active = null;

// ============================================================================
// 纯函数层（无 DOM / 无网络，node 单测直接打）
// ============================================================================

function finite(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

/** 周期键归一化：接受别名 t/daily/weekly，未知值回落 fallback。 */
export function normalizePeriod(raw, fallback) {
  const fb = fallback === undefined ? DEFAULT_PERIOD : fallback;
  const k0 = String(raw == null ? '' : raw).trim().toLowerCase();
  if (!k0) return fb;
  const k = Object.prototype.hasOwnProperty.call(PERIOD_ALIASES, k0) ? PERIOD_ALIASES[k0] : k0;
  return PERIODS.some((p) => p.key === k) ? k : fb;
}

/** 查询周期定义；未知周期返回 null。 */
export function periodSpec(period) {
  const k = normalizePeriod(period, null);
  if (!k) return null;
  return PERIODS.find((p) => p.key === k) || null;
}

/**
 * 周期 → compat `/api/kline` 档名。
 * 分时走插件 /intraday 通道，不进 /api/kline，因此返回 null；非法周期同样返回 null。
 */
export function compatPeriod(period) {
  const spec = periodSpec(period);
  return spec ? spec.compat : null;
}

/** 同花顺板块/概念指数身份码（*.TI）。 */
export function isTiCode(code) {
  return /\.TI$/i.test(String(code == null ? '' : code).trim());
}

/**
 * 板块指数码在非日/周周期上的不可用原因。
 * ths_index.db 只存日/周线，把 .TI 送往分钟或分时通道必然 400，提前拦截并给出可见中文原因。
 */
export function tiUnsupportedReason(code, period) {
  const c = String(code == null ? '' : code).trim().toUpperCase();
  const p = normalizePeriod(period, null);
  if (!isTiCode(c) || !p || p === 'd' || p === 'w') return '';
  return p === 'intraday'
    ? '板块指数只有日线/周线，无分时数据（' + c + '）'
    : '板块指数只有日线/周线，无分钟数据（' + c + '）';
}

/** 列数夹在 1..4，非法值回落 fallback。 */
export function clampCols(v, fallback) {
  const fb = fallback === undefined ? COLS_DEFAULT : fallback;
  const n = Math.floor(Number(v));
  return (Number.isFinite(n) && n >= 1 && n <= 4) ? n : fb;
}

/**
 * codes 去重保序（不截断）。
 * 接受 {code, name} 或纯字符串；大小写归一去重，若先出现的同名条缺 name 则用后续重复项回填。
 */
export function dedupCodes(codes) {
  const list = Array.isArray(codes) ? codes : [];
  const out = [];
  const seen = Object.create(null);
  for (let i = 0; i < list.length; i += 1) {
    const raw = list[i];
    const codeRaw = typeof raw === 'string' ? raw : (raw && raw.code);
    const code = String(codeRaw == null ? '' : codeRaw).trim().toUpperCase();
    if (!code || code === 'NULL' || code === 'UNDEFINED') continue;
    const nameRaw = (raw && typeof raw === 'object' && raw.name != null) ? String(raw.name).trim() : '';
    if (seen[code]) {
      if (!seen[code].name && nameRaw) seen[code].name = nameRaw;
      continue;
    }
    const item = { code: code, name: nameRaw };
    seen[code] = item;
    out.push(item);
  }
  return out;
}

/**
 * codes 去重 + 截断：默认取 6 只，硬上限 9 只（防止同时拉过多标把行情连接打满）。
 */
export function normalizeCodes(codes, max) {
  const all = dedupCodes(codes);
  const rawCap = max == null ? DEFAULT_CODES : Math.floor(Number(max));
  const cap = Number.isFinite(rawCap)
    ? Math.max(1, Math.min(MAX_CODES, rawCap))
    : DEFAULT_CODES;
  return all.slice(0, cap);
}

/**
 * 跨格游标自右端对齐：
 *   otherIdx = nOther - (nRef - i)
 * 保证最新一根（右端）跨股严丝合缝；越界（< 0 或 >= nOther）或非法参数返回 null，不强行钳位。
 */
export function alignFromRight(i, nRef, nOther) {
  const idx = finite(i);
  const nr = finite(nRef);
  const no = finite(nOther);
  if (idx === null || nr === null || no === null) return null;
  if (!Number.isInteger(idx) || !Number.isInteger(nr) || !Number.isInteger(no)) return null;
  if (nr <= 0 || no <= 0 || idx < 0 || idx >= nr) return null;
  const j = no - (nr - idx);
  return (j >= 0 && j < no) ? j : null;
}

/**
 * compat `/api/kline` 的 bar（t/o/h/l/c/v/amount/yellow/white/chg）→ drawDaily 通用 bar。
 * 与 frontend/overlay.js::toChartBars 同口径，额外保留后端算好的 chg 供格头读数使用。
 */
export function toChartBars(list) {
  return (Array.isArray(list) ? list : []).map((b) => {
    const t = String((b && b.t) || '');
    const o = finite(b && b.o);
    const h = finite(b && b.h);
    const l = finite(b && b.l);
    const c = finite(b && b.c);
    return {
      date: t,
      // 缺失的 OHLC 用 NaN 而非 null：drawDaily 调 Number(b.open)，null 会被强转成 0 把纵轴拉塌
      open: o === null ? NaN : o,
      high: h === null ? NaN : h,
      low: l === null ? NaN : l,
      close: c === null ? NaN : c,
      volume: b && b.v,
      amount: b && b.amount,
      yellow: b && b.yellow,
      white: b && b.white,
      chg: finite(b && b.chg),
    };
  }).filter((b) => Number.isFinite(b.close));
}

/**
 * 把 `/api/p/kline/bg/{code}?limit=120` 的四态背景带按日期对齐到 bars 长度。
 * drawDaily 要求 states.length === bars.length，而蜡烛请求 240 根、背景带 120 根，
 * 不按日期对齐会因长度不等被 drawDaily 直接跳过。
 */
export function alignBgStates(bars, bgPayload) {
  if (!Array.isArray(bars) || !bars.length || !bgPayload) return null;
  const states = Array.isArray(bgPayload.states) ? bgPayload.states : null;
  if (!states || !states.length) return null;
  const dates = Array.isArray(bgPayload.dates) ? bgPayload.dates : null;
  if (dates && dates.length === states.length) {
    const byDate = Object.create(null);
    for (let k = 0; k < dates.length; k += 1) {
      const d8 = String(dates[k] || '').replace(/-/g, '').slice(0, 8);
      if (d8 && states[k]) byDate[d8] = states[k];
    }
    let hit = 0;
    const aligned = bars.map((b) => {
      const d8 = String((b && b.date) || '').replace(/-/g, '').slice(0, 8);
      const s = byDate[d8] || null;
      if (s) hit += 1;
      return s;
    });
    return hit > 0 ? aligned : null;
  }
  return states.length === bars.length ? states.slice() : null;
}

/** 分时 payload → 按槽位索引的查表结构，便于游标 O(1) 读取。 */
export function buildIntradayIndex(d) {
  const payload = d && typeof d === 'object' ? d : {};
  const slots = (payload.session && Array.isArray(payload.session.slots) && payload.session.slots.length)
    ? payload.session.slots.slice() : [];
  const pts = Array.isArray(payload.points) ? payload.points : [];
  const n = slots.length || pts.length;
  const bySlot = new Array(n).fill(null);
  const slotMap = Object.create(null);
  for (let s = 0; s < slots.length; s += 1) slotMap[String(slots[s])] = s;
  for (let k = 0; k < pts.length; k += 1) {
    const pt = pts[k];
    if (!pt) continue;
    let at = null;
    const pi = finite(pt.i);
    if (pi !== null && pi >= 0 && pi < n) {
      at = Math.round(pi);
    } else if (pt.t != null && Object.prototype.hasOwnProperty.call(slotMap, String(pt.t))) {
      at = slotMap[String(pt.t)];
    } else if (k < n) {
      at = k;
    }
    if (at !== null && at >= 0 && at < n) bySlot[at] = pt;
  }
  return {
    slots: slots,
    n: n,
    bySlot: bySlot,
    lastPoint: pts.length ? pts[pts.length - 1] : null,
    pre: finite(payload.pre_close),
  };
}

/** 画布局部横坐标 x → bar/槽位下标（与 marks.js 的 xAt 互逆）。 */
export function indexFromX(x, left, right, n) {
  const X = finite(x);
  const L = finite(left);
  const R = finite(right);
  const N = finite(n);
  if (X === null || L === null || R === null || N === null || N <= 0) return null;
  if (N === 1) return 0;
  const span = R - L;
  if (!(span > 0)) return null;
  const frac = Math.max(0, Math.min(1, (X - L) / span));
  return Math.round(frac * (N - 1));
}

/** bar/槽位下标 → 画布局部横坐标 x（与 marks.js::dailyAxis / intradayAxis 同口径）。 */
export function xForIndex(i, n, left, right) {
  if (!(n > 0)) return left;
  if (n === 1) return left + (right - left) * 0.5;
  return left + (right - left) * (i / (n - 1));
}

/** 单根蜡烛涨跌幅（优先用后端 chg，缺则用上一根收盘算，首根无前收给 null 不编造）。 */
export function candlePct(bars, i) {
  if (!Array.isArray(bars) || i < 0 || i >= bars.length) return null;
  const cur = bars[i];
  if (!cur) return null;
  if (cur.chg != null && Number.isFinite(cur.chg)) return cur.chg;
  if (i > 0 && bars[i - 1] && bars[i - 1].close > 0 && Number.isFinite(cur.close)) {
    return (cur.close / bars[i - 1].close - 1) * 100;
  }
  return null;
}

/** 日期/时间友好展示：日/周线 YYYY-MM-DD，分钟线 MM-DD HH:MM。 */
export function formatDateLabel(raw) {
  const s = String(raw == null ? '' : raw).trim();
  if (/^\d{8}$/.test(s)) return s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8);
  const m = /^(\d{4})(\d{2})(\d{2})\s+(\d{2}:\d{2})/.exec(s);
  if (m) return m[2] + '-' + m[3] + ' ' + m[4];
  return s;
}

/** 单调序号闸门：快切周期时丢弃过期的慢响应。 */
export function latestGate() {
  let seq = 0;
  return {
    begin: () => { seq += 1; return seq; },
    isLatest: (token) => token === seq,
    invalidate: () => { seq += 1; return seq; },
  };
}

/** 限并发任务池（默认 CONCURRENCY = 3）；abort 后未开始的立即退出。 */
export async function pool(items, limit, fn, signal) {
  const arr = Array.isArray(items) ? items : [];
  const out = new Array(arr.length);
  if (!arr.length) return out;
  const cap = Math.max(1, Math.min(Math.floor(Number(limit) || CONCURRENCY), arr.length));
  let next = 0;
  const workers = new Array(cap).fill(0).map(async () => {
    for (;;) {
      if (signal && signal.aborted) return;
      const idx = next;
      next += 1;
      if (idx >= arr.length) return;
      try {
        out[idx] = await fn(arr[idx], idx);
      } catch (e) {
        out[idx] = null;
      }
    }
  });
  await Promise.all(workers);
  return out;
}

// ---------------------------------------------------------------- 存储读写

function getStore(store) {
  if (store) return store;
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null;
  } catch (e) {
    return null;
  }
}

export function readCols(store) {
  const s = getStore(store);
  if (!s) return COLS_DEFAULT;
  try {
    return clampCols(s.getItem(COLS_KEY), COLS_DEFAULT);
  } catch (e) {
    return COLS_DEFAULT;
  }
}

export function writeCols(cols, store) {
  const s = getStore(store);
  const val = clampCols(cols, COLS_DEFAULT);
  if (!s) return val;
  try { s.setItem(COLS_KEY, String(val)); } catch (e) { /* 隐私模式：不存也能用 */ }
  return val;
}

export function readPeriod(store) {
  const s = getStore(store);
  if (!s) return DEFAULT_PERIOD;
  try {
    return normalizePeriod(s.getItem(PERIOD_KEY), DEFAULT_PERIOD);
  } catch (e) {
    return DEFAULT_PERIOD;
  }
}

export function writePeriod(period, store) {
  const s = getStore(store);
  const val = normalizePeriod(period, DEFAULT_PERIOD);
  if (!s) return val;
  try { s.setItem(PERIOD_KEY, val); } catch (e) { /* 隐私模式：不存也能用 */ }
  return val;
}

// ============================================================================
// 取数层（走既有接口，不新造路由）
// ============================================================================

async function fetchCandle(code, period, signal) {
  const tiMsg = tiUnsupportedReason(code, period);
  if (tiMsg) throw new Error(tiMsg);
  const compat = compatPeriod(period);
  if (!compat) throw new Error('不支持的周期：' + period);
  const url = '/api/kline/' + encodeURIComponent(code)
    + '?period=' + encodeURIComponent(compat) + '&limit=' + CANDLE_LIMIT;
  const reqInit = signal ? { cache: 'no-store', signal: signal } : { cache: 'no-store' };
  const r = await fetch(url, reqInit);
  if (!r.ok) {
    let detail = 'HTTP ' + r.status;
    try {
      const ej = await r.json();
      if (ej && (ej.detail || ej.unavailable_reason)) detail = String(ej.detail || ej.unavailable_reason);
    } catch (e) { /* 保留状态码 */ }
    throw new Error(detail);
  }
  const j = await r.json();
  if (j && j.period_unavailable) {
    throw new Error(j.unavailable_reason || '该周期暂不可用');
  }
  const bars = toChartBars(j && j.bars);
  if (!bars.length) {
    throw new Error((j && (j.unavailable_reason || j.notice || j.reason)) || '该周期无 K 线数据');
  }
  // 日线四态背景带可选，板块指数无此接口；任何失败都不影响主图展示
  let states = null;
  if (period === 'd' && !isTiCode(code)) {
    try {
      const bgRes = await fetch('/api/p/kline/bg/' + encodeURIComponent(code) + '?limit=' + BG_LIMIT, reqInit);
      if (bgRes.ok) {
        const bj = await bgRes.json();
        states = alignBgStates(bars, bj);
      }
    } catch (e) {
      states = null;
    }
  }
  return {
    kind: 'daily',
    period: period,
    bars: bars,
    states: states,
    n: bars.length,
  };
}

async function fetchIntraday(api, code, signal) {
  const tiMsg = tiUnsupportedReason(code, 'intraday');
  if (tiMsg) throw new Error(tiMsg);
  let d = null;
  if (api && typeof api.get === 'function') {
    d = await api.get('/intraday/' + encodeURIComponent(code), signal ? { signal: signal } : undefined);
  } else if (typeof fetch === 'function') {
    const reqInit = signal ? { cache: 'no-store', signal: signal } : { cache: 'no-store' };
    const r = await fetch('/api/p/kline/intraday/' + encodeURIComponent(code), reqInit);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    d = await r.json();
  } else {
    throw new Error('缺少 api 通道，无法读取分时数据');
  }
  if (!d || typeof d !== 'object') throw new Error('分时返回为空');
  if (d.ok === false) throw new Error(d.reason || '分时数据不可用');
  const pts = Array.isArray(d.points) ? d.points : [];
  if (!pts.length) throw new Error(d.reason || '暂无分时数据');
  const idx = buildIntradayIndex(d);
  return {
    kind: 'intraday',
    period: 'intraday',
    d: d,
    idx: idx,
    n: idx.n,
  };
}

// ============================================================================
// 读数格式化与 DOM 渲染层
// ============================================================================

function fmtNum(v, digits) {
  const n = finite(v);
  return n === null ? '—' : n.toFixed(digits == null ? 2 : digits);
}

function fmtPct(v) {
  const n = finite(v);
  if (n === null) return '—';
  return (n > 0 ? '+' : '') + n.toFixed(2) + '%';
}

function toneClass(v) {
  const n = finite(v);
  if (n === null || n === 0) return '';
  return n > 0 ? 'kcmp-up' : 'kcmp-down';
}

function renderQuoteAndReadout(cell, idx) {
  const d = cell.data;
  if (!cell.ready || !d) {
    const qSig = 'EMPTY';
    if (cell.qSig !== qSig) {
      cell.qSig = qSig;
      cell.quoteEl.innerHTML = '<span class="kcmp-px">—</span>';
      cell.roEl.innerHTML = '';
    }
    return;
  }

  let pxHtml = '<span class="kcmp-px">—</span>';
  let roHtml = '';

  if (d.kind === 'daily') {
    const bars = d.bars;
    const isCursor = idx !== null;
    if (isCursor && (idx < 0 || idx >= bars.length)) {
      pxHtml = '<span class="kcmp-px">—</span><span class="kcmp-pct">超出区间</span>';
      roHtml = '<span>该位置无 K 线数据</span>';
    } else {
      const at = isCursor ? idx : bars.length - 1;
      const b = bars[at];
      const pct = candlePct(bars, at);
      const tone = toneClass(pct);
      pxHtml = '<span class="kcmp-px ' + tone + '">' + esc(fmtNum(b.close, 2)) + '</span>'
        + '<span class="kcmp-pct ' + tone + '">' + esc(fmtPct(pct)) + '</span>';
      roHtml = '<b>' + esc(formatDateLabel(b.date)) + '</b>'
        + '<span>开 ' + esc(fmtNum(b.open, 2)) + '</span>'
        + '<span>高 ' + esc(fmtNum(b.high, 2)) + '</span>'
        + '<span>低 ' + esc(fmtNum(b.low, 2)) + '</span>'
        + '<span>收 ' + esc(fmtNum(b.close, 2)) + '</span>'
        + '<i class="' + tone + '">' + esc(fmtPct(pct)) + '</i>';
    }
  } else {
    const info = d.idx;
    const pre = info.pre;
    const isCursor = idx !== null;
    if (isCursor) {
      const pt = (idx >= 0 && idx < info.bySlot.length) ? info.bySlot[idx] : null;
      const label = (info.slots[idx] || (pt && pt.t) || '');
      if (!pt || finite(pt.close) === null) {
        pxHtml = '<span class="kcmp-px">—</span>';
        roHtml = '<b>' + esc(label || '—') + '</b><span>无成交点</span>';
      } else {
        const c = Number(pt.close);
        const pct = (pre && pre > 0) ? (c / pre - 1) * 100 : null;
        const tone = toneClass(pct);
        pxHtml = '<span class="kcmp-px ' + tone + '">' + esc(fmtNum(c, 2)) + '</span>'
          + '<span class="kcmp-pct ' + tone + '">' + esc(fmtPct(pct)) + '</span>';
        const avg = finite(pt.avg);
        roHtml = '<b>' + esc(label) + '</b>'
          + '<span>价 ' + esc(fmtNum(c, 2)) + '</span>'
          + (avg !== null && avg > 0 ? '<span>均 ' + esc(fmtNum(avg, 2)) + '</span>' : '')
          + '<i class="' + tone + '">' + esc(fmtPct(pct)) + '</i>';
      }
    } else {
      const pt = info.lastPoint;
      if (!pt || finite(pt.close) === null) {
        pxHtml = '<span class="kcmp-px">—</span>';
        roHtml = '<span>—</span>';
      } else {
        const c = Number(pt.close);
        const pct = (pre && pre > 0) ? (c / pre - 1) * 100 : finite(d.d && d.d.pct);
        const tone = toneClass(pct);
        const avg = finite(pt.avg);
        pxHtml = '<span class="kcmp-px ' + tone + '">' + esc(fmtNum(c, 2)) + '</span>'
          + '<span class="kcmp-pct ' + tone + '">' + esc(fmtPct(pct)) + '</span>';
        roHtml = '<b>' + esc(pt.t || '最新') + '</b>'
          + '<span>价 ' + esc(fmtNum(c, 2)) + '</span>'
          + (avg !== null && avg > 0 ? '<span>均 ' + esc(fmtNum(avg, 2)) + '</span>' : '')
          + '<i class="' + tone + '">' + esc(fmtPct(pct)) + '</i>';
      }
    }
  }

  const sig = (idx === null ? 'L' : ('C' + idx)) + '|' + pxHtml + '|' + roHtml;
  if (cell.qSig === sig) return;
  cell.qSig = sig;
  cell.quoteEl.innerHTML = pxHtml;
  cell.roEl.innerHTML = roHtml;
}

function setCellMsg(cell, text, kind) {
  if (!cell.msgEl) return;
  if (!text) {
    cell.msgEl.hidden = true;
    cell.msgEl.textContent = '';
    cell.msgEl.className = 'kcmp-msg';
    return;
  }
  cell.msgEl.hidden = false;
  cell.msgEl.textContent = text;
  cell.msgEl.className = 'kcmp-msg' + (kind === 'err' ? ' is-err' : (kind === 'warn' ? ' is-warn' : ''));
}

function clearCanvas(canvas) {
  if (!canvas) return;
  const c = canvas.getContext ? canvas.getContext('2d') : null;
  if (c) {
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, canvas.width, canvas.height);
  }
}

function paintCellCanvas(cell) {
  if (!cell.ready || !cell.data) {
    clearCanvas(cell.canvas);
    return;
  }
  const w = cell.canvas.clientWidth;
  const h = cell.canvas.clientHeight;
  if (!(w > 0 && h > 0)) return;
  cell.plotW = w;
  if (cell.data.kind === 'intraday') {
    cell.padL = GEOM.intraday.padL;
    cell.padR = GEOM.intraday.padR;
    drawIntraday(cell.canvas, cell.data.d, null);
  } else {
    cell.padL = GEOM.daily.pad;
    cell.padR = GEOM.daily.pad;
    drawDaily(cell.canvas, cell.data.bars, cell.data.states, null);
  }
}

function cellHtml(item) {
  const code = esc(item.code);
  const name = esc(item.name || item.code);
  const showCode = item.name && item.name.toUpperCase() !== item.code;
  return '<div class="kcmp-cell" data-code="' + code + '">'
    + '<div class="kcmp-hd">'
    +   '<div class="kcmp-hd-top">'
    +     '<span class="kcmp-id">'
    +       '<span class="kcmp-name" title="' + name + ' ' + code + '">' + name + '</span>'
    +       (showCode ? '<span class="kcmp-code">' + code + '</span>' : '')
    +       '<span class="kcmp-open" data-kcmp-open=""></span>'
    +     '</span>'
    +     '<span class="kcmp-quote"><span class="kcmp-px">—</span></span>'
    +   '</div>'
    +   '<div class="kcmp-ro"></div>'
    + '</div>'
    + '<div class="kcmp-plot">'
    +   '<canvas class="kcmp-cv"></canvas>'
    +   '<span class="kcmp-cur" aria-hidden="true"></span>'
    +   '<div class="kcmp-msg">载入中…</div>'
    + '</div>'
    + '</div>';
}

function toolbarHtml(period, cols, showCount, totalUnique, maxLimit) {
  const perBtns = PERIODS.map((p) => (
    '<button type="button" class="kcmp-btn" data-kcmp-period="' + esc(p.key)
    + '" aria-pressed="' + (p.key === period ? 'true' : 'false') + '">' + esc(p.label) + '</button>'
  )).join('');
  const colBtns = [1, 2, 3, 4].map((c) => (
    '<button type="button" class="kcmp-btn" data-kcmp-cols="' + c
    + '" aria-pressed="' + (c === cols ? 'true' : 'false') + '">' + c + '</button>'
  )).join('');
  const expandCap = Math.min(MAX_CODES, totalUnique);
  const expandBtn = (totalUnique > DEFAULT_CODES && maxLimit == null)
    ? '<button type="button" class="kcmp-btn" data-kcmp-expand="1">'
      + (showCount > DEFAULT_CODES ? ('收起至 ' + DEFAULT_CODES + ' 只') : ('展开至 ' + expandCap + ' 只'))
      + '</button>'
    : '';
  return '<div class="kcmp-top">'
    + '<span class="kcmp-title">多股并列对比</span>'
    + '<span class="kcmp-count">' + showCount + ' 只</span>'
    + expandBtn
    + '<span class="kcmp-sep"></span>'
    + '<div class="kcmp-grp" role="group" aria-label="周期">' + perBtns + '</div>'
    + '<span class="kcmp-sep"></span>'
    + '<div class="kcmp-grp" role="group" aria-label="列数"><span>列</span>' + colBtns + '</div>'
    + '<span class="kcmp-status"></span>'
    + '<button type="button" class="kcmp-btn" data-kcmp-refresh="1">刷新</button>'
    + '<button type="button" class="kcmp-x" aria-label="关闭">✕</button>'
    + '</div>';
}

function overlayPush() {
  const ov = (typeof window !== 'undefined' && window.__v2Overlay) || null;
  if (ov && typeof ov.push === 'function') ov.push(OVERLAY_KEY);
}

function overlayPop() {
  const ov = (typeof window !== 'undefined' && window.__v2Overlay) || null;
  if (ov && typeof ov.pop === 'function') ov.pop(OVERLAY_KEY);
}

// ============================================================================
// 公开入口（单例浮窗）
// ============================================================================

/**
 * 打开多股并列对比浮窗（单例：再开会先关闭旧窗）。
 * @param {object} o { api, codes: [{code, name}], period?, cols?, max? }
 */
export async function openCompare(o) {
  const opt = o || {};
  injectCompareCss();
  closeCompare();

  const allCodes = dedupCodes(opt.codes);
  const explicitCap = opt.max != null ? opt.max : (opt.limit != null ? opt.limit : null);
  let activeCap = explicitCap != null
    ? Math.max(1, Math.min(MAX_CODES, Math.floor(Number(explicitCap) || DEFAULT_CODES)))
    : DEFAULT_CODES;
  let shownCodes = normalizeCodes(allCodes, activeCap);

  const period = opt.period != null
    ? normalizePeriod(opt.period, readPeriod())
    : readPeriod();
  const cols = opt.cols != null
    ? clampCols(opt.cols, readCols())
    : readCols();

  const root = document.createElement('div');
  root.id = MODAL_ID;
  root.className = 'kcmp-scrim';
  root.setAttribute('role', 'dialog');
  root.setAttribute('aria-modal', 'true');
  root.setAttribute('aria-label', '多股并列对比');
  root.innerHTML = '<div class="kcmp-modal">'
    + toolbarHtml(period, cols, shownCodes.length, allCodes.length, explicitCap)
    + '<div class="kcmp-body">'
    +   '<div class="kcmp-grid" data-cols="' + cols + '"></div>'
    +   '<div class="kcmp-note" hidden></div>'
    + '</div>'
    + '</div>';
  document.body.appendChild(root);

  const st = {
    root: root,
    api: opt.api || null,
    allCodes: allCodes,
    explicitCap: explicitCap,
    activeCap: activeCap,
    codes: shownCodes,
    period: period,
    cols: cols,
    cells: [],
    gate: latestGate(),
    inflight: null,
    cursor: null,
    raf: 0,
    resizeTimer: 0,
    closed: false,
    dom: {
      top: root.querySelector('.kcmp-top'),
      count: root.querySelector('.kcmp-count'),
      status: root.querySelector('.kcmp-status'),
      grid: root.querySelector('.kcmp-grid'),
      note: root.querySelector('.kcmp-note'),
    },
    _onKey: null,
    _onResize: null,
    _mo: null,
    _ro: null,
  };
  _active = st;
  overlayPush();

  function updateNote() {
    if (!st.dom.note) return;
    const msgs = [];
    if (st.allCodes.length > MAX_CODES) {
      msgs.push('最多同屏对比 ' + MAX_CODES + ' 只（传入 ' + st.allCodes.length + ' 只，已截断其余 '
        + (st.allCodes.length - MAX_CODES) + ' 只）');
    } else if (st.allCodes.length > st.codes.length) {
      msgs.push('当前展示前 ' + st.codes.length + ' 只（共 ' + st.allCodes.length + ' 只，点顶栏可展开至 '
        + Math.min(MAX_CODES, st.allCodes.length) + ' 只）');
    }
    const text = msgs.join('；');
    st.dom.note.textContent = text;
    st.dom.note.hidden = !text;
  }

  function updateStatus(done, ok, fail) {
    if (!st.dom.status) return;
    const spec = periodSpec(st.period);
    const pLabel = spec ? spec.label : st.period;
    const total = st.cells.length;
    if (!total) {
      st.dom.status.textContent = '无标的';
      st.dom.status.className = 'kcmp-status is-warn';
      return;
    }
    if (done < total) {
      st.dom.status.textContent = pLabel + ' · 加载中 ' + done + '/' + total + '…';
      st.dom.status.className = 'kcmp-status';
      return;
    }
    if (fail > 0) {
      st.dom.status.textContent = pLabel + ' · 成功 ' + ok + '/' + total + '，' + fail + ' 格不可用';
      st.dom.status.className = 'kcmp-status is-warn';
      return;
    }
    st.dom.status.textContent = pLabel + ' · 已同步 ' + ok + '/' + total;
    st.dom.status.className = 'kcmp-status';
  }

  function buildCells() {
    st.cursor = null;
    if (st.dom.count) st.dom.count.textContent = st.codes.length + ' 只';
    const expBtn = st.dom.top ? st.dom.top.querySelector('[data-kcmp-expand]') : null;
    if (expBtn) {
      const expandCap = Math.min(MAX_CODES, st.allCodes.length);
      expBtn.textContent = st.codes.length > DEFAULT_CODES
        ? ('收起至 ' + DEFAULT_CODES + ' 只')
        : ('展开至 ' + expandCap + ' 只');
    }
    updateNote();
    if (!st.codes.length) {
      st.cells = [];
      st.dom.grid.innerHTML = '';
      st.dom.grid.insertAdjacentHTML('beforeend',
        '<div class="kcmp-empty">未提供可对比的股票代码（请传入非空的 codes 列表）</div>');
      updateStatus(0, 0, 0);
      return;
    }
    st.dom.grid.innerHTML = st.codes.map(cellHtml).join('');
    st.cells = Array.from(st.dom.grid.querySelectorAll('.kcmp-cell')).map((el, i) => ({
      code: st.codes[i].code,
      name: st.codes[i].name,
      el: el,
      quoteEl: el.querySelector('.kcmp-quote'),
      roEl: el.querySelector('.kcmp-ro'),
      plotEl: el.querySelector('.kcmp-plot'),
      canvas: el.querySelector('.kcmp-cv'),
      curEl: el.querySelector('.kcmp-cur'),
      msgEl: el.querySelector('.kcmp-msg'),
      ready: false,
      data: null,
      n: 0,
      padL: GEOM.daily.pad,
      padR: GEOM.daily.pad,
      plotW: 0,
      qSig: '',
    }));
  }

  function applyCursor() {
    const cur = st.cursor;
    for (let k = 0; k < st.cells.length; k += 1) {
      const c = st.cells[k];
      if (!cur || !c.ready || !(c.n > 0)) {
        c.el.classList.remove('is-cur');
        renderQuoteAndReadout(c, null);
        continue;
      }
      const j = alignFromRight(cur.refIdx, cur.refN, c.n);
      if (j === null) {
        c.el.classList.remove('is-cur');
        renderQuoteAndReadout(c, -1);
        continue;
      }
      const w = c.plotW || c.canvas.clientWidth;
      if (w > c.padL + c.padR) {
        const x = xForIndex(j, c.n, c.padL, w - c.padR);
        c.curEl.style.left = x.toFixed(1) + 'px';
        c.el.classList.add('is-cur');
      } else {
        c.el.classList.remove('is-cur');
      }
      renderQuoteAndReadout(c, j);
    }
  }

  function clearCursor() {
    if (st.raf) {
      if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(st.raf);
      else clearTimeout(st.raf);
      st.raf = 0;
    }
    if (!st.cursor) return;
    st.cursor = null;
    applyCursor();
  }

  function redrawAllFromCache() {
    if (st.closed) return;
    for (let k = 0; k < st.cells.length; k += 1) {
      if (st.cells[k].ready) paintCellCanvas(st.cells[k]);
    }
    if (st.cursor) applyCursor();
  }

  function syncToolbarState() {
    if (!st.dom.top) return;
    Array.from(st.dom.top.querySelectorAll('[data-kcmp-period]')).forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-kcmp-period') === st.period ? 'true' : 'false');
    });
    Array.from(st.dom.top.querySelectorAll('[data-kcmp-cols]')).forEach((b) => {
      b.setAttribute('aria-pressed', Number(b.getAttribute('data-kcmp-cols')) === st.cols ? 'true' : 'false');
    });
  }

  /** 拉取当前周期的全部格子（限并发 3；单格失败互不拖垮）。 */
  async function loadAll() {
    clearCursor();
    if (!st.cells.length) return;
    if (st.inflight) {
      try { st.inflight.abort(); } catch (e) { /* 已结束 */ }
    }
    const ac = typeof AbortController === 'function' ? new AbortController() : { signal: null, abort() {} };
    st.inflight = ac;
    const seq = st.gate.begin();
    const isLatest = () => !st.closed && st.gate.isLatest(seq) && !(ac.signal && ac.signal.aborted);
    const periodAtCall = st.period;

    let done = 0;
    let okCount = 0;
    let failCount = 0;
    for (let k = 0; k < st.cells.length; k += 1) {
      const c = st.cells[k];
      c.ready = false;
      c.data = null;
      c.n = 0;
      c.qSig = '';
      clearCanvas(c.canvas);
      renderQuoteAndReadout(c, null);
      setCellMsg(c, '载入中…', '');
    }
    updateStatus(0, 0, 0);

    await pool(st.cells, CONCURRENCY, async (cell) => {
      if (!isLatest()) return;
      try {
        const data = periodAtCall === 'intraday'
          ? await fetchIntraday(st.api, cell.code, ac.signal)
          : await fetchCandle(cell.code, periodAtCall, ac.signal);
        if (!isLatest()) return;
        // 分时缺昨收时 drawIntraday 会写明原因，但无法建立游标对称轴 → 直接标不可用避免假读数
        if (data.kind === 'intraday' && !(data.idx.pre > 0)) {
          cell.ready = false;
          cell.data = null;
          cell.n = 0;
          clearCanvas(cell.canvas);
          renderQuoteAndReadout(cell, null);
          setCellMsg(cell, '缺昨收，无法定涨跌幅轴', 'warn');
          failCount += 1;
        } else {
          cell.ready = true;
          cell.data = data;
          cell.n = data.n;
          setCellMsg(cell, '', '');
          paintCellCanvas(cell);
          renderQuoteAndReadout(cell, null);
          if (st.cursor) applyCursor();
          okCount += 1;
        }
      } catch (err) {
        if (!isLatest()) return;
        const msg = (err && err.message) ? String(err.message) : String(err || '请求失败');
        cell.ready = false;
        cell.data = null;
        cell.n = 0;
        clearCanvas(cell.canvas);
        renderQuoteAndReadout(cell, null);
        const isExpected = /板块指数只有日线\/周线|无.*数据|暂不可用/.test(msg);
        setCellMsg(cell, isExpected ? msg : ('加载失败：' + msg), isExpected ? 'warn' : 'err');
        failCount += 1;
      } finally {
        if (isLatest()) {
          done += 1;
          updateStatus(done, okCount, failCount);
        }
      }
    }, ac.signal);

    if (isLatest()) {
      st.inflight = null;
      updateStatus(done, okCount, failCount);
    }
  }

  // ---- 顶栏交互：周期 / 列数 / 展开 / 刷新 / 关闭 ----
  st.dom.top.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    if (t.closest('.kcmp-x')) { closeCompare(); return; }

    const pb = t.closest('[data-kcmp-period]');
    if (pb) {
      const nextP = normalizePeriod(pb.getAttribute('data-kcmp-period'), null);
      if (nextP && nextP !== st.period) {
        st.period = writePeriod(nextP);
        syncToolbarState();
        loadAll();
      }
      return;
    }

    const cb = t.closest('[data-kcmp-cols]');
    if (cb) {
      const nextC = clampCols(cb.getAttribute('data-kcmp-cols'), st.cols);
      if (nextC !== st.cols) {
        st.cols = writeCols(nextC);
        st.dom.grid.setAttribute('data-cols', String(st.cols));
        syncToolbarState();
        const raf = typeof requestAnimationFrame === 'function'
          ? requestAnimationFrame : (fn) => setTimeout(fn, 16);
        raf(redrawAllFromCache);
      }
      return;
    }

    if (t.closest('[data-kcmp-expand]')) {
      st.activeCap = st.codes.length > DEFAULT_CODES ? DEFAULT_CODES : Math.min(MAX_CODES, st.allCodes.length);
      st.codes = normalizeCodes(st.allCodes, st.activeCap);
      buildCells();
      loadAll();
      return;
    }

    if (t.closest('[data-kcmp-refresh]')) {
      loadAll();
    }
  });

  // ---- 跨格同步游标：pointermove 仅移动叠加竖线 + 刷格头读数，零重画 ----
  st.dom.grid.addEventListener('pointermove', (ev) => {
    const plot = ev.target && ev.target.closest ? ev.target.closest('.kcmp-plot') : null;
    if (!plot) { clearCursor(); return; }
    const cellEl = plot.closest('.kcmp-cell');
    const cell = st.cells.find((c) => c.el === cellEl);
    if (!cell || !cell.ready || !(cell.n > 0)) { clearCursor(); return; }
    const rect = plot.getBoundingClientRect();
    if (!(rect.width > cell.padL + cell.padR)) return;
    const localX = ev.clientX - rect.left;
    const idx = indexFromX(localX, cell.padL, rect.width - cell.padR, cell.n);
    if (idx === null) { clearCursor(); return; }
    if (st.cursor && st.cursor.refCode === cell.code && st.cursor.refIdx === idx && st.cursor.refN === cell.n) {
      return;
    }
    st.cursor = { refCode: cell.code, refIdx: idx, refN: cell.n };
    if (st.raf) return;
    const raf = typeof requestAnimationFrame === 'function'
      ? requestAnimationFrame : (fn) => setTimeout(fn, 16);
    st.raf = raf(() => {
      st.raf = 0;
      if (!st.closed) applyCursor();
    });
  });

  st.dom.grid.addEventListener('pointerleave', () => {
    clearCursor();
  });

  // ---- 遮罩点击关闭（按下与松开均落在遮罩自身才关，防拖出画布误退） ----
  let downOnScrim = false;
  let upOnScrim = false;
  root.addEventListener('pointerdown', (ev) => { downOnScrim = (ev.target === root); upOnScrim = false; }, true);
  root.addEventListener('pointerup', (ev) => { upOnScrim = (ev.target === root); }, true);
  root.addEventListener('click', (ev) => {
    if (ev.target !== root) return;
    const both = downOnScrim && upOnScrim;
    downOnScrim = false;
    upOnScrim = false;
    if (both) closeCompare();
  });

  // ---- Esc 关窗：只在浮窗为 __v2Overlay 顶层时截获并 stopImmediatePropagation ----
  st._onKey = (ev) => {
    if (ev.key !== 'Escape') return;
    const ov = (typeof window !== 'undefined' && window.__v2Overlay) || null;
    if (ov && typeof ov.top === 'function' && ov.top() !== OVERLAY_KEY) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    closeCompare();
  };
  document.addEventListener('keydown', st._onKey, true);

  // ---- 窗口缩放 / 主题切换：用缓存重画 canvas（不重拉接口） ----
  st._onResize = () => {
    if (st.closed) return;
    clearTimeout(st.resizeTimer);
    st.resizeTimer = setTimeout(redrawAllFromCache, 100);
  };
  window.addEventListener('resize', st._onResize);

  if (typeof MutationObserver === 'function' && document.documentElement) {
    st._mo = new MutationObserver(() => {
      if (!st.closed) redrawAllFromCache();
    });
    st._mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-fs'] });
  }

  if (typeof ResizeObserver === 'function' && st.dom.grid) {
    st._ro = new ResizeObserver(() => {
      if (st.closed) return;
      clearTimeout(st.resizeTimer);
      st.resizeTimer = setTimeout(redrawAllFromCache, 80);
    });
    st._ro.observe(st.dom.grid);
  }

  buildCells();
  syncToolbarState();
  await loadAll();
  return {
    close: closeCompare,
    refresh: loadAll,
    getPeriod: () => st.period,
    getCols: () => st.cols,
  };
}

/** 关闭多股对比浮窗（幂等，未打开时安全无操作）。 */
export function closeCompare() {
  const st = _active;
  _active = null;
  if (st) {
    st.closed = true;
    st.gate.invalidate();
    if (st.inflight) {
      try { st.inflight.abort(); } catch (e) { /* 已结束 */ }
      st.inflight = null;
    }
    if (st.raf) {
      if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(st.raf);
      else clearTimeout(st.raf);
      st.raf = 0;
    }
    if (st.resizeTimer) {
      clearTimeout(st.resizeTimer);
      st.resizeTimer = 0;
    }
    if (st._onKey && typeof document !== 'undefined') {
      document.removeEventListener('keydown', st._onKey, true);
    }
    if (st._onResize && typeof window !== 'undefined') {
      window.removeEventListener('resize', st._onResize);
    }
    if (st._mo) {
      try { st._mo.disconnect(); } catch (e) { /* 忽略 */ }
      st._mo = null;
    }
    if (st._ro) {
      try { st._ro.disconnect(); } catch (e) { /* 忽略 */ }
      st._ro = null;
    }
    if (st.root && st.root.parentNode) st.root.remove();
  }
  if (typeof document !== 'undefined') {
    const stray = document.getElementById(MODAL_ID);
    if (stray && stray.parentNode) stray.remove();
  }
  overlayPop();
}

export const openCompareStandalone = openCompare;
export default { openCompare, closeCompare, openCompareStandalone };
