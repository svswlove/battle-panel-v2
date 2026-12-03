// ============================================================================
// 估值卡 · 前端（2026-10-29，projects/panel-v2）
// ----------------------------------------------------------------------------
// 内容 = 现有 PEG 估值选股仪表盘（`夏天-activity/工具/peg/output/peg_dashboard.html`，
// 自包含单文件：KPI 卡 / 散点图 / 可排序表格 / 全部图表 / 新闻·公告·K线区间 / 预期修正雷达）。
//
// **本卡只做「壳」**：一个铺满主区域的 iframe 指向 core 只读挂载的 `/peg/`。
//   · 不解析产物、不重算指标、不二次加工数据 —— 产物是唯一源，面板是只读托管方；
//   · 不复制产物进 panel-v2（复制 = 双源，脚本一重跑副本就旧了）；
//   · 联动只做**背板转发**（2026-10-31）：产物 iframe 内点股票/行业时 postMessage 上来，
//     本卡校验后转成壳里已有的 `panel:open-kline` / `panel:open-card` 事件，
//     不新建弹窗、不新建端点、不代产物拉面板 API。产物自身零 fetch，单开时静默降级。
//
// 唯一本地逻辑：`/api/p/valuation/meta` 给出的 mtime/大小 → 顶栏一行「产物时间 · 大小」，
// 并把它拼成 `?v=` 做 cache-busting（脚本重跑后不用重启 8810，重载即见新页）。
//
// 视觉接入（2026-12-03，主人：估值页照抄来的风格与面板主题格格不入；设计取自云端顾问
// frontend_design 方案 th_mx76vybhhw4pd）：产物自带「星空 + 霓虹」美术，与面板 M3 三主题不是一套语言。
// 产物 CSS 本身已全 token 化，所以这里**不改产物、不复制色板**，只做两件事：
//   ① token 桥：把面板 themes.css 的**实测值**内联写进 iframe 根节点（内联优先级最高），
//      三主题（dark / light / eyecare）自动跟随，色板唯一源仍是 themes.css；
//   ② 皮肤层：一组只改观感与嵌入口径的覆盖规则（去星空、去发光、去限宽、密度对齐面板）。
// 产物单独打开（不经面板）保持原样；覆盖规则的选择器由 tests/test_valuation_plugin.py 守门。
//
// 契约（docs/CONTRACT.md §5）：原生 ES module、零 import、零构建、只操作自己的 root。
// ============================================================================

const STYLE_ID_CSS = 'valuation-card-css';

const CSS = [
  '.val-root{display:flex;flex-direction:column;min-width:0;min-height:0}',
  '.val-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:0 2px 8px;font-size:0.72rem;color:var(--dim);flex:0 0 auto}',
  '.val-bar b{color:var(--fg);font-weight:600}',
  '.val-warn{color:var(--warn)}',
  '.val-spacer{margin-left:auto}',
  '.val-btn{border:var(--border-w) var(--border-style) var(--border-color);background:transparent;color:var(--fg);border-radius:var(--radius-sm);padding:3px 10px;font-size:0.72rem;font-family:inherit;cursor:pointer}',
  '.val-btn:hover{background:var(--card2);border-color:var(--accent);color:var(--accent)}',
  '.val-refresh{font-weight:600}',
  '.val-btn[data-state="running"]{cursor:progress;border-color:var(--accent);color:var(--accent);opacity:0.9}',
  '.val-btn[data-state="failed"]{border-color:var(--danger);color:var(--danger)}',
  '.val-frame-box{position:relative;flex:1 1 auto;min-height:0;display:flex;border-radius:var(--radius-md);overflow:hidden;border:var(--border-w) var(--border-style) var(--border-color);background:var(--bg)}',
  '.val-frame{flex:1 1 auto;width:100%;height:100%;border:0;display:block;background:var(--bg)}',
  '.val-loading{position:absolute;inset:0;z-index:4;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;background:color-mix(in srgb,var(--bg) 90%,transparent);color:var(--dim);font-size:0.78rem;transition:opacity 120ms ease}',
  '.val-loading.is-gone{opacity:0;pointer-events:none}',
  '.val-spin{width:22px;height:22px;border-radius:50%;border:2px solid color-mix(in srgb,var(--accent) 26%,transparent);border-top-color:var(--accent);animation:valSpin 760ms linear infinite}',
  '@keyframes valSpin{to{transform:rotate(360deg)}}',
  'html[data-userfx="off"] .val-loading{transition:none}',
  '@media (prefers-reduced-motion: reduce){.val-loading{transition:none}.val-spin{animation:none;opacity:.75}}',
  '.val-msg{padding:14px 16px;font-size:0.8rem;line-height:1.6;color:var(--fg);background:var(--danger-bg);border:var(--border-w) var(--border-style) var(--danger);border-radius:var(--radius-md);white-space:pre-wrap;word-break:break-word}',
  '.val-msg code{font-family:var(--font-mono);font-size:0.75rem;color:var(--fg-strong)}',
];

// ---------------------------------------------------------------------------
// 面板皮肤（注入 iframe 内文档，2026-12-03）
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
function applySkin(frameEl) {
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
function enhance(frameEl) {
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

function injectStyle() {
  if (document.getElementById(STYLE_ID_CSS)) return;
  const s = document.createElement('style');
  s.id = STYLE_ID_CSS;
  s.textContent = CSS.join('\n');
  document.head.append(s);
}

function fmtSize(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
  return Math.round(n / 1024) + ' KB';
}

function fmtAge(seconds) {
  const s = Number(seconds) || 0;
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + ' 分钟前';
  if (s < 86400) return Math.round(s / 3600) + ' 小时前';
  return Math.round(s / 86400) + ' 天前';
}

// 高度对齐主区域可用内容盒：`#stage` 带 12/16/20 内边距，`clientHeight` 把内边距也算在内。
// 2026-12-03 修：旧写法用负 margin 抵内边距 + `height = clientHeight`，两个方向各多算 32px
// （实测卡片比容器宽 32px，右边「只读托管」提示被切、顶栏贴屏）。现改为不抵边距、高度取内容盒；
// 嵌入口径（去产物 1320px 限宽与 20px 内边距）交给注入的皮肤层。
function fitToStage(root, stage) {
  if (!stage) return;
  const cs = getComputedStyle(stage);
  const pt = parseFloat(cs.paddingTop) || 0;
  const pb = parseFloat(cs.paddingBottom) || 0;
  root.style.margin = '0';
  root.style.height = Math.max(320, stage.clientHeight - pt - pb) + 'px';
}

// 模块内清理句柄：shell 调 `unmount()` 时不传参（见 shell.js unmountActive），
// 所以把 observer/iframe 的收尾存在模块作用域（同一时刻只挂一张卡，不存在多实例竞争）。
let activeCleanup = null;

export default {
  cards: [{
    id: 'valuation.main',
    title: '估值',
    slot: 'main',
    order: 75,
    // 不声明 refreshEvery：产物是脚本按需生成的日频 HTML，iframe 自动重载反而打断阅读；
    // 需要新数据就重跑 refresh_dashboard.ps1，再点顶栏「重新载入」。
    async mount(el, ctx) {
      injectStyle();

      const root = document.createElement('div');
      root.className = 'val-root';

      const bar = document.createElement('div');
      bar.className = 'val-bar';
      const stamp = document.createElement('span');
      stamp.textContent = '产物时间读取中…';
      // 2026-11-04（主人：这页用得少，不进盘后链，顶部给个刷新按钮即可）：
      //   按钮 = 重新跑一次 peg_dashboard.py（约 110~140 秒，联网），跑完自动重载 iframe。
      const refreshBtn = document.createElement('button');
      refreshBtn.type = 'button';
      refreshBtn.className = 'val-btn val-refresh';
      refreshBtn.textContent = '刷新数据';
      refreshBtn.title = '重新生成估值仪表盘（约 2 分钟，会联网）';
      const hint = document.createElement('span');
      hint.className = 'val-spacer';
      hint.textContent = '只读托管 · 数据由 peg_dashboard.py 生成';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'val-btn';
      btn.textContent = '重新载入';
      // 2026-11-03（主人：估值页标注不可用）：本卡内容是 iframe，父页的标注开关管不到内层；
      //   iframe 内的 v2_note 处于 embedded 模式，按设计不造浮标（怕和父页重复），
      //   所以这里给一个卡内入口：开/关都走 iframe 自己的 __v2Note.setMode。
      const noteBtn = document.createElement('button');
      noteBtn.type = 'button';
      noteBtn.className = 'val-btn';
      noteBtn.textContent = '标注';
      noteBtn.title = '点估值页上任意元素写标注（再点一次退出）';
      bar.append(refreshBtn, stamp, hint, noteBtn, btn);

      const box = document.createElement('div');
      box.className = 'val-frame-box';

      root.append(bar, box);
      el.append(root);

      const stage = el.parentElement;
      fitToStage(root, stage);
      let ro = null;
      if (stage && typeof ResizeObserver === 'function') {
        ro = new ResizeObserver(function () { fitToStage(root, stage); });
        ro.observe(stage);
      }

      let current = null;      // 最近一次 meta
      let frame = null;        // 当前 iframe（无产物时不存在）

      // --------------------------------------------------------------
      // 产物 → 面板联动（只转发，不取数）
      // 三重校验：source 必须是本卡这张 iframe；origin 必须同源；payload 只收 code/name。
      // 通过后转成壳里已有的两个事件，不动 core、不新增端点、不新开弹窗：
      //   peg:open-stock  → panel:open-kline（shell.js bindCardJump → ctxOpenKline）
      //   peg:open-sector → panel:open-card  { pluginId:'sector', args:{industry} }
      //                     （shell.js 的卡间跳转，sector 卡自己拿 args 定位）
      // --------------------------------------------------------------
      const MSG_STOCK = 'peg:open-stock';
      const MSG_INDUSTRY = 'peg:open-sector';
      const MSG_CONTEXT = 'peg:context-menu';
      const SELF_ORIGIN = window.location.origin;

      // 右键：产物只报「点了谁 + 坐标」，这里合成到面板**现有的** ctx 菜单上
      // （shell.js 的 document contextmenu 委托 → ctxResolve → ctxOpen），不另写一套菜单。
      // 临时节点只用来承载 data-* 属性，派发完立即移除；ctxOpen 是异步取菜单项，
      // 但它在第一帧就已把 tgt 解析成普通对象，移除节点不影响。
      function openPanelContextMenu(payload, frameRect) {
        const code = String(payload.code == null ? '' : payload.code).trim();
        if (!/^\d{6}$/.test(code)) return;
        const name = String(payload.name == null ? '' : payload.name).trim().slice(0, 24);
        const px = Math.round(frameRect.left + (Number(payload.x) || 0));
        const py = Math.round(frameRect.top + (Number(payload.y) || 0));
        const proxy = document.createElement('div');
        proxy.setAttribute('data-ctx', 'stock');
        proxy.setAttribute('data-code', code);
        proxy.setAttribute('data-name', name);
        proxy.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:0;pointer-events:none';
        document.body.append(proxy);
        proxy.dispatchEvent(new MouseEvent('contextmenu', {
          bubbles: true, cancelable: true, clientX: px, clientY: py, button: 2, buttons: 2,
        }));
        proxy.remove();
        armMenuDismiss();
      }

      // 右键菜单的关闭：壳只监听**父页**的 click / Esc / scroll / resize；
      // 而菜单往往是在 iframe 里右键开的，在 iframe 里点空白、滚动、按 Esc 都传不到父页，
      // 表现就是「菜单打开了收不起来」。同源 iframe 可直接给它的文档挂监听，
      // 触发后合成一次父页 click，走壳自己的关闭路径（不另写关闭逻辑）。
      let menuCleanup = null;

      function closePanelMenu() {
        document.body.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      }

      function disarmMenuDismiss() {
        if (typeof menuCleanup === 'function') menuCleanup();
        menuCleanup = null;
      }

      function armMenuDismiss() {
        disarmMenuDismiss();
        const win = frame && frame.contentWindow;
        const doc = frame && frame.contentDocument;
        if (!win || !doc) return;
        const onPointer = function () { disarmMenuDismiss(); closePanelMenu(); };
        const onKey = function (e) { if (e.key === 'Escape') { disarmMenuDismiss(); closePanelMenu(); } };
        const onScroll = function () { disarmMenuDismiss(); closePanelMenu(); };
        doc.addEventListener('pointerdown', onPointer, true);
        doc.addEventListener('mousedown', onPointer, true);
        doc.addEventListener('keydown', onKey, true);
        win.addEventListener('scroll', onScroll, true);
        menuCleanup = function () {
          doc.removeEventListener('pointerdown', onPointer, true);
          doc.removeEventListener('mousedown', onPointer, true);
          doc.removeEventListener('keydown', onKey, true);
          win.removeEventListener('scroll', onScroll, true);
        };
      }

      function onProductMessage(ev) {
        if (!frame || ev.source !== frame.contentWindow) return;
        if (ev.origin !== SELF_ORIGIN) return;
        const d = ev.data;
        if (!d || typeof d !== 'object') return;
        const p = (d.payload && typeof d.payload === 'object') ? d.payload : {};
        if (d.type === MSG_STOCK) {
          const code = String(p.code == null ? '' : p.code).trim();
          if (!/^\d{6}$/.test(code)) return;          // 产物只发 6 位裸码，其余一律丢
          const name = String(p.name == null ? '' : p.name).trim().slice(0, 24);
          document.dispatchEvent(new CustomEvent('panel:open-kline', {
            detail: { code: code, name: name }, bubbles: true, cancelable: true,
          }));
          return;
        }
        if (d.type === MSG_INDUSTRY) {
          const name = String(p.name == null ? '' : p.name).trim().slice(0, 40);
          if (!name) return;
          document.dispatchEvent(new CustomEvent('panel:open-card', {
            detail: { pluginId: 'sector', args: { industry: name } }, bubbles: true, cancelable: true,
          }));
          return;
        }
        if (d.type === MSG_CONTEXT) {
          openPanelContextMenu(p, frame.getBoundingClientRect());
        }
      }
      window.addEventListener('message', onProductMessage);

      function showMessage(text) {
        box.textContent = '';
        const msg = document.createElement('div');
        msg.className = 'val-msg';
        msg.textContent = text;
        box.append(msg);
        frame = null;
      }

      // 2026-11-03（主人：估值页标注功能不可用）：本卡内容是 iframe 里的产物 HTML，
      //   父页的 v2_note.js 只能拿到 <iframe> 整块（elementsFromPoint 不穿文档），所以这张卡不能标。
      //   同源 iframe 直接注入 /static/v2_note.js，并把 pageKey 固定成本卡卡键 →
      //   标注落到「v2:card:valuation::valuation.main」这组下，与标注看板的分组一致。
      const CARD_KEY = 'valuation::valuation.main';
      const noteCardKey = function () { return CARD_KEY; };

      function injectNote(frameEl) {
        let win = null, doc = null;
        try { win = frameEl.contentWindow; doc = frameEl.contentDocument; } catch (err) { return; }
        if (!win || !doc) return;                       // 跨域/未就绪 → 下次 load 再来
        try {
          if (win.__v2Note) { win.__v2Note.init({ cardKey: noteCardKey }); return; }
          if (doc.getElementById('v2-note-module')) return;   // 已注入、模块还在加载
          const s = doc.createElement('script');
          s.id = 'v2-note-module';
          s.type = 'module';
          s.src = '/static/v2_note.js';
          s.addEventListener('load', function () {
            try { if (win.__v2Note) win.__v2Note.init({ cardKey: noteCardKey }); } catch (err) { /* 注入成功但 init 失败：不阻断页面 */ }
          });
          (doc.head || doc.documentElement).append(s);
        } catch (err) { /* 注入失败（沙箱/未就绪）→ 这张卡暂时没有标注，不阻断页面 */ }
      }

      function mountFrame(url, version) {
        const veil = document.createElement('div');
        veil.className = 'val-loading';
        const spin = document.createElement('i');
        spin.className = 'val-spin';
        spin.setAttribute('aria-hidden', 'true');
        const label = document.createElement('span');
        label.textContent = '正在加载估值仪表盘…';
        veil.append(spin, label);
        let veilGone = false;
        const hideVeil = function () {
          if (veilGone) return;
          veilGone = true;
          if (veilTimer) { clearTimeout(veilTimer); veilTimer = null; }
          if (!veil.parentNode) return;
          veil.classList.add('is-gone');
          setTimeout(function () { if (veil.parentNode) veil.remove(); }, 130);
        };
        let veilTimer = setTimeout(hideVeil, 6000);

        const next = document.createElement('iframe');
        next.className = 'val-frame';
        next.title = 'PEG 估值选股仪表盘';
        next.setAttribute('referrerpolicy', 'no-referrer');
        next.addEventListener('load', function () {
          hideVeil();
          applySkin(next);          // 面板皮肤 + token 桥（在产物样式之后注入，优先级按内联/后置拿）
          injectNote(next);
          noteBtn.classList.remove('on');      // 换 iframe = 标注模式回到关（新文档里也不会自动开）
          noteBtn.textContent = '标注';
        });
        // 主题跟随面板（2026-10-31）：产物支持 ?mode=light|dark，默认 dark。
        // 面板默认 frostglass 是浅色，不传 mode 就会在浅色面板里嵌一块深色 —— 用户说的「像两个软件」。
        // 明暗不看主题名（会随主题增删失效），直接量父页 body 背景亮度。
        const mode = panelMode();
        next.dataset.mode = mode;
        next.src = url + (version ? '?v=' + version : '') + '&mode=' + mode;
        box.textContent = '';
        box.append(next, veil);
        frame = next;
      }

      // 量父页底色定明暗：>140 视为浅色（frostglass 之类），否则深色（nightsail 之类）。
      function panelMode() {
        try {
          const bg = getComputedStyle(document.body).backgroundColor || '';
          const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(bg);
          if (!m) return 'dark';
          const lum = 0.299 * Number(m[1]) + 0.587 * Number(m[2]) + 0.114 * Number(m[3]);
          return lum > 140 ? 'light' : 'dark';
        } catch (err) { return 'dark'; }
      }

      async function load(forceReload) {
        let meta = null;
        try {
          meta = await ctx.api.get('/meta');
        } catch (err) {
          stamp.textContent = '产物信息读取失败';
          stamp.className = 'val-warn';
          showMessage('读取产物信息失败：' + (err && err.message ? err.message : err));
          return;
        }
        current = meta;
        if (!meta || !meta.available) {
          stamp.textContent = '产物不存在';
          stamp.className = 'val-warn';
          showMessage(
            '还没生成估值仪表盘产物。\n' +
            '先跑：夏天-activity\\工具\\peg\\refresh_dashboard.ps1（约 140 秒，会联网）\n' +
            '产物路径：' + ((meta && meta.dir) || '') + '\\' + ((meta && meta.file) || '')
          );
          return;
        }
        stamp.className = meta.stale ? 'val-warn' : '';
        stamp.innerHTML = '';
        const b = document.createElement('b');
        b.textContent = meta.mtime_text;
        stamp.append(
          document.createTextNode('产物 '),
          b,
          document.createTextNode(' · ' + fmtSize(meta.size) + ' · ' + fmtAge(meta.age_seconds) + (meta.stale ? '（偏旧，建议重跑）' : ''))
        );
        if (!frame || forceReload) mountFrame(meta.url, meta.mtime);
      }

      btn.addEventListener('click', function () { load(true); });

      // --------------------------------------------------------------
      // 刷新数据（2026-11-04 主人：不进盘后链，这页用得少，顶部给个按钮就够）
      //   触发：core `POST /api/shell/run-script`（名字在旧仓白名单里，插件不起进程）；
      //   等待：每 3 秒查 `/meta`，产物 mtime 变了 = 生成完成 → load(true) 重载 iframe。
      //   失败只在顶栏报错 + 按钮可重试，不动已完成画面（不调 showMessage，那会把 iframe 拆掉）。
      // --------------------------------------------------------------
      let pollTimer = null;
      let baseMtime = 0;        // 点击时的产物 mtime（变了就是新产物）
      let startedAt = 0;
      const REFRESH_TIMEOUT_S = 300;   // core 侧硬上限同值；这里只负责把按钮复位
      function stopPoll() {
        if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      }
      function setRefreshState(state, text) {
        refreshBtn.dataset.state = state;
        refreshBtn.textContent = text;
        refreshBtn.disabled = state === 'running';
        refreshBtn.classList.toggle('on', state === 'running');
      }
      async function pollRefresh() {
        const elapsed = Math.round((Date.now() - startedAt) / 1000);
        let meta = null;
        try { meta = await ctx.api.get('/meta'); } catch (err) { return; }
        if (meta && meta.available && meta.mtime && meta.mtime !== baseMtime) {
          stopPoll();
          setRefreshState('idle', '刷新数据');
          await load(true);
          return;
        }
        if (elapsed > REFRESH_TIMEOUT_S) {
          stopPoll();
          setRefreshState('failed', '刷新超时');
          stamp.className = 'val-warn';
          stamp.textContent = '刷新超时：生成超过 ' + REFRESH_TIMEOUT_S + ' 秒仍未出新产物，请看 工具/peg 下日志';
          return;
        }
        setRefreshState('running', '生成中 ' + elapsed + 's');
      }
      refreshBtn.addEventListener('click', async function () {
        if (refreshBtn.disabled) return;
        const scriptKey = (current && current.refresh_script) || 'valuation_refresh';
        baseMtime = (current && current.mtime) || 0;
        startedAt = Date.now();
        setRefreshState('running', '生成中…');
        let r = null;
        try {
          r = await ctx.api.post('/api/shell/run-script', { name: scriptKey });
        } catch (err) {
          setRefreshState('failed', '刷新失败');
          stamp.className = 'val-warn';
          stamp.textContent = '刷新请求失败：' + (err && err.message ? err.message : err);
          return;
        }
        if (!r || !r.ok) {
          if (r && r.reason === 'busy') {          // 上一次还在跑：接着等它
            stopPoll();
            pollTimer = setInterval(pollRefresh, 3000);
            return;
          }
          setRefreshState('failed', '刷新失败');
          stamp.className = 'val-warn';
          stamp.textContent = '刷新未启动：' + ((r && r.detail) || '请求失败');
          return;
        }
        stopPoll();
        pollTimer = setInterval(pollRefresh, 3000);
      });

      // 标注开关：iframe 未就绪 / 注入失败时给出可见提示，不静默失效。
      noteBtn.addEventListener('click', function () {
        const win = frame && frame.contentWindow;
        const api = win && win.__v2Note;
        if (!api) {
          noteBtn.textContent = '标注未就绪';
          setTimeout(function () { noteBtn.textContent = '标注'; }, 1500);
          return;
        }
        const next = !api.isOn();
        api.setMode(next);
        noteBtn.classList.toggle('on', next);
        noteBtn.textContent = next ? '标注中…' : '标注';
      });

      await load(false);

      // unmount 由 shell 调用（切走卡片），且**不传参**；必须断开 observer，
      // 否则被切走后 ResizeObserver 仍挂在 #stage 上，每张卡都留一个。
      // 面板切主题（data-theme 变化）→ 重挂 iframe 换 mode；不重建卡、不动顶栏。
      let themeObs = null;
      if (typeof MutationObserver === 'function') {
        themeObs = new MutationObserver(function () {
          if (!frame || !current) return;
          // 2026-12-03：先原地重灌 token（dark / light / eyecare 三档都能跟上，且不丢滚动位置），
          // 只有明暗档变了才重挂 iframe（产物内 canvas 类绘制需要重画）。
          applySkin(frame);
          if (frame.dataset.mode !== panelMode()) mountFrame(current.url, current.mtime);
        });
        themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
      }

      activeCleanup = function () {
        disarmMenuDismiss();
        stopPoll();
        if (themeObs) { themeObs.disconnect(); themeObs = null; }
        window.removeEventListener('message', onProductMessage);
        if (ro) { ro.disconnect(); ro = null; }
        if (frame) { frame.src = 'about:blank'; frame = null; }
      };
    },

    async unmount() {
      const fn = activeCleanup;
      activeCleanup = null;
      if (typeof fn === 'function') fn();
    },
  }],
};
