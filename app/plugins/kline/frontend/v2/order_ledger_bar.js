/**
 * K线 v2 下单抽屉 · 统一三段仓位条、临时账本切换与本票/全市场委托成交视图（纯 ESM，零裸色值，Node 可单测）。
 * 唯一数据源：GET /api/ledger?mode=paper（与仪表盘 hero.js::computePositionMetrics 100% 同口径，不新造口径）。
 */

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const STATUS_CN = Object.freeze({
  REPORTED: '挂单', PARTIAL: '部成', FILLED: '已成', CANCELLED: '已撤', REJECTED: '已拒',
  ACTIVE: '监控', TRIGGERED: '已触发', EXPIRED: '已过期', FAILED: '失败',
});

const num = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const clampPct = (v) => Math.max(0, Math.min(100, Number.isFinite(v) ? v : 0));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const fmt = (v, d = 2) => { const n = num(v); return n == null ? '—' : n.toFixed(d); };
const money = (v) => { const n = num(v); return n == null ? '—' : Math.round(n).toLocaleString('zh-CN'); };
const shortTime = (t) => { const s = String(t || '').trim(); return s.length >= 8 ? s.slice(-8, -3) : (s.length >= 5 ? s.slice(-5) : s); };

export function normalizeTsCode(code) {
  const s = String(code || '').trim().toUpperCase();
  if (!s || s.indexOf('.') >= 0 || !/^\d{6}$/.test(s)) return s;
  const h = s.charAt(0);
  if (h === '6' || h === '5' || h === '9') return (/^92\d{4}$/.test(s) ? s + '.BJ' : s + '.SH');
  if (h === '4' || h === '8') return s + '.BJ';
  return s + '.SZ';
}

export function sameStock(a, b) {
  const na = normalizeTsCode(a), nb = normalizeTsCode(b);
  return Boolean(na && nb && na === nb);
}

function findPosition(ledger, code) {
  const ps = ledger && ledger.positions;
  if (!ps || !code) return null;
  if (Array.isArray(ps)) return ps.find((p) => p && sameStock(p.code || p.ts_code, code)) || null;
  if (typeof ps === 'object') {
    const direct = ps[code] || ps[normalizeTsCode(code)];
    if (direct) return direct;
    const hitKey = Object.keys(ps).find((k) => sameStock(k, code));
    return hitKey ? ps[hitKey] : null;
  }
  return null;
}

/**
 * 计算三段仓位占比（唯一数据源 /api/ledger?mode=paper）。
 * - scope='all'（记录页 / 仪表盘）：已有=market_value/total_asset, 冻结=frozen_cash/total_asset, 可用=available_cash/total_asset
 * - scope='stock'（买入页）：本票已有=pos(code).market_value/total_asset, 本票委托=活跃买单委托额/total_asset, 可用=available_cash/total_asset
 */
export function computePositionAllocation(ledger, code, orders) {
  const scope = code ? 'stock' : 'all';
  const ok = ledger && !ledger.__error && ledger.ok !== false && ledger.account;
  const a = ok ? ledger.account : null;
  const totalAsset = a ? num(a.total_asset) : null;
  if (!(totalAsset > 0)) {
    return { ready: false, scope, heldPct: 0, pendingPct: 0, availPct: 0, totalAsset: null };
  }
  const availCash = Math.max(0, num(a.available_cash) ?? 0);
  const availPct = clampPct((availCash / totalAsset) * 100);

  if (scope === 'all') {
    const mv = Math.max(0, num(a.market_value) ?? 0);
    const frz = Math.max(0, num(a.frozen_cash) ?? 0);
    return {
      ready: true,
      scope: 'all',
      heldPct: clampPct((mv / totalAsset) * 100),
      pendingPct: clampPct((frz / totalAsset) * 100),
      availPct,
      totalAsset,
    };
  }

  const pos = findPosition(ledger, code);
  const stockMv = pos
    ? Math.max(0, num(pos.market_value) ?? ((num(pos.qty) || 0) * (num(pos.price) || num(pos.cost_price) || 0)))
    : 0;
  const heldPct = clampPct((stockMv / totalAsset) * 100);

  const bookActive = Array.isArray(ledger?.book?.active) ? ledger.book.active : null;
  const pendSrc = (Array.isArray(orders) && orders.length)
    ? orders.filter((o) => o && sameStock(o.ts_code || o.code, code) && String(o.side || '').toUpperCase() === 'BUY'
      && (o.status === 'REPORTED' || o.status === 'PARTIAL'))
    : (bookActive || []).filter((o) => o && o.kind === 'order' && sameStock(o.code || o.ts_code, code)
      && String(o.side || '').toUpperCase() === 'BUY');

  let pendAmt = 0;
  for (let i = 0; i < pendSrc.length; i += 1) {
    const o = pendSrc[i];
    const rem = Math.max(0, (num(o.qty) || 0) - (num(o.filled_qty) || 0));
    const px = num(o.limit_price) ?? num(o.price) ?? 0;
    if (rem > 0 && px > 0) pendAmt += rem * px;
  }
  const pendingPct = clampPct((pendAmt / totalAsset) * 100);
  return { ready: true, scope: 'stock', heldPct, pendingPct, availPct, totalAsset };
}

/** 极简百分比三段仓位条（仅上方展示百分比，不堆砌文字）。 */
export function renderPositionBarHtml(alloc, opts) {
  const al = alloc || { ready: false, scope: 'stock', heldPct: 0, pendingPct: 0, availPct: 0 };
  const isAll = (opts && opts.scope ? opts.scope : al.scope) === 'all';
  const lblHeld = isAll ? '已有' : '本票';
  const lblPend = isAll ? '冻结' : '委托';
  const pTxt = (v) => (al.ready ? v.toFixed(1) + '%' : '—');
  const w1 = al.ready ? clampPct(al.heldPct) : 0;
  const w2 = al.ready ? Math.min(clampPct(al.pendingPct), Math.max(0, 100 - w1)) : 0;
  const w3 = al.ready ? Math.min(clampPct(al.availPct), Math.max(0, 100 - w1 - w2)) : 0;
  return `<div class="klv2-posbar" data-scope="${isAll ? 'all' : 'stock'}">`
    + `<div class="klv2-posbar-hd">`
    + `<span class="klv2-pos-it"><i class="klv2-pos-dot is-held" aria-hidden="true"></i>${lblHeld} <b>${pTxt(al.heldPct)}</b></span>`
    + `<span class="klv2-pos-it"><i class="klv2-pos-dot is-pend" aria-hidden="true"></i>${lblPend} <b>${pTxt(al.pendingPct)}</b></span>`
    + `<span class="klv2-pos-it"><i class="klv2-pos-dot is-avail" aria-hidden="true"></i>可用 <b>${pTxt(al.availPct)}</b></span>`
    + `</div>`
    + `<div class="klv2-posbar-track" role="img" aria-label="${lblHeld} ${pTxt(al.heldPct)}，${lblPend} ${pTxt(al.pendingPct)}，可用 ${pTxt(al.availPct)}">`
    + `<span class="klv2-posbar-seg is-held" style="width:${w1.toFixed(1)}%"></span>`
    + `<span class="klv2-posbar-seg is-pend" style="width:${w2.toFixed(1)}%"></span>`
    + `<span class="klv2-posbar-seg is-avail" style="width:${w3.toFixed(1)}%"></span>`
    + `</div></div>`;
}

/** 解析当前临时账本选项与请求头（仅当前 K 线会话生效，绝不改全局 activeUniverse）。 */
export function resolveLedgerState(universes, globalUid, tempUid, isReplay, multiEnabled = true) {
  if (!multiEnabled) {
    return { isReplay: !!isReplay, multiEnabled: false, globalUid: '', tempUid: '', isTemp: false, headers: {}, options: [{ uid: '', label: '默认（主模拟盘）' }], activeLabel: '默认（主模拟盘）' };
  }
  const gUid = String(globalUid || '').trim();
  const tUid = String(tempUid || '').trim();
  const list = Array.isArray(universes) ? universes.filter((u) => u && (u.uid || u.id)) : [];
  const normU = list.map((u) => ({
    uid: String(u.uid || u.id || '').trim(),
    name: String(u.name || u.title || u.uid || u.id || '').trim(),
  })).filter((u) => u.uid);

  const isDefaultAlias = (uid) => !uid || uid === 'paper' || uid === 'default' || uid === 'legacy' || uid === 'live_default';
  const defMatch = gUid ? normU.find((u) => u.uid === gUid) : normU.find((u) => u.uid === 'live_default' || u.uid === 'paper');
  const defaultName = defMatch ? defMatch.name : (gUid || '主模拟盘');

  const options = [{ uid: '', label: `默认（${defaultName}）` }];
  const seen = new Set(['']);
  if (gUid && !isDefaultAlias(gUid)) {
    options.push({ uid: 'paper', label: '主模拟盘' });
    seen.add('paper');
  }
  normU.forEach((u) => {
    if (gUid && u.uid === gUid) return;
    if (!gUid && isDefaultAlias(u.uid)) return;
    if (gUid && !isDefaultAlias(gUid) && u.uid === 'live_default') return;
    if (seen.has(u.uid)) return;
    seen.add(u.uid);
    options.push({ uid: u.uid, label: u.name });
  });

  const effectiveTemp = (!isReplay && tUid && options.some((o) => o.uid === tUid)) ? tUid : '';
  const isTemp = Boolean(effectiveTemp);
  const headers = isTemp ? { 'X-Sim-Universe': effectiveTemp } : {};
  const activeOption = options.find((o) => o.uid === effectiveTemp) || options[0];
  return { isReplay: !!isReplay, multiEnabled: true, globalUid: gUid, tempUid: effectiveTemp, isTemp, headers, options, activeLabel: activeOption.label };
}

export function renderLedgerHeaderHtml(ledgerState, creatingNew) {
  const ls = ledgerState || { isReplay: false, multiEnabled: true, tempUid: '', isTemp: false, options: [{ uid: '', label: '默认（主模拟盘）' }] };
  if (ls.isReplay) {
    return `<div class="klv2-ldg-bar"><span class="klv2-rk">账本</span><span class="klv2-tag mut">时光回放</span></div>`;
  }
  if (!ls.multiEnabled) return '';
  const optsHtml = ls.options.map((o) => `<option value="${esc(o.uid)}"${o.uid === ls.tempUid ? ' selected' : ''}>${esc(o.label)}</option>`).join('')
    + `<option value="__new__">+ 新建账本…</option>`;
  const createBox = creatingNew
    ? `<div class="klv2-ldg-new">`
      + `<input class="klv2-input" data-el="new_ldg_name" type="text" maxlength="20" placeholder="账本名称（如：打板实验）">`
      + `<div class="klv2-ldg-new-row">`
      + `<input class="klv2-input" data-el="new_ldg_cash" type="number" step="50000" min="10000" value="500000" aria-label="初始资金">`
      + `<button type="button" class="klv2-mini-btn is-on" data-act="ldg_create">创建</button>`
      + `<button type="button" class="klv2-mini-btn" data-act="ldg_cancel">取消</button>`
      + `</div></div>`
    : '';
  return `<div class="klv2-ldg-bar${ls.isTemp ? ' is-temp' : ''}">`
    + `<span class="klv2-rk">账本</span>`
    + `<select class="klv2-select klv2-ldg-sel" data-el="ledger" aria-label="临时选择账本">${optsHtml}</select>`
    + (ls.isTemp ? `<button type="button" class="klv2-ldg-badge" data-act="ldg_reset" title="仅当前K线会话生效，关闭K线自动恢复默认">临时 · 恢复</button>` : '')
    + `</div>${createBox}`;
}

function stockBtnHtml(code, name) {
  const c = normalizeTsCode(code);
  const label = (name && name !== c) ? name : c.replace(/\.(SH|SZ|BJ)$/i, '');
  return `<button type="button" class="klv2-ord-stk" data-act="jumpstock" data-code="${esc(c)}" data-name="${esc(name || '')}" title="切换至 ${esc(label)} (${esc(c)})">${esc(label)}</button>`;
}

/** 确认买入/卖出下方 · 本票最近委托与成交（含直撤）。 */
export function renderStockRecentHtml(code, ledger, orders) {
  const ordList = Array.isArray(orders) ? orders : [];
  const active = ordList.filter((o) => o && sameStock(o.ts_code || o.code, code) && (o.status === 'REPORTED' || o.status === 'PARTIAL'));
  const trades = (Array.isArray(ledger?.trades) ? ledger.trades : []).filter((t) => t && sameStock(t.code || t.ts_code, code));
  const pastOrd = ordList.filter((o) => o && sameStock(o.ts_code || o.code, code) && o.status !== 'REPORTED' && o.status !== 'PARTIAL' && o.status !== 'FILLED');

  const rows = [];
  active.slice(0, 4).forEach((o) => {
    const isBuy = String(o.side || '').toUpperCase() === 'BUY';
    const rem = Math.max(0, (num(o.qty) || 0) - (num(o.filled_qty) || 0)) || (num(o.qty) || 0);
    rows.push(`<div class="klv2-ord-row is-pend">`
      + `<span class="${isBuy ? 'is-up' : 'is-down'}" style="font-weight:700">${isBuy ? '买' : '卖'}</span>`
      + `<span>${fmt(o.limit_price ?? o.price)}</span><span>×${money(rem)}</span>`
      + `<span class="klv2-rk" style="margin-left:auto">${esc(STATUS_CN[o.status] || o.status)}</span>`
      + `<button type="button" class="klv2-mini-btn" data-act="ocancel" data-id="${esc(o.paper_order_id || o.id)}">撤</button></div>`);
  });

  const hist = [];
  trades.forEach((t) => hist.push({
    time: t.time || t.ts || '', side: String(t.side || '').toUpperCase(),
    price: num(t.price), qty: num(t.qty), status: '已成',
  }));
  pastOrd.forEach((o) => hist.push({
    time: o.updated_at || o.created_at || o.time || '', side: String(o.side || '').toUpperCase(),
    price: num(o.filled_price) ?? num(o.limit_price) ?? num(o.price), qty: num(o.qty),
    status: STATUS_CN[o.status] || o.status || '—',
  }));
  hist.sort((a, b) => String(b.time).localeCompare(String(a.time)));

  const room = Math.max(2, 6 - rows.length);
  hist.slice(0, room).forEach((h) => {
    const isBuy = h.side === 'BUY';
    rows.push(`<div class="klv2-ord-row">`
      + `<span class="${isBuy ? 'is-up' : 'is-down'}" style="font-weight:700">${isBuy ? '买' : '卖'}</span>`
      + `<span>${fmt(h.price)}</span><span>×${money(h.qty)}</span>`
      + `<span class="klv2-rk" style="margin-left:auto">${esc(h.status)}${shortTime(h.time) ? ' ' + esc(shortTime(h.time)) : ''}</span></div>`);
  });

  const totalCnt = active.length + hist.length;
  return `<div class="klv2-rsec klv2-ord-recent">`
    + `<div class="klv2-rsec-hd"><span>最近委托/成交 · ${totalCnt}</span>`
    + (active.length > 1 ? `<button type="button" class="klv2-mini-btn" data-act="cancelall">撤本票 ${active.length}</button>` : '')
    + `</div>`
    + (rows.length ? rows.join('') : '<div class="klv2-empty">本票暂无最近委托或成交</div>')
    + `</div>`;
}

/** 记录页 · 全市场三段仓位条 + 所有票的活跃委托 / 成交与历史委托 / 条件单 / 本票预警。 */
export function renderAllRecordsHtml({ ledger, orders, conds, alerts, condRowHtml, alertDesc }) {
  const ordList = Array.isArray(orders) ? orders : [];
  const activeOrders = ordList.filter((o) => o && (o.status === 'REPORTED' || o.status === 'PARTIAL'));
  const posAlloc = computePositionAllocation(ledger, '', ordList);
  const posBar = renderPositionBarHtml(posAlloc, { scope: 'all' });

  const activeRows = !activeOrders.length
    ? '<div class="klv2-empty">暂无活跃委托</div>'
    : activeOrders.slice(0, 30).map((o) => {
      const isBuy = String(o.side || '').toUpperCase() === 'BUY';
      const rem = Math.max(0, (num(o.qty) || 0) - (num(o.filled_qty) || 0)) || (num(o.qty) || 0);
      return `<div class="klv2-ord-row is-pend">`
        + stockBtnHtml(o.ts_code || o.code, o.name)
        + `<span class="${isBuy ? 'is-up' : 'is-down'}" style="font-weight:700">${isBuy ? '买' : '卖'}</span>`
        + `<span>${fmt(o.limit_price ?? o.price)}</span><span>×${money(rem)}</span>`
        + `<span class="klv2-rk" style="margin-left:auto">${esc(STATUS_CN[o.status] || o.status)}</span>`
        + `<button type="button" class="klv2-mini-btn" data-act="ocancel" data-id="${esc(o.paper_order_id || o.id)}">撤</button></div>`;
    }).join('');

  const flow = [];
  (Array.isArray(ledger?.trades) ? ledger.trades : []).forEach((t) => {
    if (!t) return;
    flow.push({
      time: t.time || t.ts || '', code: t.code || t.ts_code || '', name: t.name || '',
      side: String(t.side || '').toUpperCase(), price: num(t.price), qty: num(t.qty), status: '已成',
    });
  });
  ordList.filter((o) => o && o.status !== 'REPORTED' && o.status !== 'PARTIAL' && o.status !== 'FILLED').forEach((o) => {
    flow.push({
      time: o.updated_at || o.created_at || o.time || '', code: o.ts_code || o.code || '', name: o.name || '',
      side: String(o.side || '').toUpperCase(), price: num(o.filled_price) ?? num(o.limit_price) ?? num(o.price),
      qty: num(o.qty), status: STATUS_CN[o.status] || o.status || '—',
    });
  });
  flow.sort((a, b) => String(b.time).localeCompare(String(a.time)));

  const flowRows = !flow.length
    ? '<div class="klv2-empty">暂无成交或历史委托</div>'
    : flow.slice(0, 30).map((f) => {
      const isBuy = f.side === 'BUY';
      return `<div class="klv2-ord-row">`
        + stockBtnHtml(f.code, f.name)
        + `<span class="${isBuy ? 'is-up' : 'is-down'}" style="font-weight:700">${isBuy ? '买' : '卖'}</span>`
        + `<span>${fmt(f.price)}</span><span>×${money(f.qty)}</span>`
        + `<span class="klv2-rk" style="margin-left:auto">${esc(f.status)}${shortTime(f.time) ? ' ' + esc(shortTime(f.time)) : ''}</span></div>`;
    }).join('');

  const actConds = (Array.isArray(conds) ? conds : []).filter((c) => c && c.status === 'ACTIVE');
  const condRows = !actConds.length
    ? '<div class="klv2-empty">暂无活跃条件单</div>'
    : actConds.slice(0, 20).map((c) => (typeof condRowHtml === 'function' ? condRowHtml(c, true) : '')).join('');

  const alList = Array.isArray(alerts) ? alerts : [];
  const alertRows = !alList.length
    ? '<div class="klv2-empty">暂无价格预警</div>'
    : alList.map((a) => (
      `<div class="klv2-ord-row"><span style="flex:1">${esc(typeof alertDesc === 'function' ? alertDesc(a) : '')}</span><span class="klv2-rk">${a.enabled ? '启用' : '停用'}</span>`
      + `<button type="button" class="klv2-mini-btn" data-act="adel" data-dp="${esc(a.dp_id)}">删</button></div>`
    )).join('');

  return posBar
    + `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>全部活跃委托 · ${activeOrders.length} 笔</span>`
    + (activeOrders.length ? `<button type="button" class="klv2-mini-btn" data-act="cancelall_all">全撤 ${activeOrders.length}</button>` : '')
    + `</div>${activeRows}</div>`
    + `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>全部成交与委托 · ${flow.length} 笔</span></div>${flowRows}</div>`
    + `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>全部活跃条件单 · ${actConds.length} 条</span></div>${condRows}</div>`
    + `<div class="klv2-rsec"><div class="klv2-rsec-hd"><span>本票价格预警 · ${alList.length} 条</span></div>${alertRows}</div>`;
}
