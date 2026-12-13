# -*- coding: utf-8 -*-
"""V3 K线后端回放竞价透传 & 前端 v2 弹窗/拖拽/Chrome/抽屉/缓存联合回归单测。"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import sim_clock  # noqa: E402
from app.core.contract import _HOOKS, register_hook  # noqa: E402
from app.plugins.kline import intraday as I  # noqa: E402


class _NoLiveQuotes:
    """断言回放盘前绝不穿透到实盘 eltdx。"""

    def __init__(self) -> None:
        self.minute_calls = 0

    def normalize(self, code: str) -> str:
        s = str(code or "").strip().upper()
        if s.endswith(".SH"):
            return "sh" + s[:6]
        if s.endswith(".SZ"):
            return "sz" + s[:6]
        return ""

    def minute_bars(self, glb: str, n: int = 241) -> List[Any]:
        self.minute_calls += 1
        raise AssertionError("回放盘前绝不应穿透调用实盘 minute_bars")

    def minute_bars_days(self, glb: str, days: int = 10) -> Dict[str, List[Any]]:
        self.minute_calls += 1
        raise AssertionError("回放盘前绝不应穿透调用实盘 minute_bars_days")

    def call(self, fn: str, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"回放盘前绝不应穿透调用实盘 {fn}")


class _ReplayCtx:
    def __init__(self, quotes: Any) -> None:
        self.quotes = quotes
        self.sim = sim_clock


def test_sim_intraday_pack_and_preopen_auction_passthrough() -> None:
    sample_auction = [
        {"t": "20261211 09:15:00", "price": 18.27, "matched": 676.0, "volume": 676.0, "amount": 12350.52, "unmatched": 243.0, "un_dir": -1},
        {"t": "20261211 09:20:00", "price": 18.35, "matched": 1200.0, "volume": 1200.0, "amount": 22020.0, "unmatched": 80.0, "un_dir": 1},
    ]
    prev_hook = _HOOKS.get("sim.kline_intraday_bar")
    quotes = _NoLiveQuotes()
    ctx = _ReplayCtx(quotes)

    def _hook_with_auction(ts_code: str, sim_ctx: Any) -> Dict[str, Any]:
        return {
            "as_of_date": "20261211",
            "prev_close": 18.10,
            "intraday_bars": [],
            "auction": sample_auction,
        }

    register_hook("sim.kline_intraday_bar", _hook_with_auction)
    try:
        sc = sim_clock.SimContext(mode="replay", session_id="s_auc", as_of_date="20261211", as_of_time="09:20:00")
        with sim_clock.use_sim_context(sc):
            bars, pc, d8, auc = I._sim_intraday_pack(ctx, "300059.SZ")
            assert bars == []
            assert pc == 18.10
            assert d8 == "20261211"
            assert len(auc) == 2 and auc[0]["price"] == 18.27

            payload, resolved, fb, pts = I.build_intraday_root_core(ctx, "300059.SZ", None, "20261211")
            assert resolved == "20261211"
            assert fb is False and pts == []
            assert payload["source"] == "sim:intraday"
            assert payload["stale"] is False
            assert payload["prev_close"] == 18.1
            assert len(payload["auction"]) == 2
            assert payload["points"] == []

            pl = I.build_intraday_plugin(ctx, "300059.SZ")
            assert pl["ok"] is True
            assert pl["source"] == "sim:intraday"
            assert len(pl["auction"]) == 2
            assert pl["last"] == 18.35

        # 09:10 盘前既无分时也无竞价，同样不得穿透实盘
        register_hook(
            "sim.kline_intraday_bar",
            lambda ts_code, sim_ctx: {"as_of_date": "20261211", "prev_close": 18.10, "intraday_bars": []},
        )
        sc_early = sim_clock.SimContext(mode="replay", session_id="s_auc", as_of_date="20261211", as_of_time="09:10:00")
        with sim_clock.use_sim_context(sc_early):
            payload2, resolved2, _, _ = I.build_intraday_root_core(ctx, "300059.SZ", "20261211", "20261211")
            assert resolved2 == "20261211"
            assert payload2["source"] == "sim:intraday"
            assert payload2["auction"] == []
            assert payload2["points"] == []
            assert quotes.minute_calls == 0
    finally:
        if prev_hook is None:
            _HOOKS.pop("sim.kline_intraday_bar", None)
        else:
            _HOOKS["sim.kline_intraday_bar"] = prev_hook


def _node_bin() -> str | None:
    exe = shutil.which("node")
    if exe:
        return exe
    for cand in (r"C:\Program Files\nodejs\node.exe", "/usr/local/bin/node", "/usr/bin/node"):
        if Path(cand).exists():
            return cand
    return None


def test_kline_v2_v3_fixes_node_runtime() -> None:
    node = _node_bin()
    if not node:
        pytest.skip("node unavailable")
    repo = ROOT.parent.parent
    jsdom_api = repo / "node_modules" / "jsdom" / "lib" / "api.js"
    if not jsdom_api.is_file():
        pytest.skip("jsdom unavailable")

    jsdom_url = jsdom_api.as_uri()
    script = f"""
import assert from 'node:assert/strict';
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><body><div id="mount"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.Element = dom.window.Element;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
globalThis.localStorage = dom.window.localStorage;
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.cancelAnimationFrame = (id) => clearTimeout(id);

const {{ createCtxMenu, buildContextMenuTree }} = await import('./app/plugins/kline/frontend/v2/ctx_menu.js?v=0.9.72');
const {{ createOverlayController }} = await import('./app/plugins/kline/frontend/v2/overlays.js?v=0.9.72');
const {{ createHostChrome }} = await import('./app/plugins/kline/frontend/v2/host_chrome.js?v=0.9.72');
const {{ buildHostApi }} = await import('./app/plugins/kline/frontend/v2/host_addons.js?v=0.9.72');
const {{ createKlineKeyHandler }} = await import('./app/plugins/kline/frontend/v2/host.js?v=0.9.72');
const {{ createOverlayDragController, computeDockTop }} = await import('./app/plugins/kline/frontend/v2/overlay_drag.js?v=0.9.72');
const {{ createKlineStore }} = await import('./app/plugins/kline/frontend/v2/store.js?v=0.9.72');
const {{ mountOrderDrawer }} = await import('./app/plugins/kline/frontend/v2/drawer_order.js?v=0.9.72');
const {{ createDrawingController }} = await import('./app/plugins/kline/frontend/v2/drawings.js?v=0.9.72');

// 1. ctx_menu refresh clears openTimer & re-links parentItemEl + .is-sub-open
let alertsCount = 0;
const menu = createCtxMenu({{
  getState: () => ({{ code: '600519.SH', name: '贵州茅台', period: 't', settings: {{ tools: {{}} }}, marks: {{}} }}),
  getLastPrice: () => 1500,
  buildSnapshot: (ctx) => ({{
    state: {{ code: '600519.SH', name: '贵州茅台', period: 't', settings: {{ tools: {{}} }}, marks: {{}} }},
    price: ctx.price, period: 't', lastPrice: 1500,
    alerts: alertsCount ? [{{ dp_id: 'd1', kind: 'price', op: '>', price: 1550, enabled: true }}] : [],
    watchGroups: [], watchSet: new Set(), watchGroupOf: {{}}, selPoolSet: new Set(),
    labels: [], labelsOn: true, chromePolicy: {{}},
  }}),
}});
menu.open({{ clientX: 200, clientY: 200 }}, {{ price: 1510, period: 't' }});
const rootMenu = document.getElementById('klv2-ctxmenu');
const tradeRow1 = rootMenu.querySelector('.klv2-ctx-item[data-sub="trade"]');
tradeRow1.getBoundingClientRect = () => ({{ left: 200, right: 380, top: 240, bottom: 270, width: 180, height: 30 }});
tradeRow1.click();
assert.equal(tradeRow1.classList.contains('is-sub-open'), true);
const flyout1 = document.querySelector('.klv2-ctx-flyout');
assert.ok(flyout1, 'flyout should open');
// Arm hover timer on another submenu item right before refresh()
const alertRow1 = rootMenu.querySelector('.klv2-ctx-item[data-sub="alert"]');
rootMenu.onpointermove({{ target: alertRow1 }});
alertsCount = 1;
menu.refresh();
const tradeRow2 = rootMenu.querySelector('.klv2-ctx-item[data-sub="trade"]');
assert.notEqual(tradeRow2, tradeRow1, 'refresh rebuilds DOM rows');
assert.equal(tradeRow2.classList.contains('is-sub-open'), true, 're-linked parent row must restore .is-sub-open');
await new Promise((r) => setTimeout(r, 120));
assert.equal(document.querySelectorAll('.klv2-ctx-flyout').length, 1, 'cleared openTimer must not open detached flyout at (0,8)');
assert.equal(document.querySelector('.klv2-ctx-flyout').style.left !== '0px', true);
menu.destroy();

// 2. overlays loadAlerts/syncWatchState codeAt guard & destroy calls ctxMenu.destroy (zero pointerdown leak)
let activeCode = '600519.SH';
let resolveOldAlerts = null;
const alertUpdates = [];
let pdAdded = 0, pdRemoved = 0;
const origAdd = document.addEventListener.bind(document);
const origRem = document.removeEventListener.bind(document);
document.addEventListener = (t, fn, cap) => {{ if (t === 'pointerdown' && cap === true) pdAdded += 1; return origAdd(t, fn, cap); }};
document.removeEventListener = (t, fn, cap) => {{ if (t === 'pointerdown' && cap === true) pdRemoved += 1; return origRem(t, fn, cap); }};
globalThis.fetch = (url) => {{
  if (String(url).includes('/api/p/alert/alert/list')) {{
    return new Promise((resolve) => {{
      if (!resolveOldAlerts) {{
        resolveOldAlerts = () => resolve({{ ok: true, json: async () => ({{ plans: [{{ dp_id: 'old', code: '600519.SH', kind: 'PRICE_ABOVE', value: 1600 }}] }}) }});
      }} else {{
        resolve({{ ok: true, json: async () => ({{ plans: [{{ dp_id: 'new', code: '000001.SZ', kind: 'PRICE_BELOW', value: 10 }}] }}) }});
      }}
    }});
  }}
  return Promise.resolve({{ ok: true, json: async () => ({{ groups: [], items: [] }}) }});
}};
const fakeStore = {{ get: () => ({{ open: true, code: activeCode, name: activeCode, period: 'd', settings: {{ tools: {{}} }}, marks: {{}} }}), on: () => () => {{}} }};
const ov = createOverlayController(fakeStore, null, {{ onAlertsChange: (a) => alertUpdates.push(a.map((x) => x.dp_id)) }});
const stage = document.createElement('div');
document.body.appendChild(stage);
ov.mount(stage);
const pOld = ov.loadAlerts('600519.SH');
activeCode = '000001.SZ';
await ov.loadAlerts('000001.SZ');
resolveOldAlerts();
await pOld;
assert.deepEqual(alertUpdates, [['new']], 'stale loadAlerts from old stock must not overwrite new stock alerts');
ov.destroy();
assert.equal(pdRemoved, pdAdded, 'overlays.destroy() must release ctxMenu capture pointerdown listener too');
document.addEventListener = origAdd;
document.removeEventListener = origRem;

// 3. host_chrome hideSplit + hideCompare hides viewMode seg & blocks split click + S hotkey
const store = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
store.openStock({{ code: '600519.SH', name: '贵州茅台', period: 'd' }});
const modesPicked = [];
const chrome = createHostChrome(store, null, {{
  doc: document, embedded: true, container: document.getElementById('mount'),
  chromePolicy: {{ hideSplit: true, hideCompare: true }},
  onSelectMode: (m) => modesPicked.push(m),
}});
chrome.syncAll();
assert.equal(chrome.els.splitBtn.hidden, true);
assert.equal(chrome.els.compareBtn.hidden, true);
assert.equal(chrome.els.modeSeg.hidden, true, 'hideSplit && hideCompare hides entire 视图模式 group');
chrome.els.splitBtn.click();
assert.deepEqual(modesPicked, [], 'click on hidden split button is blocked by policy.hideSplit');
const keyHandler = createKlineKeyHandler({{
  store, chrome, doc: document, win: window, embedded: true,
  selectPeriod: () => {{}}, cyclePeriod: () => {{}}, navStock: () => {{}}, refresh: () => {{}}, close: () => {{}}, closeDrawingPop: () => false,
  toggleSplitFocus: () => {{}},
  overlays: {{ isMenuOpen: () => false, closeMenus: () => {{}} }},
  indPanel: {{ isOpen: () => false, close: () => {{}} }},
  drawings: {{ getActiveTool: () => null, hasActiveMode: () => false }},
  compareView: {{ isPopoverOpen: () => false, closePopovers: () => {{}} }},
  addons: {{ isPopoverOpen: () => false, closePopovers: () => {{}} }},
  candleChart: {{ resetView: () => {{}} }},
  overlayDrag: {{ isActive: () => false }},
}});
keyHandler({{ key: 's', preventDefault() {{}}, stopImmediatePropagation() {{}}, target: document.body }});
assert.equal(store.get().viewMode, 'single', 'S hotkey must be blocked when hideSplit=true');
chrome.destroy();

// 4. buildHostApi isInteracting & setPreviewLine guard
let previewCalls = [];
let interactingFlag = true;
const hostApi = buildHostApi({{
  store, chrome: {{ setHeaderMeta: () => {{}}, showToast: () => {{}} }}, dataCache: {{}}, candleChart: {{ resetView: () => {{}} }},
  stNow: () => store.get(), open: () => {{}}, selectPeriod: () => {{}},
  setPreviewAll: (p, s, l) => previewCalls.push([p, s, l]),
  isInteracting: () => interactingFlag,
  setBlindMask: () => {{}}, refresh: () => Promise.resolve(), loadCurrent: () => Promise.resolve(),
  applyExternalTrades: () => {{}}, applyExternalLines: () => {{}}, applyExternalCost: () => {{}}, applyTimeFormatter: () => {{}},
}});
assert.equal(hostApi.isInteracting(), true);
hostApi.setPreviewLine(null, null, '');
assert.equal(previewCalls.length, 0, 'external setPreviewLine must be ignored while interacting');
interactingFlag = false;
assert.equal(hostApi.isInteracting(), false);
hostApi.setPreviewLine(null, null, '');
assert.equal(previewCalls.length, 1);

// 5. overlay_drag reposition freezes on hover/focus + commitAdjust checks false return + cond mode
const pane = document.createElement('div');
Object.defineProperty(pane, 'clientHeight', {{ value: 400 }});
document.body.appendChild(pane);
let yCoord = 120;
const toasts = [];
let submitRet = false;
const condSubmissions = [];
const drag = createOverlayDragController({{
  doc: document, candlePane: pane, intradayPane: pane,
  candleChart: {{ yOfPrice: () => yCoord, priceAtY: () => 15.0, getRightAxisWidth: () => 60 }},
  intradayChart: {{ yOfPrice: () => yCoord, priceAtY: () => 15.0, getRightAxisWidth: () => 60 }},
  getState: () => ({{ code: '600519.SH', name: '贵州茅台' }}),
  getLastPrice: () => 15.0,
  onSubmitOrder: () => submitRet,
  onSubmitCondOrder: (p) => {{ condSubmissions.push(p); return submitRet; }},
  onToast: (m, k) => toasts.push([m, k]),
}});
drag.startDragAdjust({{ mode: 'order', price: 15.2, side: 'buy', pane: 'candle' }});
const bar = pane.querySelector('.klv2-drag-bar');
const topBefore = bar.style.top;
bar.onpointerenter();
yCoord = 260;
drag.reposition();
assert.equal(bar.style.top, topBefore, 'reposition must freeze vertical shift while bar hovered');
bar.onpointerleave();
const qtyIn = bar.querySelector('input[data-da="qty"]');
qtyIn.focus();
drag.reposition();
assert.equal(bar.style.top, topBefore, 'reposition must freeze vertical shift while input focused');
qtyIn.blur();
drag.reposition();
assert.notEqual(bar.style.top, topBefore, 'reposition resumes once unhovered and blurred');
// onSubmitOrder returning false keeps bar open & suppresses success toast
bar.querySelector('[data-da="ok"]').click();
await new Promise((r) => setTimeout(r, 10));
assert.equal(drag.isActive(), true, 'bar stays open when onSubmitOrder returns false');
assert.equal(toasts.length, 0, 'no false success toast when onSubmitOrder returns false');
submitRet = true;
bar.querySelector('[data-da="ok"]').click();
await new Promise((r) => setTimeout(r, 10));
assert.equal(drag.isActive(), false, 'bar closes when onSubmitOrder succeeds');
assert.equal(toasts.length, 1);
// cond mode routes to onSubmitCondOrder
submitRet = false;
drag.startDragAdjust({{ mode: 'cond', condType: 'stop_loss', price: 14.5, pane: 'candle' }});
const condBar = pane.querySelector('.klv2-drag-bar');
condBar.querySelector('[data-da="ok"]').click();
await new Promise((r) => setTimeout(r, 10));
assert.equal(condSubmissions.length, 1);
assert.equal(condSubmissions[0].type, 'stop_loss');
assert.equal(drag.isActive(), true, 'cond bar stays open when onSubmitCondOrder returns false');
drag.destroy();

// 6. drawer_order stops 4s polling in replay mode
let intervalCount = 0;
const origSI = globalThis.setInterval;
globalThis.setInterval = (fn, ms) => {{ intervalCount += 1; return origSI(fn, ms); }};
window.__v2SimShell = {{ isReplay: () => true }};
const ordBox = document.createElement('div');
document.body.appendChild(ordBox);
const ordStore = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
ordStore.openStock({{ code: '600519.SH', name: '贵州茅台', period: 'd' }});
ordStore.toggleRightDrawer('order');
const od = mountOrderDrawer(ordBox, ordStore, null, {{}});
assert.equal(intervalCount, 0, 'drawer_order must not start 4s live poll during replay');
od.unmount();
globalThis.setInterval = origSI;

// 7. drawings clears vpDays on panel:sim-clock-change and removes listener on destroy
let simListeners = 0;
const origWAdd = window.addEventListener.bind(window);
const origWRem = window.removeEventListener.bind(window);
window.addEventListener = (t, fn, o) => {{ if (t === 'panel:sim-clock-change') simListeners += 1; return origWAdd(t, fn, o); }};
window.removeEventListener = (t, fn, o) => {{ if (t === 'panel:sim-clock-change') simListeners -= 1; return origWRem(t, fn, o); }};
const drawPane = document.createElement('div');
document.body.appendChild(drawPane);
const drawCtl = createDrawingController(ordStore, null, () => null, {{}});
const attached = drawCtl.attach({{ chart: {{ timeScale: () => ({{}}) }}, candleSeries: {{}}, containerEl: drawPane }}, drawPane);
assert.equal(attached, true);
assert.equal(simListeners, 1, 'drawings must subscribe to panel:sim-clock-change');
window.dispatchEvent(new CustomEvent('panel:sim-clock-change', {{ detail: {{ dateChanged: true }} }}));
drawCtl.destroy();
assert.equal(simListeners, 0, 'drawings must remove panel:sim-clock-change listener on destroy');
window.addEventListener = origWAdd;
window.removeEventListener = origWRem;

// 8. V3 #113/#114: Clean ctx_menu (no drag_order/drag_alert), bidirectional drawer_order <-> strip drag, zero-occlusion drag & >=18px dock
const cleanTree = buildContextMenuTree({{
  state: {{ code: '600519.SH', name: '贵州茅台', period: 'd', marks: {{}}, settings: {{ tools: {{}} }} }},
  price: 84.79, lastPrice: 76.81, alerts: [], watchGroups: [], watchSet: new Set(), watchGroupOf: {{}}, selPoolSet: new Set(), labels: [], labelsOn: true, chromePolicy: {{}},
}});
const tradeActs = cleanTree.items.find((x) => x.id === 'trade').children.map((x) => x.act).filter(Boolean);
const alertActs = cleanTree.items.find((x) => x.id === 'alert').children.map((x) => x.act).filter(Boolean);
assert.equal(tradeActs.includes('drag_order'), false, 'ctx_menu must NOT include redundant drag_order');
assert.equal(alertActs.includes('drag_alert'), false, 'ctx_menu must NOT include redundant drag_alert');
assert.ok(tradeActs.includes('buy') && tradeActs.includes('sell') && tradeActs.includes('order_list'));

// computeDockTop >= 18px clearance below or above, never centered on line
assert.equal(computeDockTop(160, 34, 400, 18), 178, 'docks 18px below line when space allows');
assert.equal(computeDockTop(350, 152, 400, 18), 180, 'flips 18px above line when bottom is tight (180+152=332 <= 350-18)');

// Standard K-line bidirectional linkage: drawer_order <-> overlayDrag linked strip (zero floating bar)
const linkPane = document.createElement('div');
Object.defineProperty(linkPane, 'clientHeight', {{ value: 400 }});
linkPane.getBoundingClientRect = () => ({{ top: 0, left: 0, width: 800, height: 400 }});
document.body.appendChild(linkPane);
// Linear price<->Y mapping: price = 100 - y * 0.1  =>  y = (100 - price) * 10
const linChart = {{
  yOfPrice: (p) => (100 - Number(p)) * 10,
  priceAtY: (y) => 100 - Number(y) * 0.1,
  getRightAxisWidth: () => 64,
}};
const linkPreviews = [];
let linkOrdDrawer = null;
const linkDrag = createOverlayDragController({{
  doc: document, candlePane: linkPane, intradayPane: null,
  candleChart: linChart, intradayChart: null,
  getState: () => ({{ code: '600519.SH', name: '贵州茅台' }}),
  getLastPrice: () => 80.0,
  onPreviewLine: (p, s, l) => linkPreviews.push([p, s, l]),
  onClearPreview: () => linkPreviews.push([null, null, '']),
  onLinkedPriceChange: (px) => linkOrdDrawer?.setExternalPrice?.(px),
}});
const linkOrdBox = document.createElement('div');
document.body.appendChild(linkOrdBox);
const linkStore = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
linkStore.openStock({{ code: '600519.SH', name: '贵州茅台', period: 'd' }});
linkStore.toggleRightDrawer('order');
globalThis.fetch = async (url) => {{
  if (String(url).includes('/api/order/list')) {{
    return {{ ok: true, json: async () => ({{ account: {{ available_cash: 100000, total_asset: 200000, positions: {{ '600519.SH': {{ qty: 1000, available_qty: 1000, cost_price: 78.0 }} }} }}, orders: [], conditions: [], metrics: {{}} }}) }};
  }}
  return {{ ok: true, json: async () => ({{ plans: [] }}) }};
}};
const linkCache = {{
  getQuote5: async () => ({{ last: 80.0, limit_up: 88.0, limit_down: 72.0, bids: [{{ price: 79.9 }}], asks: [{{ price: 80.1 }}] }}),
  abortScope: () => {{}},
}};
linkOrdDrawer = mountOrderDrawer(linkOrdBox, linkStore, linkCache, {{
  onPreviewPrice: (p, side, lbl) => {{
    linkPreviews.push([p, side, lbl]);
    linkDrag.syncLinkedPreview(p > 0 ? {{ price: p, side, label: lbl }} : null);
  }},
  onClearPreview: () => {{
    linkDrag.clearLinkedPreview(false);
    linkPreviews.push([null, null, '']);
  }},
}});
await new Promise((r) => setTimeout(r, 20));
// 8a. Opening order drawer auto-lights draggable strip at live quote 80.00 with zero floating bar
const stripA = linkPane.querySelector('.klv2-drag-strip');
assert.ok(stripA && !stripA.hidden, 'opening order drawer with limit order must light draggable strip');
assert.equal(stripA.style.top, '200px', 'yOf(80.00) = 200px');
assert.equal(linkPane.querySelector('.klv2-drag-bar'), null, 'standard drawer linkage must NOT mount floating card');
// 8b. Blurring (focusout) price input must NOT clear preview line or strip
const pxIn = linkOrdBox.querySelector('[data-el="price"]');
pxIn.dispatchEvent(new dom.window.Event('focusout', {{ bubbles: true }}));
assert.equal(linkDrag.hasLinkedPreview(), true, 'focusout must NOT clear preview line');
assert.equal(stripA.hidden, false);
// 8c. Typing a new price in drawer immediately moves line & strip
pxIn.value = '84.00';
pxIn.dispatchEvent(new dom.window.Event('input', {{ bubbles: true }}));
assert.equal(stripA.style.top, '160px', 'typing 84.00 moves strip to y=160px');
// 8d. Dragging strip moves preview line & updates drawer price + info without feedback loop
const previewCountBeforeDrag = linkPreviews.length;
stripA.onpointerdown({{ button: 0, clientY: 160, preventDefault() {{}}, stopPropagation() {{}} }});
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 220 }}));
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 220 }}));
assert.equal(pxIn.value, '78.00', 'dragging strip to y=220 (price 78.00) must update drawer price input');
assert.equal(stripA.style.top, '220px');
assert.equal(linkPreviews.length, previewCountBeforeDrag + 1, 'setExternalPrice must NOT loop back into emitPreview');
assert.match(linkOrdBox.querySelector('[data-el="info"]').textContent, /可买 1,200 股/, 'drawer buyable qty recalculates live at 78.00');
// 8e. Cond tab bidirectional linkage (ctrig <-> strip)
linkOrdDrawer.prefill({{ tab: 'cond', condType: 'stop_loss', price: 76.00 }});
const ctrigIn = linkOrdBox.querySelector('[data-el="ctrig"]');
assert.equal(ctrigIn.value, '76.00');
assert.equal(stripA.style.top, '240px');
stripA.onpointerdown({{ button: 0, clientY: 240, preventDefault() {{}}, stopPropagation() {{}} }});
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 250 }}));
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 250 }}));
assert.equal(ctrigIn.value, '75.00', 'dragging cond strip updates ctrig input live');
assert.match(linkOrdBox.querySelector('[data-el="ccost"]').textContent, /较成本 -3\\.85%/);
// 8f. Escape clears linked preview & removes strip
document.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
assert.equal(linkDrag.hasLinkedPreview(), false);
assert.equal(linkPane.querySelector('.klv2-drag-strip'), null);
linkOrdDrawer.unmount();

// 9. Zero-occlusion dragging for adjust bar & cost-line TP/SL card + >=18px docking + TP/SL strip re-drag
linkDrag.startDragAdjust({{ mode: 'order', price: 82.0, side: 'buy', pane: 'candle' }});
const adjBar = linkPane.querySelector('.klv2-drag-bar');
const adjStrip = linkPane.querySelector('.klv2-drag-strip');
const yLine82 = 180;
assert.ok(parseInt(adjBar.style.top, 10) >= yLine82 + 18, `adjust bar must dock >=18px from line, got ${{adjBar.style.top}}`);
adjStrip.onpointerdown({{ button: 0, clientY: 180, preventDefault() {{}}, stopPropagation() {{}} }});
assert.equal(adjBar.hidden, true, 'adjust bar MUST hide completely during drag');
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 140 }}));
assert.equal(adjBar.hidden, true, 'adjust bar stays hidden on pointermove');
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 140 }}));
assert.equal(adjBar.hidden, false, 'adjust bar reappears on pointerup');
assert.ok(parseInt(adjBar.style.top, 10) >= 140 + 18, `adjust bar docks >=18px away after drop, got ${{adjBar.style.top}}`);
linkDrag.cancelAll();

// Cost-line drag -> TP/SL card docks >=18px away & mounts re-draggable strip that hides card while dragging
linkDrag.syncCostHandles({{ price: 80.0, qty: 1000, availableQty: 1000, label: '成本' }}, true);
assert.equal(linkDrag.beginCostDragFromLine('candle', {{ clientY: 200 }}), true);
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 150 }}));
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 150 }}));
const tpslCard = linkPane.querySelector('.klv2-tpsl-card');
const tpslStrip = linkPane.querySelector('.klv2-drag-strip');
assert.ok(tpslCard && !tpslCard.hidden, 'TP/SL card opens on release');
assert.ok(tpslStrip && !tpslStrip.hidden, 'TP/SL mounts draggable strip for post-release fine-tuning');
assert.ok(parseInt(tpslCard.style.top, 10) >= 150 + 18 || parseInt(tpslCard.style.top, 10) + 152 <= 150 - 18, `TP/SL card must dock >=18px from line, got ${{tpslCard.style.top}}`);
tpslStrip.onpointerdown({{ button: 0, clientY: 150, preventDefault() {{}}, stopPropagation() {{}} }});
assert.equal(tpslCard.hidden, true, 'TP/SL card MUST hide during strip re-drag');
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 120 }}));
assert.equal(tpslCard.hidden, true);
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 120 }}));
assert.equal(tpslCard.hidden, false);
assert.equal(tpslCard.querySelector('[data-ts="px"]').value, '88.00', 'TP/SL card trigger price updates after strip re-drag');
linkDrag.destroy();

// 10. V3 #120: Dual embedded klineHost instances MUST NOT hijack Escape/hotkeys when hidden or behind fullscreen overlay
document.body.getClientRects = () => [{{ width: 1280, height: 800 }}];
const tab1Root = document.createElement('div');
const tab1Pane = document.createElement('div');
Object.defineProperty(tab1Pane, 'clientHeight', {{ value: 400 }});
tab1Pane.getBoundingClientRect = () => ({{ top: 0, left: 0, width: 800, height: 400 }});
tab1Root.appendChild(tab1Pane);
document.body.appendChild(tab1Root);

const tab2Root = document.createElement('div');
const tab2Pane = document.createElement('div');
Object.defineProperty(tab2Pane, 'clientHeight', {{ value: 400 }});
tab2Pane.getBoundingClientRect = () => ({{ top: 0, left: 0, width: 800, height: 400 }});
tab2Root.appendChild(tab2Pane);
document.body.appendChild(tab2Root);

// Simulate Tab 1 hidden (display:none in real browser -> getClientRects() empty) & Tab 2 visible
let tab1Rects = [];
let tab1PolicyActive = true;
tab1Root.getClientRects = () => tab1Rects;
tab1Pane.getClientRects = () => tab1Rects;
tab2Root.getClientRects = () => [{{ width: 800, height: 500 }}];
tab2Pane.getClientRects = () => [{{ width: 800, height: 400 }}];

const stTab1 = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
stTab1.openStock({{ code: '600519.SH', name: '贵州茅台', period: 'd' }});
const stTab2 = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
stTab2.openStock({{ code: '000001.SZ', name: '平安银行', period: 't' }});

let tab1MenuOpen = true, tab2MenuOpen = true;
let tab1CloseMenuCalls = 0, tab2CloseMenuCalls = 0;
let tab1ArrowCalls = 0, tab2ArrowCalls = 0;

// Register Tab 1 FIRST in exact host.js order (keyHandler capture -> overlayDrag capture)
let dragTab1 = null, dragTab2 = null;
const keyTab1 = createKlineKeyHandler({{
  store: stTab1,
  chrome: {{ root: tab1Root, isSearchOpen: () => false, closeSearch: () => {{}}, isMinutePopOpen: () => false, closePopovers: () => {{}}, openSearch: () => {{}}, showToast: () => {{}} }},
  doc: document, win: window, embedded: true,
  keyPolicy: {{ isActive: () => tab1PolicyActive, onArrowRight: () => {{ tab1ArrowCalls += 1; }} }},
  selectPeriod: () => {{}}, cyclePeriod: () => {{}}, navStock: () => {{}}, refresh: () => {{}}, close: () => {{}}, closeDrawingPop: () => false,
  toggleSplitFocus: () => {{}},
  overlays: {{ isMenuOpen: () => tab1MenuOpen, closeMenus: () => {{ tab1MenuOpen = false; tab1CloseMenuCalls += 1; }} }},
  indPanel: {{ isOpen: () => false, close: () => {{}} }},
  drawings: {{ getActiveTool: () => null, hasActiveMode: () => false }},
  compareView: {{ isPopoverOpen: () => false, closePopovers: () => {{}} }},
  addons: {{ isPopoverOpen: () => false, closePopovers: () => {{}} }},
  candleChart: {{ resetView: () => {{}} }},
  get overlayDrag() {{ return dragTab1; }},
}});
document.addEventListener('keydown', keyTab1, true);
dragTab1 = createOverlayDragController({{
  doc: document, embedded: true, isActive: () => tab1PolicyActive,
  candlePane: tab1Pane, intradayPane: null,
  candleChart: linChart, intradayChart: null,
  getState: () => stTab1.get(), getLastPrice: () => 80.0,
}});

// Register Tab 2 SECOND in exact host.js order (visible 分时训练)
const keyTab2 = createKlineKeyHandler({{
  store: stTab2,
  chrome: {{ root: tab2Root, isSearchOpen: () => false, closeSearch: () => {{}}, isMinutePopOpen: () => false, closePopovers: () => {{}}, openSearch: () => {{}}, showToast: () => {{}} }},
  doc: document, win: window, embedded: true,
  keyPolicy: {{ isActive: () => true, onArrowRight: () => {{ tab2ArrowCalls += 1; }} }},
  selectPeriod: () => {{}}, cyclePeriod: () => {{}}, navStock: () => {{}}, refresh: () => {{}}, close: () => {{}}, closeDrawingPop: () => false,
  toggleSplitFocus: () => {{}},
  overlays: {{ isMenuOpen: () => tab2MenuOpen, closeMenus: () => {{ tab2MenuOpen = false; tab2CloseMenuCalls += 1; }} }},
  indPanel: {{ isOpen: () => false, close: () => {{}} }},
  drawings: {{ getActiveTool: () => null, hasActiveMode: () => false }},
  compareView: {{ isPopoverOpen: () => false, closePopovers: () => {{}} }},
  addons: {{ isPopoverOpen: () => false, closePopovers: () => {{}} }},
  candleChart: {{ resetView: () => {{}} }},
  get overlayDrag() {{ return dragTab2; }},
}});
document.addEventListener('keydown', keyTab2, true);
dragTab2 = createOverlayDragController({{
  doc: document, embedded: true, isActive: () => true,
  candlePane: tab2Pane, intradayPane: null,
  candleChart: linChart, intradayChart: null,
  getState: () => stTab2.get(), getLastPrice: () => 80.0,
}});

// Open TP/SL card on BOTH Tab 1 (hidden) and Tab 2 (visible)
dragTab1.syncCostHandles({{ price: 80.0, qty: 1000, availableQty: 1000, label: '成本' }}, true);
dragTab1.beginCostDragFromLine('candle', {{ clientY: 200 }});
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 150 }}));
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 150 }}));
dragTab2.syncCostHandles({{ price: 80.0, qty: 1000, availableQty: 1000, label: '成本' }}, true);
dragTab2.beginCostDragFromLine('candle', {{ clientY: 200 }});
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 150 }}));
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 150 }}));
assert.equal(dragTab1.isActive(), true);
assert.equal(dragTab2.isActive(), true);

// 10a. Hidden Tab 1 (empty getClientRects) must NOT hijack Escape or ArrowRight from visible Tab 2
document.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'ArrowRight', bubbles: true, cancelable: true }}));
assert.equal(tab1ArrowCalls, 0, 'hidden Tab 1 must NOT capture ArrowRight');
assert.equal(tab2ArrowCalls, 1, 'visible Tab 2 must receive ArrowRight');

// First Escape closes Tab 2 TP/SL card while leaving hidden Tab 1 untouched
document.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
assert.equal(dragTab1.isActive(), true, 'hidden Tab 1 drag state must remain untouched');
assert.equal(dragTab2.isActive(), false, 'visible Tab 2 TP/SL card must close on first Escape');
assert.equal(tab1CloseMenuCalls, 0);
assert.equal(tab2CloseMenuCalls, 0);

// Second Escape closes Tab 2 open ctxmenu
document.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
assert.equal(tab1CloseMenuCalls, 0, 'hidden Tab 1 must NOT intercept Escape for menu');
assert.equal(tab2CloseMenuCalls, 1, 'visible Tab 2 must receive Escape to close #klv2-ctxmenu');
assert.equal(tab2MenuOpen, false);

// 10b. keyPolicy.isActive() === false blocks Tab 1 even when Tab 1 DOM rect is non-empty
tab1Rects = [{{ width: 800, height: 500 }}];
tab1PolicyActive = false;
tab2MenuOpen = true;
document.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
assert.equal(dragTab1.isActive(), true, 'inactive keyPolicy Tab 1 must NOT hijack Escape');
assert.equal(tab2CloseMenuCalls, 2, 'visible Tab 2 receives Escape when Tab 1 keyPolicy.isActive()=false');

// 10c. Embedded Tab 2 yields Escape to top fullscreen overlay (win.__v2Overlay.top() truthy)
let fullscreenEscReceived = 0;
const fsOnKey = (ev) => {{ if (ev.key === 'Escape') fullscreenEscReceived += 1; }};
document.addEventListener('keydown', fsOnKey, true);
window.__v2Overlay = {{ top: () => 'kline' }};
tab2MenuOpen = true;
dragTab2.startDragAdjust({{ mode: 'order', price: 82.0, side: 'buy', pane: 'candle' }});
document.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
assert.equal(dragTab2.isActive(), true, 'embedded Tab 2 overlayDrag must yield Escape while fullscreen overlay is on top');
assert.equal(tab2MenuOpen, true, 'embedded Tab 2 keyHandler must yield Escape while fullscreen overlay is on top');
assert.equal(fullscreenEscReceived, 1, 'fullscreen overlay listener registered later must receive Escape');

document.removeEventListener('keydown', keyTab1, true);
document.removeEventListener('keydown', keyTab2, true);
document.removeEventListener('keydown', fsOnKey, true);
delete window.__v2Overlay;

// 10d. Standalone overlay_drag onKey visibility guard: hidden pane1 does not cancel/swallow, visible pane2 cancels
tab1Rects = [];
tab1PolicyActive = true;
assert.equal(dragTab1.isActive(), true);
assert.equal(dragTab2.isActive(), true);
document.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
assert.equal(dragTab1.isActive(), true, 'overlay_drag onKey must skip hidden pane1');
assert.equal(dragTab2.isActive(), false, 'overlay_drag onKey must cancel visible pane2');

dragTab1.destroy();
dragTab2.destroy();

console.log('ALL_KLINE_V3_OK');
"""
    proc = subprocess.run([node, "--input-type=module", "-e", script], cwd=str(ROOT), capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"
    assert "ALL_KLINE_V3_OK" in proc.stdout
