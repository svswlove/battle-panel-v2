/**
 * intraday 卡 · 日内演化 · 固定时间轴、窗口索引映射与榜单排序口径。
 * 零 hex 色值、零 getElementById、零模块级可变 let、import 期零 DOM 副作用。
 */

import { num } from './format.js';
import { snapsOf, contribOf } from './caliber.js';

/** 六指数（顺序即图例顺序） */
export const EVO_IDX = [['000001.SH', '上证指数'], ['399006.SZ', '创业板指'], ['000688.SH', '科创50'],
  ['000300.SH', '沪深300'], ['000852.SH', '中证1000'], ['399303.SZ', '国证2000']];

// ---------------------------------------------------------------- 固定时间轴（2026-10-26）

export const SESS_OPEN = 9 * 60 + 30;
export const SESS_NOON = 11 * 60 + 30;
export const SESS_AFTER = 13 * 60;
export const SESS_CLOSE = 15 * 60;
/** 交易分钟总数（上午 120 + 下午 120） */
export const SESS_MIN = (SESS_NOON - SESS_OPEN) + (SESS_CLOSE - SESS_AFTER);

/** "YYYY-MM-DD HH:MM:SS" → 当日分钟数；取不到返回 null */
export function minOfDay(ts) {
  const s = String(ts == null ? '' : ts);
  const hh = Number(s.slice(11, 13));
  const mm = Number(s.slice(14, 16));
  if (!isFinite(hh) || !isFinite(mm) || s.length < 16) return null;
  return hh * 60 + mm;
}

/** 当日分钟 → 交易日分钟（0..240，午休压到半场）；盘前/盘后一律夹到端点 */
export function tradingMin(ts) {
  const m = minOfDay(ts);
  if (m == null) return 0;
  if (m <= SESS_NOON) return Math.max(0, Math.min(120, m - SESS_OPEN));
  if (m >= SESS_AFTER) return Math.max(120, Math.min(SESS_MIN, 120 + (m - SESS_AFTER)));
  return 120;
}

export const trackOf = (st) => ((st.hooks && st.hooks.track) ? st.hooks.track() : null) || null;
export const evoSnaps = (st) => snapsOf(trackOf(st));

export const chartSvgs = (st) => (st.body ? st.body.querySelectorAll('svg.st-chart[data-evo]') : []);
export const evoCardEl = (st) => (st.body ? st.body.querySelector('.evo-card') : null);
export const paneLEl = (st) => (st.body ? st.body.querySelector('.evo-pane') : null);

// ---------------------------------------------------------------- 视图窗口 / 索引映射（旧页 3712-3730）

/** 旧页 3712 `_evoView`：当前日期窗口 → 实际绘制的采样点范围 */
export function viewOf(st, snaps) {
  const n = snaps.length;
  if (!st.win || n < 3) return { snaps: snaps, off: 0, n: n };
  const from = Math.max(0, Math.min(n - 1, st.win.from));
  const to = Math.max(0, Math.min(n - 1, st.win.to));
  if (to - from < 2) return { snaps: snaps, off: 0, n: n };
  return { snaps: snaps.slice(from, to + 1), off: from, n: to - from + 1 };
}

/** 屏幕 X → 采样点索引（固定时间轴） */
export function idxAt(st, svg, clientX) {
  if (!svg) return null;
  const box = svg.getBoundingClientRect();
  if (!box.width) return null;
  const snaps = evoSnaps(st); const n = snaps.length;
  if (!(n > 0)) return null;
  const ML = +svg.dataset.ml; const MR = +svg.dataset.mr; const W = +svg.dataset.w;
  const vx = (clientX - box.left) * (W / box.width);
  const plot = W - ML - MR;
  const want = Math.max(0, Math.min(SESS_MIN, ((vx - ML) / (plot || 1)) * SESS_MIN));
  let best = 0; let bestD = Infinity;
  for (let i = 0; i < n; i++) {
    const d = Math.abs(tradingMin(snaps[i].ts) - want);
    if (d < bestD) { bestD = d; best = i; }
  }
  return best;
}

/** 全局索引 → 图内 X 像素 */
export function pxOf(st, svg, gidx) {
  const snaps = evoSnaps(st);
  const s = snaps[gidx];
  const ML = +svg.dataset.ml; const MR = +svg.dataset.mr; const W = +svg.dataset.w;
  return ML + (tradingMin(s && s.ts) / SESS_MIN) * (W - ML - MR);
}

/** 旧页 3878 `_evoToGlobal`：局部索引（图内 data-n）→ 全局索引（snapshots） */
export function toGlobal(svg, localIdx) {
  const off = +((svg && svg.dataset.off) || 0);
  return (localIdx == null) ? null : localIdx + off;
}

/** 旧页 3882 `_evoToLocal`：全局索引 → 图内局部索引 */
export function toLocal(svg, globalIdx) {
  const off = +((svg && svg.dataset.off) || 0);
  return (globalIdx == null) ? null : globalIdx - off;
}

// ---------------------------------------------------------------- 口径（旧页 4066-4100 / 4211-4223）

/** 旧页 4069 `_evoIdxVal`：快照里的指数涨跌（%） */
export function idxVal(snap, code) {
  const v = (snap && snap.idx_chg) ? snap.idx_chg[code] : null;
  return (v == null || !isFinite(v)) ? null : v;
}

export const MODE_TITLE = { quote: '行情涨跌', amv: '活跃指数' };

/** 已勾选的指数列表（顺序恒为 EVO_IDX 顺序，图例与曲线同序） */
export function idxOnList(st) {
  return EVO_IDX.filter((pair) => st.idxOn[pair[0]]);
}

/** 行情涨跌模式实际要画的指数：勾选优先；一个都没勾时回退前两个。 */
export function quoteOn(st) {
  const on = idxOnList(st);
  return on.length ? { list: on, fallback: false } : { list: EVO_IDX.slice(0, 2), fallback: true };
}

/** 当前模式真正画在图上的指数（光标卡 / 区间卡与曲线同源） */
export function drawnIdx(st) {
  return st.mode === 'quote' ? quoteOn(st).list : idxOnList(st);
}

/** 旧页 4074 `_evoRankVal`：排序依据 amv → 板块 amv_pct；否则 → 增量贡献（‰） */
export function rankVal(st, code, snap) {
  if (st.srt === 'amv') {
    const b = (snap && snap.boards) ? snap.boards[code] : null;
    const v = b ? b.amv_pct : null;
    return (v == null || !isFinite(v)) ? null : v;
  }
  return contribOf(trackOf(st), code, snap);
}

export const unitOf = (st) => (st.srt === 'amv' ? '%' : '‰');
export const fmtVal = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + num(v, 2));

/** 旧页 4078 `_evoPick`：TOP10 / BOTTOM10 / 正负各 5（去重） */
export function pick(st, latest) {
  const arr = Object.keys((latest && latest.boards) || {})
    .map((c) => ({ c: c, v: rankVal(st, c, latest), name: ((latest.boards[c] || {}).name) || c }))
    .filter((x) => x.v != null);
  arr.sort((a, b) => b.v - a.v);
  const K = 10;
  if (!arr.length) return [];
  if (st.dir === 'neg') return arr.slice(-K).reverse();
  if (st.dir === 'all') {
    const out = []; const seen = {};
    arr.slice(0, 5).concat(arr.slice(-5).reverse()).forEach((x) => {
      if (!seen[x.c]) { seen[x.c] = 1; out.push(x); }
    });
    return out;
  }
  return arr.slice(0, K);
}

/** 旧页 4100 `_evoTime` */
export function evoTime(snaps) {
  const a = (snaps[0] || {}).ts || '';
  const b = (snaps[snaps.length - 1] || {}).ts || '';
  return (a.slice(11, 16) || '—') + '—' + (b.slice(11, 16) || '—');
}

/** 旧页 4102 `_evoXl`：固定 X 轴时间标签 09:30 / 11:30 / 15:00 */
export function evoXl(ML, W, MR, H) {
  const mid = ML + (W - ML - MR) / 2;
  return '<text class="st-xtx" x="' + ML + '" y="' + (H - 6) + '" text-anchor="start">09:30</text>'
    + '<text class="st-xtx" x="' + mid.toFixed(1) + '" y="' + (H - 6) + '" text-anchor="middle">11:30</text>'
    + '<text class="st-xtx" x="' + (W - MR) + '" y="' + (H - 6) + '" text-anchor="end">15:00</text>';
}

/** 实例可注入的「现在」（st.now / st.nowFn） */
export function nowOf(st) {
  if (st && typeof st.nowFn === 'function') return st.nowFn();
  if (st && st.now instanceof Date) return st.now;
  return new Date();
}

/** 轨迹日期是否为历史交易日 */
export function isHistoricalDay(st) {
  const d = (String((trackOf(st) || {}).date || '')).replace(/-/g, '').slice(0, 8);
  if (d.length !== 8) return false;
  const n = nowOf(st);
  const today = String(n.getFullYear())
    + String(n.getMonth() + 1).padStart(2, '0') + String(n.getDate()).padStart(2, '0');
  return d < today;
}

/** 旧页 4021 `_evoBfLabel`：回填按钮文案 */
export function bfLabel(st) {
  if (st.bfState === 'checking') return '检查中…';
  if (st.bfState === 'running') return '补录中…';
  if (st.bfState === 'ok') return '已是最新';
  if (st.bfState === 'err') return '检查失败';
  if (st.bfState.indexOf('done:') === 0) return '已补 ' + st.bfState.slice(5) + ' 点';
  return '补齐缺口';
}
