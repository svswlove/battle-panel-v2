/** intraday 卡 · 宽基 ETF 分时监控 × 龙队穿透速览（三栏一体卡样式；100% 语义 token、零裸色、零 <11px、scaleX 合成层）。 */
import { injectCss } from './css.js';

export const DP_STRIP_CSS = `
.it-card .it-sec-dps { padding:10px 12px; }
.it-card .dps-grid { display:grid; grid-template-columns:minmax(272px,1.08fr) minmax(300px,1.24fr) minmax(244px,0.88fr); gap:12px; align-items:stretch; font-variant-numeric:tabular-nums; }
.it-card .dps-col { display:flex; flex-direction:column; justify-content:space-between; gap:6px; min-width:0; }
.it-card .dps-col-center { padding:0 12px; border-left:1px solid var(--line-soft); border-right:1px solid var(--line-soft); }
.it-card .dps-hd { display:flex; align-items:center; justify-content:space-between; gap:6px; flex-wrap:wrap; min-height:24px; }
.it-card .dps-hd-l, .it-card .dps-hd-r { display:inline-flex; align-items:center; gap:6px; flex-wrap:wrap; min-width:0; }
.it-card .dps-title { font-size:0.9375rem; font-weight:700; color:var(--fg-strong); white-space:nowrap; }
.it-card .dps-leg { display:inline-flex; align-items:center; gap:4px; font-size:0.6875rem; color:var(--dim); white-space:nowrap; }
.it-card .dps-leg i { display:inline-block; width:12px; height:4px; border-radius:2px; }
.it-card .dps-leg i.is-norm { background:color-mix(in srgb,var(--chart-1) 66%,var(--card3)); }
.it-card .dps-leg i.is-warn { background:var(--warn); }
.it-card .dps-leg i.is-up { background:var(--up); }
.it-card .dps-time { font-size:0.6875rem; color:var(--dim); font-family:var(--font-num); white-space:nowrap; }
.it-card .dps-dseg { display:inline-flex; padding:1px; gap:1px; background:var(--card2); border:1px solid var(--line); border-radius:var(--radius-sm); }
.it-card .dps-dbtn { border:0; background:transparent; color:var(--dim); font-size:0.6875rem; font-family:var(--font-num); padding:1px 7px; border-radius:var(--radius-sm); cursor:pointer; transition:background var(--fx-fast) var(--ease-out), color var(--fx-fast) var(--ease-out); }
.it-card .dps-dbtn:hover { color:var(--fg); }
.it-card .dps-dbtn[aria-pressed="true"] { background:var(--accent-bg); color:var(--accent-ink,var(--accent)); font-weight:700; }
.it-card .dps-pulse-row, .it-card .dps-axis-row, .it-card .dps-idx-grp { display:grid; grid-template-columns:56px minmax(0,1fr); align-items:center; gap:8px; }
.it-card .dps-row-lbl { font-size:0.6875rem; color:var(--dim); white-space:nowrap; }
.it-card .dps-pulse-svg { display:block; width:100%; height:15px; overflow:visible; }
.it-card .dps-pr-line { stroke:var(--line); stroke-width:1; vector-effect:non-scaling-stroke; }
.it-card .dps-pr-seg { fill:color-mix(in srgb,var(--warn) 34%,transparent); }
.it-card .dps-pr-seg.is-up { fill:color-mix(in srgb,var(--up) 36%,transparent); }
.it-card .dps-pr-node { cursor:pointer; }
.it-card .dps-pr-node :is(circle,ellipse) { fill:var(--card); stroke:var(--warn); stroke-width:1.5; vector-effect:non-scaling-stroke; transition:transform var(--fx-fast) var(--ease-out); transform-box:fill-box; transform-origin:center; }
.it-card .dps-pr-node.is-up :is(circle,ellipse) { stroke:var(--up); }
.it-card .dps-pr-node:hover :is(circle,ellipse) { transform:scale(1.25); }
.it-card .dps-axis-ticks { display:flex; align-items:center; justify-content:space-between; font-size:0.6875rem; color:var(--dim); font-family:var(--font-num); line-height:1.1; }
.it-card .dps-matrix { display:flex; flex-direction:column; gap:5px; }
.it-card .dps-idx-btn { border:0; background:transparent; padding:1px 0; text-align:left; font-size:0.75rem; font-weight:600; color:var(--fg); font-family:inherit; cursor:pointer; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; transition:color var(--fx-fast) var(--ease-out); }
.it-card .dps-idx-btn:hover { color:var(--accent-ink,var(--accent)); }
.it-card .dps-idx-btn.is-active { color:var(--accent-ink,var(--accent)); font-weight:700; }
.it-card .dps-strips { display:flex; flex-direction:column; gap:2px; min-width:0; }
.it-card .dps-strip-btn { display:block; width:100%; padding:0; border:1px solid transparent; border-radius:2px; background:transparent; cursor:pointer; line-height:0; transition:border-color var(--fx-fast) var(--ease-out), opacity var(--fx-fast) var(--ease-out); }
.it-card .dps-strip-btn:hover { border-color:color-mix(in srgb,var(--accent) 55%,var(--line)); }
.it-card .dps-strip-btn.is-selected { border-color:var(--accent); box-shadow:0 0 0 1px color-mix(in srgb,var(--accent) 42%,transparent); }
.it-card .dps-strip-svg { display:block; width:100%; height:5.5px; border-radius:1.5px; }
.it-card .dps-st-trk { fill:color-mix(in srgb,var(--card3) 76%,var(--card2)); }
.it-card .dps-st-reach { fill:var(--card3); }
.it-card .dps-st-t1 { fill:color-mix(in srgb,var(--chart-1) 26%,var(--card3)); }
.it-card .dps-st-t2 { fill:color-mix(in srgb,var(--chart-1) 50%,var(--card3)); }
.it-card .dps-st-t3 { fill:color-mix(in srgb,var(--chart-1) 76%,var(--card2)); }
.it-card .dps-st-warn { fill:var(--warn); }
.it-card .dps-st-up { fill:var(--up); }
.it-card .dps-st-mid { stroke:var(--card); stroke-width:1; opacity:0.75; vector-effect:non-scaling-stroke; }
.it-card .dps-strip-cur { stroke:var(--fg-strong); stroke-width:1.1; vector-effect:non-scaling-stroke; pointer-events:none; }

.it-card .dps-focus-name { font-size:0.875rem; font-weight:700; color:var(--fg-strong); cursor:pointer; border-bottom:1px dashed color-mix(in srgb,var(--accent) 48%,transparent); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:168px; transition:color var(--fx-fast) var(--ease-out); }
.it-card .dps-focus-name:hover { color:var(--accent-ink,var(--accent)); }
.it-card .dps-focus-ro { display:inline-flex; align-items:baseline; gap:6px; flex-wrap:wrap; font-size:0.75rem; font-family:var(--font-num); color:var(--dim); }
.it-card .dps-focus-px { font-size:0.875rem; font-weight:700; color:var(--fg-strong); }
.it-card .dps-focus-ro .is-up, .it-card .dps-kpis .is-up, .it-card .dps-tip .is-up { color:var(--up); }
.it-card .dps-focus-ro .is-dn, .it-card .dps-kpis .is-dn, .it-card .dps-tip .is-dn { color:var(--down); }
.it-card .dps-focus-amt { color:var(--accent-ink,var(--accent)); font-weight:600; font-style:normal; }
.it-card .dps-stage-wrap { position:relative; flex:1 1 auto; min-width:0; border-radius:var(--radius-md); background:color-mix(in srgb,var(--card2) 62%,var(--card)); border:1px solid var(--line-soft); padding:3px 4px 2px; cursor:crosshair; user-select:none; }
.it-card .dps-stage-svg { display:block; width:100%; height:auto; min-height:166px; max-height:200px; }
.it-card .dps-band { fill:color-mix(in srgb,var(--warn) 14%,transparent); pointer-events:none; }
.it-card .dps-band.is-up { fill:color-mix(in srgb,var(--up) 14%,transparent); }
.it-card .dps-grid-line { stroke:var(--line-soft); stroke-width:1; opacity:0.6; vector-effect:non-scaling-stroke; }
.it-card .dps-zero-line { stroke:var(--chart-1,var(--accent)); stroke-width:1; stroke-dasharray:3 3; opacity:0.62; vector-effect:non-scaling-stroke; }
.it-card .dps-mid-line { stroke:var(--line); stroke-width:1; stroke-dasharray:2 3; opacity:0.75; vector-effect:non-scaling-stroke; }
.it-card .dps-ax-lbl { fill:var(--dim); font-size:0.6875rem; font-family:var(--font-num); }
.it-card .dps-vbar { fill:color-mix(in srgb,var(--chart-1) 38%,transparent); }
.it-card .dps-vbar.is-warn { fill:var(--warn); }
.it-card .dps-vbar.is-up { fill:var(--up); }
.it-card .dps-ref-line { fill:none; stroke:var(--chart-2,var(--warn)); stroke-width:1.25; stroke-dasharray:4 3; opacity:0.55; vector-effect:non-scaling-stroke; pointer-events:none; }
.it-card .dps-main-line { fill:none; stroke:var(--fg-strong); stroke-width:1.7; stroke-linejoin:round; stroke-linecap:round; vector-effect:non-scaling-stroke; pointer-events:none; }
.it-card .dps-cross-v { stroke:var(--fg); stroke-opacity:0.68; stroke-width:1; stroke-dasharray:3 3; vector-effect:non-scaling-stroke; pointer-events:none; }
.it-card .dps-cross-dot { fill:var(--fg-strong); stroke:var(--card); stroke-width:1.3; pointer-events:none; }
.it-card .dps-tip { position:absolute; top:6px; left:10px; z-index:8; pointer-events:none; min-width:154px; padding:5px 8px; border-radius:var(--radius-sm); border:1px solid var(--line); background:var(--surface-glass); backdrop-filter:var(--pop-blur); -webkit-backdrop-filter:var(--pop-blur); box-shadow:var(--shadow-pop); font-size:0.6875rem; line-height:1.45; color:var(--fg); font-family:var(--font-num); }
.it-card .dps-tip[hidden], .it-card .dps-stage-svg [hidden], .it-card .dps-strip-svg [hidden] { display:none; }
.it-card .dps-tip-t { font-weight:700; color:var(--fg-strong); margin-bottom:2px; display:flex; justify-content:space-between; gap:8px; }
.it-card .dps-tip-r { display:flex; justify-content:space-between; gap:10px; white-space:nowrap; }
.it-card .dps-tip-r span { color:var(--dim); }
.it-card .dps-foot { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; font-size:0.75rem; color:var(--dim); font-family:var(--font-num); }
.it-card .dps-foot b { color:var(--fg-strong); font-weight:700; margin-left:3px; }
.it-card .dps-foot b.is-warn { color:var(--warn-ink,var(--warn)); }

.it-card .dps-kpis { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:6px; padding-bottom:6px; border-bottom:1px solid var(--line-soft); }
.it-card .dps-kpi { display:flex; flex-direction:column; gap:1px; min-width:0; }
.it-card .dps-kpi-k { font-size:0.6875rem; color:var(--dim); white-space:nowrap; }
.it-card .dps-kpi-v { font-size:1.125rem; font-weight:700; color:var(--fg-strong); font-family:var(--font-num); line-height:1.2; white-space:nowrap; }
.it-card .dps-kpi-s { font-size:0.6875rem; color:var(--dim); font-family:var(--font-num); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.it-card .dps-pen-box { display:flex; flex-direction:column; gap:3px; flex:1 1 auto; justify-content:space-between; min-width:0; }
.it-card .dps-pen-hd { display:flex; align-items:baseline; justify-content:space-between; gap:6px; }
.it-card .dps-pen-t { font-size:0.875rem; font-weight:700; color:var(--fg-strong); }
.it-card .dps-pen-th, .it-card .dps-pen-row { display:grid; grid-template-columns:62px 54px minmax(48px,1fr) 42px 42px; align-items:center; gap:5px; }
.it-card .dps-pen-th { font-size:0.6875rem; color:var(--dim); padding:0 4px; }
.it-card .dps-pen-th .r, .it-card .dps-pen-row .r { text-align:right; }
.it-card .dps-pen-list { display:flex; flex-direction:column; gap:1.5px; }
.it-card .dps-pen-row { padding:2px 4px; border-radius:var(--radius-sm); font-size:0.75rem; cursor:pointer; transition:background var(--fx-fast) var(--ease-out); }
.it-card .dps-pen-row:hover { background:var(--card2); }
.it-card .dps-pen-row.is-active { background:color-mix(in srgb,var(--accent-bg) 70%,var(--card2)); }
.it-card .dps-pen-nm { color:var(--fg); font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.it-card .dps-pen-val { font-family:var(--font-num); font-weight:700; color:var(--fg-strong); }
.it-card .dps-pbar { display:block; width:100%; height:4.5px; border-radius:var(--radius-pill); background:var(--card3); overflow:hidden; }
.it-card .dps-pbar-fill { display:block; width:100%; height:100%; border-radius:var(--radius-pill); background:var(--chart-2,var(--warn)); transform:scaleX(var(--pf,0)); transform-origin:left center; transition:transform var(--fx-base) var(--ease-out); }
.it-card .dps-pen-q { font-family:var(--font-num); font-size:0.6875rem; color:var(--dim); }
.it-card .dps-drill-btn { border:1px solid var(--line-soft); background:var(--card2); color:var(--dim); font-size:0.6875rem; padding:0 5px; border-radius:var(--radius-pill); cursor:pointer; white-space:nowrap; transition:color var(--fx-fast) var(--ease-out), border-color var(--fx-fast) var(--ease-out), background var(--fx-fast) var(--ease-out); }
.it-card .dps-drill-btn:hover { color:var(--accent-ink,var(--accent)); border-color:var(--accent); background:var(--accent-bg); }
.it-card .dps-empty { padding:18px 12px; border-radius:var(--radius-md); background:var(--card2); border:1px dashed var(--line); color:var(--dim); font-size:0.75rem; text-align:center; line-height:1.5; }

@media (max-width:1040px) { .it-card .dps-grid { grid-template-columns:minmax(0,1fr) minmax(0,1.12fr); } .it-card .dps-col-center { border-right:0; padding-right:0; } .it-card .dps-col-right { grid-column:1 / -1; display:grid; grid-template-columns:minmax(210px,0.75fr) minmax(0,1.25fr); gap:12px; padding-top:8px; border-top:1px solid var(--line-soft); } .it-card .dps-kpis { border-bottom:0; padding-bottom:0; align-content:center; } }
@container (max-width:1040px) { .it-card .dps-grid { grid-template-columns:minmax(0,1fr) minmax(0,1.12fr); } .it-card .dps-col-center { border-right:0; padding-right:0; } .it-card .dps-col-right { grid-column:1 / -1; display:grid; grid-template-columns:minmax(210px,0.75fr) minmax(0,1.25fr); gap:12px; padding-top:8px; border-top:1px solid var(--line-soft); } .it-card .dps-kpis { border-bottom:0; padding-bottom:0; align-content:center; } }
@media (max-width:760px) { .it-card .dps-grid, .it-card .dps-col-right { grid-template-columns:minmax(0,1fr); } .it-card .dps-col-center { border-left:0; padding:8px 0 0; border-top:1px solid var(--line-soft); } }
@container (max-width:760px) { .it-card .dps-grid, .it-card .dps-col-right { grid-template-columns:minmax(0,1fr); } .it-card .dps-col-center { border-left:0; padding:8px 0 0; border-top:1px solid var(--line-soft); } }
html[data-userfx="off"] .it-card :is(.dps-dbtn,.dps-pr-node circle,.dps-pr-node ellipse,.dps-idx-btn,.dps-strip-btn,.dps-focus-name,.dps-pen-row,.dps-pbar-fill,.dps-drill-btn) { transition:none !important; animation:none !important; }
@media (prefers-reduced-motion:reduce) { .it-card :is(.dps-dbtn,.dps-pr-node circle,.dps-pr-node ellipse,.dps-idx-btn,.dps-strip-btn,.dps-focus-name,.dps-pen-row,.dps-pbar-fill,.dps-drill-btn) { transition:none !important; animation:none !important; } }
`;

export const injectDpStripCss = (doc) => injectCss('intraday-dp-strip-css', DP_STRIP_CSS, doc);
