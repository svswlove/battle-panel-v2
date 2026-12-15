// 面板 v2 壳 · 同组二级子标签 Keep-Alive 池（同组切换 0ms 瞬切，离组/重登/回放时钟变更自动卸载清理）。

export function playSubtabEnter(host, dir, fxOff) {
  if (!host || !host.classList || (typeof fxOff === 'function' && fxOff())) return false;
  if (host._subtabAnimTimer) {
    clearTimeout(host._subtabAnimTimer);
    host._subtabAnimTimer = null;
  }
  host.classList.remove('is-subtab-enter-r', 'is-subtab-enter-l');
  void host.offsetWidth;
  const cls = dir < 0 ? 'is-subtab-enter-l' : 'is-subtab-enter-r';
  host.classList.add(cls);
  host._subtabAnimTimer = setTimeout(() => {
    host.classList.remove('is-subtab-enter-r', 'is-subtab-enter-l');
    host._subtabAnimTimer = null;
  }, 260);
  return true;
}

export function createKeepAlivePool() {
  const entries = new Map();
  let poolGroup = null;

  function sameGroup(curKey, nextKey, resolveParentKey) {
    if (!curKey || !nextKey || curKey === nextKey || typeof resolveParentKey !== 'function') return false;
    const g1 = resolveParentKey(curKey);
    const g2 = resolveParentKey(nextKey);
    return !!g1 && g1 === g2;
  }

  async function unmountEntry(entry) {
    if (!entry) return;
    try {
      if (entry.card && typeof entry.card.unmount === 'function') await entry.card.unmount();
    } catch (err) {
      console.warn('[shell] keep-alive unmount 失败', entry.key, err);
    }
    if (entry.host && entry.host.parentNode) entry.host.remove();
  }

  async function flushAll() {
    if (!entries.size) {
      poolGroup = null;
      return;
    }
    const list = Array.from(entries.values());
    entries.clear();
    poolGroup = null;
    for (const entry of list) await unmountEntry(entry);
  }

  async function dropKey(key) {
    if (!key || !entries.has(key)) return;
    const entry = entries.get(key);
    entries.delete(key);
    if (!entries.size) poolGroup = null;
    await unmountEntry(entry);
  }

  function park(state, scrollTop, resolveParentKey) {
    if (!state || !state.active || !state.active.host) return false;
    const active = state.active;
    const gKey = typeof resolveParentKey === 'function' ? resolveParentKey(active.key) : active.key;
    if (poolGroup && poolGroup !== gKey) {
      void flushAll();
    }
    poolGroup = gKey;
    active.host.hidden = true;
    active.host.setAttribute('aria-hidden', 'true');
    if (active.host.dataset) active.host.dataset.keepAlive = '1';
    try {
      if (active.card && typeof active.card.onDeactivate === 'function') active.card.onDeactivate();
    } catch (err) {
      console.warn('[shell] onDeactivate 失败', active.key, err);
    }
    entries.set(active.key, {
      key: active.key,
      card: active.card,
      host: active.host,
      scrollTop: Number(scrollTop) || 0,
      hiddenAt: Date.now(),
    });
    state.active = null;
    return true;
  }

  function restore(meta, state, el, hooks) {
    if (!meta || !meta.key || !state || !hooks || typeof hooks.resolveParentKey !== 'function') return false;
    const gKey = hooks.resolveParentKey(meta.key);
    if (!poolGroup || poolGroup !== gKey || !entries.has(meta.key)) return false;
    const hit = entries.get(meta.key);
    entries.delete(meta.key);

    const prevKey = state.active ? state.active.key : '';
    const dir = (typeof hooks.getSubtabDir === 'function') ? hooks.getSubtabDir(prevKey, meta.key) : 1;
    if (state.active && state.active.key !== meta.key) {
      if (typeof hooks.stopRefreshTimer === 'function') hooks.stopRefreshTimer();
      park(state, el && el.stage ? el.stage.scrollTop : 0, hooks.resolveParentKey);
    }

    hit.host.hidden = false;
    hit.host.removeAttribute('aria-hidden');
    if (hit.host.dataset) delete hit.host.dataset.keepAlive;
    state.active = { key: meta.key, card: hit.card, host: hit.host };

    if (el && el.empty) el.empty.hidden = true;
    if (el && el.stage) el.stage.scrollTop = hit.scrollTop || 0;
    if (el && el.title) el.title.textContent = meta.title;
    if (typeof document !== 'undefined') document.title = (meta.title ? meta.title + ' · ' : '') + '作战面板 v2';
    if (el && el.sub) {
      const cardTitle = String(meta.title || '').trim();
      const pname = String(meta.pluginName || '').trim();
      el.sub.textContent = (pname && pname !== cardTitle) ? (pname + ' · ' + String(meta.pluginId || '')) : String(meta.pluginId || '');
    }
    if (!state.singleCard && typeof hooks.persistActiveCard === 'function' && typeof history !== 'undefined' && typeof location !== 'undefined') {
      hooks.persistActiveCard(meta.key, {
        historyObj: history,
        locationObj: location,
        storageObj: typeof sessionStorage !== 'undefined' ? sessionStorage : null,
      });
    }
    if (typeof hooks.syncNavActive === 'function') hooks.syncNavActive(null, { immediate: true });
    playSubtabEnter(hit.host, dir, hooks.fxOff);

    try {
      if (hit.card && typeof hit.card.onActivate === 'function') hit.card.onActivate();
    } catch (err) {
      console.warn('[shell] onActivate 失败', meta.key, err);
    }
    if (typeof requestAnimationFrame === 'function' && typeof window !== 'undefined' && typeof Event === 'function') {
      requestAnimationFrame(() => {
        try { window.dispatchEvent(new Event('resize')); } catch (err) { /* 忽略 */ }
      });
    }
    if (typeof hooks.startRefreshTimer === 'function') hooks.startRefreshTimer(hit.card);

    const hiddenMs = Date.now() - (hit.hiddenAt || 0);
    const replayOn = typeof hooks.isReplay === 'function' ? hooks.isReplay() : false;
    const offHours = typeof hooks.isOffHours === 'function' ? hooks.isOffHours() : false;
    if (hit.card && typeof hit.card.refresh === 'function' && hiddenMs >= 15000 && !replayOn && (hit.card.refreshOffHours || !offHours)) {
      if (typeof hooks.runSilent === 'function') {
        Promise.resolve(hooks.runSilent(() => hit.card.refresh())).catch(() => {});
      }
    }
    if (state.note && typeof state.note.refresh === 'function') {
      try { state.note.refresh(); } catch (err) { /* 忽略 */ }
    }
    return true;
  }

  return {
    sameGroup,
    park,
    restore,
    dropKey,
    flushAll,
    has: (key) => entries.has(key),
    size: () => entries.size,
  };
}
