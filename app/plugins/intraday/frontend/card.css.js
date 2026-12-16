// intraday 卡 · 板块轮动 / 日内演化 / 四象图样式（所有选择器自动加 .it-card 前缀）

const OLD_RULES = `
/* 通用文字与颜色 */
.src { color:var(--dim); font-size:0.6875rem; word-break:break-all; }
.muted { color:var(--dim); }
.st-k, .st-note { color:var(--dim); font-size:0.75rem; }
.stale-warn { display:inline-block; padding:1px 8px; border-radius:var(--radius-pill); font-size:0.75rem; background:var(--warn-bg); color:var(--warn-ink); border:1px solid color-mix(in srgb,var(--warn) 45%,transparent); margin-left:6px; white-space:nowrap; }
.evo-card-v.up, .st-cell-rk b.up, .st-qlist .st-ql-val.up { color:var(--up); }
.evo-card-v.down, .st-cell-rk b.down, .st-qlist .st-ql-val.down { color:var(--down); }
.evo-rank-name, .st-cell-n, .st-qlist .st-ql-name { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.evo-pane, .st-panel, .st-quad-stage, .st-qlist { min-width:0; }
.evo-card-v, .evo-rank-val, .evo-info .evo-ii b, .st-qlist .st-ql-val { font-family:var(--font-mono); font-variant-numeric:tabular-nums; }
.st-cell-rk, .st-cell-dw, .st-cell-v { font-family:var(--mono); font-variant-numeric:tabular-nums; }

/* 板块轮动工具条与折线图底 */
.st-bar { display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:8px; }
.st-grp { display:inline-flex; gap:2px; }
.st-bar button { padding:2px 10px; font-size:0.75rem; border-radius:var(--radius-sm); background:var(--card2); color:var(--dim); border:var(--border-w) var(--border-style) var(--border-color); cursor:pointer; }
.st-bar button.on { background:var(--accent); color:var(--bg); }
.st-bar .src { margin:0; }
.st-chart { display:block; width:100%; height:auto; background:var(--card2); border-radius:var(--radius-sm); }
.st-chart .st-grid { stroke:var(--line-soft); stroke-width:1; vector-effect:non-scaling-stroke; }
.st-chart .st-base { stroke:var(--dim); stroke-width:1; stroke-dasharray:4 3; vector-effect:non-scaling-stroke; }
.st-chart .st-ytx, .st-chart .st-xtx { fill:var(--dim); font-size:9px; }
.st-chart .st-lab { font-size:10px; }
.st-chart .st-line, .st-chart .st-line-lab, .st-quad .st-bub, .st-quad .st-ql { cursor:pointer; opacity:.92; transition:opacity .15s; }
.st-chart .st-line.dim, .st-chart .st-line-lab.dim, .st-quad .st-bub.dim, .st-quad .st-ql.dim { opacity:.15; }
.st-chart .st-line.hi, .st-chart .st-line-lab.hi, .st-quad .st-bub.hi, .st-quad .st-ql.hi { opacity:1; }
.st-chart .st-hit, .st-chart .st-line-lab rect, .st-quad .st-ql rect { pointer-events:all; }

/* 十字线、区间带与板块浮层 */
.st-chart .evo-cross, .st-chart .evo-line { pointer-events:none; }
.st-chart .evo-cross-bg { fill:var(--card); stroke:var(--line); stroke-width:1; vector-effect:non-scaling-stroke; opacity:.97; }
.st-chart .evo-cross-t { fill:var(--dim); font-size:9px; font-family:var(--font-mono); }
.st-chart .evo-cross-r { fill:var(--fg); font-size:9px; }
.st-chart .evo-cross-v { stroke:var(--dim); stroke-width:1; stroke-dasharray:3 3; vector-effect:non-scaling-stroke; opacity:.75; }
.st-chart .evo-cross-v.up { fill:var(--up); }
.st-chart .evo-cross-v.down { fill:var(--down); }
.st-chart .evo-cross-v:not(.up):not(.down) { fill:var(--dim); }
.st-chart .evo-range-band { fill:var(--accent); fill-opacity:.20; stroke:var(--accent); stroke-width:1; vector-effect:non-scaling-stroke; }
.st-chart .evo-range-edge, .st-tip[hidden] { display:none; }
.st-tip { position:absolute; left:0; top:0; z-index:6; pointer-events:none; background:var(--card); color:var(--fg); border:1px solid var(--line-soft); border-radius:var(--radius-sm); padding:6px 9px; font-size:0.72rem; line-height:1.55; box-shadow:var(--shadow-pop); max-width:260px; }

/* 日内演化双栏 */
.evo-split { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.35fr); gap:12px; align-items:stretch; }
.evo-pane { display:flex; flex-direction:column; position:relative; }
.evo-pane .src { margin-top:3px; }
.evo-hd { display:flex; align-items:baseline; justify-content:space-between; gap:10px; flex-wrap:wrap; margin-bottom:4px; }
.evo-h { margin:0; font-size:0.86rem; font-weight:600; }
.evo-sub { font-size:0.78rem; font-weight:400; color:var(--dim); margin-left:5px; }
.evo-ctl { display:inline-flex; align-items:center; gap:6px; flex-wrap:wrap; }
.evo-k { font-size:0.7rem; color:var(--dim); }
.evo-seg { display:inline-flex; border:var(--border-w) var(--border-style) var(--border-color); border-radius:var(--radius-sm); overflow:hidden; }
.evo-seg > button { padding:1px 8px; font-size:0.7rem; background:transparent; border:0; color:var(--dim); cursor:pointer; }
.evo-seg > button + button { border-left:var(--border-w) var(--border-style) var(--border-color); }
.evo-seg > button.on { background:var(--accent); color:var(--accent-on); }
.evo-seg > button:hover, .evo-bf:hover, .evo-idx:hover, .evo-card-x:hover { color:var(--fg); }
.evo-bf { margin-left:6px; padding:1px 7px; font-size:0.68rem; border-radius:var(--radius-sm); background:transparent; color:var(--dim); border:var(--border-w) var(--border-style) var(--border-color); cursor:pointer; }
.evo-idx { padding:1px 7px; font-size:0.7rem; border-radius:var(--radius-sm); background:transparent; color:var(--dim); border:1px solid color-mix(in srgb, var(--curve) 45%, transparent); cursor:pointer; }
.evo-idx.on { color:var(--accent-on); background:var(--curve); border-color:var(--curve); }
.evo-card { position:absolute; z-index:6; min-width:132px; padding:5px 8px 6px; background:color-mix(in srgb, var(--card) 94%, transparent); border:var(--border-w) var(--border-style) var(--border-color); border-radius:var(--radius-sm); box-shadow:var(--shadow-pop); }
.evo-card-t { font-family:var(--font-mono); font-size:0.7rem; color:var(--fg); margin-bottom:3px; }
.evo-card-r { display:flex; align-items:baseline; gap:5px; font-size:0.7rem; line-height:1.5; white-space:nowrap; }
.evo-card-k { flex:0 0 auto; }
.evo-card-l { color:var(--dim); }
.evo-card-v { margin-left:auto; }
.evo-card-x { float:right; margin-left:8px; cursor:pointer; color:var(--dim); font-size:0.8rem; line-height:1; }
.evo-cw { display:flex; gap:10px; align-items:stretch; flex:1 1 auto; }
.evo-cw .st-chart { flex:1 1 auto; min-width:0; }
.evo-pane:first-child > svg.st-chart { flex:0 0 auto; height:auto; }
.evo-rank { flex:0 0 158px; display:flex; flex-direction:column; gap:1px; overflow-y:auto; }
.evo-rank-row { display:flex; align-items:center; gap:5px; padding:1px 5px; border-radius:var(--radius-sm); cursor:pointer; font-size:0.72rem; line-height:1.6; }
.evo-rank-row:hover, .evo-rank-row.hi, .evo-rank-row.sel { background:var(--card2); }
.evo-rank-row.sel { outline:1px solid var(--accent); }
.evo-rank-sep { font-size:0.62rem; line-height:1.5; color:var(--dim); padding:2px 5px 0; letter-spacing:.04em; }
.evo-rank-sep + .evo-rank-row { padding-top:0; }
.evo-hit { pointer-events:stroke; cursor:pointer; }
.evo-rank-dot { width:7px; height:7px; border-radius:50%; flex:0 0 7px; }
.evo-rank-name { flex:1; min-width:0; }
.evo-rank-val { white-space:nowrap; }
.evo-lg { display:flex; flex-wrap:wrap; gap:2px 12px; margin-top:4px; }
.evo-info { display:flex; flex-wrap:wrap; align-items:baseline; gap:1px 11px; margin:4px 0 0; font-size:0.6875rem; color:var(--dim); line-height:1.5; }
.evo-info .evo-ii { white-space:nowrap; }
.evo-info .evo-ii i { font-style:normal; opacity:.85; margin-right:3px; }
.evo-info .evo-ii b { font-weight:600; }
.evo-lg-i { display:inline-flex; align-items:center; gap:4px; font-size:0.72rem; color:var(--dim); }
.evo-lg-d { width:8px; height:8px; border-radius:2px; flex:0 0 8px; }

/* 网格视图 */
.st-grids { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
.st-cells { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:9px; }
.st-col { display:flex; flex-direction:column; gap:4px; }
.st-col-hd { color:var(--dim); font-size:0.78rem; font-weight:600; margin-bottom:6px; }
.st-cell { position:relative; display:flex; flex-direction:column; gap:7px; cursor:pointer; background:color-mix(in srgb,var(--card2) 84%,var(--card)); border:1px solid var(--line-soft); border-radius:var(--radius-md); padding:10px 12px; box-shadow:var(--card-hairline); transition:border-color 150ms ease, background 150ms ease, box-shadow 150ms ease; }
.st-cell:hover { background:color-mix(in srgb,var(--card) 92%,var(--card2)); border-color:color-mix(in srgb,var(--accent) 48%,var(--line)); box-shadow:var(--shadow-card); }
.st-cell-h { display:flex; align-items:baseline; justify-content:space-between; gap:6px; }
.st-cell-n { font-size:0.8rem; font-weight:700; color:var(--fg-strong); }
.st-cell-rk { font-size:0.68rem; color:var(--dim); white-space:nowrap; }
.st-cell-rk b { margin-left:3px; }
.st-cell-sp { display:block; width:100%; height:44px; }
.st-cell-f { display:flex; align-items:baseline; justify-content:space-between; gap:4px; }
.st-cell-dw { font-size:0.69rem; color:var(--dim); }
.st-cell-v { font-size:0.78rem; text-align:right; }
.st-cell-f .st-cell-v:first-child { text-align:left; font-weight:600; }

/* 四象图：左 SVG 画布 + 右侧交互榜单 */
.st-quad-wrap { display:grid; grid-template-columns:minmax(0,1fr) 208px; gap:10px; align-items:stretch; }
.st-quad-stage { border-radius:var(--radius-lg); border:1px solid var(--line-soft); background:color-mix(in srgb,var(--card2) 72%,var(--card)); box-shadow:var(--card-hairline); padding:6px 6px 4px; display:flex; align-items:center; }
.st-quad { display:block; width:100%; height:auto; border-radius:var(--radius-md); }
.st-quad .st-grid { stroke:var(--line-soft); stroke-width:1; opacity:.35; vector-effect:non-scaling-stroke; }
.st-quad .st-base { stroke:var(--dim); stroke-width:1.1; stroke-dasharray:4 3; opacity:.75; vector-effect:non-scaling-stroke; }
.st-quad .st-ytx, .st-quad .st-xtx { fill:var(--dim); font-size:9.5px; font-family:var(--font-mono); }
.st-quad .st-axis-u { fill:var(--dim); font-size:9px; font-weight:600; opacity:.85; }
.st-quad .st-qbadge rect { stroke-width:0.9; }
.st-quad .st-qbadge text { font-size:9.5px; font-weight:700; pointer-events:none; }
.st-quad .st-qb-up rect { fill:var(--up-bg); stroke:color-mix(in srgb,var(--up) 38%,transparent); }
.st-quad .st-qb-up text { fill:var(--up-ink,var(--up)); }
.st-quad .st-qb-acc rect { fill:var(--accent-bg); stroke:color-mix(in srgb,var(--accent) 38%,transparent); }
.st-quad .st-qb-acc text { fill:var(--accent-ink,var(--accent)); }
.st-quad .st-qb-dn rect { fill:var(--down-bg); stroke:color-mix(in srgb,var(--down) 38%,transparent); }
.st-quad .st-qb-dn text { fill:var(--down-ink,var(--down)); }
.st-quad .st-qb-warn rect { fill:var(--warn-bg); stroke:color-mix(in srgb,var(--warn) 38%,transparent); }
.st-quad .st-qb-warn text { fill:var(--warn-ink,var(--warn)); }
.st-quad .st-bub { cursor:pointer; }
.st-quad .st-bub-halo { pointer-events:none; transition:fill-opacity 150ms ease; }
.st-quad .st-bub-core { transition:stroke-width 150ms ease, fill-opacity 150ms ease; }
.st-quad .st-bub-hi { fill:var(--accent-on); fill-opacity:.32; pointer-events:none; }
.st-quad .st-bub:not(.pvq-cel):hover .st-bub-core, .st-quad .st-bub:not(.pvq-cel).hi .st-bub-core { stroke-width:2.2; fill-opacity:.86; }
.st-quad .st-bub:not(.pvq-cel):hover .st-bub-halo, .st-quad .st-bub:not(.pvq-cel).hi .st-bub-halo { fill-opacity:.26; }
.st-quad .st-blab, .st-quad .st-blab-h { font-size:10px; dominant-baseline:middle; pointer-events:none; }
.st-quad .st-blab-h { fill:var(--card2); stroke:var(--card2); stroke-width:2.6; stroke-linejoin:round; }
.st-quad .st-lead { stroke:var(--dim); stroke-width:0.9; opacity:.55; pointer-events:none; }
.st-quad .st-tg, .st-quad .st-tf { fill:none; stroke-linecap:round; opacity:0; pointer-events:none; }
.st-quad .st-tg { stroke-width:5; stroke-dasharray:14 86; }
.st-quad .st-tf { stroke-width:2; stroke-dasharray:6 94; }
.st-qlist { display:flex; flex-direction:column; gap:2px; padding:8px; border-radius:var(--radius-lg); border:1px solid var(--line-soft); background:color-mix(in srgb,var(--card2) 78%,var(--card)); box-shadow:var(--card-hairline); }
.st-qlist-hd { font-size:0.68rem; font-weight:700; color:var(--up-ink,var(--up)); padding:2px 6px 3px; letter-spacing:.03em; }
.st-qlist-hd-dn { color:var(--down-ink,var(--down)); margin-top:5px; padding-top:6px; border-top:1px solid var(--line-soft); }
.st-qlist-grp { display:flex; flex-direction:column; gap:1px; }
.st-qlist .st-ql { display:flex; align-items:center; gap:5px; padding:3px 6px; border-radius:var(--radius-sm); cursor:pointer; font-size:0.72rem; line-height:1.35; color:var(--fg); transition:background 140ms ease, opacity 140ms ease; }
.st-qlist .st-ql:hover, .st-qlist .st-ql.hi { background:color-mix(in srgb,var(--card) 92%,var(--accent-bg)); }
.st-qlist .st-ql.dim { opacity:.26; }
.st-qlist .st-ql.pin { background:color-mix(in srgb,var(--accent-bg) 72%,transparent); font-weight:700; }
.st-qlist .st-ql-dot { width:6px; height:6px; border-radius:50%; flex:0 0 6px; }
.st-qlist .st-ql-name { flex:1 1 auto; min-width:0; }
.st-qlist .st-ql-bar { width:26px; height:4px; border-radius:var(--radius-pill); background:var(--line-soft); overflow:hidden; flex:0 0 26px; }
.st-qlist .st-ql-bar i { display:block; height:100%; border-radius:var(--radius-pill); opacity:.8; }
.st-qlist .st-ql-val { font-size:0.7rem; text-align:right; min-width:42px; flex:0 0 auto; }
.st-quad-cel-leg { margin-top:6px; display:flex; align-items:center; flex-wrap:wrap; }
.st-quad-leg { margin-top:6px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; cursor:help; }
@media (max-width:860px) { .it-card .st-quad-wrap { grid-template-columns:minmax(0,1fr); } }
@keyframes stFlow { from { stroke-dashoffset:100; } to { stroke-dashoffset:0; } }
@keyframes rs-pulse { 0%,100% { opacity:.25; transform:scale(.75); } 50% { opacity:1; transform:scale(1); } }
@media (prefers-reduced-motion: reduce) { .st-quad .st-tf, .st-quad .st-tg { display:none; } }
`;

function scope(root) {
  return root.split('\n').map((line) => {
    const t = line.trim();
    if (!t || /^(?:\/\*|\*|@|\})/.test(t)) return line;
    const brace = t.indexOf('{');
    if (brace < 0) return line;
    const head = t.slice(0, brace).trim();
    if (!head || head.startsWith('--')) return line;
    return '  ' + head.split(',').map((s) => (s.trim() ? '.it-card ' + s.trim() : '')).join(', ') + ' ' + t.slice(brace);
  }).join('\n');
}

export const CARD_CSS = `
.it-card { position:relative; --mono: var(--font-mono); --curve: var(--accent); }
${scope(OLD_RULES)}
`;

export function injectCardCss(doc) {
  const ID = 'intraday-legacy-css';
  if (doc.getElementById(ID)) return;
  const s = doc.createElement('style');
  s.id = ID; s.textContent = CARD_CSS;
  doc.head.appendChild(s);
}
