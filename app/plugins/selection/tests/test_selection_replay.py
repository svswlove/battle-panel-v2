# -*- coding: utf-8 -*-
"""selection 回放态后端时钟/沙盒/旁路缓存 + 前端 1m 原地 patch 单测。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import sim_clock  # noqa: E402
from app.plugins.selection import backend as B  # noqa: E402
from app.plugins.selection import etf as E  # noqa: E402


class _ReplayQuotes:
    def __init__(self) -> None:
        self.calls: List[Any] = []

    def live_snapshot(self, codes=None, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append((codes, kwargs))
        return {
            "trade_date": "20261211",
            "asof": "2026-12-11 10:30:00",
            "phase": "intraday",
            "frozen_close": False,
            "source": "sim:replay",
            "quotes": {
                "600519.SH": {
                    "code": "600519.SH",
                    "price": 1520.0,
                    "pre_close": 1500.0,
                    "pct": 1.33,
                    "pct_5m": 0.45,
                    "volume": 12000.0,
                    "vol_avg20": 40000.0,
                    "amount": 1.8e9,
                },
                "510300.SH": {
                    "code": "510300.SH",
                    "price": 4.12,
                    "pre_close": 4.00,
                    "pct": 3.00,
                    "pct_5m": 0.25,
                    "volume": 200000.0,
                    "vol_avg20": 500000.0,
                    "amount": 8.2e8,
                },
            },
        }


class _FakeCtx:
    def __init__(self, panels: Dict[str, Any], quotes: Any) -> None:
        self._panels = panels
        self.quotes = quotes
        self.sim = sim_clock
        self.writes: List[tuple] = []

    def panel_json(self, name: str) -> Dict[str, Any]:
        if name not in self._panels:
            raise FileNotFoundError(name)
        return self._panels[name]

    def panel_write(self, name: str, payload: Dict[str, Any]) -> None:
        self.writes.append((name, payload))
        self._panels[name] = payload

    def db_read(self, name: str) -> Any:
        raise FileNotFoundError(name)


def test_selection_replay_clock_overlay_and_cache_bypass() -> None:
    # 预先往全局 _VOL20_CACHE 塞实盘假值，验证回放态绝不串台读取
    E._VOL20_CACHE["day"] = "20261211"
    E._VOL20_CACHE["map"] = {"600519.SH": 999999.0}
    panels = {
        "selection_latest": {
            "date": "2026-12-11",
            "mode": "intraday",
            "meta": {"live_phase": "intraday", "live_pct_applied": False},
            "stats": {"hits": 1, "groups": 1, "scored": 1},
            "groups": [{
                "key": "B1",
                "label": "低位B1",
                "rows": [{"code": "600519.SH", "code6": "600519", "name": "贵州茅台", "pct": 0.1, "price": 1501.0}],
            }],
        },
        "etf_snapshot_latest": {
            "date": "2026-12-11",
            "meta": {"live_phase": "intraday", "live_pct_applied": True, "live_asof": "2026-12-11 10:30:00"},
            "rows": [{
                "code": "510300.SH", "name": "沪深300ETF", "cat": "宽基", "sub": "沪深300",
                "close": 4.12, "pct": 3.0, "pct_5m": 0.25, "amount": 8.2e8, "ratio": 1.2,
            }],
        },
        "selection_pool": {"current": "2026-12-11", "pools": {"2026-12-11": {"items": []}}},
        "selection_filter": {"zgClean": True},
    }
    quotes = _ReplayQuotes()
    ctx = _FakeCtx(panels, quotes)
    sc = sim_clock.SimContext(mode="replay", session_id="s1", as_of_date="20261211", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sc):
        sel = B.build_selection(ctx)
        etf_doc = B.build_selection_etf(ctx)
        q_doc = B.build_selection_quotes(ctx, "600519.SH")
        assert E._cached_vol_avg20(ctx, "600519.SH", "20261211") is None

    assert sel["mode"] == "intraday"
    assert sel["meta"]["live_phase"] == "intraday"
    assert sel["meta"]["live_pct_applied"] is True
    assert sel["groups"][0]["rows"][0]["pct"] == 1.33
    assert sel["groups"][0]["rows"][0]["pct_5m"] == 0.45

    assert etf_doc["ok"] is True
    assert etf_doc["meta"]["live_phase"] == "intraday"
    assert etf_doc["rows"][0]["pct_5m"] == 0.25

    assert q_doc["phase"] == "intraday"
    assert q_doc["quotes"]["600519.SH"]["pct_5m"] == 0.45
    assert q_doc["quotes"]["600519.SH"]["vr"] is not None


def test_selection_frontend_on_sim_clock_change_patches_without_losing_scroll() -> None:
    repo = ROOT.parent.parent
    jsdom_api = repo / "node_modules" / "jsdom" / "lib" / "api.js"
    if not jsdom_api.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "selection" / "frontend.js").as_uri()
    jsdom_url = jsdom_api.as_uri()
    loader_code = (
        f"export async function resolve(spec, ctx, next) {{"
        f" if (spec === '/web/shared/format.js') return {{ shortCircuit: true, url: {json.dumps((ROOT / 'app' / 'web' / 'shared' / 'format.js').as_uri())} }};"
        f" return next(spec, ctx);"
        f" }}"
    )
    loader_url = "data:text/javascript," + loader_code
    script = f"""
import {{ register }} from 'node:module';
register({json.dumps(loader_url)});
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.cancelAnimationFrame = (id) => clearTimeout(id);
window.__v2SimShell = {{ isReplay: () => true }};
localStorage.setItem('sel_view_v1', 'list');
localStorage.setItem('sel_mode_v1', 'stock');

const calls = [];
let tick = 1;
const api = {{
  async get(p) {{
    calls.push(p);
    if (p === '/api/selection') {{
      return {{
        date: '2026-12-11', mode: 'intraday',
        meta: {{ live_phase: 'intraday', live_asof: '2026-12-11 10:30:00', live_pct_applied: true }},
        stats: {{ hits: 1, groups: 1, scored: 1 }},
        groups: [{{ key: 'B1', label: '低位B1', rows: [
          {{ code: '600519.SH', code6: '600519', name: '贵州茅台', pct: 1.0, pct_5m: 0.1, vol_ratio: 1.1, j: 15, mcap_yi: 20000, flow_yi: 1.2, zg_clean: true }},
        ] }}],
      }};
    }}
    if (p.startsWith('/api/selection_quotes')) {{
      tick += 1;
      return {{
        ok: true, asof: '2026-12-11 10:31:00', phase: 'intraday', frozen_close: false,
        quotes: {{ '600519.SH': {{ last: 1530.0, pre: 1500.0, pct: 2.0 + tick * 0.1, pct_5m: 0.88, vr: 2.34, vol: 5000 }} }},
      }};
    }}
    if (p === '/api/selection_prefs') return {{}};
    if (p === '/api/selection_pool') return {{ items: [], count: 0 }};
    if (p === '/api/selection_board_options') return {{ favorites: [], catalog: [] }};
    return {{}};
  }},
  async post() {{ return {{ ok: true }}; }},
}};

const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
const vp = host.querySelector('.sel-vp');
vp.scrollTop = 84;
const rowBefore = host.querySelector('[data-code="600519.SH"]');
const selCallsBefore = calls.filter((c) => c === '/api/selection').length;

await card.onSimClockChange({{ dateChanged: false, revealChanged: false }});
const rowAfterTick = host.querySelector('[data-code="600519.SH"]');
const selCallsAfterTick = calls.filter((c) => c === '/api/selection').length;
const pctText = rowAfterTick.querySelector('[data-k="pct"]').textContent;
const p5Text = rowAfterTick.querySelector('[data-k="pct_5m"]').textContent;
const vrText = rowAfterTick.querySelector('[data-k="vr"]').textContent;
const scrollAfterTick = vp.scrollTop;

await card.onSimClockChange({{ dateChanged: true, revealChanged: false }});
const selCallsAfterDay = calls.filter((c) => c === '/api/selection').length;
const scrollAfterDay = vp.scrollTop;
await card.unmount();
console.log(JSON.stringify({{
  sameRowNode: rowBefore === rowAfterTick,
  selCallsBefore, selCallsAfterTick, selCallsAfterDay,
  pctText, p5Text, vrText, scrollAfterTick, scrollAfterDay,
}}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["sameRowNode"] is True, "同日 1m 应原地 patch 行节点不重建"
    assert out["selCallsAfterTick"] == out["selCallsBefore"], "同日 1m 不应重拉 /api/selection"
    assert "0.88" in out["p5Text"]
    assert "2.34" in out["vrText"]
    assert out["scrollAfterTick"] == 84
    assert out["selCallsAfterDay"] == out["selCallsBefore"] + 1
    assert out["scrollAfterDay"] == 84


def test_etf_daily_sigs_sealed_in_replay_mode(tmp_path: Path) -> None:
    import sqlite3
    db_path = tmp_path / "buy_signal.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE etf_signal (etf TEXT, daily_sigs TEXT)")
    conn.execute("INSERT INTO etf_signal VALUES ('510300.SH', 'B1,B2')")
    conn.commit()
    conn.close()

    class _DbCtx:
        sim = sim_clock

        def db_read(self, name: str):
            return sqlite3.connect(str(db_path))

    ctx = _DbCtx()
    assert E._etf_daily_sigs(ctx) == {"510300.SH": ["B1", "B2"]}
    sc = sim_clock.SimContext(mode="replay", session_id="s_etf", as_of_date="20250601", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sc):
        assert E._etf_daily_sigs(ctx) == {}, "回放态严禁读取生产 etf_signal 泄露未来信号"


def test_selection_live_replay_blocks_run_script_and_guards_quote_seq() -> None:
    repo = ROOT.parent.parent
    jsdom_api = repo / "node_modules" / "jsdom" / "lib" / "api.js"
    if not jsdom_api.is_file():
        pytest.skip("jsdom unavailable")
    live_url = (ROOT / "app" / "plugins" / "selection" / "frontend" / "live.js").as_uri()
    jsdom_url = jsdom_api.as_uri()
    loader_code = (
        f"export async function resolve(spec, ctx, next) {{"
        f" if (spec === '/web/shared/format.js') return {{ shortCircuit: true, url: {json.dumps((ROOT / 'app' / 'web' / 'shared' / 'format.js').as_uri())} }};"
        f" return next(spec, ctx);"
        f" }}"
    )
    loader_url = "data:text/javascript," + loader_code
    script = f"""
import assert from 'node:assert/strict';
import {{ register }} from 'node:module';
register({json.dumps(loader_url)});
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><body><div id="rows"></div><button id="bl"></button><button id="bc"></button></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.localStorage = dom.window.localStorage;
window.__v2SimShell = {{ isReplay: () => true }};

const {{ createLiveController }} = await import({json.dumps(live_url)});
const toasts = [], panelToasts = [], postCalls = [];
window.addEventListener('panel:toast', (e) => panelToasts.push(e.detail));

let resolveFirst = null;
const rowsBox = document.getElementById('rows');
const row1 = document.createElement('div');
row1.setAttribute('data-code', '600519.SH');
row1.innerHTML = '<span data-k="pct">0</span><span data-k="pct_5m">0</span>';
rowsBox.appendChild(row1);

const S = {{
  alive: true, mode: 'stock', viewMode: 'list', liveScope: ['B1'], liveBusy: false,
  livePct: Object.create(null), html: Object.create(null),
  view: [{{ code: '600519.SH', pct: 0, pct_5m: 0 }}],
  el: {{ btnLive: document.getElementById('bl'), btnLiveCfg: document.getElementById('bc'), rows: rowsBox }},
}};
const api = {{
  async post(u, b) {{ postCalls.push([u, b]); return {{ ok: true }}; }},
  async get(u) {{
    if (!resolveFirst) {{
      return new Promise((res) => {{
        resolveFirst = () => res({{ asof: '10:00', phase: 'intraday', quotes: {{ '600519.SH': {{ pct: -9.99, last: 90, pre: 100, pct_5m: -1.0 }} }} }});
      }});
    }}
    return {{ asof: '10:05', phase: 'intraday', quotes: {{ '600519.SH': {{ pct: 3.21, last: 103.21, pre: 100, pct_5m: 0.55 }} }} }};
  }},
}};
const ctl = createLiveController({{
  S, api, div: () => document.createElement('div'),
  showToast: (m) => toasts.push(m), setStatus: () => {{}}, prefsPayload: () => ({{}}),
  load: async () => {{}}, paintStat: () => {{}}, armAction: null, renderAll: () => {{}},
}});
ctl.syncLiveBtn();
assert.equal(S.el.btnLive.disabled, true, 'btnLive disabled in replay');
await ctl.liveRefresh(true);
assert.equal(postCalls.length, 0, 'must never POST /api/shell/run-script in replay');
assert.ok(panelToasts.some((d) => String(d.text || '').includes('回放态禁跑实盘现算')));

// Out-of-order liveQuotes dropped by seq guard & detached node safely skipped
const p1 = ctl.liveQuotes(true);
const p2 = ctl.liveQuotes(true);
await p2;
assert.equal(S.livePct['600519.SH'].pct, 3.21);
resolveFirst();
await p1;
assert.equal(S.livePct['600519.SH'].pct, 3.21, 'stale liveQuotes response must not overwrite newer seq');
row1.remove();
const p3 = ctl.liveQuotes(true);
await p3;
console.log('SEL_LIVE_V3_OK');
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "SEL_LIVE_V3_OK" in proc.stdout


def test_selection_sector_cell_renders_structured_and_string_fallback() -> None:
    cells_url = (ROOT / "app" / "plugins" / "selection" / "frontend" / "cells.js").as_uri()
    cards_url = (ROOT / "app" / "plugins" / "selection" / "frontend" / "cards.js").as_uri()
    loader_code = (
        f"export async function resolve(spec, ctx, next) {{"
        f" if (spec === '/web/shared/format.js') return {{ shortCircuit: true, url: {json.dumps((ROOT / 'app' / 'web' / 'shared' / 'format.js').as_uri())} }};"
        f" return next(spec, ctx);"
        f" }}"
    )
    loader_url = "data:text/javascript," + loader_code
    script = f"""
import assert from 'node:assert/strict';
import {{ register }} from 'node:module';
register({json.dumps(loader_url)});
const {{ sectorCell }} = await import({json.dumps(cells_url)});
const {{ stockCardHtml }} = await import({json.dumps(cards_url)});

const hObj = sectorCell({{ code: '881129.TI', name: '通信设备', regime: '多' }}, null, {{ n: '光模块', src: 'hot', d5: 1.5, m: 42 }}, null);
assert.ok(hObj.includes('通信设备') && hObj.includes('多') && hObj.includes('光模块'));
assert.ok(!hObj.includes('<span class="mut">—</span>'));

const hStr = sectorCell('电力', null, null, null);
assert.ok(hStr.includes('电力'));
assert.ok(!hStr.includes('<span class="mut">—</span>'));

const S = {{ poolSet: new Set(), livePct: {{}}, score: {{ state: 'none', map: {{}} }}, hints: {{ state: 'none', map: {{}} }}, pc: {{ state: 'idle', map: {{}} }}, zgClean: true }};
const card = stockCardHtml({{
  code: '300308.SZ', code6: '300308', name: '中际旭创', pct: 2.5, price: 150.0, vol_ratio: 1.8, mcap_yi: 1800,
  sector: {{ code: '881129.TI', name: '通信设备', regime: '多' }},
  concept: {{ n: '光模块', src: 'hot', d5: 1.2, m: 40 }},
  badges: [{{ label: '多头', cls: 'r', desc: '趋势多头' }}],
}}, S, () => true);
assert.ok(card.includes('通信设备') && card.includes('光模块') && card.includes('多头'));
console.log('SEL_SECTOR_CELL_OK');
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "SEL_SECTOR_CELL_OK" in proc.stdout


