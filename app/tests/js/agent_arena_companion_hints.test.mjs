// app/tests/js/agent_arena_companion_hints.test.mjs · 本页快捷键速查 + 7 天冷却情境小抄单测
// 职责：验证按页面路由过滤快捷键、7 天冷却、实际使用刷新 lastUsedAt、会话全局节流、输入框防打扰、3 秒淡出与右键速查集成。
import test from 'node:test';
if (typeof globalThis.CustomEvent !== 'function') {
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; this.bubbles = Boolean(init.bubbles); }
  };
}
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  COMPANION_HINTS_CSS,
  CONTEXTUAL_HINTS,
  HINT_COOLDOWN_MS,
  HINT_DISPLAY_MS,
  HINT_FADE_MS,
  HINT_GLOBAL_THROTTLE_MS,
  LS_HINTS_KEY,
  ROUTE_SHORTCUTS,
  createCompanionHintController,
  getShortcutsForRoute,
  isEditableElement,
  isHintCoolingDown,
  pickEligibleHint,
  readHintStore,
  renderHintToastHtml,
  renderShortcutCardHtml,
  resolveCurrentRoute,
} from '../../plugins/agent_arena/frontend/companion_hints.js';
import { createCompanionOverlayController } from '../../plugins/agent_arena/frontend/companion_overlay.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(__dirname, '../..');

function makeHarness(opts = {}) {
  const lsMap = new Map(Object.entries(opts.initialLs || {}));
  const storage = {
    getItem: (k) => (lsMap.has(k) ? lsMap.get(k) : null),
    setItem: (k, v) => lsMap.set(k, String(v)),
  };
  const docListeners = new Map();
  const winListeners = new Map();
  const byId = new Map();
  const cardHosts = [];

  function makeEl(tag) {
    const listeners = new Map();
    const attrs = new Map();
    const subQueries = new Map();
    const el = {
      tagName: String(tag || 'DIV').toUpperCase(),
      id: '',
      className: '',
      hidden: false,
      disabled: false,
      textContent: '',
      value: '',
      name: '',
      parentNode: null,
      children: [],
      _htmlWrites: 0,
      style: { display: '', left: '', top: '', transform: '', setProperty() {}, getPropertyValue: () => '' },
      set innerHTML(v) { this._html = String(v || ''); this._htmlWrites += 1; if (!this._html) this.children = []; },
      get innerHTML() { return this._html || this.children.map((c) => c.innerHTML).join(''); },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      removeAttribute(k) { attrs.delete(k); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      hasAttribute(k) { return attrs.has(k); },
      closest(sel) {
        if (sel === '[hidden]') return el.hidden ? el : null;
        if (sel.includes('input') && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return el;
        return null;
      },
      contains(n) { return Boolean(n && (n === el || el.children.some((c) => c.contains?.(n)))); },
      appendChild(ch) { ch.parentNode = el; el.children.push(ch); if (ch.id) byId.set(ch.id, ch); return ch; },
      remove() { if (el.id) byId.delete(el.id); el.parentNode = null; },
      addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
      removeEventListener(t, fn) { const a = listeners.get(t) || [], i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
      emit(t, ev) { for (const fn of (listeners.get(t) || []).slice()) fn(ev); },
      registerSubQuery(sel, node) { subQueries.set(sel, node); },
      querySelector(sel) {
        if (subQueries.has(sel)) return subQueries.get(sel);
        for (const ch of el.children) {
          if (sel.startsWith('.') && String(ch.className || '').split(/\s+/).includes(sel.slice(1))) return ch;
          const hit = ch.querySelector?.(sel);
          if (hit) return hit;
        }
        return null;
      },
    };
    return el;
  }

  const doc = {
    visibilityState: 'visible',
    activeElement: null,
    head: makeEl('HEAD'),
    body: makeEl('BODY'),
    documentElement: makeEl('HTML'),
    createElement: (t) => makeEl(t),
    getElementById: (id) => byId.get(id) || null,
    querySelector: () => null,
    querySelectorAll: (sel) => (sel === '.card-host[data-card-key]' ? cardHosts : []),
    addEventListener(t, fn) { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
    removeEventListener(t, fn) { const a = docListeners.get(t) || [], i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
    dispatchEvent(ev) { for (const fn of (docListeners.get(ev.type) || []).slice()) fn(ev); return true; },
    emit(t, ev) { for (const fn of (docListeners.get(t) || []).slice()) fn(ev); },
  };
  const win = {
    innerWidth: 1440,
    innerHeight: 900,
    location: { hash: opts.hash || '' },
    __v2Overlay: { _top: '', top() { return this._top; } },
    __v2SimShell: { _replay: false, isReplay() { return this._replay; } },
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener(t, fn) { const a = winListeners.get(t) || [], i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
    emit(t, ev) { for (const fn of (winListeners.get(t) || []).slice()) fn(ev); },
  };
  return { win, doc, storage, lsMap, byId, cardHosts, makeEl };
}

function makeFakeClock(startMs = Date.parse('2026-12-20T10:00:00+08:00')) {
  let nowMs = startMs;
  let nextId = 1;
  const timers = new Map();
  const setTimer = (fn, ms) => {
    const id = nextId++;
    timers.set(id, { id, fn, due: nowMs + Math.max(0, Number(ms) || 0) });
    return id;
  };
  const clearTimer = (id) => { timers.delete(id); };
  const advance = (ms) => {
    const target = nowMs + ms;
    while (true) {
      let earliest = null;
      for (const t of timers.values()) {
        if (t.due <= target && (!earliest || t.due < earliest.due || (t.due === earliest.due && t.id < earliest.id))) {
          earliest = t;
        }
      }
      if (!earliest) break;
      nowMs = earliest.due;
      timers.delete(earliest.id);
      earliest.fn();
    }
    nowMs = target;
  };
  return { nowFn: () => nowMs, setTimer, clearTimer, advance, setNow: (ms) => { nowMs = ms; } };
}

test('Route shortcut mapping aligns with real source, filters strictly by active page/overlay, and caps 4-5 items per page', () => {
  // 校验每页数量严格 4~5 条且无空字段
  for (const [route, list] of Object.entries(ROUTE_SHORTCUTS)) {
    assert.ok(list.length >= 4 && list.length <= 5, `route ${route} should have 4-5 shortcuts, got ${list.length}`);
    for (const it of list) {
      assert.ok(Array.isArray(it.keys) && it.keys.length > 0);
      assert.ok(typeof it.desc === 'string' && it.desc.length > 0);
    }
  }

  // 与真实源码 app/plugins/kline/frontend/v2/host.js 对齐：Tab 确实在 3 套指标模板间循环
  const hostSrc = fs.readFileSync(path.join(APP_ROOT, 'plugins/kline/frontend/v2/host.js'), 'utf8');
  assert.match(hostSrc, /if \(k === 'Tab'\)/);
  assert.match(hostSrc, /switchTpl\(n\)/);

  const klineSc = getShortcutsForRoute('kline');
  assert.equal(klineSc.route, 'kline');
  assert.ok(klineSc.items.some((x) => x.keys.includes('Tab') && x.desc.includes('3 套指标模板')));
  assert.equal(klineSc.items.some((x) => x.keys.includes('Alt+1~4')), false, 'K-line shortcuts must not include sim-only keys');

  const simSc = getShortcutsForRoute('sim::sim.main');
  assert.equal(simSc.route, 'sim');
  assert.ok(simSc.items.some((x) => x.keys.includes('Alt+1~4')));
  assert.equal(simSc.items.some((x) => x.keys.includes('Tab')), false, 'Sim shortcuts must not leak K-line Tab');

  const wlSc = getShortcutsForRoute('watchlist::watchlist.main');
  assert.equal(wlSc.route, 'watchlist');
  assert.ok(wlSc.items.some((x) => x.desc.includes('拖股票名到宠物身上')));

  // 动态路由解析优先级：浮层 > 可见 card-host > hash > 时光机回放
  const { win, doc, byId, cardHosts, makeEl } = makeHarness({ hash: '#card=intraday%3A%3Aintraday.main' });
  const hiddenHost = makeEl('DIV');
  hiddenHost.hidden = true;
  hiddenHost.setAttribute('data-card-key', 'event::event.main');
  const activeHost = makeEl('DIV');
  activeHost.setAttribute('data-card-key', 'selection::selection.main');
  cardHosts.push(hiddenHost, activeHost);
  assert.equal(resolveCurrentRoute(doc, win), 'selection');

  win.__v2SimShell._replay = true;
  assert.equal(resolveCurrentRoute(doc, win), 'sim_replay');
  activeHost.setAttribute('data-card-key', 'sim::sim.main');
  assert.equal(resolveCurrentRoute(doc, win), 'sim_replay', 'sim card during active replay must resolve to sim_replay');
  win.__v2SimShell._replay = false;
  assert.equal(resolveCurrentRoute(doc, win), 'sim', 'sim card outside replay must resolve to sim dojo');
  activeHost.setAttribute('data-card-key', 'selection::selection.main');

  const kModal = makeEl('DIV');
  kModal.id = 'klineModal';
  byId.set('klineModal', kModal);
  win.__v2Overlay._top = 'kline';
  assert.equal(resolveCurrentRoute(doc, win), 'kline');

  const html = renderShortcutCardHtml('kline');
  assert.match(html, /K 线工作台 · 快捷键/);
  assert.match(html, /<kbd class="aa-cp-kbd">Tab<\/kbd>/);
  assert.equal(html.includes('Alt+1~4'), false);
});

test('7-day cooldown and actual-usage lastUsedAt extension persist in localStorage', () => {
  const dayMs = 24 * 60 * 60 * 1000;
  const t0 = Date.parse('2026-12-20T10:00:00+08:00');
  assert.equal(HINT_COOLDOWN_MS, 7 * dayMs);

  // 未展示过 -> 不冷却
  assert.equal(isHintCoolingDown(null, t0), false);
  // 刚展示过 -> 7 天内冷却，满 7 天解除
  assert.equal(isHintCoolingDown({ lastShownAt: t0, lastUsedAt: 0 }, t0 + 6 * dayMs + 23 * 3600 * 1000), true);
  assert.equal(isHintCoolingDown({ lastShownAt: t0, lastUsedAt: 0 }, t0 + 7 * dayMs), false);

  // 第 5 天用户实际按过快捷键刷新 lastUsedAt -> 第 8 天（距 lastShownAt 已满 8 天，但距 lastUsedAt 仅 3 天）仍须冷却
  const entry = { lastShownAt: t0, lastUsedAt: t0 + 5 * dayMs };
  assert.equal(isHintCoolingDown(entry, t0 + 8 * dayMs), true);
  assert.equal(isHintCoolingDown(entry, t0 + 12 * dayMs), false);

  // 端到端验证 controller：按 Tab 刷新 lastUsedAt 并顺延 7 天不再打扰
  const { win, doc, storage, byId, makeEl } = makeHarness();
  const kModal = makeEl('DIV');
  kModal.id = 'klineModal';
  byId.set('klineModal', kModal);
  win.__v2Overlay._top = 'kline';

  const clock = makeFakeClock(t0);
  const shown = [];
  const ctl = createCompanionHintController({
    win, doc, storage, nowFn: clock.nowFn, setTimer: clock.setTimer, clearTimer: clock.clearTimer,
    dwellMs: 100, throttleMs: 0, onHintChange: (h) => shown.push(h),
  });

  // 首次进入 K 线：100ms 驻留后弹出 Tab 提示，3000ms 自动淡出并清空
  ctl.syncRoute();
  clock.advance(100);
  assert.equal(shown[shown.length - 1]?.id, 'kline_tab_tpl');
  assert.equal(shown[shown.length - 1]?.fading, false);
  const storeAfterShow = readHintStore(storage);
  assert.equal(storeAfterShow.kline_tab_tpl.lastShownAt, t0 + 100);
  assert.equal(storeAfterShow.kline_tab_tpl.lastUsedAt, 0);

  // 2760ms 进入淡出态，3000ms 彻底消失
  clock.advance(HINT_DISPLAY_MS - HINT_FADE_MS);
  assert.equal(shown[shown.length - 1]?.fading, true);
  clock.advance(HINT_FADE_MS);
  assert.equal(shown[shown.length - 1], null);

  // 第 5 天用户实际按了 Tab -> 刷新 lastUsedAt
  clock.advance(5 * dayMs);
  const usedTs = clock.nowFn();
  doc.emit('keydown', { key: 'Tab', ctrlKey: false, metaKey: false, altKey: false });
  const storeAfterUse = readHintStore(storage);
  assert.equal(storeAfterUse.kline_tab_tpl.lastUsedAt, usedTs);

  // 第 8 天（距首次展示 > 7 天，但距实际使用仅 3 天）：kline_tab_tpl 仍处于冷却，不该再次弹出
  clock.advance(3 * dayMs);
  const pickedDay8 = pickEligibleHint('kline', readHintStore(storage), clock.nowFn());
  assert.notEqual(pickedDay8?.id, 'kline_tab_tpl');

  // 第 12 天（距实际使用满 7 天）：kline_tab_tpl 重新可用
  clock.advance(4 * dayMs);
  const pickedDay12 = pickEligibleHint('kline', readHintStore(storage), clock.nowFn());
  assert.equal(pickedDay12?.id, 'kline_tab_tpl');
  assert.ok(storage.getItem(LS_HINTS_KEY));
  ctl.destroy();
});

test('Global session throttle prevents cross-page rapid hint spam and editable focus suppresses hints', () => {
  const { win, doc, storage, byId, cardHosts, makeEl } = makeHarness();
  const host = makeEl('DIV');
  host.setAttribute('data-card-key', 'watchlist::watchlist.main');
  cardHosts.push(host);

  const clock = makeFakeClock();
  const events = [];
  const ctl = createCompanionHintController({
    win, doc, storage, nowFn: clock.nowFn, setTimer: clock.setTimer, clearTimer: clock.clearTimer,
    dwellMs: 100, onHintChange: (h) => events.push(h),
  });

  // 1. 输入框聚焦时绝不触发小抄
  const inputEl = makeEl('INPUT');
  assert.equal(isEditableElement(inputEl), true);
  doc.activeElement = inputEl;
  ctl.syncRoute();
  clock.advance(200);
  assert.equal(events.length, 0, 'Must not trigger hint while input is focused');

  // 失焦后允许触发 watchlist 的拖拽投喂提示
  doc.activeElement = null;
  ctl.syncRoute(true);
  clock.advance(100);
  assert.equal(events[events.length - 1]?.id, 'drag_feed_pet');

  // 用户在提示展示期间聚焦输入框 -> 立即收起，不抢焦点
  doc.emit('focusin', { target: inputEl });
  assert.equal(events[events.length - 1], null);

  // 2. 切到 K 线页面仅隔 30 秒 -> 虽是另一条未弹过的 hint，仍被会话全局节流拦截
  const kModal = makeEl('DIV');
  kModal.id = 'klineModal';
  byId.set('klineModal', kModal);
  win.__v2Overlay._top = 'kline';
  clock.advance(30 * 1000);
  const countBefore = events.length;
  ctl.syncRoute();
  clock.advance(200);
  assert.equal(events.length, countBefore, 'Global throttle must block second hint within session cooldown');

  // 3. 推进超过全局节流窗口（默认 4 分钟）后再切入 K 线 -> 放行
  clock.advance(HINT_GLOBAL_THROTTLE_MS);
  ctl.syncRoute(true);
  clock.advance(100);
  assert.equal(events[events.length - 1]?.id, 'kline_tab_tpl');

  // 4. 在提示展示中用户直接按 Tab -> 立即收起提示并写入 lastUsedAt
  doc.emit('keydown', { key: 'Tab', ctrlKey: false, metaKey: false, altKey: false });
  assert.equal(events[events.length - 1], null);
  assert.ok(readHintStore(storage).kline_tab_tpl.lastUsedAt > 0);
  ctl.destroy();
});

test('Right-click pet watch menu toggles current-page shortcut card cleanly without breaking Esc, feed-drop, or theme rules', async () => {
  const { win, doc, storage, byId, makeEl } = makeHarness({ hash: '#card=watchlist%3A%3Awatchlist.main' });
  const clock = makeFakeClock();
  const ctl = createCompanionOverlayController({
    win, doc, storage, autoPoll: false,
    nowFn: clock.nowFn, setTimer: clock.setTimer, clearTimer: clock.clearTimer,
    hintDwellMs: 100, hintThrottleMs: 0,
    fetchFn: async () => ({
      ok: true, status: 200,
      json: async () => ({
        ok: true, has_seats: true, active_agent_id: 'cat01',
        seats: [{ agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true }],
        seat: { agent_id: 'cat01', name: '小乔出击', status: 'ONLINE', theme_color: 'violet', chibi_skin: 'gemini', desktop_enabled: true, ap: { remaining: 8, daily_budget: 8 }, bound_session: { state: 'BOUND', session_id: 's1' } },
        companion: { pose_state: 'SNIPER_WATCH', off_hours: false, event_seq: 1 },
      }),
    }),
  });

  await ctl.pollOnce();
  const layer = ctl.getElement();
  const menuSlot = layer.querySelector('.aa-cp-menu-slot');
  const dollHit = { closest: (sel) => (sel === '[data-cp-doll="1"]' ? {} : null) };

  // 在 K 线页面右键打开桌宠菜单，点击「快捷键」极简入口 -> 仅展示 K 线快捷键且零全量重绘
  const kModal = makeEl('DIV');
  kModal.id = 'klineModal';
  byId.set('klineModal', kModal);
  win.__v2Overlay._top = 'kline';

  layer.emit('contextmenu', { target: dollHit, preventDefault() {}, stopPropagation() {} });
  assert.equal(ctl.getState().menuMode, 'watch');
  assert.match(menuSlot.innerHTML, /data-cp-act="toggle-shortcuts"/);
  const writesAfterOpen = menuSlot._htmlWrites;

  const scSlot = makeEl('DIV');
  const scBtn = makeEl('BUTTON');
  menuSlot.registerSubQuery('[data-cp-el="shortcuts-slot"]', scSlot);
  menuSlot.registerSubQuery('[data-cp-act="toggle-shortcuts"]', scBtn);

  const toggleEl = { getAttribute: (k) => (k === 'data-cp-act' ? 'toggle-shortcuts' : null), hasAttribute: () => false };
  layer.emit('click', { target: { closest: (s) => (s === '[data-cp-act]' ? toggleEl : null) }, preventDefault() {}, stopPropagation() {} });
  assert.equal(ctl.getState().shortcutsOpen, true);
  assert.equal(ctl.getState().shortcutsRoute, 'kline');
  assert.equal(menuSlot._htmlWrites, writesAfterOpen, 'toggling shortcuts must surgically patch slot without rewriting menuSlot');
  assert.match(scSlot.innerHTML, /K 线工作台 · 快捷键/);
  assert.match(scSlot.innerHTML, /Tab/);
  assert.equal(scSlot.innerHTML.includes('Alt+1~4'), false);

  // Esc 仍正常关闭右键菜单并重置速查卡
  doc.dispatchEvent({ type: 'keydown', key: 'Escape' });
  assert.equal(ctl.getState().menuOpen, false);
  assert.equal(ctl.getState().shortcutsOpen, false);

  // 主题零裸色 + 零非法动效时长 + 零超限 z-index + 文件行数严格 <= 600
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(COMPANION_HINTS_CSS), false);
  assert.equal(/rgba?\s*\(|hsla?\s*\(/i.test(COMPANION_HINTS_CSS), false);
  assert.equal(/transition:[^;]*\b[1-9]\d*m?s\b/i.test(COMPANION_HINTS_CSS), false);
  assert.equal(/z-index\s*:\s*\d{3,}/i.test(COMPANION_HINTS_CSS), false);
  assert.match(renderHintToastHtml({ id: 'kline_tab_tpl', icon: '⌨️', text: '按 Tab 可循环切换 3 套指标模板', fading: false }), /aa-cp-hint/);
  assert.ok(CONTEXTUAL_HINTS.some((h) => h.text.includes('Tab')));
  assert.ok(CONTEXTUAL_HINTS.some((h) => h.text.includes('拖股票名到宠物身上')));

  // 回到 watchlist 并模拟拖喂动作完成：应刷新 drag_feed_pet 的 lastUsedAt，顺延 7 天不再提示
  win.__v2Overlay._top = '';
  kModal.hidden = true;
  const stockDragNode = {
    getAttribute: (k) => (k === 'data-open-kline' ? '600519.SH' : (k === 'data-open-name' ? '贵州茅台' : '')),
    closest(sel) { return sel.includes('[data-open-kline]') ? this : null; },
    querySelector: () => null,
  };
  const petSt = ctl.getState();
  doc.emit('pointerdown', { pointerId: 77, button: 0, clientX: 100, clientY: 100, target: stockDragNode });
  doc.emit('pointermove', { pointerId: 77, buttons: 1, clientX: petSt.x + 20, clientY: petSt.y + 20, preventDefault() {} });
  doc.emit('pointerup', { pointerId: 77, clientX: petSt.x + 20, clientY: petSt.y + 20 });
  assert.ok(readHintStore(storage).drag_feed_pet?.lastUsedAt > 0, 'Drag-to-feed drop must refresh drag_feed_pet lastUsedAt');

  for (const rel of [
    'plugins/agent_arena/frontend/companion_hints.js',
    'plugins/agent_arena/frontend/companion_frames.js',
    'plugins/agent_arena/frontend/companion_overlay.js',
    'plugins/agent_arena/frontend/companion_pet_instance.js',
  ]) {
    const lineCount = fs.readFileSync(path.join(APP_ROOT, rel), 'utf8').split(/\r?\n/).length;
    assert.ok(lineCount <= 600, `${rel} exceeded 600 lines (${lineCount})`);
  }
  ctl.destroy();
});
