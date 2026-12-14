// 面板 v2 壳 · 浮层栈、跨卡跳转事件与右键菜单调度桥。
import { esc as escapeHtml } from './shared/format.js';
import { createCtxController } from './shell_ctxmenu.js';

const PM_KLINE = 'v2:openKline';
const PM_AMV = 'v2:openAmv';
const CMP_PASS_MAX = 300;

let D = null;
let ctxCtl = null;

function parentOrigin() {
  try {
    if (document.referrer) {
      const u = new URL(document.referrer);
      if (u.origin && u.origin !== 'null') return u.origin;
    }
  } catch (err) { /* 忽略 */ }
  return '*';
}

function sectorModalOf(node) {
  return node && node.closest ? node.closest('#sector-modal, .sector-modal') : null;
}

function overlayStack() {
  if (!window.__v2Overlay) {
    const stack = [];
    const Z_BASE = 100;
    const Z_STEP = 5;
    const elOf = function (id) {
      if (id === 'kline') return document.getElementById('klineModal');
      if (id === 'sector') return document.getElementById('sector-modal');
      if (id === 'compare') return document.getElementById('klineCompare');
      return null;
    };
    const syncZ = function () {
      for (let i = 0; i < stack.length; i++) {
        const el = elOf(stack[i]);
        if (el) el.style.zIndex = String(Z_BASE + i * Z_STEP);
      }
    };
    window.__v2Overlay = {
      stack: stack,
      push: function (id) {
        const i = stack.indexOf(id);
        if (i >= 0) stack.splice(i, 1);
        stack.push(id);
        syncZ();
      },
      pop: function (id) {
        const i = stack.indexOf(id);
        if (i >= 0) stack.splice(i, 1);
        syncZ();
      },
      top: function () { return stack.length ? stack[stack.length - 1] : null; },
    };
  }
  return window.__v2Overlay;
}

function closeSectorModal(modal) {
  if (!modal || !modal.parentNode) return;
  const x = modal.querySelector ? modal.querySelector('.card-x') : null;
  if (x && typeof x.click === 'function') x.click();
  if (modal.parentNode) modal.remove();
}

function normalizeStockCode(code) {
  const s = String(code || '').trim();
  if (!s || s.indexOf('.') >= 0 || !/^\d{6}$/.test(s)) return s;
  const head = s.charAt(0);
  if (head === '6' || head === '5') return s + '.SH';
  if (head === '4' || head === '8') return s + '.BJ';
  if (/^92\d{4}$/.test(s)) return s + '.BJ';
  if (head === '9') return s + '.SH';
  return s + '.SZ';
}

function klineListOf(node) {
  if (node && Array.isArray(node._klineList) && node._klineList.length >= 2) {
    const out = [], seen = {};
    for (let i = 0; i < node._klineList.length; i++) {
      const x = node._klineList[i];
      const c = normalizeStockCode(x && x.code);
      if (!c || ctxIsIndexCode(c) || seen[c]) continue;
      seen[c] = 1;
      out.push({ code: c, name: (x && x.name) || '' });
    }
    if (out.length >= 2) return out;
  }
  const isStock = function (c) { return !!c && !ctxIsIndexCode(c); };
  const globalNames = {};
  (function () {
    const all = document.querySelectorAll('[data-open-name]');
    for (let i = 0; i < all.length; i++) {
      const el = all[i];
      const c = normalizeStockCode(el.getAttribute('data-open-kline') || el.getAttribute('data-code') || '');
      const n = el.getAttribute('data-open-name') || '';
      if (c && n && !globalNames[c]) globalNames[c] = n;
    }
  })();
  const collect = function (root) {
    if (!root || !root.querySelectorAll) return [];
    const out = [];
    const seen = {};
    const nodes = root.querySelectorAll('[data-open-kline], [data-code]');
    for (let i = 0; i < nodes.length; i++) {
      const el = nodes[i];
      const raw = String(el.getAttribute('data-open-kline') || el.getAttribute('data-code') || '').trim();
      const c = normalizeStockCode(raw);
      if (!isStock(c)) continue;
      let nm = el.getAttribute('data-open-name') || '';
      if (!nm) {
        const t = String(el.textContent || '').trim();
        if (t && t.length <= 8 && !/[0-9]/.test(t) && !/\s/.test(t)) nm = t;
      }
      if (seen[c]) {
        if (!seen[c].name && nm) seen[c].name = nm;
        continue;
      }
      seen[c] = { code: c, name: nm };
      out.push(seen[c]);
    }
    for (let i = 0; i < out.length; i++) {
      if (!out[i].name && globalNames[out[i].code]) out[i].name = globalNames[out[i].code];
    }
    return out;
  };
  let p = node && node.parentElement;
  while (p && p !== document.documentElement) {
    const list = collect(p);
    if (list.length >= 2) return list;
    p = p.parentElement;
  }
  return null;
}

function bindKlineBridge() {
  const embedded = window.parent !== window;
  const origin = embedded ? parentOrigin() : '*';
  document.addEventListener('click', function (event) {
    if (D.noteModeOn()) return;
    const t = event.target;
    if (!t || !t.closest) return;
    const hit = t.closest('[data-open-kline]') || t.closest('[data-open-amv]');
    const ctrl = t.closest('button, a, input, select, textarea, label, [role="button"], [contenteditable="true"]');
    if (ctrl && !(hit && ctrl.contains(hit))) return;
    const k = (hit && hit.hasAttribute('data-open-kline')) ? hit : null;
    const a = k ? null : hit;
    const node = k || a;
    if (!node) return;
    const code = (k ? node.getAttribute('data-open-kline') : node.getAttribute('data-open-amv')) || '';
    if (!code.trim()) return;
    const name = node.hasAttribute('data-open-name') ? (node.getAttribute('data-open-name') || '') : '';
    event.stopPropagation();
    const modal = sectorModalOf(node);
    if (k) {
      if (embedded) {
        try {
          window.parent.postMessage({ type: PM_KLINE, code: code.trim(), name: name }, origin);
        } catch (err) { console.warn('[shell] 转父页开 K 线失败', code, err); }
        closeSectorModal(modal);
      } else {
        ctxOpenKline(normalizeStockCode(code.trim()), name, klineListOf(node));
      }
      return;
    }
    if (ctxOpenSector(code.trim(), name)) closeSectorModal(modal);
  }, true);
  return true;
}

function bindCardJump() {
  document.addEventListener('panel:open-card', function (event) {
    const detail = (event && event.detail) || {};
    const want = detail.cardId || null;
    const pluginId = detail.pluginId || null;
    const pool = D.state.allCards.length ? D.state.allCards : D.state.cards;
    let meta = null;
    if (want) meta = pool.find(function (c) { return c.id === want; }) || null;
    if (!meta && pluginId) meta = pool.find(function (c) { return c.pluginId === pluginId; }) || null;
    if (!meta) { D.toast('未装载卡片：' + (want || pluginId || '未知')); return; }
    if (event.preventDefault) event.preventDefault();
    D.selectCard(meta.key, detail.args || null);
  });
  document.addEventListener('panel:open-kline', function (event) {
    const d = (event && event.detail) || {};
    if (!d.code) return;
    if (event.preventDefault) event.preventDefault();
    const list = (Array.isArray(d.list) && d.list.length) ? d.list : klineListOf(event.target);
    const opts = {
      forceMode: d.forceMode,
      forcePeriod: d.forcePeriod,
      viewMode: d.viewMode,
      period: d.period,
      intradayDate: d.intradayDate,
    };
    ctxOpenKline(d.code, d.name || '', list, opts);
  });
  document.addEventListener('panel:open-sector', function (event) {
    const d = (event && event.detail) || {};
    if (!d.code) return;
    if (event.preventDefault) event.preventDefault();
    ctxOpenSector(d.code, d.name || '');
  });
}

function ctxIsIndexCode(code) {
  return /\.TI$/i.test(String(code || '').trim());
}

function ctxOpenKline(code, name, list) {
  const opts = arguments[3] || null;
  code = normalizeStockCode(code);
  if (!code) return false;
  if (window.parent !== window) {
    try {
      window.parent.postMessage({ type: PM_KLINE, code: code, name: name || '' }, parentOrigin());
      return true;
    } catch (err) { /* 落到本页 */ }
  }
  const meta = D.findCardByPlugin('kline');
  if (!meta) { D.toast('未装载 K 线卡：' + code); return false; }
  let normList = null;
  if (Array.isArray(list) && list.length) {
    const out = [], seen = {};
    for (let i = 0; i < list.length; i++) {
      const x = list[i];
      const c = normalizeStockCode(x && (typeof x === 'string' ? x : x.code));
      if (!c || seen[c]) continue;
      seen[c] = 1;
      out.push({ code: c, name: (x && x.name) || '' });
    }
    if (out.length) normList = out;
  }
  ctxCtl.openKlineOverlay(meta, code, name, normList, opts);
  return true;
}

function compareCodes(code, list) {
  const arr = Array.isArray(list) ? list.filter(function (x) { return x && x.code; }) : [];
  const from = arr.findIndex(function (x) { return x.code === code; });
  if (from < 0) return [{ code: code, name: '' }];
  const out = [];
  for (let i = 0; i < arr.length && out.length < CMP_PASS_MAX; i++) {
    out.push(arr[(from + i) % arr.length]);
  }
  return out;
}

function ctxOpenCompare(code, list) {
  const codes = compareCodes(normalizeStockCode(code), list);
  if (codes.length < 2) { D.toast('这一批里只有 1 只，无法并列'); return false; }
  const meta = D.findCardByPlugin('kline');
  if (!meta) { D.toast('未装载 K 线卡：' + code); return false; }
  D.loadModule(meta.plugin).then(function (mod) {
    const fn = mod && (mod.openCompareStandalone || mod.openCompare);
    if (typeof fn !== 'function') { D.toast('多股并列不可用：kline 插件未导出入口'); return; }
    const api = D.makeCtx(meta.plugin, { id: meta.id, title: meta.title }).api;
    return Promise.resolve(fn({ api: api, codes: codes })).catch(function (err) {
      D.toast('多股并列打开失败：' + (err && err.message ? err.message : err));
    });
  }).catch(function (err) { D.toast('K 线插件加载失败：' + (err && err.message ? err.message : err)); });
  return true;
}

function findSectorPlugin() {
  const pool = D.state.allCards.length ? D.state.allCards : D.state.cards;
  return pool.find(function (c) { return c.pluginId === 'sector'; }) || null;
}

function ctxOpenSector(code, name) {
  if (!code) return false;
  const nm = name || code;
  const active = D.state.active && D.state.active.card;
  const activePlugin = D.state.active && D.state.active.key ? D.state.active.key.split('::')[0] : '';
  if (activePlugin === 'sector' && active && typeof active._openDetail === 'function') {
    try { active._openDetail(code, nm, null); return true; } catch (err) { /* 兜底 */ }
  }
  const meta = findSectorPlugin();
  if (meta) { ctxCtl.openSectorOverlay(meta, code, nm, 1); return true; }
  if (window.parent !== window) {
    try {
      window.parent.postMessage({ type: PM_AMV, code: code, name: name || '' }, parentOrigin());
      return true;
    } catch (err) { /* 兜底 */ }
  }
  D.toast('未装载板块卡：' + nm);
  return false;
}

function ctxItemsHtml(kind, code, name, groups, watchState, etfSec, list) {
  const esc = escapeHtml;
  if (kind === 'news') {
    const tit = String(name || '快讯').trim();
    const head = tit.length > 26 ? (tit.slice(0, 26) + '…') : tit;
    return '<div class="ctx-head">' + esc(head) + '</div>'
      + '<div class="ctx-item" data-act="ai-ask" data-prompt="news_impact">⚡ 问 AI：这条快讯有什么影响</div>'
      + '<div class="ctx-item" data-act="ai-ask" data-prompt="news_chain">🔗 问 AI：受益链与预期差</div>'
      + '<div class="ctx-sep"></div>'
      + '<div class="ctx-item" data-act="copy-news">📋 复制标题</div>';
  }
  const ws = (watchState && typeof watchState === 'object')
    ? watchState
    : { watched: !!watchState, groups: [], in_holdings: false, in_watchlist: false, in_mmdd: false, mmdd_group: '', mmdd_name: '' };
  const activeGids = new Set(Array.isArray(ws.groups) ? ws.groups : []);
  const g = (groups || []).map(function (x) {
    const on = (x.id === 'stock_default') ? !!ws.in_watchlist : activeGids.has(x.id);
    return '<div class="ctx-item" data-act="toggle-group" data-group="' + esc(x.id)
      + '" data-gname="' + esc(x.name) + '" data-on="' + (on ? '1' : '0') + '">'
      + '<span>' + esc(x.name) + '</span>'
      + '<span class="ctx-star' + (on ? ' is-on' : '') + '">' + (on ? '★' : '☆') + '</span></div>';
  }).join('');
  const hasAnyWatch = !!(ws.in_watchlist || ws.in_holdings || (kind === 'sector' && ws.watched));
  const addMenu = '<div class="ctx-item ctx-sub"><span>' + (hasAnyWatch ? '加入自选 ★' : '加入自选') + '</span><span class="ctx-arrow">›</span>'
    + '<div class="ctx-submenu ctx-menu">' + g
    + '<div class="ctx-sep"></div>'
    + '<div class="ctx-item" data-act="newgroup">新建分组…</div></div></div>';
  const mmddName = String(ws.mmdd_name || '');
  const mmddGid = String(ws.mmdd_group || '');
  const inMmdd = !!ws.in_mmdd;
  const mmddItem = kind === 'stock'
    ? ('<div class="ctx-item" data-act="toggle-mmdd" data-on="' + (inMmdd ? '1' : '0')
      + '" data-group="' + esc(mmddGid) + '" data-gname="' + esc(mmddName) + '">'
      + '<span>' + (inMmdd ? '已入选股' : '加入选股') + (mmddName ? ('（' + esc(mmddName) + '）') : '') + '</span>'
      + '<span class="ctx-star' + (inMmdd ? ' is-on' : '') + '">' + (inMmdd ? '★' : '☆') + '</span></div>')
    : '';
  const etfItem = (etfSec && etfSec.sector_code)
    ? ('<div class="ctx-item" data-act="amv" data-code="' + esc(etfSec.sector_code)
      + '" data-name="' + esc(etfSec.sector || '') + '">打开对应板块（'
      + esc(etfSec.sector || etfSec.sector_code) + '）</div>')
    : '';
  const openItem = kind === 'sector'
    ? ('<div class="ctx-item" data-act="amv">打开板块详情</div><div class="ctx-item" data-act="kline">打开 K 线（日线）</div>')
    : ('<div class="ctx-item" data-act="kline">' + (etfSec ? '打开 ETF 走势' : '打开 K 线') + '</div>' + etfItem);
  const cmpN = Array.isArray(list) ? list.length : 0;
  const cmpItem = (kind === 'stock' && cmpN >= 2) ? '<div class="ctx-item" data-act="compare">多股并列</div>' : '';
  const aiMeta = D && typeof D.getAiMenuMeta === 'function' ? D.getAiMenuMeta() : null;
  const isHold = kind === 'stock' && !!(ws.in_holdings || (aiMeta && typeof aiMeta.isHolding === 'function' && aiMeta.isHolding(code)));
  const aiDefPrompt = kind === 'sector' ? 'sector_quick' : 'stock_quick';
  const aiSubItems = kind === 'sector'
    ? '<div class="ctx-item" data-act="ai-ask" data-prompt="sector_quick">🧭 板块主线与虚正体检</div>'
    : (
      (isHold ? '<div class="ctx-item" data-act="ai-ask" data-prompt="stock_holding">🛡 持仓处置剧本（持仓）</div>' : '')
      + '<div class="ctx-item" data-act="ai-ask" data-prompt="stock_quick">⚡ 一眼体检（3秒速览）</div>'
      + '<div class="ctx-item" data-act="ai-ask" data-prompt="stock_deep">📊 深度诊断</div>'
      + '<div class="ctx-item" data-act="ai-ask" data-prompt="stock_risk">🚨 排雷与异动归因</div>'
      + (isHold ? '' : '<div class="ctx-item" data-act="ai-ask" data-prompt="stock_holding">🛡 持仓处置剧本</div>')
    );
  const aiBlock = '<div class="ctx-sep"></div>'
    + '<div class="ctx-item" data-act="ai-ask" data-prompt="' + aiDefPrompt + '">✨ AI 速诊</div>'
    + '<div class="ctx-item ctx-sub">🤖 问 AI<span class="ctx-arrow">›</span>'
    + '<div class="ctx-submenu ctx-menu">' + aiSubItems + '</div></div>';
  return '<div class="ctx-head">' + esc(name && name !== code ? (name + ' · ' + code) : code) + '</div>'
    + addMenu + mmddItem
    + '<div class="ctx-sep"></div>' + openItem + cmpItem + '<div class="ctx-item" data-act="copy">复制代码</div>'
    + aiBlock;
}

function ctxRunAction(item) {
  const ctxState = ctxCtl.state;
  const node = ctxState.node;
  if (!item || !node) return;
  const act = item.getAttribute('data-act') || '';
  const kind = node.dataset.ctxKind || 'stock';
  const code = item.getAttribute('data-code') || node.dataset.ctxCode || '';
  const name = item.hasAttribute('data-name') ? (item.getAttribute('data-name') || '') : (node.dataset.ctxName || '');
  if (act === 'toggle-group') {
    const group = item.getAttribute('data-group') || '';
    const gname = item.getAttribute('data-gname') || '';
    const on = item.getAttribute('data-on') === '1';
    ctxCtl.ctxClose();
    if (on) ctxCtl.ctxRemoveWatch(code, name, group, gname);
    else ctxCtl.ctxAddWatch(kind, code, name, group);
  } else if (act === 'toggle-mmdd') {
    const group = item.getAttribute('data-group') || '';
    const gname = item.getAttribute('data-gname') || '';
    const on = item.getAttribute('data-on') === '1';
    ctxCtl.ctxClose();
    if (on && group) ctxCtl.ctxRemoveWatch(code, name, group, '选股 ' + gname);
    else ctxCtl.ctxAddWatch('stock', code, name, '', { autoMmdd: true });
  } else if (act === 'add') {
    const group = item.getAttribute('data-group') || '';
    ctxCtl.ctxClose();
    ctxCtl.ctxAddWatch(kind, code, name, group);
  } else if (act === 'remove') {
    ctxCtl.ctxClose();
    ctxCtl.ctxRemoveWatch(code, name);
  } else if (act === 'newgroup') {
    ctxCtl.ctxClose();
    const label = kind === 'sector' ? '板块' : '个股';
    const nm = String(window.prompt('新建' + label + '分组名称：') || '').trim();
    if (!nm) return;
    fetch('/api/p/watchlist/group/add', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: nm, kind: kind }),
    }).then(function (res) { return res.json(); }).then(function (data) {
      ctxState.groupsAt = 0;
      if (data && data.ok !== false && data.group && data.group.id) ctxCtl.ctxAddWatch(kind, code, name, data.group.id);
      else D.toast('建组失败：' + ((data && data.detail) || '未知错误'));
    }).catch(function (err) { D.toast('建组失败：' + err.message); });
  } else if (act === 'kline') {
    const list = ctxState.list;
    ctxCtl.ctxClose();
    ctxOpenKline(code, name, list);
  } else if (act === 'compare') {
    const list = ctxState.list;
    ctxCtl.ctxClose();
    ctxOpenCompare(code, list);
  } else if (act === 'amv') {
    ctxCtl.ctxClose();
    ctxOpenSector(code, name);
  } else if (act === 'copy') {
    ctxCtl.ctxClose();
    ctxCtl.ctxCopy(code);
  } else if (act === 'copy-news') {
    const nm = (ctxState.newsMeta && ctxState.newsMeta.fallbackTitle) || name || code;
    ctxCtl.ctxClose();
    ctxCtl.ctxCopy(nm);
  } else if (act === 'ai-ask') {
    const promptId = item.getAttribute('data-prompt') || '';
    const newsMeta = ctxState.newsMeta;
    ctxCtl.ctxClose();
    const detail = kind === 'news'
      ? {
        scope: 'news',
        promptId: promptId || 'news_impact',
        uid: (newsMeta && newsMeta.uid) || '',
        name: (newsMeta && newsMeta.name) || name || '',
        fallbackTitle: (newsMeta && newsMeta.fallbackTitle) || name || '',
        fallbackText: (newsMeta && newsMeta.fallbackText) || '',
        source: 'ctxmenu',
      }
      : {
        scope: kind === 'sector' ? 'sector' : 'stock',
        promptId: promptId || (kind === 'sector' ? 'sector_quick' : 'stock_quick'),
        code: code,
        name: name || '',
        source: 'ctxmenu',
      };
    try { document.dispatchEvent(new CustomEvent('panel:ai-ask', { detail: detail })); } catch (_) {}
  } else {
    ctxCtl.ctxClose();
  }
}

export function initOverlayBridge(deps) {
  D = deps;
  overlayStack();
  ctxCtl = createCtxController({
    toast: deps.toast,
    makeCtx: deps.makeCtx,
    loadModule: deps.loadModule,
    selectCard: deps.selectCard,
    klineListOf,
    ctxIsIndexCode,
    parentOrigin,
    pmKline: PM_KLINE,
    pmAmv: PM_AMV,
    buildItemsHtml: ctxItemsHtml,
    onRunAction: ctxRunAction,
  });
  return {
    bindKlineBridge,
    bindCardJump,
    bindCtxMenu: ctxCtl.bindCtxMenu,
    ctxOpenKline,
    ctxOpenSector,
  };
}

export { overlayStack, normalizeStockCode, klineListOf, compareCodes, ctxItemsHtml, ctxRunAction };
