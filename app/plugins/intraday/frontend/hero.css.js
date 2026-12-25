/** intraday 卡 · 顶部 Hero Dual-Stage 样式（100% 语义 token，零裸色值）。 */
import { injectCss } from './css.js';

export const HERO_CSS = `
.it-card .it-hero { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; align-items:stretch; --pill-tone:var(--accent); }
@media (max-width:1040px) { .it-card .it-hero { grid-template-columns:minmax(0,1fr); } }
@container (max-width:1040px) { .it-card .it-hero { grid-template-columns:minmax(0,1fr); } }
.it-card .it-hero-pane { position:relative; display:flex; flex-direction:column; gap:8px; min-width:0; background:var(--card); border:var(--border-w) var(--border-style) var(--border-color); border-radius:var(--radius-lg); padding:12px 14px 10px; box-shadow:var(--shadow-card),var(--card-hairline); }
.it-card .it-hero-top, .it-card .it-hero-title-grp, .it-card .it-hero-pills, .it-card .it-hero-foot { display:flex; align-items:center; flex-wrap:wrap; }
.it-card .it-hero-top, .it-card .it-hero-foot { justify-content:space-between; gap:8px; }
.it-card .it-hero-title-grp { gap:8px; min-width:0; }
.it-card .it-hero-title { font-size:0.9375rem; font-weight:700; color:var(--fg-strong); letter-spacing:0.01em; }
.it-card .it-hero-pills { gap:6px; }
.it-card .it-hero-pill { display:inline-flex; align-items:center; gap:5px; padding:2px 9px; border-radius:var(--radius-pill); background:var(--card2); border:1px solid var(--line); color:var(--fg); font-size:0.72rem; font-family:inherit; font-variant-numeric:tabular-nums; line-height:1.45; cursor:pointer; transition:border-color var(--fx-fast) var(--ease-out), background var(--fx-fast) var(--ease-out), opacity var(--fx-fast) var(--ease-out), transform var(--fx-fast) var(--ease-press); }
.it-card .it-hero-pill:hover { border-color:color-mix(in srgb,var(--pill-tone) 65%,var(--line)); }
.it-card .it-hero-pill[aria-pressed="true"] { background:color-mix(in srgb,var(--pill-tone) 15%,var(--card2)); border-color:color-mix(in srgb,var(--pill-tone) 55%,var(--line)); }
.it-card .it-hero-pill[aria-pressed="false"] { opacity:0.55; }
.it-card .it-hero-pill.is-static { cursor:default; background:color-mix(in srgb,var(--pill-tone) 12%,var(--card2)); border-color:color-mix(in srgb,var(--pill-tone) 42%,var(--line)); }
.it-card .it-hero-amv-area { pointer-events:none; }
.it-card .it-hero-pill .it-dot, .it-card .it-hero-tip-k i { width:7px; height:7px; border-radius:50%; background:var(--pill-tone); flex:0 0 auto; display:inline-block; }
.it-card .it-hero-pill .it-tag-stale, .it-card .it-hero-pill .it-tag-err { font-size:0.64rem; padding:0 5px; border-radius:var(--radius-pill); }
.it-card .it-hero-pill .it-tag-stale { background:var(--warn-bg); color:var(--warn-ink,var(--warn)); }
.it-card .it-hero-pill .it-tag-err { background:var(--danger-bg); color:var(--danger-ink,var(--danger)); }
.it-card .it-hero-seg { display:inline-flex; padding:2px; gap:2px; background:var(--card2); border:1px solid var(--line); border-radius:var(--radius-pill); }
.it-card .it-hero-seg button { border:0; background:transparent; color:var(--dim); font-size:0.72rem; font-family:inherit; padding:2px 10px; border-radius:var(--radius-pill); cursor:pointer; transition:background var(--fx-fast) var(--ease-out), color var(--fx-fast) var(--ease-out), transform var(--fx-fast) var(--ease-press); }
.it-card .it-hero-seg button:hover { color:var(--fg); }
.it-card .it-hero-seg button[aria-pressed="true"] { background:var(--accent-bg); color:var(--accent-ink,var(--accent)); font-weight:600; }
.it-card .it-hero-pill:focus-visible, .it-card .it-hero-seg button:focus-visible { outline:2px solid var(--accent); outline-offset:1px; }
.it-card .it-hero-pill:active, .it-card .it-hero-seg button:active { transform:scale(0.97); }
.it-card .it-hero-stage { position:relative; flex:1 1 auto; min-width:0; border-radius:var(--radius-md); background:color-mix(in srgb,var(--card2) 65%,var(--card)); border:1px solid var(--line-soft); padding:4px 4px 2px; }
.it-card .it-hero-svg { display:block; width:100%; height:auto; min-height:190px; user-select:none; }
.it-card .it-hero-grid { stroke:var(--line-soft); stroke-width:1; vector-effect:non-scaling-stroke; }
.it-card .it-hero-lead-band { fill:var(--accent-bg); opacity:0.42; }
.it-card .it-hero-lunch-band { fill:var(--line-soft); opacity:0.45; }
.it-card .it-hero-band-lbl { fill:var(--dim); font-size:8.5px; opacity:0.85; }
.it-card .it-hero-zero-glow { stroke:var(--accent-bg); stroke-width:5; vector-effect:non-scaling-stroke; }
.it-card .it-hero-zero { stroke:var(--accent); stroke-opacity:0.6; stroke-width:1.1; stroke-dasharray:4 3; vector-effect:non-scaling-stroke; }
.it-card .it-hero-ytx, .it-card .it-hero-xtx { fill:var(--dim); font-size:9px; font-family:var(--font-mono); }
.it-card .it-hero-ytx-zero { fill:var(--accent-ink,var(--accent)); font-weight:600; }
.it-card .it-hero-line { fill:none; vector-effect:non-scaling-stroke; stroke-linejoin:round; stroke-linecap:round; }
.it-card .it-hero-vup, .it-card .it-hero-vdown { stroke-width:1.9; opacity:0.28; }
.it-card .it-hero-vup { stroke:var(--up); }
.it-card .it-hero-vdown { stroke:var(--down); }
.it-card .it-hero-cross-v { stroke:var(--fg); stroke-opacity:0.65; stroke-width:1; stroke-dasharray:3 3; vector-effect:non-scaling-stroke; }
.it-card .it-hero-tip { position:absolute; top:8px; left:52px; z-index:8; pointer-events:none; min-width:146px; padding:6px 9px; border-radius:var(--radius-sm); border:1px solid var(--line); background:color-mix(in srgb,var(--card) 92%,transparent); backdrop-filter:var(--pop-blur); -webkit-backdrop-filter:var(--pop-blur); box-shadow:var(--shadow-pop); font-size:0.7rem; line-height:1.45; color:var(--fg); font-variant-numeric:tabular-nums; }
.it-card .it-hero-tip[hidden] { display:none; }
.it-card .it-hero-tip-t { font-family:var(--font-mono); font-weight:700; color:var(--fg-strong); margin-bottom:3px; }
.it-card .it-hero-tip-r { display:flex; align-items:center; justify-content:space-between; gap:10px; white-space:nowrap; }
.it-card .it-hero-tip-k { display:inline-flex; align-items:center; gap:5px; color:var(--dim); }
.it-card .it-hero-foot { font-size:0.68rem; color:var(--dim); }
html[data-userfx="off"] .it-card .it-hero-pill, html[data-userfx="off"] .it-card .it-hero-seg button { transition:none; }
html[data-userfx="off"] .it-card .it-hero-pill:active, html[data-userfx="off"] .it-card .it-hero-seg button:active { transform:none; }
@media (prefers-reduced-motion: reduce) { .it-card .it-hero-pill, .it-card .it-hero-seg button { transition:none; } .it-card .it-hero-pill:active, .it-card .it-hero-seg button:active { transform:none; } }
`;

export const injectHeroCss = (doc) => injectCss('intraday-hero-css', HERO_CSS, doc);
