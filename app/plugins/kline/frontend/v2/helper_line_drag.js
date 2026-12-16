/**
 * K线 v2 预警线/交易线防误触双层锁定状态机 & 画布直拖改价引擎（纯 ESM，零裸色值，Node 可单测）。
 */
import { formatDeltaPct } from './overlay_lines.js?v=0.9.72';

export const AUX_LOCK_BUCKETS = Object.freeze(['alert', 'cost', 'order', 'tpsl']);
const NON_PRICE_CONDS = new Set(['time_order', 'trailing_sell', 'rebound_buy', 'signal_buy', 'breakeven_stop', 'ma5_break']);
const BUCKET_RE = { alert: /^alert:/i, cost: /^cost:/i, order: /^ord(er)?:/i, tpsl: /^(d?cond|tpsl):/i };
const num = (v) => (v == null || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const round2 = (v) => Math.max(0.01, Math.round(Number(v) * 100) / 100);
const baseLock = (src, ids) => ({ all: !!src?.all, alert: !!src?.alert, cost: !!src?.cost, order: !!src?.order, tpsl: !!src?.tpsl, ids });

export function panePriceAtY(paneEl, chart, clientY, fallbackH) {
  if (!paneEl || typeof chart?.priceAtY !== 'function') return null;
  const r = paneEl.getBoundingClientRect(), h = num(chart.getMainPaneHeight?.()) || fallbackH || r.height || 360;
  const p = chart.priceAtY(Math.max(8, Math.min(Math.max(24, h - 8), clientY - r.top)));
  return (p != null && Number.isFinite(Number(p)) && Number(p) > 0) ? round2(p) : null;
}
export function attachDocDrag(doc, onMove, onEnd, onCancel) {
  const stop = () => { doc.removeEventListener('pointermove', onMove, true); doc.removeEventListener('pointerup', onUp, true); doc.removeEventListener('pointercancel', onC, true); };
  const onUp = (e) => { stop(); onEnd(e); }, onC = (e) => { stop(); (onCancel || onEnd)(e); };
  doc.addEventListener('pointermove', onMove, true); doc.addEventListener('pointerup', onUp, true); doc.addEventListener('pointercancel', onC, true);
  return stop;
}
export async function postJsonApi(fetchFn, url, body, extraHeaders) {
  const res = await fetchFn(url, { method: 'POST', headers: { 'Content-Type': 'application/json', ...(extraHeaders || {}) }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.detail || data?.error || ('HTTP ' + res.status));
  return data;
}

export const auxBucketOf = (kind) => { const k = String(kind || '').trim().toLowerCase(); return (k === 'cond' || k === 'tpsl') ? 'tpsl' : ((k === 'alert' || k === 'cost' || k === 'order') ? k : ''); };
export const isLinkedPreviewLocked = () => false;

export function readAuxLock(state) {
  const raw = state?.settings?.tools?.auxLock, ids = {};
  if (raw && typeof raw === 'object') {
    if (Array.isArray(raw.lockedIds)) raw.lockedIds.forEach((id) => { const k = String(id || '').trim(); if (k) ids[k] = true; });
    else if (raw.ids && typeof raw.ids === 'object') Object.keys(raw.ids).forEach((k) => { if (raw.ids[k] === true) ids[k] = true; });
  }
  return baseLock(raw, ids);
}
function packAuxLock(lock) {
  const ids = {};
  if (lock?.ids && typeof lock.ids === 'object') Object.keys(lock.ids).forEach((k) => { if (lock.ids[k] === true) ids[k] = true; });
  return { ...baseLock(lock, ids), lockedIds: Object.keys(ids) };
}
export function isHelperLineLocked(state, line) {
  const lock = readAuxLock(state); if (lock.all) return true;
  const isObj = line && typeof line === 'object', bucket = auxBucketOf(isObj ? line.kind : line);
  if (bucket && lock[bucket]) return true;
  const id = isObj && line.id != null ? String(line.id).trim() : '';
  return !!(id && lock.ids[id]);
}
export function describeAuxLockHint(state) {
  const lock = readAuxLock(state);
  if (lock.all || AUX_LOCK_BUCKETS.every((k) => lock[k])) return '🔒已锁';
  return (AUX_LOCK_BUCKETS.some((k) => lock[k]) || Object.keys(lock.ids).length > 0) ? '部分锁' : '';
}
export function canDragHelperLine(ln) {
  if (!ln || typeof ln !== 'object' || !(num(ln.price) > 0)) return false;
  const k = String(ln.kind || '').trim().toLowerCase();
  if (k === 'cost') return true;
  if (k === 'alert') return Boolean(ln.dp_id);
  if (k === 'order') return Boolean(ln.order_id);
  return (k === 'tpsl' || k === 'cond') && Boolean(ln.cond_id) && !NON_PRICE_CONDS.has(String(ln.condType || ''));
}
function lineBelongsToBucket(lineId, bucket, activeLines) {
  const id = String(lineId || '').trim(); if (!id || !bucket) return false;
  const hit = (Array.isArray(activeLines) ? activeLines : []).find((x) => x && String(x.id || '') === id);
  return hit ? auxBucketOf(hit.kind) === bucket : !!BUCKET_RE[bucket]?.test(id);
}
export function setAllAuxLock(state, force) {
  const cur = readAuxLock(state), want = typeof force === 'boolean' ? force : !cur.all;
  return packAuxLock(want ? { ...cur, all: true } : { ids: {} });
}
export function toggleAuxBucketLock(state, bucket, activeLines, force) {
  const b = auxBucketOf(bucket), cur = readAuxLock(state); if (!b) return packAuxLock(cur);
  const want = typeof force === 'boolean' ? force : !(cur.all || cur[b]), next = baseLock(cur, { ...cur.ids });
  Object.keys(next.ids).forEach((id) => { if (lineBelongsToBucket(id, b, activeLines)) delete next.ids[id]; });
  if (want) { next[b] = true; if (AUX_LOCK_BUCKETS.every((k) => next[k])) next.all = true; }
  else if (cur.all) { next.all = false; AUX_LOCK_BUCKETS.forEach((k) => { next[k] = k !== b; }); }
  else next[b] = false;
  return packAuxLock(next);
}
export function toggleSingleLineLock(state, line, activeLines, force) {
  const isObj = line && typeof line === 'object', id = String((isObj ? line.id : line) || '').trim();
  const b = auxBucketOf(isObj ? line.kind : '') || AUX_LOCK_BUCKETS.find((k) => lineBelongsToBucket(id, k, activeLines)) || '', cur = readAuxLock(state);
  if (!id) return b ? toggleAuxBucketLock(state, b, activeLines, force) : packAuxLock(cur);
  const want = typeof force === 'boolean' ? force : !isHelperLineLocked(state, { id, kind: b }), next = baseLock(cur, { ...cur.ids });
  if (want) { next.ids[id] = true; return packAuxLock(next); }
  delete next.ids[id];
  const expandOthers = () => b && (Array.isArray(activeLines) ? activeLines : []).forEach((ln) => { const lid = String(ln?.id || '').trim(); if (lid && lid !== id && auxBucketOf(ln?.kind) === b) next.ids[lid] = true; });
  if (next.all) { next.all = false; AUX_LOCK_BUCKETS.forEach((k) => { next[k] = Boolean(b && k !== b); }); expandOthers(); }
  else if (b && next[b]) { next[b] = false; expandOthers(); }
  return packAuxLock(next);
}
export function applyAuxLock(store, nextLock) {
  if (typeof store?.applySettings !== 'function') return null;
  const st = store.get?.();
  if (st?.settings?.tools && Object.prototype.hasOwnProperty.call(st.settings.tools, 'auxLock')) delete st.settings.tools.auxLock;
  return store.applySettings({ tools: { auxLock: nextLock } });
}
export function resolveDraggedAlertType(origTypeOrOp, newPrice, lastPrice, alerts, selfDpId) {
  const rawT = String(origTypeOrOp || '').trim(), orig = (rawT === 'PRICE_ABOVE' || rawT === '>') ? 'PRICE_ABOVE' : 'PRICE_BELOW';
  const np = num(newPrice), lp = num(lastPrice); if (!(np > 0) || !(lp > 0)) return orig;
  const want = np >= lp ? 'PRICE_ABOVE' : 'PRICE_BELOW'; if (want === orig) return orig;
  const hasOther = (Array.isArray(alerts) ? alerts : []).some((a) => a?.kind === 'price' && a.dp_id && String(a.dp_id) !== String(selfDpId || '') && ((a.raw_kind === 'PRICE_ABOVE' || a.op === '>') ? 'PRICE_ABOVE' : 'PRICE_BELOW') === want);
  return hasOther ? orig : want;
}

export function createHelperLineDragController(deps) {
  const d = deps || {}, doc = d.doc || (typeof document !== 'undefined' ? document : null);
  if (!doc) return { beginLineDrag: () => false, cancel: () => {}, isActive: () => false, getDraggingId: () => null, cancelOrder: () => Promise.resolve(false), cancelCond: () => Promise.resolve(false), destroy: () => {} };
  let destroyed = false, active = null, dragOff = null;
  const fetchFn = (u, o) => { const f = d.fetch || (typeof fetch === 'function' ? fetch : null); return f ? f(u, o) : Promise.reject(new Error('fetch unavailable')); };
  const postJson = (url, body, withHdr) => postJsonApi(fetchFn, url, body, withHdr ? (d.getOrderHeaders?.() || {}) : null);
  const writeAlertApi = async (body) => { const data = await postJson('/api/p/alert/alert/write', body); if (!data || data.ok === false) throw new Error(data?.error || data?.detail || '预警写入失败'); return data; };
  const clearListeners = () => { if (dragOff) { dragOff(); dragOff = null; } };
  const getPaneInfo = (k) => (k === 'intraday' && d.intradayPane && d.intradayChart ? { key: 'intraday', el: d.intradayPane, chart: d.intradayChart } : { key: 'candle', el: d.candlePane, chart: d.candleChart });
  const lastPrice = () => { const p = num(d.getLastPrice?.()); return p > 0 ? p : null; };

  function updateDragPreview(session) {
    const { raw, curPrice } = session, lp = lastPrice(), dt = lp ? formatDeltaPct(curPrice, lp) : '', suf = `${curPrice.toFixed(2)}${dt ? ' ' + dt : ''}`;
    if (session.kind === 'alert') {
      const nextT = resolveDraggedAlertType(raw.raw_kind || (raw.op === '>' ? 'PRICE_ABOVE' : 'PRICE_BELOW'), curPrice, lp, d.getAlerts?.(), raw.dp_id);
      session.alertType = nextT; d.onPreviewLine?.(curPrice, 'alert', `${nextT === 'PRICE_ABOVE' ? '突破' : '跌破'} ${suf}`);
    } else if (session.kind === 'order') {
      const isBuy = raw.side !== 'sell'; d.onPreviewLine?.(curPrice, isBuy ? 'buy' : 'sell', `${isBuy ? '委买' : '委卖'} ${suf}`);
    } else {
      const ct = String(raw.condType || 'stop_loss'), isTp = /take_profit|breakout_buy|rebound_buy/.test(ct);
      d.onPreviewLine?.(curPrice, isTp ? 'tp' : 'sl', `${ct === 'take_profit' ? '止盈' : (ct === 'stop_loss' ? '止损' : '条件')} ${suf}`);
    }
  }
  async function commitAlertDrag(session, code, name) {
    const { raw, origPrice, curPrice } = session, oldDpId = raw.dp_id, origType = (raw.raw_kind === 'PRICE_ABOVE' || raw.op === '>') ? 'PRICE_ABOVE' : 'PRICE_BELOW';
    const newType = session.alertType || resolveDraggedAlertType(origType, curPrice, lastPrice(), d.getAlerts?.(), oldDpId);
    const applyOpt = (px, tp) => { d.onOptimisticAlertUpdate?.(oldDpId, { price: px, value: px, raw_kind: tp, op: tp === 'PRICE_ABOVE' ? '>' : '<' }); d.onSyncLines?.(); };
    const addPayload = (tp, val) => ({ action: 'add', code, name, type: tp, value: val, source: 'kline', window: '09:35-14:55' });
    applyOpt(curPrice, newType); let removed = false;
    try {
      if (newType === origType) { await writeAlertApi({ action: 'remove', dp_id: oldDpId }); removed = true; if ((await writeAlertApi(addPayload(newType, curPrice))).duplicate) throw new Error('该方向预警已存在'); }
      else { if ((await writeAlertApi(addPayload(newType, curPrice))).duplicate) throw new Error('目标方向已存在预警'); await writeAlertApi({ action: 'remove', dp_id: oldDpId }).catch(() => {}); }
      d.onToast?.(`已移动预警至 ${newType === 'PRICE_ABOVE' ? '突破' : '跌破'} ¥${curPrice.toFixed(2)}`, 'ok'); await d.onReloadAlerts?.(code); return true;
    } catch (err) {
      if (removed) await writeAlertApi(addPayload(origType, origPrice)).catch(() => {});
      applyOpt(origPrice, origType); d.onToast?.('移动预警失败：' + (err?.message || err), 'err'); await d.onReloadAlerts?.(code); return false;
    }
  }
  async function runSwapDrag({ optUpdate, cancelUrl, cancelBody, addUrl, makeBody, origPrice, curPrice, okMsg, errPrefix }) {
    optUpdate?.(curPrice); d.onSyncLines?.(); let cancelled = false;
    try {
      await postJson(cancelUrl, cancelBody, true); cancelled = true;
      await postJson(addUrl, makeBody(curPrice, false), true);
      d.onToast?.(okMsg, 'ok'); await d.onRefreshOrders?.(); return true;
    } catch (err) {
      if (cancelled) await postJson(addUrl, makeBody(origPrice, true), true).catch(() => {});
      optUpdate?.(origPrice); d.onSyncLines?.(); d.onToast?.(errPrefix + (err?.message || err), 'err'); await d.onRefreshOrders?.(); return false;
    }
  }
  function finishDrag(cancelled) {
    clearListeners(); if (!active) return;
    const session = active; active = null; d.onClearPreview?.();
    if (cancelled || !session.moved || round2(session.curPrice) === round2(session.origPrice)) { if (session.moved) d.onSyncLines?.(); return; }
    const st = d.getState?.(), code = String(st?.code || '').trim().toUpperCase(), name = String(st?.name || '');
    if (!code) { d.onSyncLines?.(); return; }
    const { raw, origPrice, curPrice } = session;
    if (session.kind === 'alert') { commitAlertDrag(session, code, name); return; }
    const qty = Math.max(100, Math.floor(Number(raw.qty) || 100));
    if (session.kind === 'order') {
      const side = raw.side === 'sell' ? 'sell' : 'buy';
      runSwapDrag({ optUpdate: (px) => d.onOptimisticOrderUpdate?.(raw.order_id, px), cancelUrl: '/api/order/cancel', cancelBody: { order_id: raw.order_id }, addUrl: '/api/order/place', makeBody: (px, rb) => ({ code, name, side, qty, price: px, order_type: 'limit', note: rb ? 'kline_line_drag_rollback' : 'kline_line_drag' }), origPrice, curPrice, okMsg: `已改挂${side === 'sell' ? '卖单' : '买单'}至 ¥${curPrice.toFixed(2)} × ${qty}股`, errPrefix: '挂单改价失败：' });
    } else {
      const ct = String(raw.condType || 'stop_loss'), ot = raw.order_type || 'market', cc = Math.max(1, Number(raw.confirm_count) || 1);
      runSwapDrag({ optUpdate: (px) => d.onOptimisticCondUpdate?.(raw.cond_id, px), cancelUrl: '/api/condition/cancel', cancelBody: { cond_id: raw.cond_id }, addUrl: '/api/condition/add', makeBody: (px) => ({ code, name, type: ct, qty, trigger_price: px, order_type: ot, confirm_count: cc, note: 'kline_line_drag', ...(ot === 'limit' ? { limit_price: px } : {}), ...(raw.valid_until ? { valid_until: raw.valid_until } : {}), ...(num(raw.buffer_atr) > 0 ? { buffer_atr: Number(raw.buffer_atr) } : {}) }), origPrice, curPrice, okMsg: `已调整${ct === 'take_profit' ? '止盈' : (ct === 'stop_loss' ? '止损' : '条件')}单至 ¥${curPrice.toFixed(2)}`, errPrefix: '条件单改价失败：' });
    }
  }
  function beginLineDrag(paneKey, ev, hit) {
    if (destroyed || !hit || hit.locked) return false;
    const raw = hit.raw || hit;
    if (isHelperLineLocked(d.getState?.(), raw) || !canDragHelperLine(raw) || raw.kind === 'cost') return false;
    const info = getPaneInfo(paneKey); if (!info.el || !info.chart) return false;
    const origPrice = round2(hit.price || raw.price); clearListeners();
    active = { paneKey: info.key, paneEl: info.el, chart: info.chart, id: String(hit.id || raw.id || ''), kind: raw.kind === 'cond' ? 'tpsl' : raw.kind, raw, startY: Number(ev?.clientY) || 0, origPrice, curPrice: origPrice, moved: false, alertType: null };
    dragOff = attachDocDrag(doc, (me) => {
      if (!active) return;
      if (!active.moved) { if (Math.abs((Number(me?.clientY) || 0) - active.startY) < 3) return; active.moved = true; d.onBeforeDrag?.(); d.onSyncLines?.(); }
      const np = panePriceAtY(active.paneEl, active.chart, me.clientY);
      if (np != null) { active.curPrice = np; updateDragPreview(active); }
    }, () => finishDrag(false), () => finishDrag(true));
    return true;
  }
  const runCancel = async (url, body, okMsg, errPrefix) => {
    try { await postJson(url, body, true); d.onToast?.(okMsg, 'ok'); await d.onRefreshOrders?.(); return true; }
    catch (e) { d.onToast?.(errPrefix + (e?.message || e), 'err'); return false; }
  };
  const win = doc.defaultView || (typeof window !== 'undefined' ? window : null);
  const onKey = (ev) => {
    if (ev.key !== 'Escape' || !active || (typeof d.isActive === 'function' && !d.isActive()) || (d.embedded && win?.__v2Overlay?.top?.())) return;
    ev.preventDefault(); ev.stopPropagation(); finishDrag(true);
  };
  doc.addEventListener('keydown', onKey, true);

  return {
    beginLineDrag, cancel: () => finishDrag(true), isActive: () => !!active, getDraggingId: () => (active?.moved ? active.id : null),
    cancelOrder: (id) => (id ? runCancel('/api/order/cancel', { order_id: id }, '已撤挂单', '撤单失败：') : Promise.resolve(false)),
    cancelCond: (id) => (id ? runCancel('/api/condition/cancel', { cond_id: id }, '已撤条件单', '撤条件单失败：') : Promise.resolve(false)),
    destroy() { if (!destroyed) { destroyed = true; finishDrag(true); doc.removeEventListener('keydown', onKey, true); } },
  };
}
