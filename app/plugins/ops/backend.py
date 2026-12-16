# -*- coding: utf-8 -*-
"""ops 插件后端：UI 备注、运维快照、交易模式、长期预警启停与根路径动作路由。"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel  # noqa: F401 - compat re-export

from app.shared.plugin_kit import load_sibling_module


def _load_sibling_module(name: str) -> Any:
    return load_sibling_module(__file__, __package__ or "", "ops", name)


_panic_calc = _load_sibling_module("panic_calc")
_ops_run = _load_sibling_module("ops_run")
_notes = _load_sibling_module("notes")
_status_view = _load_sibling_module("status_view")

STATE_UI_NOTES, STATE_ENGINE = "ui_notes", "engine_state"
PANEL_OPS, PANEL_PANIC, PANEL_ALERT, WRITE_ALERT = "ops", "panic_breadth", "alert_plan_persistent", "alert_plan"
JSON_KLINE_SETTINGS = MISC_KLINE_SETTINGS = "kline_indicator_settings"

HTML_MAX, STYLE_MAX = _notes.HTML_MAX, _notes.STYLE_MAX
STAGES, CLOSED_STAGES = _notes.STAGES, _notes.CLOSED_STAGES
_now = _notes._now
UiNoteBody, UiNoteResolve, UiNoteUpdate = _notes.UiNoteBody, _notes.UiNoteResolve, _notes.UiNoteUpdate
UiNoteStage, UiNoteDelete, UiNotePurge = _notes.UiNoteStage, _notes.UiNoteDelete, _notes.UiNotePurge
OpsRunBody, AlertPlanToggleBody, AlertPlanDeleteBody, TradeModeBody = (
    _notes.OpsRunBody, _notes.AlertPlanToggleBody, _notes.AlertPlanDeleteBody, _notes.TradeModeBody,
)
_open_count, _stage_of, _history_of = _notes._open_count, _notes._stage_of, _notes._history_of
_norm_note, _apply_stage, _stats = _notes._norm_note, _notes._apply_stage, _notes._stats
_run_action = _status_view._run_action

_LOCK_NOTES, _LOCK_ENGINE, _LOCK_ALERT = threading.Lock(), threading.Lock(), threading.Lock()


def _panic_payload(ctx: Any) -> Any:
    return _status_view._panic_payload(ctx, _panic_calc, PANEL_PANIC)


def _read_doc(fn: Callable[[str], Any], key: str, label: str, *, missing_default: Any = None,
              missing_404: bool = False) -> Dict[str, Any]:
    try:
        doc = fn(key)
    except FileNotFoundError:
        if missing_404:
            raise HTTPException(status_code=404, detail=f"{label}不存在")
        return dict(missing_default) if isinstance(missing_default, dict) else {}
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"{key} 未在插件清单声明：{exc}")
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail=f"{label}读取失败，拒绝操作（防覆盖）：{type(exc).__name__}: {exc}")
    if not isinstance(doc, dict):
        if missing_404:
            raise HTTPException(status_code=404, detail=f"{label}不存在")
        raise HTTPException(status_code=503, detail=f"{label}顶层不是对象，拒绝操作")
    return doc


def _write_doc(fn: Callable[[str, Any], Any], key: str, doc: Dict[str, Any], label: str, scope: str) -> None:
    try:
        fn(key, doc)
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"{key} 未在 {scope} 声明：{exc}")
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail=f"{label}写入失败：{type(exc).__name__}: {exc}")


def _notes_doc(ctx: Any) -> Dict[str, Any]:
    doc = _read_doc(ctx.state_json, STATE_UI_NOTES, "ui_notes.json", missing_default={"notes": []})
    if not isinstance(doc.get("notes"), list):
        doc["notes"] = []
    return doc


def _engine_state(ctx: Any) -> Dict[str, Any]:
    return _read_doc(ctx.state_json, STATE_ENGINE, "engine_state.json", missing_default={})


def _save_notes(ctx: Any, doc: Dict[str, Any]) -> None:
    _write_doc(lambda k, d: ctx.state_write(k, d), STATE_UI_NOTES, doc, "ui_notes", "data.state")


def _alert_doc(ctx: Any) -> Dict[str, Any]:
    doc = _read_doc(ctx.panel_json, PANEL_ALERT, "长期预警文件", missing_404=True)
    if not isinstance(doc.get("plans"), list):
        raise HTTPException(status_code=404, detail="长期预警文件不存在")
    return doc


def _save_alert(ctx: Any, doc: Dict[str, Any]) -> None:
    _write_doc(lambda k, d: ctx.panel_write(k, d), WRITE_ALERT, doc, "长期预警", "data.write")


def register(ctx: Any) -> APIRouter:
    _panic_calc.bind_ctx(ctx)
    _ops_run.bind_ctx(ctx)
    ctx.register_hook("ops.run", lambda name, timeout_s=30.0: _ops_run.run(name, timeout_s=timeout_s))
    ctx.register_hook("ops.action", lambda name: _ops_run.run_action(name))
    ctx.register_hook("ops.run_script", lambda name: _ops_run.run_script(name))
    router = APIRouter()

    @router.get("/ui_notes/list")
    def ui_notes_list(status: str = Query(default=""), stage: str = Query(default="")) -> Dict[str, Any]:
        if stage and stage not in STAGES:
            raise HTTPException(status_code=422, detail=f"stage 不合法：{stage}（可选 {'/'.join(STAGES)}）")
        notes = [n for n in _notes_doc(ctx)["notes"] if isinstance(n, dict)]
        rows = [n for n in notes if (not status or n.get("status") == status) and (not stage or _stage_of(n) == stage)]
        return {"ok": True, "notes": [_norm_note(n) for n in rows], "open": _open_count(notes), "stats": _stats(notes)}

    @router.post("/ui_notes/add")
    def ui_notes_add(body: UiNoteBody) -> Dict[str, Any]:
        txt = (body.text or "").strip()
        if not txt:
            raise HTTPException(status_code=422, detail="标注内容不能为空")
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            notes = doc["notes"]
            note = {
                "id": f"N{time.strftime('%Y%m%d-%H%M%S')}-{len(notes) % 1000}",
                "selector": body.selector or "", "elem": body.elem or "",
                "html": (body.html or "")[:HTML_MAX], "style": (body.style or "")[:STYLE_MAX],
                "text": txt, "page": body.page or "", "x": int(round(body.x or 0)), "y": int(round(body.y or 0)),
                "status": "open", "stage": "open", "stage_at": "", "owner": "",
                "history": [], "created_at": _now(), "resolve_note": "",
            }
            notes.append(note)
            _save_notes(ctx, doc)
        return {"ok": True, "note": note, "open": _open_count(notes)}

    @router.post("/ui_notes/update")
    def ui_notes_update(body: UiNoteUpdate) -> Dict[str, Any]:
        txt = (body.text or "").strip()
        if not txt:
            raise HTTPException(status_code=422, detail="标注内容不能为空")
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            for n in doc["notes"]:
                if isinstance(n, dict) and n.get("id") == body.id:
                    n["text"], n["edited_at"] = txt, _now()
                    _save_notes(ctx, doc)
                    return {"ok": True, "note": n}
        raise HTTPException(status_code=404, detail=f"标注不存在：{body.id}")

    @router.post("/ui_notes/resolve")
    def ui_notes_resolve(body: UiNoteResolve) -> Dict[str, Any]:
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            for n in doc["notes"]:
                if isinstance(n, dict) and n.get("id") == body.id:
                    note = _apply_stage(n, "verified", body.note or "", "", body.by or "", _now())
                    _save_notes(ctx, doc)
                    return {"ok": True, "note": note}
        raise HTTPException(status_code=404, detail=f"标注不存在：{body.id}")

    @router.post("/ui_notes/stage")
    def ui_notes_stage(body: UiNoteStage) -> Dict[str, Any]:
        to = (body.to or "").strip()
        if to not in STAGES:
            raise HTTPException(status_code=422, detail=f"to 不合法：{to}（可选 {'/'.join(STAGES)}）")
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            for n in doc["notes"]:
                if isinstance(n, dict) and n.get("id") == body.id:
                    cur = _stage_of(n)
                    if body.expected and body.expected != cur:
                        raise HTTPException(status_code=409, detail=f"标注阶段已变为 {cur}（提交时是 {body.expected}），请刷新后再操作")
                    note = _apply_stage(n, to, (body.note or "").strip(), (body.ref or "").strip(), (body.by or "").strip(), _now())
                    _save_notes(ctx, doc)
                    return {"ok": True, "note": note, "stats": _stats(doc["notes"])}
        raise HTTPException(status_code=404, detail=f"标注不存在：{body.id}")

    @router.post("/ui_notes/delete")
    def ui_notes_delete(body: UiNoteDelete) -> Dict[str, Any]:
        nid = (body.id or "").strip()
        if not nid:
            raise HTTPException(status_code=422, detail="id 不能为空")
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            gone = next((n for n in doc["notes"] if isinstance(n, dict) and n.get("id") == nid), None)
            if gone is None:
                raise HTTPException(status_code=404, detail=f"标注不存在：{nid}")
            cur = _stage_of(gone)
            if body.expected and body.expected != cur:
                raise HTTPException(status_code=409, detail=f"标注阶段已变为 {cur}（提交时是 {body.expected}），请刷新后再操作")
            keep = [n for n in doc["notes"] if not (isinstance(n, dict) and n.get("id") == nid)]
            doc["notes"] = keep
            _save_notes(ctx, doc)
        return {"ok": True, "removed": 1, "stats": _stats(keep)}

    @router.post("/ui_notes/purge")
    def ui_notes_purge(body: UiNotePurge) -> Dict[str, Any]:
        stage = (body.stage or "").strip()
        if stage not in CLOSED_STAGES:
            raise HTTPException(status_code=422, detail=f"只允许清理已验证/驳回（{'/'.join(CLOSED_STAGES)}），不能批量删未完成的标注")
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            victims = [n for n in doc["notes"] if isinstance(n, dict) and _stage_of(n) == stage]
            if body.expect_count >= 0 and len(victims) != body.expect_count:
                raise HTTPException(status_code=409, detail=f"条数已变（提交时 {body.expect_count}，现在 {len(victims)}），刷新后再操作")
            keep = [n for n in doc["notes"] if not (isinstance(n, dict) and _stage_of(n) == stage)]
            doc["notes"] = keep
            _save_notes(ctx, doc)
        return {"ok": True, "removed": len(victims), "stats": _stats(keep)}

    @router.get("/trade_mode")
    def get_trade_mode() -> Dict[str, Any]:
        st = _engine_state(ctx)
        mode = st.get("trade_mode", "live")
        return {"ok": True, "trade_mode": mode if mode in ("live", "paper") else "live", "engine_state": st.get("state")}

    @router.post("/trade_mode")
    def set_trade_mode(body: TradeModeBody) -> Dict[str, Any]:
        mode = (body.trade_mode or "").strip()
        if mode not in ("live", "paper"):
            raise HTTPException(status_code=422, detail=f"非法 trade_mode：{body.trade_mode}（可选 live/paper）")
        with _LOCK_ENGINE:
            st = _engine_state(ctx)
            changed = st.get("trade_mode") != mode
            if changed:
                st.setdefault("state", "READY")
                st.setdefault("mode", "READ_ONLY")
                st["trade_mode"], st["updated_at"] = mode, _now()
                _write_doc(ctx.state_write, STATE_ENGINE, st, "engine_state", "data.state")
        return {"ok": True, "trade_mode": mode, "engine_state": st.get("state"), "changed": changed}

    @router.post("/alert_plan/toggle")
    def alert_plan_toggle(body: AlertPlanToggleBody) -> Dict[str, Any]:
        with _LOCK_ALERT:
            doc = _alert_doc(ctx)
            target = next((it for it in doc["plans"] if isinstance(it, dict) and it.get("dp_id") == body.dp_id), None)
            if target is None:
                raise HTTPException(status_code=404, detail=f"预警条目不存在：{body.dp_id}")
            target["enabled"] = bool(body.enabled)
            doc.setdefault("meta", {})["updated_at"] = _now()
            _save_alert(ctx, doc)
        return {"ok": True, "dp_id": body.dp_id, "enabled": target["enabled"]}

    @router.post("/alert_plan/delete")
    def alert_plan_delete(body: AlertPlanDeleteBody) -> Dict[str, Any]:
        with _LOCK_ALERT:
            doc = _alert_doc(ctx)
            kept = [it for it in doc["plans"] if not (isinstance(it, dict) and it.get("dp_id") == body.dp_id)]
            if len(kept) == len(doc["plans"]):
                raise HTTPException(status_code=404, detail=f"预警条目不存在：{body.dp_id}")
            doc["plans"] = kept
            doc.setdefault("meta", {})["updated_at"] = _now()
            _save_alert(ctx, doc)
        return {"ok": True, "dp_id": body.dp_id, "remaining": len(kept)}

    _status_view.register_status_routes(
        router, ctx, panic_calc_mod=_panic_calc, panel_ops=PANEL_OPS, panel_panic=PANEL_PANIC,
        json_kline_settings=JSON_KLINE_SETTINGS, misc_kline_settings=MISC_KLINE_SETTINGS,
    )
    return router
