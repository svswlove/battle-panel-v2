// ============================================================================
// K-line v2 · Zero-Jump Fixed Frame & Material 3 Design-System Stylesheet
// ----------------------------------------------------------------------------
// 1. Scoped strictly under `#klineModal.klv2` + dedicated portal containers
//    (`#klv2-popover`, `#klv2-ctxmenu`, `#klv2-toast`, `#klv2-search`,
//     `#klv2-dialog`) to stay isolated from host shell styles.
// 2. 100% solid Material 3 surfaces & semantic tokens from `app/web/themes.css`
//    across dark / light / eyecare themes. Zero raw color literals.
// 3. Zero-Jump Fixed Frame: 100vw x 100vh, fixed 40px header, fixed 36px left
//    draw rail (14px collapsed), fixed 200px left list drawer, fixed 300px
//    right inspector drawer, and 0px-height floating inline HUD.
// ============================================================================

export const V2_CSS_ID = 'kline-v2-css';

const CSS = `
/* ---------------------------------------------------------------- Root Frame */
#klineModal.klv2{position:fixed;inset:0;width:100vw;height:100vh;max-width:100vw;max-height:100vh;margin:0;padding:0;gap:0;border:0;border-radius:0;z-index:100;display:none;flex-direction:column;align-items:stretch;justify-content:stretch;background:var(--bg);color:var(--fg);font-family:var(--font-ui);font-size:var(--d-font);line-height:1.45;overflow:hidden;box-sizing:border-box;color-scheme:dark}
#klv2-popover,.klv2-pop,#klv2-ctxmenu,.klv2-ctxmenu,#klv2-search,.klv2-search,#klv2-dialog,.klv2-dialog{color-scheme:dark}
html[data-theme="light"] #klineModal.klv2,html[data-theme="eyecare"] #klineModal.klv2,
html[data-theme="light"] #klv2-popover,html[data-theme="eyecare"] #klv2-popover,html[data-theme="light"] .klv2-pop,html[data-theme="eyecare"] .klv2-pop,
html[data-theme="light"] #klv2-ctxmenu,html[data-theme="eyecare"] #klv2-ctxmenu,html[data-theme="light"] .klv2-ctxmenu,html[data-theme="eyecare"] .klv2-ctxmenu,
html[data-theme="light"] #klv2-search,html[data-theme="eyecare"] #klv2-search,html[data-theme="light"] .klv2-search,html[data-theme="eyecare"] .klv2-search,
html[data-theme="light"] #klv2-dialog,html[data-theme="eyecare"] #klv2-dialog,html[data-theme="light"] .klv2-dialog,html[data-theme="eyecare"] .klv2-dialog{color-scheme:light}
#klineModal.klv2.is-embedded{position:relative;inset:auto;width:100%;height:100%;min-height:520px;max-width:none;max-height:none;z-index:1;border:var(--border-w) var(--border-style) var(--line-soft);border-radius:var(--radius-md)}
#klineModal.klv2 *,#klineModal.klv2 *::before,#klineModal.klv2 *::after,
#klv2-popover *,.klv2-pop *,#klv2-ctxmenu *,.klv2-ctxmenu *,#klv2-search *,.klv2-search *,#klv2-dialog *,.klv2-dialog *{box-sizing:border-box}
#klineModal.klv2 [hidden],#klv2-popover[hidden],.klv2-pop[hidden],#klv2-ctxmenu[hidden],.klv2-ctxmenu[hidden],#klv2-toast[hidden],.klv2-toast[hidden],#klv2-search[hidden],.klv2-search[hidden],#klv2-dialog[hidden],.klv2-dialog[hidden]{display:none !important}
/* Keep base button reset specific enough against shell rules while yielding to .klv2-* rules */
body #klineModal.klv2 button,#klv2-popover button,.klv2-pop button,#klv2-dialog button,.klv2-dialog button{background:transparent;color:inherit;border:0;border-radius:var(--radius-sm);padding:0;font-family:inherit;font-size:inherit;line-height:1.2;cursor:pointer}
#klineModal.klv2 button:focus-visible,#klv2-popover button:focus-visible,.klv2-pop button:focus-visible,#klv2-dialog button:focus-visible,.klv2-dialog button:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
#klineModal.klv2 button:disabled,#klv2-popover button:disabled,.klv2-pop button:disabled,#klv2-dialog button:disabled,.klv2-dialog button:disabled{opacity:.38;cursor:not-allowed}
#klineModal.klv2 .is-up{color:var(--up)}
#klineModal.klv2 .is-down{color:var(--down)}
#klineModal.klv2 .is-warn{color:var(--warn-ink)}
#klineModal.klv2 .is-danger{color:var(--danger-ink)}
#klineModal.klv2 .is-flat{color:var(--dim)}
#klineModal.klv2 .klv2-empty{padding:16px 8px;text-align:center;color:var(--dim);font-size:0.74rem}
/* Thin scrollbars */
#klineModal.klv2 .klv2-list-body::-webkit-scrollbar,#klineModal.klv2 .klv2-rbody::-webkit-scrollbar,#klineModal.klv2 .klv2-cmp-grid::-webkit-scrollbar,#klv2-popover::-webkit-scrollbar,#klv2-search .klv2-search-list::-webkit-scrollbar{width:5px;height:5px}
#klineModal.klv2 .klv2-list-body::-webkit-scrollbar-thumb,#klineModal.klv2 .klv2-rbody::-webkit-scrollbar-thumb,#klineModal.klv2 .klv2-cmp-grid::-webkit-scrollbar-thumb,#klv2-popover::-webkit-scrollbar-thumb,#klv2-search .klv2-search-list::-webkit-scrollbar-thumb{background:var(--line);border-radius:var(--radius-pill)}
#klineModal.klv2 .klv2-list-body::-webkit-scrollbar-thumb:hover,#klineModal.klv2 .klv2-rbody::-webkit-scrollbar-thumb:hover,#klineModal.klv2 .klv2-cmp-grid::-webkit-scrollbar-thumb:hover,#klv2-popover::-webkit-scrollbar-thumb:hover,#klv2-search .klv2-search-list::-webkit-scrollbar-thumb:hover{background:var(--dim)}

/* ----------------------------------------------------- Top 2px Progress Line */
#klineModal.klv2 .klv2-prog{position:absolute;left:0;right:0;top:0;height:2px;z-index:40;pointer-events:none;overflow:hidden;opacity:0;transition:opacity 120ms ease}
#klineModal.klv2 .klv2-prog::after{content:'';position:absolute;top:0;left:0;width:34%;height:100%;background:linear-gradient(90deg,transparent,var(--accent),var(--cyan-300),transparent);transform:translateX(-100%)}
#klineModal.klv2 .klv2-prog.is-busy{opacity:1}
#klineModal.klv2 .klv2-prog.is-busy::after{animation:klv2Scan 880ms cubic-bezier(.4,0,.2,1) infinite}
@keyframes klv2Scan{0%{transform:translateX(-100%)}100%{transform:translateX(380%)}}
@keyframes klv2Spin{to{transform:rotate(360deg)}}
@keyframes klv2Pop{from{opacity:.65;transform:translateY(3px)}to{opacity:1;transform:none}}
@keyframes klv2PaneIn{from{opacity:.01;transform:translateY(2px)}to{opacity:1;transform:none}}
@keyframes klv2DrawerIn{from{opacity:.01;transform:translateX(10px)}to{opacity:1;transform:none}}
@keyframes klv2VpSettle{0%{box-shadow:0 0 0 2px color-mix(in srgb,var(--accent) 34%,transparent)}100%{box-shadow:none}}

/* ----------------------------------------------------- Fixed 40px Top Header */
#klineModal.klv2 .klv2-head{position:relative;flex:0 0 40px;height:40px;display:flex;align-items:center;gap:8px;padding:0 10px;background:var(--card);border-bottom:1px solid var(--line-soft);white-space:nowrap;overflow:hidden;user-select:none;z-index:20}
#klineModal.klv2 .klv2-hgrp{display:inline-flex;align-items:center;gap:6px;flex:0 0 auto;min-width:0}
#klineModal.klv2 .klv2-hgrp.is-id{flex:0 1 auto}
#klineModal.klv2 .klv2-hsep{width:1px;height:16px;background:var(--line-soft);flex:0 0 auto}
#klineModal.klv2 .klv2-hspacer{flex:1 1 auto;min-width:4px}
#klineModal.klv2 .klv2-back{display:inline-flex;align-items:center;gap:4px;height:26px;padding:0 9px;border-radius:var(--radius-sm);color:var(--dim);font-size:0.74rem;font-weight:500;transition:background 120ms ease,color 120ms ease}
#klineModal.klv2 .klv2-back:hover{background:var(--card2);color:var(--fg-strong)}
#klineModal.klv2 .klv2-stock-btn{display:inline-flex;align-items:baseline;gap:5px;height:28px;padding:0 8px;border-radius:var(--radius-sm);min-width:0;transition:background 120ms ease}
#klineModal.klv2 .klv2-stock-btn:hover{background:var(--card2)}
#klineModal.klv2 .klv2-name{font-size:0.88rem;font-weight:700;color:var(--fg-strong);overflow:hidden;text-overflow:ellipsis;max-width:11em}
#klineModal.klv2 .klv2-code{font-family:var(--font-mono);font-size:0.7rem;color:var(--dim);font-variant-numeric:tabular-nums}
#klineModal.klv2 .klv2-caret{font-size:0.64rem;color:var(--dim)}
#klineModal.klv2 .klv2-quote{display:inline-flex;align-items:baseline;gap:6px;font-family:var(--font-num);font-variant-numeric:tabular-nums}
#klineModal.klv2 .klv2-price{font-size:0.9rem;font-weight:700;color:var(--fg-strong)}
#klineModal.klv2 .klv2-chg{font-size:0.72rem;font-weight:600;padding:1px 7px;border-radius:var(--radius-pill);background:var(--card2);color:var(--dim)}
#klineModal.klv2 .klv2-chg.is-up{background:var(--up-bg);color:var(--up-ink)}
#klineModal.klv2 .klv2-chg.is-down{background:var(--down-bg);color:var(--down-ink)}
#klineModal.klv2 .klv2-hist-pill{display:inline-flex;align-items:center;gap:5px;height:22px;padding:0 8px;border-radius:var(--radius-pill);background:var(--warn-bg);color:var(--warn-ink);border:1px solid color-mix(in srgb,var(--warn-solid) 42%,transparent);font-size:0.68rem;font-weight:600}
#klineModal.klv2 .klv2-hist-pill button{color:var(--warn-ink);text-decoration:underline;font-size:0.68rem}
#klineModal.klv2 .klv2-seg,#klv2-popover .klv2-seg,.klv2-pop .klv2-seg{display:inline-flex;align-items:center;gap:1px;padding:2px;height:26px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft)}
#klineModal.klv2 .klv2-seg-btn,#klv2-popover .klv2-seg-btn,.klv2-pop .klv2-seg-btn{display:inline-flex;align-items:center;justify-content:center;gap:2px;height:20px;padding:0 9px;border-radius:var(--radius-pill);font-size:0.72rem;color:var(--dim);transition:background 120ms ease,color 120ms ease}
#klineModal.klv2 .klv2-seg-btn:hover:not(:disabled),#klv2-popover .klv2-seg-btn:hover:not(:disabled),.klv2-pop .klv2-seg-btn:hover:not(:disabled){color:var(--fg-strong)}
#klineModal.klv2 .klv2-seg-btn.is-on,#klineModal.klv2 .klv2-seg-btn[aria-pressed="true"],
#klv2-popover .klv2-seg-btn.is-on,#klv2-popover .klv2-seg-btn[aria-pressed="true"],
.klv2-pop .klv2-seg-btn.is-on,.klv2-pop .klv2-seg-btn[aria-pressed="true"]{background:var(--accent-bg);color:var(--accent-ink);font-weight:600;box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 34%,transparent)}
@media (max-width:920px){#klineModal.klv2 .klv2-code{display:none}}
#klineModal.klv2 .klv2-hbtn{position:relative;display:inline-flex;align-items:center;gap:4px;height:26px;padding:0 9px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--fg);font-size:0.72rem;transition:background 120ms ease,border-color 120ms ease,color 120ms ease}
#klineModal.klv2 .klv2-hbtn:hover:not(:disabled){border-color:var(--accent);color:var(--fg-strong)}
#klineModal.klv2 .klv2-hbtn.is-on,#klineModal.klv2 .klv2-hbtn[aria-expanded="true"],#klineModal.klv2 .klv2-hbtn[aria-pressed="true"]{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink);font-weight:600}
#klineModal.klv2 .klv2-hbtn.has-dot::after{content:'';position:absolute;top:3px;right:3px;width:5px;height:5px;border-radius:50%;background:var(--accent)}
#klineModal.klv2 .klv2-icon-btn{width:26px;height:26px;display:inline-flex;align-items:center;justify-content:center;border-radius:var(--radius-sm);color:var(--dim);font-size:0.86rem;transition:background 120ms ease,color 120ms ease}
#klineModal.klv2 .klv2-icon-btn:hover:not(:disabled){background:var(--card2);color:var(--fg-strong)}
#klineModal.klv2 .klv2-icon-btn.is-on,#klineModal.klv2 .klv2-icon-btn[aria-pressed="true"]{background:var(--accent-bg);color:var(--accent-ink)}
#klineModal.klv2 .klv2-icon-btn.is-star.is-on{background:var(--warn-bg);color:var(--warn-solid)}
#klineModal.klv2 .klv2-icon-btn.is-spin{animation:klv2Spin 760ms linear infinite;color:var(--accent)}

/* ----------------------------------------------------- Body & Left Draw Rail */
#klineModal.klv2 .klv2-body{flex:1 1 auto;min-height:0;display:flex;position:relative;overflow:hidden;background:var(--bg)}
#klineModal.klv2 .klv2-draw-rail{flex:0 0 36px;width:36px;display:flex;flex-direction:column;align-items:center;gap:2px;padding:6px 0;background:var(--card);border-right:1px solid var(--line-soft);z-index:12;user-select:none;overflow-y:auto;overflow-x:hidden;scrollbar-width:none}
#klineModal.klv2 .klv2-draw-rail::-webkit-scrollbar{width:0}
#klineModal.klv2 .klv2-draw-rail.is-collapsed{flex:0 0 14px;width:14px;padding:4px 0}
#klineModal.klv2 .klv2-draw-rail.is-collapsed .klv2-draw-btn:not(.is-toggle),
#klineModal.klv2 .klv2-draw-rail.is-collapsed .klv2-draw-sep,
#klineModal.klv2 .klv2-draw-rail.is-collapsed .klv2-draw-spacer{display:none}
#klineModal.klv2 .klv2-draw-rail.is-collapsed .klv2-draw-btn.is-toggle{width:12px;height:100%;border-radius:0}
#klineModal.klv2[data-mode="compare"] .klv2-draw-rail{display:none}
#klineModal.klv2 .klv2-draw-btn{width:26px;height:26px;flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center;border-radius:var(--radius-sm);color:var(--dim);font-size:0.82rem;transition:background 120ms ease,color 120ms ease}
#klineModal.klv2 .klv2-dsvg{width:15px;height:15px;display:block;flex:0 0 auto}
#klineModal.klv2 .klv2-draw-btn:hover:not(:disabled){background:var(--card2);color:var(--fg-strong)}
#klineModal.klv2 .klv2-draw-btn.is-on,#klineModal.klv2 .klv2-draw-btn[aria-pressed="true"]{background:var(--accent-bg);color:var(--accent-ink);box-shadow:inset 2px 0 0 var(--accent)}
#klineModal.klv2 .klv2-draw-btn.is-danger:hover:not(:disabled){background:var(--danger-bg);color:var(--danger-ink)}
#klineModal.klv2 .klv2-draw-sep{width:18px;height:1px;background:var(--line-soft);margin:3px 0;flex:0 0 auto}
#klineModal.klv2 .klv2-draw-spacer{flex:1 1 auto}
#klineModal.klv2 .klv2-draw-btn.is-toggle{margin-top:auto;font-size:0.72rem}

/* ------------------------------------------------ Left Context List Drawer (GPU Slide-In Overlay, Zero Flicker) */
#klineModal.klv2 .klv2-list-drawer{position:absolute;left:36px;top:0;bottom:0;width:212px;display:flex;flex-direction:column;background:var(--card);border-right:1px solid var(--line);box-shadow:var(--shadow-pop);min-height:0;overflow:hidden;z-index:18;transform:translateX(calc(-100% - 44px));opacity:0;pointer-events:none;visibility:hidden;transition:transform 160ms cubic-bezier(.2,.8,.2,1),opacity 130ms ease,visibility 0s linear 160ms;will-change:transform,opacity;contain:layout style paint}
#klineModal.klv2 .klv2-list-drawer.is-open{transform:translateX(0);opacity:1;pointer-events:auto;visibility:visible;transition:transform 160ms cubic-bezier(.2,.8,.2,1),opacity 130ms ease,visibility 0s}
#klineModal.klv2 .klv2-body.is-rail-collapsed .klv2-list-drawer{left:14px}
#klineModal.klv2[data-mode="compare"] .klv2-list-drawer{left:0}
#klineModal.klv2 .klv2-list-hd{flex:0 0 34px;display:flex;align-items:center;gap:5px;padding:0 8px;border-bottom:1px solid var(--line-soft);font-size:0.72rem}
#klineModal.klv2 .klv2-list-title{font-weight:600;color:var(--fg-strong);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#klineModal.klv2 .klv2-list-cnt{font-family:var(--font-mono);font-size:0.65rem;color:var(--dim);font-variant-numeric:tabular-nums;flex:0 0 auto}
#klineModal.klv2 .klv2-list-acts{margin-left:auto;display:inline-flex;align-items:center;gap:3px;flex:0 0 auto}
#klineModal.klv2 .klv2-mini-btn,#klv2-popover .klv2-mini-btn,.klv2-pop .klv2-mini-btn,#klv2-dialog .klv2-mini-btn,.klv2-dialog .klv2-mini-btn{display:inline-flex;align-items:center;gap:3px;height:22px;padding:0 7px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);font-size:0.67rem}
#klineModal.klv2 .klv2-mini-btn:hover,#klv2-popover .klv2-mini-btn:hover,.klv2-pop .klv2-mini-btn:hover,#klv2-dialog .klv2-mini-btn:hover,.klv2-dialog .klv2-mini-btn:hover{border-color:var(--accent);color:var(--accent-ink)}
#klineModal.klv2 .klv2-mini-btn.is-on,#klv2-popover .klv2-mini-btn.is-on,.klv2-pop .klv2-mini-btn.is-on,#klv2-dialog .klv2-mini-btn.is-on,.klv2-dialog .klv2-mini-btn.is-on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink);font-weight:600}
#klineModal.klv2 .klv2-list-body{flex:1 1 auto;min-height:0;overflow-y:auto;padding:4px;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
#klineModal.klv2 .klv2-list-row{display:flex;align-items:center;gap:6px;width:100%;padding:5px 6px 5px 9px;border-radius:var(--radius-sm);text-align:left;color:var(--fg);font-size:0.74rem;transition:background 100ms ease}
#klineModal.klv2 .klv2-list-row:hover{background:var(--card2)}
#klineModal.klv2 .klv2-list-row.is-active{background:var(--accent-bg);color:var(--fg-strong);font-weight:600;box-shadow:inset 3px 0 0 var(--accent)}
#klineModal.klv2 .klv2-list-row.is-risk{background:color-mix(in srgb,var(--danger-solid) 6%,transparent);box-shadow:inset 3px 0 0 var(--danger-solid)}
#klineModal.klv2 .klv2-list-row.is-active.is-risk{background:var(--accent-bg);box-shadow:inset 3px 0 0 var(--accent),inset 5px 0 0 var(--danger-solid)}
#klineModal.klv2 .klv2-lr-info{flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:1px}
#klineModal.klv2 .klv2-lr-nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;line-height:1.25}
#klineModal.klv2 .klv2-lr-meta{font-family:var(--font-mono);font-size:0.62rem;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#klineModal.klv2 .klv2-lr-pct{flex:0 0 auto;padding:1px 5px;border-radius:var(--radius-sm);background:var(--card2);color:var(--dim);font-family:var(--font-num);font-variant-numeric:tabular-nums;font-size:0.68rem;font-weight:600}
#klineModal.klv2 .klv2-lr-pct.is-up{background:var(--up-bg);color:var(--up-ink)}
#klineModal.klv2 .klv2-lr-pct.is-down{background:var(--down-bg);color:var(--down-ink)}

/* ------------------------------------------- Main Stage, Splitters & Inline HUD */
#klineModal.klv2 .klv2-stage{flex:1 1 0;min-width:0;min-height:0;position:relative;display:flex;flex-direction:column;overflow:hidden;background:var(--bg);contain:layout style}
#klineModal.klv2 .klv2-stage[data-mode="split-lr"]{flex-direction:row}
#klineModal.klv2 .klv2-stage[data-mode="split-tb"]{flex-direction:column}
#klineModal.klv2 .klv2-split-right{flex:1 1 0;min-width:0;min-height:0;display:flex;flex-direction:column;overflow:hidden;background:var(--bg)}
#klineModal.klv2 .klv2-split-info{flex:0 0 46%;min-height:110px;display:flex;flex-direction:column;overflow:hidden;background:var(--card);border-bottom:1px solid var(--line-soft);contain:layout style paint}
#klineModal.klv2 .klv2-split-vresizer{flex:0 0 auto;height:5px;margin:-2px 0;position:relative;z-index:8;cursor:row-resize;user-select:none;touch-action:none}
#klineModal.klv2 .klv2-split-vresizer::before{content:'';position:absolute;left:0;right:0;top:2px;height:1px;background:var(--line)}
#klineModal.klv2 .klv2-split-vresizer:hover::before,#klineModal.klv2 .klv2-split-vresizer.is-drag::before{background:var(--accent);box-shadow:0 0 0 1px var(--accent-bg)}
#klineModal.klv2 .klv2-split-intra-hd{flex:0 0 26px;height:26px;display:flex;align-items:center;justify-content:space-between;gap:6px;padding:0 8px;background:var(--card);border-bottom:1px solid var(--line-soft);font-size:0.7rem;user-select:none;z-index:7}
#klineModal.klv2 .klv2-si-title{font-weight:600;color:var(--fg-strong);font-family:var(--font-mono);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#klineModal.klv2 .klv2-si-acts{display:inline-flex;align-items:center;gap:4px;flex:0 0 auto}
#klineModal.klv2 .klv2-pane{position:relative;flex:1 1 0;min-width:0;min-height:0;display:flex;flex-direction:column;overflow:hidden;background:var(--bg)}
#klineModal.klv2 #klv2CandlePane{isolation:isolate;background:radial-gradient(ellipse 82% 52% at 50% 0%,color-mix(in srgb,var(--accent) 4.5%,transparent),transparent 72%),var(--bg)}
#klineModal.klv2 #klv2CandlePane[data-canvas-bg="dots"]{background-color:var(--bg);background-image:radial-gradient(circle,color-mix(in srgb,var(--fg) 11%,transparent) 1px,transparent 1px),radial-gradient(ellipse 82% 52% at 50% 0%,color-mix(in srgb,var(--accent) 4.5%,transparent),transparent 72%);background-size:28px 28px,100% 100%;background-position:14px 14px,0 0}
#klineModal.klv2 #klv2CandlePane[data-canvas-bg="none"]{background:radial-gradient(ellipse 75% 48% at 50% 0%,color-mix(in srgb,var(--accent) 3.5%,transparent),transparent 70%),var(--bg)}
#klineModal.klv2 .klv2-pane.is-entering,#klineModal.klv2 .klv2-cmp-grid.is-entering{animation:klv2PaneIn 130ms cubic-bezier(.2,.8,.2,1)}
#klineModal.klv2 .klv2-pane.is-focused{box-shadow:inset 0 1px 0 color-mix(in srgb,var(--accent) 55%,transparent)}
#klineModal.klv2 .klv2-pane-canvas{position:relative;flex:1 1 auto;min-width:0;min-height:0;width:100%;height:100%;overflow:hidden;transition:opacity 120ms ease}
#klineModal.klv2 .klv2-pane.is-loading .klv2-pane-canvas{opacity:.74}
#klineModal.klv2 .klv2-anchor-line{position:absolute;top:0;bottom:22px;width:1px;background:var(--warn-solid);opacity:.78;pointer-events:none;z-index:4;display:none}
#klineModal.klv2[data-mode="split-lr"] #klv2IntradayPane .klv2-hud,#klineModal.klv2[data-mode="split-tb"] #klv2IntradayPane .klv2-hud{top:30px}
#klineModal.klv2 .klv2-split-resizer{flex:0 0 auto;position:relative;z-index:8;user-select:none;touch-action:none}
#klineModal.klv2 .klv2-stage[data-mode="split-lr"]>.klv2-split-resizer{width:5px;cursor:col-resize;margin:0 -2px}
#klineModal.klv2 .klv2-stage[data-mode="split-lr"]>.klv2-split-resizer::before{content:'';position:absolute;top:0;bottom:0;left:2px;width:1px;background:var(--line)}
#klineModal.klv2 .klv2-stage[data-mode="split-tb"]>.klv2-split-resizer{height:5px;cursor:row-resize;margin:-2px 0}
#klineModal.klv2 .klv2-stage[data-mode="split-tb"]>.klv2-split-resizer::before{content:'';position:absolute;left:0;right:0;top:2px;height:1px;background:var(--line)}
#klineModal.klv2 .klv2-split-resizer:hover::before,#klineModal.klv2 .klv2-split-resizer.is-drag::before{background:var(--accent);box-shadow:0 0 0 1px var(--accent-bg)}
#klineModal.klv2 .klv2-hud{position:absolute;left:10px;top:8px;right:64px;z-index:6;pointer-events:none;display:flex;flex-direction:column;align-items:flex-start;gap:3px;font-variant-numeric:tabular-nums;user-select:none}
#klineModal.klv2 .klv2-hud-ohlc{display:inline-flex;align-items:center;flex-wrap:wrap;gap:6px;padding:2px 8px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--bg) 76%,transparent);border:1px solid color-mix(in srgb,var(--line-soft) 58%,transparent);backdrop-filter:blur(6px);font-family:var(--font-num);font-size:0.72rem;line-height:1.35;color:var(--fg);max-width:100%}
#klineModal.klv2 .klv2-hud-k{color:var(--dim);font-size:0.68rem;margin-right:2px}
#klineModal.klv2 .klv2-hud-v{font-weight:600}
#klineModal.klv2 .klv2-voldiff-pill{pointer-events:auto;display:inline-flex;align-items:center;gap:4px;padding:1px 7px;border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:0.68rem;font-weight:600;cursor:pointer}
#klineModal.klv2 .klv2-voldiff-pill.is-up{background:var(--up-bg);color:var(--up-ink);border-color:color-mix(in srgb,var(--up-solid) 44%,transparent)}
#klineModal.klv2 .klv2-voldiff-pill.is-down{background:var(--down-bg);color:var(--down-ink);border-color:color-mix(in srgb,var(--down-solid) 44%,transparent)}
#klineModal.klv2 .klv2-voldiff-pill.is-off{background:transparent;border-style:dashed;opacity:.78}
#klineModal.klv2 .klv2-hud-ind,#klineModal.klv2 .klv2-sub-hud{display:inline-flex;align-items:center;flex-wrap:wrap;gap:8px;padding:1px 7px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--bg) 72%,transparent);border:1px solid color-mix(in srgb,var(--line-soft) 48%,transparent);backdrop-filter:blur(5px);font-size:0.68rem;line-height:1.35;color:var(--dim)}
#klineModal.klv2 .klv2-sub-legends{position:absolute;inset:0;pointer-events:none;z-index:5;overflow:hidden}
#klineModal.klv2 .klv2-sub-hud{position:absolute;left:8px;top:4px;max-width:calc(100% - 82px);z-index:5;pointer-events:none;flex-wrap:nowrap;gap:8px;padding:1px 7px;font-size:0.66rem;line-height:1.25;background:color-mix(in srgb,var(--bg) 74%,transparent);font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden}
#klineModal.klv2 .klv2-sub-solo{color:var(--accent-ink);font-size:0.62rem;margin-left:4px}
#klineModal.klv2 .klv2-ind-item{display:inline-flex;align-items:center;gap:4px;pointer-events:auto}
#klineModal.klv2 .klv2-ind-dot,#klv2-popover .klv2-ind-dot,.klv2-pop .klv2-ind-dot{width:6px;height:6px;border-radius:50%;background:var(--accent);flex:0 0 auto;display:inline-block}
#klineModal.klv2 .klv2-tug-widget{position:absolute;z-index:60;min-width:146px;padding:5px 8px 6px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 84%,transparent);border:1px solid var(--line-soft);box-shadow:var(--shadow-card);backdrop-filter:blur(6px);cursor:grab;user-select:none;touch-action:none;transition:border-color 120ms ease,box-shadow 120ms ease}
#klineModal.klv2 .klv2-tug-widget:hover{border-color:var(--line)}
#klineModal.klv2 .klv2-tug-widget.is-drag{cursor:grabbing;border-color:var(--accent);box-shadow:var(--shadow-pop)}
#klineModal.klv2 .klv2-tug-top{display:flex;align-items:center;gap:6px;font-family:var(--font-num);font-variant-numeric:tabular-nums;font-size:0.68rem;line-height:1.2;margin-bottom:4px}
#klineModal.klv2 .klv2-tug-grip{color:var(--dim);font-size:0.66rem;letter-spacing:-1px;opacity:.65}
#klineModal.klv2 .klv2-tug-lbl.is-up{color:var(--up);font-weight:600}
#klineModal.klv2 .klv2-tug-lbl.is-down{margin-left:auto;color:var(--down);font-weight:600}
#klineModal.klv2 .klv2-tug-bar{position:relative;display:flex;align-items:center;height:3px;border-radius:var(--radius-pill);overflow:hidden;background:var(--card2)}
#klineModal.klv2 .klv2-tug-bull{display:block;height:100%;background:var(--up);opacity:.88;transition:width 120ms ease}
#klineModal.klv2 .klv2-tug-bear{display:block;height:100%;background:var(--down);opacity:.88;transition:width 120ms ease}
#klineModal.klv2 .klv2-tug-mid{position:absolute;left:50%;top:-1px;bottom:-1px;width:1px;background:var(--fg-strong);opacity:.72;transform:translateX(-0.5px);pointer-events:none}
#klineModal.klv2 .klv2-tug-detail{position:absolute;left:0;right:0;top:calc(100% + 4px);display:none;grid-template-columns:1fr 1fr;gap:3px 8px;padding:6px 8px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop);font-family:var(--font-num);font-variant-numeric:tabular-nums;font-size:0.65rem;color:var(--dim);white-space:nowrap;pointer-events:none}
#klineModal.klv2 .klv2-tug-widget:not(.is-drag):hover .klv2-tug-detail{display:grid}
#klineModal.klv2 .klv2-tug-widget.is-flip-up .klv2-tug-detail{top:auto;bottom:calc(100% + 4px)}
#klineModal.klv2 .klv2-tug-detail span{display:flex;justify-content:space-between;gap:4px}
#klineModal.klv2 .klv2-tug-detail b{font-weight:600;color:var(--fg)}
#klineModal.klv2 .klv2-tug-detail b.is-up{color:var(--up)}
#klineModal.klv2 .klv2-tug-detail b.is-down{color:var(--down)}
#klineModal.klv2 .klv2-tug-climax{grid-column:1/-1;margin-top:2px;padding-top:3px;border-top:1px solid var(--line-soft);font-weight:600;justify-content:flex-start !important}
#klineModal.klv2 .klv2-climax-tip{position:absolute;z-index:62;pointer-events:none;display:inline-flex;align-items:center;gap:6px;padding:4px 8px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card) 92%,transparent);border:1px solid var(--line);box-shadow:var(--shadow-pop);backdrop-filter:blur(6px);font-size:0.68rem;line-height:1.25;white-space:nowrap;color:var(--fg-strong)}
#klineModal.klv2 .klv2-climax-tip.is-up{border-color:color-mix(in srgb,var(--up-solid) 48%,var(--line))}
#klineModal.klv2 .klv2-climax-tip.is-down{border-color:color-mix(in srgb,var(--down-solid) 48%,var(--line))}
#klineModal.klv2 .klv2-ct-dot{width:6px;height:6px;border-radius:50%;flex:0 0 auto;background:var(--dim)}
#klineModal.klv2 .klv2-climax-tip.is-up .klv2-ct-dot{background:var(--up)}
#klineModal.klv2 .klv2-climax-tip.is-down .klv2-ct-dot{background:var(--down)}
#klineModal.klv2 .klv2-ct-lbl{font-weight:600}
#klineModal.klv2 .klv2-ct-meta{font-family:var(--font-num);font-variant-numeric:tabular-nums;color:var(--dim);font-size:0.64rem}
#klineModal.klv2 .klv2-ind-act{opacity:0;padding:0 2px;font-size:0.66rem;color:var(--dim);transition:opacity 100ms ease,color 100ms ease}
#klineModal.klv2 .klv2-ind-item:hover .klv2-ind-act{opacity:1}
#klineModal.klv2 .klv2-ind-act:hover{color:var(--accent)}
#klineModal.klv2 .klv2-hud-score{pointer-events:auto;display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 90%,transparent);border:1px solid var(--line-soft);font-size:0.68rem;color:var(--fg);cursor:pointer;transition:border-color 120ms ease}
#klineModal.klv2 .klv2-hud-score:hover{border-color:var(--accent)}
#klineModal.klv2 .klv2-hud-boards{display:flex;align-items:center;flex-wrap:wrap;gap:4px;max-width:100%;pointer-events:none}
#klineModal.klv2 .klv2-bchip{pointer-events:auto;display:inline-flex;align-items:center;gap:3px;height:18px;padding:0 6px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card2) 88%,transparent);border:1px solid var(--line-soft);color:var(--dim);font-size:0.64rem;line-height:1;cursor:pointer;transition:border-color 110ms ease,color 110ms ease}
#klineModal.klv2 .klv2-bchip:hover{border-color:var(--accent);color:var(--fg-strong)}
#klineModal.klv2 .klv2-bchip.is-ind{background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 44%,transparent);color:var(--accent-ink);font-weight:600}
#klineModal.klv2 .klv2-bchip.is-ind3{background:color-mix(in srgb,var(--p-purple-500) 14%,var(--card));border-color:color-mix(in srgb,var(--p-purple-500) 38%,transparent);color:var(--p-purple-300)}
#klineModal.klv2[data-mode="split-lr"] #klv2IntradayPane .klv2-hud-boards,#klineModal.klv2[data-mode="split-tb"] #klv2IntradayPane .klv2-hud-boards{display:none}
#klineModal.klv2[data-mode="split-lr"] #klv2IntradayPane .klv2-hud-score,#klineModal.klv2[data-mode="split-tb"] #klv2IntradayPane .klv2-hud-score{display:none}
#klineModal.klv2 .klv2-foot-note{position:absolute;top:8px;right:76px;bottom:auto;z-index:5;pointer-events:none;padding:1px 6px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--bg) 78%,transparent);font-family:var(--font-mono);font-size:0.65rem;color:var(--dim)}
#klineModal.klv2 .klv2-foot-note.has-chips-fab{right:148px}
#klineModal.klv2 .klv2-chips-fab{position:absolute;top:6px;right:78px;z-index:61;display:inline-flex;align-items:center;gap:5px;height:22px;padding:0 9px;border-radius:var(--radius-pill);border:1px solid var(--line-soft);background:color-mix(in srgb,var(--card) 82%,transparent);color:var(--dim);box-shadow:var(--shadow-card);backdrop-filter:blur(6px);font-size:0.68rem;font-weight:500;line-height:1;user-select:none;transition:background 120ms ease,border-color 120ms ease,color 120ms ease,box-shadow 120ms ease}
#klineModal.klv2 .klv2-chips-fab:hover{border-color:var(--accent);color:var(--fg-strong)}
#klineModal.klv2 .klv2-chips-fab.is-on{background:color-mix(in srgb,var(--accent-bg) 88%,transparent);border-color:color-mix(in srgb,var(--accent) 55%,transparent);color:var(--accent-ink);font-weight:600}
#klineModal.klv2 .klv2-chips-dot{width:5px;height:5px;border-radius:50%;background:var(--dim);opacity:.55;transition:background 120ms ease,opacity 120ms ease}
#klineModal.klv2 .klv2-chips-fab.is-on .klv2-chips-dot{background:var(--accent);opacity:1}
#klineModal.klv2.is-focus .klv2-foot-note,#klineModal.klv2[data-mode="split-lr"] .klv2-foot-note,#klineModal.klv2[data-mode="split-tb"] .klv2-foot-note,#klineModal.klv2[data-mode="compare"] .klv2-foot-note{display:none}
#klineModal.klv2 .klv2-notice{position:absolute;inset:0;z-index:7;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;padding:24px;text-align:center;background:color-mix(in srgb,var(--bg) 88%,transparent)}
#klineModal.klv2 .klv2-notice-t{font-size:0.88rem;font-weight:600;color:var(--fg-strong)}
#klineModal.klv2 .klv2-notice-b{font-size:0.74rem;color:var(--dim);max-width:340px;line-height:1.55}
#klineModal.klv2 .klv2-notice-acts{display:inline-flex;align-items:center;justify-content:center;gap:8px;margin-top:4px;flex-wrap:wrap}

/* ------------------------------------------- Stage Overlays: Labels & Measure */
#klineModal.klv2 .klv2-labels{position:absolute;left:10px;bottom:32px;z-index:6;display:flex;flex-direction:column-reverse;align-items:flex-start;gap:4px;pointer-events:none;max-width:240px}
#klineModal.klv2 .klv2-lab-chip,#klv2-dialog .klv2-lab-chip,.klv2-dialog .klv2-lab-chip{pointer-events:auto;display:inline-flex;align-items:center;gap:5px;height:20px;padding:0 8px;border-radius:var(--radius-sm);font-size:0.7rem;line-height:1;max-width:220px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;cursor:context-menu;user-select:none;color:var(--accent)}
#klineModal.klv2 .klv2-lab-dot,#klv2-dialog .klv2-lab-dot,.klv2-dialog .klv2-lab-dot{width:4px;height:4px;border-radius:50%;background:currentColor;flex:0 0 auto}
#klineModal.klv2 .klv2-lab-txt,#klv2-dialog .klv2-lab-txt,.klv2-dialog .klv2-lab-txt{color:var(--fg);overflow:hidden;text-overflow:ellipsis}
#klineModal.klv2 .klv2-lab-chip.is-fill,#klv2-dialog .klv2-lab-chip.is-fill,.klv2-dialog .klv2-lab-chip.is-fill{background:color-mix(in srgb,currentColor 16%,var(--card));border:1px solid color-mix(in srgb,currentColor 48%,transparent)}
#klineModal.klv2 .klv2-lab-chip.is-outline,#klv2-dialog .klv2-lab-chip.is-outline,.klv2-dialog .klv2-lab-chip.is-outline{background:color-mix(in srgb,var(--card) 74%,transparent);border:1px dashed color-mix(in srgb,currentColor 66%,transparent)}
#klineModal.klv2 .klv2-lab-chip.is-solid,#klv2-dialog .klv2-lab-chip.is-solid,.klv2-dialog .klv2-lab-chip.is-solid{background:currentColor;border:1px solid currentColor;font-weight:600}
#klineModal.klv2 .klv2-lab-chip.is-solid .klv2-lab-dot,#klv2-dialog .klv2-lab-chip.is-solid .klv2-lab-dot,.klv2-dialog .klv2-lab-chip.is-solid .klv2-lab-dot{background:var(--bg);opacity:.65}
#klineModal.klv2 .klv2-lab-chip.is-solid .klv2-lab-txt,#klv2-dialog .klv2-lab-chip.is-solid .klv2-lab-txt,.klv2-dialog .klv2-lab-chip.is-solid .klv2-lab-txt{color:var(--bg);font-weight:600}
#klineModal.klv2 .klv2-range-box{position:absolute;z-index:7;display:none;pointer-events:none;border-radius:var(--radius-md);border:1px solid color-mix(in srgb,var(--accent) 44%,transparent);background:color-mix(in srgb,var(--accent) 4.5%,transparent);transition:border-color 150ms ease,box-shadow 150ms ease,background 150ms ease}
#klineModal.klv2 .klv2-range-box.is-dragging{border-style:dashed;border-color:color-mix(in srgb,var(--accent) 72%,transparent)}
#klineModal.klv2 .klv2-range-box.is-committed{animation:klv2VpSettle 220ms cubic-bezier(.2,.8,.2,1)}
#klineModal.klv2 .klv2-range-box.is-hover{border-color:color-mix(in srgb,var(--accent) 76%,transparent);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 22%,transparent),var(--shadow-card)}
#klineModal.klv2 .klv2-range-info{position:absolute;z-index:11;display:block;opacity:0;transform:translateY(5px) scale(0.985);pointer-events:none;padding:8px 10px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 88%,transparent);border:1px solid color-mix(in srgb,var(--line) 80%,transparent);box-shadow:var(--shadow-pop);backdrop-filter:blur(10px);font-size:0.71rem;line-height:1.6;color:var(--fg);white-space:nowrap;font-variant-numeric:tabular-nums;transition:opacity 150ms cubic-bezier(.2,.8,.2,1),transform 160ms cubic-bezier(.2,.8,.2,1);will-change:opacity,transform}
#klineModal.klv2 .klv2-range-info.is-open{opacity:1;transform:translateY(0) scale(1)}
#klineModal.klv2 .klv2-adj-tip{position:absolute;z-index:9;display:none;pointer-events:none;padding:7px 10px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 90%,transparent);border:1px solid var(--line);box-shadow:var(--shadow-pop);backdrop-filter:blur(8px);font-size:0.72rem;line-height:1.65;color:var(--fg);white-space:nowrap;font-variant-numeric:tabular-nums}
#klineModal.klv2 .klv2-ri-hd{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:4px;font-weight:600}
#klineModal.klv2 .klv2-ri-title{color:var(--fg-strong);font-size:0.72rem}
#klineModal.klv2 .klv2-ri-chg{font-family:var(--font-num);font-size:0.74rem;font-weight:700}
#klineModal.klv2 .klv2-ri-bar{display:flex;height:3px;border-radius:var(--radius-pill);overflow:hidden;background:var(--card2);margin-bottom:6px}
#klineModal.klv2 .klv2-ri-up{display:block;height:100%;background:var(--up);opacity:.88}
#klineModal.klv2 .klv2-ri-dn{display:block;height:100%;background:var(--down);opacity:.88}
#klineModal.klv2 .klv2-draw-hint{position:absolute;top:7px;left:50%;transform:translateX(-50%);z-index:61;pointer-events:none;padding:3px 10px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 86%,transparent);border:1px solid color-mix(in srgb,var(--accent) 44%,var(--line-soft));box-shadow:var(--shadow-card);backdrop-filter:blur(6px);font-size:0.68rem;color:var(--fg-strong);white-space:nowrap}
#klineModal.klv2 .klv2-sym-prev{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:8;display:none}
#klv2-popover .klv2-pop-acts,.klv2-pop .klv2-pop-acts{display:flex;align-items:center;justify-content:space-between;gap:6px;padding-top:6px;margin-top:4px;border-top:1px solid var(--line-soft)}
#klineModal.klv2 .klv2-ri-grid{display:grid;grid-template-columns:auto auto;gap:2px 12px}
#klineModal.klv2 .klv2-ri-k{color:var(--dim)}
#klineModal.klv2 .klv2-ri-v{text-align:right;font-weight:600}
#klineModal.klv2 .klv2-ri-foot{margin-top:5px;padding-top:4px;border-top:1px solid var(--line-soft);font-size:0.64rem;color:var(--dim);text-align:center}
#klineModal.klv2 .klv2-vp-lock{position:absolute;z-index:12;display:inline-flex;opacity:0;transform:scale(0.86);pointer-events:none;width:22px;height:22px;align-items:center;justify-content:center;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 88%,transparent);border:1px solid var(--line);color:var(--fg);box-shadow:var(--shadow-pop);backdrop-filter:blur(6px);transition:opacity 130ms ease,transform 140ms cubic-bezier(.2,.8,.2,1),border-color 120ms ease}
#klineModal.klv2 .klv2-vp-lock.is-open{opacity:1;transform:scale(1);pointer-events:auto}
#klineModal.klv2 .klv2-vp-lock:hover,#klineModal.klv2 .klv2-vp-lock.is-locked{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink)}

/* ------------------------------------------- Fixed 300px Right Inspector */
#klineModal.klv2 .klv2-right-drawer{flex:0 0 300px;width:300px;display:none;flex-direction:column;background:var(--card);border-left:1px solid var(--line-soft);min-height:0;overflow:hidden;z-index:14;font-variant-numeric:tabular-nums;contain:layout style paint}
#klineModal.klv2 .klv2-right-drawer.is-open{display:flex;animation:klv2DrawerIn 140ms cubic-bezier(.2,.8,.2,1)}
#klineModal.klv2 .klv2-right-drawer.is-docked-split{display:flex !important;position:static !important;width:100% !important;height:100% !important;flex:1 1 auto;border-left:0;box-shadow:none;animation:none}
#klineModal.klv2[data-mode="compare"] .klv2-right-drawer{display:none}
@media (max-width:1099px){
  #klineModal.klv2 .klv2-right-drawer:not(.is-docked-split){position:absolute;right:0;top:0;bottom:0;width:min(300px,calc(100vw - 44px));z-index:18;border-left:1px solid var(--line);box-shadow:var(--shadow-pop)}
}
#klineModal.klv2 .klv2-rtabs{flex:0 0 36px;display:flex;align-items:stretch;padding:0 4px;border-bottom:1px solid var(--line-soft);background:var(--card)}
#klineModal.klv2 .klv2-rtab{flex:1 1 0;position:relative;display:inline-flex;align-items:center;justify-content:center;font-size:0.75rem;color:var(--dim);transition:color 120ms ease}
#klineModal.klv2 .klv2-rtab:hover{color:var(--fg-strong)}
#klineModal.klv2 .klv2-rtab.is-on,#klineModal.klv2 .klv2-rtab[aria-selected="true"]{color:var(--accent-ink);font-weight:600}
#klineModal.klv2 .klv2-rtab.is-on::after,#klineModal.klv2 .klv2-rtab[aria-selected="true"]::after{content:'';position:absolute;left:10px;right:10px;bottom:0;height:2px;border-radius:2px 2px 0 0;background:var(--accent)}
#klineModal.klv2 .klv2-rbody{flex:1 1 auto;min-height:0;overflow-y:auto;padding:10px;display:flex;flex-direction:column;gap:10px;font-size:0.74rem;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
#klineModal.klv2 .klv2-rsec{display:flex;flex-direction:column;gap:6px;padding-bottom:8px;border-bottom:1px solid var(--line-soft)}
#klineModal.klv2 .klv2-rsec:last-child{border-bottom:0;padding-bottom:0}
#klineModal.klv2 .klv2-rsec-hd{display:flex;align-items:center;justify-content:space-between;font-size:0.7rem;font-weight:600;color:var(--dim)}
#klineModal.klv2 .klv2-rkvs{display:grid;grid-template-columns:1fr 1fr;gap:4px 10px}
#klineModal.klv2 .klv2-rkv{display:flex;justify-content:space-between;align-items:baseline;gap:4px;min-width:0}
#klineModal.klv2 .klv2-rkv.is-wide{grid-column:1 / -1}
#klineModal.klv2 .klv2-rk{color:var(--dim);font-size:0.68rem;flex:0 0 auto}
#klineModal.klv2 .klv2-rv{font-family:var(--font-num);font-weight:600;color:var(--fg-strong);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#klineModal.klv2 .klv2-rv-btn{font-family:inherit;font-size:inherit;font-weight:600;color:var(--fg-strong);text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;cursor:pointer}
#klineModal.klv2 .klv2-rv-btn:hover{color:var(--accent-ink);text-decoration:underline}
#klineModal.klv2 .klv2-bchip.is-assoc{border-color:color-mix(in srgb,var(--p-purple-500) 48%,transparent);background:color-mix(in srgb,var(--p-purple-500) 14%,transparent);color:var(--p-purple-300);font-weight:600}
/* Quote5 book & ticks */
#klineModal.klv2 .klv2-q-row{display:grid;grid-template-columns:24px 52px minmax(0,1fr) 50px;align-items:center;gap:5px;height:20px;padding:0 4px;border-radius:var(--radius-sm);cursor:pointer;font-family:var(--font-num);font-size:0.71rem}
#klineModal.klv2 .klv2-q-row:hover{background:var(--accent-bg)}
#klineModal.klv2 .klv2-q-k{color:var(--dim);font-size:0.66rem}
#klineModal.klv2 .klv2-q-p,#klineModal.klv2 .klv2-q-v{text-align:right}
#klineModal.klv2 .klv2-q-barwrap{height:6px;border-radius:2px;background:var(--card2);overflow:hidden}
#klineModal.klv2 .klv2-q-bar{display:block;height:100%;border-radius:2px;min-width:2px;background:var(--dim)}
#klineModal.klv2 .klv2-q-bar.is-up{background:var(--up)}
#klineModal.klv2 .klv2-q-bar.is-down{background:var(--down)}
#klineModal.klv2 .klv2-q-hr{height:1px;background:var(--line-soft);margin:3px 0}
#klineModal.klv2 .klv2-q-tkhead,#klineModal.klv2 .klv2-q-tk{display:grid;grid-template-columns:40px 48px minmax(42px,1fr) 16px 24px;gap:4px;align-items:baseline;font-family:var(--font-num);font-size:0.68rem;line-height:1.55}
#klineModal.klv2 .klv2-q-tkhead{color:var(--dim);font-size:0.64rem;border-bottom:1px solid var(--line-soft);padding-bottom:2px}
#klineModal.klv2 .klv2-q-tk .is-big{color:var(--warn-ink);font-weight:600}
/* Shared v6 score grades & tag pills */
#klineModal.klv2 .klv2-grade{padding:0 5px;border-radius:var(--radius-sm);font-size:0.68rem;font-weight:700;border:1px solid transparent}
#klineModal.klv2 .klv2-grade.g-S{background:var(--up-bg);color:var(--up-ink);border-color:color-mix(in srgb,var(--up-solid) 42%,transparent)}
#klineModal.klv2 .klv2-grade.g-A{background:var(--accent-bg);color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent-solid) 42%,transparent)}
#klineModal.klv2 .klv2-grade.g-B{background:var(--card2);color:var(--fg);border-color:var(--line)}
#klineModal.klv2 .klv2-grade.g-C{background:var(--card2);color:var(--dim);border-color:var(--line-soft)}
#klineModal.klv2 .klv2-grade.g-D{background:var(--down-bg);color:var(--down-ink);border-color:color-mix(in srgb,var(--down-solid) 42%,transparent)}
#klineModal.klv2 .klv2-tag{display:inline-flex;align-items:center;padding:1px 6px;border-radius:var(--radius-sm);border:1px solid transparent;font-size:0.65rem;line-height:1.35;white-space:nowrap}
#klineModal.klv2 .klv2-tag.bad{background:var(--danger-bg);color:var(--danger-ink);border-color:color-mix(in srgb,var(--danger-solid) 52%,transparent);font-weight:600}
#klineModal.klv2 .klv2-tag.warn{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn-solid) 48%,transparent)}
#klineModal.klv2 .klv2-tag.core{background:color-mix(in srgb,var(--p-purple-500) 16%,transparent);color:var(--p-purple-300);border-color:color-mix(in srgb,var(--p-purple-500) 48%,transparent);font-weight:600}
#klineModal.klv2 .klv2-tag.good{background:var(--accent-bg);color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent-solid) 42%,transparent)}
#klineModal.klv2 .klv2-tag.mut{background:transparent;color:var(--dim);border-color:var(--line-soft)}
#klineModal.klv2 .klv2-sc-hero{padding:10px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:6px}
#klineModal.klv2 .klv2-sc-hero.is-bad{border-color:color-mix(in srgb,var(--danger-solid) 55%,var(--line));box-shadow:inset 3px 0 0 var(--danger-solid)}
#klineModal.klv2 .klv2-sc-val{font-family:var(--font-num);font-size:1.32rem;font-weight:700;color:var(--fg-strong)}
#klineModal.klv2 .klv2-sc-tags{display:flex;flex-wrap:wrap;gap:4px}
#klineModal.klv2 .klv2-sc-strats{display:grid;grid-template-columns:1fr 1fr;gap:5px}
#klineModal.klv2 .klv2-sc-strat{display:flex;justify-content:space-between;align-items:baseline;padding:5px 7px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.7rem}
#klineModal.klv2 .klv2-sc-reason{font-size:0.72rem;line-height:1.5;color:var(--fg)}
/* F10 neutral percentile bars & mini canvases */
#klineModal.klv2 .klv2-pbar-row{display:flex;align-items:center;gap:6px;font-size:0.72rem}
#klineModal.klv2 .klv2-pbar{flex:1 1 auto;height:5px;border-radius:3px;background:var(--card2);overflow:hidden}
#klineModal.klv2 .klv2-pbar>i{display:block;height:100%;border-radius:3px;background:var(--dim)}
#klineModal.klv2 .klv2-f10-cv{display:block;width:100%;height:112px;border-radius:var(--radius-sm);background:var(--card2)}
#klineModal.klv2 .klv2-f10-cv.is-sm{height:72px}
#klineModal.klv2 .klv2-f10-line{line-height:1.5;word-break:break-word;color:var(--fg)}
#klineModal.klv2 .klv2-f10-line.is-cut{color:var(--danger-ink)}
/* Embedded Order / Condition / Alert form */
#klineModal.klv2 .klv2-field{display:flex;align-items:center;gap:6px}
#klineModal.klv2 .klv2-field>label{flex:0 0 42px;font-size:0.7rem;color:var(--dim)}
#klineModal.klv2 .klv2-input,#klineModal.klv2 .klv2-select,#klv2-popover .klv2-input,.klv2-pop .klv2-input,#klv2-dialog .klv2-input,.klv2-dialog .klv2-input{flex:1 1 auto;min-width:0;height:28px;padding:0 8px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--bg);color:var(--fg);font-family:var(--font-num);font-size:0.76rem;outline:none}
#klineModal.klv2 .klv2-input:focus,#klineModal.klv2 .klv2-select:focus,#klv2-popover .klv2-input:focus,.klv2-pop .klv2-input:focus,#klv2-dialog .klv2-input:focus,.klv2-dialog .klv2-input:focus{border-color:var(--accent)}
#klineModal.klv2 .klv2-step-btn{flex:0 0 26px;width:26px;height:26px;border:1px solid var(--line);border-radius:var(--radius-sm);background:var(--card2);color:var(--fg);display:inline-flex;align-items:center;justify-content:center}
#klineModal.klv2 .klv2-step-btn:hover{border-color:var(--accent);color:var(--accent-ink)}
#klineModal.klv2 .klv2-lock-btn{flex:0 0 26px;width:26px;height:26px;border:1px solid var(--line);border-radius:var(--radius-sm);background:transparent;color:var(--dim);display:inline-flex;align-items:center;justify-content:center}
#klineModal.klv2 .klv2-lock-btn.is-on{border-color:var(--warn-solid);background:var(--warn-bg);color:var(--warn-ink)}
#klineModal.klv2 .klv2-chips{display:flex;flex-wrap:wrap;gap:4px}
#klineModal.klv2 .klv2-chip-btn{padding:2px 7px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);font-size:0.68rem}
#klineModal.klv2 .klv2-chip-btn:hover,#klineModal.klv2 .klv2-chip-btn.is-on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink);font-weight:600}
#klineModal.klv2 .klv2-submit{width:100%;height:32px;border-radius:var(--radius-sm);font-size:0.8rem;font-weight:700;transition:filter 120ms ease}
#klineModal.klv2 .klv2-submit:hover:not(:disabled){filter:brightness(1.06)}
#klineModal.klv2 .klv2-submit.is-buy{background:var(--up-solid);color:var(--up-on)}
#klineModal.klv2 .klv2-submit.is-sell{background:var(--down-solid);color:var(--down-on)}
#klineModal.klv2 .klv2-submit.is-accent{background:var(--accent-solid);color:var(--accent-on)}
#klineModal.klv2 .klv2-ord-row{display:flex;align-items:center;gap:6px;padding:4px 6px;border-radius:var(--radius-sm);background:var(--card2);font-size:0.68rem}
#klineModal.klv2 .klv2-ord-pend{display:flex;align-items:center;gap:6px;padding:5px 8px;border-radius:var(--radius-sm);background:var(--warn-bg);border:1px solid color-mix(in srgb,var(--warn-solid) 40%,transparent);color:var(--warn-ink);font-size:0.68rem}

/* ------------------------------------------- Multi-Stock Compare Grid Mode */
#klineModal.klv2 .klv2-cmp{flex:1 1 auto;min-height:0;display:flex;flex-direction:column;padding:8px;gap:8px;overflow:hidden;background:var(--bg)}
#klineModal.klv2 .klv2-cmp-grid{flex:1 1 auto;min-height:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));grid-auto-rows:minmax(156px,1fr);gap:8px;overflow-y:auto;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
#klineModal.klv2 .klv2-cmp-grid[data-cols="1"]{grid-template-columns:minmax(0,1fr)}
#klineModal.klv2 .klv2-cmp-grid[data-cols="2"]{grid-template-columns:repeat(2,minmax(0,1fr))}
#klineModal.klv2 .klv2-cmp-grid[data-cols="3"]{grid-template-columns:repeat(3,minmax(0,1fr))}
#klineModal.klv2 .klv2-cmp-grid[data-cols="4"]{grid-template-columns:repeat(4,minmax(0,1fr))}
#klineModal.klv2 .klv2-cmp-grid[data-rows="1"]{grid-template-rows:minmax(156px,1fr)}
#klineModal.klv2 .klv2-cmp-grid[data-rows="2"]{grid-template-rows:repeat(2,minmax(156px,1fr))}
#klineModal.klv2 .klv2-cmp-grid[data-rows="3"]{grid-template-rows:repeat(3,minmax(156px,1fr))}
#klineModal.klv2 .klv2-cmp-grid[data-rows="4"]{grid-template-rows:repeat(4,minmax(156px,1fr))}
#klineModal.klv2 .klv2-cmp-grid[data-cols="4"] .klv2-cmp-code,#klineModal.klv2 .klv2-cmp-grid[data-rows="4"] .klv2-cmp-time{display:none}
@media (max-width:960px){#klineModal.klv2 .klv2-cmp-grid[data-cols="4"]{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:760px){#klineModal.klv2 .klv2-cmp-grid[data-cols="3"],#klineModal.klv2 .klv2-cmp-grid[data-cols="4"]{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:520px){#klineModal.klv2 .klv2-cmp-grid[data-cols="2"],#klineModal.klv2 .klv2-cmp-grid[data-cols="3"],#klineModal.klv2 .klv2-cmp-grid[data-cols="4"]{grid-template-columns:minmax(0,1fr)}}
#klineModal.klv2 .klv2-cmp-card{position:relative;display:flex;flex-direction:column;min-width:0;min-height:0;background:var(--card);border:1px solid var(--line-soft);border-radius:var(--radius-md);box-shadow:var(--shadow-card);overflow:hidden;transition:border-color 120ms ease}
#klineModal.klv2 .klv2-cmp-card:hover{border-color:color-mix(in srgb,var(--accent) 48%,var(--line))}
#klineModal.klv2 .klv2-cmp-card.is-focus{border-color:var(--accent);box-shadow:var(--shadow-card),inset 0 0 0 1px color-mix(in srgb,var(--accent) 42%,transparent)}
#klineModal.klv2 .klv2-cmp-card.is-risk{box-shadow:var(--shadow-card),inset 2px 0 0 var(--danger-solid)}
#klineModal.klv2 .klv2-cmp-card.is-dragging{opacity:.42}
#klineModal.klv2 .klv2-cmp-card.is-drop{outline:2px dashed var(--accent);outline-offset:-2px}
#klineModal.klv2 .klv2-cmp-hd{flex:0 0 28px;height:28px;display:flex;align-items:center;gap:5px;padding:0 7px;border-bottom:1px solid var(--line-soft);cursor:grab;user-select:none;min-width:0}
#klineModal.klv2 .klv2-cmp-nm{font-size:0.78rem;font-weight:600;color:var(--fg-strong);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;cursor:pointer}
#klineModal.klv2 .klv2-cmp-nm:hover{color:var(--accent-ink)}
#klineModal.klv2 .klv2-cmp-code{font-family:var(--font-mono);font-size:0.65rem;color:var(--dim);flex:0 0 auto}
#klineModal.klv2 .klv2-cmp-badge{padding:0 5px;border-radius:var(--radius-sm);font-size:0.63rem;font-weight:600;background:var(--card2);color:var(--fg);flex:0 0 auto}
#klineModal.klv2 .klv2-cmp-badge.is-bad{background:var(--danger-bg);color:var(--danger-ink)}
#klineModal.klv2 .klv2-cmp-quote{margin-left:auto;display:inline-flex;align-items:center;gap:5px;flex:0 0 auto;font-family:var(--font-num);font-variant-numeric:tabular-nums}
#klineModal.klv2 .klv2-cmp-px{font-size:0.76rem;font-weight:600;color:var(--fg-strong)}
#klineModal.klv2 .klv2-cmp-pct{font-size:0.67rem;font-weight:600;padding:0 5px;border-radius:var(--radius-pill);background:var(--card2);color:var(--dim)}
#klineModal.klv2 .klv2-cmp-pct.is-up{background:var(--up-bg);color:var(--up-ink)}
#klineModal.klv2 .klv2-cmp-pct.is-down{background:var(--down-bg);color:var(--down-ink)}
#klineModal.klv2 .klv2-cmp-acts{display:inline-flex;align-items:center;gap:2px;opacity:0;transition:opacity 100ms ease}
#klineModal.klv2 .klv2-cmp-card:hover .klv2-cmp-acts,#klineModal.klv2 .klv2-cmp-card:focus-within .klv2-cmp-acts{opacity:1}
#klineModal.klv2 .klv2-cmp-act{width:20px;height:20px;display:inline-flex;align-items:center;justify-content:center;border-radius:var(--radius-sm);color:var(--dim);font-size:0.74rem}
#klineModal.klv2 .klv2-cmp-act:hover{background:var(--card2);color:var(--fg-strong)}
#klineModal.klv2 .klv2-cmp-act.is-star.is-on{color:var(--warn-solid)}
#klineModal.klv2 .klv2-cmp-plot{position:relative;flex:1 1 auto;min-height:108px;background:var(--bg);overflow:hidden;cursor:crosshair}
#klineModal.klv2 .klv2-cmp-plot.is-drag{cursor:grabbing}
#klineModal.klv2 .klv2-cmp-cv{position:absolute;inset:0;width:100%;height:100%;display:block}
#klineModal.klv2 .klv2-cmp-cur{position:absolute;top:0;bottom:0;left:0;width:1px;background:var(--fg);opacity:.48;pointer-events:none;display:none}
#klineModal.klv2 .klv2-cmp-card.is-cur .klv2-cmp-cur{display:block}
#klineModal.klv2 .klv2-cmp-ro{position:absolute;top:3px;right:4px;z-index:2;padding:1px 5px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--bg) 76%,transparent);font-family:var(--font-mono);font-size:0.63rem;color:var(--dim);pointer-events:none;max-width:calc(100% - 42px);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#klineModal.klv2 .klv2-cmp-msg{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;padding:10px;text-align:center;font-size:0.72rem;color:var(--dim);background:color-mix(in srgb,var(--bg) 88%,transparent)}
#klineModal.klv2 .klv2-cmp-time{flex:0 0 14px;height:14px;display:flex;justify-content:space-between;padding:0 6px 0 38px;font-family:var(--font-mono);font-size:0.6rem;line-height:14px;color:var(--dim);border-top:1px solid var(--line-soft)}
#klineModal.klv2 .klv2-cmp-pager{display:inline-flex;align-items:center;gap:4px;font-family:var(--font-num);font-variant-numeric:tabular-nums;font-size:0.72rem;color:var(--dim)}
#klineModal.klv2 .klv2-cmp-pgbtn{width:22px;height:22px;display:inline-flex;align-items:center;justify-content:center;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--fg)}
#klineModal.klv2 .klv2-cmp-pgbtn:hover:not(:disabled){border-color:var(--accent);color:var(--accent-ink)}
#klv2-popover .klv2-cmp-presets,.klv2-pop .klv2-cmp-presets{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:6px}
#klv2-popover .klv2-cmp-preset,.klv2-pop .klv2-cmp-preset{padding:2px 8px;border-radius:var(--radius-pill);border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);font-size:0.68rem;cursor:pointer}
#klv2-popover .klv2-cmp-preset:hover,#klv2-popover .klv2-cmp-preset.is-on,.klv2-pop .klv2-cmp-preset:hover,.klv2-pop .klv2-cmp-preset.is-on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink);font-weight:600}
#klv2-popover .klv2-cmp-mat,.klv2-pop .klv2-cmp-mat{display:grid;grid-template-columns:repeat(4,28px);grid-auto-rows:28px;gap:2px;margin:0 auto;cursor:crosshair;touch-action:none;user-select:none}
#klv2-popover .klv2-cmp-mcell,.klv2-pop .klv2-cmp-mcell{border-radius:3px;background:var(--card2);border:1px solid var(--line-soft)}
#klv2-popover .klv2-cmp-mcell.is-on,.klv2-pop .klv2-cmp-mcell.is-on{background:var(--accent-bg);border-color:var(--accent)}
#klv2-popover .klv2-cmp-matro,.klv2-pop .klv2-cmp-matro{text-align:center;font-family:var(--font-num);font-size:0.7rem;color:var(--dim)}

/* --------------------------------------------------------- Focus / Zen Mode */
#klineModal.klv2 .klv2-focus-exit{display:none}
#klineModal.klv2.is-focus .klv2-head,#klineModal.klv2.is-focus .klv2-draw-rail,#klineModal.klv2.is-focus .klv2-list-drawer,#klineModal.klv2.is-focus .klv2-right-drawer{display:none !important}
#klineModal.klv2.is-focus .klv2-focus-exit{display:inline-flex;position:absolute;top:8px;right:10px;z-index:25;align-items:center;gap:5px;padding:4px 10px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 86%,transparent);border:1px solid var(--line);color:var(--dim);font-size:0.72rem;opacity:.32;transition:opacity 120ms ease,border-color 120ms ease,color 120ms ease}
#klineModal.klv2.is-focus .klv2-focus-exit:hover{opacity:1;border-color:var(--accent);color:var(--fg-strong)}

/* ------------------------------------------- Portal Popovers, Menus & Toast */
#klv2-popover,.klv2-pop{position:fixed;z-index:205;min-width:184px;max-width:min(390px,calc(100vw - 16px));max-height:min(72vh,520px);overflow-y:auto;padding:8px 10px;border-radius:var(--radius-md);background:var(--card);color:var(--fg);border:1px solid var(--line);box-shadow:var(--shadow-pop);font-family:var(--font-ui);font-size:0.74rem;display:flex;flex-direction:column;gap:6px;scrollbar-width:thin;scrollbar-color:var(--line) transparent;animation:klv2Pop 120ms ease}
#klv2-popover .klv2-pop-hd,.klv2-pop .klv2-pop-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;padding-bottom:5px;border-bottom:1px solid var(--line-soft);font-weight:600;color:var(--fg-strong)}
#klv2-popover .klv2-pop-sec,.klv2-pop .klv2-pop-sec{font-size:0.68rem;color:var(--dim);margin-top:2px}
#klv2-popover .klv2-pop-grid,.klv2-pop .klv2-pop-grid{display:grid;grid-template-columns:1fr 1fr;gap:4px 8px}
#klv2-popover .klv2-pop-row,.klv2-pop .klv2-pop-row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:4px 6px;border-radius:var(--radius-sm);cursor:pointer}
#klv2-popover .klv2-pop-row:hover,.klv2-pop .klv2-pop-row:hover{background:var(--card2)}
#klv2-popover .klv2-pop-row.is-on,.klv2-pop .klv2-pop-row.is-on{background:var(--accent-bg);color:var(--accent-ink);font-weight:600}
#klv2-popover .klv2-pop-row.is-drop,.klv2-pop .klv2-pop-row.is-drop{outline:1px dashed var(--accent)}
#klv2-popover .klv2-drag-handle,.klv2-pop .klv2-drag-handle{cursor:grab;color:var(--dim);user-select:none;padding:0 2px}
#klv2-popover .klv2-pop-row.is-dragging,.klv2-pop .klv2-pop-row.is-dragging{opacity:.42}
#klv2-popover .klv2-pop-row.is-drop-above,.klv2-pop .klv2-pop-row.is-drop-above{box-shadow:inset 0 2px 0 var(--accent)}
#klv2-popover .klv2-pop-row.is-drop-below,.klv2-pop .klv2-pop-row.is-drop-below{box-shadow:inset 0 -2px 0 var(--accent)}
#klv2-popover .klv2-pop-sws,.klv2-pop .klv2-pop-sws,#klv2-dialog .klv2-pop-sws,.klv2-dialog .klv2-pop-sws{display:grid;grid-template-columns:repeat(8,1fr);gap:5px}
#klv2-popover .klv2-pop-sw,.klv2-pop .klv2-pop-sw,#klv2-dialog .klv2-pop-sw,.klv2-dialog .klv2-pop-sw{height:20px;border-radius:var(--radius-sm);border:1px solid var(--line);cursor:pointer;padding:0}
#klv2-popover .klv2-pop-sw.is-on,.klv2-pop .klv2-pop-sw.is-on,#klv2-dialog .klv2-pop-sw.is-on,.klv2-dialog .klv2-pop-sw.is-on{outline:2px solid var(--accent);outline-offset:1px}
#klv2-ctxmenu,.klv2-ctxmenu{position:fixed;z-index:210;min-width:188px;max-width:280px;padding:4px;border-radius:var(--radius-md);background:var(--card);color:var(--fg);border:1px solid var(--line);box-shadow:var(--shadow-pop);font-family:var(--font-ui);font-size:0.74rem;user-select:none;animation:klv2Pop 100ms ease}
#klv2-ctxmenu .klv2-ctx-hd,.klv2-ctxmenu .klv2-ctx-hd{padding:4px 8px 6px;font-size:0.68rem;color:var(--dim);border-bottom:1px solid var(--line-soft);margin-bottom:4px;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#klv2-ctxmenu .klv2-ctx-hd b,.klv2-ctxmenu .klv2-ctx-hd b{color:var(--fg-strong)}
#klv2-ctxmenu .klv2-ctx-back,.klv2-ctxmenu .klv2-ctx-back{display:flex;align-items:center;gap:6px;padding:5px 8px;border-radius:var(--radius-sm);color:var(--accent-ink);font-weight:600;cursor:pointer;border-bottom:1px solid var(--line-soft);margin-bottom:3px}
#klv2-ctxmenu .klv2-ctx-back:hover,.klv2-ctxmenu .klv2-ctx-back:hover{background:var(--accent-bg)}
#klv2-ctxmenu .klv2-ctx-item,.klv2-ctxmenu .klv2-ctx-item{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:5px 8px;border-radius:var(--radius-sm);cursor:pointer;white-space:nowrap}
#klv2-ctxmenu .klv2-ctx-item:hover,.klv2-ctxmenu .klv2-ctx-item:hover{background:var(--accent-bg)}
#klv2-ctxmenu .klv2-ctx-item.is-disabled,.klv2-ctxmenu .klv2-ctx-item.is-disabled{opacity:.42;pointer-events:none}
#klv2-ctxmenu .klv2-ctx-item.is-up,.klv2-ctxmenu .klv2-ctx-item.is-up{color:var(--up);font-weight:600}
#klv2-ctxmenu .klv2-ctx-item.is-down,.klv2-ctxmenu .klv2-ctx-item.is-down{color:var(--down);font-weight:600}
#klv2-ctxmenu .klv2-ctx-item.is-danger,.klv2-ctxmenu .klv2-ctx-item.is-danger{color:var(--danger-ink)}
#klv2-ctxmenu .klv2-ctx-hint,.klv2-ctxmenu .klv2-ctx-hint{font-size:0.66rem;color:var(--dim)}
#klv2-ctxmenu .klv2-ctx-star,.klv2-ctxmenu .klv2-ctx-star{font-size:0.82rem;opacity:.45;padding:0 3px}
#klv2-ctxmenu .klv2-ctx-star.is-on,.klv2-ctxmenu .klv2-ctx-star.is-on{color:var(--warn-solid);opacity:1}
#klv2-ctxmenu .klv2-ctx-sep,.klv2-ctxmenu .klv2-ctx-sep{height:1px;background:var(--line-soft);margin:4px 2px}
#klv2-ctxmenu .klv2-ctx-submenu,.klv2-ctxmenu .klv2-ctx-submenu{display:none;margin-top:2px;padding-left:6px;border-left:2px solid var(--line-soft)}
#klv2-ctxmenu .klv2-ctx-submenu.is-open,.klv2-ctxmenu .klv2-ctx-submenu.is-open{display:block}
#klv2-search,.klv2-search{position:fixed;top:48px;left:50%;transform:translateX(-50%);z-index:212;width:min(420px,calc(100vw - 24px));max-height:64vh;display:flex;flex-direction:column;border-radius:var(--radius-md);background:var(--card);color:var(--fg);border:1px solid var(--line);box-shadow:var(--shadow-pop);overflow:hidden;font-family:var(--font-ui);animation:klv2Pop 120ms ease}
#klv2-search .klv2-search-hd,.klv2-search .klv2-search-hd{display:flex;align-items:center;gap:8px;padding:8px 10px;border-bottom:1px solid var(--line-soft)}
#klv2-search .klv2-search-in,.klv2-search .klv2-search-in{flex:1 1 auto;min-width:0;border:0;background:transparent;color:var(--fg-strong);font-family:inherit;font-size:0.86rem;outline:none}
#klv2-search .klv2-search-list,.klv2-search .klv2-search-list{flex:1 1 auto;overflow-y:auto;padding:4px;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
#klv2-search .klv2-search-row,.klv2-search .klv2-search-row{display:flex;align-items:center;gap:8px;padding:6px 8px;border-radius:var(--radius-sm);cursor:pointer;font-size:0.78rem}
#klv2-search .klv2-search-row:hover,#klv2-search .klv2-search-row.is-active,.klv2-search .klv2-search-row:hover,.klv2-search .klv2-search-row.is-active{background:var(--accent-bg);color:var(--fg-strong)}
#klv2-search .klv2-search-cd,.klv2-search .klv2-search-cd{font-family:var(--font-mono);font-size:0.7rem;color:var(--dim);margin-left:auto}
#klv2-search .klv2-search-tag,.klv2-search .klv2-search-tag{font-size:0.62rem;padding:0 5px;border-radius:var(--radius-sm);border:1px solid var(--line);color:var(--dim)}
#klv2-search .klv2-search-empty,.klv2-search .klv2-search-empty{padding:14px;text-align:center;color:var(--dim);font-size:0.74rem}
#klv2-dialog,.klv2-dialog{position:fixed;inset:0;z-index:214;display:flex;align-items:center;justify-content:center;background:color-mix(in srgb,var(--bg) 62%,transparent);font-family:var(--font-ui)}
#klv2-dialog .klv2-dialog-box,.klv2-dialog .klv2-dialog-box{width:min(320px,calc(100vw - 24px));padding:12px 14px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop);color:var(--fg);font-size:0.76rem;display:flex;flex-direction:column;gap:10px}
#klv2-dialog .klv2-dialog-hd,.klv2-dialog .klv2-dialog-hd{display:flex;align-items:center;justify-content:space-between;font-weight:700;color:var(--fg-strong)}
#klv2-dialog .klv2-dialog-ft,.klv2-dialog .klv2-dialog-ft{display:flex;justify-content:flex-end;gap:6px}
#klv2-dialog .klv2-dialog-btn,.klv2-dialog .klv2-dialog-btn{height:28px;padding:0 12px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--fg);font-size:0.74rem}
#klv2-dialog .klv2-dialog-btn:hover:not(:disabled),.klv2-dialog .klv2-dialog-btn:hover:not(:disabled){border-color:var(--accent);color:var(--fg-strong)}
#klv2-dialog .klv2-dialog-btn.is-primary,.klv2-dialog .klv2-dialog-btn.is-primary{border-color:var(--accent-solid);background:var(--accent-solid);color:var(--accent-on);font-weight:600}
#klv2-dialog .klv2-dialog-btn.is-primary:hover:not(:disabled),.klv2-dialog .klv2-dialog-btn.is-primary:hover:not(:disabled){color:var(--accent-on);filter:brightness(1.06)}
#klv2-dialog .klv2-dialog-btn.is-danger,.klv2-dialog .klv2-dialog-btn.is-danger{border-color:var(--danger);color:var(--danger-ink)}
#klv2-toast,.klv2-toast{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:215;max-width:min(420px,calc(100vw - 32px));padding:7px 14px;border-radius:var(--radius-pill);background:var(--card2);color:var(--fg-strong);border:1px solid var(--line);border-left:3px solid var(--accent);box-shadow:var(--shadow-pop);font-family:var(--font-ui);font-size:0.76rem;pointer-events:none;animation:klv2Pop 120ms ease}
#klv2-toast.is-ok,.klv2-toast.is-ok{border-left-color:var(--down)}
#klv2-toast.is-warn,.klv2-toast.is-warn{border-left-color:var(--warn-solid)}
#klv2-toast.is-err,.klv2-toast.is-err{border-left-color:var(--danger-solid)}

/* ------------------------------------------- Reduced Motion & User FX Off */
html[data-userfx="off"] #klineModal.klv2 *,html[data-userfx="off"] #klineModal.klv2 *::after,
html[data-userfx="off"] #klv2-popover,html[data-userfx="off"] .klv2-pop,
html[data-userfx="off"] #klv2-ctxmenu,html[data-userfx="off"] .klv2-ctxmenu,
html[data-userfx="off"] #klv2-search,html[data-userfx="off"] .klv2-search,
html[data-userfx="off"] #klv2-toast,html[data-userfx="off"] .klv2-toast{animation:none !important;transition:none !important}
@media (prefers-reduced-motion:reduce){
  #klineModal.klv2 *,#klineModal.klv2 *::after,#klv2-popover,.klv2-pop,#klv2-ctxmenu,.klv2-ctxmenu,#klv2-search,.klv2-search,#klv2-toast,.klv2-toast{animation:none !important;transition:none !important}
}
`;

export const V2_CSS = CSS;

export function injectV2Css(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || !d.head || d.getElementById(V2_CSS_ID)) return null;
  const el = d.createElement('style');
  el.id = V2_CSS_ID;
  el.textContent = CSS;
  d.head.appendChild(el);
  return el;
}
