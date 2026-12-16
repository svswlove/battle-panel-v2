# -*- coding: utf-8 -*-
"""panel-v2 全站个股悬停体检浮层（Module A）契约与 Node 行为单测。

职责：
    1. 静态契约守门：校验 shell_hover_card.js / shell.js / shell.html / shell.css 的
       零裸色、<=600 行上限、data-un="1"、z-index 层级、动效降级与抽屉开关标记；
    2. Node 行为单测：直接导入 shell_hover_card.js，验证 isStockSymbol、
       buildHoverCardModel、computeCardPosition 与完整 DOM 悬停交互（300ms 防误触、
       移入浮层保活、原生 title 抑制与恢复、即时隐藏、5 分钟缓存与失败不缓存、404 自禁用、
       AbortController/reqSeq 竞态保护与设置开关）。

设计初心：
    把悬停体验的关键边界（防闪屏、防双浮层、防红灯误显绿标、防慢请求串票）固化为
    自动化单测，确保后续壳层迭代不回归。

数据源与口径：
    纯离线静态读取 app/web/shell* 源码，并在 Node 子进程中通过 mock fetch 注入
    /api/p/score/hints_map 10 字段契约样例，不触碰实盘端口或数据库。

上下游调用关系：
    由 pytest 直接执行；受测目标为 app/web/shell_hover_card.js 及其在
    shell.js / shell.css / shell.html 中的接线。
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
HOVER_JS = WEB / "shell_hover_card.js"
SHELL_JS = WEB / "shell.js"
SHELL_CSS = WEB / "shell.css"
SHELL_HTML = WEB / "shell.html"
NODE_BIN = shutil.which("node")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- 静态契约检查


def test_hover_card_module_contract() -> None:
    """shell_hover_card.js 存在、<=600 行、零裸色、带 data-un 与规范导出。"""
    assert HOVER_JS.is_file(), "缺少 app/web/shell_hover_card.js"
    src = _read(HOVER_JS)
    lines = src.splitlines()
    assert len(lines) <= 600, f"shell_hover_card.js 超 600 行: {len(lines)}"

    for sym in (
        "export function isStockSymbol",
        "export function buildHoverCardModel",
        "export function computeCardPosition",
        "export function initStockHoverCard",
        "data-un",
        "role",
        "tooltip",
        "AbortController",
        "CACHE_TTL_MS",
        "/api/p/score/hints_map?codes=",
    ):
        assert sym in src, f"shell_hover_card.js 缺少关键契约: {sym}"

    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src), "shell_hover_card.js 出现裸 hex"
    assert not re.findall(r"rgba?\([^)]*\)", src), "shell_hover_card.js 出现裸 rgba"


def test_shell_wiring_and_markup_contract() -> None:
    """shell.js <=600 行且接线最小；shell.html 含 #hover-seg；shell.css 零裸色且含降级规则。"""
    shell_js = _read(SHELL_JS)
    assert len(shell_js.splitlines()) <= 600, "shell.js 超过 600 行硬上限"
    assert "initStockHoverCard" in shell_js, "shell.js 未接入 initStockHoverCard"

    html = _read(SHELL_HTML)
    for marker in ('id="hover-seg"', 'data-hover="on"', 'data-hover="off"'):
        assert marker in html, f"shell.html 缺少抽屉开关标记: {marker}"

    css = _read(SHELL_CSS)
    assert "--z-hover-card:220;" in css, "shell.css 缺少 --z-hover-card:220"
    assert re.search(r'html\[data-userfx="off"\][^{]*\.hc-card:not\(\[hidden\]\)[^{]*\{animation:none\}', css)
    assert re.search(r'@media\s*\(prefers-reduced-motion:reduce\)[\s\S]*?\.hc-card:not\(\[hidden\]\)[^{]*\{animation:none\}', css)

    hc_section = css.split(".hc-card{", 1)[1]
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", hc_section), "shell.css .hc-card 段出现裸 hex"
    assert not re.findall(r"rgba?\([^)]*\)", hc_section), "shell.css .hc-card 段出现裸 rgba"


# ---------------------------------------------------------------- Node 行为单测


_NODE_UNIT_SCRIPT = r"""
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const modUrl = pathToFileURL(process.argv[1]).href;
const {
  isStockSymbol,
  buildHoverCardModel,
  computeCardPosition,
  initStockHoverCard,
} = await import(modUrl);

// 1. isStockSymbol
assert.equal(isStockSymbol('600519.SH'), '600519');
assert.equal(isStockSymbol('688981.SH'), '688981');
assert.equal(isStockSymbol('000001.SZ'), '000001');
assert.equal(isStockSymbol('300750.SZ'), '300750');
assert.equal(isStockSymbol('430047.BJ'), '430047');
assert.equal(isStockSymbol('830799.BJ'), '830799');
assert.equal(isStockSymbol('920001.BJ'), '920001');
assert.equal(isStockSymbol('600519'), '600519');
assert.equal(isStockSymbol('000001'), '000001');
assert.equal(isStockSymbol('300750'), '300750');
// Reject indices / boards / ETFs / invalid
for (const bad of [
  '881121.TI', '880001', '885123', '888888', '881234.BJ',
  '510300.SH', '510300', '560000.SH', '560000', '588000.SH', '588000',
  '159915.SZ', '159915', '161725.SZ', '161725',
  '000001.SH', '399001.SZ', '399006', '', '   ', 'ABC', '600519.HK',
]) {
  assert.equal(isStockSymbol(bad), '', `expected reject for ${bad}`);
}

// 2. buildHoverCardModel - strong stock with cleanCap & strat_scores
const m1 = buildHoverCardModel(
  '300750',
  [4, 2, [['warn', '缩量震荡']], ['流畅中军', 'B1极致地量', '守住关键K'], '2波鱼身走势流畅', 86.4, 'S', 82.5, 3, 'core'],
  {
    name: '宁德时代',
    sector_name: '电池',
    rank: 12,
    mainline_grade: 'S',
    grade_reason: '板块龙头',
    strat_scores: { B1: 81.2, B2: 70.0, BRICK: 88.5, B3: 65.0, NEEDLE: 79.1, F14_LEFT: 60.0 },
  },
  [64.9, 'B'],
  '2026-12-09',
  '兜底名',
);
assert.equal(m1.name, '宁德时代');
assert.equal(m1.code6, '300750');
assert.equal(m1.score, '86.4');
assert.equal(m1.grade, 'S');
assert.equal(m1.rankText, '全A #12');
assert.deepEqual(m1.wavePill, { cls: 'core', text: '2波鱼身' });
assert.equal(m1.sectorName, '电池');
assert.equal(m1.mainlineBadge, 'S主线');
assert.equal(m1.sectorMeta, '核心 82.5 · #3');
assert.equal(m1.pinch.text, '核心');
assert.equal(m1.hasBad, false);
assert.deepEqual(m1.pills.map((p) => [p.cls, p.text]), [
  ['warn', '缩量震荡'],
  ['core', '流畅中军'],
  ['good', 'B1极致地量'],
  ['good', '守住关键K'],
]);
assert.equal(m1.summary, '2波鱼身走势流畅');
assert.equal(m1.cleanCapText, '精纯软封顶 64.9 B');
assert.deepEqual(m1.topStrats.map((s) => s.text), ['砖形 88.5', 'B1 81.2']);
assert.equal(m1.asofText, '12-09收盘');

// 3. buildHoverCardModel - ANY bad alert suppresses ALL positive highlights
const m2 = buildHoverCardModel(
  '600519',
  [0, 3, [['warn', '顶部绿肥红瘦'], ['bad', '出货冷却期']], ['B1极致地量', '走势流畅'], '12-02触发S1，余14天', 52.0, 'C', 45.2, 18, 'red'],
  { name: '贵州茅台', sector_name: '白酒', rank: 1200, mainline_grade: '', grade_reason: '高位放量' },
  null,
  '2026-12-09',
  '',
);
assert.equal(m2.hasBad, true);
assert.equal(m2.wavePill.text, '3波鱼尾');
assert.equal(m2.pinch.text, '排雷');
assert.deepEqual(m2.pills.map((p) => [p.cls, p.text]), [
  ['bad', '出货冷却期'],
  ['warn', '顶部绿肥红瘦'],
]);

// 4. buildHoverCardModel - empty pills -> 平稳观察, grade_reason fallback, pinch head/tail
const m3 = buildHoverCardModel(
  '000001',
  [2, 0, [], [], '', 68.0, 'B', 60.0, 9, 'head'],
  { name: '', sector_name: '银行', grade_reason: '震荡企稳' },
  null,
  '2026-12-09',
  '平安银行',
);
assert.equal(m3.name, '平安银行');
assert.equal(m3.pinch.text, '防A杀');
assert.deepEqual(m3.pills, [{ cls: 'mut', text: '平稳观察' }]);
assert.equal(m3.summary, '震荡企稳');

const m4 = buildHoverCardModel('000002', [1, 1, [], [], '', 60, 'B', null, null, 'tail'], {}, null, '', '万科A');
assert.equal(m4.pinch.text, '杂毛');
assert.equal(m4.wavePill.text, '1波建仓');

// 4b. buildHoverCardModel - v3 primary vs stronger associated mainline
const mMlSame = buildHoverCardModel(
  '000158', [0, 3, [['bad', '出货冷却期']], [], '', 28.7, 'D', 0.0, 108, 'red'],
  { sector_code: '881271.TI', sector_name: 'IT服务', sector_mainline_grade: 'B', best_mainline_code: '885942.TI', best_mainline_name: '数据安全', best_mainline_grade: 'B' },
  null, '2026-12-11', '常山北明',
);
assert.equal(mMlSame.mainlineBadge, 'B主线');
assert.equal(mMlSame.assocMainlineBadge, '');

const mMlHigher = buildHoverCardModel(
  '000568', [3, 1, [], ['走势流畅'], '', 72.0, 'A', 80.5, 2, 'core'],
  { sector_code: '881273.TI', sector_name: '白酒', sector_mainline_grade: 'D', best_mainline_code: '885001.TI', best_mainline_name: '啤酒概念', best_mainline_grade: 'S' },
  null, '2026-12-11', '泸州老窖',
);
assert.equal(mMlHigher.mainlineBadge, '');
assert.equal(mMlHigher.assocMainlineBadge, '啤酒概念·S主线');
assert.equal(mMlHigher.assocMainlineGrade, 'S');

const mMlBroken = buildHoverCardModel(
  '000002', [1, 0, [], [], '', 40.0, 'C', 30.0, 20, 'tail'],
  { sector_code: '881153.TI', sector_name: '房地产', sector_mainline_grade: 'C', best_mainline_code: '885760.TI', best_mainline_name: '装配式建筑', best_mainline_grade: 'B' },
  null, '2026-12-11', '万科A',
);
assert.equal(mMlBroken.mainlineBadge, 'C走坏');
assert.equal(mMlBroken.assocMainlineBadge, '装配式建筑·B主线');

// 5. computeCardPosition - normal, flip left, flip up, clamp >= 8px
const pNormal = computeCardPosition(
  { left: 100, right: 180, top: 100, bottom: 124 },
  { width: 340, height: 180 },
  { width: 1280, height: 800 },
);
assert.deepEqual(pNormal, { left: 100, top: 134, flipX: false, flipY: false });

const pFlipRight = computeCardPosition(
  { left: 1100, right: 1180, top: 100, bottom: 124 },
  { width: 340, height: 180 },
  { width: 1280, height: 800 },
);
assert.equal(pFlipRight.flipX, true);
assert.equal(pFlipRight.left, 840);
assert.ok(pFlipRight.left >= 8 && pFlipRight.left + 340 <= 1280 - 8);

const pFlipBottom = computeCardPosition(
  { left: 100, right: 180, top: 700, bottom: 724 },
  { width: 340, height: 180 },
  { width: 1280, height: 800 },
);
assert.equal(pFlipBottom.flipY, true);
assert.equal(pFlipBottom.top, 510);
assert.ok(pFlipBottom.top >= 8 && pFlipBottom.top + 180 <= 800 - 8);

const pClampTiny = computeCardPosition(
  { left: 2, right: 10, top: 2, bottom: 10 },
  { width: 340, height: 180 },
  { width: 300, height: 160 },
);
assert.equal(pClampTiny.left, 8);
assert.equal(pClampTiny.top, 8);

// 6. DOM behavior tests with lightweight fake DOM + timers
class FakeEl {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.id = '';
    this.className = '';
    this.attrs = new Map();
    this.dataset = {};
    this.style = {};
    this.hidden = false;
    this.children = [];
    this.parentElement = null;
    this.isConnected = true;
    this._text = '';
    this.listeners = new Map();
    this._rect = { left: 120, top: 100, right: 200, bottom: 124, width: 340, height: 160 };
    const self = this;
    this.classList = {
      toggle(cls, force) {
        const set = new Set((self.className || '').split(/\s+/).filter(Boolean));
        if (force === undefined) {
          if (set.has(cls)) set.delete(cls); else set.add(cls);
        } else if (force) set.add(cls);
        else set.delete(cls);
        self.className = Array.from(set).join(' ');
      },
      contains(cls) {
        return (self.className || '').split(/\s+/).includes(cls);
      },
    };
  }
  get textContent() {
    if (this.children.length) return this.children.map((c) => c.textContent).join('');
    return this._text;
  }
  set textContent(v) {
    this.children = [];
    this._text = String(v == null ? '' : v);
  }
  setAttribute(k, v) { this.attrs.set(k, String(v)); }
  getAttribute(k) { return this.attrs.has(k) ? this.attrs.get(k) : null; }
  hasAttribute(k) { return this.attrs.has(k); }
  removeAttribute(k) { this.attrs.delete(k); }
  appendChild(c) { c.parentElement = this; this.children.push(c); return c; }
  contains(node) {
    let cur = node;
    while (cur) {
      if (cur === this) return true;
      cur = cur.parentElement;
    }
    return false;
  }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (sel === '[data-open-kline]' && cur.hasAttribute('data-open-kline')) return cur;
      cur = cur.parentElement;
    }
    return null;
  }
  querySelectorAll(sel) {
    if (sel === 'button[data-hover]') {
      return this.children.filter((c) => c.tagName === 'BUTTON' && c.dataset.hover);
    }
    return [];
  }
  getBoundingClientRect() { return this._rect; }
  addEventListener(ev, fn) {
    if (!this.listeners.has(ev)) this.listeners.set(ev, []);
    this.listeners.get(ev).push(fn);
  }
  removeEventListener(ev, fn) {
    const arr = this.listeners.get(ev);
    if (!arr) return;
    const i = arr.indexOf(fn);
    if (i >= 0) arr.splice(i, 1);
  }
  emit(ev, payload) {
    for (const fn of (this.listeners.get(ev) || []).slice()) fn(payload);
  }
}

const docListeners = new Map();
const winListeners = new Map();
const store = new Map();
const body = new FakeEl('body');
const seg = new FakeEl('div');
seg.id = 'hover-seg';
const btnOn = new FakeEl('button'); btnOn.dataset.hover = 'on';
const btnOff = new FakeEl('button'); btnOff.dataset.hover = 'off';
seg.appendChild(btnOn); seg.appendChild(btnOff);
body.appendChild(seg);

const byId = (id) => {
  const stack = [body];
  while (stack.length) {
    const n = stack.pop();
    if (n.id === id) return n;
    for (const c of n.children) stack.push(c);
  }
  return null;
};

globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => { store.set(k, String(v)); },
};
globalThis.document = {
  body,
  visibilityState: 'visible',
  createElement: (t) => new FakeEl(t),
  getElementById: byId,
  addEventListener: (ev, fn) => {
    if (!docListeners.has(ev)) docListeners.set(ev, []);
    docListeners.get(ev).push(fn);
  },
  removeEventListener: (ev, fn) => {
    const arr = docListeners.get(ev);
    if (!arr) return;
    const i = arr.indexOf(fn);
    if (i >= 0) arr.splice(i, 1);
  },
};
globalThis.window = {
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener: (ev, fn) => {
    if (!winListeners.has(ev)) winListeners.set(ev, []);
    winListeners.get(ev).push(fn);
  },
  removeEventListener: (ev, fn) => {
    const arr = winListeners.get(ev);
    if (!arr) return;
    const i = arr.indexOf(fn);
    if (i >= 0) arr.splice(i, 1);
  },
};

const emitDoc = (ev, payload) => {
  for (const fn of (docListeners.get(ev) || []).slice()) fn(payload);
};
const emitWin = (ev, payload) => {
  for (const fn of (winListeners.get(ev) || []).slice()) fn(payload);
};

// Fake timers
let nowMs = 100000;
let timerId = 0;
const timers = new Map();
const origDateNow = Date.now;
Date.now = () => nowMs;
globalThis.setTimeout = (fn, ms) => {
  const id = ++timerId;
  timers.set(id, { fn, at: nowMs + (ms || 0) });
  return id;
};
globalThis.clearTimeout = (id) => { timers.delete(id); };
const advance = async (ms) => {
  nowMs += ms;
  const due = Array.from(timers.entries())
    .filter(([, t]) => t.at <= nowMs)
    .sort((a, b) => a[1].at - b[1].at);
  for (const [id, t] of due) {
    if (!timers.has(id)) continue;
    timers.delete(id);
    t.fn();
  }
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
};

let noteOn = false;
const fetchLog = [];
const hintsLog = () => fetchLog.filter((x) => x.url.startsWith('/api/p/score/hints_map'));
let nextFetchImpl = null;
let pcFetchImpl = async () => ({
  ok: true,
  status: 200,
  json: async () => ({ available: true, badges: { '300750': ['B1', 88.2, 'S', '白线缩量回踩B1', 1] } }),
});

const ctl = initStockHoverCard({
  noteModeOn: () => noteOn,
  fetchImpl: (url, opts) => {
    fetchLog.push({ url, opts });
    if (url.startsWith('/api/p/perfect_chart/badges')) return pcFetchImpl(url, opts);
    return nextFetchImpl(url, opts);
  },
});

const cardEl = ctl.getCardEl();
assert.equal(cardEl.id, 'stock-hover-card');
assert.equal(cardEl.getAttribute('data-un'), '1');
assert.equal(cardEl.getAttribute('role'), 'tooltip');
assert.equal(cardEl.hidden, true);

// Create nested ancestors (tr -> cell -> anchor -> child) with native titles
const tr1 = new FakeEl('tr');
tr1.setAttribute('title', '金海通｜指数贡献 +0.012‰');
const cell1 = new FakeEl('div');
cell1.setAttribute('title', '600939.SH · B1低吸：开盘先买或70%开盘+30%低挂1.5%');
const anchor1 = new FakeEl('span');
anchor1.setAttribute('data-open-kline', '300750.SZ');
anchor1.setAttribute('data-open-name', '宁德时代');
anchor1.setAttribute('title', '锚点原生提示');
const child1 = new FakeEl('b');
child1.setAttribute('title', '子节点原生提示');
anchor1.appendChild(child1);
cell1.appendChild(anchor1);
tr1.appendChild(cell1);
body.appendChild(tr1);

// 6a. Fast sweep (< 300ms): no fetch, ancestor + anchor + child native titles suppressed then restored
emitDoc('mouseover', { target: child1 });
assert.equal(tr1.hasAttribute('title'), false, 'ancestor tr title should be suppressed');
assert.equal(cell1.hasAttribute('title'), false, 'ancestor cell title should be suppressed');
assert.equal(anchor1.hasAttribute('title'), false, 'anchor title should be suppressed');
assert.equal(child1.hasAttribute('title'), false, 'child title should be suppressed');
await advance(150);
emitDoc('mouseout', { target: child1, relatedTarget: body });
await advance(200);
assert.equal(fetchLog.length, 0, 'fast sweep must not fetch');
assert.equal(cardEl.hidden, true);
assert.equal(tr1.getAttribute('title'), '金海通｜指数贡献 +0.012‰', 'ancestor tr title must restore');
assert.equal(cell1.getAttribute('title'), '600939.SH · B1低吸：开盘先买或70%开盘+30%低挂1.5%', 'ancestor cell title must restore');
assert.equal(anchor1.getAttribute('title'), '锚点原生提示', 'anchor title must restore');
assert.equal(child1.getAttribute('title'), '子节点原生提示', 'child title must restore');

// 6b. Hover >= 300ms -> fetch & render, cache hit on second hover
nextFetchImpl = async () => ({
  ok: true,
  status: 200,
  json: async () => ({
    available: true,
    asof: '2026-12-09',
    map: { '300750': [4, 2, [], ['流畅中军'], '走势流畅', 86.4, 'S', 82.5, 3, 'core'] },
    cards: { '300750': { name: '宁德时代', sector_name: '电池', rank: 12, mainline_grade: 'S', strat_scores: { B1: 81.2 } } },
    clean_caps: {},
  }),
});
emitDoc('mouseover', { target: child1 });
await advance(300);
assert.equal(hintsLog().length, 1);
assert.equal(hintsLog()[0].url, '/api/p/score/hints_map?codes=300750');
assert.equal(cardEl.hidden, false);
assert.ok(cardEl.textContent.includes('宁德时代'));
assert.ok(cardEl.textContent.includes('2波鱼身'));
assert.ok(cardEl.textContent.includes('✦ 完美图·B1'));

// 6b-2. buildHoverCardModel with ortho_v7 shadow + Perfect Chart pill (including trap coexistence with bad alert)
const mPcTrap = buildHoverCardModel(
  '600366',
  [0, 2, [['bad', '出货冷却期']], ['走势流畅'], '测试', 55.0, 'B', 50.0, 10, 'red'],
  { name: '宁波韵升', ortho_v7: { score: 81.4, grade: 'S' } },
  null, '2026-12-14', '', ['NEEDLE', 80.5, 'A', '45°单针', 0],
);
assert.equal(mPcTrap.v7ShadowText, 'v7影子 81.4 S');
assert.deepEqual(mPcTrap.pcPill, { cls: 'pc-a', text: '◇ 准完美·单针' });
assert.equal(mPcTrap.hasBad, true);

// 6c. Moving pointer into card keeps it open and keeps ancestor titles suppressed
emitDoc('mouseout', { target: anchor1, relatedTarget: body });
await advance(50);
cardEl.emit('mouseenter', {});
await advance(200);
assert.equal(cardEl.hidden, false, 'pointer inside card must keep it open');
assert.equal(tr1.hasAttribute('title'), false, 'ancestor tr title must stay suppressed while pointer in card');
assert.equal(cell1.hasAttribute('title'), false, 'ancestor cell title must stay suppressed while pointer in card');

// Leaving card hides after grace period and restores all titles
cardEl.emit('mouseleave', { relatedTarget: body });
await advance(120);
assert.equal(cardEl.hidden, true);
assert.equal(tr1.getAttribute('title'), '金海通｜指数贡献 +0.012‰');
assert.equal(cell1.getAttribute('title'), '600939.SH · B1低吸：开盘先买或70%开盘+30%低挂1.5%');
assert.equal(anchor1.getAttribute('title'), '锚点原生提示');

// Second hover within 5 min hits cache (no new fetch)
emitDoc('mouseover', { target: anchor1 });
await advance(300);
assert.equal(hintsLog().length, 1, 'second hover within TTL must use cache');
assert.equal(cardEl.hidden, false);

// 6d. Immediate hide on click / contextmenu / scroll / dragstart / Escape / blur / visibilitychange
for (const trigger of [
  () => emitDoc('click', {}),
  () => emitDoc('contextmenu', {}),
  () => emitDoc('scroll', {}),
  () => emitDoc('dragstart', {}),
  () => emitDoc('keydown', { key: 'Escape' }),
  () => emitWin('blur', {}),
  () => { globalThis.document.visibilityState = 'hidden'; emitDoc('visibilitychange', {}); globalThis.document.visibilityState = 'visible'; },
]) {
  emitDoc('mouseover', { target: anchor1 });
  await advance(300);
  assert.equal(cardEl.hidden, false);
  trigger();
  assert.equal(cardEl.hidden, true);
  assert.equal(tr1.getAttribute('title'), '金海通｜指数贡献 +0.012‰');
  assert.equal(cell1.getAttribute('title'), '600939.SH · B1低吸：开盘先买或70%开盘+30%低挂1.5%');
  assert.equal(anchor1.getAttribute('title'), '锚点原生提示');
}

// 6e. noteModeOn skips hover
noteOn = true;
emitDoc('mouseover', { target: anchor1 });
await advance(350);
assert.equal(cardEl.hidden, true);
noteOn = false;

// 6f. Settings drawer toggle off/on
btnOff.onclick();
assert.equal(store.get('panel_hover_card'), 'off');
assert.equal(store.get('shell_hover_card'), 'off');
emitDoc('mouseover', { target: anchor1 });
await advance(350);
assert.equal(cardEl.hidden, true);
btnOn.onclick();
assert.equal(store.get('panel_hover_card'), 'on');
assert.equal(store.get('shell_hover_card'), 'on');

// 6g. Failed response (500) is NEVER cached
const anchor2 = new FakeEl('span');
anchor2.setAttribute('data-open-kline', '600519.SH');
body.appendChild(anchor2);
nextFetchImpl = async () => ({ ok: false, status: 500, json: async () => ({}) });
emitDoc('mouseover', { target: anchor2 });
await advance(300);
assert.equal(hintsLog().length, 2);
assert.equal(cardEl.hidden, true);

// Retry succeeds -> fetched again (proving 500 was NOT cached)
nextFetchImpl = async () => ({
  ok: true,
  status: 200,
  json: async () => ({
    available: true,
    asof: '2026-12-09',
    map: { '600519': [3, 1, [], ['走势流畅'], '稳健', 78.0, 'A', 75.0, 2, 'core'] },
    cards: { '600519': { name: '贵州茅台', sector_name: '白酒', rank: 50, ortho_v7: { score: 79.2, grade: 'A' } } },
    clean_caps: {},
  }),
});
emitDoc('mouseover', { target: anchor2 });
await advance(300);
assert.equal(hintsLog().length, 3, 'failed 500 response must not be cached');
assert.equal(cardEl.hidden, false);
assert.ok(cardEl.textContent.includes('贵州茅台'));
assert.ok(cardEl.textContent.includes('v7影子 79.2 A'));
emitDoc('click', {});

// 6h. Race guard (reqSeq + AbortController): slow response for A does not overwrite B
const anchor3 = new FakeEl('span');
anchor3.setAttribute('data-open-kline', '000001.SZ');
const anchor4 = new FakeEl('span');
anchor4.setAttribute('data-open-kline', '000002.SZ');
body.appendChild(anchor3); body.appendChild(anchor4);

let resolveSlow;
let slowAborted = false;
nextFetchImpl = (url, opts) => {
  if (url.includes('000001')) {
    if (opts && opts.signal) opts.signal.addEventListener('abort', () => { slowAborted = true; });
    return new Promise((r) => { resolveSlow = r; });
  }
  return Promise.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      available: true,
      asof: '2026-12-09',
      map: { '000002': [2, 1, [], [], '万科摘要', 71.0, 'B', 65.0, 5, ''] },
      cards: { '000002': { name: '万科A', sector_name: '地产' } },
      clean_caps: {},
    }),
  });
};
emitDoc('mouseover', { target: anchor3 });
await advance(300);
emitDoc('mouseover', { target: anchor4 });
assert.equal(slowAborted, true, 'switching anchor must abort previous fetch');
await advance(300);
assert.ok(cardEl.textContent.includes('万科A'));
resolveSlow({
  ok: true,
  status: 200,
  json: async () => ({
    available: true,
    asof: '2026-12-09',
    map: { '000001': [2, 1, [], [], '平安摘要', 70.0, 'B', 60.0, 8, ''] },
    cards: { '000001': { name: '平安银行', sector_name: '银行' } },
    clean_caps: {},
  }),
});
await advance(10);
assert.ok(cardEl.textContent.includes('万科A'), 'stale response must not overwrite current card');
emitDoc('click', {});

// 6i. HTTP 404 silently self-disables further fetches
const anchor5 = new FakeEl('span');
anchor5.setAttribute('data-open-kline', '601318.SH');
body.appendChild(anchor5);
const before404 = hintsLog().length;
nextFetchImpl = async () => ({ ok: false, status: 404, json: async () => ({}) });
emitDoc('mouseover', { target: anchor5 });
await advance(300);
assert.equal(hintsLog().length, before404 + 1);
assert.equal(cardEl.hidden, true);
assert.equal(ctl.isEnabled(), false);
// Subsequent hover does not fetch at all
emitDoc('mouseover', { target: anchor5 });
await advance(350);
assert.equal(hintsLog().length, before404 + 1, '404 must permanently self-disable');

ctl.destroy();
Date.now = origDateNow;
process.stdout.write(JSON.stringify({ ok: true }));
"""


@pytest.mark.skipif(not NODE_BIN, reason="Node.js 未安装，跳过行为单测")
def test_hover_card_node_behavior() -> None:
    """在 Node 中完整验证纯函数逻辑与悬停浮层状态机。"""
    proc = subprocess.run(
        [NODE_BIN, "--input-type=module", "-e", _NODE_UNIT_SCRIPT, str(HOVER_JS)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert proc.returncode == 0, f"Node 行为测试失败:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout)
    assert payload.get("ok") is True
