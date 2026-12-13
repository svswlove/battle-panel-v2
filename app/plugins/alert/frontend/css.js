// 预警页 · 三主题自适应样式表（100% themes.css / shell.css 语义变量，零裸色，import 期零 DOM 副作用）。

export const ALERT_STYLE_ID = 'alert-page-css';

export const ALERT_CSS = `
.al-card{display:flex;flex-direction:column;gap:14px;color:var(--fg);min-width:0}
.al-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}

/* ---------------- 吸顶预警指挥条 ---------------- */
.al-cmd{
  position:sticky;top:0;z-index:15;
  display:flex;flex-direction:column;gap:9px;
  padding:11px 14px;border-radius:var(--radius-lg);
  background:color-mix(in srgb,var(--card) 92%,transparent);
  backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);
  border:1px solid color-mix(in srgb,var(--accent) 20%,var(--line));
  box-shadow:var(--shadow-card),var(--card-hairline);
}
.al-cmd-top{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.al-cmd-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding-top:6px;border-top:1px solid var(--line-soft)}
.al-kpis{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.al-kpi{
  display:inline-flex;align-items:baseline;gap:6px;
  padding:4px 11px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card2);
  font-size:0.75rem;color:var(--dim);cursor:pointer;font-family:inherit;
  transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard);
}
.al-kpi:hover{border-color:color-mix(in srgb,var(--accent) 48%,var(--line))}
.al-kpi b{font-family:var(--font-num);font-size:1.05rem;font-weight:700;color:var(--fg-strong);font-variant-numeric:tabular-nums}
.al-kpi.is-trig.is-active-cnt{border-color:color-mix(in srgb,var(--danger) 50%,var(--line));background:var(--danger-bg);color:var(--danger-ink)}
.al-kpi.is-trig.is-active-cnt b{color:var(--danger-ink)}
.al-kpi.is-mon.is-active-cnt{border-color:color-mix(in srgb,var(--accent) 44%,var(--line));background:var(--accent-bg);color:var(--accent-ink)}
.al-kpi.is-mon.is-active-cnt b{color:var(--accent-ink)}
.al-kpi.is-dp.is-active-cnt{border-color:color-mix(in srgb,var(--warn) 44%,var(--line));background:var(--warn-bg);color:var(--warn-ink)}
.al-kpi.is-dp.is-active-cnt b{color:var(--warn-ink)}
.al-kpi.is-selected{box-shadow:0 0 0 1.5px var(--accent)}

.al-spacer{flex:1;min-width:8px}
.al-ops-right{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-left:auto}
.al-ch{display:inline-flex;align-items:center;gap:4px;padding:2px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft)}
.al-chbtn{
  display:inline-flex;align-items:center;gap:4px;
  font:inherit;font-size:0.73rem;padding:4px 10px;border-radius:var(--radius-pill);
  border:1px solid transparent;background:transparent;color:var(--dim);cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard);
}
.al-chbtn:hover{color:var(--fg-strong)}
.al-chbtn.on{border-color:color-mix(in srgb,var(--accent) 42%,transparent);color:var(--accent-ink);background:var(--accent-bg);font-weight:600}
.al-chbtn .al-ch-dot{width:6px;height:6px;border-radius:50%;background:var(--dim)}
.al-chbtn.on .al-ch-dot{background:var(--accent-solid)}

.al-btn{
  font:inherit;font-size:0.76rem;padding:5px 12px;border-radius:var(--radius-md);
  border:1px solid var(--line);background:var(--card2);color:var(--fg);cursor:pointer;white-space:nowrap;
  transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.al-btn:hover{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 35%,var(--card2))}
.al-btn:active{transform:scale(.97)}
.al-btn.pri{background:var(--accent-solid);border-color:var(--accent-solid);color:var(--accent-on);font-weight:600}
.al-btn.pri:hover{filter:brightness(1.06)}
.al-btn.danger:hover{border-color:var(--danger);color:var(--danger-ink);background:var(--danger-bg)}
.al-btn-xs{font-size:0.7rem;padding:2px 8px;border-radius:var(--radius-sm)}

/* 分段筛选器与实时搜索 */
.al-seg{
  display:inline-flex;align-items:center;gap:2px;padding:2px;
  border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);
}
.al-seg-btn{
  border:0;background:transparent;color:var(--dim);font:inherit;font-size:0.74rem;
  padding:4px 11px;border-radius:var(--radius-pill);cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard);
}
.al-seg-btn:hover{color:var(--fg-strong)}
.al-seg-btn.active{background:var(--accent-bg);color:var(--accent-ink);font-weight:600}

.al-search-box{
  position:relative;display:flex;align-items:center;flex:1 1 200px;max-width:300px;min-width:150px;
}
.al-search-inp{
  width:100%;height:28px;padding:0 26px 0 10px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card2);color:var(--fg);font:inherit;font-size:0.75rem;outline:none;
  transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard);
}
.al-search-inp:focus{border-color:var(--accent);background:var(--card)}
.al-search-inp::placeholder{color:var(--dim)}
.al-search-clr{
  position:absolute;right:6px;border:0;background:transparent;color:var(--dim);
  cursor:pointer;font-size:0.82rem;line-height:1;padding:2px 4px;
}
.al-search-clr:hover{color:var(--fg-strong)}
.al-cmd-meta{margin-left:auto;font-size:0.71rem;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap}

.al-msg{font-size:0.76rem;padding:7px 11px;border-radius:var(--radius-md);background:var(--accent-bg);color:var(--accent-ink);border:1px solid color-mix(in srgb,var(--accent) 36%,transparent)}
.al-msg.err{background:var(--danger-bg);color:var(--danger-ink);border-color:color-mix(in srgb,var(--danger) 48%,transparent)}

/* ---------------- 右侧滑出式玻璃表单抽屉 ---------------- */
.al-drawer-scrim{
  position:fixed;inset:0;z-index:65;
  background:color-mix(in srgb,var(--bg) 62%,transparent);
  backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px);
  opacity:0;visibility:hidden;pointer-events:none;
  transition:opacity 180ms var(--ease-out),visibility 180ms var(--ease-out);
}
.al-drawer-scrim.is-open{opacity:1;visibility:visible;pointer-events:auto}
.al-drawer{
  position:fixed;top:0;right:0;bottom:0;width:min(440px,94vw);z-index:66;
  display:flex;flex-direction:column;
  background:color-mix(in srgb,var(--card) 94%,transparent);
  backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);
  border-left:1px solid var(--line);
  box-shadow:var(--shadow-pop),var(--card-hairline);
  transform:translateX(104%);visibility:hidden;pointer-events:none;
  transition:transform 190ms var(--ease-out),visibility 190ms var(--ease-out);
}
.al-drawer.is-open{transform:translateX(0);visibility:visible;pointer-events:auto}
.al-drawer-hd{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;padding:14px 16px;border-bottom:1px solid var(--line-soft)}
.al-drawer-titles{display:flex;flex-direction:column;gap:2px;min-width:0}
.al-drawer-ttl{font-size:0.95rem;font-weight:700;color:var(--fg-strong)}
.al-drawer-sub{font-size:0.71rem;color:var(--dim);font-family:var(--font-mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-drawer-x{border:0;background:transparent;color:var(--dim);font-size:1.2rem;line-height:1;cursor:pointer;padding:2px 6px;border-radius:var(--radius-sm)}
.al-drawer-x:hover{color:var(--fg-strong);background:var(--card2)}
.al-drawer-body{flex:1;overflow:auto;padding:14px 16px;display:flex;flex-direction:column;gap:12px}
.al-drawer-ft{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:12px 16px;border-top:1px solid var(--line-soft);background:color-mix(in srgb,var(--card2) 70%,transparent)}
.al-drawer-ft-ops{display:flex;align-items:center;gap:8px}

.al-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.al-f{display:flex;flex-direction:column;gap:4px}
.al-f-full{grid-column:1/-1}
.al-fl{font-size:0.71rem;color:var(--dim);font-weight:500}
.al-f input,.al-f select{
  font:inherit;font-size:0.8rem;padding:7px 9px;border-radius:var(--radius-sm);
  border:1px solid var(--line);background:var(--card2);color:var(--fg);outline:none;width:100%;
  transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard);
}
.al-f input:focus,.al-f select:focus{border-color:var(--accent);background:var(--card)}
.al-form-hint{
  font-size:0.71rem;line-height:1.45;color:var(--dim);padding:7px 9px;
  border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);
}

/* ---------------- 个股防线卡片网格 ---------------- */
.al-sec{display:flex;align-items:center;gap:8px;font-size:0.75rem;color:var(--dim);font-weight:600}
.al-sec:after{content:"";flex:1;height:1px;background:var(--line-soft)}
.al-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:12px}
.wc{
  background:var(--card);border:1px solid var(--line);border-radius:var(--radius-md);
  padding:12px 13px 10px;display:flex;flex-direction:column;gap:9px;min-width:0;
}
.wc.armed{border-left:3px solid var(--accent)}
.wc.sys{border-left:3px solid var(--warn-solid)}
.wc.is-hot{border-color:color-mix(in srgb,var(--warn) 52%,var(--line));border-left-width:3px;border-left-color:var(--warn-solid)}
.wc.is-triggered{
  border-color:color-mix(in srgb,var(--danger) 56%,var(--line));
  border-left:3px solid var(--danger-solid);
  background:radial-gradient(220px circle at 100% 0%,color-mix(in srgb,var(--danger) 12%,transparent),transparent 70%),var(--card);
  box-shadow:var(--shadow-card),var(--card-hairline),0 0 0 1px color-mix(in srgb,var(--danger) 20%,transparent);
}
.wc.frozen,.wc.is-frozen{opacity:.64}
.wc.dragging{opacity:.35}
.wc.pressing{border-color:var(--accent);box-shadow:var(--shadow-pop)}
.wc.drop{border-color:var(--accent);box-shadow:inset 2px 0 0 var(--accent)}
.wc-ghost{position:fixed;z-index:9998;pointer-events:none;opacity:.88;transform:scale(.98)}

.wc-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.wc-title-wrap{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0}
.wc-name{font-size:0.9rem;font-weight:700;color:var(--fg-strong);cursor:pointer}
.wc-name:hover{color:var(--accent);text-decoration:underline;text-underline-offset:2px}
.wc-code{font-family:var(--font-mono);font-size:0.71rem;color:var(--dim);font-variant-numeric:tabular-nums}
.wc-tag{font-size:0.66rem;padding:1px 7px;border-radius:var(--radius-pill);font-weight:600;white-space:nowrap}
.wc-tag.is-triggered{background:var(--danger-bg);color:var(--danger-ink);border:1px solid color-mix(in srgb,var(--danger) 42%,transparent)}
.wc-tag.is-hot{background:var(--warn-bg);color:var(--warn-ink);border:1px solid color-mix(in srgb,var(--warn) 42%,transparent)}
.wc-tag.is-armed{background:var(--accent-bg);color:var(--accent-ink)}
.wc-tag.is-sys{background:var(--warn-bg);color:var(--warn-ink)}
.wc-tag.is-muted{background:var(--card2);color:var(--dim);border:1px solid var(--line)}

.wc-card-ops{display:flex;align-items:center;gap:5px;margin-left:auto;flex-wrap:wrap}
.wc-count{font-size:0.69rem;color:var(--dim);font-variant-numeric:tabular-nums;margin-right:2px}
.al-qbtn{
  font:inherit;font-size:0.69rem;padding:2px 8px;border-radius:var(--radius-sm);
  border:1px solid var(--line);background:var(--card2);color:var(--fg);cursor:pointer;white-space:nowrap;
  transition:border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard);
}
.al-qbtn:hover{border-color:var(--accent);color:var(--accent);background:var(--accent-bg)}

/* ---------------- 横向价格防线标尺 ---------------- */
.al-ruler{
  display:flex;flex-direction:column;gap:6px;padding:8px 10px;border-radius:var(--radius-sm);
  background:var(--card2);border:1px solid var(--line-soft);
}
.al-ruler.is-triggered{border-color:color-mix(in srgb,var(--danger) 36%,var(--line-soft))}
.al-ruler.is-hot{border-color:color-mix(in srgb,var(--warn) 36%,var(--line-soft))}
.al-ruler-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.al-ruler-title{font-size:0.68rem;color:var(--dim);font-weight:600}
.al-ruler-pills{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.al-ruler-pill{
  display:inline-flex;align-items:center;gap:4px;padding:1px 6px;border-radius:var(--radius-pill);
  font-size:0.66rem;font-variant-numeric:tabular-nums;border:1px solid var(--line-soft);background:var(--card);color:var(--fg);
}
.al-ruler-pill.is-triggered,.al-ruler-pill.is-hot{background:var(--danger-bg);color:var(--danger-ink);border-color:color-mix(in srgb,var(--danger) 40%,transparent)}
.al-ruler-pill.is-near{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn) 40%,transparent)}
.al-ruler-pill.is-target{background:var(--accent-bg);color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent) 36%,transparent)}
.al-ruler-pill.is-safe{background:var(--down-bg);color:var(--down-ink);border-color:color-mix(in srgb,var(--down) 32%,transparent)}
.al-ruler-pill.is-muted{color:var(--dim);background:var(--card3)}
.al-rp-val{font-weight:700;font-family:var(--font-num)}

.al-ruler-track{
  position:relative;height:10px;border-radius:var(--radius-pill);
  background:var(--card3);border:1px solid var(--line-soft);margin:5px 0 3px;
}
.al-ruler-track.is-empty{height:6px;margin:2px 0}
.al-ruler-empty-bar{height:100%;width:100%;border-radius:var(--radius-pill);background:repeating-linear-gradient(90deg,var(--line-soft),var(--line-soft) 6px,transparent 6px,transparent 12px)}
.al-ruler-zone{position:absolute;top:0;bottom:0;border-radius:var(--radius-pill);pointer-events:none}
.al-ruler-zone.is-stop{background:color-mix(in srgb,var(--danger) 18%,transparent)}
.al-ruler-zone.is-safe{background:color-mix(in srgb,var(--down) 20%,transparent)}
.al-ruler-zone.is-target{background:color-mix(in srgb,var(--accent) 18%,transparent)}

.al-pin{
  position:absolute;top:-4px;bottom:-4px;width:12px;transform:translateX(-50%);
  border:0;background:transparent;padding:0;cursor:pointer;display:flex;align-items:center;justify-content:center;
}
.al-pin-stem{position:absolute;top:2px;bottom:2px;width:2px;border-radius:2px;background:var(--accent-solid)}
.al-pin-dot{position:relative;width:8px;height:8px;border-radius:50%;background:var(--accent-solid);border:1.5px solid var(--card)}
.al-pin.is-triggered .al-pin-stem,.al-pin.is-triggered .al-pin-dot,
.al-pin.is-hot .al-pin-stem,.al-pin.is-hot .al-pin-dot{background:var(--danger-solid)}
.al-pin.is-near .al-pin-stem,.al-pin.is-near .al-pin-dot{background:var(--warn-solid)}
.al-pin.is-safe .al-pin-stem,.al-pin.is-safe .al-pin-dot{background:var(--down-solid)}
.al-pin.is-muted .al-pin-stem,.al-pin.is-muted .al-pin-dot{background:var(--dim)}

.al-now-pin{
  position:absolute;top:-5px;transform:translateX(-50%);
  display:flex;flex-direction:column;align-items:center;pointer-events:none;
}
.al-now-core{width:10px;height:18px;border-radius:3px;background:var(--fg-strong);border:2px solid var(--card);box-shadow:var(--shadow-card)}
.al-now-tag{font-size:0.58rem;line-height:1;color:var(--fg-strong);font-weight:700;margin-top:1px}
.al-ruler-scale{display:flex;justify-content:space-between;align-items:center;font-size:0.64rem;color:var(--dim);font-variant-numeric:tabular-nums;padding-top:4px}
.al-ruler-center{color:var(--fg);font-weight:600}

/* ---------------- 徽标与规则明细行 ---------------- */
.wc-badges{display:flex;flex-wrap:wrap;gap:5px}
.bdg{
  display:inline-flex;align-items:center;gap:4px;font-size:0.71rem;line-height:1.2;
  padding:3px 8px;border-radius:var(--radius-pill);border:1px solid var(--line);color:var(--dim);
  background:var(--card2);cursor:pointer;font-variant-numeric:tabular-nums;white-space:nowrap;position:relative;
}
.bdg.near::after{
  content:"";position:absolute;inset:-2px;border-radius:var(--radius-pill);
  border:1.5px solid var(--danger);opacity:calc(var(--prox, 0) * 0.85);pointer-events:none;
}
.bdg.hot,.bdg.trig{border-color:var(--danger);color:var(--danger-ink);background:var(--danger-bg)}
.bdg.lit{border-color:color-mix(in srgb,var(--accent) 52%,var(--line));color:var(--accent-ink);background:var(--accent-bg)}
.bdg.lit .dot{background:var(--accent-solid)}
.bdg.dead{opacity:.58;text-decoration:line-through;border-style:dashed}
.bdg .dot{width:6px;height:6px;border-radius:50%;background:var(--line);flex:none}
.bdg.dead .dot{background:transparent;border:1px solid var(--dim)}
.bdg.broken{border-color:var(--danger);color:var(--danger-ink);border-style:dashed;opacity:.92}
.bdg.broken .dot{background:var(--danger-solid)}
.bdg.au{border-style:dotted}
.org{font-size:0.63rem;padding:0 5px;border-radius:var(--radius-sm);border:1px solid var(--line);color:var(--dim);white-space:nowrap}
.org.o-manual{border-color:color-mix(in srgb,var(--accent) 45%,transparent);color:var(--accent-ink)}
.org.o-review{border-color:color-mix(in srgb,var(--warn) 45%,transparent);color:var(--warn-ink)}

.wc-rows{display:flex;flex-direction:column;gap:5px;border-top:1px dashed var(--line-soft);padding-top:7px}
.wc-row{
  display:flex;align-items:flex-start;justify-content:space-between;gap:8px;
  padding:5px 7px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);
}
.wc-row.is-muted{opacity:.68}
.wc-row.is-triggered{border-color:color-mix(in srgb,var(--danger) 36%,var(--line-soft))}
.wc-row.is-focus{border-color:var(--accent);box-shadow:0 0 0 1px color-mix(in srgb,var(--accent) 36%,transparent)}
.wc-row-main{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}
.wc-row-head{display:flex;align-items:center;gap:5px;flex-wrap:wrap;font-size:0.73rem}
.wc-row-badge{font-weight:600;color:var(--fg-strong)}
.wc-row-state{font-size:0.67rem;color:var(--dim)}
.wc-row-state.is-triggered{color:var(--danger-ink);font-weight:600}
.wc-row-win{font-family:var(--font-mono);font-size:0.66rem;color:var(--dim)}
.wc-row-trig{
  font-size:0.75rem;font-weight:600;color:var(--accent-ink);
  display:inline-flex;align-items:center;align-self:flex-start;
  padding:1px 7px;margin-top:2px;border-radius:var(--radius-sm);
  background:var(--accent-bg);border:1px solid color-mix(in srgb,var(--accent) 30%,transparent);
}
.wc-row.is-triggered .wc-row-trig{color:var(--danger-ink);background:var(--danger-bg);border-color:color-mix(in srgb,var(--danger) 36%,transparent)}
.wc-row-cond,.wc-row-note,.wc-foot-note{font-size:0.68rem;color:var(--dim);word-break:break-word}
.wc-foot-note.is-danger{color:var(--danger-ink)}
.wc-row .ops{display:flex;align-items:center;gap:4px;flex:none}

/* ---------------- 单条前向时间轴有效期滑块 ---------------- */
.al-exp-single{display:flex;align-items:center;gap:8px;margin-top:4px;padding-top:4px;border-top:1px dotted var(--line-soft);min-width:0}
.al-exp-track{position:relative;flex:1;min-width:88px;height:18px;display:flex;align-items:center}
.al-exp-rail{position:relative;width:100%;height:5px;border-radius:var(--radius-pill);background:var(--card3);overflow:hidden;pointer-events:none}
.al-exp-elapsed{position:absolute;top:0;bottom:0;left:0;background:color-mix(in srgb,var(--dim) 36%,var(--card3));border-radius:var(--radius-pill) 0 0 var(--radius-pill)}
.al-exp-remain{position:absolute;top:0;bottom:0;background:var(--accent-solid);border-radius:0 var(--radius-pill) var(--radius-pill) 0;transition:width var(--fx-fast) var(--ease-standard)}
.al-exp.is-warn .al-exp-remain{background:var(--warn)}
.al-exp.is-danger .al-exp-remain{background:var(--danger)}
.al-exp.is-perm .al-exp-remain{background:transparent}
.al-exp-now{position:absolute;top:3px;bottom:3px;width:2px;transform:translateX(-50%);background:var(--fg-strong);border-radius:2px;pointer-events:none;z-index:2;opacity:.85}
.al-exp-range{position:absolute;inset:0;width:100%;height:100%;margin:0;background:transparent;-webkit-appearance:none;appearance:none;cursor:ew-resize;z-index:3}
.al-exp-range::-webkit-slider-runnable-track{background:transparent;border:none;height:100%}
.al-exp-range::-moz-range-track{background:transparent;border:none;height:100%}
.al-exp-range::-webkit-slider-thumb{-webkit-appearance:none;appearance:none;width:12px;height:12px;border-radius:50%;background:var(--accent-solid);border:2px solid var(--card);box-shadow:var(--shadow-card);margin-top:3px;cursor:ew-resize}
.al-exp-range::-moz-range-thumb{width:12px;height:12px;border-radius:50%;background:var(--accent-solid);border:2px solid var(--card);box-shadow:var(--shadow-card);cursor:ew-resize}
.al-exp.is-warn .al-exp-range::-webkit-slider-thumb{background:var(--warn)}
.al-exp.is-warn .al-exp-range::-moz-range-thumb{background:var(--warn)}
.al-exp.is-danger .al-exp-range::-webkit-slider-thumb{background:var(--danger)}
.al-exp.is-danger .al-exp-range::-moz-range-thumb{background:var(--danger)}
.al-exp.is-perm .al-exp-range::-webkit-slider-thumb{background:var(--dim)}
.al-exp.is-perm .al-exp-range::-moz-range-thumb{background:var(--dim)}
.al-exp-status{font-size:0.66rem;font-family:var(--font-num);font-variant-numeric:tabular-nums;color:var(--dim);white-space:nowrap;flex:none}
.al-exp.is-warn .al-exp-status{color:var(--warn-ink);font-weight:600}
.al-exp.is-danger .al-exp-status{color:var(--danger-ink);font-weight:600}
.al-exp-perm{
  font:inherit;font-size:0.62rem;padding:1px 6px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card);color:var(--dim);cursor:pointer;white-space:nowrap;flex:none;
}
.al-exp-perm:hover{border-color:var(--accent);color:var(--accent-ink)}

/* 抽屉有效期快捷芯片 */
.al-ttl-chips{display:flex;flex-wrap:wrap;gap:6px}
.al-ttl-chip{
  font:inherit;font-size:0.74rem;padding:4px 10px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card2);color:var(--fg);cursor:pointer;
  transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard);
}
.al-ttl-chip:hover{border-color:var(--accent);color:var(--accent-ink)}
.al-ttl-chip.is-active{border-color:var(--accent-solid);background:var(--accent-bg);color:var(--accent-ink);font-weight:600}
.wc-more-btn{border:1px dashed var(--line);background:transparent;color:var(--dim);font:inherit;font-size:0.7rem;padding:3px 8px;border-radius:var(--radius-sm);cursor:pointer;text-align:center}
.wc-more-btn:hover{border-color:var(--accent);color:var(--accent)}
.wc-foot{font-size:0.69rem;color:var(--dim);display:flex;gap:10px;flex-wrap:wrap;padding-top:2px}
.wc-foot-hit{color:var(--danger-ink);font-weight:600}

/* ---------------- 右键菜单 ---------------- */
.al-menu{
  position:fixed;z-index:9999;min-width:164px;padding:4px;border-radius:var(--radius-md);
  background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop);
  backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);
}
.al-mi{display:block;width:100%;text-align:left;font:inherit;font-size:0.76rem;padding:6px 10px;border:none;background:transparent;color:var(--fg);cursor:pointer;border-radius:var(--radius-sm)}
.al-mi:hover{background:var(--accent-bg);color:var(--accent-ink)}

/* ---------------- 可折叠决策记录区 ---------------- */
.al-records{display:flex;flex-direction:column;gap:10px}
.al-fold{display:flex;flex-direction:column;gap:9px;background:var(--card);border:1px solid var(--line);border-radius:var(--radius-md);padding:11px 13px}
.al-fold-hd{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.al-fold-title{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.al-fold-meta{font-size:0.72rem;color:var(--dim);font-variant-numeric:tabular-nums}
.al-fold-right{display:flex;align-items:center;gap:8px;margin-left:auto}
.al-fold-pill{font-size:0.69rem;padding:2px 8px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);color:var(--dim);font-variant-numeric:tabular-nums}
.al-fold-pill.is-hit{background:var(--danger-bg);color:var(--danger-ink);border-color:color-mix(in srgb,var(--danger) 38%,transparent)}
.al-fold-btn{border:1px solid var(--line);background:var(--card2);color:var(--fg);font:inherit;font-size:0.71rem;padding:3px 9px;border-radius:var(--radius-pill);cursor:pointer}
.al-fold-btn:hover{border-color:var(--accent);color:var(--accent)}
.al-fold-body{display:flex;flex-direction:column;gap:8px;padding-top:6px;border-top:1px solid var(--line-soft)}

.al-dp-ttl{font-size:0.84rem;font-weight:700;color:var(--fg-strong)}
.al-dp-pill{display:inline-flex;align-items:center;gap:5px;border-radius:var(--radius-pill);padding:1px 8px;font-size:0.69rem;border:1px solid currentColor;white-space:nowrap}
.al-dp-pill .dot{width:6px;height:6px;border-radius:50%;background:currentColor;flex:none}
.al-dp-pill.run{color:var(--down-ink)}
.al-dp-pill.stale{color:var(--warn-ink)}
.al-dp-pill.exit{color:var(--dim)}

/* ---------------- 复盘盯盘草案确认带 ---------------- */
.al-rv-drafts{
  display:flex;flex-direction:column;gap:8px;
  padding:10px 12px;border-radius:var(--radius-md);
  background:var(--card);border:1px solid color-mix(in srgb,var(--warn) 42%,var(--line));
}
.al-rv-hd{display:flex;align-items:center;justify-content:space-between;gap:8px}
.al-rv-ttl{font-size:0.79rem;font-weight:700;color:var(--warn-ink)}
.al-rv-list{display:flex;flex-direction:column;gap:6px}
.al-rv-row{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  padding:6px 8px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);
}
.al-rv-info{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}
.al-rv-main{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:0.75rem;color:var(--fg-strong)}
.al-rv-rule{font-size:0.7rem;padding:1px 6px;border-radius:var(--radius-pill);background:var(--accent-bg);color:var(--accent-ink)}
.al-rv-note{font-size:0.69rem;color:var(--dim)}
.al-rv-ops{display:flex;align-items:center;gap:6px;flex:none}
.al-rv-btn{
  font:inherit;font-size:0.71rem;padding:3px 9px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer;
  transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-standard);
}
.al-rv-btn:hover{border-color:var(--accent);color:var(--accent-ink)}
.al-rv-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.al-rv-btn:active{transform:scale(0.97)}
.al-rv-btn.pri{border-color:var(--accent-solid);background:var(--accent-bg);color:var(--accent-ink);font-weight:600}
.al-dp-pill.unknown{color:var(--warn-ink)}
.al-dp-kpis{display:flex;gap:14px;flex-wrap:wrap;font-size:0.74rem;color:var(--dim);font-variant-numeric:tabular-nums}
.al-dp-kpi{display:inline-flex;align-items:baseline;gap:5px}
.al-dp-kpi b{font-size:1rem;color:var(--fg-strong);font-variant-numeric:tabular-nums}
.al-dp-kpi b.zero{color:var(--dim);font-weight:600}
.al-dp-kpi .v{font-family:var(--font-mono);color:var(--fg)}
.al-dpw{
  display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:0.77rem;line-height:1.55;
  border:1.5px solid var(--danger);border-radius:var(--radius-md);padding:8px 12px;
  background:var(--danger-bg);color:var(--danger-ink);
}
.al-dpw-desc{flex:1 1 240px}
.al-dpw.warn{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink)}
.al-dp-on{display:flex;align-items:center;gap:8px;font-size:0.73rem;color:var(--dim);flex-wrap:wrap}
.al-dpi{border-top:1px dashed var(--line-soft);padding:3px 0}
.al-dpr{
  display:grid;grid-template-columns:130px minmax(0,1fr) 48px 86px 64px minmax(0,1.2fr) 96px;
  gap:8px;align-items:center;cursor:pointer;font-size:0.74rem;padding:4px 0;list-style:none;
}
.al-dpr::-webkit-details-marker{display:none}
.al-dpr .i{font-family:var(--font-mono);font-size:0.7rem;color:var(--fg-strong);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-dpr .t{color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-dpr .sev{font-size:0.66rem;text-align:center;border-radius:var(--radius-sm);border:1px solid currentColor;white-space:nowrap}
.al-dpr .sev.alert{color:var(--danger-ink)}
.al-dpr .sev.action{color:var(--warn-ink)}
.al-dpr .sev.other{color:var(--dim)}
.al-dpr .w,.al-dpr .c{font-size:0.69rem;color:var(--dim);white-space:nowrap;font-variant-numeric:tabular-nums}
.al-dpr .cd{font-size:0.72rem;color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-dpr .h{text-align:right;font-size:0.69rem;color:var(--dim);white-space:nowrap;font-variant-numeric:tabular-nums}
.al-dpr .h.on{color:var(--danger-ink);font-weight:650}
.al-dpd{padding:4px 0 7px;font-size:0.72rem;line-height:1.7;color:var(--fg)}
.al-dpd .raw{font-family:var(--font-mono);font-size:0.66rem;color:var(--dim);word-break:break-all;margin-top:3px}
.al-dp-note{font-size:0.7rem;color:var(--dim);line-height:1.6}

.al-flow{display:flex;flex-direction:column;gap:4px;font-size:0.74rem;font-variant-numeric:tabular-nums}
.al-fr{display:grid;grid-template-columns:108px 1fr auto;gap:8px;padding:4px 0;border-bottom:1px dashed var(--line-soft)}
.al-fr .t{color:var(--dim);font-family:var(--font-mono)}
.al-fr .s{color:var(--fg)}
.al-fr .d{font-size:0.69rem;color:var(--dim)}
.al-todo{display:flex;flex-direction:column;gap:4px;font-size:0.74rem}
.al-td{display:flex;gap:8px;color:var(--fg)}
.al-td.danger{color:var(--danger-ink)}
.al-empty{font-size:0.75rem;color:var(--dim);padding:8px 0}
.al-note{font-size:0.69rem;color:var(--dim);line-height:1.65;white-space:pre-line;padding:4px 2px}

@media (max-width:760px){
  .al-grid{grid-template-columns:1fr}
  .al-form{grid-template-columns:1fr}
  .al-dpr{grid-template-columns:minmax(0,1fr) 82px}
  .al-dpr .sev,.al-dpr .w,.al-dpr .c{display:none}
}
html[data-userfx="off"] .al-drawer,
html[data-userfx="off"] .al-drawer-scrim,
html[data-userfx="off"] .al-kpi,
html[data-userfx="off"] .al-btn{transition:none}
@media (prefers-reduced-motion:reduce){
  .al-drawer,.al-drawer-scrim,.al-kpi,.al-btn{transition:none}
}
`;

export function ensureCss() {
  if (typeof document === 'undefined' || !document.head) return false;
  if (document.getElementById(ALERT_STYLE_ID)) return true;
  const s = document.createElement('style');
  s.id = ALERT_STYLE_ID;
  s.textContent = ALERT_CSS;
  document.head.appendChild(s);
  return true;
}
