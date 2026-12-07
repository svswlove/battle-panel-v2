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

import { drawDaily, drawIntraday } from '../frontend.js?v=0.9.68';
import { GEOM } from './marks.js?v=0.9.68';
import { injectCompareCss } from './compare.css.js?v=0.9.68';

export const MODAL_ID = 'klineCompare';
export const OVERLAY_KEY = 'compare';
export const COLS_KEY = 'kcmp_cols';
export const PERIOD_KEY = 'kcmp_period';
export const CAP_KEY = 'kcmp_cap';
export const SORT_KEY = 'kcmp_sort';

export const COLS_DEFAULT = 3;
export const DEFAULT_PERIOD = 'd';
export const DEFAULT_CODES = 6;
// 2026-12-07 主人（附通达信「组合」下拉截图）：「多股同列里面关于组合，可以使用这种方式选择」。
// 格数与列数不再各占一排按钮：合并成一块「组合」——按住拖 4×4 矩阵选 行×列，一次定形状与只数。
// 4×4 = 16 是物理上限（再多每格就只剩一条缝），与 MAX_CODES 对齐。
// 排序不在这层做：它要看行情（涨幅/成交额），逻辑在 sortCodes + fetchSortQuotes。
export const GRID_MAX_ROWS = 4;
export const GRID_MAX_COLS = 4;
export const MAX_CODES = GRID_MAX_ROWS * GRID_MAX_COLS;
export const SORT_DEFAULT = 'list';
export const SORTS = [
  { key: 'list', label: '页面顺序' },
  { key: 'pct_desc', label: '涨幅↓' },
  { key: 'pct_asc', label: '涨幅↑' },
  { key: 'amount_desc', label: '成交额↓' },
  { key: 'code_asc', label: '代码↑' },
];
export const CONCURRENCY = 3;
/** 多股并列单格的内边距：不写轴文字时不需要 28px 白边，留 10px 够看清两端蜡烛 */
export const CMP_PAD = 10;
/** 游标轴缩放下限：再少就看不出形状了 */
export const MIN_SPAN = 20;

/**
 * 缩放/平移的视窗计算（纯函数，单测直打）。
 * 视窗定义：从右端往回看 span 根，再跳掉 offset 根（offset=0 即贴最新一根）。
 * 滚轮锚点：光标下的那根 K 线在缩放前后保持同一个相对位置（f 为距右端比例）。
 * 返回 {span, offset}，已夹到合法区间；非法入参原样返回旧值。
 */
export function zoomView(cur, ctx) {
  const c = cur || {};
  const n = Math.floor(Number(ctx && ctx.n));
  const oldSpan = Math.max(1, Math.min(Math.floor(Number(c.span)) || n, n));
  const oldOffset = Math.max(0, Math.floor(Number(c.offset)) || 0);
  const factor = Number(ctx && ctx.factor);
  if (!(n > 0) || !(factor > 0)) return { span: oldSpan, offset: oldOffset };
  const nVis = Math.max(1, Math.min(Math.floor(Number(ctx.nVis)) || oldSpan, n));
  const idx = Math.floor(Number(ctx.idx));
  const hasIdx = Number.isFinite(idx) && idx >= 0 && idx < nVis;
  // 光标那根的绝对位置（以最新一根为 0 往回数）
  const distFromLatest = hasIdx ? (oldOffset + (nVis - 1 - idx)) : oldOffset;
  const f = hasIdx ? (nVis <= 1 ? 1 : (nVis - 1 - idx) / (nVis - 1)) : 0;  // 0 = 最右
  let span = Math.round(oldSpan * factor);
  span = Math.max(MIN_SPAN, Math.min(n, span));
  const newIdx = Math.round((span - 1) * (1 - f));
  let offset = distFromLatest - (span - 1 - newIdx);
  offset = Math.max(0, Math.min(n - span, offset));
  return { span: span, offset: offset };
}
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
 * 按排序键重排一批 {code,name}。
 * 行情只用来排序：不参与画图、不当任何口径源（取不到就不排、不编造）。
 * 无行情的标的一律排末尾——没行情≠平盘，不拿 0 冒充涨跌幅。
 * 等值时保持原顺序（V8 的 sort 已稳定，这里不额外存下标）。
 */
export function sortCodes(list, sort, quoteMap) {
  const arr = Array.isArray(list) ? list.slice() : [];
  const q = quoteMap || {};
  const num = (item, k) => {
    const hit = item && q[item.code];
    return hit ? finite(hit[k]) : null;
  };
  if (sort === 'code_asc') {
    return arr.sort((a, b) => String(a && a.code).localeCompare(String(b && b.code)));
  }
  const key = (sort === 'pct_desc' || sort === 'pct_asc') ? 'pct'
    : (sort === 'amount_desc' ? 'amount' : null);
  if (!key) return arr;                       // 'list' 或未知值：原样返回
  const dir = sort === 'pct_asc' ? 1 : -1;
  return arr.sort((a, b) => {
    const va = num(a, key);
    const vb = num(b, key);
    if (va === null && vb === null) return 0;
    if (va === null) return 1;
    if (vb === null) return -1;
    return (va - vb) * dir;
  });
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

/** 格数（同屏几只）：1..MAX_CODES，越界/脏值回默认 6；不是按档位白名单，以后调上限不用改这里。 */
export function clampCap(v, fallback) {
  const n = Math.floor(Number(v));
  const def = Number.isFinite(Number(fallback)) ? Math.floor(Number(fallback)) : DEFAULT_CODES;
  if (!Number.isFinite(n) || n <= 0) return Math.max(1, Math.min(MAX_CODES, def));
  return Math.max(1, Math.min(MAX_CODES, n));
}

/**
 * 行×列组合：两个方向各夹到 1..GRID_MAX_*，只数 = rows × cols。
 * 这是「组合」的唯一口径——cols 与 cap 从此不再各写各的。
 */
export function normalizeCombo(rows, cols) {
  const r = Math.max(1, Math.min(GRID_MAX_ROWS, Math.floor(Number(rows)) || 1));
  const c = Math.max(1, Math.min(GRID_MAX_COLS, Math.floor(Number(cols)) || 1));
  return { rows: r, cols: c, n: r * c };
}

/**
 * 从已存的 cols / cap 反推合法组合（读旧状态、或外部传了 cols/cap 时用）。
 * 旧状态里 cols=3 & cap=16 会推出 6 行，矩阵放不下 → 收敛成 4 行 3 列 = 12 只。
 */
export function comboOf(cols, cap) {
  const c = Math.max(1, Math.min(GRID_MAX_COLS, Math.floor(Number(cols)) || COLS_DEFAULT));
  const n = clampCap(cap, DEFAULT_CODES);
  const r = Math.max(1, Math.min(GRID_MAX_ROWS, Math.ceil(n / c)));
  return { rows: r, cols: c, n: r * c };
}

/** 顶栏按钮上的字：2行×3列。 */
export function comboLabel(rows, cols) {
  const k = normalizeCombo(rows, cols);
  return k.rows + '行×' + k.cols + '列';
}

/** 拖选：从 (r0,c0) 拖到 (r1,c1) 覆盖几行几列（算数量，不是坐标）；带 n 方便直接当组合用。 */
export function comboRect(r0, c0, r1, c1) {
  const a = normalizeCombo(r0, c0);
  const b = normalizeCombo(r1, c1);
  return normalizeCombo(Math.abs(a.rows - b.rows) + 1, Math.abs(a.cols - b.cols) + 1);
}

/** 指针坐标 → 矩阵格子（1-based）。出界夹到边上：拖出矩阵也能选到 4 行 4 列。 */
export function comboCellAt(x, y, rect) {
  if (!rect || !(rect.width > 0) || !(rect.height > 0)) return { r: 1, c: 1 };
  const fx = (Number(x) - Number(rect.left)) / rect.width;
  const fy = (Number(y) - Number(rect.top)) / rect.height;
  const pick = (f, max) => (Number.isFinite(f)
    ? Math.max(1, Math.min(max, Math.floor(f * max) + 1))
    : 1);
  return { r: pick(fy, GRID_MAX_ROWS), c: pick(fx, GRID_MAX_COLS) };
}

export function readCap(store) {
  const s = getStore(store);
  if (!s) return DEFAULT_CODES;
  try { return clampCap(s.getItem(CAP_KEY), DEFAULT_CODES); } catch (e) { return DEFAULT_CODES; }
}

export function writeCap(cap, store) {
  const s = getStore(store);
  const val = clampCap(cap, DEFAULT_CODES);
  if (!s) return val;
  try { s.setItem(CAP_KEY, String(val)); } catch (e) { /* 隐私模式：不存也能用 */ }
  return val;
}

export function normalizeSort(v, fallback) {
  const key = String(v == null ? '' : v).trim();
  if (SORTS.some((s) => s.key === key)) return key;
  return fallback === undefined ? SORT_DEFAULT : normalizeSort(fallback);
}

export function readSort(store) {
  const s = getStore(store);
  if (!s) return SORT_DEFAULT;
  try { return normalizeSort(s.getItem(SORT_KEY), SORT_DEFAULT); } catch (e) { return SORT_DEFAULT; }
}

export function writeSort(sort, store) {
  const s = getStore(store);
  const val = normalizeSort(sort, SORT_DEFAULT);
  if (!s) return val;
  try { s.setItem(SORT_KEY, val); } catch (e) { /* 隐私模式：不存也能用 */ }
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
  // 日线四态背景带：2026-12-06 主人要求去掉（「背景上的红绿色块去掉」），
  // 那就连请求也别发了——多股并列 16 格时这会是 16 次无用往返。
  return {
    kind: 'daily',
    period: period,
    bars: bars,
    states: null,
    n: bars.length,
  };
}

/**
 * 排序用的批量行情：一次拿整批的 涨跌幅/成交额（/api/selection_quotes?codes=）。
 * 只用来决定「先看哪几只」，不参与画图、不当任何口径源；取不到就返回 {}，
 * 调用侧自动退化成页面顺序并在状态条写明——不编造 0%。
 * 为何走 selection 插件：那是现成的「按码批量快照」口（每次 ≤ 1200 码，内部 80 一批），
 * 自己按只打 /quote 会把 eltdx 连接打满（202 只 × 一条连接）。
 */
async function fetchSortQuotes(api, codes, signal) {
  const want = (Array.isArray(codes) ? codes : []).filter(Boolean);
  if (!want.length) return {};
  // selection 插件 manifest 是 mount=root，路由挂在 /api 下（不是 /api/p/selection）。
  const path = '/api/selection_quotes?codes=' + encodeURIComponent(want.join(','));
  let j = null;
  if (api && typeof api.get === 'function') {
    j = await api.get(path, signal ? { signal: signal } : undefined);
  } else {
    const r = await fetch(path, signal ? { cache: 'no-store', signal: signal } : { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    j = await r.json();
  }
  return (j && j.quotes) || {};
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
    const bars = (cell.viewBars && cell.viewBars.length) ? cell.viewBars : d.bars;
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
      // 2026-12-06 主人：收盘价与涨跌幅已由格头大字显示，读数行不再重复一遍，
      // 只留「日期 + 开/高/低」（鼠标悬停时这两处一起切到那一根）。
      roHtml = '<b>' + esc(formatDateLabel(b.date)) + '</b>'
        + '<span>开 ' + esc(fmtNum(b.open, 2)) + '</span>'
        + '<span>高 ' + esc(fmtNum(b.high, 2)) + '</span>'
        + '<span>低 ' + esc(fmtNum(b.low, 2)) + '</span>';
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
        const avg = avgForDisplay(c, pt.avg);
        roHtml = '<b>' + esc(label) + '</b>'
          + (avg !== null && avg > 0 ? '<span>均 ' + esc(fmtNum(avg, 2)) + '</span>' : '');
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
        const avg = avgForDisplay(c, pt.avg);
        pxHtml = '<span class="kcmp-px ' + tone + '">' + esc(fmtNum(c, 2)) + '</span>'
          + '<span class="kcmp-pct ' + tone + '">' + esc(fmtPct(pct)) + '</span>';
        roHtml = '<b>' + esc(pt.t || '最新') + '</b>'
          + (avg !== null && avg > 0 ? '<span>均 ' + esc(fmtNum(avg, 2)) + '</span>' : '');
      }
    }
  }

  const sig = (idx === null ? 'L' : ('C' + idx)) + '|' + pxHtml + '|' + roHtml;
  if (cell.qSig === sig) return;
  cell.qSig = sig;
  cell.quoteEl.innerHTML = pxHtml;
  cell.roEl.innerHTML = roHtml;
}

/**
 * 均价只在「像价格」时显示：指数源的 avg 是 100 这种坏值（amount 是合成值），
 * 照着显示就是骗人。后端已改口，这里兼底旧缓存/旧 payload（2026-12-07）。
 */
function avgForDisplay(c, avg) {
  const a = finite(avg);
  if (a === null || !(a > 0)) return null;
  if (!(c > 0) || a < c * 0.5 || a > c * 2) return null;
  return a;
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
    cell.viewBars = null;
    return;
  }
  const w = cell.canvas.clientWidth;
  const h = cell.canvas.clientHeight;
  if (!(w > 0 && h > 0)) return;
  cell.plotW = w;
  if (cell.data.kind === 'intraday') {
    cell.padL = GEOM.intraday.padL;
    cell.padR = GEOM.intraday.padR;
    cell.viewBars = null;
    cell.n = cell.data.idx ? cell.data.idx.n : 0;
    // 2026-12-06 主人：分时要三样 —— 价格线 / 均价线 / 成交量副图（均价线由 drawIntraday 自己画）
    drawIntraday(cell.canvas, cell.data.d, null, { volume: true, lastLabel: false });
  } else {
    // 2026-12-06 主人：K 线上方股价/下方日期与红绿色块都去掉，图占满整格；
    // 再加滚轮缩放 + 拖动平移——每格画的是同一段视窗，对比时才不会错位。
    const vs = visibleSlice(cell);
    cell.viewBars = vs.bars;
    cell.n = vs.bars.length;
    cell.padL = CMP_PAD;
    cell.padR = CMP_PAD;
    drawDaily(cell.canvas, vs.bars, null, { legend: false, labels: false, pad: CMP_PAD });
  }
}

/**
 * 当前视窗下该格要画的 K 线（日线，自带缓存）：从右端往回 span 根、再跳 offset 根。
 * 视窗是全局的（st.view），所以 16 格永远对齐同一段时间，游标才对得上。
 */
function visibleSlice(cell) {
  const v = cell.view || { span: 0, offset: 0 };
  const bars = (cell.data && cell.data.bars) || [];
  const n = bars.length;
  const span = v.span ? Math.max(1, Math.min(v.span, n)) : n;
  const maxOff = Math.max(0, n - span);
  const off = Math.max(0, Math.min(v.offset, maxOff));
  const end = Math.max(1, n - off);
  const start = Math.max(0, end - span);
  return { bars: bars.slice(start, end), start: start, end: end };
}

function cellHtml(item) {
  const code = esc(item.code);
  const name = esc(item.name || item.code);
  const showCode = item.name && item.name.toUpperCase() !== item.code;
  // 格子带 data-ctx（不是 data-open-kline）：右键菜单靠它定位到这只票，
  // 而左键不吃壳的全局委托——如果写成 data-open-kline，拖动也会被当成点击开窗。
  return '<div class="kcmp-cell" data-code="' + code + '" data-ctx="stock" data-name="' + name + '">'
    + '<div class="kcmp-hd">'
    +   '<div class="kcmp-hd-top">'
    +     '<span class="kcmp-id">'
    +       '<span class="kcmp-name" title="' + name + ' ' + code + '">' + name + '</span>'
    +       (showCode ? '<span class="kcmp-code">' + code + '</span>' : '')
    +       '<span class="kcmp-open" data-kcmp-open=""></span>'
    +     '</span>'
    +     '<span class="kcmp-quote"><span class="kcmp-px">—</span></span>'
    +   '</div>'
    + '</div>'
    + '<div class="kcmp-plot">'
    +   '<canvas class="kcmp-cv"></canvas>'
    +   '<span class="kcmp-cur" aria-hidden="true"></span>'
    // 读数（日期 + 开/高/低）浮在图上，不再占标题下面一行（2026-12-06 主人）：
    // 它本身仍是格子里最上面那层 → 文字压在蜡烛上方，但带半透明底色，不至于看不清。
    +   '<div class="kcmp-ro kcmp-ro-float"></div>'
    +   '<div class="kcmp-msg">载入中…</div>'
    + '</div>'
    + '</div>';
}

function comboHtml(cols, cap, totalUnique) {
  const k = comboOf(cols, cap);
  let cells = '';
  for (let r = 1; r <= GRID_MAX_ROWS; r += 1) {
    for (let c = 1; c <= GRID_MAX_COLS; c += 1) {
      cells += '<span class="kcmp-mcell" data-r="' + r + '" data-c="' + c + '"></span>';
    }
  }
  const short = totalUnique > 0 && totalUnique < k.n;
  return '<div class="kcmp-combo" data-kcmp-combo-wrap="">'
    + '<button type="button" class="kcmp-btn kcmp-combo-btn" data-kcmp-combo="1"'
    + ' aria-haspopup="true" aria-expanded="false"'
    + ' title="同屏 ' + comboLabel(k.rows, k.cols) + ' · 点开拖格子改行列">'
    + '组合 <b data-kcmp-combo-label="">' + esc(comboLabel(k.rows, k.cols)) + '</b></button>'
    + '<div class="kcmp-pop" data-kcmp-pop="" hidden>'
    +   '<div class="kcmp-mat" data-kcmp-mat="" tabindex="0" aria-label="拖动选择行数与列数">'
    +     cells
    +   '</div>'
    +   '<div class="kcmp-pop-ro" data-kcmp-pop-ro="" aria-live="polite"></div>'
    +   '<div class="kcmp-pop-hint">'
    +     '拖动格子选行列 · 方向键微调 · 回车确定'
    +     (short ? '<br>这一批只有 ' + totalUnique + ' 只' : '')
    +   '</div>'
    + '</div>'
    + '</div>';
}

function toolbarHtml(period, cols, showCount, totalUnique, cap, sort) {
  const perBtns = PERIODS.map((p) => (
    '<button type="button" class="kcmp-btn" data-kcmp-period="' + esc(p.key)
    + '" aria-pressed="' + (p.key === period ? 'true' : 'false') + '">' + esc(p.label) + '</button>'
  )).join('');
  // 组合（2026-12-07 主人：照通达信那种拖格选行列）：形状与只数一次定完，不再分两排按钮。
  const combo = comboHtml(cols, cap, totalUnique);
  // 排序用下拉：五个选项排不成一排按钮（顶栏已经快满），且选完就不常改。
  const sortOpts = SORTS.map((s) => (
    '<option value="' + esc(s.key) + '"' + (s.key === sort ? ' selected' : '') + '>' + esc(s.label) + '</option>'
  )).join('');
  return '<div class="kcmp-top">'
    + '<span class="kcmp-title">多股并列对比</span>'
    + '<span class="kcmp-count">' + showCount + ' / ' + totalUnique + ' 只</span>'
    + '<span class="kcmp-sep"></span>'
    + combo
    + '<label class="kcmp-sort" title="这一批太大时，按这个顺序取前 N 只">排序<select data-kcmp-sort="1">'
      + sortOpts + '</select></label>'
    + '<span class="kcmp-sep"></span>'
    + '<div class="kcmp-grp" role="group" aria-label="周期">' + perBtns + '</div>'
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
 * @param {object} o { api, codes: [{code, name}], period?, cols?, cap?, sort? }
 *   codes 可以整批传（202 只也行）：显示几只由 cap 决定，批太大时用 sort 决定取前几只。
 */
export async function openCompare(o) {
  const opt = o || {};
  injectCompareCss();
  closeCompare();

  const allCodes = dedupCodes(opt.codes);
  const capRaw = opt.cap != null ? opt.cap : (opt.max != null ? opt.max : (opt.limit != null ? opt.limit : null));
  const capRead = capRaw != null ? clampCap(capRaw, readCap()) : readCap();
  const sort = opt.sort != null ? normalizeSort(opt.sort, readSort()) : readSort();

  const period = opt.period != null
    ? normalizePeriod(opt.period, readPeriod())
    : readPeriod();
  const colsRead = opt.cols != null
    ? clampCols(opt.cols, readCols())
    : readCols();
  // 2026-12-07：只数与列数收敛成一个「行×列」组合（拖格子定形状）。
  // 旧状态里 16 格 × 3 列 = 5.33 行，矩阵放不下 → 收敛成 4 行 12 只。
  const combo = comboOf(colsRead, capRead);
  const cap = combo.n;
  const cols = combo.cols;
  const shownCodes = allCodes.slice(0, cap);

  const root = document.createElement('div');
  root.id = MODAL_ID;
  root.className = 'kcmp-scrim';
  root.setAttribute('role', 'dialog');
  root.setAttribute('aria-modal', 'true');
  root.setAttribute('aria-label', '多股并列对比');
  root.innerHTML = '<div class="kcmp-modal">'
    + toolbarHtml(period, cols, shownCodes.length, allCodes.length, cap, sort)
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
    cap: cap,
    sort: sort,
    quoteMap: null,          // 排序用的批量行情（懒拉，一次）
    sortNote: '',            // 排序降级/缺行情的说明，写进指标注条
    // 共享视窗：span = 从右端往回看多少根（0 = 全量），offset = 再跳掉多少根（0 = 贴最新）
    view: { span: 0, offset: 0 },
    drag: null,              // 拖动中：{x0, offset0, moved …}
    suppressClick: false,    // 刚拖完的那一次 click 要吞掉（否则一拖就开单票 K 线）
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
      btn: root.querySelector('[data-kcmp-combo]'),
      btnLabel: root.querySelector('[data-kcmp-combo-label]'),
      pop: root.querySelector('[data-kcmp-pop]'),
      mat: root.querySelector('[data-kcmp-mat]'),
      popRo: root.querySelector('[data-kcmp-pop-ro]'),
    },
    // 组合拖选弹层的临时状态：open 开着没、anchor 按下那格、cur 当前拖到那格（1-based）
    pop: { open: false, anchor: { r: 1, c: 1 }, cur: { r: 1, c: 1 }, drag: false },
    _onKey: null,
    _onResize: null,
    _mo: null,
    _ro: null,
  };
  _active = st;
  overlayPush();

  // ---- 组合（行×列）：按钮开一块 4×4 矩阵，按住拖动选行列（2026-12-07 主人） ----
  // 矩阵只管「形状」，不碰数据；提交时一次写 cols + cap，再按变化决定重拉还是只重排。
  function paintCombo() {
    if (!st.dom.mat || !st.dom.popRo) return;
    const a = st.pop.anchor;
    const b = st.pop.cur;
    const r1 = Math.min(a.r, b.r);
    const r2 = Math.max(a.r, b.r);
    const c1 = Math.min(a.c, b.c);
    const c2 = Math.max(a.c, b.c);
    Array.prototype.forEach.call(st.dom.mat.children, (cell) => {
      const r = Number(cell.getAttribute('data-r'));
      const c = Number(cell.getAttribute('data-c'));
      cell.classList.toggle('is-on', r >= r1 && r <= r2 && c >= c1 && c <= c2);
    });
    const k = comboRect(a.r, a.c, b.r, b.c);
    st.dom.popRo.textContent = '显示' + k.rows + '行×' + k.cols + '列 · 共 ' + k.n + ' 只';
  }

  function openPop() {
    if (!st.dom.pop) return;
    const k = comboOf(st.cols, st.cap);
    st.pop.open = true;
    st.pop.drag = false;
    st.pop.anchor = { r: 1, c: 1 };
    st.pop.cur = { r: k.rows, c: k.cols };
    st.dom.pop.hidden = false;
    if (st.dom.btn) st.dom.btn.setAttribute('aria-expanded', 'true');
    paintCombo();
    if (st.dom.mat && typeof st.dom.mat.focus === 'function') {
      try { st.dom.mat.focus({ preventScroll: true }); } catch (e) { /* 旧浏览器：不给选项 */ }
    }
  }

  function closePop() {
    if (!st.dom.pop || !st.pop.open) return;
    st.pop.open = false;
    st.pop.drag = false;
    st.dom.pop.hidden = true;
    if (st.dom.btn) st.dom.btn.setAttribute('aria-expanded', 'false');
  }

  /** 提交组合：行×列 → cols + cap 一起写；只数未变就只重排，变了才重拉。 */
  function applyCombo(rows, colsN) {
    const k = normalizeCombo(rows, colsN);
    const prevCols = st.cols;
    const prevCap = st.cap;
    st.cols = writeCols(k.cols);
    st.cap = writeCap(k.n);
    st.dom.grid.setAttribute('data-cols', String(st.cols));
    syncToolbarState();
    if (st.cap !== prevCap) {
      reshuffle().catch((err) => {
        console.warn('[kcmp] 换组合失败', err);
        failStatus('换组合失败：' + (err && err.message ? err.message : err));
      });
      return;
    }
    if (st.cols !== prevCols) {
      const raf = typeof requestAnimationFrame === 'function'
        ? requestAnimationFrame : (fn) => setTimeout(fn, 16);
      raf(redrawAllFromCache);
    }
  }

  if (st.dom.mat) {
    const cellAt = (ev) => comboCellAt(ev.clientX, ev.clientY, st.dom.mat.getBoundingClientRect());
    st.dom.mat.addEventListener('pointerdown', (ev) => {
      if (ev.button != null && ev.button !== 0) return;
      ev.preventDefault();          // 拖动时不要顺手选中文字/触发顶栏的点击委托
      const at = cellAt(ev);
      st.pop.anchor = { r: at.r, c: at.c };
      st.pop.cur = { r: at.r, c: at.c };
      st.pop.drag = true;
      try { st.dom.mat.setPointerCapture(ev.pointerId); } catch (e) { /* 拿不到就用普通 pointermove */ }
      paintCombo();
    });
    st.dom.mat.addEventListener('pointermove', (ev) => {
      if (!st.pop.drag) return;
      const at = cellAt(ev);
      if (at.r === st.pop.cur.r && at.c === st.pop.cur.c) return;
      st.pop.cur = { r: at.r, c: at.c };
      paintCombo();
    });
    const commitPop = (ev) => {
      if (!st.pop.drag) return;
      st.pop.drag = false;
      try { st.dom.mat.releasePointerCapture(ev.pointerId); } catch (e) { /* 没捕获过就算了 */ }
      const k = comboRect(st.pop.anchor.r, st.pop.anchor.c, st.pop.cur.r, st.pop.cur.c);
      closePop();
      applyCombo(k.rows, k.cols);
    };
    st.dom.mat.addEventListener('pointerup', commitPop);
    st.dom.mat.addEventListener('pointercancel', () => { st.pop.drag = false; paintCombo(); });
    // 键盘：方向键改「几行几列」（锚点固定左上角，和「2行×3列」的读法一致），回车确定
    st.dom.mat.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') {
        ev.preventDefault();
        const k = comboRect(st.pop.anchor.r, st.pop.anchor.c, st.pop.cur.r, st.pop.cur.c);
        closePop();
        applyCombo(k.rows, k.cols);
        return;
      }
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closePop(); return; }
      const step = { ArrowDown: 1, ArrowUp: -1, ArrowRight: 1, ArrowLeft: -1 }[ev.key];
      if (step == null) return;
      ev.preventDefault();
      const vert = ev.key === 'ArrowDown' || ev.key === 'ArrowUp';
      st.pop.anchor = { r: 1, c: 1 };
      const next = normalizeCombo(
        vert ? st.pop.cur.r + step : st.pop.cur.r,
        vert ? st.pop.cur.c : st.pop.cur.c + step,
      );
      st.pop.cur = { r: next.rows, c: next.cols };
      paintCombo();
    });
  }

  // 点弹层外面就收起来（含按钮本身：按钮自己 toggle）
  root.addEventListener('pointerdown', (ev) => {
    if (!st.pop.open) return;
    const t = ev.target;
    if (t && t.closest && t.closest('[data-kcmp-combo-wrap]')) return;
    closePop();
  }, true);

  /**
   * 算「本屏要展哪几只」：先按排序键重排整批，再取前 cap 只。
   * 页面顺序（list）不做任何行情请求；选了涨幅/成交额才拉一次批量快照。
   * 拉不到就退回页面顺序并在注条里写清原因（不静默、不编造 0%）。
   */
  async function computeShown() {
    let ordered = st.allCodes;
    st.sortNote = '';
    if (st.sort !== 'list' && ordered.length > 1) {
      if (!st.quoteMap) {
        try {
          st.quoteMap = await fetchSortQuotes(st.api, ordered.map((x) => x.code));
        } catch (err) {
          st.quoteMap = {};
          st.sortNote = '排序行情拉取失败（' + ((err && err.message) || err) + '），已按页面顺序';
          ordered = st.allCodes;
        }
      }
      if (!(st.sortNote && st.quoteMap)) {
        if (st.sort !== 'code_asc') {
          const miss = ordered.filter((x) => !st.quoteMap[x.code]).length;
          if (miss) st.sortNote = miss + ' 只无行情，已排在末尾';
        }
        ordered = sortCodes(ordered, st.sort, st.quoteMap);
      }
    }
    st.codes = ordered.slice(0, st.cap);
  }

  function updateNote() {
    if (!st.dom.note) return;
    const msgs = [];
    if (st.allCodes.length > st.codes.length) {
      const spec = SORTS.find((s) => s.key === st.sort) || SORTS[0];
      msgs.push('共 ' + st.allCodes.length + ' 只，本屏按「' + spec.label + '」取前 ' + st.codes.length + ' 只');
    }
    if (st.sortNote) msgs.push(st.sortNote);
    // 视窗提示（缩放/拖动后才有，双击还原）：说清楚现在看的是哪一段
    if (st.period !== 'intraday') {
      const nMax = st.cells.reduce((m, c) => Math.max(m, (c.data && c.data.bars) ? c.data.bars.length : 0), 0);
      if (st.view.span && nMax && st.view.span < nMax) {
        msgs.push('视窗：近 ' + st.view.span + ' 根'
          + (st.view.offset ? ('（往前 ' + st.view.offset + ' 根）') : '')
          + ' · 双击还原');
      }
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
    st.view = { span: 0, offset: 0 };     // 换了一批票/换周期：回到「全量贴最新」
    if (st.dom.count) st.dom.count.textContent = st.codes.length + ' / ' + st.allCodes.length + ' 只';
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
      padL: CMP_PAD,
      padR: CMP_PAD,
      plotW: 0,
      qSig: '',
      // 共享视窗对象引用：缩放/平移改的是 st.view 本身，每格直接读到最新值（不在绘制层接活状态）
      view: st.view,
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
    const sel = st.dom.top.querySelector('[data-kcmp-sort]');
    if (sel && sel.value !== st.sort) sel.value = st.sort;
    // 组合按钮的读数与 tooltip 跟着 st.cols/st.cap 走（别处改了这两个也要同步）
    const k = comboOf(st.cols, st.cap);
    if (st.dom.btnLabel) st.dom.btnLabel.textContent = comboLabel(k.rows, k.cols);
    if (st.dom.btn) {
      st.dom.btn.setAttribute('title',
        '同屏 ' + comboLabel(k.rows, k.cols) + '（' + k.n + ' 只） · 点开拖格子改行列');
    }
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

  // ---- 顶栏交互：周期 / 列数 / 格数 / 排序 / 刷新 / 关闭 ----
  // 格数与排序都会改变「要展哪几只」→ 重算 st.codes → 重建格子 → 重拉数据；
  // 选“页面顺序”且批本身不超格数时，重算不动 codes，只重排绘制。
  function failStatus(text) {
    if (st.dom.status) {
      st.dom.status.textContent = text;
      st.dom.status.className = 'kcmp-status is-warn';
    }
  }

  async function reshuffle() {
    await computeShown();
    buildCells();
    syncToolbarState();
    await loadAll();
  }

  st.dom.top.addEventListener('click', (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    if (t.closest('.kcmp-x')) { closeCompare(); return; }
    // 弹层里的点击不参与顶栏动作（否则拖完松手那一下会被当成点周期之类）
    if (t.closest('[data-kcmp-pop]')) return;

    const pb = t.closest('[data-kcmp-period]');
    if (pb) {
      const nextP = normalizePeriod(pb.getAttribute('data-kcmp-period'), null);
      if (nextP && nextP !== st.period) {
        st.period = writePeriod(nextP);
        st.view = { span: 0, offset: 0 };
        st.cells.forEach((c) => { c.view = st.view; });
        syncToolbarState();
        loadAll();
      }
      return;
    }

    const cbtn = t.closest('[data-kcmp-combo]');
    if (cbtn) {
      if (st.pop.open) closePop(); else openPop();
      return;
    }

    if (t.closest('[data-kcmp-refresh]')) {
      loadAll();
    }
  });

  // 排序下拉：change 不在 click 委托里，单独挂
  const sortSel = st.dom.top ? st.dom.top.querySelector('[data-kcmp-sort]') : null;
  if (sortSel) {
    sortSel.addEventListener('change', () => {
      const nextSort = normalizeSort(sortSel.value, st.sort);
      if (nextSort === st.sort) return;
      st.sort = writeSort(nextSort);
      // 换排序不复用上一份行情（避免两张快照混算）；下次 computeShown 现拉一次
      st.quoteMap = null;
      reshuffle().catch((err) => {
        console.warn('[kcmp] 换排序失败', err);
        failStatus('换排序失败：' + (err && err.message ? err.message : err));
      });
    });
  }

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

  // ---- 缩放 / 平移 / 双击还原 / 左键开单票 K 线 / 右键菜单（2026-12-06 主人） ----
  // 视窗是全局的：16 格永远看同一段，游标才对得上。分时是「一天 241 个槽」，不参与缩放。
  function repaintCells() {
    for (let i = 0; i < st.cells.length; i += 1) {
      if (st.cells[i].ready) paintCellCanvas(st.cells[i]);
    }
    if (st.cursor) applyCursor();
    else st.cells.forEach((c) => renderQuoteAndReadout(c, null));
    updateNote();
  }

  function applyView(next) {
    st.view = next;
    st.cells.forEach((c) => { c.view = st.view; });
  }

  st.dom.grid.addEventListener('wheel', (ev) => {
    const plot = ev.target && ev.target.closest ? ev.target.closest('.kcmp-plot') : null;
    if (!plot || st.period === 'intraday') return;   // 分时不缩放（就一天）
    ev.preventDefault();
    const cell = st.cells.find((c) => c.el === plot.closest('.kcmp-cell'));
    if (!cell || !cell.ready || !cell.data || cell.data.kind !== 'daily') return;
    const n = cell.data.bars.length;
    const vs = visibleSlice(cell);
    const rect = plot.getBoundingClientRect();
    const idx = indexFromX(ev.clientX - rect.left, cell.padL, rect.width - cell.padR, vs.bars.length);
    const next = zoomView({ span: st.view.span || n, offset: st.view.offset }, {
      n: n, nVis: vs.bars.length, idx: idx, factor: ev.deltaY > 0 ? 1.2 : (1 / 1.2),
    });
    if (next.span === (st.view.span || n) && next.offset === st.view.offset) return;
    clearCursor();
    applyView(next);
    repaintCells();
  }, { passive: false });

  st.dom.grid.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0 || st.period === 'intraday') return;
    const plot = ev.target && ev.target.closest ? ev.target.closest('.kcmp-plot') : null;
    if (!plot) return;
    const cell = st.cells.find((c) => c.el === plot.closest('.kcmp-cell'));
    if (!cell || !cell.ready || !cell.data || cell.data.kind !== 'daily') return;
    const n = cell.data.bars.length;
    const span = Math.max(1, Math.min(st.view.span || n, n));
    st.drag = {
      x0: ev.clientX, offset0: st.view.offset, span: span, n: n,
      nVis: visibleSlice(cell).bars.length, cell: cell, moved: false,
    };
    try { plot.setPointerCapture(ev.pointerId); } catch (e) { /* 老浏览器没有 */ }
    plot.classList.add('is-drag');
  });

  st.dom.grid.addEventListener('pointermove', (ev) => {
    const dg = st.drag;
    if (!dg) return;
    const dx = ev.clientX - dg.x0;
    if (!dg.moved && Math.abs(dx) > 3) dg.moved = true;   // 3px 死区：手抖不算拖
    if (!dg.moved) return;
    const inner = Math.max(1, (dg.cell.plotW || 1) - dg.cell.padL - dg.cell.padR);
    const shift = Math.round(dx * (dg.nVis / inner));
    const nextOffset = Math.max(0, Math.min(dg.n - dg.span, dg.offset0 + shift));
    if (nextOffset === st.view.offset) return;
    clearCursor();
    applyView({ span: dg.span, offset: nextOffset });
    repaintCells();
  });

  st.dom.grid.addEventListener('pointerup', (ev) => {
    const dg = st.drag;
    st.drag = null;
    if (dg && dg.moved) {
      // 拖完的那一次 click 不开窗；400ms 后自动失效，免得把之后真正的单击也吃掉
      st.suppressClick = true;
      setTimeout(() => { st.suppressClick = false; }, 400);
    }
    const plot = ev.target && ev.target.closest ? ev.target.closest('.kcmp-plot') : null;
    if (plot) plot.classList.remove('is-drag');
  });

  st.dom.grid.addEventListener('dblclick', (ev) => {
    if (st.period === 'intraday') return;
    if (!(ev.target && ev.target.closest && ev.target.closest('.kcmp-plot'))) return;
    applyView({ span: 0, offset: 0 });
    repaintCells();
  });

  // 左键：开这只票的单票 K 线（走壳的 panel:open-kline，与自选卡同一通道，不另造入口）
  // 右键：交给壳的全局右键菜单（格子带 data-ctx，ctxResolve 规则 1 认）
  st.dom.grid.addEventListener('click', (ev) => {
    if (st.suppressClick) { st.suppressClick = false; return; }
    if (ev.detail > 1) return;                            // 双击还原不该顺带开窗
    const cellEl = ev.target && ev.target.closest ? ev.target.closest('.kcmp-cell') : null;
    if (!cellEl) return;
    const cell = st.cells.find((c) => c.el === cellEl);
    if (!cell) return;
    document.dispatchEvent(new CustomEvent('panel:open-kline', {
      detail: { code: cell.code, name: cell.name || '' },
      cancelable: true,
    }));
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
    // 组合弹层开着时，Esc 只收弹层，不把整个浮窗关掉
    if (st.pop.open) {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      closePop();
      return;
    }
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

  await computeShown();      // 先按排序键 + 格数定“展哪几只”，再建格子拉数据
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
