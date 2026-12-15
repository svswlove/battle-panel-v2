// 模拟道场 · V2 主题自适应样式表（零裸色、零自定义滚动条、严格遵循 T1-T8）

export const STYLE_ID = 'sim-dojo-css';

export const SIM_CSS = `
.sim-root{
  --sim-gap:10px;
  --sim-pad:12px 14px;
  display:flex;flex-direction:column;gap:var(--sim-gap);min-width:0;
  color:var(--fg);font-size:0.8rem;line-height:1.45;
}
html[data-theme-base="light"] .sim-root,html[data-theme-base="light"] .sim-dash-strip,html[data-theme-base="light"] .sim-modal-scrim,html[data-theme-base="light"] .sim-dc{color-scheme:light}
html[data-theme-base="dark"] .sim-root,html[data-theme-base="dark"] .sim-dash-strip,html[data-theme-base="dark"] .sim-modal-scrim,html[data-theme-base="dark"] .sim-dc{color-scheme:dark}
.sim-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.sim-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}
.sim-up{color:var(--up-ink,var(--up))}
.sim-down{color:var(--down-ink,var(--down))}
.sim-warn{color:var(--warn-ink,var(--warn))}
.sim-danger{color:var(--danger-ink,var(--danger))}
.sim-accent{color:var(--accent-ink,var(--accent))}
.sim-flat,.sim-muted{color:var(--dim)}

/* 顶部紧凑指挥条 & 4-Tab 导航 */
.sim-topbar{
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  padding:5px 10px;border-radius:var(--radius-md);
  background:linear-gradient(112deg,color-mix(in srgb,var(--accent) 12%,var(--card2)),var(--card) 68%);
  border:1px solid color-mix(in srgb,var(--accent) 24%,var(--line));
  box-shadow:var(--shadow-card),var(--card-hairline);
}
.sim-topbar-l{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.sim-topbar-title{margin:0;font-size:0.88rem;font-weight:750;color:var(--fg-strong);letter-spacing:.01em;white-space:nowrap}
.sim-topbar-r{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-left:auto}
.sim-tabs{display:inline-flex;align-items:center;gap:4px;flex-wrap:wrap}
.sim-root button.sim-tab,.sim-tab{
  display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card);color:var(--fg);font:inherit;font-size:0.76rem;font-weight:550;
  cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.sim-root button.sim-tab:hover,.sim-tab:hover{color:var(--fg-strong);border-color:color-mix(in srgb,var(--accent) 46%,var(--line));background:var(--card2)}
.sim-root button.sim-tab:active,.sim-tab:active{transform:scale(.97)}
.sim-root button.sim-tab.on,.sim-tab.on{background:var(--accent-solid,var(--accent));border-color:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:650}
.sim-tab-badge{font-size:0.64rem;padding:0 5px;border-radius:var(--radius-pill);background:color-mix(in srgb,currentColor 14%,transparent);color:currentColor;font-family:var(--font-mono)}

.sim-replay-banner{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  padding:7px 12px;border-radius:var(--radius-md);
  background:color-mix(in srgb,var(--warn) 14%,var(--card2));
  border:1px solid color-mix(in srgb,var(--warn) 48%,var(--line));
  color:var(--fg-strong);font-size:0.75rem;
}
.sim-replay-banner[hidden]{display:none}
.sim-replay-banner-l{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.sim-replay-pulse{width:8px;height:8px;border-radius:50%;background:var(--warn-solid,var(--warn));box-shadow:0 0 0 3px var(--warn-bg);flex:none}

.sim-pane{display:none;min-width:0}
.sim-pane.on{display:flex;flex-direction:column;gap:var(--sim-gap);animation:simFadeIn var(--fx-base) var(--ease-out)}
@keyframes simFadeIn{from{opacity:.65;transform:translateY(3px)}to{opacity:1;transform:none}}

/* 通用按钮、徽章、输入控件与聚焦/按压反馈（高特异性压过 .klv2 基础 button 重置） */
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn,.sim-btn{
  display:inline-flex;align-items:center;justify-content:center;gap:4px;
  border:1px solid var(--line);background:var(--card);color:var(--fg);
  border-radius:var(--radius-sm);padding:5px 10px;font:inherit;font-size:0.75rem;font-weight:550;
  cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn:hover:not(:disabled),.sim-btn:hover:not(:disabled){border-color:var(--accent);color:var(--accent-ink,var(--accent));background:var(--accent-bg)}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn:active:not(:disabled),.sim-btn:active:not(:disabled){transform:scale(.96)}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn:disabled,.sim-btn:disabled{opacity:.42;cursor:not-allowed}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.primary,.sim-btn.primary{background:var(--accent-solid,var(--accent));border-color:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:650}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.primary:hover:not(:disabled),.sim-btn.primary:hover:not(:disabled){filter:brightness(1.06);background:var(--accent-solid,var(--accent));color:var(--accent-on)}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.buy,.sim-btn.buy{background:var(--up-solid,var(--up));border-color:var(--up-solid,var(--up));color:var(--up-on);font-weight:650}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.buy:hover:not(:disabled),.sim-btn.buy:hover:not(:disabled){filter:brightness(1.06);background:var(--up-solid,var(--up));color:var(--up-on)}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.sell,.sim-btn.sell{background:var(--down-solid,var(--down));border-color:var(--down-solid,var(--down));color:var(--down-on);font-weight:650}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.sell:hover:not(:disabled),.sim-btn.sell:hover:not(:disabled){filter:brightness(1.06);background:var(--down-solid,var(--down));color:var(--down-on)}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.warn,.sim-btn.warn{background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn) 50%,var(--line));color:var(--warn-ink,var(--warn))}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.danger,.sim-btn.danger{background:var(--danger-bg);border-color:color-mix(in srgb,var(--danger) 50%,var(--line));color:var(--danger-ink,var(--danger))}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.on,.sim-btn.on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink,var(--accent));font-weight:650}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.mini,.sim-btn.mini{padding:3px 7px;font-size:0.7rem}
:is(.sim-root,.sim-dc,.sim-dash-strip,.sim-modal) button.sim-btn.pill,.sim-btn.pill{border-radius:var(--radius-pill)}

.sim-btn:focus-visible,.sim-tab:focus-visible,.sim-chip:focus-visible,.sim-inp:focus-visible,.sim-sel:focus-visible,.sim-stk-link:focus-visible,.sim-dc-dd-row:focus-visible{
  outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring);
}
.sim-inp,.sim-sel,.sim-textarea{
  background:var(--card);border:1px solid var(--line);border-radius:var(--radius-sm);
  color:var(--fg-strong);font:inherit;font-size:0.76rem;padding:4px 8px;min-width:0;
  transition:border-color var(--fx-fast) var(--ease-standard);
}
.sim-inp:focus,.sim-sel:focus,.sim-textarea:focus{border-color:var(--accent);outline:none}
.sim-chk{display:inline-flex;align-items:center;gap:5px;font-size:0.73rem;color:var(--fg);cursor:pointer;user-select:none}
.sim-chk input{accent-color:var(--accent);cursor:pointer}

.sim-pill{
  display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border-radius:var(--radius-pill);
  font-size:0.68rem;font-weight:600;border:1px solid var(--line);background:var(--card2);color:var(--fg);white-space:nowrap;
}
.sim-pill.up{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up) 38%,transparent)}
.sim-pill.down{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down) 38%,transparent)}
.sim-pill.warn{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn) 42%,transparent)}
.sim-pill.danger{background:var(--danger-bg);color:var(--danger-ink,var(--danger));border-color:color-mix(in srgb,var(--danger) 42%,transparent)}
.sim-pill.accent{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent) 40%,transparent)}

:is(.sim-root,.sim-dc,.sim-modal) button.sim-chip,.sim-chip{
  display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border-radius:var(--radius-pill);
  border:1px solid var(--line);background:var(--card);color:var(--fg);font:inherit;font-size:0.71rem;cursor:pointer;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
:is(.sim-root,.sim-dc,.sim-modal) button.sim-chip:hover,.sim-chip:hover{color:var(--fg-strong);border-color:var(--accent);background:var(--card2)}
:is(.sim-root,.sim-dc,.sim-modal) button.sim-chip:active,.sim-chip:active{transform:scale(.96)}
:is(.sim-root,.sim-dc,.sim-modal) button.sim-chip.on,.sim-chip.on{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:var(--accent);font-weight:650}
:is(.sim-root,.sim-dc,.sim-modal) button.sim-chip.on-bad,.sim-chip.on-bad{background:var(--danger-bg);color:var(--danger-ink,var(--danger));border-color:var(--danger);font-weight:650}
:is(.sim-root,.sim-dc,.sim-modal) button.sim-chip.on-warn,.sim-chip.on-warn{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:var(--warn);font-weight:650}

:is(.sim-root,.sim-dc,.sim-modal) button.sim-stk-link,.sim-stk-link{border:0;background:transparent;padding:0 2px;font:inherit;font-weight:650;color:var(--fg-strong);cursor:pointer;text-align:left;border-radius:4px;transition:color var(--fx-fast) var(--ease-standard)}
:is(.sim-root,.sim-dc,.sim-modal) button.sim-stk-link:hover,.sim-stk-link:hover{color:var(--accent-ink,var(--accent));text-decoration:underline}

/* 卡片、KPI、工具栏与表格 */
.sim-card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius-lg);box-shadow:var(--shadow-card),var(--card-hairline);padding:var(--sim-pad);min-width:0}
.sim-card-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:9px}
.sim-card-hd h3{margin:0;font-size:0.88rem;font-weight:700;color:var(--fg-strong);display:flex;align-items:center;gap:6px}
.sim-toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 11px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line)}
.sim-kpi-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px}
.sim-kpi-grid.cols-6{grid-template-columns:repeat(6,minmax(0,1fr))}
.sim-kpi{display:flex;flex-direction:column;gap:4px;padding:10px 12px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-card),var(--card-hairline);min-width:0}
.sim-kpi-lbl{font-size:0.69rem;color:var(--dim);display:flex;align-items:center;justify-content:space-between;gap:4px}
.sim-kpi-val{font-size:1.22rem;font-weight:800;line-height:1.15;font-family:var(--font-mono);color:var(--fg-strong);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sim-kpi-sub{font-size:0.68rem;color:var(--dim);font-family:var(--font-mono)}
.sim-bar-track{height:6px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);overflow:hidden}
.sim-bar-fill{height:100%;border-radius:var(--radius-pill);background:var(--accent);transition:width var(--fx-base) var(--ease-out)}
.sim-bar-fill.is-over{background:var(--danger-solid,var(--danger))}
.sim-bar-fill.is-ok{background:var(--down-solid,var(--down))}
.sim-bar-fill.is-up{background:var(--up-solid,var(--up))}
.sim-grid-2{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(300px,1fr);gap:11px;align-items:start}
.sim-grid-eq{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:11px;align-items:start}
.sim-tbl-wrap{overflow:auto;max-height:360px;border:1px solid var(--line);border-radius:var(--radius-md);background:var(--card)}
.sim-tbl{border-collapse:separate;border-spacing:0;width:100%;font-size:0.73rem;white-space:nowrap}
.sim-tbl th{position:sticky;top:0;z-index:2;background:var(--card2);color:var(--dim);font-weight:600;text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);font-size:0.69rem}
.sim-tbl td{padding:6px 8px;border-bottom:1px solid var(--line-soft);vertical-align:middle}
.sim-tbl tr:hover td{background:var(--row-hover)}
.sim-tbl th.n,.sim-tbl td.n{text-align:right;font-family:var(--font-mono)}
.sim-tbl th.c,.sim-tbl td.c{text-align:center}
.sim-quick-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:8px 10px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line)}
.sim-loading{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:9px;min-height:220px;color:var(--dim)}
.sim-loading[hidden]{display:none}
.sim-spin{width:22px;height:22px;border-radius:50%;border:2px solid color-mix(in srgb,var(--accent) 26%,transparent);border-top-color:var(--accent);animation:simSpin 760ms linear infinite}
.sim-spin.is-sm{width:14px;height:14px;border-width:2px;flex:none}
.sim-spin[hidden]{display:none}
@keyframes simSpin{to{transform:rotate(360deg)}}
.sim-rw-status{display:flex;flex-direction:column;gap:6px;padding:8px 11px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line)}
.sim-rw-status.is-loading{border-color:color-mix(in srgb,var(--warn) 55%,var(--line))}
.sim-rw-status-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:0.74rem}
.sim-rw-status-l{display:inline-flex;align-items:center;gap:6px;font-weight:700;color:var(--fg-strong)}
.sim-rw-status-r{font-family:var(--font-mono);font-size:0.71rem;color:var(--dim)}
.sim-rw-prog-track{width:100%;height:6px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);overflow:hidden}
.sim-rw-prog-fill{height:100%;width:0;border-radius:var(--radius-pill);background:linear-gradient(90deg,var(--accent-solid,var(--accent)),var(--up-solid,var(--up)));transition:width var(--fx-fast) var(--ease-standard)}
.sim-empty-inline{padding:16px 12px;text-align:center;color:var(--dim);font-size:0.75rem}

/* 模式二：嵌入式原生 K线 v2 训练道场 + 右侧极简零滚动控制台 */
.sim-dojo-shell{display:flex;flex-direction:column;gap:0;min-width:0}
.sim-dojo-kline-wrap{
  position:relative;width:100%;height:calc(100vh - var(--sim-hud-h,0px) - 116px);min-height:540px;
  border-radius:var(--radius-md);overflow:hidden;background:var(--bg);
}
.sim-dc{display:flex;flex-direction:column;gap:6px;padding:7px;font-size:0.73rem;color:var(--fg);min-height:100%}
.sim-dc-sec{display:flex;flex-direction:column;gap:5px;padding:6px 8px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line)}
.sim-dc-top{display:flex;align-items:center;justify-content:space-between;gap:5px;flex-wrap:nowrap;min-width:0}
.sim-dc-top-l{display:flex;align-items:center;gap:5px;min-width:0;overflow:hidden}
.sim-dc-top-r{display:flex;align-items:center;gap:4px;flex:none}
.sim-dc-picker{display:flex;flex-direction:column;gap:5px;padding-top:6px;border-top:1px dashed var(--line)}
.sim-dc-picker[hidden]{display:none}
.sim-dc-hd{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:0.71rem;font-weight:700;color:var(--fg-strong)}
.sim-dc-row{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.sim-dc-grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px}
.sim-dc-grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}
.sim-dc-seg2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px}
.sim-dc-search{position:relative;flex:1;min-width:0}
.sim-dc-search .sim-inp{width:100%}
.sim-dc-dd{
  position:absolute;left:0;right:0;top:calc(100% + 3px);z-index:60;max-height:210px;overflow:auto;
  border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop);padding:3px;
}
.sim-dc-dd[hidden]{display:none}
.sim-dc button.sim-dc-dd-row,.sim-dc-dd-row{
  width:100%;display:flex;align-items:center;justify-content:space-between;gap:6px;padding:5px 7px;border:0;
  border-radius:var(--radius-sm);background:transparent;color:var(--fg);font:inherit;font-size:0.72rem;cursor:pointer;text-align:left;
  transition:background var(--fx-fast) var(--ease-standard);
}
.sim-dc button.sim-dc-dd-row:hover,.sim-dc-dd-row:hover{background:var(--accent-bg);color:var(--fg-strong)}
.sim-dc-tbox{
  padding:5px 7px;border-radius:var(--radius-sm);
  background:color-mix(in srgb,var(--warn) 12%,var(--card2));border:1px solid color-mix(in srgb,var(--warn) 44%,var(--line));
  display:flex;flex-direction:column;gap:3px;font-size:0.69rem;
}
.sim-dc-tbox[hidden]{display:none}
.sim-dc-kpi{display:grid;grid-template-columns:1fr 1fr;gap:4px 6px;padding:6px 7px;border-radius:var(--radius-sm);background:var(--card2);font-size:0.7rem;line-height:1.35}
.sim-dc-kpi-lbl{font-size:0.65rem;color:var(--dim)}
.sim-dc-posbar{display:flex;flex-direction:column;gap:4px;padding:4px 6px;border-radius:var(--radius-sm);background:var(--card2)}
.sim-dc-posbar-nums{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:0.67rem;color:var(--dim)}
.sim-dc-posbar-nums b{color:var(--fg-strong);font-weight:700}
.sim-dc-posbar-track{display:flex;width:100%;height:7px;border-radius:var(--radius-pill);overflow:hidden;background:var(--line-soft)}
.sim-dc-posbar-seg{height:100%;min-width:0;transition:width var(--fx-fast) var(--ease-standard)}
.sim-dc-posbar-seg.is-sellable{background:var(--up)}
.sim-dc-posbar-seg.is-frozen{background:var(--warn-solid,var(--warn))}
.sim-dc-posbar-seg.is-avail{background:color-mix(in srgb,var(--down) 36%,var(--card))}
.sim-dc-trades-sec{flex:1;min-height:110px;display:flex;flex-direction:column}
.sim-dc-trades-list{display:flex;flex-direction:column;gap:3px;flex:1;min-height:0;max-height:240px;overflow:auto}
.sim-dc-trades-empty{padding:14px 6px;text-align:center;color:var(--dim);font-size:0.7rem}
.sim-dc-tr-row{display:flex;align-items:center;gap:5px;padding:3px 5px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.67rem;line-height:1.3}
.sim-dc-tr-side{flex:none;padding:0 4px;border-radius:3px;font-weight:700;font-size:0.64rem}
.sim-dc-tr-side.is-buy{background:var(--up-bg);color:var(--up-ink,var(--up))}
.sim-dc-tr-side.is-sell{background:var(--down-bg);color:var(--down-ink,var(--down))}
.sim-dc-tr-mid{min-width:0;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--fg)}
.sim-dc-tr-tm{color:var(--dim);font-size:0.63rem}
.sim-dc-tr-pnl{flex:none;text-align:right;font-weight:650;white-space:nowrap}
.sim-dc-conds{display:flex;flex-direction:column;gap:3px}
.sim-dc-cond{display:flex;align-items:center;justify-content:space-between;gap:5px;padding:3px 6px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.69rem}
.sim-dc-hint{font-size:0.66rem;color:var(--dim);line-height:1.35}
.sim-dc-det{border:1px solid var(--line-soft);border-radius:var(--radius-sm);background:var(--card2);padding:4px 7px}
.sim-dc-det summary{cursor:pointer;font-size:0.7rem;font-weight:600;color:var(--dim);user-select:none}
.sim-dc-det[open] summary{color:var(--fg-strong);margin-bottom:5px}
.sim-dc-rev{
  display:flex;flex-direction:column;gap:6px;padding:8px;border-radius:var(--radius-md);
  background:linear-gradient(135deg,color-mix(in srgb,var(--up) 10%,var(--card2)),color-mix(in srgb,var(--accent) 8%,var(--card)));
  border:1px solid color-mix(in srgb,var(--accent) 42%,var(--line));
}
.sim-dc-turbo{padding:1px 6px;border-radius:var(--radius-pill);background:var(--warn-solid,var(--warn));color:var(--warn-on);font-size:0.64rem;font-weight:700}
.sim-dc-turbo[hidden]{display:none}
.sim-dc-trade-btn{padding:6px 6px;font-size:0.74rem;font-weight:700}

/* 仪表盘纸面模式融合条（dashboard_slot） */
.sim-dash-strip{
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  padding:8px 12px;border-radius:var(--radius-md);
  background:linear-gradient(108deg,color-mix(in srgb,var(--accent) 10%,var(--card2)),var(--card) 72%);
  border:1px solid color-mix(in srgb,var(--accent) 28%,var(--line));
  box-shadow:var(--shadow-card);font-size:0.75rem;color:var(--fg);margin-bottom:10px;
}
.sim-dash-strip.is-replay{
  background:linear-gradient(108deg,color-mix(in srgb,var(--warn) 16%,var(--card2)),var(--card) 74%);
  border-color:color-mix(in srgb,var(--warn) 52%,var(--line));
}
.sim-dash-grp{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0}
.sim-dash-create{width:100%;display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding-top:6px;border-top:1px dashed var(--line)}

/* 多票卡位 / 揭晓评级 / 时光机 / 归因 */
.sim-scen-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(236px,1fr));gap:10px}
.sim-scen-card{display:flex;flex-direction:column;gap:7px;padding:12px 14px;border-radius:var(--radius-lg);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-card),var(--card-hairline);transition:border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.sim-scen-card:hover{border-color:var(--accent);transform:translateY(-2px)}
.sim-scen-top{display:flex;align-items:center;justify-content:space-between;gap:6px}
.sim-scen-title{font-size:0.88rem;font-weight:750;color:var(--fg-strong)}
.sim-scen-desc{font-size:0.72rem;color:var(--dim);line-height:1.48;flex:1;margin:0}
.sim-seat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px}
.sim-seat-card{display:flex;flex-direction:column;gap:7px;padding:11px 12px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);transition:border-color var(--fx-fast) var(--ease-standard)}
.sim-seat-card.picked{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 8%,var(--card))}
.sim-seat-card.winner{border-color:var(--up);background:color-mix(in srgb,var(--up) 8%,var(--card))}
.sim-grade-badge{
  width:42px;height:42px;border-radius:var(--radius-md);display:flex;align-items:center;justify-content:center;
  font-size:1.45rem;font-weight:900;font-family:var(--font-mono);flex:none;
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));border:2px solid var(--accent);
}
.sim-grade-badge.grade-S,.sim-grade-badge.grade-A{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:var(--up)}
.sim-grade-badge.grade-B{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:var(--warn)}
.sim-grade-badge.grade-C,.sim-grade-badge.grade-D{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:var(--down)}
.sim-bench-bars{display:flex;flex-direction:column;gap:5px}
.sim-bench-row{display:grid;grid-template-columns:92px minmax(0,1fr) 62px;gap:6px;align-items:center;font-size:0.71rem}
.sim-hud-panel{padding:10px 12px;border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line);display:flex;flex-direction:column;gap:7px}
.sim-hud-panel h4{margin:0;font-size:0.78rem;color:var(--fg-strong);display:flex;align-items:center;justify-content:space-between;gap:6px}

.sim-win-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.sim-win-card{padding:10px 12px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);display:flex;flex-direction:column;gap:4px}
.sim-win-card.is-online{border-color:color-mix(in srgb,var(--accent) 48%,var(--line));background:color-mix(in srgb,var(--accent) 8%,var(--card2))}
.sim-acts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.sim-act-step{display:flex;align-items:center;gap:7px;padding:7px 10px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);font-size:0.74rem;color:var(--dim)}
.sim-act-step.active{background:var(--accent-bg);border-color:var(--accent);color:var(--fg-strong);font-weight:650}
.sim-act-step.done{background:var(--down-bg);border-color:color-mix(in srgb,var(--down) 40%,var(--line));color:var(--down-ink,var(--down))}
.sim-jump-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:7px 10px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line)}
.sim-event-feed{display:flex;flex-direction:column;gap:5px;max-height:220px;overflow:auto}
.sim-event-item{padding:6px 9px;border-radius:var(--radius-sm);background:var(--card2);border-left:3px solid var(--warn);font-size:0.73rem}
.sim-md{font-size:0.75rem;line-height:1.62;color:var(--fg);max-height:320px;overflow:auto;padding-right:4px}
.sim-md h2,.sim-md h3,.sim-md h4{margin:8px 0 4px;color:var(--fg-strong)}
.sim-md blockquote{margin:5px 0;padding:5px 9px;border-left:3px solid var(--accent);background:var(--card2);border-radius:0 var(--radius-sm) var(--radius-sm) 0}
.sim-md code{font-family:var(--font-mono);font-size:0.71rem;padding:1px 4px;border-radius:4px;background:var(--card2)}

.sim-spark{display:block;width:100%;height:56px}
.sim-spark-base{stroke:var(--line);stroke-width:1;stroke-dasharray:3 3}
.sim-spark-line{fill:none;stroke:var(--accent);stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.sim-spark-area{fill:color-mix(in srgb,var(--accent) 16%,transparent)}
.sim-spark.is-up .sim-spark-line{stroke:var(--up)}
.sim-spark.is-up .sim-spark-area{fill:color-mix(in srgb,var(--up) 16%,transparent)}
.sim-spark.is-down .sim-spark-line{stroke:var(--down)}
.sim-spark.is-down .sim-spark-area{fill:color-mix(in srgb,var(--down) 16%,transparent)}
.sim-spark.is-warn .sim-spark-line{stroke:var(--warn-solid,var(--warn))}
.sim-spark.is-warn .sim-spark-area{fill:color-mix(in srgb,var(--warn) 16%,transparent)}
.sim-zella{position:relative;height:18px;min-width:136px;display:flex;align-items:center}
.sim-zella-rail{position:relative;width:100%;height:6px;border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft)}
.sim-zella-neg{position:absolute;top:0;bottom:0;background:color-mix(in srgb,var(--down) 48%,transparent);border-radius:var(--radius-pill) 0 0 var(--radius-pill)}
.sim-zella-pos{position:absolute;top:0;bottom:0;background:color-mix(in srgb,var(--up) 48%,transparent);border-radius:0 var(--radius-pill) var(--radius-pill) 0}
.sim-zella-zero{position:absolute;top:-3px;bottom:-3px;width:1.5px;background:var(--dim)}
.sim-zella-dot{position:absolute;top:50%;width:9px;height:9px;border-radius:50%;transform:translate(-50%,-50%);background:var(--fg-strong);border:2px solid var(--card)}
.sim-heat-cell{padding:5px 7px;border-radius:var(--radius-sm);text-align:center;font-family:var(--font-mono);font-size:0.71rem;border:1px solid var(--line-soft)}
.sim-heat-cell.pos{background:color-mix(in srgb,var(--up) 18%,var(--card2));color:var(--up-ink,var(--up))}
.sim-heat-cell.neg{background:color-mix(in srgb,var(--down) 18%,var(--card2));color:var(--down-ink,var(--down))}

/* 统一极速下单票 & 3 秒违纪冷静期弹窗 */
.sim-modal-scrim{
  position:fixed;inset:0;z-index:var(--z-drawer);display:flex;align-items:center;justify-content:center;padding:16px;
  background:color-mix(in srgb,var(--bg) 70%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);
  animation:simFadeIn var(--fx-fast) var(--ease-out);
}
.sim-modal-scrim[hidden]{display:none}
.sim-modal{width:min(540px,100%);max-height:92vh;overflow:auto;display:flex;flex-direction:column;gap:11px;padding:15px 17px;border-radius:var(--radius-lg);background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-pop),var(--card-hairline)}
.sim-modal.is-cooldown{border-color:var(--danger)}
.sim-modal-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-bottom:7px;border-bottom:1px solid var(--line-soft)}
.sim-modal-hd h3{margin:0;font-size:0.94rem;color:var(--fg-strong)}
.sim-side-seg{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.sim-field-grid{display:grid;grid-template-columns:1fr 1fr;gap:9px}
.sim-field{display:flex;flex-direction:column;gap:4px;font-size:0.72rem}
.sim-field label{color:var(--dim);display:flex;align-items:center;justify-content:space-between}
.sim-chips-wrap{display:flex;flex-wrap:wrap;gap:5px}
.sim-cool-ring-wrap{display:flex;align-items:center;gap:13px;padding:11px;border-radius:var(--radius-md);background:var(--danger-bg);border:1px solid color-mix(in srgb,var(--danger) 45%,var(--line))}
.sim-cool-ring{width:58px;height:58px;flex:none;position:relative;display:flex;align-items:center;justify-content:center}
.sim-cool-ring svg{width:58px;height:58px;transform:rotate(-90deg)}
.sim-cool-ring circle.bg{fill:none;stroke:color-mix(in srgb,var(--danger) 24%,transparent);stroke-width:5}
.sim-cool-ring circle.fg{fill:none;stroke:var(--danger-solid,var(--danger));stroke-width:5;stroke-linecap:round;transition:stroke-dashoffset var(--fx-base) var(--ease-standard)}
.sim-cool-sec{position:absolute;font-family:var(--font-mono);font-size:1.1rem;font-weight:800;color:var(--danger-ink,var(--danger))}
.sim-viol-list{display:flex;flex-direction:column;gap:5px;margin:0;padding:0;list-style:none}
.sim-viol-item{padding:6px 9px;border-radius:var(--radius-sm);background:var(--card2);border-left:3px solid var(--danger);font-size:0.74rem}

@media (max-width:1120px){
  .sim-kpi-grid,.sim-kpi-grid.cols-6{grid-template-columns:repeat(3,minmax(0,1fr))}
  .sim-grid-2,.sim-grid-eq{grid-template-columns:1fr}
  .sim-win-grid,.sim-acts{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (max-width:680px){
  .sim-kpi-grid,.sim-kpi-grid.cols-6,.sim-field-grid,.sim-win-grid,.sim-acts{grid-template-columns:1fr}
}
html[data-userfx="off"] .sim-pane.on,html[data-userfx="off"] .sim-modal-scrim{animation:none}
html[data-userfx="off"] .sim-btn,html[data-userfx="off"] .sim-tab,html[data-userfx="off"] .sim-chip,html[data-userfx="off"] .sim-scen-card,html[data-userfx="off"] .sim-bar-fill,html[data-userfx="off"] .sim-dc-posbar-seg,html[data-userfx="off"] .sim-rw-prog-fill{transition:none}
@media (prefers-reduced-motion: reduce){
  .sim-pane.on,.sim-modal-scrim{animation:none}
  .sim-spin{animation:none;opacity:.75}
  .sim-btn,.sim-tab,.sim-chip,.sim-scen-card,.sim-bar-fill,.sim-dc-posbar-seg,.sim-rw-prog-fill{transition:none}
}
`;

export function ensureSimCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || !d.head || d.getElementById(STYLE_ID)) return;
  const st = d.createElement('style');
  st.id = STYLE_ID;
  st.textContent = SIM_CSS;
  d.head.appendChild(st);
}
