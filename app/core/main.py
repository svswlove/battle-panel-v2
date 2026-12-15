"""核心应用：启动、插件扫描、路由挂载、健康检查、静态壳。

只做总线，不认识任何业务域。契约见 docs/CONTRACT.md。
"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
import contextlib
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import paths, sim_clock, themes as theme_store
from app.core.contract import (
    CORE_VERSION,
    ContractError,
    Manifest,
    get_hook,
    load_manifest,
    load_plugin,
    register_hook,
    resolve_plugin_order,
)

logger = logging.getLogger("panel_v2.core")

# 插件前端只允许暴露这些路径（其余如 backend.py / plugin.json / tests 不外发）
ASSET_PREFIXES: tuple[str, ...] = ("frontend/", "assets/")

# 回放态硬拦截的实盘控制面路径（绝不触发外部推送、抓取、脚本与进程重启）
_SIM_BLOCKED_CONTROL_PATHS: frozenset[str] = frozenset({
    "/api/notify/enqueue",
    "/api/notify/test",
    "/api/news/ingest",
    "/api/shell/run-script",
    "/api/shell/restart",
    "/api/ai/test",
    "/api/ai/models",
    "/api/ai/review/generate",
})

# ---------------------------------------------------------------- 旧引擎外壳端点（批次 0，2026-10-24）
#
# 背景：旧壳（`app/web/legacy/shell.html`）在 8801 宿主下由 `engine/shell_server.py` 提供
# 急停代理 / 重启引擎 / 搜索 / 签收四个端点。8810 托管旧壳后这些请求落到 8810 自己身上，
# 实测 404，于是急停/重启按钮与搜索面板全哑。本批补齐，**语义照旧端，禁复制逻辑**：
#
#   语义唯一源 = `engine/shell_server.py`（外壳宿主）与 `engine/server.py`（引擎本体）。
#   急停真正的后果（模块开关快照、作战表重写、引擎状态落盘）只在 8800 里发生，
#   本进程只做**转发**；重启则是「拉起 8800」，口径唯一源 = `engine/executor/run_daemons.py`。
#
# ⚠ 目标进程差异（任务书 §2 硬约束）：旧端 `/api/shell/restart` 会杀掉命令行里含
#   `engine\server.py` 的进程再拉起（8800）。v2 里**绝不能**在请求线程里直接杀 uvicorn/8810——
#   本进程就是 8810，同步杀自己会把响应湖死。2026-10-29 改为「分离 helper + 先回响应」自重启：
#   core 只负责起 `tools/restart_8810.ps1`（延迟 2s → 杀端口监听进程 → ensure 拉起）。
#
# 2026-10-26 旧端口下线后语义收口（docs/HANDOFF_20261026_old_ports_retire.md）：
#   8800 已退役，重启 `/api/shell/restart` 改为重启 8810 自身
#   （分离 helper 杀进程 + ensure 拉起；不再拉起 8800）；搜索由 compat 插件原生提供。
#
#   /  首页       → v2 壳（2026-10-26 收口；旧页改挂 /legacy/ 作回滚）
#   /v2/           → 同一份 v2 壳（保留旧书签可用）
#   /legacy/       → 旧仓前端原样（engine/web 只读直挂）
QMT312_DIR = paths.WS / "envs" / "qmt312"


def _launcher_python() -> str:
    """拉起用解释器（qmt312 venv）。"""
    for cand in (QMT312_DIR / "Scripts" / "python.exe", QMT312_DIR / "python.exe"):
        if cand.exists():
            return str(cand)
    return sys.executable


# 2026-10-26 旧端口下线：以下符号已删（无调用者，纯 8800 遗留）：
#   _proxy_engine_write()      —— 把写类请求透传给 8800（急停/签收）；两者现已原生，
#                                  急停走本进程 /api/kill（见 shell_kill），签收由 rw 插件直接提供。
#   build_engine_restart()     —— 杀 engine/server.py 再 run_daemons --only server 拉起 8800；
#                                  8800 退役后该动作已无对象（shell_restart 现直接回 retired）。
#   _list_python_procs()       —— 只服务于上两者（枚举进程找 8800）。
#   ENGINE_SERVER_SCRIPT / ENGINE_BASE / PANEL_DOWN_DETAIL —— 同上，仅 8800 转发用。
#   RUN_DAEMONS / RESTART_TIMEOUT_S —— 同上（拉起 8800 的超时与脚本路径）。
# _http_json 保留：shell_kill 仍用它转发到本进程 /api/kill。


@dataclass
class PluginRecord:
    """一个插件的加载结果；ok=False 时只禁用该插件。"""

    id: str
    ok: bool
    error: str | None = None
    load_ms: float = 0.0
    manifest: Manifest | None = None
    timeout_ms: int = 5000
    enabled: bool = True
    router: APIRouter | None = None
    root_router: APIRouter | None = None

    def health(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "ok": self.ok,
            "error": self.error,
            "load_ms": self.load_ms,
            "enabled": self.enabled,
        }

    def listing(self) -> dict[str, Any] | None:
        if self.manifest is None:
            return None
        payload = self.manifest.public()
        payload["ok"] = self.ok
        payload["error"] = self.error
        return payload


def discover_plugin_dirs(plugins_dir: Path) -> list[Path]:
    """扫描 <plugins_dir>/*/plugin.json；按目录名排序，保证加载顺序稳定。"""
    if not plugins_dir.is_dir():
        return []
    found = [
        child
        for child in sorted(plugins_dir.iterdir(), key=lambda p: p.name)
        if child.is_dir() and (child / "plugin.json").is_file()
    ]
    return found


def _load_all(plugins_dir: Path) -> list[PluginRecord]:
    records: list[PluginRecord] = []
    enabled_items: list[tuple[Path, Manifest, float]] = []

    for directory in discover_plugin_dirs(plugins_dir):
        started = time.perf_counter()
        try:
            manifest = load_manifest(directory)
        except ContractError as exc:
            logger.warning("插件 %s manifest 校验失败: %s", directory.name, exc)
            records.append(
                PluginRecord(
                    id=directory.name,
                    ok=False,
                    error=str(exc),
                    load_ms=round((time.perf_counter() - started) * 1000, 2),
                )
            )
            continue

        if not manifest.enabled:
            records.append(
                PluginRecord(
                    id=manifest.id,
                    ok=True,
                    error=None,
                    load_ms=round((time.perf_counter() - started) * 1000, 2),
                    manifest=manifest,
                    timeout_ms=manifest.backend.timeout_ms,
                    enabled=False,
                )
            )
            continue

        enabled_items.append((directory, manifest, started))

    dir_by_id = {m.id: d for d, m, _ in enabled_items}
    started_by_id = {m.id: s for _, m, s in enabled_items}
    ordered, dep_errors = resolve_plugin_order([m for _, m, _ in enabled_items])

    for pid, err_msg in sorted(dep_errors.items()):
        m = next(item for _, item, _ in enabled_items if item.id == pid)
        logger.warning("插件 %s 依赖校验失败: %s", pid, err_msg)
        records.append(
            PluginRecord(
                id=pid,
                ok=False,
                error=err_msg,
                load_ms=round((time.perf_counter() - started_by_id[pid]) * 1000, 2),
                manifest=m,
                timeout_ms=m.backend.timeout_ms,
            )
        )

    failed_ids: set[str] = set(dep_errors)
    for manifest in ordered:
        pid = manifest.id
        directory = dir_by_id[pid]
        started = started_by_id[pid]
        failed_dep = next((d for d in manifest.depends if d in failed_ids), None)
        if failed_dep is not None:
            err_msg = f"前置依赖 {failed_dep} 加载失败"
            logger.warning("插件 %s 跳过加载: %s", pid, err_msg)
            failed_ids.add(pid)
            records.append(
                PluginRecord(
                    id=pid,
                    ok=False,
                    error=err_msg,
                    load_ms=round((time.perf_counter() - started) * 1000, 2),
                    manifest=manifest,
                    timeout_ms=manifest.backend.timeout_ms,
                )
            )
            continue
        try:
            loaded = load_plugin(directory)
        except ContractError as exc:
            logger.warning("插件 %s 加载失败: %s", pid, exc)
            failed_ids.add(pid)
            records.append(
                PluginRecord(
                    id=pid,
                    ok=False,
                    error=str(exc),
                    load_ms=round((time.perf_counter() - started) * 1000, 2),
                    manifest=manifest,
                    timeout_ms=manifest.backend.timeout_ms,
                )
            )
            continue

        records.append(
            PluginRecord(
                id=manifest.id,
                ok=True,
                load_ms=loaded.load_ms,
                manifest=loaded.manifest,
                timeout_ms=loaded.manifest.backend.timeout_ms,
                router=loaded.router,
                root_router=loaded.root_router,
            )
        )

    records.sort(key=lambda r: r.id)
    return records


# 2026-10-26 首页收口：`_v2_owned_tabs()` 已删。它只为「往旧页 <head> 注入 __V2_OWNED」
#   存在（告诉旧页哪些 Tab 已由 v2 接管，免得 boot 阶段去拉 8002）。首页改成 v2 壳后
#   不再有「旧页 boot」这一步，注入与守卫都失去对象；旧页在 /legacy/ 下自行完整渲染。
# 2026-12-12：主题包多源发现、受控路由与 .zip 导入已抽离至 app/core/themes.py。


def create_app(
    plugins_dir: Path | str | None = None,
    web_dir: Path | str | None = None,
) -> FastAPI:
    """构造应用；plugins_dir / web_dir 可覆盖（测试用）。"""
    pdir = Path(plugins_dir) if plugins_dir is not None else paths.PLUGINS_DIR
    wdir = Path(web_dir) if web_dir is not None else paths.WEB_DIR

    mcp_holder: list[Any] = [None]

    @contextlib.asynccontextmanager
    async def _lifespan(_app: FastAPI):
        from app.core import news_scheduler as _news_scheduler  # noqa: PLC0415
        from app.core import notify as _notify  # noqa: PLC0415
        from app.core import prewarm as _prewarm  # noqa: PLC0415

        _notify.start()
        _prewarm.start(_app)
        _news_scheduler.start()
        if os.environ.get("PANEL_V2_FEED", "0") == "1":
            from app.core.feed import get_feed  # noqa: PLC0415

            get_feed().start()
            logger.info("PANEL_V2_FEED=1，QMT feed 已启动")
        _lq_env = os.environ.get("PANEL_V2_LIVE_QUOTES")
        _start_lq = (_lq_env == "1") or (
            _lq_env != "0" and os.environ.get("PANEL_V2_FEED", "0") == "1"
        )
        if _start_lq:
            from app.core import live_quotes as _live_quotes  # noqa: PLC0415

            _live_quotes.start_hub()
            logger.info("LiveQuoteHub 后台行情中枢已启动")
        async with contextlib.AsyncExitStack() as _exit_stack:
            if mcp_holder[0] is not None:
                await _exit_stack.enter_async_context(mcp_holder[0].lifespan(_app))
            try:
                yield
            finally:
                try:
                    _news_scheduler.stop()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    _prewarm.stop()
                except Exception:  # noqa: BLE001
                    pass
                if _start_lq or "app.core.live_quotes" in sys.modules:
                    try:
                        mod_lq = sys.modules.get("app.core.live_quotes")
                        if mod_lq is not None:
                            mod_lq.stop_hub()
                    except Exception:  # noqa: BLE001
                        pass
                if os.environ.get("PANEL_V2_FEED", "0") == "1" or "app.core.feed" in sys.modules:
                    try:
                        mod = sys.modules.get("app.core.feed")
                        if mod is not None:
                            mod.get_feed().stop()
                        elif os.environ.get("PANEL_V2_FEED", "0") == "1":
                            from app.core.feed import get_feed  # noqa: PLC0415

                            get_feed().stop()
                    except Exception:  # noqa: BLE001
                        pass

    app = FastAPI(
        title="作战面板 v2",
        version=CORE_VERSION,
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=_lifespan,
    )

    @app.middleware("http")
    async def _csrf_origin_guard(request: Request, call_next):
        if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
            allowed_hosts = {"localhost", "127.0.0.1", "::1", "testserver"}
            origin = request.headers.get("origin")
            if origin is not None:
                host = urlparse(origin).hostname
                if host not in allowed_hosts:
                    return JSONResponse(
                        {"error": "csrf_origin_rejected", "origin": origin[:120]},
                        status_code=403,
                    )
            else:
                referer = request.headers.get("referer")
                if referer is not None:
                    host = urlparse(referer).hostname
                    if host is not None and host not in allowed_hosts:
                        return JSONResponse(
                            {"error": "csrf_referer_rejected", "referer": referer[:120]},
                            status_code=403,
                        )
        return await call_next(request)

    from app.core import real_ledger  # noqa: PLC0415

    register_hook("real_ledger.for_code", real_ledger.get_code_snapshot)

    records = _load_all(pdir)
    by_id: dict[str, PluginRecord] = {r.id: r for r in records}

    # 插件挂载前缀：默认 `/api/p/<id>`；`backend.mount = "root"` 时挂到 `/api`。
    #
    # 为什么要 root（2026-10-23）：旧面板前端直接请求根路径 `/api/<名>`，
    # 而不是 `/api/p/<id>/<名>`。迁移策略是「复用旧前端、换数据源」，
    # 所以需要让兼容插件能注册到根。
    # 冲突保护：同一路径被两个插件注册就直接报错（启动即暴露，不静默覆盖）。
    claimed: dict[str, str] = {}

    def _mount_root_router(rtr: APIRouter, pid: str) -> None:
        for route in rtr.routes:
            path = getattr(route, "path", "")
            if not path:
                continue
            full = "/api" + path
            prev = claimed.get(full)
            if prev and prev != pid:
                raise RuntimeError(
                    "根路径冲突：%s 已被插件 %s 注册（%s）" % (full, prev, pid))
            claimed[full] = pid
        app.include_router(rtr, prefix="/api")
        logger.info("已挂载插件 %s -> /api（根路径，%d 个路由）", pid, len(rtr.routes))

    for record in records:
        if not (record.ok and record.enabled and record.router is not None):
            continue
        mount = (record.manifest.backend.mount or "plugin").lower()
        if mount == "root":
            _mount_root_router(record.router, record.id)
        else:
            app.include_router(record.router, prefix=f"/api/p/{record.id}")
            logger.info("已挂载插件 %s -> /api/p/%s", record.id, record.id)
            if record.root_router is not None:
                _mount_root_router(record.root_router, record.id)

    loaded_ids = [r.id for r in records if r.ok and r.enabled]

    # ------------------------------------------------------------ 健康/清单
    @app.exception_handler(FileNotFoundError)
    async def _file_not_found(request: Request, exc: FileNotFoundError):
        """数据/依赖文件缺失 = 503（不是“服务器内部错”）。

        2026-11-15：未挂 `/api/p/` 前缀的兼容端点（compat 挂在 root）不走 plugin_guard，
        数据文件缺失原先直接变成 500。统一在这里转成 503，与其它插件“缺数据”同语义，
        前端按「数据不可用」展示而不是弹故障。
        """
        logger.warning("缺数据 %s: %s", request.url.path, exc)
        return JSONResponse(
            {"error": "resource_unavailable", "detail": f"数据不可用: {exc}"[:500]},
            status_code=503,
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": CORE_VERSION, "plugins": loaded_ids}

    @app.get("/api/themes")
    def list_themes() -> dict[str, Any]:
        """自动发现多源主题包（themes/packs、用户 .zip 导入目录、PANEL_V2_THEMES_DIR），零静默返回异常清单。"""
        items, invalid, _ = theme_store.discover_theme_packs(wdir)
        return {"ok": True, "themes": items, "invalid": invalid}

    @app.post("/api/themes/import")
    async def import_theme_pack(request: Request, allow_js: bool = False) -> JSONResponse:
        """导入 .zip / .paneltheme.zip 主题压缩包（纯二进制流，无需 python-multipart）。"""
        raw = await request.body()
        status, body = theme_store.import_theme_zip(raw, wdir, allow_js=allow_js)
        return JSONResponse(body, status_code=status)

    @app.delete("/api/themes/{pack_id}")
    def delete_theme_pack(pack_id: str) -> JSONResponse:
        """移除用户通过 .zip 导入的主题包（内置与仓库主题受保护）。"""
        status, body = theme_store.remove_user_theme(pack_id)
        return JSONResponse(body, status_code=status)

    @app.get("/themes/{pack_id}/{asset_path:path}", include_in_schema=False)
    def theme_pack_asset(pack_id: str, asset_path: str) -> FileResponse:
        resp = theme_store.resolve_theme_asset_response(pack_id, asset_path, wdir)
        if resp is None:
            raise StarletteHTTPException(status_code=404, detail="theme asset not found")
        return resp

    @app.get("/static/themes/packs/{pack_id}/{asset_path:path}", include_in_schema=False)
    def legacy_theme_pack_asset(pack_id: str, asset_path: str) -> FileResponse:
        resp = theme_store.resolve_theme_asset_response(pack_id, asset_path, wdir)
        if resp is None:
            raise StarletteHTTPException(status_code=404, detail="theme asset not found")
        return resp

    @app.get("/api/prewarm/status")
    def prewarm_status() -> dict[str, Any]:
        """盘后预热状态（只读）：交易日/期望数据日、本轮进度、清单项数。

        给后台页与验收用；不触发预热、不改任何文件。
        """
        from app.core import prewarm as _prewarm  # noqa: PLC0415

        return {"ok": True, **_prewarm.status_snapshot()}

    @app.get("/api/live_quotes/status")
    def live_quotes_status() -> dict[str, Any]:
        """统一实时行情中枢状态（只读）：采集轮次、收盘定格、环形缓存深度、最近错误。"""
        from app.core import live_quotes as _live_quotes  # noqa: PLC0415

        return {"ok": True, **_live_quotes.live_status()}

    @app.get("/_plugins")
    def list_plugins() -> dict[str, Any]:
        return {
            "core_version": CORE_VERSION,
            "plugins": [r.listing() for r in records if r.listing() is not None],
            "errors": [
                {"id": r.id, "error": r.error}
                for r in records
                if not r.ok
            ],
        }

    @app.get("/_plugins/health")
    def plugins_health() -> dict[str, Any]:
        return {
            "ok": all(r.ok for r in records),
            "core_version": CORE_VERSION,
            "plugins": [r.health() for r in records],
        }

    # ------------------------------------------------------------ 预警推送（2026-10-28）
    #
    # 口径：docs/RESEARCH_20261028_cond_push.md §5。通道 = QQ 官方 bot；发送在 core/notify 的
    # sender 线程里异步做，行情线程/条件单评估只 enqueue（不能同步 HTTP，10s 超时拖死 tick）。
    @app.get("/api/notify/status")
    def notify_status() -> dict[str, Any]:
        from app.core import notify  # noqa: PLC0415 - 懒引入，不扩大 core 启动面
        return notify.status()

    @app.get("/api/notify/list")
    def notify_list(n: int = 50) -> dict[str, Any]:
        from app.core import notify  # noqa: PLC0415
        return {"ok": True, "items": notify.recent(n)}

    @app.post("/api/notify/enqueue")
    async def notify_enqueue(request: Request) -> JSONResponse:
        """预警出口（L2）专用入队口（2026-11-07 预警页重建）。

        为什么在 core 而不在插件：真正的 QQ 发送器是 `core/notify` 的常驻线程，插件
        （预警页）只负责展示与写条件；引擎侧的预警内核要推主人时，唯一活通道就是这里。
        参数只收标题/正文/去重键，**不暴露凭据、不提供开关**（开关在页面 UI）。

        `wait`（秒，可选）：入队后最多等这么久拿落地回执。**入队 ≠ 送达**（2026-11-07）：
        不传 wait 时返回只代表「已入队」；传了并拿到 msg_id 才是「已确认送达」。
        """
        from app.core import notify  # noqa: PLC0415
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - 非 JSON 一律 400
            body = None
        if not isinstance(body, dict):
            return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
        title = str(body.get("title") or "").strip()
        if not title:
            return JSONResponse({"ok": False, "detail": "缺 title"}, status_code=400)
        res = notify.enqueue(
            str(body.get("event") or "ALERT"),
            title,
            str(body.get("body") or ""),
            dedup_key=(str(body["dedup_key"]) if body.get("dedup_key") else None),
            level=str(body.get("level") or "info"),
        )
        # 入队即止：调用方自己决定要不要等回执（行情线程不能等，预警内核可以等）
        try:
            wait_s = float(body.get("wait") or 0)
        except (TypeError, ValueError):
            wait_s = 0.0
        key = res.get("key")
        if res.get("ok") and key and wait_s > 0:
            deadline = time.time() + min(wait_s, 5.0)
            while time.time() < deadline:
                rc = notify.receipt(key)
                if rc:
                    res.update({"status": rc.get("status"),
                                "msg_id": rc.get("msg_id"),
                                "msg_ts": rc.get("msg_ts"),
                                "sent_at": rc.get("sent_at")})
                    break
                await asyncio.sleep(0.1)
        if "status" not in res:
            res["status"] = "queued" if res.get("ok") else "failed"
        return JSONResponse(res)

    @app.get("/api/notify/receipt")
    def notify_receipt(key: str = "") -> dict[str, Any]:
        """查一条投递回执（落地 msg_id / 时间戳）。没投递过或还没处理到 → status=unknown。"""
        from app.core import notify  # noqa: PLC0415
        rc = notify.receipt(key) if key else None
        return {"ok": True, "key": key, "status": "unknown", **(rc or {})}

    # ------------------------------------------------------------ 通用 AI 模型接口与复盘工坊（2026-12-14）
    @app.get("/api/ai/config")
    def ai_config_get() -> dict[str, Any]:
        from app.core import ai_service  # noqa: PLC0415
        return ai_service.get_public_config()

    @app.post("/api/ai/config")
    async def ai_config_save(request: Request) -> JSONResponse:
        if sim_clock.is_replay():
            return JSONResponse({"ok": False, "error": "sim_read_only", "detail": "回放态禁止修改 AI 配置"}, status_code=409)
        from app.core import ai_service  # noqa: PLC0415
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
        try:
            return JSONResponse(ai_service.save_config(body))
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.post("/api/ai/test")
    async def ai_config_test(request: Request) -> JSONResponse:
        from app.core import ai_service  # noqa: PLC0415
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = None
        try:
            res = await asyncio.to_thread(ai_service.test_connection, body if isinstance(body, dict) else None)
            return JSONResponse(res)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.post("/api/ai/models")
    async def ai_models_detect(request: Request) -> JSONResponse:
        if sim_clock.is_replay():
            return JSONResponse(
                {"ok": False, "error": "sim_read_only", "detail": "回放态禁止在线检测模型列表"},
                status_code=409,
            )
        from app.core import ai_service  # noqa: PLC0415
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = None
        try:
            res = await asyncio.to_thread(ai_service.detect_models, body if isinstance(body, dict) else None)
            return JSONResponse(res)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.get("/api/ai/review/prompt")
    def ai_review_prompt(date: str = "") -> JSONResponse:
        from app.core import ai_review  # noqa: PLC0415
        try:
            return JSONResponse(ai_review.build_review_prompt_bundle(date or None))
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.post("/api/ai/review/generate")
    async def ai_review_generate(request: Request) -> JSONResponse:
        from app.core import ai_review  # noqa: PLC0415
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        if not isinstance(body, dict):
            body = {}
        try:
            res = await asyncio.to_thread(
                ai_review.generate_review_via_api,
                date=(str(body.get("date") or "").strip() or None),
                extra_note=str(body.get("extra_note") or ""),
                overwrite=bool(body.get("overwrite", False)),
            )
            return JSONResponse(res)
        except FileExistsError as exc:
            return JSONResponse({"ok": False, "exists": True, "detail": str(exc)}, status_code=409)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.post("/api/ai/recognize")
    async def ai_recognize(request: Request) -> JSONResponse:
        if sim_clock.is_replay():
            return JSONResponse(
                {"ok": False, "error": "sim_read_only", "detail": "回放态禁止调用 AI 识图提取"},
                status_code=409,
            )
        from app.core import ai_service  # noqa: PLC0415
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"ok": False, "detail": "需要 JSON 对象"}, status_code=400)
        try:
            res = await asyncio.to_thread(ai_service.recognize_stocks_and_ledger, body)
            return JSONResponse(res)
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    from app.core import ai_ask, ai_mcp  # noqa: PLC0415

    app.include_router(ai_ask.router)
    mcp_holder[0] = ai_mcp.mount_mcp(app)

    # ------------------------------------------------------------ 识股贴标签 & 只读真实账本（2026-12-14）
    @app.get("/api/real_ledger")
    def real_ledger_get() -> JSONResponse:
        try:
            return JSONResponse(real_ledger.get_ledger())
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.post("/api/real_ledger/parse")
    async def real_ledger_parse(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"ok": False, "detail": "需要 JSON 对象"}, status_code=400)
        try:
            text = str(body.get("text") or "")
            mode = str(body.get("mode") or "auto")
            image_data_url = str(body.get("image_data_url") or "")
            if image_data_url:
                import asyncio
                res = await asyncio.to_thread(real_ledger.parse_input, text, mode, image_data_url)
            else:
                res = real_ledger.parse_input(text, mode)
            return JSONResponse(res)
        except RuntimeError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=503)
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.post("/api/real_ledger/import")
    async def real_ledger_import(request: Request) -> JSONResponse:
        if sim_clock.is_replay():
            return JSONResponse(
                {"ok": False, "error": "sim_read_only", "detail": "回放态禁止写入真实账本"},
                status_code=409,
            )
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"ok": False, "detail": "需要 JSON 对象"}, status_code=400)
        try:
            return JSONResponse(real_ledger.import_ledger(body))
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.post("/api/real_ledger/delete")
    async def real_ledger_delete(request: Request) -> JSONResponse:
        if sim_clock.is_replay():
            return JSONResponse(
                {"ok": False, "error": "sim_read_only", "detail": "回放态禁止修改真实账本"},
                status_code=409,
            )
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"ok": False, "detail": "需要 JSON 对象"}, status_code=400)
        try:
            return JSONResponse(real_ledger.delete_entry(body))
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)

    @app.post("/api/real_ledger/batch_watchlist")
    async def real_ledger_batch_watchlist(request: Request) -> JSONResponse:
        if sim_clock.is_replay():
            return JSONResponse(
                {"ok": False, "error": "sim_read_only", "detail": "回放态禁止批量写入自选池"},
                status_code=409,
            )
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"ok": False, "detail": "需要 JSON 对象"}, status_code=400)
        try:
            return JSONResponse(real_ledger.batch_add_watchlist(body))
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)


    @app.post("/api/notify/test")
    async def notify_test(request: Request) -> JSONResponse:
        """唯一会真发消息的入口，必须 {"confirm": true} 二次确认。"""
        from app.core import notify  # noqa: PLC0415
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - 空体/非 JSON 均视为未确认
            body = {}
        if not (isinstance(body, dict) and body.get("confirm") is True):
            return JSONResponse({"ok": False, "detail": "需要 {\"confirm\": true} 二次确认"},
                                status_code=400)
        return JSONResponse(notify.test_send())

    # ------------------------------------------------------------ 旧引擎外壳端点（批次 0）
    #
    # /api/shell/restart 与 /api/shell/run-script 留在 core：前者需拉起独立恢复进程
    # （tools/cutover_gate.py 禁止插件直接调 subprocess/Popen），后者只按白名单名字派发脚本。
    # 历史 /api/shell/kill（转发旧 rw 急停插件）随 rw 插件退役已于 2026-11-25 摘除。

    @app.post("/api/shell/run-script")
    def shell_run_script(body: dict) -> JSONResponse:
        """按需跑白名单脚本（控制面入口，实现由 ops 插件经核心钩子注册）。"""
        fn = get_hook("ops.run_script")
        if not callable(fn):
            return JSONResponse({"ok": False, "detail": "ops.run_script 钩子未就绪"}, status_code=503)

        name = str((body or {}).get("name") or "").strip()
        try:
            res = fn(name)
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
        except RuntimeError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=503)
        return JSONResponse(res)

    @app.post("/api/news/ingest")
    def news_ingest(body: dict | None = None) -> JSONResponse:
        """快讯库立即抓取控制面入口（具体实现由 news 插件经 core 钩子注册）。"""
        fn = get_hook("news.ingest")
        if not callable(fn):
            return JSONResponse({"ok": False, "reason": "unavailable", "detail": "news.ingest 钩子未就绪"}, status_code=503)

        trigger = str((body or {}).get("trigger") or "manual").strip().lower()
        res = fn(trigger)
        if isinstance(res, dict) and res.get("ok"):
            try:
                from app.core import news_scheduler as _news_scheduler  # noqa: PLC0415

                _news_scheduler.note_external_ingest(ok=True, ms=res.get("ms"))
            except Exception:  # noqa: BLE001 - 不影响抓取结果返回
                pass
        return JSONResponse(res)

    @app.get("/api/news/schedule")
    def news_schedule_get() -> dict[str, Any]:
        """快讯后台分时段自动抓取配置与运行态快照（只读）。"""
        from app.core import news_scheduler as _news_scheduler  # noqa: PLC0415

        return _news_scheduler.status_snapshot()

    @app.post("/api/news/schedule")
    async def news_schedule_save(request: Request) -> JSONResponse:
        """更新快讯后台分时段自动抓取配置（强制执行防限流硬下限，立即唤醒调度线程）。"""
        if sim_clock.is_replay():
            return JSONResponse(
                {"ok": False, "error": "sim_read_only", "detail": "回放态禁止修改快讯自动抓取配置"},
                status_code=409,
            )
        from app.core import news_scheduler as _news_scheduler  # noqa: PLC0415

        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "detail": "需要 JSON 体"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"ok": False, "detail": "需要 JSON 对象"}, status_code=400)
        try:
            _cfg, warnings = _news_scheduler.save_config(body)
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
        snap = _news_scheduler.status_snapshot()
        return JSONResponse({**snap, "clamped": bool(warnings), "warnings": warnings})

    @app.post("/api/shell/restart")
    def shell_restart() -> JSONResponse:
        """重启**本面板进程**（8810）—— 2026-10-29 主人裁定。

        历史：2026-10-26 旧端口下线时本端点改成固定回 `engine:"retired"`（不再拉 8800），
        但设置面板的「重启服务」按钮没删、文案还写着拉 8800，点下去必失败；
        而面板自身改完后端/插件后**没有任何重启入口**，只能人工杀进程。

        现在的语义（自重启，不在请求线程里杀自己）：
          1. 起一个分离的 `tools/restart_8810.ps1`：先等 2 秒（让本请求把 {ok:true} 回完）
             → 按端口杀监听进程及其 uvicorn 父进程 → 调 `ensure_8810.ps1 -Once` 拉起；
          2. 前端收到 ok 后轮询 `/api/health`，恢复即 `location.reload()`；
          3. helper 自身挂了有 `PanelV2_KeepAlive` 计划任务兜底（每 5 分钟 ensure）。

        为什么放 core 而不是插件：插件侧有 subprocess 静态禁令（tools/cutover_gate.py），
        且进程生命周期属 core 职责。
        """
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        script = paths.PANEL_V2_DIR / "tools" / "restart_8810.ps1"
        if not script.is_file():
            return JSONResponse({
                "ok": False, "engine": "panel_v2", "ts": ts, "helper_pid": None,
                "detail": "重启脚本缺失：%s" % script,
            }, status_code=503)

        ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        if not os.path.isfile(ps):
            ps = "powershell.exe"
        # CREATE_NO_WINDOW(0x08000000) | CREATE_NEW_PROCESS_GROUP(0x200)：
        #   · 实测（2026-10-29）：DETACHED_PROCESS(0x8) 下 powershell.exe 不放控制台会立即退出，
        #     脚本一行都跑不到（日志空、进程已死）；CREATE_NO_WINDOW 正常。
        #   · 子进程不随父进程退（Windows 默认），且新进程组不会收到父控制台的 Ctrl 事件。
        flags = 0x08000000 | 0x00000200 if os.name == "nt" else 0
        log_dir = paths.OUT_DIR / "logs"
        proc = None
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            with (log_dir / "_restart_helper.out.log").open("ab") as fo, \
                    (log_dir / "_restart_helper.err.log").open("ab") as fe:
                proc = subprocess.Popen(  # noqa: S603 - 固定脚本路径，无用户输入拼接
                    [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                    cwd=str(paths.PANEL_V2_DIR), stdin=subprocess.DEVNULL,
                    stdout=fo, stderr=fe,
                    creationflags=flags, close_fds=True,
                )
        except Exception as exc:  # noqa: BLE001 - 起不来就如实报错，不谎报成功
            return JSONResponse({
                "ok": False, "engine": "panel_v2", "ts": ts, "helper_pid": None,
                "detail": "起重启 helper 失败：%s: %s" % (type(exc).__name__, exc),
            }, status_code=503)

        return JSONResponse({
            "ok": True, "engine": "panel_v2", "ts": ts, "helper_pid": int(proc.pid),
            "detail": "8810 将在约 2 秒后重启，就绪后本页自动刷新（不可用窗口约 3–6 秒）",
        })

    # ------------------------------------------------------------ 插件静态文件
    @app.get("/plugins/{plugin_id}/{asset_path:path}")
    def plugin_asset(plugin_id: str, asset_path: str) -> FileResponse:
        record = by_id.get(plugin_id)
        if record is None or record.manifest is None or not record.enabled:
            raise StarletteHTTPException(status_code=404, detail=f"plugin not found: {plugin_id}")
        allowed = asset_path == record.manifest.frontend.module or asset_path.startswith(ASSET_PREFIXES)
        if not allowed:
            raise StarletteHTTPException(status_code=404, detail="asset not exposed")
        base = record.manifest.directory.resolve()
        target = (base / asset_path).resolve()
        if base not in target.parents and target != base:
            raise StarletteHTTPException(status_code=404, detail="asset outside plugin dir")
        if not target.is_file():
            raise StarletteHTTPException(status_code=404, detail="asset not found")
        media_type, _ = mimetypes.guess_type(target.name)
        # 2026-10-27 修复「改了前端但页面不更新」：
        # 以前 FileResponse 走默认缓存策略，浏览器会拿着旧 detail.js 不放，
        # 导致后端已返回新字段、界面上却看不到（实测：drv 徽标已在 DOM、但旧 JS 不渲染）。
        # 改用 no-cache（而非 no-store）：仍允许缓存，但每次强校验 ETag/Last-Modified，
        # 文件变了立即追上，没变只回 304——比禁缓存便宜，也不会再出现“改了不生效”。
        return FileResponse(
            target, media_type=media_type or "application/octet-stream",
            headers={"Cache-Control": "no-cache, must-revalidate"})

    # ------------------------------------------------------------ 静态壳
    if wdir.is_dir():
        # 2026-11-04：静态资源强制回源校验。
        #   原来直接 `StaticFiles(...)`，响应不带 Cache-Control，浏览器按启发式自己缓存 js；
        #   改了 v2_note.js / shell.js 后用户刷新页面仍拿旧文件（2026-11-02 已出过同样的事）。
        #   这些文件名不带 hash，又要求改完立即生效，只能每次都回源（未变化时只回 304，代价很小）。
        class _RevalidateStatic(StaticFiles):
            async def get_response(self, path, scope):
                resp = await super().get_response(path, scope)
                resp.headers["Cache-Control"] = "no-cache, must-revalidate"
                return resp

        app.mount("/static", _RevalidateStatic(directory=str(wdir)), name="static")
        shared_dir = wdir / "shared"
        if shared_dir.is_dir():
            app.mount("/web/shared", _RevalidateStatic(directory=str(shared_dir)), name="web_shared")

        # 2026-12-03 批 2b：8810 不再挂载旧仓 `engine/web`（`/` 与 `/legacy`）。
        # K 线弹窗 8 个脚本与复盘图表 `review_chart.js` 已收编进对应插件目录，
        # 由 `/plugins/{plugin_id}/frontend/*` 直接提供；`engine/web` 原目录保留在磁盘作为历史回滚面。
        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            """首页 = v2 壳（`app/web/shell.html`）。"""
            return FileResponse(wdir / "shell.html", media_type="text/html; charset=utf-8")

        @app.get("/v2/", include_in_schema=False)
        @app.get("/v2", include_in_schema=False)
        def v2_shell() -> FileResponse:
            return FileResponse(wdir / "shell.html", media_type="text/html; charset=utf-8")
    else:
        logger.warning("前端目录不存在，静态壳未挂载: %s", wdir)

        @app.get("/", include_in_schema=False)
        def index_missing() -> JSONResponse:
            return JSONResponse({"error": "shell missing", "web_dir": str(wdir)}, status_code=503)

    # ------------------------------------------------------------ 插件异常包装
    @app.middleware("http")
    async def plugin_guard(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/p/"):
            return await call_next(request)
        parts = path.split("/")
        plugin_id = parts[3] if len(parts) > 3 else "unknown"
        record = by_id.get(plugin_id)
        timeout = (record.timeout_ms if record else 5000) / 1000
        try:
            return await asyncio.wait_for(call_next(request), timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning("插件 %s 超时 %.0fms", plugin_id, timeout * 1000)
            return JSONResponse(
                {"error": f"plugin:{plugin_id}", "detail": f"timeout after {int(timeout * 1000)}ms"},
                status_code=504,
            )
        except FileNotFoundError as exc:
            # 2026-11-15：数据文件/库缺失不是代码错，是“数据不可用”——统一 503。
            # 与各插件自己 raise HTTPException(503) 的语义对齐（前端按“缺数据”展示，不弹故障）。
            logger.warning("插件 %s 缺数据: %s", plugin_id, exc)
            return JSONResponse(
                {"error": f"plugin:{plugin_id}", "detail": f"数据不可用: {exc}"[:500]},
                status_code=503,
            )
        except PermissionError as exc:
            if str(exc).startswith("SimReadOnly"):
                return JSONResponse(
                    {"ok": False, "error": "sim_read_only", "detail": str(exc)[:500]},
                    status_code=409,
                )
            logger.exception("插件 %s 权限拒绝", plugin_id)
            return JSONResponse(
                {"error": f"plugin:{plugin_id}", "detail": f"{type(exc).__name__}: {exc}"[:500]},
                status_code=500,
            )
        except Exception as exc:  # noqa: BLE001 - 插件错误统一包装成 500
            logger.exception("插件 %s 处理失败", plugin_id)
            return JSONResponse(
                {"error": f"plugin:{plugin_id}", "detail": f"{type(exc).__name__}: {exc}"[:500]},
                status_code=500,
            )

    @app.middleware("http")
    async def _sim_clock_middleware(request: Request, call_next):
        """可插拔时光机请求级时钟绑定（CONTRACT §4.13）。

        仅当 `sim.clock_resolve` 钩子已注册且请求带 `X-Sim-Session`/`X-Sim-Date` 或
        `sim_session`/`sim_date` 时激活；`/api/p/sim/` 自身会话控制请求不挂帷幕与写闸门。
        """
        path = request.url.path
        if not path.startswith("/api/") or path == "/api/p/sim" or path.startswith("/api/p/sim/"):
            return await call_next(request)
        resolver = get_hook("sim.clock_resolve")
        if not callable(resolver):
            return await call_next(request)

        headers = request.headers
        qparams = request.query_params
        sim_session = (headers.get("x-sim-session") or qparams.get("sim_session") or "").strip()
        sim_date = (headers.get("x-sim-date") or qparams.get("sim_date") or "").strip()
        if not sim_session and not sim_date:
            sim_universe = (headers.get("x-sim-universe") or qparams.get("sim_universe") or "").strip()
            if not sim_universe:
                return await call_next(request)
            token = sim_clock.set_sim_context(
                sim_clock.SimContext(mode="live", session_id=sim_universe)
            )
            try:
                return await call_next(request)
            finally:
                sim_clock.reset_sim_context(token)

        sim_params = {
            "session_id": sim_session,
            "as_of_date": sim_date,
            "as_of_time": (headers.get("x-sim-time") or qparams.get("sim_time") or "").strip(),
            "reveal": (headers.get("x-sim-reveal") or qparams.get("sim_reveal") or "").strip(),
            "blind": (headers.get("x-sim-blind") or qparams.get("sim_blind") or "").strip(),
            "path": path,
            "method": request.method,
        }
        try:
            raw_ctx = resolver(sim_params)
        except Exception as exc:  # noqa: BLE001 - 显式请求回放但解析失败时 Fail-Closed
            logger.warning("sim.clock_resolve 解析失败 %s: %s", path, exc)
            return JSONResponse(
                {
                    "ok": False,
                    "error": "sim_clock_error",
                    "detail": f"时光机时钟解析失败: {type(exc).__name__}: {exc}"[:500],
                },
                status_code=503,
            )

        sim_ctx = sim_clock.coerce_sim_context(raw_ctx)
        if sim_ctx is None or sim_ctx.mode != "replay":
            return await call_next(request)

        if path.rstrip("/") in _SIM_BLOCKED_CONTROL_PATHS:
            return JSONResponse(
                {
                    "ok": False,
                    "error": "sim_read_only",
                    "detail": "回放态禁止触发实盘控制面操作",
                },
                status_code=409,
            )

        token = sim_clock.set_sim_context(sim_ctx)
        try:
            return await call_next(request)
        finally:
            sim_clock.reset_sim_context(token)

    app.state.panel_v2 = {
        "core_version": CORE_VERSION,
        "plugins_dir": str(pdir),
        "web_dir": str(wdir),
        "records": {r.id: r for r in records},
    }

    return app


app = create_app()
