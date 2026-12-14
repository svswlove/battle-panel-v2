/**
 * K线 v2 旗舰交互与嵌入式复用样式层（纯 ESM，零裸色值，100% 遵守 themes/SPEC.md）。
 * 覆盖：自定义右侧控制台、双盲遮罩、悬停级联右键菜单、虚拟拖线微调浮条、成本线拖拽止盈止损手柄与确认浮卡。
 */

export const CRAFT_CSS_ID = 'kline-v2-craft-css';

const CRAFT_CSS = `
/* -------------------------------------------------- Embedded & Custom Drawer */
.klv2{--klv2-rdrawer-w:320px}
.klv2.is-embedded{position:relative;inset:auto;width:100%;height:100%;min-height:460px;max-width:none;max-height:none;z-index:1;display:flex;flex-direction:column;background:var(--bg);color:var(--fg);font-family:var(--font-ui);font-size:var(--d-font);line-height:1.45;overflow:hidden;border:var(--border-w) var(--border-style) var(--line-soft);border-radius:var(--radius-md)}
.klv2.is-custom-drawer .klv2-right-drawer{flex:0 0 var(--klv2-rdrawer-w,320px);width:var(--klv2-rdrawer-w,320px);display:flex;animation:none}
.klv2.is-custom-drawer .klv2-rtabs{display:none}
.klv2.is-custom-drawer .klv2-rbody[data-rpanel]{display:none !important}
.klv2 .klv2-custom-drawer-body{flex:1 1 auto;min-height:0;overflow-y:auto;display:flex;flex-direction:column;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
.klv2.is-custom-drawer.is-keep-split .klv2-split-info,
.klv2.is-custom-drawer.is-keep-split .klv2-split-vresizer{display:none !important}
.klv2.is-custom-drawer.is-keep-split .klv2-right-drawer{display:flex !important;position:static !important;width:var(--klv2-rdrawer-w,320px) !important;flex:0 0 var(--klv2-rdrawer-w,320px) !important;border-left:1px solid var(--line-soft)}
.klv2.is-custom-drawer[data-mode="compare"] .klv2-right-drawer{display:flex}

/* -------------------------------------------------- Anti-Spoiler Blind Mask */
.klv2.is-blind-mask .klv2-hud-boards,
.klv2.is-blind-mask .klv2-hud-score,
.klv2.is-blind-mask .klv2-news-btn,
.klv2.is-blind-mask .klv2-alert-pill,
.klv2.is-blind-mask .klv2-caret{display:none !important}
.klv2.is-blind-mask .klv2-stock-btn{cursor:default}
.klv2.is-blind-mask .klv2-stock-btn:hover{background:transparent}
.klv2 .klv2-meta-badge{display:inline-flex;align-items:center;height:18px;padding:0 6px;border-radius:var(--radius-pill);background:var(--accent-bg);color:var(--accent-ink);border:1px solid color-mix(in srgb,var(--accent) 36%,transparent);font-family:var(--font-mono);font-size:0.64rem;font-weight:600;flex:0 0 auto}

/* ------------------------------------------- Hover-Expanding Cascading Menu */
.klv2-ctxmenu{min-width:206px;max-width:296px;padding:5px;backdrop-filter:var(--pop-blur)}
.klv2-ctxmenu .klv2-ctx-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:5px 8px 6px}
.klv2-ctxmenu .klv2-ctx-hd-px{font-family:var(--font-num);font-weight:600;color:var(--fg-strong)}
.klv2-ctxmenu .klv2-ctx-hd-pct{font-family:var(--font-num);font-size:0.66rem;font-weight:600;margin-left:4px}
.klv2-ctxmenu .klv2-ctx-hd-pct.is-up{color:var(--up)}
.klv2-ctxmenu .klv2-ctx-hd-pct.is-down{color:var(--down)}
.klv2-ctxmenu .klv2-ctx-grp{padding:3px 8px 2px;font-size:0.62rem;font-weight:600;letter-spacing:0.02em;color:var(--dim);opacity:.78;user-select:none}
.klv2-ctxmenu .klv2-ctx-item{position:relative;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:5px 8px;border-radius:var(--radius-sm);cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.klv2-ctxmenu .klv2-ctx-item:hover,
.klv2-ctxmenu .klv2-ctx-item.is-sub-open{background:var(--accent-bg);color:var(--fg-strong)}
.klv2-ctxmenu .klv2-ctx-item:active{transform:scale(0.99)}
.klv2-ctxmenu .klv2-ctx-item:focus-visible{outline:2px solid var(--accent);outline-offset:-1px}
.klv2-ctxmenu .klv2-ctx-item.is-pure-on{background:color-mix(in srgb,var(--accent) 16%,transparent);color:var(--accent-ink);font-weight:600}
.klv2-ctxmenu .klv2-ctx-lbl{display:inline-flex;align-items:center;gap:6px;min-width:0;overflow:hidden;text-overflow:ellipsis}
.klv2-ctxmenu .klv2-ctx-ck{display:inline-flex;align-items:center;justify-content:center;width:13px;height:13px;border-radius:3px;border:1px solid var(--line);background:var(--bg);font-size:0.62rem;line-height:1;color:transparent;flex:0 0 auto;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard)}
.klv2-ctxmenu .klv2-ctx-ck.is-on{border-color:var(--accent);background:var(--accent-solid);color:var(--accent-on)}
.klv2-ctxmenu .klv2-ctx-arrow{font-size:0.68rem;color:var(--dim);margin-left:2px}
.klv2-ctxmenu .klv2-ctx-item.is-sub-open .klv2-ctx-arrow{color:var(--accent-ink)}
.klv2-ctxmenu.klv2-ctx-flyout{z-index:var(--z-hover-card);min-width:194px;max-height:min(70vh,460px);overflow-y:auto;animation:klv2Pop var(--fx-fast) var(--ease-out)}

/* ------------------------------------------- Inline Virtual Drag-Adjust Bar */
.klv2-drag-strip[hidden],.klv2-drag-bar[hidden],.klv2-tpsl-card[hidden]{display:none !important}
.klv2-drag-strip{position:absolute;left:0;right:76px;height:16px;margin-top:-8px;z-index:68;cursor:ns-resize;touch-action:none}
.klv2-drag-strip::after{content:'';position:absolute;left:0;right:0;top:7px;height:2px;background:color-mix(in srgb,var(--accent) 26%,transparent);opacity:0;transition:opacity var(--fx-fast) var(--ease-standard)}
.klv2-drag-strip.is-up::after{background:color-mix(in srgb,var(--up) 36%,transparent)}
.klv2-drag-strip.is-down::after{background:color-mix(in srgb,var(--down) 36%,transparent)}
.klv2-drag-strip:hover::after,.klv2-drag-strip.is-dragging::after{opacity:1}
.klv2-drag-bar{position:absolute;right:80px;z-index:74;display:flex;align-items:center;flex-wrap:wrap;gap:5px;max-width:calc(100% - 96px);padding:5px 8px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 94%,transparent);border:1px solid color-mix(in srgb,var(--accent) 46%,var(--line));box-shadow:var(--shadow-pop);backdrop-filter:var(--pop-blur);font-family:var(--font-ui);font-size:0.71rem;color:var(--fg);font-variant-numeric:tabular-nums;user-select:none;transition:border-color var(--fx-fast) var(--ease-standard),box-shadow var(--fx-fast) var(--ease-standard)}
.klv2-drag-bar.is-up{border-color:color-mix(in srgb,var(--up) 54%,var(--line))}
.klv2-drag-bar.is-down{border-color:color-mix(in srgb,var(--down) 54%,var(--line))}
.klv2-drag-bar.is-warn{border-color:color-mix(in srgb,var(--warn) 54%,var(--line))}
.klv2-drag-grip{display:inline-flex;align-items:center;gap:3px;padding:2px 6px;border-radius:var(--radius-sm);background:var(--card2);color:var(--dim);cursor:ns-resize;touch-action:none;font-size:0.68rem}
.klv2-drag-grip:hover{color:var(--fg-strong);background:var(--card3)}
.klv2-drag-px{font-family:var(--font-num);font-weight:700;font-size:0.78rem;color:var(--fg-strong)}
.klv2-drag-delta{font-family:var(--font-num);font-size:0.68rem;font-weight:600;color:var(--dim)}
.klv2-drag-delta.is-up{color:var(--up)}
.klv2-drag-delta.is-down{color:var(--down)}
.klv2-drag-in{width:64px;height:22px;padding:0 5px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--bg);color:var(--fg-strong);font-family:var(--font-num);font-size:0.7rem;outline:none}
.klv2-drag-in:focus{border-color:var(--accent)}
.klv2 .klv2-drag-btn{display:inline-flex;align-items:center;justify-content:center;gap:3px;height:22px;padding:0 8px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--fg);font-size:0.69rem;font-weight:500;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.klv2 .klv2-drag-btn:hover:not(:disabled){border-color:var(--accent);color:var(--fg-strong)}
.klv2 .klv2-drag-btn:active:not(:disabled){transform:translateY(1px)}
.klv2 .klv2-drag-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.klv2 .klv2-drag-btn.is-on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink);font-weight:600}
.klv2 .klv2-drag-btn.is-buy{background:var(--up-solid);border-color:var(--up-solid);color:var(--up-on);font-weight:600}
.klv2 .klv2-drag-btn.is-buy:hover:not(:disabled){border-color:var(--up-solid);color:var(--up-on);filter:brightness(1.06)}
.klv2 .klv2-drag-btn.is-sell{background:var(--down-solid);border-color:var(--down-solid);color:var(--down-on);font-weight:600}
.klv2 .klv2-drag-btn.is-sell:hover:not(:disabled){border-color:var(--down-solid);color:var(--down-on);filter:brightness(1.06)}
.klv2 .klv2-drag-btn.is-warn{background:color-mix(in srgb,var(--warn) 22%,var(--card));border-color:var(--warn);color:var(--fg-strong);font-weight:600}
.klv2 .klv2-drag-btn.is-warn:hover:not(:disabled){background:color-mix(in srgb,var(--warn) 32%,var(--card));border-color:var(--warn);color:var(--fg-strong)}

/* --------------------------------- Cost-Line Right-Edge Capsule & TP/SL Card */
.klv2 .klv2-cost-handle{position:absolute;right:78px;z-index:66;transform:translateY(-50%);display:inline-flex;align-items:center;gap:5px;height:20px;padding:0 7px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 86%,transparent);border:1px solid color-mix(in srgb,var(--accent) 44%,var(--line));border-left:2px solid var(--accent);color:var(--fg);font-family:var(--font-num);font-size:0.66rem;line-height:1;white-space:nowrap;cursor:ns-resize;touch-action:none;user-select:none;opacity:.76;box-shadow:var(--shadow-card);backdrop-filter:var(--pop-blur);transition:opacity var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),box-shadow var(--fx-fast) var(--ease-standard)}
.klv2 .klv2-cost-handle:hover,.klv2 .klv2-cost-handle.is-hover,.klv2 .klv2-cost-handle.is-drag{opacity:1;border-color:var(--accent);background:color-mix(in srgb,var(--card) 96%,transparent);box-shadow:var(--shadow-pop)}
.klv2 .klv2-cost-handle:focus-visible{outline:2px solid var(--accent);outline-offset:1px;opacity:1}
.klv2 .klv2-cost-handle .klv2-ch-lbl{font-weight:600;color:var(--accent-ink)}
.klv2 .klv2-cost-handle .klv2-ch-hint{display:none;color:var(--dim);font-family:var(--font-ui);font-size:0.63rem;padding-left:4px;border-left:1px solid var(--line-soft)}
.klv2 .klv2-cost-handle:hover .klv2-ch-hint,.klv2 .klv2-cost-handle.is-hover .klv2-ch-hint{display:inline}
.klv2 .klv2-cost-handle.is-tp{border-color:var(--up);border-left-color:var(--up)}
.klv2 .klv2-cost-handle.is-sl{border-color:var(--down);border-left-color:var(--down)}

.klv2-tpsl-card{position:absolute;right:80px;z-index:76;width:236px;padding:9px 10px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 96%,transparent);border:1px solid var(--line);box-shadow:var(--shadow-pop);backdrop-filter:var(--pop-blur);display:flex;flex-direction:column;gap:7px;font-family:var(--font-ui);font-size:0.72rem;color:var(--fg);font-variant-numeric:tabular-nums;user-select:none}
.klv2-tpsl-card.is-tp{border-color:color-mix(in srgb,var(--up) 52%,var(--line));box-shadow:var(--shadow-pop),inset 3px 0 0 var(--up)}
.klv2-tpsl-card.is-sl{border-color:color-mix(in srgb,var(--down) 52%,var(--line));box-shadow:var(--shadow-pop),inset 3px 0 0 var(--down)}
.klv2-tpsl-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;font-weight:700}
.klv2-tpsl-hd .is-up{color:var(--up)}
.klv2-tpsl-hd .is-down{color:var(--down)}
.klv2-tpsl-row{display:flex;align-items:center;gap:5px}
.klv2-tpsl-pnl{padding:5px 7px;border-radius:var(--radius-sm);background:var(--card2);display:flex;align-items:center;justify-content:space-between;font-family:var(--font-num);font-size:0.71rem}
.klv2-tpsl-pnl b.is-up{color:var(--up)}
.klv2-tpsl-pnl b.is-down{color:var(--down)}
.klv2-tpsl-ft{display:flex;align-items:center;justify-content:flex-end;gap:6px;padding-top:2px}

/* ------------------------- Order Drawer: Temp Ledger, Position Bar & Records */
.klv2 .klv2-ldg-bar{display:flex;align-items:center;gap:6px;padding:4px 7px;margin-bottom:6px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.7rem}
.klv2 .klv2-ldg-bar.is-temp{border-color:color-mix(in srgb,var(--warn) 52%,var(--line));background:color-mix(in srgb,var(--warn) 10%,var(--card2))}
.klv2 .klv2-ldg-sel{flex:1 1 auto;min-width:0;height:22px;padding:0 6px;font-size:0.7rem}
.klv2 .klv2-ldg-badge{flex:0 0 auto;height:20px;padding:0 6px;border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--warn) 55%,transparent);background:var(--warn-bg);color:var(--warn-ink);font-size:0.64rem;font-weight:600;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.klv2 .klv2-ldg-badge:hover{background:color-mix(in srgb,var(--warn) 26%,var(--card2))}
.klv2 .klv2-ldg-badge:active{transform:scale(0.97)}
.klv2 .klv2-ldg-badge:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.klv2 .klv2-ldg-new{display:flex;flex-direction:column;gap:5px;padding:6px 7px;margin-bottom:6px;border-radius:var(--radius-sm);background:var(--card2);border:1px dashed color-mix(in srgb,var(--accent) 45%,var(--line))}
.klv2 .klv2-ldg-new-row{display:flex;align-items:center;gap:5px}

.klv2 .klv2-posbar{display:flex;flex-direction:column;gap:4px;padding:6px 8px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.klv2 .klv2-posbar-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:0.68rem;color:var(--dim);font-variant-numeric:tabular-nums}
.klv2 .klv2-pos-it{display:inline-flex;align-items:center;gap:4px;white-space:nowrap}
.klv2 .klv2-pos-it b{color:var(--fg-strong);font-family:var(--font-num);font-weight:600}
.klv2 .klv2-pos-dot{display:inline-block;width:7px;height:7px;border-radius:2px;flex:0 0 auto}
.klv2 .klv2-pos-dot.is-held{background:var(--accent-solid)}
.klv2 .klv2-pos-dot.is-pend{background:repeating-linear-gradient(135deg,var(--warn-solid) 0 3px,color-mix(in srgb,var(--warn-solid) 36%,var(--card2)) 3px 6px)}
.klv2 .klv2-pos-dot.is-avail{background:color-mix(in srgb,var(--cyan-300) 38%,var(--card3));border:1px solid color-mix(in srgb,var(--cyan-300) 50%,var(--line))}
.klv2 .klv2-posbar-track{display:flex;width:100%;height:7px;border-radius:var(--radius-pill);background:var(--card3);border:1px solid var(--line-soft);overflow:hidden}
.klv2 .klv2-posbar-seg{height:100%;min-width:0;flex:0 0 auto;transition:width var(--fx-base) var(--ease-out)}
.klv2 .klv2-posbar-seg.is-held{background:var(--accent-solid)}
.klv2 .klv2-posbar-seg.is-pend{background:repeating-linear-gradient(135deg,var(--warn-solid) 0 3px,color-mix(in srgb,var(--warn-solid) 36%,var(--card2)) 3px 6px)}
.klv2 .klv2-posbar-seg.is-avail{background:color-mix(in srgb,var(--cyan-300) 38%,var(--card3))}

.klv2 .klv2-ord-recent{margin-top:2px;padding-top:6px;border-top:1px solid var(--line-soft)}
.klv2 .klv2-ord-row.is-pend{background:color-mix(in srgb,var(--warn) 8%,var(--card2));border-radius:var(--radius-sm);padding-left:4px;padding-right:4px}
.klv2 .klv2-ord-stk{border:0;background:transparent;padding:0 2px;color:var(--fg-strong);font-family:inherit;font-size:0.7rem;font-weight:600;cursor:pointer;max-width:68px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-align:left;transition:color var(--fx-fast) var(--ease-standard)}
.klv2 .klv2-ord-stk:hover{color:var(--accent);text-decoration:underline;text-underline-offset:2px}
.klv2 .klv2-ord-stk:active{transform:scale(0.98)}
.klv2 .klv2-ord-stk:focus-visible{outline:2px solid var(--accent);outline-offset:1px;border-radius:var(--radius-sm)}
html[data-userfx="off"] .klv2 .klv2-posbar-seg{transition:none}
@media (prefers-reduced-motion:reduce){.klv2 .klv2-posbar-seg{transition:none}}
`;

export const CRAFT_V2_CSS = CRAFT_CSS;

export function injectCraftCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || !d.head || d.getElementById(CRAFT_CSS_ID)) return null;
  const el = d.createElement('style');
  el.id = CRAFT_CSS_ID;
  el.textContent = CRAFT_CSS;
  d.head.appendChild(el);
  return el;
}
