// 预警卡片 · 计数统计、过滤排序、系统置顶通栏与个股错落卡片渲染（import 期零 DOM 副作用）。

import { btn, div, el, finiteNum, fmtNum, normalizeStockCode } from './utils.js';
import { diffDaysYmd, parseYmd, renderExpiryBar, todayYmd } from './expiry.js';
import { isPlanMonitoring, isPlanMuted, isPlanTriggered, renderPriceRulerEl } from './ruler.js';

export const STOCK_FOLD_LIMIT = 2;
export const SYS_FOLD_LIMIT = 6;
export const STALE_ALERT_DAYS = 30;
export const CARD_SORT_MODES = [
  ['urgency', '紧急度', '按紧急度排序（已触发 / 逼近防线优先）'],
  ['created_asc', '最早优先', '按设定时间：最早优先（方便排查并清理陈年预警）'],
  ['created_desc', '最新优先', '按设定时间：最新优先'],
];

export const isSystemGroup = (g) => Boolean(g && (g.key === '__system__' || g.is_system || g.exit === 'L1'));
export const foldLimitOf = (g) => (isSystemGroup(g) ? SYS_FOLD_LIMIT : STOCK_FOLD_LIMIT);
export const hasTriggeredGroup = (g) => Boolean(g && Array.isArray(g.plans) && g.plans.some(isPlanTriggered));
export const hasHotGroup = (g) => Boolean(g && Array.isArray(g.plans) && g.plans.some((p) => !isPlanMuted(p) && Boolean(p.hot)));
export const hasMonitoringGroup = (g) => Boolean(g && Array.isArray(g.plans) && g.plans.some(isPlanMonitoring));

export function parseCreatedStampMs(str) {
  const s = String(str || '').trim();
  const ymd = parseYmd(s);
  if (!ymd) return null;
  const tm = /(\d{2}):(\d{2})(?::(\d{2}))?/.exec(s.slice(10));
  const extraMs = tm ? ((Number(tm[1]) * 3600 + Number(tm[2]) * 60 + Number(tm[3] || 0)) * 1000) : 0;
  return ymd.ms + extraMs;
}

export function tradeDateToYmd(tradeDate) {
  const s = String(tradeDate || '').trim();
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
  return (parseYmd(s) || {}).ymd || '';
}

export function computePlanAgeInfo(plan, refToday) {
  const p = plan || {}, explicitRef = (parseYmd(refToday) || {}).ymd || '';
  const today = explicitRef || todayYmd();
  const cParsed = parseYmd(p.created_at), uParsed = parseYmd(p.updated_at);
  if (cParsed) {
    const rawEl = finiteNum(p.days_elapsed);
    const days = (!explicitRef && rawEl !== null && rawEl >= 0)
      ? Math.floor(rawEl)
      : Math.max(0, diffDaysYmd(today, cParsed.ymd) ?? 0);
    const cRaw = String(p.created_at || cParsed.ymd).trim();
    const uRaw = uParsed ? String(p.updated_at || uParsed.ymd).trim() : '';
    const upTail = (uRaw && uRaw !== cRaw) ? ` · 更新于 ${uRaw}` : '';
    return {
      known: true, createdMs: parseCreatedStampMs(p.created_at), createdYmd: cParsed.ymd,
      days, label: `已设 ${days} 天`, stale: days >= STALE_ALERT_DAYS,
      tooltip: `设定于 ${cRaw}${upTail}`,
    };
  }
  if (uParsed) {
    return {
      known: false, createdMs: null, createdYmd: '', days: null, label: '未知时间', stale: false,
      tooltip: `缺少设定时间 · 最近更新于 ${String(p.updated_at || uParsed.ymd).trim()}`,
    };
  }
  return {
    known: false, createdMs: null, createdYmd: '', days: null, label: '未知时间', stale: false,
    tooltip: '历史条目缺少设定与更新时间戳',
  };
}

export function computeGroupAgeInfo(group, refToday, sortMode = 'urgency') {
  const plans = Array.isArray(group && group.plans) ? group.plans : [];
  const infos = plans.map((p) => computePlanAgeInfo(p, refToday));
  const known = infos.filter((x) => x.known && x.createdMs !== null);
  if (!known.length) {
    return {
      known: false, days: null, oldestMs: null, newestMs: null,
      label: '未知时间', stale: false,
      tooltip: infos[0] ? infos[0].tooltip : '历史条目缺少设定时间',
    };
  }
  const byAsc = [...known].sort((a, b) => a.createdMs - b.createdMs);
  const oldest = byAsc[0], newest = byAsc[byAsc.length - 1];
  const pick = sortMode === 'created_desc' ? newest : oldest;
  const multiTip = byAsc.length > 1 && oldest.createdYmd !== newest.createdYmd
    ? `最早设定 ${oldest.createdYmd}（已设 ${oldest.days} 天） · 最新设定 ${newest.createdYmd}（已设 ${newest.days} 天）`
    : pick.tooltip;
  return {
    known: true, days: pick.days, oldestMs: oldest.createdMs, newestMs: newest.createdMs,
    label: pick.label, stale: oldest.days >= STALE_ALERT_DAYS, tooltip: multiTip,
  };
}

export function stateText(p) {
  if (!p) return '';
  const base = p.state_cn || p.state || '', dv = p.delivery || {};
  if (p.state === 'PUSHED' && dv.status === 'silent') return '命中·静默';
  if (p.state === 'PUSHED' && dv.status_cn) return `${base}·${dv.status_cn}`;
  return (p.broken && !isPlanTriggered({ ...p, broken: false })) ? `${base ? base + '·' : ''}已跌破` : base;
}

export function computeAlertCounts(data, dp) {
  const plans = Array.isArray(data && data.plans) ? data.plans : [];
  let triggered = 0, monitoring = 0, muted = 0;
  plans.forEach((p) => { if (isPlanTriggered(p)) triggered++; else if (isPlanMuted(p)) muted++; else if (isPlanMonitoring(p)) monitoring++; });
  const planObj = (dp && dp.plan) || {}, hitsObj = (dp && dp.hits) || {};
  return { total: plans.length, triggered, monitoring, muted, decisionPresent: Boolean(planObj.present), decisionCount: planObj.present ? Number(planObj.count || 0) : 0, decisionHits: Number(hitsObj.count || 0) };
}

function urgencyRankOfGroup(g) {
  if (hasTriggeredGroup(g)) return 0;
  if (!g.frozen && hasHotGroup(g)) return 1;
  return 2;
}

export function filterAndSortGroups(groups, opts = {}) {
  const filter = String(opts.filter || 'all'), q = String(opts.query || '').trim().toLowerCase();
  const sort = String(opts.sort || 'urgency'), refToday = opts.refToday || '';
  const filtered = (Array.isArray(groups) ? groups : []).filter((g) => {
    if (!g) return false;
    if (filter === 'triggered' && !hasTriggeredGroup(g)) return false;
    if (filter === 'monitoring' && !hasMonitoringGroup(g)) return false;
    if (filter === 'muted' && !(g.frozen || (g.plans || []).some(isPlanMuted))) return false;
    if (!q) return true;
    return [g.name, g.code, g.key, ...(g.plans || []).flatMap((p) => [p.dp_id, p.theme, p.kind_cn, p.level_tag, p.badge, p.trigger_desc, p.note, p.origin_cn])].filter(Boolean).join(' ').toLowerCase().includes(q);
  });

  const decorated = filtered.map((g, idx) => {
    const age = computeGroupAgeInfo(g, refToday, sort);
    return { g, idx, urg: urgencyRankOfGroup(g), oldestMs: age.oldestMs, newestMs: age.newestMs };
  });

  if (sort === 'created_asc') {
    decorated.sort((a, b) => {
      const aKnown = a.oldestMs !== null, bKnown = b.oldestMs !== null;
      if (aKnown !== bKnown) return aKnown ? -1 : 1;
      if (aKnown && a.oldestMs !== b.oldestMs) return a.oldestMs - b.oldestMs;
      return a.idx - b.idx;
    });
  } else if (sort === 'created_desc') {
    decorated.sort((a, b) => {
      const aKnown = a.newestMs !== null, bKnown = b.newestMs !== null;
      if (aKnown !== bKnown) return aKnown ? -1 : 1;
      if (aKnown && a.newestMs !== b.newestMs) return b.newestMs - a.newestMs;
      return a.idx - b.idx;
    });
  } else {
    decorated.sort((a, b) => (a.urg - b.urg) || (a.idx - b.idx));
  }
  return decorated.map((x) => x.g);
}

export function partitionAlertGroups(groups) {
  const sysGroups = [], stockGroups = [];
  (Array.isArray(groups) ? groups : []).forEach((g) => {
    if (!g) return;
    if (isSystemGroup(g)) sysGroups.push(g);
    else stockGroups.push(g);
  });
  return { sysGroups, stockGroups };
}

export function resolveGridColumnCount(widthPx) {
  const w = Number(widthPx) || 0;
  if (w >= 1100) return 3;
  if (w >= 720) return 2;
  return 1;
}

export function distributeIntoColumns(items, colCount) {
  const n = Math.max(1, Math.min(4, Math.floor(Number(colCount) || 1)));
  const cols = Array.from({ length: n }, () => []);
  (Array.isArray(items) ? items : []).forEach((item, i) => { cols[i % n].push(item); });
  return cols;
}

export function buildAlertStockPool(groups) {
  const out = [], seen = Object.create(null);
  (groups || []).forEach((g) => {
    if (!g || !g.code || isSystemGroup(g)) return;
    const code = normalizeStockCode(g.code);
    if (code && !/\.TI$/i.test(code) && !seen[code]) { seen[code] = true; out.push({ code, name: g.name || code }); }
  });
  return out;
}

function orderPlansForCard(plans, sortMode) {
  const arr = Array.isArray(plans) ? plans.slice() : [];
  if (arr.length <= 1) return arr;
  if (sortMode === 'created_asc') {
    return arr.map((p, i) => ({ p, i, ms: parseCreatedStampMs(p && p.created_at) }))
      .sort((a, b) => ((a.ms !== null) !== (b.ms !== null) ? (a.ms !== null ? -1 : 1) : ((a.ms !== null && a.ms !== b.ms) ? a.ms - b.ms : a.i - b.i)))
      .map((x) => x.p);
  }
  if (sortMode === 'created_desc') {
    return arr.map((p, i) => ({ p, i, ms: parseCreatedStampMs(p && p.created_at) }))
      .sort((a, b) => ((a.ms !== null) !== (b.ms !== null) ? (a.ms !== null ? -1 : 1) : ((a.ms !== null && a.ms !== b.ms) ? b.ms - a.ms : a.i - b.i)))
      .map((x) => x.p);
  }
  return arr.map((p, i) => ({ p, i, r: isPlanTriggered(p) ? 0 : ((!isPlanMuted(p) && p && p.hot) ? 1 : (isPlanMuted(p) ? 3 : 2)) }))
    .sort((a, b) => (a.r - b.r) || (a.i - b.i))
    .map((x) => x.p);
}

function renderPlanRow(p, highlightDp, onUpdateExpiry, refToday) {
  const muted = isPlanMuted(p), triggered = isPlanTriggered(p), age = computePlanAgeInfo(p, refToday);
  const row = div('wc-row' + (muted ? ' is-muted' : '') + (triggered ? ' is-triggered' : '') + (highlightDp && highlightDp === p.dp_id ? ' is-focus' : ''), null, { data: { dp: p.dp_id || '' } });
  const main = div('wc-row-main'), head = div('wc-row-head');
  head.append(
    el('span', 'wc-row-badge', p.badge || p.kind_cn || '—'),
    el('span', 'wc-row-state' + (triggered ? ' is-triggered' : (muted ? ' is-muted' : '')), stateText(p)),
    el('span', 'org o-' + (p.origin || 'auto'), p.origin_cn || '', { title: `来源：${p.origin_cn || ''}（${p.notify ? '命中会推送' : '仅落盘，不推 QQ / 不出声'}）` }),
  );
  if (p.window) head.append(el('span', 'wc-row-win', p.window));
  head.append(el('span', 'wc-row-age' + (age.stale ? ' is-stale' : (!age.known ? ' is-unknown' : '')), age.label, { title: age.tooltip }));
  main.append(head);
  const condText = String(p.condition_text || '').trim(), safeCond = condText && !/[a-z]+_[a-z]+/i.test(condText) ? condText : '';
  if (p.trigger_desc) {
    main.append(div('wc-row-trig', p.trigger_desc, safeCond ? { title: safeCond } : null));
    if (safeCond && (safeCond.includes(' 且 ') || safeCond.includes(' 或 '))) main.append(div('wc-row-cond', safeCond));
  } else if (safeCond) main.append(div('wc-row-cond', safeCond));
  if (p.note) main.append(div('wc-row-note', '备注：' + p.note));
  if (p.broken) main.append(div('wc-foot-note is-danger', '已跌破（关注池判破 ' + (p.broken_since || '') + '）'));
  if (p.close_review && p.close_review.result) {
    const cr = p.close_review;
    main.append(div('wc-foot-note', cr.result === '回踩不破' ? `收盘确认：低 ${fmtNum(cr.low)} 碰过，收 ${fmtNum(cr.close)} 守住`
      : (cr.result === '跌破' ? `收盘确认：低 ${fmtNum(cr.low)} 碰过，收 ${fmtNum(cr.close)} 跌破了` : `收盘确认：${cr.result}`)));
  }
  main.append(renderExpiryBar(p, { onCommit: onUpdateExpiry, today: refToday || undefined }));
  const ops = div('ops');
  ops.append(btn('编辑', 'al-btn-xs', 'edit', { dp: p.dp_id }), btn(p.enabled ? '静默' : '恢复', 'al-btn-xs', 'toggle', { dp: p.dp_id, en: p.enabled ? '1' : '0' }), btn('删除', 'al-btn-xs danger', 'remove', { dp: p.dp_id }));
  row.append(main, ops);
  return row;
}

export function renderAlertCard(g, { st, stockPool, refToday, onOpenMenu, onStartPress, onFocusDp, onToggleExpand, onUpdateExpiry }) {
  const frozen = Boolean(g.frozen), triggered = hasTriggeredGroup(g), hot = !triggered && !frozen && hasHotGroup(g), isSys = isSystemGroup(g);
  const sortMode = (st && st.sort) || 'urgency';
  const cardAge = computeGroupAgeInfo(g, refToday, sortMode);
  const flash = Boolean(st && st.flashKey && st.flashKey === g.key);
  const cardEl = div([
    'wc', 'card', 'pv-card',
    isSys ? 'sys is-sys-banner' : (g.lit && !triggered ? 'armed' : ''),
    frozen ? 'frozen is-frozen' : '', triggered ? 'is-triggered' : '', hot ? 'is-hot' : '', flash ? 'is-locate-flash' : '',
  ].filter(Boolean).join(' '), null, { data: { key: g.key } });
  if (typeof onOpenMenu === 'function') cardEl.addEventListener('contextmenu', (ev) => { ev.preventDefault(); onOpenMenu(ev.clientX, ev.clientY, g); });
  if (typeof onStartPress === 'function') cardEl.addEventListener('pointerdown', (ev) => onStartPress(ev, g.key, cardEl));

  const hd = div('wc-hd'), titleWrap = div('wc-title-wrap'), nameEl = el('span', 'wc-name', g.name || g.code || '—');
  const bindKline = (node, title) => { Object.assign(node.dataset, { openKline: g.code, openName: g.name || '' }); if (stockPool && stockPool.length >= 2) node._klineList = stockPool; node.title = title; };
  if (g.code) bindKline(nameEl, '点击打开 K 线图（右键更多操作）');
  titleWrap.append(nameEl);
  if (g.code) titleWrap.append(el('span', 'wc-code', g.code));
  const tagSpec = triggered ? ['is-triggered', '已触发'] : frozen ? ['is-muted', '已静默'] : hot ? ['is-hot', '逼近防线'] : isSys ? ['is-sys', '系统级置顶 · L1'] : (g.lit > 0 ? ['is-armed', '监控中'] : null);
  if (tagSpec) titleWrap.append(el('span', 'wc-tag ' + tagSpec[0], tagSpec[1]));

  const ops = div('wc-card-ops');
  ops.append(
    el('span', 'wc-age' + (cardAge.stale ? ' is-stale' : (!cardAge.known ? ' is-unknown' : '')), cardAge.label, { title: cardAge.tooltip }),
    el('span', 'wc-count', `${g.total} 道 · ${g.lit} 监控`),
  );
  if (isSys) {
    const sysAdd = btn('+系统防线', 'al-qbtn', 'sys-add', {}); sysAdd.title = '新增大盘 / 全A 系统级 L1 预警';
    ops.append(sysAdd);
  } else if (g.code) {
    const kBtn = el('button', 'al-qbtn', 'K线', { type: 'button' }); bindKline(kBtn, '打开 K 线图（并携带当前预警股池）');
    const addBtn = btn('+条件', 'al-qbtn', 'card-add', { code: g.code, name: g.name || '' }); addBtn.title = '为该标的快速新增预警';
    ops.append(kBtn, addBtn);
  }
  const frBtn = btn(frozen ? '恢复' : '静默', 'al-qbtn wc-freeze', 'freeze', { key: g.key, code: g.code || '', exit: g.exit || '', en: frozen ? '1' : '0' });
  frBtn.title = frozen ? '恢复该卡片全部预警' : '静默（暂停）该卡片全部预警';
  ops.append(frBtn); hd.append(titleWrap, ops);

  const allPlans = orderPlansForCard(g.plans || [], sortMode);
  const badges = div('wc-badges');
  allPlans.forEach((p) => {
    const near = typeof p.prox === 'number';
    const b = el('button', ['bdg', p.lit ? 'lit' : 'dead', near ? 'near' : '', p.hot ? 'hot' : '', p.broken ? 'broken' : '', isPlanTriggered(p) ? 'trig' : '', p.origin === 'auto' ? 'au' : ''].filter(Boolean).join(' '), null, {
      type: 'button', data: { act: 'badge', dp: p.dp_id },
      title: [p.trigger_desc || p.theme || '', stateText(p), typeof p.dist_pct === 'number' ? '离防线 ' + p.dist_pct.toFixed(1) + '%' : '', p.window || '', (p.origin_cn || '') + (p.notify ? '（会推送）' : '（不推送）')].filter(Boolean).join('｜'),
    });
    if (near && b.style && b.style.setProperty) b.style.setProperty('--prox', String(p.prox));
    b.append(el('span', 'dot'), document.createTextNode(p.badge || p.kind_cn || '')); badges.append(b);
  });

  if (isSys) {
    cardEl.append(hd, badges);
  } else {
    const rulerEl = renderPriceRulerEl(g, (dpId) => { if (typeof onFocusDp === 'function') onFocusDp(g.key, dpId); });
    cardEl.append(hd, rulerEl, badges);
  }

  const limit = foldLimitOf(g);
  const expanded = Boolean(st && st.open && st.open[g.key]);
  const visiblePlans = expanded ? allPlans : allPlans.slice(0, limit);
  if (visiblePlans.length) {
    const rows = div('wc-rows' + (isSys ? ' is-sys-rows' : '')), highlightDp = (st && st.focusDp && st.focusDp[g.key]) || '';
    visiblePlans.forEach((p) => rows.append(renderPlanRow(p, highlightDp, onUpdateExpiry, refToday)));
    if (allPlans.length > limit) {
      const hiddenCnt = allPlans.length - limit;
      const more = el('button', 'wc-more-btn', expanded ? '收起多余明细 ▴' : `展开全部 ${allPlans.length} 条防线（+${hiddenCnt}）▾`, {
        type: 'button', 'aria-expanded': String(expanded), data: { foldKey: g.key },
      });
      more.addEventListener('click', (ev) => { ev.stopPropagation(); if (typeof onToggleExpand === 'function') onToggleExpand(g.key); });
      rows.append(more);
    }
    cardEl.append(rows);
  }

  const foot = div('wc-foot');
  foot.append(el('span', '', `监控 ${g.lit} / ${g.total}`));
  if (typeof g.push === 'number' && g.push < g.total) foot.append(el('span', '', '推送 ' + g.push));
  const hitTs = allPlans.filter((p) => p.last_hit && p.last_hit.ts).map((p) => String(p.last_hit.ts)).sort();
  if (hitTs.length) foot.append(el('span', 'wc-foot-hit', '最近触发 ' + hitTs[hitTs.length - 1].slice(5, 16)));
  if (isSys) foot.append(el('span', '', '系统级通栏 · 唤醒夏天 + QQ 直推'));
  cardEl.append(foot);
  return cardEl;
}
