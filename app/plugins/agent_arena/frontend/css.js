// app/plugins/agent_arena/frontend/css.js · Agent Arena 主题合规样式（零裸色、全语义 token、z-index <= 200；弹窗 scrim 走 calc(var(--z-news-banner) - 1)=205 压过悬浮宠物层）
const STYLE_ATTR = 'data-agent-arena-css';

export const CSS = `
.aa-root{--aa-gap:12px;--aa-pad:12px 14px;color:var(--fg);min-height:0}
.aa-view{display:flex;flex-direction:column;gap:var(--aa-gap);min-height:0}
.aa-pop-layer{position:fixed;inset:0;z-index:190;pointer-events:none;overflow:hidden}
.aa-wf-ico{display:inline-block;width:1.08em;height:1.08em;vertical-align:-0.18em;flex:0 0 auto}
.aa-topbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:8px 14px;background:var(--card);border:1px solid var(--line);border-radius:var(--radius-md);box-shadow:var(--shadow-card),var(--card-hairline)}
.aa-topbar-l,.aa-topbar-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.aa-desk-bar{flex:1 1 100%;display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding-top:6px;border-top:1px solid var(--line-soft)}
.aa-desk-chip{display:inline-flex;align-items:stretch;height:26px;padding:0;border-radius:var(--radius-pill);border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);font-size:0.72rem;font-weight:600;overflow:hidden;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),box-shadow var(--fx-fast) var(--ease-standard)}
.aa-desk-chip.is-on{border-color:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 38%,var(--line));color:var(--fg)}
.aa-desk-chip.is-active{border-color:var(--aa-pet-c,var(--accent));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 16%,var(--card));color:var(--fg-strong);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--aa-pet-c,var(--accent)) 36%,transparent)}
.aa-desk-chk{display:inline-flex;align-items:center;justify-content:center;padding:0 6px 0 8px;border-right:1px solid var(--line-soft);cursor:pointer}
.aa-desk-chk:hover{background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 12%,var(--card2))}
.aa-desk-chk input{margin:0;accent-color:var(--aa-pet-c,var(--accent));cursor:pointer}
.aa-desk-pick{display:inline-flex;align-items:center;gap:5px;padding:0 10px 0 7px;border:0;background:transparent;color:inherit;font:inherit;cursor:pointer;white-space:nowrap}
.aa-desk-pick:hover{color:var(--fg-strong);background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 12%,transparent)}
.aa-desk-pick:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.aa-title{margin:0;font-size:0.95rem;font-weight:700;color:var(--fg-strong);display:inline-flex;align-items:center;gap:7px}
.aa-av-btn{display:inline-flex;align-items:center;justify-content:center;padding:3px;border-radius:var(--radius-sm);border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 42%,var(--line));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 10%,var(--card2));cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-av-btn:hover{border-color:var(--aa-pet-c,var(--accent));transform:scale(1.04)}
.aa-av-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.aa-icon-btn{width:28px;padding:0}
.aa-more{position:relative;display:inline-block}
.aa-more > summary{list-style:none}
.aa-more > summary::-webkit-details-marker{display:none}
.aa-more[open] > summary{border-color:var(--accent);color:var(--fg-strong);background:color-mix(in srgb,var(--accent-bg) 45%,var(--card2))}
.aa-menu-pop{position:absolute;right:0;top:calc(100% + 6px);z-index:160;min-width:196px;padding:5px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop),var(--card-hairline);display:flex;flex-direction:column;gap:2px}
.aa-menu-item{display:flex;align-items:center;gap:8px;width:100%;padding:7px 10px;border:0;border-radius:var(--radius-sm);background:transparent;color:var(--fg);font-size:0.75rem;font-weight:500;font-family:inherit;text-align:left;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.aa-menu-item:hover{background:var(--card2);color:var(--fg-strong)}
.aa-menu-item:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.aa-menu-item.is-danger{color:var(--danger-ink)}
.aa-menu-item.is-danger:hover{background:var(--danger-bg);color:var(--danger-ink)}
.aa-menu-sep{height:1px;margin:3px 4px;background:var(--line-soft)}
.aa-sel{height:28px;padding:0 10px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--fg);font-size:0.78rem;font-family:inherit;cursor:pointer}
.aa-sel:focus-visible,.aa-input:focus-visible,.aa-ta:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-btn{display:inline-flex;align-items:center;justify-content:center;gap:4px;height:28px;padding:0 10px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--fg);font-size:0.76rem;font-weight:600;font-family:inherit;cursor:pointer;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-btn:hover:not(:disabled){border-color:var(--accent);color:var(--fg-strong);background:color-mix(in srgb,var(--accent-bg) 55%,var(--card2))}
.aa-btn:active:not(:disabled){transform:scale(.97)}
.aa-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-btn:disabled{opacity:.48;cursor:not-allowed}
.aa-btn.primary{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink)}
.aa-btn.up{border-color:var(--up);background:var(--up-bg);color:var(--up-ink)}
.aa-btn.down{border-color:var(--down);background:var(--down-bg);color:var(--down-ink)}
.aa-btn.warn{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink)}
.aa-btn.danger{border-color:var(--danger);background:var(--danger-bg);color:var(--danger-ink)}
.aa-btn.mini{height:24px;padding:0 8px;font-size:0.72rem}
.aa-badge{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:var(--radius-pill);font-size:0.7rem;font-weight:600;border:1px solid var(--line);background:var(--card2);color:var(--dim);white-space:nowrap}
.aa-badge.is-online{border-color:var(--down);background:var(--down-bg);color:var(--down-ink)}
.aa-badge.is-pending{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink)}
.aa-badge.is-sleeping{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink)}
.aa-badge.is-paused{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink)}
.aa-badge.is-up{border-color:var(--up);background:var(--up-bg);color:var(--up-ink)}
.aa-badge.is-down{border-color:var(--down);background:var(--down-bg);color:var(--down-ink)}
.aa-grid{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1.25fr);gap:var(--aa-gap);align-items:start}
@media (max-width:1080px){.aa-grid{grid-template-columns:minmax(0,1fr)}}
.aa-col{display:flex;flex-direction:column;gap:var(--aa-gap);min-width:0}
.aa-card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius-md);box-shadow:var(--shadow-card),var(--card-hairline);padding:var(--aa-pad);display:flex;flex-direction:column;gap:10px;min-width:0}
.aa-card-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.aa-card-t{margin:0;font-size:0.86rem;font-weight:700;color:var(--fg-strong);display:inline-flex;align-items:center;gap:6px}
.aa-sub{font-size:0.72rem;color:var(--dim)}
.aa-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}
.aa-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.aa-up{color:var(--up)}
.aa-down{color:var(--down)}
.aa-warn{color:var(--warn-ink)}
.aa-dim{color:var(--dim)}
.aa-mood-box{display:flex;align-items:flex-start;gap:10px;padding:10px 12px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-mood-ico{font-size:1.45rem;line-height:1.1;flex:0 0 auto}
.aa-mood-body{min-width:0;flex:1 1 auto;display:flex;flex-direction:column;gap:4px}
.aa-mood-diary{font-size:0.78rem;line-height:1.5;color:var(--fg)}
.aa-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
@media (max-width:680px){.aa-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
.aa-kpi{padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:3px;min-width:0}
.aa-kpi-l{font-size:0.68rem;color:var(--dim)}
.aa-kpi-v{font-size:0.9rem;font-weight:700;color:var(--fg-strong);font-family:var(--font-num);font-variant-numeric:tabular-nums}
.aa-ap-bar{height:5px;border-radius:var(--radius-pill);background:var(--card3);overflow:hidden;margin-top:2px}
.aa-ap-fill{height:100%;border-radius:var(--radius-pill);background:var(--accent);transition:width var(--fx-base) var(--ease-standard)}
.aa-list{display:flex;flex-direction:column;gap:6px}
.aa-row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 9px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.76rem;flex-wrap:wrap}
.aa-row.is-hit{border-color:color-mix(in srgb,var(--warn) 55%,var(--line));background:color-mix(in srgb,var(--warn-bg) 28%,var(--card2))}
.aa-code-btn{display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card);color:var(--accent-ink);font-size:0.74rem;font-weight:600;cursor:pointer;font-family:var(--font-mono);transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.aa-code-btn:hover{border-color:var(--accent);background:var(--accent-bg);color:var(--fg-strong)}
.aa-code-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.aa-bubble{padding:5px 8px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--accent-bg) 35%,var(--card));border-left:2px solid var(--accent);font-size:0.73rem;color:var(--fg);line-height:1.45}
.aa-funnel{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
@media (max-width:780px){.aa-funnel{grid-template-columns:minmax(0,1fr)}}
.aa-stage{padding:9px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:6px;min-width:0}
.aa-stage-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:0.75rem;font-weight:700;color:var(--fg-strong)}
.aa-stage-item{padding:6px 7px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft);font-size:0.72rem;display:flex;flex-direction:column;gap:3px}
.aa-hw-card{padding:9px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:7px}
.aa-hw-top{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.aa-hw-tbl{width:100%;border-collapse:collapse;font-size:0.73rem}
.aa-hw-tbl th,.aa-hw-tbl td{padding:5px 6px;border-bottom:1px solid var(--line-soft);text-align:left}
.aa-hw-tbl th{color:var(--dim);font-weight:600;font-size:0.68rem}
.aa-hw-tbl td.num,.aa-hw-tbl th.num{text-align:right;font-family:var(--font-num);font-variant-numeric:tabular-nums}
.aa-form-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.aa-input,.aa-ta{padding:6px 9px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card);color:var(--fg);font-size:0.76rem;font-family:inherit;outline:none}
.aa-input{height:28px;flex:1 1 160px;min-width:120px}
.aa-ta{width:100%;min-height:110px;resize:vertical;font-family:var(--font-mono);font-size:0.72rem;line-height:1.5}
.aa-pills{display:flex;flex-wrap:wrap;gap:6px}
.aa-gem-chip{padding:3px 8px;border-radius:var(--radius-sm);font-size:0.72rem;background:var(--up-bg);color:var(--up-ink);border:1px solid color-mix(in srgb,var(--up) 35%,transparent)}
.aa-mis-chip{padding:3px 8px;border-radius:var(--radius-sm);font-size:0.72rem;background:var(--warn-bg);color:var(--warn-ink);border:1px solid color-mix(in srgb,var(--warn) 38%,transparent)}
.aa-empty{padding:18px 10px;text-align:center;color:var(--dim);font-size:0.76rem;border:1px dashed var(--line);border-radius:var(--radius-sm)}
.aa-modal-scrim{position:fixed;inset:0;z-index:calc(var(--z-news-banner) - 1);background:color-mix(in srgb,var(--bg) 62%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);display:flex;align-items:center;justify-content:center;padding:16px}
.aa-modal-scrim[hidden]{display:none}
.aa-modal{position:relative;z-index:var(--z-drawer);width:min(596px,94vw);max-height:88vh;overflow:auto;background:var(--card);border:1px solid var(--line);border-radius:var(--radius-md);box-shadow:var(--shadow-pop),var(--card-hairline);padding:14px 16px;display:flex;flex-direction:column;gap:10px}
.aa-field{display:flex;flex-direction:column;gap:4px}
.aa-field .aa-input,.aa-field .aa-sel{flex:0 0 auto;width:100%}
.aa-field label{font-size:0.72rem;color:var(--dim);font-weight:600}
.aa-ghost-banner{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 14px;border-radius:var(--radius-md);background:var(--card);border:1px dashed var(--line);color:var(--dim);font-size:0.78rem}
.aa-ghost-pill{position:fixed;right:16px;bottom:16px;z-index:125;height:28px;padding:0 11px;border-radius:var(--radius-pill);border:1px solid var(--accent);background:var(--card);color:var(--fg-strong);box-shadow:var(--shadow-pop),var(--card-hairline);display:inline-flex;align-items:center;gap:6px;font-size:0.72rem;font-weight:600;cursor:pointer;transition:transform var(--fx-fast) var(--ease-press),border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.aa-ghost-pill:hover{background:var(--accent-bg);border-color:var(--accent)}
.aa-ghost-pill:active{transform:scale(.96)}
.aa-ghost-pill:focus-visible{outline:2px solid var(--accent);outline-offset:2px;box-shadow:var(--focus-ring)}
.aa-ghost-dot{width:7px;height:7px;border-radius:50%;background:var(--down);flex:0 0 auto}
.aa-ghost-dot.is-warn{background:var(--warn)}
.aa-ghost-dot.is-up{background:var(--up)}
.aa-ghost-badge{padding:0 5px;height:16px;line-height:16px;border-radius:var(--radius-pill);background:var(--up-solid);color:var(--up-on);font-size:0.64rem;font-family:var(--font-num)}
@keyframes aaFloatUp{0%{opacity:1;transform:translate(-50%,0) scale(.92)}25%{opacity:1;transform:translate(-50%,-14px) scale(1.08)}100%{opacity:0;transform:translate(-50%,-44px) scale(.96)}}
.aa-float-pop{position:fixed;z-index:190;display:inline-flex;align-items:center;gap:3px;pointer-events:none;user-select:none;font-size:0.9rem;font-weight:800;font-family:var(--font-num);white-space:nowrap;text-shadow:var(--shadow-pop);animation:aaFloatUp calc(var(--fx-slow) * 4) var(--ease-out) forwards}
.aa-float-pop.is-gem{color:var(--up)}
.aa-float-pop.is-mistake{color:var(--warn)}
.aa-fold-btn{display:inline-flex;align-items:center;gap:6px;padding:4px 9px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);font-size:0.72rem;font-weight:600;font-family:inherit;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-fold-btn:hover{border-color:var(--accent);color:var(--fg-strong);background:color-mix(in srgb,var(--accent-bg) 45%,var(--card2))}
.aa-fold-btn:active{transform:scale(.98)}
.aa-fold-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-cnt-badge{display:inline-flex;align-items:center;gap:4px;padding:1px 6px;border-radius:var(--radius-pill);font-size:0.66rem;font-weight:700;font-family:var(--font-num);background:var(--card);border:1px solid var(--line);color:var(--fg-strong)}
.aa-cnt-badge.is-gem{border-color:color-mix(in srgb,var(--up) 45%,transparent);background:var(--up-bg);color:var(--up-ink)}
.aa-cnt-badge.is-mistake{border-color:color-mix(in srgb,var(--warn) 48%,transparent);background:var(--warn-bg);color:var(--warn-ink)}
.aa-tabs{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding-bottom:2px;border-bottom:1px solid var(--line-soft)}
.aa-tab{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 12px;border-radius:var(--radius-sm);border:1px solid transparent;background:transparent;color:var(--dim);font-size:0.78rem;font-weight:600;font-family:inherit;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.aa-tab:hover{color:var(--fg-strong);background:var(--card2)}
.aa-tab:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-tab.is-active{border-color:color-mix(in srgb,var(--accent) 48%,var(--line));background:var(--card);color:var(--fg-strong);box-shadow:var(--card-hairline)}
.aa-camp-banner{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:8px 12px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--accent-bg) 42%,var(--card));border:1px solid var(--accent);font-size:0.76rem}
.aa-prog-bar{height:6px;border-radius:var(--radius-pill);background:var(--card3);overflow:hidden}
.aa-prog-fill{height:100%;border-radius:var(--radius-pill);background:var(--accent);transition:width var(--fx-base) var(--ease-standard)}
.aa-tbl-wrap{width:100%;overflow-x:auto}
.aa-preset-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
@media (max-width:620px){.aa-preset-grid{grid-template-columns:minmax(0,1fr)}}
.aa-preset-btn{display:flex;flex-direction:column;gap:4px;padding:8px 10px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--fg);text-align:left;font-family:inherit;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-preset-btn:hover{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 45%,var(--card2))}
.aa-preset-btn:active{transform:scale(.98)}
.aa-preset-btn:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-check-row{display:flex;align-items:flex-start;gap:7px;font-size:0.75rem;color:var(--fg);line-height:1.45;cursor:pointer}
.aa-kpis-5{grid-template-columns:repeat(5,minmax(0,1fr))}
@media (max-width:860px){.aa-kpis-5{grid-template-columns:repeat(2,minmax(0,1fr))}}
.aa-chart-wrap{display:flex;flex-direction:column;gap:8px;padding:10px 12px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-legend{display:flex;align-items:center;gap:12px;flex-wrap:wrap;font-size:0.72rem;color:var(--fg)}
.aa-leg-item{display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
.aa-leg-swatch{display:inline-block;width:14px;height:3px;border-radius:var(--radius-pill);background:var(--accent)}
.aa-leg-swatch.is-sh{background:var(--warn)}
.aa-leg-swatch.is-alla{background:var(--dim)}
.aa-leg-swatch.is-s0{background:var(--accent)}
.aa-leg-swatch.is-s1{background:var(--up)}
.aa-leg-swatch.is-s2{background:var(--down)}
.aa-leg-swatch.is-s3{background:var(--purple-300)}
.aa-leg-swatch.is-s4{background:var(--cyan-300)}
.aa-leg-swatch.is-s5{background:var(--mf-orange)}
.aa-leg-swatch.is-s6{background:var(--signal-main)}
.aa-leg-swatch.is-s7{background:var(--temp-mid)}
.is-tc-amber{--aa-pet-c:var(--warn)}
.is-tc-cyan{--aa-pet-c:var(--cyan-300)}
.is-tc-violet{--aa-pet-c:var(--purple-300)}
.is-tc-coral{--aa-pet-c:var(--up)}
.is-tc-mint{--aa-pet-c:var(--down)}
.is-tc-sakura{--aa-pet-c:var(--signal-main)}
.is-tc-cobalt{--aa-pet-c:var(--accent)}
.is-tc-tangerine{--aa-pet-c:var(--mf-orange)}
.aa-leg-swatch[class*="is-tc-"],.aa-tc-dot{background:var(--aa-pet-c,var(--accent))}
.aa-tc-dot{display:inline-block;width:10px;height:10px;border-radius:50%;flex:0 0 auto}
.aa-tc-pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:var(--radius-pill);font-size:0.7rem;font-weight:600;border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 52%,var(--line));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 14%,var(--card2));color:var(--fg-strong)}
.aa-px-av{display:inline-block;vertical-align:middle;flex:0 0 auto;image-rendering:pixelated}
.aa-px-av .px-P{fill:var(--aa-pet-c,var(--accent))}
.aa-px-av .px-L{fill:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 56%,var(--fg-strong))}
.aa-px-av .px-D{fill:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 62%,var(--bg))}
.aa-px-av .px-K{fill:color-mix(in srgb,var(--fg-strong) 84%,var(--bg))}
.aa-px-av .px-W{fill:var(--fg-strong)}
.aa-px-av .px-A{fill:var(--mf-orange)}
.aa-tc-grid,.aa-av-grid,.aa-skin-gallery{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}
@media (max-width:620px){.aa-tc-grid,.aa-av-grid,.aa-skin-gallery{grid-template-columns:repeat(2,minmax(0,1fr))}}
.aa-tc-opt,.aa-av-pick{display:inline-flex;align-items:center;gap:6px;padding:6px 8px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--fg);font-size:0.73rem;font-family:inherit;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.aa-tc-opt input{margin:0;accent-color:var(--accent)}
.aa-tc-opt.is-sel,.aa-av-pick.is-sel{border-color:var(--aa-pet-c,var(--accent));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 16%,var(--card2));color:var(--fg-strong)}
.aa-tc-opt.is-taken,.aa-av-pick.is-taken,.aa-skin-card.is-taken{opacity:.45;cursor:not-allowed;transform:none}
.aa-skin-card{display:flex;align-items:center;gap:8px;padding:7px 9px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);background:var(--card2);color:var(--fg);font-family:inherit;text-align:left;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-skin-card:hover:not(:disabled):not(.is-taken){border-color:color-mix(in srgb,var(--accent) 52%,var(--line));background:color-mix(in srgb,var(--accent-bg) 32%,var(--card2))}
.aa-skin-card:active:not(:disabled):not(.is-taken){transform:scale(.98)}
.aa-skin-card:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-skin-card.is-sel{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 52%,var(--card2));color:var(--fg-strong);box-shadow:var(--card-hairline)}
.aa-skin-fig{width:36px;height:36px;object-fit:contain;flex:0 0 auto;pointer-events:none}
.aa-skin-meta{display:flex;flex-direction:column;gap:1px;min-width:0}
.aa-skin-name{font-size:0.74rem;font-weight:700;color:var(--fg-strong);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.aa-skin-tag{font-size:0.64rem;color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.aa-av-preview{padding:10px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);display:inline-flex;align-items:center;justify-content:center}
.aa-perf-canvas{display:block;width:100%;height:220px;cursor:crosshair}
.aa-derby-canvas{height:240px}
.aa-diversity-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:8px 11px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.74rem;color:var(--fg)}
.aa-diversity-bar.is-warn{border-color:var(--warn);background:color-mix(in srgb,var(--warn-bg) 38%,var(--card2))}
.aa-diversity-bar.is-diverse{border-color:color-mix(in srgb,var(--accent) 52%,var(--line));background:color-mix(in srgb,var(--accent-bg) 30%,var(--card2))}
.aa-cf-card{padding:10px 12px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:8px}
.aa-cf-sides{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
@media (max-width:740px){.aa-cf-sides{grid-template-columns:minmax(0,1fr)}}
.aa-cf-side{padding:7px 9px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:4px}
.aa-audit-row{padding:9px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:6px}
.aa-audit-cmp{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;font-size:0.74rem;color:var(--fg)}
@media (max-width:720px){.aa-audit-cmp{grid-template-columns:minmax(0,1fr)}}
.aa-style-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
@media (max-width:820px){.aa-style-grid{grid-template-columns:minmax(0,1fr)}}
.aa-sentinel-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:7px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.73rem}
@keyframes aaHsRing{0%{transform:scale(.85);opacity:.85}75%{transform:scale(2.15);opacity:0}100%{transform:scale(2.3);opacity:0}}
.aa-hs-radar{display:flex;align-items:center;gap:12px;padding:11px 13px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--accent-bg) 40%,var(--card2));border:1px solid var(--accent)}
.aa-hs-radar.is-awake{background:color-mix(in srgb,var(--warn-bg) 45%,var(--card2));border-color:var(--warn)}
.aa-hs-radar.is-connected{background:color-mix(in srgb,var(--down-bg) 48%,var(--card2));border-color:var(--down)}
.aa-hs-beacon{position:relative;width:26px;height:26px;flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center}
.aa-hs-dot{width:11px;height:11px;border-radius:50%;background:var(--accent-solid)}
.aa-hs-ring{position:absolute;inset:3px;border-radius:50%;border:2px solid var(--accent-solid);animation:aaHsRing 1600ms ease-out infinite}
.aa-hs-radar.is-awake .aa-hs-dot{background:var(--warn)}
.aa-hs-radar.is-awake .aa-hs-ring{border-color:var(--warn)}
.aa-hs-radar.is-connected .aa-hs-dot{background:var(--down-solid)}
.aa-hs-radar.is-connected .aa-hs-ring{border-color:var(--down-solid)}
.aa-hs-txt{flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:4px}
.aa-hs-steps{display:flex;flex-direction:column;gap:5px}
.aa-hs-step{display:flex;align-items:center;gap:8px;padding:6px 9px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.73rem;color:var(--dim)}
.aa-hs-step > span:first-child{width:18px;height:18px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-family:var(--font-mono);font-size:0.68rem;font-weight:700;background:var(--card3);color:var(--dim);flex:0 0 auto}
.aa-hs-step.is-cur{border-color:var(--accent);color:var(--fg-strong);background:color-mix(in srgb,var(--accent-bg) 32%,var(--card2))}
.aa-hs-step.is-cur > span:first-child{background:var(--accent-solid);color:var(--accent-on)}
.aa-hs-step.is-done{color:var(--fg)}
.aa-hs-step.is-done > span:first-child{background:var(--down-bg);color:var(--down-ink);border:1px solid var(--down)}
.aa-hs-fold{border:1px dashed var(--line);border-radius:var(--radius-sm);padding:6px 9px;background:var(--card2)}
.aa-hs-fold > summary{font-size:0.72rem;color:var(--dim);cursor:pointer;font-weight:600;user-select:none}
.aa-hs-fold[open] > summary{margin-bottom:6px;color:var(--fg)}
.aa-sp-sec{display:flex;flex-direction:column;gap:6px;margin-top:4px}
.aa-sp-sec-t{font-size:0.74rem;font-weight:700;color:var(--fg-strong)}
.aa-sp-item{padding:9px 11px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:5px}
.aa-sp-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.aa-sp-title{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:0.76rem;color:var(--fg-strong)}
.aa-sp-dropzone{padding:14px 12px;border-radius:var(--radius-sm);border:1.5px dashed var(--line);background:var(--card2);text-align:center;cursor:pointer;display:flex;flex-direction:column;gap:4px;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-sp-dropzone:hover,.aa-sp-dropzone.is-over{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 38%,var(--card2))}
.aa-sp-dropzone:active{transform:scale(.99)}
.aa-sp-dropzone:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-sp-dropzone.is-disabled{opacity:.6;cursor:not-allowed}
.aa-sp-drop-title{font-size:0.78rem;font-weight:700;color:var(--fg-strong)}
.aa-str-box{display:flex;flex-direction:column;gap:8px;padding:10px 12px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-xp-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.aa-lv-badge{display:inline-flex;align-items:center;padding:2px 8px;border-radius:var(--radius-pill);font-size:0.72rem;font-weight:800;font-family:var(--font-num);border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 56%,var(--line));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 18%,var(--card));color:var(--fg-strong)}
.aa-lv-title{font-size:0.8rem;color:var(--fg-strong)}
.aa-xp-bar{height:6px;border-radius:var(--radius-pill);background:var(--card3);overflow:hidden}
.aa-xp-fill{height:100%;border-radius:var(--radius-pill);background:var(--aa-pet-c,var(--accent));transition:width var(--fx-base) var(--ease-standard)}
.aa-str-grid{display:grid;grid-template-columns:minmax(180px,0.95fr) minmax(0,1.15fr);gap:10px;align-items:center}
@media (max-width:640px){.aa-str-grid{grid-template-columns:minmax(0,1fr)}}
.aa-radar-box{display:flex;align-items:center;justify-content:center;padding:4px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft)}
.aa-radar-svg{width:100%;max-width:228px;height:auto;display:block;overflow:visible}
.aa-radar-grid{fill:none;stroke:var(--line-soft);stroke-width:1}
.aa-radar-grid.is-mid{stroke:var(--line);stroke-dasharray:3 2}
.aa-radar-axis{stroke:var(--line-soft);stroke-width:1}
.aa-radar-area{fill:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 24%,transparent);stroke:var(--aa-pet-c,var(--accent));stroke-width:2;stroke-linejoin:round}
.aa-radar-svg.is-placeholder .aa-radar-area{fill:color-mix(in srgb,var(--dim) 14%,transparent);stroke:var(--dim);stroke-dasharray:4 3}
.aa-radar-dot{fill:var(--aa-pet-c,var(--accent));stroke:var(--card);stroke-width:1.5}
.aa-radar-svg.is-placeholder .aa-radar-dot{fill:var(--dim)}
.aa-radar-lbl{font-size:10.5px;fill:var(--dim);font-weight:600}
.aa-radar-val{fill:var(--fg-strong);font-family:var(--font-num);font-weight:700}
.aa-str-detail{display:flex;flex-direction:column;gap:6px;min-width:0}
.aa-str-score-hd{display:flex;align-items:baseline;justify-content:space-between;gap:6px}
.aa-str-overall{font-size:1.05rem;font-weight:800;color:var(--fg-strong)}
.aa-str-dims{display:flex;flex-direction:column;gap:4px}
.aa-str-dim{display:grid;grid-template-columns:34px minmax(0,1fr) 34px;align-items:center;gap:6px;font-size:0.71rem}
.aa-str-dim-k{color:var(--dim);font-weight:600}
.aa-str-dim-bar{height:5px;border-radius:var(--radius-pill);background:var(--card3);overflow:hidden}
.aa-str-dim-fill{height:100%;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 78%,var(--accent));transition:width var(--fx-base) var(--ease-standard)}
.aa-str-dim-v{text-align:right;color:var(--fg-strong);font-weight:700}
.aa-str-tags{display:flex;flex-wrap:wrap;gap:5px}
.aa-str-tag{display:inline-flex;align-items:center;padding:2px 8px;border-radius:var(--radius-pill);font-size:0.69rem;font-weight:700;border:1px solid var(--line);background:var(--card);color:var(--fg)}
.aa-str-tag.is-warn{border-color:color-mix(in srgb,var(--warn) 55%,var(--line));background:var(--warn-bg);color:var(--warn-ink)}
.aa-str-tag.is-up{border-color:color-mix(in srgb,var(--up) 48%,var(--line));background:var(--up-bg);color:var(--up-ink)}
.aa-str-tag.is-accent{border-color:color-mix(in srgb,var(--accent) 48%,var(--line));background:var(--accent-bg);color:var(--accent-ink)}
.aa-str-verdict{padding:5px 8px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 10%,var(--card));border-left:2px solid var(--aa-pet-c,var(--accent));font-size:0.73rem;color:var(--fg-strong);line-height:1.45}
.aa-hs-radar.is-failed{background:color-mix(in srgb,var(--danger-bg) 48%,var(--card2));border-color:var(--danger)}
.aa-hs-radar.is-failed .aa-hs-dot{background:var(--danger)}
.aa-hs-radar.is-failed .aa-hs-ring{border-color:var(--danger);animation:none}
.aa-kpis-6{grid-template-columns:repeat(6,minmax(0,1fr))}
@media (max-width:1120px){.aa-kpis-6{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:640px){.aa-kpis-6{grid-template-columns:repeat(2,minmax(0,1fr))}}
.aa-rep-dims{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px}
@media (max-width:920px){.aa-rep-dims{grid-template-columns:repeat(2,minmax(0,1fr))}}
.aa-rep-player{display:flex;flex-direction:column;gap:8px;padding:10px 12px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--accent-bg) 22%,var(--card2));border:1px solid color-mix(in srgb,var(--accent) 40%,var(--line))}
.aa-rep-slider{width:100%;accent-color:var(--accent);cursor:pointer;margin:0}
.aa-rep-now{display:flex;flex-direction:column;gap:5px;padding:7px 9px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft);font-size:0.74rem}
.aa-rep-list{display:flex;flex-direction:column;gap:6px;max-height:420px;overflow-y:auto}
.aa-rep-row{display:flex;flex-direction:column;gap:4px;padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-rep-row:hover,.aa-rep-tr:hover td{background:color-mix(in srgb,var(--accent-bg) 30%,var(--card2))}
.aa-rep-row:active{transform:scale(.995)}
.aa-rep-row:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-rep-row.is-cur{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 42%,var(--card));box-shadow:inset 3px 0 0 var(--accent-solid)}
.aa-rep-tr{cursor:pointer;transition:background var(--fx-fast) var(--ease-standard)}
.aa-rep-tr.is-cur td{background:color-mix(in srgb,var(--accent-bg) 42%,var(--card));color:var(--fg-strong)}
.aa-sib-wrap{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.aa-sib-bar{display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap}
.aa-sib-pill{display:inline-flex;align-items:center;gap:5px;height:26px;padding:0 9px 0 6px;border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 36%,var(--line));background:var(--card2);color:var(--fg);font-size:0.72rem;font-weight:600;font-family:inherit;cursor:pointer;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-sib-pill:hover:not(:disabled){border-color:var(--aa-pet-c,var(--accent));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 14%,var(--card2));color:var(--fg-strong)}
.aa-sib-pill:active:not(:disabled){transform:scale(.97)}
.aa-sib-pill:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-sib-pill.is-active{border-color:var(--aa-pet-c,var(--accent));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 20%,var(--card));color:var(--fg-strong);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--aa-pet-c,var(--accent)) 38%,transparent)}
.aa-sib-pill.is-cur-seat{border-color:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 68%,var(--line));background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 10%,var(--card2))}
.aa-mode-seg{display:inline-flex;align-items:center;gap:3px;padding:2px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-evo-reg-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
@media (max-width:780px){.aa-evo-reg-grid{grid-template-columns:1fr}}
.aa-evo-reg{display:flex;flex-direction:column;gap:4px;padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-evo-reg.is-now{border-color:color-mix(in srgb,var(--accent) 55%,var(--line));background:color-mix(in srgb,var(--accent-bg) 28%,var(--card2))}
.aa-evo-micro{display:flex;flex-wrap:wrap;gap:6px}
.aa-evo-pb{display:flex;flex-direction:column;gap:6px;padding:9px 11px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-evo-bar{height:5px;border-radius:var(--radius-pill);background:var(--card3);overflow:hidden}
.aa-evo-bar>span{display:block;height:100%;border-radius:var(--radius-pill);background:var(--accent-solid);transition:width var(--fx-base) var(--ease-standard)}
.aa-evo-cmp{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;font-size:0.74rem}
@media (max-width:720px){.aa-evo-cmp{grid-template-columns:1fr}}
.aa-evo-bottom{display:flex;flex-direction:column;gap:8px}
.aa-evo-fold{padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.74rem}
.aa-evo-fold>summary{cursor:pointer;font-weight:600;color:var(--fg-strong);transition:color var(--fx-fast) var(--ease-standard)}
.aa-evo-fold>summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:var(--radius-sm)}
.aa-evo-jrow{padding:4px 0;border-top:1px solid var(--line-soft);color:var(--fg);line-height:1.45}
.aa-clamp2{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.45}
.aa-tool-chip{display:inline-flex;align-items:center;padding:1px 7px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);color:var(--dim);font-size:0.68rem}
.aa-sg{display:flex;flex-direction:column;gap:6px;padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-sg-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.aa-ladder{display:flex;flex-direction:column;gap:2px;margin-left:4px;padding-left:10px;border-left:2px solid var(--line-soft)}
.aa-ladder-row{display:grid;grid-template-columns:14px 52px 58px minmax(0,1fr) auto;align-items:center;gap:8px;padding:3px 6px;border-radius:var(--radius-sm);font-size:0.74rem;color:var(--fg);transition:background var(--fx-fast) var(--ease-standard)}
.aa-ladder-row:hover{background:color-mix(in srgb,var(--accent-bg) 40%,transparent)}
.aa-ladder-dir{font-size:0.66rem;text-align:center;color:var(--dim)}
.aa-ladder-px{font-weight:700;color:var(--fg-strong);text-align:right}
.aa-ladder-lbl{font-size:0.68rem;color:var(--dim)}
.aa-ladder-note{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.aa-ladder-row.is-up .aa-ladder-dir,.aa-ladder-row.is-up .aa-ladder-px{color:var(--up)}
.aa-ladder-row.is-down .aa-ladder-dir,.aa-ladder-row.is-down .aa-ladder-px{color:var(--down)}
.aa-ladder-row.is-off{opacity:.55}
.aa-hwg{display:flex;flex-direction:column;gap:6px;padding:9px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-hwg-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding-bottom:6px;border-bottom:1px solid var(--line-soft)}
.aa-hwg-flat{font-size:0.78rem;color:var(--fg-strong)}
.aa-hwg-rows{display:flex;flex-direction:column;gap:2px}
.aa-hwr{display:flex;flex-direction:column;gap:6px;padding:4px 6px;border-radius:var(--radius-sm);transition:background var(--fx-fast) var(--ease-standard)}
.aa-hwr:hover,.aa-hwr.is-open{background:var(--card)}
.aa-hwr-line{display:grid;grid-template-columns:auto auto minmax(0,1fr) auto auto;align-items:center;gap:8px}
.aa-hwr-date{white-space:nowrap}
.aa-hwr-txt{min-width:0;padding:2px 0;border:0;background:none;color:var(--fg);font:inherit;font-size:0.75rem;text-align:left;cursor:pointer;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border-radius:var(--radius-sm);transition:color var(--fx-fast) var(--ease-standard)}
.aa-hwr-txt:hover{color:var(--fg-strong)}
.aa-hwr-txt:active{opacity:.75}
.aa-hwr-txt:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.aa-hwr.is-open .aa-hwr-txt{white-space:normal;line-height:1.5}
.aa-hwr-ret{min-width:58px;text-align:right;font-size:0.76rem}
.aa-hwr-ops{display:inline-flex;gap:4px}
.aa-btn.mini.icon{width:26px;padding:0}
.aa-hwr-more{display:none;flex-direction:column;gap:6px;padding:2px 0 4px 4px}
.aa-hwr.is-open .aa-hwr-more{display:flex}
.aa-hwr-thesis{font-size:0.73rem;color:var(--dim);line-height:1.55;padding-left:8px;border-left:2px solid var(--line-soft)}
.aa-live-px{display:inline-flex;align-items:center;gap:5px;font-size:0.76rem;white-space:nowrap}
.aa-ladder-row.is-nearest{background:color-mix(in srgb,var(--accent-bg) 55%,transparent);box-shadow:inset 2px 0 0 var(--accent)}
.aa-ladder-row.is-triggered{background:color-mix(in srgb,var(--warn-bg) 45%,transparent);box-shadow:inset 2px 0 0 var(--warn)}
.aa-ladder-end{display:inline-flex;align-items:center;justify-content:flex-end;gap:4px}
.aa-ladder-dist{font-size:0.68rem;color:var(--dim);white-space:nowrap}
.aa-near-tag{display:inline-flex;align-items:center;padding:1px 6px;border-radius:var(--radius-pill);font-size:0.66rem;font-weight:600;white-space:nowrap;border:1px solid var(--accent);background:var(--accent-bg);color:var(--accent-ink)}
.aa-near-tag.is-close,.aa-near-tag.is-hit{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink)}
.aa-ladder-now{display:flex;align-items:center;gap:6px;margin:2px 0}
.aa-ladder-now-line{flex:1;height:0;border-top:1px dashed var(--accent)}
.aa-ladder-now-tag{font-size:0.66rem;font-weight:700;color:var(--accent-ink);white-space:nowrap}
.aa-hwr-chev{display:inline-block;margin-right:4px;color:var(--dim);transition:transform var(--fx-fast) var(--ease-standard)}
.aa-hwr.is-open .aa-hwr-chev{transform:rotate(90deg)}
.aa-hwr-ret.is-muted{color:var(--dim);font-weight:400}
.aa-host-wrap{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.aa-host-tabs{display:inline-flex;align-items:center;gap:4px;flex-wrap:wrap}
.aa-host-tab{height:24px;padding:0 9px;border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:0.71rem;font-weight:600;font-family:inherit;cursor:pointer;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-host-tab:hover{border-color:var(--accent);color:var(--fg-strong)}
.aa-host-tab:active{transform:scale(.97)}
.aa-host-tab:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-host-tab.is-active{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink)}
.aa-host-card{display:flex;flex-direction:column;gap:8px;padding:11px 13px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line)}
.aa-host-card-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:0.8rem;color:var(--fg-strong)}
.aa-host-card-body{font-size:0.75rem;line-height:1.5;color:var(--fg)}
.aa-host-cap-pills{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.aa-wake-row{display:flex;flex-direction:column;gap:4px;padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-wake-row.is-disabled{opacity:.76;border-style:dashed;border-color:var(--line)}
.aa-wake-label{display:inline-flex;align-items:center;gap:7px;font-size:0.75rem;color:var(--fg-strong);cursor:pointer}
.aa-wake-row.is-disabled .aa-wake-label{cursor:not-allowed;color:var(--dim)}
.aa-switch-input{margin:0;accent-color:var(--accent);cursor:pointer}
.aa-switch-input:disabled{cursor:not-allowed}
.aa-switch-input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media (max-width:780px){.aa-hwr-line{grid-template-columns:auto minmax(0,1fr) auto auto}.aa-hwr-date{display:none}}
`;

export function ensureArenaCss() {
  if (typeof document === 'undefined') return;
  let st = document.querySelector(`style[${STYLE_ATTR}="1"]`);
  if (!st) {
    st = document.createElement('style');
    st.setAttribute(STYLE_ATTR, '1');
    document.head.appendChild(st);
  }
  if (st.textContent !== CSS) st.textContent = CSS;
}
