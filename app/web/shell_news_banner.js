// 面板 v2 壳 · 全局提示设置桥（#global-alert-fold）与实时快讯顶部居中悬浮横幅控制器
import {
  SCOPE_LABELS, bannerInnerHtml, buildLatestUrl, buildPreviewRow,
  desktopNotificationPayload, detailModalHtml, globalStatusPillText,
  normalizeGlobalPrefs, normalizeNewsPrefs, pickAlertCandidates,
  readStoredGlobalPrefs, readStoredMute, readStoredNewsPrefs, readStoredSeen,
  writeStoredGlobalPrefs, writeStoredMute, writeStoredNewsPrefs, writeStoredSeen,
} from './shell_news_banner_view.js';

const BANNER_ID = 'news-live-banner', MODAL_ID = 'news-banner-modal';
const POLL_LIVE_MS = 30000, POLL_IDLE_MS = 90000, INIT_DELAY_MS = 1500;
const S_HIDE_MS = 12000, A_HIDE_MS = 8000, RESUME_MIN_MS = 2500;
const MUTE_DURATION_MS = 1800000, CHIME_COOLDOWN_MS = 5000, STAGED_EXPIRE_MS = 300000;

let sharedAudioCtx = null;

function getAudioCtx(factory) {
  if (typeof factory === 'function') return factory();
  if (sharedAudioCtx) return sharedAudioCtx;
  const Ctor = (typeof AudioContext !== 'undefined' && AudioContext)
    || (typeof webkitAudioContext !== 'undefined' && webkitAudioContext) || null;
  if (!Ctor) return null;
  sharedAudioCtx = new Ctor();
  return sharedAudioCtx;
}

export function playNewsChime(grade, mine, opts) {
  const cfg = opts && typeof opts === 'object' ? opts : {};
  try {
    const ctx = getAudioCtx(cfg.audioCtxFactory);
    if (!ctx || typeof ctx.createOscillator !== 'function' || typeof ctx.createGain !== 'function') return false;
    if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
      try { ctx.resume(); } catch (err) { /* 忽略 */ }
    }
    const now = Number(ctx.currentTime) || 0;
    const isHigh = String(grade || '').toUpperCase() === 'S' || Boolean(mine);
    const notes = isHigh
      ? [{ f: 880, t0: 0, dur: 0.13, peak: 0.13 }, { f: 1174.66, t0: 0.11, dur: 0.15, peak: 0.13 }]
      : [{ f: 783.99, t0: 0, dur: 0.16, peak: 0.09 }];
    for (let i = 0; i < notes.length; i++) {
      const n = notes[i];
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(n.f, now + n.t0);
      gain.gain.setValueAtTime(0.0001, now + n.t0);
      gain.gain.linearRampToValueAtTime(n.peak, now + n.t0 + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + n.t0 + n.dur);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + n.t0);
      osc.stop(now + n.t0 + n.dur + 0.01);
    }
    return true;
  } catch (err) {
    return false;
  }
}

export function initShellNewsBanner(opts) {
  const cfg = opts && typeof opts === 'object' ? opts : {};
  const state = cfg.state || null;
  const selectCard = typeof cfg.selectCard === 'function' ? cfg.selectCard : function () {};
  const openSettings = typeof cfg.openSettings === 'function' ? cfg.openSettings : function () {};
  const notify = typeof cfg.toast === 'function' ? cfg.toast : function () {};
  const isReplay = typeof cfg.isReplay === 'function' ? cfg.isReplay : function () { return false; };
  const isOffHours = typeof cfg.isOffHours === 'function' ? cfg.isOffHours : function () { return false; };
  const fetchImpl = typeof cfg.fetchImpl === 'function' ? cfg.fetchImpl : fetch;
  const pollLiveMs = Number(cfg.pollLiveMs) > 0 ? Number(cfg.pollLiveMs) : POLL_LIVE_MS;
  const pollIdleMs = Number(cfg.pollIdleMs) > 0 ? Number(cfg.pollIdleMs) : POLL_IDLE_MS;
  const initDelayMs = Number(cfg.initDelayMs) >= 0 ? Number(cfg.initDelayMs) : INIT_DELAY_MS;
  const sHideMs = Number(cfg.sHideMs) > 0 ? Number(cfg.sHideMs) : S_HIDE_MS;
  const aHideMs = Number(cfg.aHideMs) > 0 ? Number(cfg.aHideMs) : A_HIDE_MS;
  const muteDurationMs = Number(cfg.muteDurationMs) > 0 ? Number(cfg.muteDurationMs) : MUTE_DURATION_MS;

  let globalPrefs = readStoredGlobalPrefs(), newsPrefs = readStoredNewsPrefs();
  const seenMap = readStoredSeen();
  let mutedUntil = readStoredMute(), cursor = '', baselineReady = false, disabledBy404 = false, destroyed = false;
  let wasReplay = Boolean(isReplay()), pollTimer = null, inFlight = false;
  let hideTimer = null, hideDeadline = 0, hideRemainingMs = 0, stagedWhileHiddenAt = 0, lastChimeAt = 0;
  let activeRow = null, queue = [], queueOpen = false, modalOpen = false, modalRow = null, modalSeq = 0;

  const mergedPrefs = () => Object.assign({}, globalPrefs, newsPrefs);
  const getNotifCtor = () => (cfg.notificationCtor !== undefined ? cfg.notificationCtor : (typeof Notification !== 'undefined' ? Notification : null));
  const getDesktopPerm = () => { const N = getNotifCtor(); return N ? String(N.permission || 'default') : 'unsupported'; };
  const isForeground = () => (typeof document === 'undefined' ? true : document.visibilityState === 'visible');

  function isMutedNow() {
    if (mutedUntil <= 0) return false;
    if (Date.now() >= mutedUntil) { mutedUntil = 0; writeStoredMute(0); emitState(); return false; }
    return true;
  }

  function getSnapshot() {
    return {
      scope: newsPrefs.scope,
      muted: isMutedNow(),
      mutedUntil,
      global: Object.assign({}, globalPrefs, { desktopPermission: getDesktopPerm() }),
    };
  }

  function emitState() {
    if (typeof CustomEvent !== 'function' || typeof document === 'undefined' || typeof document.dispatchEvent !== 'function') return;
    try { document.dispatchEvent(new CustomEvent('panel:news-banner-state', { detail: getSnapshot() })); } catch (err) { /* 忽略 */ }
  }

  function isViewingLiveNews() {
    if (!isForeground() || !state || !state.active) return false;
    const key = String(state.active.key || '');
    if (key === 'news::news.main') return true;
    if (key === 'event::event.main') {
      return typeof document.querySelector === 'function' ? Boolean(document.querySelector('[data-pane="news"]:not([hidden])')) : true;
    }
    return false;
  }

  function ensureNode(id, cls, role) {
    let node = document.getElementById(id);
    if (!node) {
      node = document.createElement('div');
      node.id = id;
      node.className = cls;
      node.setAttribute('data-un', '1');
      if (role) { node.setAttribute('role', role); node.setAttribute('aria-live', 'polite'); }
      node.hidden = true;
      document.body.appendChild(node);
    }
    return node;
  }

  const bannerEl = ensureNode(BANNER_ID, 'nb-wrap', 'status');
  const modalEl = ensureNode(MODAL_ID, 'nb-modal-root', '');

  function clearHideTimer() { if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; } }

  function startAutoHide(ms) {
    clearHideTimer();
    const dur = Math.max(RESUME_MIN_MS, Number(ms) || aHideMs);
    hideRemainingMs = dur;
    hideDeadline = Date.now() + dur;
    bannerEl.classList.remove('is-paused');
    const bar = bannerEl.querySelector ? bannerEl.querySelector('.nb-prog-bar') : null;
    if (bar && bar.style) bar.style.animationDuration = dur + 'ms';
    hideTimer = setTimeout(function () { hideBanner(); }, dur);
  }

  function pauseAutoHide() {
    if (bannerEl.hidden) return;
    if (hideTimer != null) {
      clearTimeout(hideTimer);
      hideTimer = null;
      hideRemainingMs = Math.max(RESUME_MIN_MS, hideDeadline - Date.now());
    }
    bannerEl.classList.add('is-paused');
  }

  function resumeAutoHide() {
    if (bannerEl.hidden || queueOpen || modalOpen || stagedWhileHiddenAt > 0 || hideTimer != null) return;
    const rem = Math.max(RESUME_MIN_MS, hideRemainingMs || aHideMs);
    hideDeadline = Date.now() + rem;
    bannerEl.classList.remove('is-paused');
    hideTimer = setTimeout(function () { hideBanner(); }, rem);
  }

  function renderBanner() {
    if (!activeRow) { bannerEl.hidden = true; bannerEl.innerHTML = ''; return; }
    bannerEl.innerHTML = bannerInnerHtml(activeRow, queue, { queueOpen });
    bannerEl.hidden = false;
  }

  function hideBanner() {
    clearHideTimer();
    stagedWhileHiddenAt = 0;
    queueOpen = false;
    activeRow = null;
    queue = [];
    bannerEl.classList.remove('is-paused');
    bannerEl.hidden = true;
    bannerEl.innerHTML = '';
  }

  function closeModal() {
    modalSeq += 1;
    modalOpen = false;
    modalRow = null;
    modalEl.hidden = true;
    modalEl.innerHTML = '';
    resumeAutoHide();
  }

  function triggerAiAsk(row) {
    if (!row || typeof CustomEvent !== 'function') return;
    try {
      document.dispatchEvent(new CustomEvent('panel:ai-ask', {
        detail: {
          scope: 'news', promptId: 'news_impact', uid: String(row.uid || ''),
          name: String(row.title_show || '快讯'), fallbackTitle: String(row.title_show || ''),
          fallbackText: String(row.content || row.snippet || row.title_show || ''),
        },
      }));
    } catch (err) { /* 忽略 */ }
  }

  async function openDetailModal(row) {
    if (!row || destroyed) return;
    const seq = ++modalSeq;
    modalOpen = true;
    modalRow = Object.assign({}, row);
    pauseAutoHide();
    const isPreview = String(row.uid || '') === '__preview__';
    modalEl.innerHTML = detailModalHtml(modalRow, [], !isPreview, '');
    modalEl.hidden = false;
    if (isPreview) return;
    try {
      const res = await fetchImpl('/api/p/news/item?uid=' + encodeURIComponent(String(row.uid || '')), { cache: 'no-store' });
      if (seq !== modalSeq || destroyed || !modalOpen) return;
      if (!res || !res.ok) {
        modalEl.innerHTML = detailModalHtml(modalRow, [], false, '读取完整正文失败（HTTP ' + (res ? res.status : '?') + '）');
        return;
      }
      const data = await res.json();
      if (seq !== modalSeq || destroyed || !modalOpen) return;
      modalRow = (data && data.item) ? Object.assign({}, modalRow, data.item) : modalRow;
      modalEl.innerHTML = detailModalHtml(modalRow, (data && data.members) || [], false, '');
    } catch (err) {
      if (seq !== modalSeq || destroyed || !modalOpen) return;
      modalEl.innerHTML = detailModalHtml(modalRow, [], false, '读取失败：' + (err && err.message ? err.message : String(err)));
    }
  }

  function fireDesktopNotify(rows) {
    if (!globalPrefs.desktopNotify) return false;
    const Notif = getNotifCtor();
    if (!Notif || Notif.permission !== 'granted') return false;
    const payload = desktopNotificationPayload(rows);
    if (!payload) return false;
    try {
      const n = new Notif(payload.title, {
        body: payload.body, tag: payload.tag, icon: '/static/panel-v2.ico', silent: Boolean(globalPrefs.sound),
      });
      const targetRow = rows[0];
      n.onclick = function () {
        try { if (typeof window !== 'undefined' && typeof window.focus === 'function') window.focus(); } catch (err) { /* 忽略 */ }
        try { if (typeof n.close === 'function') n.close(); } catch (err) { /* 忽略 */ }
        openDetailModal(targetRow);
      };
      return true;
    } catch (err) { return false; }
  }

  function presentCandidates(candidates, optsShow) {
    if (!Array.isArray(candidates) || !candidates.length) return;
    const force = Boolean(optsShow && optsShow.force);
    const top = candidates[0];
    activeRow = top;
    queue = candidates.slice(0, 20);
    queueOpen = false;
    renderBanner();
    const dur = (String(top.grade || '').toUpperCase() === 'S' || top.mine) ? sHideMs : aHideMs;
    if (isForeground() || force) {
      stagedWhileHiddenAt = 0;
      startAutoHide(dur);
    } else {
      clearHideTimer();
      stagedWhileHiddenAt = Date.now();
      hideRemainingMs = dur;
      bannerEl.classList.add('is-paused');
    }
    if (globalPrefs.sound && (force || (Date.now() - lastChimeAt) >= CHIME_COOLDOWN_MS)) {
      if (playNewsChime(top.grade, top.mine, { audioCtxFactory: cfg.audioCtxFactory })) lastChimeAt = Date.now();
    }
    fireDesktopNotify(candidates);
  }

  async function pollOnce(optsPoll) {
    const pOpts = optsPoll && typeof optsPoll === 'object' ? optsPoll : {};
    if (destroyed || disabledBy404 || inFlight || (state && state.singleCard) || newsPrefs.scope === 'off' || isReplay()) return null;
    if (!pOpts.force && globalPrefs.foregroundOnly && !isForeground()) return null;
    const url = buildLatestUrl(mergedPrefs(), pOpts.resetCursor ? '' : cursor);
    if (!url) return null;
    inFlight = true;
    try {
      const res = await fetchImpl(url, { cache: 'no-store' });
      if (!res || destroyed) return null;
      if (res.status === 404) { disabledBy404 = true; stopPoll(); return null; }
      if (!res.ok) return null;
      const data = await res.json();
      if (!data || !data.ok || destroyed) return null;
      if (data.cursor) cursor = String(data.cursor);
      if (data.changed === false && baselineReady) return [];
      const isBase = !baselineReady || Boolean(pOpts.silent);
      const cands = pickAlertCandidates(Array.isArray(data.rows) ? data.rows : [], seenMap, mergedPrefs(), data.server_ts, { baseline: isBase });
      baselineReady = true;
      writeStoredSeen(seenMap);
      if (isBase || !cands.length || isReplay() || isMutedNow() || isViewingLiveNews()) return [];
      if (globalPrefs.foregroundOnly && !isForeground()) return [];
      presentCandidates(cands);
      return cands;
    } catch (err) { return null; } finally { inFlight = false; }
  }

  function stopPoll() { if (pollTimer != null) { clearTimeout(pollTimer); pollTimer = null; } }

  function schedulePoll(delayOverride) {
    stopPoll();
    if (destroyed || disabledBy404 || newsPrefs.scope === 'off' || (state && state.singleCard)) return;
    const ms = delayOverride != null ? delayOverride : (isOffHours() ? pollIdleMs : pollLiveMs);
    pollTimer = setTimeout(async function () { pollTimer = null; await pollOnce(); schedulePoll(); }, ms);
  }

  function preview() { presentCandidates([buildPreviewRow(newsPrefs.scope)], { force: true }); }

  function muteForWindow() {
    mutedUntil = Date.now() + muteDurationMs;
    writeStoredMute(mutedUntil);
    hideBanner();
    emitState();
    notify('✓ 快讯横幅已静音 30 分钟');
  }

  function unmuteNow() {
    mutedUntil = 0;
    writeStoredMute(0);
    emitState();
    notify('✓ 已恢复快讯横幅提醒');
  }

  function openGlobalAlertSettings() {
    openSettings();
    const fold = document.getElementById('global-alert-fold');
    if (fold) {
      fold.open = true;
      if (typeof fold.scrollIntoView === 'function') fold.scrollIntoView({ block: 'nearest' });
    }
  }

  function hasEventCard() {
    if (!state || !Array.isArray(state.allCards) || !state.allCards.length) return true;
    return state.allCards.some(function (c) { return c && c.key === 'event::event.main'; });
  }

  function onBannerClick(ev) {
    const t = ev && ev.target;
    if (!t || typeof t.closest !== 'function' || t.closest('[data-open-kline]')) return;
    const pick = t.closest('[data-nb-pick-uid]');
    if (pick) {
      const uid = pick.getAttribute('data-nb-pick-uid');
      const hit = queue.find(function (r) { return String(r.uid || '') === uid; });
      if (hit) { activeRow = hit; queueOpen = false; renderBanner(); openDetailModal(hit); }
      return;
    }
    const actNode = t.closest('[data-nb-act]');
    if (!actNode) return;
    const act = actNode.getAttribute('data-nb-act');
    if (act === 'close') { hideBanner(); return; }
    if (act === 'toggle-queue') {
      queueOpen = !queueOpen;
      renderBanner();
      if (queueOpen) pauseAutoHide(); else resumeAutoHide();
      return;
    }
    if (act === 'detail' && activeRow) { openDetailModal(activeRow); return; }
    if (act === 'ai' && activeRow) { triggerAiAsk(activeRow); return; }
    if (act === 'mute') { muteForWindow(); return; }
    if (act === 'settings') {
      if (hasEventCard()) selectCard('event::event.main', { tab: 'news', openBannerPop: true });
      else openGlobalAlertSettings();
    }
  }

  function onModalClick(ev) {
    const t = ev && ev.target;
    if (!t || typeof t.closest !== 'function') return;
    if (t.closest('[data-open-kline]')) { closeModal(); return; }
    const actNode = t.closest('[data-nb-modal]');
    if (!actNode) return;
    const act = actNode.getAttribute('data-nb-modal');
    if (act === 'close') {
      if (actNode.classList && actNode.classList.contains('nb-modal-scrim') && t !== actNode) return;
      closeModal();
    } else if (act === 'ai' && modalRow) {
      triggerAiAsk(modalRow);
    } else if (act === 'goto-event') {
      closeModal();
      hideBanner();
      selectCard('event::event.main');
    }
  }

  function onKeyDown(ev) {
    if (ev && ev.key === 'Escape' && modalOpen) {
      if (typeof ev.stopPropagation === 'function') ev.stopPropagation();
      closeModal();
    }
  }

  function onVisibilityChange() {
    if (destroyed || disabledBy404 || newsPrefs.scope === 'off' || isReplay() || !isForeground()) return;
    if (globalPrefs.foregroundOnly) { pollOnce({ silent: true }); return; }
    if (stagedWhileHiddenAt > 0 && !bannerEl.hidden && activeRow) {
      const elapsed = Date.now() - stagedWhileHiddenAt;
      stagedWhileHiddenAt = 0;
      if (elapsed > STAGED_EXPIRE_MS) hideBanner();
      else startAutoHide(hideRemainingMs || aHideMs);
    }
  }

  function onSimClockChange() {
    const nowRep = Boolean(isReplay());
    if (nowRep) { wasReplay = true; hideBanner(); closeModal(); return; }
    if (wasReplay && !nowRep) {
      wasReplay = false;
      cursor = '';
      baselineReady = false;
      if (newsPrefs.scope !== 'off') pollOnce({ silent: true, resetCursor: true });
    }
  }

  function onNewsBannerConfig(ev) {
    const d = (ev && ev.detail && typeof ev.detail === 'object') ? ev.detail : {};
    if (typeof d.scope === 'string') {
      const next = normalizeNewsPrefs({ scope: d.scope }).scope;
      setPrefs({ scope: next });
      if (!d.silentToast) notify('✓ 快讯横幅范围：' + (SCOPE_LABELS[next] || next));
      return;
    }
    if (d.action === 'preview') preview();
    else if (d.action === 'mute') muteForWindow();
    else if (d.action === 'unmute') unmuteNow();
  }

  function onOpenGlobalSettings() { openGlobalAlertSettings(); }

  bannerEl.addEventListener('click', onBannerClick);
  bannerEl.addEventListener('mouseenter', pauseAutoHide);
  bannerEl.addEventListener('mouseleave', resumeAutoHide);
  bannerEl.addEventListener('focusin', pauseAutoHide);
  bannerEl.addEventListener('focusout', resumeAutoHide);
  modalEl.addEventListener('click', onModalClick);
  document.addEventListener('keydown', onKeyDown, true);
  document.addEventListener('visibilitychange', onVisibilityChange);
  document.addEventListener('panel:news-banner-config', onNewsBannerConfig);
  document.addEventListener('panel:open-global-alert-settings', onOpenGlobalSettings);
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('panel:sim-clock-change', onSimClockChange);
  }

  // ---------------------------------------------------------------- 侧栏抽屉：仅全局提示设置
  const $pill = document.getElementById('ga-status-pill');
  const $fgBtn = document.getElementById('ga-fg-btn');
  const $soundBtn = document.getElementById('ga-sound-btn');
  const $deskBtn = document.getElementById('ga-desk-btn');
  const $deskHint = document.getElementById('ga-desk-hint');

  function setToggleBtn(btn, on) {
    if (!btn) return;
    btn.classList.toggle('is-on', Boolean(on));
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    btn.textContent = on ? '开' : '关';
  }

  function syncSettingsUi() {
    const perm = getDesktopPerm();
    const pillTxt = globalStatusPillText(globalPrefs, perm);
    if ($pill) {
      $pill.textContent = pillTxt;
      $pill.classList.toggle('is-ok', pillTxt !== '默认静默');
    }
    setToggleBtn($fgBtn, globalPrefs.foregroundOnly);
    setToggleBtn($soundBtn, globalPrefs.sound);
    setToggleBtn($deskBtn, globalPrefs.desktopNotify && perm === 'granted');
    if ($deskHint) {
      if (perm === 'unsupported') $deskHint.textContent = '当前浏览器不支持桌面通知';
      else if (perm === 'denied') $deskHint.textContent = '通知权限已被拒绝，请在地址栏左侧允许';
      else if (globalPrefs.desktopNotify && perm === 'granted') $deskHint.textContent = '已授权：后台收到提示时弹出系统通知';
      else $deskHint.textContent = '后台切去其他软件时系统弹窗提醒';
    }
    emitState();
  }

  function setPrefs(patch) {
    const p = patch && typeof patch === 'object' ? patch : {};
    const prevScope = newsPrefs.scope;
    let gChanged = false;
    let nChanged = false;
    if ('foregroundOnly' in p || 'sound' in p || 'desktopNotify' in p) {
      globalPrefs = normalizeGlobalPrefs(Object.assign({}, globalPrefs, p));
      writeStoredGlobalPrefs(globalPrefs);
      gChanged = true;
    }
    if ('scope' in p) {
      newsPrefs = normalizeNewsPrefs(Object.assign({}, newsPrefs, p));
      writeStoredNewsPrefs(newsPrefs);
      nChanged = true;
    }
    if (gChanged || nChanged) syncSettingsUi();
    if (nChanged) {
      if (newsPrefs.scope === 'off') { stopPoll(); hideBanner(); }
      else if (prevScope !== newsPrefs.scope) {
        cursor = '';
        baselineReady = false;
        pollOnce({ silent: true, resetCursor: true });
        schedulePoll();
      }
    }
  }

  if ($fgBtn) {
    $fgBtn.onclick = function () {
      setPrefs({ foregroundOnly: !globalPrefs.foregroundOnly });
      notify(globalPrefs.foregroundOnly ? '✓ 已设为仅限浏览器在前台时弹出' : '✓ 已允许后台提醒');
    };
  }
  if ($soundBtn) {
    $soundBtn.onclick = function () {
      const next = !globalPrefs.sound;
      setPrefs({ sound: next });
      if (next) playNewsChime('S', false, { audioCtxFactory: cfg.audioCtxFactory });
      notify(next ? '✓ 已开启全局提示音' : '✓ 已关闭全局提示音');
    };
  }
  if ($deskBtn) {
    $deskBtn.onclick = async function () {
      if (globalPrefs.desktopNotify) { setPrefs({ desktopNotify: false }); notify('✓ 已关闭浏览器桌面通知'); return; }
      const Notif = getNotifCtor();
      if (!Notif) { notify('当前浏览器不支持桌面通知'); syncSettingsUi(); return; }
      if (Notif.permission === 'denied') { notify('桌面通知权限已被浏览器拒绝，请在地址栏左侧允许通知'); syncSettingsUi(); return; }
      let perm = Notif.permission;
      if (perm === 'default' && typeof Notif.requestPermission === 'function') {
        try { perm = await Notif.requestPermission(); } catch (err) { perm = 'denied'; }
      }
      if (perm === 'granted') { setPrefs({ desktopNotify: true }); notify('✓ 已开启浏览器桌面通知'); }
      else { setPrefs({ desktopNotify: false }); notify('未获得桌面通知权限'); }
    };
  }

  if (typeof window !== 'undefined') {
    window.__v2AlertPrefs = {
      getGlobal: function () { return Object.assign({}, globalPrefs, { desktopPermission: getDesktopPerm() }); },
      getNewsBanner: function () { return { scope: newsPrefs.scope, muted: isMutedNow(), mutedUntil }; },
      playChime: function (g, m) { return playNewsChime(g, m, { audioCtxFactory: cfg.audioCtxFactory }); },
      openGlobalSettings: openGlobalAlertSettings,
    };
  }

  syncSettingsUi();
  if (newsPrefs.scope !== 'off' && !(state && state.singleCard)) schedulePoll(initDelayMs);

  function destroy() {
    if (destroyed) return;
    destroyed = true;
    stopPoll();
    hideBanner();
    closeModal();
    bannerEl.removeEventListener('click', onBannerClick);
    bannerEl.removeEventListener('mouseenter', pauseAutoHide);
    bannerEl.removeEventListener('mouseleave', resumeAutoHide);
    bannerEl.removeEventListener('focusin', pauseAutoHide);
    bannerEl.removeEventListener('focusout', resumeAutoHide);
    modalEl.removeEventListener('click', onModalClick);
    document.removeEventListener('keydown', onKeyDown, true);
    document.removeEventListener('visibilitychange', onVisibilityChange);
    document.removeEventListener('panel:news-banner-config', onNewsBannerConfig);
    document.removeEventListener('panel:open-global-alert-settings', onOpenGlobalSettings);
    if (typeof window !== 'undefined' && typeof window.removeEventListener === 'function') {
      window.removeEventListener('panel:sim-clock-change', onSimClockChange);
    }
    if (typeof window !== 'undefined' && window.__v2AlertPrefs) {
      try { delete window.__v2AlertPrefs; } catch (err) { window.__v2AlertPrefs = null; }
    }
    if (bannerEl.parentNode) bannerEl.parentNode.removeChild(bannerEl);
    if (modalEl.parentNode) modalEl.parentNode.removeChild(modalEl);
  }

  return {
    pollOnce, preview, hideBanner, closeModal, setPrefs, openGlobalAlertSettings, destroy,
    getPrefs: mergedPrefs,
    getGlobalPrefs: function () { return Object.assign({}, globalPrefs); },
    getNewsPrefs: function () { return Object.assign({}, newsPrefs); },
    getBannerEl: function () { return bannerEl; },
    getModalEl: function () { return modalEl; },
    isDisabled: function () { return disabledBy404; },
  };
}
