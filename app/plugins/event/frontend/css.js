// 事件双模工作台样式（100% themes.css / shell.css 语义变量，零裸 hex / rgb / rgba，import 期零 DOM 副作用）。

export const EVENT_STYLE_ID = 'event-card-css';

export const EVENT_CSS = [
  '.ev-wb{display:flex;flex-direction:column;gap:12px;color:var(--fg);min-width:0}',
  '.ev-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}',
  '.ev-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums}',

  /* ---------------- 顶部双模工作台 Hero 切换条 ---------------- */
  '.ev-hero-wrap{position:relative;min-width:0}',
  '.ev-hero{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;'
    + 'padding:12px 15px;border-radius:var(--radius-lg);'
    + 'background:linear-gradient(125deg,color-mix(in srgb,var(--accent) 8%,var(--card2)),var(--card) 58%);'
    + 'border:var(--border-w) var(--border-style) color-mix(in srgb,var(--accent) 22%,var(--line));'
    + 'box-shadow:var(--shadow-card),var(--card-hairline);min-width:0}',
  '.ev-hero-l{display:flex;align-items:center;gap:10px;flex-wrap:wrap;min-width:0}',
  '.ev-hero-title{font-size:0.96rem;font-weight:700;color:var(--fg-strong);letter-spacing:.01em}',
  '.ev-mode-tabs{display:inline-flex;align-items:center;gap:4px;padding:3px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line)}',
  '.ev-mode-tab{display:inline-flex;align-items:center;gap:6px;border:0;background:transparent;'
    + 'color:var(--dim);padding:5px 13px;border-radius:var(--radius-pill);font-family:inherit;'
    + 'font-size:0.79rem;font-weight:500;cursor:pointer;white-space:nowrap;'
    + 'transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.ev-mode-tab:hover{color:var(--fg-strong)}',
  '.ev-mode-tab.is-active{background:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:600}',
  '.ev-tab-cnt{font-family:var(--font-mono);font-size:0.68rem;padding:0 6px;border-radius:var(--radius-pill);'
    + 'background:var(--card3);color:var(--fg);font-variant-numeric:tabular-nums}',
  '.ev-mode-tab.is-active .ev-tab-cnt{background:color-mix(in srgb,var(--accent-on) 22%,transparent);color:var(--accent-on)}',
  '.ev-hero-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-left:auto}',
  '.ev-hero-pill{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line);font-size:0.72rem;color:var(--dim);'
    + 'font-variant-numeric:tabular-nums;white-space:nowrap}',
  '.ev-hero-pill b{color:var(--fg-strong);font-weight:600}',
  '.ev-hero-pill.is-warn{border-color:color-mix(in srgb,var(--warn) 44%,var(--line));'
    + 'background:var(--warn-bg);color:var(--warn-ink)}',

  /* ---------------- 最右上方自动抓取设置按钮与浮层 ---------------- */
  '.ev-sched-btn{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line);background:var(--card2);color:var(--fg);font-family:inherit;'
    + 'font-size:0.72rem;font-weight:500;cursor:pointer;white-space:nowrap;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}',
  '.ev-sched-btn:hover{border-color:var(--accent);color:var(--fg-strong);background:var(--card3)}',
  '.ev-sched-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}',
  '.ev-sched-btn:active{transform:scale(.98)}',
  '.ev-sched-btn.is-on{border-color:color-mix(in srgb,var(--down) 42%,var(--line));background:var(--down-bg);color:var(--down-ink)}',
  '.ev-sched-btn.is-warn{border-color:color-mix(in srgb,var(--warn) 48%,var(--line));background:var(--warn-bg);color:var(--warn-ink)}',
  '.ev-sched-btn.is-open{border-color:var(--accent);box-shadow:var(--focus-ring)}',
  '.ev-sched-dot{width:6px;height:6px;border-radius:50%;flex:0 0 auto;background:var(--dim)}',
  '.ev-sched-btn.is-on .ev-sched-dot{background:var(--down-solid)}',
  '.ev-sched-btn.is-warn .ev-sched-dot{background:var(--warn-solid)}',
  '.ev-sched-gear{font-size:0.76rem;opacity:.85}',

  '.ev-sched-pop{position:absolute;top:calc(100% + 6px);right:0;z-index:180;'
    + 'width:min(368px,calc(100vw - 32px));display:flex;flex-direction:column;gap:10px;padding:13px 15px;'
    + 'border-radius:var(--radius-lg);background:color-mix(in srgb,var(--card) 95%,transparent);'
    + 'backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);'
    + 'border:var(--border-w) var(--border-style) color-mix(in srgb,var(--accent) 28%,var(--line));'
    + 'box-shadow:var(--shadow-pop),var(--card-hairline);color:var(--fg)}',
  '.ev-sched-hd{display:flex;align-items:center;gap:8px}',
  '.ev-sched-title{font-size:0.84rem;font-weight:700;color:var(--fg-strong)}',
  '.ev-sched-phase{margin-left:auto;padding:1px 8px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line-soft);font-size:0.67rem;color:var(--dim);white-space:nowrap}',
  '.ev-sched-x{width:24px;height:24px;display:inline-flex;align-items:center;justify-content:center;'
    + 'border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);'
    + 'font-size:0.9rem;line-height:1;cursor:pointer;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.ev-sched-x:hover{border-color:var(--accent);color:var(--fg-strong);background:var(--card3)}',
  '.ev-sched-x:focus-visible{outline:2px solid var(--accent);outline-offset:1px}',
  '.ev-sched-row{display:flex;align-items:center;justify-content:space-between;gap:10px;'
    + 'padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}',
  '.ev-sched-lbl{display:flex;flex-direction:column;gap:2px;min-width:0}',
  '.ev-sched-lbl b{font-size:0.76rem;color:var(--fg-strong);font-weight:600}',
  '.ev-sched-lbl small{font-size:0.67rem;color:var(--dim);line-height:1.45}',
  '.ev-sched-sec{display:flex;flex-direction:column;gap:6px;padding:8px 10px;border-radius:var(--radius-sm);'
    + 'background:var(--card2);border:1px solid var(--line-soft);'
    + 'transition:opacity var(--fx-fast) var(--ease-standard)}',
  '.ev-sched-sec.is-dim{opacity:.55}',
  '.ev-sched-sec-hd{display:flex;align-items:baseline;justify-content:space-between;gap:8px;font-size:0.74rem;font-weight:600;color:var(--fg-strong)}',
  '.ev-sched-sec-hd small{font-size:0.66rem;font-weight:400;color:var(--dim)}',
  '.ev-sched-presets{display:flex;align-items:center;gap:5px;flex-wrap:wrap}',
  '.ev-sched-chip{padding:2px 8px;border-radius:var(--radius-pill);border:1px solid var(--line);'
    + 'background:var(--card);color:var(--dim);font-family:inherit;font-size:0.69rem;cursor:pointer;white-space:nowrap;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}',
  '.ev-sched-chip:hover{border-color:var(--accent);color:var(--fg-strong);background:var(--card3)}',
  '.ev-sched-chip:focus-visible{outline:2px solid var(--accent);outline-offset:1px}',
  '.ev-sched-chip:active{transform:scale(.97)}',
  '.ev-sched-chip.is-active{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink);font-weight:600}',
  '.ev-sched-inp-row{display:flex;align-items:center;gap:8px}',
  '.ev-sched-inp{width:82px;padding:4px 8px;border-radius:var(--radius-sm);border:1px solid var(--line);'
    + 'background:var(--card);color:var(--fg-strong);font-family:var(--font-mono);font-size:0.75rem;'
    + 'font-variant-numeric:tabular-nums;outline:none}',
  '.ev-sched-inp:focus{border-color:var(--accent);box-shadow:var(--focus-ring)}',
  '.ev-sched-unit{font-size:0.67rem;color:var(--dim);line-height:1.4}',
  '.ev-sched-status{font-size:0.69rem;color:var(--dim);font-variant-numeric:tabular-nums;line-height:1.45}',
  '.ev-sched-err{padding:5px 8px;border-radius:var(--radius-sm);background:var(--warn-bg);color:var(--warn-ink);'
    + 'border:1px solid color-mix(in srgb,var(--warn) 40%,transparent);font-size:0.69rem;line-height:1.45}',
  '.ev-sched-foot{display:flex;align-items:center;justify-content:flex-end;gap:8px;padding-top:4px;border-top:1px solid var(--line-soft)}',

  /* ---------------- 通用控件与筛选条 ---------------- */
  '.ev-bar-wrap{position:relative;min-width:0}',
  '.ev-nb-btn.is-warn{border-color:color-mix(in srgb,var(--warn) 48%,var(--line));background:var(--warn-bg);color:var(--warn-ink)}',
  '.ev-nb-btn.is-open{border-color:var(--accent);box-shadow:var(--focus-ring)}',
  '.ev-nb-ops{display:flex;align-items:center;gap:6px;flex-wrap:wrap}',
  '.ev-nb-global{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;'
    + 'padding-top:6px;border-top:1px solid var(--line-soft);font-size:0.68rem;color:var(--dim)}',
  '.ev-bar{display:flex;flex-direction:column;gap:9px;padding:11px 14px;border-radius:var(--radius-md);'
    + 'background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);min-width:0}',
  '.ev-bar-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}',
  '.ev-bar-grow{display:flex;align-items:center;gap:8px;flex-wrap:wrap;flex:1 1 auto;min-width:0}',
  '.ev-spacer{flex:1 1 auto}',
  '.ev-date-nav{display:inline-flex;align-items:center;gap:3px;padding:2px 6px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line)}',
  '.ev-date-nav b{font-size:0.78rem;color:var(--fg-strong);font-weight:600;padding:0 4px;white-space:nowrap}',
  '.ev-icon-btn{border:0;background:transparent;color:var(--dim);cursor:pointer;font-size:0.9rem;'
    + 'line-height:1;padding:2px 6px;border-radius:var(--radius-sm)}',
  '.ev-icon-btn:hover:not(:disabled){color:var(--fg-strong);background:var(--card3)}',
  '.ev-icon-btn:disabled{opacity:.32;cursor:not-allowed}',
  '.ev-latest-tag{font-size:0.64rem;padding:0 5px;border-radius:var(--radius-pill);'
    + 'background:var(--accent-bg);color:var(--accent-ink);font-weight:600}',

  '.ev-asof{display:inline-flex;align-items:center;gap:6px;padding:3px 9px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid var(--line-soft);font-size:0.72rem;color:var(--dim)}',
  '.ev-asof b{color:var(--fg-strong);font-family:var(--font-num);font-variant-numeric:tabular-nums}',
  '.ev-asof.is-stale{border-color:color-mix(in srgb,var(--warn) 44%,var(--line));background:var(--warn-bg);color:var(--warn-ink)}',
  '.ev-asof.is-stale b{color:var(--warn-ink)}',

  '.ev-btn{display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line);background:var(--card2);color:var(--fg);font-family:inherit;'
    + 'font-size:0.73rem;font-weight:500;cursor:pointer;white-space:nowrap;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}',
  '.ev-btn:hover:not(:disabled){border-color:var(--accent);color:var(--fg-strong);background:var(--card3)}',
  '.ev-btn:disabled{opacity:.5;cursor:not-allowed}',
  '.ev-btn.is-on{border-color:color-mix(in srgb,var(--down) 42%,var(--line));'
    + 'background:var(--down-bg);color:var(--down-ink)}',
  '.ev-btn.is-primary{border-color:color-mix(in srgb,var(--accent) 44%,var(--line));'
    + 'background:var(--accent-bg);color:var(--accent-ink);font-weight:600}',

  '.ev-pulse-dot{position:relative;width:7px;height:7px;border-radius:50%;flex:0 0 auto;background:var(--dim)}',
  '.ev-btn.is-on .ev-pulse-dot{background:var(--down-solid)}',
  '.ev-btn.is-on .ev-pulse-dot::after{content:"";position:absolute;inset:-3px;border-radius:50%;'
    + 'border:1.5px solid var(--down-solid);opacity:0;animation:evPulseRing 2.2s var(--ease-out) infinite}',
  '@keyframes evPulseRing{0%{transform:scale(.75);opacity:.72}70%{transform:scale(1.85);opacity:0}100%{transform:scale(1.85);opacity:0}}',

  '.ev-search{display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line);background:var(--card2);min-width:190px}',
  '.ev-search:focus-within{border-color:var(--accent)}',
  '.ev-search input{border:0;background:transparent;color:var(--fg);font-family:inherit;font-size:0.74rem;'
    + 'outline:none;width:168px;min-width:0}',
  '.ev-search input::placeholder{color:var(--dim)}',
  '.ev-search-clr{border:0;background:transparent;color:var(--dim);cursor:pointer;font-size:0.86rem;line-height:1;padding:0 2px}',
  '.ev-search-clr:hover{color:var(--fg-strong)}',

  '.ev-chips{display:flex;align-items:center;gap:6px;flex-wrap:wrap}',
  '.ev-chip{display:inline-flex;align-items:center;gap:5px;padding:3px 11px;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);font-family:inherit;'
    + 'font-size:0.74rem;font-weight:500;cursor:pointer;white-space:nowrap;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}',
  '.ev-chip b{font-family:var(--font-num);font-variant-numeric:tabular-nums;font-weight:600;color:var(--fg)}',
  '.ev-chip:hover:not(:disabled){color:var(--fg-strong);border-color:var(--line);background:var(--card3)}',
  '.ev-chip.is-active{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink);font-weight:600}',
  '.ev-chip.is-active b{color:var(--accent-ink)}',
  '.ev-chip:disabled{opacity:.48;cursor:not-allowed}',
  '.ev-chip-na{font-size:0.65rem;color:var(--warn-ink)}',
  '.ev-bar-summary{margin-left:auto;font-size:0.71rem;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap}',

  /* ---------------- Tab 1：今日快讯实时垂直时间轨 ---------------- */
  '.ev-nrail{position:relative;display:flex;flex-direction:column;gap:10px;padding-left:2px}',
  '.ev-nitem{position:relative;display:grid;grid-template-columns:68px minmax(0,1fr);gap:10px;align-items:stretch}',
  '.ev-ntime-col{position:relative;display:flex;align-items:flex-start;justify-content:flex-end;gap:8px;padding-top:11px}',
  '.ev-ntime-col::before{content:"";position:absolute;right:4px;top:0;bottom:-10px;width:2px;'
    + 'background:linear-gradient(180deg,var(--line),color-mix(in srgb,var(--line) 45%,transparent))}',
  '.ev-nitem:last-child .ev-ntime-col::before{bottom:12px}',
  '.ev-ntime{font-family:var(--font-mono);font-size:0.74rem;font-weight:600;color:var(--dim);'
    + 'font-variant-numeric:tabular-nums;line-height:1.2}',
  '.ev-nitem.is-high .ev-ntime,.ev-nitem.is-mine .ev-ntime{color:var(--fg-strong)}',
  '.ev-ndot{position:relative;z-index:1;width:10px;height:10px;margin-top:2px;border-radius:50%;flex:0 0 auto;'
    + 'background:var(--card);border:2px solid var(--dim);box-sizing:border-box}',
  '.ev-ndot.is-s3{border-color:var(--up-solid);background:var(--up-solid);box-shadow:0 0 0 3px var(--up-bg)}',
  '.ev-ndot.is-s2{border-color:var(--accent);background:var(--accent-bg)}',
  '.ev-ndot.is-u1{border-color:var(--accent);background:var(--accent)}',
  '.ev-ndot.is-mine{border-color:var(--warn-solid);background:var(--warn-solid);box-shadow:0 0 0 3px var(--warn-bg)}',

  '.ev-ncard{position:relative;display:flex;flex-direction:column;gap:7px;padding:10px 13px;'
    + 'border-radius:var(--radius-md);background:var(--card);'
    + 'border:var(--border-w) var(--border-style) var(--border-color);cursor:pointer;min-width:0}',
  '.ev-ncard.is-mine{border-left:3px solid var(--accent);'
    + 'background:linear-gradient(125deg,color-mix(in srgb,var(--accent) 7%,var(--card)),var(--card) 56%)}',
  '.ev-ncard.is-s3:not(.is-mine){border-left:3px solid var(--up);'
    + 'background:linear-gradient(125deg,color-mix(in srgb,var(--up) 6%,var(--card)),var(--card) 56%)}',
  '.ev-ncard-top{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0}',

  '.ev-imp{display:inline-flex;align-items:center;gap:3px;padding:1px 7px;border-radius:var(--radius-pill);'
    + 'font-size:0.67rem;font-weight:600;white-space:nowrap;border:1px solid transparent}',
  '.ev-imp.is-s3{background:var(--up-bg);color:var(--up-ink);border-color:color-mix(in srgb,var(--up) 36%,transparent)}',
  '.ev-imp.is-s2{background:var(--warn-bg);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn) 38%,transparent)}',
  '.ev-imp.is-s1{background:var(--card2);color:var(--dim);border-color:var(--line-soft);font-weight:500}',
  '.ev-imp.is-noise{background:var(--card2);color:var(--dim);border-color:var(--line-soft);border-style:dashed;font-weight:400;opacity:.78}',
  '.ev-ncard.is-noise{opacity:.68}',
  '.ev-ncard.is-noise:hover{opacity:.95}',
  '.ev-clean-badge{display:inline-flex;align-items:center;padding:2px 8px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px dashed var(--line);font-size:0.69rem;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap}',

  '.ev-ubadge{display:inline-flex;align-items:center;padding:1px 7px;border-radius:var(--radius-pill);'
    + 'font-size:0.66rem;font-weight:600;white-space:nowrap}',
  '.ev-ubadge.is-u1{background:var(--accent-bg);color:var(--accent-ink)}',
  '.ev-ubadge.is-u2{background:var(--down-bg);color:var(--down-ink)}',
  '.ev-ubadge.is-u3{background:var(--card2);color:var(--fg)}',
  '.ev-ubadge.is-dim{background:var(--card2);color:var(--dim)}',
  '.ev-mine-tag{display:inline-flex;align-items:center;padding:1px 7px;border-radius:var(--radius-pill);'
    + 'background:var(--accent-bg);color:var(--accent-ink);font-size:0.66rem;font-weight:600}',
  '.ev-src-tag{margin-left:auto;display:inline-flex;align-items:center;gap:4px;font-size:0.69rem;color:var(--dim);white-space:nowrap}',
  '.ev-lv-tag{padding:0 5px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);'
    + 'font-size:0.64rem;color:var(--fg-strong);font-weight:600}',
  '.ev-exp-cue{font-size:0.68rem;color:var(--dim);padding-left:4px}',

  '.ev-ntitle{font-size:0.86rem;font-weight:600;color:var(--fg-strong);line-height:1.5;word-break:break-word}',
  '.ev-ncard.is-s1 .ev-ntitle{font-weight:500;color:var(--fg)}',
  '.ev-nsnip{font-size:0.75rem;color:var(--dim);line-height:1.55;display:-webkit-box;-webkit-line-clamp:2;'
    + '-webkit-box-orient:vertical;overflow:hidden;word-break:break-word}',
  '.ev-stk-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}',
  '.ev-stk-pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:var(--radius-pill);'
    + 'background:var(--card2);border:1px solid color-mix(in srgb,var(--accent) 32%,var(--line));'
    + 'color:var(--fg-strong);font-size:0.71rem;font-weight:600;cursor:pointer;white-space:nowrap;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}',
  '.ev-stk-pill:hover{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink)}',
  '.ev-stk-pill small{font-family:var(--font-mono);color:var(--dim);font-weight:400;font-size:0.67rem}',
  '.ev-stk-pill.is-plain{cursor:default;border-style:dashed;border-color:var(--line);color:var(--dim)}',
  '.ev-stk-pill.is-plain:hover{background:var(--card2);color:var(--dim);border-color:var(--line)}',

  '.ev-ndetail{margin-top:4px;padding:9px 11px;border-radius:var(--radius-sm);background:var(--card2);'
    + 'border:1px solid var(--line-soft);display:flex;flex-direction:column;gap:6px}',
  '.ev-ndetail[hidden]{display:none}',
  '.ev-ndetail-body{font-size:0.77rem;line-height:1.72;color:var(--fg);white-space:pre-wrap;word-break:break-word}',
  '.ev-ndetail-foot{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;'
    + 'padding-top:4px;border-top:1px solid var(--line-soft);font-size:0.7rem;color:var(--dim)}',
  '.ev-ndetail-foot a{color:var(--accent);text-decoration:none;font-weight:600}',
  '.ev-ndetail-foot a:hover{text-decoration:underline}',

  '.ev-ingest-note{font-size:0.7rem;color:var(--dim);white-space:nowrap}',
  '.ev-ingest-note.is-warn{color:var(--warn-ink)}',

  /* ---------------- 快讯居中玻璃阅读卡片（Modal Card） ---------------- */
  '.ev-modal-scrim{position:fixed;inset:0;z-index:1200;display:flex;align-items:center;justify-content:center;'
    + 'padding:24px;background:color-mix(in srgb,var(--bg) 72%,transparent);'
    + 'backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur)}',
  '.ev-modal-card{position:relative;width:min(680px,100%);max-height:min(82vh,720px);'
    + 'display:flex;flex-direction:column;gap:12px;padding:20px 22px;border-radius:var(--radius-lg);'
    + 'background:color-mix(in srgb,var(--card) 92%,transparent);'
    + 'backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);'
    + 'border:var(--border-w) var(--border-style) color-mix(in srgb,var(--accent) 26%,var(--line));'
    + 'box-shadow:var(--shadow-pop),var(--card-hairline);color:var(--fg);overflow:hidden}',
  '.ev-modal-hd{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding-right:36px}',
  '.ev-modal-time{font-family:var(--font-mono);font-size:0.73rem;color:var(--dim);font-variant-numeric:tabular-nums}',
  '.ev-modal-close{position:absolute;top:14px;right:14px;width:28px;height:28px;'
    + 'display:inline-flex;align-items:center;justify-content:center;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:1rem;line-height:1;cursor:pointer;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}',
  '.ev-modal-close:hover{border-color:var(--accent);color:var(--fg-strong);background:var(--card3)}',
  '.ev-modal-title{font-size:1.02rem;font-weight:700;color:var(--fg-strong);line-height:1.55;word-break:break-word}',
  '.ev-modal-body{flex:1 1 auto;overflow-y:auto;padding:12px 14px;border-radius:var(--radius-sm);'
    + 'background:var(--card2);border:1px solid var(--line-soft);font-size:0.84rem;line-height:1.82;'
    + 'color:var(--fg);white-space:pre-wrap;word-break:break-word}',
  '.ev-modal-foot{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;'
    + 'padding-top:8px;border-top:1px solid var(--line-soft);font-size:0.72rem;color:var(--dim)}',
  '.ev-modal-foot a{color:var(--accent);text-decoration:none;font-weight:600}',
  '.ev-modal-foot a:hover{text-decoration:underline}',
  '.ev-modal-merged{display:flex;flex-direction:column;gap:6px;padding:9px 11px;border-radius:var(--radius-sm);'
    + 'background:var(--card2);border:1px solid var(--line-soft)}',
  '.ev-merged-hd{font-size:0.71rem;font-weight:600;color:var(--dim)}',
  '.ev-merged-list{display:flex;flex-direction:column;gap:5px;max-height:132px;overflow-y:auto}',
  '.ev-merged-row{display:grid;grid-template-columns:72px 46px minmax(0,1fr) auto;gap:8px;align-items:baseline;'
    + 'font-size:0.72rem;color:var(--fg);padding:2px 0;border-bottom:1px dashed var(--line-soft)}',
  '.ev-merged-row:last-child{border-bottom:0}',
  '.ev-merged-row.is-cur{color:var(--fg-strong);font-weight:600}',
  '.ev-merged-t{font-family:var(--font-mono);font-size:0.68rem;color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap}',
  '.ev-merged-src{font-size:0.68rem;color:var(--dim);white-space:nowrap}',
  '.ev-merged-ttl{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
  '.ev-merged-row a{color:var(--accent);text-decoration:none;font-size:0.69rem;white-space:nowrap}',
  '.ev-merged-row a:hover{text-decoration:underline}',

  '.ev-more-wrap{display:flex;align-items:center;justify-content:center;gap:10px;padding:6px 0}',
  '.ev-state-card{display:flex;flex-direction:column;align-items:flex-start;gap:8px;padding:18px 20px;'
    + 'border-radius:var(--radius-md);background:var(--card);border:1px solid var(--line)}',
  '.ev-state-title{font-size:0.88rem;font-weight:700;color:var(--fg-strong)}',
  '.ev-state-desc{font-size:0.76rem;color:var(--dim);line-height:1.6;word-break:break-word}',
  '.ev-state-acts{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:2px}',

  /* ---------------- Tab 2：事件时间轴 ---------------- */
  '.ev-tl-grid{display:grid;grid-template-columns:280px minmax(0,1fr);gap:14px;align-items:start}',
  '.ev-tl-side{display:flex;flex-direction:column;gap:8px;padding:10px;border-radius:var(--radius-md);'
    + 'background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);min-width:0}',
  '.ev-tl-sec-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:2px 4px;'
    + 'font-size:0.73rem;color:var(--dim)}',
  '.ev-tl-sec-hd b{color:var(--fg-strong);font-size:0.78rem}',
  '.ev-items{display:flex;flex-direction:column;gap:6px}',
  '.ev-item{display:flex;flex-direction:column;gap:4px;width:100%;text-align:left;font-family:inherit;cursor:pointer;'
    + 'background:var(--card2);color:var(--fg);border:1px solid var(--line-soft);border-left:3px solid transparent;'
    + 'border-radius:var(--radius-sm);padding:8px 10px;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}',
  '.ev-item:hover{background:var(--card3);border-color:var(--line)}',
  '.ev-item.on{background:color-mix(in srgb,var(--accent-bg) 72%,var(--card2));'
    + 'border-color:color-mix(in srgb,var(--accent) 45%,var(--line));border-left-color:var(--accent)}',
  '.ev-item.quiet{opacity:.62}',
  '.ev-item.quiet.on{opacity:.95}',
  '.ev-item-top{display:flex;align-items:flex-start;justify-content:space-between;gap:6px}',
  '.ev-item-name{font-size:0.79rem;font-weight:600;color:var(--fg-strong);line-height:1.38}',
  '.ev-item-sub{font-size:0.68rem;color:var(--dim);font-variant-numeric:tabular-nums;line-height:1.45}',

  '.ev-sdot{flex:0 0 auto;width:8px;height:8px;margin-top:4px;border-radius:50%;'
    + 'border:1.5px solid var(--dim);background:transparent;box-sizing:border-box}',
  '.ev-sdot.s-ferment{background:var(--up-solid);border-color:var(--up-solid);box-shadow:0 0 0 2px var(--up-bg)}',
  '.ev-sdot.s-watch{background:var(--warn-solid);border-color:var(--warn-solid);box-shadow:0 0 0 2px var(--warn-bg)}',
  '.ev-sdot.s-landed{background:var(--down-solid);border-color:var(--down-solid)}',
  '.ev-sdot.s-faded{background:transparent;border-color:var(--dim);border-style:dashed}',

  '.ev-st-pill{display:inline-flex;align-items:center;gap:5px;padding:1px 8px;border-radius:var(--radius-pill);'
    + 'font-size:0.68rem;font-weight:600;white-space:nowrap}',
  '.ev-st-pill.s-ferment{background:var(--up-bg);color:var(--up-ink)}',
  '.ev-st-pill.s-watch{background:var(--warn-bg);color:var(--warn-ink)}',
  '.ev-st-pill.s-landed{background:var(--down-bg);color:var(--down-ink)}',
  '.ev-st-pill.s-faded{background:var(--card2);color:var(--dim);border:1px solid var(--line)}',

  '.ev-quiet-fold{margin-top:4px;padding-top:6px;border-top:1px dashed var(--line);display:flex;flex-direction:column;gap:6px}',
  '.ev-quiet-btn{display:flex;align-items:center;justify-content:space-between;gap:6px;width:100%;'
    + 'padding:6px 9px;border-radius:var(--radius-sm);border:1px solid var(--line-soft);'
    + 'background:var(--card2);color:var(--dim);font-family:inherit;font-size:0.71rem;cursor:pointer}',
  '.ev-quiet-btn:hover{color:var(--fg-strong);border-color:var(--line)}',
  '.ev-quiet-body[hidden]{display:none}',
  '.ev-quiet-body{display:flex;flex-direction:column;gap:5px}',
  '.ev-legend{margin-top:4px;padding:8px 6px 2px;border-top:1px solid var(--line-soft);'
    + 'color:var(--dim);font-size:0.66rem;line-height:1.75}',
  '.ev-legend-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}',
  '.ev-legend i{display:inline-block;vertical-align:middle;margin-right:4px;margin-top:0}',

  '.ev-tl-main{display:flex;flex-direction:column;gap:12px;padding:14px 16px;border-radius:var(--radius-md);'
    + 'background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);min-width:0}',
  '.ev-head{display:flex;flex-direction:column;gap:8px;padding-bottom:12px;border-bottom:1px solid var(--line-soft)}',
  '.ev-head-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}',
  '.ev-name{font-size:1.05rem;font-weight:700;color:var(--fg-strong)}',
  '.ev-topic{display:inline-flex;align-items:center;padding:1px 8px;border-radius:var(--radius-pill);'
    + 'border:1px solid var(--line);background:var(--card2);color:var(--dim);font-size:0.69rem}',
  '.ev-meta{color:var(--dim);font-size:0.75rem;font-variant-numeric:tabular-nums;line-height:1.65}',
  '.ev-concl{padding:9px 12px;border-radius:var(--radius-sm);background:var(--card2);'
    + 'border-left:3px solid var(--accent);font-size:0.79rem;line-height:1.65;color:var(--fg-strong)}',
  '.ev-warn{padding:6px 10px;border-radius:var(--radius-sm);background:var(--warn-bg);color:var(--warn-ink);'
    + 'border:1px solid color-mix(in srgb,var(--warn) 38%,transparent);font-size:0.71rem;line-height:1.55}',

  '.ev-flow{display:flex;flex-direction:column;padding:2px 0}',
  '.ev-gap{display:grid;grid-template-columns:18px 98px minmax(0,1fr);gap:10px;min-height:28px;align-items:center}',
  '.ev-gap-line{justify-self:center;width:2px;height:100%;background:var(--line)}',
  '.ev-gap-txt{grid-column:3;display:inline-flex;align-items:center;width:fit-content;padding:1px 8px;'
    + 'border-radius:var(--radius-pill);background:var(--card2);border:1px solid var(--line-soft);'
    + 'color:var(--dim);font-size:0.67rem;font-variant-numeric:tabular-nums}',

  '.ev-node{display:grid;grid-template-columns:18px 98px minmax(0,1fr);gap:10px;align-items:start;'
    + 'cursor:pointer;border-radius:var(--radius-sm);padding:8px 10px;background:var(--card2);'
    + 'border:1px solid var(--line-soft);'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}',
  '.ev-node:hover{background:var(--card3);border-color:var(--line)}',
  '.ev-node.on{border-color:color-mix(in srgb,var(--accent) 48%,var(--line));'
    + 'background:color-mix(in srgb,var(--accent-bg) 52%,var(--card2))}',
  '.ev-node:focus-visible{outline:1.5px solid var(--accent);outline-offset:1px}',
  '.ev-dot{justify-self:center;width:10px;height:10px;margin-top:4px;border-radius:50%;'
    + 'box-sizing:border-box;border:1.5px solid var(--fg-strong)}',
  '.ev-dot.t-policy{background:var(--fg-strong)}',
  '.ev-dot.t-industry{background:linear-gradient(90deg,var(--fg-strong) 0 50%,transparent 50% 100%)}',
  '.ev-dot.t-company{background:transparent}',
  '.ev-dot.t-market{width:7px;height:7px;margin-top:6px;background:var(--dim);border-color:var(--dim)}',
  '.ev-dot.t-unknown{background:transparent;border-style:dashed;border-color:var(--dim)}',
  '.ev-date{color:var(--fg-strong);font-family:var(--font-mono);font-size:0.73rem;font-variant-numeric:tabular-nums;'
    + 'line-height:1.55;white-space:nowrap;display:inline-flex;align-items:center;gap:4px}',
  '.ev-date .m{padding:0 4px;border:1px solid color-mix(in srgb,var(--warn) 44%,var(--line));'
    + 'background:var(--warn-bg);color:var(--warn-ink);border-radius:var(--radius-sm);font-size:0.62rem;font-weight:600}',
  '.ev-ti{display:flex;align-items:baseline;gap:7px;min-width:0;flex-wrap:wrap}',
  '.ev-ty{flex:0 0 auto;padding:0 6px;border-radius:var(--radius-sm);background:var(--card);'
    + 'border:1px solid var(--line-soft);color:var(--dim);font-size:0.66rem}',
  '.ev-title{color:var(--fg);font-size:0.81rem;line-height:1.5;word-break:break-word}',
  '.ev-node.on .ev-title{color:var(--fg-strong);font-weight:600}',

  '.ev-detail{margin:4px 0 4px 28px;padding:10px 12px;border-left:2px solid var(--accent);'
    + 'background:var(--card2);border-radius:0 var(--radius-sm) var(--radius-sm) 0;'
    + 'border-top:1px solid var(--line-soft);border-right:1px solid var(--line-soft);border-bottom:1px solid var(--line-soft)}',
  '.ev-detail[hidden]{display:none}',
  '.ev-detail .row{display:grid;grid-template-columns:56px minmax(0,1fr);gap:8px;font-size:0.75rem;line-height:1.68;padding:2px 0}',
  '.ev-detail .k{color:var(--dim);font-weight:500}',
  '.ev-detail .v{color:var(--fg);word-break:break-word}',
  '.ev-detail .v.tgt{display:flex;flex-wrap:wrap;gap:6px}',
  '.ev-foot{padding-top:10px;border-top:1px solid var(--line-soft);color:var(--dim);font-size:0.68rem;line-height:1.7}',
  '.ev-cp-link{display:inline-flex;align-items:center;gap:4px;margin-left:auto;padding:2px 9px;border-radius:var(--radius-pill);'
    + 'border:1px solid color-mix(in srgb,var(--accent) 44%,var(--line));background:var(--accent-bg);color:var(--accent-ink);'
    + 'font-size:0.7rem;font-weight:600;cursor:pointer;font-family:inherit;white-space:nowrap}',
  '.ev-cp-link:hover{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 22%,var(--card))}',
  '.ev-empty{padding:24px 10px;color:var(--dim);font-size:0.78rem;line-height:1.75;word-break:break-word}',
  '.ev-empty.is-compact{padding:10px 4px}',

  /* ---------------- 响应式与动效降级 ---------------- */
  '@media (max-width:920px){.ev-tl-grid{grid-template-columns:1fr}}',
  '@media (max-width:640px){.ev-nitem{grid-template-columns:54px minmax(0,1fr);gap:8px}'
    + '.ev-node,.ev-gap{grid-template-columns:16px 82px minmax(0,1fr);gap:7px}.ev-detail{margin-left:18px}}',
  'html[data-userfx="off"] .ev-pulse-dot::after{animation:none;opacity:0}',
  'html[data-userfx="off"] .ev-mode-tab,html[data-userfx="off"] .ev-btn,html[data-userfx="off"] .ev-chip,'
    + 'html[data-userfx="off"] .ev-stk-pill,html[data-userfx="off"] .ev-item,html[data-userfx="off"] .ev-node,'
    + 'html[data-userfx="off"] .ev-modal-close,html[data-userfx="off"] .ev-sched-btn,html[data-userfx="off"] .ev-sched-chip,'
    + 'html[data-userfx="off"] .ev-sched-x,html[data-userfx="off"] .ev-sched-sec{transition:none}',
  '@media (prefers-reduced-motion:reduce){.ev-pulse-dot::after{animation:none;opacity:0}'
    + '.ev-mode-tab,.ev-btn,.ev-chip,.ev-stk-pill,.ev-item,.ev-node,.ev-modal-close,.ev-sched-btn,.ev-sched-chip,.ev-sched-x,.ev-sched-sec{transition:none}}',
].join('\n');

export function ensureEventCss(doc = typeof document !== 'undefined' ? document : null) {
  if (!doc || !doc.head) return false;
  if (doc.getElementById(EVENT_STYLE_ID)) return true;
  const st = doc.createElement('style');
  st.id = EVENT_STYLE_ID;
  st.textContent = EVENT_CSS;
  doc.head.append(st);
  return true;
}
