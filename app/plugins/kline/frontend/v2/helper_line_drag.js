/**
 * K线 v2 预警线/交易线防误触双层锁定状态机 & 画布直拖改价引擎（纯 ESM，零裸色值，Node 可单测）。
 * 覆盖：alert（价格预警）、cost（持仓成本）、order（委托挂单）、tpsl/cond（止盈止损与触发条件单）及联动预览手柄。
 */

import { formatDeltaPct } from './overlay_lines.js?v=0.9.72';

export const AUX_LOCK_BUCKETS = Object.freeze(['alert', 'cost', 'order', 'tpsl']);

const NON_PRICE_CONDS = new Set(['time_order', 'trailing_sell', 'rebound_buy', 'signal_buy', 'breakeven_stop', 'ma5_break']);
const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const round2 = (v) => Math.max(0.01, Math.round(Number(v) * 100) / 100);

/** 将辅助线 kind 归一到四大锁定分类桶（cond 统一归入 tpsl）。 */
export function auxBucketOf(kind) {
  const k = String(kind || '').trim().toLowerCase();
  if (k === 'cond' || k === 'tpsl') return 'tpsl';
  return (k === 'alert' || k === 'cost' || k === 'order') ? k : '';
}

/** 读取当前辅助线锁定快照（默认全部未锁定 false，纯函数，Node 可单测）。 */
export function readAuxLock(state) {
  const raw = state?.settings?.tools?.auxLock;
  const ids = {};
  if (raw && typeof raw === 'object') {
    if (Array.isArray(raw.lockedIds)) {
      raw.lockedIds.forEach((id) => { const k = String(id || '').trim(); if (k) ids[k] = true; });
    } else if (raw.ids && typeof raw.ids === 'object') {
      Object.keys(raw.ids).forEach((k) => { if (raw.ids[k] === true) ids[k] = true; });
    }
  }
  return {
    all: !!(raw && raw.all),
    alert: !!(raw && raw.alert),
    cost: !!(raw && raw.cost),
    order: !!(raw && raw.order),
    tpsl: !!(raw && raw.tpsl),
    ids,
  };
}

function packAuxLock(lock) {
  const cleanIds = {};
  if (lock && lock.ids && typeof lock.ids === 'object') {
    Object.keys(lock.ids).forEach((k) => { if (lock.ids[k] === true) cleanIds[k] = true; });
  }
  return {
    all: !!(lock && lock.all),
    alert: !!(lock && lock.alert),
    cost: !!(lock && lock.cost),
    order: !!(lock && lock.order),
    tpsl: !!(lock && lock.tpsl),
    ids: cleanIds,
    lockedIds: Object.keys(cleanIds),
  };
}

/** 判定单条辅助线是否处于防误触锁定态（总锁 || 分类锁 || 单线锁）。 */
export function isHelperLineLocked(state, line) {
  const lock = readAuxLock(state);
  if (lock.all) return true;
  const isObj = line && typeof line === 'object';
  const bucket = auxBucketOf(isObj ? line.kind : line);
  if (bucket && lock[bucket]) return true;
  const id = isObj && line.id != null ? String(line.id).trim() : '';
  return !!(id && lock.ids[id]);
}

/** 判定下单抽屉联动预览虚线的画布拖线手柄（.klv2-drag-strip）是否因防误触锁而隐藏。 */
export function isLinkedPreviewLocked(state, side) {
  const lock = readAuxLock(state);
  if (lock.all) return true;
  const s = String(side || 'buy').trim().toLowerCase();
  const bucket = (s === 'tp' || s === 'sl' || s === 'cond') ? 'tpsl' : (s === 'alert' ? 'alert' : 'order');
  return !!lock[bucket];
}

/** 生成右键菜单「交易与辅助线」右侧锁定状态短提示（'🔒已锁' / '部分锁' / ''）。 */
export function describeAuxLockHint(state) {
  const lock = readAuxLock(state);
  if (lock.all || AUX_LOCK_BUCKETS.every((k) => lock[k])) return '🔒已锁';
  if (AUX_LOCK_BUCKETS.some((k) => lock[k]) || Object.keys(lock.ids).length > 0) return '部分锁';
  return '';
}

/** 判定未锁定状态下某条辅助线是否具备画布上下拖拽交互能力（纯函数）。 */
export function canDragHelperLine(ln) {
  if (!ln || typeof ln !== 'object' || !(num(ln.price) > 0)) return false;
  const k = String(ln.kind || '').trim().toLowerCase();
  if (k === 'cost') return true;
  if (k === 'alert') return Boolean(ln.dp_id);
  if (k === 'order') return Boolean(ln.order_id);
  if (k === 'tpsl' || k === 'cond') return Boolean(ln.cond_id) && !NON_PRICE_CONDS.has(String(ln.condType || ''));
  return false;
}

function lineBelongsToBucket(lineId, bucket, activeLines) {
  const id = String(lineId || '').trim();
  if (!id || !bucket) return false;
  const hit = (Array.isArray(activeLines) ? activeLines : []).find((x) => x && String(x.id || '') === id);
  if (hit) return auxBucketOf(hit.kind) === bucket;
  if (bucket === 'alert') return /^alert:/i.test(id);
  if (bucket === 'cost') return /^cost:/i.test(id);
  if (bucket === 'order') return /^ord(er)?:/i.test(id);
  if (bucket === 'tpsl') return /^(d?cond|tpsl):/i.test(id);
  return false;
}

/** 一键锁定全部辅助线 / 解锁全部辅助线（解锁全部时彻底清零所有分类锁与单线锁）。 */
export function setAllAuxLock(state, force) {
  const cur = readAuxLock(state);
  const want = typeof force === 'boolean' ? force : !cur.all;
  if (!want) return packAuxLock({ all: false, alert: false, cost: false, order: false, tpsl: false, ids: {} });
  return packAuxLock({ all: true, alert: cur.alert, cost: cur.cost, order: cur.order, tpsl: cur.tpsl, ids: cur.ids });
}

/** 按分类切换锁定；若当前 all:true 而解锁某一类，自动拆解为其余三类 true、当前类 false。 */
export function toggleAuxBucketLock(state, bucket, activeLines, force) {
  const b = auxBucketOf(bucket);
  const cur = readAuxLock(state);
  if (!b) return packAuxLock(cur);
  const eff = !!(cur.all || cur[b]);
  const want = typeof force === 'boolean' ? force : !eff;
  const next = { all: cur.all, alert: cur.alert, cost: cur.cost, order: cur.order, tpsl: cur.tpsl, ids: Object.assign({}, cur.ids) };
  Object.keys(next.ids).forEach((id) => { if (lineBelongsToBucket(id, b, activeLines)) delete next.ids[id]; });
  if (want) {
    next[b] = true;
    if (AUX_LOCK_BUCKETS.every((k) => next[k])) next.all = true;
  } else if (cur.all) {
    next.all = false;
    AUX_LOCK_BUCKETS.forEach((k) => { next[k] = k !== b; });
  } else {
    next[b] = false;
  }
  return packAuxLock(next);
}

/** 单根辅助线切换锁定；若因总锁或分类锁处于锁定态而点「解锁此线」，智能展开其余线使本线立即解锁可拖。 */
export function toggleSingleLineLock(state, line, activeLines, force) {
  const isObj = line && typeof line === 'object';
  const id = String((isObj ? line.id : line) || '').trim();
  const b = auxBucketOf(isObj ? line.kind : '') || AUX_LOCK_BUCKETS.find((k) => lineBelongsToBucket(id, k, activeLines)) || '';
  const cur = readAuxLock(state);
  if (!id) return b ? toggleAuxBucketLock(state, b, activeLines, force) : packAuxLock(cur);
  const eff = isHelperLineLocked(state, { id, kind: b });
  const want = typeof force === 'boolean' ? force : !eff;
  const next = { all: cur.all, alert: cur.alert, cost: cur.cost, order: cur.order, tpsl: cur.tpsl, ids: Object.assign({}, cur.ids) };
  if (want) {
    next.ids[id] = true;
    return packAuxLock(next);
  }
  delete next.ids[id];
  const expandOthersInBucket = () => {
    if (!b) return;
    (Array.isArray(activeLines) ? activeLines : []).forEach((ln) => {
      const lid = String(ln?.id || '').trim();
      if (lid && lid !== id && auxBucketOf(ln?.kind) === b) next.ids[lid] = true;
    });
  };
  if (next.all) {
    next.all = false;
    AUX_LOCK_BUCKETS.forEach((k) => { next[k] = Boolean(b && k !== b); });
    expandOthersInBucket();
  } else if (b && next[b]) {
    next[b] = false;
    expandOthersInBucket();
  }
  return packAuxLock(next);
}

/** 将最新 auxLock 写入 store.applySettings 持久化（兼容 deepAssign 清空单线 ids）。 */
export function applyAuxLock(store, nextLock) {
  if (!store || typeof store.applySettings !== 'function') return null;
  const st = typeof store.get === 'function' ? store.get() : null;
  if (st?.settings?.tools && Object.prototype.hasOwnProperty.call(st.settings.tools, 'auxLock')) {
    delete st.settings.tools.auxLock;
  }
  return store.applySettings({ tools: { auxLock: nextLock } });
}

/** 智能解析拖动中价格预警线的目标方向（跨现价自动切突破/跌破，若另一方向已有独立预警则保持原方向不覆盖）。 */
export function resolveDraggedAlertType(origTypeOrOp, newPrice, lastPrice, alerts, selfDpId) {
  const rawT = String(origTypeOrOp || '').trim();
  const orig = (rawT === 'PRICE_ABOVE' || rawT === '>') ? 'PRICE_ABOVE' : 'PRICE_BELOW';
  const np = num(newPrice), lp = num(lastPrice);
  if (!(np > 0) || !(lp > 0)) return orig;
  const want = np >= lp ? 'PRICE_ABOVE' : 'PRICE_BELOW';
  if (want === orig) return orig;
  const hasOther = (Array.isArray(alerts) ? alerts : []).some((a) => {
    if (!a || a.kind !== 'price' || !a.dp_id || String(a.dp_id) === String(selfDpId || '')) return false;
    const dir = (a.raw_kind === 'PRICE_ABOVE' || a.op === '>') ? 'PRICE_ABOVE' : 'PRICE_BELOW';
    return dir === want;
  });
  return hasOther ? orig : want;
}

/** 已存在价格预警线 / 委托挂单线 / 止盈止损条件线的画布直拖改价控制器（兼容 K 线 + 分时双端）。 */
export function createHelperLineDragController(deps) {
  const d = deps || {}, doc = d.doc || (typeof document !== 'undefined' ? document : null);
  if (!doc) {
    return { beginLineDrag: () => false, cancel: () => {}, isActive: () => false, getDraggingId: () => null, cancelOrder: () => Promise.resolve(false), cancelCond: () => Promise.resolve(false), destroy: () => {} };
  }
  let destroyed = false, active = null, dragOff = null;
  const fetchFn = (url, opt) => {
    const f = d.fetch || (typeof fetch === 'function' ? fetch : null);
    if (!f) return Promise.reject(new Error('fetch unavailable'));
    return f(url, opt);
  };
  const orderHeaders = () => (typeof d.getOrderHeaders === 'function' ? (d.getOrderHeaders() || {}) : {});
  async function postJson(url, body, withOrderHdr) {
    const headers = Object.assign({ 'Content-Type': 'application/json' }, withOrderHdr ? orderHeaders() : {});
    const res = await fetchFn(url, { method: 'POST', headers, body: JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error((data && (data.detail || data.error)) || ('HTTP ' + res.status));
    return data;
  }
  async function writeAlertApi(body) {
    const data = await postJson('/api/p/alert/alert/write', body);
    if (!data || data.ok === false) throw new Error((data && (data.error || data.detail)) || '预警写入失败');
    return data;
  }
  const clearListeners = () => { if (dragOff) { dragOff(); dragOff = null; } };
  const getPaneInfo = (paneKey) => (paneKey === 'intraday' && d.intradayPane && d.intradayChart ? { key: 'intraday', el: d.intradayPane, chart: d.intradayChart } : { key: 'candle', el: d.candlePane, chart: d.candleChart });
  const priceFromClientY = (paneEl, chart, clientY) => {
    if (!paneEl || !chart || typeof chart.priceAtY !== 'function') return null;
    const r = paneEl.getBoundingClientRect(), p = chart.priceAtY(Math.max(8, Math.min(Math.max(24, r.height - 8), clientY - r.top)));
    return (p != null && Number.isFinite(Number(p)) && Number(p) > 0) ? round2(p) : null;
  };
  const lastPrice = () => { const p = num(d.getLastPrice?.()); return p > 0 ? p : null; };
  const currentCode = () => String(d.getState?.()?.code || '').trim().toUpperCase();
  const currentName = () => String(d.getState?.()?.name || '');

  function updateDragPreview(session) {
    const { raw, curPrice } = session, lp = lastPrice(), dt = lp ? formatDeltaPct(curPrice, lp) : '';
    if (session.kind === 'alert') {
      const origT = raw.raw_kind || (raw.op === '>' ? 'PRICE_ABOVE' : 'PRICE_BELOW');
      const nextT = resolveDraggedAlertType(origT, curPrice, lp, d.getAlerts?.(), raw.dp_id);
      session.alertType = nextT;
      const pfx = nextT === 'PRICE_ABOVE' ? '突破' : '跌破';
      d.onPreviewLine?.(curPrice, 'alert', `${pfx} ${curPrice.toFixed(2)}${dt ? ' ' + dt : ''}`);
    } else if (session.kind === 'order') {
      const isBuy = raw.side !== 'sell';
      d.onPreviewLine?.(curPrice, isBuy ? 'buy' : 'sell', `${isBuy ? '委买' : '委卖'} ${curPrice.toFixed(2)}${dt ? ' ' + dt : ''}`);
    } else {
      const ct = String(raw.condType || 'stop_loss');
      const isTp = /take_profit|breakout_buy|rebound_buy/.test(ct);
      const pfx = ct === 'take_profit' ? '止盈' : (ct === 'stop_loss' ? '止损' : '条件');
      d.onPreviewLine?.(curPrice, isTp ? 'tp' : 'sl', `${pfx} ${curPrice.toFixed(2)}${dt ? ' ' + dt : ''}`);
    }
  }

  async function commitAlertDrag(session, code, name) {
    const { raw, origPrice, curPrice } = session, oldDpId = raw.dp_id;
    const origType = (raw.raw_kind === 'PRICE_ABOVE' || raw.op === '>') ? 'PRICE_ABOVE' : 'PRICE_BELOW';
    const newType = session.alertType || resolveDraggedAlertType(origType, curPrice, lastPrice(), d.getAlerts?.(), oldDpId);
    d.onOptimisticAlertUpdate?.(oldDpId, { price: curPrice, value: curPrice, raw_kind: newType, op: newType === 'PRICE_ABOVE' ? '>' : '<' });
    d.onSyncLines?.();
    const addPayload = (tp, val) => ({ action: 'add', code, name, type: tp, value: val, source: 'kline', window: '09:35-14:55' });
    if (newType === origType) {
      let removed = false;
      try {
        await writeAlertApi({ action: 'remove', dp_id: oldDpId });
        removed = true;
        const j = await writeAlertApi(addPayload(newType, curPrice));
        if (j.duplicate) throw new Error('该方向预警已存在');
      } catch (err) {
        if (removed) await writeAlertApi(addPayload(origType, origPrice)).catch(() => {});
        d.onOptimisticAlertUpdate?.(oldDpId, { price: origPrice, value: origPrice, raw_kind: origType, op: origType === 'PRICE_ABOVE' ? '>' : '<' });
        d.onSyncLines?.();
        d.onToast?.('移动预警失败：' + (err?.message || err), 'err');
        await d.onReloadAlerts?.(code);
        return false;
      }
    } else {
      try {
        const j = await writeAlertApi(addPayload(newType, curPrice));
        if (j.duplicate) throw new Error('目标方向已存在预警');
        await writeAlertApi({ action: 'remove', dp_id: oldDpId }).catch(() => {});
      } catch (err) {
        d.onOptimisticAlertUpdate?.(oldDpId, { price: origPrice, value: origPrice, raw_kind: origType, op: origType === 'PRICE_ABOVE' ? '>' : '<' });
        d.onSyncLines?.();
        d.onToast?.('移动预警失败：' + (err?.message || err), 'err');
        await d.onReloadAlerts?.(code);
        return false;
      }
    }
    d.onToast?.(`已移动预警至 ${newType === 'PRICE_ABOVE' ? '突破' : '跌破'} ¥${curPrice.toFixed(2)}`, 'ok');
    await d.onReloadAlerts?.(code);
    return true;
  }

  async function commitOrderDrag(session, code, name) {
    const { raw, origPrice, curPrice } = session, orderId = raw.order_id;
    const side = raw.side === 'sell' ? 'sell' : 'buy', qty = Math.max(100, Math.floor(Number(raw.qty) || 100));
    d.onOptimisticOrderUpdate?.(orderId, curPrice);
    d.onSyncLines?.();
    let cancelled = false;
    try {
      await postJson('/api/order/cancel', { order_id: orderId }, true);
      cancelled = true;
      await postJson('/api/order/place', { code, name, side, qty, price: curPrice, order_type: 'limit', note: 'kline_line_drag' }, true);
      d.onToast?.(`已改挂${side === 'sell' ? '卖单' : '买单'}至 ¥${curPrice.toFixed(2)} × ${qty}股`, 'ok');
      await d.onRefreshOrders?.();
      return true;
    } catch (err) {
      if (cancelled) await postJson('/api/order/place', { code, name, side, qty, price: origPrice, order_type: 'limit', note: 'kline_line_drag_rollback' }, true).catch(() => {});
      d.onOptimisticOrderUpdate?.(orderId, origPrice);
      d.onSyncLines?.();
      d.onToast?.('挂单改价失败：' + (err?.message || err), 'err');
      await d.onRefreshOrders?.();
      return false;
    }
  }

  async function commitCondDrag(session, code, name) {
    const { raw, origPrice, curPrice } = session, condId = raw.cond_id;
    const condType = String(raw.condType || 'stop_loss'), qty = Math.max(100, Math.floor(Number(raw.qty) || 100));
    const orderType = raw.order_type || 'market', confirmCount = Math.max(1, Number(raw.confirm_count) || 1);
    const mkBody = (px) => {
      const b = { code, name, type: condType, qty, trigger_price: px, order_type: orderType, confirm_count: confirmCount, note: 'kline_line_drag' };
      if (orderType === 'limit') b.limit_price = px;
      if (raw.valid_until) b.valid_until = raw.valid_until;
      if (num(raw.buffer_atr) > 0) b.buffer_atr = Number(raw.buffer_atr);
      return b;
    };
    d.onOptimisticCondUpdate?.(condId, curPrice);
    d.onSyncLines?.();
    let cancelled = false;
    try {
      await postJson('/api/condition/cancel', { cond_id: condId }, true);
      cancelled = true;
      await postJson('/api/condition/add', mkBody(curPrice), true);
      const lbl = condType === 'take_profit' ? '止盈' : (condType === 'stop_loss' ? '止损' : '条件');
      d.onToast?.(`已调整${lbl}单至 ¥${curPrice.toFixed(2)}`, 'ok');
      await d.onRefreshOrders?.();
      return true;
    } catch (err) {
      if (cancelled) await postJson('/api/condition/add', mkBody(origPrice), true).catch(() => {});
      d.onOptimisticCondUpdate?.(condId, origPrice);
      d.onSyncLines?.();
      d.onToast?.('条件单改价失败：' + (err?.message || err), 'err');
      await d.onRefreshOrders?.();
      return false;
    }
  }

  function finishDrag(cancelled) {
    clearListeners();
    if (!active) return;
    const session = active;
    active = null;
    d.onClearPreview?.();
    if (cancelled || !session.moved || round2(session.curPrice) === round2(session.origPrice)) {
      if (session.moved) d.onSyncLines?.();
      return;
    }
    const code = currentCode(), name = currentName();
    if (!code) { d.onSyncLines?.(); return; }
    if (session.kind === 'alert') commitAlertDrag(session, code, name);
    else if (session.kind === 'order') commitOrderDrag(session, code, name);
    else commitCondDrag(session, code, name);
  }

  function beginLineDrag(paneKey, ev, hit) {
    if (destroyed || !hit || hit.locked) return false;
    const raw = hit.raw || hit;
    if (isHelperLineLocked(d.getState?.(), raw) || !canDragHelperLine(raw) || raw.kind === 'cost') return false;
    const info = getPaneInfo(paneKey);
    if (!info.el || !info.chart) return false;
    const origPrice = round2(hit.price || raw.price);
    const kind = raw.kind === 'cond' ? 'tpsl' : raw.kind;
    clearListeners();
    active = { paneKey: info.key, paneEl: info.el, chart: info.chart, id: String(hit.id || raw.id || ''), kind, raw, startY: Number(ev?.clientY) || 0, origPrice, curPrice: origPrice, moved: false, alertType: null };
    const onMove = (me) => {
      if (!active) return;
      if (!active.moved) {
        if (Math.abs((Number(me?.clientY) || 0) - active.startY) < 3) return;
        active.moved = true;
        d.onBeforeDrag?.();
        d.onSyncLines?.();
      }
      const np = priceFromClientY(active.paneEl, active.chart, me.clientY);
      if (np == null) return;
      active.curPrice = np;
      updateDragPreview(active);
    };
    const onUp = () => finishDrag(false);
    const onCancel = () => finishDrag(true);
    doc.addEventListener('pointermove', onMove, true);
    doc.addEventListener('pointerup', onUp, true);
    doc.addEventListener('pointercancel', onCancel, true);
    dragOff = () => {
      doc.removeEventListener('pointermove', onMove, true);
      doc.removeEventListener('pointerup', onUp, true);
      doc.removeEventListener('pointercancel', onCancel, true);
    };
    return true;
  }

  async function cancelOrder(orderId) {
    if (!orderId) return false;
    try { await postJson('/api/order/cancel', { order_id: orderId }, true); d.onToast?.('已撤挂单', 'ok'); await d.onRefreshOrders?.(); return true; }
    catch (e) { d.onToast?.('撤单失败：' + (e?.message || e), 'err'); return false; }
  }
  async function cancelCond(condId) {
    if (!condId) return false;
    try { await postJson('/api/condition/cancel', { cond_id: condId }, true); d.onToast?.('已撤条件单', 'ok'); await d.onRefreshOrders?.(); return true; }
    catch (e) { d.onToast?.('撤条件单失败：' + (e?.message || e), 'err'); return false; }
  }

  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
  const onKey = (ev) => {
    if (ev.key !== 'Escape' || !active) return;
    if ((typeof d.isActive === 'function' && !d.isActive()) || (d.embedded && win?.__v2Overlay?.top?.())) return;
    ev.preventDefault(); ev.stopPropagation(); finishDrag(true);
  };
  doc.addEventListener('keydown', onKey, true);

  return {
    beginLineDrag,
    cancel: () => finishDrag(true),
    isActive: () => !!active,
    getDraggingId: () => (active && active.moved ? active.id : null),
    cancelOrder,
    cancelCond,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      finishDrag(true);
      doc.removeEventListener('keydown', onKey, true);
    },
  };
}
