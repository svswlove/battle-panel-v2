// 作战面板 v2 开源主题包引擎（纯 ESM，零裸色值）
import { buildDerivedCss } from './derive.js';

const FALLBACK_PACKS = [
  { id: 'dark', name: '琉璃暗夜', base: 'dark', builtin: true, source: 'repo', removable: false, preset: 'obsidian', badge: '主力深色', fxLabel: '星尘 · 冰蓝波纹', description: '深黑曜石底、顶部冷蓝氛围光与 1px 顶高光线', fxUrl: '/themes/dark/fx.js' },
  { id: 'light', name: '晴雪丝绸', base: 'light', builtin: true, source: 'repo', removable: false, preset: 'silk', badge: '通透浅色', fxLabel: '柔光呼吸 · 水波涟漪', description: '清透瓷白表面、极细银灰描边与双层水波涟漪', fxUrl: '/themes/light/fx.js' },
  { id: 'eyecare', name: '松烟暖纸', base: 'light', builtin: true, source: 'repo', removable: false, preset: 'paper', badge: '低蓝光护眼', fxLabel: '静谧微墨晕', description: '低蓝光温润宣纸底色与克制淡墨圈，久盯不累眼', fxUrl: '/themes/eyecare/fx.js' },
];
const SLUG_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/;

export function createThemeEngine({ shellFx, onPacksLoaded, onNotice } = {}) {
  let packs = FALLBACK_PACKS.slice(), invalidPacks = [], activeId = null, pendingId = null;
  let catalogLoaded = false, lastCatalogOk = false, seq = 0;

  const byId = (id) => packs.find((p) => p.id === id) || null;
  const notify = (msg) => { if (typeof onNotice === 'function' && msg) { try { onNotice(msg); } catch {} } };

  function ensureDerivedStyle(pack) {
    if (typeof document === 'undefined' || !document.head) return;
    document.head.querySelectorAll('style[data-theme-pack-derived]').forEach((n) => { if (n.dataset.themePackDerived !== pack.id) n.remove(); });
    if (pack.builtin || !pack.colors) return;
    const css = buildDerivedCss(pack);
    if (!css) return;
    let el = document.head.querySelector(`style[data-theme-pack-derived="${pack.id}"]`);
    if (!el) { el = document.createElement('style'); el.dataset.themePackDerived = pack.id; document.head.appendChild(el); }
    el.textContent = css;
  }

  function ensureTokensLink(pack) {
    if (typeof document === 'undefined' || !document.head) return Promise.resolve();
    document.head.querySelectorAll('link[data-theme-pack]').forEach((n) => { if (n.dataset.themePack !== pack.id) n.remove(); });
    if (!pack.tokensUrl || pack.builtin) return Promise.resolve();
    const existing = document.head.querySelector(`link[data-theme-pack="${pack.id}"]`);
    if (existing?.getAttribute('href') === pack.tokensUrl && existing.sheet) return Promise.resolve();
    existing?.remove();
    return new Promise((resolve) => {
      let done = false;
      const finish = () => { if (!done) { done = true; resolve(); } };
      const timer = setTimeout(finish, 2500);
      const el = Object.assign(document.createElement('link'), { rel: 'stylesheet', href: pack.tokensUrl });
      el.dataset.themePack = pack.id;
      el.addEventListener('load', () => { clearTimeout(timer); finish(); }, { once: true });
      el.addEventListener('error', () => { clearTimeout(timer); notify(`主题「${pack.name}」样式表加载失败，已使用派生基础色`); finish(); }, { once: true });
      document.head.appendChild(el);
    });
  }

  async function loadCatalog() {
    if (typeof fetch !== 'function') { lastCatalogOk = false; return packs.slice(); }
    let ok = false;
    try {
      const res = await fetch('/api/themes', { cache: 'no-cache' });
      const data = res?.ok ? await res.json() : null;
      if (data && data.ok !== false) {
        const valid = (Array.isArray(data.themes) ? data.themes : []).filter((p) => p && typeof p.id === 'string' && SLUG_RE.test(p.id));
        if (valid.length) { packs = valid; invalidPacks = Array.isArray(data.invalid) ? data.invalid : []; catalogLoaded = ok = true; }
      }
    } catch {}
    lastCatalogOk = ok;
    onPacksLoaded?.(packs.slice(), invalidPacks.slice(), { loaded: catalogLoaded, ok });
    return packs.slice();
  }

  async function activate(rawId, { allowFallback } = {}) {
    const id = String(rawId || '').trim().toLowerCase(), matched = byId(id);
    const canFallback = typeof allowFallback === 'boolean' ? allowFallback : catalogLoaded;
    if (!matched && !canFallback) { if (id && SLUG_RE.test(id)) pendingId = id; return null; }
    const pack = matched || byId('dark') || packs[0];
    if (!pack) return null;
    const mySeq = ++seq, base = pack.base === 'light' ? 'light' : 'dark';
    activeId = pack.id; pendingId = null;

    ensureDerivedStyle(pack);
    await ensureTokensLink(pack);
    if (mySeq !== seq) return pack;

    if (typeof document !== 'undefined' && document.documentElement) {
      const root = document.documentElement;
      const setAttr = (k, v) => { const s = v ? String(v).trim() : ''; if (s) root.setAttribute(k, s); else root.removeAttribute(k); };
      root.setAttribute('data-theme', pack.id); root.setAttribute('data-theme-base', base);
      setAttr('data-theme-preset', pack.preset); setAttr('data-quadrant-fx', pack.ui?.quadrantFx);
      setAttr('data-page-transition', pack.motion?.pageTransition); setAttr('data-cursor-fx', pack.motion?.cursorFx);
      setAttr('data-kline-cloud', pack.kline?.trends?.cloud); setAttr('data-kline-cloud-motion', pack.kline?.trends?.cloudMotion);
      setAttr('data-kline-bg', pack.kline?.canvas?.bg);
    }

    if (typeof shellFx?.setPackDriver === 'function') {
      if (pack.fxUrl) {
        try {
          const mod = await import(pack.fxUrl);
          if (mySeq !== seq) return pack;
          if (typeof mod.createThemeFx === 'function') {
            shellFx.setPackDriver(mod.createThemeFx, (errMsg) => notify(`主题「${pack.name}」特效异常已自动降级：${errMsg}`));
            if (pack.motion?.pageTransition === 'starfield-warp') shellFx.triggerPageEnter?.();
          } else { shellFx.setPackDriver(null); notify(`主题「${pack.name}」缺少 createThemeFx，已退回默认动效`); }
        } catch {
          if (mySeq === seq) { shellFx.setPackDriver(null); notify(`主题「${pack.name}」特效脚本加载失败，已退回默认动效`); }
        }
      } else shellFx.setPackDriver(null);
    }
    if (typeof document !== 'undefined') { try { document.dispatchEvent(new CustomEvent('panel:theme-change', { detail: { id: pack.id, base, pack } })); } catch {} }
    return pack;
  }

  async function importZip(file, { allowJs = false } = {}) {
    if (typeof fetch !== 'function' || !file) return { ok: false, detail: '当前环境不支持文件导入' };
    const res = await fetch('/api/themes/import' + (allowJs ? '?allow_js=1' : ''), {
      method: 'POST', headers: { 'Content-Type': 'application/zip', 'X-Theme-Filename': encodeURIComponent(file.name || 'theme.zip') }, body: file,
    });
    let data = null;
    try { data = await res.json(); } catch { data = { ok: false, detail: '服务器返回非 JSON 响应' }; }
    if (!res.ok && data && data.ok !== false) data.ok = false;
    if (data?.ok) await loadCatalog();
    return data || { ok: false, detail: '导入失败' };
  }

  async function removePack(packId) {
    if (typeof fetch !== 'function') return { ok: false, detail: '当前环境不支持移除主题' };
    const res = await fetch('/api/themes/' + encodeURIComponent(String(packId || '')), { method: 'DELETE' });
    let data = null;
    try { data = await res.json(); } catch { data = { ok: false, detail: '服务器返回异常' }; }
    if (data?.ok) await loadCatalog();
    return data || { ok: false, detail: '移除失败' };
  }

  const engine = {
    getPacks: () => packs.slice(), getInvalidPacks: () => invalidPacks.slice(), getPack: byId,
    getActiveId: () => activeId, getPendingId: () => pendingId,
    isCatalogLoaded: () => catalogLoaded, wasLastCatalogOk: () => lastCatalogOk,
    getActiveTheme: () => byId(activeId) || (pendingId ? { id: pendingId, base: (typeof document !== 'undefined' && document.documentElement?.getAttribute('data-theme-base') === 'light') ? 'light' : 'dark', kline: {} } : (byId('dark') || packs[0] || null)),
    getActiveKlinePreset: () => { const cur = byId(activeId); return (cur?.kline && typeof cur.kline === 'object') ? cur.kline : {}; },
    loadCatalog, activate, importZip, removePack,
  };
  if (typeof window !== 'undefined') window.__PANEL_THEME_ENGINE = engine;
  return engine;
}
