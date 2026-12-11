// Tabbed workbench + summary strip styles (100% themes.css tokens, zero bare colors).

export const WORKBENCH_CSS = `
.it-card .it-wb{margin-top:16px;padding:12px 14px;border-radius:var(--radius-lg);border:var(--border-w,1px) var(--border-style,solid) var(--line-soft);background:color-mix(in srgb,var(--card) 74%,transparent);box-shadow:var(--shadow-card);backdrop-filter:blur(var(--pop-blur,16px))}
.it-card .it-wb-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding-bottom:10px;border-bottom:1px solid var(--line-soft);margin-bottom:12px}
.it-card .it-wb-strip{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.it-card .it-wb-pill{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:var(--radius-pill);border:1px solid var(--line-soft);background:color-mix(in srgb,var(--card2) 80%,transparent);font-size:11px;line-height:1.35;color:var(--fg);font-variant-numeric:tabular-nums;white-space:nowrap}
.it-card .it-wb-pill .k{color:var(--dim)}
.it-card .it-wb-pill .v{color:var(--fg-strong);font-weight:700;font-family:var(--font-num)}
.it-card .it-wb-pill.tone-up{border-color:color-mix(in srgb,var(--up) 40%,var(--line-soft));background:var(--up-bg);color:var(--up-ink)}
.it-card .it-wb-pill.tone-up .v{color:var(--up-ink)}
.it-card .it-wb-pill.tone-down{border-color:color-mix(in srgb,var(--down) 40%,var(--line-soft));background:var(--down-bg);color:var(--down-ink)}
.it-card .it-wb-pill.tone-down .v{color:var(--down-ink)}
.it-card .it-wb-pill.tone-warn{border-color:color-mix(in srgb,var(--warn) 42%,var(--line-soft));background:var(--warn-bg);color:var(--warn-ink)}
.it-card .it-wb-pill.tone-warn .v{color:var(--warn-ink)}
.it-card .it-wb-pill.tone-danger{border-color:color-mix(in srgb,var(--danger) 42%,var(--line-soft));background:var(--danger-bg);color:var(--danger-ink)}
.it-card .it-wb-pill.tone-danger .v{color:var(--danger-ink)}
.it-card .it-wb-pill.tone-accent{border-color:color-mix(in srgb,var(--accent) 42%,var(--line-soft));background:var(--accent-bg);color:var(--accent-ink)}
.it-card .it-wb-pill.tone-accent .v{color:var(--accent-ink)}
.it-card .it-wb-tabs{display:inline-flex;align-items:center;gap:4px;padding:3px;border-radius:var(--radius-md);border:1px solid var(--line-soft);background:color-mix(in srgb,var(--card2) 86%,transparent);flex-wrap:wrap}
.it-card .it-wb-tab{display:inline-flex;align-items:center;gap:6px;padding:6px 12px;border:none;border-radius:var(--radius-sm);background:transparent;color:var(--dim);font-size:12px;font-weight:600;font-family:var(--font-ui);cursor:pointer;transition:background .15s ease,color .15s ease,box-shadow .15s ease;white-space:nowrap}
.it-card .it-wb-tab:hover{color:var(--fg-strong);background:color-mix(in srgb,var(--card3) 72%,transparent)}
.it-card .it-wb-tab[aria-selected="true"]{color:var(--accent-ink);background:var(--accent-bg);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 48%,transparent)}
.it-card .it-wb-tab .it-wb-dot{width:6px;height:6px;border-radius:var(--radius-pill);background:var(--dim);opacity:.55}
.it-card .it-wb-tab[aria-selected="true"] .it-wb-dot{background:var(--accent);opacity:1}
.it-card .it-wb-stage{min-width:0}
.it-card .it-wb-panel{min-width:0}
.it-card .it-wb-panel[hidden]{display:none !important}
.it-card .it-wb-split{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media (max-width:1080px){.it-card .it-wb-split{grid-template-columns:1fr}}
@media (max-width:780px){.it-card .it-wb-head{align-items:flex-start}.it-card .it-wb-tabs{width:100%}.it-card .it-wb-tab{flex:1 1 auto;justify-content:center}}
`;
