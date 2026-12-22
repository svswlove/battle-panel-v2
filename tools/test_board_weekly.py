# -*- coding: utf-8 -*-
"""Unit tests for portable tools/board_weekly.py and start_panel.py::should_trigger_weekly."""
from __future__ import annotations

import datetime as dt
import subprocess
from pathlib import Path

import pytest

from tools import board_weekly, start_panel


def test_board_weekly_has_no_private_or_concept_tracking_refs() -> None:
    text = Path(board_weekly.__file__).read_text(encoding="utf-8")
    for forbidden in ("concept_to_custom", "physical_ai_index", "amv_board_init", "vipdoc", "夏天-activity"):
        assert forbidden not in text, f"unexpected private/concept ref in board_weekly.py: {forbidden}"


def test_ths90_without_key_is_hard_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HITHINK_KEY", raising=False)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "ths_board.db").write_bytes(b"SQLite format 3\x00ths-90-board")

    plan = board_weekly.resolve_board_weekly_plan(data_dir=data_dir, requested_source=None)
    assert not plan.allowed
    assert plan.detected_source == "ths_90"
    assert "eltdx" in plan.reason.lower()

    # Even explicit --board-source eltdx must be hard-blocked against THS-90
    plan_downgrade = board_weekly.resolve_board_weekly_plan(data_dir=data_dir, requested_source="eltdx")
    assert not plan_downgrade.allowed
    assert plan_downgrade.detected_source == "ths_90"

    rc = board_weekly.main(["--ws", str(tmp_path), "--data-dir", str(data_dir)])
    assert rc == 2


def test_ths_dispatches_build_boards_ths_with_key_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HITHINK_KEY", raising=False)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "ths_board.db").write_bytes(b"SQLite format 3\x00ths-90-board")
    key_file = tmp_path / "ths.key"
    key_file.write_text("dummy-key-value", encoding="utf-8")

    captured: list[list[str]] = []

    def _fake_run(cmd, cwd=None, check=False):
        captured.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(board_weekly.subprocess, "run", _fake_run)
    rc = board_weekly.main(
        ["--ws", str(tmp_path), "--data-dir", str(data_dir), "--board-source", "ths", "--ths-key-file", str(key_file)]
    )
    assert rc == 0
    assert len(captured) == 1
    assert captured[0][3].endswith("build_boards_ths.py")
    assert "--key-file" in captured[0]


def test_eltdx_dispatches_build_boards_and_blocks_ths_mix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "ths_board.db").write_bytes(b"SQLite format 3\x00tdxhy-x2")

    # Switching eltdx-128 to ths must be blocked
    monkeypatch.setenv("HITHINK_KEY", "dummy-key")
    bad = board_weekly.resolve_board_weekly_plan(data_dir=data_dir, requested_source="ths")
    assert not bad.allowed
    assert bad.detected_source == "eltdx_128"

    captured: list[list[str]] = []

    def _fake_run(cmd, cwd=None, check=False):
        captured.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(board_weekly.subprocess, "run", _fake_run)
    rc = board_weekly.main(["--ws", str(tmp_path), "--data-dir", str(data_dir), "--board-source", "eltdx"])
    assert rc == 0
    assert len(captured) == 1
    assert captured[0][3].endswith("build_boards.py")


def test_empty_data_requires_explicit_board_source(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    plan = board_weekly.resolve_board_weekly_plan(data_dir=data_dir, requested_source=None)
    assert not plan.allowed
    assert plan.detected_source == "none"


def test_should_trigger_weekly_sunday_gate() -> None:
    # 2026-12-20 is Sunday; 2026-12-19 is Saturday; 2026-12-21 is Monday
    sat = dt.datetime(2026, 12, 19, 21, 0)
    sun_before = dt.datetime(2026, 12, 20, 19, 59)
    sun_exact = dt.datetime(2026, 12, 20, 20, 0)
    sun_after = dt.datetime(2026, 12, 20, 22, 30)
    mon = dt.datetime(2026, 12, 21, 20, 30)

    assert not start_panel.should_trigger_weekly(sat, "20:00", "")
    assert not start_panel.should_trigger_weekly(sun_before, "20:00", "")
    assert start_panel.should_trigger_weekly(sun_exact, "20:00", "")
    assert start_panel.should_trigger_weekly(sun_after, "20:00", "2026-12-13")
    assert not start_panel.should_trigger_weekly(sun_after, "20:00", "2026-12-20")
    assert not start_panel.should_trigger_weekly(mon, "20:00", "")
