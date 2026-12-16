/** K线 v2 悬停自动展开级联右键菜单（3 分组高频交易动线 + 辅助线标签菜单）。 */
import { COLORS as LAB_COLORS, SHAPES as LAB_SHAPES, SHAPE_LABEL } from '../labels.js?v=0.9.72';
import { isIntradayPeriod } from './store.js?v=0.9.72';
import { formatDeltaPct } from './overlay_lines.js?v=0.9.72';
import { isHelperLineLocked, readAuxLock } from './helper_line_drag.js?v=0.9.72';

const CTX_ID = 'klv2-ctxmenu', HOVER_OPEN_MS = 88, HOVER_CLOSE_MS = 110, SEP = { sep: true };

export const COND_TYPES = Object.freeze([
  ['stop_loss', '止损卖出', '跌到触发价卖'], ['take_profit', '止盈卖出', '涨到触发价卖'],
  ['trailing_sell', '回落卖出', '高点回落卖'], ['rebound_buy', '反弹买入', '低点反弹买'],
  ['breakout_buy', '突破买入', '涨到触发价买'], ['time_order', '定时委托', '到点委托'],
  ['breakeven_stop', '保本止损', '浮盈回撤保本'], ['ma5_break', '破五日线卖出', '破MA5卖'],
  ['signal_buy', '信号买入', '分钟信号买'],
]);

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtP = (v) => (v != null && Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v).toFixed(2) : null);

export function computeFlyoutPosition(parentRect, subW, subH, vw, vh, minY = 8) {
  const pr = parentRect || { left: 100, right: 300, top: 100, bottom: 130 };
  const W = Math.max(200, Number(vw) || 1280), H = Math.max(200, Number(vh) || 800);
  const sw = Math.max(80, Number(subW) || 200), sh = Math.max(40, Number(subH) || 160), topFloor = Math.max(8, Number(minY) || 8);
  const canRight = (pr.right - 2 + sw) <= (W - 8), canLeft = (pr.left + 2 - sw) >= 8;
  const left = canRight ? (pr.right - 2) : (canLeft ? (pr.left - sw + 2) : Math.max(8, W - sw - 8));
  let top = pr.top - 5, flippedY = false;
  if (top + sh > H - 8) { top = Math.max(topFloor, H - sh - 8); flippedY = true; }
  return { left: Math.round(left), top: Math.round(Math.max(topFloor, top)), flippedX: !canRight, flippedY };
}

export function readAuxFlags(state) {
  const s = state || {}, t = s.settings?.tools || {}, m = s.marks || {};
  const cost = !!(t.cost || m.cost), order = m.order !== false, tpsl = !!(t.tpsl || m.cond), alerts = t.alerts !== false, bs = t.bs !== false && m.bs !== false;
  return { cost, order, tpsl, alerts, bs, pure: !cost && !order && !tpsl && !alerts && !bs };
}

export function togglePureAuxState(curFlags, prevSnap) {
  const f = curFlags || { cost: true, order: true, tpsl: true, alerts: true, bs: true, pure: false };
  if (!f.pure) return { next: { cost: false, order: false, tpsl: false, alerts: false, bs: false }, snapshot: { cost: f.cost, order: f.order, tpsl: f.tpsl, alerts: f.alerts, bs: f.bs }, enteringPure: true };
  const rest = prevSnap && (prevSnap.cost || prevSnap.order || prevSnap.tpsl || prevSnap.alerts || prevSnap.bs) ? prevSnap : { cost: true, order: true, tpsl: true, alerts: true, bs: true };
  return { next: { ...rest }, snapshot: null, enteringPure: false };
}

export function buildLineTagMenuTree(snap) {
  const c = snap || {}, s = c.state || {}, hitLine = (c.hitLine && typeof c.hitLine === 'object') ? c.hitLine : null;
  if (!hitLine) return null;
  const lock = readAuxLock(s), hRaw = hitLine.raw || hitLine, hId = String(hitLine.id || hRaw.id || ''), hKind = String(hitLine.kind || hRaw.kind || '');
  const kindCn = { alert: '预警', cost: '成本', order: '挂单', tpsl: '条件单', cond: '条件单' }[hKind] || '辅助线';
  const cleanLbl = String(hitLine.cleanLabel || hRaw.label || hitLine.pillText || '').replace(/^🔒\s*/, '').trim() || kindCn;
  const lockAllItem = { act: 'aux_lock_all', label: lock.all ? '🔓 解锁全部辅助线' : '🔒 锁定全部辅助线', hint: lock.all ? '一键全解' : '防误触' };
  const hLocked = !hitLine.dynamicNoDrag && isHelperLineLocked(s, { id: hId, kind: hKind });
  const items = hitLine.dynamicNoDrag
    ? [{ act: 'noop', label: '动态均线预警（自动跟随均线）', disabled: true }, lockAllItem]
    : [{ act: 'aux_lock_line', label: hLocked ? '🔓 解锁此线（允许拖动）' : '🔒 锁定此线（防误触）', hint: hLocked ? '已锁' : '可拖', data: { lid: hId, lkind: hKind } }, lockAllItem];
  if (hKind === 'alert' && hRaw.dp_id) items.push(SEP, { act: 'alert_del', label: '删除此预警', hint: '✕', cls: 'is-danger', data: { dp: hRaw.dp_id, close: '1' } });
  else if (hKind === 'order' && hRaw.order_id) items.push(SEP, { act: 'order_cancel_line', label: '撤销此挂单', hint: '✕', cls: 'is-danger', data: { oid: hRaw.order_id } });
  else if ((hKind === 'tpsl' || hKind === 'cond') && hRaw.cond_id) items.push(SEP, { act: 'cond_cancel_line', label: '撤销此条件单', hint: '✕', cls: 'is-danger', data: { cid: hRaw.cond_id } });
  return { header: { name: `${kindCn}标签 · ${cleanLbl}`, priceText: '', deltaText: '' }, items };
}

export function buildContextMenuTree(ctx) {
  const s = ctx.state || {}, pv = fmtP(ctx.price), pText = pv ? `¥${pv}` : '—', intra = isIntradayPeriod(ctx.period || s.period);
  const lastPx = Number(ctx.lastPrice) > 0 ? Number(ctx.lastPrice) : null, deltaTxt = (pv && lastPx) ? formatDeltaPct(Number(pv), lastPx) : '';
  const alerts = Array.isArray(ctx.alerts) ? ctx.alerts : [], aux = readAuxFlags(s), policy = ctx.chromePolicy || {};
  const hideWatch = !!(policy.hideWatch || policy.blindMask), inWatch = !!(s.code && ctx.watchSet?.has(s.code));
  const curGroup = (s.code && ctx.watchGroupOf?.[s.code]) || '', rawGset = s.code && ctx.watchGroupsOf?.[s.code];
  const curSet = rawGset ? new Set(rawGset) : new Set(inWatch && curGroup ? [curGroup] : []);
  const labels = Array.isArray(ctx.labels) ? ctx.labels : [], labelsOn = ctx.labelsOn !== false;
  const menuGroups = (Array.isArray(ctx.watchGroups) ? ctx.watchGroups : []).filter((g) => g && !/^\d{4}$/.test(String(g.name || '').trim()));
  const customIds = new Set(menuGroups.filter((g) => g.id !== 'stock_holdings' && g.id !== 'stock_default').map((g) => g.id));
  const inWatchlist = curSet.has('stock_default') || [...curSet].some((gid) => customIds.has(gid));
  const mmddGid = String(ctx.mmddGroup || ''), mmddName = String(ctx.mmddName || ''), inMmdd = !!(mmddGid && curSet.has(mmddGid));

  const tradeChildren = [
    { act: 'buy', label: `以此价买入 ${pText}`, hint: deltaTxt || '限价', cls: 'is-up', disabled: !pv },
    { act: 'sell', label: `以此价卖出 ${pText}`, hint: deltaTxt || '限价', cls: 'is-down', disabled: !pv },
    SEP, { id: 'cond', label: '设条件单', hint: '', children: COND_TYPES.map(([k, lb, ht]) => ({ act: 'cond_pick', label: lb, hint: ht, data: { ctype: k } })) },
    SEP, { act: 'order_list', label: '委托与记录', hint: '' },
  ];
  const alertChildren = [
    { act: 'alert_add', label: `突破 ${pText}`, hint: '涨到提醒', data: { type: 'PRICE_ABOVE', price: pv || '' }, disabled: !pv },
    { act: 'alert_add', label: `跌破 ${pText}`, hint: '跌到提醒', data: { type: 'PRICE_BELOW', price: pv || '' }, disabled: !pv },
    ...(intra ? [] : [SEP,
      { id: 'alert_line', label: '白黄线预警', children: [['white', '跌破白线'], ['yellow', '跌破黄线']].map(([line, label]) => ({ act: 'alert_add', label, hint: '动态', data: { type: 'LINE_BELOW', line } })) },
      { id: 'alert_ma', label: '移动均线预警', children: [['ma5', 'MA5'], ['ma10', 'MA10'], ['ma20', 'MA20'], ['ma60', 'MA60']].map(([ma, lb]) => ({ act: 'alert_add', label: `跌破 ${lb}`, hint: '动态', data: { type: 'MA_BELOW', ma } })) },
    ]),
    SEP, { id: 'alert_list', label: `本票预警 (${alerts.length}条)`, children: alerts.length
      ? alerts.map((a) => ({ act: 'alert_del', label: a.kind === 'line' ? `跌破${a.tag || a.line}（动态）` : `${a.op === '>' ? '突破 ' : '跌破 '}${fmtP(a.price) || '—'}`, hint: a.enabled ? '删除' : '已停', cls: 'is-danger', data: { dp: a.dp_id }, keepOpen: true }))
      : [{ act: 'noop', label: '暂无预警', disabled: true }] },
  ];
  const watchChildren = [
    ...(menuGroups.length
      ? menuGroups.map((g) => { const on = g.id === 'stock_default' ? inWatchlist : curSet.has(g.id); return { act: 'watch_grp', label: g.name, star: on, data: { gid: g.id, gname: g.name, on: on ? '1' : '0' } }; })
      : [{ act: 'noop', label: ctx.watchGroups ? '无自选分组' : '分组加载中…', disabled: true }]),
    SEP, { act: 'watch_newgrp', label: '新建分组…', hint: '＋' },
  ];
  const labelChildren = [
    { act: 'lab_new', label: '新建标签…', hint: '＋' },
    { act: 'lab_show', label: '显示本票标签', checked: labelsOn, keepOpen: true },
    SEP, { act: 'lab_clear', label: '清空本票标签', hint: labels.length ? `${labels.length}条` : '', disabled: !labels.length, cls: 'is-danger' },
  ];
  const auxChildren = [
    ...[['cost', '持仓成本线'], ['order', '委托挂单线'], ['tpsl', '止盈止损线'], ['alerts', '价格预警线'], ['bs', '历史买卖标记']].map(([k, label]) => ({ act: 'aux_toggle', label, checked: aux[k], data: { aux: k }, keepOpen: true })),
    SEP, { act: 'aux_pure', label: aux.pure ? '✨ 恢复交易辅助线' : '✨ 极简纯 K 线模式', hint: aux.pure ? '已隐藏' : '一键全隐', cls: aux.pure ? 'is-pure-on' : '', keepOpen: true },
  ];
  return {
    header: { name: policy.blindMask ? (ctx.headerName || '盲测标的') : (s.name || s.code || '—'), priceText: pText, deltaText: deltaTxt, deltaUp: pv && lastPx ? Number(pv) >= lastPx : null },
    items: [
      { group: '交易与预警' },
      { id: 'trade', label: pv ? `以此价买卖 (${pText})` : '以此价买卖', children: tradeChildren },
      { id: 'alert', label: pv ? `设价格预警 (${pText})` : '设价格预警', hint: alerts.length ? `${alerts.length}条` : '', children: alertChildren },
      SEP, { group: '自选与标签' },
      ...(hideWatch ? [] : [
        { id: 'watch', label: (inWatchlist || curSet.has('stock_holdings')) ? '加入自选 ★' : '加入自选', children: watchChildren },
        { act: 'watch_sel', label: (inMmdd ? '已入选股' : '加入选股') + (mmddName ? ` (${mmddName})` : ''), star: inMmdd, data: { on: inMmdd ? '1' : '0', gid: mmddGid, gname: mmddName } },
      ]),
      { id: 'label', label: '本票标签', hint: labels.length ? `${labels.length}条` : '', children: labelChildren },
      SEP, { group: '交易与辅助线' },
      { id: 'aux', label: '交易与辅助线', hint: aux.pure ? '极简' : '', children: auxChildren },
    ],
  };
}

export function buildChipMenuTree(lb, idx) {
  if (!lb) return null;
  return {
    header: { name: `标签 · ${lb.text}`, priceText: '', deltaText: '' },
    items: [
      { act: 'chip_edit', label: '修改文字…', hint: '双击', data: { idx } },
      { id: 'chip_style', label: '更改颜色 / 形态', children: [{ swatches: LAB_COLORS, activeColor: lb.color, idx }, SEP, ...LAB_SHAPES.map((sh) => ({ act: 'chip_shp', label: SHAPE_LABEL[sh] || sh, checked: sh === lb.shape, data: { idx, sh }, keepOpen: true }))] },
      SEP, { act: 'chip_del', label: '删除标签', cls: 'is-danger', data: { idx } },
    ],
  };
}

export function createCtxMenu(deps) {
  const d = deps || {}, cleanups = [];
  let rootEl = null, flyouts = [], openTimer = 0, closeTimer = 0, curCtx = null, curMode = 'root', chipIdx = -1, openPath = [], pureSnap = null, globalBound = false;
  const getMinY = () => { try { const n = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--sim-hud-h')); return (Number.isFinite(n) && n > 0 ? n : 0) + 8; } catch (e) { return 8; } };
  const clearTimers = () => { if (openTimer) { clearTimeout(openTimer); openTimer = 0; } if (closeTimer) { clearTimeout(closeTimer); closeTimer = 0; } };
  const closeFromLevel = (lvl) => {
    for (let i = flyouts.length - 1; i >= 0; i -= 1) if (flyouts[i].level >= lvl) {
      try { flyouts[i].parentItemEl?.classList?.remove('is-sub-open'); } catch (e) {}
      try { flyouts[i].el.remove(); } catch (e) {}
      flyouts.splice(i, 1);
    }
    openPath = openPath.slice(0, Math.max(0, lvl - 1));
  };

  function renderPanelItems(panelEl, items, level, header) {
    const parts = [];
    if (header) {
      const pctCls = header.deltaUp == null ? '' : (header.deltaUp ? ' is-up' : ' is-down');
      parts.push(`<div class="klv2-ctx-hd"><b>${esc(header.name)}</b>${header.priceText ? `<span><span class="klv2-ctx-hd-px">${esc(header.priceText)}</span>${header.deltaText ? `<span class="klv2-ctx-hd-pct${pctCls}">${esc(header.deltaText)}</span>` : ''}</span>` : ''}</div>`);
    }
    items.forEach((it, idx) => {
      if (it.sep) return parts.push('<div class="klv2-ctx-sep"></div>');
      if (it.group) return parts.push(`<div class="klv2-ctx-grp">${esc(it.group)}</div>`);
      if (it.swatches) return parts.push(`<div class="klv2-pop-sws" style="padding:4px 6px">${it.swatches.map((col) => `<button type="button" class="klv2-pop-sw${col === it.activeColor ? ' is-on' : ''}" data-act="chip_col" data-idx="${it.idx}" data-c="${esc(col)}" style="background:${esc(col)}"></button>`).join('')}</div>`);
      const hasSub = Array.isArray(it.children), attrs = Object.keys(it.data || {}).map((k) => ` data-${k}="${esc(it.data[k])}"`).join('');
      const ckHtml = typeof it.checked === 'boolean' ? `<i class="klv2-ctx-ck${it.checked ? ' is-on' : ''}">${it.checked ? '✓' : ''}</i>` : '';
      const rightHtml = it.star !== undefined ? `<span class="klv2-ctx-star${it.star ? ' is-on' : ''}">${it.star ? '★' : '☆'}</span>` : `${it.hint ? `<span class="klv2-ctx-hint">${esc(it.hint)}</span>` : ''}${hasSub ? '<span class="klv2-ctx-arrow">▸</span>' : ''}`;
      parts.push(`<div class="klv2-ctx-item${it.cls ? ` ${it.cls}` : ''}${it.disabled ? ' is-disabled' : ''}" role="menuitem" tabindex="-1" data-lvl="${level}" data-idx="${idx}"${hasSub ? ` data-sub="${esc(it.id || `s${idx}`)}"` : ` data-act="${esc(it.act || 'noop')}"`}${it.keepOpen ? ' data-keep="1"' : ''}${attrs}><span class="klv2-ctx-lbl">${ckHtml}<span>${esc(it.label)}</span></span><span class="klv2-ctx-lbl">${rightHtml}</span></div>`);
    });
    panelEl.innerHTML = parts.join(''); panelEl._items = items; panelEl._level = level;
  }

  function placeFlyout(el, parentItemEl) {
    const pr = parentItemEl.getBoundingClientRect(); if (!pr || !(pr.width > 0 || pr.height > 0)) return;
    const sr = el.getBoundingClientRect(), pos = computeFlyoutPosition(pr, sr.width, sr.height, window.innerWidth, window.innerHeight, getMinY());
    el.style.left = `${pos.left}px`; el.style.top = `${pos.top}px`;
  }

  function openFlyout(parentItemEl, subItem, level) {
    if (!parentItemEl || !Array.isArray(subItem?.children) || parentItemEl.isConnected === false) return;
    const existing = flyouts.find((f) => f.level === level);
    if (existing && existing.key === subItem.id) {
      if (existing.parentItemEl && existing.parentItemEl !== parentItemEl) try { existing.parentItemEl.classList?.remove('is-sub-open'); } catch (e) {}
      existing.parentItemEl = parentItemEl; parentItemEl.classList.add('is-sub-open');
      renderPanelItems(existing.el, subItem.children, level, null); placeFlyout(existing.el, parentItemEl); return;
    }
    closeFromLevel(level);
    const subEl = Object.assign(document.createElement('div'), { className: 'klv2-ctxmenu klv2-ctx-flyout notranslate' });
    subEl.setAttribute('translate', 'no'); subEl.setAttribute('role', 'menu'); subEl.dataset.lvl = String(level);
    renderPanelItems(subEl, subItem.children, level, null); bindPanelEvents(subEl, level); document.body.appendChild(subEl);
    placeFlyout(subEl, parentItemEl); parentItemEl.classList.add('is-sub-open');
    flyouts.push({ level, el: subEl, key: subItem.id || '', parentItemEl }); openPath[level - 1] = subItem.id || '';
  }

  function bindPanelEvents(panelEl, level) {
    panelEl.onpointerenter = () => { if (closeTimer) { clearTimeout(closeTimer); closeTimer = 0; } };
    panelEl.onpointermove = (ev) => {
      const row = ev.target?.closest?.('.klv2-ctx-item'); if (!row || !panelEl.contains(row)) return;
      if (closeTimer) { clearTimeout(closeTimer); closeTimer = 0; }
      const subId = row.dataset.sub, item = panelEl._items?.[Number(row.dataset.idx)];
      if (subId && Array.isArray(item?.children)) {
        if (flyouts.find((f) => f.level === level + 1)?.key === subId) return;
        if (openTimer) clearTimeout(openTimer);
        openTimer = setTimeout(() => { openTimer = 0; if (row.isConnected !== false && panelEl.contains(row)) openFlyout(row, item, level + 1); }, HOVER_OPEN_MS);
      } else {
        if (openTimer) { clearTimeout(openTimer); openTimer = 0; }
        if (flyouts.some((f) => f.level > level) && !closeTimer) closeTimer = setTimeout(() => { closeTimer = 0; closeFromLevel(level + 1); }, HOVER_CLOSE_MS);
      }
    };
    panelEl.onclick = (ev) => {
      const target = ev.target?.closest?.('[data-act],[data-sub]'); if (!target || !panelEl.contains(target)) return;
      ev.preventDefault(); ev.stopPropagation();
      if (target.dataset.sub) { clearTimers(); const item = panelEl._items?.[Number(target.dataset.idx)]; if (item) openFlyout(target, item, level + 1); return; }
      const act = target.dataset.act, keepOpen = target.dataset.keep === '1' || act === 'chip_col';
      if (act === 'aux_pure') { const res = togglePureAuxState(readAuxFlags(d.getState?.()), pureSnap); pureSnap = res.snapshot; d.onAction?.('aux_set_all', { flags: res.next, enteringPure: res.enteringPure, ctx: curCtx }); refresh(); return; }
      const res = d.onAction?.(act, { dataset: target.dataset, ctx: curCtx });
      if (res === 'keep' || keepOpen) refresh(); else if (res === 'keep_preview') close({ keepPreview: true }); else close();
    };
  }

  function bindGlobal() {
    if (globalBound || typeof document === 'undefined') return;
    globalBound = true;
    const onDown = (e) => { if (isOpen() && !contains(e.target)) close(); };
    document.addEventListener('pointerdown', onDown, true);
    cleanups.push(() => { document.removeEventListener('pointerdown', onDown, true); globalBound = false; });
  }

  function ensureRoot() {
    if (typeof document === 'undefined') return null;
    bindGlobal();
    if (!rootEl || !document.body.contains(rootEl)) {
      rootEl = document.getElementById(CTX_ID) || Object.assign(document.createElement('div'), { id: CTX_ID, className: 'klv2-ctxmenu notranslate', hidden: true });
      if (!rootEl.parentNode) { rootEl.setAttribute('translate', 'no'); rootEl.setAttribute('role', 'menu'); document.body.appendChild(rootEl); }
      bindPanelEvents(rootEl, 0);
    }
    return rootEl;
  }

  function renderTree(tree, reposition) {
    const el = ensureRoot(); if (!el || !tree) return;
    clearTimers(); renderPanelItems(el, tree.items, 0, tree.header); el.hidden = false;
    if (reposition) {
      el.style.left = el.style.top = '0px';
      const r = el.getBoundingClientRect(), minY = getMinY();
      el.style.left = `${Math.min(Math.max(8, curCtx?.x ?? 120), Math.max(8, window.innerWidth - r.width - 8))}px`;
      el.style.top = `${Math.min(Math.max(minY, curCtx?.y ?? 120), Math.max(minY, window.innerHeight - r.height - 8))}px`;
    }
    const prevPath = openPath.slice();
    if (prevPath.length) {
      let curEl = el, curItems = tree.items;
      for (let lvl = 1; lvl <= prevPath.length; lvl += 1) {
        const key = prevPath[lvl - 1], idx = curItems.findIndex((x) => x.id === key && Array.isArray(x.children));
        const row = idx >= 0 ? curEl.querySelector(`.klv2-ctx-item[data-sub="${key}"]`) : null;
        if (idx < 0 || !row) { closeFromLevel(lvl); break; }
        openFlyout(row, curItems[idx], lvl);
        const f = flyouts.find((x) => x.level === lvl); if (!f) break;
        curEl = f.el; curItems = curItems[idx].children;
      }
    }
  }

  function refresh() {
    if (!rootEl || rootEl.hidden || !curCtx) return;
    clearTimers();
    if (curMode === 'chip') { const lb = d.getChipLabel?.(chipIdx); return lb ? renderTree(buildChipMenuTree(lb, chipIdx), false) : close(); }
    const snap = d.buildSnapshot?.(curCtx); if (!snap) return;
    if (curMode === 'tag') { const t = buildLineTagMenuTree(snap); return t ? renderTree(t, false) : close(); }
    renderTree(buildContextMenuTree(snap), false);
  }

  function open(ev, ctx) {
    close({ keepPreview: true }); chipIdx = -1;
    curCtx = { x: ev?.clientX ?? 120, y: ev?.clientY ?? 120, price: null, ...(ctx || {}) };
    if (ev?.clientX != null) { curCtx.x = ev.clientX; curCtx.y = ev.clientY; }
    const isTag = !!curCtx.hitLine?.inPill, pv = fmtP(curCtx.price); curMode = isTag ? 'tag' : 'root';
    if (!isTag && pv) { const lastPx = Number(d.getLastPrice?.()) || null, dt = lastPx ? formatDeltaPct(Number(pv), lastPx) : ''; d.onPreviewLine?.(Number(pv), 'preview', `参考 ${pv}${dt ? ` ${dt}` : ''}`); }
    else d.onClearPreview?.();
    const snap = d.buildSnapshot?.(curCtx);
    if (snap) renderTree(isTag ? buildLineTagMenuTree(snap) : buildContextMenuTree(snap), true);
  }

  function openForChip(ev, idx) {
    close(); const lb = d.getChipLabel?.(idx); if (!lb) return;
    curMode = 'chip'; chipIdx = idx; curCtx = { x: ev?.clientX ?? 120, y: ev?.clientY ?? 120, price: null };
    renderTree(buildChipMenuTree(lb, idx), true);
  }

  function close(opts) {
    clearTimers(); closeFromLevel(1);
    const wasOpen = !!(rootEl && !rootEl.hidden);
    if (rootEl) { rootEl.hidden = true; rootEl.innerHTML = ''; }
    curCtx = null; openPath = [];
    if (wasOpen && !opts?.keepPreview) d.onClearPreview?.();
  }

  const contains = (node) => !!node && ((rootEl && !rootEl.hidden && rootEl.contains(node)) || flyouts.some((f) => f.el?.contains(node)));
  const isOpen = () => !!(rootEl && !rootEl.hidden);
  bindGlobal();
  return { open, openForChip, refresh, close, isOpen, contains, destroy: () => { close(); cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} }); globalBound = false; } };
}
