# -*- coding: utf-8 -*-
"""插件受控运行时上下文（PluginContext）与只读 JSON stat 缓存。"""
from __future__ import annotations

import contextlib
import copy
import importlib
import importlib.util
import json
import logging
import sqlite3
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import quote

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover - stdlib 兜底
    _orjson = None  # type: ignore[assignment]

from app.core import paths
from app.core._file_io import FileLockTimeout, atomic_write_json_file, exclusive_lock
from app.core.arch_guard import find_forbidden_lib_usage
from app.core.manifest import ContractError, LockTimeoutError, Manifest

_LIB_IMPORT_LOCK = threading.Lock()
_JSON_CACHE_LOCK = threading.RLock()
_JSON_READ_CACHE: dict[Path, tuple[int, int, Any]] = {}


def _loads_json_bytes(raw: bytes) -> Any:
    if _orjson is not None:
        return _orjson.loads(raw)
    return json.loads(raw.decode("utf-8"))


def invalidate_json_cache(path: Path | None = None) -> None:
    """清除核心只读 JSON 文件缓存（全清或按路径清）。"""
    with _JSON_CACHE_LOCK:
        if path is None:
            _JSON_READ_CACHE.clear()
        else:
            _JSON_READ_CACHE.pop(path.resolve(), None)


def _read_json_file(path: Path, *, use_cache: bool = True) -> Any:
    """读 UTF-8 JSON 文件；启用缓存时按 `(mtime_ns, size)` 命中并做顶层浅拷贝。"""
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
        hit = _JSON_READ_CACHE.get(key)
        if hit is not None and hit[0] == sig[0] and hit[1] == sig[1]:
            val = hit[2]
            return copy.copy(val) if isinstance(val, (dict, list)) else val

    data = _loads_json_bytes(key.read_bytes())
    with _JSON_CACHE_LOCK:
        if len(_JSON_READ_CACHE) >= 256:
            _JSON_READ_CACHE.clear()
        _JSON_READ_CACHE[key] = (sig[0], sig[1], data)
    return copy.copy(data) if isinstance(data, (dict, list)) else data


class PluginContext:
    """插件唯一受控资源入口：db_read / panel_json / json_read / lib / quotes / feed / paper / write。"""

    def __init__(self, manifest: Manifest) -> None:
        self.manifest = manifest
        self._logger = logging.getLogger(f"panel_v2.plugin.{manifest.id}")
        self._data_dir: Path | None = None
        self._libs: dict[str, Any] = {}

    @property
    def id(self) -> str:
        return self.manifest.id

    @property
    def config(self) -> dict[str, Any]:
        """manifest.config 的副本；改它不影响清单。"""
        return copy.deepcopy(self.manifest.config)

    @property
    def data_dir(self) -> Path:
        if self._data_dir is None:
            self._data_dir = paths.plugin_out_dir(self.manifest.id)
        return self._data_dir

    @property
    def logger(self) -> logging.Logger:
        return self._logger

    def panel_json(self, name: str) -> dict[str, Any]:
        """只读加载白名单 panel JSON（回放态 Fail-Closed，仅经 sim.panel_json 钩子放行）。"""
        if name not in self.manifest.panel_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.panel 声明 {name}")
        path = paths.panel_path(name)
        if path is None:
            raise PermissionError(f"{name} 不在核心只读 panel 白名单内")
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            from app.core.contract import get_hook  # noqa: PLC0415

            hook = get_hook("sim.panel_json")
            if callable(hook):
                sim_doc = hook(name, _sc.get_sim_context())
                if isinstance(sim_doc, dict):
                    return copy.copy(sim_doc)
            raise FileNotFoundError(f"回放态禁读实时快照: {name}")
        if not path.is_file():
            raise FileNotFoundError(f"panel JSON 不存在: {path}")
        data = _read_json_file(path, use_cache=(name not in paths.WRITABLE_PANEL))
        if not isinstance(data, dict):
            raise ValueError(f"panel JSON 顶层必须是对象: {path}")
        return data

    def json_read(self, name: str) -> Any:
        """只读加载白名单生产 JSON（非 data/panel）。"""
        if name not in self.manifest.json_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.json 声明 {name}")
        path = paths.json_path(name)
        if path is None:
            raise PermissionError(f"{name} 不在核心只读 JSON 白名单内")
        if not path.is_file():
            raise FileNotFoundError(f"JSON 不存在: {path}")
        return _read_json_file(path, use_cache=True)

    def text_dir(self, name: str) -> Path:
        """只读文本目录白名单。"""
        if name not in self.manifest.text_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.text 声明 {name}")
        path = paths.text_dir(name)
        if path is None:
            raise PermissionError(f"{name} 不在核心只读文本目录白名单内")
        if not path.is_dir():
            raise FileNotFoundError(f"文本目录不存在: {path}")
        return path

    def parquet_dir(self, name: str) -> Path:
        """只读 Parquet 目录白名单（CONTRACT §4.12）。"""
        if name not in self.manifest.parquet_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.parquet 声明 {name}")
        path = paths.parquet_dir(name)
        if path is None:
            raise PermissionError(f"{name} 不在核心只读 Parquet 目录白名单内")
        if not path.is_dir():
            raise FileNotFoundError(f"Parquet 目录不存在: {path}")
        return path

    def db_read(self, name: str) -> sqlite3.Connection:
        if name not in self.manifest.data_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.read 声明 {name}")
        path = paths.db_path(name)
        if path is None:
            raise PermissionError(f"{name} 不在核心只读白名单内")
        if not path.is_file():
            raise FileNotFoundError(f"数据库不存在: {path}")
        uri = "file:" + quote(path.resolve().as_posix(), safe="/:") + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA cache_size=-65536")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA mmap_size=268435456")
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            _sc.apply_sqlite_time_veil(conn, name, _sc.get_sim_context())
        conn.execute("PRAGMA query_only=ON")
        return conn

    @property
    def sim(self) -> Any:
        """可插拔时光机只读门面（CONTRACT §4.13）。"""
        from app.core import sim_clock as _sc  # noqa: PLC0415

        return _sc

    @property
    def trade_clock(self) -> Any:
        from app.core import trade_clock as _tc  # noqa: PLC0415

        return _tc

    @property
    def quotes(self) -> Any:
        if not self.manifest.quotes_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.quotes 声明 true")
        from app.core import quotes as _q  # noqa: PLC0415

        return _q

    @property
    def feed(self) -> Any:
        if not self.manifest.feed_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.feed 声明 true")
        from app.core.feed import get_feed  # noqa: PLC0415

        return get_feed()

    @property
    def paper(self) -> Any:
        if not self.manifest.paper_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.paper 声明 true")
        from app.core.contract import get_hook  # noqa: PLC0415

        hook = get_hook("paper.service")
        if callable(hook):
            return hook()
        from app.plugins.paper.service import get_service  # noqa: PLC0415

        return get_service()

    @property
    def amv_live(self) -> Any:
        if not self.manifest.amv_live:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.amv_live 声明 true")
        from app.core import amvlive as _al  # noqa: PLC0415

        return _al

    def _write_whitelisted_json(
        self,
        kind: str,
        name: str,
        path: Path,
        payload: dict[str, Any],
        *,
        indent: int | None,
    ) -> Path:
        """白名单 JSON 原子写公共实现：备份（保留 200 份）+ 原子替换 + 审计 + 清缓存。"""
        from datetime import datetime as _dt

        backup_dir = paths.OUT_DIR / "backups" / name
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = _dt.now().strftime("%Y%m%d_%H%M%S_%f")

        if path.is_file():
            try:
                (backup_dir / f"{stamp}.json").write_bytes(path.read_bytes())
                cand = sorted(backup_dir.glob("*.json"), key=lambda p: p.name)
                if len(cand) > 200:
                    for old in cand[:-200]:
                        try:
                            old.unlink()
                        except OSError:
                            pass
            except Exception:  # noqa: BLE001
                pass

        atomic_write_json_file(path, payload, indent=indent)
        invalidate_json_cache(path)

        size = 0
        try:
            size = path.stat().st_size
            with open(backup_dir / "audit.log", "a", encoding="utf-8") as f:
                f.write(f"{stamp}\tplugin={self.id}\tfile={name}\tbytes={size}\n")
        except Exception:  # noqa: BLE001
            pass
        self._logger.info("%s %s by %s (%d bytes)", kind, name, self.id, size)
        return path

    def _sim_write_gate(self, op: str, name: str, payload: Any = None) -> tuple[bool, Any]:
        """回放态写闸门：优先查 `sim.write_sandbox` 放行并重定向；未放行一律抛 SimReadOnly。"""
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if not _sc.is_replay():
            return False, None
        from app.core.contract import get_hook  # noqa: PLC0415

        hook = get_hook("sim.write_sandbox")
        if callable(hook):
            res = hook(op, name, payload, _sc.get_sim_context())
            if res is not None and res is not False:
                return True, res
        raise PermissionError("SimReadOnly: 回放态禁止写入生产数据")

    def panel_write(self, name: str, payload: dict[str, Any]) -> Path:
        """原子写白名单生产 JSON（CONTRACT §4.2）。"""
        if name not in self.manifest.panel_write:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.write 声明 {name}")
        path = paths.panel_writable(name)
        if path is None:
            raise PermissionError(f"{name} 不在可写白名单（WRITABLE_PANEL）内")
        if not isinstance(payload, dict):
            raise ValueError("panel_write 的 payload 必须是 dict")
        handled, res = self._sim_write_gate("panel_write", name, payload)
        if handled:
            return res
        return self._write_whitelisted_json("panel_write", name, path, payload, indent=2)

    @contextlib.contextmanager
    def panel_lock(self, name: str, timeout_s: float = 15.0):
        """对白名单内 `data.write` 文件的跨进程独占锁（`<path>.lock`）。"""
        if name not in self.manifest.panel_write:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.write 声明 {name}")
        path = paths.panel_writable(name)
        if path is None:
            raise PermissionError(f"{name} 不在可写白名单（WRITABLE_PANEL）内")
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            handled, res = self._sim_write_gate("panel_lock", name, None)
            if handled and isinstance(res, (str, Path)):
                try:
                    with exclusive_lock(Path(res), timeout_s=timeout_s) as sentinel:
                        yield str(sentinel)
                except FileLockTimeout:
                    raise LockTimeoutError(f"文件锁超时（{float(timeout_s):.0f}s）：{name}") from None
                return
            yield ""
            return
        try:
            with exclusive_lock(path, timeout_s=timeout_s) as sentinel:
                yield str(sentinel)
        except FileLockTimeout:
            raise LockTimeoutError(f"文件锁超时（{float(timeout_s):.0f}s）：{name}") from None

    def jsonl_append(
        self,
        name: str,
        record: dict[str, Any],
        *,
        truncate_at: int = 0,
        keep_lines: int = 0,
    ) -> Path:
        """向白名单内追加型 JSONL 流水/审计文件写一行（可选截断，带文件锁）。"""
        if name not in self.manifest.jsonl_write:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.jsonl 声明 {name}")
        path = paths.jsonl_writable(name)
        if path is None:
            raise PermissionError(f"{name} 不在追加写白名单（WRITABLE_JSONL）内")
        if not isinstance(record, dict):
            raise ValueError("jsonl_append 的 record 必须是 dict")
        handled, res = self._sim_write_gate("jsonl_append", name, record)
        if handled:
            return res

        import os as _os

        with exclusive_lock(path, timeout_s=10.0):
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            if truncate_at > 0 and keep_lines > 0:
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        lines = f.readlines()
                    if len(lines) > truncate_at:
                        tmp = path.with_name(f"{path.name}.{_os.getpid()}.{threading.get_ident()}.tmp")
                        with open(tmp, "w", encoding="utf-8") as f:
                            f.writelines(lines[-keep_lines:])
                        _os.replace(tmp, path)
                except OSError:
                    pass
        return path

    def ops_run(self, name: str, timeout_s: float = 30.0) -> dict[str, Any]:
        if not self.manifest.ops_run:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.ops_run 声明 true")
        handled, res = self._sim_write_gate("ops_run", name, {"timeout_s": timeout_s})
        if handled:
            return res
        from app.core.contract import get_hook  # noqa: PLC0415

        hook = get_hook("ops.run")
        if callable(hook):
            return hook(name, timeout_s=timeout_s)
        from app.plugins.ops import ops_run as _ops_run  # noqa: PLC0415

        try:
            return _ops_run.run(name, timeout_s=timeout_s, ctx=self)
        except _ops_run.OpsRunError as exc:
            raise RuntimeError(str(exc)) from exc

    def ops_action(self, name: str) -> dict[str, Any]:
        if not self.manifest.ops_run:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.ops_run 声明 true")
        handled, res = self._sim_write_gate("ops_action", name, None)
        if handled:
            return res
        from app.core.contract import get_hook  # noqa: PLC0415

        hook = get_hook("ops.action")
        if callable(hook):
            return hook(name)
        from app.plugins.ops import ops_run as _ops_run  # noqa: PLC0415

        return _ops_run.run_action(name, ctx=self)

    def state_json(self, name: str) -> dict[str, Any]:
        if name not in self.manifest.state_write:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.state 声明 {name}")
        path = paths.state_readable(name)
        if path is None:
            raise PermissionError(f"{name} 不在状态白名单（READABLE_STATE / WRITABLE_STATE）内")
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            from app.core.contract import get_hook  # noqa: PLC0415

            hook = get_hook("sim.state_json")
            if callable(hook):
                sim_doc = hook(name, _sc.get_sim_context())
                if isinstance(sim_doc, dict):
                    return copy.copy(sim_doc)
        if not path.is_file():
            raise FileNotFoundError(f"状态文件不存在: {path}")
        data = _loads_json_bytes(path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError(f"状态文件顶层必须是对象: {path}")
        return data

    def state_write(self, name: str, payload: dict[str, Any]) -> Path:
        if name not in self.manifest.state_write:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.state 声明 {name}")
        path = paths.state_writable(name)
        if path is None:
            raise PermissionError(f"{name} 不在可写状态白名单（WRITABLE_STATE）内")
        if not isinstance(payload, dict):
            raise ValueError("state_write 的 payload 必须是 dict")
        handled, res = self._sim_write_gate("state_write", name, payload)
        if handled:
            return res
        return self._write_whitelisted_json("state_write", name, path, payload, indent=2)

    def misc_write(self, name: str, payload: dict[str, Any]) -> Path:
        if name not in self.manifest.misc_write:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.misc 声明 {name}")
        path = paths.misc_writable(name)
        if path is None:
            raise PermissionError(f"{name} 不在可写缓存白名单（WRITABLE_MISC）内")
        if not isinstance(payload, dict):
            raise ValueError("misc_write 的 payload 必须是 dict")
        handled, res = self._sim_write_gate("misc_write", name, payload)
        if handled:
            return res
        return self._write_whitelisted_json("misc_write", name, path, payload, indent=None)

    def cache_read(self, name: str) -> dict[str, Any]:
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            raise FileNotFoundError(f"回放态禁读实时缓存: {self.id}/{name}")
        path = paths.plugin_cache_path(self.id, name)
        data = _loads_json_bytes(path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("缓存顶层必须是对象: %s" % path)
        return data

    @staticmethod
    def _atomic_write_text(path: Path, text: str) -> Path:
        import os as _os

        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{_os.getpid()}.{threading.get_ident()}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            _os.fsync(f.fileno())
        _os.replace(tmp, path)
        invalidate_json_cache(path)
        return path

    def cache_write(self, name: str, payload: dict[str, Any]) -> Path:
        if not isinstance(payload, dict):
            raise ValueError("cache_write 的 payload 必须是 dict")
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            return paths.OUT_DIR / "_cache" / self.id / f"{name}.json"
        path = paths.plugin_cache_path(self.id, name)
        return self._atomic_write_text(
            path, json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )

    def output_write(self, name: str, payload: dict[str, Any] | list[Any]) -> Path:
        if not isinstance(payload, (dict, list)):
            raise ValueError("output_write 的 payload 必须是 dict 或 list")
        path = paths.plugin_output_file(self.id, name)
        return self._atomic_write_text(
            path, json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )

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
        target = self._resolve_data_file(rel_path)
        return self._atomic_write_text(target, content)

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
        if (
            plugin_id != self.id
            and plugin_id not in self.manifest.depends
            and plugin_id not in self.manifest.outputs_read
        ):
            raise PermissionError(
                f"插件 {self.id} 未在 manifest.depends 声明依赖 {plugin_id}，禁止读取其产物"
            )
        if not path.is_file():
            return default
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            return default

    def run_subprocess(
        self,
        name: str,
        args: Sequence[str] = (),
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """受控运行核心白名单子进程（shell=False、超时与审计落盘）。"""
        from datetime import datetime as _dt

        if name not in self.manifest.subprocesses:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.subprocesses 声明 {name}")
        spec = paths.subprocess_spec(name)
        if spec is None:
            raise PermissionError(f"{name} 不在核心子进程白名单（ALLOWED_SUBPROCESSES）内")
        if isinstance(args, (str, bytes)) or not isinstance(args, Sequence):
            raise ValueError("args 必须是字符串序列")
        clean_args: list[str] = []
        for item in args:
            if not isinstance(item, str) or "\x00" in item:
                raise ValueError("args 只允许不含 NUL 的字符串")
            clean_args.append(item)

        handled, res = self._sim_write_gate(
            "run_subprocess", name, {"args": clean_args, "timeout_s": timeout_s}
        )
        if handled:
            return res

        eff_timeout = spec.timeout_s
        if timeout_s is not None:
            eff_timeout = max(0.05, min(float(timeout_s), spec.timeout_s))

        cmd = [*spec.cmd, *clean_args]
        work_dir = str(spec.cwd or paths.PANEL_V2_DIR)
        run_kwargs: dict[str, Any] = {
            "cwd": work_dir,
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": eff_timeout,
            "shell": False,
            "check": False,
        }
        if sys.platform == "win32":
            run_kwargs["creationflags"] = 0x08000000
        started = time.perf_counter()
        timed_out = False
        rc: int | None = None
        stdout = ""
        stderr = ""
        try:
            proc = subprocess.run(cmd, **run_kwargs)
            rc = proc.returncode
            stdout = proc.stdout or ""
            stderr = proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = (exc.stderr if isinstance(exc.stderr, str) else "") or f"timeout after {eff_timeout}s"

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        ok = (not timed_out) and rc == 0
        try:
            log_dir = paths.OUT_DIR / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            stamp = _dt.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(log_dir / "subprocess.log", "a", encoding="utf-8") as f:
                f.write(
                    f"{stamp}\tplugin={self.id}\tname={name}\tok={ok}\trc={rc}\tms={duration_ms}\ttimed_out={timed_out}\n"
                )
        except OSError:
            pass
        self._logger.info("subprocess %s by %s: ok=%s rc=%s ms=%.1f", name, self.id, ok, rc, duration_ms)
        return {
            "ok": ok,
            "name": name,
            "returncode": rc,
            "duration_ms": duration_ms,
            "stdout": stdout,
            "stderr": stderr,
            "timed_out": timed_out,
        }

    _PROVIDER_SDK_RULES: dict[str, tuple[frozenset[str], tuple[str, ...]]] = {
        "eltdx": (
            frozenset({"quotes", "quotes_ex", "live_quotes", "feed", "amv_live"}),
            ("envs/qmt312",),
        ),
        "xtquant": (
            frozenset({"feed", "amv_live"}),
            (),
        ),
        "xtquant.xtdata": (
            frozenset({"feed", "amv_live"}),
            (),
        ),
        "engine.executor.amv_live": (
            frozenset({"amv_live"}),
            ("", "engine"),
        ),
    }

    def import_provider_sdk(self, module_name: str) -> Any:
        """受控导入 provider 专用外部 SDK（隔离 sys.path 改动，严禁非 provider 调用）。"""
        if self.manifest.kind != "provider":
            raise PermissionError(
                f"插件 {self.id} 非 provider（kind={self.manifest.kind}），禁止调用 import_provider_sdk"
            )
        rule = self._PROVIDER_SDK_RULES.get(module_name)
        if rule is None:
            raise PermissionError(f"模块 {module_name!r} 不在 provider SDK 白名单内")
        req_caps, rel_dirs = rule
        if not (set(self.manifest.provides) & req_caps):
            raise PermissionError(
                f"插件 {self.id} 未在 manifest.provides 声明所需能力 {sorted(req_caps)}，禁止导入 {module_name}"
            )
        extra_paths = [
            str(paths.WS / rel if rel else paths.WS)
            for rel in rel_dirs
        ]
        with _LIB_IMPORT_LOCK:
            path_before = list(sys.path)
            try:
                for p in extra_paths:
                    if p not in sys.path:
                        sys.path.append(p)
                return importlib.import_module(module_name)
            finally:
                sys.path[:] = path_before

    def lib(self, name: str) -> Any:
        """加载白名单口径库（纯函数模块），只返回声明的 exports 符号。"""
        if name not in self.manifest.lib_read:
            raise PermissionError(f"插件 {self.id} 未在 manifest.data.lib 声明 {name}")
        cached = self._libs.get(name)
        if cached is not None:
            return cached
        spec_info = paths.lib_spec(name)
        if spec_info is None:
            raise PermissionError(f"{name} 不在核心口径库白名单内")
        path = spec_info.path
        if not path.is_file():
            raise FileNotFoundError(f"口径库不存在: {path}")
        source = path.read_text(encoding="utf-8", errors="replace")
        banned = find_forbidden_lib_usage(source)
        if banned:
            raise ContractError(f"口径库 {name} 含 import 期副作用（禁止）：{banned}")
        module_name = f"_panel_v2_lib_{name}"
        with _LIB_IMPORT_LOCK:
            module = sys.modules.get(module_name)
            if module is None:
                spec = importlib.util.spec_from_file_location(module_name, path)
                if spec is None or spec.loader is None:
                    raise ContractError(f"无法为口径库 {name} 建立 import spec")
                module = importlib.util.module_from_spec(spec)
                path_before = list(sys.path)
                parent = str(path.parent)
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
        missing = [sym for sym in spec_info.exports if not hasattr(module, sym)]
        if missing:
            raise ContractError(f"口径库 {name} 缺少声明导出的符号: {missing}")
        facade = types.SimpleNamespace(
            **{sym: getattr(module, sym) for sym in spec_info.exports}
        )
        self._libs[name] = facade
        return facade
