# -*- coding: utf-8 -*-
"""运维计划任务与固定动作桥接层（委托核心白名单 ctx.run_subprocess('ops_runner', ...)）。"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from typing import Any, Sequence

from app.core import paths
from app.shared.plugin_kit import CtxBinder

OPS_ACTIONS: dict[str, str] = {
    "amv_refresh": "按需刷新实时活跃市值",
    "sector_backfill": "板块轨迹缺口补齐",
    "ops_snapshot": "重算后台监控快照 ops_status.json",
}
AMV_REFRESH_TIMEOUT_S = 20.0
SENTINEL = "__OPS_RUNNER_JSON__:"

_BINDER = CtxBinder("ops_run_ctx")
_CTX_VAR = _BINDER._var
_ACTION_LOCKS: dict[str, threading.Lock] = {k: threading.Lock() for k in OPS_ACTIONS}
_SCRIPT_LOCKS: dict[str, threading.Lock] = {}
_SCRIPT_GUARD = threading.Lock()


class OpsRunError(RuntimeError):
    """旧仓聚合器或桥接执行器不可用。"""

def bind_ctx(ctx: Any) -> None: _BINDER.bind(ctx)
def _active_ctx(ctx: Any = None) -> Any: return _BINDER.active(ctx)
def reset_cache() -> None: return None

def _parse_envelope(stdout: str, stderr: str) -> dict[str, Any]:
    for line in reversed((stdout or "").splitlines()):
        if line.startswith(SENTINEL) and isinstance(parsed := json.loads(line[len(SENTINEL):]), dict): return parsed
    raise OpsRunError((stderr or stdout or "ops_runner 无结构化返回")[-400:])

def _invoke_runner(args: Sequence[str], timeout_s: float, ctx: Any = None) -> dict[str, Any]:
    if not callable(runner := getattr(_active_ctx(ctx), "run_subprocess", None)):
        raise OpsRunError("ops 插件上下文未就绪（缺少 run_subprocess 通道）")
    res = runner("ops_runner", list(args), timeout_s=timeout_s)
    if res.get("timed_out"): return {"ok": False, "timed_out": True, "stderr": res.get("stderr") or "timeout"}
    env = _parse_envelope(res.get("stdout") or "", res.get("stderr") or "")
    if not env.get("ok"):
        raise (ValueError if env.get("error_type") == "ValueError" else OpsRunError)(str(env.get("detail") or "ops_runner 执行失败"))
    return {"ok": True, "result": env.get("result")}

def _require_ops_run(active_ctx: Any) -> None:
    if active_ctx is not None and hasattr(active_ctx, "manifest") and not active_ctx.manifest.ops_run:
        raise PermissionError(f"插件 {active_ctx.id} 未在 manifest.data.ops_run 声明 true")

def run(name: str, timeout_s: float = 30.0, ctx: Any = None) -> dict[str, Any]:
    if not isinstance(name, str) or not (task := name.strip()): raise ValueError("ops_run 的任务名必须是非空字符串")
    active_ctx = _active_ctx(ctx)
    _require_ops_run(active_ctx)
    env = _invoke_runner(["manual", task, "--timeout", str(timeout_s)], timeout_s=float(timeout_s) + 2.0, ctx=active_ctx)
    if env.get("timed_out"):
        return {"ok": False, "reason": "timeout", "task": task, "message": "手动触发超过 %gs 未返回（底层调用可能仍在进行，稍后看任务状态）" % float(timeout_s)}
    return r if isinstance(r := env.get("result"), dict) else {"ok": False, "reason": "bad_response", "task": task, "message": "ops_runner 返回了 %s（预期 dict）" % type(r).__name__}

def _backfill_status_running() -> bool:
    try:
        with open(paths.STATE_DIR / "sector_track_backfill_status.json", "r", encoding="utf-8") as f: st = json.load(f)
        return isinstance(st, dict) and st.get("status") == "running" and (datetime.now() - datetime.strptime(str(st.get("ts", "")), "%Y-%m-%d %H:%M:%S")).total_seconds() < 1800
    except (OSError, TypeError, ValueError): return False

def run_action(name: str, ctx: Any = None) -> dict[str, Any]:
    if not isinstance(name, str) or not (key := name.strip()): raise ValueError("ops 动作名必须是非空字符串")
    if key not in OPS_ACTIONS: raise ValueError("未登记的 ops 动作：%s（可选 %s）" % (key, "/".join(sorted(OPS_ACTIONS))))
    active_ctx = _active_ctx(ctx)
    _require_ops_run(active_ctx)
    if key == "sector_backfill" and _backfill_status_running(): return {"ok": True, "status": "busy", "detail": "上一次补齐仍在进行"}
    lock = _ACTION_LOCKS[key]
    if not lock.acquire(blocking=False):
        return {"ok": False, "status": "busy", "detail": "检查进行中，请稍后"} if key == "sector_backfill" else {"ok": False, "status": "busy", "http": 429, "detail": "上一次仍在执行，请稍候"}
    try:
        timeout_s = AMV_REFRESH_TIMEOUT_S if key == "amv_refresh" else 60.0
        try: env = _invoke_runner(["action", key], timeout_s=timeout_s, ctx=active_ctx)
        except OpsRunError as exc: return {"ok": False, "status": "error" if key == "sector_backfill" else "unavailable", "http": 503, "detail": str(exc)}
        if env.get("timed_out"): return {"ok": False, "status": "timeout", "http": 504, "detail": "动作执行超时（>%.0fs），后台仍在跑" % timeout_s}
        return r if isinstance(r := env.get("result"), dict) else {"ok": False, "status": "error", "http": 500, "detail": "动作返回格式错误"}
    finally: lock.release()

def run_script(name: str, ctx: Any = None) -> dict[str, Any]:
    if not isinstance(name, str) or not (key := name.strip()): raise ValueError("脚本名必须是非空字符串")
    active_ctx = _active_ctx(ctx)
    _invoke_runner(["script-check", key], timeout_s=15.0, ctx=active_ctx)
    with _SCRIPT_GUARD: lock = _SCRIPT_LOCKS.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False): return {"ok": False, "name": key, "reason": "busy", "detail": "上一次还没跑完"}
    def _worker() -> None:
        try: _invoke_runner(["script", key], timeout_s=305.0, ctx=active_ctx)
        except Exception: pass
        finally: lock.release()
    threading.Thread(target=_worker, daemon=True).start()
    return {"ok": True, "name": key, "started": True}
