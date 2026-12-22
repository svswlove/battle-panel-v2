#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Portable constituent-only weekly board refresh runner for panel-v2.

Refreshes board constituent pools ONLY by dispatching either:
- tools/data_sources/build_boards_ths.py   (for THS-90)
- tools/data_sources/build_boards.py       (for eltdx-128)

Hard-blocks mixing THS-90 and eltdx-128 sources (matching desktop/board_lock.go).
Contains zero private workspace paths or concept-tracking steps.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools._common import ROOT, default_data_dir, default_ws, log, resolve_path, utf8_stdout  # noqa: E402

BUILD_BOARDS_THS_PY = ROOT / "tools" / "data_sources" / "build_boards_ths.py"
BUILD_BOARDS_ELTDX_PY = ROOT / "tools" / "data_sources" / "build_boards.py"
HEAD_SCAN_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class WeeklyBoardPlan:
    allowed: bool
    detected_source: str  # "ths_90" | "eltdx_128" | "none"
    board_source: str  # "ths" | "eltdx" | ""
    reason: str
    command: Tuple[str, ...] = ()


def _read_file_head(path: Path, max_bytes: int = HEAD_SCAN_BYTES) -> bytes:
    try:
        with path.open("rb") as fh:
            return fh.read(max_bytes)
    except OSError:
        return b""


def _file_non_empty(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def detect_existing_board_source(data_dir: Path, cfg_lock: str = "") -> str:
    """Detect whether data_dir uses THS-90 or eltdx-128, matching desktop/board_lock.go."""
    lock = (cfg_lock or "").strip().lower()
    if lock in ("ths_90", "ths"):
        return "ths_90"
    if lock in ("eltdx_128", "eltdx"):
        return "eltdx_128"

    ths_db = data_dir / "ths_board.db"
    if _file_non_empty(ths_db):
        head = _read_file_head(ths_db)
        if b"tdxhy-x2" in head:
            return "eltdx_128"
        return "ths_90"

    amv_db = data_dir / "amv_board.db"
    if _file_non_empty(amv_db):
        head = _read_file_head(amv_db)
        if b"tdxhy-x2" in head:
            return "eltdx_128"
        if b"eltdx" in head and b"ths_board.db L2" not in head:
            return "eltdx_128"
        if (b"board_source" in head and b"ths" in head) or b".TI" in head:
            return "ths_90"

    return "none"


def has_ths_key(key_file: Optional[str]) -> Tuple[bool, str]:
    """Check HITHINK_KEY env var or non-empty --ths-key-file without exposing secrets."""
    if key_file:
        p = Path(key_file).expanduser()
        if _file_non_empty(p):
            return True, f"key-file:{p.name}"
        return False, f"key-file missing or empty: {p}"
    if (os.environ.get("HITHINK_KEY") or "").strip():
        return True, "env:HITHINK_KEY"
    return False, "missing HITHINK_KEY and --ths-key-file"


def _build_command(
    board_source: str,
    data_dir: Path,
    *,
    key_file: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    no_concepts: bool = False,
    no_broad: bool = False,
    python_exe: Optional[str] = None,
) -> Tuple[str, ...]:
    py = python_exe or sys.executable
    if board_source == "ths":
        cmd: List[str] = [py, "-X", "utf8", str(BUILD_BOARDS_THS_PY), "--data-dir", str(data_dir)]
        if key_file:
            cmd.extend(["--key-file", str(Path(key_file).expanduser().resolve())])
        if force:
            cmd.append("--force")
    elif board_source == "eltdx":
        cmd = [py, "-X", "utf8", str(BUILD_BOARDS_ELTDX_PY), "--data-dir", str(data_dir)]
    else:
        raise ValueError(f"unsupported board_source: {board_source!r}")
    if no_concepts:
        cmd.append("--no-concepts")
    if no_broad:
        cmd.append("--no-broad")
    if dry_run:
        cmd.append("--dry-run")
    return tuple(cmd)


def resolve_board_weekly_plan(
    *,
    data_dir: Path,
    requested_source: Optional[str] = None,
    cfg_lock: str = "",
    key_file: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    no_concepts: bool = False,
    no_broad: bool = False,
    python_exe: Optional[str] = None,
) -> WeeklyBoardPlan:
    """Resolve and hard-guard the constituent-only weekly board refresh command."""
    detected = detect_existing_board_source(data_dir, cfg_lock)
    req = (requested_source or "").strip().lower()
    if req and req not in ("ths", "eltdx"):
        return WeeklyBoardPlan(
            allowed=False,
            detected_source=detected,
            board_source="",
            reason=f"invalid --board-source {requested_source!r}; expected 'ths' or 'eltdx' (no blind auto fallback)",
        )

    key_ok, key_detail = has_ths_key(key_file)

    if detected == "ths_90":
        if req == "eltdx":
            return WeeklyBoardPlan(
                allowed=False,
                detected_source=detected,
                board_source="",
                reason="blocked: existing ths_board.db/data is THS-90; downgrading to eltdx-128 is forbidden",
            )
        if not key_ok:
            return WeeklyBoardPlan(
                allowed=False,
                detected_source=detected,
                board_source="",
                reason=f"blocked: existing data is THS-90 but THS key is unavailable ({key_detail}); refusing eltdx-128 downgrade",
            )
        target = "ths"
    elif detected == "eltdx_128":
        if req == "ths":
            return WeeklyBoardPlan(
                allowed=False,
                detected_source=detected,
                board_source="",
                reason="blocked: existing data is eltdx-128; switching to THS-90 would mix incompatible board pools",
            )
        target = "eltdx"
    else:
        if not req:
            return WeeklyBoardPlan(
                allowed=False,
                detected_source="none",
                board_source="",
                reason="blocked: no existing board source detected; pass explicit --board-source ths or --board-source eltdx",
            )
        if req == "ths" and not key_ok:
            return WeeklyBoardPlan(
                allowed=False,
                detected_source="none",
                board_source="",
                reason=f"blocked: --board-source ths requires a THS key ({key_detail})",
            )
        target = req

    builder = BUILD_BOARDS_THS_PY if target == "ths" else BUILD_BOARDS_ELTDX_PY
    if not builder.is_file():
        return WeeklyBoardPlan(
            allowed=False,
            detected_source=detected,
            board_source=target,
            reason=f"blocked: builder script not found: {builder}",
        )

    cmd = _build_command(
        target,
        data_dir,
        key_file=key_file if target == "ths" else None,
        dry_run=dry_run,
        force=force,
        no_concepts=no_concepts,
        no_broad=no_broad,
        python_exe=python_exe,
    )
    detail = f" ({key_detail})" if target == "ths" else ""
    return WeeklyBoardPlan(
        allowed=True,
        detected_source=detected,
        board_source=target,
        reason=f"resolved board_source={target} (detected={detected}){detail}",
        command=cmd,
    )


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="board_weekly.py",
        description="Portable constituent-only weekly board pool refresh (THS-90 or eltdx-128, strictly locked).",
    )
    ap.add_argument("--ws", default=None, help="Workspace directory (defaults to PANEL_V2_WS or repo root).")
    ap.add_argument("--data-dir", default=None, help="Data directory (defaults to <ws>/data or PANEL_V2_DATA_DIR).")
    ap.add_argument(
        "--board-source",
        choices=("ths", "eltdx"),
        default=None,
        help="Explicit board source ('ths' or 'eltdx'); no blind auto fallback.",
    )
    ap.add_argument("--ths-key-file", default=None, help="Optional THS API key file (also honors HITHINK_KEY).")
    ap.add_argument("--dry-run", action="store_true", help="Validate lock and print command without modifying DBs.")
    ap.add_argument("--force", action="store_true", help="Force cache refresh when running THS builder.")
    ap.add_argument("--no-concepts", action="store_true", help="Forward --no-concepts to board builder.")
    ap.add_argument("--no-broad", action="store_true", help="Forward --no-broad to board builder.")
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    utf8_stdout()
    args = build_parser().parse_args(argv)
    ws_dir = resolve_path(args.ws or os.environ.get("PANEL_V2_WS"), default_ws())
    if args.data_dir:
        data_dir = resolve_path(args.data_dir, ws_dir / "data")
    elif args.ws:
        data_dir = ws_dir / "data"
    else:
        data_dir = default_data_dir()

    plan = resolve_board_weekly_plan(
        data_dir=data_dir,
        requested_source=args.board_source,
        key_file=args.ths_key_file,
        dry_run=args.dry_run,
        force=args.force,
        no_concepts=args.no_concepts,
        no_broad=args.no_broad,
    )
    if not plan.allowed:
        log(f"[board_weekly] SKIPPED: {plan.reason}")
        return 2

    log(f"[board_weekly] ws={ws_dir} data_dir={data_dir} | {plan.reason}")
    if args.dry_run:
        log(f"[board_weekly] DRY-RUN cmd: {' '.join(plan.command)}")
        return 0

    proc = subprocess.run(list(plan.command), cwd=str(ROOT), check=False)
    log(f"[board_weekly] done (board_source={plan.board_source}, exit={proc.returncode})")
    return int(proc.returncode or 0)


if __name__ == "__main__":
    raise SystemExit(main())
