/**
 * K线 v2 下单抽屉 · 统一三段仓位条、临时账本切换与本票/全市场委托成交视图（纯 ESM，零裸色值）。
 */
import { esc, fmt, num } from './theme.js?v=0.9.72';

const STATUS_CN = Object.freeze({ REPORTED: '挂单', PARTIAL: '部成', FILLED: '已成', CANCELLED: '已撤', REJECTED: '已拒', ACTIVE: '监控', TRIGGERED: '已触发', EXPIRED: '已过期', FAILED: '失败' });
const clampPct = (v) => Math.max(0, Math.min(100, Number.isFinite(v) ? v : 0));
const money = (v) => { const n = num(v); return n == null ? '—' : Math.round(n).toLocaleString('zh-CN'); };
const shortTime = (t) => { const s = String(t || '').trim(); return s.length >= 8 ? s.slice(-8, -3) : (s.length >= 5 ? s.slice(-5) : s); };
const isActiveOrd = (o) => o && (o.status === 'REPORTED' || o.status === 'PARTIAL');

export function normalizeTsCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.includes('.') || !/^\d{6}$/.test(s)) return s;
  const h = s[0];
  return (h === '6' || h === '5' || h === '9') ? (/^92\d{4}$/.test(s) ? `${s}.BJ` : `${s}.SH`) : ((h === '4' || h === '8') ? `${s}.BJ` : `${s}.SZ`);
}
export const sameStock = (a, b) => { const na = normalizeTsCode(a), nb = normalizeTsCode(b); return Boolean(na && nb && na === nb); };
const findPosition = (ledger, code) => {
  const ps = ledger?.positions; if (!ps || !code) return null;
  if (Array.isArray(ps)) return ps.find((p) => p && sameStock(p.code || p.ts_code, code)) || null;
  return typeof ps === 'object' ? (ps[code] || ps[normalizeTsCode(code)] || ps[Object.keys(ps).find((k) => sameStock(k, code))] || null) : null;
};

export function computePositionAllocation(ledger, code, orders) {
  const scope = code ? 'stock' : 'all', a = (ledger && !ledger.__error && ledger.ok !== false && ledger.account) ? ledger.account : null, totalAsset = a ? num(a.total_asset) : null;
  if (!(totalAsset > 0)) return { ready: false, scope, heldPct: 0, pendingPct: 0, availPct: 0, totalAsset: null };
  const pctOf = (v) => clampPct((Math.max(0, v) / totalAsset) * 100), availPct = pctOf(num(a.available_cash) ?? 0);
  if (scope === 'all') return { ready: true, scope: 'all', totalAsset, availPct, heldPct: pctOf(num(a.market_value) ?? 0), pendingPct: pctOf(num(a.frozen_cash) ?? 0) };
  const pos = findPosition(ledger, code), stockMv = pos ? Math.max(0, num(pos.market_value) ?? ((num(pos.qty) || 0) * (num(pos.price) || num(pos.cost_price) || 0))) : 0;
  const pendSrc = (Array.isArray(orders) && orders.length)
    ? orders.filter((o) => isActiveOrd(o) && sameStock(o.ts_code || o.code, code) && String(o.side || '').toUpperCase() === 'BUY')
    : (Array.isArray(ledger?.book?.active) ? ledger.book.active : []).filter((o) => o?.kind === 'order' && sameStock(o.code || o.ts_code, code) && String(o.side || '').toUpperCase() === 'BUY');
  const pendAmt = pendSrc.reduce((sum, o) => { const rem = Math.max(0, (num(o.qty) || 0) - (num(o.filled_qty) || 0)), px = num(o.limit_price) ?? num(o.price) ?? 0; return sum + (rem > 0 && px > 0 ? rem * px : 0); }, 0);
  return { ready: true, scope: 'stock', heldPct: pctOf(stockMv), pendingPct: pctOf(pendAmt), availPct, totalAsset };
}

export function renderPositionBarHtml(alloc, opts) {
  const al = alloc || { ready: false, scope: 'stock', heldPct: 0, pendingPct: 0, availPct: 0 }, isAll = (opts?.scope || al.scope) === 'all';
  const lblHeld = isAll ? '已有' : '本票', lblPend = isAll ? '冻结' : '委托', pTxt = (v) => (al.ready ? `${v.toFixed(1)}%` : '—');
  const w1 = al.ready ? clampPct(al.heldPct) : 0, w2 = al.ready ? Math.min(clampPct(al.pendingPct), Math.max(0, 100 - w1)) : 0, w3 = al.ready ? Math.min(clampPct(al.availPct), Math.max(0, 100 - w1 - w2)) : 0;
  const segs = [['is-held', lblHeld, al.heldPct, w1], ['is-pend', lblPend, al.pendingPct, w2], ['is-avail', '可用', al.availPct, w3]];
  return `<div class="klv2-posbar" data-scope="${isAll ? 'all' : 'stock'}"><div class="klv2-posbar-hd">${segs.map(([c, lb, v]) => `<span class="klv2-pos-it"><i class="klv2-pos-dot ${c}" aria-hidden="true"></i>${lb} <b>${pTxt(v)}</b></span>`).join('')}</div><div class="klv2-posbar-track" role="img" aria-label="${lblHeld} ${pTxt(al.heldPct)}，${lblPend} ${pTxt(al.pendingPct)}，可用 ${pTxt(al.availPct)}">${segs.map(([c, , , w]) => `<span class="klv2-posbar-seg ${c}" style="width:${w.toFixed(1)}%"></span>`).join('')}</div></div>`;
}

export function resolveLedgerState(universes, globalUid, tempUid, isReplay, multiEnabled = true) {
  if (!multiEnabled) return { isReplay: !!isReplay, multiEnabled: false, globalUid: '', tempUid: '', isTemp: false, headers: {}, options: [{ uid: '', label: '默认（主模拟盘）' }], activeLabel: '默认（主模拟盘）' };
  const gUid = String(globalUid || '').trim(), tUid = String(tempUid || '').trim();
  const normU = (Array.isArray(universes) ? universes : []).filter((u) => u && (u.uid || u.id)).map((u) => ({ uid: String(u.uid || u.id || '').trim(), name: String(u.name || u.title || u.uid || u.id || '').trim() })).filter((u) => u.uid);
  const isDef = (uid) => !uid || ['paper', 'default', 'legacy', 'live_default'].includes(uid);
  const defMatch = gUid ? normU.find((u) => u.uid === gUid) : normU.find((u) => u.uid === 'live_default' || u.uid === 'paper');
  const options = [{ uid: '', label: `默认（${defMatch ? defMatch.name : (gUid || '主模拟盘')}）` }], seen = new Set(['']);
  if (gUid && !isDef(gUid)) { options.push({ uid: 'paper', label: '主模拟盘' }); seen.add('paper'); }
  normU.forEach((u) => { if ((gUid && u.uid === gUid) || (!gUid && isDef(u.uid)) || (gUid && !isDef(gUid) && u.uid === 'live_default') || seen.has(u.uid)) return; seen.add(u.uid); options.push({ uid: u.uid, label: u.name }); });
  const effectiveTemp = (!isReplay && tUid && options.some((o) => o.uid === tUid)) ? tUid : '', isTemp = Boolean(effectiveTemp);
  return { isReplay: !!isReplay, multiEnabled: true, globalUid: gUid, tempUid: effectiveTemp, isTemp, headers: isTemp ? { 'X-Sim-Universe': effectiveTemp } : {}, options, activeLabel: (options.find((o) => o.uid === effectiveTemp) || options[0]).label };
}

export function renderLedgerHeaderHtml(ledgerState, creatingNew) {
  const ls = ledgerState || { isReplay: false, multiEnabled: true, tempUid: '', isTemp: false, options: [{ uid: '', label: '默认（主模拟盘）' }] };
  if (ls.isReplay) return '<div class="klv2-ldg-bar"><span class="klv2-rk">账本</span><span class="klv2-tag mut">时光回放</span></div>';
  if (!ls.multiEnabled) return '';
  const optsHtml = ls.options.map((o) => `<option value="${esc(o.uid)}"${o.uid === ls.tempUid ? ' selected' : ''}>${esc(o.label)}</option>`).join('') + '<option value="__new__">+ 新建账本…</option>';
  const createBox = creatingNew ? '<div class="klv2-ldg-new"><input class="klv2-input" data-el="new_ldg_name" type="text" maxlength="20" placeholder="账本名称（如：打板实验）"><div class="klv2-ldg-new-row"><input class="klv2-input" data-el="new_ldg_cash" type="number" step="50000" min="10000" value="500000" aria-label="初始资金"><button type="button" class="klv2-mini-btn is-on" data-act="ldg_create">创建</button><button type="button" class="klv2-mini-btn" data-act="ldg_cancel">取消</button></div></div>' : '';
  return `<div class="klv2-ldg-bar${ls.isTemp ? ' is-temp' : ''}"><span class="klv2-rk">账本</span><select class="klv2-select klv2-ldg-sel" data-el="ledger" aria-label="临时选择账本">${optsHtml}</select>${ls.isTemp ? '<button type="button" class="klv2-ldg-badge" data-act="ldg_reset" title="仅当前K线会话生效，关闭K线自动恢复默认">临时 · 恢复</button>' : ''}</div>${createBox}`;
}

const stockBtnHtml = (code, name) => { const c = normalizeTsCode(code), label = (name && name !== c) ? name : c.replace(/\.(SH|SZ|BJ)$/i, ''); return `<button type="button" class="klv2-ord-stk" data-act="jumpstock" data-code="${esc(c)}" data-name="${esc(name || '')}" title="切换至 ${esc(label)} (${esc(c)})">${esc(label)}</button>`; };
function ordRowHtml(row, showStock, isPend) {
  const isBuy = String(row.side || '').toUpperCase() === 'BUY', qty = isPend ? (Math.max(0, (num(row.qty) || 0) - (num(row.filled_qty) || 0)) || (num(row.qty) || 0)) : row.qty;
  const status = isPend ? esc(STATUS_CN[row.status] || row.status) : `${esc(row.status)}${shortTime(row.time) ? ` ${esc(shortTime(row.time))}` : ''}`;
  return `<div class="klv2-ord-row${isPend ? ' is-pend' : ''}">${showStock ? stockBtnHtml(row.ts_code || row.code, row.name) : ''}<span class="${isBuy ? 'is-up' : 'is-down'}" style="font-weight:700">${isBuy ? '买' : '卖'}</span><span>${fmt(isPend ? (row.limit_price ?? row.price) : row.price)}</span><span>×${money(qty)}</span><span class="klv2-rk" style="margin-left:auto">${status}</span>${isPend ? `<button type="button" class="klv2-mini-btn" data-act="ocancel" data-id="${esc(row.paper_order_id || row.id)}">撤</button>` : ''}</div>`;
}
function collectHistory(ledger, ordList, code) {
  const hit = (c) => !code || sameStock(c, code), out = [];
  (Array.isArray(ledger?.trades) ? ledger.trades : []).forEach((t) => { if (t && hit(t.code || t.ts_code)) out.push({ time: t.time || t.ts || '', code: t.code || t.ts_code || '', name: t.name || '', side: String(t.side || '').toUpperCase(), price: num(t.price), qty: num(t.qty), status: '已成' }); });
  ordList.forEach((o) => { if (o && !isActiveOrd(o) && o.status !== 'FILLED' && hit(o.ts_code || o.code)) out.push({ time: o.updated_at || o.created_at || o.time || '', code: o.ts_code || o.code || '', name: o.name || '', side: String(o.side || '').toUpperCase(), price: num(o.filled_price) ?? num(o.limit_price) ?? num(o.price), qty: num(o.qty), status: STATUS_CN[o.status] || o.status || '—' }); });
  return out.sort((a, b) => String(b.time).localeCompare(String(a.time)));
}

export function renderStockRecentHtml(code, ledger, orders) {
  const ordList = Array.isArray(orders) ? orders : [], active = ordList.filter((o) => isActiveOrd(o) && sameStock(o.ts_code || o.code, code)), hist = collectHistory(ledger, ordList, code);
  const rows = active.slice(0, 4).map((o) => ordRowHtml(o, false, true)).concat(hist.slice(0, Math.max(2, 6 - Math.min(4, active.length))).map((h) => ordRowHtml(h, false, false)));
  return `<div class="klv2-rsec klv2-ord-recent"><div class="klv2-rsec-hd"><span>最近委托/成交 · ${active.length + hist.length}</span>${active.length > 1 ? `<button type="button" class="klv2-mini-btn" data-act="cancelall">撤本票 ${active.length}</button>` : ''}</div>${rows.length ? rows.join('') : '<div class="klv2-empty">本票暂无最近委托或成交</div>'}</div>`;
}
export function renderAllRecordsHtml({ ledger, orders, conds, alerts, condRowHtml, alertDesc }) {
  const ordList = Array.isArray(orders) ? orders : [], activeOrders = ordList.filter(isActiveOrd), flow = collectHistory(ledger, ordList, ''), actConds = (Array.isArray(conds) ? conds : []).filter((c) => c?.status === 'ACTIVE'), alList = Array.isArray(alerts) ? alerts : [];
  const sec = (hd, body, extra = '') => `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>${hd}</span>${extra}</div>${body}</div>`;
  return renderPositionBarHtml(computePositionAllocation(ledger, '', ordList), { scope: 'all' })
    + sec(`全部活跃委托 · ${activeOrders.length} 笔`, activeOrders.length ? activeOrders.slice(0, 30).map((o) => ordRowHtml(o, true, true)).join('') : '<div class="klv2-empty">暂无活跃委托</div>', activeOrders.length ? `<button type="button" class="klv2-mini-btn" data-act="cancelall_all">全撤 ${activeOrders.length}</button>` : '')
    + sec(`全部成交与委托 · ${flow.length} 笔`, flow.length ? flow.slice(0, 30).map((f) => ordRowHtml(f, true, false)).join('') : '<div class="klv2-empty">暂无成交或历史委托</div>')
    + sec(`全部活跃条件单 · ${actConds.length} 条`, actConds.length ? actConds.slice(0, 20).map((c) => (typeof condRowHtml === 'function' ? condRowHtml(c, true) : '')).join('') : '<div class="klv2-empty">暂无活跃条件单</div>')
    + sec(`本票价格预警 · ${alList.length} 条`, alList.length ? alList.map((a) => `<div class="klv2-ord-row"><span style="flex:1">${esc(typeof alertDesc === 'function' ? alertDesc(a) : '')}</span><span class="klv2-rk">${a.enabled ? '启用' : '停用'}</span><button type="button" class="klv2-mini-btn" data-act="adel" data-dp="${esc(a.dp_id)}">删</button></div>`).join('') : '<div class="klv2-empty">暂无价格预警</div>');
}
