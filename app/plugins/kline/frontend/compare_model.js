// K 线插件 · 多股并列对比 · 纯函数模型与本地配置存储层（零 DOM / 零网络）
export const MODAL_ID = 'klineCompare', OVERLAY_KEY = 'compare';
export const COLS_KEY = 'kcmp_cols', PERIOD_KEY = 'kcmp_period', CAP_KEY = 'kcmp_cap', SORT_KEY = 'kcmp_sort';
export const COLS_DEFAULT = 3, DEFAULT_PERIOD = 'd', DEFAULT_CODES = 6, SORT_DEFAULT = 'list';
export const GRID_MAX_ROWS = 4, GRID_MAX_COLS = 4, MAX_CODES = GRID_MAX_ROWS * GRID_MAX_COLS;
export const CONCURRENCY = 3, CMP_PAD = 10, MIN_SPAN = 20, CANDLE_LIMIT = 240, BG_LIMIT = 120;

export const SORTS = [
  { key: 'list', label: '页面顺序' }, { key: 'pct_desc', label: '涨幅↓' },
  { key: 'pct_asc', label: '涨幅↑' }, { key: 'amount_desc', label: '成交额↓' }, { key: 'code_asc', label: '代码↑' },
];
export const PERIODS = [
  { key: 'intraday', label: '分时', compat: null }, { key: 'd', label: '日线', compat: 'd' },
  { key: 'w', label: '周线', compat: 'w' }, { key: 'm5', label: '5分', compat: 'm5' },
  { key: 'm15', label: '15分', compat: 'm15' }, { key: 'm30', label: '30分', compat: 'm30' },
  { key: 'm60', label: '60分', compat: 'm60' },
];
const PERIOD_ALIASES = { t: 'intraday', daily: 'd', weekly: 'w' };
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

export const finite = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ESC_MAP[c]);

export function zoomView(cur, ctx) {
  const c = cur || {}, n = Math.floor(Number(ctx?.n));
  const oldSpan = clamp(Math.floor(Number(c.span)) || n, 1, n);
  const oldOffset = Math.max(0, Math.floor(Number(c.offset)) || 0), factor = Number(ctx?.factor);
  if (!(n > 0) || !(factor > 0)) return { span: oldSpan, offset: oldOffset };
  const nVis = clamp(Math.floor(Number(ctx.nVis)) || oldSpan, 1, n), idx = Math.floor(Number(ctx.idx));
  const hasIdx = Number.isFinite(idx) && idx >= 0 && idx < nVis;
  const distFromLatest = hasIdx ? (oldOffset + (nVis - 1 - idx)) : oldOffset;
  const f = hasIdx ? (nVis <= 1 ? 1 : (nVis - 1 - idx) / (nVis - 1)) : 0;
  const span = clamp(Math.round(oldSpan * factor), MIN_SPAN, n);
  const offset = clamp(distFromLatest - (span - 1 - Math.round((span - 1) * (1 - f))), 0, n - span);
  return { span, offset };
}

export function normalizePeriod(raw, fallback = DEFAULT_PERIOD) {
  const k0 = String(raw ?? '').trim().toLowerCase();
  if (!k0) return fallback;
  const k = Object.prototype.hasOwnProperty.call(PERIOD_ALIASES, k0) ? PERIOD_ALIASES[k0] : k0;
  return PERIODS.some((p) => p.key === k) ? k : fallback;
}
export const periodSpec = (period) => { const k = normalizePeriod(period, null); return k ? (PERIODS.find((p) => p.key === k) || null) : null; };
export const compatPeriod = (period) => periodSpec(period)?.compat ?? null;
export const isTiCode = (code) => /\.TI$/i.test(String(code ?? '').trim());

export function tiUnsupportedReason(code, period) {
  const c = String(code ?? '').trim().toUpperCase(), p = normalizePeriod(period, null);
  return (!isTiCode(c) || !p || p === 'd' || p === 'w') ? ''
    : `板块指数只有日线/周线，无${p === 'intraday' ? '分时' : '分钟'}数据（${c}）`;
}
export const clampCols = (v, fallback = COLS_DEFAULT) => { const n = Math.floor(Number(v)); return (Number.isFinite(n) && n >= 1 && n <= 4) ? n : fallback; };

export function dedupCodes(codes) {
  const out = [], seen = Object.create(null);
  for (const raw of (Array.isArray(codes) ? codes : [])) {
    const code = String((typeof raw === 'string' ? raw : raw?.code) ?? '').trim().toUpperCase();
    if (!code || code === 'NULL' || code === 'UNDEFINED') continue;
    const name = (raw && typeof raw === 'object' && raw.name != null) ? String(raw.name).trim() : '';
    if (seen[code]) { if (!seen[code].name && name) seen[code].name = name; continue; }
    out.push(seen[code] = { code, name });
  }
  return out;
}
export function normalizeCodes(codes, max) {
  const rawCap = max == null ? DEFAULT_CODES : Math.floor(Number(max));
  return dedupCodes(codes).slice(0, Number.isFinite(rawCap) ? clamp(rawCap, 1, MAX_CODES) : DEFAULT_CODES);
}

export function sortCodes(list, sort, quoteMap) {
  const arr = Array.isArray(list) ? list.slice() : [], q = quoteMap || {};
  if (sort === 'code_asc') return arr.sort((a, b) => String(a?.code).localeCompare(String(b?.code)));
  const key = (sort === 'pct_desc' || sort === 'pct_asc') ? 'pct' : (sort === 'amount_desc' ? 'amount' : null);
  if (!key) return arr;
  const dir = sort === 'pct_asc' ? 1 : -1, num = (it) => (it && q[it.code] ? finite(q[it.code][key]) : null);
  return arr.sort((a, b) => {
    const va = num(a), vb = num(b);
    return va === null && vb === null ? 0 : va === null ? 1 : vb === null ? -1 : (va - vb) * dir;
  });
}

export function alignFromRight(i, nRef, nOther) {
  const idx = finite(i), nr = finite(nRef), no = finite(nOther);
  if (![idx, nr, no].every(Number.isInteger) || nr <= 0 || no <= 0 || idx < 0 || idx >= nr) return null;
  const j = no - (nr - idx);
  return (j >= 0 && j < no) ? j : null;
}

export function toChartBars(list) {
  const f = (v) => finite(v) ?? NaN;
  return (Array.isArray(list) ? list : []).map((b) => ({
    date: String(b?.t || ''), open: f(b?.o), high: f(b?.h), low: f(b?.l), close: f(b?.c),
    volume: b?.v, amount: b?.amount, yellow: b?.yellow, white: b?.white, chg: finite(b?.chg),
  })).filter((b) => Number.isFinite(b.close));
}

export function alignBgStates(bars, bgPayload) {
  const states = Array.isArray(bgPayload?.states) && bgPayload.states.length ? bgPayload.states : null;
  if (!Array.isArray(bars) || !bars.length || !states) return null;
  const dates = Array.isArray(bgPayload.dates) ? bgPayload.dates : null;
  if (dates && dates.length === states.length) {
    const byDate = Object.create(null), d8 = (v) => String(v || '').replace(/-/g, '').slice(0, 8);
    dates.forEach((d, k) => { const k8 = d8(d); if (k8 && states[k]) byDate[k8] = states[k]; });
    let hit = 0;
    const aligned = bars.map((b) => { const s = byDate[d8(b?.date)] || null; if (s) hit++; return s; });
    return hit > 0 ? aligned : null;
  }
  return states.length === bars.length ? states.slice() : null;
}

export function buildIntradayIndex(d) {
  const p = d && typeof d === 'object' ? d : {};
  const slots = Array.isArray(p.session?.slots) && p.session.slots.length ? p.session.slots.slice() : [];
  const pts = Array.isArray(p.points) ? p.points : [], n = slots.length || pts.length;
  const bySlot = new Array(n).fill(null), slotMap = Object.create(null);
  slots.forEach((s, i) => { slotMap[String(s)] = i; });
  pts.forEach((pt, k) => {
    if (!pt) return;
    const pi = finite(pt.i);
    const at = (pi !== null && pi >= 0 && pi < n) ? Math.round(pi)
      : (pt.t != null && Object.prototype.hasOwnProperty.call(slotMap, String(pt.t))) ? slotMap[String(pt.t)]
      : (k < n ? k : null);
    if (at !== null && at >= 0 && at < n) bySlot[at] = pt;
  });
  const auc = Array.isArray(p.auction) ? p.auction.filter((a) => a && finite(a.price) > 0) : [];
  return {
    slots, n, bySlot,
    lastPoint: pts[pts.length - 1] || null, lastAuction: auc[auc.length - 1] || null,
    pre: finite(p.pre_close) ?? finite(p.prev_close),
  };
}

export function indexFromX(x, left, right, n) {
  const X = finite(x), L = finite(left), R = finite(right), N = finite(n);
  if (X === null || L === null || R === null || N === null || N <= 0) return null;
  return N === 1 ? 0 : (R > L ? Math.round(clamp((X - L) / (R - L), 0, 1) * (N - 1)) : null);
}
export const xForIndex = (i, n, left, right) => (!(n > 0) ? left : left + (right - left) * (n === 1 ? 0.5 : i / (n - 1)));

export function candlePct(bars, i) {
  const cur = Array.isArray(bars) ? bars[i] : null;
  if (!cur) return null;
  if (cur.chg != null && Number.isFinite(cur.chg)) return cur.chg;
  return (i > 0 && bars[i - 1]?.close > 0 && Number.isFinite(cur.close)) ? (cur.close / bars[i - 1].close - 1) * 100 : null;
}
export function formatDateLabel(raw) {
  const s = String(raw ?? '').trim();
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
  const m = /^(\d{4})(\d{2})(\d{2})\s+(\d{2}:\d{2})/.exec(s);
  return m ? `${m[2]}-${m[3]} ${m[4]}` : s;
}
export function latestGate() { let seq = 0; return { begin: () => ++seq, isLatest: (t) => t === seq, invalidate: () => ++seq }; }

export async function pool(items, limit, fn, signal) {
  const arr = Array.isArray(items) ? items : [], out = new Array(arr.length);
  if (!arr.length) return out;
  const cap = clamp(Math.floor(Number(limit) || CONCURRENCY), 1, arr.length);
  let next = 0;
  await Promise.all(new Array(cap).fill(0).map(async () => {
    while (!signal?.aborted) {
      const idx = next++;
      if (idx >= arr.length) return;
      try { out[idx] = await fn(arr[idx], idx); } catch { out[idx] = null; }
    }
  }));
  return out;
}

export function clampCap(v, fallback) {
  const n = Math.floor(Number(v)), def = Number.isFinite(Number(fallback)) ? Math.floor(Number(fallback)) : DEFAULT_CODES;
  return clamp(!Number.isFinite(n) || n <= 0 ? def : n, 1, MAX_CODES);
}
export function normalizeCombo(rows, cols) {
  const r = clamp(Math.floor(Number(rows)) || 1, 1, GRID_MAX_ROWS), c = clamp(Math.floor(Number(cols)) || 1, 1, GRID_MAX_COLS);
  return { rows: r, cols: c, n: r * c };
}
export function comboOf(cols, cap) {
  const c = clamp(Math.floor(Number(cols)) || COLS_DEFAULT, 1, GRID_MAX_COLS);
  const r = clamp(Math.ceil(clampCap(cap, DEFAULT_CODES) / c), 1, GRID_MAX_ROWS);
  return { rows: r, cols: c, n: r * c };
}
export const comboLabel = (rows, cols) => { const k = normalizeCombo(rows, cols); return `${k.rows}行×${k.cols}列`; };
export function comboRect(r0, c0, r1, c1) {
  const a = normalizeCombo(r0, c0), b = normalizeCombo(r1, c1);
  return normalizeCombo(Math.abs(a.rows - b.rows) + 1, Math.abs(a.cols - b.cols) + 1);
}
export function comboCellAt(x, y, rect) {
  if (!rect || !(rect.width > 0) || !(rect.height > 0)) return { r: 1, c: 1 };
  const pick = (f, max) => (Number.isFinite(f) ? clamp(Math.floor(f * max) + 1, 1, max) : 1);
  return { r: pick((Number(y) - Number(rect.top)) / rect.height, GRID_MAX_ROWS), c: pick((Number(x) - Number(rect.left)) / rect.width, GRID_MAX_COLS) };
}
export function normalizeSort(v, fallback) {
  const key = String(v ?? '').trim();
  return SORTS.some((s) => s.key === key) ? key : (fallback === undefined ? SORT_DEFAULT : normalizeSort(fallback));
}

const getStore = (s) => { if (s) return s; try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; } };
const lsRead = (k, norm, def, s) => { try { const st = getStore(s); return st ? norm(st.getItem(k), def) : def; } catch { return def; } };
const lsWrite = (k, norm, v, def, s) => { const val = norm(v, def); try { getStore(s)?.setItem(k, String(val)); } catch {} return val; };

export const readCols = (s) => lsRead(COLS_KEY, clampCols, COLS_DEFAULT, s);
export const writeCols = (v, s) => lsWrite(COLS_KEY, clampCols, v, COLS_DEFAULT, s);
export const readPeriod = (s) => lsRead(PERIOD_KEY, normalizePeriod, DEFAULT_PERIOD, s);
export const writePeriod = (v, s) => lsWrite(PERIOD_KEY, normalizePeriod, v, DEFAULT_PERIOD, s);
export const readCap = (s) => lsRead(CAP_KEY, clampCap, DEFAULT_CODES, s);
export const writeCap = (v, s) => lsWrite(CAP_KEY, clampCap, v, DEFAULT_CODES, s);
export const readSort = (s) => lsRead(SORT_KEY, normalizeSort, SORT_DEFAULT, s);
export const writeSort = (v, s) => lsWrite(SORT_KEY, normalizeSort, v, SORT_DEFAULT, s);
