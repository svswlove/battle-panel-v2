// 盘中卡主样式 + 共享样式注入/作用域工具
const STYLE_ID = 'intraday-card-css';
const CSS = [
  '.it-card{display:flex;flex-direction:column;gap:12px;color:var(--fg);min-width:0}.it-card:not(:has(.it-wb-stage,.dp-modal-backdrop)){container-type:inline-size}.it-top{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}',
  '.it-title{font-size:1rem;font-weight:600;color:var(--fg-strong)}.it-badge{display:inline-block;padding:1px 9px;border-radius:var(--radius-pill);background:var(--card2);color:var(--dim);font-size:0.72rem;white-space:nowrap}',
  '.it-badge.ok{background:var(--down-bg);color:var(--down-ink,var(--down))}.it-badge.warn{background:var(--warn-bg);color:var(--warn-ink,var(--warn))}.it-badge.danger{background:var(--danger-bg);color:var(--danger-ink,var(--danger))}',
  '.it-sub{color:var(--dim);font-size:0.72rem;margin-left:auto;font-variant-numeric:tabular-nums}.it-btn{border:var(--border-w) var(--border-style) var(--border-color);background:transparent;color:var(--fg);border-radius:var(--radius-sm);padding:3px 10px;font-size:0.72rem;font-family:inherit;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-out),border-color var(--fx-fast) var(--ease-out),color var(--fx-fast) var(--ease-out)}.it-card :is(.rs-back,.rs-open){transition:color var(--fx-fast) var(--ease-out),background var(--fx-fast) var(--ease-out),border-color var(--fx-fast) var(--ease-out)}',
  '.it-btn:hover{background:var(--card2)}.it-btn:disabled{opacity:.45;cursor:not-allowed}.it-err,.it-warn{padding:6px 9px;border-radius:var(--radius-sm);font-size:0.75rem;line-height:1.5}',
  '.it-err{background:var(--danger-bg);color:var(--danger-ink,var(--danger));word-break:break-word}.it-warn{background:var(--warn-bg);color:var(--warn-ink,var(--warn))}',
  '.it-sec{border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-lg);background:var(--card);backdrop-filter:var(--card-blur);-webkit-backdrop-filter:var(--card-blur);padding:12px 14px;box-shadow:var(--shadow-card),var(--card-hairline);min-width:0}',
  '.it-sec.it-sec-hero{border:0;background:transparent;backdrop-filter:none;-webkit-backdrop-filter:none;box-shadow:none;padding:0}.it-sec.it-sec-matrix{padding:12px 14px 14px}',
  '.it-sec-hd{display:flex;align-items:baseline;gap:8px;font-size:0.72rem;color:var(--dim);margin-bottom:8px;flex-wrap:wrap}.it-sec-hd b{color:var(--accent);font-size:0.9375rem;font-weight:700}.it-sec-n{display:none}',
  '.it-muted{color:var(--dim);font-size:0.74rem;line-height:1.55}.it-src{font-size:0.66rem;color:var(--dim);line-height:1.6}.it-up{color:var(--up)}.it-down{color:var(--down)}.it-n{font-variant-numeric:tabular-nums}',
  '.it-split-hd{margin:10px 0 6px;padding-top:8px;border-top:1px solid var(--line-soft);color:var(--dim);font-size:0.72rem}.it-panic{display:grid;grid-template-columns:132px minmax(230px,0.85fr) minmax(280px,1.5fr);gap:12px;align-items:stretch}',
  '.it-panic-hero{display:flex;flex-direction:column;gap:3px;justify-content:center;min-width:0}.it-panic-lab{font-size:0.72rem;color:var(--dim);letter-spacing:.04em}',
  '.it-panic-val{font-size:2.65rem;font-weight:700;line-height:1.02;font-variant-numeric:tabular-nums}.it-panic-val.ice{color:var(--danger)}.it-panic-val.cold{color:var(--warn)}.it-panic-val.normal{color:var(--fg-strong)}.it-panic-val.warm{color:var(--accent)}.it-panic-val.hot{color:var(--up)}',
  '.it-pb-state{display:inline-block;align-self:flex-start;padding:1px 9px;border-radius:var(--radius-pill);font-size:0.8125rem;font-weight:600;border:1px solid transparent}',
  '.it-pb-state.ice{color:var(--danger-ink,var(--danger));border-color:var(--danger);background:var(--danger-bg)}.it-pb-state.cold{color:var(--warn-ink,var(--warn));border-color:var(--warn);background:var(--warn-bg)}',
  '.it-pb-state.normal{color:var(--dim);border-color:var(--line);background:var(--line-soft)}.it-pb-state.warm{color:var(--accent-ink,var(--accent));border-color:var(--accent);background:var(--accent-bg)}.it-pb-state.hot{color:var(--up-ink,var(--up));border-color:var(--up);background:var(--up-bg)}',
  '.it-pitems{display:flex;flex-direction:column;justify-content:center;gap:6px;min-width:0}.it-pitem{position:relative;display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:6px;align-items:baseline;background:var(--card2);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-sm);padding:4px 8px;min-width:0;overflow:hidden}',
  '.it-pitem::before{content:"";position:absolute;left:0;top:0;bottom:0;width:var(--pq,0%);background:var(--accent);opacity:.16;border-radius:inherit;pointer-events:none}.it-pitem>*{position:relative;z-index:1}',
  '.it-pitem-k{color:var(--dim);font-size:0.75rem;white-space:nowrap;min-width:0;overflow:hidden;text-overflow:ellipsis}.it-pitem-c{color:var(--dim);font-size:0.68rem;margin-left:4px}.it-pitem-v{font-size:0.94rem;font-weight:700;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}',
  '.it-pitem-q{font-size:0.7rem;color:var(--dim);text-align:right;white-space:nowrap;flex-shrink:0;font-variant-numeric:tabular-nums}.it-pchart-box{display:flex;flex-direction:column;justify-content:center;min-width:0;cursor:pointer}',
  '.it-pday{display:flex;flex-direction:column;gap:6px;background:var(--card2);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-sm);padding:8px 10px;min-width:0}.it-pd-wrap,.it-pc-wrap{position:relative}.it-pday-empty{font-size:0.78rem;color:var(--dim);line-height:1.65}',
  '.it-pday-h{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}.it-pday-v{font-size:1.6rem;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.05}.it-pday-d{font-size:0.75rem;color:var(--dim)}',
  '.it-pday-rows{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 12px}.it-pday-row{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:8px;align-items:baseline;font-size:0.78rem;min-width:0}',
  '.it-pday-row .k{color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.it-pday-row .v{font-weight:600;font-variant-numeric:tabular-nums;white-space:nowrap}.it-pday-row .q{color:var(--dim);font-size:0.7rem;white-space:nowrap}',
  '.it-pday-foot{font-size:0.7rem;color:var(--dim);line-height:1.5}.it-pchart-legend{display:flex;flex-wrap:wrap;gap:10px;color:var(--dim);font-size:0.7rem;margin-bottom:2px}',
  '.it-pfoot{display:flex;gap:4px 14px;flex-wrap:wrap;font-size:0.7rem;color:var(--dim);margin-top:6px}.it-pfoot b{color:var(--fg);font-weight:600}.it-chart,.it-pchart{width:100%;height:auto;display:block}',
  '.it-lg{display:inline-flex;align-items:center;gap:4px}.it-lg i{width:14px;height:0;border-top-width:2px;border-top-style:solid;display:inline-block}.it-lg i.lg-panic{border-top-color:var(--chart-1)}.it-lg i.lg-ldc{border-top-color:var(--chart-2);border-top-style:dashed}.it-lg i.lg-luc{border-top-color:var(--warn);opacity:.85}',
  '.it-lg i.lg-alla{border-top:0;width:10px;height:10px;border-radius:2px;opacity:.55;display:inline-block}.it-lg i.lg-ice{height:6px;width:6px;border:0;border-radius:50%;background:var(--danger)}',
  '.it-pc-tip{position:absolute;top:4px;pointer-events:none;display:flex;flex-direction:column;gap:1px;padding:5px 8px;border-radius:6px;background:var(--card);border:1px solid var(--line);font-size:11px;line-height:1.45;color:var(--fg);white-space:nowrap;z-index:6;transform:translateX(-50%)}.it-pc-tip[hidden]{display:none}.it-pc-tip b{font-weight:600}',
  '.it-tbl{width:100%;max-width:520px;border-collapse:collapse;font-size:0.8125rem;font-variant-numeric:tabular-nums}.it-tbl th{text-align:left;font-weight:400;color:var(--dim);font-size:0.8125rem;padding:6px 8px;border-bottom:1px solid var(--line-soft);white-space:nowrap}',
  '.it-tbl td{padding:6px 8px;border-bottom:1px solid var(--line-soft)}.it-tbl th.n,.it-tbl td.n{text-align:right;white-space:nowrap}.it-tbl-b{width:auto;min-width:240px;max-width:380px}.it-tbl-b th:first-child,.it-tbl-b td:first-child{padding-right:28px}.it-tbl-b td.n,.it-tbl-b th.n{width:88px}',
  '.it-tbl tr.it-row{cursor:pointer}.it-tbl tr.it-row:hover td{background:var(--card2)}.it-tbl tr.it-on td{background:var(--accent-bg)}.it-code{color:var(--dim);font-size:0.64rem;margin-left:4px}',
  '.it-amv{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:10px}.it-amv-main{background:var(--card2);border-radius:var(--radius-md);padding:7px 10px;min-width:0}.it-amv-v{font-size:1.35rem;font-weight:600;font-variant-numeric:tabular-nums;line-height:1.25}.it-amv-l{font-size:0.68rem;color:var(--dim)}',
  '.it-idx{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:4px 10px;margin-top:6px}.it-idx-i{display:flex;gap:6px;align-items:baseline;font-size:0.72rem;min-width:0}',
  '.it-idx-n,.it-li .t,.it-pc-n{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.it-idx-n{color:var(--fg)}.it-idx-v,.it-pc-v{font-variant-numeric:tabular-nums;flex:0 0 auto}',
  '.it-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,240px));gap:8px 14px;margin-top:8px;justify-content:start}.it-list{display:flex;flex-direction:column;gap:2px;font-size:0.72rem;max-width:240px}.it-li{display:flex;gap:6px;align-items:baseline}.it-li .v{flex:0 0 auto;font-variant-numeric:tabular-nums;margin-left:auto}',
  '.it-track{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr);gap:10px}.it-kv{display:flex;gap:10px;flex-wrap:wrap;font-size:0.72rem;color:var(--dim)}.it-kv b{color:var(--fg);font-weight:500;font-variant-numeric:tabular-nums}',
  '.it-pulse{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,220px));gap:6px 10px;justify-content:start}.it-pc{background:var(--card2);border-radius:var(--radius-sm);padding:5px 7px;min-width:0}.it-pc-hd{display:flex;gap:5px;align-items:baseline;font-size:0.7rem;min-width:0}.it-pc-sub{font-size:0.62rem;color:var(--dim);font-variant-numeric:tabular-nums}',
  '.it-macro-top{display:grid;grid-template-columns:minmax(0,1.18fr) minmax(0,1fr);gap:10px;align-items:stretch}',
  '.it-macro-top>.it-sec{display:flex;flex-direction:column;padding:10px 12px}.it-macro-top .it-sec-hd{margin-bottom:6px}',
  '.it-macro-top .it-panic{grid-template-columns:108px minmax(0,1fr);gap:8px 10px;align-items:center;flex:1 1 auto}.it-macro-top .it-panic-val{font-size:2.15rem}',
  '.it-macro-top .it-pitems{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px 6px;align-content:center}',
  '.it-macro-top .it-pchart-box{grid-column:1 / -1;justify-content:flex-start}.it-macro-top .it-pchart{max-height:228px}.it-macro-top .it-pfoot{margin-top:4px;gap:2px 12px}',
  '.it-sector-top-split{display:grid;grid-template-columns:minmax(0,1.08fr) minmax(0,1fr);gap:10px;align-items:stretch}',
  '.it-sector-top-split>.it-sec{display:flex;flex-direction:column;padding:10px 12px}.it-sector-top-split .it-sec-hd{margin-bottom:6px}',
  '.it-sector-top-split .st-body,.it-sector-top-split .evo-body{display:flex;flex-direction:column;flex:1 1 auto;min-height:0}',
  '.it-sec-flash{box-shadow:0 0 0 2px var(--accent),var(--shadow-card);transition:box-shadow var(--fx-base) var(--ease-out)}',
  '@media (max-width:1200px){.it-macro-top .it-pitems{grid-template-columns:minmax(0,1fr)}}',
  '@media (max-width:1100px){.it-panic{grid-template-columns:110px minmax(200px,1fr)}.it-pchart-box{grid-column:1 / -1}}',
  '@media (max-width:960px){.it-macro-top,.it-sector-top-split{grid-template-columns:minmax(0,1fr)}}',
  '@media (max-width:760px){.it-panic,.it-macro-top .it-panic,.it-amv,.it-track{grid-template-columns:minmax(0,1fr)}}',
  '@container (max-width:1040px){.it-card .it-macro-top,.it-card .it-sector-top-split{grid-template-columns:minmax(0,1fr)}}',
  '@container (max-width:920px){.it-card .it-panic{grid-template-columns:110px minmax(200px,1fr)}.it-card .it-pchart-box{grid-column:1 / -1}.it-card .rs-split{grid-template-columns:minmax(0,1fr)}}',
  '@container (max-width:760px){.it-card .it-panic,.it-card .it-macro-top .it-panic,.it-card .it-amv,.it-card .it-track,.it-card .it-macro-top .it-pitems{grid-template-columns:minmax(0,1fr)}}',
  'html[data-userfx="off"] .it-card :is(button,.it-btn,.ig-btn,.rs-back,.rs-open,.it-badge,.it-pb-state,.it-wb-tab,.it-wb-pill,.it-wb-dot,.it-hero-pill,.it-dot,.it-sec,.it-sec-flash,.it-hero-pane,.it-to-card,.to-bf-fill,.kpi,.st-cell,.st-ql,.evo-pane,.evo-rank-row,.evo-kpi-pill,.iamv-master,.iamv-detail,.iamv-tbl th,.iamv-row,.ig-cell,.ig-amv-regime,.rs-tone-pill,.stale-warn,.it-tbl tbody tr td,.rs-tbl tbody tr td,.iamv-tbl tbody tr td){transition:none !important;animation:none !important}',
  'html[data-userfx="off"] .it-card :is(button:active,.it-btn:active,.it-hero-pill:active,.iamv-dp-btn:active){transform:none !important}',
  'html[data-userfx="off"] .it-card .rs-back.busy::before{animation:none !important;opacity:1;transform:none}',
  'html[data-userfx="off"] .it-card .st-quad :is(.st-tf,.st-tg){display:none;animation:none !important}',
  '@media (prefers-reduced-motion:reduce){.it-card :is(button,.it-btn,.it-badge,.it-pb-state,.it-wb-tab,.it-wb-pill,.it-wb-dot,.it-hero-pill,.it-dot,.it-sec,.it-sec-flash,.it-hero-pane,.it-to-card,.to-bf-fill,.kpi,.st-cell,.st-ql,.evo-pane,.evo-rank-row,.evo-kpi-pill,.iamv-master,.iamv-detail,.iamv-tbl th,.iamv-row,.ig-cell,.ig-amv-regime,.rs-tone-pill,.stale-warn,.it-tbl tbody tr td,.rs-tbl tbody tr td,.iamv-tbl tbody tr td){transition:none !important;animation:none !important}.it-card :is(button:active,.it-btn:active,.it-hero-pill:active,.iamv-dp-btn:active){transform:none !important}.it-card .rs-back.busy::before{animation:none !important;opacity:1;transform:none}.it-card .st-quad :is(.st-tf,.st-tg){display:none;animation:none !important}}',
].join('\n');

export function injectCss(id, css, doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || d.getElementById(id)) return;
  const s = d.createElement('style'); s.id = id; s.textContent = css; d.head.appendChild(s);
}

const scopeSel = (h) => { const t = h.trim(); return (!t || t.startsWith('--')) ? h : t.split(',').map((s) => (s.trim() ? `.it-card ${s.trim()}` : '')).join(', '); };
export function scopeCss(raw) {
  return raw.split('\n').map((line) => {
    const t = line.trim();
    if (!t || /^(?:\/\*|\*|\})/.test(t)) return line;
    if (t.startsWith('@')) { const m = /^(@[^{]+\{)([\s\S]*?)(\{[^{}]*\})([^{}]*)\}\s*$/.exec(t); return m ? `  ${m[1]} ${scopeSel(m[2])} ${m[3]}${m[4]}}` : line; }
    const i = t.indexOf('{');
    return i < 0 ? line : `  ${scopeSel(t.slice(0, i))} ${t.slice(i)}`;
  }).join('\n');
}

export const injectMainCss = (doc) => injectCss(STYLE_ID, CSS, doc);
