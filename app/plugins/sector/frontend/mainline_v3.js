/**
 * 板块卡片 · 0AMV 主线雷达 v3 主题赛道视图（3-8 条主线赛道 / 五段生命周期 / 拥挤灯 / 纯化龙头中军）
 * 严格零裸色（零 hex / 零 rgba），全部走 app/web/themes.css token。
 */

import { el, esc } from './board.js';
import { getPerfectChartState } from './detail_render.js';

const ML_V3_STYLE_ID = 'sector-mainline-v3-css';

export const ML_V3_CSS = `
.sector-card .ml-regime.trans,.sector-card .sec-regime-pill.trans{
  background:var(--warn-bg);color:var(--warn-ink,var(--warn));
  border-color:color-mix(in srgb,var(--warn-solid) 48%,transparent)}
.sector-card .ml-v3-tag{
  display:inline-flex;align-items:center;height:18px;padding:0 7px;border-radius:var(--r-base-pill,999px);
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));
  border:1px solid color-mix(in srgb,var(--accent-solid) 42%,transparent);
  font-family:var(--font-ui);font-size:10.5px;font-weight:600;white-space:nowrap}
.sector-card .ml-para-stat{
  display:inline-flex;align-items:center;height:18px;padding:0 7px;border-radius:var(--r-base-pill,999px);
  background:var(--card2);color:var(--dim);border:1px dashed var(--line);
  font-family:var(--font-ui);font-size:10.5px;white-space:nowrap}
.sector-card .ml-badge.ml-crowded, .sector-modal .ml-badge.ml-crowded{
  background:color-mix(in srgb,var(--warn-solid) 18%,var(--down-bg));
  color:var(--warn-ink,var(--warn));
  border-color:color-mix(in srgb,var(--warn-solid) 65%,transparent);border-style:dashed}
.sector-card .ml-badge.ml-emerging, .sector-modal .ml-badge.ml-emerging{
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));
  border-color:color-mix(in srgb,var(--accent-solid) 52%,transparent)}
.sector-card .role-badge.role-micro, .sector-modal .role-badge.role-micro{
  background:var(--warn-bg);color:var(--warn-ink,var(--warn));
  border-color:color-mix(in srgb,var(--warn-solid) 55%,transparent);border-style:dashed}
.sector-card .ml-kpi.k-themes.on{
  border-color:color-mix(in srgb,var(--accent-solid) 62%,transparent);
  background:var(--accent-bg);color:var(--accent-ink,var(--accent))}
.sector-card .ml-kpi.k-crowded.on{
  border-color:color-mix(in srgb,var(--warn-solid) 62%,transparent);
  background:var(--warn-bg);color:var(--warn-ink,var(--warn))}
.sector-card .ml-ech-chip{
  display:inline-flex;align-items:center;height:16px;padding:0 5px;border-radius:3px;
  background:var(--card2);border:1px solid var(--line-soft);color:var(--dim);
  font-family:var(--font-ui);font-size:10px;white-space:nowrap}
.sector-card .ml-cw-inline{
  display:inline-flex;align-items:center;gap:2px;height:16px;padding:0 5px;border-radius:3px;
  font-family:var(--font-mono);font-size:10px;white-space:nowrap;
  background:var(--card2);border:1px solid var(--line-soft);color:var(--dim)}
.sector-card .ml-cw-inline.is-warn{
  background:var(--warn-bg);color:var(--warn-ink,var(--warn));
  border-color:color-mix(in srgb,var(--warn-solid) 55%,transparent);font-weight:600}

/* 主线赛道卡片栅格（3-8 条宏观主题） */
.sector-card .ml-th-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(440px,1fr));gap:10px}
.sector-card .ml-th-card{
  background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent-solid);
  border-radius:var(--r-base-md,12px);padding:11px 13px;display:flex;flex-direction:column;gap:8px;
  transition:border-color .12s ease,background .12s ease}
.sector-card .ml-th-card:hover{border-color:var(--accent)}
.sector-card .ml-th-card.lc-main_up{border-left-color:var(--up-solid)}
.sector-card .ml-th-card.lc-emerging{border-left-color:var(--accent-solid)}
.sector-card .ml-th-card.lc-benign_pullback{border-left-color:var(--warn-solid)}
.sector-card .ml-th-card.lc-crowded_warn{border-left-color:var(--warn-solid);border-left-style:dashed}
.sector-card .ml-th-card.lc-true_broken{border-left-color:var(--down-solid)}
.sector-card .ml-th-hd{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.sector-card .ml-th-rank{
  display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:50%;
  background:var(--card3);color:var(--fg-strong);font-family:var(--font-mono);font-size:11px;font-weight:700;flex:none}
.sector-card .ml-th-nm{font-family:var(--font-ui);font-size:14px;font-weight:700;color:var(--fg-strong)}
.sector-card .ml-lc-pill{
  display:inline-flex;align-items:center;gap:4px;height:19px;padding:0 7px;border-radius:var(--r-base-pill,999px);
  font-family:var(--font-ui);font-size:10.5px;font-weight:600;border:1px solid transparent;white-space:nowrap}
.sector-card .ml-lc-pill.lc-main_up{
  background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 45%,transparent)}
.sector-card .ml-lc-pill.lc-emerging{
  background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent-solid) 48%,transparent)}
.sector-card .ml-lc-pill.lc-benign_pullback{
  background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 50%,transparent)}
.sector-card .ml-lc-pill.lc-crowded_warn{
  background:color-mix(in srgb,var(--warn-solid) 18%,var(--down-bg));color:var(--warn-ink,var(--warn));
  border-color:color-mix(in srgb,var(--warn-solid) 65%,transparent);border-style:dashed}
.sector-card .ml-lc-pill.lc-true_broken{
  background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down-solid) 48%,transparent)}
.sector-card .ml-th-metrics{
  display:flex;align-items:center;gap:12px;flex-wrap:wrap;
  font-family:var(--font-ui);font-size:11.5px;color:var(--dim);font-variant-numeric:tabular-nums}
.sector-card .ml-th-metrics b{color:var(--fg)}
.sector-card .ml-th-metrics b.up{color:var(--up)}
.sector-card .ml-th-metrics b.dn{color:var(--down)}
.sector-card .ml-th-roles{display:flex;flex-direction:column;gap:5px;padding-top:5px;border-top:1px dashed var(--line-soft)}
.sector-card .ml-th-role-row{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.sector-card .ml-th-role-lbl{
  font-family:var(--font-ui);font-size:10.5px;color:var(--dim);min-width:58px;white-space:nowrap}
.sector-card .ml-th-role-lbl.is-micro{color:var(--warn-ink,var(--warn))}
.sector-card .ml-th-drawer-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding-top:3px}
.sector-card .ml-th-drawer-btn{
  display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:var(--r-base-pill,999px);
  border:1px solid var(--line);background:var(--card2);color:var(--dim);
  font-family:var(--font-ui);font-size:10.5px;cursor:pointer;white-space:nowrap}
.sector-card .ml-th-drawer-btn:hover{border-color:var(--accent);color:var(--fg)}
.sector-card .ml-th-drawer{
  display:flex;flex-direction:column;gap:6px;padding:8px 9px;border-radius:8px;
  background:var(--card2);border:1px dashed var(--line-soft)}
.sector-card .ml-th-drawer[hidden]{display:none}
.sector-card .ml-th-subrow{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.sector-card .ml-th-sublbl{font-family:var(--font-ui);font-size:10px;color:var(--dim);min-width:52px;white-space:nowrap}
.sector-card .ml-th-para-chip{
  display:inline-flex;align-items:center;padding:1px 6px;border-radius:4px;
  border:1px dashed var(--line);background:transparent;color:var(--dim);
  font-family:var(--font-ui);font-size:10px;opacity:.82;white-space:nowrap}
.sector-card .ml-bear-empty{
  padding:20px 16px;border-radius:var(--r-base-md,12px);
  background:var(--down-bg);border:1px dashed color-mix(in srgb,var(--down-solid) 48%,transparent);
  color:var(--down-ink,var(--down));font-family:var(--font-ui);font-size:13px;font-weight:600;
  text-align:center;line-height:1.6}
.sector-card .ml-bear-empty small{display:block;font-size:11.5px;font-weight:400;color:var(--dim);margin-top:4px}
.sector-modal .pc-stamp{
  display:inline-flex;align-items:center;height:15px;padding:0 4px;border-radius:3px;margin-left:3px;
  font-family:var(--font-ui);font-size:9.5px;line-height:1;font-weight:700;vertical-align:middle;white-space:nowrap;border:1px solid transparent}
.sector-modal .pc-stamp.is-s{
  background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 60%,transparent)}
.sector-modal .pc-stamp.is-a{
  background:transparent;color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent-solid) 52%,transparent);font-weight:600}
.sector-card .ml-th-pc-chip{
  display:inline-flex;align-items:center;height:18px;padding:0 6px;border-radius:var(--r-base-pill,999px);
  background:var(--warn-bg);color:var(--warn-ink,var(--warn));
  border:1px solid color-mix(in srgb,var(--warn-solid) 55%,transparent);
  font-family:var(--font-ui);font-size:10px;font-weight:700;white-space:nowrap}
.sector-card .ml-stk-pc{font-size:10px;font-weight:700;margin-left:2px}
.sector-card .ml-stk-pc.is-s{color:var(--warn-ink,var(--warn))}
.sector-card .ml-stk-pc.is-a{color:var(--accent-ink,var(--accent))}
`;

const LC_META = {
  EMERGING: { cls: 'lc-emerging', cn: '起势萌芽' },
  MAIN_UP: { cls: 'lc-main_up', cn: '主升发酵' },
  BENIGN_PULLBACK: { cls: 'lc-benign_pullback', cn: '良性回调' },
  CROWDED_WARN: { cls: 'lc-crowded_warn', cn: '高位拥挤预警' },
  TRUE_BROKEN: { cls: 'lc-true_broken', cn: '精准避坑C' },
};

const fmtSigned = (v, unit) => (v == null ? '—' : ((v > 0 ? '+' : '') + Number(v).toFixed(2) + (unit || '')));
const clsSigned = (v) => (v == null ? '' : (v > 0 ? 'up' : (v < 0 ? 'dn' : '')));

export function v3LifecycleMeta(stage) {
  return LC_META[String(stage || '').toUpperCase()] || { cls: 'lc-main_up', cn: '主升发酵' };
}

export function ensureMlV3Css(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d) return;
  const old = d.getElementById(ML_V3_STYLE_ID);
  if (old) {
    if (old.textContent !== ML_V3_CSS) old.textContent = ML_V3_CSS;
    return;
  }
  const s = d.createElement('style');
  s.id = ML_V3_STYLE_ID;
  s.textContent = ML_V3_CSS;
  d.head.appendChild(s);
}

export function isV3Doc(ml) {
  if (!ml || !ml.available) return false;
  if (ml.version === 'v3' || ml.v3_engine_version) return true;
  if (Array.isArray(ml.macro_themes) && (ml.macro_themes.length > 0 || ml.mkt_state3)) return true;
  return false;
}

function matchThemeQuery(th, q) {
  if (!q) return true;
  const fields = [th.theme_name, th.mother_concept, th.core_l2, th.lifecycle_cn, th.echelon_label];
  if (fields.some((f) => String(f || '').toLowerCase().includes(q))) return true;
  const stks = [].concat(th.u40_leaders || [], th.micro_cap_leaders || [], th.core_mids || []);
  if (stks.some((x) => String(x.name || '').toLowerCase().includes(q)
    || String(x.code6 || '').toLowerCase().includes(q))) return true;
  const subs = [].concat(th.l2_sectors || [], th.l3_sectors || [], th.core_concepts || []);
  if (subs.some((s) => String(s.name || '').toLowerCase().includes(q)
    || String(s.code || '').toLowerCase().includes(q))) return true;
  const folded = th.folded_parasite_concepts || [];
  return folded.some((nm) => String(nm || '').toLowerCase().includes(q));
}

function buildStockPill(x, kind, pcBadges) {
  const pctTxt = x.pct != null ? (' ' + fmtSigned(x.pct, '%')) : '';
  let badge = '<span class="role-badge role-leader">龙</span>';
  let tip = 'U40 主龙：15日' + (x.zt_15d || 0) + '涨停 / ' + (x.streak || 0) + '板';
  if (kind === 'micro') {
    badge = '<span class="role-badge role-leader role-micro">微</span>';
    tip = '小于40亿微盘警示龙（流动性弱、谨慎参与）：15日' + (x.zt_15d || 0) + '涨停 / ' + (x.streak || 0) + '板';
  } else if (kind === 'mid') {
    badge = '<span class="role-badge role-core">军</span>';
    tip = '容量趋势中军：板块占比 ' + (x.rel_w_pct != null ? Number(x.rel_w_pct).toFixed(2) + '%' : '—')
      + (x.bias_ma20 != null ? (' · MA20乖离 ' + Number(x.bias_ma20).toFixed(1) + '%') : '');
  }
  if (x.leader_ew20 != null) tip += ' · 联动 ew20=' + Number(x.leader_ew20).toFixed(2);
  if (x.from_sector) tip += ' · 来源：' + x.from_sector;
  if (x.pct != null) tip += ' · 涨跌 ' + fmtSigned(x.pct, '%');
  let pcMark = '';
  const pb = pcBadges && x.code6 ? pcBadges[String(x.code6)] : null;
  if (Array.isArray(pb) && Number(pb[1]) >= 75) {
    const isS = Number(pb[1]) >= 85;
    pcMark = '<span class="ml-stk-pc ' + (isS ? 'is-s' : 'is-a') + '">' + (isS ? '✦' : '◇') + '</span>';
    tip += ' · 纯量价完美图(' + (pb[0] || '') + ' · 匹配度' + Number(pb[1]).toFixed(1) + '%)';
  }

  return el('span', {
    class: 'ml-stk',
    'data-open-kline': x.code6,
    'data-open-name': x.name || x.code6,
    title: tip,
    html: esc(x.name || x.code6)
      + (pctTxt ? '<b class="' + clsSigned(x.pct) + '" style="font-size:10px;font-family:var(--font-mono)">' + esc(pctTxt) + '</b>' : '')
      + badge + pcMark,
  });
}

function buildSubChipRow(label, items, level, c) {
  if (!items || !items.length) return null;
  const row = el('div', { class: 'ml-th-subrow' });
  row.append(el('span', { class: 'ml-th-sublbl' }, label));
  items.forEach((s) => {
    const chip = el('button', {
      type: 'button',
      class: 'ml-cl-chip',
      'data-open-sector': s.code,
      title: (s.grade ? s.grade + '级 · ' : '')
        + '强度 ' + (s.score != null ? Number(s.score).toFixed(1) : '—')
        + (s.ex_topK_breadth != null ? (' · 去头广度 ' + (Number(s.ex_topK_breadth) * 100).toFixed(0) + '%') : '')
        + ' · 点击打开板块详情',
    });
    chip.append(document.createTextNode((s.name || s.code) + (s.grade ? (' ' + s.grade) : '')));
    if (s.pct != null) {
      chip.append(el('b', { class: clsSigned(s.pct) }, fmtSigned(s.pct, '%')));
    }
    chip.addEventListener('click', (ev) => {
      ev.stopPropagation();
      c._openDetail(s.code, s.name || s.code, level);
    });
    row.append(chip);
  });
  return row;
}

function buildThemeCard(th, c) {
  const lc = v3LifecycleMeta(th.lifecycle_stage);
  const pcState = getPerfectChartState();
  const pcBadges = (pcState && pcState.badges) || {};
  const card = el('div', { class: 'ml-th-card ' + lc.cls, 'data-theme-id': th.theme_id || '' });

  const hd = el('div', { class: 'ml-th-hd' });
  hd.append(
    el('span', { class: 'ml-th-rank' }, String(th.rank || '')),
    el('span', { class: 'ml-th-nm' }, th.theme_name || th.theme_id || '未命名赛道'),
    el('span', { class: 'ml-gr' }, (th.theme_grade || 'B') + '级'),
    el('span', {
      class: 'ml-lc-pill ' + lc.cls,
      title: '五段因果生命周期：' + (th.lifecycle_cn || lc.cn),
    }, th.lifecycle_cn || lc.cn),
  );
  if (th.crowd_score != null) {
    hd.append(el('span', {
      class: 'ml-cw-inline' + (th.crowd_warn ? ' is-warn' : ''),
      title: th.crowd_warn
        ? '4因子拥挤灯已亮（拥挤分 ' + Number(th.crowd_score).toFixed(1) + '）：高位拥挤切忌追高'
        : '4因子拥挤分 ' + Number(th.crowd_score).toFixed(1) + '（处于健康区间）',
    }, (th.crowd_warn ? '拥挤预警 ' : '拥挤 ') + Number(th.crowd_score).toFixed(0)));
  }
  if (th.echelon_label && th.echelon_label !== '无梯队') {
    hd.append(el('span', {
      class: 'ml-ech-chip',
      title: '梯队健康度 ' + (th.echelon_health != null ? Number(th.echelon_health).toFixed(1) : '—')
        + '（纯描述参考，不参与排序与评分）',
    }, th.echelon_label));
  }
  const pcSeen = new Set();
  [].concat(th.u40_leaders || [], th.micro_cap_leaders || [], th.core_mids || []).forEach((x) => {
    const c6 = x && x.code6 ? String(x.code6) : '';
    if (c6 && Array.isArray(pcBadges[c6]) && Number(pcBadges[c6][1]) >= 75) pcSeen.add(c6);
  });
  if (pcSeen.size > 0) {
    hd.append(el('span', {
      class: 'ml-th-pc-chip',
      title: '该主线龙头/中军中命中纯量价完美图（形态匹配度≥75%）的标的数',
    }, '✦ 完美图 ' + pcSeen.size));
  }
  const scPct = Math.max(0, Math.min(100, Number(th.theme_score || 0)));
  const scWrap = el('span', { class: 'ml-sc-wrap', title: '赛道综合强度分' });
  scWrap.append(
    el('span', { class: 'ml-sc' }, th.theme_score != null ? Number(th.theme_score).toFixed(1) : '—'),
    el('span', { class: 'ml-sbar', html: '<i style="width:' + scPct.toFixed(0) + '%"></i>' }),
  );
  hd.append(scWrap);
  card.append(hd);

  const met = el('div', { class: 'ml-th-metrics' });
  const parts = [];
  if (th.theme_pct != null) {
    parts.push('<span>今日均值 <b class="' + clsSigned(th.theme_pct) + '">' + fmtSigned(th.theme_pct, '%') + '</b></span>');
  }
  parts.push('<span>去头广度 <b>' + (th.ex_topK_breadth != null ? (Number(th.ex_topK_breadth) * 100).toFixed(0) + '%' : '—') + '</b></span>');
  parts.push('<span>Top3 5日超额 <b class="' + clsSigned(th.top3_ex_ret_5d) + '">' + fmtSigned(th.top3_ex_ret_5d, 'pp') + '</b></span>');
  parts.push('<span>关联板块 <b>' + (th.n_sectors || 0) + '</b></span>');
  met.innerHTML = parts.join('');
  card.append(met);

  const u40L = (th.u40_leaders || []).slice(0, 6);
  const micL = (th.micro_cap_leaders || []).slice(0, 4);
  const mids = (th.core_mids || []).slice(0, 6);
  if (u40L.length || micL.length || mids.length) {
    const rolesBox = el('div', { class: 'ml-th-roles' });
    if (u40L.length) {
      const row = el('div', { class: 'ml-th-role-row' });
      row.append(el('span', { class: 'ml-th-role-lbl' }, 'U40 主龙'));
      u40L.forEach((x) => row.append(buildStockPill(x, 'u40', pcBadges)));
      rolesBox.append(row);
    }
    if (micL.length) {
      const row = el('div', { class: 'ml-th-role-row' });
      row.append(el('span', { class: 'ml-th-role-lbl is-micro', title: '流通市值小于40亿，仅作情绪观察警示' }, '<40亿微盘'));
      micL.forEach((x) => row.append(buildStockPill(x, 'micro', pcBadges)));
      rolesBox.append(row);
    }
    if (mids.length) {
      const row = el('div', { class: 'ml-th-role-row' });
      row.append(el('span', { class: 'ml-th-role-lbl' }, '容量中军'));
      mids.forEach((x) => row.append(buildStockPill(x, 'mid', pcBadges)));
      rolesBox.append(row);
    }
    card.append(rolesBox);
  }

  const l2s = th.l2_sectors || [];
  const l3s = th.l3_sectors || [];
  const cons = th.core_concepts || [];
  const paras = th.folded_parasite_concepts || [];
  if (l2s.length || l3s.length || cons.length || paras.length) {
    const bar = el('div', { class: 'ml-th-drawer-bar' });
    const summary = '行业与细分概念 (L2 ' + l2s.length + ' · L3 ' + l3s.length + ' · 概念 ' + cons.length + ')'
      + (paras.length ? (' · 已折 ' + paras.length + ' 寄生') : '');
    const btn = el('button', {
      type: 'button',
      class: 'ml-th-drawer-btn',
      'data-theme-drawer-toggle': '1',
    }, summary + ' ▾');
    const drawer = el('div', { class: 'ml-th-drawer', hidden: true });
    const rL2 = buildSubChipRow('L2 行业', l2s, 'L2', c);
    const rL3 = buildSubChipRow('L3 行业', l3s, 'L3', c);
    const rCon = buildSubChipRow('核心概念', cons, 'CONCEPT', c);
    if (rL2) drawer.append(rL2);
    if (rL3) drawer.append(rL3);
    if (rCon) drawer.append(rCon);
    if (paras.length) {
      const pRow = el('div', { class: 'ml-th-subrow' });
      pRow.append(el('span', { class: 'ml-th-sublbl', title: '被 Track 1 反寄生/归因竞争折叠的衍生蹭热度概念' }, '已折寄生'));
      paras.forEach((nm) => pRow.append(el('span', { class: 'ml-th-para-chip' }, nm)));
      drawer.append(pRow);
    }
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const willOpen = drawer.hidden;
      drawer.hidden = !willOpen;
      btn.textContent = summary + (willOpen ? ' ▴' : ' ▾');
    });
    bar.append(btn);
    card.append(bar, drawer);
  }

  return card;
}

export function renderMacroThemesSection(ml, c, q) {
  const raw = Array.isArray(ml.macro_themes) ? ml.macro_themes : [];
  if (!raw.length && !q) {
    const isBear = ml.mkt_state3 === '空' || (ml.amv_regime && ml.amv_regime.state === '空');
    const msg = isBear
      ? '空头防御日 · 零合格主线赛道（v3 自动空仓收口，严控回撤）'
      : '今日暂无满足门槛的主线赛道';
    const sub = isBear
      ? '可切换上方「活跃板块」或「精准避坑C」查看全市场明细'
      : '可切换上方「活跃板块」查看全市场 L2/L3 与概念明细';
    return el('div', {
      class: 'ml-bear-empty',
      html: esc(msg) + '<small>' + esc(sub) + '</small>',
    });
  }
  const filtered = raw.filter((th) => matchThemeQuery(th, q));
  if (!filtered.length) {
    return el('div', { class: 'rb-empty' }, '未找到匹配「' + q + '」的主线赛道或核心个股');
  }
  const grid = el('div', { class: 'ml-th-grid' });
  filtered.forEach((th) => grid.append(buildThemeCard(th, c)));
  return grid;
}
