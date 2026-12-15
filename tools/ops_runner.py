# -*- coding: utf-8 -*-
"""运维旧仓桥接执行器（批 3b 由 app/core/ops_run.py 迁出至 tools/，经 ops 插件白名单子进程调用）。"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths  # noqa: E402
from app.core._file_io import FileLockTimeout, atomic_write_json_file, exclusive_lock  # noqa: E402

SENTINEL = "__OPS_RUNNER_JSON__:"

LEGACY_OPS_STATUS = paths.WS / "engine" / "ops" / "ops_status.py"
LEGACY_AMV_LIVE = paths.WS / "engine" / "executor" / "amv_live.py"
LEGACY_SECTOR_BACKFILL = paths.WS / "engine" / "tools" / "backfill_sector_track.py"
REGISTRY_PATH = paths.WS / "OH-Works" / "自动化治理" / "登记册" / "automation_registry.json"

SAFE_MAINTENANCE_TASKS: dict[str, str] = {
    "OH_WsLint_Daily": "每日工作区结构守门（ws_lint.py --baseline --json，幂等巡检）",
    "OH_LogRotate_Daily": "每日定时日志轮转（log_rotate.ps1，自动跳过活跃日志）",
    "OH_GitSnapshot_Daily": "每日工作区 Git 本地快照（仅本地 commit，不 push）",
    "OH-TempCleanup-Weekly": "每周临时区与 %TEMP% 清理（活引用保护，幂等）",
    "HanaTrack_Daily18_Resume": "睡眠唤醒自动补库（track_daily_18.py，内置时段与当日幂等闸）",
}
FALLBACK_COOLDOWN_S = 20.0
FALLBACK_LOCK_TIMEOUT_S = 0.5
_TASK_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_REDLINE_NAME_RE = re.compile(
    r"(?:^qmt[_-]|autobuy|auto_buy|exit_executor|cond_?watch|kill_?switch|order_?exec|trade_?(?:bot|exec|auto)|manual_?buy|manual_?sell)",
    re.IGNORECASE,
)

OPS_ACTIONS: dict[str, str] = {
    "amv_refresh": "按需刷新实时活跃市值（amv_live.run_once(publish=True)，锁+20s 超时）",
    "sector_backfill": "板块轨迹缺口补齐（backfill_sector_track.run，纯函数；有缺口转后台线程 apply）",
    "ops_snapshot": "重算后台监控快照 ops_status.json（ops_status.build(force=True, write=True)）",
}

_MODULE_NAME = "_panel_v2_legacy_ops_status"
_CACHE: dict[str, Any] = {}
AMV_REFRESH_TIMEOUT_S = 20.0
_ACTION_LOCKS: dict[str, threading.Lock] = {
    "amv_refresh": threading.Lock(),
    "sector_backfill": threading.Lock(),
}
_ACTION_LOCKS_GUARD = threading.Lock()
SCRIPT_TIMEOUT_S = 300
SCRIPT_LOG = (
    (paths.WS / "OH-Works" / "定时日志" / "ops_script.log")
    if (paths.WS / "OH-Works" / "定时日志").is_dir()
    else (paths.OUT_DIR / "logs" / "ops_script.log")
)
_SCRIPT_LOCKS: dict[str, threading.Lock] = {}
_SCRIPT_GUARD = threading.Lock()


def _is_standalone_ws() -> bool:
    """独立便携部署（工作区无旧仓 engine/ 目录）返回 True；生产 OH-WorkSpace 或单测默认返回 False。"""
    if os.environ.get("PANEL_V2_FORCE_STANDALONE") == "1":
        return True
    if "PYTEST_CURRENT_TEST" in os.environ:
        return False
    return not (paths.WS / "engine").is_dir()


def _standalone_manual_scripts() -> dict[str, dict[str, Any]]:
    """独立便携部署的按需脚本白名单（旧仓 engine/ops/ops_status.py 不存在时启用）。"""
    return {
        "valuation_refresh": {
            "python": sys.executable,
            "args": [
                str(ROOT / "tools" / "build_valuation_peg.py"),
                "--ws", str(paths.WS),
                "--data-dir", str(paths.DATA_DIR),
            ],
            "cwd": str(ROOT),
            "timeout_s": 300,
            "must_exist": str(ROOT / "tools" / "build_valuation_peg.py"),
        },
        "selection_live_refresh": {
            "python": sys.executable,
            "args": [
                str(ROOT / "tools" / "selection_engine.py"),
                "--data-dir", str(paths.DATA_DIR),
                "--panel-dir", str(paths.PANEL_DIR),
                "--live",
            ],
            "cwd": str(ROOT),
            "timeout_s": 240,
            "must_exist": str(ROOT / "tools" / "selection_engine.py"),
        },
        "thermometer_refresh": {
            "python": sys.executable,
            "args": [
                str(ROOT / "tools" / "market_temp" / "refresh_thermometer_snapshots.py"),
                "--data-dir", str(paths.DATA_DIR),
            ],
            "cwd": str(ROOT),
            "timeout_s": 120,
            "must_exist": str(ROOT / "tools" / "market_temp" / "refresh_thermometer_snapshots.py"),
        },
        "perfect_chart_refresh": {
            "python": sys.executable,
            "args": [
                str(ROOT / "tools" / "perfect_chart_engine.py"),
                "--data-dir", str(paths.DATA_DIR),
                "--out-dir", str(paths.OUT_DIR / "perfect_chart"),
            ],
            "cwd": str(ROOT),
            "timeout_s": 180,
            "must_exist": str(ROOT / "tools" / "perfect_chart_engine.py"),
        },
    }


class OpsRunError(RuntimeError):
    """旧仓聚合器不可用（文件缺失 / 导入失败）。"""


def reset_cache() -> None:
    """清掉已加载的旧仓模块（测试隔离用）。"""
    _CACHE.pop("module", None)
    sys.modules.pop(_MODULE_NAME, None)


def _load_legacy() -> Any:
    cached = _CACHE.get("module")
    if cached is not None:
        return cached
    path = LEGACY_OPS_STATUS
    if not Path(path).is_file():
        raise OpsRunError("旧仓聚合器不存在：%s（手动触发依赖它，未降级）" % path)
    spec = importlib.util.spec_from_file_location(_MODULE_NAME, path)
    if spec is None or spec.loader is None:
        raise OpsRunError("无法为 %s 建立 import spec" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001
        sys.modules.pop(_MODULE_NAME, None)
        raise OpsRunError("旧仓聚合器导入失败：%s: %s" % (type(exc).__name__, exc)) from exc
    if not callable(getattr(module, "run_manual", None)):
        sys.modules.pop(_MODULE_NAME, None)
        raise OpsRunError("旧仓聚合器缺少 run_manual()：%s" % path)
    _CACHE["module"] = module
    return module


def _is_redline_or_trade_task(name: str) -> bool:
    """红线安全守卫：命中交易/下单/退出模式或登记册 redline=True 时一律拦截。"""
    clean = str(name or "").strip()
    if not clean or not _TASK_NAME_RE.fullmatch(clean):
        return True
    if _REDLINE_NAME_RE.search(clean):
        return True
    try:
        if REGISTRY_PATH.is_file():
            doc = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
            for ent in doc.get("entries", []):
                if isinstance(ent, dict) and str(ent.get("name") or "").strip() == clean:
                    if bool(ent.get("redline")):
                        return True
    except (OSError, ValueError):
        pass
    return False


def _run_whitelisted_schtask(name: str) -> dict[str, Any]:
    """非红线幂等维护任务白名单兜底：任务状态探测 + 进程/文件锁 + 冷却保护 + schtasks /run。"""
    if _is_redline_or_trade_task(name) or name not in SAFE_MAINTENANCE_TASKS:
        return {
            "ok": False,
            "reason": "redline_forbidden",
            "task": name,
            "message": "不可手动触发：%s（不在安全维护白名单或属红线任务）" % name,
        }

    tlock = _action_lock("manual_task:%s" % name)
    if not tlock.acquire(blocking=False):
        return {"ok": False, "reason": "locked", "task": name, "message": "另一手动更新正在进行，请稍候"}

    ops_out = paths.OUT_DIR / "ops"
    state_file = ops_out / "ops_manual_fallback_state.json"
    lock_target = ops_out / ("ops_manual_%s" % name)
    log_file = paths.OUT_DIR / "logs" / "ops_manual_fallback.log"
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    try:
        try:
            with exclusive_lock(lock_target, timeout_s=FALLBACK_LOCK_TIMEOUT_S):
                now_epoch = time.time()
                st: dict[str, Any] = {}
                try:
                    if state_file.is_file():
                        loaded = json.loads(state_file.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            st = loaded
                except (OSError, ValueError):
                    st = {}

                last = st.get(name)
                if last is not None:
                    try:
                        age = now_epoch - float(last)
                    except (TypeError, ValueError):
                        age = 1e9
                    if age < FALLBACK_COOLDOWN_S:
                        return {
                            "ok": False,
                            "reason": "cooldown",
                            "task": name,
                            "message": "刚触发过 %s（%ds 前），请等 %ds 再试（防连点）"
                                       % (name, int(age), int(FALLBACK_COOLDOWN_S - age) + 1),
                        }

                q = subprocess.run(
                    ["schtasks", "/query", "/tn", name, "/fo", "LIST"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=15, shell=False, creationflags=cflags,
                )
                if q.returncode == 0:
                    for ln in (q.stdout or "").splitlines():
                        m = re.match(r"^\s*(?:Status|状态)\s*:\s*(.+)$", ln, re.IGNORECASE)
                        if m:
                            st_val = m.group(1).strip().lower()
                            if st_val in ("running", "正在运行"):
                                return {"ok": False, "reason": "running", "task": name,
                                        "message": "%s 正在运行，请稍候" % name}
                            if st_val in ("disabled", "禁用", "已禁用"):
                                return {"ok": False, "reason": "disabled", "task": name,
                                        "message": "%s 已停用，无法手动触发" % name}
                            break

                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                r = subprocess.run(
                    ["schtasks", "/run", "/tn", name],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=25, shell=False, creationflags=cflags,
                )
                ok = r.returncode == 0
                message = (
                    "已触发 %s（白名单维护任务已提交，稍后刷新看状态）" % name
                    if ok
                    else (r.stdout or r.stderr or "schtasks 失败").strip()[:200]
                )
                if ok:
                    st[name] = now_epoch
                    atomic_write_json_file(state_file, st, indent=2)
                try:
                    log_file.parent.mkdir(parents=True, exist_ok=True)
                    with open(log_file, "a", encoding="utf-8") as f:
                        f.write("[%s] fallback-run %s rc=%s %s\n" % (ts, name, r.returncode, message[:160]))
                except OSError:
                    pass
                return {"ok": ok, "reason": "ok" if ok else "rc", "task": name, "ts": ts, "message": message}
        except FileLockTimeout:
            return {"ok": False, "reason": "locked", "task": name, "message": "另一手动更新正在进行，请稍候"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": "error", "task": name, "message": "%s: %s" % (type(exc).__name__, exc)}
    finally:
        tlock.release()


def run(name: str, timeout_s: float = 30.0) -> dict[str, Any]:
    """手动触发一个数据/维护类计划任务（红线任务严格拦截；旧仓未收录且在安全白名单内时兜底触发）。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("ops_run 的任务名必须是非空字符串")
    name = name.strip()
    if _is_redline_or_trade_task(name):
        return {
            "ok": False,
            "reason": "redline_forbidden",
            "task": name,
            "message": "红线安全拦截：禁止手动触发交易/下单/退出或红线任务（%s）" % name,
        }

    try:
        module = _load_legacy()
    except OpsRunError:
        if name in SAFE_MAINTENANCE_TASKS:
            return _run_whitelisted_schtask(name)
        raise

    engine_dir = str(paths.WS / "engine")
    inserted = engine_dir not in sys.path
    if inserted:
        sys.path.append(engine_dir)

    box: dict[str, Any] = {}

    def _call() -> None:
        try:
            box["result"] = module.run_manual(name)
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    try:
        worker = threading.Thread(target=_call, name="panel-v2-ops-run", daemon=True)
        worker.start()
        worker.join(timeout_s)
        if worker.is_alive():
            return {
                "ok": False,
                "reason": "timeout",
                "task": name,
                "message": "手动触发超过 %gs 未返回（底层调用可能仍在进行，稍后看任务状态）"
                           % float(timeout_s),
            }
    finally:
        if inserted:
            sys.path[:] = [p for p in sys.path if p != engine_dir]

    if "error" in box:
        exc = box["error"]
        return {
            "ok": False,
            "reason": "error",
            "task": name,
            "message": "%s: %s" % (type(exc).__name__, exc),
        }
    result = box.get("result")
    if not isinstance(result, dict):
        return {
            "ok": False,
            "reason": "bad_response",
            "task": name,
            "message": "旧仓 run_manual 返回了 %s（预期 dict）" % type(result).__name__,
        }
    if result.get("ok") is False and result.get("reason") == "not_whitelisted" and name in SAFE_MAINTENANCE_TASKS:
        return _run_whitelisted_schtask(name)
    return result


def _action_lock(name: str) -> threading.Lock:
    with _ACTION_LOCKS_GUARD:
        lock = _ACTION_LOCKS.get(name)
        if lock is None:
            lock = _ACTION_LOCKS[name] = threading.Lock()
        return lock


def _ensure_legacy_path() -> list[str]:
    roots = (
        str(paths.WS / "engine" / "executor"),
        str(paths.WS / "engine"),
        str(paths.WS / "夏天-activity" / "工具"),
        str(paths.WS / "envs" / "qmt312" / "Lib" / "site-packages"),
    )
    added: list[str] = []
    for d in roots:
        if d not in sys.path:
            sys.path.append(d)
            added.append(d)
    return added


def _load_module(path: Path, module_name: str, required: tuple[str, ...]) -> Any:
    cached = _CACHE.get(module_name)
    if cached is not None:
        return cached
    if not Path(path).is_file():
        raise OpsRunError("旧仓模块不存在：%s" % path)
    _ensure_legacy_path()
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise OpsRunError("无法为 %s 建立 import spec" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001
        sys.modules.pop(module_name, None)
        raise OpsRunError("旧仓模块导入失败（%s）：%s: %s"
                          % (Path(path).name, type(exc).__name__, exc)) from exc
    for sym in required:
        if not callable(getattr(module, sym, None)):
            sys.modules.pop(module_name, None)
            raise OpsRunError("旧仓模块缺少 %s()：%s" % (sym, path))
    _CACHE[module_name] = module
    return module


def _in_thread(fn: Any, timeout_s: float, thread_name: str) -> tuple[bool, dict[str, Any]]:
    box: dict[str, Any] = {}

    def _call() -> None:
        try:
            box["result"] = fn()
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=_call, name=thread_name, daemon=True)
    worker.start()
    worker.join(timeout_s)
    return worker.is_alive(), box


def _read_panel_json(name: str) -> dict[str, Any] | None:
    path = paths.panel_path(name)
    if path is None or not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _amv_refresh() -> dict[str, Any]:
    lock = _action_lock("amv_refresh")
    if not lock.acquire(blocking=False):
        return {"ok": False, "status": "busy", "http": 429,
                "detail": "上一次刷新仍在进行，请稍候"}

    def _job() -> Any:
        try:
            if _is_standalone_ws() and not Path(LEGACY_AMV_LIVE).is_file():
                from tools import live_collector as _lc  # noqa: PLC0415
                _lc.collect_once(paths.DATA_DIR, paths.PANEL_DIR, log=lambda _m: None)
                return _read_panel_json("amv_live")
            module = _load_module(LEGACY_AMV_LIVE, "_panel_v2_legacy_amv_live", ("run_once",))
            return module.run_once(publish=True)
        finally:
            lock.release()

    alive, box = _in_thread(_job, AMV_REFRESH_TIMEOUT_S, "panel-v2-amv-refresh")
    if alive:
        return {"ok": False, "status": "timeout", "http": 504,
                "detail": "刷新超时（>%.0fs），后台仍在跑" % AMV_REFRESH_TIMEOUT_S}
    if "error" in box:
        exc = box["error"]
        if isinstance(exc, OpsRunError):
            return {"ok": False, "status": "unavailable", "http": 503, "detail": str(exc)}
        return {"ok": False, "status": "error", "http": 500,
                "detail": "刷新失败：%s: %s" % (type(exc).__name__, exc)}
    p = box.get("result")
    if not isinstance(p, dict):
        cur = _read_panel_json("amv_live") or {}
        return {"ok": False, "reason": "无新数据（非交易时段/行情陈旧/闸门未过）",
                "asof": cur.get("asof"), "all": cur.get("all"),
                "coverage": cur.get("coverage"), "stale": cur.get("stale", False)}
    return {"ok": True, "asof": p.get("asof"), "all": p.get("all"),
            "coverage": p.get("coverage"), "stale": p.get("stale", False),
            "indices": len(p.get("indices") or [])}


def _backfill_status_running() -> bool:
    path = paths.STATE_DIR / "sector_track_backfill_status.json"
    try:
        with open(path, "r", encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(st, dict) or st.get("status") != "running":
        return False
    try:
        ts = datetime.strptime(str(st.get("ts", "")), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return False
    return (datetime.now() - ts).total_seconds() < 1800


def _sector_backfill() -> dict[str, Any]:
    lock = _action_lock("sector_backfill")
    if _backfill_status_running():
        return {"ok": True, "status": "busy", "detail": "上一次补齐仍在进行"}
    if not lock.acquire(blocking=False):
        return {"ok": False, "status": "busy", "detail": "检查进行中，请稍后"}
    try:
        if _is_standalone_ws() and not Path(LEGACY_SECTOR_BACKFILL).is_file():
            try:
                from tools import live_collector as _lc  # noqa: PLC0415
                _lc.collect_once(paths.DATA_DIR, paths.PANEL_DIR, log=lambda _m: None)
                return {"ok": True, "status": "ok", "gaps": [], "points": 1}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "status": "error", "detail": "%s: %s" % (type(exc).__name__, exc)}
        try:
            module = _load_module(LEGACY_SECTOR_BACKFILL, "_panel_v2_legacy_backfill", ("run",))
        except OpsRunError as exc:
            return {"ok": False, "status": "error", "detail": str(exc)}
        try:
            res = module.run(check_only=True) or {}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "status": "error", "detail": "%s: %s" % (type(exc).__name__, exc)}
        gaps = res.get("gaps") or []
        if not gaps:
            return {"ok": True, "status": "ok", "gaps": [], "points": res.get("points_before")}

        def _apply() -> None:
            try:
                module.run(apply=True)
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=_apply, name="panel-v2-sector-backfill", daemon=True).start()
        return {"ok": True, "status": "started", "gaps": gaps}
    finally:
        lock.release()


def _ops_snapshot() -> dict[str, Any]:
    lock = _action_lock("ops_snapshot")
    if not lock.acquire(blocking=False):
        return {"ok": False, "status": "busy", "http": 429,
                "detail": "上一次重算仍在进行，请稍候"}
    try:
        if _is_standalone_ws() and not Path(LEGACY_OPS_STATUS).is_file():
            from tools import build_ops_snapshot as _bos  # noqa: PLC0415
            data = _bos.build_ops_snapshot(paths.WS, paths.DATA_DIR, paths.PANEL_DIR, log=lambda _m: None)
            meta = (data or {}).get("meta") or {}
            return {"ok": True, "status": "ok", "updated_at": meta.get("updated_at"),
                    "summary": (data or {}).get("summary")}
        engine_dir = str(paths.WS / "engine")
        inserted = engine_dir not in sys.path
        if inserted:
            sys.path.append(engine_dir)
        try:
            module = _load_legacy()
            build = getattr(module, "build", None)
            if not callable(build):
                return {"ok": False, "status": "error", "http": 503,
                        "detail": "旧仓聚合器缺少 build()：%s" % LEGACY_OPS_STATUS}
            data = build(force=True, write=True)
        finally:
            if inserted:
                try:
                    sys.path.remove(engine_dir)
                except ValueError:
                    pass
        meta = (data or {}).get("meta") or {}
        return {"ok": True, "status": "ok", "updated_at": meta.get("updated_at"),
                "summary": (data or {}).get("summary")}
    except OpsRunError as exc:
        return {"ok": False, "status": "error", "http": 503, "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "error", "http": 500,
                "detail": "%s: %s" % (type(exc).__name__, exc)}
    finally:
        lock.release()


_ACTION_IMPL = {
    "amv_refresh": _amv_refresh,
    "sector_backfill": _sector_backfill,
    "ops_snapshot": _ops_snapshot,
}


def run_action(name: str) -> dict[str, Any]:
    """执行一个固定动作（白名单见 `OPS_ACTIONS`）；未知名字 → ValueError。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("ops 动作名必须是非空字符串")
    key = name.strip()
    impl = _ACTION_IMPL.get(key)
    if impl is None:
        raise ValueError("未登记的 ops 动作：%s（可选 %s）" % (key, "/".join(sorted(_ACTION_IMPL))))
    return impl()


def check_script(name: str) -> tuple[list[str], str, int]:
    """校验按需脚本白名单与文件存在性，返回 (cmd, cwd, timeout_s)。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("脚本名必须是非空字符串")
    key = name.strip()
    if key.startswith("selection_slot:"):
        slot_id = key.split(":", 1)[1].strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", slot_id) or slot_id == "default":
            raise ValueError("非法选股插槽名：%s" % key)
        engine_py = ROOT / "tools" / "selection_engine.py"
        if not engine_py.is_file():
            raise OpsRunError("脚本不存在：%s" % engine_py)
        if slot_id != "public_classic":
            formula_py = paths.OUT_DIR / "selection" / "formulas" / ("%s.py" % slot_id)
            if not formula_py.is_file():
                raise OpsRunError("自定义公式脚本不存在：%s" % formula_py)
        cmd = [
            sys.executable,
            str(engine_py),
            "--data-dir", str(paths.DATA_DIR),
            "--panel-dir", str(paths.PANEL_DIR),
            "--out-dir", str(paths.OUT_DIR),
            "--slot", slot_id,
        ]
        return cmd, str(ROOT), 240
    if key == "perfect_chart_refresh":
        pc_py = ROOT / "tools" / "perfect_chart_engine.py"
        if not pc_py.is_file():
            raise OpsRunError("脚本不存在：%s" % pc_py)
        cmd = [
            sys.executable,
            str(pc_py),
            "--data-dir", str(paths.DATA_DIR),
            "--out-dir", str(paths.OUT_DIR / "perfect_chart"),
        ]
        return cmd, str(ROOT), 180
    if _is_standalone_ws() and not Path(LEGACY_OPS_STATUS).is_file():
        scripts = _standalone_manual_scripts()
    else:
        module = _load_legacy()
        scripts = getattr(module, "MANUAL_SCRIPTS", None) or {}
    spec_raw = scripts.get(key)
    if not spec_raw:
        raise ValueError("未登记的按需脚本：%s（可选 %s）" % (key, "/".join(sorted(scripts))))

    if isinstance(spec_raw, str):
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", spec_raw]
        cwd = str(paths.WS)
        timeout_s = SCRIPT_TIMEOUT_S
        must_exist = spec_raw
    else:
        python = spec_raw.get("python") or sys.executable
        args = list(spec_raw.get("args") or [])
        cmd = [python] + args
        cwd = str(spec_raw.get("cwd") or paths.WS)
        timeout_s = int(spec_raw.get("timeout_s") or SCRIPT_TIMEOUT_S)
        must_exist = str(spec_raw.get("must_exist") or (os.path.join(cwd, args[-1]) if args else ""))
    if must_exist and not Path(must_exist).is_file():
        raise OpsRunError("脚本不存在：%s" % must_exist)
    return cmd, cwd, timeout_s


def run_script(name: str, *, synchronous: bool = False) -> dict[str, Any]:
    """按需脚本执行：子进程只允许落在本函数内。"""
    key = str(name or "").strip()
    cmd, cwd, timeout_s = check_script(key)
    with _SCRIPT_GUARD:
        lock = _SCRIPT_LOCKS.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        return {"ok": False, "name": key, "reason": "busy", "detail": "上一次还没跑完"}

    def _worker() -> Any:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        head = "[%s] %s -> %s (cwd=%s)" % (stamp, key, " ".join(cmd[-2:]), cwd)
        tail: list[str] = []
        code: Any = None
        try:
            proc = subprocess.Popen(
                cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                creationflags=0x08000000,
            )

            def _drain() -> None:
                assert proc.stdout is not None
                for line in proc.stdout:
                    tail.append(line.rstrip())
                    if len(tail) > 200:
                        del tail[0]

            reader = threading.Thread(target=_drain, daemon=True, name=f"ops-drain-{key}")
            reader.start()
            try:
                code = proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                code = "timeout"
            reader.join(timeout=2.0)
        except Exception as exc:  # noqa: BLE001
            code = "EXC %r" % (exc,)
        finally:
            try:
                SCRIPT_LOG.parent.mkdir(parents=True, exist_ok=True)
                with SCRIPT_LOG.open("a", encoding="utf-8") as f:
                    f.write("%s exit=%s\n%s\n\n" % (head, code, "\n".join(tail[-30:]) or "(no output)"))
            except Exception:  # noqa: BLE001
                pass
            lock.release()
        return code

    if synchronous:
        rc = _worker()
        return {"ok": rc == 0, "name": key, "returncode": rc}
    threading.Thread(target=_worker, daemon=True).start()
    return {"ok": True, "name": key, "started": True}


def dispatch(argv: Sequence[str]) -> dict[str, Any]:
    """统一 CLI 分发入口，供 `ops` 插件经 `ctx.run_subprocess('ops_runner', ...)` 调用。"""
    args = list(argv)
    if not args:
        return {"ok": False, "error_type": "ValueError", "detail": "缺少操作指令"}
    op = args[0]
    try:
        if op == "manual":
            if len(args) < 2:
                raise ValueError("manual 缺少任务名")
            task = args[1]
            timeout_s = 30.0
            if len(args) >= 4 and args[2] == "--timeout":
                timeout_s = float(args[3])
            return {"ok": True, "result": run(task, timeout_s=timeout_s)}
        if op == "action":
            if len(args) < 2:
                raise ValueError("action 缺少动作名")
            return {"ok": True, "result": run_action(args[1])}
        if op == "script-check":
            if len(args) < 2:
                raise ValueError("script-check 缺少脚本名")
            check_script(args[1])
            return {"ok": True, "result": {"ok": True, "name": args[1].strip()}}
        if op == "script":
            if len(args) < 2:
                raise ValueError("script 缺少脚本名")
            return {"ok": True, "result": run_script(args[1], synchronous=True)}
        raise ValueError("未知操作指令：%s" % op)
    except OpsRunError as exc:
        return {"ok": False, "error_type": "OpsRunError", "detail": str(exc)}
    except ValueError as exc:
        return {"ok": False, "error_type": "ValueError", "detail": str(exc)}


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] in ("-h", "--help"):
        print("Usage: ops_runner.py {manual <task> [--timeout N] | action <name> | script-check <name> | script <name>}")
        sys.exit(0)
    print(SENTINEL + json.dumps(dispatch(sys.argv[1:]), ensure_ascii=False))
