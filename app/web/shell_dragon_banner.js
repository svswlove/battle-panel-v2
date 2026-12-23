// 面板 v2 壳 · 龙队盘中异动全站跨页顶部居中悬浮横幅（任意页面弹出 + 一键直达定位）
import { esc, pct, num } from './shared/format.js';
import { readIntraSettings, buildIntradayTimeline, isBannerWaveOK, INTRA_SETTINGS_KEY, INTRA_BANNER_NOTE } from './shared/dragon_penetration_intraday.js';

export const BANNER_ID = 'dragon-live-banner', BANNER_MUTE_KEY = 'v2.dp.bannerMuteUntil', BANNER_SEEN_KEY = 'v2.dp.bannerSeen', FRESH_WINDOW_MIN = 10;
const POLL_MS = 30000, INIT_DELAY_MS = 2200, PROTECT_HIDE_MS = 12000, NORMAL_HIDE_MS = 9000, RESUME_MIN_MS = 2500, MUTE_DURATION_MS = 1800000;

const hhmmToMins = (hhmm) => {
  const s = String(hhmm || '').trim();
  if (s.length < 5 || s[2] !== ':') return null;
  const h = Number(s.slice(0, 2)), m = Number(s.slice(3, 5));
  return Number.isFinite(h) && Number.isFinite(m) ? h * 60 + m : null;
};
const fmtYi = (v) => { const n = num(v); return n === null ? '—' : `${n.toFixed(1)}亿`; };
const fmtRatio = (v) => { const n = num(v); return n === null ? '—' : `${n.toFixed(1)}x`; };
const signCls = (v) => { const n = num(v); return !n ? 'db-dim' : (n > 0 ? 'db-up' : 'db-down'); };

export function pickFreshDragonWave(doc, settings, opts = {}) {
  const set = settings || readIntraSettings();
  if (!set || set.showBanner === false || !doc?.available || !doc.meta || doc.meta.sim_replay) return null;
  if (!opts.allowPostclose && !doc.meta.is_live) return null;
  const timeline = buildIntradayTimeline(doc.indices || {}, doc.order || [], doc.times || [], set);
  if (!timeline.length) return null;
  const latestT = timeline[0].t, asofMins = hhmmToMins(doc.meta.asof), latestMins = hhmmToMins(latestT);
  if (!opts.allowPostclose && asofMins !== null && latestMins !== null && (asofMins - latestMins < 0 || asofMins - latestMins > FRESH_WINDOW_MIN)) return null;
  const slotEvents = timeline.filter((ev) => ev.t === latestT), wave = slotEvents.slice(0, 3);
  if (!wave.length || !isBannerWaveOK(slotEvents)) return null;
  const dateStr = String(doc.meta.date || '');
  return { waveKey: `${dateStr}|${latestT}|${wave.map((e) => e.index_id).slice().sort().join(',')}`, date: dateStr, latestT, isProtect: wave.some((e) => e.isProtect), badgeText: slotEvents.length >= 2 ? `龙队 ${slotEvents.length}指齐放量` : `龙队 ${wave[0].tag || '脉冲放量'}`, lead: wave[0], wave };
}

export function dragonBannerHtml(waveObj) {
  if (!waveObj?.wave?.length) return '';
  const isP = Boolean(waveObj.isProtect), lead = waveObj.lead || waveObj.wave[0];
  const chips = waveObj.wave.map((ev) => `<span class="db-chip"><b>${esc(ev.short_name)}</b><span>${esc(fmtRatio(ev.ratio))}(${esc(fmtYi(ev.amt_yi))})</span><span class="${signCls(ev.idx_pct)}">${esc(pct(ev.idx_pct, 2))}</span></span>`).join('<span class="db-dim">·</span>');
  const jAttr = `data-db-action="jump" data-db-idx="${esc(lead.index_id)}" data-db-slot="${esc(String(lead.slotIdx ?? 0))}"`;
  return `<div class="db-bar${isP ? ' is-protect' : ''}" title="${esc(INTRA_BANNER_NOTE)}"><div class="db-meta"><span class="db-icon" aria-hidden="true">⚡</span><span class="db-badge${isP ? ' is-protect' : ''}">${esc(waveObj.badgeText)}</span><span class="db-time">${esc(waveObj.latestT)}</span></div><button type="button" class="db-main" ${jAttr} title="点击直达「龙队穿透」并定位到该异动时刻">${chips}</button><div class="db-ops"><button type="button" class="db-act is-primary" ${jAttr}>查看</button><button type="button" class="db-act" data-db-action="mute" title="30 分钟内不再弹出跨页龙队横幅">静音30分</button><button type="button" class="db-icon-btn" data-db-action="close" aria-label="关闭">×</button></div><div class="db-prog" aria-hidden="true"><div class="db-prog-bar"></div></div></div>`;
}

const readMuteUntil = () => { try { const v = Number(localStorage.getItem(BANNER_MUTE_KEY) || 0); return Number.isFinite(v) ? v : 0; } catch { return 0; } };
const writeMuteUntil = (ts) => { try { if (ts > 0) localStorage.setItem(BANNER_MUTE_KEY, String(ts)); else localStorage.removeItem(BANNER_MUTE_KEY); } catch {} };
const readSeenSet = () => { try { const a = JSON.parse((typeof sessionStorage !== 'undefined' && sessionStorage.getItem(BANNER_SEEN_KEY)) || '[]'); return new Set(Array.isArray(a) ? a.slice(-40) : []); } catch { return new Set(); } };
const writeSeenSet = (s) => { try { if (typeof sessionStorage !== 'undefined') sessionStorage.setItem(BANNER_SEEN_KEY, JSON.stringify([...s].slice(-40))); } catch {} };

export function initShellDragonBanner(opts) {
  const cfg = opts && typeof opts === 'object' ? opts : {}, state = cfg.state || null;
  const selectCard = typeof cfg.selectCard === 'function' ? cfg.selectCard : () => {};
  const isReplay = typeof cfg.isReplay === 'function' ? cfg.isReplay : () => false;
  const isOffHours = typeof cfg.isOffHours === 'function' ? cfg.isOffHours : () => false;
  const fetchImpl = typeof cfg.fetchImpl === 'function' ? cfg.fetchImpl : fetch;
  const pollMs = Number(cfg.pollMs) > 0 ? Number(cfg.pollMs) : POLL_MS, initDelayMs = Number(cfg.initDelayMs) >= 0 ? Number(cfg.initDelayMs) : INIT_DELAY_MS;
  const seenWaves = readSeenSet();
  let mutedUntil = readMuteUntil(), pollTimer = null, initTimer = null, hideTimer = null, hideDeadline = 0, hideRemainingMs = 0, inFlight = false, disabledBy404 = false, destroyed = false;

  const isForeground = () => (typeof document === 'undefined' ? true : document.visibilityState === 'visible');
  const isMutedNow = () => { if (mutedUntil <= 0) return false; if (Date.now() >= mutedUntil) { mutedUntil = 0; writeMuteUntil(0); return false; } return true; };
  const isViewingDragonLive = () => String(state?.active?.key || '') === 'intraday::intraday.main' && typeof document?.querySelector === 'function' && Boolean(document.querySelector('[data-wb-tab="penetration"][aria-selected="true"]') && document.querySelector('[data-dp-track="live"][aria-pressed="true"]'));

  let bannerEl = typeof document !== 'undefined' ? document.getElementById(BANNER_ID) : null;
  if (!bannerEl && typeof document !== 'undefined' && document.body) {
    bannerEl = Object.assign(document.createElement('div'), { id: BANNER_ID, className: 'db-wrap', hidden: true });
    bannerEl.setAttribute('data-un', '1'); bannerEl.setAttribute('role', 'status'); bannerEl.setAttribute('aria-live', 'polite');
    document.body.appendChild(bannerEl);
  }
  const clearHideTimer = () => { if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; } };
  const syncVerticalOffset = () => {
    if (!bannerEl || typeof document === 'undefined') return;
    const nb = document.getElementById('news-live-banner');
    const offsetPx = nb && !nb.hidden ? (Math.ceil(nb.offsetHeight || nb.getBoundingClientRect?.().height || 54) + 8) : 0;
    bannerEl.style.marginTop = offsetPx ? `${offsetPx}px` : '';
  };
  const hideBanner = () => { clearHideTimer(); if (bannerEl) { bannerEl.hidden = true; bannerEl.innerHTML = ''; bannerEl.classList.remove('is-paused'); } };
  const startAutoHide = (ms) => {
    clearHideTimer();
    const dur = Math.max(RESUME_MIN_MS, Number(ms) || NORMAL_HIDE_MS);
    hideRemainingMs = dur; hideDeadline = Date.now() + dur;
    if (bannerEl) { bannerEl.classList.remove('is-paused'); const bar = bannerEl.querySelector?.('.db-prog-bar'); if (bar?.style) bar.style.animationDuration = `${dur}ms`; }
    hideTimer = setTimeout(hideBanner, dur);
  };
  const showWave = (waveObj) => { if (!bannerEl || !waveObj || destroyed) return; syncVerticalOffset(); bannerEl.innerHTML = dragonBannerHtml(waveObj); bannerEl.hidden = false; startAutoHide(waveObj.isProtect ? PROTECT_HIDE_MS : NORMAL_HIDE_MS); };

  async function pollNow(o = {}) {
    if (destroyed || disabledBy404 || inFlight) return null;
    if (!o.force && (!isForeground() || isReplay() || isOffHours() || isMutedNow())) return null;
    const settings = readIntraSettings();
    if (!settings.showBanner) { hideBanner(); return null; }
    if (!o.force && isViewingDragonLive()) return null;
    inFlight = true;
    try {
      const res = await fetchImpl('/api/p/intraday/penetration-intraday', { headers: { Accept: 'application/json' } });
      if (res?.status === 404) { disabledBy404 = true; return null; }
      if (!res?.ok) return null;
      const doc = await res.json();
      if (destroyed) return null;
      const waveObj = pickFreshDragonWave(doc, settings, { allowPostclose: Boolean(o.allowPostclose) });
      if (!waveObj || (!o.allowPostclose && seenWaves.has(waveObj.waveKey))) return null;
      if (!o.allowPostclose) { seenWaves.add(waveObj.waveKey); writeSeenSet(seenWaves); }
      if (!o.allowPostclose && isViewingDragonLive()) return null;
      showWave(waveObj); return waveObj;
    } catch { return null; } finally { inFlight = false; }
  }
  const onBannerClick = (ev) => {
    const btn = ev.target?.closest?.('[data-db-action]');
    if (!btn) return;
    const act = btn.getAttribute('data-db-action');
    if (act === 'close') return hideBanner();
    if (act === 'mute') { mutedUntil = Date.now() + MUTE_DURATION_MS; writeMuteUntil(mutedUntil); return hideBanner(); }
    if (act === 'jump') {
      const idxId = btn.getAttribute('data-db-idx') || '', slotIdx = Number(btn.getAttribute('data-db-slot'));
      hideBanner();
      if (String(state?.active?.key || '') === 'intraday::intraday.main' && typeof window !== 'undefined' && typeof CustomEvent === 'function') window.dispatchEvent(new CustomEvent('panel:dp-focus', { detail: { idxId, slotIdx } }));
      else selectCard('intraday::intraday.main', { tab: 'penetration', jumpIdx: idxId, jumpSlot: slotIdx });
    }
  };
  const onMouseEnter = () => { if (!bannerEl || bannerEl.hidden) return; if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null; hideRemainingMs = Math.max(RESUME_MIN_MS, hideDeadline - Date.now()); } bannerEl.classList.add('is-paused'); };
  const onMouseLeave = () => { if (!bannerEl || bannerEl.hidden || hideTimer != null) return; const rem = Math.max(RESUME_MIN_MS, hideRemainingMs || NORMAL_HIDE_MS); hideDeadline = Date.now() + rem; bannerEl.classList.remove('is-paused'); hideTimer = setTimeout(hideBanner, rem); };
  const onSettingsChange = (ev) => { if ((ev?.detail || readIntraSettings())?.showBanner === false) hideBanner(); };
  const onStorage = (ev) => { if (ev?.key === INTRA_SETTINGS_KEY && !readIntraSettings().showBanner) hideBanner(); };
  if (bannerEl) { bannerEl.addEventListener('click', onBannerClick); bannerEl.addEventListener('mouseenter', onMouseEnter); bannerEl.addEventListener('mouseleave', onMouseLeave); }
  if (typeof window !== 'undefined') { window.addEventListener('panel:dp-settings-change', onSettingsChange); window.addEventListener('storage', onStorage); }
  initTimer = setTimeout(() => { if (!destroyed) { pollNow(); pollTimer = setInterval(() => pollNow(), pollMs); pollTimer?.unref?.(); } }, initDelayMs);
  initTimer?.unref?.();

  const ctl = {
    pollNow, preview: () => pollNow({ force: true, allowPostclose: true }),
    destroy() {
      destroyed = true; clearHideTimer();
      if (initTimer != null) { clearTimeout(initTimer); initTimer = null; }
      if (pollTimer != null) { clearInterval(pollTimer); pollTimer = null; }
      if (bannerEl) { bannerEl.removeEventListener('click', onBannerClick); bannerEl.removeEventListener('mouseenter', onMouseEnter); bannerEl.removeEventListener('mouseleave', onMouseLeave); bannerEl.remove(); bannerEl = null; }
      if (typeof window !== 'undefined') { window.removeEventListener('panel:dp-settings-change', onSettingsChange); window.removeEventListener('storage', onStorage); }
    },
  };
  if (typeof window !== 'undefined') window.__v2DragonBanner = ctl;
  return ctl;
}
