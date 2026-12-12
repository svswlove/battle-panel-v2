// 顶部吸顶悬浮玻璃胶囊导航栏 + 3 大分组工作台样式（100% themes.css token，零裸色）。

export const WORKBENCH_CSS = `
.it-card .it-wb{display:flex;flex-direction:column;gap:12px;min-width:0}
.it-card .it-wb-nav{position:sticky;top:8px;z-index:25;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:6px 12px;border-radius:var(--radius-pill);border:var(--border-w,1px) var(--border-style,solid) var(--line);background:color-mix(in srgb,var(--card) 82%,transparent);box-shadow:var(--shadow-pop),var(--card-hairline);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur)}
.it-card .it-wb-tabs{display:inline-flex;align-items:center;gap:4px;padding:2px;border-radius:var(--radius-pill);border:1px solid var(--line-soft);background:color-mix(in srgb,var(--card2) 86%,transparent);flex-wrap:wrap}
.it-card .it-wb-tab{display:inline-flex;align-items:center;gap:6px;padding:5px 14px;border:none;border-radius:var(--radius-pill);background:transparent;color:var(--dim);font-size:12px;font-weight:600;font-family:var(--font-ui);cursor:pointer;transition:background .15s ease,color .15s ease,box-shadow .15s ease;white-space:nowrap}
.it-card .it-wb-tab:hover{color:var(--fg-strong);background:color-mix(in srgb,var(--card3) 72%,transparent)}
.it-card .it-wb-tab[aria-selected="true"]{color:var(--accent-ink);background:var(--accent-bg);box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--accent) 48%,transparent)}
.it-card .it-wb-tab .it-wb-dot{width:6px;height:6px;border-radius:var(--radius-pill);background:var(--dim);opacity:.55}
.it-card .it-wb-tab[aria-selected="true"] .it-wb-dot{background:var(--accent);opacity:1}
.it-card .it-wb-strip{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0}
.it-card .it-wb-pill{display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:var(--radius-pill);border:1px solid var(--line-soft);background:color-mix(in srgb,var(--card2) 80%,transparent);font-size:11px;line-height:1.35;color:var(--fg);font-variant-numeric:tabular-nums;white-space:nowrap}
.it-card .it-wb-pill .k{color:var(--dim)}
.it-card .it-wb-pill .v{color:var(--fg-strong);font-weight:700;font-family:var(--font-num)}
.it-card .it-wb-pill .it-v-up{font-style:normal;color:var(--up);font-weight:700}
.it-card .it-wb-pill .it-v-dn{font-style:normal;color:var(--down);font-weight:700}
.it-card .it-wb-pill .it-v-sep{color:var(--dim);font-weight:500}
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
.it-card .it-wb-stage{min-width:0}
.it-card .it-wb-panel{display:flex;flex-direction:column;gap:12px;min-width:0}
.it-card .it-wb-panel[hidden]{display:none !important}
@media (max-width:780px){.it-card .it-wb-nav{border-radius:var(--radius-lg);align-items:flex-start}.it-card .it-wb-tabs{width:100%}.it-card .it-wb-tab{flex:1 1 auto;justify-content:center}}
`;
