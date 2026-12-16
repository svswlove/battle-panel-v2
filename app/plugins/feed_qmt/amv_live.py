# -*- coding: utf-8 -*-
"""实时活跃市值逐股快照驱动（feed_qmt）：盘中 60s / 盘外 300s 缓存。"""
from __future__ import annotations

from contextlib import suppress
import threading
import time
from typing import Any, Callable, Optional

TTL_IN_SESSION, TTL_OFF_SESSION = 60.0, 300.0
JOIN_TIMEOUT_S, INFLIGHT_MAX_S = 6.0, 60.0
SESSION_PROBE_TIMEOUT_S, SESSION_TTL_S = 2.0, 20.0
_CTX: Any = None
_LOCK = threading.Lock()
_STATE: dict[str, Any] = {"ts": 0.0, "doc": None, "err": None, "inflight": False, "inflight_at": 0.0, "gen": 0}
_SESSION: dict[str, Any] = {"ts": 0.0, "value": False}

def set_context(ctx: Any) -> None:
    global _CTX
    _CTX = ctx

def _import_target() -> Any:
    return _CTX.import_provider_sdk("engine.executor.amv_live") if _CTX is not None else __import__("engine.executor.amv_live", fromlist=["amv_live"])

def _run_daemon(target: Callable[[], None], name: str, timeout: float) -> bool:
    th = threading.Thread(target=target, name=name, daemon=True)
    th.start()
    th.join(timeout)
    return th.is_alive()

def _fallback_in_session() -> bool:
    now = time.localtime()
    return now.tm_wday < 5 and "09:30" <= time.strftime("%H:%M", now) < "15:00"

def _probe_in_session() -> bool:
    box: dict[str, Any] = {}
    def _job() -> None:
        with suppress(Exception):
            box["v"] = bool(_CTX.trade_clock.in_continuous_session()) if _CTX is not None else _fallback_in_session()
    alive = _run_daemon(_job, "panel-v2-amv-live-session", SESSION_PROBE_TIMEOUT_S)
    return _fallback_in_session() if (alive or "v" not in box) else bool(box["v"])

def in_session() -> bool:
    now = time.time()
    if (now - float(_SESSION["ts"])) < SESSION_TTL_S:
        return bool(_SESSION["value"])
    val = _fallback_in_session()
    with suppress(Exception):
        val = _probe_in_session()
    _SESSION.update({"ts": now, "value": val})
    return val

def snapshot() -> Optional[dict]:
    now, ttl = time.time(), (TTL_IN_SESSION if in_session() else TTL_OFF_SESSION)
    with _LOCK:
        if (now - float(_STATE["ts"])) < ttl or (_STATE["inflight"] and (now - float(_STATE["inflight_at"])) < INFLIGHT_MAX_S):
            return _STATE["doc"]
        _STATE["inflight"], _STATE["inflight_at"], gen = True, now, int(_STATE["gen"])

    def _job() -> None:
        doc, err = None, None
        try:
            doc = _import_target().stocks_snapshot()
        except Exception as exc:  # noqa: BLE001
            err = f"{type(exc).__name__}: {exc}"
        valid = isinstance(doc, dict) and isinstance(doc.get("date"), str) and bool(doc["date"]) and isinstance(doc.get("stocks"), dict) and isinstance(doc.get("all_amv"), (int, float)) and not isinstance(doc["all_amv"], bool)
        if not valid:
            doc, err = None, (err or ("bad_snapshot" if doc is not None else "empty"))
        with _LOCK:
            if _STATE["gen"] == gen:
                _STATE.update({"doc": doc, "err": err, "ts": time.time(), "inflight": False})

    if _run_daemon(_job, "panel-v2-amv-live", JOIN_TIMEOUT_S):
        with _LOCK:
            if _STATE["gen"] == gen and _STATE["inflight"]:
                _STATE["err"] = "timeout"
    return _STATE["doc"]

def reset_cache() -> None:
    with _LOCK:
        _STATE.update({"ts": 0.0, "doc": None, "err": None, "inflight": False, "inflight_at": 0.0, "gen": int(_STATE["gen"]) + 1})
    _SESSION.update({"ts": 0.0, "value": False})

last_error = lambda: str(err) if (err := _STATE.get("err")) else None  # noqa: E731
cached_at = lambda: float(_STATE["ts"])  # noqa: E731

class AmvLiveDriver:
    def __getattr__(self, name: str) -> Any:
        if name in ("snapshot", "last_error", "in_session", "cached_at", "reset_cache"):
            return globals()[name]
        raise AttributeError(name)

_DRIVER = AmvLiveDriver()
get_amv_live_provider = lambda: _DRIVER  # noqa: E731
