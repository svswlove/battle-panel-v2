# -*- coding: utf-8 -*-
"""amv 插件根路径兼容路由（/stock_amv/{ts_code}，批 4 由 compat_misc 迁入）。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, Iterator, List, Tuple

from fastapi import APIRouter, HTTPException, Query

AMV_DB = "amv_board.db"


def _digits(raw: Any, n: int = 6) -> str:
    """取前 n 位纯数字（'881166.TI' → '881166'）；不足 → 原串 strip。"""
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:n] if len(s) >= n else str(raw or "").strip()


@contextlib.contextmanager
def _conn(ctx: Any, name: str) -> Iterator[Any]:
    """取只读连接；库不可用 → 交出 None（调用方返回骨架/404，不抛穿）。"""
    conn = None
    try:
        conn = ctx.db_read(name)
    except FileNotFoundError:
        conn = None
    except PermissionError:
        conn = None
    except Exception:  # noqa: BLE001 - 其余不可用按降级处理（不伪装成 500）
        conn = None
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


def _rows(conn: Any, sql: str, params: Tuple[Any, ...] = ()) -> List[Any]:
    """执行查询；SQL/表缺失 → 空表（不同 SQLite 版本列差异不该炸端点）。"""
    try:
        return list(conn.execute(sql, params))
    except Exception:  # noqa: BLE001
        return []


# ================================================================ 11. /stock_amv/{ts_code}

def build_stock_amv(ctx: Any, ts_code: Any, days: Any) -> Dict[str, Any]:
    """个股活跃市值序列（旧 8800 `api_stock_amv` → `tdx_sector_api.stock_amv`）。

    旧端源 = `amv_tdx.db::stock_state(date,alive,sh)`（近 31 日）；该库已退役换成
    `amv_board.db`（同一张 `stock_state` 表、同一列名，仍在白名单内），故照旧端同一 SQL 取。

    返回 `{code, ts_code, dates, alive, sh, note}`（旧端逐键）；无该股快照 → 404
    + 旧端同一句 detail（前端显示「无 AMV 数据」）。
    """
    code6 = _digits(ts_code, 6)
    if not code6 or not code6.isdigit():
        raise HTTPException(status_code=404, detail="无该股 state 快照（state 仅保留近 31 日）")
    try:
        n = max(1, min(int(days or 120), 500))
    except (TypeError, ValueError):
        n = 120
    with _conn(ctx, AMV_DB) as conn:
        if conn is None:
            raise HTTPException(status_code=503,
                                detail="%s 不可读（未在白名单/文件缺失）" % AMV_DB)
        rows = _rows(conn,
                     "SELECT date,alive,sh FROM stock_state WHERE stock=? "
                     "ORDER BY date DESC LIMIT ?", (code6, n))
    if not rows:
        raise HTTPException(status_code=404, detail="无该股 state 快照（state 仅保留近 31 日）")
    rows = list(reversed(rows))
    return {"code": code6, "ts_code": str(ts_code),
            "dates": [r[0] for r in rows],
            "alive": [r[1] for r in rows],
            "sh": [r[2] for r in rows],
            "note": "活跃市值 = alive × 前复权收盘 × 流通股本；alive 为 0~1 无量纲活跃度"}


def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/stock_amv/{ts_code}")
    def stock_amv(ts_code: str, days: int = Query(default=120)) -> Dict[str, Any]:
        return build_stock_amv(ctx, ts_code, days)

    return router
