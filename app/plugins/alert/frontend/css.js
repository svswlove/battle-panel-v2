// 预警卡片样式（从 frontend.js 拆出）

const CSS = `
.al-card{display:flex;flex-direction:column;gap:10px}
.al-top{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.al-kpis{display:flex;gap:14px;align-items:baseline;flex-wrap:wrap}
.al-kpi{font-size:12px;color:var(--dim)}
.al-kpi b{font-size:18px;color:var(--fg-strong);font-variant-numeric:tabular-nums;margin-right:2px}
.al-spacer{flex:1}
.al-ch{display:flex;gap:6px;align-items:center}
.al-chbtn{font:inherit;font-size:12px;padding:3px 9px;border-radius:var(--radius-sm);
  border:1px solid var(--line);background:transparent;color:var(--dim);cursor:pointer}
.al-chbtn.on{border-color:var(--accent);color:var(--accent);background:var(--card2)}
.al-btn{font:inherit;font-size:12px;padding:4px 10px;border-radius:var(--radius-sm);
  border:1px solid var(--line);background:var(--card2);color:var(--fg);cursor:pointer}
.al-btn:hover{border-color:var(--accent)}
.al-btn.pri{background:var(--accent);border-color:var(--accent);color:var(--accent-on)}
.al-btn.danger:hover{border-color:var(--down);color:var(--down-ink)}
.al-sec{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--dim);margin-top:4px}
.al-sec:after{content:"";flex:1;height:1px;background:var(--line-soft)}
.al-form{display:grid;grid-template-columns:repeat(4,minmax(110px,1fr));gap:8px;
  background:var(--card2);border:1px solid var(--line-soft);border-radius:var(--radius-sm);padding:10px}
.al-form[hidden]{display:none}
.al-f{display:flex;flex-direction:column;gap:3px;font-size:11px;color:var(--dim)}
.al-f input,.al-f select{font:inherit;font-size:12px;padding:4px 6px;border-radius:var(--radius-sm);
  border:1px solid var(--line);background:var(--card);color:var(--fg)}
.al-foot{grid-column:1/-1;display:flex;gap:8px;align-items:center}
.al-msg{font-size:12px;color:var(--dim)}
.al-msg.err{color:var(--down-ink)}

/* ---- 卡片网格：一只票一张卡 ---- */
.al-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:10px}
.wc{background:var(--card2);border:1px solid var(--line-soft);border-radius:var(--radius-md,10px);
  padding:9px 11px 8px;display:flex;flex-direction:column;gap:7px;
  transition:border-color .15s ease,opacity .15s ease}
.wc:hover{border-color:var(--line)}
.wc.frozen{opacity:.45;filter:grayscale(1)}
.wc.sys{border-left:3px solid var(--warn-solid,var(--warn))}
.wc.armed{border-left:3px solid var(--accent)}
.wc-hd{display:flex;align-items:baseline;gap:7px;flex-wrap:wrap;cursor:pointer}
.wc-name{font-size:13.5px;font-weight:650;color:var(--fg-strong);cursor:pointer}
.wc.dragging{opacity:.35}
.wc.pressing{border-color:var(--accent);box-shadow:0 6px 18px color-mix(in srgb, var(--fg) 18%, transparent)}
.wc.drop{border-color:var(--accent);box-shadow:inset 2px 0 0 var(--accent)}
.wc-ghost{position:fixed;z-index:9998;pointer-events:none;opacity:.85;transform:scale(.98)}
.wc-name:hover{color:var(--accent);text-decoration:underline dotted}
.al-menu{position:fixed;z-index:9999;min-width:150px;padding:4px;border-radius:8px;
  background:var(--card2);border:1px solid var(--line);box-shadow:0 10px 28px color-mix(in srgb, var(--fg) 22%, transparent)}
.al-mi{display:block;width:100%;text-align:left;font:inherit;font-size:12.5px;padding:6px 10px;
  border:none;background:transparent;color:var(--fg);cursor:pointer;border-radius:6px}
.al-mi:hover{background:var(--line-soft)}
.al-mi.danger{color:var(--down-ink)}
.wc-code{font-size:11px;color:var(--dim);font-variant-numeric:tabular-nums}
.wc-count{font-size:11px;color:var(--dim);margin-left:auto;font-variant-numeric:tabular-nums}
.wc-freeze{font:inherit;font-size:11px;padding:2px 8px;border-radius:var(--radius-sm);
  border:1px solid var(--line);background:transparent;color:var(--dim);cursor:pointer}
.wc-freeze:hover{border-color:var(--accent);color:var(--accent)}
.wc-tag{font-size:10px;padding:1px 6px;border-radius:var(--radius-sm);
  background:var(--line-soft);color:var(--dim)}
.wc-badges{display:flex;flex-wrap:wrap;gap:5px}
.bdg{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;line-height:1.2;
  padding:3px 8px;border-radius:999px;border:1px solid var(--line);color:var(--dim);
  background:transparent;cursor:pointer;font-variant-numeric:tabular-nums;white-space:nowrap;position:relative}
/* 靠近防线：5% 内越近外圈越深，1% 内转红（主人 2026-11-07） */
.bdg.near::after{content:"";position:absolute;inset:-3px;border-radius:999px;
  border:2px solid var(--danger);opacity:calc(var(--prox, 0) * 0.9);pointer-events:none}
.bdg.hot{border-color:var(--danger);color:var(--danger-ink)}
.bdg.hot::after{opacity:.85}
/* 活着的防线：点亮 */
.bdg.lit{border-color:var(--accent);color:var(--accent);background:color-mix(in srgb, var(--accent) 12%, transparent)}
.bdg.lit .dot{background:var(--accent)}
/* 已经破了的防线：熄灭 */
.bdg.dead{opacity:.5;text-decoration:line-through;border-style:dashed}
.bdg .dot{width:6px;height:6px;border-radius:50%;background:var(--line);flex:none}
.bdg.dead .dot{background:transparent;border:1px solid var(--dim)}
/* 跌破（关注池已判破）：红但不断句 */
.bdg.broken{border-color:var(--danger);color:var(--danger-ink);border-style:dashed;opacity:.9}
.bdg.broken .dot{background:var(--danger)}
/* 来源 auto（自选池批量派生）：只落盘、不推送 —— 点线边 + 透明度略降，和会推的区分开 */
.bdg.au{border-style:dotted}
.bdg.au:not(.dead){opacity:.82}
.bdg.au .dot{background:transparent;border:1px dotted var(--dim)}
.bdg.lit.au{opacity:.92;border-color:var(--accent)}
.org{font-size:10px;padding:0 5px;border-radius:var(--radius-sm);border:1px solid var(--line);color:var(--dim);white-space:nowrap}
.org.o-manual{border-color:var(--accent);color:var(--accent)}
.org.o-review{border-color:var(--warn);color:var(--warn)}
.org.o-auto{opacity:.85}
.wc-foot{font-size:11px;color:var(--dim);display:flex;gap:10px;flex-wrap:wrap}
.wc-rows{display:flex;flex-direction:column;gap:4px;border-top:1px dashed var(--line-soft);padding-top:6px}
.wc-row{display:grid;grid-template-columns:auto 1fr auto;gap:8px;align-items:center;
  font-size:11.5px;color:var(--fg);padding:2px 0}
.wc-row .st{color:var(--dim)}
.wc-row .ops{display:flex;gap:4px}
.wc-row .ops .al-btn{font-size:10.5px;padding:1px 6px}
.wc-row.dead{opacity:.65}

.al-flow{display:flex;flex-direction:column;gap:3px;font-size:12px;font-variant-numeric:tabular-nums}
.al-fr{display:grid;grid-template-columns:120px 1fr auto;gap:8px;padding:3px 0;border-bottom:1px dashed var(--line-soft)}
.al-fr .t{color:var(--dim)}
.al-fr .s{color:var(--fg)}
.al-fr .d{font-size:11px;color:var(--dim)}
.al-todo{display:flex;flex-direction:column;gap:3px;font-size:12px}
.al-td{display:flex;gap:8px;color:var(--fg)}
.al-td.danger{color:var(--down-ink)}
.al-empty{font-size:12px;color:var(--dim);padding:6px 0}
.al-note{font-size:11px;color:var(--dim);line-height:1.7;border-top:1px solid var(--line-soft);padding-top:8px}

/* ---- 决策点分区（2026-11-16 主人 20:47：并进预警卡，不新开页） ---- */
.al-dp{display:flex;flex-direction:column;gap:8px;border:1px solid var(--line-soft);
  border-radius:var(--radius-md,10px);padding:9px 11px 10px;background:var(--card)}
.al-dp-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:12px;color:var(--dim)}
.al-dp-ttl{font-size:13px;font-weight:650;color:var(--fg-strong)}
.al-dp-pill{display:inline-flex;align-items:center;gap:5px;border-radius:999px;padding:1px 8px;
  font-size:11px;border:1px solid currentColor;white-space:nowrap}
.al-dp-pill .dot{width:6px;height:6px;border-radius:50%;background:currentColor;flex:none}
.al-dp-pill.run{color:var(--accent)}
.al-dp-pill.stale{color:var(--warn)}
.al-dp-pill.exit{color:var(--dim)}
.al-dp-pill.unknown{color:var(--warn)}
.al-dp-kpis{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--dim);
  font-variant-numeric:tabular-nums}
.al-dp-kpis b{font-size:16px;color:var(--fg-strong);font-variant-numeric:tabular-nums;margin-right:2px}
.al-dp-kpis b.zero{color:var(--dim);font-weight:600}
.al-dpw{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:12.5px;line-height:1.6;
  border:1.5px solid var(--down);border-radius:var(--radius-sm);padding:7px 10px;
  background:color-mix(in srgb, var(--down) 14%, transparent);color:var(--down-ink)}
.al-dpw b{color:var(--down-ink)}
.al-dpw.warn{border-color:var(--warn);background:color-mix(in srgb, var(--warn) 14%, transparent);color:var(--warn)}
.al-dpw.warn b{color:var(--warn)}
.al-dp-on{display:flex;align-items:center;gap:8px;font-size:11.5px;color:var(--dim);flex-wrap:wrap}
.al-dp-on b{color:var(--fg)}
.al-dpi{border-top:1px dashed var(--line-soft);padding:2px 0}
.al-dpr{display:grid;grid-template-columns:132px minmax(0,1fr) 46px 84px 62px minmax(0,1.2fr) 94px;
  gap:8px;align-items:center;cursor:pointer;font-size:12px;padding:4px 0;list-style:none}
.al-dpr::-webkit-details-marker{display:none}
.al-dpr .i{font-family:var(--font-mono,monospace);font-size:11px;color:var(--fg-strong);
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-dpr .t{color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-dpr .sev{font-size:10.5px;text-align:center;border-radius:3px;border:1px solid currentColor;white-space:nowrap}
.al-dpr .sev.alert{color:var(--down-ink)}
.al-dpr .sev.action{color:var(--warn)}
.al-dpr .sev.other{color:var(--dim)}
.al-dpr .w,.al-dpr .c{font-size:11px;color:var(--dim);white-space:nowrap;font-variant-numeric:tabular-nums}
.al-dpr .cd{font-size:11.5px;color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-dpr .h{text-align:right;font-size:11px;color:var(--dim);white-space:nowrap;font-variant-numeric:tabular-nums}
.al-dpr .h.on{color:var(--down-ink);font-weight:650}
.al-dpd{padding:3px 0 7px;font-size:11.5px;line-height:1.75;color:var(--fg)}
.al-dpd .k{color:var(--dim)}
.al-dpd .raw{font-family:var(--font-mono,monospace);font-size:10.5px;color:var(--dim);
  word-break:break-all;margin-top:3px}
.al-dp-note{font-size:11px;color:var(--dim);line-height:1.7}
@media(max-width:760px){.al-form{grid-template-columns:repeat(2,1fr)}.al-grid{grid-template-columns:1fr}
  .al-dpr{grid-template-columns:minmax(0,1fr) 78px}
  .al-dpr .sev,.al-dpr .w,.al-dpr .c{display:none}}
`;

const STYLE_ID = 'alert-page-css';
export function ensureCss() {
  if (typeof document === 'undefined' || document.getElementById(STYLE_ID)) return;
  const s = document.createElement('style');
  s.id = STYLE_ID; s.textContent = CSS;
  document.head.appendChild(s);
}
