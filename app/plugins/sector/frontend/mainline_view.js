// 板块卡片 · 0AMV 主线作战台（状态战情室 + 主线/龙头中军徽标，零裸色）
import { el, esc } from './board.js';
import { ensureMlV3Css, isV3Doc, renderMacroThemesSection } from './mainline_v3.js';

const ML_STYLE_ID = 'sector-mainline-css';
export const ML_CSS = `
.sector-card .ml-badge,.sector-modal .ml-badge,.sector-card .role-badge,.sector-modal .role-badge,.sector-card .sec-live-badge,.sector-modal .sec-live-badge{display:inline-flex;align-items:center;justify-content:center;flex:none;white-space:nowrap;line-height:1;font-weight:600;border:1px solid transparent;vertical-align:middle}
.sector-card .ml-badge,.sector-modal .ml-badge{height:1.125rem;padding:0 5px;border-radius:3px;margin-left:4px;font-size:0.6875rem}
.sector-card .role-badge,.sector-modal .role-badge{height:1.05rem;padding:0 4px;border-radius:2px;margin-left:3px;font-size:0.6875rem}
.sector-card .ml-badge.ml-accel,.sector-modal .ml-badge.ml-accel,.sector-card .role-badge.role-leader,.sector-modal .role-badge.role-leader,.sector-modal .sg.sg-lp,.sector-card .sec-regime-pill.bull,.sector-card .ml-regime.bull{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 45%,transparent)}
.sector-card .ml-badge.ml-pullback,.sector-modal .ml-badge.ml-pullback,.sector-card .sec-live-badge.is-close,.sector-modal .sec-live-badge.is-close{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 50%,transparent)}
.sector-card .ml-badge.ml-watch,.sector-modal .ml-badge.ml-watch,.sector-modal .sg.sg-db,.sector-card .sec-live-badge,.sector-modal .sec-live-badge{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent-solid) 42%,transparent)}
.sector-card .ml-badge.ml-broken,.sector-modal .ml-badge.ml-broken,.sector-card .sec-regime-pill.bear,.sector-card .ml-regime.bear{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down-solid) 45%,transparent)}
.sector-card .ml-badge.ml-broken,.sector-modal .ml-badge.ml-broken{border-style:dashed}
.sector-card .role-badge.role-core,.sector-modal .role-badge.role-core{background:color-mix(in srgb,var(--p-purple-500) 16%,transparent);color:var(--p-purple-300);border-color:color-mix(in srgb,var(--p-purple-500) 50%,transparent)}
.sector-card .role-badge.role-weak,.sector-modal .role-badge.role-weak{background:transparent;color:var(--dim);border-color:var(--line);opacity:.72;font-weight:400}
.sector-card .sec-topbar,.sector-card .sec-subbar,.sector-card .ml-toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:space-between}
.sector-card .sec-subbar{margin:0 0 8px}.sector-card .sec-top-l,.sector-card .sec-top-r,.sector-card .sec-board-ctrls{display:flex;align-items:center;gap:7px;flex-wrap:wrap}.sector-card .sec-top-r{margin-left:auto}
.sector-card .sec-meta-inline,.sector-card .ml-hero-sub,.sector-card .ml-reason{font-family:var(--font-ui);font-size:0.6875rem;color:var(--dim)}.sector-card .sec-meta-inline{white-space:nowrap}.sector-card .ml-reason{font-size:0.75rem;line-height:1.45}
.sector-card .sec-regime-pill,.sector-card .ml-regime{display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:var(--radius-pill);font-family:var(--font-ui);font-size:0.6875rem;font-weight:600;border:1px solid transparent;white-space:nowrap}
.sector-card .sec-regime-pill{cursor:pointer;background:var(--card2);color:var(--dim)}.sector-card .ml-regime{gap:6px;padding:4px 10px;font-size:0.75rem}
.sector-card .sec-regime-pill i,.sector-card .ml-regime i{width:6px;height:6px;border-radius:50%;background:currentColor}.sector-card .ml-regime i{width:7px;height:7px}
.sector-card .sec-subbar[hidden],.sector-card .sec-board-ctrls[hidden],.sector-card .st-seg[hidden],.sector-card .sec-regime-pill[hidden],.sector-card .ml-cl-chips[hidden]{display:none}
.sector-card .st-seg,.sector-card .ml-role-row,.sector-card .ml-cl-chips{display:flex;align-items:center;gap:5px;flex-wrap:wrap}.sector-card .st-seg{display:inline-flex}
.sector-card .sec-qbtn{display:inline-flex;align-items:center;gap:4px;border:1px solid var(--line);background:var(--card2);color:var(--dim);border-radius:var(--radius-pill);padding:2px 9px;font-family:var(--font-ui);font-size:0.6875rem;line-height:1.45;cursor:pointer;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-card .sec-qbtn:hover,.sector-card .sec-qbtn.on{border-color:var(--accent);color:var(--fg)}.sector-card .sec-qbtn .qn{font-family:var(--mono,var(--font-mono));font-size:0.6875rem;opacity:.78;font-variant-numeric:tabular-nums}
.sector-card .sec-qbtn.on-ml,.sector-card .sec-qbtn.on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink,var(--accent));font-weight:600}
.sector-card .sec-qbtn.on-warn{border-color:color-mix(in srgb,var(--warn-solid) 55%,transparent);background:var(--warn-bg);color:var(--warn-ink,var(--warn));font-weight:600}.sector-card .sec-qbtn.is-reset{border-style:dashed;color:var(--dim)}
.sector-card .panels:not(.idx) .col-hd,.sector-card .panels:not(.idx) .row-hd{grid-template-columns:1.75rem 1.35rem minmax(5.5rem,1fr) 2.9rem 3.05rem 3.25rem 3.25rem 3.25rem 4.35rem 2.55rem 0.7rem;gap:0.25rem}
.sector-card .panels:not(.idx) .row-hd .nm{white-space:normal;flex-wrap:wrap;row-gap:2px}.sector-card .panels:not(.idx) .row-hd .nm-t{flex:1 1 68px;min-width:68px}
.sector-card .row-hd .ml-badge{height:1.05rem;padding:0 4px;margin-left:0;font-size:0.6875rem}.sector-card .mainp,.sector-card .amvp,.sector-card .realp,.sector-card .delta,.sector-card .weight{white-space:nowrap}
.sector-modal .card-ml-note{margin:0 0 8px;padding:6px 10px;border-radius:var(--radius-sm);font-size:0.75rem;line-height:1.45;background:var(--card2);border:1px solid var(--line-soft);color:var(--dim)}.sector-modal .card-ml-note b{color:var(--fg-strong)}
.sector-modal .sec-role-filter{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:4px 0 6px}
.sector-modal .sec-rf-btn{border:1px solid var(--line);background:var(--card2);color:var(--dim);border-radius:var(--radius-pill);padding:1px 8px;font-size:0.6875rem;font-family:inherit;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-modal .sec-rf-btn.on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent);font-weight:600}
.sector-card .ml-pool,.sector-card .ml-body,.sector-card .ml-group,.sector-card .ml-roles{display:flex;flex-direction:column}.sector-card .ml-pool{gap:10px}.sector-card .ml-body{gap:12px}.sector-card .ml-group{gap:7px}
.sector-card .ml-hero{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:10px 12px;background:var(--card);border:1px solid var(--line);border-radius:var(--radius-md)}
.sector-card .ml-hero-left{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.sector-card .ml-kpis,.sector-card .ml-tb-l,.sector-card .ml-tb-r,.sector-card .ml-hd{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.sector-card .ml-kpi{display:inline-flex;align-items:baseline;gap:5px;padding:4px 10px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--dim);cursor:pointer;font-family:var(--font-ui);font-size:0.75rem;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-card .ml-kpi b{font-family:var(--font-mono);font-size:0.8125rem;color:var(--fg-strong);font-variant-numeric:tabular-nums}.sector-card .ml-kpi:hover,.sector-card .ml-cl-pill:hover{border-color:var(--accent)}
.sector-card .ml-kpi.on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink,var(--accent))}.sector-card .ml-kpi.on b{color:currentColor}
.sector-card .ml-kpi.k-accel.on{border-color:color-mix(in srgb,var(--up-solid) 55%,transparent);background:var(--up-bg);color:var(--up-ink,var(--up))}
.sector-card .ml-kpi.k-pullback.on{border-color:color-mix(in srgb,var(--warn-solid) 55%,transparent);background:var(--warn-bg);color:var(--warn-ink,var(--warn))}
.sector-card .ml-kpi.k-broken.on{border-color:color-mix(in srgb,var(--down-solid) 55%,transparent);background:var(--down-bg);color:var(--down-ink,var(--down))}
.sector-card .ml-search{width:min(210px,100%);padding:3px 9px;border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card);color:var(--fg);font-family:var(--font-ui);font-size:0.75rem}.sector-card .ml-search:focus{outline:none;border-color:var(--accent)}
.sector-card .ml-group-hd{display:flex;align-items:center;gap:7px;font-family:var(--font-ui);font-size:0.8125rem;font-weight:600;color:var(--fg-strong)}.sector-card .ml-group-hd i{width:7px;height:7px;border-radius:50%;flex:none}
.sector-card .ml-group-hd.g-accel i,.sector-card .ml-item.is-accel .ml-sbar i{background:var(--up-solid)}.sector-card .ml-group-hd.g-pullback i,.sector-card .ml-item.is-pullback .ml-sbar i{background:var(--warn-solid)}
.sector-card .ml-group-hd.g-watch i{background:var(--accent-solid)}.sector-card .ml-group-hd.g-broken i,.sector-card .ml-item.is-broken .ml-sbar i{background:var(--down-solid)}
.sector-card .ml-group-hd span{font-family:var(--font-mono);font-size:0.6875rem;font-weight:400;color:var(--dim);font-variant-numeric:tabular-nums}.sector-card .ml-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,23.5rem),1fr));gap:8px}
.sector-card .ml-item{min-width:0;background:var(--card);border:1px solid var(--line);border-left:3px solid var(--line);border-radius:var(--radius-md);padding:9px 11px;display:flex;flex-direction:column;gap:6px;cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.sector-card .ml-item.is-accel{border-left-color:var(--up-solid)}.sector-card .ml-item.is-pullback{border-left-color:var(--warn-solid)}.sector-card .ml-item.is-watch{border-left-color:var(--accent-solid)}.sector-card .ml-item.is-broken{border-left-color:var(--down-solid);opacity:.88}
.sector-card .ml-item:hover{border-color:var(--accent);background:var(--card2)}.sector-card .ml-item:hover .ml-nm{color:var(--accent)}
.sector-card .ml-nm{font-family:var(--font-ui);font-size:0.875rem;font-weight:600;color:var(--fg-strong)}.sector-card .ml-lv{font-family:var(--font-ui);font-size:0.6875rem;padding:0 5px;border-radius:3px;background:var(--card2);color:var(--dim)}
.sector-card .ml-gr{font-family:var(--font-mono);font-size:0.6875rem;font-weight:700;padding:0 5px;border-radius:3px;background:var(--card3);color:var(--fg)}
.sector-card .ml-sc-wrap{margin-left:auto;display:inline-flex;align-items:center;gap:5px}.sector-card .ml-sc{font-family:var(--font-mono);font-size:0.75rem;color:var(--fg);font-weight:600;font-variant-numeric:tabular-nums}
.sector-card .ml-sbar{width:38px;height:4px;border-radius:999px;background:var(--card3);overflow:hidden}.sector-card .ml-sbar i{display:block;height:100%;background:var(--accent);border-radius:999px}
.sector-card .ml-metrics{display:flex;gap:10px;flex-wrap:wrap;font-family:var(--font-ui);font-size:0.75rem;color:var(--dim);font-variant-numeric:tabular-nums}.sector-card .ml-metrics b{color:var(--fg)}.sector-card .ml-metrics b.up{color:var(--up)}.sector-card .ml-metrics b.dn{color:var(--down)}
.sector-card .ml-roles{gap:4px;padding-top:2px;border-top:1px dashed var(--line-soft)}.sector-card .ml-role-lbl{font-family:var(--font-ui);font-size:0.6875rem;color:var(--dim);min-width:1.875rem}
.sector-card .ml-stk,.sector-card .ml-cl-chip{display:inline-flex;align-items:center;gap:2px;padding:1px 6px;border-radius:4px;background:var(--card2);border:1px solid var(--line-soft);font-family:var(--font-ui);font-size:0.75rem;color:var(--fg);cursor:pointer;transition:border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}
.sector-card .ml-cl-chip{gap:3px;border-color:var(--line);background:var(--card);font-size:0.6875rem;white-space:nowrap}.sector-card .ml-stk:hover,.sector-card .ml-cl-chip:hover{border-color:var(--accent);color:var(--accent)}.sector-card .ml-cl-chip b{font-family:var(--font-mono);font-size:0.6875rem;font-weight:600;font-variant-numeric:tabular-nums}
.sector-card .sec-live-badge,.sector-modal .sec-live-badge{height:1.125rem;padding:0 5px;border-radius:3px;margin-left:5px;font-family:var(--font-ui);font-size:0.6875rem}
.sector-card .ml-cl-pill{display:inline-flex;align-items:center;gap:3px;height:1.15rem;padding:0 6px;border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--accent-solid) 42%,transparent);background:var(--accent-bg);color:var(--accent-ink,var(--accent));font-family:var(--font-ui);font-size:0.6875rem;font-weight:600;cursor:pointer;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard)}
.sector-card .ml-cl-chips{padding:5px 7px;border-radius:var(--radius-sm);background:var(--card2);border:1px dashed var(--line-soft)}
@container (max-width:860px){.sector-card .ml-list{grid-template-columns:minmax(0,1fr)}.sector-card .ml-tb-r{flex:1 1 auto}.sector-card .ml-search{width:100%}}
@container (max-width:680px){.sector-card .panels:not(.idx) .col-hd,.sector-card .panels:not(.idx) .row-hd{grid-template-columns:1.875rem 1.375rem minmax(0,1fr) 3.375rem 3.375rem 4.125rem 0.75rem}}
html[data-userfx="off"] .sector-card .ml-kpi,html[data-userfx="off"] .sector-card .ml-item,html[data-userfx="off"] .sector-card .sec-qbtn,html[data-userfx="off"] .sector-card .ml-stk,html[data-userfx="off"] .sector-card .ml-cl-chip,html[data-userfx="off"] .sector-card .ml-cl-pill,html[data-userfx="off"] .sector-modal .sec-rf-btn{transition:none}
@media (prefers-reduced-motion:reduce){.sector-card .ml-kpi,.sector-card .ml-item,.sector-card .sec-qbtn,.sector-card .ml-stk,.sector-card .ml-cl-chip,.sector-card .ml-cl-pill,.sector-modal .sec-rf-btn{transition:none}}
`;

export function ensureMlCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d) return;
  ensureMlV3Css(d);
  const old = d.getElementById(ML_STYLE_ID);
  if (old) { if (old.textContent !== ML_CSS) old.textContent = ML_CSS; return; }
  d.head.appendChild(Object.assign(d.createElement('style'), { id: ML_STYLE_ID, textContent: ML_CSS }));
}

const resolveBadgeMod = (ml) => (ml.crowd_warn || ml.lifecycle_stage === 'CROWDED_WARN' ? 'crowded' : (ml.lifecycle_stage === 'EMERGING' && ml.label === '起势' ? 'emerging' : ml.badge_key));
function buildMlTip(ml) {
  const days = ml.badge_key === 'broken' ? (ml.cooldown_left ? ` · 冷却剩${ml.cooldown_left}日` : ' · 今日走坏出池') : (ml.days_in_pool ? ` · 在池${ml.days_in_pool}日` : '');
  const extra = [ml.crowd_score != null && `拥挤分${Number(ml.crowd_score).toFixed(0)}`, ml.ex_topK_breadth != null && `去头广度${(Number(ml.ex_topK_breadth) * 100).toFixed(0)}%`, ml.echelon_label && ml.echelon_label !== '无梯队' && ml.echelon_label].filter(Boolean);
  return `${ml.grade ? ml.grade + '级主线·' : ''}${ml.label}${days}${extra.length ? ' · ' + extra.join(' · ') : ''}${ml.reason ? '\n' + ml.reason : ''}`;
}

export const mlBadgeHtml = (ml) => (!ml?.label || !ml.badge_key ? '' : `<span class="ml-badge ml-${esc(resolveBadgeMod(ml))}" title="${esc(buildMlTip(ml))}">${esc(ml.label)}</span>`);
export const mlBadgeEl = (ml) => (!ml?.label || !ml.badge_key ? null : el('span', { class: 'ml-badge ml-' + resolveBadgeMod(ml), title: buildMlTip(ml) }, ml.label));
export const roleBadgeHtml = (role) => (!role?.label || !role.key ? '' : `<span class="role-badge role-${esc(role.key)}${role.is_micro_cap ? ' role-micro' : ''}" title="${esc(role.reason || role.label)}">${esc(role.label)}</span>`);

const LV_CN = { L2: '二级', L3: '三级', CONCEPT: '概念' };
const SCOPES = [['ALL', '全市场'], ['L2', '二级'], ['L3', '三级'], ['CONCEPT', '概念']];
const SORTS = [['score', '强度'], ['pct', '涨幅'], ['ex5', '5日超额'], ['zt', '5日涨停']];
const GROUPS = [['accel', '主升进攻'], ['pullback', '良性回调'], ['watch', '观察萌芽']];
const fmtS = (v, u) => (v == null ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}${u || ''}`);
const clsS = (v) => (v == null ? '' : (v > 0 ? 'up' : (v < 0 ? 'dn' : '')));
const sortValueOf = (s, k) => (k === 'pct' ? s.pct : k === 'ex5' ? s.ex_ret_5d : k === 'zt' ? s.zt_cnt_5d : s.mainline_score);

function matchQuery(s, q, cl) {
  if (!q) return true;
  const has = (v) => String(v || '').toLowerCase().includes(q);
  return has(s.name) || has(s.code) || has(s.reason) || cl?.members?.some((m) => has(m.name) || has(m.code)) || [...(s.leaders || []), ...(s.core_mids || [])].some((x) => has(x.name) || has(x.code6));
}

function buildSectorCard(s, c, cl) {
  const bk = s.badge_key || 'watch';
  const item = el('div', { class: 'ml-item is-' + bk, 'data-ctx': 'sector', 'data-code': s.code || '', 'data-name': s.name || s.code || '', onclick: (ev) => { if (!ev.target?.closest?.('[data-open-kline],[data-cluster-toggle],[data-open-sector]')) c._openDetail(s.code, s.name, s.level); } });
  const hd = el('div', { class: 'ml-hd' });
  hd.append(el('span', { class: 'ml-nm', title: `${s.code} · 点击打开板块详情` }, s.name || s.code));
  const bEl = mlBadgeEl(s); if (bEl) hd.append(bEl);
  const siblings = cl?.members?.filter((m) => m?.code && m.code !== s.code) || [];
  let clBox = null;
  if (siblings.length) {
    clBox = el('div', { class: 'ml-cl-chips', hidden: true });
    siblings.forEach((m) => {
      const chip = el('button', { type: 'button', class: 'ml-cl-chip', 'data-ctx': 'sector', 'data-code': m.code, 'data-name': m.name || m.code, 'data-open-sector': m.code, title: `${m.grade ? m.grade + '级 · ' : ''}强度 ${m.mainline_score != null ? Number(m.mainline_score).toFixed(1) : '—'} · 点击看板块详情`, onclick: (ev) => { ev.stopPropagation(); c._openDetail(m.code, m.name || m.code, 'CONCEPT'); } });
      chip.append(document.createTextNode(m.name || m.code)); if (m.pct != null) chip.append(el('b', { class: clsS(m.pct) }, fmtS(m.pct, '%'))); clBox.append(chip);
    });
    const pill = el('button', { type: 'button', class: 'ml-cl-pill', 'data-cluster-toggle': '1', title: '同源概念折叠（点击展开）：' + siblings.map((m) => m.name).join(' · '), onclick: (ev) => { ev.stopPropagation(); clBox.hidden = !clBox.hidden; pill.textContent = `+${siblings.length} 同源 ${clBox.hidden ? '▾' : '▴'}`; } }, `+${siblings.length} 同源 ▾`);
    hd.append(pill);
  }
  hd.append(el('span', { class: 'ml-gr' }, (s.grade || 'D') + '级'), el('span', { class: 'ml-lv' }, LV_CN[s.level] || s.level));
  if (s.crowd_score != null) hd.append(el('span', { class: 'ml-cw-inline' + (s.crowd_warn ? ' is-warn' : ''), title: `4因子拥挤分 ${Number(s.crowd_score).toFixed(1)}` }, '拥挤 ' + Number(s.crowd_score).toFixed(0)));
  if (s.echelon_label && s.echelon_label !== '无梯队') hd.append(el('span', { class: 'ml-ech-chip', title: '纯描述参考，不参与排序与评分' }, s.echelon_label));
  const scWrap = el('span', { class: 'ml-sc-wrap', title: '0AMV 主线综合强度 (0-100)' });
  scWrap.append(el('span', { class: 'ml-sc' }, s.mainline_score != null ? Number(s.mainline_score).toFixed(1) : '—'), el('span', { class: 'ml-sbar', html: `<i style="width:${Math.max(0, Math.min(100, Number(s.mainline_score || 0))).toFixed(0)}%"></i>` }));
  hd.append(scWrap);
  item.append(hd, el('div', {
    class: 'ml-metrics',
    html: `<span>涨跌 <b class="${clsS(s.pct)}">${fmtS(s.pct, '%')}</b></span><span>5日超额 <b class="${clsS(s.ex_ret_5d)}">${fmtS(s.ex_ret_5d, 'pp')}</b></span>`
      + (s.ex_topK_breadth != null ? `<span>去头广度 <b>${(Number(s.ex_topK_breadth) * 100).toFixed(0)}%</b></span>` : `<span>20高回撤 <b>${s.dd_20h != null ? Number(s.dd_20h).toFixed(1) + '%' : '—'}</b></span>`)
      + `<span>5日涨停 <b>${s.zt_cnt_5d ?? 0}</b></span>` + (bk === 'broken' ? `<span>冷却 <b>剩${s.cooldown_left || 0}日</b></span>` : `<span>在池 <b>${s.days_in_pool || 0}日</b></span>`),
  }));
  if (s.reason) item.append(el('div', { class: 'ml-reason' }, s.reason));
  if (clBox) item.append(clBox);
  const leaders = (s.leaders || []).slice(0, 4), cores = (s.core_mids || []).slice(0, 4);
  if (leaders.length || cores.length) {
    const rolesBox = el('div', { class: 'ml-roles' });
    [['龙头', leaders, false], ['中军', cores, true]].forEach(([lbl, arr, isCore]) => {
      if (!arr.length) return;
      const row = el('div', { class: 'ml-role-row' }); row.append(el('span', { class: 'ml-role-lbl' }, lbl));
      for (const x of arr) {
        const isMic = !isCore && !!x.is_micro_cap;
        const badge = isCore ? '<span class="role-badge role-core">军</span>' : (isMic ? '<span class="role-badge role-leader role-micro">微</span>' : '<span class="role-badge role-leader">龙</span>');
        const tip = isCore ? `去污权重中军：板块占比${x.rel_w_pct != null ? Number(x.rel_w_pct).toFixed(2) + '%' : '—'}${x.pct != null ? ' · 涨跌 ' + fmtS(x.pct, '%') : ''}`
          : `${isMic ? '<40亿微盘警示龙：' : '上涨龙头：'}15日${x.zt_15d || 0}涨停 / 最高${x.streak || 0}连板${x.leader_ew20 != null ? ` · 联动ew20=${Number(x.leader_ew20).toFixed(2)}` : ''}${x.pct != null ? ' · 涨跌 ' + fmtS(x.pct, '%') : ''}`;
        row.append(el('span', { class: 'ml-stk', 'data-ctx': 'stock', 'data-code': x.code6, 'data-name': x.name || x.code6, 'data-open-kline': x.code6, 'data-open-name': x.name || x.code6, title: tip, html: esc(x.name || x.code6) + badge }));
      }
      rolesBox.append(row);
    });
    item.append(rolesBox);
  }
  return item;
}

export function renderMainlineView(c) {
  const host = el('div', { class: 'ml-pool' }), ml = c.mainline;
  if (!ml?.available) { host.append(el('div', { class: 'rb-empty' }, ml?.reason || '0AMV 主线池数据未加载或未生成')); return host; }
  const v3 = isV3Doc(ml);
  if (v3 && !c._mlFilterTouched) c.mlFilter = 'themes';
  const reg = ml.amv_regime || {}, mkt3 = v3 ? (ml.mkt_state3 || '') : '';
  const isBull = mkt3 ? mkt3 === '多' : reg.state === '多', isTrans = mkt3 === '转换';
  const scopeCur = ['ALL', 'L2', 'L3', 'CONCEPT'].includes(c.mlScope) ? c.mlScope : 'ALL';
  const rawClusters = Array.isArray(ml.concept_clusters) ? ml.concept_clusters : [];
  const hasClusters = rawClusters.length > 0 && (scopeCur === 'ALL' || scopeCur === 'CONCEPT'), dedupOn = hasClusters && c.mlDedup !== false;
  const repClusterMap = Object.create(null), collapsedSet = new Set();
  if (dedupOn) for (const cl of rawClusters) { if (!cl?.rep_code) continue; repClusterMap[cl.rep_code] = cl; for (const mc of (cl.member_codes || [])) if (mc && mc !== cl.rep_code) collapsedSet.add(mc); }
  const scopedRaw = scopeCur === 'ALL' ? (ml.sectors || []) : (ml.sectors || []).filter((s) => s.level === scopeCur);
  const scoped = dedupOn ? scopedRaw.filter((s) => !(s.level === 'CONCEPT' && collapsedSet.has(s.code))) : scopedRaw;

  let nAccel = 0, nEmerging = 0, nCrowded = 0, nMainUp = 0, nPull = 0, nWatch = 0, nBroken = 0;
  for (const s of scoped) {
    if (s.badge_key === 'accel') { nAccel++; if (!v3 || (!s.crowd_warn && s.lifecycle_stage !== 'EMERGING' && s.lifecycle_stage !== 'CROWDED_WARN')) nMainUp++; }
    else if (s.badge_key === 'pullback') nPull++; else if (s.badge_key === 'watch') nWatch++; else if (s.badge_key === 'broken') nBroken++;
    if (s.lifecycle_stage === 'EMERGING') nEmerging++;
    if (s.crowd_warn || s.lifecycle_stage === 'CROWDED_WARN') nCrowded++;
  }

  const hero = el('div', { class: 'ml-hero' }), hLeft = el('div', { class: 'ml-hero-left' }), kpis = el('div', { class: 'ml-kpis' });
  hLeft.append(el('span', { class: 'ml-regime ' + (isBull ? 'bull' : (isTrans ? 'trans' : 'bear')), title: `全A 活跃市值状态（收盘基准 ${reg.asof || ml.asof || '—'}）`, html: `<i></i>${isBull ? '大盘AMV 多头进攻' : (isTrans ? '大盘AMV 转换观察' : '大盘AMV 空头防御')}` }));
  if (v3) {
    hLeft.append(el('span', { class: 'ml-v3-tag', title: '0AMV 主线雷达 v3（物理隔离，仅看板展示）' }, 'v3 主线雷达'));
    if (ml.parasite_blocked_concepts > 0) hLeft.append(el('span', { class: 'ml-para-stat', title: 'Track 1 Ex-TopK 反寄生 + 驱动股归因竞争已拦截的伪强蹭热度概念数' }, '拦截寄生 ' + ml.parasite_blocked_concepts));
  }
  hLeft.append(el('span', { class: 'ml-hero-sub' }, `口径日 ${ml.asof || '—'} · 点击板块进详情 · 点击个股看 K 线`));
  if (ml.live_pct_applied || ml.meta?.live_pct_applied) {
    const isClose = (ml.live_phase || ml.meta?.live_phase || '') === 'post_close_transition', liveAsof = ml.live_asof || ml.meta?.live_asof || '';
    hLeft.append(el('span', { class: 'sec-live-badge' + (isClose ? ' is-close' : ''), title: `涨跌已叠加当日${isClose ? '收盘定格行情' : '盘中实时行情'}${ml.live_date ? `（${ml.live_date}${liveAsof ? ' ' + String(liveAsof).slice(11, 16) : ''}）` : ''}；主线分级与 AMV 状态仍按口径日` }, isClose ? '涨跌收盘实时' : '涨跌实时'));
  }
  const kDefs = v3
    ? [['themes', '主线赛道', (ml.macro_themes || []).length, 'k-themes'], ['active', '活跃板块', nAccel + nPull + nWatch, ''], ['emerging', '起势', nEmerging, ''], ['accel', '主升', nMainUp, 'k-accel'], ['pullback', '回调', nPull, 'k-pullback'], ['crowded', '拥挤预警', nCrowded, 'k-crowded'], ['broken', '精准避坑C', nBroken, 'k-broken']]
    : [['active', '活跃主线', nAccel + nPull + nWatch, ''], ['accel', '主升', nAccel, 'k-accel'], ['pullback', '回调', nPull, 'k-pullback'], ['watch', '观察', nWatch, ''], ['broken', '走坏避坑', nBroken, 'k-broken']];
  for (const [k, t, n, cls] of kDefs) {
    const b = el('button', { type: 'button', class: `ml-kpi ${cls}${c.mlFilter === k ? ' on' : ''}`, onclick: () => { c._mlFilterTouched = true; c.mlFilter = k; c._render(); } });
    b.append(el('span', null, t), el('b', null, String(n))); kpis.append(b);
  }
  hero.append(hLeft, kpis);

  const isThemesTab = v3 && c.mlFilter === 'themes', tb = el('div', { class: 'ml-toolbar' }), tbL = el('div', { class: 'ml-tb-l' }), tbR = el('div', { class: 'ml-tb-r' });
  if (!isThemesTab) {
    for (const [k, t] of SCOPES) tbL.append(el('button', { type: 'button', class: 'sec-qbtn' + (scopeCur === k ? ' on' : ''), onclick: () => { c.mlScope = k; c._render(); } }, t));
    if (hasClusters) {
      const nOrig = rawClusters.reduce((acc, cl) => acc + (cl.cluster_size || 1), 0);
      tbL.append(el('button', { type: 'button', class: 'sec-qbtn' + (dedupOn ? ' on-ml' : ''), title: `概念去重折叠：${nOrig} 概念 → ${rawClusters.length} 独立簇，点击切换平铺`, onclick: () => { c.mlDedup = !dedupOn; c._render(); } }, dedupOn ? `去重折叠 ${rawClusters.length}簇` : '原始平铺'));
    }
  }
  const searchInp = el('input', { type: 'search', class: 'ml-search', placeholder: isThemesTab ? '搜赛道、行业概念或龙头/中军…' : '搜板块或龙头/中军个股…', 'aria-label': '筛选主线板块或龙头中军', value: c.mlQuery || '' });
  tbR.append(searchInp);
  const sortBtns = [];
  if (!isThemesTab) for (const [k, t] of SORTS) {
    const b = el('button', { type: 'button', class: 'sec-qbtn' + ((c.mlSort || 'score') === k ? ' on' : ''), onclick: () => { c.mlSort = k; sortBtns.forEach((x) => x.el.classList.toggle('on', x.k === k)); paintBody(); } }, t);
    sortBtns.push({ k, el: b }); tbR.append(b);
  }
  tb.append(tbL, tbR);
  const body = el('div', { class: 'ml-body' });
  host.append(hero, tb, body);

  const matchFilter = (s) => (c.mlFilter === 'active' ? (s.badge_key === 'accel' || s.badge_key === 'pullback' || s.badge_key === 'watch')
    : c.mlFilter === 'emerging' ? s.lifecycle_stage === 'EMERGING'
      : c.mlFilter === 'crowded' ? !!(s.crowd_warn || s.lifecycle_stage === 'CROWDED_WARN')
        : (c.mlFilter === 'accel' && v3) ? (s.badge_key === 'accel' && !s.crowd_warn && s.lifecycle_stage !== 'EMERGING' && s.lifecycle_stage !== 'CROWDED_WARN') : s.badge_key === c.mlFilter);
  const paintBody = () => {
    body.textContent = '';
    const q = String(c.mlQuery || '').trim().toLowerCase();
    if (isThemesTab) return void body.append(renderMacroThemesSection(ml, c, q));
    const sortKey = c.mlSort || 'score';
    const matched = scoped.filter((s) => matchFilter(s) && matchQuery(s, q, dedupOn ? repClusterMap[s.code] : null))
      .sort((a, b) => { const va = sortValueOf(a, sortKey), vb = sortValueOf(b, sortKey); return va == null && vb == null ? 0 : (va == null ? 1 : (vb == null ? -1 : vb - va)); });
    if (!matched.length) return void body.append(el('div', { class: 'rb-empty' }, q ? `未找到匹配「${q}」的主线或龙头/中军` : '当前筛选下无主线板块'));
    const appendGrid = (parent, items) => { const g = el('div', { class: 'ml-list' }); items.forEach((s) => g.append(buildSectorCard(s, c, dedupOn ? repClusterMap[s.code] : null))); parent.append(g); };
    if (c.mlFilter === 'active' && sortKey === 'score') {
      for (const [k, t] of GROUPS) {
        const sub = matched.filter((s) => s.badge_key === k); if (!sub.length) continue;
        const sec = el('div', { class: 'ml-group' }); sec.append(el('div', { class: 'ml-group-hd g-' + k, html: `<i></i>${t}<span>${sub.length}</span>` }));
        appendGrid(sec, sub); body.append(sec);
      }
      return;
    }
    appendGrid(body, matched);
  };
  searchInp.addEventListener('input', () => { c.mlQuery = searchInp.value; paintBody(); });
  paintBody();
  return host;
}
