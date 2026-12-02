# -*- coding: utf-8 -*-
"""快讯库「立即抓取」（2026-11-21 消息页新增，`POST /api/news/ingest`）。

## 为什么放在 core

「立即抓取」= 跑一次 `python -m news_events ingest`，属**起子进程**。插件侧有静态禁令
（`tools/cutover_gate.py` 扫 `app/plugins/**` 的 `subprocess.` / `Popen(`），
与 `/api/shell/restart`、`/api/shell/run-script` 同属进程生命周期职责，故由 core 提供。

## 口径（任务书 §2「立即抓取」）

- **不另写抓取逻辑**：只调采集侧已有命令 `news_events.cli ingest`；页码、限流、失败域隔离、
  水位全部归采集侧，本模块不碰。
- 60 秒冷却：冷却状态**记在服务端**（进程内），前端倒计时只是显示；刷新页面不能绕过。
- 失败不静默：返回 `ok:false` + `reason`，页面顶部原样报错。
- 超时 90 秒：正常增量 2–4 秒（两源各一页），90 秒是「卡死也不拖住请求线程」的网；
  到点只返回失败，**不杀已在跑的那次调用**（与 ops_run 同一条铁律，避免半提交态）。

## 返回

```json
{"ok": true,  "ms": 2314, "returncode": 0, "trigger": "manual"}
{"ok": false, "reason": "cooldown", "retry_after": 37, "http": 429}
{"ok": false, "reason": "timeout" | "missing" | "failed", "detail": "...", "ms": 90012}
```

页面判定数据是否更新**不看这里**：抓完重新读库（`MAX(source_ts)` + counts），
子进程返回值只用于报错。这样「按钮成功」与「数据真的变了」不会被混为一谈。

## 触发来源（trigger）

`trigger` 只有两个值，都会记进 `projects/panel-v2/data/panel_v2/logs/news_ingest.log`，方便以后算账：

| 值 | 谁触发 | 适用 |
|---|---|---|
| `manual` | 页面顶部「立即抓取」按钮 | 盘中想看最新，用户主动 |
| `page` | **页面打开时的兜底补救**（2026-11-21 夏天批准） | 仅在「采集掉队 >75 分钟」时静默跑一次 |
| `schedule` | **面板进程内定时器** `news_scheduler`（2026-11-21 接管计划任务） | 每 60s 判一次，`last_success_at` 落后 55 分钟才跑 |

兜底不是轮询：只在页面 mount 后判一次（`health.lag_collect_min > 75`），本页只试一次；
服务端 60 秒冷却仍是硬门，多标签/刷新都绕不过。日志行形如：

```
2026-11-21 15:02:11 trigger=page   ok=1 ms=2314 rc=0
2026-11-21 15:07:40 trigger=manual ok=1 ms=1980 rc=0
```
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from datetime import datetime

from app.core import paths

COOLDOWN_S = 60.0
TIMEOUT_S = 90.0
LOG_PATH = paths.OUT_DIR / "logs" / "news_ingest.log"
TRIGGERS = ("manual", "page", "schedule")
# Windows：不弹黑窗（与 main.py 重启 helper 同一取值）
_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

_lock = threading.Lock()
_last = {"started_at": 0.0}


def cooldown_left() -> int:
    """剩余冷却秒数（0 = 可点）。页面初次渲染用它给按钮定初态。"""
    with _lock:
        left = COOLDOWN_S - (time.time() - _last["started_at"])
    return max(0, int(round(left)))


def _log(trigger: str, ok: bool, ms: int, rc: int, note: str = "") -> None:
    """追加一行触发日志（算账用：页面兜底与人工点击各跑了多少次）。写不了不影响主流程。"""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write("%s trigger=%-6s ok=%d ms=%d rc=%d%s\n"
                     % (ts, trigger, 1 if ok else 0, ms, rc, (" " + note) if note else ""))
    except Exception:  # noqa: BLE001 - 写日志失败不能阻断抓取
        pass


def run(trigger: str = "manual") -> dict:
    """跑一次增量。同步等待（90s 上限）。返回 dict，不抛。"""
    trigger = trigger if trigger in TRIGGERS else "manual"
    left = cooldown_left()
    if left > 0:
        return {"ok": False, "reason": "cooldown", "retry_after": left, "http": 429,
                "trigger": trigger}

    project_dir = paths.WS / "projects" / "news-events"
    if not (project_dir / "run_ingest.py").is_file():
        return {"ok": False, "reason": "missing", "trigger": trigger,
                "detail": "采集侧入口不存在：%s" % (project_dir / "run_ingest.py")}

    with _lock:
        _last["started_at"] = time.time()

    t0 = time.time()
    cmd = [sys.executable, "-X", "utf8", "-m", "news_events", "ingest"]
    try:
        proc = subprocess.run(  # noqa: S603 - 固定命令与固定 cwd，无用户输入拼接
            cmd, cwd=str(project_dir), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=TIMEOUT_S,
            creationflags=_CREATE_NO_WINDOW, check=False,
        )
    except subprocess.TimeoutExpired:
        ms = int((time.time() - t0) * 1000)
        _log(trigger, False, ms, -1, "timeout")
        return {"ok": False, "reason": "timeout", "ms": ms, "trigger": trigger,
                "detail": "抓取超过 %d 秒仍未返回（后台可能还在跑，稍后看数据是否更新）" % TIMEOUT_S}
    except Exception as exc:  # noqa: BLE001 - 起不来如实报，不谎报已触发
        ms = int((time.time() - t0) * 1000)
        _log(trigger, False, ms, -2, type(exc).__name__)
        return {"ok": False, "reason": "failed", "ms": ms, "trigger": trigger,
                "detail": "%s: %s" % (type(exc).__name__, exc)}

    ms = int((time.time() - t0) * 1000)
    ok = proc.returncode == 0
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    _log(trigger, ok, ms, proc.returncode)
    res = {"ok": ok, "ms": ms, "returncode": proc.returncode, "trigger": trigger}
    if not ok:
        res["reason"] = "failed"
        # 采集侧日志同时写 stdout/stderr，失败时把尾巴带上，页面顶部直接能看
        res["detail"] = (err or out)[-600:] or "退出码 %s" % proc.returncode
    return res
