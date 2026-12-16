# -*- coding: utf-8 -*-
"""盘后预热：看板数据就绪后，后台并发预热首屏只读端点缓存。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import httpx

from app.core import paths, trade_clock

PLAN_NAME, STATE_NAME = "prewarm_plan.json", "prewarm_state.json"
INITIAL_DELAY_S, POLL_S, IDLE_POLL_S = 5.0, 60.0, 300.0
MAX_RETRY, RETRY_BACKOFF_S, CONCURRENCY, HTTP_TIMEOUT_S = 3, 300.0, 2, 180.0

_log = logging.getLogger("panel_v2.prewarm")
_STOP = threading.Event()
_THREAD: Optional[threading.Thread] = None
_APP: Any = None
_LOCK = threading.Lock()
_BOOT_PID = os.getpid()


def plan_path() -> Path:
    return paths.PANEL_V2_DIR / PLAN_NAME


def state_path() -> Path:
    return paths.OUT_DIR / STATE_NAME


def _read_json_dict(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def load_plan() -> dict[str, Any]:
    doc = _read_json_dict(plan_path())
    if not doc:
        return {}
    tasks = []
    for t in doc.get("tasks") or ():
        if isinstance(t, dict) and (p := str(t.get("path") or "")).startswith("/api/"):
            task: dict[str, Any] = {"path": p, "timeout": float(t.get("timeout") or HTTP_TIMEOUT_S)}
            if isinstance(spec := t.get("codes_from"), dict):
                task["codes_from"] = spec
            tasks.append(task)
    sources = [str(s) for s in (doc.get("ready_sources") or ()) if str(s)]
    return {"version": doc.get("version"), "ready_sources": sources, "tasks": tasks}


def read_board() -> dict[str, Any]:
    return _read_json_dict(paths.panel_path("ops"))


def readiness(board: dict[str, Any], plan: dict[str, Any], expected8: str) -> tuple[bool, str]:
    td = str((board.get("meta") or {}).get("trade_date") or "").replace("-", "")
    if not td:
        return False, "看板缺 trade_date"
    if td != expected8:
        return False, "看板数据日 %s != 期望 %s" % (td, expected8)
    fresh = {str(r.get("key")): str(r.get("state") or "") for r in (board.get("freshness") or ()) if isinstance(r, dict)}
    if missing := [k for k in (plan.get("ready_sources") or ()) if fresh.get(k) != "新鲜"]:
        return False, "未新鲜：%s" % ",".join(missing)
    return True, ""


def _load_state() -> dict[str, Any]:
    return _read_json_dict(state_path())


def _save_state(state: dict[str, Any]) -> None:
    try:
        sp = state_path()
        sp.parent.mkdir(parents=True, exist_ok=True)
        tmp = sp.with_name(sp.name + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(sp)
    except Exception as exc:  # noqa: BLE001
        _log.warning("prewarm state write failed: %s", exc)


def tasks_to_run(
    state: dict[str, Any], plan: dict[str, Any], expected8: str, now_ts: Optional[float] = None,
) -> list[dict[str, Any]]:
    now_ts = time.time() if now_ts is None else now_ts
    same_day = str(state.get("expected") or "") == expected8 and int(state.get("pid") or 0) == _BOOT_PID
    done = dict(state.get("done") or {}) if same_day else {}
    failed = dict(state.get("failed") or {}) if same_day else {}
    out = []
    for task in plan.get("tasks") or ():
        path = task["path"]
        if path in done:
            continue
        rec = failed.get(path) or {}
        if int(rec.get("count") or 0) >= MAX_RETRY or float(rec.get("next_at") or 0) > now_ts:
            continue
        out.append(task)
    return out


def _expand_codes(task: dict[str, Any]) -> list[str]:
    spec = task.get("codes_from")
    if not isinstance(spec, dict):
        return []
    doc = _read_json_dict(paths.panel_path(str(spec.get("panel") or "")))
    rows = doc.get(str(spec.get("items") or "items"))
    if not isinstance(rows, list):
        return []
    key, where, maxn = str(spec.get("key") or "code"), spec.get("where") or {}, max(1, int(spec.get("max") or 60))
    out: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or any(row.get(k) != v for k, v in where.items()):
            continue
        if code := str(row.get(key) or "").strip():
            out.append(code)
            if len(out) >= maxn:
                break
    return out


def _prepare(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for task in tasks:
        path = task["path"]
        if "{codes}" in path:
            codes = _expand_codes(task)
            if not codes:
                continue
            path = path.replace("{codes}", ",".join(codes))
        out.append({"id": task["path"], "path": path, "timeout": task.get("timeout") or HTTP_TIMEOUT_S})
    return out


async def _run_async(app: Any, tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sem = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://panel.local",
        timeout=httpx.Timeout(HTTP_TIMEOUT_S),
    ) as cli:
        async def one(task: dict[str, Any]) -> dict[str, Any]:
            async with sem:
                t0 = time.time()
                try:
                    r = await cli.get(task["path"], timeout=task.get("timeout") or HTTP_TIMEOUT_S)
                    return {"path": task.get("id") or task["path"], "ok": 200 <= r.status_code < 300, "status": r.status_code, "ms": int((time.time() - t0) * 1000)}
                except Exception as exc:  # noqa: BLE001
                    return {"path": task.get("id") or task["path"], "ok": False, "ms": int((time.time() - t0) * 1000), "error": "%s: %s" % (type(exc).__name__, exc)}
        return await asyncio.gather(*(one(t) for t in tasks))


def run_tasks(app: Any, tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        return asyncio.run(_run_async(app, tasks))
    except Exception as exc:  # noqa: BLE001
        _log.warning("prewarm batch failed: %s: %s", type(exc).__name__, exc)
        return []


def tick(app: Any, now: Optional[datetime] = None) -> dict[str, Any]:
    plan = load_plan()
    if not plan.get("tasks"):
        return {"ran": 0, "ready": False, "why": "无预热清单"}
    board, expected8 = read_board(), trade_clock.expected_data_date8(now)
    ready, why = readiness(board, plan, expected8)
    if not ready:
        return {"ran": 0, "ready": False, "why": why, "expected": expected8}

    state = _load_state()
    if str(state.get("expected") or "") != expected8 or int(state.get("pid") or 0) != _BOOT_PID:
        state = {"expected": expected8, "pid": _BOOT_PID, "done": {}, "failed": {}, "board_updated_at": ""}
    tasks = _prepare(tasks_to_run(state, plan, expected8))
    if not tasks:
        return {"ran": 0, "ready": True, "why": "已全部预热", "expected": expected8}

    board_at, t0 = str((board.get("meta") or {}).get("updated_at") or ""), time.time()
    results = run_tasks(app, tasks)
    elapsed, now_s, now_iso = int((time.time() - t0) * 1000), time.time(), datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    done, failed = dict(state.get("done") or {}), dict(state.get("failed") or {})
    for r in results:
        path = r["path"]
        if r.get("ok"):
            done[path] = now_iso
            failed.pop(path, None)
        else:
            rec = dict(failed.get(path) or {})
            cnt = int(rec.get("count") or 0) + 1
            failed[path] = {"count": cnt, "last": now_iso, "error": r.get("error") or ("HTTP %s" % r.get("status")), "next_at": now_s + RETRY_BACKOFF_S * cnt}

    state.update({"expected": expected8, "pid": _BOOT_PID, "done": done, "failed": failed, "board_updated_at": board_at, "last_run_at": now_iso, "last_elapsed_ms": elapsed})
    _save_state(state)
    ok_cnt = sum(1 for r in results if r.get("ok"))
    _log.info("prewarm: %d/%d ok, %d ms", ok_cnt, len(results), elapsed)
    return {"ran": len(results), "ready": True, "expected": expected8, "ok": ok_cnt, "elapsed_ms": elapsed}


def _loop(app: Any) -> None:
    delay = INITIAL_DELAY_S
    while not _STOP.wait(delay):
        delay = POLL_S
        try:
            res = tick(app)
            if isinstance(res, dict) and res.get("why") == "已全部预热":
                delay = IDLE_POLL_S
        except Exception as exc:  # noqa: BLE001
            _log.warning("prewarm tick failed: %s: %s", type(exc).__name__, exc)


def start(app: Any) -> None:
    global _THREAD, _APP
    if os.environ.get("PANEL_V2_PREWARM", "1") == "0":
        return
    with _LOCK:
        _APP = app
        if _THREAD is not None and _THREAD.is_alive():
            return
        _STOP.clear()
        _THREAD = threading.Thread(target=_loop, args=(app,), name="panel-v2-prewarm", daemon=True)
        _THREAD.start()
        _log.info("prewarm thread started (initial %.0fs, poll %.0fs)", INITIAL_DELAY_S, POLL_S)


def stop() -> None:
    global _THREAD
    with _LOCK:
        _STOP.set()
        t, _THREAD = _THREAD, None
    if t is not None and t.is_alive():
        t.join(2.0)


def status_snapshot() -> dict[str, Any]:
    plan = load_plan()
    return {
        "trade_clock": trade_clock.status(),
        "plan_tasks": len(plan.get("tasks") or ()),
        "ready_sources": plan.get("ready_sources") or [],
        "state": _load_state(),
    }
