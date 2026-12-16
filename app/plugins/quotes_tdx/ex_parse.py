# -*- coding: utf-8 -*-
"""扩展行情 K线/分时/报价纯解析与载荷克隆辅助（quotes_tdx）。"""
from __future__ import annotations

import math
from datetime import date as dt_date
from datetime import datetime as dt_datetime
from datetime import time as dt_time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.plugins.quotes_tdx import client as _cli

_PERIOD_ALIASES: Dict[str, str] = {
    "d": "d", "day": "d", "1d": "d", "daily": "d",
    "w": "w", "week": "w", "1w": "w", "weekly": "w",
    "m60": "m60", "60m": "m60", "60": "m60",
    "m30": "m30", "30m": "m30", "30": "m30",
    "m15": "m15", "15m": "m15", "15": "m15",
    "m5": "m5", "5m": "m5", "5": "m5",
    "m1": "m1", "1m": "m1", "1": "m1",
}

_PERIOD_ENUM_NAMES: Dict[str, Tuple[str, int]] = {
    "d": ("DAILY", 4), "w": ("WEEKLY", 5), "m60": ("MIN_60", 3),
    "m30": ("MIN_30", 2), "m15": ("MIN_15", 1), "m5": ("MIN_5", 0), "m1": ("MIN_1", 7),
}


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _pos_float(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0.0 else None


def _nonneg_float(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return f if math.isfinite(f) and f >= 0.0 else 0.0


def _fmt_hhmm(t: Any) -> str:
    if isinstance(t, (dt_datetime, dt_time)):
        return f"{t.hour:02d}:{t.minute:02d}"
    s = str(t or "").strip()
    return s[:5] if len(s) >= 5 and s[2] == ":" else ""


def _parse_query_date(value: Any) -> Tuple[bool, Optional[dt_date]]:
    if value is None:
        return True, None
    if isinstance(value, dt_datetime):
        return True, value.date()
    if isinstance(value, dt_date):
        return True, value
    s = str(value).strip()
    if not s:
        return True, None
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) < 8:
        return False, None
    try:
        return True, dt_date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return False, None


def _fmt_date8(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dt_datetime, dt_date)):
        return value.strftime("%Y%m%d")
    digits = "".join(ch for ch in str(value).strip() if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def _fmt_bar_time(value: Any, *, intraday: bool) -> str:
    if value is None:
        return ""
    if isinstance(value, dt_datetime):
        return value.strftime("%Y%m%d %H:%M") if intraday else value.strftime("%Y%m%d")
    if isinstance(value, dt_date):
        return f"{value.strftime('%Y%m%d')} 00:00" if intraday else value.strftime("%Y%m%d")
    s = str(value).strip()
    if not s:
        return ""
    if not intraday:
        d8 = _fmt_date8(s)
        return d8 if len(d8) == 8 else ""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y%m%d %H:%M:%S", "%Y%m%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt_datetime.strptime(s[:19], fmt).strftime("%Y%m%d %H:%M")
        except ValueError:
            continue
    return ""


def _normalize_period(period: Any) -> Optional[str]:
    return _PERIOD_ALIASES.get(str(period or "").strip().lower())


def _resolve_ex_period(canonical_period: str) -> Any:
    enum_name, fallback_int = _PERIOD_ENUM_NAMES[canonical_period]
    try:
        _cli.import_eltdx()
        from eltdx.mac.enums import Period  # noqa: PLC0415

        return getattr(Period, enum_name)
    except Exception:  # noqa: BLE001
        return fallback_int


def _is_valid_day_chronology(bars: List[Dict[str, Any]]) -> bool:
    wraps = 0
    for i in range(1, len(bars)):
        prev_hm, curr_hm = bars[i - 1]["t"][9:14], bars[i]["t"][9:14]
        if curr_hm > prev_hm:
            continue
        if prev_hm >= "18:00" and curr_hm < "12:00" and wraps == 0:
            wraps += 1
            continue
        return False
    return True


def _normalize_bars_with_meta(
    raw_bars: Sequence[Any], *, intraday: bool, vol_scale: float = 1.0,
) -> Tuple[List[Dict[str, Any]], Optional[float]]:
    scale = float(vol_scale) if vol_scale > 0.0 else 1.0
    if not intraday:
        by_t: Dict[str, Dict[str, Any]] = {}
        fsh_by_t: Dict[str, Optional[float]] = {}
        for b in raw_bars or ():
            t_raw = _attr(b, "datetime")
            if t_raw is None:
                t_raw = _attr(b, "time")
            t_str = _fmt_bar_time(t_raw, intraday=False)
            if not t_str:
                continue
            o, h = _pos_float(_attr(b, "open", _attr(b, "o"))), _pos_float(_attr(b, "high", _attr(b, "h")))
            lo, c = _pos_float(_attr(b, "low", _attr(b, "l"))), _pos_float(_attr(b, "close", _attr(b, "c")))
            if o is None or h is None or lo is None or c is None:
                continue
            v_raw = _attr(b, "vol")
            if v_raw is None:
                v_raw = _attr(b, "volume")
            if v_raw is None:
                v_raw = _attr(b, "v")
            by_t[t_str] = {
                "t": t_str, "o": o, "h": h, "l": lo, "c": c,
                "v": _nonneg_float(v_raw) * scale, "amount": _nonneg_float(_attr(b, "amount")),
            }
            fsh_by_t[t_str] = _pos_float(_attr(b, "float_shares"))
        ordered_keys = sorted(by_t)
        bars_out = [by_t[k] for k in ordered_keys]
        latest_fsh: Optional[float] = None
        for k in reversed(ordered_keys):
            raw_fsh = fsh_by_t.get(k)
            if raw_fsh is not None and raw_fsh > 0.0:
                latest_fsh = float(raw_fsh * 10000.0)
                break
        return bars_out, latest_fsh

    by_day: Dict[str, List[Dict[str, Any]]] = {}
    day_idx: Dict[str, Dict[str, int]] = {}
    fsh_by_t_min: Dict[str, Optional[float]] = {}
    for b in raw_bars or ():
        t_raw = _attr(b, "datetime")
        if t_raw is None:
            t_raw = _attr(b, "time")
        t_str = _fmt_bar_time(t_raw, intraday=True)
        if not t_str or len(t_str) < 14:
            continue
        o, h = _pos_float(_attr(b, "open", _attr(b, "o"))), _pos_float(_attr(b, "high", _attr(b, "h")))
        lo, c = _pos_float(_attr(b, "low", _attr(b, "l"))), _pos_float(_attr(b, "close", _attr(b, "c")))
        if o is None or h is None or lo is None or c is None:
            continue
        v_raw = _attr(b, "vol")
        if v_raw is None:
            v_raw = _attr(b, "volume")
        if v_raw is None:
            v_raw = _attr(b, "v")
        rec = {
            "t": t_str, "o": o, "h": h, "l": lo, "c": c,
            "v": _nonneg_float(v_raw) * scale, "amount": _nonneg_float(_attr(b, "amount")),
        }
        fsh_by_t_min[t_str] = _pos_float(_attr(b, "float_shares"))
        day8 = t_str[:8]
        grp = by_day.setdefault(day8, [])
        idx_map = day_idx.setdefault(day8, {})
        if t_str in idx_map:
            grp[idx_map[t_str]] = rec
        else:
            idx_map[t_str] = len(grp)
            grp.append(rec)

    out: List[Dict[str, Any]] = []
    for day8 in sorted(by_day):
        grp = by_day[day8]
        if len(grp) > 1 and not _is_valid_day_chronology(grp):
            grp.sort(key=lambda item: item["t"])
        out.extend(grp)
    latest_fsh_min: Optional[float] = None
    for item in reversed(out):
        raw_fsh = fsh_by_t_min.get(item["t"])
        if raw_fsh is not None and raw_fsh > 0.0:
            latest_fsh_min = float(raw_fsh * 10000.0)
            break
    return out, latest_fsh_min


def _normalize_bars(raw_bars: Sequence[Any], *, intraday: bool, vol_scale: float = 1.0) -> List[Dict[str, Any]]:
    bars, _ = _normalize_bars_with_meta(raw_bars, intraday=intraday, vol_scale=vol_scale)
    return bars


def _iso_from_day8(day8: str) -> str:
    return f"{day8[:4]}-{day8[4:6]}-{day8[6:8]}" if len(day8) == 8 and day8.isdigit() else ""


def _clone_kline_payload(cached: Dict[str, Any], spec: Dict[str, Any], period: str) -> Dict[str, Any]:
    fsh = cached.get("float_shares")
    return {
        "ok": bool(cached.get("ok")), "code": spec["code"],
        "ex_code": str(cached.get("ex_code") or spec["ex_code"]), "name": spec["name"],
        "period": period, "bars": [dict(b) for b in (cached.get("bars") or ())],
        "float_shares": float(fsh) if fsh is not None else None,
    }


def _clone_intraday_payload(cached: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": bool(cached.get("ok")), "code": spec["code"],
        "ex_code": str(cached.get("ex_code") or spec["ex_code"]), "name": spec["name"],
        "date": str(cached.get("date") or ""), "prev_close": cached.get("prev_close"),
        "last_price": cached.get("last_price"), "slots": list(cached.get("slots") or ()),
        "points": [dict(pt) for pt in (cached.get("points") or ())],
    }


def _clone_quote_entry(cached: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "code": spec["code"], "ex_code": str(cached["ex_code"]), "name": spec["name"],
        "price": float(cached["price"]), "prev_close": float(cached["prev_close"]),
        "change_pct": float(cached["change_pct"]),
        "open": cached.get("open"), "high": cached.get("high"), "low": cached.get("low"),
        "asof": str(cached["asof"]), "source": "eltdx:ex",
    }


def _extract_quote_from_record(q: Any) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], str]:
    if q is None:
        return None, None, None, None, None, ""
    fields = _attr(q, "fields")
    fields = fields if isinstance(fields, dict) else {}
    return (
        _pos_float(fields.get("close", _attr(q, "close"))),
        _pos_float(fields.get("pre_close", _attr(q, "pre_close"))),
        _pos_float(fields.get("open", _attr(q, "open"))),
        _pos_float(fields.get("high", _attr(q, "high"))),
        _pos_float(fields.get("low", _attr(q, "low"))),
        _fmt_date8(fields.get("date", _attr(q, "date"))),
    )
