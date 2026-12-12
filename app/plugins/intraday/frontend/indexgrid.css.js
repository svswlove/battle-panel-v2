/**
 * intraday 卡 · 指数同屏对比（分时网格）样式
 *
 * 策略同 quotes.css.js / audit.css.js：所有选择器加 `.it-card` 前缀，只作用于本卡，
 * 颜色零裸 hex：涨跌 --up/--down、文字 --fg/--fg-strong/--dim、线 --line、
 * 底 --card2、强调 --accent/--accent-bg/--accent-ink、提示 --warn。
 *
 * 几何约束（与 indexgrid.js 的常量必须一致，改一处要同时改两处）：
 *   纵轴槽宽 40px  ←→ indexgrid.js::GUTTER_L
 *   分时区 112px / 分钟额区 40px / 一列放宽到 180px+40px
 *   时间轴左内边距 40px：与纵轴槽对齐，09:30 压在第一个槽位上
 */

const CSS = `
.it-card .ig-host { margin-top:4px; }
/* 标题栏右侧的工具条（主人 2026-12-05：从图格下面搬到标题行） */
.it-card .ig-toolhost { margin-left:auto; }
.it-card .ig-toolhost .ig-tool { margin-bottom:0; }
.it-card .ig-toolhost .ig-btn { padding:0 7px; }
.it-card .ig-tool { display:flex; align-items:center; gap:6px; flex-wrap:wrap;
  margin-bottom:6px; font-size:0.72rem; color:var(--dim); }
.it-card .ig-tool > span { line-height:1.6; }
.it-card .ig-sep { width:1px; height:14px; background:var(--line); margin:0 2px; }
.it-card .ig-btn { background:transparent; border:1px solid var(--line); color:var(--dim);
  border-radius:6px; padding:1px 8px; font:inherit; line-height:1.5; cursor:pointer; }
.it-card .ig-btn:hover { color:var(--fg); border-color:var(--accent); }
.it-card .ig-btn[aria-pressed="true"] { background:var(--accent-bg); border-color:var(--accent);
  color:var(--accent-ink); }
.it-card .ig-off { display:none !important; }

/* ---- 网格：列数由 data-cols 定，默认 3×3 玻璃卡片网格，窄屏降到 2 列 ---- */
.it-card .ig-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; }
.it-card .ig-grid[data-cols="1"] { grid-template-columns:minmax(0,1fr); }
.it-card .ig-grid[data-cols="2"] { grid-template-columns:repeat(2,minmax(0,1fr)); }
.it-card .ig-grid[data-cols="3"] { grid-template-columns:repeat(3,minmax(0,1fr)); }
.it-card .ig-grid[data-cols="4"] { grid-template-columns:repeat(4,minmax(0,1fr)); }
@media (max-width:760px) {
  .it-card .ig-grid[data-cols="3"], .it-card .ig-grid[data-cols="4"] {
    grid-template-columns:repeat(2,minmax(0,1fr)); }
}

/* ---- 单格（玻璃卡片质感 + shell_fx.js 兼容） ---- */
.it-card .ig-cell { background:var(--card); border:var(--border-w) var(--border-style) var(--border-color); border-radius:var(--radius-md);
  padding:8px 10px 4px; min-width:0; box-shadow:var(--shadow-card),var(--card-hairline); transition:border-color 160ms ease, box-shadow 160ms ease; }
.it-card .ig-cell:hover { border-color:color-mix(in srgb,var(--accent) 44%,var(--line)); }
.it-card .ig-cell.ig-on { border-color:color-mix(in srgb,var(--accent) 52%,var(--line)); }
.it-card .ig-hd { display:flex; align-items:baseline; justify-content:space-between; gap:8px;
  min-width:0; font-size:0.72rem; margin-bottom:2px; }
.it-card .ig-name { color:var(--fg); font-weight:600; white-space:nowrap; cursor:pointer; }
.it-card .ig-name:hover { color:var(--accent-ink); }
.it-card .ig-ro { display:flex; align-items:baseline; gap:6px; min-width:0; overflow:hidden;
  white-space:nowrap; font-variant-numeric:tabular-nums; font-size:0.68rem; color:var(--dim); }
.it-card .ig-ro b { color:var(--fg-strong); font-size:0.8rem; font-weight:600; }
.it-card .ig-ro i { font-style:normal; }
.it-card .ig-pct.it-up { color:var(--up); }
.it-card .ig-pct.it-down { color:var(--down); }
.it-card .ig-rat { color:var(--dim); }

/* ---- 绘图区：左纵轴槽 + 主区（分时 112 + 分钟额 40） ---- */
.it-card .ig-plot { display:flex; align-items:flex-start; gap:2px; }
.it-card .ig-yax { position:relative; flex:0 0 40px; width:40px; height:112px;
  font-size:0.62rem; line-height:1; color:var(--dim); font-variant-numeric:tabular-nums; }
.it-card .ig-yax span { position:absolute; left:0; white-space:nowrap; }
.it-card .ig-yax span:nth-child(1) { top:0; }
.it-card .ig-yax span:nth-child(2) { top:50%; transform:translateY(-50%); }
.it-card .ig-yax span:nth-child(3) { bottom:0; }
.it-card .ig-main { position:relative; flex:1 1 auto; min-width:0; }
.it-card .ig-price { display:block; width:100%; height:112px; }
.it-card .ig-vol { display:block; width:100%; height:40px; }

/* 昨收零轴（虚线，与中线重合） */
.it-card .ig-zero { stroke:var(--line); stroke-width:1; stroke-dasharray:3 3;
  vector-effect:non-scaling-stroke; }
/* 成交对比铺底（今日累计额 − 昨同刻累计额，中线为零轴；正=放量红、负=缩量绿，只到半透明）
   2026-12-05 主人：零轴到价格线的面积层不要了，只留成交对比铺底 */
.it-card .ig-diff-up { fill:var(--up); opacity:0.17; stroke:none; }
.it-card .ig-diff-down { fill:var(--down); opacity:0.17; stroke:none; }
/* 分时线：零轴上方红、下方绿（2026-12-05 主人）——两条 path 在零轴交点处接上 */
.it-card .ig-line-up, .it-card .ig-line-down { fill:none; stroke-width:1.5;
  vector-effect:non-scaling-stroke; stroke-linejoin:round; stroke-linecap:round; }
.it-card .ig-line-up { stroke:var(--up); }
.it-card .ig-line-down { stroke:var(--down); }
/* 均价线（2026-12-07 主人：分时网格也要均价线）：单色黄线，垫在分时线下面 */
.it-card .ig-avg { fill:none; stroke:var(--warn); stroke-width:1.25; opacity:0.95;
  vector-effect:non-scaling-stroke; stroke-linejoin:round; stroke-linecap:round; }
.it-card .ig-vup { stroke:var(--up); stroke-width:2.2; opacity:0.78; }
.it-card .ig-vdown { stroke:var(--down); stroke-width:2.2; opacity:0.78; }

/* 游标：9 格同一条竖线（left 百分比，随格子缩放），默认隐藏 */
.it-card .ig-cur { position:absolute; top:0; bottom:0; left:0; width:1px;
  background:var(--accent); opacity:0.72; pointer-events:none; display:none; }
.it-card .ig-cell.ig-on .ig-cur { display:block; }

/* 时间轴：与纵轴槽同宽左边距，五个刻度均匀摆开 */
.it-card .ig-time { display:flex; justify-content:space-between; padding:2px 0 0 42px;
  font-size:0.62rem; line-height:1.2; color:var(--dim); }

/* 拖拽排序（2026-12-05 主人：卡片要能拖动排序） */
.it-card .ig-cell.ig-dragging { opacity:0.4; }
.it-card .ig-cell.ig-drop { outline:1px dashed var(--accent); outline-offset:-2px; }

/* 一列：把图拉高，宽高比不至于压成一条线 */
.it-card .ig-grid[data-cols="1"] .ig-price { height:180px; }
.it-card .ig-grid[data-cols="1"] .ig-yax { height:180px; }

/* ---- K 线模式蜡烛 + 黄白线 ---- */
.it-card .ig-kcell { cursor:pointer; }
.it-card .ig-kdate { color:var(--dim); font-size:0.64rem; }
.it-card .ig-kw-up { stroke:var(--up); stroke-width:1.1; vector-effect:non-scaling-stroke; }
.it-card .ig-kw-dn { stroke:var(--down); stroke-width:1.1; vector-effect:non-scaling-stroke; }
.it-card .ig-kb-up { fill:var(--up); stroke:none; }
.it-card .ig-kb-dn { fill:var(--down); stroke:none; }
.it-card .ig-k-yellow { fill:none; stroke:var(--mf-yellow,var(--warn)); stroke-width:1.25; vector-effect:non-scaling-stroke; stroke-linejoin:round; }
.it-card .ig-k-white { fill:none; stroke:var(--fg-strong); stroke-width:1.15; opacity:0.86; vector-effect:non-scaling-stroke; stroke-linejoin:round; }

.it-card .ig-note { margin-top:4px; font-size:0.7rem; color:var(--warn); }
`;

export const INDEXGRID_CSS = CSS;

export function injectIndexGridCss(doc) {
  const ID = 'intraday-indexgrid-css';
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || d.getElementById(ID)) return;
  const s = d.createElement('style');
  s.id = ID;
  s.textContent = CSS;
  d.head.appendChild(s);
}
