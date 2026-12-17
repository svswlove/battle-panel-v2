# -*- coding: utf-8 -*-
"""shell.js 侧栏导航由 manifest.nav 驱动（兜底保留壳内 NAV）契约与 Node 实跑测试。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import main as core_main  # noqa: E402
from app.core.contract import CORE_VERSION  # noqa: E402

SHELL_JS = ROOT / "app" / "web" / "shell_nav.js"
NODE_BIN = shutil.which("node")


def _extract_js_nav_runtime(src: str) -> str:
    """从 shell.js 抽出 NAV / DEFAULT_NAV_ICON / railIcon / navItems / flattenCards 真代码。"""
    m_nav = re.search(r"const NAV = \[[\s\S]*?\n\];", src)
    assert m_nav, "shell.js 找不到 NAV 定义"

    def _func(name: str) -> str:
        m = re.search(
            rf"(?:const DEFAULT_NAV_ICON =[^\n]*\n+)?function {name}\b[\s\S]*?\n\}}",
            src,
        )
        assert m, f"shell.js 找不到 function {name}"
        return m.group(0)

    return "\n\n".join([
        m_nav.group(0),
        _func("railIcon"),
        _func("navItems"),
        _func("flattenCards"),
    ])


def _run_node_nav(plugins_payload: list[dict]) -> list[dict]:
    assert NODE_BIN, "需要 node 来实跑 shell.js navItems/flattenCards"
    rt = _extract_js_nav_runtime(SHELL_JS.read_text(encoding="utf-8"))
    script = (
        f"{rt}\n"
        f"const plugins = {json.dumps(plugins_payload, ensure_ascii=False)};\n"
        "const items = navItems(flattenCards(plugins));\n"
        "process.stdout.write(JSON.stringify(items.map(it => ({...it, svg: railIcon(it.icon)}))));\n"
    )
    proc = subprocess.run(
        [NODE_BIN, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(proc.stdout)


def _mk_plugin(root: Path, pid: str, *, card_id: str | None = None, nav: dict | None = None) -> None:
    pdir = root / pid
    pdir.mkdir(parents=True, exist_ok=True)
    cid = card_id or f"{pid}.main"
    manifest = {
        "manifest_version": 1,
        "id": pid,
        "name": pid,
        "version": "0.1.0",
        "min_core_version": CORE_VERSION,
        "enabled": True,
        "kind": "domain",
        "backend": {"module": "backend", "entry": "register", "timeout_ms": 5000, "permissions": []},
        "frontend": {"module": "frontend.js", "cards": [{"id": cid, "title": pid, "slot": "main", "order": 10}]},
        "data": {"read": [], "panel": [], "json": [], "lib": [], "write": []},
        "config": {},
        "depends": [],
    }
    if nav is not None:
        manifest["nav"] = nav
    (pdir / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (pdir / "backend.py").write_text(
        "from fastapi import APIRouter\n"
        "def register(ctx):\n"
        "    return APIRouter()\n",
        encoding="utf-8",
    )
    (pdir / "frontend.js").write_text("export function mount() {}\n", encoding="utf-8")


@pytest.mark.skipif(not NODE_BIN, reason="node unavailable")
def test_shell_nav_registers_tab_from_manifest_without_editing_shell_js(tmp_path: Path) -> None:
    """不改 shell.js，仅靠插件 manifest.nav 即可注册并排序新侧栏页签，且可覆盖兜底条目。"""
    pdir = tmp_path / "plugins"
    _mk_plugin(pdir, "dashboard")
    _mk_plugin(pdir, "alert", nav={"label": "自定义预警", "icon": "", "order": 20})
    _mk_plugin(
        pdir,
        "hello_tab",
        nav={"label": "演示页签", "icon": "<rect x='4' y='4' width='16' height='16'/>", "order": 25},
    )
    _mk_plugin(pdir, "intraday")

    app = core_main.create_app(plugins_dir=pdir)
    plugins = TestClient(app).get("/_plugins").json()["plugins"]
    items = _run_node_nav(plugins)

    keys = [it["key"] for it in items]
    assert keys == [
        "intraday::intraday.main",
        "alert::alert.main",
        "hello_tab::hello_tab.main",
        "dashboard::dashboard.main",
    ]
    by_key = {it["key"]: it for it in items}
    assert by_key["hello_tab::hello_tab.main"]["label"] == "演示页签"
    assert "<rect" in by_key["hello_tab::hello_tab.main"]["svg"]
    # 空 icon 自动落默认圆圈 SVG，且无重复项
    assert by_key["alert::alert.main"]["label"] == "自定义预警"
    assert "<circle" in by_key["alert::alert.main"]["svg"]


EXPECTED_RAIL_KEYS = [
    "intraday::intraday.main",
    "thermometer::thermometer.main",
    "sector::sector.board",
    "daxiao::daxiao.main",
    "watchlist::watchlist.main",
    "selection::selection.main",
    "review::review.main",
    "dashboard::dashboard.main",
    "agent_arena::agent_arena.main",
    "alert::alert.main",
    "ops::ops.main",
]

EXPECTED_RAIL_LABELS = [
    "盘中",
    "温度计",
    "板块",
    "估值",
    "自选",
    "选股",
    "复盘",
    "模拟道场",
    "竞技场",
    "预警",
    "后台",
]

EXPECTED_SUBTABS = {
    "intraday::intraday.main": [
        {"key": "intraday::intraday.main", "label": "盘中"},
        {"key": "event::event.main", "label": "事件"},
    ],
    "sector::sector.board": [
        {"key": "sector::sector.board", "label": "板块"},
        {"key": "concept::concept.main", "label": "概念"},
    ],
    "daxiao::daxiao.main": [
        {"key": "daxiao::daxiao.main", "label": "大霄观测台"},
        {"key": "valuation::valuation.main", "label": "个股估值"},
    ],
    "selection::selection.main": [
        {"key": "selection::selection.main", "label": "选股"},
        {"key": "perfect_chart::perfect_chart.main", "label": "完美图"},
    ],
    "dashboard::dashboard.main": [
        {"key": "dashboard::dashboard.main", "label": "仪表盘"},
        {"key": "sim::sim.main", "label": "模拟道场"},
    ],
}


@pytest.mark.skipif(not NODE_BIN, reason="node unavailable")
def test_live_plugins_keep_exact_14_nav_tabs_in_order() -> None:
    """现网插件通过 /_plugins 传给 shell_nav.js navItems，精确输出 10 项侧栏（8 主 + 2 底部工具）与 5 组复合 subTabs。"""
    plugins = TestClient(core_main.create_app()).get("/_plugins").json()["plugins"]
    items = _run_node_nav(plugins)
    assert [it["key"] for it in items] == EXPECTED_RAIL_KEYS
    assert [it["label"] for it in items] == EXPECTED_RAIL_LABELS
    assert [it["section"] for it in items] == ["main"] * 9 + ["bottom"] * 2

    by_key = {it["key"]: it for it in items}
    for parent_key, expected_subs in EXPECTED_SUBTABS.items():
        assert by_key[parent_key].get("subTabs") == expected_subs
    for standalone_key in (
        "thermometer::thermometer.main",
        "watchlist::watchlist.main",
        "review::review.main",
        "agent_arena::agent_arena.main",
        "alert::alert.main",
        "ops::ops.main",
    ):
        assert not by_key[standalone_key].get("subTabs")


@pytest.mark.skipif(not NODE_BIN, reason="node unavailable")
def test_unplugging_sim_restores_exact_13_nav_tabs_in_order() -> None:
    """拔出或禁用 sim 插件后，10 项侧栏结构不变，dashboard 回退为「仪表盘」且 subTabs 不再含 sim::sim.main。"""
    plugins = TestClient(core_main.create_app()).get("/_plugins").json()["plugins"]
    without_sim = [p for p in plugins if p.get("id") != "sim"]
    disabled_sim = [
        (dict(p, enabled=False) if p.get("id") == "sim" else p)
        for p in plugins
    ]
    for variant in (without_sim, disabled_sim):
        items = _run_node_nav(variant)
        assert [it["key"] for it in items] == EXPECTED_RAIL_KEYS
        dash = next(it for it in items if it["key"] == "dashboard::dashboard.main")
        assert dash["label"] == "仪表盘"
        sub_keys = [st["key"] for st in (dash.get("subTabs") or [])]
        assert "sim::sim.main" not in sub_keys
