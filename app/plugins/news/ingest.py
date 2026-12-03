# -*- coding: utf-8 -*-
"""快讯库「立即抓取」（批 3b 由 app/core/news_ingest.py 下沉至 news 插件）。

通过核心受控通道运行白名单子进程 `news_ingest` 与写入插件目录日志 `news_ingest.log`：
- 60 秒服务端冷却（进程内单飞状态，刷新页面不能绕过）；
- 90 秒超时限制，超时/失败如实返回不静默；
- 不含直接子进程或直接写盘原语。
"""
from __future__ import annotations

import threading
import time
from contextvars import ContextVar
from datetime import datetime
from typing import Any

from app.core import paths

COOLDOWN_S = 60.0
TIMEOUT_S = 90.0
TRIGGERS = ("manual", "page", "schedule")

_lock = threading.Lock()
_last = {"started_at": 0.0}
_CTX_VAR: ContextVar[Any] = ContextVar("news_ingest_ctx", default=None)
_DEFAULT_CTX: Any = None


def bind_ctx(ctx: Any) -> None:
    """绑定插件上下文（由 news.backend.register(ctx) 在装载时注入）。"""
    global _DEFAULT_CTX
    _DEFAULT_CTX = ctx


def _active_ctx(ctx: Any = None) -> Any:
    return ctx or _CTX_VAR.get() or _DEFAULT_CTX


def cooldown_left() -> int:
    """剩余冷却秒数（0 = 可点）。"""
    with _lock:
        left = COOLDOWN_S - (time.time() - _last["started_at"])
    return max(0, int(round(left)))


def _log(active_ctx: Any, trigger: str, ok: bool, ms: int, rc: int, note: str = "") -> None:
    """追加一行触发日志到插件 output 目录 `news_ingest.log`。写失败不阻断抓取。"""
    appender = getattr(active_ctx, "data_append_text", None) if active_ctx is not None else None
    if not callable(appender):
        return
    try:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = "%s trigger=%-6s ok=%d ms=%d rc=%d%s\n" % (
            ts, trigger, 1 if ok else 0, ms, rc, (" " + note) if note else ""
        )
        appender("news_ingest.log", line)
    except Exception:  # noqa: BLE001 - 写日志失败不能阻断抓取
        pass


def run(trigger: str = "manual", ctx: Any = None) -> dict[str, Any]:
    """经 `ctx.run_subprocess('news_ingest')` 跑一次增量抓取。返回 dict，不抛。"""
    trigger = trigger if trigger in TRIGGERS else "manual"
    left = cooldown_left()
    if left > 0:
        return {"ok": False, "reason": "cooldown", "retry_after": left, "http": 429,
                "trigger": trigger}

    project_dir = paths.WS / "projects" / "news-events"
    if not (project_dir / "run_ingest.py").is_file():
        return {"ok": False, "reason": "missing", "trigger": trigger,
                "detail": "采集侧入口不存在：%s" % (project_dir / "run_ingest.py")}

    active_ctx = _active_ctx(ctx)
    runner = getattr(active_ctx, "run_subprocess", None) if active_ctx is not None else None
    if not callable(runner):
        return {"ok": False, "reason": "failed", "trigger": trigger,
                "detail": "news 插件上下文未就绪（缺少 run_subprocess 通道）"}

    with _lock:
        _last["started_at"] = time.time()

    t0 = time.time()
    try:
        res_proc = runner("news_ingest", timeout_s=TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        ms = int((time.time() - t0) * 1000)
        _log(active_ctx, trigger, False, ms, -2, type(exc).__name__)
        return {"ok": False, "reason": "failed", "ms": ms, "trigger": trigger,
                "detail": "%s: %s" % (type(exc).__name__, exc)}

    ms = int(round(res_proc.get("duration_ms") or ((time.time() - t0) * 1000)))
    if res_proc.get("timed_out"):
        _log(active_ctx, trigger, False, ms, -1, "timeout")
        return {"ok": False, "reason": "timeout", "ms": ms, "trigger": trigger,
                "detail": "抓取超过 %d 秒仍未返回（后台可能还在跑，稍后看数据是否更新）" % TIMEOUT_S}

    rc = res_proc.get("returncode")
    ok = bool(res_proc.get("ok")) and rc == 0
    out = (res_proc.get("stdout") or "").strip()
    err = (res_proc.get("stderr") or "").strip()
    _log(active_ctx, trigger, ok, ms, int(rc if rc is not None else -1))
    res: dict[str, Any] = {"ok": ok, "ms": ms, "returncode": rc, "trigger": trigger}
    if not ok:
        res["reason"] = "failed"
        res["detail"] = (err or out)[-600:] or "退出码 %s" % rc
    return res
