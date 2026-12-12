# -*- coding: utf-8 -*-
"""Phase 0 轻量历史快照归档工具单测（全在 tmp_path 沙盒运行，零触碰生产目录）。"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths  # noqa: E402
from tools import archive_panel_snapshot as arch  # noqa: E402


def _seed_sample_panel(panel_dir: Path, trade_date: str = "2026-12-11") -> dict[str, dict]:
    panel_dir.mkdir(parents=True, exist_ok=True)
    docs: dict[str, dict] = {
        "amv_mainline_v3_latest": {
            "meta": {"asof": trade_date, "schema_version": "1.0.0"},
            "sectors": [{"name": "AI算力", "tier": "S"}] * 5,
        },
        "risk_badges_latest": {
            "meta": {"m5_asof": trade_date, "twin_asof": "2026-12-04"},
            "by_code": {"600519.SH": {"flags": []}},
        },
        "selection_latest": {
            "date": trade_date,
            "meta": {"trade_date": trade_date},
            "rows": [{"code": "600519.SH", "score": 88.5}],
        },
        "focus_levels": {
            "meta": {"trade_date": trade_date},
            "quote_asof": f"{trade_date} 15:00:00",
            "items": [{"code": "600519.SH", "levels": [1500.0]}],
        },
        "battle_plan": {
            "meta": {"trade_date": "2026-11-06"},
            "plan_date": "2026-11-06",
            "operations": [],
        },
        "amv_regime_latest": {
            "date": trade_date,
            "state": "空",
            "amv": 142061.2,
        },
        "position_cap_latest": {
            "trade_date": trade_date,
            "final_pct": 0.2,
        },
    }
    for name, doc in docs.items():
        (panel_dir / f"{name}.json").write_text(
            json.dumps(doc, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return docs


def test_archive_full_roundtrip_and_readonly_source(tmp_path: Path) -> None:
    src = tmp_path / "panel"
    out = tmp_path / "panel_history"
    docs = _seed_sample_panel(src, "2026-12-11")

    before_src = {
        p.name: (p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest())
        for p in src.iterdir()
    }

    rc = arch.main([
        "--once",
        "--date", "20261211",
        "--panel-dir", str(src),
        "--out-dir", str(out),
    ])
    assert rc == 0

    # 源目录零写入、零改动
    after_src = {
        p.name: (p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest())
        for p in src.iterdir()
    }
    assert after_src == before_src

    dest = out / "20261211"
    assert dest.is_dir()
    # 无残留临时文件
    assert not list(dest.glob("*.tmp"))

    manifest = arch.read_manifest("20261211", history_dir=out)
    assert manifest["snapshot_date"] == "20261211"
    assert manifest["date_source"] == "explicit"
    assert manifest["dry_run"] is False
    assert manifest["summary"]["requested"] == 7
    assert manifest["summary"]["archived"] == 7
    assert manifest["summary"]["missing"] == 0
    assert manifest["summary"]["invalid"] == 0
    assert manifest["summary"]["total_raw_bytes"] > 0
    assert manifest["summary"]["total_gzip_bytes"] > 0

    for name, expected_doc in docs.items():
        info = manifest["artifacts"][name]
        assert info["status"] == "archived"
        gz_path = dest / f"{name}.json.gz"
        assert gz_path.is_file()
        gz_bytes = gz_path.read_bytes()
        assert hashlib.sha256(gz_bytes).hexdigest() == info["sha256_gz"]
        raw_bytes = gzip.decompress(gz_bytes)
        assert hashlib.sha256(raw_bytes).hexdigest() == info["sha256_raw"]
        assert arch.read_snapshot_artifact("20261211", name, history_dir=out) == expected_doc

    assert manifest["artifacts"]["battle_plan"]["data_date"] == "20261106"
    assert manifest["artifacts"]["battle_plan"]["date_relation"] == "older"
    assert manifest["artifacts"]["battle_plan"]["stale_vs_snapshot"] is True
    assert manifest["artifacts"]["amv_regime_latest"]["date_relation"] == "match"
    assert manifest["artifacts"]["amv_regime_latest"]["stale_vs_snapshot"] is False


def test_dry_run_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = tmp_path / "panel"
    out = tmp_path / "panel_history"
    _seed_sample_panel(src, "2026-12-11")

    rc = arch.main([
        "--once",
        "--dry-run",
        "--json",
        "--panel-dir", str(src),
        "--out-dir", str(out),
    ])
    assert rc == 0
    assert not out.exists()

    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True
    assert payload["snapshot_date"] == "20261211"
    assert payload["date_source"] == "inferred_from_artifacts"
    assert payload["summary"]["archived"] == 7


def test_infer_date_from_artifacts_on_weekend(tmp_path: Path) -> None:
    src = tmp_path / "panel"
    out = tmp_path / "panel_history"
    _seed_sample_panel(src, "2026-12-11")

    # 模拟周日凌晨执行 --once（不传 --date），应自动按产物数据日归档至 20261211
    sunday_now = dt.datetime(2026, 12, 13, 1, 5, 0)
    manifest = arch.archive_panel_snapshot(
        panel_dir=src,
        history_dir=out,
        now=sunday_now,
    )
    assert manifest["snapshot_date"] == "20261211"
    assert manifest["date_source"] == "inferred_from_artifacts"
    assert (out / "20261211" / "manifest.json").is_file()
    assert not (out / "20261213").exists()


def test_refuses_writing_into_panel_dir(tmp_path: Path) -> None:
    src = tmp_path / "panel"
    _seed_sample_panel(src, "2026-12-11")

    # 1) 禁止写回 --panel-dir 自身或其子目录
    with pytest.raises(ValueError, match="禁止写入源 panel 目录"):
        arch.archive_panel_snapshot(date8="20261211", panel_dir=src, history_dir=src)

    with pytest.raises(ValueError, match="禁止写入源 panel 目录"):
        arch.archive_panel_snapshot(date8="20261211", panel_dir=src, history_dir=src / "history")

    # 2) 禁止写入真实生产 data/panel
    with pytest.raises(ValueError, match="禁止写入源 panel 目录"):
        arch.archive_panel_snapshot(
            date8="20261211",
            panel_dir=src,
            history_dir=paths.PANEL_DIR / "panel_history",
        )


def test_missing_invalid_and_bad_date(tmp_path: Path) -> None:
    src = tmp_path / "panel"
    out = tmp_path / "panel_history"
    _seed_sample_panel(src, "2026-12-11")

    # 删掉一个可选文件：非严格模式成功并记录 missing，严格模式返回 1
    (src / "battle_plan.json").unlink()
    rc_normal = arch.main([
        "--once", "--date", "20261211",
        "--panel-dir", str(src), "--out-dir", str(out),
    ])
    assert rc_normal == 0
    m = arch.read_manifest("20261211", history_dir=out)
    assert m["summary"]["archived"] == 6
    assert m["summary"]["missing"] == 1
    assert m["artifacts"]["battle_plan"]["status"] == "missing"

    rc_strict = arch.main([
        "--once", "--strict", "--date", "20261211",
        "--panel-dir", str(src), "--out-dir", str(out),
    ])
    assert rc_strict == 1

    # 损坏的 JSON：返回非零，且不落盘该文件的 .json.gz
    out2 = tmp_path / "panel_history_corrupt"
    (src / "focus_levels.json").write_text("{broken json", encoding="utf-8")
    rc_bad_json = arch.main([
        "--once", "--date", "20261211",
        "--panel-dir", str(src), "--out-dir", str(out2),
    ])
    assert rc_bad_json == 1
    m2 = arch.read_manifest("20261211", history_dir=out2)
    assert m2["artifacts"]["focus_levels"]["status"] == "invalid_json"
    assert not (out2 / "20261211" / "focus_levels.json.gz").exists()

    # 非法日期 / 路径穿越：直接拒绝返回 2，零写入
    out3 = tmp_path / "panel_history_bad_date"
    for bad in ("../20261211", "20260230", "abc"):
        assert arch.main([
            "--once", "--date", bad,
            "--panel-dir", str(src), "--out-dir", str(out3),
        ]) == 2
    assert not out3.exists()


def test_idempotent_atomic_overwrite(tmp_path: Path) -> None:
    src = tmp_path / "panel"
    out = tmp_path / "panel_history"
    _seed_sample_panel(src, "2026-12-11")

    m1 = arch.archive_panel_snapshot(date8="20261211", panel_dir=src, history_dir=out)
    h1 = m1["artifacts"]["amv_regime_latest"]["sha256_raw"]

    # 更新源文件后二次归档，原子替换，无 .tmp/.bak 残留
    (src / "amv_regime_latest.json").write_text(
        json.dumps({"date": "2026-12-11", "state": "多", "amv": 150000.0}, ensure_ascii=False),
        encoding="utf-8",
    )
    m2 = arch.archive_panel_snapshot(date8="20261211", panel_dir=src, history_dir=out)
    h2 = m2["artifacts"]["amv_regime_latest"]["sha256_raw"]
    assert h2 != h1
    assert arch.read_snapshot_artifact("20261211", "amv_regime_latest", history_dir=out)["state"] == "多"
    dest = out / "20261211"
    assert not list(dest.glob("*.tmp"))
    assert not list(dest.glob("*.bak"))
