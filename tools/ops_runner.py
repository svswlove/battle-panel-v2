# -*- coding: utf-8 -*-
"""运维旧仓桥接执行器（经 ops 插件白名单子进程调用）。"""
from __future__ import annotations

import importlib.util, json, os, re, subprocess, sys, threading, time
from collections import deque
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.core import paths  # noqa: E402
from app.core._file_io import FileLockTimeout, atomic_write_json_file, exclusive_lock  # noqa: E402
from tools._common import now_str, read_json, safe_float  # noqa: E402

SENTINEL = "__OPS_RUNNER_JSON__:"
LEGACY_OPS_STATUS, LEGACY_AMV_LIVE = paths.WS / "engine/ops/ops_status.py", paths.WS / "engine/executor/amv_live.py"
LEGACY_SECTOR_BACKFILL, REGISTRY_PATH = paths.WS / "engine/tools/backfill_sector_track.py", paths.WS / "OH-Works/自动化治理/登记册/automation_registry.json"
SAFE_MAINTENANCE_TASKS: dict[str, str] = {
    "OH_WsLint_Daily": "每日工作区结构守门（ws_lint.py --baseline --json，幂等巡检）",
    "OH_LogRotate_Daily": "每日定时日志轮转（log_rotate.ps1，自动跳过活跃日志）",
    "OH_GitSnapshot_Daily": "每日工作区 Git 本地快照（仅本地 commit，不 push）",
    "OH-TempCleanup-Weekly": "每周临时区与 %TEMP% 清理（活引用保护，幂等）",
    "HanaTrack_Daily18_Resume": "睡眠唤醒自动补库（track_daily_18.py，内置时段与当日幂等闸）",
}
OPS_ACTIONS: dict[str, str] = {
    "amv_refresh": "按需刷新实时活跃市值（amv_live.run_once(publish=True)，锁+20s 超时）",
    "sector_backfill": "板块轨迹缺口补齐（backfill_sector_track.run，纯函数；有缺口转后台线程 apply）",
    "ops_snapshot": "重算后台监控快照 ops_status.json（ops_status.build(force=True, write=True)）",
}
FALLBACK_COOLDOWN_S, FALLBACK_LOCK_TIMEOUT_S, AMV_REFRESH_TIMEOUT_S, SCRIPT_TIMEOUT_S = 20.0, 0.5, 20.0, 300
_TASK_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_REDLINE_NAME_RE = re.compile(r"(?:^qmt[_-]|autobuy|auto_buy|exit_executor|cond_?watch|kill_?switch|order_?exec|trade_?(?:bot|exec|auto)|manual_?buy|manual_?sell)", re.IGNORECASE)
_MODULE_NAME, _CACHE, _NO_WIN = "_panel_v2_legacy_ops_status", {}, getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
_ACTION_LOCKS: dict[str, threading.Lock] = {"amv_refresh": threading.Lock(), "sector_backfill": threading.Lock()}
_ACTION_LOCKS_GUARD, _SCRIPT_GUARD, _SCRIPT_LOCKS = threading.Lock(), threading.Lock(), {}
SCRIPT_LOG = (paths.WS / "OH-Works/定时日志/ops_script.log") if (paths.WS / "OH-Works/定时日志").is_dir() else (paths.OUT_DIR / "logs/ops_script.log")

class OpsRunError(RuntimeError):
    """旧仓聚合器不可用（文件缺失 / 导入失败）。"""

def _nonempty(val: Any, label: str) -> str:
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"{label}必须是非空字符串")
    return val.strip()
def _fail(reason: str, task: str, message: str) -> dict[str, Any]:
    return {"ok": False, "reason": reason, "task": task, "message": message}
def _require_file(path: Path | str, label: str = "脚本不存在") -> Path:
    if not (p := Path(path)).is_file():
        raise OpsRunError(f"{label}：{p}")
    return p
def _append_log(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass
def _is_standalone_ws() -> bool:
    return True if os.environ.get("PANEL_V2_FORCE_STANDALONE") == "1" else (False if "PYTEST_CURRENT_TEST" in os.environ else not (paths.WS / "engine").is_dir())
def _standalone_manual_scripts() -> dict[str, dict[str, Any]]:
    specs = {
        "valuation_refresh": ("tools/build_valuation_peg.py", ["--ws", str(paths.WS), "--data-dir", str(paths.DATA_DIR)], 300),
        "selection_live_refresh": ("tools/selection_engine.py", ["--data-dir", str(paths.DATA_DIR), "--panel-dir", str(paths.PANEL_DIR), "--live"], 240),
        "thermometer_refresh": ("tools/market_temp/refresh_thermometer_snapshots.py", ["--data-dir", str(paths.DATA_DIR)], 120),
        "perfect_chart_refresh": ("tools/perfect_chart_engine.py", ["--data-dir", str(paths.DATA_DIR), "--out-dir", str(paths.OUT_DIR / "perfect_chart")], 180),
    }
    return {k: {"python": sys.executable, "args": [str(ROOT / rel), *extra], "cwd": str(ROOT), "timeout_s": t, "must_exist": str(ROOT / rel)} for k, (rel, extra, t) in specs.items()}
def reset_cache() -> None:
    _CACHE.pop("module", None)
    sys.modules.pop(_MODULE_NAME, None)
def _action_lock(name: str) -> threading.Lock:
    with _ACTION_LOCKS_GUARD:
        return _ACTION_LOCKS.setdefault(name, threading.Lock())
def _ensure_legacy_path() -> list[str]:
    roots = (str(paths.WS / "engine/executor"), str(paths.WS / "engine"), str(paths.WS / "夏天-activity/工具"), str(paths.WS / "envs/qmt312/Lib/site-packages"))
    added = [d for d in roots if d not in sys.path]
    sys.path.extend(added)
    return added
def _collect_live() -> None:
    from tools import live_collector as _lc  # noqa: PLC0415
    _lc.collect_once(paths.DATA_DIR, paths.PANEL_DIR, log=lambda _m: None)
def _read_panel_json(name: str) -> dict[str, Any] | None:
    p = paths.panel_path(name)
    return doc if (p is not None and isinstance(doc := read_json(p), dict)) else None
def _is_redline_or_trade_task(name: str) -> bool:
    clean = str(name or "").strip()
    if not clean or not _TASK_NAME_RE.fullmatch(clean) or _REDLINE_NAME_RE.search(clean):
        return True
    reg = read_json(REGISTRY_PATH)
    return isinstance(reg, dict) and any(isinstance(e, dict) and str(e.get("name") or "").strip() == clean and bool(e.get("redline")) for e in reg.get("entries", []))
def _backfill_status_running() -> bool:
    st = read_json(paths.STATE_DIR / "sector_track_backfill_status.json")
    try:
        return isinstance(st, dict) and st.get("status") == "running" and (datetime.now() - datetime.strptime(str(st.get("ts", "")), "%Y-%m-%d %H:%M:%S")).total_seconds() < 1800
    except (ValueError, TypeError):
        return False

@contextmanager
def _with_engine_path() -> Iterator[None]:
    engine_path = (paths.WS / "engine").resolve()
    engine_dir = str(engine_path)
    if inserted := (engine_dir not in sys.path):
        sys.path.insert(0, engine_dir)
    saved_common: dict[str, Any] = {}
    if (engine_path / "common" / "__init__.py").is_file():
        bad = [
            k for k, m in list(sys.modules.items())
            if (k == "common" or k.startswith("common."))
            and (not getattr(m, "__file__", None) or engine_path not in Path(getattr(m, "__file__")).resolve().parents)
        ]
        if bad:
            for k in [m for m in list(sys.modules) if m == "common" or m.startswith("common.")]:
                saved_common[k] = sys.modules.pop(k)
    try:
        yield
    finally:
        if inserted:
            sys.path[:] = [p for p in sys.path if p != engine_dir]
        if saved_common:
            for k in [m for m in list(sys.modules) if m == "common" or m.startswith("common.")]:
                sys.modules.pop(k, None)
            sys.modules.update(saved_common)

def _load_module(path: Path, module_name: str, required: tuple[str, ...], cache_key: str | None = None,
                 add_legacy_paths: bool = True, missing_msg: str = "旧仓模块不存在：%s") -> Any:
    if (ck := cache_key or module_name) in _CACHE:
        return _CACHE[ck]
    if not Path(path).is_file():
        raise OpsRunError(missing_msg % path)
    if add_legacy_paths:
        _ensure_legacy_path()
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise OpsRunError(f"无法为 {path} 建立 import spec")
    sys.modules[module_name] = module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        if missing := next((s for s in required if not callable(getattr(module, s, None))), None):
            raise OpsRunError(f"旧仓模块缺少 {missing}()：{path}")
    except Exception as exc:  # noqa: BLE001
        sys.modules.pop(module_name, None)
        raise (exc if isinstance(exc, OpsRunError) else OpsRunError(f"旧仓模块导入失败（{Path(path).name}）：{type(exc).__name__}: {exc}")) from exc
    _CACHE[ck] = module
    return module

def _load_legacy() -> Any:
    return _load_module(LEGACY_OPS_STATUS, _MODULE_NAME, ("run_manual",), cache_key="module",
                        add_legacy_paths=False, missing_msg="旧仓聚合器不存在：%s（手动触发依赖它，未降级）")

def _in_thread(fn: Callable[[], Any], timeout_s: float, thread_name: str) -> tuple[bool, dict[str, Any]]:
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

def _run_whitelisted_schtask(name: str) -> dict[str, Any]:
    if _is_redline_or_trade_task(name) or name not in SAFE_MAINTENANCE_TASKS:
        return _fail("redline_forbidden", name, f"不可手动触发：{name}（不在安全维护白名单或属红线任务）")
    if not (tlock := _action_lock(f"manual_task:{name}")).acquire(blocking=False):
        return _fail("locked", name, "另一手动更新正在进行，请稍候")
    def _sch(args: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["schtasks", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, shell=False, creationflags=_NO_WIN)
    state_file = paths.OUT_DIR / "ops/ops_manual_fallback_state.json"
    try:
        with exclusive_lock(paths.OUT_DIR / f"ops/ops_manual_{name}", timeout_s=FALLBACK_LOCK_TIMEOUT_S):
            now_epoch = time.time()
            st = loaded if isinstance(loaded := read_json(state_file), dict) else {}
            if (last := safe_float(st.get(name))) is not None and (age := now_epoch - last) < FALLBACK_COOLDOWN_S:
                return _fail("cooldown", name, f"刚触发过 {name}（{int(age)}s 前），请等 {int(FALLBACK_COOLDOWN_S - age) + 1}s 再试（防连点）")
            q = _sch(["/query", "/tn", name, "/fo", "LIST"], 15)
            if q.returncode == 0 and (m := re.search(r"^\s*(?:Status|状态)\s*:\s*(.+)$", q.stdout or "", re.IGNORECASE | re.MULTILINE)):
                if (sv := m.group(1).strip().lower()) in ("running", "正在运行"):
                    return _fail("running", name, f"{name} 正在运行，请稍候")
                if sv in ("disabled", "禁用", "已禁用"):
                    return _fail("disabled", name, f"{name} 已停用，无法手动触发")
            ts, r = now_str(), _sch(["/run", "/tn", name], 25)
            ok = r.returncode == 0
            msg = f"已触发 {name}（白名单维护任务已提交，稍后刷新看状态）" if ok else (r.stdout or r.stderr or "schtasks 失败").strip()[:200]
            if ok:
                st[name] = now_epoch
                atomic_write_json_file(state_file, st, indent=2)
            _append_log(paths.OUT_DIR / "logs/ops_manual_fallback.log", f"[{ts}] fallback-run {name} rc={r.returncode} {msg[:160]}\n")
            return {"ok": ok, "reason": "ok" if ok else "rc", "task": name, "ts": ts, "message": msg}
    except FileLockTimeout:
        return _fail("locked", name, "另一手动更新正在进行，请稍候")
    except Exception as exc:  # noqa: BLE001
        return _fail("error", name, f"{type(exc).__name__}: {exc}")
    finally:
        tlock.release()

def run(name: str, timeout_s: float = 30.0) -> dict[str, Any]:
    name = _nonempty(name, "ops_run 的任务名")
    if _is_redline_or_trade_task(name):
        return _fail("redline_forbidden", name, f"红线安全拦截：禁止手动触发交易/下单/退出或红线任务（{name}）")
    try:
        module = _load_legacy()
    except OpsRunError:
        if name in SAFE_MAINTENANCE_TASKS:
            return _run_whitelisted_schtask(name)
        raise
    with _with_engine_path():
        alive, box = _in_thread(lambda: module.run_manual(name), timeout_s, "panel-v2-ops-run")
    if alive:
        return _fail("timeout", name, f"手动触发超过 {float(timeout_s):g}s 未返回（底层调用可能仍在进行，稍后看任务状态）")
    if "error" in box:
        return _fail("error", name, f"{type(box['error']).__name__}: {box['error']}")
    if not isinstance(result := box.get("result"), dict):
        return _fail("bad_response", name, f"旧仓 run_manual 返回了 {type(result).__name__}（预期 dict）")
    return _run_whitelisted_schtask(name) if (result.get("ok") is False and result.get("reason") == "not_whitelisted" and name in SAFE_MAINTENANCE_TASKS) else result

def _run_locked_action(name: str, busy_resp: dict[str, Any], fn: Callable[[], dict[str, Any]], *, http_errors: bool = False) -> dict[str, Any]:
    if not (lock := _action_lock(name)).acquire(blocking=False):
        return busy_resp
    try:
        return fn()
    except OpsRunError as exc:
        return {"ok": False, "status": "error", **({"http": 503} if http_errors else {}), "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "error", **({"http": 500} if http_errors else {}), "detail": f"{type(exc).__name__}: {exc}"}
    finally:
        lock.release()

def _amv_refresh() -> dict[str, Any]:
    if not (lock := _action_lock("amv_refresh")).acquire(blocking=False):
        return {"ok": False, "status": "busy", "http": 429, "detail": "上一次刷新仍在进行，请稍候"}
    def _job() -> Any:
        try:
            if _is_standalone_ws() and not Path(LEGACY_AMV_LIVE).is_file():
                _collect_live()
                return _read_panel_json("amv_live")
            return _load_module(LEGACY_AMV_LIVE, "_panel_v2_legacy_amv_live", ("run_once",)).run_once(publish=True)
        finally:
            lock.release()
    alive, box = _in_thread(_job, AMV_REFRESH_TIMEOUT_S, "panel-v2-amv-refresh")
    if alive:
        return {"ok": False, "status": "timeout", "http": 504, "detail": f"刷新超时（>{AMV_REFRESH_TIMEOUT_S:.0f}s），后台仍在跑"}
    if "error" in box:
        exc = box["error"]
        return ({"ok": False, "status": "unavailable", "http": 503, "detail": str(exc)} if isinstance(exc, OpsRunError)
                else {"ok": False, "status": "error", "http": 500, "detail": f"刷新失败：{type(exc).__name__}: {exc}"})
    p = box.get("result")
    src = p if isinstance(p, dict) else (_read_panel_json("amv_live") or {})
    base = {**{k: src.get(k) for k in ("asof", "all", "coverage")}, "stale": src.get("stale", False)}
    return {"ok": True, **base, "indices": len(p.get("indices") or [])} if isinstance(p, dict) else {"ok": False, "reason": "无新数据（非交易时段/行情陈旧/闸门未过）", **base}

def _sector_backfill() -> dict[str, Any]:
    if _backfill_status_running():
        return {"ok": True, "status": "busy", "detail": "上一次补齐仍在进行"}
    def _body() -> dict[str, Any]:
        if _is_standalone_ws() and not Path(LEGACY_SECTOR_BACKFILL).is_file():
            _collect_live()
            return {"ok": True, "status": "ok", "gaps": [], "points": 1}
        module = _load_module(LEGACY_SECTOR_BACKFILL, "_panel_v2_legacy_backfill", ("run",))
        if not (gaps := (res := module.run(check_only=True) or {}).get("gaps") or []):
            return {"ok": True, "status": "ok", "gaps": [], "points": res.get("points_before")}
        def _apply() -> None:
            try:
                module.run(apply=True)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_apply, name="panel-v2-sector-backfill", daemon=True).start()
        return {"ok": True, "status": "started", "gaps": gaps}
    return _run_locked_action("sector_backfill", {"ok": False, "status": "busy", "detail": "检查进行中，请稍后"}, _body)

def _ops_snapshot() -> dict[str, Any]:
    def _body() -> dict[str, Any]:
        if _is_standalone_ws() and not Path(LEGACY_OPS_STATUS).is_file():
            from tools import build_ops_snapshot as _bos  # noqa: PLC0415
            data = _bos.build_ops_snapshot(paths.WS, paths.DATA_DIR, paths.PANEL_DIR, log=lambda _m: None)
        else:
            with _with_engine_path():
                if not callable(build := getattr(_load_legacy(), "build", None)):
                    return {"ok": False, "status": "error", "http": 503, "detail": f"旧仓聚合器缺少 build()：{LEGACY_OPS_STATUS}"}
                data = build(force=True, write=True)
        return {"ok": True, "status": "ok", "updated_at": ((data or {}).get("meta") or {}).get("updated_at"), "summary": (data or {}).get("summary")}
    return _run_locked_action("ops_snapshot", {"ok": False, "status": "busy", "http": 429, "detail": "上一次重算仍在进行，请稍候"}, _body, http_errors=True)

_ACTION_IMPL = {"amv_refresh": _amv_refresh, "sector_backfill": _sector_backfill, "ops_snapshot": _ops_snapshot}
def run_action(name: str) -> dict[str, Any]:
    if (key := _nonempty(name, "ops 动作名")) not in _ACTION_IMPL:
        raise ValueError(f"未登记的 ops 动作：{key}（可选 {'/'.join(sorted(_ACTION_IMPL))}）")
    return _ACTION_IMPL[key]()

def check_script(name: str) -> tuple[list[str], str, int]:
    key = _nonempty(name, "脚本名")
    if key.startswith("selection_slot:"):
        slot_id = key.split(":", 1)[1].strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", slot_id) or slot_id == "default":
            raise ValueError(f"非法选股插槽名：{key}")
        engine_py = _require_file(ROOT / "tools/selection_engine.py")
        if slot_id != "public_classic":
            _require_file(paths.OUT_DIR / f"selection/formulas/{slot_id}.py", "自定义公式脚本不存在")
        return [sys.executable, str(engine_py), "--data-dir", str(paths.DATA_DIR), "--panel-dir", str(paths.PANEL_DIR), "--out-dir", str(paths.OUT_DIR), "--slot", slot_id], str(ROOT), 240
    if key == "perfect_chart_refresh":
        return [sys.executable, str(_require_file(ROOT / "tools/perfect_chart_engine.py")), "--data-dir", str(paths.DATA_DIR), "--out-dir", str(paths.OUT_DIR / "perfect_chart")], str(ROOT), 180
    if key == "dragon_penetration_backfill":
        script_path = _require_file(ROOT / "tools/dragon_penetration_build.py")
        py_bin = os.environ.get("PANEL_V2_PYTHON", "").strip() or sys.executable
        return [py_bin, "-X", "utf8", str(script_path), "--backfill"], str(ROOT), 300
    if key == "dragon_penetration_update":
        script_path = _require_file(ROOT / "tools/dragon_penetration_build.py")
        py_bin = os.environ.get("PANEL_V2_PYTHON", "").strip() or sys.executable
        return [py_bin, "-X", "utf8", str(script_path), "--update-today", "--wait-retry", "--max-retries", "0"], str(ROOT), 280
    if not _TASK_NAME_RE.fullmatch(key):
        raise ValueError(f"非法按需脚本名：{key}")
    scripts = _standalone_manual_scripts() if (_is_standalone_ws() and not Path(LEGACY_OPS_STATUS).is_file()) else (getattr(_load_legacy(), "MANUAL_SCRIPTS", None) or {})
    if not (spec_raw := scripts.get(key)):
        raise ValueError(f"未登记的按需脚本：{key}（可选 {'/'.join(sorted(scripts))}）")
    if isinstance(spec_raw, str):
        cmd, cwd, timeout_s, must_exist = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", spec_raw], str(paths.WS), SCRIPT_TIMEOUT_S, spec_raw
    else:
        args = list(spec_raw.get("args") or [])
        cmd, cwd, timeout_s = [spec_raw.get("python") or sys.executable, *args], str(spec_raw.get("cwd") or paths.WS), int(spec_raw.get("timeout_s") or SCRIPT_TIMEOUT_S)
        must_exist = str(spec_raw.get("must_exist") or (os.path.join(cwd, args[-1]) if args else ""))
    if must_exist:
        _require_file(must_exist)
    return cmd, cwd, timeout_s
def run_script(name: str, *, synchronous: bool = False) -> dict[str, Any]:
    key = str(name or "").strip()
    cmd, cwd, timeout_s = check_script(key)
    with _SCRIPT_GUARD:
        lock = _SCRIPT_LOCKS.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        return {"ok": False, "name": key, "reason": "busy", "detail": "上一次还没跑完"}
    def _worker() -> Any:
        head, tail, code, proc = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {key} -> {' '.join(cmd[-2:])} (cwd={cwd})", deque(maxlen=200), None, None
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", creationflags=_NO_WIN)
            reader = threading.Thread(target=lambda: tail.extend(ln.rstrip() for ln in (proc.stdout or ())), daemon=True, name=f"ops-drain-{key}")
            reader.start()
            code = proc.wait(timeout=timeout_s)
            reader.join(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill() if proc else None
            code = "timeout"
        except Exception as exc:  # noqa: BLE001
            code = f"EXC {exc!r}"
        finally:
            _append_log(SCRIPT_LOG, f"{head} exit={code}\n{chr(10).join(list(tail)[-30:]) or '(no output)'}\n\n")
            lock.release()
        return code
    if synchronous:
        return {"ok": (rc := _worker()) == 0, "name": key, "returncode": rc}
    threading.Thread(target=_worker, daemon=True).start()
    return {"ok": True, "name": key, "started": True}
def dispatch(argv: Sequence[str]) -> dict[str, Any]:
    args = list(argv)
    if not args:
        return {"ok": False, "error_type": "ValueError", "detail": "缺少操作指令"}
    op = args[0]
    handlers = {"manual": lambda: run(args[1], timeout_s=float(args[3]) if (len(args) >= 4 and args[2] == "--timeout") else 30.0),
                "action": lambda: run_action(args[1]), "script-check": lambda: (check_script(args[1]), {"ok": True, "name": args[1].strip()})[1],
                "script": lambda: run_script(args[1], synchronous=True),
                "ths": lambda: __import__("tools.ths_sync.cli", fromlist=["cli_dispatch"]).cli_dispatch(args[1:])}
    try:
        if op not in handlers or len(args) < 2:
            raise ValueError(f"未知操作指令：{op}" if op not in handlers else f"{op} 缺少参数")
        return {"ok": True, "result": handlers[op]()}
    except (OpsRunError, ValueError) as exc:
        return {"ok": False, "error_type": type(exc).__name__, "detail": str(exc)}
if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] in ("-h", "--help"):
        print("Usage: ops_runner.py {manual <task> [--timeout N] | action <name> | script-check <name> | script <name>}")
        sys.exit(0)
    print(SENTINEL + json.dumps(dispatch(sys.argv[1:]), ensure_ascii=True))
