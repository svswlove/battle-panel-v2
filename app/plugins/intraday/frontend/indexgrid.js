/**
 * intraday 卡 · 指数同屏对比（分时网格）
 * ----------------------------------------------------------------------------
 * 起因（2026-12-05 主人指着 onechartlab.com 的「同屏对比」）：
 *   「实时的指数只有点位，看不到具体的走势和成交量」——原第 7 节只有 10 张 mq-kpi 小卡。
 *
 * 本模块只做一件事：把**同一个 owner（kline 插件）已经算好的分时**画成 10 格小图，
 * 每格一条分时线（昨收 = 0% 零轴对称）+ 一条分钟成交额柱。**不重算分时口径**：
 *   · 数据全部走 `GET /api/p/kline/intraday/{ts_code}`（分时归 kline，本模块只读）；
 *   · 基准（昨日同刻累计额）走 `GET /api/p/kline/intraday_multi/{ts_code}?days=2`；
 *   · 这里只做三件展示层的换算：close→涨跌幅、amount→柱高、累计额比。
 *
 * 与参考站（onechartlab.com）的差异，都是「独立看盘页 → 卡里的一节」逼出来的：
 *   ① 单格 196px 高（参考站 515px）：盘中页已有 10 节，再撑一张 515px 的图会把下面全推走。
 *   ② 工具条只留两组：视图（分时网格 / 紧凑卡）+ 列数 1–4。模板、添加标的、
 *      观察时刻滑块、黄线开关、价格轴开关一律不做（见各条注释）。
 *   ③ 2026-12-07 起画均价线：后端把指数分时均价从「恒等于 100.0 的假值」改成了
 *      `Σ(收盘×量)/Σ量`（成交额是合成值时自动改道），所以均价线有意义了（主人要求补上）。
 *      前端另加一道守门：均价与当日收盘区间差出 20% 就当没有，不把它画成一条歪线。
 *   ④ 不做 canvas：10 格 × 4 条 path，SVG 足够，且换主题不用回读 CSS 变量。
 *
 * 刷新：随卡片 20s 一拍（refresh → load）。10 个标的限并发 4，`Promise.allSettled` 式局部容错：
 *   单只失败只在自己那格标「过期」，其余 9 格照常更新，不把整块抹白。
 *
 * 契约（与 quotes.js / audit.js 同款）：
 *   1. 原生 ES module，零 import 外部库；import 期零 DOM、零副作用（单测直接 import）。
 *   2. 不 fetch / 不 XHR：只经注入的 api（`opts.api.get`）。
 *   3. 颜色零裸 hex：全部 themes.css token，样式由 indexgrid.css.js 注入一次。
 *   4. 只在 bind 时建一次骨架，之后原地写 path 的 d 属性（签名未变则 0 次 DOM 写）。
 */

import { esc, num, pct, fmtAmount } from './format.js';
import { injectIndexGridCss } from './indexgrid.css.js';
import * as igKline from './indexgrid_kline.js';
import {
  COLS_DEFAULT, COLS_KEY, CONCURRENCY, GUTTER_L, MIN_HALF_PCT, MODE_KEY, ORDER_KEY,
  PRICE_H, SLOT_N, VIEW_W, VOL_H, HERO_PROMOTED, applyOrder, avgLinePath, buildSeries,
  cumBySlot, diffAreaPaths, diffSeries, halfSpanOf, lineTonePaths, maskByClose,
  maxAbsOf, normalizeCodes, pool, ratioText, volBars,
} from './indexgrid_calc.js';

export {
  SLOT_N, MIN_HALF_PCT, VIEW_W, CONCURRENCY, COLS_DEFAULT, COLS_KEY, MODE_KEY, ORDER_KEY,
  HERO_PROMOTED, buildSeries, halfSpanOf, lineTonePaths, avgLinePath, volBars, ratioText,
  diffSeries, maskByClose, maxAbsOf, diffAreaPaths, cumBySlot, applyOrder,
};

// ============================================================================
// DOM 层
// ============================================================================

const readStore = (key, fallback) => {
  try {
    const v = localStorage.getItem(key);
    return v == null ? fallback : v;
  } catch (e) {
    return fallback;
  }
};
const writeStore = (key, v) => {
  try { localStorage.setItem(key, String(v)); } catch (e) { /* 隐私模式：不存也能用 */ }
};
/** 读拖拽顺序（坏数据/无存储 → 空表 = 按行情原序） */
const readOrder = () => {
  try {
    const raw = localStorage.getItem(ORDER_KEY);
    const arr = raw ? JSON.parse(raw) : null;
    return Array.isArray(arr) ? arr.filter((x) => typeof x === 'string') : [];
  } catch (e) {
    return [];
  }
};

export function createState(host, opts) {
  const o = opts || {};
  const colsRaw = Number(readStore(COLS_KEY, COLS_DEFAULT));
  const cols = (colsRaw >= 1 && colsRaw <= 4) ? colsRaw : COLS_DEFAULT;
  const mode = readStore(MODE_KEY, 'grid') === 'kline' ? 'kline' : 'grid';
  return {
    host: host || null,
    api: o.api || null,
    compactEl: o.compactEl || null,
    toolHost: o.toolHost || null,   // 标题栏里的工具条宿主（主人 2026-12-05：工具条搬到标题行）
    cols: cols,
    mode: mode,
    order: readOrder(),       // 拖拽排序后的码序（空 = 原序）
    codes: [],
    today: Object.create(null),   // ts → buildSeries 结果
    base: Object.create(null),    // ts → 昨日累计额[]
    kBars: Object.create(null),   // ts → 日K预处理结果（K线模式懒加载）
    kCells: [],
    kCursor: null,
    kLoading: false,
    kAc: null,
    todayDate: '',
    baseDate: '',
    baseLoading: false,
    clockSeq: 0,
    cells: [],
    cursors: null,                // 当前游标槽位（null = 常态读数）
    inflight: null,
    alive: true,
    dom: {},
    raf: 0,
    note: '',
    _onClick: null,
    _onMove: null,
    _onLeave: null,
    _onDragStart: null,
    _onDragOver: null,
    _onDrop: null,
    _onDragEnd: null,
    dragTs: null,
    dropTs: null,
    dropEl: null,
  };
}

const TOOL_HTML = '<span class="ig-tool">'
  + '<button type="button" class="ig-btn" data-ig-mode="grid">实时</button>'
  + '<button type="button" class="ig-btn" data-ig-mode="kline">K线</button>'
  + '<span class="ig-sep"></span>'
  + '<span>列</span>'
  + '<button type="button" class="ig-btn" data-ig-cols="1">1</button>'
  + '<button type="button" class="ig-btn" data-ig-cols="2">2</button>'
  + '<button type="button" class="ig-btn" data-ig-cols="3">3</button>'
  + '<button type="button" class="ig-btn" data-ig-cols="4">4</button>'
  + '</span>';

/**
 * 一格：顶栏（名字可跳 K 线 + 读数）/ 分时区 / 分钟额区 / 时间轴。
 * 名字用 data-open-kline（shell 的事件委托认这对属性，kCode 同款），点击热区只在名字上。
 */
function cellHtml(c) {
  const ts = esc(c.ts);
  const nm = esc(c.name);
  return '<div class="ig-cell pv-card" data-ctx="stock" data-code="' + ts + '" data-name="' + nm
    + '" draggable="true" title="拖拽可换位置">'
    + '<div class="ig-hd"><span class="ig-name" data-open-kline="' + ts + '" data-open-name="' + nm
    + '" title="' + ts + ' · 点名字开 K 线">' + nm + '</span>'
    + '<span class="ig-ro"><b>—</b></span></div>'
    + '<div class="ig-plot">'
    + '<div class="ig-yax"><span></span><span></span><span></span></div>'
    + '<div class="ig-main">'
    + '<svg class="ig-price" viewBox="0 0 ' + VIEW_W + ' ' + PRICE_H + '" preserveAspectRatio="none" aria-hidden="true">'
    // 成交对比背景（2026-12-05 主人：参考站的成交对比铺底要做进来）——垫在最下面，分时线永远在最上层
    + '<path class="ig-diff-up" d=""></path><path class="ig-diff-down" d=""></path>'
    + '<line class="ig-zero" x1="0" y1="' + (PRICE_H / 2) + '" x2="' + VIEW_W + '" y2="' + (PRICE_H / 2) + '"></line>'
    // 均价线垫在分时线下面（2026-12-07 主人）：先画均价，再画红/绿分时，价格线永远在最上层
    + '<path class="ig-avg" d=""></path>'
    + '<path class="ig-line-up" d=""></path><path class="ig-line-down" d=""></path>'
    + '</svg>'
    + '<svg class="ig-vol" viewBox="0 0 ' + VIEW_W + ' ' + VOL_H + '" preserveAspectRatio="none" aria-hidden="true">'
    + '<path class="ig-vup" d=""></path><path class="ig-vdown" d=""></path>'
    + '</svg>'
    + '<span class="ig-cur" aria-hidden="true"></span>'
    + '</div></div>'
    + '<div class="ig-time"><span>09:30</span><span>10:30</span><span>11:30·13:00</span>'
    + '<span>14:00</span><span>15:00</span></div>'
    + '</div>';
}

function applyMode(st) {
  const isKline = st.mode === 'kline';
  if (st.dom.grid) st.dom.grid.classList.toggle('ig-off', isKline);
  if (st.dom.kgrid) {
    st.dom.kgrid.classList.toggle('ig-off', !isKline);
    st.dom.kgrid.setAttribute('data-cols', String(st.cols));
  }
  if (st.compactEl) st.compactEl.classList.add('ig-off');
  if (st.dom.tool) {
    Array.from(st.dom.tool.querySelectorAll('[data-ig-mode]')).forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-ig-mode') === st.mode ? 'true' : 'false');
    });
    Array.from(st.dom.tool.querySelectorAll('[data-ig-cols]')).forEach((b) => {
      b.setAttribute('aria-pressed', Number(b.getAttribute('data-ig-cols')) === st.cols ? 'true' : 'false');
    });
  }
  if (isKline) igKline.loadKline(st);
}

function setNote(st, text) {
  if (!st.dom.note) return;
  const t = text || '';
  if (st.note === t) return;      // 同一句不反复写 DOM
  st.note = t;
  st.dom.note.textContent = t;
  st.dom.note.classList.toggle('ig-off', !t);
}

function ensureCells(st) {
  if (!st.dom.grid) return;
  const same = st.cells.length === st.codes.length
    && st.cells.every((c, i) => c.ts === st.codes[i].ts);
  if (same) return;
  st.dom.grid.innerHTML = st.codes.map(cellHtml).join('');
  st.cells = Array.from(st.dom.grid.querySelectorAll('.ig-cell')).map((el, i) => ({
    ts: st.codes[i].ts,
    name: st.codes[i].name,
    el: el,
    ro: el.querySelector('.ig-ro'),
    yax: Array.from(el.querySelectorAll('.ig-yax span')),
    lup: el.querySelector('.ig-line-up'),
    ldown: el.querySelector('.ig-line-down'),
    lavg: el.querySelector('.ig-avg'),
    // 格子 DOM 引用（不再有涨跌幅面积层：2026-12-05 主人要求去掉）
    dup: el.querySelector('.ig-diff-up'),
    ddown: el.querySelector('.ig-diff-down'),
    vup: el.querySelector('.ig-vup'),
    vdown: el.querySelector('.ig-vdown'),
    cur: el.querySelector('.ig-cur'),
    main: el.querySelector('.ig-main'),
    sig: '',
    roSig: '',
  }));
  st.cursors = null;
}

/** 常态读数：现价 / 涨跌幅 / 当日累计额 / 较昨同刻量比 */
function liveReadout(st, cell) {
  const s = st.today[cell.ts];
  if (!s || !s.ok) return '<b>—</b>';
  const tone = s.lastPct > 0 ? 'it-up' : (s.lastPct < 0 ? 'it-down' : '');
  const base = st.base[cell.ts];
  // 较昨同刻：今日累计额 ÷ 昨日**同一槽位**累计额（filled-1 = 最后一个有价的槽位）
  const at = s.filled > 0 ? s.filled - 1 : 0;
  return '<b>' + esc(num(s.lastClose, 2)) + '</b>'
    + '<i class="ig-pct ' + tone + '">' + esc(pct(s.lastPct, 2)) + '</i>'
    + '<span class="ig-amt">' + esc(fmtAmount(s.lastCum)) + '</span>'
    + (base ? '<span class="ig-rat">较昨 ' + esc(ratioText(s.lastCum, base[at])) + '</span>' : '');
}

/** 游标读数：时刻 / 现价 / 涨跌幅 / 较昨同刻量比 */
function cursorReadout(st, cell, at) {
  const s = st.today[cell.ts];
  if (!s || !s.ok) return '<b>—</b>';
  const c = s.close[at];
  if (c == null) return '<b>' + esc(s.slots[at] || '') + '</b><i>—</i>';
  const v = s.pct[at];
  const tone = v > 0 ? 'it-up' : (v < 0 ? 'it-down' : '');
  const base = st.base[cell.ts];
  const cumAt = s.cum ? s.cum[at] : null;
  return '<b>' + esc(s.slots[at] || '') + '</b>'
    + '<span>' + esc(num(c, 2)) + '</span>'
    + '<i class="ig-pct ' + tone + '">' + esc(pct(v, 2)) + '</i>'
    + (base ? '<span class="ig-rat">' + esc(ratioText(cumAt, base[at])) + '</span>' : '');
}

function setReadout(st, cell, at) {
  const html = at == null ? liveReadout(st, cell) : cursorReadout(st, cell, at);
  const sig = (at == null ? 'L' : 'C' + at) + '|' + html;
  if (cell.roSig === sig) return;
  cell.roSig = sig;
  cell.ro.innerHTML = html;
}

/** 游标：10 格同一条竖线（`left` 百分比，不用测量宽度），读数切到该槽位 */
function applyCursor(st) {
  const at = st.cursors;
  st.cells.forEach((cell) => {
    const on = at != null && !!st.today[cell.ts] && st.today[cell.ts].ok;
    cell.el.classList.toggle('ig-on', on);
    if (on) {
      const n = st.today[cell.ts].slots.length;
      cell.cur.style.left = (n > 1 ? (at * 100) / (n - 1) : 0).toFixed(2) + '%';
    }
    setReadout(st, cell, on ? at : null);
  });
}

/** 原地重画（签名未变的那格 0 次 DOM 写） */
export function paint(st) {
  if (!st || !st.alive || !st.dom.grid) return;
  ensureCells(st);
  st.cells.forEach((cell) => {
    const s = st.today[cell.ts];
    // 轴半幅要把均价也算进去：均价与收盘差得多时不并进来，线会跑到框外
    const spanSrc = s ? s.pct.concat(s.avg) : [];
    const half = halfSpanOf(spanSrc);
    // 分段颜色：零轴上方红、下方绿（2026-12-05 主人）；跨零在零轴上接住
    const lp = (s && s.ok) ? lineTonePaths(s.pct, half, PRICE_H) : { up: '', down: '' };
    // 均价线（2026-12-07 主人）：单色黄线，与分时线同轴
    const ap = (s && s.ok) ? avgLinePath(s.avg, half, PRICE_H) : '';
    const bars = s && s.ok
      ? volBars(s.amt, s.close, s.maxAmt, VOL_H)
      : { up: '', down: '', bw: 0 };
    // 成交对比背景：需要昨日同刻基准；基准未到时留空（不拿 0 铺一片平底）。
    // 只画到「当前有成交」的那一分钟 —— 未到的槽位不参与（否则会斜到 15:00 盖满图）。
    const base = st.base[cell.ts];
    const diffs = (s && s.ok && base)
      ? maskByClose(diffSeries(s.cum, base), s.close)
      : [];
    const dp = diffAreaPaths(diffs, maxAbsOf(diffs), PRICE_H);
    const sig = [s ? s.date : '', s ? s.filled : 0, half, lp.up.length, lp.down.length,
      ap.length, bars.up.length, bars.down.length, dp.up.length, dp.down.length].join('|');
    if (sig !== cell.sig) {
      cell.sig = sig;
      cell.lup.setAttribute('d', lp.up);
      cell.ldown.setAttribute('d', lp.down);
      if (cell.lavg) cell.lavg.setAttribute('d', ap);
      cell.dup.setAttribute('d', dp.up);
      cell.ddown.setAttribute('d', dp.down);
      cell.vup.setAttribute('d', bars.up);
      cell.vdown.setAttribute('d', bars.down);
      // 柱宽 = VIEW_W/SLOT_N × 0.88，是常量（样式表里定死），不在每拍重写属性
      const sign = half.toFixed(2);
      cell.yax[0].textContent = '+' + sign + '%';
      cell.yax[1].textContent = '0.00%';
      cell.yax[2].textContent = '-' + sign + '%';
    }
    setReadout(st, cell, st.cursors == null ? null : st.cursors);
  });
}

function slotFromEvent(st, ev) {
  const el = ev.target && ev.target.closest ? ev.target.closest('.ig-cell') : null;
  if (!el) return null;
  const main = el.querySelector('.ig-main');
  const cell = st.cells.find((c) => c.el === el);
  if (!main || !cell) return null;
  const rect = main.getBoundingClientRect();
  const w = rect.width;
  if (!(w > 0)) return null;
  const n = (st.today[cell.ts] && st.today[cell.ts].slots.length) || SLOT_N;
  const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left) / w));
  return Math.round(frac * (n - 1));
}

export function bind(st) {
  if (!st || !st.host) return;
  injectIndexGridCss();
  // 工具条搬进标题栏（st.toolHost）；没有就退回宿主顶部
  const extTool = !!(st.toolHost && st.toolHost.nodeType === 1);
  if (extTool) st.toolHost.insertAdjacentHTML('beforeend', TOOL_HTML);
  st.host.innerHTML = (extTool ? '' : TOOL_HTML)
    + '<div class="ig-grid" data-cols="' + st.cols + '"></div>'
    + '<div class="ig-grid ig-kgrid ig-off" data-cols="' + st.cols + '"></div>'
    + '<div class="ig-note ig-off"></div>';
  st.dom.tool = (extTool ? st.toolHost : st.host).querySelector('.ig-tool');
  st.dom.grid = st.host.querySelector('.ig-grid:not(.ig-kgrid)');
  st.dom.kgrid = st.host.querySelector('.ig-kgrid');
  st.dom.note = st.host.querySelector('.ig-note');
  st.note = '';
  st.kAc = typeof AbortController === 'function' ? new AbortController() : null;
  igKline.bindKlineEvents(st, st.kAc ? { signal: st.kAc.signal } : undefined);

  st._onClick = (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const mb = t.closest('[data-ig-mode]');
    if (mb) {
      st.mode = mb.getAttribute('data-ig-mode') === 'kline' ? 'kline' : 'grid';
      writeStore(MODE_KEY, st.mode);
      applyMode(st);
      return;
    }
    const cb = t.closest('[data-ig-cols]');
    if (cb) {
      const n = Number(cb.getAttribute('data-ig-cols'));
      if (n >= 1 && n <= 4) {
        st.cols = n;
        writeStore(COLS_KEY, n);
        st.dom.grid.setAttribute('data-cols', String(n));
        applyMode(st);
      }
    }
  };
  // 游标：pointermove 逐格换算槽位 → rAF 合批（同一帧多次移动只算一次）
  st._onMove = (ev) => {
    const at = slotFromEvent(st, ev);
    if (at == null || at === st.cursors) return;
    st.cursors = at;
    if (st.raf) return;
    const raf = (typeof requestAnimationFrame === 'function')
      ? requestAnimationFrame : (fn) => setTimeout(fn, 16);
    st.raf = raf(() => { st.raf = 0; applyCursor(st); });
  };
  st._onLeave = () => {
    if (st.cursors == null) return;
    st.cursors = null;
    applyCursor(st);
  };
  st.dom.tool.addEventListener('click', st._onClick);
  st.dom.grid.addEventListener('pointermove', st._onMove);
  st.dom.grid.addEventListener('pointerleave', st._onLeave);
  // ---- 拖拽排序（2026-12-05 主人：卡片要能拖动排序）
  // 用原生 HTML5 DnD：拖拽期间浏览器不发 pointermove，不会跟游标抢事件；
  // 落点决定插入位置（拖到目标格的位置上就插入那里），顺序写 localStorage。
  st._onDragStart = (ev) => {
    const cell = ev.target && ev.target.closest ? ev.target.closest('.ig-cell') : null;
    if (!cell) { ev.preventDefault(); return; }
    st.dragTs = cell.getAttribute('data-code');
    cell.classList.add('ig-dragging');
    if (ev.dataTransfer) {
      ev.dataTransfer.effectAllowed = 'move';
      try { ev.dataTransfer.setData('text/plain', st.dragTs || ''); } catch (e) { /* 老 API */ }
    }
  };
  st._onDragOver = (ev) => {
    if (!st.dragTs) return;
    const cell = ev.target && ev.target.closest ? ev.target.closest('.ig-cell') : null;
    if (!cell) return;
    ev.preventDefault();   // 不 preventDefault 就不允许落下
    if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move';
    if (st.dropTs === cell.getAttribute('data-code')) return;
    if (st.dropEl) st.dropEl.classList.remove('ig-drop');
    st.dropTs = cell.getAttribute('data-code');
    st.dropEl = cell;
    if (st.dropTs !== st.dragTs) cell.classList.add('ig-drop');
  };
  st._onDrop = (ev) => {
    if (!st.dragTs) return;
    ev.preventDefault();
    const cell = ev.target && ev.target.closest ? ev.target.closest('.ig-cell') : null;
    const to = cell ? cell.getAttribute('data-code') : null;
    if (to && to !== st.dragTs) {
      const order = st.codes.map((c) => c.ts);
      const from = order.indexOf(st.dragTs);
      const at = order.indexOf(to);
      if (from >= 0 && at >= 0) {
        order.splice(from, 1);
        order.splice(at, 0, st.dragTs);
        st.order = order;
        writeStore(ORDER_KEY, JSON.stringify(order));
        st.codes = applyOrder(st.codes, st.order);
        ensureCells(st);     // 顺序变了 → 重建骨架（格数不变，只是重排）
        paint(st);
        if (st.mode === 'kline') igKline.paintKline(st);
      }
    }
    clearDrag(st);
  };
  st._onDragEnd = () => clearDrag(st);
  st.dom.grid.addEventListener('dragstart', st._onDragStart);
  st.dom.grid.addEventListener('dragover', st._onDragOver);
  st.dom.grid.addEventListener('drop', st._onDrop);
  st.dom.grid.addEventListener('dragend', st._onDragEnd);
  applyMode(st);
}

/** 清掉拖拽的临时态（拖完、取消、掉在外面都走这里） */
function clearDrag(st) {
  if (st.dropEl) st.dropEl.classList.remove('ig-drop');
  st.dropEl = null;
  st.dropTs = null;
  if (!st.dragTs) return;
  const el = st.dom.grid ? st.dom.grid.querySelector('.ig-cell.ig-dragging') : null;
  if (el) el.classList.remove('ig-dragging');
  st.dragTs = null;
}

/** 昨日同刻基准：一交易日只取一次（当日产物就位后不再重复）。失败静默 → 读数少一列 */
async function loadBase(st, list) {
  if (st.baseLoading || !st.api || !st.todayDate) return;
  const missing = list.filter((c) => !st.base[c.ts]);
  if (!missing.length && st.baseDate === st.todayDate) return;
  const seq = st.clockSeq || 0;
  st.baseLoading = true;
  try {
    const rows = await pool(missing, 2, (c) => st.api.get(
      '/api/p/kline/intraday_multi/' + encodeURIComponent(c.ts) + '?days=2').catch(() => null));
    if (!st.alive || (st.clockSeq || 0) !== seq) return;
    rows.forEach((r, i) => {
      const ts = missing[i].ts;
      const days = r && Array.isArray(r.days) ? r.days : [];
      const prev = days.filter((d) => d && d.date && String(d.date) !== st.todayDate).pop();
      if (prev && Array.isArray(prev.points) && prev.points.length) {
        st.base[ts] = cumBySlot(prev);
      }
    });
    st.baseDate = st.todayDate;
  } finally {
    if ((st.clockSeq || 0) === seq) st.baseLoading = false;
  }
}

/**
 * 一拍取数。`quotes` = `/api/intraday.json` 的 market_quotes（与 KPI 小卡同一份 10 个指数）。
 * 失败/中断都安全返回；上一拍的数据留在 st.today 里，不清空、不冒充新值。
 */
export async function load(st, quotes) {
  if (!st || !st.alive || !st.api) return;
  st.codes = normalizeCodes(quotes, st.order);
  ensureCells(st);
  if (st.mode === 'kline') igKline.loadKline(st);
  if (!st.codes.length) {
    paint(st);
    setNote(st, '行情未就绪（market_quotes 为空），暂无可对比的指数');
    return;
  }
  if (typeof document !== 'undefined' && document.hidden) return;
  const ac = new AbortController();
  if (st.inflight) st.inflight.abort();     // 新的一拍到了，上一拍在途的作废
  st.inflight = ac;
  const seq = st.clockSeq || 0;
  const list = st.codes.slice();
  const rows = await pool(list, CONCURRENCY,
    (c) => st.api.get('/api/p/kline/intraday/' + encodeURIComponent(c.ts)).catch(() => null));
  if (!st.alive || ac.signal.aborted || (st.clockSeq || 0) !== seq) return;   // 被下一拍或换日打断：丢弃
  st.inflight = null;
  let okCount = 0;
  let errCount = 0;
  rows.forEach((r, i) => {
    const ts = list[i].ts;
    const s = r ? buildSeries(r) : null;
    if (s && s.ok) { st.today[ts] = s; okCount += 1; } else { errCount += 1; }
  });
  if (okCount) {
    const first = list.find((c) => st.today[c.ts]);
    st.todayDate = first ? st.today[first.ts].date : '';
  }
  paint(st);
  setNote(st, errCount
    ? (errCount + ' 个指数分时取数失败（保留上一拍，未编造）')
    : '');
  if (okCount) {
    // 基准（昨日同刻）不拦首绘与 load 返回：异步回填完再刷读数。
    loadBase(st, list).then(() => { if (st.alive && !ac.signal.aborted) paint(st); }).catch(() => {});
  }
}

export function unbind(st) {
  if (!st) return;
  st.alive = false;
  if (st.inflight) {
    try { st.inflight.abort(); } catch (e) { /* 已结束 */ }
    st.inflight = null;
  }
  if (st.dom.tool && st._onClick) st.dom.tool.removeEventListener('click', st._onClick);
  if (st.dom.grid && st._onMove) {
    st.dom.grid.removeEventListener('pointermove', st._onMove);
    st.dom.grid.removeEventListener('pointerleave', st._onLeave);
  }
  if (st.dom.grid) {
    if (st._onDragStart) st.dom.grid.removeEventListener('dragstart', st._onDragStart);
    if (st._onDragOver) st.dom.grid.removeEventListener('dragover', st._onDragOver);
    if (st._onDrop) st.dom.grid.removeEventListener('drop', st._onDrop);
    if (st._onDragEnd) st.dom.grid.removeEventListener('dragend', st._onDragEnd);
  }
  st._onDragStart = null;
  st._onDragOver = null;
  st._onDrop = null;
  st._onDragEnd = null;
  st._onClick = null;
  st._onMove = null;
  st._onLeave = null;
  if (st.kAc) {
    try { st.kAc.abort(); } catch (e) { /* 已结束 */ }
    st.kAc = null;
  }
  st.kCells = [];
  st.kCursor = null;
  st.cells = [];
  st.cursors = null;
  st.dom = {};
}

/** 回放切日/揭晓时清空分时、昨基准与日K缓存，彻底防止跨日未来函数残留 */
export function resetForClockChange(st, dateChanged) {
  if (!st || !dateChanged) return;
  st.clockSeq = (st.clockSeq || 0) + 1;
  if (st.inflight) { try { st.inflight.abort(); } catch (e) { /* 已结束 */ } st.inflight = null; }
  st.today = Object.create(null); st.todayDate = '';
  st.base = Object.create(null); st.baseDate = ''; st.baseLoading = false;
  st.kBars = Object.create(null); st.kLoading = false;
  st.cursors = null; st.kCursor = null;
  (st.cells || []).forEach((c) => { c.sig = ''; c.roSig = ''; });
  (st.kCells || []).forEach((c) => { c.sig = ''; });
}

/** 切视图时外部（frontend.js 的 render）不需要额外动作；这里导出给需要显式刷新显隐的调用方 */
export function syncMode(st) {
  if (st && st.alive && st.dom.tool) applyMode(st);
}
