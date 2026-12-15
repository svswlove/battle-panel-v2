// 情绪温度计 · 样式定义与按需注入（100% themes.css 语义变量，零裸色值，import 期零 DOM 副作用）

export const STYLE_ID = 'thm-card-css';

export const CSS = [
  '.thm-root{display:flex;flex-direction:column;gap:12px;min-width:0;color:var(--fg);font-size:0.78rem;font-family:var(--font-ui)}',
  '.thm-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}',
  '.thm-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums}',
  '.thm-up{color:var(--up)}',
  '.thm-down{color:var(--down)}',
  '.thm-miss{color:var(--warn-ink,var(--warn))}',

  // ---------------- 顶栏 ----------------
  '.thm-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 12px;border-radius:var(--radius-md);'
    + 'background-color:var(--card);border:var(--border-w) var(--border-style) var(--border-color);'
    + 'box-shadow:var(--shadow-card),var(--card-hairline);font-size:0.73rem;color:var(--dim)}',
  '.thm-bar-stamp{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap}',
  '.thm-bar-stamp b{color:var(--fg-strong);font-weight:700;font-variant-numeric:tabular-nums}',
  '.thm-live-stamp{display:inline-flex;align-items:center;gap:5px}',
  '.thm-live-dot{display:inline-block;width:6px;height:6px;border-radius:50%;background-color:var(--up);flex:0 0 auto}',
  '.thm-pill{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:var(--radius-pill);'
    + 'font-size:0.68rem;font-weight:600;border:1px solid var(--line);background-color:var(--card2);color:var(--fg);white-space:nowrap}',
  '.thm-pill.is-accent{background-color:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent) 36%,transparent)}',
  '.thm-pill.is-warn{background-color:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn) 42%,transparent)}',
  '.thm-pill.is-danger{background-color:var(--danger-bg);color:var(--danger-ink,var(--danger));border-color:color-mix(in srgb,var(--danger) 42%,transparent)}',
  '.thm-grow{margin-left:auto}',
  '.thm-btn{display:inline-flex;align-items:center;gap:5px;border:1px solid color-mix(in srgb,var(--accent) 42%,var(--line));'
    + 'background-color:var(--accent-bg);color:var(--accent-ink,var(--accent));border-radius:var(--radius-pill);'
    + 'padding:4px 13px;font-size:0.72rem;font-weight:600;font-family:inherit;cursor:pointer;'
    + 'transition:border-color var(--fx-fast) var(--ease-standard),background-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}',
  '.thm-btn:hover{border-color:var(--accent);background-color:color-mix(in srgb,var(--accent) 22%,transparent)}',
  '.thm-btn:focus-visible{outline:none;box-shadow:var(--focus-ring)}',
  '.thm-btn:active{transform:scale(.97)}',
  '.thm-btn:disabled{opacity:.58;cursor:not-allowed;transform:none}',
  '.thm-btn.is-ghost{border-color:var(--line);background-color:var(--card2);color:var(--fg)}',
  '.thm-btn.is-ghost:hover:not(:disabled){border-color:color-mix(in srgb,var(--accent) 52%,var(--line));background-color:var(--card3)}',
  '.thm-guide-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:8px 12px;'
    + 'border-radius:var(--radius-md);background-color:var(--warn-bg);'
    + 'border:1px solid color-mix(in srgb,var(--warn) 38%,var(--line));font-size:0.72rem;color:var(--fg)}',
  '.thm-guide-text{display:flex;align-items:center;gap:6px;flex:1 1 280px;line-height:1.45;color:var(--fg)}',
  '.thm-guide-text b{color:var(--warn-ink,var(--warn));font-weight:700}',

  // ---------------- Hero 舞台：弧形玻璃温度计 + 右侧（合并概览卡 + 信号→动作） ----------------
  '.thm-hero-stage{display:grid;grid-template-columns:minmax(0,1.02fr) minmax(0,1.22fr);gap:12px;align-items:stretch}',
  '.thm-hero{position:relative;display:flex;flex-direction:column;justify-content:space-between;gap:8px;padding:12px 14px;'
    + 'border-radius:var(--radius-lg);background-color:var(--card);'
    + 'border:var(--border-w) var(--border-style) color-mix(in srgb,var(--accent) 22%,var(--line));overflow:hidden;min-width:0}',
  '.thm-hero::before{content:"";position:absolute;inset:0;pointer-events:none;'
    + 'background:radial-gradient(ellipse 80% 58% at 50% 0%,color-mix(in srgb,var(--accent) 12%,transparent),transparent 72%)}',
  '.thm-hero>*{position:relative;z-index:1}',
  '.thm-hero-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}',
  '.thm-hero-title{font-size:0.88rem;font-weight:700;color:var(--fg-strong);letter-spacing:.01em}',
  '.thm-hero-sub{margin-left:auto;font-size:0.68rem;color:var(--dim);font-variant-numeric:tabular-nums}',

  // 弧形玻璃仪表
  '.thm-gauge-wrap{position:relative;display:flex;flex-direction:column;align-items:center;padding:0 4px}',
  '.thm-gauge-svg{width:100%;max-width:316px;height:auto;display:block;overflow:visible}',
  '.thm-gauge-center{position:absolute;left:50%;bottom:14px;transform:translateX(-50%);'
    + 'display:flex;flex-direction:column;align-items:center;gap:3px;text-align:center;pointer-events:none}',
  '.thm-gauge-val-row{display:flex;align-items:baseline;gap:4px;line-height:1}',
  '.thm-gauge-val{font-family:var(--font-num);font-size:2.18rem;font-weight:800;color:var(--fg-strong);'
    + 'letter-spacing:-0.03em;font-variant-numeric:tabular-nums}',
  '.thm-gauge-max{font-size:0.76rem;color:var(--dim);font-weight:600;font-variant-numeric:tabular-nums}',
  '.thm-band{display:inline-flex;align-items:center;gap:5px;font-size:0.76rem;font-weight:700;padding:2px 11px;'
    + 'border-radius:var(--radius-pill);border:1px solid currentColor;letter-spacing:.03em}',
  '.thm-band.ice{color:var(--temp-cool);background-color:color-mix(in srgb,var(--temp-cool) 14%,transparent)}',
  '.thm-band.cold{color:var(--temp-mid);background-color:color-mix(in srgb,var(--temp-mid) 14%,transparent)}',
  '.thm-band.mid{color:var(--temp-warm);background-color:color-mix(in srgb,var(--temp-warm) 14%,transparent)}',
  '.thm-band.warm{color:var(--temp-hot);background-color:color-mix(in srgb,var(--temp-hot) 15%,transparent)}',
  '.thm-band.hot{color:var(--temp-very-hot);background-color:color-mix(in srgb,var(--temp-very-hot) 15%,transparent)}',

  // 五档色温胶囊条 + 较昨日变化
  '.thm-zones{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:5px}',
  '.thm-zone-chip{display:flex;flex-direction:column;align-items:center;gap:1px;padding:3px 4px;'
    + 'border-radius:var(--radius-sm);background-color:var(--card2);border:1px solid var(--line-soft);'
    + 'font-size:0.64rem;color:var(--dim);transition:border-color var(--fx-fast) var(--ease-standard),background-color var(--fx-fast) var(--ease-standard)}',
  '.thm-zone-chip b{font-weight:600;color:var(--fg);font-size:0.69rem}',
  '.thm-zone-chip.is-active{border-color:color-mix(in srgb,var(--accent) 48%,var(--line));background-color:color-mix(in srgb,var(--card3) 70%,var(--card2))}',
  '.thm-zone-chip.is-active b{color:var(--fg-strong)}',
  '.thm-zone-dot{width:14px;height:3px;border-radius:var(--radius-pill);margin-bottom:2px}',
  '.thm-hero-cmp{display:flex;flex-direction:column;gap:5px;padding:7px 10px;border-radius:var(--radius-md);'
    + 'background-color:var(--card2);border:1px solid var(--line-soft)}',
  '.thm-hero-cmp-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:0.66rem;color:var(--dim)}',
  '.thm-hero-cmp-title{font-weight:600;color:var(--fg)}',
  '.thm-hero-cmp-legend{display:inline-flex;align-items:center;gap:10px;font-variant-numeric:tabular-nums}',
  '.thm-cmp-leg{display:inline-flex;align-items:center;gap:4px;color:var(--fg)}',
  '.thm-cmp-leg.is-prev{color:var(--dim);opacity:0.54}',
  '.thm-cmp-sw{display:inline-block;width:12px;height:4px;border-radius:var(--radius-pill)}',
  '.thm-cmp-sw.is-today{height:5px}',
  '.thm-cmp-track{position:relative;height:6px;border-radius:var(--radius-pill);background-color:var(--card3);overflow:hidden}',
  '.thm-cmp-track.is-prev{height:3px;background-color:color-mix(in srgb,var(--line-soft) 32%,transparent);opacity:0.30;transition:opacity var(--fx-fast) var(--ease-out)}',
  '.thm-hero-cmp:hover .thm-cmp-track.is-prev{opacity:0.78}',
  '.thm-cmp-fill{height:100%;border-radius:var(--radius-pill);transition:width var(--fx-base) var(--ease-out)}',
  '.thm-hero-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;'
    + 'padding:7px 10px;border-radius:var(--radius-md);background-color:var(--card2);border:1px solid var(--line-soft);font-size:0.71rem;color:var(--dim)}',
  '.thm-hero-foot b{color:var(--fg-strong);font-weight:600}',
  '.thm-say{min-width:0;line-height:1.45}',
  '.thm-zt-progress{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:6px 10px;border-radius:var(--radius-md);'
    + 'background-color:color-mix(in srgb,var(--accent) 8%,var(--card2));border:1px solid color-mix(in srgb,var(--accent) 28%,var(--line-soft));'
    + 'font-size:0.7rem;color:var(--fg);font-variant-numeric:tabular-nums}',
  '.thm-zt-progress-txt{font-weight:600;color:var(--fg-strong)}',
  '.thm-zt-progress-raw{margin-left:auto;font-size:0.65rem;color:var(--dim)}',

  // 昨涨停溢价伴随条带（简洁单行，不喧宾夺主）
  '.thm-premium-bar{display:flex;align-items:center;justify-content:space-between;gap:10px 16px;flex-wrap:wrap;'
    + 'padding:9px 14px;border-radius:var(--radius-md);background-color:var(--card);'
    + 'border:var(--border-w) var(--border-style) var(--border-color);min-width:0}',
  '.thm-prem-head{display:inline-flex;align-items:center;gap:7px;flex:0 0 auto}',
  '.thm-prem-head b{font-size:0.8rem;font-weight:700;color:var(--fg-strong)}',
  '.thm-prem-metrics{display:flex;align-items:center;gap:8px 18px;flex-wrap:wrap;min-width:0}',
  '.thm-prem-item{display:inline-flex;align-items:baseline;gap:6px;white-space:nowrap;font-variant-numeric:tabular-nums}',
  '.thm-prem-lbl{font-size:0.68rem;color:var(--dim)}',
  '.thm-prem-val{font-family:var(--font-num);font-size:0.84rem;font-weight:700;color:var(--fg-strong)}',
  '.thm-prem-val.thm-up{color:var(--up)}',
  '.thm-prem-val.thm-down{color:var(--down)}',
  '.thm-prem-val.thm-miss{color:var(--warn-ink,var(--warn))}',
  '.thm-promo-sub{font-variant-numeric:tabular-nums;background-color:color-mix(in srgb,var(--card2) 88%,var(--bg))}',

  // Hero 右侧：4 合 1 合并概览卡 + 信号→动作
  '.thm-hero-side{display:flex;flex-direction:column;gap:10px;min-width:0}',
  '.thm-overview{position:relative;display:flex;flex-direction:column;border-radius:var(--radius-lg);'
    + 'background-color:var(--card);border:var(--border-w) var(--border-style) var(--border-color);min-width:0;overflow:hidden}',
  '.thm-overview::before{content:"";position:absolute;inset:0;pointer-events:none;'
    + 'background:radial-gradient(220px circle at 100% 0%,color-mix(in srgb,var(--accent) 9%,transparent),transparent 72%)}',
  '.thm-overview>*{position:relative;z-index:1}',
  '.thm-posture{display:flex;flex-direction:column;gap:5px;padding:10px 13px;border-bottom:1px solid var(--line-soft);min-width:0}',
  '.thm-kpi-strip{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));min-width:0}',
  '.thm-k{position:relative;display:flex;flex-direction:column;justify-content:space-between;gap:5px;padding:10px 12px;min-width:0;overflow:hidden}',
  '.thm-k+.thm-k{border-left:1px solid var(--line-soft)}',
  '.thm-k-t{display:flex;align-items:center;gap:5px;font-size:0.69rem;color:var(--dim);font-weight:500}',
  '.thm-k-t .thm-src{margin-left:auto;font-size:0.62rem;padding:1px 6px;border-radius:var(--radius-pill);'
    + 'background-color:var(--card2);border:1px solid var(--line-soft);color:var(--dim);white-space:nowrap}',
  '.thm-k-v{display:flex;align-items:baseline;gap:5px;flex-wrap:wrap}',
  '.thm-k-v b{font-family:var(--font-num);font-size:1.22rem;line-height:1.15;font-weight:700;'
    + 'color:var(--fg-strong);font-variant-numeric:tabular-nums;letter-spacing:-0.02em}',
  '.thm-k-v span{font-size:0.68rem;color:var(--dim)}',
  '.thm-k-d{font-size:0.65rem;color:var(--dim);font-variant-numeric:tabular-nums;line-height:1.38}',
  '.thm-k-d b{font-weight:600}',
  '.thm-track-stack{display:flex;flex-direction:column;gap:3px;min-width:0}',
  '.thm-mini-track{position:relative;height:6px;border-radius:var(--radius-pill);background-color:var(--card3);overflow:hidden}',
  '.thm-mini-track.is-prev{height:2.5px;background-color:color-mix(in srgb,var(--line-soft) 32%,transparent);opacity:0.28;transition:opacity var(--fx-fast) var(--ease-out)}',
  '.thm-k:hover .thm-mini-track.is-prev{opacity:0.76}',
  '.thm-mini-fill{height:100%;border-radius:var(--radius-pill);transition:width var(--fx-base) var(--ease-out)}',
  '.thm-breadth-split{display:flex;height:6px;border-radius:var(--radius-pill);overflow:hidden;background-color:var(--card3);gap:1px}',
  '.thm-breadth-split.is-prev{height:2.5px;background-color:color-mix(in srgb,var(--line-soft) 32%,transparent);opacity:0.26;transition:opacity var(--fx-fast) var(--ease-out)}',
  '.thm-k:hover .thm-breadth-split.is-prev{opacity:0.72}',
  '.thm-breadth-up{background-color:var(--up);height:100%}',
  '.thm-breadth-down{background-color:var(--down);height:100%}',
  '.thm-breadth-up.is-prev{background-color:color-mix(in srgb,var(--up) 26%,var(--dim))}',
  '.thm-breadth-down.is-prev{background-color:color-mix(in srgb,var(--down) 26%,var(--dim))}',

  // 操作姿态顶栏带
  '.thm-do-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}',
  '.thm-do-v{display:inline-flex;align-items:center;font-size:0.96rem;font-weight:800;letter-spacing:.04em;'
    + 'padding:2px 11px;border-radius:var(--radius-pill);border:1px solid currentColor}',
  '.thm-do-v.hold{color:var(--danger-ink,var(--danger));background-color:var(--danger-bg)}',
  '.thm-do-v.struct{color:var(--accent-ink,var(--accent));background-color:var(--accent-bg)}',
  '.thm-do-v.wait{color:var(--warn-ink,var(--warn));background-color:var(--warn-bg)}',
  '.thm-do-why{font-size:0.7rem;color:var(--dim);line-height:1.42}',
  '.thm-do-why b{color:var(--fg-strong);font-weight:600}',

  // ---------------- 通用玻璃容器与维度拆解 Bento ----------------
  '.thm-sec{border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-lg);'
    + 'background-color:var(--card);min-width:0;overflow:hidden}',
  '.thm-sec-h{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:9px 14px;'
    + 'border-bottom:1px solid var(--line-soft);font-size:0.71rem;color:var(--dim)}',
  '.thm-sec-h b{color:var(--fg-strong);font-weight:700;font-size:0.8rem}',
  '.thm-sec-h .thm-hint{margin-left:auto;font-variant-numeric:tabular-nums}',

  '.thm-dims-wrap{display:flex;flex-direction:column;gap:10px}',
  '.thm-dims-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:0 2px}',
  '.thm-dims-head-l{display:flex;align-items:center;gap:8px;flex-wrap:wrap}',
  '.thm-dims-head-l b{font-size:0.86rem;font-weight:700;color:var(--fg-strong)}',
  '.thm-dims-head-r{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:0.7rem;color:var(--dim)}',
  '.thm-dims-bento{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}',
  '.thm-dim-card{position:relative;display:flex;flex-direction:column;gap:8px;padding:12px 14px;'
    + 'border-radius:var(--radius-md);background-color:var(--card);'
    + 'border:var(--border-w) var(--border-style) var(--border-color);min-width:0;overflow:hidden}',
  '.thm-dim-top{display:flex;align-items:center;justify-content:space-between;gap:8px}',
  '.thm-dim-title{display:flex;align-items:center;gap:7px;min-width:0;flex-wrap:wrap}',
  '.thm-dim-title b{font-size:0.85rem;font-weight:700;color:var(--fg-strong)}',
  '.thm-dim-cnt{font-size:0.66rem;padding:1px 7px;border-radius:var(--radius-pill);background-color:var(--card2);'
    + 'border:1px solid var(--line-soft);color:var(--dim);font-variant-numeric:tabular-nums}',
  '.thm-dim-legend{font-size:0.62rem;color:var(--dim);opacity:0.58;white-space:nowrap}',
  '.thm-dim-score-box{display:flex;align-items:center;gap:7px}',
  '.thm-dim-score{font-family:var(--font-num);font-size:1.35rem;font-weight:800;color:var(--fg-strong);'
    + 'line-height:1;font-variant-numeric:tabular-nums}',
  '.thm-dim-band{font-size:0.68rem;font-weight:700;padding:1px 8px;border-radius:var(--radius-pill);border:1px solid currentColor}',
  '.thm-dim-band.cold{color:var(--temp-cool);background-color:color-mix(in srgb,var(--temp-cool) 13%,transparent)}',
  '.thm-dim-band.cool{color:var(--temp-mid);background-color:color-mix(in srgb,var(--temp-mid) 13%,transparent)}',
  '.thm-dim-band.mid{color:var(--temp-warm);background-color:color-mix(in srgb,var(--temp-warm) 13%,transparent)}',
  '.thm-dim-band.warm{color:var(--temp-hot);background-color:color-mix(in srgb,var(--temp-hot) 14%,transparent)}',
  '.thm-dim-band.hot{color:var(--temp-very-hot);background-color:color-mix(in srgb,var(--temp-very-hot) 14%,transparent)}',
  '.thm-dim-band.miss{color:var(--dim);background-color:var(--card3)}',
  '.thm-dim-summary-bar{position:relative;height:6px;border-radius:var(--radius-pill);background-color:var(--card3);overflow:hidden}',
  '.thm-dim-summary-fill{height:100%;border-radius:var(--radius-pill);transition:width var(--fx-base) var(--ease-out)}',
  '.thm-dim-note{font-size:0.68rem;color:var(--dim);line-height:1.4;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',

  // 水平 250 日分位标尺行
  '.thm-ruler-list{display:flex;flex-direction:column;gap:7px;margin-top:2px}',
  '.thm-ruler-row{display:grid;grid-template-columns:minmax(94px,1.05fr) minmax(110px,1.45fr) minmax(88px,auto);'
    + 'align-items:center;gap:10px;padding:5px 8px;border-radius:var(--radius-sm);'
    + 'background-color:var(--card2);border:1px solid var(--line-soft);min-width:0}',
  '.thm-ruler-row.is-miss{opacity:0.78}',
  '.thm-ruler-lbl{display:flex;align-items:center;gap:5px;min-width:0;font-size:0.71rem;color:var(--fg)}',
  '.thm-ruler-lbl span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600}',
  '.thm-ruler-tag{flex:0 0 auto;font-size:0.59rem;padding:0 5px;border-radius:var(--radius-pill);'
    + 'background-color:var(--card3);color:var(--dim);font-variant-numeric:tabular-nums}',
  '.thm-ruler-tag.is-inv{color:var(--accent-ink,var(--accent));background-color:var(--accent-bg)}',
  '.thm-ruler-tag.is-stale{color:var(--warn-ink,var(--warn));background-color:var(--warn-bg)}',
  '.thm-ruler-tag.is-t1{color:var(--accent-ink,var(--accent));background-color:var(--accent-bg)}',
  '.thm-ruler-tracks{display:flex;flex-direction:column;gap:3px;min-width:0}',
  '.thm-ruler-track{position:relative;height:8px;border-radius:var(--radius-pill);background-color:var(--card3);overflow:visible}',
  '.thm-ruler-track.is-empty{background-color:transparent;border:1px dashed var(--line)}',
  '.thm-ruler-prev-track{position:relative;height:2px;border-radius:var(--radius-pill);background-color:color-mix(in srgb,var(--line-soft) 32%,transparent);opacity:0.30;overflow:hidden;transition:opacity var(--fx-fast) var(--ease-out)}',
  '.thm-ruler-row:hover .thm-ruler-prev-track{opacity:0.78}',
  '.thm-ruler-prev-fill{height:100%;border-radius:var(--radius-pill);transition:width var(--fx-base) var(--ease-out)}',
  '.thm-ruler-zone-cold{position:absolute;left:0;width:25%;top:0;bottom:0;border-radius:var(--radius-pill) 0 0 var(--radius-pill);'
    + 'background-color:color-mix(in srgb,var(--temp-cool) 15%,transparent);pointer-events:none}',
  '.thm-ruler-zone-hot{position:absolute;right:0;width:30%;top:0;bottom:0;border-radius:0 var(--radius-pill) var(--radius-pill) 0;'
    + 'background-color:color-mix(in srgb,var(--temp-very-hot) 15%,transparent);pointer-events:none}',
  '.thm-ruler-zone-down-high{position:absolute;right:0;width:30%;top:0;bottom:0;border-radius:0 var(--radius-pill) var(--radius-pill) 0;'
    + 'background-color:color-mix(in srgb,var(--down) 15%,transparent);pointer-events:none}',
  '.thm-ruler-tick{position:absolute;top:1px;bottom:1px;width:1px;background-color:var(--line);pointer-events:none}',
  '.thm-ruler-fill{position:relative;height:100%;border-radius:var(--radius-pill);transition:width var(--fx-base) var(--ease-out)}',
  '.thm-ruler-dot{position:absolute;top:50%;width:10px;height:10px;border-radius:50%;transform:translate(-50%,-50%);'
    + 'border:2px solid var(--card);box-shadow:0 0 0 1px color-mix(in srgb,var(--fg-strong) 25%,transparent);pointer-events:none}',
  '.thm-ruler-val{display:flex;flex-direction:column;align-items:flex-end;gap:1px;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}',
  '.thm-ruler-val b{font-family:var(--font-num);font-size:0.78rem;font-weight:700;color:var(--fg-strong);line-height:1.15}',
  '.thm-ruler-sub{display:inline-flex;align-items:center;gap:4px;font-size:0.62rem;color:var(--dim);line-height:1.15}',

  // ---------------- 近 60 日趋势 SVG 图 ----------------
  '.thm-legend{display:flex;flex-wrap:wrap;gap:6px 14px;padding:7px 14px 2px;font-size:0.68rem;color:var(--dim);align-items:center}',
  '.thm-legend-item{display:inline-flex;align-items:center;gap:5px}',
  '.thm-legend i{display:inline-block;width:16px;height:0;border-top-width:2px;border-top-style:solid}',
  '.thm-legend .thm-lg-b{display:inline-block;width:9px;height:9px;border-radius:2px}',
  '.thm-legend .thm-lg-band{display:inline-block;width:12px;height:8px;border-radius:2px}',
  '.thm-legend b{color:var(--fg);font-weight:600}',
  '.thm-lg-flow{background:linear-gradient(90deg,var(--up) 50%,var(--down) 50%);opacity:0.8}',
  '.thm-chart-box{padding:6px 12px 10px;position:relative}',
  '.thm-chart{width:100%;display:block;cursor:crosshair}',
  '.thm-cap{font-size:0.68rem;color:var(--dim);padding:4px 2px 0;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
  '.thm-flow-in{fill:var(--up);fill-opacity:0.20}',
  '.thm-flow-out{fill:var(--down);fill-opacity:0.18}',

  // 悬停玻璃日期详情卡
  '.thm-tip{position:absolute;width:214px;padding:8px 11px;border:1px solid color-mix(in srgb,var(--accent) 34%,var(--line));'
    + 'border-radius:var(--radius-md);background-color:color-mix(in srgb,var(--card2) 94%,var(--bg));'
    + 'backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);'
    + 'box-shadow:var(--shadow-pop),var(--card-hairline);font-size:0.69rem;line-height:1.55;pointer-events:none;z-index:6;'
    + 'transition:opacity var(--fx-fast) var(--ease-out)}',
  '.thm-tip-h{display:flex;align-items:center;justify-content:space-between;gap:6px;padding-bottom:4px;margin-bottom:4px;border-bottom:1px solid var(--line-soft)}',
  '.thm-tip-h b{color:var(--fg-strong);font-variant-numeric:tabular-nums;font-size:0.74rem}',
  '.thm-tip-h span{color:var(--dim);font-size:0.65rem}',
  '.thm-tip-r{display:flex;justify-content:space-between;gap:8px;font-variant-numeric:tabular-nums}',
  '.thm-tip-r i{font-style:normal;color:var(--dim)}',
  '.thm-tip-r b{color:var(--fg-strong);font-weight:600}',
  '.thm-tip-score{color:var(--accent-ink,var(--accent)) !important}',
  '.thm-tip-panic{color:var(--warn-ink,var(--warn)) !important}',
  '.thm-tip-in{color:var(--up) !important}',
  '.thm-tip-out{color:var(--down) !important}',

  // ---------------- 预警区（全宽双列）+ 信号→动作卡 ----------------
  '.thm-alerts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 16px;padding:10px 14px}',
  '.thm-a{display:flex;gap:7px;font-size:0.71rem;line-height:1.45;align-items:flex-start}',
  '.thm-a em{flex:0 0 auto;font-style:normal;font-size:0.62rem;font-weight:600;padding:0 6px;border-radius:var(--radius-pill);'
    + 'border:1px solid currentColor;line-height:1.55;margin-top:1px}',
  '.thm-a.alert em{color:var(--danger-ink,var(--danger));background-color:var(--danger-bg)}',
  '.thm-a.warn em{color:var(--warn-ink,var(--warn));background-color:var(--warn-bg)}',
  '.thm-a.info em{color:var(--dim);background-color:var(--card2)}',
  '.thm-a span{min-width:0;color:var(--fg)}',
  '.thm-sig-card{flex:1 1 auto;display:flex;flex-direction:column}',
  '.thm-sig-card .thm-sec-h{padding:7px 12px}',
  '.thm-sig{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;table-layout:fixed}',
  '.thm-sig th:nth-child(1){width:39%}',
  '.thm-sig th:nth-child(2){width:16%}',
  '.thm-sig th:nth-child(3){width:45%}',
  '.thm-sig th{font-size:0.66rem;color:var(--dim);font-weight:500;padding:5px 10px;text-align:left;border-bottom:1px solid var(--line-soft)}',
  '.thm-sig td{font-size:0.7rem;line-height:1.38;padding:5px 10px;border-bottom:1px solid var(--line-soft);vertical-align:middle}',
  '.thm-sig tr:last-child td{border-bottom:0}',
  '.thm-sig tbody tr.is-hit{background-color:color-mix(in srgb,var(--danger) 8%,transparent)}',
  '.thm-sig .thm-trig{color:var(--danger-ink,var(--danger));font-weight:700}',
  '.thm-sig .thm-notrig{color:var(--dim)}',

  // ---------------- 加载 / 错误 / 页脚 ----------------
  '.thm-msg{padding:14px 16px;font-size:0.78rem;line-height:1.7;color:var(--fg);background-color:var(--danger-bg);'
    + 'border:var(--border-w) var(--border-style) var(--danger);border-radius:var(--radius-md);white-space:pre-wrap;word-break:break-word}',
  '.thm-loading{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;min-height:36vh;color:var(--dim);font-size:0.78rem}',
  '.thm-spin{width:22px;height:22px;border-radius:50%;border:2px solid color-mix(in srgb,var(--accent) 26%,transparent);'
    + 'border-top-color:var(--accent);animation:thmSpin 760ms linear infinite}',
  '@keyframes thmSpin{to{transform:rotate(360deg)}}',
  '.thm-foot{font-size:0.66rem;color:var(--dim);line-height:1.5;padding:2px 4px}',
  '.thm-foot b{color:var(--fg-strong);font-weight:600}',
  '.thm-foot code{font-family:var(--font-mono);font-size:0.65rem}',

  // ---------------- 降级与响应式 ----------------
  'html[data-userfx="off"] .thm-btn,html[data-userfx="off"] .thm-mini-fill,html[data-userfx="off"] .thm-cmp-fill,html[data-userfx="off"] .thm-dim-summary-fill,'
    + 'html[data-userfx="off"] .thm-ruler-fill,html[data-userfx="off"] .thm-ruler-prev-fill,html[data-userfx="off"] .thm-ruler-prev-track,'
    + 'html[data-userfx="off"] .thm-mini-track.is-prev,html[data-userfx="off"] .thm-breadth-split.is-prev,html[data-userfx="off"] .thm-cmp-track.is-prev,'
    + 'html[data-userfx="off"] .thm-tip,html[data-userfx="off"] .thm-spin{transition:none !important;animation:none !important}',
  '@media (prefers-reduced-motion:reduce){.thm-spin{animation:none;opacity:.75}'
    + '.thm-btn,.thm-mini-fill,.thm-cmp-fill,.thm-dim-summary-fill,.thm-ruler-fill,.thm-ruler-prev-fill,.thm-ruler-prev-track,'
    + '.thm-mini-track.is-prev,.thm-breadth-split.is-prev,.thm-cmp-track.is-prev,.thm-tip{transition:none !important}}',
  '@media (max-width:1180px){.thm-hero-stage{grid-template-columns:minmax(0,1fr)}'
    + '.thm-dims-bento{grid-template-columns:minmax(0,1fr)}}',
  '@media (max-width:960px){.thm-alerts{grid-template-columns:minmax(0,1fr)}}',
  '@media (max-width:720px){.thm-kpi-strip{grid-template-columns:minmax(0,1fr)}.thm-k+.thm-k{border-left:0;border-top:1px solid var(--line-soft)}'
    + '.thm-premium-bar{align-items:flex-start}.thm-prem-metrics{gap:6px 12px}'
    + '.thm-ruler-row{grid-template-columns:minmax(78px,1fr) minmax(80px,1.1fr) auto;gap:6px}}',
];

export function injectStyle() {
  if (document.getElementById(STYLE_ID)) return;
  const s = document.createElement('style');
  s.id = STYLE_ID;
  s.textContent = CSS.join('\n');
  document.head.append(s);
}
