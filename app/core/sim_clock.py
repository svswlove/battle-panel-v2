# -*- coding: utf-8 -*-
"""可插拔时光机上下文与 SQLite TEMP VIEW 时间帷幕（CONTRACT §4.13，零业务逻辑）。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import re
import sqlite3
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any

TZ_SHANGHAI = _dt.timezone(_dt.timedelta(hours=8))
_DATE8_CLEAN_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$")
_TIME_RE = re.compile(r"^(\d{2}):(\d{2})(?::(\d{2}))?$")


def _normalize_date8(raw: Any) -> str:
    if raw is None or isinstance(raw, bool):
        return ""
    if isinstance(raw, (_dt.datetime, _dt.date)):
        return raw.strftime("%Y%m%d")
    m = _DATE8_CLEAN_RE.match(str(raw).strip())
    if not m:
        return ""
    d8 = "".join(m.groups())
    try:
        _dt.datetime.strptime(d8, "%Y%m%d")
        return d8
    except ValueError:
        return ""


def _normalize_time_hms(raw: Any) -> str:
    if raw is None or isinstance(raw, bool):
        return ""
    m = _TIME_RE.match(str(raw).strip())
    if not m:
        return ""
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3) or "0")
    return f"{hh:02d}:{mm:02d}:{ss:02d}" if (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60) else ""


def _parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _parse_effective_dt(date8: str, time_hms: str) -> _dt.datetime | None:
    if len(date8) != 8 or not date8.isdigit():
        return None
    try:
        return _dt.datetime.strptime(f"{date8} {time_hms or '15:00:00'}", "%Y%m%d %H:%M:%S")
    except ValueError:
        return None


def _compute_daily_watermark(date8: str, time_hms: str) -> str:
    dt = _parse_effective_dt(date8, time_hms)
    if dt is None:
        return ""
    from app.core import trade_clock as _tc  # noqa: PLC0415
    return _tc.expected_data_date8(now=dt)


def _compute_stream_ts(date8: str, time_hms: str) -> int:
    dt = _parse_effective_dt(date8, time_hms)
    return int(dt.replace(tzinfo=TZ_SHANGHAI).timestamp()) if dt is not None else 0


@dataclass(frozen=True)
class SimContext:
    """请求级时光机只读上下文（默认实盘 `mode='live'`）。"""

    mode: str = "live"
    session_id: str = ""
    as_of_date: str = ""
    as_of_time: str = ""
    reveal: bool = False
    blind: bool = False
    daily_watermark: str = ""
    stream_ts: int = 0

    def __post_init__(self) -> None:
        norm_mode = "replay" if str(self.mode or "").strip().lower() == "replay" else "live"
        object.__setattr__(self, "mode", norm_mode)
        object.__setattr__(self, "session_id", str(self.session_id or "").strip())
        object.__setattr__(self, "reveal", bool(self.reveal))
        object.__setattr__(self, "blind", bool(self.blind))
        if norm_mode != "replay":
            return
        d8, hms = _normalize_date8(self.as_of_date), _normalize_time_hms(self.as_of_time)
        object.__setattr__(self, "as_of_date", d8)
        object.__setattr__(self, "as_of_time", hms)
        wm = _normalize_date8(self.daily_watermark) or (_compute_daily_watermark(d8, hms) if d8 else "")
        object.__setattr__(self, "daily_watermark", wm)
        try:
            sts = int(self.stream_ts or 0)
        except (TypeError, ValueError):
            sts = 0
        if sts <= 0 and d8:
            sts = _compute_stream_ts(d8, hms)
        object.__setattr__(self, "stream_ts", sts)


LIVE_CONTEXT = SimContext()
_SIM_CTX: ContextVar[SimContext] = ContextVar("panel_v2_sim_context", default=LIVE_CONTEXT)


def coerce_sim_context(value: Any) -> SimContext | None:
    if isinstance(value, SimContext):
        return value
    if isinstance(value, dict):
        return SimContext(
            mode=str(value.get("mode") or "live"), session_id=str(value.get("session_id") or ""),
            as_of_date=str(value.get("as_of_date") or ""), as_of_time=str(value.get("as_of_time") or ""),
            reveal=_parse_bool(value.get("reveal", False)), blind=_parse_bool(value.get("blind", False)),
            daily_watermark=str(value.get("daily_watermark") or ""), stream_ts=int(value.get("stream_ts") or 0),
        )
    return None


def get_sim_context() -> SimContext:
    return _SIM_CTX.get()


def set_sim_context(ctx: SimContext | None) -> Token[SimContext]:
    return _SIM_CTX.set(ctx if isinstance(ctx, SimContext) else LIVE_CONTEXT)


def reset_sim_context(token: Token[SimContext]) -> None:
    _SIM_CTX.reset(token)


@contextlib.contextmanager
def use_sim_context(ctx: SimContext | None):
    token = set_sim_context(ctx)
    try:
        yield get_sim_context()
    finally:
        reset_sim_context(token)


def is_replay(ctx: SimContext | None = None) -> bool:
    return (ctx if ctx is not None else _SIM_CTX.get()).mode == "replay"


def effective_now(ctx: SimContext | None = None) -> _dt.datetime:
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return _dt.datetime.now()
    dt = _parse_effective_dt(c.as_of_date, c.as_of_time)
    return dt if dt is not None else _dt.datetime.now()


def daily_watermark(ctx: SimContext | None = None) -> str:
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return ""
    return c.daily_watermark or _compute_daily_watermark(c.as_of_date, c.as_of_time)


def stream_ts(ctx: SimContext | None = None) -> int:
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return 0
    return c.stream_ts if c.stream_ts > 0 else _compute_stream_ts(c.as_of_date, c.as_of_time)


def cache_scope(granularity: str = "stream", ctx: SimContext | None = None) -> str:
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return "live"
    wm = daily_watermark(c)
    if granularity == "daily":
        return f"replay:d:{wm}:r{int(c.reveal)}"
    return f"replay:{c.session_id}:{c.as_of_date}:{c.as_of_time or '15:00:00'}:w{wm}:r{int(c.reveal)}"


def is_revealed(ctx: SimContext | None = None) -> bool:
    c = ctx if ctx is not None else _SIM_CTX.get()
    return True if c.mode != "replay" else bool(c.reveal)


_AMV_BOARD_TABLES: tuple[str, ...] = (
    "daily_total", "sector_daily", "board_flow", "stock_amv", "stock_top", "stock_flow", "stock_state",
)
_TRACK_POOL_DATE_TABLES: tuple[tuple[str, str], ...] = (
    ("kline", "trade_date"), ("factor", "trade_date"), ("sentiment", "trade_date"),
    ("signal", "trade_date"), ("float_shares_events", "eff_date"),
    ("fundamental_extra", "trade_date"), ("trades", "trade_date"),
)


def _table_columns(conn: sqlite3.Connection, table: str) -> dict[str, str]:
    rows = conn.execute(f'PRAGMA main.table_info("{table}")').fetchall()
    return {str(r[1]): str(r[2] or "").upper() for r in rows}


def _install_temp_view(conn: sqlite3.Connection, table: str, where_sql: str) -> None:
    conn.execute(f'DROP VIEW IF EXISTS temp."{table}"')
    conn.execute(f'CREATE TEMP VIEW "{table}" AS SELECT * FROM main."{table}" WHERE {where_sql}')


def apply_sqlite_time_veil(conn: sqlite3.Connection, db_name: str, ctx: SimContext | None = None) -> int:
    """在只读 SQLite 连接上挂载 `TEMP VIEW` 时间帷幕，截断所有未来行。"""
    sim = ctx if ctx is not None else _SIM_CTX.get()
    if sim.mode != "replay":
        return 0
    wm8 = daily_watermark(sim)
    valid_wm = len(wm8) == 8 and wm8.isdigit()
    wm_iso = f"{wm8[:4]}-{wm8[4:6]}-{wm8[6:8]}" if valid_wm else ""
    wm_int, sts = (int(wm8) if valid_wm else 0), stream_ts(sim)
    existing_tables = {str(r[0]) for r in conn.execute("SELECT name FROM main.sqlite_master WHERE type='table'").fetchall()}
    if not existing_tables:
        return 0

    specs: list[tuple[str, str]] = []

    def _add_if_col(tbl: str, col: str, where_expr: str) -> None:
        if tbl in existing_tables and col in _table_columns(conn, tbl):
            specs.append((tbl, where_expr))

    if db_name == "track_pool.db":
        for tbl, col in _TRACK_POOL_DATE_TABLES:
            _add_if_col(tbl, col, f"{col} <= '{wm8}'" if valid_wm else "1=0")
        if "corp_action" in existing_tables:
            cols = _table_columns(conn, "corp_action")
            date_col = "event_date" if "event_date" in cols else ("ex_date" if "ex_date" in cols else "")
            if date_col:
                where = "1=0" if not valid_wm else (f"{date_col} <= {wm_int}" if "INT" in cols[date_col] else f"{date_col} <= '{wm8}'")
                specs.append(("corp_action", where))
        if "fundamental" in existing_tables:
            cols = _table_columns(conn, "fundamental")
            if "announce_time" in cols and "report_date" in cols:
                specs.append(("fundamental", f"COALESCE(NULLIF(announce_time, ''), report_date) <= '{wm8}'" if valid_wm else "1=0"))
            elif "report_date" in cols:
                specs.append(("fundamental", f"report_date <= '{wm8}'" if valid_wm else "1=0"))
    elif db_name == "amv_board.db":
        for tbl in _AMV_BOARD_TABLES:
            _add_if_col(tbl, "date", f"date <= '{wm_iso}'" if valid_wm else "1=0")
    elif db_name == "ths_index.db":
        _add_if_col("index_daily", "date", f"date <= '{wm8}'" if valid_wm else "1=0")
    elif db_name == "news.db":
        _add_if_col("news_raw", "source_ts", f"source_ts <= {int(sts)}" if sts > 0 else "1=0")
        _add_if_col("news_group", "first_source_ts", f"first_source_ts <= {int(sts)}" if sts > 0 else "1=0")
    elif db_name == "buy_signal.db":
        specs.extend((tbl, "1=0") for tbl in sorted(existing_tables) if not tbl.startswith("sqlite_"))

    if not specs:
        return 0
    qo_row = conn.execute("PRAGMA query_only").fetchone()
    was_query_only = bool(qo_row and qo_row[0])
    if was_query_only:
        conn.execute("PRAGMA query_only=OFF")
    try:
        conn.execute("PRAGMA temp_store=MEMORY")
        for tbl, where_sql in specs:
            _install_temp_view(conn, tbl, where_sql)
    finally:
        if was_query_only:
            conn.execute("PRAGMA query_only=ON")
    return len(specs)


__all__ = [
    "LIVE_CONTEXT", "SimContext", "TZ_SHANGHAI", "apply_sqlite_time_veil", "cache_scope",
    "coerce_sim_context", "daily_watermark", "effective_now", "get_sim_context", "is_replay",
    "is_revealed", "reset_sim_context", "set_sim_context", "stream_ts", "use_sim_context",
]
