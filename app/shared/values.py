# -*- coding: utf-8 -*-
"""数值校验、格式化、分位数与时间口径共享纯函数。"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Iterable, Optional


def is_finite(value: Any) -> bool:
    """可转 float 且非 NaN/Inf（与旧端 `_finite` 同口径）。"""
    try:
        f = float(value)
        return math.isfinite(f)
    except (TypeError, ValueError):
        return False


def as_float(value: Any) -> Optional[float]:
    """数值化：None/空串/NaN/Inf → None，不作 0 兜底。"""
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def fmt_num(value: Any, digits: int = 2) -> str:
    """数字格式化（None/非法 → '—'）。"""
    if not is_finite(value):
        return "—"
    return f"{float(value):.{digits}f}"


def now_str(fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    return datetime.now().strftime(fmt)


def parse_ts(raw: Any) -> Optional[datetime]:
    """面板 JSON 时间戳（'YYYY-MM-DD HH:MM:SS' / ISO）→ datetime；不可解析 → None。"""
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
    """收盘后（数据固定）时段；门面缺失或异常保守返回 False。"""
    try:
        return bool(ctx.trade_clock.postclose())
    except Exception:  # noqa: BLE001
        return False


def pct_rank_half_tie(
    values: Iterable[Any],
    value: Any,
    *,
    window: Optional[int] = None,
    min_sample: int = 5,
) -> Optional[float]:
    """value 在窗口内的分位（0–1，并列按半分）。样本 < min_sample 或值缺失 → None。"""
    v = as_float(value)
    if v is None:
        return None
    seq = list(values) if window is not None else values
    if window is not None:
        seq = seq[-window:]  # type: ignore[index]
    sample = [x for x in (as_float(y) for y in seq) if x is not None]
    if len(sample) < min_sample:
        return None
    below = sum(1 for x in sample if x < v)
    equal = sum(1 for x in sample if x == v)
    return (below + 0.5 * equal) / len(sample)
