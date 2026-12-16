# -*- coding: utf-8 -*-
"""app/plugins/sim/market_data.py · 纯内存 eltdx + 可选本地库防剧透行情与环境引擎。

数据访问严格走 PluginContext 受控通道（ctx.quotes.hist_call / ctx.parquet_dir / ctx.db_read /
ctx.panel_json / ctx.json_read / ctx.text_dir / ctx.lib / ctx.output_read），
零直连库、零直导行情源、零落盘缓存。
"""
from __future__ import annotations

import bisect
import contextlib
import copy
import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any, Iterable

from app.core import paths as _paths
from app.plugins.sim.etf_catalog import (
    CURATED_ACTIVE_ETFS,
    CURATED_LIQUID_STOCKS,
    ETF_NAME_MAP,
)
from app.plugins.sim.matching import (
    calc_limit_prices,
    is_etf,
    normalize_ts_code,
    price_decimals,
    tick_size,
)
from app.plugins.sim.mem_cache import (
    BREADTH_CODES,
    INDEX_CODES_10,
    INDEX_NAMES,
    MinuteBarTuple,
    SimMemCache,
    glb_to_ts,
    is_index_code,
    reanchor_qfq_price,
    resolve_parquet_file,
    ts_to_glb,
)

try:
    import pyarrow.parquet as _pq
except ImportError:  # pragma: no cover
    _pq = None  # type: ignore[assignment]

__all__ = [
    "SimMarketData",
    "build_instant_exec_bar",
    "date8_to_iso",
    "norm_date8",
    "parse_hhmm",
    "reanchor_qfq_price",
]

_REVIEW_FILE_RE = re.compile(r"^日复盘\s+(\d{4})-(\d{2})-(\d{2})\.md$")


def norm_date8(value: Any) -> str:
    """任意日期字符串/整数 → YYYYMMDD（非法返回空串）。"""
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def date8_to_iso(date8: str) -> str:
    """YYYYMMDD → YYYY-MM-DD。"""
    d = norm_date8(date8)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""


def parse_hhmm(time_val: Any) -> int:
    """时间值（'10:30:00' / '09:35' / '0935' / 935）→ int HHMM（如 1030）。"""
    if isinstance(time_val, (int, float)) and not isinstance(time_val, bool):
        v = int(time_val)
        return v if v <= 2400 else int(str(v)[:4])
    s = str(time_val or "").strip()
    if not s:
        return 1500
    if ":" in s:
        parts = s.split(":")
        try:
            hh = int(parts[0])
            mm = int(parts[1]) if len(parts) > 1 else 0
            return hh * 100 + mm
        except ValueError:
            return 1500
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 4:
        return int(digits[:4])
    if digits:
        return int(digits)
    return 1500


def _fmt_hhmm(hhmm: int) -> str:
    return f"{hhmm // 100:02d}:{hhmm % 100:02d}"


def _norm_hms_sec(time_val: Any, default: str = "15:00:00") -> str:
    """时间值 → 精确到秒的 'HH:MM:SS'（供集合竞价秒级防未来截断）。"""
    if time_val is None:
        return default
    if isinstance(time_val, (int, float)) and not isinstance(time_val, bool):
        hm = parse_hhmm(time_val)
        hh, mm = max(0, min(23, hm // 100)), max(0, min(59, hm % 100))
        return f"{hh:02d}:{mm:02d}:00"
    s = str(time_val).strip()
    if not s:
        return default
    if ":" in s:
        parts = s.split(":")
        try:
            hh = max(0, min(23, int(parts[0])))
            mm = max(0, min(59, int(parts[1]))) if len(parts) > 1 else 0
            ss = max(0, min(59, int(parts[2][:2]))) if len(parts) > 2 and parts[2][:2].isdigit() else 0
            return f"{hh:02d}:{mm:02d}:{ss:02d}"
        except ValueError:
            return default
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 6:
        hh, mm, ss = int(digits[:2]), int(digits[2:4]), int(digits[4:6])
        return f"{max(0, min(23, hh)):02d}:{max(0, min(59, mm)):02d}:{max(0, min(59, ss)):02d}"
    hm = parse_hhmm(s)
    hh, mm = max(0, min(23, hm // 100)), max(0, min(59, hm % 100))
    return f"{hh:02d}:{mm:02d}:00"


def build_instant_exec_bar(
    pack: dict[str, Any],
    cur_time: str | int | None = None,
) -> dict[str, Any] | None:
    """构造盘中即时下单撮合用的当前时刻 Bar（严禁拿全天累计 today_bar 历史高低倒流撮合）。"""
    if not isinstance(pack, dict):
        return None
    intra_bars = pack.get("intraday_bars") or []
    today_bar = pack.get("today_bar") or (pack["bars"][-1] if pack.get("bars") else None)
    if not isinstance(today_bar, dict):
        return None
    cur_hm = parse_hhmm(cur_time) if cur_time is not None else parse_hhmm(pack.get("as_of_time"))
    def _attach_vol(dst: dict[str, Any], src: dict[str, Any]) -> dict[str, Any]:
        is_placeholder = bool(src.get("intraday_unavailable"))
        for k in ("volume_shares", "vol_lots", "volume", "vol"):
            if k in src and src[k] is not None:
                val = float(src[k])
                if is_placeholder and val <= 0.0:
                    continue
                dst[k] = val
        dst["amount"] = float(src.get("amount") or 0.0)
        return dst

    if intra_bars:
        last_m = intra_bars[-1]
        if isinstance(last_m, dict) and int(last_m.get("hhmm") or 0) == cur_hm:
            return dict(last_m)
        if isinstance(last_m, dict):
            px = float(last_m.get("close") or 0.0)
            if px > 0:
                return _attach_vol({
                    "trade_date": today_bar.get("trade_date"),
                    "hhmm": cur_hm,
                    "time": _fmt_hhmm(cur_hm),
                    "open": px,
                    "high": px,
                    "low": px,
                    "close": px,
                    "raw_open": px,
                    "raw_high": px,
                    "raw_low": px,
                    "raw_close": px,
                }, last_m)
    px = float(pack.get("last_price") or today_bar.get("raw_close") or today_bar.get("close") or 0.0)
    if px <= 0:
        return None
    return _attach_vol({
        "trade_date": today_bar.get("trade_date"),
        "hhmm": cur_hm,
        "time": _fmt_hhmm(cur_hm),
        "open": px,
        "high": px,
        "low": px,
        "close": px,
        "raw_open": px,
        "raw_high": px,
        "raw_low": px,
        "raw_close": px,
    }, today_bar)


def _code6(ts_code: str) -> str:
    raw = str(ts_code or "").strip().upper()
    return raw.partition(".")[0]


def _rows_as_dicts(cur: Any) -> list[dict[str, Any]]:
    cols = [d[0] for d in (cur.description or [])]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _floor5(raw: float) -> int:
    return int((float(raw) + 1e-9) // 5) * 5


def _ema_series(values: list[float], span: int) -> list[float]:
    if not values:
        return []
    alpha = 2.0 / (span + 1.0)
    out = [float(values[0])]
    for v in values[1:]:
        out.append(alpha * float(v) + (1.0 - alpha) * out[-1])
    return out


def _compute_yw_fallback(closes: list[float]) -> tuple[list[float | None], list[float | None]]:
    """纯 Python 兜底计算黄白线（与 indicators.yellow_white_lines 同口径：白=EMA(EMA(C,10),10)，黄=四均线均值）。"""
    n = len(closes)
    if n == 0:
        return [], []
    white = _ema_series(_ema_series(closes, 10), 10)
    yellow: list[float | None] = []
    for i in range(n):
        if i + 1 < 14:
            yellow.append(None)
            continue
        parts: list[float] = []
        for win in (14, 28, 57, 114):
            if i + 1 >= win:
                parts.append(sum(closes[i - win + 1: i + 1]) / win)
        yellow.append(round(sum(parts) / len(parts), 3) if len(parts) == 4 else (round(sum(parts) / len(parts), 3) if parts else None))
    return yellow, [round(x, 3) for x in white]


def _compute_kdj_j(highs: list[float], lows: list[float], closes: list[float], n_win: int = 9) -> float | None:
    """标准 KDJ(9,3,3) 最新 J 值。"""
    n = len(closes)
    if n < 3:
        return None
    k = 50.0
    d = 50.0
    for i in range(n):
        lo = min(lows[max(0, i - n_win + 1): i + 1])
        hi = max(highs[max(0, i - n_win + 1): i + 1])
        rsv = 50.0 if hi <= lo else (closes[i] - lo) / (hi - lo) * 100.0
        k = (2.0 * k + rsv) / 3.0
        d = (2.0 * d + k) / 3.0
    return round(3.0 * k - 2.0 * d, 2)


def _tuples_to_minute_dicts(
    date8: str,
    bars_tuple: tuple[MinuteBarTuple, ...],
    cutoff_hhmm: int | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for hm, o, h, l, c, vl, amt in bars_tuple:
        if cutoff_hhmm is not None and hm > cutoff_hhmm:
            break
        out.append({
            "trade_date": date8,
            "hhmm": hm,
            "time": _fmt_hhmm(hm),
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "raw_open": o,
            "raw_high": h,
            "raw_low": l,
            "raw_close": c,
            "vol_lots": vl,
            "volume": round(vl * 100.0, 2),
            "amount": amt,
        })
    return out


def _elapsed_trading_minutes(hhmm: int) -> int:
    if hhmm < 930:
        return 0
    if hhmm <= 1130:
        return max(1, (hhmm // 100 - 9) * 60 + (hhmm % 100 - 30))
    if hhmm < 1300:
        return 120
    if hhmm < 1500:
        return min(240, 120 + (hhmm // 100 - 13) * 60 + (hhmm % 100))
    return 240


def _score_sentiment(sent: dict[str, Any] | None) -> float | None:
    """将 track_pool.db::sentiment 单日行折算为 0~100 情绪连续分。"""
    if not isinstance(sent, dict) or not sent:
        return None
    zt = float(sent.get("zt_total") or 0.0)
    dt = float(sent.get("dt_total") or 0.0)
    up_c = float(sent.get("up_cnt") or 0.0)
    dn_c = float(sent.get("down_cnt") or 0.0)
    height = float(sent.get("height") or 0.0)
    reseal = float(sent.get("reseal_rate") or 50.0)
    tot_ud = up_c + dn_c
    up_ratio = (up_c / tot_ud) if tot_ud > 0 else 0.5
    s_zt = min(100.0, zt / 120.0 * 100.0)
    s_dt = max(0.0, 100.0 - dt * 2.5)
    s_up = up_ratio * 100.0
    s_ht = min(100.0, max(0.0, (height - 1.0) / 7.0 * 100.0))
    s_rs = max(0.0, min(100.0, reseal))
    return round(0.25 * s_zt + 0.20 * s_dt + 0.25 * s_up + 0.15 * s_ht + 0.15 * s_rs, 1)


def _read_json_ro(path: Path) -> Any:
    try:
        if path.is_file():
            if path.suffix == ".gz":
                import gzip  # noqa: PLC0415
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    raw = fh.read()
            else:
                raw = path.read_text(encoding="utf-8")
            return json.loads(raw) if raw.strip() else None
        gz_path = Path(str(path) + ".gz")
        if gz_path.is_file():
            import gzip  # noqa: PLC0415
            with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
                raw = fh.read()
            return json.loads(raw) if raw.strip() else None
        return None
    except (OSError, ValueError):
        return None


class SimMarketData:
    """纯内存 eltdx + 可选本地库防剧透行情与市场环境引擎。"""

    def __init__(
        self,
        ctx: Any = None,
        *,
        parquet_dirs: dict[str, Path | str] | None = None,
        mem_cache: SimMemCache | None = None,
    ) -> None:
        self.ctx = ctx
        self._parquet_override: dict[str, Path] = {
            k: Path(v) for k, v in (parquet_dirs or {}).items()
        }
        self._names_cache: dict[str, str] | None = None
        self.mem_cache: SimMemCache = mem_cache or SimMemCache(
            ctx=ctx, parquet_dirs=self._parquet_override
        )

    def clear_mem_cache(self, session_id: str | None = None) -> None:
        """一键释放指定会话或全量内存回放缓存。"""
        self.mem_cache.clear(session_id)

    def prewarm_day(
        self,
        session_id: str | None,
        date8: str,
        watch_codes: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """进入历史日时一次性批量预热 10 大指数 + 880005/880006 今昨 2 日 1m + 关注股 1m。"""
        d8 = norm_date8(date8)
        prev_d8 = self.prev_trading_date(d8) if d8 else ""
        if prev_d8 == d8:
            prev_d8 = ""
        return self.mem_cache.prewarm_day(session_id, d8, watch_codes=watch_codes, prev_date8=prev_d8 or None)

    # ------------------------------------------------------------ 资源入口封装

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

    def _open_db(self, name: str) -> Any | None:
        fn = getattr(self.ctx, "db_read", None)
        if not callable(fn):
            return None
        try:
            return fn(name)
        except Exception:  # noqa: BLE001
            return None

    def _read_panel(self, name: str) -> dict[str, Any] | None:
        fn = getattr(self.ctx, "panel_json", None)
        if not callable(fn):
            return None
        try:
            doc = fn(name)
            return doc if isinstance(doc, dict) else None
        except Exception:  # noqa: BLE001
            return None

    def _read_json(self, name: str) -> Any:
        fn = getattr(self.ctx, "json_read", None)
        if not callable(fn):
            return None
        try:
            return fn(name)
        except Exception:  # noqa: BLE001
            return None

    def _get_text_dir(self, name: str) -> Path | None:
        fn = getattr(self.ctx, "text_dir", None)
        if not callable(fn):
            return None
        try:
            p = Path(fn(name))
            return p if p.is_dir() else None
        except Exception:  # noqa: BLE001
            return None

    def _get_lib(self, name: str) -> Any | None:
        fn = getattr(self.ctx, "lib", None)
        if not callable(fn):
            return None
        try:
            return fn(name)
        except Exception:  # noqa: BLE001
            return None

    def _read_thermometer_880008(self) -> Any:
        if self.ctx is None or not hasattr(self.ctx, "output_read"):
            return None
        try:
            return self.ctx.output_read("thermometer", "index_880008_series")
        except Exception:  # noqa: BLE001
            return None

    def _yellow_white(self, closes: list[float]) -> tuple[list[float | None], list[float | None]]:
        ind_lib = self._get_lib("indicators")
        if ind_lib is not None and hasattr(ind_lib, "yellow_white_lines") and closes:
            try:
                yw = ind_lib.yellow_white_lines(closes)
                if isinstance(yw, tuple) and len(yw) == 2:
                    # 兼容返回 (yellow, white) 或 (white, yellow)
                    a, b = list(yw[0]), list(yw[1])
                    return a, b
                if isinstance(yw, dict):
                    return list(yw.get("yellow") or []), list(yw.get("white") or [])
            except Exception:  # noqa: BLE001
                pass
        return _compute_yw_fallback(closes)

    def get_stock_name(self, ts_code: str) -> str:
        """解析标的名称（指数后缀优先防串台，回退 stock_names.json → 内置 ETF → eltdx 在线名录）。"""
        norm = glb_to_ts(ts_code)
        if norm in INDEX_NAMES:
            return INDEX_NAMES[norm]
        if self._names_cache is None:
            merged: dict[str, str] = {}
            doc = self._read_json("stock_names")
            if isinstance(doc, dict):
                for sub_key in ("names", "etfs"):
                    sub = doc.get(sub_key)
                    if isinstance(sub, dict):
                        for k, v in sub.items():
                            if isinstance(v, str) and v:
                                merged[_code6(k)] = v
                if not merged:
                    for k, v in doc.items():
                        if isinstance(v, str) and len(_code6(k)) == 6:
                            merged[_code6(k)] = v
            self._names_cache = merged
        c6 = _code6(norm or ts_code)
        hit = self._names_cache.get(c6)
        if hit:
            return hit
        if c6 in ETF_NAME_MAP:
            return ETF_NAME_MAP[c6]
        if self.mem_cache.has_hist_call():
            online_map = self.mem_cache.get_online_stock_names()
            if c6 in online_map:
                self._names_cache[c6] = online_map[c6]
                return online_map[c6]
        return ""

    # ------------------------------------------------------------ 交易日历辅助

    def list_trading_dates(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        limit: int | None = None,
    ) -> list[str]:
        """升序交易日列表（优先 amv_board.db → eltdx workdays 纯在线 → track_pool.db）。"""
        s8 = norm_date8(start_date) if start_date else ""
        e8 = norm_date8(end_date) if end_date else ""
        s_iso = date8_to_iso(s8) if s8 else ""
        e_iso = date8_to_iso(e8) if e8 else ""
        conn = self._open_db("amv_board.db")
        if conn is not None:
            try:
                with contextlib.closing(conn):
                    where: list[str] = []
                    params: list[Any] = []
                    if s_iso:
                        where.append("date >= ?")
                        params.append(s_iso)
                    if e_iso:
                        where.append("date <= ?")
                        params.append(e_iso)
                    sql = "SELECT date FROM daily_total"
                    if where:
                        sql += " WHERE " + " AND ".join(where)
                    sql += " ORDER BY date ASC"
                    rows = [norm_date8(r[0]) for r in conn.execute(sql, params).fetchall()]
                    rows = [d for d in rows if d]
                    if rows:
                        if limit is not None and limit > 0:
                            rows = rows[-int(limit):]
                        return rows
            except Exception:  # noqa: BLE001
                pass

        # 纯在线 eltdx workdays（零本地库开箱即用）
        wd = self.mem_cache.get_workdays()
        if wd:
            rows = [d for d in wd if (not s8 or d >= s8) and (not e8 or d <= e8)]
            if limit is not None and limit > 0:
                rows = rows[-int(limit):]
            return rows

        conn2 = self._open_db("track_pool.db")
        if conn2 is not None:
            try:
                with contextlib.closing(conn2):
                    where2: list[str] = []
                    params2: list[Any] = []
                    if s8:
                        where2.append("trade_date >= ?")
                        params2.append(s8)
                    if e8:
                        where2.append("trade_date <= ?")
                        params2.append(e8)
                    sql2 = "SELECT DISTINCT trade_date FROM kline"
                    if where2:
                        sql2 += " WHERE " + " AND ".join(where2)
                    sql2 += " ORDER BY trade_date ASC"
                    rows = [norm_date8(r[0]) for r in conn2.execute(sql2, params2).fetchall()]
                    rows = [d for d in rows if d]
                    if limit is not None and limit > 0:
                        rows = rows[-int(limit):]
                    return rows
            except Exception:  # noqa: BLE001
                pass
        return []

    def prev_trading_date(self, as_of_date: str) -> str:
        """查询严格早于 as_of_date 的最近一个交易日（YYYYMMDD）。"""
        d8 = norm_date8(as_of_date)
        if not d8:
            return ""
        d_iso = date8_to_iso(d8)
        conn = self._open_db("amv_board.db")
        if conn is not None:
            try:
                with contextlib.closing(conn):
                    row = conn.execute(
                        "SELECT date FROM daily_total WHERE date < ? ORDER BY date DESC LIMIT 1",
                        (d_iso,),
                    ).fetchone()
                    if row and row[0]:
                        return norm_date8(row[0])
            except Exception:  # noqa: BLE001
                pass
        conn2 = self._open_db("track_pool.db")
        if conn2 is not None:
            try:
                with contextlib.closing(conn2):
                    row = conn2.execute(
                        "SELECT MAX(trade_date) FROM sentiment WHERE trade_date < ?",
                        (d8,),
                    ).fetchone()
                    if row and row[0]:
                        return norm_date8(row[0])
            except Exception:  # noqa: BLE001
                pass
        online_prev = self.mem_cache.prev_trading_date_online(d8)
        if online_prev:
            return online_prev
        try:
            cur = _dt.datetime.strptime(d8, "%Y%m%d").date() - _dt.timedelta(days=1)
            while cur.weekday() >= 5:
                cur -= _dt.timedelta(days=1)
            return cur.strftime("%Y%m%d")
        except ValueError:
            return d8

    def next_trading_date(self, as_of_date: str) -> str:
        """查询严格晚于 as_of_date 的下一个交易日（YYYYMMDD）。"""
        d8 = norm_date8(as_of_date)
        if not d8:
            return ""
        dates = self.list_trading_dates(start_date=d8)
        for d in dates:
            if d > d8:
                return d
        online_nxt = self.mem_cache.next_trading_date_online(d8)
        if online_nxt and online_nxt > d8:
            return online_nxt
        return ""

    # ------------------------------------------------------------ Parquet / 内存 1m 读取

    def _resolve_parquet_file(self, pdir: Path, ts_code: str) -> Path | None:
        return resolve_parquet_file(pdir, ts_code)

    def get_intraday_1m(
        self,
        ts_code: str,
        date8: str,
        as_of_time: str | int | None = "15:00:00",
        *,
        session_id: str = "default",
        allow_5m_fallback: bool = False,
    ) -> dict[str, Any]:
        """O(1) 内存切片读取单票/指数单日 1m 分钟线（三级无缝路由：本地 tdx_1m → bars.get 1m → minutes.history）。"""
        d8 = norm_date8(date8)
        code = glb_to_ts(ts_code)
        cutoff = parse_hhmm(as_of_time) if as_of_time is not None else None
        if not d8 or not code:
            return {"ts_code": code, "trade_date": d8, "freq": "none", "prev_close": None, "bars": []}
        freq, prev_close, tuples = self.mem_cache.get_1m_day(
            session_id, code, d8, allow_5m_fallback=allow_5m_fallback
        )
        bars = _tuples_to_minute_dicts(d8, tuples, cutoff_hhmm=cutoff) if tuples else []
        return {
            "ts_code": code,
            "trade_date": d8,
            "freq": freq if bars else ("none" if not tuples else freq),
            "prev_close": prev_close,
            "bars": bars,
        }

    def get_auction_series(
        self,
        ts_code: str,
        date8: str,
        as_of_time: str | int | None = "15:00:00",
        session_id: str = "default",
    ) -> list[dict[str, Any]]:
        """获取 09:15–09:25 集合竞价序列（零落盘 + 秒级防未来截断 + 与 kline 契约 100% 对齐）。"""
        d8 = norm_date8(date8)
        code = glb_to_ts(ts_code)
        if not d8 or not code:
            return []
        hms = _norm_hms_sec(as_of_time, default="15:00:00")
        # 09:15 之前零 RPC 直接返回空，严防盘前提前泄露
        if hms < "09:15:00":
            return []
        raw_pts = self.mem_cache.get_auction_day(session_id, code, d8)
        if not raw_pts:
            return []
        cutoff_hms = hms if hms < "09:26:00" else "09:25:59"
        out: list[dict[str, Any]] = []
        for tl, px, mv, umv, udir in raw_pts:
            if tl > cutoff_hms:
                break
            if not ("09:15:00" <= tl <= "09:25:59") or px <= 0:
                continue
            out.append({
                "t": f"{d8} {tl}",
                "price": px,
                "matched": mv,
                "volume": mv,
                "amount": round(px * mv, 2),
                "unmatched": umv,
                "un_dir": udir,
            })
        return out

    def get_intraday_bars(
        self,
        ts_code: str,
        trade_date: str,
        *,
        as_of_time: str | int | None = None,
        freq: str = "auto",
        session_id: str = "default",
    ) -> dict[str, Any]:
        """毫秒级按 trade_date 过滤读取单票/指数单日 1m/5m 序列（纯内存 LRU 切片，严守 hhmm<=cutoff 防偷看）。"""
        d8 = norm_date8(trade_date)
        code = glb_to_ts(ts_code)
        cutoff = parse_hhmm(as_of_time) if as_of_time is not None else None
        if not d8 or not code:
            return {"ts_code": code, "trade_date": "", "freq": "none", "bars": []}

        if freq == "5m":
            if is_index_code(code):
                return {"ts_code": code, "trade_date": d8, "freq": "none", "bars": []}
            bucket = self.mem_cache._bucket(session_id)  # noqa: SLF001
            key = (code, d8)
            with self.mem_cache._lock:  # noqa: SLF001
                hit5 = bucket.minute_5m.get(key)
            if hit5 is None:
                loc5 = self.mem_cache._read_local_parquet_day("tdx_5m", code, d8)  # noqa: SLF001
                if loc5:
                    hit5 = ("5m", None, loc5)
                    with self.mem_cache._lock:  # noqa: SLF001
                        bucket.minute_5m.put(key, hit5)
            if hit5 is not None and hit5[2]:
                bars = _tuples_to_minute_dicts(d8, hit5[2], cutoff_hhmm=cutoff)
                return {"ts_code": code, "trade_date": d8, "freq": "5m" if bars else "none", "bars": bars}
            return {"ts_code": code, "trade_date": d8, "freq": "none", "bars": []}

        allow_5m = (freq == "auto")
        res = self.get_intraday_1m(
            code, d8, as_of_time=cutoff, session_id=session_id, allow_5m_fallback=allow_5m
        )
        out_freq = "1m" if str(res.get("freq") or "").startswith("1m") else str(res.get("freq") or "none")
        if not res["bars"]:
            out_freq = "none"
        return {
            "ts_code": code,
            "trade_date": d8,
            "freq": out_freq,
            "bars": res["bars"],
            **({"prev_close": res["prev_close"]} if res.get("prev_close") is not None else {}),
        }

    def get_index_2day_1m(
        self,
        ts_code: str,
        date8: str,
        as_of_time: str = "15:00:00",
        *,
        session_id: str = "default",
    ) -> dict[str, Any]:
        """获取指数今昨两日 1m 序列与同时刻成交额对比（纯内存 O(1) 切片）。"""
        code = glb_to_ts(ts_code)
        d8 = norm_date8(date8)
        cutoff = parse_hhmm(as_of_time)
        prev_d8 = self.prev_trading_date(d8)
        if prev_d8 == d8:
            prev_d8 = ""

        # 尽量一次批量把两日拉入缓存
        need_dates = [x for x in (prev_d8, d8) if x]
        if need_dates:
            self.mem_cache.batch_load_1m_days(session_id, [code], need_dates)

        today_pack = self.get_intraday_1m(code, d8, as_of_time=cutoff, session_id=session_id, allow_5m_fallback=True)
        prev_full_pack = (
            self.get_intraday_1m(code, prev_d8, as_of_time=1500, session_id=session_id, allow_5m_fallback=True)
            if prev_d8
            else {"bars": [], "prev_close": None}
        )
        today_bars = today_pack.get("bars") or []
        prev_all = prev_full_pack.get("bars") or []
        prev_same_bars = [b for b in prev_all if int(b["hhmm"]) <= cutoff]

        # 昨收价：优先昨日最后 1m 收盘 → 日线 < d8 → minutes.history prev_close
        prev_close: float | None = None
        if prev_all:
            prev_close = float(prev_all[-1]["close"])
        if prev_close is None or prev_close <= 0:
            hist_d = self.get_daily_bars(code, d8, limit=2, adjust="raw", strict_before=True, session_id=session_id)
            if hist_d:
                prev_close = float(hist_d[-1]["raw_close"])
        if (prev_close is None or prev_close <= 0) and today_pack.get("prev_close"):
            prev_close = float(today_pack["prev_close"])

        last_px = float(today_bars[-1]["close"]) if today_bars else prev_close
        chg_pct = (
            round((last_px / prev_close - 1.0) * 100.0, 2)
            if (last_px is not None and prev_close and prev_close > 0)
            else None
        )

        # 累积成交额分时序列 [{t, a}]
        series_today: list[dict[str, Any]] = []
        cum_t = 0.0
        for b in today_bars:
            cum_t += float(b.get("amount") or 0.0)
            series_today.append({"t": b["time"], "a": round(cum_t, 2)})

        series_prev: list[dict[str, Any]] = []
        cum_p = 0.0
        prev_same_amt = 0.0
        for b in prev_all:
            cum_p += float(b.get("amount") or 0.0)
            series_prev.append({"t": b["time"], "a": round(cum_p, 2)})
            if int(b["hhmm"]) <= cutoff:
                prev_same_amt = cum_p

        return {
            "ts_code": code,
            "name": self.get_stock_name(code) or code,
            "today_date": d8,
            "prev_date": prev_d8,
            "as_of_time": _fmt_hhmm(cutoff),
            "prev_close": prev_close,
            "last_price": last_px,
            "change_pct": chg_pct,
            "today_bars": today_bars,
            "prev_bars": prev_all,
            "prev_same_bars": prev_same_bars,
            "today_amount_cum": round(cum_t, 2),
            "prev_same_time_amount": round(prev_same_amt, 2) if prev_same_bars else None,
            "prev_full_day_amount": round(cum_p, 2) if prev_all else None,
            "series_today": series_today,
            "series_prev": series_prev,
        }

    def get_breadth_880_replay(
        self,
        date8: str,
        as_of_time: str = "15:00:00",
        *,
        session_id: str = "default",
    ) -> dict[str, Any]:
        """用 sh880005 / sh880006 当日截断 1m + 昨日日线真实还原盘中涨跌/涨跌停/两市成交额。"""
        d8 = norm_date8(date8)
        cutoff = parse_hhmm(as_of_time)

        # 昨日日线（严格 < d8）
        d5_prev_rows = self.get_daily_bars("880005.SH", d8, limit=3, adjust="raw", strict_before=True, session_id=session_id)
        d6_prev_rows = self.get_daily_bars("880006.SH", d8, limit=3, adjust="raw", strict_before=True, session_id=session_id)

        prev: dict[str, Any] = {
            "date": None, "up": None, "down": None, "flat": None,
            "limit_up": None, "limit_down": None, "total": None, "amount": None,
        }
        if d5_prev_rows:
            r5 = d5_prev_rows[-1]
            up_p = int(round(float(r5["raw_close"])))
            dn_p = int(round(float(r5["raw_open"])))
            tot_p = int(round(float(r5["raw_high"])))
            flat_p = max(0, tot_p - up_p - dn_p) if tot_p >= up_p + dn_p else int(round(float(r5["raw_low"])))
            prev.update({
                "date": str(r5["trade_date"]),
                "up": up_p,
                "down": dn_p,
                "flat": flat_p,
                "total": tot_p if tot_p > 0 else (up_p + dn_p + flat_p),
                "amount": float(r5.get("amount") or 0.0) or None,
            })
        if d6_prev_rows:
            r6 = d6_prev_rows[-1]
            prev["limit_up"] = int(round(float(r6["raw_close"])))
            prev["limit_down"] = int(round(float(r6["raw_open"])))
            if not prev["date"]:
                prev["date"] = str(r6["trade_date"])

        today: dict[str, Any] = {
            "date": d8, "up": None, "down": None, "flat": None,
            "limit_up": None, "limit_down": None, "total": None, "amount": None,
        }

        # 已收盘（>=15:00）优先用当日完整日线（含精确跌停家数与下跌家数）
        if cutoff >= 1500:
            d5_cur = self.get_daily_bars("880005.SH", d8, limit=1, adjust="raw", strict_before=False, session_id=session_id)
            d6_cur = self.get_daily_bars("880006.SH", d8, limit=1, adjust="raw", strict_before=False, session_id=session_id)
            exact5 = next((r for r in d5_cur if r["trade_date"] == d8), None)
            exact6 = next((r for r in d6_cur if r["trade_date"] == d8), None)
            if exact5 is not None:
                up_c = int(round(float(exact5["raw_close"])))
                dn_c = int(round(float(exact5["raw_open"])))
                tot_c = int(round(float(exact5["raw_high"])))
                flat_c = max(0, tot_c - up_c - dn_c) if tot_c >= up_c + dn_c else int(round(float(exact5["raw_low"])))
                today.update({
                    "up": up_c,
                    "down": dn_c,
                    "flat": flat_c,
                    "total": tot_c if tot_c > 0 else (up_c + dn_c + flat_c),
                    "amount": float(exact5.get("amount") or 0.0) or None,
                })
            if exact6 is not None:
                today["limit_up"] = int(round(float(exact6["raw_close"])))
                today["limit_down"] = int(round(float(exact6["raw_open"])))

        # 盘中（<15:00）或当日日线缺口：用 sh880005 / sh880006 当日截断 1m 精确还原
        if today["up"] is None or today["amount"] is None:
            m5 = self.get_intraday_1m("880005.SH", d8, as_of_time=cutoff, session_id=session_id)
            b5 = m5.get("bars") or []
            if b5:
                last5 = b5[-1]
                first5 = b5[0]
                up_m = int(round(float(last5["close"])))
                # 09:31 首根 high 通常是全A总家数（约 5400~5600）；minutes.history 时 prev_close = total/2
                cand_tot = max(int(round(float(first5["high"]))), int(prev.get("total") or 0))
                if m5.get("freq") == "1m_hist" and m5.get("prev_close"):
                    cand_tot = max(cand_tot, int(round(2.0 * float(m5["prev_close"]))))
                # 14:58–14:59 尾盘竞价冻结时 sh880005 出现 o==h==l==c==上涨家数，必须延续上一有效 flat
                flat_m = 0
                if m5.get("freq") != "1m_hist":
                    last_valid_flat: int | None = None
                    for bx in b5:
                        bo, bh, bl, bc = (
                            float(bx["open"]),
                            float(bx["high"]),
                            float(bx["low"]),
                            float(bx["close"]),
                        )
                        is_frozen = (
                            abs(bo - bh) <= 1e-6
                            and abs(bh - bl) <= 1e-6
                            and abs(bl - bc) <= 1e-6
                        )
                        if not is_frozen and (cand_tot <= 0 or bl < cand_tot * 0.2):
                            last_valid_flat = int(round(bl))
                    flat_m = last_valid_flat if last_valid_flat is not None else 0
                if cand_tot < up_m + flat_m:
                    cand_tot = max(int(round(max(float(x["high"]) for x in b5))), up_m + flat_m)
                down_m = max(0, cand_tot - up_m - flat_m) if cand_tot > 0 else None
                amt_sum = round(sum(float(x.get("amount") or 0.0) for x in b5), 2)
                today["up"] = up_m
                today["flat"] = flat_m
                today["total"] = cand_tot if cand_tot > 0 else None
                today["down"] = down_m
                if amt_sum > 0:
                    today["amount"] = amt_sum

        if today["limit_up"] is None:
            m6 = self.get_intraday_1m("880006.SH", d8, as_of_time=cutoff, session_id=session_id)
            b6 = m6.get("bars") or []
            if b6:
                last6 = b6[-1]
                today["limit_up"] = int(round(float(last6["close"])))
                # 880006 1m 无独立跌停计数，盘中必须保持 None（绝不假填 0 以免污染恐慌度分母）

        return {
            "today": today,
            "prev": prev,
            "source": "sim:breadth_880",
            "sim_sealed": False,
        }

    # ------------------------------------------------------------ 日线 & 动态重锚定前复权

    def _query_anchor_factor(self, conn: Any, ts_code: str, anchor_date8: str) -> tuple[float, float]:
        try:
            row = conn.execute(
                "SELECT qfq_scale, qfq_offset FROM factor "
                "WHERE ts_code = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
                (ts_code, anchor_date8),
            ).fetchone()
            if row is not None and row[0] is not None:
                return float(row[0]), float(row[1] or 0.0)
        except Exception:  # noqa: BLE001
            pass
        return 1.0, 0.0

    def get_daily_bars(
        self,
        ts_code: str,
        as_of_date: str,
        *,
        limit: int = 180,
        adjust: str = "qfq_at_asof",
        strict_before: bool = False,
        anchor_date: str | None = None,
        session_id: str = "default",
    ) -> list[dict[str, Any]]:
        """读取日线并按 as_of_date 动态重锚定前复权（本地库快速命中 + eltdx PIT 无缝兜底）。"""
        code = glb_to_ts(ts_code)
        d8 = norm_date8(as_of_date)
        if not d8 or not code:
            return []
        anc8 = norm_date8(anchor_date) or d8
        lim = max(1, int(limit))

        # 指数优先走纯内存 eltdx（本地 track_pool.db 通常不含 880005/880006/大盘全量指数）
        if is_index_code(code) and self.mem_cache.has_hist_call():
            online_idx = self.mem_cache.get_daily_pit(
                session_id, code, d8, limit=lim, adjust="raw", strict_before=strict_before, anchor_date=anc8
            )
            if online_idx:
                return online_idx

        conn = self._open_db("track_pool.db")
        if conn is not None:
            op = "<" if strict_before else "<="
            sql = (
                "SELECT k.trade_date, k.open, k.high, k.low, k.close, k.vol, k.amount, "
                "f.qfq_scale, f.qfq_offset "
                "FROM kline k LEFT JOIN factor f "
                "ON f.ts_code = k.ts_code AND f.trade_date = k.trade_date "
                f"WHERE k.ts_code = ? AND k.trade_date {op} ? "
                "ORDER BY k.trade_date DESC LIMIT ?"
            )
            rows: list[Any] = []
            s_anc, b_anc = 1.0, 0.0
            try:
                with contextlib.closing(conn):
                    rows = conn.execute(sql, (code, d8, lim)).fetchall()
                    if rows:
                        s_anc, b_anc = self._query_anchor_factor(conn, code, anc8)
            except Exception:  # noqa: BLE001
                rows = []

            if rows:
                dec = price_decimals(code)
                out: list[dict[str, Any]] = []
                for td, o, h, l, c, vol, amt, sc, off in reversed(rows):
                    if None in (o, h, l, c):
                        continue
                    ro, rh, rl, rc = round(float(o), dec), round(float(h), dec), round(float(l), dec), round(float(c), dec)
                    if adjust == "qfq_at_asof":
                        ao = reanchor_qfq_price(ro, sc, off, s_anc, b_anc, dec)
                        ah = reanchor_qfq_price(rh, sc, off, s_anc, b_anc, dec)
                        al = reanchor_qfq_price(rl, sc, off, s_anc, b_anc, dec)
                        ac = reanchor_qfq_price(rc, sc, off, s_anc, b_anc, dec)
                    elif adjust == "qfq_latest":
                        sd = 1.0 if sc is None else float(sc)
                        bd = 0.0 if off is None else float(off)
                        ao, ah, al, ac = round(ro * sd + bd, dec), round(rh * sd + bd, dec), round(rl * sd + bd, dec), round(rc * sd + bd, dec)
                    else:
                        ao, ah, al, ac = ro, rh, rl, rc
                    out.append({
                        "trade_date": str(td),
                        "open": ao,
                        "high": ah,
                        "low": al,
                        "close": ac,
                        "raw_open": ro,
                        "raw_high": rh,
                        "raw_low": rl,
                        "raw_close": rc,
                        "volume": float(vol or 0.0),
                        "amount": float(amt or 0.0),
                        "qfq_scale": float(sc) if sc is not None else 1.0,
                        "qfq_offset": float(off) if off is not None else 0.0,
                        "synthesized": False,
                    })
                if out:
                    return out

        # 纯开源无本地库或本地库缺标的 → eltdx hist_call + PIT 重锚定
        if self.mem_cache.has_hist_call():
            return self.mem_cache.get_daily_pit(
                session_id, code, d8, limit=lim, adjust=adjust, strict_before=strict_before, anchor_date=anc8
            )
        return []

    def get_corp_actions(
        self,
        ts_codes: list[str] | str,
        start_date: str,
        end_date: str,
        *,
        session_id: str = "default",
    ) -> list[dict[str, Any]]:
        """查询 (start_date, end_date] 区间内除权分红送转事件（本地 corp_action 优先，兜底 eltdx capital_changes）。"""
        codes = [glb_to_ts(ts_codes)] if isinstance(ts_codes, str) else [glb_to_ts(c) for c in ts_codes if c]
        s8, e8 = norm_date8(start_date), norm_date8(end_date)
        if not codes or not s8 or not e8:
            return []
        conn = self._open_db("track_pool.db")
        if conn is not None:
            placeholders = ",".join("?" for _ in codes)
            sql = (
                f"SELECT ts_code, event_date, m, c FROM corp_action "
                f"WHERE ts_code IN ({placeholders}) AND event_date > ? AND event_date <= ? "
                "ORDER BY event_date ASC"
            )
            try:
                with contextlib.closing(conn):
                    rows = conn.execute(sql, [*codes, int(s8), int(e8)]).fetchall()
                    return [
                        {
                            "ts_code": str(r[0]),
                            "event_date": str(r[1]),
                            "m": float(r[2] if r[2] is not None else 1.0),
                            "c": float(r[3] if r[3] is not None else 0.0),
                        }
                        for r in rows
                    ]
            except Exception:  # noqa: BLE001
                pass

        # 纯在线兜底：corporate.capital_changes
        if not self.mem_cache.has_hist_call():
            return []
        out: list[dict[str, Any]] = []
        for code in codes:
            if is_index_code(code):
                continue
            glb = ts_to_glb(code)
            if not glb:
                continue
            block = self.mem_cache.hist_call("corporate.capital_changes", glb)
            recs = list(getattr(block, "records", None) or ()) if block is not None else []
            for rec in recs:
                cat = getattr(rec, "category_raw", None)
                if cat != 1:
                    continue
                ed = norm_date8(getattr(rec, "date_raw", None) or getattr(rec, "date", None))
                if not ed or ed <= s8 or ed > e8:
                    continue
                fh = float(getattr(rec, "c1_float", 0.0) or 0.0)  # 每10股派息
                sz = float(getattr(rec, "c3_float", 0.0) or 0.0)  # 每10股送转
                out.append({
                    "ts_code": code,
                    "event_date": ed,
                    "m": round(1.0 + sz / 10.0, 6),
                    "c": round(fh / 10.0, 6),
                })
        out.sort(key=lambda r: (r["event_date"], r["ts_code"]))
        return out

    # ------------------------------------------------------------ 盘中指标辅助（pct_5m / vol_avg20）

    def compute_pct_5m_from_1m(
        self,
        ts_code: str,
        date8: str,
        as_of_time: str,
        *,
        session_id: str = "default",
    ) -> float | None:
        """基于内存 1m 数组计算当前时刻 vs 5 分钟前的真实涨速 pct_5m（零额外 RPC）。"""
        d8 = norm_date8(date8)
        code = glb_to_ts(ts_code)
        cutoff = parse_hhmm(as_of_time)
        if not d8 or not code or cutoff < 931:
            return None
        pack = self.get_intraday_1m(code, d8, as_of_time=cutoff, session_id=session_id, allow_5m_fallback=True)
        bars = pack.get("bars") or []
        if len(bars) < 2:
            return None
        cur_c = float(bars[-1]["close"])
        if cur_c <= 0:
            return None
        # 回溯约 5 根（1m 频率取倒数第 6 根，5m 频率取倒数第 2 根）
        is_5m = pack.get("freq") == "5m"
        back_idx = max(0, len(bars) - (2 if is_5m else 6))
        ref_c = float(bars[back_idx]["close"])
        if ref_c <= 0:
            return None
        return round((cur_c / ref_c - 1.0) * 100.0, 2)

    def compute_vol_avg20_lots(
        self,
        ts_code: str,
        date8: str,
        *,
        session_id: str = "default",
    ) -> float | None:
        """计算严格早于 date8 的近 20 日日均成交量（手）。"""
        bars = self.get_daily_bars(ts_code, date8, limit=20, adjust="raw", strict_before=True, session_id=session_id)
        if not bars:
            return None
        lots = [float(b.get("volume") or 0.0) / 100.0 for b in bars if float(b.get("volume") or 0.0) > 0]
        if not lots:
            return None
        return round(sum(lots) / len(lots), 2)

    # ------------------------------------------------------------ 盘中未收盘日 K 合成

    def get_bars_with_intraday_synthesis(
        self,
        ts_code: str,
        as_of_date: str,
        as_of_time: str = "15:00:00",
        *,
        limit: int = 120,
        adjust: str = "qfq_at_asof",
        session_id: str = "default",
    ) -> dict[str, Any]:
        """< as_of_date 取重锚定日线 + 当日由 1m→5m 截断 hhmm<=as_of_time 实时合成日 K。"""
        code = glb_to_ts(ts_code)
        d8 = norm_date8(as_of_date)
        cutoff = parse_hhmm(as_of_time)
        name = self.get_stock_name(code)
        dec = price_decimals(code)

        hist_bars = self.get_daily_bars(
            code,
            d8,
            limit=max(1, int(limit) - 1),
            adjust=adjust,
            strict_before=True,
            anchor_date=d8,
            session_id=session_id,
        )
        prev_close: float | None = hist_bars[-1]["close"] if hist_bars else None

        intra_pack = self.get_intraday_bars(code, d8, as_of_time=cutoff, freq="auto", session_id=session_id)
        intra_bars = intra_pack["bars"]
        intra_freq = intra_pack["freq"]
        if prev_close is None and intra_pack.get("prev_close") is not None:
            prev_close = float(intra_pack["prev_close"])
        intraday_unavailable = False

        today_bar: dict[str, Any] | None = None
        if intra_bars:
            o = intra_bars[0]["open"]
            h = max(b["high"] for b in intra_bars)
            l = min(b["low"] for b in intra_bars)
            c = intra_bars[-1]["close"]
            vol_sh = round(sum(b["volume"] for b in intra_bars), 2)
            vol_lots = round(sum(b["vol_lots"] for b in intra_bars), 2)
            amt = round(sum(b["amount"] for b in intra_bars), 2)
            today_bar = {
                "trade_date": d8,
                "open": round(o, dec),
                "high": round(h, dec),
                "low": round(l, dec),
                "close": round(c, dec),
                "raw_open": round(o, dec),
                "raw_high": round(h, dec),
                "raw_low": round(l, dec),
                "raw_close": round(c, dec),
                "volume": vol_sh,
                "vol_lots": vol_lots,
                "amount": amt,
                "synthesized": True,
                "as_of_time": _fmt_hhmm(cutoff),
            }
        else:
            day_rows = self.get_daily_bars(
                code, d8, limit=1, adjust=adjust, strict_before=False, anchor_date=d8, session_id=session_id
            )
            exact = next((b for b in day_rows if b["trade_date"] == d8), None)
            if exact is not None:
                if cutoff >= 1500:
                    today_bar = exact
                elif cutoff >= 925:
                    intraday_unavailable = True
                    op = exact["raw_open"]
                    today_bar = {
                        "trade_date": d8,
                        "open": op,
                        "high": op,
                        "low": op,
                        "close": op,
                        "raw_open": op,
                        "raw_high": op,
                        "raw_low": op,
                        "raw_close": op,
                        "volume": 0.0,
                        "amount": 0.0,
                        "synthesized": True,
                        "intraday_unavailable": True,
                        "as_of_time": _fmt_hhmm(cutoff),
                    }
            elif cutoff < 1500:
                intraday_unavailable = True

        bars = list(hist_bars)
        if today_bar is not None:
            bars.append(today_bar)

        last_price = today_bar["close"] if today_bar is not None else prev_close
        limit_up: float | None = None
        limit_down: float | None = None
        if prev_close is not None and prev_close > 0 and not is_index_code(code):
            limit_up, limit_down = calc_limit_prices(prev_close, code, name)

        yellow_white = None
        if bars:
            closes = [float(b["close"]) for b in bars]
            y_s, w_s = self._yellow_white(closes)
            if y_s or w_s:
                yellow_white = {
                    "yellow": y_s[-1] if y_s else None,
                    "white": w_s[-1] if w_s else None,
                }

        return {
            "ts_code": code,
            "name": name,
            "is_etf": is_etf(code),
            "as_of_date": d8,
            "as_of_time": _fmt_hhmm(cutoff),
            "adjust": adjust,
            "bars": bars,
            "today_bar": today_bar,
            "intraday_bars": intra_bars,
            "intraday_freq": intra_freq,
            "intraday_unavailable": intraday_unavailable,
            "prev_close": prev_close,
            "last_price": last_price,
            "limit_up": limit_up,
            "limit_down": limit_down,
            "yellow_white": yellow_white,
        }

    # ------------------------------------------------------------ 选股页（个股 + ETF）回放动态构建

    _GENERIC_CONCEPT_NAMES: frozenset[str] = frozenset({
        "融资融券", "深股通", "沪股通", "转融券标的", "标普道琼斯A股",
        "MSCI概念", "富时罗素概念", "同花顺漂亮100", "证金持股",
        "央企国企改革", "国企改革",
    })
    _REPLAY_BADGE_META: dict[str, dict[str, str]] = {
        "B1": {"code": "B1", "label": "B1", "cls": "y", "desc": "KDJ低位（J<20）"},
        "多头": {"code": "BULL", "label": "多头", "cls": "r", "desc": "收盘>白线>黄线（趋势多头）"},
        "放量": {"code": "VOL", "label": "放量", "cls": "q", "desc": "量比≥1.8且收红"},
        "强势": {"code": "STRONG", "label": "强势", "cls": "sd-e", "desc": "单日涨幅≥5%"},
    }

    def _load_replay_board_meta(
        self,
        w_iso: str,
        c6_list: list[str],
        session_id: str,
    ) -> dict[str, Any]:
        """严格只读、严格因果（<= w_iso）加载候选股 L2/L3 行业、多空 regime、热门概念与 board_map。"""
        c6_uniq = list(dict.fromkeys(str(c or "").strip() for c in c6_list if str(c or "").strip()))
        l2_by_c6: dict[str, list[tuple[str, str]]] = {}
        l3_by_c6: dict[str, list[tuple[str, str]]] = {}
        con_by_c6: dict[str, list[tuple[str, str, int | None]]] = {}
        board_map: dict[str, dict[str, list[str]]] = {}

        if c6_uniq:
            conn_t = self._open_db("ths_board.db")
            if conn_t is not None:
                try:
                    with contextlib.closing(conn_t):
                        ph = ",".join("?" for _ in c6_uniq)
                        try:
                            for b_code, b_name, sw_lv, st_c in conn_t.execute(
                                f"SELECT b.code, b.name, b.sw_level, m.stock "
                                f"FROM board b JOIN board_member m ON m.board_code = b.code "
                                f"WHERE b.sw_level IN (2, 3) AND m.stock IN ({ph})",
                                c6_uniq,
                            ).fetchall():
                                c6 = str(st_c or "").strip()
                                bc = str(b_code or "").strip()
                                bn = str(b_name or "").strip()
                                if not c6 or not bn:
                                    continue
                                if int(sw_lv or 0) == 2:
                                    l2_by_c6.setdefault(c6, []).append((bc, bn))
                                elif int(sw_lv or 0) == 3:
                                    l3_by_c6.setdefault(c6, []).append((bc, bn))
                        except Exception:  # noqa: BLE001
                            pass
                        try:
                            for c_code, c_name, n_mem, st_c in conn_t.execute(
                                f"SELECT c.code, c.name, c.n_members, m.stock "
                                f"FROM concept c JOIN concept_member m ON m.concept_code = c.code "
                                f"WHERE m.stock IN ({ph})",
                                c6_uniq,
                            ).fetchall():
                                c6 = str(st_c or "").strip()
                                cc = str(c_code or "").strip()
                                cn = str(c_name or "").strip()
                                if not c6 or not cn:
                                    continue
                                nm_i = int(n_mem) if n_mem is not None else None
                                con_by_c6.setdefault(c6, []).append((cc, cn, nm_i))
                        except Exception:  # noqa: BLE001
                            pass
                except Exception:  # noqa: BLE001
                    pass

        l2_regime_key = f"sel_l2_regime:{w_iso}"
        l2_regime_map: dict[str, str] | None = self.mem_cache.get_kv(session_id, l2_regime_key)
        con_d5_map: dict[str, float | None] = {}

        conn_a = self._open_db("amv_board.db")
        if conn_a is not None:
            try:
                with contextlib.closing(conn_a):
                    if l2_regime_map is None:
                        l2_regime_map = {}
                        reg_lib = self._get_lib("amv_regime")
                        compute_fn = getattr(reg_lib, "compute_regime", None) if reg_lib is not None else None
                        if callable(compute_fn):
                            try:
                                dts = [
                                    str(r[0])
                                    for r in conn_a.execute(
                                        "SELECT date FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT 120",
                                        (w_iso,),
                                    ).fetchall()
                                    if r and r[0]
                                ]
                                lo_iso = dts[-1] if dts else w_iso
                                by_code: dict[str, tuple[list[str], list[float]]] = {}
                                for sc, dt_s, amv_v in conn_a.execute(
                                    "SELECT code, date, amv FROM sector_daily "
                                    "WHERE date >= ? AND date <= ? AND level = 'L2' ORDER BY date ASC",
                                    (lo_iso, w_iso),
                                ).fetchall():
                                    if amv_v is None:
                                        continue
                                    ent = by_code.setdefault(str(sc), ([], []))
                                    ent[0].append(str(dt_s))
                                    ent[1].append(float(amv_v))
                                for sc, (ds_l, vs_l) in by_code.items():
                                    if len(vs_l) < 5:
                                        continue
                                    try:
                                        st_arr = (compute_fn(ds_l, vs_l) or {}).get("state") or []
                                        if st_arr and st_arr[-1]:
                                            l2_regime_map[sc] = str(st_arr[-1])
                                    except Exception:  # noqa: BLE001
                                        continue
                            except Exception:  # noqa: BLE001
                                pass
                        self.mem_cache.put_kv(session_id, l2_regime_key, l2_regime_map)

                    try:
                        for cc, _cn, d5_v in conn_a.execute(
                            "SELECT code, name, d5 FROM sector_daily WHERE date = ? AND level = 'CONCEPT'",
                            (w_iso,),
                        ).fetchall():
                            con_d5_map[str(cc)] = float(d5_v) if d5_v is not None else None
                    except Exception:  # noqa: BLE001
                        pass
            except Exception:  # noqa: BLE001
                if l2_regime_map is None:
                    l2_regime_map = {}

        if l2_regime_map is None:
            l2_regime_map = {}

        primary_l2: dict[str, tuple[str, str]] = {}
        concept_by_c6: dict[str, dict[str, Any]] = {}
        for c6 in c6_uniq:
            l2s = l2_by_c6.get(c6) or []
            l3s = l3_by_c6.get(c6) or []
            cons = con_by_c6.get(c6) or []
            if l2s:
                primary_l2[c6] = l2s[0]
            if l2s or l3s or cons:
                board_map[c6] = {
                    "ind": [n for _, n in l2s],
                    "ind3": [n for _, n in l3s],
                    "con": [n for _, n, _ in cons],
                    "ind_codes": [c for c, _ in l2s if c],
                    "ind3_codes": [c for c, _ in l3s if c],
                    "con_codes": [c for c, _, _ in cons if c],
                }
            # 过滤泛概念，按当日因果 5 日份额变动 d5 排序选出 Top1 热门概念
            specific = [
                (cc, cn, nm_i, con_d5_map.get(cc))
                for cc, cn, nm_i in cons
                if cn not in self._GENERIC_CONCEPT_NAMES and (nm_i is None or nm_i <= 600)
            ]
            if specific:
                specific.sort(
                    key=lambda x: (
                        x[3] is not None,
                        x[3] if x[3] is not None else -999.0,
                        -(x[2] if x[2] is not None else 9999),
                    ),
                    reverse=True,
                )
                top_cc, top_cn, top_nm, top_d5 = specific[0]
                more_names = [x[1] for x in specific[1:5] if x[1] != top_cn]
                concept_by_c6[c6] = {
                    "code": top_cc,
                    "n": top_cn,
                    "src": "hot",
                    "d5": round(float(top_d5) * 100.0, 2) if top_d5 is not None else None,
                    "m": top_nm,
                    "more": more_names,
                }

        return {
            "primary_l2": primary_l2,
            "l2_regime": l2_regime_map,
            "concept_by_c6": concept_by_c6,
            "board_map": board_map,
        }

    def _compute_stock_selection_row(
        self,
        ts_code: str,
        name: str,
        sector: dict[str, Any] | str | None,
        bars: list[dict[str, Any]],
        *,
        mcap_yi: float | None = None,
        flow_yi: float | None = None,
        concept: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if len(bars) < 2:
            return None
        closes = [float(b["close"]) for b in bars if float(b.get("close") or 0) > 0]
        highs = [float(b["high"]) for b in bars if float(b.get("close") or 0) > 0]
        lows = [float(b["low"]) for b in bars if float(b.get("close") or 0) > 0]
        vols = [float(b.get("volume") or 0.0) for b in bars if float(b.get("close") or 0) > 0]
        if len(closes) < 2:
            return None
        c_last = closes[-1]
        c_prev = closes[-2]
        pct = round((c_last / c_prev - 1.0) * 100.0, 2) if c_prev > 0 else 0.0
        y_ser, w_ser = self._yellow_white(closes)
        w_last = w_ser[-1] if w_ser else None
        y_last = y_ser[-1] if y_ser else None
        j_val = _compute_kdj_j(highs, lows, closes)

        avg20 = sum(vols[-21:-1]) / len(vols[-21:-1]) if len(vols) >= 6 else (vols[-1] or 1.0)
        vol_ratio = round(vols[-1] / avg20, 2) if avg20 > 0 else 1.0

        badges: list[dict[str, str]] = []
        if j_val is not None and j_val < 20.0:
            badges.append(dict(self._REPLAY_BADGE_META["B1"]))
        if w_last is not None and y_last is not None and c_last > w_last and w_last > y_last:
            badges.append(dict(self._REPLAY_BADGE_META["多头"]))
        if vol_ratio >= 1.8 and pct > 0:
            badges.append(dict(self._REPLAY_BADGE_META["放量"]))
        if pct >= 5.0:
            badges.append(dict(self._REPLAY_BADGE_META["强势"]))

        tail_n = min(30, len(closes))
        spark = {
            "close": [round(x, 3) for x in closes[-tail_n:]],
            "white": [round(x, 3) if x is not None else None for x in w_ser[-tail_n:]],
            "yellow": [round(x, 3) if x is not None else None for x in y_ser[-tail_n:]],
        }
        defense = round(min(lows[-5:]), 2) if len(lows) >= 5 else round(lows[-1], 2)
        if mcap_yi is None:
            # 纯在线无本地股本表兜底：按近 20 日均成交额反推合理流通市值（默认 ~2.5% 换手），避免默认 50-3000 亿筛选全过滤
            amts = [
                float(b.get("amount") or 0.0) or (float(b.get("volume") or 0.0) * float(b.get("close") or 0.0))
                for b in bars[-20:]
            ]
            pos_amts = [a for a in amts if a > 0]
            if pos_amts:
                avg_amt = sum(pos_amts) / len(pos_amts)
                mcap_yi = round(max(55.0, min(2600.0, (avg_amt / 0.025) / 1e8)), 1)
            else:
                mcap_yi = 150.0
        c6 = _code6(ts_code)
        sector_obj: dict[str, Any] | None = None
        if isinstance(sector, dict) and str(sector.get("name") or "").strip():
            sector_obj = {
                "code": str(sector.get("code") or ""),
                "name": str(sector.get("name") or "").strip(),
                "regime": str(sector.get("regime") or ""),
            }
        elif isinstance(sector, str) and sector.strip():
            sector_obj = {"code": "", "name": sector.strip(), "regime": ""}
        return {
            "code": ts_code,
            "code6": c6,
            "name": name or self.get_stock_name(ts_code) or ts_code,
            "badges": badges,
            "sector": sector_obj,
            "concept": concept if isinstance(concept, dict) and concept.get("n") else None,
            "pct": pct,
            "pct_5m": None,
            "vol_ratio": vol_ratio,
            "j": j_val,
            "mcap_yi": mcap_yi,
            "flow_yi": flow_yi,
            "defense": defense,
            "spark": spark,
            "zg_clean": True,
            "price": round(c_last, 3),
            "close": round(c_last, 3),
            "_avg20_lots": round(avg20 / 100.0, 2) if avg20 > 0 else None,
        }

    def build_replay_selection_stocks(
        self,
        date8: str,
        as_of_time: str = "15:00:00",
        *,
        session_id: str = "default",
        watch_codes: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """构建回放态个股选股快照（panel_history 优先 → 本地 DB <300ms → 纯 eltdx ~1s + 1m 现价叠加）。"""
        d8 = norm_date8(date8)
        cutoff = parse_hhmm(as_of_time)
        w_daily = self.prev_trading_date(d8) if cutoff < 1500 else d8
        if not w_daily:
            w_daily = d8
        w_iso = date8_to_iso(w_daily)
        hms = f"{cutoff // 100:02d}:{cutoff % 100:02d}:00"
        phase = "post_close" if cutoff >= 1500 else ("pre_open" if cutoff < 925 else "intraday")

        cache_key = f"sel_stocks:{w_daily}"
        base_doc = self.mem_cache.get_kv(session_id, cache_key)

        if base_doc is None:
            # 1. 优先命中历史归档 panel_history/<w_daily>/selection_latest.json
            arch = _read_json_ro(_paths.PANEL_HISTORY_DIR / w_daily / "selection_latest.json")
            if isinstance(arch, dict) and isinstance(arch.get("groups"), list) and arch["groups"]:
                base_doc = arch
            else:
                rows_all: list[dict[str, Any]] = []
                cand_list: list[tuple[str, str, str, str, float | None]] = []
                seen: set[str] = set()
                float_shares_map: dict[str, float] = {}
                amv_yi_map: dict[str, float] = {}

                # 2. 本地 amv_board.db::stock_top（按 stock_code 去重取 Top 80 活跃股，优先匹配 L2 行业名）
                conn_a = self._open_db("amv_board.db")
                if conn_a is not None:
                    try:
                        with contextlib.closing(conn_a):
                            sec_names: dict[str, str] = {}
                            for sc, sn in conn_a.execute(
                                "SELECT code, name FROM sector_daily WHERE date = ?", (w_iso,)
                            ).fetchall():
                                sec_names[str(sc)] = str(sn or "")
                            try:
                                top_rows = conn_a.execute(
                                    "SELECT st.stock_code, MAX(st.stock_name), "
                                    "COALESCE(MAX(CASE WHEN sm.level = 'L2' THEN st.sector_code END), MAX(st.sector_code)), "
                                    "MAX(st.amt) AS max_amt "
                                    "FROM stock_top st LEFT JOIN sector_meta sm ON sm.code = st.sector_code "
                                    "WHERE st.date = ? GROUP BY st.stock_code ORDER BY max_amt DESC LIMIT 80",
                                    (w_iso,),
                                ).fetchall()
                            except Exception:  # noqa: BLE001 - 小测试库无 sector_meta 时回退单表去重
                                top_rows = conn_a.execute(
                                    "SELECT stock_code, MAX(stock_name), MAX(sector_code), MAX(amt) AS max_amt "
                                    "FROM stock_top WHERE date = ? GROUP BY stock_code ORDER BY max_amt DESC LIMIT 80",
                                    (w_iso,),
                                ).fetchall()
                            for sc, sn, secc, amt in top_rows:
                                ts = normalize_ts_code(str(sc or ""))
                                if not ts or ts in seen or is_index_code(ts):
                                    continue
                                seen.add(ts)
                                secc_s = str(secc or "").strip()
                                flow_yi = round(float(amt or 0.0) / 1e8, 2) if amt else None
                                cand_list.append((ts, str(sn or ""), secc_s, sec_names.get(secc_s, ""), flow_yi))

                            # 批量读取当日 stock_state(sh=流通股本) 与 stock_amv(amv=活跃市值)
                            c6_probe = [_code6(c[0]) for c in cand_list]
                            for wc in (watch_codes or ()):
                                w_ts = glb_to_ts(wc)
                                if w_ts and not is_index_code(w_ts):
                                    c6_probe.append(_code6(w_ts))
                            c6_probe = list(dict.fromkeys(c for c in c6_probe if c))
                            if c6_probe:
                                ph_s = ",".join("?" for _ in c6_probe)
                                try:
                                    for st_c, sh_v in conn_a.execute(
                                        f"SELECT stock, sh FROM stock_state WHERE date = ? AND stock IN ({ph_s})",
                                        [w_iso, *c6_probe],
                                    ).fetchall():
                                        if sh_v and float(sh_v) > 0:
                                            float_shares_map[str(st_c)] = float(sh_v)
                                except Exception:  # noqa: BLE001
                                    pass
                                try:
                                    for st_c, amv_v in conn_a.execute(
                                        f"SELECT stock, amv FROM stock_amv WHERE date = ? AND stock IN ({ph_s})",
                                        [w_iso, *c6_probe],
                                    ).fetchall():
                                        if amv_v and float(amv_v) > 0:
                                            amv_yi_map[str(st_c)] = round(float(amv_v) / 1e8, 1)
                                except Exception:  # noqa: BLE001
                                    pass
                    except Exception:  # noqa: BLE001
                        cand_list = []

                # 附加关注池
                for wc in (watch_codes or ()):
                    ts = glb_to_ts(wc)
                    if ts and ts not in seen and not is_index_code(ts):
                        seen.add(ts)
                        cand_list.append((ts, self.get_stock_name(ts), "", "自选关注", None))

                # 3. 纯开源无本地库（或候选不足 40 只）：补齐 HS300 成分 + 高流动核心股至 80 只
                if len(cand_list) < 40:
                    hs300 = self.mem_cache.get_hs300_members() if self.mem_cache.has_hist_call() else []
                    for ts, nm in hs300[:80]:
                        if len(cand_list) >= 80:
                            break
                        if ts not in seen and not is_index_code(ts):
                            seen.add(ts)
                            cand_list.append((ts, nm, "", "沪深300", None))
                    for ts, nm, sec in CURATED_LIQUID_STOCKS:
                        if len(cand_list) >= 80:
                            break
                        if ts not in seen:
                            seen.add(ts)
                            cand_list.append((ts, nm, "", sec, None))

                # 本地库批量读取日线 + PIT 流通股本（float_shares_events <= w_daily）
                local_bars_map: dict[str, list[dict[str, Any]]] = {}
                conn_tp = self._open_db("track_pool.db")
                if conn_tp is not None and cand_list:
                    try:
                        with contextlib.closing(conn_tp):
                            c_codes = [c[0] for c in cand_list[:80]]
                            ph = ",".join("?" for _ in c_codes)
                            start_probe = (
                                _dt.datetime.strptime(w_daily, "%Y%m%d").date() - _dt.timedelta(days=120)
                            ).strftime("%Y%m%d")
                            sql_k = (
                                f"SELECT ts_code, trade_date, open, high, low, close, vol, amount "
                                f"FROM kline WHERE ts_code IN ({ph}) AND trade_date >= ? AND trade_date <= ? "
                                "ORDER BY ts_code ASC, trade_date ASC"
                            )
                            for ts, td, o, h, l, c, v, a in conn_tp.execute(
                                sql_k, [*c_codes, start_probe, w_daily]
                            ).fetchall():
                                if None in (o, h, l, c):
                                    continue
                                local_bars_map.setdefault(str(ts), []).append({
                                    "trade_date": str(td),
                                    "open": float(o), "high": float(h), "low": float(l), "close": float(c),
                                    "volume": float(v or 0.0), "amount": float(a or 0.0),
                                })

                            # 为缺失 stock_state.sh 的标的查 PIT 流通股本（float_shares_events eff_date <= w_daily）
                            need_fs = [c for c in c_codes if _code6(c) not in float_shares_map]
                            if need_fs:
                                ph_f = ",".join("?" for _ in need_fs)
                                try:
                                    for ts_f, fs_v in conn_tp.execute(
                                        f"SELECT ts_code, float_shares FROM float_shares_events "
                                        f"WHERE ts_code IN ({ph_f}) AND eff_date <= ? "
                                        "ORDER BY ts_code ASC, eff_date ASC",
                                        [*need_fs, w_daily],
                                    ).fetchall():
                                        if fs_v and float(fs_v) > 0:
                                            float_shares_map[_code6(str(ts_f))] = float(fs_v)
                                except Exception:  # noqa: BLE001
                                    pass
                                still_need = [c for c in need_fs if _code6(c) not in float_shares_map]
                                if still_need:
                                    ph_a = ",".join("?" for _ in still_need)
                                    try:
                                        for ts_f, fs_v in conn_tp.execute(
                                            f"SELECT ts_code, float_shares FROM float_anchor WHERE ts_code IN ({ph_a})",
                                            still_need,
                                        ).fetchall():
                                            if fs_v and float(fs_v) > 0:
                                                float_shares_map[_code6(str(ts_f))] = float(fs_v)
                                    except Exception:  # noqa: BLE001
                                        pass
                    except Exception:  # noqa: BLE001
                        local_bars_map = {}

                missing_for_online = [c[0] for c in cand_list[:80] if c[0] not in local_bars_map]
                if missing_for_online and self.mem_cache.has_hist_call():
                    gap = self.mem_cache.trading_days_gap(w_daily)
                    self.mem_cache.batch_load_daily_raw(
                        session_id, missing_for_online, count=min(800, max(65, gap + 65))
                    )

                board_meta = self._load_replay_board_meta(
                    w_iso, [_code6(c[0]) for c in cand_list[:80]], session_id
                )
                primary_l2 = board_meta["primary_l2"]
                l2_regime_map = board_meta["l2_regime"]
                concept_by_c6 = board_meta["concept_by_c6"]
                board_map = board_meta["board_map"]

                for ts, nm, fb_sec_code, fb_sec_name, flow_yi in cand_list[:80]:
                    bars = local_bars_map.get(ts)
                    if not bars and self.mem_cache.has_hist_call():
                        bars = self.mem_cache.get_daily_pit(
                            session_id, ts, w_daily, limit=65, adjust="qfq_at_asof"
                        )
                    if not bars:
                        continue
                    c6 = _code6(ts)
                    last_c = float(bars[-1].get("close") or 0.0)
                    sh_val = float_shares_map.get(c6)
                    mcap_val: float | None = None
                    if sh_val and sh_val > 0 and last_c > 0:
                        mcap_val = round(sh_val * last_c / 1e8, 1)
                    elif c6 in amv_yi_map:
                        mcap_val = amv_yi_map[c6]
                    if c6 in primary_l2:
                        s_code, s_name = primary_l2[c6]
                    elif fb_sec_name:
                        s_code, s_name = fb_sec_code, fb_sec_name
                    else:
                        s_code, s_name = "", ""
                    sector_obj = (
                        {"code": s_code, "name": s_name, "regime": l2_regime_map.get(s_code, "")}
                        if s_name
                        else None
                    )
                    if sector_obj and c6 not in board_map:
                        board_map[c6] = {
                            "ind": [s_name],
                            "ind3": [],
                            "con": [],
                            "ind_codes": [s_code] if s_code else [],
                            "ind3_codes": [],
                            "con_codes": [],
                        }
                    con_raw = concept_by_c6.get(c6)
                    con_obj = (
                        {
                            "n": con_raw["n"],
                            "src": con_raw["src"],
                            "d5": con_raw["d5"],
                            "m": con_raw["m"],
                            "more": con_raw["more"],
                        }
                        if con_raw
                        else None
                    )
                    row = self._compute_stock_selection_row(
                        ts, nm, sector_obj, bars, mcap_yi=mcap_val, flow_yi=flow_yi, concept=con_obj
                    )
                    if row is not None:
                        rows_all.append(row)

                rows_all.sort(key=lambda r: (-(r.get("flow_yi") or 0.0), -(r.get("vol_ratio") or 0.0), r["code"]))
                watch_set = {glb_to_ts(c) for c in (watch_codes or ()) if glb_to_ts(c)}
                g_active = rows_all[:80]
                g_b1 = [r for r in rows_all if r.get("j") is not None and float(r["j"]) < 20.0][:40]
                g_bull = [
                    r for r in rows_all
                    if any((b.get("label") == "多头" if isinstance(b, dict) else b == "多头") for b in (r.get("badges") or []))
                ][:40]
                g_vol = [r for r in rows_all if float(r.get("vol_ratio") or 0.0) >= 1.5][:40]
                g_watch = [r for r in rows_all if r["code"] in watch_set]

                groups: list[dict[str, Any]] = [
                    {"key": "active", "label": "精选活跃", "rows": g_active},
                    {"key": "b1_low", "label": "低位B1(J<20)", "rows": g_b1},
                    {"key": "trend_bull", "label": "趋势多头", "rows": g_bull},
                    {"key": "vol_surge", "label": "放量异动", "rows": g_vol},
                ]
                if g_watch:
                    groups.append({"key": "watchlist", "label": "自选池", "rows": g_watch})

                ind_opts_map: dict[tuple[str, str], dict[str, str]] = {}
                con_opts_map: dict[tuple[str, str], dict[str, str]] = {}
                sec_names_set: set[str] = set()
                for r in rows_all:
                    sec_d = r.get("sector")
                    if isinstance(sec_d, dict) and sec_d.get("name"):
                        sn = str(sec_d["name"])
                        sc = str(sec_d.get("code") or "")
                        sec_names_set.add(sn)
                        ind_opts_map[(sc, sn)] = {"code": sc, "name": sn}
                    c6_r = str(r.get("code6") or "")
                    cr = concept_by_c6.get(c6_r)
                    if cr and cr.get("n"):
                        cn = str(cr["n"])
                        cc = str(cr.get("code") or "")
                        con_opts_map[(cc, cn)] = {"code": cc, "name": cn}
                sig_defs = [
                    dict(self._REPLAY_BADGE_META["B1"]),
                    dict(self._REPLAY_BADGE_META["多头"]),
                    dict(self._REPLAY_BADGE_META["放量"]),
                    dict(self._REPLAY_BADGE_META["强势"]),
                ]

                base_doc = {
                    "meta": {
                        "schema_version": "1.0.0",
                        "document_type": "selection",
                        "generated_at": f"{date8_to_iso(d8)} {hms}",
                        "source": "sim:replay_selection",
                        "signal_date": w_iso,
                    },
                    "date": w_iso,
                    "mode": "intraday",
                    "error": None,
                    "asof": {"signal_date": w_iso, "replay_time": hms},
                    "filters": {},
                    "filter_options": {
                        "sectors": sorted(sec_names_set),
                        "industries": sorted(ind_opts_map.values(), key=lambda x: (x["name"], x["code"])),
                        "concepts": sorted(con_opts_map.values(), key=lambda x: (x["name"], x["code"])),
                    },
                    "group_sigs": {g["key"]: list(sig_defs) for g in groups},
                    "group_filters": {},
                    "board_map": board_map,
                    "hot_concepts": {},
                    "stats": {"hits": len(rows_all), "groups": len(groups), "scored": len(rows_all)},
                    "warnings": [],
                    "score_warn": [],
                    "freshness": {
                        "state": "fresh",
                        "snapshot_date": w_iso,
                        "expected_date": w_iso,
                        "produce_by": "18:00",
                        "today_pending": False,
                    },
                    "pool": None,
                    "groups": groups,
                }
            self.mem_cache.put_kv(session_id, cache_key, base_doc)

        # 深拷贝并按内存已缓存 1m 快速叠加现价/pct/pct_5m（不触发大批量额外 RPC）
        out = copy.deepcopy(base_doc)
        bucket = self.mem_cache._bucket(session_id)  # noqa: SLF001
        em = _elapsed_trading_minutes(cutoff)
        for grp in (out.get("groups") or []):
            if not isinstance(grp, dict):
                continue
            for r in (grp.get("rows") or []):
                if not isinstance(r, dict):
                    continue
                ts = glb_to_ts(r.get("code") or r.get("code6") or "")
                with self.mem_cache._lock:  # noqa: SLF001
                    hit_1m = bucket.minute_1m.get((ts, d8))
                if hit_1m is None or not hit_1m[2]:
                    continue
                sliced = _tuples_to_minute_dicts(d8, hit_1m[2], cutoff_hhmm=cutoff)
                if not sliced:
                    continue
                last_c = float(sliced[-1]["close"])
                prev_c = float(r.get("close") or 0.0)
                if prev_c > 0 and last_c > 0:
                    r["price"] = round(last_c, 3)
                    r["close"] = round(last_c, 3)
                    r["pct"] = round((last_c / prev_c - 1.0) * 100.0, 2)
                if len(sliced) >= 2:
                    ref5 = float(sliced[max(0, len(sliced) - 6)]["close"])
                    if ref5 > 0:
                        r["pct_5m"] = round((last_c / ref5 - 1.0) * 100.0, 2)
                avg20_l = r.get("_avg20_lots")
                if avg20_l and float(avg20_l) > 0 and em > 0:
                    cum_lots = sum(float(x.get("vol_lots") or 0.0) for x in sliced)
                    if cum_lots > 0:
                        r["vol_ratio"] = round((cum_lots / em) / (float(avg20_l) / 240.0), 2)

        meta = out.setdefault("meta", {})
        meta["live_phase"] = phase
        meta["live_asof"] = f"{date8_to_iso(d8)} {hms}"
        meta["live_trade_date"] = d8
        meta["live_pct_applied"] = True
        meta["frozen_close"] = cutoff >= 1500
        return out

    def build_replay_selection_etfs(
        self,
        date8: str,
        as_of_time: str = "15:00:00",
        *,
        session_id: str = "default",
    ) -> dict[str, Any]:
        """构建回放态 ETF 快照（etf_snapshot_latest 同构：内置 ~160 活跃 ETF 纯 eltdx ~1s 现算 + 1m 实时叠加）。"""
        d8 = norm_date8(date8)
        cutoff = parse_hhmm(as_of_time)
        w_daily = self.prev_trading_date(d8) if cutoff < 1500 else d8
        if not w_daily:
            w_daily = d8
        w_iso = date8_to_iso(w_daily)
        hms = f"{cutoff // 100:02d}:{cutoff % 100:02d}:00"
        phase = "post_close" if cutoff >= 1500 else ("pre_open" if cutoff < 925 else "intraday")

        cache_key = f"sel_etfs:{w_daily}"
        base_doc = self.mem_cache.get_kv(session_id, cache_key)

        if base_doc is None:
            arch = _read_json_ro(_paths.PANEL_HISTORY_DIR / w_daily / "etf_snapshot_latest.json")
            if isinstance(arch, dict) and isinstance(arch.get("rows"), list) and arch["rows"]:
                base_doc = arch
            else:
                etf_codes = [c[0] for c in CURATED_ACTIVE_ETFS]
                if self.mem_cache.has_hist_call():
                    gap = self.mem_cache.trading_days_gap(w_daily)
                    self.mem_cache.batch_load_daily_raw(
                        session_id, etf_codes, count=min(800, max(65, gap + 65))
                    )
                rows_out: list[dict[str, Any]] = []
                for ts, nm, cat, sub in CURATED_ACTIVE_ETFS:
                    bars = self.get_daily_bars(ts, w_daily, limit=65, adjust="qfq_at_asof", session_id=session_id)
                    if len(bars) < 2:
                        continue
                    closes = [float(b["close"]) for b in bars if float(b.get("close") or 0) > 0]
                    highs = [float(b["high"]) for b in bars if float(b.get("close") or 0) > 0]
                    amts = [float(b.get("amount") or 0.0) for b in bars]
                    if len(closes) < 2:
                        continue
                    c_now = closes[-1]
                    c_prev = closes[-2]
                    pct = round((c_now / c_prev - 1.0) * 100.0, 2) if c_prev > 0 else 0.0
                    pct5 = round((c_now / closes[-6] - 1.0) * 100.0, 2) if len(closes) >= 6 and closes[-6] > 0 else None
                    pct20 = round((c_now / closes[-21] - 1.0) * 100.0, 2) if len(closes) >= 21 and closes[-21] > 0 else None
                    ma20 = sum(closes[-20:]) / len(closes[-20:]) if len(closes) >= 5 else c_now
                    above_ma20 = bool(c_now >= ma20)
                    hi60 = max(highs[-60:]) if highs else c_now
                    dist_hi60 = round((c_now / hi60 - 1.0) * 100.0, 2) if hi60 > 0 else 0.0
                    amt_now = amts[-1] if amts else 0.0
                    avg20_amt = sum(amts[-21:-1]) / len(amts[-21:-1]) if len(amts) >= 6 else (amt_now or 1.0)
                    ratio = round(amt_now / avg20_amt, 2) if avg20_amt > 0 else 1.0
                    rows_out.append({
                        "code": ts,
                        "name": nm,
                        "cat": cat,
                        "sub": sub,
                        "close": round(c_now, 3),
                        "pct": pct,
                        "pct5": pct5,
                        "pct20": pct20,
                        "above_ma20": above_ma20,
                        "dist_hi60": dist_hi60,
                        "amount": round(amt_now, 2),
                        "avg20_amount": round(avg20_amt, 2),
                        "ratio": ratio,
                        "tail30_ratio": None,
                        "split_suspect": False,
                    })
                base_doc = {
                    "date": w_iso,
                    "generated_at": f"{date8_to_iso(d8)} {hms}",
                    "meta": {
                        "schema_version": "1.0.0",
                        "document_type": "etf_snapshot",
                        "source": "sim:replay_etfs",
                        "warnings": [],
                    },
                    "rows": rows_out,
                }
            self.mem_cache.put_kv(session_id, cache_key, base_doc)

        out = copy.deepcopy(base_doc)
        bucket = self.mem_cache._bucket(session_id)  # noqa: SLF001
        em = _elapsed_trading_minutes(cutoff)
        for r in (out.get("rows") or []):
            if not isinstance(r, dict):
                continue
            ts = glb_to_ts(r.get("code") or "")
            with self.mem_cache._lock:  # noqa: SLF001
                hit_1m = bucket.minute_1m.get((ts, d8))
            if hit_1m is None or not hit_1m[2]:
                continue
            sliced = _tuples_to_minute_dicts(d8, hit_1m[2], cutoff_hhmm=cutoff)
            if not sliced:
                continue
            last_c = float(sliced[-1]["close"])
            prev_c = float(r.get("close") or 0.0)
            if prev_c > 0 and last_c > 0:
                r["close"] = round(last_c, 3)
                r["pct"] = round((last_c / prev_c - 1.0) * 100.0, 2)
            amt_sum = sum(float(x.get("amount") or 0.0) for x in sliced)
            if amt_sum > 0:
                r["amount"] = round(amt_sum, 2)
                avg20_a = float(r.get("avg20_amount") or 0.0)
                if avg20_a > 0 and em > 0:
                    r["ratio"] = round((amt_sum / em) / (avg20_a / 240.0), 2)

        meta = out.setdefault("meta", {})
        meta["live_phase"] = phase
        meta["live_asof"] = f"{date8_to_iso(d8)} {hms}"
        meta["live_trade_date"] = d8
        meta["live_pct_applied"] = True
        meta["frozen_close"] = cutoff >= 1500
        return out

    # ------------------------------------------------------------ 跳下一次异动扫描

    def find_next_anomaly_time(
        self,
        codes: Iterable[str],
        date8: str,
        cur_time: str | int,
        *,
        session_id: str = "default",
        amp_pct_threshold: float = 1.5,
        vol_mult_threshold: float = 3.0,
    ) -> dict[str, Any] | None:
        """扫描内存 1m（或 5m 兜底）序列，找 cur_time 之后下一次异动（振幅>=1.5% / 量能>=3x / 触板炸板）。"""
        d8 = norm_date8(date8)
        cur_hm = parse_hhmm(cur_time)
        norm_codes = list(dict.fromkeys(glb_to_ts(c) for c in codes if glb_to_ts(c)))[:25]
        if not d8 or not norm_codes or cur_hm >= 1500:
            return None

        # 确保关注标的单日 1m 已载入内存
        self.mem_cache.batch_load_1m_days(session_id, norm_codes, [d8])

        candidates: list[dict[str, Any]] = []
        for code in norm_codes:
            pack = self.get_intraday_bars(code, d8, as_of_time=1500, freq="auto", session_id=session_id)
            bars = pack.get("bars") or []
            if not bars:
                continue
            name = self.get_stock_name(code) or code
            hist = self.get_daily_bars(code, d8, limit=2, adjust="raw", strict_before=True, session_id=session_id)
            prev_c = float(hist[-1]["raw_close"]) if hist else (float(pack["prev_close"]) if pack.get("prev_close") else None)
            lim_up, lim_dn = (
                calc_limit_prices(prev_c, code, name)
                if (prev_c and prev_c > 0 and not is_index_code(code))
                else (None, None)
            )
            eps = tick_size(code) * 0.5

            # 统计已走过的基准均量
            past_vols: list[float] = []
            prev_bar: dict[str, Any] | None = None
            was_sealed_up = False
            for b in bars:
                hm = int(b["hhmm"])
                vol = float(b.get("vol_lots") or 0.0)
                o, h, l, c = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
                if hm <= cur_hm:
                    if vol > 0:
                        past_vols.append(vol)
                    if lim_up is not None:
                        was_sealed_up = c >= lim_up - eps
                    prev_bar = b
                    continue

                ref = float(prev_bar["close"]) if prev_bar and float(prev_bar["close"]) > 0 else o
                t_lbl = b["time"]
                hit_kind = ""
                hit_detail = ""

                # 1. 涨停 / 炸板 / 跌停（优先级最高）
                if lim_up is not None and h >= lim_up - eps and not was_sealed_up:
                    hit_kind = "limit_up"
                    hit_detail = f"{name}({code}) {t_lbl} 触及涨停 {lim_up:.2f}"
                elif lim_up is not None and was_sealed_up and l < lim_up - eps:
                    hit_kind = "seal_break"
                    hit_detail = f"{name}({code}) {t_lbl} 涨停炸板（低至 {l:.2f}）"
                elif lim_dn is not None and l <= lim_dn + eps:
                    hit_kind = "limit_down"
                    hit_detail = f"{name}({code}) {t_lbl} 触及跌停 {lim_dn:.2f}"

                # 2. 单根振幅 / 跳变 >= 1.5%
                if not hit_kind and ref > 0:
                    amp_pct = (h - l) / ref * 100.0
                    chg_pct = (c / ref - 1.0) * 100.0
                    if amp_pct >= amp_pct_threshold or abs(chg_pct) >= amp_pct_threshold:
                        hit_kind = "amplitude"
                        hit_detail = f"{name}({code}) {t_lbl} 异动波动（涨跌 {chg_pct:+.2f}% / 振幅 {amp_pct:.2f}%）"

                # 3. 放量 >= 3x 均量
                if not hit_kind and len(past_vols) >= 5 and vol > 0:
                    avg_v = sum(past_vols[-20:]) / len(past_vols[-20:])
                    if avg_v > 0 and vol >= avg_v * vol_mult_threshold:
                        mult = vol / avg_v
                        hit_kind = "vol_surge"
                        hit_detail = f"{name}({code}) {t_lbl} 放量异动（{mult:.1f}x 均量，价 {c:.2f}）"

                if hit_kind:
                    candidates.append({
                        "hhmm": hm,
                        "time": t_lbl,
                        "time_hms": f"{hm // 100:02d}:{hm % 100:02d}:00",
                        "kind": hit_kind,
                        "ts_code": code,
                        "name": name,
                        "detail": hit_detail,
                    })
                    break

                if vol > 0:
                    past_vols.append(vol)
                if lim_up is not None:
                    was_sealed_up = c >= lim_up - eps
                prev_bar = b

        if not candidates:
            return None
        candidates.sort(key=lambda x: int(x["hhmm"]))
        earliest_hm = int(candidates[0]["hhmm"])
        same_min = [c for c in candidates if int(c["hhmm"]) == earliest_hm][:6]
        head = same_min[0]
        return {
            **head,
            "events": same_min,
        }

    # ------------------------------------------------------------ 防剧透历史环境快照

    def _query_sentiment_at(self, w_daily: str) -> dict[str, Any] | None:
        conn = self._open_db("track_pool.db")
        if conn is None:
            return None
        try:
            with contextlib.closing(conn):
                cur = conn.execute(
                    "SELECT trade_date, ts, stage, stage_note, zt_total, dt_total, height, "
                    "lb2plus, up_cnt, down_cnt, reseal_rate, premium "
                    "FROM sentiment WHERE trade_date <= ? "
                    "ORDER BY trade_date DESC, CASE WHEN ts='close' THEN 0 ELSE 1 END ASC LIMIT 1",
                    (w_daily,),
                )
                rows = _rows_as_dicts(cur)
                if not rows:
                    return None
                row = rows[0]
                row["score"] = _score_sentiment(row)
                return row
        except Exception:  # noqa: BLE001
            return None

    def _query_panic_at(self, w_daily: str) -> dict[str, Any] | None:
        doc = self._read_panel("panic_breadth")
        if not isinstance(doc, dict):
            return None
        series = doc.get("series") or []
        best = None
        for row in series:
            if not isinstance(row, dict):
                continue
            rd = norm_date8(row.get("date"))
            if rd and rd <= w_daily:
                best = row
            elif rd and rd > w_daily:
                break
        return best

    def _query_index_880008_at(self, w_daily: str, limit: int = 20, *, session_id: str = "default") -> list[dict[str, Any]]:
        doc = self._read_thermometer_880008()
        if isinstance(doc, dict):
            series = doc.get("series") or []
            filtered = [
                r for r in series
                if isinstance(r, dict) and norm_date8(r.get("date")) and norm_date8(r.get("date")) <= w_daily
            ]
            if filtered:
                return filtered[-max(1, int(limit)):]
        # 纯开源无本地产物时用 eltdx 880008.SH 日线补齐
        if self.mem_cache.has_hist_call():
            bars = self.get_daily_bars("880008.SH", w_daily, limit=limit, adjust="raw", session_id=session_id)
            return [
                {
                    "date": b["trade_date"],
                    "open": b["raw_open"],
                    "high": b["raw_high"],
                    "low": b["raw_low"],
                    "close": b["raw_close"],
                    "amount": b.get("amount"),
                }
                for b in bars
            ]
        return []

    def _rebuild_historical_amv(
        self,
        w_daily: str,
        focus_ts_code: str | None = None,
    ) -> dict[str, Any]:
        """严格按 <= w_daily 从 amv_board.db + ctx.lib('amv_regime') 现场重建历史 regime 与板块强度。"""
        w_iso = date8_to_iso(w_daily)
        out: dict[str, Any] = {
            "regime": {"date": w_iso, "state": None, "ma10": None, "pct": None, "amv": None, "source": "unavailable"},
            "top_sectors": [],
            "stock_sector_ranks": [],
        }
        conn = self._open_db("amv_board.db")
        if conn is None:
            return out
        try:
            with contextlib.closing(conn):
                tot_rows = conn.execute(
                    "SELECT date, total FROM daily_total WHERE date <= ? ORDER BY date ASC",
                    (w_iso,),
                ).fetchall()
                if tot_rows:
                    dates = [str(r[0]) for r in tot_rows]
                    totals = [float(r[1]) for r in tot_rows]
                    reg_lib = self._get_lib("amv_regime")
                    if reg_lib is not None and hasattr(reg_lib, "compute_regime"):
                        res = reg_lib.compute_regime(dates, totals)
                        idx = len(dates) - 1
                        switches = res.get("switches") or []
                        out["regime"] = {
                            "date": dates[idx],
                            "state": res["state"][idx],
                            "ma10": round(res["ma"][idx], 2) if res["ma"][idx] is not None else None,
                            "pct": round(res["pct"][idx] * 100.0, 2) if res["pct"][idx] is not None else None,
                            "amv": round(totals[idx], 2),
                            "last_switch": switches[-1] if switches else None,
                            "source": "amv_board.db+amv_regime",
                        }
                    else:
                        out["regime"]["date"] = dates[-1]
                        out["regime"]["amv"] = round(totals[-1], 2)

                sec_cur = conn.execute(
                    "SELECT level, code, name, amv, share, rank, d1, d5, d20 "
                    "FROM sector_daily WHERE date = ? AND level IN ('L2', 'CONCEPT') "
                    "ORDER BY d1 DESC LIMIT 5",
                    (w_iso,),
                )
                out["top_sectors"] = _rows_as_dicts(sec_cur)

                if focus_ts_code:
                    c6 = _code6(focus_ts_code)
                    st_cur = conn.execute(
                        "SELECT sector_code, stock_code, stock_name, amt, contrib, rank "
                        "FROM stock_top WHERE date = ? AND stock_code = ? ORDER BY rank ASC LIMIT 10",
                        (w_iso, c6),
                    )
                    out["stock_sector_ranks"] = _rows_as_dicts(st_cur)
        except Exception:  # noqa: BLE001
            pass
        return out

    def build_env_snapshot(
        self,
        as_of_date: str,
        as_of_time: str = "15:00:00",
        *,
        is_live: bool = False,
        focus_ts_code: str | None = None,
    ) -> dict[str, Any]:
        """构建实时或历史防剧透市场环境快照（历史态绝不读 *_latest.json）。"""
        d8 = norm_date8(as_of_date)
        cutoff = parse_hhmm(as_of_time)

        if is_live:
            regime = self._read_panel("amv_regime_latest") or {}
            cap = self._read_panel("position_cap_latest") or {}
            panic = self._query_panic_at(d8 or "99999999")
            sent = self._query_sentiment_at(d8 or "99999999")
            idx_series = self._query_index_880008_at(d8 or "99999999", limit=20)
            cap_pct = cap.get("final_pct")
            reg_state = regime.get("state")
            sent_stage = (sent or {}).get("stage")
            gate = _derive_gate_status(reg_state, sent_stage, cap_pct)
            return {
                "is_live": True,
                "as_of_date": d8,
                "as_of_time": _fmt_hhmm(cutoff),
                "daily_watermark": d8,
                "regime": regime,
                "position_cap": cap,
                "position_cap_pct": cap_pct,
                "sentiment": sent,
                "panic_breadth": panic,
                "index_880008": idx_series,
                "top_sectors": [],
                "stock_sector_ranks": [],
                "gate_status": gate,
            }

        w_daily = self.prev_trading_date(d8) if cutoff < 1500 else d8
        amv_rebuilt = self._rebuild_historical_amv(w_daily, focus_ts_code=focus_ts_code)
        regime = amv_rebuilt["regime"]
        sent = self._query_sentiment_at(w_daily)
        panic = self._query_panic_at(w_daily)
        idx_series = self._query_index_880008_at(w_daily, limit=20)

        reg_state = regime.get("state")
        sent_stage = (sent or {}).get("stage")
        base_pct = 70 if reg_state == "多" else (30 if reg_state == "空" else 50)
        raw_cap = float(base_pct)
        if sent_stage == "退潮":
            raw_cap *= 0.8
        final_pct = _floor5(raw_cap)
        if reg_state == "空" and sent_stage in ("退潮", "冰点"):
            final_pct = min(final_pct, 20)

        cap_doc = {
            "trade_date": date8_to_iso(w_daily),
            "regime": reg_state or "转换期",
            "base_pct": base_pct,
            "final_pct": final_pct,
            "source": "rebuilt_from_amv_board",
        }
        gate = _derive_gate_status(reg_state, sent_stage, final_pct)
        return {
            "is_live": False,
            "as_of_date": d8,
            "as_of_time": _fmt_hhmm(cutoff),
            "daily_watermark": w_daily,
            "regime": regime,
            "position_cap": cap_doc,
            "position_cap_pct": final_pct,
            "sentiment": sent,
            "panic_breadth": panic,
            "index_880008": idx_series,
            "top_sectors": amv_rebuilt["top_sectors"],
            "stock_sector_ranks": amv_rebuilt["stock_sector_ranks"],
            "gate_status": gate,
        }

    # ------------------------------------------------------------ 可用窗口探测 & 日复盘读取

    def _probe_parquet_range(self, name: str) -> dict[str, Any]:
        pdir = self._get_parquet_dir(name)
        if pdir is None:
            return {"available": False, "file_count": 0, "start": "", "end": ""}
        files = sorted(pdir.glob("*.parquet"))
        if not files:
            return {"available": False, "file_count": 0, "start": "", "end": ""}
        if _pq is None:
            return {"available": True, "file_count": len(files), "start": "", "end": ""}
        idxs = sorted({0, len(files) // 4, len(files) // 2, (3 * len(files)) // 4, len(files) - 1})
        mins: list[str] = []
        maxs: list[str] = []
        for idx in idxs:
            try:
                tbl = _pq.read_table(files[idx], columns=["trade_date"])
                if tbl.num_rows > 0:
                    col = tbl.column("trade_date")
                    vals = [norm_date8(col[0].as_py()), norm_date8(col[-1].as_py())]
                    vals = [v for v in vals if v]
                    if vals:
                        mins.append(min(vals))
                        maxs.append(max(vals))
            except Exception:  # noqa: BLE001
                continue
        return {
            "available": True,
            "file_count": len(files),
            "start": min(mins) if mins else "",
            "end": max(maxs) if maxs else "",
        }

    def _probe_db_date_range(self, db_name: str, sql: str) -> dict[str, Any]:
        conn = self._open_db(db_name)
        if conn is None:
            return {"available": False, "start": "", "end": "", "count": 0}
        try:
            with contextlib.closing(conn):
                row = conn.execute(sql).fetchone()
                if row and row[0] and row[1]:
                    return {
                        "available": True,
                        "start": norm_date8(row[0]),
                        "end": norm_date8(row[1]),
                        "count": int(row[2] or 0),
                    }
        except Exception:  # noqa: BLE001
            pass
        return {"available": False, "start": "", "end": "", "count": 0}

    def _probe_daily_review_range(self) -> dict[str, Any]:
        rdir = self._get_text_dir("daily_review")
        if rdir is None:
            return {"available": False, "start": "", "end": "", "count": 0}
        dates: list[str] = []
        for p in sorted(rdir.glob("日复盘 *.md")):
            m = _REVIEW_FILE_RE.match(p.name)
            if m:
                dates.append("".join(m.groups()))
        if not dates:
            return {"available": False, "start": "", "end": "", "count": 0}
        return {"available": True, "start": dates[0], "end": dates[-1], "count": len(dates)}

    def detect_data_windows(self) -> dict[str, Any]:
        """探测本地各数据源与纯在线 eltdx 能力，返回可用历史窗口。"""
        tdx_5m = self._probe_parquet_range("tdx_5m")
        tdx_1m = self._probe_parquet_range("tdx_1m")
        news = self._probe_db_date_range(
            "news.db", "SELECT MIN(trade_date), MAX(trade_date), COUNT(DISTINCT trade_date) FROM news_raw"
        )
        review = self._probe_daily_review_range()
        amv = self._probe_db_date_range(
            "amv_board.db", "SELECT MIN(date), MAX(date), COUNT(*) FROM daily_total"
        )
        sent = self._probe_db_date_range(
            "track_pool.db", "SELECT MIN(trade_date), MAX(trade_date), COUNT(DISTINCT trade_date) FROM sentiment"
        )

        def _intersect(items: list[dict[str, Any]]) -> dict[str, Any]:
            valid = [x for x in items if x.get("available") and x.get("start") and x.get("end")]
            if len(valid) != len(items) or not valid:
                return {"available": False, "start": "", "end": ""}
            s = max(x["start"] for x in valid)
            e = min(x["end"] for x in valid)
            if s > e:
                return {"available": False, "start": "", "end": ""}
            return {"available": True, "start": s, "end": e}

        online_ok = self.mem_cache.has_hist_call()
        return {
            "full_fidelity": {
                **_intersect([news, review, tdx_5m, amv]),
                "label": "满血全要素窗口（含快讯+复盘+分钟+AMV）",
            },
            "campaign_65d": {
                **_intersect([review, tdx_5m, amv]),
                "label": "高保真战役窗口（含日复盘+分钟+AMV）",
            },
            "dojo_2y": {
                **_intersect([tdx_5m, amv]),
                "label": "2年分钟+环境道场窗口（含5m+AMV）",
            },
            "online_eltdx": {
                "available": online_ok,
                "true_1m_days": 95,
                "minutes_history_years": 6,
                "label": "纯在线 eltdx（近95交易日真1m / 6年历史分时 / 全历史日K）",
            },
            "sources": {
                "tdx_5m": tdx_5m,
                "tdx_1m": tdx_1m,
                "news": news,
                "daily_review": review,
                "amv_board": amv,
                "sentiment": sent,
                "online_eltdx": {"available": online_ok},
            },
        }

    def get_daily_review(self, trade_date: str) -> dict[str, Any]:
        """读取指定交易日的《日复盘 YYYY-MM-DD.md》文本。"""
        d8 = norm_date8(trade_date)
        iso = date8_to_iso(d8)
        fname = f"日复盘 {iso}.md" if iso else ""
        rdir = self._get_text_dir("daily_review")
        if not fname or rdir is None:
            return {"found": False, "trade_date": d8, "filename": fname, "content": ""}
        fpath = rdir / fname
        if not fpath.is_file():
            return {"found": False, "trade_date": d8, "filename": fname, "content": ""}
        try:
            content = fpath.read_text(encoding="utf-8")
        except OSError:
            return {"found": False, "trade_date": d8, "filename": fname, "content": ""}
        return {"found": True, "trade_date": d8, "filename": fname, "content": content}


def _derive_gate_status(regime_state: Any, sent_stage: Any, cap_pct: Any) -> str:
    if cap_pct is not None and float(cap_pct) <= 0:
        return "red"
    if regime_state == "空" and sent_stage in ("退潮", "冰点"):
        return "red"
    if regime_state == "空" or sent_stage in ("退潮", "分歧", "冰点"):
        return "yellow"
    return "green"
