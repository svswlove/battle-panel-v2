// 后台动态关系图 + 排障面板 + 明细表样式（100% 走 themes.css 语义 token，零裸色值、零内部滚动条、零 sticky）。

export const OPS_STYLE_ID = 'ops-card-css';

export const OPS_CSS = `
.ops-card{display:flex;flex-direction:column;gap:12px}

/* ---------- 顶部指挥条 ---------- */
.ops-cmd{display:flex;flex-direction:column;gap:9px;padding:12px 14px;border-radius:var(--radius-md);
  background:linear-gradient(135deg,color-mix(in srgb,var(--accent) 5%,var(--card)),var(--card2) 64%);
  border:1px solid var(--line)}
.ops-cmd-top{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.ops-cmd-status{display:inline-flex;align-items:center;gap:7px;padding:4px 11px;border-radius:var(--radius-pill);
  font-weight:600;font-size:0.88rem;border:1px solid var(--line);background:var(--card)}
.ops-cmd-status .ops-sdot{width:8px;height:8px;border-radius:var(--radius-pill);background:var(--down-solid);flex:0 0 auto}
.ops-cmd-status.ok{color:var(--down-ink);border-color:color-mix(in srgb,var(--down) 45%,var(--line));background:var(--down-bg)}
.ops-cmd-status.ok .ops-sdot{background:var(--down-solid)}
.ops-cmd-status.bad{color:var(--up-ink);border-color:color-mix(in srgb,var(--up) 55%,var(--line));background:var(--up-bg)}
.ops-cmd-status.bad .ops-sdot{background:var(--up-solid)}
.ops-cmd-status.warn{color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn) 55%,var(--line));background:var(--warn-bg)}
.ops-cmd-status.warn .ops-sdot{background:var(--warn-solid)}

.ops-kpis{display:flex;align-items:center;gap:8px;flex-wrap:wrap;flex:1 1 auto}
.ops-kpi{display:inline-flex;align-items:center;gap:6px;padding:4px 11px;border-radius:var(--radius-pill);
  background:var(--card);border:1px solid var(--line);font-size:0.76rem;color:var(--fg);font-variant-numeric:tabular-nums}
.ops-kpi b{color:var(--dim);font-weight:500}
.ops-kpi .num{font-family:var(--font-mono);font-weight:700;color:var(--fg-strong)}
.ops-kpi .ops-kpi-sub{font-size:0.69rem;color:var(--dim)}
.ops-kpi.is-ok{border-color:color-mix(in srgb,var(--down) 36%,var(--line))}
.ops-kpi.is-bad{border-color:var(--up);background:var(--up-bg)}
.ops-kpi.is-bad .num{color:var(--up-ink)}
.ops-kpi.is-warn{border-color:var(--warn);background:var(--warn-bg)}
.ops-kpi.is-warn .num{color:var(--warn-ink)}

.ops-cmd-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.ops-cmd-meta{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:0.72rem;color:var(--dim);
  padding-top:6px;border-top:1px solid var(--line-soft)}
.ops-cmd-meta .ops-tag{display:inline-flex;align-items:center;padding:1px 8px;border-radius:var(--radius-pill);
  background:var(--card3);color:var(--fg);font-size:0.6875rem}
.ops-cmd-meta .ops-tag.ssot{background:var(--accent-bg);color:var(--accent-ink)}

/* 分段按钮 / 通用按钮 */
.ops-seg{display:inline-flex;align-items:center;border:1px solid var(--line);border-radius:var(--radius-sm);
  background:var(--card);overflow:hidden}
.ops-seg button{border:0;background:transparent;color:var(--dim);padding:4px 10px;font-size:0.72rem;
  font-family:inherit;cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.ops-seg button:hover{color:var(--fg);background:var(--card2)}
.ops-seg button.active{background:var(--accent-bg);color:var(--accent-ink);font-weight:600}

.ops-btn{border:1px solid var(--accent);background:transparent;color:var(--accent);border-radius:var(--radius-sm);
  padding:3px 10px;font-size:0.72rem;font-family:inherit;cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard)}
.ops-btn:hover{background:var(--accent-bg)}
.ops-btn:disabled{opacity:.48;cursor:not-allowed}
.ops-btn.subtle{border-color:var(--line);color:var(--fg);background:var(--card)}
.ops-btn.subtle:hover{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
.ops-btn.active{background:var(--accent-bg);color:var(--accent-ink);border-color:var(--accent);font-weight:600}
.ops-btn.danger{border-color:var(--danger);color:var(--danger-ink);background:var(--danger-bg)}
.ops-btn.is-rerun{border-color:var(--up);background:var(--up-bg);color:var(--up-ink);font-weight:600}
.ops-btn.is-rerun:hover:not(:disabled){background:var(--up-solid);color:var(--up-on);border-color:var(--up-solid)}
.ops-pdot{display:inline-block;width:7px;height:7px;border-radius:var(--radius-pill);background:var(--dim);margin-right:5px;vertical-align:middle}
.ops-btn.is-pulse-on .ops-pdot{background:var(--down-solid);animation:opsPulseDot 1.6s ease-in-out infinite}

.ops-msg{font-size:0.72rem;color:var(--dim);min-height:14px;margin-left:auto}
.ops-msg.err{color:var(--up-ink);font-weight:600}
.ops-msg.ok{color:var(--down-ink);font-weight:600}

/* ---------- 故障波及条（Incident Strip） ---------- */
.ops-incidents{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:9px 12px;
  border-radius:var(--radius-md);background:color-mix(in srgb,var(--danger-bg) 82%,var(--card));
  border:1px solid color-mix(in srgb,var(--danger) 68%,var(--line))}
.ops-incidents-hd{font-size:0.76rem;font-weight:700;color:var(--danger-ink);white-space:nowrap;margin-right:2px}
.ops-inc-list{display:flex;align-items:center;gap:8px;flex-wrap:wrap;flex:1 1 auto}
.ops-inc-item{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;padding:3px 6px 3px 3px;
  border-radius:var(--radius-md);background:var(--card);border:1px solid color-mix(in srgb,var(--danger) 42%,var(--line))}
.ops-inc-item.warn{border-color:color-mix(in srgb,var(--warn) 46%,var(--line))}
.ops-inc-pill{display:inline-flex;align-items:center;gap:6px;padding:3px 9px;border-radius:var(--radius-pill);
  border:1px solid transparent;background:transparent;color:var(--fg);font-size:0.74rem;
  font-family:inherit;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard)}
.ops-inc-pill:hover{background:var(--danger-bg);color:var(--danger-ink)}
.ops-inc-pill.warn{color:var(--warn-ink)}
.ops-inc-pill.warn:hover{background:var(--warn-bg)}
.ops-inc-pill.active{background:var(--danger-solid);color:var(--danger-on);border-color:var(--danger-solid);font-weight:600}
.ops-inc-pill.warn.active{background:var(--warn-solid);color:var(--warn-on);border-color:var(--warn-solid)}
.ops-inc-badge{font-family:var(--font-mono);font-size:0.6875rem;padding:0 5px;border-radius:var(--radius-pill);
  background:var(--card2);color:var(--dim)}
.ops-inc-pill.active .ops-inc-badge{background:var(--card);color:var(--fg-strong)}
.ops-inc-steps{font-size:0.69rem;color:var(--up-ink);background:var(--up-bg);padding:1px 7px;border-radius:var(--radius-pill);
  border:1px solid color-mix(in srgb,var(--up) 35%,var(--line));max-width:340px;overflow-wrap:anywhere}

/* ---------- 动态关系图容器与工具栏 ---------- */
.ops-graph-shell{display:flex;flex-direction:column;gap:8px;padding:10px 12px;border-radius:var(--radius-md);
  background:var(--card);border:1px solid var(--line)}
.ops-graph-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ops-filters{display:flex;align-items:center;gap:5px;flex-wrap:wrap;flex:1 1 auto}
.ops-chip{display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:0.73rem;
  font-family:inherit;cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard)}
.ops-chip:hover{color:var(--fg);border-color:var(--accent)}
.ops-chip.active{background:var(--accent-bg);color:var(--accent-ink);border-color:var(--accent);font-weight:600}
.ops-chip.has-err{border-color:var(--up);color:var(--up-ink)}
.ops-chip.has-err.active{background:var(--up-bg);color:var(--up-ink);border-color:var(--up)}

.ops-graph-tools{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.ops-zoom-grp{display:inline-flex;align-items:center;border:1px solid var(--line);border-radius:var(--radius-sm);
  background:var(--card2);overflow:hidden}
.ops-zoom-grp button{border:0;background:transparent;color:var(--fg);padding:3px 8px;font-size:0.74rem;
  font-family:var(--font-mono);cursor:pointer;white-space:nowrap}
.ops-zoom-grp button:hover{background:var(--accent-bg);color:var(--accent-ink)}

.ops-legend{display:flex;align-items:center;gap:12px;flex-wrap:wrap;font-size:0.6875rem;color:var(--dim);padding:0 2px}
.ops-leg-item{display:inline-flex;align-items:center;gap:5px}
.ops-leg-dot{width:8px;height:8px;border-radius:var(--radius-pill);display:inline-block}
.ops-leg-dot.ok{background:var(--down-solid)}
.ops-leg-dot.run{background:var(--accent-solid)}
.ops-leg-dot.warn{background:var(--warn-solid)}
.ops-leg-dot.err{background:var(--up-solid)}
.ops-leg-dot.idle{background:var(--dim)}

/* SVG 画布视口：零内部滚动条，缩放/平移全靠 viewBox */
.ops-graph-viewport{position:relative;width:100%;overflow:hidden;border-radius:var(--radius-sm);
  background:var(--bg);border:1px solid var(--line-soft);user-select:none;touch-action:none;cursor:grab}
.ops-graph-viewport.is-panning{cursor:grabbing}
.ops-graph-svg{display:block;width:100%;height:auto}

/* SVG 泳道与节点样式 */
.ops-lane-bg{fill:var(--card);stroke:var(--line);stroke-width:1}
.ops-lane-title{fill:var(--fg-strong);font-size:13px;font-weight:600;font-family:var(--font-ui)}
.ops-lane-sub{fill:var(--dim);font-size:10.5px;font-family:var(--font-ui)}
.ops-lane-count{fill:var(--dim);font-size:10.5px;font-family:var(--font-mono)}

.ops-node{cursor:pointer;transition:opacity var(--fx-fast) var(--ease-standard)}
.ops-node.is-dim{opacity:0.14}
.ops-node-opaque{fill:var(--card);stroke:none}
.ops-node-box{fill:var(--card2);stroke:var(--line);stroke-width:1.2;transition:stroke var(--fx-fast) var(--ease-standard),fill var(--fx-fast) var(--ease-standard)}
.ops-node:hover .ops-node-box{fill:var(--card3);stroke:var(--accent)}
.ops-node.is-selected .ops-node-box{fill:var(--card3);stroke:var(--accent);stroke-width:2.2}
.ops-node.h-error .ops-node-box{stroke:var(--up);fill:var(--up-bg)}
.ops-node.h-warn .ops-node-box{stroke:var(--warn);fill:var(--warn-bg)}
.ops-node.h-running .ops-node-box{stroke:var(--accent);fill:var(--accent-bg)}
.ops-node.h-ok .ops-node-box{stroke:var(--line)}
.ops-node.h-idle .ops-node-box{stroke:var(--line-soft);fill:var(--card)}

.ops-node-bar{rx:2}
.ops-node-bar.h-ok{fill:var(--down-solid)}
.ops-node-bar.h-running{fill:var(--accent-solid)}
.ops-node-bar.h-warn{fill:var(--warn-solid)}
.ops-node-bar.h-error{fill:var(--up-solid)}
.ops-node-bar.h-idle{fill:var(--dim)}

.ops-node-dot.h-ok{fill:var(--down-solid)}
.ops-node-dot.h-running{fill:var(--accent-solid)}
.ops-node-dot.h-warn{fill:var(--warn-solid)}
.ops-node-dot.h-error{fill:var(--up-solid)}
.ops-node-dot.h-idle{fill:var(--dim)}

.ops-node-pulse{fill:none;stroke-width:1.6;transform-box:fill-box;transform-origin:center;animation:opsPulseRing 1.8s ease-out infinite}
.ops-node-pulse.h-running{stroke:var(--accent)}
.ops-node-pulse.h-error{stroke:var(--up);animation-duration:1.2s}
.ops-node-beat-ring{fill:none;stroke:var(--accent-solid);stroke-width:1.8;opacity:0;pointer-events:none;transform-box:fill-box;transform-origin:center}
.ops-node.is-beating .ops-node-beat-ring{animation:opsBeatRipple 1.4s ease-out 1}
.ops-node.is-beating .ops-node-box{stroke:var(--accent);stroke-width:1.9}
.ops-node-hm-dot{fill:var(--up-solid)}
.ops-node-hm-txt{fill:var(--up-ink);font-size:8px;font-weight:600;font-family:var(--font-mono)}

.ops-node-title{fill:var(--fg-strong);font-size:11.5px;font-weight:600;font-family:var(--font-ui)}
.ops-node-sub{fill:var(--dim);font-size:9.8px;font-family:var(--font-mono)}
.ops-node-pill-bg.h-ok{fill:var(--down-bg)}
.ops-node-pill-bg.h-running{fill:var(--accent-bg)}
.ops-node-pill-bg.h-warn{fill:var(--warn-bg)}
.ops-node-pill-bg.h-error{fill:var(--up-bg)}
.ops-node-pill-bg.h-idle{fill:var(--card3)}
.ops-node-pill-txt{font-size:9.5px;font-weight:600;font-family:var(--font-ui)}
.ops-node-pill-txt.h-ok{fill:var(--down-ink)}
.ops-node-pill-txt.h-running{fill:var(--accent-ink)}
.ops-node-pill-txt.h-warn{fill:var(--warn-ink)}
.ops-node-pill-txt.h-error{fill:var(--up-ink)}
.ops-node-pill-txt.h-idle{fill:var(--dim)}
.ops-node-red-bg{fill:var(--danger-bg);stroke:var(--danger);stroke-width:0.8}
.ops-node-red-txt{fill:var(--danger-ink);font-size:8.5px;font-weight:600;font-family:var(--font-ui)}

/* SVG 连线与流光动画 */
.ops-edge-g{transition:opacity var(--fx-fast) var(--ease-standard)}
.ops-edge-g.is-dim{opacity:0.14}
.ops-edge-base{fill:none;stroke-linecap:round;stroke-width:1.4;opacity:0.45}
.ops-edge-base.h-ok{stroke:var(--down)}
.ops-edge-base.h-running{stroke:var(--accent);stroke-width:2;opacity:0.65}
.ops-edge-base.h-warn{stroke:var(--warn);stroke-width:1.6;opacity:0.6}
.ops-edge-base.h-error{stroke:var(--up);stroke-width:2.2;opacity:0.8}
.ops-edge-base.h-idle{stroke:var(--line);stroke-width:1.1;opacity:0.55}

.ops-edge-flow{fill:none;stroke-linecap:round;stroke-width:1.8;stroke-dasharray:6 10;animation:opsFlow 1.6s linear infinite}
.ops-edge-flow.h-ok{stroke:var(--down-ink);animation-duration:2.2s}
.ops-edge-flow.h-running{stroke:var(--accent-ink);stroke-width:2.4;stroke-dasharray:8 8;animation-duration:0.85s}
.ops-edge-flow.h-warn{stroke:var(--warn-ink);stroke-dasharray:5 11;animation-duration:2.6s}
.ops-edge-flow.h-error{stroke:var(--up-ink);stroke-width:2.5;stroke-dasharray:7 7;animation-duration:0.95s}
.ops-edge-g.is-hi .ops-edge-base{opacity:0.9;stroke-width:2.2}
.ops-edge-g.is-hi .ops-edge-flow{stroke-width:2.6}
.ops-edge-g.is-beating .ops-edge-base{stroke:var(--accent);opacity:0.95;stroke-width:2.5}
.ops-edge-g.is-beating .ops-edge-flow{stroke:var(--accent-ink);stroke-width:2.8}

.ops-edge-lbl-bg{fill:var(--card2);stroke:var(--line);stroke-width:0.8;rx:4;opacity:0;pointer-events:none}
.ops-edge-lbl{fill:var(--fg);font-size:9.5px;font-family:var(--font-ui);text-anchor:middle;opacity:0;pointer-events:none}
.ops-edge-g.is-lbl-on .ops-edge-lbl-bg,.ops-edge-g.is-lbl-on .ops-edge-lbl,
.ops-edge-g:hover .ops-edge-lbl-bg,.ops-edge-g:hover .ops-edge-lbl{opacity:1}

@keyframes opsFlow{
  from{stroke-dashoffset:32}
  to{stroke-dashoffset:0}
}
@keyframes opsPulseRing{
  0%{opacity:0.85;transform:scale(1)}
  100%{opacity:0;transform:scale(2.4)}
}
@keyframes opsBeatRipple{
  0%{opacity:0.9;transform:scale(1)}
  100%{opacity:0;transform:scale(2.9)}
}
@keyframes opsPulseDot{
  0%,100%{opacity:1}
  50%{opacity:0.35}
}

/* 动效降级：off 与 prefers-reduced-motion 一律暂停动画 */
html[data-userfx="off"] .ops-edge-flow,
html[data-userfx="off"] .ops-node-pulse,
html[data-userfx="off"] .ops-node-beat-ring,
html[data-userfx="off"] .ops-pdot{animation:none !important}
@media (prefers-reduced-motion: reduce){
  .ops-edge-flow,.ops-node-pulse,.ops-node-beat-ring,.ops-pdot{animation:none !important}
}

/* ---------- 节点排障详情面板（流式展开，零内部滚动） ---------- */
.ops-inspector{display:flex;flex-direction:column;gap:10px;padding:12px 14px;border-radius:var(--radius-md);
  background:var(--card2);border:1px solid var(--line)}
.ops-inspector.is-empty{padding:8px 12px;color:var(--dim);font-size:0.76rem}
.ops-ins-hd{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ops-ins-title{font-size:0.95rem;font-weight:600;color:var(--fg-strong)}
.ops-ins-id{font-family:var(--font-mono);font-size:0.72rem;color:var(--dim);padding:1px 6px;border-radius:var(--radius-sm);background:var(--card)}
.ops-ins-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-left:auto}
.ops-ins-summary{font-size:0.8rem;color:var(--fg);line-height:1.55}

.ops-ins-boxes{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:8px}
.ops-ins-box{padding:8px 10px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line)}
.ops-ins-box.is-impact{border-color:var(--warn);background:var(--warn-bg)}
.ops-ins-box.is-recover{border-color:var(--accent);background:var(--accent-bg)}
.ops-ins-box h4{margin:0 0 4px;font-size:0.74rem;color:var(--fg-strong)}
.ops-ins-box p{margin:0;font-size:0.76rem;color:var(--fg);line-height:1.55;overflow-wrap:anywhere}

.ops-kv-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(175px,1fr));gap:6px}
.ops-kv-item{padding:6px 8px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft)}
.ops-kv-k{font-size:0.6875rem;color:var(--dim)}
.ops-kv-v{font-size:0.76rem;color:var(--fg-strong);font-family:var(--font-mono);margin-top:2px;overflow-wrap:anywhere}

/* 盘后主链步骤网格 & hub 子产物列表 */
.ops-sub-title{font-size:0.76rem;font-weight:600;color:var(--fg-strong);margin-top:2px}
.ops-step-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:6px}
.ops-step-card{padding:5px 8px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line);font-size:0.72rem}
.ops-step-card.st-ok{border-color:var(--down);background:var(--down-bg)}
.ops-step-card.st-fail{border-color:var(--up);background:var(--up-bg)}
.ops-step-card.st-run{border-color:var(--accent);background:var(--accent-bg)}
.ops-step-card.st-skip{border-color:var(--line-soft);background:var(--card)}
.ops-step-name{font-weight:600;color:var(--fg-strong)}
.ops-step-meta{font-family:var(--font-mono);font-size:0.6875rem;color:var(--dim);margin-top:2px}

.ops-children-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:6px}
.ops-child-card{display:flex;align-items:center;justify-content:space-between;gap:6px;padding:5px 8px;
  border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft);font-size:0.73rem}
.ops-child-card .ops-child-lbl{color:var(--fg);font-weight:500;overflow-wrap:anywhere}
.ops-child-card .ops-child-dt{font-family:var(--font-mono);font-size:0.6875rem;color:var(--dim);white-space:nowrap}

/* 上游/下游邻接跳转胶囊 */
.ops-rel-row{display:flex;align-items:flex-start;gap:8px;flex-wrap:wrap;font-size:0.74rem}
.ops-rel-lbl{color:var(--dim);font-weight:600;padding-top:3px;min-width:58px}
.ops-rel-list{display:flex;align-items:center;gap:5px;flex-wrap:wrap;flex:1 1 auto}
.ops-rel-pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card);color:var(--fg);font-size:0.72rem;font-family:inherit;cursor:pointer}
.ops-rel-pill:hover{border-color:var(--accent);color:var(--accent-ink);background:var(--accent-bg)}
.ops-rel-pill .dot{width:7px;height:7px;border-radius:var(--radius-pill)}
.ops-rel-pill .dot.h-ok{background:var(--down-solid)}
.ops-rel-pill .dot.h-running{background:var(--accent-solid)}
.ops-rel-pill .dot.h-warn{background:var(--warn-solid)}
.ops-rel-pill .dot.h-error{background:var(--up-solid)}
.ops-rel-pill .dot.h-idle{background:var(--dim)}

/* ---------- 7 天健康热力条 ---------- */
.ops-hm{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:6px 9px;
  border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft)}
.ops-hm.is-compact{padding:4px 7px;gap:8px;background:var(--card2)}
.ops-hm-bar{display:inline-flex;align-items:center;gap:6px}
.ops-hm-date{font-family:var(--font-mono);font-size:0.6875rem;color:var(--dim)}
.ops-hm-cells{display:inline-flex;align-items:center;gap:4px}
.ops-hm-cell{width:13px;height:13px;border-radius:3px;display:inline-block;box-sizing:border-box}
.ops-hm.is-compact .ops-hm-cell{width:11px;height:11px}
.ops-hm-cell.hm-ok{background:var(--down-solid)}
.ops-hm-cell.hm-warn{background:var(--warn-solid)}
.ops-hm-cell.hm-error{background:var(--up-solid)}
.ops-hm-cell.hm-idle{background:var(--line)}
.ops-hm-cell.hm-none{background:transparent;border:1px dashed var(--line)}
.ops-hm-stats{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap}
.ops-hm-stat{font-size:0.72rem;padding:1px 8px;border-radius:var(--radius-pill);
  background:var(--card2);color:var(--dim);border:1px solid var(--line-soft)}
.ops-hm-stat.is-ok{background:var(--down-bg);color:var(--down-ink);border-color:var(--down)}
.ops-hm-stat.is-warn{background:var(--warn-bg);color:var(--warn-ink);border-color:var(--warn)}
.ops-hm-stat.is-bad{background:var(--up-bg);color:var(--up-ink);border-color:var(--up)}
.ops-hm-streak{font-size:0.7rem;font-weight:600;padding:1px 7px;border-radius:var(--radius-pill);
  background:var(--danger-bg);color:var(--danger-ink);border:1px solid var(--danger)}

/* ---------- Hana AI 定时班次实时回执列表（零内部滚动条） ---------- */
.ops-hana-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:8px}
.ops-hana-card{display:flex;flex-direction:column;gap:7px;padding:8px 10px;
  border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line)}
.ops-hana-card.is-bad{border-color:var(--up);background:var(--up-bg)}
.ops-hana-card.is-off{opacity:0.72}
.ops-hana-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.ops-hana-name{font-size:0.8rem;font-weight:600;color:var(--fg-strong);overflow-wrap:anywhere}
.ops-hana-badges{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.ops-hana-meta{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 8px;font-size:0.71rem;color:var(--fg)}
.ops-hana-meta b{color:var(--dim);font-weight:500;margin-right:4px}
.ops-hana-foot{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;margin-top:2px}

/* ---------- 流式只读日志抽屉（零内部滚动条，交由 .stage 统一滚动） ---------- */
.ops-log-drawer{display:flex;flex-direction:column;gap:8px;padding:10px 12px;margin-top:4px;
  border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line)}
.ops-log-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.ops-log-title{font-size:0.82rem;font-weight:600;color:var(--fg-strong)}
.ops-log-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.ops-log-meta{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:0.7rem;color:var(--dim)}
.ops-log-files{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.ops-log-empty{padding:10px 12px;border-radius:var(--radius-sm);background:var(--bg);
  border:1px solid var(--line-soft);font-size:0.75rem;color:var(--dim)}
.ops-log-empty.is-err{background:var(--up-bg);color:var(--up-ink);border-color:var(--up)}
.ops-log-pre{overflow:visible;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;
  font-family:var(--font-mono);font-size:0.72rem;line-height:1.5;margin:0;padding:6px 0;
  background:var(--bg);border:1px solid var(--line-soft);border-radius:var(--radius-sm)}
.ops-log-line{display:flex;align-items:flex-start;gap:8px;padding:1px 10px;color:var(--fg)}
.ops-log-line.lvl-error{background:var(--up-bg);color:var(--up-ink)}
.ops-log-line.lvl-warn{background:var(--warn-bg);color:var(--warn-ink)}
.ops-log-no{flex:0 0 34px;text-align:right;color:var(--dim);user-select:none;font-variant-numeric:tabular-nums}
.ops-log-txt{flex:1 1 auto;min-width:0;white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word}

/* ---------- 经典明细表 + 红卡 + 退役折叠区 + 脚注 ---------- */
.ops-src{color:var(--dim);font-size:0.7rem;line-height:1.6}
.ops-pill{display:inline-block;padding:1px 8px;border-radius:var(--radius-pill);font-size:0.75rem;white-space:nowrap;background:var(--card2);color:var(--dim)}
.ops-pill.ops-ok{background:var(--down-bg);color:var(--down-ink)}
.ops-pill.ops-bad{background:var(--up-bg);color:var(--up-ink)}
.ops-pill.ops-warn{background:var(--warn-bg);color:var(--warn-ink)}
.ops-pill.ops-idle{background:var(--card2);color:var(--dim);border:1px solid var(--line-soft)}
.ops-pill.ops-red{background:var(--danger-bg);color:var(--danger-ink)}
.ops-pill.ops-run{background:var(--accent-bg);color:var(--accent-ink)}
.ops-sec{display:flex;flex-direction:column;gap:7px;margin-top:4px}
.ops-sec-t{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:0.82rem;font-weight:600;color:var(--fg-strong)}
.ops-wrap{border:1px solid var(--line);border-radius:var(--radius-md);background:var(--card);box-shadow:var(--shadow-card),var(--card-hairline)}
.ops-retired-wrap{border:1px solid var(--line);border-radius:var(--radius-md);margin-top:6px;background:var(--card)}
.ops-table{width:100%;border-collapse:collapse;table-layout:fixed;font-size:0.75rem}
.ops-table th,.ops-table td{padding:6px 10px;border-bottom:1px solid var(--line-soft);text-align:left;vertical-align:top;
  overflow-wrap:anywhere;word-break:break-word}
.ops-table th{background:var(--card2);color:var(--dim);font-weight:600;font-size:0.71rem}
.ops-table th:first-child{width:84px}
.ops-table th:nth-child(2){width:30%}
.ops-table tbody tr:last-child td{border-bottom:0}
.ops-table tr:hover td{background:var(--row-hover)}
.ops-table tr[data-focus-node]{cursor:pointer}
.ops-cell-acts{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.ops-name{color:var(--fg-strong);font-weight:500}
.ops-desc{color:var(--dim);font-size:0.6875rem;line-height:1.45;margin-top:2px;max-width:380px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ops-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums;white-space:normal}
.ops-red-card{border:1px solid var(--danger);background:var(--danger-bg);border-radius:var(--radius-md);padding:10px 12px;
  box-shadow:var(--shadow-card),var(--card-hairline)}
.ops-red-card h3{margin:0 0 6px;font-size:0.84rem;color:var(--danger-ink)}
.ops-red-card .kv{font-size:0.75rem;color:var(--fg);line-height:1.6;word-break:break-word}
.ops-red-card .kv b{color:var(--dim);font-weight:400;margin-right:4px}
.ops-attn{border-color:color-mix(in srgb,var(--warn) 65%,var(--line));background:color-mix(in srgb,var(--warn-bg) 75%,var(--card))}
.ops-attn h3{color:var(--warn-ink)}
.ops-attn-list{display:flex;flex-direction:column;gap:6px;margin-top:4px}
.ops-attn-row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:6px 10px;
  border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft)}
.ops-attn-info{display:flex;align-items:center;gap:8px;flex-wrap:wrap;flex:1 1 auto;min-width:0;font-size:0.75rem}
.ops-attn-title{border:0;background:transparent;padding:0;font:inherit;font-weight:600;color:var(--fg-strong);cursor:pointer;text-align:left}
.ops-attn-title:hover{color:var(--accent-ink);text-decoration:underline}
.ops-attn-acts{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.ops-foot{color:var(--dim);font-size:0.6875rem;line-height:1.7;margin-top:2px}
.ops-retired{margin-top:6px;border-top:1px dashed var(--line);padding-top:8px}
.ops-retired summary{cursor:pointer;font-size:0.78rem;color:var(--dim);outline:none;padding:2px 0}
.ops-retired summary:hover{color:var(--fg)}
.ops-retired[open] summary{color:var(--fg-strong)}
@media(max-width:760px){.ops-table th:nth-child(4),.ops-table td:nth-child(4){display:none}}
`;

export function ensureOpsCss() {
  if (typeof document === 'undefined') return;
  if (document.getElementById(OPS_STYLE_ID)) return;
  const s = document.createElement('style');
  s.id = OPS_STYLE_ID;
  s.textContent = OPS_CSS;
  document.head.appendChild(s);
}
