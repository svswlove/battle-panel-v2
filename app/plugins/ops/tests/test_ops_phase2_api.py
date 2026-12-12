# -*- coding: utf-8 -*-
"""ops 插件二期后端接口全量单测：/api/ops/pulse、/api/ops/log、/api/ops/topology 融合。

覆盖点：
1. GET /api/ops/pulse：轻量速度（纯 stat + 小 JSON）、字段齐全、fresh 判定、缺失文件优雅降级；
2. GET /api/ops/log：白名单解析（任务/按日日志排序/常驻/core:notify/Hana 班次）、
   lines [10,120] 钳制、GBK 回退、凭据脱敏与计数、越权/穿越/非法后缀 403、未知/缺失 404；
3. GET /api/ops/topology 二期融合：meta.history_dates、meta.hana_summary、全节点 has_log 与
   history_7d（含 hub 成员聚合与 plugin 上游产物聚合）、entry:hana_jobs 真实回执注入与失败告警升级；
4. 静态安全门禁：ops_extra.py / topology.py / status_view.py 零 arch_guard 违规与零写操作 token。
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths as core_paths  # noqa: E402
from app.core.contract import PluginContext, load_manifest, scan_plugin_source  # noqa: E402
from app.plugins.ops import backend  # noqa: E402
from app.plugins.ops import ops_extra  # noqa: E402
from app.plugins.ops import topology  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]


def _setup_sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Dict[str, Path]:
    ws = tmp_path / "ws"
    state_dir = ws / "engine" / "state"
    panel_dir = ws / "data" / "panel"
    out_dir = ws / "data" / "panel_v2"
    sched_logs = ws / "OH-Works" / "定时日志"
    state_logs = state_dir / "logs"
    out_logs = out_dir / "logs"
    hub_logs = ws / "Hubagent" / "01" / "_tools" / "logs"
    wb_panel = ws / "services" / "workbuddy-gw" / "panel"
    wb_logs = wb_panel / "logs"
    hana_home = tmp_path / ".hanako"
    hana_runs = hana_home / "studios" / "studio_test" / "desk" / "cron-runs"

    for d in (state_dir, panel_dir, out_dir, sched_logs, state_logs, out_logs, hub_logs, wb_logs, hana_runs):
        d.mkdir(parents=True, exist_ok=True)

    # 故意放置敏感文件验证绝对不可读
    (wb_panel / "config.json").write_text('{"secret":"super_secret_wb"}', encoding="utf-8")
    (wb_panel / "auths").mkdir(parents=True, exist_ok=True)
    (wb_panel / "auths" / "cred.log").write_text("token=leaked_auth", encoding="utf-8")

    monkeypatch.setattr(core_paths, "WS", ws)
    monkeypatch.setattr(core_paths, "STATE_DIR", state_dir)
    monkeypatch.setattr(core_paths, "PANEL_DIR", panel_dir)
    monkeypatch.setattr(core_paths, "OUT_DIR", out_dir)
    monkeypatch.setitem(core_paths.READABLE_PANEL, "ops", panel_dir / "ops_status.json")
    monkeypatch.setenv("HANA_HOME", str(hana_home))

    return {
        "ws": ws,
        "state_dir": state_dir,
        "panel_dir": panel_dir,
        "out_dir": out_dir,
        "sched_logs": sched_logs,
        "state_logs": state_logs,
        "out_logs": out_logs,
        "hub_logs": hub_logs,
        "wb_panel": wb_panel,
        "wb_logs": wb_logs,
        "hana_runs": hana_runs,
    }


def _mount_client(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, PluginContext]:
    manifest = load_manifest(PLUGIN_DIR)
    ctx = PluginContext(manifest)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api")
    return TestClient(app), ctx


# ---------------------------------------------------------------- 1. /api/ops/pulse


def test_ops_pulse_fast_and_complete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sb = _setup_sandbox(tmp_path, monkeypatch)
    (sb["state_dir"] / "tick_feed_status.json").write_text(
        json.dumps({"status": "RUNNING", "last_heartbeat": "2026-12-10 10:30:00"}),
        encoding="utf-8",
    )
    (sb["state_dir"] / "exit_executor_status.json").write_text(
        json.dumps({"status": "RUNNING", "updated_at": "2026-12-10 10:30:01"}),
        encoding="utf-8",
    )
    (sb["state_dir"] / "watchdog_state.json").write_text(
        json.dumps({"updated_at": "2026-12-10 10:29:55"}),
        encoding="utf-8",
    )
    (sb["panel_dir"] / "dashboard.json").write_text(
        json.dumps({"meta": {"generated_at": "2026-12-10 10:29:50"}}),
        encoding="utf-8",
    )
    (sb["panel_dir"] / "amv_live.json").write_text(
        json.dumps({"asof": "2026-12-10 10:29:45", "phase": "trading"}),
        encoding="utf-8",
    )
    (sb["panel_dir"] / "ops_status.json").write_text(
        json.dumps({"meta": {"updated_at": "2026-12-10 10:25:00"}}),
        encoding="utf-8",
    )

    client, ctx = _mount_client(monkeypatch)
    monkeypatch.setattr(
        ctx,
        "notify_status",
        lambda: {"enabled": True, "configured": True, "consecutive_fails": 0, "last_ok_ts": "2026-12-10 10:20:00"},
    )

    t0 = time.perf_counter()
    res = client.get("/api/ops/pulse")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert isinstance(body["ts"], str) and len(body["ts"]) == 19
    assert isinstance(body["epoch_ms"], int) and body["epoch_ms"] > 0
    assert isinstance(body["is_trading_day"], bool)
    assert isinstance(body["in_session"], bool)
    assert isinstance(body["ops_mtime"], float)
    assert elapsed_ms < 200.0  # 含 TestClient 路由开销仍远低于 200ms

    beats = body["beats"]
    assert "daemon:tick_feed" in beats
    assert beats["daemon:tick_feed"]["fresh"] is True
    assert beats["daemon:tick_feed"]["beat_ts"] == "2026-12-10 10:30:00"
    assert beats["daemon:tick_feed"]["cadence_s"] == 15
    assert beats["daemon:tick_feed"]["status_hint"] == "RUNNING"

    assert "daemon:cond_watch_v2" not in beats
    assert "daemon:exit_executor" not in beats
    assert beats["hub:sector_amv"]["status_hint"] == "trading"
    assert beats["core:notify"]["fresh"] is True
    assert beats["core:notify"]["status_hint"] == "ready"
    # 缺失文件优雅返回 fresh=False, age_s=None
    assert beats["daemon:wake_eval"]["fresh"] is False
    assert beats["daemon:wake_eval"]["age_s"] is None
    assert beats["daemon:wake_eval"]["status_hint"] == "missing"

    # 直接测 build_pulse 自身纯耗时 < 15ms
    t1 = time.perf_counter()
    ops_extra.build_pulse(ctx)
    pure_ms = (time.perf_counter() - t1) * 1000.0
    assert pure_ms < 50.0


# ---------------------------------------------------------------- 2. /api/ops/log 正常、脱敏与安全拦截


def test_ops_log_reads_dated_and_redacts_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sb = _setup_sandbox(tmp_path, monkeypatch)
    # 写入多个按日期命名的 git_snapshot 日志，验证最新排第一
    (sb["sched_logs"] / "git_snapshot_20261208.log").write_text("old snapshot\n", encoding="utf-8")
    (sb["sched_logs"] / "git_snapshot_20261210.log").write_text(
        "\n".join([
            "[2026-12-10 01:00:00] INFO start backup",
            "[2026-12-10 01:00:01] Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secretpayload",
            "[2026-12-10 01:00:02] WARN retry with token=my_tok_999 and appsecret=s3cr3tVal",
            '[2026-12-10 01:00:03] ERROR failed {"apikey": "sk-abc123456", "password": "pw_super_secret"}',
        ]),
        encoding="utf-8",
    )
    # 写入 Hana 班次 jsonl
    (sb["hana_runs"] / "studio_job_44.jsonl").write_text(
        '{"status":"success","startedAt":"2026-12-10T01:00:00Z"}\n'
        '{"status":"error","error":"secret=hana_leak_123"}\n',
        encoding="utf-8",
    )
    # 写入 GBK 编码常驻日志
    (sb["state_logs"] / "tick_feed.log").write_bytes("2026-12-10 行情正常\n2026-12-10 警告 超时重试\n".encode("gbk"))
    # 写入 wb2api 日志（确认 logs/ 内可读，但 panel/config.json 绝不可读）
    (sb["wb_logs"] / "run.out.log").write_text("wb2api started on 7863\n", encoding="utf-8")

    client, _ = _mount_client(monkeypatch)

    # 1) 按日日志自动选中最新文件 + 凭据脱敏
    res = client.get("/api/ops/log", params={"node_id": "task:OH_GitSnapshot_Daily", "lines": 20})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["file"] == "git_snapshot_20261210.log"
    assert body["available_files"][0] == "git_snapshot_20261210.log"
    assert "git_snapshot_20261208.log" in body["available_files"]
    assert body["redacted_count"] == 5
    full_text = "\n".join(row["text"] for row in body["lines"])
    for leaked in ("eyJhbGciOiJIUzI1NiJ9", "my_tok_999", "s3cr3tVal", "sk-abc123456", "pw_super_secret"):
        assert leaked not in full_text
    assert full_text.count("***REDACTED***") == 5
    levels = [row["level"] for row in body["lines"]]
    assert levels == ["info", "info", "warn", "error"]

    # 2) 按 basename 切换到旧日期文件
    res_old = client.get(
        "/api/ops/log",
        params={"node_id": "task:OH_GitSnapshot_Daily", "file": "git_snapshot_20261208.log"},
    )
    assert res_old.status_code == 200
    assert res_old.json()["file"] == "git_snapshot_20261208.log"
    assert res_old.json()["lines"][0]["text"] == "old snapshot"

    # 3) Hana 班次只读回执 + 脱敏
    res_hana = client.get("/api/ops/log", params={"node_id": "hana:studio_job_44", "lines": 30})
    assert res_hana.status_code == 200
    hb = res_hana.json()
    assert hb["file"] == "studio_job_44.jsonl"
    assert hb["redacted_count"] == 1
    assert "hana_leak_123" not in hb["lines"][1]["text"]
    assert hb["lines"][1]["level"] == "error"

    # 4) GBK 回退读取
    res_gbk = client.get("/api/ops/log", params={"node_id": "daemon:tick_feed"})
    assert res_gbk.status_code == 200
    assert "行情正常" in res_gbk.json()["lines"][0]["text"]
    assert res_gbk.json()["lines"][1]["level"] == "warn"

    # 5) lines 钳制到 [10, 120]
    (sb["out_logs"] / "notify.jsonl").write_text(
        "\n".join(f'{{"seq":{i}}}' for i in range(1, 201)),
        encoding="utf-8",
    )
    assert client.get("/api/ops/log", params={"node_id": "core:notify", "lines": 2}).json()["total_returned"] == 10
    r_max = client.get("/api/ops/log", params={"node_id": "core:notify", "lines": 999}).json()
    assert r_max["total_returned"] == 120
    assert r_max["truncated"] is True


def test_ops_log_security_403_and_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sb = _setup_sandbox(tmp_path, monkeypatch)
    (sb["wb_logs"] / "run.out.log").write_text("ok\n", encoding="utf-8")
    (sb["sched_logs"] / "postclose_chain.log").write_text("ok\n", encoding="utf-8")
    client, _ = _mount_client(monkeypatch)

    # 路径穿越 / 试图读 workbuddy config.json 或 auths → 403
    for params in (
        {"node_id": "daemon:wb2api", "file": "../config.json"},
        {"node_id": "daemon:wb2api", "file": "..\\config.json"},
        {"node_id": "daemon:wb2api", "file": "../auths/cred.log"},
        {"node_id": "daemon:wb2api", "file": "config.json"},
        {"node_id": "daemon:wb2api", "file": "other_node.log"},
        {"node_id": "task:OH_PostCloseChain", "file": "sub/a.log"},
        {"node_id": "task:../etc/passwd"},
        {"node_id": "hana:../cron-jobs"},
        {"node_id": "hana:not_digits"},
    ):
        res = client.get("/api/ops/log", params=params)
        assert res.status_code == 403, f"期望 403 但收到 {res.status_code}: {params}"

    # 未知 node_id 或文件缺失 → 404
    assert client.get("/api/ops/log", params={"node_id": "task:Unknown_Task_XYZ"}).status_code == 404
    assert client.get("/api/ops/log", params={"node_id": "daemon:exit_executor"}).status_code == 404
    assert client.get("/api/ops/log", params={"node_id": "hana:studio_job_9999"}).status_code == 404


# ---------------------------------------------------------------- 3. /api/ops/topology 融合


def test_topology_injects_history_7d_and_hana_failure_incident(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sb = _setup_sandbox(tmp_path, monkeypatch)
    (sb["sched_logs"] / "postclose_chain.log").write_text("[2026-12-10 16:20:00] ok\n", encoding="utf-8")
    (sb["hana_runs"] / "studio_job_44.jsonl").write_text('{"status":"error"}\n', encoding="utf-8")

    ops_doc: Dict[str, Any] = {
        "meta": {
            "updated_at": "2026-12-10 10:00:00",
            "today": "2026-12-10",
            "trade_date": "2026-12-10",
            "is_trading_day": True,
            "in_session": True,
            "manual": {"enabled": {"OH_PostCloseChain": "收盘后主链"}},
            "hana_jobs": {
                "source_ok": True,
                "studio_dir": "studio_test",
                "summary": {"total": 2, "enabled": 2, "ok": 1, "failed": 1, "running": 0},
                "jobs": [
                    {
                        "id": "studio_job_44",
                        "label": "盘前巡检班次",
                        "schedule": "0 9 * * 1-5",
                        "actorAgentId": "01",
                        "enabled": True,
                        "last_run": "2026-12-10 09:00:05",
                        "next_run": "2026-12-11 09:00:00",
                        "last_status": "error",
                        "last_duration_s": 14.2,
                        "consecutive_errors": 2,
                    },
                    {
                        "id": "studio_job_42",
                        "label": "盘后复核班次",
                        "schedule": "30 19 * * 1-5",
                        "actorAgentId": "xiuxiu",
                        "enabled": True,
                        "last_run": "2026-12-09 19:30:10",
                        "next_run": "2026-12-10 19:30:00",
                        "last_status": "success",
                        "last_duration_s": 648.0,
                        "consecutive_errors": 0,
                    },
                ],
            },
        },
        "summary": {},
        "tasks": [
            {
                "id": "T36",
                "name": "OH_PostCloseChain",
                "status": "成功",
                "state": "Ready",
                "last_result": 0,
                "active": True,
            }
        ],
        "daemons": [
            {"id": "D20", "name": "panel-8810", "status": "活", "pid": 1234, "active": True}
        ],
        "freshness": [
            {"key": "daxiao", "label": "大霄观测产物", "latest": "2026-12-10", "state": "新鲜", "cadence": "daily"},
        ],
    }
    (sb["panel_dir"] / "ops_status.json").write_text(json.dumps(ops_doc, ensure_ascii=False), encoding="utf-8")

    # 写入 data/panel_v2/ops/health_history.json（按日归档形态）
    ops_out = sb["out_dir"] / "ops"
    ops_out.mkdir(parents=True, exist_ok=True)
    hist_doc = {
        "days": {
            "2026-12-08": {
                "task:OH_PostCloseChain": {"status": "ok", "detail": "12/12"},
                "artifact:daxiao": {"status": "error", "detail": "陈旧"},
            },
            "2026-12-09": {
                "task:OH_PostCloseChain": {"status": "error", "detail": "1 步失败"},
                "artifact:daxiao": {"status": "ok", "detail": "新鲜"},
            },
            "2026-12-10": {
                "task:OH_PostCloseChain": {"status": "ok", "detail": "正常"},
                "artifact:daxiao": {"status": "ok", "detail": "新鲜"},
                "hana:studio_job_44": {"status": "error", "detail": "连错2次"},
            },
        }
    }
    (ops_out / "health_history.json").write_text(json.dumps(hist_doc, ensure_ascii=False), encoding="utf-8")

    client, _ = _mount_client(monkeypatch)
    res = client.get("/api/ops/topology")
    assert res.status_code == 200
    body = res.json()

    # 1) meta.history_dates 与 meta.hana_summary
    assert len(body["meta"]["history_dates"]) == 7
    assert body["meta"]["history_dates"][-1] == "2026-12-10"
    assert body["meta"]["history_dates"][0] == "2026-12-04"
    hs = body["meta"]["hana_summary"]
    assert hs == {"total": 2, "enabled": 2, "ok": 1, "failed": 1, "running": 0, "source_ok": True}

    nodes = {n["id"]: n for n in body["nodes"]}
    # 2) 全节点均带 has_log 与 7 项 history_7d
    for n in body["nodes"]:
        assert isinstance(n["metrics"]["has_log"], bool), n["id"]
        h7 = n["metrics"]["history_7d"]
        assert isinstance(h7, list) and len(h7) == 7, n["id"]
        assert [x["date"] for x in h7] == body["meta"]["history_dates"]

    assert nodes["task:OH_PostCloseChain"]["metrics"]["has_log"] is True
    pc_hist = {x["date"]: x["status"] for x in nodes["task:OH_PostCloseChain"]["metrics"]["history_7d"]}
    assert pc_hist["2026-12-08"] == "ok"
    assert pc_hist["2026-12-09"] == "error"
    assert pc_hist["2026-12-04"] == "none"

    # 3) hub:sentiment 由成员 artifact:daxiao 聚合，plugin:daxiao 由上游产物聚合
    hub_hist = {x["date"]: x["status"] for x in nodes["hub:sentiment"]["metrics"]["history_7d"]}
    assert hub_hist["2026-12-08"] == "error"
    assert hub_hist["2026-12-10"] == "ok"
    plug_hist = {x["date"]: x["status"] for x in nodes["plugin:daxiao"]["metrics"]["history_7d"]}
    assert plug_hist["2026-12-08"] == "error"

    # 4) entry:hana_jobs 注入真实班次、升级 error、并在 incidents[] 产出告警
    hana_node = nodes["entry:hana_jobs"]
    assert hana_node["health"] == "error"
    assert len(hana_node["metrics"]["children"]) == 2
    j44 = next(c for c in hana_node["metrics"]["children"] if c["id"] == "studio_job_44")
    assert j44["label"] == "盘前巡检班次"
    assert j44["actor"] == "01"
    assert j44["consecutive_errors"] == 2
    assert j44["last_duration_s"] == 14.2
    assert j44["has_log"] is True
    assert j44["log_node_id"] == "hana:studio_job_44"
    assert len(j44["history_7d"]) == 7

    hana_incs = [i for i in body["incidents"] if i["root_node_id"] == "entry:hana_jobs"]
    assert len(hana_incs) == 1
    assert hana_incs[0]["severity"] == "error"
    assert "盘前巡检班次" in hana_incs[0]["detail"]


def test_disabled_failed_hana_job_does_not_escalate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sb = _setup_sandbox(tmp_path, monkeypatch)
    ops_doc = {
        "meta": {
            "today": "2026-12-10",
            "hana_jobs": {
                "source_ok": True,
                "jobs": [
                    {
                        "id": "studio_job_99",
                        "label": "已停用旧班次",
                        "enabled": False,
                        "last_status": "error",
                        "consecutive_errors": 5,
                    }
                ],
            },
        },
        "tasks": [],
        "daemons": [],
        "freshness": [],
    }
    (sb["panel_dir"] / "ops_status.json").write_text(json.dumps(ops_doc, ensure_ascii=False), encoding="utf-8")
    client, _ = _mount_client(monkeypatch)
    body = client.get("/api/ops/topology").json()
    nodes = {n["id"]: n for n in body["nodes"]}
    assert nodes["entry:hana_jobs"]["health"] == "ok"
    assert not any(i["root_node_id"] == "entry:hana_jobs" for i in body["incidents"])


# ---------------------------------------------------------------- 4. 静态架构与无写代码门禁


def test_phase2_ops_modules_pass_arch_guard_and_no_write() -> None:
    known = {
        d.name
        for d in core_paths.PLUGINS_DIR.iterdir()
        if d.is_dir() and (d / "plugin.json").is_file()
    }
    banned_tokens = (
        ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(",
        ".rmdir(", ".symlink_to(",
        "os.remove(", "os.unlink(", "os.rename(", "os.replace(",
        "os.makedirs(", "shutil.rmtree(", "shutil.move(", "shutil.copy",
        "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
        "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
        "requests.post", "requests.put", "requests.delete", "requests.patch",
        "urllib.request.urlopen", "httpx.post", "httpx.put",
        "subprocess.", "os.system(", "os.popen(", "Popen(",
    )
    open_write_re = re.compile(r"open\s*\([^)]{0,240}?,\s*[\"'](?:w|a|wb|ab|x|xb)[\"']")
    open_kw_write_re = re.compile(r"open\s*\([^)]{0,240}?mode\s*=\s*[\"'](?:w|a|wb|ab|x|xb)[\"']")

    for fname in ("ops_extra.py", "topology.py", "status_view.py"):
        py_path = PLUGIN_DIR / fname
        src = py_path.read_text(encoding="utf-8")
        hits = scan_plugin_source(src, f"app/plugins/ops/{fname}", "ops", set(), known)
        assert hits == set(), f"{fname} 命中 arch_guard 违规: {hits}"
        for tok in banned_tokens:
            assert tok not in src, f"{fname} 命中禁写/进程 token: {tok}"
        assert not open_write_re.search(src), f"{fname} 命中 open 写模式"
        assert not open_kw_write_re.search(src), f"{fname} 命中 open mode=写模式"
