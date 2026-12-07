# -*- coding: utf-8 -*-
"""受控 ctx 读写与只读库查询共享封装（全部通过插件传入的 ctx 执行）。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from fastapi import HTTPException


def read_panel(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    """读 panel JSON；缺失/未声明/不可读 → None（不抛穿）。"""
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        return None
    try:
        data = getter(name)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def read_panel_or_404(ctx: Any, name: str) -> Dict[str, Any]:
    """透传类端点：文件缺失 → 404，未声明/读取失败 → 500。"""
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    try:
        return getter(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="%s.json 不存在：%s" % (name, exc))
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="%s 未在插件清单声明：%s" % (name, exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail="%s 读取失败：%s" % (name, exc))


def read_state(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    """读引擎状态文件（仅走 ctx.state_json）；缺失/不可读 → None。"""
    getter = getattr(ctx, "state_json", None)
    if not callable(getter):
        return None
    try:
        data = getter(name)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def name_index(ctx: Any) -> Dict[str, str]:
    """代码→名称（ctx.json_read("stock_names") 的 names 段）。"""
    reader = getattr(ctx, "json_read", None)
    if not callable(reader):
        return {}
    try:
        data = reader("stock_names")
    except Exception:  # noqa: BLE001
        return {}
    names = data.get("names") if isinstance(data, dict) else None
    return names if isinstance(names, dict) else {}


def name_of(raw_name: Any, code: Any, names: Dict[str, str]) -> str:
    """名称统一出口：显式名 → 名表 → 代码。"""
    if raw_name:
        return str(raw_name)
    key = str(code or "")
    hit = names.get(key) or names.get(key.split(".")[0])
    return str(hit) if hit else key


@contextlib.contextmanager
def db_conn_opt(ctx: Any, name: str) -> Iterator[Optional[Any]]:
    """取只读数据库连接；缺失/未声明 → yield None，退出必关闭。"""
    conn = None
    getter = getattr(ctx, "db_read", None)
    if callable(getter):
        try:
            conn = getter(name)
        except Exception:  # noqa: BLE001
            conn = None
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


@contextlib.contextmanager
def db_conn_503(ctx: Any, name: str) -> Iterator[Any]:
    """取只读数据库连接；不可用直接抛 500/503，退出必关闭。"""
    getter = getattr(ctx, "db_read", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.db_read 不可用")
    try:
        conn = getter(name)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="%s 不可读: %s" % (name, exc))
    try:
        yield conn
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def db_rows_safe(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    """安全查询，表/列差异返回空列表。"""
    try:
        return [tuple(r) for r in conn.execute(sql, tuple(params))]
    except Exception:  # noqa: BLE001
        return []
