/**
 * K 线插件 · 多股并列对比 · 纯函数模型与本地配置存储层（零 DOM / 零网络）。
 */

export const MODAL_ID = 'klineCompare';
export const OVERLAY_KEY = 'compare';
export const COLS_KEY = 'kcmp_cols';
export const PERIOD_KEY = 'kcmp_period';
export const CAP_KEY = 'kcmp_cap';
export const SORT_KEY = 'kcmp_sort';

export const COLS_DEFAULT = 3;
export const DEFAULT_PERIOD = 'd';
export const DEFAULT_CODES = 6;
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
  const distFromLatest = hasIdx ? (oldOffset + (nVis - 1 - idx)) : oldOffset;
  const f = hasIdx ? (nVis <= 1 ? 1 : (nVis - 1 - idx) / (nVis - 1)) : 0;
  let span = Math.round(oldSpan * factor);
  span = Math.max(MIN_SPAN, Math.min(n, span));
  const newIdx = Math.round((span - 1) * (1 - f));
  let offset = distFromLatest - (span - 1 - newIdx);
  offset = Math.max(0, Math.min(n - span, offset));
  return { span: span, offset: offset };
}
export const CANDLE_LIMIT = 240;
export const BG_LIMIT = 120;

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

export function finite(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function esc(s) {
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

/** 周期 → compat `/api/kline` 档名。 */
export function compatPeriod(period) {
  const spec = periodSpec(period);
  return spec ? spec.compat : null;
}

/** 同花顺板块/概念指数身份码（*.TI）。 */
export function isTiCode(code) {
  return /\.TI$/i.test(String(code == null ? '' : code).trim());
}

/** 板块指数码在非日/周周期上的不可用原因。 */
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

/** codes 去重保序（不截断）。 */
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

/** codes 去重 + 截断。 */
export function normalizeCodes(codes, max) {
  const all = dedupCodes(codes);
  const rawCap = max == null ? DEFAULT_CODES : Math.floor(Number(max));
  const cap = Number.isFinite(rawCap)
    ? Math.max(1, Math.min(MAX_CODES, rawCap))
    : DEFAULT_CODES;
  return all.slice(0, cap);
}

/** 按排序键重排一批 {code,name}。 */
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
  if (!key) return arr;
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

/** 跨格游标自右端对齐。 */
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

/** compat `/api/kline` 的 bar → drawDaily 通用 bar。 */
export function toChartBars(list) {
  return (Array.isArray(list) ? list : []).map((b) => {
    const t = String((b && b.t) || '');
    const o = finite(b && b.o);
    const h = finite(b && b.h);
    const l = finite(b && b.l);
    const c = finite(b && b.c);
    return {
      date: t,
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

/** 把 `/api/p/kline/bg/{code}?limit=120` 的四态背景带按日期对齐到 bars 长度。 */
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
  const preVal = finite(payload.pre_close);
  const auc = Array.isArray(payload.auction) ? payload.auction.filter((a) => a && finite(a.price) > 0) : [];
  return {
    slots: slots,
    n: n,
    bySlot: bySlot,
    lastPoint: pts.length ? pts[pts.length - 1] : null,
    lastAuction: auc.length ? auc[auc.length - 1] : null,
    pre: preVal !== null ? preVal : finite(payload.prev_close),
  };
}

/** 画布局部横坐标 x → bar/槽位下标。 */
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

/** bar/槽位下标 → 画布局部横坐标 x。 */
export function xForIndex(i, n, left, right) {
  if (!(n > 0)) return left;
  if (n === 1) return left + (right - left) * 0.5;
  return left + (right - left) * (i / (n - 1));
}

/** 单根蜡烛涨跌幅（优先用后端 chg）。 */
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

/** 日期/时间友好展示。 */
export function formatDateLabel(raw) {
  const s = String(raw == null ? '' : raw).trim();
  if (/^\d{8}$/.test(s)) return s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8);
  const m = /^(\d{4})(\d{2})(\d{2})\s+(\d{2}:\d{2})/.exec(s);
  if (m) return m[2] + '-' + m[3] + ' ' + m[4];
  return s;
}

/** 单调序号闸门。 */
export function latestGate() {
  let seq = 0;
  return {
    begin: () => { seq += 1; return seq; },
    isLatest: (token) => token === seq,
    invalidate: () => { seq += 1; return seq; },
  };
}

/** 限并发任务池（默认 CONCURRENCY = 3）。 */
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
  try { s.setItem(COLS_KEY, String(val)); } catch (e) { /* 忽略 */ }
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
  try { s.setItem(PERIOD_KEY, val); } catch (e) { /* 忽略 */ }
  return val;
}

/** 格数（同屏几只）：1..MAX_CODES。 */
export function clampCap(v, fallback) {
  const n = Math.floor(Number(v));
  const def = Number.isFinite(Number(fallback)) ? Math.floor(Number(fallback)) : DEFAULT_CODES;
  if (!Number.isFinite(n) || n <= 0) return Math.max(1, Math.min(MAX_CODES, def));
  return Math.max(1, Math.min(MAX_CODES, n));
}

/** 行×列组合。 */
export function normalizeCombo(rows, cols) {
  const r = Math.max(1, Math.min(GRID_MAX_ROWS, Math.floor(Number(rows)) || 1));
  const c = Math.max(1, Math.min(GRID_MAX_COLS, Math.floor(Number(cols)) || 1));
  return { rows: r, cols: c, n: r * c };
}

/** 从已存的 cols / cap 反推合法组合。 */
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

/** 拖选：从 (r0,c0) 拖到 (r1,c1) 覆盖几行几列。 */
export function comboRect(r0, c0, r1, c1) {
  const a = normalizeCombo(r0, c0);
  const b = normalizeCombo(r1, c1);
  return normalizeCombo(Math.abs(a.rows - b.rows) + 1, Math.abs(a.cols - b.cols) + 1);
}

/** 指针坐标 → 矩阵格子（1-based）。 */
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
  try { s.setItem(CAP_KEY, String(val)); } catch (e) { /* 忽略 */ }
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
  try { s.setItem(SORT_KEY, val); } catch (e) { /* 忽略 */ }
  return val;
}
