# -*- coding: utf-8 -*-
"""ops 插件：UI 标注模型、生命周期与请求体定义。"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from pydantic import BaseModel

HTML_MAX, STYLE_MAX = 800, 400
STAGES = ("open", "doing", "fixed", "verified", "rejected")
CLOSED_STAGES = ("verified", "rejected")


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class UiNoteBody(BaseModel):
    selector: str = ""
    text: str = ""
    page: str = ""
    elem: str = ""
    html: str = ""
    style: str = ""
    x: float = 0
    y: float = 0


class UiNoteResolve(BaseModel):
    id: str = ""
    note: str = ""
    by: str = "01"


class UiNoteUpdate(BaseModel):
    id: str = ""
    text: str = ""


class UiNoteStage(BaseModel):
    id: str = ""
    to: str = ""
    note: str = ""
    ref: str = ""
    by: str = "01"
    expected: str = ""


class UiNoteDelete(BaseModel):
    id: str = ""
    expected: str = ""


class UiNotePurge(BaseModel):
    stage: str = ""
    expect_count: int = -1


class OpsRunBody(BaseModel):
    key: str = ""
    task: str = ""


class AlertPlanToggleBody(BaseModel):
    dp_id: str
    enabled: bool = True
    signer: str = "主人"


class AlertPlanDeleteBody(BaseModel):
    dp_id: str
    signer: str = "主人"


class TradeModeBody(BaseModel):
    trade_mode: str = "live"
    signer: str = "主人"


def _open_count(notes: List[Dict[str, Any]]) -> int:
    return sum(1 for n in notes if isinstance(n, dict) and n.get("status") == "open")


def _stage_of(n: Dict[str, Any]) -> str:
    st = str(n.get("stage") or "").strip()
    return st if st in STAGES else ("verified" if n.get("status") == "resolved" else "open")


def _history_of(n: Dict[str, Any]) -> List[Dict[str, Any]]:
    h = n.get("history")
    return [x for x in h if isinstance(x, dict)] if isinstance(h, list) else []


def _norm_note(n: Dict[str, Any]) -> Dict[str, Any]:
    return {
        **n,
        "stage": _stage_of(n), "history": _history_of(n),
        "owner": str(n.get("owner") or ""),
        "stage_at": str(n.get("stage_at") or n.get("resolved_at") or n.get("created_at") or ""),
    }


def _apply_stage(n: Dict[str, Any], to: str, note: str, ref: str, by: str, at: str) -> Dict[str, Any]:
    frm = _stage_of(n)
    n["stage"], n["stage_at"] = to, at
    if by:
        n["owner"] = by
    h = _history_of(n)
    h.append({"at": at, "by": by or "", "from": frm, "to": to, "note": note or "", "ref": ref or ""})
    n["history"] = h
    closed = to in CLOSED_STAGES
    n["status"] = "resolved" if closed else "open"
    n["resolved_at"] = at if closed else ""
    n["resolve_note"] = (note or "") if closed else ""
    return n


def _stats(notes: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_stage = {s: 0 for s in STAGES}
    by_page: Dict[str, int] = {}
    valid = [n for n in notes if isinstance(n, dict)]
    for n in valid:
        by_stage[_stage_of(n)] += 1
        p = str(n.get("page") or "(未标页)")
        by_page[p] = by_page.get(p, 0) + 1
    return {"total": len(valid), "open": sum(by_stage[s] for s in STAGES if s not in CLOSED_STAGES),
            "by_stage": by_stage, "by_page": by_page}
