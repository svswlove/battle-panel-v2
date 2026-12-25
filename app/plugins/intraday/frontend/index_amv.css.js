/** intraday 卡 · 宽基指数 AMV 迁移视图样式（100% themes.css token，零裸色，全部 .it-card 作用域）。 */
import { injectCss } from './css.js';

export const INDEX_AMV_CSS = `
.it-card .iamv-split { display:grid; grid-template-columns:minmax(0,1.17fr) minmax(0,1fr); gap:12px; align-items:start; min-width:0; }
.it-card .iamv-master, .it-card .iamv-detail { min-width:0; background:var(--card); border:var(--border-w) var(--border-style) var(--border-color); border-radius:var(--radius-md); padding:10px 12px; box-shadow:var(--shadow-card),var(--card-hairline); }
.it-card .iamv-tbl-wrap { overflow-x:auto; min-width:0; }
.it-card .iamv-tbl { width:100%; border-collapse:collapse; font-size:0.74rem; font-variant-numeric:tabular-nums; }
.it-card .iamv-tbl th { padding:5px 6px; border-bottom:1px solid var(--line-soft); color:var(--dim); font-weight:600; font-size:0.7rem; white-space:nowrap; text-align:right; cursor:pointer; user-select:none; transition:color var(--fx-fast) var(--ease-standard); }
.it-card .iamv-tbl th.l { text-align:left; }
.it-card .iamv-tbl th:hover, .it-card .iamv-tbl th.on { color:var(--accent-ink,var(--accent)); }
.it-card .iamv-tbl td { padding:6px 6px; border-bottom:1px solid var(--line-soft); text-align:right; white-space:nowrap; }
.it-card .iamv-tbl td.l { text-align:left; }
.it-card .iamv-row { cursor:pointer; transition:background var(--fx-fast) var(--ease-standard); }
.it-card .iamv-row:hover td { background:color-mix(in srgb,var(--card2) 85%,transparent); }
.it-card .iamv-row.is-sel td { background:var(--accent-bg); }
.it-card .iamv-nm { font-weight:600; color:var(--fg-strong); cursor:pointer; }
.it-card .iamv-nm:hover { color:var(--accent-ink,var(--accent)); text-decoration:underline; }
.it-card .iamv-code { display:inline-block; margin-left:4px; font-size:0.64rem; color:var(--dim); font-family:var(--font-mono); }
.it-card .iamv-dk { display:inline-flex; align-items:center; justify-content:center; width:16px; height:16px; margin-right:5px; border-radius:4px; font-size:0.64rem; font-weight:700; line-height:1; }
.it-card .iamv-dk.bull { background:var(--up-bg); color:var(--up-ink,var(--up)); border:1px solid color-mix(in srgb,var(--up) 40%,transparent); }
.it-card .iamv-dk.bear { background:var(--down-bg); color:var(--down-ink,var(--down)); border:1px solid color-mix(in srgb,var(--down) 40%,transparent); }
.it-card .iamv-sp { display:block; width:74px; height:22px; margin-left:auto; }
.it-card .iamv-sp-a { fill:none; stroke:var(--accent); stroke-width:1.65; stroke-linecap:round; stroke-linejoin:round; }
.it-card .iamv-sp-a.is-bull { stroke:var(--up); }
.it-card .iamv-sp-a.is-bear { stroke:var(--down); }
.it-card .iamv-sp-m { fill:none; stroke:var(--dim); stroke-opacity:0.32; stroke-width:0.9; }
.it-card .iamv-up { color:var(--up); }
.it-card .iamv-dn { color:var(--down); }
.it-card .iamv-hd { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; margin-bottom:8px; }
.it-card .iamv-hd-l { display:flex; align-items:baseline; gap:6px; flex-wrap:wrap; min-width:0; }
.it-card .iamv-title { font-size:0.92rem; font-weight:700; color:var(--fg-strong); }
.it-card .iamv-kpis { display:flex; align-items:center; gap:8px; flex-wrap:wrap; font-size:0.72rem; color:var(--dim); margin-bottom:6px; font-variant-numeric:tabular-nums; }
.it-card .iamv-kpis b { font-family:var(--font-mono); font-weight:700; color:var(--fg-strong); }
.it-card .iamv-dp-btn { display:inline-flex; align-items:center; gap:4px; padding:2px 9px; border-radius:var(--radius-pill); border:1px solid color-mix(in srgb,var(--accent) 45%,var(--line)); background:var(--accent-bg); color:var(--accent-ink,var(--accent)); font:inherit; font-size:0.7rem; font-weight:600; cursor:pointer; white-space:nowrap; transition:background var(--fx-fast) var(--ease-standard), transform var(--fx-fast) var(--ease-press); }
.it-card .iamv-dp-btn:hover { background:color-mix(in srgb,var(--accent) 22%,transparent); }
.it-card .iamv-dp-btn:focus-visible { outline:2px solid var(--accent); outline-offset:1px; }
.it-card .iamv-dp-btn:active { transform:scale(0.96); }
.it-card .iamv-chart-box { position:relative; border-radius:var(--radius-sm); background:color-mix(in srgb,var(--card2) 68%,var(--card)); border:1px solid var(--line-soft); padding:4px 4px 2px; margin-bottom:10px; }
.it-card .iamv-svg { display:block; width:100%; height:auto; }
.it-card .iamv-grid { stroke:var(--line-soft); stroke-width:1; vector-effect:non-scaling-stroke; }
.it-card .iamv-ytx, .it-card .iamv-xtx { fill:var(--dim); font-size:9px; font-family:var(--font-mono); }
.it-card .iamv-ytx-r { fill:var(--mf-yellow,var(--warn)); }
.it-card .iamv-panel-lbl { fill:var(--dim); font-size:9px; font-weight:600; }
.it-card .iamv-bias-up { fill:var(--up); }
.it-card .iamv-bias-dn { fill:var(--down); }
.it-card .iamv-div-line { stroke:var(--line-soft); stroke-width:1; vector-effect:non-scaling-stroke; }
.it-card .iamv-band-up { fill:var(--up); fill-opacity:0.16; }
.it-card .iamv-band-dn { fill:var(--down); fill-opacity:0.16; }
.it-card .iamv-ln-amv { fill:none; stroke:var(--accent); stroke-width:1.65; vector-effect:non-scaling-stroke; stroke-linejoin:round; stroke-linecap:round; }
.it-card .iamv-ln-amv.is-bull { stroke:var(--up); }
.it-card .iamv-ln-amv.is-bear { stroke:var(--down); }
.it-card .iamv-end-dot.is-bull { fill:var(--up); }
.it-card .iamv-end-dot.is-bear { fill:var(--down); }
.it-card .iamv-ln-ma { fill:none; stroke:var(--chart-2,var(--warn)); stroke-width:1.2; stroke-dasharray:3 2; stroke-opacity:0.88; vector-effect:non-scaling-stroke; }
.it-card .iamv-cl-area { pointer-events:none; }
.it-card .iamv-ln-close { fill:none; stroke:var(--chart-1,var(--accent)); stroke-width:1.5; vector-effect:non-scaling-stroke; stroke-linejoin:round; stroke-linecap:round; }
.it-card .iamv-cross-v { stroke:var(--fg); stroke-opacity:0.55; stroke-width:1; stroke-dasharray:3 3; vector-effect:non-scaling-stroke; }
.it-card .iamv-tip { position:absolute; top:8px; left:52px; z-index:8; pointer-events:none; padding:5px 8px; border-radius:var(--radius-sm); border:1px solid var(--line); background:color-mix(in srgb,var(--card) 94%,transparent); box-shadow:var(--shadow-pop); font-size:0.68rem; line-height:1.45; color:var(--fg); font-variant-numeric:tabular-nums; white-space:nowrap; }
.it-card .iamv-tip[hidden] { display:none; }
.it-card .iamv-leg { display:flex; align-items:center; gap:10px; flex-wrap:wrap; font-size:0.66rem; color:var(--dim); padding:2px 4px 0; }
.it-card .iamv-leg i { display:inline-block; width:10px; height:2px; vertical-align:middle; margin-right:3px; background:var(--accent); }
.it-card .iamv-leg i.up { background:var(--up); }
.it-card .iamv-leg i.dn { background:var(--down); }
.it-card .iamv-leg i.ma { background:var(--chart-2,var(--warn)); opacity:0.9; }
.it-card .iamv-leg i.cl { background:var(--chart-1,var(--accent)); }
.it-card .iamv-ctb { display:flex; flex-direction:column; gap:4px; margin-bottom:8px; }
.it-card .iamv-ctb-row { display:grid; grid-template-columns:68px minmax(0,1fr) 58px; align-items:center; gap:8px; font-size:0.71rem; }
.it-card .iamv-ctb-k { color:var(--dim); white-space:nowrap; }
.it-card .iamv-ctb-bar { position:relative; height:6px; border-radius:var(--radius-pill); background:var(--line-soft); overflow:hidden; }
.it-card .iamv-ctb-bar::before { content:''; position:absolute; left:50%; top:0; bottom:0; width:1px; background:var(--line); }
.it-card .iamv-ctb-bar i { position:absolute; top:0; bottom:0; border-radius:var(--radius-pill); }
.it-card .iamv-ctb-bar i.up { background:var(--up); }
.it-card .iamv-ctb-bar i.down { background:var(--down); }
.it-card .iamv-ctb-v { text-align:right; font-family:var(--font-mono); font-variant-numeric:tabular-nums; }
.it-card .iamv-struct { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:6px; margin-bottom:8px; }
.it-card .iamv-st-cell { background:var(--card2); border:1px solid var(--line-soft); border-radius:var(--radius-sm); padding:4px 7px; font-size:0.68rem; color:var(--dim); }
.it-card .iamv-st-cell b { display:block; color:var(--fg-strong); font-family:var(--font-mono); font-size:0.78rem; font-variant-numeric:tabular-nums; }
.it-card .iamv-top-hd { font-size:0.7rem; font-weight:600; color:var(--dim); margin-bottom:4px; }
.it-card .iamv-top-list { display:flex; flex-direction:column; gap:2px; }
.it-card .iamv-top-row { display:grid; grid-template-columns:minmax(0,1fr) auto auto; align-items:center; gap:8px; padding:3px 6px; border-radius:var(--radius-sm); font-size:0.72rem; font-variant-numeric:tabular-nums; }
.it-card .iamv-top-row:hover { background:var(--card2); }
.it-card .iamv-top-nm { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--fg-strong); cursor:pointer; }
.it-card .iamv-top-nm:hover { color:var(--accent-ink,var(--accent)); text-decoration:underline; }
.it-card .iamv-empty { color:var(--dim); font-size:0.74rem; padding:14px 8px; text-align:center; }
@media (max-width:1080px) { .it-card .iamv-split { grid-template-columns:minmax(0,1fr); } }
@container (max-width:1040px) { .it-card .iamv-split { grid-template-columns:minmax(0,1fr); } }
@container (max-width:640px) { .it-card .iamv-struct { grid-template-columns:repeat(2,minmax(0,1fr)); } }
html[data-userfx="off"] .it-card .iamv-tbl th, html[data-userfx="off"] .it-card .iamv-row, html[data-userfx="off"] .it-card .iamv-dp-btn { transition:none; }
html[data-userfx="off"] .it-card .iamv-dp-btn:active { transform:none; }
@media (prefers-reduced-motion: reduce) { .it-card .iamv-tbl th, .it-card .iamv-row, .it-card .iamv-dp-btn { transition:none; } .it-card .iamv-dp-btn:active { transform:none; } }
`;

export const injectIndexAmvCss = (doc) => injectCss('intraday-index-amv-css', INDEX_AMV_CSS, doc);
