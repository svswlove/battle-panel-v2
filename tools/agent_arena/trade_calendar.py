# -*- coding: utf-8 -*-
"""tools/agent_arena/trade_calendar.py · A 股交易日历适配（对齐 trade_clock + 未来已知法定休市日表）。

注意：engine/common/trading_calendar.py 对未来日期设计为恒返回 False（不猜未来），
仅在 engine/common/market_holidays.json 登记已公告的未来法定工作日休市日。
因此：
  - is_trading_day(today/历史): 复用 app.core.trade_clock.is_trading_day；
  - next_trading_day(d): 从 d+1 步进跳过周末与 market_holidays.json；
  - week_had_trading_day(d): 判断 d 所在自然周（周一至周五）是否至少有 1 个交易日。
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
from pathlib import Path
from typing import Any, Collection

from app.core import paths as _paths
from tools.agent_arena.storage import TZ_SH, now_sh


def _to_date(d: Any) -> _dt.date:
    if d is None:
        return now_sh().date()
    if isinstance(d, _dt.datetime):
        return d.date()
    if isinstance(d, _dt.date):
        return d
    s = "".join(ch for ch in str(d or "") if ch.isdigit())[:8]
    if len(s) == 8:
        return _dt.datetime.strptime(s, "%Y%m%d").date()
    raise ValueError(f"无法解析日期: {d!r}")


def load_future_holidays(holidays_file: Path | None = None) -> frozenset[str]:
    """读取 engine/common/market_holidays.json（返回 YYYYMMDD 集合；缺失/异常返回空集）。"""
    p = holidays_file or (Path(_paths.WS) / "engine" / "common" / "market_holidays.json")
    if not p.is_file():
        return frozenset()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    items: list[Any] = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        for k in ("holidays", "dates", "market_holidays"):
            if isinstance(raw.get(k), list):
                items.extend(raw[k])
        if not items:
            items = list(raw.keys())
    out: set[str] = set()
    for it in items:
        s = "".join(ch for ch in str(it or "") if ch.isdigit())[:8]
        if len(s) == 8:
            out.add(s)
    return frozenset(out)


def is_trading_day(
    d: Any = None,
    *,
    holidays: Collection[str] | None = None,
    today_override: _dt.date | None = None,
) -> bool:
    """判定某自然日是否为 A 股交易日（周六/周日必 False；未来日按工作日减去已知休市表）。"""
    day = _to_date(d)
    if day.weekday() >= 5:
        return False
    d8 = day.strftime("%Y%m%d")
    if holidays is not None:
        hset = {"".join(ch for ch in str(x) if ch.isdigit())[:8] for x in holidays}
        return d8 not in hset

    cur_today = today_override or now_sh().date()
    if day > cur_today:
        return d8 not in load_future_holidays()

    with contextlib.suppress(Exception):
        from app.core import trade_clock as _tc  # noqa: PLC0415
        return bool(_tc.is_trading_day(day))
    return d8 not in load_future_holidays()


def next_trading_day(
    d: Any = None,
    *,
    holidays: Collection[str] | None = None,
    max_step_days: int = 30,
) -> _dt.date:
    """返回严格晚于 d 的下一个 A 股交易日（兼容周末及元旦/春节/国庆长假）。"""
    base = _to_date(d)
    hset = (
        {"".join(ch for ch in str(x) if ch.isdigit())[:8] for x in holidays}
        if holidays is not None
        else load_future_holidays()
    )
    for offset in range(1, max(7, int(max_step_days)) + 1):
        cand = base + _dt.timedelta(days=offset)
        if cand.weekday() >= 5:
            continue
        if cand.strftime("%Y%m%d") in hset:
            continue
        return cand
    cand = base + _dt.timedelta(days=1)
    while cand.weekday() >= 5:
        cand += _dt.timedelta(days=1)
    return cand


def next_trading_day_iso(d: Any = None, *, holidays: Collection[str] | None = None) -> str:
    return next_trading_day(d, holidays=holidays).strftime("%Y-%m-%d")


def next_trading_day_d8(d: Any = None, *, holidays: Collection[str] | None = None) -> str:
    return next_trading_day(d, holidays=holidays).strftime("%Y%m%d")


def week_had_trading_day(
    d: Any = None,
    *,
    holidays: Collection[str] | None = None,
    today_override: _dt.date | None = None,
) -> bool:
    """判断 d 所在自然周（周一至周五）是否至少包含 1 个 A 股交易日（用于周日周度进化门禁）。"""
    day = _to_date(d)
    monday = day - _dt.timedelta(days=day.weekday())
    for i in range(5):
        if is_trading_day(monday + _dt.timedelta(days=i), holidays=holidays, today_override=today_override):
            return True
    return False


def to_sh_dt(now: _dt.datetime | None = None) -> _dt.datetime:
    if now is None:
        return now_sh()
    return now.astimezone(TZ_SH) if now.tzinfo is not None else now.replace(tzinfo=TZ_SH)
