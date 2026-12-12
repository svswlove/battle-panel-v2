/**
 * intraday 卡 · 日内演化增强样式（KPI 胶囊条 + 强弱广度比例条 + 双向横向贡献柱状图 Diverging Bar）。
 * 100% themes.css token，零裸 hex/rgba，全规则 .it-card 作用域。
 */

const STYLE_ID = 'intraday-evo-css';

const CSS = `
/* ---- 日内演化：左右等高双栏玻璃子卡 + 柔和网格 ---- */
.it-card .evo-split { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.35fr); gap:12px; align-items:stretch; }
.it-card .evo-pane { min-width:0; display:flex; flex-direction:column; position:relative;
  background:color-mix(in srgb, var(--card2) 86%, var(--card));
  border:1px solid var(--line-soft); border-radius:var(--radius-md); padding:12px 14px; }
.it-card .evo-pane .st-chart { background:color-mix(in srgb, var(--card) 58%, transparent); border-radius:var(--radius-sm); }
.it-card .evo-pane .st-chart .st-grid { opacity:0.45; }
.it-card .evo-pane .st-chart .evo-area { pointer-events:none; }
.it-card .evo-pane .st-chart .evo-last-halo, .it-card .evo-pane .st-chart .evo-last-dot { pointer-events:none; }
.it-card .evo-hd { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; margin-bottom:8px; }
.it-card .evo-meta { margin-left:7px; font-size:0.68rem; font-weight:400; color:var(--dim);
  font-family:var(--font-mono); font-variant-numeric:tabular-nums; cursor:help; }
.it-card .evo-bf { margin-left:2px; padding:2px 7px; font-size:0.68rem; line-height:1.4;
  border-radius:var(--radius-sm); background:transparent; color:var(--dim);
  border:1px solid var(--line-soft); cursor:pointer; white-space:nowrap;
  transition:color 140ms ease, border-color 140ms ease, background 140ms ease; }
.it-card .evo-bf:hover { color:var(--fg); border-color:var(--line); background:var(--card); }
.it-card .evo-lg[hidden] { display:none; }

.it-card .evo-info { display:flex; flex-direction:column; gap:6px; margin:8px 0 0; padding:7px 9px;
  border-radius:var(--radius-md); background:var(--card); border:1px solid var(--line-soft); }
.it-card .evo-kpi-row { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }
.it-card .evo-kpi-pill { display:inline-flex; align-items:baseline; gap:5px; padding:2px 8px;
  border-radius:var(--radius-pill); background:var(--card2); border:1px solid var(--line-soft);
  font-size:0.7rem; color:var(--dim); white-space:nowrap; }
.it-card .evo-kpi-pill i { font-style:normal; }
.it-card .evo-kpi-pill b { font-family:var(--font-mono); font-variant-numeric:tabular-nums; font-weight:700; color:var(--fg-strong); }
.it-card .evo-kpi-pill b.up { color:var(--up); }
.it-card .evo-kpi-pill b.down { color:var(--down); }
.it-card .evo-breadth { display:flex; align-items:center; gap:8px; font-size:0.68rem; color:var(--dim); }
.it-card .evo-breadth-lbl { white-space:nowrap; font-family:var(--font-mono); font-variant-numeric:tabular-nums; }
.it-card .evo-breadth-lbl b.up { color:var(--up); }
.it-card .evo-breadth-lbl b.down { color:var(--down); }
.it-card .evo-breadth-bar { flex:1 1 auto; display:flex; height:6px; border-radius:var(--radius-pill);
  overflow:hidden; background:var(--line-soft); min-width:60px; }
.it-card .evo-breadth-up { background:var(--up); height:100%; transition:width 180ms ease; }
.it-card .evo-breadth-dn { background:var(--down); height:100%; transition:width 180ms ease; }

/* ---- 右侧：双向横向贡献柱状图排名条（Diverging Bar），随父容器完整撑满 ---- */
.it-card .evo-cw { flex:1 1 auto; display:flex; gap:10px; align-items:stretch; max-height:none; min-height:0; }
.it-card .evo-cw .st-chart { flex:1 1 auto; min-width:0; height:100%; }
.it-card .evo-rank { flex:0 0 222px; display:flex; flex-direction:column; justify-content:space-between; gap:3px;
  max-height:none; overflow-y:auto; padding-right:2px; }
.it-card .evo-rank-row { display:grid; grid-template-columns:7px minmax(52px,1fr) 64px 48px; align-items:center;
  gap:5px; padding:4px 6px; border-radius:var(--radius-sm); cursor:pointer; font-size:0.71rem; line-height:1.45;
  transition:background 140ms ease, opacity 140ms ease; }
.it-card .evo-rank-row:hover, .it-card .evo-rank-row.hi { background:var(--card); }
.it-card .evo-rank-row.sel { background:var(--accent-bg); outline:1px solid var(--accent); }
.it-card .evo-bar-track { position:relative; height:6px; border-radius:var(--radius-pill); background:var(--line-soft); overflow:hidden; }
.it-card .evo-bar-track::before { content:''; position:absolute; left:50%; top:0; bottom:0; width:1px; background:var(--line); }
.it-card .evo-bar-fill { position:absolute; top:0; bottom:0; border-radius:var(--radius-pill); transition:left 140ms ease, width 140ms ease; }
.it-card .evo-bar-fill.up { background:var(--up); }
.it-card .evo-bar-fill.down { background:var(--down); }
.it-card .evo-rank-val { text-align:right; font-family:var(--font-mono); font-variant-numeric:tabular-nums; font-size:0.68rem; }
@media (max-width:960px) {
  .it-card .evo-split { grid-template-columns:minmax(0,1fr); }
  .it-card .evo-cw { flex-direction:column; max-height:none; }
  .it-card .evo-rank { flex:0 0 auto; max-height:none; }
}
`;

export const EVO_CSS = CSS;

export function injectEvoCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || d.getElementById(STYLE_ID)) return;
  const s = d.createElement('style');
  s.id = STYLE_ID;
  s.textContent = CSS;
  d.head.appendChild(s);
}
