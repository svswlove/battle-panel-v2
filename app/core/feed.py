# -*- coding: utf-8 -*-
"""整推行情 L0 门面（薄转发至 `feed.provider` 钩子；未启用 provider 时安全降级至 NullFeedProvider）。"""
from __future__ import annotations

from typing import Any

from app.core.quotes_protocol import NULL_FEED_PROVIDER, resolve_provider


def get_feed() -> Any:
    """返回当前活跃的整推行情提供方实例；未注册 provider 时返回 NullFeedProvider。"""
    return resolve_provider("feed.provider", NULL_FEED_PROVIDER)


def reset_feed() -> None:
    """停掉并重置当前提供方（测试隔离用）。"""
    from app.core.contract import get_hook  # noqa: PLC0415

    fn_stop = get_hook("feed.stop")
    if callable(fn_stop):
        try:
            fn_stop()
        except Exception:  # noqa: BLE001
            pass
    prov = get_feed()
    stop_fn = getattr(prov, "stop", None)
    if callable(stop_fn):
        try:
            stop_fn()
        except Exception:  # noqa: BLE001
            pass
