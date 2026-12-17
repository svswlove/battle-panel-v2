// app/plugins/agent_arena/frontend/css.js · Agent Arena 主题合规样式（零裸色、全语义 token、z-index <= 200）
const STYLE_ATTR = 'data-agent-arena-css';

export const CSS = `
.aa-root{--aa-gap:12px;--aa-pad:12px 14px;color:var(--fg);min-height:0}
.aa-view{display:flex;flex-direction:column;gap:var(--aa-gap);min-height:0}
.aa-pop-layer{position:fixed;inset:0;z-index:190;pointer-events:none;overflow:hidden}
.aa-wf-ico{display:inline-block;width:1.08em;height:1.08em;vertical-align:-0.18em;flex:0 0 auto}
.aa-topbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:10px 14px;background:var(--card);border:1px solid var(--line);border-radius:var(--radius-md);box-shadow:var(--shadow-card),var(--card-hairline)}
.aa-topbar-l,.aa-topbar-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.aa-title{margin:0;font-size:0.98rem;font-weight:700;color:var(--fg-strong);display:inline-flex;align-items:center;gap:6px}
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
.aa-badge.is-paused{border-color:var(--danger);background:var(--danger-bg);color:var(--danger-ink)}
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
.aa-row.is-hit{border-color:var(--warn);background:color-mix(in srgb,var(--warn-bg) 52%,var(--card2))}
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
.aa-modal-scrim{position:fixed;inset:0;z-index:var(--z-scrim);background:color-mix(in srgb,var(--bg) 62%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);display:flex;align-items:center;justify-content:center;padding:16px}
.aa-modal-scrim[hidden]{display:none}
.aa-modal{position:relative;z-index:var(--z-drawer);width:min(580px,94vw);max-height:86vh;overflow:auto;background:var(--card);border:1px solid var(--line);border-radius:var(--radius-md);box-shadow:var(--shadow-pop),var(--card-hairline);padding:14px 16px;display:flex;flex-direction:column;gap:10px}
.aa-field{display:flex;flex-direction:column;gap:4px}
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
.aa-tabs{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.aa-tab{display:inline-flex;align-items:center;gap:6px;height:32px;padding:0 13px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card);color:var(--dim);font-size:0.78rem;font-weight:600;font-family:inherit;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-tab:hover{border-color:var(--accent);color:var(--fg-strong)}
.aa-tab:active{transform:scale(.98)}
.aa-tab:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-tab.is-active{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink)}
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
.aa-perf-canvas{display:block;width:100%;height:220px;cursor:crosshair}
.aa-audit-row{padding:9px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:6px}
.aa-audit-cmp{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;font-size:0.74rem;color:var(--fg)}
@media (max-width:720px){.aa-audit-cmp{grid-template-columns:minmax(0,1fr)}}
.aa-style-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
@media (max-width:820px){.aa-style-grid{grid-template-columns:minmax(0,1fr)}}
.aa-sentinel-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:7px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.73rem}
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
