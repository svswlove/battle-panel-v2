// 面板 v2 壳 · 全局提示设置桥（#global-alert-fold）与实时快讯顶部居中悬浮横幅控制器
import * as V from './shell_news_banner_view.js';

const BANNER_ID = 'news-live-banner', MODAL_ID = 'news-banner-modal';
const POLL_LIVE_MS = 30000, POLL_IDLE_MS = 90000, INIT_DELAY_MS = 1500, S_HIDE_MS = 12000, A_HIDE_MS = 8000;
const RESUME_MIN_MS = 2500, MUTE_DURATION_MS = 1800000, CHIME_COOLDOWN_MS = 5000, STAGED_EXPIRE_MS = 300000;
const noop = () => {}, fnOr = (v, d) => (typeof v === 'function' ? v : d), posNum = (v, d) => (Number(v) > 0 ? Number(v) : d);
let sharedAudioCtx = null;

function getAudioCtx(factory) {
  if (typeof factory === 'function') return factory();
  if (sharedAudioCtx) return sharedAudioCtx;
  const Ctor = (typeof AudioContext !== 'undefined' && AudioContext) || (typeof webkitAudioContext !== 'undefined' && webkitAudioContext) || null;
  return Ctor ? (sharedAudioCtx = new Ctor()) : null;
}
export function playNewsChime(grade, mine, opts) {
  try {
    const ctx = getAudioCtx(opts?.audioCtxFactory);
    if (!ctx || typeof ctx.createOscillator !== 'function' || typeof ctx.createGain !== 'function') return false;
    if (ctx.state === 'suspended' && typeof ctx.resume === 'function') { try { ctx.resume(); } catch { /* 忽略 */ } }
    const now = Number(ctx.currentTime) || 0;
    const notes = (String(grade || '').toUpperCase() === 'S' || Boolean(mine))
      ? [{ f: 880, t0: 0, dur: 0.13, peak: 0.13 }, { f: 1174.66, t0: 0.11, dur: 0.15, peak: 0.13 }]
      : [{ f: 783.99, t0: 0, dur: 0.16, peak: 0.09 }];
    for (const n of notes) {
      const osc = ctx.createOscillator(), gain = ctx.createGain(), t = now + n.t0;
      osc.type = 'sine'; osc.frequency.setValueAtTime(n.f, t);
      gain.gain.setValueAtTime(0.0001, t);
      gain.gain.linearRampToValueAtTime(n.peak, t + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + n.dur);
      osc.connect(gain); gain.connect(ctx.destination);
      osc.start(t); osc.stop(t + n.dur + 0.01);
    }
    return true;
  } catch { return false; }
}

export function initShellNewsBanner(opts) {
  const cfg = opts && typeof opts === 'object' ? opts : {}, state = cfg.state || null;
  const selectCard = fnOr(cfg.selectCard, noop), openSettings = fnOr(cfg.openSettings, noop), notify = fnOr(cfg.toast, noop);
  const isReplay = fnOr(cfg.isReplay, () => false), isOffHours = fnOr(cfg.isOffHours, () => false), fetchImpl = fnOr(cfg.fetchImpl, fetch);
  const pollLiveMs = posNum(cfg.pollLiveMs, POLL_LIVE_MS), pollIdleMs = posNum(cfg.pollIdleMs, POLL_IDLE_MS);
  const initDelayMs = Number(cfg.initDelayMs) >= 0 ? Number(cfg.initDelayMs) : INIT_DELAY_MS;
  const sHideMs = posNum(cfg.sHideMs, S_HIDE_MS), aHideMs = posNum(cfg.aHideMs, A_HIDE_MS), muteDurationMs = posNum(cfg.muteDurationMs, MUTE_DURATION_MS);

  let globalPrefs = V.readStoredGlobalPrefs(), newsPrefs = V.readStoredNewsPrefs();
  const seenMap = V.readStoredSeen();
  let mutedUntil = V.readStoredMute(), cursor = '', baselineReady = false, disabledBy404 = false, destroyed = false;
  let wasReplay = Boolean(isReplay()), pollTimer = null, inFlight = false;
  let hideTimer = null, hideDeadline = 0, hideRemainingMs = 0, stagedWhileHiddenAt = 0, lastChimeAt = 0;
  let activeRow = null, queue = [], queueOpen = false, modalOpen = false, modalRow = null, modalSeq = 0;

  const mergedPrefs = () => ({ ...globalPrefs, ...newsPrefs });
  const getNotifCtor = () => (cfg.notificationCtor !== undefined ? cfg.notificationCtor : (typeof Notification !== 'undefined' ? Notification : null));
  const getDesktopPerm = () => { const N = getNotifCtor(); return N ? String(N.permission || 'default') : 'unsupported'; };
  const isForeground = () => (typeof document === 'undefined' ? true : document.visibilityState === 'visible');
  const dispatchDoc = (name, detail) => {
    if (typeof CustomEvent === 'function' && typeof document !== 'undefined' && typeof document.dispatchEvent === 'function') {
      try { document.dispatchEvent(new CustomEvent(name, { detail })); } catch { /* 忽略 */ }
    }
  };
  function isMutedNow() {
    if (mutedUntil <= 0) return false;
    if (Date.now() >= mutedUntil) { mutedUntil = 0; V.writeStoredMute(0); emitState(); return false; }
    return true;
  }
  const emitState = () => dispatchDoc('panel:news-banner-state', {
    scope: newsPrefs.scope, muted: isMutedNow(), mutedUntil, global: { ...globalPrefs, desktopPermission: getDesktopPerm() },
  });
  function isViewingLiveNews() {
    if (!isForeground() || !state?.active) return false;
    const key = String(state.active.key || '');
    if (key === 'news::news.main') return true;
    return key === 'event::event.main' && (typeof document.querySelector === 'function' ? Boolean(document.querySelector('[data-pane="news"]:not([hidden])')) : true);
  }
  function ensureNode(id, cls, role) {
    let node = document.getElementById(id);
    if (!node) {
      node = document.createElement('div');
      node.id = id; node.className = cls; node.setAttribute('data-un', '1');
      if (role) { node.setAttribute('role', role); node.setAttribute('aria-live', 'polite'); }
      node.hidden = true; document.body.appendChild(node);
    }
    return node;
  }

  const bannerEl = ensureNode(BANNER_ID, 'nb-wrap', 'status'), modalEl = ensureNode(MODAL_ID, 'nb-modal-root', '');
  const clearHideTimer = () => { if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; } };
  const stopPoll = () => { if (pollTimer != null) { clearTimeout(pollTimer); pollTimer = null; } };
  const armAutoHide = (ms, resetBar) => {
    const dur = Math.max(RESUME_MIN_MS, Number(ms) || aHideMs);
    hideRemainingMs = dur; hideDeadline = Date.now() + dur; bannerEl.classList.remove('is-paused');
    if (resetBar) { const bar = bannerEl.querySelector?.('.nb-prog-bar'); if (bar?.style) bar.style.animationDuration = `${dur}ms`; }
    hideTimer = setTimeout(hideBanner, dur);
  };
  const startAutoHide = (ms) => { clearHideTimer(); armAutoHide(ms, true); };
  function pauseAutoHide() {
    if (bannerEl.hidden) return;
    if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; hideRemainingMs = Math.max(RESUME_MIN_MS, hideDeadline - Date.now()); }
    bannerEl.classList.add('is-paused');
  }
  const resumeAutoHide = () => { if (!bannerEl.hidden && !queueOpen && !modalOpen && stagedWhileHiddenAt <= 0 && hideTimer == null) armAutoHide(hideRemainingMs || aHideMs, false); };
  const renderBanner = () => { if (!activeRow) { bannerEl.hidden = true; bannerEl.innerHTML = ''; } else { bannerEl.innerHTML = V.bannerInnerHtml(activeRow, queue, { queueOpen }); bannerEl.hidden = false; } };
  function hideBanner() { clearHideTimer(); stagedWhileHiddenAt = 0; queueOpen = false; activeRow = null; queue = []; bannerEl.classList.remove('is-paused'); bannerEl.hidden = true; bannerEl.innerHTML = ''; }
  function closeModal() { modalSeq += 1; modalOpen = false; modalRow = null; modalEl.hidden = true; modalEl.innerHTML = ''; resumeAutoHide(); }
  const triggerAiAsk = (row) => row && dispatchDoc('panel:ai-ask', {
    scope: 'news', promptId: 'news_impact', uid: String(row.uid || ''), name: String(row.title_show || '快讯'),
    fallbackTitle: String(row.title_show || ''), fallbackText: String(row.content || row.snippet || row.title_show || ''),
  });
  const setModal = (members, loading, err) => { modalEl.innerHTML = V.detailModalHtml(modalRow, members, loading, err); };

  async function openDetailModal(row) {
    if (!row || destroyed) return;
    const seq = ++modalSeq, isPreview = String(row.uid || '') === '__preview__';
    modalOpen = true; modalRow = { ...row }; pauseAutoHide();
    setModal([], !isPreview, ''); modalEl.hidden = false;
    if (isPreview) return;
    try {
      const res = await fetchImpl(`/api/p/news/item?uid=${encodeURIComponent(String(row.uid || ''))}`, { cache: 'no-store' });
      if (seq !== modalSeq || destroyed || !modalOpen) return;
      if (!res?.ok) { setModal([], false, `读取完整正文失败（HTTP ${res ? res.status : '?'}）`); return; }
      const data = await res.json();
      if (seq !== modalSeq || destroyed || !modalOpen) return;
      if (data?.item) modalRow = { ...modalRow, ...data.item };
      setModal(data?.members || [], false, '');
    } catch (err) {
      if (seq === modalSeq && !destroyed && modalOpen) setModal([], false, `读取失败：${err?.message || String(err)}`);
    }
  }
  function fireDesktopNotify(rows) {
    const Notif = getNotifCtor(), payload = globalPrefs.desktopNotify && Notif?.permission === 'granted' ? V.desktopNotificationPayload(rows) : null;
    if (!payload) return false;
    try {
      const n = new Notif(payload.title, { body: payload.body, tag: payload.tag, icon: '/static/panel-v2.ico', silent: Boolean(globalPrefs.sound) });
      n.onclick = () => { try { window?.focus?.(); } catch { /* 忽略 */ } try { n.close?.(); } catch { /* 忽略 */ } openDetailModal(rows[0]); };
      return true;
    } catch { return false; }
  }
  function presentCandidates(candidates, optsShow) {
    if (!Array.isArray(candidates) || !candidates.length) return;
    const force = Boolean(optsShow?.force), top = candidates[0];
    activeRow = top; queue = candidates.slice(0, 20); queueOpen = false;
    renderBanner();
    const dur = (String(top.grade || '').toUpperCase() === 'S' || top.mine) ? sHideMs : aHideMs;
    if (isForeground() || force) { stagedWhileHiddenAt = 0; startAutoHide(dur); }
    else { clearHideTimer(); stagedWhileHiddenAt = Date.now(); hideRemainingMs = dur; bannerEl.classList.add('is-paused'); }
    if (globalPrefs.sound && (force || (Date.now() - lastChimeAt) >= CHIME_COOLDOWN_MS) && playNewsChime(top.grade, top.mine, { audioCtxFactory: cfg.audioCtxFactory })) {
      lastChimeAt = Date.now();
    }
    fireDesktopNotify(candidates);
  }
  async function pollOnce(optsPoll) {
    const pOpts = optsPoll && typeof optsPoll === 'object' ? optsPoll : {};
    if (destroyed || disabledBy404 || inFlight || state?.singleCard || newsPrefs.scope === 'off' || isReplay()) return null;
    if (!pOpts.force && globalPrefs.foregroundOnly && !isForeground()) return null;
    const url = V.buildLatestUrl(mergedPrefs(), pOpts.resetCursor ? '' : cursor);
    if (!url) return null;
    inFlight = true;
    try {
      const res = await fetchImpl(url, { cache: 'no-store' });
      if (!res || destroyed) return null;
      if (res.status === 404) { disabledBy404 = true; stopPoll(); return null; }
      if (!res.ok) return null;
      const data = await res.json();
      if (!data?.ok || destroyed) return null;
      if (data.cursor) cursor = String(data.cursor);
      if (data.changed === false && baselineReady) return [];
      const isBase = !baselineReady || Boolean(pOpts.silent);
      const cands = V.pickAlertCandidates(Array.isArray(data.rows) ? data.rows : [], seenMap, mergedPrefs(), data.server_ts, { baseline: isBase });
      baselineReady = true; V.writeStoredSeen(seenMap);
      if (isBase || !cands.length || isReplay() || isMutedNow() || isViewingLiveNews() || (globalPrefs.foregroundOnly && !isForeground())) return [];
      presentCandidates(cands);
      return cands;
    } catch { return null; } finally { inFlight = false; }
  }
  function schedulePoll(delayOverride) {
    stopPoll();
    if (destroyed || disabledBy404 || newsPrefs.scope === 'off' || state?.singleCard) return;
    pollTimer = setTimeout(async () => { pollTimer = null; await pollOnce(); schedulePoll(); }, delayOverride ?? (isOffHours() ? pollIdleMs : pollLiveMs));
  }
  const preview = () => presentCandidates([V.buildPreviewRow(newsPrefs.scope)], { force: true });
  const setMute = (until, msg) => { mutedUntil = until; V.writeStoredMute(until); if (until > 0) hideBanner(); emitState(); notify(msg); };
  const muteForWindow = () => setMute(Date.now() + muteDurationMs, '✓ 快讯横幅已静音 30 分钟');
  const unmuteNow = () => setMute(0, '✓ 已恢复快讯横幅提醒');
  function openGlobalAlertSettings() { openSettings(); const fold = document.getElementById('global-alert-fold'); if (fold) { fold.open = true; fold.scrollIntoView?.({ block: 'nearest' }); } }
  const hasEventCard = () => !state || !Array.isArray(state.allCards) || !state.allCards.length || state.allCards.some((c) => c?.key === 'event::event.main');
  function onBannerClick(ev) {
    const t = ev?.target;
    if (!t?.closest || t.closest('[data-open-kline]')) return;
    const pick = t.closest('[data-nb-pick-uid]');
    if (pick) {
      const hit = queue.find((r) => String(r.uid || '') === pick.getAttribute('data-nb-pick-uid'));
      if (hit) { activeRow = hit; queueOpen = false; renderBanner(); openDetailModal(hit); }
      return;
    }
    const act = t.closest('[data-nb-act]')?.getAttribute('data-nb-act');
    if (act === 'close') hideBanner();
    else if (act === 'toggle-queue') { queueOpen = !queueOpen; renderBanner(); queueOpen ? pauseAutoHide() : resumeAutoHide(); }
    else if (act === 'detail' && activeRow) openDetailModal(activeRow);
    else if (act === 'ai' && activeRow) triggerAiAsk(activeRow);
    else if (act === 'mute') muteForWindow();
    else if (act === 'settings') hasEventCard() ? selectCard('event::event.main', { tab: 'news', openBannerPop: true }) : openGlobalAlertSettings();
  }
  function onModalClick(ev) {
    const t = ev?.target;
    if (!t?.closest) return;
    if (t.closest('[data-open-kline]')) { closeModal(); return; }
    const actNode = t.closest('[data-nb-modal]'), act = actNode?.getAttribute('data-nb-modal');
    if (act === 'close') { if (!actNode.classList?.contains('nb-modal-scrim') || t === actNode) closeModal(); }
    else if (act === 'ai' && modalRow) triggerAiAsk(modalRow);
    else if (act === 'goto-event') { closeModal(); hideBanner(); selectCard('event::event.main'); }
  }
  const onKeyDown = (ev) => { if (ev?.key === 'Escape' && modalOpen) { ev.stopPropagation?.(); closeModal(); } };
  function onVisibilityChange() {
    if (destroyed || disabledBy404 || newsPrefs.scope === 'off' || isReplay() || !isForeground()) return;
    if (globalPrefs.foregroundOnly) { pollOnce({ silent: true }); return; }
    if (stagedWhileHiddenAt > 0 && !bannerEl.hidden && activeRow) {
      const elapsed = Date.now() - stagedWhileHiddenAt; stagedWhileHiddenAt = 0;
      elapsed > STAGED_EXPIRE_MS ? hideBanner() : startAutoHide(hideRemainingMs || aHideMs);
    }
  }
  const onSimClockChange = () => {
    if (isReplay()) { wasReplay = true; hideBanner(); closeModal(); }
    else if (wasReplay) { wasReplay = false; cursor = ''; baselineReady = false; if (newsPrefs.scope !== 'off') pollOnce({ silent: true, resetCursor: true }); }
  };
  function onNewsBannerConfig(ev) {
    const d = ev?.detail && typeof ev.detail === 'object' ? ev.detail : {};
    if (typeof d.scope === 'string') {
      const next = V.normalizeNewsPrefs({ scope: d.scope }).scope;
      setPrefs({ scope: next });
      if (!d.silentToast) notify(`✓ 快讯横幅范围：${V.SCOPE_LABELS[next] || next}`);
    } else if (d.action === 'preview') preview();
    else if (d.action === 'mute') muteForWindow();
    else if (d.action === 'unmute') unmuteNow();
  }
  const bindings = [
    [bannerEl, 'click', onBannerClick], [bannerEl, 'mouseenter', pauseAutoHide], [bannerEl, 'mouseleave', resumeAutoHide],
    [bannerEl, 'focusin', pauseAutoHide], [bannerEl, 'focusout', resumeAutoHide], [modalEl, 'click', onModalClick],
    [document, 'keydown', onKeyDown, true], [document, 'visibilitychange', onVisibilityChange],
    [document, 'panel:news-banner-config', onNewsBannerConfig], [document, 'panel:open-global-alert-settings', openGlobalAlertSettings],
  ];
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') bindings.push([window, 'panel:sim-clock-change', onSimClockChange]);
  for (const [el, evt, fn, cap] of bindings) el.addEventListener(evt, fn, cap);
  const $pill = document.getElementById('ga-status-pill'), $fgBtn = document.getElementById('ga-fg-btn');
  const $soundBtn = document.getElementById('ga-sound-btn'), $deskBtn = document.getElementById('ga-desk-btn'), $deskHint = document.getElementById('ga-desk-hint');
  const setToggleBtn = (btn, on) => { if (!btn) return; btn.classList.toggle('is-on', Boolean(on)); btn.setAttribute('aria-pressed', on ? 'true' : 'false'); btn.textContent = on ? '开' : '关'; };
  function syncSettingsUi() {
    const perm = getDesktopPerm(), pillTxt = V.globalStatusPillText(globalPrefs, perm);
    if ($pill) { $pill.textContent = pillTxt; $pill.classList.toggle('is-ok', pillTxt !== '默认静默'); }
    setToggleBtn($fgBtn, globalPrefs.foregroundOnly); setToggleBtn($soundBtn, globalPrefs.sound); setToggleBtn($deskBtn, globalPrefs.desktopNotify && perm === 'granted');
    if ($deskHint) $deskHint.textContent = perm === 'unsupported' ? '当前浏览器不支持桌面通知'
      : perm === 'denied' ? '通知权限已被拒绝，请在地址栏左侧允许'
      : (globalPrefs.desktopNotify && perm === 'granted') ? '已授权：后台收到提示时弹出系统通知' : '后台切去其他软件时系统弹窗提醒';
    emitState();
  }
  function setPrefs(patch) {
    const p = patch && typeof patch === 'object' ? patch : {}, prevScope = newsPrefs.scope;
    const gChanged = 'foregroundOnly' in p || 'sound' in p || 'desktopNotify' in p;
    const nChanged = 'scope' in p;
    if (gChanged) { globalPrefs = V.normalizeGlobalPrefs({ ...globalPrefs, ...p }); V.writeStoredGlobalPrefs(globalPrefs); }
    if (nChanged) { newsPrefs = V.normalizeNewsPrefs({ ...newsPrefs, ...p }); V.writeStoredNewsPrefs(newsPrefs); }
    if (gChanged || nChanged) syncSettingsUi();
    if (nChanged) {
      if (newsPrefs.scope === 'off') { stopPoll(); hideBanner(); }
      else if (prevScope !== newsPrefs.scope) { cursor = ''; baselineReady = false; pollOnce({ silent: true, resetCursor: true }); schedulePoll(); }
    }
  }
  if ($fgBtn) $fgBtn.onclick = () => { setPrefs({ foregroundOnly: !globalPrefs.foregroundOnly }); notify(globalPrefs.foregroundOnly ? '✓ 已设为仅限浏览器在前台时弹出' : '✓ 已允许后台提醒'); };
  if ($soundBtn) $soundBtn.onclick = () => { const next = !globalPrefs.sound; setPrefs({ sound: next }); if (next) playNewsChime('S', false, { audioCtxFactory: cfg.audioCtxFactory }); notify(next ? '✓ 已开启全局提示音' : '✓ 已关闭全局提示音'); };
  if ($deskBtn) $deskBtn.onclick = async () => {
    if (globalPrefs.desktopNotify) { setPrefs({ desktopNotify: false }); notify('✓ 已关闭浏览器桌面通知'); return; }
    const Notif = getNotifCtor();
    if (!Notif) { notify('当前浏览器不支持桌面通知'); syncSettingsUi(); return; }
    if (Notif.permission === 'denied') { notify('桌面通知权限已被浏览器拒绝，请在地址栏左侧允许通知'); syncSettingsUi(); return; }
    let perm = Notif.permission;
    if (perm === 'default' && typeof Notif.requestPermission === 'function') { try { perm = await Notif.requestPermission(); } catch { perm = 'denied'; } }
    setPrefs({ desktopNotify: perm === 'granted' });
    notify(perm === 'granted' ? '✓ 已开启浏览器桌面通知' : '未获得桌面通知权限');
  };
  if (typeof window !== 'undefined') window.__v2AlertPrefs = {
    getGlobal: () => ({ ...globalPrefs, desktopPermission: getDesktopPerm() }),
    getNewsBanner: () => ({ scope: newsPrefs.scope, muted: isMutedNow(), mutedUntil }),
    playChime: (g, m) => playNewsChime(g, m, { audioCtxFactory: cfg.audioCtxFactory }), openGlobalSettings: openGlobalAlertSettings,
  };
  syncSettingsUi();
  if (newsPrefs.scope !== 'off' && !state?.singleCard) schedulePoll(initDelayMs);
  function destroy() {
    if (destroyed) return;
    destroyed = true; stopPoll(); hideBanner(); closeModal();
    for (const [el, evt, fn, cap] of bindings) el.removeEventListener(evt, fn, cap);
    if (typeof window !== 'undefined' && window.__v2AlertPrefs) { try { delete window.__v2AlertPrefs; } catch { window.__v2AlertPrefs = null; } }
    bannerEl.parentNode?.removeChild(bannerEl); modalEl.parentNode?.removeChild(modalEl);
  }
  return {
    pollOnce, preview, hideBanner, closeModal, setPrefs, openGlobalAlertSettings, destroy,
    getPrefs: mergedPrefs, getGlobalPrefs: () => ({ ...globalPrefs }), getNewsPrefs: () => ({ ...newsPrefs }),
    getBannerEl: () => bannerEl, getModalEl: () => modalEl, isDisabled: () => disabledBy404,
  };
}
