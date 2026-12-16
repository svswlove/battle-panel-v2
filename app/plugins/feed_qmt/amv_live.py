# -*- coding: utf-8 -*-
"""实时活跃市值逐股快照驱动（feed_qmt）：零 sys.path 改动、盘中 60s / 盘外 300s 缓存。"""
from __future__ import annotations

import threading
import time
from typing import Any, Optional

TTL_IN_SESSION = 60.0
TTL_OFF_SESSION = 300.0
JOIN_TIMEOUT_S = 6.0
INFLIGHT_MAX_S = 60.0
SESSION_PROBE_TIMEOUT_S = 2.0
SESSION_TTL_S = 20.0
SESSION_FALLBACK_START = "09:30"
SESSION_FALLBACK_END = "15:00"

_CTX: Any = None
_LOCK = threading.Lock()
_STATE: dict[str, Any] = {
    "ts": 0.0,
    "doc": None,
    "err": None,
    "inflight": False,
    "inflight_at": 0.0,
    "gen": 0,
}
_SESSION: dict[str, Any] = {"ts": 0.0, "value": False}


def set_context(ctx: Any) -> None:
    global _CTX
    _CTX = ctx


def _import_target() -> Any:
    """受控懒加载 `engine.executor.amv_live`（通过 ctx.import_provider_sdk，零 sys.path 污染）。"""
    if _CTX is not None:
        return _CTX.import_provider_sdk("engine.executor.amv_live")
    import engine.executor.amv_live as _mod  # noqa: PLC0415

    return _mod


def _fallback_in_session() -> bool:
    now = time.localtime()
    if now.tm_wday >= 5:
        return False
    hhmm = time.strftime("%H:%M", now)
    return SESSION_FALLBACK_START <= hhmm < SESSION_FALLBACK_END


def _probe_in_session() -> bool:
    box: dict[str, Any] = {}

    def _job() -> None:
        try:
            if _CTX is not None:
                box["value"] = bool(_CTX.trade_clock.in_continuous_session())
            else:
                box["value"] = _fallback_in_session()
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=_job, name="panel-v2-amv-live-session", daemon=True)
    worker.start()
    worker.join(SESSION_PROBE_TIMEOUT_S)
    if worker.is_alive() or "value" not in box:
        return _fallback_in_session()
    return bool(box["value"])


def in_session() -> bool:
    now = time.time()
    if (now - float(_SESSION["ts"])) < SESSION_TTL_S:
        return bool(_SESSION["value"])
    try:
        value = _probe_in_session()
    except Exception:  # noqa: BLE001
        value = _fallback_in_session()
    _SESSION["ts"] = now
    _SESSION["value"] = value
    return value


def _valid_snapshot(doc: Any) -> bool:
    return (
        isinstance(doc, dict)
        and isinstance(doc.get("date"), str) and bool(doc.get("date"))
        and isinstance(doc.get("stocks"), dict)
        and isinstance(doc.get("all_amv"), (int, float)) and not isinstance(doc.get("all_amv"), bool)
    )


def snapshot() -> Optional[dict]:
    """实时逐股快照（缓存：盘中 60s / 盘外 300s；单飞防叠乘；超时保留旧帧）。"""
    now = time.time()
    ttl = TTL_IN_SESSION if in_session() else TTL_OFF_SESSION
    with _LOCK:
        if (now - float(_STATE["ts"])) < ttl:
            return _STATE["doc"]
        if _STATE["inflight"] and (now - float(_STATE["inflight_at"])) < INFLIGHT_MAX_S:
            return _STATE["doc"]
        _STATE["inflight"] = True
        _STATE["inflight_at"] = now
        gen = int(_STATE["gen"])

    def _job() -> None:
        doc = None
        err = None
        try:
            module = _import_target()
            doc = module.stocks_snapshot()
        except Exception as exc:  # noqa: BLE001
            err = "%s: %s" % (type(exc).__name__, exc)
        if doc is not None and not _valid_snapshot(doc):
            doc, err = None, (err or "bad_snapshot")
        if doc is None and err is None:
            err = "empty"
        with _LOCK:
            if _STATE["gen"] != gen:
                return
            _STATE["doc"] = doc
            _STATE["err"] = err
            _STATE["ts"] = time.time()
            _STATE["inflight"] = False

    worker = threading.Thread(target=_job, name="panel-v2-amv-live", daemon=True)
    worker.start()
    worker.join(JOIN_TIMEOUT_S)
    if worker.is_alive():
        with _LOCK:
            if _STATE["gen"] == gen and _STATE["inflight"]:
                _STATE["err"] = "timeout"
    return _STATE["doc"]


def last_error() -> Optional[str]:
    err = _STATE.get("err")
    return str(err) if err else None


def cached_at() -> float:
    return float(_STATE["ts"])


def reset_cache() -> None:
    with _LOCK:
        _STATE["ts"] = 0.0
        _STATE["doc"] = None
        _STATE["err"] = None
        _STATE["inflight"] = False
        _STATE["inflight_at"] = 0.0
        _STATE["gen"] = int(_STATE["gen"]) + 1
    _SESSION["ts"] = 0.0
    _SESSION["value"] = False


class AmvLiveDriver:
    """实现 AmvLiveProvider 协议的驱动门面。"""

    def snapshot(self) -> Optional[dict]:
        return snapshot()

    def last_error(self) -> Optional[str]:
        return last_error()

    def in_session(self) -> bool:
        return in_session()

    def cached_at(self) -> float:
        return cached_at()

    def reset_cache(self) -> None:
        reset_cache()


_DRIVER = AmvLiveDriver()


def get_amv_live_provider() -> AmvLiveDriver:
    return _DRIVER
