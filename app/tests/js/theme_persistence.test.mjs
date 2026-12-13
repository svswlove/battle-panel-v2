import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { createThemeEngine } from '../../web/themes/engine.js';
import {
  THEME_META_KEY,
  normalizeTheme,
  readPersistedTheme,
  readThemeMeta,
  writeThemeMeta,
  inferThemeBase,
  buildThemeSel,
  applyTheme,
  createThemeStudio,
} from '../../web/shell_theme.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = dirname(dirname(dirname(HERE)));
const SHELL_HTML_PATH = join(ROOT, 'app', 'web', 'shell.html');

function makeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  const writes = [];
  return {
    writes,
    getItem(k) { return map.has(k) ? map.get(k) : null; },
    setItem(k, v) { const s = String(v); map.set(k, s); writes.push({ op: 'set', key: k, value: s }); },
    removeItem(k) { map.delete(k); writes.push({ op: 'remove', key: k }); },
    snapshot() { return Object.fromEntries(map.entries()); },
  };
}

function camelToDataAttr(prop) {
  return 'data-' + prop.replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
}

function dataAttrToCamel(attr) {
  return attr.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
}

function makeElement(tagName, ownerDoc) {
  const attrs = new Map();
  const classes = new Set();
  const listeners = new Map();
  const children = [];
  const el = {
    tagName: tagName.toUpperCase(),
    parentNode: null,
    children,
    style: {},
    hidden: false,
    disabled: false,
    value: '',
    title: '',
    type: '',
    rel: '',
    href: '',
    sheet: null,
    onclick: null,
    _textContent: '',
    get textContent() { return el._textContent; },
    set textContent(v) {
      el._textContent = String(v == null ? '' : v);
      if (el._textContent === '') {
        for (const c of children) c.parentNode = null;
        children.length = 0;
      }
    },
    classList: {
      add(...xs) { for (const x of xs) if (x) classes.add(x); },
      remove(...xs) { for (const x of xs) classes.delete(x); },
      toggle(x, force) {
        if (force === undefined) {
          if (classes.has(x)) { classes.delete(x); return false; }
          classes.add(x); return true;
        }
        if (force) classes.add(x); else classes.delete(x);
        return !!force;
      },
      contains(x) { return classes.has(x); },
    },
    dataset: new Proxy({}, {
      get(_, prop) { return attrs.get(camelToDataAttr(String(prop))); },
      set(_, prop, val) { attrs.set(camelToDataAttr(String(prop)), String(val)); return true; },
    }),
    setAttribute(k, v) { attrs.set(String(k), String(v)); },
    getAttribute(k) { return attrs.has(String(k)) ? attrs.get(String(k)) : null; },
    removeAttribute(k) { attrs.delete(String(k)); },
    append(...nodes) {
      for (const n of nodes) {
        if (!n) continue;
        n.parentNode = el;
        children.push(n);
      }
    },
    appendChild(n) {
      el.append(n);
      if (n.tagName === 'LINK' && n.rel === 'stylesheet') {
        n.sheet = {};
        const cbs = n._listeners.get('load') || [];
        queueMicrotask(() => { for (const fn of cbs.slice()) fn(); });
      }
      return n;
    },
    remove() {
      if (!el.parentNode) return;
      const idx = el.parentNode.children.indexOf(el);
      if (idx >= 0) el.parentNode.children.splice(idx, 1);
      el.parentNode = null;
    },
    addEventListener(ev, fn) {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    removeEventListener(ev, fn) {
      const arr = listeners.get(ev);
      if (!arr) return;
      const idx = arr.indexOf(fn);
      if (idx >= 0) arr.splice(idx, 1);
    },
    _listeners: listeners,
    querySelectorAll(sel) {
      const out = [];
      const walk = (node) => {
        for (const ch of node.children) {
          if (matches(ch, sel)) out.push(ch);
          walk(ch);
        }
      };
      walk(el);
      return out;
    },
    querySelector(sel) {
      return el.querySelectorAll(sel)[0] || null;
    },
  };
  void dataAttrToCamel;
  void ownerDoc;
  return el;
}

function matches(node, sel) {
  if (sel === 'button[data-theme]') return node.tagName === 'BUTTON' && node.getAttribute('data-theme') !== null;
  if (sel === ':scope > .seg-pill') return node.classList.contains('seg-pill');
  if (sel === 'style[data-theme-pack-derived]') return node.tagName === 'STYLE' && node.getAttribute('data-theme-pack-derived') !== null;
  if (sel === 'link[data-theme-pack]') return node.tagName === 'LINK' && node.getAttribute('data-theme-pack') !== null;
  const mStyle = sel.match(/^style\[data-theme-pack-derived="([^"]+)"\]$/);
  if (mStyle) return node.tagName === 'STYLE' && node.getAttribute('data-theme-pack-derived') === mStyle[1];
  const mLink = sel.match(/^link\[data-theme-pack="([^"]+)"\]$/);
  if (mLink) return node.tagName === 'LINK' && node.getAttribute('data-theme-pack') === mLink[1];
  if (sel === 'iframe') return node.tagName === 'IFRAME';
  return false;
}

function makeMockDom() {
  const events = [];
  const doc = {
    documentElement: null,
    head: null,
    _byId: new Map(),
    createElement(tag) { return makeElement(tag, doc); },
    getElementById(id) { return doc._byId.get(id) || null; },
    querySelectorAll(sel) { return doc.head ? doc.head.querySelectorAll(sel) : []; },
    dispatchEvent(ev) { events.push(ev); return true; },
    _events: events,
  };
  doc.documentElement = makeElement('html', doc);
  doc.head = makeElement('head', doc);
  const seg = makeElement('div', doc);
  doc._byId.set('theme-seg', seg);
  doc._byId.set('theme-invalid', makeElement('div', doc));
  return { doc, seg, events };
}

function makePacks() {
  return [
    {
      id: 'dark', name: '琉璃暗夜', base: 'dark', builtin: true, source: 'repo', removable: false,
      preset: 'obsidian', badge: '主力深色', swatches: ['#0f1218', '#161a23', '#8ab4f8'],
      kline: { preset: 'glass', canvas: { bg: 'dots' } },
    },
    {
      id: 'light', name: '晴雪丝绸', base: 'light', builtin: true, source: 'repo', removable: false,
      preset: 'silk', badge: '通透浅色', swatches: ['#f4f7fb', '#ffffff', '#2563eb'],
      kline: { preset: 'glass', canvas: { bg: 'dots' } },
    },
    {
      id: 'eyecare', name: '松烟暖纸', base: 'light', builtin: true, source: 'repo', removable: false,
      preset: 'paper', badge: '低蓝光护眼', swatches: ['#f2ece0', '#faf6ed', '#9a6324'],
      kline: { preset: 'ink', canvas: { bg: 'none' } },
    },
    {
      id: 'galaxy', name: '星河巡礼', base: 'dark', builtin: false, source: 'repo', removable: false,
      preset: 'galaxy', badge: '宇宙旗舰', swatches: ['#070B18', '#0F162C', '#7C9CFF'],
      colors: {
        bg: '#070B18', card: '#0F162C', fg: '#ECF2FF',
        accent: '#7C9CFF', up: '#FF5C77', down: '#26D07C',
        warn: '#F5B841', danger: '#FB7185',
      },
      ui: { quadrantFx: 'blackhole' },
      motion: { pageTransition: 'starfield-warp', cursorFx: 'comet' },
      kline: { trends: { cloud: 'galaxy', cloudMotion: 'stream' }, canvas: { bg: 'starfield' } },
      tokensUrl: '/themes/galaxy/tokens.css?v=1',
    },
  ];
}

function extractInlineBootScript() {
  const html = readFileSync(SHELL_HTML_PATH, 'utf-8');
  const m = html.match(/<head>[\s\S]*?<script>([\s\S]*?)<\/script>[\s\S]*?<\/head>/);
  assert.ok(m && m[1], 'shell.html <head> must contain synchronous anti-flash <script>');
  return m[1];
}

function withDomGlobals({ doc, storage, fetchImpl }, fn) {
  const prev = {
    document: globalThis.document,
    window: globalThis.window,
    localStorage: globalThis.localStorage,
    fetch: globalThis.fetch,
    CustomEvent: globalThis.CustomEvent,
  };
  globalThis.document = doc;
  globalThis.window = {};
  globalThis.localStorage = storage;
  globalThis.fetch = fetchImpl;
  if (typeof globalThis.CustomEvent !== 'function') {
    globalThis.CustomEvent = class CustomEvent {
      constructor(type, init) { this.type = type; this.detail = init && init.detail; }
    };
  }
  return Promise.resolve()
    .then(fn)
    .finally(() => {
      globalThis.document = prev.document;
      globalThis.window = prev.window;
      globalThis.localStorage = prev.localStorage;
      globalThis.fetch = prev.fetch;
      globalThis.CustomEvent = prev.CustomEvent;
    });
}

function activeButtons(seg) {
  return seg.querySelectorAll('button[data-theme]')
    .filter((b) => b.classList.contains('active') && b.getAttribute('aria-checked') === 'true')
    .map((b) => b.dataset.theme);
}

test('shell.html synchronous anti-flash script restores builtin, external galaxy, light external pack, aliases & preview without writing localStorage', () => {
  const scriptSrc = extractInlineBootScript();
  const runBoot = ({ search = '', lsInit = {}, throwStorage = false } = {}) => {
    const { doc } = makeMockDom();
    const storage = makeStorage(lsInit);
    const ctx = {
      document: doc,
      location: { search },
      URLSearchParams,
      localStorage: throwStorage ? new Proxy({}, { get() { throw new Error('SecurityError'); } }) : storage,
    };
    vm.runInNewContext(scriptSrc, ctx);
    return { doc, storage };
  };

  // 1. Built-in light + fs + fx
  const r1 = runBoot({ lsInit: { panel_theme: 'light', panel_fs: 'lg', panel_fx: 'vivid' } });
  assert.equal(r1.doc.documentElement.getAttribute('data-theme'), 'light');
  assert.equal(r1.doc.documentElement.getAttribute('data-theme-base'), 'light');
  assert.equal(r1.doc.documentElement.getAttribute('data-fs'), 'lg');
  assert.equal(r1.doc.documentElement.getAttribute('data-userfx'), 'vivid');
  assert.equal(r1.storage.writes.length, 0, 'anti-flash script must never write localStorage');

  // 2. Built-in eyecare via legacy alias warmpaper
  const r2 = runBoot({ lsInit: { shell_theme: 'warmpaper' } });
  assert.equal(r2.doc.documentElement.getAttribute('data-theme'), 'eyecare');
  assert.equal(r2.doc.documentElement.getAttribute('data-theme-base'), 'light');
  assert.equal(r2.storage.writes.length, 0);

  // 3. External galaxy with cached derivedCss in panel_theme_meta
  const galaxyMeta = JSON.stringify({
    id: 'galaxy',
    base: 'dark',
    derivedCss: '[data-theme="galaxy"]{--bg:var(--test)}',
  });
  const r3 = runBoot({ lsInit: { panel_theme: 'galaxy', shell_theme: 'galaxy', [THEME_META_KEY]: galaxyMeta } });
  assert.equal(r3.doc.documentElement.getAttribute('data-theme'), 'galaxy');
  assert.equal(r3.doc.documentElement.getAttribute('data-theme-base'), 'dark');
  const styleNode = r3.doc.head.querySelector('style[data-theme-pack-derived="galaxy"]');
  assert.ok(styleNode, 'galaxy derived style must be injected before first paint');
  assert.equal(styleNode.textContent, '[data-theme="galaxy"]{--bg:var(--test)}');
  assert.equal(r3.storage.writes.length, 0);

  // 4. External light-based pack uses cached base=light
  const lightExtMeta = JSON.stringify({
    id: 'sakura_day',
    base: 'light',
    derivedCss: '[data-theme="sakura_day"]{--bg:var(--test)}',
  });
  const r4 = runBoot({ lsInit: { panel_theme: 'sakura_day', [THEME_META_KEY]: lightExtMeta } });
  assert.equal(r4.doc.documentElement.getAttribute('data-theme'), 'sakura_day');
  assert.equal(r4.doc.documentElement.getAttribute('data-theme-base'), 'light');

  // 5. Rejects unsafe derivedCss (url / @import / </style>)
  const unsafeMeta = JSON.stringify({
    id: 'galaxy',
    base: 'dark',
    derivedCss: '[data-theme="galaxy"]{background:url(evil)}',
  });
  const r5 = runBoot({ lsInit: { panel_theme: 'galaxy', [THEME_META_KEY]: unsafeMeta } });
  assert.equal(r5.doc.head.querySelector('style[data-theme-pack-derived="galaxy"]'), null);

  // 6. Corrupt panel_theme falls through to valid shell_theme; ?theme= preview overrides without writing
  const r6 = runBoot({ lsInit: { panel_theme: '!!!invalid!!!', shell_theme: 'galaxy' } });
  assert.equal(r6.doc.documentElement.getAttribute('data-theme'), 'galaxy');
  const r7 = runBoot({ search: '?theme=light', lsInit: { panel_theme: 'galaxy' } });
  assert.equal(r7.doc.documentElement.getAttribute('data-theme'), 'light');
  assert.equal(r7.doc.documentElement.getAttribute('data-theme-base'), 'light');
  assert.equal(r7.storage.writes.length, 0);

  // 7. Throwing storage does not throw
  assert.doesNotThrow(() => runBoot({ throwStorage: true }));
});

test('readPersistedTheme and buildThemeSel never clobber unloaded external theme state.theme to dark', () => {
  const storage = makeStorage({ panel_theme: '   ', shell_theme: 'galaxy' });
  assert.equal(readPersistedTheme(storage, ['panel_theme', 'shell_theme'], 'dark'), 'galaxy');
  assert.equal(normalizeTheme('!!!bad!!!', ''), '');
  assert.equal(normalizeTheme('warmpaper'), 'eyecare');

  const { doc, seg } = makeMockDom();
  const prevDoc = globalThis.document;
  globalThis.document = doc;
  try {
    const state = { theme: 'galaxy', fs: 'md', fx: 'mid' };
    buildThemeSel({
      seg,
      state,
      packs: makePacks().slice(0, 3), // only dark/light/eyecare before /api/themes arrives
      normalizeTheme,
      onSelect() {},
    });
    assert.equal(state.theme, 'galaxy', 'buildThemeSel must NEVER overwrite unloaded external theme to themes[0]');
    assert.deepEqual(activeButtons(seg), [], 'dark must NOT be falsely highlighted while galaxy is pending');
  } finally {
    globalThis.document = prevDoc;
  }
});

test('built-in themes (light / eyecare) persist across F5 refresh & reopen with synchronized selector highlight', async () => {
  const storage = makeStorage();
  const packs = makePacks();
  const fetchOk = async () => ({ ok: true, json: async () => ({ ok: true, themes: packs, invalid: [] }) });

  // Session 1: user selects eyecare
  {
    const { doc, seg } = makeMockDom();
    await withDomGlobals({ doc, storage, fetchImpl: fetchOk }, async () => {
      const state = { theme: 'dark', fs: 'md', fx: 'mid' };
      const engine = createThemeEngine({});
      await engine.loadCatalog();
      const studio = createThemeStudio({
        seg, state, themeEngine: engine, defaultFx: 'mid', themeMsg: 'hana:theme',
        saveTheme: (t) => { storage.setItem('panel_theme', t); storage.setItem('shell_theme', t); },
        storage, shellFx: { syncTheme() {} }, segPills: [],
      });
      studio.render();
      await studio.switchTheme('eyecare');
      assert.equal(storage.getItem('panel_theme'), 'eyecare');
      assert.equal(storage.getItem('shell_theme'), 'eyecare');
      assert.equal(storage.getItem(THEME_META_KEY), null, 'built-in theme clears external meta cache');
      assert.equal(doc.documentElement.getAttribute('data-theme'), 'eyecare');
      assert.equal(doc.documentElement.getAttribute('data-theme-base'), 'light');
      assert.deepEqual(activeButtons(seg), ['eyecare']);
    });
  }

  // Session 2 (F5 refresh / reopen): fresh state/engine/studio
  {
    const { doc, seg } = makeMockDom();
    await withDomGlobals({ doc, storage, fetchImpl: fetchOk }, async () => {
      const state = {
        theme: readPersistedTheme(storage, ['panel_theme', 'shell_theme'], 'dark'),
        fs: 'md',
        fx: 'mid',
      };
      assert.equal(state.theme, 'eyecare');
      const engine = createThemeEngine({});
      const studio = createThemeStudio({
        seg, state, themeEngine: engine, defaultFx: 'mid', themeMsg: 'hana:theme',
        saveTheme: (t) => { storage.setItem('panel_theme', t); storage.setItem('shell_theme', t); },
        storage, shellFx: { syncTheme() {} }, segPills: [],
      });
      applyTheme(state, 'mid', inferThemeBase(state.theme, { meta: readThemeMeta(storage, state.theme) }));
      studio.render();
      await studio.switchTheme(state.theme, { persist: false, silent: true });
      assert.equal(doc.documentElement.getAttribute('data-theme'), 'eyecare');
      assert.equal(doc.documentElement.getAttribute('data-theme-base'), 'light');
      assert.deepEqual(activeButtons(seg), ['eyecare']);

      await engine.loadCatalog();
      await studio.syncAfterCatalog();
      assert.equal(state.theme, 'eyecare');
      assert.equal(engine.getActiveId(), 'eyecare');
      assert.equal(doc.documentElement.getAttribute('data-theme'), 'eyecare');
      assert.equal(doc.documentElement.getAttribute('data-theme-base'), 'light');
      assert.deepEqual(activeButtons(seg), ['eyecare']);
      assert.equal(storage.getItem('panel_theme'), 'eyecare');
      assert.equal(storage.getItem('shell_theme'), 'eyecare');
    });
  }
});

test('external theme pack (galaxy) survives F5 refresh & reopen across async /api/themes without resetting to dark', async () => {
  const storage = makeStorage();
  const packs = makePacks();
  const fetchOk = async () => ({ ok: true, json: async () => ({ ok: true, themes: packs, invalid: [] }) });

  // Session 1: user selects galaxy
  {
    const { doc, seg } = makeMockDom();
    await withDomGlobals({ doc, storage, fetchImpl: fetchOk }, async () => {
      const state = { theme: 'dark', fs: 'md', fx: 'mid' };
      const engine = createThemeEngine({});
      await engine.loadCatalog();
      const studio = createThemeStudio({
        seg, state, themeEngine: engine, defaultFx: 'mid', themeMsg: 'hana:theme',
        saveTheme: (t) => { storage.setItem('panel_theme', t); storage.setItem('shell_theme', t); },
        storage, shellFx: { syncTheme() {} }, segPills: [],
      });
      studio.render();
      await studio.switchTheme('galaxy');
      assert.equal(storage.getItem('panel_theme'), 'galaxy');
      assert.equal(storage.getItem('shell_theme'), 'galaxy');
      const meta = readThemeMeta(storage, 'galaxy');
      assert.ok(meta && meta.id === 'galaxy' && meta.base === 'dark' && meta.derivedCss.startsWith('[data-theme="galaxy"]{'));
      assert.deepEqual(activeButtons(seg), ['galaxy']);
    });
  }

  // Session 2 (F5 refresh / reopen with delayed /api/themes!)
  {
    const { doc, seg, events } = makeMockDom();
    let resolveCatalog;
    const delayedFetch = () => new Promise((resolve) => {
      resolveCatalog = () => resolve({ ok: true, json: async () => ({ ok: true, themes: packs, invalid: [] }) });
    });

    await withDomGlobals({ doc, storage, fetchImpl: delayedFetch }, async () => {
      const writesBeforeBoot = storage.writes.length;
      const state = {
        theme: readPersistedTheme(storage, ['panel_theme', 'shell_theme'], 'dark'),
        fs: 'md',
        fx: 'mid',
      };
      assert.equal(state.theme, 'galaxy');
      const engine = createThemeEngine({});
      const studio = createThemeStudio({
        seg, state, themeEngine: engine, defaultFx: 'mid', themeMsg: 'hana:theme',
        saveTheme: (t) => { storage.setItem('panel_theme', t); storage.setItem('shell_theme', t); },
        storage, shellFx: { syncTheme() {} }, segPills: [],
      });

      // Synchronous boot before /api/themes arrives
      const initMeta = readThemeMeta(storage, state.theme);
      applyTheme(state, 'mid', inferThemeBase(state.theme, { meta: initMeta }));
      studio.render(); // mimics shell.js line 521 buildThemeSel()
      const initSwitchP = studio.switchTheme(state.theme, { persist: false, silent: true });
      const catalogP = engine.loadCatalog().then(() => studio.syncAfterCatalog());
      studio.render(); // mimics window.load firing before /api/themes resolves
      await initSwitchP;

      // Assertions WHILE /api/themes is still in-flight:
      assert.equal(state.theme, 'galaxy', 'state.theme must remain galaxy while /api/themes is pending');
      assert.equal(engine.isCatalogLoaded(), false);
      assert.equal(engine.getPendingId(), 'galaxy');
      assert.equal(engine.getActiveId(), null);
      assert.equal(engine.getActiveTheme().id, 'galaxy');
      assert.equal(doc.documentElement.getAttribute('data-theme'), 'galaxy');
      assert.equal(doc.documentElement.getAttribute('data-theme-base'), 'dark');
      assert.equal(storage.getItem('panel_theme'), 'galaxy');
      assert.equal(storage.getItem('shell_theme'), 'galaxy');
      assert.equal(storage.writes.length, writesBeforeBoot, 'no localStorage overwrite before /api/themes arrives');

      // Now /api/themes responds!
      resolveCatalog();
      await catalogP;

      assert.equal(engine.isCatalogLoaded(), true);
      assert.equal(engine.getActiveId(), 'galaxy');
      assert.equal(state.theme, 'galaxy');
      assert.equal(doc.documentElement.getAttribute('data-theme'), 'galaxy');
      assert.equal(doc.documentElement.getAttribute('data-theme-base'), 'dark');
      assert.equal(doc.documentElement.getAttribute('data-quadrant-fx'), 'blackhole');
      assert.equal(doc.documentElement.getAttribute('data-kline-cloud'), 'galaxy');
      assert.equal(doc.documentElement.getAttribute('data-kline-bg'), 'starfield');
      assert.equal(doc.documentElement.getAttribute('data-cursor-fx'), 'comet');
      assert.equal(doc.documentElement.getAttribute('data-page-transition'), 'starfield-warp');
      assert.ok(doc.head.querySelector('style[data-theme-pack-derived="galaxy"]'));
      assert.ok(doc.head.querySelector('link[data-theme-pack="galaxy"]'));
      assert.ok(events.some((e) => e.type === 'panel:theme-change' && e.detail && e.detail.id === 'galaxy'));
      assert.deepEqual(activeButtons(seg), ['galaxy']);
      assert.equal(storage.getItem('panel_theme'), 'galaxy');
      assert.equal(storage.getItem('shell_theme'), 'galaxy');
    });
  }
});

test('network failure on /api/themes preserves localStorage & state.theme and recovers once reloaded', async () => {
  const storage = makeStorage({
    panel_theme: 'galaxy',
    shell_theme: 'galaxy',
    [THEME_META_KEY]: JSON.stringify({ id: 'galaxy', base: 'dark', derivedCss: '[data-theme="galaxy"]{--bg:var(--x)}' }),
  });
  const packs = makePacks();
  let failMode = 'throw';
  const flakyFetch = async () => {
    if (failMode === 'throw') throw new Error('ECONNREFUSED');
    if (failMode === '503') return { ok: false, status: 503, json: async () => ({ ok: false }) };
    return { ok: true, json: async () => ({ ok: true, themes: packs, invalid: [] }) };
  };

  const { doc, seg } = makeMockDom();
  await withDomGlobals({ doc, storage, fetchImpl: flakyFetch }, async () => {
    const writes0 = storage.writes.length;
    const state = { theme: readPersistedTheme(storage, ['panel_theme', 'shell_theme'], 'dark'), fs: 'md', fx: 'mid' };
    const engine = createThemeEngine({});
    const studio = createThemeStudio({
      seg, state, themeEngine: engine, defaultFx: 'mid', themeMsg: 'hana:theme',
      saveTheme: (t) => { storage.setItem('panel_theme', t); storage.setItem('shell_theme', t); },
      storage, shellFx: { syncTheme() {} }, segPills: [],
    });

    await studio.switchTheme(state.theme, { persist: false, silent: true });
    await engine.loadCatalog();
    await studio.syncAfterCatalog();

    assert.equal(engine.isCatalogLoaded(), false);
    assert.equal(engine.wasLastCatalogOk(), false);
    assert.equal(state.theme, 'galaxy');
    assert.equal(storage.getItem('panel_theme'), 'galaxy');
    assert.equal(storage.getItem('shell_theme'), 'galaxy');
    assert.equal(storage.writes.length, writes0, 'network exception must NEVER overwrite localStorage');

    // Also verify HTTP 503 non-ok response never overwrites localStorage
    failMode = '503';
    await engine.loadCatalog();
    await studio.syncAfterCatalog();
    assert.equal(engine.isCatalogLoaded(), false);
    assert.equal(state.theme, 'galaxy');
    assert.equal(storage.getItem('panel_theme'), 'galaxy');
    assert.equal(storage.writes.length, writes0, 'HTTP 503 must NEVER overwrite localStorage');

    // Server recovers -> reload catalog -> galaxy activates & highlights
    failMode = 'ok';
    await engine.loadCatalog();
    await studio.syncAfterCatalog();
    assert.equal(engine.isCatalogLoaded(), true);
    assert.equal(engine.wasLastCatalogOk(), true);
    assert.equal(engine.getActiveId(), 'galaxy');
    assert.equal(state.theme, 'galaxy');
    assert.deepEqual(activeButtons(seg), ['galaxy']);
  });
});

test('confirmed uninstalled external theme pack gently falls back to dark after /api/themes succeeds', async () => {
  const storage = makeStorage({
    panel_theme: 'removed_pack',
    shell_theme: 'removed_pack',
    [THEME_META_KEY]: JSON.stringify({ id: 'removed_pack', base: 'light', derivedCss: '[data-theme="removed_pack"]{--bg:var(--x)}' }),
  });
  const packs = makePacks(); // does NOT contain removed_pack
  const fetchOk = async () => ({ ok: true, json: async () => ({ ok: true, themes: packs, invalid: [] }) });
  const toasts = [];
  const { doc, seg } = makeMockDom();

  // Pre-seed stale derived style as if shell.html injected it
  const staleStyle = doc.createElement('style');
  staleStyle.setAttribute('data-theme-pack-derived', 'removed_pack');
  staleStyle.textContent = '[data-theme="removed_pack"]{--bg:var(--x)}';
  doc.head.appendChild(staleStyle);

  await withDomGlobals({ doc, storage, fetchImpl: fetchOk }, async () => {
    const state = { theme: readPersistedTheme(storage, ['panel_theme', 'shell_theme'], 'dark'), fs: 'md', fx: 'mid' };
    const engine = createThemeEngine({});
    const studio = createThemeStudio({
      seg, state, themeEngine: engine, defaultFx: 'mid', themeMsg: 'hana:theme',
      saveTheme: (t) => { storage.setItem('panel_theme', t); storage.setItem('shell_theme', t); },
      storage, shellFx: { syncTheme() {} }, segPills: [],
      toast: (m) => toasts.push(m),
    });

    await studio.switchTheme(state.theme, { persist: false, silent: true });
    assert.equal(state.theme, 'removed_pack', 'before catalog loads, do not prematurely reset');

    await engine.loadCatalog();
    await studio.syncAfterCatalog();

    assert.equal(engine.isCatalogLoaded(), true);
    assert.equal(engine.getActiveId(), 'dark');
    assert.equal(state.theme, 'dark');
    assert.equal(doc.documentElement.getAttribute('data-theme'), 'dark');
    assert.equal(doc.documentElement.getAttribute('data-theme-base'), 'dark');
    assert.equal(doc.head.querySelector('style[data-theme-pack-derived]'), null, 'stale derived style must be cleaned up');
    assert.deepEqual(activeButtons(seg), ['dark']);
    assert.equal(storage.getItem('panel_theme'), 'dark');
    assert.equal(storage.getItem('shell_theme'), 'dark');
    assert.equal(storage.getItem(THEME_META_KEY), null);
    assert.ok(toasts.some((m) => m.includes('removed_pack') && m.includes('回落')));
  });
});

test('user manual switch while /api/themes is in-flight is preserved and URL preview mode never mutates localStorage', async () => {
  const packs = makePacks();

  // Part A: user clicks light before delayed /api/themes completes
  {
    const storage = makeStorage({ panel_theme: 'galaxy', shell_theme: 'galaxy' });
    let resolveCatalog;
    const delayedFetch = () => new Promise((resolve) => {
      resolveCatalog = () => resolve({ ok: true, json: async () => ({ ok: true, themes: packs, invalid: [] }) });
    });
    const { doc, seg } = makeMockDom();
    await withDomGlobals({ doc, storage, fetchImpl: delayedFetch }, async () => {
      const state = { theme: 'galaxy', fs: 'md', fx: 'mid' };
      const engine = createThemeEngine({});
      const studio = createThemeStudio({
        seg, state, themeEngine: engine, defaultFx: 'mid', themeMsg: 'hana:theme',
        saveTheme: (t) => { storage.setItem('panel_theme', t); storage.setItem('shell_theme', t); },
        storage, shellFx: { syncTheme() {} }, segPills: [],
      });
      studio.render();
      const catalogP = engine.loadCatalog().then(() => studio.syncAfterCatalog());

      // User explicitly switches to light before /api/themes resolves
      await studio.switchTheme('light');
      assert.equal(state.theme, 'light');
      assert.equal(storage.getItem('panel_theme'), 'light');

      resolveCatalog();
      await catalogP;

      assert.equal(state.theme, 'light', 'catalog completion must respect user switch to light');
      assert.equal(engine.getActiveId(), 'light');
      assert.deepEqual(activeButtons(seg), ['light']);
      assert.equal(storage.getItem('panel_theme'), 'light');
    });
  }

  // Part B: URL preview mode (?theme=removed_pack) falls back visually without mutating stored preference
  {
    const storage = makeStorage({ panel_theme: 'eyecare', shell_theme: 'eyecare' });
    const fetchOk = async () => ({ ok: true, json: async () => ({ ok: true, themes: packs, invalid: [] }) });
    const { doc, seg } = makeMockDom();
    await withDomGlobals({ doc, storage, fetchImpl: fetchOk }, async () => {
      const state = { theme: 'removed_pack', fs: 'md', fx: 'mid' };
      const engine = createThemeEngine({});
      const studio = createThemeStudio({
        seg, state, themeEngine: engine, defaultFx: 'mid', themeMsg: 'hana:theme',
        saveTheme: (t) => { storage.setItem('panel_theme', t); storage.setItem('shell_theme', t); },
        storage, previewTheme: 'removed_pack', shellFx: { syncTheme() {} }, segPills: [],
      });
      await engine.loadCatalog();
      await studio.syncAfterCatalog();
      assert.equal(state.theme, 'dark');
      assert.equal(storage.getItem('panel_theme'), 'eyecare', 'preview mode must NEVER overwrite saved preference');
      assert.equal(storage.getItem('shell_theme'), 'eyecare');
    });
  }
});
