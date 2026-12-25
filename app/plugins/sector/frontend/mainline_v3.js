// 板块卡片 · 0AMV 主线雷达 v3 主题赛道视图（零裸色，全部走 themes.css token）
import { el, esc } from './board.js';
import { getPerfectChartState } from './detail_render.js';

const ML_V3_STYLE_ID = 'sector-mainline-v3-css';
export const ML_V3_CSS = `
.sector-card .ml-regime.trans,.sector-card .sec-regime-pill.trans,.sector-card .ml-cw-inline.is-warn,.sector-card .ml-lc-pill.lc-benign_pullback,.sector-modal .pc-stamp.is-s,.sector-card .ml-th-pc-chip{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 52%,transparent)}
.sector-card .ml-v3-tag,.sector-card .ml-para-stat,.sector-card .ml-th-pc-chip{display:inline-flex;align-items:center;height:1.25rem;padding:0 7px;border-radius:var(--radius-pill);font-family:var(--font-ui);font-size:0.6875rem;white-space:nowrap}
.sector-card .ml-v3-tag,.sector-card .ml-badge.ml-emerging,.sector-modal .ml-badge.ml-emerging,.sector-card .ml-lc-pill.lc-emerging{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border:1px solid color-mix(in srgb,var(--accent-solid) 48%,transparent);font-weight:600}
.sector-card .ml-para-stat{background:var(--card2);color:var(--dim);border:1px dashed var(--line)}
.sector-card .ml-badge.ml-crowded,.sector-modal .ml-badge.ml-crowded,.sector-card .ml-lc-pill.lc-crowded_warn{background:color-mix(in srgb,var(--warn-solid) 18%,var(--down-bg));color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 65%,transparent);border-style:dashed}
.sector-card .role-badge.role-micro,.sector-modal .role-badge.role-micro{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 55%,transparent);border-style:dashed}
.sector-card .ml-kpi.k-themes.on{border-color:color-mix(in srgb,var(--accent-solid) 62%,transparent);background:var(--accent-bg);color:var(--accent-ink,var(--accent))}
.sector-card .ml-kpi.k-crowded.on{border-color:color-mix(in srgb,var(--warn-solid) 62%,transparent);background:var(--warn-bg);color:var(--warn-ink,var(--warn))}
.sector-card .ml-ech-chip,.sector-card .ml-cw-inline{display:inline-flex;align-items:center;gap:2px;height:1.15rem;padding:0 5px;border-radius:3px;background:var(--card2);border:1px solid var(--line-soft);color:var(--dim);font-family:var(--font-ui);font-size:0.6875rem;white-space:nowrap}
.sector-card .ml-cw-inline{font-family:var(--font-mono);font-variant-numeric:tabular-nums}.sector-card .ml-cw-inline.is-warn{font-weight:600}
.sector-card .ml-th-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,26rem),1fr));gap:10px}
.sector-card .ml-th-card{min-width:0;background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent-solid);border-radius:var(--radius-md);padding:11px 13px;display:flex;flex-direction:column;gap:8px;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.sector-card .ml-th-card:hover{border-color:var(--accent)}
.sector-card .ml-th-card.lc-main_up{border-left-color:var(--up-solid)}.sector-card .ml-th-card.lc-emerging{border-left-color:var(--accent-solid)}.sector-card .ml-th-card.lc-benign_pullback{border-left-color:var(--warn-solid)}.sector-card .ml-th-card.lc-crowded_warn{border-left-color:var(--warn-solid);border-left-style:dashed}.sector-card .ml-th-card.lc-true_broken{border-left-color:var(--down-solid)}
.sector-card .ml-th-hd,.sector-card .ml-th-role-row,.sector-card .ml-th-drawer-bar,.sector-card .ml-th-subrow{display:flex;align-items:center;gap:5px;flex-wrap:wrap}.sector-card .ml-th-hd,.sector-card .ml-th-drawer-bar{gap:6px}
.sector-card .ml-th-rank{display:inline-flex;align-items:center;justify-content:center;width:1.3rem;height:1.3rem;border-radius:50%;background:var(--card3);color:var(--fg-strong);font-family:var(--font-mono);font-size:0.6875rem;font-weight:700;flex:none;font-variant-numeric:tabular-nums}
.sector-card .ml-th-nm{font-family:var(--font-ui);font-size:0.9375rem;font-weight:700;color:var(--fg-strong)}
.sector-card .ml-lc-pill{display:inline-flex;align-items:center;gap:4px;height:1.25rem;padding:0 7px;border-radius:var(--radius-pill);font-family:var(--font-ui);font-size:0.6875rem;font-weight:600;border:1px solid transparent;white-space:nowrap}
.sector-card .ml-lc-pill.lc-main_up{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 45%,transparent)}
.sector-card .ml-lc-pill.lc-true_broken{background:var(--down-bg);color:var(--down-ink,var(--down));border-color:color-mix(in srgb,var(--down-solid) 48%,transparent)}
.sector-card .ml-th-metrics{display:flex;align-items:center;gap:12px;flex-wrap:wrap;font-family:var(--font-ui);font-size:0.75rem;color:var(--dim);font-variant-numeric:tabular-nums}.sector-card .ml-th-metrics b{color:var(--fg)}.sector-card .ml-th-metrics b.up{color:var(--up)}.sector-card .ml-th-metrics b.dn{color:var(--down)}
.sector-card .ml-th-roles{display:flex;flex-direction:column;gap:5px;padding-top:5px;border-top:1px dashed var(--line-soft)}.sector-card .ml-th-role-lbl{font-family:var(--font-ui);font-size:0.6875rem;color:var(--dim);min-width:3.75rem;white-space:nowrap}
.sector-card .ml-th-role-lbl.is-micro{color:var(--warn-ink,var(--warn))}.sector-card .ml-th-drawer-bar{padding-top:3px}
.sector-card .ml-th-drawer-btn{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:var(--radius-pill);border:1px solid var(--line);background:var(--card2);color:var(--dim);font-family:var(--font-ui);font-size:0.6875rem;cursor:pointer;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard)}.sector-card .ml-th-drawer-btn:hover{border-color:var(--accent);color:var(--fg)}
.sector-card .ml-th-drawer{display:flex;flex-direction:column;gap:6px;padding:8px 9px;border-radius:var(--radius-sm);background:var(--card2);border:1px dashed var(--line-soft)}.sector-card .ml-th-drawer[hidden]{display:none}
.sector-card .ml-th-sublbl{font-family:var(--font-ui);font-size:0.6875rem;color:var(--dim);min-width:3.5rem;white-space:nowrap}
.sector-card .ml-th-para-chip{display:inline-flex;align-items:center;padding:1px 6px;border-radius:4px;border:1px dashed var(--line);background:transparent;color:var(--dim);font-family:var(--font-ui);font-size:0.6875rem;opacity:.82;white-space:nowrap}
.sector-card .ml-bear-empty{padding:20px 16px;border-radius:var(--radius-md);background:var(--down-bg);border:1px dashed color-mix(in srgb,var(--down-solid) 48%,transparent);color:var(--down-ink,var(--down));font-family:var(--font-ui);font-size:0.8125rem;font-weight:600;text-align:center;line-height:1.6}
.sector-card .ml-bear-empty small{display:block;font-size:0.75rem;font-weight:400;color:var(--dim);margin-top:4px}
.sector-modal .pc-stamp{display:inline-flex;align-items:center;height:1.1rem;padding:0 4px;border-radius:3px;margin-left:3px;font-family:var(--font-ui);font-size:0.6875rem;line-height:1;font-weight:700;vertical-align:middle;white-space:nowrap;border:1px solid transparent}
.sector-modal .pc-stamp.is-a{background:transparent;color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent-solid) 52%,transparent);font-weight:600}
.sector-card .ml-th-pc-chip{padding:0 6px;font-size:0.6875rem;font-weight:700;border:1px solid color-mix(in srgb,var(--warn-solid) 55%,transparent)}
.sector-card .ml-stk b{font-size:0.6875rem;font-family:var(--font-mono);font-variant-numeric:tabular-nums}
.sector-card .ml-stk-pc{font-size:0.6875rem;font-weight:700;margin-left:2px}.sector-card .ml-stk-pc.is-s{color:var(--warn-ink,var(--warn))}.sector-card .ml-stk-pc.is-a{color:var(--accent-ink,var(--accent))}
@container (max-width:920px){.sector-card .ml-th-grid{grid-template-columns:minmax(0,1fr)}}
html[data-userfx="off"] .sector-card .ml-th-card,html[data-userfx="off"] .sector-card .ml-th-drawer-btn{transition:none}
@media (prefers-reduced-motion:reduce){.sector-card .ml-th-card,.sector-card .ml-th-drawer-btn{transition:none}}
`;

const LC_META = {
  EMERGING: { cls: 'lc-emerging', cn: '起势萌芽' }, MAIN_UP: { cls: 'lc-main_up', cn: '主升发酵' },
  BENIGN_PULLBACK: { cls: 'lc-benign_pullback', cn: '良性回调' }, CROWDED_WARN: { cls: 'lc-crowded_warn', cn: '高位拥挤预警' },
  TRUE_BROKEN: { cls: 'lc-true_broken', cn: '精准避坑C' },
};
const fmtSigned = (v, unit) => (v == null ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}${unit || ''}`);
const clsSigned = (v) => (v == null ? '' : (v > 0 ? 'up' : (v < 0 ? 'dn' : '')));
export const v3LifecycleMeta = (stage) => LC_META[String(stage || '').toUpperCase()] || LC_META.MAIN_UP;
export const isV3Doc = (ml) => !!(ml?.available && (ml.version === 'v3' || ml.v3_engine_version || (Array.isArray(ml.macro_themes) && (ml.macro_themes.length > 0 || ml.mkt_state3))));

export function ensureMlV3Css(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d) return;
  const old = d.getElementById(ML_V3_STYLE_ID);
  if (old) { if (old.textContent !== ML_V3_CSS) old.textContent = ML_V3_CSS; return; }
  d.head.appendChild(Object.assign(d.createElement('style'), { id: ML_V3_STYLE_ID, textContent: ML_V3_CSS }));
}

function matchThemeQuery(th, q) {
  if (!q) return true;
  const has = (v) => String(v || '').toLowerCase().includes(q);
  return [th.theme_name, th.mother_concept, th.core_l2, th.lifecycle_cn, th.echelon_label, ...(th.folded_parasite_concepts || [])].some(has)
    || [...(th.u40_leaders || []), ...(th.micro_cap_leaders || []), ...(th.core_mids || [])].some((x) => has(x.name) || has(x.code6))
    || [...(th.l2_sectors || []), ...(th.l3_sectors || []), ...(th.core_concepts || [])].some((s) => has(s.name) || has(s.code));
}

function buildStockPill(x, kind, pcBadges) {
  const pctTxt = x.pct != null ? ' ' + fmtSigned(x.pct, '%') : '';
  const badge = kind === 'micro' ? '<span class="role-badge role-leader role-micro">微</span>' : (kind === 'mid' ? '<span class="role-badge role-core">军</span>' : '<span class="role-badge role-leader">龙</span>');
  let tip = kind === 'mid'
    ? `容量趋势中军：板块占比 ${x.rel_w_pct != null ? Number(x.rel_w_pct).toFixed(2) + '%' : '—'}${x.bias_ma20 != null ? ` · MA20乖离 ${Number(x.bias_ma20).toFixed(1)}%` : ''}`
    : `${kind === 'micro' ? '小于40亿微盘警示龙（流动性弱、谨慎参与）' : 'U40 主龙'}：15日${x.zt_15d || 0}涨停 / ${x.streak || 0}板`;
  if (x.leader_ew20 != null) tip += ` · 联动 ew20=${Number(x.leader_ew20).toFixed(2)}`;
  if (x.from_sector) tip += ` · 来源：${x.from_sector}`;
  if (x.pct != null) tip += ` · 涨跌 ${fmtSigned(x.pct, '%')}`;
  let pcMark = '';
  const pb = pcBadges && x.code6 ? pcBadges[String(x.code6)] : null;
  if (Array.isArray(pb) && Number(pb[1]) >= 75) {
    const isS = Number(pb[1]) >= 85;
    pcMark = `<span class="ml-stk-pc ${isS ? 'is-s' : 'is-a'}">${isS ? '✦' : '◇'}</span>`;
    tip += ` · 纯量价完美图(${pb[0] || ''} · 匹配度${Number(pb[1]).toFixed(1)}%)`;
  }
  return el('span', { class: 'ml-stk', 'data-ctx': 'stock', 'data-code': x.code6, 'data-name': x.name || x.code6, 'data-open-kline': x.code6, 'data-open-name': x.name || x.code6, title: tip,
    html: esc(x.name || x.code6) + (pctTxt ? `<b class="${clsSigned(x.pct)}">${esc(pctTxt)}</b>` : '') + badge + pcMark });
}

function buildSubChipRow(label, items, level, c) {
  if (!items?.length) return null;
  const row = el('div', { class: 'ml-th-subrow' });
  row.append(el('span', { class: 'ml-th-sublbl' }, label));
  for (const s of items) {
    const chip = el('button', { type: 'button', class: 'ml-cl-chip', 'data-ctx': 'sector', 'data-code': s.code, 'data-name': s.name || s.code, 'data-open-sector': s.code,
      title: `${s.grade ? s.grade + '级 · ' : ''}强度 ${s.score != null ? Number(s.score).toFixed(1) : '—'}${s.ex_topK_breadth != null ? ` · 去头广度 ${(Number(s.ex_topK_breadth) * 100).toFixed(0)}%` : ''} · 点击打开板块详情`,
      onclick: (ev) => { ev.stopPropagation(); c._openDetail(s.code, s.name || s.code, level); } });
    chip.append(document.createTextNode((s.name || s.code) + (s.grade ? ' ' + s.grade : '')));
    if (s.pct != null) chip.append(el('b', { class: clsSigned(s.pct) }, fmtSigned(s.pct, '%')));
    row.append(chip);
  }
  return row;
}

function buildThemeCard(th, c) {
  const lc = v3LifecycleMeta(th.lifecycle_stage), pcBadges = getPerfectChartState()?.badges || {};
  const card = el('div', { class: 'ml-th-card ' + lc.cls, 'data-theme-id': th.theme_id || '', 'data-feed-card': '1' }), hd = el('div', { class: 'ml-th-hd' });
  hd.append(el('span', { class: 'ml-th-rank' }, String(th.rank || '')), el('span', { class: 'ml-th-nm' }, th.theme_name || th.theme_id || '未命名赛道'),
    el('span', { class: 'ml-gr' }, (th.theme_grade || 'B') + '级'), el('span', { class: 'ml-lc-pill ' + lc.cls, title: '五段因果生命周期：' + (th.lifecycle_cn || lc.cn) }, th.lifecycle_cn || lc.cn));
  if (th.crowd_score != null) {
    const cs = Number(th.crowd_score);
    hd.append(el('span', { class: 'ml-cw-inline' + (th.crowd_warn ? ' is-warn' : ''), title: th.crowd_warn ? `4因子拥挤灯已亮（拥挤分 ${cs.toFixed(1)}）：高位拥挤切忌追高` : `4因子拥挤分 ${cs.toFixed(1)}（处于健康区间）` }, (th.crowd_warn ? '拥挤预警 ' : '拥挤 ') + cs.toFixed(0)));
  }
  if (th.echelon_label && th.echelon_label !== '无梯队') hd.append(el('span', { class: 'ml-ech-chip', title: `梯队健康度 ${th.echelon_health != null ? Number(th.echelon_health).toFixed(1) : '—'}（纯描述参考，不参与排序与评分）` }, th.echelon_label));
  const pcSeen = new Set([...(th.u40_leaders || []), ...(th.micro_cap_leaders || []), ...(th.core_mids || [])].map((x) => (x?.code6 ? String(x.code6) : '')).filter((c6) => c6 && Array.isArray(pcBadges[c6]) && Number(pcBadges[c6][1]) >= 75));
  if (pcSeen.size > 0) hd.append(el('span', { class: 'ml-th-pc-chip', title: '该主线龙头/中军中命中纯量价完美图（形态匹配度≥75%）的标的数' }, '✦ 完美图 ' + pcSeen.size));
  const scWrap = el('span', { class: 'ml-sc-wrap', title: '赛道综合强度分' });
  scWrap.append(el('span', { class: 'ml-sc' }, th.theme_score != null ? Number(th.theme_score).toFixed(1) : '—'), el('span', { class: 'ml-sbar', html: `<i style="width:${Math.max(0, Math.min(100, Number(th.theme_score || 0))).toFixed(0)}%"></i>` }));
  hd.append(scWrap);
  card.append(hd, el('div', {
    class: 'ml-th-metrics',
    html: (th.theme_pct != null ? `<span>今日均值 <b class="${clsSigned(th.theme_pct)}">${fmtSigned(th.theme_pct, '%')}</b></span>` : '')
      + `<span>去头广度 <b>${th.ex_topK_breadth != null ? (Number(th.ex_topK_breadth) * 100).toFixed(0) + '%' : '—'}</b></span>`
      + `<span>Top3 5日超额 <b class="${clsSigned(th.top3_ex_ret_5d)}">${fmtSigned(th.top3_ex_ret_5d, 'pp')}</b></span><span>关联板块 <b>${th.n_sectors || 0}</b></span>`,
  }));
  const roleDefs = [['U40 主龙', 'u40', (th.u40_leaders || []).slice(0, 6), '', null], ['<40亿微盘', 'micro', (th.micro_cap_leaders || []).slice(0, 4), ' is-micro', '流通市值小于40亿，仅作情绪观察警示'], ['容量中军', 'mid', (th.core_mids || []).slice(0, 6), '', null]].filter((d) => d[2].length);
  if (roleDefs.length) {
    const rolesBox = el('div', { class: 'ml-th-roles' });
    for (const [lbl, kind, arr, cls, tip] of roleDefs) { const row = el('div', { class: 'ml-th-role-row' }); row.append(el('span', { class: 'ml-th-role-lbl' + cls, title: tip }, lbl)); arr.forEach((x) => row.append(buildStockPill(x, kind, pcBadges))); rolesBox.append(row); }
    card.append(rolesBox);
  }
  const l2s = th.l2_sectors || [], l3s = th.l3_sectors || [], cons = th.core_concepts || [], paras = th.folded_parasite_concepts || [];
  if (l2s.length || l3s.length || cons.length || paras.length) {
    const summary = `行业与细分概念 (L2 ${l2s.length} · L3 ${l3s.length} · 概念 ${cons.length})${paras.length ? ` · 已折 ${paras.length} 寄生` : ''}`;
    const drawer = el('div', { class: 'ml-th-drawer', hidden: true });
    [['L2 行业', l2s, 'L2'], ['L3 行业', l3s, 'L3'], ['核心概念', cons, 'CONCEPT']].forEach(([lbl, arr, lv]) => { const r = buildSubChipRow(lbl, arr, lv, c); if (r) drawer.append(r); });
    if (paras.length) { const pRow = el('div', { class: 'ml-th-subrow' }); pRow.append(el('span', { class: 'ml-th-sublbl', title: '被 Track 1 反寄生/归因竞争折叠的衍生蹭热度概念' }, '已折寄生')); paras.forEach((nm) => pRow.append(el('span', { class: 'ml-th-para-chip' }, nm))); drawer.append(pRow); }
    const bar = el('div', { class: 'ml-th-drawer-bar' });
    const btn = el('button', { type: 'button', class: 'ml-th-drawer-btn', 'data-theme-drawer-toggle': '1', onclick: (ev) => { ev.stopPropagation(); drawer.hidden = !drawer.hidden; btn.textContent = summary + (drawer.hidden ? ' ▾' : ' ▴'); } }, summary + ' ▾');
    bar.append(btn); card.append(bar, drawer);
  }
  return card;
}

export function renderMacroThemesSection(ml, c, q) {
  const raw = Array.isArray(ml.macro_themes) ? ml.macro_themes : [];
  if (!raw.length && !q) {
    const isBear = ml.mkt_state3 === '空' || ml.amv_regime?.state === '空';
    return el('div', { class: 'ml-bear-empty', html: esc(isBear ? '空头防御日 · 零合格主线赛道（v3 自动空仓收口，严控回撤）' : '今日暂无满足门槛的主线赛道') + `<small>${esc(isBear ? '可切换上方「活跃板块」或「精准避坑C」查看全市场明细' : '可切换上方「活跃板块」查看全市场 L2/L3 与概念明细')}</small>` });
  }
  const filtered = raw.filter((th) => matchThemeQuery(th, q));
  if (!filtered.length) return el('div', { class: 'rb-empty' }, `未找到匹配「${q}」的主线赛道或核心个股`);
  const grid = el('div', { class: 'ml-th-grid' }); filtered.forEach((th) => grid.append(buildThemeCard(th, c)));
  return grid;
}
