/**
 * K 线插件 · 多股并列对比浮窗样式（M3 三主题精修版）
 * 纪律：零裸色值、零函数色值；颜色、圆角、阴影、描边、字号全部走 themes.css 语义 token，
 * 通过 id 去重一次性注入 <style>（import 期零 DOM 副作用）。
 */

export const COMPARE_CSS_ID = 'kline-compare-css';

const CSS = `
/* ---- 全屏外壳 ---- */
#klineCompare.kcmp-scrim { position: fixed; inset: 0; z-index: 100; display: flex; align-items: stretch; justify-content: stretch; padding: 0; box-sizing: border-box; background: var(--bg); font-family: var(--font-ui); font-size: var(--d-font); color: var(--fg); }
#klineCompare .kcmp-modal { width: 100vw; height: 100vh; max-width: 100%; max-height: 100%; display: flex; flex-direction: column; background: var(--bg); overflow: hidden; box-sizing: border-box; }

/* ---- 紧凑顶栏 ---- */
#klineCompare .kcmp-top { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 6px 10px; border-bottom: 1px solid var(--line-soft); background: var(--card); flex: 0 0 auto; user-select: none; }
#klineCompare .kcmp-title { font-weight: 700; font-size: 0.86rem; color: var(--fg-strong); white-space: nowrap; }
#klineCompare .kcmp-count { font-size: 0.7rem; color: var(--dim); padding: 1px 7px; border-radius: var(--radius-pill); background: var(--card2); border: 1px solid var(--line-soft); font-family: var(--font-num); font-variant-numeric: tabular-nums; white-space: nowrap; }
#klineCompare .kcmp-grp { display: inline-flex; align-items: center; gap: 2px; padding: 2px; border-radius: var(--radius-pill); background: var(--card2); border: 1px solid var(--line-soft); }
#klineCompare .kcmp-sep { width: 1px; height: 14px; background: var(--line-soft); margin: 0 2px; flex: 0 0 auto; }
#klineCompare .kcmp-btn { background: var(--card2); border: 1px solid var(--line-soft); color: var(--dim); border-radius: var(--radius-sm); padding: 2px 8px; height: 24px; display: inline-flex; align-items: center; justify-content: center; gap: 3px; font-family: inherit; font-size: 0.72rem; line-height: 1.2; cursor: pointer; white-space: nowrap; transition: background 120ms ease, border-color 120ms ease, color 120ms ease; }
#klineCompare .kcmp-grp .kcmp-btn { background: transparent; border-color: transparent; border-radius: var(--radius-pill); height: 20px; padding: 0 8px; }
#klineCompare .kcmp-btn:hover:not(:disabled) { color: var(--fg-strong); border-color: var(--accent); }
#klineCompare .kcmp-grp .kcmp-btn:hover:not(:disabled) { border-color: transparent; color: var(--fg-strong); }
#klineCompare .kcmp-btn[aria-pressed="true"] { background: var(--accent-bg); border-color: var(--accent); color: var(--accent-ink); font-weight: 600; }
#klineCompare .kcmp-btn:disabled { opacity: 0.38; cursor: not-allowed; }

/* ---- 组合矩阵浮层（4×4 拖选 + 快捷胶囊） ---- */
#klineCompare .kcmp-combo { position: relative; display: inline-flex; align-items: center; }
#klineCompare .kcmp-combo-btn b { font-weight: 600; color: var(--fg-strong); font-variant-numeric: tabular-nums; margin-left: 2px; }
#klineCompare .kcmp-pop { position: absolute; top: calc(100% + 6px); left: 0; z-index: 20; display: flex; flex-direction: column; gap: 6px; width: max-content; padding: 8px 10px; border-radius: var(--radius-md); border: 1px solid var(--line); background: var(--card); box-shadow: var(--shadow-pop); }
#klineCompare .kcmp-pop[hidden] { display: none; }
#klineCompare .kcmp-presets { display: flex; flex-wrap: wrap; gap: 4px; }
#klineCompare .kcmp-preset { padding: 2px 7px; border-radius: var(--radius-pill); border: 1px solid var(--line-soft); background: var(--card2); color: var(--dim); font-size: 0.68rem; font-family: var(--font-num); cursor: pointer; }
#klineCompare .kcmp-preset:hover, #klineCompare .kcmp-preset.is-on { border-color: var(--accent); background: var(--accent-bg); color: var(--accent-ink); font-weight: 600; }
#klineCompare .kcmp-mat { display: grid; grid-template-columns: repeat(4, 28px); grid-auto-rows: 28px; gap: 2px; align-self: center; cursor: crosshair; outline: none; touch-action: none; user-select: none; }
#klineCompare .kcmp-mat:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
#klineCompare .kcmp-mcell { box-sizing: border-box; border-radius: 3px; background: var(--card2); border: 1px solid var(--line-soft); }
#klineCompare .kcmp-mcell.is-on { background: var(--accent-bg); border-color: var(--accent); }
#klineCompare .kcmp-pop-ro { font-size: 0.7rem; color: var(--fg); font-family: var(--font-num); font-variant-numeric: tabular-nums; text-align: center; }
#klineCompare .kcmp-pop-hint { font-size: 0.65rem; line-height: 1.4; color: var(--dim); text-align: center; }

/* ---- 排序、翻页与状态 ---- */
#klineCompare .kcmp-sort { display: inline-flex; align-items: center; gap: 4px; font-size: 0.72rem; color: var(--dim); white-space: nowrap; }
#klineCompare .kcmp-sort select { background: var(--card2); border: 1px solid var(--line-soft); border-radius: var(--radius-sm); color: var(--fg); font-family: inherit; font-size: 0.72rem; height: 24px; padding: 0 6px; cursor: pointer; }
#klineCompare .kcmp-sort select:hover { border-color: var(--accent); }
#klineCompare .kcmp-sort select:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
#klineCompare .kcmp-pager { display: inline-flex; align-items: center; gap: 4px; font-family: var(--font-num); font-variant-numeric: tabular-nums; font-size: 0.7rem; color: var(--dim); }
#klineCompare .kcmp-pgbtn { width: 22px; height: 22px; padding: 0; border-radius: var(--radius-sm); border: 1px solid var(--line-soft); background: var(--card2); color: var(--fg); display: inline-flex; align-items: center; justify-content: center; cursor: pointer; }
#klineCompare .kcmp-pgbtn:hover:not(:disabled) { border-color: var(--accent); color: var(--accent-ink); }
#klineCompare .kcmp-pgbtn:disabled { opacity: 0.35; cursor: not-allowed; }
#klineCompare .kcmp-status { margin-left: auto; font-size: 0.7rem; color: var(--dim); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 260px; }
#klineCompare .kcmp-status.is-warn { color: var(--warn-ink); }
#klineCompare .kcmp-x { background: transparent; border: 1px solid transparent; border-radius: var(--radius-sm); color: var(--dim); font-size: 0.96rem; line-height: 1; padding: 3px 7px; cursor: pointer; flex: 0 0 auto; }
#klineCompare .kcmp-x:hover { background: var(--card2); border-color: var(--line); color: var(--fg-strong); }

/* ---- 主体与 1..4 列自适应网格 ---- */
#klineCompare .kcmp-body { flex: 1 1 auto; min-height: 0; overflow: auto; padding: 8px; box-sizing: border-box; display: flex; flex-direction: column; }
#klineCompare .kcmp-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); grid-auto-rows: minmax(168px, 1fr); gap: 8px; flex: 1 1 auto; min-height: 0; box-sizing: border-box; }
#klineCompare .kcmp-grid[data-cols="1"] { grid-template-columns: minmax(0, 1fr); }
#klineCompare .kcmp-grid[data-cols="2"] { grid-template-columns: repeat(2, minmax(0, 1fr)); }
#klineCompare .kcmp-grid[data-cols="3"] { grid-template-columns: repeat(3, minmax(0, 1fr)); }
#klineCompare .kcmp-grid[data-cols="4"] { grid-template-columns: repeat(4, minmax(0, 1fr)); }
#klineCompare .kcmp-grid[data-cols="4"] .kcmp-code { display: none; }
@media (max-width: 960px) { #klineCompare .kcmp-grid[data-cols="4"] { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 760px) { #klineCompare .kcmp-grid[data-cols="3"], #klineCompare .kcmp-grid[data-cols="4"] { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 520px) { #klineCompare .kcmp-grid[data-cols="2"], #klineCompare .kcmp-grid[data-cols="3"], #klineCompare .kcmp-grid[data-cols="4"] { grid-template-columns: minmax(0, 1fr); } }

/* ---- 精致单格卡片 ---- */
#klineCompare .kcmp-cell { position: relative; background: var(--card); border: 1px solid var(--line-soft); border-radius: var(--radius-md); box-shadow: var(--shadow-card); min-width: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; box-sizing: border-box; transition: border-color 120ms ease; }
#klineCompare .kcmp-cell:hover { border-color: color-mix(in srgb, var(--accent) 48%, var(--line)); }
#klineCompare .kcmp-cell.is-risk { box-shadow: var(--shadow-card), inset 2px 0 0 var(--danger-solid); }
#klineCompare .kcmp-cell.is-dragging { opacity: 0.42; }
#klineCompare .kcmp-cell.is-drop { outline: 2px dashed var(--accent); outline-offset: -2px; }
#klineCompare .kcmp-hd { flex: 0 0 28px; height: 28px; display: flex; align-items: center; padding: 0 7px; border-bottom: 1px solid var(--line-soft); cursor: grab; user-select: none; min-width: 0; }
#klineCompare .kcmp-hd-top { display: flex; align-items: center; justify-content: space-between; gap: 5px; width: 100%; min-width: 0; }
#klineCompare .kcmp-id { display: inline-flex; align-items: center; gap: 5px; min-width: 0; overflow: hidden; }
#klineCompare .kcmp-name { color: var(--fg-strong); font-weight: 600; font-size: 0.78rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: pointer; }
#klineCompare .kcmp-name:hover { color: var(--accent-ink); }
#klineCompare .kcmp-code { color: var(--dim); font-family: var(--font-mono); font-size: 0.65rem; white-space: nowrap; flex: 0 0 auto; }
#klineCompare .kcmp-badge { padding: 0 5px; border-radius: var(--radius-sm); font-size: 0.63rem; font-weight: 600; background: var(--card2); color: var(--fg); flex: 0 0 auto; white-space: nowrap; }
#klineCompare .kcmp-badge.is-bad { background: var(--danger-bg); color: var(--danger-ink); }
#klineCompare .kcmp-badge[hidden] { display: none; }
#klineCompare .kcmp-open:empty { display: inline-block; }
#klineCompare .kcmp-quote { display: inline-flex; align-items: center; gap: 5px; flex: 0 0 auto; white-space: nowrap; font-family: var(--font-num); font-variant-numeric: tabular-nums; }
#klineCompare .kcmp-px { color: var(--fg-strong); font-weight: 600; font-size: 0.76rem; }
#klineCompare .kcmp-pct { font-size: 0.67rem; font-weight: 600; padding: 0 5px; border-radius: var(--radius-pill); background: var(--card2); color: var(--dim); }
#klineCompare .kcmp-px.kcmp-up { color: var(--up-ink); }
#klineCompare .kcmp-px.kcmp-down { color: var(--down-ink); }
#klineCompare .kcmp-pct.kcmp-up { background: var(--up-bg); color: var(--up-ink); }
#klineCompare .kcmp-pct.kcmp-down { background: var(--down-bg); color: var(--down-ink); }

/* ---- 画布、浮层读数、游标与消息 ---- */
#klineCompare .kcmp-plot { position: relative; flex: 1 1 auto; min-height: 120px; width: 100%; background: var(--bg); overflow: hidden; cursor: crosshair; }
#klineCompare .kcmp-plot.is-drag { cursor: grabbing; }
#klineCompare .kcmp-cv { position: absolute; inset: 0; display: block; width: 100%; height: 100%; }
#klineCompare .kcmp-cur { position: absolute; top: 0; bottom: 0; left: 0; width: 1px; background: var(--fg); opacity: 0.48; pointer-events: none; display: none; }
#klineCompare .kcmp-cell.is-cur .kcmp-cur { display: block; }
#klineCompare .kcmp-ro { display: flex; align-items: baseline; gap: 5px; font-family: var(--font-mono); font-variant-numeric: tabular-nums; font-size: 0.63rem; line-height: 1.35; color: var(--dim); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
#klineCompare .kcmp-ro b { color: var(--fg); font-weight: 600; }
#klineCompare .kcmp-ro-float { position: absolute; top: 3px; right: 4px; max-width: calc(100% - 42px); padding: 1px 5px; border-radius: var(--radius-sm); background: color-mix(in srgb, var(--bg) 76%, transparent); pointer-events: none; z-index: 2; justify-content: flex-end; }
#klineCompare .kcmp-ro-float:empty { display: none; }
#klineCompare .kcmp-msg { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; padding: 10px; text-align: center; font-size: 0.72rem; line-height: 1.5; color: var(--dim); background: color-mix(in srgb, var(--bg) 88%, transparent); pointer-events: none; box-sizing: border-box; }
#klineCompare .kcmp-msg[hidden] { display: none; }
#klineCompare .kcmp-msg.is-err { color: var(--danger-ink); }
#klineCompare .kcmp-msg.is-warn { color: var(--warn-ink); }
#klineCompare .kcmp-msg-btn { pointer-events: auto; height: 22px; padding: 0 8px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--card2); color: var(--fg); font-size: 0.68rem; cursor: pointer; }
#klineCompare .kcmp-msg-btn:hover { border-color: var(--accent); color: var(--accent-ink); }
#klineCompare .kcmp-empty { grid-column: 1 / -1; padding: 40px 16px; text-align: center; color: var(--dim); font-size: 0.84rem; }
#klineCompare .kcmp-note { margin-top: 6px; font-size: 0.7rem; color: var(--warn-ink); }
#klineCompare .kcmp-note[hidden] { display: none; }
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
