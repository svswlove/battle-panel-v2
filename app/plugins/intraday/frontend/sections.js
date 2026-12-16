// 盘中卡 · 段落渲染与壳层辅助
import { esc, num, pct, clsIt as cls, code6, fmtAmount } from './format.js';

export const srcNoteText = (refreshMs) =>
  '数据源：/api/p/kline/intraday/* & /api/p/kline/bars/*（A股核心指数分时与日K，零重算）'
  + ' · /api/p/intraday/global-indices（美日韩外盘联动）· /api/panic（冰点·恐慌广度）'
  + ' · /api/p/amv/live（实时活跃市值）· /api/p/thermometer/breadth_880（涨跌家数）'
  + ' · /api/p/intraday/summary（板块轨迹摘要）· /api/p/sector/track & /api/p/amv/research（日内演化与研究）'
  + ' · /api/p/intraday/penetration（多指数龙队穿透率）· /api/intraday.json（两市成交额与行情列表）'
  + ' · /api/p/sector/spark?level=INDEX。 全卡只读：不写生产文件、不下单。 刷新 '
  + (refreshMs / 1000) + 's（页面不可见时暂停）。';

const BADGE_TONE = { ice: 'danger', cold: 'danger', hot: 'warn', warm: 'ok' };

export function paintHeadState(S, PANIC_CLS, isCloseFrozen, setText) {
  const p = S.panic, lv = S.amv;
  S.el.badgePanic.className = 'it-badge' + (p && p.ok && BADGE_TONE[PANIC_CLS[p.state]] ? ' ' + BADGE_TONE[PANIC_CLS[p.state]] : '');
  S.el.badgePanic.textContent = p && p.ok ? '恐慌：' + num(p.value, 1) + ' ' + (p.state || '') : '恐慌：—';
  const hasAmv = lv && lv.all && lv.all.amv_pct != null;
  S.el.badgeAmv.className = 'it-badge' + (hasAmv && lv.stale ? ' warn' : '');
  S.el.badgeAmv.textContent = hasAmv ? 'AMV：' + pct(lv.all.amv_pct) + (lv.stale ? ' ·陈旧' : '') : 'AMV：—';
  const bits = [];
  if (lv && lv.asof) bits.push('AMV ' + lv.asof);
  if (S.track && S.track.ok) bits.push('轨迹 ' + (S.track.date || '') + ' 末点 ' + (String(S.track.last_ts || '').slice(11, 16) || '—'));
  if (isCloseFrozen()) bits.push('收盘定格 · 手动刷新');
  setText(S.el.sub, bits.join(' ｜ '), 'sub');
}

export function holdHtml(lv) {
  const hold = (lv && Array.isArray(lv.holdings)) ? lv.holdings : [];
  if (!hold.length) return '<p class="it-muted">持仓实时状态加载中…（amv_live.json；只读展示）</p>';
  const th = ['标的', '现价', '成本', '盈亏', '距止损锚']
    .map((h, i) => '<th' + (i ? ' class="n"' : '') + '>' + esc(h) + '</th>').join('');
  const rows = hold.map((h) => '<tr><td>' + esc(h.name || h.code || '—')
    + '<span class="it-code">' + esc(code6(h.code)) + '</span></td>'
    + '<td class="n">' + num(h.price, 3) + '</td>'
    + '<td class="n">' + (h.cost != null ? num(h.cost, 3) : '—') + '</td>'
    + '<td class="n ' + cls(h.pnl_pct) + '">' + (h.pnl_pct != null ? pct(h.pnl_pct) : '—') + '</td>'
    + '<td class="n ' + cls(h.dist_stop_pct) + '">' + (h.dist_stop_pct != null ? pct(h.dist_stop_pct) : '—') + '</td></tr>').join('');
  return '<table class="it-tbl"><thead><tr>' + th + '</tr></thead><tbody>' + rows + '</tbody></table>';
}

export function breadthHtml(b) {
  if (!b) return '<p class="it-muted">涨跌家数加载中…（/api/p/thermometer/breadth_880）</p>';
  const t = b.today || {}, p = b.prev || {};
  const cell = (x, c) => '<span class="' + (c || '') + '">' + (x == null ? '—' : esc(x)) + '</span>';
  const totP = (p.up != null && p.down != null && p.flat != null) ? (p.up + p.down + p.flat) : null;
  const rows = [
    ['涨', t.up, p.up, 'it-up'], ['跌', t.down, p.down, 'it-down'], ['平', t.flat, p.flat],
    ['涨停', t.limit_up, p.limit_up, 'it-up'], ['跌停', t.limit_down, p.limit_down, 'it-down'],
    ['成交额', t.amount != null ? fmtAmount(t.amount) : null, p.amount != null ? fmtAmount(p.amount) : null],
    ['统计', t.total, totP],
  ].map(([lab, a, bb, c]) => '<tr><td>' + esc(lab) + '</td><td class="n">' + cell(a, c) + '</td><td class="n">' + cell(bb, c) + '</td></tr>').join('');
  return '<table class="it-tbl it-tbl-b"><thead><tr><th>项</th><th class="n">今日</th><th class="n">昨日</th></tr></thead><tbody>'
    + rows + '</tbody></table><div class="it-src" style="margin-top:4px">880005/880006（含北交所）@ '
    + esc(t.date || '—') + ' ｜ 平＝总数−涨−跌 · 昨日←vipdoc .day（' + esc(p.date || '—') + '）</div>';
}

export function buildShell(refreshMs, onReload) {
  const div = (clsName, text) => {
    const d = document.createElement('div');
    if (clsName) d.className = clsName;
    if (text != null) d.textContent = text;
    return d;
  };
  const wrap = div('it-card'), top = div('it-top'), title = div('it-title', '盘中');
  const badgePanic = div('it-badge', '恐慌：—'), badgeAmv = div('it-badge', 'AMV：—'), sub = div('it-sub', '');
  const btnReload = document.createElement('button');
  btnReload.type = 'button'; btnReload.className = 'it-btn'; btnReload.textContent = '刷新';
  btnReload.addEventListener('click', onReload);
  top.append(title, badgePanic, badgeAmv, sub, btnReload);
  const status = div('it-err'); status.hidden = true;
  const secHero = div('it-sec it-sec-hero'), heroHost = div('it-hero-host');
  secHero.appendChild(heroHost);
  const secPenetration = div('it-sec it-sec-pen'), penetrationHost = div('it-pen-host');
  secPenetration.appendChild(penetrationHost);
  return {
    div, wrap, top, badgePanic, badgeAmv, sub, status, secHero, heroHost,
    secPanic: div('it-sec'), secSector: div('it-sec'), secResearch: div('it-sec'),
    secQuotes: div('it-sec it-sec-matrix'), quotesBody: div('it-quotes-host'),
    secTurnover: div('it-sec'), turnoverBody: div('it-turnover-host'),
    secHold: div('it-sec'), holdBody: div('it-hold-host'),
    secEvo: div('it-sec'), evoBody: div('evo-body'), sectorBody: div('st-body'),
    secPenetration, penetrationHost, workbenchHost: div('it-wb-host'),
    src: div('it-src', srcNoteText(refreshMs)),
  };
}
