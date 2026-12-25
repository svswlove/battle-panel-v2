// intraday 卡 · 两市量能 · 市场广度一体卡样式（100% themes.css 语义 token，零裸色、零硬编码时长、合成器 scaleX）
import { injectCss } from './css.js';

export const TURNOVER_CSS = `
.it-card .it-sector-split{display:grid;grid-template-columns:minmax(275px,315px) minmax(0,1fr);gap:12px;align-items:start}
.it-card .it-turnover-host{display:flex;flex-direction:column;gap:5px;min-width:0}
.it-card .to-cards{display:grid;grid-template-columns:minmax(0,1fr);gap:7px;align-items:stretch}
.it-card .it-to-card{background:color-mix(in srgb,var(--card2) 86%,var(--card));border:1px solid var(--line-soft);border-radius:var(--radius-md);padding:8px 10px;min-width:0;display:flex;flex-direction:column;justify-content:space-between;gap:5px}
.it-card .it-to-card .it-to-h{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;color:var(--dim);font-size:0.72rem;font-weight:600;margin-bottom:1px}
.it-card .to-hd-sub{font-size:0.66rem;font-weight:500;color:var(--dim);font-family:var(--font-num);font-variant-numeric:tabular-nums}
.it-card .to-delta-pill{display:inline-flex;align-items:center;padding:1px 7px;border-radius:var(--radius-pill);font-size:0.67rem;font-weight:600;font-family:var(--font-num);font-variant-numeric:tabular-nums;background:var(--card);color:var(--dim);border:1px solid var(--line-soft);white-space:nowrap}
.it-card .to-delta-pill.is-up{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up) 36%,transparent)}
.it-card .to-delta-pill.is-dn{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down) 36%,transparent)}
.it-card .it-to-card .src,.it-card .to-foot{font-size:0.66rem;line-height:1.35;color:var(--dim)}
.it-card .it-to-card .it-tbl-b{width:100%;min-width:0;max-width:none;font-size:0.73rem}
.it-card .it-to-card .it-tbl-b th,.it-card .it-to-card .it-tbl-b td{padding:3px 4px}
.it-card .it-to-card .it-tbl-b th:first-child,.it-card .it-to-card .it-tbl-b td:first-child{padding-right:8px}
.it-card .it-to-card .it-tbl-b td.n,.it-card .it-to-card .it-tbl-b th.n{width:auto}
.it-card .to-cards .to-chart{flex:1;height:auto;min-height:54px}
.it-card .to-chart{display:block;width:100%;height:56px;background:var(--card);border-radius:var(--radius-sm);border:1px solid var(--line-soft)}
.it-card .to-chart .to-today,.it-card .to-chart .to-prev,.it-card .to-chart .to-mid{vector-effect:non-scaling-stroke}
.it-card .to-chart .to-today{fill:none;stroke:var(--chart-1,var(--accent));stroke-width:1.95;stroke-linecap:round;stroke-linejoin:round}
.it-card .to-chart .to-today-dot{fill:var(--chart-1,var(--accent));stroke:var(--card);stroke-width:1.1}
.it-card .to-chart .to-prev{fill:none;stroke:var(--chart-2,var(--warn));stroke-width:1.3;stroke-dasharray:4 3;opacity:0.88}
.it-card .to-chart .to-mid{stroke:var(--line);stroke-width:1;stroke-dasharray:2 3}
.it-card .to-chart-meta{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:0.65rem;color:var(--dim);font-variant-numeric:tabular-nums}
.it-card .to-sw-cur,.it-card .to-sw-prev{display:inline-block;width:10px;height:0;vertical-align:middle;margin:0 3px 1px 4px}
.it-card .to-sw-cur{border-top:2px solid var(--chart-1,var(--accent));margin-left:0}
.it-card .to-sw-prev{border-top:1.6px dashed var(--chart-2,var(--warn))}
.it-card .to-kv{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-top:2px}
.it-card .to-kv .to-lab{color:var(--dim);font-size:0.72rem;white-space:nowrap}
.it-card .to-kv .to-val{font-weight:700;font-size:0.9rem;text-align:right;font-family:var(--font-mono);font-variant-numeric:tabular-nums;color:var(--fg-strong)}
.it-card .to-kv .up{color:var(--up)}
.it-card .to-kv .down{color:var(--down)}

.it-card .to-c-breadth{gap:7px}
.it-card .to-tri-box{display:flex;flex-direction:column;gap:4px}
.it-card .to-tri-nums{display:flex;align-items:baseline;justify-content:space-between;gap:6px;font-size:0.72rem;font-family:var(--font-num);font-variant-numeric:tabular-nums}
.it-card .to-tri-nums .is-up{color:var(--up-ink,var(--up))}
.it-card .to-tri-nums .is-flat{color:var(--dim);font-size:0.68rem}
.it-card .to-tri-nums .is-dn{color:var(--down-ink,var(--down))}
.it-card .to-tri-nums b{font-size:0.84rem;font-weight:700}
.it-card .to-tri-nums em{font-style:normal;font-size:0.67rem;opacity:0.86;margin:0 2px}
.it-card .to-tri-wrap{position:relative;padding:2px 0}
.it-card .to-tri-bar{display:flex;height:7px;border-radius:var(--radius-pill);overflow:hidden;gap:1.5px;background:var(--card)}
.it-card .to-tri-seg{display:block;height:100%;min-width:2px}
.it-card .to-tri-seg.is-up{background:var(--up)}
.it-card .to-tri-seg.is-flat{background:color-mix(in srgb,var(--dim) 45%,var(--card3))}
.it-card .to-tri-seg.is-dn{background:var(--down)}
.it-card .to-gate-tick{position:absolute;top:0;bottom:0;width:2px;background:var(--fg-strong);border-radius:1px;transform:translateX(-50%);box-shadow:0 0 0 1px var(--card);pointer-events:none}
.it-card .to-tri-sub{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:0.66rem;color:var(--dim);font-variant-numeric:tabular-nums}
.it-card .to-tri-sub b{color:var(--fg-strong);font-weight:600}
.it-card .to-tri-sub b.up{color:var(--up)}
.it-card .to-tri-sub b.down{color:var(--down)}
.it-card .to-gate-ok{color:var(--up-ink,var(--up));font-weight:600}

.it-card .to-bfly{display:flex;flex-direction:column;gap:3.5px;padding:5px 7px;background:var(--card);border:1px solid var(--line-soft);border-radius:var(--radius-sm)}
.it-card .to-bf-row{display:grid;grid-template-columns:40px minmax(0,1fr) 38px minmax(0,1fr) 40px;align-items:center;gap:6px;font-size:0.69rem;font-family:var(--font-mono);font-variant-numeric:tabular-nums;line-height:1.25}
.it-card .to-bf-n{color:var(--dim);font-weight:600;white-space:nowrap}
.it-card .to-bf-n:first-child{text-align:right}
.it-card .to-bf-n:last-child{text-align:left}
.it-card .to-bf-n.is-up{color:var(--up-ink,var(--up))}
.it-card .to-bf-n.is-dn{color:var(--down-ink,var(--down))}
.it-card .to-bf-lbl{text-align:center;color:var(--dim);font-family:var(--font-num);font-size:0.66rem;white-space:nowrap}
.it-card .to-bf-trk{position:relative;display:block;height:6px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card2) 88%,var(--line-soft));overflow:hidden}
.it-card .to-bf-fill{display:block;width:100%;height:100%;border-radius:var(--radius-pill);transform:scaleX(var(--bf,0));transition:transform var(--fx-base) var(--ease-out)}
.it-card .to-bf-trk.is-l .to-bf-fill{transform-origin:right center}
.it-card .to-bf-trk.is-r .to-bf-fill{transform-origin:left center}
.it-card .to-bf-fill.is-up{background:var(--up)}
.it-card .to-bf-fill.is-dn{background:var(--down)}
.it-card .to-bf-empty{padding:7px 9px;border-radius:var(--radius-sm);background:var(--card);border:1px dashed var(--line);color:var(--dim);font-size:0.68rem;line-height:1.45;text-align:center}

.it-card .to-pills{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
.it-card .to-pill{display:flex;flex-direction:column;justify-content:space-between;gap:1px;padding:5px 8px;border-radius:var(--radius-sm);background:var(--card);border:1px solid var(--line-soft);min-width:0}
.it-card .to-pill.is-muted{opacity:0.64;border-style:dashed}
.it-card .to-pill-top{display:flex;align-items:baseline;justify-content:space-between;gap:4px;min-width:0}
.it-card .to-pill-k{font-size:0.67rem;color:var(--dim);white-space:nowrap}
.it-card .to-pill-v{font-size:0.9rem;font-weight:700;color:var(--fg-strong);font-family:var(--font-mono);font-variant-numeric:tabular-nums;white-space:nowrap}
.it-card .to-pill-v small{font-size:0.68rem;font-weight:600;color:var(--dim);margin-left:3px}
.it-card .to-pill-v.is-up{color:var(--up-ink,var(--up))}
.it-card .to-pill-v.is-dn{color:var(--down-ink,var(--down))}
.it-card .to-pill-d{font-size:0.63rem;color:var(--dim);font-family:var(--font-num);font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

.it-card .it-macro-top .it-turnover-host{flex:1 1 auto;justify-content:space-between;gap:4px}
.it-card .it-macro-top .to-cards{grid-template-columns:minmax(0,1.08fr) minmax(0,1fr);gap:7px;flex:1 1 auto;align-items:stretch}
.it-card .it-macro-top .to-cards > .to-c-breadth{grid-column:1 / -1}
.it-card .it-macro-top .it-to-card{padding:7px 9px}
.it-card .it-macro-top .it-to-card .it-to-h{font-size:0.71rem;margin-bottom:1px}
.it-card .it-macro-top .to-cards .to-chart{min-height:54px;max-height:70px}
.it-card .it-macro-top .to-kv{margin-top:2px}
.it-card .it-macro-top .to-kv .to-val{font-size:0.85rem}
@media (max-width:1180px){.it-card .it-macro-top .to-cards{grid-template-columns:minmax(0,1fr)}.it-card .it-macro-top .to-cards > .to-c-breadth{grid-column:auto}}
@media (max-width:1024px){.it-card .it-sector-split{grid-template-columns:minmax(0,1fr)}}
@container (max-width:1040px){.it-card .it-sector-split{grid-template-columns:minmax(0,1fr)}}
@container (max-width:680px){.it-card .it-macro-top .to-cards{grid-template-columns:minmax(0,1fr)}.it-card .it-macro-top .to-cards > .to-c-breadth{grid-column:auto}.it-card .to-pills{grid-template-columns:minmax(0,1fr)}}
html[data-userfx="off"] .it-card .to-bf-fill{transition:none}
@media (prefers-reduced-motion:reduce){.it-card .to-bf-fill{transition:none}}
`;

export const injectTurnoverCss = (doc) => injectCss('intraday-turnover-css', TURNOVER_CSS, doc);
