// 面板 v2 壳 · 侧栏导航与卡片目录索引。
import { esc as escapeHtml } from './shared/format.js';

// 侧栏导航兜底表（manifest.nav 优先）；amv / kline / paper / news 不占导航位；score / emotion 为纯后端插件。
const NAV = [
  { key: 'dashboard::dashboard.main',       label: '仪表盘',
    icon: '<path d="M4 19a8 8 0 0 1 16 0"/><path d="M12 19l4.5-5"/>' },
  { key: 'alert::alert.main',               label: '预警',
    icon: '<path d="M12 3.5a5.5 5.5 0 0 0-5.5 5.5c0 4-1.5 5.5-1.5 5.5h14s-1.5-1.5-1.5-5.5A5.5 5.5 0 0 0 12 3.5z"/><path d="M9.6 18.4a2.6 2.6 0 0 0 4.8 0"/>' },
  { key: 'intraday::intraday.main',         label: '盘中',
    icon: '<path d="M3 12h3.5l2.5-7 4 14 2.5-7H21"/>' },
  { key: 'event::event.main',               label: '事件',
    icon: '<rect x="1.5" y="5" width="21" height="14" rx="3"/><text x="12" y="12.3" text-anchor="middle" dominant-baseline="central" fill="currentColor" stroke="none" font-size="7.6" font-weight="800" font-family="system-ui,-apple-system,sans-serif" letter-spacing="0.2">NEW</text>' },
  { key: 'sector::sector.board',            label: '板块',
    icon: '<rect x="3" y="3" width="7.5" height="7.5" rx="1.2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.2"/>' },
  { key: 'concept::concept.main',           label: '概念',
    icon: '<path d="M12 3a6 6 0 0 0-3.8 10.6c.6.5.9 1.2.9 1.9h5.8c0-.7.3-1.4.9-1.9A6 6 0 0 0 12 3z"/><path d="M9.5 18.5h5M10.5 21h3"/>' },
  { key: 'review::review.main',             label: '复盘',
    icon: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M8 3v15"/>' },
  { key: 'watchlist::watchlist.main',       label: '自选池',
    icon: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>' },
  { key: 'selection::selection.main',       label: '选股',
    icon: '<path d="M4 5h16"/><path d="M6 10h12"/><path d="M8 15h8"/><path d="M10 20h4"/>' },
  // score / emotion 已转为纯后端数据插件（独立隐藏前端卡已于第三阶段剥离）
  { key: 'thermometer::thermometer.main',   label: '情绪温度计',
    icon: '<path d="M9.2 3.6a2.8 2.8 0 0 1 5.6 0v8.5a3.9 3.9 0 1 1-5.6 0z"/><path d="M12 8.6v6.6"/><path d="M15.2 6.4h3M15.2 9.2h2.2M15.2 12h3"/>' },
  { key: 'valuation::valuation.main',       label: '估值',
    icon: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.6"/><path d="M12 3.5v3.2M12 17.3v3.2M3.5 12h3.2M17.3 12h3.2"/>' },
  { key: 'daxiao::daxiao.main',             label: '大霄',
    icon: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7 16l3.5-4 3 2.5L17 8"/>' },
  { key: 'ops::ops.main',                   label: '后台',
    icon: '<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/><circle cx="7" cy="7" r="1"/><circle cx="7" cy="17" r="1"/>' },
];

const DEFAULT_NAV_ICON = '<circle cx="12" cy="12" r="7"/>';

function railIcon(paths) {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    + 'stroke-linecap="round" stroke-linejoin="round">' + (paths || DEFAULT_NAV_ICON) + '</svg>';
}

/** manifest.nav 优先 + 壳内 NAV 兜底：加新页签只需改插件 manifest.json，不需改 shell.js。 */
function navItems(pool) {
  const byKey = new Map();
  const firstMainByPlugin = new Map();
  const seenPlugins = [];
  const seenPid = new Set();

  for (const c of pool) {
    byKey.set(c.key, c);
    const prev = firstMainByPlugin.get(c.pluginId);
    if (!prev || (c.slot === 'main' && prev.slot !== 'main')) firstMainByPlugin.set(c.pluginId, c);
    if (c.plugin && !seenPid.has(c.pluginId)) { seenPid.add(c.pluginId); seenPlugins.push(c.plugin); }
  }

  const manifestNav = new Map();
  for (const p of seenPlugins) {
    if (!p || !p.nav || !p.nav.label) continue;
    const targetKey = (p.nav.key && byKey.has(p.nav.key))
      ? p.nav.key
      : (firstMainByPlugin.has(p.id) ? firstMainByPlugin.get(p.id).key : '');
    if (!targetKey || !byKey.has(targetKey)) continue;
    manifestNav.set(targetKey, {
      key: targetKey,
      label: String(p.nav.label),
      icon: p.nav.icon || DEFAULT_NAV_ICON,
      order: typeof p.nav.order === 'number' ? p.nav.order : 100,
      _src: 0,
      _idx: manifestNav.size,
    });
  }

  const merged = [];
  for (let i = 0; i < NAV.length; i++) {
    const nav = NAV[i];
    if (!byKey.has(nav.key) || manifestNav.has(nav.key)) continue;
    merged.push({ key: nav.key, label: nav.label, icon: nav.icon, order: (i + 1) * 10, _src: 1, _idx: i });
  }
  for (const item of manifestNav.values()) merged.push(item);
  merged.sort(function (a, b) { return (a.order - b.order) || (a._src - b._src) || (a._idx - b._idx); });
  return merged.map(function (it) { return { key: it.key, label: it.label, icon: it.icon }; });
}

function flattenCards(plugins) {
  const cards = [];
  for (const plugin of plugins) {
    if (plugin.enabled === false) continue;
    const fe = plugin.frontend || {};
    for (const card of fe.cards || []) {
      cards.push({
        key: plugin.id + '::' + card.id,
        id: card.id,
        title: card.title || card.id,
        slot: card.slot || 'main',
        order: typeof card.order === 'number' ? card.order : 100,
        plugin: plugin,
        pluginId: plugin.id,
        pluginName: plugin.name || plugin.id,
      });
    }
  }
  cards.sort(function (a, b) { return (a.order - b.order) || a.key.localeCompare(b.key); });
  return cards;
}

export const CARD_SS_KEY = 'v2.shell.activeCard';

export function readHashCard(hashStr) {
  if (typeof hashStr !== 'string' || !hashStr) return '';
  const body = hashStr.charAt(0) === '#' ? hashStr.slice(1) : hashStr;
  const m = body.match(/(?:^|&)card=([^&]+)/);
  if (!m) return '';
  try {
    return decodeURIComponent(m[1]).trim();
  } catch (err) {
    return '';
  }
}

export function readPersistedCard(loc, ss) {
  const fromHash = readHashCard(loc && loc.hash);
  if (fromHash) return fromHash;
  try {
    if (ss && typeof ss.getItem === 'function') {
      return String(ss.getItem(CARD_SS_KEY) || '').trim();
    }
  } catch (err) { /* 忽略 */ }
  return '';
}

export function persistActiveCard(key, { historyObj, locationObj, storageObj } = {}) {
  const k = String(key || '').trim();
  if (!k) return;
  try {
    if (storageObj && typeof storageObj.setItem === 'function') {
      storageObj.setItem(CARD_SS_KEY, k);
    }
  } catch (err) { /* 忽略 */ }
  try {
    if (historyObj && typeof historyObj.replaceState === 'function') {
      const loc = locationObj || {};
      const nextUrl = (loc.pathname || '/') + (loc.search || '') + '#card=' + encodeURIComponent(k);
      historyObj.replaceState(null, '', nextUrl);
    }
  } catch (err) { /* 忽略 */ }
}

export function resolveInitialCardKey({ wantCard, cards, allCards, persistedKey } = {}) {
  const list = Array.isArray(cards) ? cards : [];
  const all = Array.isArray(allCards) ? allCards : [];
  if (String(wantCard || '').trim()) {
    return (list[0] && list[0].key) || '';
  }
  const pk = String(persistedKey || '').trim();
  if (pk) {
    const hit = all.find(function (c) { return c && (c.key === pk || c.id === pk); });
    if (hit) return hit.key;
  }
  const firstNav = navItems(all.length ? all : list)[0];
  return (firstNav && firstNav.key) || (list[0] && list[0].key) || '';
}

export function createNavController({ el, state, selectCard }) {
  let lastInkTop = null;
  let inkStretchAnim = null;

  function initRailTip() {
    if (typeof document === 'undefined' || !document.body) return;
    const rail = document.getElementById('rail');
    if (!rail || document.getElementById('rail-tip')) return;
    const tip = document.createElement('div');
    tip.id = 'rail-tip';
    tip.className = 'rail-tip';
    tip.setAttribute('data-un', '1');
    tip.setAttribute('aria-hidden', 'true');
    tip.hidden = true;
    document.body.append(tip);
    document.body.classList.add('has-rail-tip');
    const show = function (btn) {
      if (!btn) { tip.hidden = true; return; }
      const label = btn.getAttribute('aria-label') || btn.title || '';
      if (!label) { tip.hidden = true; return; }
      const r = btn.getBoundingClientRect();
      tip.textContent = label;
      tip.style.left = Math.round(r.right + 10) + 'px';
      tip.style.top = Math.round(r.top + r.height * 0.5) + 'px';
      tip.hidden = false;
    };
    const hide = function () { tip.hidden = true; };
    rail.addEventListener('pointerover', function (ev) {
      show(ev.target && ev.target.closest ? ev.target.closest('.rail-btn') : null);
    });
    rail.addEventListener('pointerleave', hide);
    rail.addEventListener('focusin', function (ev) {
      show(ev.target && ev.target.closest ? ev.target.closest('.rail-btn') : null);
    });
    rail.addEventListener('focusout', hide);
    rail.addEventListener('click', hide);
  }
  initRailTip();

  function syncNavActive(loadingKey, opts) {
    if (loadingKey && typeof loadingKey === 'object') { opts = loadingKey; loadingKey = null; }
    const immediate = !!(opts && opts.immediate);
    const activeKey = state.active ? state.active.key : null;
    if (!el.railTabs) return;
    let activeBtn = null;
    for (const btn of el.railTabs.querySelectorAll('.rail-btn')) {
      const on = btn.dataset.cardKey === activeKey;
      const ld = !!(loadingKey && btn.dataset.cardKey === loadingKey);
      btn.setAttribute('aria-current', String(on));
      btn.classList.toggle('active', on);
      btn.classList.toggle('is-loading', ld);
      if (on) activeBtn = btn;
    }
    if (el.railInk) {
      if (activeBtn) {
        const nextTop = activeBtn.offsetTop;
        if (immediate) {
          if (inkStretchAnim) { inkStretchAnim.cancel(); inkStretchAnim = null; }
          el.railInk.style.transition = 'none';
          el.railInk.style.transform = 'translateY(' + nextTop + 'px)';
          el.railInk.classList.add('on');
          void el.railInk.offsetTop;
          el.railInk.style.transition = '';
          lastInkTop = nextTop;
          return;
        }
        el.railInk.style.transform = 'translateY(' + nextTop + 'px)';
        el.railInk.classList.add('on');
        const reduced = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
        if (lastInkTop !== null && Math.abs(nextTop - lastInkTop) >= 44 && state.fx !== 'off' && !reduced && typeof el.railInk.animate === 'function') {
          if (inkStretchAnim) inkStretchAnim.cancel();
          const midY = (lastInkTop + nextTop) * 0.5;
          inkStretchAnim = el.railInk.animate([
            { transform: 'translateY(' + lastInkTop + 'px) scaleX(1) scaleY(1)' },
            { transform: 'translateY(' + midY + 'px) scaleX(0.92) scaleY(1.14)', offset: 0.45 },
            { transform: 'translateY(' + nextTop + 'px) scaleX(1) scaleY(1)' },
          ], { duration: 180, easing: 'cubic-bezier(.22,1,.36,1)' });
        }
        lastInkTop = nextTop;
      } else {
        el.railInk.classList.remove('on');
      }
    }
  }

  function renderNav() {
    lastInkTop = null;
    const wrap = el.railTabs;
    if (!wrap) return;
    wrap.textContent = '';
    const pool = state.allCards.length ? state.allCards : state.cards;
    const items = navItems(pool);
    if (!items.length) {
      el.railInk = null;
      const tip = document.createElement('div');
      tip.className = 'sp-empty';
      tip.textContent = state.plugins.length ? '无卡片' : '无插件';
      wrap.append(tip);
      return;
    }
    const ink = document.createElement('span');
    ink.className = 'rail-ink';
    ink.setAttribute('aria-hidden', 'true');
    wrap.append(ink);
    el.railInk = ink;
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'rail-btn';
      btn.dataset.cardKey = it.key;
      btn.dataset.navOrigIdx = String(i);
      btn.setAttribute('aria-label', it.label);
      btn.title = it.label;
      btn.innerHTML = railIcon(it.icon) + '<span class="tip">' + escapeHtml(it.label) + '</span>';
      btn.addEventListener('click', function () { selectCard(it.key); });
      wrap.append(btn);
    }
    syncNavActive();
  }

  function bindNavKeys() {
    document.addEventListener('keydown', function (event) {
      if (event.defaultPrevented) return;
      if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
      if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      const t = event.target;
      if (t && t.closest && t.closest('input, textarea, select, [contenteditable="true"]')) return;
      const ov = window.__v2Overlay;
      if (ov && typeof ov.top === 'function' && ov.top()) return;
      const menu = document.getElementById('ctx-menu');
      if (menu && !menu.hidden) return;
      if (el.sPanel && !el.sPanel.hidden) return;
      const domBtns = (el.railTabs && typeof el.railTabs.querySelectorAll === 'function')
        ? Array.from(el.railTabs.querySelectorAll('.rail-btn:not(.is-sim-locked)')) : [];
      const keys = domBtns.length
        ? domBtns.map(function (b) { return (b.dataset && b.dataset.cardKey) || ''; }).filter(Boolean)
        : navItems(state.allCards.length ? state.allCards : state.cards).map(function (x) { return x.key; });
      if (keys.length < 2) return;
      const curKey = state.active ? state.active.key : '';
      let idx = keys.indexOf(curKey);
      if (idx < 0) idx = 0;
      const step = event.key === 'ArrowDown' ? 1 : -1;
      const nextKey = keys[(idx + step + keys.length) % keys.length];
      if (!nextKey || nextKey === curKey) return;
      event.preventDefault();
      selectCard(nextKey);
    });
    window.addEventListener('hashchange', function () {
      if (state.singleCard) return;
      const key = readHashCard(location.hash);
      if (!key) return;
      const pool = state.allCards.length ? state.allCards : state.cards;
      const target = pool.find(function (c) { return c.key === key || c.id === key; });
      if (!target) return;
      if (state.active && state.active.key === target.key) return;
      selectCard(target.key);
    });
  }

  return { renderNav, syncNavActive, bindNavKeys };
}

export { NAV, DEFAULT_NAV_ICON, railIcon, navItems, flattenCards };
