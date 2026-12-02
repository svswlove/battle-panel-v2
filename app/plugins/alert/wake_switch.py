# -*- coding: utf-8 -*-
"""alert/wake_switch.py · 决策点「唤醒总开关」插件侧实现。

读操作纯只读；状态写入走 `ctx.state_write("wake_switch", doc)`，
审计追加走 `ctx.jsonl_append("wake_switch_audit", rec)`，插件内零裸写。
"""
from __future__ import annotations

import datetime
import json
import os
from typing import Any, Optional

from app.core import paths as _paths

# 测试可用 monkeypatch 覆盖；None 时动态读取 paths.WRITABLE_*，跟随 PANEL_V2_WS / monkeypatch。
SWITCH_FILE: Optional[str] = None
AUDIT_FILE: Optional[str] = None

R_OK = "file_ok"
R_MISSING = "missing_default_on"
R_UNREADABLE = "unreadable_default_on"
R_INVALID = "invalid_field_default_on"


def switch_path() -> str:
    if SWITCH_FILE is not None:
        return str(SWITCH_FILE)
    p = _paths.state_writable("wake_switch")
    return str(p) if p is not None else str(_paths.STATE_DIR / "wake_switch.json")


def audit_path() -> str:
    if AUDIT_FILE is not None:
        return str(AUDIT_FILE)
    p = _paths.jsonl_writable("wake_switch_audit")
    return str(p) if p is not None else str(_paths.STATE_DIR / "wake_switch_audit.jsonl")


def _now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def read_switch() -> dict[str, Any]:
    """读开关 → `{enabled, ok, reason, updated_at, by, path}`；永不抛。"""
    target = switch_path()
    out: dict[str, Any] = {
        "enabled": True,
        "ok": True,
        "reason": R_OK,
        "updated_at": None,
        "by": None,
        "path": target,
    }
    try:
        if not os.path.isfile(target):
            out["reason"] = R_MISSING
            return out
        with open(target, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        out["reason"] = R_UNREADABLE
        out["ok"] = False
        return out
    if not isinstance(doc, dict):
        out["reason"] = R_UNREADABLE
        out["ok"] = False
        return out
    val = doc.get("enabled")
    if not isinstance(val, bool):
        out["reason"] = R_INVALID
        out["ok"] = False
        return out
    out["enabled"] = val
    out["updated_at"] = doc.get("updated_at")
    out["by"] = doc.get("by")
    return out


def is_enabled() -> bool:
    """唤醒通道是否开；读失败按开。"""
    return bool(read_switch()["enabled"])


def build_doc(enabled: Any, by: str = "") -> dict[str, Any]:
    """装配要落盘的状态文档（供 `ctx.state_write("wake_switch", doc)` 用）。"""
    if not isinstance(enabled, bool):
        raise ValueError("enabled 必须是布尔值")
    return {"enabled": enabled, "updated_at": _now_str(), "by": str(by or "")}


def append_audit(rec: dict[str, Any], *, ctx: Any = None) -> bool:
    """追加一行切换审计；通过核心 `ctx.jsonl_append` 落盘，失败静默返回 False。"""
    appender = getattr(ctx, "jsonl_append", None)
    if not callable(appender):
        return False
    try:
        appender("wake_switch_audit", rec)
        return True
    except (OSError, PermissionError, ValueError):
        return False


__all__ = [
    "SWITCH_FILE", "AUDIT_FILE", "switch_path", "audit_path",
    "R_OK", "R_MISSING", "R_UNREADABLE", "R_INVALID",
    "read_switch", "is_enabled", "build_doc", "append_audit",
]
