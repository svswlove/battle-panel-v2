# -*- coding: utf-8 -*-
"""K线 v2 画线工具回归测试：百分比线预览与默认（0%→100% / 百分比 / 虚线）、箭头线段 vs 射线、副图指标临时画线。"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
ROOT = PLUGIN.parents[2]
VENDOR_LWD = PLUGIN / "frontend" / "vendor" / "lightweight-charts-drawing.umd.js"


def _node_bin() -> str | None:
    exe = shutil.which("node")
    if exe:
        return exe
    for cand in (r"C:\Program Files\nodejs\node.exe", "/usr/local/bin/node", "/usr/bin/node"):
        if Path(cand).exists():
            return cand
    return None


def test_kline_drawings_pct_arrow_and_subpane_runtime() -> None:
    node = _node_bin()
    if not node:
        pytest.skip("node unavailable")
    repo = ROOT.parent.parent
    jsdom_api = repo / "node_modules" / "jsdom" / "lib" / "api.js"
    if not jsdom_api.is_file():
        pytest.skip("jsdom unavailable")

    jsdom_url = jsdom_api.as_uri()
    vendor_path = VENDOR_LWD.resolve().as_posix()
    script = f"""
import assert from 'node:assert/strict';
import {{ readFileSync }} from 'node:fs';
import vm from 'node:vm';

const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><body><div id="pane"><div id="chart"></div></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.Element = dom.window.Element;
globalThis.MouseEvent = dom.window.MouseEvent;
globalThis.Event = dom.window.Event;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
globalThis.localStorage = dom.window.localStorage;
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.cancelAnimationFrame = (id) => clearTimeout(id);
dom.window.HTMLCanvasElement.prototype.getContext = () => ({{ font: '', measureText: (s) => ({{ width: String(s || '').length * 7 }}) }});

// 注入真实 vendor 画线引擎（LightweightChartsDrawing UMD）
const vendorCode = readFileSync({json.dumps(vendor_path)}, 'utf8');
const modObj = {{ exports: {{}} }};
const fn = new Function('window', 'self', 'globalThis', 'document', 'module', 'exports', vendorCode);
fn(dom.window, dom.window, dom.window, dom.window.document, modObj, modObj.exports);
const LWD = dom.window.LightweightChartsDrawing || modObj.exports;
dom.window.LightweightChartsDrawing = LWD;
assert.ok(LWD && LWD.DrawingManager && LWD.sceneOf, '真实 vendor 画线引擎加载失败');

const {{ DRAW_TOOLS, createDrawingController }} = await import('./app/plugins/kline/frontend/v2/drawings.js?v=0.9.72');
const {{ DRAW_TOOL_SVGS, pctLineStyle, arrowLineStyle }} = await import('./app/plugins/kline/frontend/v2/drawings_ui.js?v=0.9.72');
const {{ enhanceDrawingScenes }} = await import('./app/plugins/kline/frontend/v2/drawings_craft.js?v=0.9.72');

// 1. 工具栏与图标校验：含独立 arrow 工具，ray 图标不再带箭头折线
const toolIds = DRAW_TOOLS.map((t) => t.id);
assert.ok(toolIds.includes('arrow'), 'DRAW_TOOLS 应包含独立箭头线段 arrow');
assert.ok(DRAW_TOOL_SVGS.arrow.includes('<polygon'), '箭头工具图标应为实心三角形箭头');
assert.ok(!DRAW_TOOL_SVGS.ray.includes('<polyline') && !DRAW_TOOL_SVGS.ray.includes('<polygon'), '向右射线图标不得再带箭头形状，避免与箭头线段混淆');
assert.ok(DRAW_TOOL_SVGS.ray.includes('stroke-dasharray'), '向右射线图标应使用虚线尾巴表达无限延伸');

// 2. 百分比线默认配置：百分比刻度、虚线、起点 0% → 终点 100% (reverse: true)
const pal = {{ accent: '#3b82f6', warn: '#f59e0b', dim: '#94a3b8', cyan: '#06b6d4', up: '#ef4444', down: '#22c55e', fg: '#e2e8f0', card: '#0f172a', bg: '#020617', line: '#334155', isDark: true }};
const ps = pctLineStyle({{}}, pal);
assert.equal(ps.pctPreset, 'pct');
assert.equal(ps.style.lineStyle, 'dashed');
assert.equal(ps.style.reverse, true);
assert.deepEqual(ps.style.levels.map((l) => l.coeff), [0, 0.25, 0.333, 0.5, 0.667, 1]);

// 3. 构造双 Pane 模拟 Chart（Pane 0 = 主图 K 线 0..300px，Pane 1 = 副图 MACD 300..440px）
const paneEl = document.getElementById('pane');
const chartEl = document.getElementById('chart');
paneEl.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 600, height: 440, right: 600, bottom: 440 }});
chartEl.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 600, height: 440, right: 600, bottom: 440 }});

const pane0El = document.createElement('div');
pane0El.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 600, height: 300, right: 600, bottom: 300 }});
const pane1El = document.createElement('div');
pane1El.getBoundingClientRect = () => ({{ left: 0, top: 300, width: 600, height: 140, right: 600, bottom: 440 }});

const makeSeries = (paneObj, pMin, pMax, hPx) => {{
  const prims = [];
  return {{
    _prims: prims,
    getPane: () => paneObj,
    attachPrimitive: (p) => prims.push(p),
    detachPrimitive: (p) => {{ const i = prims.indexOf(p); if (i >= 0) prims.splice(i, 1); }},
    priceToCoordinate: (p) => ((pMax - p) / (pMax - pMin)) * hPx,
    coordinateToPrice: (y) => pMax - (y / hPx) * (pMax - pMin),
    priceFormatter: () => ({{ format: (v) => Number(v).toFixed(2) }}),
    options: () => ({{ priceFormat: {{ minMove: 0.01, precision: 2 }} }}),
    priceScale: () => ({{ options: () => ({{ mode: 0 }}) }}),
  }};
}};

const pane0 = {{ paneIndex: () => 0, getHTMLElement: () => pane0El, getHeight: () => 300, getSeries: () => [mainSeries] }};
const pane1 = {{ paneIndex: () => 1, getHTMLElement: () => pane1El, getHeight: () => 140, getSeries: () => [subSeries] }};
const mainSeries = makeSeries(pane0, 10, 20, 300);
const subSeries = makeSeries(pane1, -2, 2, 140);

const bars = Array.from({{ length: 40 }}, (_, i) => ({{
  time: 1700000000 + i * 86400, t8: '202611' + String(i + 1).padStart(2, '0'),
  open: 12, high: 18, low: 11, close: 15, volume: 1000,
}}));

const timeScale = {{
  width: () => 540,
  logicalToCoordinate: (idx) => 40 + idx * 12,
  coordinateToLogical: (x) => (x - 40) / 12,
  timeToCoordinate: (t) => {{ const i = bars.findIndex((b) => b.time === t); return i >= 0 ? 40 + i * 12 : null; }},
  coordinateToTime: (x) => {{ const i = Math.max(0, Math.min(bars.length - 1, Math.round((x - 40) / 12))); return bars[i].time; }},
  options: () => ({{}}),
  subscribeVisibleLogicalRangeChange: () => {{}},
  unsubscribeVisibleLogicalRangeChange: () => {{}},
}};

const chart = {{
  chartElement: () => chartEl,
  timeScale: () => timeScale,
  panes: () => [pane0, pane1],
  paneSize: (pi) => ({{ width: 540, height: pi === 1 ? 140 : 300 }}),
  priceScale: (side) => ({{ width: () => (side === 'left' ? 0 : 60), options: () => ({{ mode: 0 }}) }}),
  options: () => ({{ layout: {{ fontFamily: 'sans-serif', background: {{ type: 'solid', color: '#020617' }} }} }}),
  applyOptions: () => {{}},
}};

const listeners = new Map();
const store = {{
  get: () => ({{ code: '600519.SH', period: 'd', isTi: false }}),
  on: (ev, fn) => {{ (listeners.get(ev) || listeners.set(ev, []).get(ev)).push(fn); return () => {{}}; }},
  syncAnnotations: () => {{}},
}};

const toasts = [];
const lcHandle = {{ chart, candleSeries: mainSeries, containerEl: paneEl, bars }};
const ctrl = createDrawingController(store, null, () => lcHandle, {{ onToast: (m) => toasts.push(m) }});
// 模拟老用户的旧 localStorage 缓存被一次性迁移为默认 pct + dashed + reverse:true
localStorage.setItem('kline.dd.prefs.v1', JSON.stringify({{ 'pct-line': {{ pctPreset: 'fib', lineStyle: 'solid', reverse: false }} }}));
const ctrl2 = createDrawingController(store, null, () => lcHandle, {{ onToast: (m) => toasts.push(m) }});
assert.equal(ctrl2.attach(lcHandle, paneEl), true);
const mainDm = window.__KLINE_DRAW;
assert.ok(mainDm, '主图 DrawingManager 应挂载成功');

const dispatchPtr = (type, opts) => {{
  const ev = new Event(type, {{ bubbles: true, cancelable: true }});
  Object.assign(ev, {{ button: 0, buttons: type === 'pointerup' ? 0 : 1, pointerId: 1, shiftKey: false }}, opts);
  paneEl.dispatchEvent(ev);
}};

// 4. 百分比线拖拽预览 vs 落笔成图 WYSIWYG 100% 一致性 + 0% 在起点、100% 在终点
ctrl2.setActiveTool('pct-line');
dispatchPtr('pointerdown', {{ clientX: 100, clientY: 240 }}); // price = 12.00 (起点)
dispatchPtr('pointermove', {{ clientX: 280, clientY: 60 }});  // price = 18.00 (终点)
const prevEntries = mainDm.scenes(540, 300);
assert.equal(prevEntries.length, 1, '拖拽中应生成预览 scene');
const textsOf = (sc) => sc.flatMap((it) => (it.t === 'text' ? [it.text] : (it.t === 'group' && Array.isArray(it.items) ? it.items.filter((c) => c.t === 'text').map((c) => c.text) : [])));
const prevScene = prevEntries[0].scene;
const prevTexts = textsOf(prevScene);
const prevLines = prevScene.filter((it) => it.t === 'line' && !it.inert);
const prevPills = prevScene.filter((it) => it.t === 'rect' && it.rx === 4 && it.inert);
assert.ok(prevTexts.some((t) => /^0(?:\\.00)?%/.test(t) && t.includes('12.00')), `起点应标为 0% (12.00)，实际: ${{prevTexts}}`);
assert.ok(prevTexts.some((t) => /^100(?:\\.00)?%/.test(t) && t.includes('18.00')), `终点应标为 100% (18.00)，实际: ${{prevTexts}}`);
assert.equal(prevLines.length, 6, '默认百分比模式应为 6 档刻度线 (0/25/33.3/50/66.7/100)');
assert.ok(prevLines.every((l) => l.dash === '6 4'), '默认百分比线应全为虚线');
assert.equal(prevPills.length, 6, '预览阶段也必须渲染 6 枚玻璃标签胶囊');

// 松手落笔
dispatchPtr('pointerup', {{ clientX: 280, clientY: 60 }});
const finalDrawings = mainDm.drawings();
assert.equal(finalDrawings.length, 1);
assert.equal(finalDrawings[0].kind, 'fib-retracement');
assert.equal(finalDrawings[0].pctPreset, 'pct');
assert.equal(finalDrawings[0].style.lineStyle, 'dashed');
assert.equal(finalDrawings[0].style.reverse, true);
const finalEntries = mainDm.scenes(540, 300);
const finalScene = finalEntries[0].scene;
const finalTexts = textsOf(finalScene);
const finalLines = finalScene.filter((it) => it.t === 'line' && !it.inert);
const finalPills = finalScene.filter((it) => it.t === 'rect' && it.rx === 4 && it.inert);
assert.deepEqual(prevTexts, finalTexts, '预览标签必须与落笔标签逐字一致');
assert.equal(prevLines.length, finalLines.length, '预览线数必须与落笔线数一致');
assert.equal(prevPills.length, finalPills.length, '预览胶囊数必须与落笔一致');
assert.deepEqual(prevLines.map((l) => [Math.round(l.a.y), l.dash]), finalLines.map((l) => [Math.round(l.a.y), l.dash]), '预览各档位置与虚线样式必须与落笔一致');

// 5. 箭头线段绘制（主图）：带单向箭头 path，末端不覆盖圆珠
ctrl2.setActiveTool('arrow');
dispatchPtr('pointerdown', {{ clientX: 120, clientY: 200 }});
dispatchPtr('pointermove', {{ clientX: 260, clientY: 90 }});
dispatchPtr('pointerup', {{ clientX: 260, clientY: 90 }});
const arrowDraw = mainDm.drawings().find((d) => d.kind === 'arrow');
assert.ok(arrowDraw, '应成功绘制 arrow 箭头线段');
assert.equal(arrowDraw.style.leftEnd, 0);
assert.equal(arrowDraw.style.rightEnd, 1);
assert.equal(arrowDraw.style.extendRight, false);
const arrowEntry = mainDm.scenes(540, 300)[1];
const hasArrowHead = arrowEntry.scene.some((it) => it.t === 'group' && Array.isArray(it.items) && it.items.some((c) => c.t === 'path'));
assert.ok(hasArrowHead, '箭头线段场景必须渲染真实箭头 path');
const arrowOrbs = arrowEntry.scene.filter((it) => it.t === 'circle' && it.inert);
assert.equal(arrowOrbs.length, 3, '箭头线段仅起点绘制 1 组同心亮珠（3圆），末端不遮挡箭头');

// 6. 指标副图（Pane 1: y=300..440）临时画线：支持趋势线与箭头线段，切换股票自动清空、不污染主图持久化
const mainCountBeforeSub = mainDm.drawings().length;
ctrl2.setActiveTool('arrow');
dispatchPtr('pointerdown', {{ clientX: 120, clientY: 380 }}); // Pane 1 内部
dispatchPtr('pointermove', {{ clientX: 260, clientY: 330 }});
dispatchPtr('pointerup', {{ clientX: 260, clientY: 330 }});
assert.equal(mainDm.drawings().length, mainCountBeforeSub, '副图画线不得混入主图 DrawingManager');
assert.equal(subSeries._prims.length, 1, '副图指标 series 应挂载独立临时 DrawingManager primitive');
const subDm = subSeries._prims[0].manager || subSeries._prims[0].dm || null;
// 验证副图确已产生 1 条 arrow 划线（通过右键/点击命中弹窗也可触发）
dispatchPtr('pointerdown', {{ clientX: 190, clientY: 355 }});
dispatchPtr('pointerup', {{ clientX: 190, clientY: 355 }});
const pop = document.getElementById('klv2-popover');
assert.ok(pop && !pop.hidden && pop.textContent.includes('箭头线段') && pop.textContent.includes('指标临时'), '点击副图临时画线应弹出属性面板并标明指标临时');

// 副图不支持区间成交量时应友好提示
ctrl2.setActiveTool('fixed-range-volume-profile');
dispatchPtr('pointerdown', {{ clientX: 150, clientY: 360 }});
assert.ok(toasts.some((t) => t.includes('主图')), '副图点击区间成交量应弹出主图限定提示');

// 切股票后副图临时画线自动清空
(listeners.get('stock:change') || []).forEach((fn) => fn({{ code: '000001.SZ' }}));
const popAfter = document.getElementById('klv2-popover');
assert.ok(!popAfter || popAfter.hidden);

// K线左上角 HUD 板块筹码芯片（.klv2-hud / [data-ctx]）右键不得被画线控制器拦截，应正常冒泡到 document
const hudEl = document.createElement('div');
hudEl.className = 'klv2-hud';
const bchip = document.createElement('button');
bchip.className = 'klv2-bchip';
bchip.setAttribute('data-ctx', 'sector');
bchip.setAttribute('data-code', '881118.TI');
hudEl.appendChild(bchip);
chartEl.appendChild(hudEl);
let bubbledToDoc = false;
const onDocCtx = (e) => {{ if (e.target === bchip) bubbledToDoc = true; }};
document.addEventListener('contextmenu', onDocCtx);
const ctxEv = new MouseEvent('contextmenu', {{ bubbles: true, cancelable: true, clientX: 120, clientY: 50 }});
bchip.dispatchEvent(ctxEv);
document.removeEventListener('contextmenu', onDocCtx);
assert.equal(ctxEv.defaultPrevented, false, 'HUD 板块芯片右键不应被 drawings 阻止默认事件');
assert.equal(bubbledToDoc, true, 'HUD 板块芯片右键应正常冒泡至 document 触发全局右键菜单');

ctrl2.destroy();
assert.equal(subSeries._prims.length, 0, 'destroy 须清理全部副图 DrawingManager');
console.log('KLINE_DRAWINGS_V2_OK');
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")
    assert "KLINE_DRAWINGS_V2_OK" in (proc.stdout or "")
