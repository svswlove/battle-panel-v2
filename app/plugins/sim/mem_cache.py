# -*- coding: utf-8 -*-
"""app/plugins/sim/mem_cache.py · 纯内存零落盘 LRU 回放数据枢纽（~25MB RAM 上限）。"""
from __future__ import annotations

import bisect
import datetime as _dt
import threading
import time
from collections import OrderedDict
from operator import itemgetter
from pathlib import Path
from typing import Any, Iterable, Iterator

try:
    import pyarrow as _pa
    import pyarrow.parquet as _pq
except ImportError:  # pragma: no cover
    _pa = _pq = None  # type: ignore[assignment]

from app.plugins.sim.matching import normalize_ts_code, price_decimals

__all__ = [
    "BREADTH_CODES", "INDEX_CODES_10", "INDEX_NAMES", "SimMemCache",
    "adjust_ohlc", "daily_bar_dict", "date8_to_iso", "glb_to_ts", "is_index_code",
    "norm_date8", "parse_hhmm", "reanchor_qfq_price", "resolve_parquet_file", "ts_to_glb",
]

INDEX_NAMES: dict[str, str] = {
    "880008.SH": "全A等权", "000001.SH": "上证指数", "399001.SZ": "深证成指",
    "399006.SZ": "创业板指", "000688.SH": "科创50", "000016.SH": "上证50",
    "000300.SH": "沪深300", "000905.SH": "中证500", "000852.SH": "中证1000",
    "399303.SZ": "中证2000", "399106.SZ": "深证综指",
    "880005.SH": "全A涨跌家数", "880006.SH": "全A涨跌停", "880009.SH": "全A中位涨跌",
}
INDEX_CODES_10: tuple[str, ...] = tuple(INDEX_NAMES)[:10]
BREADTH_CODES: tuple[str, ...] = ("880005.SH", "880006.SH", "880009.SH")

_BARS_1M_MAX_GAP, _BREADTH_1M_MAX_GAP, _AUCTION_MAX_GAP = 95, 90, 340
_DEFAULT_1M_LIMIT, _DEFAULT_5M_LIMIT, _DEFAULT_DAILY_LIMIT, _DEFAULT_AUCTION_LIMIT = 256, 128, 512, 128
_KEY0 = itemgetter(0)

MinuteBarTuple = tuple[int, float, float, float, float, float, float]
DailyBarTuple = tuple[str, float, float, float, float, float, float]
AdjFactorTuple = tuple[str, float, float]
AuctionPointTuple = tuple[str, float, float, float | None, int | None]


def norm_date8(value: Any) -> str:
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def date8_to_iso(date8: str) -> str:
    d = norm_date8(date8)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""


def parse_hhmm(val: Any) -> int:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        iv = int(val)
        return iv if iv <= 2400 else int(str(iv)[:4])
    s = str(val or "").strip()
    if ":" in s:
        parts = s.split(":")
        try:
            return int(parts[0]) * 100 + (int(parts[1]) if len(parts) > 1 else 0)
        except ValueError:
            return 1500
    digits = "".join(ch for ch in s if ch.isdigit())
    return int(digits[:4]) if len(digits) >= 4 else (int(digits) if digits else 1500)


_norm_d8, _d8_iso, _parse_hm = norm_date8, date8_to_iso, parse_hhmm


def _field(obj: Any, *keys: str, default: Any = None) -> Any:
    is_dict = isinstance(obj, dict)
    for k in keys:
        if (val := obj.get(k) if is_dict else getattr(obj, k, None)) is not None:
            return val
    return default


def _rows_of(res: Any) -> Iterable[Any]:
    return getattr(res, "records", None) or getattr(res, "rows", None) or (res if isinstance(res, (list, tuple)) else ())


def _num(val: Any, cast: type = float, default: Any = None, dec: int | None = None, min_val: float | None = None) -> Any:
    if val is None:
        return default
    try:
        v = cast(val)
    except (TypeError, ValueError):
        return default
    if min_val is not None:
        v = max(min_val, v)
    return round(v, dec) if dec is not None else v


def glb_to_ts(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8 and low[2:8].isdigit():
        return f"{low[2:8]}.{low[:2].upper()}"
    return normalize_ts_code(s)


def ts_to_glb(raw: Any) -> str | None:
    s = str(raw or "").strip()
    if not s:
        return None
    low = s.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8 and low[2:8].isdigit():
        return low[:8]
    body, _, sfx = normalize_ts_code(s).partition(".")
    return (sfx.lower() + body) if (len(body) == 6 and body.isdigit() and sfx in ("SH", "SZ", "BJ")) else None


def is_index_code(code: Any) -> bool:
    """严格后缀判据区分指数与同名个股（000001.SH 上证指数 vs 000001.SZ 平安银行）。"""
    body, _, sfx = glb_to_ts(code).partition(".")
    if len(body) != 6 or not body.isdigit():
        return False
    return body.startswith(("000", "880", "881")) if sfx == "SH" else (body.startswith("399") if sfx == "SZ" else (not sfx and body.startswith(("880", "881"))))


def resolve_parquet_file(pdir: Path | None, ts_code: str) -> Path | None:
    if pdir is None or not pdir.is_dir() or not (norm := glb_to_ts(ts_code)) or is_index_code(norm):
        return None
    c6, raw_clean = norm.partition(".")[0], str(ts_code or "").strip().upper()
    cands = [f"{norm}.parquet"]
    if raw_clean and "." in raw_clean and f"{raw_clean}.parquet" not in cands:
        cands.append(f"{raw_clean}.parquet")
    cands.append(f"{c6}.parquet")
    return next((p for c in cands if (p := pdir / c).is_file()), None)


def reanchor_qfq_price(
    raw_price: float, s_d: float | None, b_d: float | None,
    s_anchor: float | None, b_anchor: float | None, decimals: int = 2,
) -> float:
    sd, bd = (1.0 if s_d is None else float(s_d)), (0.0 if b_d is None else float(b_d))
    sa = 1.0 if (s_anchor is None or float(s_anchor) == 0.0) else float(s_anchor)
    ba = 0.0 if b_anchor is None else float(b_anchor)
    return round(float(raw_price) * (sd / sa) + (bd - ba) / sa, decimals)


def adjust_ohlc(
    ro: float, rh: float, rl: float, rc: float,
    sc: float | None, off: float | None,
    s_anc: float, b_anc: float, adjust: str, dec: int,
) -> tuple[float, float, float, float]:
    if adjust == "qfq_at_asof":
        return tuple(reanchor_qfq_price(p, sc, off, s_anc, b_anc, dec) for p in (ro, rh, rl, rc))  # type: ignore[return-value]
    if adjust == "qfq_latest":
        sd, bd = (1.0 if sc is None else float(sc)), (0.0 if off is None else float(off))
        return tuple(round(p * sd + bd, dec) for p in (ro, rh, rl, rc))  # type: ignore[return-value]
    return ro, rh, rl, rc


def daily_bar_dict(
    bd: str, ao: float, ah: float, al: float, ac: float,
    ro: float, rh: float, rl: float, rc: float,
    vol_sh: float, amt: float, sc: float | None = None, off: float | None = None, *, with_meta: bool = True,
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "trade_date": bd, "open": ao, "high": ah, "low": al, "close": ac,
        "raw_open": ro, "raw_high": rh, "raw_low": rl, "raw_close": rc,
        "volume": vol_sh, "amount": amt,
    }
    if with_meta:
        d["qfq_scale"] = 1.0 if sc is None else float(sc)
        d["qfq_offset"] = 0.0 if off is None else float(off)
        d["synthesized"] = False
    return d


def _factor_at_date(factors: tuple[AdjFactorTuple, ...], d8: str) -> tuple[float, float]:
    if not factors or not d8:
        return 1.0, 0.0
    idx = bisect.bisect_right(factors, d8, key=_KEY0)
    return (factors[idx][1], factors[idx][2]) if idx < len(factors) else (1.0, 0.0)


def _parse_bar(bar: Any, dec: int, *, daily: bool, allow_zero: bool = False) -> Any:
    t = getattr(bar, "time", None)
    if not hasattr(t, "strftime"):
        return None
    try:
        o, h, l, c = (round(float(getattr(bar, k, 0.0) or 0.0), dec) for k in ("open", "high", "low", "close"))
    except (TypeError, ValueError):
        return None
    if min(o, h, l, c) < 0 or (not allow_zero and max(o, h, l, c) <= 0):
        return None
    vl_raw = getattr(bar, "volume_lots", None)
    amt = round(float(getattr(bar, "amount", 0.0) or 0.0), 2)
    if daily:
        vol_sh = float(vl_raw or 0.0) * 100.0 if vl_raw is not None else float(getattr(bar, "volume", 0.0) or 0.0)
        return (t.strftime("%Y%m%d"), o, h, l, c, round(vol_sh, 2), amt)
    vl = float(vl_raw or 0.0) if vl_raw is not None else float(getattr(bar, "volume", 0.0) or 0.0) / 100.0
    return t.strftime("%Y%m%d"), (t.hour * 100 + t.minute, o, h, l, c, round(vl, 2), amt)


class _LRU:
    def __init__(self, max_items: int) -> None:
        self._max, self._d = max(1, int(max_items)), OrderedDict()

    def get(self, key: Any, default: Any = None) -> Any:
        if key not in self._d:
            return default
        self._d.move_to_end(key)
        return self._d[key]

    def put(self, key: Any, value: Any) -> None:
        if key in self._d:
            self._d.move_to_end(key)
        self._d[key] = value
        while len(self._d) > self._max:
            self._d.popitem(last=False)

    def __contains__(self, key: Any) -> bool:
        return key in self._d

    def clear(self) -> None:
        self._d.clear()

    def __len__(self) -> int:
        return len(self._d)


class _SessionBucket:
    def __init__(self, limit_1m: int = _DEFAULT_1M_LIMIT, limit_daily: int = _DEFAULT_DAILY_LIMIT) -> None:
        self.minute_1m, self.minute_5m = _LRU(limit_1m), _LRU(_DEFAULT_5M_LIMIT)
        self.daily_raw, self.adj_factors = _LRU(limit_daily), _LRU(limit_daily)
        self.auction, self.kv = _LRU(_DEFAULT_AUCTION_LIMIT), {}

    def clear(self) -> None:
        for s in (self.minute_1m, self.minute_5m, self.daily_raw, self.adj_factors, self.auction, self.kv):
            s.clear()


class SimMemCache:
    """按 session_id 隔离的纯内存零落盘 LRU 数据枢纽。"""

    def __init__(
        self, ctx: Any = None, *, parquet_dirs: dict[str, Path] | None = None,
        limit_1m: int = _DEFAULT_1M_LIMIT, limit_daily: int = _DEFAULT_DAILY_LIMIT,
    ) -> None:
        self.ctx = ctx
        self._parquet_override = dict(parquet_dirs or {})
        self._limit_1m, self._limit_daily = limit_1m, limit_daily
        self._lock = threading.RLock()
        self._sessions: dict[str, _SessionBucket] = {}
        self._workdays: list[str] | None = None
        self._names_online: dict[str, str] | None = None
        self._hs300_members: list[tuple[str, str]] | None = None

    def _bucket(self, session_id: str | None) -> _SessionBucket:
        sid = str(session_id or "default").strip() or "default"
        with self._lock:
            if (b := self._sessions.get(sid)) is None:
                if len(self._sessions) >= 4:
                    self._sessions.pop(next(iter(self._sessions)), None)
                b = self._sessions[sid] = _SessionBucket(self._limit_1m, self._limit_daily)
            return b

    def clear(self, session_id: str | None = None) -> None:
        with self._lock:
            if session_id is None:
                for b in self._sessions.values():
                    b.clear()
                self._sessions.clear()
            elif (b := self._sessions.pop(str(session_id or "default").strip() or "default", None)) is not None:
                b.clear()

    def stats(self, session_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            n_sess = len(self._sessions)
            if session_id is not None:
                if (b := self._sessions.get(str(session_id))) is None:
                    return {"sessions": n_sess, "minute_1m": 0, "daily_raw": 0, "adj_factors": 0, "auction": 0}
                return {
                    "sessions": n_sess, "minute_1m": len(b.minute_1m), "minute_5m": len(b.minute_5m),
                    "daily_raw": len(b.daily_raw), "adj_factors": len(b.adj_factors),
                    "auction": len(b.auction), "kv_keys": list(b.kv.keys()),
                }
            vals = self._sessions.values()
            return {"sessions": n_sess, **{k: sum(len(getattr(b, k)) for b in vals) for k in ("minute_1m", "daily_raw", "adj_factors", "auction")}}

    def get_kv(self, session_id: str | None, key: str) -> Any:
        b = self._bucket(session_id)
        with self._lock:
            return b.kv.get(key)

    def put_kv(self, session_id: str | None, key: str, value: Any) -> None:
        b = self._bucket(session_id)
        with self._lock:
            b.kv[key] = value

    def _hist_call_fn(self) -> Any | None:
        fn = getattr(getattr(self.ctx, "quotes", None), "hist_call", None)
        return fn if callable(fn) else None

    def hist_call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        if (fn := self._hist_call_fn()) is None:
            return None
        try:
            return fn(fn_name, *args, **kwargs)
        except PermissionError:
            raise
        except Exception:  # noqa: BLE001
            return None

    def has_hist_call(self) -> bool:
        return self._hist_call_fn() is not None

    def _iter_hist_batch(
        self, api: str, ts_codes: Iterable[str], step: int, *args: Any, bars_only: bool = False, **kwargs: Any
    ) -> Iterator[tuple[str, Any]]:
        glbs: list[str] = []
        glb_to_norm: dict[str, str] = {}
        for ts in ts_codes:
            if (g := ts_to_glb(ts)) and g not in glb_to_norm:
                glbs.append(g)
                glb_to_norm[g] = glb_to_ts(ts)
        for i in range(0, len(glbs), step):
            chunk = glbs[i: i + step]
            res = self.hist_call(api, chunk[0] if len(chunk) == 1 else chunk, *args, **kwargs)
            if res is None:
                continue
            items = res.items() if isinstance(res, dict) else ([(chunk[0], res)] if len(chunk) == 1 else [])
            for k, v in items:
                if v is None and not bars_only:
                    continue
                yield glb_to_norm.get(str(k).lower()) or glb_to_ts(k), (list(getattr(v, "bars", ()) or ()) if (bars_only and v is not None) else ([] if bars_only else v))

    def _get_parquet_dir(self, name: str) -> Path | None:
        if name in self._parquet_override:
            return p if (p := self._parquet_override[name]).is_dir() else None
        if callable(fn := getattr(self.ctx, "parquet_dir", None)):
            try:
                return p if (p := Path(fn(name))).is_dir() else None
            except Exception:  # noqa: BLE001
                return None
        return None

    # ------------------------------------------------------------ 在线交易日历 & 名录

    def get_workdays(self) -> list[str]:
        with self._lock:
            if self._workdays is not None:
                return list(self._workdays)
        today = _dt.date.today()
        s_iso, e_iso = f"{today.year - 7}-01-01", (today + _dt.timedelta(days=5)).isoformat()
        raw = self.hist_call("workdays.trading_days", s_iso, e_iso) or self.hist_call("workdays.range", s_iso, e_iso)
        days = sorted({d8 for item in (raw if isinstance(raw, (list, tuple)) else ()) if (d8 := norm_date8(item))})
        if days:
            with self._lock:
                self._workdays = days
        return days

    def trading_days_gap(self, date8: str) -> int:
        if not (d8 := norm_date8(date8)):
            return 9999
        if (days := self.get_workdays()) and (past_cnt := bisect.bisect_right(days, _dt.date.today().strftime("%Y%m%d"))) > 0:
            return max(0, past_cnt - bisect.bisect_right(days, d8, 0, past_cnt))
        try:
            return int(max(0, (_dt.date.today() - _dt.datetime.strptime(d8, "%Y%m%d").date()).days) * 5 / 7)
        except ValueError:
            return 9999

    def _adj_trading_date_online(self, date8: str, *, is_next: bool) -> str:
        if not (d8 := norm_date8(date8)):
            return ""
        if (days := self.get_workdays()):
            if is_next and (idx := bisect.bisect_right(days, d8)) < len(days):
                return days[idx]
            if not is_next and (idx := bisect.bisect_left(days, d8)) > 0:
                return days[idx - 1]
        return norm_date8(self.hist_call("workdays.next_trading_day" if is_next else "workdays.prev_trading_day", date8_to_iso(d8)))

    def prev_trading_date_online(self, date8: str) -> str:
        return self._adj_trading_date_online(date8, is_next=False)

    def next_trading_date_online(self, date8: str) -> str:
        return self._adj_trading_date_online(date8, is_next=True)

    def get_online_stock_names(self) -> dict[str, str]:
        with self._lock:
            if self._names_online is not None:
                return self._names_online
        merged = {ts.split(".")[0]: nm for ts, nm in INDEX_NAMES.items()}
        for raw in (self.hist_call("codes.latest_stock_list"), self.hist_call("codes.etfs", "sh"), self.hist_call("codes.etfs", "sz")):
            for r in _rows_of(raw):
                if (c := _field(r, "code")) and (n := _field(r, "name")):
                    merged[str(c).strip()[-6:]] = str(n).strip()
        if len(merged) > len(INDEX_NAMES):
            with self._lock:
                self._names_online = merged
        return merged

    def get_hs300_members(self) -> list[tuple[str, str]]:
        with self._lock:
            if self._hs300_members is not None:
                return list(self._hs300_members)
        out, seen = [], set()
        for r in _rows_of(self.hist_call("helpers.index_members", "sh000300")):
            if (ts := glb_to_ts(_field(r, "full_code", "code") or "")) and ts not in seen:
                seen.add(ts)
                out.append((ts, str(_field(r, "name") or "")))
        if out:
            with self._lock:
                self._hs300_members = out
        return out

    # ------------------------------------------------------------ 本地 Parquet 单日直读（列裁剪+防串台）

    def _read_local_parquet_day(self, dir_key: str, ts_code: str, date8: str) -> tuple[MinuteBarTuple, ...] | None:
        if _pq is None or _pa is None or (fpath := resolve_parquet_file(self._get_parquet_dir(dir_key), ts_code)) is None:
            return None
        try:
            schema = _pq.ParquetFile(fpath).schema_arrow
            if "trade_date" not in schema.names:
                return None
            fval: Any = int(date8) if _pa.types.is_integer(schema.field("trade_date").type) else str(date8)
            want = [c for c in ("hhmm", "open", "high", "low", "close", "vol_lots", "volume", "amount") if c in schema.names]
            tbl = _pq.read_table(fpath, columns=want, filters=[("trade_date", "==", fval)])
        except Exception:  # noqa: BLE001
            return None
        if (n := tbl.num_rows) == 0:
            return None
        dec, z = price_decimals(ts_code), [None] * n
        cols = {c: tbl.column(c).to_pylist() for c in want}
        parsed: list[MinuteBarTuple] = []
        for hm_r, o_r, h_r, l_r, c_r, vl_r, v_r, a_r in zip(
            cols.get("hhmm", z), cols.get("open", z), cols.get("high", z), cols.get("low", z),
            cols.get("close", z), cols.get("vol_lots", z), cols.get("volume", z), cols.get("amount", z),
        ):
            o, h, l, c = round(float(o_r or 0.0), dec), round(float(h_r or 0.0), dec), round(float(l_r or 0.0), dec), round(float(c_r or 0.0), dec)
            if min(o, h, l, c) <= 0:
                continue
            vl = float(vl_r) if vl_r is not None else float(v_r or 0.0) / 100.0
            parsed.append((parse_hhmm(hm_r), o, h, l, c, round(vl, 2), round(float(a_r or 0.0), 2)))
        parsed.sort(key=_KEY0)
        return tuple(parsed) if parsed else None

    # ------------------------------------------------------------ 1m / 5m 历史三级无缝路由

    def _fetch_bars_1m_batch(self, session_id: str | None, ts_codes: list[str], target_dates: list[str], gap_days: int) -> None:
        if not target_dates or not self.has_hist_call():
            return
        start_off, count = max(0, gap_days * 240 - 120), min(780, max(480, (max(1, len(set(target_dates))) + 1) * 240 + 120))
        bucket = self._bucket(session_id)
        for norm_c, bars in self._iter_hist_batch("bars.get", ts_codes, 20, bars_only=True, period="1m", start=start_off, count=count):
            dec, is_br, by_day = price_decimals(norm_c), norm_c in BREADTH_CODES, {}
            for b in bars:
                if (pt := _parse_bar(b, dec, daily=False, allow_zero=is_br)) is not None:
                    by_day.setdefault(pt[0], []).append(pt[1])
            with self._lock:
                for d_key, pts in by_day.items():
                    pts.sort(key=_KEY0)
                    if len(pts) >= 200 or d_key in target_dates:
                        bucket.minute_1m.put((norm_c, d_key), ("1m", None, tuple(pts)))

    def _fetch_minutes_history_batch(self, session_id: str | None, ts_codes: list[str], date8: str) -> None:
        if not date8 or not self.has_hist_call():
            return
        bucket = self._bucket(session_id)
        for norm_c, mser in self._iter_hist_batch("minutes.history", ts_codes, 20, date8_to_iso(date8)):
            dec, is_idx = price_decimals(norm_c), is_index_code(norm_c)
            pc_v = _num(getattr(mser, "prev_close", None), dec=dec)
            pc = pc_v if (pc_v is not None and pc_v > 0) else None
            pts: list[MinuteBarTuple] = []
            for pt in (getattr(mser, "points", None) or ()):
                tl = str(_field(pt, "time_label", "time") or "")[:5]
                if len(tl) != 5 or tl[2] != ":":
                    continue
                px, vl = _num(getattr(pt, "price", 0.0) or 0.0, dec=dec), _num(getattr(pt, "volume", 0.0) or 0.0)
                if px is None or vl is None or px < 0:
                    continue
                amt = round(vl * 10000.0, 2) if (is_idx and vl > 0) else (round(px * vl * 100.0, 2) if (not is_idx and px > 0 and vl > 0) else 0.0)
                pts.append((parse_hhmm(tl), px, px, px, px, round(vl, 2), amt))
            pts.sort(key=_KEY0)
            with self._lock:
                if norm_c == "880009.SH" and pc is not None:
                    bucket.kv[f"pc_880009:{date8}"] = pc
                if pts:
                    bucket.minute_1m.put((norm_c, date8), ("1m_hist", pc, tuple(pts)))

    def get_5m_day(self, session_id: str | None, ts_code: str, date8: str) -> tuple[str, float | None, tuple[MinuteBarTuple, ...]]:
        norm, d8 = glb_to_ts(ts_code), norm_date8(date8)
        if not norm or not d8 or is_index_code(norm):
            return "none", None, ()
        bucket, key = self._bucket(session_id), (norm, d8)
        with self._lock:
            if (hit5 := bucket.minute_5m.get(key)) is not None:
                return hit5
        if (loc5 := self._read_local_parquet_day("tdx_5m", norm, d8)):
            entry5 = ("5m", None, loc5)
            with self._lock:
                bucket.minute_5m.put(key, entry5)
            return entry5
        return "none", None, ()

    def get_1m_day(
        self, session_id: str | None, ts_code: str, date8: str, *, allow_5m_fallback: bool = True
    ) -> tuple[str, float | None, tuple[MinuteBarTuple, ...]]:
        norm, d8 = glb_to_ts(ts_code), norm_date8(date8)
        if not norm or not d8:
            return "none", None, ()
        bucket, key = self._bucket(session_id), (norm, d8)
        with self._lock:
            if (hit := bucket.minute_1m.get(key)) is not None:
                return hit
        self.batch_load_1m_days(session_id, [norm], [d8])
        with self._lock:
            if (hit := bucket.minute_1m.get(key)) is not None:
                return hit
        return self.get_5m_day(session_id, norm, d8) if allow_5m_fallback else ("none", None, ())

    def batch_load_1m_days(self, session_id: str | None, codes: Iterable[str], dates: Iterable[str]) -> int:
        norm_codes = list(dict.fromkeys(c for x in codes if (c := glb_to_ts(x))))
        norm_dates = sorted({d for x in dates if (d := norm_date8(x))})
        if not norm_codes or not norm_dates:
            return 0
        bucket, missing_by_date, loaded = self._bucket(session_id), {d: [] for d in norm_dates}, 0
        for d8 in norm_dates:
            for c in norm_codes:
                with self._lock:
                    if (c, d8) in bucket.minute_1m:
                        loaded += 1
                        continue
                if not is_index_code(c) and (loc := self._read_local_parquet_day("tdx_1m", c, d8)):
                    with self._lock:
                        bucket.minute_1m.put((c, d8), ("1m", None, loc))
                    loaded += 1
                    continue
                missing_by_date[d8].append(c)
        if not self.has_hist_call():
            return loaded

        gaps = {d: self.trading_days_gap(d) for d in norm_dates}
        recent = [d for d in norm_dates if gaps[d] <= _BARS_1M_MAX_GAP]
        if recent and any(missing_by_date.values()):
            min_g, max_g = min(gaps[d] for d in recent), max(gaps[d] for d in recent)
            batches = [(recent, min_g)] if max_g - min_g <= 2 else [([d], gaps[d]) for d in recent]
            for d_list, g_req in batches:
                t2 = list(dict.fromkeys(
                    c for d in d_list for c in missing_by_date[d]
                    if gaps[d] <= (_BREADTH_1M_MAX_GAP if c in BREADTH_CODES else _BARS_1M_MAX_GAP)
                ))
                if t2:
                    self._fetch_bars_1m_batch(session_id, t2, d_list, gap_days=g_req)

        for d8 in norm_dates:
            with self._lock:
                still = [c for c in missing_by_date[d8] if (c, d8) not in bucket.minute_1m]
                loaded += len(missing_by_date[d8]) - len(still)
            if still:
                self._fetch_minutes_history_batch(session_id, still, d8)
                with self._lock:
                    loaded += sum(1 for c in still if (c, d8) in bucket.minute_1m)
        return loaded

    # ------------------------------------------------------------ 09:15–09:25 集合竞价 & 880009 昨收

    def get_auction_day(self, session_id: str | None, ts_code: str, date8: str) -> tuple[AuctionPointTuple, ...]:
        norm, d8 = glb_to_ts(ts_code), norm_date8(date8)
        if not norm or not d8:
            return ()
        bucket, key = self._bucket(session_id), (norm, d8)
        with self._lock:
            if key in bucket.auction:
                return bucket.auction.get(key) or ()
        if not self.has_hist_call():
            return ()
        gap, glb, iso = self.trading_days_gap(d8), ts_to_glb(norm), date8_to_iso(d8)
        parsed: list[AuctionPointTuple] = []
        if not ((is_index_code(norm) and gap > 0) or gap > _AUCTION_MAX_GAP or not glb or not iso):
            for pt in (getattr(self.hist_call("auctions.series", glb, iso), "points", None) or ()):
                tl_raw = str(_field(pt, "time_label", "time") or "").strip()
                tl = (tl_raw + ":00") if (len(tl_raw) == 5 and tl_raw[2] == ":") else (tl_raw[:8] if (len(tl_raw) >= 8 and tl_raw[2] == ":" and tl_raw[5] == ":") else "")
                if not ("09:15:00" <= tl <= "09:25:59") or (px := _num(_field(pt, "price", default=0.0), dec=3)) is None or px <= 0:
                    continue
                mv = _num(_field(pt, "matched_volume", "volume", default=0.0), default=0.0, dec=2, min_val=0.0) or 0.0
                umv = _num(_field(pt, "unmatched_volume", "unmatched"), dec=2, min_val=0.0)
                parsed.append((tl, px, mv, umv, _num(_field(pt, "unmatched_direction_raw", "un_dir"), cast=int)))
            parsed.sort(key=_KEY0)
        out = tuple(parsed)
        with self._lock:
            bucket.auction.put(key, out)
        return out

    def get_880009_prev_close(self, session_id: str | None, date8: str) -> float | None:
        if not (d8 := norm_date8(date8)):
            return None
        bucket, kv_key = self._bucket(session_id), f"pc_880009:{d8}"
        with self._lock:
            if kv_key in bucket.kv:
                return float(bucket.kv[kv_key]) if bucket.kv[kv_key] is not None else None
            if (hit := bucket.minute_1m.get(("880009.SH", d8))) is not None and hit[1] is not None and float(hit[1]) > 0:
                bucket.kv[kv_key] = round(float(hit[1]), 4)
                return bucket.kv[kv_key]

        pc: float | None = None
        if self.has_hist_call():
            res = self.hist_call("minutes.history", "sh880009", date8_to_iso(d8))
            mser = (res.get("sh880009") or res.get("880009.SH") or next(iter(res.values()), None)) if isinstance(res, dict) else res
            if (pc_v := _num(_field(mser, "prev_close") if mser is not None else None, dec=4)) is not None and pc_v > 0:
                pc = pc_v
        if pc is None:
            if d8 >= "20261130":
                pc = 1000.0
            elif (prev_bars := self.get_daily_pit(session_id, "880009.SH", d8, limit=2, adjust="raw", strict_before=True)) and float(prev_bars[-1].get("raw_close") or 0.0) > 0:
                pc = round(float(prev_bars[-1]["raw_close"]), 4)
        with self._lock:
            bucket.kv[kv_key] = pc
        return pc

    # ------------------------------------------------------------ PIT 防未来除权日线

    def _merge_daily(self, bucket: _SessionBucket, norm_c: str, parsed: list[DailyBarTuple]) -> None:
        existing = bucket.daily_raw.get(norm_c) or ()
        if len(existing) > len(parsed):
            by_d = {r[0]: r for r in existing}
            by_d.update({r[0]: r for r in parsed})
            bucket.daily_raw.put(norm_c, tuple(by_d[k] for k in sorted(by_d)))
        else:
            bucket.daily_raw.put(norm_c, tuple(parsed))

    def batch_load_daily_raw(self, session_id: str | None, codes: Iterable[str], *, count: int = 120) -> int:
        if not self.has_hist_call():
            return 0
        norm_codes = list(dict.fromkeys(c for x in codes if (c := glb_to_ts(x))))
        bucket, req_cnt, loaded, need = self._bucket(session_id), max(10, min(800, int(count))), 0, []
        with self._lock:
            for c in norm_codes:
                if (hit := bucket.daily_raw.get(c)) is not None and len(hit) >= req_cnt:
                    loaded += 1
                else:
                    need.append(c)
        for norm_c, bars in self._iter_hist_batch("bars.get", need, 40, bars_only=True, period="day", count=req_cnt, adjust=None):
            dec, is_br = price_decimals(norm_c), norm_c in BREADTH_CODES
            if (parsed := sorted((pt for b in bars if (pt := _parse_bar(b, dec, daily=True, allow_zero=is_br)) is not None), key=_KEY0)):
                with self._lock:
                    self._merge_daily(bucket, norm_c, parsed)
                loaded += 1
        return loaded

    def _ensure_daily_raw_reaches(self, session_id: str | None, ts_code: str, as_of_date: str, limit: int) -> tuple[DailyBarTuple, ...]:
        norm, d8, bucket = glb_to_ts(ts_code), norm_date8(as_of_date), self._bucket(session_id)
        with self._lock:
            cached: tuple[DailyBarTuple, ...] = bucket.daily_raw.get(norm) or ()
        if cached:
            before_cnt = bisect.bisect_right(cached, d8, key=_KEY0)
            if before_cnt >= limit or (cached[0][0] <= d8 and len(cached) >= limit and before_cnt > 0 and self.trading_days_gap(d8) < 600):
                return cached
        if not self.has_hist_call() or not (glb := ts_to_glb(norm)):
            return cached

        dec, is_br = price_decimals(norm), norm in BREADTH_CODES
        target_total, by_d, offset = max(limit + 30, self.trading_days_gap(d8) + limit + 20), {r[0]: r for r in cached}, 0
        for _ in range(8):
            take = min(800, max(120, target_total - offset))
            bars = list(getattr(self.hist_call("bars.get", glb, period="day", start=offset, count=take, adjust=None), "bars", ()) or ())
            if not bars:
                break
            for b in bars:
                if (pt := _parse_bar(b, dec, daily=True, allow_zero=is_br)) is not None:
                    by_d[pt[0]] = pt
            if bisect.bisect_right(sorted(by_d), d8) >= limit or len(bars) < take:
                break
            offset += take
        if (merged := tuple(by_d[k] for k in sorted(by_d))):
            with self._lock:
                bucket.daily_raw.put(norm, merged)
        return merged

    def get_adj_factors(self, session_id: str | None, ts_code: str) -> tuple[AdjFactorTuple, ...]:
        norm = glb_to_ts(ts_code)
        if not norm or is_index_code(norm):
            return ()
        bucket = self._bucket(session_id)
        with self._lock:
            if (hit := bucket.adj_factors.get(norm)) is not None:
                return hit
        if not self.has_hist_call() or not (glb := ts_to_glb(norm)):
            return ()
        res = self.hist_call("corporate.adjustment_factors", glb)
        out = tuple(sorted(
            (
                (ex_d, sc, off)
                for it in (getattr(res, "items", None) or ())
                if (ex_d := norm_date8(getattr(it, "date", None)))
                and (sc := _num(getattr(it, "qfq_scale", 1.0))) is not None
                and (off := _num(getattr(it, "qfq_offset", 0.0))) is not None
            ),
            key=_KEY0,
        ))
        if res is not None:
            with self._lock:
                bucket.adj_factors.put(norm, out)
        return out

    def get_daily_pit(
        self, session_id: str | None, ts_code: str, as_of_date: str, *,
        limit: int = 120, adjust: str = "qfq_at_asof", strict_before: bool = False, anchor_date: str | None = None,
    ) -> list[dict[str, Any]]:
        norm, d8 = glb_to_ts(ts_code), norm_date8(as_of_date)
        if not norm or not d8:
            return []
        anc8, lim = norm_date8(anchor_date) or d8, max(1, int(limit))
        raw_all = self._ensure_daily_raw_reaches(session_id, norm, d8, lim)
        cut = bisect.bisect_left(raw_all, d8, key=_KEY0) if strict_before else bisect.bisect_right(raw_all, d8, key=_KEY0)
        if cut <= 0:
            return []
        dec = price_decimals(norm)
        factors = self.get_adj_factors(session_id, norm) if (adjust in ("qfq_at_asof", "qfq_latest") and not is_index_code(norm)) else ()
        s_anc, b_anc = _factor_at_date(factors, anc8) if adjust == "qfq_at_asof" else (1.0, 0.0)
        return [
            daily_bar_dict(bd, *adjust_ohlc(ro, rh, rl, rc, *(sc_off := _factor_at_date(factors, bd)), s_anc, b_anc, adjust, dec), ro, rh, rl, rc, vol_sh, amt, *sc_off)
            for bd, ro, rh, rl, rc, vol_sh, amt in raw_all[max(0, cut - lim): cut]
        ]

    def get_forward_dates_online(self, session_id: str | None, ts_code: str, start_date: str, max_days: int = 35) -> list[dict[str, Any]]:
        norm, s8 = glb_to_ts(ts_code), norm_date8(start_date)
        if not norm or not s8:
            return []
        raw_all = self._ensure_daily_raw_reaches(session_id, norm, s8, 60)
        idx = bisect.bisect_right(raw_all, s8, key=_KEY0)
        return [daily_bar_dict(bd, ro, rh, rl, rc, ro, rh, rl, rc, vol_sh, amt, with_meta=False) for bd, ro, rh, rl, rc, vol_sh, amt in raw_all[idx: idx + max(1, int(max_days))]]

    def prewarm_day(
        self, session_id: str | None, date8: str, watch_codes: Iterable[str] | None = None, *, prev_date8: str | None = None
    ) -> dict[str, Any]:
        t0, d8 = time.perf_counter(), norm_date8(date8)
        if not d8:
            return {"ok": False, "elapsed_ms": 0.0, "indices_loaded": 0, "watch_loaded": 0}
        prev_d8 = norm_date8(prev_date8) if prev_date8 else self.prev_trading_date_online(d8)
        idx_all = list(INDEX_CODES_10) + list(BREADTH_CODES)
        idx_loaded = self.batch_load_1m_days(session_id, idx_all, [x for x in (prev_d8, d8) if x])
        if self.has_hist_call():
            self.batch_load_daily_raw(session_id, idx_all, count=min(800, max(30, self.trading_days_gap(d8) + 15)))
            try:
                self.get_880009_prev_close(session_id, d8)
            except Exception:  # noqa: BLE001
                pass
        idx_set = set(idx_all)
        watch_norm = [c for x in (watch_codes or ()) if (c := glb_to_ts(x)) and c not in idx_set][:40]
        return {
            "ok": True, "date8": d8, "prev_date8": prev_d8, "indices_loaded": idx_loaded,
            "watch_loaded": self.batch_load_1m_days(session_id, watch_norm, [d8]) if watch_norm else 0,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
