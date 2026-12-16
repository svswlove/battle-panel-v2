# -*- coding: utf-8 -*-
"""app/shared/ashare_matching.py · A 股撮合与交易规则唯一权威纯 Python 内核。

职责：
  为 `sim` 与 `paper` 提供单一真源的 A 股证券代码规范、最小变动价位、涨跌停、
  统一费用（含 ETF 免印花税）、北京时间交易时段与集合竞价状态机、2% 连续竞价价格笼子、
  五档盘口归一化与逐档 VWAP 部分成交撮合器、历史 Bar 确定性撮合与 09:25 开盘集合竞价撮合。

硬约束：
  纯 Python stdlib（仅 datetime / decimal / math / typing），零文件 IO、零 DB/HTTP、
  零 `app.core.*` 或 `app.plugins.*` import。
"""
from __future__ import annotations

import datetime as _dt
import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable

__all__ = [
    # 1. 证券代码、最小变动价位与涨跌停
    "ETF_PREFIXES",
    "CHINEXT_STAR_PREFIXES",
    "BJ_PREFIXES",
    "normalize_ts_code",
    "is_etf",
    "price_decimals",
    "tick_size",
    "round_price",
    "price_limit_ratio",
    "calc_limit_prices",
    # 2. 统一费用引擎
    "calc_fees",
    # 3. 北京时间交易时段与集合竞价状态机
    "TZ_SH",
    "now_beijing",
    "parse_hms_seconds",
    "parse_date8",
    "classify_session",
    "is_trading_session",
    "can_cancel_order",
    "is_bar_in_trading_session",
    # 4. 2% 连续竞价价格笼子校验
    "check_price_cage",
    # 5. 五档盘口归一化与逐档 VWAP 部分成交撮合器
    "normalize_order_book",
    "is_limit_up_sealed",
    "is_limit_down_sealed",
    "match_order_book",
    # 6. 历史 Bar 确定性撮合与 09:25 开盘集合竞价撮合
    "bar_volume_shares",
    "match_historical_bar",
    "match_open_auction",
]

# ============================================================ 1. 代码 / Tick / 涨跌停

ETF_PREFIXES: tuple[str, ...] = ("51", "56", "58", "159")
CHINEXT_STAR_PREFIXES: tuple[str, ...] = ("300", "301", "688", "689")
BJ_PREFIXES: tuple[str, ...] = ("8", "4", "920")

TZ_SH = timezone(timedelta(hours=8))

_EPS = 1e-9

_QUANT_TABLE: tuple[Decimal, ...] = (
    Decimal("1"),
    Decimal("0.1"),
    Decimal("0.01"),
    Decimal("0.001"),
    Decimal("0.0001"),
)
_SCALE_TABLE: tuple[float, ...] = (1.0, 10.0, 100.0, 1000.0, 10000.0)
_LIMIT_MULTS: dict[float, tuple[Decimal, Decimal]] = {
    0.05: (Decimal("1.05"), Decimal("0.95")),
    0.10: (Decimal("1.10"), Decimal("0.90")),
    0.20: (Decimal("1.20"), Decimal("0.80")),
    0.30: (Decimal("1.30"), Decimal("0.70")),
}

_T_0915 = 9 * 3600 + 15 * 60
_T_0920 = 9 * 3600 + 20 * 60
_T_0925 = 9 * 3600 + 25 * 60
_T_0930 = 9 * 3600 + 30 * 60
_T_1130 = 11 * 3600 + 30 * 60
_T_1300 = 13 * 3600
_T_1457 = 14 * 3600 + 57 * 60
_T_1500 = 15 * 3600

# (body, sfx, is_etf, decimals, tick_default, base_limit_ratio)
_CODE_CACHE: dict[str, tuple[str, str, bool, int, float, float]] = {}
_DATE8_CACHE: dict[str, date | None] = {}
_CACHE_MAX = 4096

_ASK_FLAT_KEYS: tuple[tuple[tuple[str, str, str], tuple[str, str, str], str], ...] = tuple(
    (
        (f"ask{i}_p", f"ask{i}", f"a{i}_p"),
        (f"ask{i}_v", f"ask{i}_vol", f"a{i}_v"),
        f"ask{i}_shares",
    )
    for i in range(1, 6)
)
_BID_FLAT_KEYS: tuple[tuple[tuple[str, str, str], tuple[str, str, str], str], ...] = tuple(
    (
        (f"bid{i}_p", f"bid{i}", f"b{i}_p"),
        (f"bid{i}_v", f"bid{i}_vol", f"b{i}_v"),
        f"bid{i}_shares",
    )
    for i in range(1, 6)
)


def _safe_float(val: Any) -> float | None:
    t = type(val)
    if t is float:
        return val if math.isfinite(val) else None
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
    cached = _CODE_CACHE.get(key)
    if cached is not None:
        return cached
    raw = key.strip().upper()
    if "." in raw:
        body, _, sfx = raw.partition(".")
        body = body.strip()
        sfx = sfx.strip()
    elif len(raw) == 8 and raw[:2] in ("SH", "SZ", "BJ") and raw[2:].isdigit():
        body, sfx = raw[2:], raw[:2]
    else:
        body, sfx = raw, ""
    etf = body.startswith(ETF_PREFIXES)
    dec = 3 if etf else 2
    tick = 0.001 if etf else 0.01
    if sfx == "BJ" or body.startswith(BJ_PREFIXES):
        ratio = 0.30
    elif body.startswith(CHINEXT_STAR_PREFIXES) or body.startswith("588"):
        ratio = 0.20
    else:
        ratio = 0.10
    res = (body, sfx, etf, dec, tick, ratio)
    if len(_CODE_CACHE) >= _CACHE_MAX:
        _CODE_CACHE.clear()
    _CODE_CACHE[key] = res
    return res


def _split_code(ts_code: str) -> tuple[str, str]:
    m = _code_meta(ts_code)
    return m[0], m[1]


def normalize_ts_code(code: str) -> str:
    """将 6 位代码、前缀代码或带后缀代码规范化为 XXXXXX.SH/.SZ/.BJ。"""
    body, sfx, _, _, _, _ = _code_meta(code)
    if sfx in ("SH", "SZ", "BJ"):
        return f"{body}.{sfx}"
    if len(body) == 6 and body.isdigit():
        if body.startswith("920"):
            return f"{body}.BJ"
        if body.startswith(("6", "5", "9")):
            return f"{body}.SH"
        if body.startswith(("0", "1", "2", "3")):
            return f"{body}.SZ"
        if body.startswith(("4", "8")):
            return f"{body}.BJ"
    return f"{body}.{sfx}" if sfx else body


def is_etf(ts_code: str) -> bool:
    """识别场内 ETF（51/56/58/159 开头 → 3 位精度、T+0 且免印花税）。"""
    return _code_meta(ts_code)[2]


def price_decimals(ts_code: str) -> int:
    """价格精度：ETF 3 位（厘），股票 2 位（分）。"""
    return _code_meta(ts_code)[3]


def tick_size(ts_code: str, *, broad_fund: bool = False) -> float:
    """最小变动价位：ETF（及 broad_fund=True 时的 5/1 开头基金）为 0.001，其余为 0.01。"""
    m = _code_meta(ts_code)
    if m[2] or (broad_fund and m[0].startswith(("5", "1"))):
        return 0.001
    return 0.01


def round_price(value: float, ts_code: str = "", *, decimals: int | None = None) -> float:
    """A 股四舍五入（Decimal.quantize ROUND_HALF_UP，避免银行家舍入误差）。"""
    dec = _code_meta(ts_code)[3] if decimals is None else int(decimals)
    v = float(value)
    if 0.0 <= v < 1e7 and 1 <= dec <= 4:
        scale = _SCALE_TABLE[dec]
        sc = v * scale
        fl = math.floor(sc)
        if abs((sc - fl) - 0.5) > 1e-7:
            return round(math.floor(sc + 0.5) / scale, dec)
    if dec <= 0:
        q = _QUANT_TABLE[0]
    elif dec <= 4:
        q = _QUANT_TABLE[dec]
    else:
        q = Decimal("0." + "0" * (dec - 1) + "1")
    return float(Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP))


def price_limit_ratio(ts_code: str, name: str = "") -> float:
    """A 股涨跌停幅度：北交所 30%，创/科/588 20%，ST/退市 5%，主板 10%。"""
    ratio = _code_meta(ts_code)[5]
    if ratio != 0.10:
        return ratio
    if name:
        uname = name.upper() if type(name) is str else str(name).upper()
        if "ST" in uname or "退" in uname:
            return 0.05
    return 0.10


def calc_limit_prices(prev_close: float, ts_code: str, name: str = "") -> tuple[float, float]:
    """按昨收与板块规则精确计算 (涨停价, 跌停价)。"""
    pc = _safe_float(prev_close)
    if pc is None or pc <= 0:
        raise ValueError("prev_close 必须大于 0")
    m = _code_meta(ts_code)
    ratio = m[5]
    if ratio == 0.10 and name:
        uname = name.upper() if type(name) is str else str(name).upper()
        if "ST" in uname or "退" in uname:
            ratio = 0.05
    dec = m[3]
    tick = m[4]
    if pc < 1e7 and 1 <= dec <= 4:
        scale = _SCALE_TABLE[dec]
        sc_u = pc * (1.0 + ratio) * scale
        sc_d = pc * (1.0 - ratio) * scale
        if (abs((sc_u - math.floor(sc_u)) - 0.5) > 1e-6
                and abs((sc_d - math.floor(sc_d)) - 0.5) > 1e-6):
            up = round(math.floor(sc_u + 0.5) / scale, dec)
            dn = round(math.floor(sc_d + 0.5) / scale, dec)
            return up, (tick if dn < tick else dn)
    up_m, dn_m = _LIMIT_MULTS[ratio]
    q = _QUANT_TABLE[dec]
    pc_d = Decimal(str(pc))
    up = float((pc_d * up_m).quantize(q, rounding=ROUND_HALF_UP))
    dn = float((pc_d * dn_m).quantize(q, rounding=ROUND_HALF_UP))
    return up, (tick if dn < tick else dn)


# ============================================================ 2. 统一费用引擎


def calc_fees(
    side: str,
    amount: float,
    ts_code: str = "",
    *,
    commission_rate: float = 0.0001,
    min_commission: float = 0.0,
    transfer_fee_rate: float = 0.00001,
    stamp_duty_rate: float = 0.0005,
) -> dict[str, float]:
    """精确核算佣金、过户费与印花税（ETF 卖出印花税恒为 0.0）。"""
    amt_raw = _safe_float(amount)
    if amt_raw is None or amt_raw <= 0.0:
        return {
            "commission": 0.0,
            "stamp_duty": 0.0,
            "transfer_fee": 0.0,
            "total": 0.0,
        }
    side_u = side if (side == "BUY" or side == "SELL") else str(side or "").strip().upper()
    c_raw = amt_raw * commission_rate
    commission = round(min_commission if c_raw < min_commission else c_raw, 2)
    transfer_fee = round(amt_raw * transfer_fee_rate, 2)
    if side_u == "SELL" and not _code_meta(ts_code)[2]:
        stamp_duty = round(amt_raw * stamp_duty_rate, 2)
    else:
        stamp_duty = 0.0
    total = round(commission + transfer_fee + stamp_duty, 2)
    return {
        "commission": commission,
        "stamp_duty": stamp_duty,
        "transfer_fee": transfer_fee,
        "total": total,
    }


# ============================================================ 3. 交易时段与集合竞价状态机


def now_beijing() -> datetime:
    """返回当前北京时间（UTC+8）。"""
    return datetime.now(TZ_SH)


def parse_hms_seconds(hms: Any) -> int | None:
    """将 'HH:MM:SS' / 'HH:MM' / 'YYYY-MM-DD HH:MM:SS' / 整数 HHMM 解析为当日秒数 [0, 86399]。"""
    t = type(hms)
    if t is str:
        n = len(hms)
        if n == 8 and hms[2] == ":" and hms[5] == ":":
            try:
                hh = int(hms[0:2])
                mm = int(hms[3:5])
                ss = int(hms[6:8])
                if 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59:
                    return hh * 3600 + mm * 60 + ss
                return None
            except ValueError:
                pass
        s = hms.strip()
        if not s:
            return None
        if " " in s:
            s = s.rsplit(" ", 1)[-1].strip()
        if "T" in s:
            s = s.rsplit("T", 1)[-1].strip()
        parts = s.split(":")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            hh = int(parts[0])
            mm = int(parts[1])
            ss = int(parts[2][:2]) if len(parts) >= 3 and parts[2][:2].isdigit() else 0
            if 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59:
                return hh * 3600 + mm * 60 + ss
            return None
        digits = "".join(ch for ch in s if ch.isdigit())
        if len(digits) == 3:
            hh, mm = int(digits[0]), int(digits[1:3])
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                return hh * 3600 + mm * 60
        elif len(digits) == 4:
            hh, mm = int(digits[:2]), int(digits[2:4])
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                return hh * 3600 + mm * 60
        elif len(digits) >= 6:
            hh, mm, ss = int(digits[:2]), int(digits[2:4]), int(digits[4:6])
            if 0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59:
                return hh * 3600 + mm * 60 + ss
        return None
    if hms is None or t is bool:
        return None
    if isinstance(hms, datetime):
        return hms.hour * 3600 + hms.minute * 60 + hms.second
    if isinstance(hms, time):
        return hms.hour * 3600 + hms.minute * 60 + hms.second
    if isinstance(hms, (int, float)):
        if not math.isfinite(float(hms)):
            return None
        iv = int(hms)
        if iv < 0:
            return None
        hh, mm = iv // 100, iv % 100
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh * 3600 + mm * 60
        return None
    return parse_hms_seconds(str(hms))


def parse_date8(trade_date: Any) -> date | None:
    """解析 YYYYMMDD / YYYY-MM-DD / date / datetime 为 date 对象。"""
    if trade_date is None:
        return None
    t = type(trade_date)
    if t is str:
        cached = _DATE8_CACHE.get(trade_date)
        if cached is not None or trade_date in _DATE8_CACHE:
            return cached
        res: date | None = None
        if len(trade_date) == 8 and trade_date.isdigit():
            try:
                res = date(int(trade_date[0:4]), int(trade_date[4:6]), int(trade_date[6:8]))
            except ValueError:
                res = None
        elif len(trade_date) == 10 and trade_date[4] == "-" and trade_date[7] == "-":
            try:
                res = date(int(trade_date[0:4]), int(trade_date[5:7]), int(trade_date[8:10]))
            except ValueError:
                res = None
        else:
            s = "".join(ch for ch in trade_date if ch.isdigit())[:8]
            if len(s) == 8:
                try:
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
        "session": session,
        "can_match_continuous": cont,
        "can_match_open_auction": open_auc,
        "can_cancel": cancel,
        "is_call_auction": call_auc,
        "reason": reason,
    }


def classify_session(
    hms: Any,
    trade_date: Any = None,
    *,
    ts_code: str = "",
    trading_day_checker: Callable[[date], bool] | None = None,
) -> dict[str, Any]:
    """A 股交易时段与集合竞价状态机（统一撤单锁与连续竞价边界）。"""
    _ = ts_code  # 预留板块差异扩展位（当前沪深北统一 09:20–09:25 与 14:57–15:00 不可撤）
    day_obj = parse_date8(trade_date)
    if day_obj is not None:
        if day_obj.weekday() >= 5:
            return _sess("WEEKEND", False, False, True, False, "非交易日（周末休市）")
        if callable(trading_day_checker):
            try:
                if not bool(trading_day_checker(day_obj)):
                    return _sess("HOLIDAY", False, False, True, False, "非交易日（节假日休市）")
            except Exception:  # noqa: BLE001 - 仅工作日日历异常 fail-open，周末已先拦截
                pass

    sec = parse_hms_seconds(hms)
    if sec is None:
        return _sess("INVALID_TIME", False, False, True, False, "缺少有效时间，禁止非交易时段成交")
    if sec < _T_0915:
        return _sess("PRE_OPEN", False, False, True, False, "盘前非交易时段（<09:15）")
    if sec < _T_0920:
        return _sess("OPEN_AUCTION_CANCELABLE", False, False, True, True, "开盘集合竞价可撤期（09:15–09:20）")
    if sec < _T_0925:
        return _sess("OPEN_AUCTION_LOCKED", False, False, False, True, "开盘集合竞价不可撤期（09:20–09:25），禁止撤单")
    if sec < _T_0930:
        return _sess("OPEN_AUCTION_SETTLED", False, True, True, True, "开盘集合竞价撮合完成/等待连续竞价（09:25–09:30）")
    if sec < _T_1130:
        return _sess("CONTINUOUS_AM", True, False, True, False, "morning_session")
    if sec < _T_1300:
        return _sess("MIDDAY_BREAK", False, False, True, False, "午间休市时段（11:30–13:00）")
    if sec < _T_1457:
        return _sess("CONTINUOUS_PM", True, False, True, False, "afternoon_session")
    if sec < _T_1500:
        return _sess("CLOSE_AUCTION_LOCKED", True, False, False, True, "收盘集合竞价不可撤期（14:57–15:00），禁止撤单")
    return _sess("POST_CLOSE", False, False, True, False, "盘后/夜间非交易时段（>=15:00）")


def is_trading_session(
    hms: Any,
    trade_date: Any = None,
    *,
    allow_call_auction: bool = False,
    trading_day_checker: Callable[[date], bool] | None = None,
) -> tuple[bool, str]:
    """A 股交易时段门禁：交易日 09:30–11:30、13:00–15:00 允许即时撮合（可选放行 09:25–09:30 开盘集合竞价）。"""
    info = classify_session(hms, trade_date, trading_day_checker=trading_day_checker)
    if info["can_match_continuous"]:
        return True, str(info["reason"])
    if allow_call_auction and info["can_match_open_auction"]:
        return True, "open_auction"
    return False, str(info["reason"])


def can_cancel_order(
    hms: Any,
    trade_date: Any = None,
    *,
    ts_code: str = "",
    trading_day_checker: Callable[[date], bool] | None = None,
) -> tuple[bool, str]:
    """判定当前时点是否允许撤单（交易日 09:20–09:25 与 14:57–15:00 锁定不可撤）。"""
    info = classify_session(
        hms,
        trade_date,
        ts_code=ts_code,
        trading_day_checker=trading_day_checker,
    )
    return bool(info["can_cancel"]), str(info["reason"])


def is_bar_in_trading_session(hm: int) -> bool:
    """判定整数 HHMM 格式分钟 Bar 是否属于 A 股交易时段。"""
    iv = int(hm)
    return (930 <= iv <= 1130) or (1300 <= iv <= 1500)


# ============================================================ 5a. 五档盘口归一化（供 4 / 5 / 6 共用）


def _parse_structured_side(
    raw_levels: list[Any],
    mult: float,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for lv in raw_levels[:5]:
        if not isinstance(lv, dict):
            continue
        px = _safe_float(lv.get("price") if "price" in lv else lv.get("p"))
        if px is None or px <= 0:
            continue
        if "vol_shares" in lv:
            vs_raw = lv.get("vol_shares")
            if vs_raw is None:
                vol_shares: int | None = None
            else:
                vs = _safe_float(vs_raw)
                if vs is None or vs <= 0:
                    continue
                vol_shares = int(round(vs))
                if vol_shares <= 0:
                    continue
        else:
            has_vol_key = any(k in lv for k in ("vol", "volume", "v"))
            if not has_vol_key:
                vol_shares = None
            else:
                v_raw = lv.get("vol") if "vol" in lv else (lv.get("volume") if "volume" in lv else lv.get("v"))
                if v_raw is None:
                    vol_shares = None
                else:
                    v = _safe_float(v_raw)
                    if v is None or v <= 0:
                        continue
                    vol_shares = int(round(v * mult))
                    if vol_shares <= 0:
                        continue
        out.append({"price": float(px), "vol_shares": vol_shares})
    return out


def _parse_flat_side(
    quote: dict[str, Any],
    flat_keys: tuple[tuple[tuple[str, str, str], tuple[str, str, str], str], ...],
    mult: float,
) -> tuple[list[dict[str, Any]], bool]:
    levels: list[dict[str, Any]] = []
    any_key_present = False
    for p_keys, v_keys, s_key in flat_keys:
        pk0, pk1, pk2 = p_keys
        vk0, vk1, vk2 = v_keys
        has_p = (pk0 in quote) or (pk1 in quote) or (pk2 in quote)
        has_v = (vk0 in quote) or (vk1 in quote) or (vk2 in quote)
        has_s = s_key in quote
        if not (has_p or has_v or has_s):
            continue
        any_key_present = True

        px_raw = quote.get(pk0)
        if px_raw is None:
            px_raw = quote.get(pk1)
            if px_raw is None:
                px_raw = quote.get(pk2)
        px = _safe_float(px_raw)
        if px is None or px <= 0:
            continue

        if has_s:
            vs_raw = quote[s_key]
            if vs_raw is None:
                vol_shares: int | None = None
            else:
                vs = _safe_float(vs_raw)
                if vs is None or vs <= 0:
                    continue
                vol_shares = int(round(vs))
                if vol_shares <= 0:
                    continue
        elif has_v:
            if vk0 in quote:
                v_raw = quote[vk0]
            elif vk1 in quote:
                v_raw = quote[vk1]
            else:
                v_raw = quote[vk2]
            if v_raw is None:
                vol_shares = None
            else:
                v = _safe_float(v_raw)
                if v is None or v <= 0:
                    continue
                vol_shares = int(round(v * mult))
                if vol_shares <= 0:
                    continue
        else:
            vol_shares = None

        levels.append({"price": px, "vol_shares": vol_shares})
    return levels, any_key_present


def normalize_order_book(
    quote: dict[str, Any],
    *,
    default_vol_unit: str = "hands",
) -> dict[str, Any]:
    """将结构化五档（asks/bids）或平铺五档（ask1_p/ask1_v..）归一化为统一股数盘口。

    单位铁律：
      - asks/bids 中的 `vol` 及平铺 `ask1_v`/`bid1_v` 均为**手（×100 股）**，
        除非 `quote.get("vol_unit") == "shares"` 或 `default_vol_unit == "shares"`
        或显式提供 `vol_shares` / `ask{i}_shares`。
      - 若某档 `vol is None`（或缺省），`vol_shares = None`（不限量，兼容极简测试夹具）。
      - 显式 `vol <= 0` 或 `price <= 0` 视为空档跳过。
    """
    q = quote if isinstance(quote, dict) else {}
    raw_unit = q.get("vol_unit")
    unit_src = raw_unit if raw_unit else default_vol_unit
    if unit_src == "hands":
        mult = 100.0
    elif unit_src == "shares":
        mult = 1.0
    else:
        mult = 1.0 if str(unit_src or "hands").strip().lower() == "shares" else 100.0

    # asks
    raw_asks = q.get("asks")
    if type(raw_asks) is list:
        asks = _parse_structured_side(raw_asks, mult)
        asks_explicit_empty = len(asks) == 0
    else:
        asks, flat_asks_present = _parse_flat_side(q, _ASK_FLAT_KEYS, mult)
        asks_explicit_empty = flat_asks_present and len(asks) == 0
    n_asks = len(asks)
    if n_asks > 1:
        for i in range(n_asks - 1):
            if asks[i]["price"] > asks[i + 1]["price"]:
                asks.sort(key=lambda lv: lv["price"])
                break

    # bids
    raw_bids = q.get("bids")
    if type(raw_bids) is list:
        bids = _parse_structured_side(raw_bids, mult)
        bids_explicit_empty = len(bids) == 0
    else:
        bids, flat_bids_present = _parse_flat_side(q, _BID_FLAT_KEYS, mult)
        bids_explicit_empty = flat_bids_present and len(bids) == 0
    n_bids = len(bids)
    if n_bids > 1:
        for i in range(n_bids - 1):
            if bids[i]["price"] < bids[i + 1]["price"]:
                bids.sort(key=lambda lv: lv["price"], reverse=True)
                break

    last = _safe_float(q.get("last"))
    if last is None or last <= 0:
        last = _safe_float(q.get("price"))
    if last is None or last <= 0:
        last = _safe_float(q.get("close"))
    last_val = float(last) if (last is not None and last > 0) else 0.0

    prev_close = _safe_float(q.get("prev_close"))
    if prev_close is None:
        prev_close = _safe_float(q.get("pre_close"))

    limit_up = _safe_float(q.get("limit_up"))
    limit_down = _safe_float(q.get("limit_down"))
    fresh = False if q.get("fresh") is False else True

    return {
        "last": last_val,
        "prev_close": prev_close,
        "limit_up": limit_up,
        "limit_down": limit_down,
        "fresh": fresh,
        "asks": asks,
        "bids": bids,
        "asks_explicit_empty": asks_explicit_empty,
        "bids_explicit_empty": bids_explicit_empty,
        "has_asks_book": bool(asks) or asks_explicit_empty,
        "has_bids_book": bool(bids) or bids_explicit_empty,
    }


def _as_book(book_or_quote: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(book_or_quote, dict):
        return normalize_order_book({})
    if "asks_explicit_empty" in book_or_quote and "bids_explicit_empty" in book_or_quote:
        return book_or_quote
    return normalize_order_book(book_or_quote)


def is_limit_up_sealed(book_or_quote: dict[str, Any]) -> bool:
    """判断涨停封板：卖盘显式为空且买盘存在或现价触及涨停。"""
    book = _as_book(book_or_quote)
    if not (book.get("asks_explicit_empty") and len(book.get("asks") or []) == 0):
        return False
    if len(book.get("bids") or []) > 0:
        return True
    lu = _safe_float(book.get("limit_up"))
    last = _safe_float(book.get("last")) or 0.0
    if lu is not None and last > 0 and last >= lu - 1e-6:
        return True
    return False


def is_limit_down_sealed(book_or_quote: dict[str, Any]) -> bool:
    """判断跌停封板：买盘显式为空且卖盘存在或现价触及跌停。"""
    book = _as_book(book_or_quote)
    if not (book.get("bids_explicit_empty") and len(book.get("bids") or []) == 0):
        return False
    if len(book.get("asks") or []) > 0:
        return True
    ld = _safe_float(book.get("limit_down"))
    last = _safe_float(book.get("last")) or 0.0
    if ld is not None and last > 0 and last <= ld + 1e-6:
        return True
    return False


# ============================================================ 4. 2% 连续竞价价格笼子校验


def check_price_cage(
    side: str,
    price: float,
    *,
    quote: dict[str, Any] | None = None,
    ref_price: float | None = None,
    ts_code: str = "",
    strict: bool = True,
    is_call_auction: bool = False,
) -> tuple[bool, str]:
    """2% 连续竞价价格笼子校验（上交所 3.3.14 / 深交所 3.3.15）。

    BUY 基准价：ask1 -> bid1 -> last -> ref_price，上限 max(base * 1.02, base + 10 * tick)；
    SELL 基准价：bid1 -> ask1 -> last -> ref_price，下限 min(base * 0.98, base - 10 * tick)。
    """
    if not strict or is_call_auction:
        return True, ""
    side_u = str(side or "").strip().upper()
    if side_u not in ("BUY", "SELL"):
        return True, ""
    px = _safe_float(price)
    if px is None or px <= 0:
        return True, ""

    ask1: float | None = None
    bid1: float | None = None
    last: float | None = None
    if isinstance(quote, dict):
        book = _as_book(quote)
        if book["asks"]:
            ask1 = book["asks"][0]["price"]
        if book["bids"]:
            bid1 = book["bids"][0]["price"]
        if book["last"] > 0:
            last = book["last"]

    ref_p = _safe_float(ref_price)
    candidates = (ask1, bid1, last, ref_p) if side_u == "BUY" else (bid1, ask1, last, ref_p)
    base: float | None = None
    for c in candidates:
        if c is not None and c > 0:
            base = c
            break
    if base is None or base <= 0:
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


# ============================================================ 5b. 逐档 VWAP 部分成交撮合器


def _book_result(
    status: str,
    code: str,
    reason: str,
    *,
    filled_qty: int = 0,
    remaining_qty: int = 0,
    filled_price: float = 0.0,
    slippage_bps: float = 0.0,
    levels_consumed: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "code": code,
        "reason": reason,
        "filled_qty": filled_qty,
        "remaining_qty": remaining_qty,
        "filled_price": float(filled_price),
        "slippage_bps": round(float(slippage_bps), 2),
        "levels_consumed": levels_consumed if levels_consumed is not None else [],
    }


def match_order_book(
    side: str,
    qty: int,
    *,
    order_type: str = "limit",
    limit_price: float | None = None,
    quote: dict[str, Any] | None = None,
    ts_code: str = "",
    slippage_bps: float = 0.0,
    limit_up: float | None = None,
    limit_down: float | None = None,
    allow_stale: bool = False,
    allow_odd_lot: bool = False,
    strict_price_cage: bool = True,
    is_call_auction: bool = False,
    pending_mode: bool = False,
) -> dict[str, Any]:
    """五档盘口逐档吃单与精确 VWAP 部分成交撮合器。"""
    side_u = side if (side == "BUY" or side == "SELL") else str(side or "").strip().upper()
    req_qty = int(qty or 0)
    if side_u != "BUY" and side_u != "SELL":
        return _book_result("REJECTED", "INVALID_SIDE", f"非法买卖方向: {side!r}", remaining_qty=max(0, req_qty))
    if req_qty <= 0:
        return _book_result("REJECTED", "INVALID_QTY", "委托股数必须大于 0", remaining_qty=0)

    otype = order_type if (order_type == "limit" or order_type == "market" or order_type == "auction") else str(order_type or "limit").strip().lower()
    if otype != "limit" and otype != "market" and otype != "auction":
        return _book_result("REJECTED", "INVALID_ORDER_TYPE", f"非法委托方式: {order_type!r}", remaining_qty=req_qty)

    lp: float | None = None
    if otype == "limit":
        lp_raw = _safe_float(limit_price)
        if lp_raw is None or lp_raw <= 0:
            return _book_result("REJECTED", "INVALID_PRICE", "限价单必须指定正委托价", remaining_qty=req_qty)
        lp = round_price(lp_raw, ts_code)

    if not isinstance(quote, dict):
        if otype == "limit" and pending_mode:
            return _book_result("PENDING", "NO_QUOTE", "缺少实时盘口，继续挂单等待", remaining_qty=req_qty)
        return _book_result("REJECTED", "NO_QUOTE", "缺少实时盘口行情", remaining_qty=req_qty)

    book = _as_book(quote)
    lu = _safe_float(limit_up) if limit_up is not None else book["limit_up"]
    ld = _safe_float(limit_down) if limit_down is not None else book["limit_down"]
    if lu != book["limit_up"] or ld != book["limit_down"]:
        book = dict(book)
        book["limit_up"] = lu
        book["limit_down"] = ld

    # 1. fresh=False 拦截
    if not allow_stale and book["fresh"] is False:
        if otype == "limit":
            return _book_result("PENDING", "QUOTE_STALE", "当前行情非实时盘口，限价委托挂单等待实时盘口", remaining_qty=req_qty)
        return _book_result("REJECTED", "QUOTE_STALE", "当前行情非实时盘口，禁止市价单成交", remaining_qty=req_qty)

    # 2. 涨跌停封板拦截
    if side_u == "BUY" and is_limit_up_sealed(book):
        if pending_mode:
            return _book_result("PENDING", "LIMIT_UP_SEALED", "涨停封板无卖盘，买单排队等待", remaining_qty=req_qty)
        return _book_result("REJECTED", "LIMIT_UP_SEALED", "涨停封板无卖盘，禁止买入", remaining_qty=req_qty)
    if side_u == "SELL" and is_limit_down_sealed(book):
        if pending_mode:
            return _book_result("PENDING", "LIMIT_DOWN_SEALED", "跌停封板无买盘，卖单排队等待", remaining_qty=req_qty)
        return _book_result("REJECTED", "LIMIT_DOWN_SEALED", "跌停封板无买盘，无法卖出", remaining_qty=req_qty)

    # 3. 2% 连续竞价价格笼子校验
    if otype == "limit" and not pending_mode and strict_price_cage and not is_call_auction and lp is not None:
        cage_ok, cage_reason = check_price_cage(
            side_u,
            lp,
            quote=book,
            ts_code=ts_code,
            strict=True,
            is_call_auction=False,
        )
        if not cage_ok:
            return _book_result("REJECTED", "PRICE_CAGE_VIOLATION", cage_reason, remaining_qty=req_qty)

    # 4. 逐档吃单
    if side_u == "BUY":
        levels = book["asks"]
        has_book = book["has_asks_book"]
    else:
        levels = book["bids"]
        has_book = book["has_bids_book"]

    if not levels:
        if has_book:
            if otype == "limit" or pending_mode:
                return _book_result("PENDING", "NO_LIQUIDITY", "对手盘口无可用档位，继续挂单", remaining_qty=req_qty)
            return _book_result("REJECTED", "NO_LIQUIDITY", "对手盘口无可用档位", remaining_qty=req_qty)
        last = book["last"]
        if last <= 0:
            return _book_result("REJECTED", "NO_PRICE", "盘口与最新价均缺失，无法撮合", remaining_qty=req_qty)
        levels = [{"price": last, "vol_shares": None}]

    dec = _code_meta(ts_code)[3]
    slip_val = float(slippage_bps) if slippage_bps and slippage_bps > 0 else 0.0
    slip_mult = (1.0 + slip_val / 10000.0) if side_u == "BUY" else (1.0 - slip_val / 10000.0)
    lu_r = round_price(lu, decimals=dec) if (slip_val > 0 and lu is not None) else None
    ld_r = round_price(ld, decimals=dec) if (slip_val > 0 and ld is not None) else None

    filled_qty = 0
    notional = 0.0
    consumed: list[dict[str, Any]] = []

    for lv in levels:
        rem = req_qty - filled_qty
        if rem <= 0:
            break
        lv_px = lv["price"]
        if otype == "limit" and lp is not None:
            if side_u == "BUY" and lv_px > lp + _EPS:
                break
            if side_u == "SELL" and lv_px < lp - _EPS:
                break

        avail = lv["vol_shares"]
        if avail is None:
            take = rem
        else:
            avail_i = int(avail)
            if avail_i <= 0:
                continue
            if allow_odd_lot:
                take = rem if rem < avail_i else avail_i
            else:
                avail_lots = (avail_i // 100) * 100
                if avail_lots <= 0:
                    continue
                take = rem if rem < avail_lots else avail_lots
            if take <= 0:
                continue

        if slip_val > 0:
            eff_px = round_price(lv_px * slip_mult, decimals=dec)
            if side_u == "BUY":
                if lu_r is not None and eff_px > lu_r:
                    eff_px = lu_r
                if otype == "limit" and lp is not None and eff_px > lp:
                    eff_px = lp
            else:
                if ld_r is not None and eff_px < ld_r:
                    eff_px = ld_r
                if otype == "limit" and lp is not None and eff_px < lp:
                    eff_px = lp
        else:
            eff_px = round_price(lv_px, decimals=dec)

        filled_qty += take
        notional += take * eff_px
        consumed.append({
            "price": eff_px,
            "qty": take,
            "level_price": lv_px,
        })

    if filled_qty <= 0:
        if otype == "limit" or pending_mode:
            return _book_result("PENDING", "LIMIT_NOT_CROSSED", "委托价未触及对手盘口或可用整手量不足，继续挂单", remaining_qty=req_qty)
        return _book_result("REJECTED", "NO_LIQUIDITY", "对手盘口可用流动性不足一手，市价单拒单", remaining_qty=req_qty)

    vwap = round_price(notional / filled_qty, decimals=dec)
    ref_lv_px = float(levels[0]["price"])
    if ref_lv_px > 0:
        realized_bps = (((vwap - ref_lv_px) if side_u == "BUY" else (ref_lv_px - vwap)) / ref_lv_px) * 10000.0
    else:
        realized_bps = 0.0

    remaining = req_qty - filled_qty
    status = "FILLED" if remaining == 0 else "PARTIAL"
    return _book_result(
        status, status, f"order_book_{otype}_{side_u.lower()}",
        filled_qty=filled_qty, remaining_qty=remaining,
        filled_price=vwap, slippage_bps=realized_bps, levels_consumed=consumed,
    )


# ============================================================ 6. 历史 Bar 撮合与开盘集合竞价


def bar_volume_shares(
    bar: dict[str, Any],
    *,
    default_volume_unit: str = "shares",
) -> tuple[float, bool]:
    """解析 K 线成交量（股）及是否显式提供成交量字段。

    优先级：volume_shares（股）→ vol_lots（手×100）→ volume / vol（按 default_volume_unit 解释）。
    若任一字段显式存在且 <= 0，返回 (0.0, True) 用于停牌/零量拦截；
    若全部缺省，返回 (0.0, False) 以兼容极简测试夹具。
    """
    if not isinstance(bar, dict):
        return 0.0, False
    mult = 100.0 if str(default_volume_unit or "shares").strip().lower() == "hands" else 1.0
    seen = False
    for key, factor in (
        ("volume_shares", 1.0),
        ("vol_lots", 100.0),
        ("volume", mult),
        ("vol", mult),
    ):
        if key in bar and bar[key] is not None:
            seen = True
            v = _safe_float(bar[key])
            shares = max(0.0, (v or 0.0) * factor)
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
    if cap_lots <= 0:
        return 0
    return min(qty, cap_lots)


def match_historical_bar(
    side: str,
    qty: int,
    *,
    order_type: str = "limit",
    limit_price: float | None = None,
    bar: dict[str, Any] | None = None,
    ts_code: str = "",
    slippage_bps: float = 5.0,
    max_vol_ratio: float = 0.25,
    limit_up: float | None = None,
    limit_down: float | None = None,
    allow_odd_lot: bool = False,
    strict_limit_fill: bool = False,
    strict_price_cage: bool = False,
    is_call_auction: bool = False,
    market_price_mode: str = "close",
    default_volume_unit: str = "shares",
) -> dict[str, Any]:
    """历史 K 线 / 实时 Spot Bar 确定性撮合器。"""
    side_u = side if (side == "BUY" or side == "SELL") else str(side or "").strip().upper()
    req_qty = int(qty or 0)
    if side_u != "BUY" and side_u != "SELL":
        return _book_result("REJECTED", "INVALID_SIDE", f"非法买卖方向: {side!r}", remaining_qty=max(0, req_qty))
    if req_qty <= 0:
        return _book_result("REJECTED", "INVALID_QTY", "委托股数必须大于 0", remaining_qty=0)

    otype = order_type if (order_type == "limit" or order_type == "market" or order_type == "auction") else str(order_type or "limit").strip().lower()
    if otype != "limit" and otype != "market" and otype != "auction":
        return _book_result("REJECTED", "INVALID_ORDER_TYPE", f"非法委托方式: {order_type!r}", remaining_qty=req_qty)

    lp: float | None = None
    if otype == "limit":
        lp_raw = _safe_float(limit_price)
        if lp_raw is None or lp_raw <= 0:
            return _book_result("REJECTED", "INVALID_PRICE", "限价单必须指定正委托价", remaining_qty=req_qty)
        lp = round_price(lp_raw, ts_code)

    if not isinstance(bar, dict):
        return _book_result("REJECTED", "NO_BAR", "缺少有效历史 K 线输入", remaining_qty=req_qty)

    o = _safe_float(bar.get("raw_open") if bar.get("raw_open") is not None else bar.get("open"))
    h = _safe_float(bar.get("raw_high") if bar.get("raw_high") is not None else bar.get("high"))
    l = _safe_float(bar.get("raw_low") if bar.get("raw_low") is not None else bar.get("low"))
    c = _safe_float(bar.get("raw_close") if bar.get("raw_close") is not None else bar.get("close"))
    if c is None or c <= 0:
        c = _safe_float(bar.get("last"))
    if o is None or o <= 0:
        o = c
    if h is None or h <= 0:
        h = max(o or 0.0, c or 0.0)
    if l is None or l <= 0:
        l = min(o or 0.0, c or 0.0)
    if min(o or 0.0, h or 0.0, l or 0.0, c or 0.0) <= 0:
        return _book_result("REJECTED", "INVALID_BAR", "无效 K 线 OHLC", remaining_qty=req_qty)
    assert o is not None and h is not None and l is not None and c is not None

    lu = _safe_float(limit_up) if limit_up is not None else _safe_float(bar.get("limit_up"))
    ld = _safe_float(limit_down) if limit_down is not None else _safe_float(bar.get("limit_down"))
    is_spot = bool(bar.get("is_spot", False))

    # 1. 显式零量拦截（停牌 / 无成交）
    bar_shares, vol_explicit = bar_volume_shares(bar, default_volume_unit=default_volume_unit)
    if vol_explicit and bar_shares <= 0:
        if otype in ("market", "auction"):
            return _book_result("REJECTED", "SUSPENDED_ZERO_VOLUME", "当前 K 线成交量为 0（停牌/无成交），市价单拒单", remaining_qty=req_qty)
        return _book_result("PENDING", "SUSPENDED_ZERO_VOLUME", "当前 K 线成交量为 0（停牌/无成交），限价单挂单等待", remaining_qty=req_qty)

    tick = tick_size(ts_code)
    eps = tick * 0.5

    # 2. 涨跌停封板 / 一字板拦截 + spot 可选价格笼子
    if is_spot:
        if side_u == "BUY" and (bool(bar.get("sealed_up", False)) or is_limit_up_sealed(bar)):
            return _book_result("REJECTED", "ONE_WORD_LIMIT_UP", f"涨停封板 ({lu or c}) 禁止买入", remaining_qty=req_qty)
        if side_u == "SELL" and (bool(bar.get("sealed_down", False)) or is_limit_down_sealed(bar)):
            return _book_result("REJECTED", "ONE_WORD_LIMIT_DOWN", f"跌停封板 ({ld or c}) 无法卖出", remaining_qty=req_qty)
        if otype == "limit" and strict_price_cage and not is_call_auction and lp is not None:
            cage_ok, cage_reason = check_price_cage(side_u, lp, quote=bar, ref_price=c, ts_code=ts_code, strict=True, is_call_auction=False)
            if not cage_ok:
                return _book_result("REJECTED", "PRICE_CAGE_VIOLATION", cage_reason, remaining_qty=req_qty)
    else:
        flat_bar = abs(o - h) <= eps and abs(h - l) <= eps and abs(l - c) <= eps
        if side_u == "BUY" and lu is not None and flat_bar and c >= lu - eps:
            return _book_result("REJECTED", "ONE_WORD_LIMIT_UP", f"一字涨停板 ({lu}) 严格拒单", remaining_qty=req_qty)
        if side_u == "SELL" and ld is not None and flat_bar and c <= ld + eps:
            return _book_result("REJECTED", "ONE_WORD_LIMIT_DOWN", f"一字跌停板 ({ld}) 严格拒单", remaining_qty=req_qty)
        if side_u == "BUY" and lu is not None and l >= lu - eps:
            return _book_result("PENDING", "LIMIT_UP_SEALED_QUEUE", f"整根 Bar 封死涨停 ({lu})，排队等待开板", remaining_qty=req_qty)
        if side_u == "SELL" and ld is not None and h <= ld + eps:
            return _book_result("PENDING", "LIMIT_DOWN_SEALED_QUEUE", f"整根 Bar 封死跌停 ({ld})，排队等待撬板", remaining_qty=req_qty)

    # 3. 成交价计算与限价触达判定
    slip_val = max(0.0, float(slippage_bps or 0.0))
    if otype == "auction":
        base_px = o
        used_slip = 0.0
        reason = "bar_open_auction"
    elif otype == "market":
        use_open = str(market_price_mode or "close").strip().lower() == "open"
        base = o if use_open else c
        base_px = base * (1.0 + slip_val / 10000.0) if side_u == "BUY" else base * (1.0 - slip_val / 10000.0)
        if lu is not None:
            base_px = min(lu, base_px)
        if ld is not None:
            base_px = max(ld, base_px)
        used_slip = slip_val
        reason = "bar_market_open" if use_open else "bar_market_close"
    else:
        assert lp is not None
        if side_u == "BUY":
            if not is_spot and strict_limit_fill:
                crossed = (l < lp - _EPS) or (o <= lp + _EPS)
            else:
                crossed = l <= lp + _EPS
            if not crossed:
                return _book_result(
                    "PENDING",
                    "LIMIT_NOT_CROSSED",
                    f"Bar 最低价 {l} 未触及买限价 {lp}",
                    remaining_qty=req_qty,
                )
            base = min(lp, o) if o <= lp else lp
            base_px = min(lp, base * (1.0 + slip_val / 10000.0))
            if lu is not None:
                base_px = min(lu, base_px)
            used_slip = slip_val if base_px > base else 0.0
            reason = "bar_limit_buy"
        else:
            if not is_spot and strict_limit_fill:
                crossed = (h > lp + _EPS) or (o >= lp - _EPS)
            else:
                crossed = h >= lp - _EPS
            if not crossed:
                return _book_result(
                    "PENDING",
                    "LIMIT_NOT_CROSSED",
                    f"Bar 最高价 {h} 未触及卖限价 {lp}",
                    remaining_qty=req_qty,
                )
            base = max(lp, o) if o >= lp else lp
            base_px = max(lp, base * (1.0 - slip_val / 10000.0))
            if ld is not None:
                base_px = max(ld, base_px)
            used_slip = slip_val if base_px < base else 0.0
            reason = "bar_limit_sell"

    # 4. 成交量占比上限（FILLED / PARTIAL / PENDING(VOLUME_CAP_ZERO)）
    fill_qty = _vol_cap_qty(req_qty, bar_shares, float(max_vol_ratio or 0.0), allow_odd=allow_odd_lot)
    if fill_qty <= 0:
        return _book_result(
            "PENDING",
            "VOLUME_CAP_ZERO",
            "单 Bar 流动性占比上限不足一手，挂单等待",
            remaining_qty=req_qty,
        )

    px = round_price(base_px, ts_code)
    remaining = req_qty - fill_qty
    status = "FILLED" if remaining == 0 else "PARTIAL"
    return _book_result(
        status,
        status,
        reason,
        filled_qty=fill_qty,
        remaining_qty=remaining,
        filled_price=px,
        slippage_bps=used_slip,
        levels_consumed=[{"price": px, "qty": fill_qty, "level_price": px}],
    )


def match_open_auction(
    side: str,
    qty: int,
    *,
    order_type: str = "limit",
    limit_price: float | None = None,
    open_price: float = 0.0,
    ts_code: str = "",
    limit_up: float | None = None,
    limit_down: float | None = None,
    sealed_up: bool = False,
    sealed_down: bool = False,
) -> dict[str, Any]:
    """按 09:25 开盘集合竞价成交价撮合盘前挂单。"""
    side_u = side if (side == "BUY" or side == "SELL") else str(side or "").strip().upper()
    req_qty = int(qty or 0)
    if side_u != "BUY" and side_u != "SELL":
        return _book_result("REJECTED", "INVALID_SIDE", f"非法买卖方向: {side!r}", remaining_qty=max(0, req_qty))
    if req_qty <= 0:
        return _book_result("REJECTED", "INVALID_QTY", "委托股数必须大于 0", remaining_qty=0)

    otype = order_type if (order_type == "limit" or order_type == "market" or order_type == "auction") else str(order_type or "limit").strip().lower()
    if otype != "limit" and otype != "market" and otype != "auction":
        return _book_result("REJECTED", "INVALID_ORDER_TYPE", f"非法委托方式: {order_type!r}", remaining_qty=req_qty)

    op_raw = _safe_float(open_price)
    if op_raw is None or op_raw <= 0:
        return _book_result("REJECTED", "NO_OPEN_PRICE", "缺少有效 09:25 开盘集合竞价成交价", remaining_qty=req_qty)
    op = round_price(op_raw, ts_code)
    if limit_up is not None:
        op = min(op, round_price(float(limit_up), ts_code))
    if limit_down is not None:
        op = max(op, round_price(float(limit_down), ts_code))

    if side_u == "BUY" and sealed_up:
        if otype == "limit":
            return _book_result("PENDING", "LIMIT_UP_SEALED", "开盘涨停封板，买单未成交转入连续竞价排队", remaining_qty=req_qty)
        return _book_result("REJECTED", "LIMIT_UP_SEALED", "开盘涨停封板，市价/竞价买单无法成交", remaining_qty=req_qty)
    if side_u == "SELL" and sealed_down:
        if otype == "limit":
            return _book_result("PENDING", "LIMIT_DOWN_SEALED", "开盘跌停封板，卖单未成交转入连续竞价排队", remaining_qty=req_qty)
        return _book_result("REJECTED", "LIMIT_DOWN_SEALED", "开盘跌停封板，市价/竞价卖单无法成交", remaining_qty=req_qty)

    if otype in ("market", "auction"):
        return _book_result(
            "FILLED", "FILLED", "open_auction_fill",
            filled_qty=req_qty, remaining_qty=0, filled_price=op, slippage_bps=0.0,
            levels_consumed=[{"price": op, "qty": req_qty, "level_price": op}],
        )

    lp_raw = _safe_float(limit_price)
    if lp_raw is None or lp_raw <= 0:
        return _book_result("REJECTED", "INVALID_PRICE", "限价单必须指定正委托价", remaining_qty=req_qty)
    lp = round_price(lp_raw, ts_code)

    if side_u == "BUY":
        if lp >= op - _EPS:
            return _book_result(
                "FILLED", "FILLED", "open_auction_limit_buy",
                filled_qty=req_qty, remaining_qty=0, filled_price=op, slippage_bps=0.0,
                levels_consumed=[{"price": op, "qty": req_qty, "level_price": op}],
            )
        return _book_result("PENDING", "AUCTION_NOT_CROSSED", f"开盘价 {op} 高于买限价 {lp}，转入连续竞价排队", remaining_qty=req_qty)

    if lp <= op + _EPS:
        return _book_result(
            "FILLED", "FILLED", "open_auction_limit_sell",
            filled_qty=req_qty, remaining_qty=0, filled_price=op, slippage_bps=0.0,
            levels_consumed=[{"price": op, "qty": req_qty, "level_price": op}],
        )
    return _book_result("PENDING", "AUCTION_NOT_CROSSED", f"开盘价 {op} 低于卖限价 {lp}，转入连续竞价排队", remaining_qty=req_qty)
