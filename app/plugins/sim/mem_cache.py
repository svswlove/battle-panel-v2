# -*- coding: utf-8 -*-
"""app/plugins/sim/mem_cache.py · 纯内存零落盘 LRU 回放数据枢纽（~25MB RAM 上限）。

设计边界与合规红线：
  1. 100% 纯内存 LRU（按 session_id 隔离，退出/切换战役一键 .clear() 释放），零磁盘缓存；
  2. 严禁直连行情源或数据库；历史按需拉取仅经 `ctx.quotes.hist_call(...)` 受控白名单通道；
  3. 严守指数/个股后缀隔离（000001.SH 绝不误读 000001.SZ 本地 parquet），大盘/宽基/广度指数一律走 hist_call；
  4. 1m 历史三级无缝路由：本地 tdx_1m（非指数）→ hist_call('bars.get', '1m')（<=95交易日）→ hist_call('minutes.history')（>95交易日至6年+）；
  5. PIT 防未来除权日线：bars.get(adjust=None) + corporate.adjustment_factors 按 as_of_date 动态重锚定前复权。
"""
from __future__ import annotations

import bisect
import datetime as _dt
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Iterable

try:
    import pyarrow as _pa
    import pyarrow.parquet as _pq
except ImportError:  # pragma: no cover
    _pa = None  # type: ignore[assignment]
    _pq = None  # type: ignore[assignment]

from app.plugins.sim.matching import normalize_ts_code, price_decimals

__all__ = [
    "BREADTH_CODES",
    "INDEX_CODES_10",
    "INDEX_NAMES",
    "SimMemCache",
    "glb_to_ts",
    "is_index_code",
    "reanchor_qfq_price",
    "resolve_parquet_file",
    "ts_to_glb",
]

# 10 大核心指数（与 intraday.json market_quotes 严格对齐）
INDEX_CODES_10: tuple[str, ...] = (
    "880008.SH",
    "000001.SH",
    "399001.SZ",
    "399006.SZ",
    "000688.SH",
    "000016.SH",
    "000300.SH",
    "000905.SH",
    "000852.SH",
    "399303.SZ",
)

# 广度伪指数（880005 涨跌家数与全A成交额；880006 涨跌停家数；880009 全A中位涨跌）
BREADTH_CODES: tuple[str, ...] = ("880005.SH", "880006.SH", "880009.SH")

INDEX_NAMES: dict[str, str] = {
    "880008.SH": "全A等权",
    "000001.SH": "上证指数",
    "399001.SZ": "深证成指",
    "399006.SZ": "创业板指",
    "000688.SH": "科创50",
    "000016.SH": "上证50",
    "000300.SH": "沪深300",
    "000905.SH": "中证500",
    "000852.SH": "中证1000",
    "399303.SZ": "中证2000",
    "399106.SZ": "深证综指",
    "880005.SH": "全A涨跌家数",
    "880006.SH": "全A涨跌停",
    "880009.SH": "全A中位涨跌",
}

_BARS_1M_MAX_GAP = 95
_BREADTH_1M_MAX_GAP = 90
_AUCTION_MAX_GAP = 340
_DEFAULT_1M_LIMIT = 256
_DEFAULT_5M_LIMIT = 128
_DEFAULT_DAILY_LIMIT = 512
_DEFAULT_AUCTION_LIMIT = 128

# Compact 7-tuple: (hhmm:int, o:float, h:float, l:float, c:float, vl:float, amt:float)
MinuteBarTuple = tuple[int, float, float, float, float, float, float]
# Compact 7-tuple: (date8:str, o:float, h:float, l:float, c:float, vol_sh:float, amt:float)
DailyBarTuple = tuple[str, float, float, float, float, float, float]
# Compact 3-tuple: (ex_date8:str, qfq_scale:float, qfq_offset:float)
AdjFactorTuple = tuple[str, float, float]
# Compact 5-tuple: (tl_hms:str, price:float, matched:float, unmatched:float|None, un_dir:int|None)
AuctionPointTuple = tuple[str, float, float, float | None, int | None]


def _norm_d8(value: Any) -> str:
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def _d8_iso(d8: str) -> str:
    d = _norm_d8(d8)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""


def _parse_hm(val: Any) -> int:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        iv = int(val)
        return iv if iv <= 2400 else int(str(iv)[:4])
    s = str(val or "").strip()
    if ":" in s:
        parts = s.split(":")
        try:
            return int(parts[0]) * 100 + int(parts[1])
        except (ValueError, IndexError):
            return 1500
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 4:
        return int(digits[:4])
    return int(digits) if digits else 1500


def glb_to_ts(raw: Any) -> str:
    """`sh000001` / `000001.SH` / `600519` → `XXXXXX.SH/.SZ/.BJ`。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8 and low[2:8].isdigit():
        return f"{low[2:8]}.{low[:2].upper()}"
    return normalize_ts_code(s)


def ts_to_glb(raw: Any) -> str | None:
    """`000001.SH` / `sh000001` → `sh000001`；无法识别返回 None。"""
    s = str(raw or "").strip()
    if not s:
        return None
    low = s.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8 and low[2:8].isdigit():
        return low[:8]
    ts = normalize_ts_code(s)
    body, _, sfx = ts.partition(".")
    if len(body) != 6 or not body.isdigit():
        return None
    if sfx in ("SH", "SZ", "BJ"):
        return sfx.lower() + body
    return None


def is_index_code(code: Any) -> bool:
    """严格后缀判据区分指数与同名个股（000001.SH 是上证指数，000001.SZ 是平安银行）。"""
    ts = glb_to_ts(code)
    body, _, sfx = ts.partition(".")
    if len(body) != 6 or not body.isdigit():
        return False
    if sfx == "SH":
        return body.startswith(("000", "880", "881"))
    if sfx == "SZ":
        return body.startswith("399")
    if not sfx:
        return body.startswith(("880", "881"))
    return False


def resolve_parquet_file(pdir: Path | None, ts_code: str) -> Path | None:
    """定位本地个股分钟 parquet：指数一律跳过防串台，个股优先 `{norm}.parquet`。"""
    if pdir is None or not pdir.is_dir():
        return None
    norm = glb_to_ts(ts_code)
    if not norm or is_index_code(norm):
        return None
    c6 = norm.partition(".")[0]
    raw_clean = str(ts_code or "").strip().upper()
    cands: list[str] = [f"{norm}.parquet"]
    if raw_clean and "." in raw_clean and f"{raw_clean}.parquet" not in cands:
        cands.append(f"{raw_clean}.parquet")
    cands.append(f"{c6}.parquet")
    for cand in cands:
        p = pdir / cand
        if p.is_file():
            return p
    return None


def reanchor_qfq_price(
    raw_price: float,
    s_d: float | None,
    b_d: float | None,
    s_anchor: float | None,
    b_anchor: float | None,
    decimals: int = 2,
) -> float:
    """按 as_of_date 的仿射复权因子 (s_anchor, b_anchor) 动态重锚定前复权价（零未来除权泄露）。"""
    sd = 1.0 if s_d is None else float(s_d)
    bd = 0.0 if b_d is None else float(b_d)
    sa = 1.0 if (s_anchor is None or float(s_anchor) == 0.0) else float(s_anchor)
    ba = 0.0 if b_anchor is None else float(b_anchor)
    s_rel = sd / sa
    b_rel = (bd - ba) / sa
    return round(float(raw_price) * s_rel + b_rel, decimals)


def _factor_at_date(factors: tuple[AdjFactorTuple, ...], d8: str) -> tuple[float, float]:
    """根据 eltdx AdjustmentFactor（生效于 < ex_date）查 d8 对应的今日锚定 (s_d, b_d)。"""
    if not factors or not d8:
        return 1.0, 0.0
    dates = [f[0] for f in factors]
    idx = bisect.bisect_right(dates, d8)
    if idx < len(factors):
        return factors[idx][1], factors[idx][2]
    return 1.0, 0.0


class _LRU:
    """线程外部加锁的定长 OrderedDict LRU。"""

    def __init__(self, max_items: int) -> None:
        self._max = max(1, int(max_items))
        self._d: OrderedDict[Any, Any] = OrderedDict()

    def get(self, key: Any, default: Any = None) -> Any:
        if key not in self._d:
            return default
        self._d.move_to_end(key)
        return self._d[key]

    def __contains__(self, key: Any) -> bool:
        return key in self._d

    def put(self, key: Any, value: Any) -> None:
        if key in self._d:
            self._d.move_to_end(key)
        self._d[key] = value
        while len(self._d) > self._max:
            self._d.popitem(last=False)

    def clear(self) -> None:
        self._d.clear()

    def __len__(self) -> int:
        return len(self._d)


class _SessionBucket:
    """单个回放会话独占的纯内存缓存桶。"""

    def __init__(self, limit_1m: int = _DEFAULT_1M_LIMIT, limit_daily: int = _DEFAULT_DAILY_LIMIT) -> None:
        self.minute_1m = _LRU(limit_1m)
        self.minute_5m = _LRU(_DEFAULT_5M_LIMIT)
        self.daily_raw = _LRU(limit_daily)
        self.adj_factors = _LRU(limit_daily)
        self.auction = _LRU(_DEFAULT_AUCTION_LIMIT)
        self.kv: dict[str, Any] = {}

    def clear(self) -> None:
        self.minute_1m.clear()
        self.minute_5m.clear()
        self.daily_raw.clear()
        self.adj_factors.clear()
        self.auction.clear()
        self.kv.clear()


def _extract_bars_map(res: Any, fallback_glb: str | None = None) -> dict[str, list[Any]]:
    """兼容单标的对象 (KlineSeries) 与批量字典 (dict[glb, KlineSeries])。"""
    if res is None:
        return {}
    if isinstance(res, dict):
        out: dict[str, list[Any]] = {}
        for k, v in res.items():
            bars = list(getattr(v, "bars", ()) or ()) if v is not None else []
            out[str(k).lower()] = bars
        return out
    bars = list(getattr(res, "bars", ()) or ())
    if fallback_glb:
        return {fallback_glb.lower(): bars}
    return {}


def _extract_minutes_map(res: Any, fallback_glb: str | None = None) -> dict[str, Any]:
    """兼容单标的 MinuteSeries 与批量字典 dict[glb, MinuteSeries]。"""
    if res is None:
        return {}
    if isinstance(res, dict):
        return {str(k).lower(): v for k, v in res.items() if v is not None}
    if fallback_glb:
        return {fallback_glb.lower(): res}
    return {}


def _parse_bar_to_minute_tuple(bar: Any, dec: int, *, allow_zero: bool = False) -> tuple[str, MinuteBarTuple] | None:
    t = getattr(bar, "time", None)
    if not hasattr(t, "strftime"):
        return None
    d8 = t.strftime("%Y%m%d")
    hm = t.hour * 100 + t.minute
    try:
        o = round(float(getattr(bar, "open", 0.0) or 0.0), dec)
        h = round(float(getattr(bar, "high", 0.0) or 0.0), dec)
        l = round(float(getattr(bar, "low", 0.0) or 0.0), dec)
        c = round(float(getattr(bar, "close", 0.0) or 0.0), dec)
    except (TypeError, ValueError):
        return None
    if allow_zero:
        if min(o, h, l, c) < 0:
            return None
    else:
        if max(o, h, l, c) <= 0 or min(o, h, l, c) < 0:
            return None
    vl_raw = getattr(bar, "volume_lots", None)
    if vl_raw is None:
        vol_raw = getattr(bar, "volume", 0.0)
        vl = float(vol_raw or 0.0) / 100.0
    else:
        vl = float(vl_raw or 0.0)
    amt = float(getattr(bar, "amount", 0.0) or 0.0)
    return d8, (hm, o, h, l, c, round(vl, 2), round(amt, 2))


def _parse_bar_to_daily_tuple(bar: Any, dec: int, *, allow_zero: bool = False) -> DailyBarTuple | None:
    t = getattr(bar, "time", None)
    if not hasattr(t, "strftime"):
        return None
    d8 = t.strftime("%Y%m%d")
    try:
        o = round(float(getattr(bar, "open", 0.0) or 0.0), dec)
        h = round(float(getattr(bar, "high", 0.0) or 0.0), dec)
        l = round(float(getattr(bar, "low", 0.0) or 0.0), dec)
        c = round(float(getattr(bar, "close", 0.0) or 0.0), dec)
    except (TypeError, ValueError):
        return None
    if allow_zero:
        if min(o, h, l, c) < 0:
            return None
    else:
        if max(o, h, l, c) <= 0:
            return None
    vl_raw = getattr(bar, "volume_lots", None)
    if vl_raw is not None:
        vol_sh = float(vl_raw or 0.0) * 100.0
    else:
        vol_sh = float(getattr(bar, "volume", 0.0) or 0.0)
    amt = float(getattr(bar, "amount", 0.0) or 0.0)
    return (d8, o, h, l, c, round(vol_sh, 2), round(amt, 2))


class SimMemCache:
    """按 session_id 隔离的纯内存零落盘 LRU 数据枢纽。"""

    def __init__(
        self,
        ctx: Any = None,
        *,
        parquet_dirs: dict[str, Path] | None = None,
        limit_1m: int = _DEFAULT_1M_LIMIT,
        limit_daily: int = _DEFAULT_DAILY_LIMIT,
    ) -> None:
        self.ctx = ctx
        self._parquet_override = dict(parquet_dirs or {})
        self._limit_1m = limit_1m
        self._limit_daily = limit_daily
        self._lock = threading.RLock()
        self._sessions: dict[str, _SessionBucket] = {}
        # 进程级只读轻量静态表（交易日历 / 名称表 / HS300 成分）
        self._workdays: list[str] | None = None
        self._names_online: dict[str, str] | None = None
        self._hs300_members: list[tuple[str, str]] | None = None

    # ------------------------------------------------------------ 会话隔离与清理

    def _bucket(self, session_id: str | None) -> _SessionBucket:
        sid = str(session_id or "default").strip() or "default"
        with self._lock:
            b = self._sessions.get(sid)
            if b is None:
                # 防极端遗忘：最多同时保活 4 个会话桶
                if len(self._sessions) >= 4:
                    oldest_sid = next(iter(self._sessions))
                    self._sessions.pop(oldest_sid, None)
                b = _SessionBucket(self._limit_1m, self._limit_daily)
                self._sessions[sid] = b
            return b

    def clear(self, session_id: str | None = None) -> None:
        """退出/切换战役一键释放 RAM（零残留）。"""
        with self._lock:
            if session_id is None:
                for b in self._sessions.values():
                    b.clear()
                self._sessions.clear()
            else:
                sid = str(session_id or "default").strip() or "default"
                b = self._sessions.pop(sid, None)
                if b is not None:
                    b.clear()

    def stats(self, session_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            if session_id is not None:
                b = self._sessions.get(str(session_id))
                if b is None:
                    return {"sessions": len(self._sessions), "minute_1m": 0, "daily_raw": 0, "adj_factors": 0, "auction": 0}
                return {
                    "sessions": len(self._sessions),
                    "minute_1m": len(b.minute_1m),
                    "minute_5m": len(b.minute_5m),
                    "daily_raw": len(b.daily_raw),
                    "adj_factors": len(b.adj_factors),
                    "auction": len(b.auction),
                    "kv_keys": list(b.kv.keys()),
                }
            return {
                "sessions": len(self._sessions),
                "minute_1m": sum(len(b.minute_1m) for b in self._sessions.values()),
                "daily_raw": sum(len(b.daily_raw) for b in self._sessions.values()),
                "adj_factors": sum(len(b.adj_factors) for b in self._sessions.values()),
                "auction": sum(len(b.auction) for b in self._sessions.values()),
            }

    def get_kv(self, session_id: str | None, key: str) -> Any:
        b = self._bucket(session_id)
        with self._lock:
            return b.kv.get(key)

    def put_kv(self, session_id: str | None, key: str, value: Any) -> None:
        b = self._bucket(session_id)
        with self._lock:
            b.kv[key] = value

    # ------------------------------------------------------------ 受控通道入口

    def _hist_call_fn(self) -> Any | None:
        q = getattr(self.ctx, "quotes", None)
        if q is None:
            return None
        fn = getattr(q, "hist_call", None)
        return fn if callable(fn) else None

    def hist_call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        fn = self._hist_call_fn()
        if fn is None:
            return None
        try:
            return fn(fn_name, *args, **kwargs)
        except PermissionError:
            raise
        except Exception:  # noqa: BLE001
            return None

    def has_hist_call(self) -> bool:
        return self._hist_call_fn() is not None

    def _get_parquet_dir(self, name: str) -> Path | None:
        if name in self._parquet_override:
            p = self._parquet_override[name]
            return p if p.is_dir() else None
        fn = getattr(self.ctx, "parquet_dir", None)
        if callable(fn):
            try:
                p = Path(fn(name))
                return p if p.is_dir() else None
            except Exception:  # noqa: BLE001
                return None
        return None

    # ------------------------------------------------------------ 在线交易日历 & 名录（纯内存缓存）

    def get_workdays(self) -> list[str]:
        """获取近 7 年官方交易日列表（YYYYMMDD 升序）；不可用返回空列表。"""
        with self._lock:
            if self._workdays is not None:
                return list(self._workdays)
        today = _dt.date.today()
        start_iso = f"{today.year - 7}-01-01"
        end_iso = (today + _dt.timedelta(days=5)).isoformat()
        raw = self.hist_call("workdays.trading_days", start_iso, end_iso)
        if not raw:
            raw = self.hist_call("workdays.range", start_iso, end_iso)
        days: list[str] = []
        if isinstance(raw, (list, tuple)):
            for item in raw:
                d8 = _norm_d8(item)
                if d8:
                    days.append(d8)
        days = sorted(set(days))
        if days:
            with self._lock:
                self._workdays = days
        return days

    def trading_days_gap(self, date8: str) -> int:
        """计算 date8 距最新交易日的交易日间隔（0 = 最新交易日）。"""
        d8 = _norm_d8(date8)
        if not d8:
            return 9999
        days = self.get_workdays()
        if days:
            today8 = _dt.date.today().strftime("%Y%m%d")
            past_days = [d for d in days if d <= today8]
            if past_days:
                idx = bisect.bisect_right(past_days, d8)
                return max(0, len(past_days) - idx)
        try:
            dt = _dt.datetime.strptime(d8, "%Y%m%d").date()
            cal_gap = max(0, (_dt.date.today() - dt).days)
            return int(cal_gap * 5 / 7)
        except ValueError:
            return 9999

    def prev_trading_date_online(self, date8: str) -> str:
        d8 = _norm_d8(date8)
        if not d8:
            return ""
        days = self.get_workdays()
        if days:
            idx = bisect.bisect_left(days, d8)
            if idx > 0:
                return days[idx - 1]
        res = self.hist_call("workdays.prev_trading_day", _d8_iso(d8))
        return _norm_d8(res)

    def next_trading_date_online(self, date8: str) -> str:
        d8 = _norm_d8(date8)
        if not d8:
            return ""
        days = self.get_workdays()
        if days:
            idx = bisect.bisect_right(days, d8)
            if idx < len(days):
                return days[idx]
        res = self.hist_call("workdays.next_trading_day", _d8_iso(d8))
        return _norm_d8(res)

    def get_online_stock_names(self) -> dict[str, str]:
        """纯开源无 stock_names.json 时经 hist_call 懒载 A 股与 ETF 名称表。"""
        with self._lock:
            if self._names_online is not None:
                return self._names_online
        merged: dict[str, str] = {}
        for ts, nm in INDEX_NAMES.items():
            merged[ts.split(".")[0]] = nm
        raw_stocks = self.hist_call("codes.latest_stock_list")
        rows = getattr(raw_stocks, "rows", None) or (raw_stocks if isinstance(raw_stocks, (list, tuple)) else ())
        for r in rows:
            c = getattr(r, "code", None) if not isinstance(r, dict) else r.get("code")
            n = getattr(r, "name", None) if not isinstance(r, dict) else r.get("name")
            if c and n:
                merged[str(c).strip()[-6:]] = str(n).strip()
        for mkt in ("sh", "sz"):
            raw_etfs = self.hist_call("codes.etfs", mkt)
            erows = getattr(raw_etfs, "records", None) or getattr(raw_etfs, "rows", None) or (
                raw_etfs if isinstance(raw_etfs, (list, tuple)) else ()
            )
            for r in erows:
                c = getattr(r, "code", None) if not isinstance(r, dict) else r.get("code")
                n = getattr(r, "name", None) if not isinstance(r, dict) else r.get("name")
                if c and n:
                    merged[str(c).strip()[-6:]] = str(n).strip()
        if len(merged) > len(INDEX_NAMES):
            with self._lock:
                self._names_online = merged
        return merged

    def get_hs300_members(self) -> list[tuple[str, str]]:
        """返回 [(ts_code, name), ...] 沪深300成分（进程级内存缓存）。"""
        with self._lock:
            if self._hs300_members is not None:
                return list(self._hs300_members)
        res = self.hist_call("helpers.index_members", "sh000300")
        rows = getattr(res, "rows", None) or (res if isinstance(res, (list, tuple)) else ())
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for r in rows:
            fc = getattr(r, "full_code", None) if not isinstance(r, dict) else r.get("full_code")
            c = getattr(r, "code", None) if not isinstance(r, dict) else r.get("code")
            nm = getattr(r, "name", None) if not isinstance(r, dict) else r.get("name")
            ts = glb_to_ts(fc or c or "")
            if ts and ts not in seen:
                seen.add(ts)
                out.append((ts, str(nm or "")))
        if out:
            with self._lock:
                self._hs300_members = out
        return out

    # ------------------------------------------------------------ 本地 Parquet 单日直读（带防串台）

    def _read_local_parquet_day(self, dir_key: str, ts_code: str, date8: str) -> tuple[MinuteBarTuple, ...] | None:
        if _pq is None or _pa is None:
            return None
        pdir = self._get_parquet_dir(dir_key)
        fpath = resolve_parquet_file(pdir, ts_code)
        if fpath is None:
            return None
        try:
            pf = _pq.ParquetFile(fpath)
            schema = pf.schema_arrow
            if "trade_date" not in schema.names:
                return None
            td_type = schema.field("trade_date").type
            filter_val: Any = int(date8) if _pa.types.is_integer(td_type) else str(date8)
            tbl = _pq.read_table(fpath, filters=[("trade_date", "==", filter_val)])
        except Exception:  # noqa: BLE001
            return None
        if tbl.num_rows == 0:
            return None
        dec = price_decimals(ts_code)
        rows = tbl.to_pylist()
        parsed: list[MinuteBarTuple] = []
        for r in rows:
            hm = _parse_hm(r.get("hhmm"))
            o = round(float(r.get("open") or 0.0), dec)
            h = round(float(r.get("high") or 0.0), dec)
            l = round(float(r.get("low") or 0.0), dec)
            c = round(float(r.get("close") or 0.0), dec)
            if min(o, h, l, c) <= 0:
                continue
            vl = float(
                r.get("vol_lots")
                if r.get("vol_lots") is not None
                else (float(r.get("volume") or 0.0) / 100.0)
            )
            amt = float(r.get("amount") or 0.0)
            parsed.append((hm, o, h, l, c, round(vl, 2), round(amt, 2)))
        parsed.sort(key=lambda x: x[0])
        return tuple(parsed) if parsed else None

    # ------------------------------------------------------------ 1m 历史三级无缝路由

    def _fetch_bars_1m_batch(
        self,
        session_id: str | None,
        ts_codes: list[str],
        target_dates: list[str],
        gap_days: int,
    ) -> None:
        """Tier 2：批量调用 hist_call('bars.get', glbs, period='1m', start=..., count=...) 填充 1m 缓存。"""
        if not ts_codes or not target_dates or not self.has_hist_call():
            return
        glbs: list[str] = []
        glb_to_norm: dict[str, str] = {}
        for ts in ts_codes:
            g = ts_to_glb(ts)
            if g and g not in glb_to_norm:
                glbs.append(g)
                glb_to_norm[g] = glb_to_ts(ts)
        if not glbs:
            return

        span_days = max(1, len(set(target_dates)))
        # 留 120 根安全缓冲应对盘中未收盘或节假日误差，单次 count<=780（eltdx 上限 800）
        start_offset = max(0, gap_days * 240 - 120)
        count = min(780, max(480, (span_days + 1) * 240 + 120))
        bucket = self._bucket(session_id)

        for i in range(0, len(glbs), 20):
            chunk = glbs[i: i + 20]
            arg: Any = chunk[0] if len(chunk) == 1 else chunk
            res = self.hist_call("bars.get", arg, period="1m", start=start_offset, count=count)
            bmap = _extract_bars_map(res, fallback_glb=chunk[0] if len(chunk) == 1 else None)
            if not bmap:
                continue
            with self._lock:
                for g_key, bars in bmap.items():
                    norm_c = glb_to_norm.get(g_key) or glb_to_ts(g_key)
                    dec = price_decimals(norm_c)
                    is_br = norm_c in BREADTH_CODES
                    by_day: dict[str, list[MinuteBarTuple]] = {}
                    for b in bars:
                        pt = _parse_bar_to_minute_tuple(b, dec, allow_zero=is_br)
                        if pt is not None:
                            by_day.setdefault(pt[0], []).append(pt[1])
                    for d_key, pts in by_day.items():
                        pts.sort(key=lambda x: x[0])
                        # 只写完整日或目标日（避免边缘截断半日污染缓存）
                        if len(pts) >= 200 or d_key in target_dates:
                            bucket.minute_1m.put((norm_c, d_key), ("1m", None, tuple(pts)))

    def _fetch_minutes_history_batch(
        self,
        session_id: str | None,
        ts_codes: list[str],
        date8: str,
    ) -> None:
        """Tier 3：批量调用 hist_call('minutes.history', glbs, iso_date) 覆盖 >95 交易日至 6 年+ 历史 1m。"""
        if not ts_codes or not date8 or not self.has_hist_call():
            return
        iso = _d8_iso(date8)
        glbs: list[str] = []
        glb_to_norm: dict[str, str] = {}
        for ts in ts_codes:
            g = ts_to_glb(ts)
            if g and g not in glb_to_norm:
                glbs.append(g)
                glb_to_norm[g] = glb_to_ts(ts)
        if not glbs:
            return

        bucket = self._bucket(session_id)
        for i in range(0, len(glbs), 20):
            chunk = glbs[i: i + 20]
            arg: Any = chunk[0] if len(chunk) == 1 else chunk
            res = self.hist_call("minutes.history", arg, iso)
            mmap = _extract_minutes_map(res, fallback_glb=chunk[0] if len(chunk) == 1 else None)
            if not mmap:
                continue
            with self._lock:
                for g_key, mser in mmap.items():
                    norm_c = glb_to_norm.get(g_key) or glb_to_ts(g_key)
                    dec = price_decimals(norm_c)
                    pc_raw = getattr(mser, "prev_close", None)
                    try:
                        pc = round(float(pc_raw), dec) if pc_raw and float(pc_raw) > 0 else None
                    except (TypeError, ValueError):
                        pc = None
                    pts: list[MinuteBarTuple] = []
                    for pt in (getattr(mser, "points", None) or ()):
                        tl = str(getattr(pt, "time_label", None) or getattr(pt, "time", "") or "")[:5]
                        if len(tl) != 5 or tl[2] != ":":
                            continue
                        hm = _parse_hm(tl)
                        try:
                            px = round(float(getattr(pt, "price", 0.0) or 0.0), dec)
                            vl = float(getattr(pt, "volume", 0.0) or 0.0)
                        except (TypeError, ValueError):
                            continue
                        if px < 0:
                            continue
                        if is_index_code(norm_c):
                            amt = round(vl * 10000.0, 2) if vl > 0 else 0.0
                        else:
                            amt = round(px * vl * 100.0, 2) if (px > 0 and vl > 0) else 0.0
                        pts.append((hm, px, px, px, px, round(vl, 2), amt))
                    pts.sort(key=lambda x: x[0])
                    if norm_c == "880009.SH" and pc is not None and pc > 0:
                        bucket.kv[f"pc_880009:{date8}"] = pc
                    if pts:
                        bucket.minute_1m.put((norm_c, date8), ("1m_hist", pc, tuple(pts)))

    def get_1m_day(
        self,
        session_id: str | None,
        ts_code: str,
        date8: str,
        *,
        allow_5m_fallback: bool = True,
    ) -> tuple[str, float | None, tuple[MinuteBarTuple, ...]]:
        """获取单票单日完整分钟紧凑元组序列（三级路由：本地 tdx_1m → bars.get 1m → minutes.history → 可选本地 5m）。"""
        norm = glb_to_ts(ts_code)
        d8 = _norm_d8(date8)
        if not norm or not d8:
            return "none", None, ()

        bucket = self._bucket(session_id)
        key = (norm, d8)
        with self._lock:
            hit = bucket.minute_1m.get(key)
            if hit is not None:
                return hit

        # Tier 1: 本地 tdx_1m（严格跳过指数防串台）
        if not is_index_code(norm):
            local_1m = self._read_local_parquet_day("tdx_1m", norm, d8)
            if local_1m:
                entry = ("1m", None, local_1m)
                with self._lock:
                    bucket.minute_1m.put(key, entry)
                return entry

        # Tier 2 & 3: 在线 eltdx hist_call
        if self.has_hist_call():
            gap = self.trading_days_gap(d8)
            max_gap = _BREADTH_1M_MAX_GAP if norm in BREADTH_CODES else _BARS_1M_MAX_GAP
            if gap <= max_gap:
                self._fetch_bars_1m_batch(session_id, [norm], [d8], gap_days=gap)
                with self._lock:
                    hit = bucket.minute_1m.get(key)
                    if hit is not None:
                        return hit
            # 距今 > 95 交易日 或 Tier 2 窗口未命中 → minutes.history（覆盖 6 年+）
            self._fetch_minutes_history_batch(session_id, [norm], d8)
            with self._lock:
                hit = bucket.minute_1m.get(key)
                if hit is not None:
                    return hit

        # 离线兜底：本地 tdx_5m（仅非指数，供离线环境或无网单元测试）
        if allow_5m_fallback and not is_index_code(norm):
            with self._lock:
                hit5 = bucket.minute_5m.get(key)
                if hit5 is not None:
                    return hit5
            local_5m = self._read_local_parquet_day("tdx_5m", norm, d8)
            if local_5m:
                entry5 = ("5m", None, local_5m)
                with self._lock:
                    bucket.minute_5m.put(key, entry5)
                return entry5

        return "none", None, ()

    def batch_load_1m_days(
        self,
        session_id: str | None,
        codes: Iterable[str],
        dates: Iterable[str],
    ) -> int:
        """批量预载多标的×多日 1m 数据进纯内存 LRU，返回本次命中/载入条数。"""
        norm_codes = list(dict.fromkeys(glb_to_ts(c) for c in codes if glb_to_ts(c)))
        norm_dates = sorted({d for d in (_norm_d8(x) for x in dates) if d})
        if not norm_codes or not norm_dates:
            return 0

        bucket = self._bucket(session_id)
        missing_by_date: dict[str, list[str]] = {d: [] for d in norm_dates}
        loaded = 0

        for d8 in norm_dates:
            for c in norm_codes:
                with self._lock:
                    if (c, d8) in bucket.minute_1m:
                        loaded += 1
                        continue
                # Tier 1: 本地 tdx_1m（非指数）
                if not is_index_code(c):
                    loc = self._read_local_parquet_day("tdx_1m", c, d8)
                    if loc:
                        with self._lock:
                            bucket.minute_1m.put((c, d8), ("1m", None, loc))
                        loaded += 1
                        continue
                missing_by_date[d8].append(c)

        if not self.has_hist_call():
            return loaded

        # Tier 2: 对距今 <=95 交易日的日期一次性按最小 gap 批量 bars.get(1m)
        all_missing_codes = list(dict.fromkeys(c for cl in missing_by_date.values() for c in cl))
        if all_missing_codes:
            recent_dates = [d for d in norm_dates if self.trading_days_gap(d) <= _BARS_1M_MAX_GAP]
            if recent_dates:
                # 广度伪指数单独受 90 天窗口约束
                min_gap = min(self.trading_days_gap(d) for d in recent_dates)
                max_gap_req = max(self.trading_days_gap(d) for d in recent_dates)
                if max_gap_req - min_gap <= 2:
                    t2_codes = [
                        c for c in all_missing_codes
                        if any(
                            c in missing_by_date[d]
                            and self.trading_days_gap(d) <= (_BREADTH_1M_MAX_GAP if c in BREADTH_CODES else _BARS_1M_MAX_GAP)
                            for d in recent_dates
                        )
                    ]
                    if t2_codes:
                        self._fetch_bars_1m_batch(session_id, t2_codes, recent_dates, gap_days=min_gap)
                else:
                    for d in recent_dates:
                        g_d = self.trading_days_gap(d)
                        t2_c = [
                            c for c in missing_by_date[d]
                            if g_d <= (_BREADTH_1M_MAX_GAP if c in BREADTH_CODES else _BARS_1M_MAX_GAP)
                        ]
                        if t2_c:
                            self._fetch_bars_1m_batch(session_id, t2_c, [d], gap_days=g_d)

        # Tier 3: 对仍未命中的 (code, d8) 批量走 minutes.history
        for d8 in norm_dates:
            still_missing: list[str] = []
            with self._lock:
                for c in missing_by_date[d8]:
                    if (c, d8) in bucket.minute_1m:
                        loaded += 1
                    else:
                        still_missing.append(c)
            if still_missing:
                self._fetch_minutes_history_batch(session_id, still_missing, d8)
                with self._lock:
                    for c in still_missing:
                        if (c, d8) in bucket.minute_1m:
                            loaded += 1
        return loaded

    # ------------------------------------------------------------ 09:15–09:25 集合竞价 & 880009 精确昨收

    def get_auction_day(
        self,
        session_id: str | None,
        ts_code: str,
        date8: str,
    ) -> tuple[AuctionPointTuple, ...]:
        """获取单票单日 09:15–09:25 集合竞价紧凑元组序列（零落盘、严滤尾盘竞价、空结果负缓存）。"""
        norm = glb_to_ts(ts_code)
        d8 = _norm_d8(date8)
        if not norm or not d8:
            return ()

        bucket = self._bucket(session_id)
        key = (norm, d8)
        with self._lock:
            if key in bucket.auction:
                return bucket.auction.get(key) or ()

        if not self.has_hist_call():
            return ()

        gap = self.trading_days_gap(d8)
        # 历史指数无竞价（仅最新交易日 gap==0 部分指数有）；个股/ETF 最多回溯 ~338 交易日
        if (is_index_code(norm) and gap > 0) or gap > _AUCTION_MAX_GAP:
            with self._lock:
                bucket.auction.put(key, ())
            return ()

        glb = ts_to_glb(norm)
        iso = _d8_iso(d8)
        if not glb or not iso:
            with self._lock:
                bucket.auction.put(key, ())
            return ()

        res = self.hist_call("auctions.series", glb, iso)
        pts = getattr(res, "points", None) or ()
        parsed: list[AuctionPointTuple] = []
        for pt in pts:
            tl_raw = str(getattr(pt, "time_label", None) or getattr(pt, "time", "") or "").strip()
            if len(tl_raw) == 5 and tl_raw[2] == ":":
                tl = tl_raw + ":00"
            elif len(tl_raw) >= 8 and tl_raw[2] == ":" and tl_raw[5] == ":":
                tl = tl_raw[:8]
            else:
                continue
            # 严禁包含 14:57–15:00 尾盘竞价（防未来函数泄露）
            if not ("09:15:00" <= tl <= "09:25:59"):
                continue
            try:
                px = round(float(getattr(pt, "price", 0.0) or 0.0), 3)
            except (TypeError, ValueError):
                continue
            if px <= 0:
                continue
            mv_raw = getattr(pt, "matched_volume", None)
            if mv_raw is None:
                mv_raw = getattr(pt, "volume", 0.0)
            try:
                mv = round(max(0.0, float(mv_raw or 0.0)), 2)
            except (TypeError, ValueError):
                mv = 0.0
            um_raw = getattr(pt, "unmatched_volume", None)
            if um_raw is None:
                um_raw = getattr(pt, "unmatched", None)
            try:
                umv = None if um_raw is None else round(max(0.0, float(um_raw)), 2)
            except (TypeError, ValueError):
                umv = None
            ud_raw = getattr(pt, "unmatched_direction_raw", None)
            if ud_raw is None:
                ud_raw = getattr(pt, "un_dir", None)
            try:
                udir = None if ud_raw is None else int(ud_raw)
            except (TypeError, ValueError):
                udir = None
            parsed.append((tl, px, mv, umv, udir))

        parsed.sort(key=lambda x: x[0])
        out = tuple(parsed)
        with self._lock:
            bucket.auction.put(key, out)
        return out

    def get_880009_prev_close(
        self,
        session_id: str | None,
        date8: str,
    ) -> float | None:
        """获取 sh880009 当日精确基准 prev_close（兼容 2026-11-30 制度改为每日重置 1000.0 的跳变）。"""
        d8 = _norm_d8(date8)
        if not d8:
            return None
        bucket = self._bucket(session_id)
        kv_key = f"pc_880009:{d8}"
        with self._lock:
            if kv_key in bucket.kv:
                val = bucket.kv[kv_key]
                return float(val) if val is not None else None
            hit_1m = bucket.minute_1m.get(("880009.SH", d8))
            if hit_1m is not None and hit_1m[1] is not None and float(hit_1m[1]) > 0:
                pc_hit = round(float(hit_1m[1]), 4)
                bucket.kv[kv_key] = pc_hit
                return pc_hit

        pc: float | None = None
        if self.has_hist_call():
            iso = _d8_iso(d8)
            res = self.hist_call("minutes.history", "sh880009", iso)
            mser = None
            if isinstance(res, dict):
                mser = res.get("sh880009") or res.get("880009.SH") or next(iter(res.values()), None)
            else:
                mser = res
            pc_raw = getattr(mser, "prev_close", None) if mser is not None else None
            if pc_raw is None and isinstance(mser, dict):
                pc_raw = mser.get("prev_close")
            try:
                if pc_raw is not None and float(pc_raw) > 0:
                    pc = round(float(pc_raw), 4)
            except (TypeError, ValueError):
                pc = None

        if pc is None:
            if d8 >= "20261130":
                pc = 1000.0
            else:
                prev_bars = self.get_daily_pit(session_id, "880009.SH", d8, limit=2, adjust="raw", strict_before=True)
                if prev_bars and float(prev_bars[-1].get("raw_close") or 0.0) > 0:
                    pc = round(float(prev_bars[-1]["raw_close"]), 4)

        with self._lock:
            bucket.kv[kv_key] = pc
        return pc

    # ------------------------------------------------------------ PIT 防未来除权日线

    def batch_load_daily_raw(
        self,
        session_id: str | None,
        codes: Iterable[str],
        *,
        count: int = 120,
    ) -> int:
        """批量拉取不复权日线进 session.daily_raw LRU（不破坏已有更长序列）。"""
        if not self.has_hist_call():
            return 0
        norm_codes = list(dict.fromkeys(glb_to_ts(c) for c in codes if glb_to_ts(c)))
        bucket = self._bucket(session_id)
        need_glbs: list[str] = []
        glb_to_norm: dict[str, str] = {}
        loaded = 0
        req_cnt = max(10, min(800, int(count)))

        with self._lock:
            for c in norm_codes:
                hit = bucket.daily_raw.get(c)
                if hit is not None and len(hit) >= req_cnt:
                    loaded += 1
                    continue
                g = ts_to_glb(c)
                if g:
                    need_glbs.append(g)
                    glb_to_norm[g] = c

        for i in range(0, len(need_glbs), 40):
            chunk = need_glbs[i: i + 40]
            arg: Any = chunk[0] if len(chunk) == 1 else chunk
            res = self.hist_call("bars.get", arg, period="day", count=req_cnt, adjust=None)
            bmap = _extract_bars_map(res, fallback_glb=chunk[0] if len(chunk) == 1 else None)
            if not bmap:
                continue
            with self._lock:
                for g_key, bars in bmap.items():
                    norm_c = glb_to_norm.get(g_key) or glb_to_ts(g_key)
                    dec = price_decimals(norm_c)
                    is_br = norm_c in BREADTH_CODES
                    parsed = [pt for b in bars if (pt := _parse_bar_to_daily_tuple(b, dec, allow_zero=is_br)) is not None]
                    parsed.sort(key=lambda x: x[0])
                    if parsed:
                        existing = bucket.daily_raw.get(norm_c) or ()
                        if len(existing) > len(parsed):
                            by_d = {r[0]: r for r in existing}
                            for r in parsed:
                                by_d[r[0]] = r
                            merged = tuple(by_d[k] for k in sorted(by_d))
                            bucket.daily_raw.put(norm_c, merged)
                        else:
                            bucket.daily_raw.put(norm_c, tuple(parsed))
                        loaded += 1
        return loaded

    def _ensure_daily_raw_reaches(
        self,
        session_id: str | None,
        ts_code: str,
        as_of_date: str,
        limit: int,
    ) -> tuple[DailyBarTuple, ...]:
        """确保 daily_raw 覆盖到 as_of_date 及之前至少 limit 根（远古历史自动按 start 翻页）。"""
        norm = glb_to_ts(ts_code)
        d8 = _norm_d8(as_of_date)
        bucket = self._bucket(session_id)
        with self._lock:
            cached: tuple[DailyBarTuple, ...] = bucket.daily_raw.get(norm) or ()
        if cached:
            before_cnt = bisect.bisect_right([r[0] for r in cached], d8)
            if before_cnt >= limit or (cached[0][0] <= d8 and len(cached) >= limit and before_cnt > 0 and self.trading_days_gap(d8) < 600):
                return cached
        if not self.has_hist_call():
            return cached

        glb = ts_to_glb(norm)
        if not glb:
            return cached
        dec = price_decimals(norm)
        gap = self.trading_days_gap(d8)
        target_total = max(limit + 30, gap + limit + 20)
        by_d: dict[str, DailyBarTuple] = {r[0]: r for r in cached}

        offset = 0
        max_pages = 8
        for _ in range(max_pages):
            take = min(800, max(120, target_total - offset))
            res = self.hist_call("bars.get", glb, period="day", start=offset, count=take, adjust=None)
            bars = list(getattr(res, "bars", ()) or ()) if res is not None else []
            if not bars:
                break
            is_br = norm in BREADTH_CODES
            for b in bars:
                pt = _parse_bar_to_daily_tuple(b, dec, allow_zero=is_br)
                if pt is not None:
                    by_d[pt[0]] = pt
            ordered_dates = sorted(by_d)
            if ordered_dates and bisect.bisect_right(ordered_dates, d8) >= limit:
                break
            if len(bars) < take:
                break
            offset += take

        merged = tuple(by_d[k] for k in sorted(by_d))
        if merged:
            with self._lock:
                bucket.daily_raw.put(norm, merged)
        return merged

    def get_adj_factors(self, session_id: str | None, ts_code: str) -> tuple[AdjFactorTuple, ...]:
        """读取并缓存个股全历史除权因子（按 ex_date 升序），指数返回空元组。"""
        norm = glb_to_ts(ts_code)
        if not norm or is_index_code(norm):
            return ()
        bucket = self._bucket(session_id)
        with self._lock:
            hit = bucket.adj_factors.get(norm)
            if hit is not None:
                return hit
        if not self.has_hist_call():
            return ()
        glb = ts_to_glb(norm)
        if not glb:
            return ()
        res = self.hist_call("corporate.adjustment_factors", glb)
        items = getattr(res, "items", None) or ()
        parsed: list[AdjFactorTuple] = []
        for it in items:
            ex_d = _norm_d8(getattr(it, "date", None))
            if not ex_d:
                continue
            try:
                sc = float(getattr(it, "qfq_scale", 1.0))
                off = float(getattr(it, "qfq_offset", 0.0))
            except (TypeError, ValueError):
                continue
            parsed.append((ex_d, sc, off))
        parsed.sort(key=lambda x: x[0])
        out = tuple(parsed)
        if res is not None:
            with self._lock:
                bucket.adj_factors.put(norm, out)
        return out

    def get_daily_pit(
        self,
        session_id: str | None,
        ts_code: str,
        as_of_date: str,
        *,
        limit: int = 120,
        adjust: str = "qfq_at_asof",
        strict_before: bool = False,
        anchor_date: str | None = None,
    ) -> list[dict[str, Any]]:
        """经 hist_call 获取日线并严格按 as_of_date 重锚定前复权（彻底堵住未来除权泄露）。"""
        norm = glb_to_ts(ts_code)
        d8 = _norm_d8(as_of_date)
        if not norm or not d8:
            return []
        anc8 = _norm_d8(anchor_date) or d8
        raw_all = self._ensure_daily_raw_reaches(session_id, norm, d8, max(1, int(limit)))
        if not raw_all:
            return []

        filtered = [r for r in raw_all if (r[0] < d8 if strict_before else r[0] <= d8)]
        if not filtered:
            return []
        sliced = filtered[-max(1, int(limit)):]
        dec = price_decimals(norm)

        factors: tuple[AdjFactorTuple, ...] = ()
        if adjust in ("qfq_at_asof", "qfq_latest") and not is_index_code(norm):
            factors = self.get_adj_factors(session_id, norm)
        s_anc, b_anc = _factor_at_date(factors, anc8) if adjust == "qfq_at_asof" else (1.0, 0.0)

        out: list[dict[str, Any]] = []
        for bd, ro, rh, rl, rc, vol_sh, amt in sliced:
            sc, off = _factor_at_date(factors, bd)
            if adjust == "qfq_at_asof":
                ao = reanchor_qfq_price(ro, sc, off, s_anc, b_anc, dec)
                ah = reanchor_qfq_price(rh, sc, off, s_anc, b_anc, dec)
                al = reanchor_qfq_price(rl, sc, off, s_anc, b_anc, dec)
                ac = reanchor_qfq_price(rc, sc, off, s_anc, b_anc, dec)
            elif adjust == "qfq_latest":
                ao = round(ro * sc + off, dec)
                ah = round(rh * sc + off, dec)
                al = round(rl * sc + off, dec)
                ac = round(rc * sc + off, dec)
            else:
                ao, ah, al, ac = ro, rh, rl, rc
            out.append({
                "trade_date": bd,
                "open": ao,
                "high": ah,
                "low": al,
                "close": ac,
                "raw_open": ro,
                "raw_high": rh,
                "raw_low": rl,
                "raw_close": rc,
                "volume": vol_sh,
                "amount": amt,
                "qfq_scale": sc,
                "qfq_offset": off,
                "synthesized": False,
            })
        return out

    def get_forward_dates_online(
        self,
        session_id: str | None,
        ts_code: str,
        start_date: str,
        max_days: int = 35,
    ) -> list[dict[str, Any]]:
        """供道场训练读取 > start_date 的后续真实日线（未复权）。"""
        norm = glb_to_ts(ts_code)
        s8 = _norm_d8(start_date)
        if not norm or not s8:
            return []
        raw_all = self._ensure_daily_raw_reaches(session_id, norm, s8, 60)
        fut = [r for r in raw_all if r[0] > s8][: max(1, int(max_days))]
        return [
            {
                "trade_date": bd,
                "open": ro, "high": rh, "low": rl, "close": rc,
                "raw_open": ro, "raw_high": rh, "raw_low": rl, "raw_close": rc,
                "volume": vol_sh, "amount": amt,
            }
            for bd, ro, rh, rl, rc, vol_sh, amt in fut
        ]

    # ------------------------------------------------------------ 战役切日一次性批量预热

    def prewarm_day(
        self,
        session_id: str | None,
        date8: str,
        watch_codes: Iterable[str] | None = None,
        *,
        prev_date8: str | None = None,
    ) -> dict[str, Any]:
        """进入历史日时一次性批量预热 10 大指数 + 880005/880006 今昨 2 日 1m + 持仓/自选股当日 1m。"""
        t0 = time.perf_counter()
        d8 = _norm_d8(date8)
        if not d8:
            return {"ok": False, "elapsed_ms": 0.0, "indices_loaded": 0, "watch_loaded": 0}

        prev_d8 = _norm_d8(prev_date8) if prev_date8 else self.prev_trading_date_online(d8)
        idx_all = list(INDEX_CODES_10) + list(BREADTH_CODES)
        day_pair = [x for x in (prev_d8, d8) if x]

        idx_loaded = self.batch_load_1m_days(session_id, idx_all, day_pair)
        # 顺带预热指数最近日线 + 缓存 sh880009 精确基准 prev_close（防 2026-11-30 制度跳变坑）
        if self.has_hist_call():
            gap = self.trading_days_gap(d8)
            self.batch_load_daily_raw(session_id, idx_all, count=min(800, max(30, gap + 15)))
            try:
                self.get_880009_prev_close(session_id, d8)
            except Exception:  # noqa: BLE001
                pass

        watch_norm = [
            glb_to_ts(c) for c in (watch_codes or ())
            if glb_to_ts(c) and glb_to_ts(c) not in idx_all
        ][:40]
        watch_loaded = self.batch_load_1m_days(session_id, watch_norm, [d8]) if watch_norm else 0

        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "ok": True,
            "date8": d8,
            "prev_date8": prev_d8,
            "indices_loaded": idx_loaded,
            "watch_loaded": watch_loaded,
            "elapsed_ms": elapsed,
        }
