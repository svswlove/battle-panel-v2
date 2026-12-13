# -*- coding: utf-8 -*-
"""V5 全域搜索（dashboard/search + shell_search + dojo_console 边界守卫）单测。"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.contract import find_forbidden_db_usage, find_forbidden_quote_usage  # noqa: E402
from app.plugins.dashboard import root_routes as dash_root  # noqa: E402
from app.plugins.dashboard import search as dash_search  # noqa: E402

JSDOM_API = ROOT.parent.parent / "node_modules" / "jsdom" / "lib" / "api.js"


def _find_node() -> str:
    cand = r"C:\Program Files\nodejs\node.exe"
    if Path(cand).is_file():
        return cand
    found = shutil.which("node")
    return found or ""


def _make_search_ctx(*, global_table: Dict[str, List[Dict[str, Any]]] | None = None,
                     replay: bool = False, boom: bool = False):
    names = {
        "600519": "贵州茅台",
        "300059": "东方财富",
        "002594": "比亚迪",
        "688981": "中芯国际",
        "000700": "模塑科技",
        "002668": "奥马电器",
        "002623": "亚玛顿",
        "999001": "艾迈迪",  # 极端假想 A 股：拼音首字母恰为 amd
    }
    etfs = {
        "510300": "沪深300ETF",
        "513999": "恒生腾讯ETF",
    }
    py = {
        "贵州茅台": {"f": "guizhoumaotai", "i": "gzmt"},
        "东方财富": {"f": "dongfangcaifu", "i": "dfcf"},
        "比亚迪": {"f": "biyadi", "i": "byd"},
        "中芯国际": {"f": "zhongxinguoji", "i": "zxgj"},
        "模塑科技": {"f": "mosukeji", "i": "mskj"},
        "奥马电器": {"f": "aomadianqi", "i": "amdq"},
        "亚玛顿": {"f": "yamadun", "i": "ymd"},
        "艾迈迪": {"f": "aimaidi", "i": "amd"},
        "恒生腾讯ETF": {"f": "hengshengtengxunetf", "i": "hstxetf"},
    }
    table = dict(global_table or {})
    calls: List[tuple[str, int]] = []

    def _search_global(q: str, *, limit: int = 12) -> List[Dict[str, Any]]:
        calls.append((q, limit))
        if boom:
            raise RuntimeError("global index unavailable")
        if replay:
            return []
        key = str(q or "").strip().lower()
        return [dict(item) for item in table.get(key, [])][:limit]

    ctx = types.SimpleNamespace(
        json_read=lambda n: (
            {"names": names, "etfs": etfs} if n == "stock_names"
            else {"items": py} if n == "pinyin_index"
            else {}
        ),
        db_read=lambda *_a, **_k: (_ for _ in ()).throw(FileNotFoundError("no db")),
        quotes=types.SimpleNamespace(search_global_symbols=_search_global),
        sim=types.SimpleNamespace(is_replay=lambda: replay),
        calls=calls,
    )
    return ctx


GLOBAL_FIXTURES: Dict[str, List[Dict[str, Any]]] = {
    "英伟达": [
        {"code": "NVDA.US", "name": "英伟达", "kind": "美股", "market": 74, "ex_code": "NVDA", "exact": True},
        {"code": "NVDL.US", "name": "2倍做多NVDA ETF", "kind": "美股", "market": 74, "ex_code": "NVDL", "exact": False},
        {"code": "NVDD.US", "name": "1倍做空NVDA ETF", "kind": "美股", "market": 74, "ex_code": "NVDD", "exact": False},
    ],
    "nvda": [
        {"code": "NVDA.US", "name": "英伟达", "kind": "美股", "market": 74, "ex_code": "NVDA", "exact": True},
        {"code": "NVDL.US", "name": "2倍做多NVDA ETF", "kind": "美股", "market": 74, "ex_code": "NVDL", "exact": False},
    ],
    "amd": [
        {"code": "AMD.US", "name": "超威半导体", "kind": "美股", "market": 74, "ex_code": "AMD", "exact": True},
        {"code": "AMDL.US", "name": "2倍做多AMD ETF", "kind": "美股", "market": 74, "ex_code": "AMDL", "exact": False},
    ],
    "腾讯": [
        {"code": "00700.HK", "name": "腾讯控股", "kind": "港股", "market": 31, "ex_code": "00700", "exact": False},
        {"code": "TCEHY.US", "name": "腾讯控股ADR", "kind": "美股", "market": 74, "ex_code": "TCEHY", "exact": False},
    ],
    "腾讯控股": [
        {"code": "00700.HK", "name": "腾讯控股", "kind": "港股", "market": 31, "ex_code": "00700", "exact": True},
    ],
    "00700": [
        {"code": "00700.HK", "name": "腾讯控股", "kind": "港股", "market": 31, "ex_code": "00700", "exact": True},
    ],
    "0700": [
        {"code": "00700.HK", "name": "腾讯控股", "kind": "港股", "market": 31, "ex_code": "00700", "exact": True},
    ],
    "比亚迪": [
        {"code": "01211.HK", "name": "比亚迪股份", "kind": "港股", "market": 31, "ex_code": "01211", "exact": True},
        {"code": "00285.HK", "name": "比亚迪电子", "kind": "港股", "market": 31, "ex_code": "00285", "exact": False},
    ],
    "中芯国际": [
        {"code": "00981.HK", "name": "中芯国际", "kind": "港股", "market": 31, "ex_code": "00981", "exact": True},
    ],
}


def test_global_search_nvda_amd_tencent_ranking_and_clean_fields() -> None:
    ctx = _make_search_ctx(global_table=GLOBAL_FIXTURES)

    # 1) 搜 英伟达 / NVDA -> NVDA.US 排第 1，杠杆 ETF 保持在后，输出字段严格 {"code", "name", "kind"}
    for q in ("英伟达", "NVDA", "nvda"):
        res = dash_search.build_search(ctx, q, limit=12)
        assert res["stocks"], q
        assert res["stocks"][0] == {"code": "NVDA.US", "name": "英伟达", "kind": "美股"}
        assert res["stocks"][1]["code"] == "NVDL.US"
        for item in res["stocks"]:
            assert set(item) == {"code", "name", "kind"}

    # 2) 搜 AMD -> AMD.US 排第 1，不被 AMDL.US 或拼音含 amd 的 A 股挤下去
    amd_res = dash_search.build_search(ctx, "AMD", limit=12)["stocks"]
    assert amd_res[0] == {"code": "AMD.US", "name": "超威半导体", "kind": "美股"}
    assert amd_res[1]["code"] == "AMDL.US"
    a_codes = [x["code"] for x in amd_res[2:]]
    assert "999001.SH" in a_codes and "002668.SZ" in a_codes

    # 3) 搜 腾讯 / 腾讯控股 / 00700 / 0700 -> 00700.HK 排第 1（压过恒生腾讯ETF 与 000700.SZ 模塑科技）
    for q in ("腾讯", "腾讯控股", "00700", "0700"):
        tx = dash_search.build_search(ctx, q, limit=12)["stocks"]
        assert tx[0] == {"code": "00700.HK", "name": "腾讯控股", "kind": "港股"}, (q, tx)

    # 搜 6 位 A 股代码 000700 -> A 股 000700.SZ 仍排第 1
    assert dash_search.build_search(ctx, "000700", limit=12)["stocks"][0]["code"] == "000700.SZ"


def test_global_search_a_plus_h_same_name_and_6digit_a_share_priority() -> None:
    ctx = _make_search_ctx(global_table=GLOBAL_FIXTURES)

    # 同名 A+H：中芯国际 -> A 股 688981.SH 第 1，港股 00981.HK 紧随第 2
    smic = dash_search.build_search(ctx, "中芯国际", limit=12)["stocks"]
    assert [x["code"] for x in smic[:2]] == ["688981.SH", "00981.HK"]
    assert smic[0]["kind"] == "股票" and smic[1]["kind"] == "港股"

    # 同名 A+H：比亚迪 -> A 股 002594.SZ 第 1，港股 01211.HK、00285.HK 紧随其后
    byd = dash_search.build_search(ctx, "比亚迪", limit=12)["stocks"]
    assert [x["code"] for x in byd[:3]] == ["002594.SZ", "01211.HK", "00285.HK"]

    # 6 位 A 股代码与纯 A 股名精确命中第 1
    assert dash_search.build_search(ctx, "300059", limit=12)["stocks"][0]["code"] == "300059.SZ"
    assert dash_search.build_search(ctx, "600519", limit=12)["stocks"][0]["code"] == "600519.SH"
    assert dash_search.build_search(ctx, "贵州茅台", limit=12)["stocks"][0]["code"] == "600519.SH"


def test_shell_search_endpoint_dedup_error_tolerance_and_replay_seal() -> None:
    # 1) POST /api/shell/search 直通 + 去重
    dup_table = {
        "nvda": [
            {"code": "NVDA.US", "name": "英伟达", "kind": "美股", "exact": True},
            {"code": "nvda.us", "name": "英伟达重复", "kind": "美股", "exact": False},
        ]
    }
    ctx = _make_search_ctx(global_table=dup_table)
    app = FastAPI()
    app.include_router(dash_root.register_root(ctx), prefix="/api")
    client = TestClient(app)

    body = client.post("/api/shell/search", json={"q": "NVDA", "limit": 12}).json()
    assert [x["code"] for x in body["stocks"]] == ["NVDA.US"]

    # 2) search_global_symbols 抛异常或无 quotes 属性时优雅降级，不影响 A 股
    boom_ctx = _make_search_ctx(global_table=GLOBAL_FIXTURES, boom=True)
    assert dash_search.build_search(boom_ctx, "贵州茅台")["stocks"][0]["code"] == "600519.SH"

    no_quotes_ctx = types.SimpleNamespace(
        json_read=ctx.json_read,
        db_read=ctx.db_read,
    )
    assert dash_search.build_search(no_quotes_ctx, "300059")["stocks"][0]["code"] == "300059.SZ"

    # 3) 回放态封存：不调 search_global_symbols，不泄露外盘标的
    replay_ctx = _make_search_ctx(global_table=GLOBAL_FIXTURES, replay=True)
    r_nvda = dash_search.build_search(replay_ctx, "NVDA", limit=12)
    assert r_nvda["stocks"] == []
    assert replay_ctx.calls == [], "回放态应在插件层即短路拦截外盘检索"
    r_byd = dash_search.build_search(replay_ctx, "比亚迪", limit=12)
    assert [x["code"] for x in r_byd["stocks"]] == ["002594.SZ"]


def test_search_py_passes_arch_and_write_code_guards() -> None:
    src = (ROOT / "app" / "plugins" / "dashboard" / "search.py").read_text(encoding="utf-8")
    assert "eltdx" not in src
    assert find_forbidden_db_usage(src) == []
    assert find_forbidden_quote_usage(src) == []
    for banned in ("json.dump(", ".write_text(", ".mkdir(", 'open("w', "open('w", "UPDATE ", "INSERT INTO"):
        assert banned not in src, banned


def test_shell_search_js_and_dojo_console_js_behaviors() -> None:
    node_exe = _find_node()
    if not node_exe or not JSDOM_API.is_file():
        pytest.skip("node or jsdom unavailable")
    dojo_src = (ROOT / "app" / "plugins" / "sim" / "frontend" / "dojo_console.js").read_text(encoding="utf-8")
    assert len(dojo_src.splitlines()) <= 600, f"dojo_console.js 行数超 600: {len(dojo_src.splitlines())}"

    shell_search_url = (ROOT / "app" / "web" / "shell_search.js").as_uri()
    dojo_url = (ROOT / "app" / "plugins" / "sim" / "frontend" / "dojo_console.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()

    script = f"""
import assert from 'node:assert/strict';
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><body>'
  + '<button id="rail-search"></button>'
  + '<div id="s-panel" hidden><input id="s-input" /><button id="s-close"></button><div id="s-body"></div></div>'
  + '<div id="dojo-host"></div>'
  + '</body></html>', {{ url: 'http://127.0.0.1:8810/' }});

globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
globalThis.HTMLElement = dom.window.HTMLElement;

const fetchCalls = [];
globalThis.fetch = async (url, init) => {{
  const body = init && init.body ? JSON.parse(init.body) : null;
  fetchCalls.push({{ url, body }});
  return {{
    ok: true,
    status: 200,
    async json() {{
      const q = String((body && body.q) || '').toUpperCase();
      if (q === 'AMD') {{
        return {{
          q: 'AMD',
          stocks: [
            {{ code: 'AMD.US', name: '超威半导体', kind: '美股' }},
            {{ code: '002668.SZ', name: '奥马电器', kind: '股票' }},
          ],
          sectors: [],
        }};
      }}
      return {{
        q: (body && body.q) || '',
        stocks: [
          {{ code: 'NVDA.US', name: '英伟达', kind: '美股' }},
          {{ code: '00700.HK', name: '腾讯控股', kind: '港股' }},
          {{ code: '^IXIC', name: '纳斯达克', kind: '外盘' }},
          {{ code: '002594.SZ', name: '比亚迪', kind: '股票' }},
          {{ code: '688981.SH', name: '中芯国际', kind: '股票' }},
          {{ code: '920992.BJ', name: '中科美菱', kind: '股票' }},
        ],
        sectors: [],
      }};
    }},
  }};
}};

const {{ bindSearchController }} = await import({json.dumps(shell_search_url)});
const picked = [];
let battleLaunched = 0;
const el = {{
  railSearch: document.getElementById('rail-search'),
  sPanel: document.getElementById('s-panel'),
  sInput: document.getElementById('s-input'),
  sBody: document.getElementById('s-body'),
  sClose: document.getElementById('s-close'),
}};
const ctl = bindSearchController({{
  el,
  onPickItem: (item, helpers) => {{
    picked.push(item);
    helpers.pushRecent(item);
    helpers.closeSearch();
  }},
  closeSettings: () => {{}},
  onBattleQuery: () => {{}},
  onBattleLaunch: () => {{ battleLaunched += 1; }},
}});

// 1) 搜索渲染出「股票 / ETF / 外盘」且按 Enter 直接选中首行 NVDA.US
ctl.openSearch();
el.sInput.value = 'NVDA';
el.sInput.dispatchEvent(new dom.window.Event('input'));
await new Promise((r) => setTimeout(r, 220));
assert.ok(el.sBody.innerHTML.includes('股票 / ETF / 外盘'), '分区标题应更新为 股票 / ETF / 外盘');
const enterEv = new dom.window.KeyboardEvent('keydown', {{ key: 'Enter', bubbles: true, cancelable: true }});
el.sInput.dispatchEvent(enterEv);
assert.equal(enterEv.defaultPrevented, true);
assert.equal(picked.length, 1);
assert.deepEqual(picked[0], {{ code: 'NVDA.US', name: '英伟达', kind: '美股' }});
assert.equal(el.sPanel.hidden, true);

// 2) 快速输入 AMD 并立即按 Enter（防抖未触发且面板尚处于最近搜索 NVDA.US）-> 冲刷搜索并选中 AMD.US 而非旧最近搜索
ctl.openSearch();
assert.ok(el.sBody.innerHTML.includes('最近搜索'));
el.sInput.value = 'AMD';
el.sInput.dispatchEvent(new dom.window.Event('input'));
el.sInput.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Enter', bubbles: true, cancelable: true }}));
await new Promise((r) => setTimeout(r, 40));
assert.equal(picked.length, 2);
assert.deepEqual(picked[1], {{ code: 'AMD.US', name: '超威半导体', kind: '美股' }});

// 3) Battle 彩蛋查询按 Enter 仍走 onBattleLaunch，不误触首行选股
ctl.openSearch();
el.sInput.value = 'battle';
el.sInput.dispatchEvent(new dom.window.Event('input'));
el.sInput.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Enter', bubbles: true, cancelable: true }}));
assert.equal(battleLaunched, 1);
assert.equal(picked.length, 2);

// 4) 模拟道场 dojo_console.js 选股搜索传 limit=20 且严密过滤掉 .US / .HK / 外盘指数，仅留沪深北 A 股/ETF
const {{ createDojoConsole }} = await import({json.dumps(dojo_url)});
const started = [];
const dojo = createDojoConsole({{
  getModel: () => ({{ fixedMode: 'daily', scenarios: [], session: null }}),
  actions: {{
    onStartFreeStock: (arg) => started.push(arg),
    onNextRandom: () => {{}},
  }},
}});
fetchCalls.length = 0;
const mounted = dojo.mount(document.getElementById('dojo-host'), {{}});
document.querySelector('[data-dc-act="toggle-picker"]').click();
const dInp = document.querySelector('[data-dc="search"]');
dInp.value = '比亚迪';
dInp.dispatchEvent(new dom.window.Event('input'));
await new Promise((r) => setTimeout(r, 210));

assert.equal(fetchCalls.length, 1);
assert.equal(fetchCalls[0].body.limit, 20);
const ddHtml = document.querySelector('[data-dc="dd"]').innerHTML;
assert.ok(!ddHtml.includes('NVDA.US') && !ddHtml.includes('00700.HK') && !ddHtml.includes('^IXIC'));
assert.ok(ddHtml.includes('002594.SZ') && ddHtml.includes('688981.SH') && ddHtml.includes('920992.BJ'));
dInp.dispatchEvent(new dom.window.KeyboardEvent('keydown', {{ key: 'Enter', bubbles: true, cancelable: true }}));
assert.equal(started.length, 1);
assert.equal(started[0].tsCode, '002594.SZ');
mounted.unmount();
console.log('ALL_OK');
"""
    proc = subprocess.run(
        [node_exe, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert "ALL_OK" in proc.stdout
