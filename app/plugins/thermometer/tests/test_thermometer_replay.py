# -*- coding: utf-8 -*-
"""thermometer 回放态广度与前端日频节流单测。"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import sim_clock  # noqa: E402
from app.plugins.thermometer import breadth as B  # noqa: E402


class _Bar:
    def __init__(self, t: dt.datetime, o: float, h: float, l: float, c: float, amount: float = 0.0) -> None:
        self.time = t
        self.open = o
        self.high = h
        self.low = l
        self.close = c
        self.amount = amount


class _ReplayQuotes:
    def __init__(self, m_map: Dict[str, List[_Bar]], d_map: Dict[str, List[_Bar]]) -> None:
        self._m = m_map
        self._d = d_map
        self.minute_calls: List[str] = []
        self.daily_calls: List[str] = []

    def minute_bars(self, glb: str, count: int = 241) -> List[_Bar]:
        self.minute_calls.append(glb)
        return list(self._m.get(glb, ()))

    def daily_bars(self, glb: str, count: int = 6) -> List[_Bar]:
        self.daily_calls.append(glb)
        return list(self._d.get(glb, ()))


class _FakeCtx:
    def __init__(self, quotes: Any = None) -> None:
        self._quotes = quotes
        self.sim = sim_clock

    @property
    def quotes(self) -> Any:
        if self._quotes is None:
            raise PermissionError("no quotes")
        return self._quotes


def test_replay_breadth_880_reads_minute_and_prev_daily_without_mem_cache() -> None:
    B.reset_breadth_cache()
    t0931 = dt.datetime(2026, 12, 11, 9, 31)
    t1030 = dt.datetime(2026, 12, 11, 10, 30)
    prev_day = dt.datetime(2026, 12, 10, 15, 0)
    quotes = _ReplayQuotes(
        m_map={
            "sh880005": [
                _Bar(t0931, 3000.0, 5583.0, 180.0, 2900.0, 2.1e11),
                _Bar(t1030, 3100.0, 3300.0, 120.0, 3200.0, 3.4e11),
            ],
            "sh880006": [
                _Bar(t0931, 30.0, 35.0, 28.0, 32.0, 0.0),
                _Bar(t1030, 55.0, 62.0, 50.0, 60.0, 0.0),
            ],
        },
        d_map={
            "sh880005": [_Bar(prev_day, 2500.0, 5580.0, 2900.0, 2900.0, 1.5e12)],
            "sh880006": [_Bar(prev_day, 8.0, 50.0, 45.0, 45.0, 0.0)],
        },
    )
    ctx = _FakeCtx(quotes=quotes)
    sc = sim_clock.SimContext(mode="replay", session_id="s1", as_of_date="20261211", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sc):
        res = B.build_breadth_880(ctx)

    assert "sim_sealed" not in res
    assert res["today"]["date"] == "20261211"
    assert res["today"]["up"] == 3200
    assert res["today"]["flat"] == 120
    assert res["today"]["total"] == 5583
    assert res["today"]["down"] == 5583 - 3200 - 120
    assert res["today"]["limit_up"] == 60
    assert res["today"]["amount"] == pytest.approx(5.5e11)
    assert res["prev"]["date"] == "20261210"
    assert res["prev"]["up"] == 2900
    assert res["prev"]["down"] == 2500
    assert res["prev"]["flat"] == 180
    assert res["prev"]["limit_up"] == 45
    assert res["prev"]["limit_down"] == 8
    assert B._BREADTH_MEM_CACHE == {}


def test_replay_breadth_880_degrades_gracefully_without_quotes() -> None:
    ctx = _FakeCtx(quotes=None)
    sc = sim_clock.SimContext(mode="replay", session_id="s1", as_of_date="20261211", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sc):
        res = B.build_breadth_880(ctx)

    assert res["sim_sealed"] is True
    assert res["today"]["date"] == "20261211"
    assert res["today"]["up"] is None
    assert res["prev"]["up"] is None


def test_thermometer_frontend_skips_same_day_tick_and_reloads_on_date_change() -> None:
    repo = ROOT.parent.parent
    jsdom_api = repo / "node_modules" / "jsdom" / "lib" / "api.js"
    if not jsdom_api.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "thermometer" / "frontend.js").as_uri()
    jsdom_url = jsdom_api.as_uri()
    script = f"""
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.SVGElement = dom.window.SVGElement;
globalThis.getComputedStyle = dom.window.getComputedStyle;
const calls = [];
const api = {{
  async get(p) {{
    calls.push(p);
    if (p.startsWith('/api/p/emotion/payload')) return {{ today: {{ date: '2026-12-11', score: 52 }}, history: [{{ date: '2026-12-10', score: 48 }}, {{ date: '2026-12-11', score: 52 }}] }};
    if (p === '/api/panic') return {{ ok: true, trade_date: '2026-12-11', value: 40, series: [] }};
    if (p === '/meta') return {{ ok: true, store: {{ rows: 60 }} }};
    return {{ ok: true }};
  }},
}};
const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
const afterMount = calls.length;
await card.onSimClockChange({{ dateChanged: false, revealChanged: false }});
const afterSameDay = calls.length;
await card.onSimClockChange({{ dateChanged: true, revealChanged: false }});
const afterDateChange = calls.length;
await card.unmount();
console.log(JSON.stringify({{ afterMount, afterSameDay, afterDateChange }}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["afterMount"] >= 3
    assert out["afterSameDay"] == out["afterMount"], "同日 1m 推进应 0 请求"
    assert out["afterDateChange"] > out["afterSameDay"], "换日应静默重拉"
