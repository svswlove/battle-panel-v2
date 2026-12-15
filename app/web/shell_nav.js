// 面板 v2 壳 · 侧栏导航与卡片目录索引。
import { esc as escapeHtml } from './shared/format.js';

// 侧栏导航兜底表（manifest.nav 优先）；amv / kline / paper / news 不占导航位；score / emotion 为纯后端插件。
const NAV = [
  { key: 'intraday::intraday.main',         label: '盘中',
    subTabs: [{ key: 'intraday::intraday.main', label: '盘中' }, { key: 'event::event.main', label: '事件' }],
    icon: '<path d="M3 12h3.5l2.5-7 4 14 2.5-7H21"/>' },
  { key: 'thermometer::thermometer.main',   label: '温度计',
    icon: '<path d="M9.2 3.6a2.8 2.8 0 0 1 5.6 0v8.5a3.9 3.9 0 1 1-5.6 0z"/><path d="M12 8.6v6.6"/><path d="M15.2 6.4h3M15.2 9.2h2.2M15.2 12h3"/>' },
  { key: 'sector::sector.board',            label: '板块',
    subTabs: [{ key: 'sector::sector.board', label: '板块' }, { key: 'concept::concept.main', label: '概念' }],
    icon: '<rect x="3" y="3" width="7.5" height="7.5" rx="1.2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.2"/>' },
  { key: 'daxiao::daxiao.main',             label: '估值',
    subTabs: [{ key: 'daxiao::daxiao.main', label: '大霄观测台' }, { key: 'valuation::valuation.main', label: '个股估值' }],
    icon: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.6"/><path d="M12 3.5v3.2M12 17.3v3.2M3.5 12h3.2M17.3 12h3.2"/>' },
  { key: 'watchlist::watchlist.main',       label: '自选',
    icon: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>' },
  { key: 'selection::selection.main',       label: '选股',
    subTabs: [{ key: 'selection::selection.main', label: '选股' }, { key: 'perfect_chart::perfect_chart.main', label: '完美图' }],
    icon: '<path d="M4 5h16"/><path d="M6 10h12"/><path d="M8 15h8"/><path d="M10 20h4"/>' },
  { key: 'review::review.main',             label: '复盘',
    icon: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M8 3v15"/>' },
  { key: 'dashboard::dashboard.main',       label: '模拟道场', fallbackLabel: '仪表盘',
    subTabs: [{ key: 'dashboard::dashboard.main', label: '仪表盘' }, { key: 'sim::sim.main', label: '模拟道场' }],
    icon: '<path d="M4 19a8 8 0 0 1 16 0"/><path d="M12 19l4.5-5"/>' },
  { key: 'alert::alert.main',               label: '预警', section: 'bottom',
    icon: '<path d="M12 3.5a5.5 5.5 0 0 0-5.5 5.5c0 4-1.5 5.5-1.5 5.5h14s-1.5-1.5-1.5-5.5A5.5 5.5 0 0 0 12 3.5z"/><path d="M9.6 18.4a2.6 2.6 0 0 0 4.8 0"/>' },
  { key: 'ops::ops.main',                   label: '后台', section: 'bottom',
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
      section: p.nav.section === 'bottom' ? 'bottom' : 'main',
      order: typeof p.nav.order === 'number' ? p.nav.order : 100,
      _src: 0,
      _idx: manifestNav.size,
    });
  }

  const merged = [];
  const absorbedKeys = new Set();
  for (let i = 0; i < NAV.length; i++) {
    const nav = NAV[i];
    const presentSubs = Array.isArray(nav.subTabs)
      ? nav.subTabs.filter(function (st) { return byKey.has(st.key); })
      : [];
    if (byKey.has(nav.key)) {
      if (manifestNav.has(nav.key)) continue;
      for (const st of presentSubs) {
        if (st.key !== nav.key) absorbedKeys.add(st.key);
      }
      merged.push({
        key: nav.key,
        label: (presentSubs.length >= 2 || !nav.fallbackLabel) ? nav.label : nav.fallbackLabel,
        icon: nav.icon,
        section: nav.section || 'main',
        subTabs: presentSubs.length ? presentSubs.map(function (st) { return { key: st.key, label: st.label }; }) : undefined,
        order: (i + 1) * 10,
        _src: 1,
        _idx: i,
      });
    } else if (presentSubs.length > 0) {
      if (presentSubs.length === 1 && manifestNav.has(presentSubs[0].key)) continue;
      for (let j = 1; j < presentSubs.length; j++) absorbedKeys.add(presentSubs[j].key);
      merged.push({
        key: presentSubs[0].key,
        label: presentSubs[0].label,
        icon: nav.icon,
        section: nav.section || 'main',
        subTabs: presentSubs.length >= 2 ? presentSubs.map(function (st) { return { key: st.key, label: st.label }; }) : undefined,
        order: (i + 1) * 10,
        _src: 1,
        _idx: i,
      });
    }
  }
  for (const item of manifestNav.values()) {
    if (!absorbedKeys.has(item.key)) merged.push(item);
  }
  const secRank = function (s) { return s === 'bottom' ? 1 : 0; };
  merged.sort(function (a, b) {
    return (secRank(a.section) - secRank(b.section)) || (a.order - b.order) || (a._src - b._src) || (a._idx - b._idx);
  });
  return merged.map(function (it) {
    const out = { key: it.key, label: it.label, icon: it.icon, section: it.section };
    if (it.subTabs) out.subTabs = it.subTabs;
    return out;
  });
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

export function createNavController({ el, state, selectCard, toast }) {
  let lastInkTop = null;
  let inkStretchAnim = null;
  let subToParentMap = new Map();
  let dockObs = null;
  let dockHost = null;
  let isDocking = false;
  let fallbackTimer = null;
  let lastSubtabAnim = null;
  const notify = typeof toast === 'function' ? toast : function () {};

  function getSubtabDir(fromKey, toKey) {
    if (!fromKey || !toKey || fromKey === toKey) return 1;
    const grp = subToParentMap.get(toKey) || subToParentMap.get(fromKey);
    const subs = (grp && Array.isArray(grp.subTabs)) ? grp.subTabs : [];
    const i1 = subs.findIndex(function (s) { return s.key === fromKey; });
    const i2 = subs.findIndex(function (s) { return s.key === toKey; });
    if (i1 >= 0 && i2 >= 0) return i2 >= i1 ? 1 : -1;
    return 1;
  }

  function isMotionReduced() {
    if (state.fx === 'off') return true;
    try { return !!(typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (err) { return false; }
  }

  const SUBTAB_DOCKS = {
    intraday: '.it-top',
    event: '.ev-hero-l',
    sector: '.sec-top-l',
    concept: '.cp-hero-l',
    daxiao: '.dx-banner-title-row',
    valuation: '.val-bar-left',
    selection: '.sel-top',
    perfect_chart: '.pc-head',
    dashboard: '.sim-dash-strip .sim-dash-grp',
    sim: '.sim-topbar-l',
  };

  function stopDockObs() {
    if (fallbackTimer) { clearTimeout(fallbackTimer); fallbackTimer = null; }
    if (dockObs) { dockObs.disconnect(); dockObs = null; }
    dockHost = null;
  }

  function resolveParentKey(cardKey) {
    if (!cardKey) return null;
    const p = subToParentMap.get(cardKey);
    return p ? p.key : cardKey;
  }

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

  function positionSubtabInk(track, groupKey, activeKey, isHold) {
    if (!track || typeof track.querySelector !== 'function') return;
    const ink = track.querySelector('.shell-subtab-ink');
    const actBtn = track.querySelector('.shell-subtab.is-active');
    if (!ink || !actBtn) {
      if (ink) ink.classList.remove('on');
      return;
    }
    const toLeft = actBtn.offsetLeft;
    const toWidth = actBtn.offsetWidth;
    if (toWidth <= 0) {
      if (typeof requestAnimationFrame === 'function') {
        requestAnimationFrame(function () { positionSubtabInk(track, groupKey, activeKey, isHold); });
      }
      return;
    }
    ink.style.width = toWidth + 'px';
    ink.style.transform = 'translateX(' + toLeft + 'px)';
    ink.classList.add('on');
    if (lastSubtabAnim && lastSubtabAnim.groupKey === groupKey && lastSubtabAnim.fromKey !== activeKey && (Date.now() - lastSubtabAnim.at) < 900) {
      const anim = lastSubtabAnim;
      const totalDur = state.fx === 'light' ? 120 : 220;
      const canAnim = !isMotionReduced() && typeof ink.animate === 'function' && anim.fromWidth > 0 && Math.abs(toLeft - anim.fromLeft) >= 4;
      if (anim.startedAt > 0) {
        if (!isHold) lastSubtabAnim = null;
        const elapsed = Date.now() - anim.startedAt;
        const rem = totalDur - elapsed;
        if (rem > 24 && canAnim) {
          const u = Math.max(0, Math.min(1, elapsed / totalDur));
          const ease = 1 - Math.pow(1 - u, 3);
          const curL = anim.fromLeft + (toLeft - anim.fromLeft) * ease;
          const curW = anim.fromWidth + (toWidth - anim.fromWidth) * ease;
          try {
            ink.animate([
              { transform: 'translateX(' + curL + 'px)', width: curW + 'px' },
              { transform: 'translateX(' + toLeft + 'px)', width: toWidth + 'px' },
            ], { duration: rem, easing: 'cubic-bezier(.22,1,.36,1)' });
          } catch (err) { /* 忽略不支持 animate 环境 */ }
        }
      } else {
        if (isHold) anim.startedAt = Date.now();
        else lastSubtabAnim = null;
        if (canAnim) {
          const midLeft = (anim.fromLeft + toLeft) * 0.5;
          const midWidth = Math.max(anim.fromWidth, toWidth) + 6;
          try {
            ink.animate([
              { transform: 'translateX(' + anim.fromLeft + 'px) scaleY(1)', width: anim.fromWidth + 'px' },
              { transform: 'translateX(' + midLeft + 'px) scaleY(0.94)', width: midWidth + 'px', offset: 0.45 },
              { transform: 'translateX(' + toLeft + 'px) scaleY(1)', width: toWidth + 'px' },
            ], { duration: totalDur, easing: 'cubic-bezier(.22,1,.36,1)' });
          } catch (err) { /* 忽略不支持 animate 环境 */ }
        }
      }
    }
  }

  function buildSubTabsTrack(subs, activeKey, docked, sig) {
    const track = document.createElement('div');
    track.className = 'shell-subtabs-track has-ink' + (docked ? ' is-docked' : '');
    track.setAttribute('role', 'tablist');
    track.setAttribute('data-shell-subtab-track', '1');
    track.setAttribute('data-un', '1');
    track.dataset.sig = sig;
    const ink = document.createElement('span');
    ink.className = 'shell-subtab-ink';
    ink.setAttribute('aria-hidden', 'true');
    track.append(ink);
    const simApi = (typeof window !== 'undefined' && window.__v2SimShell) ? window.__v2SimShell : null;
    for (const st of subs) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'shell-subtab';
      btn.setAttribute('role', 'tab');
      btn.dataset.subtabKey = st.key;
      const isAct = st.key === activeKey;
      const isLocked = !!(simApi && typeof simApi.isCardLocked === 'function' && simApi.isCardLocked(st.key));
      btn.classList.toggle('is-active', isAct);
      btn.setAttribute('aria-selected', String(isAct));
      btn.classList.toggle('is-sim-locked', isLocked);
      if (isLocked) {
        btn.title = '🔒 「' + st.label + '」时光机防剧透已锁定';
        btn.innerHTML = escapeHtml(st.label) + '<span class="shell-subtab-lock" aria-hidden="true">🔒</span>';
      } else {
        btn.textContent = st.label;
      }
      btn.addEventListener('click', function () {
        const lockedNow = !!(typeof window !== 'undefined' && window.__v2SimShell
          && typeof window.__v2SimShell.isCardLocked === 'function'
          && window.__v2SimShell.isCardLocked(st.key));
        if (lockedNow) {
          notify('🔒 「' + st.label + '」时光机防剧透已锁定');
          return;
        }
        if (state.active && state.active.key === st.key) return;
        const curAct = track.querySelector('.shell-subtab.is-active');
        if (curAct && curAct.offsetWidth > 0) {
          lastSubtabAnim = {
            groupKey: resolveParentKey(st.key),
            fromKey: state.active ? state.active.key : '',
            fromLeft: curAct.offsetLeft,
            fromWidth: curAct.offsetWidth,
            at: Date.now(),
            startedAt: 0,
          };
        }
        selectCard(st.key);
      });
      track.append(btn);
    }
    return track;
  }

  function renderSubTabs(loadingKey) {
    const bar = el.subtabs;
    if (!bar) return;
    const host = state.active ? state.active.host : null;
    const clearBar = function () {
      if (bar.classList) bar.classList.remove('is-dock-hold');
      if (bar.style) bar.style.top = '';
      bar.hidden = true;
      bar.textContent = '';
    };
    if (state.singleCard) {
      stopDockObs();
      if (host && host.dataset) delete host.dataset.shellSubtabDocked;
      clearBar();
      return;
    }
    const curKey = (state.active ? state.active.key : null) || loadingKey || null;
    const group = curKey ? subToParentMap.get(curKey) : null;
    const subs = (group && Array.isArray(group.subTabs)) ? group.subTabs : [];
    if (subs.length < 2) {
      stopDockObs();
      if (host) {
        for (const old of Array.from(host.querySelectorAll('[data-shell-subtab-track="1"]'))) old.remove();
        if (host.dataset) delete host.dataset.shellSubtabDocked;
      }
      clearBar();
      return;
    }
    const activeKey = state.active ? state.active.key : null;
    const simApi = (typeof window !== 'undefined' && window.__v2SimShell) ? window.__v2SimShell : null;
    const sig = String(activeKey || '') + '|' + subs.map(function (st) {
      const lk = !!(simApi && typeof simApi.isCardLocked === 'function' && simApi.isCardLocked(st.key));
      return st.key + ':' + (lk ? '1' : '0');
    }).join(',');
    const dockSel = activeKey ? (SUBTAB_DOCKS[String(activeKey).split('::')[0]] || '') : '';

    const groupKey = resolveParentKey(activeKey);
    const paintFallback = function () {
      if (host && host.dataset) delete host.dataset.shellSubtabDocked;
      if (bar.classList) bar.classList.remove('is-dock-hold');
      if (bar.style) bar.style.top = '';
      const curFirst = bar.firstElementChild;
      if (curFirst && curFirst.dataset && curFirst.dataset.shellSubtabTrack === '1' && curFirst.dataset.sig === sig && !bar.hidden) {
        positionSubtabInk(curFirst, groupKey, activeKey, false);
        return;
      }
      bar.hidden = false;
      bar.textContent = '';
      const tr = buildSubTabsTrack(subs, activeKey, false, sig);
      bar.append(tr);
      positionSubtabInk(tr, groupKey, activeKey, false);
    };

    const paintDockHold = function () {
      if (host && host.dataset) host.dataset.shellSubtabDocked = '1';
      if (bar.classList) bar.classList.add('is-dock-hold');
      if (bar.style) {
        const topPx = (el.stage && el.stage.offsetTop > 0 ? el.stage.offsetTop : 0) + 12;
        bar.style.top = topPx + 'px';
      }
      const curFirst = bar.firstElementChild;
      if (curFirst && curFirst.dataset && curFirst.dataset.shellSubtabTrack === '1' && curFirst.dataset.sig === sig && !bar.hidden) {
        positionSubtabInk(curFirst, groupKey, activeKey, true);
        return;
      }
      bar.hidden = false;
      bar.textContent = '';
      const tr = buildSubTabsTrack(subs, activeKey, true, sig);
      bar.append(tr);
      positionSubtabInk(tr, groupKey, activeKey, true);
    };

    const syncDock = function () {
      if (isDocking) return;
      isDocking = true;
      try {
        const slotEl = (host && dockSel && typeof host.querySelector === 'function') ? host.querySelector(dockSel) : null;
        if (slotEl) {
          if (fallbackTimer) { clearTimeout(fallbackTimer); fallbackTimer = null; }
          const first = slotEl.firstElementChild;
          if (first && first.dataset && first.dataset.shellSubtabTrack === '1' && first.dataset.sig === sig) {
            if (host.dataset) host.dataset.shellSubtabDocked = '1';
            clearBar();
            positionSubtabInk(first, groupKey, activeKey, false);
            return;
          }
          for (const old of Array.from(host.querySelectorAll('[data-shell-subtab-track="1"]'))) old.remove();
          const tr = buildSubTabsTrack(subs, activeKey, true, sig);
          slotEl.prepend(tr);
          if (host.dataset) host.dataset.shellSubtabDocked = '1';
          clearBar();
          positionSubtabInk(tr, groupKey, activeKey, false);
          return;
        }
        if (dockSel) {
          const hasFallbackView = !!(host && typeof host.querySelector === 'function' && host.querySelector('.is-error, .dx-empty'));
          if (hasFallbackView) {
            if (fallbackTimer) { clearTimeout(fallbackTimer); fallbackTimer = null; }
            paintFallback();
            return;
          }
          const shieldUp = !!(el.stageShield && !el.stageShield.hidden);
          if (shieldUp) {
            if (host && host.dataset) host.dataset.shellSubtabDocked = '1';
            clearBar();
            return;
          }
          paintDockHold();
          return;
        }
        paintFallback();
      } finally {
        isDocking = false;
      }
    };

    if (dockHost !== host) stopDockObs();
    syncDock();
    if (host && dockSel && typeof MutationObserver === 'function' && !dockObs) {
      dockHost = host;
      dockObs = new MutationObserver(function () {
        if (!state.active || state.active.host !== host || host.hidden) return;
        syncDock();
      });
      dockObs.observe(host, { childList: true, subtree: true });
    }
  }

  function syncNavActive(loadingKey, opts) {
    if (loadingKey && typeof loadingKey === 'object') { opts = loadingKey; loadingKey = null; }
    const immediate = !!(opts && opts.immediate);
    const activeKey = state.active ? state.active.key : null;
    const activeParentKey = resolveParentKey(activeKey);
    const loadingParentKey = resolveParentKey(loadingKey);
    if (!el.railTabs) return;
    let activeMainBtn = null;
    for (const btn of el.railTabs.querySelectorAll('.rail-btn')) {
      const on = btn.dataset.cardKey === activeParentKey;
      const ld = !!(loadingParentKey && btn.dataset.cardKey === loadingParentKey);
      btn.setAttribute('aria-current', String(on));
      btn.classList.toggle('active', on);
      btn.classList.toggle('is-loading', ld);
      if (on) activeMainBtn = btn;
    }
    if (el.railUtilTabs && typeof el.railUtilTabs.querySelectorAll === 'function') {
      for (const btn of el.railUtilTabs.querySelectorAll('.rail-btn')) {
        const on = btn.dataset.cardKey === activeParentKey;
        const ld = !!(loadingParentKey && btn.dataset.cardKey === loadingParentKey);
        btn.setAttribute('aria-current', String(on));
        btn.classList.toggle('active', on);
        btn.classList.toggle('is-loading', ld);
      }
    }
    if (el.railInk) {
      if (activeMainBtn) {
        const nextTop = activeMainBtn.offsetTop;
        if (immediate) {
          if (inkStretchAnim) { inkStretchAnim.cancel(); inkStretchAnim = null; }
          el.railInk.style.transition = 'none';
          el.railInk.style.transform = 'translateY(' + nextTop + 'px)';
          el.railInk.classList.add('on');
          void el.railInk.offsetTop;
          el.railInk.style.transition = '';
          lastInkTop = nextTop;
        } else {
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
        }
      } else {
        el.railInk.classList.remove('on');
      }
    }
    renderSubTabs(loadingKey);
  }

  function buildRailBtn(it, origIdx) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'rail-btn';
    btn.dataset.cardKey = it.key;
    btn.dataset.navOrigIdx = String(origIdx);
    if (Array.isArray(it.subTabs) && it.subTabs.length >= 2) {
      btn.dataset.groupKeys = it.subTabs.map(function (s) { return s.key; }).join(',');
    }
    btn.setAttribute('aria-label', it.label);
    btn.title = it.label;
    btn.innerHTML = railIcon(it.icon) + '<span class="tip">' + escapeHtml(it.label) + '</span>';
    btn.addEventListener('click', function () { selectCard(it.key); });
    return btn;
  }

  function renderNav() {
    lastInkTop = null;
    subToParentMap = new Map();
    const wrap = el.railTabs;
    if (!wrap) return;
    wrap.textContent = '';
    if (el.railUtilTabs) el.railUtilTabs.textContent = '';
    const pool = state.allCards.length ? state.allCards : state.cards;
    const items = navItems(pool);
    if (!items.length) {
      el.railInk = null;
      const tip = document.createElement('div');
      tip.className = 'sp-empty';
      tip.textContent = state.plugins.length ? '无卡片' : '无插件';
      wrap.append(tip);
      if (el.subtabs) {
        if (el.subtabs.classList) el.subtabs.classList.remove('is-dock-hold');
        if (el.subtabs.style) el.subtabs.style.top = '';
        el.subtabs.hidden = true;
        el.subtabs.textContent = '';
      }
      return;
    }
    for (const it of items) {
      subToParentMap.set(it.key, it);
      if (Array.isArray(it.subTabs)) {
        for (const st of it.subTabs) subToParentMap.set(st.key, it);
      }
    }
    const hasUtil = !!el.railUtilTabs;
    const mainItems = hasUtil ? items.filter(function (it) { return it.section !== 'bottom'; }) : items;
    const utilItems = hasUtil ? items.filter(function (it) { return it.section === 'bottom'; }) : [];

    const ink = document.createElement('span');
    ink.className = 'rail-ink';
    ink.setAttribute('aria-hidden', 'true');
    wrap.append(ink);
    el.railInk = ink;
    for (let i = 0; i < mainItems.length; i++) {
      wrap.append(buildRailBtn(mainItems[i], i));
    }
    if (hasUtil) {
      for (let i = 0; i < utilItems.length; i++) {
        el.railUtilTabs.append(buildRailBtn(utilItems[i], i));
      }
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
      const domBtns = [];
      if (el.railTabs && typeof el.railTabs.querySelectorAll === 'function') {
        domBtns.push.apply(domBtns, Array.from(el.railTabs.querySelectorAll('.rail-btn:not(.is-sim-locked)')));
      }
      if (el.railUtilTabs && typeof el.railUtilTabs.querySelectorAll === 'function') {
        domBtns.push.apply(domBtns, Array.from(el.railUtilTabs.querySelectorAll('.rail-btn:not(.is-sim-locked)')));
      }
      const keys = domBtns.length
        ? domBtns.map(function (b) { return (b.dataset && b.dataset.cardKey) || ''; }).filter(Boolean)
        : navItems(state.allCards.length ? state.allCards : state.cards).map(function (x) { return x.key; });
      if (keys.length < 2) return;
      const rawCurKey = state.active ? state.active.key : '';
      const curKey = resolveParentKey(rawCurKey) || rawCurKey;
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

  return { renderNav, syncNavActive, bindNavKeys, resolveParentKey, getSubtabDir };
}

export { NAV, DEFAULT_NAV_ICON, railIcon, navItems, flattenCards };
