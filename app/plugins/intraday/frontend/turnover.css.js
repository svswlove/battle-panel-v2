/**
 * intraday 卡 · 板块轨迹左窄侧栏（两市成交额单列纵向 3 卡）+ 左右分栏样式。
 * 100% themes.css token，零裸色，全 .it-card 作用域。
 */

const STYLE_ID = 'intraday-turnover-css';

const CSS = `
.it-card .it-sector-split { display:grid; grid-template-columns:minmax(275px,315px) minmax(0,1fr); gap:12px; align-items:start; }
.it-card .it-turnover-host { display:flex; flex-direction:column; gap:6px; min-width:0; }
.it-card .to-cards { display:grid; grid-template-columns:minmax(0,1fr); gap:8px; align-items:stretch; }
.it-card .it-to-card { background:color-mix(in srgb,var(--card2) 86%,var(--card)); border:1px solid var(--line-soft);
  border-radius:var(--radius-md); padding:9px 11px; min-width:0; display:flex; flex-direction:column; justify-content:space-between; }
.it-card .it-to-card .it-to-h { color:var(--dim); font-size:0.73rem; font-weight:600; margin-bottom:4px; }
.it-card .it-to-card .src { font-size:0.67rem; line-height:1.4; color:var(--dim); margin-top:4px; }
.it-card .it-to-card .it-tbl-b { width:100%; min-width:0; max-width:none; font-size:0.74rem; }
.it-card .it-to-card .it-tbl-b th, .it-card .it-to-card .it-tbl-b td { padding:3px 4px; }
.it-card .it-to-card .it-tbl-b th:first-child, .it-card .it-to-card .it-tbl-b td:first-child { padding-right:8px; }
.it-card .it-to-card .it-tbl-b td.n, .it-card .it-to-card .it-tbl-b th.n { width:auto; }
.it-card .to-cards .to-chart { flex:1; height:auto; min-height:54px; }
.it-card .to-chart { display:block; width:100%; height:54px; background:var(--card); border-radius:var(--radius-sm); }
.it-card .to-chart .to-today { fill:none; stroke:var(--accent); stroke-width:1.6; vector-effect:non-scaling-stroke; }
.it-card .to-chart .to-prev { fill:none; stroke:var(--dim); stroke-width:1.2; stroke-dasharray:4 3; vector-effect:non-scaling-stroke; }
.it-card .to-chart .to-mid { stroke:var(--line-soft); stroke-width:1; vector-effect:non-scaling-stroke; }
.it-card .to-kv { display:flex; align-items:baseline; justify-content:space-between; gap:8px; margin-top:4px; }
.it-card .to-kv .to-lab { color:var(--dim); font-size:0.73rem; white-space:nowrap; }
.it-card .to-kv .to-val { font-weight:700; font-size:0.92rem; text-align:right; font-family:var(--font-mono); font-variant-numeric:tabular-nums; }
.it-card .to-kv .up { color:var(--up); }
.it-card .to-kv .down { color:var(--down); }
@media (max-width:1024px) {
  .it-card .it-sector-split { grid-template-columns:minmax(0,1fr); }
}
`;

export const TURNOVER_CSS = CSS;

export function injectTurnoverCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || d.getElementById(STYLE_ID)) return;
  const s = d.createElement('style');
  s.id = STYLE_ID;
  s.textContent = CSS;
  d.head.appendChild(s);
}
