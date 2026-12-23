// app/web/shell_sim_ledger.js · 顶栏「净值」下拉持仓卡片（人类与多桌宠同股合并、三信号紧凑展示、切股与去道场分离）

const STOP_TYPES = new Set(['stop_loss', 'trailing_sell', 'trailing_stop']);
const POP_ID = 'sim-ledger-popover';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fin = (v) => (v === null || v === undefined || v === '' ? null : (Number.isFinite(Number(v)) ? Number(v) : null));
const normCode = (raw) => String(raw || '').trim().toUpperCase();
const shortCode = (code) => String(code || '').split('.')[0] || String(code || '');

function fmtPct(v, signed = true) {
  const n = fin(v);
  if (n === null) return '-';
  return `${signed && n > 0 ? '+' : ''}${n.toFixed(2)}%`;
}

function resolveStopPrice(pos, condOrders) {
  const code = normCode(pos?.ts_code || pos?.code);
  const active = Array.isArray(condOrders)
    ? condOrders.filter((c) => c && normCode(c.ts_code || c.code) === code && String(c.status || 'ACTIVE').toUpperCase() === 'ACTIVE' && String(c.side || 'SELL').toUpperCase() === 'SELL')
    : [];
  const stopCo = active.find((c) => STOP_TYPES.has(String(c.type || '').toLowerCase()) && fin(c.trigger_price) > 0);
  if (stopCo) return { price: fin(stopCo.trigger_price), source: 'cond' };
  const sl = fin(pos?.stop_loss_1r);
  return sl !== null && sl > 0 ? { price: sl, source: '1r' } : { price: null, source: '' };
}

export function computeStopDistancePct(lastPrice, stopPrice) {
  const lp = fin(lastPrice), sp = fin(stopPrice);
  if (lp === null || sp === null || lp <= 0 || sp <= 0) return null;
  return ((lp - sp) / lp) * 100;
}

export function groupHoldingsByStock(accounts) {
  const byCode = new Map();
  let pendingCount = 0;
  let condCount = 0;
  const list = Array.isArray(accounts) ? accounts : [];

  for (const acct of list) {
    if (!acct || typeof acct !== 'object') continue;
    const pends = Array.isArray(acct.pendingOrders) ? acct.pendingOrders : (Array.isArray(acct.pending_orders) ? acct.pending_orders : []);
    const conds = Array.isArray(acct.condOrders) ? acct.condOrders : (Array.isArray(acct.cond_orders) ? acct.cond_orders : []);
    pendingCount += pends.filter((o) => o && ['PENDING', 'PARTIAL', 'OPEN', 'SUBMITTED'].includes(String(o.status || 'PENDING').toUpperCase())).length;
    condCount += conds.filter((c) => c && String(c.status || 'ACTIVE').toUpperCase() === 'ACTIVE').length;

    const positions = Array.isArray(acct.positions) ? acct.positions : [];
    for (const pos of positions) {
      if (!pos || typeof pos !== 'object') continue;
      const code = normCode(pos.ts_code || pos.code);
      if (!code) continue;
      const qty = fin(pos.qty) ?? 0;
      if (qty <= 0 && pos.qty !== undefined && pos.qty !== null) continue;
      const lp = fin(pos.last_price) ?? fin(pos.price);
      const ac = fin(pos.avg_cost);
      const mv = fin(pos.market_value) ?? (lp !== null && qty > 0 ? lp * qty : null);
      const pnlPct = fin(pos.pnl_pct) ?? (lp !== null && ac !== null && ac > 0 ? ((lp / ac) - 1) * 100 : null);
      const stop = resolveStopPrice(pos, conds);
      const stopDist = computeStopDistancePct(lp, stop.price);

      let row = byCode.get(code);
      if (!row) {
        row = {
          ts_code: code,
          name: String(pos.name || shortCode(code)),
          last_price: lp,
          total_mv: 0,
          weighted_pnl: 0,
          pnl_sum: 0,
          pnl_cnt: 0,
          pnl_pct: null,
          stop_price: null,
          stop_dist_pct: null,
          holders: [],
        };
        byCode.set(code, row);
      }
      if (!row.name && pos.name) row.name = String(pos.name);
      if (row.last_price === null && lp !== null) row.last_price = lp;
      if (pnlPct !== null) {
        if (mv !== null && mv > 0) {
          row.total_mv += mv;
          row.weighted_pnl += mv * pnlPct;
        }
        row.pnl_sum += pnlPct;
        row.pnl_cnt += 1;
      }
      if (stopDist !== null && Number.isFinite(stopDist) && (row.stop_dist_pct === null || Math.abs(stopDist) < Math.abs(row.stop_dist_pct))) {
        row.stop_price = stop.price;
        row.stop_dist_pct = stopDist;
      }
      row.holders.push({
        id: String(acct.id || (acct.isHuman ? 'human' : 'pet')),
        name: String(acct.name || (acct.isHuman ? '我' : 'AI')),
        isHuman: Boolean(acct.isHuman),
        avatarHtml: String(acct.avatarHtml || ''),
        pnl_pct: pnlPct,
        stop_price: stop.price,
      });
    }
  }

  const rows = Array.from(byCode.values()).map((r) => ({
    ...r,
    pnl_pct: r.total_mv > 0 ? (r.weighted_pnl / r.total_mv) : (r.pnl_cnt > 0 ? r.pnl_sum / r.pnl_cnt : null),
  }));
  rows.sort((a, b) => (b.holders.length - a.holders.length) || ((b.total_mv || 0) - (a.total_mv || 0)) || a.ts_code.localeCompare(b.ts_code));
  return { rows, pendingCount, condCount };
}

function renderHolderAvatar(h) {
  const tip = `${h.name}${h.pnl_pct !== null ? ` (${fmtPct(h.pnl_pct)})` : ''}${h.stop_price ? ` · 止${h.stop_price.toFixed(2)}` : ''}`;
  if (h.isHuman) {
    return `<span class="sim-ledger-av is-human" title="${esc(tip)}" aria-label="${esc(h.name)}">我</span>`;
  }
  const inner = h.avatarHtml || esc((h.name || 'A').slice(0, 1));
  return `<span class="sim-ledger-av is-pet" title="${esc(tip)}" aria-label="${esc(h.name)}">${inner}</span>`;
}

export function renderLedgerPopoverHtml(grouped, opts = {}) {
  const rows = Array.isArray(grouped?.rows) ? grouped.rows : [];
  const pendingCount = Number(grouped?.pendingCount || 0);
  const condCount = Number(grouped?.condCount || 0);
  const title = opts.title || '持仓总览';

  const bodyHtml = rows.length
    ? rows.map((r) => {
        const pnlCls = r.pnl_pct > 0 ? ' is-up' : (r.pnl_pct < 0 ? ' is-down' : '');
        const stopTxt = r.stop_dist_pct !== null && Number.isFinite(r.stop_dist_pct)
          ? `距止 ${r.stop_dist_pct.toFixed(1)}%`
          : '-';
        const stopCls = r.stop_dist_pct !== null && r.stop_dist_pct <= 2.5 ? ' is-warn' : '';
        const avs = r.holders.slice(0, 5).map(renderHolderAvatar).join('');
        const more = r.holders.length > 5 ? `<span class="sim-ledger-av is-more">+${r.holders.length - 5}</span>` : '';
        return `<button type="button" class="sim-ledger-row" data-ledger-code="${esc(r.ts_code)}" data-ledger-name="${esc(r.name)}" title="切换至 ${esc(r.name)}(${esc(r.ts_code)}) 分时/K线">`
          + `<span class="sim-ledger-stk"><b>${esc(r.name)}</b><em>${esc(shortCode(r.ts_code))}</em></span>`
          + `<span class="sim-ledger-pnl${pnlCls}">${fmtPct(r.pnl_pct)}</span>`
          + `<span class="sim-ledger-stop${stopCls}" title="${r.stop_price ? `当前止损价 ¥${r.stop_price.toFixed(2)}` : '暂无止损/条件单'}">${stopTxt}</span>`
          + `<span class="sim-ledger-avs">${avs}${more}</span>`
          + '</button>';
      }).join('')
    : '<div class="sim-ledger-empty">当前空仓</div>';

  const ftParts = [];
  if (pendingCount > 0) ftParts.push(`挂单 ${pendingCount}`);
  if (condCount > 0) ftParts.push(`条件单 ${condCount}`);
  const ftSummary = ftParts.length ? ftParts.join(' · ') : '无挂单/条件单';

  return `<div class="sim-ledger-hd"><span class="sim-ledger-title">${esc(title)}</span><span class="sim-ledger-cnt">${rows.length} 标的</span></div>`
    + `<div class="sim-ledger-body">${bodyHtml}</div>`
    + `<div class="sim-ledger-ft"><span class="sim-ledger-sum">${esc(ftSummary)}</span><button type="button" class="sim-ledger-dojo" data-ledger-dojo="1" title="前往模拟道场查看完整账本">去道场 →</button></div>`;
}

export function createSimLedgerPopover({ win, doc, popId, onOpenKline, onOpenDojo } = {}) {
  const gWin = win !== undefined ? win : (typeof window !== 'undefined' ? window : null);
  const gDoc = doc !== undefined ? doc : (typeof document !== 'undefined' ? document : null);
  let popEl = null;
  let open = false;
  let anchorEl = null;
  let boundOutside = false;
  let lastHtml = '';

  const isOpen = () => open;

  function positionBelow(anchor) {
    if (!popEl || !anchor?.getBoundingClientRect) return;
    const rect = anchor.getBoundingClientRect();
    const vw = Number(gWin?.innerWidth) || 1280;
    const top = Math.max(36, Math.round(rect.bottom + 6));
    const right = Math.max(8, Math.round(vw - rect.right));
    popEl.style.top = `${top}px`;
    popEl.style.right = `${right}px`;
  }

  function close() {
    open = false;
    anchorEl?.setAttribute?.('aria-expanded', 'false');
    if (popEl) popEl.hidden = true;
  }

  function onDocPointerDown(ev) {
    if (!open) return;
    const t = ev?.target;
    if (popEl?.contains?.(t) || anchorEl?.contains?.(t) || t?.closest?.('[data-sim-act="open_sim"]')) return;
    close();
  }

  function onDocKeyDown(ev) {
    if (open && ev?.key === 'Escape') {
      ev.preventDefault?.();
      close();
    }
  }

  function ensureEl() {
    if (popEl || !gDoc?.createElement || !gDoc?.body) return popEl;
    const pid = String(popId || POP_ID);
    const existing = gDoc.getElementById?.(pid);
    if (existing) existing.remove?.();
    popEl = gDoc.createElement('div');
    popEl.id = pid;
    popEl.className = 'sim-ledger-pop';
    popEl.hidden = true;
    popEl.setAttribute('data-un', '1');
    popEl.setAttribute('role', 'dialog');
    popEl.setAttribute('aria-label', '净值持仓总览');
    popEl.addEventListener?.('click', (ev) => {
      const dojoBtn = ev.target?.closest?.('[data-ledger-dojo]');
      if (dojoBtn) {
        close();
        if (typeof onOpenDojo === 'function') onOpenDojo();
        return;
      }
      const row = ev.target?.closest?.('[data-ledger-code]');
      if (row) {
        const code = row.getAttribute('data-ledger-code') || '';
        const name = row.getAttribute('data-ledger-name') || '';
        close();
        if (code && typeof onOpenKline === 'function') onOpenKline(code, name);
      }
    });
    gDoc.body.appendChild(popEl);
    if (!boundOutside) {
      gDoc.addEventListener?.('pointerdown', onDocPointerDown, true);
      gDoc.addEventListener?.('keydown', onDocKeyDown, true);
      boundOutside = true;
    }
    return popEl;
  }

  function update(accounts, opts = {}) {
    if (!open && !popEl) return;
    const el = ensureEl();
    if (!el) return;
    const html = renderLedgerPopoverHtml(groupHoldingsByStock(accounts), opts);
    if (html !== lastHtml) { el.innerHTML = html; lastHtml = html; }
    if (anchorEl) positionBelow(anchorEl);
  }

  function show(anchor, accounts, opts = {}) {
    const el = ensureEl();
    if (!el) return;
    anchorEl = anchor || gDoc?.querySelector?.('.sim-hud [data-sim-act="open_sim"]') || null;
    open = true;
    anchorEl?.setAttribute?.('aria-expanded', 'true');
    const html = renderLedgerPopoverHtml(groupHoldingsByStock(accounts), opts);
    if (html !== lastHtml) { el.innerHTML = html; lastHtml = html; }
    el.hidden = false;
    positionBelow(anchorEl);
  }

  function toggle(anchor, accounts, opts = {}) {
    if (open) { close(); return false; }
    show(anchor, accounts, opts);
    return true;
  }

  function destroy() {
    close();
    if (boundOutside) {
      gDoc?.removeEventListener?.('pointerdown', onDocPointerDown, true);
      gDoc?.removeEventListener?.('keydown', onDocKeyDown, true);
      boundOutside = false;
    }
    popEl?.remove?.();
    popEl = null;
    anchorEl = null;
    lastHtml = '';
  }

  return { show, close, toggle, update, isOpen, destroy, getElement: () => popEl };
}
