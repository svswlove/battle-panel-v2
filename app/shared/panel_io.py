# -*- coding: utf-8 -*-
"""受控 ctx 读写与只读库查询共享封装（全部通过插件传入的 ctx 执行）。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from fastapi import HTTPException


def _read_dict(ctx: Any, attr: str, name: str) -> Optional[Dict[str, Any]]:
    getter = getattr(ctx, attr, None)
    if not callable(getter):
        return None
    try:
        data = getter(name)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def read_panel(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    return _read_dict(ctx, "panel_json", name)


def read_panel_or_404(ctx: Any, name: str) -> Dict[str, Any]:
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    try:
        return getter(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"{name}.json 不存在：{exc}")
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"{name} 未在插件清单声明：{exc}")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"{name} 读取失败：{exc}")


def read_state(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    return _read_dict(ctx, "state_json", name)


def name_index(ctx: Any) -> Dict[str, str]:
    data = _read_dict(ctx, "json_read", "stock_names")
    names = data.get("names") if data else None
    return names if isinstance(names, dict) else {}


def name_of(raw_name: Any, code: Any, names: Dict[str, str]) -> str:
    if raw_name:
        return str(raw_name)
    key = str(code or "")
    hit = names.get(key) or names.get(key.split(".")[0])
    return str(hit) if hit else key


@contextlib.contextmanager
def db_conn_opt(ctx: Any, name: str) -> Iterator[Optional[Any]]:
    conn = None
    getter = getattr(ctx, "db_read", None)
    if callable(getter):
        with contextlib.suppress(Exception):
            conn = getter(name)
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()


@contextlib.contextmanager
def db_conn_503(ctx: Any, name: str) -> Iterator[Any]:
    getter = getattr(ctx, "db_read", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.db_read 不可用")
    try:
        conn = getter(name)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"{name} 不可读: {exc}")
    try:
        yield conn
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def db_rows_safe(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    try:
        return [tuple(r) for r in conn.execute(sql, tuple(params))]
    except Exception:  # noqa: BLE001
        return []
