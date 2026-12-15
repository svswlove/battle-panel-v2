# -*- coding: utf-8 -*-
"""review 前端 onSimClockChange 纯日频门禁（同日 1m 0 请求，换日静默重拉）单测。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
JSDOM_API = ROOT.parent.parent / "node_modules" / "jsdom" / "lib" / "api.js"


def test_review_on_sim_clock_change_skips_same_day_reloads_on_date_change() -> None:
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    fe_src = (ROOT / "app" / "plugins" / "review" / "frontend.js").read_text(encoding="utf-8")
    assert "async onSimClockChange(ev)" in fe_src
    # review/frontend.js imports `/web/shared/*`, so test via tiny loader hook or inline Node loader
    shared_base_uri = (ROOT / "app" / "web" / "shared").as_uri().rstrip("/") + "/"
    loader_code = (
        f"export async function resolve(spec, ctx, next) {{"
        f" if (spec.startsWith('/web/shared/')) return {{ shortCircuit: true, url: {json.dumps(shared_base_uri)} + spec.slice('/web/shared/'.length) }};"
        f" return next(spec, ctx);"
        f" }}"
    )
    loader_url = "data:text/javascript," + loader_code
    fe_url = (ROOT / "app" / "plugins" / "review" / "frontend.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()
    script = f"""
import {{ register }} from 'node:module';
register({json.dumps(loader_url)});
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.location = dom.window.location;
globalThis.MutationObserver = dom.window.MutationObserver;
globalThis.CustomEvent = dom.window.CustomEvent;

const calls = [];
let day = '2026-12-10';
const api = {{
  async get(p) {{
    calls.push(p);
    return {{ paper: true, degraded: false, file: day + '.md', date: day, mtime_ns: day, html: '<p>' + day + '</p>', css: '', masthead: '', footer: '' }};
  }},
}};
const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
const afterMount = calls.length;
await card.onSimClockChange({{ dateChanged: false, revealChanged: false }});
const afterSameDay = calls.length;
day = '2026-12-11';
await card.onSimClockChange({{ dateChanged: true, revealChanged: false }});
const afterDayChange = calls.length;
const hasNewDay = host.textContent.includes('2026-12-11');
await card.unmount();
console.log(JSON.stringify({{ afterMount, afterSameDay, afterDayChange, hasNewDay }}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["afterMount"] >= 1
    assert out["afterSameDay"] == out["afterMount"], "同日 1m 推进应直接 return（0 请求）"
    assert out["afterDayChange"] > out["afterSameDay"]
    assert out["hasNewDay"] is True
