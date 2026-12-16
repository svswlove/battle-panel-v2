# -*- coding: utf-8 -*-
"""ops 插件动态拓扑聚合接口契约测试（GET /api/ops/topology）。

覆盖点：
1. `create_app()` 全量 20 插件端到端请求与 41 份产物 100% 归属 7 大数据域；
2. 故障传播与降级：critical 产物陈旧 → hub error → 下游消费插件 degraded + stale_upstream；
3. 根因聚类与前向 BFS：`OH_PostCloseChain` 失败归并下游 hub，无上游任务解释的 critical 陈旧 hub 独立报 incident，error 优先排序；
4. 插件加载失败（ok=False）与禁用（enabled=False）状态及跨插件依赖降级；
5. 红线安全：凡 redline=True 节点（即使出现在 manual.enabled）can_run 永为 False；
6. 缺失 `automation_registry.json` 优雅降级 & 真实 JSON 登记册解析；
7. `refresh=1` 重算失败不丢旧快照并在 `meta._refresh` 如实标注；
8. `postclose_chain.log` 尾部只读解析回退；
9. `arch_guard` 零违规 + `cutover_gate::_check_no_write_code` 零写操作命中。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import main as core_main  # noqa: E402
from app.core import paths as core_paths  # noqa: E402
from app.core.contract import PluginContext, load_manifest, scan_plugin_source  # noqa: E402
from app.plugins.ops import backend  # noqa: E402
from app.plugins.ops import topology  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
TOPOLOGY_PY = PLUGIN_DIR / "topology.py"
STATUS_VIEW_PY = PLUGIN_DIR / "status_view.py"


def _sample_ops_doc(*, postclose_status: str = "成功", daxiao_state: str = "新鲜") -> Dict[str, Any]:
    return {
        "meta": {
            "updated_at": "2026-12-10 10:00:00",
            "today": "2026-12-10",
            "trade_date": "2026-12-10",
            "is_trading_day": True,
            "in_session": True,
            "manual": {
                "enabled": {
                    "OH_PostCloseChain": "收盘后主链",
                    "QMT_Redline_Task": "故意放进白名单的红线任务（必须被 can_run 拦截）",
                }
            },
        },
        "summary": {
            "tasks_total": 4,
            "tasks_retired": 1,
            "daemons_total": 5,
            "daemons_retired": 1,
        },
        "tasks": [
            {
                "id": "T36",
                "name": "OH_PostCloseChain",
                "group": "OH核心",
                "redline": False,
                "desc": "收盘后取数主链",
                "status": postclose_status,
                "state": "Ready",
                "last_run": "2026-12-09 16:10:10",
                "last_result": 0 if postclose_status == "成功" else 1,
                "next_run": "2026-12-10 16:10:10",
                "active": True,
            },
            {
                "id": "T40",
                "name": "PanelV2_KeepAlive",
                "group": "OH核心",
                "redline": False,
                "desc": "8810 保活",
                "status": "成功",
                "state": "Ready",
                "last_run": "2026-12-10 09:55:00",
                "last_result": 0,
                "next_run": "2026-12-10 10:00:00",
                "active": True,
            },
            {
                "id": "T99",
                "name": "QMT_Redline_Task",
                "group": "交易链红线",
                "redline": True,
                "desc": "交易红线任务",
                "status": "成功",
                "state": "Ready",
                "last_run": "2026-12-10 09:25:00",
                "last_result": 0,
                "next_run": "2026-12-11 09:25:00",
                "active": True,
            },
            {
                "id": "T01",
                "name": "OH_Retired_Task",
                "group": "OH核心",
                "redline": False,
                "desc": "已退役任务",
                "status": "已退役",
                "active": False,
            },
        ],
        "daemons": [
            {
                "id": "D19",
                "name": "daemon_guard",
                "group": "引擎常驻",
                "redline": False,
                "desc": "守护进程",
                "status": "活",
                "pid": 1001,
                "watchdog": None,
                "active": True,
            },
            {
                "id": "D03",
                "name": "watchdog",
                "group": "引擎常驻",
                "redline": False,
                "desc": "看门狗",
                "status": "活",
                "pid": 1002,
                "watchdog": None,
                "active": True,
            },
            {
                "id": "D01",
                "name": "tick_feed",
                "group": "引擎常驻",
                "redline": True,
                "desc": "实时行情",
                "status": "活",
                "pid": 1003,
                "watchdog": "OK",
                "active": True,
            },
            {
                "id": "D04",
                "name": "dashboard_builder",
                "group": "引擎常驻",
                "redline": False,
                "desc": "仪表盘聚合",
                "status": "活",
                "pid": 1004,
                "watchdog": "STALE",
                "active": True,
            },
            {
                "id": "D20",
                "name": "panel-8810",
                "group": "引擎常驻",
                "redline": False,
                "desc": "面板 v2",
                "status": "活",
                "pid": 1005,
                "watchdog": "OK",
                "active": True,
            },
            {
                "id": "D09",
                "name": "server",
                "group": "引擎常驻",
                "redline": False,
                "desc": "旧 8800",
                "status": "已退役",
                "active": False,
            },
        ],
        "freshness": [
            {"key": "daxiao", "label": "大霄观测产物", "latest": "2026-12-08", "state": daxiao_state, "cadence": "daily"},
            {"key": "track_pool", "label": "K 线库", "latest": "2026-12-10", "state": "新鲜", "cadence": "daily"},
            {"key": "amv_board", "label": "板块 AMV 库", "latest": "2026-12-10", "state": "新鲜", "cadence": "daily"},
            {"key": "ops", "label": "后台监控快照", "latest": "2026-12-10", "state": "新鲜", "cadence": "daily+30s"},
            {"key": "positions", "label": "持仓（引擎旧口径）", "latest": "2026-08-24", "state": "陈旧", "cadence": "trading_session"},
        ],
    }


def _mount_ops_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ops_doc: Dict[str, Any],
) -> tuple[FastAPI, TestClient, PluginContext]:
    ops_file = tmp_path / "ops_status.json"
    ops_file.write_text(json.dumps(ops_doc, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setitem(core_paths.READABLE_PANEL, "ops", ops_file)
    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")

    manifest = load_manifest(PLUGIN_DIR)
    ctx = PluginContext(manifest)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api")
    return app, TestClient(app), ctx


# ---------------------------------------------------------------- 1. 全量 20 插件 + 41 产物


def test_create_app_full_20_plugins_and_41_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ops_doc = _sample_ops_doc()
    ops_file = tmp_path / "ops_status.json"
    ops_file.write_text(json.dumps(ops_doc, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setitem(core_paths.READABLE_PANEL, "ops", ops_file)

    app = core_main.create_app()
    client = TestClient(app)
    res = client.get("/api/ops/topology")
    assert res.status_code == 200
    body = res.json()

    assert body["ok"] is True
    assert set(body.keys()) == {"ok", "meta", "summary", "lanes", "nodes", "edges", "incidents", "ops"}
    assert body["ops"] == ops_doc

    # 四泳道完整有序
    assert [ln["id"] for ln in body["lanes"]] == ["entry", "runtime", "data", "plugins"]

    # 全量现役插件全部出现且元信息准确（含 provider 插件）
    expected_plugins = len(core_main.discover_plugin_dirs(core_paths.PLUGINS_DIR))
    plugin_nodes = {n["name"]: n for n in body["nodes"] if n["lane"] == "plugins"}
    assert len(plugin_nodes) == expected_plugins and expected_plugins >= 21
    assert body["summary"]["plugins_total"] == expected_plugins
    assert plugin_nodes["sector"]["card_key"] == "sector::sector.board"
    assert plugin_nodes["dashboard"]["card_key"] == "dashboard::dashboard.main"
    assert plugin_nodes["sim"]["card_key"] == "sim::sim.main"
    assert plugin_nodes["emotion"]["backend_only"] is True
    assert plugin_nodes["emotion"]["card_key"] is None
    assert plugin_nodes["score"]["backend_only"] is True
    assert plugin_nodes["score"]["card_key"] is None

    # 7 个数据域 + 3 个核心总线
    data_nodes = {n["id"]: n for n in body["nodes"] if n["lane"] == "data"}
    expected_hubs = {
        "hub:kline", "hub:sector_amv", "hub:selection", "hub:sentiment",
        "hub:portfolio", "hub:knowledge", "hub:ops",
    }
    assert expected_hubs.issubset(data_nodes.keys())
    assert {"core:quotes", "core:notify", "core:prewarm"}.issubset(data_nodes.keys())

    # 44 份契约产物 100% 归入 7 个 hub 的 metrics.children
    contract_keys = set(core_paths.load_artifacts_contract().keys())
    assert len(contract_keys) == 44
    mapped_keys: set[str] = set()
    for hid in expected_hubs:
        for ch in data_nodes[hid]["metrics"]["children"]:
            mapped_keys.add(ch["key"])
    assert contract_keys == mapped_keys

    # 已退役对象不进图节点，但计入 summary retired
    node_ids = {n["id"] for n in body["nodes"]}
    assert "task:OH_Retired_Task" not in node_ids
    assert "daemon:server" not in node_ids
    assert body["summary"]["tasks_retired"] == 1
    assert body["summary"]["daemons_retired"] == 1


# ---------------------------------------------------------------- 2. 故障传播与降级


def test_critical_stale_propagates_to_hub_and_plugin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # postclose_chain 成功，但 daxiao（critical）陈旧 → hub:sentiment 报 error、plugin:daxiao 降级、hub:sentiment 独立成 incident
    _, client, _ = _mount_ops_app(
        tmp_path, monkeypatch, _sample_ops_doc(postclose_status="成功", daxiao_state="陈旧")
    )
    body = client.get("/api/ops/topology").json()
    nodes = {n["id"]: n for n in body["nodes"]}

    assert nodes["hub:sentiment"]["health"] == "error"
    assert "daxiao" in nodes["hub:sentiment"]["metrics"]["critical_stale"]

    # normal 级产物 positions 陈旧只让 hub:portfolio 变 warn（不是 error）
    assert nodes["hub:portfolio"]["health"] == "warn"

    # plugin:daxiao 消费 daxiao（critical 陈旧）→ 降级
    assert nodes["plugin:daxiao"]["health"] == "degraded"
    assert nodes["plugin:daxiao"]["status_text"] == "降级"
    assert any(x["key"] == "daxiao" for x in nodes["plugin:daxiao"]["metrics"]["stale_upstream"])
    assert "daxiao" in nodes["plugin:daxiao"]["recovery_hint"]

    # hub:sentiment 无上游失败任务解释 → 作为独立 error incident，排在 warn(dashboard_builder STALE) 前面
    incs = body["incidents"]
    assert len(incs) >= 2
    assert incs[0]["severity"] == "error"
    assert incs[0]["root_node_id"] == "hub:sentiment"
    assert "plugin:daxiao" in incs[0]["affected_node_ids"]
    # error 排在 warn 前
    severities = [i["severity"] for i in incs]
    assert severities.index("error") < severities.index("warn")


def test_postclose_failure_clusters_downstream_hubs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # OH_PostCloseChain 失败 + daxiao 陈旧 → 根因归并为 task:OH_PostCloseChain，不重复报 hub:sentiment
    _, client, _ = _mount_ops_app(
        tmp_path, monkeypatch, _sample_ops_doc(postclose_status="失败", daxiao_state="陈旧")
    )
    body = client.get("/api/ops/topology").json()
    incs = body["incidents"]
    root_ids = [i["root_node_id"] for i in incs]

    assert "task:OH_PostCloseChain" in root_ids
    assert "hub:sentiment" not in root_ids, "已有上游失败任务解释，不应重复建数据域根因告警"

    pc_inc = next(i for i in incs if i["root_node_id"] == "task:OH_PostCloseChain")
    assert pc_inc["severity"] == "error"
    assert "hub:sentiment" in pc_inc["affected_node_ids"]
    assert "plugin:daxiao" in pc_inc["affected_node_ids"]


# ---------------------------------------------------------------- 3. 插件加载失败 & 禁用


def test_plugin_load_error_and_disabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app, client, _ = _mount_ops_app(tmp_path, monkeypatch, _sample_ops_doc())
    # 构造注入的 app.state.panel_v2.records：emotion 报错、valuation 禁用、thermometer 正常但依赖 emotion
    m_em = load_manifest(core_paths.PLUGINS_DIR / "emotion")
    m_th = load_manifest(core_paths.PLUGINS_DIR / "thermometer")
    m_va = load_manifest(core_paths.PLUGINS_DIR / "valuation")

    app.state.panel_v2 = {
        "records": {
            "emotion": topology._SimplePluginRecord(
                id="emotion", ok=False, error="SyntaxError: bad", load_ms=12.3, enabled=True, manifest=m_em
            ),
            "thermometer": topology._SimplePluginRecord(
                id="thermometer", ok=True, error=None, load_ms=8.1, enabled=True, manifest=m_th
            ),
            "valuation": topology._SimplePluginRecord(
                id="valuation", ok=True, error=None, load_ms=1.0, enabled=False, manifest=m_va
            ),
        }
    }

    body = client.get("/api/ops/topology").json()
    nodes = {n["id"]: n for n in body["nodes"]}

    assert nodes["plugin:emotion"]["health"] == "error"
    assert nodes["plugin:emotion"]["metrics"]["error"] == "SyntaxError: bad"
    assert nodes["plugin:valuation"]["health"] == "retired"
    assert nodes["plugin:thermometer"]["health"] == "degraded"
    assert "emotion" in nodes["plugin:thermometer"]["metrics"]["failed_depends"]

    assert body["summary"]["plugins_error"] == 1
    assert body["summary"]["plugins_disabled"] == 1
    assert body["summary"]["plugins_degraded"] == 1
    assert any(i["root_node_id"] == "plugin:emotion" for i in body["incidents"])


# ---------------------------------------------------------------- 4. 红线禁触发


def test_redline_nodes_never_can_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, client, _ = _mount_ops_app(tmp_path, monkeypatch, _sample_ops_doc())
    body = client.get("/api/ops/topology").json()
    nodes = {n["id"]: n for n in body["nodes"]}

    # 非红线且在 manual.enabled → can_run=True
    assert nodes["task:OH_PostCloseChain"]["redline"] is False
    assert nodes["task:OH_PostCloseChain"]["can_run"] is True

    # 红线任务即使出现在 manual.enabled → can_run 必须为 False
    assert nodes["task:QMT_Redline_Task"]["redline"] is True
    assert nodes["task:QMT_Redline_Task"]["can_run"] is False

    # 任何 redline=True 节点都必须 can_run=False
    for n in body["nodes"]:
        if n["redline"]:
            assert n["can_run"] is False, f"红线节点绝不允许 can_run=True: {n['id']}"


# ---------------------------------------------------------------- 5. 缺失登记册降级 & 真源 JSON


def test_missing_registry_graceful_fallback_and_real_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ops_doc = _sample_ops_doc()
    manifest = load_manifest(PLUGIN_DIR)
    ctx = PluginContext(manifest)

    # 缺失登记册 → fallback
    res_fb = topology.build_topology(
        ops_doc, ctx, None, registry_path=tmp_path / "nonexistent_registry.json"
    )
    assert res_fb["ok"] is True
    assert res_fb["meta"]["registry_format"] == "fallback"
    assert len(res_fb["edges"]) > 10

    # 提供真实 JSON 登记册 → json 模式
    reg_file = tmp_path / "automation_registry.json"
    reg_file.write_text(json.dumps({
        "_meta": {"schema_version": 1},
        "entries": [
            {"id": "S01", "name": "start_panel", "title": "启动面板", "active": True, "schedule": "开机"},
            {"id": "H01", "name": "hana_eod", "title": "盘后巡检班次", "active": True, "schedule": "19:30"},
            {"id": "T36", "name": "OH_PostCloseChain", "title": "收盘后取数主链", "active": True, "schedule": "16:10"},
        ],
        "edges": [
            {"from": "S01", "to": "D20", "rel": "triggers", "label": "开机拉起8810"},
            {"from": "T36", "to": "artifact:daxiao", "rel": "produces", "label": "产大霄产物"},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    res_json = topology.build_topology(ops_doc, ctx, None, registry_path=reg_file)
    assert res_json["meta"]["registry_format"] == "json"
    nodes = {n["id"]: n for n in res_json["nodes"]}
    assert nodes["entry:startup"]["metrics"]["count"] == 1
    assert nodes["entry:hana_jobs"]["metrics"]["count"] == 1
    assert nodes["task:OH_PostCloseChain"]["title"] == "收盘后取数主链"


# ---------------------------------------------------------------- 6. refresh=1 失败不丢旧快照


def test_refresh_failure_preserves_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, client, ctx = _mount_ops_app(tmp_path, monkeypatch, _sample_ops_doc())
    monkeypatch.setattr(ctx, "ops_action", lambda name: {"ok": False, "detail": "模拟重算超时"})

    res = client.get("/api/ops/topology?refresh=1")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["meta"]["_refresh"] == {"ok": False, "detail": "模拟重算超时"}
    assert body["ops"]["meta"]["today"] == "2026-12-10"


# ---------------------------------------------------------------- 7. postclose_chain.log 解析


def test_parse_postclose_steps_from_log(tmp_path: Path) -> None:
    log = tmp_path / "postclose_chain.log"
    log.write_text(
        "\n".join([
            "[2026-12-09 19:00:00] >>> [evening] 晚间补取 : eod_prefetch.py",
            "[2026-12-09 19:00:33] <<< [evening] exit=0 (33s)",
            "[2026-12-09 19:00:33] >>> [daxiao_index] 大霄指数补刷 : jzz_build.py",
            "[2026-12-09 19:00:37] <<< [daxiao_index] exit=1 (4s)",
            "[2026-12-09 19:00:37] >>> [panic] 恐慌广度追加 : panic_breadth.py",
            "[2026-12-09 19:00:42] <<< [panic] exit=0 (5s)",
        ]),
        encoding="utf-8",
    )
    parsed = topology.parse_postclose_steps(log)
    assert parsed is not None
    assert parsed["date"] == "2026-12-09"
    assert parsed["total"] == 3
    assert parsed["ok"] == 2
    assert parsed["failed"] == 1
    by_id = {s["id"]: s for s in parsed["steps"]}
    assert by_id["daxiao_index"]["status"] == "failed"
    assert by_id["daxiao_index"]["rc"] == 1


# ---------------------------------------------------------------- 8. 门禁静态守门


def test_topology_passes_arch_guard_and_no_write_code() -> None:
    import re

    known = {d.name for d in core_paths.PLUGINS_DIR.iterdir() if d.is_dir() and (d / "plugin.json").is_file()}
    for py_path in (TOPOLOGY_PY, STATUS_VIEW_PY):
        src = py_path.read_text(encoding="utf-8")
        hits = scan_plugin_source(src, f"app/plugins/ops/{py_path.name}", "ops", set(), known)
        assert hits == set(), f"arch_guard 违规: {hits}"

        for token in (
            ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(",
            "os.remove(", "os.replace(", "json.dump(", "subprocess.", "Popen(",
            "requests.post", "urllib.request.urlopen",
        ):
            assert token not in src, f"{py_path.name} 命中禁写/进程 token: {token}"
        assert not re.search(r"open\s*\([^)]{0,240}?,\s*[\"'](?:w|a|wb|ab|x|xb)[\"']", src)


# ---------------------------------------------------------------- 10. 盘后待机归因 & 非红线运维白名单


def test_daemon_health_after_hours_idle_vs_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert topology._daemon_health({"status": "停", "watchdog": "IDLE"}, in_session=False, is_intraday=True) == ("idle", "休市待机")
    assert topology._daemon_health({"status": "已停", "watchdog": None}, in_session=False, is_intraday=True) == ("idle", "休市待机")
    assert topology._daemon_health({"status": "停", "watchdog": "OK"}, in_session=True, is_intraday=True) == ("error", "已停")
    assert topology._daemon_health({"status": "停", "watchdog": None}, in_session=False, is_intraday=False) == ("error", "已停")

    ops_doc = _sample_ops_doc()
    ops_doc["meta"]["in_session"] = False
    ops_doc["daemons"] = [
        {"id": "D19", "name": "daemon_guard", "group": "引擎常驻", "redline": False, "desc": "守护", "status": "活", "pid": 1001, "watchdog": "OK", "active": True},
        {"id": "D03", "name": "watchdog", "group": "引擎常驻", "redline": False, "desc": "看门狗", "status": "活", "pid": 1002, "watchdog": "OK", "active": True},
        {"id": "D04", "name": "dashboard_builder", "group": "引擎常驻", "redline": False, "desc": "仪表盘", "status": "活", "pid": 1004, "watchdog": "OK", "active": True},
        {"id": "D20", "name": "panel-8810", "group": "引擎常驻", "redline": False, "desc": "面板", "status": "活", "pid": 1005, "watchdog": "OK", "active": True},
        {"id": "D01", "name": "tick_feed", "group": "盘中交易", "redline": True, "desc": "行情", "status": "停", "watchdog": "IDLE", "active": True},
        {"id": "D05", "name": "alert_todo_builder", "group": "盘中交易", "redline": False, "desc": "告警待办", "status": "停", "watchdog": "IDLE", "active": True},
        {"id": "D07", "name": "wake_eval", "group": "盘中评估", "redline": False, "desc": "唤醒评估", "status": "停", "watchdog": "IDLE", "active": True},
        {"id": "D08", "name": "alert_eval", "group": "盘中评估", "redline": False, "desc": "预警评估", "status": "停", "watchdog": None, "active": True},
    ]
    _, client, _ = _mount_ops_app(tmp_path, monkeypatch, ops_doc)
    body = client.get("/api/ops/topology").json()

    assert body["summary"]["daemons_down"] == 0
    assert body["summary"]["daemons_idle"] == 4
    nodes = {n["id"]: n for n in body["nodes"]}
    for name in ("tick_feed", "alert_todo_builder", "wake_eval", "alert_eval"):
        nd = nodes[f"daemon:{name}"]
        assert nd["health"] == "idle"
        assert nd["status_text"] == "休市待机"
        assert "intraday" in nd["tags"]
    assert not any(inc["root_node_id"].startswith("daemon:") for inc in body["incidents"])


def test_daemon_down_intraday_and_persistent_after_hours_still_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A. 盘中（in_session=True, watchdog!=IDLE）停机仍报 error
    ops_in = _sample_ops_doc()
    ops_in["meta"]["in_session"] = True
    for d in ops_in["daemons"]:
        if d["name"] == "tick_feed":
            d["status"] = "停"
            d["watchdog"] = "DOWN"
        elif d["name"] == "dashboard_builder":
            d["watchdog"] = "OK"
    in_dir = tmp_path / "in_sess"
    in_dir.mkdir(parents=True, exist_ok=True)
    _, client_in, _ = _mount_ops_app(in_dir, monkeypatch, ops_in)
    body_in = client_in.get("/api/ops/topology").json()
    nodes_in = {n["id"]: n for n in body_in["nodes"]}
    assert body_in["summary"]["daemons_down"] == 1
    assert body_in["summary"]["daemons_idle"] == 0
    assert nodes_in["daemon:tick_feed"]["health"] == "error"
    assert any(inc["root_node_id"] == "daemon:tick_feed" for inc in body_in["incidents"])

    # B. 非盘中常驻（dashboard_builder）即使在盘后停机也必须报 error，同时盘中进程保持 idle
    ops_out = _sample_ops_doc()
    ops_out["meta"]["in_session"] = False
    for d in ops_out["daemons"]:
        if d["name"] == "tick_feed":
            d["status"] = "停"
            d["watchdog"] = "IDLE"
        elif d["name"] == "dashboard_builder":
            d["status"] = "停"
            d["watchdog"] = None
    out_dir = tmp_path / "out_sess"
    out_dir.mkdir(parents=True, exist_ok=True)
    _, client_out, _ = _mount_ops_app(out_dir, monkeypatch, ops_out)
    body_out = client_out.get("/api/ops/topology").json()
    nodes_out = {n["id"]: n for n in body_out["nodes"]}
    assert body_out["summary"]["daemons_down"] == 1
    assert body_out["summary"]["daemons_idle"] == 1
    assert nodes_out["daemon:tick_feed"]["health"] == "idle"
    assert nodes_out["daemon:dashboard_builder"]["health"] == "error"
    daemon_incs = [inc["root_node_id"] for inc in body_out["incidents"] if inc["root_node_id"].startswith("daemon:")]
    assert daemon_incs == ["daemon:dashboard_builder"]


def test_maintenance_whitelist_can_run_and_postclose_failed_steps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ops_doc = _sample_ops_doc(postclose_status="失败")
    ops_doc["meta"]["postclose_steps"] = [
        {"name": "大霄观测产物", "ok": False},
        {"name": "日线对齐", "ok": True},
        {"name": "大霄指数补刷", "ok": False},
    ]
    ops_doc["tasks"].extend([
        {
            "id": "T46",
            "name": "OH_WsLint_Daily",
            "group": "OH维护",
            "redline": False,
            "desc": "每日 WS 语法规范检查",
            "status": "失败",
            "state": "Ready",
            "last_run": "2026-12-10 18:20:00",
            "last_result": 1,
            "next_run": "2026-12-11 18:20:00",
            "active": True,
        },
        {
            "id": "T47",
            "name": "OH_LogRotate_Daily",
            "group": "OH维护",
            "redline": False,
            "desc": "每日日志归档压缩",
            "status": "成功",
            "state": "Ready",
            "last_run": "2026-12-10 00:10:00",
            "last_result": 0,
            "next_run": "2026-12-11 00:10:00",
            "active": True,
        },
    ])
    _, client, _ = _mount_ops_app(tmp_path, monkeypatch, ops_doc)
    body = client.get("/api/ops/topology").json()

    manual_enabled = body["meta"]["manual_enabled"]
    for safe_name in ("OH_PostCloseChain", "OH_WsLint_Daily", "OH_LogRotate_Daily", "OH_GitSnapshot_Daily", "OH-TempCleanup-Weekly"):
        assert safe_name in manual_enabled
    assert "QMT_Redline_Task" not in manual_enabled

    nodes = {n["id"]: n for n in body["nodes"]}
    assert nodes["task:OH_WsLint_Daily"]["can_run"] is True
    assert nodes["task:OH_WsLint_Daily"]["redline"] is False
    assert nodes["task:OH_LogRotate_Daily"]["can_run"] is True
    assert nodes["task:PanelV2_KeepAlive"]["can_run"] is False
    assert nodes["task:QMT_Redline_Task"]["can_run"] is False
    assert nodes["task:QMT_Redline_Task"]["redline"] is True

    incs = {inc["root_node_id"]: inc for inc in body["incidents"]}
    assert incs["task:OH_PostCloseChain"]["can_run"] is True
    assert incs["task:OH_PostCloseChain"]["redline"] is False
    assert incs["task:OH_PostCloseChain"]["run_key"] == "OH_PostCloseChain"
    assert incs["task:OH_PostCloseChain"]["failed_steps"] == ["大霄观测产物", "大霄指数补刷"]
    assert incs["task:OH_WsLint_Daily"]["can_run"] is True
    assert incs["task:OH_WsLint_Daily"]["run_key"] == "OH_WsLint_Daily"
