// 概念追踪 · 顶部视图胶囊、阶段光谱筛选条与左侧概念热度卡列表（import 期零 DOM 副作用）

import {
  CHAIN_FILTERS, HEAT_FILTERS, VIEWS, WATCH_FILTERS,
  buildConceptStockPool, chainStatusMap, conceptKeyOf, countConceptTargets,
  esc, findMatchingChain, heatInfo, splitWatchTitle, watchBiasInfo,
} from './helpers.js';

export function chipHtml(name, code, kind, tipSuffix) {
  const nm = name == null ? '' : String(name);
  if (!code) return `<span class="cp-chip cp-chip-off${kind === 'label' ? ' cp-chip-cat' : ''}">${esc(nm)}</span>`;
  const tip = esc(code) + (tipSuffix ? ' · ' + esc(tipSuffix) : ' · 点击看 K 线');
  return `<span class="cp-chip cp-chip-link" data-open-kline="${esc(code)}" data-open-name="${esc(nm)}" title="${tip}">${esc(nm)}</span>`;
}

export function chainChipsHtml(items, tipSuffix) {
  let html = '';
  let grp = [];
  const flush = () => { if (grp.length) { html += `<span class="cp-chip-grp">${grp.join('')}</span>`; grp = []; } };
  for (const o of items) {
    const chip = chipHtml(o.name, o.code, o.kind, tipSuffix);
    if (o.in_group) grp.push(chip);
    else { flush(); html += chip; }
  }
  flush();
  return html;
}

export function sectorChipHtml(sec) {
  if (!sec || !sec.name) return '';
  if (!sec.code) return `<span class="cp-chip cp-chip-off">▤ ${esc(sec.name)}</span>`;
  const srcNote = sec.src ? `（${sec.src}）· ` : '';
  return `<span class="cp-chip cp-chip-link cp-chip-sec" data-open-amv="${esc(sec.code)}" data-open-name="${esc(sec.name)}" title="${esc(sec.code)} ${srcNote}点击查看板块详情">▤ ${esc(sec.name)}</span>`;
}

export function mainlineBadgeHtml(ml) {
  if (!ml || !ml.code) return '';
  const g = String(ml.grade || '').toUpperCase();
  const gCls = ['S', 'A', 'B', 'C', 'D'].includes(g) ? ` is-${g.toLowerCase()}` : '';
  const sc = (ml.score != null && isFinite(Number(ml.score))) ? Number(ml.score).toFixed(1) : '—';
  const tip = `0AMV主线雷达(${ml.asof || '—'})：${ml.name || ml.code} ${g || '—'}级 ${sc}分`
    + (ml.lifecycle ? ` · ${ml.lifecycle}` : '') + (ml.crowd_warn ? ' · 高位拥挤预警' : '') + '（点击打开板块详情）';
  return `<span class="cp-ml-pill${gCls}" data-open-amv="${esc(ml.code)}" data-open-name="${esc(ml.name || ml.code)}" title="${esc(tip)}">${esc(`${g || '—'} ${sc}${ml.amv_state ? ' · ' + ml.amv_state : ''}`)}</span>`;
}

export function eventBadgeHtml(ev) {
  if (!ev || !ev.id) return '';
  const tip = `事件时间轴：${ev.name || ev.id}（最近 ${ev.last || '—'} · ${ev.node_count || 0}节点）· 点击查看时间轴`;
  return `<button type="button" class="cp-ev-link" data-open-event="${esc(ev.id)}" title="${esc(tip)}">时间轴${esc(ev.status ? ' · ' + ev.status : '')}</button>`;
}

export function segHtml(n, color, label) {
  return n > 0
    ? `<div class="cp-seg" style="flex:${n};background:var(--${color}-solid);color:var(--${color}-on)" title="${esc(label)} ${n}">${n}</div>`
    : '';
}

export function tabsHtml(S) {
  const c = (S.data && S.data.counts) || {};
  return VIEWS.map(([key, label]) => {
    const on = S.view === key;
    return `<button type="button" class="cp-pill${on ? ' active' : ''}" data-cptab="${key}" role="tab" aria-selected="${on}"><span>${esc(label)}</span><b>${c[key] || 0}</b></button>`;
  }).join('');
}

const fchipsHtml = (defs, cur, cntMap, withCls = true) => defs.map(([k, lbl]) => {
  const on = cur === k;
  const cls = (withCls && k !== 'all') ? ` is-${k}` : '';
  return `<button type="button" class="cp-fchip${cls}${on ? ' active' : ''}" data-cpfilter="${k}" aria-pressed="${on}"><span>${esc(lbl)}</span><b>${cntMap[k] || 0}</b></button>`;
}).join('');

export function toolbarHtml(S, filtered) {
  const d = S.data || {};
  const view = S.view;
  const list = Array.isArray(d[view]) ? d[view] : [];
  let chipsHtml = '<span class="cp-cnt-stat">历史已归档概念 · 保留复检与产业链笔记</span>';
  let specHtml = '';

  if (view === 'active') {
    const c = d.counts || {};
    const cnt = {
      all: list.length,
      hot: c.hot || list.filter((x) => x.heat === 'hot').length,
      warm: c.warm || list.filter((x) => x.heat === 'warm').length,
      cool: c.cool || list.filter((x) => x.heat === 'cool').length,
    };
    chipsHtml = fchipsHtml(HEAT_FILTERS, S.filter, cnt);
    specHtml = `<div class="cp-spec-mini" title="阶段光谱：红=主升/催化 · 黄=分歧/兑现 · 蓝=降温/蓄势"><span class="cp-cnt-stat">阶段光谱</span><div class="cp-spec-track">${segHtml(cnt.hot, 'up', '主升/催化中')}${segHtml(cnt.warm, 'warn', '分歧/兑现')}${segHtml(cnt.cool, 'accent', '降温/蓄势')}</div></div>`;
  } else if (view === 'watch') {
    const cnt = {
      all: list.length,
      bull: list.filter((w) => w.kind === 'bull').length,
      bear: list.filter((w) => w.kind === 'bear').length,
      na: list.filter((w) => w.kind !== 'bull' && w.kind !== 'bear').length,
    };
    chipsHtml = fchipsHtml(WATCH_FILTERS, S.filter, cnt);
    specHtml = `<div class="cp-spec-mini" title="观察方向多空分布（AMV 口径）"><span class="cp-cnt-stat">多空分布</span><div class="cp-spec-track">${segHtml(cnt.bull, 'up', '偏多')}${segHtml(cnt.na, 'accent', '待定')}${segHtml(cnt.bear, 'down', '偏空')}</div></div>`;
  } else if (view === 'chain') {
    const st = chainStatusMap(d);
    const cnt = {
      all: list.length,
      linked: list.filter((x) => st.has(String(x.name || '').trim())).length,
      stocked: list.filter((x) => buildConceptStockPool('chain', x, d).length > 0).length,
    };
    chipsHtml = fchipsHtml(CHAIN_FILTERS, S.filter, cnt, false);
  }
  const shown = Array.isArray(filtered) ? filtered.length : 0;
  return `<div class="cp-toolbar-l">${chipsHtml}</div><div class="cp-toolbar-r">${specHtml}<span class="cp-cnt-stat">显示 <b>${shown}</b> / ${list.length} 项</span></div>`;
}

function cardShell({ cls, key, idx, slug, name, title, sub, badgeCls, badgeTxt, heatLbl, heatTip, fillCls, pct, extraPills, summaryHtml, footLeft, footRight, selected }) {
  return `<article class="cp-mcard pv-card card ${cls}${selected ? ' is-selected' : ''}" data-cpselect="${esc(key)}" data-cpidx="${idx}"${slug ? ` data-slug="${esc(slug)}"` : ''} data-name="${esc(name)}" tabindex="0" role="option" aria-selected="${selected}">`
    + `<div class="cp-mcard-top"><div class="cp-mcard-titlebox"><div class="cp-mcard-name">${esc(title)}</div>${sub ? `<div class="cp-mcard-sub" title="${esc(sub)}">${esc(sub)}</div>` : ''}</div><span class="cp-badge ${badgeCls}">${esc(badgeTxt)}</span></div>`
    + `<div class="cp-heat-row"><span class="cp-heat-lbl">${esc(heatLbl)}</span><div class="cp-heat-track"${heatTip ? ` title="${esc(heatTip)}"` : ''}><div class="cp-heat-fill ${fillCls}" style="width:${pct}%"></div></div>${extraPills}</div>`
    + `<div class="cp-mcard-summary">${summaryHtml}</div>`
    + `<div class="cp-mcard-foot">${footLeft}<span>${footRight}</span></div></article>`;
}

function activeCard(a, idx, data, selectedKey) {
  const key = conceptKeyOf('active', a, idx);
  const hi = heatInfo(a);
  const cnt = countConceptTargets('active', a, data);
  const det = (Array.isArray(a.targets_detail) && a.targets_detail.length) ? a.targets_detail : (a.targets || []).map((t) => ({ name: t, code: '' }));
  const firstSec = (Array.isArray(a.sectors_list) && a.sectors_list[0]) || null;
  const top = [a.logic && `<b>${esc(a.logic)}</b>`, a.duration && esc(a.duration)].filter(Boolean).join(' · ');
  const summaryHtml = a.next_node ? (top ? `${top} — ${esc(a.next_node)}` : esc(a.next_node)) : (top || '暂无最新跟踪摘要');
  const preview = det.slice(0, 3).map((t) => chipHtml(t && t.name, (t || {}).code, null, '点击看 K 线')).join('');
  return cardShell({
    cls: hi.cls, key, idx, slug: a.slug, name: a.name, title: a.name,
    badgeCls: hi.cls, badgeTxt: a.stage_short || a.stage || '—',
    heatLbl: hi.label, heatTip: `阶段热度指示：${hi.label}`, fillCls: hi.cls, pct: hi.pct,
    extraPills: `<span class="cp-cnt-pill" title="共关联 ${cnt.playable} 只可看盘成分股">${cnt.total} 成分股</span>`
      + (a.mainline ? mainlineBadgeHtml(a.mainline) : (firstSec ? `<span class="cp-cnt-pill">▤ ${esc(firstSec.name)}</span>` : ''))
      + (a.event ? eventBadgeHtml(a.event) : ''),
    summaryHtml,
    footLeft: `<div class="cp-mcard-chips">${preview || '<span class="cp-empty-chip">暂无核心标的</span>'}${det.length > 3 ? `<span class="cp-cnt-pill">+${det.length - 3}</span>` : ''}</div>`,
    footRight: `更新 ${esc(a.updated || '—')}${a.slug ? ' · 笔记 ›' : ''}`,
    selected: key === selectedKey,
  });
}

function watchCard(w, idx, selectedKey) {
  const key = conceptKeyOf('watch', w, idx);
  const bi = watchBiasInfo(w);
  const { title, note } = splitWatchTitle(w.name);
  const secs = (Array.isArray(w.sectors_list) && w.sectors_list.length) ? w.sectors_list : [{ name: w.sectors || '—', code: '' }];
  const dts = Array.isArray(w.deltas) ? w.deltas : [];
  const deltaBadge = dts.length ? `<span class="cp-delta ${dts[0] >= 0 ? 'cp-bull' : 'cp-bear'}">${dts[0] >= 0 ? '+' : ''}${dts[0].toFixed(2)}</span>` : '';
  return cardShell({
    cls: bi.cls, key, idx, name: title, title, sub: note,
    badgeCls: bi.cls, badgeTxt: bi.label,
    heatLbl: 'AMV 倾向', fillCls: bi.cls, pct: bi.pct,
    extraPills: `<span class="cp-cnt-pill">${secs.length} 板块</span>${deltaBadge}`,
    summaryHtml: `<b>待验证</b> · ${esc(w.question || w.amv || '—')}`,
    footLeft: `<div class="cp-mcard-chips">${secs.slice(0, 2).map(sectorChipHtml).join('')}${secs.length > 2 ? `<span class="cp-cnt-pill">+${secs.length - 2}</span>` : ''}</div>`,
    footRight: '详情 ›',
    selected: key === selectedKey,
  });
}

function chainCard(x, idx, data, stMap, selectedKey) {
  const key = conceptKeyOf('chain', x, idx);
  const st = stMap.get(String(x.name || '').trim());
  const pool = buildConceptStockPool('chain', x, data);
  const bCls = esc(st ? st.cls : 'cool');
  return cardShell({
    cls: 'is-' + bCls, key, idx, name: x.name, title: x.name,
    badgeCls: bCls, badgeTxt: st ? st.txt : '链位映射',
    heatLbl: '标的覆盖', fillCls: 'is-' + bCls, pct: pool.length ? Math.min(94, 24 + pool.length * 7) : 20,
    extraPills: `<span class="cp-cnt-pill">${pool.length} 可点标的</span>`,
    summaryHtml: esc(`上游：${x.up || '—'} · 中游：${x.mid || '—'}`),
    footLeft: `<div class="cp-mcard-chips">${pool.slice(0, 3).map((s) => chipHtml(s.name, s.code, 'stock', '点击看 K 线')).join('')}</div>`,
    footRight: '3 段链路 ›',
    selected: key === selectedKey,
  });
}

function archivedCard(x, idx, data, selectedKey) {
  const key = conceptKeyOf('archived', x, idx);
  const pool = buildConceptStockPool('archived', x, data);
  return cardShell({
    cls: 'is-cool', key, idx, slug: x.slug, name: x.name, title: x.name,
    badgeCls: 'cool', badgeTxt: '已归档',
    heatLbl: '归档跟踪', fillCls: 'is-cool', pct: 24,
    extraPills: `<span class="cp-cnt-pill">${pool.length} 成分股</span>${findMatchingChain(x, data) ? '<span class="cp-cnt-pill">产业链</span>' : ''}${x.mainline ? mainlineBadgeHtml(x.mainline) : ''}${x.event ? eventBadgeHtml(x.event) : ''}`,
    summaryHtml: esc(x.note || '暂无归档说明'),
    footLeft: `<span>${x.slug ? '含历史概况文档' : '仅总表记录'}</span>`,
    footRight: '查看 ›',
    selected: key === selectedKey,
  });
}

export function masterListHtml(S, filtered, selectedKey) {
  const list = Array.isArray(filtered) ? filtered : [];
  const d = S.data || {};
  if (!list.length) {
    return '<div class="cp-state-box pv-card card"><div class="cp-empty">当前筛选条件下暂无匹配的概念条目。</div><button type="button" class="cp-btn is-primary" data-cpact="clear-filter">清空筛选条件</button></div>';
  }
  if (S.view === 'active') return list.map((a, i) => activeCard(a, i, d, selectedKey)).join('');
  if (S.view === 'watch') return list.map((w, i) => watchCard(w, i, selectedKey)).join('');
  if (S.view === 'chain') { const st = chainStatusMap(d); return list.map((x, i) => chainCard(x, i, d, st, selectedKey)).join(''); }
  return list.map((x, i) => archivedCard(x, i, d, selectedKey)).join('');
}
