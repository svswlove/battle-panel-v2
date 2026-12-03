# -*- coding: utf-8 -*-
"""news_scheduler.py · 面板进程内的快讯采集定时器（2026-11-21）

## 为什么有它

`NewsEvents_Hourly` 计划任务 2026-11-21 起连续五轮不触发（`NumberOfMissedRuns=5`，
`LastRunTime` 停在上一次手动执行），任务计划运行日志默认关闭、拿不到原因码。
采集不能靠一个查不出原因的调度器，所以把**触发**搬进面板进程：8810 活着就有人管采集。

## 口径（夏天 2026-11-21 定，写死不要改）

1. **按间隔判，不按整点**：每 `INTERVAL_S`(60s) 醒一次，条件成立才跑——`now - last_success_at >= 55 分钟`。
   进程随时可能启动/重启，整点硬触发会漏掉「刚过整点才起来」这种最常见的情况。
2. **复用 `news_ingest.run(trigger="schedule")`**，不另写抓取；日志里 `schedule` 与 `manual` / `page` 分开。
3. **启动后先等 `BOOT_DELAY_S`(3 分钟)** 再进第一轮：避开「刚开机页面也刚打开」时和页面兜底撞车。
4. **失败不抛、不轰炸**：一轮失败只记日志，下一轮至少隔 `RETRY_GAP_S`(5 分钟) 再试；
   健康位（`source_state.status`）与页面顶部黄条是给人看的唯一出口。
5. **三道闸并存**：本线程的 55 分钟守卫 + 页面兜底（75 分钟、本页一次）+ 服务端 60 秒冷却。
   任何一道挡住都不算错——挡住重复比补跑一次更值钱。

## 判据取哪个源的时间（2026-11-21 修：MAX → MIN）

`source_state` 每源一行，这里取 **`MIN(last_success_at)`**——取**最早**那个。

为什么不是 MAX：取 MAX 的意思是「只要有一源刚成功就算新鲜」，那么东财连挂、财联社正常时，
守卫永远不会触发，东财可以默默挂一整天——这正是要消灭的静默故障（与计划任务那次同源）。
取 MIN 后，正常时两源时刻接近、行为不变；单源挂掉时 MIN 会变旧，重试自然发生。

## 重试间隔（900s）与它什么时候生效

- 平时（两源都正常）**不设额外间隔**，完全靠 55 分钟陈旧门槛——正常节奏就是 55 分钟一轮。
- **只在「有失败迹象」时启用 `RETRY_GAP_S`(900s)**：某源 `status=degraded` 或 `consecutive_failures>0`
  （源侧已失败），或上一轮本线程自己跑挂了（网络抖动等）。
- 为什么是 15 分钟：加了 MIN 之后，一个长期挂掉的源会每轮都让守卫成立；若还按 5 分钟重试，
  等于对东财每小时打 12 次——长故障期间完全没必要，且东财是 IP 级风控面。

## 三种情况的触发行为

| 两源状态 | `MIN(last_success)` | 额外间隔 | 行为 |
|---|---|---|---|
| 都正常 | 两源都很新 | 不启用 | 55 分钟一次，正常节奏 |
| 单源挂（如 em 连挂、cls 正常） | 被挂的那源拉旧 | 900s | 跟不上 55 分钟就重试，但至少隔 15 分钟；持续挂则每 15 分钟试一次，不轰炸 |
| 双源挂 / 从未成功 | 很旧（或 None） | 900s | 同上；`health` 会同时标 degraded，页面黄条亮 |

## 边界

- 不改采集侧（`projects/news-events`）任何逻辑；不碰页面插件；
- 线程是 daemon，`stop()` 幂等，随进程退出；
- 不新增 HTTP 端点，状态经 `status()` 给日志/排障用。

上下游：被 `app/core/main.py` 的 startup/shutdown 钩子调用（与 notify / prewarm 同位置）。
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import quote

from app.core import news_ingest, paths

logger = logging.getLogger(__name__)

TZ = timezone(timedelta(hours=8))

INTERVAL_S = 60.0        # 醒来的间隔
STALE_MIN = 55           # 数据陈旧门槛（分钟）：last_success_at 落后这么久才补
BOOT_DELAY_S = 180.0     # 启动后先等 3 分钟再进第一轮
RETRY_GAP_S = 900.0      # 有失败迹象时的重试间隔（15 分钟；平时不启用，见 docstring）

# 状态心跳（overwrite）：给排障用——一眼看出线程活着、上一轮何时判、结果如何。
STATUS_PATH = paths.OUT_DIR / "news_scheduler_status.json"

_lock = threading.Lock()
_thread: Optional[threading.Thread] = None
_stop: Optional[threading.Event] = None
_tick_guard = threading.Lock()
_state: Dict[str, Any] = {"last_attempt": 0.0, "runs": 0, "last_result": None,
                          "last_error": "", "last_failed": False}


# ---------------------------------------------------------------- 判据

def should_run(now_ts: float, last_success_ts: Optional[float], last_attempt_ts: float,
               stale_min: float = STALE_MIN, retry_gap_s: float = RETRY_GAP_S) -> bool:
    """该不该补一轮。纯函数，便于单测。

    - 从没成功过（last_success 为 None）→ 该跑（库里没数，总得有人去拿）；
    - 数据落后 >= stale_min 分钟 → 该跑；
    - 但上一轮尝试还在 retry_gap 内 → 不跑（失败不轰炸）。
    """
    if last_attempt_ts and (now_ts - last_attempt_ts) < retry_gap_s:
        return False
    if last_success_ts is None:
        return True
    return (now_ts - last_success_ts) >= stale_min * 60.0


def _read_state() -> Dict[str, Any]:
    """库内两源的最新成功时间与失败迹象。

    返回 `{"min_ts": float|None, "failed": bool, "sources": {...}}`：
      - `min_ts` = 两源 `last_success_at` 中**最早**的那个（任一方从未成功 → 0.0，视为极旧）；
      - `failed` = 任一源 `status=degraded` 或 `consecutive_failures>0`。
    取 MIN 而不是 MAX：MAX 会把「一源挂了一整天」掩盖成新鲜（2026-11-21 夏天打回）。
    """
    path = paths.READABLE_DB.get("news.db")
    if not path or not path.is_file():
        return {"min_ts": None, "failed": False, "sources": {}}
    uri = "file:" + quote(str(path.resolve()).replace("\\", "/"), safe="/:") + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            rows = conn.execute(
                "SELECT source, last_success_at, status, consecutive_failures FROM source_state"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:  # noqa: BLE001 - 读失败当作「不知道」，交给下一轮
        logger.warning("news scheduler: 读 source_state 失败：%s", exc)
        return {"min_ts": None, "failed": False, "sources": {}}
    if not rows:
        return {"min_ts": None, "failed": False, "sources": {}}

    stamps: Dict[str, Optional[float]] = {}
    failed = False
    for src, raw, status, fails in rows:
        stamps[str(src)] = _parse_ts(raw)
        if str(status or "") == "degraded" or int(fails or 0) > 0:
            failed = True
    if any(v is None for v in stamps.values()):
        min_ts: Optional[float] = 0.0          # 有源从未成功 → 当作极旧，应当补
    else:
        min_ts = min(v for v in stamps.values() if v is not None)
    return {"min_ts": min_ts, "failed": failed, "sources": stamps}


def _parse_ts(raw: Any) -> Optional[float]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace(" ", "T"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt.timestamp()


# ---------------------------------------------------------------- 一轮

def _tick(run_fn=None, read_fn=None, now_fn=None) -> Dict[str, Any]:
    """看一次条件，必要时跑一轮。返回执行摘要（给日志/测试看）。"""
    run_fn = run_fn or news_ingest.run
    read_fn = read_fn or _read_state
    now_ts = (now_fn or time.time)()
    st = read_fn()
    if isinstance(st, dict):
        last_success = st.get("min_ts")
        src_failed = bool(st.get("failed"))
    else:                                   # 兼容旧签名：直接给时间戳
        last_success, src_failed = st, False

    # 只在「有失败迹象」时启用 900s 重试间隔；两源都正常时完全靠 55 分钟陈旧门槛。
    backoff = RETRY_GAP_S if (src_failed or _state.get("last_failed")) else 0.0
    if not should_run(now_ts, last_success, _state["last_attempt"],
                      stale_min=STALE_MIN, retry_gap_s=backoff):
        return {"ran": False, "reason": "not_due", "last_success_ts": last_success,
                "backoff_s": backoff}

    if not _tick_guard.acquire(blocking=False):
        return {"ran": False, "reason": "busy"}          # 上一轮还在跑（同步跑，理论上不会进来）

    try:
        _state["last_attempt"] = now_ts
        res = run_fn(trigger="schedule")
        # 冷却 ≠ 失败：说明页面兜底/手动按钮刚跑过，本轮不该算「试过了」，下一轮再看。
        # 否则一次撞车就会白等 5 分钟重试间隔——2026-11-21 实测踩到。
        if res and res.get("reason") == "cooldown":
            _state["last_attempt"] = 0.0
            logger.info("news scheduler: 撞上冷却（别人刚跑过），下一轮再看")
            return {"ran": False, "reason": "cooldown", "result": res}
        _state["runs"] += 1
        _state["last_result"] = res
        if res and res.get("ok"):
            _state["last_error"] = ""
            _state["last_failed"] = False
            logger.info("news scheduler: 补跑完成 trigger=schedule ms=%s", res.get("ms"))
        else:
            _state["last_error"] = str((res or {}).get("detail") or (res or {}).get("reason") or "unknown")
            _state["last_failed"] = True
            logger.warning("news scheduler: 补跑失败 trigger=schedule reason=%s detail=%s",
                           (res or {}).get("reason"), _state["last_error"][:200])
        return {"ran": True, "result": res}
    except Exception as exc:  # noqa: BLE001 - 线程不许因一轮异常退出
        _state["last_error"] = "%s: %s" % (type(exc).__name__, exc)
        _state["last_failed"] = True
        logger.exception("news scheduler: 补跑异常（已吞，线程继续）")
        return {"ran": True, "error": _state["last_error"]}
    finally:
        _tick_guard.release()


# ---------------------------------------------------------------- 线程

def _write_status() -> None:
    """落一份状态心跳（覆盖写）。写不了不影响主流程——它只服务排障。"""
    try:
        payload = status()
        payload["ts"] = datetime.now(TZ).isoformat(timespec="seconds")
        STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATUS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _loop(stop_event: threading.Event) -> None:
    """主循环：先等冷启动延迟，之后每 INTERVAL_S 判一次。stop 置位即退。"""
    if stop_event.wait(BOOT_DELAY_S):
        return
    logger.info("news scheduler: 进入轮询（间隔 %.0fs，陈旧门槛 %d 分钟）", INTERVAL_S, STALE_MIN)
    _write_status()
    while not stop_event.is_set():
        try:
            _tick()
        except Exception:  # noqa: BLE001 - 双保险：_tick 已吞，这里再兜一层
            logger.exception("news scheduler: tick 外层异常")
        _write_status()
        if stop_event.wait(INTERVAL_S):
            return


def start() -> bool:
    """启动调度线程（幂等）。返回 True=本次真的拉起了。"""
    global _thread, _stop
    with _lock:
        if _thread is not None and _thread.is_alive():
            return False
        _stop = threading.Event()
        _thread = threading.Thread(target=_loop, args=(_stop,),
                                   name="news-scheduler", daemon=True)
        _thread.start()
        logger.info("news scheduler: 已启动（冷启动等待 %.0fs）", BOOT_DELAY_S)
        return True


def stop(timeout: float = 2.0) -> None:
    """停线程（幂等、不抛）。进程退出时调用。"""
    global _thread, _stop
    with _lock:
        ev, th = _stop, _thread
        _stop, _thread = None, None
    if ev is not None:
        ev.set()
    if th is not None and th.is_alive():
        th.join(timeout)


def status() -> Dict[str, Any]:
    """排障用：线程是否活着 + 最近一轮的结果（不对外开端点）。"""
    th = _thread
    return {
        "alive": bool(th and th.is_alive()),
        "interval_s": INTERVAL_S,
        "stale_min": STALE_MIN,
        "boot_delay_s": BOOT_DELAY_S,
        "retry_gap_s": RETRY_GAP_S,
        "runs": _state["runs"],
        "last_attempt": _state["last_attempt"],
        "last_failed": _state.get("last_failed", False),
        "last_error": _state["last_error"],
        "last_result": _state["last_result"],
    }
