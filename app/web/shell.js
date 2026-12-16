// 面板 v2 壳：拉取 /_plugins，动态 import 插件 frontend.js，挂载卡片与全局导航/浮层桥。
import { createCaliberController } from './shell_caliber.js';
import { createStageShield, createReqTracker } from './shell_feedback.js';
import { normalizeTheme, readPersistedTheme, readThemeMeta, inferThemeBase, createThemeStudio, bindCruiseRecord, buildFsSeg as _buildFsSeg, buildFxSeg as _buildFxSeg, applyTheme as _applyTheme, pushThemeToFrames as _pushThemeToFrames } from './shell_theme.js';
import { createEvaBattleOverlay } from './shell_battle_eva.js';
import { createStatusController, isOffTradingHours, startStatusLoop, stopStatusLoop } from './shell_status.js';
import { bindSearchController, searchKindOf } from './shell_search.js';
import { createNavController, flattenCards, readPersistedCard, persistActiveCard, resolveInitialCardKey } from './shell_nav.js';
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

const LS_THEMES = ['panel_theme', 'shell_theme'], LS_FSS = ['panel_fs', 'shell_fs'], LS_FXS = ['panel_fx', 'shell_fx'];
const DEFAULT_THEME = 'dark', DEFAULT_FS = 'md', DEFAULT_FX = 'mid', THEME_MSG = 'hana:theme', ASSET_B = '&b=20261125f';
const safeStorage = () => { try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch { return null; } };
const lsGet = (k, fb) => { try { return localStorage.getItem(k) || fb; } catch { return fb; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch { /* ignore */ } };
const lsGetAny = (keys, fb) => { for (const k of keys) { const v = String(lsGet(k, '') || '').trim(); if (v) return v; } return fb; };
const lsSetAll = (keys, v) => { for (const k of keys) lsSet(k, v); };

const URL_PREVIEW_THEME = (new URLSearchParams(location.search).get('theme') || '').trim();
const state = {
  plugins: [], cards: [], allCards: [], modules: new Map(), active: null, selectSeq: 0,
  theme: URL_PREVIEW_THEME ? normalizeTheme(URL_PREVIEW_THEME, DEFAULT_THEME) : readPersistedTheme(safeStorage(), LS_THEMES, DEFAULT_THEME),
  fs: lsGetAny(LS_FSS, DEFAULT_FS), fx: normalizeFx(lsGetAny(LS_FXS, DEFAULT_FX)),
  engineCode: null, statusTimer: null, note: null, notesPanel: null, singleCard: false,
};

const byId = (id) => document.getElementById(id);
const el = { railInk: null, caliberBanner: null, caliberText: null, subtabs: byId('shell-subtabs'), title: byId('main-title'), sub: byId('main-sub'), version: byId('core-version') };
for (const id of 'rail-tabs rail-util-tabs rail-search rail-note rail-notes rail-gear drawer scrim drawer-close theme-seg fs-seg fx-seg stat stat-lab stat-data stat-factor stat-ts stat-hint btn-restart btn-reload svc-msg main stage stage-shield sh-title sh-sub req-pill req-pill-text empty banner s-panel s-input s-body s-close toast'.split(' ')) {
  el[id.replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = byId(id);
}

const { showBanner, loadCaliber, toast, setMsg, makeErrorCard } = createCaliberController(el);
const shellFx = createShellFx({ el, state });
const themeEngine = createThemeEngine({ shellFx, onNotice: toast });
document.addEventListener('panel:toast', (ev) => { const d = ev?.detail, t = typeof d === 'string' ? d : d?.text; if (t) toast(t); });
document.addEventListener('panel:dashboard-slot', (ev) => simBridge?.handleDashboardSlot?.(ev));

const segPills = [];
const { openSettings, closeSettings, toggleSettings, refreshStatus, doRestart } = createStatusController({ el, state, setMsg, onOpenSettings: () => segPills.forEach((p) => p.update({ immediate: true })) });
let bgRefreshDepth = 0, refreshTimer = null, pendingArgs = null, shellAiDrawerCtl = null;
async function runSilent(fn) { bgRefreshDepth += 1; try { return await fn(); } finally { bgRefreshDepth = Math.max(0, bgRefreshDepth - 1); } }
window.__v2ShellRunSilent = runSilent;
const fxOff = () => { if (state.fx === 'off') return true; try { return !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches; } catch { return false; } };
const clearStage = () => { for (const ch of Array.from(el.stage.children)) if (ch !== el.empty && ch.dataset?.keepAlive !== '1') ch.remove(); el.empty.hidden = false; el.empty.textContent = ''; };
const stageShield = createStageShield({ el, fxOff }), _reqInner = createReqTracker({ el, fxOff, getShieldVisible: () => stageShield.visible });
const reqTracker = {
  enter: (kind) => (bgRefreshDepth > 0 ? false : _reqInner.enter(kind)),
  leave(ok) { const r = _reqInner.leave(ok); if (ok && bgRefreshDepth <= 0 && !stageShield.visible) shellFx.pulseTopBar('flash'); return r; },
};
function makeCtx(plugin, card) {
  const base = `/api/p/${encodeURIComponent(plugin.id)}`, args = pendingArgs;
  async function requestJson(method, path, body, init) {
    const url = (path.startsWith('http') || path.startsWith('/api/')) ? path : base + path;
    const opts = method === 'POST' ? { method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) } : { headers: { Accept: 'application/json' } };
    const tracked = reqTracker.enter(method === 'POST' ? 'post' : 'get');
    let ok = false;
    try {
      const res = await fetch(url, Object.assign(opts, init || {})), text = await res.text();
      let data = null; try { data = text ? JSON.parse(text) : null; } catch { data = text; }
      if (!res.ok) { const e = new Error(`${method} ${url} -> ${res.status}: ${data?.detail || text || res.statusText}`); e.status = res.status; e.payload = data; throw e; }
      ok = true; return data;
    } finally { if (tracked) reqTracker.leave(ok); }
  }
  return {
    plugin: { id: plugin.id, name: plugin.name, version: plugin.version },
    card: { id: card.id, title: card.title, args: args },
    api: { base, get: (p, i) => requestJson('GET', p, null, i), post: (p, b, i) => requestJson('POST', p, b, i) },
    log: (...a) => console.log(`[${plugin.id}/${card.id}]`, ...a),
  };
}

const themeStudio = createThemeStudio({ seg: el.themeSeg, state, themeEngine, defaultFx: DEFAULT_FX, themeMsg: THEME_MSG, saveTheme: (t) => lsSetAll(LS_THEMES, t), previewTheme: URL_PREVIEW_THEME, shellFx, segPills, toast });
const buildThemeSel = () => themeStudio.render();
const buildFsSeg = () => _buildFsSeg({ seg: el.fsSeg, state, onPillSync: () => segPills[1]?.update(), onSelect(fs, mark) { state.fs = fs; lsSetAll(LS_FSS, state.fs); mark(); _applyTheme(state, DEFAULT_FX, themeEngine.getActiveTheme()?.base); _pushThemeToFrames(state, THEME_MSG); toast('✓ 字号已切换：' + ({ sm: '小', md: '中', lg: '大' }[fs] || fs)); } });
const buildFxSeg = () => _buildFxSeg({ seg: el.fxSeg, state, defaultFx: DEFAULT_FX, onPillSync: () => segPills[2]?.update(), onSelect(fx, mark) { state.fx = normalizeFx(fx); lsSetAll(LS_FXS, state.fx); mark(); _applyTheme(state, DEFAULT_FX, themeEngine.getActiveTheme()?.base); shellFx.setFx(state.fx); toast('✓ 动效力度：' + ({ off: '关', light: '轻', mid: '标准', vivid: '粒子+' }[state.fx] || state.fx)); } });
function bindThemeFromParent() {
  window.addEventListener('message', (event) => {
    const d = event.data || {};
    if (d.type !== THEME_MSG || (window.parent !== window && event.source !== window.parent)) return;
    if (typeof d.fs === 'string' && d.fs) state.fs = d.fs;
    if (typeof d.theme === 'string' && d.theme) { themeStudio.switchTheme(d.theme, { persist: false, silent: true }); return; }
    _applyTheme(state, DEFAULT_FX, themeEngine.getActiveTheme()?.base); shellFx.syncTheme();
  });
}
async function loadOptionalMod(url, globalKey, label) {
  let mod = null; try { mod = await import(url); } catch (err) { console.warn(`[shell] ${label}加载失败`, err); }
  const obj = mod?.default || window[globalKey] || null;
  return typeof obj?.init === 'function' ? obj : null;
}
const closeOverlaysForNote = () => { closeSettings(); if (el.sPanel && !el.sPanel.hidden) searchCtl.closeSearch(); };
const syncNoteEntry = () => state.note?.syncEntry?.();
async function bindNote() {
  const note = await loadOptionalMod('/static/v2_note.js', '__v2Note', '标注模块');
  return note ? (state.note = note.init({ cardKey: () => state.active?.key || '', onMode: (on) => { if (on) closeOverlaysForNote(); } })) : null;
}
async function bindNotesPanel() {
  const panel = await loadOptionalMod('/static/v2_notes_panel.js', '__v2NotesPanel', '标注清单面板');
  if (!panel) return null;
  return (state.notesPanel = panel.init({ button: el.railNotes, selectCard, toast, onOpen: closeOverlaysForNote, cardKey: () => state.active?.key || '', cardTitle: (key) => (state.allCards.length ? state.allCards : state.cards).find((c) => c.key === key)?.title || '' }));
}

const { renderNav, syncNavActive, bindNavKeys, resolveParentKey, getSubtabDir } = createNavController({ el, state, selectCard, toast });
const simBridge = createSimShellBridge({ el, state, selectCard, syncNavActive, toast });
const keepAlive = createKeepAlivePool();
const stopRefreshTimer = () => { if (refreshTimer) { clearInterval(refreshTimer); refreshTimer = null; } };
const resolveCard = (mod, card) => (Array.isArray(mod?.default?.cards) ? mod.default.cards.find((c) => c?.id === card.id) : null) || null;
async function loadModule(plugin) {
  if (state.modules.has(plugin.id)) return state.modules.get(plugin.id);
  const mod = await import(/* @vite-ignore */ `/plugins/${encodeURIComponent(plugin.id)}/${plugin.frontend.module}?v=${encodeURIComponent(plugin.version || '0')}${ASSET_B}`);
  state.modules.set(plugin.id, mod); return mod;
}
async function unmountActive() {
  if (!state.active) return;
  stopRefreshTimer();
  const cur = state.active; state.active = null;
  try { await cur.card?.unmount?.(); } catch (err) { console.warn('[shell] unmount 失败', cur.key, err); }
  if (cur.host?.parentNode) cur.host.remove();
}
function startRefreshTimer(card) {
  stopRefreshTimer();
  const every = Number(card?.refreshEvery) || 0;
  if (every <= 0 || typeof card.refresh !== 'function') return;
  let inFlight = false;
  refreshTimer = setInterval(async () => {
    if (document.visibilityState !== 'visible' || simBridge.isReplay() || (!card.refreshOffHours && isOffTradingHours(state)) || state.active?.card !== card || inFlight) return;
    inFlight = true;
    try { await runSilent(() => card.refresh()); } catch (err) { console.warn('[shell] refresh 失败', err); } finally { inFlight = false; }
  }, every);
}
function playCardEnter(host) {
  if (!host || fxOff()) return;
  host.classList.remove('is-enter'); void host.offsetWidth; host.classList.add('is-enter');
  setTimeout(() => host?.classList.remove('is-enter'), 260);
}

async function selectCard(key, args) {
  const silent = !!arguments[2]?.silent;
  const meta = (state.allCards.length ? state.allCards : state.cards).find((c) => c.key === key);
  if (!meta) return;
  const sameGrp = !silent && !!state.active && state.active.key !== meta.key && keepAlive.sameGroup(state.active.key, meta.key, resolveParentKey);
  const sameDir = sameGrp ? getSubtabDir(state.active.key, meta.key) : 1;
  const hasArgs = !!(args && typeof args === 'object' && Object.keys(args).length > 0);
  if (sameGrp && !hasArgs && keepAlive.restore(meta, state, el, {
    resolveParentKey, getSubtabDir, fxOff, stopRefreshTimer, startRefreshTimer, syncNavActive, persistActiveCard, runSilent, isReplay: simBridge.isReplay, isOffHours: () => isOffTradingHours(state),
  })) return;
  if (sameGrp && hasArgs) await keepAlive.dropKey(meta.key);

  const seq = ++state.selectSeq; pendingArgs = args || null;
  const shieldSeq = (silent || sameGrp) ? null : stageShield.begin(`正在加载「${meta.title}」…`, '正在等待服务器返回数据');
  if (!silent && !sameGrp) { shellFx.pulseTopBar('busy'); syncNavActive(meta.key); } else if (sameGrp) syncNavActive(meta.key, { immediate: true });
  if (sameGrp) { stopRefreshTimer(); keepAlive.park(state, el.stage ? el.stage.scrollTop : 0, resolveParentKey); }
  else { await unmountActive(); await keepAlive.flushAll(); }
  if (seq !== state.selectSeq) return;
  clearStage(); el.empty.hidden = true;
  if (el.stage && !silent) el.stage.scrollTop = 0;
  if (el.title) el.title.textContent = meta.title;
  document.title = (meta.title ? `${meta.title} · ` : '') + '作战面板 v2';
  if (el.sub) {
    const ct = String(meta.title || '').trim(), pn = String(meta.pluginName || '').trim();
    el.sub.textContent = (pn && pn !== ct) ? `${pn} · ${meta.pluginId || ''}` : String(meta.pluginId || '');
  }
  const host = document.createElement('div');
  host.className = 'card-host'; host.dataset.cardKey = meta.key; el.stage.append(host);
  state.active = { key: meta.key, card: null, host };
  if (!state.singleCard) persistActiveCard(meta.key, { historyObj: history, locationObj: location, storageObj: sessionStorage });
  syncNavActive(silent ? null : meta.key, (silent || sameGrp) ? { immediate: true } : undefined);

  const fail = (title, err, intoHost) => {
    if (seq !== state.selectSeq) { host.remove(); return; }
    if (!silent && !sameGrp) { stageShield.end(shieldSeq); shellFx.pulseTopBar('idle'); }
    syncNavActive(null); console.error('[shell] ' + title, meta.key, err);
    if (intoHost) { host.textContent = ''; host.append(makeErrorCard(title, err)); }
    else { el.stage.append(makeErrorCard(title, err)); state.active = { key: meta.key, card: null, host }; }
  };
  let impl;
  try {
    const mod = await loadModule(meta.plugin);
    if (seq !== state.selectSeq) { host.remove(); return; }
    impl = resolveCard(mod, meta);
    if (!impl) throw new Error('frontend.js 中未找到卡片 id=' + meta.id);
    if (typeof impl.mount !== 'function') throw new Error(`卡片 ${meta.id} 缺少 mount(el, ctx)`);
  } catch (err) { fail(`卡片 ${meta.title} 加载失败`, err, false); return; }

  state.active.card = impl;
  try {
    if (sameGrp) bgRefreshDepth += 1;
    try { await impl.mount(host, makeCtx(meta.plugin, impl)); } finally { if (sameGrp) bgRefreshDepth = Math.max(0, bgRefreshDepth - 1); }
    pendingArgs = null;
    if (seq !== state.selectSeq) { try { await impl.unmount?.(); } catch { /* ignore */ } if (host.parentNode) host.remove(); return; }
    if (sameGrp) { syncNavActive(null, { immediate: true }); playSubtabEnter(host, sameDir, fxOff); }
    else if (!silent) { stageShield.end(shieldSeq); syncNavActive(null); playCardEnter(host); shellFx.pulseTopBar('flash'); shellFx.animateStageEntrance(host); }
    startRefreshTimer(impl);
    try { state.note?.refresh?.(); } catch { /* ignore */ }
  } catch (err) { fail(`卡片 ${meta.title} 渲染失败`, err, true); }
}

const findCardByPlugin = (pid) => (state.allCards.length ? state.allCards : state.cards).find((c) => c.pluginId === pid) || null;
function pickSearchItem(item, ctl) {
  if (!item?.code) return;
  ctl?.pushRecent?.(item); ctl?.closeSearch?.();
  if (searchKindOf(item) === 'sector') {
    const card = findCardByPlugin('sector');
    if (card) { selectCard(card.key); toast('已打开板块卡：' + item.name); } else toast('未装载板块卡：' + item.name);
    return;
  }
  if (findCardByPlugin('kline') && ctxOpenKline(item.code, item.name || '')) { toast(`已打开 K 线：${item.name || ''}（${item.code}）`); return; }
  toast(`已选中 ${item.name}（${item.code}）`);
}
async function launchBattleCruise(pos) {
  searchCtl.closeSearch();
  if (state.theme !== 'galaxy') { await themeStudio.switchTheme('galaxy', { persist: true, silent: true }); buildThemeSel(); toast('🚀 已切入「星河巡礼」紧急出击！'); }
  if (state.fx === 'off' || state.fx === 'light') { state.fx = 'mid'; lsSetAll(LS_FXS, 'mid'); _applyTheme(state, DEFAULT_FX, themeEngine.getActiveTheme()?.base); shellFx.setFx('mid'); buildFxSeg(); }
  requestAnimationFrame(() => shellFx.launchCruise(pos?.x, pos?.y));
}
const evaBattle = createEvaBattleOverlay({ onLaunch: launchBattleCruise, onDismiss: () => searchCtl.closeSearch() });
const searchCtl = bindSearchController({ el, onPickItem: pickSearchItem, closeSettings, onBattleQuery: (on) => (on ? evaBattle.show() : evaBattle.hide()), onBattleLaunch: () => evaBattle.triggerLaunch() });
const noteModeOn = () => !!state.note?.isOn?.();
const { bindKlineBridge, bindCardJump, bindCtxMenu, ctxOpenKline } = initOverlayBridge({
  state, makeCtx, loadModule, selectCard, toast, findCardByPlugin, noteModeOn, getAiMenuMeta: () => shellAiDrawerCtl?.getMenuMeta?.() || null,
});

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
    stageShield.end(bootShieldSeq); console.error('[shell] 读取插件清单失败', err); showBanner('读取插件清单失败：' + err.message);
    if (el.railTabs) el.railTabs.textContent = ''; if (el.railUtilTabs) el.railUtilTabs.textContent = '';
    if (el.subtabs) { el.subtabs.hidden = true; el.subtabs.textContent = ''; }
    el.empty.hidden = false; el.empty.textContent = '核心未就绪。'; return;
  }
  state.plugins = Array.isArray(payload.plugins) ? payload.plugins : [];
  state.cards = flattenCards(state.plugins); state.allCards = state.cards.slice();
  const wantCard = (new URLSearchParams(location.search).get('card') || '').trim();
  state.singleCard = !!wantCard;
  if (wantCard) { state.cards = state.cards.filter((c) => c.key === wantCard || c.id === wantCard); byId('rail').style.display = 'none'; byId('main').style.left = '0'; }
  syncNoteEntry();
  if (el.version) el.version.textContent = payload.core_version ? `core ${payload.core_version}` : '';
  const errors = Array.isArray(payload.errors) ? payload.errors : [];
  if (errors.length) showBanner('部分插件加载失败（已禁用）：\n' + errors.map((e) => `· ${e.id}: ${e.error}`).join('\n'));
  renderNav();
  await simBridge.syncPluginEnabled(state.plugins);
  if (!state.cards.length) {
    stageShield.end(bootShieldSeq); el.empty.hidden = !!wantCard;
    if (wantCard) { el.stage.append(makeErrorCard('v2 卡不存在：' + wantCard, '请核对 card id（映射写 v2:<卡 id>）')); el.title.textContent = wantCard; el.sub.textContent = 'v2 单卡视图'; }
    else { el.empty.textContent = state.plugins.length ? '已加载插件，但没有声明卡片。' : '暂无插件。'; el.title.textContent = '面板'; el.sub.textContent = ''; }
    return;
  }
  const initKey = wantCard ? state.cards[0].key : resolveInitialCardKey({ wantCard, cards: state.cards, allCards: state.allCards, persistedKey: readPersistedCard(location, sessionStorage) });
  const safeInit = (!wantCard && initKey && simBridge.isCardLocked(initKey)) ? 'dashboard::dashboard.main' : initKey;
  if (safeInit) await selectCard(safeInit);
  syncNoteEntry();
}

el.railGear?.addEventListener('click', toggleSettings); el.scrim?.addEventListener('click', closeSettings);
el.drawerClose?.addEventListener('click', closeSettings); el.btnRestart?.addEventListener('click', doRestart);
el.btnReload?.addEventListener('click', () => boot().catch((e) => showBanner('刷新失败：' + e.message)));

_applyTheme(state, DEFAULT_FX, inferThemeBase(state.theme, { meta: readThemeMeta(safeStorage(), state.theme) }));
buildThemeSel(); themeStudio.switchTheme(state.theme, { persist: false, silent: true });
themeEngine.loadCatalog().then(() => themeStudio.syncAfterCatalog());
buildFsSeg(); buildFxSeg(); bindCruiseRecord({ onRecord: buildThemeSel, toast });
segPills.push(shellFx.attachSegPill(el.themeSeg), shellFx.attachSegPill(el.fsSeg), shellFx.attachSegPill(el.fxSeg));
bindKlineBridge(); bindCardJump(); bindCtxMenu();
const isReplay = () => simBridge.isReplay(), isOffHours = () => isOffTradingHours(state);
const hoverCardCtl = initStockHoverCard({ noteModeOn, segPills, attachSegPill: shellFx.attachSegPill });
const shellAiCtl = initShellAi({ openSettings, closeSettings, selectCard, findCardByPlugin, doRestart, toast, state });
shellAiDrawerCtl = initShellAiDrawer({ openSettings: () => shellAiCtl.openSettings(), toast });
const shellLedgerCtl = initShellLedger({ openSettings: () => shellAiCtl.openSettings(), closeSettings, toast });
const newsBannerCtl = initShellNewsBanner({ state, selectCard, openSettings, toast, isReplay, isOffHours });
const dragonBannerCtl = initShellDragonBanner({ state, selectCard, isReplay, isOffHours });

let simClockBusy = false, simClockQueued = false, simClockDetail = null;
async function flushSimClock() {
  if (simClockBusy) return;
  simClockBusy = true;
  try {
    while (simClockQueued) {
      const d = simClockDetail; simClockQueued = false; simClockDetail = null; hoverCardCtl.hide();
      const cur = state.active;
      if (!cur?.key) continue;
      if (!d || d.dateChanged || d.revealChanged) await keepAlive.flushAll();
      try {
        if (typeof cur.card?.onSimClockChange === 'function') await runSilent(() => cur.card.onSimClockChange(d));
        else if (cur.key !== 'sim::sim.main' && (!d || d.dateChanged || d.revealChanged)) await runSilent(() => selectCard(cur.key, null, { silent: true }));
      } catch (err) { console.warn('[shell] sim clock 刷新失败', err); }
    }
  } finally { simClockBusy = false; if (simClockQueued) flushSimClock(); }
}
window.addEventListener('panel:sim-clock-change', (ev) => {
  const d = ev?.detail;
  simClockDetail = (simClockQueued && simClockDetail && d) ? { ...d, prev: simClockDetail.prev, dateChanged: !!(simClockDetail.dateChanged || d.dateChanged), timeChanged: !!(simClockDetail.timeChanged || d.timeChanged), revealChanged: !!(simClockDetail.revealChanged || d.revealChanged) } : (d || null);
  simClockQueued = true; d?._track?.(flushSimClock());
});
bindNavKeys(); bindThemeFromParent();
bindNote().catch((e) => console.warn('[shell] 标注模块未就绪', e));
bindNotesPanel().catch((e) => console.warn('[shell] 标注清单面板未就绪', e));
window.addEventListener('load', () => { if (!themeEngine.isCatalogLoaded()) buildThemeSel(); });
startStatusLoop({ state, refreshStatus });
window.addEventListener('beforeunload', () => {
  stopRefreshTimer(); keepAlive.flushAll(); stopStatusLoop(state);
  [evaBattle, shellFx, hoverCardCtl, shellAiCtl, shellAiDrawerCtl, shellLedgerCtl, newsBannerCtl, dragonBannerCtl, simBridge].forEach((c) => c?.destroy?.());
});
loadCaliber().catch((e) => console.warn('[shell] 口径状态读取失败', e));
boot().catch((e) => { console.error('[shell] 启动失败', e); showBanner('启动失败：' + e.message); });
