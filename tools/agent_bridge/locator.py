# -*- coding: utf-8 -*-
"""tools/agent_bridge/locator.py · 极轻可选门牌安装器（<=30 行 SKILL.md + 3 行 locator.json）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tools.agent_bridge._common import (
    PANEL_V2_DIR,
    AgentBridgeError,
    atomic_write_text,
    resolve_portable_root,
    resolve_runtime_port,
    resolve_workspace_dir,
    to_posix_path,
)
from tools.agent_bridge.hosts import resolve_hana_home

LOCATOR_MARKER = "battle-panel-thin-locator"
SUPPORTED_LOCATOR_HOSTS: tuple[str, ...] = ("hana", "claude_code", "codex", "gemini_cli", "workbuddy")


def resolve_locator_dir(
    host_id: str,
    *,
    home_dir: Path | None = None,
    workspace_dir: Path | str | None = None,
    hana_home: Path | str | None = None,
) -> Path:
    hid = str(host_id or "").strip().lower()
    if hid not in SUPPORTED_LOCATOR_HOSTS:
        raise AgentBridgeError(
            "LOCATOR_NOT_SUPPORTED",
            f"宿主 {hid} 不支持本地轻量门牌（仅支持: {', '.join(SUPPORTED_LOCATOR_HOSTS)}）",
        )
    home = (home_dir or Path.home()).expanduser().resolve()
    if hid == "hana":
        return (resolve_hana_home(hana_home) / "skills" / "battle-panel").resolve()
    if hid == "claude_code":
        return (home / ".claude" / "skills" / "battle-panel").resolve()
    if hid == "codex":
        return (home / ".codex" / "skills" / "battle-panel").resolve()
    if hid == "gemini_cli":
        return (home / ".gemini" / "config" / "skills" / "battle-panel").resolve()
    ws = resolve_workspace_dir(workspace_dir)
    return (ws / ".agents" / "skills" / "battle-panel").resolve()


def _build_thin_skill_md(locator_json_posix: str, skill_source_posix: str, port: int) -> str:
    lines = [
        "---",
        "name: battle-panel",
        "description: BattlePanel 极轻路由门牌（指向随面板热更的内置只读权威契约）。",
        "---",
        "",
        f"<!-- {LOCATOR_MARKER} -->",
        "# BattlePanel 轻量路由门牌",
        "",
        "本文件仅作入口路由，不含业务正文；所有规则随面板热更新自动生效。",
        "",
        f"1. 读取 `{locator_json_posix}` 获取面板 `launcher.json` 与端口（默认 `{port}`）。",
        f"2. 直读内置权威契约源：`{skill_source_posix}/SKILL.md`。",
        "3. 按工单 `task.md` 指定路径读取对应 `references/*.md`，仅写入工单 `output/`。",
        "4. 严禁复制全量技能目录或直接覆写生产数据库。",
    ]
    return "\n".join(lines) + "\n"


def _build_locator_json_text(pointer_key: str, pointer_posix: str, port: int, skill_source_posix: str) -> str:
    """严格 3 行 JSON 门牌。"""
    return "\n".join([
        f'{{{json.dumps(pointer_key, ensure_ascii=False)}: {json.dumps(pointer_posix, ensure_ascii=False)},',
        f' "panel_port": {int(port)},',
        f' "skill_source": {json.dumps(skill_source_posix, ensure_ascii=False)}}}',
    ]) + "\n"


def install_thin_locator(
    host_id: str,
    *,
    home_dir: Path | None = None,
    workspace_dir: Path | str | None = None,
    portable_root: Path | str | None = None,
    port: int | None = None,
    skill_source_dir: Path | str | None = None,
    hana_home: Path | str | None = None,
    overwrite_custom: bool = False,
) -> dict[str, Any]:
    target_dir = resolve_locator_dir(host_id, home_dir=home_dir, workspace_dir=workspace_dir, hana_home=hana_home)
    locator_path = target_dir / "locator.json"
    skill_path = target_dir / "SKILL.md"
    if not overwrite_custom and skill_path.is_file():
        existing_txt = skill_path.read_text(encoding="utf-8", errors="replace")
        if LOCATOR_MARKER not in existing_txt:
            raise AgentBridgeError(
                "EXISTING_CUSTOM_SKILL",
                f"目标目录已存在非门牌自定义 SKILL.md，已拒绝覆盖以保护原稿: {to_posix_path(skill_path)}",
            )
    pr = resolve_portable_root(portable_root)
    ws = resolve_workspace_dir(workspace_dir)
    if pr is not None:
        ptr_key, ptr_path = "launcher_json", (pr / "state" / "launcher.json").resolve()
    elif (ws_launcher := (ws / "state" / "launcher.json").resolve()).is_file():
        ptr_key, ptr_path = "launcher_json", ws_launcher
    else:
        ptr_key, ptr_path = "workspace_dir", ws
    eff_port = int(port) if port is not None else resolve_runtime_port(portable_root=pr, default=8810)
    eff_skill_src = Path(skill_source_dir).expanduser().resolve() if skill_source_dir else (PANEL_V2_DIR / "examples" / "agent_skills" / "battle-panel").resolve()

    atomic_write_text(locator_path, _build_locator_json_text(ptr_key, to_posix_path(ptr_path), eff_port, to_posix_path(eff_skill_src)))
    atomic_write_text(skill_path, _build_thin_skill_md(to_posix_path(locator_path), to_posix_path(eff_skill_src), eff_port))
    return {
        "ok": True,
        "host_id": str(host_id).strip().lower(),
        "locator_dir": to_posix_path(target_dir),
        "skill_path": to_posix_path(skill_path),
        "locator_path": to_posix_path(locator_path),
        "skill_lines": len(skill_path.read_text(encoding="utf-8").splitlines()),
        "locator_lines": len(locator_path.read_text(encoding="utf-8").splitlines()),
    }


def remove_thin_locator(
    host_id: str,
    *,
    home_dir: Path | None = None,
    workspace_dir: Path | str | None = None,
    hana_home: Path | str | None = None,
) -> dict[str, Any]:
    target_dir = resolve_locator_dir(host_id, home_dir=home_dir, workspace_dir=workspace_dir, hana_home=hana_home)
    skill_path = target_dir / "SKILL.md"
    locator_path = target_dir / "locator.json"
    removed: list[str] = []
    skill_is_thin = skill_path.is_file() and LOCATOR_MARKER in skill_path.read_text(encoding="utf-8", errors="replace")
    if not skill_is_thin and not locator_path.is_file():
        return {"ok": True, "host_id": str(host_id).strip().lower(), "removed": [], "skipped": True}
    if locator_path.is_file():
        locator_path.unlink()
        removed.append(to_posix_path(locator_path))
    if skill_is_thin:
        skill_path.unlink()
        removed.append(to_posix_path(skill_path))
    if target_dir.is_dir() and not any(target_dir.iterdir()):
        target_dir.rmdir()
    return {"ok": True, "host_id": str(host_id).strip().lower(), "removed": removed, "skipped": False}


def inspect_thin_locators(
    *,
    home_dir: Path | None = None,
    workspace_dir: Path | str | None = None,
    hana_home: Path | str | None = None,
) -> dict[str, Any]:
    status: dict[str, dict[str, Any]] = {}
    for hid in SUPPORTED_LOCATOR_HOSTS:
        tdir = resolve_locator_dir(hid, home_dir=home_dir, workspace_dir=workspace_dir, hana_home=hana_home)
        sp, lp = tdir / "SKILL.md", tdir / "locator.json"
        installed = lp.is_file() and sp.is_file() and LOCATOR_MARKER in sp.read_text(encoding="utf-8", errors="replace")
        status[hid] = {
            "installed": installed,
            "locator_dir": to_posix_path(tdir),
            "skill_exists": sp.is_file(),
            "locator_exists": lp.is_file(),
        }
    return {"ok": True, "locators": status}
