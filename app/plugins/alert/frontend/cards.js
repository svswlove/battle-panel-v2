// 预警卡片 · 计数统计、过滤排序与个股防线卡片渲染（import 期零 DOM 副作用）。

import { btn, div, el, fmtNum, normalizeStockCode } from './utils.js';
import { renderExpiryBar } from './expiry.js';
import { isPlanMonitoring, isPlanMuted, isPlanTriggered, renderPriceRulerEl } from './ruler.js';

export const hasTriggeredGroup = (g) => Boolean(g && Array.isArray(g.plans) && g.plans.some(isPlanTriggered));
export const hasHotGroup = (g) => Boolean(g && Array.isArray(g.plans) && g.plans.some((p) => !isPlanMuted(p) && Boolean(p.hot)));
export const hasMonitoringGroup = (g) => Boolean(g && Array.isArray(g.plans) && g.plans.some(isPlanMonitoring));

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
  return {
    total: plans.length, triggered, monitoring, muted,
    decisionPresent: Boolean(planObj.present),
    decisionCount: planObj.present ? Number(planObj.count || 0) : 0,
    decisionHits: Number(hitsObj.count || 0),
  };
}

export function filterAndSortGroups(groups, opts = {}) {
  const filter = String(opts.filter || 'all'), q = String(opts.query || '').trim().toLowerCase();
  const filtered = (Array.isArray(groups) ? groups : []).filter((g) => {
    if (!g) return false;
    if (filter === 'triggered' && !hasTriggeredGroup(g)) return false;
    if (filter === 'monitoring' && !hasMonitoringGroup(g)) return false;
    if (filter === 'muted' && !(g.frozen || (g.plans || []).some(isPlanMuted))) return false;
    if (!q) return true;
    return [g.name, g.code, g.key, ...(g.plans || []).flatMap((p) => [
      p.dp_id, p.theme, p.kind_cn, p.level_tag, p.badge, p.trigger_desc, p.note, p.origin_cn,
    ])].filter(Boolean).join(' ').toLowerCase().includes(q);
  });
  return filtered.map((g, idx) => ({ g, idx, trig: hasTriggeredGroup(g) ? 0 : 1 }))
    .sort((a, b) => (a.trig - b.trig) || (a.idx - b.idx)).map((x) => x.g);
}

export function buildAlertStockPool(groups) {
  const out = [], seen = Object.create(null);
  (groups || []).forEach((g) => {
    if (!g || !g.code || g.exit === 'L1') return;
    const code = normalizeStockCode(g.code);
    if (code && !/\.TI$/i.test(code) && !seen[code]) { seen[code] = true; out.push({ code, name: g.name || code }); }
  });
  return out;
}

function renderPlanRow(p, highlightDp, onUpdateExpiry) {
  const muted = isPlanMuted(p), triggered = isPlanTriggered(p);
  const row = div('wc-row' + (muted ? ' is-muted' : '') + (triggered ? ' is-triggered' : '') + (highlightDp && highlightDp === p.dp_id ? ' is-focus' : ''),
    null, { data: { dp: p.dp_id || '' } });
  const main = div('wc-row-main'), head = div('wc-row-head');
  head.append(
    el('span', 'wc-row-badge', p.badge || p.kind_cn || '—'),
    el('span', 'wc-row-state' + (triggered ? ' is-triggered' : (muted ? ' is-muted' : '')), stateText(p)),
    el('span', 'org o-' + (p.origin || 'auto'), p.origin_cn || '', {
      title: `来源：${p.origin_cn || ''}（${p.notify ? '命中会推送' : '仅落盘，不推 QQ / 不出声'}）`,
    }),
  );
  if (p.window) head.append(el('span', 'wc-row-win', p.window));
  main.append(head);

  const condText = String(p.condition_text || '').trim();
  const safeCond = condText && !/[a-z]+_[a-z]+/i.test(condText) ? condText : '';
  if (p.trigger_desc) {
    main.append(div('wc-row-trig', p.trigger_desc, safeCond ? { title: safeCond } : null));
    if (safeCond && (safeCond.includes(' 且 ') || safeCond.includes(' 或 '))) main.append(div('wc-row-cond', safeCond));
  } else if (safeCond) main.append(div('wc-row-cond', safeCond));
  if (p.note) main.append(div('wc-row-note', '备注：' + p.note));
  if (p.broken) main.append(div('wc-foot-note is-danger', '已跌破（关注池判破 ' + (p.broken_since || '') + '）'));
  const cr = p.close_review || null;
  if (cr && cr.result) {
    main.append(div('wc-foot-note', cr.result === '回踩不破'
      ? `收盘确认：低 ${fmtNum(cr.low)} 碰过，收 ${fmtNum(cr.close)} 守住`
      : (cr.result === '跌破' ? `收盘确认：低 ${fmtNum(cr.low)} 碰过，收 ${fmtNum(cr.close)} 跌破了` : `收盘确认：${cr.result}`)));
  }
  main.append(renderExpiryBar(p, { onCommit: onUpdateExpiry }));

  const ops = div('ops');
  ops.append(
    btn('编辑', 'al-btn-xs', 'edit', { dp: p.dp_id }),
    btn(p.enabled ? '静默' : '恢复', 'al-btn-xs', 'toggle', { dp: p.dp_id, en: p.enabled ? '1' : '0' }),
    btn('删除', 'al-btn-xs danger', 'remove', { dp: p.dp_id }),
  );
  row.append(main, ops);
  return row;
}

export function renderAlertCard(g, { st, stockPool, onOpenMenu, onStartPress, onFocusDp, onToggleExpand, onUpdateExpiry }) {
  const frozen = Boolean(g.frozen), triggered = hasTriggeredGroup(g), hot = !triggered && !frozen && hasHotGroup(g), isSys = g.exit === 'L1';
  const cardEl = div(['wc', 'card', 'pv-card', frozen ? 'frozen is-frozen' : '', triggered ? 'is-triggered' : '', hot ? 'is-hot' : '',
    isSys ? 'sys' : (g.lit && !triggered ? 'armed' : '')].filter(Boolean).join(' '), null, { data: { key: g.key } });
  if (typeof onOpenMenu === 'function') cardEl.addEventListener('contextmenu', (ev) => { ev.preventDefault(); onOpenMenu(ev.clientX, ev.clientY, g); });
  if (typeof onStartPress === 'function') cardEl.addEventListener('pointerdown', (ev) => onStartPress(ev, g.key, cardEl));

  const hd = div('wc-hd'), titleWrap = div('wc-title-wrap'), nameEl = el('span', 'wc-name', g.name || g.code || '—');
  const bindKline = (node, title) => {
    Object.assign(node.dataset, { openKline: g.code, openName: g.name || '' });
    if (stockPool && stockPool.length >= 2) node._klineList = stockPool;
    node.title = title;
  };
  if (g.code) bindKline(nameEl, '点击打开 K 线图（右键更多操作）');
  titleWrap.append(nameEl);
  if (g.code) titleWrap.append(el('span', 'wc-code', g.code));
  const tagSpec = triggered ? ['is-triggered', '已触发'] : frozen ? ['is-muted', '已静默'] : hot ? ['is-hot', '逼近防线'] : isSys ? ['is-sys', '系统级 L1'] : (g.lit > 0 ? ['is-armed', '监控中'] : null);
  if (tagSpec) titleWrap.append(el('span', 'wc-tag ' + tagSpec[0], tagSpec[1]));

  const ops = div('wc-card-ops');
  ops.append(el('span', 'wc-count', `${g.total} 道 · ${g.lit} 监控`));
  if (g.code) {
    const kBtn = el('button', 'al-qbtn', 'K线', { type: 'button' });
    bindKline(kBtn, '打开 K 线图（并携带当前预警股池）');
    const addBtn = btn('+条件', 'al-qbtn', 'card-add', { code: g.code, name: g.name || '' });
    addBtn.title = '为该标的快速新增预警';
    ops.append(kBtn, addBtn);
  }
  const frBtn = btn(frozen ? '恢复' : '静默', 'al-qbtn wc-freeze', 'freeze', { key: g.key, code: g.code || '', exit: g.exit || '', en: frozen ? '1' : '0' });
  frBtn.title = frozen ? '恢复该卡片全部预警' : '静默（暂停）该卡片全部预警';
  ops.append(frBtn);
  hd.append(titleWrap, ops);

  const rulerEl = renderPriceRulerEl(g, (dpId) => { if (typeof onFocusDp === 'function') onFocusDp(g.key, dpId); });
  const badges = div('wc-badges'), allPlans = g.plans || [];
  allPlans.forEach((p) => {
    const near = typeof p.prox === 'number';
    const b = el('button', ['bdg', p.lit ? 'lit' : 'dead', near ? 'near' : '', p.hot ? 'hot' : '',
      p.broken ? 'broken' : '', isPlanTriggered(p) ? 'trig' : '', p.origin === 'auto' ? 'au' : ''].filter(Boolean).join(' '), null, {
      type: 'button', data: { act: 'badge', dp: p.dp_id },
      title: [p.trigger_desc || p.theme || '', stateText(p), typeof p.dist_pct === 'number' ? '离防线 ' + p.dist_pct.toFixed(1) + '%' : '',
        p.window || '', (p.origin_cn || '') + (p.notify ? '（会推送）' : '（不推送）')].filter(Boolean).join('｜'),
    });
    if (near && b.style && b.style.setProperty) b.style.setProperty('--prox', String(p.prox));
    b.append(el('span', 'dot'), document.createTextNode(p.badge || p.kind_cn || ''));
    badges.append(b);
  });
  cardEl.append(hd, rulerEl, badges);

  const expanded = Boolean(st.open && st.open[g.key]), visiblePlans = expanded ? allPlans : allPlans.slice(0, 3);
  if (visiblePlans.length) {
    const rows = div('wc-rows'), highlightDp = (st.focusDp && st.focusDp[g.key]) || '';
    visiblePlans.forEach((p) => rows.append(renderPlanRow(p, highlightDp, onUpdateExpiry)));
    if (allPlans.length > 3) {
      const more = el('button', 'wc-more-btn', expanded ? '收起多余明细 ▴' : `展开全部 ${allPlans.length} 条防线 ▾`, { type: 'button' });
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
  if (isSys) foot.append(el('span', '', '系统级 · 唤醒夏天'));
  cardEl.append(foot);
  return cardEl;
}
