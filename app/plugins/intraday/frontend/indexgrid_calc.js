/** intraday 卡 · 指数同屏对比 · 纯函数计算层（无 DOM / 无 fetch / 零裸色）。 */
export const SLOT_N = 241, MIN_HALF_PCT = 0.5, VIEW_W = 600, PRICE_H = 112, VOL_H = 40, GUTTER_L = 40;
export const CONCURRENCY = 4, COLS_DEFAULT = 3, COLS_KEY = 'it_ig_cols', MODE_KEY = 'it_ig_mode', ORDER_KEY = 'it_ig_order';
export const HERO_PROMOTED = ['880008.SH', '399303.SZ'];
export const MATRIX_EXTRA = { ts: '880823.SH', name: '微盘股' };

export const finite = (v) => { if (v == null || v === '') return null; const n = Number(v); return isFinite(n) ? n : null; };
const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
const xOf = (i, n, w) => (n > 1 ? (i * w) / (n - 1) : 0);
const yOf = (v, half, h) => (h / 2) * (1 - Math.max(-1, Math.min(1, Number(v) / half)));

function defaultSlots() {
  const out = [];
  for (let m = 570; m <= 690; m += 1) out.push(hhmm(m));
  for (let m = 781; m <= 900; m += 1) out.push(hhmm(m));
  return out;
}

export function buildSeries(payload) {
  const p = payload && typeof payload === 'object' ? payload : {};
  const slots = (Array.isArray(p.session?.slots) && p.session.slots.length) ? p.session.slots.slice() : defaultSlots();
  const byT = Object.create(null);
  (Array.isArray(p.points) ? p.points : []).forEach((pt) => { if (pt?.t) byT[pt.t] = pt; });
  const pre = finite(p.pre_close), close = [], pcts = [], avgRaw = [], amt = [], cum = [];
  let running = 0, maxAmt = 0, filled = 0, lastClose = null, lastPct = null, lastCum = null, cLo = null, cHi = null;
  slots.forEach((t) => {
    const pt = byT[t], c = pt ? finite(pt.close) : null, a = pt ? (finite(pt.amount) || 0) : 0;
    const v = (c != null && pre) ? (c / pre - 1) * 100 : null;
    close.push(c); avgRaw.push(pt ? finite(pt.avg) : null); pcts.push(v); amt.push(a); running += a; cum.push(running);
    if (a > maxAmt) maxAmt = a;
    if (c != null) { filled += 1; lastClose = c; lastPct = v; lastCum = running; if (cLo == null || c < cLo) cLo = c; if (cHi == null || c > cHi) cHi = c; }
  });
  const avg = avgRaw.map((a) => (a == null || cLo == null || a < cLo * 0.8 || a > cHi * 1.2 || !pre ? null : (a / pre - 1) * 100));
  const preWait = !!p.pre_open_pending && filled === 0 && pre != null && pre > 0;
  return { ok: !!p.ok && (filled > 0 || preWait) && pre != null && pre > 0, preOpen: preWait, date: p.date == null ? '' : String(p.date), pre, slots, close, pct: pcts, avg, amt, cum, lastClose: filled > 0 ? lastClose : (preWait ? pre : null), lastPct: filled > 0 ? lastPct : (preWait ? 0 : null), lastCum: filled > 0 ? lastCum : (preWait ? 0 : null), maxAmt, filled };
}

export function halfSpanOf(pcts) {
  let m = 0;
  (pcts || []).forEach((v) => { if (v != null && isFinite(v)) m = Math.max(m, Math.abs(Number(v))); });
  return Math.max(MIN_HALF_PCT, Math.ceil(Math.max(MIN_HALF_PCT, m * 1.08) * 100) / 100);
}

export function lineTonePaths(vals, half, h, w = VIEW_W) {
  const arr = vals || [], n = arr.length;
  if (n < 2) return { up: '', down: '' };
  const span = half > 0 ? half : MIN_HALF_PCT, midY = h / 2;
  const st = { up: { d: '', x: '', y: '' }, down: { d: '', x: '', y: '' } };
  const emit = (key, x, y, forceMove) => {
    const s = st[key], sx = x.toFixed(1), sy = y.toFixed(1), move = forceMove || s.x === '';
    if (!move && sx === s.x && sy === s.y) return;
    s.d += `${move ? 'M' : 'L'}${sx} ${sy} `; s.x = sx; s.y = sy;
  };
  for (let i = 0; i < n - 1; i += 1) {
    const a = finite(arr[i]), b = finite(arr[i + 1]);
    if (a == null || b == null) { st.up.x = st.up.y = st.down.x = st.down.y = ''; continue; }
    const ax = xOf(i, n, w), bx = xOf(i + 1, n, w), ay = yOf(a, span, h), by = yOf(b, span, h), aUp = a >= 0, bUp = b >= 0;
    if (aUp === bUp) { const k = aUp ? 'up' : 'down'; emit(k, ax, ay); emit(k, bx, by); continue; }
    const cx = ax + (bx - ax) * (Math.abs(a) / (Math.abs(a) + Math.abs(b))), k1 = aUp ? 'up' : 'down', k2 = aUp ? 'down' : 'up';
    emit(k1, ax, ay); emit(k1, cx, midY); emit(k2, cx, midY, true); emit(k2, bx, by);
  }
  return { up: st.up.d.trim(), down: st.down.d.trim() };
}

export function avgLinePath(vals, half, h, w = VIEW_W) {
  const arr = vals || [], n = arr.length;
  if (n < 2) return '';
  const span = half > 0 ? half : MIN_HALF_PCT;
  let d = '', pen = false;
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) { pen = false; continue; }
    d += `${pen ? 'L' : 'M'}${xOf(i, n, w).toFixed(1)} ${yOf(v, span, h).toFixed(1)} `; pen = true;
  }
  return d.trim();
}

function barUp(closes, i) {
  const c = finite(closes[i]);
  if (c == null) return true;
  for (let j = i - 1; j >= 0; j -= 1) { const p = finite(closes[j]); if (p != null) return c >= p; }
  return true;
}

export function volBars(amts, closes, maxAmt, h, w = VIEW_W) {
  const arr = amts || [], n = arr.length, bw = n ? Math.round(((w / SLOT_N) * 0.88) * 100) / 100 : 0, top = finite(maxAmt);
  if (!n || !(top > 0)) return { up: '', down: '', bw };
  const up = [], down = [];
  for (let i = 0; i < n; i += 1) {
    const a = finite(arr[i]);
    if (a != null && a > 0) (barUp(closes || [], i) ? up : down).push(`M${xOf(i, n, w).toFixed(1)} ${h}V${(h - Math.max(0.6, (a / top) * h)).toFixed(1)}`);
  }
  return { up: up.join(' '), down: down.join(' '), bw };
}

export const ratioText = (todayCum, baseCum) => { const a = finite(todayCum), b = finite(baseCum); return (a == null || b == null || !(b > 0)) ? '—' : '×' + (a / b).toFixed(2); };
export function diffSeries(cum, base) {
  const a = cum || [], b = base || [], n = Math.min(a.length, b.length), out = new Array(a.length).fill(null);
  for (let i = 0; i < n; i += 1) { const x = finite(a[i]), y = finite(b[i]); out[i] = (x == null || y == null) ? null : x - y; }
  return out;
}
export const maskByClose = (vals, close) => (vals || []).map((v, i) => (finite((close || [])[i]) != null && finite(v) != null ? v : null));
export const maxAbsOf = (vals) => (vals || []).reduce((m, v) => { const n = finite(v); return n != null ? Math.max(m, Math.abs(n)) : m; }, 0);

export function diffAreaPaths(vals, maxAbs, h, w = VIEW_W) {
  const arr = vals || [], n = arr.length, span = finite(maxAbs);
  if (!n || span == null || !(span > 0)) return { up: '', down: '' };
  let first = -1, last = -1, hasUp = false, hasDown = false;
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) continue;
    if (first < 0) first = i;
    last = i; if (v > 0) hasUp = true; if (v < 0) hasDown = true;
  }
  if (first < 0 || last <= first) return { up: '', down: '' };
  const base = (h / 2).toFixed(1);
  const build = (clamp) => {
    let d = `M${xOf(first, n, w).toFixed(1)} ${yOf(clamp(arr[first]), span, h).toFixed(1)} `;
    for (let i = first + 1; i <= last; i += 1) { const v = finite(arr[i]); if (v != null) d += `L${xOf(i, n, w).toFixed(1)} ${yOf(clamp(v), span, h).toFixed(1)} `; }
    return `${d}L${xOf(last, n, w).toFixed(1)} ${base} L${xOf(first, n, w).toFixed(1)} ${base} Z`.trim();
  };
  return { up: hasUp ? build((v) => Math.max(0, v)) : '', down: hasDown ? build((v) => Math.min(0, v)) : '' };
}

export const cumBySlot = (dayPayload) => buildSeries(dayPayload).cum;

export async function pool(items, limit, fn, signal) {
  const out = new Array(items.length);
  let next = 0;
  await Promise.all(Array.from({ length: Math.max(1, Math.min(limit, items.length)) }, async () => {
    while (next < items.length) { if (signal?.aborted) return; const i = next++; try { out[i] = await fn(items[i], i); } catch (e) { out[i] = null; } }
  }));
  return out;
}

export function normalizeCodes(quotes, order) {
  const out = [];
  (quotes || []).forEach((q) => {
    const ts = q?.code ? String(q.code).trim().toUpperCase() : '';
    if (ts && !HERO_PROMOTED.includes(ts) && !out.some((x) => x.ts === ts)) out.push({ ts, name: q.name ? String(q.name) : ts });
  });
  if (out.length > 0 && out.length < 9 && !out.some((x) => x.ts === MATRIX_EXTRA.ts)) out.push({ ...MATRIX_EXTRA });
  return applyOrder(out, order);
}

export function applyOrder(codes, order) {
  const ord = Array.isArray(order) ? order : [], rank = (ts) => { const i = ord.indexOf(ts); return i < 0 ? Number.MAX_SAFE_INTEGER : i; };
  return (codes || []).map((c, i) => ({ c, i })).sort((a, b) => (rank(a.c.ts) - rank(b.c.ts)) || (a.i - b.i)).map((x) => x.c);
}

export function amvOverlayPath(pts, half, h = PRICE_H, w = VIEW_W) {
  const arr = pts || [], n = arr.length;
  if (n < 2) return '';
  const span = half > 0 ? half : MIN_HALF_PCT;
  let d = '', count = 0, pen = false;
  for (let i = 0; i < n; i += 1) {
    const v = finite(arr[i]);
    if (v == null) { pen = false; continue; }
    count += 1;
    d += `${pen ? 'L' : 'M'}${xOf(i, n, w).toFixed(1)} ${yOf(v, span, h).toFixed(1)} `;
    pen = true;
  }
  return count >= 2 ? d.trim() : '';
}

export function amvDotPoint(slotIdx, val, half, h = PRICE_H, n = SLOT_N, w = VIEW_W) {
  const v = finite(val);
  if (v == null) return null;
  const span = half > 0 ? half : MIN_HALF_PCT;
  const idx = Math.max(0, Math.min(Math.max(1, n - 1), Math.round(slotIdx || 0)));
  return { x: xOf(idx, n, w), y: yOf(v, span, h) };
}
