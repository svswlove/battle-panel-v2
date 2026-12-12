# -*- coding: utf-8 -*-
"""ops 插件：运维快照、恐慌广度、固定动作与 K 线设置/除权除息路由（从 backend.py 拆出）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.shared.plugin_kit import load_sibling_module

_notes = load_sibling_module(__file__, __package__ or "", "ops", "notes")
_topology = load_sibling_module(__file__, __package__ or "", "ops", "topology")
_ops_extra = load_sibling_module(__file__, __package__ or "", "ops", "ops_extra")
OpsRunBody = _notes.OpsRunBody

def _panic_payload(ctx: Any, panic_calc_mod: Any = None, panel_panic: str = 'panic_breadth') -> Any:
    """旧 `api_panic`（`engine/server.py:1268`）的装配。

    分档与旧端逐条一致：无序列库 → 503 `{ok:false, error:"no_store", hint}`；
    有库但算不出行 → 200 `{ok:false, error:"no_data"}`（旧端 `build_panic_payload` 的返回）。

    与旧端的差异：**不跑后台追加自愈**（旧端收盘后会起单飞线程 `append_day` 写生产库）。
    v2 渲染路径纯只读；补齐由盘后链 `panic_breadth.py --append` 负责（见 HANDOFF §A1）。
    """
    if panel_panic not in getattr(ctx.manifest, "panel_read", ()):
        raise HTTPException(
            status_code=500,
            detail="panic_breadth 未在 manifest.data.panel 声明（白名单双校验的第一半）",
        )
    try:
        doc = panic_calc_mod.load_store_doc()
    except panic_calc_mod.PanicError as exc:
        raise HTTPException(status_code=503, detail="恐慌广度口径模块不可用：%s" % (exc,))
    if not (doc.get("series") or []):
        return JSONResponse(
            {"ok": False, "error": "no_store",
             "hint": "先跑 python tools/data_sources/build_panic_breadth.py --backfill"},
            status_code=503,
        )
    try:
        payload = panic_calc_mod.payload(ctx.quotes, store_doc=doc, ctx=ctx)
    except panic_calc_mod.PanicError as exc:
        raise HTTPException(status_code=503, detail="恐慌广度口径模块不可用：%s" % (exc,))
    return JSONResponse(payload)


# ---------------------------------------------------------------- 固定动作（M1 A2~A4）

def _run_action(ctx: Any, name: str) -> Any:
    """调 `ctx.ops_action`，把旧端形状译成 HTTP；错误分档与旧端逐条对应。

    · `http=429`（旧端 `HTTPException(429)`）→ 429
    · `http=504`（旧端超时）→ 504
    · `http=503`（旧仓模块缺失/导入失败）→ 503
    · `http=500`（旧端 `detail=f"刷新失败：…"`）→ 500
    · 其余（含 `status=ok/started/busy` 的正常体）→ 200，体原样透传（去掉内部 `http` 键）

    429/504/503/500 的体统一成 `{ok, detail, status}`：旧端这些分支都是 `HTTPException(detail=...)`，
    前端读 `detail` 显示；而正常体（`ok:false` + `reason`）旧端是 **200**，这里不动。
    """
    try:
        out = ctx.ops_action(name)
    except PermissionError as exc:
        raise HTTPException(status_code=500,
                            detail="ops_run 未在 manifest.data.ops_run 声明：%s" % (exc,))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="动作名非法：%s" % (exc,))
    if not isinstance(out, dict):
        raise HTTPException(status_code=503, detail="后台动作返回了非对象：%s" % type(out).__name__)
    body = {k: v for k, v in out.items() if k != "http"}
    code = out.get("http")
    if isinstance(code, int) and code >= 400:
        detail = body.get("detail") or body.get("reason") or "后台动作失败"
        return JSONResponse({"ok": False, "detail": detail, "status": body.get("status")},
                            status_code=code)
    return JSONResponse(body)



def register_status_routes(router: APIRouter, ctx: Any, *, panic_calc_mod: Any, panel_ops: str,
                         panel_panic: str, json_kline_settings: str, misc_kline_settings: str) -> None:
    @router.get("/ops.json")
    def ops_json(refresh: int = Query(default=0)) -> Dict[str, Any]:
        """后台任务监控快照（读落盘产物；`refresh=1` 先重算再读）。

        2026-10-26 旧端口下线：改前 `refresh` 只是兼容旧前端的空参数（v2 不跑 schtasks/WMI），
        重算靠 8800 的 GET 现场 build。 8800 退役后没有现场重算口，快照会停在上一夜，
        所以把 `refresh=1` 接成**真重算**（`ctx.ops_action("ops_snapshot")` → core
        调 `ops_status.build(force=True, write=True)`，耗时 ~5s，只给刷新按钮按需用）。

        重算失败**不丢旧快照**：回退读已有文件，并在 `_refresh` 字段如实告知失败原因。
        """
        refresh_error = None
        if refresh:
            try:
                out = ctx.ops_action("ops_snapshot")
                if not (isinstance(out, dict) and out.get("ok")):
                    refresh_error = (out or {}).get("detail") or "重算未成功"
            except Exception as exc:  # noqa: BLE001 - 重算失败不顶掉可读的旧快照
                refresh_error = "%s: %s" % (type(exc).__name__, exc)
        try:
            doc = ctx.panel_json(panel_ops)
        except FileNotFoundError:
            raise HTTPException(
                status_code=404,
                detail="ops_status.json 缺失（聚合器尚未落盘；现由 postclose_chain 的 opssnap 步产出）",
            )
        except PermissionError as exc:
            raise HTTPException(status_code=500, detail="ops 未在插件清单声明：%s" % (exc,))
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=503, detail="后台状态聚合快照读取失败：%s: %s"
                                % (type(exc).__name__, exc))
        if refresh_error:
            doc = dict(doc)
            doc["_refresh"] = {"ok": False, "detail": refresh_error}
        return doc

    @router.get("/ops/topology")
    def ops_topology(request: Request, refresh: int = Query(default=0)) -> Dict[str, Any]:
        """后台动态运维拓扑聚合快照（纯只读；`refresh=1` 先重算 ops 快照再聚合）。"""
        refresh_info: Optional[Dict[str, Any]] = None
        if refresh:
            try:
                out = ctx.ops_action("ops_snapshot")
                if not (isinstance(out, dict) and out.get("ok")):
                    refresh_info = {"ok": False, "detail": (out or {}).get("detail") or "重算未成功"}
            except Exception as exc:  # noqa: BLE001 - 重算失败不丢旧快照
                refresh_info = {"ok": False, "detail": "%s: %s" % (type(exc).__name__, exc)}
        try:
            ops_doc = ctx.panel_json(panel_ops)
        except FileNotFoundError:
            raise HTTPException(
                status_code=404,
                detail="ops_status.json 缺失（聚合器尚未落盘；现由 postclose_chain 的 opssnap 步产出）",
            )
        except PermissionError as exc:
            raise HTTPException(status_code=500, detail="ops 未在插件清单声明：%s" % (exc,))
        except (ValueError, OSError) as exc:
            raise HTTPException(
                status_code=503,
                detail="后台状态聚合快照读取失败：%s: %s" % (type(exc).__name__, exc),
            )
        return _topology.build_topology(ops_doc, ctx, request, refresh_info=refresh_info)

    @router.get("/ops/pulse")
    def ops_pulse() -> Dict[str, Any]:
        """5 秒轻量真实心跳脉动（纯 stat + 小 JSON 只读，严禁子进程/WMI/DB）。"""
        return _ops_extra.build_pulse(ctx)

    @router.get("/ops/log")
    def ops_log(
        node_id: str = Query(..., description="拓扑节点 ID，如 task:OH_PostCloseChain / hana:studio_job_44"),
        lines: int = Query(default=40, description="返回尾部行数，自动钳制到 [10, 120]"),
        file: Optional[str] = Query(default=None, description="可选纯 basename，须命中该节点候选列表"),
    ) -> Dict[str, Any]:
        """白名单脱敏只读日志（绝不接受任意文件路径）。"""
        try:
            return _ops_extra.read_node_log(node_id, lines=lines, file=file)
        except _ops_extra.LogAccessDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except _ops_extra.LogNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/ops/run")
    def ops_run(body: OpsRunBody) -> Dict[str, Any]:
        """手动触发数据类计划任务（旧端 `api_ops_run` → `ops_status.run_manual`）。

        语义单源在旧仓（白名单/任务状态/冷却/跨进程锁全在那里），本层只做：
        取名字 → `ctx.ops_run`（core 门面）→ 原样透传返回体。
        闸口失败（旧仓缺失）→ 503，不谎报「已触发」。
        """
        name = (body.key or body.task or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="缺少 key（计划任务名）")
        try:
            return ctx.ops_run(name)
        except PermissionError as exc:
            raise HTTPException(status_code=500,
                                detail="ops_run 未在 manifest.data.ops_run 声明：%s" % (exc,))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail="手动更新不可用：%s" % (exc,))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="任务名非法：%s" % (exc,))

    # ============================================================ 5. 恐慌广度（M1 A1）

    @router.get("/panic")
    def panic():
        """冰点监控·恐慌广度（旧 `api_panic`，`engine/server.py:1268`）。

        当前值 + 状态标签 + 三项拆解（值/250 日分位）+ 近 120 日序列。
        装配在 core `panic_calc`（算法动态加载旧仓，快照走 `ctx.quotes`）。
        """
        return _panic_payload(ctx, panic_calc_mod, panel_panic)

    # ============================================================ 6. 旧端固定动作（M1 A2~A4）

    @router.post("/amv_refresh")
    def amv_refresh():
        """按需刷新实时活跃市值（旧 `api_amv_refresh`，`engine/server.py:2235`）。

        前端：`index.html:5277` 「刷新活跃市值」按钮。`ok:false` + `reason` 仍是 **200**（旧端同）。
        """
        return _run_action(ctx, "amv_refresh")

    @router.post("/sector_track_backfill")
    def sector_track_backfill():
        """板块轨迹缺口补齐（旧 `api_sector_track_backfill`，`engine/server.py:2292`）。

        前端：`index.html:4050`。返回 `status=ok|started|busy|error`；状态查询仍走
        `compat_sector` 的 `/api/sector_track_backfill_status`（本插件不接管）。
        """
        return _run_action(ctx, "sector_backfill")

    # 2026-10-30：`POST /sector/restart` 随 8002 下线一并摘除（主人 2026-10-30 拍板）。
    # 旧口径（2026-10-26）是留一个返回 retired/410 的桩给旧调用方看；此桩已无调用方，
    # 留着只会把 8002 的指针留在代码里，故整条删除。板块数据由 sector 插件直接提供。

    # ============================================================ 7. M1 B 组（K 线周边两个根路径端点）
    #
    # 为什么挂在 ops 而不是 kline：旧前端请求的是**根路径**
    # `/api/kline-indicator-settings` 与 `/api/kline/{code}/xdxr`，而 kline 插件是
    # `mount=plugin`（/api/p/kline/*）。core 目前是「一插件一路由表、挂一个前缀」，
    # 不支持同一插件挂两前缀；`app/core/main.py` 不在本单白名单内。
    # 所以 HTTP 壳放在本插件（已是 mount=root，先例：ui_notes/trade_mode 也是根路径杂项），
    # **语义全部在 core**：除权除息取数 = `app/core/quotes.py::xdxr()`（M1 新增通道），
    # 设置读写 = `ctx.json_read` / `ctx.misc_write`（白名单 + 备份 + 原子 + 审计）。
    # 本插件不持有任何 K 线业务逻辑，迁到 kline 只需搬路由（见 HANDOFF §B 遗留）。

    @router.get("/kline-indicator-settings")
    def get_kline_indicator_settings() -> Any:
        """读指标设置（旧 `engine/server.py:719`）：无文件/坏文件 → `{}`（旧端同，不 404）。"""
        try:
            doc = ctx.json_read(json_kline_settings)
        except FileNotFoundError:
            return JSONResponse({})
        except PermissionError as exc:
            raise HTTPException(status_code=500,
                                detail="kline_indicator_settings 未在插件清单声明：%s" % (exc,))
        except (ValueError, OSError):
            # 旧端：解析失败也回 {}（前端 mergeSettings 会当无设置，不报错）
            return JSONResponse({})
        return JSONResponse(doc if isinstance(doc, dict) else {})

    @router.put("/kline-indicator-settings")
    def put_kline_indicator_settings(body: Optional[Dict[str, Any]] = Body(default=None)) -> Any:
        """存指标设置（旧 `engine/server.py:732`）：整分 dict 覆盖写，tmp+replace 原子。

        前端（`kline_lc.js:3453-3457`）是「GET 整分 → 只改 kline_lc 键 → PUT 整分」，
        所以本端点**必须保留未知顶层键**（如 tckx 预览页的 main/sub）。
        空 body / 非对象 → 落 `{}`（旧端 `body or {}` 同口径）。
        """
        try:
            ctx.misc_write(misc_kline_settings, body if isinstance(body, dict) else {})
        except PermissionError as exc:
            raise HTTPException(status_code=500,
                                detail="kline_indicator_settings 未在 data.misc 声明：%s" % (exc,))
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=500, detail="设置写入失败: %s: %s"
                                % (type(exc).__name__, exc))
        return JSONResponse({"ok": True})

    @router.get("/kline/{ts_code}/xdxr")
    def kline_xdxr(ts_code: str) -> Any:
        """除权除息事件（旧 `engine/server.py:672`）：`{code, date, events[]}`。

        形状逐键对齐旧端：`date` 是**查询日**（YYYYMMDD，不是事件日），`events[]` 每项
        `{date, category, type, fenhong, songzhuangu, peigu, peigujia}`；只有 category=1
        （除权除息）带四个数字，其余为 null。取数走 `ctx.quotes.xdxr()`（core 新通道）。

        **非法代码不报 4xx**：旧端 `api_kline_xdxr` 对任何字符串都回 `200 {code, date, events:[]}`
        （`_tdx_market` 认不出 → `_fetch_xdxr` 空表）；实测 8800 对 `notacode` 就是 200。
        为同参对齐逐条一致，这里也回 200 + 空表（前端 `kline_lc.js:3131` 只需 `.ok`）。
        """
        code = str(ts_code or "").split(".")[0]
        events: List[Dict[str, Any]] = []
        try:
            events = ctx.quotes.xdxr(ts_code)
        except Exception:  # noqa: BLE001 - 行情源不可用 → 空表（旧端同降级，前端 .catch 兑 null）
            events = []
        return JSONResponse({"code": code, "date": datetime.now().strftime("%Y%m%d"),
                             "events": events})
