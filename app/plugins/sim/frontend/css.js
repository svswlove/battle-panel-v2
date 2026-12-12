// 模拟道场 · 全插件主题自适应精工样式表（零裸色、零自定义滚动条、严格遵循 T1-T8）

export const SIM_CSS = `
.sim-root{
  --sim-gap:12px;
  --sim-pad:14px 16px;
  display:flex;flex-direction:column;gap:var(--sim-gap);min-width:0;
  color:var(--fg);font-size:0.8rem;line-height:1.5;
}
.sim-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.sim-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}
.sim-up{color:var(--up-ink,var(--up))}
.sim-down{color:var(--down-ink,var(--down))}
.sim-warn{color:var(--warn-ink,var(--warn))}
.sim-danger{color:var(--danger-ink,var(--danger))}
.sim-accent{color:var(--accent-ink,var(--accent))}
.sim-flat,.sim-muted{color:var(--dim)}

/* 顶部指挥横幅 & 时光机激活提示 */
.sim-hero{
  display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;
  padding:13px 18px;border-radius:var(--radius-lg);
  background:linear-gradient(118deg,color-mix(in srgb,var(--accent) 15%,var(--card2)),var(--card) 68%);
  border:1px solid color-mix(in srgb,var(--accent) 28%,var(--line));
  box-shadow:var(--shadow-card),var(--card-hairline);
}
.sim-hero-l{display:flex;flex-direction:column;gap:4px;min-width:0}
.sim-hero-row{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.sim-hero-title{margin:0;font-size:1.12rem;font-weight:750;color:var(--fg-strong);letter-spacing:.01em}
.sim-hero-sub{font-size:0.73rem;color:var(--dim)}
.sim-hero-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-left:auto}

.sim-replay-banner{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  padding:9px 14px;border-radius:var(--radius-md);
  background:color-mix(in srgb,var(--warn) 14%,var(--card2));
  border:1px solid color-mix(in srgb,var(--warn) 50%,var(--line));
  color:var(--fg-strong);font-size:0.77rem;
}
.sim-replay-banner[hidden]{display:none}
.sim-replay-banner-l{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.sim-replay-pulse{
  width:8px;height:8px;border-radius:50%;background:var(--warn-solid,var(--warn));
  box-shadow:0 0 0 3px var(--warn-bg);flex:none;
}

/* 顶部分段工作区切换 */
.sim-tabs{
  position:sticky;top:-12px;z-index:12;
  display:flex;align-items:center;gap:6px;flex-wrap:wrap;
  padding:7px 10px;border-radius:var(--radius-md);
  background:var(--card);border:1px solid var(--line);
  box-shadow:var(--shadow-card),var(--card-hairline);
}
.sim-tab{
  display:inline-flex;align-items:center;gap:6px;
  padding:6px 13px;border-radius:var(--radius-pill);border:1px solid transparent;
  background:var(--card2);color:var(--dim);font:inherit;font-size:0.8rem;font-weight:500;
  cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.sim-tab:hover{color:var(--fg-strong);background:var(--card3)}
.sim-tab:active{transform:scale(.97)}
.sim-tab.on,.sim-tab.active{background:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:650}
.sim-tab-badge{
  font-size:0.65rem;padding:0 6px;border-radius:var(--radius-pill);
  background:color-mix(in srgb,currentColor 12%,transparent);color:currentColor;font-family:var(--font-mono);
}
.sim-tab.on .sim-tab-badge,.sim-tab.active .sim-tab-badge{
  color:currentColor;background:color-mix(in srgb,currentColor 18%,transparent);
}
.sim-tab-kbd{
  font-size:0.63rem;padding:1px 5px;border-radius:var(--radius-sm);
  color:currentColor;opacity:.78;background:color-mix(in srgb,currentColor 9%,transparent);
  font-family:var(--font-mono);
}
.sim-tab.on .sim-tab-kbd,.sim-tab.active .sim-tab-kbd{
  color:currentColor;opacity:.92;background:color-mix(in srgb,currentColor 16%,transparent);font-weight:600;
}
.sim-pane{display:none;min-width:0}
.sim-pane.on{display:flex;flex-direction:column;gap:var(--sim-gap);animation:simFadeIn var(--fx-base) var(--ease-out)}
@keyframes simFadeIn{from{opacity:.6;transform:translateY(4px)}to{opacity:1;transform:none}}

/* 通用按钮、徽章、输入控件与聚焦/按压反馈 */
.sim-btn{
  display:inline-flex;align-items:center;justify-content:center;gap:5px;
  border:1px solid var(--line);background:var(--card2);color:var(--fg);
  border-radius:var(--radius-sm);padding:5px 11px;font:inherit;font-size:0.76rem;font-weight:550;
  cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.sim-btn:hover:not(:disabled){border-color:var(--accent);color:var(--accent-ink,var(--accent));background:var(--accent-bg)}
.sim-btn:active:not(:disabled){transform:scale(.96)}
.sim-btn:disabled{opacity:.42;cursor:not-allowed}
.sim-btn.primary{background:var(--accent-solid,var(--accent));border-color:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:650}
.sim-btn.primary:hover:not(:disabled){filter:brightness(1.06);background:var(--accent-solid,var(--accent));color:var(--accent-on)}
.sim-btn.buy{background:var(--up-solid,var(--up));border-color:var(--up-solid,var(--up));color:var(--up-on);font-weight:650}
.sim-btn.buy:hover:not(:disabled){filter:brightness(1.06);background:var(--up-solid,var(--up));color:var(--up-on)}
.sim-btn.sell{background:var(--down-solid,var(--down));border-color:var(--down-solid,var(--down));color:var(--down-on);font-weight:650}
.sim-btn.sell:hover:not(:disabled){filter:brightness(1.06);background:var(--down-solid,var(--down));color:var(--down-on)}
.sim-btn.warn{background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn) 50%,var(--line));color:var(--warn-ink,var(--warn))}
.sim-btn.danger{background:var(--danger-bg);border-color:color-mix(in srgb,var(--danger) 50%,var(--line));color:var(--danger-ink,var(--danger))}
.sim-btn.mini{padding:3px 8px;font-size:0.7rem}
.sim-btn.pill{border-radius:var(--radius-pill)}

.sim-btn:focus-visible,.sim-tab:focus-visible,.sim-chip:focus-visible,.sim-inp:focus-visible,.sim-sel:focus-visible,.sim-stk-link:focus-visible{
  outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring);
}
.sim-inp,.sim-sel,.sim-textarea{
  background:var(--card2);border:1px solid var(--line);border-radius:var(--radius-sm);
  color:var(--fg-strong);font:inherit;font-size:0.78rem;padding:5px 9px;min-width:0;
  transition:border-color var(--fx-fast) var(--ease-standard);
}
.sim-inp:focus,.sim-sel:focus,.sim-textarea:focus{border-color:var(--accent);outline:none}
.sim-textarea{width:100%;resize:vertical;line-height:1.5}

.sim-pill{
  display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:var(--radius-pill);
  font-size:0.69rem;font-weight:600;border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);white-space:nowrap;
}
.sim-pill.up{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up) 38%,transparent)}
.sim-pill.down{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down) 38%,transparent)}
.sim-pill.warn{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn) 42%,transparent)}
.sim-pill.danger{background:var(--danger-bg);color:var(--danger-ink,var(--danger));border-color:color-mix(in srgb,var(--danger) 42%,transparent)}
.sim-pill.accent{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent) 40%,transparent)}

.sim-chip{
  display:inline-flex;align-items:center;gap:4px;padding:4px 9px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card2);color:var(--dim);font:inherit;font-size:0.72rem;cursor:pointer;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.sim-chip:hover{color:var(--fg-strong);border-color:var(--accent)}
.sim-chip:active{transform:scale(.96)}
.sim-chip.on{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:var(--accent);font-weight:650}
.sim-chip.on-bad{background:var(--danger-bg);color:var(--danger-ink,var(--danger));border-color:var(--danger);font-weight:650}
.sim-chip.on-warn{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:var(--warn);font-weight:650}

.sim-stk-link{
  border:0;background:transparent;padding:0 2px;font:inherit;font-weight:650;
  color:var(--fg-strong);cursor:pointer;text-align:left;border-radius:4px;
  transition:color var(--fx-fast) var(--ease-standard);
}
.sim-stk-link:hover{color:var(--accent-ink,var(--accent));text-decoration:underline}

/* 卡片、KPI、工具栏与表格 */
.sim-card{
  background:var(--card);border:1px solid var(--line);border-radius:var(--radius-lg);
  box-shadow:var(--shadow-card),var(--card-hairline);padding:var(--sim-pad);min-width:0;
}
.sim-card-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px}
.sim-card-hd h3{margin:0;font-size:0.9rem;font-weight:700;color:var(--fg-strong);display:flex;align-items:center;gap:6px}
.sim-toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:9px 12px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line)}
.sim-uid-sel{min-width:140px}
.sim-kpi-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px}
.sim-kpi-grid.cols-6{grid-template-columns:repeat(6,minmax(0,1fr))}
.sim-kpi{
  display:flex;flex-direction:column;gap:4px;padding:11px 13px;border-radius:var(--radius-md);
  background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-card),var(--card-hairline);min-width:0;
}
.sim-kpi-lbl{font-size:0.7rem;color:var(--dim);display:flex;align-items:center;justify-content:space-between;gap:4px}
.sim-kpi-val{font-size:1.28rem;font-weight:800;line-height:1.15;font-family:var(--font-mono);color:var(--fg-strong);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sim-kpi-sub{font-size:0.69rem;color:var(--dim);font-family:var(--font-mono)}
.sim-bar-track{height:6px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);overflow:hidden}
.sim-bar-fill{height:100%;border-radius:var(--radius-pill);background:var(--accent);transition:width var(--fx-base) var(--ease-out)}
.sim-bar-fill.is-over{background:var(--danger-solid,var(--danger))}
.sim-bar-fill.is-ok{background:var(--down-solid,var(--down))}
.sim-bar-fill.is-up{background:var(--up-solid,var(--up))}

.sim-grid-2{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(300px,1fr);gap:12px;align-items:start}
.sim-grid-eq{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:start}

.sim-tbl-wrap{overflow:auto;max-height:360px;border:1px solid var(--line);border-radius:var(--radius-md);background:var(--card)}
.sim-tbl{border-collapse:separate;border-spacing:0;width:100%;font-size:0.74rem;white-space:nowrap}
.sim-tbl th{position:sticky;top:0;z-index:2;background:var(--card2);color:var(--dim);font-weight:600;text-align:left;padding:7px 9px;border-bottom:1px solid var(--line);font-size:0.7rem}
.sim-tbl td{padding:7px 9px;border-bottom:1px solid var(--line-soft);vertical-align:middle}
.sim-tbl tr:hover td{background:var(--row-hover)}
.sim-tbl th.n,.sim-tbl td.n{text-align:right;font-family:var(--font-mono)}
.sim-tbl th.c,.sim-tbl td.c{text-align:center}

/* 快捷下单条与通用空/加载态 */
.sim-quick-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:9px 11px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line)}
.sim-loading{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:9px;min-height:220px;color:var(--dim)}
.sim-spin{width:22px;height:22px;border-radius:50%;border:2px solid color-mix(in srgb,var(--accent) 26%,transparent);border-top-color:var(--accent);animation:simSpin 760ms linear infinite}
@keyframes simSpin{to{transform:rotate(360deg)}}
.sim-empty-inline{padding:18px 12px;text-align:center;color:var(--dim);font-size:0.76rem}

/* 模式二：道场选场大厅、主图作战台、多票卡位、揭晓时刻 */
.sim-scen-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:11px}
.sim-scen-card{
  display:flex;flex-direction:column;gap:8px;padding:14px 15px;border-radius:var(--radius-lg);
  background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-card),var(--card-hairline);
  transition:border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.sim-scen-card:hover{border-color:var(--accent);transform:translateY(-2px)}
.sim-scen-card.featured{background:linear-gradient(135deg,color-mix(in srgb,var(--p-purple-300) 14%,var(--card2)),var(--card));border-color:color-mix(in srgb,var(--p-purple-300) 42%,var(--line))}
.sim-scen-top{display:flex;align-items:center;justify-content:space-between;gap:6px}
.sim-scen-title{font-size:0.92rem;font-weight:750;color:var(--fg-strong)}
.sim-scen-desc{font-size:0.73rem;color:var(--dim);line-height:1.5;flex:1}

.sim-dojo-arena{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(290px,1fr);gap:12px;align-items:start}
.sim-dojo-top{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  padding:9px 14px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);
}
.sim-chart-box{position:relative;width:100%;height:420px;border-radius:var(--radius-md);overflow:hidden;background:var(--card);border:1px solid var(--line)}
.sim-chart-lwc{width:100%;height:100%}
.sim-chart-toolbar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px;font-size:0.72rem}
.sim-intra-wrap{margin-top:8px;padding:8px 10px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line)}
.sim-intra-canvas{display:block;width:100%;height:88px}
.sim-transport{
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  padding:9px 12px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);margin-top:8px;
}
.sim-hud-box{display:flex;flex-direction:column;gap:10px}
.sim-hud-panel{padding:11px 13px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);display:flex;flex-direction:column;gap:8px}
.sim-hud-panel h4{margin:0;font-size:0.8rem;color:var(--fg-strong);display:flex;align-items:center;justify-content:space-between}

.sim-seat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:11px}
.sim-seat-card{
  display:flex;flex-direction:column;gap:8px;padding:12px 13px;border-radius:var(--radius-md);
  background:var(--card);border:1px solid var(--line);transition:border-color var(--fx-fast) var(--ease-standard);
}
.sim-seat-card.picked{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 8%,var(--card))}
.sim-seat-card.winner{border-color:var(--up);background:color-mix(in srgb,var(--up) 8%,var(--card))}

.sim-reveal-hero{
  display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;
  padding:16px 18px;border-radius:var(--radius-lg);
  background:linear-gradient(120deg,color-mix(in srgb,var(--up) 12%,var(--card2)),color-mix(in srgb,var(--accent) 10%,var(--card)));
  border:1px solid color-mix(in srgb,var(--accent) 36%,var(--line));
}
.sim-grade-badge{
  width:58px;height:58px;border-radius:var(--radius-md);display:flex;align-items:center;justify-content:center;
  font-size:2rem;font-weight:900;font-family:var(--font-mono);flex:none;
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));border:2px solid var(--accent);
}
.sim-grade-badge.grade-S,.sim-grade-badge.grade-A{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:var(--up)}
.sim-grade-badge.grade-B{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:var(--warn)}
.sim-grade-badge.grade-C,.sim-grade-badge.grade-D{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:var(--down)}
.sim-bench-bars{display:flex;flex-direction:column;gap:7px}
.sim-bench-row{display:grid;grid-template-columns:110px minmax(0,1fr) 74px;gap:8px;align-items:center;font-size:0.75rem}

/* 模式三：时光机窗口标尺、四幕剧进度、破壁双栏 */
.sim-win-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.sim-win-card{padding:11px 13px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);display:flex;flex-direction:column;gap:4px}
.sim-acts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.sim-act-step{
  display:flex;align-items:center;gap:7px;padding:8px 11px;border-radius:var(--radius-md);
  background:var(--card2);border:1px solid var(--line);font-size:0.75rem;color:var(--dim);
}
.sim-act-step.active{background:var(--accent-bg);border-color:var(--accent);color:var(--fg-strong);font-weight:650}
.sim-act-step.done{background:var(--down-bg);border-color:color-mix(in srgb,var(--down) 40%,var(--line));color:var(--down-ink,var(--down))}
.sim-event-feed{display:flex;flex-direction:column;gap:6px;max-height:220px;overflow:auto}
.sim-event-item{padding:7px 10px;border-radius:var(--radius-sm);background:var(--card2);border-left:3px solid var(--warn);font-size:0.74rem}
.sim-md{font-size:0.78rem;line-height:1.68;color:var(--fg);max-height:420px;overflow:auto;padding-right:4px}
.sim-md h2,.sim-md h3,.sim-md h4{margin:10px 0 5px;color:var(--fg-strong)}
.sim-md blockquote{margin:6px 0;padding:6px 10px;border-left:3px solid var(--accent);background:var(--card2);border-radius:0 var(--radius-sm) var(--radius-sm) 0}
.sim-md code{font-family:var(--font-mono);font-size:0.73rem;padding:1px 5px;border-radius:4px;background:var(--card2)}

/* 归因中心：SVG 折线、Zella MAE/MFE 效率标尺、热力表 */
.sim-spark{display:block;width:100%;height:58px}
.sim-spark-base{stroke:var(--line);stroke-width:1;stroke-dasharray:3 3}
.sim-spark-line{fill:none;stroke:var(--accent);stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.sim-spark-area{fill:color-mix(in srgb,var(--accent) 16%,transparent)}
.sim-spark.is-up .sim-spark-line{stroke:var(--up)}
.sim-spark.is-up .sim-spark-area{fill:color-mix(in srgb,var(--up) 16%,transparent)}
.sim-spark.is-down .sim-spark-line{stroke:var(--down)}
.sim-spark.is-down .sim-spark-area{fill:color-mix(in srgb,var(--down) 16%,transparent)}
.sim-spark.is-warn .sim-spark-line{stroke:var(--warn-solid,var(--warn))}
.sim-spark.is-warn .sim-spark-area{fill:color-mix(in srgb,var(--warn) 16%,transparent)}

.sim-zella{position:relative;height:18px;min-width:140px;display:flex;align-items:center}
.sim-zella-rail{position:relative;width:100%;height:6px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft)}
.sim-zella-neg{position:absolute;top:0;bottom:0;background:color-mix(in srgb,var(--down) 48%,transparent);border-radius:var(--radius-pill) 0 0 var(--radius-pill)}
.sim-zella-pos{position:absolute;top:0;bottom:0;background:color-mix(in srgb,var(--up) 48%,transparent);border-radius:0 var(--radius-pill) var(--radius-pill) 0}
.sim-zella-zero{position:absolute;top:-3px;bottom:-3px;width:1.5px;background:var(--dim)}
.sim-zella-dot{position:absolute;top:50%;width:9px;height:9px;border-radius:50%;transform:translate(-50%,-50%);background:var(--fg-strong);border:2px solid var(--card)}

.sim-heat-cell{padding:6px 8px;border-radius:var(--radius-sm);text-align:center;font-family:var(--font-mono);font-size:0.72rem;border:1px solid var(--line-soft)}
.sim-heat-cell.pos{background:color-mix(in srgb,var(--up) 18%,var(--card2));color:var(--up-ink,var(--up))}
.sim-heat-cell.neg{background:color-mix(in srgb,var(--down) 18%,var(--card2));color:var(--down-ink,var(--down))}

/* 统一极速下单票 & 3 秒违纪冷静期弹窗 */
.sim-modal-scrim{
  position:fixed;inset:0;z-index:var(--z-drawer);display:flex;align-items:center;justify-content:center;padding:16px;
  background:color-mix(in srgb,var(--bg) 70%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);
  animation:simFadeIn var(--fx-fast) var(--ease-out);
}
.sim-modal-scrim[hidden]{display:none}
.sim-modal{
  width:min(540px,100%);max-height:92vh;overflow:auto;display:flex;flex-direction:column;gap:12px;
  padding:16px 18px;border-radius:var(--radius-lg);background:var(--card);
  border:1px solid var(--line);box-shadow:var(--shadow-pop),var(--card-hairline);
}
.sim-modal.is-cooldown{border-color:var(--danger);box-shadow:var(--shadow-pop)}
.sim-modal-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-bottom:8px;border-bottom:1px solid var(--line-soft)}
.sim-modal-hd h3{margin:0;font-size:0.96rem;color:var(--fg-strong)}
.sim-side-seg{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.sim-field-grid{display:grid;grid-template-columns:1fr 1fr;gap:9px}
.sim-field{display:flex;flex-direction:column;gap:4px;font-size:0.73rem}
.sim-field label{color:var(--dim);display:flex;align-items:center;justify-content:space-between}
.sim-chips-wrap{display:flex;flex-wrap:wrap;gap:6px}
.sim-cool-ring-wrap{display:flex;align-items:center;gap:14px;padding:12px;border-radius:var(--radius-md);background:var(--danger-bg);border:1px solid color-mix(in srgb,var(--danger) 45%,var(--line))}
.sim-cool-ring{width:60px;height:60px;flex:none;position:relative;display:flex;align-items:center;justify-content:center}
.sim-cool-ring svg{width:60px;height:60px;transform:rotate(-90deg)}
.sim-cool-ring circle.bg{fill:none;stroke:color-mix(in srgb,var(--danger) 24%,transparent);stroke-width:5}
.sim-cool-ring circle.fg{fill:none;stroke:var(--danger-solid,var(--danger));stroke-width:5;stroke-linecap:round;transition:stroke-dashoffset var(--fx-base) var(--ease-standard)}
.sim-cool-sec{position:absolute;font-family:var(--font-mono);font-size:1.15rem;font-weight:800;color:var(--danger-ink,var(--danger))}
.sim-viol-list{display:flex;flex-direction:column;gap:6px;margin:0;padding:0;list-style:none}
.sim-viol-item{padding:7px 10px;border-radius:var(--radius-sm);background:var(--card2);border-left:3px solid var(--danger);font-size:0.75rem}

@media (max-width:1120px){
  .sim-kpi-grid,.sim-kpi-grid.cols-6{grid-template-columns:repeat(3,minmax(0,1fr))}
  .sim-grid-2,.sim-dojo-arena,.sim-grid-eq{grid-template-columns:1fr}
  .sim-win-grid,.sim-acts{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (max-width:680px){
  .sim-kpi-grid,.sim-kpi-grid.cols-6,.sim-field-grid,.sim-win-grid,.sim-acts{grid-template-columns:1fr}
}
html[data-userfx="off"] .sim-pane.on,html[data-userfx="off"] .sim-modal-scrim{animation:none}
html[data-userfx="off"] .sim-btn,html[data-userfx="off"] .sim-tab,html[data-userfx="off"] .sim-chip,html[data-userfx="off"] .sim-scen-card,html[data-userfx="off"] .sim-bar-fill{transition:none}
@media (prefers-reduced-motion: reduce){
  .sim-pane.on,.sim-modal-scrim{animation:none}
  .sim-spin{animation:none;opacity:.75}
  .sim-btn,.sim-tab,.sim-chip,.sim-scen-card,.sim-bar-fill{transition:none}
}
`;
