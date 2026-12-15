# -*- coding: utf-8 -*-
"""快讯后台分时段自动抓取调度器（随 panel-v2 进程生命周期运行）。

设计目标：
  - 随 FastAPI lifespan 启停，关闭面板即停，不新建 Windows 计划任务或独立常驻服务；
  - 分时段防限流调度：
      · 盘中（交易日 09:00–15:15，经 trade_clock.is_trading_day 识别节假日）：默认 120s，硬下限 60s；
      · 非盘中（其余时段及休市日）：默认 600s，硬下限 180s，允许设为 0 表示非盘中暂停；
  - 跨进程防重抓：通过 exclusive_lock + 共享状态文件（news_schedule_state.json）协调
    8810 / 8811 等同工作区面板实例，杜绝并发双抓；
  - 复用 `news.ingest` 核心钩子（trigger="schedule"），不复制采集逻辑、不直连数据库；
  - 始终使用真实系统时钟 `datetime.now()`，不受时光机 `sim_clock` 回放影响。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.core import contract, paths, trade_clock
from app.core._file_io import FileLockTimeout, exclusive_lock

CONFIG_NAME = "news_schedule.json"
STATE_NAME = "news_schedule_state.json"
ENV_SWITCH = "PANEL_V2_NEWS_SCHEDULER"

TRADING_START_HHMM = (9, 0)
TRADING_END_HHMM = (15, 15)

DEFAULT_ENABLED = True
DEFAULT_TRADING_S = 120
MIN_TRADING_S = 60
MAX_TRADING_S = 3600

DEFAULT_OFF_HOURS_S = 600
MIN_OFF_HOURS_S = 180
MAX_OFF_HOURS_S = 7200

INITIAL_DELAY_S = 8.0
WAKE_STEP_S = 5.0
STALE_RUNNING_S = 120.0
MAX_BACKOFF_S = 1800
COOLDOWN_MARGIN_S = 0.5
SERVER_COOLDOWN_S = 60

_log = logging.getLogger("panel_v2.news_scheduler")
_LOCK = threading.Lock()
_STOP = threading.Event()
_WAKE = threading.Event()
_THREAD: Optional[threading.Thread] = None


def config_path() -> Path:
    return paths.OUT_DIR / CONFIG_NAME


def state_path() -> Path:
    return paths.OUT_DIR / STATE_NAME


def default_config() -> dict[str, Any]:
    return {
        "enabled": DEFAULT_ENABLED,
        "trading_interval_s": DEFAULT_TRADING_S,
        "off_hours_interval_s": DEFAULT_OFF_HOURS_S,
        "updated_at": "",
    }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 缺失或损坏按空对象兜底
        return {}
    return doc if isinstance(doc, dict) else {}


def _write_json_atomic(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _parse_int(val: Any, field: str) -> int:
    if isinstance(val, bool):
        raise ValueError(f"{field} 必须为整数秒数")
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        if val != val:  # NaN
            raise ValueError(f"{field} 必须为有效数字")
        return int(round(val))
    if isinstance(val, str):
        s = val.strip()
        if not s:
            raise ValueError(f"{field} 不能为空")
        try:
            return int(round(float(s)))
        except ValueError as exc:
            raise ValueError(f"{field} 必须为整数秒数") from exc
    raise ValueError(f"{field} 必须为整数秒数")


def _parse_bool(val: Any, field: str) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, int) and val in (0, 1):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    raise ValueError(f"{field} 必须为布尔值")


def normalize_config(
    raw: Optional[dict[str, Any]],
    base: Optional[dict[str, Any]] = None,
) -> tuple[dict[str, Any], list[str]]:
    """校验并归一化调度配置，强制执行防限流硬下限与上限。"""
    merged = default_config()
    if isinstance(base, dict):
        merged.update({k: v for k, v in base.items() if k in merged})
    if raw is not None:
        if not isinstance(raw, dict):
            raise ValueError("配置体必须为 JSON 对象")
        for key in ("enabled", "trading_interval_s", "off_hours_interval_s", "updated_at"):
            if key in raw and raw[key] is not None:
                merged[key] = raw[key]

    warnings: list[str] = []
    enabled = _parse_bool(merged["enabled"], "enabled")

    trading_s = _parse_int(merged["trading_interval_s"], "trading_interval_s")
    if trading_s < MIN_TRADING_S:
        warnings.append(f"盘中间隔低于防限流下限 {MIN_TRADING_S} 秒，已自动调整为 {MIN_TRADING_S} 秒")
        trading_s = MIN_TRADING_S
    elif trading_s > MAX_TRADING_S:
        warnings.append(f"盘中间隔超过上限 {MAX_TRADING_S} 秒，已自动调整为 {MAX_TRADING_S} 秒")
        trading_s = MAX_TRADING_S

    off_s = _parse_int(merged["off_hours_interval_s"], "off_hours_interval_s")
    if off_s <= 0:
        off_s = 0
    elif off_s < MIN_OFF_HOURS_S:
        warnings.append(f"非盘中间隔低于防限流下限 {MIN_OFF_HOURS_S} 秒，已自动调整为 {MIN_OFF_HOURS_S} 秒")
        off_s = MIN_OFF_HOURS_S
    elif off_s > MAX_OFF_HOURS_S:
        warnings.append(f"非盘中间隔超过上限 {MAX_OFF_HOURS_S} 秒，已自动调整为 {MAX_OFF_HOURS_S} 秒")
        off_s = MAX_OFF_HOURS_S

    cfg = {
        "enabled": enabled,
        "trading_interval_s": trading_s,
        "off_hours_interval_s": off_s,
        "updated_at": str(merged.get("updated_at") or ""),
    }
    return cfg, warnings


def load_config() -> dict[str, Any]:
    raw = _read_json(config_path())
    try:
        cfg, _ = normalize_config(raw)
        return cfg
    except ValueError:
        return default_config()


def save_config(patch: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(patch, dict):
        raise ValueError("配置体必须为 JSON 对象")
    p = config_path()
    with exclusive_lock(p, timeout_s=5.0):
        cur = load_config()
        cfg, warnings = normalize_config(patch, base=cur)
        cfg["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _write_json_atomic(p, cfg)
    wake()
    return cfg, warnings


def phase_of(now: Optional[datetime] = None) -> str:
    """判定当前处于盘中（交易日 09:00–15:15 含边界）还是非盘中。"""
    cur = now or datetime.now()
    if trade_clock.is_trading_day(cur.date()):
        hm = (cur.hour, cur.minute)
        if TRADING_START_HHMM <= hm <= TRADING_END_HHMM:
            return "trading"
    return "off_hours"


def effective_interval_s(cfg: dict[str, Any], now: Optional[datetime] = None) -> int:
    if not cfg.get("enabled"):
        return 0
    if phase_of(now) == "trading":
        return int(cfg.get("trading_interval_s") or DEFAULT_TRADING_S)
    return int(cfg.get("off_hours_interval_s") or 0)


def _required_wait_s(interval_s: int, consecutive_failures: int) -> float:
    if consecutive_failures > 0:
        exp = min(consecutive_failures, 4)
        return float(min(max(interval_s, MIN_TRADING_S) * (2 ** exp), MAX_BACKOFF_S))
    margin = COOLDOWN_MARGIN_S if interval_s <= MIN_TRADING_S else 0.0
    return float(interval_s) + margin


def _load_state() -> dict[str, Any]:
    return _read_json(state_path())


def note_external_ingest(
    ok: bool = True,
    ms: Optional[int] = None,
    now_ts: Optional[float] = None,
) -> None:
    """外部手动/页面触发抓取成功后同步计时，避免几秒后后台重复撞冷却。"""
    if not ok:
        return
    ts = time.time() if now_ts is None else float(now_ts)
    iso = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    sp = state_path()
    try:
        with exclusive_lock(sp, timeout_s=1.0):
            st = _read_json(sp)
            st["last_trigger_ts"] = ts
            st["last_trigger_at"] = iso
            st["last_ok_ts"] = ts
            st["last_ok_at"] = iso
            st["last_result"] = "ok"
            st["last_error"] = ""
            st["consecutive_failures"] = 0
            if ms is not None:
                st["last_ms"] = int(ms)
            _write_json_atomic(sp, st)
    except Exception as exc:  # noqa: BLE001 - 不阻断手动抓取返回
        _log.debug("note_external_ingest skipped: %s", exc)


def tick(now: Optional[datetime] = None, *, force: bool = False) -> dict[str, Any]:
    """执行一次调度检查；到点则跨进程互斥调用 `news.ingest('schedule')`。"""
    cur = now or datetime.now()
    now_ts = cur.timestamp() if now is not None else time.time()
    iso_cur = cur.strftime("%Y-%m-%d %H:%M:%S")

    cfg = load_config()
    phase = phase_of(cur)
    interval = effective_interval_s(cfg, cur)
    if interval <= 0:
        return {"ran": False, "reason": "paused", "phase": phase}

    sp = state_path()
    try:
        with exclusive_lock(sp, timeout_s=1.0):
            st = _read_json(sp)
            running_since = float(st.get("running_since") or 0.0)
            if st.get("running") and (now_ts - running_since) < STALE_RUNNING_S:
                return {"ran": False, "reason": "running_elsewhere", "phase": phase}

            fails = int(st.get("consecutive_failures") or 0)
            need = _required_wait_s(interval, fails)
            last_ts = float(st.get("last_trigger_ts") or 0.0)
            if not force and last_ts > 0.0 and (now_ts - last_ts) < need:
                wait_s = int(max(1, round(need - (now_ts - last_ts))))
                return {"ran": False, "reason": "not_due", "wait_s": wait_s, "phase": phase}

            st["running"] = True
            st["running_since"] = now_ts
            st["last_trigger_ts"] = now_ts
            st["last_trigger_at"] = iso_cur
            st["pid"] = os.getpid()
            _write_json_atomic(sp, st)
    except FileLockTimeout:
        return {"ran": False, "reason": "running_elsewhere", "phase": phase}

    fn = contract.get_hook("news.ingest")
    if not callable(fn):
        _finish_state(sp, now_ts, iso_cur, ok=False, reason="hook_missing", detail="news.ingest 钩子未就绪", count_fail=False)
        return {"ran": False, "reason": "hook_missing", "phase": phase}

    try:
        res = fn("schedule")
        if not isinstance(res, dict):
            res = {"ok": False, "reason": "failed", "detail": "无效返回"}
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "reason": "exception", "detail": f"{type(exc).__name__}: {exc}"}

    fin_ts = cur.timestamp() if now is not None else time.time()
    fin_iso = datetime.fromtimestamp(fin_ts).strftime("%Y-%m-%d %H:%M:%S")
    ok = bool(res.get("ok"))
    reason = str(res.get("reason") or ("ok" if ok else "failed"))
    detail = str(res.get("detail") or "")
    ms = res.get("ms")
    is_cooldown = (not ok) and reason == "cooldown"

    _finish_state(
        sp,
        fin_ts,
        fin_iso,
        ok=ok,
        reason=reason,
        detail=detail,
        ms=int(ms) if isinstance(ms, (int, float)) else None,
        count_fail=(not ok and not is_cooldown),
    )
    if ok:
        _log.info("news_scheduler ok phase=%s interval=%ds ms=%s", phase, interval, ms)
    elif is_cooldown:
        _log.debug("news_scheduler cooldown phase=%s retry_after=%s", phase, res.get("retry_after"))
    else:
        _log.warning("news_scheduler failed phase=%s reason=%s detail=%s", phase, reason, detail[:200])

    return {
        "ran": True,
        "ok": ok,
        "reason": reason,
        "phase": phase,
        "interval_s": interval,
        "ms": ms,
        "detail": detail[:300] if detail else "",
    }


def _finish_state(
    sp: Path,
    fin_ts: float,
    fin_iso: str,
    *,
    ok: bool,
    reason: str,
    detail: str = "",
    ms: Optional[int] = None,
    count_fail: bool = False,
) -> None:
    try:
        with exclusive_lock(sp, timeout_s=2.0):
            st = _read_json(sp)
            st["running"] = False
            st["last_result"] = "ok" if ok else reason
            if ms is not None:
                st["last_ms"] = ms
            if ok:
                st["consecutive_failures"] = 0
                st["last_ok_ts"] = fin_ts
                st["last_ok_at"] = fin_iso
                st["last_error"] = ""
            elif count_fail:
                st["consecutive_failures"] = int(st.get("consecutive_failures") or 0) + 1
                st["last_error"] = (detail or reason)[:300]
            _write_json_atomic(sp, st)
    except Exception as exc:  # noqa: BLE001
        _log.warning("news_scheduler state write failed: %s", exc)


def status_snapshot(now: Optional[datetime] = None) -> dict[str, Any]:
    """只读状态快照（供 GET /api/news/schedule 与前端设置面板使用）。"""
    cur = now or datetime.now()
    now_ts = cur.timestamp() if now is not None else time.time()
    cfg = load_config()
    st = _load_state()
    phase = phase_of(cur)
    interval = effective_interval_s(cfg, cur)
    running_since = float(st.get("running_since") or 0.0)
    running_now = bool(st.get("running")) and (now_ts - running_since) < STALE_RUNNING_S
    fails = int(st.get("consecutive_failures") or 0)
    last_ts = float(st.get("last_trigger_ts") or 0.0)

    next_in_s: Optional[int]
    if interval <= 0:
        next_in_s = None
    elif running_now:
        next_in_s = 0
    elif last_ts <= 0.0:
        next_in_s = 0
    else:
        need = _required_wait_s(interval, fails)
        next_in_s = max(0, int(round(need - (now_ts - last_ts))))

    return {
        "ok": True,
        "enabled": cfg["enabled"],
        "trading_interval_s": cfg["trading_interval_s"],
        "off_hours_interval_s": cfg["off_hours_interval_s"],
        "updated_at": cfg.get("updated_at") or "",
        "limits": {
            "min_trading_s": MIN_TRADING_S,
            "max_trading_s": MAX_TRADING_S,
            "default_trading_s": DEFAULT_TRADING_S,
            "min_off_hours_s": MIN_OFF_HOURS_S,
            "max_off_hours_s": MAX_OFF_HOURS_S,
            "default_off_hours_s": DEFAULT_OFF_HOURS_S,
            "trading_window": "09:00-15:15",
            "server_cooldown_s": SERVER_COOLDOWN_S,
        },
        "runtime": {
            "thread_alive": bool(_THREAD is not None and _THREAD.is_alive()),
            "phase": phase,
            "phase_label": "盘中时段 (09:00-15:15)" if phase == "trading" else "非盘中时段",
            "active_interval_s": interval,
            "running": running_now,
            "last_trigger_at": str(st.get("last_trigger_at") or ""),
            "last_ok_at": str(st.get("last_ok_at") or ""),
            "last_result": str(st.get("last_result") or ""),
            "last_error": str(st.get("last_error") or ""),
            "last_ms": st.get("last_ms"),
            "consecutive_failures": fails,
            "next_run_in_s": next_in_s,
        },
    }


def _loop() -> None:
    if _STOP.wait(INITIAL_DELAY_S):
        return
    while not _STOP.is_set():
        try:
            tick()
        except Exception as exc:  # noqa: BLE001 - 后台线程绝不把异常抛出去
            _log.warning("news_scheduler tick failed: %s: %s", type(exc).__name__, exc)
        _WAKE.wait(WAKE_STEP_S)
        _WAKE.clear()


def wake() -> None:
    """配置变更后立刻唤醒后台线程。"""
    _WAKE.set()


def start() -> None:
    """启动后台快讯分时段抓取线程（幂等）。`PANEL_V2_NEWS_SCHEDULER=0` 可关闭。"""
    global _THREAD
    if os.environ.get(ENV_SWITCH, "1") == "0":
        return
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return
        _STOP.clear()
        _WAKE.clear()
        _THREAD = threading.Thread(target=_loop, name="panel-v2-news-scheduler", daemon=True)
        _THREAD.start()
        _log.info("news_scheduler thread started (initial %.0fs, wake %.0fs)", INITIAL_DELAY_S, WAKE_STEP_S)


def stop() -> None:
    """停止后台线程（幂等，wait <= 2s）。"""
    global _THREAD
    with _LOCK:
        _STOP.set()
        _WAKE.set()
        t = _THREAD
        _THREAD = None
    if t is not None and t.is_alive():
        t.join(2.0)
