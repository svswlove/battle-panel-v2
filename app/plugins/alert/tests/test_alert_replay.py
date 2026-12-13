# -*- coding: utf-8 -*-
"""alert 回放态会话沙盒存储、QQ/唤醒隔离与前端横幅单测。"""
from __future__ import annotations

import json
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import sim_clock  # noqa: E402
from app.core.contract import _HOOKS, register_hook  # noqa: E402
from app.plugins.alert import backend as B  # noqa: E402
from app.plugins.alert import store as ST  # noqa: E402


class _SandboxCtx:
    def __init__(self) -> None:
        self.sim = sim_clock
        self.panels: Dict[str, Dict[str, Any]] = {
            "alert_plan_persistent": {
                "meta": {
                    "schema_version": 2,
                    "persistent": True,
                    "trade_date": "20261211",
                    "channels": {"page": True, "sound": True, "qq": True, "auto_pause": True},
                },
                "plans": [],
            },
        }
        self.flow: List[Dict[str, Any]] = []
        self.state_writes: List[Any] = []
        self.quotes = self

    def live_quotes_map(self, codes=None, **_kw: Any) -> Dict[str, Any]:
        return {
            "600519.SH": {
                "code": "600519.SH", "price": 1520.0, "change_pct": 1.33,
                "pre_close": 1500.0, "asof": "2026-12-11 10:30:00",
            },
        }

    def panel_json(self, name: str) -> Dict[str, Any]:
        if name not in self.panels:
            raise FileNotFoundError(name)
        return self.panels[name]

    def panel_write(self, name: str, payload: Dict[str, Any]) -> Path:
        self.panels["alert_plan_persistent"] = json.loads(json.dumps(payload))
        return Path("sim_alerts.json")

    @contextmanager
    def panel_lock(self, name: str, timeout_s: float = 15.0):
        yield

    def jsonl_append(self, name: str, rec: Dict[str, Any], **_kw: Any) -> None:
        self.flow.insert(0, dict(rec))

    def state_write(self, name: str, payload: Dict[str, Any]) -> None:
        self.state_writes.append((name, payload))


def _ep(router, path: str, method: str = "GET"):
    for r in router.routes:
        if getattr(r, "path", None) == path and method in getattr(r, "methods", set()):
            return r.endpoint
    raise AssertionError(f"missing route {method} {path}")


def test_alert_replay_sandbox_isolation_and_qq_lockdown(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _SandboxCtx()
    monkeypatch.setattr(ST, "STORE_FILE", None)
    monkeypatch.setattr(ST, "FLOW_FILE", None)
    prev_hook = _HOOKS.get("sim.alert_flow_read")
    register_hook("sim.alert_flow_read", lambda sim_ctx, n=200, trade_date=None: list(ctx.flow[:n]))
    try:
        sc = sim_clock.SimContext(mode="replay", session_id="s1", as_of_date="20261211", as_of_time="10:30:00")
        router = B.register(ctx)
        list_fn = _ep(router, "/alert/list", "GET")
        write_fn = _ep(router, "/alert/write", "POST")
        dp_fn = _ep(router, "/alert/decision_points", "GET")
        wake_fn = _ep(router, "/alert/wake_switch", "POST")

        with sim_clock.use_sim_context(sc):
            # 1) add alert writes into sandbox with virtual clock timestamp
            r_add = write_fn({"action": "add", "type": "PRICE_ABOVE", "code": "600519.SH", "name": "贵州茅台", "value": 1550.0})
            assert r_add["ok"] is True and r_add["added"] is True
            assert ctx.panels["alert_plan_persistent"]["plans"][0]["created_at"] == "2026-12-11 10:30:00"
            assert ctx.flow and ctx.flow[0]["trade_date"] == "20261211"

            # 2) channels forces qq=False and persists auto_pause
            r_ch = write_fn({"action": "channels", "channels": {"qq": True, "auto_pause": False}})
            assert r_ch["ok"] is True
            assert r_ch["channels"]["qq"] is False
            assert r_ch["channels"]["auto_pause"] is False

            # 3) list reads from sandbox, isolates todo/focus/qq
            doc = list_fn()
            assert doc["ok"] is True
            assert doc["sim_replay"] is True
            assert doc["channels"]["qq"] is False
            assert doc["todo"]["sim_sealed"] is True and doc["todo"]["alerts"] == []
            assert doc["paths"]["store"] == "sim:sandbox"
            assert len(doc["plans"]) == 1
            assert len(doc["flow"]) == 1

            # 4) wake_switch rejected without writing state
            r_wake = wake_fn({"enabled": False})
            assert r_wake["ok"] is False and r_wake["sim_sealed"] is True
            assert ctx.state_writes == []

            # 5) decision_points returns safe sandbox structure
            dp_doc = dp_fn(date=None)
            assert dp_doc["ok"] is True and dp_doc["sim_sealed"] is True
            assert dp_doc["date8"] == "20261211"
            assert dp_doc["hits"]["count"] == 0
    finally:
        if prev_hook is None:
            _HOOKS.pop("sim.alert_flow_read", None)
        else:
            _HOOKS["sim.alert_flow_read"] = prev_hook


def test_alert_frontend_replay_banner_hides_qq_and_syncs_clock() -> None:
    repo = ROOT.parent.parent
    jsdom_api = repo / "node_modules" / "jsdom" / "lib" / "api.js"
    if not jsdom_api.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "alert" / "frontend.js").as_uri()
    jsdom_url = jsdom_api.as_uri()
    script = f"""
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
window.__v2SimShell = {{ isReplay: () => true }};
const calls = [];
const api = {{
  async get(p) {{
    calls.push(p);
    if (p === '/alert/list') {{
      return {{
        ok: true, sim_replay: true, trade_date: '20261211',
        channels: {{ page: true, sound: true, qq: false, auto_pause: true }},
        stats: {{ total: 0, enabled: 0, monitoring: 0, hit_today: 0, closed: 0, by_origin: {{}} }},
        plans: [], groups: [], flow: [], enums: {{ types: [] }},
        todo: {{ alerts: [], todos: [], sim_sealed: true }},
      }};
    }}
    return {{ ok: true, sim_sealed: true, date: '2026-12-11', plan: {{ present: false, count: 0, items: [] }}, hits: {{ count: 0, timeline: [] }}, evaluator: {{ state: 'UNKNOWN' }}, switch: {{ enabled: true, ok: true }} }};
  }},
  async post() {{ return {{ ok: true }}; }},
}};
const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
const banner = host.querySelector('[data-sim-replay-banner="1"]');
const qqBtn = host.querySelector('[data-ch="qq"]');
const autoPauseBtn = host.querySelector('[data-ch="auto_pause"]');
const listCallsBefore = calls.filter((c) => c === '/alert/list').length;
await card.onSimClockChange({{ dateChanged: false }});
const listCallsAfter = calls.filter((c) => c === '/alert/list').length;
await card.unmount();
console.log(JSON.stringify({{
  bannerVisible: !!banner && !banner.hidden,
  bannerText: banner ? banner.textContent : '',
  hasQqBtn: !!qqBtn,
  hasAutoPauseBtn: !!autoPauseBtn,
  listCallsBefore,
  listCallsAfter,
}}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["bannerVisible"] is True
    assert "QQ 已隔离" in out["bannerText"]
    assert out["hasQqBtn"] is False
    assert out["hasAutoPauseBtn"] is True
    assert out["listCallsAfter"] == out["listCallsBefore"] + 1


def test_alert_backend_replay_guards_panel_reads_when_ctx_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(B, "_read_json", lambda path: (calls.append(path) or {"leaked": True}))
    sc = sim_clock.SimContext(mode="replay", session_id="s_none", as_of_date="20261211", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sc):
        assert B._read_quotes_panel(None) == {}
        assert B._read_intraday_panel(None) == {}
    assert calls == [], "回放态即使 ctx=None 也绝不能直读生产 watchlist_quotes/intraday JSON"


def test_alert_frontend_load_seq_and_silent_refresh_keeps_card_menu() -> None:
    repo = ROOT.parent.parent
    jsdom_api = repo / "node_modules" / "jsdom" / "lib" / "api.js"
    if not jsdom_api.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "alert" / "frontend.js").as_uri()
    jsdom_url = jsdom_api.as_uri()
    script = f"""
import assert from 'node:assert/strict';
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
const mkList = (tag) => ({{
  ok: true, trade_date: '20261211',
  channels: {{ page: true, sound: false, qq: false }},
  stats: {{ total: 1, enabled: 1, monitoring: 1, hit_today: 0, closed: 0, by_origin: {{ manual: 1 }} }},
  plans: [{{ dp_id: 'dp1', code: '600519.SH', name: tag, kind: 'PRICE_ABOVE', op: '>', value: 1500, enabled: true, state: 'MONITORING', origin: 'manual' }}],
  groups: [{{ key: '600519.SH', code: '600519.SH', name: tag, exit: 'L2', plans: [{{ dp_id: 'dp1', code: '600519.SH', name: tag, kind: 'PRICE_ABOVE', op: '>', value: 1500, enabled: true, state: 'MONITORING', origin: 'manual' }}] }}],
  flow: [], enums: {{ types: [] }}, todo: {{ alerts: [], todos: [] }},
}});
let listReq = 0, releaseSlow = null;
const api = {{
  async get(p) {{
    if (p === '/alert/list') {{
      listReq += 1;
      if (listReq === 1) return mkList('初始茅台');
      if (listReq === 2) return new Promise((res) => {{ releaseSlow = () => res(mkList('旧慢响应')); }});
      return mkList('新快响应');
    }}
    return {{ ok: true, date: '2026-12-11', plan: {{ present: false, count: 0, items: [] }}, hits: {{ count: 0, timeline: [] }}, evaluator: {{ state: 'UNKNOWN' }}, switch: {{ enabled: true, ok: true }} }};
  }},
  async post() {{ return {{ ok: true }}; }},
}};
const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
const handle = await card.mount(host, {{ api }});
// Open card menu via card's menu button
const moreBtn = host.querySelector('.al-card-more, [data-act="card-menu"], button[title*="更多"]');
let menuOpened = false;
if (moreBtn) {{
  moreBtn.click();
  menuOpened = !!document.querySelector('.al-cmenu');
}}
// Start slow silent load (req 2), then preempt with force load (req 3)
const pSlow = handle.refresh();
const pFast = card._al.load(true);
await pFast;
assert.match(host.textContent, /新快响应/);
releaseSlow();
await pSlow;
assert.match(host.textContent, /新快响应/, 'stale load response must not overwrite newer seq');
// Re-open menu and verify silent refresh (load(false)) preserves open card menu
const moreBtn2 = host.querySelector('.al-card-more, [data-act="card-menu"], button[title*="更多"]');
if (moreBtn2) {{
  moreBtn2.click();
  assert.ok(document.querySelector('.al-cmenu'), 'card menu should open');
  await handle.refresh();
  assert.ok(document.querySelector('.al-cmenu'), 'silent refresh must keep open card menu');
}}
await card.unmount();
console.log('ALERT_FE_V3_OK', menuOpened);
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "ALERT_FE_V3_OK" in proc.stdout

