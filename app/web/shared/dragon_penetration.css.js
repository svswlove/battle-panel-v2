// 多指数龙队穿透率 · 共享样式模块（零裸色值、零硬编码时长、零滚动条覆写）
import { ensureCss } from './dom.js';
export const DP_STYLE_ID = 'shared-dragon-penetration-css';

export const DP_CSS = `
.dp-root { --dp-gap: 10px; --dp-pad: 12px; --dp-surface: var(--card); --dp-surface-2: var(--card2); --dp-surface-3: var(--card3); --dp-border: var(--line); --dp-border-soft: var(--line-soft); --dp-sh-accent: var(--cyan-300); --dp-alt-accent: var(--chart-3, var(--purple-300)); --dp-idx-accent: var(--chart-2, var(--mf-orange)); --dp-quad-1: var(--chart-1, var(--accent)); --dp-quad-2: var(--cyan-300); --dp-quad-3: var(--chart-3, var(--purple-300)); --dp-quad-4: var(--chart-2, var(--mf-orange)); --dp-brush-fill: color-mix(in srgb, var(--accent) 20%, transparent); display: flex; flex-direction: column; gap: var(--dp-gap); color: var(--fg); font-family: var(--font-ui); }
.dp-root [hidden] { display: none; }
.dp-idx-strip { display: grid; grid-template-columns: repeat(7, minmax(112px, 1fr)); gap: 8px; }
.dp-idx-pill { position: relative; display: flex; flex-direction: column; gap: 4px; padding: 9px 10px; border-radius: var(--radius-md); border: 1px solid var(--dp-border); background: var(--dp-surface); color: var(--fg); text-align: left; cursor: pointer; transition: border-color var(--fx-fast) var(--ease-standard), background-color var(--fx-fast) var(--ease-standard), transform var(--fx-fast) var(--ease-standard), box-shadow var(--fx-fast) var(--ease-standard); }
.dp-idx-pill:hover { border-color: var(--border-active); background: var(--dp-surface-2); }
.dp-idx-pill:active, .dp-btn:active, .dp-zoom-reset:active, .dp-mcard-drill:active, .dp-modal-close:active, .dp-modal-nav-btn:active, .dp-pin-pill:active { transform: translateY(1px); }
.dp-idx-pill:focus-visible, .dp-btn:focus-visible, .dp-zoom-reset:focus-visible, .dp-mcard-drill:focus-visible, .dp-modal-close:focus-visible, .dp-modal-nav-btn:focus-visible, .dp-pin-pill:focus-visible { outline: none; box-shadow: var(--focus-ring); }
.dp-idx-pill[aria-selected="true"] { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, var(--dp-surface)); box-shadow: var(--shadow-card); }
.dp-idx-hd { display: flex; align-items: center; justify-content: space-between; gap: 4px; }
.dp-idx-name, .dp-mcard-name { font-size: 13px; font-weight: 700; color: var(--fg-strong); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dp-grade { font-size: 11px; line-height: 1.2; padding: 1px 5px; border-radius: var(--radius-pill); font-weight: 600; white-space: nowrap; flex-shrink: 0; }
.dp-grade-a { background: var(--accent-bg); color: var(--accent-ink); }
.dp-grade-b { background: color-mix(in srgb, var(--cyan-300) 16%, transparent); color: var(--cyan-300); }
.dp-grade-c { background: var(--warn-bg); color: var(--warn-ink); }
.dp-idx-val { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; font-family: var(--font-num); font-variant-numeric: tabular-nums; }
.dp-idx-pen { font-size: 17px; font-weight: 700; color: var(--fg-strong); }
.dp-idx-chg, .dp-mr-chg { font-size: 11px; font-weight: 600; }
.dp-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 12px; padding: 8px 12px; border-radius: var(--radius-md); border: 1px solid var(--dp-border); background: var(--dp-surface); }
.dp-tb-group { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.dp-tb-lbl { font-size: 11px; color: var(--dim); margin-right: 2px; }
.dp-seg { display: inline-flex; padding: 2px; border-radius: var(--radius-pill); background: var(--dp-surface-2); border: 1px solid var(--dp-border-soft); gap: 2px; }
.dp-btn { display: inline-flex; align-items: center; gap: 4px; padding: 4px 10px; border-radius: var(--radius-pill); border: 1px solid transparent; background: transparent; color: var(--dim); font-size: 12px; font-weight: 500; cursor: pointer; white-space: nowrap; transition: background-color var(--fx-fast) var(--ease-standard), color var(--fx-fast) var(--ease-standard), border-color var(--fx-fast) var(--ease-standard), transform var(--fx-fast) var(--ease-standard); }
.dp-btn:hover { color: var(--fg-strong); background: color-mix(in srgb, var(--fg) 6%, transparent); }
.dp-btn.is-active, .dp-btn[aria-pressed="true"] { background: var(--accent-bg); color: var(--accent-ink); border-color: color-mix(in srgb, var(--accent) 40%, transparent); font-weight: 600; }
.dp-btn-outline { border-color: var(--dp-border); background: var(--dp-surface-2); color: var(--fg); }
.dp-btn-outline:hover { border-color: var(--border-active); background: var(--dp-surface-3); }
.dp-btn-primary { border-color: var(--accent); background: var(--accent-bg); color: var(--accent-ink); font-weight: 600; }
.dp-btn-primary:hover { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 22%, var(--dp-surface)); color: var(--accent-ink); }
.dp-btn:disabled { opacity: 0.55; cursor: not-allowed; }
.dp-btn-xs { padding: 2px 7px; font-size: 11px; }
.dp-zoom-pill { display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px 3px 10px; border-radius: var(--radius-pill); background: color-mix(in srgb, var(--accent) 14%, var(--dp-surface-2)); border: 1px solid color-mix(in srgb, var(--accent) 42%, transparent); color: var(--accent-ink); font-size: 11px; font-family: var(--font-num); font-variant-numeric: tabular-nums; white-space: nowrap; }
.dp-zoom-reset { padding: 1px 6px; border-radius: var(--radius-pill); border: 1px solid color-mix(in srgb, var(--accent) 40%, transparent); background: var(--dp-surface); color: var(--fg-strong); font-size: 11px; cursor: pointer; transition: background-color var(--fx-fast) var(--ease-standard), border-color var(--fx-fast) var(--ease-standard), transform var(--fx-fast) var(--ease-standard); }
.dp-zoom-reset:hover { border-color: var(--accent); background: var(--accent-bg); color: var(--accent-ink); }
.dp-meta-note { font-size: 11px; color: var(--dim); display: inline-flex; align-items: center; gap: 6px; }
.dp-meta-tag { padding: 2px 7px; border-radius: var(--radius-pill); background: var(--dp-surface-2); border: 1px solid var(--dp-border-soft); color: var(--fg); font-family: var(--font-num); font-size: 11px; white-space: nowrap; }
.dp-hover-date { display: inline-flex; align-items: center; min-width: 82px; justify-content: center; padding: 2px 8px; border-radius: var(--radius-pill); background: var(--accent-bg); border: 1px solid color-mix(in srgb, var(--accent) 42%, transparent); color: var(--accent-ink); font-family: var(--font-num); font-variant-numeric: tabular-nums; font-size: 11px; font-weight: 700; white-space: nowrap; }
.dp-matrix-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--dp-gap); align-items: stretch; }
.dp-mcard { display: flex; flex-direction: column; gap: 4px; padding: 9px 10px 8px; border-radius: var(--radius-md); border: 1px solid var(--dp-border); background: var(--dp-surface); box-shadow: var(--shadow-card); min-width: 0; transition: border-color var(--fx-fast) var(--ease-standard), box-shadow var(--fx-fast) var(--ease-standard), background-color var(--fx-fast) var(--ease-standard); }
.dp-mcard:hover { border-color: var(--border-active); }
.dp-mcard.is-selected { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 5%, var(--dp-surface)); }
.dp-mcard-hd { display: flex; align-items: center; justify-content: space-between; gap: 6px; cursor: pointer; min-width: 0; }
.dp-mcard-title { display: inline-flex; align-items: center; gap: 5px; min-width: 0; }
.dp-mcard-acts { display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; }
.dp-mcard-hdate { font-family: var(--font-num); font-variant-numeric: tabular-nums; font-size: 11px; font-weight: 600; color: var(--accent-ink); padding: 1px 6px; border-radius: var(--radius-pill); background: var(--accent-bg); white-space: nowrap; }
.dp-mcard-drill { padding: 2px 8px; border-radius: var(--radius-pill); border: 1px solid var(--dp-border-soft); background: var(--dp-surface-2); color: var(--dim); font-size: 11px; font-weight: 500; cursor: pointer; white-space: nowrap; flex-shrink: 0; transition: color var(--fx-fast) var(--ease-standard), border-color var(--fx-fast) var(--ease-standard), background-color var(--fx-fast) var(--ease-standard), transform var(--fx-fast) var(--ease-standard); }
.dp-mcard-drill:hover { color: var(--accent-ink); border-color: color-mix(in srgb, var(--accent) 45%, transparent); background: var(--accent-bg); }
.dp-mcard-readout { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; min-height: 20px; font-family: var(--font-num); font-variant-numeric: tabular-nums; font-size: 11px; color: var(--dim); cursor: pointer; white-space: nowrap; overflow: hidden; }
.dp-mr-left { display: inline-flex; align-items: baseline; gap: 5px; min-width: 0; }
.dp-mr-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; align-self: center; }
.dp-mr-dot-pen { background: var(--accent); }
.dp-mr-tag { font-family: var(--font-ui); font-size: 11px; font-weight: 500; color: var(--dim); margin-right: 2px; }
.dp-mr-pen { font-size: 15px; font-weight: 700; color: var(--fg-strong); }
.dp-mr-right { display: inline-flex; align-items: baseline; gap: 6px; color: var(--dim); flex-shrink: 0; }
.dp-mr-idx { color: var(--dp-idx-accent); font-weight: 600; }
.dp-mr-date { font-size: 11px; color: var(--dim); }
.dp-mr-anchor { font-size: 11px; padding: 0 4px; border-radius: var(--radius-sm); background: var(--warn-bg); color: var(--warn-ink); }
.dp-mcard-overview { grid-column: span 2; display: flex; flex-direction: column; justify-content: space-between; gap: 8px; padding: 10px 12px; border-radius: var(--radius-md); border: 1px solid var(--dp-border); background: var(--dp-surface); box-shadow: var(--shadow-card); min-width: 0; }
.dp-ov-top { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 10px; align-items: start; }
.dp-ov-block { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.dp-ov-hd { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 12px; font-weight: 700; color: var(--fg-strong); white-space: nowrap; min-width: 0; }
.dp-ov-hd > span:first-child { flex-shrink: 0; }
.dp-ov-hd > span:last-child { overflow: hidden; text-overflow: ellipsis; }
.dp-ov-quad-mini { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 5px; }
.dp-ov-quad-cell { display: flex; align-items: center; justify-content: space-between; gap: 4px; padding: 4px 6px; border-radius: var(--radius-sm); background: var(--dp-surface-2); border: 1px solid var(--dp-border-soft); font-size: 11px; font-family: var(--font-num); white-space: nowrap; min-width: 0; overflow: hidden; }
.dp-ov-q-left, .dp-ov-q-right { display: inline-flex; align-items: center; gap: 3px; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.dp-ov-q-left { flex-shrink: 0; }
.dp-ov-sentinel { display: flex; flex-direction: column; gap: 5px; }
.dp-surge-list, .dp-intra-tl { display: flex; flex-direction: column; gap: 4px; }
.dp-surge-item { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 4px 7px; border-radius: var(--radius-sm); background: color-mix(in srgb, var(--warn) 10%, var(--dp-surface-2)); border: 1px solid color-mix(in srgb, var(--warn) 32%, transparent); font-size: 11px; font-family: var(--font-num); cursor: pointer; min-width: 0; transition: border-color var(--fx-fast) var(--ease-standard), background-color var(--fx-fast) var(--ease-standard); }
.dp-surge-item:hover { border-color: var(--warn); background: color-mix(in srgb, var(--warn) 16%, var(--dp-surface-2)); }
.dp-surge-item.is-high { background: color-mix(in srgb, var(--up) 10%, var(--dp-surface-2)); border-color: color-mix(in srgb, var(--up) 38%, transparent); }
.dp-surge-item.is-high:hover { border-color: var(--up); background: color-mix(in srgb, var(--up) 16%, var(--dp-surface-2)); }
.dp-surge-item-full { flex-direction: column; align-items: stretch; gap: 3px; padding: 6px 8px; cursor: default; }
.dp-surge-row-top, .dp-surge-row-sub { display: flex; align-items: center; justify-content: space-between; gap: 6px; min-width: 0; }
.dp-surge-row-sub { font-size: 11px; color: var(--dim); }
.dp-surge-main { display: inline-flex; align-items: center; gap: 5px; min-width: 0; overflow: hidden; white-space: nowrap; }
.dp-surge-tag { color: var(--fg); overflow: hidden; text-overflow: ellipsis; }
.dp-surge-badge { padding: 0 4px; border-radius: var(--radius-sm); background: var(--warn-bg); color: var(--warn-ink); font-size: 11px; font-weight: 700; flex-shrink: 0; }
.dp-surge-badge.is-high, .dp-intra-pill.is-protect { background: color-mix(in srgb, var(--up) 18%, transparent); color: var(--up); }
.dp-surge-meta { display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0; white-space: nowrap; }
.dp-surge-etf { color: var(--accent-ink); cursor: pointer; white-space: nowrap; flex-shrink: 0; }
.dp-surge-etf:hover { text-decoration: underline; }
.dp-ov-tips { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; padding-top: 7px; border-top: 1px dashed var(--dp-border-soft); font-size: 11px; color: var(--dim); }
.dp-kbd { display: inline-flex; align-items: center; padding: 1px 5px; border-radius: var(--radius-sm); border: 1px solid var(--dp-border); background: var(--dp-surface-2); color: var(--fg-strong); font-family: var(--font-num); font-size: 11px; font-weight: 600; margin-right: 3px; }
.dp-svg-wrap { position: relative; width: 100%; user-select: none; cursor: grab; touch-action: none; }
.dp-svg-wrap.is-panning { cursor: grabbing; }
.dp-svg-wrap.is-brushing, .dp-svg-wrap-intra { cursor: crosshair; }
.dp-svg { display: block; width: 100%; height: auto; overflow: visible; }
.dp-svg [hidden] { display: none; }
.dp-align-base { stroke: var(--line); stroke-width: 1; stroke-dasharray: 2 3; opacity: 0.72; pointer-events: none; }
.dp-align-origin { fill: var(--card); stroke: var(--fg-strong); stroke-width: 1.4; pointer-events: none; }
.dp-brush-rect { fill: var(--dp-brush-fill); pointer-events: none; }
.dp-brush-rect.is-zoom-out { fill: color-mix(in srgb, var(--warn) 18%, transparent); }
.dp-brush-edge { stroke: var(--accent); stroke-width: 1.4; pointer-events: none; }
.dp-brush-edge.is-zoom-out { stroke: var(--warn); }
.dp-brush-badge { position: absolute; top: 4px; left: 50%; transform: translateX(-50%); z-index: 50; padding: 2px 8px; border-radius: var(--radius-pill); border: 1px solid color-mix(in srgb, var(--accent) 50%, transparent); background: var(--surface-glass); backdrop-filter: var(--pop-blur); box-shadow: var(--shadow-pop); color: var(--accent-ink); font-family: var(--font-num); font-size: 11px; font-weight: 600; white-space: nowrap; pointer-events: none; }
.dp-brush-badge.is-zoom-out { border-color: color-mix(in srgb, var(--warn) 50%, transparent); color: var(--warn-ink); }
.dp-kpis { display: grid; grid-template-columns: repeat(6, minmax(120px, 1fr)); gap: 7px; }
.dp-kpi { display: flex; flex-direction: column; gap: 2px; padding: 7px 10px; border-radius: var(--radius-sm); border: 1px solid var(--dp-border-soft); background: var(--dp-surface-2); }
.dp-kpi-k { font-size: 11px; color: var(--dim); display: flex; align-items: center; justify-content: space-between; gap: 4px; white-space: nowrap; }
.dp-kpi-v { font-size: 16.5px; font-weight: 700; color: var(--fg-strong); font-family: var(--font-num); font-variant-numeric: tabular-nums; line-height: 1.22; }
.dp-kpi-v-sm { font-size: 13.5px; }
.dp-kpi-sub { font-size: 11px; color: var(--dim); font-family: var(--font-num); font-variant-numeric: tabular-nums; line-height: 1.3; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dp-card { border-radius: var(--radius-md); border: 1px solid var(--dp-border); background: var(--dp-surface); padding: var(--dp-pad); box-shadow: var(--shadow-card); }
.dp-card-hd { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; }
.dp-card-title { font-size: 13px; font-weight: 700; color: var(--fg-strong); display: inline-flex; align-items: center; gap: 6px; }
.dp-card-sub { font-size: 11px; color: var(--dim); }
.dp-legend { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; font-size: 11px; color: var(--dim); }
.dp-leg-item { display: inline-flex; align-items: center; gap: 5px; }
.dp-leg-line { width: 14px; height: 2px; border-radius: 1px; display: inline-block; }
.dp-leg-dashed { width: 14px; height: 0; border-top: 2px dashed var(--dp-sh-accent); display: inline-block; }
.dp-leg-dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; }
.dp-c-banner { margin-top: 6px; padding: 6px 10px; border-radius: var(--radius-sm); background: var(--warn-bg); color: var(--warn-ink); font-size: 11px; line-height: 1.45; }
.dp-tooltip { position: absolute; top: 10px; left: 10px; z-index: 40; min-width: 196px; max-width: 260px; padding: 8px 10px; border-radius: var(--radius-sm); border: 1px solid var(--dp-border); background: var(--surface-glass); backdrop-filter: var(--pop-blur); box-shadow: var(--shadow-pop); color: var(--fg); font-size: 11px; pointer-events: none; transition: opacity var(--fx-fast) var(--ease-standard); }
.dp-tip-dt { font-weight: 700; color: var(--fg-strong); font-family: var(--font-num); margin-bottom: 4px; display: flex; align-items: center; justify-content: space-between; gap: 8px; white-space: nowrap; }
.dp-tip-date, .dp-tip-k, .dp-tip-v, .dp-intra-banner-chip { white-space: nowrap; }
.dp-tip-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; line-height: 1.5; font-family: var(--font-num); font-variant-numeric: tabular-nums; }
.dp-tip-k { color: var(--dim); } .dp-tip-v { color: var(--fg-strong); font-weight: 600; }
.dp-quad-bar { display: flex; width: 100%; height: 12px; border-radius: var(--radius-pill); overflow: hidden; background: var(--dp-surface-2); border: 1px solid var(--dp-border-soft); margin-bottom: 8px; }
.dp-quad-seg { height: 100%; }
.dp-quad-seg-0 { background: var(--dp-quad-1); } .dp-quad-seg-1 { background: var(--dp-quad-2); } .dp-quad-seg-2 { background: var(--dp-quad-3); } .dp-quad-seg-3 { background: var(--dp-quad-4); }
.dp-quad-grid { display: grid; grid-template-columns: repeat(4, minmax(120px, 1fr)); gap: 7px; }
.dp-quad-item { padding: 6px 9px; border-radius: var(--radius-sm); background: var(--dp-surface-2); border: 1px solid var(--dp-border-soft); display: flex; flex-direction: column; gap: 2px; }
.dp-quad-hd { display: flex; align-items: center; justify-content: space-between; font-size: 12px; font-weight: 600; color: var(--fg-strong); }
.dp-quad-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; margin-right: 5px; flex-shrink: 0; }
.dp-quad-meta { font-size: 11px; color: var(--dim); font-family: var(--font-num); display: flex; justify-content: space-between; gap: 6px; }
.dp-bottom { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr); gap: var(--dp-gap); align-items: start; }
.dp-tbl-wrap { width: 100%; overflow-x: auto; }
.dp-tbl { width: 100%; border-collapse: collapse; font-size: 12px; }
.dp-tbl th { text-align: left; font-weight: 600; color: var(--dim); background: var(--table-head-bg); padding: 6px 8px; border-bottom: 1px solid var(--dp-border); white-space: nowrap; }
.dp-tbl td { padding: 6px 8px; border-bottom: 1px solid var(--dp-border-soft); vertical-align: middle; }
.dp-tbl tbody tr:hover { background: var(--row-hover); }
.dp-tbl .n { text-align: right; font-family: var(--font-num); font-variant-numeric: tabular-nums; white-space: nowrap; }
.dp-klink { color: var(--fg-strong); cursor: pointer; font-weight: 600; border-bottom: 1px dashed color-mix(in srgb, var(--accent) 55%, transparent); transition: color var(--fx-fast) var(--ease-standard); }
.dp-klink:hover { color: var(--accent); }
.dp-code { display: inline-block; margin-left: 5px; font-size: 11px; font-family: var(--font-mono); color: var(--dim); }
.dp-ex { font-size: 11px; padding: 1px 5px; border-radius: var(--radius-sm); background: var(--dp-surface-2); color: var(--dim); border: 1px solid var(--dp-border-soft); }
.dp-note-cell { font-size: 11px; color: var(--dim); max-width: 180px; }
.dp-side-stack { display: flex; flex-direction: column; gap: var(--dp-gap); }
.dp-watch-list, .dp-anom-list, .dp-excl-list, .dp-gov-list { display: flex; flex-direction: column; gap: 6px; }
.dp-watch-item { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 9px; border-radius: var(--radius-sm); background: var(--dp-surface-2); border: 1px solid var(--dp-border-soft); font-size: 12px; }
.dp-anom-item { padding: 7px 9px; border-radius: var(--radius-sm); background: color-mix(in srgb, var(--warn) 10%, var(--dp-surface-2)); border: 1px solid color-mix(in srgb, var(--warn) 35%, transparent); font-size: 12px; line-height: 1.45; }
.dp-excl-item { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; padding: 5px 8px; border-radius: var(--radius-sm); background: var(--dp-surface-2); font-size: 11px; }
.dp-gov-meta { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; margin-bottom: 8px; }
.dp-gov-kv { padding: 6px 8px; border-radius: var(--radius-sm); background: var(--dp-surface-2); border: 1px solid var(--dp-border-soft); font-size: 11px; }
.dp-gov-kv b { display: block; margin-top: 2px; color: var(--fg-strong); font-family: var(--font-num); }
.dp-gov-note { font-size: 11px; color: var(--dim); line-height: 1.5; padding-left: 14px; margin: 4px 0 0; }
.dp-sub-hd { font-size: 11px; font-weight: 700; color: var(--dim); margin: 8px 0 5px; letter-spacing: 0.02em; }
.dp-up { color: var(--up); } .dp-down { color: var(--down); } .dp-warn { color: var(--warn-ink); } .dp-dim { color: var(--dim); }
.dp-empty { padding: 20px 18px; border-radius: var(--radius-md); border: 1px dashed var(--dp-border); background: var(--dp-surface); display: flex; flex-direction: column; gap: 8px; }
.dp-empty-title { font-size: 14px; font-weight: 700; color: var(--fg-strong); }
.dp-empty-desc { font-size: 12px; color: var(--dim); line-height: 1.55; }
.dp-empty-acts { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.dp-empty-err { font-size: 12px; color: var(--danger-ink); background: var(--danger-bg); border: 1px solid color-mix(in srgb, var(--danger) 42%, transparent); border-radius: var(--radius-sm); padding: 6px 10px; line-height: 1.45; }
.dp-empty-hint { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 11px; color: var(--dim); }
.dp-cmd { display: inline-block; padding: 2px 7px; border-radius: var(--radius-sm); background: var(--dp-surface-2); border: 1px solid var(--dp-border-soft); font-family: var(--font-mono); font-size: 11px; color: var(--dim); }
@media (max-width: 1200px) { .dp-idx-strip { grid-template-columns: repeat(4, minmax(120px, 1fr)); } .dp-kpis { grid-template-columns: repeat(3, minmax(140px, 1fr)); } .dp-bottom { grid-template-columns: 1fr; } }
@media (max-width: 1180px) { .dp-matrix-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } .dp-mcard-overview { grid-column: span 1; } .dp-ov-top { grid-template-columns: 1fr; } }
@media (max-width: 760px) { .dp-matrix-grid { grid-template-columns: 1fr; } .dp-mcard-overview { grid-column: span 1; } .dp-idx-strip { grid-template-columns: repeat(2, minmax(120px, 1fr)); } .dp-kpis { grid-template-columns: repeat(2, minmax(120px, 1fr)); } .dp-quad-grid { grid-template-columns: repeat(2, minmax(110px, 1fr)); } }
.dp-seg-mode { border-color: color-mix(in srgb, var(--accent) 42%, var(--dp-border)); }
.dp-grid-line { stroke: var(--line-soft); stroke-width: 1; stroke-dasharray: 2 3; }
.dp-axis-lbl { fill: var(--dim); font-size: 11px; font-family: var(--font-num); }
.dp-cross-x { stroke: var(--dim); stroke-width: 1; stroke-dasharray: 3 3; pointer-events: none; }
.dp-cross-dot-l { fill: var(--chart-1, var(--accent)); stroke: var(--card); stroke-width: 1.4; pointer-events: none; }
.dp-cross-dot-r { fill: var(--dp-idx-accent, var(--chart-2)); stroke: var(--card); stroke-width: 1.2; pointer-events: none; }
.dp-intra-ev-name { flex-shrink: 0; font-weight: 700; color: var(--fg-strong); }
.dp-intra-banner { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 12px; border-radius: var(--radius-md); border: 1px solid color-mix(in srgb, var(--warn) 48%, var(--dp-border)); background: color-mix(in srgb, var(--warn) 11%, var(--dp-surface)); box-shadow: var(--shadow-card); font-size: 12px; font-family: var(--font-num); transition: border-color var(--fx-fast) var(--ease-standard), background-color var(--fx-fast) var(--ease-standard); }
.dp-intra-banner.is-protect { border-color: color-mix(in srgb, var(--up) 52%, var(--dp-border)); background: color-mix(in srgb, var(--up) 11%, var(--dp-surface)); }
.dp-intra-banner-main { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-width: 0; }
.dp-intra-banner-icon { font-size: 13px; line-height: 1; }
.dp-intra-banner-items { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 6px; color: var(--fg); }
.dp-intra-banner-acts { display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; }
.dp-intra-zero { stroke: var(--line); stroke-width: 1; stroke-dasharray: 3 3; opacity: 0.78; }
.dp-intra-midday { stroke: var(--line); stroke-width: 1; stroke-dasharray: 2 3; opacity: 0.65; }
.dp-intra-bar { fill: color-mix(in srgb, var(--accent) 26%, transparent); }
.dp-intra-bar.is-surge { fill: color-mix(in srgb, var(--warn) 78%, transparent); }
.dp-intra-bar.is-protect { fill: color-mix(in srgb, var(--up) 82%, transparent); }
.dp-intra-base { fill: none; stroke: var(--dim); stroke-width: 1; stroke-dasharray: 2 2; opacity: 0.72; pointer-events: none; }
.dp-intra-idx { fill: none; stroke: var(--chart-2, var(--warn)); stroke-width: 1.75; stroke-linejoin: round; stroke-linecap: round; pointer-events: none; }
.dp-intra-prem { fill: none; stroke: var(--chart-1, var(--accent)); stroke-width: 1.5; stroke-linejoin: round; stroke-linecap: round; opacity: 0.94; pointer-events: none; }
.dp-intra-pill { display: inline-flex; align-items: center; padding: 0 5px; border-radius: var(--radius-sm); background: var(--warn-bg); color: var(--warn-ink); font-size: 11px; font-weight: 700; white-space: nowrap; }
.dp-intra-etf-card { width: 100%; }
.dp-intra-set-btn { padding: 3px 7px; font-size: 11px; }
.dp-intra-live-dot { display: inline-block; width: 6px; height: 6px; border-radius: var(--radius-pill); background: var(--up); margin-right: 4px; vertical-align: middle; }
.dp-seg-lens { border-color: color-mix(in srgb, var(--cyan-300) 36%, var(--dp-border)); background: color-mix(in srgb, var(--cyan-300) 6%, var(--dp-surface-2)); }
.dp-mr-flow { font-weight: 600; }
.dp-kpi-price { color: var(--cyan-300); }
.dp-kpi-cost { color: var(--warn); }
.dp-flow-bar { pointer-events: none; transition: fill-opacity var(--fx-fast) var(--ease-standard), opacity var(--fx-fast) var(--ease-standard); }
.dp-flow-bar.dp-flow-up { fill: var(--up); }
.dp-flow-bar.dp-flow-dn { fill: var(--down); }
.dp-flow-bar.is-compact { fill-opacity: 0.38; }
.dp-flow-bar.is-surge { fill-opacity: 0.72; }
.dp-flow-bar.is-compact.is-surge { fill-opacity: 0.82; }
.dp-flow-bar.is-band-hit { fill-opacity: 0.92; stroke: var(--fg-strong); stroke-width: 0.6; }
.dp-chip-grid { stroke: var(--line-soft); stroke-width: 1; opacity: 0.55; pointer-events: none; }
.dp-chip-price-line { fill: none; stroke: var(--cyan-300); stroke-width: 1.9; stroke-linejoin: round; stroke-linecap: round; pointer-events: none; }
.dp-chip-cost-line { fill: none; stroke: var(--warn); stroke-width: 1.9; stroke-linejoin: round; stroke-linecap: round; pointer-events: none; }
.dp-chip-end-price { fill: var(--cyan-300); stroke: var(--card); stroke-width: 1.2; pointer-events: none; }
.dp-chip-end-cost { fill: var(--warn); stroke: var(--card); stroke-width: 1.2; pointer-events: none; }
.dp-chip-sep { stroke: var(--line-soft); stroke-width: 1; opacity: 0.45; pointer-events: none; }
.dp-chip-dot { fill: var(--up); fill-opacity: 0.26; stroke: none; pointer-events: none; transition: fill-opacity var(--fx-fast) var(--ease-standard), transform var(--fx-fast) var(--ease-standard); }
.dp-chip-dot.is-band-hit { fill-opacity: 0.88; stroke: var(--fg-strong); stroke-width: 1.4; transform-box: fill-box; transform-origin: center; transform: scale(1.32); }
.dp-chip-wall-hd { fill: var(--fg-strong); font-size: 11px; font-weight: 700; pointer-events: none; }
.dp-chip-wall-sub { fill: var(--dim); font-size: 11px; font-family: var(--font-num); pointer-events: none; }
.dp-chip-row { cursor: pointer; }
.dp-chip-hit { fill: transparent; }
.dp-chip-row:hover .dp-chip-hit, .dp-chip-row.is-hover .dp-chip-hit, .dp-chip-row:focus-visible .dp-chip-hit { fill: color-mix(in srgb, var(--accent) 10%, transparent); }
.dp-chip-row.is-pinned .dp-chip-hit { fill: color-mix(in srgb, var(--warn) 14%, transparent); }
.dp-chip-bar { fill: color-mix(in srgb, var(--cyan-300) 24%, var(--fg) 22%); transition: opacity var(--fx-fast) var(--ease-standard); }
.dp-chip-bar.is-peak { fill: var(--warn); }
.dp-chip-bar.is-current { fill: var(--cyan-300); }
.dp-chip-bar.is-peak.is-current { fill: var(--warn); stroke: var(--cyan-300); stroke-width: 1.5; }
.dp-chip-row.is-hover .dp-chip-bar { stroke: var(--fg-strong); stroke-width: 1.2; }
.dp-chip-row:focus-visible { outline: none; }
.dp-chip-row.is-pinned .dp-chip-bar, .dp-chip-row:focus-visible .dp-chip-bar { stroke: var(--fg-strong); stroke-width: 1.6; }
.dp-pin-pill { display: inline-flex; align-items: center; padding: 1px 8px; border-radius: var(--radius-pill); border: 1px solid color-mix(in srgb, var(--warn) 48%, transparent); background: var(--warn-bg); color: var(--warn-ink); font-family: var(--font-num); font-size: 11px; font-weight: 600; cursor: pointer; white-space: nowrap; transition: background-color var(--fx-fast) var(--ease-standard), border-color var(--fx-fast) var(--ease-standard); }
.dp-pin-pill:hover { border-color: var(--warn); background: color-mix(in srgb, var(--warn) 22%, transparent); }
.dp-chip-val { fill: var(--fg); font-size: 11px; font-family: var(--font-num); pointer-events: none; }
.dp-chip-val.is-peak { fill: var(--warn); font-weight: 700; }
.dp-chip-val.is-current { fill: var(--cyan-300); font-weight: 700; }
.dp-band-hl { fill: color-mix(in srgb, var(--warn) 14%, transparent); stroke: color-mix(in srgb, var(--warn) 45%, transparent); stroke-width: 1; pointer-events: none; }
.dp-cross-dot-price { fill: var(--cyan-300); stroke: var(--card); stroke-width: 1.4; pointer-events: none; }
.dp-cross-dot-cost { fill: var(--warn); stroke: var(--card); stroke-width: 1.2; pointer-events: none; }
.dp-leg-cost { width: 14px; height: 2px; border-radius: 1px; background: var(--warn); display: inline-block; }
.dp-leg-live { width: 14px; height: 0; border-top: 2px dashed var(--up); display: inline-block; }
.dp-leg-dot-soft { width: 7px; height: 7px; border-radius: 50%; background: var(--up); opacity: 0.45; display: inline-block; }
.dp-leg-pen { width: 14px; height: 8px; border-radius: 2px; background: color-mix(in srgb, var(--purple-300) 28%, transparent); border-top: 1.5px dashed var(--purple-300); display: inline-block; }
.dp-pen-area, .dp-chip-live { pointer-events: none; }
.dp-chip-live-line { stroke: var(--up); stroke-width: 1.35; stroke-dasharray: 4 3; opacity: 0.9; }
.dp-chip-live-bg { fill: color-mix(in srgb, var(--card) 92%, var(--up-bg)); stroke: color-mix(in srgb, var(--up) 52%, transparent); stroke-width: 1; }
.dp-chip-live-lbl { fill: var(--up-ink, var(--up)); font-size: 11px; font-weight: 700; font-family: var(--font-num); }
.dp-chip-bar.is-live { stroke: var(--up); stroke-width: 1.5; }
.dp-pen-line { fill: none; stroke: var(--purple-300); stroke-width: 1.3; stroke-dasharray: 3 2; opacity: 0.72; pointer-events: none; }
.dp-pen-tick { fill: var(--purple-300); font-size: 11px; font-family: var(--font-num); opacity: 0.78; pointer-events: none; }
.dp-modal-backdrop { position: fixed; inset: 0; z-index: var(--z-note-fab); display: flex; align-items: center; justify-content: center; padding: 14px; background: color-mix(in srgb, var(--bg) 62%, transparent); backdrop-filter: var(--pop-blur); }
.dp-modal { width: min(1260px, 94vw); max-height: 90vh; overflow-y: auto; display: flex; flex-direction: column; gap: 8px; padding: 12px 16px 14px; border-radius: var(--radius-md); border: 1px solid var(--border-active); background: var(--dp-surface); box-shadow: var(--shadow-pop); }
.dp-modal-top { display: flex; flex-wrap: nowrap; align-items: center; justify-content: space-between; gap: 8px; min-height: 30px; }
.dp-modal-tabs { display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0; }
.dp-modal-nav-btn { padding: 2px 7px; border-radius: var(--radius-pill); border: 1px solid var(--dp-border-soft); background: var(--dp-surface-2); color: var(--dim); font-size: 13px; font-weight: 700; cursor: pointer; transition: color var(--fx-fast) var(--ease-standard), background-color var(--fx-fast) var(--ease-standard); }
.dp-modal-nav-btn:hover { color: var(--fg-strong); background: var(--dp-surface-3); }
.dp-modal-acts { display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0; }
.dp-modal-close { display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 26px; border-radius: var(--radius-pill); border: 1px solid var(--dp-border); background: var(--dp-surface-2); color: var(--dim); font-size: 15px; line-height: 1; cursor: pointer; transition: color var(--fx-fast) var(--ease-standard), border-color var(--fx-fast) var(--ease-standard), background-color var(--fx-fast) var(--ease-standard); }
.dp-modal-close:hover { color: var(--fg-strong); border-color: var(--border-active); background: var(--dp-surface-3); }
.dp-modal .dp-kpis { gap: 0; border-radius: var(--radius-sm); border: 1px solid var(--dp-border-soft); background: var(--dp-surface-2); overflow: hidden; }
.dp-modal .dp-kpi { border: none; border-radius: 0; background: transparent; box-shadow: none; padding: 6px 10px; gap: 2px; border-left: 1px solid var(--dp-border-soft); min-width: 0; }
.dp-modal .dp-kpi:first-child { border-left: none; }
.dp-modal .dp-kpi-v { font-size: 16px; line-height: 1.2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; } .dp-modal .dp-kpi-v-sm { font-size: 13.5px; }
.dp-modal .dp-kpi-sub { font-size: 11px; line-height: 1.25; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dp-modal-chart { padding: 8px 10px 6px; box-shadow: none; } .dp-modal-chart .dp-card-hd { margin-bottom: 4px; }
html[data-userfx="off"] :is(.dp-idx-pill,.dp-btn,.dp-zoom-reset,.dp-mcard,.dp-mcard-drill,.dp-surge-item,.dp-tooltip,.dp-klink,.dp-intra-banner,.dp-flow-bar,.dp-chip-dot,.dp-chip-bar,.dp-pin-pill,.dp-modal-nav-btn,.dp-modal-close) { transition: none !important; animation: none !important; }
@media (prefers-reduced-motion: reduce) { :is(.dp-idx-pill,.dp-btn,.dp-zoom-reset,.dp-mcard,.dp-mcard-drill,.dp-surge-item,.dp-tooltip,.dp-klink,.dp-intra-banner,.dp-flow-bar,.dp-chip-dot,.dp-chip-bar,.dp-pin-pill,.dp-modal-nav-btn,.dp-modal-close) { transition: none !important; animation: none !important; } }`;

export function injectDragonPenetrationCss(doc) {
  const el = ensureCss(DP_STYLE_ID, DP_CSS, doc);
  if (el && el.textContent !== DP_CSS) el.textContent = DP_CSS;
}
