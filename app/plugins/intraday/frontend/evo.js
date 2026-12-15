/**
 * intraday 卡 · 日内演化（活跃指数 × 指数贡献演变）
 * 照旧页 engine/web/index.html:3689-4313 搬（`_evo*` 共 55 个函数），逐函数对应见文末「函数对照」。
 *
 * 与旧页的**四处结构性差别**（都是「整页 → 卡片」的必然结果，语义一个没动）：
 *
 * ① **模块级状态 → 每实例状态**。旧页 17 个模块级变量（`_evoDir/_evoMode/_evoSrt/_evoSel/_evoHover/
 *    `_evoCursor/_evoIdxOn/_evoRange/_evoRangeDrag/_evoDrag/_evoRangeBase/_evoWin/_evoDelegated/
 *    `_evoMouse/_evoWheelLock/_evoBfState/_evoBfTimer`）全部下沉到 `createState()` 的返回值。
 *    旧页靠 `let _evoDelegated=false` + `if(!host||_evoDelegated) return` 防重复绑，因为
 *    `#panel-intraday` 每 3s 被整体重建、事件会跟着丢。卡片里宿主是 mount 时新建的节点、
 *    `paint()` 只重建 `.evo-body` 的 innerHTML，委托绑在**不参与重绘的** `.it-card` 上，
 *    「只绑一次」由「mount 一次」天然保证；每实例自带 AbortController，unmount 一次全解
 *    （含 window 上的 keydown 与 blur）。
 *
 * ② **`getElementById` → 容器内查询**。旧页 5 个 id 在卡片里都不存在：
 *    `#amvEvoBody`(14 处) → `st.body`；`#evoCard`(5 处) → `st.body.querySelector('.evo-card')`；
 *    `#evoPaneL`(2 处) → 左栏 `.evo-pane`；`#panel-intraday`(1 处，委托宿主) → `st.el`；
 *    `#evoBfBtn`(1 处) → 由 `_evoBfLabel()` 的状态位驱动重绘，不再按 id 改文案。
 *    **注意 `.evo-card` 必须每次现查**：它就在 `st.body` 里，paint 会把它一起换掉。
 *
 * ③ **浮层留容器内**。`.evo-card` 旧页本来就是 `position:absolute` 挂在
 *    `.evo-pane{position:relative}` 里（不是 body + fixed），所以只把 pane 换成容器内节点即可；
 *    坐标算法（`_evoPlaceCard`）逐字照搬。（盘中预测浮层 `_evoPlaceFc` 已于 2026-11-05 随预测功能一并删除。）
 *
 * ④ **内联 onclick → data-act 委托**。旧页 6 类内联调用
 *    （`evoSetMode / evoSet / evoSetSrt / evoToggleIdx / evoBackfill / evoClearRange`）
 *    改成 `data-act="evo-mode|evo-dir|evo-srt|evo-idx|evo-bf|evo-clear"`，由 `.it-card` 上的
 *    一个委托按旧页同款 `closest('[data-*]')` 分派。
 *
 * 三处**有意偏离**（不改行为，只为卡里能跑）：
 *   a. `_EVO_PAL`(10 色) / `_EVO_IDX_PAL`(6 色) 是裸 hex —— 旧页标注 `theme-lint-allow: 折线多色区分`。
 *      这里**同样登记为例外**（`app/tests/test_fe_shell_bridge.py` 的 `HEX_ALLOWED_BY_FILE`），
 *      理由与旧页一致：多色折线必须用固定色互相区分，派生自主题色无法保证 10 条线可分。
 *   b. 回填按钮走 `ctx.api.post` / `ctx.api.get`（卡片统一取数通道），旧页是裸 fetch。
 *      端点与语义不变：POST /api/sector_track_backfill、GET /api/p/sector/track_backfill_status。
 *   c. `_evoBfReload` 旧页调 `_stAt = 0; loadSectorTrack()` 强刷轨迹缓存；卡片里轨迹缓存是
 *      frontend.js 的 `S.trackRaw / S.trackAt`（**不在 sector.js**），故改为调 hooks.reloadTrack()，
 *      由 frontend.js 清缓存并重取，再回灌 `st.hooks.track()`。sector.js 一行未动。
 *
 * 其余**逐字照搬**、一处不改的硬骨：
 *   · `data-ml/mr/w/n/off` 五个数据属性 —— 四套手势全靠 `_evoIdxAt` 用它们把 clientX 反算成采样点索引；
 *   · `_evoFitH` 空函数（旧页 2026-10-18 修的「量高写回 → 正反馈越算越大」，调用点保留）；
 *   · 滚轮 90ms 节流（`_evoWheelLock`，「同一手势不要当多次缩放」）；
 *   · 右键松手即把 `_evoWin` 收窄到该段（照源码 app.js:366「框选即切统计区间」），并**清掉** `_evoRange`；
 *   · `_evoCardUpdate` 的三种收起条件（无光标且无区间 / 无行 / 无快照）——2026-10-18 修过「卡片挂在屏上关不掉」。
 */

import { clsUp, esc, num } from './format.js';
import {
  EVO_IDX,
  MODE_TITLE,
  SESS_AFTER,
  SESS_CLOSE,
  SESS_MIN,
  SESS_NOON,
  SESS_OPEN,
  chartSvgs,
  evoCardEl,
  evoSnaps,
  fmtVal,
  idxAt,
  paneLEl,
  pxOf,
  rankVal,
  toGlobal,
  toLocal,
  unitOf,
} from './evo_calc.js';
import { buildEvoHtml, cursorRows, rangeRows } from './evo_render.js';

// ---------------------------------------------------------------- 调色板（旧页 4064 / 4068）

/** 旧页 4064：贡献图 10 色折线。theme-lint-allow: 折线多色区分（见文件头偏离 a） */
export const EVO_PAL = ['#CB5A48', '#2F6FEB', '#129D6B', '#B8791A', '#8B5CF6',
  '#D6336C', '#0E8F9E', '#7A8B1F', '#4C6EF5', '#C2600F'];

/** 旧页 4068：六指数色板 = 源码图例的 --curve 值。theme-lint-allow: 指数线区分色（偏离 a） */
export const EVO_IDX_PAL = ['#bc94e8', '#61c8c0', '#e387ac', '#74a8ed', '#a6ce72', '#e88174'];

/** 旧页 4088：左图 viewBox 高（2026-10-18 主人「拉长一点」，等比渲染字号不变形） */
export const EVO_CHART_H = 330;

export { EVO_IDX, SESS_OPEN, SESS_NOON, SESS_AFTER, SESS_CLOSE, SESS_MIN, MODE_TITLE };

const EVO_CFG = { EVO_PAL, EVO_IDX_PAL, EVO_CHART_H };

// ---------------------------------------------------------------- 实例状态（约束①）

/**
 * 视角状态“最后选择”（模块级，随页存活；2026-10-28 N20261028-140538-40）。
 * shell 切卡会 unmount→ mount（实测：离开后 .evo-body 消失、回来重建），实例状态会归零；
 * 主人选了「正负对比 / 行情涨跌 / AMV 排序」再切回来发现回到正向，就会被读成「功能不可用」。
 * 故只把**视角四项**存到模块级，数据状态（sel/hover/cursor/区间）仍只活在本实例。
 */
const VIEW = { dir: 'pos', mode: 'amv', srt: 'contrib', idxOn: {} };

export function createState(cardEl, bodyEl, hooks) {
  return {
    el: cardEl,                       // 委托宿主 = .it-card（旧页 #panel-intraday）
    body: bodyEl,                     // 重绘容器（旧页 #amvEvoBody）
    hooks: hooks || {},               // { track(), amv(), api, reloadTrack() }
    alive: true,
    // 旧页 3680-3686 的模块级状态，逐个下沉；视角三项（方向/模式/排序/叠加）从 VIEW 恢复：
    // 切到别的卡再回来会重建实例（shell unmount → mount），不读 VIEW 就会静默掉回默认值。
    dir: VIEW.dir, mode: VIEW.mode, srt: VIEW.srt, sel: null, hover: null, cursor: null,
    idxOn: Object.assign({}, VIEW.idxOn),   // 六指数叠加开关（源码 data-index-toggle）
    range: null, rangeDrag: false, drag: null, rangeBase: null, win: null,
    mouse: { x: 0, y: 0 },
    bfState: '', bfTimer: null, bfTimers: [],
    ac: new AbortController(),
  };
}

// ---------------------------------------------------------------- 整块（渲染委托给 evo_render.js）

export function html(st) {
  return buildEvoHtml(st, EVO_CFG);
}

// ---------------------------------------------------------------- 高亮 / 十字线 / 区间（旧页 3733-3876）

/** 旧页 3733 `_evoApplyHl`：sel ∪ hover = 亮，其余 dim */
function applyHl(st) {
  if (!st.body) return;
  const any = (st.sel != null) || (st.hover != null);
  st.body.querySelectorAll('.evo-line').forEach((p) => {
    const k = p.dataset.code;
    const on = (st.sel === k) || (st.hover === k);
    p.style.opacity = on ? '1' : (any ? '0.18' : '0.92');
    p.setAttribute('stroke-width', (st.sel === k) ? '2.6' : (on ? '2.1' : '1.5'));
  });
  st.body.querySelectorAll('.evo-rank-row').forEach((r) => {
    const k = r.dataset.code;
    const on = (st.sel === k) || (st.hover === k);
    r.classList.toggle('sel', st.sel === k);
    r.classList.toggle('hi', on && st.sel !== k);
    r.style.opacity = (any && !on) ? '0.45' : '1';
  });
}

/** 旧页 3741 `_evoDrawCross`：两图同索引各画一条竖线 */
function drawCross(st, svg, gidx) {
  const g = svg.querySelector('.evo-cross');
  if (!g) return;
  const idx = toLocal(svg, gidx);
  if (idx == null || idx < 0 || idx > (+svg.dataset.n - 1)) {
    g.setAttribute('display', 'none'); g.innerHTML = ''; return;
  }
  const N = +svg.dataset.n;
  if (!(N > 0)) return;
  const px = pxOf(st, svg, gidx);
  const H = svg.viewBox.baseVal.height;
  g.innerHTML = '<line x1="' + px.toFixed(1) + '" y1="0" x2="' + px.toFixed(1) + '" y2="' + H + '" class="evo-cross-v"/>';
  g.setAttribute('display', 'inline');
}

/** 旧页 3753 `_evoDrawRange`：两图同步画区间带 + 两端竖线 */
function drawRange(st, svg, ga, gb) {
  const g = svg.querySelector('.evo-range');
  if (!g) return;
  const N = +svg.dataset.n; const ML = +svg.dataset.ml; const MR = +svg.dataset.mr; const W = +svg.dataset.w;
  const a = toLocal(svg, ga); const b = toLocal(svg, gb);
  const a2 = Math.max(0, Math.min(N - 1, a == null ? 0 : a));
  const b2 = Math.max(0, Math.min(N - 1, b == null ? a2 : b));
  if (ga == null || !(N > 0) || (a < 0 && b < 0) || (a > N - 1 && b > N - 1)) {
    g.setAttribute('display', 'none'); g.innerHTML = ''; return;
  }
  const X = (i) => pxOf(st, svg, toGlobal(svg, i));
  const H = svg.viewBox.baseVal.height;
  const x1 = Math.min(X(a2), X(b2)); const x2 = Math.max(X(a2), X(b2));
  g.innerHTML = '<rect class="evo-range-band" x="' + x1.toFixed(1) + '" y="0" width="'
    + Math.max(1, x2 - x1).toFixed(1) + '" height="' + H + '"/>'
    + '<line class="evo-range-edge" x1="' + x1.toFixed(1) + '" y1="0" x2="' + x1.toFixed(1) + '" y2="' + H + '"/>'
    + '<line class="evo-range-edge" x1="' + x2.toFixed(1) + '" y1="0" x2="' + x2.toFixed(1) + '" y2="' + H + '"/>';
  g.setAttribute('display', 'inline');
}

/** 旧页 3776 `_evoApplyRange`：把当前区间套到所有图上 */
function applyRange(st) {
  if (!st.body) return;
  const r = st.range;
  chartSvgs(st).forEach((svg) => {
    if (!r) drawRange(st, svg, null, null);
    else drawRange(st, svg, r.a, r.b);
  });
}

function placeCard(card, pane, ev) {
  const pr = pane.getBoundingClientRect();
  const cw = card.offsetWidth || 150; const ch = card.offsetHeight || 120;
  let x = (ev ? ev.clientX : pr.left + 40) - pr.left + 14;
  let y = (ev ? ev.clientY : pr.top + 20) - pr.top + 12;
  x = Math.max(4, Math.min(x, Math.max(4, pr.width - cw - 4)));
  y = Math.max(4, Math.min(y, Math.max(4, pr.height - ch - 4)));
  card.style.left = x.toFixed(0) + 'px';
  card.style.top = y.toFixed(0) + 'px';
}

/** 旧页 3802 `_evoCardUpdate`：光标卡 / 区间卡的三种收起条件与两种位置（左上角固定 vs 跟鼠标） */
function cardUpdate(st, idx, ev) {
  const card = evoCardEl(st);
  const pane = paneLEl(st);
  if (!card || !pane) return;
  const snaps = evoSnaps(st);
  if (!snaps.length) { card.hidden = true; return; }
  const inRange = !!(st.range && st.range.a != null && st.range.b != null);
  if (idx == null && !inRange) { card.hidden = true; card.innerHTML = ''; return; }
  if (inRange) {
    const a = Math.min(st.range.a, st.range.b); const b = Math.max(st.range.a, st.range.b);
    const s0 = snaps[a] || {}; const s1 = snaps[b] || {};
    const rows = rangeRows(st, s0, s1, EVO_IDX_PAL);
    card.innerHTML = '<div class="evo-card-t">' + esc(String(s0.ts || '').slice(11, 16)) + ' — '
      + esc(String(s1.ts || '').slice(11, 16))
      + '<span class="evo-card-x" data-act="evo-clear" title="恢复全区间">×</span></div>'
      + rows.map((r) => '<div class="evo-card-r"><span class="evo-card-k" style="color:' + r.c + '">'
        + esc(r.k) + '：</span><span class="evo-card-l">区间涨幅</span>'
        + '<span class="evo-card-v ' + clsUp(r.v) + '">'
        + (r.v == null ? '—' : (r.v > 0 ? '+' : '') + num(r.v, 2) + '%') + '</span></div>').join('');
    card.hidden = false;
    card.style.left = '8px';
    card.style.top = '8px';
    return;
  }
  if (idx == null || !snaps.length) { card.hidden = true; return; }
  const s = snaps[idx] || {};
  const rows = cursorRows(st, s, EVO_IDX_PAL);
  if (!rows.length) { card.hidden = true; return; }
  card.innerHTML = '<div class="evo-card-t">' + (esc(String(s.ts || '').slice(11, 19) || '—')) + '</div>'
    + rows.map((r) => '<div class="evo-card-r"><span class="evo-card-k" style="color:' + r.c + '">'
      + esc(r.k) + '：</span><span class="evo-card-l">区间涨跌</span>'
      + '<span class="evo-card-v ' + clsUp(r.v) + '">'
      + (r.v == null ? '—' : (r.v > 0 ? '+' : '') + num(r.v, 2) + '%') + '</span></div>').join('');
  card.hidden = false;
  placeCard(card, pane, ev);
}

/** 旧页 3838 `_evoRankSync`：右榜数值跟着光标时点走（区间模式下改为区间涨幅） */
function rankSync(st, idx) {
  if (!st.body) return;
  const snaps = evoSnaps(st);
  if (!snaps.length) return;
  const inRange = !!(st.range && st.range.a != null && st.range.b != null);
  const s = (idx == null) ? snaps[snaps.length - 1] : (snaps[idx] || {});
  const a = inRange ? Math.min(st.range.a, st.range.b) : null;
  const s0 = inRange ? (snaps[a] || {}) : null;
  const rows = Array.from(st.body.querySelectorAll('.evo-rank-row'));
  const vals = rows.map((r) => {
    if (inRange) {
      const v0 = rankVal(st, r.dataset.code, s0);
      const v1 = rankVal(st, r.dataset.code, s);
      return (v0 == null || v1 == null) ? null : v1 - v0;
    }
    return rankVal(st, r.dataset.code, s);
  });
  const maxAbs = Math.max(0.01, ...vals.map((x) => (x == null ? 0 : Math.abs(x))));
  rows.forEach((r, idxRow) => {
    const v = vals[idxRow];
    const el = r.querySelector('.evo-rank-val');
    if (el) { el.textContent = (v == null ? '—' : fmtVal(v) + unitOf(st)); el.className = 'evo-rank-val ' + clsUp(v); }
    const bar = r.querySelector('.evo-bar-fill');
    if (bar) {
      const numV = v == null ? 0 : Number(v);
      const w = Math.min(50, (Math.abs(numV) / maxAbs) * 50);
      bar.style.left = (numV >= 0 ? 50 : 50 - w).toFixed(1) + '%';
      bar.style.width = w.toFixed(1) + '%';
      bar.className = 'evo-bar-fill ' + clsUp(numV);
    }
  });
}

/** 旧页 3870 `_evoApplyCursor`：两图画线 + 光标卡 + 右榜跟随 */
function applyCursor(st, idx, ev) {
  st.cursor = idx;
  if (!st.body) return;
  chartSvgs(st).forEach((svg) => drawCross(st, svg, idx));
  cardUpdate(st, idx, ev);
  rankSync(st, idx);
}


// ---------------------------------------------------------------- 重绘（旧页 3690 `_evoPaint`）

/** 旧页 3690：清光标 → 重填 → 校验悬停 → 重套高亮 → 对齐预测浮层 */
export function paint(st) {
  if (!st || !st.body) return;
  st.cursor = null;
  st.body.innerHTML = html(st);
  if (st.hover) {
    const t = (st.el && st.el.ownerDocument) ? st.el.ownerDocument.elementFromPoint(st.mouse.x, st.mouse.y) : null;
    if (hitCode(st, t) !== st.hover) st.hover = null;
  }
  applyHl(st);
  fitH();          // 旧页 4090 空函数，调用点不删
}

/** 旧页 4090 `_evoFitH`：**空函数，原样保留**（旧页 2026-10-18 修过「量高写回→正反馈越算越大」，调用点保留） */
function fitH() { /* 故意为空：调用点在 paint 里，别删 */ }

/** 旧页 3701 `_evoHitCode`：从事件节点反查板块码（限定在 .evo-body 内） */
function hitCode(st, t) {
  if (!t || !t.closest) return null;
  if (!st.body || !st.body.contains(t)) return null;
  const n = t.closest('[data-code]');
  return (n && n.dataset.code) ? n.dataset.code : null;
}

/** 旧页 3695 `_evoRe` */
export const repaint = paint;

// ---------------------------------------------------------------- 回填（旧页 4021-4060）

function bfMark(st, s, ms) {
  st.bfState = s;
  paint(st);
  if (ms) {
    const id = setTimeout(() => {
      if (st.bfState === s) { st.bfState = ''; paint(st); }
    }, ms);
    st.bfTimers.push(id);
  }
}

async function reloadTrack(st) {
  if (st.hooks && st.hooks.reloadTrack) await st.hooks.reloadTrack();
  paint(st);
}

export async function backfill(st) {
  if (st.bfState === 'checking' || st.bfState === 'running') return;
  bfMark(st, 'checking');
  let r = null;
  try { r = await st.hooks.api.post('/api/sector_track_backfill'); } catch (e) { r = null; }
  if (!r) { bfMark(st, 'err', 4000); return; }
  if (r.status === 'ok') { bfMark(st, 'ok', 2500); await reloadTrack(st); return; }
  if (r.status === 'started' || r.status === 'busy') {
    st.bfState = 'running';
    paint(st);
    bfPoll(st);
    return;
  }
  bfMark(st, 'err', 4000);
}

function bfPoll(st) {
  if (st.bfTimer) clearInterval(st.bfTimer);
  st.bfTimer = setInterval(async () => {
    let s = null;
    try { s = await st.hooks.api.get('/api/p/sector/track_backfill_status'); } catch (e) { return; }
    const sf = (s && s.status_file) || {};
    if (sf.status === 'done') {
      clearInterval(st.bfTimer); st.bfTimer = null;
      bfMark(st, 'done:' + (sf.filled || 0), 4000);
      await reloadTrack(st);
    } else if (sf.status === 'error') {
      clearInterval(st.bfTimer); st.bfTimer = null;
      bfMark(st, 'err', 6000);
    }
  }, 6000);
}

// ---------------------------------------------------------------- 切视图 / 钉住（旧页 3696-3710）

export function setMode(st, m) { VIEW.mode = m; st.mode = m; st.hover = null; paint(st); }
export function setDir(st, d) { VIEW.dir = d; st.dir = d; st.sel = null; st.hover = null; paint(st); }
export function setSrt(st, s) { VIEW.srt = s; st.srt = s; st.sel = null; st.hover = null; paint(st); }
export function toggleIdx(st, c) {
  st.idxOn[c] = !st.idxOn[c];
  VIEW.idxOn = Object.assign({}, st.idxOn);
  paint(st);
}
export function togglePin(st, code) {
  if (!code) return;
  st.sel = (st.sel === code) ? null : code;
  paint(st);
}

/**
 * 2026-10-26 主人：「点击板块时，不再默认打开板块详情，而是跳到下方显示，
 * 同时板块排名内对应板块出现选中效果」（箭头指向右侧板块榜 → 研究卡左栏排名）
 *
 * 于是：右榜行点击 → ① 本卡里把这板块钉住高亮；② 交给前端 hooks.pickBoard → 研究卡选中它 + 滚到那儿。
 * 不再带 data-open-amv，宿主不会弹详情卡。
 */
export function gotoBoard(st, code) {
  if (!code) return;
  if (st.sel !== code) { st.sel = code; paint(st); }
  const fn = st.hooks && st.hooks.pickBoard;
  if (typeof fn === 'function') fn(code);
}

/** 旧页 3814 `evoClearRange`：清区间 + 收起卡片（2026-10-18 修「卡片一直跟着鼠标不消失」） */
export function clearRange(st) {
  st.range = null; st.rangeDrag = false; st.rangeBase = null;
  const card = evoCardEl(st);
  if (card) { card.hidden = true; card.innerHTML = ''; }
  st.cursor = null;
  applyRange(st);
  paint(st);
}

// ---------------------------------------------------------------- 事件委托（旧页 3886 `_evoBind`）

export function bind(st) {
  const host = st.el;
  const ac = st.ac;
  const opt = { signal: ac.signal };
  const inEvo = (t) => !!(t && st.body && st.body.contains(t));

  // ---- 光标：任一张图上移动 → 取该图采样点索引 → 两图一起画线
  host.addEventListener('mousemove', (ev) => {
    if (!inEvo(ev.target)) return;
    st.mouse = { x: ev.clientX, y: ev.clientY };
    const svg = ev.target.closest && ev.target.closest('svg.st-chart[data-evo]');
    if (!svg) {
      if (st.cursor != null) applyCursor(st, null, ev);
      return;
    }
    const box = svg.getBoundingClientRect();
    if (!box.width) return;
    const ML = +svg.dataset.ml; const MR = +svg.dataset.mr; const W = +svg.dataset.w;
    const vx = (ev.clientX - box.left) * (W / box.width);
    const plot = W - ML - MR;
    if (vx < ML - 2 || vx > ML + plot + 2) {
      if (st.cursor != null) applyCursor(st, null, ev);
      return;
    }
    // 固定时间轴：不再自己算索引，统一走 idxAt（时间反算），与曲线映射同源
    const idx = idxAt(st, svg, ev.clientX);
    if (idx !== st.cursor) applyCursor(st, idx, ev);
    else cardUpdate(st, idx, ev);   // 索引没变也要跟手（卡片位置）
  }, opt);

  host.addEventListener('mouseover', (ev) => {
    if (!inEvo(ev.target)) return;
    const k = hitCode(st, ev.target);
    if (k === st.hover) return;
    st.hover = k || null;
    applyHl(st);
  }, opt);

  host.addEventListener('mouseout', (ev) => {
    if (!inEvo(ev.target)) return;
    const k = hitCode(st, ev.target);
    if (!k) return;
    if (hitCode(st, ev.relatedTarget) === k) return;
    if (st.hover === k) { st.hover = null; applyHl(st); }
  }, opt);

  host.addEventListener('mouseleave', () => {
    if (st.hover) { st.hover = null; applyHl(st); }
    if (st.cursor != null) applyCursor(st, null, null);
    const card = evoCardEl(st);
    if (card && !(st.range && st.range.a != null && st.range.b != null)) { card.hidden = true; card.innerHTML = ''; }
  }, opt);

  window.addEventListener('blur', () => {
    if (st.hover) { st.hover = null; applyHl(st); }
  }, { passive: true, signal: ac.signal });

  // ---- 点击：钉住曲线（旧页 `.evo-hit`）+ 工具条/图例/回填/清区间（内联 onclick 改 data-act）
  host.addEventListener('click', (ev) => {
    if (!inEvo(ev.target)) return;
    const act = ev.target.closest && ev.target.closest('[data-act]');
    if (act) {
      const a = act.dataset.act;
      if (a === 'evo-mode') { setMode(st, act.dataset.v); return; }
      if (a === 'evo-dir') { setDir(st, act.dataset.v); return; }
      if (a === 'evo-srt') { setSrt(st, act.dataset.v); return; }
      if (a === 'evo-idx') { toggleIdx(st, act.dataset.code); return; }
      if (a === 'evo-bf') { backfill(st); return; }
      if (a === 'evo-clear') { clearRange(st); return; }
      // 2026-10-26 主人：「点击板块时，不再默认打开板块详情，而是跳到下方显示，
      // 同时板块排名内对应板块出现选中效果」
      if (a === 'evo-goto') { gotoBoard(st, act.dataset.goto || act.dataset.code); return; }
    }
    const hit = ev.target.closest && ev.target.closest('.evo-hit');
    if (hit && hit.dataset.code) togglePin(st, hit.dataset.code);
  }, opt);

  // ---- 右键拖拽量区间（2026-10-18 主人令：右键可以看区间涨幅）
  host.addEventListener('contextmenu', (ev) => {
    if (!inEvo(ev.target)) return;
    const svg = ev.target.closest && ev.target.closest('svg.st-chart[data-evo]');
    if (svg) ev.preventDefault();
  }, opt);

  host.addEventListener('mousedown', (ev) => {
    if (!inEvo(ev.target)) return;
    if (ev.button === 2) {                      // 右键：开始量区间
      const svg = ev.target.closest && ev.target.closest('svg.st-chart[data-evo]');
      if (!svg) return;
      ev.preventDefault();
      const i = idxAt(st, svg, ev.clientX);
      if (i == null) return;
      st.rangeDrag = true; st.range = { a: i, b: i };
      applyRange(st); cardUpdate(st, null, ev);
      return;
    }
    // 2026-10-26：Shift 平移已取消（固定时间轴，不允许改缩放比），旧页那个 data-n 混用的 bug 一并没了
  }, opt);

  host.addEventListener('mouseup', (ev) => {
    if (ev.button === 2 && st.rangeDrag) {
      st.rangeDrag = false;
      if (st.range && st.range.a != null && st.range.b != null) {
        const snaps = evoSnaps(st);
        const a = Math.min(st.range.a, st.range.b); const b = Math.max(st.range.a, st.range.b);
        if (b - a < 1) { st.range = null; applyRange(st); paint(st); return; }   // 单击（未拉开）→ 不算区间
        // 2026-10-26 主人「固定时间轴」：松手**不再把窗口收窄**（收窄 = 又拉伸了一回，
        // 与「固定」互斥）。区间改为纯量具：带子 + 区间卡留在屏上，Esc / × 清。
      }
      return;
    }
    if (st.drag) st.drag = null;
  }, opt);

  // ---- 拖拽中：右键拉区间
  host.addEventListener('mousemove', (ev) => {
    if (!inEvo(ev.target) && !st.rangeDrag) return;
    if (st.rangeDrag && st.range) {
      const svg = (ev.target.closest && ev.target.closest('svg.st-chart[data-evo]'))
        || (st.body && st.body.querySelector('svg.st-chart[data-evo]'));
      if (!svg) return;
      const i = idxAt(st, svg, ev.clientX);
      if (i == null) return;
      st.range.b = i; applyRange(st); cardUpdate(st, null, ev);
    }
  }, opt);

  // ---- 滚轮缩放：2026-10-26 主人「这两张图表的滚轮缩放功能取消。固定时间轴，盘中不再拉伸K线」
  // 监听器不绑了（旧页的 90ms 节流 wheelLock 也一并停用）。轴固定，就不存在缩放比可改。

  // ---- Esc 清除区间
  window.addEventListener('keydown', (ev) => {
    if (st.wrap && st.wrap.closest && st.wrap.closest('[hidden]')) return;
    if (ev.key === 'Escape' && st.range) clearRange(st);
  }, opt);
}

export function unbind(st) {
  if (!st) return;
  st.alive = false;
  if (st.bfTimer) { clearInterval(st.bfTimer); st.bfTimer = null; }
  (st.bfTimers || []).forEach((id) => clearTimeout(id));
  st.bfTimers = [];
  try { st.ac.abort(); } catch (e) { /* 已 abort：忽略 */ }
}

/**
 * 函数对照（旧页 → 本模块）
 *
 * 3690 _evoPaint        → paint           3695 _evoRe           → repaint
 * 3696 evoSet           → setDir          3697 evoSetMode       → setMode
 * 3698 evoSetSrt        → setSrt          3699 evoToggleIdx     → toggleIdx
 * 3700 _evoTogglePin    → togglePin       3701 _evoHitCode      → hitCode
 * 3704 _evoIdxAt        → idxAt           3712 _evoView         → viewOf
 * 3733 _evoApplyHl      → applyHl         3741 _evoDrawCross    → drawCross
 * 3753 _evoDrawRange    → drawRange       3776 _evoApplyRange   → applyRange
 * 3783 _evoCursorRows   → cursorRows      3788 _evoCardUpdate   → cardUpdate
 * 3802 _evoPlaceCard    → placeCard       3814 evoClearRange    → clearRange
 * 3838 _evoRankSync     → rankSync        3856 _evoRangeRows    → rangeRows
 * 3870 _evoApplyCursor  → applyCursor     3878 _evoToGlobal     → toGlobal
 * 3882 _evoToLocal      → toLocal         3886 _evoBind         → bind
 * 4021 _evoBfLabel      → bfLabel         4032 _evoBfMark       → bfMark
 * 4038 evoBackfill      → backfill        4057 _evoBfPoll       → bfPoll
 * 4060 _evoBfReload     → reloadTrack     4084 _evoFitH         → fitH（空函数）
 * 4085 _evoSnaps        → evoSnaps        4086 _evoTime         → evoTime
 * 4102 _evoXl           → evoXl           4104 _EVO_PAL         → EVO_PAL
 * 4065 _EVO_IDX         → EVO_IDX         4068 _EVO_IDX_PAL     → EVO_IDX_PAL
 * 4071 _evoLastOf       → caliber.lastOf  4072 _evoIdxVal       → idxVal
 * 4074 _evoRankVal      → rankVal         4076 _evoUnit         → unitOf
 * 4077 _evoFmt          → fmtVal          4078 _evoPick         → pick
 * 4111 _evoAmvChart     → amvChart        4183 _evoQuoteChart   → quoteChart
 * 4224 _evoContribChart → contribChart    4252 _evoRankHtml     → rankHtml
 * 4263 _evoIdxLegend    → idxLegend       4271 _amvEvoHtml      → html
 * 4211 _evoShare        → caliber.shareOf 4218 _evoContrib      → caliber.contribOf
 * 4066 _gapBreak        → caliber.gapBreak 4073 _lineD          → caliber.lineD
 */
