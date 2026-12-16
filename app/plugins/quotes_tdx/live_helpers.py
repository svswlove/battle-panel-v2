# -*- coding: utf-8 -*-
"""统一实时行情中枢纯辅助函数与常量（quotes_tdx）。"""
from __future__ import annotations

import datetime as _dt
import json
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
from app.shared.values import is_finite as _is_finite

CORE_INDICES: tuple[str, ...] = (
    "sh000001", "sz399001", "sz399006", "sh000688", "sh000016",
    "sh000300", "sh000905", "sh000852", "sz399106", "sz399303",
    "sh880008", "sh880005", "sh880006", "sh880009",
)
CORE_INDICES_TS: frozenset[str] = frozenset(ts for g in CORE_INDICES if (ts := _cli.to_ts_code(g)))
BREADTH_PSEUDO_CODES: frozenset[str] = frozenset({"880005.SH", "880006.SH", "880009.SH"})

ASHARES_INTERVAL_S = ETFS_INTERVAL_S = RING_SAVE_INTERVAL_S = OFFSESSION_TICK_S = 60.0
INDICES_INTERVAL_S = ADHOC_TTL_S = ETF_STAGGER_S = 15.0
FAIL_BACKOFF_S = DISK_SAVE_INTERVAL_S = 30.0
CACHE_KEEP_DAYS, SNAP_BATCH_SIZE, CATEGORY_PAGE_SIZE, CATEGORY_MAX_PAGES = 7, 80, 80, 200
RING_MAX_FRAMES_STOCK, RING_MAX_FRAMES_INDEX, RING_DISK_FRAMES = 16, 40, 8
RING_TARGET_S, RING_WIN_MIN_S, RING_WIN_MAX_S = 300.0, 210.0, 390.0
CLOSE_FREEZE_HMS, LUNCH_START_HM, LUNCH_END_HM, MORNING_CLOSE_HM = (15, 0, 30), (11, 33), (12, 57), (11, 30)
MAX_WAIT_S, LOOP_TICK_S, DISK_SCHEMA_VERSION = 2.0, 5.0, 1

_PACK_KEYS = (
    "price", "pre_close", "pct", "change_pct", "pct_5m", "pct_5m_source",
    "open", "high", "low", "volume", "amount", "quote_time", "asof", "source",
)


def _cache_dir() -> Path:
    return paths.OUT_DIR / "_cache" / "quotes_tdx"


def _legacy_cache_dir() -> Path:
    return paths.OUT_DIR / "_cache" / "live_quotes"


def _to_float(val: Any) -> float | None:
    return float(val) if _is_finite(val) else None


def _is_etf_ts(ts_code: str) -> bool:
    body, _, sfx = str(ts_code or "").partition(".")
    if len(body) != 6 or not body.isdigit():
        return False
    return body.startswith(("50", "51", "52", "53", "56", "58")) if sfx.upper() == "SH" else (body.startswith(("15", "16", "18")) if sfx.upper() == "SZ" else False)


def _extract_records(res: Any) -> list[Any]:
    if isinstance(res, (list, tuple)):
        return list(res)
    for attr in ("records", "snapshots"):
        if (val := getattr(res, attr, None)) is not None:
            return list(val)
    return []


def _valid_hms(hh: int, mm: int, ss: int) -> bool:
    return 0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60


def _extract_quote_time(rec: Any, asof_str: str, phase: str) -> str:
    if isinstance(raw_qt := getattr(rec, "quote_time", None), str):
        s = raw_qt.strip()
        s = s[11:19] if len(s) >= 19 and s[10] in (" ", "T") else s
        if len(s) == 8 and s[2] == ":" and s[5] == ":":
            try:
                if _valid_hms(int(s[0:2]), int(s[3:5]), int(s[6:8])):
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
            hh, mm, ss = iv // 10000, iv // 100 % 100, iv % 100
            if _valid_hms(hh, mm, ss):
                return f"{hh:02d}:{mm:02d}:{ss:02d}"
    return "15:00:00" if (phase == "post_close" or len(asof_str) < 19) else asof_str[11:19]


def _r(val: float | None, nd: int) -> float | None:
    return round(val, nd) if val is not None else None


def _parse_eltdx_record(rec: Any, *, asof_str: str, phase: str, source: str) -> tuple[str, dict[str, Any], float | None] | None:
    raw_code = getattr(rec, "full_code", None)
    if not raw_code:
        exch, code = getattr(rec, "exchange", None), getattr(rec, "code", None)
        raw_code = f"{exch}{code}" if (exch and code) else code
    if not (ts_code := _cli.to_ts_code(str(raw_code or ""))):
        return None
    last = _to_float(getattr(rec, "last_price", None))
    pre = _to_float(getattr(rec, "pre_close_price", None))
    pre = _to_float(getattr(rec, "last_close_price", None)) if pre is None else pre
    if ts_code in BREADTH_PSEUDO_CODES:
        if last is None or last < 0:
            return None
    elif last is None or last <= 0 or pre is None or pre <= 0:
        return None
    vol = _to_float(getattr(rec, "total_hand", None))
    vol = _to_float(getattr(rec, "volume", None)) if vol is None else vol
    raw_pct = (last - pre) / pre * 100.0 if (pre and last is not None) else None
    rise_speed = _to_float(getattr(rec, "rise_speed", None))
    if rise_speed is not None and abs(rise_speed) >= 35.0:
        rise_speed = None
    return ts_code, {
        "code": ts_code, "price": _r(last, 4), "pre_close": _r(pre, 4),
        "pct": _r(raw_pct, 2), "change_pct": _r(raw_pct, 4), "pct_5m": None, "pct_5m_source": None,
        "open": _r(_to_float(getattr(rec, "open_price", None)), 4),
        "high": _r(_to_float(getattr(rec, "high_price", None)), 4),
        "low": _r(_to_float(getattr(rec, "low_price", None)), 4),
        "volume": _r(vol, 2), "amount": _r(_to_float(getattr(rec, "amount", None)), 2),
        "quote_time": _extract_quote_time(rec, asof_str, phase), "asof": asof_str, "source": source,
    }, rise_speed


def _compute_pct_5m_from_ring(
    frames: Sequence[tuple[float, dict[str, float]]], t_now: float,
    code: str, price: float | None, tdx_rise_speed: float | None,
) -> tuple[float | None, str | None]:
    if price and price > 0 and frames:
        t_target, t_min, t_max = t_now - RING_TARGET_S, t_now - RING_WIN_MAX_S, t_now - RING_WIN_MIN_S
        lo_t = lo_p = hi_t = hi_p = None
        for ft, fmap in frames:
            if not (t_min <= ft <= t_max) or not (fp := fmap.get(code)) or fp <= 0:
                continue
            if ft <= t_target and (lo_t is None or ft > lo_t):
                lo_t, lo_p = ft, fp
            if ft >= t_target and (hi_t is None or ft < hi_t):
                hi_t, hi_p = ft, fp
        if lo_t is not None and hi_t is not None and lo_p is not None and hi_p is not None:
            ref: float | None = lo_p if hi_t == lo_t else lo_p + ((t_target - lo_t) / (hi_t - lo_t)) * (hi_p - lo_p)
        else:
            ref = lo_p if lo_p is not None else hi_p
        if ref and ref > 0:
            return round((price - ref) / ref * 100.0, 2), "ring_5m"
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
    return [*(rec.get(k) for k in _PACK_KEYS), group]


def _unpack_quote_row(ts_code: str, row: Any) -> tuple[dict[str, Any], str] | None:
    default_grp = "indices" if ts_code in CORE_INDICES_TS else ("etfs" if _is_etf_ts(ts_code) else "ashares")
    if isinstance(row, dict):
        rec = {"code": ts_code, **row}
        return rec, str(rec.pop("_group", "") or default_grp)
    if not isinstance(row, (list, tuple)) or len(row) < 14:
        return None
    rec = {"code": ts_code, **{k: row[i] for i, k in enumerate(_PACK_KEYS)}}
    rec["source"] = rec["source"] or "live_quotes:disk"
    return rec, (str(row[14]) if len(row) > 14 and row[14] else default_grp)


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
    @staticmethod
    def normalize_date8(val: Any) -> str | None:
        d = "".join(ch for ch in str(val or "") if ch.isdigit())
        return d[:8] if len(d) >= 8 else None

    @staticmethod
    def market_phase(now: _dt.datetime | None = None) -> str:
        cur = now or _dt.datetime.now()
        if cur.weekday() >= 5:
            return "non_trading"
        hm = (cur.hour, cur.minute)
        return "pre_open" if hm < (9, 25) else ("post_close" if hm >= (15, 0) else "intraday")

    @staticmethod
    def in_continuous_session(now: _dt.datetime | None = None) -> bool:
        cur = now or _dt.datetime.now()
        t = cur.time()
        return cur.weekday() < 5 and ((_dt.time(9, 30) <= t <= _dt.time(11, 30)) or (_dt.time(13, 0) <= t <= _dt.time(15, 0)))

    @staticmethod
    def session_elapsed_seconds(now: _dt.datetime | None = None) -> float:
        cur = now or _dt.datetime.now()
        sec = cur.hour * 3600 + cur.minute * 60 + cur.second
        if sec <= 34200:
            return 0.0
        return float(sec - 34200) if sec <= 41400 else (7200.0 if sec < 46800 else float(min(14400, 7200 + sec - 46800)))
