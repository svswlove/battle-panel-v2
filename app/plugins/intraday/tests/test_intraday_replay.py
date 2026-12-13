# -*- coding: utf-8 -*-
"""intraday 回放态单测：amvrefresh 跳 POST、hero sim_sealed 温柔提示、共享指数逐分钟同步与同日跳日频接口。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
REPO = ROOT.parent.parent
JSDOM_API = REPO / "node_modules" / "jsdom" / "lib" / "api.js"


def _run_node(script: str) -> dict:
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


def test_amvrefresh_skips_in_sim_replay() -> None:
    mod_url = (ROOT / "app" / "plugins" / "intraday" / "frontend" / "amvrefresh.js").as_uri()
    script = f"""
const A = await import({json.dumps(mod_url)});
const now = new Date(2026, 9, 27, 10, 30, 0);
const p1 = A.planRefresh({{ now, alive: true, loading: false, visible: true, replay: true }});
globalThis.__v2SimShell = {{ isReplay: () => true }};
let posts = 0;
const r = A.createRefresher({{
  api: {{ async post() {{ posts += 1; return {{ ok: true }}; }}, async get() {{ return {{}}; }} }},
  now: () => now,
  state: () => ({{ alive: true, loading: false, visible: true, lv: {{}} }}),
}});
const t1 = await r.tick();
delete globalThis.__v2SimShell;
console.log(JSON.stringify({{ p1, t1, posts }}));
"""
    out = _run_node(script)
    assert out["p1"] == {"act": False, "why": "sim-replay"}
    assert out["t1"] == {"act": False, "why": "sim-replay"}
    assert out["posts"] == 0


def test_intraday_replay_hero_sync_sealed_and_same_day_skip() -> None:
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "intraday" / "frontend.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()
    script = f"""
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.AbortController = dom.window.AbortController || AbortController;
window.__v2SimShell = {{ isReplay: () => true }};

const slots = ['09:30', '09:31', '09:32', '09:33'];
let frame = 1;
const calls = [];
const mkIntraday = (code, basePct) => ({{
  ok: true, code, date: '20261211', pre_close: 1000,
  session: {{ start: '09:30', end: '15:00', slots, slot_count: slots.length }},
  points: slots.slice(0, Math.min(frame + 1, slots.length)).map((t, i) => ({{
    t, close: 1000 * (1 + (basePct + i * 0.25) / 100), avg: 1000, volume: 1000, amount: 1e9,
  }})),
  count: Math.min(frame + 1, slots.length),
}});
const api = {{
  async get(p) {{
    calls.push(p);
    if (p === '/api/p/amv/live') return {{ asof: '2026-12-11 09:3' + frame, all: {{ amv: 1, amv_pct: 0.5 }}, holdings: [] }};
    if (p === '/api/panic') return {{ ok: true, value: 42, state: '正常', series: [] }};
    if (p === '/api/p/thermometer/breadth_880') return {{ today: {{ date: '20261211', up: 3000, down: 2000, limit_up: 50, amount: 5e11 }}, prev: {{}} }};
    if (p === '/api/intraday.json') return {{
      market_quotes: [
        {{ code: '880008.SH', name: '全A', price: 1005, change_pct: 0.5 }},
        {{ code: '000300.SH', name: '沪深300', price: 3800, change_pct: 0.4 * frame }},
        {{ code: '000016.SH', name: '上证50', price: 2600, change_pct: 0.3 * frame }},
        {{ code: '000905.SH', name: '中证500', price: 5400, change_pct: 0.2 * frame }},
        {{ code: '399006.SZ', name: '创业板', price: 2100, change_pct: 0.6 * frame }},
        {{ code: '000688.SH', name: '科创50', price: 1000, change_pct: 0.7 * frame }},
      ],
      market_turnover: {{ total_amount: 5e11, prev_time_source: 'qmt-1m', series_today: [], series_prev: [] }},
    }};
    if (p.startsWith('/index-series')) return {{ ok: true, rows: [] }};
    if (p.startsWith('/global-indices')) return {{ ok: false, sim_sealed: true, detail: 'sealed' }};
    if (p.startsWith('/api/p/kline/intraday_multi/')) return {{ ok: true, days: [] }};
    if (p.startsWith('/api/p/kline/intraday/')) {{
      const code = decodeURIComponent(p.slice('/api/p/kline/intraday/'.length));
      return mkIntraday(code, frame * 0.5);
    }}
    if (p === '/summary') return {{ ok: false, sim_sealed: true }};
    return {{}};
  }},
  async post(p) {{ calls.push('POST:' + p); return {{ ok: true }}; }},
}};

const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
await new Promise((r) => setTimeout(r, 40));

// 验证外盘 sim_sealed 温柔提示且无红错
const rFootText = (host.querySelector('[data-hero-ft="R"]') || {{}}).textContent || '';
const heroGlobalErr = card._it.hero.globalErr;
const hs300PctFrame1 = card._it.hero.aSeries['000300.SH'] ? card._it.hero.aSeries['000300.SH'].lastPct : null;

// 切换到「板块轨迹」子 Tab，验证回放步进不重置子 Tab
const sectorTab = host.querySelector('[data-wb-tab="sector"]');
if (sectorTab) sectorTab.click();

const callsBeforeTick = calls.length;
frame = 2;
await card.onSimClockChange({{ dateChanged: false, revealChanged: false }});
const tickCalls = calls.slice(callsBeforeTick);
const hs300PctFrame2 = card._it.hero.aSeries['000300.SH'] ? card._it.hero.aSeries['000300.SH'].lastPct : null;
const activeTabBtn = host.querySelector('[data-wb-tab][aria-selected="true"]');
const activeTabAfterTick = activeTabBtn ? activeTabBtn.getAttribute('data-wb-tab') : '';

const callsBeforeDay = calls.length;
frame = 3;
await card.onSimClockChange({{ dateChanged: true, revealChanged: false }});
const dayCalls = calls.slice(callsBeforeDay);

await card.unmount();
console.log(JSON.stringify({{
  rFootText,
  heroGlobalErr,
  hs300PctFrame1,
  hs300PctFrame2,
  activeTabAfterTick,
  tickSkippedDaily: !tickCalls.some((c) => c === '/api/panic' || c.startsWith('/index-series') || c.startsWith('/global-indices')),
  tickHasIntraday: tickCalls.includes('/api/intraday.json') && tickCalls.includes('/api/p/amv/live'),
  dayFetchedDaily: dayCalls.includes('/api/panic') && dayCalls.some((c) => c.startsWith('/index-series')),
  amvPosts: calls.filter((c) => c.startsWith('POST:')).length,
}}));
"""
    out = _run_node(script)
    assert "回放态已封存外盘" in out["rFootText"]
    assert out["heroGlobalErr"] == ""
    assert out["hs300PctFrame1"] is not None and out["hs300PctFrame2"] is not None
    assert out["hs300PctFrame2"] != out["hs300PctFrame1"], "第 2 帧起共享指数 000300.SH 必须同步更新"
    assert out["activeTabAfterTick"] == "sector", "回放步进不得重置当前子 Tab"
    assert out["tickSkippedDaily"] is True
    assert out["tickHasIntraday"] is True
    assert out["dayFetchedDaily"] is True
    assert out["amvPosts"] == 0, "回放态不得发 POST /api/amv_refresh"
