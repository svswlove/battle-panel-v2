# -*- coding: utf-8 -*-
"""dashboard 扩展槽（panel:dashboard-slot）与 onSimClockChange 单飞尾帧合并单测。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
JSDOM_API = ROOT.parent.parent / "node_modules" / "jsdom" / "lib" / "api.js"


def test_dashboard_ext_slot_and_singleflight_sim_clock() -> None:
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "dashboard" / "frontend.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()
    script = f"""
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.CustomEvent = dom.window.CustomEvent;

const slotEvents = [];
document.addEventListener('panel:dashboard-slot', (ev) => {{
  slotEvents.push({{
    action: ev.detail.action,
    slotAttr: ev.detail.slotEl ? ev.detail.slotEl.getAttribute('data-slot') : '',
    hidden: ev.detail.slotEl ? ev.detail.slotEl.hidden : null,
    hasRefresh: typeof ev.detail.refresh === 'function',
  }});
}});

let ledgerCalls = 0;
let releaseSlow = null;
const api = {{
  async get(p) {{
    if (p === '/api/ledger?mode=paper') {{
      ledgerCalls += 1;
      if (ledgerCalls === 2) {{
        await new Promise((r) => {{ releaseSlow = r; }});
      }}
      return {{ ok: true, asof: '10:3' + ledgerCalls, account: {{ total_asset: 100000 + ledgerCalls * 100 }}, positions: [], orders: [], conditions: [], trades: [] }};
    }}
    return {{ ok: true }};
  }},
  async post() {{ return {{ ok: true }}; }},
}};

const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
const slotEl = host.querySelector('.db-ext-slot[data-slot="dashboard-toolbar"]');

// 并发触发两次 onSimClockChange：第 2 次合并为尾帧，绝不丢帧
const p1 = card.onSimClockChange({{ dateChanged: false }});
await new Promise((r) => setTimeout(r, 10));
await card.onSimClockChange({{ dateChanged: false }});
if (releaseSlow) releaseSlow();
await p1;
await new Promise((r) => setTimeout(r, 20));

await card.unmount();
console.log(JSON.stringify({{
  slotPresent: !!slotEl,
  slotHidden: slotEl ? slotEl.hidden : null,
  slotEvents,
  ledgerCalls,
}}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["slotPresent"] is True
    assert out["slotHidden"] is True, "无外部插件挂载时扩展槽必须保持 hidden"
    assert [e["action"] for e in out["slotEvents"]] == ["mount", "unmount"]
    assert all(e["slotAttr"] == "dashboard-toolbar" and e["hasRefresh"] for e in out["slotEvents"])
    assert out["ledgerCalls"] == 3, f"应为首载(1)+首tick(2)+合并尾帧(3)，实测 {out['ledgerCalls']}"
