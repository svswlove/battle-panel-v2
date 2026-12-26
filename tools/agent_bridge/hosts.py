# -*- coding: utf-8 -*-
"""tools/agent_bridge/hosts.py · 零 Token 毫秒级宿主嗅探、偏好持久化与无静默降级选路。"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Mapping

import httpx

from tools.agent_bridge._common import (
    AgentBridgeError,
    atomic_write_json,
    is_pid_alive,
    now_iso,
    redact_text,
    resolve_out_dir,
    resolve_portable_root,
    to_posix_path,
)

HOST_PRIORITY: tuple[str, ...] = (
    "hana",
    "claude_code",
    "codex",
    "gemini_cli",
    "workbuddy",
    "web_ai",
)

HOST_SPECS: Mapping[str, Mapping[str, Any]] = MappingProxyType({
    "hana": MappingProxyType({
        "id": "hana",
        "tier": 1,
        "label": "HANA",
        "description": "本机 HANA 后台无头会话（自动派发与轮询）",
        "capabilities": MappingProxyType({
            "fs_local": True,
            "exec_local": True,
            "headless_spawn": True,
            "session_wake": True,
        }),
        "cli_bins": (),
        "cred_rel": (),
    }),
    "claude_code": MappingProxyType({
        "id": "claude_code",
        "tier": 1,
        "label": "Claude Code",
        "description": "本机 Claude Code CLI（订阅制 stdin 无头执行）",
        "capabilities": MappingProxyType({
            "fs_local": True,
            "exec_local": True,
            "headless_spawn": True,
            "session_wake": True,
        }),
        "cli_bins": ("claude",),
        "cred_rel": (".claude/.credentials.json",),
    }),
    "codex": MappingProxyType({
        "id": "codex",
        "tier": 1,
        "label": "Codex",
        "description": "本机 Codex CLI（订阅制 stdin 沙箱执行）",
        "capabilities": MappingProxyType({
            "fs_local": True,
            "exec_local": True,
            "headless_spawn": True,
            "session_wake": True,
        }),
        "cli_bins": ("codex",),
        "cred_rel": (".codex/auth.json",),
    }),
    "gemini_cli": MappingProxyType({
        "id": "gemini_cli",
        "tier": 1,
        "label": "Gemini CLI",
        "description": "本机 Gemini CLI（订阅制 stdin 无头执行）",
        "capabilities": MappingProxyType({
            "fs_local": True,
            "exec_local": True,
            "headless_spawn": True,
            "session_wake": False,
        }),
        "cli_bins": ("gemini",),
        "cred_rel": (".gemini/oauth_creds.json",),
    }),
    "workbuddy": MappingProxyType({
        "id": "workbuddy",
        "tier": 2,
        "label": "Workbuddy / Cursor",
        "description": "本地文件半自动（复制短指令执行，落盘自动提交）",
        "capabilities": MappingProxyType({
            "fs_local": True,
            "exec_local": True,
            "headless_spawn": False,
            "session_wake": False,
        }),
        "cli_bins": (),
        "cred_rel": (),
    }),
    "web_ai": MappingProxyType({
        "id": "web_ai",
        "tier": 3,
        "label": "豆包 / 网页端",
        "description": "纯剪贴板闭环（带防串台信封，粘贴后自动校验落盘）",
        "capabilities": MappingProxyType({
            "fs_local": False,
            "exec_local": False,
            "headless_spawn": False,
            "session_wake": False,
        }),
        "cli_bins": (),
        "cred_rel": (),
    }),
})


def resolve_host_config_path(
    *,
    config_path: Path | str | None = None,
    portable_root: Path | str | None = None,
    out_dir: Path | str | None = None,
) -> Path:
    """偏好持久化路径：显式参数 > PANEL_V2_AGENT_HOST_CONFIG > <PortableRoot>/state > <OUT_DIR>/state。"""
    if config_path is not None and str(config_path).strip():
        return Path(config_path).expanduser().resolve()
    env_cfg = str(os.environ.get("PANEL_V2_AGENT_HOST_CONFIG") or "").strip()
    if env_cfg:
        return Path(env_cfg).expanduser().resolve()
    pr = resolve_portable_root(portable_root)
    if pr is not None:
        return (pr / "state" / "agent_host.json").resolve()
    od = resolve_out_dir(out_dir, portable_root=pr)
    return (od / "state" / "agent_host.json").resolve()


def load_host_preferences(
    *,
    config_path: Path | str | None = None,
    portable_root: Path | str | None = None,
    out_dir: Path | str | None = None,
) -> dict[str, Any]:
    path = resolve_host_config_path(config_path=config_path, portable_root=portable_root, out_dir=out_dir)
    if not path.is_file():
        return {"preferred_host": "", "preferred_hana_agent": "", "updated_at": "", "config_path": to_posix_path(path)}
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"preferred_host": "", "preferred_hana_agent": "", "updated_at": "", "config_path": to_posix_path(path)}
    if not isinstance(doc, dict):
        return {"preferred_host": "", "preferred_hana_agent": "", "updated_at": "", "config_path": to_posix_path(path)}
    pref = str(doc.get("preferred_host") or "").strip().lower()
    if pref and pref not in HOST_SPECS:
        pref = ""
    return {
        "preferred_host": pref,
        "preferred_hana_agent": str(doc.get("preferred_hana_agent") or "").strip(),
        "updated_at": str(doc.get("updated_at") or "").strip(),
        "config_path": to_posix_path(path),
    }


def save_host_preferences(
    preferred_host: str,
    *,
    preferred_hana_agent: str = "",
    config_path: Path | str | None = None,
    portable_root: Path | str | None = None,
    out_dir: Path | str | None = None,
) -> dict[str, Any]:
    pref = str(preferred_host or "").strip().lower()
    if pref and pref not in HOST_SPECS:
        raise AgentBridgeError("UNKNOWN_HOST", f"不支持的宿主标识: {pref}")
    path = resolve_host_config_path(config_path=config_path, portable_root=portable_root, out_dir=out_dir)
    payload = {
        "preferred_host": pref,
        "preferred_hana_agent": str(preferred_hana_agent or "").strip(),
        "updated_at": now_iso(),
    }
    atomic_write_json(path, payload)
    return {**payload, "config_path": to_posix_path(path)}


def resolve_hana_home(hana_home: Path | str | None = None) -> Path:
    if hana_home is not None and str(hana_home).strip():
        return Path(hana_home).expanduser().resolve()
    raw = str(os.environ.get("HANA_HOME") or "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / ".hanako").resolve()


def read_hana_server_info(hana_home: Path | str | None = None) -> dict[str, Any] | None:
    home = resolve_hana_home(hana_home)
    info_path = home / "server-info.json"
    if not info_path.is_file():
        return None
    try:
        doc = json.loads(info_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    port = doc.get("port")
    token = str(doc.get("token") or "").strip()
    if not isinstance(port, int) or port <= 0 or not token:
        return None
    pid = doc.get("pid")
    return {
        "port": port,
        "token": token,
        "pid": pid if isinstance(pid, int) else None,
        "base_url": f"http://127.0.0.1:{port}",
        "server_info_path": to_posix_path(info_path),
    }


def _default_local_get(url: str, *, headers: dict[str, str], timeout: float) -> Any:
    with httpx.Client(trust_env=False, timeout=timeout) as cli:
        return cli.get(url, headers=headers)


def _base_entry(host_id: str) -> dict[str, Any]:
    spec = HOST_SPECS[host_id]
    caps = spec["capabilities"]
    return {
        "id": host_id,
        "tier": int(spec["tier"]),
        "label": str(spec["label"]),
        "description": str(spec["description"]),
        "available": False,
        "likely_authed": False,
        "capabilities": {
            "fs_local": bool(caps["fs_local"]),
            "exec_local": bool(caps["exec_local"]),
            "headless_spawn": bool(caps["headless_spawn"]),
            "session_wake": bool(caps["session_wake"]),
        },
        "executable": "",
        "reason": "",
        "agents": [],
    }


def _probe_hana(
    *,
    hana_home: Path | str | None = None,
    pid_checker: Callable[[int | None], bool] | None = None,
    http_get: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    entry = _base_entry("hana")
    info = read_hana_server_info(hana_home)
    if not info:
        entry["reason"] = "未检测到 ~/.hanako/server-info.json"
        return entry
    check_pid = pid_checker or is_pid_alive
    if info.get("pid") is not None and not check_pid(info["pid"]):
        entry["reason"] = f"HANA 进程未存活 (pid={info['pid']})"
        return entry
    getter = http_get or _default_local_get
    headers = {"Authorization": f"Bearer {info['token']}"}
    try:
        resp = getter(f"{info['base_url']}/api/agents", headers=headers, timeout=1.5)
        status = int(getattr(resp, "status_code", 0))
        if status != 200:
            entry["reason"] = f"HANA /api/agents 返回异常状态 {status}"
            return entry
        body = resp.json()
    except Exception as exc:  # noqa: BLE001
        entry["reason"] = f"无法直连本机 HANA 服务: {redact_text(str(exc), max_len=120)}"
        return entry
    raw_agents = body if isinstance(body, list) else (body.get("agents") if isinstance(body, dict) else [])
    agents: list[dict[str, Any]] = []
    for item in raw_agents or []:
        if not isinstance(item, dict):
            continue
        aid = str(item.get("id") or item.get("agentId") or "").strip()
        if not aid:
            continue
        agents.append({
            "id": aid,
            "name": str(item.get("name") or item.get("agentName") or aid).strip(),
        })
    entry["available"] = True
    entry["likely_authed"] = True
    entry["agents"] = agents
    entry["base_url"] = info["base_url"]
    return entry


def _candidate_cli_dirs(*, home_dir: Path, env: Mapping[str, str]) -> list[Path]:
    dirs: list[Path] = []
    if appdata := str(env.get("APPDATA") or "").strip():
        dirs.append(Path(appdata) / "npm")
    if local_appdata := str(env.get("LOCALAPPDATA") or "").strip():
        dirs.append(Path(local_appdata) / "Programs")
    if userprofile := str(env.get("USERPROFILE") or "").strip():
        dirs.append(Path(userprofile) / ".local" / "bin")
    dirs.append(home_dir / ".local" / "bin")
    seen: set[str] = set()
    uniq: list[Path] = []
    for d in dirs:
        key = str(d).lower()
        if key not in seen:
            seen.add(key)
            uniq.append(d)
    return uniq


def _scan_cli_binary(
    bin_name: str,
    *,
    home_dir: Path,
    env: Mapping[str, str],
    which_fn: Callable[[str], str | None] | None = None,
) -> str:
    finder = which_fn or shutil.which
    if found := finder(bin_name):
        return to_posix_path(found)
    if os.name == "nt" or which_fn is not None or env.get("APPDATA") or env.get("LOCALAPPDATA"):
        names = (f"{bin_name}.cmd", f"{bin_name}.exe", f"{bin_name}.bat", bin_name)
        for base in _candidate_cli_dirs(home_dir=home_dir, env=env):
            if not base.is_dir():
                continue
            for nm in names:
                cand = base / nm
                if cand.is_file():
                    return to_posix_path(cand)
            if base.name.lower() == "programs":
                try:
                    for sub in base.iterdir():
                        if not sub.is_dir():
                            continue
                        for nm in names:
                            for p in (sub / nm, sub / "bin" / nm):
                                if p.is_file():
                                    return to_posix_path(p)
                except OSError:
                    continue
    return ""


def _probe_cli_host(
    host_id: str,
    *,
    home_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
    which_fn: Callable[[str], str | None] | None = None,
) -> dict[str, Any]:
    entry = _base_entry(host_id)
    spec = HOST_SPECS[host_id]
    home = (home_dir or Path.home()).expanduser().resolve()
    eff_env = os.environ if env is None else env
    exe = ""
    for b in spec["cli_bins"]:
        exe = _scan_cli_binary(str(b), home_dir=home, env=eff_env, which_fn=which_fn)
        if exe:
            break
    if not exe:
        entry["reason"] = f"未找到 {spec['label']} 可执行文件"
        return entry
    authed = False
    for rel in spec["cred_rel"]:
        cred_path = home / rel
        try:
            if cred_path.is_file() and cred_path.stat().st_size > 2:
                authed = True
                break
        except OSError:
            continue
    entry["available"] = True
    entry["executable"] = exe
    entry["likely_authed"] = authed
    if not authed:
        entry["reason"] = "已检测到可执行文件，但未发现本地登录凭据文件"
    return entry


def probe_host(
    host_id: str,
    *,
    hana_home: Path | str | None = None,
    home_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
    pid_checker: Callable[[int | None], bool] | None = None,
    http_get: Callable[..., Any] | None = None,
    which_fn: Callable[[str], str | None] | None = None,
) -> dict[str, Any]:
    hid = str(host_id or "").strip().lower()
    if hid not in HOST_SPECS:
        raise AgentBridgeError("UNKNOWN_HOST", f"未知宿主标识: {hid}")
    if hid == "hana":
        return _probe_hana(hana_home=hana_home, pid_checker=pid_checker, http_get=http_get)
    if hid in ("claude_code", "codex", "gemini_cli"):
        return _probe_cli_host(hid, home_dir=home_dir, env=env, which_fn=which_fn)
    entry = _base_entry(hid)
    entry["available"] = True
    entry["likely_authed"] = True
    return entry


def detect_hosts(
    *,
    hana_home: Path | str | None = None,
    home_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
    pid_checker: Callable[[int | None], bool] | None = None,
    http_get: Callable[..., Any] | None = None,
    which_fn: Callable[[str], str | None] | None = None,
    config_path: Path | str | None = None,
    portable_root: Path | str | None = None,
    out_dir: Path | str | None = None,
) -> dict[str, Any]:
    prefs = load_host_preferences(config_path=config_path, portable_root=portable_root, out_dir=out_dir)
    hosts: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for hid in HOST_PRIORITY:
        info = probe_host(
            hid,
            hana_home=hana_home,
            home_dir=home_dir,
            env=env,
            pid_checker=pid_checker,
            http_get=http_get,
            which_fn=which_fn,
        )
        hosts.append(info)
        by_id[hid] = info
    recommended = next((h["id"] for h in hosts if h["available"]), "web_ai")
    return {
        "ok": True,
        "hosts": hosts,
        "by_id": by_id,
        "recommended_host": recommended,
        "preferred_host": prefs["preferred_host"],
        "preferred_hana_agent": prefs["preferred_hana_agent"],
        "config_path": prefs["config_path"],
    }


def resolve_active_host(
    requested_host: str = "",
    *,
    hana_home: Path | str | None = None,
    home_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
    pid_checker: Callable[[int | None], bool] | None = None,
    http_get: Callable[..., Any] | None = None,
    which_fn: Callable[[str], str | None] | None = None,
    config_path: Path | str | None = None,
    portable_root: Path | str | None = None,
    out_dir: Path | str | None = None,
) -> dict[str, Any]:
    """选定当前宿主；严禁静默跨宿主降级偷跑。"""
    snap = detect_hosts(
        hana_home=hana_home,
        home_dir=home_dir,
        env=env,
        pid_checker=pid_checker,
        http_get=http_get,
        which_fn=which_fn,
        config_path=config_path,
        portable_root=portable_root,
        out_dir=out_dir,
    )
    target_id = str(requested_host or "").strip().lower() or str(snap["preferred_host"] or "").strip().lower()
    if not target_id:
        chosen = snap["by_id"][snap["recommended_host"]]
        return {"ok": True, "host": chosen, "selection_source": "recommended", "preferred_hana_agent": snap["preferred_hana_agent"]}
    if target_id not in snap["by_id"]:
        candidates = [h for h in snap["hosts"] if h["available"]]
        return {
            "ok": False,
            "error_code": "HOST_UNAVAILABLE",
            "requested_host": target_id,
            "reason": f"未知宿主标识: {target_id}",
            "candidates": candidates,
        }
    info = snap["by_id"][target_id]
    if not info["available"]:
        candidates = [h for h in snap["hosts"] if h["available"]]
        return {
            "ok": False,
            "error_code": "HOST_UNAVAILABLE",
            "requested_host": target_id,
            "reason": info.get("reason") or f"选定宿主 {target_id} 当前不可用",
            "candidates": candidates,
        }
    return {
        "ok": True,
        "host": info,
        "selection_source": "requested" if str(requested_host or "").strip() else "preferred",
        "preferred_hana_agent": snap["preferred_hana_agent"],
    }
