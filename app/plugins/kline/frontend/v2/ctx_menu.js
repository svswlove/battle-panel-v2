/**
 * K线 v2 TradingView 级悬停自动展开级联右键菜单（纯 ESM，零裸色值，Node 可单测）。
 * 按高频交易动线 4 分组排序，支持 ~90ms 防抖走廊、视口边界自动向左/向上翻转、右键虚拟预览线与辅助线实时勾选。
 */

import { COLORS as LAB_COLORS, SHAPES as LAB_SHAPES, SHAPE_LABEL } from '../labels.js?v=0.9.72';
import { isIntradayPeriod } from './store.js?v=0.9.72';
import { formatDeltaPct } from './overlay_lines.js?v=0.9.72';
import { describeAuxLockHint, isHelperLineLocked, readAuxLock } from './helper_line_drag.js?v=0.9.72';

const CTX_ID = 'klv2-ctxmenu';
const HOVER_OPEN_MS = 88;
const HOVER_CLOSE_MS = 110;

export const COND_TYPES = Object.freeze([
  ['stop_loss', '止损卖出', '跌到触发价卖'], ['take_profit', '止盈卖出', '涨到触发价卖'],
  ['trailing_sell', '回落卖出', '高点回落卖'], ['rebound_buy', '反弹买入', '低点反弹买'],
  ['breakout_buy', '突破买入', '涨到触发价买'], ['time_order', '定时委托', '到点委托'],
  ['breakeven_stop', '保本止损', '浮盈回撤保本'], ['ma5_break', '破五日线卖出', '破MA5卖'],
  ['signal_buy', '信号买入', '分钟信号买'],
]);

const QUICK_DRAW_TOOLS = Object.freeze([
  ['trend-line', '趋势线段', '斜线'],
  ['horizontal-ray', '水平射线', '价位线'],
  ['rectangle', '矩形选框', '区间'],
  ['pct-line', '黄金分割 / 百分比', '回撤'],
  ['fixed-range-volume-profile', '区间成交量', '筹码'],
  ['text', '文字标注', '备注'],
]);

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtP = (v) => (v != null && Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v).toFixed(2) : null);

/** 计算级联子菜单坐标：视口右侧不足自动向左翻转，底部不足自动向上抬升并避让顶栏 HUD（纯函数，Node 可单测）。 */
export function computeFlyoutPosition(parentRect, subW, subH, vw, vh, minY = 8) {
  const pr = parentRect || { left: 100, right: 300, top: 100, bottom: 130 };
  const W = Math.max(200, Number(vw) || 1280);
  const H = Math.max(200, Number(vh) || 800);
  const sw = Math.max(80, Number(subW) || 200);
  const sh = Math.max(40, Number(subH) || 160);
  const topFloor = Math.max(8, Number(minY) || 8);

  const canRight = (pr.right - 2 + sw) <= (W - 8);
  const canLeft = (pr.left + 2 - sw) >= 8;
  let left;
  let flippedX = false;
  if (canRight) {
    left = pr.right - 2;
  } else if (canLeft) {
    left = pr.left - sw + 2;
    flippedX = true;
  } else {
    left = Math.max(8, W - sw - 8);
    flippedX = true;
  }

  let top = pr.top - 5;
  let flippedY = false;
  if (top + sh > H - 8) {
    top = Math.max(topFloor, H - sh - 8);
    flippedY = true;
  }
  if (top < topFloor) top = topFloor;
  return { left: Math.round(left), top: Math.round(top), flippedX, flippedY };
}

/** 读取当前 5 项交易/辅助线显隐态及是否处于极简纯 K 线模式（纯函数，Node 可单测）。 */
export function readAuxFlags(state) {
  const s = state || {};
  const t = (s.settings && s.settings.tools) || {};
  const m = s.marks || {};
  const cost = !!(t.cost || m.cost);
  const order = m.order !== false;
  const tpsl = !!(t.tpsl || m.cond);
  const alerts = t.alerts !== false;
  const bs = t.bs !== false && m.bs !== false;
  const pure = !cost && !order && !tpsl && !alerts && !bs;
  return { cost, order, tpsl, alerts, bs, pure };
}

/** 计算「极简纯 K 线模式」一键隐藏/恢复后的目标状态（纯函数，Node 可单测）。 */
export function togglePureAuxState(curFlags, prevSnap) {
  const f = curFlags || { cost: true, order: true, tpsl: true, alerts: true, bs: true, pure: false };
  if (!f.pure) {
    return {
      next: { cost: false, order: false, tpsl: false, alerts: false, bs: false },
      snapshot: { cost: f.cost, order: f.order, tpsl: f.tpsl, alerts: f.alerts, bs: f.bs },
      enteringPure: true,
    };
  }
  const rest = prevSnap && (prevSnap.cost || prevSnap.order || prevSnap.tpsl || prevSnap.alerts || prevSnap.bs)
    ? prevSnap
    : { cost: true, order: true, tpsl: true, alerts: true, bs: true };
  return {
    next: Object.assign({}, rest),
    snapshot: null,
    enteringPure: false,
  };
}

/** 构建 4 分组高频交易动线菜单树（纯函数，Node 可单测）。 */
export function buildContextMenuTree(ctx) {
  const s = ctx.state || {};
  const pv = fmtP(ctx.price);
  const pText = pv ? ('¥' + pv) : '—';
  const intra = isIntradayPeriod(ctx.period || s.period);
  const lastPx = Number(ctx.lastPrice) > 0 ? Number(ctx.lastPrice) : null;
  const deltaTxt = (pv && lastPx) ? formatDeltaPct(Number(pv), lastPx) : '';
  const alerts = Array.isArray(ctx.alerts) ? ctx.alerts : [];
  const aux = readAuxFlags(s), lock = readAuxLock(s), lockHint = describeAuxLockHint(s);
  const hitLine = (ctx.hitLine && typeof ctx.hitLine === 'object') ? ctx.hitLine : null;
  const policy = ctx.chromePolicy || {};
  const hideWatch = !!(policy.hideWatch || policy.blindMask);
  const inWatch = !!(s.code && ctx.watchSet && ctx.watchSet.has(s.code));
  const curGroup = (s.code && ctx.watchGroupOf && ctx.watchGroupOf[s.code]) || '';
  const inPool = !!(s.code && ctx.selPoolSet && ctx.selPoolSet.has(s.code));
  const labels = Array.isArray(ctx.labels) ? ctx.labels : [];
  const labelsOn = ctx.labelsOn !== false;
  const titleName = policy.blindMask ? (ctx.headerName || '盲测标的') : (s.name || s.code || '—');

  // 第 1 组 · 交易与预警（最高频）
  const tradeChildren = [
    { act: 'buy', label: '以此价买入 ' + pText, hint: deltaTxt || '限价', cls: 'is-up', disabled: !pv },
    { act: 'sell', label: '以此价卖出 ' + pText, hint: deltaTxt || '限价', cls: 'is-down', disabled: !pv },
    { sep: true },
    {
      id: 'cond', label: '设条件单', hint: '',
      children: COND_TYPES.map(([k, lb, ht]) => ({ act: 'cond_pick', label: lb, hint: ht, data: { ctype: k } })),
    },
    { sep: true },
    { act: 'order_list', label: '委托与记录', hint: '' },
  ];

  const alertListChildren = alerts.length
    ? alerts.map((a) => ({
      act: 'alert_del',
      label: a.kind === 'line' ? ('跌破' + (a.tag || a.line) + '（动态）') : ((a.op === '>' ? '突破 ' : '跌破 ') + (fmtP(a.price) || '—')),
      hint: a.enabled ? '删除' : '已停',
      cls: 'is-danger',
      data: { dp: a.dp_id },
      keepOpen: true,
    }))
    : [{ act: 'noop', label: '暂无预警', disabled: true }];

  const alertChildren = [
    { act: 'alert_add', label: '突破 ' + pText, hint: '涨到提醒', data: { type: 'PRICE_ABOVE', price: pv || '' }, disabled: !pv },
    { act: 'alert_add', label: '跌破 ' + pText, hint: '跌到提醒', data: { type: 'PRICE_BELOW', price: pv || '' }, disabled: !pv },
    { act: 'alert_drag', label: '↕ 拖动微调设预警…', hint: '画布拖线', data: { price: pv || '' }, disabled: !pv },
  ];
  if (!intra) {
    alertChildren.push(
      { sep: true },
      {
        id: 'alert_line', label: '白黄线预警',
        children: [
          { act: 'alert_add', label: '跌破白线', hint: '动态', data: { type: 'LINE_BELOW', line: 'white' } },
          { act: 'alert_add', label: '跌破黄线', hint: '动态', data: { type: 'LINE_BELOW', line: 'yellow' } },
        ],
      },
      {
        id: 'alert_ma', label: '移动均线预警',
        children: [['ma5', 'MA5'], ['ma10', 'MA10'], ['ma20', 'MA20'], ['ma60', 'MA60']].map(([k, lb]) => ({
          act: 'alert_add', label: '跌破 ' + lb, hint: '动态', data: { type: 'MA_BELOW', ma: k },
        })),
      },
    );
  }
  alertChildren.push(
    { sep: true },
    { id: 'alert_list', label: `本票预警 (${alerts.length}条)`, children: alertListChildren },
  );

  // 第 2 组 · 自选与画线
  const watchChildren = (Array.isArray(ctx.watchGroups) ? ctx.watchGroups : []).map((g) => ({
    act: 'watch_grp', label: g.name, star: inWatch && curGroup === g.id, data: { gid: g.id },
  }));
  if (!watchChildren.length) watchChildren.push({ act: 'noop', label: ctx.watchGroups ? '无自选分组' : '分组加载中…', disabled: true });
  watchChildren.push(
    { sep: true },
    { act: 'watch_sel', label: '加入今日选股组', hint: '★' },
    { act: 'sel_pool', label: inPool ? '移出当日选股池' : '加入当日选股池', hint: inPool ? '✓' : '＋' },
  );
  if (inWatch) watchChildren.push({ sep: true }, { act: 'watch_off', label: '移出自选', hint: '☆', cls: 'is-danger' });

  const labelChildren = [
    { act: 'lab_new', label: '新建标签…', hint: '＋' },
    { act: 'lab_show', label: '显示本票标签', checked: labelsOn, keepOpen: true },
    { sep: true },
    { act: 'lab_clear', label: '清空本票标签', hint: labels.length ? (labels.length + '条') : '', disabled: !labels.length, cls: 'is-danger' },
  ];

  const drawChildren = QUICK_DRAW_TOOLS.map(([id, lb, ht]) => ({
    act: 'draw_tool', label: lb, hint: ht, data: { tool: id }, disabled: intra,
  }));
  drawChildren.push(
    { sep: true },
    { id: 'label', label: '本票标签', hint: labels.length ? (labels.length + '条') : '', children: labelChildren },
    { sep: true },
    { act: 'draw_clear', label: '清除本票画线', cls: 'is-danger', disabled: intra },
  );

  // 第 3 组 · 交易与辅助线（全局/按类防误触锁 + 高频显隐开关）
  const lockCatChildren = [
    { act: 'aux_lock_cat', label: '锁定价格预警线', checked: !!(lock.all || lock.alert), data: { cat: 'alert' }, keepOpen: true },
    { act: 'aux_lock_cat', label: '锁定持仓成本线', checked: !!(lock.all || lock.cost), data: { cat: 'cost' }, keepOpen: true },
    { act: 'aux_lock_cat', label: '锁定委托挂单线', checked: !!(lock.all || lock.order), data: { cat: 'order' }, keepOpen: true },
    { act: 'aux_lock_cat', label: '锁定止盈止损线', checked: !!(lock.all || lock.tpsl), data: { cat: 'tpsl' }, keepOpen: true },
  ];
  const auxChildren = [
    { act: 'aux_lock_all', label: '🔒 锁定全部辅助线', checked: lock.all, hint: '防误触', keepOpen: true },
    { id: 'aux_lock_cat', label: '按类锁定辅助线', children: lockCatChildren },
    { sep: true },
    { act: 'aux_toggle', label: '持仓成本线', checked: aux.cost, data: { aux: 'cost' }, keepOpen: true },
    { act: 'aux_toggle', label: '委托挂单线', checked: aux.order, data: { aux: 'order' }, keepOpen: true },
    { act: 'aux_toggle', label: '止盈止损线', checked: aux.tpsl, data: { aux: 'tpsl' }, keepOpen: true },
    { act: 'aux_toggle', label: '价格预警线', checked: aux.alerts, data: { aux: 'alerts' }, keepOpen: true },
    { act: 'aux_toggle', label: '历史买卖标记', checked: aux.bs, data: { aux: 'bs' }, keepOpen: true },
    { sep: true },
    {
      act: 'aux_pure',
      label: aux.pure ? '✨ 恢复交易辅助线' : '✨ 极简纯 K 线模式',
      hint: aux.pure ? '已隐藏' : '一键全隐',
      cls: aux.pure ? 'is-pure-on' : '',
      keepOpen: true,
    },
  ];

  // 顶部辅助线上下文专属分组（命中任意辅助线或右缘药丸时置顶显示）+ 4 分组主菜单
  const items = [];
  if (hitLine) {
    const hRaw = hitLine.raw || hitLine, hId = String(hitLine.id || hRaw.id || ''), hKind = String(hitLine.kind || hRaw.kind || '');
    const hLocked = isHelperLineLocked(s, { id: hId, kind: hKind });
    const cleanLbl = String(hitLine.cleanLabel || hRaw.label || hitLine.pillText || '').replace(/^🔒\s*/, '').trim() || '辅助线';
    items.push(
      { group: '当前辅助线 · ' + cleanLbl },
      { act: 'aux_lock_line', label: hLocked ? '🔓 解锁此线（允许拖动）' : '🔒 锁定此线（防误触）', hint: hLocked ? '已锁' : '可拖', data: { lid: hId, lkind: hKind } },
      { act: 'aux_lock_all', label: lock.all ? '🔓 解锁全部辅助线' : '🔒 锁定全部辅助线', hint: lock.all ? '一键全解' : '防误触' },
    );
    if (hKind === 'alert' && hRaw.dp_id) items.push({ act: 'alert_del', label: '删除此预警', hint: '✕', cls: 'is-danger', data: { dp: hRaw.dp_id, close: '1' } });
    else if (hKind === 'order' && hRaw.order_id) items.push({ act: 'order_cancel_line', label: '撤销此挂单', hint: '✕', cls: 'is-danger', data: { oid: hRaw.order_id } });
    else if ((hKind === 'tpsl' || hKind === 'cond') && hRaw.cond_id) items.push({ act: 'cond_cancel_line', label: '撤销此条件单', hint: '✕', cls: 'is-danger', data: { cid: hRaw.cond_id } });
    items.push({ sep: true });
  }
  items.push(
    { group: '交易与预警' },
    { id: 'trade', label: pv ? `以此价买卖 (${pText})` : '以此价买卖', children: tradeChildren },
    { id: 'alert', label: pv ? `设价格预警 (${pText})` : '设价格预警', hint: alerts.length ? (alerts.length + '条') : '', children: alertChildren },
    { sep: true },
    { group: '自选与画线' },
  );
  if (!hideWatch) {
    items.push(
      { act: 'sel_pool', label: inPool ? '移出自选池' : '加入自选池', hint: inPool ? '✓' : '＋' },
      { id: 'watch', label: inWatch ? '自选分组 ★' : '自选分组', children: watchChildren },
    );
  }
  items.push(
    { id: 'draw', label: '画线工具', hint: intra ? '日K可用' : '', children: drawChildren },
    { act: 'draw_clear', label: '清除画线', cls: 'is-danger', disabled: intra },
    { sep: true },
    { group: '交易与辅助线' },
    { id: 'aux', label: '交易与辅助线', hint: aux.pure ? '极简' : lockHint, children: auxChildren },
    { sep: true },
    { group: '视图与设置' },
    { act: 'copy_price', label: pv ? `复制价位 (${pText})` : '复制价位', disabled: !pv },
    { act: 'reset', label: '重置视角', hint: 'Home' },
    { act: 'open_settings', label: 'K线设置...', hint: '图层' },
  );

  return {
    header: { name: titleName, priceText: pText, deltaText: deltaTxt, deltaUp: pv && lastPx ? Number(pv) >= lastPx : null },
    items,
  };
}

/** 构造标签芯片右键菜单树（纯函数）。 */
export function buildChipMenuTree(lb, idx) {
  if (!lb) return null;
  const styleChildren = [
    { swatches: LAB_COLORS, activeColor: lb.color, idx },
    { sep: true },
    ...LAB_SHAPES.map((sh) => ({
      act: 'chip_shp', label: SHAPE_LABEL[sh] || sh, checked: sh === lb.shape, data: { idx, sh }, keepOpen: true,
    })),
  ];
  return {
    header: { name: '标签 · ' + lb.text, priceText: '', deltaText: '' },
    items: [
      { act: 'chip_edit', label: '修改文字…', hint: '双击', data: { idx } },
      { id: 'chip_style', label: '更改颜色 / 形态', children: styleChildren },
      { sep: true },
      { act: 'chip_del', label: '删除标签', cls: 'is-danger', data: { idx } },
    ],
  };
}

/** 悬停自动展开级联右键菜单控制器。 */
export function createCtxMenu(deps) {
  const d = deps || {};
  let rootEl = null;
  let flyouts = []; // [{ level, el, key, parentItemEl }]
  let openTimer = 0;
  let closeTimer = 0;
  let curCtx = null;
  let curTree = null;
  let curMode = 'root'; // 'root' | 'chip'
  let chipIdx = -1;
  let openPath = []; // active submenu ids per level
  let pureSnap = null;
  let globalBound = false;
  const cleanups = [];

  const getMinY = () => {
    try {
      const v = getComputedStyle(document.documentElement).getPropertyValue('--sim-hud-h');
      const n = parseFloat(v);
      return (Number.isFinite(n) && n > 0 ? n : 0) + 8;
    } catch (e) { return 8; }
  };
  const clearTimers = () => {
    if (openTimer) { clearTimeout(openTimer); openTimer = 0; }
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = 0; }
  };
  const closeFromLevel = (lvl) => {
    for (let i = flyouts.length - 1; i >= 0; i -= 1) {
      if (flyouts[i].level >= lvl) {
        try { flyouts[i].parentItemEl?.classList?.remove('is-sub-open'); } catch (e) {}
        try { flyouts[i].el.remove(); } catch (e) {}
        flyouts.splice(i, 1);
      }
    }
    openPath = openPath.slice(0, Math.max(0, lvl - 1));
  };

  function renderPanelItems(panelEl, items, level, header) {
    const parts = [];
    if (header) {
      const pctCls = header.deltaUp == null ? '' : (header.deltaUp ? ' is-up' : ' is-down');
      parts.push('<div class="klv2-ctx-hd"><b>' + esc(header.name) + '</b>'
        + (header.priceText ? '<span><span class="klv2-ctx-hd-px">' + esc(header.priceText) + '</span>'
          + (header.deltaText ? '<span class="klv2-ctx-hd-pct' + pctCls + '">' + esc(header.deltaText) + '</span>' : '') + '</span>' : '')
        + '</div>');
    }
    items.forEach((it, idx) => {
      if (it.sep) { parts.push('<div class="klv2-ctx-sep"></div>'); return; }
      if (it.group) { parts.push('<div class="klv2-ctx-grp">' + esc(it.group) + '</div>'); return; }
      if (it.swatches) {
        parts.push('<div class="klv2-pop-sws" style="padding:4px 6px">'
          + it.swatches.map((col) => `<button type="button" class="klv2-pop-sw${col === it.activeColor ? ' is-on' : ''}" data-act="chip_col" data-idx="${it.idx}" data-c="${esc(col)}" style="background:${esc(col)}"></button>`).join('')
          + '</div>');
        return;
      }
      const hasSub = Array.isArray(it.children);
      const cls = 'klv2-ctx-item' + (it.cls ? ' ' + it.cls : '') + (it.disabled ? ' is-disabled' : '');
      const attrs = Object.keys(it.data || {}).map((k) => ` data-${k}="${esc(it.data[k])}"`).join('');
      const ckHtml = typeof it.checked === 'boolean' ? `<i class="klv2-ctx-ck${it.checked ? ' is-on' : ''}">${it.checked ? '✓' : ''}</i>` : '';
      const rightHtml = it.star !== undefined
        ? `<span class="klv2-ctx-star${it.star ? ' is-on' : ''}">${it.star ? '★' : '☆'}</span>`
        : ((it.hint ? `<span class="klv2-ctx-hint">${esc(it.hint)}</span>` : '') + (hasSub ? '<span class="klv2-ctx-arrow">▸</span>' : ''));
      parts.push(`<div class="${cls}" role="menuitem" tabindex="-1" data-lvl="${level}" data-idx="${idx}"`
        + (hasSub ? ` data-sub="${esc(it.id || ('s' + idx))}"` : ` data-act="${esc(it.act || 'noop')}"`)
        + (it.keepOpen ? ' data-keep="1"' : '') + attrs
        + `><span class="klv2-ctx-lbl">${ckHtml}<span>${esc(it.label)}</span></span><span class="klv2-ctx-lbl">${rightHtml}</span></div>`);
    });
    panelEl.innerHTML = parts.join('');
    panelEl._items = items;
    panelEl._level = level;
  }

  function openFlyout(parentItemEl, subItem, level) {
    if (!parentItemEl || !subItem || !Array.isArray(subItem.children)) return;
    if (parentItemEl.isConnected === false) return;
    const existing = flyouts.find((f) => f.level === level);
    if (existing && existing.key === subItem.id) {
      if (existing.parentItemEl && existing.parentItemEl !== parentItemEl) {
        try { existing.parentItemEl.classList?.remove('is-sub-open'); } catch (e) {}
      }
      existing.parentItemEl = parentItemEl;
      parentItemEl.classList.add('is-sub-open');
      renderPanelItems(existing.el, subItem.children, level, null);
      const pr = parentItemEl.getBoundingClientRect();
      if (pr && (pr.width > 0 || pr.height > 0)) {
        const sr = existing.el.getBoundingClientRect();
        const pos = computeFlyoutPosition(pr, sr.width, sr.height, window.innerWidth, window.innerHeight, getMinY());
        existing.el.style.left = pos.left + 'px';
        existing.el.style.top = pos.top + 'px';
      }
      return;
    }
    closeFromLevel(level);
    const subEl = document.createElement('div');
    subEl.className = 'klv2-ctxmenu klv2-ctx-flyout notranslate';
    subEl.setAttribute('translate', 'no');
    subEl.setAttribute('role', 'menu');
    subEl.dataset.lvl = String(level);
    renderPanelItems(subEl, subItem.children, level, null);
    bindPanelEvents(subEl, level);
    document.body.appendChild(subEl);

    const pr = parentItemEl.getBoundingClientRect();
    const sr = subEl.getBoundingClientRect();
    const pos = computeFlyoutPosition(pr, sr.width, sr.height, window.innerWidth, window.innerHeight, getMinY());
    subEl.style.left = pos.left + 'px';
    subEl.style.top = pos.top + 'px';
    parentItemEl.classList.add('is-sub-open');
    flyouts.push({ level, el: subEl, key: subItem.id || '', parentItemEl });
    openPath[level - 1] = subItem.id || '';
  }

  function bindPanelEvents(panelEl, level) {
    panelEl.onpointerenter = () => {
      if (closeTimer) { clearTimeout(closeTimer); closeTimer = 0; }
    };
    panelEl.onpointermove = (ev) => {
      const row = ev.target?.closest?.('.klv2-ctx-item');
      if (!row || !panelEl.contains(row)) return;
      if (closeTimer) { clearTimeout(closeTimer); closeTimer = 0; }
      const subId = row.dataset.sub;
      const item = panelEl._items?.[Number(row.dataset.idx)];
      if (subId && item && Array.isArray(item.children)) {
        const curAt = flyouts.find((f) => f.level === level + 1);
        if (curAt && curAt.key === subId) return;
        if (openTimer) clearTimeout(openTimer);
        openTimer = setTimeout(() => {
          openTimer = 0;
          if (row.isConnected === false || !panelEl.contains(row)) return;
          openFlyout(row, item, level + 1);
        }, HOVER_OPEN_MS);
      } else {
        if (openTimer) { clearTimeout(openTimer); openTimer = 0; }
        if (flyouts.some((f) => f.level > level) && !closeTimer) {
          closeTimer = setTimeout(() => { closeTimer = 0; closeFromLevel(level + 1); }, HOVER_CLOSE_MS);
        }
      }
    };
    panelEl.onclick = (ev) => {
      const target = ev.target?.closest?.('[data-act],[data-sub]');
      if (!target || !panelEl.contains(target)) return;
      ev.preventDefault(); ev.stopPropagation();
      if (target.dataset.sub) {
        clearTimers();
        const item = panelEl._items?.[Number(target.dataset.idx)];
        if (item) openFlyout(target, item, level + 1);
        return;
      }
      const act = target.dataset.act;
      const keepOpen = target.dataset.keep === '1' || act === 'chip_col';
      if (act === 'aux_pure') {
        const cur = readAuxFlags(d.getState?.());
        const res = togglePureAuxState(cur, pureSnap);
        pureSnap = res.snapshot;
        d.onAction?.('aux_set_all', { flags: res.next, enteringPure: res.enteringPure, ctx: curCtx });
        refresh();
        return;
      }
      const res = d.onAction?.(act, { dataset: target.dataset, ctx: curCtx });
      if (res === 'keep' || keepOpen) refresh();
      else if (res === 'keep_preview') close({ keepPreview: true });
      else close();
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
      rootEl = document.getElementById(CTX_ID);
      if (!rootEl) {
        rootEl = document.createElement('div');
        rootEl.id = CTX_ID;
        rootEl.className = 'klv2-ctxmenu notranslate';
        rootEl.setAttribute('translate', 'no');
        rootEl.setAttribute('role', 'menu');
        rootEl.hidden = true;
        document.body.appendChild(rootEl);
      }
      bindPanelEvents(rootEl, 0);
    }
    return rootEl;
  }

  function renderTree(tree, reposition) {
    const el = ensureRoot();
    if (!el || !tree) return;
    clearTimers();
    curTree = tree;
    renderPanelItems(el, tree.items, 0, tree.header);
    el.hidden = false;
    if (reposition) {
      el.style.left = '0px'; el.style.top = '0px';
      const r = el.getBoundingClientRect();
      const minY = getMinY();
      const x = curCtx?.x ?? 120; const y = curCtx?.y ?? 120;
      el.style.left = Math.min(Math.max(8, x), Math.max(8, window.innerWidth - r.width - 8)) + 'px';
      el.style.top = Math.min(Math.max(minY, y), Math.max(minY, window.innerHeight - r.height - 8)) + 'px';
    }
    // Re-sync currently open flyout chain so live toggles / async data refresh smoothly
    const prevPath = openPath.slice();
    if (prevPath.length) {
      let curEl = el;
      let curItems = tree.items;
      for (let lvl = 1; lvl <= prevPath.length; lvl += 1) {
        const key = prevPath[lvl - 1];
        const idx = curItems.findIndex((x) => x.id === key && Array.isArray(x.children));
        const row = idx >= 0 ? curEl.querySelector(`.klv2-ctx-item[data-sub="${key}"]`) : null;
        if (idx < 0 || !row) { closeFromLevel(lvl); break; }
        openFlyout(row, curItems[idx], lvl);
        const f = flyouts.find((x) => x.level === lvl);
        if (!f) break;
        curEl = f.el;
        curItems = curItems[idx].children;
      }
    }
  }

  function refresh() {
    if (!rootEl || rootEl.hidden || !curCtx) return;
    clearTimers();
    if (curMode === 'chip') {
      const lb = d.getChipLabel?.(chipIdx);
      if (!lb) return close();
      renderTree(buildChipMenuTree(lb, chipIdx), false);
      return;
    }
    const snap = d.buildSnapshot?.(curCtx);
    if (snap) renderTree(buildContextMenuTree(snap), false);
  }

  function open(ev, ctx) {
    close({ keepPreview: true });
    curMode = 'root'; chipIdx = -1;
    curCtx = Object.assign({ x: ev?.clientX ?? 120, y: ev?.clientY ?? 120, price: null }, ctx || {});
    if (ev?.clientX != null) { curCtx.x = ev.clientX; curCtx.y = ev.clientY; }
    const pv = fmtP(curCtx.price);
    if (pv) {
      const lastPx = Number(d.getLastPrice?.()) || null;
      const dt = lastPx ? formatDeltaPct(Number(pv), lastPx) : '';
      d.onPreviewLine?.(Number(pv), 'preview', `参考 ${pv}${dt ? ' ' + dt : ''}`);
    } else {
      d.onClearPreview?.();
    }
    const snap = d.buildSnapshot?.(curCtx);
    if (snap) renderTree(buildContextMenuTree(snap), true);
  }

  function openForChip(ev, idx) {
    close();
    const lb = d.getChipLabel?.(idx);
    if (!lb) return;
    curMode = 'chip'; chipIdx = idx;
    curCtx = { x: ev?.clientX ?? 120, y: ev?.clientY ?? 120, price: null };
    renderTree(buildChipMenuTree(lb, idx), true);
  }

  function close(opts) {
    clearTimers();
    closeFromLevel(1);
    const wasOpen = !!(rootEl && !rootEl.hidden);
    if (rootEl) { rootEl.hidden = true; rootEl.innerHTML = ''; }
    curCtx = null; curTree = null; openPath = [];
    if (wasOpen && !(opts && opts.keepPreview)) d.onClearPreview?.();
  }

  const contains = (node) => {
    if (!node) return false;
    if (rootEl && !rootEl.hidden && rootEl.contains(node)) return true;
    return flyouts.some((f) => f.el && f.el.contains(node));
  };
  const isOpen = () => !!(rootEl && !rootEl.hidden);

  bindGlobal();

  function destroy() {
    close();
    cleanups.splice(0).forEach((fn) => { try { fn(); } catch (e) {} });
    globalBound = false;
  }

  return { open, openForChip, refresh, close, isOpen, contains, destroy };
}
