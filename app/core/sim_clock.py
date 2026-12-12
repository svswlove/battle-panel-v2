# -*- coding: utf-8 -*-
"""可插拔时光机上下文与 SQLite TEMP VIEW 时间帷幕（极薄平台底座，零业务逻辑）。

契约唯一权威：`docs/CONTRACT.md` §4.13。

铁律：
  - 默认 `mode="live"`，零开销、零副作用；
  - 仅当 `sim` 插件注册 `sim.*` 钩子且请求进入 `mode="replay"` 时生效；
  - 本模块不含任何策略/撮合/账本业务逻辑，只维护请求级 `ContextVar[SimContext]` 与只读 SQLite 时间帷幕。
"""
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
    """将日期归一为合法 8 位 `YYYYMMDD`；非法返回空串。"""
    if raw is None or isinstance(raw, bool):
        return ""
    if isinstance(raw, (_dt.datetime, _dt.date)):
        return raw.strftime("%Y%m%d")
    s = str(raw).strip()
    m = _DATE8_CLEAN_RE.match(s)
    if not m:
        return ""
    d8 = "".join(m.groups())
    try:
        _dt.datetime.strptime(d8, "%Y%m%d")
    except ValueError:
        return ""
    return d8


def _normalize_time_hms(raw: Any) -> str:
    """将时间归一为 `HH:MM:SS`（接受 `HH:MM` / `HH:MM:SS`）；空或非法返回空串。"""
    if raw is None or isinstance(raw, bool):
        return ""
    s = str(raw).strip()
    m = _TIME_RE.match(s)
    if not m:
        return ""
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3) or "0")
    if not (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60):
        return ""
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


def _parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _parse_effective_dt(date8: str, time_hms: str) -> _dt.datetime | None:
    """组合 `YYYYMMDD` + `HH:MM:SS`（缺省 `15:00:00`）为本地无时区 datetime。"""
    if len(date8) != 8 or not date8.isdigit():
        return None
    hms = time_hms or "15:00:00"
    try:
        return _dt.datetime.strptime(f"{date8} {hms}", "%Y%m%d %H:%M:%S")
    except ValueError:
        return None


def _compute_daily_watermark(date8: str, time_hms: str) -> str:
    """日频水线 W_daily：T < 15:00 取 prev_trading_date(D)，否则取 D（非交易日取最近交易日）。"""
    dt = _parse_effective_dt(date8, time_hms)
    if dt is None:
        return ""
    from app.core import trade_clock as _tc  # noqa: PLC0415 - 懒引入防循环依赖

    # 显式传入 now=dt，绝不递归回调 sim_clock.effective_now()
    return _tc.expected_data_date8(now=dt)


def _compute_stream_ts(date8: str, time_hms: str) -> int:
    """流式水线 W_stream：按东八区（Asia/Shanghai）换算 Unix 秒级时间戳。"""
    dt = _parse_effective_dt(date8, time_hms)
    if dt is None:
        return 0
    return int(dt.replace(tzinfo=TZ_SHANGHAI).timestamp())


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

        d8 = _normalize_date8(self.as_of_date)
        hms = _normalize_time_hms(self.as_of_time)
        object.__setattr__(self, "as_of_date", d8)
        object.__setattr__(self, "as_of_time", hms)

        wm = _normalize_date8(self.daily_watermark)
        if not wm and d8:
            wm = _compute_daily_watermark(d8, hms)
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
    """将钩子返回的 `SimContext` 或 `dict` 规整为 `SimContext`；无效或 None 返回 None。"""
    if value is None:
        return None
    if isinstance(value, SimContext):
        return value
    if isinstance(value, dict):
        return SimContext(
            mode=str(value.get("mode") or "live"),
            session_id=str(value.get("session_id") or ""),
            as_of_date=str(value.get("as_of_date") or ""),
            as_of_time=str(value.get("as_of_time") or ""),
            reveal=_parse_bool(value.get("reveal", False)),
            blind=_parse_bool(value.get("blind", False)),
            daily_watermark=str(value.get("daily_watermark") or ""),
            stream_ts=int(value.get("stream_ts") or 0),
        )
    return None


def get_sim_context() -> SimContext:
    """取当前协程/线程绑定的 `SimContext`（默认实盘 `LIVE_CONTEXT`）。"""
    return _SIM_CTX.get()


def set_sim_context(ctx: SimContext | None) -> Token[SimContext]:
    """绑定请求级 `SimContext`，返回用于 `reset_sim_context` 的 Token。"""
    return _SIM_CTX.set(ctx if isinstance(ctx, SimContext) else LIVE_CONTEXT)


def reset_sim_context(token: Token[SimContext]) -> None:
    """恢复 `set_sim_context` 之前的上下文（必须在请求 finally 中调用）。"""
    _SIM_CTX.reset(token)


@contextlib.contextmanager
def use_sim_context(ctx: SimContext | None):
    """上下文管理器：进入时绑定 `ctx`，退出时无条件 reset。"""
    token = set_sim_context(ctx)
    try:
        yield get_sim_context()
    finally:
        reset_sim_context(token)


def is_replay(ctx: SimContext | None = None) -> bool:
    """当前是否处于时光机回放态。"""
    c = ctx if ctx is not None else _SIM_CTX.get()
    return c.mode == "replay"


def effective_now(ctx: SimContext | None = None) -> _dt.datetime:
    """有效当前时刻：实盘态 100% 等价于 `datetime.now()`；回放态返回虚拟 `(as_of_date, as_of_time)`。"""
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return _dt.datetime.now()
    dt = _parse_effective_dt(c.as_of_date, c.as_of_time)
    return dt if dt is not None else _dt.datetime.now()


def daily_watermark(ctx: SimContext | None = None) -> str:
    """日频水线 `YYYYMMDD`；实盘态返回空串。"""
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return ""
    if c.daily_watermark:
        return c.daily_watermark
    return _compute_daily_watermark(c.as_of_date, c.as_of_time)


def stream_ts(ctx: SimContext | None = None) -> int:
    """流式水线 Unix 秒级时间戳；实盘态返回 `0`。"""
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return 0
    if c.stream_ts > 0:
        return c.stream_ts
    return _compute_stream_ts(c.as_of_date, c.as_of_time)


def cache_scope(granularity: str = "stream", ctx: SimContext | None = None) -> str:
    """缓存隔离作用域键：实盘态恒 `'live'`；回放态按日频或流式时间片隔离。"""
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return "live"
    wm = daily_watermark(c)
    if granularity == "daily":
        return f"replay:d:{wm}:r{int(c.reveal)}"
    return f"replay:{c.session_id}:{c.as_of_date}:{c.as_of_time or '15:00:00'}:w{wm}:r{int(c.reveal)}"


def is_revealed(ctx: SimContext | None = None) -> bool:
    """是否已破壁揭晓：实盘态无迷雾恒返回 `True`；回放态返回 `ctx.reveal`。"""
    c = ctx if ctx is not None else _SIM_CTX.get()
    if c.mode != "replay":
        return True
    return bool(c.reveal)


# ---------------------------------------------------------------- SQLite TEMP VIEW 时间帷幕

# 各只读库实测表结构映射（2026-12-13 核验）：
#   - track_pool.db:
#       kline.trade_date (TEXT YYYYMMDD)
#       factor.trade_date (TEXT YYYYMMDD)
#       corp_action.event_date (INTEGER YYYYMMDD；兼容测试库 ex_date)
#       sentiment.trade_date (TEXT YYYYMMDD)
#       signal.trade_date (TEXT YYYYMMDD)
#       float_shares_events.eff_date (TEXT YYYYMMDD)
#       fundamental.(announce_time / report_date, TEXT YYYYMMDD)
#       fundamental_extra.trade_date (TEXT YYYYMMDD)
#       trades.trade_date (TEXT YYYYMMDD)
#   - amv_board.db:
#       daily_total / sector_daily / board_flow / stock_amv / stock_top / stock_flow / stock_state
#       均使用 date (TEXT YYYY-MM-DD)
#   - ths_index.db:
#       index_daily.date (TEXT YYYYMMDD)
#   - news.db:
#       news_raw.source_ts (INTEGER Unix秒)
#       news_group.first_source_ts (INTEGER Unix秒)
#   - buy_signal.db:
#       全部业务表（stock_signal / etf_signal）回放态屏蔽为空视图（WHERE 1=0）

_AMV_BOARD_TABLES: tuple[str, ...] = (
    "daily_total",
    "sector_daily",
    "board_flow",
    "stock_amv",
    "stock_top",
    "stock_flow",
    "stock_state",
)


def _table_columns(conn: sqlite3.Connection, table: str) -> dict[str, str]:
    """返回 `{列名: 声明类型大写}`；表不存在返回空 dict。"""
    rows = conn.execute(f'PRAGMA main.table_info("{table}")').fetchall()
    return {str(r[1]): str(r[2] or "").upper() for r in rows}


def _install_temp_view(conn: sqlite3.Connection, table: str, where_sql: str) -> None:
    conn.execute(f'DROP VIEW IF EXISTS temp."{table}"')
    conn.execute(f'CREATE TEMP VIEW "{table}" AS SELECT * FROM main."{table}" WHERE {where_sql}')


def apply_sqlite_time_veil(
    conn: sqlite3.Connection,
    db_name: str,
    ctx: SimContext | None = None,
) -> int:
    """在只读 SQLite 连接上挂载 `TEMP VIEW` 时间帷幕，截断所有未来行。

    仅在 `ctx.mode == 'replay'` 时生效；实盘态直接返回 0（零副作用）。
    建视图前严格核对 `main.sqlite_master` 与 `PRAGMA main.table_info`，兼容测试用 mini-db。
    若连接已开 `PRAGMA query_only=ON`，会在建视图期间临时放行并在 `finally` 还原。
    """
    sim = ctx if ctx is not None else _SIM_CTX.get()
    if sim.mode != "replay":
        return 0

    wm8 = daily_watermark(sim)
    valid_wm = len(wm8) == 8 and wm8.isdigit()
    wm_iso = f"{wm8[:4]}-{wm8[4:6]}-{wm8[6:8]}" if valid_wm else ""
    wm_int = int(wm8) if valid_wm else 0
    sts = stream_ts(sim)

    existing_tables = {
        str(r[0])
        for r in conn.execute("SELECT name FROM main.sqlite_master WHERE type='table'").fetchall()
    }
    if not existing_tables:
        return 0

    # 先规划 (table, where_sql) 清单，仅对存在的表与列下发建视图 SQL
    specs: list[tuple[str, str]] = []

    if db_name == "track_pool.db":
        for tbl, col in (
            ("kline", "trade_date"),
            ("factor", "trade_date"),
            ("sentiment", "trade_date"),
            ("signal", "trade_date"),
            ("float_shares_events", "eff_date"),
            ("fundamental_extra", "trade_date"),
            ("trades", "trade_date"),
        ):
            if tbl in existing_tables:
                cols = _table_columns(conn, tbl)
                if col in cols:
                    where = f"{col} <= '{wm8}'" if valid_wm else "1=0"
                    specs.append((tbl, where))
        if "corp_action" in existing_tables:
            cols = _table_columns(conn, "corp_action")
            date_col = "event_date" if "event_date" in cols else ("ex_date" if "ex_date" in cols else "")
            if date_col:
                if not valid_wm:
                    where = "1=0"
                elif "INT" in cols[date_col]:
                    where = f"{date_col} <= {wm_int}"
                else:
                    where = f"{date_col} <= '{wm8}'"
                specs.append(("corp_action", where))
        if "fundamental" in existing_tables:
            cols = _table_columns(conn, "fundamental")
            if "announce_time" in cols and "report_date" in cols:
                where = (
                    f"COALESCE(NULLIF(announce_time, ''), report_date) <= '{wm8}'"
                    if valid_wm
                    else "1=0"
                )
                specs.append(("fundamental", where))
            elif "report_date" in cols:
                where = f"report_date <= '{wm8}'" if valid_wm else "1=0"
                specs.append(("fundamental", where))

    elif db_name == "amv_board.db":
        for tbl in _AMV_BOARD_TABLES:
            if tbl in existing_tables:
                cols = _table_columns(conn, tbl)
                if "date" in cols:
                    where = f"date <= '{wm_iso}'" if valid_wm else "1=0"
                    specs.append((tbl, where))

    elif db_name == "ths_index.db":
        if "index_daily" in existing_tables:
            cols = _table_columns(conn, "index_daily")
            if "date" in cols:
                where = f"date <= '{wm8}'" if valid_wm else "1=0"
                specs.append(("index_daily", where))

    elif db_name == "news.db":
        if "news_raw" in existing_tables:
            cols = _table_columns(conn, "news_raw")
            if "source_ts" in cols:
                where = f"source_ts <= {int(sts)}" if sts > 0 else "1=0"
                specs.append(("news_raw", where))
        if "news_group" in existing_tables:
            cols = _table_columns(conn, "news_group")
            if "first_source_ts" in cols:
                where = f"first_source_ts <= {int(sts)}" if sts > 0 else "1=0"
                specs.append(("news_group", where))

    elif db_name == "buy_signal.db":
        for tbl in sorted(existing_tables):
            if not tbl.startswith("sqlite_"):
                specs.append((tbl, "1=0"))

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
    "LIVE_CONTEXT",
    "SimContext",
    "TZ_SHANGHAI",
    "apply_sqlite_time_veil",
    "cache_scope",
    "coerce_sim_context",
    "daily_watermark",
    "effective_now",
    "get_sim_context",
    "is_replay",
    "is_revealed",
    "reset_sim_context",
    "set_sim_context",
    "stream_ts",
    "use_sim_context",
]
