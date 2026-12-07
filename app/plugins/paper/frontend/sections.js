// 模拟交易卡片 · 常量、格式化与段落渲染（从 frontend.js 拆出）

import { esc, code6, errText } from '/web/shared/format.js';
export { esc, code6, errText };

// 条件单九类（旧 kline_order.js:33-37 逐字）
export const COND_LABEL = {
  stop_loss: '止损卖出', take_profit: '止盈卖出', trailing_sell: '回落卖出',
  rebound_buy: '反弹买入', breakout_buy: '突破买入', time_order: '定时委托',
  breakeven_stop: '保本止损', ma5_break: '破五日线卖出', signal_buy: '信号买入',
};
// 每类提示文案（旧 38-48 逐字）
export const COND_HINT = {
  stop_loss: '现价跌到触发价 → 卖出',
  take_profit: '现价涨到触发价 → 卖出',
  trailing_sell: '自激活后最高价回落到幅度 → 卖出',
  rebound_buy: '自激活后最低价反弹到幅度 → 买入',
  breakout_buy: '现价涨到触发价 → 买入',
  time_order: '到点按设定方向委托',
  breakeven_stop: '浮盈达 1.5×ATR 后跌回成本 → 全部卖出（QMT 止损四层第①层）',
  ma5_break: '盘中破 MA5−0.3ATR 或 14:57 后破 MA5 → 卖出',
  signal_buy: '分钟 K 闭合命中信号 → 市价买入（同票当日有手工单则自动引擎让开）',
};
// 信号买入五档（旧 752-755 逐字）
export const SIGNALS = [
  ['BREAKOUT', '放量突破'], ['PULLBACK', '回踩不破'], ['VWAP_RECLAIM', '收复均价线'],
  ['HOOK_TURN', '钩头转向'], ['WEAK_TO_STRONG', '弱转强'],
];
export const SIGNAL_CN = { BREAKOUT: '放量突破', PULLBACK: '回踩不破', VWAP_RECLAIM: '收复均价线',
  HOOK_TURN: '钩头转向', WEAK_TO_STRONG: '弱转强' };
// 状态中文化（旧 49-53 + core 的 COND_ACTIVE）
export const STATUS_CN = { REPORTED: '挂单', PARTIAL: '部分成交', FILLED: '已成交', CANCELLED: '已撤',
  REJECTED: '已拒', ACTIVE: '监控中', TRIGGERED: '已触发', EXPIRED: '已过期', FAILED: '触发失败' };
// 数量快捷档（旧 593-594：1/4、1/3、1/2、全部）
export const QTY_QUICK = [['0.25', '1/4'], ['0.3333', '1/3'], ['0.5', '1/2'], ['1', '全部']];
// 有效期下拉（旧 705-706 逐字）
export const VALID_OPTS = [['0', '当日'], ['1', '1 天'], ['3', '3 天'], ['5', '5 天'],
  ['10', '10 天'], ['20', '20 天']];
export const ORDER_ACTIVE = ['REPORTED', 'PARTIAL'];
export const COND_TERMINAL = ['TRIGGERED', 'CANCELLED', 'EXPIRED', 'FAILED'];

export const isNum = (v) => v != null && v !== '' && isFinite(Number(v));
export const num = (v, d) => (isNum(v) ? Number(v).toFixed(d == null ? 2 : d) : '—');
export const money = (v) => (isNum(v)
  ? '¥' + Number(v).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
  : '—');
export const toNum = (v) => (isNum(v) ? Number(v) : null);
export const cn = (map, v) => (v == null || v === '' ? '—' : (map && map[v] !== undefined ? map[v] : String(v)));
export const pad2 = (n) => (n < 10 ? '0' + n : String(n));
export const hhmm = (ts) => {
  const s = String(ts == null ? '' : ts);
  return s.length >= 19 ? s.slice(11, 19) : (s || '—');
};
export const day8 = (v) => {
  const s = String(v == null ? '' : v).replace(/\D/g, '');
  return s.length === 8 ? s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8) : (s || '—');
};
export const clampLot = (n) => {
  const i = Math.floor(Number(n) || 0);
  return i >= 100 ? Math.floor(i / 100) * 100 : 0;
};
// 条件单触发参数文本（旧 kline_order.js:768-791 condCondText / condCondCore）
export function condTriggerText(c) {
  const t = (c && c.trigger) || {};
  const side = String((c && c.side) || '').toUpperCase();
  let s;
  if (c.type === 'time_order') s = (t.at || '—') + ' ' + (side === 'BUY' ? '买' : '卖');
  else if (c.type === 'trailing_sell' || c.type === 'rebound_buy') {
    s = (c.type === 'trailing_sell' ? '回落 ' : '反弹 ') + num(t.pct, 1) + '%';
  } else if (c.type === 'breakeven_stop') {
    s = '成本 ' + num(c.entry, 3) + ' · 缓冲 ' + num(c.buffer_atr, 2) + '×ATR';
  } else if (c.type === 'ma5_break') {
    s = '破 MA5−' + num(c.buffer_atr, 2) + '×ATR';
  } else if (c.type === 'signal_buy') {
    s = cn(SIGNAL_CN, c.signal);
  } else {
    s = (side === 'BUY' ? '≥ ' : (c.type === 'stop_loss' ? '≤ ' : '≥ ')) + num(t.price, 3);
  }
  if (c.t1_locked) s += ' · T+1待解锁';
  if (c.valid_until && c.long_term && c.days_left != null) s += ' · 剩' + c.days_left + '天';
  if (c.days_left != null && c.days_left <= 3) s += ' ⚠即将到期';
  return s;
}


export const secHtml = (title, count, body) =>
  '<div class="pp-sec-hd"><b>' + esc(title) + '</b>'
  + (count == null ? '' : '<span class="pp-sec-n">' + esc(count) + '</span>')
  + '</div>' + body;


export function ordersHtml(S) {
  const L = S.list || {};
  if (L.__error) return '<p class="pp-err">委托读取失败：' + esc(L.__error) + '</p>';
  const orders = L.orders || [];
  if (!orders.length) return '<p class="pp-muted">当日暂无委托</p>';
  const heads = ['时间', '代码 / 名称', '方向', '数量', '价格', '状态', '来源', '操作'];
  const body = orders.slice(0, 50).map((o) => {
    const st = String(o.status || '');
    const side = String(o.side || '').toUpperCase();
    const active = ORDER_ACTIVE.indexOf(st) >= 0;
    const oid = o.paper_order_id || o.order_id || '';
    const px = o.limit_price != null ? num(o.limit_price, 3)
      : (o.filled_price != null ? num(o.filled_price, 3) : '—');
    return '<tr>'
      + '<td>' + esc(hhmm(o.created_at)) + '</td>'
      + '<td data-open-kline="' + esc(o.ts_code || '') + '" data-open-name="' + esc(o.name || '') + '">'
      + esc(o.name || code6(o.ts_code)) + '<span class="pp-code">'
      + esc(code6(o.ts_code)) + '</span></td>'
      + '<td class="' + (side === 'BUY' ? 'up' : 'down') + '">'
      + (side === 'BUY' ? '买' : '卖') + '</td>'
      + '<td class="n">' + num(o.qty, 0)
      + (o.filled_qty ? '<span class="pp-code">成' + num(o.filled_qty, 0) + '</span>' : '') + '</td>'
      + '<td class="n">' + px + '</td>'
      + '<td>' + esc(cn(STATUS_CN, st)) + '</td>'
      + '<td>' + esc(o.source || '—') + '</td>'
      + '<td>' + (active && oid
        ? '<button type="button" class="pp-btn" data-cancel-order="' + esc(oid) + '">撤单</button>'
        : '<span class="pp-muted">—</span>') + '</td>'
      + '</tr>';
  }).join('');
  return '<table class="pp-tbl"><thead><tr>'
    + heads.map((h, i) => '<th' + (i === 3 || i === 4 ? ' class="n"' : '') + '>' + esc(h) + '</th>').join('')
    + '</tr></thead><tbody>' + body + '</tbody></table>';
}

export function condsHtml(S) {
  const L = S.list || {};
  if (L.__error) return '<p class="pp-err">条件单读取失败：' + esc(L.__error) + '</p>';
  const all = L.conditions || [];
  if (!all.length) return '<p class="pp-muted">暂无条件单</p>';
  // 监控中（ACTIVE）排前面：旧版条件单页只列 ACTIVE，本卡把终态也留档但要让人先看到在场单
  const conds = all.slice().sort((a, b) => {
    const ra = String(a.status) === 'ACTIVE' ? 0 : 1;
    const rb = String(b.status) === 'ACTIVE' ? 0 : 1;
    if (ra !== rb) return ra - rb;
    return String(b.created_at || '').localeCompare(String(a.created_at || ''));
  });
  const heads = ['类型', '代码 / 名称', '触发参数', '数量', '状态', '有效期', '操作'];
  const body = conds.slice(0, 50).map((c) => {
    const st = String(c.status || '');
    const active = st === 'ACTIVE';
    return '<tr>'
      + '<td>' + esc(c.label || cn(COND_LABEL, c.type)) + '</td>'
      + '<td data-open-kline="' + esc(c.code || '') + '" data-open-name="' + esc(c.name || '') + '">'
      + esc(c.name || code6(c.code)) + '<span class="pp-code">'
      + esc(code6(c.code)) + '</span></td>'
      + '<td>' + esc(condTriggerText(c)) + '</td>'
      + '<td class="n">' + num(c.qty, 0) + '</td>'
      + '<td>' + esc(cn(STATUS_CN, st)) + '</td>'
      + '<td>' + esc(day8(c.valid_until)) + '</td>'
      + '<td>' + (active && c.cond_id
        ? '<button type="button" class="pp-btn" data-cancel-cond="' + esc(c.cond_id) + '">撤单</button>'
        : '<span class="pp-muted">—</span>') + '</td>'
      + '</tr>';
  }).join('');
  return '<table class="pp-tbl"><thead><tr>'
    + heads.map((h, i) => '<th' + (i === 3 ? ' class="n"' : '') + '>' + esc(h) + '</th>').join('')
    + '</tr></thead><tbody>' + body + '</tbody></table>';
}

export function feedHtml(F) {
  if (!F) return '<span class="pp-badge">行情诊断读取中…</span>';
  if (F.__error) return '<span class="pp-badge warn">行情诊断不可用：' + esc(F.__error) + '</span>';
  const connected = F.connected === true;
  return '<span class="pp-badge ' + (connected ? 'ok' : 'warn') + '">'
    + (connected ? '行情已连' : '行情未连') + '</span>'
    + '<span class="pp-feed-t">state=' + esc(F.state || '—')
    + ' · 订阅 ' + num(F.subscribed_count, 0) + ' 只 · tick ' + num(F.tick_count, 0)
    + (F.last_tick_at ? ' · 最后 tick ' + esc(F.last_tick_at) : '') + '</span>'
    + (connected ? ''
      : '<span class="pp-feed-note">行情源未启动属预期状态（不是故障）；无 tick 时条件单不会自动触发，'
        + '可点「立即评估」手动跑一轮。</span>')
    + (F.error ? '<span class="pp-feed-err">' + esc(F.error) + '</span>' : '');
}

