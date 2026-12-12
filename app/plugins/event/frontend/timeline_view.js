// 事件工作台 · Tab 2「事件时间轴」纯渲染与 K 线股池透传（只读消费 GET /api/p/event/data）。

import {
  agoText,
  countTimelineStatuses,
  errText,
  esc,
  filterTimelineEvents,
  gapText,
  isPlayableCode,
  nodeTypeInfo,
  normalizeStockCode,
  num,
  spanText,
  statusInfo,
} from './helpers.js';

export const TIMELINE_STATUSES = ['全部', '发酵中', '待观察', '已落地', '已消退'];

export const QUIET_HINT = '安静超过 90 天的事件沉底并折叠——「多久没动静」本身就是判断依据';

function dateHtml(raw, precision) {
  return esc(raw || '—')
    + (precision === 'month' ? '<span class="m" title="日期精度只到月">月</span>' : '');
}

export function targetsHtml(ev) {
  const list = (ev && Array.isArray(ev.targets)) ? ev.targets : [];
  if (!list.length) return '<span class="k">—</span>';
  return list.map((t) => {
    const rawCode = String((t && t.code) || '').trim();
    const norm = normalizeStockCode(rawCode);
    const name = String((t && t.name) || '').trim();
    const role = String((t && t.role) || '').trim();
    const label = esc(name || rawCode || '—');
    const codeHtml = rawCode ? ' <small>' + esc(rawCode) + '</small>' : '';
    const roleHtml = role ? ' <small>(' + esc(role) + ')</small>' : '';
    if (isPlayableCode(norm)) {
      return '<span class="ev-stk-pill" data-open-kline="' + esc(norm) + '" data-open-name="'
        + esc(name || norm) + '" title="打开 ' + esc(norm) + ' K 线">'
        + label + codeHtml + roleHtml + '</span>';
    }
    return '<span class="ev-stk-pill is-plain" title="非 A 股或无代码">'
      + label + codeHtml + roleHtml + '</span>';
  }).join('');
}

export function timelineChipsHtml(tlState) {
  const s = tlState || {};
  const data = s.data || {};
  const allEvents = Array.isArray(data.events) ? data.events : [];
  const counts = countTimelineStatuses(allEvents);
  const curStatus = s.status || '全部';

  const chips = TIMELINE_STATUSES.map((st) => {
    const active = curStatus === st;
    const cnt = counts[st] == null ? 0 : counts[st];
    return '<button type="button" class="ev-chip' + (active ? ' is-active' : '')
      + '" data-tl-status="' + esc(st) + '" aria-pressed="' + (active ? 'true' : 'false') + '">'
      + '<span>' + esc(st) + '</span><b>' + num(cnt) + '</b></button>';
  }).join('');

  const quietDays = num(data.quiet_days == null ? 90 : data.quiet_days);
  const quietCnt = num(data.quiet_count == null ? allEvents.filter((e) => e && e.quiet).length : data.quiet_count);
  const today = data.today || '今天';
  const summary = '共 ' + num(allEvents.length) + ' 条 · 安静沉底 ' + quietCnt
    + ' 条（>' + quietDays + ' 天） · 基准日 ' + today;

  return chips + '<span class="ev-bar-summary">' + esc(summary) + '</span>';
}

function eventItemHtml(ev, selId) {
  const on = ev.id === selId ? ' on' : '';
  const quiet = ev.quiet ? ' quiet' : '';
  const st = statusInfo(ev.status);
  const quietChip = ev.quiet ? ('<span title="' + esc(QUIET_HINT) + '">安静</span> · ') : '';
  return '<button type="button" class="ev-item' + on + quiet + '" data-tl-id="' + esc(ev.id) + '">'
    + '<span class="ev-item-top">'
    + '<span class="ev-item-name">' + esc(ev.name) + '</span>'
    + '<i class="ev-sdot ' + st.cls + '" title="' + esc(st.label) + '"></i>'
    + '</span>'
    + '<span class="ev-item-sub">最近 ' + esc(ev.last || '—') + ' · ' + esc(agoText(ev.days_ago))
    + ' · ' + num(ev.node_count) + ' 节点</span>'
    + '<span class="ev-item-sub">' + quietChip + esc(ev.status || '—')
    + (ev.topic ? ' · ' + esc(ev.topic) : '') + '</span>'
    + '</button>';
}

export function timelineSideHtml(filtered, tlState) {
  const s = tlState || {};
  const data = s.data || {};
  const list = Array.isArray(filtered) ? filtered : [];
  const quietDays = num(data.quiet_days == null ? 90 : data.quiet_days);

  if (!list.length) {
    const emptyTxt = (Array.isArray(data.events) && data.events.length)
      ? '当前状态 / 关键词下暂无匹配事件。'
      : ('台账目录里还没有事件。唯一源：' + (data.dir || '—'));
    return '<div class="ev-tl-sec-hd"><b>事件台账</b><span>0 条</span></div>'
      + '<div class="ev-empty">' + esc(emptyTxt) + '</div>';
  }

  const activeList = list.filter((e) => !e.quiet);
  const quietList = list.filter((e) => e.quiet);
  const quietOpen = !!(s.quietExpanded || (!activeList.length && quietList.length));

  const activeHtml = activeList.length
    ? '<div class="ev-items">' + activeList.map((e) => eventItemHtml(e, s.selId)).join('') + '</div>'
    : '<div class="ev-empty is-compact">当前筛选下无近期活跃事件。</div>';

  const quietHtml = quietList.length
    ? '<div class="ev-quiet-fold">'
      + '<button type="button" class="ev-quiet-btn" data-tl-act="toggle-quiet" aria-expanded="'
      + (quietOpen ? 'true' : 'false') + '">'
      + '<span>已沉底安静事件（' + quietList.length + ' · &gt;' + quietDays + ' 天）</span>'
      + '<span>' + (quietOpen ? '收起 ▴' : '展开 ▾') + '</span></button>'
      + '<div class="ev-quiet-body"' + (quietOpen ? '' : ' hidden') + '>'
      + quietList.map((e) => eventItemHtml(e, s.selId)).join('')
      + '</div></div>'
    : '';

  return '<div class="ev-tl-sec-hd"><b>事件台账</b><span>活跃 ' + activeList.length
    + ' · 安静 ' + quietList.length + '</span></div>'
    + activeHtml
    + quietHtml
    + '<div class="ev-legend">'
    + '<div class="ev-legend-row">'
    + '<span><i class="ev-sdot s-ferment"></i>发酵中</span>'
    + '<span><i class="ev-sdot s-watch"></i>待观察</span>'
    + '<span><i class="ev-sdot s-landed"></i>已落地</span>'
    + '<span><i class="ev-sdot s-faded"></i>已消退</span>'
    + '</div>'
    + '<div>' + esc(QUIET_HINT) + '。</div>'
    + '</div>';
}

function nodeHtml(n, i, evTargetsHtml, openIdx) {
  const nt = nodeTypeInfo(n.type);
  const open = i === openIdx;
  const rows = [
    ['事实', n.fact],
    ['影响', n.impact],
    ['来源', n.source],
    ['备注', n.note],
  ].filter((r) => r[1]);
  const detailRows = rows.map((r) => (
    '<div class="row"><span class="k">' + esc(r[0]) + '</span><span class="v">' + esc(r[1]) + '</span></div>'
  )).join('') + '<div class="row"><span class="k">关联标的</span><span class="v tgt">' + evTargetsHtml + '</span></div>';

  return '<div class="ev-node' + (open ? ' on' : '') + '" data-tl-node="' + i
    + '" role="button" tabindex="0" aria-expanded="' + (open ? 'true' : 'false') + '">'
    + '<span class="ev-dot ' + nt.cls + '" title="' + esc(nt.label) + '"></span>'
    + '<span class="ev-date">' + dateHtml(n.date, n.precision) + '</span>'
    + '<span class="ev-ti"><span class="ev-ty">' + esc(nt.label) + '</span>'
    + '<span class="ev-title">' + esc(n.title || '—') + '</span></span>'
    + '</div>'
    + '<div class="ev-detail" data-d="' + i + '"' + (open ? '' : ' hidden') + '>' + detailRows + '</div>';
}

export function timelineDetailHtml(ev, data, openIdx) {
  if (!ev) {
    return '<div class="ev-empty">当前筛选暂无事件，可在左侧选择或清空筛选条件。</div>';
  }
  const st = statusInfo(ev.status);
  const warnings = (data && Array.isArray(data.warnings)) ? data.warnings : [];
  const warnHtml = warnings.length
    ? '<div class="ev-warn">台账校验：' + warnings.length + ' 条提示 —— '
      + esc(warnings.slice(0, 3).join('；')) + '</div>'
    : '';
  const evTargets = targetsHtml(ev);
  const nodes = Array.isArray(ev.nodes) ? ev.nodes : [];
  const flowHtml = nodes.length
    ? nodes.map((n, i) => {
      const gap = i === 0 ? '' : '<div class="ev-gap"><span class="ev-gap-line"></span>'
        + '<span class="ev-gap-txt">' + esc(gapText(n)) + '</span></div>';
      return gap + nodeHtml(n, i, evTargets, openIdx);
    }).join('')
    : '<div class="ev-empty">这条事件还没有节点。</div>';

  const todayStr = (data && data.today) || '今天';
  return '<div class="ev-head">'
    + '<div class="ev-head-top">'
    + '<span class="ev-name">' + esc(ev.name) + '</span>'
    + (ev.topic ? '<span class="ev-topic">' + esc(ev.topic) + '</span>' : '')
    + '<span class="ev-st-pill ' + st.cls + '">' + esc(st.label) + '</span>'
    + (ev.quiet ? '<span class="ev-topic" title="' + esc(QUIET_HINT) + '">安静沉底</span>' : '')
    + (ev.concept_slug
      ? '<button type="button" class="ev-cp-link" data-open-concept="' + esc(ev.concept_slug)
        + '" title="跳转到概念追踪：' + esc(ev.concept_slug) + '">概念概况 →</button>'
      : '')
    + '</div>'
    + '<div class="ev-meta">' + dateHtml(ev.start, ev.start_precision) + ' → '
    + dateHtml(ev.last, ev.last_precision) + ' · ' + esc(spanText(ev)) + ' · '
    + num(ev.node_count) + ' 节点 · ' + esc(agoText(ev.days_ago)) + '（按 ' + esc(todayStr) + ' 计）</div>'
    + (ev.conclusion ? '<div class="ev-concl">' + esc(ev.conclusion) + '</div>' : '')
    + '<div class="ev-stk-row">' + evTargets + '</div>'
    + warnHtml
    + '</div>'
    + '<div class="ev-flow">' + flowHtml + '</div>'
    + '<div class="ev-foot">节点圆点类型：● 政策 / ◐ 产业 / ○ 公司 / · 盘面。'
    + '间隔 = 相邻节点日历天差（月精度节点按当月 1 日相减并标「约」）。'
    + '「距今」按 ' + esc(todayStr) + ' 现场计算，不取台账录入日期。</div>';
}

export function timelineViewHtml(tlState) {
  const s = tlState || {};
  if (s.error && !s.data) {
    return '<div class="ev-state-card pv-card card">'
      + '<div class="ev-state-title">事件台账不可用</div>'
      + '<div class="ev-state-desc">' + esc(errText(s.error)) + '</div>'
      + '<div class="ev-state-acts">'
      + '<button type="button" class="ev-btn is-primary" data-tl-act="retry">重试读取</button>'
      + '</div></div>';
  }
  if (s.loading && !s.data) {
    return '<div class="ev-state-card pv-card card">'
      + '<div class="ev-state-title">正在读取事件时间轴…</div>'
      + '<div class="ev-state-desc">只读接入 /api/p/event/data</div>'
      + '</div>';
  }

  const data = s.data || {};
  const allEvents = Array.isArray(data.events) ? data.events : [];
  const filtered = filterTimelineEvents(allEvents, { status: s.status, q: s.q });
  const selected = filtered.find((e) => e.id === s.selId) || filtered[0] || null;
  const effState = selected && selected.id !== s.selId ? { ...s, selId: selected.id } : s;

  return '<div class="ev-tl-grid">'
    + '<aside class="ev-tl-side pv-card card" data-k="tl-side">' + timelineSideHtml(filtered, effState) + '</aside>'
    + '<section class="ev-tl-main pv-card card" data-k="tl-main">'
    + timelineDetailHtml(selected, data, s.openNodeIdx)
    + '</section></div>';
}

export function syncTimelineKlineLists(container, ev) {
  if (!container || !container.querySelectorAll || !ev) return;
  const targets = Array.isArray(ev.targets) ? ev.targets : [];
  const pool = [];
  const seen = Object.create(null);
  for (let i = 0; i < targets.length; i++) {
    const t = targets[i];
    const c = normalizeStockCode(t && t.code);
    if (!isPlayableCode(c) || seen[c]) continue;
    seen[c] = 1;
    pool.push({ code: c, name: String((t && t.name) || c).trim() });
  }
  const list = pool.length >= 2 ? pool : null;
  const nodes = container.querySelectorAll('[data-open-kline]');
  for (let i = 0; i < nodes.length; i++) nodes[i]._klineList = list;
}
