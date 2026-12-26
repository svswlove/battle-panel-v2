# -*- coding: utf-8 -*-
"""tools/agent_bridge/_common.py · 路径解析、原子写盘、进程存活与脱敏基础工具。"""
from __future__ import annotations

import ctypes
import datetime as dt
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

PANEL_V2_DIR: Path = Path(__file__).resolve().parents[2]
_SH_TZ = dt.timezone(dt.timedelta(hours=8))

_REDACT_PATTERNS = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}", re.I), r"\1<REDACTED>"),
    (re.compile(r"([?&](?:token|wsTicket|api_key|key)=)[^&\s\"']+", re.I), r"\1<REDACTED>"),
    (re.compile(r"\b(sk-[A-Za-z0-9_\-]{12,})"), "<REDACTED_KEY>"),
    (re.compile(r"(\"token\"\s*:\s*\")[^\"]+(\")", re.I), r"\1<REDACTED>\2"),
    (re.compile(r"(\"api_key\"\s*:\s*\")[^\"]+(\")", re.I), r"\1<REDACTED>\2"),
)


class AgentBridgeError(RuntimeError):
    """agent_bridge 统一结构化异常。"""

    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = str(code or "BRIDGE_ERROR")
        self.message = str(message or self.code)
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": False,
            "error_code": self.code,
            "error": self.message,
        }
        payload.update(self.details)
        return payload


def now_dt() -> dt.datetime:
    return dt.datetime.now(tz=_SH_TZ)


def now_iso() -> str:
    return now_dt().isoformat(timespec="seconds")


def to_posix_path(path: Path | str) -> str:
    """统一输出 resolve 后的正斜杠绝对路径（防 Windows 中文/空格/反斜杠转义问题）。"""
    return Path(path).expanduser().resolve().as_posix()


def redact_text(text: str, *, max_len: int = 0) -> str:
    out = str(text or "")
    for pat, repl in _REDACT_PATTERNS:
        out = pat.sub(repl, out)
    if max_len > 0 and len(out) > max_len:
        out = out[-max_len:]
    return out


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def resolve_portable_root(portable_root: Path | str | None = None) -> Path | None:
    if portable_root is not None and str(portable_root).strip():
        return Path(portable_root).expanduser().resolve()
    env_root = str(os.environ.get("PANEL_V2_PORTABLE_ROOT") or "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    if PANEL_V2_DIR.name.lower() == "app":
        cand = PANEL_V2_DIR.parent.resolve()
        if (cand / "state").is_dir() or (cand / "runtime" / "python.exe").is_file():
            return cand
    return None


def _load_launcher_config(portable_root: Path | None) -> dict[str, Any]:
    if portable_root is None:
        return {}
    return _read_json_safe(portable_root / "state" / "launcher.json")


def resolve_workspace_dir(
    workspace_dir: Path | str | None = None,
    *,
    portable_root: Path | str | None = None,
) -> Path:
    if workspace_dir is not None and str(workspace_dir).strip():
        return Path(workspace_dir).expanduser().resolve()
    if env_ws := str(os.environ.get("PANEL_V2_WS") or "").strip():
        return Path(env_ws).expanduser().resolve()
    pr = resolve_portable_root(portable_root)
    if pr is not None:
        cfg = _load_launcher_config(pr)
        if str(cfg.get("mode") or "").strip().upper() == "DEMO":
            return (pr / "state" / "demo_ws").resolve()
        if cfg_ws := str(cfg.get("workspace_dir") or "").strip():
            return Path(cfg_ws).expanduser().resolve()
        if cfg_data := str(cfg.get("data_dir") or "").strip():
            return Path(cfg_data).expanduser().resolve().parent
        return pr
    if len(PANEL_V2_DIR.parents) >= 2:
        return PANEL_V2_DIR.parents[1].resolve()
    return PANEL_V2_DIR.parent.resolve()


def resolve_data_dir(
    data_dir: Path | str | None = None,
    *,
    workspace_dir: Path | str | None = None,
    portable_root: Path | str | None = None,
) -> Path:
    if data_dir is not None and str(data_dir).strip():
        return Path(data_dir).expanduser().resolve()
    if env_data := str(os.environ.get("PANEL_V2_DATA_DIR") or "").strip():
        return Path(env_data).expanduser().resolve()
    pr = resolve_portable_root(portable_root)
    if pr is not None:
        cfg = _load_launcher_config(pr)
        if str(cfg.get("mode") or "").strip().upper() == "DEMO":
            return (pr / "state" / "demo_ws" / "data").resolve()
        if cfg_data := str(cfg.get("data_dir") or "").strip():
            return Path(cfg_data).expanduser().resolve()
    return (resolve_workspace_dir(workspace_dir, portable_root=pr) / "data").resolve()


def resolve_out_dir(
    out_dir: Path | str | None = None,
    *,
    data_dir: Path | str | None = None,
    workspace_dir: Path | str | None = None,
    portable_root: Path | str | None = None,
) -> Path:
    if out_dir is not None and str(out_dir).strip():
        return Path(out_dir).expanduser().resolve()
    if env_out := str(os.environ.get("PANEL_V2_OUT_DIR") or "").strip():
        return Path(env_out).expanduser().resolve()
    return (resolve_data_dir(data_dir, workspace_dir=workspace_dir, portable_root=portable_root) / "panel_v2").resolve()


def resolve_python_exe(*, portable_root: Path | str | None = None) -> str:
    """优先探测 <PortableRoot>/runtime/python.exe，其次 launcher.json，最后回退 sys.executable。"""
    pr = resolve_portable_root(portable_root)
    if pr is not None:
        embedded = pr / "runtime" / "python.exe"
        if embedded.is_file():
            return to_posix_path(embedded)
        cfg = _load_launcher_config(pr)
        cfg_py = str(cfg.get("python_exe") or "").strip()
        if cfg_py and Path(cfg_py).is_file():
            return to_posix_path(cfg_py)
    return to_posix_path(sys.executable)


def resolve_runtime_port(*, portable_root: Path | str | None = None, default: int = 8810) -> int:
    pr = resolve_portable_root(portable_root)
    if pr is not None:
        p = pr / "state" / "runtime_port.txt"
        if p.is_file():
            try:
                val = int(p.read_text(encoding="utf-8").strip())
                if 1 <= val <= 65535:
                    return val
            except (OSError, ValueError):
                pass
    return int(default)


def assert_cwd_not_in_app(cwd: Path | str) -> None:
    """硬校验子进程/会话工作目录绝不驻留在 <Root>/app/ 或 PANEL_V2_DIR 内，防止阻塞热更新。"""
    target = Path(cwd).expanduser().resolve()
    forbidden = {PANEL_V2_DIR.resolve(), (PANEL_V2_DIR / "app").resolve()}
    for base in forbidden:
        if target == base or base in target.parents:
            raise AgentBridgeError(
                "INVALID_CWD",
                f"子进程工作目录严禁驻留在 app 代码目录内: {to_posix_path(target)}",
            )


def is_pid_alive(pid: int | None) -> bool:
    """零依赖跨平台进程存活探测。"""
    if pid is None:
        return False
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_int)
        if not handle:
            return kernel32.GetLastError() == ERROR_ACCESS_DENIED
        try:
            exit_code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok and exit_code.value == STILL_ACTIVE)
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid_int, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def atomic_write_text(path: Path, text: str) -> None:
    """同目录临时文件 + os.replace 原子写入（UTF-8 无 BOM）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, data: Any, *, indent: int = 2) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=indent) + "\n"
    atomic_write_text(path, payload)
