// 盘中卡 · 段落渲染与壳层辅助（从 frontend.js 拆出）

import { esc, num, pct, pp, clsIt as cls, code6, fmtAmount } from './format.js';

export const SESS_LOADING = '盘中会话 加载中…（/api/intraday.json）';

export function srcNoteText(refreshMs) {
  return '数据源：/api/panic（冰点·恐慌广度）· /api/amv_live.json（实时活跃市值）'
    + ' · /api/breadth_880.json（涨跌家数）· /api/p/intraday/summary（板块轨迹摘要，服务端已裁剪）'
    + ' · /api/sector_intraday.json?codes=（板块当日轨迹）'
    + ' · /api/intraday.json（实时行情 KPI / 会话行 / 成交额对比 / 审计明细：信号流水·判强判弱·环境系数'
    + '·盘中事件·通道B）· /api/sector_spark.json?level=INDEX（行情卡背景迷你线，与行情同一拍取）。'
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

// ---------------------------------------------------------------- AMV 实时摘要（旧端 5286-5325）
export function amvHtml(lv) {
  if (!lv) return '<p class="it-muted">实时活跃市值加载中…（/api/amv_live.json）</p>';
  const all = lv.all || {};
  const cov = lv.coverage || {};
  const idx = Array.isArray(lv.indices) ? lv.indices : [];
  const sec = lv.sectors || {};
  const staleWarn = lv.stale
    ? '<div class="it-warn">⚠ 陈旧：' + esc(lv.stale_reason || '闸门未过')
      + '（保留 ' + esc(lv.stale_since || '上轮') + ' 值）</div>'
    : '';
  const idxHtml = idx.length
    ? '<div class="it-idx">' + idx.map((r) => '<div class="it-idx-i"><span class="it-idx-n" title="'
      + esc(r.code || '') + '">' + esc(r.name || r.code || '—') + '</span>'
      + '<span class="it-idx-v ' + cls(r.amv_pct) + '">' + pct(r.amv_pct) + '</span></div>').join('')
      + '</div>'
    : '<p class="it-muted">无指数分项（amv_live.indices 为空）</p>';
  const sideList = (title, rows) => '<div><div class="it-amv-l">' + esc(title) + '</div>'
    + '<div class="it-list">' + ((rows || []).length
      ? rows.map((r) => '<div class="it-li"><span class="t">' + esc(r.name || r.code || '—') + '</span>'
        + '<span class="v ' + cls(r.amv_pct) + '">' + pct(r.amv_pct) + '</span></div>').join('')
      : '<div class="it-muted">—</div>')
    + '</div></div>';
  return staleWarn
    + '<div class="it-amv">'
    + '<div class="it-amv-main">'
    + '<div class="it-amv-l">沪深全A 活跃市值</div>'
    + '<div class="it-amv-v">' + fmtAmount(all.amv) + ' <span class="' + cls(all.amv_pct)
    + '" style="font-size:1rem">' + pct(all.amv_pct) + '</span></div>'
    + '<div class="it-amv-l">' + esc(lv.tick_date || lv.trade_date || '—') + ' @ ' + esc(lv.asof || '')
    + ' ｜ 覆盖 ' + num((cov.pct || 0) * 100, 1) + '%（' + esc(cov.denom_kind || '') + '）'
    + ' ｜ 单位校验 ' + num(lv.vol_unit_check, 3) + ' ｜ 口径 v9（amv_store）</div>'
    + idxHtml
    + '</div>'
    + '<div>'
    + '<div class="it-cols">'
    + sideList('板块领先（amv_pct）', sec.leaders)
    + sideList('板块落后（amv_pct）', sec.laggards)
    + '</div></div></div>';
}

// ---------------------------------------------------------------- 持仓实时状态（旧页 5318 `_amvHoldHtml`）
//
// 旧页它是独立一张卡（排在「板块与个股研究」与审计明细之间），不是 AMV 块的一部分。
// v2 之前把这张表并进了 AMV 卡，排版上少了一个块——现照旧页拆回来（任务书拍板 L6）。
// 表头逐字照旧页：标的 / 现价 / 成本 / 盈亏 / 距止损锚；空值一律「—」，不补零。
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

// ---------------------------------------------------------------- 广度 880（旧端 5162 _br880CardHtml）
export function breadthHtml(b) {
  if (!b) return '<p class="it-muted">涨跌家数加载中…（/api/breadth_880.json）</p>';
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

// ---------------------------------------------------------------- 板块轨迹摘要（服务端已裁，见 backend.py）
export function trackSpark(series) {
  const pts = (series || []).filter((x) => x && x.all != null);
  if (pts.length < 2) return '<p class="it-muted">当日全A 序列不足（需 ≥2 个采样点）</p>';
  const W = 300; const H = 60; const pad = 3;
  const vals = pts.map((x) => Number(x.all));
  let lo = Math.min(...vals); let hi = Math.max(...vals);
  if (hi <= lo) { hi = lo + 0.1; }
  const X = (i) => pad + (W - 2 * pad) * i / (pts.length - 1);
  const Y = (v) => H - pad - (v - lo) / (hi - lo) * (H - 2 * pad);
  const d = pts.map((x, i) => (i ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(x.all).toFixed(1)).join(' ');
  const zero = (lo < 0 && hi > 0)
    ? '<line x1="' + pad + '" y1="' + Y(0).toFixed(1) + '" x2="' + (W - pad) + '" y2="' + Y(0).toFixed(1)
      + '" stroke="var(--dim)" stroke-opacity="0.35" stroke-dasharray="3 3" stroke-width="1"/>'
    : '';
  return '<svg class="it-chart" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" role="img"'
    + ' aria-label="当日沪深全A 活跃市值涨幅轨迹（%），' + pts.length + ' 个采样点">'
    + zero
    + '<path d="' + d + '" fill="none" stroke="var(--accent)" stroke-width="1.6" vector-effect="non-scaling-stroke"/>'
    + '</svg>'
    + '<div class="it-src">' + esc(pts[0].t) + ' → ' + esc(pts[pts.length - 1].t) + ' ｜ 峰值 '
    + num(hi, 2) + '% ｜ 谷值 ' + num(lo, 2) + '%</div>';
}

export function trackTable(title, rows, pins) {
  if (!rows || !rows.length) return '<div><div class="it-amv-l">' + esc(title) + '</div><div class="it-muted">—</div></div>';
  return '<div><div class="it-amv-l">' + esc(title) + '</div>'
    + '<table class="it-tbl"><thead><tr><th>板块</th><th class="n">超额</th><th class="n">涨幅(等权)</th></tr></thead><tbody>'
    + rows.map((r) => '<tr class="it-row' + ((pins || []).indexOf(r.code) >= 0 ? ' it-on' : '')
      + '" data-code="' + esc(r.code) + '" data-name="' + esc(r.name) + '" title="点一行钉住/取消（钉住后在「盘中脉冲」看该板块当日轨迹）">'
      + '<td>' + esc(r.name) + '</td>'
      + '<td class="n ' + cls(r.rel) + '">' + pp(r.rel) + '</td>'
      + '<td class="n ' + cls(r.chg_e) + '">' + pct(r.chg_e) + '</td></tr>').join('')
    + '</tbody></table></div>';
}

export function trackHtml(s, pins) {
  if (!s) return '<p class="it-muted">板块轨迹加载中…（/api/p/intraday/summary）</p>';
  if (!s.ok) return '<p class="it-muted">板块轨迹暂不可用：' + esc(s.reason || s.detail || 'no data') + '</p>';
  return '<div class="it-track">'
    + '<div>'
    + '<div class="it-kv"><span>日期 <b>' + esc(s.date || '—') + '</b></span>'
    + '<span>末点 <b>' + esc(String(s.last_ts || '—').slice(11, 19) || '—') + '</b></span>'
    + '<span>采样 <b>' + num(s.snaps, 0) + '</b> 点</span>'
    + '<span>板块 <b>' + num(s.boards_total, 0) + '</b> 个</span></div>'
    + '<div class="it-kv" style="margin-top:4px">'
    + '<span>全A 起点 <b class="' + cls(s.first_all) + '">' + pct(s.first_all) + '</b></span>'
    + '<span>末值 <b class="' + cls(s.last_all) + '">' + pct(s.last_all) + '</b></span>'
    + '<span>日内变化 <b class="' + cls(s.all_delta) + '">' + pp(s.all_delta) + '</b></span>'
    + '<span>跑赢 <b>' + num(s.strong, 0) + '</b> / 跑输 <b>' + num(s.weak, 0) + '</b></span></div>'
    + '<div style="margin-top:6px">' + trackSpark(s.all_series) + '</div>'
    + '</div>'
    + '<div class="it-cols" style="margin-top:0">'
    + trackTable('领先板块（超额 = amv_pct − 全A）', s.leaders, pins)
    + trackTable('落后板块（超额 = amv_pct − 全A）', s.laggards, pins)
    + '</div></div>';
}

// ---------------------------------------------------------------- 盘中脉冲（旧端 6009 watchPaintLiveSector）
export function pulseCard(code, name, v, pinned) {
  const pts = (v && v.points) || [];
  const ap = pts.map((p) => p.amv_pct).filter((x) => x != null);
  const last = pts.length ? pts[pts.length - 1] : {};
  let chart = '<div class="it-pc-sub">无当日轨迹</div>';
  if (ap.length >= 2) {
    const W = 160; const H = 34; const pad = 2;
    let lo = Math.min(...ap); let hi = Math.max(...ap);
    if (hi <= lo) { hi = lo + 0.1; }
    const X = (i) => pad + (W - 2 * pad) * i / (ap.length - 1);
    const Y = (x) => H - pad - (x - lo) / (hi - lo) * (H - 2 * pad);
    const d = ap.map((x, i) => (i ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(x).toFixed(1)).join(' ');
    chart = '<svg class="it-chart" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" role="img"'
      + ' aria-label="' + esc(name) + ' 当日活跃市值涨幅轨迹">'
      + '<path d="' + d + '" fill="none" stroke="' + (ap[ap.length - 1] >= 0 ? 'var(--up)' : 'var(--down)')
      + '" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg>'
      + '<div class="it-pc-sub">' + esc(pts[0].t) + '→' + esc(pts[pts.length - 1].t) + ' · '
      + ap.length + ' 点 · 区间 ' + num(lo, 2) + '~' + num(hi, 2) + '%</div>';
  }
  return '<div class="it-pc"><div class="it-pc-hd"><span class="it-pc-n" title="' + esc(code) + '">'
    + (pinned ? '★ ' : '') + esc(name) + '</span>'
    + '<span class="it-pc-v ' + cls(last.amv_pct) + '">' + pct(last.amv_pct) + '</span></div>'
    + chart
    + '<div class="it-pc-sub">涨幅 <span class="' + cls(last.change_pct) + '">' + pct(last.change_pct) + '</span></div>'
    + '</div>';
}

export function pulseHtml(codes, map, pins) {
  if (!codes || !codes.length) {
    return '<p class="it-muted">盘中脉冲待数据：板块轨迹摘要就绪后自动拉取（/api/sector_intraday.json?codes=）</p>';
  }
  const items = codes.map((c) => {
    const v = map && map[c];
    const name = (v && v.name) || c;
    return pulseCard(c, name, v, (pins || []).indexOf(c) >= 0);
  }).join('');
  const missing = codes.filter((c) => !(map && map[c] && map[c].ok)).length;
  return '<div class="it-pulse">' + items + '</div>'
    + (missing ? '<div class="it-src" style="margin-top:4px">' + missing + ' 个板块无当日轨迹（如实留空，不补零）</div>' : '');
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
  const secPanic = div('it-sec');
  const secSector = div('it-sec');
  const secResearch = div('it-sec');
  const secQuotes = div('it-sec');
  const quotesBody = div('it-quotes-host');
  const secTurnover = div('it-sec');
  const turnoverBody = div('it-turnover-host');
  const secAudit = div('it-sec');
  const secHold = div('it-sec');
  const holdBody = div('it-hold-host');
  const secEvo = div('it-sec');
  const evoBody = div('evo-body');
  const split = div('it-split');
  const sectorBody = div('st-body');
  const sessLine = div('sess-line', SESS_LOADING);
  const src = div('it-src', srcNoteText(refreshMs));
  return {
    div, wrap, top, badgePanic, badgeAmv, sub, status, secPanic, secSector,
    secResearch, secQuotes, quotesBody, secTurnover, turnoverBody,
    secAudit, secHold, holdBody, secEvo, evoBody, split, sectorBody, sessLine, src,
  };
}
