# -*- coding: utf-8 -*-
"""sector 前端 onSimClockChange 静默刷新（不闪 is-loading，换日清缓存）单测。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
JSDOM_API = ROOT.parent.parent / "node_modules" / "jsdom" / "lib" / "api.js"


def test_sector_on_sim_clock_change_silent_flow_and_day_reload() -> None:
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "sector" / "frontend.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()
    script = f"""
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.getComputedStyle = dom.window.getComputedStyle;

const calls = [];
const api = {{
  async get(p) {{
    calls.push(p);
    if (p === '/catalog') return {{ l2: [{{ code: '881101.TI', name: '种植业', level: 'L2', l1: '农林牧渔' }}], l3: [], concept: [], index: [] }};
    if (p === '/mainline') return {{ ok: true, items: [], active: [] }};
    if (p.startsWith('/rank_recent')) return {{ dates: ['2026-12-10', '2026-12-11'], codes: ['881101.TI'], share: [[1.0], [1.2]], amv: [[10], [12]], ma10: [[9], [10]], pct: [[0.5], [1.1]] }};
    if (p.startsWith('/board_flow')) return {{ flow_calc: {{ '881101.TI': 1.2 }}, real_pct: {{ '881101.TI': 1.5 }}, real_pct_live: true, real_pct_date: '2026-12-11', live_phase: 'intraday' }};
    return {{}};
  }},
}};

const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
let sawLoading = false;
const origAdd = card.body.classList.add.bind(card.body.classList);
card.body.classList.add = (...cls) => {{ if (cls.includes('is-loading')) sawLoading = true; return origAdd(...cls); }};

const n0 = calls.length;
await card.onSimClockChange({{ dateChanged: false, revealChanged: false }});
const sameDayCalls = calls.slice(n0);

const n1 = calls.length;
await card.onSimClockChange({{ dateChanged: true, revealChanged: false }});
const dayCalls = calls.slice(n1);

await card.unmount();
console.log(JSON.stringify({{
  sawLoading,
  sameDayHasFlow: sameDayCalls.some((c) => c.startsWith('/board_flow')),
  sameDayNoRankRecent: !sameDayCalls.some((c) => c.startsWith('/rank_recent')),
  dayHasRankRecent: dayCalls.some((c) => c.startsWith('/rank_recent')),
  dayHasMainline: dayCalls.includes('/mainline'),
}}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["sawLoading"] is False, "回放刷新绝不得添加 is-loading 闪烁"
    assert out["sameDayHasFlow"] is True
    assert out["sameDayNoRankRecent"] is True
    assert out["dayHasRankRecent"] is True
    assert out["dayHasMainline"] is True
