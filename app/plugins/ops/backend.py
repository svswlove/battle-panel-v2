# -*- coding: utf-8 -*-
"""ops 插件后端：UI 备注 + 运维快照 + 交易模式 + 长期预警启停 + 四个旧端动作（14 条根路径路由）。

`backend.mount = "root"`：core 统一挂到 `/api`，旧前端直调的 `/api/ui_notes/*`、
`/api/ops.json`、`/api/trade_mode`、`/api/alert_plan/*`、`/api/panic`、`/api/amv_refresh`、
`/api/sector_track_backfill`、`/api/sector/restart` 原路径照旧可用。

## 语义唯一源（旧端 `engine/server.py`，只读参考，不复制逻辑结构）

| 路径 | 旧 handler | 数据落点 | 新写通道 |
|---|---|---|---|
| GET  /ui_notes/list | 828 `api_ui_notes_list` | engine/state/ui_notes.json | 只读 `ctx.state_json` |
| POST /ui_notes/add | 793 `api_ui_notes_add` | 同上 | `ctx.state_write("ui_notes", …)` |
| POST /ui_notes/update | 812 `api_ui_notes_update` | 同上 | 同上 |
| POST /ui_notes/resolve | 836 `api_ui_notes_resolve` | 同上 | 同上 |
| GET  /ops.json | 2063 `api_ops` | data/panel/ops_status.json | 只读 `ctx.panel_json("ops")` |
| POST /ops/run | 2081 `api_ops_run` | —（触发计划任务） | `ctx.ops_run`（core 门面→旧仓 run_manual） |
| GET  /trade_mode | 无（旧端只经 /api/status 带出） | engine/state/engine_state.json | 只读 `ctx.state_json` |
| POST /trade_mode | 7628 `trade_mode` | 同上 | `ctx.state_write("engine_state", …)` |
| POST /alert_plan/toggle | 7587 `alert_plan_toggle` | data/panel/alert_plan_persistent.json | `ctx.panel_write("alert_plan", …)` |
| POST /alert_plan/delete | 7609 `alert_plan_delete` | 同上 | 同上 |
| GET  /panic | 1268 `api_panic` | data/panel/panic_breadth.json + eltdx 快照 | 只读 `ctx.panel_json` + `ctx.quotes` |
| POST /amv_refresh | 2235 `api_amv_refresh` | data/panel/amv_live.json（`run_once` 自己写） | `ctx.ops_action` |
| POST /sector_track_backfill | 2292 `api_sector_track_backfill` | engine/state/sector_track_backfill_status.json | `ctx.ops_action` |

## 2026-10-24 M1 补缺（A1~A4，嗅嗅审查 P0/P1）

| 端点 | 做法 | 依据 |
|---|---|---|
| `GET /panic` | 装配层在 core `app/core/panic_calc.py`：算法（250 日滚动分位 / 状态标签 / 快照取原始值）**动态加载旧仓** `engine/collectors/panic_breadth.py`，不抄公式；快照改走 `ctx.quotes`（插件禁自连行情源）；序列库走 `ctx.panel_json("panic_breadth")`。 | `docs/HANDOFF_20261024_M1_fix.md` §A1 |
| `POST /amv_refresh` | `ctx.ops_action("amv_refresh")` → core 动态加载 `executor/amv_live.py` 调 `run_once(publish=True)`（**同进程函数调用，不是 schtasks**），锁+20s join 语义照旧端。 | §A2 |
| `POST /sector_track_backfill` | `ctx.ops_action("sector_backfill")` → core 调 `backfill_sector_track.run(check_only=True)`；有缺口转后台线程 `run(apply=True)`（工具自己写 status 文件，前端轮询路径不变）。 | §A3 |
| ~~`POST /sector/restart`~~ | **2026-10-30 摘除**：8002 下线并销毁，该动作与服务一并移出代码（旧口径为留 410 桩，已废）。 | — |

**这四个都保留旧语义的「锁 + 超时 + 如实报错」**，不静默吞：busy→429、timeout→504、
旧仓缺失/导入失败→503（不谎报「已触发」）。

## POST /api/ops/run 的实现路径（主人 2026-10-24 授权方案 B）

旧 handler 走 `ops.ops_status.run_manual(name)` → `schtasks /run` 起 Windows 计划任务，
属**跨进程系统操作**。插件沙箱禁子进程，所以这条能力放 core：
`ctx.ops_run(name)` → `app/core/ops_run.py` → 动态加载旧仓
`engine/ops/ops_status.py` 并调它的 `run_manual(name)`。

**白名单/冷却/任务状态/跨进程文件锁一律不复制**，单源在旧仓：否则两套名单一漂，
就是「新端能触发旧端拒绝的任务」这种最坏方向的漂移。core 不在 gate 静态扫描范围
（gate 只扫 `app/plugins/**`），子进程红线由「只经 `run_manual` 这一层闸」保证。

插件 manifest 必须显式声明 `data.ops_run: true`（默认 false）。
（决策与备选方案见 `docs/HANDOFF_20261024_N2_ops.md` §3。）

## 与旧端的已知差异（如实登记，不静默）

1. `GET /ops.json`：旧端 `ops_status.build(force=refresh)` **现场跑** schtasks/WMI/DB 探测并
   回写 ops_status.json；本插件只读该快照（禁子进程、禁写生产 panel 文件）。`?refresh=1`
   仍接受但不触发重算，返回体与旧端**逐键同构**，时间戳取决于聚合器最近一次落盘。
2. `POST /trade_mode`：目标值等于当前值时不写盘（旧端每次都刷 `updated_at`）；这样重复点同
   一模式零副作用。响应沿用旧键并多带一个 `changed` 布尔。
3. 三个写端点都不再写 `append_progress` 进度日志（那是旧进程内函数，插件无该通道）。
4. ui_notes 落盘缩进由 1 变 2 空格（`ctx.state_write` 统一 indent=2）；键名/嵌套/枚举不动。
5. `GET /trade_mode` 是 v2 新增的直读入口（旧端只在 `/api/status` 里带出 `trade_mode`）；
   旧的 `/api/status` 由 `compat` 插件提供，本插件不改它。
6. `POST /ops/run` 多一层 30s 硬上限（旧端无超时壳）：到点返回 `{ok:false, reason:'timeout'}`，
   但**已在跑的那次调用不杀**（强杀 schtasks 可能留半提交态）。`run_manual` 自身
   25s schtasks 超时 + 5s 文件锁，正常路径秒回。

## 硬约束

- 无直连数据库、无自连行情源、无 HTTP、无子进程、不自己开写句柄；
- 写只走 `ctx.state_write` / `ctx.panel_write`（白名单 + 备份 + 原子替换 + 审计都在 core）；
- 每次读-改-写用模块级锁串行化，避免并发请求互踩整份文档。
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.shared.plugin_kit import load_sibling_module

from pydantic import BaseModel  # noqa: F401 - compat re-export

def _load_sibling_module(name: str) -> Any:
    return load_sibling_module(__file__, __package__ or "", "ops", name)


_panic_calc = _load_sibling_module("panic_calc")
_ops_run = _load_sibling_module("ops_run")

# ---------------------------------------------------------------- 常量

STATE_UI_NOTES = "ui_notes"
STATE_ENGINE = "engine_state"
PANEL_OPS = "ops"
PANEL_PANIC = "panic_breadth"
PANEL_ALERT = "alert_plan_persistent"
WRITE_ALERT = "alert_plan"
# K 线指标设置（M1 B1）：读走 READABLE_JSON，写走 WRITABLE_MISC（同一文件两份声明）
JSON_KLINE_SETTINGS = "kline_indicator_settings"
MISC_KLINE_SETTINGS = "kline_indicator_settings"

_notes = _load_sibling_module("notes")
_status_view = _load_sibling_module("status_view")

HTML_MAX = _notes.HTML_MAX
STYLE_MAX = _notes.STYLE_MAX
STAGES = _notes.STAGES
CLOSED_STAGES = _notes.CLOSED_STAGES
_now = _notes._now
UiNoteBody = _notes.UiNoteBody
UiNoteResolve = _notes.UiNoteResolve
UiNoteUpdate = _notes.UiNoteUpdate
UiNoteStage = _notes.UiNoteStage
UiNoteDelete = _notes.UiNoteDelete
UiNotePurge = _notes.UiNotePurge
OpsRunBody = _notes.OpsRunBody
AlertPlanToggleBody = _notes.AlertPlanToggleBody
AlertPlanDeleteBody = _notes.AlertPlanDeleteBody
TradeModeBody = _notes.TradeModeBody
_open_count = _notes._open_count
_stage_of = _notes._stage_of
_history_of = _notes._history_of
_norm_note = _notes._norm_note
_apply_stage = _notes._apply_stage
_stats = _notes._stats
_run_action = _status_view._run_action

def _panic_payload(ctx: Any) -> Any:
    return _status_view._panic_payload(ctx, _panic_calc, PANEL_PANIC)

_LOCK_NOTES = threading.Lock()
_LOCK_ENGINE = threading.Lock()
_LOCK_ALERT = threading.Lock()




def _notes_doc(ctx: Any) -> Dict[str, Any]:
    """ui_notes 文档（旧端 `_ui_notes_doc` 同口径：读不到当 `{"notes": []}`）。

    与旧端的唯一区别：**JSON 损坏/顶层不是对象**时不静默返回空文档（否则下一次写入
    就把 23KB 生产标注覆盖成 0 条），直接 503 让人看见。
    """
    try:
        doc = ctx.state_json(STATE_UI_NOTES)
    except FileNotFoundError:
        return {"notes": []}
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="ui_notes 未在插件清单声明：%s" % (exc,))
    except (ValueError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="ui_notes.json 读取失败，拒绝操作（防覆盖）：%s: %s" % (type(exc).__name__, exc),
        )
    if not isinstance(doc, dict):
        raise HTTPException(status_code=503, detail="ui_notes.json 顶层不是对象，拒绝操作")
    if not isinstance(doc.get("notes"), list):
        doc["notes"] = []
    return doc


def _engine_state(ctx: Any) -> Dict[str, Any]:
    """engine_state 文档；文件不存在当空文档（旧端 `_read_json(...) or {}` 同口径）。"""
    try:
        doc = ctx.state_json(STATE_ENGINE)
    except FileNotFoundError:
        return {}
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="engine_state 未在插件清单声明：%s" % (exc,))
    except (ValueError, OSError) as exc:
        raise HTTPException(
            status_code=503,
            detail="engine_state.json 读取失败，拒绝写入（防覆盖）：%s: %s"
                   % (type(exc).__name__, exc),
        )
    if not isinstance(doc, dict):
        raise HTTPException(status_code=503, detail="engine_state.json 顶层不是对象，拒绝写入")
    return doc


def _save_notes(ctx: Any, doc: Dict[str, Any]) -> None:
    try:
        ctx.state_write(STATE_UI_NOTES, doc)
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="ui_notes 未在 data.state 声明：%s" % (exc,))
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail="ui_notes 写入失败：%s: %s"
                            % (type(exc).__name__, exc))


def _alert_doc(ctx: Any) -> Dict[str, Any]:
    """长期预警文档（旧端 `_read_json(ALERT_PLAN_FILE)` + 两个 isinstance 检查）。"""
    try:
        doc = ctx.panel_json(PANEL_ALERT)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="长期预警文件不存在")
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="alert_plan 未在插件清单声明：%s" % (exc,))
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail="长期预警文件读取失败：%s: %s"
                            % (type(exc).__name__, exc))
    if not isinstance(doc, dict) or not isinstance(doc.get("plans"), list):
        raise HTTPException(status_code=404, detail="长期预警文件不存在")
    return doc


def _save_alert(ctx: Any, doc: Dict[str, Any]) -> None:
    try:
        ctx.panel_write(WRITE_ALERT, doc)
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="alert_plan 未在 data.write 声明：%s" % (exc,))
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail="长期预警写入失败：%s: %s"
                            % (type(exc).__name__, exc))





def register(ctx: Any) -> APIRouter:
    """插件入口：返回 APIRouter（manifest `mount=root` ⇒ core 挂到 `/api`）。"""
    _panic_calc.bind_ctx(ctx)
    _ops_run.bind_ctx(ctx)
    ctx.register_hook("ops.run", lambda name, timeout_s=30.0: _ops_run.run(name, timeout_s=timeout_s))
    ctx.register_hook("ops.action", lambda name: _ops_run.run_action(name))
    ctx.register_hook("ops.run_script", lambda name: _ops_run.run_script(name))
    router = APIRouter()

    # ============================================================ 1. UI 备注四件套

    @router.get("/ui_notes/list")
    def ui_notes_list(status: str = Query(default=""), stage: str = Query(default="")) -> Dict[str, Any]:
        """备注清单 + 生命周期统计。

        `status`（旧口径）/ `stage`（新口径）为空 = 全部；`stats` 恒为全量，给列表头部用。
        """
        if stage and stage not in STAGES:
            raise HTTPException(status_code=422,
                                detail="stage 不合法：%s（可选 %s）" % (stage, "/".join(STAGES)))
        doc = _notes_doc(ctx)
        notes = [n for n in doc["notes"] if isinstance(n, dict)]
        rows = [n for n in notes
                if (not status or n.get("status") == status)
                and (not stage or _stage_of(n) == stage)]
        return {"ok": True, "notes": [_norm_note(n) for n in rows],
                "open": _open_count(notes), "stats": _stats(notes)}

    @router.post("/ui_notes/add")
    def ui_notes_add(body: UiNoteBody) -> Dict[str, Any]:
        """新增页面标注。id 规则照旧端：`N` + `%Y%m%d-%H%M%S` + `-` + (现有条数 % 1000)。"""
        txt = (body.text or "").strip()
        if not txt:
            raise HTTPException(status_code=422, detail="标注内容不能为空")
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            notes = doc["notes"]
            nid = "N" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(len(notes) % 1000)
            note = {
                "id": nid,
                "selector": body.selector or "",
                "elem": body.elem or "",
                "html": (body.html or "")[:HTML_MAX],
                "style": (body.style or "")[:STYLE_MAX],
                "text": txt,
                "page": body.page or "",
                "x": int(round(body.x or 0)),
                "y": int(round(body.y or 0)),
                "status": "open",
                "stage": "open",
                "stage_at": "",
                "owner": "",
                "history": [],
                "created_at": _now(),
                "resolve_note": "",
            }
            notes.append(note)
            _save_notes(ctx, doc)
        return {"ok": True, "note": note, "open": _open_count(notes)}

    @router.post("/ui_notes/update")
    def ui_notes_update(body: UiNoteUpdate) -> Dict[str, Any]:
        """改已有标注的文字（只动 text + edited_at；位置变了算新标注，故不动 selector/page）。"""
        txt = (body.text or "").strip()
        if not txt:
            raise HTTPException(status_code=422, detail="标注内容不能为空")
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            for n in doc["notes"]:
                if isinstance(n, dict) and n.get("id") == body.id:
                    n["text"] = txt
                    n["edited_at"] = _now()
                    _save_notes(ctx, doc)
                    return {"ok": True, "note": n}
        raise HTTPException(status_code=404, detail="标注不存在：%s" % (body.id,))

    @router.post("/ui_notes/resolve")
    def ui_notes_resolve(body: UiNoteResolve) -> Dict[str, Any]:
        """标记已解决 = stage→verified（写 history；status/resolved_at/resolve_note 照旧维护）。"""
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            for n in doc["notes"]:
                if isinstance(n, dict) and n.get("id") == body.id:
                    note = _apply_stage(n, "verified", body.note or "", "", body.by or "", _now())
                    _save_notes(ctx, doc)
                    return {"ok": True, "note": note}
        raise HTTPException(status_code=404, detail="标注不存在：%s" % (body.id,))

    @router.post("/ui_notes/stage")
    def ui_notes_stage(body: UiNoteStage) -> Dict[str, Any]:
        """推进/回退标注阶段并留痕（生命周期唯一写口）。

        `expected` 非空时做乐观并发校验：与当前 stage 不一致 → 409，
        防两个页面各按旧视图覆盖（列表与页面 pin 可能同时开）。
        """
        to = (body.to or "").strip()
        if to not in STAGES:
            raise HTTPException(status_code=422,
                                detail="to 不合法：%s（可选 %s）" % (to, "/".join(STAGES)))
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            for n in doc["notes"]:
                if isinstance(n, dict) and n.get("id") == body.id:
                    cur = _stage_of(n)
                    if body.expected and body.expected != cur:
                        raise HTTPException(
                            status_code=409,
                            detail="标注阶段已变为 %s（提交时是 %s），请刷新后再操作" % (cur, body.expected))
                    note = _apply_stage(n, to, (body.note or "").strip(), (body.ref or "").strip(),
                                        (body.by or "").strip(), _now())
                    _save_notes(ctx, doc)
                    return {"ok": True, "note": note, "stats": _stats(doc["notes"])}
        raise HTTPException(status_code=404, detail="标注不存在：%s" % (body.id,))

    @router.post("/ui_notes/delete")
    def ui_notes_delete(body: UiNoteDelete) -> Dict[str, Any]:
        """删一条标注（2026-11-06 主人：标注不能只能加不能删）。

        硬删（连同 history）：可追溯性由文件历史（HANA / git）兜底，不在 JSON 里堆墓碑。
        `expected` 与 /stage 同口径：不一致 → 409，防两个页面各按旧视图覆盖。
        """
        nid = (body.id or "").strip()
        if not nid:
            raise HTTPException(status_code=422, detail="id 不能为空")
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            keep: List[Any] = []
            gone = None
            for n in doc["notes"]:
                if isinstance(n, dict) and n.get("id") == nid:
                    gone = n
                    continue
                keep.append(n)
            if gone is None:
                raise HTTPException(status_code=404, detail="标注不存在：%s" % (nid,))
            cur = _stage_of(gone)
            if body.expected and body.expected != cur:
                raise HTTPException(
                    status_code=409,
                    detail="标注阶段已变为 %s（提交时是 %s），请刷新后再操作" % (cur, body.expected))
            doc["notes"] = keep
            _save_notes(ctx, doc)
        return {"ok": True, "removed": 1, "stats": _stats(keep)}

    @router.post("/ui_notes/purge")
    def ui_notes_purge(body: UiNotePurge) -> Dict[str, Any]:
        """按阶段批量清理（2026-11-06）。**只允许 closed 阶段**（verified/rejected）。

        未完成的标注不提供批量删除：那是一批还没处理完的意见，删掉等于把待办抹了。
        `expect_count` >= 0 时先核条数，不一致 → 409（防列表停留时别人又关了单）。
        """
        stage = (body.stage or "").strip()
        if stage not in CLOSED_STAGES:
            raise HTTPException(
                status_code=422,
                detail="只允许清理已验证/驳回（%s），不能批量删未完成的标注"
                       % ("/".join(CLOSED_STAGES),))
        with _LOCK_NOTES:
            doc = _notes_doc(ctx)
            victims = [n for n in doc["notes"] if isinstance(n, dict) and _stage_of(n) == stage]
            if body.expect_count >= 0 and len(victims) != body.expect_count:
                raise HTTPException(
                    status_code=409,
                    detail="条数已变（提交时 %d，现在 %d），刷新后再操作"
                           % (body.expect_count, len(victims)))
            keep = [n for n in doc["notes"]
                    if not (isinstance(n, dict) and _stage_of(n) == stage)]
            doc["notes"] = keep
            _save_notes(ctx, doc)
        return {"ok": True, "removed": len(victims), "stats": _stats(keep)}

    # ============================================================ 2. 运维快照（只读）+ 手动触发（未实现）


    @router.get("/trade_mode")
    def get_trade_mode() -> Dict[str, Any]:
        """当前交易模式。旧端没有独立 GET（徽章读 /api/status），本路由为 v2 直读入口。

        缺省/非法值一律 live（旧 `load_trade_mode` 同口径：脏配置不静默切纸面）。
        """
        st = _engine_state(ctx)
        mode = st.get("trade_mode", "live")
        if mode not in ("live", "paper"):
            mode = "live"
        return {"ok": True, "trade_mode": mode, "engine_state": st.get("state")}

    @router.post("/trade_mode")
    def set_trade_mode(body: TradeModeBody) -> Dict[str, Any]:
        """切换实盘/纸面：只改 engine_state.trade_mode，其余键原样保留。

        幂等：目标值等于当前值且文件已存在 → 不写盘（`changed=false`）。
        """
        mode = (body.trade_mode or "").strip()
        if mode not in ("live", "paper"):
            raise HTTPException(
                status_code=422,
                detail="非法 trade_mode：%s（可选 live/paper）" % (body.trade_mode,),
            )
        with _LOCK_ENGINE:
            st = _engine_state(ctx)
            changed = st.get("trade_mode") != mode
            if changed:
                # 旧端 `_load_engine_state` 的三个缺省键（文件缺失时补齐，已有则不动）
                st.setdefault("state", "READY")
                st.setdefault("mode", "READ_ONLY")
                # 2026-11-07：battle_plan_signed 镜像位随签收链删除（主人拍板），不再回填
                st["trade_mode"] = mode
                st["updated_at"] = _now()
                try:
                    ctx.state_write(STATE_ENGINE, st)
                except PermissionError as exc:
                    raise HTTPException(status_code=500,
                                        detail="engine_state 未在 data.state 声明：%s" % (exc,))
                except (ValueError, OSError) as exc:
                    raise HTTPException(status_code=503, detail="engine_state 写入失败：%s: %s"
                                        % (type(exc).__name__, exc))
        return {"ok": True, "trade_mode": mode, "engine_state": st.get("state"),
                "changed": changed}

    # ============================================================ 4. 长期预警启停/删除

    @router.post("/alert_plan/toggle")
    def alert_plan_toggle(body: AlertPlanToggleBody) -> Dict[str, Any]:
        """按 dp_id 改 enabled（保留条目，不删除）。文件缺失/无此 id → 404。"""
        with _LOCK_ALERT:
            doc = _alert_doc(ctx)
            target = next((it for it in doc["plans"]
                           if isinstance(it, dict) and it.get("dp_id") == body.dp_id), None)
            if target is None:
                raise HTTPException(status_code=404, detail="预警条目不存在：%s" % (body.dp_id,))
            target["enabled"] = bool(body.enabled)
            doc.setdefault("meta", {})["updated_at"] = _now()
            _save_alert(ctx, doc)
        return {"ok": True, "dp_id": body.dp_id, "enabled": target["enabled"]}

    @router.post("/alert_plan/delete")
    def alert_plan_delete(body: AlertPlanDeleteBody) -> Dict[str, Any]:
        """按 dp_id 真删除（不可逆，前端已二次确认）。文件缺失/无此 id → 404。"""
        with _LOCK_ALERT:
            doc = _alert_doc(ctx)
            kept = [it for it in doc["plans"]
                    if not (isinstance(it, dict) and it.get("dp_id") == body.dp_id)]
            if len(kept) == len(doc["plans"]):
                raise HTTPException(status_code=404, detail="预警条目不存在：%s" % (body.dp_id,))
            doc["plans"] = kept
            doc.setdefault("meta", {})["updated_at"] = _now()
            _save_alert(ctx, doc)
        return {"ok": True, "dp_id": body.dp_id, "remaining": len(kept)}

    # ============================================================ 5. 恐慌广度（M1 A1）

    _status_view.register_status_routes(
        router, ctx, panic_calc_mod=_panic_calc, panel_ops=PANEL_OPS, panel_panic=PANEL_PANIC,
        json_kline_settings=JSON_KLINE_SETTINGS, misc_kline_settings=MISC_KLINE_SETTINGS,
    )
    return router
