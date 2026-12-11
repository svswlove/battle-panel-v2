# -*- coding: utf-8 -*-
"""`data.ops_run` / `ctx.ops_run` 契约测试（2026-10-24 N2 追补）。

三件事必须锁住：
1. manifest 字段解析：默认 False、显式 true 生效、非布尔 → ContractError、public() 透出；
2. 白名单闸：未声明调 `ctx.ops_run` → PermissionError，且**不碰底层**；
3. 门面行为：透传 name、旧仓缺失/导入失败显式报错、超时不杀在跑的调用。

铁律：**任何用例都不真跑 schtasks** —— 一律 monkeypatch `_load_legacy` 或改
`LEGACY_OPS_STATUS` 指向 tmp 假文件。
"""
from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.contract import (  # noqa: E402
    ContractError,
    PluginContext,
    validate_manifest,
)
from app.plugins.ops import ops_run as plugin_ops_run  # noqa: E402
from tools import ops_runner as core_ops_run  # noqa: E402


def _manifest(ops_run_flag: object = "absent", include_subprocess: bool = True) -> dict:
    m = {
        "manifest_version": 1,
        "id": "opsprobe",
        "name": "触发探针",
        "version": "0.0.1",
        "min_core_version": "0.1.0",
        "enabled": True,
        "kind": "domain",
        "backend": {"module": "backend", "entry": "register", "mount": "root"},
        "data": {"read": [], "panel": [], "write": []},
    }
    if ops_run_flag != "absent":
        m["data"]["ops_run"] = ops_run_flag
    if include_subprocess:
        m["data"]["subprocesses"] = ["ops_runner"]
    return m


@pytest.fixture()
def pdir(tmp_path: Path) -> Path:
    d = tmp_path / "opsprobe"
    d.mkdir()
    return d


@pytest.fixture(autouse=True)
def _bridge_runner(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """常规单测将 plugin_ops_run._invoke_runner 在进程内桥接到 tools.ops_runner.dispatch。"""
    if request.node.name.startswith("test_plugin_ops_run_"):
        return

    def _fake_invoke(args, timeout_s=30.0, ctx=None):
        res = core_ops_run.dispatch(args)
        if not res.get("ok"):
            et = res.get("error_type")
            detail = str(res.get("detail") or "ops_runner 执行失败")
            if et == "ValueError":
                raise ValueError(detail)
            raise plugin_ops_run.OpsRunError(detail)
        return {"ok": True, "result": res.get("result")}

    monkeypatch.setattr(plugin_ops_run, "_invoke_runner", _fake_invoke)


# ---------------------------------------------------------------- manifest 解析


def test_ops_run_defaults_false(pdir: Path) -> None:
    m = validate_manifest(_manifest(), pdir)
    assert m.ops_run is False
    assert m.public()["data"]["ops_run"] is False


def test_ops_run_true(pdir: Path) -> None:
    m = validate_manifest(_manifest(True), pdir)
    assert m.ops_run is True
    assert m.public()["data"]["ops_run"] is True


@pytest.mark.parametrize("bad", [1, 0, "true", "1", None, [], {}])
def test_ops_run_must_be_bool(pdir: Path, bad) -> None:
    """非布尔 → ContractError（不静默当 False/True）。对齐 data.feed / data.paper 口径。"""
    with pytest.raises(ContractError):
        validate_manifest(_manifest(bad), pdir)


# ---------------------------------------------------------------- 白名单闸


def test_ops_run_requires_declaration(pdir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def _boom(*_a, **_kw):
        raise AssertionError("未声明就不许加载旧仓")
    monkeypatch.setattr(core_ops_run, "_load_legacy", _boom)
    ctx = PluginContext(validate_manifest(_manifest(), pdir))
    with pytest.raises(PermissionError):
        ctx.ops_run("OH_Fupan")
    assert calls == []


def test_ops_run_declared_but_legacy_missing(pdir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """声明了 true 但旧仓文件不存在 → RuntimeError（不降级成 ok:false）。"""
    monkeypatch.setattr(core_ops_run, "LEGACY_OPS_STATUS", Path("Z:/nope/ops_status.py"))
    core_ops_run.reset_cache()
    ctx = PluginContext(validate_manifest(_manifest(True), pdir))
    with pytest.raises(RuntimeError) as exc:
        ctx.ops_run("OH_Fupan")
    assert "旧仓聚合器不存在" in str(exc.value)


# ---------------------------------------------------------------- 门面行为


def test_run_passes_name_and_returns_verbatim(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    payload = {"ok": True, "reason": "ok", "task": "OH_Fupan",
               "ts": "2026-10-24 13:30:00", "message": "已触发"}

    def run_manual(name: str) -> dict:
        seen.append(name)
        return payload
    monkeypatch.setattr(core_ops_run, "_load_legacy",
                        lambda: types.SimpleNamespace(run_manual=run_manual))
    out = core_ops_run.run("  OH_Fupan  ")
    assert seen == ["OH_Fupan"], "两端空白要 strip"
    assert out == payload, "原样透传，不补键不改写"


def test_run_wraps_exception_as_dict(monkeypatch: pytest.MonkeyPatch) -> None:
    """旧仓内部抛异常 → 折成 `{ok:false, reason:'error'}`（HTTP 层仍能 200 如实回报）。"""
    def run_manual(_name: str) -> dict:
        raise PermissionError("filelock 被占")
    monkeypatch.setattr(core_ops_run, "_load_legacy",
                        lambda: types.SimpleNamespace(run_manual=run_manual))
    out = core_ops_run.run("OH_Fupan")
    assert out["ok"] is False and out["reason"] == "error"
    assert "PermissionError" in out["message"] and "filelock" in out["message"]


def test_run_bad_return_type(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(core_ops_run, "_load_legacy",
                        lambda: types.SimpleNamespace(run_manual=lambda n: ["nope"]))
    out = core_ops_run.run("OH_Fupan")
    assert out["ok"] is False and out["reason"] == "bad_response"


def test_run_blank_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(core_ops_run, "_load_legacy",
                        lambda: types.SimpleNamespace(run_manual=lambda n: {}))
    for bad in ("", "   ", None, 123):
        with pytest.raises(ValueError):
            core_ops_run.run(bad)  # type: ignore[arg-type]


def test_run_timeout_does_not_kill_inflight(monkeypatch: pytest.MonkeyPatch) -> None:
    """超时返回 dict；在跑的那次调用不被强杀（跑完自己写结果，不抛）。"""
    done: list[str] = []

    def run_manual(name: str) -> dict:
        time.sleep(0.25)
        done.append(name)
        return {"ok": True, "task": name}
    monkeypatch.setattr(core_ops_run, "_load_legacy",
                        lambda: types.SimpleNamespace(run_manual=run_manual))
    out = core_ops_run.run("OH_Fupan", timeout_s=0.05)
    assert out["ok"] is False and out["reason"] == "timeout"
    assert done == [], "主线程已返回"
    time.sleep(0.4)
    assert done == ["OH_Fupan"], "后台那次必须自己跑完（未被杀）"


# ---------------------------------------------------------------- 旧仓定位与加载


def test_legacy_path_points_at_engine_ops_status() -> None:
    assert core_ops_run.LEGACY_OPS_STATUS.name == "ops_status.py"
    assert core_ops_run.LEGACY_OPS_STATUS.parent.name == "ops"
    assert core_ops_run.LEGACY_OPS_STATUS.parent.parent.name == "engine"


def test_load_legacy_real_module_exposes_run_manual() -> None:
    """真旧仓存在时：能加载且 `run_manual` 可调（**只加载，不调用**，不会起进程）。"""
    if not core_ops_run.LEGACY_OPS_STATUS.is_file():
        pytest.skip("旧仓不在本机：%s" % core_ops_run.LEGACY_OPS_STATUS)
    core_ops_run.reset_cache()
    module = core_ops_run._load_legacy()
    assert callable(module.run_manual)
    # 再取一次走缓存（同一个对象）
    assert core_ops_run._load_legacy() is module


def test_load_legacy_import_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad = tmp_path / "ops_status.py"
    bad.write_text("def run_manual(\n", encoding="utf-8")     # 语法错
    monkeypatch.setattr(core_ops_run, "LEGACY_OPS_STATUS", bad)
    core_ops_run.reset_cache()
    with pytest.raises(core_ops_run.OpsRunError) as exc:
        core_ops_run._load_legacy()
    assert "导入失败" in str(exc.value)


def test_load_legacy_missing_run_manual(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good = tmp_path / "ops_status.py"
    good.write_text("X = 1\n", encoding="utf-8")
    monkeypatch.setattr(core_ops_run, "LEGACY_OPS_STATUS", good)
    core_ops_run.reset_cache()
    with pytest.raises(core_ops_run.OpsRunError) as exc:
        core_ops_run._load_legacy()
    assert "缺少 run_manual" in str(exc.value)


def test_engine_dir_not_left_on_sys_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """调用结束后不把旧仓 engine 目录永久留在 sys.path（同 ctx.lib 口径）。"""
    monkeypatch.setattr(core_ops_run, "_load_legacy",
                        lambda: types.SimpleNamespace(run_manual=lambda n: {"ok": True}))
    engine_dir = str(core_ops_run.paths.WS / "engine")
    before = list(sys.path)
    core_ops_run.run("OH_Fupan")
    after = list(sys.path)
    assert after == before, "sys.path 必须原样恢复"
    if engine_dir not in before:
        assert engine_dir not in after


# ---------------------------------------------------------------- 插件侧 ops_run 子进程桥接契约


def test_plugin_ops_run_dispatches_via_ctx_run_subprocess(pdir: Path) -> None:
    seen: list[tuple[str, list[str], float]] = []
    ctx = PluginContext(validate_manifest(_manifest(True), pdir))

    def _fake_sub(name: str, args=None, *, timeout_s: float = 30.0):
        seen.append((name, list(args or []), timeout_s))
        payload = {"ok": True, "result": {"ok": True, "reason": "ok", "task": "OH_Fupan"}}
        return {"ok": True, "returncode": 0, "stdout": plugin_ops_run.SENTINEL + json.dumps(payload), "stderr": "", "timed_out": False}

    ctx.run_subprocess = _fake_sub  # type: ignore[method-assign]
    out = plugin_ops_run.run("OH_Fupan", timeout_s=12.0, ctx=ctx)
    assert out == {"ok": True, "reason": "ok", "task": "OH_Fupan"}
    assert seen == [("ops_runner", ["manual", "OH_Fupan", "--timeout", "12.0"], 14.0)]


def test_plugin_ops_run_timeout_from_subprocess(pdir: Path) -> None:
    ctx = PluginContext(validate_manifest(_manifest(True), pdir))
    ctx.run_subprocess = lambda *_a, **_kw: {"ok": False, "returncode": -1, "stdout": "", "stderr": "timeout", "timed_out": True}  # type: ignore[method-assign]
    out = plugin_ops_run.run("OH_Fupan", timeout_s=5.0, ctx=ctx)
    assert out["ok"] is False and out["reason"] == "timeout" and out["task"] == "OH_Fupan"


def test_plugin_ops_run_propagates_ops_run_error(pdir: Path) -> None:
    ctx = PluginContext(validate_manifest(_manifest(True), pdir))
    err_env = {"ok": False, "error_type": "OpsRunError", "detail": "旧仓聚合器不存在：Z:/x"}
    ctx.run_subprocess = lambda *_a, **_kw: {  # type: ignore[method-assign]
        "ok": True, "returncode": 0,
        "stdout": plugin_ops_run.SENTINEL + json.dumps(err_env, ensure_ascii=False),
        "stderr": "", "timed_out": False,
    }
    with pytest.raises(plugin_ops_run.OpsRunError) as exc:
        plugin_ops_run.run("OH_Fupan", ctx=ctx)
    assert "旧仓聚合器不存在" in str(exc.value)


def test_plugin_ops_run_script_async_and_busy(pdir: Path) -> None:
    import threading

    ctx = PluginContext(validate_manifest(_manifest(True), pdir))
    started = threading.Event()
    release = threading.Event()

    def _fake_sub(name: str, args=None, *, timeout_s: float = 30.0):
        argv = list(args or [])
        if argv and argv[0] == "script-check":
            env = {"ok": True, "result": {"ok": True, "name": argv[1]}}
        else:
            started.set()
            release.wait(2.0)
            env = {"ok": True, "result": {"ok": True, "name": argv[1], "returncode": 0}}
        return {"ok": True, "returncode": 0, "stdout": plugin_ops_run.SENTINEL + json.dumps(env), "stderr": "", "timed_out": False}

    ctx.run_subprocess = _fake_sub  # type: ignore[method-assign]
    first = plugin_ops_run.run_script("probe_script", ctx=ctx)
    assert first == {"ok": True, "name": "probe_script", "started": True}
    assert started.wait(1.0)
    second = plugin_ops_run.run_script("probe_script", ctx=ctx)
    assert second["ok"] is False and second["reason"] == "busy"
    release.set()
    time.sleep(0.05)


def test_plugin_ops_run_requires_subprocess_permission(pdir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import contract as core_contract

    monkeypatch.delitem(core_contract._HOOKS, "ops.run", raising=False)
    ctx = PluginContext(validate_manifest(_manifest(True, include_subprocess=False), pdir))
    with pytest.raises(PermissionError):
        ctx.ops_run("OH_Fupan")


def test_plugin_ops_run_source_is_clean() -> None:
    import ast

    src = (ROOT / "app" / "plugins" / "ops" / "ops_run.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    assert "subprocess" not in [
        n.name for n in ast.walk(tree) if isinstance(n, ast.alias)
    ]
    assert "sys.path" not in src


def test_safe_maintenance_fallback_and_cooldown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    from app.core import paths as core_paths

    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(core_ops_run, "REGISTRY_PATH", tmp_path / "automation_registry.json")

    class _LegacyDenied:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def run_manual(self, name: str) -> dict:
            self.calls.append(name)
            return {"ok": False, "reason": "not_whitelisted", "message": "not in legacy"}

    legacy = _LegacyDenied()
    monkeypatch.setattr(core_ops_run, "_load_legacy", lambda: legacy)

    sub_calls: list[list[str]] = []

    def fake_sub_run(cmd, **kwargs):
        sub_calls.append(list(cmd))
        if "/query" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="TaskName: OH_WsLint_Daily\nStatus: Ready\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="SUCCESS: Attempted to run.\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_sub_run)

    res = core_ops_run.run("OH_WsLint_Daily")
    assert res["ok"] is True
    assert res["reason"] == "ok"
    assert res["task"] == "OH_WsLint_Daily"
    assert legacy.calls == ["OH_WsLint_Daily"]
    assert sub_calls == [
        ["schtasks", "/query", "/tn", "OH_WsLint_Daily", "/fo", "LIST"],
        ["schtasks", "/run", "/tn", "OH_WsLint_Daily"],
    ]

    # 冷却拦截：紧接着再触发同一个任务不得再次调用 schtasks /run
    again = core_ops_run.run("OH_WsLint_Daily")
    assert again["ok"] is False
    assert again["reason"] == "cooldown"
    assert len(sub_calls) == 2


def test_safe_maintenance_fallback_rejects_running_and_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess
    from app.core import paths as core_paths

    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(core_ops_run, "REGISTRY_PATH", tmp_path / "automation_registry.json")
    monkeypatch.setattr(
        core_ops_run, "_load_legacy",
        lambda: types.SimpleNamespace(run_manual=lambda _n: {"ok": False, "reason": "not_whitelisted"}),
    )

    seen_run: list[list[str]] = []

    def fake_sub_run(cmd, **kwargs):
        if "/run" in cmd:
            seen_run.append(list(cmd))
        if "OH-TempCleanup-Weekly" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="Status: Running\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="状态: 已禁用\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_sub_run)

    r1 = core_ops_run.run("OH-TempCleanup-Weekly")
    assert r1["ok"] is False and r1["reason"] == "running"
    r2 = core_ops_run.run("OH_LogRotate_Daily")
    assert r2["ok"] is False and r2["reason"] == "disabled"
    assert seen_run == []


def test_redline_and_trade_tasks_always_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess
    from app.core import paths as core_paths

    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    reg = tmp_path / "automation_registry.json"
    reg.write_text(
        json.dumps({"entries": [{"name": "OH_Custom_Redline", "redline": True}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(core_ops_run, "REGISTRY_PATH", reg)

    def _boom(*_args, **_kwargs):
        raise AssertionError("红线/交易任务绝不应触达旧仓或子进程")

    monkeypatch.setattr(core_ops_run, "_load_legacy", _boom)
    monkeypatch.setattr(subprocess, "run", _boom)

    for bad_name in (
        "QMT_AutoBuy_Morning",
        "QMT_Redline_Task",
        "exit_executor",
        "auto_buy",
        "OH_Custom_Redline",
        "OH_Bad;whoami",
    ):
        res = core_ops_run.run(bad_name)
        assert res["ok"] is False
        assert res["reason"] == "redline_forbidden"

    non_safe = core_ops_run._run_whitelisted_schtask("PanelV2_KeepAlive")
    assert non_safe["ok"] is False
    assert non_safe["reason"] == "redline_forbidden"
