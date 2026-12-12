// 概念追踪 · 顶部视图胶囊、阶段光谱筛选条与左侧概念热度卡列表（import 期零 DOM 副作用）

import {
  CHAIN_FILTERS,
  HEAT_FILTERS,
  VIEWS,
  WATCH_FILTERS,
  buildConceptStockPool,
  chainStatusMap,
  conceptKeyOf,
  countConceptTargets,
  esc,
  findMatchingChain,
  heatInfo,
  splitWatchTitle,
  watchBiasInfo,
} from './helpers.js';

export function chipHtml(name, code, kind, tipSuffix) {
  const nm = name == null ? '' : String(name);
  const cat = kind === 'label' ? ' cp-chip-cat' : '';
  if (!code) return '<span class="cp-chip cp-chip-off' + cat + '">' + esc(nm) + '</span>';
  const tip = esc(code) + (tipSuffix ? ' · ' + esc(tipSuffix) : ' · 点击看 K 线');
  return '<span class="cp-chip cp-chip-link" data-open-kline="' + esc(code) + '"'
    + ' data-open-name="' + esc(nm) + '" title="' + tip + '">' + esc(nm) + '</span>';
}

export function chainChipsHtml(items, tipSuffix) {
  let html = '';
  let grp = [];
  const flush = () => {
    if (!grp.length) return;
    html += '<span class="cp-chip-grp">' + grp.join('') + '</span>';
    grp = [];
  };
  for (let i = 0; i < items.length; i++) {
    const o = items[i];
    const chip = chipHtml(o.name, o.code, o.kind, tipSuffix);
    if (o.in_group) {
      grp.push(chip);
      continue;
    }
    flush();
    html += chip;
  }
  flush();
  return html;
}

export function sectorChipHtml(sec) {
  if (!sec || !sec.name) return '';
  if (!sec.code) return '<span class="cp-chip cp-chip-off">▤ ' + esc(sec.name) + '</span>';
  const srcNote = sec.src ? ('（' + sec.src + '）· ') : '';
  return '<span class="cp-chip cp-chip-link cp-chip-sec" data-open-amv="' + esc(sec.code) + '"'
    + ' data-open-name="' + esc(sec.name) + '" title="' + esc(sec.code) + ' ' + srcNote + '点击查看板块详情">▤ '
    + esc(sec.name) + '</span>';
}

export function mainlineBadgeHtml(ml) {
  if (!ml || !ml.code) return '';
  const g = String(ml.grade || '').toUpperCase();
  const gCls = (g === 'S' || g === 'A' || g === 'B' || g === 'C' || g === 'D') ? (' is-' + g.toLowerCase()) : '';
  const sc = (ml.score != null && isFinite(Number(ml.score))) ? Number(ml.score).toFixed(1) : '—';
  const st = ml.amv_state ? (' · ' + ml.amv_state) : '';
  const tip = '0AMV主线雷达(' + (ml.asof || '—') + ')：' + (ml.name || ml.code) + ' '
    + (g || '—') + '级 ' + sc + '分' + (ml.lifecycle ? ' · ' + ml.lifecycle : '')
    + (ml.crowd_warn ? ' · 高位拥挤预警' : '') + '（点击打开板块详情）';
  return '<span class="cp-ml-pill' + gCls + '" data-open-amv="' + esc(ml.code) + '"'
    + ' data-open-name="' + esc(ml.name || ml.code) + '" title="' + esc(tip) + '">'
    + esc((g || '—') + ' ' + sc + st) + '</span>';
}

export function eventBadgeHtml(ev) {
  if (!ev || !ev.id) return '';
  const st = ev.status ? (' · ' + ev.status) : '';
  const tip = '事件时间轴：' + (ev.name || ev.id) + '（最近 ' + (ev.last || '—')
    + ' · ' + (ev.node_count || 0) + '节点）· 点击查看时间轴';
  return '<button type="button" class="cp-ev-link" data-open-event="' + esc(ev.id)
    + '" title="' + esc(tip) + '">时间轴' + esc(st) + '</button>';
}

export function segHtml(n, color, label) {
  if (!(n > 0)) return '';
  return '<div class="cp-seg" style="flex:' + n + ';background:var(--' + color + '-solid);color:var(--'
    + color + '-on)" title="' + esc(label) + ' ' + n + '">' + n + '</div>';
}

export function tabsHtml(S) {
  const c = (S.data && S.data.counts) || {};
  return VIEWS.map(([key, label]) => {
    const on = S.view === key;
    return '<button type="button" class="cp-pill' + (on ? ' active' : '') + '"'
      + ' data-cptab="' + key + '" role="tab" aria-selected="' + (on ? 'true' : 'false') + '">'
      + '<span>' + esc(label) + '</span><b>' + (c[key] || 0) + '</b></button>';
  }).join('');
}

export function toolbarHtml(S, filtered) {
  const d = S.data || {};
  const view = S.view;
  const totalList = Array.isArray(d[view]) ? d[view] : [];
  let chipsHtml = '';
  let specHtml = '';

  if (view === 'active') {
    const c = d.counts || {};
    const cntMap = {
      all: totalList.length,
      hot: c.hot || totalList.filter((x) => x.heat === 'hot').length,
      warm: c.warm || totalList.filter((x) => x.heat === 'warm').length,
      cool: c.cool || totalList.filter((x) => x.heat === 'cool').length,
    };
    chipsHtml = HEAT_FILTERS.map(([k, lbl]) => {
      const on = S.filter === k;
      const cls = k === 'all' ? '' : (' is-' + k);
      return '<button type="button" class="cp-fchip' + cls + (on ? ' active' : '')
        + '" data-cpfilter="' + k + '" aria-pressed="' + (on ? 'true' : 'false') + '">'
        + '<span>' + esc(lbl) + '</span><b>' + (cntMap[k] || 0) + '</b></button>';
    }).join('');
    specHtml = '<div class="cp-spec-mini" title="阶段光谱：红=主升/催化 · 黄=分歧/兑现 · 蓝=降温/蓄势">'
      + '<span class="cp-cnt-stat">阶段光谱</span>'
      + '<div class="cp-spec-track">'
      + segHtml(cntMap.hot, 'up', '主升/催化中')
      + segHtml(cntMap.warm, 'warn', '分歧/兑现')
      + segHtml(cntMap.cool, 'accent', '降温/蓄势')
      + '</div></div>';
  } else if (view === 'watch') {
    const cntMap = {
      all: totalList.length,
      bull: totalList.filter((w) => w.kind === 'bull').length,
      bear: totalList.filter((w) => w.kind === 'bear').length,
      na: totalList.filter((w) => w.kind !== 'bull' && w.kind !== 'bear').length,
    };
    chipsHtml = WATCH_FILTERS.map(([k, lbl]) => {
      const on = S.filter === k;
      const cls = k === 'all' ? '' : (' is-' + k);
      return '<button type="button" class="cp-fchip' + cls + (on ? ' active' : '')
        + '" data-cpfilter="' + k + '" aria-pressed="' + (on ? 'true' : 'false') + '">'
        + '<span>' + esc(lbl) + '</span><b>' + (cntMap[k] || 0) + '</b></button>';
    }).join('');
    specHtml = '<div class="cp-spec-mini" title="观察方向多空分布（AMV 口径）">'
      + '<span class="cp-cnt-stat">多空分布</span>'
      + '<div class="cp-spec-track">'
      + segHtml(cntMap.bull, 'up', '偏多')
      + segHtml(cntMap.na, 'accent', '待定')
      + segHtml(cntMap.bear, 'down', '偏空')
      + '</div></div>';
  } else if (view === 'chain') {
    const st = chainStatusMap(d);
    const cntMap = {
      all: totalList.length,
      linked: totalList.filter((x) => st.has(String(x.name || '').trim())).length,
      stocked: totalList.filter((x) => buildConceptStockPool('chain', x, d).length > 0).length,
    };
    chipsHtml = CHAIN_FILTERS.map(([k, lbl]) => {
      const on = S.filter === k;
      return '<button type="button" class="cp-fchip' + (on ? ' active' : '')
        + '" data-cpfilter="' + k + '" aria-pressed="' + (on ? 'true' : 'false') + '">'
        + '<span>' + esc(lbl) + '</span><b>' + (cntMap[k] || 0) + '</b></button>';
    }).join('');
  } else {
    chipsHtml = '<span class="cp-cnt-stat">历史已归档概念 · 保留复检与产业链笔记</span>';
  }

  const shown = Array.isArray(filtered) ? filtered.length : 0;
  return '<div class="cp-toolbar-l">' + chipsHtml + '</div>'
    + '<div class="cp-toolbar-r">' + specHtml
    + '<span class="cp-cnt-stat">显示 <b>' + shown + '</b> / ' + totalList.length + ' 项</span></div>';
}

function activeMasterCardHtml(a, idx, data, selectedKey) {
  const key = conceptKeyOf('active', a, idx);
  const selected = key === selectedKey;
  const hi = heatInfo(a);
  const cnt = countConceptTargets('active', a, data);
  const det = (Array.isArray(a.targets_detail) && a.targets_detail.length)
    ? a.targets_detail
    : (a.targets || []).map((t) => ({ name: t, code: '' }));
  const previewChips = det.slice(0, 3).map((t) => chipHtml(t && t.name, (t || {}).code, null, '点击看 K 线')).join('');
  const extraCnt = Math.max(0, det.length - 3);
  const firstSec = (Array.isArray(a.sectors_list) && a.sectors_list[0]) ? a.sectors_list[0] : null;
  const summaryParts = [];
  if (a.logic) summaryParts.push('<b>' + esc(a.logic) + '</b>');
  if (a.duration) summaryParts.push(esc(a.duration));
  const summaryTop = summaryParts.join(' · ');
  const summaryTxt = a.next_node
    ? (summaryTop ? (summaryTop + ' — ' + esc(a.next_node)) : esc(a.next_node))
    : (summaryTop || '暂无最新跟踪摘要');

  return '<article class="cp-mcard pv-card card ' + hi.cls + (selected ? ' is-selected' : '') + '"'
    + ' data-cpselect="' + esc(key) + '" data-cpidx="' + idx + '"'
    + (a.slug ? (' data-slug="' + esc(a.slug) + '"') : '')
    + ' data-name="' + esc(a.name) + '" tabindex="0" role="option" aria-selected="' + (selected ? 'true' : 'false') + '">'
    + '<div class="cp-mcard-top">'
    + '<div class="cp-mcard-titlebox"><div class="cp-mcard-name">' + esc(a.name) + '</div></div>'
    + '<span class="cp-badge ' + hi.cls + '">' + esc(a.stage_short || a.stage || '—') + '</span>'
    + '</div>'
    + '<div class="cp-heat-row">'
    + '<span class="cp-heat-lbl">' + esc(hi.label) + '</span>'
    + '<div class="cp-heat-track" title="阶段热度指示：' + esc(hi.label) + '"><div class="cp-heat-fill '
    + hi.cls + '" style="width:' + hi.pct + '%"></div></div>'
    + '<span class="cp-cnt-pill" title="共关联 ' + cnt.playable + ' 只可看盘成分股">'
    + cnt.total + ' 成分股</span>'
    + (a.mainline ? mainlineBadgeHtml(a.mainline) : (firstSec ? '<span class="cp-cnt-pill">▤ ' + esc(firstSec.name) + '</span>' : ''))
    + (a.event ? eventBadgeHtml(a.event) : '')
    + '</div>'
    + '<div class="cp-mcard-summary">' + summaryTxt + '</div>'
    + '<div class="cp-mcard-foot">'
    + '<div class="cp-mcard-chips">' + (previewChips || '<span class="cp-empty-chip">暂无核心标的</span>')
    + (extraCnt > 0 ? ('<span class="cp-cnt-pill">+' + extraCnt + '</span>') : '')
    + '</div>'
    + '<span>更新 ' + esc(a.updated || '—') + (a.slug ? ' · 笔记 ›' : '') + '</span>'
    + '</div></article>';
}

function watchMasterCardHtml(w, idx, data, selectedKey) {
  const key = conceptKeyOf('watch', w, idx);
  const selected = key === selectedKey;
  const bi = watchBiasInfo(w);
  const { title, note } = splitWatchTitle(w.name);
  const secs = (Array.isArray(w.sectors_list) && w.sectors_list.length)
    ? w.sectors_list : [{ name: w.sectors || '—', code: '' }];
  const secChips = secs.slice(0, 2).map(sectorChipHtml).join('');
  const extraSec = Math.max(0, secs.length - 2);
  const dts = Array.isArray(w.deltas) ? w.deltas : [];
  const deltaBadge = dts.length
    ? ('<span class="cp-delta ' + (dts[0] >= 0 ? 'cp-bull' : 'cp-bear') + '">'
      + (dts[0] >= 0 ? '+' : '') + dts[0].toFixed(2) + '</span>')
    : '';

  return '<article class="cp-mcard pv-card card ' + bi.cls + (selected ? ' is-selected' : '') + '"'
    + ' data-cpselect="' + esc(key) + '" data-cpidx="' + idx + '" data-name="' + esc(title) + '"'
    + ' tabindex="0" role="option" aria-selected="' + (selected ? 'true' : 'false') + '">'
    + '<div class="cp-mcard-top">'
    + '<div class="cp-mcard-titlebox"><div class="cp-mcard-name">' + esc(title) + '</div>'
    + (note ? ('<div class="cp-mcard-sub" title="' + esc(note) + '">' + esc(note) + '</div>') : '')
    + '</div>'
    + '<span class="cp-badge ' + bi.cls + '">' + esc(bi.label) + '</span>'
    + '</div>'
    + '<div class="cp-heat-row">'
    + '<span class="cp-heat-lbl">AMV 倾向</span>'
    + '<div class="cp-heat-track"><div class="cp-heat-fill ' + bi.cls + '" style="width:' + bi.pct + '%"></div></div>'
    + '<span class="cp-cnt-pill">' + secs.length + ' 板块</span>'
    + deltaBadge
    + '</div>'
    + '<div class="cp-mcard-summary"><b>待验证</b> · ' + esc(w.question || w.amv || '—') + '</div>'
    + '<div class="cp-mcard-foot"><div class="cp-mcard-chips">' + secChips
    + (extraSec > 0 ? '<span class="cp-cnt-pill">+' + extraSec + '</span>' : '')
    + '</div><span>详情 ›</span></div></article>';
}

function chainMasterCardHtml(x, idx, data, stMap, selectedKey) {
  const key = conceptKeyOf('chain', x, idx);
  const selected = key === selectedKey;
  const st = stMap.get(String(x.name || '').trim());
  const pool = buildConceptStockPool('chain', x, data);
  const badgeCls = st ? st.cls : 'cool';
  const fillPct = pool.length ? Math.min(94, 24 + pool.length * 7) : 20;
  const preview = ['上游：' + (x.up || '—'), '中游：' + (x.mid || '—')].join(' · ');

  return '<article class="cp-mcard pv-card card is-' + esc(badgeCls) + (selected ? ' is-selected' : '') + '"'
    + ' data-cpselect="' + esc(key) + '" data-cpidx="' + idx + '" data-name="' + esc(x.name) + '"'
    + ' tabindex="0" role="option" aria-selected="' + (selected ? 'true' : 'false') + '">'
    + '<div class="cp-mcard-top">'
    + '<div class="cp-mcard-titlebox"><div class="cp-mcard-name">' + esc(x.name) + '</div></div>'
    + '<span class="cp-badge ' + esc(badgeCls) + '">' + esc(st ? st.txt : '链位映射') + '</span>'
    + '</div>'
    + '<div class="cp-heat-row">'
    + '<span class="cp-heat-lbl">标的覆盖</span>'
    + '<div class="cp-heat-track"><div class="cp-heat-fill is-' + esc(badgeCls) + '" style="width:' + fillPct + '%"></div></div>'
    + '<span class="cp-cnt-pill">' + pool.length + ' 可点标的</span>'
    + '</div>'
    + '<div class="cp-mcard-summary">' + esc(preview) + '</div>'
    + '<div class="cp-mcard-foot"><div class="cp-mcard-chips">'
    + pool.slice(0, 3).map((s) => chipHtml(s.name, s.code, 'stock', '点击看 K 线')).join('')
    + '</div><span>3 段链路 ›</span></div></article>';
}

function archivedMasterCardHtml(x, idx, data, selectedKey) {
  const key = conceptKeyOf('archived', x, idx);
  const selected = key === selectedKey;
  const pool = buildConceptStockPool('archived', x, data);
  const hasChain = !!findMatchingChain(x, data);

  return '<article class="cp-mcard pv-card card is-cool' + (selected ? ' is-selected' : '') + '"'
    + ' data-cpselect="' + esc(key) + '" data-cpidx="' + idx + '"'
    + (x.slug ? (' data-slug="' + esc(x.slug) + '"') : '')
    + ' data-name="' + esc(x.name) + '" tabindex="0" role="option" aria-selected="' + (selected ? 'true' : 'false') + '">'
    + '<div class="cp-mcard-top">'
    + '<div class="cp-mcard-titlebox"><div class="cp-mcard-name">' + esc(x.name) + '</div></div>'
    + '<span class="cp-badge cool">已归档</span>'
    + '</div>'
    + '<div class="cp-heat-row">'
    + '<span class="cp-heat-lbl">归档跟踪</span>'
    + '<div class="cp-heat-track"><div class="cp-heat-fill is-cool" style="width:24%"></div></div>'
    + '<span class="cp-cnt-pill">' + pool.length + ' 成分股</span>'
    + (hasChain ? '<span class="cp-cnt-pill">产业链</span>' : '')
    + (x.mainline ? mainlineBadgeHtml(x.mainline) : '')
    + (x.event ? eventBadgeHtml(x.event) : '')
    + '</div>'
    + '<div class="cp-mcard-summary">' + esc(x.note || '暂无归档说明') + '</div>'
    + '<div class="cp-mcard-foot"><span>' + (x.slug ? '含历史概况文档' : '仅总表记录') + '</span>'
    + '<span>查看 ›</span></div></article>';
}

export function masterListHtml(S, filtered, selectedKey) {
  const list = Array.isArray(filtered) ? filtered : [];
  const d = S.data || {};
  if (!list.length) {
    return '<div class="cp-state-box pv-card card">'
      + '<div class="cp-empty">当前筛选条件下暂无匹配的概念条目。</div>'
      + '<button type="button" class="cp-btn is-primary" data-cpact="clear-filter">清空筛选条件</button>'
      + '</div>';
  }
  if (S.view === 'active') {
    return list.map((a, i) => activeMasterCardHtml(a, i, d, selectedKey)).join('');
  }
  if (S.view === 'watch') {
    return list.map((w, i) => watchMasterCardHtml(w, i, d, selectedKey)).join('');
  }
  if (S.view === 'chain') {
    const st = chainStatusMap(d);
    return list.map((x, i) => chainMasterCardHtml(x, i, d, st, selectedKey)).join('');
  }
  return list.map((x, i) => archivedMasterCardHtml(x, i, d, selectedKey)).join('');
}
