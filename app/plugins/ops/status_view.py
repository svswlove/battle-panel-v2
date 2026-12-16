# -*- coding: utf-8 -*-
"""ops 插件：运维快照、恐慌广度、固定动作与 K 线设置/除权除息路由。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.shared.plugin_kit import load_sibling_module

_notes = load_sibling_module(__file__, __package__ or "", "ops", "notes")
_topology = load_sibling_module(__file__, __package__ or "", "ops", "topology")
_ops_extra = load_sibling_module(__file__, __package__ or "", "ops", "ops_extra")
OpsRunBody = _notes.OpsRunBody


def _panic_payload(ctx: Any, panic_calc_mod: Any = None, panel_panic: str = "panic_breadth") -> Any:
    if panel_panic not in getattr(ctx.manifest, "panel_read", ()):
        raise HTTPException(status_code=500, detail="panic_breadth 未在 manifest.data.panel 声明（白名单双校验的第一半）")
    try:
        doc = panic_calc_mod.load_store_doc()
    except panic_calc_mod.PanicError as exc:
        raise HTTPException(status_code=503, detail=f"恐慌广度口径模块不可用：{exc}")
    if not (doc.get("series") or []):
        return JSONResponse(
            {"ok": False, "error": "no_store", "hint": "先跑 python tools/data_sources/build_panic_breadth.py --backfill"},
            status_code=503,
        )
    try:
        return JSONResponse(panic_calc_mod.payload(ctx.quotes, store_doc=doc, ctx=ctx))
    except panic_calc_mod.PanicError as exc:
        raise HTTPException(status_code=503, detail=f"恐慌广度口径模块不可用：{exc}")


def _run_action(ctx: Any, name: str) -> Any:
    try:
        out = ctx.ops_action(name)
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"ops_run 未在 manifest.data.ops_run 声明：{exc}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"动作名非法：{exc}")
    if not isinstance(out, dict):
        raise HTTPException(status_code=503, detail=f"后台动作返回了非对象：{type(out).__name__}")
    body = {k: v for k, v in out.items() if k != "http"}
    code = out.get("http")
    if isinstance(code, int) and code >= 400:
        return JSONResponse({"ok": False, "detail": body.get("detail") or body.get("reason") or "后台动作失败",
                             "status": body.get("status")}, status_code=code)
    return JSONResponse(body)


def _load_ops_doc(ctx: Any, panel_ops: str, refresh: int) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    refresh_info: Optional[Dict[str, Any]] = None
    if refresh:
        try:
            out = ctx.ops_action("ops_snapshot")
            if not (isinstance(out, dict) and out.get("ok")):
                refresh_info = {"ok": False, "detail": (out or {}).get("detail") or "重算未成功"}
        except Exception as exc:  # noqa: BLE001
            refresh_info = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
    try:
        doc = ctx.panel_json(panel_ops)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="ops_status.json 缺失（聚合器尚未落盘；现由 postclose_chain 的 opssnap 步产出）")
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"ops 未在插件清单声明：{exc}")
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail=f"后台状态聚合快照读取失败：{type(exc).__name__}: {exc}")
    return doc, refresh_info


def register_status_routes(router: APIRouter, ctx: Any, *, panic_calc_mod: Any, panel_ops: str,
                           panel_panic: str, json_kline_settings: str, misc_kline_settings: str) -> None:
    @router.get("/ops.json")
    def ops_json(refresh: int = Query(default=0)) -> Dict[str, Any]:
        doc, refresh_info = _load_ops_doc(ctx, panel_ops, refresh)
        if refresh_info:
            doc = {**doc, "_refresh": refresh_info}
        return doc

    @router.get("/ops/topology")
    def ops_topology(request: Request, refresh: int = Query(default=0)) -> Dict[str, Any]:
        ops_doc, refresh_info = _load_ops_doc(ctx, panel_ops, refresh)
        return _topology.build_topology(ops_doc, ctx, request, refresh_info=refresh_info)

    @router.get("/ops/pulse")
    def ops_pulse() -> Dict[str, Any]:
        return _ops_extra.build_pulse(ctx)

    @router.get("/ops/log")
    def ops_log(node_id: str = Query(...), lines: int = Query(default=40), file: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        try:
            return _ops_extra.read_node_log(node_id, lines=lines, file=file)
        except _ops_extra.LogAccessDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except _ops_extra.LogNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/ops/run")
    def ops_run(body: OpsRunBody) -> Dict[str, Any]:
        name = (body.key or body.task or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="缺少 key（计划任务名）")
        try:
            return ctx.ops_run(name)
        except PermissionError as exc:
            raise HTTPException(status_code=500, detail=f"ops_run 未在 manifest.data.ops_run 声明：{exc}")
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=f"手动更新不可用：{exc}")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"任务名非法：{exc}")

    @router.get("/panic")
    def panic():
        return _panic_payload(ctx, panic_calc_mod, panel_panic)

    @router.post("/amv_refresh")
    def amv_refresh():
        return _run_action(ctx, "amv_refresh")

    @router.post("/sector_track_backfill")
    def sector_track_backfill():
        return _run_action(ctx, "sector_backfill")

    @router.get("/kline-indicator-settings")
    def get_kline_indicator_settings() -> Any:
        try:
            doc = ctx.json_read(json_kline_settings)
        except PermissionError as exc:
            raise HTTPException(status_code=500, detail=f"kline_indicator_settings 未在插件清单声明：{exc}")
        except (FileNotFoundError, ValueError, OSError):
            return JSONResponse({})
        return JSONResponse(doc if isinstance(doc, dict) else {})

    @router.put("/kline-indicator-settings")
    def put_kline_indicator_settings(body: Optional[Dict[str, Any]] = Body(default=None)) -> Any:
        try:
            ctx.misc_write(misc_kline_settings, body if isinstance(body, dict) else {})
        except PermissionError as exc:
            raise HTTPException(status_code=500, detail=f"kline_indicator_settings 未在 data.misc 声明：{exc}")
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=500, detail=f"设置写入失败: {type(exc).__name__}: {exc}")
        return JSONResponse({"ok": True})

    @router.get("/kline/{ts_code}/xdxr")
    def kline_xdxr(ts_code: str) -> Any:
        code = str(ts_code or "").split(".")[0]
        try:
            events: List[Dict[str, Any]] = ctx.quotes.xdxr(ts_code)
        except Exception:  # noqa: BLE001
            events = []
        return JSONResponse({"code": code, "date": datetime.now().strftime("%Y%m%d"), "events": events})
