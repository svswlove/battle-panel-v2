// intraday 卡 · 实时行情 KPI 样式（.it-card 作用域，零裸色）
export const QUOTES_CSS = `
.it-card .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(240px,1fr)); gap:var(--d-gap); }
.it-card .kpi { background:var(--card2); border-radius:var(--radius-md); padding:9px 11px; min-width:0; }
.it-card .kpi .k { color:var(--dim); font-size:0.75rem; }
.it-card .kpi .v { font-size:1.25rem; font-weight:bold; margin-top:2px; font-variant-numeric:tabular-nums; }
.it-card .mq-kpi { position:relative; overflow:hidden; }
.it-card .mq-kpi > *:not(.mq-spark) { position:relative; z-index:1; }
.it-card .mq-spark { position:absolute; inset:0; width:100%; height:100%; opacity:.30; pointer-events:none; }
.it-card .mq-spark-amv { fill:none; stroke:var(--accent); stroke-width:1.1; vector-effect:non-scaling-stroke; }
.it-card .mq-spark-ma { fill:none; stroke:var(--dim); stroke-width:0.9; stroke-dasharray:3 2; vector-effect:non-scaling-stroke; }
`;

export function injectQuotesCss(doc) {
  const ID = 'intraday-quotes-css';
  if (doc.getElementById(ID)) return;
  const s = doc.createElement('style');
  s.id = ID;
  s.textContent = QUOTES_CSS;
  doc.head.appendChild(s);
}
