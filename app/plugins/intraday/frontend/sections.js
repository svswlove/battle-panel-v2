// 盘中卡 · 段落渲染与壳层辅助（从 frontend.js 拆出）

import { esc, num, pct, clsIt as cls, code6, fmtAmount } from './format.js';

export function srcNoteText(refreshMs) {
  return '数据源：/api/p/kline/intraday/* & /api/p/kline/bars/*（A股核心指数分时与日K，零重算）'
    + ' · /api/p/intraday/global-indices（美日韩外盘联动）'
    + ' · /api/panic（冰点·恐慌广度）· /api/p/amv/live（实时活跃市值）'
    + ' · /api/p/thermometer/breadth_880（涨跌家数）· /api/p/intraday/summary（板块轨迹摘要）'
    + ' · /api/p/sector/track & /api/p/amv/research（日内演化与研究）'
    + ' · /api/p/intraday/penetration（多指数龙队穿透率）'
    + ' · /api/intraday.json（两市成交额与行情列表）· /api/p/sector/spark?level=INDEX。'
    + ' 全卡只读：不写生产文件、不下单。'
    + ' 刷新 ' + (refreshMs / 1000) + 's（页面不可见时暂停）。';
}

export function paintHeadState(S, PANIC_CLS, isCloseFrozen, setText) {
  const p = S.panic;
  if (p && p.ok) {
    const st = PANIC_CLS[p.state] || 'normal';
    S.el.badgePanic.className = 'it-badge ' + (st === 'ice' || st === 'cold' ? 'danger'
      : (st === 'hot' ? 'warn' : (st === 'warm' ? 'ok' : '')));
    S.el.badgePanic.textContent = '恐慌：' + num(p.value, 1) + ' ' + (p.state || '');
  } else {
    S.el.badgePanic.className = 'it-badge';
    S.el.badgePanic.textContent = '恐慌：—';
  }
  const lv = S.amv;
  if (lv && lv.all && lv.all.amv_pct != null) {
    S.el.badgeAmv.className = 'it-badge ' + (lv.stale ? 'warn' : '');
    S.el.badgeAmv.textContent = 'AMV：' + pct(lv.all.amv_pct) + (lv.stale ? ' ·陈旧' : '');
  } else {
    S.el.badgeAmv.className = 'it-badge';
    S.el.badgeAmv.textContent = 'AMV：—';
  }
  const bits = [];
  if (lv && lv.asof) bits.push('AMV ' + lv.asof);
  if (S.track && S.track.ok) bits.push('轨迹 ' + (S.track.date || '') + ' 末点 ' + (String(S.track.last_ts || '').slice(11, 16) || '—'));
  if (isCloseFrozen()) bits.push('收盘定格 · 手动刷新');
  setText(S.el.sub, bits.join(' ｜ '), 'sub');
}

export function holdHtml(lv) {
  const hold = (lv && Array.isArray(lv.holdings)) ? lv.holdings : [];
  if (!hold.length) return '<p class="it-muted">持仓实时状态加载中…（amv_live.json；只读展示）</p>';
  return '<table class="it-tbl"><thead><tr>'
    + ['标的', '现价', '成本', '盈亏', '距止损锚'].map((h, i) => '<th' + (i ? ' class="n"' : '') + '>'
      + esc(h) + '</th>').join('')
    + '</tr></thead><tbody>' + hold.map((h) => '<tr>'
      + '<td>' + esc(h.name || h.code || '—') + '<span class="it-code">' + esc(code6(h.code)) + '</span></td>'
      + '<td class="n">' + num(h.price, 3) + '</td>'
      + '<td class="n">' + (h.cost != null ? num(h.cost, 3) : '—') + '</td>'
      + '<td class="n ' + cls(h.pnl_pct) + '">' + (h.pnl_pct != null ? pct(h.pnl_pct) : '—') + '</td>'
      + '<td class="n ' + cls(h.dist_stop_pct) + '">' + (h.dist_stop_pct != null ? pct(h.dist_stop_pct) : '—') + '</td>'
      + '</tr>').join('') + '</tbody></table>';
}

export function breadthHtml(b) {
  if (!b) return '<p class="it-muted">涨跌家数加载中…（/api/p/thermometer/breadth_880）</p>';
  const t = b.today || {};
  const p = b.prev || {};
  const cell = (x, c) => '<span class="' + (c || '') + '">' + (x == null ? '—' : esc(x)) + '</span>';
  const amtT = t.amount != null ? fmtAmount(t.amount) : null;
  const amtP = p.amount != null ? fmtAmount(p.amount) : null;
  const totP = (p.up != null && p.down != null && p.flat != null) ? (p.up + p.down + p.flat) : null;
  const row = (lab, a, bb) => '<tr><td>' + esc(lab) + '</td><td class="n">' + a + '</td><td class="n">' + bb + '</td></tr>';
  return '<table class="it-tbl it-tbl-b"><thead><tr><th>项</th><th class="n">今日</th><th class="n">昨日</th></tr></thead><tbody>'
    + row('涨', cell(t.up, 'it-up'), cell(p.up, 'it-up'))
    + row('跌', cell(t.down, 'it-down'), cell(p.down, 'it-down'))
    + row('平', cell(t.flat), cell(p.flat))
    + row('涨停', cell(t.limit_up, 'it-up'), cell(p.limit_up, 'it-up'))
    + row('跌停', cell(t.limit_down, 'it-down'), cell(p.limit_down, 'it-down'))
    + row('成交额', cell(amtT), cell(amtP))
    + row('统计', cell(t.total), cell(totP))
    + '</tbody></table>'
    + '<div class="it-src" style="margin-top:4px">880005/880006（含北交所）@ ' + esc(t.date || '—')
    + ' ｜ 平＝总数−涨−跌 · 昨日←vipdoc .day（' + esc(p.date || '—') + '）</div>';
}

export function buildShell(refreshMs, onReload) {
  const div = (clsName, text) => {
    const d = document.createElement('div');
    if (clsName) d.className = clsName;
    if (text != null) d.textContent = text;
    return d;
  };
  const wrap = div('it-card');
  const top = div('it-top');
  const title = div('it-title', '盘中');
  const badgePanic = div('it-badge', '恐慌：—');
  const badgeAmv = div('it-badge', 'AMV：—');
  const sub = div('it-sub', '');
  const btnReload = document.createElement('button');
  btnReload.type = 'button';
  btnReload.className = 'it-btn';
  btnReload.textContent = '刷新';
  btnReload.addEventListener('click', onReload);
  top.append(title, badgePanic, badgeAmv, sub, btnReload);
  const status = div('it-err');
  status.hidden = true;
  const secHero = div('it-sec it-sec-hero');
  const heroHost = div('it-hero-host');
  secHero.appendChild(heroHost);
  const secPanic = div('it-sec');
  const secSector = div('it-sec');
  const secResearch = div('it-sec');
  const secQuotes = div('it-sec it-sec-matrix');
  const quotesBody = div('it-quotes-host');
  const secTurnover = div('it-sec');
  const turnoverBody = div('it-turnover-host');
  const secHold = div('it-sec');
  const holdBody = div('it-hold-host');
  const secEvo = div('it-sec');
  const evoBody = div('evo-body');
  const sectorBody = div('st-body');
  const secPenetration = div('it-sec it-sec-pen');
  const penetrationHost = div('it-pen-host');
  secPenetration.appendChild(penetrationHost);
  const workbenchHost = div('it-wb-host');
  const src = div('it-src', srcNoteText(refreshMs));
  return {
    div, wrap, top, badgePanic, badgeAmv, sub, status, secHero, heroHost, secPanic, secSector,
    secResearch, secQuotes, quotesBody, secTurnover, turnoverBody,
    secHold, holdBody, secEvo, evoBody, sectorBody, secPenetration, penetrationHost, workbenchHost, src,
  };
}
