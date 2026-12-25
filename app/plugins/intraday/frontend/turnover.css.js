// intraday 卡 · 板块轨迹左窄侧栏（两市成交额单列 3 卡）+ 左右分栏样式
import { injectCss } from './css.js';

export const TURNOVER_CSS = `
.it-card .it-sector-split{display:grid;grid-template-columns:minmax(275px,315px) minmax(0,1fr);gap:12px;align-items:start}
.it-card .it-turnover-host{display:flex;flex-direction:column;gap:6px;min-width:0}
.it-card .to-cards{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;align-items:stretch}
.it-card .it-to-card{background:color-mix(in srgb,var(--card2) 86%,var(--card));border:1px solid var(--line-soft);border-radius:var(--radius-md);padding:9px 11px;min-width:0;display:flex;flex-direction:column;justify-content:space-between}
.it-card .it-to-card .it-to-h{color:var(--dim);font-size:0.73rem;font-weight:600;margin-bottom:4px}
.it-card .it-to-card .src{font-size:0.67rem;line-height:1.4;color:var(--dim);margin-top:4px}
.it-card .it-to-card .it-tbl-b{width:100%;min-width:0;max-width:none;font-size:0.74rem}
.it-card .it-to-card .it-tbl-b th,.it-card .it-to-card .it-tbl-b td{padding:3px 4px}
.it-card .it-to-card .it-tbl-b th:first-child,.it-card .it-to-card .it-tbl-b td:first-child{padding-right:8px}
.it-card .it-to-card .it-tbl-b td.n,.it-card .it-to-card .it-tbl-b th.n{width:auto}
.it-card .to-cards .to-chart{flex:1;height:auto;min-height:54px}
.it-card .to-chart{display:block;width:100%;height:54px;background:var(--card);border-radius:var(--radius-sm)}
.it-card .to-chart .to-today,.it-card .to-chart .to-prev,.it-card .to-chart .to-mid{vector-effect:non-scaling-stroke}
.it-card .to-chart .to-today{fill:none;stroke:var(--accent);stroke-width:1.6}
.it-card .to-chart .to-prev{fill:none;stroke:var(--dim);stroke-width:1.2;stroke-dasharray:4 3}
.it-card .to-chart .to-mid{stroke:var(--line-soft);stroke-width:1}
.it-card .to-kv{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-top:4px}
.it-card .to-kv .to-lab{color:var(--dim);font-size:0.73rem;white-space:nowrap}
.it-card .to-kv .to-val{font-weight:700;font-size:0.92rem;text-align:right;font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.it-card .to-kv .up{color:var(--up)}
.it-card .to-kv .down{color:var(--down)}
.it-card .it-macro-top .it-turnover-host{flex:1 1 auto;justify-content:space-between;gap:4px}
.it-card .it-macro-top .to-cards{grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);gap:8px;flex:1 1 auto;align-items:stretch}
.it-card .it-macro-top .to-cards > .it-to-card:nth-child(3){grid-column:2;grid-row:1 / span 2}
.it-card .it-macro-top .it-to-card{padding:7px 9px}
.it-card .it-macro-top .it-to-card .it-to-h{font-size:0.71rem;margin-bottom:3px}
.it-card .it-macro-top .to-cards .to-chart{min-height:84px;max-height:112px}
.it-card .it-macro-top .it-to-card .it-tbl-b{font-size:0.72rem}
.it-card .it-macro-top .it-to-card .it-tbl-b th,.it-card .it-macro-top .it-to-card .it-tbl-b td{padding:2px 4px;line-height:1.3}
.it-card .it-macro-top .to-kv{margin-top:3px}
.it-card .it-macro-top .to-kv .to-val{font-size:0.86rem}
@media (max-width:1180px){.it-card .it-macro-top .to-cards{grid-template-columns:minmax(0,1fr)}.it-card .it-macro-top .to-cards > .it-to-card:nth-child(3){grid-column:auto;grid-row:auto}}
@media (max-width:1024px){.it-card .it-sector-split{grid-template-columns:minmax(0,1fr)}}
@container (max-width:1040px){.it-card .it-sector-split{grid-template-columns:minmax(0,1fr)}}
@container (max-width:720px){.it-card .it-macro-top .to-cards{grid-template-columns:minmax(0,1fr)}.it-card .it-macro-top .to-cards > .it-to-card:nth-child(3){grid-column:auto;grid-row:auto}}
`;

export const injectTurnoverCss = (doc) => injectCss('intraday-turnover-css', TURNOVER_CSS, doc);
