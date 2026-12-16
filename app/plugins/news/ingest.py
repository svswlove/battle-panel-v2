# -*- coding: utf-8 -*-
"""快讯库「立即抓取」（经核心受控通道运行白名单子进程 news_ingest，含 60s 冷却与 90s 超时）。"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any

from app.core import paths
from app.shared.plugin_kit import CtxBinder

COOLDOWN_S, TIMEOUT_S = 60.0, 90.0
TRIGGERS = ("manual", "page", "schedule")
_lock, _last = threading.Lock(), {"started_at": 0.0}
_BINDER = CtxBinder("news_ingest_ctx")
bind_ctx = _BINDER.bind

def cooldown_left() -> int:
    with _lock:
        return max(0, int(round(COOLDOWN_S - (time.time() - _last["started_at"]))))

def _log(active_ctx: Any, trigger: str, ok: bool, ms: int, rc: int, note: str = "") -> None:
    if not callable(appender := getattr(active_ctx, "data_append_text", None)):
        return
    try:
        appender("news_ingest.log", f"{datetime.now():%Y-%m-%d %H:%M:%S} trigger={trigger:<6s} ok={int(ok)} ms={ms} rc={rc}{(' ' + note) if note else ''}\n")
    except Exception:  # noqa: BLE001
        pass

def run(trigger: str = "manual", ctx: Any = None) -> dict[str, Any]:
    trigger = trigger if trigger in TRIGGERS else "manual"
    fail = lambda reason, detail="", **kw: {"ok": False, "reason": reason, "trigger": trigger, **({"detail": detail} if detail else {}), **kw}
    if (left := cooldown_left()) > 0:
        return fail("cooldown", retry_after=left, http=429)
    entry = paths.WS / "projects" / "news-events" / "run_ingest.py"
    if not entry.is_file():
        return fail("missing", f"采集侧入口不存在：{entry}")
    active_ctx = _BINDER.active(ctx)
    if not callable(runner := getattr(active_ctx, "run_subprocess", None)):
        return fail("failed", "news 插件上下文未就绪（缺少 run_subprocess 通道）")
    with _lock:
        _last["started_at"] = time.time()
    t0 = time.time()
    try:
        res_proc = runner("news_ingest", timeout_s=TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        ms = int((time.time() - t0) * 1000)
        _log(active_ctx, trigger, False, ms, -2, type(exc).__name__)
        return fail("failed", f"{type(exc).__name__}: {exc}", ms=ms)
    ms = int(round(res_proc.get("duration_ms") or ((time.time() - t0) * 1000)))
    if res_proc.get("timed_out"):
        _log(active_ctx, trigger, False, ms, -1, "timeout")
        return fail("timeout", f"抓取超过 {int(TIMEOUT_S)} 秒仍未返回（后台可能还在跑，稍后看数据是否更新）", ms=ms)
    rc = res_proc.get("returncode")
    ok = bool(res_proc.get("ok")) and rc == 0
    _log(active_ctx, trigger, ok, ms, int(rc if rc is not None else -1))
    if not ok:
        return fail("failed", ((res_proc.get("stderr") or "").strip() or (res_proc.get("stdout") or "").strip())[-600:] or f"退出码 {rc}", ms=ms, returncode=rc)
    return {"ok": True, "ms": ms, "returncode": rc, "trigger": trigger}
