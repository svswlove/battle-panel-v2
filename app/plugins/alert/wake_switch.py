# -*- coding: utf-8 -*-
"""alert/wake_switch.py · 决策点「唤醒总开关」插件侧实现（读纯只读，写走 core 通道）。"""
from __future__ import annotations

import datetime
import json
import os
from typing import Any, Optional

from app.core import paths as _paths

SWITCH_FILE: Optional[str] = None
AUDIT_FILE: Optional[str] = None
R_OK, R_MISSING, R_UNREADABLE, R_INVALID = "file_ok", "missing_default_on", "unreadable_default_on", "invalid_field_default_on"


def switch_path() -> str:
    return str(SWITCH_FILE if SWITCH_FILE is not None else (_paths.state_writable("wake_switch") or (_paths.STATE_DIR / "wake_switch.json")))


def audit_path() -> str:
    return str(AUDIT_FILE if AUDIT_FILE is not None else (_paths.jsonl_writable("wake_switch_audit") or (_paths.STATE_DIR / "wake_switch_audit.jsonl")))


def read_switch() -> dict[str, Any]:
    target = switch_path()
    out: dict[str, Any] = {"enabled": True, "ok": True, "reason": R_OK, "updated_at": None, "by": None, "path": target}
    if not os.path.isfile(target):
        return {**out, "reason": R_MISSING}
    try:
        with open(target, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {**out, "ok": False, "reason": R_UNREADABLE}
    if not isinstance(doc, dict):
        return {**out, "ok": False, "reason": R_UNREADABLE}
    if not isinstance(doc.get("enabled"), bool):
        return {**out, "ok": False, "reason": R_INVALID}
    return {**out, "enabled": doc["enabled"], "updated_at": doc.get("updated_at"), "by": doc.get("by")}


def is_enabled() -> bool:
    return bool(read_switch()["enabled"])


def build_doc(enabled: Any, by: str = "") -> dict[str, Any]:
    if not isinstance(enabled, bool):
        raise ValueError("enabled 必须是布尔值")
    return {"enabled": enabled, "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "by": str(by or "")}


def append_audit(rec: dict[str, Any], *, ctx: Any = None) -> bool:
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
