// 概念追踪 · 现代主从视图样式表（100% themes.css / shell.css 语义变量，零裸 hex / rgb / rgba，import 期零 DOM 副作用）

export const CONCEPT_STYLE_ID = 'concept-card-css';

export const CONCEPT_CSS = [
  '.cp-wb{display:flex;flex-direction:column;gap:12px;color:var(--fg);min-width:0}',
  '.cp-wb.is-fit{min-height:0;overflow:hidden}',
  '.cp-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}',
  '.cp-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums}',

  /* ---------------- 顶部指挥 Hero 条 ---------------- */
  '.cp-hero{display:flex;align-items:center;justify-content:space-between;gap:10px 14px;flex-wrap:wrap;'
    + 'padding:11px 15px;border-radius:var(--radius-lg);background-color:var(--card);'
    + 'border:var(--border-w) var(--border-style) color-mix(in srgb,var(--accent) 20%,var(--line));'
    + 'box-shadow:var(--shadow-card),var(--card-hairline);min-width:0;flex:0 0 auto}',
  '.cp-hero-l{display:flex;align-items:center;gap:10px;flex-wrap:wrap;min-width:0}',
  '.cp-hero-title{font-size:0.98rem;font-weight:700;color:var(--fg-strong);letter-spacing:.01em}',
  '.cp-pool-tabs{display:inline-flex;align-items:center;gap:3px;padding:3px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line)}',
  '.cp-pill{display:inline-flex;align-items:center;gap:6px;border:0;background:transparent;'
    + 'color:var(--dim);padding:5px 12px;border-radius:var(--radius-pill);font-family:inherit;'
    + 'font-size:0.78rem;font-weight:500;cursor:pointer;white-space:nowrap;'
    + 'transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.cp-pill:hover{color:var(--fg-strong)}',
  '.cp-pill b{font-family:var(--font-num);font-size:0.7rem;padding:0 6px;border-radius:var(--radius-pill);'
    + 'background:var(--card3);color:var(--fg);font-variant-numeric:tabular-nums;font-weight:600}',
  '.cp-pill.active{background:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:600}',
  '.cp-pill.active b{background:color-mix(in srgb,var(--accent-on) 22%,transparent);color:var(--accent-on)}',

  '.cp-hero-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-left:auto}',
  '.cp-layout-seg{display:inline-flex;align-items:center;gap:2px;padding:2px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line)}',
  '.cp-seg-btn{display:inline-flex;align-items:center;border:0;background:transparent;color:var(--dim);'
    + 'padding:3px 10px;border-radius:var(--radius-pill);font-family:inherit;font-size:0.73rem;font-weight:500;'
    + 'cursor:pointer;white-space:nowrap;'
    + 'transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.cp-seg-btn:hover{color:var(--fg-strong)}',
  '.cp-seg-btn.active{background:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:600}',
  '.cp-upd{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line-soft);font-size:0.71rem;color:var(--dim);'
    + 'font-variant-numeric:tabular-nums;white-space:nowrap}',
  '.cp-upd b{color:var(--fg-strong);font-weight:600}',
  '.cp-search{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line);background:var(--card2);min-width:190px;max-width:260px}',
  '.cp-search:focus-within{border-color:var(--accent);background:var(--card)}',
  '.cp-search input{border:0;background:transparent;color:var(--fg);font-family:inherit;font-size:0.76rem;'
    + 'outline:none;width:168px;min-width:0}',
  '.cp-search input::placeholder{color:var(--dim)}',
  '.cp-search-clr{border:0;background:transparent;color:var(--dim);cursor:pointer;font-size:0.86rem;line-height:1;padding:0 2px}',
  '.cp-search-clr:hover{color:var(--fg-strong)}',
  '.cp-btn{display:inline-flex;align-items:center;gap:5px;padding:4px 11px;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line);background:var(--card2);color:var(--fg);font-family:inherit;'
    + 'font-size:0.74rem;font-weight:500;cursor:pointer;white-space:nowrap;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}',
  '.cp-btn:hover:not(:disabled){border-color:var(--accent);color:var(--fg-strong);background:var(--card3)}',
  '.cp-btn:disabled{opacity:.48;cursor:not-allowed}',
  '.cp-btn.is-primary{border-color:color-mix(in srgb,var(--accent) 48%,var(--line));'
    + 'background:var(--accent-bg);color:var(--accent-ink);font-weight:600}',
  '.cp-btn.is-primary:hover:not(:disabled){border-color:var(--accent);background:color-mix(in srgb,var(--accent) 22%,var(--card))}',

  '.cp-err{padding:8px 12px;border-radius:var(--radius-md);background:var(--danger-bg);'
    + 'border:1px solid color-mix(in srgb,var(--danger) 42%,transparent);'
    + 'color:var(--danger-ink,var(--danger));font-size:0.76rem;line-height:1.5;word-break:break-word;flex:0 0 auto}',

  /* ---------------- 筛选与阶段光谱条 ---------------- */
  '.cp-toolbar{display:flex;align-items:center;justify-content:space-between;gap:10px 14px;flex-wrap:wrap;'
    + 'padding:9px 14px;border-radius:var(--radius-md);background-color:var(--card);'
    + 'border:var(--border-w) var(--border-style) var(--border-color);min-width:0;flex:0 0 auto}',
  '.cp-toolbar-l{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0}',
  '.cp-fchip{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);font-family:inherit;'
    + 'font-size:0.73rem;font-weight:500;cursor:pointer;white-space:nowrap;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.cp-fchip b{font-family:var(--font-num);font-variant-numeric:tabular-nums;color:var(--fg);font-weight:600}',
  '.cp-fchip:hover{border-color:var(--line);color:var(--fg-strong);background:var(--card3)}',
  '.cp-fchip.active{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink);font-weight:600}',
  '.cp-fchip.active b{color:var(--accent-ink)}',
  '.cp-fchip.is-hot.active{border-color:var(--up);background:var(--up-bg);color:var(--up-ink)}',
  '.cp-fchip.is-hot.active b{color:var(--up-ink)}',
  '.cp-fchip.is-warm.active{border-color:var(--warn);background:var(--warn-bg);color:var(--warn-ink)}',
  '.cp-fchip.is-warm.active b{color:var(--warn-ink)}',
  '.cp-fchip.is-cool.active{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink)}',
  '.cp-fchip.is-bull.active{border-color:var(--up);background:var(--up-bg);color:var(--up-ink)}',
  '.cp-fchip.is-bear.active{border-color:var(--down);background:var(--down-bg);color:var(--down-ink)}',

  '.cp-toolbar-r{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-left:auto;min-width:0}',
  '.cp-spec-mini{display:inline-flex;align-items:center;gap:6px;min-width:0}',
  '.cp-spec-track{display:flex;gap:3px;width:150px;height:18px;padding:2px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line-soft);overflow:hidden}',
  '.cp-seg{border-radius:var(--radius-pill);display:flex;align-items:center;justify-content:center;'
    + 'font-size:0.62rem;font-weight:700;white-space:nowrap;overflow:hidden;padding:0 5px;min-width:14px}',
  '.cp-cnt-stat{font-size:0.71rem;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap}',

  /* ---------------- 主从分栏容器 ---------------- */
  '.cp-body{display:flex;flex-direction:column;gap:12px;min-width:0}',
  '.cp-wb.is-fit .cp-body{flex:1 1 auto;min-height:0}',
  '.cp-split{display:grid;grid-template-columns:minmax(335px,405px) minmax(0,1fr);gap:12px;align-items:stretch;min-width:0}',
  '.cp-wb.is-fit .cp-split{flex:1 1 auto;min-height:0;height:100%}',
  '.cp-split.is-grid,.cp-wb.is-grid .cp-split{grid-template-columns:minmax(0,1fr)}',
  '.cp-split.is-grid .cp-detail,.cp-wb.is-grid .cp-detail{display:none}',
  '.cp-split.is-grid .cp-master,.cp-wb.is-grid .cp-master{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));'
    + 'gap:10px;align-content:start;align-items:stretch}',
  '.cp-split.is-grid .cp-master .cp-state-box,.cp-wb.is-grid .cp-master .cp-state-box{grid-column:1 / -1}',

  '.cp-master{display:flex;flex-direction:column;gap:9px;min-width:0;min-height:0}',
  '.cp-wb.is-fit .cp-master{height:100%;overflow-y:auto;padding:2px 5px 6px 2px;scrollbar-width:thin;scrollbar-color:var(--line) transparent}',
  '.cp-master::-webkit-scrollbar,.cp-detail::-webkit-scrollbar{width:6px;height:6px}',
  '.cp-master::-webkit-scrollbar-thumb,.cp-detail::-webkit-scrollbar-thumb{background:var(--line);border-radius:var(--radius-pill)}',
  '.cp-master::-webkit-scrollbar-track,.cp-detail::-webkit-scrollbar-track{background:transparent}',

  /* ---------------- 概念热度卡（左侧主列表） ---------------- */
  '.cp-mcard{position:relative;display:flex;flex-direction:column;gap:7px;padding:11px 13px 10px;'
    + 'border-radius:var(--radius-md);background-color:var(--card);'
    + 'border:var(--border-w) var(--border-style) var(--border-color);'
    + 'border-left:3px solid var(--line);cursor:pointer;min-width:0;text-align:left;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background-color var(--fx-fast) var(--ease-standard),box-shadow var(--fx-fast) var(--ease-standard)}',
  '.cp-mcard:focus-visible{outline:1.5px solid var(--accent);outline-offset:1px}',
  '.cp-mcard.is-hot,.cp-mcard.is-bull{border-left-color:var(--up)}',
  '.cp-mcard.is-warm{border-left-color:var(--warn)}',
  '.cp-mcard.is-cool,.cp-mcard.is-na{border-left-color:var(--accent)}',
  '.cp-mcard.is-bear{border-left-color:var(--down)}',
  '.cp-mcard.is-selected{background-color:color-mix(in srgb,var(--accent-bg) 52%,var(--card));'
    + 'border-color:color-mix(in srgb,var(--accent) 56%,var(--line));'
    + 'box-shadow:var(--shadow-card),0 0 0 1px color-mix(in srgb,var(--accent) 32%,transparent)}',
  '.cp-mcard-top{display:flex;align-items:flex-start;justify-content:space-between;gap:8px;min-width:0}',
  '.cp-mcard-titlebox{display:flex;flex-direction:column;gap:2px;min-width:0}',
  '.cp-mcard-name{font-size:0.9rem;font-weight:700;color:var(--fg-strong);line-height:1.32;word-break:break-word}',
  '.cp-mcard-sub{font-size:0.68rem;color:var(--dim);line-height:1.35;display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden}',
  '.cp-badge{display:inline-flex;align-items:center;gap:4px;font-size:0.67rem;font-weight:600;'
    + 'padding:2px 8px;border-radius:var(--radius-pill);white-space:nowrap;flex-shrink:0;'
    + 'border:1px solid var(--line);background:var(--card2);color:var(--dim)}',
  '.cp-badge.is-hot,.cp-badge.hot,.cp-badge.bull{color:var(--up-ink);border-color:color-mix(in srgb,var(--up) 44%,transparent);background:var(--up-bg)}',
  '.cp-badge.is-warm,.cp-badge.warm{color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn) 44%,transparent);background:var(--warn-bg)}',
  '.cp-badge.is-cool,.cp-badge.cool,.cp-badge.is-na{color:var(--accent-ink);border-color:color-mix(in srgb,var(--accent) 44%,transparent);background:var(--accent-bg)}',
  '.cp-badge.is-bear,.cp-badge.bear{color:var(--down-ink);border-color:color-mix(in srgb,var(--down) 44%,transparent);background:var(--down-bg)}',

  '.cp-heat-row{display:flex;align-items:center;gap:7px;min-width:0}',
  '.cp-heat-track{flex:1 1 auto;height:5px;border-radius:var(--radius-pill);background:var(--card3);'
    + 'border:1px solid var(--line-soft);overflow:hidden;min-width:48px}',
  '.cp-heat-fill{height:100%;border-radius:var(--radius-pill);background:var(--accent-solid);'
    + 'transition:width var(--fx-base) var(--ease-out)}',
  '.cp-heat-fill.is-hot,.cp-heat-fill.is-bull{background:var(--up-solid)}',
  '.cp-heat-fill.is-warm{background:var(--warn-solid)}',
  '.cp-heat-fill.is-cool,.cp-heat-fill.is-na{background:var(--accent-solid)}',
  '.cp-heat-fill.is-bear{background:var(--down-solid)}',
  '.cp-heat-lbl{font-size:0.66rem;color:var(--dim);white-space:nowrap;flex-shrink:0}',
  '.cp-cnt-pill{display:inline-flex;align-items:center;padding:1px 7px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line-soft);font-size:0.66rem;color:var(--fg);'
    + 'font-variant-numeric:tabular-nums;white-space:nowrap;flex-shrink:0}',

  '.cp-mcard-summary{font-size:0.74rem;color:var(--dim);line-height:1.48;'
    + 'display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;word-break:break-word}',
  '.cp-mcard-summary b{color:var(--fg);font-weight:600}',
  '.cp-mcard-foot{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;'
    + 'padding-top:6px;border-top:1px dashed var(--line-soft);font-size:0.68rem;color:var(--dim)}',
  '.cp-mcard-chips{display:flex;align-items:center;gap:4px;flex-wrap:wrap;min-width:0}',

  /* ---------------- 通用 Chips ---------------- */
  '.cp-chip{display:inline-flex;align-items:center;gap:3px;font-size:0.69rem;padding:1px 7px;'
    + 'border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line);color:var(--fg);white-space:nowrap}',
  '.cp-chip-link{cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.cp-chip-link:hover{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink)}',
  '.cp-chip-off{cursor:default;opacity:.72;border-style:dashed;color:var(--dim)}',
  '.cp-chip-cat{background:transparent;color:var(--dim);border-style:dotted}',
  '.cp-chip-sec{border-color:color-mix(in srgb,var(--accent) 44%,var(--line));color:var(--accent-ink);background:var(--accent-bg)}',
  '.cp-chip-sec:hover{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 22%,var(--card))}',
  '.cp-ml-pill{display:inline-flex;align-items:center;gap:4px;font-size:0.66rem;font-weight:600;padding:1px 7px;'
    + 'border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);'
    + 'font-variant-numeric:tabular-nums;cursor:pointer;white-space:nowrap}',
  '.cp-ml-pill.is-s,.cp-ml-pill.is-a{color:var(--up-ink);border-color:color-mix(in srgb,var(--up) 48%,transparent);background:var(--up-bg)}',
  '.cp-ml-pill.is-b{color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn) 44%,transparent);background:var(--warn-bg)}',
  '.cp-ml-pill.is-c{color:var(--down-ink);border-color:color-mix(in srgb,var(--down) 40%,transparent);background:var(--down-bg)}',
  '.cp-ml-pill.is-d{color:var(--dim);border-color:var(--line-soft);background:var(--card2)}',
  '.cp-ev-link{display:inline-flex;align-items:center;gap:4px;font-size:0.66rem;font-weight:600;padding:1px 8px;'
    + 'border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--accent) 44%,var(--line));'
    + 'background:var(--accent-bg);color:var(--accent-ink);cursor:pointer;white-space:nowrap;font-family:inherit}',
  '.cp-ev-link:hover{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 22%,var(--card))}',
  '.cp-chip-grp{display:inline-flex;flex-wrap:wrap;gap:4px;padding:2px 5px;border-radius:var(--radius-sm);'
    + 'background:var(--bg);border:1px dashed var(--line)}',

  /* ---------------- 右侧详情面板 ---------------- */
  '.cp-detail{display:flex;flex-direction:column;gap:14px;min-width:0;min-height:0;padding:16px 20px;'
    + 'border-radius:var(--radius-lg);background-color:var(--card);'
    + 'border:var(--border-w) var(--border-style) var(--border-color);'
    + 'box-shadow:var(--shadow-card),var(--card-hairline)}',
  '.cp-wb.is-fit .cp-detail{height:100%;overflow-y:auto;scrollbar-width:thin;scrollbar-color:var(--line) transparent}',
  '.cp-det-head{display:flex;flex-direction:column;gap:10px;padding-bottom:12px;border-bottom:1px solid var(--line-soft)}',
  '.cp-det-top{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap}',
  '.cp-det-title{margin:0;font-size:1.14rem;font-weight:700;color:var(--fg-strong);line-height:1.3;word-break:break-word}',
  '.cp-det-badges{display:flex;align-items:center;gap:6px;flex-wrap:wrap}',
  '.cp-det-meta-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:8px}',
  '.cp-det-kv{display:flex;flex-direction:column;gap:2px;padding:7px 10px;border-radius:var(--radius-sm);'
    + 'background:var(--card2);border:1px solid var(--line-soft);min-width:0}',
  '.cp-det-kv span{font-size:0.66rem;color:var(--dim);font-weight:500}',
  '.cp-det-kv b{font-size:0.78rem;color:var(--fg-strong);font-weight:600;line-height:1.45;word-break:break-word}',
  '.cp-det-kv.is-warn b{color:var(--warn-ink)}',

  /* 成分股交互迷你卡区 */
  '.cp-det-sec{display:flex;flex-direction:column;gap:8px;padding:11px 13px;border-radius:var(--radius-md);'
    + 'background:var(--card2);border:1px solid var(--line-soft);min-width:0}',
  '.cp-det-sec-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}',
  '.cp-det-sec-t{display:inline-flex;align-items:center;gap:6px;font-size:0.8rem;font-weight:700;color:var(--fg-strong)}',
  '.cp-stk-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:7px}',
  '.cp-stk-mini{display:flex;flex-direction:column;gap:3px;padding:7px 10px;border-radius:var(--radius-sm);'
    + 'background:var(--card);border:1px solid var(--line);cursor:pointer;min-width:0;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}',
  '.cp-stk-mini:hover{border-color:var(--accent);background-color:var(--accent-bg);transform:translateY(-1px)}',
  '.cp-stk-mini.is-off{cursor:default;opacity:.68;border-style:dashed;background:transparent}',
  '.cp-stk-mini.is-off:hover{border-color:var(--line);background-color:transparent;transform:none}',
  '.cp-stk-mini-top{display:flex;align-items:center;justify-content:space-between;gap:6px;min-width:0}',
  '.cp-stk-nm{font-size:0.79rem;font-weight:700;color:var(--fg-strong);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
  '.cp-stk-mini:hover:not(.is-off) .cp-stk-nm{color:var(--accent-ink)}',
  '.cp-stk-role{font-size:0.61rem;padding:0 5px;border-radius:var(--radius-pill);background:var(--card2);'
    + 'border:1px solid var(--line-soft);color:var(--dim);white-space:nowrap;flex-shrink:0}',
  '.cp-stk-mini-bot{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:0.68rem;color:var(--dim)}',
  '.cp-stk-code{font-family:var(--font-mono);font-variant-numeric:tabular-nums}',
  '.cp-stk-go{color:var(--accent-ink);font-weight:600}',

  /* 产业链三段流向卡 */
  '.cp-flow{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr) auto minmax(0,1fr);gap:8px;align-items:stretch}',
  '.cp-flow-step{min-width:0;background:var(--card);border:1px solid var(--line);border-radius:var(--radius-sm);padding:8px 10px}',
  '.cp-flow-step.mid{border-color:color-mix(in srgb,var(--accent) 44%,var(--line))}',
  '.cp-flow-l{font-size:0.69rem;font-weight:700;color:var(--dim);margin-bottom:5px}',
  '.cp-flow-step.mid .cp-flow-l{color:var(--accent-ink)}',
  '.cp-flow-chips{display:flex;flex-wrap:wrap;gap:4px}',
  '.cp-flow-arrow{align-self:center;color:var(--dim);font-size:0.95rem}',

  /* AMV 权重变化 */
  '.cp-deltas{display:flex;flex-wrap:wrap;gap:6px;align-items:center}',
  '.cp-delta{font-family:var(--font-mono);font-variant-numeric:tabular-nums;font-size:0.73rem;font-weight:600;'
    + 'padding:2px 8px;border-radius:var(--radius-pill);background:var(--card);border:1px solid var(--line-soft)}',
  '.cp-delta.cp-bull{color:var(--up-ink);border-color:color-mix(in srgb,var(--up) 38%,transparent);background:var(--up-bg)}',
  '.cp-delta.cp-bear{color:var(--down-ink);border-color:color-mix(in srgb,var(--down) 38%,transparent);background:var(--down-bg)}',

  /* Markdown 概念跟踪笔记舒适排版 */
  '.cp-notes-wrap{display:flex;flex-direction:column;gap:8px;min-width:0}',
  '.cp-notes-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}',
  '.cp-notes-t{font-size:0.82rem;font-weight:700;color:var(--fg-strong)}',
  '.cp-notes-sub{font-size:0.69rem;color:var(--dim);font-family:var(--font-mono)}',
  '.cp-md{font-size:0.84rem;line-height:1.78;color:var(--fg);min-width:0;max-width:86ch;word-break:break-word}',
  '.cp-md h1,.cp-md h2,.cp-md h3,.cp-md h4{color:var(--fg-strong);margin:18px 0 8px;line-height:1.38;font-weight:700}',
  '.cp-md h1{font-size:1.12rem;padding-bottom:6px;border-bottom:1px solid var(--line-soft);margin-top:4px}',
  '.cp-md h2{font-size:0.98rem;padding:3px 0 3px 10px;border-left:3px solid var(--accent);'
    + 'background:color-mix(in srgb,var(--accent-bg) 42%,transparent);border-radius:0 var(--radius-sm) var(--radius-sm) 0}',
  '.cp-md h3{font-size:0.9rem;color:var(--accent-ink)}',
  '.cp-md p{margin:8px 0;color:var(--fg)}',
  '.cp-md strong,.cp-md b{color:var(--fg-strong);font-weight:600}',
  '.cp-md blockquote{margin:12px 0;padding:10px 14px;border-left:3px solid var(--accent);'
    + 'background:color-mix(in srgb,var(--accent-bg) 46%,var(--card2));border-radius:0 var(--radius-sm) var(--radius-sm) 0;'
    + 'color:var(--fg);font-size:0.81rem}',
  '.cp-md blockquote p{margin:4px 0}',
  '.cp-md ul,.cp-md ol{margin:8px 0 10px 22px;padding-left:4px}',
  '.cp-md li{margin:4px 0;line-height:1.7}',
  '.cp-md li::marker{color:var(--accent)}',
  '.cp-md hr{border:none;border-top:1px solid var(--line-soft);margin:18px 0}',
  '.cp-md code{background:var(--card2);border:1px solid var(--line-soft);padding:1px 5px;border-radius:var(--radius-sm);'
    + 'font-family:var(--font-mono);font-size:0.77rem;color:var(--fg-strong)}',
  '.cp-md pre{margin:10px 0;padding:10px 12px;border-radius:var(--radius-sm);background:var(--card2);'
    + 'border:1px solid var(--line);overflow-x:auto}',
  '.cp-md pre code{border:0;background:transparent;padding:0}',
  '.cp-md .md-table-wrap{overflow-x:auto;margin:12px 0;border:1px solid var(--line);border-radius:var(--radius-md);background:var(--card)}',
  '.cp-md table{width:100%;border-collapse:collapse;font-size:0.78rem;line-height:1.55}',
  '.cp-md th,.cp-md td{border-bottom:1px solid var(--line-soft);padding:7px 11px;text-align:left;vertical-align:top}',
  '.cp-md th{color:var(--dim);background:var(--card2);font-weight:600;white-space:nowrap}',
  '.cp-md tbody tr:last-child td{border-bottom:0}',
  '.cp-md tbody tr:hover td{background:var(--row-hover)}',
  '.cp-md img{max-width:100%;height:auto;border-radius:var(--radius-sm)}',
  '.cp-md .k-name{cursor:pointer;color:var(--accent-ink);padding:0 3px;border-radius:var(--radius-sm);'
    + 'border-bottom:1px dashed color-mix(in srgb,var(--accent) 55%,transparent);'
    + 'transition:background var(--fx-fast) var(--ease-standard)}',
  '.cp-md .k-name:hover{background:var(--accent-bg);border-bottom-color:var(--accent)}',
  '.cp-md .k-nolink{cursor:default;opacity:.75}',

  /* 缺总表引导卡与空态 */
  '.cp-empty{color:var(--dim);padding:16px 8px;font-size:0.8rem;line-height:1.6}',
  '.cp-state-box{display:flex;flex-direction:column;align-items:flex-start;gap:8px;padding:14px 16px;'
    + 'border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line)}',
  '.cp-guide{display:flex;flex-direction:column;gap:6px;background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);'
    + 'border-left:3px solid var(--warn);border-radius:var(--radius-md);padding:14px 16px}',
  '.cp-guide-h{font-size:0.92rem;font-weight:700;color:var(--fg-strong);line-height:1.5;margin:0}',
  '.cp-guide-intro{font-size:0.77rem;color:var(--dim);line-height:1.6;margin:0;word-break:break-word}',
  '.cp-guide-row{display:grid;grid-template-columns:68px minmax(0,1fr);gap:8px;align-items:baseline;font-size:0.76rem;line-height:1.7}',
  '.cp-guide-lb{color:var(--dim);font-weight:600;white-space:nowrap}',
  '.cp-guide-v{color:var(--fg);word-break:break-all;font-family:var(--font-mono);font-size:0.72rem}',
  '.cp-guide-foot{font-size:0.7rem;color:var(--dim);line-height:1.6;border-top:1px solid var(--line-soft);padding-top:6px;margin-top:2px}',
  '.cp-src{font-size:0.67rem;color:var(--dim);line-height:1.5;flex:0 0 auto}',

  /* ---------------- 响应式与动效降级 ---------------- */
  '@media (max-width:980px){'
    + '.cp-wb.is-fit{height:auto !important;overflow:visible}'
    + '.cp-split{grid-template-columns:1fr;align-items:start}'
    + '.cp-wb.is-fit .cp-master,.cp-wb.is-fit .cp-detail{height:auto;overflow:visible}'
    + '.cp-flow{grid-template-columns:1fr}.cp-flow-arrow{display:none}'
    + '}',
  'html[data-userfx="off"] .cp-pill,html[data-userfx="off"] .cp-seg-btn,html[data-userfx="off"] .cp-fchip,html[data-userfx="off"] .cp-mcard,'
    + 'html[data-userfx="off"] .cp-stk-mini,html[data-userfx="off"] .cp-chip-link,html[data-userfx="off"] .cp-heat-fill{transition:none}',
  'html[data-userfx="off"] .cp-stk-mini:hover{transform:none}',
  '@media (prefers-reduced-motion:reduce){'
    + '.cp-pill,.cp-seg-btn,.cp-fchip,.cp-mcard,.cp-stk-mini,.cp-chip-link,.cp-heat-fill{transition:none}'
    + '.cp-stk-mini:hover{transform:none}'
    + '}',
].join('\n');

export function ensureConceptCss(doc = typeof document !== 'undefined' ? document : null) {
  if (!doc || !doc.head) return false;
  if (doc.getElementById(CONCEPT_STYLE_ID)) return true;
  const s = doc.createElement('style');
  s.id = CONCEPT_STYLE_ID;
  s.textContent = CONCEPT_CSS;
  doc.head.append(s);
  return true;
}
