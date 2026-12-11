// 仪表盘 · 持仓 / 活跃委托 / 历史成交 分页工作台（纯函数，import 期零 DOM 依赖）。
import {
  esc, finiteOrNull, num, pct, signCls, normalizeStockCode,
} from './hero.js';

export const PAGE_SIZE = 15;
export const TABS = [
  { key: 'positions', label: '持仓' },
  { key: 'active', label: '活跃委托' },
  { key: 'history', label: '历史成交' },
];
export const POS_HEADS = ['标的', '持仓 / 可用', '成本 / 现价', '累计盈亏', '当日盈亏', '市值 / 仓位', '止损 / 防线'];

export function bookOf(d) {
  if (!d || d.__error || d.ok === false) return { active: [], history: [], hist_total: 0 };
  const b = d.book || {};
  return {
    active: Array.isArray(b.active) ? b.active : [],
    history: Array.isArray(b.history) ? b.history : [],
    hist_total: b.hist_total == null ? null : b.hist_total,
    hist_max: b.hist_max,
  };
}

export function buildPositionPool(ledger) {
  const ps = (ledger && !ledger.__error && ledger.ok !== false && Array.isArray(ledger.positions))
    ? ledger.positions : [];
  const out = [];
  const seen = Object.create(null);
  for (let i = 0; i < ps.length; i++) {
    const p = ps[i] || {};
    const norm = normalizeStockCode(p.code || p.ts_code || '');
    if (!norm || /\.TI$/i.test(norm) || seen[norm]) continue;
    seen[norm] = 1;
    out.push({ code: norm, name: String(p.name || norm) });
  }
  return out;
}

export function buildDefenseMap(gates, ledger) {
  const map = Object.create(null);
  const put = (rawCode, info) => {
    const norm = normalizeStockCode(rawCode);
    if (!norm) return;
    const c6 = norm.split('.')[0];
    if (!map[norm]) map[norm] = info;
    if (c6 && !map[c6]) map[c6] = info;
  };
  const g2 = gates && gates.gate2;
  const items = (g2 && Array.isArray(g2.items)) ? g2.items : [];
  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    if (!it || !it.ts_code) continue;
    put(it.ts_code, {
      kind: 'gate',
      stopPrice: finiteOrNull(it.stop_price),
      distancePct: finiteOrNull(it.distance_pct),
      state: it.state || 'UNKNOWN',
      label: '止损线',
    });
  }
  const active = bookOf(ledger).active;
  for (let i = 0; i < active.length; i++) {
    const o = active[i];
    if (!o || o.kind !== 'cond' || !o.code) continue;
    const px = finiteOrNull(o.price);
    if (px === null || px <= 0) continue;
    put(o.code, {
      kind: 'cond',
      condPrice: px,
      condLabel: o.label || '条件单',
      state: o.expiring ? 'YELLOW' : 'GREEN',
    });
  }
  return map;
}

export function pnlBarHtml(pnlPct, scalePct) {
  const v = finiteOrNull(pnlPct);
  const scale = Math.max(10, finiteOrNull(scalePct) || 15);
  if (v === null || v === 0) {
    return '<div class="db-mbar" aria-hidden="true"><span class="db-mbar-axis"></span></div>';
  }
  const cls = v > 0 ? 'up' : 'down';
  const w = Math.max(4, Math.min(50, (Math.abs(v) / scale) * 50));
  return '<div class="db-mbar" aria-hidden="true"><span class="db-mbar-axis"></span>'
    + '<span class="db-mbar-fill ' + cls + '" style="width:' + w.toFixed(1) + '%"></span></div>';
}

export function defenseCapsuleHtml(pos, defInfo) {
  if (!defInfo) return '<span class="db-def-pill is-muted">未设防线</span>';
  if (defInfo.kind === 'gate' && defInfo.stopPrice !== null) {
    const st = defInfo.state || 'UNKNOWN';
    if (st === 'RED') {
      return '<span class="db-def-pill is-red" title="已触及武装止损线">触线 '
        + pct(defInfo.distancePct) + ' · ' + num(defInfo.stopPrice, 2) + '</span>';
    }
    if (st === 'YELLOW') {
      return '<span class="db-def-pill is-yellow" title="逼近武装止损线">逼近 '
        + pct(defInfo.distancePct) + ' · ' + num(defInfo.stopPrice, 2) + '</span>';
    }
    if (st === 'GREEN') {
      return '<span class="db-def-pill is-green" title="安全距离（现价 vs 止损线）">距线 '
        + pct(defInfo.distancePct) + ' · ' + num(defInfo.stopPrice, 2) + '</span>';
    }
    return '<span class="db-def-pill is-muted">防线 ' + num(defInfo.stopPrice, 2) + ' · 待价</span>';
  }
  if (defInfo.kind === 'cond' && defInfo.condPrice !== null) {
    const cur = finiteOrNull(pos && pos.price);
    const dist = (cur !== null && cur > 0) ? ((cur - defInfo.condPrice) / defInfo.condPrice * 100) : null;
    const pillCls = defInfo.state === 'YELLOW' ? 'is-yellow' : 'is-green';
    return '<span class="db-def-pill ' + pillCls + '" title="监控中条件单触发价">'
      + esc(defInfo.condLabel) + ' ' + num(defInfo.condPrice, 2)
      + (dist === null ? '' : ' · ' + pct(dist)) + '</span>';
  }
  return '<span class="db-def-pill is-muted">未设防线</span>';
}

export function paginateRows(items, page, pageSize) {
  const list = Array.isArray(items) ? items : [];
  const sz = Math.max(1, Number(pageSize) || PAGE_SIZE);
  const total = list.length;
  const totalPages = Math.max(1, Math.ceil(total / sz));
  const cur = Math.max(0, Math.min(Number(page) || 0, totalPages - 1));
  const start = cur * sz;
  return {
    slice: list.slice(start, start + sz),
    page: cur,
    totalPages,
    total,
  };
}

function pagerHtml(tabKey, pageInfo) {
  if (!pageInfo || pageInfo.totalPages <= 1) return '';
  return '<div class="db-pager">'
    + '<span>共 ' + pageInfo.total + ' 条 · 第 ' + (pageInfo.page + 1) + '/' + pageInfo.totalPages + ' 页</span>'
    + '<button type="button" class="db-pager-btn" data-page-tab="' + esc(tabKey) + '" data-page-dir="-1"'
    + (pageInfo.page <= 0 ? ' disabled' : '') + '>上一页</button>'
    + '<button type="button" class="db-pager-btn" data-page-tab="' + esc(tabKey) + '" data-page-dir="1"'
    + (pageInfo.page >= pageInfo.totalPages - 1 ? ' disabled' : '') + '>下一页</button>'
    + '</div>';
}

export function posHtml(ledger, gates, page) {
  const ps = (ledger && !ledger.__error && ledger.ok !== false && Array.isArray(ledger.positions))
    ? ledger.positions : [];
  if (!ps.length) return '<p class="muted">无持仓</p>';

  const defMap = buildDefenseMap(gates, ledger);
  let maxAbsPct = 10;
  for (let i = 0; i < ps.length; i++) {
    const v = Math.abs(finiteOrNull(ps[i] && ps[i].pnl_pct) || 0);
    if (v > maxAbsPct) maxAbsPct = v;
  }

  const pg = paginateRows(ps, page, PAGE_SIZE);
  const head = POS_HEADS.map((h, i) => '<th class="' + (i === 0 ? '' : 'n') + '">' + esc(h) + '</th>').join('');
  const rows = pg.slice.map((p) => {
    const normCode = normalizeStockCode(p.code);
    const defInfo = defMap[normCode] || defMap[String(p.code || '').split('.')[0]] || null;
    const stale = p.price_source === 'cost_fallback';
    const bought = finiteOrNull(p.bought_today) || 0;
    const sold = finiteOrNull(p.sold_today) || 0;
    const todayChip = (bought > 0 || sold > 0)
      ? '<span class="db-today-chip">' + (bought > 0 ? '买' + num(bought, 0) : '')
        + (bought > 0 && sold > 0 ? '/' : '') + (sold > 0 ? '卖' + num(sold, 0) : '') + '</span>'
      : '';
    const frozen = finiteOrNull(p.frozen_qty) || 0;
    const availLine = '可用 ' + num(p.available_qty, 0) + (frozen > 0 ? ' · 冻 ' + num(frozen, 0) : '');

    return '<tr>'
      + '<td><span class="lg-code" data-ctx="stock" data-code="' + esc(p.code) + '" data-name="' + esc(p.name)
      + '" data-open-kline="' + esc(p.code) + '" data-open-name="' + esc(p.name || p.code) + '">'
      + esc(p.name || p.code) + '<i>' + esc(String(p.code || '').slice(0, 6)) + '</i></span>' + todayChip + '</td>'
      + '<td class="n"><span>' + num(p.qty, 0) + '</span><span class="db-sub">' + availLine + '</span></td>'
      + '<td class="n"><span class="' + (stale ? 'muted' : '') + '" title="'
      + (stale ? '无实时行情，回退成本价' : '价源 ' + esc(p.price_source || '')) + '">' + num(p.price, 3)
      + (stale ? '<span class="src-tag">成本</span>' : '') + '</span>'
      + '<span class="db-sub">成本 ' + num(p.cost_price, 3) + '</span></td>'
      + '<td class="n"><div class="db-pnl-cell"><span class="' + signCls(p.pnl) + '">'
      + num(p.pnl) + ' · ' + pct(p.pnl_pct) + '</span>' + pnlBarHtml(p.pnl_pct, maxAbsPct) + '</div></td>'
      + '<td class="n"><span class="' + signCls(p.day_pnl) + '">'
      + (p.day_pnl == null ? '—' : num(p.day_pnl)) + '</span>'
      + '<span class="db-sub ' + signCls(p.day_pnl_pct) + '">' + pct(p.day_pnl_pct) + '</span></td>'
      + '<td class="n"><span>' + num(p.market_value) + '</span>'
      + '<span class="db-sub">' + (p.weight_pct == null ? '—' : num(p.weight_pct) + '%') + '</span></td>'
      + '<td class="n">' + defenseCapsuleHtml(p, defInfo) + '</td>'
      + '</tr>';
  });

  return '<div class="db-tbl-wrap"><table class="db-tbl"><thead><tr>' + head
    + '</tr></thead><tbody>' + rows.join('') + '</tbody></table></div>' + pagerHtml('positions', pg);
}

function bookRow(o) {
  const isCond = o.kind === 'cond';
  const tag = isCond ? '条件' : '委托';
  const dir = isCond
    ? esc(o.label || '条件')
    : '<b class="' + (o.side === 'BUY' ? 'up' : 'down') + '">' + (o.side === 'BUY' ? '买' : '卖') + '</b>';
  const active = o.raw_status === 'ACTIVE' || o.raw_status === 'REPORTED' || o.raw_status === 'PARTIAL';
  const extra = (isCond && o.raw_status === 'ACTIVE' && o.days_left != null)
    ? '<span class="px">剩' + esc(o.days_left) + '天' + (o.expiring ? '⚠' : '') + '</span>' : '';
  const btn = active
    ? '<button type="button" class="bk-mini" ' + (isCond
      ? 'data-ccancel="' + esc(o.id) + '" title="撤销模拟条件单"'
      : 'data-cancel="' + esc(o.id) + '" title="撤销模拟委托"')
      + '>撤</button>'
    : '';
  return '<div class="bk-fi"><i>' + esc(o.time || '') + '</i>'
    + '<span class="kd">' + tag + '</span>'
    + '<span class="nm"' + (o.code
      ? ' data-ctx="stock" data-code="' + esc(o.code) + '" data-name="' + esc(o.name || '')
        + '" data-open-kline="' + esc(o.code) + '" data-open-name="' + esc(o.name || '') + '"'
      : '') + '>' + esc(o.name || '') + '</span>'
    + '<span class="dr">' + dir + '</span>'
    + '<span class="px">' + (o.price > 0 ? num(o.price, 3) + '×' + num(o.qty, 0) : '×' + num(o.qty, 0)) + '</span>'
    + extra + '<span class="st">' + esc(o.status || '') + '</span>' + btn + '</div>';
}

export function bookActiveHtml(ledger, page) {
  const act = bookOf(ledger).active;
  if (!act.length) return '<p class="muted">无活跃单（挂单 + 监控中条件单）</p>';
  const pg = paginateRows(act, page, PAGE_SIZE);
  return '<div class="bk-flow">' + pg.slice.map(bookRow).join('') + '</div>' + pagerHtml('active', pg);
}

function tradeRowHtml(t) {
  const buy = String(t.side || '').toUpperCase() === 'BUY';
  return '<div class="bk-fi"><i>' + esc(t.time || '') + '</i>'
    + '<span class="kd">成交</span>'
    + '<span class="nm"' + (t.code
      ? ' data-ctx="stock" data-code="' + esc(t.code) + '" data-name="' + esc(t.name || '')
        + '" data-open-kline="' + esc(t.code) + '" data-open-name="' + esc(t.name || String(t.code || '').slice(0, 6)) + '"'
      : '') + '>' + esc(t.name || String(t.code || '').slice(0, 6)) + '</span>'
    + '<b class="dr ' + (buy ? 'up' : 'down') + '">' + (buy ? '买' : '卖') + '</b>'
    + '<span class="px">' + num(t.price, 3) + '×' + num(t.qty, 0) + '</span>'
    + '<span class="st">' + num(t.amount) + (t.fee == null ? '' : ' · 费' + num(t.fee)) + '</span></div>';
}

export function historyHtml(ledger, histSub, page) {
  const sub = histSub || 'all';
  const ts = (ledger && !ledger.__error && ledger.ok !== false && Array.isArray(ledger.trades)) ? ledger.trades : [];
  const bk = bookOf(ledger);
  const hist = bk.history;

  if (sub === 'trades') {
    if (!ts.length) return '<p class="muted">今日无成交</p>';
    const pg = paginateRows(ts, page, PAGE_SIZE);
    return '<div class="bk-flow">' + pg.slice.map(tradeRowHtml).join('') + '</div>' + pagerHtml('history', pg);
  }
  if (sub === 'orders') {
    if (!hist.length) return '<p class="muted">今日无流水</p>';
    const pg = paginateRows(hist, page, PAGE_SIZE);
    return '<div class="bk-flow">' + pg.slice.map(bookRow).join('') + '</div>' + pagerHtml('history', pg);
  }

  const tradesPart = ts.length
    ? '<div class="db-sec-hd"><b>今日成交</b><span>' + ts.length + ' 笔</span></div>'
      + '<div class="bk-flow">' + ts.slice(0, PAGE_SIZE).map(tradeRowHtml).join('') + '</div>'
    : '<div class="db-sec-hd"><b>今日成交</b><span>0 笔</span></div><p class="muted">今日无成交</p>';

  const histTotal = bk.hist_total == null ? hist.length : bk.hist_total;
  const ordersPart = hist.length
    ? '<div class="db-sec-hd"><b>委托 / 条件单流水</b><span>'
      + hist.length + (histTotal > hist.length ? '/' + histTotal : '') + ' 条</span></div>'
      + '<div class="bk-flow">' + hist.slice(0, PAGE_SIZE).map(bookRow).join('') + '</div>'
    : '<div class="db-sec-hd"><b>委托 / 条件单流水</b><span>0 条</span></div><p class="muted">今日无流水</p>';

  return tradesPart + ordersPart;
}

export function workbenchHeadHtml(ledger, state) {
  const activeTab = (state && state.activeTab) || 'positions';
  const histSub = (state && state.histSub) || 'all';
  const ps = (ledger && !ledger.__error && ledger.ok !== false && Array.isArray(ledger.positions))
    ? ledger.positions : [];
  const ts = (ledger && !ledger.__error && ledger.ok !== false && Array.isArray(ledger.trades))
    ? ledger.trades : [];
  const bk = bookOf(ledger);
  const counts = {
    positions: ps.length,
    active: bk.active.length,
    history: ts.length + bk.history.length,
  };

  const tabsHtml = '<div class="db-tabs" role="tablist" aria-label="交易工作台">'
    + TABS.map((t) => {
      const on = t.key === activeTab;
      return '<button type="button" class="db-tab' + (on ? ' active' : '') + '" role="tab"'
        + ' aria-selected="' + (on ? 'true' : 'false') + '" data-tab="' + esc(t.key) + '">'
        + esc(t.label) + '<span class="db-tab-cnt">' + counts[t.key] + '</span></button>';
    }).join('') + '</div>';

  const pool = buildPositionPool(ledger);
  let toolsHtml = '';
  if (activeTab === 'positions' && pool.length >= 2) {
    toolsHtml = '<button type="button" class="db-tool-btn" data-act="open-pool-compare"'
      + ' title="点击打开 K 线并把全部持仓股池透传到列表与并列对比">持仓股池并列 (' + pool.length + ')</button>';
  } else if (activeTab === 'history') {
    const subs = [['all', '全部'], ['trades', '今日成交'], ['orders', '委托流水']];
    toolsHtml = '<div class="db-seg" role="group" aria-label="历史筛选">'
      + subs.map(([k, lbl]) => '<button type="button" class="db-seg-btn' + (histSub === k ? ' active' : '')
        + '" data-hist-sub="' + esc(k) + '">' + esc(lbl) + '</button>').join('')
      + '</div>';
  }

  return tabsHtml + '<div class="db-wb-tools">' + toolsHtml + '</div>';
}

export function workbenchBodyHtml(ledger, gates, state) {
  const tab = (state && state.activeTab) || 'positions';
  const pages = (state && state.pages) || {};
  if (tab === 'active') return bookActiveHtml(ledger, pages.active || 0);
  if (tab === 'history') return historyHtml(ledger, (state && state.histSub) || 'all', pages.history || 0);
  return posHtml(ledger, gates, pages.positions || 0);
}
