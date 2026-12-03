# -*- coding: utf-8 -*-
"""运维计划任务与固定动作桥接层（批 3b 由 app/core/ops_run.py 下沉至 ops 插件）。

插件侧不含任何子进程直接调用与路径修改：所有旧仓桥接执行统一委托核心白名单
`ctx.run_subprocess('ops_runner', ...)` 执行，并保留同源并发锁与超时分档。
"""
from __future__ import annotations

import json
import threading
from contextvars import ContextVar
from typing import Any, Sequence

from app.core import paths

OPS_ACTIONS: dict[str, str] = {
    "amv_refresh": "按需刷新实时活跃市值",
    "sector_backfill": "板块轨迹缺口补齐",
    "ops_snapshot": "重算后台监控快照 ops_status.json",
}

AMV_REFRESH_TIMEOUT_S = 20.0
SENTINEL = "__OPS_RUNNER_JSON__:"

_CTX_VAR: ContextVar[Any] = ContextVar("ops_run_ctx", default=None)
_DEFAULT_CTX: Any = None

_ACTION_LOCKS: dict[str, threading.Lock] = {
    "amv_refresh": threading.Lock(),
    "sector_backfill": threading.Lock(),
    "ops_snapshot": threading.Lock(),
}
_SCRIPT_LOCKS: dict[str, threading.Lock] = {}
_SCRIPT_GUARD = threading.Lock()


class OpsRunError(RuntimeError):
    """旧仓聚合器或桥接执行器不可用。"""


def bind_ctx(ctx: Any) -> None:
    """绑定插件上下文（由 ops.backend.register(ctx) 注入）。"""
    global _DEFAULT_CTX
    _DEFAULT_CTX = ctx


def _active_ctx(ctx: Any = None) -> Any:
    return ctx or _CTX_VAR.get() or _DEFAULT_CTX


def reset_cache() -> None:
    """测试隔离占位（旧仓模块缓存在子进程 tools/ops_runner.py 内）。"""
    return None


def _parse_envelope(stdout: str, stderr: str) -> dict[str, Any]:
    for line in reversed((stdout or "").splitlines()):
        if line.startswith(SENTINEL):
            raw = line[len(SENTINEL):]
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
    raise OpsRunError((stderr or stdout or "ops_runner 无结构化返回")[-400:])


def _invoke_runner(args: Sequence[str], timeout_s: float, ctx: Any = None) -> dict[str, Any]:
    active_ctx = _active_ctx(ctx)
    runner = getattr(active_ctx, "run_subprocess", None) if active_ctx is not None else None
    if not callable(runner):
        raise OpsRunError("ops 插件上下文未就绪（缺少 run_subprocess 通道）")
    res = runner("ops_runner", list(args), timeout_s=timeout_s)
    if res.get("timed_out"):
        return {"ok": False, "timed_out": True, "stderr": res.get("stderr") or "timeout"}
    env = _parse_envelope(res.get("stdout") or "", res.get("stderr") or "")
    if not env.get("ok"):
        et = env.get("error_type")
        detail = str(env.get("detail") or "ops_runner 执行失败")
        if et == "ValueError":
            raise ValueError(detail)
        raise OpsRunError(detail)
    return {"ok": True, "result": env.get("result")}


def run(name: str, timeout_s: float = 30.0, ctx: Any = None) -> dict[str, Any]:
    """手动触发一个数据类计划任务。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("ops_run 的任务名必须是非空字符串")
    task = name.strip()
    active_ctx = _active_ctx(ctx)
    if active_ctx is not None and hasattr(active_ctx, "manifest") and not active_ctx.manifest.ops_run:
        raise PermissionError(f"插件 {active_ctx.id} 未在 manifest.data.ops_run 声明 true")
    env = _invoke_runner(["manual", task, "--timeout", str(timeout_s)], timeout_s=float(timeout_s) + 2.0, ctx=active_ctx)
    if env.get("timed_out"):
        return {
            "ok": False,
            "reason": "timeout",
            "task": task,
            "message": "手动触发超过 %gs 未返回（底层调用可能仍在进行，稍后看任务状态）" % float(timeout_s),
        }
    result = env.get("result")
    if not isinstance(result, dict):
        return {
            "ok": False,
            "reason": "bad_response",
            "task": task,
            "message": "ops_runner 返回了 %s（预期 dict）" % type(result).__name__,
        }
    return result


def _backfill_status_running() -> bool:
    from datetime import datetime

    path = paths.STATE_DIR / "sector_track_backfill_status.json"
    try:
        with open(path, "r", encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(st, dict) or st.get("status") != "running":
        return False
    try:
        ts = datetime.strptime(str(st.get("ts", "")), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return False
    return (datetime.now() - ts).total_seconds() < 1800


def run_action(name: str, ctx: Any = None) -> dict[str, Any]:
    """执行一个固定动作（白名单见 `OPS_ACTIONS`）；未知名字 → ValueError。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("ops 动作名必须是非空字符串")
    key = name.strip()
    if key not in OPS_ACTIONS:
        raise ValueError("未登记的 ops 动作：%s（可选 %s）" % (key, "/".join(sorted(OPS_ACTIONS))))
    active_ctx = _active_ctx(ctx)
    if active_ctx is not None and hasattr(active_ctx, "manifest") and not active_ctx.manifest.ops_run:
        raise PermissionError(f"插件 {active_ctx.id} 未在 manifest.data.ops_run 声明 true")

    lock = _ACTION_LOCKS[key]
    if key == "sector_backfill" and _backfill_status_running():
        return {"ok": True, "status": "busy", "detail": "上一次补齐仍在进行"}
    if not lock.acquire(blocking=False):
        if key == "sector_backfill":
            return {"ok": False, "status": "busy", "detail": "检查进行中，请稍后"}
        return {"ok": False, "status": "busy", "http": 429, "detail": "上一次仍在执行，请稍候"}
    try:
        timeout_s = AMV_REFRESH_TIMEOUT_S if key == "amv_refresh" else 60.0
        try:
            env = _invoke_runner(["action", key], timeout_s=timeout_s, ctx=active_ctx)
        except OpsRunError as exc:
            return {"ok": False, "status": "error" if key == "sector_backfill" else "unavailable", "http": 503, "detail": str(exc)}
        if env.get("timed_out"):
            return {"ok": False, "status": "timeout", "http": 504, "detail": "动作执行超时（>%.0fs），后台仍在跑" % timeout_s}
        result = env.get("result")
        return result if isinstance(result, dict) else {"ok": False, "status": "error", "http": 500, "detail": "动作返回格式错误"}
    finally:
        lock.release()


def run_script(name: str, ctx: Any = None) -> dict[str, Any]:
    """后台跑一个按需脚本（白名单校验由 `ops_runner` 执行）。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("脚本名必须是非空字符串")
    key = name.strip()
    active_ctx = _active_ctx(ctx)
    _invoke_runner(["script-check", key], timeout_s=15.0, ctx=active_ctx)

    with _SCRIPT_GUARD:
        lock = _SCRIPT_LOCKS.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        return {"ok": False, "name": key, "reason": "busy", "detail": "上一次还没跑完"}

    def _worker() -> None:
        try:
            _invoke_runner(["script", key], timeout_s=305.0, ctx=active_ctx)
        except Exception:  # noqa: BLE001
            pass
        finally:
            lock.release()

    threading.Thread(target=_worker, daemon=True).start()
    return {"ok": True, "name": key, "started": True}
