/** intraday 卡 · 指数同屏对比（分时网格）样式；零裸色值，全部 .it-card 作用域。 */
import { injectCss } from './css.js';

const CSS = `
.it-card .ig-host { margin-top:4px; }
.it-card .ig-toolhost { margin-left:auto; }
.it-card .ig-toolhost .ig-tool { margin-bottom:0; }
.it-card .ig-toolhost .ig-btn { padding:0 7px; }
.it-card .ig-tool { display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-bottom:6px; font-size:0.72rem; color:var(--dim); }
.it-card .ig-tool > span { line-height:1.6; }
.it-card .ig-sep { width:1px; height:14px; background:var(--line); margin:0 2px; }
.it-card .ig-btn { background:transparent; border:1px solid var(--line); color:var(--dim); border-radius:var(--radius-sm); padding:1px 8px; font:inherit; line-height:1.5; cursor:pointer; transition:color var(--fx-fast) var(--ease-out), border-color var(--fx-fast) var(--ease-out), background var(--fx-fast) var(--ease-out); }
.it-card .ig-btn:hover { color:var(--fg); border-color:var(--accent); }
.it-card .ig-btn[aria-pressed="true"] { background:var(--accent-bg); border-color:var(--accent); color:var(--accent-ink); }
.it-card .ig-off { display:none !important; }
.it-card .ig-grid, .it-card .ig-grid[data-cols="3"] { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; }
.it-card .ig-grid[data-cols="1"] { grid-template-columns:minmax(0,1fr); }
.it-card .ig-grid[data-cols="2"] { grid-template-columns:repeat(2,minmax(0,1fr)); }
.it-card .ig-grid[data-cols="4"] { grid-template-columns:repeat(4,minmax(0,1fr)); }
@media (max-width:760px) { .it-card .ig-grid[data-cols="3"], .it-card .ig-grid[data-cols="4"] { grid-template-columns:repeat(2,minmax(0,1fr)); } }
@container (max-width:920px) { .it-card .ig-grid[data-cols="4"] { grid-template-columns:repeat(2,minmax(0,1fr)); } }
@container (max-width:760px) { .it-card .ig-grid[data-cols="3"], .it-card .ig-grid[data-cols="4"] { grid-template-columns:repeat(2,minmax(0,1fr)); } }
.it-card .ig-cell { background:var(--card); border:var(--border-w) var(--border-style) var(--border-color); border-radius:var(--radius-md); padding:8px 10px 4px; min-width:0; box-shadow:var(--shadow-card),var(--card-hairline); transition:border-color var(--fx-fast) var(--ease-out), box-shadow var(--fx-fast) var(--ease-out); }
.it-card .ig-cell:hover { border-color:color-mix(in srgb,var(--accent) 44%,var(--line)); }
.it-card .ig-cell.ig-on { border-color:color-mix(in srgb,var(--accent) 52%,var(--line)); }
.it-card .ig-cell.ig-dragging { opacity:0.4; }
.it-card .ig-cell.ig-drop { outline:1px dashed var(--accent); outline-offset:-2px; }
.it-card .ig-hd { display:flex; align-items:baseline; justify-content:space-between; gap:8px; min-width:0; font-size:0.72rem; margin-bottom:2px; }
.it-card .ig-name { color:var(--fg); font-weight:600; white-space:nowrap; cursor:pointer; }
.it-card .ig-name:hover { color:var(--accent-ink); }
.it-card .ig-ro { display:flex; align-items:baseline; gap:6px; min-width:0; overflow:hidden; white-space:nowrap; font-variant-numeric:tabular-nums; font-size:0.68rem; color:var(--dim); }
.it-card .ig-ro b { color:var(--fg-strong); font-size:0.8rem; font-weight:600; }
.it-card .ig-ro i { font-style:normal; }
.it-card .ig-pct.it-up { color:var(--up); }
.it-card .ig-pct.it-down { color:var(--down); }
.it-card .ig-rat { color:var(--dim); }
.it-card .ig-plot { display:flex; align-items:flex-start; gap:2px; }
.it-card .ig-yax { position:relative; flex:0 0 40px; width:40px; height:112px; font-size:0.62rem; line-height:1; color:var(--dim); font-variant-numeric:tabular-nums; }
.it-card .ig-yax span { position:absolute; left:0; white-space:nowrap; }
.it-card .ig-yax span:nth-child(1) { top:0; }
.it-card .ig-yax span:nth-child(2) { top:50%; transform:translateY(-50%); }
.it-card .ig-yax span:nth-child(3) { bottom:0; }
.it-card .ig-main { position:relative; flex:1 1 auto; min-width:0; }
.it-card .ig-price, .it-card .ig-vol { display:block; width:100%; }
.it-card .ig-price { height:112px; }
.it-card .ig-vol { height:40px; }
.it-card .ig-grid[data-cols="1"] .ig-price, .it-card .ig-grid[data-cols="1"] .ig-yax { height:180px; }
.it-card .ig-zero { stroke:var(--line); stroke-width:1; stroke-dasharray:3 3; vector-effect:non-scaling-stroke; }
.it-card .ig-diff-up, .it-card .ig-diff-down { opacity:0.17; stroke:none; }
.it-card .ig-diff-up, .it-card .ig-kb-up { fill:var(--up); }
.it-card .ig-diff-down, .it-card .ig-kb-dn { fill:var(--down); }
.it-card .ig-line-up, .it-card .ig-line-down, .it-card .ig-avg { fill:none; vector-effect:non-scaling-stroke; stroke-linejoin:round; stroke-linecap:round; }
.it-card .ig-line-up, .it-card .ig-line-down { stroke-width:1.5; }
.it-card .ig-line-up, .it-card .ig-vup, .it-card .ig-kw-up { stroke:var(--up); }
.it-card .ig-line-down, .it-card .ig-vdown, .it-card .ig-kw-dn { stroke:var(--down); }
.it-card .ig-avg { stroke:var(--warn); stroke-width:1.25; opacity:0.95; }
.it-card .ig-amv-line { fill:none; stroke:var(--chart-1,var(--accent)); stroke-width:1.35; stroke-dasharray:4 2.5; stroke-linejoin:round; stroke-linecap:round; vector-effect:non-scaling-stroke; }
.it-card .ig-amv-dot { fill:var(--chart-1,var(--accent)); stroke:var(--card); stroke-width:1; }
.it-card .ig-amv-tag { font-size:0.64rem; color:var(--chart-1,var(--accent-ink)); font-variant-numeric:tabular-nums; }
.it-card .ig-vup, .it-card .ig-vdown { stroke-width:2.2; opacity:0.78; }
.it-card .ig-cur { position:absolute; top:0; bottom:0; left:0; width:1px; background:var(--accent); opacity:0.72; pointer-events:none; display:none; }
.it-card .ig-cell.ig-on .ig-cur { display:block; }
.it-card .ig-time { display:flex; justify-content:space-between; padding:2px 0 0 42px; font-size:0.62rem; line-height:1.2; color:var(--dim); }
.it-card .ig-kcell { cursor:pointer; }
.it-card .ig-kdate { color:var(--dim); font-size:0.64rem; }
.it-card .ig-kw-up, .it-card .ig-kw-dn { stroke-width:1.1; vector-effect:non-scaling-stroke; }
.it-card .ig-kb-up, .it-card .ig-kb-dn { stroke:none; }
.it-card .ig-k-yellow, .it-card .ig-k-white { fill:none; vector-effect:non-scaling-stroke; stroke-linejoin:round; }
.it-card .ig-k-yellow { stroke:var(--mf-yellow,var(--warn)); stroke-width:1.25; }
.it-card .ig-k-white { stroke:var(--fg-strong); stroke-width:1.15; opacity:0.86; }
.it-card .ig-cols-grp, .it-card .ig-amv-bar, .it-card .ig-amv-periods { display:inline-flex; align-items:center; gap:5px; flex-wrap:wrap; }
.it-card .ig-amv-host { min-width:0; }
.it-card .ig-amv-regime { display:inline-flex; align-items:center; padding:1px 8px; border-radius:var(--radius-pill); font-size:0.68rem; font-weight:600; background:var(--card2); color:var(--dim); border:1px solid var(--line-soft); white-space:nowrap; transition:background var(--fx-fast) var(--ease-standard), color var(--fx-fast) var(--ease-standard); }
.it-card .ig-amv-regime.is-bull { background:var(--up-bg); color:var(--up-ink,var(--up)); border-color:color-mix(in srgb,var(--up) 40%,transparent); }
.it-card .ig-amv-regime.is-bear { background:var(--down-bg); color:var(--down-ink,var(--down)); border-color:color-mix(in srgb,var(--down) 40%,transparent); }
.it-card .ig-amv-regime.is-trans { background:var(--warn-bg); color:var(--warn-ink,var(--warn)); border-color:color-mix(in srgb,var(--warn) 40%,transparent); }
.it-card .ig-note { margin-top:4px; font-size:0.7rem; color:var(--warn); }
@media (prefers-reduced-motion: reduce) { .it-card .ig-btn, .it-card .ig-cell, .it-card .ig-amv-regime { transition:none; } }
`;

export const INDEXGRID_CSS = CSS;
export const injectIndexGridCss = (doc) => injectCss('intraday-indexgrid-css', CSS, doc);
