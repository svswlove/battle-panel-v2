// 板块卡片 · 视觉样式（移植自 8002 style.css，按 .sector-card / .sector-modal 隔离，token 跟随主题）
export const CARD_CSS = `
html{--sc-line-src:var(--line);--sc-line-soft-src:var(--line-soft);--sc-accent-src:var(--accent);--sc-accent-on-src:var(--accent-on)}
.sector-card{
  --paper:var(--bg);--paper-card:var(--card);--paper-deep:var(--card2);
  --ink:var(--fg);--ink-2:var(--fg-strong,var(--fg));--ink-3:var(--dim);
  --line:var(--sc-line-src);--line-soft:var(--sc-line-soft-src,var(--sc-line-src));
  --accent:var(--sc-accent-src);--accent-hover:var(--accent-solid,var(--sc-accent-src));
  --accent-light:var(--accent-bg);--accent-on:var(--sc-accent-on-src,var(--card));
  --in:var(--up-solid,var(--up));--out:var(--down-solid,var(--down));
  --in-bg:var(--up-bg,color-mix(in srgb,var(--up-solid) 8%,transparent));
  --out-bg:var(--down-bg,color-mix(in srgb,var(--down-solid) 8%,transparent));
  --gold:var(--warn-solid,var(--warn));--ochre:var(--warn-solid,var(--warn));
  --radius:var(--radius-sm);--serif:var(--font-ui);--ui:var(--font-ui);--mono:var(--font-mono);
  --band-op:0.12;--border:var(--sc-line-src);--text:var(--fg);--muted:var(--dim);
  font-family:var(--serif);font-size:0.8125rem;line-height:1.5;color:var(--ink);
}
.sector-card .controls{padding:8px 12px;margin-bottom:10px;background:var(--paper-card);border:1px solid var(--line-soft);border-radius:var(--radius-md,var(--radius));box-shadow:var(--shadow-card)}
.sector-card .controls .ctrl-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;row-gap:6px}
.sector-card .ctrl-row + .ctrl-row{margin-top:6px}
.sector-card .ctrl-label,.sector-card .ctrl-hint{font-family:var(--ui);font-size:0.75rem;color:var(--ink-3)}
.sector-card .ctrl-hint,.sector-card .rr-hint,.sector-card .vq-hint{margin-left:auto}
.sector-card .seg{display:inline-flex;border:1px solid var(--line);border-radius:var(--radius);overflow:hidden;background:var(--paper-deep)}
.sector-card .seg-btn{font-family:var(--ui);font-size:0.75rem;padding:3px 9px;border:0;background:transparent;color:var(--ink-2);cursor:pointer;white-space:nowrap;line-height:1.6;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-card .seg-btn + .seg-btn{border-left:0}
.sector-card .seg-btn:hover,.sector-card .sd-item:hover,.sector-card .chip:hover{background:var(--accent-light)}
.sector-card .seg-btn.active{background:var(--accent);color:var(--accent-on);font-weight:600}
.sector-card .step{font-family:var(--ui);font-size:0.75rem;padding:3px 8px;border:1px solid var(--line);border-radius:var(--radius);background:var(--paper-card);color:var(--ink-2);cursor:pointer;line-height:1.6;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-card .step:hover:not(:disabled){background:var(--accent-light);color:var(--accent-hover)}.sector-card .step:disabled{color:var(--line);cursor:default;background:transparent}
.sector-card .rr-date{font-family:var(--mono);font-size:0.8125rem;color:var(--ink-2);font-variant-numeric:tabular-nums}.sector-card .rr-date.cur{color:var(--accent-hover)}.sector-card .rr-arrow{color:var(--line)}
.sector-card .rr-hint,.sector-card .viz-cap,.sector-card .vq-bar,.sector-card .vq-foot{font-family:var(--ui);font-size:0.6875rem;color:var(--ink-3)}
.sector-card .searchbox{position:relative;flex:0 1 210px;min-width:132px}
.sector-card .searchbox input{width:100%;font-family:var(--ui);font-size:0.75rem;padding:3px 8px;border:0.5px solid var(--line);border-radius:var(--radius);background:var(--paper-card);color:var(--ink)}
.sector-card .searchbox input:focus{outline:none;border-color:var(--accent)}
.sector-card .search-drop{position:absolute;top:100%;left:0;right:0;margin-top:2px;max-height:280px;overflow:auto;background:var(--paper-card);border:0.5px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow-pop);z-index:40}
.sector-card .search-drop[hidden],.sector-card-tip[hidden],.sector-modal[hidden],.sector-card .row-body,.sector-card .vq-ring{display:none}
.sector-card .sd-item{display:flex;align-items:baseline;gap:6px;width:100%;padding:5px 8px;background:transparent;border:0;border-bottom:0.5px solid var(--line-soft);font-family:var(--ui);font-size:0.75rem;color:var(--ink);text-align:left;cursor:pointer;transition:background var(--fx-fast) var(--ease-standard)}
.sector-card .sd-item:last-child,.sector-card .row:last-child,.sector-modal .card-tbl tr:last-child td{border-bottom:none}
.sector-card .sd-nm{flex:1 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-align:left}.sector-card .sd-extra{flex:none;color:var(--ink-3);font-size:0.6875rem}
.sector-card .sd-empty{padding:6px 8px;font-family:var(--ui);font-size:0.75rem;color:var(--ink-3)}
.sector-card .sd-lv,.sector-modal .pin-lv{flex:none;padding:0 5px;border-radius:2px;font-family:var(--font-ui);font-size:0.6875rem;background:var(--accent-bg);color:var(--accent-hover)}
.sector-modal .pin-lv{padding:0 6px}
.sector-card .sd-lv.lv-l3,.sector-modal .pin-lv.lv-l3{background:color-mix(in srgb,var(--ochre) 10%,transparent);color:var(--ochre)}
.sector-card .sd-lv.lv-concept,.sector-modal .pin-lv.lv-concept{background:color-mix(in srgb,var(--accent) 16%,transparent);color:var(--accent-hover)}
.sector-card .advbox{margin-top:6px}.sector-card .advbox > summary,.sector-card .sec-foot-fold > summary{font-family:var(--ui);font-size:0.6875rem;color:var(--ink-3);cursor:pointer;list-style:none}
.sector-card .sec-foot-fold > summary{font-size:0.75rem;user-select:none}
.sector-card .advbox > summary::-webkit-details-marker,.sector-card .sec-foot-fold > summary::-webkit-details-marker{display:none}
.sector-card .advbox > summary::before,.sector-card .sec-foot-fold > summary::before{content:'▸ ';font-size:0.6875rem;color:var(--accent);margin-right:2px}
.sector-card .advbox[open] > summary::before,.sector-card .sec-foot-fold[open] > summary::before{content:'▾ '}
.sector-card .advbox > summary:hover,.sector-card .sec-foot-fold > summary:hover{color:var(--ink-2)}
.sector-card .adv-body{display:flex;align-items:center;gap:8px;margin-top:4px}.sector-card .dual{position:relative;flex:1;height:24px}
.sector-card .dual .track,.sector-card .dual .fill{position:absolute;top:10px;height:4px;border-radius:2px}
.sector-card .dual .track{left:0;right:0;background:var(--paper-deep)}.sector-card .dual .fill{background:var(--accent);opacity:.45}
.sector-card .dual .grab{position:absolute;top:6px;height:12px;cursor:grab;border-radius:6px}.sector-card .dual .grab:active{cursor:grabbing}
.sector-card .dual input[type=range]{position:absolute;left:0;width:100%;top:2px;height:20px;margin:0;background:transparent;-webkit-appearance:none;appearance:none;pointer-events:none}
.sector-card .dual input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:12px;height:12px;border-radius:50%;background:var(--paper-card);border:1.5px solid var(--accent);pointer-events:auto;cursor:pointer}
.sector-card .dual input[type=range]::-moz-range-thumb{width:10px;height:10px;border-radius:50%;background:var(--paper-card);border:1.5px solid var(--accent);pointer-events:auto;cursor:pointer}
.sector-card .l1box{margin-bottom:8px}.sector-card .l1box .l1-body{padding:2px 12px 10px}.sector-card .l1box .dir{margin-bottom:0}
.sector-card .crumb{font-family:var(--ui);font-size:0.75rem;color:var(--ink-3);margin-bottom:8px}
.sector-card .crumb a{color:var(--accent);cursor:pointer;text-decoration:none}.sector-card .crumb a:hover{color:var(--accent-hover);text-decoration:underline}
.sector-card .crumb .sep{margin:0 6px;color:var(--line)}.sector-card .crumb .cur{color:var(--ink)}
.sector-card .dir{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:12px}
.sector-card .chip{font-family:var(--ui);font-size:0.6875rem;padding:1px 9px;border:0.5px solid var(--line);border-radius:999px;background:var(--paper-card);color:var(--ink-2);cursor:pointer;line-height:1.7;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-card .chip.on{background:var(--accent);border-color:var(--accent);color:var(--accent-on)}

.sector-card .panels{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px;align-items:start}
.sector-card .panel{background:var(--paper-card);border:1px solid var(--line-soft);border-radius:var(--radius-md,var(--radius));padding:12px 14px 8px;min-width:0;box-shadow:var(--shadow-card)}
.sector-card .panel.side-in{border-top:2px solid var(--in)}.sector-card .panel.side-out{border-top:2px solid var(--out)}.sector-card .panel.side-idx{border-top:2px solid var(--accent)}
.sector-card .panel-hd{display:flex;align-items:center;gap:7px;font-family:var(--ui);font-size:0.875rem;font-weight:600;color:var(--ink-2);padding:0 0 8px}
.sector-card .sw{width:10px;height:10px;border-radius:3px}.sector-card .sw-in{background:var(--in)}.sector-card .sw-out{background:var(--out)}
.sector-card .col-hd,.sector-card .row-hd{display:grid;grid-template-columns:2rem 1.625rem minmax(0,1fr) 2.9rem 3.125rem 3.375rem 3.375rem 3.375rem 4.25rem 2.875rem 0.75rem;gap:0.4375rem;font-family:var(--ui)}
.sector-card .col-hd{padding:5px 4px 6px;font-size:0.6875rem;font-weight:500;color:var(--ink-3);background:var(--paper-deep);border-radius:var(--radius) var(--radius) 0 0;border-bottom:1px solid var(--line)}
.sector-card .col-hd .th{display:inline-flex;align-items:center;justify-content:center;gap:2px;white-space:nowrap;background:none;border:0;font:inherit;color:inherit;padding:0;cursor:default}
.sector-card .col-hd .ch-mv{grid-column:1;justify-content:flex-start}.sector-card .col-hd .ch-nm{grid-column:2 / 4;justify-content:flex-start}
.sector-card .col-hd .ch-sc{grid-column:4}.sector-card .col-hd .ch-wt{grid-column:5}.sector-card .col-hd .ch-dl{grid-column:6}
.sector-card .col-hd .ch-ap{grid-column:7}.sector-card .col-hd .ch-rl{grid-column:8}.sector-card .col-hd .ch-mn{grid-column:9}.sector-card .col-hd .th-hits{grid-column:10;cursor:help}
.sector-card .col-hd button.th{cursor:pointer}.sector-card .col-hd button.th:hover,.sector-card .col-hd .th.on{color:var(--accent)}
.sector-card .col-hd .th.on{font-weight:600}.sector-card .col-hd button.th.on{background:var(--accent-light);border-radius:2px}
.sector-card .col-hd .arr::before{content:'';display:inline-block;width:0.5rem}.sector-card .col-hd .th.on .arr::before{content:'▾';font-size:0.6875rem}
.sector-card .list{list-style:none;margin:0;padding:0}.sector-card .row{border-bottom:0.5px solid var(--line-soft)}
.sector-card .row-hd{align-items:center;padding:7px 4px;font-size:0.8125rem;cursor:pointer;background:none;border:0;width:100%;text-align:left;color:var(--ink);border-radius:var(--radius);transition:background var(--fx-fast) var(--ease-standard)}
.sector-card .row-hd:hover{background:color-mix(in srgb,var(--accent) 7%,transparent)}
.sector-card .rk,.sector-card .weight,.sector-card .amvp,.sector-card .realp,.sector-card .mainp,.sector-card .hits{font-family:var(--mono);font-size:0.75rem;text-align:center;font-variant-numeric:tabular-nums}
.sector-card .rk,.sector-card .weight,.sector-card .hits{color:var(--ink-3)}.sector-card .hits{cursor:help}.sector-card .hits.warm{color:var(--accent)}
.sector-card .hits.hot,.sector-card .score.hot{color:var(--in);font-weight:600}
.sector-card .nm,.sector-card .nm-t{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}.sector-card .nm{display:flex;align-items:center;gap:3px;text-align:left}
.sector-card .delta{font-family:var(--mono);font-size:0.8125rem;font-weight:500;font-variant-numeric:tabular-nums;text-align:center}
.sector-card .score{font-family:var(--mono);font-size:0.78125rem;font-weight:600;text-align:center;font-variant-numeric:tabular-nums}
.sector-card .score.cold{color:var(--out)}.sector-card .score.fl{color:var(--ink-3);font-weight:400}
.sector-card .mv,.sector-card .rank-mv{font-family:var(--mono);font-size:0.6875rem;font-variant-numeric:tabular-nums}.sector-card .mv{text-align:left;color:var(--ink-3)}.sector-card .chev{color:var(--line);font-size:0.875rem;text-align:right}
.sector-card .pos,.sector-card .up,.sector-card .viz-up,.sector-card .mainp.flow-pos{color:var(--in)}
.sector-card .neg,.sector-card .dn,.sector-card .viz-dn,.sector-card .mainp.flow-neg{color:var(--out)}.sector-card .flat,.sector-card .viz-fl{color:var(--ink-3)}
.sector-card .streak,.sector-card .badge{display:none;font-family:var(--mono);font-size:0.6875rem;padding:0 4px;border-radius:2px;line-height:1.45}
.sector-card .streak{border:0.5px solid transparent}.sector-card .streak.on{display:inline-block;color:var(--accent-hover);background:var(--accent-light);border-color:var(--line)}
.sector-card .streak.hot{color:var(--in);background:var(--in-bg);border-color:var(--in)}.sector-card .streak:empty,.sector-card .badge:empty{display:none}
.sector-card .badge.is-new{display:inline-block;background:var(--gold);color:var(--paper-card)}
.sector-card .badge.is-re{display:inline-block;background:var(--in-bg);color:var(--ochre);border:0.5px solid var(--ochre)}
.sector-card .row.is-exit{border:1px dashed var(--line);border-radius:var(--radius);margin:4px 0}.sector-card .row.is-exit .row-hd{opacity:0.66}.sector-card .row.is-exit .nm{color:var(--ink-3)}
.sector-card .nm .dk{display:inline-flex;align-items:center;justify-content:center;min-width:1.0625rem;height:1.0625rem;padding:0 3px;border-radius:2px;font-family:var(--ui);font-size:0.6875rem;line-height:1;flex:none}
.sector-card .nm .dk.bull{background:var(--in-bg);color:var(--in)}.sector-card .nm .dk.bear{background:var(--out-bg);color:var(--out)}.sector-card .nm .dk.half{background:transparent;border:0.5px dashed currentColor}
.sector-card .rb-empty{font-family:var(--ui);font-size:0.75rem;color:var(--ink-3);padding:8px 0}

.sector-card .vizbox{background:var(--paper-card);border:0.5px solid var(--line);border-radius:var(--radius);padding:10px 12px 6px}
.sector-card .viz-cap{margin-bottom:7px}.sector-card .vizbox svg{width:100%;display:block}
.sector-card .viz-grids{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px}.sector-card .viz-grids.one{grid-template-columns:minmax(0,1fr)}
.sector-card .viz-col,.sector-card .viz-cell,.sector-modal .card-block{min-width:0}.sector-card .viz-col-hd{font-family:var(--ui);font-size:0.75rem;color:var(--ink-2);padding:4px 2px 7px}
.sector-card .viz-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,13.125rem),1fr));gap:8px}
.sector-card .viz-cell{border:0.5px solid var(--line);border-radius:var(--radius);background:var(--paper-card);padding:7px 9px;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.sector-card .viz-cell:hover,.sector-card .viz-cell:focus{border-color:var(--accent);background:var(--paper)}
.sector-card .viz-cell .n{font-size:0.8125rem;font-weight:500;white-space:nowrap;overflow:hidden;display:flex;align-items:center;gap:3px}.sector-card .viz-cell .n > span{overflow:hidden;text-overflow:ellipsis}
.sector-card .viz-cell .f{display:flex;justify-content:space-between;font-family:var(--ui);font-size:0.6875rem;margin-top:2px;font-variant-numeric:tabular-nums}
.sector-card .viz-cell svg.s{width:100%;height:36px;display:block;margin-top:2px}.sector-card .viz-cell svg.s path{vector-effect:non-scaling-stroke}
.sector-card .viz-cell .b{font-family:var(--ui);font-size:0.6875rem;font-weight:400;color:var(--ink-3)}
.sector-card .viz-cell .b i{font-style:normal;display:inline-flex;align-items:center;justify-content:center;min-width:1rem;height:1rem;padding:0 3px;margin-left:4px;border-radius:3px;font-family:var(--ui);font-size:0.6875rem;line-height:1;white-space:nowrap;vertical-align:1px}
.sector-card .viz-cell .b .bg-new{background:color-mix(in srgb,var(--gold) 18%,transparent);color:var(--ochre)}.sector-card .viz-cell .b .bg-re{background:color-mix(in srgb,var(--accent) 18%,transparent);color:var(--accent-hover)}
.sector-card .viz-cell .b .bg-ex{background:color-mix(in srgb,var(--ink-3) 20%,transparent);color:var(--ink-2)}
.sector-card .viz-cell .b .bg-st{background:color-mix(in srgb,var(--ink) 7%,transparent);color:var(--ink-2)}.sector-card .viz-cell .b .bg-rk{background:color-mix(in srgb,var(--ink) 7%,transparent);color:var(--ink-3)}
.sector-card .vq-bar{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin:0 0 8px}.sector-card .vq-k{display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
.sector-card .vq-dot{width:9px;height:9px;border-radius:50%;display:inline-block}.sector-card .vq-eg{width:22px;height:0;display:inline-block;border-top:1.6px solid var(--ink-3)}.sector-card .vq-eg.vq-dash{border-top-style:dashed}
.sector-card .vq-bar .vz-grp{display:inline-flex;border:0.5px solid var(--line);border-radius:999px;overflow:hidden}
.sector-card .vq-bar .vz-grp button{font:inherit;font-size:0.6875rem;padding:2px 10px;border:0;background:transparent;color:var(--ink-2);cursor:pointer;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-card .vq-bar .vz-grp button + button{border-left:0.5px solid var(--line)}.sector-card .vq-bar .vz-grp button.on{background:var(--accent);color:var(--accent-on)}
.sector-card .vq-grid{stroke:var(--line-soft);stroke-width:1}.sector-card .vq-axis{stroke:var(--ink-3);stroke-width:1;stroke-dasharray:4 3;opacity:0.7}
.sector-card .vq-tx{font-size:0.6875rem;fill:var(--ink-3);font-family:var(--mono);font-variant-numeric:tabular-nums}.sector-card .vq-axn{font-size:0.6875rem;fill:var(--ink-3)}
.sector-card .vq-q{font-size:0.6875rem;font-weight:500;fill:var(--ink-3);font-family:var(--ui)}.sector-card .vq-b,.sector-card .vq-l{cursor:pointer}.sector-card .vq-b:focus{outline:none}
.sector-card .vq-b:not(.pvq-cel):hover circle:not(.vq-ring),.sector-card .vq-b:not(.pvq-cel).vq-pin circle:not(.vq-ring){stroke-width:2.6}.sector-card .vq-b:not(.pvq-cel).vq-hi circle:not(.vq-ring){stroke-width:2.8}
.sector-card .vq-b.vq-dim,.sector-card .vq-l.vq-dim{opacity:0.12}.sector-card .vq-b.vq-pin .vq-ring{display:inline}
.sector-card .vq-lab{font-size:0.6875rem;font-weight:500;font-family:var(--ui);pointer-events:none}.sector-card .vq-l .vq-hit{fill:none;stroke:transparent;pointer-events:all}
.sector-card .vq-l:hover .vq-lab,.sector-card .vq-l.vq-hi .vq-lab,.sector-card .vq-l.vq-pin .vq-lab{font-weight:700}.sector-card .vq-l:focus-visible .vq-hit{stroke:var(--accent);stroke-width:1}
.sector-card .vq-tg,.sector-card .vq-tf{fill:none;stroke-linecap:round;opacity:0;pointer-events:none}.sector-card .vq-tg{stroke-width:5;stroke-dasharray:14 86}.sector-card .vq-tf{stroke-width:2;stroke-dasharray:6 94}
@keyframes vqFlow{from{stroke-dashoffset:100}to{stroke-dashoffset:0}}
.sector-card .vq-blab,.sector-card .vq-blab-h{font-size:0.6875rem;font-weight:600;font-family:var(--ui);dominant-baseline:middle;pointer-events:none}
.sector-card .vq-blab-h{fill:none;stroke:var(--paper-card);stroke-width:3;stroke-linejoin:round}.sector-card .vq-lead{stroke:var(--ink-3);stroke-width:0.9;opacity:0.6;pointer-events:none}
.sector-card .vq-x{font-size:0.6875rem;fill:var(--paper-card);pointer-events:none}.sector-card .vq-foot{margin-top:8px;line-height:1.7}

.sector-card .list li.sel{background:var(--accent-light)}.sector-card .list li.sel .nm-t{font-weight:500;color:var(--accent-hover)}
.sector-card .list li.idx-detail{list-style:none;padding:4px 8px 12px;background:transparent}
.sector-card .list li.idx-detail .row-hd{cursor:default}
.sector-card .list li.idx-detail .card-x,.sector-modal.idx-inline .card-tbl td .bd{display:none}
.sector-card .panels.idx{grid-template-columns:minmax(0,520px) minmax(0,1fr)}
.sector-card .panels.idx .panel-in .col-hd,.sector-card .panels.idx .panel-in .row-hd{grid-template-columns:minmax(0,1fr) 3.25rem 3.5rem 3.375rem 3.875rem 0.75rem}
.sector-card .panels.idx .panel-in .col-hd .ch-mv,.sector-card .panels.idx .panel-in .col-hd .ch-dl,.sector-card .panels.idx .panel-in .row-hd .mv,.sector-card .panels.idx .panel-in .row-hd .rk,.sector-card .panels.idx .panel-in .row-hd .delta,.sector-card .panels.idx .panel-in .row-hd .hits,.sector-card .panels.idx .panel-in .col-hd .th-hits,.sector-card .panels.idx .panel-in .row-hd .score,.sector-card .panels.idx .panel-in .col-hd .ch-sc{display:none}
.sector-card .panels.idx .panel-in .col-hd .ch-nm{grid-column:1}.sector-card .panels.idx .panel-in .col-hd .ch-wt{grid-column:2}.sector-card .panels.idx .panel-in .col-hd .ch-ap{grid-column:3}.sector-card .panels.idx .panel-in .col-hd .ch-rl{grid-column:4}.sector-card .panels.idx .panel-in .col-hd .ch-mn{grid-column:5}
.sector-modal.idx-inline{position:static;inset:auto;display:block;padding:0;background:none;backdrop-filter:none;-webkit-backdrop-filter:none}
.sector-modal.idx-inline .modal{width:auto;max-height:none;overflow:visible;border:0;border-radius:0;padding:0;background:transparent}
.sector-modal.idx-inline .card-body{grid-template-columns:minmax(0,1fr) minmax(360px,560px)}
.sector-modal.idx-inline .card-right{max-height:430px}.sector-modal.idx-inline .card-tbl{min-width:0}

.sector-card .sec-foot-fold{margin-top:12px;border:1px solid var(--line-soft);border-radius:var(--radius-md,var(--radius));background:var(--paper-card);padding:6px 12px}
.sector-card .foot{font-family:var(--ui);font-size:0.75rem;line-height:1.8;color:var(--ink-3);border-top:0.5px solid var(--line-soft);padding-top:8px;margin-top:8px}.sector-card .foot b{color:var(--ink-2);font-weight:600}
.sector-card-tip{position:fixed;z-index:140;background:var(--card);border:0.5px solid var(--line);border-radius:var(--radius-sm);box-shadow:var(--shadow-pop);padding:8px 9px;pointer-events:none;font-family:var(--font-ui);font-size:0.6875rem;line-height:1.65;color:var(--fg);max-width:280px}
.sector-card-tip b{color:var(--fg);font-weight:600}.sector-card-tip.hit-tip{max-width:none;padding:9px 10px 8px}
.sector-card-tip .hm-hd{font-size:0.6875rem;color:var(--dim);margin-bottom:5px;white-space:nowrap}.sector-card-tip .hm-hd b{color:var(--up-solid);font-weight:600}
.sector-card-tip .hm-grid{display:grid;grid-template-columns:repeat(10,2.25rem);gap:3px}
.sector-card-tip .hm-c{display:flex;flex-direction:column;align-items:center;justify-content:center;height:2.25rem;border-radius:2px;font-style:normal;line-height:1.05;border:.5px solid transparent;font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.sector-card-tip .hm-c>s{text-decoration:none;font-size:0.6875rem;opacity:.78;font-variant-numeric:tabular-nums}.sector-card-tip .hm-c>b{font-weight:600;font-size:0.75rem;font-variant-numeric:tabular-nums}
.sector-card-tip .hm-c.on{border-color:var(--fg);border-width:.5px}.sector-card-tip .hm-ft{margin-top:5px;font-size:0.6875rem;color:var(--dim);white-space:nowrap}

.sector-modal{position:fixed;inset:0;z-index:50;background:color-mix(in srgb,var(--bg) 64%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);display:flex;align-items:center;justify-content:center;padding:24px}
.sector-modal .modal{width:min(1180px,100%);max-height:86vh;overflow:auto;background:var(--card);border:0.5px solid var(--line);border-radius:var(--radius-md);box-shadow:var(--shadow-pop);padding:12px 16px 16px;font-family:var(--font-ui);font-size:0.8125rem;color:var(--fg)}
.sector-modal .card-hd{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;padding-bottom:8px;margin-bottom:8px;border-bottom:0.5px solid var(--line)}
.sector-modal .card-nm{font-size:0.9375rem;font-weight:700;color:var(--fg-strong)}.sector-modal .card-sub,.sector-modal .card-period{font-family:var(--font-mono);font-size:0.6875rem;color:var(--dim);font-variant-numeric:tabular-nums}
.sector-modal .card-periods{display:inline-flex;gap:2px;margin-left:6px}
.sector-modal .cp-btn,.sector-modal .card-refresh{font-family:var(--font-ui);color:var(--dim);background:transparent;border:0.5px solid var(--line);border-radius:var(--radius-sm);cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-modal .cp-btn{padding:1px 7px;font-size:0.6875rem;line-height:1.6}.sector-modal .card-refresh{padding:0 7px;height:1.375rem;line-height:1.3;font-size:0.75rem}
.sector-modal .cp-btn:hover,.sector-modal .card-refresh:hover{color:var(--accent);border-color:var(--accent)}.sector-modal .cp-btn.on{background:var(--accent-bg);color:var(--accent);border-color:var(--accent);font-weight:600}
.sector-modal .card-hd-right{margin-left:auto;display:inline-flex;align-items:center;gap:6px}.sector-modal .card-x{margin-left:8px;border:none;background:transparent;color:var(--dim);cursor:pointer;font-size:0.875rem;line-height:1;transition:color var(--fx-fast) var(--ease-standard)}
.sector-modal .card-x:hover,.sector-modal .err{color:var(--up-solid)}.sector-modal .card-body{display:grid;grid-template-columns:minmax(0,380px) minmax(0,1fr);gap:16px;align-items:start}
.sector-modal .card-left{display:flex;flex-direction:column;gap:12px;min-width:0}.sector-modal .card-block h4{margin:0 0 6px;font-family:var(--font-ui);font-size:0.75rem;font-weight:600;color:var(--dim)}
.sector-modal .card-block .spark{width:100%;height:96px;display:block}.sector-modal .lg-row{display:flex;align-items:center;flex-wrap:wrap;gap:2px 6px;font-family:var(--font-ui);font-size:0.6875rem;color:var(--dim);margin-top:2px}
.sector-modal .lg{display:inline-block;width:14px;height:0;border-top-width:2px;border-top-style:solid}.sector-modal .lg-amv{border-top-color:var(--fg)}.sector-modal .lg-ma{border-top-color:var(--ochre);border-top-style:dashed;margin-left:6px}
.sector-modal .spark-band{opacity:0.12}.sector-modal .pz-r path{fill:var(--up-solid);opacity:0.12}.sector-modal .pz-g path{fill:var(--down-solid);opacity:0.12}
.sector-modal .pin-cells{display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:6px}.sector-modal .pin-cell{min-width:72px}
.sector-modal .pin-k{font-family:var(--font-ui);font-size:0.6875rem;color:var(--dim)}.sector-modal .pin-v{font-family:var(--font-mono);font-size:0.8125rem;font-weight:500;font-variant-numeric:tabular-nums}
.sector-modal .ctb{display:flex;flex-direction:column;gap:3px;margin-top:2px}.sector-modal .ctb-row{display:grid;grid-template-columns:5.6em minmax(0,1fr) 4.8em;align-items:center;gap:8px;font-size:0.6875rem;line-height:1.5}
.sector-modal .ctb-k{color:var(--dim);white-space:nowrap;cursor:help}.sector-modal .ctb-bar{position:relative;height:7px;background:var(--card2);border-radius:3px}
.sector-modal .ctb-bar::before{content:'';position:absolute;left:50%;top:0;bottom:0;width:1px;background:var(--line)}.sector-modal .ctb-bar i{position:absolute;top:0;bottom:0;border-radius:2px}
.sector-modal .ctb-bar i.up{background:var(--up-solid)}.sector-modal .ctb-bar i.down{background:var(--down-solid)}.sector-modal .ctb-v,.sector-modal .tp-d,.sector-modal .tp-p{text-align:right;font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.sector-modal .ctb-row.zero .ctb-v{color:var(--dim)}.sector-modal .ctb-sum{margin-top:5px;padding-top:4px;border-top:0.5px solid var(--line);font-size:0.6875rem;color:var(--dim)}
.sector-modal .ctb-sum b{font-family:var(--font-mono);font-size:0.75rem;font-variant-numeric:tabular-nums}.sector-modal .ctb-sub{margin-left:6px;font-size:0.6875rem}.sector-modal .ctb-note{margin-top:2px;font-size:0.6875rem;color:var(--dim)}.sector-modal .ctb-note b{color:var(--fg)}
.sector-modal .st-metrics{display:grid;grid-template-columns:1fr 1fr;gap:6px 14px;margin-top:8px;padding-top:7px;border-top:0.5px dashed var(--line)}
.sector-modal .st-metrics >div{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 6px;font-size:0.6875rem}.sector-modal .st-metrics .k{color:var(--dim);flex:none}.sector-modal .st-metrics b{font-family:var(--font-mono);font-size:0.8125rem;color:var(--fg);font-variant-numeric:tabular-nums}
.sector-modal .st-metrics .t{width:100%;font-size:0.6875rem;color:var(--dim);font-style:normal;opacity:.8}.sector-modal .top-contrib{margin-top:9px;padding-top:7px;border-top:0.5px dashed var(--line)}
.sector-modal .top-contrib .tc-hd{font-size:0.6875rem;color:var(--dim);margin-bottom:4px}.sector-modal .top-contrib .tc-sub{margin-left:6px;font-size:0.6875rem;opacity:.75}
.sector-modal .tp-row{display:grid;grid-template-columns:minmax(0,1fr) 5.4em 4.6em auto;align-items:center;gap:7px;font-size:0.6875rem;line-height:1.9}
.sector-modal .tp-nm{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.sector-modal .tp-d i{font-size:0.6875rem;opacity:.6;margin-left:1px;font-style:normal}.sector-modal .tp-p{font-size:0.6875rem;opacity:.85}
.sector-modal .card-right{overflow-x:auto;max-height:460px;overflow-y:auto}.sector-modal .card-tbl{width:100%;border-collapse:collapse;font-family:var(--font-ui);font-size:0.8125rem;min-width:560px}
.sector-modal .card-tbl th{text-align:center;font-weight:500;color:var(--dim);padding:3px 4px;border-bottom:0.5px solid var(--line);font-size:0.6875rem;position:sticky;top:0;background:var(--card);z-index:1}
.sector-modal .card-tbl td{padding:3px 4px;border-bottom:0.5px solid var(--line-soft);font-variant-numeric:tabular-nums;text-align:center}.sector-modal .card-tbl td.num{font-family:var(--font-mono)}
.sector-modal .card-tbl th:first-child,.sector-modal .card-tbl td:first-child{text-align:left;min-width:104px}.sector-modal .card-tbl tr:hover{background:var(--card2)}
.sector-modal .card-tbl th.sortable{cursor:pointer;user-select:none;white-space:nowrap}.sector-modal .card-tbl th.sortable:hover,.sector-modal .card-tbl th.sortable.on{color:var(--accent)}.sector-modal .card-tbl th.sortable.on{font-weight:600}
.sector-modal .card-tbl .pos{color:var(--up-ink)}.sector-modal .card-tbl .neg{color:var(--down-ink)}.sector-modal .card-tbl .flat{color:var(--dim)}
.sector-modal .card-tbl .dk,.sector-modal .card-tbl td .bd,.sector-modal .card-tbl .sg{display:inline-flex;align-items:center;justify-content:center;min-width:1.0625rem;height:1.0625rem;padding:0 3px;border-radius:2px;font-size:0.6875rem;line-height:1;vertical-align:middle}
.sector-modal .card-tbl .dk{margin-right:4px}.sector-modal .card-tbl .dk.bull{background:var(--up-bg);color:var(--up-solid)}.sector-modal .card-tbl .dk.bear{background:var(--down-bg);color:var(--down-solid)}
.sector-modal .card-tbl .dk.bull-half{background:transparent;color:var(--up-solid);border:0.5px dashed color-mix(in srgb,var(--up-solid) 45%,transparent)}
.sector-modal .card-tbl .dk.bear-half{background:transparent;color:var(--down-solid);border:0.5px dashed color-mix(in srgb,var(--down-solid) 45%,transparent)}
.sector-modal .card-tbl .dk-empty{background:transparent;color:transparent;border:0}.sector-modal .card-tbl .dkslot{display:inline-block;width:1.25rem}
.sector-modal .card-tbl td .bd{margin-left:5px;padding:0 4px;border:0.5px solid var(--line);color:var(--dim);background:transparent}.sector-modal .card-tbl .sg{margin-left:3px;border:1px solid;font-weight:600}
.sector-modal .card-tbl .sg-w{background:color-mix(in srgb,var(--fg) 4%,transparent);color:var(--dim);border-color:var(--line)}
.sector-modal .card-tbl .sg-y{background:color-mix(in srgb,var(--warn-solid) 16%,transparent);color:var(--warn-ink);border-color:color-mix(in srgb,var(--warn-solid) 50%,transparent)}
.sector-modal .card-tbl .sg-q{background:color-mix(in srgb,var(--p-cyan-300) 16%,transparent);color:var(--p-cyan-300);border-color:color-mix(in srgb,var(--p-cyan-300) 55%,transparent)}
.sector-modal .card-tbl .sg-r{background:var(--up-bg);color:var(--up-ink);border-color:color-mix(in srgb,var(--up-solid) 55%,transparent)}
.sector-modal .card-tbl .sg-b2,.sector-modal .card-tbl .sg-b3,.sector-modal .card-tbl .sg-b4{background:color-mix(in srgb,var(--accent) 12%,transparent);color:var(--accent-hover);border-color:color-mix(in srgb,var(--accent) 45%,transparent)}
.sector-modal .card-tbl .sg-mo{background:color-mix(in srgb,var(--p-purple-300) 16%,transparent);color:var(--p-purple-300);border-color:color-mix(in srgb,var(--p-purple-300) 55%,transparent)}
.sector-modal .card-tbl .sg-wk{background:color-mix(in srgb,var(--ochre) 14%,transparent);color:var(--ochre);border-color:color-mix(in srgb,var(--ochre) 45%,transparent)}
.sector-modal .card-tbl .sg-b1,.sector-modal .card-tbl .sg-zhu-w{background:transparent;color:inherit;border:1px dashed currentColor}
.sector-modal .card-tbl .sg-zhu-p{background:color-mix(in srgb,var(--p-purple-500) 16%,transparent);color:var(--p-purple-300);border-color:var(--p-purple-500)}
.sector-modal .card-tbl .sg-zhu-o{background:color-mix(in srgb,var(--mf-orange) 16%,transparent);color:var(--mf-orange);border-color:var(--mf-orange)}
.sector-modal .stk-click{cursor:pointer;border-bottom:0.5px dashed currentColor}.sector-modal .stk-click:hover{opacity:0.75}
.sector-modal .card-tbl td.ds-score{white-space:nowrap;font-family:var(--font-mono)}.sector-modal .card-tbl td.ds-score b{font-weight:600;color:var(--fg-strong)}.sector-modal .card-tbl td.ds-score .ds-g{margin-left:3px;font-style:normal;font-size:0.6875rem;font-weight:600}
.sector-modal .card-tbl .ds-g.g-S{color:var(--up)}.sector-modal .card-tbl .ds-g.g-A{color:var(--accent)}.sector-modal .card-tbl .ds-g.g-B{color:var(--fg)}.sector-modal .card-tbl .ds-g.g-C{color:var(--dim)}.sector-modal .card-tbl .ds-g.g-D{color:var(--down)}
.sector-modal .card-tbl .ds-ptag{display:inline-block;margin-left:3px;padding:0 4px;border-radius:2px;font-family:var(--font-ui);font-size:0.6875rem;line-height:1.45;vertical-align:middle}
.sector-modal .card-tbl .ds-ptag.p-core{background:var(--accent-light);color:var(--accent)}.sector-modal .card-tbl .ds-ptag.p-head{background:var(--warn-bg);color:var(--warn-ink,var(--warn))}.sector-modal .card-tbl .ds-ptag.p-tail{background:var(--card2);color:var(--dim)}.sector-modal .card-tbl .ds-ptag.p-red{background:var(--danger-bg);color:var(--danger-ink,var(--danger))}
.sector-modal .card-sub-score{margin-left:8px;font-size:0.6875rem;font-weight:400;color:var(--dim)}.sector-modal .card-sub-score.is-stale{color:var(--warn-ink)}.sector-modal .card-sub-score.is-off{color:var(--dim);opacity:.8}
.sector-modal .rb-empty,.sector-modal .loading{font-family:var(--font-ui);font-size:0.75rem;color:var(--dim);padding:8px 0}.sector-modal .loading{padding:10px 2px}
.sector-modal:not(.idx-inline) .modal{animation:secModalIn var(--fx-fast) var(--ease-out)}@keyframes secModalIn{from{opacity:.68;transform:translateY(4px)}to{opacity:1;transform:none}}
.sector-modal .sec-skel-wrap,.sector-modal .sec-body-wrap{position:relative}.sector-modal .sec-skel-spark{height:96px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.sector-modal .sec-skel-rows{display:flex;flex-direction:column;gap:8px;padding:6px 0}.sector-modal .sec-skel-row{height:18px;border-radius:var(--radius-sm);background:var(--card2);opacity:.85}
.sector-modal .sec-skel-row:nth-child(odd){width:94%}.sector-modal .sec-skel-row:nth-child(even){width:82%}
.sector-modal .sec-body-veil{position:absolute;inset:0;z-index:8;display:flex;align-items:center;justify-content:center;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--card) 78%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur)}
.sector-modal .sec-veil-pill{display:inline-flex;align-items:center;gap:8px;padding:7px 14px;border-radius:var(--radius-md);background:var(--card);color:var(--fg-strong);border:var(--border-w) var(--border-style) var(--border-color);box-shadow:var(--shadow-pop);font-size:0.75rem;font-weight:500}
.sector-modal .sec-spin{width:15px;height:15px;border-radius:50%;flex:none;border:2px solid color-mix(in srgb,var(--accent) 28%,transparent);border-top-color:var(--accent);animation:secSpin 760ms linear infinite}@keyframes secSpin{to{transform:rotate(360deg)}}
.sector-card .sec-stage{position:relative;min-height:120px;container-type:inline-size;container-name:sec-stage}.sector-card .sec-stage.is-loading{opacity:.58;transition:opacity var(--fx-fast) var(--ease-out)}
.sector-card .sec-stage.is-enter{animation:secPaneIn var(--fx-fast) var(--ease-out)}@keyframes secPaneIn{from{opacity:.65;transform:translateY(4px)}to{opacity:1;transform:none}}
@container (max-width:1180px){.sector-card .panels,.sector-card .panels:not(.idx),.sector-card .panels.idx{grid-template-columns:minmax(0,1fr)}}
@container (max-width:840px){.sector-card .viz-grids{grid-template-columns:minmax(0,1fr)}}
@container (max-width:680px){
  .sector-card .panels:not(.idx) .row-hd,.sector-card .panels:not(.idx) .col-hd,.sector-card .row-hd,.sector-card .col-hd{grid-template-columns:1.875rem 1.375rem minmax(0,1fr) 3.375rem 3.375rem 4.125rem 0.75rem}
  .sector-card .row-hd .weight,.sector-card .col-hd .ch-wt,.sector-card .hits,.sector-card .th-hits,.sector-card .score,.sector-card .ch-sc,.sector-card .row-hd .delta,.sector-card .col-hd .ch-dl{display:none}
  .sector-card .col-hd .ch-ap{grid-column:4}.sector-card .col-hd .ch-rl{grid-column:5}.sector-card .col-hd .ch-mn{grid-column:6}
}
@media (max-width:1180px){.sector-card .panels:not(.idx){grid-template-columns:minmax(0,1fr)}}
@media (max-width:1100px){
  .sector-card .panels.idx{grid-template-columns:minmax(0,1fr)}
  .sector-card .row-hd,.sector-card .col-hd{grid-template-columns:2rem 1.625rem minmax(0,1fr) 2.9rem 3.375rem 3.375rem 3.375rem 4.25rem 2.875rem 0.75rem}
  .sector-card .row-hd .weight,.sector-card .col-hd .ch-wt{display:none}
  .sector-card .col-hd .ch-dl{grid-column:5}.sector-card .col-hd .ch-ap{grid-column:6}.sector-card .col-hd .ch-rl{grid-column:7}.sector-card .col-hd .ch-mn{grid-column:8}.sector-card .col-hd .th-hits{grid-column:9}
}
@media (max-width:900px){.sector-modal .card-body,.sector-card .panels{grid-template-columns:minmax(0,1fr)}}
@media (max-width:760px){.sector-card .viz-grids{grid-template-columns:minmax(0,1fr)}}
@media (max-width:700px){
  .sector-modal{padding:10px}.sector-modal .modal{max-height:92vh;padding:10px 12px 12px}
  .sector-card .row-hd,.sector-card .col-hd{grid-template-columns:1.875rem 1.375rem minmax(0,1fr) 3.375rem 3.375rem 4.125rem 0.75rem}
  .sector-card .hits,.sector-card .th-hits,.sector-card .score,.sector-card .ch-sc,.sector-card .row-hd .delta,.sector-card .col-hd .ch-dl{display:none}
  .sector-card .col-hd .ch-ap{grid-column:4}.sector-card .col-hd .ch-rl{grid-column:5}.sector-card .col-hd .ch-mn{grid-column:6}
}
.sec-cp-pill{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--accent) 44%,var(--line));background:var(--accent-bg);color:var(--accent-ink);font-size:0.6875rem;font-weight:600;cursor:pointer;font-family:inherit;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sec-cp-pill:hover{border-color:var(--accent)}
html[data-userfx="off"] .sector-card .vq-tf,html[data-userfx="off"] .sector-card .vq-tg{display:none}
html[data-userfx="off"] .sector-modal:not(.idx-inline) .modal,html[data-userfx="off"] .sector-card .sec-stage.is-enter,html[data-userfx="off"] .sector-modal .sec-spin{animation:none}
html[data-userfx="off"] .sector-card .seg-btn,html[data-userfx="off"] .sector-card .step,html[data-userfx="off"] .sector-card .sd-item,html[data-userfx="off"] .sector-card .chip,html[data-userfx="off"] .sector-card .row-hd,html[data-userfx="off"] .sector-card .viz-cell,html[data-userfx="off"] .sector-card .vq-bar .vz-grp button,html[data-userfx="off"] .sector-card .sec-stage.is-loading,html[data-userfx="off"] .sector-modal .cp-btn,html[data-userfx="off"] .sector-modal .card-refresh,html[data-userfx="off"] .sector-modal .card-x,html[data-userfx="off"] .sec-cp-pill{transition:none}
@media (prefers-reduced-motion:reduce){.sector-card .vq-tf,.sector-card .vq-tg{display:none}.sector-modal:not(.idx-inline) .modal,.sector-card .sec-stage.is-enter{animation:none}.sector-modal .sec-spin{animation:none;opacity:.75}.sector-card .seg-btn,.sector-card .step,.sector-card .sd-item,.sector-card .chip,.sector-card .row-hd,.sector-card .viz-cell,.sector-card .vq-bar .vz-grp button,.sector-card .sec-stage.is-loading,.sector-modal .cp-btn,.sector-modal .card-refresh,.sector-modal .card-x,.sec-cp-pill{transition:none}}
`;

export function injectCardCss(doc) {
  if (doc.getElementById('sector-legacy-css')) return;
  doc.head.appendChild(Object.assign(doc.createElement('style'), { id: 'sector-legacy-css', textContent: CARD_CSS }));
}
