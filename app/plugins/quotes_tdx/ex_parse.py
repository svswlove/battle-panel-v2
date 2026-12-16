# -*- coding: utf-8 -*-
"""扩展行情 K线/分时/报价纯解析与载荷克隆辅助（quotes_tdx）。"""
from __future__ import annotations

import math
from datetime import date as dt_date, datetime as dt_datetime, time as dt_time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.plugins.quotes_tdx import client as _cli

_PERIOD_SPECS = (
    ("d", "DAILY", 4, ("d", "day", "1d", "daily")),
    ("w", "WEEKLY", 5, ("w", "week", "1w", "weekly")),
    ("m60", "MIN_60", 3, ("m60", "60m", "60")),
    ("m30", "MIN_30", 2, ("m30", "30m", "30")),
    ("m15", "MIN_15", 1, ("m15", "15m", "15")),
    ("m5", "MIN_5", 0, ("m5", "5m", "5")),
    ("m1", "MIN_1", 7, ("m1", "1m", "1")),
)
_PERIOD_ALIASES: Dict[str, str] = {a: c for c, _, _, als in _PERIOD_SPECS for a in als}
_PERIOD_ENUM_NAMES: Dict[str, Tuple[str, int]] = {c: (en, fb) for c, en, fb, _ in _PERIOD_SPECS}


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _pos_float(v: Any) -> Optional[float]:
    try:
        f = float(v)
        return f if math.isfinite(f) and f > 0.0 else None
    except (TypeError, ValueError):
        return None


def _nonneg_float(v: Any) -> float:
    try:
        f = float(v)
        return f if math.isfinite(f) and f >= 0.0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _fmt_hhmm(t: Any) -> str:
    if isinstance(t, (dt_datetime, dt_time)):
        return f"{t.hour:02d}:{t.minute:02d}"
    s = str(t or "").strip()
    return s[:5] if len(s) >= 5 and s[2] == ":" else ""


def _parse_query_date(value: Any) -> Tuple[bool, Optional[dt_date]]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return True, None
    if isinstance(value, dt_datetime):
        return True, value.date()
    if isinstance(value, dt_date):
        return True, value
    digits = "".join(ch for ch in str(value).strip() if ch.isdigit())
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
        return value.strftime("%Y%m%d %H:%M" if intraday else "%Y%m%d")
    if isinstance(value, dt_date):
        return f"{value.strftime('%Y%m%d')} 00:00" if intraday else value.strftime("%Y%m%d")
    if not (s := str(value).strip()):
        return ""
    if not intraday:
        return _fmt_date8(s)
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
    parsed: List[Tuple[str, Dict[str, Any], Optional[float]]] = []
    for b in raw_bars or ():
        t_raw = _attr(b, "datetime")
        t_str = _fmt_bar_time(t_raw if t_raw is not None else _attr(b, "time"), intraday=intraday)
        if not t_str or (intraday and len(t_str) < 14):
            continue
        o, h = _pos_float(_attr(b, "open", _attr(b, "o"))), _pos_float(_attr(b, "high", _attr(b, "h")))
        lo, c = _pos_float(_attr(b, "low", _attr(b, "l"))), _pos_float(_attr(b, "close", _attr(b, "c")))
        if None in (o, h, lo, c):
            continue
        v_raw = _attr(b, "vol")
        v_raw = _attr(b, "volume") if v_raw is None else v_raw
        v_raw = _attr(b, "v") if v_raw is None else v_raw
        rec = {"t": t_str, "o": o, "h": h, "l": lo, "c": c, "v": _nonneg_float(v_raw) * scale, "amount": _nonneg_float(_attr(b, "amount"))}
        parsed.append((t_str, rec, _pos_float(_attr(b, "float_shares"))))

    fsh_by_t = {t: fsh for t, _, fsh in parsed}
    if not intraday:
        by_t = {t: rec for t, rec, _ in parsed}
        bars_out = [by_t[k] for k in sorted(by_t)]
    else:
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        day_idx: Dict[str, Dict[str, int]] = {}
        for t_str, rec, _ in parsed:
            grp, idx_map = by_day.setdefault(t_str[:8], []), day_idx.setdefault(t_str[:8], {})
            if t_str in idx_map:
                grp[idx_map[t_str]] = rec
            else:
                idx_map[t_str] = len(grp)
                grp.append(rec)
        bars_out = []
        for day8 in sorted(by_day):
            grp = by_day[day8]
            if len(grp) > 1 and not _is_valid_day_chronology(grp):
                grp.sort(key=lambda item: item["t"])
            bars_out.extend(grp)
    latest_fsh = next((float(f * 10000.0) for item in reversed(bars_out) if (f := fsh_by_t.get(item["t"])) and f > 0.0), None)
    return bars_out, latest_fsh


def _normalize_bars(raw_bars: Sequence[Any], *, intraday: bool, vol_scale: float = 1.0) -> List[Dict[str, Any]]:
    return _normalize_bars_with_meta(raw_bars, intraday=intraday, vol_scale=vol_scale)[0]


def _iso_from_day8(day8: str) -> str:
    return f"{day8[:4]}-{day8[4:6]}-{day8[6:8]}" if len(day8) == 8 and day8.isdigit() else ""


def _clone_kline_payload(cached: Dict[str, Any], spec: Dict[str, Any], period: str) -> Dict[str, Any]:
    fsh = cached.get("float_shares")
    return {
        "ok": bool(cached.get("ok")), "code": spec["code"], "ex_code": str(cached.get("ex_code") or spec["ex_code"]),
        "name": spec["name"], "period": period, "bars": [dict(b) for b in (cached.get("bars") or ())],
        "float_shares": float(fsh) if fsh is not None else None,
    }


def _clone_intraday_payload(cached: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": bool(cached.get("ok")), "code": spec["code"], "ex_code": str(cached.get("ex_code") or spec["ex_code"]),
        "name": spec["name"], "date": str(cached.get("date") or ""), "prev_close": cached.get("prev_close"),
        "last_price": cached.get("last_price"), "slots": list(cached.get("slots") or ()),
        "points": [dict(pt) for pt in (cached.get("points") or ())],
    }


def _clone_quote_entry(cached: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "code": spec["code"], "ex_code": str(cached["ex_code"]), "name": spec["name"],
        "price": float(cached["price"]), "prev_close": float(cached["prev_close"]), "change_pct": float(cached["change_pct"]),
        "open": cached.get("open"), "high": cached.get("high"), "low": cached.get("low"),
        "asof": str(cached["asof"]), "source": "eltdx:ex",
    }


def _extract_quote_from_record(q: Any) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], str]:
    if q is None:
        return None, None, None, None, None, ""
    raw_f = _attr(q, "fields")
    f = raw_f if isinstance(raw_f, dict) else {}
    return (
        _pos_float(f.get("close", _attr(q, "close"))), _pos_float(f.get("pre_close", _attr(q, "pre_close"))),
        _pos_float(f.get("open", _attr(q, "open"))), _pos_float(f.get("high", _attr(q, "high"))),
        _pos_float(f.get("low", _attr(q, "low"))), _fmt_date8(f.get("date", _attr(q, "date"))),
    )
