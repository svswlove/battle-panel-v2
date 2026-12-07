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

/** 分时槽位数：09:30–11:30（121）+ 13:01–15:00（120），13:00 无根（与 kline /intraday 同轴） */
export const SLOT_N = 241;
/** 纵轴半幅地板：0.5%。早盘只走了 0.05% 时不被拉成锯齿山。 */
export const MIN_HALF_PCT = 0.5;
/** SVG 用户单位宽（横向拉伸到容器宽；stroke 用 non-scaling-stroke 保持像素宽） */
export const VIEW_W = 600;
const PRICE_H = 112;
const VOL_H = 40;
/** 左槽宽（纵轴刻度），与 CSS 里 .ig-yax 的 width 必须一致 */
const GUTTER_L = 40;
/** 限并发：同源 HTTP/1.1 只有 6 条连接，10 路并发会挤掉 /summary 与 spark */
export const CONCURRENCY = 4;
/** 列数默认 3：卡宽约 1310px 时每格 431px（参考站默认也是三列） */
export const COLS_DEFAULT = 3;
export const COLS_KEY = 'it_ig_cols';
export const MODE_KEY = 'it_ig_mode';
/** 用户拖拽排序的码序（JSON 数组，存 localStorage） */
export const ORDER_KEY = 'it_ig_order';

// ============================================================================
// 纯函数层（无 DOM，单测直接打）
// ============================================================================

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
 * `pre_close` 缺失（0 / null）时涨跌幅整列为 null（不拿 0 冒充，图上就是空的）。
 * 返回：`{ok,date,pre,slots,close[],pct[],avg[],amt[],cum[],lastClose,lastPct,lastCum,maxAmt,filled}`
 *   `avg[]` 是均价线的涨幅列（与 pct 同轴）；算不出/不像价格的位置是 null。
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
  // 均价线：只在「像价格」时才画（2026-12-07）。指数的分钟成交额是合成值（后端已改道算量加权价），
  // 但旧缓存/别的源仍可能给 100.0 这种值 —— 与当日收盘区间差出 20% 就一律当没有，不画歪线。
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
    // 没有 pre_close 就没法画零轴对称图（也就没有涨跌幅），当不可用处理：宁可空一格也不拿收盘价冒充昨收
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

/** 槽位 → 横坐标（用户单位）；最后一根落在 VIEW_W（与时间轴右端对齐） */
const xOf = (i, n, w) => (n > 1 ? (i * w) / (n - 1) : 0);

/** 涨跌幅 → 纵坐标；半幅上下对称，y 轴中线 = 昨收 */
const yOf = (v, half, h) => {
  const k = Math.max(-1, Math.min(1, Number(v) / half));
  return (h / 2) * (1 - k);
};

/**
 * 分段颜色分时线（2026-12-05 主人：零轴上方红、下方绿）：
 * 给两条 path——中线以上的段进 up，以下的段进 down；**跨零按比例插出交点**，两条线在零轴上接住、不留缝。
 * 一条线只用一个颜色会在零轴来回穿时看不出多空分界，拆两段才看得出「什么时候翻的红/绿」。
 * 缺值处断开（不插值、不拿 0 填）。
 */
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
    if (!move && sx === s.x && sy === s.y) return;   // 同一点不重复写（相邻段共用端点）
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

/**
 * 均价线（单色折线，2026-12-07 主人：分时网格也要均价线）：
 * 不按多空分色（均价线只一条），缺值断开、不插值、不拿 0 填。
 */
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


/** 该分钟量柱朝上（涨）还是朝下（跌）：与上一分钟收盘比；第一根与昨收比 */
function barUp(closes, i) {
  const c = finite(closes[i]);
  if (c == null) return true;
  for (let j = i - 1; j >= 0; j -= 1) {
    const p = finite(closes[j]);
    if (p != null) return c >= p;
  }
  return true;
}

/**
 * 分钟成交额柱 → 两条 path（涨 / 跌），柱高按当日最大分钟额归一。
 * 用竖直线段 `M x,yBottom V yTop` + stroke-width（宽度随容器缩放，相邻柱不重叠）。
 * 最小可见高 0.6 用户单位：尾盘几千元的量也要看得见一根细线，而不是彻底消失。
 */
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

/** 较昨同刻量比：今日累计额 ÷ 昨日同一槽位累计额。基准缺失/为 0 → '—'（不编 1.00） */
export function ratioText(todayCum, baseCum) {
  const a = finite(todayCum);
  const b = finite(baseCum);
  if (a == null || b == null || !(b > 0)) return '—';
  return '×' + (a / b).toFixed(2);
}

/**
 * 成交对比：今日累计成交额 − 昨日同刻累计成交额（正 = 放量，负 = 缩量）。
 * 参考站 onechartlab 的「成交对比」就是这个差值，它在主图里以中线为零轴铺底。
 * 基准没有槽位 → 该槽 null（不拿 0 充数，否则图上会凭空少一块）。
 */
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

/**
 * 只保留「真的有成交」的槽位（close 非空）。
 *
 * 2026-12-07 修：`cum` 是逐槽累加、无数据的槽位**继续沿用当前累计值**（ratioText 的「较昨」
 * 靠它取分位，不能改）。但成交对比背景不能拿它当全天：那样等于假设「从现在到收盘一笔都不成交」，
 * 差值会一路斜到 15:00，在图上就是一大块盖住半张图的三角（实测 09:35 就已经铺满）。
 * 所以画图前按 close 把未到的槽位剔掉。
 */
export function maskByClose(vals, close) {
  const a = vals || [];
  const c = close || [];
  const out = new Array(a.length).fill(null);
  for (let i = 0; i < a.length; i += 1) {
    if (finite(c[i]) != null && finite(a[i]) != null) out[i] = a[i];
  }
  return out;
}

/** 绝对值最大（纵轴半幅用）；空/全 0 → 0 */
export function maxAbsOf(vals) {
  let m = 0;
  (vals || []).forEach((v) => {
    const n = finite(v);
    if (n != null) m = Math.max(m, Math.abs(n));
  });
  return m;
}

/**
 * 成交对比背景：正值一条（中线以上）、负值一条（中线以下），各自闭合到中线。
 * 跨零不切分、直接钳到 0（max(0,v) / min(0,v)），视觉上是两块叠在一起的半透明面积，
 * 比逐点切分便宜得多，且分时线始终压在最上层。
 */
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

/** 前一交易日的累计额序列（对齐槽位），给 ratioText 当分母 */
export function cumBySlot(dayPayload) {
  return buildSeries(dayPayload).cum;
}

// ============================================================================
// 取数层
// ============================================================================

/** 限并发执行；signal 中断后未启动的立即放弃（已发的让它们跑完，结果按 signal 丢弃） */
async function pool(items, limit, fn, signal) {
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

/** 行情小卡给的 codes → [ts_code, name]（用户拖拽顺序优先，没排过的保持原序排最后） */
function normalizeCodes(quotes, order) {
  const out = [];
  (quotes || []).forEach((q) => {
    const ts = q && q.code ? String(q.code).trim().toUpperCase() : '';
    if (!ts) return;
    if (out.some((x) => x.ts === ts)) return;
    out.push({ ts: ts, name: q.name ? String(q.name) : ts });
  });
  return applyOrder(out, order);
}

/**
 * 拖拽排序（2026-12-05 主人：卡片要能拖动排序）。纯函数，单测直接打：
 * 顺序表里有的按它的下标排，没排过的保持原相对顺序接在后面（新指数入场不会被挤到最前）。
 */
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
  const mode = readStore(MODE_KEY, 'grid') === 'compact' ? 'compact' : 'grid';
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
    todayDate: '',
    baseDate: '',
    baseLoading: false,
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
  + '<button type="button" class="ig-btn" data-ig-mode="grid">分时网格</button>'
  + '<button type="button" class="ig-btn" data-ig-mode="compact">紧凑卡</button>'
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
  return '<div class="ig-cell" data-code="' + ts + '" draggable="true" title="拖拽可换位置">'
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
  const grid = st.mode !== 'compact';
  if (st.dom.grid) st.dom.grid.classList.toggle('ig-off', !grid);
  if (st.compactEl) st.compactEl.classList.toggle('ig-off', grid);
  if (st.dom.tool) {
    Array.from(st.dom.tool.querySelectorAll('[data-ig-mode]')).forEach((b) => {
      b.setAttribute('aria-pressed', b.getAttribute('data-ig-mode') === st.mode ? 'true' : 'false');
    });
    Array.from(st.dom.tool.querySelectorAll('[data-ig-cols]')).forEach((b) => {
      b.setAttribute('aria-pressed', Number(b.getAttribute('data-ig-cols')) === st.cols ? 'true' : 'false');
    });
  }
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

/** 游标读数：时刻 / 现价 / 涨跌幅（不加额，宽度不够） */
function cursorReadout(st, cell, at) {
  const s = st.today[cell.ts];
  if (!s || !s.ok) return '<b>—</b>';
  const c = s.close[at];
  if (c == null) return '<b>' + esc(s.slots[at] || '') + '</b><i>—</i>';
  const v = s.pct[at];
  const tone = v > 0 ? 'it-up' : (v < 0 ? 'it-down' : '');
  return '<b>' + esc(s.slots[at] || '') + '</b>'
    + '<span>' + esc(num(c, 2)) + '</span>'
    + '<i class="ig-pct ' + tone + '">' + esc(pct(v, 2)) + '</i>';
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
    + '<div class="ig-note ig-off"></div>';
  st.dom.tool = (extTool ? st.toolHost : st.host).querySelector('.ig-tool');
  st.dom.grid = st.host.querySelector('.ig-grid');
  st.dom.note = st.host.querySelector('.ig-note');
  st.note = '';

  st._onClick = (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const mb = t.closest('[data-ig-mode]');
    if (mb) {
      st.mode = mb.getAttribute('data-ig-mode') === 'compact' ? 'compact' : 'grid';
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
  st.baseLoading = true;
  try {
    const rows = await pool(missing, 2, (c) => st.api.get(
      '/api/p/kline/intraday_multi/' + encodeURIComponent(c.ts) + '?days=2').catch(() => null));
    if (!st.alive) return;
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
    st.baseLoading = false;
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
  if (!st.codes.length) {
    paint(st);
    setNote(st, '行情未就绪（market_quotes 为空），暂无可对比的指数');
    return;
  }
  if (typeof document !== 'undefined' && document.hidden) return;
  const ac = new AbortController();
  if (st.inflight) st.inflight.abort();     // 新的一拍到了，上一拍在途的作废
  st.inflight = ac;
  const list = st.codes.slice();
  const rows = await pool(list, CONCURRENCY,
    (c) => st.api.get('/api/p/kline/intraday/' + encodeURIComponent(c.ts)).catch(() => null));
  if (!st.alive || ac.signal.aborted) return;   // 被下一拍打断：结果丢弃，不动 DOM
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
    // 基准（昨日同刻）不拦首绘：先画图，回填完再刷读数。首拍会等它一次，当天不再重取。
    await loadBase(st, list);
    if (st.alive && !ac.signal.aborted) paint(st);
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
  st.cells = [];
  st.cursors = null;
  st.dom = {};
}

/** 切视图时外部（frontend.js 的 render）不需要额外动作；这里导出给需要显式刷新显隐的调用方 */
export function syncMode(st) {
  if (st && st.alive && st.dom.tool) applyMode(st);
}
