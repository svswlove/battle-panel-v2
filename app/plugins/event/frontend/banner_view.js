// 事件工作台 · Tab 1「今日快讯」实时横幅设置按钮与浮层（纯渲染与事件桥，import 期零 DOM 副作用，零 fetch）。

import { esc } from './helpers.js';

const LS_NEWS_PREFS = 'panel_news_banner_prefs_v1';
const LS_GLOBAL_PREFS = 'panel_global_alert_prefs_v1';
const LS_MUTE_UNTIL = 'panel_news_banner_mute_until_v1';

export const BANNER_SCOPES = Object.freeze([
  { id: 'off', label: '关闭' },
  { id: 'mine', label: '仅我的票' },
  { id: 's', label: '仅 S 必看' },
  { id: 'sa', label: 'S+A 重点 (推荐)' },
]);

export const BANNER_SHORT = Object.freeze({
  off: '关',
  mine: '我的票',
  s: '仅 S',
  sa: 'S+A',
});

function normScope(raw) {
  const s = String(raw || '').trim().toLowerCase();
  return Object.prototype.hasOwnProperty.call(BANNER_SHORT, s) ? s : 'sa';
}

function readJsonLs(key) {
  try {
    if (typeof localStorage === 'undefined') return null;
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}

function writeNewsScopeLs(scope) {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(LS_NEWS_PREFS, JSON.stringify({ scope: normScope(scope) }));
    }
  } catch { /* 忽略 */ }
}

export function readBannerSnapshot(detail) {
  if (detail && typeof detail === 'object') {
    const g = (detail.global && typeof detail.global === 'object') ? detail.global : {};
    return {
      scope: normScope(detail.scope),
      muted: Boolean(detail.muted),
      mutedUntil: Number(detail.mutedUntil) || 0,
      global: {
        foregroundOnly: Boolean(g.foregroundOnly),
        sound: Boolean(g.sound),
        desktopNotify: Boolean(g.desktopNotify),
        desktopPermission: String(g.desktopPermission || 'default'),
      },
    };
  }

  const bridge = (typeof window !== 'undefined' && window.__v2AlertPrefs) ? window.__v2AlertPrefs : null;
  if (bridge && typeof bridge.getNewsBanner === 'function' && typeof bridge.getGlobal === 'function') {
    const nb = bridge.getNewsBanner() || {};
    const gl = bridge.getGlobal() || {};
    return {
      scope: normScope(nb.scope),
      muted: Boolean(nb.muted),
      mutedUntil: Number(nb.mutedUntil) || 0,
      global: {
        foregroundOnly: Boolean(gl.foregroundOnly),
        sound: Boolean(gl.sound),
        desktopNotify: Boolean(gl.desktopNotify),
        desktopPermission: String(gl.desktopPermission || 'default'),
      },
    };
  }

  const savedNews = readJsonLs(LS_NEWS_PREFS) || {};
  const savedGlobal = readJsonLs(LS_GLOBAL_PREFS) || savedNews || {};
  let muteTs = 0;
  try {
    if (typeof localStorage !== 'undefined') muteTs = Number(localStorage.getItem(LS_MUTE_UNTIL) || 0) || 0;
  } catch { muteTs = 0; }
  return {
    scope: normScope(savedNews.scope),
    muted: muteTs > Date.now(),
    mutedUntil: muteTs,
    global: {
      foregroundOnly: Boolean(savedGlobal.foregroundOnly),
      sound: Boolean(savedGlobal.sound),
      desktopNotify: Boolean(savedGlobal.desktopNotify),
      desktopPermission: 'default',
    },
  };
}

export function newsBannerButtonHtml(bannerState) {
  const st = bannerState && typeof bannerState === 'object' ? bannerState : { scope: 'sa', muted: false, open: false };
  const scope = normScope(st.scope);
  const muted = Boolean(st.muted);
  const open = Boolean(st.open);
  const active = scope !== 'off' && !muted;
  const label = muted ? '横幅：静音中' : ('横幅：' + (BANNER_SHORT[scope] || 'S+A'));
  const tip = muted
    ? '快讯实时横幅当前静音中，点击可恢复或调整弹出范围'
    : (scope === 'off' ? '快讯实时横幅已关闭，点击可重新开启' : ('快讯实时横幅已开启（' + BANNER_SHORT[scope] + '），点击调整范围或预览'));

  return '<button type="button" class="ev-btn ev-nb-btn'
    + (active ? ' is-on' : '') + (muted ? ' is-warn' : '') + (open ? ' is-open' : '')
    + '" data-nb-ev="toggle-pop" aria-haspopup="dialog" aria-expanded="'
    + (open ? 'true' : 'false') + '" title="' + esc(tip) + '">'
    + '<span>' + esc(label) + '</span><span class="ev-sched-gear" aria-hidden="true">⚙</span></button>';
}

export function newsBannerPopoverHtml(bannerState) {
  const st = bannerState && typeof bannerState === 'object' ? bannerState : null;
  if (!st || !st.open) return '';
  const scope = normScope(st.scope);
  const muted = Boolean(st.muted);
  const gl = (st.global && typeof st.global === 'object') ? st.global : {};
  const statusTag = muted ? '静音中' : (scope === 'off' ? '已关闭' : ('已开启 · ' + BANNER_SHORT[scope]));

  const chips = BANNER_SCOPES.map((item) => {
    const on = item.id === scope;
    return '<button type="button" class="ev-sched-chip' + (on ? ' is-active' : '')
      + '" data-nb-ev-scope="' + esc(item.id) + '" aria-pressed="' + (on ? 'true' : 'false') + '">'
      + esc(item.label) + '</button>';
  }).join('');

  const deskOn = Boolean(gl.desktopNotify) && gl.desktopPermission !== 'denied' && gl.desktopPermission !== 'unsupported';
  const globalSummary = '全局提示：仅前台 ' + (gl.foregroundOnly ? '开' : '关')
    + ' · 提示音 ' + (gl.sound ? '开' : '关')
    + ' · 桌面通知 ' + (deskOn ? '开' : '关');

  return '<div class="ev-sched-pop ev-nb-pop" role="dialog" aria-label="快讯横幅设置">'
    + '<div class="ev-sched-hd">'
    + '  <div class="ev-sched-title">快讯实时横幅设置</div>'
    + '  <span class="ev-sched-phase">' + esc(statusTag) + '</span>'
    + '  <button type="button" class="ev-sched-x" data-nb-ev="close" aria-label="关闭设置">×</button>'
    + '</div>'
    + '<div class="ev-sched-sec">'
    + '  <div class="ev-sched-sec-hd"><span>弹出范围</span><small>B/C 级低噪永不弹横幅</small></div>'
    + '  <div class="ev-sched-presets">' + chips + '</div>'
    + '</div>'
    + '<div class="ev-nb-ops">'
    + '  <button type="button" class="ev-btn is-primary" data-nb-ev="preview">🔔 预览横幅</button>'
    + (muted
      ? '  <button type="button" class="ev-btn" data-nb-ev="unmute">🔊 取消静音</button>'
      : (scope !== 'off' ? '  <button type="button" class="ev-btn" data-nb-ev="mute">🔇 静音 30 分钟</button>' : ''))
    + '</div>'
    + '<div class="ev-nb-global">'
    + '  <span>' + esc(globalSummary) + '</span>'
    + '  <button type="button" class="ev-btn" data-nb-ev="open-global">全局提示设置 ⚙</button>'
    + '</div>'
    + '</div>';
}

function dispatchDoc(type, detail) {
  if (typeof CustomEvent !== 'function' || typeof document === 'undefined' || typeof document.dispatchEvent !== 'function') return;
  try { document.dispatchEvent(new CustomEvent(type, { detail })); } catch { /* 忽略 */ }
}

export function createBannerSettingsController({ S, renderTop, renderPop, closeOther }) {
  const sync = (detail) => {
    const snap = readBannerSnapshot(detail);
    S.banner = Object.assign({}, S.banner, snap);
    renderTop();
    renderPop();
  };

  const close = () => {
    if (!S.banner || !S.banner.open) return;
    S.banner.open = false;
    renderTop();
    renderPop();
  };

  const open = () => {
    if (typeof closeOther === 'function') closeOther();
    S.banner = Object.assign({}, readBannerSnapshot(), { open: true });
    renderTop();
    renderPop();
  };

  const handleClick = (t) => {
    const scopeEl = t.closest('[data-nb-ev-scope]');
    if (scopeEl) {
      const next = normScope(scopeEl.getAttribute('data-nb-ev-scope'));
      S.banner.scope = next;
      writeNewsScopeLs(next);
      dispatchDoc('panel:news-banner-config', { scope: next });
      renderTop();
      renderPop();
      return true;
    }
    const actEl = t.closest('[data-nb-ev]');
    if (!actEl) return false;
    const act = actEl.getAttribute('data-nb-ev');
    if (act === 'toggle-pop') {
      if (S.banner.open) close();
      else open();
    } else if (act === 'close') {
      close();
    } else if (act === 'preview') {
      dispatchDoc('panel:news-banner-config', { action: 'preview' });
    } else if (act === 'mute') {
      S.banner.muted = true;
      dispatchDoc('panel:news-banner-config', { action: 'mute' });
      renderTop();
      renderPop();
    } else if (act === 'unmute') {
      S.banner.muted = false;
      dispatchDoc('panel:news-banner-config', { action: 'unmute' });
      renderTop();
      renderPop();
    } else if (act === 'open-global') {
      close();
      dispatchDoc('panel:open-global-alert-settings', {});
    }
    return true;
  };

  return { sync, open, close, handleClick };
}
