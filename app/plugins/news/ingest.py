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

_lock = threading.Lock()
_last = {"started_at": 0.0}
_BINDER = CtxBinder("news_ingest_ctx")
_CTX_VAR = _BINDER._var


def bind_ctx(ctx: Any) -> None:
    _BINDER.bind(ctx)


def _active_ctx(ctx: Any = None) -> Any:
    return _BINDER.active(ctx)


def cooldown_left() -> int:
    with _lock:
        left = COOLDOWN_S - (time.time() - _last["started_at"])
    return max(0, int(round(left)))


def _log(active_ctx: Any, trigger: str, ok: bool, ms: int, rc: int, note: str = "") -> None:
    appender = getattr(active_ctx, "data_append_text", None) if active_ctx is not None else None
    if not callable(appender):
        return
    try:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        appender("news_ingest.log", f"{ts} trigger={trigger:<6s} ok={1 if ok else 0} ms={ms} rc={rc}{(' ' + note) if note else ''}\n")
    except Exception:  # noqa: BLE001
        pass


def run(trigger: str = "manual", ctx: Any = None) -> dict[str, Any]:
    trigger = trigger if trigger in TRIGGERS else "manual"
    left = cooldown_left()
    if left > 0:
        return {"ok": False, "reason": "cooldown", "retry_after": left, "http": 429, "trigger": trigger}

    entry = paths.WS / "projects" / "news-events" / "run_ingest.py"
    if not entry.is_file():
        return {"ok": False, "reason": "missing", "trigger": trigger, "detail": f"采集侧入口不存在：{entry}"}

    active_ctx = _active_ctx(ctx)
    runner = getattr(active_ctx, "run_subprocess", None) if active_ctx is not None else None
    if not callable(runner):
        return {"ok": False, "reason": "failed", "trigger": trigger, "detail": "news 插件上下文未就绪（缺少 run_subprocess 通道）"}

    with _lock:
        _last["started_at"] = time.time()

    t0 = time.time()
    try:
        res_proc = runner("news_ingest", timeout_s=TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        ms = int((time.time() - t0) * 1000)
        _log(active_ctx, trigger, False, ms, -2, type(exc).__name__)
        return {"ok": False, "reason": "failed", "ms": ms, "trigger": trigger, "detail": f"{type(exc).__name__}: {exc}"}

    ms = int(round(res_proc.get("duration_ms") or ((time.time() - t0) * 1000)))
    if res_proc.get("timed_out"):
        _log(active_ctx, trigger, False, ms, -1, "timeout")
        return {"ok": False, "reason": "timeout", "ms": ms, "trigger": trigger, "detail": f"抓取超过 {int(TIMEOUT_S)} 秒仍未返回（后台可能还在跑，稍后看数据是否更新）"}

    rc = res_proc.get("returncode")
    ok = bool(res_proc.get("ok")) and rc == 0
    _log(active_ctx, trigger, ok, ms, int(rc if rc is not None else -1))
    res: dict[str, Any] = {"ok": ok, "ms": ms, "returncode": rc, "trigger": trigger}
    if not ok:
        res["reason"] = "failed"
        res["detail"] = ((res_proc.get("stderr") or "").strip() or (res_proc.get("stdout") or "").strip())[-600:] or f"退出码 {rc}"
    return res
