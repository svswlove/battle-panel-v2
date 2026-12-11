// 作战面板 v2 开源主题包引擎（纯 ESM，零裸色值）
// 职责：拉取 /api/themes 清单（离线回退内置三套），按需注入社区 tokens.css，
// 热插拔对应 packs/<id>/fx.js 驱动，并维护 data-theme / data-theme-base 与广播事件。

const FALLBACK_PACKS = [
  {
    id: 'dark', name: '琉璃暗夜', base: 'dark', builtin: true,
    badge: '主力深色', fxLabel: '星尘 · 冰蓝波纹',
    description: '深黑曜石底、顶部冷蓝氛围光与 1px 顶高光线',
    fxUrl: '/static/themes/packs/dark/fx.js',
  },
  {
    id: 'light', name: '晴雪丝绸', base: 'light', builtin: true,
    badge: '通透浅色', fxLabel: '柔光呼吸 · 水波涟漪',
    description: '清透瓷白表面、极细银灰描边与双层水波涟漪',
    fxUrl: '/static/themes/packs/light/fx.js',
  },
  {
    id: 'eyecare', name: '松烟暖纸', base: 'light', builtin: true,
    badge: '低蓝光护眼', fxLabel: '静谧微墨晕',
    description: '低蓝光温润宣纸底色与克制淡墨圈，久盯不累眼',
    fxUrl: '/static/themes/packs/eyecare/fx.js',
  },
];

const SLUG_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/;

export function createThemeEngine({ shellFx, onPacksLoaded } = {}) {
  let packs = FALLBACK_PACKS.slice();
  let activeId = null;
  let seq = 0;

  const byId = (id) => packs.find((p) => p.id === id) || null;

  function ensureTokensLink(pack) {
    if (typeof document === 'undefined' || !document.head) return;
    const links = document.head.querySelectorAll('link[data-theme-pack]');
    for (const lnk of links) {
      if (lnk.dataset.themePack !== pack.id) lnk.remove();
    }
    if (!pack.tokensUrl || pack.builtin) return;
    const existing = document.head.querySelector('link[data-theme-pack="' + pack.id + '"]');
    if (existing) return;
    const el = document.createElement('link');
    el.rel = 'stylesheet';
    el.href = pack.tokensUrl;
    el.dataset.themePack = pack.id;
    document.head.appendChild(el);
  }

  async function loadCatalog() {
    if (typeof fetch !== 'function') return packs.slice();
    try {
      const res = await fetch('/api/themes', { cache: 'no-cache' });
      if (!res.ok) return packs.slice();
      const data = await res.json();
      const list = Array.isArray(data && data.themes) ? data.themes : [];
      const valid = list.filter((p) => p && typeof p.id === 'string' && SLUG_RE.test(p.id));
      if (valid.length) packs = valid;
    } catch (err) { /* 离线或测试环境：回退内置三套 */ }
    if (typeof onPacksLoaded === 'function') onPacksLoaded(packs.slice());
    return packs.slice();
  }

  async function activate(rawId) {
    const id = String(rawId || '').trim().toLowerCase();
    const pack = byId(id) || byId('dark') || packs[0];
    if (!pack) return null;
    const mySeq = ++seq;
    activeId = pack.id;
    const base = pack.base === 'light' ? 'light' : 'dark';

    ensureTokensLink(pack);
    if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.setAttribute('data-theme', pack.id);
      document.documentElement.setAttribute('data-theme-base', base);
    }

    if (shellFx && typeof shellFx.setPackDriver === 'function') {
      if (pack.fxUrl) {
        try {
          const mod = await import(pack.fxUrl);
          if (mySeq !== seq) return pack;
          shellFx.setPackDriver(typeof mod.createThemeFx === 'function' ? mod.createThemeFx : null);
        } catch (err) {
          if (mySeq === seq) shellFx.setPackDriver(null);
        }
      } else {
        shellFx.setPackDriver(null);
      }
    }

    if (typeof document !== 'undefined') {
      try {
        document.dispatchEvent(new CustomEvent('panel:theme-change', { detail: { id: pack.id, base, pack } }));
      } catch (err) { /* 忽略非 DOM 环境 */ }
    }
    return pack;
  }

  const engine = {
    getPacks: () => packs.slice(),
    getPack: (id) => byId(id),
    getActiveId: () => activeId,
    loadCatalog,
    activate,
  };
  if (typeof window !== 'undefined') window.__PANEL_THEME_ENGINE = engine;
  return engine;
}
