# -*- coding: utf-8 -*-
"""独立扩展行情门面（eltdx.MacExClient，端口 7727，与 A 股 7709 完全隔离）。

用于美日韩国际指数 / 港股指数 / 外盘 K 线、分时与报价查询：
- 独立线程锁 `_EX_LOCK`，绝不触碰 `app/core/quotes.py` 的 A 股 `_CLIENT` / `_LOCK`；
- 独立连接 `MAC_EX_HOSTS`（7727 端口），与 A 股 7709 物理隔离、零通道竞争；
- 短连接 `with MacExClient(timeout=timeout)` + 分业务短 TTL 内存缓存 + 全量异常兜底，
  永不向外抛异常。
"""
from __future__ import annotations

import logging
import math
import sys
import threading
import time
from datetime import date as dt_date
from datetime import datetime as dt_datetime
from datetime import time as dt_time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

from .paths import WS

logger = logging.getLogger(__name__)

ELTDX_DIR = WS / "envs" / "qmt312"
DEFAULT_INTL_MARKET = 12  # ExMarket.INTL_INDEX
HK_INDEX_MARKET = 27  # ExMarket.HK_INDEX
DEFAULT_INTL_CODES: tuple[str, ...] = ("A_DJI", "A_SPX", "A_IXIC", "NK0Y", "C_NQJP", "D_NQKR")
DEFAULT_EX_TIMEOUT_S = 4.0
DEFAULT_EX_KLINE_TIMEOUT_S = 5.0

EX_KLINE_TTL_S = 30.0
EX_INTRADAY_TTL_S = 15.0
EX_QUOTE_TTL_S = 15.0
_EX_KLINE_PAGE_MAX = 700
_EX_CACHE_MAX_ITEMS = 256

_EX_LOCK = threading.Lock()
_EX_CACHE_LOCK = threading.Lock()

# (cache_ns, market, primary_ex_code, fallbacks, ...) -> (monotonic_ts, payload)
_KLINE_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_INTRADAY_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_QUOTE_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
# (cache_ns, market, ex_code) -> "YYYYMMDD"（由日线查询顺带记录，辅助分时/报价补全日期）
_LATEST_DAY_MEMO: Dict[Tuple[Any, int, str], str] = {}


def _spec(
    code: str,
    market: int,
    ex_code: str,
    name: str,
    *,
    fallbacks: Tuple[str, ...] = (),
    decimals: int = 2,
) -> Dict[str, Any]:
    return {
        "code": code,
        "market": int(market),
        "ex_code": ex_code,
        "fallbacks": tuple(fallbacks),
        "name": name,
        "decimals": int(decimals),
    }


GLOBAL_INDEX_SPECS: Dict[str, Dict[str, Any]] = {
    # 美日韩 Hero 规范代码（与前端/Yahoo 符号一致）
    "^IXIC": _spec("^IXIC", DEFAULT_INTL_MARKET, "A_IXIC", "纳斯达克"),
    "^GSPC": _spec("^GSPC", DEFAULT_INTL_MARKET, "A_SPX", "标普500"),
    "^DJI": _spec("^DJI", DEFAULT_INTL_MARKET, "A_DJI", "道琼斯"),
    "^N225": _spec("^N225", DEFAULT_INTL_MARKET, "NK0Y", "日经225", fallbacks=("C_NQJP",)),
    "^KS11": _spec("^KS11", DEFAULT_INTL_MARKET, "D_NQKR", "韩国KOSPI"),
    "NQ=F": _spec("NQ=F", DEFAULT_INTL_MARKET, "A_NDX", "纳指期货"),
    "^HSI": _spec("^HSI", HK_INDEX_MARKET, "HSI", "恒生指数"),
    # 直接传 eltdx 扩展代码兼容
    "A_IXIC": _spec("A_IXIC", DEFAULT_INTL_MARKET, "A_IXIC", "纳斯达克"),
    "A_SPX": _spec("A_SPX", DEFAULT_INTL_MARKET, "A_SPX", "标普500"),
    "A_DJI": _spec("A_DJI", DEFAULT_INTL_MARKET, "A_DJI", "道琼斯"),
    "A_NDX": _spec("A_NDX", DEFAULT_INTL_MARKET, "A_NDX", "纳斯达克100"),
    "NK0Y": _spec("NK0Y", DEFAULT_INTL_MARKET, "NK0Y", "日经225期指", fallbacks=("C_NQJP",)),
    "C_NQJP": _spec("C_NQJP", DEFAULT_INTL_MARKET, "C_NQJP", "纳斯达克日本"),
    "D_NQKR": _spec("D_NQKR", DEFAULT_INTL_MARKET, "D_NQKR", "纳斯达克韩国"),
    "A_SOX": _spec("A_SOX", DEFAULT_INTL_MARKET, "A_SOX", "费城半导体"),
    "A_HXC": _spec("A_HXC", DEFAULT_INTL_MARKET, "A_HXC", "金龙中国指数"),
    "CNY0": _spec("CNY0", DEFAULT_INTL_MARKET, "CNY0", "富时A50期指"),
    "HSI": _spec("HSI", HK_INDEX_MARKET, "HSI", "恒生指数"),
}

_PERIOD_ALIASES: Dict[str, str] = {
    "d": "d",
    "day": "d",
    "1d": "d",
    "daily": "d",
    "w": "w",
    "week": "w",
    "1w": "w",
    "weekly": "w",
    "m60": "m60",
    "60m": "m60",
    "60": "m60",
    "m30": "m30",
    "30m": "m30",
    "30": "m30",
    "m15": "m15",
    "15m": "m15",
    "15": "m15",
    "m5": "m5",
    "5m": "m5",
    "5": "m5",
    "m1": "m1",
    "1m": "m1",
    "1": "m1",
}

_PERIOD_ENUM_NAMES: Dict[str, Tuple[str, int]] = {
    "d": ("DAILY", 4),
    "w": ("WEEKLY", 5),
    "m60": ("MIN_60", 3),
    "m30": ("MIN_30", 2),
    "m15": ("MIN_15", 1),
    "m5": ("MIN_5", 0),
    "m1": ("MIN_1", 7),
}


def resolve_global_index(code: str) -> Optional[Dict[str, Any]]:
    """纯函数：将外盘指数/期货代码归一为标准规格字典；未命中返回 ``None``。

    支持大小写不敏感与 URL 编码还原（如 ``%5EIXIC`` → ``^IXIC``，``NQ%3DF`` → ``NQ=F``）。
    """
    if code is None:
        return None
    raw = str(code).strip()
    if not raw:
        return None
    decoded = unquote(raw).strip().upper()
    spec = GLOBAL_INDEX_SPECS.get(decoded)
    if spec is None:
        return None
    return {
        "code": spec["code"],
        "market": int(spec["market"]),
        "ex_code": spec["ex_code"],
        "fallbacks": tuple(spec["fallbacks"]),
        "name": spec["name"],
        "decimals": int(spec["decimals"]),
    }


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _pos_float(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f <= 0.0:
        return None
    return f


def _nonneg_float(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(f) or f < 0.0:
        return 0.0
    return f


def _fmt_hhmm(t: Any) -> str:
    if isinstance(t, dt_datetime):
        return f"{t.hour:02d}:{t.minute:02d}"
    if isinstance(t, dt_time):
        return f"{t.hour:02d}:{t.minute:02d}"
    s = str(t or "").strip()
    if len(s) >= 5 and s[2] == ":":
        return s[:5]
    return ""


def _parse_query_date(value: Any) -> Tuple[bool, Optional[dt_date]]:
    """解析 query_date 参数。返回 ``(valid, date_or_none)``。"""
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
        y, m, d = int(digits[:4]), int(digits[4:6]), int(digits[6:8])
        return True, dt_date(y, m, d)
    except ValueError:
        return False, None


def _fmt_date8(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dt_datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, dt_date):
        return value.strftime("%Y%m%d")
    s = str(value).strip()
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 8:
        return digits[:8]
    return ""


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
    # 兼容 "YYYY-MM-DD HH:MM:SS" / "YYYYMMDD HH:MM" / ISO 格式
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y%m%d %H:%M:%S", "%Y%m%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt_datetime.strptime(s[:19], fmt).strftime("%Y%m%d %H:%M")
        except ValueError:
            continue
    return ""


def _normalize_period(period: Any) -> Optional[str]:
    key = str(period or "").strip().lower()
    return _PERIOD_ALIASES.get(key)


def _resolve_ex_period(canonical_period: str) -> Any:
    enum_name, fallback_int = _PERIOD_ENUM_NAMES[canonical_period]
    try:
        if str(ELTDX_DIR) not in sys.path:
            sys.path.append(str(ELTDX_DIR))
        from eltdx.mac.enums import Period  # noqa: PLC0415

        return getattr(Period, enum_name)
    except Exception:  # noqa: BLE001
        return fallback_int


def _cache_ns(client_factory: Optional[Callable[[float], Any]]) -> Any:
    if client_factory is None:
        return "live"
    try:
        hash(client_factory)
        return ("factory", client_factory)
    except TypeError:
        return ("factory_id", id(client_factory))


def _cache_get(
    store: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]],
    key: Tuple[Any, ...],
    ttl: float,
) -> Optional[Dict[str, Any]]:
    now = time.monotonic()
    with _EX_CACHE_LOCK:
        hit = store.get(key)
        if hit is not None and (now - hit[0]) < ttl:
            return hit[1]
    return None


def _cache_put(
    store: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]],
    key: Tuple[Any, ...],
    value: Dict[str, Any],
) -> None:
    now = time.monotonic()
    with _EX_CACHE_LOCK:
        store[key] = (now, value)
        if len(store) > _EX_CACHE_MAX_ITEMS:
            oldest = min(store, key=lambda k: store[k][0])
            store.pop(oldest, None)


def _remember_latest_day(ns: Any, market: int, ex_code: str, day8: str) -> None:
    if len(day8) == 8 and day8.isdigit():
        with _EX_CACHE_LOCK:
            _LATEST_DAY_MEMO[(ns, int(market), ex_code)] = day8


def _get_latest_day(ns: Any, market: int, ex_code: str) -> str:
    with _EX_CACHE_LOCK:
        return _LATEST_DAY_MEMO.get((ns, int(market), ex_code), "")


def reset_ex_cache() -> None:
    """测试/重置用：清空全部扩展行情内存 TTL 缓存。"""
    with _EX_CACHE_LOCK:
        _KLINE_CACHE.clear()
        _INTRADAY_CACHE.clear()
        _QUOTE_CACHE.clear()
        _LATEST_DAY_MEMO.clear()


def _default_mac_ex_client(timeout: float) -> Any:
    if str(ELTDX_DIR) not in sys.path:
        sys.path.append(str(ELTDX_DIR))
    from eltdx import MacExClient  # noqa: PLC0415

    return MacExClient(timeout=float(timeout))


def _is_valid_day_chronology(bars: List[Dict[str, Any]]) -> bool:
    """判断同一交易日内的分钟 K 线是否已按真实交易时序排列（含最多一次跨午夜回绕）。"""
    wraps = 0
    for i in range(1, len(bars)):
        prev_hm = bars[i - 1]["t"][9:14]
        curr_hm = bars[i]["t"][9:14]
        if curr_hm > prev_hm:
            continue
        if prev_hm >= "18:00" and curr_hm < "12:00" and wraps == 0:
            wraps += 1
            continue
        return False
    return True


def _normalize_bars(raw_bars: Sequence[Any], *, intraday: bool) -> List[Dict[str, Any]]:
    if not intraday:
        by_t: Dict[str, Dict[str, Any]] = {}
        for b in raw_bars or ():
            t_raw = _attr(b, "datetime")
            if t_raw is None:
                t_raw = _attr(b, "time")
            t_str = _fmt_bar_time(t_raw, intraday=False)
            if not t_str:
                continue
            o = _pos_float(_attr(b, "open", _attr(b, "o")))
            h = _pos_float(_attr(b, "high", _attr(b, "h")))
            lo = _pos_float(_attr(b, "low", _attr(b, "l")))
            c = _pos_float(_attr(b, "close", _attr(b, "c")))
            if o is None or h is None or lo is None or c is None:
                continue
            v_raw = _attr(b, "vol")
            if v_raw is None:
                v_raw = _attr(b, "volume")
            if v_raw is None:
                v_raw = _attr(b, "v")
            by_t[t_str] = {
                "t": t_str,
                "o": o,
                "h": h,
                "l": lo,
                "c": c,
                "v": _nonneg_float(v_raw),
                "amount": _nonneg_float(_attr(b, "amount")),
            }
        return [by_t[k] for k in sorted(by_t)]

    # 分钟线：外盘存在跨午夜交易日（如美股 20261211 23:30 -> 20261211 00:30..05:00、
    # 日经 20261214 15:55..23:55 -> 20261214 00:55..08:10），不能对日内 HH:MM 做字典序硬排。
    # 跨日按交易日升序；同日内保留 eltdx 真实跨午夜交易时序（仅在非跨午夜乱序时回退排序）。
    by_day: Dict[str, List[Dict[str, Any]]] = {}
    day_idx: Dict[str, Dict[str, int]] = {}
    for b in raw_bars or ():
        t_raw = _attr(b, "datetime")
        if t_raw is None:
            t_raw = _attr(b, "time")
        t_str = _fmt_bar_time(t_raw, intraday=True)
        if not t_str or len(t_str) < 14:
            continue
        o = _pos_float(_attr(b, "open", _attr(b, "o")))
        h = _pos_float(_attr(b, "high", _attr(b, "h")))
        lo = _pos_float(_attr(b, "low", _attr(b, "l")))
        c = _pos_float(_attr(b, "close", _attr(b, "c")))
        if o is None or h is None or lo is None or c is None:
            continue
        v_raw = _attr(b, "vol")
        if v_raw is None:
            v_raw = _attr(b, "volume")
        if v_raw is None:
            v_raw = _attr(b, "v")
        rec = {
            "t": t_str,
            "o": o,
            "h": h,
            "l": lo,
            "c": c,
            "v": _nonneg_float(v_raw),
            "amount": _nonneg_float(_attr(b, "amount")),
        }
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
    return out


def _fetch_kline_pages(
    client: Any,
    market: int,
    ex_code: str,
    ex_period: Any,
    *,
    start: int,
    count: int,
) -> List[Any]:
    if count <= _EX_KLINE_PAGE_MAX:
        return list(
            client.goods_kline(
                int(market),
                ex_code,
                period=ex_period,
                start=int(start),
                count=int(count),
            )
            or ()
        )
    # start=0 是最新页、start=700 是更旧页；翻页拼合时逆序拼回（旧页在前、新页在后）
    pages: List[List[Any]] = []
    offset = int(start)
    remaining = int(count)
    while remaining > 0:
        take = min(_EX_KLINE_PAGE_MAX, remaining)
        chunk = list(
            client.goods_kline(
                int(market),
                ex_code,
                period=ex_period,
                start=offset,
                count=take,
            )
            or ()
        )
        if not chunk:
            break
        pages.append(chunk)
        if len(chunk) < take:
            break
        offset += take
        remaining -= take
    out: List[Any] = []
    for chunk in reversed(pages):
        out.extend(chunk)
    return out


def _clone_kline_payload(
    cached: Dict[str, Any],
    spec: Dict[str, Any],
    period: str,
) -> Dict[str, Any]:
    return {
        "ok": bool(cached.get("ok")),
        "code": spec["code"],
        "ex_code": str(cached.get("ex_code") or spec["ex_code"]),
        "name": spec["name"],
        "period": period,
        "bars": [dict(b) for b in (cached.get("bars") or ())],
    }


def global_ex_kline(
    code: str,
    *,
    period: str = "d",
    count: int = 240,
    start: int = 0,
    timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Any]:
    """通过独立 7727 扩展通道获取外盘 7 周期 K 线（30s TTL 缓存 + fallbacks 兜底）。"""
    spec = resolve_global_index(code)
    norm_p = _normalize_period(period)
    if spec is None or norm_p is None:
        return {
            "ok": False,
            "code": spec["code"] if spec else str(code or "").strip(),
            "ex_code": spec["ex_code"] if spec else "",
            "name": spec["name"] if spec else "",
            "period": norm_p or str(period or "").strip().lower(),
            "bars": [],
        }

    try:
        req_count = max(1, int(count))
        req_start = max(0, int(start))
    except (TypeError, ValueError):
        return {
            "ok": False,
            "code": spec["code"],
            "ex_code": spec["ex_code"],
            "name": spec["name"],
            "period": norm_p,
            "bars": [],
        }

    ns = _cache_ns(client_factory)
    market = int(spec["market"])
    cache_key = (ns, market, spec["ex_code"], spec["fallbacks"], norm_p, req_start, req_count)

    hit = _cache_get(_KLINE_CACHE, cache_key, EX_KLINE_TTL_S)
    if hit is not None:
        return _clone_kline_payload(hit, spec, norm_p)

    factory = client_factory or _default_mac_ex_client
    ex_period = _resolve_ex_period(norm_p)
    intraday = norm_p not in ("d", "w")
    candidates = (spec["ex_code"], *spec["fallbacks"])

    with _EX_LOCK:
        hit = _cache_get(_KLINE_CACHE, cache_key, EX_KLINE_TTL_S)
        if hit is not None:
            return _clone_kline_payload(hit, spec, norm_p)

        used_ex = spec["ex_code"]
        bars: List[Dict[str, Any]] = []
        try:
            with factory(float(timeout)) as client:
                for cand_ex in candidates:
                    try:
                        raw = _fetch_kline_pages(
                            client,
                            market,
                            cand_ex,
                            ex_period,
                            start=req_start,
                            count=req_count,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.debug(
                            "MacExClient goods_kline(%s, %s, %s) failed: %s",
                            market,
                            cand_ex,
                            norm_p,
                            exc,
                        )
                        continue
                    parsed = _normalize_bars(raw, intraday=intraday)
                    if parsed:
                        used_ex = cand_ex
                        bars = parsed
                        break
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient kline session failed: %s", exc)
            return {
                "ok": False,
                "code": spec["code"],
                "ex_code": spec["ex_code"],
                "name": spec["name"],
                "period": norm_p,
                "bars": [],
            }

        payload = {
            "ok": bool(bars),
            "ex_code": used_ex,
            "bars": bars,
        }
        if bars:
            _cache_put(_KLINE_CACHE, cache_key, payload)
            if norm_p == "d" and req_start == 0:
                _remember_latest_day(ns, market, used_ex, bars[-1]["t"][:8])

    return _clone_kline_payload(payload, spec, norm_p)


def _call_tick_chart(client: Any, market: int, ex_code: str, dt_q: Optional[dt_date]) -> Any:
    try:
        return client.goods_tick_chart(int(market), ex_code, query_date=dt_q)
    except TypeError:
        if dt_q is None:
            return client.goods_tick_chart(int(market), ex_code)
        raise


def _clone_intraday_payload(cached: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": bool(cached.get("ok")),
        "code": spec["code"],
        "ex_code": str(cached.get("ex_code") or spec["ex_code"]),
        "name": spec["name"],
        "date": str(cached.get("date") or ""),
        "prev_close": cached.get("prev_close"),
        "last_price": cached.get("last_price"),
        "slots": list(cached.get("slots") or ()),
        "points": [dict(pt) for pt in (cached.get("points") or ())],
    }


def global_ex_intraday(
    code: str,
    *,
    query_date: Optional[Any] = None,
    timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Any]:
    """通过独立 7727 扩展通道获取外盘单日/历史分时（支持跨午夜时段，15s TTL 缓存）。"""
    spec = resolve_global_index(code)
    valid_dt, dt_q = _parse_query_date(query_date)
    if spec is None or not valid_dt:
        return {
            "ok": False,
            "code": spec["code"] if spec else str(code or "").strip(),
            "ex_code": spec["ex_code"] if spec else "",
            "name": spec["name"] if spec else "",
            "date": dt_q.strftime("%Y%m%d") if dt_q else "",
            "prev_close": None,
            "last_price": None,
            "slots": [],
            "points": [],
        }

    ns = _cache_ns(client_factory)
    market = int(spec["market"])
    qdate_key = dt_q.strftime("%Y%m%d") if dt_q else "latest"
    cache_key = (ns, market, spec["ex_code"], spec["fallbacks"], qdate_key)

    hit = _cache_get(_INTRADAY_CACHE, cache_key, EX_INTRADAY_TTL_S)
    if hit is not None:
        return _clone_intraday_payload(hit, spec)

    factory = client_factory or _default_mac_ex_client
    candidates = (spec["ex_code"], *spec["fallbacks"])

    with _EX_LOCK:
        hit = _cache_get(_INTRADAY_CACHE, cache_key, EX_INTRADAY_TTL_S)
        if hit is not None:
            return _clone_intraday_payload(hit, spec)

        used_ex = spec["ex_code"]
        slots: List[str] = []
        points: List[Dict[str, Any]] = []
        prev_close: Optional[float] = None
        last_price: Optional[float] = None
        day8 = dt_q.strftime("%Y%m%d") if dt_q else ""

        try:
            with factory(float(timeout)) as client:
                for cand_ex in candidates:
                    try:
                        tc = _call_tick_chart(client, market, cand_ex, dt_q)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug(
                            "MacExClient goods_tick_chart(%s, %s, %s) failed: %s",
                            market,
                            cand_ex,
                            qdate_key,
                            exc,
                        )
                        continue
                    if tc is None:
                        continue

                    raw_charts = _attr(tc, "charts") or ()
                    cand_slots: List[str] = []
                    cand_points: List[Dict[str, Any]] = []
                    slot_idx: Dict[str, int] = {}
                    for pt in raw_charts:
                        hm = _fmt_hhmm(_attr(pt, "time"))
                        px = _pos_float(_attr(pt, "price"))
                        if px is None:
                            px = _pos_float(_attr(pt, "close"))
                        if not hm or px is None:
                            continue
                        avg_val = _pos_float(_attr(pt, "avg"))
                        vol_raw = _attr(pt, "vol")
                        if vol_raw is None:
                            vol_raw = _attr(pt, "volume")
                        vol_val = _nonneg_float(vol_raw)
                        amt_val = _nonneg_float(_attr(pt, "amount"))
                        rec = {
                            "t": hm,
                            "close": px,
                            "avg": avg_val,
                            "volume": vol_val,
                            "amount": amt_val,
                        }
                        if hm in slot_idx:
                            cand_points[slot_idx[hm]] = rec
                        else:
                            slot_idx[hm] = len(cand_points)
                            cand_slots.append(hm)
                            cand_points.append(rec)

                    if not cand_points:
                        continue

                    used_ex = cand_ex
                    slots = cand_slots
                    points = cand_points
                    prev_close = _pos_float(_attr(tc, "pre_close"))
                    last_price = _pos_float(_attr(tc, "close"))
                    if last_price is None:
                        last_price = points[-1]["close"]
                    if not day8:
                        day8 = (
                            _fmt_date8(_attr(tc, "date"))
                            or _get_latest_day(ns, market, used_ex)
                            or dt_date.today().strftime("%Y%m%d")
                        )
                    break
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient intraday session failed: %s", exc)
            return {
                "ok": False,
                "code": spec["code"],
                "ex_code": spec["ex_code"],
                "name": spec["name"],
                "date": day8,
                "prev_close": None,
                "last_price": None,
                "slots": [],
                "points": [],
            }

        payload = {
            "ok": bool(points),
            "ex_code": used_ex,
            "date": day8,
            "prev_close": prev_close,
            "last_price": last_price,
            "slots": slots,
            "points": points,
        }
        if points:
            _cache_put(_INTRADAY_CACHE, cache_key, payload)

    return _clone_intraday_payload(payload, spec)


def _iso_from_day8(day8: str) -> str:
    if len(day8) == 8 and day8.isdigit():
        return f"{day8[:4]}-{day8[4:6]}-{day8[6:8]}"
    return ""


def _clone_quote_entry(cached: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "code": spec["code"],
        "ex_code": str(cached["ex_code"]),
        "name": spec["name"],
        "price": float(cached["price"]),
        "prev_close": float(cached["prev_close"]),
        "change_pct": float(cached["change_pct"]),
        "open": cached.get("open"),
        "high": cached.get("high"),
        "low": cached.get("low"),
        "asof": str(cached["asof"]),
        "source": "eltdx:ex",
    }


def _extract_quote_from_record(q: Any) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], str]:
    if q is None:
        return None, None, None, None, None, ""
    fields = _attr(q, "fields")
    fields = fields if isinstance(fields, dict) else {}
    close = _pos_float(fields.get("close", _attr(q, "close")))
    pre_close = _pos_float(fields.get("pre_close", _attr(q, "pre_close")))
    op = _pos_float(fields.get("open", _attr(q, "open")))
    hi = _pos_float(fields.get("high", _attr(q, "high")))
    lo = _pos_float(fields.get("low", _attr(q, "low")))
    asof8 = _fmt_date8(fields.get("date", _attr(q, "date")))
    return close, pre_close, op, hi, lo, asof8


def global_ex_quote(
    codes: Sequence[str],
    *,
    timeout: float = DEFAULT_EX_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """通过独立 7727 扩展通道批量拉取外盘报价（缺字段自动用日线兜底，15s TTL 缓存）。"""
    if isinstance(codes, str):
        raw_codes: Sequence[str] = (codes,)
    else:
        raw_codes = codes or ()

    resolved_specs: List[Dict[str, Any]] = []
    seen_canonical: set[str] = set()
    for raw in raw_codes:
        sp = resolve_global_index(raw)
        if sp is None or sp["code"] in seen_canonical:
            continue
        seen_canonical.add(sp["code"])
        resolved_specs.append(sp)

    if not resolved_specs:
        return {}

    ns = _cache_ns(client_factory)
    out: Dict[str, Dict[str, Any]] = {}
    pending: List[Dict[str, Any]] = []

    for sp in resolved_specs:
        ckey = (ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"])
        hit = _cache_get(_QUOTE_CACHE, ckey, EX_QUOTE_TTL_S)
        if hit is not None:
            out[sp["code"]] = _clone_quote_entry(hit, sp)
        else:
            pending.append(sp)

    if not pending:
        return out

    factory = client_factory or _default_mac_ex_client
    daily_period = _resolve_ex_period("d")

    with _EX_LOCK:
        still_pending: List[Dict[str, Any]] = []
        for sp in pending:
            ckey = (ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"])
            hit = _cache_get(_QUOTE_CACHE, ckey, EX_QUOTE_TTL_S)
            if hit is not None:
                out[sp["code"]] = _clone_quote_entry(hit, sp)
            else:
                still_pending.append(sp)

        if not still_pending:
            return out

        try:
            with factory(float(timeout)) as client:
                # 批量拉取主代码报价（按 (market, ex_code) 去重）
                primary_pairs: List[Tuple[int, str]] = []
                seen_pairs: set[Tuple[int, str]] = set()
                for sp in still_pending:
                    pair = (int(sp["market"]), sp["ex_code"])
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        primary_pairs.append(pair)

                quote_map: Dict[Tuple[int, str], Any] = {}
                try:
                    qs = client.goods_quotes(primary_pairs) or ()
                    for q in qs:
                        qm = _attr(q, "market")
                        qc = str(_attr(q, "code") or "").strip()
                        if qc:
                            m_int = int(qm) if qm is not None else DEFAULT_INTL_MARKET
                            quote_map[(m_int, qc)] = q
                except Exception as exc:  # noqa: BLE001
                    logger.debug("MacExClient goods_quotes batch failed: %s", exc)

                # 单次会话内复用日线兜底结果，避免 ^IXIC / A_IXIC 重复拉取
                kline_memo: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}

                def _daily2(mkt: int, ex_cd: str) -> List[Dict[str, Any]]:
                    k = (mkt, ex_cd)
                    if k in kline_memo:
                        return kline_memo[k]
                    try:
                        raw_bars = client.goods_kline(mkt, ex_cd, period=daily_period, start=0, count=2)
                        parsed = _normalize_bars(raw_bars or (), intraday=False)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("MacExClient goods_kline fallback(%s, %s) failed: %s", mkt, ex_cd, exc)
                        parsed = []
                    kline_memo[k] = parsed
                    if parsed:
                        _remember_latest_day(ns, mkt, ex_cd, parsed[-1]["t"][:8])
                    return parsed

                for sp in still_pending:
                    mkt = int(sp["market"])
                    ckey = (ns, mkt, sp["ex_code"], sp["fallbacks"])
                    cached_now = _cache_get(_QUOTE_CACHE, ckey, EX_QUOTE_TTL_S)
                    if cached_now is not None:
                        out[sp["code"]] = _clone_quote_entry(cached_now, sp)
                        continue

                    candidates = (sp["ex_code"], *sp["fallbacks"])
                    entry: Optional[Dict[str, Any]] = None
                    for idx, cand_ex in enumerate(candidates):
                        q_rec = quote_map.get((mkt, cand_ex))
                        if q_rec is None and idx > 0:
                            try:
                                fb_qs = client.goods_quotes([(mkt, cand_ex)]) or ()
                                for q in fb_qs:
                                    qc = str(_attr(q, "code") or "").strip()
                                    if qc == cand_ex:
                                        q_rec = q
                                        quote_map[(mkt, cand_ex)] = q
                                        break
                            except Exception as exc:  # noqa: BLE001
                                logger.debug("MacExClient goods_quotes fallback(%s, %s) failed: %s", mkt, cand_ex, exc)

                        close, pre_close, op, hi, lo, asof8 = _extract_quote_from_record(q_rec)

                        if close is None or pre_close is None:
                            bars2 = _daily2(mkt, cand_ex)
                            if bars2:
                                last_b = bars2[-1]
                                if close is None:
                                    close = last_b["c"]
                                if op is None:
                                    op = last_b["o"]
                                if hi is None:
                                    hi = last_b["h"]
                                if lo is None:
                                    lo = last_b["l"]
                                if not asof8:
                                    asof8 = last_b["t"][:8]
                                if pre_close is None and len(bars2) >= 2:
                                    pre_close = bars2[-2]["c"]

                        if close is not None and pre_close is not None:
                            if not asof8:
                                asof8 = _get_latest_day(ns, mkt, cand_ex)
                            asof_iso = _iso_from_day8(asof8) or dt_date.today().strftime("%Y-%m-%d")
                            chg_pct = round((close - pre_close) / pre_close * 100.0, 4)
                            entry = {
                                "ex_code": cand_ex,
                                "price": close,
                                "prev_close": pre_close,
                                "change_pct": chg_pct,
                                "open": op,
                                "high": hi,
                                "low": lo,
                                "asof": asof_iso,
                            }
                            break

                    if entry is not None:
                        _cache_put(_QUOTE_CACHE, ckey, entry)
                        out[sp["code"]] = _clone_quote_entry(entry, sp)
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient quote session failed: %s", exc)

    return out


def global_ex_ticks(
    codes: Sequence[str] = DEFAULT_INTL_CODES,
    *,
    market: int = DEFAULT_INTL_MARKET,
    timeout: float = DEFAULT_EX_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """通过独立 7727 扩展行情通道批量拉取国际指数报价与分时曲线。

    返回 ``{code: {ok, code, name, pre_close, last_price, points, n_pts}}``；
    传输失败或扩展通道不可用时返回 ``{}``，绝不阻塞或影响 A 股 7709 通道。
    """
    code_list = [str(c).strip() for c in codes if str(c or "").strip()]
    if not code_list:
        return {}

    factory = client_factory or _default_mac_ex_client
    out: Dict[str, Dict[str, Any]] = {}

    with _EX_LOCK:
        try:
            with factory(float(timeout)) as client:
                quote_map: Dict[str, Any] = {}
                try:
                    qs = client.goods_quotes([(int(market), cd) for cd in code_list]) or []
                    for q in qs:
                        qcode = str(getattr(q, "code", "") or "").strip()
                        if qcode:
                            quote_map[qcode] = q
                except Exception as exc:  # noqa: BLE001
                    logger.debug("MacExClient goods_quotes failed: %s", exc)

                for cd in code_list:
                    try:
                        tc = client.goods_tick_chart(int(market), cd)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("MacExClient tick_chart(%s) failed: %s", cd, exc)
                        continue
                    if tc is None:
                        continue

                    q = quote_map.get(cd)
                    q_fields = getattr(q, "fields", None) if q is not None else None
                    q_fields = q_fields if isinstance(q_fields, dict) else {}

                    pre_close = (
                        _pos_float(getattr(tc, "pre_close", None))
                        or _pos_float(q_fields.get("pre_close"))
                    )
                    last_price = (
                        _pos_float(getattr(tc, "close", None))
                        or _pos_float(q_fields.get("close"))
                    )
                    name = str(getattr(tc, "name", "") or (getattr(q, "name", "") if q is not None else "") or cd)

                    raw_charts = getattr(tc, "charts", None) or []
                    points: List[Dict[str, Any]] = []
                    for pt in raw_charts:
                        hm = _fmt_hhmm(getattr(pt, "time", None))
                        px = _pos_float(getattr(pt, "price", None))
                        if hm and px is not None:
                            points.append({"t": hm, "price": px})

                    if last_price is None and points:
                        last_price = points[-1]["price"]

                    out[cd] = {
                        "ok": bool(points and pre_close),
                        "code": cd,
                        "name": name,
                        "pre_close": pre_close,
                        "last_price": last_price,
                        "points": points,
                        "n_pts": len(points),
                    }
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient session failed: %s", exc)
            return {}

    return out
