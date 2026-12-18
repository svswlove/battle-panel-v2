# -*- coding: utf-8 -*-
"""插件受控运行时上下文（PluginContext）与只读 JSON stat 缓存。"""
from __future__ import annotations

import contextlib, copy, importlib, importlib.util, json, logging, os, sqlite3, subprocess, sys, threading, time, types
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence
from urllib.parse import quote

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover
    _orjson = None  # type: ignore[assignment]

from app.core import paths
from app.core._file_io import FileLockTimeout, atomic_write_json_file, exclusive_lock
from app.core.arch_guard import find_forbidden_lib_usage
from app.core.manifest import ContractError, LockTimeoutError, Manifest

_LIB_IMPORT_LOCK = threading.Lock()
_JSON_CACHE_LOCK = threading.RLock()
_JSON_READ_CACHE: dict[Path, tuple[int, int, Any]] = {}


def _loads_json_bytes(raw: bytes) -> Any:
    return _orjson.loads(raw) if _orjson is not None else json.loads(raw.decode("utf-8"))


def invalidate_json_cache(path: Path | None = None) -> None:
    with _JSON_CACHE_LOCK:
        _JSON_READ_CACHE.clear() if path is None else _JSON_READ_CACHE.pop(path.resolve(), None)


def _read_json_file(path: Path, *, use_cache: bool = True) -> Any:
    if not use_cache:
        if not path.is_file():
            raise FileNotFoundError(f"文件不存在: {path}")
        return _loads_json_bytes(path.read_bytes())
    key = path.resolve()
    try:
        st = key.stat()
    except OSError as exc:
        raise FileNotFoundError(f"文件不存在: {path}") from exc
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在: {path}")
    sig = (int(st.st_mtime_ns), int(st.st_size))
    with _JSON_CACHE_LOCK:
        if (hit := _JSON_READ_CACHE.get(key)) is not None and hit[0] == sig[0] and hit[1] == sig[1]:
            return copy.copy(hit[2]) if isinstance(hit[2], (dict, list)) else hit[2]
    data = _loads_json_bytes(key.read_bytes())
    with _JSON_CACHE_LOCK:
        if len(_JSON_READ_CACHE) >= 256:
            _JSON_READ_CACHE.clear()
        _JSON_READ_CACHE[key] = (sig[0], sig[1], data)
    return copy.copy(data) if isinstance(data, (dict, list)) else data


def _sim_mod() -> Any:
    from app.core import sim_clock as _sc  # noqa: PLC0415
    return _sc


def _get_hook(name: str) -> Any:
    from app.core.contract import get_hook  # noqa: PLC0415
    return get_hook(name)


class PluginContext:
    """插件唯一受控资源入口。"""

    def __init__(self, manifest: Manifest) -> None:
        self.manifest = manifest
        self._logger = logging.getLogger(f"panel_v2.plugin.{manifest.id}")
        self._data_dir: Path | None = None
        self._libs: dict[str, Any] = {}

    @property
    def id(self) -> str: return self.manifest.id
    @property
    def config(self) -> dict[str, Any]: return copy.deepcopy(self.manifest.config)
    @property
    def logger(self) -> logging.Logger: return self._logger

    @property
    def data_dir(self) -> Path:
        if self._data_dir is None:
            self._data_dir = paths.plugin_out_dir(self.manifest.id)
        return self._data_dir

    def _require_whitelisted(
        self, name: str, declared: Sequence[str] | frozenset[str],
        field_label: str, resolver: Callable[[str], Path | None], wl_label: str,
    ) -> Path:
        if name not in declared:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.{field_label} 声明 {name}")
        if (path := resolver(name)) is None:
            raise PermissionError(f"{name} 不在{wl_label}内")
        return path

    def _require_flag(self, enabled: bool, field_label: str) -> None:
        if not enabled:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.{field_label} 声明 true")

    def panel_json(self, name: str) -> dict[str, Any]:
        path = self._require_whitelisted(name, self.manifest.panel_read, "panel", paths.panel_path, "核心只读 panel 白名单")
        sc = _sim_mod()
        if sc.is_replay():
            if callable(hook := _get_hook("sim.panel_json")) and isinstance(sim_doc := hook(name, sc.get_sim_context()), dict):
                return copy.copy(sim_doc)
            raise FileNotFoundError(f"回放态禁读实时快照: {name}")
        if not path.is_file():
            raise FileNotFoundError(f"panel JSON 不存在: {path}")
        if not isinstance(data := _read_json_file(path, use_cache=(name not in paths.WRITABLE_PANEL)), dict):
            raise ValueError(f"panel JSON 顶层必须是对象: {path}")
        return data

    def json_read(self, name: str) -> Any:
        path = self._require_whitelisted(name, self.manifest.json_read, "json", paths.json_path, "核心只读 JSON 白名单")
        if not path.is_file():
            raise FileNotFoundError(f"JSON 不存在: {path}")
        return _read_json_file(path, use_cache=True)

    def _require_dir(self, name: str, declared: Sequence[str], field: str, resolver: Callable[[str], Path | None], label: str) -> Path:
        path = self._require_whitelisted(name, declared, field, resolver, f"核心只读{label}白名单")
        if not path.is_dir():
            raise FileNotFoundError(f"{label}不存在: {path}")
        return path

    def text_dir(self, name: str) -> Path:
        return self._require_dir(name, self.manifest.text_read, "text", paths.text_dir, "文本目录")

    def parquet_dir(self, name: str) -> Path:
        return self._require_dir(name, self.manifest.parquet_read, "parquet", paths.parquet_dir, "Parquet 目录")

    def db_read(self, name: str) -> sqlite3.Connection:
        path = self._require_whitelisted(name, self.manifest.data_read, "read", paths.db_path, "核心只读白名单")
        if not path.is_file():
            raise FileNotFoundError(f"数据库不存在: {path}")
        conn = sqlite3.connect("file:" + quote(path.resolve().as_posix(), safe="/:") + "?mode=ro", uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        for pragma in ("cache_size=-65536", "temp_store=MEMORY", "mmap_size=268435456"):
            conn.execute(f"PRAGMA {pragma}")
        sc = _sim_mod()
        if sc.is_replay():
            sc.apply_sqlite_time_veil(conn, name, sc.get_sim_context())
        conn.execute("PRAGMA query_only=ON")
        return conn

    @property
    def sim(self) -> Any: return _sim_mod()

    @property
    def trade_clock(self) -> Any:
        from app.core import trade_clock as _tc  # noqa: PLC0415
        return _tc

    @property
    def quotes(self) -> Any:
        self._require_flag(self.manifest.quotes_read, "quotes")
        from app.core import quotes as _q  # noqa: PLC0415
        return _q

    @property
    def feed(self) -> Any:
        self._require_flag(self.manifest.feed_read, "feed")
        from app.core.feed import get_feed  # noqa: PLC0415
        return get_feed()

    @property
    def paper(self) -> Any:
        self._require_flag(self.manifest.paper_read, "paper")
        if callable(hook := _get_hook("paper.service")):
            return hook()
        from app.plugins.paper.service import get_service  # noqa: PLC0415
        return get_service()

    @property
    def amv_live(self) -> Any:
        self._require_flag(self.manifest.amv_live, "amv_live")
        from app.core import amvlive as _al  # noqa: PLC0415
        return _al

    def _write_whitelisted_json(self, kind: str, name: str, path: Path, payload: dict[str, Any], *, indent: int | None) -> Path:
        backup_dir = paths.OUT_DIR / "backups" / name
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        if path.is_file():
            with contextlib.suppress(Exception):
                (backup_dir / f"{stamp}.json").write_bytes(path.read_bytes())
                for old in sorted(backup_dir.glob("*.json"), key=lambda p: p.name)[:-200]:
                    with contextlib.suppress(OSError):
                        old.unlink()
        atomic_write_json_file(path, payload, indent=indent)
        invalidate_json_cache(path)
        size = 0
        with contextlib.suppress(Exception):
            size = path.stat().st_size
            with open(backup_dir / "audit.log", "a", encoding="utf-8") as f:
                f.write(f"{stamp}\tplugin={self.id}\tfile={name}\tbytes={size}\n")
        self._logger.info("%s %s by %s (%d bytes)", kind, name, self.id, size)
        return path

    def _sim_write_gate(self, op: str, name: str, payload: Any = None) -> tuple[bool, Any]:
        sc = _sim_mod()
        if not sc.is_replay():
            return False, None
        if callable(hook := _get_hook("sim.write_sandbox")):
            res = hook(op, name, payload, sc.get_sim_context())
            if res is not None and res is not False:
                return True, res
        raise PermissionError("SimReadOnly: 回放态禁止写入生产数据")

    def _checked_json_write(
        self, kind: str, name: str, payload: dict[str, Any], declared: Sequence[str] | frozenset[str],
        field_label: str, resolver: Callable[[str], Path | None], wl_label: str, *, indent: int | None,
    ) -> Path:
        path = self._require_whitelisted(name, declared, field_label, resolver, wl_label)
        if not isinstance(payload, dict):
            raise ValueError(f"{kind} 的 payload 必须是 dict")
        handled, res = self._sim_write_gate(kind, name, payload)
        return res if handled else self._write_whitelisted_json(kind, name, path, payload, indent=indent)

    def panel_write(self, name: str, payload: dict[str, Any]) -> Path:
        return self._checked_json_write("panel_write", name, payload, self.manifest.panel_write, "write", paths.panel_writable, "可写白名单（WRITABLE_PANEL）", indent=2)

    @contextlib.contextmanager
    def panel_lock(self, name: str, timeout_s: float = 15.0):
        lock_target = self._require_whitelisted(name, self.manifest.panel_write, "write", paths.panel_writable, "可写白名单（WRITABLE_PANEL）")
        if _sim_mod().is_replay():
            handled, res = self._sim_write_gate("panel_lock", name, None)
            if not (handled and isinstance(res, (str, Path))):
                yield ""
                return
            lock_target = Path(res)
        try:
            with exclusive_lock(lock_target, timeout_s=timeout_s) as sentinel:
                yield str(sentinel)
        except FileLockTimeout:
            raise LockTimeoutError(f"文件锁超时（{float(timeout_s):.0f}s）：{name}") from None

    def jsonl_append(self, name: str, record: dict[str, Any], *, truncate_at: int = 0, keep_lines: int = 0) -> Path:
        path = self._require_whitelisted(name, self.manifest.jsonl_write, "jsonl", paths.jsonl_writable, "追加写白名单（WRITABLE_JSONL）")
        if not isinstance(record, dict):
            raise ValueError("jsonl_append 的 record 必须是 dict")
        handled, res = self._sim_write_gate("jsonl_append", name, record)
        if handled:
            return res
        with exclusive_lock(path, timeout_s=10.0):
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            if truncate_at > 0 and keep_lines > 0:
                with contextlib.suppress(OSError):
                    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
                    if len(lines) > truncate_at:
                        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
                        tmp.write_text("".join(lines[-keep_lines:]), encoding="utf-8")
                        os.replace(tmp, path)
        return path

    def ops_run(self, name: str, timeout_s: float = 30.0) -> dict[str, Any]:
        self._require_flag(self.manifest.ops_run, "ops_run")
        handled, res = self._sim_write_gate("ops_run", name, {"timeout_s": timeout_s})
        if handled:
            return res
        if callable(hook := _get_hook("ops.run")):
            return hook(name, timeout_s=timeout_s)
        from app.plugins.ops import ops_run as _ops_run  # noqa: PLC0415
        try:
            return _ops_run.run(name, timeout_s=timeout_s, ctx=self)
        except _ops_run.OpsRunError as exc:
            raise RuntimeError(str(exc)) from exc

    def ops_action(self, name: str) -> dict[str, Any]:
        self._require_flag(self.manifest.ops_run, "ops_run")
        handled, res = self._sim_write_gate("ops_action", name, None)
        if handled:
            return res
        if callable(hook := _get_hook("ops.action")):
            return hook(name)
        from app.plugins.ops import ops_run as _ops_run  # noqa: PLC0415
        return _ops_run.run_action(name, ctx=self)

    def state_json(self, name: str) -> dict[str, Any]:
        path = self._require_whitelisted(name, self.manifest.state_write, "state", paths.state_readable, "状态白名单（READABLE_STATE / WRITABLE_STATE）")
        sc = _sim_mod()
        if sc.is_replay() and callable(hook := _get_hook("sim.state_json")) and isinstance(sim_doc := hook(name, sc.get_sim_context()), dict):
            return copy.copy(sim_doc)
        if not path.is_file():
            raise FileNotFoundError(f"状态文件不存在: {path}")
        if not isinstance(data := _loads_json_bytes(path.read_bytes()), dict):
            raise ValueError(f"状态文件顶层必须是对象: {path}")
        return data

    def state_write(self, name: str, payload: dict[str, Any]) -> Path:
        return self._checked_json_write("state_write", name, payload, self.manifest.state_write, "state", paths.state_writable, "可写状态白名单（WRITABLE_STATE）", indent=2)

    def misc_write(self, name: str, payload: dict[str, Any]) -> Path:
        return self._checked_json_write("misc_write", name, payload, self.manifest.misc_write, "misc", paths.misc_writable, "可写缓存白名单（WRITABLE_MISC）", indent=None)

    def cache_read(self, name: str) -> dict[str, Any]:
        if _sim_mod().is_replay():
            raise FileNotFoundError(f"回放态禁读实时缓存: {self.id}/{name}")
        path = paths.plugin_cache_path(self.id, name)
        if not isinstance(data := _loads_json_bytes(path.read_bytes()), dict):
            raise ValueError("缓存顶层必须是对象: %s" % path)
        return data

    @staticmethod
    def _atomic_write_text(path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        invalidate_json_cache(path)
        return path

    def cache_write(self, name: str, payload: dict[str, Any]) -> Path:
        if not isinstance(payload, dict):
            raise ValueError("cache_write 的 payload 必须是 dict")
        if _sim_mod().is_replay():
            return paths.OUT_DIR / "_cache" / self.id / f"{name}.json"
        return self._atomic_write_text(paths.plugin_cache_path(self.id, name), json.dumps(payload, ensure_ascii=False, separators=(",", ":")))

    def output_write(self, name: str, payload: dict[str, Any] | list[Any]) -> Path:
        if not isinstance(payload, (dict, list)):
            raise ValueError("output_write 的 payload 必须是 dict 或 list")
        return self._atomic_write_text(paths.plugin_output_file(self.id, name), json.dumps(payload, ensure_ascii=False, separators=(",", ":")))

    def _resolve_data_file(self, rel_path: str) -> Path:
        raw = str(rel_path or "").strip()
        if not raw or "\x00" in raw or Path(raw).is_absolute():
            raise ValueError(f"非法相对路径: {rel_path!r}")
        base = self.data_dir.resolve()
        target = (base / raw).resolve()
        try:
            target.relative_to(base)
        except ValueError as exc:
            raise ValueError(f"路径越出本插件 data_dir: {rel_path!r}") from exc
        if target == base:
            raise ValueError("不能将 data_dir 本身作为文件路径")
        return target

    def data_write_text(self, rel_path: str, content: str) -> Path:
        if not isinstance(content, str):
            raise ValueError("data_write_text 的 content 必须是 str")
        return self._atomic_write_text(self._resolve_data_file(rel_path), content)

    def data_append_text(self, rel_path: str, content: str) -> Path:
        if not isinstance(content, str):
            raise ValueError("data_append_text 的 content 必须是 str")
        target = self._resolve_data_file(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as f:
            f.write(content)
        return target

    def register_hook(self, name: str, fn: Any) -> None:
        from app.core.contract import register_hook  # noqa: PLC0415
        register_hook(name, fn)

    def notify_status(self) -> dict[str, Any]:
        from app.core import notify as _notify  # noqa: PLC0415
        return _notify.status()

    def output_read(self, plugin_id: str, name: str, default: Any = None) -> Any:
        path = paths.plugin_output_file(plugin_id, name)
        if plugin_id != self.id and plugin_id not in self.manifest.depends and plugin_id not in self.manifest.outputs_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.depends 声明依赖 {plugin_id}，禁止读取其产物")
        if not path.is_file():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default

    def run_subprocess(self, name: str, args: Sequence[str] = (), *, timeout_s: float | None = None) -> dict[str, Any]:
        if name not in self.manifest.subprocesses:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.subprocesses 声明 {name}")
        if (spec := paths.subprocess_spec(name)) is None:
            raise PermissionError(f"{name} 不在核心子进程白名单（ALLOWED_SUBPROCESSES）内")
        if isinstance(args, (str, bytes)) or not isinstance(args, Sequence):
            raise ValueError("args 必须是字符串序列")
        clean_args: list[str] = []
        for item in args:
            if not isinstance(item, str) or "\x00" in item:
                raise ValueError("args 只允许不含 NUL 的字符串")
            clean_args.append(item)

        handled, res = self._sim_write_gate("run_subprocess", name, {"args": clean_args, "timeout_s": timeout_s})
        if handled:
            return res

        eff_timeout = max(0.05, min(float(timeout_s), spec.timeout_s)) if timeout_s is not None else spec.timeout_s
        run_kwargs: dict[str, Any] = {
            "cwd": str(spec.cwd or paths.PANEL_V2_DIR), "capture_output": True, "text": True,
            "encoding": "utf-8", "errors": "replace", "timeout": eff_timeout, "shell": False, "check": False,
        }
        if sys.platform == "win32":
            run_kwargs["creationflags"] = 0x08000000
        started, timed_out, rc, stdout, stderr = time.perf_counter(), False, None, "", ""
        try:
            proc = subprocess.run([*spec.cmd, *clean_args], **run_kwargs)
            rc, stdout, stderr = proc.returncode, proc.stdout or "", proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = (exc.stderr if isinstance(exc.stderr, str) else "") or f"timeout after {eff_timeout}s"

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        ok = (not timed_out) and rc == 0
        with contextlib.suppress(OSError):
            log_dir = paths.OUT_DIR / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / "subprocess.log", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\tplugin={self.id}\tname={name}\tok={ok}\trc={rc}\tms={duration_ms}\ttimed_out={timed_out}\n")
        self._logger.info("subprocess %s by %s: ok=%s rc=%s ms=%.1f", name, self.id, ok, rc, duration_ms)
        return {"ok": ok, "name": name, "returncode": rc, "duration_ms": duration_ms, "stdout": stdout, "stderr": stderr, "timed_out": timed_out}

    _PROVIDER_SDK_RULES: dict[str, tuple[frozenset[str], tuple[str, ...]]] = {
        "eltdx": (frozenset({"quotes", "quotes_ex", "live_quotes", "feed", "amv_live"}), ("envs/qmt312",)),
        "xtquant": (frozenset({"feed", "amv_live"}), ()),
        "xtquant.xtdata": (frozenset({"feed", "amv_live"}), ()),
        "engine.executor.amv_live": (frozenset({"amv_live"}), ("engine",)),
    }

    def import_provider_sdk(self, module_name: str) -> Any:
        if self.manifest.kind != "provider":
            raise PermissionError(f"插件 {self.id} 非 provider（kind={self.manifest.kind}），禁止调用 import_provider_sdk")
        if (rule := self._PROVIDER_SDK_RULES.get(module_name)) is None:
            raise PermissionError(f"模块 {module_name!r} 不在 provider SDK 白名单内")
        req_caps, rel_dirs = rule
        if not (set(self.manifest.provides) & req_caps):
            raise PermissionError(f"插件 {self.id} 未在 manifest.provides 声明所需能力 {sorted(req_caps)}，禁止导入 {module_name}")
        target = "executor.amv_live" if module_name == "engine.executor.amv_live" else module_name
        if target != module_name and not (paths.WS / "engine" / "executor" / "amv_live.py").is_file():
            raise ModuleNotFoundError(f"No module named {module_name!r}")
        with _LIB_IMPORT_LOCK:
            path_before = list(sys.path)
            try:
                sys.path[:0] = [str(paths.WS / rel if rel else paths.WS) for rel in rel_dirs]
                return importlib.import_module(target)
            finally:
                sys.path[:] = path_before

    def lib(self, name: str) -> Any:
        if name not in self.manifest.lib_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.lib 声明 {name}")
        if (cached := self._libs.get(name)) is not None:
            return cached
        if (spec_info := paths.lib_spec(name)) is None:
            raise PermissionError(f"{name} 不在核心口径库白名单内")
        if not (path := spec_info.path).is_file():
            raise FileNotFoundError(f"口径库不存在: {path}")
        if banned := find_forbidden_lib_usage(path.read_text(encoding="utf-8", errors="replace")):
            raise ContractError(f"口径库 {name} 含 import 期副作用（禁止）：{banned}")
        module_name = f"_panel_v2_lib_{name}"
        with _LIB_IMPORT_LOCK:
            module = sys.modules.get(module_name)
            if module is None:
                spec = importlib.util.spec_from_file_location(module_name, path)
                if spec is None or spec.loader is None:
                    raise ContractError(f"无法为口径库 {name} 建立 import spec")
                module = importlib.util.module_from_spec(spec)
                path_before, parent = list(sys.path), str(path.parent)
                if parent not in sys.path:
                    sys.path.append(parent)
                try:
                    sys.modules[module_name] = module
                    spec.loader.exec_module(module)
                except Exception as exc:  # noqa: BLE001
                    sys.modules.pop(module_name, None)
                    raise ContractError(f"口径库 {name} 导入失败: {type(exc).__name__}: {exc}") from exc
                finally:
                    sys.path[:] = [p for p in path_before if p != parent]
        if missing := [sym for sym in spec_info.exports if not hasattr(module, sym)]:
            raise ContractError(f"口径库 {name} 缺少声明导出的符号: {missing}")
        self._libs[name] = types.SimpleNamespace(**{sym: getattr(module, sym) for sym in spec_info.exports})
        return self._libs[name]
