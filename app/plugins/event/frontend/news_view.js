// 事件工作台 · Tab 1「今日快讯」纯渲染与 K 线股池透传

import {
  cleanNewsContent, errText, esc, formatNewsDate, importanceInfo,
  isPlayableCode, normalizeStockCode, num, safeUrl, sourceInfo, usabilityInfo,
} from './helpers.js';
import { newsBannerButtonHtml } from './banner_view.js';

export const NEWS_PAGE_SIZE = 50;
export const AUTO_REFRESH_MS = 60000;
export const NEWS_VIEWS = [
  { id: 'major', label: '必看', countKey: 'major' },
  { id: 'mine', label: '跟我有关', countKey: 'mine' },
  { id: 'tradeable', label: '可交易', countKey: 'tradeable' },
  { id: 'all', label: '全部', countKey: 'all' },
];
const EMPTY_MSG = {
  major: '当前交易日暂无触发「必看」阈值的快讯。',
  mine: '今日暂未命中你关注池 / 持仓股的关联快讯。',
  tradeable: '今日暂无标记为可直交易 / 可催化（U1 / U2）的快讯。',
  all: '当前交易日暂无快讯条目。',
};

export function newsTopBarHtml(newsState, bannerState) {
  const s = newsState || {};
  const m = s.meta || {};
  const dates = Array.isArray(m.dates) ? m.dates : [];
  const curDate = s.date || m.date || '';
  const idx = dates.indexOf(curDate);
  const h = m.health || {};
  const autoOn = s.autoRefresh !== false;
  const whyText = h.warn || (h.as_of ? `最新 ${h.as_of}` : '只读复用 news 实时流');
  return `<div class="ev-date-nav">`
    + `<button type="button" class="ev-icon-btn" data-news-nav="prev" title="前一日"${idx >= 0 && idx < dates.length - 1 ? '' : ' disabled'}>‹</button>`
    + `<b title="${esc(curDate || '—')}">${esc(formatNewsDate(curDate))}</b>`
    + (curDate && curDate === m.latest_date ? '<span class="ev-latest-tag">最新</span>' : '')
    + `<button type="button" class="ev-icon-btn" data-news-nav="next" title="后一日"${idx > 0 ? '' : ' disabled'}>›</button></div>`
    + `<div class="ev-asof${h.warn ? ' is-stale' : ''}" title="${esc(h.last_success_at ? `最后成功抓取 ${h.last_success_at}` : '等待快讯元数据')}">`
    + `<span>数据截至</span><b>${esc(h.as_of_hm || '--:--')}</b><span>· ${esc(whyText)}${esc(s.lastSync ? ` · 同步 ${s.lastSync}` : '')}</span></div>`
    + (s.ingestMsg ? `<span class="ev-ingest-note${s.ingestWarn ? ' is-warn' : ''}">${esc(s.ingestMsg)}</span>` : '')
    + '<div class="ev-spacer"></div>'
    + newsBannerButtonHtml(bannerState)
    + `<button type="button" class="ev-btn${autoOn ? ' is-on' : ''}" data-news-act="toggle-auto" aria-pressed="${autoOn}" title="每 60s 自动刷新当前页面列表（仅读本地库）；后台远程抓取频率请在右上角设置"><span class="ev-pulse-dot" aria-hidden="true"></span><span>${autoOn ? '自动刷新：开' : '自动刷新：关'}</span></button>`
    + `<button type="button" class="ev-btn is-primary" data-news-act="ingest"${s.ingesting ? ' disabled' : ''} title="按需触发一次远程抓取（服务端自带 60s 冷却）">${s.ingesting ? '抓取中…' : '抓取最新'}</button>`
    + `<button type="button" class="ev-btn" data-news-act="refresh"${s.loading ? ' disabled' : ''}>${s.loading ? '刷新中…' : '立即刷新'}</button>`;
}

export function newsChipsHtml(newsState) {
  const s = newsState || {};
  const m = s.meta || {};
  const counts = m.counts || {};
  const focus = m.focus || {};
  const chips = NEWS_VIEWS.map((v) => {
    const dis = v.id === 'mine' && m.focus && focus.ok === false;
    const active = s.view === v.id;
    const cnt = counts[v.countKey] == null ? '—' : num(counts[v.countKey]);
    return `<button type="button" class="ev-chip${active ? ' is-active' : ''}" data-news-view="${esc(v.id)}" aria-pressed="${active}"${dis ? ` disabled title="${esc(focus.reason || 'focus_levels.json 不可用')}"` : ''}><span>${esc(v.label)}</span><b>${esc(cnt)}</b>${dis ? '<span class="ev-chip-na">关注池不可用</span>' : ''}</button>`;
  }).join('');
  const cl = m.cleaning || {};
  const removed = Number(cl.removed || 0);
  const noiseTotal = Number(cl.noise_total || 0);
  const hideNoise = !!s.hideNoise;
  const cleanPill = removed > 0 ? `<span class="ev-clean-badge" title="原始 ${num(cl.raw_total)} 条，清洗合并后 ${num(cl.dedup_total)} 条">已合 ${num(removed)} 条重复</span>` : '';
  const noiseBtn = (s.view === 'all' && (noiseTotal > 0 || hideNoise))
    ? `<button type="button" class="ev-chip ev-noise-btn${hideNoise ? ' is-active' : ''}" data-news-act="toggle-noise" aria-pressed="${hideNoise}" title="隐藏 C 级低噪杂讯与营销软文"><span>过滤噪音</span><b>${num(noiseTotal)}</b></button>`
    : '';
  const rowsLen = Array.isArray(s.rows) ? s.rows.length : 0;
  const total = s.total == null ? rowsLen : Number(s.total);
  const summary = (s.loading && !rowsLen) ? '快讯加载中…' : `当前视图已展 ${rowsLen} / 共 ${num(total)} 条`;
  return `${chips}${noiseBtn}${cleanPill}<span class="ev-bar-summary">${esc(summary)}</span>`;
}

function stockCapsulesHtml(row) {
  const codes = Array.isArray(row.codes) ? row.codes : [];
  const names = Array.isArray(row.names) ? row.names : [];
  if (!codes.length) return '';
  const tags = codes.map((raw, i) => {
    const code = String(raw || '').trim();
    const norm = normalizeStockCode(code);
    const name = String(names[i] || '').trim();
    const text = name || code;
    return isPlayableCode(norm)
      ? `<span class="ev-stk-pill" data-open-kline="${esc(norm)}" data-open-name="${esc(name || norm)}" title="点击打开 ${esc(norm)} K 线">${esc(text)}${name ? ` <small>${esc(code)}</small>` : ''}</span>`
      : `<span class="ev-stk-pill is-plain" title="${esc(code)}">${esc(text)}</span>`;
  }).join('');
  const more = Number(row.codes_more || 0) > 0 ? `<span class="ev-stk-pill is-plain">+${Number(row.codes_more)} 标的</span>` : '';
  return `<div class="ev-stk-row">${tags}${more}</div>`;
}

export function newsCardHtml(row, activeUid) {
  const r = row || {};
  const uid = String(r.uid || '');
  const imp = importanceInfo(r);
  const src = sourceInfo(r);
  const use = usabilityInfo(r.usability);
  const isMine = !!r.mine;
  const isNoise = imp.grade === 'C' || !!r.is_noise;
  const titleShow = String(r.title_show || r.title || '').trim() || '（无标题快讯）';
  const cleanBody = cleanNewsContent(r.content, titleShow);
  const catText = String(r.category || '').trim();
  const dotCls = isMine ? 'is-mine' : imp.level >= 3 ? 'is-s3' : r.usability === 'U1' ? 'is-u1' : imp.level === 2 ? 'is-s2' : '';
  return `<div class="ev-nitem${isMine ? ' is-mine' : ''}${imp.level >= 3 ? ' is-high' : ''}">`
    + `<div class="ev-ntime-col"><span class="ev-ntime">${esc(r.time || '--:--')}</span><span class="ev-ndot ${dotCls}" aria-hidden="true"></span></div>`
    + `<article class="ev-ncard pv-card card${isMine ? ' is-mine' : ''}${imp.level >= 3 ? ' is-s3' : ''} is-s${imp.level}${isNoise ? ' is-noise' : ''}" data-news-uid="${esc(uid)}" aria-expanded="${!!uid && uid === activeUid}">`
    + `<div class="ev-ncard-top"><span class="ev-imp ${imp.cls}" title="${esc(imp.whyText || imp.label)}">${esc(imp.label)}</span>`
    + (isMine ? '<span class="ev-mine-tag">跟我有关</span>' : '')
    + (r.usability && r.usability !== 'U0' ? `<span class="ev-ubadge ${use.cls}">${esc(use.label)}</span>` : (catText ? `<span class="ev-ubadge is-dim">${esc(catText)}</span>` : ''))
    + `<span class="ev-src-tag" title="${esc(src.title)}">${src.levelLabel ? `<span class="ev-lv-tag">${esc(src.levelLabel)}</span>` : ''}<span>${esc(src.label)}</span><span class="ev-exp-cue">阅读 ↗</span></span></div>`
    + `<div class="ev-ntitle">${esc(titleShow)}</div>`
    + (cleanBody && cleanBody !== titleShow && cleanBody.length > 18 ? `<div class="ev-nsnip">${esc(cleanBody)}</div>` : '')
    + stockCapsulesHtml(r) + '</article></div>';
}

function modalMembersHtml(members, groupSources) {
  if (!Array.isArray(members) || members.length <= 1) return '';
  const srcCnt = Math.max(new Set(members.map((m) => String((m && m.source) || '').trim()).filter(Boolean)).size, Number(groupSources || 1));
  const items = members.map((m) => {
    const sRaw = String((m && m.source) || '').trim().toLowerCase();
    const sName = sRaw === 'cls' ? '财联社' : (sRaw === 'em' ? '东财' : (m.source || '快讯'));
    const u = safeUrl(m.url);
    return `<div class="ev-merged-row${m.is_current ? ' is-cur' : ''}"><span class="ev-merged-t">${esc(m.time || '--:--')}</span><span class="ev-merged-src">${esc(sName)}</span><span class="ev-merged-ttl">${esc(m.title_show || '')}</span>${u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">原文 ↗</a>` : ''}</div>`;
  }).join('');
  return `<div class="ev-modal-merged"><div class="ev-merged-hd">已合并 ${members.length} 条同事件快讯（${srcCnt} 家信源）</div><div class="ev-merged-list">${items}</div></div>`;
}

export function newsModalHtml(row, members) {
  if (!row) return '';
  const imp = importanceInfo(row);
  const src = sourceInfo(row);
  const use = usabilityInfo(row.usability);
  const titleShow = String(row.title_show || row.title || '').trim() || '（无标题快讯）';
  const cleanBody = cleanNewsContent(row.content, titleShow);
  const url = safeUrl(row.url);
  const timeText = ((row.trade_date ? formatNewsDate(row.trade_date) + ' ' : '') + (row.time || '--:--')).trim();
  const detailWhy = [imp.whyText && `分级依据：${imp.whyText}`, row.category && `分类：${row.category}`, row.major_subject && `主题：${row.major_subject}`].filter(Boolean).join(' · ');
  return `<div class="ev-modal-scrim" data-news-modal-close="scrim" role="dialog" aria-modal="true" aria-label="快讯阅读卡片">`
    + `<article class="ev-modal-card pv-card card"><button type="button" class="ev-modal-close" data-news-modal-close="btn" title="关闭 (Esc)" aria-label="关闭">×</button>`
    + `<div class="ev-modal-hd"><span class="ev-modal-time">${esc(timeText)}</span><span class="ev-imp ${imp.cls}" title="${esc(imp.whyText || imp.label)}">${esc(imp.label)}</span>`
    + (row.mine ? '<span class="ev-mine-tag">跟我有关</span>' : '')
    + (row.usability && row.usability !== 'U0' ? `<span class="ev-ubadge ${use.cls}">${esc(use.label)}</span>` : '')
    + `<span class="ev-src-tag" title="${esc(src.title)}">${src.levelLabel ? `<span class="ev-lv-tag">${esc(src.levelLabel)}</span>` : ''}<span>${esc(src.label)}</span></span></div>`
    + `<div class="ev-modal-title">${esc(titleShow)}</div><div class="ev-modal-body">${esc(cleanBody || titleShow)}</div>`
    + modalMembersHtml(members, row.group_sources) + stockCapsulesHtml(row)
    + `<div class="ev-modal-foot"><span>${esc(detailWhy || src.title)}</span>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">查看原文 ↗</a>` : ''}</div></article></div>`;
}

const stateCard = (title, desc, acts = '') =>
  `<div class="ev-state-card pv-card card"><div class="ev-state-title">${title}</div><div class="ev-state-desc">${esc(desc)}</div>${acts ? `<div class="ev-state-acts">${acts}</div>` : ''}</div>`;

export function newsFeedHtml(newsState) {
  const s = newsState || {};
  const rows = Array.isArray(s.rows) ? s.rows : [];
  if (s.error && !rows.length) {
    return stateCard('今日快讯暂不可用', errText(s.error),
      '<button type="button" class="ev-btn is-primary" data-news-act="refresh">重试拉取</button><button type="button" class="ev-btn" data-news-act="goto-timeline">切到事件时间轴</button>');
  }
  if (s.loading && !rows.length) return stateCard('正在读取今日快讯…', '只读接入 /api/p/news/meta 与 /api/p/news/list');
  if (!rows.length) {
    const focus = (s.meta || {}).focus || {};
    const desc = s.q ? `没有匹配关键词「${s.q}」的快讯。`
      : (s.view === 'mine' && s.meta && focus.ok === false) ? `关注池不可用（${focus.reason || 'focus_levels.json 缺失'}），暂无法筛选「跟我有关」。`
        : (EMPTY_MSG[s.view] || '当前视图暂无快讯。');
    const allCnt = Number(((s.meta || {}).counts || {}).all || 0);
    return stateCard('暂无匹配的今日快讯', desc,
      (s.q ? '<button type="button" class="ev-btn is-primary" data-news-act="clear-q">清空关键词</button>' : '')
      + (s.view !== 'all' && allCnt > 0 ? `<button type="button" class="ev-btn is-primary" data-news-act="reset-view">查看全部快讯 (${allCnt})</button>` : '')
      + '<button type="button" class="ev-btn" data-news-act="goto-timeline">查看事件时间轴</button>');
  }
  const activeUid = s.modalRow ? String(s.modalRow.uid || '') : '';
  const total = Number(s.total || rows.length);
  const left = Math.max(0, total - rows.length);
  return (s.error ? `<div class="ev-warn">后台刷新失败（已保留上次快讯）：${esc(errText(s.error))}</div>` : '')
    + `<div class="ev-nrail">${rows.map((r) => newsCardHtml(r, activeUid)).join('')}</div>`
    + (left > 0 ? `<div class="ev-more-wrap"><button type="button" class="ev-btn is-primary" data-news-act="more"${s.loading ? ' disabled' : ''}>加载更多（还有 ${left} 条 / 共 ${total} 条）</button></div>` : '');
}

const collectPool = (nodes) => {
  const pool = [];
  const seen = Object.create(null);
  for (const el of nodes) {
    const c = normalizeStockCode(el.getAttribute('data-open-kline') || '');
    if (!isPlayableCode(c) || seen[c]) continue;
    seen[c] = 1;
    pool.push({ code: c, name: el.getAttribute('data-open-name') || c });
  }
  return pool;
};

export function syncNewsKlineLists(container) {
  if (!container || !container.querySelectorAll) return;
  const globalPool = collectPool(container.querySelectorAll('[data-open-kline]'));
  for (const card of container.querySelectorAll('.ev-ncard, .ev-modal-card')) {
    const nodes = card.querySelectorAll('[data-open-kline]');
    if (!nodes.length) continue;
    const localPool = collectPool(nodes);
    const list = localPool.length >= 2 ? localPool : (globalPool.length >= 2 ? globalPool : null);
    for (const n of nodes) n._klineList = list;
  }
}
