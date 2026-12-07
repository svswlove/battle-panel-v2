// ---------------------------------------------------------------------------
// 面板皮肤与版面增强（注入估值产物 iframe 内文档，从 frontend.js 拆出）
// 铁律：本段**不写任何色值**，一律引用产物 token；那些 token 由 token 桥从面板 themes.css 灌进
//       iframe 根节点（内联样式，优先级高于产物自己的 :root / [data-mode] 块）。
//       写死色值＝第二套色板，tests 里有正则守门。
// ---------------------------------------------------------------------------
const SKIN_ID = 'valuation-panel-skin';
const EMBED_CLASS = 'panel-embed';

// 产物 token ← 面板 token（名字不同，语义对齐；红涨绿跌方向锁定）
const TOKEN_MAP = [
  ['--bg', '--bg'], ['--panel', '--card'], ['--panel2', '--card2'], ['--card', '--card'],
  ['--card-soft', '--card2'], ['--border', '--line'], ['--line-soft', '--line-soft'],
  ['--text', '--fg'], ['--sub', '--dim'], ['--na', '--dim'],
  ['--red', '--up'], ['--green', '--down'], ['--amber', '--warn'], ['--blue', '--accent'],
  ['--accent-bg', '--accent-bg'], ['--purple', '--purple-300'], ['--cyan', '--cyan-300'],
  ['--th-bg', '--card2'], ['--row-line', '--line-soft'], ['--star', '--warn'],
  ['--pin-stroke', '--bg'], ['--pin-text', '--fg'],
  ['--radius-sm', '--radius-sm'], ['--radius-md', '--radius-md'], ['--radius-lg', '--radius-lg'],
  ['--radius-pill', '--radius-pill'], ['--font-ui', '--font-ui'], ['--font-num', '--font-num'],
];

const SKIN_CSS = `
/* ① 底色与背景：去掉星空 canvas 与三层径向渐变，换成面板实心底 */
html,body{background:var(--bg)!important;background-image:none!important;color:var(--text,var(--fg))}
body{font-family:var(--font-ui);font-size:0.8125rem;line-height:1.6}
#starfield{display:none!important}
/* ② 常驻动效与模糊全关（一页 20 个 SVG，合成开销红线） */
*,*::before,*::after{animation:none!important;backdrop-filter:none!important}
/* ③ 嵌入口径：取消产物 1320px 限宽与 20px 内边距，外边距交给面板 stage 管 */
html.panel-embed .wrap{max-width:none;padding:0 0 56px}
html.panel-embed header{margin:0}
/* ④ 双页头：面板工具条已给产物时间/来源，产物自己的大标题与状态徽标在嵌回时收起；
      市场背景行面板没有，保留 */
html.panel-embed h1,html.panel-embed .h1-sep,html.panel-embed .badges{display:none!important}
.market-line{margin:0 0 8px;font-size:0.75rem;line-height:1.4;color:var(--sub,var(--dim))}
/* ⑤ KPI 卡：面板卡面 + 12px 圆角 + 20px 数字，去呼吸外发光与浮动 */
.kpis{grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px;margin-bottom:10px}
.kpi{background:var(--card);border:1px solid var(--border,var(--line));border-radius:var(--radius-md);padding:10px 12px;box-shadow:none!important}
.kpi::after,.kpi::before{display:none!important}
.kpi:hover{transform:none;border-color:var(--blue,var(--accent))}
.kpi .label{font-size:0.72rem;letter-spacing:0}
.kpi .value{font-family:var(--font-num);font-size:1.25rem;font-weight:700;line-height:1.2}
.kpi .hint,.kpi .kpi-tip{font-size:0.68rem}
.pulse-dot{width:6px;height:6px}
/* ⑥ 折叠条与板块卡：同一套卡面语言，标题去竖条 */
.kpi-drawer{background:var(--card);border:1px solid var(--border,var(--line));border-radius:var(--radius-md);margin-bottom:10px}
.kpi-drawer>button{font-size:0.75rem;padding:8px 12px}
.kpi-drawer .more-kpis .kpi{background:var(--card2)}
.panel{background:var(--card);border:1px solid var(--border,var(--line));border-radius:var(--radius-md);padding:12px 14px;box-shadow:none;margin-bottom:10px}
.panel h2{font-size:0.875rem;font-weight:600;line-height:1.4;color:var(--text,var(--fg));margin:0 0 10px}
.panel h2::before{display:none}
.panel h2 span{font-size:0.72rem;font-weight:400}
.grp-head{margin:12px 0 8px}
.grp-head b{font-size:0.8rem}
/* 预期修正的进度条原是彩色渐变（硬编码 rgba），按面板改成实心语义色 */
.rv-up{background:var(--red,var(--up))}
.rv-down{background:var(--green,var(--down))}
.rv-bar-wrap{background:var(--card2)}
.rv-mid{background:var(--border,var(--line))}
/* ⑦ 主 Tab 改面板下划线态；图表内 chip 保持 pill */
.tabs{gap:16px;border-bottom:1px solid var(--line-soft);margin-bottom:10px}
.tab{height:32px;padding:0 2px;border:0;border-bottom:2px solid transparent;border-radius:0;background:transparent;color:var(--sub,var(--dim));font-size:0.8rem;font-weight:500}
.tab:hover{color:var(--text,var(--fg));background:transparent}
.tab.on{color:var(--text,var(--fg));border-bottom-color:var(--blue,var(--accent));background:transparent;font-weight:600}
.chip{height:26px;padding:0 10px;border-radius:var(--radius-pill);font-size:0.75rem;background:var(--card2);border:1px solid var(--border,var(--line));color:var(--text,var(--fg))}
.chip.on{background:var(--accent-bg);border-color:var(--blue,var(--accent));color:var(--blue,var(--accent));font-weight:600}
.toolbar input,.toolbar select{background:var(--card2);border:1px solid var(--border,var(--line));border-radius:var(--radius-sm);font-size:0.78rem;padding:5px 10px}
/* ⑧ 提示条与说明块统一到面板小字节奏 */
.notice-strip{background:color-mix(in srgb,var(--amber,var(--warn)) 10%,var(--card));border:1px solid color-mix(in srgb,var(--amber,var(--warn)) 35%,transparent);border-radius:var(--radius-sm);padding:8px 12px;font-size:0.75rem;line-height:1.5;color:var(--amber,var(--warn));margin-bottom:8px}
.meta-note{border-radius:var(--radius-sm);padding:8px 12px;font-size:0.75rem;line-height:1.7}
/* ⑨ 表格密度对齐选股页：0.8rem / 32px 行高 / 表头吸顶 */
table{font-size:0.8rem}
th{background:var(--th-bg,var(--card2));color:var(--sub,var(--dim));font-size:0.72rem;padding:6px 8px;border-bottom:1px solid var(--border,var(--line))}
td{height:32px;padding:4px 8px;border-bottom:1px solid var(--line-soft)}
tbody tr:hover{background:var(--card2)}
/* ⑩ 徽标与说明文字 */
.badge{font-size:0.72rem}
.tag-ok,.tag-warn{border-radius:var(--radius-sm)}
.rank{border-radius:var(--radius-sm)}
.muted{font-size:0.75rem}
.disclaimer,.foot{font-size:0.72rem;color:var(--sub,var(--dim))}
/* ── ⑪ 版面：扫描页改 12 栅格、行内等高、分组头压成眉条（顾问版面方案 th_mx78hicvps8ky）──
   目的：13 个指标全展开、三条说明折成一条、底下卡片左右等高、通栏低密度图成对收口。 */
#tab-scan{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:10px 12px;align-items:stretch}
#tab-scan>*{grid-column:1/-1;min-width:0;margin:0}
/* 指标：一排 6 张主卡 + 一排 7 张小卡（2026-12-03 三轮，主人贴图：这种“大卡 + 小卡”比 13 张同尺寸好认） */
#tab-scan .kpis{grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}
#tab-scan .kpis>.kpi{padding:12px 14px 10px}
#tab-scan .kpi .label{font-size:0.75rem;line-height:1.2;letter-spacing:0}
#tab-scan .kpi .value{font-size:1.5rem;font-weight:700;line-height:1.2;color:var(--ac,var(--blue,var(--accent)))}
#tab-scan .kpi .hint{font-size:0.7rem;color:var(--sub,var(--dim))}
#tab-scan .kpi .kpi-tip{font-size:0.65rem;color:var(--sub,var(--dim))}
/* 第二排：原来藏在抽屉里的 7 张，平铺常驻（抽屉按钮与外壳已由 enhancer 拆掉） */
#tab-scan .x-kpis-more{display:grid!important;grid-template-columns:repeat(7,minmax(0,1fr));gap:8px}
#tab-scan .x-kpis-more>.kpi{padding:10px 12px 8px}
#tab-scan .x-kpis-more .value{font-size:1.125rem}
#tab-scan .x-kpis-more .hint{font-size:0.65rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#tab-scan .x-kpis-more .kpi-tip{display:none}
/* 说明与口径：三折叠合并成一条，展开后三栏并排 */
#tab-scan .x-meta-bundle{background:var(--card2);border:1px solid var(--border,var(--line));border-radius:var(--radius-sm)}
#tab-scan .x-meta-bundle>summary{height:32px;padding:0 12px;display:flex;align-items:center;font-size:0.75rem;color:var(--sub,var(--dim));cursor:pointer}
#tab-scan .x-meta-cols{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;padding:12px;background:var(--card);border-top:1px solid var(--line-soft)}
#tab-scan .x-meta-col{min-width:0;font-size:0.75rem;line-height:1.6;color:var(--text,var(--fg))}
#tab-scan .x-meta-col+.x-meta-col{border-left:1px solid var(--line-soft);padding-left:12px}
#tab-scan .x-meta-title{font-size:0.75rem;font-weight:600;color:var(--blue,var(--accent));margin-bottom:6px}
/* 分组头：去贯穿横线、压成 11px 眉条 */
#tab-scan .grp-head{min-height:18px;margin:4px 0 -4px;padding:0 2px;font-size:0.68rem;line-height:18px;color:var(--sub,var(--dim))}
#tab-scan .grp-head b{font-size:0.7rem;color:var(--sub,var(--dim))}
#tab-scan .grp-head .grp-rule{display:none}
/* 行内等高：短卡拉伸到底，缺角消失；分布行按 7:5 分宽 */
#tab-scan .charts-2{align-items:stretch;grid-template-columns:repeat(2,minmax(0,1fr))}
#tab-scan .charts-2>.panel{height:100%}
#tab-scan .charts-2.x-row-dist{grid-template-columns:minmax(0,7fr) minmax(0,5fr)}
#tab-scan .x-row-dist>.panel:last-child{justify-content:center}
/* 走廊的图有 min-width:520px，收口行按 5:7 分（走廊 5 列 ~548px），窄屏直接堆叠 */
#tab-scan .charts-2.x-row-tail{grid-template-columns:repeat(2,minmax(0,1fr))}
#tab-scan .charts-2.x-row-tail svg{min-width:0!important}
#tab-scan .x-row-tail div[style*="display:grid"]{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:12px!important}
/* 两张主表限高内滚（表头已吸顶），滚动区维持原有横滚 */
#tab-scan div:has(>#poolTable){max-height:420px!important}
#tab-scan #riskTable{max-height:250px;overflow:auto}
@media (max-width:1100px){#tab-scan .kpis{grid-template-columns:repeat(3,minmax(0,1fr))}
#tab-scan .x-kpis-more{grid-template-columns:repeat(auto-fill,minmax(156px,1fr))}
#tab-scan .x-meta-cols,#tab-scan .charts-2,#tab-scan .charts-2.x-row-dist{grid-template-columns:1fr}
#tab-scan .x-meta-col+.x-meta-col{border-left:0;border-top:1px solid var(--line-soft);padding-left:0;padding-top:10px}}
`;

// 读面板当前主题的实测 token（不吃主题名，主题增删不用改这里）
function readPanelTokens() {
  const cs = getComputedStyle(document.documentElement);
  const out = [];
  for (const pair of TOKEN_MAP) {
    const v = cs.getPropertyValue(pair[1]).trim();
    if (v) out.push([pair[0], v]);
  }
  return out;
}

// 把皮肤与 token 灌进产物文档：只碰自己这张 iframe（同源）；任何一步失败都静默降级，不阻断页面。
export function applySkin(frameEl) {
  let doc = null;
  try { doc = frameEl.contentDocument; } catch (err) { return; }
  const root = doc && doc.documentElement;
  if (!root) return;
  root.classList.add(EMBED_CLASS);
  for (const [k, v] of readPanelTokens()) root.style.setProperty(k, v);
  root.style.setProperty('--glow', '0');             // 关掉产物呼吸发光
  root.style.setProperty('--shadow-card', 'none');   // M3 扁平：卡片不投影
  if (!doc.getElementById(SKIN_ID)) {
    const s = doc.createElement('style');
    s.id = SKIN_ID;
    s.textContent = SKIN_CSS;
    (doc.head || root).append(s);
  }
  enhance(frameEl);
}

// 版面手术（2026-12-03，主人：十三条指标不必折叠、三条折叠条太吵、底下卡片排布乱）：
// 只在面板嵌回时执行，产物本身不动；靠 #tab-scan[data-x-patched] 做幂等，切 tab / 切主题不会重复跑。
// 三件事：① 抽屉里 7 张指标平铺进 .kpis（13 张一屏）② 三条说明折叠合并成一条 ③ 走廊/覆盖配对成行。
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
