# -*- coding: utf-8 -*-
"""整推行情 L0 门面（薄转发至 `feed.provider` 钩子；未启用 provider 时安全降级至 NullFeedProvider）。"""
from __future__ import annotations

import contextlib
from typing import Any

from app.core.quotes_protocol import NULL_FEED_PROVIDER, resolve_provider


def get_feed() -> Any:
    return resolve_provider("feed.provider", NULL_FEED_PROVIDER)


def reset_feed() -> None:
    from app.core.contract import get_hook  # noqa: PLC0415
    for fn in (get_hook("feed.stop"), getattr(get_feed(), "stop", None)):
        if callable(fn):
            with contextlib.suppress(Exception):
                fn()
