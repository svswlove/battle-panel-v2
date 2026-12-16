// ths_sync 前端样式（100% 遵守 themes/SPEC.md：零裸 hex/rgba、标准动效 token、z-index<=200）
export const STYLE_ID = 'ths-sync-ext-css';

export const CSS = `
.ths-bar{display:inline-flex;align-items:center;border:1px solid var(--line);border-radius:var(--radius-pill);overflow:hidden;background:var(--card2)}
.ths-pill,.ths-sync-now{border:0;background:transparent;color:var(--dim);font:inherit;font-size:0.72rem;padding:2px 9px;cursor:pointer;line-height:1.55;display:inline-flex;align-items:center;gap:5px;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.ths-sync-now{border-left:1px solid var(--line-soft);padding:2px 8px}
.ths-pill:hover,.ths-sync-now:hover{color:var(--fg-strong);background:color-mix(in srgb,var(--accent) 10%,transparent)}
.ths-pill.is-ok{color:var(--accent-ink)}
.ths-pill.is-warn{color:var(--warn-ink);background:var(--warn-bg)}
.ths-pill.is-danger{color:var(--danger-ink);background:var(--danger-bg);font-weight:600}
.ths-pill.is-busy,.ths-sync-now:disabled{opacity:0.6;cursor:wait}
.ths-dot{width:6px;height:6px;border-radius:50%;background:var(--dim);flex:0 0 auto}
.ths-pill.is-ok .ths-dot{background:var(--accent-solid)}
.ths-pill.is-warn .ths-dot{background:var(--warn-solid)}
.ths-pill.is-danger .ths-dot{background:var(--danger-solid)}
.ths-gdot{width:6px;height:6px;border-radius:50%;flex:0 0 auto;background:var(--accent-solid);box-shadow:0 0 0 2px color-mix(in srgb,var(--accent-solid) 24%,transparent)}
.wl-group.is-on .ths-gdot{background:var(--accent-on);box-shadow:0 0 0 2px color-mix(in srgb,var(--accent-on) 30%,transparent)}
.wl-group.is-ths-two-way .ths-gdot{animation:thsPulse 2.8s ease-in-out infinite}
.wl-group.is-ths-push .ths-gdot{background:var(--accent-solid);opacity:0.9}
.wl-group.is-ths-pull .ths-gdot{background:var(--warn-solid);box-shadow:0 0 0 2px color-mix(in srgb,var(--warn-solid) 24%,transparent)}
.wl-group.is-ths-pending{border-color:color-mix(in srgb,var(--warn-solid) 70%,var(--border-color));animation:thsPendingBorder 1.8s ease-in-out infinite}
.wl-group.is-ths-pending .ths-gdot{background:var(--warn-solid);animation:thsPulse 1.1s ease-in-out infinite}
.wl-group.is-ths-confirm{border-color:color-mix(in srgb,var(--danger-solid) 75%,var(--border-color))}
.wl-group.is-ths-confirm .ths-gdot{background:var(--danger-solid);box-shadow:0 0 0 2px color-mix(in srgb,var(--danger-solid) 32%,transparent);animation:thsPulse 1s ease-in-out infinite}
.wl-group.is-ths-syncing::after{content:'';position:absolute;left:0;right:0;bottom:0;height:2px;background:linear-gradient(90deg,transparent,var(--accent-solid),transparent);animation:thsSweep 1.1s linear infinite;pointer-events:none}
.wl-group.is-on.is-ths-syncing::after{background:linear-gradient(90deg,transparent,var(--accent-on),transparent)}
.wl-group.is-ths-done{box-shadow:0 0 0 2px color-mix(in srgb,var(--accent-solid) 42%,transparent)}
@keyframes thsPulse{0%,100%{transform:scale(1);opacity:0.95}50%{transform:scale(1.25);opacity:0.55}}
@keyframes thsPendingBorder{0%,100%{box-shadow:0 0 0 0 color-mix(in srgb,var(--warn-solid) 0%,transparent)}50%{box-shadow:0 0 0 2px color-mix(in srgb,var(--warn-solid) 28%,transparent)}}
@keyframes thsSweep{0%{transform:translateX(-100%)}100%{transform:translateX(100%)}}
@media (prefers-reduced-motion:reduce){.wl-group.is-ths-two-way .ths-gdot,.wl-group.is-ths-pending,.wl-group.is-ths-pending .ths-gdot,.wl-group.is-ths-confirm .ths-gdot,.wl-group.is-ths-syncing::after{animation:none}}

.ths-mask{position:fixed;inset:0;z-index:180;display:flex;align-items:center;justify-content:center;padding:16px;background:color-mix(in srgb,var(--bg) 68%,transparent);backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px)}
.ths-dlg{width:min(520px,96vw);max-height:88vh;overflow:auto;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:var(--radius-lg);box-shadow:var(--shadow-pop);padding:16px 18px;display:flex;flex-direction:column;gap:12px;font-size:0.82rem}
.ths-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-bottom:8px;border-bottom:1px solid var(--line-soft)}
.ths-title{margin:0;font-size:0.96rem;font-weight:600;color:var(--fg-strong)}
.ths-close,.ths-btn,.ths-mini{border:1px solid var(--line);background:var(--card2);color:var(--fg);border-radius:var(--radius-sm);cursor:pointer;font:inherit;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),opacity var(--fx-fast) var(--ease-standard)}
.ths-close{padding:2px 8px;color:var(--dim)}
.ths-btn{padding:6px 13px;font-size:0.8rem;font-weight:500}
.ths-mini{padding:2px 8px;font-size:0.72rem;color:var(--dim)}
.ths-mini:hover,.ths-close:hover{color:var(--fg-strong);border-color:var(--accent)}
.ths-btn.is-pri{background:var(--accent);border-color:var(--accent);color:var(--accent-on);font-weight:600}
.ths-btn.is-danger{background:var(--danger-solid);border-color:var(--danger-solid);color:var(--danger-on);font-weight:600}
.ths-btn:disabled,.ths-mini:disabled,.ths-close:disabled{opacity:0.5;cursor:not-allowed}
.ths-pill:focus-visible,.ths-sync-now:focus-visible,.ths-close:focus-visible,.ths-btn:focus-visible,.ths-mini:focus-visible,.ths-link:focus-visible,.ths-adv summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.ths-pill:active,.ths-sync-now:active,.ths-close:active,.ths-btn:active,.ths-mini:active{transform:scale(0.98)}

.ths-box{background:var(--card2);border:1px solid var(--line-soft);border-radius:var(--radius-md);padding:10px 12px;display:flex;flex-direction:column;gap:8px}
.ths-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.ths-lbl{font-size:0.74rem;color:var(--dim);line-height:1.45}
.ths-strong{color:var(--fg-strong);font-weight:600}
.ths-stat{padding:8px 10px;border-radius:var(--radius-sm);font-size:0.76rem;line-height:1.45;border:1px solid var(--line-soft);background:var(--card)}
.ths-stat.is-ok{background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent-solid) 42%,transparent);color:var(--accent-ink)}
.ths-stat.is-warn{background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn-solid) 45%,transparent);color:var(--warn-ink)}
.ths-stat.is-err{background:var(--danger-bg);border-color:color-mix(in srgb,var(--danger-solid) 48%,transparent);color:var(--danger-ink)}
.ths-link{border:0;background:transparent;color:var(--accent);cursor:pointer;font:inherit;font-size:0.74rem;padding:0;text-decoration:underline}

.ths-glist{display:flex;flex-direction:column;gap:6px;max-height:210px;overflow:auto}
.ths-grow{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 8px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft)}
.ths-gchk{display:inline-flex;align-items:center;gap:7px;cursor:pointer;flex:1;min-width:0}
.ths-gchk span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ths-gcnt{font-size:0.7rem;color:var(--dim);font-family:var(--font-mono)}
.ths-sel,.ths-in,.ths-ta{padding:5px 8px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card);color:var(--fg);font:inherit;font-size:0.76rem}
.ths-in,.ths-ta{width:100%;box-sizing:border-box}
.ths-ta{min-height:58px;resize:vertical;font-family:var(--font-mono);font-size:0.72rem}
.ths-sel:focus,.ths-in:focus,.ths-ta:focus{outline:none;border-color:var(--accent)}

.ths-adv{border:1px solid var(--line-soft);border-radius:var(--radius-md);background:var(--card2);padding:8px 12px}
.ths-adv summary{cursor:pointer;font-size:0.76rem;color:var(--dim);font-weight:500;user-select:none}
.ths-adv[open] summary{color:var(--fg-strong);margin-bottom:10px;padding-bottom:6px;border-bottom:1px solid var(--line-soft)}
.ths-adv-body{display:flex;flex-direction:column;gap:10px}
.ths-subsec{border-top:1px dashed var(--line-soft);padding-top:8px;display:flex;flex-direction:column;gap:6px}
.ths-hist{display:flex;flex-direction:column;gap:4px;font-size:0.72rem;color:var(--dim);font-family:var(--font-mono)}
.ths-ft{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding-top:4px}
.ths-ft-r{display:flex;align-items:center;gap:8px}
`;

export function ensureStyle() {
  if (typeof document === 'undefined' || document.getElementById(STYLE_ID)) return;
  const s = document.createElement('style');
  s.id = STYLE_ID;
  s.textContent = CSS;
  document.head.appendChild(s);
}
