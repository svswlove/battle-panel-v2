/** intraday 卡 · 板块与个股研究样式（themes.css token，.it-card 作用域）。 */
const OLD_RULES = `
.rs-split { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.1fr); gap:var(--d-gap); align-items:stretch; }
@media(max-width:900px){ .rs-split { grid-template-columns:minmax(0,1fr); } }
.rs-col { display:flex; flex-direction:column; min-width:0; max-height:520px; }
.rs-hd { display:flex; align-items:baseline; justify-content:space-between; gap:8px; margin:5px 0 3px; flex:0 0 auto; }
.rs-ttl { font-size:0.78rem; color:var(--fg); font-weight:600; }
.rs-back, .rs-open { border-radius:var(--radius-sm); background:var(--card); color:var(--dim); border:var(--border-w) var(--border-style) var(--border-color); cursor:pointer; white-space:nowrap; }
.rs-back { margin-left:2px; padding:1px 7px; font-size:0.68rem; line-height:1.5; flex:0 0 auto; }
.rs-back:hover { color:var(--fg); background:var(--card2); }
.rs-back.busy { cursor:progress; color:var(--accent); border-color:var(--accent); background:var(--card); }
.rs-back.busy::before { content:""; display:inline-block; width:6px; height:6px; margin-right:5px; border-radius:50%; background:var(--accent); vertical-align:1px; animation:rs-pulse .9s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) { .it-card .rs-back.busy::before { animation:none; opacity:1; transform:none; } }
.rs-scroll { flex:1 1 auto; min-height:0; overflow:auto; border-radius:var(--radius-sm); }
table.rs-tbl { width:100%; border-collapse:collapse; font-size:0.72rem; }
.rs-tbl thead th { position:sticky; top:0; z-index:1; background:var(--card); color:var(--dim); font-weight:400; padding:2px 5px; border-bottom:1px solid var(--line-soft); white-space:nowrap; }
.rs-tbl thead th.n { text-align:right; }
.rs-tbl thead th.l { text-align:left; }
.rs-tbl thead th[data-k], .rs-tbl tbody tr.pk { cursor:pointer; }
.rs-tbl thead th[data-k]:hover, .rs-open:hover { color:var(--fg); }
.rs-tbl thead th.on { color:var(--accent); }
.rs-tbl tbody td { padding:5px 8px; border-bottom:1px solid var(--line-soft); text-align:right; font-family:var(--font-mono); font-variant-numeric:tabular-nums; white-space:nowrap; }
.rs-tbl tbody td.rs-mbar { background-repeat:no-repeat; background-position:right 6px bottom 2px; }
.rs-tbl tbody td.rs-mbar.up { color:var(--up); background-image:linear-gradient(90deg,color-mix(in srgb,var(--up) 58%,transparent),color-mix(in srgb,var(--up) 58%,transparent)); }
.rs-tbl tbody td.rs-mbar.down { color:var(--down); background-image:linear-gradient(90deg,color-mix(in srgb,var(--down) 58%,transparent),color-mix(in srgb,var(--down) 58%,transparent)); }
.rs-tone-pill { display:inline-flex; align-items:center; padding:1px 8px; border-radius:var(--radius-pill); font-size:0.7rem; font-weight:600; font-family:var(--font-mono); font-variant-numeric:tabular-nums; background:var(--card2); border:1px solid var(--line-soft); color:var(--fg); }
.rs-tone-pill.up { background:var(--up-bg); color:var(--up); border-color:var(--up); }
.rs-tone-pill.down { background:var(--down-bg); color:var(--down); border-color:var(--down); }
.rs-tbl tbody td.rk, .rs-part.zero .rs-part-v { color:var(--dim); }
.rs-tbl tbody td.nm { text-align:left; font-family:inherit; max-width:9.5em; overflow:hidden; text-overflow:ellipsis; }
.rs-tbl tbody td.nm .cd { color:var(--dim); font-size:0.66rem; margin-left:4px; font-family:var(--font-mono); }
.rs-tbl tbody td.sp { width:96px; padding:0 5px; }
.rs-tbl tbody tr.pk:hover, .rs-tbl tbody tr.sel { background:var(--card2); }
.rs-tbl tbody tr.sel { box-shadow:inset 2px 0 0 var(--accent); }
.rs-sp { display:block; width:88px; height:22px; overflow:visible; }
.rs-sp path { fill:none; stroke-width:1.3; vector-effect:non-scaling-stroke; }
.rs-sp .sp-up { stroke:var(--up); }
.rs-sp .sp-dn { stroke:var(--down); }
.rs-sp .sp-ma { stroke:var(--dim); stroke-dasharray:1 2; opacity:.7; }
.rs-parts { background:var(--card2); border:1px solid var(--line-soft); border-radius:var(--radius-md); padding:9px 11px; margin-bottom:8px; flex:0 0 auto; }
.rs-parts-h { display:flex; align-items:baseline; justify-content:space-between; gap:10px; margin-bottom:6px; }
.rs-parts-t { font-size:0.8rem; font-weight:600; }
.rs-open { padding:2px 9px; font-size:0.72rem; }
.rs-part { display:grid; grid-template-columns:5.6em minmax(40px,1fr) 4.8em; align-items:center; gap:7px; font-size:0.71rem; }
.rs-part + .rs-part { margin-top:4px; }
.rs-part-k { color:var(--dim); white-space:nowrap; }
.rs-part-bar { position:relative; height:5px; background:var(--line-soft); border-radius:var(--radius-pill); overflow:hidden; }
.rs-part-bar::before { content:''; position:absolute; left:50%; top:0; bottom:0; width:1px; background:var(--line); }
.rs-part-bar i { position:absolute; top:0; bottom:0; border-radius:var(--radius-pill); }
.rs-part-bar i.up { background:var(--up); }
.rs-part-bar i.down { background:var(--down); }
.rs-part-v { text-align:right; font-family:var(--font-mono); font-variant-numeric:tabular-nums; }
.rs-parts-f { margin-top:6px; padding-top:5px; border-top:1px solid var(--line-soft); font-size:0.72rem; color:var(--dim); }
.rs-parts-f b { font-family:var(--font-mono); font-size:0.82rem; }
.rs-parts-f .src { margin-left:6px; }
.k-name { cursor:pointer; padding:0 1px; border-radius:2px; }
.k-name:hover { color:var(--accent); text-decoration:underline; text-underline-offset:2px; }
.k-nolink { cursor:default; opacity:0.75; }
`;

function scopeSel(head) {
  const h = head.trim();
  if (!h || h.startsWith('--')) return head;
  return h.split(',').map((s) => (s.trim() ? `.it-card ${s.trim()}` : '')).join(', ');
}

function scope(root) {
  return root.split('\n').map((line) => {
    const t = line.trim();
    if (!t || t.startsWith('/*') || t.startsWith('*') || t.startsWith('}')) return line;
    if (t.startsWith('@')) {
      const m = /^(@[^{]+\{)([\s\S]*?)(\{[^{}]*\})([^{}]*)\}\s*$/.exec(t);
      return m ? `  ${m[1]} ${scopeSel(m[2])} ${m[3]}${m[4]}}` : line;
    }
    const i = t.indexOf('{');
    return i < 0 ? line : `  ${scopeSel(t.slice(0, i))} ${t.slice(i)}`;
  }).join('\n');
}

export const RESEARCH_CSS = scope(OLD_RULES);

export function injectResearchCss(doc) {
  const ID = 'intraday-research-css';
  if (doc.getElementById(ID)) return;
  const s = doc.createElement('style');
  s.id = ID;
  s.textContent = RESEARCH_CSS;
  doc.head.appendChild(s);
}
