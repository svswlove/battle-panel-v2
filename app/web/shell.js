// 面板 v2 壳：拉取 /_plugins，动态 import 插件 frontend.js，挂载卡片与全局导航/浮层桥。
import { esc as escapeHtml } from './shared/format.js';
import { createCaliberController } from './shell_caliber.js';
import { createStageShield, createReqTracker } from './shell_feedback.js';
import {
  buildThemeSel as _buildThemeSel,
  buildFsSeg as _buildFsSeg,
  buildFxSeg as _buildFxSeg,
  applyTheme as _applyTheme,
  pushThemeToFrames as _pushThemeToFrames,
} from './shell_theme.js';
import { createStatusController } from './shell_status.js';
import { bindSearchController, searchKindOf } from './shell_search.js';
import { createCtxController } from './shell_ctxmenu.js';

// 两套 localStorage 键并存（panel_* 旧入口优先，写入两套同步）。
const LS_THEMES = ['panel_theme', 'shell_theme'];
const LS_FSS = ['panel_fs', 'shell_fs'];
const LS_FXS = ['panel_fx', 'shell_fx'];
const DEFAULT_THEME = 'dark';
const THEME_ALIASES = {
  dark: 'dark',
  nightsail: 'dark',
  acrylic: 'dark',
  frostnight: 'dark',
  light: 'light',
  moonwhite: 'light',
  frostglass: 'light',
  comic: 'light',
  eyecare: 'eyecare',
  warmpaper: 'eyecare',
};
function normalizeTheme(raw) {
  const k = String(raw || '').trim().toLowerCase();
  return Object.prototype.hasOwnProperty.call(THEME_ALIASES, k) ? THEME_ALIASES[k] : DEFAULT_THEME;
}

const DEFAULT_FS = 'md';
const DEFAULT_FX = 'mid';
const THEME_MSG = 'hana:theme';
const PM_KLINE = 'v2:openKline';
const PM_AMV = 'v2:openAmv';
const ASSET_B = '&b=20261125f';
const CMP_PASS_MAX = 300;

// 侧栏导航兜底表（manifest.nav 优先）；amv / kline / paper / score / emotion / news 不占导航位。
const NAV = [
  { key: 'dashboard::dashboard.main',       label: '仪表盘',
    icon: '<path d="M4 19a8 8 0 0 1 16 0"/><path d="M12 19l4.5-5"/>' },
  { key: 'alert::alert.main',               label: '预警',
    icon: '<path d="M12 3.5a5.5 5.5 0 0 0-5.5 5.5c0 4-1.5 5.5-1.5 5.5h14s-1.5-1.5-1.5-5.5A5.5 5.5 0 0 0 12 3.5z"/><path d="M9.6 18.4a2.6 2.6 0 0 0 4.8 0"/>' },
  { key: 'intraday::intraday.main',         label: '盘中',
    icon: '<path d="M3 12h3.5l2.5-7 4 14 2.5-7H21"/>' },
  { key: 'event::event.main',               label: '事件',
    icon: '<path d="M7 3.5v17"/><circle cx="7" cy="7" r="2.2"/><circle cx="7" cy="14.5" r="2.2"/><path d="M11.5 7h8"/><path d="M11.5 14.5h5.5"/>' },
  { key: 'sector::sector.board',            label: '板块',
    icon: '<rect x="3" y="3" width="7.5" height="7.5" rx="1.2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.2"/>' },
  { key: 'concept::concept.main',           label: '概念',
    icon: '<path d="M12 3a6 6 0 0 0-3.8 10.6c.6.5.9 1.2.9 1.9h5.8c0-.7.3-1.4.9-1.9A6 6 0 0 0 12 3z"/><path d="M9.5 18.5h5M10.5 21h3"/>' },
  { key: 'review::review.main',             label: '复盘',
    icon: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M8 3v15"/>' },
  { key: 'watchlist::watchlist.main',       label: '自选池',
    icon: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>' },
  { key: 'selection::selection.main',       label: '选股',
    icon: '<path d="M4 5h16"/><path d="M6 10h12"/><path d="M8 15h8"/><path d="M10 20h4"/>' },
  // 已撤入口：score::score.main / emotion::emotion.main（仍可由 ?card= 直接打开）
  { key: 'thermometer::thermometer.main',   label: '情绪温度计',
    icon: '<path d="M9.2 3.6a2.8 2.8 0 0 1 5.6 0v8.5a3.9 3.9 0 1 1-5.6 0z"/><path d="M12 8.6v6.6"/><path d="M15.2 6.4h3M15.2 9.2h2.2M15.2 12h3"/>' },
  { key: 'valuation::valuation.main',       label: '估值',
    icon: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.6"/><path d="M12 3.5v3.2M12 17.3v3.2M3.5 12h3.2M17.3 12h3.2"/>' },
  { key: 'daxiao::daxiao.main',             label: '大霄',
    icon: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7 16l3.5-4 3 2.5L17 8"/>' },
  { key: 'ops::ops.main',                   label: '后台',
    icon: '<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/><circle cx="7" cy="7" r="1"/><circle cx="7" cy="17" r="1"/>' },
];

const state = {
  plugins: [],
  cards: [],
  allCards: [],
  modules: new Map(),
  active: null,
  selectSeq: 0,
  theme: normalizeTheme(lsGetAny(LS_THEMES, DEFAULT_THEME)),
  fs: lsGetAny(LS_FSS, DEFAULT_FS),
  fx: lsGetAny(LS_FXS, DEFAULT_FX),
  engineCode: null,
  statusTimer: null,
  note: null,
  notesPanel: null,
};

const el = {
  railTabs: document.getElementById('rail-tabs'),
  railInk: null,
  railSearch: document.getElementById('rail-search'),
  railNote: document.getElementById('rail-note'),
  railNotes: document.getElementById('rail-notes'),
  railGear: document.getElementById('rail-gear'),
  drawer: document.getElementById('drawer'),
  scrim: document.getElementById('scrim'),
  drawerClose: document.getElementById('drawer-close'),
  themeSeg: document.getElementById('theme-seg'),
  fsSeg: document.getElementById('fs-seg'),
  fxSeg: document.getElementById('fx-seg'),
  stat: document.getElementById('stat'),
  statLab: document.getElementById('stat-lab'),
  statData: document.getElementById('stat-data'),
  statFactor: document.getElementById('stat-factor'),
  statTs: document.getElementById('stat-ts'),
  statHint: document.getElementById('stat-hint'),
  btnRestart: document.getElementById('btn-restart'),
  btnReload: document.getElementById('btn-reload'),
  svcMsg: document.getElementById('svc-msg'),
  stage: document.getElementById('stage'),
  stageShield: document.getElementById('stage-shield'),
  shTitle: document.getElementById('sh-title'),
  shSub: document.getElementById('sh-sub'),
  reqPill: document.getElementById('req-pill'),
  reqPillText: document.getElementById('req-pill-text'),
  empty: document.getElementById('empty'),
  banner: document.getElementById('banner'),
  caliberBanner: null,
  caliberText: null,
  title: document.getElementById('main-title'),
  sub: document.getElementById('main-sub'),
  version: document.getElementById('core-version'),
  sPanel: document.getElementById('s-panel'),
  sInput: document.getElementById('s-input'),
  sBody: document.getElementById('s-body'),
  sClose: document.getElementById('s-close'),
  toast: document.getElementById('toast'),
};

function lsGet(key, fallback) {
  try { return localStorage.getItem(key) || fallback; } catch (err) { return fallback; }
}
function lsSet(key, value) {
  try { localStorage.setItem(key, value); } catch (err) { /* 忽略 */ }
}
function lsGetAny(keys, fallback) {
  for (const key of keys) {
    const v = lsGet(key, null);
    if (v) return v;
  }
  return fallback;
}
function lsSetAll(keys, value) {
  for (const key of keys) lsSet(key, value);
}

const { showBanner, loadCaliber, toast, setMsg, makeErrorCard } = createCaliberController(el);
const { openSettings, closeSettings, toggleSettings, refreshStatus, doRestart } = createStatusController({ el, state, setMsg });

function pluginBase(id) { return '/plugins/' + encodeURIComponent(id) + '/'; }
function clearStage() {
  for (const child of Array.from(el.stage.children)) {
    if (child !== el.empty) child.remove();
  }
  el.empty.hidden = false;
  el.empty.textContent = '';
}

let bgRefreshDepth = 0;
function fxOff() {
  if (state.fx === 'off') return true;
  try { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (err) { return false; }
}
const stageShield = createStageShield({ el, fxOff });
const _reqTrackerInner = createReqTracker({
  el,
  fxOff,
  getShieldVisible: function () { return stageShield.visible; },
});
const reqTracker = {
  enter(kind) {
    if (bgRefreshDepth > 0) return false;
    return _reqTrackerInner.enter(kind);
  },
  leave(ok) { return _reqTrackerInner.leave(ok); },
};

function makeCtx(plugin, card) {
  const base = '/api/p/' + encodeURIComponent(plugin.id);
  const args = pendingArgs;
  async function requestJson(method, path, body, init) {
    const url = path.startsWith('http') || path.startsWith('/api/') ? path : base + path;
    const baseOpts = method === 'POST'
      ? { method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, body: JSON.stringify(body == null ? {} : body) }
      : { headers: { Accept: 'application/json' } };
    const tracked = reqTracker.enter(method === 'POST' ? 'post' : 'get');
    let ok = false;
    try {
      const res = await fetch(url, Object.assign(baseOpts, init || {}));
      const text = await res.text();
      let data = null;
      try { data = text ? JSON.parse(text) : null; } catch (err) { data = text; }
      if (!res.ok) {
        const detail = data && data.detail ? data.detail : text || res.statusText;
        const e = new Error(method + ' ' + url + ' -> ' + res.status + ': ' + detail);
        e.status = res.status;
        e.payload = data;
        throw e;
      }
      ok = true;
      return data;
    } finally {
      if (tracked) reqTracker.leave(ok);
    }
  }
  return {
    plugin: { id: plugin.id, name: plugin.name, version: plugin.version },
    card: { id: card.id, title: card.title, args: args },
    api: {
      base: base,
      get(path, init) { return requestJson('GET', path, null, init); },
      post(path, body, init) { return requestJson('POST', path, body, init); },
    },
    log: function () { console.log.apply(console, ['[' + plugin.id + '/' + card.id + ']'].concat(Array.from(arguments))); },
  };
}

// ---------------------------------------------------------------- 主题 / 字号 / 动效
function buildThemeSel() {
  _buildThemeSel({
    seg: el.themeSeg,
    state,
    normalizeTheme,
    onSelect: function (code, mark) {
      state.theme = code;
      lsSetAll(LS_THEMES, state.theme);
      mark();
      _applyTheme(state, DEFAULT_FX);
      _pushThemeToFrames(state, THEME_MSG);
    },
  });
}
function buildFsSeg() {
  _buildFsSeg({
    seg: el.fsSeg,
    state,
    onSelect: function (fs, mark) {
      state.fs = fs;
      lsSetAll(LS_FSS, state.fs);
      mark();
      _applyTheme(state, DEFAULT_FX);
      _pushThemeToFrames(state, THEME_MSG);
    },
  });
}
function buildFxSeg() {
  _buildFxSeg({
    seg: el.fxSeg,
    state,
    defaultFx: DEFAULT_FX,
    onSelect: function (fx, mark) {
      state.fx = fx;
      lsSetAll(LS_FXS, state.fx);
      mark();
      _applyTheme(state, DEFAULT_FX);
    },
  });
}
function bindThemeFromParent() {
  window.addEventListener('message', function (event) {
    const d = event.data || {};
    if (d.type !== THEME_MSG) return;
    if (window.parent !== window && event.source !== window.parent) return;
    if (typeof d.theme === 'string' && d.theme) state.theme = normalizeTheme(d.theme);
    if (typeof d.fs === 'string' && d.fs) state.fs = d.fs;
    _applyTheme(state, DEFAULT_FX);
    if (el.themeSeg) {
      for (const btn of el.themeSeg.querySelectorAll('button')) {
        const on = btn.dataset.theme === state.theme;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-checked', on ? 'true' : 'false');
      }
    }
  });
}

// ---------------------------------------------------------------- 标注与标注清单
async function bindNote() {
  let mod = null;
  try { mod = await import('/static/v2_note.js'); } catch (err) { console.warn('[shell] 标注模块加载失败', err); }
  const note = (mod && mod.default) || window.__v2Note || null;
  if (!note || typeof note.init !== 'function') return null;
  state.note = note.init({
    cardKey: function () { return state.active ? state.active.key : ''; },
    onMode: function (on) {
      if (!on) return;
      closeSettings();
      if (el.sPanel && !el.sPanel.hidden) searchCtl.closeSearch();
    },
  });
  return state.note;
}

function syncNoteEntry() {
  if (state.note && typeof state.note.syncEntry === 'function') state.note.syncEntry();
}

async function bindNotesPanel() {
  let mod = null;
  try { mod = await import('/static/v2_notes_panel.js'); } catch (err) { console.warn('[shell] 标注清单面板加载失败', err); }
  const panel = (mod && mod.default) || window.__v2NotesPanel || null;
  if (!panel || typeof panel.init !== 'function') return null;
  const pool = function () { return state.allCards.length ? state.allCards : state.cards; };
  state.notesPanel = panel.init({
    button: el.railNotes,
    selectCard: selectCard,
    cardKey: function () { return state.active ? state.active.key : ''; },
    cardTitle: function (key) {
      const meta = pool().find(function (c) { return c.key === key; });
      return meta ? meta.title : '';
    },
    toast: toast,
    onOpen: function () {
      closeSettings();
      if (el.sPanel && !el.sPanel.hidden) searchCtl.closeSearch();
    },
  });
  return state.notesPanel;
}

// ---------------------------------------------------------------- 侧边栏（rail）
const DEFAULT_NAV_ICON = '<circle cx="12" cy="12" r="7"/>';

function railIcon(paths) {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    + 'stroke-linecap="round" stroke-linejoin="round">' + (paths || DEFAULT_NAV_ICON) + '</svg>';
}

function renderNav() {
  const wrap = el.railTabs;
  if (!wrap) return;
  wrap.textContent = '';
  const pool = state.allCards.length ? state.allCards : state.cards;
  const items = navItems(pool);
  if (!items.length) {
    el.railInk = null;
    const tip = document.createElement('div');
    tip.className = 'sp-empty';
    tip.textContent = state.plugins.length ? '无卡片' : '无插件';
    wrap.append(tip);
    return;
  }
  const ink = document.createElement('span');
  ink.className = 'rail-ink';
  ink.setAttribute('aria-hidden', 'true');
  wrap.append(ink);
  el.railInk = ink;
  for (const it of items) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'rail-btn';
    btn.dataset.cardKey = it.key;
    btn.setAttribute('aria-label', it.label);
    btn.title = it.label;
    btn.innerHTML = railIcon(it.icon) + '<span class="tip">' + escapeHtml(it.label) + '</span>';
    btn.addEventListener('click', function () { selectCard(it.key); });
    wrap.append(btn);
  }
  syncNavActive();
}

/** manifest.nav 优先 + 壳内 NAV 兜底：加新页签只需改插件 manifest.json，不需改 shell.js。 */
function navItems(pool) {
  const byKey = new Map();
  const firstMainByPlugin = new Map();
  const seenPlugins = [];
  const seenPid = new Set();

  for (const c of pool) {
    byKey.set(c.key, c);
    const prev = firstMainByPlugin.get(c.pluginId);
    if (!prev || (c.slot === 'main' && prev.slot !== 'main')) firstMainByPlugin.set(c.pluginId, c);
    if (c.plugin && !seenPid.has(c.pluginId)) { seenPid.add(c.pluginId); seenPlugins.push(c.plugin); }
  }

  const manifestNav = new Map();
  for (const p of seenPlugins) {
    if (!p || !p.nav || !p.nav.label) continue;
    const targetKey = (p.nav.key && byKey.has(p.nav.key))
      ? p.nav.key
      : (firstMainByPlugin.has(p.id) ? firstMainByPlugin.get(p.id).key : '');
    if (!targetKey || !byKey.has(targetKey)) continue;
    manifestNav.set(targetKey, {
      key: targetKey,
      label: String(p.nav.label),
      icon: p.nav.icon || DEFAULT_NAV_ICON,
      order: typeof p.nav.order === 'number' ? p.nav.order : 100,
      _src: 0,
      _idx: manifestNav.size,
    });
  }

  const merged = [];
  for (let i = 0; i < NAV.length; i++) {
    const nav = NAV[i];
    if (!byKey.has(nav.key) || manifestNav.has(nav.key)) continue;
    merged.push({ key: nav.key, label: nav.label, icon: nav.icon, order: (i + 1) * 10, _src: 1, _idx: i });
  }
  for (const item of manifestNav.values()) merged.push(item);
  merged.sort(function (a, b) { return (a.order - b.order) || (a._src - b._src) || (a._idx - b._idx); });
  return merged.map(function (it) { return { key: it.key, label: it.label, icon: it.icon }; });
}

function syncNavActive(loadingKey) {
  const activeKey = state.active ? state.active.key : null;
  if (!el.railTabs) return;
  let activeBtn = null;
  for (const btn of el.railTabs.querySelectorAll('.rail-btn')) {
    const on = btn.dataset.cardKey === activeKey;
    const ld = !!(loadingKey && btn.dataset.cardKey === loadingKey);
    btn.setAttribute('aria-current', String(on));
    btn.classList.toggle('active', on);
    btn.classList.toggle('is-loading', ld);
    if (on) activeBtn = btn;
  }
  if (el.railInk) {
    if (activeBtn) {
      el.railInk.style.transform = 'translateY(' + activeBtn.offsetTop + 'px)';
      el.railInk.classList.add('on');
    } else {
      el.railInk.classList.remove('on');
    }
  }
}

// ---------------------------------------------------------------- 卡片挂载与自动刷新
async function loadModule(plugin) {
  if (state.modules.has(plugin.id)) return state.modules.get(plugin.id);
  const url = pluginBase(plugin.id) + plugin.frontend.module + '?v=' + encodeURIComponent(plugin.version || '0') + ASSET_B;
  const mod = await import(/* @vite-ignore */ url);
  state.modules.set(plugin.id, mod);
  return mod;
}

function resolveCard(mod, card) {
  const def = mod && mod.default;
  const list = def && Array.isArray(def.cards) ? def.cards : [];
  return list.find(function (c) { return c && c.id === card.id; }) || null;
}

async function unmountActive() {
  if (!state.active) return;
  stopRefreshTimer();
  const current = state.active;
  state.active = null;
  try {
    if (current.card && typeof current.card.unmount === 'function') await current.card.unmount();
  } catch (err) { console.warn('[shell] unmount 失败', current.key, err); }
  if (current.host && current.host.parentNode) current.host.remove();
}

let refreshTimer = null;
function stopRefreshTimer() {
  if (refreshTimer) { clearInterval(refreshTimer); refreshTimer = null; }
}

function startRefreshTimer(card) {
  stopRefreshTimer();
  const every = Number(card && card.refreshEvery) || 0;
  if (every <= 0 || typeof card.refresh !== 'function') return;
  let inFlight = false;
  refreshTimer = setInterval(async function () {
    if (document.visibilityState !== 'visible') return;
    if (!state.active || state.active.card !== card || inFlight) return;
    inFlight = true;
    bgRefreshDepth += 1;
    try { await card.refresh(); } catch (err) { console.warn('[shell] refresh 失败', err); }
    finally {
      inFlight = false;
      bgRefreshDepth = Math.max(0, bgRefreshDepth - 1);
    }
  }, every);
}

let pendingArgs = null;

function playCardEnter(host) {
  if (!host || fxOff()) return;
  host.classList.remove('is-enter');
  void host.offsetWidth;
  host.classList.add('is-enter');
  setTimeout(function () { if (host) host.classList.remove('is-enter'); }, 260);
}

async function selectCard(key, args) {
  const pool = state.allCards.length ? state.allCards : state.cards;
  const meta = pool.find(function (c) { return c.key === key; });
  if (!meta) return;

  const seq = ++state.selectSeq;
  pendingArgs = args || null;
  const shieldSeq = stageShield.begin('正在加载「' + meta.title + '」…', '正在等待服务器返回数据');
  syncNavActive(meta.key);

  await unmountActive();
  if (seq !== state.selectSeq) return;
  clearStage();
  el.empty.hidden = true;
  if (el.stage) el.stage.scrollTop = 0;

  if (el.title) el.title.textContent = meta.title;
  document.title = (meta.title ? meta.title + ' · ' : '') + '作战面板 v2';
  if (el.sub) {
    const cardTitle = String(meta.title || '').trim();
    const pname = String(meta.pluginName || '').trim();
    el.sub.textContent = (pname && pname !== cardTitle)
      ? (pname + ' · ' + String(meta.pluginId || ''))
      : String(meta.pluginId || '');
  }

  const host = document.createElement('div');
  host.className = 'card-host';
  host.dataset.cardKey = meta.key;
  el.stage.append(host);
  state.active = { key: meta.key, card: null, host: host };
  syncNavActive(meta.key);

  let impl;
  try {
    const mod = await loadModule(meta.plugin);
    if (seq !== state.selectSeq) { host.remove(); return; }
    impl = resolveCard(mod, meta);
    if (!impl) throw new Error('frontend.js 中未找到卡片 id=' + meta.id);
    if (typeof impl.mount !== 'function') throw new Error('卡片 ' + meta.id + ' 缺少 mount(el, ctx)');
  } catch (err) {
    if (seq !== state.selectSeq) { host.remove(); return; }
    stageShield.end(shieldSeq);
    syncNavActive(null);
    console.error('[shell] 加载卡片失败', meta.key, err);
    el.stage.append(makeErrorCard('卡片 ' + meta.title + ' 加载失败', err));
    state.active = { key: meta.key, card: null, host: host };
    return;
  }

  state.active.card = impl;
  try {
    await impl.mount(host, makeCtx(meta.plugin, impl));
    pendingArgs = null;
    if (seq !== state.selectSeq) {
      try { if (typeof impl.unmount === 'function') await impl.unmount(); } catch (e) { /* 忽略 */ }
      if (host.parentNode) host.remove();
      return;
    }
    stageShield.end(shieldSeq);
    syncNavActive(null);
    playCardEnter(host);
    startRefreshTimer(impl);
    if (state.note && typeof state.note.refresh === 'function') {
      try { state.note.refresh(); } catch (noteErr) { /* 忽略 */ }
    }
  } catch (err) {
    if (seq !== state.selectSeq) { host.remove(); return; }
    stageShield.end(shieldSeq);
    syncNavActive(null);
    console.error('[shell] mount 失败', meta.key, err);
    host.textContent = '';
    host.append(makeErrorCard('卡片 ' + meta.title + ' 渲染失败', err));
  }
}

// ---------------------------------------------------------------- 搜索与跳卡
function findCardByPlugin(pluginId) {
  const pool = state.allCards.length ? state.allCards : state.cards;
  return pool.find(function (c) { return c.pluginId === pluginId; }) || null;
}

function pickSearchItem(item, ctl) {
  if (!item || !item.code) return;
  if (ctl && ctl.pushRecent) ctl.pushRecent(item);
  if (ctl && ctl.closeSearch) ctl.closeSearch();
  if (searchKindOf(item) === 'sector') {
    const card = findCardByPlugin('sector');
    if (card) { selectCard(card.key); toast('已打开板块卡：' + item.name); return; }
    toast('未装载板块卡：' + item.name);
    return;
  }
  if (findCardByPlugin('kline') && ctxOpenKline(item.code, item.name || '')) {
    toast('已打开 K 线：' + (item.name || '') + '（' + item.code + '）');
    return;
  }
  toast('已选中 ' + item.name + '（' + item.code + '）');
}

const searchCtl = bindSearchController({ el, onPickItem: pickSearchItem, closeSettings });

// ---------------------------------------------------------------- 浮层栈与 K 线/板块跳卡桥
function parentOrigin() {
  try {
    if (document.referrer) {
      const u = new URL(document.referrer);
      if (u.origin && u.origin !== 'null') return u.origin;
    }
  } catch (err) { /* 忽略 */ }
  return '*';
}

function sectorModalOf(node) {
  return node && node.closest ? node.closest('#sector-modal, .sector-modal') : null;
}

function overlayStack() {
  if (!window.__v2Overlay) {
    const stack = [];
    const Z_BASE = 100;
    const Z_STEP = 5;
    const elOf = function (id) {
      if (id === 'kline') return document.getElementById('klineModal');
      if (id === 'sector') return document.getElementById('sector-modal');
      if (id === 'compare') return document.getElementById('klineCompare');
      return null;
    };
    const syncZ = function () {
      for (let i = 0; i < stack.length; i++) {
        const el = elOf(stack[i]);
        if (el) el.style.zIndex = String(Z_BASE + i * Z_STEP);
      }
    };
    window.__v2Overlay = {
      stack: stack,
      push: function (id) {
        const i = stack.indexOf(id);
        if (i >= 0) stack.splice(i, 1);
        stack.push(id);
        syncZ();
      },
      pop: function (id) {
        const i = stack.indexOf(id);
        if (i >= 0) stack.splice(i, 1);
        syncZ();
      },
      top: function () { return stack.length ? stack[stack.length - 1] : null; },
    };
  }
  return window.__v2Overlay;
}
overlayStack();

function closeSectorModal(modal) {
  if (!modal || !modal.parentNode) return;
  const x = modal.querySelector ? modal.querySelector('.card-x') : null;
  if (x && typeof x.click === 'function') x.click();
  if (modal.parentNode) modal.remove();
}

function noteModeOn() {
  return !!(state.note && typeof state.note.isOn === 'function' && state.note.isOn());
}

function normalizeStockCode(code) {
  const s = String(code || '').trim();
  if (!s || s.indexOf('.') >= 0 || !/^\d{6}$/.test(s)) return s;
  const head = s.charAt(0);
  if (head === '6' || head === '5') return s + '.SH';
  if (head === '4' || head === '8') return s + '.BJ';
  if (/^92\d{4}$/.test(s)) return s + '.BJ';
  if (head === '9') return s + '.SH';
  return s + '.SZ';
}

function klineListOf(node) {
  const isStock = function (c) { return !!c && !ctxIsIndexCode(c); };
  const globalNames = {};
  (function () {
    const all = document.querySelectorAll('[data-open-name]');
    for (let i = 0; i < all.length; i++) {
      const el = all[i];
      const c = normalizeStockCode(el.getAttribute('data-open-kline') || el.getAttribute('data-code') || '');
      const n = el.getAttribute('data-open-name') || '';
      if (c && n && !globalNames[c]) globalNames[c] = n;
    }
  })();
  const collect = function (root) {
    if (!root || !root.querySelectorAll) return [];
    const out = [];
    const seen = {};
    const nodes = root.querySelectorAll('[data-open-kline], [data-code]');
    for (let i = 0; i < nodes.length; i++) {
      const el = nodes[i];
      const raw = String(el.getAttribute('data-open-kline') || el.getAttribute('data-code') || '').trim();
      const c = normalizeStockCode(raw);
      if (!isStock(c)) continue;
      let nm = el.getAttribute('data-open-name') || '';
      if (!nm) {
        const t = String(el.textContent || '').trim();
        if (t && t.length <= 8 && !/[0-9]/.test(t) && !/\s/.test(t)) nm = t;
      }
      if (seen[c]) {
        if (!seen[c].name && nm) seen[c].name = nm;
        continue;
      }
      seen[c] = { code: c, name: nm };
      out.push(seen[c]);
    }
    for (let i = 0; i < out.length; i++) {
      if (!out[i].name && globalNames[out[i].code]) out[i].name = globalNames[out[i].code];
    }
    return out;
  };
  let p = node && node.parentElement;
  while (p && p !== document.documentElement) {
    const list = collect(p);
    if (list.length >= 2) return list;
    p = p.parentElement;
  }
  return null;
}

function bindKlineBridge() {
  const embedded = window.parent !== window;
  const origin = embedded ? parentOrigin() : '*';
  document.addEventListener('click', function (event) {
    if (noteModeOn()) return;
    const t = event.target;
    if (!t || !t.closest) return;
    const hit = t.closest('[data-open-kline]') || t.closest('[data-open-amv]');
    const ctrl = t.closest('button, a, input, select, textarea, label, [role="button"], [contenteditable="true"]');
    if (ctrl && !(hit && ctrl.contains(hit))) return;
    const k = (hit && hit.hasAttribute('data-open-kline')) ? hit : null;
    const a = k ? null : hit;
    const node = k || a;
    if (!node) return;
    const code = (k ? node.getAttribute('data-open-kline') : node.getAttribute('data-open-amv')) || '';
    if (!code.trim()) return;
    const name = node.hasAttribute('data-open-name') ? (node.getAttribute('data-open-name') || '') : '';
    event.stopPropagation();
    const modal = sectorModalOf(node);
    if (k) {
      if (embedded) {
        try {
          window.parent.postMessage({ type: PM_KLINE, code: code.trim(), name: name }, origin);
        } catch (err) { console.warn('[shell] 转父页开 K 线失败', code, err); }
        closeSectorModal(modal);
      } else {
        ctxOpenKline(normalizeStockCode(code.trim()), name, klineListOf(node));
      }
      return;
    }
    if (ctxOpenSector(code.trim(), name)) closeSectorModal(modal);
  }, true);
  return true;
}

function bindCardJump() {
  document.addEventListener('panel:open-card', function (event) {
    const detail = (event && event.detail) || {};
    const want = detail.cardId || null;
    const pluginId = detail.pluginId || null;
    const pool = state.allCards.length ? state.allCards : state.cards;
    let meta = null;
    if (want) meta = pool.find(function (c) { return c.id === want; }) || null;
    if (!meta && pluginId) meta = pool.find(function (c) { return c.pluginId === pluginId; }) || null;
    if (!meta) { toast('未装载卡片：' + (want || pluginId || '未知')); return; }
    if (event.preventDefault) event.preventDefault();
    selectCard(meta.key, detail.args || null);
  });
  document.addEventListener('panel:open-kline', function (event) {
    const d = (event && event.detail) || {};
    if (!d.code) return;
    if (event.preventDefault) event.preventDefault();
    ctxOpenKline(d.code, d.name || '', Array.isArray(d.list) ? d.list : null);
  });
  document.addEventListener('panel:open-sector', function (event) {
    const d = (event && event.detail) || {};
    if (!d.code) return;
    if (event.preventDefault) event.preventDefault();
    ctxOpenSector(d.code, d.name || '');
  });
}

// ---------------------------------------------------------------- 右键菜单与独立弹窗调度
function ctxIsIndexCode(code) {
  return /\.TI$/i.test(String(code || '').trim());
}

const {
  state: ctxState, ctxClose, ctxAddWatch, ctxRemoveWatch,
  openKlineOverlay, openSectorOverlay, ctxCopy, bindCtxMenu,
} = createCtxController({
  toast, makeCtx, loadModule, selectCard, klineListOf, ctxIsIndexCode, parentOrigin,
  pmKline: PM_KLINE, pmAmv: PM_AMV,
  buildItemsHtml: ctxItemsHtml,
  onRunAction: ctxRunAction,
});

function ctxOpenKline(code, name, list) {
  code = normalizeStockCode(code);
  if (!code) return false;
  if (window.parent !== window) {
    try {
      window.parent.postMessage({ type: PM_KLINE, code: code, name: name || '' }, parentOrigin());
      return true;
    } catch (err) { /* 落到本页 */ }
  }
  const meta = findCardByPlugin('kline');
  if (!meta) { toast('未装载 K 线卡：' + code); return false; }
  openKlineOverlay(meta, code, name, list);
  return true;
}

function compareCodes(code, list) {
  const arr = Array.isArray(list) ? list.filter(function (x) { return x && x.code; }) : [];
  const from = arr.findIndex(function (x) { return x.code === code; });
  if (from < 0) return [{ code: code, name: '' }];
  const out = [];
  for (let i = 0; i < arr.length && out.length < CMP_PASS_MAX; i++) {
    out.push(arr[(from + i) % arr.length]);
  }
  return out;
}

function ctxOpenCompare(code, list) {
  const codes = compareCodes(normalizeStockCode(code), list);
  if (codes.length < 2) { toast('这一批里只有 1 只，无法并列'); return false; }
  const meta = findCardByPlugin('kline');
  if (!meta) { toast('未装载 K 线卡：' + code); return false; }
  loadModule(meta.plugin).then(function (mod) {
    const fn = mod && (mod.openCompareStandalone || mod.openCompare);
    if (typeof fn !== 'function') { toast('多股并列不可用：kline 插件未导出入口'); return; }
    const api = makeCtx(meta.plugin, { id: meta.id, title: meta.title }).api;
    return Promise.resolve(fn({ api: api, codes: codes })).catch(function (err) {
      toast('多股并列打开失败：' + (err && err.message ? err.message : err));
    });
  }).catch(function (err) { toast('K 线插件加载失败：' + (err && err.message ? err.message : err)); });
  return true;
}

function findSectorPlugin() {
  const pool = state.allCards.length ? state.allCards : state.cards;
  return pool.find(function (c) { return c.pluginId === 'sector'; }) || null;
}

function ctxOpenSector(code, name) {
  if (!code) return false;
  const nm = name || code;
  const active = state.active && state.active.card;
  const activePlugin = state.active && state.active.key ? state.active.key.split('::')[0] : '';
  if (activePlugin === 'sector' && active && typeof active._openDetail === 'function') {
    try { active._openDetail(code, nm, null); return true; } catch (err) { /* 兜底 */ }
  }
  const meta = findSectorPlugin();
  if (meta) { openSectorOverlay(meta, code, nm, 1); return true; }
  if (window.parent !== window) {
    try {
      window.parent.postMessage({ type: PM_AMV, code: code, name: name || '' }, parentOrigin());
      return true;
    } catch (err) { /* 兜底 */ }
  }
  toast('未装载板块卡：' + nm);
  return false;
}

function ctxItemsHtml(kind, code, name, groups, watched, etfSec, list) {
  const esc = escapeHtml;
  const g = (groups || []).map(function (x) {
    return '<div class="ctx-item" data-act="add" data-group="' + esc(x.id) + '">' + esc(x.name) + '</div>';
  }).join('');
  const addMenu = '<div class="ctx-item ctx-sub">加入自选<span class="ctx-arrow">›</span>'
    + '<div class="ctx-submenu ctx-menu">' + g
    + '<div class="ctx-sep"></div>'
    + '<div class="ctx-item" data-act="newgroup">新建分组…</div></div></div>';
  const etfItem = (etfSec && etfSec.sector_code)
    ? ('<div class="ctx-item" data-act="amv" data-code="' + esc(etfSec.sector_code)
      + '" data-name="' + esc(etfSec.sector || '') + '">打开对应板块（'
      + esc(etfSec.sector || etfSec.sector_code) + '）</div>')
    : '';
  const openItem = kind === 'sector'
    ? ('<div class="ctx-item" data-act="amv">打开板块详情</div><div class="ctx-item" data-act="kline">打开 K 线（日线）</div>')
    : ('<div class="ctx-item" data-act="kline">' + (etfSec ? '打开 ETF 走势' : '打开 K 线') + '</div>' + etfItem);
  const cmpN = Array.isArray(list) ? list.length : 0;
  const cmpItem = (kind === 'stock' && cmpN >= 2) ? '<div class="ctx-item" data-act="compare">多股并列</div>' : '';
  return '<div class="ctx-head">' + esc(name && name !== code ? (name + ' · ' + code) : code) + '</div>'
    + addMenu + (watched ? '<div class="ctx-item" data-act="remove">移出自选</div>' : '')
    + '<div class="ctx-sep"></div>' + openItem + cmpItem + '<div class="ctx-item" data-act="copy">复制代码</div>';
}

function ctxRunAction(item) {
  const node = ctxState.node;
  if (!item || !node) return;
  const act = item.getAttribute('data-act') || '';
  const kind = node.dataset.ctxKind || 'stock';
  const code = item.getAttribute('data-code') || node.dataset.ctxCode || '';
  const name = item.hasAttribute('data-name') ? (item.getAttribute('data-name') || '') : (node.dataset.ctxName || '');
  if (act === 'add') {
    const group = item.getAttribute('data-group') || '';
    ctxClose();
    ctxAddWatch(kind, code, name, group);
  } else if (act === 'remove') {
    ctxClose();
    ctxRemoveWatch(code, name);
  } else if (act === 'newgroup') {
    ctxClose();
    const label = kind === 'sector' ? '板块' : '个股';
    const nm = String(window.prompt('新建' + label + '分组名称：') || '').trim();
    if (!nm) return;
    fetch('/api/watchlist/group/add', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: nm, kind: kind }),
    }).then(function (res) { return res.json(); }).then(function (data) {
      ctxState.groupsAt = 0;
      if (data && data.ok !== false && data.group && data.group.id) ctxAddWatch(kind, code, name, data.group.id);
      else toast('建组失败：' + ((data && data.detail) || '未知错误'));
    }).catch(function (err) { toast('建组失败：' + err.message); });
  } else if (act === 'kline') {
    ctxClose();
    ctxOpenKline(code, name);
  } else if (act === 'compare') {
    const list = ctxState.list;
    ctxClose();
    ctxOpenCompare(code, list);
  } else if (act === 'amv') {
    ctxClose();
    ctxOpenSector(code, name);
  } else if (act === 'copy') {
    ctxClose();
    ctxCopy(code);
  } else {
    ctxClose();
  }
}

function bindNavKeys() {
  document.addEventListener('keydown', function (event) {
    if (event.defaultPrevented) return;
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const t = event.target;
    if (t && t.closest && t.closest('input, textarea, select, [contenteditable="true"]')) return;
    const ov = window.__v2Overlay;
    if (ov && typeof ov.top === 'function' && ov.top()) return;
    const menu = document.getElementById('ctx-menu');
    if (menu && !menu.hidden) return;
    if (el.sPanel && !el.sPanel.hidden) return;
    const pool = state.allCards.length ? state.allCards : state.cards;
    const items = navItems(pool);
    if (items.length < 2) return;
    const curKey = state.active ? state.active.key : '';
    let idx = items.findIndex(function (x) { return x.key === curKey; });
    if (idx < 0) idx = 0;
    const step = event.key === 'ArrowDown' ? 1 : -1;
    const next = items[(idx + step + items.length) % items.length];
    if (!next || next.key === curKey) return;
    event.preventDefault();
    selectCard(next.key);
  });
}

// ---------------------------------------------------------------- 启动
function flattenCards(plugins) {
  const cards = [];
  for (const plugin of plugins) {
    if (plugin.enabled === false) continue;
    const fe = plugin.frontend || {};
    for (const card of fe.cards || []) {
      cards.push({
        key: plugin.id + '::' + card.id,
        id: card.id,
        title: card.title || card.id,
        slot: card.slot || 'main',
        order: typeof card.order === 'number' ? card.order : 100,
        plugin: plugin,
        pluginId: plugin.id,
        pluginName: plugin.name || plugin.id,
      });
    }
  }
  cards.sort(function (a, b) { return (a.order - b.order) || a.key.localeCompare(b.key); });
  return cards;
}

async function boot() {
  showBanner('');
  state.modules.clear();
  state.cards = [];
  state.allCards = [];
  state.plugins = [];
  const bootShieldSeq = stageShield.begin('正在初始化工作台…', '正在加载插件清单', true);

  let payload;
  try {
    const res = await fetch('/_plugins', { headers: { Accept: 'application/json' } });
    if (!res.ok) throw new Error('/_plugins -> ' + res.status);
    payload = await res.json();
  } catch (err) {
    stageShield.end(bootShieldSeq);
    console.error('[shell] 读取插件清单失败', err);
    showBanner('读取插件清单失败：' + err.message);
    if (el.railTabs) el.railTabs.textContent = '';
    el.empty.hidden = false;
    el.empty.textContent = '核心未就绪。';
    return;
  }

  state.plugins = Array.isArray(payload.plugins) ? payload.plugins : [];
  state.cards = flattenCards(state.plugins);
  state.allCards = state.cards.slice();

  const wantCard = (new URLSearchParams(location.search).get('card') || '').trim();
  if (wantCard) {
    state.cards = state.cards.filter(function (c) { return c.key === wantCard || c.id === wantCard; });
    document.getElementById('rail').style.display = 'none';
    document.getElementById('main').style.left = '0';
  }
  syncNoteEntry();
  if (el.version) el.version.textContent = payload.core_version ? ('core ' + payload.core_version) : '';

  const errors = Array.isArray(payload.errors) ? payload.errors : [];
  if (errors.length) {
    showBanner('部分插件加载失败（已禁用）：\n' + errors.map(function (e) { return '· ' + e.id + ': ' + e.error; }).join('\n'));
  }

  renderNav();

  if (wantCard && !state.cards.length) {
    stageShield.end(bootShieldSeq);
    el.empty.hidden = true;
    el.stage.append(makeErrorCard('v2 卡不存在：' + wantCard, '请核对 card id（映射写 v2:<卡 id>）'));
    el.title.textContent = wantCard;
    el.sub.textContent = 'v2 单卡视图';
    return;
  }
  if (!state.cards.length) {
    stageShield.end(bootShieldSeq);
    el.empty.hidden = false;
    el.empty.textContent = state.plugins.length ? '已加载插件，但没有声明卡片。' : '暂无插件。';
    el.title.textContent = '面板';
    el.sub.textContent = '';
    return;
  }
  if (wantCard && state.cards.length) {
    await selectCard(state.cards[0].key);
    syncNoteEntry();
    return;
  }
  const firstNav = navItems(state.allCards.length ? state.allCards : state.cards)[0];
  await selectCard(firstNav ? firstNav.key : state.cards[0].key);
  syncNoteEntry();
}

function bindChrome() {
  if (el.railGear) el.railGear.addEventListener('click', toggleSettings);
  if (el.scrim) el.scrim.addEventListener('click', closeSettings);
  if (el.drawerClose) el.drawerClose.addEventListener('click', closeSettings);
  if (el.btnRestart) el.btnRestart.addEventListener('click', doRestart);
  if (el.btnReload) el.btnReload.addEventListener('click', function () {
    boot().catch(function (err) { showBanner('刷新失败：' + err.message); });
  });
}

_applyTheme(state, DEFAULT_FX);
buildThemeSel();
buildFsSeg();
buildFxSeg();
bindChrome();
bindKlineBridge();
bindCardJump();
bindCtxMenu();
bindNavKeys();
bindThemeFromParent();
bindNote().catch(function (err) { console.warn('[shell] 标注模块未就绪', err); });
bindNotesPanel().catch(function (err) { console.warn('[shell] 标注清单面板未就绪', err); });

window.addEventListener('load', function () {
  const before = state.theme;
  buildThemeSel();
  if (before !== state.theme) _applyTheme(state, DEFAULT_FX);
});

refreshStatus();
if (state.statusTimer) clearInterval(state.statusTimer);
state.statusTimer = setInterval(function () {
  if (document.visibilityState !== 'visible') return;
  refreshStatus();
}, 5000);
window.addEventListener('beforeunload', function () {
  stopRefreshTimer();
  if (state.statusTimer) { clearInterval(state.statusTimer); state.statusTimer = null; }
});

loadCaliber().catch(function (err) { console.warn('[shell] 口径状态读取失败', err); });
boot().catch(function (err) {
  console.error('[shell] 启动失败', err);
  showBanner('启动失败：' + err.message);
});
