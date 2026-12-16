# -*- coding: utf-8 -*-
"""实时活跃市值逐股快照 L0 门面（常驻回放硬闸门，实盘委派 `amv_live.provider` 钩子）。"""
from __future__ import annotations

from typing import Any, Optional

from app.core.quotes_protocol import NULL_AMV_LIVE_PROVIDER, resolve_provider

TTL_IN_SESSION = 60.0
TTL_OFF_SESSION = 300.0
JOIN_TIMEOUT_S = 6.0


def _provider() -> Any:
    return resolve_provider("amv_live.provider", NULL_AMV_LIVE_PROVIDER)


def _valid_snapshot(doc: Any) -> bool:
    """形状校验：`{date, asof, all_amv, stocks{...}}`，缺项当坏数据。"""
    return (
        isinstance(doc, dict)
        and isinstance(doc.get("date"), str) and bool(doc.get("date"))
        and isinstance(doc.get("stocks"), dict)
        and isinstance(doc.get("all_amv"), (int, float)) and not isinstance(doc.get("all_amv"), bool)
    )


def in_session() -> bool:
    """当前是否交易时段（回放态按虚拟时钟，实盘委派 provider）。"""
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if _sc.is_replay():
        from app.core import trade_clock as _tc  # noqa: PLC0415

        return _tc.in_continuous_session(_sc.effective_now())
    return bool(_provider().in_session())


def snapshot() -> Optional[dict]:
    """实时逐股快照（回放态常驻硬闸门绝不调 provider，改委派 `sim.amv_live`）。"""
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if _sc.is_replay():
        from app.core.contract import get_hook  # noqa: PLC0415

        hook = get_hook("sim.amv_live")
        if callable(hook):
            doc = hook(_sc.get_sim_context())
            if isinstance(doc, dict) and _valid_snapshot(doc):
                return doc
        return None
    return _provider().snapshot()


def last_error() -> Optional[str]:
    """最近一次取快照的失败原因；回放态恒为 None。"""
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if _sc.is_replay():
        return None
    return _provider().last_error()


def cached_at() -> float:
    return float(_provider().cached_at())


def reset_cache() -> None:
    _provider().reset_cache()
