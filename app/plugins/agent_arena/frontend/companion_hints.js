// app/plugins/agent_arena/frontend/companion_hints.js · 本页快捷键速查表 + 7 天冷却情境小抄引擎
// 职责：按当前真实路由/浮层映射提供每页 4–5 个已核验高频快捷键速查卡，并驱动 3 秒淡出非打扰情境小抄。
// 设计初心：用零裸色语义令牌与最小侵入状态机帮助用户自然发现高频快捷键与拖喂能力，避免重复弹窗打扰。
// 数据源与口径：快捷键逐条对齐 app/plugins/kline/frontend/v2/host.js、compare_bind.js、sim/frontend/dojo_view.js、
//   app/web/shell_nav.js、shell_sim_hotkeys.js 及 companion_feed_drag.js 真实监听代码；冷却记录落盘 localStorage。
// 上下游调用：由 companion_frames.js 渲染速查卡与微提示，由 companion_overlay.js 挂接路由切换与使用行为刷新冷却。
import { esc } from '../../../web/shared/format.js';

export const LS_HINTS_KEY = 'v2.aa.companion.hints.v1';
export const HINT_COOLDOWN_MS = 7 * 24 * 60 * 60 * 1000;
export const HINT_GLOBAL_THROTTLE_MS = 4 * 60 * 1000;
export const HINT_DISPLAY_MS = 3000;
export const HINT_FADE_MS = 240;
export const HINT_ROUTE_DWELL_MS = 1200;

const EDITABLE_SEL = 'input, textarea, select, [contenteditable], [contenteditable="true"]';
const CARD_SS_KEY = 'v2.shell.activeCard';

const ROUTE_TITLES = Object.freeze({
  kline: 'K 线工作台',
  compare: '多股并列',
  sim: '模拟道场',
  sim_replay: '时光机回放',
  intraday: '盘中看盘',
  event: '事件与快讯',
  news: '实时快讯',
  sector: '板块视图',
  concept: '概念视图',
  selection: '选股视图',
  watchlist: '自选观察',
  daxiao: '大霄观测台',
  valuation: '个股估值',
  thermometer: '市场温度计',
  review: '盘后复盘',
  dashboard: '仪表盘',
  alert: '预警中心',
  ops: '后台运维',
  perfect_chart: '完美图',
  agent_arena: 'AI 伙伴管理台',
  default: '当前页面',
});

// 每页仅保留 4–5 个经源码核验的高频快捷键/交互，严禁编造不存在的键位
export const ROUTE_SHORTCUTS = Object.freeze({
  kline: Object.freeze([
    Object.freeze({ keys: ['Tab'], desc: '循环切换 3 套指标模板', hintId: 'kline_tab_tpl' }),
    Object.freeze({ keys: ['Space'], desc: '分时与 K 线切换（分屏切焦点）', hintId: 'kline_space_toggle' }),
    Object.freeze({ keys: ['↑', '↓'], desc: '切换同列表上 / 下一只股票' }),
    Object.freeze({ keys: ['D', 'W', 'T'], desc: '切日 / 周 / 分时（[ ] 轮切周期）' }),
    Object.freeze({ keys: ['Ctrl+K'], desc: '呼出搜索框（或直接按 / 与数字）' }),
  ]),
  compare: Object.freeze([
    Object.freeze({ keys: ['PgUp', 'PgDn'], desc: '上 / 下翻页切换标的组', hintId: 'compare_page_keys' }),
    Object.freeze({ keys: ['Space'], desc: '分时与 K 线周期切换' }),
    Object.freeze({ keys: ['↑ ↓ ← →'], desc: '网格弹窗内调整行列组合' }),
    Object.freeze({ keys: ['Esc'], desc: '关闭弹窗或退出多股并列' }),
  ]),
  sim: Object.freeze([
    Object.freeze({ keys: ['→', 'Space'], desc: '推进 1 步 / 短按播放、长按极速', hintId: 'sim_space_turbo' }),
    Object.freeze({ keys: ['B', 'S', 'F'], desc: '半仓买（Shift+B 全仓）/ 半卖 / 清仓' }),
    Object.freeze({ keys: ['1–5'], desc: '切换买入逻辑标签' }),
    Object.freeze({ keys: ['P', 'R'], desc: '存档快照 / 开新盲测局' }),
    Object.freeze({ keys: ['Alt+1~4'], desc: '切换道场 4 大工作区' }),
  ]),
  sim_replay: Object.freeze([
    Object.freeze({ keys: ['Space'], desc: '短按播放 / 暂停，长按极速流逝', hintId: 'sim_space_turbo' }),
    Object.freeze({ keys: ['→'], desc: '单步推进 1 分钟' }),
    Object.freeze({ keys: ['Shift+→'], desc: '快速步进 10 分钟' }),
    Object.freeze({ keys: ['Esc'], desc: '关闭当前浮层或右键菜单' }),
  ]),
  intraday: Object.freeze([
    Object.freeze({ keys: ['↑', '↓'], desc: '左侧导航切换主视图' }),
    Object.freeze({ keys: ['Esc'], desc: '清除分时框选区间或关弹窗' }),
    Object.freeze({ keys: ['左键个股'], desc: '打开 K 线（携带同表 ↑↓ 翻票）' }),
    Object.freeze({ keys: ['拖股票→桌宠'], desc: '拖股票名到宠物身上直接问诊', hintId: 'drag_feed_pet' }),
    Object.freeze({ keys: ['右键桌宠'], desc: '打开看盘陪看面板（左键轻拍唤醒）' }),
  ]),
  watchlist: Object.freeze([
    Object.freeze({ keys: ['↑', '↓'], desc: '左侧导航切换主视图' }),
    Object.freeze({ keys: ['右键个股'], desc: '快速分组、多股并列或问 AI' }),
    Object.freeze({ keys: ['Esc'], desc: '收起分组菜单、弹窗或搜索' }),
    Object.freeze({ keys: ['拖股票→桌宠'], desc: '拖股票名到宠物身上直接问诊', hintId: 'drag_feed_pet' }),
  ]),
  selection: Object.freeze([
    Object.freeze({ keys: ['↑', '↓'], desc: '左侧导航切换主视图' }),
    Object.freeze({ keys: ['Esc'], desc: '收起筛选抽屉、排序栏或状态弹窗' }),
    Object.freeze({ keys: ['左键个股'], desc: '打开 K 线（自动携带同表翻票）' }),
    Object.freeze({ keys: ['拖股票→桌宠'], desc: '拖股票名到宠物身上直接问诊', hintId: 'drag_feed_pet' }),
  ]),
  sector: Object.freeze([
    Object.freeze({ keys: ['↑', '↓'], desc: '左侧导航切换主视图' }),
    Object.freeze({ keys: ['Enter'], desc: '聚焦条目时打开板块详情' }),
    Object.freeze({ keys: ['Esc'], desc: '关闭最上层板块详情或 K 线弹窗' }),
    Object.freeze({ keys: ['拖板块→桌宠'], desc: '拖板块卡片到宠物身上直问身位', hintId: 'drag_feed_pet' }),
  ]),
  concept: Object.freeze([
    Object.freeze({ keys: ['↑', '↓'], desc: '左侧导航切换主视图' }),
    Object.freeze({ keys: ['Enter'], desc: '聚焦条目时切换概念详情' }),
    Object.freeze({ keys: ['Esc'], desc: '关闭当前弹窗或搜索面板' }),
    Object.freeze({ keys: ['拖股票→桌宠'], desc: '拖股票名到宠物身上直接问诊', hintId: 'drag_feed_pet' }),
  ]),
  event: Object.freeze([
    Object.freeze({ keys: ['↑', '↓'], desc: '左侧导航切换主视图' }),
    Object.freeze({ keys: ['Enter'], desc: '确认检索或展开聚焦时间轴节点' }),
    Object.freeze({ keys: ['Esc'], desc: '清空搜索词或关闭快讯详情弹窗' }),
    Object.freeze({ keys: ['拖快讯→桌宠'], desc: '拖快讯到宠物身上直问催化与传导', hintId: 'drag_feed_news' }),
  ]),
  news: Object.freeze([
    Object.freeze({ keys: ['↑', '↓'], desc: '左侧导航切换主视图' }),
    Object.freeze({ keys: ['Enter'], desc: '搜索框内确认关键词过滤' }),
    Object.freeze({ keys: ['Esc'], desc: '清空搜索或关闭快讯详情抽屉' }),
    Object.freeze({ keys: ['拖快讯→桌宠'], desc: '拖快讯到宠物身上判断催化或噪音', hintId: 'drag_feed_news' }),
  ]),
  default: Object.freeze([
    Object.freeze({ keys: ['↑', '↓'], desc: '左侧导航切换主视图（无弹窗时）' }),
    Object.freeze({ keys: ['Esc'], desc: '关闭当前浮层、右键菜单或搜索' }),
    Object.freeze({ keys: ['拖股票→桌宠'], desc: '拖股票、板块或快讯到宠物直问', hintId: 'drag_feed_pet' }),
    Object.freeze({ keys: ['右键桌宠'], desc: '打开看盘陪看面板（点脚跳窗台）' }),
  ]),
});

export const CONTEXTUAL_HINTS = Object.freeze([
  Object.freeze({
    id: 'kline_tab_tpl',
    routes: Object.freeze(['kline']),
    icon: '⌨️',
    text: '按 Tab 可循环切换 3 套指标模板',
    requiresLive: false,
    matchKey: (ev, route) => route === 'kline' && !ev.ctrlKey && !ev.metaKey && !ev.altKey && ev.key === 'Tab',
  }),
  Object.freeze({
    id: 'kline_space_toggle',
    routes: Object.freeze(['kline']),
    icon: '⌨️',
    text: '按 Space 可在分时与 K 线间快速切换',
    requiresLive: false,
    matchKey: (ev, route) => route === 'kline' && !ev.ctrlKey && !ev.metaKey && !ev.altKey && (ev.key === ' ' || ev.code === 'Space'),
  }),
  Object.freeze({
    id: 'compare_page_keys',
    routes: Object.freeze(['compare']),
    icon: '⌨️',
    text: '按 PageUp / PageDown 翻页，Space 切分时',
    requiresLive: false,
    matchKey: (ev, route) => route === 'compare' && !ev.ctrlKey && !ev.metaKey && !ev.altKey && (ev.key === 'PageUp' || ev.key === 'PageDown' || ev.key === ' '),
  }),
  Object.freeze({
    id: 'sim_space_turbo',
    routes: Object.freeze(['sim', 'sim_replay']),
    icon: '⌨️',
    text: '短按 Space 播放/暂停，长按可极速推进',
    requiresLive: false,
    matchKey: (ev, route) => (route === 'sim' || route === 'sim_replay') && !ev.ctrlKey && !ev.metaKey && !ev.altKey && (ev.key === ' ' || ev.code === 'Space'),
  }),
  Object.freeze({
    id: 'drag_feed_news',
    routes: Object.freeze(['event', 'news']),
    icon: '💡',
    text: '拖快讯卡片到宠物身上，可直接问催化与传导',
    requiresLive: true,
    actions: Object.freeze(['feed_drop_news']),
  }),
  Object.freeze({
    id: 'drag_feed_pet',
    routes: Object.freeze(['intraday', 'watchlist', 'selection', 'sector', 'concept', 'daxiao', 'valuation', 'review', 'dashboard', 'default']),
    icon: '💡',
    text: '拖股票名到宠物身上可直接问诊',
    requiresLive: true,
    actions: Object.freeze(['feed_drop', 'feed_drop_news']),
  }),
]);

export const COMPANION_HINTS_CSS = `
.aa-cp-hd-r{margin-left:auto;display:inline-flex;align-items:center;gap:4px;flex:0 0 auto}
.aa-cp-btn.is-active-tool{border-color:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 62%,var(--line));background:var(--accent-bg);color:var(--accent-ink)}
.aa-cp-sc-card{padding:8px 10px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 6%,var(--card2));border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 34%,var(--line-soft));display:flex;flex-direction:column;gap:6px;animation:aaCpPopIn var(--fx-fast) var(--ease-out)}
.aa-cp-sc-hd{display:flex;align-items:center;justify-content:space-between;gap:6px}
.aa-cp-sc-title{font-size:0.71rem;font-weight:700;color:var(--fg-strong);display:inline-flex;align-items:center;gap:5px}
.aa-cp-sc-list{display:flex;flex-direction:column;gap:4px;margin:0;padding:0;list-style:none}
.aa-cp-sc-item{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:0.69rem;line-height:1.35;color:var(--fg)}
.aa-cp-sc-keys{display:inline-flex;align-items:center;gap:3px;flex:0 0 auto}
.aa-cp-kbd{display:inline-flex;align-items:center;justify-content:center;min-width:20px;height:19px;padding:0 5px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card);color:var(--fg-strong);font-family:var(--font-mono);font-size:0.64rem;font-weight:600;line-height:1;box-shadow:var(--card-hairline);white-space:nowrap}
.aa-cp-sc-desc{flex:1 1 auto;min-width:0;color:var(--dim);text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.aa-cp-hint{position:absolute;bottom:calc(100% + 6px);right:0;width:max-content;max-width:258px;padding:5px 10px;border-radius:var(--radius-pill);background:var(--card);border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 44%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline);color:var(--fg-strong);font-size:0.69rem;line-height:1.35;display:inline-flex;align-items:center;gap:5px;pointer-events:none;opacity:1;transition:opacity var(--fx-slow) var(--ease-standard),transform var(--fx-slow) var(--ease-standard);animation:aaCpPopIn var(--fx-fast) var(--ease-out)}
.aa-cp-hint.is-fading{opacity:0;transform:translateY(-3px)}
.aa-cp-layer.is-pop-right .aa-cp-hint{right:auto;left:0}
.aa-cp-layer.is-pop-below .aa-cp-hint{bottom:auto;top:calc(100% + 6px)}
html[data-userfx="off"] .aa-cp-hint,html[data-userfx="off"] .aa-cp-sc-card{animation:none!important;transition:none!important}
@media (prefers-reduced-motion: reduce){.aa-cp-hint,.aa-cp-sc-card{animation:none!important;transition:none!important}}
`;

function isNodeVisible(el) {
  if (!el) return false;
  if (el.hidden === true || el.style?.display === 'none') return false;
  return !el.closest?.('[hidden]');
}

export function isEditableElement(el) {
  if (!el) return false;
  if (el.isContentEditable === true) return true;
  const tag = typeof el.tagName === 'string' ? el.tagName.toUpperCase() : '';
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || Boolean(el.closest?.(EDITABLE_SEL));
}

export function normalizeRouteKey(raw) {
  const s = String(raw || '').trim().toLowerCase();
  if (!s) return 'default';
  const head = s.includes('::') ? s.split('::', 1)[0] : s.split('.', 1)[0];
  if (head === 'kline_compare' || head === 'compare') return 'compare';
  if (head === 'kline') return 'kline';
  if (head === 'sim_replay') return 'sim_replay';
  return ROUTE_TITLES[head] ? head : 'default';
}

function readHashCardRoute(hashStr) {
  const raw = String(hashStr || '');
  const clean = raw.startsWith('#') ? raw.slice(1) : raw;
  const m = clean.match(/(?:^|&)card=([^&]+)/);
  if (!m) return '';
  try { return decodeURIComponent(m[1]).trim(); } catch { return m[1].trim(); }
}

export function resolveCurrentRoute(doc = (typeof document !== 'undefined' ? document : null), win = (typeof window !== 'undefined' ? window : null)) {
  const ovTop = typeof win?.__v2Overlay?.top === 'function' ? String(win.__v2Overlay.top() || '') : '';
  if (ovTop === 'compare' || isNodeVisible(doc?.getElementById?.('klineCompare'))) return 'compare';
  const kModal = doc?.getElementById?.('klineModal');
  if (ovTop === 'kline' || isNodeVisible(kModal)) {
    const cmpPane = kModal?.querySelector?.('[data-el="comparePane"], .klv2-cmp-pane');
    if (isNodeVisible(cmpPane)) return 'compare';
    return 'kline';
  }
  if (ovTop === 'sector' || isNodeVisible(doc?.getElementById?.('sector-modal'))) return 'sector';

  let cardKey = '';
  const hosts = doc?.querySelectorAll?.('.card-host[data-card-key]') || [];
  for (const h of hosts) {
    if (isNodeVisible(h)) { cardKey = String(h.getAttribute?.('data-card-key') || h.dataset?.cardKey || ''); break; }
  }
  if (!cardKey) {
    const sub = doc?.querySelector?.('.shell-subtab.is-active[data-subtab-key]');
    if (sub) cardKey = String(sub.getAttribute?.('data-subtab-key') || sub.dataset?.subtabKey || '');
  }
  if (!cardKey) {
    const rail = doc?.querySelector?.('.rail-btn.active[data-card-key]');
    if (rail) cardKey = String(rail.getAttribute?.('data-card-key') || rail.dataset?.cardKey || '');
  }
  if (!cardKey) cardKey = readHashCardRoute(win?.location?.hash);
  if (!cardKey) {
    try { cardKey = String(win?.sessionStorage?.getItem?.(CARD_SS_KEY) || ''); } catch {}
  }

  const route = normalizeRouteKey(cardKey);
  const inReplay = Boolean(win?.__v2SimShell?.isReplay?.() || doc?.documentElement?.getAttribute?.('data-sim-mode') === 'replay');
  if (route === 'sim') {
    const replayTabOn = Boolean(doc?.querySelector?.('[data-sim-tab="replay"].on'));
    return (inReplay || replayTabOn) ? 'sim_replay' : 'sim';
  }
  if (inReplay) return 'sim_replay';
  return route;
}

export function getShortcutsForRoute(routeKey) {
  const route = normalizeRouteKey(routeKey);
  const items = ROUTE_SHORTCUTS[route] || ROUTE_SHORTCUTS.default;
  return { route, title: ROUTE_TITLES[route] || ROUTE_TITLES.default, items };
}

export function renderShortcutCardHtml(routeKey) {
  const { route, title, items } = getShortcutsForRoute(routeKey);
  const rows = items.map((it) => {
    const keyCaps = it.keys.map((k) => `<kbd class="aa-cp-kbd">${esc(k)}</kbd>`).join('');
    return `<li class="aa-cp-sc-item"><span class="aa-cp-sc-keys">${keyCaps}</span><span class="aa-cp-sc-desc" title="${esc(it.desc)}">${esc(it.desc)}</span></li>`;
  }).join('');
  return `<div class="aa-cp-sc-card" data-cp-shortcuts-route="${esc(route)}" role="region" aria-label="${esc(title)} 快捷键速查"><div class="aa-cp-sc-hd"><span class="aa-cp-sc-title">⌨️ ${esc(title)} · 快捷键</span><button type="button" class="aa-cp-bub-x" data-cp-act="toggle-shortcuts" aria-label="收起快捷键速查">✕</button></div><ul class="aa-cp-sc-list">${rows}</ul></div>`;
}

export function renderHintToastHtml(hint, tcCls = '') {
  if (!hint || !hint.text) return '';
  const fadeCls = hint.fading ? ' is-fading' : '';
  return `<div class="aa-cp-hint ${tcCls}${fadeCls}" role="status" aria-live="polite" data-cp-hint-id="${esc(hint.id || '')}"><span aria-hidden="true">${esc(hint.icon || '💡')}</span><span>${esc(hint.text)}</span></div>`;
}

export function readHintStore(storage = (typeof localStorage !== 'undefined' ? localStorage : null)) {
  try {
    const raw = storage?.getItem?.(LS_HINTS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    const map = parsed?.hints && typeof parsed.hints === 'object' ? parsed.hints : (parsed && typeof parsed === 'object' ? parsed : {});
    const clean = {};
    for (const [k, v] of Object.entries(map)) {
      if (!v || typeof v !== 'object') continue;
      const lastShownAt = Number(v.lastShownAt) || 0;
      const lastUsedAt = Number(v.lastUsedAt) || 0;
      if (lastShownAt > 0 || lastUsedAt > 0) clean[k] = { lastShownAt, lastUsedAt };
    }
    return clean;
  } catch { return {}; }
}

export function writeHintStore(storage, hintsMap) {
  try { storage?.setItem?.(LS_HINTS_KEY, JSON.stringify({ v: 1, hints: hintsMap || {} })); } catch {}
}

export function isHintCoolingDown(entry, nowMs = Date.now(), cooldownMs = HINT_COOLDOWN_MS) {
  if (!entry || typeof entry !== 'object') return false;
  const lastTouch = Math.max(Number(entry.lastShownAt) || 0, Number(entry.lastUsedAt) || 0);
  return lastTouch > 0 && (nowMs - lastTouch) < cooldownMs;
}

export function pickEligibleHint(routeKey, hintsMap, nowMs = Date.now(), opts = {}) {
  const route = normalizeRouteKey(routeKey);
  const cooldownMs = Number(opts.cooldownMs) > 0 ? Number(opts.cooldownMs) : HINT_COOLDOWN_MS;
  const isReplayOrBlind = Boolean(opts.isReplayOrBlind);
  for (const h of CONTEXTUAL_HINTS) {
    if (!h.routes.includes(route)) continue;
    if (h.requiresLive && isReplayOrBlind) continue;
    if (isHintCoolingDown(hintsMap?.[h.id], nowMs, cooldownMs)) continue;
    return h;
  }
  return null;
}

export function createCompanionHintController(cfg = {}) {
  const win = cfg.win !== undefined ? cfg.win : (typeof window !== 'undefined' ? window : null);
  const doc = cfg.doc !== undefined ? cfg.doc : (typeof document !== 'undefined' ? document : null);
  const storage = cfg.storage !== undefined ? cfg.storage : (typeof localStorage !== 'undefined' ? localStorage : null);
  const nowFn = cfg.nowFn || (() => Date.now());
  const setTimer = cfg.setTimer || ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = cfg.clearTimer || ((id) => clearTimeout(id));
  const cooldownMs = Number(cfg.cooldownMs) > 0 ? Number(cfg.cooldownMs) : HINT_COOLDOWN_MS;
  const throttleMs = Number(cfg.throttleMs) >= 0 ? Number(cfg.throttleMs) : HINT_GLOBAL_THROTTLE_MS;
  const displayMs = Number(cfg.displayMs) > 0 ? Number(cfg.displayMs) : HINT_DISPLAY_MS;
  const dwellMs = Number(cfg.dwellMs) >= 0 ? Number(cfg.dwellMs) : HINT_ROUTE_DWELL_MS;
  const isEnabled = cfg.isEnabled || (() => true);
  const canShowHint = cfg.canShowHint || (() => true);
  const isReplayOrBlind = cfg.isReplayOrBlind || (() => false);
  const onHintChange = cfg.onHintChange || (() => {});
  const onRouteChange = cfg.onRouteChange || (() => {});

  let destroyed = false;
  let lastRoute = '';
  let lastGlobalShownAt = 0;
  let activeHint = null;
  let dwellTimer = null;
  let fadeTimer = null;
  let hideTimer = null;
  let routeCheckTimer = null;

  function clearDwell() { if (dwellTimer) { clearTimer(dwellTimer); dwellTimer = null; } }
  function clearRouteCheck() { if (routeCheckTimer) { clearTimer(routeCheckTimer); routeCheckTimer = null; } }
  function scheduleRouteCheck(delayMs = 40) {
    clearRouteCheck();
    routeCheckTimer = setTimer(() => { routeCheckTimer = null; if (!destroyed) syncRoute(); }, delayMs);
  }
  function clearDisplayTimers() {
    if (fadeTimer) { clearTimer(fadeTimer); fadeTimer = null; }
    if (hideTimer) { clearTimer(hideTimer); hideTimer = null; }
  }

  function clearActiveHint() {
    clearDisplayTimers();
    if (activeHint) {
      activeHint = null;
      onHintChange(null);
    }
  }

  function isGloballyThrottled(nowMs) {
    return lastGlobalShownAt > 0 && (nowMs - lastGlobalShownAt) < throttleMs;
  }

  function updateEntry(hintId, patch) {
    if (!hintId) return;
    const store = readHintStore(storage);
    const prev = store[hintId] || { lastShownAt: 0, lastUsedAt: 0 };
    store[hintId] = {
      lastShownAt: patch.lastShownAt !== undefined ? Number(patch.lastShownAt) || 0 : prev.lastShownAt,
      lastUsedAt: patch.lastUsedAt !== undefined ? Number(patch.lastUsedAt) || 0 : prev.lastUsedAt,
    };
    writeHintStore(storage, store);
  }

  function markHintUsed(hintId) {
    if (!hintId) return false;
    const nowMs = nowFn();
    const prevUsed = Number(readHintStore(storage)?.[hintId]?.lastUsedAt) || 0;
    if (prevUsed <= 0 || (nowMs - prevUsed) >= 60000) {
      updateEntry(hintId, { lastUsedAt: nowMs });
    }
    if (activeHint?.id === hintId) clearActiveHint();
    return true;
  }

  function markActionUsed(actionName) {
    const act = String(actionName || '').trim();
    if (!act) return 0;
    let count = 0;
    for (const h of CONTEXTUAL_HINTS) {
      if (Array.isArray(h.actions) && h.actions.includes(act)) {
        markHintUsed(h.id);
        count += 1;
      }
    }
    return count;
  }

  function tryShowForRoute(routeOverride) {
    if (destroyed || !isEnabled() || doc?.visibilityState === 'hidden') return null;
    if (isEditableElement(doc?.activeElement)) return null;
    if (!canShowHint()) return null;
    const nowMs = nowFn();
    if (isGloballyThrottled(nowMs)) return null;
    const route = normalizeRouteKey(routeOverride || resolveCurrentRoute(doc, win));
    const store = readHintStore(storage);
    const candidate = pickEligibleHint(route, store, nowMs, { cooldownMs, isReplayOrBlind: isReplayOrBlind() });
    if (!candidate) return null;

    updateEntry(candidate.id, { lastShownAt: nowMs });
    lastGlobalShownAt = nowMs;
    clearDisplayTimers();
    activeHint = { id: candidate.id, icon: candidate.icon, text: candidate.text, route, fading: false };
    onHintChange(activeHint);

    const fadeDelay = Math.max(0, displayMs - HINT_FADE_MS);
    if (fadeDelay > 0 && fadeDelay < displayMs) {
      fadeTimer = setTimer(() => {
        fadeTimer = null;
        if (!destroyed && activeHint?.id === candidate.id) {
          activeHint = { ...activeHint, fading: true };
          onHintChange(activeHint);
        }
      }, fadeDelay);
    }
    hideTimer = setTimer(() => {
      hideTimer = null;
      if (!destroyed && activeHint?.id === candidate.id) {
        activeHint = null;
        onHintChange(null);
      }
    }, displayMs);
    return activeHint;
  }

  function scheduleForRoute(route) {
    clearDwell();
    if (destroyed || !isEnabled()) return;
    if (dwellMs <= 0) { tryShowForRoute(route); return; }
    dwellTimer = setTimer(() => {
      dwellTimer = null;
      if (destroyed || !isEnabled()) return;
      const liveRoute = resolveCurrentRoute(doc, win);
      if (liveRoute === route) tryShowForRoute(liveRoute);
    }, dwellMs);
  }

  function syncRoute(forceSchedule = false) {
    if (destroyed || !isEnabled()) return lastRoute;
    const cur = resolveCurrentRoute(doc, win);
    if (cur !== lastRoute) {
      const prev = lastRoute;
      lastRoute = cur;
      if (activeHint && activeHint.route !== cur) clearActiveHint();
      if (prev) onRouteChange(cur, prev);
      scheduleForRoute(cur);
    } else if (forceSchedule && !activeHint) {
      scheduleForRoute(cur);
    }
    return cur;
  }

  function isKlinePureIntraday() {
    const km = doc?.getElementById?.('klineModal');
    if (!km) return false;
    const cPane = km.querySelector?.('[data-el="candlePane"]');
    const iPane = km.querySelector?.('[data-el="intradayPane"]');
    return Boolean(cPane && !isNodeVisible(cPane) && isNodeVisible(iPane));
  }

  const onDocKeyDown = (ev) => {
    if (destroyed || !isEnabled()) return;
    if (isEditableElement(ev?.target) || isEditableElement(doc?.activeElement)) {
      if (activeHint) clearActiveHint();
      return;
    }
    const route = resolveCurrentRoute(doc, win);
    for (const h of CONTEXTUAL_HINTS) {
      if (h.id === 'kline_tab_tpl' && isKlinePureIntraday()) continue;
      if (typeof h.matchKey === 'function' && h.matchKey(ev, route)) markHintUsed(h.id);
    }
    if (ev?.key === 'Escape' || ev?.key === 'ArrowUp' || ev?.key === 'ArrowDown') {
      scheduleRouteCheck(60);
    }
  };

  const onDocFocusIn = (ev) => {
    if (destroyed || !activeHint) return;
    if (isEditableElement(ev?.target)) clearActiveHint();
  };

  const onRouteTrigger = () => {
    if (destroyed || !isEnabled()) return;
    scheduleRouteCheck(40);
  };

  const docEvs = [
    ['keydown', onDocKeyDown],
    ['focusin', onDocFocusIn],
    ['click', onRouteTrigger],
    ['panel:open-kline', onRouteTrigger],
    ['panel:open-card', onRouteTrigger],
    ['panel:open-sector', onRouteTrigger],
  ];
  const winEvs = [
    ['hashchange', onRouteTrigger],
    ['panel:sim-clock-change', onRouteTrigger],
  ];
  docEvs.forEach(([t, fn]) => doc?.addEventListener?.(t, fn));
  winEvs.forEach(([t, fn]) => win?.addEventListener?.(t, fn));

  function clear() {
    clearDwell();
    clearRouteCheck();
    clearActiveHint();
  }

  function destroy() {
    destroyed = true;
    clear();
    docEvs.forEach(([t, fn]) => doc?.removeEventListener?.(t, fn));
    winEvs.forEach(([t, fn]) => win?.removeEventListener?.(t, fn));
  }

  return {
    syncRoute,
    tryShowForRoute,
    markHintUsed,
    markActionUsed,
    clear,
    destroy,
    getCurrentRoute: () => resolveCurrentRoute(doc, win),
    getCurrentShortcuts: () => getShortcutsForRoute(resolveCurrentRoute(doc, win)),
    getState: () => ({
      route: lastRoute || resolveCurrentRoute(doc, win),
      activeHint: activeHint ? { ...activeHint } : null,
      lastGlobalShownAt,
      store: readHintStore(storage),
    }),
  };
}
