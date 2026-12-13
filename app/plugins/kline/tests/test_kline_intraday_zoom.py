# -*- coding: utf-8 -*-
"""V6 K 线分时图（1日/5日显式入口 + 鼠标滚轮缩放 & 拖拽平移 + 局部 Y 轴自适应）静态与 Node 运行时单测。"""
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

CUTOVER_BANNED = (
    ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(",
    ".rmdir(", ".symlink_to(",
    "os.remove(", "os.unlink(", "os.rename(", "os.replace(",
    "os.makedirs(", "shutil.rmtree(", "shutil.move(", "shutil.copy",
    "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
    "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
    "requests.post", "requests.put", "requests.delete", "requests.patch",
    "urllib.request.urlopen", "httpx.post", "httpx.put",
    "subprocess.", "os.system(", "os.popen(", "Popen(",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _node_bin() -> str | None:
    exe = shutil.which("node")
    if exe:
        return exe
    for cand in (r"C:\Program Files\nodejs\node.exe", "/usr/local/bin/node", "/usr/bin/node"):
        if Path(cand).exists():
            return cand
    return None


def test_intraday_zoom_static_contracts_and_line_budgets() -> None:
    ver = str(json.loads(_read(PLUGIN / "plugin.json"))["version"])
    v2_files = sorted(V2_DIR.glob("*.js"))
    assert (V2_DIR / "intraday_zoom.js").is_file(), "缺少 intraday_zoom.js"

    over_600 = {f.name: len(_read(f).splitlines()) for f in v2_files if len(_read(f).splitlines()) > 600}
    assert not over_600, f"frontend/v2 单文件超过 600 行红线: {over_600}"

    # 严格专项行数预算
    assert len(_read(V2_DIR / "chart_intraday.js").split("\n")) <= 550
    assert len(_read(V2_DIR / "host_chrome.js").splitlines()) <= 599
    assert len(_read(V2_DIR / "host.js").splitlines()) <= 599
    assert len(_read(V2_DIR / "intraday_zoom.js").splitlines()) <= 600

    edge_re = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+\.js)(\?v=([^'"]*))?['"]""")
    for name in ("intraday_zoom.js", "chart_intraday.js", "host_chrome.js", "host.js"):
        src = _read(V2_DIR / name)
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src), f"{name} 含裸 hex"
        assert not re.findall(r"rgba?\([^)]*\)", src), f"{name} 含裸 rgb/rgba"
        for sub in CUTOVER_BANNED:
            assert sub not in src, f"{name} 命中禁写词 {sub}"
        for m in edge_re.finditer(src):
            assert m.group(3) == ver, f"{name} 相对 import 缺 ?v={ver}: {m.group(0)}"


def test_intraday_zoom_math_bounds_ticks_and_canvas_node() -> None:
    node = _node_bin()
    if not node:
        pytest.skip("node unavailable")

    script = """
import assert from 'node:assert/strict';
import { readPalette } from './app/plugins/kline/frontend/v2/theme.js?v=0.9.72';
import { SLOT_N, defaultSlots } from './app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72';
import { createKlineStore } from './app/plugins/kline/frontend/v2/store.js?v=0.9.72';
import {
  isZoomedView, clampZoomView, zoomIntradayView, panIntradayView,
  computeZoomedBounds, computeZoomedTimeTicks, drawZoomBadge,
} from './app/plugins/kline/frontend/v2/intraday_zoom.js?v=0.9.72';
import {
  computeIntradayBounds, computeIntradayLayout, createIntradayChart,
  normalizeIntradayPayload, paintIntradayCanvas, splitZeroSegments,
} from './app/plugins/kline/frontend/v2/chart_intraday.js?v=0.9.72';

const pal = readPalette();

// 1. isZoomedView & clampZoomView
assert.equal(isZoomedView(null, 241), false);
assert.equal(isZoomedView({ start: 0, end: 240 }, 241), false);
assert.equal(isZoomedView({ start: 1, end: 240 }, 241), true);
assert.equal(isZoomedView({ start: 0, end: 239 }, 241), true);
assert.equal(clampZoomView({ start: 0, end: 240 }, 241), null);
assert.equal(clampZoomView({ start: -10, end: 260 }, 241), null);
const cMin = clampZoomView({ start: 100, end: 105 }, 241, 24);
assert.equal(cMin.end - cMin.start + 1, 24, 'clampZoomView enforces minSpan=24 slots');
const cEdge = clampZoomView({ start: 232, end: 260 }, 241, 24);
assert.equal(cEdge.end, 240);
assert.ok(cEdge.end - cEdge.start + 1 >= 24);

// 2. Cursor-anchored zoomIntradayView: zero drift at anchorFrac, minSpan=24 floor, smooth return to null
let v = null;
const anchorFrac = 0.35;
const targetSlot = anchorFrac * 240; // slot 84
for (let step = 0; step < 18; step += 1) {
  v = zoomIntradayView(v, 241, -100, anchorFrac, 24);
  assert.ok(v, 'zoom-in must produce zoomed view');
  const lay = computeIntradayLayout(840, 420, { totalSlots: 241, viewStart: v.start, viewEnd: v.end });
  const anchorAt = v.start + anchorFrac * (v.end - v.start);
  assert.ok(Math.abs(anchorAt - targetSlot) <= 1.5, `anchor drifted at step ${step}: ${anchorAt} vs ${targetSlot}`);
  assert.equal(lay.xToSlot(lay.slotToX(v.start)), v.start);
  assert.equal(lay.xToSlot(lay.slotToX(v.end)), v.end);
}
assert.equal(v.end - v.start + 1, 24, 'max zoom reaches 24 minute slots');

// Anti-stall on small wheel delta |deltaY| >= 10
const v26 = { start: 80, end: 105 }; // 26 slots
const v24 = zoomIntradayView(v26, 241, -12, 0.5, 24);
assert.equal(v24.end - v24.start + 1, 24, '|deltaY|>=10 must change >=2 slots without stalling');

// Zoom back out returns to null
for (let step = 0; step < 24 && v !== null; step += 1) {
  v = zoomIntradayView(v, 241, 120, anchorFrac, 24);
}
assert.equal(v, null, 'zooming out all the way returns null (full view)');
assert.equal(zoomIntradayView(null, 241, 120, 0.5), null);

// 3. Sub-pixel smooth panIntradayView
let pv = { start: 60, end: 119 }; // 60 slots
let rem = 0;
for (let i = 0; i < 3; i += 1) {
  const r = panIntradayView(pv, 241, 0.35 + rem);
  pv = r.view;
  rem = r.remainder;
}
assert.deepEqual(pv, { start: 61, end: 120 }, '3 x 0.35 slots advances smoothly by 1 slot');
assert.ok(Math.abs(rem - 0.05) < 1e-9);
const hitLeft = panIntradayView({ start: 2, end: 61 }, 241, -10.4);
assert.deepEqual(hitLeft, { view: { start: 0, end: 59 }, remainder: 0 });
const hitRight = panIntradayView({ start: 180, end: 239 }, 241, 8.7);
assert.deepEqual(hitRight, { view: { start: 181, end: 240 }, remainder: 0 });

// 4. computeZoomedBounds: symmetric unzoomed vs local adaptive zoomed + empty fallback
const slots = defaultSlots();
const pts = [];
for (let i = 0; i < 160; i += 1) {
  // Morning 0..59 surges from 100 to 108; 60..119 consolidates tightly in [106.00, 106.40]
  const close = i < 60 ? +(100 + (i / 60) * 8).toFixed(2) : +(106.2 + Math.sin(i * 0.4) * 0.2).toFixed(2);
  pts.push({ t: slots[i], close, high: +(close + 0.05).toFixed(2), low: +(close - 0.05).toFixed(2), avg: +(close - 0.03).toFixed(2), volume: i < 30 ? 80000 : 6000, amount: (i < 30 ? 80000 : 6000) * close });
}
const payload1D = {
  code: '600519.SH', date: '20261211', prev_close: 100, session: { slots }, points: pts,
  auction: [{ t: '09:25:00', price: 100.2, matched: 5000, unmatched: 0 }],
};
const ser1D = normalizeIntradayPayload(payload1D);
const bFull = computeZoomedBounds(ser1D, null, computeIntradayBounds, {});
assert.equal(Boolean(bFull.asymmetric), false);
assert.ok(Math.abs((bFull.hi + bFull.lo) * 0.5 - 100) < 1e-9, 'unzoomed bounds stay symmetric around preClose');

const bTight = computeZoomedBounds(ser1D, { start: 65, end: 115 }, computeIntradayBounds, {});
assert.equal(bTight.asymmetric, true);
assert.ok(bTight.lo > 105.8 && bTight.hi < 106.6, `zoomed bounds must tightly fit [106.0..106.4]: [${bTight.lo}, ${bTight.hi}]`);

// Unopened afternoon [180..230] falls back smoothly to full-day bounds
const bEmptyWin = computeZoomedBounds(ser1D, { start: 180, end: 230 }, computeIntradayBounds, {});
assert.equal(Boolean(bEmptyWin.asymmetric), false);
assert.equal(bEmptyWin.lo, bFull.lo);
assert.equal(bEmptyWin.hi, bFull.hi);

// Asymmetric crossing zeroY interpolation accuracy
const layCross = computeIntradayLayout(800, 400, { totalSlots: 241, preClose: 100, lo: 99.6, hi: 101.2, viewStart: 10, viewEnd: 50 });
assert.equal(layCross.showAuction, false, 'viewStart > 0 must auto-collapse auction bar');
const zeroY = layCross.priceToY(100);
const pA = { x: 100, y: layCross.priceToY(99.8), pct: -0.2 };
const pB = { x: 180, y: layCross.priceToY(100.6), pct: 0.6 };
const segs = splitZeroSegments([pA, pB], zeroY);
assert.equal(segs.down[0][1].y, zeroY);
assert.equal(segs.up[0][0].y, zeroY);
assert.ok(Math.abs(segs.up[0][0].x - 120) < 1e-9, 'zero crossing X at t=0.2/0.8=0.25 -> x=120');

// 5. computeZoomedTimeTicks: 1D 5m/10m snapping & 5D intra-day vs multi-day ticks
const ticks1D = computeZoomedTimeTicks(ser1D, { start: 3, end: 36 }, 720); // 09:33..10:06
assert.ok(ticks1D.length >= 4 && ticks1D.length <= 8, `expected 4..8 ticks, got ${ticks1D.length}`);
assert.ok(ticks1D.some((t) => t[1] === '09:35') && ticks1D.some((t) => t[1] === '09:45'), `expected 5m/10m snapped labels: ${JSON.stringify(ticks1D)}`);

const multi5D = {
  session: { slots },
  days: ['20261205', '20261208', '20261209', '20261210', '20261211'].map((d) => ({
    date: d, prev_close: 100, points: pts,
  })),
};
const ser5D = normalizeIntradayPayload(multi5D);
const ticks5DNarrow = computeZoomedTimeTicks(ser5D, { start: 220, end: 275 }, 760); // crosses Day 0 -> Day 1
assert.equal(ticks5DNarrow.mode, 'minutes');
assert.ok(ticks5DNarrow.some((t) => /^12-05 \\d{2}:\\d{2}$/.test(t[1])), 'first visible day shows MM-DD HH:MM');
assert.ok(ticks5DNarrow.some((t) => /^12-08 \\d{2}:\\d{2}$/.test(t[1])), 'crossed next day shows MM-DD HH:MM');
assert.ok(ticks5DNarrow.some((t) => /^\\d{2}:\\d{2}$/.test(t[1])), 'same-day subsequent ticks show HH:MM');

const ticks5DWide = computeZoomedTimeTicks(ser5D, { start: 241, end: 963 }, 820); // 3 days visible
assert.equal(ticks5DWide.mode, 'days');
assert.deepEqual(ticks5DWide.map((t) => t[1]), ['12-08', '12-09', '12-10']);
assert.ok(ticks5DWide.dividers.includes(482) && ticks5DWide.dividers.includes(723));

// 6. paintIntradayCanvas zoomed rendering: clip, <=14px bars, 1.8px minute dots, no 0% line when off-scale & zoomBadge
const ops = [];
const stStack = [];
let stCur = { globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, dash: [] };
const mockCv = {
  width: 820, height: 420, clientWidth: 820, clientHeight: 420, style: {},
  getContext: () => ({
    get globalAlpha() { return stCur.globalAlpha; }, set globalAlpha(v) { stCur.globalAlpha = Number(v); },
    get fillStyle() { return stCur.fillStyle; }, set fillStyle(v) { stCur.fillStyle = v; },
    get strokeStyle() { return stCur.strokeStyle; }, set strokeStyle(v) { stCur.strokeStyle = v; },
    get lineWidth() { return stCur.lineWidth; }, set lineWidth(v) { stCur.lineWidth = v; },
    font: '10px sans-serif', textAlign: 'left', textBaseline: 'alphabetic',
    save() { stStack.push(Object.assign({}, stCur)); ops.push({ op: 'save' }); },
    restore() { stCur = stStack.pop(); ops.push({ op: 'restore' }); },
    setTransform() {}, clearRect() {},
    beginPath() {}, closePath() {}, moveTo() {}, lineTo() {}, quadraticCurveTo() {},
    rect(x, y, w, h) { ops.push({ op: 'rect', x, y, w, h }); },
    clip() { ops.push({ op: 'clip' }); },
    arc(x, y, r) { ops.push({ op: 'arc', x, y, r }); },
    fill() { ops.push({ op: 'fill' }); },
    stroke() { ops.push({ op: 'stroke', dash: stCur.dash.slice(), style: stCur.strokeStyle }); },
    fillRect(x, y, w, h) { ops.push({ op: 'fillRect', x, y, w, h }); },
    strokeRect() {},
    fillText(text, x, y) { ops.push({ op: 'fillText', text: String(text), x, y }); },
    measureText(t) { return { width: String(t).length * 6 }; },
    setLineDash(a) { stCur.dash = Array.isArray(a) ? a.slice() : []; },
    createLinearGradient() { return { addColorStop() {} }; },
  }),
};
const pRes = paintIntradayCanvas(mockCv, payload1D, {
  palette: pal, width: 820, height: 420, subPanes: ['vol', 'macd', 'kdj'],
  zoomView: { start: 70, end: 99 }, // 30 slots -> pitch > 20px >= 7px
});
assert.equal(stStack.length, 0, 'save/restore balanced');
assert.equal(pRes.layout.isZoomed, true);
assert.equal(pRes.layout.showAuction, false);
assert.ok(pRes.zoomBadgeRect && pRes.zoomBadgeRect.w > 60 && pRes.zoomBadgeRect.h === 20);
assert.ok(ops.filter((o) => o.op === 'clip').length >= 4, 'clips main curve & vol/macd/kdj sub-panes');
assert.ok(ops.filter((o) => o.op === 'arc' && Math.abs(o.r - 1.8) < 1e-6).length === 30, 'draws 30 1.8px minute dots');
const volBars = ops.filter((o) => o.op === 'fillRect' && o.y >= pRes.layout.subRects.vol.y && o.y <= pRes.layout.subRects.vol.y + pRes.layout.subRects.vol.h);
assert.ok(volBars.length > 0 && volBars.every((b) => b.w <= 14.001), 'sub-pane bar width capped at <= 14px');
assert.equal(ops.some((o) => o.op === 'stroke' && o.dash.length === 2 && o.dash[0] === 4 && o.dash[1] === 4), false, '0.00% midline omitted when preClose=100 is below zoomed [106..106.5] window');
assert.ok(ops.some((o) => o.op === 'fillText' && o.text.includes('🔍') && o.text.includes('还原')), 'zoom badge pill text rendered');

// 7. Interactive createIntradayChart: wheel zoom, drag pan, cost-line priority, soft refresh preservation, badge/dblclick reset & onZoomOutMore
const listeners = new Map();
mockCv.getBoundingClientRect = () => ({ left: 0, top: 0, width: 820, height: 420 });
mockCv.addEventListener = (ev, fn) => { if (!listeners.has(ev)) listeners.set(ev, new Set()); listeners.get(ev).add(fn); };
mockCv.removeEventListener = (ev, fn) => { listeners.get(ev)?.delete(fn); };
const fire = (ev, payload) => { (listeners.get(ev) || []).forEach((fn) => fn(Object.assign({ preventDefault() {}, stopPropagation() {} }, payload))); };
const fakeDoc = {
  createElement: () => mockCv,
  documentElement: { getAttribute: () => 'dark' },
  defaultView: { getComputedStyle: () => ({ getPropertyValue: () => '' }) },
};
const box = { ownerDocument: fakeDoc, appendChild(el) { el.parentNode = box; }, removeChild(el) { el.parentNode = null; } };
const store = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
store.applySettings({ tools: { intradaySub: ['vol', 'kdj'] } });

let crossInfo = null, zoomOutCalls = 0, costDragCalls = 0;
const chart = createIntradayChart(box, store, null, {
  onCrosshair: (info) => { crossInfo = info; },
  onZoomOutMore: () => { zoomOutCalls += 1; },
  onCostLinePointerDown: () => { costDragCalls += 1; return true; },
});
chart.setData(payload1D, { palette: pal, width: 820, height: 420 });
assert.equal(chart.getZoomView(), null);

// At full view, scrolling down >= 160 triggers onZoomOutMore
fire('wheel', { deltaY: 90, clientX: 400, clientY: 160 });
assert.equal(zoomOutCalls, 0, '90 < 160 threshold does not trigger yet');
fire('wheel', { deltaY: 90, clientX: 400, clientY: 160 });
assert.equal(zoomOutCalls, 1, 'cumulative 180 >= 160 triggers onZoomOutMore');

// Scroll up to zoom in around X=420
for (let i = 0; i < 5; i += 1) fire('wheel', { deltaY: -120, clientX: 420, clientY: 160 });
const zv1 = chart.getZoomView();
assert.ok(zv1 && zv1.start > 0 && zv1.end < 240, `expected zoomed view, got ${JSON.stringify(zv1)}`);
assert.ok(crossInfo && crossInfo.slotIdx >= zv1.start && crossInfo.slotIdx <= zv1.end, 'wheel zoom syncs crosshair');

// Cost line drag takes priority over pan drag when pointerdown lands on cost line
chart.setExtraLines([{ kind: 'cost', id: 'cost:paper', price: ser1D.close[crossInfo.slotIdx], label: '成本' }]);
const costY = chart.yOfPrice(ser1D.close[crossInfo.slotIdx]);
fire('pointerdown', { button: 0, pointerId: 1, clientX: 420, clientY: costY });
assert.equal(costDragCalls, 1, 'cost line drag intercepted before pan');

// Drag pan away from cost line shifts zoomed window
fire('pointerdown', { button: 0, pointerId: 2, clientX: 400, clientY: costY + 30 });
assert.equal(mockCv.style.cursor, 'grabbing');
fire('pointermove', { pointerId: 2, clientX: 300, clientY: costY + 30 }); // drag left -> shift to later slots
fire('pointerup', { pointerId: 2, clientX: 300, clientY: costY + 30 });
const zvPanned = chart.getZoomView();
assert.ok(zvPanned.start > zv1.start, `dragging left pans forward: ${zv1.start} -> ${zvPanned.start}`);

// Live soft refresh preserves zoomView!
chart.setData(payload1D, { palette: pal, width: 820, height: 420, soft: true, preserveCrosshair: true });
assert.deepEqual(chart.getZoomView(), zvPanned, 'soft refresh MUST preserve user zoomView');

// Double-clicking sub-pane still toggles soloSub without losing zoomView
const layCur = computeIntradayLayout(820, 420, { totalSlots: 241, subPanes: ['vol', 'kdj'], viewStart: zvPanned.start, viewEnd: zvPanned.end });
fire('dblclick', { clientX: layCur.subRects.kdj.x + 30, clientY: layCur.subRects.kdj.y + 10 });
assert.equal(chart.getSolo(), 'kdj');
assert.deepEqual(chart.getZoomView(), zvPanned);
chart.clearSolo();

// Double-clicking main priceRect resets zoomView to null
fire('dblclick', { clientX: layCur.priceRect.x + 80, clientY: layCur.priceRect.y + 40 });
assert.equal(chart.getZoomView(), null);

// Re-zoom then click top-right zoom badge resets zoomView to null
for (let i = 0; i < 4; i += 1) fire('wheel', { deltaY: -120, clientX: 420, clientY: 160 });
assert.ok(chart.getZoomView());
// Click near top-right of mainRect where drawZoomBadge sits (mr.x + mr.w - 30, mr.y + 14)
fire('pointerdown', { button: 0, pointerId: 3, clientX: layCur.mainRect.x + layCur.mainRect.w - 30, clientY: layCur.mainRect.y + 14 });
assert.equal(chart.getZoomView(), null, 'clicking zoom badge resets full view');

// Hard stock switch resets zoomView
for (let i = 0; i < 3; i += 1) fire('wheel', { deltaY: -120, clientX: 420, clientY: 160 });
assert.ok(chart.getZoomView());
chart.setData(payload1D, { palette: pal, width: 820, height: 420 });
assert.equal(chart.getZoomView(), null, 'hard setData resets zoomView');

chart.destroy();
assert.equal(listeners.get('wheel')?.size || 0, 0, 'destroy cleans up wheel listener');
console.log('INTRADAY_ZOOM_CORE_OK');
""".strip()

    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"
    assert "INTRADAY_ZOOM_CORE_OK" in proc.stdout


def test_host_chrome_5d_dropdown_and_host_wheel_1d_to_5d_jsdom() -> None:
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

const {{ createKlineStore }} = await import('./app/plugins/kline/frontend/v2/store.js?v=0.9.72');
const {{ createHostChrome }} = await import('./app/plugins/kline/frontend/v2/host_chrome.js?v=0.9.72');
const {{ createKlineHost }} = await import('./app/plugins/kline/frontend/v2/host.js?v=0.9.72');
const {{ defaultSlots }} = await import('./app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72');

// 1. Explicit 分时 ▾ caret & single-intraday re-click menu in createHostChrome
const st = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
st.openStock({{ code: '600519.SH', name: '贵州茅台', period: 'd' }});
const picked = [];
const chrome = createHostChrome(st, null, {{
  doc: document, embedded: true, container: document.getElementById('mount'),
  onSelectPeriod: (p) => {{ picked.push(p); st.setPeriod(p); chrome.syncAll(); }},
}});
chrome.syncAll();

const caret = chrome.els.intraBtn.querySelector('[data-act="intra-pop"]');
assert.ok(caret && chrome.els.intraLbl, '分时按钮必须包含 intraLbl 与 intra-pop 下拉箭头');
assert.equal(chrome.els.intraLbl.textContent, '分时');

// From K-line (period='d'): clicking caret opens 今日分时 / 5日分时 menu without switching period yet
caret.click();
const pop = document.getElementById('klv2-popover');
assert.ok(pop && !pop.hidden && pop.dataset.owner === 'intraday', 'clicking ▾ opens intraday popover');
assert.ok(pop.textContent.includes('今日分时') && pop.textContent.includes('5日分时'));
chrome.closePopovers();

// From K-line (period='d'): clicking 分时 label directly enters 今日分时 ('t')
chrome.els.intraLbl.click();
assert.equal(st.get().period, 't');
assert.equal(pop.hidden !== false, true);

// Already in single intraday (period='t', viewMode='single'): clicking 分时 button opens menu!
chrome.els.intraBtn.click();
assert.equal(pop.hidden, false, 're-clicking 分时 while already in single intraday pops open 1D/5D menu');
pop.querySelector('[data-p="t5"]').click();
assert.equal(st.get().period, 't5');
assert.equal(chrome.els.intraLbl.textContent, '5日');
assert.ok(chrome.els.intraBtn.querySelector('[data-act="intra-pop"]'), 'switching to 5日 must preserve ▾ caret');
chrome.destroy();

// 2. Host wheel zoom-out 1D -> 5D seamless transition
const slots = defaultSlots();
const pts = slots.slice(0, 60).map((t, i) => ({{ t, close: 100 + i * 0.05, avg: 100 + i * 0.02, volume: 5000, amount: 500000 }}));
const fakeCtx = {{
  globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, font: '10px sans-serif', textAlign: 'left', textBaseline: 'alphabetic',
  save() {{}}, restore() {{}}, setTransform() {{}}, clearRect() {{}}, beginPath() {{}}, closePath() {{}},
  moveTo() {{}}, lineTo() {{}}, quadraticCurveTo() {{}}, rect() {{}}, clip() {{}}, arc() {{}},
  fill() {{}}, stroke() {{}}, fillRect() {{}}, strokeRect() {{}}, fillText() {{}},
  measureText: (t) => ({{ width: String(t).length * 6 }}), setLineDash() {{}},
  createLinearGradient: () => ({{ addColorStop() {{}} }}),
}};
dom.window.HTMLCanvasElement.prototype.getContext = function getContext(kind) {{ return kind === '2d' ? fakeCtx : null; }};
globalThis.fetch = async () => ({{ ok: true, json: async () => ({{ ok: true, plans: [], groups: [], items: [] }}) }});

const fakeCache = {{
  abortScope() {{}}, invalidate() {{}}, invalidateLive() {{}}, prefetchNeighbors() {{}},
  getCandle: async () => ({{ code: '600519.SH', period: 'd', bars: [{{ t: '20261211', o: 100, h: 103, l: 99, c: 102, v: 10000, amount: 1e6 }}] }}),
  getIntraday: async () => ({{ ok: true, code: '600519.SH', date: '20261211', prev_close: 100, session: {{ slots }}, points: pts, auction: [] }}),
  getIntradayMulti: async () => ({{ ok: true, code: '600519.SH', session: {{ slots }}, days: [{{ date: '20261209', prev_close: 100, points: pts }}, {{ date: '20261210', prev_close: 101, points: pts }}, {{ date: '20261211', prev_close: 100, points: pts }}] }}),
  getVolBaseline: async () => null,
  getTrades: async () => [],
  getXdxr: async () => [],
  getScore: async () => null,
  getQuote5: async () => null,
}};
const stHost = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
const hostMount = document.createElement('div');
document.body.appendChild(hostMount);
const host = createKlineHost(stHost, fakeCache, {{ doc: document, embedded: true, container: hostMount }});
host.open({{ code: '600519.SH', name: '贵州茅台', period: 't' }});
await new Promise((r) => setTimeout(r, 30));
assert.equal(stHost.get().period, 't');

const intraCv = host.getChrome().els.intradayPane.querySelector('canvas');
intraCv.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 800, height: 420 }});
intraCv.dispatchEvent(new dom.window.WheelEvent('wheel', {{ deltaY: 200, clientX: 400, clientY: 180, bubbles: true, cancelable: true }}));
await new Promise((r) => setTimeout(r, 30));
assert.equal(stHost.get().period, 't5', 'wheel zoom-out from 100% 1D auto-expands to 5D intraday');
assert.equal(host.getChrome().els.intraLbl.textContent, '5日');
const toast = document.getElementById('klv2-toast');
assert.ok(toast && toast.textContent.includes('已展开 5日分时'), 'shows 5D intraday expansion toast');

host.destroy();
console.log('HOST_5D_ZOOM_UX_OK');
""".strip()

    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"
    assert "HOST_5D_ZOOM_UX_OK" in proc.stdout
