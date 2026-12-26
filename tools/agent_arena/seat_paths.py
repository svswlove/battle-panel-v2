# -*- coding: utf-8 -*-
"""tools/agent_arena/seat_paths.py · 内置重技能路径、外置席位私有目录与老席位无损吸回迁移。"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable

PANEL_V2_DIR: Path = Path(__file__).resolve().parents[2]
_AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_PRIVATE_MIGRATE_FILES: tuple[str, ...] = ("seat_profile.md", ".arena_secret.json")


def _clean_aid(agent_id: Any) -> str:
    clean = str(agent_id or "").strip().lower()
    if not _AGENT_ID_RE.fullmatch(clean):
        raise ValueError(f"非法 agent_id: {agent_id!r}")
    return clean


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def builtin_skill_dir() -> Path:
    return (PANEL_V2_DIR / "examples" / "agent_skills" / "agent-arena").resolve()


def builtin_skill_posix() -> str:
    return builtin_skill_dir().as_posix()


def builtin_client_script() -> Path:
    return (builtin_skill_dir() / "scripts" / "arena_client.py").resolve()


def resolve_python_posix() -> str:
    """解析便携运行时 Python（优先 PANEL_V2_PYTHON / <PortableRoot>/runtime/python.exe，回退 sys.executable）。"""
    env_py = os.environ.get("PANEL_V2_PYTHON", "").strip()
    if env_py and Path(env_py).is_file():
        return Path(env_py).resolve().as_posix()
    port_root = os.environ.get("PANEL_V2_PORTABLE_ROOT", "").strip()
    if port_root:
        cand = Path(port_root) / "runtime" / "python.exe"
        if cand.is_file():
            return cand.resolve().as_posix()
    for base in (PANEL_V2_DIR.parent, PANEL_V2_DIR):
        cand = base / "runtime" / "python.exe"
        if cand.is_file():
            return cand.resolve().as_posix()
    return Path(sys.executable).resolve().as_posix()


def seat_private_dir(base_dir: Path | str, agent_id: str) -> Path:
    return (Path(base_dir).expanduser().resolve() / "seats" / _clean_aid(agent_id))


def resolve_seat_dir_for_prompt(seat: dict[str, Any], base_dir: Path | str | None = None) -> Path:
    aid = str(seat.get("agent_id") or "").strip().lower()
    raw = str(seat.get("seat_dir") or "").strip()
    if raw and "\x00" not in raw and not any(ch in raw for ch in ("'", '"', "$", "`")):
        p = Path(raw.replace("\\", "/"))
        if p.is_absolute() and not any(part == ".." for part in p.parts):
            return p
    if base_dir is not None and aid:
        return seat_private_dir(base_dir, aid)
    from tools.agent_arena.storage import resolve_arena_dir  # noqa: PLC0415

    return seat_private_dir(resolve_arena_dir(), aid or "my_pet")


def build_arena_cli_cmd(seat: dict[str, Any], subcmd: str = "", *, base_dir: Path | str | None = None) -> str:
    py_exe = resolve_python_posix()
    cli_py = builtin_client_script().as_posix()
    sdir = resolve_seat_dir_for_prompt(seat, base_dir=base_dir).as_posix()
    cmd = f'"{py_exe}" "{cli_py}" --seat-dir "{sdir}"'
    return f"{cmd} {subcmd.strip()}" if subcmd and subcmd.strip() else cmd


def _safe_legacy_candidates(seat: dict[str, Any], aid: str) -> list[Path]:
    raw_sd = str(seat.get("skill_dir") or "").strip()
    bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
    bs_cwd = str(bs.get("cwd") or "").strip()
    cands: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        if any(part == ".." for part in p.parts):
            return
        try:
            if p.is_symlink() or not p.is_dir():
                return
            rp = p.resolve()
        except OSError:
            return
        key = rp.as_posix().lower()
        if key not in seen:
            seen.add(key)
            cands.append(rp)

    if raw_sd:
        p_sd = Path(raw_sd)
        if p_sd.is_absolute():
            _add(p_sd)
        elif bs_cwd:
            _add(Path(bs_cwd) / p_sd)
    if bs_cwd:
        _add(Path(bs_cwd) / ".agents" / "skills" / f"agent-arena-{aid}")
    return cands


def _legacy_dir_owned_by(cand: Path, aid: str) -> bool:
    sec_p = cand / ".arena_secret.json"
    if sec_p.is_file():
        try:
            sec = json.loads(sec_p.read_text(encoding="utf-8"))
            if isinstance(sec, dict):
                sec_aid = str(sec.get("agent_id") or "").strip().lower()
                if sec_aid:
                    return sec_aid == aid
        except (OSError, ValueError):
            pass
    sk_p = cand / "SKILL.md"
    if sk_p.is_file():
        try:
            if f"agent-arena-{aid}" in sk_p.read_text(encoding="utf-8", errors="replace")[:500]:
                return True
        except OSError:
            pass
    return cand.name.lower() == f"agent-arena-{aid}"


def migrate_legacy_seat_files(
    base_dir: Path | str,
    seat: dict[str, Any],
    *,
    persist_fn: Callable[[str, dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """无损自动吸回老席位 skill_dir 中的 seat_profile.md / .arena_secret.json 至 seats/<aid>/。

    - 绝不删除用户原目录文件；
    - 绝不覆盖 seats/<aid>/ 下已存在的文件（尤其 seat_profile.md）。
    """
    raw_aid = str(seat.get("agent_id") or "").strip().lower()
    if not _AGENT_ID_RE.fullmatch(raw_aid):
        return {"migrated": False, "copied": [], "seat_dir": ""}
    dst = seat_private_dir(base_dir, raw_aid)
    dst_posix = dst.as_posix()
    has_prof = (dst / "seat_profile.md").is_file()
    has_sec = (dst / ".arena_secret.json").is_file()
    copied: list[str] = []
    src_used = ""

    if not (has_prof and has_sec):
        for cand in _safe_legacy_candidates(seat, raw_aid):
            if cand == dst or not _legacy_dir_owned_by(cand, raw_aid):
                continue
            cand_copied: list[str] = []
            for fname in _PRIVATE_MIGRATE_FILES:
                src_f = cand / fname
                dst_f = dst / fname
                if src_f.is_file() and not src_f.is_symlink() and not dst_f.exists():
                    dst.mkdir(parents=True, exist_ok=True)
                    tmp_f = dst / f".{fname}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
                    try:
                        shutil.copy2(src_f, tmp_f)
                        if not dst_f.exists():
                            try:
                                os.replace(tmp_f, dst_f)
                                cand_copied.append(fname)
                            except OSError:
                                if not dst_f.exists():
                                    raise
                    finally:
                        if tmp_f.exists():
                            try:
                                tmp_f.unlink()
                            except OSError:
                                pass
            if cand_copied:
                copied.extend(cand_copied)
                src_used = cand.as_posix()
                break

    updates: dict[str, Any] = {}
    if seat.get("seat_dir") != dst_posix and (copied or has_prof or has_sec):
        updates["seat_dir"] = dst_posix
    if src_used and seat.get("legacy_skill_dir") != src_used:
        updates["legacy_skill_dir"] = src_used
    if copied:
        updates["seat_migrated_at"] = _now_str()
    if updates:
        seat.update(updates)
        if persist_fn is not None:
            persist_fn(raw_aid, updates)
    return {"migrated": bool(copied), "copied": copied, "seat_dir": dst_posix, "legacy_skill_dir": src_used}


def ensure_seat_private_files(
    base_dir: Path | str,
    seat: dict[str, Any],
    *,
    profile_md: str = "",
    raw_token: str = "",
    http_base: str = "http://127.0.0.1:8819",
) -> Path:
    """确保 seats/<aid>/ 私有目录就绪；严禁覆盖已存在的 seat_profile.md。"""
    aid = _clean_aid(seat.get("agent_id"))
    dst = seat_private_dir(base_dir, aid)
    dst.mkdir(parents=True, exist_ok=True)
    gi = dst / ".gitignore"
    if not gi.exists():
        gi.write_text(".arena_secret.json\n__pycache__/\n*.pyc\n", encoding="utf-8")
    prof = dst / "seat_profile.md"
    if profile_md and not prof.exists():
        prof.write_text(profile_md, encoding="utf-8")
    if raw_token:
        sec_p = dst / ".arena_secret.json"
        sec_doc = {"agent_id": aid, "base_url": str(http_base).rstrip("/"), "token": raw_token}
        sec_p.write_text(json.dumps(sec_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dst
