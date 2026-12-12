// 预警卡片 · 计数统计、过滤排序与个股防线卡片渲染（import 期零 DOM 副作用）。

import { btn, div, el, fmtNum, normalizeStockCode } from './utils.js';
import { renderExpiryBar } from './expiry.js';
import {
  isPlanMonitoring,
  isPlanMuted,
  isPlanTriggered,
  renderPriceRulerEl,
} from './ruler.js';

export function hasTriggeredGroup(g) {
  return Boolean(g && Array.isArray(g.plans) && g.plans.some(isPlanTriggered));
}

export function hasHotGroup(g) {
  return Boolean(g && Array.isArray(g.plans) && g.plans.some((p) => !isPlanMuted(p) && Boolean(p.hot)));
}

export function hasMonitoringGroup(g) {
  return Boolean(g && Array.isArray(g.plans) && g.plans.some(isPlanMonitoring));
}

export function stateText(p) {
  if (!p) return '';
  const base = p.state_cn || p.state || '';
  const dv = p.delivery || {};
  if (p.state === 'PUSHED' && dv.status === 'silent') return '命中·静默';
  if (p.state === 'PUSHED' && dv.status_cn) return base + '·' + dv.status_cn;
  if (p.broken && !isPlanTriggered({ ...p, broken: false })) return (base ? base + '·' : '') + '已跌破';
  return base;
}

export function computeAlertCounts(data, dp) {
  const plans = Array.isArray(data && data.plans) ? data.plans : [];
  let triggered = 0;
  let monitoring = 0;
  let muted = 0;
  for (let i = 0; i < plans.length; i++) {
    const p = plans[i];
    if (isPlanTriggered(p)) triggered++;
    else if (isPlanMuted(p)) muted++;
    else if (isPlanMonitoring(p)) monitoring++;
  }
  const planObj = (dp && dp.plan) || {};
  const hitsObj = (dp && dp.hits) || {};
  return {
    total: plans.length,
    triggered,
    monitoring,
    muted,
    decisionPresent: Boolean(planObj.present),
    decisionCount: planObj.present ? Number(planObj.count || 0) : 0,
    decisionHits: Number(hitsObj.count || 0),
  };
}

export function filterAndSortGroups(groups, opts = {}) {
  const list = Array.isArray(groups) ? groups : [];
  const filter = String(opts.filter || 'all');
  const q = String(opts.query || '').trim().toLowerCase();

  const filtered = list.filter((g) => {
    if (!g) return false;
    if (filter === 'triggered' && !hasTriggeredGroup(g)) return false;
    if (filter === 'monitoring' && !hasMonitoringGroup(g)) return false;
    if (filter === 'muted' && !(g.frozen || (g.plans || []).some(isPlanMuted))) return false;
    if (!q) return true;
    const hay = [
      g.name, g.code, g.key,
      ...((g.plans || []).flatMap((p) => [
        p.dp_id, p.theme, p.kind_cn, p.level_tag, p.badge, p.trigger_desc, p.note, p.origin_cn,
      ])),
    ].filter(Boolean).join(' ').toLowerCase();
    return hay.includes(q);
  });

  // 已触发预警置顶，其余保留后端排序（手动拖序优先、其次离防线最近）
  return filtered
    .map((g, idx) => ({ g, idx, trig: hasTriggeredGroup(g) ? 0 : 1 }))
    .sort((a, b) => (a.trig - b.trig) || (a.idx - b.idx))
    .map((x) => x.g);
}

export function buildAlertStockPool(groups) {
  const out = [];
  const seen = Object.create(null);
  (groups || []).forEach((g) => {
    if (!g || !g.code || g.exit === 'L1') return;
    const code = normalizeStockCode(g.code);
    if (!code || /\.TI$/i.test(code) || seen[code]) return;
    seen[code] = true;
    out.push({ code, name: g.name || code });
  });
  return out;
}

function originChip(p) {
  const chip = el('span', 'org o-' + (p.origin || 'auto'), p.origin_cn || '');
  chip.title = p.notify
    ? '来源：' + (p.origin_cn || '') + '（命中会推送）'
    : '来源：' + (p.origin_cn || '') + '（仅落盘，不推 QQ / 不出声）';
  return chip;
}

function isCompoundCondition(text) {
  const s = String(text || '').trim();
  return s.includes(' 且 ') || s.includes(' 或 ');
}

function renderPlanRow(p, highlightDp, onUpdateExpiry) {
  const muted = isPlanMuted(p);
  const triggered = isPlanTriggered(p);
  const cls = 'wc-row' + (muted ? ' is-muted' : '') + (triggered ? ' is-triggered' : '')
    + (highlightDp && highlightDp === p.dp_id ? ' is-focus' : '');
  const row = div(cls);
  row.dataset.dp = p.dp_id || '';

  const main = div('wc-row-main');
  const head = div('wc-row-head');
  head.append(el('span', 'wc-row-badge', p.badge || p.kind_cn || '—'));
  head.append(el('span', 'wc-row-state' + (triggered ? ' is-triggered' : (muted ? ' is-muted' : '')), stateText(p)));
  head.append(originChip(p));
  if (p.window) head.append(el('span', 'wc-row-win', p.window));
  main.append(head);

  const condText = String(p.condition_text || '').trim();
  const safeCond = condText && !/[a-z]+_[a-z]+/i.test(condText) ? condText : '';
  if (p.trigger_desc) {
    const trigEl = div('wc-row-trig', p.trigger_desc);
    if (safeCond) trigEl.title = safeCond;
    main.append(trigEl);
    if (safeCond && isCompoundCondition(safeCond)) {
      main.append(div('wc-row-cond', safeCond));
    }
  } else if (safeCond) {
    main.append(div('wc-row-cond', safeCond));
  }
  if (p.note) {
    main.append(div('wc-row-note', '备注：' + p.note));
  }
  if (p.broken) {
    main.append(div('wc-foot-note is-danger', '已跌破（关注池判破 ' + (p.broken_since || '') + '）'));
  }
  const cr = p.close_review || null;
  if (cr && cr.result) {
    const desc = cr.result === '回踩不破'
      ? `收盘确认：低 ${fmtNum(cr.low)} 碰过，收 ${fmtNum(cr.close)} 守住`
      : (cr.result === '跌破'
        ? `收盘确认：低 ${fmtNum(cr.low)} 碰过，收 ${fmtNum(cr.close)} 跌破了`
        : `收盘确认：${cr.result}`);
    main.append(div('wc-foot-note', desc));
  }
  main.append(renderExpiryBar(p, { onCommit: onUpdateExpiry }));

  const ops = div('ops');
  ops.append(btn('编辑', 'al-btn-xs', 'edit', { dp: p.dp_id }));
  ops.append(btn(p.enabled ? '静默' : '恢复', 'al-btn-xs', 'toggle', {
    dp: p.dp_id,
    en: p.enabled ? '1' : '0',
  }));
  ops.append(btn('删除', 'al-btn-xs danger', 'remove', { dp: p.dp_id }));

  row.append(main, ops);
  return row;
}

export function renderAlertCard(g, { st, stockPool, onOpenMenu, onStartPress, onFocusDp, onToggleExpand, onUpdateExpiry }) {
  const frozen = Boolean(g.frozen);
  const triggered = hasTriggeredGroup(g);
  const hot = !triggered && !frozen && hasHotGroup(g);
  const isSys = g.exit === 'L1';
  const cardCls = [
    'wc',
    'card',
    'pv-card',
    frozen ? 'frozen is-frozen' : '',
    triggered ? 'is-triggered' : '',
    hot ? 'is-hot' : '',
    isSys ? 'sys' : (g.lit && !triggered ? 'armed' : ''),
  ].filter(Boolean).join(' ');

  const cardEl = div(cardCls);
  cardEl.dataset.key = g.key;

  if (typeof onOpenMenu === 'function') {
    cardEl.addEventListener('contextmenu', (ev) => {
      ev.preventDefault();
      onOpenMenu(ev.clientX, ev.clientY, g);
    });
  }
  if (typeof onStartPress === 'function') {
    cardEl.addEventListener('pointerdown', (ev) => onStartPress(ev, g.key, cardEl));
  }

  // ---- 顶栏：股名（点击开 K 线）+ 代码 + 语义状态胶囊 + 快捷操作
  const hd = div('wc-hd');
  const titleWrap = div('wc-title-wrap');
  const nameEl = el('span', 'wc-name', g.name || g.code || '—');
  if (g.code) {
    nameEl.dataset.openKline = g.code;
    nameEl.dataset.openName = g.name || '';
    if (stockPool && stockPool.length >= 2) nameEl._klineList = stockPool;
    nameEl.title = '点击打开 K 线图（右键更多操作）';
  }
  titleWrap.append(nameEl);
  if (g.code) titleWrap.append(el('span', 'wc-code', g.code));

  if (triggered) {
    titleWrap.append(el('span', 'wc-tag is-triggered', '已触发'));
  } else if (frozen) {
    titleWrap.append(el('span', 'wc-tag is-muted', '已静默'));
  } else if (hot) {
    titleWrap.append(el('span', 'wc-tag is-hot', '逼近防线'));
  } else if (isSys) {
    titleWrap.append(el('span', 'wc-tag is-sys', '系统级 L1'));
  } else if (g.lit > 0) {
    titleWrap.append(el('span', 'wc-tag is-armed', '监控中'));
  }
  hd.append(titleWrap);

  const ops = div('wc-card-ops');
  ops.append(el('span', 'wc-count', g.total + ' 道 · ' + g.lit + ' 监控'));
  if (g.code) {
    const kBtn = document.createElement('button');
    kBtn.type = 'button';
    kBtn.className = 'al-qbtn';
    kBtn.textContent = 'K线';
    kBtn.dataset.openKline = g.code;
    kBtn.dataset.openName = g.name || '';
    if (stockPool && stockPool.length >= 2) kBtn._klineList = stockPool;
    kBtn.title = '打开 K 线图（并携带当前预警股池）';
    ops.append(kBtn);

    const addBtn = btn('+条件', 'al-qbtn', 'card-add', {
      code: g.code,
      name: g.name || '',
    });
    addBtn.title = '为该标的快速新增预警';
    ops.append(addBtn);
  }
  const frBtn = btn(frozen ? '恢复' : '静默', 'al-qbtn wc-freeze', 'freeze', {
    key: g.key,
    code: g.code || '',
    exit: g.exit || '',
    en: frozen ? '1' : '0',
  });
  frBtn.title = frozen ? '恢复该卡片全部预警' : '静默（暂停）该卡片全部预警';
  ops.append(frBtn);

  hd.append(ops);
  cardEl.append(hd);

  // ---- 横向价格防线标尺
  const rulerEl = renderPriceRulerEl(g, (dpId) => {
    if (typeof onFocusDp === 'function') onFocusDp(g.key, dpId);
  });
  cardEl.append(rulerEl);

  // ---- 防线徽标条
  const badges = div('wc-badges');
  (g.plans || []).forEach((p) => {
    const b = document.createElement('button');
    b.type = 'button';
    const near = typeof p.prox === 'number';
    const trig = isPlanTriggered(p);
    b.className = [
      'bdg',
      p.lit ? 'lit' : 'dead',
      near ? 'near' : '',
      p.hot ? 'hot' : '',
      p.broken ? 'broken' : '',
      trig ? 'trig' : '',
      p.origin === 'auto' ? 'au' : '',
    ].filter(Boolean).join(' ');
    if (near && b.style && b.style.setProperty) {
      b.style.setProperty('--prox', String(p.prox));
    }
    b.title = [
      p.trigger_desc || p.theme || '',
      stateText(p),
      typeof p.dist_pct === 'number' ? '离防线 ' + p.dist_pct.toFixed(1) + '%' : '',
      p.window || '',
      (p.origin_cn || '') + (p.notify ? '（会推送）' : '（不推送）'),
    ].filter(Boolean).join('｜');
    b.dataset.act = 'badge';
    b.dataset.dp = p.dp_id;
    const dot = document.createElement('span');
    dot.className = 'dot';
    b.append(dot, document.createTextNode(p.badge || p.kind_cn || ''));
    badges.append(b);
  });
  cardEl.append(badges);

  // ---- 规则明细与单条快捷操作（默认展示前 3 条，超 3 条支持展开/收起）
  const allPlans = g.plans || [];
  const expanded = Boolean(st.open && st.open[g.key]);
  const visiblePlans = expanded ? allPlans : allPlans.slice(0, 3);
  if (visiblePlans.length) {
    const rows = div('wc-rows');
    const highlightDp = st.focusDp && st.focusDp[g.key] ? st.focusDp[g.key] : '';
    visiblePlans.forEach((p) => rows.append(renderPlanRow(p, highlightDp, onUpdateExpiry)));
    if (allPlans.length > 3) {
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'wc-more-btn';
      more.textContent = expanded
        ? '收起多余明细 ▴'
        : ('展开全部 ' + allPlans.length + ' 条防线 ▾');
      more.addEventListener('click', (ev) => {
        ev.stopPropagation();
        if (typeof onToggleExpand === 'function') onToggleExpand(g.key);
      });
      rows.append(more);
    }
    cardEl.append(rows);
  }

  // ---- 底栏摘要
  const foot = div('wc-foot');
  foot.append(el('span', '', '监控 ' + g.lit + ' / ' + g.total));
  if (typeof g.push === 'number' && g.push < g.total) {
    foot.append(el('span', '', '推送 ' + g.push));
  }
  const hitTs = allPlans
    .filter((p) => p.last_hit && p.last_hit.ts)
    .map((p) => String(p.last_hit.ts))
    .sort();
  if (hitTs.length) {
    foot.append(el('span', 'wc-foot-hit', '最近触发 ' + hitTs[hitTs.length - 1].slice(5, 16)));
  }
  if (isSys) foot.append(el('span', '', '系统级 · 唤醒夏天'));
  cardEl.append(foot);

  return cardEl;
}
