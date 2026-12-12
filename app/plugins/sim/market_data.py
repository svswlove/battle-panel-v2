# -*- coding: utf-8 -*-
"""app/plugins/sim/market_data.py · 离线 Parquet + 只读 DB 行情与防剧透环境引擎。

数据访问严格走 PluginContext 受控通道（ctx.parquet_dir / ctx.db_read / ctx.panel_json /
ctx.json_read / ctx.text_dir / ctx.lib / ctx.output_read），零直连库、零外网请求、零写盘。
"""
from __future__ import annotations

import contextlib
import re
from pathlib import Path
from typing import Any

try:
    import pyarrow as _pa
    import pyarrow.parquet as _pq
except ImportError:  # pragma: no cover
    _pa = None  # type: ignore[assignment]
    _pq = None  # type: ignore[assignment]

from app.plugins.sim.matching import (
    calc_limit_prices,
    is_etf,
    normalize_ts_code,
    price_decimals,
)

__all__ = [
    "SimMarketData",
    "date8_to_iso",
    "norm_date8",
    "parse_hhmm",
    "reanchor_qfq_price",
]

_REVIEW_FILE_RE = re.compile(r"^日复盘\s+(\d{4})-(\d{2})-(\d{2})\.md$")


def norm_date8(value: Any) -> str:
    """任意日期字符串/整数 → YYYYMMDD（非法返回空串）。"""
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


def reanchor_qfq_price(
    raw_price: float,
    s_d: float | None,
    b_d: float | None,
    s_anchor: float | None,
    b_anchor: float | None,
    decimals: int = 2,
) -> float:
    """以 as_of_date 的仿射复权因子 (s_anchor, b_anchor) 为锚点动态重算前复权价。

    原理：今日前复权 f_T(p) = s_d * p + b_d，且 f_T = f_{A->T} ∘ f_{d->A}。
    故从 d 到锚点 A 的相对仿射因子为：
      s_rel = s_d / s_A
      b_rel = (b_d - b_A) / s_A
    当 d == A 时 s_rel == 1, b_rel == 0，图价严格等于当日不复权撮合原价，且零未来除权泄露。
    """
    sd = 1.0 if s_d is None else float(s_d)
    bd = 0.0 if b_d is None else float(b_d)
    sa = 1.0 if (s_anchor is None or float(s_anchor) == 0.0) else float(s_anchor)
    ba = 0.0 if b_anchor is None else float(b_anchor)
    s_rel = sd / sa
    b_rel = (bd - ba) / sa
    return round(float(raw_price) * s_rel + b_rel, decimals)


def _code6(ts_code: str) -> str:
    raw = str(ts_code or "").strip().upper()
    return raw.partition(".")[0]


def _rows_as_dicts(cur: Any) -> list[dict[str, Any]]:
    cols = [d[0] for d in (cur.description or [])]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _floor5(raw: float) -> int:
    return int((float(raw) + 1e-9) // 5) * 5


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


class SimMarketData:
    """离线 Parquet + 只读 DB 行情读取与防剧透市场环境构建器。"""

    def __init__(
        self,
        ctx: Any = None,
        *,
        parquet_dirs: dict[str, Path | str] | None = None,
    ) -> None:
        self.ctx = ctx
        self._parquet_override: dict[str, Path] = {
            k: Path(v) for k, v in (parquet_dirs or {}).items()
        }
        self._names_cache: dict[str, str] | None = None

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

    def get_stock_name(self, ts_code: str) -> str:
        """从 stock_names.json（兼容 names + etfs 双字典）解析标的名称。"""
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
        return self._names_cache.get(_code6(ts_code), "")

    # ------------------------------------------------------------ 交易日历辅助

    def list_trading_dates(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        limit: int | None = None,
    ) -> list[str]:
        """从 amv_board.db::daily_total 快速读取升序交易日列表（YYYYMMDD）。"""
        s_iso = date8_to_iso(start_date) if start_date else ""
        e_iso = date8_to_iso(end_date) if end_date else ""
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
        return d8

    # ------------------------------------------------------------ Parquet 分钟读数

    def _resolve_parquet_file(self, pdir: Path, ts_code: str) -> Path | None:
        c6 = _code6(ts_code)
        norm = normalize_ts_code(ts_code)
        for cand in (f"{c6}.parquet", f"{norm}.parquet", f"{ts_code}.parquet"):
            p = pdir / cand
            if p.is_file():
                return p
        return None

    def _read_parquet_day(
        self,
        pdir: Path,
        ts_code: str,
        date8: str,
        cutoff_hhmm: int | None = None,
    ) -> list[dict[str, Any]]:
        if _pq is None or _pa is None:
            return []
        fpath = self._resolve_parquet_file(pdir, ts_code)
        if fpath is None:
            return []
        try:
            pf = _pq.ParquetFile(fpath)
            schema = pf.schema_arrow
            if "trade_date" not in schema.names:
                return []
            td_type = schema.field("trade_date").type
            filter_val: Any = int(date8) if _pa.types.is_integer(td_type) else str(date8)
            tbl = _pq.read_table(fpath, filters=[("trade_date", "==", filter_val)])
        except Exception:  # noqa: BLE001
            return []
        if tbl.num_rows == 0:
            return []

        dec = price_decimals(ts_code)
        rows = tbl.to_pylist()
        out: list[dict[str, Any]] = []
        for r in rows:
            hm = parse_hhmm(r.get("hhmm"))
            if cutoff_hhmm is not None and hm > cutoff_hhmm:
                continue
            o = round(float(r.get("open") or 0.0), dec)
            h = round(float(r.get("high") or 0.0), dec)
            l = round(float(r.get("low") or 0.0), dec)
            c = round(float(r.get("close") or 0.0), dec)
            if min(o, h, l, c) <= 0:
                continue
            vl = float(r.get("vol_lots") if r.get("vol_lots") is not None else (float(r.get("volume") or 0.0) / 100.0))
            amt = float(r.get("amount") or 0.0)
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
                "vol_lots": round(vl, 2),
                "volume": round(vl * 100.0, 2),
                "amount": round(amt, 2),
            })
        out.sort(key=lambda x: x["hhmm"])
        return out

    def get_intraday_bars(
        self,
        ts_code: str,
        trade_date: str,
        *,
        as_of_time: str | int | None = None,
        freq: str = "auto",
    ) -> dict[str, Any]:
        """毫秒级按 trade_date 过滤读取单票单日 1m/5m 序列（auto 按 1m → 5m 降级）。"""
        d8 = norm_date8(trade_date)
        code = normalize_ts_code(ts_code)
        cutoff = parse_hhmm(as_of_time) if as_of_time is not None else None
        if not d8:
            return {"ts_code": code, "trade_date": "", "freq": "none", "bars": []}

        order = ("tdx_1m", "tdx_5m") if freq == "auto" else (("tdx_1m",) if freq == "1m" else ("tdx_5m",))
        for dir_key in order:
            pdir = self._get_parquet_dir(dir_key)
            if pdir is None:
                continue
            bars = self._read_parquet_day(pdir, code, d8, cutoff_hhmm=cutoff)
            if bars:
                return {
                    "ts_code": code,
                    "trade_date": d8,
                    "freq": "1m" if dir_key == "tdx_1m" else "5m",
                    "bars": bars,
                }
        return {"ts_code": code, "trade_date": d8, "freq": "none", "bars": []}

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
    ) -> list[dict[str, Any]]:
        """读取日线并按 as_of_date 动态重锚定前复权，同时保留 raw_open/high/low/close。"""
        code = normalize_ts_code(ts_code)
        d8 = norm_date8(as_of_date)
        if not d8:
            return []
        anc8 = norm_date8(anchor_date) or d8
        conn = self._open_db("track_pool.db")
        if conn is None:
            return []

        op = "<" if strict_before else "<="
        sql = (
            "SELECT k.trade_date, k.open, k.high, k.low, k.close, k.vol, k.amount, "
            "f.qfq_scale, f.qfq_offset "
            "FROM kline k LEFT JOIN factor f "
            "ON f.ts_code = k.ts_code AND f.trade_date = k.trade_date "
            f"WHERE k.ts_code = ? AND k.trade_date {op} ? "
            "ORDER BY k.trade_date DESC LIMIT ?"
        )
        try:
            with contextlib.closing(conn):
                rows = conn.execute(sql, (code, d8, max(1, int(limit)))).fetchall()
                s_anc, b_anc = self._query_anchor_factor(conn, code, anc8)
        except Exception:  # noqa: BLE001
            return []

        if not rows:
            return []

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
        return out

    def get_corp_actions(
        self,
        ts_codes: list[str] | str,
        start_date: str,
        end_date: str,
    ) -> list[dict[str, Any]]:
        """查询 (start_date, end_date] 区间内除权分红送转事件（track_pool.db::corp_action）。"""
        codes = [normalize_ts_code(ts_codes)] if isinstance(ts_codes, str) else [normalize_ts_code(c) for c in ts_codes if c]
        s8, e8 = norm_date8(start_date), norm_date8(end_date)
        if not codes or not s8 or not e8:
            return []
        conn = self._open_db("track_pool.db")
        if conn is None:
            return []
        placeholders = ",".join("?" for _ in codes)
        sql = (
            f"SELECT ts_code, event_date, m, c FROM corp_action "
            f"WHERE ts_code IN ({placeholders}) AND event_date > ? AND event_date <= ? "
            "ORDER BY event_date ASC"
        )
        try:
            with contextlib.closing(conn):
                rows = conn.execute(sql, [*codes, int(s8), int(e8)]).fetchall()
        except Exception:  # noqa: BLE001
            return []
        return [
            {
                "ts_code": str(r[0]),
                "event_date": str(r[1]),
                "m": float(r[2] if r[2] is not None else 1.0),
                "c": float(r[3] if r[3] is not None else 0.0),
            }
            for r in rows
        ]

    # ------------------------------------------------------------ 盘中未收盘日 K 合成

    def get_bars_with_intraday_synthesis(
        self,
        ts_code: str,
        as_of_date: str,
        as_of_time: str = "15:00:00",
        *,
        limit: int = 120,
        adjust: str = "qfq_at_asof",
    ) -> dict[str, Any]:
        """< as_of_date 取重锚定日线 + 当日由 tdx_1m→tdx_5m 截断 hhmm<=as_of_time 实时合成日 K。"""
        code = normalize_ts_code(ts_code)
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
        )
        prev_close: float | None = hist_bars[-1]["close"] if hist_bars else None

        intra_pack = self.get_intraday_bars(code, d8, as_of_time=cutoff, freq="auto")
        intra_bars = intra_pack["bars"]
        intra_freq = intra_pack["freq"]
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
            # 降级：若已收盘取日线；若盘中无分钟线，仅在 >= 09:25 暴露开盘价（零未来 H/L/C 泄露）
            day_rows = self.get_daily_bars(code, d8, limit=1, adjust=adjust, strict_before=False, anchor_date=d8)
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
        if prev_close is not None and prev_close > 0:
            limit_up, limit_down = calc_limit_prices(prev_close, code, name)

        yellow_white = None
        ind_lib = self._get_lib("indicators")
        if ind_lib is not None and hasattr(ind_lib, "yellow_white_lines") and bars:
            try:
                closes = [float(b["close"]) for b in bars]
                yw = ind_lib.yellow_white_lines(closes)
                if isinstance(yw, tuple) and len(yw) == 2:
                    yellow_white = {"white": yw[0][-1] if yw[0] else None, "yellow": yw[1][-1] if yw[1] else None}
                elif isinstance(yw, dict):
                    w_s = yw.get("white") or []
                    y_s = yw.get("yellow") or []
                    yellow_white = {"white": w_s[-1] if w_s else None, "yellow": y_s[-1] if y_s else None}
            except Exception:  # noqa: BLE001
                yellow_white = None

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

    def _query_index_880008_at(self, w_daily: str, limit: int = 20) -> list[dict[str, Any]]:
        doc = self._read_thermometer_880008()
        if not isinstance(doc, dict):
            return []
        series = doc.get("series") or []
        filtered = [
            r for r in series
            if isinstance(r, dict) and norm_date8(r.get("date")) and norm_date8(r.get("date")) <= w_daily
        ]
        return filtered[-max(1, int(limit)):]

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

        # 历史回放态：严格按水位 <= w_daily 现场重建（绝不碰 *_latest.json）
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
        # 抽样首/中/尾最多 5 份文件快速获取准确区间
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
        """实测扫描本地各数据源，返回三个透明可用历史窗口（full_fidelity / campaign_65d / dojo_2y）。"""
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
            "sources": {
                "tdx_5m": tdx_5m,
                "tdx_1m": tdx_1m,
                "news": news,
                "daily_review": review,
                "amv_board": amv,
                "sentiment": sent,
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
