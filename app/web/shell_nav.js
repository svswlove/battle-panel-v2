// 面板 v2 壳 · 侧栏导航与卡片目录索引。
import { esc as escapeHtml } from './shared/format.js';

const NAV = [
  { key: 'intraday::intraday.main', label: '盘中', subTabs: [{ key: 'intraday::intraday.main', label: '盘中' }, { key: 'event::event.main', label: '事件' }], icon: '<path d="M3 12h3.5l2.5-7 4 14 2.5-7H21"/>' },
  { key: 'thermometer::thermometer.main', label: '温度计', icon: '<path d="M9.2 3.6a2.8 2.8 0 0 1 5.6 0v8.5a3.9 3.9 0 1 1-5.6 0z"/><path d="M12 8.6v6.6"/><path d="M15.2 6.4h3M15.2 9.2h2.2M15.2 12h3"/>' },
  { key: 'sector::sector.board', label: '板块', subTabs: [{ key: 'sector::sector.board', label: '板块' }, { key: 'concept::concept.main', label: '概念' }], icon: '<rect x="3" y="3" width="7.5" height="7.5" rx="1.2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.2"/>' },
  { key: 'daxiao::daxiao.main', label: '估值', subTabs: [{ key: 'daxiao::daxiao.main', label: '大霄观测台' }, { key: 'valuation::valuation.main', label: '个股估值' }], icon: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.6"/><path d="M12 3.5v3.2M12 17.3v3.2M3.5 12h3.2M17.3 12h3.2"/>' },
  { key: 'watchlist::watchlist.main', label: '自选', icon: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>' },
  { key: 'selection::selection.main', label: '选股', subTabs: [{ key: 'selection::selection.main', label: '选股' }, { key: 'perfect_chart::perfect_chart.main', label: '完美图' }], icon: '<path d="M4 5h16"/><path d="M6 10h12"/><path d="M8 15h8"/><path d="M10 20h4"/>' },
  { key: 'review::review.main', label: '复盘', icon: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M8 3v15"/>' },
  { key: 'dashboard::dashboard.main', label: '模拟道场', fallbackLabel: '仪表盘', subTabs: [{ key: 'dashboard::dashboard.main', label: '仪表盘' }, { key: 'sim::sim.main', label: '模拟道场' }], icon: '<path d="M4 19a8 8 0 0 1 16 0"/><path d="M12 19l4.5-5"/>' },
  { key: 'alert::alert.main', label: '预警', section: 'bottom', icon: '<path d="M12 3.5a5.5 5.5 0 0 0-5.5 5.5c0 4-1.5 5.5-1.5 5.5h14s-1.5-1.5-1.5-5.5A5.5 5.5 0 0 0 12 3.5z"/><path d="M9.6 18.4a2.6 2.6 0 0 0 4.8 0"/>' },
  { key: 'ops::ops.main', label: '后台', section: 'bottom', icon: '<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/><circle cx="7" cy="7" r="1"/><circle cx="7" cy="17" r="1"/>' },
];
const SUBTAB_DOCKS = { intraday: '.it-top', event: '.ev-hero-l', sector: '.sec-top-l', concept: '.cp-hero-l', daxiao: '.dx-banner-title-row',
  valuation: '.val-bar-left', selection: '.sel-top', perfect_chart: '.pc-head', dashboard: '.sim-dash-strip .sim-dash-grp', sim: '.sim-topbar-l' };
const DEFAULT_NAV_ICON = '<circle cx="12" cy="12" r="7"/>';
function railIcon(paths) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${paths || DEFAULT_NAV_ICON}</svg>`;
}
const mk = (tag, cls, attrs) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (attrs) for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
};
function navItems(pool) {
  const byKey = new Map(), firstMain = new Map(), seenPlugins = [], seenPid = new Set();
  for (const c of pool) {
    byKey.set(c.key, c);
    const prev = firstMain.get(c.pluginId);
    if (!prev || (c.slot === 'main' && prev.slot !== 'main')) firstMain.set(c.pluginId, c);
    if (c.plugin && !seenPid.has(c.pluginId)) { seenPid.add(c.pluginId); seenPlugins.push(c.plugin); }
  }
  const manifestNav = new Map();
  for (const p of seenPlugins) {
    if (!p?.nav?.label) continue;
    const key = (p.nav.key && byKey.has(p.nav.key)) ? p.nav.key : (firstMain.get(p.id)?.key || '');
    if (key && byKey.has(key)) manifestNav.set(key, {
      key, label: String(p.nav.label), icon: p.nav.icon || DEFAULT_NAV_ICON,
      section: p.nav.section === 'bottom' ? 'bottom' : 'main',
      order: typeof p.nav.order === 'number' ? p.nav.order : 100, _src: 0, _idx: manifestNav.size,
    });
  }
  const merged = [], absorbed = new Set();
  NAV.forEach((nav, i) => {
    const subs = Array.isArray(nav.subTabs) ? nav.subTabs.filter((st) => byKey.has(st.key)) : [];
    const hasMain = byKey.has(nav.key);
    if (!hasMain && !subs.length) return;
    const key = hasMain ? nav.key : subs[0].key;
    if ((hasMain || subs.length === 1) && manifestNav.has(key)) return;
    for (const st of subs) if (st.key !== key) absorbed.add(st.key);
    const label = hasMain ? ((subs.length >= 2 || !nav.fallbackLabel) ? nav.label : nav.fallbackLabel) : subs[0].label;
    const subTabs = (hasMain ? subs.length : subs.length >= 2) ? subs.map((s) => ({ key: s.key, label: s.label })) : undefined;
    merged.push({ key, label, icon: nav.icon, section: nav.section || 'main', subTabs, order: (i + 1) * 10, _src: 1, _idx: i });
  });
  for (const item of manifestNav.values()) if (!absorbed.has(item.key)) merged.push(item);
  const rk = (s) => (s === 'bottom' ? 1 : 0);
  merged.sort((a, b) => (rk(a.section) - rk(b.section)) || (a.order - b.order) || (a._src - b._src) || (a._idx - b._idx));
  return merged.map(({ key, label, icon, section, subTabs }) => (subTabs ? { key, label, icon, section, subTabs } : { key, label, icon, section }));
}
function flattenCards(plugins) {
  const cards = [];
  for (const plugin of plugins) {
    if (plugin.enabled === false) continue;
    for (const card of plugin.frontend?.cards || []) {
      cards.push({ key: `${plugin.id}::${card.id}`, id: card.id, title: card.title || card.id, slot: card.slot || 'main', order: typeof card.order === 'number' ? card.order : 100, plugin, pluginId: plugin.id, pluginName: plugin.name || plugin.id });
    }
  }
  return cards.sort((a, b) => (a.order - b.order) || a.key.localeCompare(b.key));
}
export const CARD_SS_KEY = 'v2.shell.activeCard';
export function readHashCard(hashStr) {
  if (typeof hashStr !== 'string' || !hashStr) return '';
  const m = (hashStr[0] === '#' ? hashStr.slice(1) : hashStr).match(/(?:^|&)card=([^&]+)/);
  if (!m) return '';
  try { return decodeURIComponent(m[1]).trim(); } catch { return ''; }
}
export function readPersistedCard(loc, ss) {
  const fromHash = readHashCard(loc?.hash);
  if (fromHash) return fromHash;
  try { return ss?.getItem ? String(ss.getItem(CARD_SS_KEY) || '').trim() : ''; } catch { return ''; }
}
export function persistActiveCard(key, { historyObj, locationObj, storageObj } = {}) {
  const k = String(key || '').trim();
  if (!k) return;
  try { storageObj?.setItem?.(CARD_SS_KEY, k); } catch { /* ignore */ }
  try { if (historyObj?.replaceState) { const loc = locationObj || {}; historyObj.replaceState(null, '', `${loc.pathname || '/'}${loc.search || ''}#card=${encodeURIComponent(k)}`); } } catch { /* ignore */ }
}
export function resolveInitialCardKey({ wantCard, cards, allCards, persistedKey } = {}) {
  const list = Array.isArray(cards) ? cards : [], all = Array.isArray(allCards) ? allCards : [];
  if (String(wantCard || '').trim()) return list[0]?.key || '';
  const pk = String(persistedKey || '').trim(), hit = pk && all.find((c) => c && (c.key === pk || c.id === pk));
  return hit ? hit.key : (navItems(all.length ? all : list)[0]?.key || list[0]?.key || '');
}
export function createNavController({ el, state, selectCard, toast }) {
  let lastInkTop = null, inkStretchAnim = null, subToParentMap = new Map();
  let dockObs = null, dockHost = null, isDocking = false, fallbackTimer = null, lastSubtabAnim = null;
  const notify = typeof toast === 'function' ? toast : () => {};
  const isLockedCard = (k) => !!(typeof window !== 'undefined' && window.__v2SimShell?.isCardLocked?.(k));
  const resolveParentKey = (k) => (k ? (subToParentMap.get(k)?.key || k) : null);
  const isMotionReduced = () => {
    if (state.fx === 'off') return true;
    try { return !!(typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches); } catch { return false; }
  };
  const stopDockObs = () => {
    if (fallbackTimer) { clearTimeout(fallbackTimer); fallbackTimer = null; }
    if (dockObs) { dockObs.disconnect(); dockObs = null; }
    dockHost = null;
  };
  function getSubtabDir(fromKey, toKey) {
    if (!fromKey || !toKey || fromKey === toKey) return 1;
    const subs = subToParentMap.get(toKey)?.subTabs || subToParentMap.get(fromKey)?.subTabs || [];
    const i1 = subs.findIndex((s) => s.key === fromKey), i2 = subs.findIndex((s) => s.key === toKey);
    return (i1 >= 0 && i2 >= 0 && i2 < i1) ? -1 : 1;
  }
  (function initRailTip() {
    if (typeof document === 'undefined' || !document.body) return;
    const rail = document.getElementById('rail');
    if (!rail || document.getElementById('rail-tip')) return;
    const tip = mk('div', 'rail-tip', { id: 'rail-tip', 'data-un': '1', 'aria-hidden': 'true' });
    tip.hidden = true; document.body.append(tip); document.body.classList.add('has-rail-tip');
    const hide = () => { tip.hidden = true; };
    const onEnter = (ev) => {
      const btn = ev.target?.closest?.('.rail-btn'), label = btn && (btn.getAttribute('aria-label') || btn.title || '');
      if (!label) { hide(); return; }
      const r = btn.getBoundingClientRect();
      tip.textContent = label; tip.style.left = `${Math.round(r.right + 10)}px`;
      tip.style.top = `${Math.round(r.top + r.height * 0.5)}px`; tip.hidden = false;
    };
    rail.addEventListener('pointerover', onEnter); rail.addEventListener('focusin', onEnter);
    rail.addEventListener('pointerleave', hide); rail.addEventListener('focusout', hide); rail.addEventListener('click', hide);
  })();
  function positionSubtabInk(track, groupKey, activeKey, isHold) {
    const ink = track?.querySelector?.('.shell-subtab-ink'), actBtn = track?.querySelector?.('.shell-subtab.is-active');
    if (!ink || !actBtn) { ink?.classList.remove('on'); return; }
    const toL = actBtn.offsetLeft, toW = actBtn.offsetWidth;
    if (toW <= 0) { if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => positionSubtabInk(track, groupKey, activeKey, isHold)); return; }
    ink.style.width = `${toW}px`; ink.style.transform = `translateX(${toL}px)`; ink.classList.add('on');
    const a = lastSubtabAnim;
    if (!a || a.groupKey !== groupKey || a.fromKey === activeKey || (Date.now() - a.at) >= 900) return;
    const dur = state.fx === 'light' ? 120 : 220;
    const canAnim = !isMotionReduced() && typeof ink.animate === 'function' && a.fromWidth > 0 && Math.abs(toL - a.fromLeft) >= 4;
    let kf = null, animDur = dur;
    if (a.startedAt > 0) {
      if (!isHold) lastSubtabAnim = null;
      const elapsed = Date.now() - a.startedAt; animDur = dur - elapsed;
      if (animDur > 24 && canAnim) {
        const u = 1 - Math.pow(1 - Math.max(0, Math.min(1, elapsed / dur)), 3);
        kf = [{ transform: `translateX(${a.fromLeft + (toL - a.fromLeft) * u}px)`, width: `${a.fromWidth + (toW - a.fromWidth) * u}px` }, { transform: `translateX(${toL}px)`, width: `${toW}px` }];
      }
    } else {
      if (isHold) a.startedAt = Date.now(); else lastSubtabAnim = null;
      if (canAnim) kf = [
        { transform: `translateX(${a.fromLeft}px) scaleY(1)`, width: `${a.fromWidth}px` },
        { transform: `translateX(${(a.fromLeft + toL) * 0.5}px) scaleY(0.94)`, width: `${Math.max(a.fromWidth, toW) + 6}px`, offset: 0.45 },
        { transform: `translateX(${toL}px) scaleY(1)`, width: `${toW}px` },
      ];
    }
    if (kf) try { ink.animate(kf, { duration: animDur, easing: 'cubic-bezier(.22,1,.36,1)' }); } catch { /* ignore */ }
  }
  function buildSubTabsTrack(subs, activeKey, docked, sig) {
    const track = mk('div', `shell-subtabs-track has-ink${docked ? ' is-docked' : ''}`, { role: 'tablist', 'data-shell-subtab-track': '1', 'data-un': '1' });
    track.dataset.sig = sig;
    track.append(mk('span', 'shell-subtab-ink', { 'aria-hidden': 'true' }));
    for (const st of subs) {
      const isAct = st.key === activeKey, isLocked = isLockedCard(st.key);
      const btn = mk('button', 'shell-subtab', { type: 'button', role: 'tab', 'aria-selected': String(isAct) });
      btn.dataset.subtabKey = st.key; btn.classList.toggle('is-active', isAct); btn.classList.toggle('is-sim-locked', isLocked);
      if (isLocked) { btn.title = `🔒 「${st.label}」时光机防剧透已锁定`; btn.innerHTML = `${escapeHtml(st.label)}<span class="shell-subtab-lock" aria-hidden="true">🔒</span>`; }
      else btn.textContent = st.label;
      btn.addEventListener('click', () => {
        if (isLockedCard(st.key)) { notify(`🔒 「${st.label}」时光机防剧透已锁定`); return; }
        if (state.active?.key === st.key) return;
        const curAct = track.querySelector('.shell-subtab.is-active');
        if (curAct && curAct.offsetWidth > 0) lastSubtabAnim = { groupKey: resolveParentKey(st.key), fromKey: state.active?.key || '', fromLeft: curAct.offsetLeft, fromWidth: curAct.offsetWidth, at: Date.now(), startedAt: 0 };
        selectCard(st.key);
      });
      track.append(btn);
    }
    return track;
  }
  function renderSubTabs(loadingKey) {
    const bar = el.subtabs;
    if (!bar) return;
    const host = state.active?.host || null;
    const clearBar = () => { bar.classList?.remove('is-dock-hold'); if (bar.style) bar.style.top = ''; bar.hidden = true; bar.textContent = ''; };
    const curKey = state.active?.key || loadingKey || null;
    const subs = (!state.singleCard && curKey && Array.isArray(subToParentMap.get(curKey)?.subTabs)) ? subToParentMap.get(curKey).subTabs : [];
    if (subs.length < 2) {
      stopDockObs();
      if (host) {
        if (!state.singleCard) for (const old of Array.from(host.querySelectorAll('[data-shell-subtab-track="1"]'))) old.remove();
        if (host.dataset) delete host.dataset.shellSubtabDocked;
      }
      clearBar(); return;
    }
    const activeKey = state.active?.key || null, groupKey = resolveParentKey(activeKey);
    const sig = `${activeKey || ''}|${subs.map((st) => `${st.key}:${isLockedCard(st.key) ? '1' : '0'}`).join(',')}`;
    const dockSel = activeKey ? (SUBTAB_DOCKS[String(activeKey).split('::')[0]] || '') : '';
    const paintBar = (isHold) => {
      if (host?.dataset) { if (isHold) host.dataset.shellSubtabDocked = '1'; else delete host.dataset.shellSubtabDocked; }
      bar.classList?.toggle('is-dock-hold', isHold);
      if (bar.style) bar.style.top = isHold ? `${(el.stage?.offsetTop > 0 ? el.stage.offsetTop : 0) + 12}px` : '';
      const first = bar.firstElementChild;
      if (first?.dataset?.shellSubtabTrack === '1' && first.dataset.sig === sig && !bar.hidden) { positionSubtabInk(first, groupKey, activeKey, isHold); return; }
      bar.hidden = false; bar.textContent = '';
      const tr = buildSubTabsTrack(subs, activeKey, isHold, sig);
      bar.append(tr); positionSubtabInk(tr, groupKey, activeKey, isHold);
    };
    const syncDock = () => {
      if (isDocking) return;
      isDocking = true;
      try {
        const slotEl = (host && dockSel) ? host.querySelector?.(dockSel) : null;
        if (slotEl) {
          if (fallbackTimer) { clearTimeout(fallbackTimer); fallbackTimer = null; }
          const first = slotEl.firstElementChild;
          if (first?.dataset?.shellSubtabTrack === '1' && first.dataset.sig === sig) {
            if (host.dataset) host.dataset.shellSubtabDocked = '1';
            clearBar(); positionSubtabInk(first, groupKey, activeKey, false); return;
          }
          for (const old of Array.from(host.querySelectorAll('[data-shell-subtab-track="1"]'))) old.remove();
          const tr = buildSubTabsTrack(subs, activeKey, true, sig);
          slotEl.prepend(tr);
          if (host.dataset) host.dataset.shellSubtabDocked = '1';
          clearBar(); positionSubtabInk(tr, groupKey, activeKey, false); return;
        }
        if (dockSel) {
          if (host?.querySelector?.('.is-error, .dx-empty')) { if (fallbackTimer) { clearTimeout(fallbackTimer); fallbackTimer = null; } paintBar(false); return; }
          if (el.stageShield && !el.stageShield.hidden) { if (host?.dataset) host.dataset.shellSubtabDocked = '1'; clearBar(); return; }
          paintBar(true); return;
        }
        paintBar(false);
      } finally { isDocking = false; }
    };
    if (dockHost !== host) stopDockObs();
    syncDock();
    if (host && dockSel && typeof MutationObserver === 'function' && !dockObs) {
      dockHost = host;
      dockObs = new MutationObserver(() => { if (state.active?.host === host && !host.hidden) syncDock(); });
      dockObs.observe(host, { childList: true, subtree: true });
    }
  }
  function syncNavActive(loadingKey, opts) {
    if (loadingKey && typeof loadingKey === 'object') { opts = loadingKey; loadingKey = null; }
    if (!el.railTabs) return;
    const activeP = resolveParentKey(state.active?.key || null), loadingP = resolveParentKey(loadingKey);
    const syncBtns = (box) => {
      let activeBtn = null;
      for (const btn of box?.querySelectorAll?.('.rail-btn') || []) {
        const on = btn.dataset.cardKey === activeP;
        btn.setAttribute('aria-current', String(on)); btn.classList.toggle('active', on);
        btn.classList.toggle('is-loading', !!(loadingP && btn.dataset.cardKey === loadingP));
        if (on) activeBtn = btn;
      }
      return activeBtn;
    };
    const activeMainBtn = syncBtns(el.railTabs);
    syncBtns(el.railUtilTabs);
    if (el.railInk) {
      if (activeMainBtn) {
        const nextTop = activeMainBtn.offsetTop;
        if (opts?.immediate) {
          inkStretchAnim?.cancel(); inkStretchAnim = null;
          el.railInk.style.transition = 'none'; el.railInk.style.transform = `translateY(${nextTop}px)`;
          el.railInk.classList.add('on'); void el.railInk.offsetTop; el.railInk.style.transition = '';
        } else {
          el.railInk.style.transform = `translateY(${nextTop}px)`; el.railInk.classList.add('on');
          if (lastInkTop !== null && Math.abs(nextTop - lastInkTop) >= 44 && !isMotionReduced() && typeof el.railInk.animate === 'function') {
            inkStretchAnim?.cancel();
            inkStretchAnim = el.railInk.animate([
              { transform: `translateY(${lastInkTop}px) scaleX(1) scaleY(1)` },
              { transform: `translateY(${(lastInkTop + nextTop) * 0.5}px) scaleX(0.92) scaleY(1.14)`, offset: 0.45 },
              { transform: `translateY(${nextTop}px) scaleX(1) scaleY(1)` },
            ], { duration: 180, easing: 'cubic-bezier(.22,1,.36,1)' });
          }
        }
        lastInkTop = nextTop;
      } else el.railInk.classList.remove('on');
    }
    renderSubTabs(loadingKey);
  }
  function buildRailBtn(it, origIdx) {
    const btn = mk('button', 'rail-btn', { type: 'button', 'aria-label': it.label, title: it.label });
    btn.dataset.cardKey = it.key; btn.dataset.navOrigIdx = String(origIdx);
    if (Array.isArray(it.subTabs) && it.subTabs.length >= 2) btn.dataset.groupKeys = it.subTabs.map((s) => s.key).join(',');
    btn.innerHTML = `${railIcon(it.icon)}<span class="tip">${escapeHtml(it.label)}</span>`;
    btn.addEventListener('click', () => selectCard(it.key));
    return btn;
  }
  function renderNav() {
    lastInkTop = null; subToParentMap = new Map();
    const wrap = el.railTabs;
    if (!wrap) return;
    wrap.textContent = '';
    if (el.railUtilTabs) el.railUtilTabs.textContent = '';
    const items = navItems(state.allCards.length ? state.allCards : state.cards);
    if (!items.length) {
      el.railInk = null;
      const tip = mk('div', 'sp-empty'); tip.textContent = state.plugins.length ? '无卡片' : '无插件'; wrap.append(tip);
      if (el.subtabs) { el.subtabs.classList?.remove('is-dock-hold'); if (el.subtabs.style) el.subtabs.style.top = ''; el.subtabs.hidden = true; el.subtabs.textContent = ''; }
      return;
    }
    for (const it of items) { subToParentMap.set(it.key, it); for (const st of it.subTabs || []) subToParentMap.set(st.key, it); }
    const hasUtil = !!el.railUtilTabs, ink = mk('span', 'rail-ink', { 'aria-hidden': 'true' });
    wrap.append(ink); el.railInk = ink;
    (hasUtil ? items.filter((it) => it.section !== 'bottom') : items).forEach((it, i) => wrap.append(buildRailBtn(it, i)));
    if (hasUtil) items.filter((it) => it.section === 'bottom').forEach((it, i) => el.railUtilTabs.append(buildRailBtn(it, i)));
    syncNavActive();
  }
  function bindNavKeys() {
    document.addEventListener('keydown', (event) => {
      if (event.defaultPrevented || (event.key !== 'ArrowUp' && event.key !== 'ArrowDown')) return;
      if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      if (event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
      if (window.__v2Overlay?.top?.() || (document.getElementById('ctx-menu') && !document.getElementById('ctx-menu').hidden)) return;
      if (el.sPanel && !el.sPanel.hidden) return;
      const q = (box) => Array.from(box?.querySelectorAll?.('.rail-btn:not(.is-sim-locked)') || []);
      const domBtns = [...q(el.railTabs), ...q(el.railUtilTabs)];
      const keys = domBtns.length ? domBtns.map((b) => b.dataset?.cardKey || '').filter(Boolean) : navItems(state.allCards.length ? state.allCards : state.cards).map((x) => x.key);
      if (keys.length < 2) return;
      const rawCur = state.active?.key || '', curKey = resolveParentKey(rawCur) || rawCur;
      const nextKey = keys[(Math.max(0, keys.indexOf(curKey)) + (event.key === 'ArrowDown' ? 1 : -1) + keys.length) % keys.length];
      if (!nextKey || nextKey === curKey) return;
      event.preventDefault(); selectCard(nextKey);
    });
    window.addEventListener('hashchange', () => {
      if (state.singleCard) return;
      const key = readHashCard(location.hash);
      const target = key && (state.allCards.length ? state.allCards : state.cards).find((c) => c.key === key || c.id === key);
      if (target && state.active?.key !== target.key) selectCard(target.key);
    });
  }
  return { renderNav, syncNavActive, bindNavKeys, resolveParentKey, getSubtabDir };
}
export { NAV, DEFAULT_NAV_ICON, railIcon, navItems, flattenCards };
