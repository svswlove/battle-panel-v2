# -*- coding: utf-8 -*-
"""V9 K线「预警线/交易线直接拖动改价 + 全量预警类与交易类辅助线防误触锁定系统」契约与 JSDOM 真交互单测。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
ROOT = PLUGIN.parents[2]
V2_DIR = PLUGIN / "frontend" / "v2"

OWNED_JS_BUDGETS = {
    "helper_line_drag.js": 600,
    "overlay_lines.js": 600,
    "overlay_drag.js": 600,
    "host_addons.js": 600,
    "overlays.js": 600,
    "ctx_menu.js": 600,
    "alerts_bar.js": 600,
    "chart_candle.js": 598,
    "chart_intraday.js": 550,
    "host.js": 598,
    "host_chrome.js": 590,
    "styles.js": 600,
    "drawer_score.js": 600,
    "split_info.js": 600,
}


def _node_bin() -> str | None:
    exe = shutil.which("node")
    if exe:
        return exe
    for cand in (r"C:\Program Files\nodejs\node.exe", "/usr/local/bin/node", "/usr/bin/node"):
        if Path(cand).exists():
            return cand
    return None


def test_v9_line_drag_lock_static_budgets_and_imports() -> None:
    ver = str(json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8-sig"))["version"])
    edge_re = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+\.js)(\?v=([^'"]*))?['"]""")
    for fname, budget in OWNED_JS_BUDGETS.items():
        fpath = V2_DIR / fname
        assert fpath.is_file(), f"缺少文件: {fname}"
        src = fpath.read_text(encoding="utf-8-sig")
        lines = len(src.splitlines())
        assert lines <= budget, f"{fname} 行数 {lines} 超过上限 {budget}"
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src), f"{fname} 含裸 hex 色值"
        assert not re.findall(r"rgba?\([^)]*\)", src), f"{fname} 含裸 rgb/rgba 色值"
        for m in edge_re.finditer(src):
            assert m.group(3) == ver, f"{fname} import {m.group(1)} 版本 {m.group(3)} != {ver}"


def test_v9_alert_order_cond_drag_and_full_aux_lock_jsdom() -> None:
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
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="root"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.Element = dom.window.Element;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
globalThis.localStorage = dom.window.localStorage;
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.cancelAnimationFrame = (id) => clearTimeout(id);

const {{ createKlineStore }} = await import('./app/plugins/kline/frontend/v2/store.js?v=0.9.72');
const {{
  readAuxLock, isHelperLineLocked, isLinkedPreviewLocked, describeAuxLockHint,
  setAllAuxLock, toggleAuxBucketLock, toggleSingleLineLock, applyAuxLock,
  resolveDraggedAlertType, createHelperLineDragController,
}} = await import('./app/plugins/kline/frontend/v2/helper_line_drag.js?v=0.9.72');
const {{ helperLineSpec, paintHelperLines, hitTestPlacedLines, createHelperLinesPrimitive }} = await import('./app/plugins/kline/frontend/v2/overlay_lines.js?v=0.9.72');
const {{ buildHelperLines }} = await import('./app/plugins/kline/frontend/v2/host_addons.js?v=0.9.72');
const {{ createOverlayDragController }} = await import('./app/plugins/kline/frontend/v2/overlay_drag.js?v=0.9.72');
const {{ buildContextMenuTree, buildLineTagMenuTree }} = await import('./app/plugins/kline/frontend/v2/ctx_menu.js?v=0.9.72');
const {{ createOverlayController }} = await import('./app/plugins/kline/frontend/v2/overlays.js?v=0.9.72');
const {{ createAlertsBar }} = await import('./app/plugins/kline/frontend/v2/alerts_bar.js?v=0.9.72');
const {{ createHostChrome }} = await import('./app/plugins/kline/frontend/v2/host_chrome.js?v=0.9.72');
const {{ renderHudScoreChip }} = await import('./app/plugins/kline/frontend/v2/drawer_score.js?v=0.9.72');
const {{ renderBoardStrip }} = await import('./app/plugins/kline/frontend/v2/split_info.js?v=0.9.72');
const {{ createIntradayChart }} = await import('./app/plugins/kline/frontend/v2/chart_intraday.js?v=0.9.72');
const {{ createCandleChart }} = await import('./app/plugins/kline/frontend/v2/chart_candle.js?v=0.9.72');
const {{ defaultSlots }} = await import('./app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72');

// ============================================================================
// 1. 双层防误触锁状态机 + 持久化 + 智能展开规则（总锁 / 分类锁 / 单线锁）
// ============================================================================
const memLs = {{}};
const storage = {{
  getItem: (k) => (Object.prototype.hasOwnProperty.call(memLs, k) ? memLs[k] : null),
  setItem: (k, v) => {{ memLs[k] = String(v); }},
}};
const store = createKlineStore({{ storage, remoteSync: false }});
store.openStock({{ code: '600519.SH', name: '贵州茅台', period: 'd' }});
store.setAuxLines({{ cost: true, order: true, tpsl: true, alerts: true }});

const sampleLines = [
  {{ id: 'alert:a1', kind: 'alert', price: 18.50, dp_id: 'a1' }},
  {{ id: 'alert:a2', kind: 'alert', price: 17.20, dp_id: 'a2' }},
  {{ id: 'cost:paper', kind: 'cost', price: 18.10 }},
  {{ id: 'ord:o1', kind: 'order', price: 17.80, order_id: 'o1', side: 'buy', qty: 200 }},
  {{ id: 'cond:c1', kind: 'tpsl', price: 17.50, cond_id: 'c1', condType: 'stop_loss', qty: 300 }},
];
assert.deepEqual(readAuxLock(store.get()), {{ all: false, alert: false, cost: false, order: false, tpsl: false, ids: {{}} }});
assert.equal(describeAuxLockHint(store.get()), '');

// 1a. Lock all -> every line locked; unlock single line 'alert:a1' -> smartly splits 'all' & locks sibling 'alert:a2' so ONLY 'alert:a1' unlocks!
applyAuxLock(store, setAllAuxLock(store.get(), true));
assert.equal(readAuxLock(store.get()).all, true);
assert.equal(describeAuxLockHint(store.get()), '🔒已锁');
assert.ok(sampleLines.every((ln) => isHelperLineLocked(store.get(), ln)));

applyAuxLock(store, toggleSingleLineLock(store.get(), sampleLines[0], sampleLines));
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), false, 'alert:a1 must immediately unlock');
assert.equal(isHelperLineLocked(store.get(), sampleLines[1]), true, 'sibling alert:a2 stays locked');
assert.equal(isHelperLineLocked(store.get(), sampleLines[2]), true, 'cost stays locked');
assert.equal(isHelperLineLocked(store.get(), sampleLines[3]), true, 'order stays locked');
assert.equal(isHelperLineLocked(store.get(), sampleLines[4]), true, 'tpsl/cond stays locked');
assert.equal(describeAuxLockHint(store.get()), '部分锁');

// 1b. Lock all again, then unlock 'alert' category -> splits 'all' into cost/order/tpsl=true & alert=false & clears alert ids
applyAuxLock(store, setAllAuxLock(store.get(), true));
applyAuxLock(store, toggleAuxBucketLock(store.get(), 'alert', sampleLines, false));
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), false);
assert.equal(isHelperLineLocked(store.get(), sampleLines[1]), false);
assert.equal(isHelperLineLocked(store.get(), sampleLines[2]), true);

// 1c. Persistence across store recreation & Unlock All彻底清零
const storeRestored = createKlineStore({{ storage, remoteSync: false }});
assert.equal(isHelperLineLocked(storeRestored.get(), sampleLines[2]), true, 'auxLock must persist in localStorage');
assert.equal(isHelperLineLocked(storeRestored.get(), sampleLines[0]), false);

applyAuxLock(store, toggleSingleLineLock(store.get(), sampleLines[0], sampleLines, true));
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), true);
applyAuxLock(store, setAllAuxLock(store.get(), false));
assert.deepEqual(readAuxLock(store.get()), {{ all: false, alert: false, cost: false, order: false, tpsl: false, ids: {{}} }});
assert.ok(sampleLines.every((ln) => !isHelperLineLocked(store.get(), ln)), 'unlock all must unlock 100% of lines');

// ============================================================================
// 2. 锁定药丸 '🔒 ' 前缀 + 防重叠右缘药丸 pillBox 精准命中 + buildHelperLines 元数据
// ============================================================================
const builtLocked = buildHelperLines({{
  state: (() => {{ applyAuxLock(store, setAllAuxLock(store.get(), true)); return store.get(); }})(),
  lastTrades: {{ cost: {{ paper: 18.10 }} }},
  lastOrderCtx: {{
    orders: [{{ ts_code: '600519.SH', status: 'PARTIAL', paper_order_id: 'o1', side: 'BUY', limit_price: 17.80, qty: 1000, filled_qty: 400 }}],
    conditions: [{{ code: '600519.SH', status: 'ACTIVE', cond_id: 'c1', type: 'stop_loss', qty: 600, trigger: {{ price: 17.50 }} }}],
  }},
  lastAlerts: [{{ dp_id: 'a1', kind: 'price', raw_kind: 'PRICE_ABOVE', op: '>', price: 18.12, enabled: true }}],
}});
assert.ok(builtLocked.every((ln) => ln.locked === true && ln.draggable === false));
assert.equal(builtLocked.find((ln) => ln.kind === 'order').qty, 600, 'partial order carries remaining unfilled qty');

// Stacked right-edge pills: cost at 18.10 (y=190) and alert at 18.12 (y=188) stack apart; clicking pillBox hits exact pill!
const mockCtx = {{
  globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textBaseline: '', textAlign: '',
  save() {{}}, restore() {{}}, setTransform() {{}}, clearRect() {{}}, setLineDash() {{}}, beginPath() {{}}, closePath() {{}},
  moveTo() {{}}, lineTo() {{}}, quadraticCurveTo() {{}}, arc() {{}}, rect() {{}}, clip() {{}}, fillRect() {{}}, strokeRect() {{}}, stroke() {{}}, fill() {{}}, fillText() {{}},
  createLinearGradient: () => ({{ addColorStop() {{}} }}),
  measureText: (t) => ({{ width: String(t).length * 7 }}),
}};
const placed = paintHelperLines(mockCtx, {{
  lines: builtLocked, hideCostPill: true, hr: 1, vr: 1, xLeft: 0, xRight: 600, yMin: 10, yMax: 380,
  priceToY: (p) => (20 - p) * 100,
}});
const costPlaced = placed.find((x) => x.spec.kind === 'cost');
const alertPlaced = placed.find((x) => x.spec.kind === 'alert');
assert.equal(costPlaced.skipPill, false, 'locked cost line must paint canvas pill even if hideCostPill=true');
assert.equal(costPlaced.spec.pillText, '🔒 成本 18.10');
assert.equal(alertPlaced.spec.pillText, '🔒 突破 18.12');
assert.ok(costPlaced.pillBox && alertPlaced.pillBox, 'pillBox recorded on placed items');
const hitCostPill = hitTestPlacedLines(placed, costPlaced.pillBox.y + costPlaced.pillBox.h * 0.5, 7, costPlaced.pillBox.x - 3.5);
const hitAlertPill = hitTestPlacedLines(placed, alertPlaced.pillBox.y - 3.5, 7, alertPlaced.pillBox.x + 5);
const hitCostDashOnly = hitTestPlacedLines(placed, costPlaced.y, 7, 120);
assert.equal(hitCostPill.id, 'cost:paper', 'clicking stacked cost pillBox (±4px pad) hits cost:paper accurately');
assert.equal(hitCostPill.inPill, true, 'pillBox hit sets inPill: true');
assert.equal(hitAlertPill.id, 'alert:a1', 'clicking stacked alert pillBox hits alert:a1 accurately');
assert.equal(hitAlertPill.inPill, true, 'pillBox hit sets inPill: true');
assert.equal(hitCostDashOnly.id, 'cost:paper');
assert.equal(hitCostDashOnly.inPill, false, 'horizontal dashed line hit away from pill sets inPill: false');

applyAuxLock(store, setAllAuxLock(store.get(), false));

// ============================================================================
// 3. K线画布直拖改价：价格预警线（跨现价自动切方向 / 同向先删后加 / 失败自动回滚）+ 止盈止损线 + 委托挂单线
// ============================================================================
const candlePane = document.createElement('div');
Object.defineProperty(candlePane, 'clientHeight', {{ value: 400 }});
candlePane.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 800, height: 400 }});
document.body.appendChild(candlePane);
// Linear mapping: price = 20 - y * 0.01  <=>  y = (20 - price) * 100
const linCandleChart = {{
  priceAtY: (y) => 20 - Number(y) * 0.01,
  yOfPrice: (p) => (20 - Number(p)) * 100,
  getRightAxisWidth: () => 64,
}};

let liveAlerts = [
  {{ dp_id: 'dp_above_1', kind: 'price', raw_kind: 'PRICE_ABOVE', op: '>', price: 18.50, value: 18.50, enabled: true }},
];
const apiCalls = [];
let rejectNextAlertAdd = false;
let rejectNextCondAdd = false;
const toasts = [];
const previews = [];

const helperDrag = createHelperLineDragController({{
  doc: document,
  candlePane, intradayPane: candlePane,
  candleChart: linCandleChart, intradayChart: linCandleChart,
  getState: () => store.get(),
  getLastPrice: () => 18.00,
  getAlerts: () => liveAlerts,
  onPreviewLine: (p, s, l) => previews.push([p, s, l]),
  onClearPreview: () => {{}},
  onOptimisticAlertUpdate: (dpId, patch) => {{
    liveAlerts = liveAlerts.map((a) => (a.dp_id === dpId ? Object.assign({{}}, a, patch) : a));
  }},
  onToast: (m, k) => toasts.push([m, k]),
  fetch: async (url, opt) => {{
    const body = opt?.body ? JSON.parse(opt.body) : null;
    apiCalls.push([url, body]);
    if (url === '/api/p/alert/alert/write') {{
      if (body.action === 'add' && rejectNextAlertAdd) {{
        rejectNextAlertAdd = false;
        return {{ ok: true, status: 200, json: async () => ({{ ok: false, error: '持仓保护价冲突' }}) }};
      }}
      return {{ ok: true, status: 200, json: async () => ({{ ok: true, entry: {{ theme: body.type }} }}) }};
    }}
    if (url === '/api/condition/add' && rejectNextCondAdd) {{
      rejectNextCondAdd = false;
      return {{ ok: false, status: 422, json: async () => ({{ detail: '止损触发价必须低于现价' }}) }};
    }}
    return {{ ok: true, status: 200, json: async () => ({{ ok: true }}) }};
  }},
}});

// 3a. Light click (< 3px) does NOT trigger API request
const unlockedLines1 = buildHelperLines({{ state: store.get(), lastAlerts: liveAlerts }});
assert.equal(helperDrag.beginLineDrag('candle', {{ clientY: 150 }}, unlockedLines1[0]), true);
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 151 }}));
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 151 }}));
assert.equal(apiCalls.length, 0, 'click <3px must emit zero network requests');

// 3b. Same-direction alert drag: 18.50 (y=150) -> 18.85 (y=115), above lastPrice 18.00 => remove then add
assert.equal(helperDrag.beginLineDrag('candle', {{ clientY: 150 }}, unlockedLines1[0]), true);
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 115 }}));
assert.equal(helperDrag.getDraggingId(), 'alert:dp_above_1', 'static alert line hidden during drag');
assert.ok(previews[previews.length - 1][2].startsWith('突破 18.85 +4.72%'));
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 115 }}));
await new Promise((r) => setTimeout(r, 15));
assert.equal(apiCalls.length, 2);
assert.deepEqual(apiCalls[0], ['/api/p/alert/alert/write', {{ action: 'remove', dp_id: 'dp_above_1' }}]);
assert.equal(apiCalls[1][1].action, 'add');
assert.equal(apiCalls[1][1].type, 'PRICE_ABOVE');
assert.equal(apiCalls[1][1].value, 18.85);

// 3c. Cross lastPrice (18.00): 18.85 (y=115) dragged below 18.00 to 17.60 (y=240) => auto switches to PRICE_BELOW (add new first, then remove old!)
apiCalls.length = 0;
const unlockedLines2 = buildHelperLines({{ state: store.get(), lastAlerts: liveAlerts }});
assert.equal(helperDrag.beginLineDrag('candle', {{ clientY: 115 }}, unlockedLines2[0]), true);
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 240 }}));
assert.ok(previews[previews.length - 1][2].startsWith('跌破 17.60 -2.22%'));
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 240 }}));
await new Promise((r) => setTimeout(r, 15));
assert.equal(apiCalls.length, 2);
assert.equal(apiCalls[0][1].action, 'add');
assert.equal(apiCalls[0][1].type, 'PRICE_BELOW');
assert.equal(apiCalls[0][1].value, 17.60);
assert.deepEqual(apiCalls[1][1], {{ action: 'remove', dp_id: 'dp_above_1' }});

// 3d. If another independent alert already exists on PRICE_ABOVE, dragging PRICE_BELOW across lastPrice keeps PRICE_BELOW without overwriting!
assert.equal(
  resolveDraggedAlertType('PRICE_BELOW', 18.40, 18.00, [
    {{ dp_id: 'dp_below', kind: 'price', raw_kind: 'PRICE_BELOW', op: '<', price: 17.60 }},
    {{ dp_id: 'dp_other_above', kind: 'price', raw_kind: 'PRICE_ABOVE', op: '>', price: 19.00 }},
  ], 'dp_below'),
  'PRICE_BELOW',
);

// 3e. Backend rejection on same-type alert add -> AUTOMATICALLY ROLLS BACK original alert at origPrice!
apiCalls.length = 0;
toasts.length = 0;
rejectNextAlertAdd = true;
const unlockedLines3 = buildHelperLines({{ state: store.get(), lastAlerts: liveAlerts }});
assert.equal(unlockedLines3[0].price, 17.60);
helperDrag.beginLineDrag('candle', {{ clientY: 240 }}, unlockedLines3[0]);
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 260 }})); // 17.40
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 260 }}));
await new Promise((r) => setTimeout(r, 20));
assert.equal(apiCalls.length, 3, 'remove -> failed add(17.40) -> rollback add(17.60)');
assert.equal(apiCalls[0][1].action, 'remove');
assert.equal(apiCalls[1][1].value, 17.40);
assert.equal(apiCalls[2][1].action, 'add');
assert.equal(apiCalls[2][1].value, 17.60, 'must re-add original 17.60 alert on failure');
assert.equal(liveAlerts[0].price, 17.60, 'optimistic memory state reverted to 17.60');
assert.equal(toasts[toasts.length - 1][1], 'err');

// 3f. Stop-loss condition line drag: success + risk-control rejection auto-rollback
apiCalls.length = 0;
const condLines = buildHelperLines({{
  state: store.get(),
  lastOrderCtx: {{ conditions: [{{ code: '600519.SH', status: 'ACTIVE', cond_id: 'c_sl_1', type: 'stop_loss', qty: 500, trigger: {{ price: 17.50 }} }}] }},
}});
assert.equal(helperDrag.beginLineDrag('candle', {{ clientY: 250 }}, condLines[0]), true);
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 270 }})); // 17.30
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 270 }}));
await new Promise((r) => setTimeout(r, 15));
assert.deepEqual(apiCalls[0], ['/api/condition/cancel', {{ cond_id: 'c_sl_1' }}]);
assert.equal(apiCalls[1][0], '/api/condition/add');
assert.equal(apiCalls[1][1].trigger_price, 17.30);

// Drag stop-loss above current price -> rejected -> auto-restores 17.50!
apiCalls.length = 0;
rejectNextCondAdd = true;
helperDrag.beginLineDrag('candle', {{ clientY: 250 }}, condLines[0]);
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 160 }})); // 18.40 > 18.00
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 160 }}));
await new Promise((r) => setTimeout(r, 20));
assert.equal(apiCalls.length, 3, 'cancel -> failed add(18.40) -> rollback add(17.50)');
assert.equal(apiCalls[2][1].trigger_price, 17.50);

// 3g. Pending limit order line drag: cancels old order_id and places new limit order
apiCalls.length = 0;
const ordLines = buildHelperLines({{
  state: store.get(),
  lastOrderCtx: {{ orders: [{{ ts_code: '600519.SH', status: 'REPORTED', paper_order_id: 'ord_1', side: 'BUY', limit_price: 17.80, qty: 400, filled_qty: 0 }}] }},
}});
assert.equal(helperDrag.beginLineDrag('candle', {{ clientY: 220 }}, ordLines[0]), true);
document.dispatchEvent(Object.assign(new dom.window.Event('pointermove'), {{ clientY: 235 }})); // 17.65
document.dispatchEvent(Object.assign(new dom.window.Event('pointerup'), {{ clientY: 235 }}));
await new Promise((r) => setTimeout(r, 15));
assert.deepEqual(apiCalls[0], ['/api/order/cancel', {{ order_id: 'ord_1' }}]);
assert.equal(apiCalls[1][0], '/api/order/place');
assert.equal(apiCalls[1][1].price, 17.65);
assert.equal(apiCalls[1][1].qty, 400);

// ============================================================================
// 4. 分时图 (chart_intraday.js) 直拖预警线 + 锁定后 100% 穿透给分时水平拖日零误触！
// ============================================================================
const intraListeners = new Map();
const intraCv = {{
  width: 800, height: 400, clientWidth: 800, clientHeight: 400, style: {{ cursor: '' }},
  getBoundingClientRect: () => ({{ left: 0, top: 0, width: 800, height: 400 }}),
  getContext: () => mockCtx,
  addEventListener: (ev, fn) => {{ if (!intraListeners.has(ev)) intraListeners.set(ev, new Set()); intraListeners.get(ev).add(fn); }},
  removeEventListener: (ev, fn) => intraListeners.get(ev)?.delete(fn),
}};
const fireIntra = (ev, p) => {{ (intraListeners.get(ev) || []).forEach((fn) => fn(Object.assign({{ preventDefault() {{}}, stopPropagation() {{}} }}, p))); }};
const intraBox = {{
  ownerDocument: {{ createElement: () => intraCv, documentElement: {{ getAttribute: () => 'dark' }}, defaultView: {{ getComputedStyle: () => ({{ getPropertyValue: () => '' }}) }} }},
  appendChild() {{}}, removeChild() {{}},
}};
const slots = defaultSlots();
const intraData = {{
  date: '20261211', prev_close: 18.00,
  points: slots.slice(0, 120).map((t, i) => ({{ t, close: 17.60 + (i % 10) * 0.08, avg: 18.00, volume: 1000, amount: 18000 }})),
}};
let intraHelperDrags = 0;
let intraDaySteps = 0;
const intraChart = createIntradayChart(intraBox, store, null, {{
  onHelperLinePointerDown: (_ev, hit) => {{ intraHelperDrags += 1; return hit.kind === 'alert'; }},
  onStepDay: () => {{ intraDaySteps += 1; }},
}});
intraChart.setData(intraData, {{ width: 800, height: 400 }});

// 4a. Unlocked alert line on intraday chart: hover shows ns-resize, pointerdown triggers line drag (NOT day step!)
const intraAlertUnlocked = buildHelperLines({{ state: store.get(), lastAlerts: [{{ dp_id: 'ia1', kind: 'price', op: '>', price: 18.20, enabled: true }}] }});
intraChart.setExtraLines(intraAlertUnlocked);
const yAlertIntra = intraChart.yOfPrice(18.20);
fireIntra('pointermove', {{ clientX: 300, clientY: yAlertIntra }});
assert.equal(intraCv.style.cursor, 'ns-resize', 'hovering unlocked alert line on intraday shows ns-resize');
fireIntra('pointerdown', {{ button: 0, pointerId: 10, clientX: 300, clientY: yAlertIntra }});
fireIntra('pointermove', {{ pointerId: 10, clientX: 520, clientY: yAlertIntra }});
fireIntra('pointerup', {{ pointerId: 10, clientX: 520, clientY: yAlertIntra }});
assert.equal(intraHelperDrags, 1, 'unlocked intraday alert line initiates line drag');
assert.equal(intraDaySteps, 0, 'intraday day-step must not fire while dragging helper line');

// 4b. Lock alert lines -> pill has 🔒, cursor is grab (never ns-resize), pointerdown+drag 100% passes through to pan/step intraday!
applyAuxLock(store, toggleAuxBucketLock(store.get(), 'alert', intraAlertUnlocked, true));
const intraAlertLocked = buildHelperLines({{ state: store.get(), lastAlerts: [{{ dp_id: 'ia1', kind: 'price', op: '>', price: 18.20, enabled: true }}] }});
intraChart.setExtraLines(intraAlertLocked);
const hitOnLockedIntra = intraChart.hitTestHelper(yAlertIntra, 300);
assert.ok(hitOnLockedIntra && hitOnLockedIntra.locked === true, 'hitTestHelper still identifies locked line for right-click menu');
assert.equal(hitOnLockedIntra.pillText, '🔒 突破 18.20');
fireIntra('pointermove', {{ clientX: 300, clientY: yAlertIntra }});
assert.notEqual(intraCv.style.cursor, 'ns-resize', 'locked line must NEVER show ns-resize cursor');
fireIntra('pointerdown', {{ button: 0, pointerId: 11, clientX: 220, clientY: yAlertIntra }});
fireIntra('pointermove', {{ pointerId: 11, clientX: 520, clientY: yAlertIntra }});
fireIntra('pointerup', {{ pointerId: 11, clientX: 520, clientY: yAlertIntra }});
assert.equal(intraHelperDrags, 1, 'locked line must 100% block line drag (zero mis-touch)');
assert.equal(intraDaySteps, 1, 'pointerdown on locked line passes straight through to intraday chart pan');
assert.equal(helperDrag.beginLineDrag('candle', {{ clientY: 180 }}, intraAlertLocked[0]), false);
intraChart.destroy();
applyAuxLock(store, setAllAuxLock(store.get(), false));

// 4c. K线蜡烛图 (chart_candle.js) 通用辅助线悬停 ns-resize、直拖入口、主图均线截断不压扁 K 线及锁定后 100% 穿透防误触！
let lcCrosshairCb = null;
let lastChartOpts = null;
const addedSeriesLog = [];
const lcAttachedPrims = [];
window.LightweightCharts = {{
  LineStyle: {{ SparseDotted: 4, Dashed: 2 }},
  CrosshairMode: {{ Normal: 0 }},
  CandlestickSeries: 'Candlestick',
  LineSeries: 'Line',
  HistogramSeries: 'Histogram',
  createSeriesMarkers: () => ({{ setMarkers() {{}} }}),
  createChart: (_el, cOpts) => {{
    lastChartOpts = cOpts;
    return {{
      applyOptions() {{}},
      resize() {{}},
      remove() {{}},
      panes: () => [{{ getHeight: () => 360, setStretchFactor() {{}}, getSeries: () => [] }}, {{ getHeight: () => 120, setStretchFactor() {{}}, getSeries: () => [] }}],
      priceScale: () => ({{ applyOptions() {{}}, width: () => 64 }}),
      timeScale: () => ({{
        applyOptions() {{}}, width: () => 736,
        getVisibleLogicalRange: () => ({{ from: 0, to: 10 }}),
        setVisibleLogicalRange() {{}},
        subscribeVisibleLogicalRangeChange() {{}},
        timeToCoordinate: () => 200,
        coordinateToTime: () => 1700000000,
        coordinateToLogical: () => 0,
        logicalToCoordinate: () => 200,
      }}),
      subscribeCrosshairMove: (fn) => {{ lcCrosshairCb = fn; }},
      subscribeClick() {{}},
      removePane() {{}},
      removeSeries() {{}},
      addSeries: (type, sOpts, paneIdx = 0) => {{
        const rec = {{ type, opts: Object.assign({{}}, sOpts), paneIdx }};
        addedSeriesLog.push(rec);
        return {{
          applyOptions(nextOpts) {{ Object.assign(rec.opts, nextOpts); }},
          setData() {{}},
          createPriceLine: () => ({{ applyOptions() {{}} }}),
          priceToCoordinate: (p) => (20 - Number(p)) * 100,
          coordinateToPrice: (y) => 20 - Number(y) * 0.01,
          attachPrimitive: (pr) => {{
            lcAttachedPrims.push(pr);
            pr.attached?.({{
              chart: {{ panes: () => [{{ getHeight: () => 360 }}] }},
              series: {{ priceToCoordinate: (p) => (20 - Number(p)) * 100 }},
              requestUpdate: () => {{
                pr.paneViews?.().forEach((v) => v.renderer?.().draw?.({{
                  useBitmapCoordinateSpace: (fn) => fn({{ context: mockCtx, horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: {{ width: 800, height: 360 }} }}),
                }}));
              }},
            }});
          }},
        }};
      }},
    }};
  }},
}};
store.applySettings({{
  main: {{ ma: {{ enabled: true, lines: [{{ label: 'MA60', period: 60, color: 'var(--accent)', visible: true }}] }}, boll: {{ enabled: true, period: 20, multiplier: 2 }} }},
  sub: {{ amount: true, kdj: true }},
}});
const cBox = document.createElement('div');
Object.defineProperty(cBox, 'clientWidth', {{ value: 800 }});
Object.defineProperty(cBox, 'clientHeight', {{ value: 360 }});
cBox.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 800, height: 360 }});
document.body.appendChild(cBox);
let candleHelperDrags = 0;
const cChart = createCandleChart(cBox, store, null, {{
  onHelperLinePointerDown: (_ev, hit) => {{ candleHelperDrags += 1; return hit.kind === 'alert'; }},
}});
cChart.setData({{ bars: [{{ t: '20261210', o: 17.8, h: 18.4, l: 17.7, c: 18.0, v: 1000, a: 18000 }}] }}, {{ code: '600519.SH', period: 'd' }});
assert.deepEqual(lastChartOpts.rightPriceScale.scaleMargins, {{ top: 0.11, bottom: 0.08 }}, 'main pane rightPriceScale uses compact 0.11/0.08 margins');
const mainLines = addedSeriesLog.filter((s) => s.paneIdx === 0 && s.type === 'Line');
assert.ok(mainLines.length >= 5, 'sYellow + sWhite + MA + BOLL line series mounted on pane 0');
assert.ok(mainLines.every((s) => typeof s.opts.autoscaleInfoProvider === 'function' && s.opts.autoscaleInfoProvider() === null), 'all main-pane overlay lines return null from autoscaleInfoProvider so candlesticks never compress');
const subLines = addedSeriesLog.filter((s) => s.paneIdx >= 1 && s.type === 'Line');
assert.ok(subLines.length >= 2 && subLines.every((s) => typeof s.opts.autoscaleInfoProvider === 'function' && s.opts.autoscaleInfoProvider(() => ({{ priceRange: {{ minValue: 0, maxValue: 100 }} }}))?.priceRange?.maxValue === 100), 'sub-pane line series keep tightAutoscale untouched');
const cAlertUnlocked = buildHelperLines({{ state: store.get(), lastAlerts: [{{ dp_id: 'ca1', kind: 'price', op: '>', price: 18.50, enabled: true }}] }});
cChart.setExtraLines(cAlertUnlocked);
lcCrosshairCb({{ time: 1700000000, point: {{ x: 250, y: 150 }} }});
assert.equal(cBox.style.cursor, 'ns-resize', 'unlocked alert line on candleChart shows ns-resize');
const cDownEv1 = Object.assign(new dom.window.Event('pointerdown', {{ bubbles: true, cancelable: true }}), {{ button: 0, clientX: 250, clientY: 150 }});
cBox.dispatchEvent(cDownEv1);
assert.equal(candleHelperDrags, 1, 'candleChart pointerdown triggers onHelperLinePointerDown when unlocked');
assert.equal(cDownEv1.defaultPrevented, true);

// Lock alert line on candleChart -> cursor resets to '', pointerdown is NOT prevented (pans K-line cleanly!)
applyAuxLock(store, toggleAuxBucketLock(store.get(), 'alert', cAlertUnlocked, true));
const cAlertLocked = buildHelperLines({{ state: store.get(), lastAlerts: [{{ dp_id: 'ca1', kind: 'price', op: '>', price: 18.50, enabled: true }}] }});
cChart.setExtraLines(cAlertLocked);
assert.equal(cChart.hitTestHelper(150, 250)?.locked, true);
lcCrosshairCb({{ time: 1700000000, point: {{ x: 250, y: 150 }} }});
assert.equal(cBox.style.cursor, '', 'locked alert line on candleChart must NOT show ns-resize');
const cDownEv2 = Object.assign(new dom.window.Event('pointerdown', {{ bubbles: true, cancelable: true }}), {{ button: 0, clientX: 250, clientY: 150 }});
cBox.dispatchEvent(cDownEv2);
assert.equal(candleHelperDrags, 1, 'locked alert line on candleChart must NOT trigger drag');
assert.equal(cDownEv2.defaultPrevented, false, 'locked alert line lets pointerdown pass through to K-line pan');
cChart.destroy();
delete window.LightweightCharts;
applyAuxLock(store, setAllAuxLock(store.get(), false));

// ============================================================================
// 5. 成本线锁定隐藏 .klv2-cost-handle & 联动预览虚线锁定隐藏 .klv2-drag-strip
// ============================================================================
let costLockedFlag = false;
let costTagCtxEvent = null;
const ovDrag = createOverlayDragController({{
  doc: document, candlePane, intradayPane: null,
  candleChart: linCandleChart, intradayChart: null,
  getState: () => store.get(),
  getLastPrice: () => 18.00,
  isCostLocked: () => costLockedFlag,
  onCostTagContextMenu: (ev, pane, ci) => {{ costTagCtxEvent = {{ ev, pane, ci }}; }},
  onPreviewLine: (p, s, l) => previews.push([p, s, l]),
  onClearPreview: () => {{}},
}});
ovDrag.syncCostHandles({{ price: 18.10, qty: 1000, availableQty: 1000, label: '成本' }}, true);
assert.equal(ovDrag.hasCostHandle(), true);
const costHandleBtn = candlePane.querySelector('.klv2-cost-handle');
assert.equal(costHandleBtn.hidden, false);
assert.ok(costHandleBtn.title.includes('右键标签可锁定'));

// Lock cost line -> syncCostHandles(..., !costLocked) hides floating .klv2-cost-handle & blocks beginCostDragFromLine
costLockedFlag = true;
applyAuxLock(store, toggleAuxBucketLock(store.get(), 'cost', [], true));
ovDrag.syncCostHandles({{ price: 18.10, qty: 1000, availableQty: 1000, label: '成本' }}, !costLockedFlag);
assert.equal(ovDrag.hasCostHandle(), false, 'locked cost line hides floating DOM handle so canvas draws 🔒 成本 pill');
assert.equal(costHandleBtn.hidden, true);
assert.equal(ovDrag.beginCostDragFromLine('candle', {{ clientY: 190 }}), false, 'locked cost line blocks drag');

// Linked order drawer draft preview strip: NEVER blocked by existing-order/all anti-misclick locks!
ovDrag.syncLinkedPreview({{ price: 17.90, side: 'buy', label: '买入 17.90' }});
assert.equal(candlePane.querySelector('.klv2-drag-strip').hidden, false);
applyAuxLock(store, toggleAuxBucketLock(store.get(), 'order', [], true));
assert.equal(isLinkedPreviewLocked(store.get(), 'buy'), false);
ovDrag.reposition();
assert.equal(candlePane.querySelector('.klv2-drag-strip').hidden, false, 'locked existing orders must NOT block order-drawer draft preview dragging');
applyAuxLock(store, setAllAuxLock(store.get(), true));
ovDrag.reposition();
assert.equal(candlePane.querySelector('.klv2-drag-strip').hidden, false, 'global auxLock must NOT block order-drawer draft preview dragging');
applyAuxLock(store, setAllAuxLock(store.get(), false));
ovDrag.reposition();
assert.equal(candlePane.querySelector('.klv2-drag-strip').hidden, false);
ovDrag.clearLinkedPreview(false);
costLockedFlag = false;
ovDrag.syncCostHandles({{ price: 18.10, qty: 1000, availableQty: 1000, label: '成本' }}, true);

// ============================================================================
// 6. V10 标签右键专属锁定菜单 vs 画布精简 3 分组右键菜单 vs 均线预警标签命中 vs 紧凑 2 行 HUD
// ============================================================================
let menuPreviewSet = 0;
let menuPreviewCleared = 0;
let canceledOid = null;
let canceledCid = null;
const ovStage = document.createElement('div');
document.body.appendChild(ovStage);
const ovCtl = createOverlayController(store, null, {{
  getLastPrice: () => 18.00,
  getHelperLines: () => sampleLines,
  onPreviewLine: () => {{ menuPreviewSet += 1; }},
  onClearPreview: () => {{ menuPreviewCleared += 1; }},
  onCancelOrder: (oid) => {{ canceledOid = oid; }},
  onCancelCond: (cid) => {{ canceledCid = cid; }},
}});
ovCtl.mount(ovStage);

// 6a. Right-click directly on helper line's PILL TAG (inPill: true) -> opens buildLineTagMenuTree, clears preview line!
const hitAlertTag = {{ id: 'alert:a1', kind: 'alert', price: 18.50, cleanLabel: '突破 18.50', inPill: true, raw: {{ id: 'alert:a1', kind: 'alert', dp_id: 'a1', label: '突破 18.50' }} }};
menuPreviewSet = 0; menuPreviewCleared = 0;
ovCtl.openContextMenu({{ clientX: 560, clientY: 150 }}, {{ price: 18.50, pane: 'candle', period: 'd', hitLine: hitAlertTag }});
const ctxRoot = document.getElementById('klv2-ctxmenu');
assert.ok(ctxRoot && !ctxRoot.hidden);
assert.equal(menuPreviewSet, 0, 'right-clicking a tag must NOT spawn virtual price preview line');
assert.ok(menuPreviewCleared >= 1);
assert.equal(ctxRoot.querySelector('.klv2-ctx-hd b').textContent, '预警标签 · 突破 18.50');
assert.equal(ctxRoot.querySelector('[data-sub="trade"]'), null, 'tag menu must not mix normal K-line trade items');
const lockLineItem = ctxRoot.querySelector('[data-act="aux_lock_line"]');
assert.ok(lockLineItem.textContent.includes('🔒 锁定此线'));
assert.ok(ctxRoot.querySelector('[data-act="alert_del"]').textContent.includes('删除此预警'));
lockLineItem.click();
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), true, 'clicking 锁定此线 in tag menu locks alert:a1');

// Re-open on locked alert:a1 pill tag -> shows '🔓 解锁此线（允许拖动）'
ovCtl.openContextMenu({{ clientX: 560, clientY: 150 }}, {{ price: 18.50, pane: 'candle', period: 'd', hitLine: hitAlertTag }});
const unlockLineItem = ctxRoot.querySelector('[data-act="aux_lock_line"]');
assert.ok(unlockLineItem.textContent.includes('🔓 解锁此线'));
unlockLineItem.click();
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), false, 'clicking 解锁此线 unlocks alert:a1');

// Order & Condition pill tag menus expose order_cancel_line / cond_cancel_line
const ordTagTree = buildLineTagMenuTree({{ state: store.get(), hitLine: {{ id: 'ord:o1', kind: 'order', cleanLabel: '委买 17.80', inPill: true, raw: {{ order_id: 'o1' }} }} }});
assert.equal(ordTagTree.header.name, '挂单标签 · 委买 17.80');
assert.ok(ordTagTree.items.some((x) => x.act === 'order_cancel_line' && x.data.oid === 'o1'));
const condTagTree = buildLineTagMenuTree({{ state: store.get(), hitLine: {{ id: 'cond:c1', kind: 'tpsl', cleanLabel: '止损 17.50', inPill: true, raw: {{ cond_id: 'c1' }} }} }});
assert.equal(condTagTree.header.name, '条件单标签 · 止损 17.50');
assert.ok(condTagTree.items.some((x) => x.act === 'cond_cancel_line' && x.data.cid === 'c1'));

// 6b. Right-click on .klv2-cost-handle DOM capsule -> routes via onCostTagContextMenu -> opens '成本标签 · 成本 18.10' lock menu!
const costCtxEv = new dom.window.MouseEvent('contextmenu', {{ bubbles: true, cancelable: true, clientX: 540, clientY: 190 }});
costHandleBtn.dispatchEvent(costCtxEv);
assert.equal(costCtxEv.defaultPrevented, true);
assert.ok(costTagCtxEvent && costTagCtxEvent.pane === 'candle' && costTagCtxEvent.ci.price === 18.10);
const costLb = (costTagCtxEvent.ci.label || '成本') + ' ' + Number(costTagCtxEvent.ci.price).toFixed(2);
ovCtl.openContextMenu(costTagCtxEvent.ev, {{
  price: costTagCtxEvent.ci.price, pane: costTagCtxEvent.pane,
  hitLine: {{ id: 'cost:paper', kind: 'cost', price: costTagCtxEvent.ci.price, cleanLabel: costLb, pillText: costLb, inPill: true, raw: {{ id: 'cost:paper', kind: 'cost', price: costTagCtxEvent.ci.price, label: costLb }} }},
}});
assert.equal(ctxRoot.querySelector('.klv2-ctx-hd b').textContent, '成本标签 · 成本 18.10');
ctxRoot.querySelector('[data-act="aux_lock_line"]').click();
assert.equal(isHelperLineLocked(store.get(), sampleLines[2]), true, 'cost handle right-click locks cost:paper');
applyAuxLock(store, setAllAuxLock(store.get(), false));

// 6c. Right-click on horizontal dashed line (inPill: false) or blank canvas -> opens clean 3-group K-line context menu WITHOUT lock clutter!
const hitAlertDashOnly = {{ id: 'alert:a1', kind: 'alert', price: 18.50, cleanLabel: '突破 18.50', inPill: false, raw: {{ id: 'alert:a1', kind: 'alert', dp_id: 'a1' }} }};
menuPreviewSet = 0;
ovCtl.openContextMenu({{ clientX: 220, clientY: 150 }}, {{ price: 18.50, pane: 'candle', period: 'd', hitLine: hitAlertDashOnly }});
assert.equal(menuPreviewSet, 1, 'canvas/dashed-line right-click sets normal price reference preview line');
const grpTitles = [...ctxRoot.querySelectorAll('.klv2-ctx-grp')].map((el) => el.textContent);
assert.deepEqual(grpTitles, ['交易与预警', '自选与标签', '交易与辅助线']);
assert.equal(ctxRoot.querySelector('[data-act="aux_lock_line"]'), null, 'inPill:false must NOT show tag lock menu');
assert.ok(ctxRoot.querySelector('[data-sub="label"]'), '本票标签 moved directly under 自选与标签');
assert.equal(ctxRoot.querySelector('[data-sub="draw"]'), null, 'redundant draw submenu removed');
assert.equal(ctxRoot.querySelector('[data-act="draw_clear"]'), null);
assert.equal(ctxRoot.querySelector('[data-act="copy_price"]'), null);
assert.equal(ctxRoot.querySelector('[data-act="reset"]'), null);
assert.equal(ctxRoot.querySelector('[data-act="open_settings"]'), null);
const cleanTree = buildContextMenuTree({{ state: store.get(), price: 18.35, period: 'd', lastPrice: 18.00, alerts: liveAlerts, hitLine: hitAlertTag }});
const auxSub = cleanTree.items.find((x) => x.id === 'aux');
assert.equal(auxSub.children.some((c) => c.act === 'aux_lock_all' || c.id === 'aux_lock_cat'), false, 'lock items completely removed from aux submenu');
assert.equal(cleanTree.items.find((x) => x.id === 'alert').children.some((c) => c.act === 'alert_drag'), false, 'alert_drag removed');

// 6d. Top-bar alerts_bar.js: V9 lock clutter removed + dynamic MA alert micro-tag hitTestMaTag -> tag menu
const headEl = document.createElement('div');
const watchBtn = document.createElement('button');
headEl.appendChild(watchBtn);
document.body.appendChild(headEl);
const alertsBar = createAlertsBar(store, {{ root: headEl, els: {{ head: headEl, watchBtn }} }}, null, {{ doc: document }});
alertsBar.setAlerts([
  {{ dp_id: 'a1', kind: 'price', op: '>', price: 18.50, enabled: true }},
  {{ dp_id: 'ma_w1', kind: 'line', raw_kind: 'LINE_BELOW', line: 'white', op: '<', enabled: true }},
]);
alertsBar.setCandleContext([{{ time: 1700000000, close: 18.20, white: 18.00 }}], {{ white: [18.00] }});
headEl.querySelector('.klv2-alert-pill').click();
const alertPop = document.querySelector('.klv2-alert-pop');
assert.ok(alertPop && !alertPop.hidden);
assert.equal(alertPop.querySelector('[data-ap-lock-cat]'), null, 'alerts popover header must NOT have lock checkbox');
assert.equal(alertPop.querySelector('[data-ap-lock]'), null, 'alerts popover rows must NOT have lock buttons');
assert.ok(alertPop.querySelector('[data-ap-master]') && alertPop.querySelector('[data-ap-del="a1"]'));

const maPrim = alertsBar.getMaPrimitive();
maPrim.attached({{
  chart: {{ timeScale: () => ({{ timeToCoordinate: () => 420 }}) }},
  series: {{ priceToCoordinate: () => 200 }},
  requestUpdate: () => {{}},
}});
maPrim.paneViews()[0].renderer().draw({{
  useBitmapCoordinateSpace: (fn) => fn({{ context: mockCtx, horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: {{ width: 800, height: 360 }} }}),
}});
const boxes = maPrim.getState()._tagBoxes;
assert.equal(boxes.length, 1);
const hitMa = alertsBar.hitTestMaTag(boxes[0].x + 4, boxes[0].y + 4);
assert.ok(hitMa && hitMa.inPill === true && hitMa.dynamicNoDrag === true && hitMa.raw.dp_id === 'ma_w1');
ovCtl.openContextMenu({{ clientX: 440, clientY: 200 }}, {{ price: 18.00, pane: 'candle', period: 'd', hitLine: hitMa }});
assert.ok(ctxRoot.querySelector('.klv2-ctx-hd b').textContent.startsWith('预警标签 · 跌破白线'));
assert.ok(ctxRoot.innerHTML.includes('动态均线预警（自动跟随均线）'));
assert.ok(ctxRoot.querySelector('[data-act="aux_lock_all"]'));
assert.ok(ctxRoot.querySelector('[data-act="alert_del"]'));
alertsBar.setMasterVisible(false);
maPrim.paneViews()[0].renderer().draw({{
  useBitmapCoordinateSpace: (fn) => fn({{ context: mockCtx, horizontalPixelRatio: 1, verticalPixelRatio: 1, bitmapSize: {{ width: 800, height: 360 }} }}),
}});
assert.equal(alertsBar.hitTestMaTag(boxes[0].x + 4, boxes[0].y + 4), null, 'disabled MA alert clears _tagBoxes');

// 6e. Compact 2-row .klv2-hud-row layout + deduplicated renderHudScoreChip + standard maxConc=2
const hostMount = document.createElement('div');
document.body.appendChild(hostMount);
const chrome = createHostChrome(store, null, {{ doc: document, embedded: true, container: hostMount }});
const hudRows = chrome.els.candleHud.querySelectorAll('.klv2-hud-row');
assert.equal(hudRows.length, 2, 'candleHud wraps items into 2 compact .klv2-hud-row rows');
assert.ok(hudRows[0].classList.contains('is-top') && hudRows[0].contains(chrome.els.candleHudLine1) && hudRows[0].contains(chrome.els.candleHudLine2));
assert.ok(hudRows[1].classList.contains('is-meta') && hudRows[1].contains(chrome.els.candleHudScore) && hudRows[1].contains(chrome.els.candleBoards));

await renderHudScoreChip(chrome.els.candleHudScore, '600519.SH', {{
  getScore: async () => ({{
    hit: ['600519', 2, [], ['板块核心'], '', 78.5, 'A', 85.0, 3, 'core'],
    card: {{ sector_name: '酿酒行业', sector_code: '880471', sector_mainline_grade: 'A' }},
  }}),
}});
assert.equal(chrome.els.candleHudScore.hidden, false);
assert.ok(chrome.els.candleHudScore.textContent.includes('78.5') && chrome.els.candleHudScore.textContent.includes('2波鱼身'));
assert.equal(chrome.els.candleHudScore.textContent.includes('酿酒行业'), false, 'HUD score chip drops duplicate sectorName#rank next to candleBoards');

renderBoardStrip(chrome.els.candleBoards, {{
  industry_detail: [{{ name: '酿酒行业', code: '880471' }}],
  concept_detail: [{{ name: 'C1', code: '1' }}, {{ name: 'C2', code: '2' }}, {{ name: 'C3', code: '3' }}, {{ name: 'C4', code: '4' }}],
}}, null, 'standard');
assert.ok(chrome.els.candleBoards.innerHTML.includes('C1') && chrome.els.candleBoards.innerHTML.includes('C2'));
assert.equal(chrome.els.candleBoards.innerHTML.includes('>C3<'), false, 'standard density caps unexpanded concepts at 2');
assert.ok(chrome.els.candleBoards.innerHTML.includes('+2'), 'shows +2 overflow chip for remaining concepts');
chrome.destroy();

alertsBar.destroy();
ovCtl.destroy();
ovDrag.destroy();
helperDrag.destroy();
console.log('V9_LINE_DRAG_LOCK_OK');
""".strip()

    proc = subprocess.run(
        [node, "--input-type=module", "-"],
        input=script,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"
    assert "V9_LINE_DRAG_LOCK_OK" in (proc.stdout or "")
