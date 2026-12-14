// 仪表盘 · 样式定义与按需注入（100% themes.css 语义变量，零裸 hex / rgb / rgba，import 期零副作用）。

export const DASHBOARD_STYLE_ID = 'dashboard-card-css';

export const DASHBOARD_CSS = [
  '.db-root{display:flex;flex-direction:column;gap:14px;color:var(--fg);min-width:0}',
  '.db-root .up{color:var(--up)}',
  '.db-root .down{color:var(--down)}',
  '.db-root .muted{color:var(--dim)}',
  '.db-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}',
  '.db-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums}',

  /* ---------------- 顶部风控三闸门 Hero 容器 ---------------- */
  '.db-hero{display:flex;flex-direction:column;gap:12px;padding:14px 16px;border-radius:var(--radius-lg);'
    + 'background:linear-gradient(125deg,color-mix(in srgb,var(--accent) 8%,var(--card2)),var(--card) 58%);'
    + 'border:var(--border-w) var(--border-style) color-mix(in srgb,var(--accent) 22%,var(--line));'
    + 'box-shadow:var(--shadow-card),var(--card-hairline);min-width:0}',
  '.db-hero-top{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}',
  '.db-hero-left{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}',
  '.db-hero-right{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-left:auto}',
  '.db-hero-title{font-size:0.95rem;font-weight:700;color:var(--fg-strong);letter-spacing:.01em}',

  /* 实时脉动呼吸点 */
  '.db-pulse{display:inline-flex;align-items:center;gap:6px;padding:2px 9px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line);font-size:0.7rem;color:var(--dim);white-space:nowrap}',
  '.db-pulse-dot{position:relative;width:8px;height:8px;border-radius:50%;flex:0 0 auto;background:var(--down-solid)}',
  '.db-pulse-dot::after{content:"";position:absolute;inset:-3px;border-radius:50%;'
    + 'border:1.5px solid var(--down-solid);opacity:0;animation:dbPulseRing 2s var(--ease-out) infinite}',
  '.db-pulse.is-warn .db-pulse-dot,.db-pulse.is-warn .db-pulse-dot::after{background:var(--warn-solid);border-color:var(--warn-solid)}',
  '.db-pulse.is-err .db-pulse-dot,.db-pulse.is-err .db-pulse-dot::after{background:var(--danger-solid);border-color:var(--danger-solid)}',
  '.db-pulse.is-idle .db-pulse-dot{background:var(--dim)}',
  '.db-pulse.is-idle .db-pulse-dot::after{animation:none;opacity:0}',
  '@keyframes dbPulseRing{0%{transform:scale(.7);opacity:.72}70%{transform:scale(1.9);opacity:0}100%{transform:scale(1.9);opacity:0}}',

  '.mode-badge{display:inline-flex;align-items:center;padding:2px 10px;border-radius:var(--radius-pill);'
    + 'font-size:0.72rem;font-weight:600;white-space:nowrap}',
  '.mode-badge-paper{background:var(--accent-bg);color:var(--accent-ink,var(--accent));'
    + 'border:1px solid color-mix(in srgb,var(--accent) 42%,transparent)}',
  '.ex-badge{display:inline-flex;align-items:center;padding:2px 10px;border-radius:var(--radius-pill);'
    + 'font-size:0.72rem;border:1px solid transparent;user-select:none;white-space:nowrap}',
  '.ex-running{background:var(--down-bg);color:var(--down-ink);border-color:color-mix(in srgb,var(--down) 40%,transparent)}',
  '.ex-stopped{background:var(--card2);color:var(--dim);border-color:var(--line)}',
  '.ex-error{background:var(--danger-bg);color:var(--danger-ink);border-color:color-mix(in srgb,var(--danger) 45%,transparent)}',
  '.ex-warn{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn) 45%,transparent)}',
  '.ex-badge[data-open-card]{cursor:pointer}',
  '.lg-asof{font-size:0.72rem;color:var(--dim);font-variant-numeric:tabular-nums}',
  '.db-status{font-size:0.72rem;color:var(--dim)}',
  '.db-status.is-err{color:var(--danger-ink,var(--danger))}',
  '.dash-meta{font-size:0.66rem;color:var(--dim);word-break:break-word;line-height:1.4}',

  /* ---------------- 三盏玻璃状态灯 ---------------- */
  '.gates-strip{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}',
  '.gates-strip .gate-lamp{position:relative;display:flex;flex-direction:column;gap:6px;min-width:0;'
    + 'background:var(--card2);border:var(--border-w) var(--border-style) var(--border-color);'
    + 'border-left-width:4px;border-radius:var(--radius-md);padding:10px 12px}',
  '.gate-lamp.g-GREEN{border-left-color:var(--down);'
    + 'background:linear-gradient(135deg,color-mix(in srgb,var(--down) 9%,var(--card2)),var(--card2) 65%)}',
  '.gate-lamp.g-YELLOW{border-left-color:var(--warn);'
    + 'background:linear-gradient(135deg,color-mix(in srgb,var(--warn) 10%,var(--card2)),var(--card2) 65%)}',
  '.gate-lamp.g-RED{border-left-color:var(--danger);'
    + 'background:linear-gradient(135deg,color-mix(in srgb,var(--danger) 11%,var(--card2)),var(--card2) 65%)}',
  '.gate-lamp.g-UNKNOWN{border-left-color:var(--dim)}',
  '.gl-head{display:flex;justify-content:space-between;align-items:center;gap:8px}',
  '.gl-title{display:flex;align-items:center;gap:7px;min-width:0}',
  '.gl-orb{width:9px;height:9px;border-radius:50%;flex:0 0 auto;background:var(--dim)}',
  '.g-GREEN .gl-orb{background:var(--down-solid);box-shadow:0 0 0 3px var(--down-bg)}',
  '.g-YELLOW .gl-orb{background:var(--warn-solid);box-shadow:0 0 0 3px var(--warn-bg)}',
  '.g-RED .gl-orb{background:var(--danger-solid);box-shadow:0 0 0 3px var(--danger-bg)}',
  '.gl-name{font-weight:700;color:var(--fg-strong);font-size:0.8rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
  '.gl-role{font-size:0.68rem;color:var(--dim);font-weight:500}',
  '.gl-state{font-family:var(--font-mono);font-size:0.72rem;font-weight:600;padding:1px 8px;'
    + 'border-radius:var(--radius-pill);white-space:nowrap;flex:0 0 auto}',
  '.g-GREEN .gl-state{color:var(--down-ink);background:var(--down-bg)}',
  '.g-YELLOW .gl-state{color:var(--warn-ink);background:var(--warn-bg)}',
  '.g-RED .gl-state{color:var(--danger-ink);background:var(--danger-bg)}',
  '.g-UNKNOWN .gl-state{color:var(--dim);background:var(--card3)}',
  '.gl-chips{display:flex;flex-wrap:wrap;gap:5px;align-items:center}',
  '.gl-chip{display:inline-flex;align-items:center;gap:4px;padding:1px 7px;border-radius:var(--radius-pill);'
    + 'background:var(--card);border:1px solid var(--line-soft);font-size:0.67rem;color:var(--fg);white-space:nowrap}',
  '.gl-chip.is-warn{color:var(--warn-ink);background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn) 38%,transparent)}',
  '.gl-chip.is-danger{color:var(--danger-ink);background:var(--danger-bg);border-color:color-mix(in srgb,var(--danger) 42%,transparent)}',
  '.gl-chip.is-ok{color:var(--down-ink);background:var(--down-bg);border-color:color-mix(in srgb,var(--down) 36%,transparent)}',
  '.gl-reason{font-size:0.71rem;color:var(--dim);line-height:1.45;word-break:break-word}',
  '.src-tag{color:var(--dim);font-size:0.65rem;margin-left:4px}',

  /* ---------------- 实际仓位 vs 上限横向进度尺 ---------------- */
  '.db-cap-ruler{display:flex;flex-direction:column;gap:6px;padding:10px 12px;border-radius:var(--radius-md);'
    + 'background:color-mix(in srgb,var(--card2) 78%,var(--bg));border:1px solid var(--line-soft)}',
  '.db-cap-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:0.74rem}',
  '.db-cap-title{font-weight:600;color:var(--fg-strong)}',
  '.db-cap-nums{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-variant-numeric:tabular-nums;color:var(--dim)}',
  '.db-cap-nums b{color:var(--fg-strong);font-weight:600}',
  '.db-pos-it{display:inline-flex;align-items:center;gap:4px}',
  '.db-pos-dot{display:inline-block;width:8px;height:8px;border-radius:2px;flex:0 0 auto}',
  '.db-pos-dot.is-held{background:var(--accent-solid)}',
  '.db-pos-dot.is-frozen{background:repeating-linear-gradient(135deg,var(--warn-solid) 0 3px,color-mix(in srgb,var(--warn-solid) 36%,var(--card2)) 3px 6px)}',
  '.db-pos-dot.is-avail{background:color-mix(in srgb,var(--cyan-300) 38%,var(--card3));border:1px solid color-mix(in srgb,var(--cyan-300) 50%,var(--line))}',
  '.db-cap-badge{padding:1px 7px;border-radius:var(--radius-pill);font-size:0.68rem;font-weight:600}',
  '.db-cap-badge.is-safe{background:var(--accent-bg);color:var(--accent-ink)}',
  '.db-cap-badge.is-near{background:var(--warn-bg);color:var(--warn-ink)}',
  '.db-cap-badge.is-over{background:var(--danger-bg);color:var(--danger-ink)}',
  '.db-cap-badge.is-empty{background:var(--card3);color:var(--dim)}',
  '.db-ruler-track{position:relative;height:10px;border-radius:var(--radius-pill);'
    + 'background:var(--card3);border:1px solid var(--line-soft);overflow:visible}',
  '.db-ruler-safe{position:absolute;left:0;top:0;bottom:0;border-radius:var(--radius-pill);'
    + 'background:color-mix(in srgb,var(--down) 14%,transparent);pointer-events:none}',
  '.db-ruler-segs{position:relative;display:flex;width:100%;height:100%;border-radius:var(--radius-pill);overflow:hidden}',
  '.db-ruler-fill{position:relative;height:100%;min-width:0;flex:0 0 auto;'
    + 'transition:width var(--fx-base) var(--ease-out)}',
  '.db-ruler-fill.is-safe{background:linear-gradient(90deg,var(--accent-solid),var(--down-solid))}',
  '.db-ruler-fill.is-near{background:linear-gradient(90deg,var(--accent-solid),var(--warn-solid))}',
  '.db-ruler-fill.is-over{background:linear-gradient(90deg,var(--warn-solid),var(--danger-solid))}',
  '.db-ruler-frozen{position:relative;height:100%;min-width:0;flex:0 0 auto;'
    + 'background:repeating-linear-gradient(135deg,var(--warn-solid) 0 3px,color-mix(in srgb,var(--warn-solid) 36%,var(--card2)) 3px 6px);'
    + 'transition:width var(--fx-base) var(--ease-out)}',
  '.db-ruler-avail{position:relative;height:100%;min-width:0;flex:0 0 auto;'
    + 'background:color-mix(in srgb,var(--cyan-300) 38%,var(--card3));'
    + 'transition:width var(--fx-base) var(--ease-out)}',
  '.db-ruler-cap{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--fg-strong);'
    + 'border-radius:2px;pointer-events:none;transform:translateX(-1px)}',
  '.db-ruler-ticks{display:flex;justify-content:space-between;font-size:0.64rem;color:var(--dim);font-variant-numeric:tabular-nums}',

  /* ---------------- 账户核心 KPI Bento 网格 ---------------- */
  '.lg-warn{margin:0 0 8px;padding:7px 11px;border-radius:var(--radius-sm);background:var(--warn-bg);'
    + 'color:var(--warn-ink);border:1px solid color-mix(in srgb,var(--warn) 38%,transparent);font-size:0.73rem;line-height:1.45}',
  '.lg-sum{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px}',
  '.kpi.dash-card{position:relative;display:flex;flex-direction:column;justify-content:space-between;gap:4px;'
    + 'margin:0;padding:11px 13px;border-radius:var(--radius-md);'
    + 'background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);min-width:0;overflow:hidden}',
  '.kpi.dash-card.is-up{border-color:color-mix(in srgb,var(--up) 32%,var(--line));'
    + 'background:radial-gradient(140px circle at 100% 0%,color-mix(in srgb,var(--up) 12%,transparent),transparent 72%),var(--card)}',
  '.kpi.dash-card.is-down{border-color:color-mix(in srgb,var(--down) 32%,var(--line));'
    + 'background:radial-gradient(140px circle at 100% 0%,color-mix(in srgb,var(--down) 12%,transparent),transparent 72%),var(--card)}',
  '.kpi.dash-card.is-accent{border-color:color-mix(in srgb,var(--accent) 28%,var(--line));'
    + 'background:radial-gradient(140px circle at 100% 0%,color-mix(in srgb,var(--accent) 10%,transparent),transparent 72%),var(--card)}',
  '.kpi-hd{display:flex;align-items:center;justify-content:space-between;gap:6px}',
  '.kpi .k{color:var(--dim);font-size:0.72rem;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
  '.kpi-tag{font-size:0.64rem;padding:0 6px;border-radius:var(--radius-pill);background:var(--card2);color:var(--dim);white-space:nowrap}',
  '.kpi .v{font-family:var(--font-num);font-size:1.12rem;font-weight:700;color:var(--fg-strong);'
    + 'font-variant-numeric:tabular-nums;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;line-height:1.25}',
  '.kpi .v.up{color:var(--up)}',
  '.kpi .v.down{color:var(--down)}',
  '.kpi .s{font-size:0.69rem;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
  '.kpi .s.up{color:var(--up-ink,var(--up))}',
  '.kpi .s.down{color:var(--down-ink,var(--down))}',

  /* ---------------- 持仓 / 活跃委托 / 历史成交 分页工作台 ---------------- */
  '.db-workbench{display:flex;flex-direction:column;gap:10px;padding:12px 14px;border-radius:var(--radius-lg);'
    + 'background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);min-width:0;margin:0}',
  '.db-wb-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}',
  '.db-tabs{display:inline-flex;align-items:center;gap:4px;padding:3px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line)}',
  '.db-tab{display:inline-flex;align-items:center;gap:5px;border:0;background:transparent;color:var(--dim);'
    + 'padding:5px 12px;border-radius:var(--radius-pill);font-family:inherit;font-size:0.78rem;font-weight:500;'
    + 'cursor:pointer;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.db-tab:hover{color:var(--fg-strong)}',
  '.db-tab.active{background:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:600}',
  '.db-tab-cnt{font-family:var(--font-mono);font-size:0.68rem;padding:0 6px;border-radius:var(--radius-pill);'
    + 'background:var(--card3);color:var(--fg)}',
  '.db-tab.active .db-tab-cnt{background:color-mix(in srgb,var(--accent-on) 20%,transparent);color:var(--accent-on)}',

  '.db-wb-tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-left:auto}',
  '.db-tool-btn{display:inline-flex;align-items:center;gap:5px;padding:4px 11px;border-radius:var(--radius-pill);'
    + 'border:1px solid color-mix(in srgb,var(--accent) 44%,var(--line));background:var(--accent-bg);'
    + 'color:var(--accent-ink,var(--accent));font-family:inherit;font-size:0.73rem;font-weight:600;cursor:pointer;white-space:nowrap}',
  '.db-tool-btn:hover{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 22%,transparent)}',
  '.db-seg{display:inline-flex;align-items:center;border:1px solid var(--line);border-radius:var(--radius-pill);background:var(--card2);padding:2px}',
  '.db-seg-btn{border:0;background:transparent;color:var(--dim);padding:3px 9px;border-radius:var(--radius-pill);'
    + 'font-family:inherit;font-size:0.71rem;cursor:pointer;white-space:nowrap}',
  '.db-seg-btn.active{background:var(--card);color:var(--fg-strong);font-weight:600}',

  /* 表格、行内盈亏进度微条、止损/防线距离胶囊 */
  '.db-tbl-wrap{width:100%;overflow-x:auto;overflow-y:visible}',
  '.db-tbl{width:100%;border-collapse:collapse;font-size:0.77rem;font-variant-numeric:tabular-nums}',
  '.db-tbl th{text-align:left;font-weight:500;color:var(--dim);font-size:0.7rem;padding:6px 8px;'
    + 'border-bottom:1px solid var(--line);white-space:nowrap}',
  '.db-tbl td{padding:7px 8px;border-bottom:1px solid var(--line-soft);white-space:nowrap;vertical-align:middle}',
  '.db-tbl th.n,.db-tbl td.n{text-align:right}',
  '.db-sub{display:block;font-size:0.67rem;color:var(--dim);margin-top:1px;font-variant-numeric:tabular-nums}',
  '.lg-code{display:inline-flex;align-items:center;gap:5px;color:var(--fg-strong);font-weight:600;cursor:pointer}',
  '.lg-code:hover{color:var(--accent);text-decoration:underline;text-underline-offset:2px}',
  '.lg-code i{font-style:normal;font-family:var(--font-mono);color:var(--dim);font-weight:400;font-size:0.68rem}',
  '.db-today-chip{display:inline-flex;align-items:center;gap:4px;margin-left:4px;padding:0 5px;'
    + 'border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:0.64rem;color:var(--dim)}',

  '.db-pnl-cell{display:inline-flex;flex-direction:column;align-items:flex-end;gap:3px;min-width:82px}',
  '.db-mbar{position:relative;width:78px;height:5px;border-radius:var(--radius-pill);background:var(--card3);overflow:hidden}',
  '.db-mbar-axis{position:absolute;left:50%;top:0;bottom:0;width:1px;background:var(--line)}',
  '.db-mbar-fill{position:absolute;top:0;bottom:0;border-radius:var(--radius-pill)}',
  '.db-mbar-fill.up{left:50%;background:var(--up-solid)}',
  '.db-mbar-fill.down{right:50%;background:var(--down-solid)}',

  '.db-def-pill{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:var(--radius-pill);'
    + 'font-size:0.69rem;font-weight:600;border:1px solid transparent;font-variant-numeric:tabular-nums}',
  '.db-def-pill.is-green{background:var(--down-bg);color:var(--down-ink);border-color:color-mix(in srgb,var(--down) 34%,transparent)}',
  '.db-def-pill.is-yellow{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn) 42%,transparent)}',
  '.db-def-pill.is-red{background:var(--danger-bg);color:var(--danger-ink);border-color:color-mix(in srgb,var(--danger) 48%,transparent)}',
  '.db-def-pill.is-muted{background:var(--card2);color:var(--dim);border-color:var(--line-soft);font-weight:400}',

  /* 流水与活跃单 */
  '.db-sec-hd{display:flex;align-items:center;justify-content:space-between;font-size:0.73rem;color:var(--dim);margin:6px 0 4px}',
  '.db-sec-hd b{color:var(--fg-strong);font-weight:600}',
  '.bk-flow{display:flex;flex-direction:column;gap:4px;font-size:0.75rem}',
  '.bk-fi{display:flex;gap:8px;align-items:center;padding:6px 9px;border-radius:var(--radius-sm);'
    + 'background:var(--card2);border:1px solid var(--line-soft);white-space:nowrap;overflow:hidden;min-width:0}',
  '.bk-fi i{font-style:normal;font-family:var(--font-mono);color:var(--dim);flex:0 0 auto;font-size:0.7rem}',
  '.bk-fi .kd{flex:0 0 auto;font-size:0.66rem;padding:1px 6px;border-radius:var(--radius-sm);background:var(--card);color:var(--dim);border:1px solid var(--line-soft)}',
  '.bk-fi .nm{flex:0 1 auto;max-width:120px;overflow:hidden;text-overflow:ellipsis;color:var(--fg-strong);font-weight:600;cursor:pointer}',
  '.bk-fi .nm:hover{color:var(--accent);text-decoration:underline;text-underline-offset:2px}',
  '.bk-fi .dr{flex:0 0 auto}',
  '.bk-fi .px,.bk-fi .st{color:var(--dim);flex:0 0 auto;font-variant-numeric:tabular-nums}',
  '.bk-fi .st{margin-left:auto}',
  '.bk-mini{border:1px solid var(--line);background:var(--card);color:var(--dim);border-radius:var(--radius-sm);'
    + 'font-size:0.68rem;padding:1px 8px;height:20px;cursor:pointer;line-height:1;font-family:inherit;flex:0 0 auto}',
  '.bk-mini:hover{color:var(--danger-ink,var(--danger));border-color:var(--danger);background:var(--danger-bg)}',
  '.bk-mini:disabled{opacity:.45;cursor:wait}',

  /* 分页条、提示与脚注 */
  '.db-pager{display:flex;align-items:center;justify-content:flex-end;gap:8px;padding-top:4px;font-size:0.72rem;color:var(--dim)}',
  '.db-pager-btn{border:1px solid var(--line);background:var(--card2);color:var(--fg);border-radius:var(--radius-sm);'
    + 'padding:2px 9px;font-size:0.71rem;font-family:inherit;cursor:pointer}',
  '.db-pager-btn:hover:not(:disabled){border-color:var(--accent);color:var(--accent)}',
  '.db-pager-btn:disabled{opacity:.4;cursor:not-allowed}',
  '.db-toast{align-self:flex-start;font-size:0.73rem;padding:5px 12px;border-radius:var(--radius-sm);'
    + 'background:var(--accent-bg);color:var(--accent-ink,var(--accent));border:1px solid var(--accent)}',
  '.db-src{font-size:0.67rem;color:var(--dim);line-height:1.55}',

  /* 响应式与无障碍降级 */
  '@media (max-width:1240px){.lg-sum{grid-template-columns:repeat(3,minmax(0,1fr))}}',
  '@media (max-width:860px){.gates-strip{grid-template-columns:minmax(0,1fr)}}',
  '@media (max-width:640px){.lg-sum{grid-template-columns:repeat(2,minmax(0,1fr))}}',
  'html[data-userfx="off"] .db-pulse-dot::after{animation:none;opacity:0}',
  'html[data-userfx="off"] .db-ruler-fill,html[data-userfx="off"] .db-ruler-frozen,html[data-userfx="off"] .db-ruler-avail,html[data-userfx="off"] .db-tab{transition:none}',
  '@media (prefers-reduced-motion:reduce){.db-pulse-dot::after{animation:none;opacity:0}.db-ruler-fill,.db-ruler-frozen,.db-ruler-avail,.db-tab{transition:none}}',
].join('\n');

export function ensureDashboardCss() {
  if (typeof document === 'undefined' || !document.head) return false;
  if (document.getElementById(DASHBOARD_STYLE_ID)) return true;
  const style = document.createElement('style');
  style.id = DASHBOARD_STYLE_ID;
  style.textContent = DASHBOARD_CSS;
  document.head.appendChild(style);
  return true;
}
