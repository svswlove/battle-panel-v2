// 面板 v2 壳 · 龙队盘中异动全站跨页顶部居中悬浮横幅（任意页面弹出 + 一键直达定位）
import { esc, pct, num } from './shared/format.js';
import { readIntraSettings, buildIntradayTimeline } from './shared/dragon_penetration_intraday.js';

export const BANNER_ID = 'dragon-live-banner';
export const BANNER_MUTE_KEY = 'v2.dp.bannerMuteUntil';
export const BANNER_SEEN_KEY = 'v2.dp.bannerSeen';
export const FRESH_WINDOW_MIN = 10;

const POLL_MS = 30000;
const INIT_DELAY_MS = 2200;
const PROTECT_HIDE_MS = 12000;
const NORMAL_HIDE_MS = 9000;
const RESUME_MIN_MS = 2500;
const MUTE_DURATION_MS = 1800000;

function hhmmToMins(hhmm) {
  const s = String(hhmm || '').trim();
  if (s.length < 5 || s[2] !== ':') return null;
  const h = Number(s.slice(0, 2));
  const m = Number(s.slice(3, 5));
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  return h * 60 + m;
}

function fmtYi(v) {
  const n = num(v);
  return n === null ? '—' : n.toFixed(1) + '亿';
}

function fmtRatio(v) {
  const n = num(v);
  return n === null ? '—' : n.toFixed(1) + 'x';
}

function signCls(v) {
  const n = num(v);
  if (n === null || n === 0) return 'db-dim';
  return n > 0 ? 'db-up' : 'db-down';
}

/**
 * 从 /api/p/intraday/penetration-intraday 响应中筛选符合新鲜度与阈值条件的最新一波龙队异动。
 */
export function pickFreshDragonWave(doc, settings, opts = {}) {
  const set = settings || readIntraSettings();
  if (!set || set.showBanner === false) return null;
  if (!doc || !doc.available || !doc.meta) return null;
  if (doc.meta.sim_replay) return null;
  if (!opts.allowPostclose && !doc.meta.is_live) return null;

  const timeline = buildIntradayTimeline(doc.indices || {}, doc.order || [], doc.times || [], set);
  if (!timeline.length) return null;
  const latestT = timeline[0].t;
  const asofMins = hhmmToMins(doc.meta.asof);
  const latestMins = hhmmToMins(latestT);
  if (!opts.allowPostclose && asofMins !== null && latestMins !== null) {
    const diff = asofMins - latestMins;
    if (diff < 0 || diff > FRESH_WINDOW_MIN) return null;
  }

  const wave = timeline.filter((ev) => ev.t === latestT).slice(0, 3);
  if (!wave.length) return null;
  const sortedIds = wave.map((e) => e.index_id).slice().sort().join(',');
  const dateStr = String(doc.meta.date || '');
  const waveKey = dateStr + '|' + latestT + '|' + sortedIds;
  const isProtect = wave.some((e) => e.isProtect);
  const badgeText = wave.length >= 2 ? ('龙队 ' + wave.length + '指共振') : ('龙队 ' + (wave[0].tag || '突击放量'));
  return {
    waveKey,
    date: dateStr,
    latestT,
    isProtect,
    badgeText,
    lead: wave[0],
    wave,
  };
}

export function dragonBannerHtml(waveObj) {
  if (!waveObj || !waveObj.wave || !waveObj.wave.length) return '';
  const isP = Boolean(waveObj.isProtect);
  const chips = waveObj.wave.map((ev) => (
    '<span class="db-chip">'
    + '<b>' + esc(ev.short_name) + '</b>'
    + '<span>' + esc(fmtRatio(ev.ratio)) + '(' + esc(fmtYi(ev.amt_yi)) + ')</span>'
    + '<span class="' + signCls(ev.idx_pct) + '">' + esc(pct(ev.idx_pct, 2)) + '</span>'
    + '</span>'
  )).join('<span class="db-dim">·</span>');

  const lead = waveObj.lead || waveObj.wave[0];
  return '<div class="db-bar' + (isP ? ' is-protect' : '') + '">'
    + '<div class="db-meta">'
    + '<span class="db-icon" aria-hidden="true">⚡</span>'
    + '<span class="db-badge' + (isP ? ' is-protect' : '') + '">' + esc(waveObj.badgeText) + '</span>'
    + '<span class="db-time">' + esc(waveObj.latestT) + '</span>'
    + '</div>'
    + '<button type="button" class="db-main" data-db-action="jump"'
    + ' data-db-idx="' + esc(lead.index_id) + '"'
    + ' data-db-slot="' + esc(String(lead.slotIdx != null ? lead.slotIdx : 0)) + '"'
    + ' title="点击直达「龙队穿透」并定位到该异动时刻">'
    + chips
    + '</button>'
    + '<div class="db-ops">'
    + '<button type="button" class="db-act is-primary" data-db-action="jump"'
    + ' data-db-idx="' + esc(lead.index_id) + '"'
    + ' data-db-slot="' + esc(String(lead.slotIdx != null ? lead.slotIdx : 0)) + '">查看</button>'
    + '<button type="button" class="db-act" data-db-action="mute" title="30 分钟内不再弹出跨页龙队横幅">静音30分</button>'
    + '<button type="button" class="db-icon-btn" data-db-action="close" aria-label="关闭">×</button>'
    + '</div>'
    + '<div class="db-prog" aria-hidden="true"><div class="db-prog-bar"></div></div>'
    + '</div>';
}

function readMuteUntil() {
  try {
    const v = Number(localStorage.getItem(BANNER_MUTE_KEY) || 0);
    return Number.isFinite(v) ? v : 0;
  } catch (e) { return 0; }
}

function writeMuteUntil(ts) {
  try {
    if (ts > 0) localStorage.setItem(BANNER_MUTE_KEY, String(ts));
    else localStorage.removeItem(BANNER_MUTE_KEY);
  } catch (e) { /* ignore */ }
}

function readSeenSet() {
  try {
    const raw = typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(BANNER_SEEN_KEY) : null;
    const arr = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(arr) ? arr.slice(-40) : []);
  } catch (e) { return new Set(); }
}

function writeSeenSet(seenSet) {
  try {
    if (typeof sessionStorage !== 'undefined') {
      sessionStorage.setItem(BANNER_SEEN_KEY, JSON.stringify(Array.from(seenSet).slice(-40)));
    }
  } catch (e) { /* ignore */ }
}

export function initShellDragonBanner(opts) {
  const cfg = (opts && typeof opts === 'object') ? opts : {};
  const state = cfg.state || null;
  const selectCard = typeof cfg.selectCard === 'function' ? cfg.selectCard : function () {};
  const isReplay = typeof cfg.isReplay === 'function' ? cfg.isReplay : function () { return false; };
  const isOffHours = typeof cfg.isOffHours === 'function' ? cfg.isOffHours : function () { return false; };
  const fetchImpl = typeof cfg.fetchImpl === 'function' ? cfg.fetchImpl : fetch;
  const pollMs = Number(cfg.pollMs) > 0 ? Number(cfg.pollMs) : POLL_MS;
  const initDelayMs = Number(cfg.initDelayMs) >= 0 ? Number(cfg.initDelayMs) : INIT_DELAY_MS;

  const seenWaves = readSeenSet();
  let mutedUntil = readMuteUntil();
  let activeWave = null;
  let pollTimer = null;
  let initTimer = null;
  let hideTimer = null;
  let hideDeadline = 0;
  let hideRemainingMs = 0;
  let inFlight = false;
  let disabledBy404 = false;
  let destroyed = false;

  const isForeground = () => (typeof document === 'undefined' ? true : document.visibilityState === 'visible');

  function isMutedNow() {
    if (mutedUntil <= 0) return false;
    if (Date.now() >= mutedUntil) {
      mutedUntil = 0;
      writeMuteUntil(0);
      return false;
    }
    return true;
  }

  function isViewingDragonLive() {
    if (!state || !state.active || String(state.active.key || '') !== 'intraday::intraday.main') return false;
    if (typeof document === 'undefined' || typeof document.querySelector !== 'function') return false;
    const tab = document.querySelector('[data-wb-tab="penetration"][aria-selected="true"]');
    const liveBtn = document.querySelector('[data-dp-track="live"][aria-pressed="true"]');
    return Boolean(tab && liveBtn);
  }

  let bannerEl = typeof document !== 'undefined' ? document.getElementById(BANNER_ID) : null;
  if (!bannerEl && typeof document !== 'undefined' && document.body) {
    bannerEl = document.createElement('div');
    bannerEl.id = BANNER_ID;
    bannerEl.className = 'db-wrap';
    bannerEl.setAttribute('data-un', '1');
    bannerEl.setAttribute('role', 'status');
    bannerEl.setAttribute('aria-live', 'polite');
    bannerEl.hidden = true;
    document.body.appendChild(bannerEl);
  }

  function clearHideTimer() {
    if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; }
  }

  function syncVerticalOffset() {
    if (!bannerEl || typeof document === 'undefined') return;
    const nb = document.getElementById('news-live-banner');
    let offsetPx = 0;
    if (nb && !nb.hidden) {
      const h = nb.offsetHeight || (nb.getBoundingClientRect ? nb.getBoundingClientRect().height : 0) || 54;
      offsetPx = Math.ceil(h) + 8;
    }
    bannerEl.style.marginTop = offsetPx ? (offsetPx + 'px') : '';
  }

  function hideBanner() {
    clearHideTimer();
    activeWave = null;
    if (bannerEl) {
      bannerEl.hidden = true;
      bannerEl.innerHTML = '';
      bannerEl.classList.remove('is-paused');
    }
  }

  function startAutoHide(ms) {
    clearHideTimer();
    const dur = Math.max(RESUME_MIN_MS, Number(ms) || NORMAL_HIDE_MS);
    hideRemainingMs = dur;
    hideDeadline = Date.now() + dur;
    if (bannerEl) {
      bannerEl.classList.remove('is-paused');
      const bar = bannerEl.querySelector ? bannerEl.querySelector('.db-prog-bar') : null;
      if (bar && bar.style) bar.style.animationDuration = dur + 'ms';
    }
    hideTimer = setTimeout(hideBanner, dur);
  }

  function showWave(waveObj) {
    if (!bannerEl || !waveObj || destroyed) return;
    activeWave = waveObj;
    syncVerticalOffset();
    bannerEl.innerHTML = dragonBannerHtml(waveObj);
    bannerEl.hidden = false;
    startAutoHide(waveObj.isProtect ? PROTECT_HIDE_MS : NORMAL_HIDE_MS);
  }

  async function pollNow(opts = {}) {
    if (destroyed || disabledBy404 || inFlight) return null;
    if (!opts.force && (!isForeground() || isReplay() || isOffHours() || isMutedNow())) return null;
    const settings = readIntraSettings();
    if (!settings.showBanner) {
      hideBanner();
      return null;
    }
    if (!opts.force && isViewingDragonLive()) return null;

    inFlight = true;
    try {
      const res = await fetchImpl('/api/p/intraday/penetration-intraday', { headers: { Accept: 'application/json' } });
      if (res && res.status === 404) {
        disabledBy404 = true;
        return null;
      }
      if (!res || !res.ok) return null;
      const doc = await res.json();
      if (destroyed) return null;
      const waveObj = pickFreshDragonWave(doc, settings, { allowPostclose: Boolean(opts.allowPostclose) });
      if (!waveObj) return null;
      if (!opts.allowPostclose && seenWaves.has(waveObj.waveKey)) return null;
      if (!opts.allowPostclose && isViewingDragonLive()) {
        seenWaves.add(waveObj.waveKey);
        writeSeenSet(seenWaves);
        return null;
      }
      if (!opts.allowPostclose) {
        seenWaves.add(waveObj.waveKey);
        writeSeenSet(seenWaves);
      }
      showWave(waveObj);
      return waveObj;
    } catch (e) {
      return null;
    } finally {
      inFlight = false;
    }
  }

  const onBannerClick = (ev) => {
    const t = ev.target;
    const btn = t && t.closest ? t.closest('[data-db-action]') : null;
    if (!btn) return;
    const act = btn.getAttribute('data-db-action');
    if (act === 'close') {
      hideBanner();
      return;
    }
    if (act === 'mute') {
      mutedUntil = Date.now() + MUTE_DURATION_MS;
      writeMuteUntil(mutedUntil);
      hideBanner();
      return;
    }
    if (act === 'jump') {
      const idxId = btn.getAttribute('data-db-idx') || '';
      const slotIdx = Number(btn.getAttribute('data-db-slot'));
      hideBanner();
      const onIntradayCard = state && state.active && String(state.active.key || '') === 'intraday::intraday.main';
      if (onIntradayCard && typeof window !== 'undefined' && typeof CustomEvent === 'function') {
        window.dispatchEvent(new CustomEvent('panel:dp-focus', { detail: { idxId, slotIdx } }));
      } else {
        selectCard('intraday::intraday.main', { tab: 'penetration', jumpIdx: idxId, jumpSlot: slotIdx });
      }
    }
  };

  const onMouseEnter = () => {
    if (!bannerEl || bannerEl.hidden) return;
    if (hideTimer != null) {
      clearTimeout(hideTimer);
      hideTimer = null;
      hideRemainingMs = Math.max(RESUME_MIN_MS, hideDeadline - Date.now());
    }
    bannerEl.classList.add('is-paused');
  };

  const onMouseLeave = () => {
    if (!bannerEl || bannerEl.hidden || hideTimer != null) return;
    const rem = Math.max(RESUME_MIN_MS, hideRemainingMs || NORMAL_HIDE_MS);
    hideDeadline = Date.now() + rem;
    bannerEl.classList.remove('is-paused');
    hideTimer = setTimeout(hideBanner, rem);
  };

  const onSettingsChange = (ev) => {
    const detail = ev && ev.detail ? ev.detail : readIntraSettings();
    if (detail && detail.showBanner === false) hideBanner();
  };

  const onStorage = (ev) => {
    if (ev && ev.key === 'v2.dp.intraSettings') {
      const s = readIntraSettings();
      if (!s.showBanner) hideBanner();
    }
  };

  if (bannerEl) {
    bannerEl.addEventListener('click', onBannerClick);
    bannerEl.addEventListener('mouseenter', onMouseEnter);
    bannerEl.addEventListener('mouseleave', onMouseLeave);
  }
  if (typeof window !== 'undefined') {
    window.addEventListener('panel:dp-settings-change', onSettingsChange);
    window.addEventListener('storage', onStorage);
  }

  initTimer = setTimeout(() => {
    if (destroyed) return;
    pollNow();
    pollTimer = setInterval(() => { pollNow(); }, pollMs);
    if (pollTimer && typeof pollTimer.unref === 'function') pollTimer.unref();
  }, initDelayMs);
  if (initTimer && typeof initTimer.unref === 'function') initTimer.unref();

  const ctl = {
    pollNow,
    preview() { return pollNow({ force: true, allowPostclose: true }); },
    destroy() {
      destroyed = true;
      clearHideTimer();
      if (initTimer != null) { clearTimeout(initTimer); initTimer = null; }
      if (pollTimer != null) { clearInterval(pollTimer); pollTimer = null; }
      if (bannerEl) {
        bannerEl.removeEventListener('click', onBannerClick);
        bannerEl.removeEventListener('mouseenter', onMouseEnter);
        bannerEl.removeEventListener('mouseleave', onMouseLeave);
        if (bannerEl.parentNode) bannerEl.parentNode.removeChild(bannerEl);
        bannerEl = null;
      }
      if (typeof window !== 'undefined') {
        window.removeEventListener('panel:dp-settings-change', onSettingsChange);
        window.removeEventListener('storage', onStorage);
      }
    },
  };
  if (typeof window !== 'undefined') window.__v2DragonBanner = ctl;
  return ctl;
}
