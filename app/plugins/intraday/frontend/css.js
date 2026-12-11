// 盘中卡主样式（从 frontend.js 拆出）

const STYLE_ID = 'intraday-card-css';
const CSS = [
  '.it-card{display:flex;flex-direction:column;gap:12px;color:var(--fg);min-width:0}',
  '.it-top{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}',
  '.it-title{font-size:1rem;font-weight:600;color:var(--fg-strong)}',
  '.it-badge{display:inline-block;padding:1px 9px;border-radius:var(--radius-pill);background:var(--card2);color:var(--dim);font-size:0.72rem;white-space:nowrap}',
  '.it-badge.ok{background:var(--down-bg);color:var(--down-ink,var(--down))}',
  '.it-badge.warn{background:var(--warn-bg);color:var(--warn-ink,var(--warn))}',
  '.it-badge.danger{background:var(--danger-bg);color:var(--danger-ink,var(--danger))}',
  '.it-sub{color:var(--dim);font-size:0.72rem;margin-left:auto;font-variant-numeric:tabular-nums}',
  '.it-btn{border:var(--border-w) var(--border-style) var(--border-color);background:transparent;color:var(--fg);border-radius:var(--radius-sm);padding:3px 10px;font-size:0.72rem;font-family:inherit;cursor:pointer;white-space:nowrap}',
  '.it-btn:hover{background:var(--card2)}',
  '.it-btn:disabled{opacity:.45;cursor:not-allowed}',
  '.it-err{padding:6px 9px;border-radius:var(--radius-sm);background:var(--danger-bg);color:var(--danger-ink,var(--danger));font-size:0.75rem;line-height:1.5;word-break:break-word}',
  '.it-warn{padding:6px 9px;border-radius:var(--radius-sm);background:var(--warn-bg);color:var(--warn-ink,var(--warn));font-size:0.75rem;line-height:1.5}',
  '.it-sec{border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-lg);background:color-mix(in srgb,var(--card) 78%,transparent);backdrop-filter:blur(var(--pop-blur,16px));padding:12px 14px;box-shadow:var(--shadow-card),var(--card-hairline);min-width:0}',
  '.it-sec.it-sec-hero{border:0;background:transparent;backdrop-filter:none;box-shadow:none;padding:0}',
  '.it-sec.it-sec-matrix{padding:12px 14px 14px}',
  '.it-wb-panel > .it-sec + .it-sec,.it-wb-panel > .sess-line + .it-sec{margin-top:12px}',
  '.it-sec-hd{display:flex;align-items:baseline;gap:8px;font-size:0.72rem;color:var(--dim);margin-bottom:8px;flex-wrap:wrap}',
  '.it-sec-hd b{color:var(--accent);font-size:0.9375rem;font-weight:700}',
  '.it-sec-n{display:none}',
  '.it-muted{color:var(--dim);font-size:0.74rem;line-height:1.55}',
  '.it-src{font-size:0.66rem;color:var(--dim);line-height:1.6}',
  '.it-up{color:var(--up)}', '.it-down{color:var(--down)}',
  '.it-n{font-variant-numeric:tabular-nums}',
  // 卡内分段标题（同卡两段内容之间）：持仓卡里分「AMV 摘要 / 持仓表」，轨迹卡里分「摘要 / 逐码脉冲」
  '.it-split-hd{margin:10px 0 6px;padding-top:8px;border-top:1px solid var(--line-soft);color:var(--dim);font-size:0.72rem}',
  // ---- 顶部两栏（旧页 1547-1556 `.top-split`）：左窄=两市成交额（3 小卡竖排填满）/ 右宽=板块轮动
  //      列宽逐字照旧页：minmax(190px,0.6fr) 1.7fr；1476 宽下实测 389.7 | 1104.3
  '.it-split{display:grid;grid-template-columns:minmax(190px,0.6fr) 1.7fr;gap:12px;align-items:stretch}',
  '.it-split > .it-sec{display:flex;flex-direction:column;min-width:0}',
  // ---- 冰点卡（旧页 1568-1613 `.panic-wrap`）：三段分栏 132 | 分项竖排 | 图
  //      颜色仍走 token（旧页那四个 ice/cold/warm 裸 hex 属主题化前遗留，不进卡片）
  '.it-panic{display:grid;grid-template-columns:132px minmax(230px,0.85fr) minmax(280px,1.5fr);gap:12px;align-items:stretch}',
  '.it-panic-hero{display:flex;flex-direction:column;gap:3px;justify-content:center;min-width:0}',
  '.it-panic-lab{font-size:0.72rem;color:var(--dim);letter-spacing:.04em}',
  '.it-panic-val{font-size:2.65rem;font-weight:700;line-height:1.02;font-variant-numeric:tabular-nums}',
  '.it-panic-val.ice{color:var(--danger)}',
  '.it-panic-val.cold{color:var(--warn)}',
  '.it-panic-val.normal{color:var(--fg-strong)}',
  '.it-panic-val.warm{color:var(--accent)}',
  '.it-panic-val.hot{color:var(--up)}',
  '.it-pb-state{display:inline-block;align-self:flex-start;padding:1px 9px;border-radius:var(--radius-pill);font-size:0.8125rem;font-weight:600;border:1px solid transparent}',
  '.it-pb-state.ice{color:var(--danger-ink,var(--danger));border-color:var(--danger);background:var(--danger-bg)}',
  '.it-pb-state.cold{color:var(--warn-ink,var(--warn));border-color:var(--warn);background:var(--warn-bg)}',
  '.it-pb-state.normal{color:var(--dim);border-color:var(--line);background:var(--line-soft)}',
  '.it-pb-state.warm{color:var(--accent-ink,var(--accent));border-color:var(--accent);background:var(--accent-bg)}',
  '.it-pb-state.hot{color:var(--up-ink,var(--up));border-color:var(--up);background:var(--up-bg)}',
  // ---- 冰点卡分项（旧页 1584-1598 `.panic-items` / `.panic-item`）：竖排、左侧按分位能量柱
  '.it-pitems{display:flex;flex-direction:column;justify-content:center;gap:6px;min-width:0}',
  '.it-pitem{position:relative;display:grid;grid-template-columns:minmax(66px,1fr) auto auto;gap:8px;align-items:baseline;background:var(--card2);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-sm);padding:5px 9px;min-width:0}',
  '.it-pitem::before{content:"";position:absolute;left:0;top:0;bottom:0;width:var(--pq,0%);background:var(--accent);opacity:.16;border-radius:inherit;pointer-events:none}',
  '.it-pitem > *{position:relative;z-index:1}',
  '.it-pitem-k{color:var(--dim);font-size:0.78rem;white-space:nowrap}',
  '.it-pitem-c{color:var(--dim);font-size:0.7rem;margin-left:4px}',
  '.it-pitem-v{font-size:1rem;font-weight:700;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}',
  '.it-pitem-q{font-size:0.72rem;color:var(--dim);text-align:right;white-space:nowrap;min-width:66px;font-variant-numeric:tabular-nums}',
  '.it-pchart-box{display:flex;flex-direction:column;justify-content:center;min-width:0;cursor:pointer}',
  // ---- 冰点卡·当日快照视图（2026-11-18 标注 N20261118-184104-9，点击图区切换）
  '.it-pday{display:flex;flex-direction:column;gap:6px;background:var(--card2);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-sm);padding:8px 10px;min-width:0}',
  // 2026-11-19（主人）：「也像日线一样加上悬停」——当日图也需要相对定位的包层放光标读数卡
  '.it-pd-wrap{position:relative}',
  // 当日走势空态（2026-11-18）：当日分时未落盘时如实说明，不画假曲线
  '.it-pday-empty{font-size:0.78rem;color:var(--dim);line-height:1.65}',
  '.it-pday-h{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}',
  '.it-pday-v{font-size:1.6rem;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.05}',
  '.it-pday-d{font-size:0.75rem;color:var(--dim)}',
  '.it-pday-rows{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 12px}',
  '.it-pday-row{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:8px;align-items:baseline;font-size:0.78rem;min-width:0}',
  '.it-pday-row .k{color:var(--dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
  '.it-pday-row .v{font-weight:600;font-variant-numeric:tabular-nums;white-space:nowrap}',
  '.it-pday-row .q{color:var(--dim);font-size:0.7rem;white-space:nowrap}',
  '.it-pday-foot{font-size:0.7rem;color:var(--dim);line-height:1.5}',
  '.it-pchart-legend{display:flex;flex-wrap:wrap;gap:10px;color:var(--dim);font-size:0.7rem;margin-bottom:2px}',
  '.it-pfoot{display:flex;gap:4px 14px;flex-wrap:wrap;font-size:0.7rem;color:var(--dim);margin-top:6px}',
  '.it-pfoot b{color:var(--fg);font-weight:600}',
  '.it-chart{width:100%;height:auto;display:block}',
  // 恐慌曲线：旧页 1608 `.panic-chart{width:100%;height:auto}`——旧页不限宽（图独占 843 宽一栏，
  // 宽屏下自然受限）；原先 v2 用 max-width:660 是因为当时分项横排把图挤窄了，三栏修正后不再需要
  '.it-pchart{width:100%;height:auto;display:block}',
  '.it-lg{display:inline-flex;align-items:center;gap:4px}',
  '.it-lg i{width:14px;height:0;border-top-width:2px;border-top-style:solid;display:inline-block}',
  '.it-lg i.lg-panic{border-top-color:var(--dim)}',
  '.it-lg i.lg-alla{border-top:0;width:10px;height:10px;border-radius:2px;opacity:.55;display:inline-block}',
  '.it-pc-wrap{position:relative}',
  '.it-pc-tip{position:absolute;top:4px;pointer-events:none;display:flex;flex-direction:column;gap:1px;padding:5px 8px;border-radius:6px;background:var(--card);border:1px solid var(--line);font-size:11px;line-height:1.45;color:var(--fg);white-space:nowrap;z-index:6;transform:translateX(-50%)}',
  '.it-pc-tip[hidden]{display:none}',
  '.it-pc-tip b{font-weight:600}',
  '.it-lg i.lg-ldc{border-top-color:var(--accent)}',
  // 2026-10-31（主人标注 63）：涨停家数分位线用 --warn，与跌停线（--accent）成对但不撞色
  '.it-lg i.lg-luc{border-top-color:var(--warn);opacity:.85}',
  '.it-lg i.lg-ice{height:6px;width:6px;border:0;border-radius:50%;background:var(--danger)}',
  // ---- 通用表（旧页 969-978：table 0.8125rem / --d-cellpad 6px 8px；2026-10-25 排版对齐时按要求补）
  '.it-tbl{width:100%;max-width:520px;border-collapse:collapse;font-size:0.8125rem;font-variant-numeric:tabular-nums}',
  '.it-tbl th{text-align:left;font-weight:400;color:var(--dim);font-size:0.8125rem;padding:6px 8px;border-bottom:1px solid var(--line-soft);white-space:nowrap}',
  '.it-tbl td{padding:6px 8px;border-bottom:1px solid var(--line-soft)}',
  '.it-tbl th.n,.it-tbl td.n{text-align:right;white-space:nowrap}',
  '.it-tbl-b{width:auto;min-width:240px;max-width:380px}',
  '.it-tbl-b th:first-child,.it-tbl-b td:first-child{padding-right:28px}',
  '.it-tbl-b td.n,.it-tbl-b th.n{width:88px}',
  '.it-tbl tr.it-row{cursor:pointer}',
  '.it-tbl tr.it-row:hover td{background:var(--card2)}',
  '.it-tbl tr.it-on td{background:var(--accent-bg)}',
  '.it-code{color:var(--dim);font-size:0.64rem;margin-left:4px}',
  // ---- AMV
  '.it-amv{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:10px}',
  '.it-amv-main{background:var(--card2);border-radius:var(--radius-md);padding:7px 10px;min-width:0}',
  '.it-amv-v{font-size:1.35rem;font-weight:600;font-variant-numeric:tabular-nums;line-height:1.25}',
  '.it-amv-l{font-size:0.68rem;color:var(--dim)}',
  '.it-idx{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:4px 10px;margin-top:6px}',
  '.it-idx-i{display:flex;gap:6px;align-items:baseline;font-size:0.72rem;min-width:0}',
  '.it-idx-n{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--fg)}',
  '.it-idx-v{font-variant-numeric:tabular-nums;flex:0 0 auto}',
  '.it-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,240px));gap:8px 14px;margin-top:8px;justify-content:start}',
  '.it-list{display:flex;flex-direction:column;gap:2px;font-size:0.72rem;max-width:240px}',
  '.it-li{display:flex;gap:6px;align-items:baseline}',
  '.it-li .t{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
  '.it-li .v{flex:0 0 auto;font-variant-numeric:tabular-nums;margin-left:auto}',
  // ---- 轨迹 / 脉冲
  '.it-track{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr);gap:10px}',
  '.it-kv{display:flex;gap:10px;flex-wrap:wrap;font-size:0.72rem;color:var(--dim)}',
  '.it-kv b{color:var(--fg);font-weight:500;font-variant-numeric:tabular-nums}',
  '.it-pulse{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,220px));gap:6px 10px;justify-content:start}',
  '.it-pc{background:var(--card2);border-radius:var(--radius-sm);padding:5px 7px;min-width:0}',
  '.it-pc-hd{display:flex;gap:5px;align-items:baseline;font-size:0.7rem;min-width:0}',
  '.it-pc-n{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
  '.it-pc-v{font-variant-numeric:tabular-nums;flex:0 0 auto}',
  '.it-pc-sub{font-size:0.62rem;color:var(--dim);font-variant-numeric:tabular-nums}',
  '@media (max-width:1100px){.it-split{grid-template-columns:minmax(0,1fr)}.it-panic{grid-template-columns:110px minmax(200px,1fr)}.it-pchart-box{grid-column:1 / -1}}',
  '@media (max-width:760px){.it-panic{grid-template-columns:minmax(0,1fr)}.it-amv{grid-template-columns:minmax(0,1fr)}.it-track{grid-template-columns:minmax(0,1fr)}}',
].join('\n');

export function injectMainCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d || d.getElementById(STYLE_ID)) return;
  const s = d.createElement('style');
  s.id = STYLE_ID;
  s.textContent = CSS;
  d.head.appendChild(s);
}
