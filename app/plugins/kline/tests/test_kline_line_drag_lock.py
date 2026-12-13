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
const {{ buildContextMenuTree }} = await import('./app/plugins/kline/frontend/v2/ctx_menu.js?v=0.9.72');
const {{ createOverlayController }} = await import('./app/plugins/kline/frontend/v2/overlays.js?v=0.9.72');
const {{ createAlertsBar }} = await import('./app/plugins/kline/frontend/v2/alerts_bar.js?v=0.9.72');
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
const hitCostPill = hitTestPlacedLines(placed, costPlaced.pillBox.y + costPlaced.pillBox.h * 0.5, 7, costPlaced.pillBox.x + 5);
const hitAlertPill = hitTestPlacedLines(placed, alertPlaced.pillBox.y + alertPlaced.pillBox.h * 0.5, 7, alertPlaced.pillBox.x + 5);
assert.equal(hitCostPill.id, 'cost:paper', 'clicking stacked cost pillBox hits cost:paper accurately');
assert.equal(hitAlertPill.id, 'alert:a1', 'clicking stacked alert pillBox hits alert:a1 accurately');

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

// 4c. K线蜡烛图 (chart_candle.js) 通用辅助线悬停 ns-resize、直拖入口、hitTestHelper 及锁定后 100% 穿透防误触！
let lcCrosshairCb = null;
const lcAttachedPrims = [];
window.LightweightCharts = {{
  LineStyle: {{ SparseDotted: 4, Dashed: 2 }},
  CrosshairMode: {{ Normal: 0 }},
  CandlestickSeries: 'Candlestick',
  LineSeries: 'Line',
  HistogramSeries: 'Histogram',
  createSeriesMarkers: () => ({{ setMarkers() {{}} }}),
  createChart: () => ({{
    applyOptions() {{}},
    resize() {{}},
    remove() {{}},
    panes: () => [{{ getHeight: () => 360, setStretchFactor() {{}}, getSeries: () => [] }}],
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
    addSeries: () => ({{
      applyOptions() {{}},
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
    }}),
  }}),
}};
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
// 5. 成本线锁定隐藏 .klv2-cost-handle & 联动预览虚线锁定隐藏 .klv2-drag-strip + 右键 alert_drag
// ============================================================================
let costLockedFlag = false;
const ovDrag = createOverlayDragController({{
  doc: document, candlePane, intradayPane: null,
  candleChart: linCandleChart, intradayChart: null,
  getState: () => store.get(),
  getLastPrice: () => 18.00,
  isCostLocked: () => costLockedFlag,
  onPreviewLine: (p, s, l) => previews.push([p, s, l]),
  onClearPreview: () => {{}},
}});
ovDrag.syncCostHandles({{ price: 18.10, qty: 1000, availableQty: 1000, label: '成本' }}, true);
assert.equal(ovDrag.hasCostHandle(), true);
assert.equal(candlePane.querySelector('.klv2-cost-handle').hidden, false);

// Lock cost line -> syncCostHandles(..., !costLocked) hides floating .klv2-cost-handle & blocks beginCostDragFromLine
costLockedFlag = true;
applyAuxLock(store, toggleAuxBucketLock(store.get(), 'cost', [], true));
ovDrag.syncCostHandles({{ price: 18.10, qty: 1000, availableQty: 1000, label: '成本' }}, !costLockedFlag);
assert.equal(ovDrag.hasCostHandle(), false, 'locked cost line hides floating DOM handle so canvas draws 🔒 成本 pill');
assert.equal(candlePane.querySelector('.klv2-cost-handle').hidden, true);
assert.equal(ovDrag.beginCostDragFromLine('candle', {{ clientY: 190 }}), false, 'locked cost line blocks drag');

// Linked order drawer preview strip: visible when order unlocked, hidden when order locked!
ovDrag.syncLinkedPreview({{ price: 17.90, side: 'buy', label: '买入 17.90' }});
assert.equal(candlePane.querySelector('.klv2-drag-strip').hidden, false);
applyAuxLock(store, toggleAuxBucketLock(store.get(), 'order', [], true));
assert.equal(isLinkedPreviewLocked(store.get(), 'buy'), true);
ovDrag.reposition();
assert.equal(candlePane.querySelector('.klv2-drag-strip').hidden, true, 'locked order hides .klv2-drag-strip handle');
applyAuxLock(store, setAllAuxLock(store.get(), false));
ovDrag.reposition();
assert.equal(candlePane.querySelector('.klv2-drag-strip').hidden, false, 'unlocking order restores .klv2-drag-strip handle');
ovDrag.clearLinkedPreview(false);

// ============================================================================
// 6. 三处锁定/解锁 UI 入口联调（右键单线置顶组 + 右键交易与辅助线子菜单 + 顶栏 alerts_bar 浮层）
// ============================================================================
let dragAdjustArgs = null;
const ovStage = document.createElement('div');
document.body.appendChild(ovStage);
const ovCtl = createOverlayController(store, null, {{
  getLastPrice: () => 18.00,
  getHelperLines: () => sampleLines,
  onDragAdjust: (o) => {{ dragAdjustArgs = o; }},
}});
ovCtl.mount(ovStage);

// Entry 1: Right-click directly on alert line -> top group '当前辅助线 · 突破 18.50'
const hitAlertForMenu = {{ id: 'alert:a1', kind: 'alert', price: 18.50, cleanLabel: '突破 18.50', raw: {{ id: 'alert:a1', kind: 'alert', dp_id: 'a1', label: '突破 18.50' }} }};
ovCtl.openContextMenu({{ clientX: 220, clientY: 180 }}, {{ price: 18.50, pane: 'candle', period: 'd', hitLine: hitAlertForMenu }});
const ctxRoot = document.getElementById('klv2-ctxmenu');
assert.ok(ctxRoot && !ctxRoot.hidden);
const firstGrp = ctxRoot.querySelector('.klv2-ctx-grp');
assert.equal(firstGrp.textContent, '当前辅助线 · 突破 18.50');
const lockLineItem = ctxRoot.querySelector('[data-act="aux_lock_line"]');
assert.ok(lockLineItem.textContent.includes('🔒 锁定此线'));
assert.ok(ctxRoot.querySelector('[data-act="alert_del"]').textContent.includes('删除此预警'));
lockLineItem.click();
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), true, 'clicking 锁定此线 locks alert:a1');

// Re-open on locked alert:a1 -> shows '🔓 解锁此线（允许拖动）'
ovCtl.openContextMenu({{ clientX: 220, clientY: 180 }}, {{ price: 18.50, pane: 'candle', period: 'd', hitLine: hitAlertForMenu }});
const unlockLineItem = ctxRoot.querySelector('[data-act="aux_lock_line"]');
assert.ok(unlockLineItem.textContent.includes('🔓 解锁此线'));
unlockLineItem.click();
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), false, 'clicking 解锁此线 unlocks alert:a1');

// Entry 2 & alert_drag: Check buildContextMenuTree '交易与辅助线' lock items + '↕ 拖动微调设预警…'
const tree = buildContextMenuTree({{ state: store.get(), price: 18.35, period: 'd', lastPrice: 18.00, alerts: liveAlerts }});
const alertSub = tree.items.find((x) => x.id === 'alert');
assert.ok(alertSub.children.some((c) => c.act === 'alert_drag'), '设价格预警 submenu includes alert_drag');
const auxSub = tree.items.find((x) => x.id === 'aux');
assert.equal(auxSub.children[0].act, 'aux_lock_all');
assert.equal(auxSub.children[1].id, 'aux_lock_cat');
assert.equal(auxSub.children[1].children.length, 4);

// Trigger alert_drag via context menu DOM -> routes to overlayDrag.startDragAdjust
ovCtl.openContextMenu({{ clientX: 220, clientY: 180 }}, {{ price: 18.35, pane: 'candle', period: 'd' }});
ctxRoot.querySelector('[data-sub="alert"]').click();
const alertFlyout = document.querySelector('.klv2-ctx-flyout');
alertFlyout.querySelector('[data-act="alert_drag"]').click();
assert.deepEqual(dragAdjustArgs, {{ mode: 'alert', price: 18.35, pane: 'candle' }});

// Entry 3: Top-bar alerts_bar.js popover header '🔒 锁定' checkbox & per-row '🔒/🔓' button
const headEl = document.createElement('div');
const watchBtn = document.createElement('button');
headEl.appendChild(watchBtn);
document.body.appendChild(headEl);
const alertsBar = createAlertsBar(store, {{ root: headEl, els: {{ head: headEl, watchBtn }} }}, null, {{ doc: document }});
alertsBar.setAlerts([
  {{ dp_id: 'a1', kind: 'price', op: '>', price: 18.50, enabled: true }},
  {{ dp_id: 'a2', kind: 'price', op: '<', price: 17.20, enabled: true }},
]);
headEl.querySelector('.klv2-alert-pill').click();
const alertPop = document.querySelector('.klv2-alert-pop');
assert.ok(alertPop && !alertPop.hidden);
const catCb = alertPop.querySelector('[data-ap-lock-cat]');
assert.ok(catCb && !catCb.checked);
// Lock single alert a1 via row button
const rowLockBtn = alertPop.querySelector('[data-ap-lock="a1"]');
assert.equal(rowLockBtn.textContent, '🔓');
rowLockBtn.click();
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), true);
assert.equal(isHelperLineLocked(store.get(), sampleLines[1]), false);
assert.equal(alertPop.querySelector('[data-ap-lock="a1"]').textContent, '🔒');
// Toggle header category lock ON -> locks all alerts; toggle OFF -> unlocks all alerts
const catCb2 = alertPop.querySelector('[data-ap-lock-cat]');
catCb2.click();
assert.equal(isHelperLineLocked(store.get(), sampleLines[1]), true);
const catCb3 = alertPop.querySelector('[data-ap-lock-cat]');
catCb3.click();
assert.equal(isHelperLineLocked(store.get(), sampleLines[0]), false);
assert.equal(isHelperLineLocked(store.get(), sampleLines[1]), false);

alertsBar.destroy();
ovCtl.destroy();
ovDrag.destroy();
helperDrag.destroy();
console.log('V9_LINE_DRAG_LOCK_OK');
""".strip()

    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"
    assert "V9_LINE_DRAG_LOCK_OK" in (proc.stdout or "")
