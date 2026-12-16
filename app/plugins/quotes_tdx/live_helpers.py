# -*- coding: utf-8 -*-
"""统一实时行情中枢纯辅助函数与常量（quotes_tdx）。"""
from __future__ import annotations

import datetime as _dt
import json
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover
    _orjson = None  # type: ignore[assignment]

from app.core import paths
from app.plugins.quotes_tdx import client as _cli

CORE_INDICES: tuple[str, ...] = (
    "sh000001", "sz399001", "sz399006", "sh000688", "sh000016",
    "sh000300", "sh000905", "sh000852", "sz399106", "sz399303",
    "sh880008", "sh880005", "sh880006", "sh880009",
)

CORE_INDICES_TS: frozenset[str] = frozenset({
    "000001.SH", "399001.SZ", "399006.SZ", "000688.SH", "000016.SH",
    "000300.SH", "000905.SH", "000852.SH", "399106.SZ", "399303.SZ",
    "880008.SH", "880005.SH", "880006.SH", "880009.SH",
})

BREADTH_PSEUDO_CODES: frozenset[str] = frozenset({"880005.SH", "880006.SH", "880009.SH"})

ASHARES_INTERVAL_S = 60.0
ETFS_INTERVAL_S = 60.0
INDICES_INTERVAL_S = 15.0
ADHOC_TTL_S = 15.0
FAIL_BACKOFF_S = 30.0
ETF_STAGGER_S = 15.0

DISK_SAVE_INTERVAL_S = 30.0
RING_SAVE_INTERVAL_S = 60.0
CACHE_KEEP_DAYS = 7

SNAP_BATCH_SIZE = 80
CATEGORY_PAGE_SIZE = 80
CATEGORY_MAX_PAGES = 200

RING_MAX_FRAMES_STOCK = 16
RING_MAX_FRAMES_INDEX = 40
RING_DISK_FRAMES = 8
RING_TARGET_S = 300.0
RING_WIN_MIN_S = 210.0
RING_WIN_MAX_S = 390.0

CLOSE_FREEZE_HMS = (15, 0, 30)
LUNCH_START_HM = (11, 33)
LUNCH_END_HM = (12, 57)
MORNING_CLOSE_HM = (11, 30)

MAX_WAIT_S = 2.0
LOOP_TICK_S = 5.0
OFFSESSION_TICK_S = 60.0
DISK_SCHEMA_VERSION = 1

_ETF_SH_PREFIXES = ("50", "51", "52", "53", "56", "58")
_ETF_SZ_PREFIXES = ("15", "16", "18")


def _cache_dir() -> Path:
    return paths.OUT_DIR / "_cache" / "quotes_tdx"


def _legacy_cache_dir() -> Path:
    return paths.OUT_DIR / "_cache" / "live_quotes"


def _is_finite(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def _to_float(val: Any) -> float | None:
    return float(val) if _is_finite(val) else None


def _is_etf_ts(ts_code: str) -> bool:
    body, _, sfx = str(ts_code or "").partition(".")
    if len(body) != 6 or not body.isdigit():
        return False
    sfx_u = sfx.upper()
    if sfx_u == "SH":
        return body.startswith(_ETF_SH_PREFIXES)
    if sfx_u == "SZ":
        return body.startswith(_ETF_SZ_PREFIXES)
    return False


def _extract_records(res: Any) -> list[Any]:
    if res is None:
        return []
    if isinstance(res, (list, tuple)):
        return list(res)
    for attr in ("records", "snapshots"):
        val = getattr(res, attr, None)
        if val is not None:
            return list(val)
    return []


def _extract_quote_time(rec: Any, asof_str: str, phase: str) -> str:
    raw_qt = getattr(rec, "quote_time", None)
    if isinstance(raw_qt, str):
        s = raw_qt.strip()
        if len(s) >= 19 and s[10] in (" ", "T"):
            s = s[11:19]
        if len(s) == 8 and s[2] == ":" and s[5] == ":":
            try:
                hh, mm, ss = int(s[0:2]), int(s[3:5]), int(s[6:8])
                if 0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60:
                    return s
            except ValueError:
                pass
    for attr in ("update_time_raw", "server_time_raw", "time_raw"):
        raw = getattr(rec, attr, None)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            iv = int(raw)
        except (TypeError, ValueError):
            continue
        if 90000 <= iv <= 155959:
            s6 = f"{iv:06d}"
            hh, mm, ss = int(s6[0:2]), int(s6[2:4]), int(s6[4:6])
            if 0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60:
                return f"{hh:02d}:{mm:02d}:{ss:02d}"
    if phase == "post_close":
        return "15:00:00"
    return asof_str[11:19] if len(asof_str) >= 19 else "15:00:00"


def _parse_eltdx_record(
    rec: Any, *, asof_str: str, phase: str, source: str,
) -> tuple[str, dict[str, Any], float | None] | None:
    raw_code = getattr(rec, "full_code", None)
    if not raw_code:
        exch = getattr(rec, "exchange", None)
        code = getattr(rec, "code", None)
        raw_code = f"{exch}{code}" if (exch and code) else code
    ts_code = _cli.to_ts_code(str(raw_code or ""))
    if not ts_code:
        return None

    last = _to_float(getattr(rec, "last_price", None))
    pre = _to_float(getattr(rec, "pre_close_price", None))
    if pre is None:
        pre = _to_float(getattr(rec, "last_close_price", None))
    open_px = _to_float(getattr(rec, "open_price", None))
    high_px = _to_float(getattr(rec, "high_price", None))
    low_px = _to_float(getattr(rec, "low_price", None))
    vol = _to_float(getattr(rec, "total_hand", None))
    if vol is None:
        vol = _to_float(getattr(rec, "volume", None))
    amt = _to_float(getattr(rec, "amount", None))

    if ts_code in BREADTH_PSEUDO_CODES:
        if last is None or last < 0:
            return None
    else:
        if last is None or last <= 0 or pre is None or pre <= 0:
            return None

    pct: float | None = None
    change_pct: float | None = None
    if pre is not None and pre > 0 and last is not None:
        raw_pct = (last - pre) / pre * 100.0
        pct = round(raw_pct, 2)
        change_pct = round(raw_pct, 4)

    rise_speed = _to_float(getattr(rec, "rise_speed", None))
    if rise_speed is not None and abs(rise_speed) >= 35.0:
        rise_speed = None

    return ts_code, {
        "code": ts_code,
        "price": round(last, 4) if last is not None else None,
        "pre_close": round(pre, 4) if pre is not None else None,
        "pct": pct, "change_pct": change_pct,
        "pct_5m": None, "pct_5m_source": None,
        "open": round(open_px, 4) if open_px is not None else None,
        "high": round(high_px, 4) if high_px is not None else None,
        "low": round(low_px, 4) if low_px is not None else None,
        "volume": round(vol, 2) if vol is not None else None,
        "amount": round(amt, 2) if amt is not None else None,
        "quote_time": _extract_quote_time(rec, asof_str, phase),
        "asof": asof_str, "source": source,
    }, rise_speed


def _compute_pct_5m_from_ring(
    frames: Sequence[tuple[float, dict[str, float]]],
    t_now: float,
    code: str,
    price: float | None,
    tdx_rise_speed: float | None,
) -> tuple[float | None, str | None]:
    if price is not None and price > 0 and frames:
        t_target = t_now - RING_TARGET_S
        t_min, t_max = t_now - RING_WIN_MAX_S, t_now - RING_WIN_MIN_S
        lo_t = lo_p = hi_t = hi_p = None
        for ft, fmap in frames:
            if ft < t_min or ft > t_max:
                continue
            fp = fmap.get(code)
            if fp is None or fp <= 0:
                continue
            if ft <= t_target and (lo_t is None or ft > lo_t):
                lo_t, lo_p = ft, fp
            if ft >= t_target and (hi_t is None or ft < hi_t):
                hi_t, hi_p = ft, fp
        ref_price: float | None = None
        if lo_t is not None and hi_t is not None and lo_p is not None and hi_p is not None:
            ref_price = lo_p if hi_t == lo_t else lo_p + ((t_target - lo_t) / (hi_t - lo_t)) * (hi_p - lo_p)
        elif lo_t is not None and lo_p is not None:
            ref_price = lo_p
        elif hi_t is not None and hi_p is not None:
            ref_price = hi_p
        if ref_price is not None and ref_price > 0:
            return round((price - ref_price) / ref_price * 100.0, 2), "ring_5m"

    if tdx_rise_speed is not None and _is_finite(tdx_rise_speed) and abs(float(tdx_rise_speed)) < 35.0:
        return round(float(tdx_rise_speed), 2), "tdx_rise_speed"
    return None, None


def _read_json_optional(path: Path) -> Any:
    try:
        if not path.is_file():
            return None
        raw = path.read_bytes()
        return _orjson.loads(raw) if _orjson is not None else json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _pack_quote_row(rec: dict[str, Any], group: str) -> list[Any]:
    return [
        rec.get("price"), rec.get("pre_close"), rec.get("pct"), rec.get("change_pct"),
        rec.get("pct_5m"), rec.get("pct_5m_source"), rec.get("open"), rec.get("high"),
        rec.get("low"), rec.get("volume"), rec.get("amount"), rec.get("quote_time"),
        rec.get("asof"), rec.get("source"), group,
    ]


def _unpack_quote_row(ts_code: str, row: Any) -> tuple[dict[str, Any], str] | None:
    default_grp = "indices" if ts_code in CORE_INDICES_TS else ("etfs" if _is_etf_ts(ts_code) else "ashares")
    if isinstance(row, dict):
        rec = dict(row)
        rec.setdefault("code", ts_code)
        grp = str(rec.pop("_group", "") or default_grp)
        return rec, grp
    if not isinstance(row, (list, tuple)) or len(row) < 14:
        return None
    grp = str(row[14]) if len(row) > 14 and row[14] else default_grp
    return {
        "code": ts_code, "price": row[0], "pre_close": row[1], "pct": row[2],
        "change_pct": row[3], "pct_5m": row[4], "pct_5m_source": row[5],
        "open": row[6], "high": row[7], "low": row[8], "volume": row[9],
        "amount": row[10], "quote_time": row[11], "asof": row[12],
        "source": row[13] or "live_quotes:disk",
    }, grp


@dataclass
class _GroupState:
    name: str
    min_interval_s: float
    inflight: bool = False
    inflight_event: threading.Event | None = None
    last_ok_mono: float = 0.0
    last_ok_at: str | None = None
    last_ok_hm: tuple[int, int] | None = None
    last_fail_mono: float = 0.0
    sweep_count: int = 0
    error_count: int = 0
    last_error: str | None = None
    frozen_close: bool = False


class _FallbackTradeClock:
    """无 ctx 时最小交易时段兜底（纯函数，零外部依赖）。"""

    @staticmethod
    def normalize_date8(val: Any) -> str | None:
        digits = "".join(ch for ch in str(val or "") if ch.isdigit())
        return digits[:8] if len(digits) >= 8 else None

    @staticmethod
    def market_phase(now: _dt.datetime | None = None) -> str:
        cur = now or _dt.datetime.now()
        if cur.weekday() >= 5:
            return "non_trading"
        hm = (cur.hour, cur.minute)
        if hm < (9, 25):
            return "pre_open"
        if hm >= (15, 0):
            return "post_close"
        return "intraday"

    @staticmethod
    def in_continuous_session(now: _dt.datetime | None = None) -> bool:
        cur = now or _dt.datetime.now()
        if cur.weekday() >= 5:
            return False
        t = cur.time()
        return (_dt.time(9, 30) <= t <= _dt.time(11, 30)) or (_dt.time(13, 0) <= t <= _dt.time(15, 0))

    @staticmethod
    def session_elapsed_seconds(now: _dt.datetime | None = None) -> float:
        cur = now or _dt.datetime.now()
        sec = cur.hour * 3600 + cur.minute * 60 + cur.second
        if sec <= 9 * 3600 + 30 * 60:
            return 0.0
        if sec <= 11 * 3600 + 30 * 60:
            return float(sec - (9 * 3600 + 30 * 60))
        if sec < 13 * 3600:
            return 7200.0
        return float(min(14400, 7200 + sec - 13 * 3600))
