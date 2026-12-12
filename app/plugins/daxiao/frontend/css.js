/**
 * 大霄观测 · 视觉样式表（对标 jzzglod.site + 适配 Google Material 3 三主题）
 *
 * 纪律：
 *   - 零裸 #hex 色值，全部走 themes.css 语义 token 与 color-mix()；
 *   - 支持 dark / light / eyecare 三套主题自适应；
 *   - 遵守 html[data-userfx="off"] 与 prefers-reduced-motion 降级；
 *   - 类名全部以 .dx- 为前缀，作用域局限在大霄页面与九维评分弹窗内。
 */

export const DAXIAO_CSS = `
.dx-root{
  display:flex;flex-direction:column;gap:14px;min-width:0;
  color:var(--fg);font-size:0.8rem;line-height:1.5;
}
.dx-num{font-family:var(--font-num);font-variant-numeric:tabular-nums}
.dx-mono{font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.dx-up{color:var(--up-ink,var(--up))}
.dx-down{color:var(--down-ink,var(--down))}
.dx-flat{color:var(--dim)}
.dx-warn{color:var(--warn-ink,var(--warn))}
.dx-muted{color:var(--dim)}

/* 加载态与空白提示 */
.dx-loading{
  display:flex;flex-direction:column;align-items:center;justify-content:center;
  gap:10px;min-height:38vh;color:var(--dim);font-size:0.84rem;
}
.dx-spin{
  width:24px;height:24px;border-radius:50%;
  border:2.2px solid color-mix(in srgb,var(--accent) 26%,transparent);
  border-top-color:var(--accent);animation:dxSpin 760ms linear infinite;
}
@keyframes dxSpin{to{transform:rotate(360deg)}}
.dx-empty{
  padding:28px 14px;text-align:center;color:var(--dim);font-size:0.82rem;line-height:1.8;
}
.dx-empty code{
  color:var(--fg);background:var(--card2);padding:2px 8px;border-radius:var(--radius-sm);
  font-family:var(--font-mono);font-size:0.75rem;
}

/* ---------------------------------------------------------------- 顶部战略横幅 */
.dx-banner{
  display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;
  padding:14px 18px;border-radius:var(--radius-lg);
  background:linear-gradient(115deg, color-mix(in srgb,var(--accent) 14%,var(--card2)), var(--card));
  border:1px solid color-mix(in srgb,var(--accent) 26%,var(--line));
  box-shadow:var(--shadow-card),var(--card-hairline);
}
.dx-banner-left{display:flex;flex-direction:column;gap:5px;min-width:0}
.dx-banner-title-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.dx-banner-title{margin:0;font-size:1.15rem;font-weight:700;color:var(--fg-strong);letter-spacing:.01em}
.dx-drive-pill{
  display:inline-flex;align-items:center;gap:5px;padding:2px 10px;border-radius:var(--radius-pill);
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));
  border:1px solid color-mix(in srgb,var(--accent) 36%,transparent);
  font-size:0.7rem;font-weight:600;white-space:nowrap;
}
.dx-banner-sub{font-size:0.74rem;color:var(--dim);line-height:1.5}
.dx-banner-right{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-left:auto}
.dx-fresh-pill{
  display:inline-flex;align-items:center;gap:7px;flex-wrap:wrap;
  padding:5px 12px;border-radius:var(--radius-pill);
  background:var(--card);border:1px solid var(--line);
  font-size:0.71rem;color:var(--dim);
}
.dx-fresh-dot{
  width:7px;height:7px;border-radius:50%;background:var(--down);flex:none;
  box-shadow:0 0 0 3px var(--down-bg);
}
.dx-fresh-pill b{color:var(--fg-strong);font-weight:600}
.dx-fresh-pill .dx-sep-dot{opacity:.45}

/* 按钮体系 */
.dx-btn{
  display:inline-flex;align-items:center;justify-content:center;gap:5px;
  border:1px solid var(--line);background:var(--card);color:var(--fg);
  border-radius:var(--radius-pill);padding:5px 13px;font:inherit;font-size:0.76rem;font-weight:500;
  cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.dx-btn:hover{border-color:var(--accent);color:var(--accent-ink,var(--accent));background:var(--accent-bg)}
.dx-btn:active{transform:scale(.97)}
.dx-btn.primary{
  background:var(--accent-solid,var(--accent));border-color:var(--accent-solid,var(--accent));
  color:var(--accent-on);font-weight:600;
}
.dx-btn.primary:hover{filter:brightness(1.06);background:var(--accent-solid,var(--accent));color:var(--accent-on)}
.dx-btn.mini{padding:3px 10px;font-size:0.7rem}
.dx-btn.ghost{background:transparent}

/* ---------------------------------------------------------------- 吸顶胶囊 Tab 栏 */
.dx-tabs-bar{
  position:sticky;top:-12px;z-index:8;
  display:flex;align-items:center;gap:8px;flex-wrap:wrap;
  padding:8px 10px;border-radius:var(--radius-md);
  background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow-card),var(--card-hairline);
}
.dx-tab{
  display:inline-flex;align-items:center;gap:6px;flex:0 0 auto;
  padding:6px 14px;border-radius:var(--radius-pill);border:1px solid transparent;
  background:var(--card2);color:var(--dim);font:inherit;font-size:0.8rem;font-weight:500;
  cursor:pointer;white-space:nowrap;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.dx-tab:hover{color:var(--fg-strong);background:var(--card3)}
.dx-tab:active{transform:scale(.97)}
.dx-tab.on{
  background:var(--accent-solid,var(--accent));color:var(--accent-on);font-weight:600;
}
.dx-tab-cnt{
  font-size:0.66rem;padding:0 6px;border-radius:var(--radius-pill);
  background:color-mix(in srgb,var(--bg) 20%,transparent);color:inherit;opacity:.9;
}
.dx-tab.on .dx-tab-cnt{background:color-mix(in srgb,var(--accent-on) 18%,transparent)}
.dx-pane{display:none;min-width:0}
.dx-pane.on{display:flex;flex-direction:column;gap:14px;animation:dxPaneIn var(--fx-base) var(--ease-press)}
@keyframes dxPaneIn{from{opacity:.65;transform:translateY(4px)}to{opacity:1;transform:none}}

/* ---------------------------------------------------------------- 通用卡片与区间徽章 */
.dx-card{
  background:var(--card);border:1px solid var(--line);border-radius:var(--radius-lg);
  box-shadow:var(--shadow-card),var(--card-hairline);padding:16px 18px;min-width:0;
}
.dx-card-hd{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.dx-card-title{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dx-card-title h2{margin:0;font-size:1rem;font-weight:700;color:var(--fg-strong)}
.dx-card-sub{font-size:0.74rem;color:var(--dim)}
.dx-card-meta{font-size:0.72rem;color:var(--dim);margin-left:auto}

.dx-pill{
  display:inline-flex;align-items:center;justify-content:center;gap:4px;
  padding:2px 10px;border-radius:var(--radius-pill);font-size:0.72rem;font-weight:600;
  line-height:1.45;white-space:nowrap;border:1px solid transparent;
}
.dx-pill.diamond{background:var(--down-solid,var(--down));color:var(--down-on)}
.dx-pill.baby{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down) 42%,transparent)}
.dx-pill.fair{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn) 45%,transparent)}
.dx-pill.top{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up) 45%,transparent)}
.dx-pill.neutral{background:var(--card2);color:var(--dim);border-color:var(--line)}
.dx-pill.accent{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent) 40%,transparent)}

/* ---------------------------------------------------------------- Tab 1 · 市场位置温度主卡 */
.dx-mp-main{display:grid;grid-template-columns:236px minmax(0,1fr);gap:18px;align-items:stretch}
.dx-mp-score{
  display:flex;flex-direction:column;gap:8px;padding:14px 16px;
  border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);
}
.dx-mp-big{display:flex;align-items:baseline;gap:4px}
.dx-mp-big b{font-size:2.55rem;line-height:1;font-weight:800;letter-spacing:-.03em;font-family:var(--font-num)}
.dx-mp-big span{font-size:0.85rem;color:var(--dim)}
.dx-mp-zone-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dx-mp-act{font-size:0.82rem;font-weight:700;color:var(--accent-ink,var(--accent))}
.dx-delta-list{display:flex;flex-direction:column;gap:4px;margin-top:4px;padding-top:8px;border-top:1px dashed var(--line)}
.dx-delta-item{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  font-size:0.72rem;color:var(--dim);
}
.dx-delta-item b{font-family:var(--font-num);font-weight:600}

.dx-mp-right{display:flex;flex-direction:column;justify-content:space-between;gap:12px;min-width:0}
.dx-thermo-box{padding:24px 6px 4px;position:relative}
.dx-thermo-bubble{
  position:absolute;top:0;transform:translateX(-50%);
  padding:2px 8px;border-radius:var(--radius-pill);font-size:0.7rem;font-weight:700;
  background:var(--fg-strong);color:var(--bg);white-space:nowrap;
  box-shadow:var(--shadow-card);
}
.dx-thermo-track{
  position:relative;height:18px;border-radius:var(--radius-pill);
  background:linear-gradient(90deg,var(--temp-cool) 0%,var(--temp-mid) 25%,var(--temp-warm) 45%,var(--temp-hot) 65%,var(--temp-very-hot) 100%);
  border:1px solid var(--line);box-shadow:inset 0 1px 2px color-mix(in srgb,var(--fg-strong) 18%,transparent);
}
.dx-thermo-track.tall{height:22px}
.dx-thermo-needle{
  position:absolute;top:-5px;width:4px;height:calc(100% + 10px);
  border-radius:2px;background:var(--fg-strong);border:1px solid var(--bg);
  transform:translateX(-50%);box-shadow:0 1px 4px color-mix(in srgb,var(--fg-strong) 32%,transparent);
}
.dx-thermo-marks{position:relative;height:20px;margin-top:6px;font-size:0.68rem;color:var(--dim)}
.dx-thermo-marks span{position:absolute;top:0;transform:translateX(-50%);white-space:nowrap}
.dx-thermo-marks span:first-child{left:0;transform:none}
.dx-thermo-marks span:last-child{left:100%;transform:translateX(-100%)}

.dx-callout{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  padding:10px 14px;border-radius:var(--radius-md);
  background:var(--card2);border:1px solid var(--line-soft);border-left:3px solid var(--accent);
  font-size:0.78rem;color:var(--fg);
}
.dx-callout b{color:var(--fg-strong)}

/* 五大因子网格 */
.dx-facs{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;margin-top:14px}
.dx-fac{
  display:flex;flex-direction:column;gap:7px;padding:11px 12px;min-width:0;
  border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);
  transition:border-color var(--fx-fast) var(--ease-standard);
}
.dx-fac:hover{border-color:var(--accent)}
.dx-fac-top{display:flex;align-items:baseline;justify-content:space-between;gap:6px}
.dx-fac-name{font-size:0.8rem;font-weight:700;color:var(--fg-strong)}
.dx-fac-w{
  font-size:0.66rem;color:var(--dim);padding:1px 6px;border-radius:var(--radius-pill);
  background:var(--card);border:1px solid var(--line-soft);white-space:nowrap;
}
.dx-fac-val-row{display:flex;align-items:baseline;justify-content:space-between;gap:6px}
.dx-fac-v{font-size:1.35rem;font-weight:800;font-family:var(--font-num);line-height:1.1}
.dx-fac-contrib{font-size:0.7rem;font-weight:600;color:var(--accent-ink,var(--accent))}
.dx-fac-track{height:7px;border-radius:var(--radius-pill);background:var(--card);border:1px solid var(--line-soft);overflow:hidden}
.dx-fac-fill{height:100%;border-radius:var(--radius-pill)}
.dx-fac-desc{font-size:0.68rem;color:var(--dim);line-height:1.45}

/* 双轴走势图 */
.dx-chart-hd{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:16px 0 8px}
.dx-chart-legend{display:flex;align-items:center;gap:14px;font-size:0.72rem;color:var(--dim)}
.dx-lg-item{display:inline-flex;align-items:center;gap:5px}
.dx-lg-swatch{width:14px;height:3px;border-radius:2px;display:inline-block}
.dx-span-seg{display:inline-flex;gap:4px;background:var(--card2);padding:3px;border-radius:var(--radius-pill);border:1px solid var(--line-soft)}
.dx-span-seg button{
  border:0;background:transparent;color:var(--dim);border-radius:var(--radius-pill);
  padding:3px 10px;font:inherit;font-size:0.71rem;cursor:pointer;
}
.dx-span-seg button.on{background:var(--accent-bg);color:var(--accent-ink,var(--accent));font-weight:600}
.dx-chart{position:relative;min-height:260px;background:var(--card2);border:1px solid var(--line-soft);border-radius:var(--radius-md);padding:8px 6px 4px}
.dx-chart svg{display:block;width:100%;height:auto}
.dx-chart .ax{fill:var(--dim);font-size:10.5px;font-family:var(--font-num)}
.dx-chart .grid{stroke:var(--line-soft);stroke-width:1}
.dx-chart .ref{stroke:var(--warn);stroke-width:1;stroke-dasharray:4 4;opacity:.7}
.dx-chart .band-low{fill:color-mix(in srgb,var(--down) 7%,transparent)}
.dx-chart .band-hi{fill:color-mix(in srgb,var(--up) 7%,transparent)}
.dx-chart .area-t{fill:color-mix(in srgb,var(--accent) 16%,transparent)}
.dx-chart .line-t{fill:none;stroke:var(--accent);stroke-width:2}
.dx-chart .line-p{fill:none;stroke:var(--dim);stroke-width:1.3;opacity:.85}
.dx-chart .hover-line{stroke:var(--fg-strong);stroke-width:1;stroke-dasharray:3 3;opacity:.5}
.dx-tip{
  position:absolute;pointer-events:none;z-index:5;display:none;
  background:var(--surface-glass,var(--card));border:1px solid var(--line);border-radius:var(--radius-md);
  padding:6px 10px;font-size:0.72rem;line-height:1.55;color:var(--fg);box-shadow:var(--shadow-pop),var(--card-hairline);
  backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);
}
.dx-details{margin-top:12px;border-top:1px dashed var(--line);padding-top:8px;font-size:0.72rem;color:var(--dim)}
.dx-details summary{cursor:pointer;color:var(--accent-ink,var(--accent));font-weight:600;user-select:none}
.dx-details-body{margin-top:8px;display:flex;flex-direction:column;gap:4px;line-height:1.6}

/* 段二 · 可折叠情景测算沙盘 */
.dx-sim-fold{margin-top:4px}
.dx-sim-fold-sum{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  cursor:pointer;list-style:none;padding:10px 14px;border-radius:var(--radius-md);
  background:var(--card2);border:1px solid var(--line);user-select:none;
  transition:border-color var(--fx-fast) var(--ease-standard);
}
.dx-sim-fold-sum::-webkit-details-marker{display:none}
.dx-sim-fold-sum:hover{border-color:var(--accent)}
.dx-sim-fold-left{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dx-sim-fold-right{display:flex;align-items:center;gap:8px;font-size:0.74rem;color:var(--dim)}
.dx-sim-fold[open] .dx-sim-fold-sum{margin-bottom:12px;border-color:color-mix(in srgb,var(--accent) 45%,var(--line))}
.dx-sim-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.05fr);gap:18px;align-items:start}
.dx-kv-list{display:flex;flex-direction:column;gap:2px}
.dx-kv{
  display:flex;align-items:center;justify-content:space-between;gap:10px;
  padding:6px 4px;border-bottom:1px dashed var(--line-soft);font-size:0.78rem;
}
.dx-kv label{color:var(--fg);display:flex;align-items:center;gap:6px}
.dx-kv label small{color:var(--dim);font-size:0.68rem}
.dx-kv-inp{
  width:132px;padding:4px 8px;border-radius:var(--radius-sm);
  background:color-mix(in srgb,var(--accent) 8%,var(--card2));
  border:1px solid var(--line);color:var(--fg-strong);font:inherit;font-size:0.78rem;
  font-family:var(--font-num);text-align:right;
}
.dx-kv-inp:focus{outline:none;border-color:var(--accent)}
select.dx-kv-inp{text-align:left;cursor:pointer}
.dx-sim-out{
  display:flex;flex-direction:column;gap:14px;padding:16px;
  border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);
}
.dx-sim-hero{text-align:center;padding:4px 0}
.dx-sim-hero b{font-size:2.6rem;line-height:1;font-weight:800;font-family:var(--font-num)}
.dx-sim-hero .lbl{font-size:0.76rem;color:var(--dim);margin-top:4px}
.dx-sim-sub3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.dx-sim-box{
  padding:8px 10px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft);
  text-align:center;
}
.dx-sim-box span{display:block;font-size:0.68rem;color:var(--dim)}
.dx-sim-box b{display:block;font-size:1.05rem;font-family:var(--font-num);color:var(--fg-strong);margin-top:2px}

/* 段三 · 指数 PE 分位卡片墙 */
.dx-pe-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px}
.dx-pe-card{
  display:flex;flex-direction:column;gap:8px;padding:12px 14px;
  border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);
}
.dx-pe-top{display:flex;align-items:baseline;justify-content:space-between;gap:6px}
.dx-pe-name{font-weight:700;font-size:0.86rem;color:var(--fg-strong)}
.dx-pe-win{font-size:0.66rem;color:var(--dim)}
.dx-pe-val-row{display:flex;align-items:baseline;justify-content:space-between;gap:8px}
.dx-pe-val{font-size:1.45rem;font-weight:800;font-family:var(--font-num);color:var(--fg-strong)}
.dx-pe-bar{position:relative;height:8px;border-radius:var(--radius-pill);background:var(--card);border:1px solid var(--line-soft)}
.dx-pe-fill{height:100%;border-radius:var(--radius-pill)}
.dx-pe-foot{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:0.7rem;color:var(--dim)}

/* ---------------------------------------------------------------- 汇总条 & 滑块控制区 */
.dx-summary-strip{
  display:flex;flex-direction:column;gap:8px;padding:12px 16px;
  border-radius:var(--radius-md);
  background:color-mix(in srgb,var(--accent) 8%,var(--card2));
  border:1px solid color-mix(in srgb,var(--accent) 26%,var(--line));
}
.dx-sum-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dx-sum-total{font-size:0.86rem;font-weight:700;color:var(--fg-strong);margin-right:4px}
.dx-sum-text{font-size:0.75rem;color:var(--fg);line-height:1.5}

.dx-sliders-box{
  display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;
  padding:12px 14px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);
}
.dx-slider-item{display:flex;flex-direction:column;gap:6px}
.dx-slider-hd{display:flex;align-items:center;justify-content:space-between;font-size:0.78rem}
.dx-slider-hd b{color:var(--fg-strong)}
.dx-slider-val{
  padding:1px 9px;border-radius:var(--radius-pill);background:var(--accent-bg);
  color:var(--accent-ink,var(--accent));font-weight:700;font-family:var(--font-num);font-size:0.76rem;
}
.dx-sliders-box input[type=range]{
  -webkit-appearance:none;appearance:none;width:100%;height:6px;margin:4px 0;cursor:pointer;
  border-radius:var(--radius-pill);background:var(--card);border:1px solid var(--line-soft);outline:none;
}
.dx-sliders-box input[type=range]::-webkit-slider-thumb{
  -webkit-appearance:none;appearance:none;width:15px;height:15px;border-radius:50%;
  background:var(--accent);border:2px solid var(--card);box-shadow:var(--shadow-card);
  transition:transform var(--fx-fast) var(--ease-press),box-shadow var(--fx-fast) var(--ease-standard);
}
.dx-sliders-box input[type=range]::-webkit-slider-thumb:hover,
.dx-sliders-box input[type=range]:active::-webkit-slider-thumb{transform:scale(1.15);box-shadow:var(--focus-ring)}
.dx-sliders-box input[type=range]::-moz-range-thumb{
  width:15px;height:15px;border-radius:50%;background:var(--accent);border:2px solid var(--card);box-shadow:var(--shadow-card);
}
.dx-slider-scale{display:flex;justify-content:space-between;font-size:0.66rem;color:var(--dim)}

.dx-filter-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:0.76rem}
.dx-ctl-inp{
  background:var(--card2);border:1px solid var(--line);border-radius:var(--radius-sm);
  color:var(--fg);font:inherit;font-size:0.76rem;padding:4px 9px;
}
.dx-ctl-inp:focus{outline:none;border-color:var(--accent)}

/* ---------------------------------------------------------------- 高质感固定表头/首列表格 */
.dx-tbl-wrap{
  overflow:auto;max-height:min(66vh,720px);border:1px solid var(--line);
  border-radius:var(--radius-md);background:var(--card);
}
.dx-tbl{border-collapse:separate;border-spacing:0;width:100%;font-size:0.74rem;white-space:nowrap}
.dx-tbl th{
  position:sticky;top:0;z-index:3;background:var(--card2);color:var(--fg-strong);
  font-weight:600;text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);font-size:0.72rem;
}
.dx-tbl td{
  padding:7px 10px;border-bottom:1px solid var(--line-soft);
  font-variant-numeric:tabular-nums;vertical-align:middle;background:var(--card);
}
.dx-tbl th:first-child,.dx-tbl td:first-child{
  position:sticky;left:0;z-index:2;border-right:1px solid var(--line-soft);
}
.dx-tbl th:first-child{z-index:4;background:var(--card2)}
.dx-tbl tr:hover td:not(:first-child){background:var(--row-hover)}
.dx-tbl tr:hover td:first-child{background:color-mix(in srgb,var(--accent-bg) 45%,var(--card))}
.dx-tbl tr[data-code]{cursor:pointer}
.dx-tbl td.n,.dx-tbl th.n{text-align:right}
.dx-tbl td.c,.dx-tbl th.c{text-align:center}
.dx-tbl .miss{color:var(--dim);font-style:italic}
.dx-cell-inp,.dx-cell-sel{
  padding:3px 6px;border-radius:var(--radius-sm);
  background:color-mix(in srgb,var(--accent) 8%,var(--card2));
  border:1px solid var(--line);color:var(--fg-strong);font:inherit;font-size:0.73rem;
}
.dx-cell-inp{width:64px;text-align:right;font-family:var(--font-num)}
.dx-cell-sel{min-width:74px;cursor:pointer}
.dx-cell-inp:focus,.dx-cell-sel:focus{outline:none;border-color:var(--accent)}

.dx-stock-cell{display:flex;align-items:center;gap:6px;min-width:0}
.dx-mkt-tag{
  display:inline-flex;align-items:center;justify-content:center;width:18px;height:18px;flex:none;
  border-radius:4px;font-size:0.65rem;font-weight:700;
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));
}
.dx-mkt-tag.sh{background:var(--up-bg);color:var(--up-ink,var(--up))}
.dx-mkt-tag.sz{background:var(--accent-bg);color:var(--accent-ink,var(--accent))}
.dx-mkt-tag.cy{background:var(--warn-bg);color:var(--warn-ink,var(--warn))}
.dx-mkt-tag.kc{background:color-mix(in srgb,var(--purple-300) 20%,transparent);color:var(--purple-300)}
.dx-stock-name{font-weight:600;color:var(--fg-strong);cursor:pointer}
.dx-stock-name:hover{color:var(--accent-ink,var(--accent));text-decoration:underline}
.dx-fav-btn{
  border:0;background:transparent;color:var(--dim);cursor:pointer;padding:0 2px;
  font-size:0.86rem;line-height:1;transition:transform var(--fx-fast) var(--ease-press),color var(--fx-fast);
}
.dx-fav-btn:hover{color:var(--warn-solid,var(--warn));transform:scale(1.15)}
.dx-fav-btn.on{color:var(--warn-solid,var(--warn))}
.dx-mini-temp{display:inline-flex;align-items:center;gap:6px;justify-content:flex-end}
.dx-mini-bar{width:38px;height:5px;border-radius:var(--radius-pill);background:var(--card2);overflow:hidden;display:inline-block}
.dx-mini-bar i{display:block;height:100%;border-radius:var(--radius-pill)}
.dx-link{color:var(--accent-ink,var(--accent));cursor:pointer;font-weight:500;padding:1px 4px;border-radius:4px}
.dx-link:hover{background:var(--accent-bg)}

/* ---------------------------------------------------------------- Tab 4 · 星图与评分卡网格 */
.dx-sc-toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dx-sc-chips{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.dx-chip{
  border:1px solid var(--line);background:var(--card2);color:var(--dim);
  border-radius:var(--radius-pill);padding:3px 11px;font:inherit;font-size:0.73rem;cursor:pointer;
  transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.dx-chip:active{transform:scale(.97)}
.dx-btn:focus-visible,.dx-tab:focus-visible,.dx-chip:focus-visible,.dx-kv-inp:focus-visible,.dx-ctl-inp:focus-visible{
  outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring);
}
.dx-chip:hover{color:var(--fg-strong);border-color:var(--accent)}
.dx-chip.on{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:var(--accent);font-weight:600}

.dx-sphere-wrap{
  display:grid;grid-template-columns:minmax(0,1.45fr) minmax(260px,1fr);gap:14px;align-items:stretch;
}
.dx-sphere-stage{
  position:relative;min-height:330px;border-radius:var(--radius-lg);overflow:hidden;
  background:radial-gradient(circle at 50% 44%, color-mix(in srgb,var(--accent) 16%,var(--card2)) 0%, var(--card) 78%);
  border:1px solid var(--line);user-select:none;touch-action:none;
}
.dx-sphere-hud{
  position:absolute;left:12px;right:12px;top:10px;z-index:2;
  display:flex;align-items:center;justify-content:space-between;gap:8px;pointer-events:none;
}
.dx-sphere-hud-tag{
  padding:3px 10px;border-radius:var(--radius-pill);font-size:0.7rem;color:var(--dim);
  background:color-mix(in srgb,var(--card) 86%,transparent);border:1px solid var(--line-soft);
  pointer-events:auto;
}
.dx-sphere-svg{display:block;width:100%;height:330px;cursor:grab}
.dx-sphere-svg:active{cursor:grabbing}
.dx-sphere-links line{stroke:color-mix(in srgb,var(--accent) 28%,var(--line));stroke-width:1}
.dx-sphere-node{cursor:pointer}
.dx-sphere-node text{font-family:var(--font-ui);font-weight:600;fill:var(--fg-strong);pointer-events:none}
.dx-sphere-foot{
  position:absolute;left:12px;right:12px;bottom:8px;z-index:2;
  display:flex;align-items:center;justify-content:space-between;font-size:0.68rem;color:var(--dim);pointer-events:none;
}

.dx-spot-card{
  display:flex;flex-direction:column;justify-content:space-between;gap:10px;
  padding:14px 16px;border-radius:var(--radius-lg);
  background:var(--card2);border:1px solid var(--line);
}
.dx-score-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(228px,1fr));gap:10px}
.dx-sc-item{
  display:flex;flex-direction:column;gap:8px;padding:12px 13px;border-radius:var(--radius-md);
  background:var(--card2);border:1px solid var(--line);
  transition:border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press);
}
.dx-sc-item:hover{border-color:var(--accent);transform:translateY(-1px)}
.dx-sc-it-top{display:flex;align-items:flex-start;justify-content:space-between;gap:6px}
.dx-sc-it-name{font-weight:700;font-size:0.9rem;color:var(--fg-strong)}
.dx-sc-it-code{font-size:0.7rem;color:var(--dim);font-family:var(--font-mono)}
.dx-sc-it-mid{display:flex;align-items:baseline;justify-content:space-between;gap:6px}
.dx-sc-it-score{font-size:1.5rem;font-weight:800;font-family:var(--font-num);line-height:1}
.dx-sc-it-act{
  text-align:center;padding:3px 8px;border-radius:var(--radius-sm);
  font-size:0.71rem;font-weight:600;background:var(--card);border:1px solid var(--line-soft);
}
.dx-sc-kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
.dx-sc-kpi{
  padding:5px 6px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft);
  text-align:center;
}
.dx-sc-kpi span{display:block;font-size:0.64rem;color:var(--dim)}
.dx-sc-kpi b{display:block;font-size:0.78rem;font-family:var(--font-num);color:var(--fg-strong);margin-top:1px}
.dx-sc-mini-bars{display:grid;grid-template-columns:repeat(9,minmax(0,1fr));gap:3px;height:18px;align-items:end;padding-top:2px}
.dx-sc-mini-bars i{display:block;border-radius:2px 2px 0 0;background:var(--accent);min-height:2px}
.dx-sc-mini-bars i.miss{background:var(--line-soft);height:3px !important}
.dx-sc-it-btns{display:flex;gap:6px;margin-top:auto}
.dx-sc-it-btns .dx-btn{flex:1}

.dx-stars{position:relative;display:inline-block;font-size:0.84rem;letter-spacing:1px;line-height:1;color:var(--line)}
.dx-stars-fg{position:absolute;left:0;top:0;overflow:hidden;white-space:nowrap;color:var(--warn-solid,var(--warn))}

/* ---------------------------------------------------------------- 九维拆解详情弹窗 */
.dx-modal-scrim{
  position:fixed;top:0;right:0;bottom:0;left:var(--rail,52px);z-index:85;display:flex;align-items:center;justify-content:center;padding:16px;
  background:color-mix(in srgb,var(--bg) 68%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);
  animation:dxModalFade var(--fx-fast) var(--ease-out);
}
.dx-modal-scrim[hidden]{display:none}
@keyframes dxModalFade{from{opacity:0}to{opacity:1}}
.dx-modal-card{
  width:min(760px,100%);max-height:90vh;display:flex;flex-direction:column;
  background:var(--card);border:1px solid var(--line);border-radius:var(--radius-lg);
  box-shadow:var(--shadow-pop),var(--card-hairline);overflow:hidden;
  animation:dxPaneIn var(--fx-base) var(--ease-out);
}
.dx-modal-hd{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  padding:14px 18px;border-bottom:1px solid var(--line);background:var(--card2);
}
.dx-modal-title{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dx-modal-title b{font-size:1.05rem;color:var(--fg-strong)}
.dx-modal-code{
  padding:2px 8px;border-radius:var(--radius-sm);background:var(--card);
  border:1px solid var(--line);font-family:var(--font-mono);font-size:0.74rem;color:var(--dim);
}
.dx-modal-x{
  border:0;background:transparent;color:var(--dim);font-size:1.1rem;cursor:pointer;
  padding:2px 6px;border-radius:var(--radius-sm);
}
.dx-modal-x:hover{color:var(--fg-strong);background:var(--card3)}
.dx-modal-bd{padding:16px 18px;overflow:auto;display:flex;flex-direction:column;gap:14px}
.dx-total-row{
  display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;
  padding:12px 16px;border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line);
}
.dx-total-num{display:flex;align-items:baseline;gap:8px}
.dx-total-num b{font-size:2.4rem;line-height:1;font-weight:800;font-family:var(--font-num)}
.dx-total-meta{display:flex;flex-direction:column;gap:4px;align-items:flex-end;text-align:right;font-size:0.74rem;color:var(--dim)}

.dx-dim-list{display:flex;flex-direction:column;gap:10px}
.dx-dim-row{
  display:flex;flex-direction:column;gap:5px;padding:9px 12px;
  border-radius:var(--radius-md);background:var(--card2);border:1px solid var(--line-soft);
}
.dx-dim-top{display:flex;align-items:center;justify-content:space-between;gap:8px}
.dx-dim-name{font-weight:600;color:var(--fg-strong);font-size:0.8rem}
.dx-dim-w{color:var(--dim);font-size:0.7rem;margin-left:6px;font-weight:400}
.dx-dim-val{font-weight:700;font-family:var(--font-num);font-size:0.86rem}
.dx-dim-bar{height:9px;border-radius:var(--radius-pill);background:var(--card);border:1px solid var(--line-soft);overflow:hidden}
.dx-dim-bar i{display:block;height:100%;border-radius:var(--radius-pill)}
.dx-dim-sub{font-size:0.7rem;color:var(--dim);line-height:1.45}
.dx-concl-box{
  padding:10px 14px;border-radius:var(--radius-md);
  background:var(--down-bg);border:1px solid color-mix(in srgb,var(--down) 36%,transparent);
  font-size:0.76rem;color:var(--fg);line-height:1.55;
}
.dx-concl-box.warn{
  background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn) 40%,transparent);
}

/* ---------------------------------------------------------------- Tab 2 只读态与沙盘标识 */
.dx-sandbox-banner{
  display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
  padding:8px 12px;margin-bottom:10px;border-radius:var(--radius-md);
  background:var(--warn-bg);border:1px solid color-mix(in srgb,var(--warn) 45%,transparent);
  color:var(--warn-ink,var(--warn));font-size:0.74rem;font-weight:500;
}
.dx-cat-pill{
  display:inline-flex;align-items:center;padding:1px 7px;border-radius:var(--radius-pill);
  font-size:0.65rem;font-weight:600;border:1px solid var(--line-soft);background:var(--card2);color:var(--dim);
}
.dx-cat-pill.sc{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn) 38%,transparent)}
.dx-cat-pill.st{background:color-mix(in srgb,var(--p-purple-300) 16%,transparent);color:var(--p-purple-300);border-color:color-mix(in srgb,var(--p-purple-300) 36%,transparent)}
.dx-sig-badge{
  display:inline-flex;align-items:center;padding:1px 7px;border-radius:var(--radius-sm);
  font-size:0.69rem;font-weight:600;border:1px solid var(--line-soft);background:var(--card2);color:var(--fg);
}
.dx-sig-badge.cool{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down) 35%,transparent)}
.dx-sig-badge.mid{background:var(--card2);color:var(--dim)}
.dx-sig-badge.hot{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up) 35%,transparent)}

/* ---------------------------------------------------------------- Tab 5 · 宏观经济 20 指标 */
.dx-macro-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:10px}
.dx-macro-cat{display:flex;flex-direction:column;gap:10px}
.dx-macro-cat-hd{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:4px 2px;border-bottom:1px solid var(--line);
}
.dx-macro-cat-hd h3{margin:0;font-size:0.94rem;font-weight:700;color:var(--fg-strong);display:flex;align-items:center;gap:6px}
.dx-macro-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.dx-macro-card{
  display:flex;flex-direction:column;gap:8px;padding:13px 15px;min-width:0;
  border-radius:var(--radius-lg);background:var(--card);border:1px solid var(--line);
  box-shadow:var(--shadow-card),var(--card-hairline);
  transition:border-color var(--fx-fast) var(--ease-standard);
}
.dx-macro-card:hover{border-color:var(--accent)}
.dx-macro-top{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}
.dx-macro-title{display:flex;flex-direction:column;gap:3px;min-width:0}
.dx-macro-name{font-size:0.9rem;font-weight:700;color:var(--fg-strong)}
.dx-macro-period{font-size:0.68rem;color:var(--dim);font-family:var(--font-mono)}
.dx-macro-val-box{display:flex;flex-direction:column;align-items:flex-end;gap:2px;flex:none}
.dx-macro-val{font-size:1.38rem;font-weight:800;line-height:1.1;font-family:var(--font-num)}
.dx-macro-mom{font-size:0.69rem;font-family:var(--font-num);color:var(--dim)}
.dx-macro-chart{
  position:relative;min-height:152px;border-radius:var(--radius-md);
  background:var(--card2);border:1px solid var(--line-soft);padding:6px 4px 2px;
}
.dx-macro-chart svg{display:block;width:100%;height:auto}
.dx-macro-chart .ax{fill:var(--dim);font-size:10px;font-family:var(--font-num)}
.dx-macro-chart .grid{stroke:var(--line-soft);stroke-width:1}
.dx-macro-chart .ref{stroke:var(--warn);stroke-width:1.1;stroke-dasharray:4 4;opacity:.75}
.dx-macro-chart .band-hi{fill:color-mix(in srgb,var(--up) 7%,transparent)}
.dx-macro-chart .band-low{fill:color-mix(in srgb,var(--down) 7%,transparent)}
.dx-macro-chart .hover-line{stroke:var(--fg-strong);stroke-width:1;stroke-dasharray:3 3;opacity:.5}
.dx-macro-chart .line{fill:none;stroke-width:2}
.dx-macro-chart .cat-lead .line{stroke:var(--up)}
.dx-macro-chart .cat-lead .area{fill:color-mix(in srgb,var(--up) 14%,transparent)}
.dx-macro-chart .cat-lead .dot{fill:var(--up)}
.dx-macro-chart .cat-base .line{stroke:var(--accent)}
.dx-macro-chart .cat-base .area{fill:color-mix(in srgb,var(--accent) 14%,transparent)}
.dx-macro-chart .cat-base .dot{fill:var(--accent)}
.dx-macro-chart .cat-price .line{stroke:var(--warn-solid,var(--warn))}
.dx-macro-chart .cat-price .area{fill:color-mix(in srgb,var(--warn) 14%,transparent)}
.dx-macro-chart .cat-price .dot{fill:var(--warn-solid,var(--warn))}
.dx-macro-chart .cat-ind .line{stroke:var(--p-purple-300)}
.dx-macro-chart .cat-ind .area{fill:color-mix(in srgb,var(--p-purple-300) 14%,transparent)}
.dx-macro-chart .cat-ind .dot{fill:var(--p-purple-300)}
.dx-macro-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:0.68rem;color:var(--dim)}
.dx-macro-det{margin-top:2px;padding-top:6px;border-top:1px dashed var(--line-soft);font-size:0.71rem;color:var(--dim)}

/* 响应式适配 */
@media (max-width:1100px){
  .dx-facs{grid-template-columns:repeat(2,minmax(0,1fr))}
  .dx-sphere-wrap{grid-template-columns:1fr}
  .dx-sim-grid{grid-template-columns:1fr}
}
@media (max-width:960px){
  .dx-macro-grid{grid-template-columns:1fr}
}
@media (max-width:760px){
  .dx-mp-main{grid-template-columns:1fr}
  .dx-sliders-box{grid-template-columns:1fr}
  .dx-facs{grid-template-columns:1fr}
}
html[data-userfx="off"] .dx-pane.on,
html[data-userfx="off"] .dx-modal-scrim,
html[data-userfx="off"] .dx-modal-card{animation:none}
html[data-userfx="off"] .dx-btn,
html[data-userfx="off"] .dx-tab,
html[data-userfx="off"] .dx-sc-item,
html[data-userfx="off"] .dx-macro-card,
html[data-userfx="off"] .dx-sim-fold-sum{transition:none}
@media (prefers-reduced-motion: reduce){
  .dx-pane.on,.dx-modal-scrim,.dx-modal-card{animation:none}
  .dx-spin{animation:none;opacity:.75}
  .dx-btn,.dx-tab,.dx-sc-item,.dx-macro-card,.dx-sim-fold-sum{transition:none}
}
`;
