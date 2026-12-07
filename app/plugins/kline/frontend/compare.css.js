/**
 * K 线插件 · 多股并列对比浮窗样式
 *
 * 视觉语言对齐 intraday/frontend/indexgrid.css.js（紧凑工具条、1–4 列响应式网格、
 * 淡色底卡片 + 等宽读数 + 绝对定位竖线游标）。
 * 纪律：零裸色值、零函数色值；颜色、圆角、描边、字号全部走 themes.css 语义 token，
 * 通过 id 去重一次性注入 <style>（import 期零 DOM 副作用）。
 */

export const COMPARE_CSS_ID = 'kline-compare-css';

const CSS = `
/* ---- 遮罩与外壳：全屏（2026-12-06 主人：不要弹出卡片形式，全屏能多放东西） ---- */
#klineCompare.kcmp-scrim {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: flex;
  align-items: stretch;
  justify-content: stretch;
  padding: 0;
  box-sizing: border-box;
  /* 全屏就是实底：不再透出下面的卡片，免得单格背景两种亮度叠在一起 */
  background: var(--bg);
  font-family: var(--font-ui);
  font-size: var(--d-font);
  color: var(--fg);
}

#klineCompare .kcmp-modal {
  width: 100vw;
  height: 100vh;
  max-width: 100%;
  max-height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--bg);
  border: 0;
  border-radius: 0;
  box-shadow: none;
  overflow: hidden;
  box-sizing: border-box;
}

/* ---- 顶栏：标题 + 周期条 + 列数条 + 状态与关闭 ---- */
#klineCompare .kcmp-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: var(--d-pad-sm);
  border-bottom: var(--border-w) var(--border-style) var(--border-color);
  background: var(--card);
  flex: 0 0 auto;
}

#klineCompare .kcmp-title {
  font-weight: 600;
  font-size: 0.9rem;
  color: var(--fg-strong);
  white-space: nowrap;
}

#klineCompare .kcmp-count {
  font-size: 0.72rem;
  color: var(--dim);
  padding: 1px 7px;
  border-radius: var(--radius-pill);
  background: var(--card2);
  border: var(--border-w) var(--border-style) var(--line-soft);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

#klineCompare .kcmp-grp {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  font-size: 0.72rem;
  color: var(--dim);
}

#klineCompare .kcmp-sep {
  width: 1px;
  height: 14px;
  background: var(--line);
  margin: 0 2px;
  flex: 0 0 auto;
}

#klineCompare .kcmp-btn {
  background: transparent;
  border: var(--border-w) var(--border-style) var(--border-color);
  color: var(--dim);
  border-radius: var(--radius-sm);
  padding: 2px 8px;
  font-family: inherit;
  font-size: 0.72rem;
  line-height: 1.5;
  cursor: pointer;
  white-space: nowrap;
}

#klineCompare .kcmp-btn:hover {
  color: var(--fg);
  border-color: var(--accent);
}

#klineCompare .kcmp-btn[aria-pressed="true"] {
  background: var(--accent-bg);
  border-color: var(--accent);
  color: var(--accent-ink);
  font-weight: 600;
}

/* ---- 组合（行×列）：一个按钮开一块 4×4 拖选矩阵（2026-12-07 主人照通达信「组合」） ----
   矩阵只负责「形状」：按住拖选几行几列，松手才写 cols + cap，拖动过程不发任何请求。 */
#klineCompare .kcmp-combo {
  position: relative;
  display: inline-flex;
  align-items: center;
}

#klineCompare .kcmp-combo-btn b {
  font-weight: 600;
  color: var(--fg);
  font-variant-numeric: tabular-nums;
  margin-left: 2px;
}

#klineCompare .kcmp-pop {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  z-index: 5;
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: max-content;
  padding: 8px;
  border-radius: var(--radius-md);
  border: var(--border-w) var(--border-style) var(--border-color);
  background: var(--card);
  box-shadow: 0 8px 24px color-mix(in srgb, var(--bg) 60%, transparent);
}

#klineCompare .kcmp-pop[hidden] {
  display: none;
}

#klineCompare .kcmp-mat {
  display: grid;
  grid-template-columns: repeat(4, 30px);
  grid-auto-rows: 30px;
  gap: 1px;
  /* 只占自己 4 列那么宽并居中：不给两侧留一块假的“可拖”空白 */
  align-self: center;
  cursor: crosshair;
  outline: none;
  /* 手机上拖格子不要顺带滚页面 */
  touch-action: none;
  user-select: none;
}

#klineCompare .kcmp-mat:focus-visible {
  outline: var(--focus-ring-w, 2px) solid var(--accent);
  outline-offset: 2px;
}

#klineCompare .kcmp-mcell {
  box-sizing: border-box;
  border-radius: 2px;
  background: var(--card2);
  box-shadow: inset 0 0 0 1px var(--line-soft);
}

#klineCompare .kcmp-mcell.is-on {
  background: var(--accent-bg);
  box-shadow: inset 0 0 0 1px var(--accent);
}

#klineCompare .kcmp-pop-ro {
  font-size: 0.72rem;
  color: var(--fg);
  font-variant-numeric: tabular-nums;
  text-align: center;
}

#klineCompare .kcmp-pop-hint {
  font-size: 0.66rem;
  line-height: 1.4;
  color: var(--dim);
  text-align: center;
}

/* 排序下拉（2026-12-06）：五个选项排不成按钮组，顶栏也快满了，所以用原生 select，
   只把它拉回面板的 token 观感（底色/描边/字阶与 .kcmp-btn 一致）。 */
#klineCompare .kcmp-sort {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 0.72rem;
  color: var(--dim);
  white-space: nowrap;
}

#klineCompare .kcmp-sort select {
  background: var(--card2);
  border: var(--border-w) var(--border-style) var(--border-color);
  border-radius: var(--radius-sm);
  color: var(--fg);
  font-family: inherit;
  font-size: 0.72rem;
  padding: 2px 4px;
  cursor: pointer;
}

#klineCompare .kcmp-sort select:hover {
  border-color: var(--accent);
}

#klineCompare .kcmp-sort select:focus-visible {
  outline: var(--focus-ring-w, 2px) solid var(--accent);
  outline-offset: 1px;
}

#klineCompare .kcmp-status {
  margin-left: auto;
  font-size: 0.72rem;
  color: var(--dim);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 320px;
}

#klineCompare .kcmp-status.is-warn {
  color: var(--warn-ink);
}

#klineCompare .kcmp-x {
  background: transparent;
  border: var(--border-w) var(--border-style) transparent;
  border-radius: var(--radius-sm);
  color: var(--dim);
  font-size: 1rem;
  line-height: 1;
  padding: 4px 8px;
  cursor: pointer;
  flex: 0 0 auto;
}

#klineCompare .kcmp-x:hover {
  background: var(--card2);
  border-color: var(--border-color);
  color: var(--fg-strong);
}

/* ---- 主体滚动区与网格 ---- */
#klineCompare .kcmp-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 10px;
  box-sizing: border-box;
  /* 用 flex 把高度传给网格（不用 height:100%）：百分比算出来的高度与 padding
     在四舍五入后差几像素，4 行时会多出一条 26px 的滚动条。 */
  display: flex;
  flex-direction: column;
}

#klineCompare .kcmp-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

#klineCompare .kcmp-grid[data-cols="1"] {
  grid-template-columns: minmax(0, 1fr);
}

#klineCompare .kcmp-grid[data-cols="2"] {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

#klineCompare .kcmp-grid[data-cols="3"] {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

#klineCompare .kcmp-grid[data-cols="4"] {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

@media (max-width: 960px) {
  #klineCompare .kcmp-grid[data-cols="4"] {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  #klineCompare .kcmp-grid[data-cols="3"],
  #klineCompare .kcmp-grid[data-cols="4"] {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 520px) {
  #klineCompare .kcmp-grid[data-cols="2"],
  #klineCompare .kcmp-grid[data-cols="3"],
  #klineCompare .kcmp-grid[data-cols="4"] {
    grid-template-columns: minmax(0, 1fr);
  }
}

/* ---- 单格卡片 ---- */
#klineCompare .kcmp-cell {
  background: var(--card2);
  border: var(--border-w) var(--border-style) var(--border-color);
  border-radius: var(--radius-md);
  padding: 6px 8px 7px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
  box-sizing: border-box;
}

#klineCompare .kcmp-hd {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

#klineCompare .kcmp-hd-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
}

#klineCompare .kcmp-id {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  min-width: 0;
  overflow: hidden;
}

#klineCompare .kcmp-name {
  color: var(--fg-strong);
  font-weight: 600;
  font-size: 0.78rem;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

#klineCompare .kcmp-code {
  color: var(--dim);
  font-family: var(--font-mono);
  font-size: 0.68rem;
  white-space: nowrap;
  flex: 0 0 auto;
}

/* 预留给后续单票 K 线跳转的空锚点，不占视觉高度 */
#klineCompare .kcmp-open:empty {
  display: inline-block;
}

#klineCompare .kcmp-quote {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  flex: 0 0 auto;
  white-space: nowrap;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 0.72rem;
}

#klineCompare .kcmp-px {
  color: var(--fg-strong);
  font-weight: 600;
  font-size: 0.8rem;
}

#klineCompare .kcmp-pct {
  color: var(--dim);
}

#klineCompare .kcmp-up {
  color: var(--up-ink);
}

#klineCompare .kcmp-down {
  color: var(--down-ink);
}

/* 格头第二行：固定高度防游标切换时高度跳动 */
#klineCompare .kcmp-ro {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
  min-height: 1.35em;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 0.66rem;
  line-height: 1.35;
  color: var(--dim);
}

#klineCompare .kcmp-ro b {
  color: var(--fg);
  font-weight: 600;
}

#klineCompare .kcmp-ro i {
  font-style: normal;
}

/* 读数浮在图上（2026-12-06 主人）：不再占标题下面一行，K 线直接顶到格子上沿。
   absolute + 半透明底：压到蜡烛上也能读；pointer-events:none，不挡游标的 pointermove。 */
#klineCompare .kcmp-ro-float {
  position: absolute;
  top: 2px;
  left: auto;      /* 靠右上：左侧是涨跌幅刻度，靠左会盖住最高一档 */
  right: 4px;
  max-width: calc(100% - 8px);
  min-height: 0;
  padding: 1px 5px;
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--bg) 72%, transparent);
  pointer-events: none;
  z-index: 2;
  justify-content: flex-end;
}

/* ---- 画布与游标叠加层 ---- */
#klineCompare .kcmp-plot {
  position: relative;
  width: 100%;
  height: 224px;
  background: var(--bg);
  border-radius: var(--radius-sm);
  overflow: hidden;
  cursor: crosshair;
}

/* 拖动平移中：光标改成抓取状，告诉用户“正在拖动”而不是“马上要开窗” */
#klineCompare .kcmp-plot.is-drag {
  cursor: grabbing;
}

#klineCompare .kcmp-grid[data-cols="1"] .kcmp-plot {
  height: 320px;
}

#klineCompare .kcmp-grid[data-cols="2"] .kcmp-plot {
  height: 260px;
}

#klineCompare .kcmp-grid[data-cols="4"] .kcmp-plot {
  height: 196px;
}

#klineCompare .kcmp-cv {
  display: block;
  width: 100%;
  height: 100%;
}

/* 游标竖线：绝对定位叠加在 canvas 上，pointermove 时只移动 left，绝不重画蜡烛 */
#klineCompare .kcmp-cur {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 1px;
  background: var(--fg);
  opacity: 0.5;
  pointer-events: none;
  display: none;
}

#klineCompare .kcmp-cell.is-cur .kcmp-cur {
  display: block;
}

/* 单格遮罩文案（载入中 / 空数据 / 失败原因） */
#klineCompare .kcmp-msg {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  text-align: center;
  font-size: 0.74rem;
  line-height: 1.5;
  color: var(--dim);
  background: color-mix(in srgb, var(--bg) 88%, transparent);
  pointer-events: none;
  box-sizing: border-box;
}

#klineCompare .kcmp-msg[hidden] {
  display: none;
}

#klineCompare .kcmp-msg.is-err {
  color: var(--danger-ink);
}

#klineCompare .kcmp-msg.is-warn {
  color: var(--warn-ink);
}

/* 整体空态（无有效代码时） */
#klineCompare .kcmp-empty {
  grid-column: 1 / -1;
  padding: 40px 16px;
  text-align: center;
  color: var(--dim);
  font-size: 0.85rem;
  line-height: 1.6;
}

#klineCompare .kcmp-note {
  margin-top: 8px;
  font-size: 0.72rem;
  color: var(--warn-ink);
}

#klineCompare .kcmp-note[hidden] {
  display: none;
}

/* ---- 2026-12-06 01 手改：格子吃满弹窗高度 ----
   原来每格固定 224px（1/2/4 列还各有一套固定值），6 格排 3×2 只占半屏，
   下半屏整块空黑——主人要的是「同时看好几只」，竖向空间不吃完就浪费了。
   改成行高 1fr + 画布 flex 撑满；小屏仍用 minmax 地板保证不会压成一条缝。 */
#klineCompare .kcmp-grid {
  grid-auto-rows: minmax(180px, 1fr);
  flex: 1 1 auto;
  min-height: 0;
  box-sizing: border-box;
}

/* 画布从文档流里拿出来：canvas 的 width/height 属性是它的固有尺寸，留在流里会喂回
grid 行高 → 行变高 → 画布变大 → 行再变高（越撑越高，第二行直接被切掉）。
改绝对定位后它只占 plot 已经算好的高度，反馈回路断掉。 */
#klineCompare .kcmp-cv {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
}

#klineCompare .kcmp-plot,
#klineCompare .kcmp-grid[data-cols="1"] .kcmp-plot,
#klineCompare .kcmp-grid[data-cols="2"] .kcmp-plot,
#klineCompare .kcmp-grid[data-cols="4"] .kcmp-plot {
  flex: 1 1 auto;
  height: auto;
  min-height: 168px;
}
`;

export const COMPARE_CSS = CSS;

/** 按 id 去重一次性注入样式；无 DOM 环境（Node 单测）直接跳过。 */
export function injectCompareCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || !d.head || d.getElementById(COMPARE_CSS_ID)) return;
  const s = d.createElement('style');
  s.id = COMPARE_CSS_ID;
  s.textContent = CSS;
  d.head.appendChild(s);
}
