# -*- coding: utf-8 -*-
"""交易日时钟门面：交易日判定 / 期望数据日 / 盘后窗口（源：engine/common/trading_calendar.py）。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import re
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from app.core import paths

POSTCLOSE_HHMM = (16, 40)
MMDD_CUTOFF_HOUR = 9
_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")

_CAL_LOCK = threading.Lock()
_CAL: dict[str, Any] = {"tried": False, "mod": None, "error": None}
_DEGRADED: dict[str, Any] = {"active": False, "reason": None}


@contextlib.contextmanager
def _engine_on_path():
    engine = str(Path(paths.WS) / "engine")
    with _CAL_LOCK:
        inserted = engine not in sys.path
        if inserted:
            sys.path.append(engine)
        try:
            yield
        finally:
            if inserted:
                with contextlib.suppress(ValueError):
                    sys.path.remove(engine)


def _calendar_module():
    if _CAL["tried"]:
        return _CAL["mod"]
    with _CAL_LOCK:
        if _CAL["tried"]:
            return _CAL["mod"]
        _CAL["tried"] = True
        try:
            engine = str(Path(paths.WS) / "engine")
            inserted = engine not in sys.path
            if inserted:
                sys.path.append(engine)
            try:
                import common.trading_calendar as tc  # noqa: PLC0415
                _CAL["mod"] = tc
            finally:
                if inserted:
                    with contextlib.suppress(ValueError):
                        sys.path.remove(engine)
        except Exception as exc:  # noqa: BLE001
            _CAL["error"] = "%s: %s" % (type(exc).__name__, exc)
    return _CAL["mod"]


def _mark_degraded(reason: str) -> None:
    _DEGRADED["active"], _DEGRADED["reason"] = True, reason


def degraded() -> dict[str, Any]:
    return dict(_DEGRADED)


def _effective_now() -> _dt.datetime:
    from app.core import sim_clock as _sc  # noqa: PLC0415
    return _sc.effective_now()


def _to_date(d: Any) -> _dt.date:
    if d is None:
        return _effective_now().date()
    if isinstance(d, _dt.datetime):
        return d.date()
    if isinstance(d, _dt.date):
        return d
    s = str(d).strip()
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        with contextlib.suppress(ValueError):
            return _dt.datetime.strptime(s, fmt).date()
    raise ValueError("无法解析日期: %r" % (d,))


def is_trading_day(d: Any = None) -> bool:
    day = _to_date(d)
    if day.weekday() >= 5:
        return False
    tc = _calendar_module()
    if tc is None:
        _mark_degraded("trading_calendar 不可用，按工作日兜底：%s" % (_CAL["error"],))
        return True
    try:
        return bool(tc.is_trading_day(day))
    except Exception as exc:  # noqa: BLE001
        _mark_degraded("is_trading_day(%s) 抛错，按工作日兜底：%s: %s" % (day, type(exc).__name__, exc))
        return True


def _weekday_before(day: _dt.date) -> _dt.date:
    x = day - _dt.timedelta(days=1)
    while x.weekday() >= 5:
        x -= _dt.timedelta(days=1)
    return x


def prev_trading_date(day: Any = None) -> _dt.date:
    d, tc = _to_date(day), _calendar_module()
    if tc is not None:
        try:
            ds = tc.get_trading_dates((d - _dt.timedelta(days=45)).isoformat(), (d - _dt.timedelta(days=1)).isoformat())
            if ds:
                return _dt.datetime.strptime(ds[-1], "%Y-%m-%d").date()
        except Exception as exc:  # noqa: BLE001
            _mark_degraded("get_trading_dates 失败，按工作日兜底：%s: %s" % (type(exc).__name__, exc))
    return _weekday_before(d)


def latest_trading_date(day: Any = None) -> _dt.date:
    d = _to_date(day)
    return d if is_trading_day(d) else prev_trading_date(d)


def expected_data_date8(now: Optional[_dt.datetime] = None) -> str:
    cur = now or _effective_now()
    d = cur.date()
    if is_trading_day(d):
        return (d if (cur.hour, cur.minute) >= (15, 0) else prev_trading_date(d)).strftime("%Y%m%d")
    return latest_trading_date(d).strftime("%Y%m%d")


def selection_date8(now: Optional[_dt.datetime] = None) -> str:
    cur = now or _effective_now()
    d = cur.date()
    if is_trading_day(d):
        return (d if cur.hour >= MMDD_CUTOFF_HOUR else prev_trading_date(d)).strftime("%Y%m%d")
    return latest_trading_date(d).strftime("%Y%m%d")


def selection_mmdd(now: Optional[_dt.datetime] = None) -> str:
    return selection_date8(now)[4:8]


def postclose(now: Optional[_dt.datetime] = None) -> bool:
    cur = now or _effective_now()
    return (not is_trading_day(cur.date())) or (cur.hour, cur.minute) >= POSTCLOSE_HHMM


def normalize_date8(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    m = _DATE8_RE.match(str(value).strip())
    if not m:
        return None
    d8 = "".join(m.groups())
    try:
        _dt.datetime.strptime(d8, "%Y%m%d")
        return d8
    except ValueError:
        return None


def market_phase(now: Optional[_dt.datetime] = None) -> str:
    cur = now or _effective_now()
    if not is_trading_day(cur.date()):
        return "non_trading"
    hm = (cur.hour, cur.minute)
    return "pre_open" if hm < (9, 25) else ("intraday" if hm < (15, 0) else "post_close")


def in_continuous_session(now: Optional[_dt.datetime] = None) -> bool:
    cur = now or _effective_now()
    if not is_trading_day(cur.date()):
        return False
    hm = (cur.hour, cur.minute)
    return ((9, 25) <= hm <= (11, 32)) or ((12, 58) <= hm <= (15, 2))


def should_overlay_live(solidified_date: Any, now: Optional[_dt.datetime] = None) -> tuple[bool, str]:
    cur = now or _effective_now()
    phase = market_phase(cur)
    if phase in ("non_trading", "pre_open"):
        return False, phase
    sol8 = normalize_date8(solidified_date)
    if sol8 is not None and sol8 >= cur.strftime("%Y%m%d"):
        return False, "post_close_solidified"
    return True, ("intraday" if phase == "intraday" else "post_close_transition")


def session_elapsed_seconds(now: Optional[_dt.datetime] = None) -> float:
    cur = now or _effective_now()
    sec = cur.hour * 3600.0 + cur.minute * 60.0 + cur.second + cur.microsecond / 1_000_000.0
    if sec <= 34200.0:
        return 0.0
    if sec <= 41400.0:
        return sec - 34200.0
    if sec <= 46800.0:
        return 7200.0
    return (7200.0 + (sec - 46800.0)) if sec < 54000.0 else 14400.0


def status(now: Optional[_dt.datetime] = None) -> dict[str, Any]:
    cur = now or _effective_now()
    return {
        "now": cur.strftime("%Y-%m-%d %H:%M:%S"), "today": cur.strftime("%Y%m%d"),
        "is_trading_day": is_trading_day(cur.date()), "market_phase": market_phase(cur),
        "expected_data_date": expected_data_date8(cur), "postclose": postclose(cur),
        "postclose_hhmm": "%02d:%02d" % POSTCLOSE_HHMM, "degraded": degraded(),
    }
