# -*- coding: utf-8 -*-
"""V7 K 线统一分时（单一「分时」入口 + <1日微观↔1~10日连续滚轮缩放 + ←/→与拖拽切历史分时 + 全栈热键零冲突）全量单测。"""
from __future__ import annotations

from datetime import datetime
import json
import re
import shutil
import subprocess
from types import SimpleNamespace
from pathlib import Path
from typing import Any, Dict, List

import pytest

from app.plugins.kline import global_bars as GB
from app.plugins.kline import intraday as I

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


def test_backend_intraday_multi_beyond_10d_history_replay_guard_and_global_120d(monkeypatch: pytest.MonkeyPatch) -> None:
    """后端 build_intraday_multi_root >10 日历史回溯 minute_bars_history 补齐、回放磁盘缓存守卫与外盘 120+ 日跨度。"""
    # 构造 16 个连续交易日：最近 10 日在 minute_bars_days，更早 6 日仅在 minute_bars_history
    cal_days = [f"202611{d:02d}" for d in (16, 17, 18, 19, 20, 23, 24, 25, 26, 27, 30)] + [
        f"202612{d:02d}" for d in (1, 2, 3, 4, 7)
    ]
    recent_10 = set(cal_days[-10:])
    hist_asked: List[str] = []
    disk_writes: List[str] = []
    disk_reads: List[str] = []

    class _Bar:
        def __init__(self, d8: str, hh: int, mm: int, c: float) -> None:
            self.time = datetime(int(d8[:4]), int(d8[4:6]), int(d8[6:8]), hh, mm)
            self.open = c - 0.1
            self.high = c + 0.2
            self.low = c - 0.2
            self.close = c
            self.volume_lots = 20.0
            self.amount = c * 2000.0

    class _FakeQuotes:
        def normalize(self, code: str) -> str:
            return "sh600519"

        def minute_bars_days(self, glb: str, days: int = 5) -> Dict[str, List[Any]]:
            picked = sorted(recent_10)[-days:]
            return {d: [_Bar(d, 9, 31, 100.0 + i), _Bar(d, 15, 0, 100.5 + i)] for i, d in enumerate(picked)}

        def daily_bars(self, glb: str, count: int = 30, adjust: Any = None) -> List[Any]:
            return [_Bar(d, 15, 0, 90.0 + idx) for idx, d in enumerate(cal_days[-count:])]

        def minute_bars_history(self, glb: str, d8: str) -> List[Dict[str, Any]]:
            hist_asked.append(d8)
            idx = cal_days.index(d8)
            px = 90.0 + idx
            pc = (90.0 + idx - 1) if idx > 0 else 89.0
            return [
                {"t": f"{d8} 09:31", "o": px, "h": px + 0.2, "l": px - 0.1, "c": px + 0.1, "v": 1000.0, "amount": px * 1000.0, "pc": pc},
                {"t": f"{d8} 15:00", "o": px + 0.1, "h": px + 0.3, "l": px, "c": px + 0.2, "v": 1500.0, "amount": px * 1500.0, "pc": pc},
            ]

    # 1. >10 日历史锚定（end=20261123 跨越 recent_10 边界，自动合并交易日历并用 minute_bars_history 补齐前 5 日）
    ctx_live = SimpleNamespace(
        quotes=_FakeQuotes(),
        trade_clock=SimpleNamespace(postclose=lambda: True, expected_data_date8=lambda: cal_days[-1]),
        cache_read=lambda k: (disk_reads.append(k), None)[1],
        cache_write=lambda k, v: disk_writes.append(k),
    )
    res_hist = I.build_intraday_multi_root(ctx_live, "600519.SH", days=5, end="20261123")
    assert [b["date"] for b in res_hist["days"]] == ["20261117", "20261118", "20261119", "20261120", "20261123"]
    assert set(["20261117", "20261118", "20261119", "20261120"]).issubset(set(hist_asked))
    assert res_hist["days"][0]["prev_close"] == 90.0  # 20261116 close = 90.0

    # 2. 回放态守卫：即使 postclose=True，也严禁读写实盘磁盘缓存，且严格截断 <= as_of_date (20261125)
    disk_reads.clear()
    disk_writes.clear()
    ctx_replay = SimpleNamespace(
        quotes=_FakeQuotes(),
        trade_clock=SimpleNamespace(postclose=lambda: True, expected_data_date8=lambda: cal_days[-1]),
        sim=SimpleNamespace(
            is_replay=lambda: True,
            effective_now=lambda: datetime(2026, 11, 25, 15, 0, 0),
        ),
        cache_read=lambda k: (disk_reads.append(k), {"v": 1, "date8": cal_days[-1], "payload": {"days": [{"date": "20990101"}]}})[1],
        cache_write=lambda k, v: disk_writes.append(k),
    )
    res_rep = I.build_intraday_multi_root(ctx_replay, "600519.SH", days=4, end="20261207")
    assert disk_reads == [] and disk_writes == [], "回放态严禁读写盘后磁盘缓存"
    assert [b["date"] for b in res_rep["days"]] == ["20261120", "20261123", "20261124", "20261125"], "回放态严禁泄露 > today8 未来日期"
    res_rep_no_cursor = I.build_intraday_multi_root(ctx_replay, "600519.SH", days=3)
    assert disk_reads == [] and disk_writes == []
    assert all(b["date"] <= "20261125" for b in res_rep_no_cursor["days"])

    # 3. 外盘 build_global_intraday_multi 日历回溯跨度 >= 120 日
    seen_needs: List[int] = []
    orig_fetch = GB._fetch_ex_kline_bars

    def _spy_fetch(ctx: Any, code: str, period: str, need: int = 20, spec: Any = None):
        seen_needs.append(int(need))
        return [], "US", "NVDA", "eltdx:ex", ""

    monkeypatch.setattr(GB, "_fetch_ex_kline_bars", _spy_fetch)
    try:
        ctx_us = SimpleNamespace(quotes=SimpleNamespace(global_ex_intraday=lambda c, query_date=None: None))
        GB.build_global_intraday_multi(ctx_us, "NVDA.US", days=5, end="20261001", refresh=True)
        assert seen_needs and seen_needs[-1] >= 120, f"外盘多日分时日历窗口需 >=120 日，实际: {seen_needs}"
    finally:
        monkeypatch.setattr(GB, "_fetch_ex_kline_bars", orig_fetch)


def test_intraday_1_to_10d_wheel_vwap_break_drag_step_and_canvas_node() -> None:
    node = _node_bin()
    if not node:
        pytest.skip("node unavailable")

    script = """
import assert from 'node:assert/strict';
import { readPalette } from './app/plugins/kline/frontend/v2/theme.js?v=0.9.72';
import { SLOT_N, defaultSlots } from './app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72';
import { createKlineStore } from './app/plugins/kline/frontend/v2/store.js?v=0.9.72';
import {
  WHEEL_DAY_STEP_ACC, isZoomedView, clampZoomView, zoomIntradayView, panIntradayView,
  computeZoomedBounds, computeZoomedTimeTicks, stepWheelState, syncMultiTapeWithLive,
  resolveIntradayTapePayload, stepTradingDay,
} from './app/plugins/kline/frontend/v2/intraday_zoom.js?v=0.9.72';
import {
  computeIntradayBounds, computeIntradayLayout, createIntradayChart,
  normalizeIntradayPayload, paintIntradayCanvas, splitZeroSegments,
} from './app/plugins/kline/frontend/v2/chart_intraday.js?v=0.9.72';

const pal = readPalette();
assert.equal(WHEEL_DAY_STEP_ACC, 70);

// 1. Continuous wheel state machine: <1D subZoom <-> 1D <-> 2D..10D (capped at 10, 1 day max per discrete wheel notch)
let ws = { dayCount: 1, subZoom: null, acc: 0, ts: 0 };
// Large discrete wheel notch deltaY=240 must ONLY advance +1 day (1 -> 2), never jump multiple days!
ws = stepWheelState(ws, 240, 0.5, 241, 10, 1000);
assert.equal(ws.dayCount, 2, 'single discrete wheel notch must step at most +1 day');
assert.equal(ws.subZoom, null);
// Small trackpad deltas 30 + 30 (<70) hold, then +20 (>=70) advances 2 -> 3
ws = stepWheelState(ws, 30, 0.5, 241, 10, 1050);
assert.equal(ws.dayCount, 2);
ws = stepWheelState(ws, 30, 0.5, 241, 10, 1080);
assert.equal(ws.dayCount, 2);
ws = stepWheelState(ws, 20, 0.5, 241, 10, 1100);
assert.equal(ws.dayCount, 3);
// Step all the way to 10D cap, verify 11th/12th wheel down stays capped at 10D
for (let k = 0; k < 12; k += 1) ws = stepWheelState(ws, 120, 0.5, 241, 10, 1200 + k * 20);
assert.equal(ws.dayCount, 10, 'must cap strictly at 10 trading days');

// Wheel up from 10D -> 9D -> ... -> 1D (start date moves forward 1 day per notch)
const tenDates = ['20261128', '20261201', '20261202', '20261203', '20261204', '20261205', '20261208', '20261209', '20261210', '20261211'];
const slots = defaultSlots();
const mkPts = (base) => slots.slice(0, 80).map((t, i) => ({
  t, close: +(base + Math.sin(i * 0.2) * 0.4).toFixed(2),
  high: +(base + 0.5).toFixed(2), low: +(base - 0.5).toFixed(2),
  avg: +(base + (i / 80) * 0.3).toFixed(2), volume: 6000, amount: 6000 * base,
}));
const tape10 = {
  code: '600519.SH', ok: true, session: { slots },
  days: tenDates.map((d, idx) => ({ date: d, prev_close: 100 + idx, points: mkPts(100 + idx + 0.5) })),
};
const payload1D = {
  code: '600519.SH', ok: true, date: '20261211', prev_close: 109, session: { slots },
  points: mkPts(109.5), auction: [{ t: '09:25:00', price: 109.2, matched: 5000, unmatched: 0 }],
};

for (let exp = 9; exp >= 1; exp -= 1) {
  ws = stepWheelState(ws, -120, 0.4, 241, 10, 2000 + (10 - exp) * 30);
  assert.equal(ws.dayCount, exp);
  assert.equal(ws.subZoom, null);
  const resolved = resolveIntradayTapePayload(payload1D, tape10, ws.dayCount);
  if (exp > 1) {
    assert.equal(resolved.days.length, exp);
    assert.equal(resolved.days[0].date, tenDates[10 - exp], `at ${exp}D start date must shift forward to ${tenDates[10 - exp]}`);
    assert.equal(resolved.days[resolved.days.length - 1].date, '20261211', 'end date stays anchored at D_{K-1}');
  } else {
    assert.equal(resolved, payload1D, 'returning to 1D restores single-day payload with auction');
  }
}

// Continuing wheel up at 1D seamlessly enters cursor-anchored <1D minute subZoom
ws = stepWheelState(ws, -120, 0.35, 241, 10, 2500);
assert.equal(ws.dayCount, 1);
assert.ok(ws.subZoom && isZoomedView(ws.subZoom, 241), 'continuing wheel up from 1D enters minute subZoom');
for (let i = 0; i < 18; i += 1) ws = stepWheelState(ws, -120, 0.35, 241, 10, 2600 + i * 20);
assert.equal(ws.subZoom.end - ws.subZoom.start + 1, 24, 'finest subZoom reaches 24 minutes');

// Wheel down from subZoom shrinks back to full 1D (subZoom=null) BEFORE expanding to 2D
for (let i = 0; i < 24 && ws.subZoom !== null; i += 1) ws = stepWheelState(ws, 120, 0.35, 241, 10, 3000 + i * 20);
assert.equal(ws.dayCount, 1);
assert.equal(ws.subZoom, null, 'must land cleanly on full 1D before multi-day expansion');
ws = stepWheelState(ws, 120, 0.35, 241, 10, 3600);
assert.equal(ws.dayCount, 2, 'next wheel down expands 1D -> 2D');

// 2. Live 3s soft refresh syncs last day of multiTape
const liveUpdated = Object.assign({}, payload1D, { points: mkPts(112.8) });
const syncedTape = syncMultiTapeWithLive(tape10, liveUpdated);
assert.equal(syncedTape.days[9].points[0].close, liveUpdated.points[0].close, 'softLive updates D_{K-1} in multiTape');

// 3. stepTradingDay pure calendar stepper
const cal = ['20261208', '20261209', '20261210', '20261211'];
const s1 = stepTradingDay(cal, null, -1);
assert.equal(s1.changed, true); assert.equal(s1.intradayDate, '20261210');
const s2 = stepTradingDay(cal, '20261210', +1);
assert.equal(s2.changed, true); assert.equal(s2.intradayDate, null, 'stepping forward to latest day restores null live state');
const sClamp = stepTradingDay(cal, null, +1);
assert.equal(sClamp.changed, false); assert.equal(sClamp.intradayDate, null, 'cannot step past latest trading day');

// 4. Multi-day Canvas rendering: yellow VWAP breaks at day boundaries, 10D MM-DD thinning, capsule text & drag/dblclick
const ops = [];
const stStack = [];
let stCur = { globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, dash: [] };
let curPath = [];
const mockCv = {
  width: 820, height: 420, clientWidth: 820, clientHeight: 420, style: {},
  getContext: () => ({
    get globalAlpha() { return stCur.globalAlpha; }, set globalAlpha(v) { stCur.globalAlpha = Number(v); },
    get fillStyle() { return stCur.fillStyle; }, set fillStyle(v) { stCur.fillStyle = v; },
    get strokeStyle() { return stCur.strokeStyle; }, set strokeStyle(v) { stCur.strokeStyle = v; },
    get lineWidth() { return stCur.lineWidth; }, set lineWidth(v) { stCur.lineWidth = v; },
    font: '10px sans-serif', textAlign: 'left', textBaseline: 'alphabetic',
    save() { stStack.push(Object.assign({}, stCur)); },
    restore() { stCur = stStack.pop(); },
    setTransform() {}, clearRect() { ops.length = 0; },
    beginPath() { curPath = []; }, closePath() {},
    moveTo(x, y) { curPath.push(['M', x, y]); },
    lineTo(x, y) { curPath.push(['L', x, y]); },
    quadraticCurveTo() {},
    rect(x, y, w, h) { ops.push({ op: 'rect', x, y, w, h }); },
    clip() { ops.push({ op: 'clip' }); },
    arc(x, y, r) { ops.push({ op: 'arc', x, y, r }); },
    fill() { ops.push({ op: 'fill' }); },
    stroke() { ops.push({ op: 'stroke', style: stCur.strokeStyle, alpha: stCur.globalAlpha, path: curPath.slice(), dash: stCur.dash.slice() }); },
    fillRect(x, y, w, h) { ops.push({ op: 'fillRect', x, y, w, h }); },
    strokeRect() {},
    fillText(text, x, y) { ops.push({ op: 'fillText', text: String(text), x, y }); },
    measureText(t) { return { width: String(t).length * 6 }; },
    setLineDash(a) { stCur.dash = Array.isArray(a) ? a.slice() : []; },
    createLinearGradient() { return { addColorStop() {} }; },
  }),
};

// Paint 3-day full-slot tape and verify yellow VWAP stroke breaks with moveTo ('M') at slot 241 and slot 482!
const fullPts = (base) => slots.map((t, i) => ({ t, close: base + (i / 240), avg: base + (i / 480), volume: 1000, amount: 1000 * base }));
const tape3Full = {
  session: { slots },
  days: [
    { date: '20261209', prev_close: 100, points: fullPts(100) },
    { date: '20261210', prev_close: 101, points: fullPts(102) },
    { date: '20261211', prev_close: 103, points: fullPts(101) },
  ],
};
const r3 = paintIntradayCanvas(mockCv, tape3Full, { palette: pal, width: 820, height: 420 });
assert.equal(stStack.length, 0);
const vwapStroke = ops.find((o) => o.op === 'stroke' && o.style === pal.warn && Math.abs(o.alpha - 0.9) < 0.02);
assert.ok(vwapStroke, 'found yellow VWAP stroke');
const moveTos = vwapStroke.path.filter((p) => p[0] === 'M').map((p) => p[1]);
assert.equal(moveTos.length, 3, `VWAP must start a fresh subpath at each of the 3 days, got ${moveTos.length}`);
assert.ok(Math.abs(moveTos[1] - r3.layout.slotToX(241)) < 1e-6, 'day 2 starts with moveTo at slot 241');
assert.ok(Math.abs(moveTos[2] - r3.layout.slotToX(482)) < 1e-6, 'day 3 starts with moveTo at slot 482');
assert.ok(ops.some((o) => o.op === 'fillText' && o.text === '3日分时 · 双击回1日'), 'multi-day top-right capsule rendered');

// Narrow 10D canvas (width=380 -> mainRect.w < 420 -> mainRect.w/10 < 42) auto-thins MM-DD labels to prevent overlap
paintIntradayCanvas(mockCv, tape10, { palette: pal, width: 380, height: 300 });
const mdTextsNarrow = ops.filter((o) => o.op === 'fillText' && /^\\d{2}-\\d{2}$/.test(o.text)).map((o) => o.text);
assert.ok(mdTextsNarrow.length <= 5 && mdTextsNarrow.includes('12-11'), `narrow 10D must thin MM-DD labels: ${JSON.stringify(mdTextsNarrow)}`);

// 5. Interactive createIntradayChart: wheel 1..10..1..subZoom, badge/dblclick reset, cost-line priority & multi-day drag step
const listeners = new Map();
mockCv.getBoundingClientRect = () => ({ left: 0, top: 0, width: 820, height: 420 });
mockCv.addEventListener = (ev, fn) => { if (!listeners.has(ev)) listeners.set(ev, new Set()); listeners.get(ev).add(fn); };
mockCv.removeEventListener = (ev, fn) => { listeners.get(ev)?.delete(fn); };
const fire = (ev, p) => { (listeners.get(ev) || []).forEach((fn) => fn(Object.assign({ preventDefault() {}, stopPropagation() {} }, p))); };
const fakeDoc = { createElement: () => mockCv, documentElement: { getAttribute: () => 'dark' }, defaultView: { getComputedStyle: () => ({ getPropertyValue: () => '' }) } };
const box = { ownerDocument: fakeDoc, appendChild(el) { el.parentNode = box; }, removeChild(el) { el.parentNode = null; } };
const store = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });

let costCalls = 0;
const stepped = [];
const dcChanges = [];
const chart = createIntradayChart(box, store, null, {
  onCostLinePointerDown: () => { costCalls += 1; return true; },
  onStepDay: (d) => { stepped.push(d); chart.setData(payload1D, { palette: pal, width: 820, height: 420, keepDayCount: true }); },
  onDayCountChange: (dc) => dcChanges.push(dc),
});
chart.setData(payload1D, { palette: pal, width: 820, height: 420 });
chart.setMultiTape(tape10);
assert.equal(chart.getDayCount(), 1);

// Wheel down 3 notches -> 4日分时
for (let i = 0; i < 3; i += 1) fire('wheel', { deltaY: 100, clientX: 400, clientY: 160 });
assert.equal(chart.getDayCount(), 4);
assert.deepEqual(dcChanges, [2, 3, 4]);

// Unzoomed horizontal drag right by 200px steps backward multiple trading days in one continuous gesture while keeping dayCount=4!
fire('pointerdown', { button: 0, pointerId: 1, clientX: 200, clientY: 180 });
fire('pointermove', { pointerId: 1, clientX: 310, clientY: 180 });
fire('pointermove', { pointerId: 1, clientX: 420, clientY: 180 });
fire('pointerup', { pointerId: 1, clientX: 420, clientY: 180 });
assert.ok(stepped.length >= 2 && stepped.every((d) => d === -1), `dragging right steps backward continuously: ${JSON.stringify(stepped)}`);
assert.equal(chart.getDayCount(), 4, 'day stepping preserves current dayCount');

// Dragging left steps forward (+1)
stepped.length = 0;
fire('pointerdown', { button: 0, pointerId: 2, clientX: 500, clientY: 180 });
fire('pointermove', { pointerId: 2, clientX: 360, clientY: 180 });
fire('pointerup', { pointerId: 2, clientX: 360, clientY: 180 });
assert.ok(stepped.length >= 1 && stepped.every((d) => d === 1), `dragging left steps forward: ${JSON.stringify(stepped)}`);

// Cost-line drag takes priority over day-step drag
chart.setDayCount(1);
chart.setExtraLines([{ kind: 'cost', id: 'cost:paper', price: 109.5, label: '成本' }]);
const cy = chart.yOfPrice(109.5);
stepped.length = 0;
fire('pointerdown', { button: 0, pointerId: 3, clientX: 300, clientY: cy });
assert.equal(costCalls, 1, 'cost line drag wins over horizontal day drag');
assert.equal(stepped.length, 0);

// Double-clicking main chart from 6日分时 resets straight back to 1日分时
chart.setDayCount(6);
assert.equal(chart.getDayCount(), 6);
fire('dblclick', { clientX: 320, clientY: 180 });
assert.equal(chart.getDayCount(), 1);
assert.equal(chart.getZoomView(), null);

// Clicking top-right capsule from 5日分时 also resets straight back to 1日分时
chart.setDayCount(5);
const lay5 = computeIntradayLayout(820, 420, { days: 5 });
fire('pointerdown', { button: 0, pointerId: 4, clientX: lay5.mainRect.x + lay5.mainRect.w - 30, clientY: lay5.mainRect.y + 14 });
assert.equal(chart.getDayCount(), 1);

chart.destroy();
assert.equal(listeners.get('wheel')?.size || 0, 0);
console.log('V7_INTRADAY_10D_CORE_OK');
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
    assert "V7_INTRADAY_10D_CORE_OK" in proc.stdout


def test_single_intraday_button_arrow_stepping_and_zero_hotkey_conflict_jsdom() -> None:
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
const dom = new JSDOM('<!doctype html><html><body><div id="mount"></div><input id="extIn" /></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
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
const {{ createKlineHost, createKlineKeyHandler }} = await import('./app/plugins/kline/frontend/v2/host.js?v=0.9.72');
const {{ defaultSlots }} = await import('./app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72');
const {{ createSimHotkeyController }} = await import('./app/web/shell_sim_hotkeys.js');

// =========================================================================
// 1. 纯净单一「分时」按钮：零 ▾ 下拉箭头，点击/右键绝不弹出 今日分时/5日分时 菜单
// =========================================================================
const st1 = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
st1.openStock({{ code: '600519.SH', name: '贵州茅台', period: 'd' }});
const chrome1 = createHostChrome(st1, null, {{
  doc: document, embedded: true, container: document.getElementById('mount'),
  onSelectPeriod: (p) => {{ st1.setPeriod(p); chrome1.syncAll(); }},
}});
chrome1.syncAll();
assert.equal(chrome1.els.intraBtn.textContent, '分时');
assert.equal(chrome1.els.intraBtn.querySelector('[data-act="intra-pop"]'), null, '严禁再出现分时下拉箭头 ▾');
assert.equal(chrome1.els.intraBtn.querySelector('.klv2-caret'), null);
assert.equal(chrome1.els.intraBtn.getAttribute('title'), '分时 (Space · 滚轮切1-10日/放大详情 · ←→切日期)');

chrome1.els.intraBtn.click();
assert.equal(st1.get().period, 't');
chrome1.els.intraBtn.click();
chrome1.els.intraBtn.dispatchEvent(new dom.window.MouseEvent('contextmenu', {{ bubbles: true, cancelable: true }}));
const pop = document.getElementById('klv2-popover');
assert.equal(Boolean(pop && !pop.hidden), false, '在分时下再次点击或右键分时按钮绝不弹出 1日/5日 菜单');
chrome1.destroy();

// =========================================================================
// 2. Host 双轨 1~10 日滚轮 + ArrowLeft/ArrowRight 保留 dayCount 跨日平移 + 切股重置
// =========================================================================
const slots = defaultSlots();
const calDates = [
  '20261124', '20261125', '20261126', '20261127', '20261130',
  '20261201', '20261202', '20261203', '20261204', '20261207',
  '20261208', '20261209', '20261210', '20261211',
];
const mkPts = (base) => slots.slice(0, 60).map((t, i) => ({{ t, close: base + i * 0.02, avg: base + i * 0.01, volume: 4000, amount: 400000 }}));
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

const multiCalls = [];
const fakeCache = {{
  abortScope() {{}}, invalidate() {{}}, invalidateLive() {{}}, prefetchNeighbors() {{}},
  getCandle: async (code) => ({{
    code, period: 'd',
    bars: calDates.map((d, i) => ({{ t: d, t8: d, o: 100 + i, h: 102 + i, l: 99 + i, c: 101 + i, v: 10000, amount: 1e6 }})),
  }}),
  getIntraday: async (code, opts) => {{
    const d = (opts && opts.date) || calDates[calDates.length - 1];
    const idx = Math.max(0, calDates.indexOf(d));
    return {{ ok: true, code, date: d, prev_close: 100 + idx, session: {{ slots }}, points: mkPts(100.5 + idx), auction: [] }};
  }},
  getIntradayMulti: async (code, days, opts) => {{
    multiCalls.push({{ code, days, end: (opts && opts.end) || '' }});
    const endD = (opts && opts.end) || calDates[calDates.length - 1];
    const pool = calDates.filter((d) => d <= endD).slice(-days);
    return {{
      ok: true, code, session: {{ slots }}, start: pool[0], end: pool[pool.length - 1],
      days: pool.map((d) => {{ const idx = calDates.indexOf(d); return {{ date: d, prev_close: 100 + idx, points: mkPts(100.5 + idx) }}; }}),
    }};
  }},
  getVolBaseline: async () => null, getTrades: async () => [], getXdxr: async () => [], getScore: async () => null, getQuote5: async () => null,
}};

// Mount background Sim Time-Machine hotkey controller (bubble phase on document, exact real-world architecture!)
let simStepCount = 0;
let replayActive = true;
dom.window.__v2SimShell = {{ isReplay: () => replayActive }};
const simHotkeys = createSimHotkeyController({{ win: dom.window, doc: document }});
simHotkeys.registerHandler(10, {{
  isActive: () => replayActive,
  step: () => {{ simStepCount += 1; }},
}});

const stHost = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
const hostMount = document.createElement('div');
document.body.appendChild(hostMount);
const host = createKlineHost(stHost, fakeCache, {{ doc: document, embedded: true, container: hostMount }});

// Legacy 't5' passed into open() normalizes period='t' + dayCount=5 while top bar stays '分时'
host.open({{ code: '600519.SH', name: '贵州茅台', period: 't5' }});
await new Promise((r) => setTimeout(r, 35));
assert.equal(stHost.get().period, 't');
assert.equal(host.getChrome().els.intraBtn.textContent, '分时');
assert.equal(host.getIntradayChart().getDayCount(), 5);
assert.equal(host.getChrome().els.footNote.textContent, '5日分时 · 2026-12-07 ~ 2026-12-11');
assert.ok(host.getChrome().els.intraHudLine1.textContent.includes('12-11 '), '多日分时 HUD 时间自动带 MM-DD 前缀');

// Wheel up 2 notches: 5D -> 4D -> 3D (start date shifts forward 12-07 -> 12-08 -> 12-09!)
const intraCv = host.getChrome().els.intradayPane.querySelector('canvas');
intraCv.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 800, height: 420 }});
intraCv.dispatchEvent(new dom.window.WheelEvent('wheel', {{ deltaY: -100, clientX: 400, clientY: 180, bubbles: true, cancelable: true }}));
intraCv.dispatchEvent(new dom.window.WheelEvent('wheel', {{ deltaY: -100, clientX: 400, clientY: 180, bubbles: true, cancelable: true }}));
assert.equal(host.getIntradayChart().getDayCount(), 3);
assert.equal(host.getChrome().els.footNote.textContent, '3日分时 · 2026-12-09 ~ 2026-12-11');

// Press ArrowLeft in 3日分时: shifts 3-day window to 2026-12-08 ~ 2026-12-10 AND blocks simHotkeys!
const fireDocKey = (key, target) => {{
  const ev = new dom.window.KeyboardEvent('keydown', {{ key, bubbles: true, cancelable: true }});
  (target || document.body).dispatchEvent(ev);
  return ev;
}};
const evLeft1 = fireDocKey('ArrowLeft');
await new Promise((r) => setTimeout(r, 25));
assert.equal(evLeft1.defaultPrevented, true);
assert.equal(stHost.get().intradayDate, '20261210');
assert.equal(host.getIntradayChart().getDayCount(), 3, 'ArrowLeft 跨日平移保留当前 dayCount=3');
assert.equal(host.getChrome().els.footNote.textContent, '3日分时 · 2026-12-08 ~ 2026-12-10');

// Press ArrowRight in 3日分时 during replay: steps back to 20261211 (intradayDate: null) AND defaultPrevented=true blocks simHotkeys (+1m MUST NOT fire!)
const evRight1 = fireDocKey('ArrowRight');
await new Promise((r) => setTimeout(r, 25));
assert.equal(evRight1.defaultPrevented, true, '分时下 ArrowRight 必须 preventDefault 阻断时光机背景误步进');
assert.equal(stHost.get().intradayDate, null, '回到最新交易日自动恢复 intradayDate=null 实时态');
assert.equal(simStepCount, 0, '看分时按 ArrowRight 绝不能误触发背景时光机步进');
// Pressing ArrowRight again at right boundary STILL blocks background simHotkeys while in intraday!
const evRightAtEnd = fireDocKey('ArrowRight');
assert.equal(evRightAtEnd.defaultPrevented, true);
assert.equal(simStepCount, 0);

// Switch to Daily K-line ('d'): ArrowRight is NO LONGER intercepted by kline -> background simHotkeys steps +1 normally!
stHost.setPeriod('d');
await new Promise((r) => setTimeout(r, 20));
const evRightOnDaily = fireDocKey('ArrowRight');
assert.equal(simStepCount, 1, '切回日 K 线后时光机 ArrowRight 步进完好如初');

// Switch back to intraday ('t'), verify input focus & compare mode do NOT intercept ArrowLeft/ArrowRight
stHost.setPeriod('t');
await new Promise((r) => setTimeout(r, 20));
const extIn = document.getElementById('extIn');
extIn.focus();
const evInInput = fireDocKey('ArrowLeft', extIn);
assert.equal(evInInput.defaultPrevented, false, '输入框焦点下绝不拦截左右方向键');
assert.equal(stHost.get().intradayDate, null);
extIn.blur();

stHost.setViewMode('compare');
await new Promise((r) => setTimeout(r, 20));
const evInCmp = fireDocKey('ArrowLeft');
assert.equal(stHost.get().intradayDate, null, '多股并列模式下不误触发分时切日');
stHost.setViewMode('single');
await new Promise((r) => setTimeout(r, 20));

// Stock switch resets dayCount back to 1
assert.equal(host.getIntradayChart().getDayCount(), 3);
stHost.switchStock('000001.SZ', '平安银行');
await new Promise((r) => setTimeout(r, 30));
assert.equal(host.getIntradayChart().getDayCount(), 1, '切换股票自动重置 dayCount = 1');

// =========================================================================
// 3. 模拟道场保护：keyPolicy.onArrowRight 最高优先 + customDrawer 模式不请求 multi / 不抢左右键
// =========================================================================
let dojoStepCalls = 0;
multiCalls.length = 0;
const dojoStore = createKlineStore({{ storage: {{ getItem: () => null, setItem: () => {{}} }}, remoteSync: false }});
const dojoMount = document.createElement('div');
document.body.appendChild(dojoMount);
const dojoHost = createKlineHost(dojoStore, fakeCache, {{
  doc: document, embedded: true, container: dojoMount,
  customDrawer: {{ width: 300, mount: () => ({{ update() {{}}, unmount() {{}} }}) }},
  keyPolicy: {{ isActive: () => true, disableSpace: true, onArrowRight: () => {{ dojoStepCalls += 1; }} }},
}});
dojoHost.open({{ code: '600519.SH', name: '贵州茅台', period: 't' }});
await new Promise((r) => setTimeout(r, 30));
assert.equal(multiCalls.length, 0, '模拟道场 customDrawer 分时训练严禁请求 intraday_multi');

// Disable main host temporarily so only dojoHost receives document keydown
host.close();
fireDocKey('ArrowRight');
assert.equal(dojoStepCalls, 1, '道场 keyPolicy.onArrowRight 最高优先步进下一分钟，绝不被切日抢占');
assert.equal(dojoStore.get().intradayDate, null);
const evDojoLeft = fireDocKey('ArrowLeft');
assert.equal(evDojoLeft.defaultPrevented, false, '道场模式下不启用 ArrowLeft 切历史日');
assert.equal(dojoStore.get().intradayDate, null);

// Floating menu open protection in createKlineKeyHandler
let floatStepCalls = 0;
const kh = createKlineKeyHandler({{
  store: (() => {{ const s = createKlineStore({{ storage: null, remoteSync: false }}); s.openStock({{ code: '600519.SH', period: 't' }}); return s; }})(),
  chrome: {{ isSearchOpen: () => true, isMinutePopOpen: () => false }},
  overlays: {{ isMenuOpen: () => false }}, indPanel: {{ isOpen: () => false }},
  compareView: {{ isPopoverOpen: () => false }}, addons: {{ isPopoverOpen: () => false }},
  overlayDrag: {{ isActive: () => false }},
  stepIntradayDay: () => {{ floatStepCalls += 1; }},
}});
let floatPrevented = false;
kh({{ key: 'ArrowLeft', ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, target: null, preventDefault() {{ floatPrevented = true; }}, stopImmediatePropagation() {{}} }});
assert.equal(floatPrevented, false);
assert.equal(floatStepCalls, 0, '搜股/菜单/浮层打开时绝不拦截左右方向键');

dojoHost.destroy();
host.destroy();
simHotkeys.destroy();
console.log('V7_SINGLE_BTN_AND_HOTKEY_ZERO_CONFLICT_OK');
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
    assert "V7_SINGLE_BTN_AND_HOTKEY_ZERO_CONFLICT_OK" in proc.stdout