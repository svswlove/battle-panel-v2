/**
 * K线 v2 右侧检查器 · 嵌入式纸盘下单 Tab（买入 / 卖出 / 9类条件单 / 全市场记录与预警，纯 ESM，零裸色值）。
 */
import { isGlobalIndex, isTiIndex } from './store.js?v=0.9.72';
import { isTradingHours } from './data_cache.js?v=0.9.72';
import {
  computePositionAllocation, renderAllRecordsHtml, renderLedgerHeaderHtml,
  renderPositionBarHtml, renderStockRecentHtml, resolveLedgerState, sameStock,
} from './order_ledger_bar.js?v=0.9.72';

const POLL_MS = 4000, SCOPE = 'drawer_order';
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
const ALERT_KINDS = Object.freeze({ PRICE_BELOW: 1, PRICE_ABOVE: 1, LINE_BELOW: 1, MA_BELOW: 1 });
const SEG_MAP = Object.freeze({ otype: ['orderType', 'limit'], cotype: ['condOType', 'market'], cside: ['condSide', 'buy'], cbuf: ['condBuf', '0'], cconf: ['condConf', '1'] });
const lockSvg = (d) => `<svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><rect x="4.5" y="10" width="15" height="10.5" rx="2.6" fill="currentColor"/></svg>`;

const isUnsupported = (c) => isTiIndex(c) || isGlobalIndex(c);
const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ESC_MAP[c]);
const fmt = (v, d = 2) => { const n = num(v); return n == null ? '—' : n.toFixed(d); };
const money = (v) => { const n = num(v); return n == null ? '—' : n.toLocaleString('zh-CN', { maximumFractionDigits: 0 }); };
export const clampLot = (n) => { const k = Math.floor(Number(n) || 0); return k >= 100 ? Math.floor(k / 100) * 100 : 0; };
export const estimateFee = (side, amt) => Math.max(0, Number(amt) || 0) * (side === 'sell' ? 0.00061 : 0.00011);
const lsGet = (k) => { try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; } catch (e) { return null; } };
const lsSet = (k, v) => { try { if (typeof localStorage !== 'undefined') localStorage.setItem(k, String(v)); } catch (e) {} };
const fetchJson = (url, opt) => (typeof fetch !== 'function' ? Promise.reject(new Error('fetch unavailable')) : fetch(url, opt || { cache: 'no-store' }).then((r) => (r.ok ? r.json() : r.json().catch(() => ({})).then((j) => { throw j; }))));

const field = (lb, body) => `<div class="klv2-field"><label>${lb}</label>${body}</div>`;
const segHtml = (act, items, cur) => `<span class="klv2-seg">${items.map(([v, lb]) => `<button type="button" class="klv2-seg-btn${cur === v ? ' is-on' : ''}" aria-pressed="${cur === v ? 'true' : 'false'}" data-act="${act}" data-v="${v}">${lb}</button>`).join('')}</span>`;
const alertDesc = (a) => (a.kind === 'line'
  ? `跌破${a.tag || ({ yellow: '黄线', white: '白线' }[a.line] || a.line)}（动态）`
  : `${a.op === '>' ? '突破 ' : '跌破 '}${fmt(a.price)}`);
function condSummary(c) {
  const t = c?.trigger || {};
  let s = c.type === 'time_order' ? `${esc(t.at || '—')} ${c.side === 'BUY' ? '买' : '卖'}`
    : (c.type === 'trailing_sell' || c.type === 'rebound_buy') ? `${c.type === 'trailing_sell' ? '回落' : '反弹'} ${fmt(t.pct, 1)}%`
      : `${c.side === 'BUY' || c.type !== 'stop_loss' ? '≥ ' : '≤ '}${fmt(t.price)}`;
  if (c?.t1_locked) s += ' · T+1';
  if (c?.valid_until && c.days_left != null && c.days_left <= 3) s += ' ⚠';
  return s;
}
const condRowHtml = (c, showStock) => {
  const stk = showStock ? `<button type="button" class="klv2-ord-stk" data-act="jumpstock" data-code="${esc(c.code || '')}" data-name="${esc(c.name || '')}">${esc(c.name || c.code || '')}</button>` : '';
  return `<div class="klv2-ord-row">${stk}<span style="font-weight:600">${esc(COND_LABEL[c.type] || c.type)}</span><span class="klv2-rk" style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${condSummary(c)}</span><span>×${money(c.qty)}</span><button type="button" class="klv2-mini-btn" data-act="ccancel" data-id="${esc(c.cond_id)}">撤</button></div>`;
};

export function mountOrderDrawer(containerEl, store, dataCache, callbacks) {
  if (typeof document === 'undefined' || !containerEl) {
    return { refresh: () => Promise.resolve(null), prefill: () => {}, setExternalPrice: () => {}, getOrderHeaders: () => ({}), syncFallbackPrice: () => false, resetTempLedger: () => {}, unmount: () => {} };
  }
  const cbs = callbacks || {}, doc = containerEl.ownerDocument || document, win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
  const st = {
    tab: 'buy', condType: 'stop_loss', quote: null, account: null, ledger: null, orders: [], conds: [], alerts: [], metrics: null,
    universes: [], tempUniverse: '', creatingLedger: false, universesLoaded: false,
    pricePick: null, draftPrice: null, qtyMode: lsGet('ko_qty_mode') === 'amt' ? 'amt' : 'qty', lock: lsGet('ko_lock') === '1',
    orderType: 'limit', condOType: 'market', condSide: 'buy', condBuf: '0', condConf: '1',
    busy: false, msg: '', msgCls: '', seq: 0, timer: null, lastCode: '', wasOpen: false, autoPreviewed: false, unmounted: false,
  };

  const sGet = () => store?.get?.() || {};
  const currentCode = () => String(sGet().code || '').trim().toUpperCase();
  const isActive = () => { const s = sGet(); return !!(s.open && (s.rightDrawerOpen || s.viewMode === 'split') && s.rightDrawerTab === 'order'); };
  const qEl = (k) => containerEl.querySelector(`[data-el="${k}"]`);
  const setText = (k, v) => { const el = qEl(k); if (el) el.textContent = v; };
  const setHtml = (k, v) => { const el = qEl(k); if (el) el.innerHTML = v; };
  const simBridge = () => { try { return win?.__v2SimShell || null; } catch (e) { return null; } };
  const isReplayNow = () => { try { return !!simBridge()?.isReplay?.(); } catch (e) { return false; } };
  const globalUniverse = () => { try { return String(simBridge()?.getActiveUniverse?.() || '').trim(); } catch (e) { return ''; } };
  const hasMultiLedger = () => Boolean(typeof simBridge()?.listUniverses === 'function');
  const ledgerState = () => resolveLedgerState(st.universes, globalUniverse(), st.tempUniverse, isReplayNow(), hasMultiLedger());
  const orderHeaders = () => ledgerState().headers;
  const api = (url, body, useHdr = true) => fetchJson(url, body !== undefined
    ? { method: 'POST', headers: Object.assign({ 'Content-Type': 'application/json' }, useHdr ? orderHeaders() : {}), body: JSON.stringify(body) }
    : { cache: 'no-store', headers: Object.assign({ Accept: 'application/json' }, useHdr ? orderHeaders() : {}) });
  const clearLedgerData = () => { st.ledger = null; st.account = null; st.orders = []; };

  const accVal = (k) => num(st.account?.[k]) ?? num(st.ledger?.account?.[k]) ?? 0;
  const posOf = (code) => (st.account?.positions || {})[code] || null;
  const posQty = (code) => num(posOf(code)?.qty) || 0;
  const availQty = (code) => { const p = posOf(code); if (!p) return 0; const a = num(p.available_qty); return a == null ? (num(p.qty) || 0) : a; };
  const priceNow = () => { const ql = num(st.quote?.last); if (ql > 0) return ql; const fb = typeof cbs.getLastPrice === 'function' ? num(cbs.getLastPrice()) : null; return fb > 0 ? fb : null; };
  const effectivePrice = () => (st.draftPrice > 0 ? st.draftPrice : priceNow());
  const levelPrice = (f) => { const q = st.quote || {}; return num({ last: q.last ?? priceNow(), bid1: q.bids?.[0]?.price, ask1: q.asks?.[0]?.price, limit_up: q.limit_up, limit_down: q.limit_down }[f]); };
  const emitPreview = (price, side, label) => cbs.onPreviewPrice?.(price > 0 && Number.isFinite(Number(price)) ? Number(price) : null, price > 0 ? (side || st.tab) : null, price > 0 ? (label || '') : '');
  const clearPreview = () => { cbs.onPreviewPrice?.(null, null, ''); cbs.onClearPreview?.(); };
  const previewLabel = (side, px) => `${side === 'cond' ? (COND_LABEL[st.condType] || '条件') : (side === 'sell' ? '卖出' : '买入')} ${fmt(px)}`;
  const syncPreviewFromForm = () => {
    if (st.unmounted || !isActive() || isUnsupported(currentCode())) return false;
    if ((st.tab === 'buy' || st.tab === 'sell') && st.orderType === 'limit') {
      const p = num(qEl('price')?.value) ?? effectivePrice();
      if (p > 0) { emitPreview(p, st.tab, previewLabel(st.tab, p)); return true; }
    } else if (st.tab === 'cond') {
      const ct = num(qEl('ctrig')?.value);
      if (ct > 0) { emitPreview(ct, 'cond', previewLabel('cond', ct)); return true; }
    }
    clearPreview(); return false;
  };
  const setMsg = (txt, cls) => {
    st.msg = txt || ''; st.msgCls = cls || '';
    const el = qEl('msg'); if (el) { el.textContent = st.msg; el.className = `klv2-rk${st.msgCls ? ` ${st.msgCls}` : ''}`; }
    if (txt) cbs.onToast?.(txt, cls === 'is-danger' ? 'err' : (cls === 'is-warn' ? 'warn' : 'ok'));
  };

  function infoText(side, px, qty, amt, pos, amtMode) {
    const fee = estimateFee(side, amt), pct = accVal('total_asset') ? (amt / accVal('total_asset')) * 100 : 0;
    if (side === 'buy') {
      const tail = pct ? ` · 占比 ${pct.toFixed(1)}%` : '';
      return amtMode ? `≈ ${money(qty)} 股 · 金额 ¥${money(amt)} · 费 ≈¥${fee.toFixed(2)}${tail}`
        : `可买 ${money(px ? clampLot(accVal('available_cash') / px) : 0)} 股 · 金额 ≈ ¥${money(amt)} · 费 ≈¥${fee.toFixed(2)}${tail}`;
    }
    return `持仓 ${pos ? money(pos.qty) : 0} 股 · 可卖 ${money(availQty(currentCode()))} 股 · 金额 ≈ ¥${money(amt)} · 费 ≈¥${fee.toFixed(2)}`;
  }
  function condCostHint() {
    if (['breakout_buy', 'rebound_buy', 'time_order'].includes(st.condType)) return '';
    const trig = num(qEl('ctrig')?.value), cost = num(posOf(currentCode())?.cost_price);
    if (trig == null || !cost) return '';
    const qty = num(qEl('cqty')?.value) || 0, pct = ((trig - cost) / cost) * 100, pnl = (trig - cost) * qty;
    return `较成本 ${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%${qty ? ` · 预期 ${pnl >= 0 ? '+' : ''}${pnl.toFixed(2)} 元` : ''}`;
  }
  function condQtyHint() {
    const t = st.condType;
    if (['breakout_buy', 'rebound_buy', 'signal_buy'].includes(t) || (t === 'time_order' && st.condSide === 'buy')) return `可用资金 ¥${money(accVal('available_cash'))}`;
    const held = posQty(currentCode()), av = availQty(currentCode()), lock = Math.max(0, held - av);
    return `持有 ${money(held)} 股 · 可卖 ${money(av)} 股${lock ? `（T+1锁 ${money(lock)} 股）` : ''}`;
  }
  function lineCondHint(t) {
    const m = st.metrics || {}, atr = num(m.atr14), ma5 = num(m.ma5), cost = num(posOf(currentCode())?.cost_price);
    if (t === 'breakeven_stop') return !atr ? 'ATR14 缺失（需14根日线），暂不可设' : `成本 ${fmt(cost)} · ATR14 ${fmt(atr)} → 浮盈 ${fmt(atr * 1.5)} 后跌回成本卖`;
    return (ma5 == null || !atr) ? 'MA5 / ATR14 缺失，暂不可设' : `MA5 ${fmt(ma5)} · ATR14 ${fmt(atr)} → 盘中破 ${fmt(ma5 - 0.3 * atr)} / 14:57破MA5`;
  }
  const condMineHtml = (code) => {
    const mine = st.conds.filter((c) => sameStock(c.code, code) && c.status === 'ACTIVE');
    return `<div class="klv2-rsec-hd"><span>本票监控中 · ${mine.length} 条</span></div>${mine.length ? mine.map((c) => condRowHtml(c, false)).join('') : '<div class="klv2-empty">暂无活跃条件单</div>'}`;
  };
  const limitsHtml = (q, head) => `${head} · <span class="is-up">${fmt(q.limit_up)}</span>/<span class="is-down">${fmt(q.limit_down)}</span>`;
  const cashHtml = () => { const f = accVal('frozen_cash'); return `¥${money(accVal('available_cash'))}${f > 0 ? ` <span class="klv2-rk">(冻¥${money(f)})</span>` : ''}`; };

  function orderFormHtml(side, code) {
    const q = st.quote || {}, isBuy = side === 'buy', px = effectivePrice(), useAmt = isBuy && st.qtyMode === 'amt', locked = isBuy && st.lock;
    let qty = isBuy ? 100 : Math.min(100, availQty(code));
    if (isBuy && px && (st.account || st.ledger?.account) && accVal('available_cash') < px * 100) qty = 0;
    const lastAmt = Number(lsGet('ko_amount_last')) || 0, amtVal = lastAmt >= 1000 ? lastAmt : 10000;
    const lastQty = Math.floor(Number(lsGet('ko_qty_last')) || 0);
    if (locked && !useAmt && lastQty > 0) qty = lastQty;
    const val = useAmt ? amtVal : qty, estAmt = px ? px * (useAmt ? clampLot(amtVal / px) : qty) : 0;
    const chip = (f, lb) => `<button type="button" class="klv2-chip-btn${st.pricePick === f ? ' is-on' : ''}" data-act="fill" data-f="${f}">${lb}</button>`;
    const rq = (r, lb) => `<button type="button" class="klv2-chip-btn" data-act="rq" data-r="${r}"${locked ? ' disabled' : ''}>${lb}</button>`;
    return (isBuy ? `<div data-el="posbar">${renderPositionBarHtml(computePositionAllocation(st.ledger, code, st.orders), { scope: 'stock' })}</div>` : '')
      + `<div class="klv2-rsec" style="gap:4px"><div class="klv2-rkv"><span class="klv2-rk">纸盘可用</span><span class="klv2-rv" data-el="cash">${cashHtml()}</span></div><div class="klv2-rkv"><span class="klv2-rk">持仓/涨跌停</span><span class="klv2-rv" data-el="limits">${limitsHtml(q, `${money(posQty(code))}股`)}</span></div></div>`
      + field('价格', `<button type="button" class="klv2-step-btn" data-act="step" data-d="-0.01">−</button><input class="klv2-input" data-el="price" type="number" step="0.01" value="${px != null ? fmt(px) : ''}"${st.draftPrice != null ? ' data-touched="1"' : ''} placeholder="委托价"><button type="button" class="klv2-step-btn" data-act="step" data-d="0.01">+</button>`)
      + `<div class="klv2-chips" data-el="chips">${[['last', '现价'], ['bid1', '买一'], ['ask1', '卖一'], ['limit_up', '涨停'], ['limit_down', '跌停']].map(([f, lb]) => chip(f, lb)).join('')}</div>`
      + (isBuy ? field('模式', `${segHtml('qmode', [['qty', '按数量'], ['amt', '按金额']], st.qtyMode)}<button type="button" class="klv2-lock-btn${locked ? ' is-on' : ''}" data-act="lock" title="${locked ? '已锁定，点此解锁' : '锁定数量/金额'}">${lockSvg(locked ? 'M8 10V7a4 4 0 0 1 8 0v3' : 'M12 10V7a4 4 0 0 1 7 1.2')}</button>`) : '')
      + field(useAmt ? '金额' : '数量', `<input class="klv2-input" data-el="qty" type="number" step="${useAmt ? '500' : '100'}" value="${val || ''}"${locked ? ' readonly' : ''}><span class="klv2-rk">${useAmt ? '元' : '股'}</span>`)
      + `<div class="klv2-chips">${[['0.25', '1/4'], ['0.3333', '1/3'], ['0.5', '1/2'], ['1', '全仓']].map(([r, lb]) => rq(r, lb)).join('')}</div>`
      + `<div class="klv2-rk" data-el="info">${infoText(side, px || 0, useAmt ? clampLot(amtVal / (px || 1)) : qty, useAmt ? amtVal : estAmt, posOf(code), useAmt)}</div>`
      + field('类型', segHtml('otype', [['limit', '限价'], ['market', '市价']], st.orderType))
      + `<button type="button" class="klv2-submit ${isBuy ? 'is-buy' : 'is-sell'}" data-act="submit">${isBuy ? '确认买入' : '确认卖出'}</button>`
      + `<div data-el="recent">${renderStockRecentHtml(code, st.ledger, st.orders)}</div>`;
  }

  function condFormHtml(code) {
    const q = st.quote || {}, t = st.condType, px = priceNow();
    const defT = px ? px * (t === 'stop_loss' ? 0.98 : (t === 'take_profit' ? 1.02 : 1.01)) : null;
    const mid = t === 'time_order'
      ? field('时间', '<input class="klv2-input" data-el="cat" type="time" value="14:55">') + field('方向', segHtml('cside', [['buy', '买入'], ['sell', '卖出']], st.condSide))
      : (t === 'trailing_sell' || t === 'rebound_buy') ? field('幅度', '<input class="klv2-input" data-el="cpct" type="number" step="0.1" value="1.5"><span class="klv2-rk">%</span>')
      : t === 'signal_buy' ? field('信号', `<select class="klv2-select" data-el="csig">${SIGNALS.map(([k, lb]) => `<option value="${k}">${lb}</option>`).join('')}</select>`)
      : (t === 'breakeven_stop' || t === 'ma5_break') ? `<div class="klv2-rk" data-el="cline">${esc(lineCondHint(t))}</div>`
      : field('触发价', `<input class="klv2-input" data-el="ctrig" type="number" step="0.01" value="${defT != null ? fmt(defT) : ''}"><span class="klv2-rk">元</span>`)
        + `<div class="klv2-rk" data-el="ccost">${esc(condCostHint())}</div>` + field('缓冲', segHtml('cbuf', [['0', '无'], ['0.3', '0.3×ATR']], st.condBuf));
    return `<div class="klv2-rkv"><span class="klv2-rk">现价/涨跌停</span><span class="klv2-rv" data-el="clive">${limitsHtml(q, fmt(q.last ?? px))}</span></div>`
      + field('类型', `<select class="klv2-select" data-el="ctype">${Object.keys(COND_LABEL).map((k) => `<option value="${k}"${k === t ? ' selected' : ''}>${COND_LABEL[k]}</option>`).join('')}</select>`)
      + `<div class="klv2-rk">${esc(COND_HINT[t] || '')}</div>${mid}`
      + field('数量', `<input class="klv2-input" data-el="cqty" type="number" step="100" value="${availQty(code) || posQty(code) || 100}"><span class="klv2-rk">股</span>`)
      + `<div class="klv2-rk" data-el="cqtyh">${esc(condQtyHint())}</div>`
      + field('委托', `${segHtml('cotype', [['market', '市价'], ['limit', '限价']], st.condOType)}<select class="klv2-select" data-el="cvalid" style="max-width:74px"><option value="0">当日</option><option value="1">1天</option><option value="3" selected>3天</option><option value="5">5天</option><option value="10">10天</option><option value="20">20天</option></select>`)
      + field('确认', `${segHtml('cconf', [['1', '1次'], ['2', '2次'], ['3', '3次']], st.condConf)}<label style="flex:0 0 auto;display:inline-flex;align-items:center;gap:3px;margin-left:auto"><input type="checkbox" data-el="coco">OCO</label>`)
      + `<button type="button" class="klv2-submit is-accent" data-act="csubmit">提交条件单</button><div class="klv2-rsec" data-el="cmine">${condMineHtml(code)}</div>`;
  }

  const recordsHtml = () => renderAllRecordsHtml({ ledger: st.ledger, orders: st.orders, conds: st.conds, alerts: st.alerts, condRowHtml, alertDesc });

  function renderAll() {
    const code = currentCode();
    if (!code || isUnsupported(code)) {
      containerEl.innerHTML = `<div class="klv2-empty">${!code ? '未选择标的' : (isTiIndex(code) ? '板块指数不支持纸盘下单' : '外盘暂不支持 A 股纸盘下单')}</div>`;
      return;
    }
    const body = st.tab === 'cond' ? condFormHtml(code) : (st.tab === 'list' ? recordsHtml() : orderFormHtml(st.tab, code));
    containerEl.innerHTML = `<div class="klv2-rsec-hd">${segHtml('subtab', [['buy', '买入'], ['sell', '卖出'], ['cond', '条件单'], ['list', '记录']], st.tab)}<span class="klv2-tag mut">纸盘</span></div>`
      + `<div data-el="ldgbar">${renderLedgerHeaderHtml(ledgerState(), st.creatingLedger)}</div>`
      + `<div style="display:flex;flex-direction:column;gap:7px" data-el="body">${body}</div>`
      + `<div class="klv2-rk${st.msgCls ? ` ${st.msgCls}` : ''}" data-el="msg">${esc(st.msg)}</div>`;
  }

  function syncLedgerBar() {
    if (st.creatingLedger) return;
    const el = qEl('ldgbar');
    if (el && !(doc.activeElement && el.contains(doc.activeElement))) el.innerHTML = renderLedgerHeaderHtml(ledgerState(), false);
  }

  function syncLive() {
    const code = currentCode(); if (!code || isUnsupported(code)) return;
    const q = st.quote || {}; syncLedgerBar();
    if (st.tab === 'buy' || st.tab === 'sell') {
      const pi = qEl('price'), qi = qEl('qty');
      if (pi) {
        const prevVal = pi.value;
        if (st.pricePick) { const lv = levelPrice(st.pricePick); if (lv != null) { pi.value = fmt(lv); pi.dataset.touched = '1'; st.draftPrice = lv; } }
        else if (!pi.dataset.touched) { const np = priceNow(); if (np != null) pi.value = fmt(np); }
        if (pi.value && pi.value !== prevVal && st.orderType === 'limit') st.autoPreviewed = syncPreviewFromForm();
      }
      if (st.tab === 'buy' && st.qtyMode === 'qty' && qi && !qi.dataset.touched && !(num(qi.value) > 0)) {
        if (!(st.account || st.ledger?.account) || accVal('available_cash') >= (num(pi?.value) || priceNow() || 0) * 100) qi.value = '100';
      }
      if (st.tab === 'buy') setHtml('posbar', renderPositionBarHtml(computePositionAllocation(st.ledger, code, st.orders), { scope: 'stock' }));
      setHtml('cash', cashHtml()); setHtml('limits', limitsHtml(q, `${money(posQty(code))}股`));
      const p = num(pi?.value) || priceNow() || 0, raw = num(qi?.value) || 0, amtMode = st.tab === 'buy' && st.qtyMode === 'amt';
      const qy = amtMode ? clampLot(raw / (p || 1)) : raw;
      setText('info', infoText(st.tab, p, qy, amtMode ? raw : p * qy, posOf(code), amtMode));
      setHtml('recent', renderStockRecentHtml(code, st.ledger, st.orders));
    } else if (st.tab === 'cond') {
      setHtml('clive', limitsHtml(q, fmt(q.last ?? priceNow())));
      setText('ccost', condCostHint()); setText('cqtyh', condQtyHint()); setText('cline', lineCondHint(st.condType)); setHtml('cmine', condMineHtml(code));
    } else if (st.tab === 'list') setHtml('body', recordsHtml());
  }

  function loadUniverses(force) {
    if (st.unmounted || isReplayNow() || !hasMultiLedger() || (st.universesLoaded && !force)) return Promise.resolve();
    return Promise.resolve(simBridge().listUniverses('live_paper')).then((list) => {
      if (st.unmounted) return;
      const next = Array.isArray(list) ? list.slice() : [];
      if (st.tempUniverse) {
        const keep = st.universes.find((u) => String(u?.uid || u?.id || '') === st.tempUniverse);
        if (keep && !next.some((u) => String(u?.uid || u?.id || '') === st.tempUniverse)) next.push(keep);
      }
      st.universesLoaded = true; st.universes = next; syncLedgerBar();
    }).catch(() => { st.universesLoaded = true; });
  }

  function loadContext(force) {
    if (st.unmounted || !isActive()) return Promise.resolve(null);
    if (isReplayNow()) stopPoll();
    const code = currentCode();
    if (!code || isUnsupported(code)) { renderAll(); return Promise.resolve(null); }
    const my = ++st.seq;
    (dataCache?.getQuote5 ? dataCache.getQuote5(code, { force: !!force, scope: SCOPE }).catch(() => null) : Promise.resolve(null)).then((qData) => {
      if (st.unmounted || my !== st.seq || currentCode() !== code || !qData) return;
      st.quote = qData; qEl('body') ? syncLive() : renderAll();
      if (!st.autoPreviewed) st.autoPreviewed = syncPreviewFromForm();
    });
    if (!st.universesLoaded) loadUniverses(false);
    return Promise.all([api('/api/order/list').catch(() => null), api('/api/ledger?mode=paper').catch(() => null), fetchJson('/api/p/alert/alert/list').catch(() => null)])
      .then(([listData, ledgerData, alertData]) => {
        if (st.unmounted || my !== st.seq || currentCode() !== code) return null;
        if (listData) { st.account = listData.account || null; st.orders = Array.isArray(listData.orders) ? listData.orders : []; st.conds = Array.isArray(listData.conditions) ? listData.conditions : []; st.metrics = listData.metrics?.[code] || null; }
        if (ledgerData) st.ledger = ledgerData;
        if (alertData) {
          st.alerts = (alertData.plans || []).filter((p) => p && sameStock(p.code, code) && ALERT_KINDS[p.kind]).map((p) => {
            const isLine = p.kind === 'LINE_BELOW' || p.kind === 'MA_BELOW';
            return { dp_id: p.dp_id, kind: isLine ? 'line' : 'price', line: p.line || (p.kind === 'MA_BELOW' ? 'ma5' : 'white'), tag: p.level_tag || '', op: p.op || '<', price: isLine ? null : Number(p.value), enabled: p.enabled !== false };
          });
        }
        qEl('body') ? syncLive() : renderAll();
        if (!st.autoPreviewed) st.autoPreviewed = syncPreviewFromForm();
        cbs.onDataChanged?.({ orders: st.orders, conditions: st.conds, alerts: st.alerts, account: st.account, ledger: st.ledger });
        return { quote: st.quote, orders: st.orders, conditions: st.conds, alerts: st.alerts, ledger: st.ledger };
      });
  }

  function submitOrder() {
    if (st.busy) return;
    const code = currentCode(), side = st.tab === 'sell' ? 'sell' : 'buy';
    const price = num(qEl('price')?.value), raw = num(qEl('qty')?.value) || 0, amtMode = side === 'buy' && st.qtyMode === 'amt';
    const refPx = st.orderType === 'market' ? priceNow() : price, qty = amtMode ? clampLot(raw / (refPx || 1)) : Math.floor(raw);
    const err = !code ? '没有选中股票'
      : priceNow() == null ? '暂无实时行情，稍后再试'
      : (st.orderType === 'limit' && !(price > 0)) ? '限价单请填写有效价格'
      : qty <= 0 ? (amtMode ? '金额不足一手' : '数量需大于 0')
      : (side === 'buy' && qty % 100) ? '买入需为 100 股整数倍'
      : (side === 'sell' && qty > availQty(code)) ? '超过持仓可卖数量'
      : (side === 'sell' && qty % 100 && qty !== availQty(code)) ? '非整百卖出仅支持零股全清'
      : (side === 'buy' && refPx && refPx * qty > accVal('available_cash') + 0.001) ? '可用资金不足' : '';
    if (err) return setMsg(err, 'is-danger');
    lsSet(amtMode ? 'ko_amount_last' : 'ko_qty_last', amtMode ? Math.round(raw) : qty);
    st.busy = true;
    const btn = containerEl.querySelector('[data-act="submit"]');
    if (btn) { btn.disabled = true; btn.textContent = '提交中…'; }
    api('/api/order/place', { code, side, qty, price: st.orderType === 'limit' ? price : null, order_type: st.orderType, name: String(sGet().name || ''), note: 'panel' })
      .then((r) => {
        const o = r?.order || {}, w = (r?.warnings || []).join('；'), ls = ledgerState(), tag = ls.isTemp ? `[${ls.activeLabel}] ` : '', stCode = String(o.status || '').toUpperCase();
        if (stCode === 'FILLED') {
          const fp = num(o.filled_price), lp = st.orderType === 'limit' ? price : null;
          const imp = (fp != null && lp != null && ((side === 'buy' && fp < lp - 0.001) || (side === 'sell' && fp > lp + 0.001))) ? `（价优，限价 ${fmt(lp)}）` : '';
          setMsg(`${tag}已成交 ${money(o.filled_qty)} 股 @ ${fmt(fp)}${imp}`, 'is-up');
        } else if (stCode === 'PARTIAL') setMsg(`${tag}部分成交 ${money(o.filled_qty)}/${money(o.qty)} 股 @ ${fmt(o.filled_price)}${w ? ` · ${w}` : ''}`, 'is-warn');
        else setMsg(`${tag}已挂单 ${fmt(o.limit_price ?? price)} × ${money(o.qty || qty)} 股${w ? ` · ${w}` : ''}`, 'is-warn');
        clearPreview(); loadContext(true);
      })
      .catch((e) => setMsg(e?.detail || e?.message || '下单失败', 'is-danger'))
      .finally(() => { st.busy = false; if (btn) { btn.disabled = false; btn.textContent = side === 'buy' ? '确认买入' : '确认卖出'; } });
  }

  function submitCond() {
    if (st.busy) return;
    const code = currentCode(), t = st.condType, qty = Math.floor(num(qEl('cqty')?.value) || 0);
    if (!code || qty <= 0) return setMsg(!code ? '没有选中股票' : '数量需大于 0', 'is-danger');
    const payload = { code, type: t, qty, name: String(sGet().name || ''), order_type: st.condOType, confirm_count: Number(st.condConf || 1), note: 'panel' };
    const vd = Number(qEl('cvalid')?.value || 0);
    if (vd > 0) { const d = new Date(Date.now() + vd * 86400000); payload.valid_until = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`; }
    if (t === 'time_order') { payload.at = qEl('cat')?.value || '14:55'; payload.side = st.condSide; }
    else if (t === 'signal_buy') payload.signal = qEl('csig')?.value || 'BREAKOUT';
    else if (t === 'breakeven_stop' || t === 'ma5_break') payload.buffer_atr = 0.3;
    else {
      if (t === 'trailing_sell' || t === 'rebound_buy') payload.pct = num(qEl('cpct')?.value);
      else payload.trigger_price = num(qEl('ctrig')?.value);
      if (Number(st.condBuf) > 0) payload.buffer_atr = Number(st.condBuf);
    }
    if (qEl('coco')?.checked) payload.group = `OCO-${code}-${Date.now()}`;
    st.busy = true;
    api('/api/condition/add', payload)
      .then((r) => { setMsg(`条件单已挂 ${r?.condition?.cond_id || ''}`, 'is-up'); clearPreview(); loadContext(true); })
      .catch((e) => setMsg(e?.detail || e?.message || '条件单提交失败', 'is-danger'))
      .finally(() => { st.busy = false; });
  }

  function createTempLedger() {
    if (st.busy || typeof simBridge()?.createUniverse !== 'function') return;
    const nm = String(qEl('new_ldg_name')?.value || '').trim(), cash = Math.max(10000, Math.round(num(qEl('new_ldg_cash')?.value) || 500000));
    if (!nm) return setMsg('请输入账本名称', 'is-warn');
    st.busy = true;
    Promise.resolve(simBridge().createUniverse({ name: nm, initial_cash: cash, set_active: false })).then((u) => {
      const uid = String(u?.uid || u?.id || '').trim();
      st.creatingLedger = false;
      if (uid) { st.universes = st.universes.concat([{ uid, name: u?.name || nm }]); st.tempUniverse = uid; clearLedgerData(); }
      setMsg(`已新建临时账本「${u?.name || nm}」（仅本次K线生效）`, 'is-up');
      renderAll(); syncPreviewFromForm(); loadUniverses(true); loadContext(true);
    }).catch((e) => setMsg(e?.detail || e?.message || '新建账本失败', 'is-danger')).finally(() => { st.busy = false; });
  }

  const postCancel = (url, body, okTxt, useHdr) => api(url, body, useHdr).then(() => { setMsg(okTxt, 'is-up'); loadContext(true); }).catch((e) => setMsg(e?.detail || e?.message || '操作失败', 'is-danger'));
  function cancelActiveOrders(onlyCur) {
    const code = currentCode(), pend = st.orders.filter((o) => o && (o.status === 'REPORTED' || o.status === 'PARTIAL') && (!onlyCur || sameStock(o.ts_code || o.code, code)));
    if (!pend.length) return;
    let done = 0, fail = 0;
    pend.reduce((p, o) => p.then(() => api('/api/order/cancel', { order_id: o.paper_order_id || o.order_id || o.id }).then(() => { done += 1; }).catch(() => { fail += 1; })), Promise.resolve())
      .then(() => { setMsg(`已撤 ${done} 笔${fail ? `，失败 ${fail} 笔` : ''}`, fail ? 'is-danger' : 'is-up'); loadContext(true); });
  }

  const stopPoll = () => { if (st.timer) { clearInterval(st.timer); st.timer = null; } };
  const startPoll = () => {
    if (isReplayNow() || !isTradingHours()) { stopPoll(); return; }
    if (!st.timer && !st.unmounted) st.timer = setInterval(() => { if (st.unmounted || isReplayNow() || !isTradingHours()) { stopPoll(); return; } if (!doc.hidden && isActive()) loadContext(false); }, POLL_MS);
  };
  const setSegBtn = (btn) => btn.parentElement?.querySelectorAll('.klv2-seg-btn').forEach((b) => { b.classList.toggle('is-on', b === btn); b.setAttribute('aria-pressed', b === btn ? 'true' : 'false'); });
  const renderChipState = () => qEl('chips')?.querySelectorAll('[data-f]').forEach((b) => b.classList.toggle('is-on', b.getAttribute('data-f') === st.pricePick));

  const ACTS = {
    subtab: (b) => { st.tab = b.getAttribute('data-v') || 'buy'; st.msg = ''; st.pricePick = null; renderAll(); syncLive(); st.autoPreviewed = syncPreviewFromForm(); },
    qmode: (b) => { if (st.lock && st.tab === 'buy') return setMsg('已锁定，先解锁再切换', 'is-warn'); st.draftPrice = num(qEl('price')?.value) ?? st.draftPrice; st.qtyMode = b.getAttribute('data-v') === 'amt' ? 'amt' : 'qty'; lsSet('ko_qty_mode', st.qtyMode); renderAll(); syncLive(); syncPreviewFromForm(); },
    lock: () => { const qi = qEl('qty'); st.draftPrice = num(qEl('price')?.value) ?? st.draftPrice; if (!st.lock && qi) lsSet(st.qtyMode === 'amt' ? 'ko_amount_last' : 'ko_qty_last', st.qtyMode === 'amt' ? Math.round(num(qi.value) || 0) : Math.floor(num(qi.value) || 0)); st.lock = !st.lock; lsSet('ko_lock', st.lock ? '1' : '0'); renderAll(); syncLive(); syncPreviewFromForm(); setMsg(st.lock ? '已锁定数量/金额' : '已解锁', 'is-up'); },
    rq: (b) => {
      if (st.lock && st.tab === 'buy') return setMsg('已锁定，先解锁再改', 'is-warn');
      const r = num(b.getAttribute('data-r')) || 0, qi = qEl('qty'); if (!qi) return;
      const buyCash = accVal('available_cash') * (r >= 0.999 ? 0.9995 : r);
      if (st.tab === 'buy' && st.qtyMode === 'amt') { qi.value = Math.floor(buyCash) > 0 ? Math.floor(buyCash) : 1000; lsSet('ko_amount_last', qi.value); return syncLive(); }
      const p = num(qEl('price')?.value) || priceNow() || 0, av = availQty(currentCode());
      const n = st.tab === 'buy' ? clampLot(buyCash / (p || 1)) : (r >= 1 ? av : Math.floor((av * r) / 100) * 100);
      qi.value = n > 0 ? n : 100; lsSet('ko_qty_last', qi.value); syncLive();
    },
    ldg_reset: () => { st.tempUniverse = ''; st.creatingLedger = false; clearLedgerData(); renderAll(); syncPreviewFromForm(); setMsg('已恢复默认账本', 'is-up'); loadContext(true); },
    ldg_cancel: () => { st.creatingLedger = false; renderAll(); syncPreviewFromForm(); },
    ldg_create: createTempLedger,
    jumpstock: (b) => { const jc = b.getAttribute('data-code'); if (jc) store?.switchStock?.(jc, b.getAttribute('data-name') || ''); },
    submit: submitOrder, csubmit: submitCond,
    ocancel: (b) => postCancel('/api/order/cancel', { order_id: b.getAttribute('data-id') }, '已撤单', true),
    ccancel: (b) => postCancel('/api/condition/cancel', { cond_id: b.getAttribute('data-id') }, '已撤条件单', true),
    adel: (b) => postCancel('/api/p/alert/alert/write', { action: 'remove', dp_id: b.getAttribute('data-dp') }, '已删预警', false),
    cancelall: () => cancelActiveOrders(true), cancelall_all: () => cancelActiveOrders(false),
  };

  function onClick(ev) {
    const btn = ev.target?.closest?.('[data-act]');
    if (!btn || !containerEl.contains(btn)) return;
    const act = btn.getAttribute('data-act');
    if (act === 'step' || act === 'fill') {
      const pi = qEl('price'), v = act === 'step' ? (pi ? Math.max(0.01, (num(pi.value) || priceNow() || 0) + (num(btn.getAttribute('data-d')) || 0)) : null) : levelPrice(btn.getAttribute('data-f'));
      if (v == null) return;
      st.pricePick = act === 'fill' ? btn.getAttribute('data-f') : null; st.draftPrice = v; st.autoPreviewed = true;
      if (pi) { pi.value = fmt(v); pi.dataset.touched = '1'; }
      renderChipState(); syncLive(); emitPreview(v, st.tab, previewLabel(st.tab, v)); return;
    }
    if (SEG_MAP[act]) {
      const [key, def] = SEG_MAP[act]; st[key] = btn.getAttribute('data-v') || def; setSegBtn(btn);
      if (act === 'otype') syncPreviewFromForm();
      if (act === 'cside') setText('cqtyh', condQtyHint());
      return;
    }
    ACTS[act]?.(btn);
  }

  function onInput(ev) {
    const el = ev.target, role = el?.getAttribute?.('data-el') || '';
    if (role === 'price') {
      el.dataset.touched = '1'; st.pricePick = null; st.autoPreviewed = true;
      const v = num(el.value); st.draftPrice = v > 0 ? v : null; renderChipState(); syncLive();
      emitPreview(v, st.tab, v > 0 ? previewLabel(st.tab, v) : '');
    } else if (role === 'qty') {
      el.dataset.touched = '1';
      if (!st.lock || st.tab !== 'buy') { const v = num(el.value); if (v > 0) lsSet(st.tab === 'buy' && st.qtyMode === 'amt' ? 'ko_amount_last' : 'ko_qty_last', Math.round(v)); }
      syncLive();
    } else if (role === 'ctrig') {
      st.autoPreviewed = true; const v = num(el.value); emitPreview(v, 'cond', v > 0 ? previewLabel('cond', v) : ''); setText('ccost', condCostHint());
    } else if (role === 'cqty') setText('ccost', condCostHint());
  }

  function onChange(ev) {
    const el = ev.target, role = el?.getAttribute?.('data-el') || '';
    if (role === 'ctype') { st.condType = el.value; renderAll(); syncLive(); syncPreviewFromForm(); return; }
    if (role === 'ledger') {
      const v = String(el.value || '');
      if (v === '__new__') { st.creatingLedger = true; renderAll(); syncPreviewFromForm(); qEl('new_ldg_name')?.focus?.(); return; }
      st.tempUniverse = v; st.creatingLedger = false; clearLedgerData(); renderAll(); syncPreviewFromForm();
      const ls = ledgerState(); setMsg(ls.isTemp ? `已临时切换至「${ls.activeLabel}」（关闭K线自动恢复）` : '已恢复默认账本', 'is-up'); loadContext(true);
    }
  }

  const onKeyDown = (ev) => {
    if (ev.key !== 'Enter' || ev.target?.tagName !== 'INPUT') return;
    ev.preventDefault();
    const role = ev.target.getAttribute?.('data-el') || '';
    if (role === 'new_ldg_name' || role === 'new_ldg_cash') return createTempLedger();
    if (st.tab === 'cond') submitCond(); else if (st.tab === 'buy' || st.tab === 'sell') submitOrder();
  };
  const resetTempLedger = () => { st.tempUniverse = ''; st.creatingLedger = false; };

  function syncActive() {
    if (st.unmounted) return;
    const isOpen = !!sGet().open;
    if (st.wasOpen && !isOpen) resetTempLedger();
    st.wasOpen = isOpen;
    if (!isActive()) { stopPoll(); st.autoPreviewed = false; clearPreview(); dataCache?.abortScope?.(SCOPE); return; }
    const code = currentCode();
    if (code !== st.lastCode) { st.lastCode = code; st.quote = null; st.alerts = []; st.pricePick = null; st.draftPrice = null; st.msg = ''; st.autoPreviewed = false; clearPreview(); renderAll(); }
    else if (!qEl('body')) renderAll();
    if (code && !isUnsupported(code)) { loadContext(false); startPoll(); if (!st.autoPreviewed) st.autoPreviewed = syncPreviewFromForm(); }
    else stopPoll();
  }

  const onGlobalUniverse = () => { if (!st.unmounted && isActive()) { syncLedgerBar(); if (!st.tempUniverse) loadContext(true); } };
  win?.addEventListener?.('panel:sim-universe-change', onGlobalUniverse);
  const evs = [['click', onClick], ['input', onInput], ['change', onChange], ['keydown', onKeyDown]];
  evs.forEach(([k, fn]) => containerEl.addEventListener(k, fn));
  const unsub = store?.on ? store.on(['open', 'code', 'viewMode', 'rightDrawerOpen', 'rightDrawerTab'], syncActive) : () => {};
  syncActive();

  return {
    refresh: (force) => loadContext(!!force), getOrderHeaders: () => orderHeaders(), resetTempLedger,
    syncFallbackPrice() {
      if (st.unmounted || !isActive() || (st.tab !== 'buy' && st.tab !== 'sell')) return false;
      const pi = qEl('price'), fb = priceNow();
      if (pi && !pi.dataset.touched && !num(pi.value) && fb > 0) { pi.value = fmt(fb); syncLive(); }
      if (!st.autoPreviewed) st.autoPreviewed = syncPreviewFromForm();
      return st.autoPreviewed;
    },
    setExternalPrice(px) {
      if (st.unmounted || !isActive()) return;
      const v = num(px); if (!(v > 0)) return;
      if (st.tab === 'buy' || st.tab === 'sell') {
        const pi = qEl('price'); st.draftPrice = v;
        if (pi) { pi.value = fmt(v); pi.dataset.touched = '1'; st.pricePick = null; renderChipState(); syncLive(); }
      } else if (st.tab === 'cond') { const ct = qEl('ctrig'); if (ct) { ct.value = fmt(v); setText('ccost', condCostHint()); } }
    },
    prefill(opts) {
      const o = opts || {};
      if (['buy', 'sell', 'cond', 'list'].includes(o.tab)) st.tab = o.tab;
      else if (o.condType) st.tab = 'cond';
      else if (o.side === 'sell' || o.side === 'buy') st.tab = o.side;
      if (o.condType && Object.prototype.hasOwnProperty.call(COND_LABEL, o.condType)) st.condType = o.condType;
      const px = num(o.price);
      st.pricePick = null; st.draftPrice = (px > 0 && (st.tab === 'buy' || st.tab === 'sell')) ? px : null;
      st.msg = ''; st.autoPreviewed = true; renderAll();
      if (st.tab === 'list') clearPreview();
      else if (px > 0) {
        const el = qEl(st.tab === 'cond' ? 'ctrig' : 'price');
        if (el) { el.value = fmt(px); if (st.tab !== 'cond') el.dataset.touched = '1'; emitPreview(px, st.tab, previewLabel(st.tab, px)); }
      } else st.autoPreviewed = syncPreviewFromForm();
      syncLive(); loadContext(false);
    },
    unmount() {
      if (st.unmounted) return;
      st.unmounted = true; st.seq += 1; stopPoll(); clearPreview(); unsub();
      win?.removeEventListener?.('panel:sim-universe-change', onGlobalUniverse);
      evs.forEach(([k, fn]) => containerEl.removeEventListener(k, fn));
      dataCache?.abortScope?.(SCOPE);
    },
  };
}
