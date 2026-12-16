# -*- coding: utf-8 -*-
"""实时活跃市值逐股快照驱动（feed_qmt）：盘中 60s / 盘外 300s 缓存。"""
from __future__ import annotations

import threading
import time
from typing import Any, Optional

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
    if _CTX is not None:
        return _CTX.import_provider_sdk("engine.executor.amv_live")
    import engine.executor.amv_live as _mod  # noqa: PLC0415

    return _mod


def _fallback_in_session() -> bool:
    now = time.localtime()
    return now.tm_wday < 5 and "09:30" <= time.strftime("%H:%M", now) < "15:00"


def _probe_in_session() -> bool:
    box: dict[str, Any] = {}

    def _job() -> None:
        try:
            box["value"] = bool(_CTX.trade_clock.in_continuous_session()) if _CTX is not None else _fallback_in_session()
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=_job, name="panel-v2-amv-live-session", daemon=True)
    worker.start()
    worker.join(SESSION_PROBE_TIMEOUT_S)
    return _fallback_in_session() if (worker.is_alive() or "value" not in box) else bool(box["value"])


def in_session() -> bool:
    now = time.time()
    if (now - float(_SESSION["ts"])) < SESSION_TTL_S:
        return bool(_SESSION["value"])
    try:
        value = _probe_in_session()
    except Exception:  # noqa: BLE001
        value = _fallback_in_session()
    _SESSION["ts"], _SESSION["value"] = now, value
    return value


def _valid_snapshot(doc: Any) -> bool:
    return (
        isinstance(doc, dict)
        and isinstance(doc.get("date"), str) and bool(doc["date"])
        and isinstance(doc.get("stocks"), dict)
        and isinstance(doc.get("all_amv"), (int, float)) and not isinstance(doc["all_amv"], bool)
    )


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
        if doc is not None and not _valid_snapshot(doc):
            doc, err = None, (err or "bad_snapshot")
        elif doc is None and err is None:
            err = "empty"
        with _LOCK:
            if _STATE["gen"] == gen:
                _STATE.update({"doc": doc, "err": err, "ts": time.time(), "inflight": False})

    worker = threading.Thread(target=_job, name="panel-v2-amv-live", daemon=True)
    worker.start()
    worker.join(JOIN_TIMEOUT_S)
    if worker.is_alive():
        with _LOCK:
            if _STATE["gen"] == gen and _STATE["inflight"]:
                _STATE["err"] = "timeout"
    return _STATE["doc"]


def last_error() -> Optional[str]:
    return str(err) if (err := _STATE.get("err")) else None


def cached_at() -> float:
    return float(_STATE["ts"])


def reset_cache() -> None:
    with _LOCK:
        _STATE.update({"ts": 0.0, "doc": None, "err": None, "inflight": False, "inflight_at": 0.0, "gen": int(_STATE["gen"]) + 1})
    _SESSION.update({"ts": 0.0, "value": False})


class AmvLiveDriver:
    def __getattr__(self, name: str) -> Any:
        if name in ("snapshot", "last_error", "in_session", "cached_at", "reset_cache"):
            return globals()[name]
        raise AttributeError(name)


_DRIVER = AmvLiveDriver()


def get_amv_live_provider() -> AmvLiveDriver:
    return _DRIVER
