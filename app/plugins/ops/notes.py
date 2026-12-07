# -*- coding: utf-8 -*-
"""ops 插件：UI 标注模型/生命周期与请求体定义（从 backend.py 拆出）。"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from pydantic import BaseModel

# 旧端 `_ui_notes_save` 对 html / style 的截断长度（逐字照搬）
HTML_MAX = 800
STYLE_MAX = 400

# 标注生命周期（2026-10-27）。旧口径只有 status=open/resolved，新口径加 stage + history，
# **status 由 stage 派生**，旧读法/旧前端不用改：
#   stage ∈ {verified, rejected} → status=resolved
#   其余                         → status=open
# 老数据没有 stage：resolved→verified、open→open；只在读时补（_norm_note），不写回。
STAGES = ("open", "doing", "fixed", "verified", "rejected")
CLOSED_STAGES = ("verified", "rejected")

def _now() -> str:
    """旧端 `time.strftime("%Y-%m-%d %H:%M:%S")` 同格式（本地时间，不带毫秒）。"""
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- 请求体模型
#
# 字段与默认值逐字对齐旧端 `engine/server.py` 的 UiNoteBody / UiNoteUpdate /
# UiNoteResolve / AlertPlanToggleBody / AlertPlanDeleteBody / TradeModeBody；
# OpsRunBody 对应旧端 `api_ops_run(body: dict)` 的 `key`/`task` 二选一口径。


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
    """阶段流转（新增）。`by` 写 history；`expected` 非空时做乐观并发校验。"""

    id: str = ""
    to: str = ""
    note: str = ""
    ref: str = ""
    by: str = "01"
    expected: str = ""


class UiNoteDelete(BaseModel):
    """删一条标注（2026-11-06）。`expected` 非空时同样做乐观并发校验。"""

    id: str = ""
    expected: str = ""


class UiNotePurge(BaseModel):
    """按阶段批量清理（2026-11-06）。只允许 closed 阶段；`expect_count`>=0 时核条数。"""

    stage: str = ""
    expect_count: int = -1


class OpsRunBody(BaseModel):
    """手动触发 body（旧端 `api_ops_run(body: dict)`）：`key` 或 `task`，二选一。"""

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
    """当前阶段；老数据按 status 推导（resolved→verified），不认非法值。"""
    st = str(n.get("stage") or "").strip()
    if st in STAGES:
        return st
    return "verified" if n.get("status") == "resolved" else "open"


def _history_of(n: Dict[str, Any]) -> List[Dict[str, Any]]:
    h = n.get("history")
    return [x for x in h if isinstance(x, dict)] if isinstance(h, list) else []


def _norm_note(n: Dict[str, Any]) -> Dict[str, Any]:
    """读时视图：补齐 stage/history/owner/stage_at，**不改盘**（不借一次 list 重写历史数据）。"""
    out = dict(n)
    out["stage"] = _stage_of(n)
    out["history"] = _history_of(n)
    out["owner"] = str(n.get("owner") or "")
    out["stage_at"] = str(n.get("stage_at") or n.get("resolved_at") or n.get("created_at") or "")
    return out


def _apply_stage(n: Dict[str, Any], to: str, note: str, ref: str, by: str, at: str) -> Dict[str, Any]:
    """改一条标注的阶段并追加 history（调用方持 _LOCK_NOTES）。"""
    frm = _stage_of(n)
    n["stage"] = to
    n["stage_at"] = at
    if by:
        n["owner"] = by
    h = _history_of(n)
    h.append({"at": at, "by": by or "", "from": frm, "to": to,
              "note": note or "", "ref": ref or ""})
    n["history"] = h
    closed = to in CLOSED_STAGES
    n["status"] = "resolved" if closed else "open"
    if closed:
        n["resolved_at"] = at
        n["resolve_note"] = note or ""
    else:  # 重开/退回：旧结论清掉，但 history 里仍留着（可追溯，不是删除）
        n["resolved_at"] = ""
        n["resolve_note"] = ""
    return n


def _stats(notes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """全量统计（不受 list 过滤影响）：各阶段条数 + 各页面条数。"""
    by_stage = {s: 0 for s in STAGES}
    by_page: Dict[str, int] = {}
    valid = [n for n in notes if isinstance(n, dict)]
    for n in valid:
        by_stage[_stage_of(n)] += 1
        p = str(n.get("page") or "(未标页)")
        by_page[p] = by_page.get(p, 0) + 1
    return {"total": len(valid),
            "open": sum(by_stage[s] for s in STAGES if s not in CLOSED_STAGES),
            "by_stage": by_stage, "by_page": by_page}

