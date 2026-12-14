"""K线 v2 买入预览线同步、临时账本切换、三段仓位条与内联委托成交测试。"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

V2_DIR = Path(__file__).resolve().parents[1] / "frontend" / "v2"
DASH_HERO = Path(__file__).resolve().parents[2] / "dashboard" / "frontend" / "hero.js"


def _run_node(script: str) -> dict:
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=25,
        check=False,
    )
    assert proc.returncode == 0, f"Node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_v2_line_budget_and_versioned_imports():
    for js in sorted(V2_DIR.glob("*.js")):
        lines = js.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 600, f"{js.name} exceeds 600-line budget: {len(lines)}"
    for name in ("order_ledger_bar.js", "drawer_order.js", "overlay_lines.js", "overlay_drag.js"):
        src = (V2_DIR / name).read_text(encoding="utf-8")
        for m in re.finditer(r"""from\s+['"](\./[^'"]+)['"]""", src):
            assert "?v=0.9.72" in m.group(1), f"{name} missing ?v=0.9.72 on {m.group(1)}"
    for name in ("order_ledger_bar.js", "drawer_order.js", "styles_craft.js"):
        src = (V2_DIR / name).read_text(encoding="utf-8")
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", src), f"{name} has raw hex color"
        assert not re.search(r"\brgba?\s*\(", src, re.IGNORECASE), f"{name} has raw rgb/rgba"


def test_preview_line_clamps_to_viewport_edges_while_cost_line_clips():
    ov_url = (V2_DIR / "overlay_lines.js").as_uri()
    res = _run_node(f"""
import {{ paintHelperLines }} from {json.dumps(ov_url)};
const texts = [];
const ctx = {{
  save() {{}}, restore() {{}}, setLineDash() {{}}, beginPath() {{}}, moveTo() {{}}, lineTo() {{}},
  stroke() {{}}, fill() {{}}, quadraticCurveTo() {{}}, closePath() {{}},
  measureText: (t) => ({{ width: t.length * 6 }}),
  fillText: (t) => texts.push(t),
}};
const pal = {{ accent: '#38bdf8', up: '#f43f5e', down: '#22c55e', warn: '#f59e0b', card: '#111827', fg: '#e5e7eb' }};
const pTop = paintHelperLines(ctx, {{
  palette: pal, xLeft: 0, xRight: 600, yMin: 4, yMax: 300, lastPrice: 10.03,
  lines: [{{ id: 'cost:1', kind: 'cost', price: 10.03 }}],
  preview: {{ price: 10.03, side: 'buy', label: '买入 10.03' }},
  priceToY: () => -50,
}});
const pBot = paintHelperLines(ctx, {{
  palette: pal, xLeft: 0, xRight: 600, yMin: 4, yMax: 300, lastPrice: 10.03,
  lines: [{{ id: 'cost:2', kind: 'cost', price: 5.00 }}],
  preview: {{ price: 5.00, side: 'buy', label: '买入 5.00' }},
  priceToY: () => 420,
}});
console.log(JSON.stringify({{
  topCount: pTop.length, topKind: pTop[0]?.spec?.kind, topY: pTop[0]?.y, topClamped: pTop[0]?.clamped,
  botCount: pBot.length, botKind: pBot[0]?.spec?.kind, botY: pBot[0]?.y, botClamped: pBot[0]?.clamped,
  texts,
}}));
""")
    assert res["topCount"] == 1 and res["topKind"] == "preview"
    assert res["topY"] == 12 and res["topClamped"] == "top"
    assert res["botCount"] == 1 and res["botKind"] == "preview"
    assert res["botY"] == 292 and res["botClamped"] == "bottom"
    assert any(t.startswith("▲ 买入 10.03") for t in res["texts"])
    assert any(t.startswith("▼ 买入 5.00") for t in res["texts"])


def test_position_bar_parity_with_dashboard_and_temp_ledger_routing():
    bar_url = (V2_DIR / "order_ledger_bar.js").as_uri()
    hero_url = DASH_HERO.as_uri()
    res = _run_node(f"""
import {{
  computePositionAllocation, renderPositionBarHtml, resolveLedgerState,
  renderStockRecentHtml, renderAllRecordsHtml,
}} from {json.dumps(bar_url)};
import {{ computePositionMetrics }} from {json.dumps(hero_url)};

const ledger = {{
  ok: true,
  account: {{ total_asset: 500000, market_value: 225000, frozen_cash: 15000, available_cash: 260000 }},
  positions: [
    {{ code: '000721.SZ', name: '西安饮食', qty: 5000, price: 10.0, market_value: 50000 }},
    {{ code: '600519.SH', name: '贵州茅台', qty: 100, price: 1750, market_value: 175000 }},
  ],
  trades: [
    {{ time: '10:05:00', code: '000721.SZ', name: '西安饮食', side: 'BUY', price: 10.0, qty: 5000 }},
    {{ time: '10:15:00', code: '600519.SH', name: '贵州茅台', side: 'BUY', price: 1750, qty: 100 }},
  ],
}};
const orders = [
  {{ paper_order_id: 'O1', ts_code: '000721.SZ', name: '西安饮食', side: 'BUY', limit_price: 10.0, qty: 1500, filled_qty: 0, status: 'REPORTED' }},
  {{ paper_order_id: 'O2', ts_code: '000721.SZ', name: '西安饮食', side: 'SELL', limit_price: 11.0, qty: 1000, filled_qty: 0, status: 'REPORTED' }},
  {{ paper_order_id: 'O3', ts_code: '600519.SH', name: '贵州茅台', side: 'BUY', limit_price: 1700, qty: 100, filled_qty: 0, status: 'REPORTED' }},
];
const allAlloc = computePositionAllocation(ledger, '', orders);
const dashM = computePositionMetrics(ledger, {{}}, {{}});
const stockAlloc = computePositionAllocation(ledger, '000721.SZ', orders);
const stockBar = renderPositionBarHtml(stockAlloc, {{ scope: 'stock' }});
const recentHtml = renderStockRecentHtml('000721.SZ', ledger, orders);
const allRecHtml = renderAllRecordsHtml({{ ledger, orders, conds: [], alerts: [] }});

const unis = [
  {{ uid: 'live_default', name: '主模拟盘' }},
  {{ uid: 'live_exp1', name: '短线擒龙' }},
];
const lDef = resolveLedgerState(unis, '', '', false);
const lTmp = resolveLedgerState(unis, '', 'live_exp1', false);
const lBackPaper = resolveLedgerState(unis, 'live_exp1', 'paper', false);
const lReplay = resolveLedgerState(unis, '', 'live_exp1', true);

console.log(JSON.stringify({{
  allAlloc, dashM, stockAlloc, stockBar, recentHtml, allRecHtml,
  lDef, lTmp, lBackPaper, lReplay,
}}));
""")
    assert abs(res["allAlloc"]["heldPct"] - res["dashM"]["actualPosPct"]) < 1e-9
    assert abs(res["allAlloc"]["pendingPct"] - res["dashM"]["frozenPosPct"]) < 1e-9
    assert abs(res["allAlloc"]["availPct"] - res["dashM"]["availPosPct"]) < 1e-9
    assert abs(res["stockAlloc"]["heldPct"] - 10.0) < 1e-9
    assert abs(res["stockAlloc"]["pendingPct"] - 3.0) < 1e-9
    assert abs(res["stockAlloc"]["availPct"] - 52.0) < 1e-9
    assert "本票 <b>10.0%</b>" in res["stockBar"]
    assert "委托 <b>3.0%</b>" in res["stockBar"]
    assert "可用 <b>52.0%</b>" in res["stockBar"]
    assert "O1" in res["recentHtml"] and "600519" not in res["recentHtml"]
    assert 'data-scope="all"' in res["allRecHtml"]
    assert 'data-act="jumpstock"' in res["allRecHtml"]
    assert "贵州茅台" in res["allRecHtml"] and "西安饮食" in res["allRecHtml"]
    assert res["lDef"]["isTemp"] is False and res["lDef"]["headers"] == {}
    assert res["lTmp"]["isTemp"] is True and res["lTmp"]["headers"] == {"X-Sim-Universe": "live_exp1"}
    assert res["lBackPaper"]["isTemp"] is True and res["lBackPaper"]["headers"] == {"X-Sim-Universe": "paper"}
    assert res["lReplay"]["isTemp"] is False and res["lReplay"]["headers"] == {}


def test_drawer_order_sync_preview_and_temp_ledger_lifecycle():
    drawer_url = (V2_DIR / "drawer_order.js").as_uri()
    res = _run_node(f"""
import {{ createRequire }} from 'node:module';
const req = createRequire(import.meta.url);
const {{ JSDOM }} = req('jsdom');
const dom = new JSDOM('<!doctype html><html><body><div id="box"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
globalThis.CustomEvent = dom.window.CustomEvent;

const fetchCalls = [];
globalThis.fetch = async (url, opt) => {{
  const hdrs = (opt && opt.headers) || {{}};
  fetchCalls.push({{ url: String(url), method: (opt && opt.method) || 'GET', uni: hdrs['X-Sim-Universe'] || '' }});
  if (String(url).includes('/api/p/sim/universes')) {{
    return new Response(JSON.stringify({{ universes: [{{ uid: 'live_default', name: '主模拟盘' }}, {{ uid: 'live_exp1', name: '短线擒龙' }}] }}), {{ status: 200 }});
  }}
  if (String(url).includes('/api/ledger')) {{
    return new Response(JSON.stringify({{
      ok: true,
      account: {{ total_asset: 500000, market_value: 50000, frozen_cash: 10000, available_cash: 440000 }},
      positions: [{{ code: '000721.SZ', name: '西安饮食', qty: 5000, market_value: 50000 }}],
      trades: [],
    }}), {{ status: 200 }});
  }}
  if (String(url).includes('/api/order/list')) {{
    return new Response(JSON.stringify({{
      account: {{ total_asset: 500000, available_cash: 440000, frozen_cash: 10000, positions: {{}} }},
      orders: [], conditions: [], metrics: {{}},
    }}), {{ status: 200 }});
  }}
  if (String(url).includes('/api/order/place')) {{
    return new Response(JSON.stringify({{ ok: true, order: {{ status: 'REPORTED', filled_qty: 0 }} }}), {{ status: 200 }});
  }}
  return new Response(JSON.stringify({{ plans: [] }}), {{ status: 200 }});
}};

let globalUni = '';
dom.window.__v2SimShell = {{
  isReplay: () => false,
  getActiveUniverse: () => globalUni,
  listUniverses: async () => [{{ uid: 'live_default', name: '主模拟盘' }}, {{ uid: 'live_exp1', name: '短线擒龙' }}],
  createUniverse: async ({{ name, initial_cash }}) => ({{ uid: 'live_new', name, initial_cash }}),
}};

const {{ mountOrderDrawer }} = await import({json.dumps(drawer_url)});
const state = {{ open: true, code: '000721.SZ', name: '西安饮食', viewMode: 'single', rightDrawerOpen: true, rightDrawerTab: 'order' }};
const listeners = new Set();
const store = {{
  get: () => state,
  on: (_keys, fn) => {{ listeners.add(fn); return () => listeners.delete(fn); }},
  emit: () => listeners.forEach((fn) => fn()),
}};
const previews = [];
const box = document.getElementById('box');
const ctl = mountOrderDrawer(box, store, {{ getQuote5: () => new Promise(() => {{}}) }}, {{
  getLastPrice: () => 10.03,
  onPreviewPrice: (p, side, lbl) => previews.push({{ p, side, lbl }}),
}});

const initialPreview = previews.slice();
await new Promise((r) => setTimeout(r, 30));

// Switch temporary ledger to live_exp1
const sel = box.querySelector('[data-el="ledger"]');
sel.value = 'live_exp1';
sel.dispatchEvent(new dom.window.Event('change', {{ bubbles: true }}));
await new Promise((r) => setTimeout(r, 30));

const headersWhileTemp = ctl.getOrderHeaders();
box.querySelector('[data-act="submit"]').click();
await new Promise((r) => setTimeout(r, 30));

// Inline + 新建账本… creates temp ledger with set_active: false and switches to it
const sel2 = box.querySelector('[data-el="ledger"]');
sel2.value = '__new__';
sel2.dispatchEvent(new dom.window.Event('change', {{ bubbles: true }}));
const nmIn = box.querySelector('[data-el="new_ldg_name"]');
nmIn.value = '实验账本';
box.querySelector('[data-act="ldg_create"]').click();
await new Promise((r) => setTimeout(r, 30));
const headersAfterCreate = ctl.getOrderHeaders();

// Close K-line -> temporary ledger auto-resets
state.open = false;
store.emit();
const headersAfterClose = ctl.getOrderHeaders();
ctl.unmount();

console.log(JSON.stringify({{
  initialPreview,
  headersWhileTemp,
  headersAfterCreate,
  headersAfterClose,
  globalUniAfter: globalUni,
  placeCalls: fetchCalls.filter((c) => c.url.includes('/api/order/place')),
  tempLedgerCalls: fetchCalls.filter((c) => c.url.includes('/api/ledger') && c.uni === 'live_exp1'),
}}));
""")
    assert any(p["p"] == 10.03 and p["side"] == "buy" for p in res["initialPreview"])
    assert res["headersWhileTemp"] == {"X-Sim-Universe": "live_exp1"}
    assert res["headersAfterCreate"] == {"X-Sim-Universe": "live_new"}
    assert res["headersAfterClose"] == {}
    assert res["globalUniAfter"] == ""
    assert len(res["placeCalls"]) == 1 and res["placeCalls"][0]["uni"] == "live_exp1"
    assert len(res["tempLedgerCalls"]) >= 1


def test_linked_preview_bidirectional_drag_under_aux_lock_and_subpanes():
    """下单预览虚线不受已挂单防误触锁影响、贴齐主图 Pane 0 高度，并与下单框价格双向实时联动。"""
    drag_url = (V2_DIR / "overlay_drag.js").as_uri()
    order_url = (V2_DIR / "drawer_order.js").as_uri()
    jsdom_dir = Path(__file__).resolve().parents[6] / "node_modules" / "jsdom"
    assert jsdom_dir.is_dir(), f"jsdom missing at {jsdom_dir}"
    res = _run_node(f"""
import {{ createRequire }} from 'node:module';
const req = createRequire(import.meta.url);
const {{ JSDOM }} = req({json.dumps(str(jsdom_dir))});
const dom = new JSDOM('<!doctype html><html><body><div id="pane"></div><div id="box"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
globalThis.fetch = async () => ({{ ok: true, json: async () => ({{ ok: true, orders: [], conditions: [], plans: [], account: {{ available_cash: 500000, total_asset: 500000, positions: {{}} }} }}) }});

const {{ createOverlayDragController }} = await import({json.dumps(drag_url)});
const {{ mountOrderDrawer }} = await import({json.dumps(order_url)});

const pane = document.getElementById('pane');
Object.defineProperty(pane, 'clientHeight', {{ value: 700 }});
pane.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 600, height: 700, right: 600, bottom: 700 }});
// 主图 Pane 0 高 320px（20.00 -> y=0, 10.00 -> y=320），下方 320..700 为成交量/MACD/KDJ 副图
const candleChart = {{
  getMainPaneHeight: () => 320,
  getRightAxisWidth: () => 68,
  yOfPrice: (p) => ((20 - p) / 10) * 320,
  priceAtY: (y) => 20 - (y / 320) * 10,
}};

const state = {{
  open: true, code: '000721.SZ', name: '西安饮食', viewMode: 'single',
  rightDrawerOpen: true, rightDrawerTab: 'order',
  settings: {{ tools: {{ auxLock: {{ all: true, order: true, cost: true, tpsl: true, alert: true }} }} }},
}};
const store = {{ get: () => state, on: () => () => {{}} }};
const previews = [];
let orderCtl = null;
const ovDrag = createOverlayDragController({{
  doc: document, candlePane: pane, intradayPane: null,
  candleChart, intradayChart: null,
  getState: () => state, getLastPrice: () => 15.0,
  onPreviewLine: (p, s, l) => previews.push({{ p, s, l }}),
  onClearPreview: () => previews.push({{ p: null }}),
  onLinkedPriceChange: (px) => orderCtl?.setExternalPrice?.(px),
}});
orderCtl = mountOrderDrawer(document.getElementById('box'), store, {{ getQuote5: async () => ({{ last: 15.0, limit_up: 16.5, limit_down: 13.5 }}) }}, {{
  getLastPrice: () => 15.0,
  onPreviewPrice: (p, side, lbl) => {{
    previews.push({{ p, side, lbl }});
    ovDrag.syncLinkedPreview(p > 0 ? {{ price: p, side, label: lbl }} : null);
  }},
  onClearPreview: () => ovDrag.clearLinkedPreview(false),
}});
await new Promise((r) => setTimeout(r, 30));

const strip = pane.querySelector('.klv2-drag-strip');
const stripHiddenInitial = strip ? strip.hidden : true;
const stripTopInitial = strip ? strip.style.top : '';
const stripRightInitial = strip ? strip.style.right : '';

// 1. 拖拽虚线手柄从 y=160 (15.00) 拖到 y=96 (17.00) -> 输入框同步变为 17.00
const mkEv = (type, y) => {{ const e = new dom.window.Event(type, {{ bubbles: true, cancelable: true }}); e.button = 0; e.clientY = y; return e; }};
strip.onpointerdown(mkEv('pointerdown', 160));
document.dispatchEvent(mkEv('pointermove', 96));
document.dispatchEvent(mkEv('pointerup', 96));
const priceInputAfterDrag = document.querySelector('[data-el="price"]').value;
const stripTopAfterDrag = strip.style.top;

// 2. 修改输入框价格为 8.00（低于主图底边 10.00）-> 虚线手柄必须贴在主图 Pane 0 底边 312px，不得掉入副图
const pi = document.querySelector('[data-el="price"]');
pi.value = '8.00';
pi.dispatchEvent(new dom.window.Event('input', {{ bubbles: true }}));
const stripTopClamped = strip.style.top;
const lastPreview = previews[previews.length - 1];

orderCtl.unmount();
ovDrag.destroy();
console.log(JSON.stringify({{
  stripHiddenInitial, stripTopInitial, stripRightInitial,
  priceInputAfterDrag, stripTopAfterDrag, stripTopClamped, lastPreview,
}}));
""")
    assert res["stripHiddenInitial"] is False
    assert res["stripTopInitial"] == "160px"
    assert res["stripRightInitial"] == "68px"
    assert res["priceInputAfterDrag"] == "17.00"
    assert res["stripTopAfterDrag"] == "96px"
    assert res["stripTopClamped"] == "312px"
    assert res["lastPreview"]["p"] == 8.0
