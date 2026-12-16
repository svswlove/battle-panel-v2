# -*- coding: utf-8 -*-
"""app/plugins/sim/market_data.py · 纯内存 eltdx + 可选本地库防剧透行情与环境引擎。"""
from __future__ import annotations

import bisect
import contextlib
import datetime as _dt
import gzip
import json
import re
from operator import itemgetter
from pathlib import Path
from typing import Any, Iterable

from app.core import paths as _paths
from app.plugins.sim.etf_catalog import CURATED_ACTIVE_ETFS, CURATED_LIQUID_STOCKS, ETF_NAME_MAP
from app.plugins.sim.matching import calc_limit_prices, is_etf, normalize_ts_code, price_decimals, tick_size
from app.plugins.sim.mem_cache import (
    BREADTH_CODES, INDEX_CODES_10, INDEX_NAMES, MinuteBarTuple, SimMemCache,
    adjust_ohlc, daily_bar_dict, date8_to_iso, glb_to_ts, is_index_code,
    norm_date8, parse_hhmm, reanchor_qfq_price, resolve_parquet_file, ts_to_glb,
)

try:
    import pyarrow.parquet as _pq
except ImportError:  # pragma: no cover
    _pq = None  # type: ignore[assignment]

__all__ = ["SimMarketData", "build_instant_exec_bar", "date8_to_iso", "norm_date8", "parse_hhmm", "reanchor_qfq_price"]

_REVIEW_FILE_RE = re.compile(r"^日复盘\s+(\d{4})-(\d{2})-(\d{2})\.md$")
_KEY0 = itemgetter(0)


def _fmt_hhmm(hhmm: int) -> str:
    return f"{hhmm // 100:02d}:{hhmm % 100:02d}"


def _code6(ts_code: str) -> str:
    return str(ts_code or "").strip().upper().partition(".")[0]


def _rows_as_dicts(cur: Any) -> list[dict[str, Any]]:
    cols = [d[0] for d in (cur.description or [])]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _floor5(raw: float) -> int:
    return int((float(raw) + 1e-9) // 5) * 5


def _clamp(v: int, hi: int) -> int:
    return max(0, min(hi, v))


def _norm_hms_sec(time_val: Any, default: str = "15:00:00") -> str:
    if time_val is None:
        return default
    if isinstance(time_val, (int, float)) and not isinstance(time_val, bool):
        hm = parse_hhmm(time_val)
        return f"{_clamp(hm // 100, 23):02d}:{_clamp(hm % 100, 59):02d}:00"
    s = str(time_val).strip()
    if not s:
        return default
    if ":" in s:
        parts = s.split(":")
        try:
            hh = _clamp(int(parts[0]), 23)
            mm = _clamp(int(parts[1]), 59) if len(parts) > 1 else 0
            ss = _clamp(int(parts[2][:2]), 59) if len(parts) > 2 and parts[2][:2].isdigit() else 0
            return f"{hh:02d}:{mm:02d}:{ss:02d}"
        except ValueError:
            return default
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 6:
        return f"{_clamp(int(digits[:2]), 23):02d}:{_clamp(int(digits[2:4]), 59):02d}:{_clamp(int(digits[4:6]), 59):02d}"
    hm = parse_hhmm(s)
    return f"{_clamp(hm // 100, 23):02d}:{_clamp(hm % 100, 59):02d}:00"


def build_instant_exec_bar(pack: dict[str, Any], cur_time: str | int | None = None) -> dict[str, Any] | None:
    """构造盘中即时下单撮合用的当前时刻 Bar（严禁拿全天累计 today_bar 历史高低倒流撮合）。"""
    if not isinstance(pack, dict):
        return None
    intra_bars = pack.get("intraday_bars") or []
    today_bar = pack.get("today_bar") or (pack["bars"][-1] if pack.get("bars") else None)
    if not isinstance(today_bar, dict):
        return None
    cur_hm = parse_hhmm(cur_time if cur_time is not None else pack.get("as_of_time"))
    src, px = today_bar, 0.0
    if intra_bars and isinstance(intra_bars[-1], dict):
        last_m = intra_bars[-1]
        if int(last_m.get("hhmm") or 0) == cur_hm:
            return dict(last_m)
        if (m_px := float(last_m.get("close") or 0.0)) > 0:
            px, src = m_px, last_m
    if px <= 0:
        px = float(pack.get("last_price") or today_bar.get("raw_close") or today_bar.get("close") or 0.0)
    if px <= 0:
        return None
    dst: dict[str, Any] = {
        "trade_date": today_bar.get("trade_date"), "hhmm": cur_hm, "time": _fmt_hhmm(cur_hm),
        "open": px, "high": px, "low": px, "close": px,
        "raw_open": px, "raw_high": px, "raw_low": px, "raw_close": px,
        "amount": float(src.get("amount") or 0.0),
    }
    is_ph = bool(src.get("intraday_unavailable"))
    for k in ("volume_shares", "vol_lots", "volume", "vol"):
        if k in src and src[k] is not None and not (is_ph and float(src[k]) <= 0.0):
            dst[k] = float(src[k])
    return dst


def _ema_series(values: list[float], span: int) -> list[float]:
    if not values:
        return []
    alpha, out = 2.0 / (span + 1.0), [float(values[0])]
    for v in values[1:]:
        out.append(alpha * float(v) + (1.0 - alpha) * out[-1])
    return out


def _compute_yw_fallback(closes: list[float]) -> tuple[list[float | None], list[float | None]]:
    if not (n := len(closes)):
        return [], []
    white = _ema_series(_ema_series(closes, 10), 10)
    yellow: list[float | None] = [
        round(sum(parts) / len(parts), 3) if (i + 1 >= 14 and (parts := [sum(closes[i - w + 1: i + 1]) / w for w in (14, 28, 57, 114) if i + 1 >= w])) else None
        for i in range(n)
    ]
    return yellow, [round(x, 3) for x in white]


def _compute_kdj_j(highs: list[float], lows: list[float], closes: list[float], n_win: int = 9) -> float | None:
    if len(closes) < 3:
        return None
    k = d = 50.0
    for i, c in enumerate(closes):
        s = max(0, i - n_win + 1)
        lo, hi = min(lows[s: i + 1]), max(highs[s: i + 1])
        rsv = 50.0 if hi <= lo else (c - lo) / (hi - lo) * 100.0
        k = (2.0 * k + rsv) / 3.0
        d = (2.0 * d + k) / 3.0
    return round(3.0 * k - 2.0 * d, 2)


def _tuples_to_minute_dicts(date8: str, bars_tuple: tuple[MinuteBarTuple, ...], cutoff_hhmm: int | None = None) -> list[dict[str, Any]]:
    end = len(bars_tuple) if cutoff_hhmm is None else bisect.bisect_right(bars_tuple, cutoff_hhmm, key=_KEY0)
    return [
        {
            "trade_date": date8, "hhmm": hm, "time": _fmt_hhmm(hm),
            "open": o, "high": h, "low": l, "close": c,
            "raw_open": o, "raw_high": h, "raw_low": l, "raw_close": c,
            "vol_lots": vl, "volume": round(vl * 100.0, 2), "amount": amt,
        }
        for hm, o, h, l, c, vl, amt in bars_tuple[:end]
    ]


def _elapsed_trading_minutes(hhmm: int) -> int:
    if hhmm < 930:
        return 0
    if hhmm <= 1130:
        return max(1, (hhmm // 100 - 9) * 60 + (hhmm % 100 - 30))
    if hhmm < 1300:
        return 120
    return min(240, 120 + (hhmm // 100 - 13) * 60 + (hhmm % 100)) if hhmm < 1500 else 240


def _score_sentiment(sent: dict[str, Any] | None) -> float | None:
    if not isinstance(sent, dict) or not sent:
        return None
    zt, dt = float(sent.get("zt_total") or 0.0), float(sent.get("dt_total") or 0.0)
    up_c, dn_c = float(sent.get("up_cnt") or 0.0), float(sent.get("down_cnt") or 0.0)
    height, reseal = float(sent.get("height") or 0.0), float(sent.get("reseal_rate") or 50.0)
    up_ratio = (up_c / (up_c + dn_c)) if (up_c + dn_c) > 0 else 0.5
    return round(
        0.25 * min(100.0, zt / 120.0 * 100.0) + 0.20 * max(0.0, 100.0 - dt * 2.5)
        + 0.25 * (up_ratio * 100.0) + 0.15 * min(100.0, max(0.0, (height - 1.0) / 7.0 * 100.0))
        + 0.15 * max(0.0, min(100.0, reseal)),
        1,
    )


def _read_json_ro(path: Path) -> Any:
    try:
        target = path if path.is_file() else Path(f"{path}.gz")
        if not target.is_file():
            return None
        if target.suffix == ".gz":
            with gzip.open(target, "rt", encoding="utf-8") as fh:
                raw = fh.read()
        else:
            raw = target.read_text(encoding="utf-8")
        return json.loads(raw) if raw.strip() else None
    except (OSError, ValueError):
        return None


def _fill_breadth_from_daily(target: dict[str, Any], r5: dict[str, Any] | None, r6: dict[str, Any] | None, *, set_date: bool = False) -> None:
    if r5 is not None:
        up_v, dn_v, tot_v = int(round(float(r5["raw_close"]))), int(round(float(r5["raw_open"]))), int(round(float(r5["raw_high"])))
        flat_v = max(0, tot_v - up_v - dn_v) if tot_v >= up_v + dn_v else int(round(float(r5["raw_low"])))
        target.update({"up": up_v, "down": dn_v, "flat": flat_v, "total": tot_v if tot_v > 0 else (up_v + dn_v + flat_v), "amount": float(r5.get("amount") or 0.0) or None})
        if set_date:
            target["date"] = str(r5["trade_date"])
    if r6 is not None:
        target["limit_up"], target["limit_down"] = int(round(float(r6["raw_close"]))), int(round(float(r6["raw_open"])))
        if set_date and not target.get("date"):
            target["date"] = str(r6["trade_date"])


def _cum_amt_series(bars: list[dict[str, Any]], cutoff: int | None = None) -> tuple[list[dict[str, Any]], float, float]:
    out, cum, same = [], 0.0, 0.0
    for b in bars:
        cum += float(b.get("amount") or 0.0)
        out.append({"t": b["time"], "a": round(cum, 2)})
        if cutoff is not None and int(b["hhmm"]) <= cutoff:
            same = cum
    return out, cum, same


def _derive_gate_status(regime_state: Any, sent_stage: Any, cap_pct: Any) -> str:
    if (cap_pct is not None and float(cap_pct) <= 0) or (regime_state == "空" and sent_stage in ("退潮", "冰点")):
        return "red"
    return "yellow" if (regime_state == "空" or sent_stage in ("退潮", "分歧", "冰点")) else "green"


class SimMarketData:
    """纯内存 eltdx + 可选本地库防剧透行情与市场环境引擎。"""

    _GENERIC_CONCEPT_NAMES: frozenset[str] = frozenset({
        "融资融券", "深股通", "沪股通", "转融券标的", "标普道琼斯A股",
        "MSCI概念", "富时罗素概念", "同花顺漂亮100", "证金持股", "央企国企改革", "国企改革",
    })
    _REPLAY_BADGE_META: dict[str, dict[str, str]] = {
        "B1": {"code": "B1", "label": "B1", "cls": "y", "desc": "KDJ低位（J<20）"},
        "多头": {"code": "BULL", "label": "多头", "cls": "r", "desc": "收盘>白线>黄线（趋势多头）"},
        "放量": {"code": "VOL", "label": "放量", "cls": "q", "desc": "量比≥1.8且收红"},
        "强势": {"code": "STRONG", "label": "强势", "cls": "sd-e", "desc": "单日涨幅≥5%"},
    }

    def __init__(self, ctx: Any = None, *, parquet_dirs: dict[str, Path | str] | None = None, mem_cache: SimMemCache | None = None) -> None:
        self.ctx = ctx
        self._parquet_override: dict[str, Path] = {k: Path(v) for k, v in (parquet_dirs or {}).items()}
        self._names_cache: dict[str, str] | None = None
        self.mem_cache: SimMemCache = mem_cache or SimMemCache(ctx=ctx, parquet_dirs=self._parquet_override)

    def clear_mem_cache(self, session_id: str | None = None) -> None:
        self.mem_cache.clear(session_id)

    def prewarm_day(self, session_id: str | None, date8: str, watch_codes: Iterable[str] | None = None) -> dict[str, Any]:
        d8 = norm_date8(date8)
        prev_d8 = self.prev_trading_date(d8) if d8 else ""
        return self.mem_cache.prewarm_day(session_id, d8, watch_codes=watch_codes, prev_date8=(prev_d8 if prev_d8 != d8 else None))

    # ------------------------------------------------------------ 资源入口封装

    def _ctx_call(self, method: str, *args: Any) -> Any:
        if not callable(fn := getattr(self.ctx, method, None)):
            return None
        try:
            return fn(*args)
        except Exception:  # noqa: BLE001
            return None

    def _get_parquet_dir(self, name: str) -> Path | None:
        if name in self._parquet_override:
            return p if (p := self._parquet_override[name]).is_dir() else None
        raw = self._ctx_call("parquet_dir", name)
        return Path(raw) if raw is not None and Path(raw).is_dir() else None

    def _open_db(self, name: str) -> Any | None:
        return self._ctx_call("db_read", name)

    def _db_query(self, db_name: str, sql: str, params: Iterable[Any] = (), *, as_dicts: bool = False, one: bool = False) -> Any:
        if (conn := self._open_db(db_name)) is None:
            return None if one else []
        try:
            with contextlib.closing(conn):
                cur = conn.execute(sql, tuple(params))
                if as_dicts:
                    rows = _rows_as_dicts(cur)
                    return (rows[0] if rows else None) if one else rows
                return cur.fetchone() if one else cur.fetchall()
        except Exception:  # noqa: BLE001
            return None if one else []

    def _read_panel(self, name: str) -> dict[str, Any] | None:
        return doc if isinstance(doc := self._ctx_call("panel_json", name), dict) else None

    def _read_json(self, name: str) -> Any:
        return self._ctx_call("json_read", name)

    def _get_text_dir(self, name: str) -> Path | None:
        raw = self._ctx_call("text_dir", name)
        return Path(raw) if raw is not None and Path(raw).is_dir() else None

    def _get_lib(self, name: str) -> Any | None:
        return self._ctx_call("lib", name)

    def _read_thermometer_880008(self) -> Any:
        return self._ctx_call("output_read", "thermometer", "index_880008_series")

    def _yellow_white(self, closes: list[float]) -> tuple[list[float | None], list[float | None]]:
        if (ind_lib := self._get_lib("indicators")) is not None and hasattr(ind_lib, "yellow_white_lines") and closes:
            with contextlib.suppress(Exception):
                yw = ind_lib.yellow_white_lines(closes)
                if isinstance(yw, tuple) and len(yw) == 2:
                    return list(yw[0]), list(yw[1])
                if isinstance(yw, dict):
                    return list(yw.get("yellow") or []), list(yw.get("white") or [])
        return _compute_yw_fallback(closes)

    def get_stock_name(self, ts_code: str) -> str:
        norm = glb_to_ts(ts_code)
        if norm in INDEX_NAMES:
            return INDEX_NAMES[norm]
        if self._names_cache is None:
            merged: dict[str, str] = {}
            if isinstance(doc := self._read_json("stock_names"), dict):
                for sub_key in ("names", "etfs"):
                    if isinstance(sub := doc.get(sub_key), dict):
                        merged.update({_code6(k): v for k, v in sub.items() if isinstance(v, str) and v})
                if not merged:
                    merged.update({_code6(k): v for k, v in doc.items() if isinstance(v, str) and len(_code6(k)) == 6})
            self._names_cache = merged
        c6 = _code6(norm or ts_code)
        if (hit := self._names_cache.get(c6) or ETF_NAME_MAP.get(c6)):
            return hit
        if self.mem_cache.has_hist_call() and (nm := self.mem_cache.get_online_stock_names().get(c6)):
            self._names_cache[c6] = nm
            return nm
        return ""

    # ------------------------------------------------------------ 交易日历辅助

    def list_trading_dates(self, start_date: str | None = None, end_date: str | None = None, *, limit: int | None = None) -> list[str]:
        s8, e8 = (norm_date8(start_date) if start_date else ""), (norm_date8(end_date) if end_date else "")

        def _q(db: str, tbl: str, col: str, lo: str, hi: str, distinct: bool = False) -> list[str]:
            where = ([f"{col} >= ?"] if lo else []) + ([f"{col} <= ?"] if hi else [])
            sql = f"SELECT {'DISTINCT ' if distinct else ''}{col} FROM {tbl}" + (f" WHERE {' AND '.join(where)}" if where else "") + f" ORDER BY {col} ASC"
            return [d for r in self._db_query(db, sql, [x for x in (lo, hi) if x]) if (d := norm_date8(r[0]))]

        rows = _q("amv_board.db", "daily_total", "date", date8_to_iso(s8) if s8 else "", date8_to_iso(e8) if e8 else "")
        if not rows and (wd := self.mem_cache.get_workdays()):
            rows = [d for d in wd if (not s8 or d >= s8) and (not e8 or d <= e8)]
        if not rows:
            rows = _q("track_pool.db", "kline", "trade_date", s8, e8, distinct=True)
        return rows[-int(limit):] if (rows and limit is not None and limit > 0) else rows

    def prev_trading_date(self, as_of_date: str) -> str:
        if not (d8 := norm_date8(as_of_date)):
            return ""
        for db, sql, param in (
            ("amv_board.db", "SELECT date FROM daily_total WHERE date < ? ORDER BY date DESC LIMIT 1", date8_to_iso(d8)),
            ("track_pool.db", "SELECT MAX(trade_date) FROM sentiment WHERE trade_date < ?", d8),
        ):
            if (row := self._db_query(db, sql, (param,), one=True)) and row[0]:
                return norm_date8(row[0])
        if (online_prev := self.mem_cache.prev_trading_date_online(d8)):
            return online_prev
        try:
            cur = _dt.datetime.strptime(d8, "%Y%m%d").date() - _dt.timedelta(days=1)
            while cur.weekday() >= 5:
                cur -= _dt.timedelta(days=1)
            return cur.strftime("%Y%m%d")
        except ValueError:
            return d8

    def next_trading_date(self, as_of_date: str) -> str:
        if not (d8 := norm_date8(as_of_date)):
            return ""
        if (nxt := next((d for d in self.list_trading_dates(start_date=d8) if d > d8), "")):
            return nxt
        online_nxt = self.mem_cache.next_trading_date_online(d8)
        return online_nxt if (online_nxt and online_nxt > d8) else ""

    # ------------------------------------------------------------ Parquet / 内存 1m 读取

    def _resolve_parquet_file(self, pdir: Path, ts_code: str) -> Path | None:
        return resolve_parquet_file(pdir, ts_code)

    def get_intraday_1m(
        self, ts_code: str, date8: str, as_of_time: str | int | None = "15:00:00", *,
        session_id: str = "default", allow_5m_fallback: bool = False,
    ) -> dict[str, Any]:
        d8, code = norm_date8(date8), glb_to_ts(ts_code)
        cutoff = parse_hhmm(as_of_time) if as_of_time is not None else None
        if not d8 or not code:
            return {"ts_code": code, "trade_date": d8, "freq": "none", "prev_close": None, "bars": []}
        freq, prev_close, tuples = self.mem_cache.get_1m_day(session_id, code, d8, allow_5m_fallback=allow_5m_fallback)
        bars = _tuples_to_minute_dicts(d8, tuples, cutoff_hhmm=cutoff) if tuples else []
        return {"ts_code": code, "trade_date": d8, "freq": freq if bars else ("none" if not tuples else freq), "prev_close": prev_close, "bars": bars}

    def get_auction_series(
        self, ts_code: str, date8: str, as_of_time: str | int | None = "15:00:00", session_id: str = "default"
    ) -> list[dict[str, Any]]:
        d8, code, hms = norm_date8(date8), glb_to_ts(ts_code), _norm_hms_sec(as_of_time, default="15:00:00")
        if not d8 or not code or hms < "09:15:00" or not (raw_pts := self.mem_cache.get_auction_day(session_id, code, d8)):
            return []
        end = bisect.bisect_right(raw_pts, hms if hms < "09:26:00" else "09:25:59", key=_KEY0)
        return [
            {"t": f"{d8} {tl}", "price": px, "matched": mv, "volume": mv, "amount": round(px * mv, 2), "unmatched": umv, "un_dir": udir}
            for tl, px, mv, umv, udir in raw_pts[:end]
            if "09:15:00" <= tl <= "09:25:59" and px > 0
        ]

    def get_intraday_bars(
        self, ts_code: str, trade_date: str, *, as_of_time: str | int | None = None, freq: str = "auto", session_id: str = "default"
    ) -> dict[str, Any]:
        d8, code = norm_date8(trade_date), glb_to_ts(ts_code)
        cutoff = parse_hhmm(as_of_time) if as_of_time is not None else None
        if not d8 or not code:
            return {"ts_code": code, "trade_date": "", "freq": "none", "bars": []}
        if freq == "5m":
            _, _, tup5 = self.mem_cache.get_5m_day(session_id, code, d8)
            bars = _tuples_to_minute_dicts(d8, tup5, cutoff_hhmm=cutoff) if tup5 else []
            return {"ts_code": code, "trade_date": d8, "freq": "5m" if bars else "none", "bars": bars}
        res = self.get_intraday_1m(code, d8, as_of_time=cutoff, session_id=session_id, allow_5m_fallback=(freq == "auto"))
        out_freq = "none" if not res["bars"] else ("1m" if str(res.get("freq") or "").startswith("1m") else str(res.get("freq") or "none"))
        return {"ts_code": code, "trade_date": d8, "freq": out_freq, "bars": res["bars"], **({"prev_close": res["prev_close"]} if res.get("prev_close") is not None else {})}

    def get_index_2day_1m(self, ts_code: str, date8: str, as_of_time: str = "15:00:00", *, session_id: str = "default") -> dict[str, Any]:
        code, d8, cutoff = glb_to_ts(ts_code), norm_date8(date8), parse_hhmm(as_of_time)
        prev_d8 = p if (p := self.prev_trading_date(d8)) != d8 else ""
        if (need_dates := [x for x in (prev_d8, d8) if x]):
            self.mem_cache.batch_load_1m_days(session_id, [code], need_dates)

        today_pack = self.get_intraday_1m(code, d8, as_of_time=cutoff, session_id=session_id, allow_5m_fallback=True)
        prev_full_pack = self.get_intraday_1m(code, prev_d8, as_of_time=1500, session_id=session_id, allow_5m_fallback=True) if prev_d8 else {"bars": []}
        today_bars, prev_all = today_pack.get("bars") or [], prev_full_pack.get("bars") or []
        prev_same_bars = [b for b in prev_all if int(b["hhmm"]) <= cutoff]

        prev_close: float | None = float(prev_all[-1]["close"]) if prev_all else None
        if (not prev_close or prev_close <= 0) and (hist_d := self.get_daily_bars(code, d8, limit=2, adjust="raw", strict_before=True, session_id=session_id)):
            prev_close = float(hist_d[-1]["raw_close"])
        if (not prev_close or prev_close <= 0) and today_pack.get("prev_close"):
            prev_close = float(today_pack["prev_close"])

        last_px = float(today_bars[-1]["close"]) if today_bars else prev_close
        chg_pct = round((last_px / prev_close - 1.0) * 100.0, 2) if (last_px is not None and prev_close and prev_close > 0) else None
        series_today, cum_t, _ = _cum_amt_series(today_bars)
        series_prev, cum_p, prev_same_amt = _cum_amt_series(prev_all, cutoff)

        return {
            "ts_code": code, "name": self.get_stock_name(code) or code,
            "today_date": d8, "prev_date": prev_d8, "as_of_time": _fmt_hhmm(cutoff),
            "prev_close": prev_close, "last_price": last_px, "change_pct": chg_pct,
            "today_bars": today_bars, "prev_bars": prev_all, "prev_same_bars": prev_same_bars,
            "today_amount_cum": round(cum_t, 2),
            "prev_same_time_amount": round(prev_same_amt, 2) if prev_same_bars else None,
            "prev_full_day_amount": round(cum_p, 2) if prev_all else None,
            "series_today": series_today, "series_prev": series_prev,
        }

    def get_breadth_880_replay(self, date8: str, as_of_time: str = "15:00:00", *, session_id: str = "default") -> dict[str, Any]:
        d8, cutoff = norm_date8(date8), parse_hhmm(as_of_time)
        empty = lambda dt=None: {"date": dt, "up": None, "down": None, "flat": None, "limit_up": None, "limit_down": None, "total": None, "amount": None}
        prev, today = empty(None), empty(d8)

        d5_prev = self.get_daily_bars("880005.SH", d8, limit=3, adjust="raw", strict_before=True, session_id=session_id)
        d6_prev = self.get_daily_bars("880006.SH", d8, limit=3, adjust="raw", strict_before=True, session_id=session_id)
        _fill_breadth_from_daily(prev, d5_prev[-1] if d5_prev else None, d6_prev[-1] if d6_prev else None, set_date=True)

        if cutoff >= 1500:
            d5_c = self.get_daily_bars("880005.SH", d8, limit=1, adjust="raw", strict_before=False, session_id=session_id)
            d6_c = self.get_daily_bars("880006.SH", d8, limit=1, adjust="raw", strict_before=False, session_id=session_id)
            _fill_breadth_from_daily(today, next((r for r in d5_c if r["trade_date"] == d8), None), next((r for r in d6_c if r["trade_date"] == d8), None))

        if today["up"] is None or today["amount"] is None:
            m5 = self.get_intraday_1m("880005.SH", d8, as_of_time=cutoff, session_id=session_id)
            if (b5 := m5.get("bars") or []):
                up_m = int(round(float(b5[-1]["close"])))
                cand_tot = max(int(round(float(b5[0]["high"]))), int(prev.get("total") or 0))
                if m5.get("freq") == "1m_hist" and m5.get("prev_close"):
                    cand_tot = max(cand_tot, int(round(2.0 * float(m5["prev_close"]))))
                flat_m = 0
                if m5.get("freq") != "1m_hist":
                    last_valid: int | None = None
                    for bx in b5:
                        bo, bh, bl, bc = float(bx["open"]), float(bx["high"]), float(bx["low"]), float(bx["close"])
                        if not (abs(bo - bh) <= 1e-6 and abs(bh - bl) <= 1e-6 and abs(bl - bc) <= 1e-6) and (cand_tot <= 0 or bl < cand_tot * 0.2):
                            last_valid = int(round(bl))
                    flat_m = last_valid or 0
                if cand_tot < up_m + flat_m:
                    cand_tot = max(int(round(max(float(x["high"]) for x in b5))), up_m + flat_m)
                amt_sum = round(sum(float(x.get("amount") or 0.0) for x in b5), 2)
                today.update({
                    "up": up_m, "flat": flat_m, "total": cand_tot if cand_tot > 0 else None,
                    "down": max(0, cand_tot - up_m - flat_m) if cand_tot > 0 else None,
                    **({"amount": amt_sum} if amt_sum > 0 else {}),
                })
        if today["limit_up"] is None and (b6 := (self.get_intraday_1m("880006.SH", d8, as_of_time=cutoff, session_id=session_id).get("bars") or [])):
            today["limit_up"] = int(round(float(b6[-1]["close"])))
        return {"today": today, "prev": prev, "source": "sim:breadth_880", "sim_sealed": False}

    # ------------------------------------------------------------ 日线 & 动态重锚定前复权

    def _query_anchor_factor(self, conn: Any, ts_code: str, anchor_date8: str) -> tuple[float, float]:
        with contextlib.suppress(Exception):
            row = conn.execute(
                "SELECT qfq_scale, qfq_offset FROM factor WHERE ts_code = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
                (ts_code, anchor_date8),
            ).fetchone()
            if row is not None and row[0] is not None:
                return float(row[0]), float(row[1] or 0.0)
        return 1.0, 0.0

    def get_daily_bars(
        self, ts_code: str, as_of_date: str, *, limit: int = 180, adjust: str = "qfq_at_asof",
        strict_before: bool = False, anchor_date: str | None = None, session_id: str = "default",
    ) -> list[dict[str, Any]]:
        code, d8 = glb_to_ts(ts_code), norm_date8(as_of_date)
        if not d8 or not code:
            return []
        anc8, lim = norm_date8(anchor_date) or d8, max(1, int(limit))
        if is_index_code(code) and self.mem_cache.has_hist_call():
            if (online_idx := self.mem_cache.get_daily_pit(session_id, code, d8, limit=lim, adjust="raw", strict_before=strict_before, anchor_date=anc8)):
                return online_idx

        if (conn := self._open_db("track_pool.db")) is not None:
            op = "<" if strict_before else "<="
            sql = (
                "SELECT k.trade_date, k.open, k.high, k.low, k.close, k.vol, k.amount, f.qfq_scale, f.qfq_offset "
                f"FROM kline k LEFT JOIN factor f ON f.ts_code = k.ts_code AND f.trade_date = k.trade_date "
                f"WHERE k.ts_code = ? AND k.trade_date {op} ? ORDER BY k.trade_date DESC LIMIT ?"
            )
            rows, s_anc, b_anc = [], 1.0, 0.0
            with contextlib.suppress(Exception), contextlib.closing(conn):
                rows = conn.execute(sql, (code, d8, lim)).fetchall()
                if rows:
                    s_anc, b_anc = self._query_anchor_factor(conn, code, anc8)
            if rows:
                dec = price_decimals(code)
                out = [
                    daily_bar_dict(
                        str(td), *adjust_ohlc(ro, rh, rl, rc, sc, off, s_anc, b_anc, adjust, dec),
                        ro, rh, rl, rc, float(vol or 0.0), float(amt or 0.0), sc, off,
                    )
                    for td, o, h, l, c, vol, amt, sc, off in reversed(rows)
                    if None not in (o, h, l, c)
                    for ro, rh, rl, rc in [(round(float(o), dec), round(float(h), dec), round(float(l), dec), round(float(c), dec))]
                ]
                if out:
                    return out

        return self.mem_cache.get_daily_pit(session_id, code, d8, limit=lim, adjust=adjust, strict_before=strict_before, anchor_date=anc8) if self.mem_cache.has_hist_call() else []

    def get_corp_actions(self, ts_codes: list[str] | str, start_date: str, end_date: str, *, session_id: str = "default") -> list[dict[str, Any]]:
        codes = [glb_to_ts(ts_codes)] if isinstance(ts_codes, str) else [glb_to_ts(c) for c in ts_codes if c]
        s8, e8 = norm_date8(start_date), norm_date8(end_date)
        if not codes or not s8 or not e8:
            return []
        if (conn := self._open_db("track_pool.db")) is not None:
            ph = ",".join("?" for _ in codes)
            with contextlib.suppress(Exception), contextlib.closing(conn):
                return [
                    {"ts_code": str(r[0]), "event_date": str(r[1]), "m": float(1.0 if r[2] is None else r[2]), "c": float(0.0 if r[3] is None else r[3])}
                    for r in conn.execute(
                        f"SELECT ts_code, event_date, m, c FROM corp_action WHERE ts_code IN ({ph}) AND event_date > ? AND event_date <= ? ORDER BY event_date ASC",
                        [*codes, int(s8), int(e8)],
                    ).fetchall()
                ]
        if not self.mem_cache.has_hist_call():
            return []
        out = [
            {
                "ts_code": code, "event_date": ed,
                "m": round(1.0 + float(getattr(rec, "c3_float", 0.0) or 0.0) / 10.0, 6),
                "c": round(float(getattr(rec, "c1_float", 0.0) or 0.0) / 10.0, 6),
            }
            for code in codes
            if not is_index_code(code) and (glb := ts_to_glb(code))
            for rec in (getattr(self.mem_cache.hist_call("corporate.capital_changes", glb), "records", None) or ())
            if getattr(rec, "category_raw", None) == 1
            and (ed := norm_date8(getattr(rec, "date_raw", None) or getattr(rec, "date", None)))
            and s8 < ed <= e8
        ]
        out.sort(key=lambda r: (r["event_date"], r["ts_code"]))
        return out

    # ------------------------------------------------------------ 盘中指标辅助 & 未收盘日 K 合成

    def compute_pct_5m_from_1m(self, ts_code: str, date8: str, as_of_time: str, *, session_id: str = "default") -> float | None:
        d8, code, cutoff = norm_date8(date8), glb_to_ts(ts_code), parse_hhmm(as_of_time)
        if not d8 or not code or cutoff < 931:
            return None
        pack = self.get_intraday_1m(code, d8, as_of_time=cutoff, session_id=session_id, allow_5m_fallback=True)
        bars = pack.get("bars") or []
        if len(bars) < 2 or (cur_c := float(bars[-1]["close"])) <= 0:
            return None
        ref_c = float(bars[max(0, len(bars) - (2 if pack.get("freq") == "5m" else 6))]["close"])
        return round((cur_c / ref_c - 1.0) * 100.0, 2) if ref_c > 0 else None

    def compute_vol_avg20_lots(self, ts_code: str, date8: str, *, session_id: str = "default") -> float | None:
        bars = self.get_daily_bars(ts_code, date8, limit=20, adjust="raw", strict_before=True, session_id=session_id)
        lots = [v / 100.0 for b in bars if (v := float(b.get("volume") or 0.0)) > 0]
        return round(sum(lots) / len(lots), 2) if lots else None

    def get_bars_with_intraday_synthesis(
        self, ts_code: str, as_of_date: str, as_of_time: str = "15:00:00", *,
        limit: int = 120, adjust: str = "qfq_at_asof", session_id: str = "default",
    ) -> dict[str, Any]:
        code, d8, cutoff = glb_to_ts(ts_code), norm_date8(as_of_date), parse_hhmm(as_of_time)
        name, dec = self.get_stock_name(code), price_decimals(code)
        hist_bars = self.get_daily_bars(code, d8, limit=max(1, int(limit) - 1), adjust=adjust, strict_before=True, anchor_date=d8, session_id=session_id)
        prev_close: float | None = hist_bars[-1]["close"] if hist_bars else None

        intra_pack = self.get_intraday_bars(code, d8, as_of_time=cutoff, freq="auto", session_id=session_id)
        intra_bars, intra_freq = intra_pack["bars"], intra_pack["freq"]
        if prev_close is None and intra_pack.get("prev_close") is not None:
            prev_close = float(intra_pack["prev_close"])

        def _synth(o: float, h: float, l: float, c: float, vol: float, amt: float, **extra: Any) -> dict[str, Any]:
            return {
                "trade_date": d8, "open": o, "high": h, "low": l, "close": c,
                "raw_open": o, "raw_high": h, "raw_low": l, "raw_close": c,
                "volume": vol, "amount": amt, "synthesized": True, "as_of_time": _fmt_hhmm(cutoff), **extra,
            }

        intraday_unavailable, today_bar = False, None
        if intra_bars:
            today_bar = _synth(
                round(intra_bars[0]["open"], dec), round(max(b["high"] for b in intra_bars), dec),
                round(min(b["low"] for b in intra_bars), dec), round(intra_bars[-1]["close"], dec),
                round(sum(b["volume"] for b in intra_bars), 2), round(sum(b["amount"] for b in intra_bars), 2),
                vol_lots=round(sum(b["vol_lots"] for b in intra_bars), 2),
            )
        else:
            day_rows = self.get_daily_bars(code, d8, limit=1, adjust=adjust, strict_before=False, anchor_date=d8, session_id=session_id)
            exact = next((b for b in day_rows if b["trade_date"] == d8), None)
            if exact is not None:
                if cutoff >= 1500:
                    today_bar = exact
                elif cutoff >= 925:
                    intraday_unavailable, op = True, exact["raw_open"]
                    today_bar = _synth(op, op, op, op, 0.0, 0.0, intraday_unavailable=True)
            elif cutoff < 1500:
                intraday_unavailable = True

        bars = [*hist_bars, today_bar] if today_bar is not None else list(hist_bars)
        last_price = today_bar["close"] if today_bar is not None else prev_close
        limit_up, limit_down = calc_limit_prices(prev_close, code, name) if (prev_close and prev_close > 0 and not is_index_code(code)) else (None, None)
        yellow_white = None
        if bars:
            y_s, w_s = self._yellow_white([float(b["close"]) for b in bars])
            if y_s or w_s:
                yellow_white = {"yellow": y_s[-1] if y_s else None, "white": w_s[-1] if w_s else None}

        return {
            "ts_code": code, "name": name, "is_etf": is_etf(code),
            "as_of_date": d8, "as_of_time": _fmt_hhmm(cutoff), "adjust": adjust,
            "bars": bars, "today_bar": today_bar, "intraday_bars": intra_bars,
            "intraday_freq": intra_freq, "intraday_unavailable": intraday_unavailable,
            "prev_close": prev_close, "last_price": last_price,
            "limit_up": limit_up, "limit_down": limit_down, "yellow_white": yellow_white,
        }

    # ------------------------------------------------------------ 选股页（个股 + ETF）回放动态构建

    def _load_replay_board_meta(self, w_iso: str, c6_list: list[str], session_id: str) -> dict[str, Any]:
        c6_uniq = list(dict.fromkeys(s for c in c6_list if (s := str(c or "").strip())))
        l2_by_c6: dict[str, list[tuple[str, str]]] = {}
        l3_by_c6: dict[str, list[tuple[str, str]]] = {}
        con_by_c6: dict[str, list[tuple[str, str, int | None]]] = {}
        board_map: dict[str, dict[str, list[str]]] = {}

        if c6_uniq and (conn_t := self._open_db("ths_board.db")) is not None:
            ph = ",".join("?" for _ in c6_uniq)
            with contextlib.closing(conn_t):
                with contextlib.suppress(Exception):
                    for bc, bn, lv, st in conn_t.execute(
                        f"SELECT b.code, b.name, b.sw_level, m.stock FROM board b JOIN board_member m ON m.board_code = b.code WHERE b.sw_level IN (2, 3) AND m.stock IN ({ph})",
                        c6_uniq,
                    ).fetchall():
                        if (c6 := str(st or "").strip()) and (bn_s := str(bn or "").strip()) and int(lv or 0) in (2, 3):
                            (l2_by_c6 if int(lv) == 2 else l3_by_c6).setdefault(c6, []).append((str(bc or "").strip(), bn_s))
                with contextlib.suppress(Exception):
                    for cc, cn, nm, st in conn_t.execute(
                        f"SELECT c.code, c.name, c.n_members, m.stock FROM concept c JOIN concept_member m ON m.concept_code = c.code WHERE m.stock IN ({ph})",
                        c6_uniq,
                    ).fetchall():
                        if (c6 := str(st or "").strip()) and (cn_s := str(cn or "").strip()):
                            con_by_c6.setdefault(c6, []).append((str(cc or "").strip(), cn_s, int(nm) if nm is not None else None))

        l2_key = f"sel_l2_regime:{w_iso}"
        l2_regime_map: dict[str, str] | None = self.mem_cache.get_kv(session_id, l2_key)
        con_d5_map: dict[str, float | None] = {}
        if (conn_a := self._open_db("amv_board.db")) is not None:
            with contextlib.closing(conn_a):
                if l2_regime_map is None:
                    l2_regime_map = {}
                    if callable(compute_fn := getattr(self._get_lib("amv_regime"), "compute_regime", None)):
                        with contextlib.suppress(Exception):
                            dts = [str(r[0]) for r in conn_a.execute("SELECT date FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT 120", (w_iso,)).fetchall() if r and r[0]]
                            by_code: dict[str, tuple[list[str], list[float]]] = {}
                            for sc, dt_s, amv_v in conn_a.execute(
                                "SELECT code, date, amv FROM sector_daily WHERE date >= ? AND date <= ? AND level = 'L2' ORDER BY date ASC",
                                (dts[-1] if dts else w_iso, w_iso),
                            ).fetchall():
                                if amv_v is not None:
                                    ent = by_code.setdefault(str(sc), ([], []))
                                    ent[0].append(str(dt_s))
                                    ent[1].append(float(amv_v))
                            for sc, (ds_l, vs_l) in by_code.items():
                                if len(vs_l) >= 5:
                                    with contextlib.suppress(Exception):
                                        if (st_arr := (compute_fn(ds_l, vs_l) or {}).get("state") or []) and st_arr[-1]:
                                            l2_regime_map[sc] = str(st_arr[-1])
                    self.mem_cache.put_kv(session_id, l2_key, l2_regime_map)
                with contextlib.suppress(Exception):
                    con_d5_map = {str(cc): (float(d5) if d5 is not None else None) for cc, d5 in conn_a.execute("SELECT code, d5 FROM sector_daily WHERE date = ? AND level = 'CONCEPT'", (w_iso,)).fetchall()}

        primary_l2, concept_by_c6 = {}, {}
        for c6 in c6_uniq:
            l2s, l3s, cons = l2_by_c6.get(c6) or [], l3_by_c6.get(c6) or [], con_by_c6.get(c6) or []
            if l2s:
                primary_l2[c6] = l2s[0]
            if l2s or l3s or cons:
                board_map[c6] = {
                    "ind": [n for _, n in l2s], "ind3": [n for _, n in l3s], "con": [n for _, n, _ in cons],
                    "ind_codes": [c for c, _ in l2s if c], "ind3_codes": [c for c, _ in l3s if c], "con_codes": [c for c, _, _ in cons if c],
                }
            if (spec := [(cc, cn, nm, con_d5_map.get(cc)) for cc, cn, nm in cons if cn not in self._GENERIC_CONCEPT_NAMES and (nm is None or nm <= 600)]):
                spec.sort(key=lambda x: (x[3] is not None, x[3] if x[3] is not None else -999.0, -(x[2] if x[2] is not None else 9999)), reverse=True)
                top_cc, top_cn, top_nm, top_d5 = spec[0]
                concept_by_c6[c6] = {"code": top_cc, "n": top_cn, "src": "hot", "d5": round(float(top_d5) * 100.0, 2) if top_d5 is not None else None, "m": top_nm, "more": [x[1] for x in spec[1:5] if x[1] != top_cn]}
        return {"primary_l2": primary_l2, "l2_regime": l2_regime_map or {}, "concept_by_c6": concept_by_c6, "board_map": board_map}

    def _compute_stock_selection_row(
        self, ts_code: str, name: str, sector: dict[str, Any] | str | None, bars: list[dict[str, Any]], *,
        mcap_yi: float | None = None, flow_yi: float | None = None, concept: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        valid = [b for b in bars if float(b.get("close") or 0) > 0]
        if len(valid) < 2:
            return None
        closes, highs, lows = [float(b["close"]) for b in valid], [float(b["high"]) for b in valid], [float(b["low"]) for b in valid]
        vols = [float(b.get("volume") or 0.0) for b in valid]
        c_last, c_prev = closes[-1], closes[-2]
        pct = round((c_last / c_prev - 1.0) * 100.0, 2) if c_prev > 0 else 0.0
        y_ser, w_ser = self._yellow_white(closes)
        w_last, y_last, j_val = (w_ser[-1] if w_ser else None), (y_ser[-1] if y_ser else None), _compute_kdj_j(highs, lows, closes)
        avg20 = sum(vols[-21:-1]) / len(vols[-21:-1]) if len(vols) >= 6 else (vols[-1] or 1.0)
        vol_ratio = round(vols[-1] / avg20, 2) if avg20 > 0 else 1.0
        badges = [
            dict(self._REPLAY_BADGE_META[k])
            for k, cond in (("B1", j_val is not None and j_val < 20.0), ("多头", w_last is not None and y_last is not None and c_last > w_last > y_last), ("放量", vol_ratio >= 1.8 and pct > 0), ("强势", pct >= 5.0))
            if cond
        ]
        if mcap_yi is None:
            pos_amts = [a for b in bars[-20:] if (a := float(b.get("amount") or 0.0) or (float(b.get("volume") or 0.0) * float(b.get("close") or 0.0))) > 0]
            mcap_yi = round(max(55.0, min(2600.0, (sum(pos_amts) / len(pos_amts) / 0.025) / 1e8)), 1) if pos_amts else 150.0
        sector_obj = (
            {"code": str(sector.get("code") or ""), "name": str(sector.get("name") or "").strip(), "regime": str(sector.get("regime") or "")}
            if isinstance(sector, dict) and str(sector.get("name") or "").strip()
            else ({"code": "", "name": sector.strip(), "regime": ""} if isinstance(sector, str) and sector.strip() else None)
        )
        tail_n = min(30, len(closes))
        return {
            "code": ts_code, "code6": _code6(ts_code), "name": name or self.get_stock_name(ts_code) or ts_code,
            "badges": badges, "sector": sector_obj, "concept": concept if isinstance(concept, dict) and concept.get("n") else None,
            "pct": pct, "pct_5m": None, "vol_ratio": vol_ratio, "j": j_val, "mcap_yi": mcap_yi, "flow_yi": flow_yi,
            "defense": round(min(lows[-5:]) if len(lows) >= 5 else lows[-1], 2),
            "spark": {"close": [round(x, 3) for x in closes[-tail_n:]], "white": [round(x, 3) if x is not None else None for x in w_ser[-tail_n:]], "yellow": [round(x, 3) if x is not None else None for x in y_ser[-tail_n:]]},
            "zg_clean": True, "price": round(c_last, 3), "close": round(c_last, 3),
            "_avg20_lots": round(avg20 / 100.0, 2) if avg20 > 0 else None,
        }

    def _replay_date_ctx(self, date8: str, as_of_time: str) -> tuple[str, int, str, str, str, str]:
        d8, cutoff = norm_date8(date8), parse_hhmm(as_of_time)
        w_daily = (self.prev_trading_date(d8) if cutoff < 1500 else d8) or d8
        return d8, cutoff, w_daily, date8_to_iso(w_daily), f"{cutoff // 100:02d}:{cutoff % 100:02d}:00", ("post_close" if cutoff >= 1500 else ("pre_open" if cutoff < 925 else "intraday"))

    def _overlay_1m_rows(self, rows: list[dict[str, Any]], d8: str, cutoff: int, session_id: str, *, is_etf_mode: bool = False) -> list[dict[str, Any]]:
        bucket, em, out_rows = self.mem_cache._bucket(session_id), _elapsed_trading_minutes(cutoff), []  # noqa: SLF001
        for r in rows:
            if not isinstance(r, dict):
                out_rows.append(r)
                continue
            with self.mem_cache._lock:  # noqa: SLF001
                hit = bucket.minute_1m.get((glb_to_ts(r.get("code") or r.get("code6") or ""), d8))
            if hit is None or not hit[2] or (end := bisect.bisect_right(hit[2], cutoff, key=_KEY0)) <= 0:
                out_rows.append(r)
                continue
            tups, nr = hit[2], dict(r)
            last_c, prev_c = float(tups[end - 1][4]), float(nr.get("close") or 0.0)
            if prev_c > 0 and last_c > 0:
                if not is_etf_mode:
                    nr["price"] = round(last_c, 3)
                nr["close"], nr["pct"] = round(last_c, 3), round((last_c / prev_c - 1.0) * 100.0, 2)
            if is_etf_mode:
                if (amt_sum := sum(t[6] for t in tups[:end])) > 0:
                    nr["amount"] = round(amt_sum, 2)
                    if (avg20_a := float(nr.get("avg20_amount") or 0.0)) > 0 and em > 0:
                        nr["ratio"] = round((amt_sum / em) / (avg20_a / 240.0), 2)
            else:
                if end >= 2 and (ref5 := float(tups[max(0, end - 6)][4])) > 0:
                    nr["pct_5m"] = round((last_c / ref5 - 1.0) * 100.0, 2)
                if (avg20_l := nr.get("_avg20_lots")) and float(avg20_l) > 0 and em > 0 and (cum_lots := sum(t[5] for t in tups[:end])) > 0:
                    nr["vol_ratio"] = round((cum_lots / em) / (float(avg20_l) / 240.0), 2)
            out_rows.append(nr)
        return out_rows

    def _with_live_meta(self, doc: dict[str, Any], d8: str, hms: str, cutoff: int, phase: str) -> dict[str, Any]:
        doc["meta"] = {**(doc.get("meta") if isinstance(doc.get("meta"), dict) else {}), "live_phase": phase, "live_asof": f"{date8_to_iso(d8)} {hms}", "live_trade_date": d8, "live_pct_applied": True, "frozen_close": cutoff >= 1500}
        return doc

    def build_replay_selection_stocks(
        self, date8: str, as_of_time: str = "15:00:00", *, session_id: str = "default", watch_codes: Iterable[str] | None = None
    ) -> dict[str, Any]:
        d8, cutoff, w_daily, w_iso, hms, phase = self._replay_date_ctx(date8, as_of_time)
        cache_key = f"sel_stocks:{w_daily}"
        base_doc = self.mem_cache.get_kv(session_id, cache_key)

        if base_doc is None:
            arch = _read_json_ro(_paths.PANEL_HISTORY_DIR / w_daily / "selection_latest.json")
            if isinstance(arch, dict) and isinstance(arch.get("groups"), list) and arch["groups"]:
                base_doc = arch
            else:
                cand_list: list[tuple[str, str, str, str, float | None]] = []
                seen: set[str] = set()
                float_shares_map, amv_yi_map = {}, {}

                def _add_cand(ts: str, nm: str, sc: str, sn: str, flow: float | None, *, cap: int = 9999) -> None:
                    if len(cand_list) < cap and ts and ts not in seen and not is_index_code(ts):
                        seen.add(ts)
                        cand_list.append((ts, nm, sc, sn, flow))

                if (conn_a := self._open_db("amv_board.db")) is not None:
                    try:
                        with contextlib.closing(conn_a):
                            sec_names = {str(sc): str(sn or "") for sc, sn in conn_a.execute("SELECT code, name FROM sector_daily WHERE date = ?", (w_iso,)).fetchall()}
                            try:
                                top_rows = conn_a.execute(
                                    "SELECT st.stock_code, MAX(st.stock_name), COALESCE(MAX(CASE WHEN sm.level = 'L2' THEN st.sector_code END), MAX(st.sector_code)), MAX(st.amt) AS max_amt "
                                    "FROM stock_top st LEFT JOIN sector_meta sm ON sm.code = st.sector_code WHERE st.date = ? GROUP BY st.stock_code ORDER BY max_amt DESC LIMIT 80",
                                    (w_iso,),
                                ).fetchall()
                            except Exception:  # noqa: BLE001
                                top_rows = conn_a.execute("SELECT stock_code, MAX(stock_name), MAX(sector_code), MAX(amt) AS max_amt FROM stock_top WHERE date = ? GROUP BY stock_code ORDER BY max_amt DESC LIMIT 80", (w_iso,)).fetchall()
                            for sc, sn, secc, amt in top_rows:
                                secc_s = str(secc or "").strip()
                                _add_cand(normalize_ts_code(str(sc or "")), str(sn or ""), secc_s, sec_names.get(secc_s, ""), round(float(amt or 0.0) / 1e8, 2) if amt else None)
                            if (c6_probe := list(dict.fromkeys([_code6(c[0]) for c in cand_list] + [_code6(w_ts) for wc in (watch_codes or ()) if (w_ts := glb_to_ts(wc)) and not is_index_code(w_ts)]))):
                                ph_s = ",".join("?" for _ in c6_probe)
                                for tbl, col, div, dst in (("stock_state", "sh", 1.0, float_shares_map), ("stock_amv", "amv", 1e8, amv_yi_map)):
                                    with contextlib.suppress(Exception):
                                        for st_c, val in conn_a.execute(f"SELECT stock, {col} FROM {tbl} WHERE date = ? AND stock IN ({ph_s})", [w_iso, *c6_probe]).fetchall():
                                            if val and float(val) > 0:
                                                dst[str(st_c)] = round(float(val) / div, 1) if div > 1.0 else float(val)
                    except Exception:  # noqa: BLE001
                        cand_list, seen = [], set()

                for wc in (watch_codes or ()):
                    if (ts := glb_to_ts(wc)):
                        _add_cand(ts, self.get_stock_name(ts), "", "自选关注", None)
                if len(cand_list) < 40:
                    for ts, nm in (self.mem_cache.get_hs300_members() if self.mem_cache.has_hist_call() else [])[:80]:
                        _add_cand(ts, nm, "", "沪深300", None, cap=80)
                    for ts, nm, sec in CURATED_LIQUID_STOCKS:
                        _add_cand(ts, nm, "", sec, None, cap=80)

                c_codes, local_bars_map = [c[0] for c in cand_list[:80]], {}
                if c_codes and (conn_tp := self._open_db("track_pool.db")) is not None:
                    try:
                        with contextlib.closing(conn_tp):
                            ph = ",".join("?" for _ in c_codes)
                            start_probe = (_dt.datetime.strptime(w_daily, "%Y%m%d").date() - _dt.timedelta(days=120)).strftime("%Y%m%d")
                            for ts, td, o, h, l, c, v, a in conn_tp.execute(
                                f"SELECT ts_code, trade_date, open, high, low, close, vol, amount FROM kline WHERE ts_code IN ({ph}) AND trade_date >= ? AND trade_date <= ? ORDER BY ts_code ASC, trade_date ASC",
                                [*c_codes, start_probe, w_daily],
                            ).fetchall():
                                if None not in (o, h, l, c):
                                    local_bars_map.setdefault(str(ts), []).append({"trade_date": str(td), "open": float(o), "high": float(h), "low": float(l), "close": float(c), "volume": float(v or 0.0), "amount": float(a or 0.0)})
                            for tbl, cond, extra in (("float_shares_events", " AND eff_date <= ? ORDER BY ts_code ASC, eff_date ASC", [w_daily]), ("float_anchor", "", [])):
                                if (need_fs := [c for c in c_codes if _code6(c) not in float_shares_map]):
                                    ph_f = ",".join("?" for _ in need_fs)
                                    with contextlib.suppress(Exception):
                                        for ts_f, fs_v in conn_tp.execute(f"SELECT ts_code, float_shares FROM {tbl} WHERE ts_code IN ({ph_f}){cond}", [*need_fs, *extra]).fetchall():
                                            if fs_v and float(fs_v) > 0:
                                                float_shares_map[_code6(str(ts_f))] = float(fs_v)
                    except Exception:  # noqa: BLE001
                        local_bars_map = {}

                if (missing := [c for c in c_codes if c not in local_bars_map]) and self.mem_cache.has_hist_call():
                    self.mem_cache.batch_load_daily_raw(session_id, missing, count=min(800, max(65, self.mem_cache.trading_days_gap(w_daily) + 65)))

                bmeta = self._load_replay_board_meta(w_iso, [_code6(c) for c in c_codes], session_id)
                primary_l2, l2_regime_map, concept_by_c6, board_map = bmeta["primary_l2"], bmeta["l2_regime"], bmeta["concept_by_c6"], bmeta["board_map"]

                rows_all: list[dict[str, Any]] = []
                for ts, nm, fb_sc, fb_sn, flow_yi in cand_list[:80]:
                    bars = local_bars_map.get(ts) or (self.mem_cache.get_daily_pit(session_id, ts, w_daily, limit=65, adjust="qfq_at_asof") if self.mem_cache.has_hist_call() else [])
                    if not bars:
                        continue
                    c6, last_c = _code6(ts), float(bars[-1].get("close") or 0.0)
                    sh_val = float_shares_map.get(c6)
                    mcap_val = round(sh_val * last_c / 1e8, 1) if (sh_val and sh_val > 0 and last_c > 0) else amv_yi_map.get(c6)
                    s_code, s_name = primary_l2[c6] if c6 in primary_l2 else ((fb_sc, fb_sn) if fb_sn else ("", ""))
                    sector_obj = {"code": s_code, "name": s_name, "regime": l2_regime_map.get(s_code, "")} if s_name else None
                    if sector_obj and c6 not in board_map:
                        board_map[c6] = {"ind": [s_name], "ind3": [], "con": [], "ind_codes": [s_code] if s_code else [], "ind3_codes": [], "con_codes": []}
                    con_obj = {k: con_raw[k] for k in ("n", "src", "d5", "m", "more")} if (con_raw := concept_by_c6.get(c6)) else None
                    if (row := self._compute_stock_selection_row(ts, nm, sector_obj, bars, mcap_yi=mcap_val, flow_yi=flow_yi, concept=con_obj)) is not None:
                        rows_all.append(row)

                rows_all.sort(key=lambda r: (-(r.get("flow_yi") or 0.0), -(r.get("vol_ratio") or 0.0), r["code"]))
                watch_set = {ts for c in (watch_codes or ()) if (ts := glb_to_ts(c))}
                groups = [
                    {"key": "active", "label": "精选活跃", "rows": rows_all[:80]},
                    {"key": "b1_low", "label": "低位B1(J<20)", "rows": [r for r in rows_all if r.get("j") is not None and float(r["j"]) < 20.0][:40]},
                    {"key": "trend_bull", "label": "趋势多头", "rows": [r for r in rows_all if any((b.get("label") == "多头" if isinstance(b, dict) else b == "多头") for b in (r.get("badges") or []))][:40]},
                    {"key": "vol_surge", "label": "放量异动", "rows": [r for r in rows_all if float(r.get("vol_ratio") or 0.0) >= 1.5][:40]},
                ]
                if (g_watch := [r for r in rows_all if r["code"] in watch_set]):
                    groups.append({"key": "watchlist", "label": "自选池", "rows": g_watch})

                ind_opts = {(str(sd.get("code") or ""), str(sd["name"])): {"code": str(sd.get("code") or ""), "name": str(sd["name"])} for r in rows_all if isinstance(sd := r.get("sector"), dict) and sd.get("name")}
                con_opts = {(str(cr.get("code") or ""), str(cr["n"])): {"code": str(cr.get("code") or ""), "name": str(cr["n"])} for r in rows_all if (cr := concept_by_c6.get(str(r.get("code6") or ""))) and cr.get("n")}
                sig_defs = [dict(self._REPLAY_BADGE_META[k]) for k in ("B1", "多头", "放量", "强势")]
                base_doc = {
                    "meta": {"schema_version": "1.0.0", "document_type": "selection", "generated_at": f"{date8_to_iso(d8)} {hms}", "source": "sim:replay_selection", "signal_date": w_iso},
                    "date": w_iso, "mode": "intraday", "error": None, "asof": {"signal_date": w_iso, "replay_time": hms}, "filters": {},
                    "filter_options": {
                        "sectors": sorted({v["name"] for v in ind_opts.values()}),
                        "industries": sorted(ind_opts.values(), key=lambda x: (x["name"], x["code"])),
                        "concepts": sorted(con_opts.values(), key=lambda x: (x["name"], x["code"])),
                    },
                    "group_sigs": {g["key"]: list(sig_defs) for g in groups}, "group_filters": {}, "board_map": board_map,
                    "hot_concepts": {}, "stats": {"hits": len(rows_all), "groups": len(groups), "scored": len(rows_all)},
                    "warnings": [], "score_warn": [],
                    "freshness": {"state": "fresh", "snapshot_date": w_iso, "expected_date": w_iso, "produce_by": "18:00", "today_pending": False},
                    "pool": None, "groups": groups,
                }
            self.mem_cache.put_kv(session_id, cache_key, base_doc)

        out = {
            **base_doc,
            "groups": [
                ({**grp, "rows": self._overlay_1m_rows(grp.get("rows") or [], d8, cutoff, session_id, is_etf_mode=False)} if isinstance(grp, dict) else grp)
                for grp in (base_doc.get("groups") or [])
            ],
        }
        return self._with_live_meta(out, d8, hms, cutoff, phase)

    def build_replay_selection_etfs(self, date8: str, as_of_time: str = "15:00:00", *, session_id: str = "default") -> dict[str, Any]:
        d8, cutoff, w_daily, w_iso, hms, phase = self._replay_date_ctx(date8, as_of_time)
        cache_key = f"sel_etfs:{w_daily}"
        base_doc = self.mem_cache.get_kv(session_id, cache_key)
        if base_doc is None:
            arch = _read_json_ro(_paths.PANEL_HISTORY_DIR / w_daily / "etf_snapshot_latest.json")
            if isinstance(arch, dict) and isinstance(arch.get("rows"), list) and arch["rows"]:
                base_doc = arch
            else:
                if self.mem_cache.has_hist_call():
                    self.mem_cache.batch_load_daily_raw(session_id, [c[0] for c in CURATED_ACTIVE_ETFS], count=min(800, max(65, self.mem_cache.trading_days_gap(w_daily) + 65)))
                rows_out: list[dict[str, Any]] = []
                for ts, nm, cat, sub in CURATED_ACTIVE_ETFS:
                    bars = self.get_daily_bars(ts, w_daily, limit=65, adjust="qfq_at_asof", session_id=session_id)
                    if len(valid := [b for b in bars if float(b.get("close") or 0) > 0]) < 2:
                        continue
                    closes, highs, amts = [float(b["close"]) for b in valid], [float(b["high"]) for b in valid], [float(b.get("amount") or 0.0) for b in bars]
                    c_now, c_prev, hi60 = closes[-1], closes[-2], max(highs[-60:]) if highs else closes[-1]
                    amt_now = amts[-1] if amts else 0.0
                    avg20_amt = sum(amts[-21:-1]) / len(amts[-21:-1]) if len(amts) >= 6 else (amt_now or 1.0)
                    rows_out.append({
                        "code": ts, "name": nm, "cat": cat, "sub": sub, "close": round(c_now, 3),
                        "pct": round((c_now / c_prev - 1.0) * 100.0, 2) if c_prev > 0 else 0.0,
                        "pct5": round((c_now / closes[-6] - 1.0) * 100.0, 2) if len(closes) >= 6 and closes[-6] > 0 else None,
                        "pct20": round((c_now / closes[-21] - 1.0) * 100.0, 2) if len(closes) >= 21 and closes[-21] > 0 else None,
                        "above_ma20": bool(c_now >= (sum(closes[-20:]) / len(closes[-20:]) if len(closes) >= 5 else c_now)),
                        "dist_hi60": round((c_now / hi60 - 1.0) * 100.0, 2) if hi60 > 0 else 0.0,
                        "amount": round(amt_now, 2), "avg20_amount": round(avg20_amt, 2),
                        "ratio": round(amt_now / avg20_amt, 2) if avg20_amt > 0 else 1.0,
                        "tail30_ratio": None, "split_suspect": False,
                    })
                base_doc = {
                    "date": w_iso, "generated_at": f"{date8_to_iso(d8)} {hms}",
                    "meta": {"schema_version": "1.0.0", "document_type": "etf_snapshot", "source": "sim:replay_etfs", "warnings": []},
                    "rows": rows_out,
                }
            self.mem_cache.put_kv(session_id, cache_key, base_doc)
        out = {**base_doc, "rows": self._overlay_1m_rows(base_doc.get("rows") or [], d8, cutoff, session_id, is_etf_mode=True)}
        return self._with_live_meta(out, d8, hms, cutoff, phase)

    # ------------------------------------------------------------ 跳下一次异动扫描

    def find_next_anomaly_time(
        self, codes: Iterable[str], date8: str, cur_time: str | int, *,
        session_id: str = "default", amp_pct_threshold: float = 1.5, vol_mult_threshold: float = 3.0,
    ) -> dict[str, Any] | None:
        d8, cur_hm = norm_date8(date8), parse_hhmm(cur_time)
        norm_codes = list(dict.fromkeys(c for x in codes if (c := glb_to_ts(x))))[:25]
        if not d8 or not norm_codes or cur_hm >= 1500:
            return None
        self.mem_cache.batch_load_1m_days(session_id, norm_codes, [d8])

        candidates: list[dict[str, Any]] = []
        for code in norm_codes:
            pack = self.get_intraday_bars(code, d8, as_of_time=1500, freq="auto", session_id=session_id)
            if not (bars := pack.get("bars") or []):
                continue
            name = self.get_stock_name(code) or code
            hist = self.get_daily_bars(code, d8, limit=2, adjust="raw", strict_before=True, session_id=session_id)
            prev_c = float(hist[-1]["raw_close"]) if hist else (float(pack["prev_close"]) if pack.get("prev_close") else None)
            lim_up, lim_dn = calc_limit_prices(prev_c, code, name) if (prev_c and prev_c > 0 and not is_index_code(code)) else (None, None)
            eps, past_vols, prev_bar, was_sealed_up = tick_size(code) * 0.5, [], None, False

            for b in bars:
                hm, vol = int(b["hhmm"]), float(b.get("vol_lots") or 0.0)
                o, h, l, c = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
                if hm > cur_hm:
                    ref = float(prev_bar["close"]) if prev_bar and float(prev_bar["close"]) > 0 else o
                    t_lbl, hit_kind, hit_detail = b["time"], "", ""
                    if lim_up is not None and h >= lim_up - eps and not was_sealed_up:
                        hit_kind, hit_detail = "limit_up", f"{name}({code}) {t_lbl} 触及涨停 {lim_up:.2f}"
                    elif lim_up is not None and was_sealed_up and l < lim_up - eps:
                        hit_kind, hit_detail = "seal_break", f"{name}({code}) {t_lbl} 涨停炸板（低至 {l:.2f}）"
                    elif lim_dn is not None and l <= lim_dn + eps:
                        hit_kind, hit_detail = "limit_down", f"{name}({code}) {t_lbl} 触及跌停 {lim_dn:.2f}"
                    elif ref > 0 and ((amp := (h - l) / ref * 100.0) >= amp_pct_threshold or abs(chg := (c / ref - 1.0) * 100.0) >= amp_pct_threshold):
                        hit_kind, hit_detail = "amplitude", f"{name}({code}) {t_lbl} 异动波动（涨跌 {(c / ref - 1.0) * 100.0:+.2f}% / 振幅 {amp:.2f}%）"
                    elif len(past_vols) >= 5 and vol > 0 and (avg_v := sum(past_vols[-20:]) / len(past_vols[-20:])) > 0 and vol >= avg_v * vol_mult_threshold:
                        hit_kind, hit_detail = "vol_surge", f"{name}({code}) {t_lbl} 放量异动（{vol / avg_v:.1f}x 均量，价 {c:.2f}）"
                    if hit_kind:
                        candidates.append({"hhmm": hm, "time": t_lbl, "time_hms": f"{hm // 100:02d}:{hm % 100:02d}:00", "kind": hit_kind, "ts_code": code, "name": name, "detail": hit_detail})
                        break
                if vol > 0:
                    past_vols.append(vol)
                if lim_up is not None:
                    was_sealed_up = c >= lim_up - eps
                prev_bar = b

        if not candidates:
            return None
        candidates.sort(key=lambda x: int(x["hhmm"]))
        same_min = [c for c in candidates if int(c["hhmm"]) == int(candidates[0]["hhmm"])][:6]
        return {**same_min[0], "events": same_min}

    # ------------------------------------------------------------ 防剧透历史环境快照

    def _query_sentiment_at(self, w_daily: str) -> dict[str, Any] | None:
        row = self._db_query(
            "track_pool.db",
            "SELECT trade_date, ts, stage, stage_note, zt_total, dt_total, height, lb2plus, up_cnt, down_cnt, reseal_rate, premium "
            "FROM sentiment WHERE trade_date <= ? ORDER BY trade_date DESC, CASE WHEN ts='close' THEN 0 ELSE 1 END ASC LIMIT 1",
            (w_daily,), as_dicts=True, one=True,
        )
        if row:
            row["score"] = _score_sentiment(row)
        return row

    def _query_panic_at(self, w_daily: str) -> dict[str, Any] | None:
        if not isinstance(doc := self._read_panel("panic_breadth"), dict):
            return None
        best = None
        for row in (doc.get("series") or []):
            if isinstance(row, dict) and (rd := norm_date8(row.get("date"))):
                if rd <= w_daily:
                    best = row
                else:
                    break
        return best

    def _query_index_880008_at(self, w_daily: str, limit: int = 20, *, session_id: str = "default") -> list[dict[str, Any]]:
        if isinstance(doc := self._read_thermometer_880008(), dict):
            if (filtered := [r for r in (doc.get("series") or []) if isinstance(r, dict) and (rd := norm_date8(r.get("date"))) and rd <= w_daily]):
                return filtered[-max(1, int(limit)):]
        if self.mem_cache.has_hist_call():
            return [{"date": b["trade_date"], "open": b["raw_open"], "high": b["raw_high"], "low": b["raw_low"], "close": b["raw_close"], "amount": b.get("amount")} for b in self.get_daily_bars("880008.SH", w_daily, limit=limit, adjust="raw", session_id=session_id)]
        return []

    def _rebuild_historical_amv(self, w_daily: str, focus_ts_code: str | None = None) -> dict[str, Any]:
        w_iso = date8_to_iso(w_daily)
        out: dict[str, Any] = {"regime": {"date": w_iso, "state": None, "ma10": None, "pct": None, "amv": None, "source": "unavailable"}, "top_sectors": [], "stock_sector_ranks": []}
        if (conn := self._open_db("amv_board.db")) is None:
            return out
        with contextlib.suppress(Exception), contextlib.closing(conn):
            if (tot_rows := conn.execute("SELECT date, total FROM daily_total WHERE date <= ? ORDER BY date ASC", (w_iso,)).fetchall()):
                dates, totals = [str(r[0]) for r in tot_rows], [float(r[1]) for r in tot_rows]
                if (reg_lib := self._get_lib("amv_regime")) is not None and hasattr(reg_lib, "compute_regime"):
                    res = reg_lib.compute_regime(dates, totals)
                    idx, switches = len(dates) - 1, res.get("switches") or []
                    out["regime"] = {
                        "date": dates[idx], "state": res["state"][idx],
                        "ma10": round(res["ma"][idx], 2) if res["ma"][idx] is not None else None,
                        "pct": round(res["pct"][idx] * 100.0, 2) if res["pct"][idx] is not None else None,
                        "amv": round(totals[idx], 2), "last_switch": switches[-1] if switches else None,
                        "source": "amv_board.db+amv_regime",
                    }
                else:
                    out["regime"].update({"date": dates[-1], "amv": round(totals[-1], 2)})
            out["top_sectors"] = _rows_as_dicts(conn.execute("SELECT level, code, name, amv, share, rank, d1, d5, d20 FROM sector_daily WHERE date = ? AND level IN ('L2', 'CONCEPT') ORDER BY d1 DESC LIMIT 5", (w_iso,)))
            if focus_ts_code:
                out["stock_sector_ranks"] = _rows_as_dicts(conn.execute("SELECT sector_code, stock_code, stock_name, amt, contrib, rank FROM stock_top WHERE date = ? AND stock_code = ? ORDER BY rank ASC LIMIT 10", (w_iso, _code6(focus_ts_code))))
        return out

    def build_env_snapshot(self, as_of_date: str, as_of_time: str = "15:00:00", *, is_live: bool = False, focus_ts_code: str | None = None) -> dict[str, Any]:
        d8, cutoff = norm_date8(as_of_date), parse_hhmm(as_of_time)
        w_daily = d8 if is_live else (self.prev_trading_date(d8) if cutoff < 1500 else d8)
        q_date = (d8 or "99999999") if is_live else w_daily
        sent, panic, idx_series = self._query_sentiment_at(q_date), self._query_panic_at(q_date), self._query_index_880008_at(q_date, limit=20)
        sent_stage = (sent or {}).get("stage")
        if is_live:
            regime, cap_doc = self._read_panel("amv_regime_latest") or {}, self._read_panel("position_cap_latest") or {}
            cap_pct, top_sectors, stock_ranks = cap_doc.get("final_pct"), [], []
        else:
            amv = self._rebuild_historical_amv(w_daily, focus_ts_code=focus_ts_code)
            regime, top_sectors, stock_ranks = amv["regime"], amv["top_sectors"], amv["stock_sector_ranks"]
            reg_s = regime.get("state")
            base_pct = 70 if reg_s == "多" else (30 if reg_s == "空" else 50)
            cap_pct = _floor5(float(base_pct) * (0.8 if sent_stage == "退潮" else 1.0))
            if reg_s == "空" and sent_stage in ("退潮", "冰点"):
                cap_pct = min(cap_pct, 20)
            cap_doc = {"trade_date": date8_to_iso(w_daily), "regime": reg_s or "转换期", "base_pct": base_pct, "final_pct": cap_pct, "source": "rebuilt_from_amv_board"}
        return {
            "is_live": is_live, "as_of_date": d8, "as_of_time": _fmt_hhmm(cutoff), "daily_watermark": w_daily,
            "regime": regime, "position_cap": cap_doc, "position_cap_pct": cap_pct,
            "sentiment": sent, "panic_breadth": panic, "index_880008": idx_series,
            "top_sectors": top_sectors, "stock_sector_ranks": stock_ranks,
            "gate_status": _derive_gate_status(regime.get("state"), sent_stage, cap_pct),
        }

    # ------------------------------------------------------------ 可用窗口探测 & 日复盘读取

    def _probe_parquet_range(self, name: str) -> dict[str, Any]:
        files = sorted(pdir.glob("*.parquet")) if (pdir := self._get_parquet_dir(name)) is not None else []
        if not files:
            return {"available": False, "file_count": 0, "start": "", "end": ""}
        if _pq is None:
            return {"available": True, "file_count": len(files), "start": "", "end": ""}
        mins, maxs = [], []
        for idx in sorted({0, len(files) // 4, len(files) // 2, (3 * len(files)) // 4, len(files) - 1}):
            with contextlib.suppress(Exception):
                tbl = _pq.read_table(files[idx], columns=["trade_date"])
                if tbl.num_rows > 0:
                    col = tbl.column("trade_date")
                    if (vals := [v for v in (norm_date8(col[0].as_py()), norm_date8(col[-1].as_py())) if v]):
                        mins.append(min(vals))
                        maxs.append(max(vals))
        return {"available": True, "file_count": len(files), "start": min(mins) if mins else "", "end": max(maxs) if maxs else ""}

    def _probe_db_date_range(self, db_name: str, sql: str) -> dict[str, Any]:
        if (row := self._db_query(db_name, sql, one=True)) and row[0] and row[1]:
            return {"available": True, "start": norm_date8(row[0]), "end": norm_date8(row[1]), "count": int(row[2] or 0)}
        return {"available": False, "start": "", "end": "", "count": 0}

    def _probe_daily_review_range(self) -> dict[str, Any]:
        rdir = self._get_text_dir("daily_review")
        dates = ["".join(m.groups()) for p in (sorted(rdir.glob("日复盘 *.md")) if rdir else ()) if (m := _REVIEW_FILE_RE.match(p.name))]
        return {"available": True, "start": dates[0], "end": dates[-1], "count": len(dates)} if dates else {"available": False, "start": "", "end": "", "count": 0}

    def detect_data_windows(self) -> dict[str, Any]:
        tdx_5m, tdx_1m = self._probe_parquet_range("tdx_5m"), self._probe_parquet_range("tdx_1m")
        news = self._probe_db_date_range("news.db", "SELECT MIN(trade_date), MAX(trade_date), COUNT(DISTINCT trade_date) FROM news_raw")
        review = self._probe_daily_review_range()
        amv = self._probe_db_date_range("amv_board.db", "SELECT MIN(date), MAX(date), COUNT(*) FROM daily_total")
        sent = self._probe_db_date_range("track_pool.db", "SELECT MIN(trade_date), MAX(trade_date), COUNT(DISTINCT trade_date) FROM sentiment")

        def _intersect(items: list[dict[str, Any]]) -> dict[str, Any]:
            valid = [x for x in items if x.get("available") and x.get("start") and x.get("end")]
            if len(valid) != len(items) or not valid:
                return {"available": False, "start": "", "end": ""}
            s, e = max(x["start"] for x in valid), min(x["end"] for x in valid)
            return {"available": True, "start": s, "end": e} if s <= e else {"available": False, "start": "", "end": ""}

        online_ok = self.mem_cache.has_hist_call()
        return {
            "full_fidelity": {**_intersect([news, review, tdx_5m, amv]), "label": "满血全要素窗口（含快讯+复盘+分钟+AMV）"},
            "campaign_65d": {**_intersect([review, tdx_5m, amv]), "label": "高保真战役窗口（含日复盘+分钟+AMV）"},
            "dojo_2y": {**_intersect([tdx_5m, amv]), "label": "2年分钟+环境道场窗口（含5m+AMV）"},
            "online_eltdx": {"available": online_ok, "true_1m_days": 95, "minutes_history_years": 6, "label": "纯在线 eltdx（近95交易日真1m / 6年历史分时 / 全历史日K）"},
            "sources": {"tdx_5m": tdx_5m, "tdx_1m": tdx_1m, "news": news, "daily_review": review, "amv_board": amv, "sentiment": sent, "online_eltdx": {"available": online_ok}},
        }

    def get_daily_review(self, trade_date: str) -> dict[str, Any]:
        d8 = norm_date8(trade_date)
        fname = f"日复盘 {iso}.md" if (iso := date8_to_iso(d8)) else ""
        if fname and (rdir := self._get_text_dir("daily_review")) is not None and (fpath := rdir / fname).is_file():
            with contextlib.suppress(OSError):
                return {"found": True, "trade_date": d8, "filename": fname, "content": fpath.read_text(encoding="utf-8")}
        return {"found": False, "trade_date": d8, "filename": fname, "content": ""}
