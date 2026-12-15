# -*- coding: utf-8 -*-
"""分时图与 K 线图（日K/周K/分钟K）买卖点小圆点精确坐标 (时间X, 价格Y) 单测与静态守门。"""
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


def _run_node(script: str) -> str:
    node = _node_bin()
    if not node:
        pytest.skip("node unavailable")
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
    return proc.stdout or ""


def test_trade_markers_static_contracts_and_syntax() -> None:
    ver = str(json.loads(_read(PLUGIN / "plugin.json"))["version"])
    limits = {
        "overlay_lines.js": 600,
        "primitives.js": 540,
        "chart_intraday.js": 550,
        "chart_candle.js": 600,
    }
    edge_re = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+\.js)(\?v=([^'"]*))?['"]""")
    node = _node_bin()
    for name, cap in limits.items():
        fpath = V2_DIR / name
        src = _read(fpath)
        assert len(src.splitlines()) <= cap, f"{name} 超出行数红线 ({cap})"
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src), f"{name} 含裸 hex"
        assert not re.findall(r"rgba?\([^)]*\)|hsla?\([^)]*\)", src), f"{name} 含裸 rgb/rgba/hsl"
        for sub in CUTOVER_BANNED:
            assert sub not in src, f"{name} 命中禁写词 {sub}"
        for m in edge_re.finditer(src):
            assert m.group(3) == ver, f"{name} 相对 import 缺 ?v={ver}: {m.group(0)}"
        if node:
            chk = subprocess.run([node, "--check", str(fpath)], capture_output=True, text=True, timeout=15)
            assert chk.returncode == 0, f"node --check 失败 {name}:\n{chk.stderr}"


def test_intraday_trade_dots_exact_xy_sensitivity_and_multi_trade_node() -> None:
    script = """
import assert from 'node:assert/strict';
import { readPalette } from './app/plugins/kline/frontend/v2/theme.js?v=0.9.72';
import { defaultSlots } from './app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72';
import { paintIntradayCanvas } from './app/plugins/kline/frontend/v2/chart_intraday.js?v=0.9.72';
import { resolveIntradayTradeMarkers, tradeDate8, tradeHHMM, tradePrice } from './app/plugins/kline/frontend/v2/overlay_lines.js?v=0.9.72';

function makePalette(mode) {
  const vars = {
    '--up': mode === 'light' ? 'darkred' : 'crimson',
    '--down': mode === 'light' ? 'darkgreen' : 'seagreen',
    '--accent': 'royalblue', '--warn': 'gold', '--danger': 'tomato',
    '--fg': mode === 'light' ? 'darkslategray' : 'white',
    '--fg-strong': mode === 'light' ? 'black' : 'snow',
    '--dim': 'gray', '--bg': mode === 'light' ? 'whitesmoke' : 'midnightblue',
    '--card': mode === 'light' ? 'ivory' : 'dimgray', '--card2': 'darkgray',
    '--line': 'slategray', '--line-soft': 'lightgray',
  };
  return readPalette({
    documentElement: { getAttribute: (k) => (k === 'data-theme' ? mode : '') },
    defaultView: { getComputedStyle: () => ({ getPropertyValue: (n) => vars[n] || '' }) },
  });
}

function makeRecorderCanvas(w, h) {
  const ops = [];
  const stack = [];
  let st = { globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, lineDash: [] };
  let curPath = [];
  let lastArc = null;
  const ctx = {
    get globalAlpha() { return st.globalAlpha; }, set globalAlpha(v) { st.globalAlpha = Number(v); },
    get fillStyle() { return st.fillStyle; }, set fillStyle(v) { st.fillStyle = v; },
    get strokeStyle() { return st.strokeStyle; }, set strokeStyle(v) { st.strokeStyle = v; },
    get lineWidth() { return st.lineWidth; }, set lineWidth(v) { st.lineWidth = v; },
    font: '10px sans-serif', textAlign: 'left', textBaseline: 'alphabetic', lineJoin: 'miter', lineCap: 'butt',
    save() { stack.push(Object.assign({}, st)); },
    restore() { assert.ok(stack.length > 0, 'restore underflow'); st = stack.pop(); },
    setTransform() {}, clearRect() { ops.length = 0; curPath = []; lastArc = null; },
    beginPath() { curPath = []; lastArc = null; },
    closePath() {},
    moveTo(x, y) { curPath.push(['M', x, y]); },
    lineTo(x, y) { curPath.push(['L', x, y]); },
    quadraticCurveTo(cpx, cpy, x, y) { curPath.push(['Q', cpx, cpy, x, y]); },
    rect(x, y, rw, rh) { curPath.push(['R', x, y, rw, rh]); },
    clip() {},
    arc(x, y, r, a0, a1) { lastArc = { x, y, r, a0, a1 }; ops.push({ op: 'arc', x, y, r }); },
    fill() { ops.push({ op: 'fill', style: st.fillStyle, alpha: st.globalAlpha, arc: lastArc ? Object.assign({}, lastArc) : null }); },
    stroke() { ops.push({ op: 'stroke', style: st.strokeStyle, alpha: st.globalAlpha, width: st.lineWidth, dash: st.lineDash.slice(), arc: lastArc ? Object.assign({}, lastArc) : null, path: curPath.slice() }); },
    fillRect() {}, strokeRect() {},
    fillText(text, x, y) { ops.push({ op: 'fillText', text: String(text), x, y, style: st.fillStyle, alpha: st.globalAlpha }); },
    measureText(text) { return { width: String(text).length * 6 }; },
    setLineDash(arr) { st.lineDash = Array.isArray(arr) ? arr.slice() : []; },
  };
  return { width: w, height: h, clientWidth: w, clientHeight: h, getContext: () => ctx, ops, stackDepth: () => stack.length, finalAlpha: () => st.globalAlpha };
}

// 0. Pure parser guards (8-digit date never misparsed as HH:MM)
assert.equal(tradeDate8({ date: '2026-12-04', t: '11:07:22' }), '20261204');
assert.equal(tradeHHMM({ t: '2026-12-04 11:07:22' }), '11:07');
assert.equal(tradeHHMM({ t: '20261204' }), '');
assert.equal(tradeHHMM({ matched_bar: '2026-12-04 09:35:00' }), '09:35');
assert.equal(tradePrice({ filled_price: 141.36 }), 141.36);

const slots = defaultSlots();
const payload = {
  date: '20261204', prev_close: 138.02, session: { slots },
  points: slots.slice(0, 210).map((t, i) => ({
    t, close: +(138.02 + Math.sin(i / 25) * 6.5).toFixed(2),
    avg: +(138.02 + Math.sin(i / 45) * 2.5).toFixed(2),
    volume: 5000, amount: 680000,
  })),
  auction: [{ t: '09:25:00', price: 145.5, matched: 1200, unmatched: 0 }],
};

// 1. Exact (x(time), y(price)) dots + contrast rings + leader lines + badges on dark & light themes
for (const mode of ['dark', 'light']) {
  const pal = makePalette(mode);
  const cv = makeRecorderCanvas(920, 440);
  const trades = [
    { date: '20261204', t: '10:31', price: 136.84, side: 'BUY', mode: 'paper' },
    { date: '2026-12-04', t: '2026-12-04 11:07:15', filled_price: 141.36, side: 'BUY', mode: 'paper' },
    { date: '20261204', t: '14:20', price: 139.50, side: 'SELL', mode: 'real' },
  ];
  const res = paintIntradayCanvas(cv, payload, { palette: pal, width: 920, height: 440, dpr: 1, trades });
  assert.equal(cv.stackDepth(), 0);
  assert.equal(cv.finalAlpha(), 1);
  const lay = res.layout;
  const ringCol = pal.isDark ? pal.fgStrong : pal.card;

  const solidDots = cv.ops.filter((o) => o.op === 'fill' && o.arc && o.arc.r >= 3.0 && o.arc.r <= 4.5 && o.alpha === 1);
  const ringStrokes = cv.ops.filter((o) => o.op === 'stroke' && o.arc && o.arc.r >= 3.0 && o.arc.r <= 4.5 && o.style === ringCol);
  const halos = cv.ops.filter((o) => o.op === 'fill' && o.arc && o.arc.r > 5.0 && o.alpha < 0.4);
  assert.equal(solidDots.length, 3, `${mode}: must draw 3 solid trade dots`);
  assert.equal(ringStrokes.length, 3, `${mode}: must draw 3 contrast outline rings`);
  assert.equal(halos.length, 3, `${mode}: must draw 3 soft halos`);

  const expected = [
    { slot: slots.indexOf('10:31'), price: 136.84, col: pal.up, txt: 'B' },
    { slot: slots.indexOf('11:07'), price: 141.36, col: pal.up, txt: 'B' },
    { slot: slots.indexOf('14:20'), price: 139.50, col: pal.down, txt: 'S' },
  ];
  expected.forEach((exp, i) => {
    const ex = lay.slotToX(exp.slot), ey = lay.priceToY(exp.price);
    const dot = solidDots.find((d) => Math.abs(d.arc.x - ex) < 1e-6 && Math.abs(d.arc.y - ey) < 1e-6);
    assert.ok(dot, `${mode}: dot #${i} missing at exact (${ex}, ${ey})`);
    assert.equal(dot.style, exp.col, `${mode}: dot #${i} must use theme semantic color`);
    const ring = ringStrokes.find((r) => Math.abs(r.arc.x - ex) < 1e-6 && Math.abs(r.arc.y - ey) < 1e-6);
    assert.ok(ring, `${mode}: ring #${i} missing at exact (${ex}, ${ey})`);
    const leader = cv.ops.find((o) => o.op === 'stroke' && !o.arc && o.dash.length === 2 && o.path.length === 2
      && o.path[0][0] === 'M' && Math.abs(o.path[0][1] - ex) < 1e-6 && Math.abs(o.path[0][2] - ey) < 1e-6);
    assert.ok(leader, `${mode}: leader line #${i} must anchor directly to dot (${ex}, ${ey})`);
  });
  const badges = cv.ops.filter((o) => o.op === 'fillText' && (o.text === 'B' || o.text === 'S'));
  assert.equal(badges.length, 3);
  badges.forEach((bg) => {
    solidDots.forEach((dt) => {
      assert.ok(Math.hypot(bg.x - dt.arc.x, bg.y - dt.arc.y) >= 12, 'badge must never cover trade dot');
    });
  });
}

// 2. Price sensitivity: changing price moves arc dot Y exactly, X stays invariant
const palD = makePalette('dark');
const cvA = makeRecorderCanvas(920, 440);
const resA = paintIntradayCanvas(cvA, payload, { palette: palD, width: 920, height: 440, dpr: 1, trades: [{ date: '20261204', t: '10:31', price: 136.84, side: 'BUY', mode: 'paper' }] });
const dotA = cvA.ops.find((o) => o.op === 'fill' && o.arc && o.arc.r >= 3.0 && o.arc.r <= 4.5 && o.alpha === 1).arc;

const cvB = makeRecorderCanvas(920, 440);
const resB = paintIntradayCanvas(cvB, payload, { palette: palD, width: 920, height: 440, dpr: 1, trades: [{ date: '20261204', t: '10:31', price: 141.36, side: 'BUY', mode: 'paper' }] });
const dotB = cvB.ops.find((o) => o.op === 'fill' && o.arc && o.arc.r >= 3.0 && o.arc.r <= 4.5 && o.alpha === 1).arc;

assert.ok(Math.abs(dotA.x - dotB.x) < 1e-6, 'same time must preserve exact dot X');
assert.ok(dotB.y < dotA.y, 'higher trade price must move dot upward (smaller canvas Y)');
assert.ok(Math.abs(dotA.y - resA.layout.priceToY(136.84)) < 1e-6);
assert.ok(Math.abs(dotB.y - resB.layout.priceToY(141.36)) < 1e-6);

// 3. Time sensitivity: changing time moves arc dot X exactly, Y stays invariant
const cvC = makeRecorderCanvas(920, 440);
const resC = paintIntradayCanvas(cvC, payload, { palette: palD, width: 920, height: 440, dpr: 1, trades: [{ date: '20261204', t: '11:07', price: 136.84, side: 'BUY', mode: 'paper' }] });
const dotC = cvC.ops.find((o) => o.op === 'fill' && o.arc && o.arc.r >= 3.0 && o.arc.r <= 4.5 && o.alpha === 1).arc;

assert.ok(Math.abs(dotC.y - dotA.y) < 1e-6, 'same price must preserve exact dot Y');
assert.ok(dotC.x > dotA.x, 'later time must move dot rightward (larger canvas X)');
assert.ok(Math.abs(dotC.x - resC.layout.slotToX(slots.indexOf('11:07'))) < 1e-6);

// 4. Same-minute multiple trades at different prices: ZERO dropped dots & non-overlapping badges
const cvM = makeRecorderCanvas(920, 440);
const sameMinTrades = [
  { date: '20261204', t: '10:31', price: 135.20, side: 'BUY', mode: 'paper' },
  { date: '20261204', t: '10:31', price: 138.00, side: 'SELL', mode: 'paper' },
  { date: '20261204', t: '10:31', price: 141.50, side: 'BUY', mode: 'real' },
];
const resM = paintIntradayCanvas(cvM, payload, { palette: palD, width: 920, height: 440, dpr: 1, trades: sameMinTrades });
const dotsM = cvM.ops.filter((o) => o.op === 'fill' && o.arc && o.arc.r >= 3.0 && o.arc.r <= 4.5 && o.alpha === 1);
assert.equal(dotsM.length, 3, 'same-minute multi-price trades must render all 3 dots');
const sx61 = resM.layout.slotToX(slots.indexOf('10:31'));
sameMinTrades.forEach((tr) => {
  const ey = resM.layout.priceToY(tr.price);
  assert.ok(dotsM.some((d) => Math.abs(d.arc.x - sx61) < 1e-6 && Math.abs(d.arc.y - ey) < 1e-6), `missing same-minute dot @ ${tr.price}`);
});
const badgesM = cvM.ops.filter((o) => o.op === 'fillText' && (o.text === 'B' || o.text === 'S'));
assert.equal(badgesM.length, 3);
for (let i = 0; i < badgesM.length; i += 1) {
  for (let j = i + 1; j < badgesM.length; j += 1) {
    assert.ok(Math.abs(badgesM[i].x - badgesM[j].x) >= 16 || Math.abs(badgesM[i].y - badgesM[j].y) >= 14, 'same-minute badges must not overlap');
  }
}

// 5. Zoomed intraday view clips out-of-window trades and maps in-window trades to zoomed X/Y
const cvZ = makeRecorderCanvas(920, 440);
const resZ = paintIntradayCanvas(cvZ, payload, {
  palette: palD, width: 920, height: 440, dpr: 1, zoomView: { start: 50, end: 110 },
  trades: [
    { date: '20261204', t: '09:40', price: 138.0, side: 'BUY', mode: 'paper' },
    { date: '20261204', t: '10:31', price: 136.84, side: 'BUY', mode: 'paper' },
  ],
});
const resolvedZ = resolveIntradayTradeMarkers([
  { date: '20261204', t: '09:40', price: 138.0, side: 'BUY', mode: 'paper' },
  { date: '20261204', t: '10:31', price: 136.84, side: 'BUY', mode: 'paper' },
], resZ.layout, resZ.series);
assert.equal(resolvedZ.length, 1);
assert.ok(Math.abs(resolvedZ[0].dotX - resZ.layout.slotToX(slots.indexOf('10:31'))) < 1e-6);
assert.ok(Math.abs(resolvedZ[0].dotY - resZ.layout.priceToY(136.84)) < 1e-6);

console.log('INTRADAY_TRADE_DOTS_OK');
""".strip()
    assert "INTRADAY_TRADE_DOTS_OK" in _run_node(script)


def test_candle_trade_dots_daily_weekly_minute_and_chart_integration_node() -> None:
    script = """
import assert from 'node:assert/strict';
import { readPalette } from './app/plugins/kline/frontend/v2/theme.js?v=0.9.72';
import { toKLineData } from './app/plugins/kline/frontend/v2/indicators_calc.js?v=0.9.72';
import { resolveCandleTradeMarkers } from './app/plugins/kline/frontend/v2/overlay_lines.js?v=0.9.72';
import { createBsFramePrimitive } from './app/plugins/kline/frontend/v2/primitives.js?v=0.9.72';
import { createCandleChart } from './app/plugins/kline/frontend/v2/chart_candle.js?v=0.9.72';

function makePalette(mode) {
  const vars = {
    '--up': 'crimson', '--down': 'seagreen', '--accent': 'royalblue', '--warn': 'gold',
    '--fg': 'white', '--fg-strong': 'snow', '--dim': 'gray', '--bg': 'midnightblue',
    '--card': 'dimgray', '--card2': 'darkgray', '--line': 'slategray', '--line-soft': 'lightgray',
  };
  return readPalette({
    documentElement: { getAttribute: (k) => (k === 'data-theme' ? mode : '') },
    defaultView: { getComputedStyle: () => ({ getPropertyValue: (n) => vars[n] || '' }) },
  });
}

function makeRecorderTarget(wCss, hCss, hr = 2, vr = 2) {
  const ops = [];
  const stack = [];
  let st = { globalAlpha: 1, fillStyle: '', strokeStyle: '', lineWidth: 1, lineDash: [] };
  let curPath = [];
  let lastArc = null;
  const ctx = {
    get globalAlpha() { return st.globalAlpha; }, set globalAlpha(v) { st.globalAlpha = Number(v); },
    get fillStyle() { return st.fillStyle; }, set fillStyle(v) { st.fillStyle = v; },
    get strokeStyle() { return st.strokeStyle; }, set strokeStyle(v) { st.strokeStyle = v; },
    get lineWidth() { return st.lineWidth; }, set lineWidth(v) { st.lineWidth = v; },
    font: '10px sans-serif', textAlign: 'left', textBaseline: 'alphabetic',
    save() { stack.push(Object.assign({}, st)); },
    restore() { assert.ok(stack.length > 0, 'restore underflow'); st = stack.pop(); },
    beginPath() { curPath = []; lastArc = null; }, closePath() {},
    moveTo(x, y) { curPath.push(['M', x, y]); }, lineTo(x, y) { curPath.push(['L', x, y]); },
    quadraticCurveTo(cpx, cpy, x, y) { curPath.push(['Q', cpx, cpy, x, y]); },
    arc(x, y, r) { lastArc = { x, y, r }; ops.push({ op: 'arc', x, y, r }); },
    fill() { ops.push({ op: 'fill', style: st.fillStyle, alpha: st.globalAlpha, arc: lastArc ? Object.assign({}, lastArc) : null }); },
    stroke() { ops.push({ op: 'stroke', style: st.strokeStyle, alpha: st.globalAlpha, width: st.lineWidth, dash: st.lineDash.slice(), arc: lastArc ? Object.assign({}, lastArc) : null, path: curPath.slice() }); },
    fillText(text, x, y) { ops.push({ op: 'fillText', text: String(text), x, y, style: st.fillStyle }); },
    setLineDash(arr) { st.lineDash = Array.isArray(arr) ? arr.slice() : []; },
  };
  const target = {
    useBitmapCoordinateSpace(fn) {
      ops.length = 0;
      fn({ context: ctx, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize: { width: wCss * hr, height: hCss * vr } });
    },
  };
  return { target, ops, stackDepth: () => stack.length, finalAlpha: () => st.globalAlpha };
}

const pal = makePalette('dark');

// 1. Daily K-line: exact (barX, priceToCoordinate(fillPrice)) + HiDPI hr=2, vr=2 + price/date sensitivity
const dailyBars = toKLineData([
  { t: '20261202', o: 132, h: 138, l: 131, c: 136, v: 10000 },
  { t: '20261203', o: 136, h: 141, l: 134, c: 138, v: 12000 },
  { t: '20261204', o: 138, h: 145, l: 133, c: 140, v: 15000 },
]);
const barsByTime = Object.fromEntries(dailyBars.map((b) => [b.time, b]));
const timeX = new Map(dailyBars.map((b, i) => [b.time, 120 + i * 90]));
const priceY = (p) => 340 - (p - 125) * 12; // 135 -> 220, 140 -> 160, 145 -> 100
const mockChart = {
  timeScale: () => ({ timeToCoordinate: (t) => (timeX.has(t) ? timeX.get(t) : null) }),
  panes: () => [{ getHeight: () => 360 }],
};
const mockSeries = { priceToCoordinate: priceY };

const prim = createBsFramePrimitive({ palette: pal, enabled: true });
assert.equal(prim.paneViews()[0].zOrder(), 'top', 'trade dot primitive must draw on top zOrder above candles');
prim.attached({ chart: mockChart, series: mockSeries, requestUpdate: () => {} });

// Price sensitivity on same candle: 135.20 vs 141.80 -> exact Y shift inside bar, NOT stuck to bar.low/high
const rec1 = makeRecorderTarget(600, 360, 2, 2);
prim.update({ markers: resolveCandleTradeMarkers([{ date: '20261204', t: '10:31', price: 135.20, side: 'BUY', mode: 'paper' }], dailyBars, 'd'), barsByTime });
prim.paneViews()[0].renderer().draw(rec1.target);
assert.equal(rec1.stackDepth(), 0);
assert.equal(rec1.finalAlpha(), 1);
const dotP1 = rec1.ops.find((o) => o.op === 'fill' && o.arc && o.arc.r >= 6 && o.arc.r <= 9 && o.alpha === 1);
assert.ok(dotP1, 'must render solid trade dot in HiDPI bitmap space');
assert.equal(dotP1.style, pal.up);
assert.ok(Math.abs(dotP1.arc.x - timeX.get(dailyBars[2].time) * 2) < 1e-6);
assert.ok(Math.abs(dotP1.arc.y - priceY(135.20) * 2) < 1e-6);
assert.ok(Math.abs(dotP1.arc.y - priceY(dailyBars[2].low) * 2) > 10, 'dot Y must map real fillPrice, not bar.low');

const rec2 = makeRecorderTarget(600, 360, 2, 2);
prim.update({ markers: resolveCandleTradeMarkers([{ date: '20261204', t: '11:07', price: 141.80, side: 'BUY', mode: 'paper' }], dailyBars, 'd'), barsByTime });
prim.paneViews()[0].renderer().draw(rec2.target);
const dotP2 = rec2.ops.find((o) => o.op === 'fill' && o.arc && o.arc.r >= 6 && o.arc.r <= 9 && o.alpha === 1);
assert.ok(Math.abs(dotP2.arc.x - dotP1.arc.x) < 1e-6, 'same date must keep exact X');
assert.ok(dotP2.arc.y < dotP1.arc.y, 'higher fillPrice moves candle dot upward');
assert.ok(Math.abs(dotP2.arc.y - priceY(141.80) * 2) < 1e-6);

// Date sensitivity at same price: 20261203 -> 20261204 shifts X precisely, Y stays fixed
const rec3 = makeRecorderTarget(600, 360, 2, 2);
prim.update({ markers: resolveCandleTradeMarkers([{ date: '20261203', t: '10:31', price: 135.20, side: 'SELL', mode: 'real' }], dailyBars, 'd'), barsByTime });
prim.paneViews()[0].renderer().draw(rec3.target);
const dotD1 = rec3.ops.find((o) => o.op === 'fill' && o.arc && o.arc.r >= 6 && o.arc.r <= 9 && o.alpha === 1);
assert.equal(dotD1.style, pal.down, 'SELL dot must use pal.down');
assert.ok(Math.abs(dotD1.arc.x - timeX.get(dailyBars[1].time) * 2) < 1e-6);
assert.ok(Math.abs(dotD1.arc.y - dotP1.arc.y) < 1e-6, 'same fillPrice across dates must keep exact Y');

// 2. Same-day multiple trades at different prices -> all 3 dots drawn at exact 3 Y levels, non-overlapping badges
const recMulti = makeRecorderTarget(600, 360, 1, 1);
const sameDayTrades = [
  { date: '20261204', t: '10:31', price: 135.00, side: 'BUY', mode: 'paper' },
  { date: '20261204', t: '11:07', price: 138.50, side: 'BUY', mode: 'paper' },
  { date: '20261204', t: '14:25', price: 142.00, side: 'SELL', mode: 'real' },
];
prim.update({ markers: resolveCandleTradeMarkers(sameDayTrades, dailyBars, 'd'), barsByTime });
prim.paneViews()[0].renderer().draw(recMulti.target);
const dotsMulti = recMulti.ops.filter((o) => o.op === 'fill' && o.arc && o.arc.r >= 3 && o.arc.r <= 4.5 && o.alpha === 1);
const ringsMulti = recMulti.ops.filter((o) => o.op === 'stroke' && o.arc && o.arc.r >= 3 && o.arc.r <= 4.5 && o.style === pal.fgStrong);
assert.equal(dotsMulti.length, 3, 'all 3 same-day trades must render their own dot');
assert.equal(ringsMulti.length, 3, 'all 3 dots must render contrast rings');
const xDay = timeX.get(dailyBars[2].time);
sameDayTrades.forEach((tr) => {
  const ey = priceY(tr.price);
  assert.ok(dotsMulti.some((d) => Math.abs(d.arc.x - xDay) < 1e-6 && Math.abs(d.arc.y - ey) < 1e-6), `missing candle dot @ ${tr.price}`);
});
const badgesMulti = recMulti.ops.filter((o) => o.op === 'fillText' && (o.text === 'B' || o.text === 'S'));
assert.equal(badgesMulti.length, 3);
for (let i = 0; i < badgesMulti.length; i += 1) {
  dotsMulti.forEach((dt) => assert.ok(Math.hypot(badgesMulti[i].x - dt.arc.x, badgesMulti[i].y - dt.arc.y) >= 12, 'badge must not cover any candle dot'));
  for (let j = i + 1; j < badgesMulti.length; j += 1) {
    assert.ok(Math.abs(badgesMulti[i].x - badgesMulti[j].x) >= 16 || Math.abs(badgesMulti[i].y - badgesMulti[j].y) >= 14, 'same-day candle badges must not overlap');
  }
}

// Out-of-viewport price cleanly skipped; missing price falls back cleanly to bar.close
const recEdge = makeRecorderTarget(600, 360, 1, 1);
prim.update({
  markers: resolveCandleTradeMarkers([
    { date: '20261204', price: 999.0, side: 'BUY', mode: 'paper' },
    { date: '20261204', side: 'BUY', mode: 'paper' },
  ], dailyBars, 'd'),
  barsByTime,
});
prim.paneViews()[0].renderer().draw(recEdge.target);
const dotsEdge = recEdge.ops.filter((o) => o.op === 'fill' && o.arc && o.arc.r >= 3 && o.arc.r <= 4.5 && o.alpha === 1);
assert.equal(dotsEdge.length, 1, 'out-of-viewport price skipped while no-price fallback renders at bar.close');
assert.ok(Math.abs(dotsEdge[0].arc.y - priceY(dailyBars[2].close)) < 1e-6);

// 3. Weekly K-line: mid-week Tuesday trade matches Friday weekly bar
const weekBars = toKLineData([
  { t: '20261127', o: 130, h: 136, l: 129, c: 135, v: 50000 },
  { t: '20261204', o: 135, h: 145, l: 133, c: 140, v: 60000 },
]);
const weekMarkers = resolveCandleTradeMarkers([{ date: '20261201', price: 137.50, side: 'BUY', mode: 'paper' }], weekBars, 'w');
assert.equal(weekMarkers.length, 1);
assert.equal(weekMarkers[0].time, weekBars[1].time, 'Tuesday 20261201 must map to Friday 20261204 weekly bar');
assert.equal(weekMarkers[0].price, 137.50);

// 4. Minute K-line (TDX close-aligned m5 & open-aligned m5): same-day different minutes map to distinct minute bars!
const m5CloseAligned = toKLineData([
  { t: '20261204 09:35', o: 138, h: 139, l: 137, c: 138.5, v: 1000 },
  { t: '20261204 10:30', o: 137, h: 137.5, l: 136.5, c: 137, v: 1000 },
  { t: '20261204 10:35', o: 137, h: 137.4, l: 136.4, c: 136.9, v: 1000 },
  { t: '20261204 11:05', o: 140, h: 141, l: 139.5, c: 140.8, v: 1000 },
  { t: '20261204 11:10', o: 140.8, h: 142, l: 140.5, c: 141.5, v: 1000 },
]);
const m5Markers = resolveCandleTradeMarkers([
  { date: '20261204', t: '10:31', price: 136.84, side: 'BUY', mode: 'paper' },
  { date: '20261204', t: '11:07', price: 141.36, side: 'SELL', mode: 'paper' },
], m5CloseAligned, 'm5');
assert.equal(m5Markers.length, 2);
assert.equal(m5Markers[0].time, m5CloseAligned[2].time, '10:31 maps to 10:35 close-aligned m5 bar');
assert.equal(m5Markers[1].time, m5CloseAligned[4].time, '11:07 maps to 11:10 close-aligned m5 bar');
assert.notEqual(m5Markers[0].time, m5Markers[1].time, 'two distinct minute trades must not collapse onto same bar');

const m5OpenAligned = toKLineData([
  { t: '20261204 09:30', o: 138, h: 139, l: 137, c: 138.5, v: 1000 },
  { t: '20261204 10:30', o: 137, h: 137.4, l: 136.4, c: 136.9, v: 1000 },
  { t: '20261204 10:35', o: 137, h: 137.5, l: 136.5, c: 137, v: 1000 },
  { t: '20261204 11:05', o: 140.8, h: 142, l: 140.5, c: 141.5, v: 1000 },
  { t: '20261204 11:10', o: 141.5, h: 142, l: 141, c: 141.6, v: 1000 },
]);
const m5OpenMarkers = resolveCandleTradeMarkers([
  { date: '20261204', t: '10:31', price: 136.84, side: 'BUY', mode: 'paper' },
  { date: '20261204', t: '11:07', price: 141.36, side: 'SELL', mode: 'paper' },
], m5OpenAligned, 'm5');
assert.equal(m5OpenMarkers[0].time, m5OpenAligned[1].time, '10:31 maps to 10:30 open-aligned m5 bar');
assert.equal(m5OpenMarkers[1].time, m5OpenAligned[3].time, '11:07 maps to 11:05 open-aligned m5 bar');

// 5. Full createCandleChart end-to-end integration on minute K-line
const prevWin = globalThis.window;
try {
  let candleSeries = null;
  const barXMap = new Map();
  const fakeLC = {
    CandlestickSeries: 'C', LineSeries: 'L', HistogramSeries: 'H',
    CrosshairMode: { Normal: 0 }, LineStyle: { Dashed: 2, Dotted: 4 },
    createChart: () => {
      const chart = {
        applyOptions() {}, resize() {}, remove() {},
        addSeries(type) {
          const s = {
            type, prims: [], data: [],
            setData(d) { this.data = d; barXMap.clear(); d.forEach((b, i) => barXMap.set(b.time, 80 + i * 70)); },
            applyOptions() {},
            attachPrimitive(p) { this.prims.push(p); p.attached({ chart, series: s, requestUpdate: () => {} }); },
            priceToCoordinate: priceY,
            coordinateToPrice: (y) => 125 + (340 - y) / 12,
          };
          if (type === 'C' && !candleSeries) candleSeries = s;
          return s;
        },
        removeSeries() {}, removePane() {},
        panes: () => [{ getHeight: () => 360, getSeries: () => [], setStretchFactor() {} }],
        priceScale: () => ({ applyOptions() {}, width: () => 64 }),
        timeScale: () => ({
          applyOptions() {}, getVisibleLogicalRange: () => ({ from: 0, to: 10 }), setVisibleLogicalRange() {},
          subscribeVisibleLogicalRangeChange() {}, timeToCoordinate: (t) => (barXMap.has(t) ? barXMap.get(t) : null),
          logicalToCoordinate: (i) => 80 + i * 70, coordinateToTime: () => null,
        }),
        subscribeCrosshairMove() {}, subscribeClick() {},
      };
      return chart;
    },
  };
  globalThis.window = { LightweightCharts: fakeLC };
  const fakeContainer = { clientWidth: 640, clientHeight: 360, dataset: {}, style: {}, appendChild() {}, addEventListener() {}, removeEventListener() {}, getBoundingClientRect: () => ({ left: 0, top: 0, width: 640, height: 360 }) };
  const fakeStore = { get: () => ({ code: '300454.SZ', period: 'm5', settings: { main: {}, sub: {}, tools: { bs: true, chartStyle: 'classic' } } }), on: () => () => {} };
  const cc = createCandleChart(fakeContainer, fakeStore, null, {});
  cc.setData({ code: '300454.SZ', period: 'm5', bars: m5CloseAligned.map((b) => ({ t: b.t8, o: b.open, h: b.high, l: b.low, c: b.close, v: b.volume })) });
  cc.setTrades({ points: [
    { date: '20261204', t: '10:31', price: 136.84, side: 'BUY', mode: 'paper' },
    { date: '20261204', t: '11:07', price: 141.36, side: 'SELL', mode: 'paper' },
  ] });
  const bsPrim = candleSeries.prims.find((p) => p.getState && Array.isArray(p.getState().markers) && p.getState().markers.length === 2);
  assert.ok(bsPrim, 'createCandleChart must populate bsPrim with both minute-K markers');
  const recCC = makeRecorderTarget(640, 360, 1, 1);
  bsPrim.paneViews()[0].renderer().draw(recCC.target);
  const ccDots = recCC.ops.filter((o) => o.op === 'fill' && o.arc && o.arc.r >= 3 && o.arc.r <= 4.5 && o.alpha === 1);
  assert.equal(ccDots.length, 2, 'createCandleChart m5 must draw 2 exact trade dots');
  assert.ok(Math.abs(ccDots[0].arc.x - barXMap.get(m5CloseAligned[2].time)) < 1e-6);
  assert.ok(Math.abs(ccDots[0].arc.y - priceY(136.84)) < 1e-6);
  assert.ok(Math.abs(ccDots[1].arc.x - barXMap.get(m5CloseAligned[4].time)) < 1e-6);
  assert.ok(Math.abs(ccDots[1].arc.y - priceY(141.36)) < 1e-6);
  cc.destroy();
} finally {
  if (prevWin === undefined) delete globalThis.window;
  else globalThis.window = prevWin;
}

console.log('CANDLE_TRADE_DOTS_OK');
""".strip()
    assert "CANDLE_TRADE_DOTS_OK" in _run_node(script)
