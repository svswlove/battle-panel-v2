# -*- coding: utf-8 -*-
"""tools/agent_bridge/tests/test_agent_bridge.py · 无 API 订阅制桥接底座全链路单元测试。"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from tools.agent_bridge import (
    AgentBridgeError,
    HOST_PRIORITY,
    TASK_POLICIES,
    assert_commit_path_allowed,
    clean_model_output,
    commit_run_output,
    compute_file_sha256,
    create_and_dispatch_run,
    detect_hosts,
    format_bp_envelope,
    gc_old_runs,
    get_run_status,
    inspect_thin_locators,
    install_thin_locator,
    load_host_preferences,
    remove_thin_locator,
    resolve_active_host,
    resolve_python_exe,
    save_host_preferences,
    to_posix_path,
)
from tools.agent_bridge.hosts import _default_local_get


class _FakeResp:
    def __init__(self, status_code: int, body: Any) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> Any:
        return self._body


def _write_hana_info(hana_home: Path, *, port: int = 19888, pid: int = 4321, token: str = "tok_test_123") -> None:
    hana_home.mkdir(parents=True, exist_ok=True)
    (hana_home / "server-info.json").write_text(json.dumps({"port": port, "pid": pid, "token": token}, ensure_ascii=False), encoding="utf-8")


def _sample_review_md(date_str: str = "2026-12-26") -> str:
    return f"# 日复盘 {date_str}（周六 · 震荡偏强）\n\n> **数据时点**：2026-12-26 15:00 收盘\n> **温度**：58°C 温和偏多\n\n## 〇、市场全景\n\n- 全 A 震荡修复，成交额温和放大。\n"


def _sample_concept_master(*, extra_rows: int = 0) -> str:
    rows = [f"| 概念{i} | 主升 | 逻辑{i} | 强 | 2026-12-26 | 验证{i} | 标的{i} |" for i in range(max(1, extra_rows))]
    return "\n".join([
        "# 概念与催化总表", "", "最后更新：2026-12-26", "",
        "## 活跃概念", "", "| 概念 | 当前阶段 | 逻辑 | 持续性 | 最近更新 | 下一个验证节点 | 核心标的 |", "| --- | --- | --- | --- | --- | --- | --- |", *rows, "",
        "## 观察池", "", "| 方向 | 参照板块 | AMV 多空 | 待验证 |", "| --- | --- | --- | --- |", "| 光模块 | 881101.TI | 多（+2.1%） | 订单 |", "",
        "## 产业链链位映射", "", "| 概念 | 上游 | 本环节 | 下游 |", "| --- | --- | --- | --- |", "| 半导体 | 材料 | 制造（中芯国际） | 终端 |", "",
        "## 已归档", "", "| 概念 | 说明 |", "| --- | --- |", "| 旧概念 | 退潮归档 |", "",
    ])


def test_hosts_zero_token_probe_hana_and_cli_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hana_home = tmp_path / ".hanako"
    _write_hana_info(hana_home, port=19999, pid=9999)
    seen_trust_env: list[bool] = []
    import tools.agent_bridge.hosts as hosts_mod

    class _MockClient:
        def __init__(self, *, trust_env: bool = True, timeout: float = 1.0) -> None:
            seen_trust_env.append(trust_env)
        def __enter__(self) -> _MockClient: return self
        def __exit__(self, *args: Any) -> None: return None
        def get(self, url: str, headers: dict[str, str]) -> _FakeResp:
            assert url == "http://127.0.0.1:19999/api/agents"
            assert headers["Authorization"] == "Bearer tok_test_123"
            return _FakeResp(200, {"agents": [{"id": "exec-helper", "name": "极简助手"}]})

    monkeypatch.setattr(hosts_mod.httpx, "Client", _MockClient)
    assert _default_local_get("http://127.0.0.1:19999/api/agents", headers={"Authorization": "Bearer tok_test_123"}, timeout=1.5).status_code == 200
    assert seen_trust_env == [False]

    home_dir, appdata, local_appdata = tmp_path / "home", tmp_path / "AppData" / "Roaming", tmp_path / "AppData" / "Local"
    for p, txt in (
        (appdata / "npm" / "claude.cmd", "@echo off\n"),
        (local_appdata / "Programs" / "codex" / "bin" / "codex.exe", "stub"),
        (home_dir / ".local" / "bin" / "gemini.cmd", "@echo off\n"),
        (home_dir / ".claude" / ".credentials.json", '{"ok": true}'),
        (home_dir / ".codex" / "auth.json", '{"token": "x"}'),
    ):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")

    env = {"APPDATA": str(appdata), "LOCALAPPDATA": str(local_appdata), "USERPROFILE": str(home_dir)}
    cfg_path = tmp_path / "state" / "agent_host.json"
    snap = detect_hosts(hana_home=hana_home, home_dir=home_dir, env=env, pid_checker=lambda pid: pid == 9999, which_fn=lambda _: None, config_path=cfg_path)
    assert snap["recommended_host"] == "hana"
    assert [h["id"] for h in snap["hosts"]] == list(HOST_PRIORITY)
    assert snap["by_id"]["hana"]["agents"] == [{"id": "exec-helper", "name": "极简助手"}]
    assert snap["by_id"]["claude_code"]["available"] and snap["by_id"]["claude_code"]["likely_authed"]
    assert snap["by_id"]["codex"]["available"] and snap["by_id"]["codex"]["likely_authed"]
    assert snap["by_id"]["gemini_cli"]["available"] and not snap["by_id"]["gemini_cli"]["likely_authed"]
    assert snap["by_id"]["workbuddy"]["available"] and snap["by_id"]["web_ai"]["available"]
    for h in snap["hosts"]:
        assert set(h["capabilities"].keys()) == {"fs_local", "exec_local", "headless_spawn", "session_wake"}

    save_host_preferences("hana", preferred_hana_agent="exec-helper", config_path=cfg_path)
    loaded = load_host_preferences(config_path=cfg_path)
    assert loaded["preferred_host"] == "hana" and loaded["preferred_hana_agent"] == "exec-helper"
    res = resolve_active_host(hana_home=hana_home, home_dir=home_dir, env=env, pid_checker=lambda _: False, which_fn=lambda _: None, config_path=cfg_path)
    assert not res["ok"] and res["error_code"] == "HOST_UNAVAILABLE" and res["requested_host"] == "hana"
    assert {"claude_code", "workbuddy", "web_ai"}.issubset({c["id"] for c in res["candidates"]})


def test_policies_block_tier3_concept_master_and_workspace_writes(tmp_path: Path) -> None:
    ws, dd, cfg = tmp_path / "工作区 中文", tmp_path / "工作区 中文" / "data", tmp_path / "agent_host.json"
    with pytest.raises(AgentBridgeError) as exc_info:
        create_and_dispatch_run("concept_master", requested_host="web_ai", workspace_dir=ws, data_dir=dd, config_path=cfg)
    assert exc_info.value.code == "TIER_NOT_SUPPORTED" and TASK_POLICIES["concept_master"].requires_fs_local
    for tt in ("stock_deep", "quick_ask", "ledger_extract"):
        for tgt in (ws / "夏天-activity" / "每日复盘" / "日复盘 2026-12-26.md", ws / "夏天-activity" / "概念追踪" / "概念与催化总表.md"):
            with pytest.raises(AgentBridgeError) as exc_w:
                assert_commit_path_allowed(tt, tgt, ws)
            assert exc_w.value.code == "WRITE_FORBIDDEN"


def test_windows_chinese_space_paths_posix_and_portable_python(tmp_path: Path) -> None:
    portable = tmp_path / "便携包 测试"
    (portable / "runtime").mkdir(parents=True)
    fake_py = portable / "runtime" / "python.exe"
    fake_py.write_text("", encoding="utf-8")
    ws, dd, cfg = portable / "工作区 空格", portable / "工作区 空格" / "data", portable / "state" / "agent_host.json"
    assert "\\" not in to_posix_path(fake_py) and resolve_python_exe(portable_root=portable) == to_posix_path(fake_py)
    run = create_and_dispatch_run("daily_review", requested_host="workbuddy", date="2026-12-26", workspace_dir=ws, data_dir=dd, portable_root=portable, config_path=cfg)
    assert run["ok"] and run["status"] == "WAITING_OUTPUT"
    assert "\\" not in run["run_dir"] and "\\" not in run["output_path"] and "\\" not in run["watch_command"]
    task_md = (Path(run["run_dir"]) / "task.md").read_text(encoding="utf-8")
    assert "\\" not in task_md and f'"{to_posix_path(fake_py)}"' in task_md and to_posix_path(ws) in task_md


def test_hana_mock_dispatch_and_poll_auto_commit(tmp_path: Path) -> None:
    ws, dd, hana_home, cfg = tmp_path / "ws", tmp_path / "ws" / "data", tmp_path / ".hanako", tmp_path / "agent_host.json"
    _write_hana_info(hana_home, port=19889, pid=1111)
    ws_sent: list[tuple[int, str, dict[str, Any]]] = []
    streaming_state: dict[str, Any] = {"val": True, "err": False}

    def _fake_http(method: str, url: str, **kwargs: Any) -> _FakeResp:
        if url.endswith("/api/agents"):
            return _FakeResp(200, [{"id": "exec-helper", "name": "极简助手"}])
        if url.endswith("/api/sessions/new-detached"):
            assert kwargs["json"]["namespace"] == "code" and "\\" not in kwargs["json"]["cwd"]
            return _FakeResp(200, {"sessionId": "sid_abc", "path": "code/sid_abc"})
        if url.endswith("/api/ws-ticket"):
            return _FakeResp(200, {"ticket": "tkt_xyz"})
        if "/api/sessions?namespace=all" in url:
            return _FakeResp(500, {}) if streaming_state["err"] else _FakeResp(200, {"sessions": [{"sessionId": "sid_abc", "listStatus": {"isStreaming": streaming_state["val"]}}]})
        if "/api/sessions/messages" in url:
            return _FakeResp(200, {"messages": [{"role": "assistant", "text": "done"}]})
        return _FakeResp(404, {})

    run = create_and_dispatch_run(
        "daily_review", requested_host="hana", date="2026-12-26", workspace_dir=ws, data_dir=dd, hana_home=hana_home,
        config_path=cfg, pid_checker=lambda pid: pid == 1111, http_get=lambda url, **kw: _fake_http("GET", url, **kw),
        http_request=_fake_http, ws_sender=lambda p, path, msg: ws_sent.append((p, path, msg)),
    )
    assert run["ok"] and run["status"] == "RUNNING" and run["session_id"] == "sid_abc"
    assert len(ws_sent) == 1 and "wsTicket=tkt_xyz" in ws_sent[0][1]
    assert get_run_status(run["run_id"], data_dir=dd, workspace_dir=ws, hana_home=hana_home, http_request=_fake_http)["hana_poll"]["is_streaming"]

    Path(run["output_path"]).write_text(_sample_review_md("2026-12-26"), encoding="utf-8")
    streaming_state["err"] = True
    st_err = get_run_status(run["run_id"], data_dir=dd, workspace_dir=ws, hana_home=hana_home, http_request=_fake_http)
    assert st_err["status"] == "RUNNING" and not st_err["hana_poll"]["poll_ok"]

    streaming_state.update({"err": False, "val": False})
    st2 = get_run_status(run["run_id"], data_dir=dd, workspace_dir=ws, hana_home=hana_home, http_request=_fake_http)
    assert st2["status"] == "COMMITTED" and Path(st2["committed_path"]).is_file()


def test_cli_stdin_dispatch_and_reject_stdout_fake_success(tmp_path: Path) -> None:
    ws, dd, cfg, home_dir = tmp_path / "ws", tmp_path / "ws" / "data", tmp_path / "agent_host.json", tmp_path / "home"
    fake_cli = tmp_path / "claude.cmd"
    fake_cli.write_text("@echo off\n", encoding="utf-8")
    (home_dir / ".claude").mkdir(parents=True)
    (home_dir / ".claude" / ".credentials.json").write_text('{"ok": true}', encoding="utf-8")
    captured: dict[str, Any] = {}

    def _fake_runner(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.update({"cmd": cmd, "kwargs": kwargs})
        return subprocess.CompletedProcess(cmd, 0, stdout="Rate limit exceeded. sk-secret1234567890", stderr="")

    run = create_and_dispatch_run(
        "daily_review", requested_host="claude_code", date="2026-12-26", user_prompt="超长提示词" * 2000,
        workspace_dir=ws, data_dir=dd, home_dir=home_dir, config_path=cfg,
        which_fn=lambda n: str(fake_cli) if n == "claude" else None, subprocess_runner=_fake_runner,
    )
    assert not run["ok"] and run["status"] == "FAILED" and run["error_code"] == "OUTPUT_MISSING"
    assert "sk-secret" not in run["error_detail"] and "<REDACTED_KEY>" in run["error_detail"]
    assert captured["kwargs"]["env"]["PYTHONUTF8"] == "1"
    assert Path(captured["kwargs"]["cwd"]).resolve() == Path(run["run_dir"]).resolve()
    assert len(" ".join(captured["cmd"])) < 512 and "超长提示词" not in " ".join(captured["cmd"])
    assert not (ws / "夏天-activity" / "每日复盘" / "日复盘 2026-12-26.md").exists()


def test_workbuddy_watch_auto_commit_and_clipboard_envelope_mismatch(tmp_path: Path) -> None:
    ws, dd, cfg = tmp_path / "ws", tmp_path / "ws" / "data", tmp_path / "agent_host.json"
    wb = create_and_dispatch_run("daily_review", requested_host="workbuddy", date="2026-12-26", workspace_dir=ws, data_dir=dd, config_path=cfg)
    out_p = Path(wb["output_path"])
    out_p.write_text("<think>内部推理</think>\n好的，已为您生成：\n```markdown\n" + _sample_review_md("2026-12-26") + "```\n希望以上内容对您有帮助。", encoding="utf-8")
    os.utime(out_p, (time.time() - 5.0, time.time() - 5.0))
    st = get_run_status(wb["run_id"], data_dir=dd, workspace_dir=ws, stability_s=0.5)
    assert st["ok"] and st["status"] == "COMMITTED"
    target = Path(st["committed_path"])
    raw_bytes = target.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")
    saved = raw_bytes.decode("utf-8")
    assert saved.startswith("# 日复盘 2026-12-26") and "<think>" not in saved and "```" not in saved and "希望以上内容" not in saved
    assert not list(target.parent.glob("*.tmp"))

    cb = create_and_dispatch_run("daily_review", requested_host="web_ai", date="2026-12-25", workspace_dir=ws, data_dir=dd, config_path=cfg)
    assert cb["status"] == "WAITING_PASTE"
    good_env = format_bp_envelope(cb["run_id"], "daily_review", "2026-12-25")
    for bad_text in (
        f"{format_bp_envelope('other', 'stock_deep', '600519.SH')}\n{_sample_review_md('2026-12-25')}\n{good_env}",
        f"{format_bp_envelope('stale', 'daily_review', '2026-12-25')}\n{_sample_review_md('2026-12-25')}\n{good_env}",
        f"{good_env}\n{_sample_review_md('2026-12-25')}",
        _sample_review_md("2026-12-25"),
    ):
        with pytest.raises(AgentBridgeError) as exc_e:
            commit_run_output(cb["run_id"], pasted_text=bad_text, data_dir=dd, workspace_dir=ws)
        assert exc_e.value.code == "ENVELOPE_MISMATCH"
    assert not (ws / "夏天-activity" / "每日复盘" / "日复盘 2026-12-25.md").exists()
    assert commit_run_output(cb["run_id"], pasted_text=f"{good_env}\n{_sample_review_md('2026-12-25')}\n{good_env}", data_dir=dd, workspace_dir=ws)["status"] == "COMMITTED"


def test_optimistic_lock_conflict_and_concept_shrink_guard(tmp_path: Path) -> None:
    ws, dd, cfg = tmp_path / "ws", tmp_path / "ws" / "data", tmp_path / "agent_host.json"
    review_dir = ws / "夏天-activity" / "每日复盘"
    review_dir.mkdir(parents=True)
    target_rev = review_dir / "日复盘 2026-12-26.md"
    target_rev.write_text(_sample_review_md("2026-12-26"), encoding="utf-8")

    run = create_and_dispatch_run("daily_review", requested_host="workbuddy", date="2026-12-26", workspace_dir=ws, data_dir=dd, config_path=cfg)
    Path(run["output_path"]).write_text(_sample_review_md("2026-12-26") + "\n- 新稿内容\n", encoding="utf-8")
    assert commit_run_output(run["run_id"], data_dir=dd, workspace_dir=ws)["error_code"] == "FORMAL_REVIEW_EXISTS"

    target_rev.write_text(_sample_review_md("2026-12-26") + "\n- 手工新增批注\n", encoding="utf-8")
    res_c = commit_run_output(run["run_id"], data_dir=dd, workspace_dir=ws)
    assert not res_c["ok"] and res_c["status"] == "CONFLICT" and "手工新增批注" in target_rev.read_text(encoding="utf-8")
    res_f = commit_run_output(run["run_id"], force_overwrite=True, data_dir=dd, workspace_dir=ws)
    assert res_f["ok"] and compute_file_sha256(target_rev) == res_f["committed_sha256"]
    assert commit_run_output(run["run_id"], data_dir=dd, workspace_dir=ws)["status"] == "COMMITTED"

    c_dir = ws / "夏天-activity" / "概念追踪"
    c_dir.mkdir(parents=True)
    (c_dir / "概念与催化总表.md").write_text(_sample_concept_master(extra_rows=20), encoding="utf-8")
    c_run = create_and_dispatch_run("concept_master", requested_host="workbuddy", workspace_dir=ws, data_dir=dd, config_path=cfg)
    Path(c_run["output_path"]).write_text("## 活跃概念\n| a | b |\n", encoding="utf-8")
    with pytest.raises(AgentBridgeError) as exc_sec:
        commit_run_output(c_run["run_id"], data_dir=dd, workspace_dir=ws)
    assert exc_sec.value.code == "CONTRACT_VIOLATION"
    Path(c_run["output_path"]).write_text(_sample_concept_master(extra_rows=1), encoding="utf-8")
    with pytest.raises(AgentBridgeError) as exc_shrink:
        commit_run_output(c_run["run_id"], data_dir=dd, workspace_dir=ws)
    assert exc_shrink.value.code == "CONTENT_SHRINK_GUARD"
    assert commit_run_output(c_run["run_id"], force_overwrite=True, data_dir=dd, workspace_dir=ws)["ok"]


def test_slot_lease_and_gc_keep_20_and_thin_locator(tmp_path: Path) -> None:
    ws, dd, cfg, home_dir = tmp_path / "ws", tmp_path / "ws" / "data", tmp_path / "agent_host.json", tmp_path / "home"
    runs_dir = dd / "panel_v2" / "agent_runs"
    active_dir = runs_dir / "20261226_100000_active1"
    active_dir.mkdir(parents=True)
    for status in ("RUNNING", "WAITING_OUTPUT", "CREATED"):
        (active_dir / "run.json").write_text(json.dumps({"run_id": active_dir.name, "slot_key": "daily_review:2026-12-26", "status": status, "created_ts": time.time(), "pid": 5555}), encoding="utf-8")
        busy = create_and_dispatch_run("daily_review", requested_host="workbuddy", date="2026-12-26", workspace_dir=ws, data_dir=dd, config_path=cfg, pid_checker=lambda pid: pid == 5555)
        assert not busy["ok"] and busy["error_code"] == "SLOT_BUSY"

    for i in range(25):
        d = runs_dir / f"20261225_00{i:02d}00_done{i:02d}"
        d.mkdir(parents=True)
        (d / "run.json").write_text(json.dumps({"run_id": d.name, "status": "COMMITTED", "finished_at": f"2026-12-25T10:{i:02d}:00+08:00"}), encoding="utf-8")
    assert len(gc_old_runs(runs_dir, keep=20)) == 5 and active_dir.is_dir()

    inst = install_thin_locator("claude_code", home_dir=home_dir, workspace_dir=ws, port=8812)
    assert inst["ok"] and inst["skill_lines"] <= 30 and inst["locator_lines"] == 3
    assert inspect_thin_locators(home_dir=home_dir, workspace_dir=ws)["locators"]["claude_code"]["installed"]
    assert not remove_thin_locator("claude_code", home_dir=home_dir, workspace_dir=ws)["skipped"]
    assert not Path(inst["locator_dir"]).exists()

    real_dir = home_dir / ".claude" / "skills" / "battle-panel"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_skill = real_dir / "SKILL.md"
    real_skill.write_text("---\nname: battle-panel\n---\n正式自定义内容\n", encoding="utf-8")
    (real_dir / "locator.json").write_text('{"panel_port": 8810}\n', encoding="utf-8")
    remove_thin_locator("claude_code", home_dir=home_dir, workspace_dir=ws)
    assert real_skill.is_file() and not (real_dir / "locator.json").exists()


def test_clean_model_output_edge_cases() -> None:
    assert json.loads(clean_model_output("<think>hmm</think>\nSure, here is the JSON:\n```json\n{\"stocks\": [{\"code\": \"600519.SH\"}]}\n```\n", is_json=True)) == {"stocks": [{"code": "600519.SH"}]}
    assert "请严格执行止损。" in clean_model_output("# 标题\n\n请严格执行止损。\n")


def test_p1_fixes_windows_cmd_parens_terminal_commit_and_custom_skill_guard(tmp_path: Path) -> None:
    ws = tmp_path / "挺哥 桌面 (测试)" / "工作区"
    dd, cfg, home_dir = ws / "data", tmp_path / "agent_host.json", tmp_path / "home"
    # 1. Non-portable thin locator writes real workspace_dir and refuses to overwrite custom SKILL.md
    inst = install_thin_locator("claude_code", home_dir=home_dir, workspace_dir=ws, port=8810)
    loc_doc = json.loads(Path(inst["locator_path"]).read_text(encoding="utf-8"))
    assert loc_doc.get("workspace_dir") == to_posix_path(ws) and "launcher_json" not in loc_doc
    custom_dir = home_dir / ".codex" / "skills" / "battle-panel"
    custom_dir.mkdir(parents=True)
    custom_skill = custom_dir / "SKILL.md"
    custom_skill.write_text("# 用户手写技能\n", encoding="utf-8")
    with pytest.raises(AgentBridgeError) as exc_sk:
        install_thin_locator("codex", home_dir=home_dir, workspace_dir=ws)
    assert exc_sk.value.code == "EXISTING_CUSTOM_SKILL" and custom_skill.read_text(encoding="utf-8") == "# 用户手写技能\n"

    # 2. CANCELLED run cannot be committed even with force_overwrite=True; allow_formal_overwrite still enforces sha256 CONFLICT
    from tools.agent_bridge import cancel_run
    r_c = create_and_dispatch_run("daily_review", requested_host="workbuddy", date="2026-12-23", workspace_dir=ws, data_dir=dd, config_path=cfg)
    Path(r_c["output_path"]).write_text(_sample_review_md("2026-12-23"), encoding="utf-8")
    cancel_run(r_c["run_id"], data_dir=dd)
    with pytest.raises(AgentBridgeError) as exc_t:
        commit_run_output(r_c["run_id"], force_overwrite=True, data_dir=dd, workspace_dir=ws)
    assert exc_t.value.code == "RUN_TERMINAL"

    rev_p = ws / "夏天-activity" / "每日复盘" / "日复盘 2026-12-22.md"
    rev_p.parent.mkdir(parents=True, exist_ok=True)
    rev_p.write_text(_sample_review_md("2026-12-22"), encoding="utf-8")
    r_f = create_and_dispatch_run("daily_review", requested_host="workbuddy", date="2026-12-22", workspace_dir=ws, data_dir=dd, config_path=cfg)
    Path(r_f["output_path"]).write_text(_sample_review_md("2026-12-22") + "\n- AI新稿\n", encoding="utf-8")
    rev_p.write_text(_sample_review_md("2026-12-22") + "\n- 人工中途改稿\n", encoding="utf-8")
    res_conf = commit_run_output(r_f["run_id"], allow_formal_overwrite=True, data_dir=dd, workspace_dir=ws)
    assert not res_conf["ok"] and res_conf["error_code"] == "CONFLICT" and "人工中途改稿" in rev_p.read_text(encoding="utf-8")

    # 3. Windows real .cmd execution with Chinese + spaces + parentheses () in BOTH .cmd path and run_dir
    if os.name == "nt":
        for folder in ("挺哥 桌面 (测试)", "挺哥(测试)"):
            b = tmp_path / f"real_{folder}"
            b.mkdir(parents=True, exist_ok=True)
            cmd_f = b / "claude.cmd"
            cmd_f.write_text("@echo off\r\nchcp 65001 >nul\r\necho # 日复盘 2026-12-21（周一 · 实跑）> output\\draft.md\r\n", encoding="utf-8")
            (home_dir / ".claude").mkdir(parents=True, exist_ok=True)
            (home_dir / ".claude" / ".credentials.json").write_text('{"ok": true}', encoding="utf-8")
            run_win = create_and_dispatch_run(
                "daily_review", requested_host="claude_code", date="2026-12-21",
                workspace_dir=b / "ws", data_dir=b / "ws" / "data", home_dir=home_dir,
                config_path=b / "host.json", which_fn=lambda n, _p=str(cmd_f): _p if n == "claude" else None,
            )
            assert run_win["ok"] and run_win["status"] == "COMMITTED", f"Windows .cmd failed under {folder}: {run_win}"
