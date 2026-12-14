# -*- coding: utf-8 -*-
"""K线 v2 旗舰交互与通用嵌入式复用架构契约与 Node 运行时单测（Wave A）。

覆盖：
  1. 100% 零 sim 耦合与 CSS/DOM ID 去碰撞；
  2. storeOpts（remoteSync: false, readUserPrefsOnce: true）隔离零污染；
  3. data_cache::invalidateLive() vs invalidate() 精确分层清理；
  4. Space / Shift+Space / ArrowRight 回放与嵌入式热键避让；
  5. TradingView 级悬停级联右键菜单 4 分组、视口自动翻转、极简纯 K 线快照恢复与双盲脱敏；
  6. 持仓成本线拖拽止盈/止损分类、预计盈亏/仓位计算与克制主题化辅助线虚线/透明度/防重叠排布；
  7. host_addons 单飞最新优先合并节流器与 hostApi 完整签名。
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
ROOT = PLUGIN.parents[2]
V2_DIR = PLUGIN / "frontend" / "v2"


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


def test_v2_zero_sim_import_coupling_and_css_id_decollision() -> None:
    """v2 全部模块严禁 import sim，CSS 主规则挂 .klv2，嵌入式不碰撞 #klineModal。"""
    for f in sorted(V2_DIR.glob("*.js")):
        src = _read(f)
        assert "plugins/sim" not in src, f"{f.name} 严禁引用 plugins/sim"
        assert "/api/p/sim" not in src, f"{f.name} 严禁直连 sim 接口"

    styles = _read(V2_DIR / "styles.js")
    assert "#klineModal.klv2:not(.is-embedded){" in styles
    assert ".klv2-candle-pane{" in styles
    assert ".klv2-intraday-pane" in styles
    assert "#klv2CandlePane" not in styles and "#klv2IntradayPane" not in styles

    chrome = _read(V2_DIR / "host_chrome.js")
    assert "if (!embedded) root.id = 'klineModal';" in chrome
    assert "klv2-candle-pane" in chrome and "klv2-intraday-pane" in chrome and "klv2-compare-pane" in chrome
    assert "klv2-custom-drawer-body" in chrome


def test_v2_wave_a_craft_and_embedded_hooks_node_runtime() -> None:
    node = _node_bin()
    if not node:
        pytest.skip("未找到 node，跳过 v2 Wave A 运行时测试")

    script = r"""
import assert from 'node:assert/strict';
import { createKlineStore } from './app/plugins/kline/frontend/v2/store.js?v=0.9.72';
import { createDataCache } from './app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72';
import { createKlineHost, createKlineKeyHandler } from './app/plugins/kline/frontend/v2/host.js?v=0.9.72';
import { buildContextMenuTree, computeFlyoutPosition, readAuxFlags, togglePureAuxState } from './app/plugins/kline/frontend/v2/ctx_menu.js?v=0.9.72';
import { classifyCostDrag, computeDragQty, computeTpSlMetrics } from './app/plugins/kline/frontend/v2/overlay_drag.js?v=0.9.72';
import { formatDeltaPct, helperLineSpec, layoutRightPills } from './app/plugins/kline/frontend/v2/overlay_lines.js?v=0.9.72';
import { buildHelperLines, createLatestRunner, resolvePrimaryCost } from './app/plugins/kline/frontend/v2/host_addons.js?v=0.9.72';

// 1. Store isolation: remoteSync=false + readUserPrefsOnce=true reads once, never writes back
const liveLs = {
  kline_visible_bars_v1: '120',
  kline_lc_settings_v1: JSON.stringify({ ts: 100, tools: { chartStyle: 'vol', cost: true } }),
  ko_marks: JSON.stringify({ bs: true, cost: true, order: false, cond: true }),
};
let writes = 0;
let remoteCalls = 0;
const fakeLs = {
  getItem: (k) => (k in liveLs ? liveLs[k] : null),
  setItem: (k, v) => { writes += 1; liveLs[k] = String(v); },
};
const fakeFetch = async () => { remoteCalls += 1; return { ok: true, json: async () => ({}) }; };
const isoStore = createKlineStore({ storage: fakeLs, fetch: fakeFetch, remoteSync: false, readUserPrefsOnce: true });
assert.equal(isoStore.get().visibleBars, 120, 'should read user visibleBars once');
assert.equal(isoStore.get().settings.tools.chartStyle, 'vol', 'should read user chartStyle once');
assert.equal(isoStore.get().marks.order, false, 'should read user marks once');
isoStore.applySettings({ tools: { chartStyle: 'classic' } });
isoStore.setAuxLines({ cost: false, order: true, tpsl: false, alerts: false, bs: false });
isoStore.setVisibleBars(60);
isoStore.toggleRightDrawer('f10');
await isoStore.flushRemoteSettings(fakeFetch);
assert.equal(writes, 0, 'isolated store must never pollute localStorage');
assert.equal(remoteCalls, 0, 'remoteSync=false must never push remote settings');
assert.equal(isoStore.get().settings.tools.cost, false);
assert.equal(isoStore.get().marks.cost, false);
assert.equal(isoStore.get().marks.order, true);

// 2. DataCache invalidateLive() vs invalidate()
const fetched = [];
const mockFetch = async (url) => {
  fetched.push(url);
  if (url.includes('/api/intraday_multi/')) return { ok: true, json: async () => ({ days: [{ date: '20260101', prev_close: 10, points: [{ t: '09:30', close: 10, amount: 100, volume: 10 }] }] }) };
  return { ok: true, json: async () => ({ ok: true, bars: [], points: [], events: [], url }) };
};
const dc = createDataCache(mockFetch, { isTrading: () => false });
await dc.getIntraday('600519.SH');
await dc.getCandle('600519.SH', 'd', { limit: 240 });
await dc.getCandleMore('600519.SH', 'd', '20250101', { limit: 240 });
await dc.getQuote5('600519.SH');
await dc.getTrades('600519.SH');
await dc.getF10('600519.SH');
await dc.getXdxr('600519.SH');
await dc.getVolBaseline('600519.SH', '20260102', 'prev');
const beforeInv = fetched.length;
dc.invalidateLive('600519.SH');
// Non-live keys must remain cached (0 new fetches)
await dc.getCandleMore('600519.SH', 'd', '20250101', { limit: 240 });
await dc.getF10('600519.SH');
await dc.getXdxr('600519.SH');
await dc.getVolBaseline('600519.SH', '20260102', 'prev');
assert.equal(fetched.length, beforeInv, 'invalidateLive must preserve F10, XDXR, vol_baseline & paginated candle');
// Live keys must refetch
await dc.getIntraday('600519.SH');
await dc.getCandle('600519.SH', 'd', { limit: 240 });
await dc.getQuote5('600519.SH');
assert.equal(fetched.length, beforeInv + 3, 'invalidateLive must evict intraday, live candle & quote5');
dc.invalidate('600519.SH');
await dc.getF10('600519.SH');
assert.equal(fetched.length, beforeInv + 4, 'full invalidate must evict F10 too');

// 3. Space / Shift+Space / ArrowRight keyPolicy & replay delegation
const kStore = createKlineStore({ storage: { getItem: () => null, setItem: () => {} } });
kStore.openStock({ code: '600519.SH', name: '贵州茅台', period: 'd' });
let arrowRightCalls = 0;
let replayOn = false;
const noop = () => {};
const baseDeps = {
  store: kStore,
  chrome: { showToast: noop, openSearch: noop, isSearchOpen: () => false, closeSearch: noop, isMinutePopOpen: () => false, closePopovers: noop },
  doc: {},
  win: { __v2SimShell: { isReplay: () => replayOn } },
  embedded: true,
  keyPolicy: { disableSpace: false, onArrowRight: () => { arrowRightCalls += 1; } },
  selectPeriod: (p) => kStore.setPeriod(p),
  cyclePeriod: noop, navStock: noop, refresh: noop, close: noop, closeDrawingPop: () => false,
  toggleSplitFocus: noop,
  overlays: { isMenuOpen: () => false, closeMenus: noop },
  indPanel: { isOpen: () => false, close: noop },
  drawings: { getActiveTool: () => null, setActiveTool: noop, hasActiveMode: () => false, clearRange: noop, undo: () => false, redo: () => false, deleteSelected: () => 0 },
  compareView: { isPopoverOpen: () => false, closePopovers: noop, toggleIntraday: noop, pageBy: noop },
  addons: { isPopoverOpen: () => false, closePopovers: noop },
  candleChart: { resetView: noop },
  overlayDrag: { isActive: () => false, cancelAll: noop },
};
const mkEv = (key, extra = {}) => {
  const ev = Object.assign({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, repeat: false, target: null, prevented: false }, extra);
  ev.preventDefault = () => { ev.prevented = true; };
  ev.stopImmediatePropagation = () => {};
  return ev;
};
const handler = createKlineKeyHandler(baseDeps);
// Normal mode: Space toggles daily <-> intraday
const e1 = mkEv(' ');
handler(e1);
assert.equal(e1.prevented, true);
assert.equal(kStore.get().period, 't');
// Replay mode: bare Space must be released (not prevented, period unchanged)
replayOn = true;
const e2 = mkEv(' ');
handler(e2);
assert.equal(e2.prevented, false, 'replay mode must release bare Space');
assert.equal(kStore.get().period, 't');
// Replay mode: Shift+Space still toggles daily/intraday
const e3 = mkEv(' ', { shiftKey: true });
handler(e3);
assert.equal(e3.prevented, true, 'Shift+Space must still toggle period in replay');
assert.equal(kStore.get().period, 'd');
// ArrowRight delegates to keyPolicy.onArrowRight
const e4 = mkEv('ArrowRight');
handler(e4);
assert.equal(e4.prevented, true);
assert.equal(arrowRightCalls, 1);

// 4. Cascading Context Menu 3 groups, flyout viewport flip & pure mode snapshot
const tree = buildContextMenuTree({
  state: { code: '600519.SH', name: '贵州茅台', period: 'd', marks: { bs: true, cost: true, order: true, cond: true }, settings: { tools: { bs: true, cost: true, tpsl: true, alerts: true } } },
  price: 1520.5, lastPrice: 1500.0, alerts: [{ dp_id: 'a1', kind: 'price', op: '>', price: 1600, enabled: true }],
  watchGroups: [{ id: 'stock_holdings', name: '持仓' }, { id: 'stock_default', name: '自选' }, { id: 'g1', name: '核心池' }],
  watchSet: new Set(['600519.SH']),
  watchGroupOf: { '600519.SH': 'g1' },
  watchGroupsOf: { '600519.SH': new Set(['stock_holdings', 'g1', 'sel_1214']) },
  mmddGroup: 'sel_1214',
  mmddName: '1214',
  labels: [], labelsOn: true, chromePolicy: {},
});
const groups = tree.items.filter((x) => x.group).map((x) => x.group);
assert.deepEqual(groups, ['交易与预警', '自选与标签', '交易与辅助线']);
const watchNode = tree.items.find((x) => x.id === 'watch');
assert.ok(watchNode && watchNode.label.startsWith('加入自选'), 'watch submenu must be 加入自选');
assert.equal(watchNode.children.some((x) => x.act === 'watch_off'), false, 'watch_off removed from context menu');
assert.equal(watchNode.children.find((x) => x.data?.gid === 'stock_holdings')?.star, true);
assert.equal(watchNode.children.find((x) => x.data?.gid === 'stock_default')?.star, true);
assert.equal(watchNode.children.find((x) => x.data?.gid === 'g1')?.star, true);
const mmddNode = tree.items.find((x) => x.act === 'watch_sel');
assert.ok(mmddNode && mmddNode.star === true && mmddNode.label.includes('1214'), 'top-level 加入选股 must reflect active mmdd star');
const tradeNode = tree.items.find((x) => x.id === 'trade');
assert.equal(tradeNode.children.some((x) => x.act === 'drag_order'), false, 'drag_order removed from context menu');
assert.ok(tradeNode.children.some((x) => x.act === 'buy') && tradeNode.children.some((x) => x.act === 'sell'));
const alertNode = tree.items.find((x) => x.id === 'alert');
assert.equal(alertNode.children.some((x) => x.act === 'drag_alert' || x.act === 'alert_drag'), false, 'drag_alert/alert_drag removed from context menu');
assert.ok(alertNode.children.some((x) => x.id === 'alert_line'));
assert.ok(alertNode.children.some((x) => x.id === 'alert_ma'));
assert.ok(tree.items.some((x) => x.id === 'label'), 'label submenu directly under 自选与标签');
assert.equal(tree.items.some((x) => x.id === 'draw' || x.act === 'draw_clear' || x.act === 'copy_price' || x.act === 'reset' || x.act === 'open_settings'), false);
const auxNode = tree.items.find((x) => x.id === 'aux');
assert.equal(auxNode.children.some((x) => x.act === 'aux_lock_all' || x.id === 'aux_lock_cat'), false);
assert.equal(auxNode.children.filter((x) => x.act === 'aux_toggle').length, 5);
assert.ok(auxNode.children.some((x) => x.act === 'aux_pure'));

// Blind mask hides watch group and masks header name
const blindTree = buildContextMenuTree({
  state: { code: '600519.SH', name: '贵州茅台', period: 'd', marks: {}, settings: { tools: {} } },
  price: 100, chromePolicy: { blindMask: true }, headerName: '代号-007',
});
assert.equal(blindTree.header.name, '代号-007');
assert.equal(blindTree.items.some((x) => x.id === 'watch'), false);

// Viewport flip calculation (right edge -> flips left; bottom edge -> flips up; respects minY)
const pRight = computeFlyoutPosition({ left: 100, right: 300, top: 100, bottom: 128 }, 200, 180, 1280, 800, 44);
assert.equal(pRight.flippedX, false);
assert.equal(pRight.left, 298);
const pFlipL = computeFlyoutPosition({ left: 1020, right: 1220, top: 700, bottom: 728 }, 220, 260, 1280, 800, 44);
assert.equal(pFlipL.flippedX, true);
assert.equal(pFlipL.flippedY, true);
assert.ok(pFlipL.left < 1020 && pFlipL.top >= 44 && pFlipL.top + 260 <= 792);

// Pure K-line mode toggle snapshot & restore
const curAux = readAuxFlags({ marks: { bs: true, cost: true, order: false, cond: true }, settings: { tools: { bs: true, cost: true, tpsl: true, alerts: true } } });
assert.equal(curAux.pure, false);
const enterPure = togglePureAuxState(curAux, null);
assert.equal(enterPure.enteringPure, true);
assert.deepEqual(enterPure.next, { cost: false, order: false, tpsl: false, alerts: false, bs: false });
const exitPure = togglePureAuxState(Object.assign({ pure: true }, enterPure.next), enterPure.snapshot);
assert.equal(exitPure.enteringPure, false);
assert.equal(exitPure.next.order, false, 'snapshot restore must remember previous false flags');
assert.equal(exitPure.next.cost, true);

// 5. Cost-line drag-to-TP/SL classification, PnL & quick qty math
assert.equal(classifyCostDrag(11.2, 10.21).kind, 'tp');
assert.equal(classifyCostDrag(11.2, 10.21).condType, 'take_profit');
assert.equal(classifyCostDrag(9.6, 10.21).kind, 'sl');
assert.equal(classifyCostDrag(9.6, 10.21).condType, 'stop_loss');
assert.equal(classifyCostDrag(10.21, 10.21).kind, 'none');
const mTp = computeTpSlMetrics(11.21, 10.21, 1000);
assert.equal(Math.round(mTp.pnl), 1000);
assert.ok(mTp.pctText.startsWith('+9.79'));
assert.equal(computeDragQty(1500, 1), 1500);
assert.equal(computeDragQty(1500, 0.5), 700);
assert.equal(computeDragQty(1500, 1 / 3), 500);

// 6. Restrained helper line specs (dash rhythms, low normal alpha, theme tokens, pill stacking)
const pal = { accent: 'A', up: 'U', down: 'D', warn: 'W', fg: 'F', card: 'C' };
const sCost = helperLineSpec({ kind: 'cost', price: 10.21 }, pal, null, 10.5);
const sOrd = helperLineSpec({ kind: 'order', side: 'sell', price: 10.8 }, pal, null, 10.5);
const sTp = helperLineSpec({ kind: 'tpsl', condType: 'take_profit', price: 11.2 }, pal, null, 10.5);
const sSl = helperLineSpec({ kind: 'tpsl', condType: 'stop_loss', price: 9.6 }, pal, null, 10.5);
const sAl = helperLineSpec({ kind: 'alert', price: 10.9 }, pal, null, 10.5);
assert.deepEqual([...sCost.dash], [6, 4]); assert.equal(sCost.color, 'A');
assert.deepEqual([...sOrd.dash], [4, 4]); assert.equal(sOrd.color, 'D');
assert.deepEqual([...sTp.dash], [2, 3]); assert.equal(sTp.color, 'U');
assert.deepEqual([...sSl.dash], [2, 3]); assert.equal(sSl.color, 'D');
assert.deepEqual([...sAl.dash], [1, 3]); assert.equal(sAl.color, 'W');
[sCost, sOrd, sTp, sSl, sAl].forEach((sp) => {
  assert.ok(sp.normalAlpha >= 0.48 && sp.normalAlpha <= 0.62, `alpha out of restrained range: ${sp.normalAlpha}`);
  assert.equal(sp.hoverAlpha, 1.0);
});
const stacked = layoutRightPills([{ y: 100 }, { y: 102 }, { y: 104 }], 10, 300, 16);
assert.ok(stacked[1].drawY - stacked[0].drawY >= 18);
assert.ok(stacked[2].drawY - stacked[1].drawY >= 18);
assert.equal(formatDeltaPct(11, 10), '+10.00%');

// 7. Helper line builder, primary cost resolver, latest-wins runner & hostApi signature
const primary = resolvePrimaryCost({ state: { code: '600519.SH' }, externalCost: { price: 10.21, qty: 800, availableQty: 600 } });
assert.deepEqual(primary, { price: 10.21, qty: 800, availableQty: 600, label: '成本' });
const built = buildHelperLines({ state: { code: '600519.SH', marks: { cost: true, order: true, cond: true }, settings: { tools: { cost: true, tpsl: true, alerts: true } } }, externalCost: { price: 10.21 }, lastAlerts: [{ dp_id: 'd1', kind: 'price', op: '>', price: 11, enabled: true }] });
assert.equal(built.length, 2);

const seen = [];
let releaseFirst;
const runner = createLatestRunner(async (v) => {
  seen.push(v);
  if (v === 1) await new Promise((r) => { releaseFirst = r; });
});
const p1 = runner.trigger(1);
runner.trigger(2); runner.trigger(3); runner.trigger(4);
releaseFirst();
await p1;
assert.deepEqual(seen, [1, 4], 'latest runner must coalesce intermediate ticks and keep tail frame');

const noopHost = createKlineHost(kStore, dc);
for (const fn of ['getStore', 'setCode', 'setPeriod', 'setViewMode', 'setTrades', 'setExtraLines', 'setPreviewLine', 'setHeaderMeta', 'setBlindMask', 'setCostOverlay', 'setTimeFormatter', 'refresh', 'resetView', 'showToast']) {
  assert.equal(typeof noopHost.api[fn], 'function', `hostApi missing ${fn}`);
  assert.equal(typeof noopHost[fn], 'function', `host missing ${fn}`);
}
console.log('V2_WAVE_A_CRAFT_RUNTIME_OK');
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
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")
    assert "V2_WAVE_A_CRAFT_RUNTIME_OK" in (proc.stdout or "")


def test_v2_qa77_dom_runtime_regressions() -> None:
    """QA #77 六项核心修复的真实 DOM Mock 运行时回归：
    1. createKlineHost / mountEmbeddedV2 同步 ResizeObserver + alert 初始化零 TDZ ReferenceError；
    2. intradayChart.repaint -> onViewportChange -> overlayDrag.reposition 零递归栈溢出；
    3. open() 双 rAF scheduleResize 立即撑满容器宽度；
    4. 成本线右缘胶囊避开 4 位数价格轴宽度（zero overlap）；
    5. 右键点击 drag_order/drag_alert 立即关闭父菜单，单次 Esc 干净退出微调；
    6. 回放态 F10 封存文案准确识别 sim_sealed / source 降级 / replay 态。
    """
    node = _node_bin()
    if not node:
        pytest.skip("未找到 node，跳过 QA #77 DOM 运行时测试")

    script = r"""
import assert from 'node:assert/strict';

// ---------------- Minimal DOM + Canvas + LC v5 + Sync ResizeObserver Mock ----------------
class FakeClassList {
  constructor(el) { this._el = el; this._set = new Set(); }
  _syncFrom(s) { this._set = new Set(String(s || '').split(/\s+/).filter(Boolean)); }
  _syncTo() { this._el._className = [...this._set].join(' '); }
  add(...xs) { xs.forEach((x) => { if (x) this._set.add(x); }); this._syncTo(); }
  remove(...xs) { xs.forEach((x) => this._set.delete(x)); this._syncTo(); }
  toggle(x, force) { const on = force !== undefined ? !!force : !this._set.has(x); if (on) this._set.add(x); else this._set.delete(x); this._syncTo(); return on; }
  contains(x) { return this._set.has(x); }
}
class FakeStyle {
  constructor() { this._props = Object.create(null); }
  setProperty(k, v) { this._props[k] = String(v); }
  getPropertyValue(k) { return this._props[k] || ''; }
}
class FakeElement {
  constructor(tag, doc) {
    this.tagName = String(tag || 'DIV').toUpperCase();
    this.ownerDocument = doc;
    this.children = [];
    this.parentNode = null;
    this.dataset = Object.create(null);
    this.attributes = Object.create(null);
    this.style = new FakeStyle();
    this._className = '';
    this.classList = new FakeClassList(this);
    this.hidden = false;
    this.disabled = false;
    this.id = '';
    this._innerHTML = '';
    this.textContent = '';
    this.value = '';
    this.clientWidth = 1120;
    this.clientHeight = 640;
    this.offsetWidth = 180;
    this.offsetHeight = 36;
    this._listeners = new Map();
  }
  get className() { return this._className; }
  set className(v) { this._className = String(v || ''); this.classList._syncFrom(this._className); }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(html) {
    this._innerHTML = String(html || '');
    this.children = [];
    // Parse flat data-el / class / data-rpanel / data-act / data-period / data-mode / data-draw-* tags enough for host_chrome queries
    const re = /<(div|header|aside|section|button|span|input|canvas|i)\b([^>]*)>/gi;
    let m;
    while ((m = re.exec(this._innerHTML)) !== null) {
      const ch = new FakeElement(m[1], this.ownerDocument);
      const attrs = m[2] || '';
      const attrRe = /([a-zA-Z0-9_-]+)(?:="([^"]*)")?/g;
      let am;
      while ((am = attrRe.exec(attrs)) !== null) {
        const k = am[1], v = am[2] !== undefined ? am[2] : '';
        if (k === 'id') ch.id = v;
        else if (k === 'class') ch.className = v;
        else if (k === 'hidden') ch.hidden = true;
        else if (k === 'disabled') ch.disabled = true;
        else if (k.startsWith('data-')) {
          const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
          ch.dataset[dk] = v;
          ch.attributes[k] = v;
        } else ch.attributes[k] = v;
      }
      ch.parentNode = this;
      this.children.push(ch);
    }
  }
  get isConnected() { return !!this.parentNode; }
  appendChild(ch) { if (!ch) return ch; ch.parentNode = this; this.children.push(ch); return ch; }
  insertBefore(ch, ref) { if (!ch) return ch; ch.parentNode = this; const i = ref ? this.children.indexOf(ref) : -1; if (i >= 0) this.children.splice(i, 0, ch); else this.children.push(ch); return ch; }
  append(...nodes) { nodes.forEach((n) => { if (n && typeof n === 'object') this.appendChild(n); }); }
  removeChild(ch) { const i = this.children.indexOf(ch); if (i >= 0) this.children.splice(i, 1); if (ch) ch.parentNode = null; return ch; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'id') this.id = String(v); if (k.startsWith('data-')) { const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase()); this.dataset[dk] = String(v); } }
  getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; }
  contains(node) { if (!node) return false; if (node === this) return true; return this.children.some((c) => c.contains(node)); }
  addEventListener(ev, fn) { if (!this._listeners.has(ev)) this._listeners.set(ev, []); this._listeners.get(ev).push(fn); }
  removeEventListener(ev, fn) { const a = this._listeners.get(ev); if (!a) return; const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); }
  dispatchEvent(ev) { const a = (this._listeners.get(ev.type) || []).slice(); a.forEach((fn) => fn(ev)); }
  getBoundingClientRect() { return { left: 0, top: 0, right: this.clientWidth, bottom: this.clientHeight, width: this.clientWidth, height: this.clientHeight }; }
  getContext() {
    const noop = () => {};
    return {
      save: noop, restore: noop, scale: noop, setTransform: noop, translate: noop, rect: noop, clip: noop,
      clearRect: noop, fillRect: noop, strokeRect: noop,
      beginPath: noop, moveTo: noop, lineTo: noop, closePath: noop, stroke: noop, fill: noop,
      arc: noop, setLineDash: noop, fillText: noop, quadraticCurveTo: noop,
      measureText: (s) => ({ width: String(s || '').length * 6 }),
      createLinearGradient: () => ({ addColorStop: noop }),
    };
  }
  _matches(sel) {
    const parts = sel.split(',').map((s) => s.trim()).filter(Boolean);
    return parts.some((p) => {
      if (p.startsWith('#')) return this.id === p.slice(1);
      const attrMatch = p.match(/\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/);
      if (attrMatch) {
        const k = attrMatch[1], v = attrMatch[2];
        const cur = this.attributes[k];
        if (cur === undefined) return false;
        if (v !== undefined && cur !== v) return false;
      }
      const clsMatches = [...p.matchAll(/\.([a-zA-Z0-9_-]+)/g)].map((x) => x[1]);
      if (clsMatches.length && !clsMatches.every((c) => this.classList.contains(c))) return false;
      const tagMatch = p.match(/^([a-zA-Z0-9]+)/);
      if (tagMatch && this.tagName !== tagMatch[1].toUpperCase()) return false;
      return !!(attrMatch || clsMatches.length || tagMatch);
    });
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => { for (const c of n.children) { if (c._matches(sel)) out.push(c); walk(c); } };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { let cur = this; while (cur) { if (cur._matches && cur._matches(sel)) return cur; cur = cur.parentNode; } return null; }
}

const rafQueue = [];
const win = {
  innerWidth: 1440,
  innerHeight: 820,
  devicePixelRatio: 1,
  __v2SimShell: { isReplay: () => false },
  __v2Overlay: { stack: [], push(x) { this.stack.push(x); }, pop() { this.stack.pop(); }, top() { return this.stack[this.stack.length - 1]; } },
  _listeners: new Map(),
  addEventListener(ev, fn) { if (!this._listeners.has(ev)) this._listeners.set(ev, []); this._listeners.get(ev).push(fn); },
  removeEventListener(ev, fn) { const a = this._listeners.get(ev); if (!a) return; const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
  requestAnimationFrame(fn) { rafQueue.push(fn); return rafQueue.length; },
  cancelAnimationFrame() {},
  getComputedStyle() { return { getPropertyValue: () => '' }; },
};
const doc = {
  defaultView: win,
  hidden: false,
  documentElement: null,
  head: null,
  body: null,
  _listeners: new Map(),
  createElement(tag) { return new FakeElement(tag, doc); },
  getElementById(id) {
    const walk = (n) => { if (!n) return null; if (n.id === id) return n; for (const c of n.children || []) { const r = walk(c); if (r) return r; } return null; };
    return walk(doc.head) || walk(doc.body);
  },
  addEventListener(ev, fn) { if (!this._listeners.has(ev)) this._listeners.set(ev, []); this._listeners.get(ev).push(fn); },
  removeEventListener(ev, fn) { const a = this._listeners.get(ev); if (!a) return; const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); },
  dispatchEvent(ev) { const a = (this._listeners.get(ev.type) || []).slice(); a.forEach((fn) => fn(ev)); },
};
doc.documentElement = new FakeElement('html', doc);
doc.head = new FakeElement('head', doc);
doc.body = new FakeElement('body', doc);
win.document = doc;

const resizeCalls = [];
const mockSeries = {
  setData() {}, applyOptions() {}, attachPrimitive() {},
  priceToCoordinate: (p) => 300 - (Number(p) - 10) * 40,
  coordinateToPrice: (y) => 10 + (300 - Number(y)) / 40,
};
win.LightweightChartsDrawing = {};
win.LightweightCharts = {
  CandlestickSeries: 'Candlestick', LineSeries: 'Line', HistogramSeries: 'Histogram',
  LineStyle: { Solid: 0, Dotted: 1, Dashed: 2, SparseDotted: 4 }, CrosshairMode: { Normal: 0 },
  createChart(el, opt) {
    return {
      resize(w, h) { resizeCalls.push([w, h]); },
      applyOptions(o) { if (o && o.width && o.height) resizeCalls.push([o.width, o.height]); },
      addSeries() { return mockSeries; },
      removeSeries() {},
      removePane() {},
      panes() { return [{ getHeight: () => 500, setStretchFactor() {} }]; },
      priceScale() { return { width: () => 74, applyOptions() {} }; },
      timeScale() { return { width: () => 1046, applyOptions() {}, setVisibleLogicalRange() {}, getVisibleLogicalRange: () => ({ from: 0, to: 60 }), subscribeVisibleLogicalRangeChange() {}, timeToCoordinate: () => 100, coordinateToTime: () => 1700000000, coordinateToLogical: () => 10 }; },
      subscribeCrosshairMove() {},
      subscribeClick() {},
      remove() {},
    };
  },
};

// Torture-test ResizeObserver: fire callback SYNCHRONOUSLY inside observe() to expose any TDZ bug!
globalThis.ResizeObserver = class {
  constructor(cb) { this._cb = cb; }
  observe(el) { this._cb([{ target: el }]); }
  disconnect() {}
};
globalThis.window = win;
globalThis.document = doc;
globalThis.requestAnimationFrame = win.requestAnimationFrame;
globalThis.cancelAnimationFrame = win.cancelAnimationFrame;
globalThis.fetch = async (url) => ({ ok: true, json: async () => ({ ok: true, items: [], groups: [], alerts: [], bars: [], points: [] }) });

function flushRafs() {
  let guard = 0;
  while (rafQueue.length && guard < 30) { guard += 1; const fn = rafQueue.shift(); fn(); }
}

const { createKlineStore } = await import('./app/plugins/kline/frontend/v2/store.js?v=0.9.72');
const { createDataCache } = await import('./app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72');
const { createKlineHost } = await import('./app/plugins/kline/frontend/v2/host.js?v=0.9.72');
const { mountEmbeddedV2 } = await import('./app/plugins/kline/frontend/v2/index.js?v=0.9.72');
const { createOverlayDragController, computeRightEdgeOffset } = await import('./app/plugins/kline/frontend/v2/overlay_drag.js?v=0.9.72');
const { createIntradayChart } = await import('./app/plugins/kline/frontend/v2/chart_intraday.js?v=0.9.72');
const { createCtxMenu } = await import('./app/plugins/kline/frontend/v2/ctx_menu.js?v=0.9.72');
const { isF10Sealed, mountF10Drawer } = await import('./app/plugins/kline/frontend/v2/drawer_f10.js?v=0.9.72');

// --- Regression 1: mountEmbeddedV2 (Dojo mode) must initialize with ZERO TDZ ReferenceError ---
const dojoRoot = doc.createElement('div');
doc.body.appendChild(dojoRoot);
let drawerMountedApi = null;
const mockCache = {
  getCandle: async () => ({ ok: true, bars: [{ t: '2026-01-05', t8: '20260105', o: 10, h: 11, l: 9.8, c: 10.6, v: 1000, a: 10500 }], has_more: false }),
  getIntraday: async () => ({ ok: true, date: '20260105', prev_close: 10, points: [{ t: '09:30', close: 10.2, avg: 10.1, volume: 100, amount: 1020 }, { t: '09:31', close: 10.5, avg: 10.3, volume: 120, amount: 1260 }] }),
  getTrades: async () => ({ points: [], cost: {} }),
  getXdxr: async () => ({ events: [] }),
  getQuote5: async () => ({}),
  getScore: async () => ({}),
  getVolBaseline: async () => null,
  abortScope() {}, invalidateLive() {}, invalidate() {}, prefetchNeighbors() {},
};
const embeddedHandle = await mountEmbeddedV2(dojoRoot, {
  code: '600519.SH', name: '贵州茅台', period: 'd',
  dataCache: mockCache,
  storeOpts: { remoteSync: false, readUserPrefsOnce: true },
  chromePolicy: { hideWatch: true, hideCompare: true, hideBack: true, hideSearch: true, blindMask: true },
  customDrawer: { width: 320, lockOpen: true, keepInSplit: true, mount(el, api) { drawerMountedApi = api; return { update() {}, unmount() {} }; } },
});
flushRafs();
assert.ok(drawerMountedApi && typeof drawerMountedApi.setCostOverlay === 'function', 'mountEmbeddedV2 customDrawer must mount cleanly without TDZ');
embeddedHandle.setCostOverlay({ price: 10.21, qty: 1000, availableQty: 1000 });
// Verify cost-line right offset clears 4-digit right price scale (74 + 10 = 84px)
const costHandleEl = dojoRoot.querySelector('.klv2-cost-handle');
assert.ok(costHandleEl, 'cost handle capsule should be rendered');
assert.equal(costHandleEl.style.right, '84px', 'cost handle must clear 74px price axis with 10px gap');
assert.equal(computeRightEdgeOffset('candle', 74), 84);
assert.equal(computeRightEdgeOffset('intraday', 56), 66);
embeddedHandle.destroy();

// --- Regression 2: intradayChart.repaint -> onViewportChange -> overlayDrag.reposition MUST NOT stack overflow ---
const intraPane = doc.createElement('div');
const candlePane = doc.createElement('div');
doc.body.append(intraPane, candlePane);
const st2 = createKlineStore({ storage: { getItem: () => null, setItem: () => {} }, remoteSync: false });
st2.openStock({ code: '600519.SH', name: '贵州茅台', period: 't' });
let intraRepaints = 0;
let dragCtl = null;
const intraChart = createIntradayChart(intraPane, st2, mockCache, {
  onViewportChange: () => { intraRepaints += 1; dragCtl?.reposition?.(); },
});
dragCtl = createOverlayDragController({
  doc, candlePane, intradayPane: intraPane,
  candleChart: { yOfPrice: () => 180, priceAtY: () => 10.5, getRightAxisWidth: () => 74, setPreviewLine() {}, clearPreviewLine() {} },
  intradayChart: intraChart,
  getState: () => st2.get(),
  getLastPrice: () => 10.5,
  onPreviewLine: (p, s, l) => intraChart.setPreviewLine(p, s, l),
  onClearPreview: () => intraChart.clearPreviewLine(),
});
intraChart.setData({ ok: true, date: '20260105', prev_close: 10.0, points: [{ t: '09:30', close: 10.2, avg: 10.1, volume: 100, amount: 1020 }, { t: '09:31', close: 10.5, avg: 10.3, volume: 120, amount: 1260 }] });
intraRepaints = 0;
dragCtl.startDragAdjust({ mode: 'order', price: 10.4, side: 'buy', pane: 'intraday' });
assert.ok(intraRepaints <= 3, `expected bounded repaints without recursion, got ${intraRepaints}`);
assert.equal(dragCtl.isActive(), true);
dragCtl.destroy();
intraChart.destroy();

// --- Regression 3: createKlineHost.open() triggers scheduleResize -> chart.resize(1120, 640) ---
resizeCalls.length = 0;
const modalStore = createKlineStore({ storage: { getItem: () => null, setItem: () => {} }, remoteSync: false });
const modalHost = createKlineHost(modalStore, mockCache, { doc });
modalHost.open({ code: '600519.SH', name: '贵州茅台', period: 'd' });
flushRafs();
assert.ok(resizeCalls.some(([w, h]) => w === 1120 && h === 640), `open() must resize chart to full container 1120x640, got ${JSON.stringify(resizeCalls)}`);
modalHost.destroy();

// --- Regression 4 & 5: buy immediately closes parent context menu & 1 Esc cancels drag-adjust ---
let dragOpened = false;
const dragCtl2 = createOverlayDragController({
  doc, candlePane, intradayPane: intraPane,
  candleChart: { yOfPrice: () => 180, priceAtY: () => 10.5, getRightAxisWidth: () => 74 },
  intradayChart: { yOfPrice: () => 180, priceAtY: () => 10.5, getRightAxisWidth: () => 56 },
  getState: () => ({ code: '600519.SH', name: '贵州茅台' }),
  getLastPrice: () => 10.5,
  onBeforeOpen: () => ctxMenu.close({ keepPreview: true }),
});
const ctxMenu = createCtxMenu({
  getState: () => ({ code: '600519.SH', name: '贵州茅台', period: 'd', marks: {}, settings: { tools: {} } }),
  getLastPrice: () => 10.5,
  buildSnapshot: (ctx) => ({
    state: { code: '600519.SH', name: '贵州茅台', period: 'd', marks: {}, settings: { tools: {} } },
    price: ctx.price, lastPrice: 10.5, alerts: [], watchGroups: [], watchSet: new Set(), watchGroupOf: {}, selPoolSet: new Set(), labels: [], labelsOn: true, chromePolicy: {},
  }),
  onAction: (act, info) => {
    if (act === 'buy') {
      dragCtl2.startDragAdjust({ mode: 'order', price: Number(info.ctx.price), side: 'buy', pane: 'candle' });
      dragOpened = true;
    }
  },
});
ctxMenu.open({ clientX: 200, clientY: 200 }, { price: 10.21, pane: 'candle' });
assert.equal(ctxMenu.isOpen(), true);
const rootMenu = doc.getElementById('klv2-ctxmenu');
const tradeRow = rootMenu.querySelector('[data-sub="trade"]');
rootMenu.onclick({ target: tradeRow, preventDefault() {}, stopPropagation() {} });
const flyout = doc.body.children.find((c) => c.classList && c.classList.contains('klv2-ctx-flyout'));
assert.ok(flyout, 'trade flyout should open');
assert.equal(flyout.querySelector('[data-act="drag_order"]'), null, 'drag_order must not be in trade flyout');
const buyBtn = flyout.querySelector('[data-act="buy"]');
flyout.onclick({ target: buyBtn, preventDefault() {}, stopPropagation() {} });
assert.equal(dragOpened, true);
assert.equal(ctxMenu.isOpen(), false, 'context menu must stay closed after buy');
assert.equal(dragCtl2.isActive(), true, 'drag-adjust must be active');
// Single Escape cancels drag-adjust cleanly
doc.dispatchEvent({ type: 'keydown', key: 'Escape', preventDefault() {}, stopPropagation() {} });
assert.equal(dragCtl2.isActive(), false, 'single Escape must cancel drag-adjust cleanly');
ctxMenu.destroy();
dragCtl2.destroy();

// --- Regression 6: Replay mode F10 sealed message recognition ---
assert.equal(isF10Sealed({ sim_sealed: true }, false), true);
assert.equal(isF10Sealed({ source: 'eltdx:f10(200191)+eltdx:socket(0x0ffc)(B2部分降级:sim_sealed)' }, false), true);
assert.equal(isF10Sealed({ errors: ['sim_sealed'] }, false), true);
assert.equal(isF10Sealed({ sector: null, pe_ttm: null, pb_mrq: null, total_mcap: null }, true), true);
assert.equal(isF10Sealed({ sector: null, pe_ttm: null, pb_mrq: null, total_mcap: null }, false), false);

const f10Box = doc.createElement('div');
doc.body.appendChild(f10Box);
const f10Store = createKlineStore({ storage: { getItem: () => null, setItem: () => {} }, remoteSync: false });
f10Store.openStock({ code: '600519.SH', name: '贵州茅台', period: 'd' });
f10Store.set({ rightDrawerOpen: true, rightDrawerTab: 'f10' });
const f10Handle = mountF10Drawer(f10Box, f10Store, {
  getF10: async () => ({ code: '600519.SH', source: 'eltdx:f10(200191)+eltdx:socket(0x0ffc)(B2部分降级:sim_sealed)', sector: null, pe_ttm: null, pb_mrq: null, total_mcap: null }),
  abortScope() {},
});
await f10Handle.refresh(true);
assert.ok(f10Box.innerHTML.includes('回放态已封存 F10 基本面（防未来财报剧透）'), `unexpected F10 HTML: ${f10Box.innerHTML}`);
f10Handle.unmount();

console.log('V2_QA77_REGRESSIONS_OK');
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
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")
    assert "V2_QA77_REGRESSIONS_OK" in (proc.stdout or "")
