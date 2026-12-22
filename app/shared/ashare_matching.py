# -*- coding: utf-8 -*-
"""app/shared/ashare_matching.py · A 股撮合与交易规则唯一权威纯 Python 内核（纯 stdlib，零 IO）。"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable

__all__ = [
    "ETF_PREFIXES", "CHINEXT_STAR_PREFIXES", "BJ_PREFIXES",
    "normalize_ts_code", "is_etf", "price_decimals", "tick_size", "round_price",
    "price_limit_ratio", "calc_limit_prices", "calc_fees",
    "TZ_SH", "now_beijing", "parse_hms_seconds", "parse_date8",
    "classify_session", "is_trading_session", "can_cancel_order", "is_bar_in_trading_session",
    "check_price_cage", "normalize_order_book", "is_limit_up_sealed", "is_limit_down_sealed",
    "match_order_book", "bar_volume_shares", "match_historical_bar", "match_open_auction",
]

ETF_PREFIXES: tuple[str, ...] = ("51", "56", "58", "159")
CHINEXT_STAR_PREFIXES: tuple[str, ...] = ("300", "301", "688", "689")
BJ_PREFIXES: tuple[str, ...] = ("8", "4", "920")
TZ_SH = timezone(timedelta(hours=8))
_EPS = 1e-9

_QUANT_TABLE: tuple[Decimal, ...] = (
    Decimal("1"), Decimal("0.1"), Decimal("0.01"), Decimal("0.001"), Decimal("0.0001"),
)
_SCALE_TABLE: tuple[float, ...] = (1.0, 10.0, 100.0, 1000.0, 10000.0)
_LIMIT_MULTS: dict[float, tuple[Decimal, Decimal]] = {
    0.05: (Decimal("1.05"), Decimal("0.95")),
    0.10: (Decimal("1.10"), Decimal("0.90")),
    0.20: (Decimal("1.20"), Decimal("0.80")),
    0.30: (Decimal("1.30"), Decimal("0.70")),
}

_T_0915, _T_0920, _T_0925, _T_0930 = 9 * 3600 + 15 * 60, 9 * 3600 + 20 * 60, 9 * 3600 + 25 * 60, 9 * 3600 + 30 * 60
_T_1130, _T_1300, _T_1457, _T_1500 = 11 * 3600 + 30 * 60, 13 * 3600, 14 * 3600 + 57 * 60, 15 * 3600

_CODE_CACHE: dict[str, tuple[str, str, bool, int, float, float]] = {}
_DATE8_CACHE: dict[str, date | None] = {}
_HMS_CACHE: dict[str, int | None] = {}
_CACHE_MAX = 4096

_ASK_FLAT_KEYS = tuple(
    ((f"ask{i}_p", f"ask{i}", f"a{i}_p"), (f"ask{i}_v", f"ask{i}_vol", f"a{i}_v"), f"ask{i}_shares")
    for i in range(1, 6)
)
_BID_FLAT_KEYS = tuple(
    ((f"bid{i}_p", f"bid{i}", f"b{i}_p"), (f"bid{i}_v", f"bid{i}_vol", f"b{i}_v"), f"bid{i}_shares")
    for i in range(1, 6)
)


def _safe_float(val: Any) -> float | None:
    t = type(val)
    if t is float:
        return val if -1e308 < val < 1e308 else (val if math.isfinite(val) else None)
    if t is int:
        return float(val)
    if val is None or t is bool:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _code_meta(ts_code: str) -> tuple[str, str, bool, int, float, float]:
    key = ts_code if type(ts_code) is str else str(ts_code or "")
    if (cached := _CODE_CACHE.get(key)) is not None:
        return cached
    raw = key.strip().upper()
    if "." in raw:
        body, _, sfx = raw.partition(".")
        body, sfx = body.strip(), sfx.strip()
    elif len(raw) == 8 and raw[:2] in ("SH", "SZ", "BJ") and raw[2:].isdigit():
        body, sfx = raw[2:], raw[:2]
    else:
        body, sfx = raw, ""
    etf = body.startswith(ETF_PREFIXES)
    dec, tick = (3, 0.001) if etf else (2, 0.01)
    ratio = 0.30 if (sfx == "BJ" or body.startswith(BJ_PREFIXES)) else (0.20 if (body.startswith(CHINEXT_STAR_PREFIXES) or body.startswith("588")) else 0.10)
    res = (body, sfx, etf, dec, tick, ratio)
    if len(_CODE_CACHE) >= _CACHE_MAX:
        _CODE_CACHE.clear()
    _CODE_CACHE[key] = res
    return res

def _split_code(ts_code: str) -> tuple[str, str]: return _code_meta(ts_code)[:2]
def is_etf(ts_code: str) -> bool: return _code_meta(ts_code)[2]
def price_decimals(ts_code: str) -> int: return _code_meta(ts_code)[3]
def tick_size(ts_code: str, *, broad_fund: bool = False) -> float:
    m = _code_meta(ts_code)
    return 0.001 if (m[2] or (broad_fund and m[0].startswith(("5", "1")))) else 0.01

def normalize_ts_code(code: str) -> str:
    body, sfx, _, _, _, _ = _code_meta(code)
    if sfx in ("SH", "SZ", "BJ"):
        return f"{body}.{sfx}"
    if len(body) == 6 and body.isdigit():
        if body.startswith(("920", "4", "8")): return f"{body}.BJ"
        if body.startswith(("6", "5", "9")): return f"{body}.SH"
        if body.startswith(("0", "1", "2", "3")): return f"{body}.SZ"
    return f"{body}.{sfx}" if sfx else body


def _round_dec(v: float, dec: int) -> float:
    if 0.0 <= v < 1e7 and 1 <= dec <= 4:
        scale = _SCALE_TABLE[dec]
        sc = v * scale
        d = (sc - int(sc)) - 0.5
        if d > 1e-7 or d < -1e-7:
            return int(sc + 0.5) / scale
    q = _QUANT_TABLE[0] if dec <= 0 else (_QUANT_TABLE[dec] if dec <= 4 else Decimal("0." + "0" * (dec - 1) + "1"))
    return float(Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP))


def round_price(value: float, ts_code: str = "", *, decimals: int | None = None) -> float:
    """A 股四舍五入（ROUND_HALF_UP，避免银行家舍入误差）。"""
    dec = _code_meta(ts_code)[3] if decimals is None else int(decimals)
    return _round_dec(value if type(value) is float else float(value), dec)


def price_limit_ratio(ts_code: str, name: str = "") -> float:
    """A 股涨跌停幅度：北交所 30%，创/科/588 20%，ST/退市 5%，主板 10%。"""
    ratio = _code_meta(ts_code)[5]
    if ratio == 0.10 and name:
        uname = name.upper() if type(name) is str else str(name).upper()
        if "ST" in uname or "退" in uname:
            return 0.05
    return ratio


def calc_limit_prices(prev_close: float, ts_code: str, name: str = "") -> tuple[float, float]:
    """按昨收与板块规则精确计算 (涨停价, 跌停价)。"""
    pc = _safe_float(prev_close)
    if pc is None or pc <= 0:
        raise ValueError("prev_close 必须大于 0")
    m = _code_meta(ts_code)
    ratio = price_limit_ratio(ts_code, name) if (m[5] == 0.10 and name) else m[5]
    dec, tick = m[3], m[4]
    if pc < 1e7 and 1 <= dec <= 4:
        scale = _SCALE_TABLE[dec]
        sc_u, sc_d = pc * (1.0 + ratio) * scale, pc * (1.0 - ratio) * scale
        du, dd = (sc_u - int(sc_u)) - 0.5, (sc_d - int(sc_d)) - 0.5
        if (du > 1e-6 or du < -1e-6) and (dd > 1e-6 or dd < -1e-6):
            up = int(sc_u + 0.5) / scale
            dn = int(sc_d + 0.5) / scale
            return up, (tick if dn < tick else dn)
    up_m, dn_m = _LIMIT_MULTS[ratio]
    q, pc_d = _QUANT_TABLE[dec], Decimal(str(pc))
    up = float((pc_d * up_m).quantize(q, rounding=ROUND_HALF_UP))
    dn = float((pc_d * dn_m).quantize(q, rounding=ROUND_HALF_UP))
    return up, (tick if dn < tick else dn)


def calc_fees(
    side: str, amount: float, ts_code: str = "", *,
    commission_rate: float = 0.0001, min_commission: float = 0.0,
    transfer_fee_rate: float = 0.00001, stamp_duty_rate: float = 0.0005,
) -> dict[str, float]:
    """精确核算佣金、过户费与印花税（ETF 卖出印花税恒为 0.0）。"""
    amt_raw = _safe_float(amount)
    if amt_raw is None or amt_raw <= 0.0:
        return {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "total": 0.0}
    side_u = side if (side == "BUY" or side == "SELL") else str(side or "").strip().upper()
    c_raw = amt_raw * commission_rate
    commission = round(min_commission if c_raw < min_commission else c_raw, 2)
    transfer_fee = round(amt_raw * transfer_fee_rate, 2)
    stamp_duty = round(amt_raw * stamp_duty_rate, 2) if (side_u == "SELL" and not _code_meta(ts_code)[2]) else 0.0
    return {
        "commission": commission, "stamp_duty": stamp_duty,
        "transfer_fee": transfer_fee, "total": round(commission + transfer_fee + stamp_duty, 2),
    }


def now_beijing() -> datetime: return datetime.now(TZ_SH)
def _hms_sec(hh: int, mm: int, ss: int = 0) -> int | None:
    return hh * 3600 + mm * 60 + ss if (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59) else None


def parse_hms_seconds(hms: Any) -> int | None:
    """将 'HH:MM:SS' / 'HH:MM' / 'YYYY-MM-DD HH:MM:SS' / 整数 HHMM 解析为当日秒数 [0, 86399]。"""
    t = type(hms)
    if t is str:
        cached = _HMS_CACHE.get(hms)
        if cached is not None or hms in _HMS_CACHE:
            return cached
        res: int | None = None
        if len(hms) == 8 and hms[2] == ":" and hms[5] == ":":
            try:
                res = _hms_sec(int(hms[0:2]), int(hms[3:5]), int(hms[6:8]))
            except ValueError:
                res = None
        if res is None and (s := hms.strip()):
            for sep in (" ", "T"):
                if sep in s:
                    s = s.rsplit(sep, 1)[-1].strip()
            parts = s.split(":")
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                res = _hms_sec(int(parts[0]), int(parts[1]), int(parts[2][:2]) if len(parts) >= 3 and parts[2][:2].isdigit() else 0)
            else:
                d = "".join(ch for ch in s if ch.isdigit())
                res = _hms_sec(int(d[0]), int(d[1:3])) if len(d) == 3 else (_hms_sec(int(d[:2]), int(d[2:4])) if len(d) == 4 else (_hms_sec(int(d[:2]), int(d[2:4]), int(d[4:6])) if len(d) >= 6 else None))
        if len(_HMS_CACHE) >= _CACHE_MAX:
            _HMS_CACHE.clear()
        _HMS_CACHE[hms] = res
        return res
    if hms is None or t is bool:
        return None
    if isinstance(hms, (datetime, time)):
        return hms.hour * 3600 + hms.minute * 60 + hms.second
    if isinstance(hms, (int, float)):
        if not math.isfinite(float(hms)) or int(hms) < 0:
            return None
        iv = int(hms)
        return _hms_sec(iv // 100, iv % 100)
    return parse_hms_seconds(str(hms))


def parse_date8(trade_date: Any) -> date | None:
    """解析 YYYYMMDD / YYYY-MM-DD / date / datetime 为 date 对象。"""
    if trade_date is None:
        return None
    if type(trade_date) is str:
        cached = _DATE8_CACHE.get(trade_date)
        if cached is not None or trade_date in _DATE8_CACHE:
            return cached
        res: date | None = None
        try:
            if len(trade_date) == 8 and trade_date.isdigit():
                res = date(int(trade_date[0:4]), int(trade_date[4:6]), int(trade_date[6:8]))
            elif len(trade_date) == 10 and trade_date[4] == "-" and trade_date[7] == "-":
                res = date(int(trade_date[0:4]), int(trade_date[5:7]), int(trade_date[8:10]))
            else:
                s = "".join(ch for ch in trade_date if ch.isdigit())[:8]
                if len(s) == 8:
                    res = date(int(s[0:4]), int(s[4:6]), int(s[6:8]))
        except ValueError:
            res = None
        if len(_DATE8_CACHE) >= _CACHE_MAX:
            _DATE8_CACHE.clear()
        _DATE8_CACHE[trade_date] = res
        return res
    if isinstance(trade_date, datetime):
        return trade_date.date()
    if isinstance(trade_date, date):
        return trade_date
    return parse_date8(str(trade_date))


def _sess(session: str, cont: bool, open_auc: bool, cancel: bool, call_auc: bool, reason: str) -> dict[str, Any]:
    return {
        "session": session, "can_match_continuous": cont, "can_match_open_auction": open_auc,
        "can_cancel": cancel, "is_call_auction": call_auc, "reason": reason,
    }


def classify_session(
    hms: Any, trade_date: Any = None, *, ts_code: str = "",
    trading_day_checker: Callable[[date], bool] | None = None,
) -> dict[str, Any]:
    """A 股交易时段与集合竞价状态机（统一撤单锁与连续竞价边界）。"""
    _ = ts_code
    day_obj = parse_date8(trade_date)
    if day_obj is not None:
        if day_obj.weekday() >= 5:
            return _sess("WEEKEND", False, False, True, False, "非交易日（周末休市）")
        if callable(trading_day_checker):
            try:
                if not bool(trading_day_checker(day_obj)):
                    return _sess("HOLIDAY", False, False, True, False, "非交易日（节假日休市）")
            except Exception:  # noqa: BLE001
                pass
    sec = parse_hms_seconds(hms)
    if sec is None:
        return _sess("INVALID_TIME", False, False, True, False, "缺少有效时间，禁止非交易时段成交")
    if _T_0930 <= sec < _T_1130:
        return _sess("CONTINUOUS_AM", True, False, True, False, "morning_session")
    if _T_1300 <= sec < _T_1457:
        return _sess("CONTINUOUS_PM", True, False, True, False, "afternoon_session")
    if sec < _T_0930:
        if sec < _T_0915:
            return _sess("PRE_OPEN", False, False, True, False, "盘前非交易时段（<09:15）")
        if sec < _T_0920:
            return _sess("OPEN_AUCTION_CANCELABLE", False, False, True, True, "开盘集合竞价可撤期（09:15–09:20）")
        if sec < _T_0925:
            return _sess("OPEN_AUCTION_LOCKED", False, False, False, True, "开盘集合竞价不可撤期（09:20–09:25），禁止撤单")
        return _sess("OPEN_AUCTION_SETTLED", False, True, True, True, "开盘集合竞价撮合完成/等待连续竞价（09:25–09:30）")
    if sec < _T_1300:
        return _sess("MIDDAY_BREAK", False, False, True, False, "午间休市时段（11:30–13:00）")
    if sec < _T_1500:
        return _sess("CLOSE_AUCTION_LOCKED", True, False, False, True, "收盘集合竞价不可撤期（14:57–15:00），禁止撤单")
    return _sess("POST_CLOSE", False, False, True, False, "盘后/夜间非交易时段（>=15:00）")


def is_trading_session(hms: Any, trade_date: Any = None, *, allow_call_auction: bool = False,
                       trading_day_checker: Callable[[date], bool] | None = None) -> tuple[bool, str]:
    info = classify_session(hms, trade_date, trading_day_checker=trading_day_checker)
    if info["can_match_continuous"]: return True, str(info["reason"])
    if allow_call_auction and info["can_match_open_auction"]: return True, "open_auction"
    return False, str(info["reason"])

def can_cancel_order(hms: Any, trade_date: Any = None, *, ts_code: str = "",
                     trading_day_checker: Callable[[date], bool] | None = None) -> tuple[bool, str]:
    info = classify_session(hms, trade_date, ts_code=ts_code, trading_day_checker=trading_day_checker)
    return bool(info["can_cancel"]), str(info["reason"])

def is_bar_in_trading_session(hm: int) -> bool:
    iv = int(hm)
    return (930 <= iv <= 1130) or (1300 <= iv <= 1500)


def _parse_structured_side(raw_levels: list[Any], mult: float) -> list[dict[str, Any]]:
    out, mult_i = [], (100 if mult == 100.0 else 1)
    for lv in raw_levels[:5]:
        if type(lv) is not dict and not isinstance(lv, dict):
            continue
        px_raw = lv.get("price")
        if px_raw is None and "price" not in lv:
            px_raw = lv.get("p")
        px = px_raw if (type(px_raw) is float and 0.0 < px_raw < 1e308) else _safe_float(px_raw)
        if px is None or px <= 0.0:
            continue
        if "vol" in lv:
            raw, m, is_h = lv["vol"], mult, True
        elif "vol_shares" in lv:
            raw, m, is_h = lv["vol_shares"], 1.0, False
        elif "volume" in lv:
            raw, m, is_h = lv["volume"], mult, True
        elif "v" in lv:
            raw, m, is_h = lv["v"], mult, True
        else:
            out.append({"price": px, "vol_shares": None})
            continue
        if raw is None:
            out.append({"price": px, "vol_shares": None})
            continue
        vs = (raw * (mult_i if is_h else 1) if raw > 0 else 0) if type(raw) is int else (int(round(v * m)) if ((v := _safe_float(raw)) is not None and v > 0.0) else 0)
        if vs > 0:
            out.append({"price": px, "vol_shares": vs})
    return out


def _parse_flat_side(quote: dict[str, Any], flat_keys: tuple, mult: float) -> tuple[list[dict[str, Any]], bool]:
    levels, any_present, mult_i, _g = [], False, (100 if mult == 100.0 else 1), quote.get
    for (pk0, pk1, pk2), (vk0, vk1, vk2), s_key in flat_keys:
        px_raw = _g(pk0)
        if px_raw is not None and vk0 in quote:
            any_present = True
            px = px_raw if (type(px_raw) is float and 0.0 < px_raw < 1e308) else _safe_float(px_raw)
            if px is None or px <= 0.0:
                continue
            raw = quote[vk0]
            if raw is None:
                levels.append({"price": px, "vol_shares": None})
            elif type(raw) is int:
                if raw > 0:
                    levels.append({"price": px, "vol_shares": raw * mult_i})
            elif (v := _safe_float(raw)) is not None and v > 0.0 and (vs := int(round(v * mult))) > 0:
                levels.append({"price": px, "vol_shares": vs})
            continue
        has_s, has_v = (s_key in quote), ((vk0 in quote) or (vk1 in quote) or (vk2 in quote))
        if not (has_s or has_v or (pk0 in quote) or (pk1 in quote) or (pk2 in quote)):
            continue
        any_present = True
        if px_raw is None:
            px_raw = _g(pk1) if _g(pk1) is not None else _g(pk2)
        if (px_c := _safe_float(px_raw)) is None or px_c <= 0.0:
            continue
        raw, m = (quote[s_key], 1.0) if has_s else (((quote[vk0] if vk0 in quote else (quote[vk1] if vk1 in quote else quote[vk2])), mult) if has_v else (None, 1.0))
        if raw is None:
            levels.append({"price": px_c, "vol_shares": None})
        elif (v := _safe_float(raw)) is not None and v > 0.0 and (vs := int(round(v * m))) > 0:
            levels.append({"price": px_c, "vol_shares": vs})
    return levels, any_present


def _parse_book_side(q: dict[str, Any], key: str, flat_keys: tuple, mult: float, reverse: bool) -> tuple[list[dict[str, Any]], bool]:
    raw = q.get(key)
    if type(raw) is list:
        levels = _parse_structured_side(raw, mult)
        explicit_empty = len(levels) == 0
    else:
        levels, present = _parse_flat_side(q, flat_keys, mult)
        explicit_empty = present and len(levels) == 0
    n = len(levels)
    if n > 1:
        for i in range(n - 1):
            a, b = levels[i]["price"], levels[i + 1]["price"]
            if (a < b) if reverse else (a > b):
                levels.sort(key=lambda lv: lv["price"], reverse=reverse)
                break
    return levels, explicit_empty


def normalize_order_book(quote: dict[str, Any], *, default_vol_unit: str = "hands") -> dict[str, Any]:
    """将结构化或平铺五档归一化为统一股数盘口。"""
    q = quote if isinstance(quote, dict) else {}
    unit_src = q.get("vol_unit") or default_vol_unit
    if unit_src == "hands":
        mult = 100.0
    elif unit_src == "shares":
        mult = 1.0
    else:
        mult = 1.0 if str(unit_src or "hands").strip().lower() == "shares" else 100.0

    asks, asks_explicit_empty = _parse_book_side(q, "asks", _ASK_FLAT_KEYS, mult, False)
    bids, bids_explicit_empty = _parse_book_side(q, "bids", _BID_FLAT_KEYS, mult, True)

    last = _safe_float(q.get("last"))
    if last is None or last <= 0:
        last = _safe_float(q.get("price"))
    if last is None or last <= 0:
        last = _safe_float(q.get("close"))
    prev_close = _safe_float(q.get("prev_close"))
    if prev_close is None:
        prev_close = _safe_float(q.get("pre_close"))
    return {
        "last": float(last) if (last is not None and last > 0) else 0.0,
        "prev_close": prev_close, "limit_up": _safe_float(q.get("limit_up")),
        "limit_down": _safe_float(q.get("limit_down")), "fresh": q.get("fresh") is not False,
        "asks": asks, "bids": bids, "asks_explicit_empty": asks_explicit_empty,
        "bids_explicit_empty": bids_explicit_empty,
        "has_asks_book": bool(asks) or asks_explicit_empty, "has_bids_book": bool(bids) or bids_explicit_empty,
    }


def _as_book(book_or_quote: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(book_or_quote, dict): return normalize_order_book({})
    if "asks_explicit_empty" in book_or_quote and "bids_explicit_empty" in book_or_quote: return book_or_quote
    return normalize_order_book(book_or_quote)

def _is_sealed(book_or_quote: dict[str, Any], is_up: bool) -> bool:
    book = _as_book(book_or_quote)
    empty_k, side_k, opp_k, lim_k = (("asks_explicit_empty", "asks", "bids", "limit_up") if is_up else ("bids_explicit_empty", "bids", "asks", "limit_down"))
    if not (book.get(empty_k) and not book.get(side_k)): return False
    if book.get(opp_k): return True
    lim, last = _safe_float(book.get(lim_k)), _safe_float(book.get("last")) or 0.0
    return lim is not None and last > 0 and ((last >= lim - 1e-6) if is_up else (last <= lim + 1e-6))


def is_limit_up_sealed(book_or_quote: dict[str, Any]) -> bool: return _is_sealed(book_or_quote, True)
def is_limit_down_sealed(book_or_quote: dict[str, Any]) -> bool: return _is_sealed(book_or_quote, False)


def check_price_cage(
    side: str, price: float, *, quote: dict[str, Any] | None = None,
    ref_price: float | None = None, ts_code: str = "",
    strict: bool = True, is_call_auction: bool = False,
) -> tuple[bool, str]:
    """2% 连续竞价价格笼子校验（上交所 3.3.14 / 深交所 3.3.15）。"""
    if not strict or is_call_auction:
        return True, ""
    side_u = side if (side == "BUY" or side == "SELL") else str(side or "").strip().upper()
    if side_u != "BUY" and side_u != "SELL":
        return True, ""
    px = _safe_float(price)
    if px is None or px <= 0:
        return True, ""
    ask1 = bid1 = last = None
    if isinstance(quote, dict):
        book = _as_book(quote)
        ask1 = book["asks"][0]["price"] if book["asks"] else None
        bid1 = book["bids"][0]["price"] if book["bids"] else None
        last = book["last"] if book["last"] > 0 else None
    ref_p = _safe_float(ref_price)
    cands = (ask1, bid1, last, ref_p) if side_u == "BUY" else (bid1, ask1, last, ref_p)
    base = next((c for c in cands if c is not None and c > 0), None)
    if base is None:
        return True, ""
    tick = tick_size(ts_code)
    if side_u == "BUY":
        upper = round_price(max(base * 1.02, base + 10.0 * tick), ts_code)
        if px > upper + _EPS:
            return False, f"买入委托价 {px} 超出连续竞价2%价格笼子上限 {upper}（基准价 {base}）"
        return True, ""
    lower = max(tick, round_price(min(base * 0.98, base - 10.0 * tick), ts_code))
    if px < lower - _EPS:
        return False, f"卖出委托价 {px} 低于连续竞价2%价格笼子下限 {lower}（基准价 {base}）"
    return True, ""


def _book_result(
    status: str, code: str, reason: str, *,
    filled_qty: int = 0, remaining_qty: int = 0, filled_price: float = 0.0,
    slippage_bps: float = 0.0, levels_consumed: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "status": status, "code": code, "reason": reason,
        "filled_qty": filled_qty, "remaining_qty": remaining_qty,
        "filled_price": float(filled_price), "slippage_bps": round(float(slippage_bps), 2),
        "levels_consumed": levels_consumed if levels_consumed is not None else [],
    }


def _validate_order(
    side: str, qty: int, order_type: str, limit_price: float | None = None,
    ts_code: str = "", *, check_limit: bool = True,
) -> tuple[str, int, str, float | None, dict[str, Any] | None]:
    side_u = side if (side == "BUY" or side == "SELL") else str(side or "").strip().upper()
    req_qty = int(qty or 0)
    if side_u != "BUY" and side_u != "SELL":
        return side_u, req_qty, "", None, _book_result("REJECTED", "INVALID_SIDE", f"非法买卖方向: {side!r}", remaining_qty=max(0, req_qty))
    if req_qty <= 0:
        return side_u, 0, "", None, _book_result("REJECTED", "INVALID_QTY", "委托股数必须大于 0", remaining_qty=0)
    otype = order_type if order_type in ("limit", "market", "auction") else str(order_type or "limit").strip().lower()
    if otype not in ("limit", "market", "auction"):
        return side_u, req_qty, otype, None, _book_result("REJECTED", "INVALID_ORDER_TYPE", f"非法委托方式: {order_type!r}", remaining_qty=req_qty)
    lp: float | None = None
    if check_limit and otype == "limit":
        lp_raw = _safe_float(limit_price)
        if lp_raw is None or lp_raw <= 0:
            return side_u, req_qty, otype, None, _book_result("REJECTED", "INVALID_PRICE", "限价单必须指定正委托价", remaining_qty=req_qty)
        lp = round_price(lp_raw, ts_code)
    return side_u, req_qty, otype, lp, None


def match_order_book(
    side: str, qty: int, *, order_type: str = "limit", limit_price: float | None = None,
    quote: dict[str, Any] | None = None, ts_code: str = "", slippage_bps: float = 0.0,
    limit_up: float | None = None, limit_down: float | None = None,
    allow_stale: bool = False, allow_odd_lot: bool = False,
    strict_price_cage: bool = True, is_call_auction: bool = False, pending_mode: bool = False,
) -> dict[str, Any]:
    """五档盘口逐档吃单与精确 VWAP 部分成交撮合器。"""
    side_u, req_qty, otype, lp, err = _validate_order(side, qty, order_type, limit_price, ts_code)
    if err is not None:
        return err
    if not isinstance(quote, dict):
        if otype == "limit" and pending_mode:
            return _book_result("PENDING", "NO_QUOTE", "缺少实时盘口，继续挂单等待", remaining_qty=req_qty)
        return _book_result("REJECTED", "NO_QUOTE", "缺少实时盘口行情", remaining_qty=req_qty)

    is_buy = side_u == "BUY"
    if not allow_stale and quote.get("fresh") is False:
        st, msg = ("PENDING", "当前行情非实时盘口，限价委托挂单等待实时盘口") if otype == "limit" else ("REJECTED", "当前行情非实时盘口，禁止市价单成交")
        return _book_result(st, "QUOTE_STALE", msg, remaining_qty=req_qty)

    is_norm = "asks_explicit_empty" in quote and "bids_explicit_empty" in quote
    if is_norm:
        levels, has_book = (quote["asks"], quote["has_asks_book"]) if is_buy else (quote["bids"], quote["has_bids_book"])
        lu = _safe_float(limit_up) if limit_up is not None else quote["limit_up"]
        ld = _safe_float(limit_down) if limit_down is not None else quote["limit_down"]
    else:
        unit_src = quote.get("vol_unit") or "hands"
        mult = 100.0 if unit_src == "hands" else (1.0 if unit_src == "shares" or str(unit_src).strip().lower() == "shares" else 100.0)
        levels, explicit_empty = _parse_book_side(quote, "asks" if is_buy else "bids", _ASK_FLAT_KEYS if is_buy else _BID_FLAT_KEYS, mult, not is_buy)
        has_book = bool(levels) or explicit_empty
        lu = _safe_float(limit_up) if limit_up is not None else _safe_float(quote.get("limit_up"))
        ld = _safe_float(limit_down) if limit_down is not None else _safe_float(quote.get("limit_down"))

    if not levels:
        book = quote if is_norm else normalize_order_book(quote)
        if lu != book["limit_up"] or ld != book["limit_down"]:
            book = dict(book, limit_up=lu, limit_down=ld)
        if is_buy and is_limit_up_sealed(book):
            return _book_result("PENDING" if pending_mode else "REJECTED", "LIMIT_UP_SEALED",
                                "涨停封板无卖盘，买单排队等待" if pending_mode else "涨停封板无卖盘，禁止买入", remaining_qty=req_qty)
        if not is_buy and is_limit_down_sealed(book):
            return _book_result("PENDING" if pending_mode else "REJECTED", "LIMIT_DOWN_SEALED",
                                "跌停封板无买盘，卖单排队等待" if pending_mode else "跌停封板无买盘，无法卖出", remaining_qty=req_qty)
        if otype == "limit" and not pending_mode and strict_price_cage and not is_call_auction and lp is not None:
            cage_ok, cage_reason = check_price_cage(side_u, lp, quote=book, ts_code=ts_code, strict=True, is_call_auction=False)
            if not cage_ok:
                return _book_result("REJECTED", "PRICE_CAGE_VIOLATION", cage_reason, remaining_qty=req_qty)
        if has_book:
            return _book_result("PENDING" if (otype == "limit" or pending_mode) else "REJECTED", "NO_LIQUIDITY",
                                "对手盘口无可用档位，继续挂单" if (otype == "limit" or pending_mode) else "对手盘口无可用档位", remaining_qty=req_qty)
        if book["last"] <= 0:
            return _book_result("REJECTED", "NO_PRICE", "盘口与最新价均缺失，无法撮合", remaining_qty=req_qty)
        levels = [{"price": book["last"], "vol_shares": None}]

    meta = _code_meta(ts_code)
    dec, tick = meta[3], meta[4]
    if otype == "limit" and not pending_mode and strict_price_cage and not is_call_auction and lp is not None:
        base = levels[0]["price"]
        if base > 0:
            if is_buy:
                upper = _round_dec(max(base * 1.02, base + 10.0 * tick), dec)
                if lp > upper + _EPS:
                    return _book_result("REJECTED", "PRICE_CAGE_VIOLATION", f"买入委托价 {lp} 超出连续竞价2%价格笼子上限 {upper}（基准价 {base}）", remaining_qty=req_qty)
            else:
                lower = max(tick, _round_dec(min(base * 0.98, base - 10.0 * tick), dec))
                if lp < lower - _EPS:
                    return _book_result("REJECTED", "PRICE_CAGE_VIOLATION", f"卖出委托价 {lp} 低于连续竞价2%价格笼子下限 {lower}（基准价 {base}）", remaining_qty=req_qty)

    slip_val = float(slippage_bps) if slippage_bps and slippage_bps > 0 else 0.0
    slip_mult = (1.0 + slip_val / 10000.0) if is_buy else (1.0 - slip_val / 10000.0)
    lu_r = _round_dec(lu, dec) if (slip_val > 0 and lu is not None) else None
    ld_r = _round_dec(ld, dec) if (slip_val > 0 and ld is not None) else None

    filled_qty, notional, consumed = 0, 0.0, []
    is_limit = otype == "limit" and lp is not None
    cap_px = lu_r if is_buy else ld_r
    for lv in levels:
        rem = req_qty - filled_qty
        if rem <= 0:
            break
        lv_px = lv["price"]
        if is_limit:
            if (is_buy and lv_px > lp + _EPS) or (not is_buy and lv_px < lp - _EPS):
                break
        avail = lv["vol_shares"]
        if avail is None:
            take = rem
        else:
            avail_i = avail if type(avail) is int else int(avail)
            cap = avail_i if allow_odd_lot else (avail_i // 100) * 100
            if cap <= 0:
                continue
            take = rem if rem < cap else cap
        if slip_val > 0:
            eff_px = _round_dec(lv_px * slip_mult, dec)
            if cap_px is not None:
                eff_px = (eff_px if eff_px < cap_px else cap_px) if is_buy else (eff_px if eff_px > cap_px else cap_px)
            if is_limit:
                eff_px = (eff_px if eff_px < lp else lp) if is_buy else (eff_px if eff_px > lp else lp)
        else:
            eff_px = _round_dec(lv_px, dec)
        filled_qty += take
        notional += take * eff_px
        consumed.append({"price": eff_px, "qty": take, "level_price": lv_px})

    if filled_qty <= 0:
        if otype == "limit" or pending_mode:
            return _book_result("PENDING", "LIMIT_NOT_CROSSED", "委托价未触及对手盘口或可用整手量不足，继续挂单", remaining_qty=req_qty)
        return _book_result("REJECTED", "NO_LIQUIDITY", "对手盘口可用流动性不足一手，市价单拒单", remaining_qty=req_qty)
    vwap = _round_dec(notional / filled_qty, dec)
    ref_lv_px = levels[0]["price"]
    realized_bps = ((((vwap - ref_lv_px) if is_buy else (ref_lv_px - vwap)) / ref_lv_px) * 10000.0) if ref_lv_px > 0 else 0.0
    remaining = req_qty - filled_qty
    status = "FILLED" if remaining == 0 else "PARTIAL"
    return _book_result(status, status, f"order_book_{otype}_{'buy' if is_buy else 'sell'}", filled_qty=filled_qty,
                        remaining_qty=remaining, filled_price=vwap, slippage_bps=realized_bps, levels_consumed=consumed)


def bar_volume_shares(bar: dict[str, Any], *, default_volume_unit: str = "shares") -> tuple[float, bool]:
    """解析 K 线成交量（股）及是否显式提供成交量字段。"""
    if not isinstance(bar, dict):
        return 0.0, False
    mult = 100.0 if str(default_volume_unit or "shares").strip().lower() == "hands" else 1.0
    seen = False
    for key, factor in (("volume_shares", 1.0), ("vol_lots", 100.0), ("volume", mult), ("vol", mult)):
        if bar.get(key) is not None:
            seen = True
            shares = max(0.0, (_safe_float(bar[key]) or 0.0) * factor)
            if shares > 0.0:
                return shares, True
    return (0.0, True) if seen else (0.0, False)


def _vol_cap_qty(qty: int, bar_shares: float, max_vol_ratio: float, *, allow_odd: bool = False) -> int:
    if bar_shares <= 0 or max_vol_ratio <= 0:
        return qty
    raw_cap = bar_shares * max_vol_ratio
    if allow_odd and qty < 100:
        return qty if raw_cap >= qty else 0
    cap_lots = int(math.floor(raw_cap / 100.0)) * 100
    return min(qty, cap_lots) if cap_lots > 0 else 0


def match_historical_bar(
    side: str, qty: int, *, order_type: str = "limit", limit_price: float | None = None,
    bar: dict[str, Any] | None = None, ts_code: str = "", slippage_bps: float = 5.0,
    max_vol_ratio: float = 0.25, limit_up: float | None = None, limit_down: float | None = None,
    allow_odd_lot: bool = False, strict_limit_fill: bool = False, strict_price_cage: bool = False,
    is_call_auction: bool = False, market_price_mode: str = "close", default_volume_unit: str = "shares",
) -> dict[str, Any]:
    """历史 K 线 / 实时 Spot Bar 确定性撮合器。"""
    side_u, req_qty, otype, lp, err = _validate_order(side, qty, order_type, limit_price, ts_code)
    if err is not None:
        return err
    if not isinstance(bar, dict):
        return _book_result("REJECTED", "NO_BAR", "缺少有效历史 K 线输入", remaining_qty=req_qty)
    _bg = bar.get
    ro, rh, rl, rc = _bg("raw_open"), _bg("raw_high"), _bg("raw_low"), _bg("raw_close")
    o, h = _safe_float(ro if ro is not None else _bg("open")), _safe_float(rh if rh is not None else _bg("high"))
    l, c = _safe_float(rl if rl is not None else _bg("low")), _safe_float(rc if rc is not None else _bg("close"))
    c = c if (c is not None and c > 0) else _safe_float(_bg("last"))
    o = o if (o is not None and o > 0) else c
    h, l = (h if (h is not None and h > 0) else max(o or 0.0, c or 0.0)), (l if (l is not None and l > 0) else min(o or 0.0, c or 0.0))
    if o is None or h is None or l is None or c is None or o <= 0 or h <= 0 or l <= 0 or c <= 0:
        return _book_result("REJECTED", "INVALID_BAR", "无效 K 线 OHLC", remaining_qty=req_qty)
    lu = _safe_float(limit_up) if limit_up is not None else _safe_float(_bg("limit_up"))
    ld = _safe_float(limit_down) if limit_down is not None else _safe_float(_bg("limit_down"))
    is_spot = bool(_bg("is_spot", False))
    vs_fast = _bg("volume_shares")
    bar_shares, vol_explicit = (float(vs_fast), True) if ((type(vs_fast) is int or type(vs_fast) is float) and 0 < vs_fast < 1e300) else bar_volume_shares(bar, default_volume_unit=default_volume_unit)
    if vol_explicit and bar_shares <= 0:
        _bt = str(_bg("time") or _bg("quote_time") or "").strip()
        _explicit_halt = bool(_bg("halted") or _bg("suspended") or _bg("is_suspended"))
        _has_book_keys = any(k in bar for k in ("bids", "asks", "buy_levels", "sell_levels"))
        _spot_empty_book = is_spot and _has_book_keys and not (_bg("bids") or _bg("asks") or _bg("buy_levels") or _bg("sell_levels"))
        if (not _explicit_halt) and (not _spot_empty_book) and (_bt.startswith("09:30") or _bt.endswith("09:30") or _bt.endswith("09:30:00") or " 09:30" in _bt):
            return _book_result("REJECTED" if otype in ("market", "auction") else "PENDING", "BAR_NOT_FORMED",
                                "09:30 首根 1 分钟 K 线尚未成型，暂未产生成交量，市价单拒单" if otype in ("market", "auction") else "09:30 首根 1 分钟 K 线尚未成型，暂未产生成交量，限价单挂单等待", remaining_qty=req_qty)
        return _book_result("REJECTED" if otype in ("market", "auction") else "PENDING", "SUSPENDED_ZERO_VOLUME",
                            "当前 K 线成交量为 0（停牌/无成交），市价单拒单" if otype in ("market", "auction") else "当前 K 线成交量为 0（停牌/无成交），限价单挂单等待", remaining_qty=req_qty)
    meta = _code_meta(ts_code)
    dec, eps = meta[3], meta[4] * 0.5
    if is_spot:
        if side_u == "BUY" and (bool(bar.get("sealed_up", False)) or is_limit_up_sealed(bar)):
            return _book_result("REJECTED", "ONE_WORD_LIMIT_UP", f"涨停封板（涨停价 {lu or c} 元）禁止买入", remaining_qty=req_qty)
        if side_u == "SELL" and (bool(bar.get("sealed_down", False)) or is_limit_down_sealed(bar)):
            return _book_result("REJECTED", "ONE_WORD_LIMIT_DOWN", f"跌停封板（跌停价 {ld or c} 元）无法卖出", remaining_qty=req_qty)
        if otype == "limit" and strict_price_cage and not is_call_auction and lp is not None:
            cage_ok, cage_reason = check_price_cage(side_u, lp, quote=bar, ref_price=c, ts_code=ts_code, strict=True, is_call_auction=False)
            if not cage_ok:
                return _book_result("REJECTED", "PRICE_CAGE_VIOLATION", cage_reason, remaining_qty=req_qty)
    else:
        flat_bar = abs(o - h) <= eps and abs(h - l) <= eps and abs(l - c) <= eps
        if side_u == "BUY" and lu is not None and flat_bar and c >= lu - eps:
            return _book_result("REJECTED", "ONE_WORD_LIMIT_UP", f"一字涨停板（涨停价 {lu} 元）严格拒单", remaining_qty=req_qty)
        if side_u == "SELL" and ld is not None and flat_bar and c <= ld + eps:
            return _book_result("REJECTED", "ONE_WORD_LIMIT_DOWN", f"一字跌停板（跌停价 {ld} 元）严格拒单", remaining_qty=req_qty)
        if side_u == "BUY" and lu is not None and l >= lu - eps:
            return _book_result("PENDING", "LIMIT_UP_SEALED_QUEUE", f"整根 Bar 封死涨停 ({lu})，排队等待开板", remaining_qty=req_qty)
        if side_u == "SELL" and ld is not None and h <= ld + eps:
            return _book_result("PENDING", "LIMIT_DOWN_SEALED_QUEUE", f"整根 Bar 封死跌停 ({ld})，排队等待撬板", remaining_qty=req_qty)

    slip_val = max(0.0, float(slippage_bps or 0.0))
    if otype == "auction":
        base_px, used_slip, reason = o, 0.0, "bar_open_auction"
    elif otype == "market":
        use_open = str(market_price_mode or "close").strip().lower() == "open"
        base = o if use_open else c
        base_px = base * (1.0 + slip_val / 10000.0) if side_u == "BUY" else base * (1.0 - slip_val / 10000.0)
        if lu is not None:
            base_px = min(lu, base_px)
        if ld is not None:
            base_px = max(ld, base_px)
        used_slip, reason = slip_val, ("bar_market_open" if use_open else "bar_market_close")
    elif otype == "limit":
        assert lp is not None
        if side_u == "BUY":
            crossed = ((l < lp - _EPS) or (o <= lp + _EPS)) if (not is_spot and strict_limit_fill) else (l <= lp + _EPS)
            if not crossed:
                return _book_result("PENDING", "LIMIT_NOT_CROSSED", f"Bar 最低价 {l} 未触及买限价 {lp}", remaining_qty=req_qty)
            base = min(lp, o) if o <= lp else lp
            base_px = min(lp, base * (1.0 + slip_val / 10000.0))
            base_px = min(lu, base_px) if lu is not None else base_px
            used_slip, reason = (slip_val if base_px > base else 0.0), "bar_limit_buy"
        else:
            crossed = ((h > lp + _EPS) or (o >= lp - _EPS)) if (not is_spot and strict_limit_fill) else (h >= lp - _EPS)
            if not crossed:
                return _book_result("PENDING", "LIMIT_NOT_CROSSED", f"Bar 最高价 {h} 未触及卖限价 {lp}", remaining_qty=req_qty)
            base = max(lp, o) if o >= lp else lp
            base_px = max(lp, base * (1.0 - slip_val / 10000.0))
            base_px = max(ld, base_px) if ld is not None else base_px
            used_slip, reason = (slip_val if base_px < base else 0.0), "bar_limit_sell"

    fill_qty = _vol_cap_qty(req_qty, bar_shares, float(max_vol_ratio or 0.0), allow_odd=allow_odd_lot)
    if fill_qty <= 0:
        return _book_result("PENDING", "VOLUME_CAP_ZERO", "单 Bar 流动性占比上限不足一手，挂单等待", remaining_qty=req_qty)
    px = _round_dec(base_px, dec)
    remaining = req_qty - fill_qty
    status = "FILLED" if remaining == 0 else "PARTIAL"
    return _book_result(status, status, reason, filled_qty=fill_qty, remaining_qty=remaining, filled_price=px,
                        slippage_bps=used_slip, levels_consumed=[{"price": px, "qty": fill_qty, "level_price": px}])


def match_open_auction(
    side: str, qty: int, *, order_type: str = "limit", limit_price: float | None = None,
    open_price: float = 0.0, ts_code: str = "", limit_up: float | None = None,
    limit_down: float | None = None, sealed_up: bool = False, sealed_down: bool = False,
) -> dict[str, Any]:
    """按 09:25 开盘集合竞价成交价撮合盘前挂单。"""
    side_u, req_qty, otype, _, err = _validate_order(side, qty, order_type, check_limit=False)
    if err is not None:
        return err
    op_raw = _safe_float(open_price)
    if op_raw is None or op_raw <= 0:
        return _book_result("REJECTED", "NO_OPEN_PRICE", "缺少有效 09:25 开盘集合竞价成交价", remaining_qty=req_qty)
    op = round_price(op_raw, ts_code)
    if limit_up is not None:
        op = min(op, round_price(float(limit_up), ts_code))
    if limit_down is not None:
        op = max(op, round_price(float(limit_down), ts_code))

    if side_u == "BUY" and sealed_up:
        return _book_result("PENDING" if otype == "limit" else "REJECTED", "LIMIT_UP_SEALED",
                            "开盘涨停封板，买单未成交转入连续竞价排队" if otype == "limit" else "开盘涨停封板，市价/竞价买单无法成交", remaining_qty=req_qty)
    if side_u == "SELL" and sealed_down:
        return _book_result("PENDING" if otype == "limit" else "REJECTED", "LIMIT_DOWN_SEALED",
                            "开盘跌停封板，卖单未成交转入连续竞价排队" if otype == "limit" else "开盘跌停封板，市价/竞价卖单无法成交", remaining_qty=req_qty)

    def _fill(reason: str) -> dict[str, Any]:
        return _book_result("FILLED", "FILLED", reason, filled_qty=req_qty, remaining_qty=0,
                            filled_price=op, slippage_bps=0.0, levels_consumed=[{"price": op, "qty": req_qty, "level_price": op}])

    if otype in ("market", "auction"):
        return _fill("open_auction_fill")
    lp_raw = _safe_float(limit_price)
    if lp_raw is None or lp_raw <= 0:
        return _book_result("REJECTED", "INVALID_PRICE", "限价单必须指定正委托价", remaining_qty=req_qty)
    lp = round_price(lp_raw, ts_code)
    if side_u == "BUY":
        return _fill("open_auction_limit_buy") if lp >= op - _EPS else _book_result("PENDING", "AUCTION_NOT_CROSSED", f"开盘价 {op} 高于买限价 {lp}，转入连续竞价排队", remaining_qty=req_qty)
    return _fill("open_auction_limit_sell") if lp <= op + _EPS else _book_result("PENDING", "AUCTION_NOT_CROSSED", f"开盘价 {op} 低于卖限价 {lp}，转入连续竞价排队", remaining_qty=req_qty)
