/**
 * intraday 卡 · 板块轮动·当天（照旧页搬，20 个函数）
 *
 * 行为基准 = engine/web/index.html:4751-4905 + 5025-5106：
 *   stSet / _stPaint / _sectorTrackHtml / _stGridHtml / _stQuadHtml
 *   _stHitCode / _stBindQuad / _stApplyHl / _stTipEl / _stTipShow / _stTipHide / _stTipMove
 *   切片与口径（_stSnaps/_stLatest/_stVal/_stSeries/_stChgVal/_stUnit/_stLabel）→ caliber.js
 *
 * 与旧页的三处结构性差别（都是"整页 → 卡片"的必然结果，语义没动）：
 *
 * ① **一次性布尔改了位置**。旧页 `_stBindQuad` 用模块级 `let _stDelegated=false`，
 *    因为 `#panel-intraday` 每 3s 被重建，必须靠它防重复绑。卡片里宿主是 mount 时创建的
 *    新节点、`_stPaint` 只重建 `.st-body` 的 innerHTML，委托绑在**不重建的** `.it-card` 上，
 *    所以"绑一次"由「mount 一次」天然保证 —— 不再需要模块级布尔。
 *    每个实例自带 AbortController，unmount 时 abort，第二张卡挂载时绑的是它自己的节点。
 *    （旧页那种写法在卡片里会静默坏掉：第二张卡 `_stDelegated` 已是 true，事件永远不绑。）
 *
 * ② **宿主换成传入容器**。旧页 `document.getElementById('panel-intraday')` / `'stBody'` /
 *    `'stTip'` 三个 id 在卡片里都不存在，全改成 `st.el` / `closest('.st-body')` / `st.tip`。
 *
 * ③ **浮层留在容器内**。旧页 `#stTip` 挂 `document.body` + `position:fixed`；
 *    这里作为 `.it-card` 的子节点 + `position:absolute`，坐标用 `clientX - cardRect.left` 换算。
 *    滚动时容器与光标相对位置变化，所以补了一个 capture 阶段 scroll 监听按上次光标坐标重算
 *    （旧页 fixed 不存在这个问题）。
 *
 * 数据层零写 DOM：本模块只读 `st.track`（/api/p/sector/track 原样），不取数、不改数据。
 */

import { esc, num, clsUp } from './format.js';
import { snapsOf, latestOf, chgValOf, valOf, lineD } from './caliber.js';
import { quadHtml } from './sector_quad.js';
import { formatCelestialTip } from '../../../web/shared/quad_celestial.js';

const GRID_K = 12;          // 旧页：3 列 × 4 行

/** 建立本实例的板块轮动状态（不碰 DOM）；hooks.pickBoard = 点板块→跳下方研究卡（2026-10-26） */
export function createState(cardEl, bodyEl, hooks) {
  const st = {
    uid: 'i' + Math.random().toString(36).slice(2, 8),   // 每实例唯一：SVG clipPath id 不能撞
    el: cardEl,
    body: bodyEl,
    hooks: hooks || {},
    tip: null,
    track: null,
    view: 'quad',
    cal: 'rel',
    chg: 'e',
    pins: [],
    hover: null,
    celestials: null,
    mouse: { x: 0, y: 0 },
    ac: new AbortController(),
  };
  // 旧页 4755 的 URL 覆盖（验收/截图用，同 ?theme=/?fs= 惯例）
  try {
    const q = new URLSearchParams(location.search);
    const v = q.get('stview');
    if (v === 'quad' || v === 'grid') st.view = v;
    const c = q.get('stchg');
    if (c === 'w' || c === 'e') st.chg = c;
    const cal = q.get('stcal');
    if (cal === 'rel' || cal === 'abs' || cal === 'amt' || cal === 'contrib') st.cal = cal;
  } catch (e) { /* 私有模式读不到 location.search：用默认值 */ }
  return st;
}

/** 旧页 4758 stSet：切视图/涨幅口径，切视图与涨幅时清掉钉住（旧页如此） */
export function stSet(st, k, v) {
  if (k === 'view') { st.view = v; st.pins = []; st.hover = null; if (v !== 'quad') st.celestials = null; }
  else if (k === 'chg') { st.chg = v; st.pins = []; }
  else { st.cal = v; }
  paint(st);
}

// ---------------------------------------------------------------- 渲染入口

/** 旧页 4766 _stPaint：填内容 + 校验悬停 + 重绘浮层 */
export function paint(st) {
  const el = st.body;
  if (!el) return;
  el.innerHTML = html(st);
  if (st.hover) {
    // 重建后校验悬停是否仍成立：鼠标仍在同一板块上 → 保持高亮+提示；否则清掉（防浮层残留）
    const t = document.elementFromPoint(st.mouse.x, st.mouse.y);
    if (hitCode(t) === st.hover) showTip(st, st.hover, st.mouse.x, st.mouse.y);
    else { st.hover = null; applyHl(st); hideTip(st); }
  } else hideTip(st);
}

/** 旧页 4795 _sectorTrackHtml：骨架 + 工具条 */
function html(st) {
  const track = st.track;
  if (!track) return '<p class="muted">板块轮动加载中…（/api/p/sector/track）</p>';
  const snaps = snapsOf(track);
  if (!snaps.length) return '<p class="muted">当天暂无板块快照（盘中 60s 采样后出现；交易日外显示最近收盘）</p>';
  const calName = st.cal === 'rel' ? '超额强度（板块−沪深全A amv_pct）'
    : (st.cal === 'abs' ? '绝对 amv_pct'
      : (st.cal === 'contrib' ? '增量贡献（Δ占比，‰）' : '成交额占比'));
  const calGrp = '<span class="st-grp"><span class="st-k">涨幅</span>'
    + btn(st.chg === 'w', 'st-set', 'chg', 'w', '加权')
    + btn(st.chg === 'e', 'st-set', 'chg', 'e', '等权') + '</span>';
  const srcTxt = st.view === 'quad'
    ? '口径：x=流通市值' + (st.chg === 'w' ? '加权' : '等权') + '真实涨幅 · y=超额 ｜ 归属日 '
      + esc(track.date || '—') + ' ｜ ' + snaps.length + ' 点'
    : '榜：真实涨幅（流通市值' + (st.chg === 'w' ? '加权' : '等权') + '，剔新）· 前10%降序 / 后10%升序 ｜ 归属日 '
      + esc(track.date || '—') + ' ｜ ' + snaps.length + ' 点';
  const staleWarn = track.stale
    ? '<span class="stale-warn" title="' + esc(track.stale_reason || '') + '">⚠ 轨迹断更 '
      + esc(track.stale_reason || '') + '</span>'
    : '';
  const bar = '<div class="st-bar">' + staleWarn
    + '<span class="st-grp">' + btn(st.view === 'quad', 'st-set', 'view', 'quad', '四象')
    + btn(st.view === 'grid', 'st-set', 'view', 'grid', '网格') + '</span>'
    + calGrp + '<span class="src">' + srcTxt + '</span></div>';
  const body = st.view === 'quad'
    ? quadHtml(st)
    : ((st.celestials = null), gridHtml(st) + (snaps.length < 2
      ? '<div class="src">当天仅 1 点（' + esc(calName) + '）——盘中 60s 采样累积后走势更完整</div>'
      : ''));
  return bar + body;
}

/** 工具条按钮：12 个内联 onclick 之一 → data-act 委托（旧页 4599/4605 两处 stSet） */
function btn(on, act, k, v, label) {
  return '<button class="' + (on ? 'on' : '') + '" data-act="' + act + '" data-k="' + esc(k)
    + '" data-v="' + esc(v) + '" aria-pressed="' + on + '">' + esc(label) + '</button>';
}

// ---------------------------------------------------------------- 网格视图（旧页 4821 _stGridHtml）

function gridHtml(st) {
  const track = st.track;
  const latest = latestOf(track);
  const snaps = snapsOf(track);
  if (!latest) return '<p class="muted">网格：暂无数据</p>';
  const wmap = (track && track.weights) || {};
  // 占比：wmap = 前一交易日 EOD 占比（基线）；占比(t) = wmap×(1+amv)/(1+all)
  const shareAt = (snap, code) => {
    const b = snap && snap.boards && snap.boards[code];
    if (!b || wmap[code] == null || b.amv_pct == null || snap.all == null) return null;
    return wmap[code] * (1 + b.amv_pct / 100) / (1 + snap.all / 100);
  };
  const rankOf = (valFn) => {
    const arr = Object.keys(latest.boards || {}).map((c) => ({ c, v: valFn(c) }))
      .filter((x) => x.v != null).sort((a, b) => b.v - a.v);
    const m = {};
    arr.forEach((x, i) => { m[x.c] = i + 1; });
    return m;
  };
  // 旧页 v6-B：榜按【涨幅】排（跟四象 x 一致）
  const all = Object.keys(latest.boards || {}).map((c) => {
    const b = latest.boards[c] || {};
    const s0 = wmap[c];
    const s1 = shareAt(latest, c);
    return {
      code: c, name: b.name || c, chg: chgValOf(latest, c, st.chg), amv: b.amv_pct,
      dw: (s0 != null && s1 != null) ? s1 - s0 : null,
      series: snaps.map((s) => chgValOf(s, c, st.chg)),
    };
  }).filter((r) => r.chg != null);
  if (!all.length) return '<p class="muted">网格：无数据（涨幅口径缺失）</p>';
  const rkNow = rankOf((c) => chgValOf(latest, c, st.chg));
  const refSnap = snaps.find((s) => (s.ts || '').slice(11, 16) >= '10:00') || snaps[0];
  const rkRef = rankOf((c) => chgValOf(refSnap, c, st.chg));
  const rows = all.map((r) => ({
    ...r, rk: rkNow[r.code],
    rkDelta: (rkRef[r.code] != null && rkNow[r.code] != null) ? (rkRef[r.code] - rkNow[r.code]) : null,
  }));
  const desc = rows.slice().sort((a, b) => b.chg - a.chg);
  const topIn = desc.slice(0, GRID_K);                  // 前 10% · 涨幅降序（最强在左上）
  const topOut = desc.slice(-GRID_K).reverse();         // 后 10% · 涨幅升序（最弱在左上）
  // 断点感知迷你走势：按相对 0% 真实涨跌着色，跨 0% 补零轴虚线 + 柔和面积底填充
  const spark = (series) => {
    const s = series.filter((v) => v != null);
    if (s.length < 2) return '';
    const ma = s.map((v, i) => {
      const a = Math.max(0, i - 9);
      const seg = s.slice(a, i + 1);
      return seg.reduce((p, q) => p + q, 0) / seg.length;
    });
    const vals = s.concat(ma);
    const mn = Math.min.apply(null, vals);
    const mx = Math.max.apply(null, vals);
    const rg = (mx - mn) || 1;
    const n = series.length;
    const X = (i) => (n <= 1 ? 50 : (i / (n - 1) * 100));
    const Y = (v) => (38 - (v - mn) / rg * 34);
    let si = 0;
    const maFull = series.map((v) => (v == null ? null : ma[si++]));   // MA 回填到原索引（含 null → 断线）
    const d = lineD(snaps, series, X, Y);
    const dm = lineD(snaps, maFull, X, Y);
    const lastV = s[s.length - 1];
    const stroke = lastV > 0 ? 'var(--up)' : (lastV < 0 ? 'var(--down)' : 'var(--dim)');
    const crossZero = mn < 0 && mx > 0;
    const y0 = Y(0);
    const baseY = crossZero ? y0 : 40;
    const areaD = d ? d.split(/(?=M)/).map((seg) => {
      const segPts = seg.trim().match(/[ML]([\d.-]+),([\d.-]+)/g);
      if (!segPts || segPts.length < 2) return '';
      const x0 = segPts[0].slice(1).split(',')[0];
      const x1 = segPts[segPts.length - 1].slice(1).split(',')[0];
      return seg.trim() + ' L' + x1 + ',' + baseY.toFixed(1) + ' L' + x0 + ',' + baseY.toFixed(1) + ' Z';
    }).filter(Boolean).join(' ') : '';
    const zeroLine = crossZero
      ? '<line x1="0" y1="' + y0.toFixed(1) + '" x2="100" y2="' + y0.toFixed(1)
        + '" stroke="var(--dim)" stroke-width="0.7" stroke-dasharray="2.5 2.5" opacity="0.35"/>'
      : '';
    return '<svg class="st-cell-sp" viewBox="0 0 100 42" preserveAspectRatio="none">'
      + zeroLine
      + (areaD ? '<path d="' + areaD + '" fill="' + stroke + '" fill-opacity="0.12" stroke="none"/>' : '')
      + '<path d="' + dm + '" fill="none" stroke="' + stroke
      + '" stroke-width="0.9" stroke-dasharray="2 1.6" stroke-linecap="round" stroke-linejoin="round" opacity="0.55"/>'
      + '<path d="' + d + '" fill="none" stroke="' + stroke
      + '" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  };
  const sgn = (v, d) => (v == null ? '—' : (v > 0 ? '+' : '') + num(v, d));
  const cell = (x) => '<div class="st-cell" data-act="st-goto" data-code="' + esc(x.code)
    + '" data-ctx="sector" data-name="' + esc(x.name)
    + '" title="' + esc(x.name) + ' ｜ 涨幅 ' + sgn(x.chg, 2) + '% ｜ 权重变化 ' + sgn(x.dw, 4)
    + 'pp ｜ 活跃涨跌 ' + sgn(x.amv, 2) + '% ｜ 涨幅名次 ' + (x.rk != null ? x.rk : '—')
    + (x.rkDelta ? '（当天 ' + x.rkDelta + '）' : '') + ' ｜ 点击看工作台详情">'
    + '<div class="st-cell-h"><span class="st-cell-n">' + esc(x.name) + '</span>'
    + '<span class="st-cell-rk">#' + (x.rk != null ? x.rk : '—')
    + (x.rkDelta ? '<b class="' + (x.rkDelta > 0 ? 'up' : 'down') + '">'
      + (x.rkDelta > 0 ? '▲' + x.rkDelta : '↓' + (-x.rkDelta)) + '</b>' : '') + '</span></div>'
    + spark(x.series)
    + '<div class="st-cell-f"><span class="st-cell-v ' + clsUp(x.chg) + '">' + sgn(x.chg, 2) + '%</span>'
    + '<span class="st-cell-dw">' + sgn(x.dw, 2) + 'pp</span>'
    + '<span class="st-cell-v ' + clsUp(x.amv) + '">' + sgn(x.amv, 2) + '%</span></div></div>';
  return '<div class="st-grids"><div class="st-panel"><div class="st-col-hd">前 10% 榜 · 涨幅降序（'
    + topIn.length + '）</div><div class="st-cells">' + topIn.map(cell).join('') + '</div></div>'
    + '<div class="st-panel"><div class="st-col-hd">后 10% 榜 · 涨幅升序（' + topOut.length
    + '）</div><div class="st-cells">' + topOut.map(cell).join('') + '</div></div></div>'
    + '<div class="src">工作台样式：榜按<b>真实涨幅（流通市值' + (st.chg === 'w' ? '加权' : '等权')
    + '，剔新）</b>排序 · 前 10% 降序（最强左上）/ 后 10% 升序（最弱左上）｜ 每格=板块名 · #涨幅名次'
    + '（▲N/↓N=当天名次变化）· 涨幅当天走势（虚线=MA10）· 真实涨幅 % ｜ Δ占比 pp ｜ 活跃涨跌 % ｜ 二级 '
    + all.length + ' → 各 ' + GRID_K + ' 格</div>';
}

// ---------------------------------------------------------------- 命中 / 高亮 / 浮层

/** 旧页 5026 _stHitCode：从事件节点反查板块码（支持 SVG 气泡与右侧 HTML 榜单整行） */
export function hitCode(t) {
  if (!t || !t.closest) return null;
  const g = t.closest('.st-bub, .st-line, .st-line-lab, .st-ql');
  if (g && g.dataset.code) return g.dataset.code;
  return null;
}

/** 旧页 5064 _stApplyHl：pins ∪ hover = on，其余 dim */
export function applyHl(st) {
  const el = st.body;
  if (!el) return;
  const any = st.pins.length > 0 || !!st.hover;
  el.querySelectorAll('[data-code]').forEach((n) => {
    const k = n.getAttribute('data-code');
    const on = st.pins.indexOf(k) >= 0 || k === st.hover;
    if (n.classList.contains('st-trail')) {   // 尾迹三档：静默 0.08 / 高亮 0.45 / 暗淡 0.025
      n.style.opacity = on ? '0.45' : (any ? '0.025' : '0.08');
      return;
    }
    n.classList.toggle('dim', any && !on);
    n.classList.toggle('hi', on);
  });
  // 流动层只在高亮目标上显形
  el.querySelectorAll('.st-tf, .st-tg').forEach((n) => {
    const k = n.getAttribute('data-code');
    const on = st.pins.indexOf(k) >= 0 || k === st.hover;
    const glow = n.classList.contains('st-tg');
    n.style.opacity = on ? (glow ? '0.22' : '0.85') : '0';
    n.style.animation = on ? ('stFlow 1.8s linear ' + (glow ? '0.22s' : '0s') + ' infinite') : 'none';
  });
}

/** 旧页 5086 _stTipEl：浮层作为容器内子节点（旧页挂 body） */
function tipEl(st) {
  if (st.tip && st.tip.isConnected) return st.tip;
  const t = document.createElement('div');
  t.className = 'st-tip';
  t.hidden = true;
  st.el.appendChild(t);
  st.tip = t;
  return t;
}

export function hideTip(st) {
  if (st.tip) st.tip.hidden = true;
}

/** 旧页 5089 _stTipShow：内容与原页逐字一致；坐标改为容器坐标（见文件头 ③） */
export function showTip(st, code, clientX, clientY) {
  const snap = latestOf(st.track);
  if (!snap || !code) return;
  const b = (snap.boards || {})[code] || {};
  const w = ((st.track && st.track.weights) || {})[code];
  const f = (v, d) => (v == null ? '—' : (v > 0 ? '+' : '') + num(v, d));
  const cel = st.celestials && st.celestials.map ? st.celestials.map.get(code) : null;
  const celItem = cel && st.celestials.items ? st.celestials.items.get(code) : null;
  const celTip = cel ? formatCelestialTip(cel, celItem || {}, st.celestials.ctx) : null;
  const t = tipEl(st);
  t.innerHTML = '<b>' + esc(b.name || code) + '</b> <span style="color:var(--dim)">' + esc(code) + '</span>'
    + '<br>真实涨幅 <b class="' + clsUp(chgValOf(snap, code, st.chg)) + '" style="font-family:var(--font-mono)">'
    + f(chgValOf(snap, code, st.chg), 2) + '%</b>'
    + '<br>超额 <b class="' + clsUp(valOf(st.track, snap, code, st.cal)) + '" style="font-family:var(--font-mono)">'
    + f(valOf(st.track, snap, code, st.cal), 2) + 'pp</b>'
    + '<br>权重 ' + (w == null ? '—' : num(w, 2) + '%') + ' ｜ 活跃涨跌 <b class="'
    + clsUp(b.amv_pct) + '" style="font-family:var(--font-mono)">' + f(b.amv_pct, 2) + '%</b>'
    + (celTip ? celTip.html : '');
  t.hidden = false;
  moveTip(st, clientX, clientY);
}

/**
 * 旧页 5102 _stTipMove：光标跟随。
 * 旧页用 clientX/clientY 直接写 fixed 定位；这里换成容器内坐标，并夹在容器矩形内。
 * 传 null 时用上次记录的鼠标 client 坐标（scroll 重算走这条）。
 */
export function moveTip(st, clientX, clientY) {
  const t = tipEl(st);
  if (t.hidden) return;
  const cx = (clientX == null) ? st.mouse.x : clientX;
  const cy = (clientY == null) ? st.mouse.y : clientY;
  const cr = st.el.getBoundingClientRect();
  const pad = 12;
  let x = cx - cr.left + pad;
  let y = cy - cr.top + pad;
  const r = t.getBoundingClientRect();
  if (cx + pad + r.width > window.innerWidth - 8) x = cx - cr.left - r.width - pad;
  if (cy + pad + r.height > window.innerHeight - 8) y = cy - cr.top - r.height - pad;
  const maxX = Math.max(4, st.el.clientWidth - r.width - 4);
  const maxY = Math.max(4, st.el.clientHeight - r.height - 4);
  t.style.left = Math.max(4, Math.min(x, maxX)).toFixed(0) + 'px';
  t.style.top = Math.max(4, Math.min(y, maxY)).toFixed(0) + 'px';
}

// ---------------------------------------------------------------- 事件委托（旧页 5032 _stBindQuad）

/**
 * 旧页 `_stBindQuad` 的全部监听搬到这里，宿主从 `#panel-intraday` 换成卡片根节点。
 * 只绑一次由 mount 次数保证（见文件头 ①）；信号走 AbortController，unmount 一次全解。
 */
export function bind(st) {
  const host = st.el;
  const ac = st.ac;
  const opt = { signal: ac.signal };
  const inBody = (t) => !!(t && t.closest && t.closest('.st-body'));

  host.addEventListener('mouseover', (ev) => {
    if (!inBody(ev.target)) return;
    st.mouse = { x: ev.clientX, y: ev.clientY };
    const k = hitCode(ev.target);
    if (!k) {
      if (st.hover) { st.hover = null; applyHl(st); hideTip(st); }
      return;
    }
    if (k === st.hover) { moveTip(st, ev.clientX, ev.clientY); return; }
    st.hover = k; applyHl(st); showTip(st, k, ev.clientX, ev.clientY);
  }, opt);

  host.addEventListener('mousemove', (ev) => {
    if (!inBody(ev.target)) return;
    st.mouse = { x: ev.clientX, y: ev.clientY };
    if (st.hover) moveTip(st, ev.clientX, ev.clientY);
  }, opt);

  host.addEventListener('mouseout', (ev) => {
    if (!inBody(ev.target)) return;
    const k = hitCode(ev.target);
    if (!k) return;
    if (hitCode(ev.relatedTarget) === k) return;   // 气泡组内子元素间移动不算离开
    if (st.hover === k) { st.hover = null; applyHl(st); hideTip(st); }
  }, opt);

  host.addEventListener('mouseleave', () => {
    const t = st.tip;
    if (st.hover || (t && !t.hidden)) { st.hover = null; applyHl(st); hideTip(st); }
  }, opt);

  // 点气泡 = 钉住（可多钉、再点取消）—— 主人 2026-10-26 明确「别破坏钉住交互」，保留；
  // 点标签 / 网格格 = 跳下方研究卡 + 选中（原来是 data-open-amv 弹板块详情，主人拍「统一」）。
  host.addEventListener('click', (ev) => {
    if (!inBody(ev.target)) return;
    const go = ev.target.closest('[data-act="st-goto"]');
    if (go && go.dataset.code) {
      ev.preventDefault();
      const fn = st.hooks && st.hooks.pickBoard;
      if (typeof fn === 'function') fn(go.dataset.code);
      return;   // 不要再落到下面的钉住分支
    }
    const g = ev.target.closest('.st-bub, .st-line');
    if (!g || !g.dataset.code) return;
    const c = g.dataset.code;
    const i = st.pins.indexOf(c);
    if (i >= 0) st.pins.splice(i, 1);
    else st.pins.push(c);
    paint(st);
  }, opt);

  // 工具条（四象/网格 · 加权/等权）：旧页是内联 onclick="stSet(...)"，这里改 data-act
  host.addEventListener('click', (ev) => {
    if (!inBody(ev.target)) return;
    const t = ev.target.closest('[data-act="st-set"]');
    if (!t) return;
    stSet(st, t.dataset.k, t.dataset.v);
  }, opt);

  // 旧页 fixed 浮层不随滚动错位；改成容器内绝对定位后必须重算（见文件头 ③）
  window.addEventListener('scroll', () => {
    if (st.tip && !st.tip.hidden) moveTip(st, null, null);
  }, { passive: true, capture: true, signal: ac.signal });

  // 旧页 5041 window.blur：切走窗口时清悬停（防浮层残留）
  window.addEventListener('blur', () => {
    st.hover = null;
    hideTip(st);
    applyHl(st);
  }, { passive: true, signal: ac.signal });
}

export function unbind(st) {
  try { st.ac.abort(); } catch (e) { /* 已 abort：忽略 */ }
  st.tip = null;
  st.hover = null;
}
