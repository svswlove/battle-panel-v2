// 面板 v2 壳 · 浮层栈、跨卡跳转事件与右键菜单调度桥。
import { esc as escapeHtml } from './shared/format.js';
import { createCtxController } from './shell_ctxmenu.js';

const PM_KLINE = 'v2:openKline', PM_AMV = 'v2:openAmv', CMP_PASS_MAX = 300;
const OVERLAY_IDS = { kline: 'klineModal', sector: 'sector-modal', compare: 'klineCompare' };
const AI_STOCK_PROMPTS = [['stock_quick', '⚡ 一眼体检（3秒速览）'], ['stock_deep', '📊 深度诊断'], ['stock_risk', '🚨 排雷与异动归因']];
let D = null, ctxCtl = null;

function parentOrigin() {
  try { const u = document.referrer && new URL(document.referrer); if (u?.origin && u.origin !== 'null') return u.origin; } catch { /* ignore */ }
  return '*';
}
function sectorModalOf(node) { return node?.closest ? node.closest('#sector-modal, .sector-modal') : null; }
function closeSectorModal(modal) {
  if (!modal?.parentNode) return;
  modal.querySelector?.('.card-x')?.click?.();
  if (modal.parentNode) modal.remove();
}
function overlayStack() {
  if (!window.__v2Overlay) {
    const stack = [];
    const syncZ = () => stack.forEach((id, i) => { const el = OVERLAY_IDS[id] && document.getElementById(OVERLAY_IDS[id]); if (el) el.style.zIndex = String(100 + i * 5); });
    const rm = (id) => { const i = stack.indexOf(id); if (i >= 0) stack.splice(i, 1); };
    window.__v2Overlay = { stack, push(id) { rm(id); stack.push(id); syncZ(); }, pop(id) { rm(id); syncZ(); }, top: () => (stack.length ? stack[stack.length - 1] : null) };
  }
  return window.__v2Overlay;
}
function normalizeStockCode(code) {
  const s = String(code || '').trim();
  if (!s || s.includes('.') || !/^\d{6}$/.test(s)) return s;
  const h = s[0];
  if (h === '6' || h === '5') return s + '.SH';
  if (h === '4' || h === '8' || s.startsWith('92')) return s + '.BJ';
  return s + (h === '9' ? '.SH' : '.SZ');
}
const ctxIsIndexCode = (code) => /\.TI$/i.test(String(code || '').trim());
const codeAttr = (el) => normalizeStockCode(el.getAttribute('data-open-kline') || el.getAttribute('data-code') || '');
function dedupStocks(arr, skipIndex) {
  const out = [], seen = {};
  for (const x of arr || []) {
    const c = normalizeStockCode(typeof x === 'string' ? x : x?.code);
    if (!c || (skipIndex && ctxIsIndexCode(c)) || seen[c]) continue;
    seen[c] = 1;
    out.push({ code: c, name: (x && typeof x === 'object' ? x.name : '') || '' });
  }
  return out;
}
function klineListOf(node) {
  if (Array.isArray(node?._klineList) && node._klineList.length >= 2) {
    const out = dedupStocks(node._klineList, true);
    if (out.length >= 2) return out;
  }
  const globalNames = {};
  for (const el of document.querySelectorAll('[data-open-name]')) {
    const c = codeAttr(el), n = el.getAttribute('data-open-name') || '';
    if (c && n && !globalNames[c]) globalNames[c] = n;
  }
  const collect = (root) => {
    if (!root?.querySelectorAll) return [];
    const out = [], seen = {};
    for (const el of root.querySelectorAll('[data-open-kline], [data-code]')) {
      const c = codeAttr(el);
      if (!c || ctxIsIndexCode(c)) continue;
      let nm = el.getAttribute('data-open-name') || '';
      if (!nm) { const t = String(el.textContent || '').trim(); if (t && t.length <= 8 && !/[0-9\s]/.test(t)) nm = t; }
      if (seen[c]) { if (!seen[c].name && nm) seen[c].name = nm; continue; }
      out.push((seen[c] = { code: c, name: nm }));
    }
    for (const it of out) if (!it.name && globalNames[it.code]) it.name = globalNames[it.code];
    return out;
  };
  for (let p = node?.parentElement; p && p !== document.documentElement; p = p.parentElement) { const list = collect(p); if (list.length >= 2) return list; }
  return null;
}
function bindKlineBridge() {
  const embedded = window.parent !== window, origin = embedded ? parentOrigin() : '*';
  document.addEventListener('click', function (event) {
    if (D.noteModeOn() || !event.target?.closest) return;
    const t = event.target, hit = t.closest('[data-open-kline]') || t.closest('[data-open-amv]');
    const ctrl = t.closest('button, a, input, select, textarea, label, [role="button"], [contenteditable="true"]');
    if (!hit || (ctrl && !ctrl.contains(hit))) return;
    const k = hit.hasAttribute('data-open-kline') ? hit : null, node = k || hit;
    const code = (node.getAttribute(k ? 'data-open-kline' : 'data-open-amv') || '').trim();
    if (!code) return;
    const name = node.hasAttribute('data-open-name') ? (node.getAttribute('data-open-name') || '') : '';
    event.stopPropagation();
    const modal = sectorModalOf(node);
    if (k) {
      if (embedded) {
        try { window.parent.postMessage({ type: PM_KLINE, code, name }, origin); } catch (err) { console.warn('[shell] 转父页开 K 线失败', code, err); }
        closeSectorModal(modal);
      } else ctxOpenKline(normalizeStockCode(code), name, klineListOf(node));
      return;
    }
    if (ctxOpenSector(code, name)) closeSectorModal(modal);
  }, true);
  return true;
}
function bindCardJump() {
  document.addEventListener('panel:open-card', (event) => {
    const detail = event?.detail || {}, want = detail.cardId || null, pluginId = detail.pluginId || null;
    const pool = D.state.allCards.length ? D.state.allCards : D.state.cards;
    const meta = (want && pool.find((c) => c.id === want)) || (pluginId && pool.find((c) => c.pluginId === pluginId)) || null;
    if (!meta) { D.toast('未装载卡片：' + (want || pluginId || '未知')); return; }
    event.preventDefault?.();
    D.selectCard(meta.key, detail.args || null);
  });
  document.addEventListener('panel:open-kline', (event) => {
    const d = event?.detail || {};
    if (!d.code) return;
    event.preventDefault?.();
    ctxOpenKline(d.code, d.name || '', (Array.isArray(d.list) && d.list.length) ? d.list : klineListOf(event.target), { forceMode: d.forceMode, forcePeriod: d.forcePeriod, viewMode: d.viewMode, period: d.period, intradayDate: d.intradayDate });
  });
  document.addEventListener('panel:open-sector', (event) => {
    const d = event?.detail || {};
    if (!d.code) return;
    event.preventDefault?.(); ctxOpenSector(d.code, d.name || '');
  });
}
function ctxOpenKline(code, name, list) {
  const opts = arguments[3] || null;
  code = normalizeStockCode(code);
  if (!code) return false;
  if (window.parent !== window) { try { window.parent.postMessage({ type: PM_KLINE, code, name: name || '' }, parentOrigin()); return true; } catch { /* fallthrough */ } }
  const meta = D.findCardByPlugin('kline');
  if (!meta) { D.toast('未装载 K 线卡：' + code); return false; }
  const normList = (Array.isArray(list) && list.length) ? dedupStocks(list, false) : null;
  ctxCtl.openKlineOverlay(meta, code, name, normList?.length ? normList : null, opts);
  return true;
}
function compareCodes(code, list) {
  const arr = Array.isArray(list) ? list.filter((x) => x?.code) : [], from = arr.findIndex((x) => x.code === code);
  if (from < 0) return [{ code, name: '' }];
  const out = [];
  for (let i = 0; i < arr.length && out.length < CMP_PASS_MAX; i++) out.push(arr[(from + i) % arr.length]);
  return out;
}
function ctxOpenCompare(code, list) {
  const codes = compareCodes(normalizeStockCode(code), list);
  if (codes.length < 2) { D.toast('这一批里只有 1 只，无法并列'); return false; }
  const meta = D.findCardByPlugin('kline');
  if (!meta) { D.toast('未装载 K 线卡：' + code); return false; }
  D.loadModule(meta.plugin).then((mod) => {
    const fn = mod?.openCompareStandalone || mod?.openCompare;
    if (typeof fn !== 'function') { D.toast('多股并列不可用：kline 插件未导出入口'); return; }
    return Promise.resolve(fn({ api: D.makeCtx(meta.plugin, { id: meta.id, title: meta.title }).api, codes })).catch((e) => D.toast('多股并列打开失败：' + (e?.message || e)));
  }).catch((e) => D.toast('K 线插件加载失败：' + (e?.message || e)));
  return true;
}
function ctxOpenSector(code, name) {
  if (!code) return false;
  const nm = name || code, active = D.state.active?.card;
  if (D.state.active?.key?.split('::')[0] === 'sector' && typeof active?._openDetail === 'function') { try { active._openDetail(code, nm, null); return true; } catch { /* fallthrough */ } }
  const meta = (D.state.allCards.length ? D.state.allCards : D.state.cards).find((c) => c.pluginId === 'sector');
  if (meta) { ctxCtl.openSectorOverlay(meta, code, nm, 1); return true; }
  if (window.parent !== window) { try { window.parent.postMessage({ type: PM_AMV, code, name: name || '' }, parentOrigin()); return true; } catch { /* fallthrough */ } }
  D.toast('未装载板块卡：' + nm); return false;
}
const ci = (act, label, extra = '') => `<div class="ctx-item" data-act="${act}"${extra}>${label}</div>`;
const star = (on) => `<span class="ctx-star${on ? ' is-on' : ''}">${on ? '★' : '☆'}</span>`;
function ctxItemsHtml(kind, code, name, groups, watchState, etfSec, list) {
  const esc = escapeHtml;
  if (kind === 'news') {
    const tit = String(name || '快讯').trim();
    return `<div class="ctx-head">${esc(tit.length > 26 ? tit.slice(0, 26) + '…' : tit)}</div>`
      + ci('ai-ask', '⚡ 问 AI：这条快讯有什么影响', ' data-prompt="news_impact"')
      + ci('ai-ask', '🔗 问 AI：受益链与预期差', ' data-prompt="news_chain"')
      + '<div class="ctx-sep"></div>' + ci('copy-news', '📋 复制标题');
  }
  const ws = (watchState && typeof watchState === 'object') ? watchState : { watched: !!watchState, groups: [], in_holdings: false, in_watchlist: false, in_mmdd: false, mmdd_group: '', mmdd_name: '' };
  const activeGids = new Set(Array.isArray(ws.groups) ? ws.groups : []);
  const gHtml = (groups || []).map((x) => {
    const on = x.id === 'stock_default' ? !!ws.in_watchlist : activeGids.has(x.id);
    return ci('toggle-group', `<span>${esc(x.name)}</span>${star(on)}`, ` data-group="${esc(x.id)}" data-gname="${esc(x.name)}" data-on="${on ? '1' : '0'}"`);
  }).join('');
  const hasWatch = !!(ws.in_watchlist || ws.in_holdings || (kind === 'sector' && ws.watched));
  const inMmdd = !!ws.in_mmdd, mmddName = String(ws.mmdd_name || '');
  const mmddItem = kind === 'stock' ? ci('toggle-mmdd', `<span>${inMmdd ? '已入选股' : '加入选股'}${mmddName ? `（${esc(mmddName)}）` : ''}</span>${star(inMmdd)}`, ` data-on="${inMmdd ? '1' : '0'}" data-group="${esc(ws.mmdd_group || '')}" data-gname="${esc(mmddName)}"`) : '';
  const etfItem = etfSec?.sector_code ? ci('amv', `打开对应板块（${esc(etfSec.sector || etfSec.sector_code)}）`, ` data-code="${esc(etfSec.sector_code)}" data-name="${esc(etfSec.sector || '')}"`) : '';
  const openItem = kind === 'sector' ? ci('amv', '打开板块详情') + ci('kline', '打开 K 线（日线）') : ci('kline', etfSec ? '打开 ETF 走势' : '打开 K 线') + etfItem;
  const cmpItem = (kind === 'stock' && Array.isArray(list) && list.length >= 2) ? ci('compare', '多股并列') : '';
  const isHold = kind === 'stock' && !!(ws.in_holdings || D?.getAiMenuMeta?.()?.isHolding?.(code));
  const holdItem = ci('ai-ask', isHold ? '🛡 持仓处置剧本（持仓）' : '🛡 持仓处置剧本', ' data-prompt="stock_holding"');
  const aiSub = kind === 'sector' ? ci('ai-ask', '🧭 板块主线与虚正体检', ' data-prompt="sector_quick"')
    : (isHold ? holdItem : '') + AI_STOCK_PROMPTS.map(([p, l]) => ci('ai-ask', l, ` data-prompt="${p}"`)).join('') + (isHold ? '' : holdItem);
  return `<div class="ctx-head">${esc(name && name !== code ? `${name} · ${code}` : code)}</div>`
    + `<div class="ctx-item ctx-sub"><span>${hasWatch ? '加入自选 ★' : '加入自选'}</span><span class="ctx-arrow">›</span><div class="ctx-submenu ctx-menu">${gHtml}<div class="ctx-sep"></div>${ci('newgroup', '新建分组…')}</div></div>`
    + `${mmddItem}<div class="ctx-sep"></div>${openItem}${cmpItem}${ci('copy', '复制代码')}<div class="ctx-sep"></div>`
    + ci('ai-ask', '✨ AI 速诊', ` data-prompt="${kind === 'sector' ? 'sector_quick' : 'stock_quick'}"`)
    + `<div class="ctx-item ctx-sub">🤖 问 AI<span class="ctx-arrow">›</span><div class="ctx-submenu ctx-menu">${aiSub}</div></div>`;
}
function ctxRunAction(item) {
  const s = ctxCtl.state, node = s.node;
  if (!item || !node) return;
  const attr = (k) => item.getAttribute(k) || '';
  const act = attr('data-act'), kind = node.dataset.ctxKind || 'stock';
  const code = attr('data-code') || node.dataset.ctxCode || '';
  const name = item.hasAttribute('data-name') ? attr('data-name') : (node.dataset.ctxName || '');
  const group = attr('data-group'), gname = attr('data-gname'), on = attr('data-on') === '1', { list, newsMeta } = s;
  ctxCtl.ctxClose();
  ({
    'toggle-group': () => (on ? ctxCtl.ctxRemoveWatch(code, name, group, gname) : ctxCtl.ctxAddWatch(kind, code, name, group)),
    'toggle-mmdd': () => ((on && group) ? ctxCtl.ctxRemoveWatch(code, name, group, '选股 ' + gname) : ctxCtl.ctxAddWatch('stock', code, name, '', { autoMmdd: true })),
    add: () => ctxCtl.ctxAddWatch(kind, code, name, group), remove: () => ctxCtl.ctxRemoveWatch(code, name),
    kline: () => ctxOpenKline(code, name, list), compare: () => ctxOpenCompare(code, list), amv: () => ctxOpenSector(code, name),
    copy: () => ctxCtl.ctxCopy(code), 'copy-news': () => ctxCtl.ctxCopy(newsMeta?.fallbackTitle || name || code),
    newgroup: () => {
      const nm = String(window.prompt(`新建${kind === 'sector' ? '板块' : '个股'}分组名称：`) || '').trim();
      if (!nm) return;
      fetch('/api/p/watchlist/group/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: nm, kind }) })
        .then((r) => r.json()).then((d) => { s.groupsAt = 0; if (d?.ok !== false && d?.group?.id) ctxCtl.ctxAddWatch(kind, code, name, d.group.id); else D.toast('建组失败：' + (d?.detail || '未知错误')); })
        .catch((e) => D.toast('建组失败：' + e.message));
    },
    'ai-ask': () => {
      const p = attr('data-prompt');
      const detail = kind === 'news'
        ? { scope: 'news', promptId: p || 'news_impact', uid: newsMeta?.uid || '', name: newsMeta?.name || name || '', fallbackTitle: newsMeta?.fallbackTitle || name || '', fallbackText: newsMeta?.fallbackText || '', source: 'ctxmenu' }
        : { scope: kind === 'sector' ? 'sector' : 'stock', promptId: p || (kind === 'sector' ? 'sector_quick' : 'stock_quick'), code, name: name || '', source: 'ctxmenu' };
      try { document.dispatchEvent(new CustomEvent('panel:ai-ask', { detail })); } catch { /* ignore */ }
    },
  })[act]?.();
}
export function initOverlayBridge(deps) {
  D = deps;
  overlayStack();
  ctxCtl = createCtxController({
    toast: deps.toast, makeCtx: deps.makeCtx, loadModule: deps.loadModule, selectCard: deps.selectCard,
    klineListOf, ctxIsIndexCode, parentOrigin, pmKline: PM_KLINE, pmAmv: PM_AMV, buildItemsHtml: ctxItemsHtml, onRunAction: ctxRunAction,
  });
  return { bindKlineBridge, bindCardJump, bindCtxMenu: ctxCtl.bindCtxMenu, ctxOpenKline, ctxOpenSector };
}
export { overlayStack, normalizeStockCode, klineListOf, compareCodes, ctxItemsHtml, ctxRunAction };
