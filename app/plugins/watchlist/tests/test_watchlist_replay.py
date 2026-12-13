# -*- coding: utf-8 -*-
"""watchlist 前端 onSimClockChange 原地 patch 表格行现价/涨跌幅单测。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
JSDOM_API = ROOT.parent.parent / "node_modules" / "jsdom" / "lib" / "api.js"


def test_watchlist_on_sim_clock_change_patches_price_cells_in_place() -> None:
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "watchlist" / "frontend.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()
    web_base = (ROOT / "app" / "web").as_uri()
    loader_code = (
        f"export async function resolve(spec, ctx, next) {{"
        f" if (spec.startsWith('/web/')) return {{ shortCircuit: true, url: {json.dumps(web_base)} + spec.slice(4) }};"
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
localStorage.setItem('wl_view_v1', 'list');
localStorage.setItem('wl_mode_v1', 'eod');

let px = 10.0, chg = 1.0;
const paths = [];
const api = {{
  async get(p) {{
    paths.push(p);
    if (p.startsWith('/api/p/watchlist/enriched')) {{
      return {{
        quote_asof: '2026-12-11 10:30:00',
        stats: {{ total: 1, stocks: 1, sectors: 0 }},
        groups: [{{ id: 'stock_default', name: '默认自选', kind: 'stock', count: 1 }}],
        items: [{{
          code: '600519.SH', name: '贵州茅台', kind: 'stock', group: 'stock_default', order: 0,
          quote_source: 'live',
          quote: {{ price: px, change_pct: chg }},
        }}],
      }};
    }}
    if (p.startsWith('/levels')) return {{ items: [] }};
    if (p.startsWith('/api/p/score/hints_map')) return {{ ok: true, available: false, map: {{}} }};
    return {{}};
  }},
}};

const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
await new Promise((r) => setTimeout(r, 20));
const rowBefore = host.querySelector('tbody tr.wl-tr[data-code="600519.SH"]');

px = 10.88;
chg = 8.80;
await card.onSimClockChange({{ dateChanged: false, revealChanged: false }});
const rowAfter = host.querySelector('tbody tr.wl-tr[data-code="600519.SH"]');
const priceTxt = rowAfter.querySelector('.wl-px-main').textContent;
const chgTxt = rowAfter.querySelector('.wl-px-chg').textContent;
const usedLive = paths.some((p) => p === '/api/p/watchlist/enriched?mode=live');
await card.unmount();
console.log(JSON.stringify({{
  sameRowNode: rowBefore === rowAfter,
  priceTxt, chgTxt, usedLive,
}}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["sameRowNode"] is True, "行集合未变时必须原地 patch 现价/涨跌幅不重建 DOM"
    assert out["priceTxt"] == "10.88"
    assert "+8.80%" in out["chgTxt"]
    assert out["usedLive"] is True
