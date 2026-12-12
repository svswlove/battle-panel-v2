// ---------------------------------------------------------------------------
// 面板皮肤与版面增强（注入估值产物 iframe 内文档，从 frontend.js 拆出）
// 铁律：本文件零裸色硬编码（零 hex / rgb / rgba / hsl），全部视觉均依赖面板 themes.css
//       实时注入 iframe 根节点的语义 token；import 期零 DOM 副作用。
// ---------------------------------------------------------------------------
const SKIN_ID = 'valuation-panel-skin';
const EMBED_CLASS = 'panel-embed';
const SYNC_ATTRS = ['data-theme', 'data-theme-base', 'data-fs', 'data-density', 'data-userfx'];

// 产物 token ← 面板 themes.css / shell.css 语义 token（红涨绿跌方向锁定）
export const TOKEN_MAP = [
  ['--bg', '--bg'], ['--panel', '--card'], ['--panel2', '--card2'], ['--card', '--card'],
  ['--card-soft', '--card2'], ['--border', '--line'], ['--line-soft', '--line-soft'],
  ['--text', '--fg'], ['--sub', '--dim'], ['--na', '--dim'],
  ['--red', '--up'], ['--green', '--down'], ['--amber', '--warn'], ['--blue', '--accent'],
  ['--accent-bg', '--accent-bg'], ['--purple', '--purple-300'], ['--cyan', '--cyan-300'],
  ['--th-bg', '--card2'], ['--row-line', '--line-soft'], ['--star', '--warn'],
  ['--pin-stroke', '--bg'], ['--pin-text', '--fg-strong'],
  // 面板语义 token 直通（dark / light / eyecare 及开源主题包全量同步）
  ['--card2', '--card2'], ['--card3', '--card3'], ['--line', '--line'],
  ['--fg', '--fg'], ['--fg-strong', '--fg-strong'], ['--dim', '--dim'],
  ['--page-glow', '--page-glow'], ['--row-hover', '--row-hover'],
  ['--accent', '--accent'], ['--accent-solid', '--accent-solid'],
  ['--accent-on', '--accent-on'], ['--accent-ink', '--accent-ink'],
  ['--up', '--up'], ['--up-solid', '--up-solid'], ['--up-bg', '--up-bg'], ['--up-ink', '--up-ink'],
  ['--down', '--down'], ['--down-solid', '--down-solid'], ['--down-bg', '--down-bg'], ['--down-ink', '--down-ink'],
  ['--warn', '--warn'], ['--warn-solid', '--warn-solid'], ['--warn-bg', '--warn-bg'], ['--warn-ink', '--warn-ink'],
  ['--danger', '--danger'], ['--danger-solid', '--danger-solid'],
  ['--danger-bg', '--danger-bg'], ['--danger-ink', '--danger-ink'],
  ['--purple-300', '--purple-300'], ['--cyan-300', '--cyan-300'],
  // 圆角 / 字体 / 阴影 / 玻璃材质 / 描边 / 密度与动效参数
  ['--radius-sm', '--radius-sm'], ['--radius-md', '--radius-md'],
  ['--radius-lg', '--radius-lg'], ['--radius-pill', '--radius-pill'],
  ['--font-ui', '--font-ui'], ['--font-num', '--font-num'], ['--font-mono', '--font-mono'],
  ['--shadow-card', '--shadow-card'], ['--shadow-pop', '--shadow-pop'],
  ['--card-hairline', '--card-hairline'], ['--pop-blur', '--pop-blur'], ['--card-blur', '--card-blur'],
  ['--border-w', '--border-w'], ['--border-style', '--border-style'], ['--border-color', '--border-color'],
  ['--fs-root', '--fs-root'], ['--d-gap', '--d-gap'], ['--d-pad', '--d-pad'],
  ['--d-pad-sm', '--d-pad-sm'], ['--d-rowh', '--d-rowh'], ['--d-cellpad', '--d-cellpad'],
  ['--fx-fast', '--fx-fast'], ['--fx-base', '--fx-base'],
  ['--ease-out', '--ease-out'], ['--ease-standard', '--ease-standard'],
  // v2 滚动条 / 聚焦环 / 玻璃底色 / 纹理与选中行 token 全量直通
  ['--sb-size', '--sb-size'], ['--sb-track', '--sb-track'],
  ['--sb-thumb', '--sb-thumb'], ['--sb-thumb-hover', '--sb-thumb-hover'],
  ['--sb-radius', '--sb-radius'], ['--focus-ring', '--focus-ring'],
  ['--border-active', '--border-active'], ['--surface-glass', '--surface-glass'],
  ['--page-noise', '--page-noise'], ['--page-noise-size', '--page-noise-size'],
  ['--card-noise', '--card-noise'], ['--card-noise-size', '--card-noise-size'],
  ['--row-active', '--row-active'], ['--table-head-bg', '--table-head-bg'],
];

const SKIN_CSS = `
/* ① 底色、字体基线与细窄主题化滚动条（零裸色，100% 依赖注入变量） */
html{font-size:var(--fs-root,100%)}
html,body{background-color:var(--bg)!important;background-image:var(--page-glow)!important;background-repeat:no-repeat!important;background-attachment:local!important;color:var(--fg);font-family:var(--font-ui);font-size:0.8125rem;line-height:var(--d-rowh,1.6)}
body,button,input,select,textarea{font-family:var(--font-ui)}
*{scrollbar-width:thin;scrollbar-color:var(--sb-thumb,var(--line)) var(--sb-track,transparent)}
::-webkit-scrollbar{width:var(--sb-size,7px);height:var(--sb-size,7px)}
::-webkit-scrollbar-track{background:var(--sb-track,transparent)}
::-webkit-scrollbar-thumb{background:var(--sb-thumb,var(--line));border-radius:var(--sb-radius,var(--radius-pill))}
::-webkit-scrollbar-thumb:hover{background:var(--sb-thumb-hover,var(--accent))}
::-webkit-scrollbar-corner{background:transparent}
button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.tab:active,.chip:active,.btn-lens:active,.drawer .d-close:active,.modal .m-x:active{transform:scale(.97)}
#starfield{display:none!important}
.kpi::after,.kpi::before,.pulse-dot{animation:none!important}

/* ② 嵌入口径：取消产物 1320px 限宽，外边距统一交由面板 stage 控制 */
html.panel-embed .wrap{max-width:none;padding:2px 2px 56px}
html.panel-embed header{margin:0}
html.panel-embed h1,html.panel-embed .h1-sep,html.panel-embed .badges{display:none!important}
.market-line{margin:0 0 8px;padding:7px 12px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line-soft);font-size:0.75rem;line-height:1.45;color:var(--dim);font-variant-numeric:tabular-nums}

/* ③ 顶部 Tab 与筛选控件 */
.tabs{display:flex;gap:18px;border-bottom:1px solid var(--line-soft);margin:2px 0 14px;padding:0 2px}
.tab{height:34px;padding:0 4px;border:0;border-bottom:2px solid transparent;border-radius:0;background:transparent;color:var(--dim);font-family:var(--font-ui);font-size:0.82rem;font-weight:500;transition:color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard)}
.tab:hover{color:var(--fg-strong);background:transparent}
.tab.on{color:var(--fg-strong);border-bottom-color:var(--accent);background:transparent;font-weight:700}
.toolbar{display:flex;gap:8px 10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
.toolbar input,.toolbar select{background:var(--card2);border:var(--border-w) var(--border-style) var(--border-color);color:var(--fg);border-radius:var(--radius-sm);font-family:var(--font-ui);font-size:0.78rem;padding:6px 11px;transition:border-color var(--fx-fast) var(--ease-standard),box-shadow var(--fx-fast) var(--ease-standard)}
.toolbar input:focus,.toolbar select:focus{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 16%,transparent)}
.toolbar input::placeholder{color:var(--dim)}
.chip{display:inline-flex;align-items:center;gap:4px;height:28px;padding:0 12px;border-radius:var(--radius-pill);font-family:var(--font-ui);font-size:0.74rem;background:var(--card2);border:1px solid var(--line);color:var(--fg);transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.chip:hover{border-color:var(--accent);color:var(--fg-strong);background:var(--card3)}
.chip.on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink);font-weight:600}

/* ④ KPI 卡片与统一面板容器（顶部散点图与底部对比榜圆角/留白/阴影一致） */
.kpis{grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:12px}
.kpi{background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-md);padding:12px 14px;box-shadow:var(--shadow-card),var(--card-hairline);transition:border-color var(--fx-fast) var(--ease-standard)}
.kpi:hover{transform:none;border-color:color-mix(in srgb,var(--accent) 44%,var(--line))}
.kpi .label{font-size:0.73rem;letter-spacing:0;color:var(--dim)}
.kpi .value{font-family:var(--font-num);font-variant-numeric:tabular-nums;font-size:1.35rem;font-weight:700;line-height:1.22}
.kpi .hint,.kpi .kpi-tip{font-size:0.68rem;color:var(--dim)}
.pulse-dot{width:6px;height:6px}
.kpi-drawer{background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-md);margin-bottom:12px;box-shadow:var(--shadow-card),var(--card-hairline)}
.kpi-drawer>button{font-size:0.75rem;padding:8px 12px}
.kpi-drawer .more-kpis .kpi{background:var(--card2)}
.panel{background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-lg);padding:16px 18px;box-shadow:var(--shadow-card),var(--card-hairline);margin-bottom:14px;transition:border-color var(--fx-fast) var(--ease-standard)}
.panel:hover{border-color:color-mix(in srgb,var(--accent) 34%,var(--line))}
.panel h2{display:flex;align-items:baseline;justify-content:space-between;flex-wrap:wrap;gap:4px 12px;font-family:var(--font-ui);font-size:0.9rem;font-weight:700;line-height:1.4;color:var(--fg-strong);margin:0 0 14px;padding-bottom:10px;border-bottom:1px solid var(--line-soft)}
.panel h2::before{display:none}
.panel h2 span{font-size:0.73rem;font-weight:400;color:var(--dim);margin-left:0;line-height:1.45}
.legend{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;margin:2px 0 12px;font-size:0.74rem;color:var(--dim)}
#scLegend{display:flex;flex-wrap:wrap;align-items:center;gap:6px 16px}
#scLegend>span{display:inline-flex;align-items:center;gap:6px}
.legend i{width:9px;height:9px;border-radius:3px;margin-right:0;box-shadow:none}

/* ⑤ 表格质感：吸顶玻璃表头、清晰列间距、右对齐等宽数字、柔光行高亮、防重叠冻结列 */
table{width:100%;border-collapse:separate;border-spacing:0;font-family:var(--font-ui);font-size:0.8rem}
th{position:sticky;top:0;z-index:3;background:color-mix(in srgb,var(--th-bg,var(--card2)) 90%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);color:var(--dim);font-family:var(--font-ui);font-size:0.72rem;font-weight:600;padding:8px 12px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap;letter-spacing:0.01em}
th.l,td.l{text-align:left}
th:not(.l),td:not(.l){text-align:right;font-variant-numeric:tabular-nums}
td{height:34px;padding:5px 12px;border-bottom:1px solid var(--line-soft);font-variant-numeric:tabular-nums;transition:background var(--fx-fast) var(--ease-standard)}
td:not(.l){font-family:var(--font-num)}
th.fz{z-index:5;background:color-mix(in srgb,var(--th-bg,var(--card2)) 96%,transparent)}
td.fz{background:var(--card)}
.fz0{left:0;width:36px;min-width:36px;padding:5px 6px 5px 10px}
.fz1{left:36px;width:44px;min-width:44px;padding:5px 6px}
.fz2{left:80px;width:68px;min-width:68px;padding:5px 8px 5px 6px;font-family:var(--font-mono)}
.fz3{left:148px;width:90px;min-width:90px;padding:5px 10px 5px 6px}
.fz4{left:238px;padding:5px 12px 5px 8px;box-shadow:4px 0 10px -4px color-mix(in srgb,var(--fg-strong) 12%,transparent),1px 0 0 var(--line)}
tbody tr{transition:background var(--fx-fast) var(--ease-standard)}
tbody tr:hover{background:var(--row-hover)}
tbody tr:hover td:not(.fz){background:transparent}
tbody tr:hover td.fz{background:color-mix(in srgb,var(--accent-bg) 48%,var(--card))}
tbody tr.is-sel{background:color-mix(in srgb,var(--accent) 13%,transparent);box-shadow:inset 3px 0 0 var(--accent)}
tbody tr.is-sel:hover{background:color-mix(in srgb,var(--accent) 18%,transparent)}
tbody tr.is-sel td.fz{background:color-mix(in srgb,var(--accent) 14%,var(--card))}
tbody tr.is-sel:hover td.fz{background:color-mix(in srgb,var(--accent) 20%,var(--card))}
.nm-link{color:var(--fg-strong);font-weight:600;transition:color var(--fx-fast) var(--ease-standard)}
.nm-link:hover{color:var(--accent);text-decoration:underline;text-underline-offset:3px}
.btn-lens{background:var(--card2);border:1px solid var(--line);color:var(--accent-ink);border-radius:var(--radius-sm);transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.btn-lens:hover{border-color:var(--accent);background:var(--accent-bg)}

/* ⑥ SVG 图表三主题无缝适配 + 提示/弹窗/对比抽屉/预期修正对齐 */
.panel svg{display:block;max-width:100%;height:auto}
.panel svg text{font-family:var(--font-ui)}
.panel svg text:not([fill^="var("]){fill:var(--dim)!important}
.panel svg line:not([stroke^="var("]){stroke:var(--line-soft)!important}
.panel svg line[stroke-dasharray]:not([stroke^="var("]){stroke:color-mix(in srgb,var(--accent) 45%,var(--line))!important}
.panel svg circle:hover:not([fill="none"]),.panel svg rect:hover{stroke:var(--fg-strong)!important;stroke-width:1.5!important;filter:brightness(1.12) drop-shadow(0 0 3px color-mix(in srgb,var(--accent) 45%,transparent))!important}
.panel svg line:hover{filter:brightness(1.35)}
#scatterChart,#top10Chart,#topNeutralChart,#pegChart,#indChart,#indPegChart,#bubbleChart,#quadChart,#spreadChart,#corridorChart{overflow-x:auto}
.rv-up{background:var(--up)}
.rv-down{background:var(--down)}
.rv-bar-wrap{background:var(--card2)}
.rv-mid{background:var(--line)}
.rv-cols{gap:14px;margin-bottom:14px}
.rv-row{padding:6px 0;border-bottom:1px dashed var(--line-soft);font-size:0.76rem}
.rv-row .rv-num,.rv-cmp-box .v,.formula{font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.rv-cmp-box{background:var(--card2);border:1px solid var(--line);border-radius:var(--radius-md);padding:12px 10px}
.rv-warn{border-radius:var(--radius-md);border:1px solid color-mix(in srgb,var(--warn) 38%,var(--line));background:var(--warn-bg);color:var(--fg)}
.rv-empty{border-radius:var(--radius-md);border:1px dashed var(--line);color:var(--dim)}
.formula{background:var(--card2);border:1px solid var(--line);border-radius:var(--radius-md);color:var(--accent-ink)}
.guide{background:color-mix(in srgb,var(--accent) 6%,var(--card2));border:1px solid var(--line);border-radius:var(--radius-md);color:var(--dim)}
.guide b{color:var(--accent-ink)}
.notice-strip{background:color-mix(in srgb,var(--amber,var(--warn)) 10%,var(--card));border:1px solid color-mix(in srgb,var(--amber,var(--warn)) 35%,transparent);border-radius:var(--radius-sm);padding:8px 12px;font-size:0.75rem;line-height:1.5;color:var(--amber,var(--warn));margin-bottom:8px}
.meta-note{border-radius:var(--radius-sm);padding:8px 12px;font-size:0.75rem;line-height:1.7}
.badge{font-size:0.72rem}
.tag-ok,.tag-warn,.rank{border-radius:var(--radius-sm)}
.muted{font-size:0.75rem;color:var(--dim)}
.disclaimer,.foot{font-size:0.72rem;color:var(--dim)}
.drawer{background:color-mix(in srgb,var(--card) 92%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);border-top:1px solid var(--line);border-radius:var(--radius-lg) var(--radius-lg) 0 0;box-shadow:var(--shadow-pop)}
.drawer .d-head{padding:12px 18px;border-bottom:1px solid var(--line-soft)}
.drawer .d-body{padding:12px 18px 18px}
.drawer .d-close{background:var(--card2);border:1px solid var(--line);color:var(--fg);border-radius:var(--radius-sm)}
.drawer .d-close:hover{border-color:var(--accent);color:var(--accent)}
#tip{background:color-mix(in srgb,var(--card) 94%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);border:1px solid color-mix(in srgb,var(--accent) 45%,var(--line));border-radius:var(--radius-md);box-shadow:var(--shadow-pop);color:var(--fg);font-family:var(--font-ui)}
#tip b{color:var(--accent-ink)}
.modal-mask{background:color-mix(in srgb,var(--bg) 68%,transparent)!important;backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur)}
.modal{background:var(--card);border:1px solid var(--line);border-radius:var(--radius-lg);box-shadow:var(--shadow-pop),var(--card-hairline)}
.modal .m-head{border-bottom:1px solid var(--line-soft)}
.modal .m-foot{border-top:1px solid var(--line-soft)}
.modal .m-x{background:var(--card2);border:1px solid var(--line);border-radius:var(--radius-sm);color:var(--dim)}
.modal .m-x:hover{color:var(--up);border-color:var(--up)}
.calc-cell{background:var(--card2);border:1px solid var(--line-soft);border-radius:var(--radius-md)}
.calc-cell .v{font-family:var(--font-num);font-variant-numeric:tabular-nums}
.idx-card,.kline-card{background:var(--card2);border:1px solid var(--line);border-radius:var(--radius-md)}
.news-item{border-bottom:1px dashed var(--line-soft)}
.news-item .s{background:var(--accent-bg);color:var(--accent-ink);border-radius:var(--radius-pill)}

/* ⑦ 扫描页 12 栅格版面：6+7 指标常驻、三折叠合并、卡片等高对齐与限高内滚 */
#tab-scan{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:14px;align-items:stretch}
#tab-scan>*{grid-column:1/-1;min-width:0;margin:0}
#tab-scan .panel{margin-bottom:0}
#tab-scan .kpis{grid-template-columns:repeat(6,minmax(0,1fr));gap:10px}
#tab-scan .kpis>.kpi{padding:12px 14px 10px}
#tab-scan .kpi .label{font-size:0.74rem;line-height:1.25;letter-spacing:0}
#tab-scan .kpi .value{font-size:1.45rem;font-weight:700;line-height:1.22;color:var(--ac,var(--blue,var(--accent)))}
#tab-scan .kpi .hint{font-size:0.69rem;color:var(--dim)}
#tab-scan .kpi .kpi-tip{font-size:0.65rem;color:var(--dim)}
#tab-scan .x-kpis-more{display:grid!important;grid-template-columns:repeat(7,minmax(0,1fr));gap:10px}
#tab-scan .x-kpis-more>.kpi{padding:10px 12px 9px}
#tab-scan .x-kpis-more .value{font-size:1.125rem}
#tab-scan .x-kpis-more .hint{font-size:0.66rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#tab-scan .x-kpis-more .kpi-tip{display:none}
#tab-scan .x-meta-bundle{background:var(--card2);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-md);overflow:hidden}
#tab-scan .x-meta-bundle>summary{height:34px;padding:0 14px;display:flex;align-items:center;font-size:0.75rem;color:var(--dim);cursor:pointer;list-style:none}
#tab-scan .x-meta-bundle>summary:hover{color:var(--fg)}
#tab-scan .x-meta-cols{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;padding:14px 16px;background:var(--card);border-top:1px solid var(--line-soft)}
#tab-scan .x-meta-col{min-width:0;font-size:0.75rem;line-height:1.65;color:var(--fg)}
#tab-scan .x-meta-col+.x-meta-col{border-left:1px solid var(--line-soft);padding-left:14px}
#tab-scan .x-meta-title{font-size:0.75rem;font-weight:600;color:var(--accent-ink);margin-bottom:6px}
#tab-scan .grp-head{min-height:20px;margin:4px 0 -6px;padding:0 4px;font-size:0.7rem;line-height:20px;color:var(--dim)}
#tab-scan .grp-head b{font-size:0.73rem;color:var(--fg)}
#tab-scan .grp-head .grp-rule{display:none}
#tab-scan .charts-2{align-items:stretch;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
#tab-scan .charts-2>.panel{height:100%;display:flex;flex-direction:column}
#tab-scan .charts-2 .panel svg{min-width:0!important}
#tab-scan .charts-2.x-row-dist{grid-template-columns:minmax(0,7fr) minmax(0,5fr)}
#tab-scan .x-row-dist>.panel:last-child{justify-content:flex-start}
#tab-scan .x-row-dist #donutChart{margin:auto 0}
#tab-scan .charts-2.x-row-tail{grid-template-columns:repeat(2,minmax(0,1fr))}
#tab-scan .charts-2.x-row-tail svg{min-width:0!important}
#tab-scan .x-row-tail div[style*="display:grid"]{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:12px!important}
#tab-scan div:has(>#poolTable){max-height:420px!important;border:1px solid var(--line-soft)!important;border-radius:var(--radius-md)!important;background:var(--card);scrollbar-gutter:stable}
#tab-scan #riskTable{max-height:260px;overflow:auto}
html[data-userfx="off"] *{transition:none!important;animation:none!important}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
@media (max-width:1100px){#tab-scan .kpis{grid-template-columns:repeat(3,minmax(0,1fr))}
#tab-scan .x-kpis-more{grid-template-columns:repeat(auto-fill,minmax(156px,1fr))}
#tab-scan .x-meta-cols,#tab-scan .charts-2,#tab-scan .charts-2.x-row-dist{grid-template-columns:1fr}
#tab-scan .x-meta-col+.x-meta-col{border-left:0;border-top:1px solid var(--line-soft);padding-left:0;padding-top:10px}}
`;

function resolveHostDoc(frameEl) {
  return (frameEl && frameEl.ownerDocument) || (typeof document !== 'undefined' ? document : null);
}

// 读面板当前主题的实测 token（不吃主题名，dark / light / eyecare / 社区包全覆盖）
export function readPanelTokens(hostDoc) {
  const doc = hostDoc || (typeof document !== 'undefined' ? document : null);
  const win = doc && doc.defaultView;
  const getStyle = (win && typeof win.getComputedStyle === 'function')
    ? win.getComputedStyle.bind(win)
    : (typeof getComputedStyle === 'function' ? getComputedStyle : null);
  if (!doc || !doc.documentElement || !getStyle) return [];
  const cs = getStyle(doc.documentElement);
  const out = [];
  for (const pair of TOKEN_MAP) {
    const v = cs.getPropertyValue(pair[1]).trim();
    out.push([pair[0], v]);
  }
  return out;
}

export function syncRootAttributes(frameDoc, hostDoc) {
  const srcRoot = hostDoc && hostDoc.documentElement;
  const dstRoot = frameDoc && frameDoc.documentElement;
  if (!srcRoot || !dstRoot) return;
  for (let i = 0; i < SYNC_ATTRS.length; i++) {
    const attr = SYNC_ATTRS[i];
    const val = srcRoot.getAttribute(attr);
    if (val != null && val !== '') dstRoot.setAttribute(attr, val);
    else dstRoot.removeAttribute(attr);
  }
}

function bridgeClickFx(frameEl) {
  let doc = null;
  try { doc = frameEl.contentDocument; } catch (err) { return; }
  const root = doc && doc.documentElement;
  if (!root || root.dataset.fxBridged === '1') return;
  root.dataset.fxBridged = '1';
  const hostDoc = resolveHostDoc(frameEl);
  const hostWin = (hostDoc && hostDoc.defaultView) || (typeof window !== 'undefined' ? window : null);
  doc.addEventListener('click', function (ev) {
    const fx = hostWin && hostWin.__PANEL_SHELL_FX;
    if (!fx || typeof fx.burstAt !== 'function') return;
    const t = ev.target;
    if (!t || !t.closest || t.tagName === 'CANVAS') return;
    if (!t.closest('button, a, tr, .tab, .chip, .kpi, .btn-lens, summary')) return;
    try {
      const fr = frameEl.getBoundingClientRect();
      fx.burstAt(Math.round(fr.left + ev.clientX), Math.round(fr.top + ev.clientY));
    } catch (err) { /* ignore */ }
  }, true);
}

// 把皮肤与 token 灌进产物文档：只碰自己这张 iframe（同源）；任何一步失败都静默降级，不阻断页面。
export function applySkin(frameEl) {
  let doc = null;
  try { doc = frameEl.contentDocument; } catch (err) { return; }
  const root = doc && doc.documentElement;
  if (!root) return;
  const hostDoc = resolveHostDoc(frameEl);
  root.classList.add(EMBED_CLASS);
  syncRootAttributes(doc, hostDoc);
  for (const [k, v] of readPanelTokens(hostDoc)) {
    if (v) root.style.setProperty(k, v);
    else root.style.removeProperty(k);
  }
  root.style.setProperty('--glow', '0');
  if (!doc.getElementById(SKIN_ID)) {
    const s = doc.createElement('style');
    s.id = SKIN_ID;
    s.textContent = SKIN_CSS;
    (doc.head || root).append(s);
  }
  bridgeClickFx(frameEl);
  enhance(frameEl);
}

// 版面手术（只在面板嵌回时执行，产物本身不动；靠 #tab-scan[data-x-patched] 做幂等）
export function enhance(frameEl) {
  let doc = null;
  try { doc = frameEl.contentDocument; } catch (err) { return; }
  const root = doc && doc.querySelector('#tab-scan');
  if (!root || root.dataset.xPatched === '1') return;
  root.dataset.xPatched = '1';

  // ① 第二排指标常驻：抽屉里的 7 张平铺到主网格下面，抽屉壳与按钮拆掉
  const kpis = root.querySelector('.kpis');
  const drawer = root.querySelector('.kpi-drawer');
  if (kpis && drawer) {
    const more = drawer.querySelector('.more-kpis') || drawer;
    more.classList.add('x-kpis-more');
    kpis.after(more);
    drawer.remove();
    more.querySelectorAll('.hint').forEach(function (h) { if (!h.title) h.title = h.textContent.trim(); });
  }

  // ② 三条说明折叠 → 一条；原 summary 降级成小标题，正文照搬
  const notes = [root.querySelector('details.notice-strip')]
    .concat(Array.from(root.querySelectorAll('details.meta-note')))
    .filter(Boolean);
  if (notes.length > 1) {
    const bundle = doc.createElement('details');
    bundle.className = 'x-meta-bundle';
    const sum = doc.createElement('summary');
    sum.textContent = '说明与口径 · 读法声明 / 六维打分 / 本期诊断';
    const cols = doc.createElement('div');
    cols.className = 'x-meta-cols';
    bundle.append(sum, cols);
    notes[0].before(bundle);
    notes.forEach(function (d) {
      const col = doc.createElement('div');
      col.className = 'x-meta-col';
      const t = doc.createElement('div');
      t.className = 'x-meta-title';
      const s = d.querySelector('summary');
      t.textContent = (s && s.textContent.trim()) || '说明';
      col.append(t);
      Array.from(d.children).forEach(function (c) { if (c.tagName !== 'SUMMARY') col.append(c); });
      cols.append(col);
      d.remove();
    });
  }

  // ③ 走廊与覆盖配对收口（两个都是低密度通栏图，各占 6 列）
  const panels = Array.from(root.children).filter(function (el) { return el.classList.contains('panel'); });
  const byText = function (kw) { return panels.find(function (p) { return p.textContent.indexOf(kw) >= 0; }); };
  const corridor = byText('行业估值走廊');
  const coverage = byText('数据覆盖透视');
  if (corridor && coverage && !corridor.closest('.x-row-tail')) {
    const pair = doc.createElement('div');
    pair.className = 'charts-2 x-row-tail';
    coverage.before(pair);
    pair.append(corridor, coverage);
  }

  // ④ 五行图表按出现顺序打高度分层类（分布行在 CSS 里改 7:5）
  const rows = Array.from(root.children).filter(function (el) {
    return el.classList.contains('charts-2') && !el.classList.contains('x-row-tail');
  });
  ['x-row-rank', 'x-row-dist', 'x-row-ind', 'x-row-cross', 'x-row-monitor'].forEach(function (cls, i) {
    if (rows[i]) rows[i].classList.add(cls);
  });
}

export { SKIN_ID, EMBED_CLASS, SKIN_CSS };
