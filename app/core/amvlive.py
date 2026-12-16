# -*- coding: utf-8 -*-
"""实时活跃市值逐股快照 L0 门面（常驻回放硬闸门，实盘委派 `amv_live.provider` 钩子）。"""
from __future__ import annotations

from typing import Any, Optional

from app.core.quotes_protocol import NULL_AMV_LIVE_PROVIDER, resolve_provider

TTL_IN_SESSION, TTL_OFF_SESSION, JOIN_TIMEOUT_S = 60.0, 300.0, 6.0


def _provider() -> Any:
    return resolve_provider("amv_live.provider", NULL_AMV_LIVE_PROVIDER)


def _valid_snapshot(doc: Any) -> bool:
    return (
        isinstance(doc, dict)
        and isinstance(doc.get("date"), str) and bool(doc.get("date"))
        and isinstance(doc.get("stocks"), dict)
        and isinstance(doc.get("all_amv"), (int, float)) and not isinstance(doc.get("all_amv"), bool)
    )


def in_session() -> bool:
    from app.core import sim_clock as _sc  # noqa: PLC0415
    if _sc.is_replay():
        from app.core import trade_clock as _tc  # noqa: PLC0415
        return _tc.in_continuous_session(_sc.effective_now())
    return bool(_provider().in_session())


def snapshot() -> Optional[dict]:
    from app.core import sim_clock as _sc  # noqa: PLC0415
    if _sc.is_replay():
        from app.core.contract import get_hook  # noqa: PLC0415
        if callable(hook := get_hook("sim.amv_live")) and isinstance(doc := hook(_sc.get_sim_context()), dict) and _valid_snapshot(doc):
            return doc
        return None
    return _provider().snapshot()


def last_error() -> Optional[str]:
    from app.core import sim_clock as _sc  # noqa: PLC0415
    return None if _sc.is_replay() else _provider().last_error()


def cached_at() -> float:
    return float(_provider().cached_at())


def reset_cache() -> None:
    _provider().reset_cache()
