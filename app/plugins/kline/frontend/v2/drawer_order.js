/**
 * K线 v2 右侧检查器 · 嵌入式纸盘下单 Tab（买入 / 卖出 / 9类条件单 / 记录与预警）。
 * 纯 ESM，Node 可导入；零裸色值，保留 ko_lock/ko_qty_mode/ko_amount_last/ko_qty_last 持久化键。
 */

import { isGlobalIndex, isTiIndex } from './store.js?v=0.9.72';
import { isTradingHours } from './data_cache.js?v=0.9.72';

const isUnsupportedOrderCode = (c) => isTiIndex(c) || isGlobalIndex(c);

const POLL_MS = 4000;
const SCOPE = 'drawer_order';
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };

export const COND_LABEL = Object.freeze({
  stop_loss: '止损卖出', take_profit: '止盈卖出', trailing_sell: '回落卖出',
  rebound_buy: '反弹买入', breakout_buy: '突破买入', time_order: '定时委托',
  breakeven_stop: '保本止损', ma5_break: '破五日线卖出', signal_buy: '信号买入',
});
const COND_HINT = Object.freeze({
  stop_loss: '现价跌到触发价 → 卖出', take_profit: '现价涨到触发价 → 卖出',
  trailing_sell: '自激活后最高价回落到幅度 → 卖出', rebound_buy: '自激活后最低价反弹到幅度 → 买入',
  breakout_buy: '现价涨到触发价 → 买入', time_order: '到点按设定方向委托',
  breakeven_stop: '浮盈达 1.5×ATR 后跌回成本 → 全部卖出',
  ma5_break: '盘中破 MA5−0.3ATR 或 14:57 后破 MA5 → 卖出',
  signal_buy: '分钟 K 闭合命中信号 → 市价买入',
});
const SIGNALS = Object.freeze([['BREAKOUT', '放量突破'], ['PULLBACK', '回踩不破'], ['VWAP_RECLAIM', '收复均价线'], ['HOOK_TURN', '钩头转向'], ['WEAK_TO_STRONG', '弱转强']]);
const STATUS_CN = Object.freeze({ REPORTED: '挂单', PARTIAL: '部成', FILLED: '已成', CANCELLED: '已撤', REJECTED: '已拒', ACTIVE: '监控', TRIGGERED: '已触发', EXPIRED: '已过期', FAILED: '失败' });
const ALERT_KINDS = Object.freeze({ PRICE_BELOW: 1, PRICE_ABOVE: 1, LINE_BELOW: 1, MA_BELOW: 1 });
const LOCK_SVG = '<svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true"><path d="M8 10V7a4 4 0 0 1 8 0v3" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><rect x="4.5" y="10" width="15" height="10.5" rx="2.6" fill="currentColor"/></svg>';
const UNLOCK_SVG = '<svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true"><path d="M12 10V7a4 4 0 0 1 7 1.2" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><rect x="4.5" y="10" width="15" height="10.5" rx="2.6" fill="currentColor"/></svg>';

const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ESC_MAP[c]);
const fmt = (v, d = 2) => { const n = num(v); return n == null ? '—' : n.toFixed(d); };
const money = (v) => { const n = num(v); return n == null ? '—' : n.toLocaleString('zh-CN', { maximumFractionDigits: 0 }); };
export const clampLot = (n) => { const k = Math.floor(Number(n) || 0); return k >= 100 ? Math.floor(k / 100) * 100 : 0; };
export const estimateFee = (side, amt) => Math.max(0, Number(amt) || 0) * (side === 'sell' ? 0.00061 : 0.00011);
const lsGet = (k) => { try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; } catch (e) { return null; } };
const lsSet = (k, v) => { try { if (typeof localStorage !== 'undefined') localStorage.setItem(k, String(v)); } catch (e) { /* 忽略 */ } };
const loadLastAmt = () => { const v = Number(lsGet('ko_amount_last')) || 0; return v >= 1000 ? v : 10000; };
const loadLastQty = () => { const v = Number(lsGet('ko_qty_last')) || 0; return v > 0 ? Math.floor(v) : 0; };

function fetchJson(url, opt) {
  if (typeof fetch !== 'function') return Promise.reject(new Error('fetch unavailable'));
  return fetch(url, opt || { cache: 'no-store' }).then((r) => (r.ok ? r.json() : r.json().catch(() => ({})).then((j) => { throw j; })));
}
const postJson = (url, body) => fetchJson(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

function condSummary(c) {
  const t = (c && c.trigger) || {};
  let s = c.type === 'time_order' ? `${esc(t.at || '—')} ${c.side === 'BUY' ? '买' : '卖'}`
    : (c.type === 'trailing_sell' || c.type === 'rebound_buy') ? `${c.type === 'trailing_sell' ? '回落' : '反弹'} ${fmt(t.pct, 1)}%`
      : `${c.side === 'BUY' ? '≥ ' : (c.type === 'stop_loss' ? '≤ ' : '≥ ')}${fmt(t.price)}`;
  if (c && c.t1_locked) s += ' · T+1';
  if (c && c.valid_until && c.days_left != null && c.days_left <= 3) s += ' ⚠';
  return s;
}

const alertDesc = (a) => (a.kind === 'line'
  ? `跌破${a.tag || (a.line === 'yellow' ? '黄线' : (a.line === 'white' ? '白线' : a.line))}（动态）`
  : `${a.op === '>' ? '突破 ' : '跌破 '}${fmt(a.price)}`);

const segHtml = (act, items, cur) => `<span class="klv2-seg">${items.map(([v, lb]) => `<button type="button" class="klv2-seg-btn${cur === v ? ' is-on' : ''}" aria-pressed="${cur === v ? 'true' : 'false'}" data-act="${act}" data-v="${v}">${lb}</button>`).join('')}</span>`;
const condRowHtml = (c) => `<div class="klv2-ord-row"><span style="font-weight:600">${esc(COND_LABEL[c.type] || c.type)}</span><span class="klv2-rk" style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${condSummary(c)}</span><span>×${money(c.qty)}</span><button type="button" class="klv2-mini-btn" data-act="ccancel" data-id="${esc(c.cond_id)}">撤</button></div>`;

export function mountOrderDrawer(containerEl, store, dataCache, callbacks) {
  if (typeof document === 'undefined' || !containerEl) {
    return { refresh: () => Promise.resolve(null), prefill: () => {}, setExternalPrice: () => {}, unmount: () => {} };
  }
  const cbs = callbacks || {};
  const doc = containerEl.ownerDocument || document;
  const st = {
    tab: 'buy', condType: 'stop_loss', quote: null, account: null, orders: [], conds: [], alerts: [], metrics: null,
    pricePick: null, qtyMode: lsGet('ko_qty_mode') === 'amt' ? 'amt' : 'qty', lock: lsGet('ko_lock') === '1',
    orderType: 'limit', condOType: 'market', condSide: 'buy', condBuf: '0', condConf: '1',
    busy: false, msg: '', msgCls: '', seq: 0, timer: null, lastCode: '', autoPreviewed: false, unmounted: false,
  };

  const sGet = () => (store && store.get ? store.get() : {}) || {};
  const currentCode = () => String(sGet().code || '').trim().toUpperCase();
  const currentName = () => String(sGet().name || '');
  const isActive = () => { const s = sGet(); return !!(s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'order'); };
  const qEl = (k) => containerEl.querySelector(`[data-el="${k}"]`);
  const availCash = () => (st.account && num(st.account.available_cash)) || 0;
  const totalAsset = () => (st.account && num(st.account.total_asset)) || 0;
  const posOf = (code) => ((st.account && st.account.positions) || {})[code] || null;
  const posQty = (code) => { const p = posOf(code); return p ? (num(p.qty) || 0) : 0; };
  const availQty = (code) => { const p = posOf(code); if (!p) return 0; const a = num(p.available_qty); return a == null ? (num(p.qty) || 0) : a; };
  const priceNow = () => (st.quote && num(st.quote.last) != null ? Number(st.quote.last) : null);
  const levelPrice = (f) => { const q = st.quote || {}; return num({ last: q.last, bid1: q.bids && q.bids[0] && q.bids[0].price, ask1: q.asks && q.asks[0] && q.asks[0].price, limit_up: q.limit_up, limit_down: q.limit_down }[f]); };
  const emitPreview = (price, side, label) => { if (typeof cbs.onPreviewPrice === 'function') cbs.onPreviewPrice(price != null && Number.isFinite(Number(price)) && Number(price) > 0 ? Number(price) : null, price > 0 ? (side || st.tab) : null, price > 0 ? (label || '') : ''); };
  const clearPreview = () => { if (typeof cbs.onPreviewPrice === 'function') cbs.onPreviewPrice(null, null, ''); if (typeof cbs.onClearPreview === 'function') cbs.onClearPreview(); };
  const previewLabel = (side, px) => `${side === 'cond' ? (COND_LABEL[st.condType] || '条件') : (side === 'sell' ? '卖出' : '买入')} ${fmt(px)}`;
  const syncPreviewFromForm = () => {
    if (st.unmounted || !isActive() || isUnsupportedOrderCode(currentCode())) return false;
    if ((st.tab === 'buy' || st.tab === 'sell') && st.orderType === 'limit') {
      const p = num((qEl('price') || {}).value);
      if (p != null && p > 0) { emitPreview(p, st.tab, previewLabel(st.tab, p)); return true; }
    } else if (st.tab === 'cond') {
      const ct = num((qEl('ctrig') || {}).value);
      if (ct != null && ct > 0) { emitPreview(ct, 'cond', previewLabel('cond', ct)); return true; }
    }
    clearPreview();
    return false;
  };
  const setMsg = (txt, cls) => {
    st.msg = txt || ''; st.msgCls = cls || '';
    const el = qEl('msg'); if (el) { el.textContent = st.msg; el.className = 'klv2-rk' + (st.msgCls ? ' ' + st.msgCls : ''); }
    if (txt && typeof cbs.onToast === 'function') cbs.onToast(txt, cls === 'is-danger' ? 'err' : (cls === 'is-warn' ? 'warn' : 'ok'));
  };

  function infoText(side, px, qty, amt, pos, amtMode) {
    const fee = estimateFee(side, amt);
    const pct = totalAsset() ? (amt / totalAsset()) * 100 : 0;
    if (side === 'buy') {
      const tail = pct ? ` · 占比 ${pct.toFixed(1)}%` : '';
      return amtMode
        ? `≈ ${money(qty)} 股 · 金额 ¥${money(amt)} · 费 ≈¥${fee.toFixed(2)}${tail}`
        : `可买 ${money(px ? clampLot(availCash() / px) : 0)} 股 · 金额 ≈ ¥${money(amt)} · 费 ≈¥${fee.toFixed(2)}${tail}`;
    }
    return `持仓 ${pos ? money(pos.qty) : 0} 股 · 可卖 ${money(availQty(currentCode()))} 股 · 金额 ≈ ¥${money(amt)} · 费 ≈¥${fee.toFixed(2)}`;
  }

  function condCostHint() {
    if (st.condType === 'breakout_buy' || st.condType === 'rebound_buy' || st.condType === 'time_order') return '';
    const trig = num((qEl('ctrig') || {}).value);
    const cost = posOf(currentCode()) && num(posOf(currentCode()).cost_price);
    if (trig == null || !cost) return '';
    const qty = num((qEl('cqty') || {}).value) || 0;
    const pct = ((trig - cost) / cost) * 100; const pnl = (trig - cost) * qty;
    return `较成本 ${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%${qty ? ` · 预期 ${pnl >= 0 ? '+' : ''}${pnl.toFixed(2)} 元` : ''}`;
  }

  function condQtyHint() {
    const t = st.condType;
    if (t === 'breakout_buy' || t === 'rebound_buy' || t === 'signal_buy' || (t === 'time_order' && st.condSide === 'buy')) {
      return `可用资金 ¥${money(availCash())}`;
    }
    const held = posQty(currentCode()); const av = availQty(currentCode()); const lock = Math.max(0, held - av);
    return `持有 ${money(held)} 股 · 可卖 ${money(av)} 股${lock ? `（T+1锁 ${money(lock)} 股）` : ''}`;
  }

  function lineCondHint(t) {
    const m = st.metrics || {}; const atr = num(m.atr14); const ma5 = num(m.ma5);
    const cost = posOf(currentCode()) && num(posOf(currentCode()).cost_price);
    if (t === 'breakeven_stop') return !atr ? 'ATR14 缺失（需14根日线），暂不可设' : `成本 ${fmt(cost)} · ATR14 ${fmt(atr)} → 浮盈 ${fmt(atr * 1.5)} 后跌回成本卖`;
    return (ma5 == null || !atr) ? 'MA5 / ATR14 缺失，暂不可设' : `MA5 ${fmt(ma5)} · ATR14 ${fmt(atr)} → 盘中破 ${fmt(ma5 - 0.3 * atr)} / 14:57破MA5`;
  }

  function pendHtml(code) {
    const pend = st.orders.filter((o) => o.ts_code === code && (o.status === 'REPORTED' || o.status === 'PARTIAL'));
    if (!pend.length) return '';
    const o = pend[0]; const rem = Math.max(0, (num(o.qty) || 0) - (num(o.filled_qty) || 0));
    return `<div class="klv2-ord-pend"><span style="flex:1">挂单 ${pend.length} 笔 · ${fmt(o.limit_price)} ×${money(rem)}</span><button type="button" class="klv2-mini-btn" data-act="ocancel" data-id="${esc(o.paper_order_id)}">撤单</button></div>`;
  }

  function condMineHtml(code) {
    const mine = st.conds.filter((c) => c.code === code && c.status === 'ACTIVE');
    return `<div class="klv2-rsec-hd"><span>本票监控中 · ${mine.length} 条</span></div>${!mine.length ? '<div class="klv2-empty">暂无活跃条件单</div>' : mine.map(condRowHtml).join('')}`;
  }

  function orderFormHtml(side, code) {
    const q = st.quote || {}; const isBuy = side === 'buy'; const px = priceNow();
    const useAmt = isBuy && st.qtyMode === 'amt'; const locked = isBuy && st.lock;
    let qty = isBuy ? 100 : Math.min(100, availQty(code));
    if (isBuy && px && availCash() < px * 100) qty = 0;
    const amtVal = loadLastAmt();
    if (locked && !useAmt && loadLastQty() > 0) qty = loadLastQty();
    const val = useAmt ? amtVal : qty;
    const estAmt = px ? px * (useAmt ? clampLot(amtVal / px) : qty) : 0;
    const frozen = num(st.account && st.account.frozen_cash);
    const chip = (f, lb) => `<button type="button" class="klv2-chip-btn${st.pricePick === f ? ' is-on' : ''}" data-act="fill" data-f="${f}">${lb}</button>`;
    const rq = (r, lb) => `<button type="button" class="klv2-chip-btn" data-act="rq" data-r="${r}"${locked ? ' disabled' : ''}>${lb}</button>`;
    return `<div class="klv2-rsec" style="gap:4px">`
      + `<div class="klv2-rkv"><span class="klv2-rk">纸盘可用</span><span class="klv2-rv" data-el="cash">¥${money(availCash())}${frozen > 0 ? ` <span class="klv2-rk">(冻¥${money(frozen)})</span>` : ''}</span></div>`
      + `<div class="klv2-rkv"><span class="klv2-rk">持仓/涨跌停</span><span class="klv2-rv" data-el="limits">${money(posQty(code))}股 · <span class="is-up">${fmt(q.limit_up)}</span>/<span class="is-down">${fmt(q.limit_down)}</span></span></div></div>`
      + `<div class="klv2-field"><label>价格</label><button type="button" class="klv2-step-btn" data-act="step" data-d="-0.01">−</button>`
      + `<input class="klv2-input" data-el="price" type="number" step="0.01" value="${px != null ? fmt(px) : ''}" placeholder="委托价">`
      + `<button type="button" class="klv2-step-btn" data-act="step" data-d="0.01">+</button></div>`
      + `<div class="klv2-chips" data-el="chips">${chip('last', '现价')}${chip('bid1', '买一')}${chip('ask1', '卖一')}${chip('limit_up', '涨停')}${chip('limit_down', '跌停')}</div>`
      + (isBuy ? `<div class="klv2-field"><label>模式</label>${segHtml('qmode', [['qty', '按数量'], ['amt', '按金额']], st.qtyMode)}`
        + `<button type="button" class="klv2-lock-btn${locked ? ' is-on' : ''}" data-act="lock" title="${locked ? '已锁定，点此解锁' : '锁定数量/金额'}">${locked ? LOCK_SVG : UNLOCK_SVG}</button></div>` : '')
      + `<div class="klv2-field"><label>${useAmt ? '金额' : '数量'}</label><input class="klv2-input" data-el="qty" type="number" step="${useAmt ? '500' : '100'}" value="${val || ''}"${locked ? ' readonly' : ''}><span class="klv2-rk">${useAmt ? '元' : '股'}</span></div>`
      + `<div class="klv2-chips">${rq('0.25', '1/4')}${rq('0.3333', '1/3')}${rq('0.5', '1/2')}${rq('1', '全仓')}</div>`
      + `<div class="klv2-rk" data-el="info">${infoText(side, px || 0, useAmt ? clampLot(amtVal / (px || 1)) : qty, useAmt ? amtVal : estAmt, posOf(code), useAmt)}</div>`
      + `<div class="klv2-field"><label>类型</label>${segHtml('otype', [['limit', '限价'], ['market', '市价']], st.orderType)}</div>`
      + `<button type="button" class="klv2-submit ${isBuy ? 'is-buy' : 'is-sell'}" data-act="submit">${isBuy ? '确认买入' : '确认卖出'}</button>`
      + `<div data-el="pend">${pendHtml(code)}</div>`;
  }

  function condFormHtml(code) {
    const q = st.quote || {}; const t = st.condType; const px = priceNow();
    let mid = '';
    if (t === 'time_order') {
      mid = `<div class="klv2-field"><label>时间</label><input class="klv2-input" data-el="cat" type="time" value="14:55"></div><div class="klv2-field"><label>方向</label>${segHtml('cside', [['buy', '买入'], ['sell', '卖出']], st.condSide)}</div>`;
    } else if (t === 'trailing_sell' || t === 'rebound_buy') {
      mid = '<div class="klv2-field"><label>幅度</label><input class="klv2-input" data-el="cpct" type="number" step="0.1" value="1.5"><span class="klv2-rk">%</span></div>';
    } else if (t === 'signal_buy') {
      mid = `<div class="klv2-field"><label>信号</label><select class="klv2-select" data-el="csig">${SIGNALS.map(([k, lb]) => `<option value="${k}">${lb}</option>`).join('')}</select></div>`;
    } else if (t === 'breakeven_stop' || t === 'ma5_break') {
      mid = `<div class="klv2-rk" data-el="cline">${esc(lineCondHint(t))}</div>`;
    } else {
      const defT = px ? (t === 'stop_loss' ? px * 0.98 : (t === 'take_profit' ? px * 1.02 : px * 1.01)) : null;
      mid = `<div class="klv2-field"><label>触发价</label><input class="klv2-input" data-el="ctrig" type="number" step="0.01" value="${defT != null ? fmt(defT) : ''}"><span class="klv2-rk">元</span></div>`
        + `<div class="klv2-rk" data-el="ccost">${esc(condCostHint())}</div>`
        + `<div class="klv2-field"><label>缓冲</label>${segHtml('cbuf', [['0', '无'], ['0.3', '0.3×ATR']], st.condBuf)}</div>`;
    }
    return `<div class="klv2-rkv"><span class="klv2-rk">现价/涨跌停</span><span class="klv2-rv" data-el="clive">${fmt(q.last)} · <span class="is-up">${fmt(q.limit_up)}</span>/<span class="is-down">${fmt(q.limit_down)}</span></span></div>`
      + `<div class="klv2-field"><label>类型</label><select class="klv2-select" data-el="ctype">${Object.keys(COND_LABEL).map((k) => `<option value="${k}"${k === t ? ' selected' : ''}>${COND_LABEL[k]}</option>`).join('')}</select></div>`
      + `<div class="klv2-rk">${esc(COND_HINT[t] || '')}</div>${mid}`
      + `<div class="klv2-field"><label>数量</label><input class="klv2-input" data-el="cqty" type="number" step="100" value="${availQty(code) || posQty(code) || 100}"><span class="klv2-rk">股</span></div>`
      + `<div class="klv2-rk" data-el="cqtyh">${esc(condQtyHint())}</div>`
      + `<div class="klv2-field"><label>委托</label>${segHtml('cotype', [['market', '市价'], ['limit', '限价']], st.condOType)}`
      + `<select class="klv2-select" data-el="cvalid" style="max-width:74px"><option value="0">当日</option><option value="1">1天</option><option value="3" selected>3天</option><option value="5">5天</option><option value="10">10天</option><option value="20">20天</option></select></div>`
      + `<div class="klv2-field"><label>确认</label>${segHtml('cconf', [['1', '1次'], ['2', '2次'], ['3', '3次']], st.condConf)}`
      + `<label style="flex:0 0 auto;display:inline-flex;align-items:center;gap:3px;margin-left:auto"><input type="checkbox" data-el="coco">OCO</label></div>`
      + `<button type="button" class="klv2-submit is-accent" data-act="csubmit">提交条件单</button>`
      + `<div class="klv2-rsec" data-el="cmine">${condMineHtml(code)}</div>`;
  }

  function recordsHtml(code) {
    const myOrd = st.orders.filter((o) => o.ts_code === code);
    const pend = myOrd.filter((o) => o.status === 'REPORTED' || o.status === 'PARTIAL');
    const ordRows = !myOrd.length ? '<div class="klv2-empty">暂无委托记录</div>' : myOrd.slice(0, 20).map((o) => {
      const can = o.status === 'REPORTED' || o.status === 'PARTIAL';
      return `<div class="klv2-ord-row"><span class="${o.side === 'BUY' ? 'is-up' : 'is-down'}" style="font-weight:700">${o.side === 'BUY' ? '买' : '卖'}</span>`
        + `<span>${fmt(o.limit_price)}</span><span>×${money(o.qty)}</span><span class="klv2-rk" style="margin-left:auto">${esc(STATUS_CN[o.status] || o.status)}</span>`
        + (can ? `<button type="button" class="klv2-mini-btn" data-act="ocancel" data-id="${esc(o.paper_order_id)}">撤</button>` : '') + '</div>';
    }).join('');
    const myConds = st.conds.filter((c) => c.code === code && c.status === 'ACTIVE');
    const condRows = !myConds.length ? '<div class="klv2-empty">暂无活跃条件单</div>' : myConds.map(condRowHtml).join('');
    const alertRows = !st.alerts.length ? '<div class="klv2-empty">暂无价格预警</div>' : st.alerts.map((a) => (
      `<div class="klv2-ord-row"><span style="flex:1">${esc(alertDesc(a))}</span><span class="klv2-rk">${a.enabled ? '启用' : '停用'}</span>`
      + `<button type="button" class="klv2-mini-btn" data-act="adel" data-dp="${esc(a.dp_id)}">删</button></div>`
    )).join('');
    return `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>本票委托 · ${myOrd.length} 笔</span>${pend.length ? `<button type="button" class="klv2-mini-btn" data-act="cancelall">全撤 ${pend.length}</button>` : ''}</div>${ordRows}</div>`
      + `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>本票条件单 · ${myConds.length} 条</span></div>${condRows}</div>`
      + `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>本票价格预警 · ${st.alerts.length} 条</span></div>${alertRows}</div>`;
  }

  function renderAll() {
    const code = currentCode();
    if (!code) { containerEl.innerHTML = '<div class="klv2-empty">未选择标的</div>'; return; }
    if (isTiIndex(code)) { containerEl.innerHTML = '<div class="klv2-empty">板块指数不支持纸盘下单</div>'; return; }
    if (isGlobalIndex(code)) { containerEl.innerHTML = '<div class="klv2-empty">外盘暂不支持 A 股纸盘下单</div>'; return; }
    const body = st.tab === 'cond' ? condFormHtml(code) : (st.tab === 'list' ? recordsHtml(code) : orderFormHtml(st.tab, code));
    containerEl.innerHTML = `<div class="klv2-rsec-hd">${segHtml('subtab', [['buy', '买入'], ['sell', '卖出'], ['cond', '条件单'], ['list', '记录']], st.tab)}<span class="klv2-tag mut">纸盘</span></div>`
      + `<div style="display:flex;flex-direction:column;gap:7px" data-el="body">${body}</div>`
      + `<div class="klv2-rk${st.msgCls ? ' ' + st.msgCls : ''}" data-el="msg">${esc(st.msg)}</div>`;
  }

  function syncLive() {
    const code = currentCode();
    if (!code || isUnsupportedOrderCode(code)) return;
    const q = st.quote || {};
    if (st.tab === 'buy' || st.tab === 'sell') {
      const pi = qEl('price'); const qi = qEl('qty');
      if (pi) {
        if (st.pricePick) { const lv = levelPrice(st.pricePick); if (lv != null) { pi.value = fmt(lv); pi.dataset.touched = '1'; } }
        else if (!pi.dataset.touched && q.last != null) pi.value = fmt(q.last);
      }
      const cashEl = qEl('cash'); const frz = num(st.account && st.account.frozen_cash);
      if (cashEl) cashEl.innerHTML = `¥${money(availCash())}${frz > 0 ? ` <span class="klv2-rk">(冻¥${money(frz)})</span>` : ''}`;
      const limEl = qEl('limits');
      if (limEl) limEl.innerHTML = `${money(posQty(code))}股 · <span class="is-up">${fmt(q.limit_up)}</span>/<span class="is-down">${fmt(q.limit_down)}</span>`;
      const infoEl = qEl('info');
      if (infoEl) {
        const p = num(pi && pi.value) || priceNow() || 0; const raw = num(qi && qi.value) || 0;
        const amtMode = st.tab === 'buy' && st.qtyMode === 'amt';
        const qy = amtMode ? clampLot(raw / (p || 1)) : raw;
        infoEl.textContent = infoText(st.tab, p, qy, amtMode ? raw : p * qy, posOf(code), amtMode);
      }
      const pendEl = qEl('pend'); if (pendEl) pendEl.innerHTML = pendHtml(code);
    } else if (st.tab === 'cond') {
      const cl = qEl('clive'); if (cl) cl.innerHTML = `${fmt(q.last)} · <span class="is-up">${fmt(q.limit_up)}</span>/<span class="is-down">${fmt(q.limit_down)}</span>`;
      const cc = qEl('ccost'); if (cc) cc.textContent = condCostHint();
      const qh = qEl('cqtyh'); if (qh) qh.textContent = condQtyHint();
      const ln = qEl('cline'); if (ln) ln.textContent = lineCondHint(st.condType);
      const cm = qEl('cmine'); if (cm) cm.innerHTML = condMineHtml(code);
    } else if (st.tab === 'list') {
      const body = qEl('body'); if (body) body.innerHTML = recordsHtml(code);
    }
  }

  function loadContext(force) {
    if (st.unmounted || !isActive()) return Promise.resolve(null);
    if (isReplayNow()) stopPoll();
    const code = currentCode();
    if (!code || isUnsupportedOrderCode(code)) { renderAll(); return Promise.resolve(null); }
    const my = ++st.seq;
    const qP = (dataCache && dataCache.getQuote5) ? dataCache.getQuote5(code, { force: !!force, scope: SCOPE }).catch(() => null) : Promise.resolve(null);
    return Promise.all([qP, fetchJson('/api/order/list').catch(() => null), fetchJson('/api/p/alert/alert/list').catch(() => null)]).then(([qData, listData, alertData]) => {
      if (st.unmounted || my !== st.seq || currentCode() !== code) return null;
      if (qData) st.quote = qData;
      if (listData) {
        st.account = listData.account || null;
        st.orders = Array.isArray(listData.orders) ? listData.orders : [];
        st.conds = Array.isArray(listData.conditions) ? listData.conditions : [];
        st.metrics = (listData.metrics && listData.metrics[code]) || null;
      }
      if (alertData) {
        st.alerts = (alertData.plans || []).filter((p) => p && p.code === code && ALERT_KINDS[p.kind]).map((p) => {
          const isLine = p.kind === 'LINE_BELOW' || p.kind === 'MA_BELOW';
          return { dp_id: p.dp_id, kind: isLine ? 'line' : 'price', line: p.line || (p.kind === 'MA_BELOW' ? 'ma5' : 'white'), tag: p.level_tag || '', op: p.op || '<', price: isLine ? null : Number(p.value), enabled: p.enabled !== false };
        });
      }
      if (!qEl('body')) renderAll(); else syncLive();
      if (!st.autoPreviewed) st.autoPreviewed = syncPreviewFromForm();
      if (typeof cbs.onDataChanged === 'function') cbs.onDataChanged({ orders: st.orders, conditions: st.conds, alerts: st.alerts, account: st.account });
      return { quote: st.quote, orders: st.orders, conditions: st.conds, alerts: st.alerts };
    });
  }

  function submitOrder() {
    if (st.busy) return;
    const code = currentCode(); const side = st.tab === 'sell' ? 'sell' : 'buy';
    const price = num((qEl('price') || {}).value); const raw = num((qEl('qty') || {}).value) || 0;
    const amtMode = side === 'buy' && st.qtyMode === 'amt';
    const qty = amtMode ? clampLot(raw / (price || 1)) : Math.floor(raw);
    if (!code) return setMsg('没有选中股票', 'is-danger');
    if (priceNow() == null) return setMsg('暂无实时行情，稍后再试', 'is-danger');
    if (st.orderType === 'limit' && !(price > 0)) return setMsg('限价单请填写有效价格', 'is-danger');
    if (qty <= 0) return setMsg(amtMode ? '金额不足一手' : '数量需大于 0', 'is-danger');
    if (side === 'buy' && qty % 100) return setMsg('买入需为 100 股整数倍', 'is-danger');
    if (side === 'sell' && qty > availQty(code)) return setMsg('超过持仓可卖数量', 'is-danger');
    if (side === 'buy' && price && price * qty > availCash() + 0.001) return setMsg('可用资金不足', 'is-danger');
    if (amtMode) lsSet('ko_amount_last', Math.round(raw)); else lsSet('ko_qty_last', qty);

    st.busy = true;
    const btn = containerEl.querySelector('[data-act="submit"]');
    if (btn) { btn.disabled = true; btn.textContent = '提交中…'; }
    postJson('/api/order/place', { code, side, qty, price: st.orderType === 'limit' ? price : null, order_type: st.orderType, name: currentName(), note: 'panel' })
      .then((r) => {
        const o = (r && r.order) || {}; const w = (r && r.warnings || []).join('；');
        setMsg(o.status === 'FILLED' ? `已成交 ${money(o.filled_qty)} 股 @ ${fmt(o.filled_price)}` : `已挂单${w ? ' · ' + w : ''}`, 'is-up');
        clearPreview(); loadContext(true);
      })
      .catch((e) => setMsg((e && (e.detail || e.message)) || '下单失败', 'is-danger'))
      .finally(() => { st.busy = false; if (btn) { btn.disabled = false; btn.textContent = side === 'buy' ? '确认买入' : '确认卖出'; } });
  }

  function submitCond() {
    if (st.busy) return;
    const code = currentCode(); const t = st.condType; const qty = Math.floor(num((qEl('cqty') || {}).value) || 0);
    if (!code) return setMsg('没有选中股票', 'is-danger');
    if (qty <= 0) return setMsg('数量需大于 0', 'is-danger');
    const payload = { code, type: t, qty, name: currentName(), order_type: st.condOType, confirm_count: Number(st.condConf || 1), note: 'panel' };
    const vd = Number((qEl('cvalid') || {}).value || 0);
    if (vd > 0) { const d = new Date(Date.now() + vd * 86400000); payload.valid_until = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`; }
    if (t === 'time_order') { payload.at = (qEl('cat') || {}).value || '14:55'; payload.side = st.condSide; }
    else if (t === 'signal_buy') payload.signal = (qEl('csig') || {}).value || 'BREAKOUT';
    else if (t === 'breakeven_stop' || t === 'ma5_break') payload.buffer_atr = 0.3;
    else {
      if (t === 'trailing_sell' || t === 'rebound_buy') payload.pct = num((qEl('cpct') || {}).value);
      else payload.trigger_price = num((qEl('ctrig') || {}).value);
      if (Number(st.condBuf) > 0) payload.buffer_atr = Number(st.condBuf);
    }
    if ((qEl('coco') || {}).checked) payload.group = `OCO-${code}-${Date.now()}`;
    st.busy = true;
    postJson('/api/condition/add', payload)
      .then((r) => { setMsg('条件单已挂 ' + ((r && r.condition && r.condition.cond_id) || ''), 'is-up'); clearPreview(); loadContext(true); })
      .catch((e) => setMsg((e && (e.detail || e.message)) || '条件单提交失败', 'is-danger'))
      .finally(() => { st.busy = false; });
  }

  const postCancel = (url, body, okTxt) => postJson(url, body)
    .then(() => { setMsg(okTxt, 'is-up'); loadContext(true); })
    .catch((e) => setMsg((e && (e.detail || e.message)) || '操作失败', 'is-danger'));

  function cancelAllForCode() {
    const code = currentCode();
    const pend = st.orders.filter((o) => o.ts_code === code && (o.status === 'REPORTED' || o.status === 'PARTIAL'));
    if (!pend.length) return;
    let done = 0; let fail = 0;
    pend.reduce((p, o) => p.then(() => postJson('/api/order/cancel', { order_id: o.paper_order_id }).then(() => { done += 1; }).catch(() => { fail += 1; })), Promise.resolve())
      .then(() => { setMsg(`已撤 ${done} 笔${fail ? `，失败 ${fail} 笔` : ''}`, fail ? 'is-danger' : 'is-up'); loadContext(true); });
  }

  const isReplayNow = () => {
    try {
      const w = doc.defaultView || (typeof window !== 'undefined' ? window : null);
      return !!(w && w.__v2SimShell && typeof w.__v2SimShell.isReplay === 'function' && w.__v2SimShell.isReplay());
    } catch (e) { return false; }
  };
  const stopPoll = () => { if (st.timer) { clearInterval(st.timer); st.timer = null; } };
  const startPoll = () => {
    if (isReplayNow()) { stopPoll(); return; }
    if (!isTradingHours()) { stopPoll(); return; }
    if (!st.timer && !st.unmounted) {
      st.timer = setInterval(() => {
        if (st.unmounted || isReplayNow() || !isTradingHours()) { stopPoll(); return; }
        if (!doc.hidden && isActive()) loadContext(false);
      }, POLL_MS);
    }
  };
  const setSegBtn = (btn) => { if (btn.parentElement) Array.from(btn.parentElement.querySelectorAll('.klv2-seg-btn')).forEach((b) => { b.classList.toggle('is-on', b === btn); b.setAttribute('aria-pressed', b === btn ? 'true' : 'false'); }); };
  const renderChipState = () => { const box = qEl('chips'); if (box) Array.from(box.querySelectorAll('[data-f]')).forEach((b) => b.classList.toggle('is-on', b.getAttribute('data-f') === st.pricePick)); };

  function onClick(ev) {
    const btn = ev.target && ev.target.closest ? ev.target.closest('[data-act]') : null;
    if (!btn || !containerEl.contains(btn)) return;
    const act = btn.getAttribute('data-act');
    if (act === 'subtab') { st.tab = btn.getAttribute('data-v') || 'buy'; st.msg = ''; st.pricePick = null; renderAll(); syncLive(); st.autoPreviewed = syncPreviewFromForm(); return; }
    if (act === 'step') {
      const pi = qEl('price'); if (!pi) return;
      const v = Math.max(0.01, (num(pi.value) || priceNow() || 0) + (num(btn.getAttribute('data-d')) || 0));
      pi.value = v.toFixed(2); pi.dataset.touched = '1'; st.pricePick = null; st.autoPreviewed = true; renderChipState(); syncLive();
      emitPreview(v, st.tab, previewLabel(st.tab, v)); return;
    }
    if (act === 'fill') {
      const f = btn.getAttribute('data-f'); const v = levelPrice(f); if (v == null) return;
      st.pricePick = f; st.autoPreviewed = true; const pi = qEl('price'); if (pi) { pi.value = fmt(v); pi.dataset.touched = '1'; }
      renderChipState(); syncLive(); emitPreview(v, st.tab, previewLabel(st.tab, v)); return;
    }
    if (act === 'qmode') {
      if (st.lock && st.tab === 'buy') return setMsg('已锁定，先解锁再切换', 'is-warn');
      st.qtyMode = btn.getAttribute('data-v') === 'amt' ? 'amt' : 'qty'; lsSet('ko_qty_mode', st.qtyMode); renderAll(); syncLive(); return;
    }
    if (act === 'lock') {
      const qi = qEl('qty');
      if (!st.lock && qi) { if (st.qtyMode === 'amt') lsSet('ko_amount_last', Math.round(num(qi.value) || 0)); else lsSet('ko_qty_last', Math.floor(num(qi.value) || 0)); }
      st.lock = !st.lock; lsSet('ko_lock', st.lock ? '1' : '0'); renderAll(); syncLive(); setMsg(st.lock ? '已锁定数量/金额' : '已解锁', 'is-up'); return;
    }
    if (act === 'rq') {
      if (st.lock && st.tab === 'buy') return setMsg('已锁定，先解锁再改', 'is-warn');
      const r = num(btn.getAttribute('data-r')) || 0; const qi = qEl('qty'); if (!qi) return;
      if (st.tab === 'buy' && st.qtyMode === 'amt') { const a = Math.floor(availCash() * r); qi.value = a > 0 ? a : 1000; lsSet('ko_amount_last', qi.value); syncLive(); return; }
      const p = num((qEl('price') || {}).value) || priceNow() || 0;
      const n = st.tab === 'buy' ? clampLot((availCash() / (p || 1)) * r) : (r >= 1 ? availQty(currentCode()) : Math.floor((availQty(currentCode()) * r) / 100) * 100);
      qi.value = n > 0 ? n : 100; lsSet('ko_qty_last', qi.value); syncLive(); return;
    }
    if (act === 'otype') { st.orderType = btn.getAttribute('data-v') || 'limit'; setSegBtn(btn); syncPreviewFromForm(); return; }
    if (act === 'cotype') { st.condOType = btn.getAttribute('data-v') || 'market'; setSegBtn(btn); return; }
    if (act === 'cside') { st.condSide = btn.getAttribute('data-v') || 'buy'; setSegBtn(btn); const qh = qEl('cqtyh'); if (qh) qh.textContent = condQtyHint(); return; }
    if (act === 'cbuf') { st.condBuf = btn.getAttribute('data-v') || '0'; setSegBtn(btn); return; }
    if (act === 'cconf') { st.condConf = btn.getAttribute('data-v') || '1'; setSegBtn(btn); return; }
    if (act === 'submit') submitOrder();
    else if (act === 'csubmit') submitCond();
    else if (act === 'ocancel') postCancel('/api/order/cancel', { order_id: btn.getAttribute('data-id') }, '已撤单');
    else if (act === 'ccancel') postCancel('/api/condition/cancel', { cond_id: btn.getAttribute('data-id') }, '已撤条件单');
    else if (act === 'adel') postCancel('/api/p/alert/alert/write', { action: 'remove', dp_id: btn.getAttribute('data-dp') }, '已删预警');
    else if (act === 'cancelall') cancelAllForCode();
  }

  function onInput(ev) {
    const el = ev.target; const role = el && el.getAttribute ? el.getAttribute('data-el') : '';
    if (role === 'price') {
      el.dataset.touched = '1'; st.pricePick = null; st.autoPreviewed = true; renderChipState(); syncLive();
      const v = num(el.value); emitPreview(v, st.tab, v > 0 ? previewLabel(st.tab, v) : '');
    } else if (role === 'qty') {
      el.dataset.touched = '1';
      if (!st.lock || st.tab !== 'buy') { const v = num(el.value); if (v > 0) lsSet(st.tab === 'buy' && st.qtyMode === 'amt' ? 'ko_amount_last' : 'ko_qty_last', Math.round(v)); }
      syncLive();
    } else if (role === 'ctrig') {
      st.autoPreviewed = true;
      const v = num(el.value); emitPreview(v, 'cond', v > 0 ? previewLabel('cond', v) : '');
      const cc = qEl('ccost'); if (cc) cc.textContent = condCostHint();
    } else if (role === 'cqty') {
      const cc = qEl('ccost'); if (cc) cc.textContent = condCostHint();
    }
  }

  const onChange = (ev) => { const el = ev.target; if (el && el.getAttribute && el.getAttribute('data-el') === 'ctype') { st.condType = el.value; renderAll(); syncLive(); syncPreviewFromForm(); } };
  const onKeyDown = (ev) => { if (ev.key === 'Enter' && ev.target && ev.target.tagName === 'INPUT') { ev.preventDefault(); if (st.tab === 'cond') submitCond(); else if (st.tab === 'buy' || st.tab === 'sell') submitOrder(); } };

  function syncActive() {
    if (st.unmounted) return;
    if (!isActive()) { stopPoll(); st.autoPreviewed = false; clearPreview(); if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE); return; }
    const code = currentCode();
    if (code !== st.lastCode) { st.lastCode = code; st.quote = null; st.alerts = []; st.pricePick = null; st.msg = ''; st.autoPreviewed = false; clearPreview(); renderAll(); }
    else if (!qEl('body')) renderAll();
    if (code && !isUnsupportedOrderCode(code)) {
      loadContext(false); startPoll();
      if (!st.autoPreviewed) st.autoPreviewed = syncPreviewFromForm();
    } else stopPoll();
  }

  const evs = [['click', onClick], ['input', onInput], ['change', onChange], ['keydown', onKeyDown]];
  evs.forEach(([k, fn]) => containerEl.addEventListener(k, fn));
  const unsub = (store && store.on) ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], syncActive) : () => {};
  syncActive();

  return {
    refresh: (force) => loadContext(!!force),
    setExternalPrice(px) {
      if (st.unmounted || !isActive()) return;
      const v = num(px);
      if (!(v > 0)) return;
      const txt = fmt(v);
      if (st.tab === 'buy' || st.tab === 'sell') {
        const pi = qEl('price');
        if (pi) { pi.value = txt; pi.dataset.touched = '1'; st.pricePick = null; renderChipState(); syncLive(); }
      } else if (st.tab === 'cond') {
        const ct = qEl('ctrig');
        if (ct) { ct.value = txt; const cc = qEl('ccost'); if (cc) cc.textContent = condCostHint(); }
      }
    },
    prefill(opts) {
      const o = opts || {};
      if (o.tab && ['buy', 'sell', 'cond', 'list'].indexOf(o.tab) >= 0) st.tab = o.tab;
      else if (o.condType) st.tab = 'cond';
      else if (o.side === 'sell' || o.side === 'buy') st.tab = o.side;
      if (o.condType && Object.prototype.hasOwnProperty.call(COND_LABEL, o.condType)) st.condType = o.condType;
      st.pricePick = null; st.msg = ''; st.autoPreviewed = true; renderAll();
      const px = num(o.price);
      if (st.tab === 'list') clearPreview();
      else if (px != null && px > 0) {
        if (st.tab === 'cond') {
          const ct = qEl('ctrig'); if (ct) { ct.value = fmt(px); emitPreview(px, 'cond', previewLabel('cond', px)); }
        } else if (st.tab === 'buy' || st.tab === 'sell') {
          const pi = qEl('price'); if (pi) { pi.value = fmt(px); pi.dataset.touched = '1'; emitPreview(px, st.tab, previewLabel(st.tab, px)); }
        }
      } else syncPreviewFromForm();
      syncLive(); loadContext(false);
    },
    unmount() {
      if (st.unmounted) return;
      st.unmounted = true; st.seq += 1; stopPoll(); clearPreview(); unsub();
      evs.forEach(([k, fn]) => containerEl.removeEventListener(k, fn));
      if (dataCache && dataCache.abortScope) dataCache.abortScope(SCOPE);
    },
  };
}
