// 概念追踪 · 右侧详情分栏（概念元数据 / 交互成分股迷你卡 / 产业链流向 / Markdown 跟踪笔记 + K 线股池透传）

import {
  buildConceptStockPool,
  chainStatusMap,
  collectStocksFromHtml,
  detailItems,
  esc,
  findMatchingChain,
  findMatchingConceptMeta,
  heatInfo,
  splitWatchTitle,
  watchBiasInfo,
} from './helpers.js';
import { chainChipsHtml, eventBadgeHtml, mainlineBadgeHtml, sectorChipHtml } from './list.js';

export function resolveSelectedSlug(view, item, data) {
  if (!item) return null;
  if (item.slug) return item.slug;
  if (view === 'chain' || view === 'watch') {
    const matched = findMatchingConceptMeta(item.name, data);
    if (matched && matched.item && matched.item.slug) return matched.item.slug;
  }
  return null;
}

export function constituentSectionHtml(pool, unresolvedTargets) {
  const list = Array.isArray(pool) ? pool : [];
  const unresolved = Array.isArray(unresolvedTargets) ? unresolvedTargets : [];
  const countTxt = list.length ? (list.length + ' 只可看盘') : '暂无可跳转标的';
  const compareBtn = list.length >= 2
    ? '<button type="button" class="cp-btn is-primary" data-cpact="open-kline-pool"'
      + ' title="直接进入 K 线多股并列日线，带入全部 ' + list.length + ' 只成分股（退出后自动恢复原设置）">'
      + '多股并列看盘 (' + list.length + ')</button>'
    : (list.length === 1
      ? '<button type="button" class="cp-btn is-primary" data-cpact="open-kline-pool">打开 K 线</button>'
      : '');

  const cardsHtml = list.map((s) => (
    '<span class="cp-stk-mini" data-open-kline="' + esc(s.code) + '"'
    + ' data-open-name="' + esc(s.name) + '"'
    + ' title="' + esc(s.name + ' (' + s.code + ') · 点击看 K 线，透传 ' + list.length + ' 只成分股') + '">'
    + '<span class="cp-stk-mini-top">'
    + '<span class="cp-stk-nm">' + esc(s.name) + '</span>'
    + '<span class="cp-stk-role">' + esc(s.role || '成分股') + '</span>'
    + '</span>'
    + '<span class="cp-stk-mini-bot">'
    + '<span class="cp-stk-code">' + esc(s.code) + '</span>'
    + '<span class="cp-stk-go">K线 ›</span>'
    + '</span></span>'
  )).join('');

  const offHtml = unresolved.map((name) => (
    '<span class="cp-stk-mini is-off cp-chip-off" title="暂未匹配到 A 股代码，不可直接跳转">'
    + '<span class="cp-stk-mini-top">'
    + '<span class="cp-stk-nm">' + esc(name) + '</span>'
    + '<span class="cp-stk-role">未解析</span>'
    + '</span>'
    + '<span class="cp-stk-mini-bot"><span>无代码</span><span>—</span></span></span>'
  )).join('');

  return '<section class="cp-det-sec">'
    + '<div class="cp-det-sec-hd">'
    + '<span class="cp-det-sec-t"><span>概念成分股</span><span class="cp-cnt-pill">' + esc(countTxt) + '</span></span>'
    + compareBtn
    + '</div>'
    + ((cardsHtml || offHtml)
      ? '<div class="cp-stk-grid">' + cardsHtml + offHtml + '</div>'
      : '<div class="cp-empty">该概念暂未登记可跳转的成分股代码。</div>')
    + '</section>';
}

export function chainFlowHtml(chainItem, statusBadge) {
  if (!chainItem) return '';
  const step = (label, raw, cls, detail) => {
    const items = detailItems(detail, raw);
    const chips = items.length
      ? chainChipsHtml(items, '点击看 K 线')
      : '<span class="cp-empty-chip">—</span>';
    return '<div class="cp-flow-step ' + cls + '">'
      + '<div class="cp-flow-l">' + label + '</div>'
      + '<div class="cp-flow-chips">' + chips + '</div>'
      + '</div>';
  };
  return '<section class="cp-det-sec">'
    + '<div class="cp-det-sec-hd">'
    + '<span class="cp-det-sec-t"><span>产业链映射</span>'
    + (statusBadge ? '<span class="cp-badge ' + esc(statusBadge.cls) + '">' + esc(statusBadge.txt) + '</span>' : '')
    + '</span>'
    + '<span class="cp-cnt-stat">上游 → 本环节 → 下游</span>'
    + '</div>'
    + '<div class="cp-flow">'
    + step('上游', chainItem.up, 'up', chainItem.up_detail)
    + '<div class="cp-flow-arrow">→</div>'
    + step('本环节', chainItem.mid, 'mid', chainItem.mid_detail)
    + '<div class="cp-flow-arrow">→</div>'
    + step('下游', chainItem.down, 'down', chainItem.down_detail)
    + '</div></section>';
}

export function markdownBodyHtml(slug, detailEntry) {
  if (!slug) {
    return '<section class="cp-notes-wrap">'
      + '<div class="cp-notes-hd"><span class="cp-notes-t">概念跟踪笔记</span></div>'
      + '<div class="cp-state-box"><div class="cp-empty">该条目暂无独立的 <code>概况.md</code> 文档，以上为总表与产业链信息。</div></div>'
      + '</section>';
  }
  const ent = detailEntry || { status: 'loading' };
  let body = '';
  if (ent.status === 'loading') {
    body = '<div class="cp-state-box"><div class="cp-empty">概念跟踪笔记加载中…</div></div>';
  } else if (ent.status === 'error') {
    const label = ent.httpStatus === 404 ? '概念跟踪笔记不可用（无 概况.md）' : '概念跟踪笔记加载失败';
    body = '<div class="cp-state-box">'
      + '<div class="cp-empty">' + esc(label) + '：' + esc(ent.error || '未知错误') + '</div>'
      + '<button type="button" class="cp-btn is-primary" data-cpact="retry-detail" data-slug="'
      + esc(slug) + '">重试加载</button>'
      + '</div>';
  } else {
    body = '<div class="cp-md">' + (ent.html || '<p class="cp-empty">暂无正文内容</p>') + '</div>';
  }
  return '<section class="cp-notes-wrap">'
    + '<div class="cp-notes-hd">'
    + '<span class="cp-notes-t">概念跟踪笔记</span>'
    + '<span class="cp-notes-sub">' + esc(slug) + '/概况.md</span>'
    + '</div>'
    + body
    + '</section>';
}

function headerSectionHtml(view, item, data) {
  const stMap = chainStatusMap(data);
  if (view === 'active') {
    const hi = heatInfo(item);
    const secs = (Array.isArray(item.sectors_list) ? item.sectors_list : []).map(sectorChipHtml).join('');
    const ml = item.mainline || null;
    const ev = item.event || null;
    const mlText = ml
      ? ((ml.grade || '—') + ' 级 · ' + (ml.score != null ? Number(ml.score).toFixed(1) : '—') + ' 分'
        + (ml.amv_state ? (' · AMV ' + ml.amv_state) : '')
        + (ml.lifecycle ? (' · ' + ml.lifecycle) : '')
        + (ml.crowd_warn ? ' · 高位拥挤' : ''))
      : '';
    const evText = ev
      ? ((ev.status || '—') + ' · 最近 ' + (ev.last || '—')
        + (ev.days_ago != null ? ('（' + ev.days_ago + '天前）') : '')
        + ' · ' + (ev.node_count || 0) + ' 节点')
      : '';
    return '<header class="cp-det-head">'
      + '<div class="cp-det-top">'
      + '<h2 class="cp-det-title">' + esc(item.name) + '</h2>'
      + '<div class="cp-det-badges">'
      + '<span class="cp-badge ' + hi.cls + '">' + esc(item.stage_short || item.stage || '—') + '</span>'
      + (ml ? mainlineBadgeHtml(ml) : '')
      + (ev ? eventBadgeHtml(ev) : '')
      + '<span class="cp-cnt-pill">更新 ' + esc(item.updated || '—') + '</span>'
      + '</div></div>'
      + '<div class="cp-heat-row">'
      + '<span class="cp-heat-lbl">' + esc(hi.label) + '</span>'
      + '<div class="cp-heat-track"><div class="cp-heat-fill ' + hi.cls + '" style="width:' + hi.pct + '%"></div></div>'
      + (secs ? '<div class="cp-mcard-chips">' + secs + '</div>' : '')
      + '</div>'
      + '<div class="cp-det-meta-grid">'
      + '<div class="cp-det-kv"><span>逻辑类型</span><b>' + esc(item.logic || '—') + '</b></div>'
      + '<div class="cp-det-kv"><span>持续性</span><b>' + esc(item.duration || '—') + '</b></div>'
      + '<div class="cp-det-kv is-warn"><span>下一验证节点</span><b>' + esc(item.next_node || '—') + '</b></div>'
      + (ml ? ('<div class="cp-det-kv"><span>0AMV 主线雷达（' + esc(ml.name || ml.code) + '）</span><b>' + esc(mlText) + '</b></div>') : '')
      + (ev ? ('<div class="cp-det-kv"><span>关联事件时间轴</span><b>' + esc(evText)
        + ' <button type="button" class="cp-ev-link" data-open-event="' + esc(ev.id) + '">查看时间轴 →</button></b></div>') : '')
      + '</div></header>';
  }

  if (view === 'watch') {
    const bi = watchBiasInfo(item);
    const { title, note } = splitWatchTitle(item.name);
    const secs = (Array.isArray(item.sectors_list) && item.sectors_list.length)
      ? item.sectors_list.map(sectorChipHtml).join('')
      : '<span class="cp-chip cp-chip-off">▤ ' + esc(item.sectors || '—') + '</span>';
    const deltas = (Array.isArray(item.deltas) ? item.deltas : []).map((v) => (
      '<span class="cp-delta ' + (v >= 0 ? 'cp-bull' : 'cp-bear') + '">'
      + (v >= 0 ? '+' : '−') + Math.abs(v).toFixed(5).replace(/0+$/, '').replace(/\.$/, '')
      + '</span>'
    )).join('');

    return '<header class="cp-det-head">'
      + '<div class="cp-det-top">'
      + '<h2 class="cp-det-title">' + esc(title) + '</h2>'
      + '<div class="cp-det-badges"><span class="cp-badge ' + bi.cls + '">' + esc(bi.label) + '</span></div>'
      + '</div>'
      + '<div class="cp-mcard-chips">' + secs + '</div>'
      + '<div class="cp-det-meta-grid">'
      + (note ? ('<div class="cp-det-kv"><span>演变轨迹</span><b>' + esc(note) + '</b></div>') : '')
      + '<div class="cp-det-kv"><span>AMV 多空口径</span><b>' + esc(item.amv || '—') + '</b></div>'
      + '<div class="cp-det-kv is-warn"><span>待验证问题</span><b>' + esc(item.question || '—') + '</b></div>'
      + '</div>'
      + (deltas ? ('<div class="cp-deltas"><span class="cp-cnt-stat">数值切片</span>' + deltas + '</div>') : '')
      + '</header>';
  }

  if (view === 'chain') {
    const st = stMap.get(String(item.name || '').trim());
    return '<header class="cp-det-head">'
      + '<div class="cp-det-top">'
      + '<h2 class="cp-det-title">' + esc(item.name) + '</h2>'
      + '<div class="cp-det-badges">'
      + '<span class="cp-badge ' + esc(st ? st.cls : 'cool') + '">' + esc(st ? st.txt : '链位映射') + '</span>'
      + '</div></div></header>';
  }

  return '<header class="cp-det-head">'
    + '<div class="cp-det-top">'
    + '<h2 class="cp-det-title">' + esc(item.name) + '</h2>'
    + '<div class="cp-det-badges"><span class="cp-badge cool">已归档</span>'
    + (item.mainline ? mainlineBadgeHtml(item.mainline) : '')
    + (item.event ? eventBadgeHtml(item.event) : '')
    + '</div>'
    + '</div>'
    + '<div class="cp-det-kv"><span>归档与复检记录</span><b>' + esc(item.note || '—') + '</b></div>'
    + '</header>';
}

export function detailPaneHtml(S, selectedItem, detailEntry) {
  if (!selectedItem) {
    return '<div class="cp-state-box"><div class="cp-empty">请在左侧选择概念卡查看详细跟踪笔记与成分股。</div></div>';
  }
  const d = S.data || {};
  const view = S.view;
  const stMap = chainStatusMap(d);
  const pool = buildConceptStockPool(view, selectedItem, d);
  const unresolved = view === 'active'
    ? ((Array.isArray(selectedItem.targets_detail) ? selectedItem.targets_detail : [])
      .filter((t) => t && t.name && !t.code).map((t) => t.name))
    : [];
  const chainItem = view === 'chain' ? selectedItem : findMatchingChain(selectedItem, d);
  const chainBadge = chainItem ? stMap.get(String(chainItem.name || '').trim()) : null;
  const slug = resolveSelectedSlug(view, selectedItem, d);

  return headerSectionHtml(view, selectedItem, d)
    + constituentSectionHtml(pool, unresolved)
    + (chainItem ? chainFlowHtml(chainItem, chainBadge) : '')
    + markdownBodyHtml(slug, detailEntry);
}

export function syncConceptKlineLists(root, S, filtered, selectedItem) {
  if (!root || !root.querySelectorAll) return { detailPool: null };
  const d = S.data || {};
  const list = Array.isArray(filtered) ? filtered : [];

  const cards = root.querySelectorAll('.cp-master .cp-mcard[data-cpidx]');
  for (let i = 0; i < cards.length; i++) {
    const card = cards[i];
    const idx = Number(card.getAttribute('data-cpidx'));
    const item = Number.isInteger(idx) ? list[idx] : null;
    const cardPool = buildConceptStockPool(S.view, item, d);
    const pass = cardPool.length >= 2 ? cardPool : null;
    const nodes = card.querySelectorAll('[data-open-kline]');
    for (let j = 0; j < nodes.length; j++) {
      nodes[j]._klineList = pass;
    }
  }

  const detailEl = root.querySelector('.cp-detail');
  if (!detailEl || !selectedItem) return { detailPool: null };
  let detailPool = buildConceptStockPool(S.view, selectedItem, d);
  if (detailPool.length < 2) {
    const mdEl = detailEl.querySelector('.cp-md');
    const htmlStocks = collectStocksFromHtml(mdEl);
    if (htmlStocks.length) {
      const seen = Object.create(null);
      const merged = [];
      for (const s of detailPool.concat(htmlStocks)) {
        if (s && s.code && !seen[s.code]) {
          seen[s.code] = 1;
          merged.push(s);
        }
      }
      detailPool = merged;
    }
  }
  const passDetail = detailPool.length >= 2 ? detailPool : null;
  const detailNodes = detailEl.querySelectorAll('[data-open-kline]');
  for (let i = 0; i < detailNodes.length; i++) {
    detailNodes[i]._klineList = passDetail;
  }
  return { detailPool };
}
