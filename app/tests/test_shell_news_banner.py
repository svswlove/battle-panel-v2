# -*- coding: utf-8 -*-
"""panel-v2 全局提示设置（侧栏抽屉）与全站实时快讯顶部居中横幅契约与 Node 行为单测。

职责：
    1. 静态契约守门：校验 shell_news_banner.js / shell_news_banner_view.js /
       shell_news_banner.css / shell.js / shell.html / shell.css 的行数上限、
       零裸色、合法 CSS token、动效降级、data-un="1" 与「侧栏仅全局提示设置、快讯专属配置在快讯页」边界；
    2. Node 行为单测：覆盖全局/快讯偏好分离与旧键迁移、默认 S+A 范围、基线静默、
       多条优先级聚合、跨源 cluster_uids/group_id 去重与 A->S 升级补弹、
       30 分钟新鲜度保护、仅限浏览器前台弹出（foregroundOnly）、后台桌面通知与提示音协同、
       事件桥（panel:news-banner-config / panel:news-banner-state / panel:open-global-alert-settings）、
       横幅 ⚙ 跳转事件页并展开快讯横幅设置、时光机回放防剧透、事件页在看抑制、
       30 分钟静音、详情浮层 + AI 随手问、404 自禁用、503 静默重试与 destroy 清理。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "app" / "web"
BANNER_JS = WEB / "shell_news_banner.js"
VIEW_JS = WEB / "shell_news_banner_view.js"
BANNER_CSS = WEB / "shell_news_banner.css"
SHELL_JS = WEB / "shell.js"
SHELL_CSS = WEB / "shell.css"
SHELL_HTML = WEB / "shell.html"
THEMES_CSS = WEB / "themes.css"
NODE_BIN = shutil.which("node")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- 静态契约检查


def test_news_banner_modules_and_css_contract() -> None:
    """新模块 <= 600 行、零裸色、零非法 token、零硬编码动效时长、含降级与 data-un。"""
    for path in (BANNER_JS, VIEW_JS, BANNER_CSS):
        assert path.is_file(), f"缺少文件: {path}"

    assert len(_read(BANNER_JS).splitlines()) <= 600
    assert len(_read(VIEW_JS).splitlines()) <= 600
    assert len(_read(SHELL_JS).splitlines()) <= 600

    for path in (BANNER_JS, VIEW_JS, BANNER_CSS):
        src = _read(path)
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src), f"{path.name} 出现裸 hex"
        assert not re.findall(r"(?:rgba?|hsla?)\([^)]*\)", src), f"{path.name} 出现裸 rgb/hsl"
        assert "::-webkit-scrollbar" not in src, f"{path.name} 禁止覆写滚动条"
        assert not re.search(r"===\s*['\"](?:dark|light|eyecare)['\"]", src), f"{path.name} 禁止按具体主题名分支"

    css = _read(BANNER_CSS)
    assert not re.findall(r"(?:transition|animation)[^;{}]*\b[1-9]\d*(?:\.\d+)?m?s\b", css), (
        "shell_news_banner.css 出现硬编码非零动效时长"
    )
    assert 'html[data-userfx="off"]' in css
    assert "prefers-reduced-motion" in css

    known_tokens = set(re.findall(r"(--[a-z0-9-]+)\s*:", _read(THEMES_CSS) + "\n" + _read(SHELL_CSS) + "\n" + css))
    used_tokens = set(re.findall(r"var\((--[a-z0-9-]+)", css))
    missing = sorted(t for t in used_tokens if t not in known_tokens)
    assert not missing, f"shell_news_banner.css 引用未定义 token: {missing}"

    banner_src = _read(BANNER_JS)
    assert "data-un" in banner_src
    assert "export function playNewsChime" in banner_src
    assert "export function initShellNewsBanner" in banner_src


def test_shell_wiring_and_markup_for_news_banner() -> None:
    """侧栏抽屉只放「全局提示设置」（不含快讯专属范围/预览控件）；CSS/JS 接线完整。"""
    html = _read(SHELL_HTML)
    for marker in (
        'href="/static/shell_news_banner.css"',
        'id="sec-global-alert"',
        'id="global-alert-fold"',
        'id="ga-status-pill"',
        'id="ga-fg-btn"',
        'id="ga-sound-btn"',
        'id="ga-desk-btn"',
        'id="ga-desk-hint"',
    ):
        assert marker in html, f"shell.html 缺少全局提示设置标记: {marker}"

    # 快讯专属设置已迁入快讯页，不得膨胀侧栏抽屉
    for removed in ('id="nb-scope-seg"', 'id="nb-test-btn"', 'id="news-banner-fold"'):
        assert removed not in html, f"shell.html 不应再保留快讯专属控件: {removed}"

    assert "--z-news-banner:206;" in _read(SHELL_CSS)
    shell_js = _read(SHELL_JS)
    assert "initShellNewsBanner" in shell_js
    assert ("newsBannerCtl.destroy()" in shell_js) or ("newsBannerCtl" in shell_js and "destroy?.()" in shell_js)


# ---------------------------------------------------------------- Node 行为单测


_NODE_UNIT_SCRIPT = r"""
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const viewMod = await import(pathToFileURL(process.argv[1]).href);
const ctlMod = await import(pathToFileURL(process.argv[2]).href);

const {
  DEFAULT_PREFS,
  LS_GLOBAL_PREFS,
  LS_PREFS,
  normalizePrefs,
  buildLatestUrl,
  pickAlertCandidates,
  desktopNotificationPayload,
  globalStatusPillText,
} = viewMod;
const { initShellNewsBanner } = ctlMod;

// 1. Pure helpers: normalizePrefs, buildLatestUrl, globalStatusPillText
assert.deepEqual(normalizePrefs(null), { scope: 'sa', foregroundOnly: false, sound: false, desktopNotify: false });
assert.equal(normalizePrefs({ scope: 'invalid' }).scope, 'sa');
assert.equal(buildLatestUrl({ scope: 'off' }, ''), null);
assert.equal(buildLatestUrl({ scope: 'sa' }, ''), '/api/p/news/latest?grades=S%2CA&limit=40');
assert.equal(buildLatestUrl({ scope: 's' }, '20261215:100:5'), '/api/p/news/latest?grades=S&limit=40&cursor=20261215%3A100%3A5');
assert.equal(buildLatestUrl({ scope: 'mine' }, ''), '/api/p/news/latest?grades=S%2CA&mine_only=true&limit=40');
assert.equal(globalStatusPillText({ foregroundOnly: false, sound: false, desktopNotify: false }, 'default'), '默认静默');
assert.equal(globalStatusPillText({ foregroundOnly: true, sound: true, desktopNotify: true }, 'granted'), '仅前台 · 提示音 · 桌面通知');

// 2. Pure helpers: pickAlertCandidates (baseline, priority, dedup, A->S upgrade, freshness, B/C exclusion)
const T = 1797300000;
const seen = new Map();
const baseRows = [
  { uid: 'cls:1', cluster_uids: ['cls:1'], group_id: 10, grade: 'S', mine: false, source_ts: T - 60, title_show: '基线S' },
  { uid: 'em:2', cluster_uids: ['em:2'], group_id: null, grade: 'A', mine: false, source_ts: T - 30, title_show: '基线A' },
];
assert.deepEqual(pickAlertCandidates(baseRows, seen, DEFAULT_PREFS, T, { baseline: true }), []);

const nextRows = [
  { uid: 'em:1b', cluster_uids: ['cls:1', 'em:1b'], group_id: 10, grade: 'S', mine: false, source_ts: T + 10, title_show: '同簇转载' },
  { uid: 'em:2', cluster_uids: ['em:2', 'cls:2b'], group_id: 11, grade: 'S', mine: false, source_ts: T - 30, title_show: '基线A升S' },
  { uid: 'em:3', cluster_uids: ['em:3'], grade: 'A', mine: false, source_ts: T + 20, title_show: '新A' },
  { uid: 'cls:4', cluster_uids: ['cls:4'], grade: 'S', mine: true, source_ts: T + 15, title_show: '我的票S' },
  { uid: 'cls:old', cluster_uids: ['cls:old'], grade: 'S', mine: false, source_ts: T - 3600, title_show: '旧条' },
  { uid: 'cls:b', cluster_uids: ['cls:b'], grade: 'B', mine: true, source_ts: T + 25, title_show: 'B条' },
  { uid: 'cls:c', cluster_uids: ['cls:c'], grade: 'C', mine: false, source_ts: T + 25, title_show: 'C条' },
];
const picked = pickAlertCandidates(nextRows, seen, DEFAULT_PREFS, T + 30, { baseline: false });
assert.deepEqual(picked.map((r) => r.uid), ['cls:4', 'em:2', 'em:3']);
assert.equal(picked[1].upgraded, true);
assert.deepEqual(pickAlertCandidates(nextRows, seen, DEFAULT_PREFS, T + 40, { baseline: false }), []);

const np = desktopNotificationPayload(picked);
assert.ok(np.title.includes('S 必看') && np.title.includes('我的票'));
assert.ok(np.body.includes('我的票S') && np.body.includes('另有 2 条新快讯'));

// 3. Fake DOM + timers + Notification + AudioContext
class FakeEl {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.id = '';
    this.className = '';
    this.attrs = new Map();
    this.dataset = {};
    this.style = {};
    this.hidden = false;
    this.open = false;
    this.children = [];
    this.parentElement = null;
    this.parentNode = null;
    this._innerHTML = '';
    this._text = '';
    this.listeners = new Map();
    const self = this;
    this.classList = {
      add(c) { const s = new Set((self.className || '').split(/\s+/).filter(Boolean)); s.add(c); self.className = Array.from(s).join(' '); },
      remove(c) { const s = new Set((self.className || '').split(/\s+/).filter(Boolean)); s.delete(c); self.className = Array.from(s).join(' '); },
      toggle(c, f) {
        const s = new Set((self.className || '').split(/\s+/).filter(Boolean));
        if (f === undefined) { if (s.has(c)) s.delete(c); else s.add(c); }
        else if (f) s.add(c); else s.delete(c);
        self.className = Array.from(s).join(' ');
      },
      contains(c) { return (self.className || '').split(/\s+/).includes(c); },
    };
  }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(v) { this._innerHTML = String(v == null ? '' : v); }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v == null ? '' : v); }
  setAttribute(k, v) { this.attrs.set(k, String(v)); }
  getAttribute(k) { return this.attrs.has(k) ? this.attrs.get(k) : null; }
  appendChild(c) { c.parentElement = this; c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentElement = null; c.parentNode = null; }
  querySelector(sel) { return sel === '.nb-prog-bar' ? { style: {} } : null; }
  closest(sel) {
    if (sel === '[data-nb-act]' && this.attrs.has('data-nb-act')) return this;
    if (sel === '[data-nb-modal]' && this.attrs.has('data-nb-modal')) return this;
    if (sel === '[data-nb-pick-uid]' && this.attrs.has('data-nb-pick-uid')) return this;
    if (sel === '[data-open-kline]' && this.attrs.has('data-open-kline')) return this;
    return null;
  }
  scrollIntoView() {}
  addEventListener(ev, fn) { if (!this.listeners.has(ev)) this.listeners.set(ev, []); this.listeners.get(ev).push(fn); }
  removeEventListener(ev, fn) { const a = this.listeners.get(ev); if (!a) return; const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); }
  emit(ev, payload) { for (const fn of (this.listeners.get(ev) || []).slice()) fn(payload); }
}

const store = new Map();
// Pre-seed legacy combined prefs to test automatic migration to panel_global_alert_prefs_v1
store.set(LS_PREFS, JSON.stringify({ scope: 'sa', foregroundOnly: false, sound: false, desktopNotify: false }));

const docListeners = new Map();
const winListeners = new Map();
const dispatchedEvents = [];
const body = new FakeEl('body');

const fold = new FakeEl('details'); fold.id = 'global-alert-fold';
const pill = new FakeEl('span'); pill.id = 'ga-status-pill';
const fgBtn = new FakeEl('button'); fgBtn.id = 'ga-fg-btn';
const soundBtn = new FakeEl('button'); soundBtn.id = 'ga-sound-btn';
const deskBtn = new FakeEl('button'); deskBtn.id = 'ga-desk-btn';
const deskHint = new FakeEl('small'); deskHint.id = 'ga-desk-hint';
for (const n of [fold, pill, fgBtn, soundBtn, deskBtn, deskHint]) body.appendChild(n);

const findById = (id) => {
  const stack = [body];
  while (stack.length) {
    const n = stack.pop();
    if (n.id === id) return n;
    for (const c of n.children) stack.push(c);
  }
  return null;
};

let newsPaneVisible = false;
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, String(v)); },
  removeItem: (k) => { store.delete(k); },
};
globalThis.CustomEvent = class CustomEvent { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
globalThis.document = {
  body,
  visibilityState: 'visible',
  createElement: (t) => new FakeEl(t),
  getElementById: findById,
  querySelector: (sel) => (sel === '[data-pane="news"]:not([hidden])' && newsPaneVisible ? {} : null),
  addEventListener: (ev, fn) => { if (!docListeners.has(ev)) docListeners.set(ev, []); docListeners.get(ev).push(fn); },
  removeEventListener: (ev, fn) => { const a = docListeners.get(ev); if (!a) return; const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
  dispatchEvent: (ev) => {
    dispatchedEvents.push(ev);
    for (const fn of (docListeners.get(ev.type) || []).slice()) fn(ev);
    return true;
  },
};
globalThis.window = {
  focusCalled: 0,
  focus() { this.focusCalled += 1; },
  addEventListener: (ev, fn) => { if (!winListeners.has(ev)) winListeners.set(ev, []); winListeners.get(ev).push(fn); },
  removeEventListener: (ev, fn) => { const a = winListeners.get(ev); if (!a) return; const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
};
const emitDoc = (ev, payload) => { for (const fn of (docListeners.get(ev) || []).slice()) fn(payload); };
const emitWin = (ev, payload) => { for (const fn of (winListeners.get(ev) || []).slice()) fn(payload); };

let nowMs = 1797300000000;
let timerId = 0;
const timers = new Map();
const origDateNow = Date.now;
Date.now = () => nowMs;
globalThis.setTimeout = (fn, ms) => { const id = ++timerId; timers.set(id, { fn, at: nowMs + (ms || 0) }); return id; };
globalThis.clearTimeout = (id) => { timers.delete(id); };
const flushMicro = async () => { await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r)); };
const advance = async (ms) => {
  nowMs += ms;
  const due = Array.from(timers.entries()).filter(([, t]) => t.at <= nowMs).sort((a, b) => a[1].at - b[1].at);
  for (const [id, t] of due) {
    if (!timers.has(id)) continue;
    timers.delete(id);
    t.fn();
  }
  await flushMicro();
};

let chimesPlayed = 0;
const audioCtxFactory = () => ({
  state: 'running', currentTime: 0, destination: {},
  createOscillator: () => ({ type: '', frequency: { setValueAtTime() {} }, connect() {}, start() { chimesPlayed += 1; }, stop() {} }),
  createGain: () => ({ gain: { setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} }),
});

const sentNotifs = [];
class MockNotification {
  static permission = 'default';
  static async requestPermission() { MockNotification.permission = 'granted'; return 'granted'; }
  constructor(title, opts) { this.title = title; this.opts = opts; this.closed = false; sentNotifs.push(this); }
  close() { this.closed = true; }
}

const fetchCalls = [];
let nextResponse = null;
let itemResponse = null;
let replayFlag = false;
let settingsOpened = 0;
const selectedCards = [];
const shellState = { active: { key: 'intraday::intraday.main' }, allCards: [{ key: 'event::event.main' }], singleCard: false };

const ctl = initShellNewsBanner({
  state: shellState,
  selectCard: (k, args) => selectedCards.push({ key: k, args }),
  openSettings: () => { settingsOpened += 1; },
  toast: () => {},
  isReplay: () => replayFlag,
  isOffHours: () => false,
  fetchImpl: async (url) => {
    fetchCalls.push(url);
    if (url.startsWith('/api/p/news/item')) return itemResponse();
    return nextResponse(url);
  },
  notificationCtor: MockNotification,
  audioCtxFactory,
  pollLiveMs: 30000,
  initDelayMs: 1000,
  sHideMs: 12000,
  aHideMs: 8000,
});

// Verify legacy migration created panel_global_alert_prefs_v1 and window.__v2AlertPrefs bridge
assert.ok(store.has(LS_GLOBAL_PREFS), 'legacy global prefs should migrate to panel_global_alert_prefs_v1');
assert.ok(globalThis.window.__v2AlertPrefs && typeof globalThis.window.__v2AlertPrefs.getGlobal === 'function');

const bannerEl = ctl.getBannerEl();
const modalEl = ctl.getModalEl();
assert.equal(bannerEl.getAttribute('data-un'), '1');
assert.equal(modalEl.getAttribute('data-un'), '1');

// 3a. Initial baseline does not pop
const tsNow = () => Math.floor(nowMs / 1000);
nextResponse = () => ({
  ok: true, status: 200,
  json: async () => ({
    ok: true, changed: true, cursor: '20261215:1:1', server_ts: tsNow(),
    rows: [{ uid: 'cls:base', cluster_uids: ['cls:base'], grade: 'S', mine: true, source_ts: tsNow() - 10, time: '10:00', title_show: '历史基线' }],
  }),
});
await advance(1000);
assert.equal(bannerEl.hidden, true);

// 3b. Global settings drawer toggles persist to LS_GLOBAL_PREFS & emit panel:news-banner-state
soundBtn.onclick();
await deskBtn.onclick();
assert.equal(ctl.getGlobalPrefs().sound, true);
assert.equal(ctl.getGlobalPrefs().desktopNotify, true);
assert.equal(JSON.parse(store.get(LS_GLOBAL_PREFS)).sound, true);
assert.equal(pill.textContent, '提示音 · 桌面通知');
assert.ok(dispatchedEvents.some((e) => e.type === 'panel:news-banner-state' && e.detail.global.sound === true));

// 3c. Event page -> Shell config bridge (scope / preview / mute / unmute / open-global-alert-settings)
globalThis.document.dispatchEvent(new CustomEvent('panel:news-banner-config', { detail: { scope: 's' } }));
await flushMicro();
assert.equal(ctl.getNewsPrefs().scope, 's');
assert.equal(JSON.parse(store.get(LS_PREFS)).scope, 's');

globalThis.document.dispatchEvent(new CustomEvent('panel:news-banner-config', { detail: { scope: 'sa' } }));
await flushMicro();
assert.equal(ctl.getNewsPrefs().scope, 'sa');

globalThis.document.dispatchEvent(new CustomEvent('panel:news-banner-config', { detail: { action: 'preview' } }));
assert.equal(bannerEl.hidden, false);

// Clicking ⚙ on floating banner jumps to event::event.main with openBannerPop: true
const gearBtn = new FakeEl('button'); gearBtn.setAttribute('data-nb-act', 'settings');
bannerEl.emit('click', { target: gearBtn });
assert.deepEqual(selectedCards[selectedCards.length - 1], { key: 'event::event.main', args: { tab: 'news', openBannerPop: true } });

// panel:open-global-alert-settings opens sidebar drawer & expands #global-alert-fold
fold.open = false;
globalThis.document.dispatchEvent(new CustomEvent('panel:open-global-alert-settings', { detail: {} }));
assert.equal(settingsOpened, 1);
assert.equal(fold.open, true);

// Mute & unmute via event bridge
globalThis.document.dispatchEvent(new CustomEvent('panel:news-banner-config', { detail: { action: 'mute' } }));
assert.equal(bannerEl.hidden, true);
assert.equal(globalThis.window.__v2AlertPrefs.getNewsBanner().muted, true);
globalThis.document.dispatchEvent(new CustomEvent('panel:news-banner-config', { detail: { action: 'unmute' } }));
assert.equal(globalThis.window.__v2AlertPrefs.getNewsBanner().muted, false);

// 3d. Burst + foregroundOnly + background notify + replay anti-spoiler + active news pane + 404/503
const notifsBeforeBurst = sentNotifs.length;
nextResponse = () => ({
  ok: true, status: 200,
  json: async () => ({
    ok: true, changed: true, cursor: '20261215:2:4', server_ts: tsNow(),
    rows: [
      { uid: 'em:a1', cluster_uids: ['em:a1'], grade: 'A', mine: false, source_ts: tsNow() - 5, time: '10:01', title_show: 'A级催化' },
      { uid: 'cls:m1', cluster_uids: ['cls:m1'], grade: 'S', mine: true, source_ts: tsNow() - 3, time: '10:01', title_show: '持仓重磅公告' },
    ],
  }),
});
await advance(30000);
assert.equal(bannerEl.hidden, false);
assert.ok(bannerEl.innerHTML.includes('持仓重磅公告'));
assert.ok(bannerEl.innerHTML.includes('+1 条'));
assert.equal(sentNotifs.length, notifsBeforeBurst + 1);
assert.equal(sentNotifs[sentNotifs.length - 1].opts.silent, true);
ctl.hideBanner();

// foregroundOnly = true: skip hidden, silent sync on return
fgBtn.onclick();
assert.equal(ctl.getGlobalPrefs().foregroundOnly, true);
globalThis.document.visibilityState = 'hidden';
const callsBeforeHidden = fetchCalls.length;
nextResponse = () => ({
  ok: true, status: 200,
  json: async () => ({
    ok: true, changed: true, cursor: '20261215:3:5', server_ts: tsNow(),
    rows: [{ uid: 'cls:missed', cluster_uids: ['cls:missed'], grade: 'S', mine: true, source_ts: tsNow() - 2, time: '10:03', title_show: '后台漏掉条' }],
  }),
});
await advance(30000);
assert.equal(fetchCalls.length, callsBeforeHidden);
globalThis.document.visibilityState = 'visible';
emitDoc('visibilitychange', {});
await flushMicro();
assert.equal(fetchCalls.length, callsBeforeHidden + 1);
assert.equal(bannerEl.hidden, true);

// foregroundOnly = false: background notify + staged banner
fgBtn.onclick();
globalThis.document.visibilityState = 'hidden';
const notifsBeforeBg = sentNotifs.length;
nextResponse = () => ({
  ok: true, status: 200,
  json: async () => ({
    ok: true, changed: true, cursor: '20261215:4:6', server_ts: tsNow(),
    rows: [{ uid: 'cls:bg1', cluster_uids: ['cls:bg1'], grade: 'S', mine: false, source_ts: tsNow() - 1, time: '10:05', title_show: '后台S级提醒' }],
  }),
});
await advance(30000);
assert.equal(sentNotifs.length, notifsBeforeBg + 1);
assert.equal(bannerEl.hidden, false);
await advance(20000);
assert.equal(bannerEl.hidden, false, 'staged banner must not expire while hidden');
globalThis.document.visibilityState = 'visible';
emitDoc('visibilitychange', {});
await advance(13000);
assert.equal(bannerEl.hidden, true);

// Replay anti-spoiler
ctl.preview();
replayFlag = true;
emitWin('panel:sim-clock-change', {});
assert.equal(bannerEl.hidden, true);
replayFlag = false;
emitWin('panel:sim-clock-change', {});
await flushMicro();

// Active event news pane suppression
shellState.active = { key: 'event::event.main' };
newsPaneVisible = true;
nextResponse = () => ({
  ok: true, status: 200,
  json: async () => ({
    ok: true, changed: true, cursor: '20261215:5:7', server_ts: tsNow(),
    rows: [{ uid: 'cls:ev1', cluster_uids: ['cls:ev1'], grade: 'S', mine: false, source_ts: tsNow() - 1, time: '10:06', title_show: '事件页在看抑制' }],
  }),
});
await advance(30000);
assert.equal(bannerEl.hidden, true);
shellState.active = { key: 'intraday::intraday.main' };
newsPaneVisible = false;

// 503 retry & 404 self-disable & destroy
nextResponse = () => ({ ok: false, status: 503, json: async () => ({}) });
await advance(30000);
assert.equal(ctl.isDisabled(), false);
nextResponse = () => ({ ok: false, status: 404, json: async () => ({}) });
await advance(30000);
assert.equal(ctl.isDisabled(), true);

ctl.destroy();
assert.equal(globalThis.window.__v2AlertPrefs, undefined);
Date.now = origDateNow;
process.stdout.write(JSON.stringify({ ok: true }));
"""


@pytest.mark.skipif(not NODE_BIN, reason="Node.js 未安装，跳过行为单测")
def test_news_banner_node_behavior() -> None:
    """在 Node 中完整验证全局提示设置与快讯横幅状态机。"""
    proc = subprocess.run(
        [NODE_BIN, "--input-type=module", "-e", _NODE_UNIT_SCRIPT, str(VIEW_JS), str(BANNER_JS)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert proc.returncode == 0, f"Node 行为测试失败:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout)
    assert payload.get("ok") is True
