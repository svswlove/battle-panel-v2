// 模拟交易卡片样式
export const STYLE_ID = 'paper-card-css';
const CSS = `
.pp-card{display:flex;flex-direction:column;gap:12px;color:var(--fg);min-width:0}
.pp-top,.pp-sec-hd,.pp-modal-hd{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.pp-top{gap:10px}
.pp-title{font-size:1rem;font-weight:600;color:var(--fg-strong)}
.pp-badge{display:inline-block;padding:1px 9px;border-radius:var(--radius-pill);background:var(--card2);color:var(--dim);font-size:0.72rem;white-space:nowrap}
.pp-badge.paper{background:var(--danger-solid);color:var(--danger-on);font-weight:600}
.pp-badge.ok,.pp-okbar{background:var(--down-bg);color:var(--down-ink,var(--down))}
.pp-badge.warn,.pp-warn{background:var(--warn-bg);color:var(--warn-ink,var(--warn))}
.pp-sub{color:var(--dim);font-size:0.72rem;margin-left:auto;font-variant-numeric:tabular-nums}
.pp-err,.pp-warn,.pp-okbar{padding:6px 9px;border-radius:var(--radius-sm);font-size:0.75rem;line-height:1.5;word-break:break-word}
.pp-err{background:var(--danger-bg);color:var(--danger-ink,var(--danger))}
.pp-sec{border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-md);background:var(--card);padding:8px 10px;min-width:0}
.pp-sec-hd{font-size:0.72rem;color:var(--dim);margin-bottom:6px}
.pp-sec-hd b{color:var(--fg-strong);font-size:0.78rem;font-weight:600}
.pp-sec-n{margin-left:auto;font-size:0.66rem;color:var(--dim)}
.pp-kv{display:flex;gap:10px;flex-wrap:wrap;font-size:0.75rem;line-height:1.7;color:var(--fg)}
.pp-kpi{background:var(--card2);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-sm);padding:4px 10px;min-width:104px}
.pp-kpi .k{color:var(--dim);font-size:0.68rem}
.pp-kpi .v{font-size:0.92rem;font-weight:600;color:var(--fg-strong);font-variant-numeric:tabular-nums}
.pp-tbl{width:100%;border-collapse:collapse;font-size:0.74rem;font-variant-numeric:tabular-nums}
.pp-tbl th{text-align:left;font-weight:400;color:var(--dim);font-size:0.68rem;padding:3px 6px;border-bottom:1px solid var(--line-soft);white-space:nowrap}
.pp-tbl td{padding:4px 6px;border-bottom:1px solid var(--line-soft);vertical-align:top}
.pp-tbl th.n,.pp-tbl td.n{text-align:right;white-space:nowrap}
.pp-card .up{color:var(--up)} .pp-card .down{color:var(--down)}
.pp-code{color:var(--dim);font-size:0.66rem;margin-left:4px}
.pp-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:5px 0}
.pp-lab{font-size:0.72rem;color:var(--dim);flex:0 0 56px}
.pp-row input[type=text],.pp-row input[type=number],.pp-row input[type=time]{background:var(--card2);color:var(--fg);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-sm);padding:3px 8px;font:inherit;font-size:0.8rem;outline:none;font-variant-numeric:tabular-nums}
.pp-row input:focus{border-color:var(--accent)} .pp-row input.is-locked{opacity:.6}
.pp-row select{width:auto;min-width:110px;padding:3px 8px;font-size:0.8rem} .pp-w{width:104px}
.pp-seg,.pp-chips{display:inline-flex;gap:4px}
.pp-seg button,.pp-chips button,.pp-btn{border:var(--border-w) var(--border-style) var(--border-color);font-family:inherit;cursor:pointer}
.pp-seg button{background:transparent;color:var(--dim);border-radius:var(--radius-sm);padding:2px 10px;font-size:0.74rem}
.pp-seg button.on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent);font-weight:600}
.pp-seg.is-dis,.pp-chips.is-dis{opacity:.45;pointer-events:none}
.pp-chips button{background:var(--card2);color:var(--dim);border-radius:var(--radius-pill);padding:1px 9px;font-size:0.7rem}
.pp-chips button:hover,.pp-btn.primary{border-color:var(--accent);color:var(--accent)}
.pp-btn{background:transparent;color:var(--fg);border-radius:var(--radius-sm);padding:3px 10px;font-size:0.72rem;white-space:nowrap}
.pp-btn:hover{background:var(--card2)} .pp-btn.primary:hover{background:var(--accent-bg)}
.pp-btn.danger{border-color:var(--danger);color:var(--danger-ink,var(--danger))} .pp-btn.danger:hover{background:var(--danger-bg)}
.pp-btn.submit{border-color:var(--up);color:var(--up-ink,var(--up));padding:5px 16px;font-size:0.8rem;font-weight:600} .pp-btn.submit:hover{background:var(--up-bg)}
.pp-btn.submit.sell{border-color:var(--down);color:var(--down-ink,var(--down))} .pp-btn.submit.sell:hover{background:var(--down-bg)}
.pp-btn:disabled{opacity:.45;cursor:not-allowed}
.pp-hint{font-size:0.7rem;color:var(--dim);line-height:1.55;margin:3px 0} .pp-muted{color:var(--dim);font-size:0.74rem}
.pp-feed{display:flex;gap:8px;flex-wrap:wrap;align-items:baseline;font-size:0.7rem;color:var(--dim);border-top:1px solid var(--line-soft);padding-top:6px}
.pp-feed-t{font-variant-numeric:tabular-nums} .pp-feed-note{color:var(--warn-ink,var(--warn))}
.pp-feed-err{color:var(--danger-ink,var(--danger));word-break:break-word;flex:1 1 100%}
.pp-toast{align-self:flex-start;font-size:0.72rem;padding:4px 10px;border-radius:var(--radius-sm);background:var(--accent-bg);color:var(--accent-ink,var(--accent));border:1px solid var(--accent)}
.pp-src{font-size:0.66rem;color:var(--dim);line-height:1.6}
.pp-mask{position:fixed;inset:0;z-index:var(--z-search,70);display:flex;align-items:center;justify-content:center;background:color-mix(in srgb, var(--bg) 76%, transparent);backdrop-filter:blur(2px);-webkit-backdrop-filter:blur(2px)}
.pp-modal{width:min(460px,92vw);max-height:86vh;overflow:auto;background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-lg);box-shadow:var(--shadow-pop);padding:14px 16px}
.pp-modal-hd{margin-bottom:10px} .pp-modal-hd b{font-size:0.92rem;color:var(--fg-strong)}
.pp-modal-body .pp-tbl th{width:84px;color:var(--dim)} .pp-modal-body .pp-tbl td{color:var(--fg-strong);font-weight:600}
.pp-modal-note{margin-top:8px;font-size:0.7rem;color:var(--warn-ink,var(--warn));line-height:1.55}
.pp-modal-ft{display:flex;gap:8px;justify-content:flex-end;margin-top:12px}
`;

export function ensurePaperCss() {
  if (typeof document !== 'undefined' && !document.getElementById(STYLE_ID)) {
    document.head.appendChild(Object.assign(document.createElement('style'), { id: STYLE_ID, textContent: CSS }));
  }
}
