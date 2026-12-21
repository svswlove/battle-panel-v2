# -*- coding: utf-8 -*-
"""ops 任务中心持久化账本（data/panel_v2/ops/task_ledger.json）与崩溃安全单飞锁。"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from app.core import paths
from app.shared.plugin_kit import load_sibling_module

_reg = load_sibling_module(__file__, __package__ or "", "ops", "task_registry")
_MEM_LOCK = threading.Lock()


@contextmanager
def _exclusive_lock(target: Path, timeout_s: float = 5.0) -> Iterator[None]:
    """轻量跨线程 + 跨进程互斥锁（避免直接依赖 app.core._file_io）。"""
    lock_path = target.with_name(f"{target.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + float(timeout_s)
    acquired_mem = _MEM_LOCK.acquire(timeout=max(0.1, float(timeout_s)))
    if not acquired_mem:
        raise TimeoutError(f"ledger thread lock timeout: {target}")
    fd: Optional[int] = None
    acquired_file = False
    try:
        while True:
            try:
                fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode("ascii"))
                os.close(fd)
                fd = None
                acquired_file = True
                break
            except FileExistsError:
                try:
                    age = time.time() - lock_path.stat().st_mtime
                    if age > 30.0:
                        lock_path.unlink(missing_ok=True)
                        continue
                except OSError:
                    continue
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"ledger file lock timeout: {lock_path}")
                time.sleep(0.02)
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if acquired_file:
            try:
                lock_path.unlink(missing_ok=True)
            except OSError:
                pass
        _MEM_LOCK.release()


def _atomic_write_json(path: Path, doc: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

LEDGER_SCHEMA = 1
DEFAULT_STALE_S = 3600.0
VALID_STATUSES = ("pending", "waiting_gate", "running", "done", "incomplete", "failed", "skipped_non_trading")


def default_ledger_path() -> Path:
    return paths.OUT_DIR / "ops" / "task_ledger.json"


def _now_iso(now_ts: Optional[float] = None) -> str:
    return datetime.fromtimestamp(time.time() if now_ts is None else now_ts).strftime("%Y-%m-%d %H:%M:%S")


def _today_ymd() -> str:
    return datetime.now().strftime("%Y%m%d")


def _pid_alive(pid: Any) -> bool:
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    if pid_int == os.getpid():
        return True
    if sys.platform == "win32":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_int)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid_int, 0)
        return True
    except OSError:
        return False


def _empty_ledger() -> Dict[str, Any]:
    return {
        "schema": LEDGER_SCHEMA,
        "auto_schedule": False,  # 影子模式默认关闭自动调度，防双写
        "paused_jobs": {},
        "runs": {},  # "<job_id>::<YYYYMMDD>" -> dict
        "updated_at": _now_iso(),
    }


def _read_ledger_unlocked(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return _empty_ledger()
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            return _empty_ledger()
        doc.setdefault("schema", LEDGER_SCHEMA)
        doc.setdefault("auto_schedule", False)
        if not isinstance(doc.get("paused_jobs"), dict):
            doc["paused_jobs"] = {}
        if not isinstance(doc.get("runs"), dict):
            doc["runs"] = {}
        return doc
    except (OSError, ValueError):
        return _empty_ledger()


def _write_ledger_unlocked(path: Path, doc: Dict[str, Any], *, now_ts: Optional[float] = None) -> None:
    doc["updated_at"] = _now_iso(now_ts)
    _atomic_write_json(path, doc)


def _run_key(job_id: str, target_date: str) -> str:
    return f"{job_id}::{target_date}"


def reconcile_stale_unlocked(
    doc: Dict[str, Any],
    *,
    now_ts: Optional[float] = None,
    pid_checker: Callable[[Any], bool] = _pid_alive,
    stale_override_s: Optional[float] = None,
) -> List[str]:
    """将死进程或心跳超时的 running 记录显式收敛为 incomplete（严禁静默留锁或判 done）。"""
    ts = time.time() if now_ts is None else float(now_ts)
    changed: List[str] = []
    runs = doc.get("runs") or {}
    for rkey, rec in list(runs.items()):
        if not isinstance(rec, dict) or rec.get("status") != "running":
            continue
        job_id = str(rec.get("job_id") or rkey.split("::", 1)[0])
        spec = _reg.get_task_spec(job_id)
        max_age = float(stale_override_s if stale_override_s is not None else (spec.timeout_s if spec else DEFAULT_STALE_S))
        lock = rec.get("lock") if isinstance(rec.get("lock"), dict) else {}
        pid = lock.get("pid")
        hb_ts = lock.get("heartbeat_ts") or lock.get("started_ts") or 0.0
        try:
            age_s = ts - float(hb_ts)
        except (TypeError, ValueError):
            age_s = max_age + 1.0
        dead = (pid is not None) and (not pid_checker(pid))
        # 活进程不因未刷新心跳而被 timeout_s 误杀放锁（仅在死进程、无 PID 且超龄、或超过 4 倍/4h 硬上限时释放）
        hard_max = max(max_age * 4.0, 14400.0) if pid is not None else max_age
        stale = age_s > hard_max
        if dead or stale:
            reason = f"lock_dead_pid({pid})" if dead else f"lock_heartbeat_stale({int(age_s)}s>{int(hard_max)}s)"
            rec["status"] = "incomplete"
            rec["finished_at"] = _now_iso(ts)
            rec["error_summary"] = f"进程异常退出或锁超时，已显式释放锁：{reason}"
            rec["lock"] = None
            changed.append(rkey)
    return changed


def acquire_job_lock(
    job_id: str,
    target_date: str,
    *,
    path: Optional[Path] = None,
    pid: Optional[int] = None,
    now_ts: Optional[float] = None,
    pid_checker: Callable[[Any], bool] = _pid_alive,
    stale_override_s: Optional[float] = None,
) -> Tuple[bool, Dict[str, Any]]:
    """原子获取 (job_id, target_date) 单飞锁；失败返回 (False, 现有记录)。"""
    p = path or default_ledger_path()
    ts = time.time() if now_ts is None else float(now_ts)
    owner_pid = os.getpid() if pid is None else int(pid)
    key = _run_key(job_id, target_date)
    with _exclusive_lock(p, timeout_s=5.0):
        doc = _read_ledger_unlocked(p)
        reconcile_stale_unlocked(doc, now_ts=ts, pid_checker=pid_checker, stale_override_s=stale_override_s)
        existing = doc["runs"].get(key)
        if isinstance(existing, dict) and existing.get("status") == "running":
            return False, dict(existing)
        attempt = int((existing or {}).get("attempt") or 0) + 1
        rec: Dict[str, Any] = {
            "job_id": job_id,
            "target_date": target_date,
            "status": "running",
            "attempt": attempt,
            "started_at": _now_iso(ts),
            "finished_at": "",
            "duration_s": None,
            "exit_code": None,
            "error_summary": "",
            "message": "",
            "lock": {
                "pid": owner_pid,
                "started_at": _now_iso(ts),
                "heartbeat_at": _now_iso(ts),
                "started_ts": ts,
                "heartbeat_ts": ts,
            },
        }
        doc["runs"][key] = rec
        _write_ledger_unlocked(p, doc, now_ts=ts)
        return True, dict(rec)


def finish_job_run(
    job_id: str,
    target_date: str,
    *,
    status: str,
    exit_code: Optional[int] = None,
    error_summary: str = "",
    message: str = "",
    path: Optional[Path] = None,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """结束单次运行并释放单飞锁；非法 status 强制降级为 incomplete。"""
    p = path or default_ledger_path()
    ts = time.time() if now_ts is None else float(now_ts)
    norm_status = status if status in VALID_STATUSES and status != "running" else "incomplete"
    key = _run_key(job_id, target_date)
    with _exclusive_lock(p, timeout_s=5.0):
        doc = _read_ledger_unlocked(p)
        rec = doc["runs"].get(key) or {"job_id": job_id, "target_date": target_date, "attempt": 1}
        lock = rec.get("lock") if isinstance(rec.get("lock"), dict) else {}
        started_ts = lock.get("started_ts")
        duration_s: Optional[float] = None
        if isinstance(started_ts, (int, float)):
            duration_s = round(max(0.0, ts - float(started_ts)), 2)
        rec["status"] = norm_status
        rec["finished_at"] = _now_iso(ts)
        rec["duration_s"] = duration_s
        rec["exit_code"] = exit_code
        rec["error_summary"] = str(error_summary or "")[:400]
        rec["message"] = str(message or "")[:400]
        rec["lock"] = None
        doc["runs"][key] = rec
        _write_ledger_unlocked(p, doc, now_ts=ts)
        return dict(rec)


def set_job_paused(
    job_id: str,
    paused: bool,
    *,
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    p = path or default_ledger_path()
    with _exclusive_lock(p, timeout_s=5.0):
        doc = _read_ledger_unlocked(p)
        doc["paused_jobs"][job_id] = bool(paused)
        _write_ledger_unlocked(p, doc)
        return {"job_id": job_id, "paused": bool(paused), "auto_schedule": bool(doc.get("auto_schedule", False))}


def get_tasks_snapshot(
    target_date: Optional[str] = None,
    *,
    path: Optional[Path] = None,
    now_ts: Optional[float] = None,
    pid_checker: Callable[[Any], bool] = _pid_alive,
) -> Dict[str, Any]:
    p = path or default_ledger_path()
    day = str(target_date or "").strip() or _today_ymd()
    with _exclusive_lock(p, timeout_s=5.0):
        doc = _read_ledger_unlocked(p)
        if reconcile_stale_unlocked(doc, now_ts=now_ts, pid_checker=pid_checker):
            _write_ledger_unlocked(p, doc, now_ts=now_ts)
    paused_map = doc.get("paused_jobs") or {}
    runs = doc.get("runs") or {}
    items: List[Dict[str, Any]] = []
    counts = {"done": 0, "running": 0, "failed": 0, "incomplete": 0, "pending": 0, "paused": 0, "external": 0}
    for spec in _reg.list_registry():
        rec = runs.get(_run_key(spec.id, day)) if isinstance(runs, dict) else None
        paused = bool(paused_map.get(spec.id, False))
        status = (rec or {}).get("status") or ("external" if spec.tier == "external" else "pending")
        if spec.tier == "external" and rec is None:
            counts["external"] += 1
        elif status in counts:
            counts[status] += 1
        else:
            counts["pending"] += 1
        if paused:
            counts["paused"] += 1
        items.append({
            **spec.to_dict(),
            "target_date": day,
            "status": status,
            "paused": paused,
            "auto_schedule": False,
            "last_run": (rec or {}).get("finished_at") or (rec or {}).get("started_at") or "",
            "duration_s": (rec or {}).get("duration_s"),
            "attempt": int((rec or {}).get("attempt") or 0),
            "exit_code": (rec or {}).get("exit_code"),
            "error_summary": (rec or {}).get("error_summary") or "",
            "message": (rec or {}).get("message") or "",
            "lock": (rec or {}).get("lock"),
            "can_retry": (not spec.redline) and bool(spec.ops_runner_mode),
        })
    return {
        "ok": True,
        "date": day,
        "shadow_mode": not bool(doc.get("auto_schedule", False)),
        "auto_schedule": bool(doc.get("auto_schedule", False)),
        "summary": counts,
        "tasks": items,
        "updated_at": doc.get("updated_at") or _now_iso(now_ts),
    }
