/**
 * 板块卡片 · 0AMV 主线作战台（状态战情室 + 主线/龙头中军徽标 + 顶栏与表格布局样式）
 * 零硬编码色值，严格使用 app/web/themes.css token。
 */

import { el, esc } from './board.js';
import { ensureMlV3Css, isV3Doc, renderMacroThemesSection } from './mainline_v3.js';

const ML_STYLE_ID = 'sector-mainline-css';

export const ML_CSS = `
.sector-card .ml-badge, .sector-modal .ml-badge{
  display:inline-flex;align-items:center;justify-content:center;flex:none;white-space:nowrap;
  height:16px;padding:0 5px;border-radius:3px;margin-left:4px;
  font-size:10px;line-height:1;font-weight:600;border:1px solid transparent;vertical-align:middle}
.sector-card .ml-badge.ml-accel, .sector-modal .ml-badge.ml-accel{
  background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 45%,transparent)}
.sector-card .ml-badge.ml-pullback, .sector-modal .ml-badge.ml-pullback{
  background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 50%,transparent)}
.sector-card .ml-badge.ml-watch, .sector-modal .ml-badge.ml-watch{
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent-solid) 42%,transparent)}
.sector-card .ml-badge.ml-broken, .sector-modal .ml-badge.ml-broken{
  background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down-solid) 45%,transparent);border-style:dashed}
.sector-card .role-badge, .sector-modal .role-badge{
  display:inline-flex;align-items:center;justify-content:center;flex:none;white-space:nowrap;
  height:14px;padding:0 4px;border-radius:2px;margin-left:3px;
  font-size:9.5px;line-height:1;font-weight:600;border:1px solid transparent;vertical-align:middle}
.sector-card .role-badge.role-leader, .sector-modal .role-badge.role-leader{
  background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 48%,transparent)}
.sector-card .role-badge.role-core, .sector-modal .role-badge.role-core{
  background:color-mix(in srgb,var(--p-purple-500) 16%,transparent);color:var(--p-purple-300);border-color:color-mix(in srgb,var(--p-purple-500) 50%,transparent)}
.sector-card .role-badge.role-weak, .sector-modal .role-badge.role-weak{
  background:transparent;color:var(--dim);border-color:var(--line);opacity:.72;font-weight:400}

/* 顶部统一作战控制栏 + 表格次级条 + 资金列不换行 */
.sector-card .sec-topbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:space-between}
.sector-card .sec-top-l,.sector-card .sec-top-r,.sector-card .sec-board-ctrls{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
.sector-card .sec-top-r{margin-left:auto}
.sector-card .sec-meta-inline{font-family:var(--font-ui);font-size:11px;color:var(--dim);white-space:nowrap}
.sector-card .sec-regime-pill{
  display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:var(--r-base-pill,999px);
  font-family:var(--font-ui);font-size:11px;font-weight:600;border:1px solid transparent;cursor:pointer;white-space:nowrap}
.sector-card .sec-regime-pill i{width:6px;height:6px;border-radius:50%;background:currentColor}
.sector-card .sec-regime-pill.bull{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 42%,transparent)}
.sector-card .sec-regime-pill.bear{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down-solid) 42%,transparent)}
.sector-card .sec-subbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:space-between;margin:0 0 8px}
.sector-card .sec-subbar[hidden],.sector-card .sec-board-ctrls[hidden],.sector-card .st-seg[hidden],.sector-card .sec-regime-pill[hidden]{display:none}
.sector-card .st-seg{display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap}
.sector-card .sec-qbtn{
  display:inline-flex;align-items:center;gap:4px;border:1px solid var(--line);
  background:var(--card2);color:var(--dim);border-radius:var(--r-base-pill,999px);
  padding:2px 9px;font-family:var(--font-ui);font-size:11px;line-height:1.45;cursor:pointer;white-space:nowrap}
.sector-card .sec-qbtn:hover,.sector-card .sec-qbtn.on{border-color:var(--accent);color:var(--fg)}
.sector-card .sec-qbtn .qn{font-family:var(--mono,var(--font-mono));font-size:10px;opacity:.78}
.sector-card .sec-qbtn.on-ml,.sector-card .sec-qbtn.on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink,var(--accent));font-weight:600}
.sector-card .sec-qbtn.on-warn{border-color:color-mix(in srgb,var(--warn-solid) 55%,transparent);background:var(--warn-bg);color:var(--warn-ink,var(--warn));font-weight:600}
.sector-card .sec-qbtn.is-reset{border-style:dashed;color:var(--dim)}

.sector-card .panels:not(.idx) .col-hd,.sector-card .panels:not(.idx) .row-hd{
  grid-template-columns:26px 20px minmax(104px,1fr) 36px 46px 50px 50px 50px 68px 40px 10px;gap:4px}
.sector-card .panels:not(.idx) .row-hd .nm{white-space:normal;flex-wrap:wrap;row-gap:2px}
.sector-card .panels:not(.idx) .row-hd .nm-t{flex:1 1 68px;min-width:68px}
.sector-card .row-hd .ml-badge{height:14px;padding:0 3px;margin-left:0;font-size:9.5px}
.sector-card .mainp,.sector-card .amvp,.sector-card .realp,.sector-card .delta,.sector-card .weight{white-space:nowrap}

/* 详情卡角色筛选 & 主线说明 */
.sector-modal .card-ml-note{
  margin:0 0 8px;padding:6px 10px;border-radius:6px;font-size:11.5px;line-height:1.45;
  background:var(--card2);border:1px solid var(--line-soft);color:var(--dim)}
.sector-modal .card-ml-note b{color:var(--fg-strong)}
.sector-modal .sec-role-filter{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:4px 0 6px}
.sector-modal .sec-rf-btn{
  border:1px solid var(--line);background:var(--card2);color:var(--dim);border-radius:var(--r-base-pill,999px);
  padding:1px 8px;font-size:11px;font-family:inherit;cursor:pointer}
.sector-modal .sec-rf-btn.on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent);font-weight:600}
.sector-modal .sg.sg-lp{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 45%,transparent)}
.sector-modal .sg.sg-db{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent-solid) 45%,transparent)}

/* 主线作战室（主视图） */
.sector-card .ml-pool{display:flex;flex-direction:column;gap:10px}
.sector-card .ml-hero{
  display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;
  padding:10px 12px;background:var(--card);border:1px solid var(--line);border-radius:var(--r-base-md,12px)}
.sector-card .ml-hero-left{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.sector-card .ml-regime{
  display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:var(--r-base-pill,999px);
  font-family:var(--font-ui);font-size:12px;font-weight:600;border:1px solid transparent}
.sector-card .ml-regime i{width:7px;height:7px;border-radius:50%;background:currentColor}
.sector-card .ml-regime.bull{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 42%,transparent)}
.sector-card .ml-regime.bear{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down-solid) 42%,transparent)}
.sector-card .ml-hero-sub{font-family:var(--font-ui);font-size:11px;color:var(--dim)}
.sector-card .ml-kpis{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.sector-card .ml-kpi{
  display:inline-flex;align-items:baseline;gap:5px;padding:4px 10px;border-radius:8px;
  border:1px solid var(--line);background:var(--card2);color:var(--dim);cursor:pointer;
  font-family:var(--font-ui);font-size:11px;transition:border-color .12s ease,background .12s ease}
.sector-card .ml-kpi b{font-family:var(--font-mono);font-size:13px;color:var(--fg-strong)}
.sector-card .ml-kpi:hover{border-color:var(--accent)}
.sector-card .ml-kpi.on{border-color:var(--accent);background:var(--accent-bg);color:var(--accent-ink,var(--accent))}
.sector-card .ml-kpi.on b{color:currentColor}
.sector-card .ml-kpi.k-accel.on{border-color:color-mix(in srgb,var(--up-solid) 55%,transparent);background:var(--up-bg);color:var(--up-ink,var(--up))}
.sector-card .ml-kpi.k-pullback.on{border-color:color-mix(in srgb,var(--warn-solid) 55%,transparent);background:var(--warn-bg);color:var(--warn-ink,var(--warn))}
.sector-card .ml-kpi.k-broken.on{border-color:color-mix(in srgb,var(--down-solid) 55%,transparent);background:var(--down-bg);color:var(--down-ink,var(--down))}

.sector-card .ml-toolbar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.sector-card .ml-tb-l,.sector-card .ml-tb-r{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.sector-card .ml-search{
  width:210px;padding:3px 9px;border-radius:var(--r-base-pill,999px);border:1px solid var(--line);
  background:var(--card);color:var(--fg);font-family:var(--font-ui);font-size:11.5px}
.sector-card .ml-search:focus{outline:none;border-color:var(--accent)}

.sector-card .ml-body{display:flex;flex-direction:column;gap:12px}
.sector-card .ml-group{display:flex;flex-direction:column;gap:7px}
.sector-card .ml-group-hd{
  display:flex;align-items:center;gap:7px;font-family:var(--font-ui);font-size:12px;font-weight:600;color:var(--fg-strong)}
.sector-card .ml-group-hd i{width:7px;height:7px;border-radius:50%;flex:none}
.sector-card .ml-group-hd.g-accel i{background:var(--up-solid)}
.sector-card .ml-group-hd.g-pullback i{background:var(--warn-solid)}
.sector-card .ml-group-hd.g-watch i{background:var(--accent-solid)}
.sector-card .ml-group-hd.g-broken i{background:var(--down-solid)}
.sector-card .ml-group-hd span{font-family:var(--font-mono);font-size:11px;font-weight:400;color:var(--dim)}

.sector-card .ml-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(390px,1fr));gap:8px}
.sector-card .ml-item{
  background:var(--card);border:1px solid var(--line);border-left:3px solid var(--line);
  border-radius:var(--r-base-md,12px);padding:9px 11px;display:flex;flex-direction:column;gap:6px;cursor:pointer;
  transition:border-color .12s ease,background .12s ease}
.sector-card .ml-item.is-accel{border-left-color:var(--up-solid)}
.sector-card .ml-item.is-pullback{border-left-color:var(--warn-solid)}
.sector-card .ml-item.is-watch{border-left-color:var(--accent-solid)}
.sector-card .ml-item.is-broken{border-left-color:var(--down-solid);opacity:.88}
.sector-card .ml-item:hover{border-color:var(--accent);background:var(--card2)}
.sector-card .ml-hd{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.sector-card .ml-nm{font-family:var(--font-ui);font-size:13px;font-weight:600;color:var(--fg-strong)}
.sector-card .ml-item:hover .ml-nm{color:var(--accent)}
.sector-card .ml-lv{font-family:var(--font-ui);font-size:10px;padding:0 5px;border-radius:3px;background:var(--card2);color:var(--dim)}
.sector-card .ml-gr{font-family:var(--font-mono);font-size:10px;font-weight:700;padding:0 5px;border-radius:3px;background:var(--card3);color:var(--fg)}
.sector-card .ml-sc-wrap{margin-left:auto;display:inline-flex;align-items:center;gap:5px}
.sector-card .ml-sc{font-family:var(--font-mono);font-size:11px;color:var(--fg);font-weight:600}
.sector-card .ml-sbar{width:38px;height:4px;border-radius:999px;background:var(--card3);overflow:hidden}
.sector-card .ml-sbar i{display:block;height:100%;background:var(--accent);border-radius:999px}
.sector-card .ml-item.is-accel .ml-sbar i{background:var(--up-solid)}
.sector-card .ml-item.is-pullback .ml-sbar i{background:var(--warn-solid)}
.sector-card .ml-item.is-broken .ml-sbar i{background:var(--down-solid)}
.sector-card .ml-metrics{display:flex;gap:10px;flex-wrap:wrap;font-family:var(--font-ui);font-size:11px;color:var(--dim);font-variant-numeric:tabular-nums}
.sector-card .ml-metrics b{color:var(--fg)}
.sector-card .ml-metrics b.up{color:var(--up)}
.sector-card .ml-metrics b.dn{color:var(--down)}
.sector-card .ml-reason{font-family:var(--font-ui);font-size:11px;color:var(--dim);line-height:1.4}
.sector-card .ml-roles{display:flex;flex-direction:column;gap:4px;padding-top:2px;border-top:1px dashed var(--line-soft)}
.sector-card .ml-role-row{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.sector-card .ml-role-lbl{font-family:var(--font-ui);font-size:10px;color:var(--dim);min-width:26px}
.sector-card .ml-stk{
  display:inline-flex;align-items:center;gap:2px;padding:1px 6px;border-radius:4px;
  background:var(--card2);border:1px solid var(--line-soft);font-family:var(--font-ui);font-size:11px;color:var(--fg);cursor:pointer}
.sector-card .ml-stk:hover{border-color:var(--accent);color:var(--accent)}
.sector-card .sec-live-badge, .sector-modal .sec-live-badge{
  display:inline-flex;align-items:center;justify-content:center;flex:none;white-space:nowrap;
  height:16px;padding:0 5px;border-radius:3px;margin-left:5px;
  font-family:var(--font-ui);font-size:10px;line-height:1;font-weight:600;vertical-align:middle;
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));
  border:1px solid color-mix(in srgb,var(--accent-solid) 42%,transparent)}
.sector-card .sec-live-badge.is-close, .sector-modal .sec-live-badge.is-close{
  background:var(--warn-bg);color:var(--warn-ink,var(--warn));
  border-color:color-mix(in srgb,var(--warn-solid) 48%,transparent)}
.sector-card .ml-cl-pill{
  display:inline-flex;align-items:center;gap:3px;height:16px;padding:0 6px;border-radius:var(--r-base-pill,999px);
  border:1px solid color-mix(in srgb,var(--accent-solid) 42%,transparent);background:var(--accent-bg);
  color:var(--accent-ink,var(--accent));font-family:var(--font-ui);font-size:10px;font-weight:600;
  cursor:pointer;white-space:nowrap}
.sector-card .ml-cl-pill:hover{border-color:var(--accent)}
.sector-card .ml-cl-chips{
  display:flex;align-items:center;gap:5px;flex-wrap:wrap;padding:5px 7px;border-radius:6px;
  background:var(--card2);border:1px dashed var(--line-soft)}
.sector-card .ml-cl-chips[hidden]{display:none}
.sector-card .ml-cl-chip{
  display:inline-flex;align-items:center;gap:3px;padding:1px 6px;border-radius:4px;
  border:1px solid var(--line);background:var(--card);color:var(--fg);
  font-family:var(--font-ui);font-size:10.5px;cursor:pointer;white-space:nowrap}
.sector-card .ml-cl-chip:hover{border-color:var(--accent);color:var(--accent)}
.sector-card .ml-cl-chip b{font-family:var(--font-mono);font-size:10px;font-weight:600}
`;

export function ensureMlCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d) return;
  ensureMlV3Css(d);
  const old = d.getElementById(ML_STYLE_ID);
  if (old) {
    if (old.textContent !== ML_CSS) old.textContent = ML_CSS;
    return;
  }
  const s = d.createElement('style');
  s.id = ML_STYLE_ID;
  s.textContent = ML_CSS;
  d.head.appendChild(s);
}

function resolveBadgeMod(ml) {
  if (ml.crowd_warn || ml.lifecycle_stage === 'CROWDED_WARN') return 'crowded';
  if (ml.lifecycle_stage === 'EMERGING' && ml.label === '起势') return 'emerging';
  return ml.badge_key;
}

function buildMlTip(ml) {
  const days = ml.badge_key === 'broken'
    ? (ml.cooldown_left ? (' · 冷却剩' + ml.cooldown_left + '日') : ' · 今日走坏出池')
    : (ml.days_in_pool ? (' · 在池' + ml.days_in_pool + '日') : '');
  const extra = [];
  if (ml.crowd_score != null) extra.push('拥挤分' + Number(ml.crowd_score).toFixed(0));
  if (ml.ex_topK_breadth != null) extra.push('去头广度' + (Number(ml.ex_topK_breadth) * 100).toFixed(0) + '%');
  if (ml.echelon_label && ml.echelon_label !== '无梯队') extra.push(ml.echelon_label);
  return (ml.grade ? ml.grade + '级主线·' : '') + ml.label + days
    + (extra.length ? (' · ' + extra.join(' · ')) : '')
    + (ml.reason ? '\n' + ml.reason : '');
}

export function mlBadgeHtml(ml) {
  if (!ml || !ml.label || !ml.badge_key) return '';
  return '<span class="ml-badge ml-' + esc(resolveBadgeMod(ml)) + '" title="' + esc(buildMlTip(ml)) + '">'
    + esc(ml.label) + '</span>';
}

export function mlBadgeEl(ml) {
  if (!ml || !ml.label || !ml.badge_key) return null;
  return el('span', { class: 'ml-badge ml-' + resolveBadgeMod(ml), title: buildMlTip(ml) }, ml.label);
}

export function roleBadgeHtml(role) {
  if (!role || !role.label || !role.key) return '';
  const cls = 'role-badge role-' + esc(role.key) + (role.is_micro_cap ? ' role-micro' : '');
  return '<span class="' + cls + '" title="' + esc(role.reason || role.label) + '">'
    + esc(role.label) + '</span>';
}

const LV_CN = { L2: '二级', L3: '三级', CONCEPT: '概念' };
const SCOPES = [
  { k: 'ALL', t: '全市场' },
  { k: 'L2', t: '二级' },
  { k: 'L3', t: '三级' },
  { k: 'CONCEPT', t: '概念' },
];
const SORTS = [
  { k: 'score', t: '强度' },
  { k: 'pct', t: '涨幅' },
  { k: 'ex5', t: '5日超额' },
  { k: 'zt', t: '5日涨停' },
];
const GROUPS = [
  { k: 'accel', t: '主升进攻' },
  { k: 'pullback', t: '良性回调' },
  { k: 'watch', t: '观察萌芽' },
];

const fmtS = (v, u) => (v == null ? '—' : ((v > 0 ? '+' : '') + Number(v).toFixed(2) + (u || '')));
const clsS = (v) => (v == null ? '' : (v > 0 ? 'up' : (v < 0 ? 'dn' : '')));

function matchQuery(s, q, cl) {
  if (!q) return true;
  if (String(s.name || '').toLowerCase().includes(q)) return true;
  if (String(s.code || '').toLowerCase().includes(q)) return true;
  if (String(s.reason || '').toLowerCase().includes(q)) return true;
  if (cl && Array.isArray(cl.members)) {
    const hitM = cl.members.some((m) => String(m.name || '').toLowerCase().includes(q)
      || String(m.code || '').toLowerCase().includes(q));
    if (hitM) return true;
  }
  const stks = [].concat(s.leaders || [], s.core_mids || []);
  return stks.some((x) => String(x.name || '').toLowerCase().includes(q)
    || String(x.code6 || '').toLowerCase().includes(q));
}

function sortValueOf(s, k) {
  if (k === 'pct') return s.pct;
  if (k === 'ex5') return s.ex_ret_5d;
  if (k === 'zt') return s.zt_cnt_5d;
  return s.mainline_score;
}

function buildSectorCard(s, c, cl) {
  const bk = s.badge_key || 'watch';
  const item = el('div', { class: 'ml-item is-' + bk });
  item.addEventListener('click', (ev) => {
    if (ev.target && ev.target.closest && ev.target.closest('[data-open-kline],[data-cluster-toggle],[data-open-sector]')) return;
    c._openDetail(s.code, s.name, s.level);
  });

  const hd = el('div', { class: 'ml-hd' });
  hd.append(el('span', { class: 'ml-nm', title: s.code + ' · 点击打开板块详情' }, s.name || s.code));
  const bEl = mlBadgeEl(s);
  if (bEl) hd.append(bEl);
  const siblings = (cl && Array.isArray(cl.members))
    ? cl.members.filter((m) => m && m.code && m.code !== s.code)
    : [];
  let clBox = null;
  if (siblings.length) {
    const pill = el('button', {
      type: 'button',
      class: 'ml-cl-pill',
      'data-cluster-toggle': '1',
      title: '同源概念折叠（点击展开）：' + siblings.map((m) => m.name).join(' · '),
    }, '+' + siblings.length + ' 同源 ▾');
    clBox = el('div', { class: 'ml-cl-chips', hidden: true });
    siblings.forEach((m) => {
      const chip = el('button', {
        type: 'button',
        class: 'ml-cl-chip',
        'data-open-sector': m.code,
        title: (m.grade ? m.grade + '级 · ' : '') + '强度 ' + (m.mainline_score != null ? Number(m.mainline_score).toFixed(1) : '—') + ' · 点击看板块详情',
      });
      chip.append(document.createTextNode(m.name || m.code));
      if (m.pct != null) {
        chip.append(el('b', { class: clsS(m.pct) }, fmtS(m.pct, '%')));
      }
      chip.addEventListener('click', (ev) => {
        ev.stopPropagation();
        c._openDetail(m.code, m.name || m.code, 'CONCEPT');
      });
      clBox.append(chip);
    });
    pill.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const willOpen = clBox.hidden;
      clBox.hidden = !willOpen;
      pill.textContent = '+' + siblings.length + ' 同源 ' + (willOpen ? '▴' : '▾');
    });
    hd.append(pill);
  }
  const scPct = Math.max(0, Math.min(100, Number(s.mainline_score || 0)));
  const scWrap = el('span', { class: 'ml-sc-wrap', title: '0AMV 主线综合强度 (0-100)' });
  scWrap.append(
    el('span', { class: 'ml-sc' }, s.mainline_score != null ? Number(s.mainline_score).toFixed(1) : '—'),
    el('span', { class: 'ml-sbar', html: '<i style="width:' + scPct.toFixed(0) + '%"></i>' }),
  );
  hd.append(
    el('span', { class: 'ml-gr' }, (s.grade || 'D') + '级'),
    el('span', { class: 'ml-lv' }, LV_CN[s.level] || s.level),
  );
  if (s.crowd_score != null) {
    hd.append(el('span', {
      class: 'ml-cw-inline' + (s.crowd_warn ? ' is-warn' : ''),
      title: '4因子拥挤分 ' + Number(s.crowd_score).toFixed(1),
    }, '拥挤 ' + Number(s.crowd_score).toFixed(0)));
  }
  if (s.echelon_label && s.echelon_label !== '无梯队') {
    hd.append(el('span', {
      class: 'ml-ech-chip',
      title: '纯描述参考，不参与排序与评分',
    }, s.echelon_label));
  }
  hd.append(scWrap);
  item.append(hd);

  const met = el('div', { class: 'ml-metrics' });
  met.innerHTML = '<span>涨跌 <b class="' + clsS(s.pct) + '">' + fmtS(s.pct, '%') + '</b></span>'
    + '<span>5日超额 <b class="' + clsS(s.ex_ret_5d) + '">' + fmtS(s.ex_ret_5d, 'pp') + '</b></span>'
    + (s.ex_topK_breadth != null
      ? '<span>去头广度 <b>' + (Number(s.ex_topK_breadth) * 100).toFixed(0) + '%</b></span>'
      : '<span>20高回撤 <b>' + (s.dd_20h != null ? Number(s.dd_20h).toFixed(1) + '%' : '—') + '</b></span>')
    + '<span>5日涨停 <b>' + (s.zt_cnt_5d != null ? s.zt_cnt_5d : 0) + '</b></span>'
    + (bk === 'broken'
      ? '<span>冷却 <b>剩' + (s.cooldown_left || 0) + '日</b></span>'
      : '<span>在池 <b>' + (s.days_in_pool || 0) + '日</b></span>');
  item.append(met);

  if (s.reason) item.append(el('div', { class: 'ml-reason' }, s.reason));
  if (clBox) item.append(clBox);

  const leaders = (s.leaders || []).slice(0, 4);
  const cores = (s.core_mids || []).slice(0, 4);
  if (leaders.length || cores.length) {
    const rolesBox = el('div', { class: 'ml-roles' });
    if (leaders.length) {
      const row = el('div', { class: 'ml-role-row' });
      row.append(el('span', { class: 'ml-role-lbl' }, '龙头'));
      leaders.forEach((x) => {
        const isMic = !!x.is_micro_cap;
        const bHtml = isMic
          ? '<span class="role-badge role-leader role-micro">微</span>'
          : '<span class="role-badge role-leader">龙</span>';
        row.append(el('span', {
          class: 'ml-stk',
          'data-open-kline': x.code6,
          'data-open-name': x.name || x.code6,
          title: (isMic ? '<40亿微盘警示龙：' : '上涨龙头：')
            + '15日' + (x.zt_15d || 0) + '涨停 / 最高' + (x.streak || 0) + '连板'
            + (x.leader_ew20 != null ? (' · 联动ew20=' + Number(x.leader_ew20).toFixed(2)) : '')
            + (x.pct != null ? (' · 涨跌 ' + fmtS(x.pct, '%')) : ''),
          html: esc(x.name || x.code6) + bHtml,
        }));
      });
      rolesBox.append(row);
    }
    if (cores.length) {
      const row = el('div', { class: 'ml-role-row' });
      row.append(el('span', { class: 'ml-role-lbl' }, '中军'));
      cores.forEach((x) => {
        row.append(el('span', {
          class: 'ml-stk',
          'data-open-kline': x.code6,
          'data-open-name': x.name || x.code6,
          title: '去污权重中军：板块占比' + (x.rel_w_pct != null ? Number(x.rel_w_pct).toFixed(2) + '%' : '—')
            + (x.pct != null ? (' · 涨跌 ' + fmtS(x.pct, '%')) : ''),
          html: esc(x.name || x.code6) + '<span class="role-badge role-core">军</span>',
        }));
      });
      rolesBox.append(row);
    }
    item.append(rolesBox);
  }
  return item;
}

export function renderMainlineView(c) {
  const host = el('div', { class: 'ml-pool' });
  const ml = c.mainline;
  if (!ml || !ml.available) {
    host.append(el('div', { class: 'rb-empty' }, (ml && ml.reason) || '0AMV 主线池数据未加载或未生成'));
    return host;
  }

  const v3 = isV3Doc(ml);
  if (v3 && !c._mlFilterTouched) c.mlFilter = 'themes';
  const reg = ml.amv_regime || {};
  const mkt3 = v3 ? (ml.mkt_state3 || '') : '';
  const isBull = mkt3 ? (mkt3 === '多') : (reg.state === '多');
  const isTrans = mkt3 === '转换';
  const regCls = isBull ? 'bull' : (isTrans ? 'trans' : 'bear');
  const regTxt = isBull ? '大盘AMV 多头进攻' : (isTrans ? '大盘AMV 转换观察' : '大盘AMV 空头防御');
  const allSectors = ml.sectors || [];
  const scopeCur = ['ALL', 'L2', 'L3', 'CONCEPT'].includes(c.mlScope) ? c.mlScope : 'ALL';
  const rawClusters = Array.isArray(ml.concept_clusters) ? ml.concept_clusters : [];
  const hasClusters = rawClusters.length > 0 && (scopeCur === 'ALL' || scopeCur === 'CONCEPT');
  const dedupOn = hasClusters && c.mlDedup !== false;
  const repClusterMap = Object.create(null);
  const collapsedSet = new Set();
  if (dedupOn) {
    rawClusters.forEach((cl) => {
      if (!cl || !cl.rep_code) return;
      repClusterMap[cl.rep_code] = cl;
      (cl.member_codes || []).forEach((mc) => {
        if (mc && mc !== cl.rep_code) collapsedSet.add(mc);
      });
    });
  }
  const scopedRaw = scopeCur === 'ALL' ? allSectors : allSectors.filter((s) => s.level === scopeCur);
  const scoped = dedupOn
    ? scopedRaw.filter((s) => !(s.level === 'CONCEPT' && collapsedSet.has(s.code)))
    : scopedRaw;

  const nAccel = scoped.filter((s) => s.badge_key === 'accel').length;
  const nEmerging = scoped.filter((s) => s.lifecycle_stage === 'EMERGING').length;
  const nCrowded = scoped.filter((s) => !!(s.crowd_warn || s.lifecycle_stage === 'CROWDED_WARN')).length;
  const nMainUp = v3
    ? scoped.filter((s) => s.badge_key === 'accel' && !s.crowd_warn && s.lifecycle_stage !== 'EMERGING' && s.lifecycle_stage !== 'CROWDED_WARN').length
    : nAccel;
  const nPull = scoped.filter((s) => s.badge_key === 'pullback').length;
  const nWatch = scoped.filter((s) => s.badge_key === 'watch').length;
  const nBroken = scoped.filter((s) => s.badge_key === 'broken').length;

  const hero = el('div', { class: 'ml-hero' });
  const hLeft = el('div', { class: 'ml-hero-left' });
  hLeft.append(el('span', {
    class: 'ml-regime ' + regCls,
    title: '全A 活跃市值状态（收盘基准 ' + (reg.asof || ml.asof || '—') + '）',
    html: '<i></i>' + regTxt,
  }));
  if (v3) {
    hLeft.append(el('span', { class: 'ml-v3-tag', title: '0AMV 主线雷达 v3（物理隔离，仅看板展示）' }, 'v3 主线雷达'));
    if (ml.parasite_blocked_concepts > 0) {
      hLeft.append(el('span', {
        class: 'ml-para-stat',
        title: 'Track 1 Ex-TopK 反寄生 + 驱动股归因竞争已拦截的伪强蹭热度概念数',
      }, '拦截寄生 ' + ml.parasite_blocked_concepts));
    }
  }
  hLeft.append(el('span', { class: 'ml-hero-sub' },
    '口径日 ' + (ml.asof || '—') + ' · 点击板块进详情 · 点击个股看 K 线'));
  const mlLive = !!(ml.live_pct_applied || (ml.meta && ml.meta.live_pct_applied));
  if (mlLive) {
    const livePhase = ml.live_phase || (ml.meta && ml.meta.live_phase) || '';
    const isClose = livePhase === 'post_close_transition';
    const liveAsof = ml.live_asof || (ml.meta && ml.meta.live_asof) || '';
    const liveDate = ml.live_date || '';
    const liveTip = '涨跌已叠加当日' + (isClose ? '收盘定格行情' : '盘中实时行情')
      + (liveDate ? '（' + liveDate + (liveAsof ? ' ' + String(liveAsof).slice(11, 16) : '') + '）' : '')
      + '；主线分级与 AMV 状态仍按口径日';
    hLeft.append(el('span', {
      class: 'sec-live-badge' + (isClose ? ' is-close' : ''),
      title: liveTip,
    }, isClose ? '涨跌收盘实时' : '涨跌实时'));
  }

  const kpis = el('div', { class: 'ml-kpis' });
  const kDefs = v3
    ? [
      { k: 'themes', t: '主线赛道', n: (ml.macro_themes || []).length, cls: 'k-themes' },
      { k: 'active', t: '活跃板块', n: nAccel + nPull + nWatch, cls: '' },
      { k: 'emerging', t: '起势', n: nEmerging, cls: '' },
      { k: 'accel', t: '主升', n: nMainUp, cls: 'k-accel' },
      { k: 'pullback', t: '回调', n: nPull, cls: 'k-pullback' },
      { k: 'crowded', t: '拥挤预警', n: nCrowded, cls: 'k-crowded' },
      { k: 'broken', t: '精准避坑C', n: nBroken, cls: 'k-broken' },
    ]
    : [
      { k: 'active', t: '活跃主线', n: nAccel + nPull + nWatch, cls: '' },
      { k: 'accel', t: '主升', n: nAccel, cls: 'k-accel' },
      { k: 'pullback', t: '回调', n: nPull, cls: 'k-pullback' },
      { k: 'watch', t: '观察', n: nWatch, cls: '' },
      { k: 'broken', t: '走坏避坑', n: nBroken, cls: 'k-broken' },
    ];
  kDefs.forEach((f) => {
    const b = el('button', {
      type: 'button',
      class: 'ml-kpi ' + f.cls + (c.mlFilter === f.k ? ' on' : ''),
    });
    b.append(el('span', null, f.t), el('b', null, String(f.n)));
    b.addEventListener('click', () => { c._mlFilterTouched = true; c.mlFilter = f.k; c._render(); });
    kpis.append(b);
  });
  hero.append(hLeft, kpis);
  host.append(hero);

  const isThemesTab = v3 && c.mlFilter === 'themes';
  const tb = el('div', { class: 'ml-toolbar' });
  const tbL = el('div', { class: 'ml-tb-l' });
  if (!isThemesTab) {
    SCOPES.forEach((sc) => {
      const b = el('button', {
        type: 'button',
        class: 'sec-qbtn' + (scopeCur === sc.k ? ' on' : ''),
      }, sc.t);
      b.addEventListener('click', () => { c.mlScope = sc.k; c._render(); });
      tbL.append(b);
    });
    if (hasClusters) {
      const nOrig = rawClusters.reduce((acc, cl) => acc + (cl.cluster_size || 1), 0);
      const dBtn = el('button', {
        type: 'button',
        class: 'sec-qbtn' + (dedupOn ? ' on-ml' : ''),
        title: '概念去重折叠：' + nOrig + ' 概念 → ' + rawClusters.length + ' 独立簇，点击切换平铺',
      }, dedupOn ? ('去重折叠 ' + rawClusters.length + '簇') : '原始平铺');
      dBtn.addEventListener('click', () => { c.mlDedup = !dedupOn; c._render(); });
      tbL.append(dBtn);
    }
  }
  const idxJump = el('button', {
    type: 'button',
    class: 'sec-qbtn',
    title: '跳转到各大指数双栏全景（上证/沪深全A/创业板等）',
  }, '各大指数 ›');
  idxJump.addEventListener('click', () => {
    c.level = 'INDEX';
    c.view = 'table';
    c.drillL1 = null;
    c._paintControls();
    c._loadAll();
  });
  tbL.append(idxJump);

  const tbR = el('div', { class: 'ml-tb-r' });
  const searchInp = el('input', {
    type: 'search',
    class: 'ml-search',
    placeholder: isThemesTab ? '搜赛道、行业概念或龙头/中军…' : '搜板块或龙头/中军个股…',
    'aria-label': '筛选主线板块或龙头中军',
    value: c.mlQuery || '',
  });
  const sortBtns = [];
  if (!isThemesTab) {
    SORTS.forEach((sr) => {
      const b = el('button', {
        type: 'button',
        class: 'sec-qbtn' + ((c.mlSort || 'score') === sr.k ? ' on' : ''),
      }, sr.t);
      b.addEventListener('click', () => {
        c.mlSort = sr.k;
        sortBtns.forEach((x) => x.el.classList.toggle('on', x.k === c.mlSort));
        paintBody();
      });
      sortBtns.push({ k: sr.k, el: b });
      tbR.append(b);
    });
  }
  tbR.prepend(searchInp);
  tb.append(tbL, tbR);
  host.append(tb);

  const body = el('div', { class: 'ml-body' });
  host.append(body);

  const paintBody = () => {
    body.textContent = '';
    const q = String(c.mlQuery || '').trim().toLowerCase();
    if (isThemesTab) {
      body.append(renderMacroThemesSection(ml, c, q));
      return;
    }
    const sortKey = c.mlSort || 'score';
    const cmp = (a, b) => {
      const va = sortValueOf(a, sortKey), vb = sortValueOf(b, sortKey);
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      return vb - va;
    };
    const matched = scoped.filter((s) => {
      if (c.mlFilter === 'active') {
        if (s.badge_key !== 'accel' && s.badge_key !== 'pullback' && s.badge_key !== 'watch') return false;
      } else if (c.mlFilter === 'emerging') {
        if (s.lifecycle_stage !== 'EMERGING') return false;
      } else if (c.mlFilter === 'crowded') {
        if (!s.crowd_warn && s.lifecycle_stage !== 'CROWDED_WARN') return false;
      } else if (c.mlFilter === 'accel' && v3) {
        if (s.badge_key !== 'accel' || s.crowd_warn || s.lifecycle_stage === 'EMERGING' || s.lifecycle_stage === 'CROWDED_WARN') return false;
      } else if (s.badge_key !== c.mlFilter) {
        return false;
      }
      return matchQuery(s, q, dedupOn ? repClusterMap[s.code] : null);
    }).sort(cmp);

    if (!matched.length) {
      body.append(el('div', { class: 'rb-empty' }, q ? ('未找到匹配「' + q + '」的主线或龙头/中军') : '当前筛选下无主线板块'));
      return;
    }

    if (c.mlFilter === 'active' && sortKey === 'score') {
      GROUPS.forEach((gp) => {
        const sub = matched.filter((s) => s.badge_key === gp.k);
        if (!sub.length) return;
        const sec = el('div', { class: 'ml-group' });
        sec.append(el('div', {
          class: 'ml-group-hd g-' + gp.k,
          html: '<i></i>' + gp.t + '<span>' + sub.length + '</span>',
        }));
        const grid = el('div', { class: 'ml-list' });
        sub.forEach((s) => grid.append(buildSectorCard(s, c, dedupOn ? repClusterMap[s.code] : null)));
        sec.append(grid);
        body.append(sec);
      });
      return;
    }

    const grid = el('div', { class: 'ml-list' });
    matched.forEach((s) => grid.append(buildSectorCard(s, c, dedupOn ? repClusterMap[s.code] : null)));
    body.append(grid);
  };

  searchInp.addEventListener('input', () => {
    c.mlQuery = searchInp.value;
    paintBody();
  });
  paintBody();
  return host;
}
