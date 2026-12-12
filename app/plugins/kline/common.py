# -*- coding: utf-8 -*-
"""kline 插件共用基础工具与只读边界助手。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import HTTPException

from app.core.contract import get_hook as _get_hook, get_sim_context, is_replay
from app.shared.panel_io import db_conn_503
from app.shared.values import as_float, is_postclose, now_str

AMV_DB = "amv_board.db"
THS_DB = "ths_board.db"
INDEX_DB = "ths_index.db"
LOCAL_DAILY_DB = "track_pool.db"

KLINE_VERSION = "v1-20260912"
INTRADAY_VERSION = "v1-20260917"

KLINE_PERIODS: Dict[str, str] = {
    "d": "day", "w": "week",
    "m1": "1m", "m5": "5m", "m15": "15m", "m30": "30m", "m60": "60m",
}
KLINE_LIMIT_DEFAULT = 240
KLINE_LIMIT_MIN = 120
KLINE_LIMIT_MAX = 800
BARS_PAGE = 800
YELLOW_WARMUP = 113
BEFORE_MAX_PAGES_DAILY = 8
BEFORE_MAX_PAGES_MINUTE = 5
KLINE_MINUTE_BARS_PER_DAY = {"m1": 241, "m5": 48, "m15": 16, "m30": 8, "m60": 4}

SESSION_START = "09:30"
SESSION_END = "15:00"
AUCTION_START = "09:15"
AUCTION_END = "09:25"
INTRADAY_MULTI_DEFAULT_DAYS = 5
INTRADAY_MULTI_MAX_DAYS = 10

QUOTE5_MAX_LEVELS = 5
QUOTE5_TICKS = 30
KLINE_BG_MAX_DAYS = 800
REGIME_LIB = "amv_regime"

_SUFFIX = {"sh": "SH", "sz": "SZ", "bj": "BJ"}

_f = as_float
_now_str = now_str
_is_postclose = is_postclose
_db_conn = db_conn_503


def _is_sim_replay(ctx: Any) -> bool:
    """当前是否处于时光机回放态（实盘与未注入 sim 时返回 False）。"""
    sim = getattr(ctx, "sim", None)
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        try:
            return bool(sim.is_replay())
        except Exception:  # noqa: BLE001
            return False
    return bool(is_replay())


def _sim_context(ctx: Any) -> Any:
    """取当前 `SimContext`（优先经 `ctx.sim` 门面）。"""
    sim = getattr(ctx, "sim", None)
    if sim is not None:
        fn = getattr(sim, "current", None) or getattr(sim, "get_sim_context", None)
        if callable(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001
                pass
    return get_sim_context()


def _sim_scope(ctx: Any, granularity: str = "stream") -> str:
    """缓存隔离作用域：实盘态恒 `""`，回放态返回 `ctx.sim.cache_scope(granularity)`。"""
    if not _is_sim_replay(ctx):
        return ""
    sim = getattr(ctx, "sim", None)
    fn = getattr(sim, "cache_scope", None) if sim is not None else None
    if callable(fn):
        try:
            sc = str(fn(granularity) or "")
            return "" if sc == "live" else sc
        except Exception:  # noqa: BLE001
            pass
    c = _sim_context(ctx)
    if granularity == "daily":
        return f"replay:d:{getattr(c, 'daily_watermark', '')}:r{int(bool(getattr(c, 'reveal', False)))}"
    return (
        f"replay:{getattr(c, 'session_id', '')}:{getattr(c, 'as_of_date', '')}:"
        f"{getattr(c, 'as_of_time', '') or '15:00:00'}:w{getattr(c, 'daily_watermark', '')}:"
        f"r{int(bool(getattr(c, 'reveal', False)))}"
    )


def _sim_now(ctx: Any) -> datetime:
    """虚拟时钟当前时刻：实盘态 100% 等价于 `datetime.now()`。"""
    if not _is_sim_replay(ctx):
        return datetime.now()
    sim = getattr(ctx, "sim", None)
    fn = getattr(sim, "effective_now", None) if sim is not None else None
    if callable(fn):
        try:
            dt = fn()
            if isinstance(dt, datetime):
                return dt
        except Exception:  # noqa: BLE001
            pass
    c = _sim_context(ctx)
    d8 = str(getattr(c, "as_of_date", "") or "")
    hms = str(getattr(c, "as_of_time", "") or "") or "15:00:00"
    if len(d8) == 8 and d8.isdigit():
        try:
            return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
        except ValueError:
            pass
    return datetime.now()


def _sim_now_str(ctx: Any) -> str:
    if not _is_sim_replay(ctx):
        return _now_str()
    return _sim_now(ctx).strftime("%Y-%m-%d %H:%M:%S")


def _sim_kline_intraday_bar(ctx: Any, ts_code: str) -> Optional[Dict[str, Any]]:
    """回放态按需调用 `sim.kline_intraday_bar(ts_code, sim_ctx)` 获取当日合成未收盘日 K 与分时。"""
    if not _is_sim_replay(ctx):
        return None
    hook = _get_hook("sim.kline_intraday_bar")
    if not callable(hook):
        return None
    sim_ctx = _sim_context(ctx)
    try:
        res = hook(ts_code, sim_ctx)
        return res if isinstance(res, dict) else None
    except TypeError:
        try:
            res = hook(ts_code)
            return res if isinstance(res, dict) else None
        except Exception:  # noqa: BLE001
            return None
    except Exception:  # noqa: BLE001
        return None


def _cache_date8(ctx: Any) -> str:
    """盘后落盘缓存归属交易日：优先 trade_clock.expected_data_date8()，缺省退回今日自然日。"""
    tc = getattr(ctx, "trade_clock", None)
    fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
    if callable(fn):
        try:
            v = str(fn() or "").replace("-", "")[:8]
            if len(v) == 8 and v.isdigit():
                return v
        except Exception:  # noqa: BLE001
            pass
    return datetime.now().strftime("%Y%m%d")


def _r(v: Any, dec: int = 3) -> Optional[float]:
    f = _f(v)
    return round(f, dec) if f is not None else None


def _qs(ctx: Any) -> Any:
    q = getattr(ctx, "quotes", None)
    if q is None:
        raise HTTPException(status_code=503, detail="ctx.quotes 不可用")
    return q


def _glb(ctx: Any, ts_code: str) -> str:
    glb = _qs(ctx).normalize(ts_code)
    if not glb:
        raise HTTPException(status_code=400,
                            detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    return glb


def _to_ts(ctx: Any, code: str) -> Optional[str]:
    """任意写法 → `600519.SH`（含 ALL→880008.SH、.CSI→沪深映射）。"""
    raw = str(code or "").strip().upper()
    if raw == "ALL":
        code = "880008.SH"
        raw = code
    if raw.endswith(".CSI"):
        body = raw[:-4]
        if len(body) == 6 and body.isdigit():
            code = body + (".SZ" if body.startswith("399") else ".SH")
    glb = _qs(ctx).normalize(code)
    if not glb:
        return None
    return glb[2:] + "." + _SUFFIX[glb[:2]]


def _glb_to_ts(glb: str) -> str:
    return glb[2:] + "." + _SUFFIX.get(glb[:2], "SZ")


def _rows(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    cur = conn.execute(sql, tuple(params))
    return [] if cur.description is None else [tuple(r) for r in cur.fetchall()]


def _fetch_dicts(conn: Any, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, params)
    if cur.description is None:
        return []
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _decimals(code: str) -> int:
    s = str(code)
    if s.startswith("399"):
        return 3
    return 3 if s[:3] in ("510", "511", "512", "513", "515", "516", "518", "159", "501", "502") else 2


def _yellow_white(ctx: Any, values: List[float]) -> Optional[Tuple[List[Any], List[Any]]]:
    """黄白线（口径唯一源 `indicators`，经 ctx.lib）。"""
    getter = getattr(ctx, "lib", None)
    if not callable(getter):
        return None
    try:
        y, w = getter("indicators").yellow_white_lines(values)
        return list(y), list(w)
    except Exception:  # noqa: BLE001 - 口径库不可用不拖垮主图
        return None


def _is_broad_index(ctx: Any, ts_code: str) -> bool:
    """宽基指数判定：`ths_board.db::broad_index` 有全码记录 → True。"""
    full = str(ts_code or "").strip().upper()
    if "." not in full:
        return False
    try:
        with _db_conn(ctx, THS_DB) as conn:
            return bool(_rows(conn, "SELECT 1 FROM broad_index WHERE code=? LIMIT 1", (full,)))
    except Exception:  # noqa: BLE001
        return False


def _slots() -> List[str]:
    """固定分钟轴：09:30–11:30 + 13:01–15:00，共 241 位（13:00 无根）。"""
    out: List[str] = []
    for h in (9, 10, 11):
        for m in range(60):
            hhmm = "%02d:%02d" % (h, m)
            if hhmm < SESSION_START or hhmm > "11:30":
                continue
            out.append(hhmm)
    out.append("13:01")
    for h in (13, 14):
        for m in range(60):
            hhmm = "%02d:%02d" % (h, m)
            if hhmm <= "13:01":
                continue
            out.append(hhmm)
    out.append("15:00")
    return out


def _hhmm_t(t: Any) -> str:
    d = "".join(ch for ch in str(t or "") if ch.isdigit())
    return "%s:%s" % (d[8:10], d[10:12]) if len(d) >= 12 else ""


def _bar_dict(it: Any, minute: bool) -> Optional[Dict[str, Any]]:
    """eltdx bar 对象 → `{t, o, h, l, c, v[, amount]}`（v 单位=股）。"""
    t = getattr(it, "time", None)
    if not hasattr(t, "strftime"):
        return None
    d8 = t.strftime("%Y%m%d")
    label = "%s %s" % (d8, t.strftime("%H:%M")) if minute else d8
    try:
        out: Dict[str, Any] = {
            "t": label,
            "o": float(it.open), "h": float(it.high),
            "l": float(it.low), "c": float(it.close),
            "v": float(getattr(it, "volume_lots", 0.0) or 0.0) * 100.0,
        }
    except (TypeError, ValueError):
        return None
    amt = getattr(it, "amount", None)
    if amt is not None:
        f = _f(amt)
        if f is not None:
            out["amount"] = f
    return out
