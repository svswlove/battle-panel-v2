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
    if (p === '/api/panic') return {{
      ok: true, value: 42 - frame * 5, state: '正常', mode: 'live', trade_date: '20261211',
      asof: '2026-12-11 09:3' + frame + ':00', window: 250, source: 'sim:eltdx-1m(2d)',
      items: [
        {{ key: 'limit_down', label: '跌停占比', unit: '%', value: null, count: null, percentile: null }},
        {{ key: 'up_ratio', label: '上涨占比', unit: '%', value: 40, count: 2000, percentile: 45 }},
        {{ key: 'median', label: '全A中位涨跌', unit: '%', value: -0.4, count: null, percentile: 40 }},
      ],
      series: [],
      intraday_series: [
        {{ t: '09:31', value: 37, state: '正常', up_pct: 40, limit_down: null, limit_down_pct: null, median_pct: -0.4 }},
      ],
    }};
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
const firstCell = host.querySelector('.ig-cell');
const cellCtx = firstCell ? {{
  ctx: firstCell.getAttribute('data-ctx'),
  code: firstCell.getAttribute('data-code'),
  name: firstCell.getAttribute('data-name'),
}} : null;

// 切换到「板块轨迹」子 Tab，验证回放步进不重置子 Tab
const sectorTab = host.querySelector('[data-wb-tab="sector"]');
if (sectorTab) sectorTab.click();

// 注入 2026 脏日K/量比基准，验证同日推进不清空、换日/揭晓彻底清空防未来函数泄露
card._it.grid.kBars['000300.SH'] = {{ ok: true, bars: [{{ date: '20261211', close: 3999 }}] }};
card._it.grid.base['000300.SH'] = [1e11];
card._it.grid.baseDate = '20261211';

const callsBeforeTick = calls.length;
frame = 2;
await card.onSimClockChange({{ dateChanged: false, revealChanged: false }});
const tickCalls = calls.slice(callsBeforeTick);
const hs300PctFrame2 = card._it.hero.aSeries['000300.SH'] ? card._it.hero.aSeries['000300.SH'].lastPct : null;
const panicValAfterTick = card._it.panic ? card._it.panic.value : null;
const activeTabBtn = host.querySelector('[data-wb-tab][aria-selected="true"]');
const activeTabAfterTick = activeTabBtn ? activeTabBtn.getAttribute('data-wb-tab') : '';
const keptKBarsOnSameDay = !!card._it.grid.kBars['000300.SH'];

const callsBeforeDay = calls.length;
frame = 3;
await card.onSimClockChange({{ dateChanged: true, revealChanged: false }});
const dayCalls = calls.slice(callsBeforeDay);
const clearedKBarsOnDateChange = !card._it.grid.kBars['000300.SH'];
const clearedBaseOnDateChange = !card._it.grid.base['000300.SH'] && card._it.grid.baseDate === '';

// 验证 revealChanged 同样清空 grid 缓存
card._it.grid.kBars['000300.SH'] = {{ ok: true, bars: [{{ date: '20261211', close: 3999 }}] }};
card._it.grid.base['000300.SH'] = [1e11];
card._it.grid.baseDate = '20261211';
await card.onSimClockChange({{ dateChanged: false, revealChanged: true }});
const clearedOnReveal = !card._it.grid.kBars['000300.SH'] && !card._it.grid.base['000300.SH'] && card._it.grid.baseDate === '';

await card.unmount();
console.log(JSON.stringify({{
  rFootText,
  heroGlobalErr,
  hs300PctFrame1,
  hs300PctFrame2,
  panicValAfterTick,
  cellCtx,
  keptKBarsOnSameDay,
  clearedKBarsOnDateChange,
  clearedBaseOnDateChange,
  clearedOnReveal,
  activeTabAfterTick,
  tickSkippedDaily: !tickCalls.some((c) => c.startsWith('/index-series') || c.startsWith('/global-indices')),
  tickHasPanic: tickCalls.includes('/api/panic'),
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
    assert out["panicValAfterTick"] == 32, "同日推进必须静默刷新 /api/panic 更新恐慌读数"
    assert out["cellCtx"] and out["cellCtx"]["ctx"] == "stock" and out["cellCtx"]["code"] and out["cellCtx"]["name"]
    assert out["keptKBarsOnSameDay"] is True
    assert out["clearedKBarsOnDateChange"] is True and out["clearedBaseOnDateChange"] is True
    assert out["clearedOnReveal"] is True
    assert out["activeTabAfterTick"] == "sector", "回放步进不得重置当前子 Tab"
    assert out["tickSkippedDaily"] is True
    assert out["tickHasPanic"] is True
    assert out["tickHasIntraday"] is True
    assert out["dayFetchedDaily"] is True
    assert out["amvPosts"] == 0, "回放态不得发 POST /api/amv_refresh"


def test_panic_2dim_intraday_curve_hover_and_empty_state() -> None:
    """panic.js 在回放态 2 维口径（limit_down=null）下单点/多点曲线、悬停与空态无 NaN、无误导文案。"""
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    panic_url = (ROOT / "app" / "plugins" / "intraday" / "frontend" / "panic.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()
    script = f"""
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="p1"></div><div id="p2"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
localStorage.setItem('it_panic_view', 'today');

const P = await import({json.dumps(panic_url)});
const pLive = {{
  ok: true, value: 18.4, state: '冰点', mode: 'live', trade_date: '20261211',
  asof: '2026-12-11 09:32:00', window: 250, source: 'sim:eltdx-1m(2d)',
  items: [
    {{ key: 'limit_down', label: '跌停占比', unit: '%', value: null, count: null, percentile: null }},
    {{ key: 'up_ratio', label: '上涨占比', unit: '%', value: 21.5, count: 1080, percentile: 16.0 }},
    {{ key: 'median', label: '全A中位涨跌', unit: '%', value: -1.65, count: null, percentile: 20.8 }},
    {{ key: 'amount', label: '量能（成交额/昨日）', unit: '×', value: 1.15, count: null, percentile: 70.0, confirm: '放量确认', kind: 'forecast', active: false, state: 'in' }},
  ],
  series: [],
  intraday_series: [
    {{ t: '09:31', value: 22.1, state: '冰点', up_pct: 25.0, limit_down: null, limit_down_pct: null, median_pct: -1.1 }},
    {{ t: '09:32', value: 18.4, state: '冰点', up_pct: 21.5, limit_down: null, limit_down_pct: null, median_pct: -1.65 }},
  ],
}};
const el1 = document.getElementById('p1');
el1.innerHTML = P.panicHtml(pLive, null);
P.bindPanicCursor(el1, pLive, null, null);
const svg = el1.querySelector('svg.it-pdchart');
svg.getBoundingClientRect = () => ({{ left: 0, width: 600, top: 0, height: 150 }});
svg.dispatchEvent(new dom.window.MouseEvent('mousemove', {{ bubbles: true, clientX: 40 }}));
const tipText = (el1.querySelector('.it-pc-tip') || {{}}).textContent || '';
const html1 = el1.innerHTML;

const pEmpty = {{ ...pLive, mode: 'closed', intraday_series: [] }};
const el2 = document.getElementById('p2');
el2.innerHTML = P.panicHtml(pEmpty, null);
const emptyText = (el2.querySelector('.it-pday-empty') || {{}}).textContent || '';

console.log(JSON.stringify({{
  hasNaN: html1.includes('NaN') || tipText.includes('NaN'),
  hasBadDashPct: html1.includes('—%'),
  hasCurve: !!svg && html1.includes('当日走势 2 点'),
  tipHasDashLd: tipText.includes('跌停 —') && tipText.includes('占比 —'),
  emptyNoLegacyDate: !emptyText.includes('2026-11-18') && emptyText.includes('当日走势暂无记录'),
}}));
"""
    out = _run_node(script)
    assert out["hasNaN"] is False
    assert out["hasBadDashPct"] is False
    assert out["hasCurve"] is True
    assert out["tipHasDashLd"] is True
    assert out["emptyNoLegacyDate"] is True
