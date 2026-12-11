/**
 * intraday 卡 · 指数同屏对比 · 纯函数计算层（无 DOM / 无 fetch / 零裸 hex，Node 单测直打）。
 */

/** 分时槽位数：09:30–11:30（121）+ 13:01–15:00（120），13:00 无根（与 kline /intraday 同轴） */
export const SLOT_N = 241;
/** 纵轴半幅地板：0.5%。早盘只走了 0.05% 时不被拉成锯齿山。 */
export const MIN_HALF_PCT = 0.5;
/** SVG 用户单位宽 */
export const VIEW_W = 600;
export const PRICE_H = 112;
export const VOL_H = 40;
/** 左槽宽（纵轴刻度），与 CSS 里 .ig-yax 的 width 必须一致 */
export const GUTTER_L = 40;
/** 限并发：同源 HTTP/1.1 只有 6 条连接，10 路并发会挤掉 /summary 与 spark */
export const CONCURRENCY = 4;
/** 列数默认 3：卡宽约 1310px 时每格 431px */
export const COLS_DEFAULT = 3;
export const COLS_KEY = 'it_ig_cols';
export const MODE_KEY = 'it_ig_mode';
/** 用户拖拽排序的码序（JSON 数组，存 localStorage） */
export const ORDER_KEY = 'it_ig_order';

const finite = (v) => {
  if (v == null || v === '') return null;
  const n = Number(v);
  return isFinite(n) ? n : null;
};

const hhmm = (mins) => String(Math.floor(mins / 60)).padStart(2, '0') + ':'
  + String(mins % 60).padStart(2, '0');

/** 默认时间轴（payload 没带 session 时用；与 kline /intraday 的 slots 逐位相同） */
function defaultSlots() {
  const out = [];
  for (let m = 9 * 60 + 30; m <= 11 * 60 + 30; m += 1) out.push(hhmm(m));
  for (let m = 13 * 60 + 1; m <= 15 * 60; m += 1) out.push(hhmm(m));
  return out;
}

/**
 * kline /intraday 的 payload → 画图用的对齐序列。
 * `pre_close` 缺失（0 / null）时涨跌幅整列为 null。
 */
export function buildSeries(payload) {
  const p = payload && typeof payload === 'object' ? payload : {};
  const slots = (p.session && Array.isArray(p.session.slots) && p.session.slots.length)
    ? p.session.slots.slice() : defaultSlots();
  const pts = Array.isArray(p.points) ? p.points : [];
  const byT = Object.create(null);
  pts.forEach((pt) => { if (pt && pt.t) byT[pt.t] = pt; });
  const pre = finite(p.pre_close);
  const close = [];
  const pcts = [];
  const avgRaw = [];
  const amt = [];
  const cum = [];
  let running = 0;
  let maxAmt = 0;
  let filled = 0;
  let lastClose = null;
  let lastPct = null;
  let lastCum = null;
  slots.forEach((t) => {
    const pt = byT[t];
    const c = pt ? finite(pt.close) : null;
    const a = pt ? (finite(pt.amount) || 0) : 0;
    close.push(c);
    avgRaw.push(pt ? finite(pt.avg) : null);
    const v = (c != null && pre) ? (c / pre - 1) * 100 : null;
    pcts.push(v);
    amt.push(a);
    running += a;
    cum.push(running);
    if (a > maxAmt) maxAmt = a;
    if (c != null) {
      filled += 1;
      lastClose = c;
      lastPct = v;
      lastCum = running;
    }
  });
  let cLo = null;
  let cHi = null;
  close.forEach((v) => {
    if (v == null) return;
    if (cLo == null || v < cLo) cLo = v;
    if (cHi == null || v > cHi) cHi = v;
  });
  const avg = avgRaw.map((a) => {
    if (a == null || cLo == null || a < cLo * 0.8 || a > cHi * 1.2) return null;
    return pre ? (a / pre - 1) * 100 : null;
  });
  return {
    ok: !!p.ok && filled > 0 && pre != null && pre > 0,
    date: p.date == null ? '' : String(p.date),
    pre: pre,
    slots: slots,
    close: close,
    pct: pcts,
    avg: avg,
    amt: amt,
    cum: cum,
    lastClose: lastClose,
    lastPct: lastPct,
    lastCum: lastCum,
    maxAmt: maxAmt,
    filled: filled,
  };
}

/** 纵轴半幅（对称）：取最大绝对涨跌幅 ×1.08 留白，向上取到 0.01%，不低于地板 0.5% */
export function halfSpanOf(pcts) {
  let m = 0;
  (pcts || []).forEach((v) => {
    if (v != null && isFinite(v)) m = Math.max(m, Math.abs(Number(v)));
  });
  const span = Math.max(MIN_HALF_PCT, m * 1.08);
  return Math.max(MIN_HALF_PCT, Math.ceil(span * 100) / 100);
}

const xOf = (i, n, w) => (n > 1 ? (i * w) / (n - 1) : 0);
const yOf = (v, half, h) => {
  const k = Math.max(-1, Math.min(1, Number(v) / half));
  return (h / 2) * (1 - k);
};

/** 分段颜色分时线：零轴上方 red、下方 green，跨零按比例插出交点 */
export function lineTonePaths(vals, half, h, w) {
  const arr = vals || [];
  const n = arr.length;
  const W = w == null ? VIEW_W : w;
  const span = half > 0 ? half : MIN_HALF_PCT;
  const out = { up: '', down: '' };
  if (n < 2) return out;
  const X = (i) => xOf(i, n, W);
  const Y = (v) => yOf(v, span, h);
  const midY = h / 2;
  const st = { up: { d: '', x: '', y: '' }, down: { d: '', x: '', y: '' } };
  const emit = (key, x, y, forceMove) => {
    const s = st[key];
    const sx = x.toFixed(1);
    const sy = y.toFixed(1);
    const move = forceMove || s.x === '';
    if (!move && sx === s.x && sy === s.y) return;
    s.d += (move ? 'M' : 'L') + sx + ' ' + sy + ' ';
    s.x = sx;
    s.y = sy;
  };
  for (let i = 0; i < n - 1; i += 1) {
    const a = finite(arr[i]);
    const b = finite(arr[i + 1]);
    if (a == null || b == null) { st.up.x = ''; st.up.y = ''; st.down.x = ''; st.down.y = ''; continue; }
    const ax = X(i);
    const bx = X(i + 1);
    const ay = Y(a);
    const by = Y(b);
    const aUp = a >= 0;
    const bUp = b >= 0;
    if (aUp && bUp) { emit('up', ax, ay); emit('up', bx, by); continue; }
    if (!aUp && !bUp) { emit('down', ax, ay); emit('down', bx, by); continue; }
    const t = Math.abs(a) / (Math.abs(a) + Math.abs(b));
    const cx = ax + (bx - ax) * t;
    emit(aUp ? 'up' : 'down', ax, ay);
    emit(aUp ? 'up' : 'down', cx, midY);
    emit(aUp ? 'down' : 'up', cx, midY, true);
    emit(aUp ? 'down' : 'up', bx, by);
  }
  out.up = st.up.d.trim();
  out.down = st.down.d.trim();
  return out;
}

/** 均价线（单色折线） */
export function avgLinePath(vals, half, h, w) {
  const arr = vals || [];
  const n = arr.length;
  if (n < 2) return '';
  const W = w == null ? VIEW_W : w;
  const span = half > 0 ? half : MIN_HALF_PCT;
  let d = '';
  let pen = false;
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) { pen = false; continue; }
    d += (pen ? 'L' : 'M') + xOf(i, n, W).toFixed(1) + ' ' + yOf(v, span, h).toFixed(1) + ' ';
    pen = true;
  }
  return d.trim();
}

function barUp(closes, i) {
  const c = finite(closes[i]);
  if (c == null) return true;
  for (let j = i - 1; j >= 0; j -= 1) {
    const p = finite(closes[j]);
    if (p != null) return c >= p;
  }
  return true;
}

/** 分钟成交额柱 → 两条 path（涨 / 跌） */
export function volBars(amts, closes, maxAmt, h, w) {
  const arr = amts || [];
  const n = arr.length;
  const out = { up: '', down: '', bw: 0 };
  if (!n) return out;
  const W = w == null ? VIEW_W : w;
  out.bw = Math.round(((W / SLOT_N) * 0.88) * 100) / 100;
  const top = finite(maxAmt);
  if (!(top > 0)) return out;
  const up = [];
  const down = [];
  for (let i = 0; i < n; i += 1) {
    const a = finite(arr[i]);
    if (a == null || a <= 0) continue;
    const x = xOf(i, n, W).toFixed(1);
    const barH = Math.max(0.6, (a / top) * h);
    const cmd = 'M' + x + ' ' + h + 'V' + (h - barH).toFixed(1);
    (barUp(closes || [], i) ? up : down).push(cmd);
  }
  out.up = up.join(' ');
  out.down = down.join(' ');
  return out;
}

/** 较昨同刻量比 */
export function ratioText(todayCum, baseCum) {
  const a = finite(todayCum);
  const b = finite(baseCum);
  if (a == null || b == null || !(b > 0)) return '—';
  return '×' + (a / b).toFixed(2);
}

/** 成交对比：今日累计成交额 − 昨日同刻累计成交额 */
export function diffSeries(cum, base) {
  const a = cum || [];
  const b = base || [];
  const out = new Array(a.length).fill(null);
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i += 1) {
    const x = finite(a[i]);
    const y = finite(b[i]);
    out[i] = (x == null || y == null) ? null : x - y;
  }
  return out;
}

/** 只保留真的有成交的槽位 */
export function maskByClose(vals, close) {
  const a = vals || [];
  const c = close || [];
  const out = new Array(a.length).fill(null);
  for (let i = 0; i < a.length; i += 1) {
    if (finite(c[i]) != null && finite(a[i]) != null) out[i] = a[i];
  }
  return out;
}

export function maxAbsOf(vals) {
  let m = 0;
  (vals || []).forEach((v) => {
    const n = finite(v);
    if (n != null) m = Math.max(m, Math.abs(n));
  });
  return m;
}

/** 成交对比背景面积 path */
export function diffAreaPaths(vals, maxAbs, h, w) {
  const arr = vals || [];
  const n = arr.length;
  const W = w == null ? VIEW_W : w;
  const span = finite(maxAbs);
  if (!n || span == null || !(span > 0)) return { up: '', down: '' };
  let first = -1;
  let last = -1;
  let hasUp = false;
  let hasDown = false;
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) continue;
    if (first < 0) first = i;
    last = i;
    if (v > 0) hasUp = true;
    if (v < 0) hasDown = true;
  }
  if (first < 0 || last <= first) return { up: '', down: '' };
  const base = (h / 2).toFixed(1);
  const build = (clamp) => {
    let d = 'M' + xOf(first, n, W).toFixed(1) + ' ' + yOf(clamp(arr[first]), span, h).toFixed(1) + ' ';
    for (let i = first + 1; i <= last; i += 1) {
      const v = finite(arr[i]);
      if (v == null) continue;
      d += 'L' + xOf(i, n, W).toFixed(1) + ' ' + yOf(clamp(v), span, h).toFixed(1) + ' ';
    }
    return (d + 'L' + xOf(last, n, W).toFixed(1) + ' ' + base + ' L'
      + xOf(first, n, W).toFixed(1) + ' ' + base + ' Z').trim();
  };
  return {
    up: hasUp ? build((v) => Math.max(0, v)) : '',
    down: hasDown ? build((v) => Math.min(0, v)) : '',
  };
}

/** 前一交易日的累计额序列 */
export function cumBySlot(dayPayload) {
  return buildSeries(dayPayload).cum;
}

/** 限并发执行 */
export async function pool(items, limit, fn, signal) {
  const out = new Array(items.length);
  let next = 0;
  const workers = new Array(Math.max(1, Math.min(limit, items.length))).fill(0).map(async () => {
    for (;;) {
      if (signal && signal.aborted) return;
      const i = next;
      next += 1;
      if (i >= items.length) return;
      try {
        out[i] = await fn(items[i], i);
      } catch (e) {
        out[i] = null;
      }
    }
  });
  await Promise.all(workers);
  return out;
}

export const HERO_PROMOTED = ['880008.SH', '399303.SZ'];
export const MATRIX_EXTRA = { ts: '399106.SZ', name: '深证综指' };

/** 行情小卡给的 codes → [ts_code, name]（剔除已升格左大窗的 全A / 国证2000，补齐 3×3 核心指数矩阵） */
export function normalizeCodes(quotes, order) {
  const out = [];
  (quotes || []).forEach((q) => {
    const ts = q && q.code ? String(q.code).trim().toUpperCase() : '';
    if (!ts || HERO_PROMOTED.indexOf(ts) >= 0) return;
    if (out.some((x) => x.ts === ts)) return;
    out.push({ ts: ts, name: q.name ? String(q.name) : ts });
  });
  if (out.length > 0 && out.length < 9 && !out.some((x) => x.ts === MATRIX_EXTRA.ts)) {
    out.push({ ts: MATRIX_EXTRA.ts, name: MATRIX_EXTRA.name });
  }
  return applyOrder(out, order);
}

/** 拖拽排序 */
export function applyOrder(codes, order) {
  const list = (codes || []).slice();
  const ord = Array.isArray(order) ? order : [];
  const rank = (ts) => {
    const i = ord.indexOf(ts);
    return i < 0 ? Number.MAX_SAFE_INTEGER : i;
  };
  return list
    .map((c, i) => ({ c: c, i: i }))
    .sort((a, b) => (rank(a.c.ts) - rank(b.c.ts)) || (a.i - b.i))
    .map((x) => x.c);
}
