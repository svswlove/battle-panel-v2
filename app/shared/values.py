# -*- coding: utf-8 -*-
"""数值校验、格式化、分位数与时间口径共享纯函数。"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Iterable, Optional


def is_finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def as_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def fmt_num(value: Any, digits: int = 2) -> str:
    return f"{float(value):.{digits}f}" if is_finite(value) else "—"


def now_str(fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    return datetime.now().strftime(fmt)


def parse_ts(raw: Any) -> Optional[datetime]:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            return datetime.fromisoformat(s)
        except ValueError:
            return None


def is_postclose(ctx: Any) -> bool:
    try:
        return bool(ctx.trade_clock.postclose())
    except Exception:  # noqa: BLE001
        return False


def pct_rank_half_tie(
    values: Iterable[Any], value: Any, *, window: Optional[int] = None, min_sample: int = 5,
) -> Optional[float]:
    v = as_float(value)
    if v is None:
        return None
    seq = list(values)[-window:] if window is not None else values
    sample = [x for x in (as_float(y) for y in seq) if x is not None]
    if len(sample) < min_sample:
        return None
    below = sum(1 for x in sample if x < v)
    equal = sum(1 for x in sample if x == v)
    return (below + 0.5 * equal) / len(sample)
