// 面板 v2 壳：拉取 /_plugins，动态 import 插件 frontend.js，挂载卡片与全局导航/浮层桥。
import { createCaliberController } from './shell_caliber.js';
import { createStageShield, createReqTracker } from './shell_feedback.js';
import { normalizeTheme, readPersistedTheme, readThemeMeta, inferThemeBase, createThemeStudio, bindCruiseRecord, buildFsSeg as _buildFsSeg, buildFxSeg as _buildFxSeg, applyTheme as _applyTheme, pushThemeToFrames as _pushThemeToFrames } from './shell_theme.js';
import { createEvaBattleOverlay } from './shell_battle_eva.js';
import { createStatusController, isOffTradingHours, startStatusLoop, stopStatusLoop } from './shell_status.js';
import { bindSearchController, searchKindOf } from './shell_search.js';
import { createNavController, navItems, flattenCards, readPersistedCard, persistActiveCard, resolveInitialCardKey } from './shell_nav.js';
import { initOverlayBridge } from './shell_overlays.js';
import { createShellFx, normalizeFx } from './shell_fx.js';
import { createThemeEngine } from './themes/engine.js';
import { initStockHoverCard } from './shell_hover_card.js';
import { createSimShellBridge } from './shell_sim.js';
import { initShellAi } from './shell_ai.js';
import { initShellAiDrawer } from './shell_ai_drawer.js';
import { initShellLedger } from './shell_ledger.js';
import { initShellNewsBanner } from './shell_news_banner.js';
import { initShellDragonBanner } from './shell_dragon_banner.js';
import { createKeepAlivePool, playSubtabEnter } from './shell_keepalive.js';

// 两套 localStorage 键并存（panel_* 旧入口优先，写入两套同步）。
const LS_THEMES = ['panel_theme', 'shell_theme'];
const LS_FSS = ['panel_fs', 'shell_fs'];
const LS_FXS = ['panel_fx', 'shell_fx'];
const DEFAULT_THEME = 'dark';
const DEFAULT_FS = 'md';
const DEFAULT_FX = 'mid';
const THEME_MSG = 'hana:theme';
const ASSET_B = '&b=20261125f';

const URL_PREVIEW_THEME = (new URLSearchParams(location.search).get('theme') || '').trim();
const state = {
  plugins: [],
  cards: [],
  allCards: [],
  modules: new Map(),
  active: null,
  selectSeq: 0,
  theme: URL_PREVIEW_THEME ? normalizeTheme(URL_PREVIEW_THEME, DEFAULT_THEME) : readPersistedTheme(safeStorage(), LS_THEMES, DEFAULT_THEME),
  fs: lsGetAny(LS_FSS, DEFAULT_FS),
  fx: normalizeFx(lsGetAny(LS_FXS, DEFAULT_FX)),
  engineCode: null,
  statusTimer: null,
  note: null,
  notesPanel: null,
  singleCard: false,
};

const byId = (id) => document.getElementById(id);
const el = {
  railTabs: byId('rail-tabs'), railUtilTabs: byId('rail-util-tabs'), subtabs: byId('shell-subtabs'), railInk: null, railSearch: byId('rail-search'), railNote: byId('rail-note'),
  railNotes: byId('rail-notes'), railGear: byId('rail-gear'), drawer: byId('drawer'), scrim: byId('scrim'),
  drawerClose: byId('drawer-close'), themeSeg: byId('theme-seg'), fsSeg: byId('fs-seg'), fxSeg: byId('fx-seg'),
  stat: byId('stat'), statLab: byId('stat-lab'), statData: byId('stat-data'), statFactor: byId('stat-factor'),
  statTs: byId('stat-ts'), statHint: byId('stat-hint'), btnRestart: byId('btn-restart'), btnReload: byId('btn-reload'),
  svcMsg: byId('svc-msg'), main: byId('main'), stage: byId('stage'), stageShield: byId('stage-shield'),
  shTitle: byId('sh-title'), shSub: byId('sh-sub'), reqPill: byId('req-pill'), reqPillText: byId('req-pill-text'),
  empty: byId('empty'), banner: byId('banner'), caliberBanner: null, caliberText: null,
  title: byId('main-title'), sub: byId('main-sub'), version: byId('core-version'),
  sPanel: byId('s-panel'), sInput: byId('s-input'), sBody: byId('s-body'), sClose: byId('s-close'), toast: byId('toast'),
};

function safeStorage() { try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch (err) { return null; } }
function lsGet(key, fallback) { try { return localStorage.getItem(key) || fallback; } catch (err) { return fallback; } }
function lsSet(key, value) { try { localStorage.setItem(key, value); } catch (err) { /* 忽略 */ } }
function lsGetAny(keys, fallback) { for (const key of keys) { const v = String(lsGet(key, '') || '').trim(); if (v) return v; } return fallback; }
function lsSetAll(keys, value) { for (const key of keys) lsSet(key, value); }

const { showBanner, loadCaliber, toast, setMsg, makeErrorCard } = createCaliberController(el);
const shellFx = createShellFx({ el, state });
const themeEngine = createThemeEngine({ shellFx, onNotice: toast });
document.addEventListener('panel:toast', function (ev) {
  const d = ev && ev.detail;
  const txt = typeof d === 'string' ? d : (d && d.text);
  if (txt) toast(txt);
});
document.addEventListener('panel:dashboard-slot', function (ev) {
  if (simBridge && typeof simBridge.handleDashboardSlot === 'function') simBridge.handleDashboardSlot(ev);
});
const segPills = [];
const syncSegPills = function () { segPills.forEach(function (p) { p.update({ immediate: true }); }); };
const { openSettings, closeSettings, toggleSettings, refreshStatus, doRestart } = createStatusController({ el, state, setMsg, onOpenSettings: syncSegPills });

function pluginBase(id) { return '/plugins/' + encodeURIComponent(id) + '/'; }
function clearStage() {
  for (const child of Array.from(el.stage.children)) {
    if (child !== el.empty && !(child.dataset && child.dataset.keepAlive === '1')) child.remove();
  }
  el.empty.hidden = false;
  el.empty.textContent = '';
}

let bgRefreshDepth = 0;
async function runSilent(fn) {
  bgRefreshDepth += 1;
  try { return await fn(); }
  finally { bgRefreshDepth = Math.max(0, bgRefreshDepth - 1); }
}
window.__v2ShellRunSilent = runSilent;
function fxOff() {
  if (state.fx === 'off') return true;
  try { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (err) { return false; }
}
const stageShield = createStageShield({ el, fxOff });
const _reqTrackerInner = createReqTracker({
  el, fxOff, getShieldVisible: function () { return stageShield.visible; },
});
const reqTracker = {
  enter(kind) {
    if (bgRefreshDepth > 0) return false;
    return _reqTrackerInner.enter(kind);
  },
  leave(ok) {
    const r = _reqTrackerInner.leave(ok);
    if (ok && bgRefreshDepth <= 0 && !stageShield.visible) shellFx.pulseTopBar('flash');
    return r;
  },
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
const themeStudio = createThemeStudio({
  seg: el.themeSeg, state, themeEngine, defaultFx: DEFAULT_FX, themeMsg: THEME_MSG,
  saveTheme: function (t) { lsSetAll(LS_THEMES, t); }, previewTheme: URL_PREVIEW_THEME, shellFx, segPills, toast,
});
function buildThemeSel() { themeStudio.render(); }
function buildFsSeg() {
  _buildFsSeg({
    seg: el.fsSeg,
    state,
    onPillSync: function () { if (segPills[1]) segPills[1].update(); },
    onSelect: function (fs, mark) {
      state.fs = fs;
      lsSetAll(LS_FSS, state.fs);
      mark();
      _applyTheme(state, DEFAULT_FX, themeEngine.getActiveTheme()?.base);
      _pushThemeToFrames(state, THEME_MSG);
      toast('✓ 字号已切换：' + ({ sm: '小', md: '中', lg: '大' }[fs] || fs));
    },
  });
}
function buildFxSeg() {
  _buildFxSeg({
    seg: el.fxSeg,
    state,
    defaultFx: DEFAULT_FX,
    onPillSync: function () { if (segPills[2]) segPills[2].update(); },
    onSelect: function (fx, mark) {
      state.fx = normalizeFx(fx);
      lsSetAll(LS_FXS, state.fx);
      mark();
      _applyTheme(state, DEFAULT_FX, themeEngine.getActiveTheme()?.base);
      shellFx.setFx(state.fx);
      toast('✓ 动效力度：' + ({ off: '关', light: '轻', mid: '标准', vivid: '粒子+' }[state.fx] || state.fx));
    },
  });
}
function bindThemeFromParent() {
  window.addEventListener('message', function (event) {
    const d = event.data || {};
    if (d.type !== THEME_MSG) return;
    if (window.parent !== window && event.source !== window.parent) return;
    if (typeof d.fs === 'string' && d.fs) state.fs = d.fs;
    if (typeof d.theme === 'string' && d.theme) {
      themeStudio.switchTheme(d.theme, { persist: false, silent: true });
      return;
    }
    _applyTheme(state, DEFAULT_FX, themeEngine.getActiveTheme()?.base);
    shellFx.syncTheme();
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
const { renderNav, syncNavActive, bindNavKeys, resolveParentKey, getSubtabDir } = createNavController({ el, state, selectCard, toast });
const simBridge = createSimShellBridge({ el, state, selectCard, syncNavActive, toast });
const keepAlive = createKeepAlivePool();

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
  const current = state.active; state.active = null;
  try { if (current.card && typeof current.card.unmount === 'function') await current.card.unmount(); } catch (err) { console.warn('[shell] unmount 失败', current.key, err); }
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
    if (document.visibilityState !== 'visible' || simBridge.isReplay()) return;
    if (!card.refreshOffHours && isOffTradingHours(state)) return;
    if (!state.active || state.active.card !== card || inFlight) return;
    inFlight = true;
    try { await runSilent(function () { return card.refresh(); }); } catch (err) { console.warn('[shell] refresh 失败', err); }
    finally { inFlight = false; }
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
  const silent = !!(arguments[2] && arguments[2].silent);
  const pool = state.allCards.length ? state.allCards : state.cards;
  const meta = pool.find(function (c) { return c.key === key; });
  if (!meta) return;

  const sameGrp = !silent && !!state.active && state.active.key !== meta.key && keepAlive.sameGroup(state.active.key, meta.key, resolveParentKey);
  const sameDir = sameGrp ? getSubtabDir(state.active.key, meta.key) : 1;
  const hasArgs = !!(args && typeof args === 'object' && Object.keys(args).length > 0);
  if (sameGrp && !hasArgs && keepAlive.restore(meta, state, el, { resolveParentKey, getSubtabDir, fxOff, stopRefreshTimer, startRefreshTimer, syncNavActive, persistActiveCard, runSilent, isReplay: simBridge.isReplay, isOffHours: () => isOffTradingHours(state) })) return;
  if (sameGrp && hasArgs) await keepAlive.dropKey(meta.key);

  const seq = ++state.selectSeq;
  pendingArgs = args || null;
  const shieldSeq = (silent || sameGrp) ? null : stageShield.begin('正在加载「' + meta.title + '」…', '正在等待服务器返回数据');
  if (!silent && !sameGrp) { shellFx.pulseTopBar('busy'); syncNavActive(meta.key); }
  else if (sameGrp) syncNavActive(meta.key, { immediate: true });
  if (sameGrp) { stopRefreshTimer(); keepAlive.park(state, el.stage ? el.stage.scrollTop : 0, resolveParentKey); }
  else { await unmountActive(); await keepAlive.flushAll(); }
  if (seq !== state.selectSeq) return;
  clearStage(); el.empty.hidden = true;
  if (el.stage && !silent) el.stage.scrollTop = 0;
  if (el.title) el.title.textContent = meta.title;
  document.title = (meta.title ? meta.title + ' · ' : '') + '作战面板 v2';
  if (el.sub) {
    const ct = String(meta.title || '').trim(), pn = String(meta.pluginName || '').trim();
    el.sub.textContent = (pn && pn !== ct) ? (pn + ' · ' + String(meta.pluginId || '')) : String(meta.pluginId || '');
  }
  const host = document.createElement('div');
  host.className = 'card-host'; host.dataset.cardKey = meta.key;
  el.stage.append(host);
  state.active = { key: meta.key, card: null, host: host };
  if (!state.singleCard) persistActiveCard(meta.key, { historyObj: history, locationObj: location, storageObj: sessionStorage });
  syncNavActive(silent ? null : meta.key, (silent || sameGrp) ? { immediate: true } : undefined);

  let impl;
  try {
    const mod = await loadModule(meta.plugin);
    if (seq !== state.selectSeq) { host.remove(); return; }
    impl = resolveCard(mod, meta);
    if (!impl) throw new Error('frontend.js 中未找到卡片 id=' + meta.id);
    if (typeof impl.mount !== 'function') throw new Error('卡片 ' + meta.id + ' 缺少 mount(el, ctx)');
  } catch (err) {
    if (seq !== state.selectSeq) { host.remove(); return; }
    if (!silent && !sameGrp) { stageShield.end(shieldSeq); shellFx.pulseTopBar('idle'); }
    syncNavActive(null);
    console.error('[shell] 加载卡片失败', meta.key, err);
    el.stage.append(makeErrorCard('卡片 ' + meta.title + ' 加载失败', err));
    state.active = { key: meta.key, card: null, host: host };
    return;
  }

  state.active.card = impl;
  try {
    if (sameGrp) bgRefreshDepth += 1;
    try { await impl.mount(host, makeCtx(meta.plugin, impl)); } finally { if (sameGrp) bgRefreshDepth = Math.max(0, bgRefreshDepth - 1); }
    pendingArgs = null;
    if (seq !== state.selectSeq) {
      try { if (typeof impl.unmount === 'function') await impl.unmount(); } catch (e) { /* 忽略 */ }
      if (host.parentNode) host.remove();
      return;
    }
    if (sameGrp) {
      syncNavActive(null, { immediate: true }); playSubtabEnter(host, sameDir, fxOff);
    } else if (!silent) {
      stageShield.end(shieldSeq);
      syncNavActive(null);
      playCardEnter(host);
      shellFx.pulseTopBar('flash');
      shellFx.animateStageEntrance(host);
    }
    startRefreshTimer(impl);
    if (state.note && typeof state.note.refresh === 'function') { try { state.note.refresh(); } catch (noteErr) { /* 忽略 */ } }
  } catch (err) {
    if (seq !== state.selectSeq) { host.remove(); return; }
    if (!silent && !sameGrp) { stageShield.end(shieldSeq); shellFx.pulseTopBar('idle'); }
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

async function launchBattleCruise(pos) {
  searchCtl.closeSearch();
  if (state.theme !== 'galaxy') { await themeStudio.switchTheme('galaxy', { persist: true, silent: true }); buildThemeSel(); toast('🚀 已切入「星河巡礼」紧急出击！'); }
  if (state.fx === 'off' || state.fx === 'light') { state.fx = 'mid'; lsSetAll(LS_FXS, 'mid'); _applyTheme(state, DEFAULT_FX, themeEngine.getActiveTheme()?.base); shellFx.setFx('mid'); buildFxSeg(); }
  requestAnimationFrame(function () { shellFx.launchCruise(pos && pos.x, pos && pos.y); });
}
const evaBattle = createEvaBattleOverlay({ onLaunch: launchBattleCruise, onDismiss: function () { searchCtl.closeSearch(); } });
const searchCtl = bindSearchController({
  el, onPickItem: pickSearchItem, closeSettings,
  onBattleQuery: function (on) { if (on) evaBattle.show(); else evaBattle.hide(); },
  onBattleLaunch: function () { evaBattle.triggerLaunch(); },
});

function noteModeOn() {
  return !!(state.note && typeof state.note.isOn === 'function' && state.note.isOn());
}

let shellAiDrawerCtl = null;
const { bindKlineBridge, bindCardJump, bindCtxMenu, ctxOpenKline } = initOverlayBridge({
  state, makeCtx, loadModule, selectCard, toast, findCardByPlugin, noteModeOn,
  getAiMenuMeta: function () { return shellAiDrawerCtl ? shellAiDrawerCtl.getMenuMeta() : null; },
});

// ---------------------------------------------------------------- 启动
async function boot() {
  showBanner(''); await keepAlive.flushAll();
  state.modules.clear(); state.cards = []; state.allCards = []; state.plugins = [];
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
    if (el.railUtilTabs) el.railUtilTabs.textContent = '';
    if (el.subtabs) { el.subtabs.hidden = true; el.subtabs.textContent = ''; }
    el.empty.hidden = false;
    el.empty.textContent = '核心未就绪。';
    return;
  }

  state.plugins = Array.isArray(payload.plugins) ? payload.plugins : [];
  state.cards = flattenCards(state.plugins);
  state.allCards = state.cards.slice();

  const wantCard = (new URLSearchParams(location.search).get('card') || '').trim();
  state.singleCard = !!wantCard;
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
  await simBridge.syncPluginEnabled(state.plugins);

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
  const initKey = resolveInitialCardKey({ wantCard, cards: state.cards, allCards: state.allCards, persistedKey: readPersistedCard(location, sessionStorage) });
  const safeInit = (initKey && simBridge.isCardLocked(initKey)) ? 'dashboard::dashboard.main' : initKey;
  if (safeInit) await selectCard(safeInit);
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

const initThemeMeta = readThemeMeta(safeStorage(), state.theme);
_applyTheme(state, DEFAULT_FX, inferThemeBase(state.theme, { meta: initThemeMeta }));
buildThemeSel();
themeStudio.switchTheme(state.theme, { persist: false, silent: true });
themeEngine.loadCatalog().then(function () { return themeStudio.syncAfterCatalog(); });
buildFsSeg();
buildFxSeg();
bindCruiseRecord({ onRecord: buildThemeSel, toast });
segPills.push(shellFx.attachSegPill(el.themeSeg), shellFx.attachSegPill(el.fsSeg), shellFx.attachSegPill(el.fxSeg));
bindChrome();
bindKlineBridge();
bindCardJump();
bindCtxMenu();
const hoverCardCtl = initStockHoverCard({ noteModeOn, segPills, attachSegPill: shellFx.attachSegPill });
const shellAiCtl = initShellAi({ openSettings, closeSettings, selectCard, findCardByPlugin, doRestart, toast, state });
shellAiDrawerCtl = initShellAiDrawer({ openSettings: function () { shellAiCtl.openSettings(); }, toast });
const shellLedgerCtl = initShellLedger({ openSettings: function () { shellAiCtl.openSettings(); }, closeSettings, toast });
const newsBannerCtl = initShellNewsBanner({ state, selectCard, openSettings, toast, isReplay: function () { return simBridge.isReplay(); }, isOffHours: function () { return isOffTradingHours(state); } });
const dragonBannerCtl = initShellDragonBanner({ state, selectCard, isReplay: function () { return simBridge.isReplay(); }, isOffHours: function () { return isOffTradingHours(state); } });
let simClockBusy = false, simClockQueued = false, simClockDetail = null;
async function flushSimClock() {
  if (simClockBusy) return;
  simClockBusy = true;
  try {
    while (simClockQueued) {
      const d = simClockDetail; simClockQueued = false; simClockDetail = null;
      hoverCardCtl.hide();
      const cur = state.active;
      if (!cur || !cur.key) continue;
      if (!d || d.dateChanged || d.revealChanged) await keepAlive.flushAll();
      try {
        if (cur.card && typeof cur.card.onSimClockChange === 'function') {
          await runSilent(function () { return cur.card.onSimClockChange(d); });
        } else if (cur.key !== 'sim::sim.main' && (!d || d.dateChanged || d.revealChanged)) {
          await runSilent(function () { return selectCard(cur.key, null, { silent: true }); });
        }
      } catch (err) { console.warn('[shell] sim clock 刷新失败', err); }
    }
  } finally {
    simClockBusy = false;
    if (simClockQueued) flushSimClock();
  }
}
window.addEventListener('panel:sim-clock-change', function (ev) {
  const d = ev && ev.detail;
  if (simClockQueued && simClockDetail && d) {
    simClockDetail = Object.assign({}, d, {
      prev: simClockDetail.prev,
      dateChanged: !!(simClockDetail.dateChanged || d.dateChanged),
      timeChanged: !!(simClockDetail.timeChanged || d.timeChanged),
      revealChanged: !!(simClockDetail.revealChanged || d.revealChanged),
    });
  } else simClockDetail = d || null;
  simClockQueued = true;
  const p = flushSimClock();
  if (d && typeof d._track === 'function') d._track(p);
});
bindNavKeys();
bindThemeFromParent();
bindNote().catch(function (err) { console.warn('[shell] 标注模块未就绪', err); });
bindNotesPanel().catch(function (err) { console.warn('[shell] 标注清单面板未就绪', err); });
window.addEventListener('load', function () {
  if (!themeEngine.isCatalogLoaded()) buildThemeSel();
});
startStatusLoop({ state, refreshStatus });
window.addEventListener('beforeunload', function () {
  stopRefreshTimer(); keepAlive.flushAll(); evaBattle.destroy(); shellFx.destroy();
  hoverCardCtl.destroy(); shellAiCtl.destroy(); if (shellAiDrawerCtl) shellAiDrawerCtl.destroy(); shellLedgerCtl.destroy(); newsBannerCtl.destroy(); dragonBannerCtl.destroy(); simBridge.destroy(); stopStatusLoop(state);
});
loadCaliber().catch(function (err) { console.warn('[shell] 口径状态读取失败', err); });
boot().catch(function (err) { console.error('[shell] 启动失败', err); showBanner('启动失败：' + err.message); });
