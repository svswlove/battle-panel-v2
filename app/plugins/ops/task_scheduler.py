# -*- coding: utf-8 -*-
"""ops 任务中心轻量后台调度器（参照 app/core/news_scheduler.py，随生命周期启停）。

本次切流范围：仅启用 dragon_penetration 自动调度（周一~五 >= 22:15 CST，
未完成/失败在 23:30 前按冷却退避重试，单飞锁复用 task_store / app.core.contract）。
"""
from __future__ import annotations

import atexit
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from app.shared.plugin_kit import load_sibling_module

_reg = load_sibling_module(__file__, __package__ or "", "ops", "task_registry")
_store = load_sibling_module(__file__, __package__ or "", "ops", "task_store")
_runner = load_sibling_module(__file__, __package__ or "", "ops", "task_runner")

CST = timezone(timedelta(hours=8))
ENV_SWITCH = "PANEL_V2_TASK_SCHEDULER"
INITIAL_DELAY_S = 8.0
TICK_INTERVAL_S = 60.0
RETRY_COOLDOWN_S = 300.0
SUBPROCESS_TIMEOUT_S = 290.0  # 低于冻结 app/core/context.py ops_runner 上限 310s，防截断留孤儿进程

# 仅对已正式切流的任务启用自动调度；其余保持 False 防与 Windows 双写
SCHEDULED_JOBS: Dict[str, Dict[str, Any]] = {
    "dragon_penetration": {
        "enabled": True,
        "runner_key": "dragon_penetration_update",
        "start_hhmm": (22, 15),
        "retry_until_hhmm": (23, 30),
        "weekdays": (0, 1, 2, 3, 4),
        "cooldown_s": RETRY_COOLDOWN_S,
        "timeout_s": SUBPROCESS_TIMEOUT_S,
        "verify_artifact": "intraday/dragon_penetration_latest.json",
    },
}

_log = logging.getLogger("panel_v2.ops.task_scheduler")
_LOCK = threading.Lock()
_STOP = threading.Event()
_WAKE = threading.Event()
_THREAD: Optional[threading.Thread] = None
_ATEXIT_REGISTERED = False
_STATE: Dict[str, Any] = {
    "last_tick_at": "",
    "last_tick_ts": 0.0,
    "last_result": "",
    "last_job_results": {},
}


def _to_cst(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(CST)
    if now.tzinfo is None:
        return now.replace(tzinfo=CST)
    return now.astimezone(CST)


def _parse_iso_cst(raw: Any) -> Optional[datetime]:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt).replace(tzinfo=CST)
        except ValueError:
            continue
    return None


def _is_enabled_env() -> bool:
    if os.environ.get(ENV_SWITCH, "1") == "0":
        return False
    if "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules:
        return False
    return True


def should_run(
    job_id: str,
    cfg: Dict[str, Any],
    now_cst: datetime,
    ledger_doc: Dict[str, Any],
) -> tuple[bool, str]:
    """判定当前时刻是否应触发指定任务。返回 (eligible, reason)。"""
    if not cfg.get("enabled"):
        return False, "disabled"
    spec = _reg.get_task_spec(job_id)
    if spec is None or not spec.auto_schedule_default or spec.redline:
        return False, "registry_disabled"
    if now_cst.weekday() not in cfg.get("weekdays", (0, 1, 2, 3, 4)):
        return False, "weekend"
    hhmm = (now_cst.hour, now_cst.minute)
    if hhmm < tuple(cfg.get("start_hhmm", (22, 15))):
        return False, "before_window"
    paused_map = ledger_doc.get("paused_jobs") or {}
    if paused_map.get(job_id):
        return False, "paused"

    day = now_cst.strftime("%Y%m%d")
    runs = ledger_doc.get("runs") or {}
    rec = runs.get(f"{job_id}::{day}")
    if not isinstance(rec, dict):
        return True, "due"

    status = str(rec.get("status") or "").strip()
    if status == "done":
        return False, "already_done"
    if status == "running":
        return False, "running"
    if status in ("incomplete", "failed"):
        if hhmm >= tuple(cfg.get("retry_until_hhmm", (23, 30))):
            return False, "past_retry_window"
        last_dt = _parse_iso_cst(rec.get("finished_at")) or _parse_iso_cst(rec.get("started_at"))
        cooldown_s = float(cfg.get("cooldown_s", RETRY_COOLDOWN_S))
        if last_dt is not None and (now_cst - last_dt).total_seconds() < cooldown_s:
            return False, "cooldown"
        return True, "retry"
    return True, "due"


def _default_dispatch(ctx: Any, cfg: Dict[str, Any]) -> Dict[str, Any]:
    runner_key = str(cfg.get("runner_key") or "").strip()
    timeout_s = float(cfg.get("timeout_s") or SUBPROCESS_TIMEOUT_S)
    return _runner._invoke_ops_runner(ctx, ["script", runner_key], timeout_s=timeout_s)


def _artifact_as_of_matches(rel_path: str, day_ymd: str) -> tuple[bool, str]:
    """核验产物 meta.as_of 是否等于目标交易日 YYYY-MM-DD（防 pending_today exit 0 误判 done）。"""
    import json
    from app.core import paths as _paths
    target_iso = f"{day_ymd[:4]}-{day_ymd[4:6]}-{day_ymd[6:8]}" if len(day_ymd) == 8 else day_ymd
    p = _paths.OUT_DIR / rel_path
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        as_of = str(((doc.get("meta") or {}).get("as_of") or "")).strip()[:10]
    except Exception as exc:  # noqa: BLE001
        return False, f"产物不可读：{type(exc).__name__}"
    return (as_of == target_iso), as_of


def tick(
    ctx: Any,
    *,
    now: Optional[datetime] = None,
    ledger_path: Optional[Path] = None,
    dispatch_fn: Optional[Callable[[Any, Dict[str, Any]], Dict[str, Any]]] = None,
    verify_fn: Optional[Callable[[str, str], tuple[bool, str]]] = None,
) -> Dict[str, Any]:
    """执行一次调度扫描。"""
    now_cst = _to_cst(now)
    now_ts = now_cst.timestamp()
    day = now_cst.strftime("%Y%m%d")
    lp = ledger_path or _store.default_ledger_path()
    dispatcher = dispatch_fn or _default_dispatch
    verifier = verify_fn or _artifact_as_of_matches
    results: Dict[str, str] = {}

    for job_id, cfg in SCHEDULED_JOBS.items():
        if not cfg.get("enabled"):
            results[job_id] = "disabled"
            continue
        with _store._exclusive_lock(lp, timeout_s=5.0):
            doc = _store._read_ledger_unlocked(lp)
            if _store.reconcile_stale_unlocked(doc, now_ts=now_ts):
                _store._write_ledger_unlocked(lp, doc, now_ts=now_ts)
            eligible, reason = should_run(job_id, cfg, now_cst, doc)
        if not eligible:
            results[job_id] = reason
            continue
        if _STOP.is_set():
            results[job_id] = "stopping"
            break
        acquired, _existing = _store.acquire_job_lock(job_id, day, path=lp, now_ts=now_ts)
        if not acquired:
            results[job_id] = "busy"
            continue
        _log.info("task_scheduler triggering %s for %s (%s)", job_id, day, reason)
        try:
            env = dispatcher(ctx, cfg)
        except Exception as exc:  # noqa: BLE001
            _store.finish_job_run(
                job_id, day, status="failed", exit_code=1,
                error_summary=f"{type(exc).__name__}: {exc}",
                message=f"自动调度异常：{type(exc).__name__}: {exc}",
                path=lp,
            )
            results[job_id] = "exception"
            continue
        fin_ts = time.time() if now is None else now_cst.timestamp()
        if env.get("timed_out"):
            _store.finish_job_run(
                job_id, day, status="incomplete", exit_code=None,
                error_summary=str(env.get("detail") or "timeout"),
                message="自动调度超时未返回，已标记 incomplete 并释放锁",
                path=lp, now_ts=fin_ts,
            )
            results[job_id] = "timeout"
        elif not env.get("ok"):
            detail = str(env.get("detail") or "ops_runner failed")
            _store.finish_job_run(
                job_id, day, status="failed", exit_code=1,
                error_summary=detail, message=detail,
                path=lp, now_ts=fin_ts,
            )
            results[job_id] = "failed"
        else:
            res = env.get("result")
            ok = bool(isinstance(res, dict) and res.get("ok") is True)
            is_busy = isinstance(res, dict) and (res.get("status") == "busy" or res.get("reason") == "busy")
            status = "done" if ok else ("incomplete" if is_busy else "failed")
            rc = 0 if ok else (None if status == "incomplete" else 1)
            msg = str((res or {}).get("message") or (res or {}).get("detail") or ("自动调度完成" if ok else "自动调度未成功")) if isinstance(res, dict) else "自动调度完成"
            if ok and (art := str(cfg.get("verify_artifact") or "").strip()):
                matched, as_of = verifier(art, day)
                if not matched:
                    status = "incomplete"
                    msg = f"官档尚未放数（产物 as_of={as_of or '空'} ≠ {day}），等待冷却后自动重试"
            _store.finish_job_run(
                job_id, day, status=status, exit_code=rc,
                error_summary="" if status == "done" else msg, message=msg,
                path=lp, now_ts=fin_ts,
            )
            results[job_id] = status

    summary = ",".join(f"{k}={v}" for k, v in results.items()) or "none"
    with _LOCK:
        _STATE["last_tick_at"] = now_cst.strftime("%Y-%m-%d %H:%M:%S")
        _STATE["last_tick_ts"] = now_ts
        _STATE["last_result"] = summary
        _STATE["last_job_results"] = dict(results)
    return {"ok": True, "date": day, "results": results}


def status_snapshot() -> Dict[str, Any]:
    with _LOCK:
        alive = bool(_THREAD is not None and _THREAD.is_alive())
        return {
            "thread_alive": alive,
            "env_enabled": _is_enabled_env(),
            "last_tick_at": str(_STATE.get("last_tick_at") or ""),
            "last_tick_ts": float(_STATE.get("last_tick_ts") or 0.0),
            "last_result": str(_STATE.get("last_result") or ""),
            "tick_interval_s": TICK_INTERVAL_S,
            "initial_delay_s": INITIAL_DELAY_S,
            "active_jobs": [j for j, c in SCHEDULED_JOBS.items() if c.get("enabled")],
        }


def _loop(ctx: Any) -> None:
    if _STOP.wait(INITIAL_DELAY_S):
        return
    while not _STOP.is_set():
        try:
            tick(ctx)
        except Exception as exc:  # noqa: BLE001
            _log.warning("task_scheduler tick failed: %s: %s", type(exc).__name__, exc)
        _WAKE.wait(TICK_INTERVAL_S)
        _WAKE.clear()


def wake() -> None:
    _WAKE.set()


def start(ctx: Any, *, force_enable: bool = False) -> bool:
    """启动后台调度线程；pytest 或 ENV=0 时跳过（除非 force_enable=True）。"""
    global _THREAD, _ATEXIT_REGISTERED
    if not force_enable and not _is_enabled_env():
        return False
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return True
        _STOP.clear()
        _WAKE.clear()
        _THREAD = threading.Thread(target=_loop, args=(ctx,), name="panel-v2-task-scheduler", daemon=True)
        _THREAD.start()
        if not _ATEXIT_REGISTERED:
            atexit.register(stop)
            _ATEXIT_REGISTERED = True
        _log.info("task_scheduler started (initial %.0fs, tick %.0fs)", INITIAL_DELAY_S, TICK_INTERVAL_S)
        return True


def stop(timeout_s: float = 2.0) -> None:
    global _THREAD
    with _LOCK:
        _STOP.set()
        _WAKE.set()
        t, _THREAD = _THREAD, None
    if t is not None and t.is_alive():
        t.join(timeout_s)
