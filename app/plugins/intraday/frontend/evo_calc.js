/** intraday 卡 · 日内演化 · 固定时间轴、窗口索引映射与榜单排序口径。 */
import { num } from './format.js';
import { snapsOf, contribOf } from './caliber.js';

export const EVO_IDX = [
  ['000001.SH', '上证指数'], ['399006.SZ', '创业板指'], ['000688.SH', '科创50'],
  ['000300.SH', '沪深300'], ['000852.SH', '中证1000'], ['399303.SZ', '国证2000'],
];
export const MODE_TITLE = { quote: '行情涨跌', amv: '活跃指数' };
export const SESS_OPEN = 570, SESS_NOON = 690, SESS_AFTER = 780, SESS_CLOSE = 900, SESS_MIN = 240;
const BF_LABELS = { checking: '检查中…', running: '补录中…', ok: '已是最新', err: '检查失败' };

export function minOfDay(ts) {
  const s = String(ts == null ? '' : ts), hh = Number(s.slice(11, 13)), mm = Number(s.slice(14, 16));
  return (!isFinite(hh) || !isFinite(mm) || s.length < 16) ? null : hh * 60 + mm;
}

export function tradingMin(ts) {
  const m = minOfDay(ts);
  if (m == null) return 0;
  if (m <= SESS_NOON) return Math.max(0, Math.min(120, m - SESS_OPEN));
  return m >= SESS_AFTER ? Math.max(120, Math.min(SESS_MIN, 120 + (m - SESS_AFTER))) : 120;
}

export const trackOf = (st) => (st.hooks?.track ? st.hooks.track() : null) || null;
export const evoSnaps = (st) => snapsOf(trackOf(st));
export const chartSvgs = (st) => (st.body ? st.body.querySelectorAll('svg.st-chart[data-evo]') : []);
export const evoCardEl = (st) => (st.body ? st.body.querySelector('.evo-card') : null);
export const paneLEl = (st) => (st.body ? st.body.querySelector('.evo-pane') : null);

export function viewOf(st, snaps) {
  const n = snaps.length;
  if (!st.win || n < 3) return { snaps, off: 0, n };
  const from = Math.max(0, Math.min(n - 1, st.win.from)), to = Math.max(0, Math.min(n - 1, st.win.to));
  return (to - from < 2) ? { snaps, off: 0, n } : { snaps: snaps.slice(from, to + 1), off: from, n: to - from + 1 };
}

export function idxAt(st, svg, clientX) {
  const box = svg?.getBoundingClientRect(), snaps = evoSnaps(st), n = snaps.length;
  if (!box?.width || !(n > 0)) return null;
  const ML = +svg.dataset.ml, MR = +svg.dataset.mr, W = +svg.dataset.w;
  const vx = (clientX - box.left) * (W / box.width);
  const want = Math.max(0, Math.min(SESS_MIN, ((vx - ML) / ((W - ML - MR) || 1)) * SESS_MIN));
  let best = 0, bestD = Infinity;
  for (let i = 0; i < n; i++) {
    const d = Math.abs(tradingMin(snaps[i].ts) - want);
    if (d < bestD) { bestD = d; best = i; }
  }
  return best;
}

export function pxOf(st, svg, gidx) {
  const s = evoSnaps(st)[gidx], ML = +svg.dataset.ml, MR = +svg.dataset.mr, W = +svg.dataset.w;
  return ML + (tradingMin(s?.ts) / SESS_MIN) * (W - ML - MR);
}

export const toGlobal = (svg, idx) => (idx == null ? null : idx + +(svg?.dataset.off || 0));
export const toLocal = (svg, idx) => (idx == null ? null : idx - +(svg?.dataset.off || 0));

export function idxVal(snap, code) {
  const v = snap?.idx_chg ? snap.idx_chg[code] : null;
  return (v == null || !isFinite(v)) ? null : v;
}

export const idxOnList = (st) => EVO_IDX.filter((p) => st.idxOn[p[0]]);
export const quoteOn = (st) => {
  const on = idxOnList(st);
  return on.length ? { list: on, fallback: false } : { list: EVO_IDX.slice(0, 2), fallback: true };
};
export const drawnIdx = (st) => (st.mode === 'quote' ? quoteOn(st).list : idxOnList(st));

export function rankVal(st, code, snap) {
  if (st.srt === 'amv') {
    const v = snap?.boards?.[code]?.amv_pct ?? null;
    return (v == null || !isFinite(v)) ? null : v;
  }
  return contribOf(trackOf(st), code, snap);
}

export const unitOf = (st) => (st.srt === 'amv' ? '%' : '‰');
export const fmtVal = (v) => (v == null ? '—' : `${v > 0 ? '+' : ''}${num(v, 2)}`);

export function pick(st, latest) {
  const boards = latest?.boards || {};
  const arr = Object.keys(boards)
    .map((c) => ({ c, v: rankVal(st, c, latest), name: boards[c]?.name || c }))
    .filter((x) => x.v != null)
    .sort((a, b) => b.v - a.v);
  if (!arr.length) return [];
  if (st.dir === 'neg') return arr.slice(-10).reverse();
  if (st.dir === 'all') {
    const out = [], seen = {};
    for (const x of arr.slice(0, 5).concat(arr.slice(-5).reverse())) {
      if (!seen[x.c]) { seen[x.c] = 1; out.push(x); }
    }
    return out;
  }
  return arr.slice(0, 10);
}

export const evoTime = (snaps) =>
  `${(snaps[0]?.ts || '').slice(11, 16) || '—'}—${(snaps[snaps.length - 1]?.ts || '').slice(11, 16) || '—'}`;

export function evoXl(ML, W, MR, H) {
  const mid = (ML + (W - ML - MR) / 2).toFixed(1), y = H - 6;
  return `<text class="st-xtx" x="${ML}" y="${y}" text-anchor="start">09:30</text>`
    + `<text class="st-xtx" x="${mid}" y="${y}" text-anchor="middle">11:30</text>`
    + `<text class="st-xtx" x="${W - MR}" y="${y}" text-anchor="end">15:00</text>`;
}

export const nowOf = (st) => (typeof st?.nowFn === 'function' ? st.nowFn() : (st?.now instanceof Date ? st.now : new Date()));

export function isHistoricalDay(st) {
  const d = String(trackOf(st)?.date || '').replace(/-/g, '').slice(0, 8);
  if (d.length !== 8) return false;
  const n = nowOf(st);
  return d < `${n.getFullYear()}${String(n.getMonth() + 1).padStart(2, '0')}${String(n.getDate()).padStart(2, '0')}`;
}

export const bfLabel = (st) => BF_LABELS[st.bfState]
  || (st.bfState.startsWith('done:') ? `已补 ${st.bfState.slice(5)} 点` : '补齐缺口');
