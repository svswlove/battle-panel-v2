// 全站共享主题订阅助手（挂于 /web/shared/theme.js，零裸色值）
// 供所有新建业务插件及含 Canvas/图表的插件统一订阅主题切换与读取语义色板。

export function getActiveTheme() {
  if (typeof window !== 'undefined' && window.__PANEL_THEME_ENGINE && typeof window.__PANEL_THEME_ENGINE.getActiveTheme === 'function') {
    return window.__PANEL_THEME_ENGINE.getActiveTheme();
  }
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const id = (root && root.getAttribute('data-theme')) || 'dark';
  const base = (root && root.getAttribute('data-theme-base')) || (id === 'light' || id === 'eyecare' ? 'light' : 'dark');
  return { id, base, kline: {} };
}

export function readThemePalette(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  const root = d && d.documentElement;
  if (!root || typeof getComputedStyle !== 'function') return {};
  const cs = getComputedStyle(root);
  const read = (k) => String(cs.getPropertyValue(k) || '').trim();
  const base = read('--bg') ? (root.getAttribute('data-theme-base') || 'dark') : 'dark';
  return {
    base,
    isDark: base !== 'light',
    bg: read('--bg'),
    card: read('--card'),
    card2: read('--card2'),
    fg: read('--fg'),
    fgStrong: read('--fg-strong'),
    dim: read('--dim'),
    line: read('--line'),
    lineSoft: read('--line-soft'),
    accent: read('--accent'),
    up: read('--up'),
    down: read('--down'),
    warn: read('--warn'),
    danger: read('--danger'),
  };
}

export function subscribeTheme(cb) {
  if (typeof cb !== 'function' || typeof document === 'undefined') return () => {};
  const handler = (ev) => {
    const detail = (ev && ev.detail) || getActiveTheme();
    try { cb(detail, readThemePalette()); } catch (err) { /* ignore */ }
  };
  document.addEventListener('panel:theme-change', handler);
  let closed = false;
  return () => {
    if (closed) return;
    closed = true;
    document.removeEventListener('panel:theme-change', handler);
  };
}
