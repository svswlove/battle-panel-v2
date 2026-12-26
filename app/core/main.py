"""核心应用：启动、插件扫描、路由挂载、健康检查、静态壳（只做总线，不认识业务域）。"""
from __future__ import annotations

import asyncio, contextlib, logging, mimetypes, os, subprocess, sys, time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import paths, sim_clock, themes as theme_store
from app.core.contract import (
    CORE_VERSION, ContractError, Manifest, get_hook, load_manifest,
    load_plugin, register_hook, resolve_plugin_order,
)

logger = logging.getLogger("panel_v2.core")
ASSET_PREFIXES: tuple[str, ...] = ("frontend/", "assets/")
_SIM_BLOCKED_CONTROL_PATHS: frozenset[str] = frozenset({
    "/api/notify/enqueue", "/api/notify/test", "/api/news/ingest",
    "/api/shell/run-script", "/api/shell/restart",
    "/api/ai/hosts/select", "/api/ai/runs", "/api/themes/import",
})
QMT312_DIR = paths.WS / "envs" / "qmt312"


def _launcher_python() -> str:
    for cand in (QMT312_DIR / "Scripts" / "python.exe", QMT312_DIR / "python.exe"):
        if cand.exists():
            return str(cand)
    return sys.executable


@dataclass
class PluginRecord:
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
        return {"id": self.id, "ok": self.ok, "error": self.error, "load_ms": self.load_ms, "enabled": self.enabled}

    def listing(self) -> dict[str, Any] | None:
        return None if self.manifest is None else {**self.manifest.public(), "ok": self.ok, "error": self.error}


def discover_plugin_dirs(plugins_dir: Path) -> list[Path]:
    if not plugins_dir.is_dir():
        return []
    return [c for c in sorted(plugins_dir.iterdir(), key=lambda p: p.name) if c.is_dir() and (c / "plugin.json").is_file()]


def _load_all(plugins_dir: Path) -> list[PluginRecord]:
    records: list[PluginRecord] = []
    enabled_items: list[tuple[Path, Manifest, float]] = []
    ms = lambda t0: round((time.perf_counter() - t0) * 1000, 2)

    for directory in discover_plugin_dirs(plugins_dir):
        started = time.perf_counter()
        try:
            manifest = load_manifest(directory)
        except ContractError as exc:
            logger.warning("插件 %s manifest 校验失败: %s", directory.name, exc)
            records.append(PluginRecord(id=directory.name, ok=False, error=str(exc), load_ms=ms(started)))
            continue
        if not manifest.enabled:
            records.append(PluginRecord(id=manifest.id, ok=True, load_ms=ms(started), manifest=manifest, timeout_ms=manifest.backend.timeout_ms, enabled=False))
            continue
        enabled_items.append((directory, manifest, started))

    dir_by_id = {m.id: d for d, m, _ in enabled_items}
    started_by_id = {m.id: s for _, m, s in enabled_items}
    ordered, dep_errors = resolve_plugin_order([m for _, m, _ in enabled_items])
    fail = lambda m, err: records.append(PluginRecord(id=m.id, ok=False, error=err, load_ms=ms(started_by_id[m.id]), manifest=m, timeout_ms=m.backend.timeout_ms))

    for pid, err_msg in sorted(dep_errors.items()):
        logger.warning("插件 %s 依赖校验失败: %s", pid, err_msg)
        fail(next(item for _, item, _ in enabled_items if item.id == pid), err_msg)

    failed_ids: set[str] = set(dep_errors)
    for manifest in ordered:
        pid = manifest.id
        if (failed_dep := next((d for d in manifest.depends if d in failed_ids), None)) is not None:
            err_msg = f"前置依赖 {failed_dep} 加载失败"
            logger.warning("插件 %s 跳过加载: %s", pid, err_msg)
            failed_ids.add(pid)
            fail(manifest, err_msg)
            continue
        try:
            loaded = load_plugin(dir_by_id[pid])
        except ContractError as exc:
            logger.warning("插件 %s 加载失败: %s", pid, exc)
            failed_ids.add(pid)
            fail(manifest, str(exc))
            continue
        records.append(PluginRecord(
            id=manifest.id, ok=True, load_ms=loaded.load_ms, manifest=loaded.manifest,
            timeout_ms=loaded.manifest.backend.timeout_ms, router=loaded.router, root_router=loaded.root_router,
        ))
    return sorted(records, key=lambda r: r.id)


def _sim_ro_resp(detail: str) -> JSONResponse: return JSONResponse({"ok": False, "error": "sim_read_only", "detail": detail}, status_code=409)
def _err_resp(detail: str, status_code: int = 400, **extra: Any) -> JSONResponse: return JSONResponse({"ok": False, "detail": detail, **extra}, status_code=status_code)


async def _json_dict(request: Request) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return None, _err_resp("需要 JSON 体")
    return (body, None) if isinstance(body, dict) else (None, _err_resp("需要 JSON 对象"))


async def _json_opt(request: Request) -> dict[str, Any] | None:
    try:
        return body if isinstance(body := await request.json(), dict) else None
    except Exception:  # noqa: BLE001
        return None


def _mount_static_and_shell(app: FastAPI, wdir: Path) -> None:
    if not wdir.is_dir():
        logger.warning("前端目录不存在，静态壳未挂载: %s", wdir)
        app.add_api_route("/", lambda: JSONResponse({"error": "shell missing", "web_dir": str(wdir)}, status_code=503), methods=["GET"], include_in_schema=False)
        return

    class _RevalidateStatic(StaticFiles):
        async def get_response(self, path, scope):
            resp = await super().get_response(path, scope)
            resp.headers["Cache-Control"] = "no-cache, must-revalidate"
            return resp

    app.mount("/static", _RevalidateStatic(directory=str(wdir)), name="static")
    if (shared_dir := wdir / "shared").is_dir():
        app.mount("/web/shared", _RevalidateStatic(directory=str(shared_dir)), name="web_shared")
    shell_resp = lambda: FileResponse(wdir / "shell.html", media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    for p in ("/", "/v2/", "/v2"):
        app.add_api_route(p, shell_resp, methods=["GET"], include_in_schema=False)


def create_app(plugins_dir: Path | str | None = None, web_dir: Path | str | None = None) -> FastAPI:
    pdir = Path(plugins_dir) if plugins_dir is not None else paths.PLUGINS_DIR
    wdir = Path(web_dir) if web_dir is not None else paths.WEB_DIR
    mcp_holder: list[Any] = [None]

    @contextlib.asynccontextmanager
    async def _lifespan(_app: FastAPI):
        from app.core import news_scheduler as _ns, notify as _notify, prewarm as _prewarm  # noqa: PLC0415
        _notify.start()
        _prewarm.start(_app)
        _ns.start()
        if os.environ.get("PANEL_V2_FEED", "0") == "1" and callable(fn := get_hook("feed.start")):
            fn()
            logger.info("PANEL_V2_FEED=1，feed provider 已启动")
        lq_env = os.environ.get("PANEL_V2_LIVE_QUOTES")
        if ((lq_env == "1") or (lq_env != "0" and os.environ.get("PANEL_V2_FEED", "0") == "1")) and callable(fn := get_hook("live_quotes.start")):
            fn()
            logger.info("live_quotes provider 后台行情中枢已启动")
        async with contextlib.AsyncExitStack() as stack:
            if mcp_holder[0] is not None:
                await stack.enter_async_context(mcp_holder[0].lifespan(_app))
            try:
                yield
            finally:
                for stop_fn in (_ns.stop, _prewarm.stop, get_hook("live_quotes.stop"), get_hook("feed.stop")):
                    if callable(stop_fn):
                        with contextlib.suppress(Exception):
                            stop_fn()

    app = FastAPI(title="作战面板 v2", version=CORE_VERSION, docs_url="/api/docs", redoc_url=None, lifespan=_lifespan)

    @app.middleware("http")
    async def _csrf_origin_guard(request: Request, call_next):
        if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
            allowed = {"localhost", "127.0.0.1", "::1", "testserver"}
            if (origin := request.headers.get("origin")) is not None:
                if urlparse(origin).hostname not in allowed:
                    return JSONResponse({"error": "csrf_origin_rejected", "origin": origin[:120]}, status_code=403)
            elif (referer := request.headers.get("referer")) is not None:
                if urlparse(referer).hostname not in allowed:
                    return JSONResponse({"error": "csrf_referer_rejected", "referer": referer[:120]}, status_code=403)
        return await call_next(request)

    from app.core import ai_ask, ai_mcp, ai_review, contract as _contract, live_quotes as _lq, news_scheduler as _ns, notify, prewarm as _prewarm, quotes_protocol as _qp, real_ledger  # noqa: PLC0415

    _qp.clear_provider_hooks(_contract._HOOKS)
    register_hook("real_ledger.for_code", real_ledger.get_code_snapshot)

    records = _load_all(pdir)
    by_id: dict[str, PluginRecord] = {r.id: r for r in records}
    claimed: dict[str, str] = {}

    def _mount_root_router(rtr: APIRouter, pid: str) -> None:
        for route in rtr.routes:
            if path := getattr(route, "path", ""):
                full = "/api" + path
                if (prev := claimed.get(full)) and prev != pid:
                    raise RuntimeError(f"根路径冲突：{full} 已被插件 {prev} 注册（{pid}）")
                claimed[full] = pid
        app.include_router(rtr, prefix="/api")
        logger.info("已挂载插件 %s -> /api（根路径，%d 个路由）", pid, len(rtr.routes))

    for record in records:
        if not (record.ok and record.enabled and record.router is not None):
            continue
        if (record.manifest.backend.mount or "plugin").lower() == "root":
            _mount_root_router(record.router, record.id)
        else:
            app.include_router(record.router, prefix=f"/api/p/{record.id}")
            logger.info("已挂载插件 %s -> /api/p/%s", record.id, record.id)
            if record.root_router is not None:
                _mount_root_router(record.root_router, record.id)

    loaded_ids = [r.id for r in records if r.ok and r.enabled]

    @app.exception_handler(FileNotFoundError)
    async def _file_not_found(request: Request, exc: FileNotFoundError):
        logger.warning("缺数据 %s: %s", request.url.path, exc)
        return JSONResponse({"error": "resource_unavailable", "detail": f"数据不可用: {exc}"[:500]}, status_code=503)

    app.add_api_route("/api/health", lambda: {"ok": True, "version": CORE_VERSION, "plugins": loaded_ids}, methods=["GET"])
    app.add_api_route("/api/prewarm/status", lambda: {"ok": True, **_prewarm.status_snapshot()}, methods=["GET"])
    app.add_api_route("/_plugins", lambda: {"core_version": CORE_VERSION, "plugins": [r.listing() for r in records if r.listing() is not None], "errors": [{"id": r.id, "error": r.error} for r in records if not r.ok]}, methods=["GET"])
    app.add_api_route("/_plugins/health", lambda: {"ok": all(r.ok for r in records), "core_version": CORE_VERSION, "plugins": [r.health() for r in records]}, methods=["GET"])
    app.add_api_route("/api/notify/status", notify.status, methods=["GET"])
    app.add_api_route("/api/notify/list", lambda n=50: {"ok": True, "items": notify.recent(int(n))}, methods=["GET"])
    app.add_api_route("/api/notify/receipt", lambda key="": {"ok": True, "key": key, "status": "unknown", **((notify.receipt(key) if key else None) or {})}, methods=["GET"])
    app.add_api_route("/api/news/schedule", _ns.status_snapshot, methods=["GET"])

    @app.get("/api/themes")
    def list_themes() -> dict[str, Any]:
        items, invalid, _ = theme_store.discover_theme_packs(wdir)
        return {"ok": True, "themes": items, "invalid": invalid}

    @app.post("/api/themes/import")
    async def import_theme_pack(request: Request, allow_js: bool = False) -> JSONResponse:
        if sim_clock.is_replay(): return _sim_ro_resp("回放态禁止导入主题包")
        status, body = theme_store.import_theme_zip(await request.body(), wdir, allow_js=allow_js)
        return JSONResponse(body, status_code=status)

    @app.delete("/api/themes/{pack_id}")
    def delete_theme_pack(pack_id: str) -> JSONResponse:
        if sim_clock.is_replay(): return _sim_ro_resp("回放态禁止删除主题包")
        status, body = theme_store.remove_user_theme(pack_id)
        return JSONResponse(body, status_code=status)

    def _serve_theme_asset(pack_id: str, asset_path: str) -> FileResponse:
        if (resp := theme_store.resolve_theme_asset_response(pack_id, asset_path, wdir)) is None:
            raise StarletteHTTPException(status_code=404, detail="theme asset not found")
        return resp

    for p in ("/themes/{pack_id}/{asset_path:path}", "/static/themes/packs/{pack_id}/{asset_path:path}"):
        app.add_api_route(p, _serve_theme_asset, methods=["GET"], include_in_schema=False)

    @app.get("/api/live_quotes/status")
    def live_quotes_status() -> dict[str, Any]:
        if not sim_clock.is_replay() and callable(fn := get_hook("live_quotes.status")):
            return {"ok": True, **fn()}
        return {"ok": True, **_lq.live_status()}

    @app.post("/api/notify/test")
    async def notify_test(request: Request) -> JSONResponse:
        if (await _json_opt(request) or {}).get("confirm") is not True:
            return _err_resp('需要 {"confirm": true} 二次确认')
        return JSONResponse(notify.test_send())

    @app.post("/api/notify/enqueue")
    async def notify_enqueue(request: Request) -> JSONResponse:
        body, err = await _json_dict(request)
        if err is not None:
            return err
        if not (title := str(body.get("title") or "").strip()):
            return _err_resp("缺 title")
        res = notify.enqueue(
            str(body.get("event") or "ALERT"), title, str(body.get("body") or ""),
            dedup_key=(str(body["dedup_key"]) if body.get("dedup_key") else None),
            level=str(body.get("level") or "info"),
        )
        try:
            wait_s = float(body.get("wait") or 0)
        except (TypeError, ValueError):
            wait_s = 0.0
        if res.get("ok") and (key := res.get("key")) and wait_s > 0:
            deadline = time.time() + min(wait_s, 5.0)
            while time.time() < deadline:
                if rc := notify.receipt(key):
                    res.update({k: rc.get(k) for k in ("status", "msg_id", "msg_ts", "sent_at")})
                    break
                await asyncio.sleep(0.1)
        res.setdefault("status", "queued" if res.get("ok") else "failed")
        return JSONResponse(res)

    _BRIDGE_STATUS = {"RUN_NOT_FOUND": 404, "SLOT_BUSY": 409, "CONFLICT": 409, "FORMAL_REVIEW_EXISTS": 409, "CONTENT_SHRINK_GUARD": 409, "HOST_UNAVAILABLE": 503}

    async def _bridge_call(fn: Any, *args: Any, ro_msg: str | None = None, block_blind: bool = False) -> JSONResponse:
        if ro_msg and sim_clock.is_replay(): return _sim_ro_resp(ro_msg)
        if block_blind and ai_ask.is_blind_replay(): return JSONResponse({"ok": False, "error": "sim_blind_blocked", "detail": "双盲训练模式禁止调用 AI，避免剧透历史走势"}, status_code=409)
        try:
            res = await asyncio.to_thread(fn, *args)
        except Exception as exc:  # noqa: BLE001
            code = str(getattr(exc, "code", "") or "")
            if code:
                payload = exc.to_dict() if hasattr(exc, "to_dict") else {"ok": False, "error_code": code, "error": str(exc)}
                return JSONResponse({**payload, "detail": payload.get("detail") or payload.get("error") or str(exc)}, status_code=_BRIDGE_STATUS.get(code, 400))
            return _err_resp(str(exc), 400)
        if isinstance(res, dict) and not res.get("ok"):
            return JSONResponse({**res, "detail": res.get("detail") or res.get("error") or res.get("reason") or res.get("error_code")}, status_code=_BRIDGE_STATUS.get(str(res.get("error_code") or ""), 400))
        return JSONResponse(res)

    async def _run_json_post(request: Request, fn: Any, ro_msg: str | None = None, *, to_thread: bool = False) -> JSONResponse:
        if ro_msg and sim_clock.is_replay(): return _sim_ro_resp(ro_msg)
        body, err = await _json_dict(request)
        if err is not None: return err
        try: return JSONResponse(await asyncio.to_thread(fn, body) if to_thread else fn(body))
        except Exception as exc: return _err_resp(str(exc))  # noqa: BLE001

    def _make_json_ep(fn: Any, ro_msg: str | None = None, *, to_thread: bool = False):
        async def _ep(request: Request) -> JSONResponse: return await _run_json_post(request, fn, ro_msg, to_thread=to_thread)
        return _ep

    @app.get("/api/ai/hosts")
    async def ai_hosts_get() -> JSONResponse: return await _bridge_call(ai_review.get_hosts_snapshot)

    @app.post("/api/ai/hosts/select")
    async def ai_hosts_select(request: Request) -> JSONResponse:
        if sim_clock.is_replay(): return _sim_ro_resp("回放态禁止修改 AI 宿主偏好")
        body, err = await _json_dict(request)
        return err if err is not None else await _bridge_call(ai_review.select_host_and_locator, body)

    @app.post("/api/ai/runs")
    async def ai_runs_create(request: Request) -> JSONResponse:
        if ai_ask.is_blind_replay(): return JSONResponse({"ok": False, "error": "sim_blind_blocked", "detail": "双盲训练模式禁止调用 AI，避免剧透历史走势"}, status_code=409)
        if sim_clock.is_replay(): return _sim_ro_resp("回放态禁止派发 AI 工单")
        body, err = await _json_dict(request)
        return err if err is not None else await _bridge_call(ai_review.dispatch_bridge_run, body)

    @app.get("/api/ai/runs/{run_id}")
    async def ai_runs_get(run_id: str) -> JSONResponse: return await _bridge_call(ai_review.poll_bridge_run, run_id)

    @app.post("/api/ai/runs/{run_id}/commit")
    async def ai_runs_commit(run_id: str, request: Request) -> JSONResponse:
        return _sim_ro_resp("回放态禁止提交 AI 工单产物") if sim_clock.is_replay() else await _bridge_call(ai_review.commit_bridge_run, run_id, await _json_opt(request) or {})

    @app.post("/api/ai/runs/{run_id}/cancel")
    async def ai_runs_cancel(run_id: str) -> JSONResponse: return await _bridge_call(ai_review.cancel_bridge_run, run_id, ro_msg="回放态禁止取消 AI 工单")

    @app.get("/api/ai/review/prompt")
    def ai_review_prompt(date: str = "") -> JSONResponse:
        if ai_ask.is_blind_replay(): return JSONResponse({"ok": False, "error": "sim_blind_blocked", "detail": "双盲训练模式禁止读取实盘复盘包"}, status_code=409)
        try: return JSONResponse(ai_review.build_review_prompt_bundle(date or None))
        except Exception as exc: return _err_resp(str(exc))  # noqa: BLE001

    app.include_router(ai_ask.router)
    mcp_holder[0] = ai_mcp.mount_mcp(app)

    @app.get("/api/real_ledger")
    def real_ledger_get() -> JSONResponse:
        try: return JSONResponse(real_ledger.get_ledger())
        except Exception as exc: return _err_resp(str(exc))  # noqa: BLE001

    @app.post("/api/real_ledger/parse")
    async def real_ledger_parse(request: Request) -> JSONResponse:
        body, err = await _json_dict(request)
        if err is not None:
            return err
        try:
            text, mode, img = str(body.get("text") or ""), str(body.get("mode") or "auto"), str(body.get("image_data_url") or "")
            return JSONResponse(await asyncio.to_thread(real_ledger.parse_input, text, mode, img) if img else real_ledger.parse_input(text, mode))
        except RuntimeError as exc:
            return _err_resp(str(exc), 503)
        except Exception as exc:  # noqa: BLE001
            return _err_resp(str(exc))

    for path, ro_msg, fn in (
        ("/api/real_ledger/import", "回放态禁止写入真实账本", real_ledger.import_ledger),
        ("/api/real_ledger/delete", "回放态禁止修改真实账本", real_ledger.delete_entry),
        ("/api/real_ledger/batch_watchlist", "回放态禁止批量写入自选池", real_ledger.batch_add_watchlist),
        ("/api/news/schedule", "回放态禁止修改快讯自动抓取配置", lambda b: {"clamped": bool(w := _ns.save_config(b)[1]), "warnings": w, **_ns.status_snapshot()}),
    ):
        app.add_api_route(path, _make_json_ep(fn, ro_msg), methods=["POST"])

    @app.post("/api/shell/run-script")
    def shell_run_script(body: dict) -> JSONResponse:
        if not callable(fn := get_hook("ops.run_script")):
            return _err_resp("ops.run_script 钩子未就绪", 503)
        try:
            return JSONResponse(fn(str((body or {}).get("name") or "").strip()))
        except ValueError as exc:
            return _err_resp(str(exc))
        except RuntimeError as exc:
            return _err_resp(str(exc), 503)

    @app.post("/api/news/ingest")
    def news_ingest(body: dict | None = None) -> JSONResponse:
        if not callable(fn := get_hook("news.ingest")):
            return _err_resp("news.ingest 钩子未就绪", 503, reason="unavailable")
        res = fn(str((body or {}).get("trigger") or "manual").strip().lower())
        if isinstance(res, dict) and res.get("ok"):
            with contextlib.suppress(Exception):
                _ns.note_external_ingest(ok=True, ms=res.get("ms"))
        return JSONResponse(res)

    @app.post("/api/shell/restart")
    def shell_restart() -> JSONResponse:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        script = paths.PANEL_V2_DIR / "tools" / "restart_8810.ps1"
        if not script.is_file():
            return _err_resp(f"重启脚本缺失：{script}", 503, engine="panel_v2", ts=ts, helper_pid=None)
        ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        ps = ps if os.path.isfile(ps) else "powershell.exe"
        flags = (0x08000000 | 0x00000200) if os.name == "nt" else 0
        log_dir = paths.OUT_DIR / "logs"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            with (log_dir / "_restart_helper.out.log").open("ab") as fo, (log_dir / "_restart_helper.err.log").open("ab") as fe:
                proc = subprocess.Popen(  # noqa: S603
                    [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                    cwd=str(paths.PANEL_V2_DIR), stdin=subprocess.DEVNULL, stdout=fo, stderr=fe,
                    creationflags=flags, close_fds=True,
                )
        except Exception as exc:  # noqa: BLE001
            return _err_resp(f"起重启 helper 失败：{type(exc).__name__}: {exc}", 503, engine="panel_v2", ts=ts, helper_pid=None)
        return JSONResponse({"ok": True, "engine": "panel_v2", "ts": ts, "helper_pid": int(proc.pid), "detail": "8810 将在约 2 秒后重启，就绪后本页自动刷新（不可用窗口约 3–6 秒）"})

    @app.get("/plugins/{plugin_id}/{asset_path:path}")
    def plugin_asset(plugin_id: str, asset_path: str) -> FileResponse:
        record = by_id.get(plugin_id)
        if record is None or record.manifest is None or not record.enabled:
            raise StarletteHTTPException(status_code=404, detail=f"plugin not found: {plugin_id}")
        mod_rel = record.manifest.frontend.module
        if "\x00" in asset_path or "\\" in asset_path or ".." in asset_path.split("/") or not (asset_path == mod_rel or asset_path.startswith(ASSET_PREFIXES)):
            raise StarletteHTTPException(status_code=404, detail="asset not exposed")
        base = record.manifest.directory.resolve()
        target, mod_t = (base / asset_path).resolve(), ((base / mod_rel).resolve() if mod_rel else None)
        if not (((mod_t is not None and target == mod_t and base in target.parents) or any((base / p.rstrip("/")).resolve() in target.parents for p in ASSET_PREFIXES)) and target.is_file()):
            raise StarletteHTTPException(status_code=404, detail="asset not found")
        media_type, _ = mimetypes.guess_type(target.name)
        return FileResponse(target, media_type=media_type or "application/octet-stream", headers={"Cache-Control": "no-cache, must-revalidate"})

    _mount_static_and_shell(app, wdir)

    @app.middleware("http")
    async def plugin_guard(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/p/"):
            return await call_next(request)
        parts = path.split("/")
        pid = parts[3] if len(parts) > 3 else "unknown"
        timeout = (by_id[pid].timeout_ms if pid in by_id else 5000) / 1000
        try:
            return await asyncio.wait_for(call_next(request), timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning("插件 %s 超时 %.0fms", pid, timeout * 1000)
            return JSONResponse({"error": f"plugin:{pid}", "detail": f"timeout after {int(timeout * 1000)}ms"}, status_code=504)
        except FileNotFoundError as exc:
            logger.warning("插件 %s 缺数据: %s", pid, exc)
            return JSONResponse({"error": f"plugin:{pid}", "detail": f"数据不可用: {exc}"[:500]}, status_code=503)
        except PermissionError as exc:
            if str(exc).startswith("SimReadOnly"):
                return _sim_ro_resp(str(exc)[:500])
            logger.exception("插件 %s 权限拒绝", pid)
            return JSONResponse({"error": f"plugin:{pid}", "detail": f"{type(exc).__name__}: {exc}"[:500]}, status_code=500)
        except Exception as exc:  # noqa: BLE001
            logger.exception("插件 %s 处理失败", pid)
            return JSONResponse({"error": f"plugin:{pid}", "detail": f"{type(exc).__name__}: {exc}"[:500]}, status_code=500)

    @app.middleware("http")
    async def _sim_clock_middleware(request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/") or path == "/api/p/sim" or path.startswith("/api/p/sim/"):
            return await call_next(request)
        if not callable(resolver := get_hook("sim.clock_resolve")):
            return await call_next(request)
        h, q = request.headers, request.query_params
        g = lambda hk, qk: (h.get(hk) or q.get(qk) or "").strip()
        sim_session, sim_date = g("x-sim-session", "sim_session"), g("x-sim-date", "sim_date")
        if not sim_session and not sim_date:
            if not (sim_u := g("x-sim-universe", "sim_universe")):
                return await call_next(request)
            tok = sim_clock.set_sim_context(sim_clock.SimContext(mode="live", session_id=sim_u))
            try:
                return await call_next(request)
            finally:
                sim_clock.reset_sim_context(tok)
        try:
            raw_ctx = resolver({
                "session_id": sim_session, "as_of_date": sim_date,
                "as_of_time": g("x-sim-time", "sim_time"), "reveal": g("x-sim-reveal", "sim_reveal"),
                "blind": g("x-sim-blind", "sim_blind"), "path": path, "method": request.method,
            })
        except Exception as exc:  # noqa: BLE001
            logger.warning("sim.clock_resolve 解析失败 %s: %s", path, exc)
            return JSONResponse({"ok": False, "error": "sim_clock_error", "detail": f"时光机时钟解析失败: {type(exc).__name__}: {exc}"[:500]}, status_code=503)
        sim_ctx = sim_clock.coerce_sim_context(raw_ctx)
        if sim_ctx is None or sim_ctx.mode != "replay":
            return await call_next(request)
        norm_path = path.rstrip("/")
        if norm_path in _SIM_BLOCKED_CONTROL_PATHS or (request.method in {"POST", "PUT", "DELETE", "PATCH"} and norm_path.startswith("/api/ai/runs/")):
            return _sim_ro_resp("回放态禁止触发实盘控制面操作")
        tok = sim_clock.set_sim_context(sim_ctx)
        try:
            return await call_next(request)
        finally:
            sim_clock.reset_sim_context(tok)

    app.state.panel_v2 = {"core_version": CORE_VERSION, "plugins_dir": str(pdir), "web_dir": str(wdir), "records": {r.id: r for r in records}}
    return app


app = create_app()
