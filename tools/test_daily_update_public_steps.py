# -*- coding: utf-8 -*-
"""tools/daily_update.py 公开数据步骤扩展与 build_etf_minute.py 单测。"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from tools import daily_update
from tools.data_sources import build_etf_minute as etfm

ROOT = Path(__file__).resolve().parents[1]


def test_public_steps_registered_and_ordered() -> None:
    steps = list(daily_update.STEPS)
    for name in ("index880008", "margin_market", "dragon_market", "etf_snapshot", "etf_minute"):
        assert name in steps, f"missing step: {name}"
        assert daily_update.SCRIPTS[name].is_file(), f"missing script for {name}: {daily_update.SCRIPTS[name]}"
    assert steps.index("index880008") < steps.index("margin_market") < steps.index("dragon_market")
    assert steps.index("etf_snapshot") < steps.index("etf_minute")
    assert steps.index("boards") < steps.index("amv") < steps.index("six")
    # 别名映射
    assert daily_update.SKIP_ALIAS["margin"] == "margin_market"
    assert daily_update.SKIP_ALIAS["dragon"] == "dragon_market"
    assert daily_update.SKIP_ALIAS["etf_min"] == "etf_minute"
    assert daily_update.SKIP_ALIAS["fupan_all_a"] == "amv"
    assert daily_update.SKIP_ALIAS["sector_ladder"] == "sentiment"


def test_index880008_runs_direct_script_without_duplicate_margin_dragon(tmp_path: Path) -> None:
    d = tmp_path / "data"
    p = d / "panel"
    pool = d / "pool"
    cmd_idx = daily_update._cmd_for("index880008", "python", "2026-12-22", d, p, pool, None)
    assert Path(cmd_idx[1]).name == "index_880008_daily.py"
    assert [x.name for x in daily_update._products("index880008", "2026-12-22", d, p, pool)] == ["index_880008_series.json"]
    assert [x.name for x in daily_update._products("margin_market", "2026-12-22", d, p, pool)] == ["margin_market_series.json"]
    assert [x.name for x in daily_update._products("dragon_market", "2026-12-22", d, p, pool)] == ["dragon_market_series.json"]
    assert [x.name for x in daily_update._products("etf_minute", "2026-12-22", d, p, pool)] == [
        "etf_minute_flow_20261222.json",
        "etf_minute_flow_latest.json",
    ]


def test_only_and_skip_filtering_and_unknown_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    ran: list[str] = []

    def _fake_run(step, log_path, timeout, quiet):
        ran.append(step.name)
        step.exit_code = 0

    monkeypatch.setattr(daily_update, "_run_step", _fake_run)
    rc = daily_update.main([
        "--data-dir", str(data_dir),
        "--only", "index880008,margin,dragon,etf_min",
        "--skip", "dragon_market",
        "--quiet",
    ])
    assert rc == 0
    assert ran == ["index880008", "margin_market", "etf_minute"]

    assert daily_update.main(["--data-dir", str(data_dir), "--only", "no_such_step", "--dry-run"]) == 2
    assert daily_update.main(["--data-dir", str(data_dir), "--skip", "no_such_step", "--dry-run"]) == 2


def test_optional_step_failure_degrades_gracefully(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    ran: list[str] = []

    def _fake_run(step, log_path, timeout, quiet):
        ran.append(step.name)
        step.exit_code = 1 if step.name in ("margin_market", "etf_minute") else 0

    monkeypatch.setattr(daily_update, "_run_step", _fake_run)
    rc = daily_update.main([
        "--data-dir", str(data_dir),
        "--only", "index880008,margin_market,dragon_market,etf_minute",
        "--quiet",
    ])
    assert rc == 0
    assert ran == ["index880008", "margin_market", "dragon_market", "etf_minute"]


def test_build_etf_minute_portability_and_stdlib_imports() -> None:
    path = ROOT / "tools" / "data_sources" / "build_etf_minute.py"
    src = path.read_text(encoding="utf-8")
    for forbidden_tok in ("OH-WorkSpace", "夏天-activity", "vipdoc", "qmt312", "HITHINK_KEY", "TDX_L2_KEY"):
        assert forbidden_tok not in src, f"private token leaked: {forbidden_tok}"
    tree = ast.parse(src, filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in ("eltdx", "numpy", "pandas")
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in ("eltdx", "numpy", "pandas")


def test_etf_minute_lunch_split_and_judge() -> None:
    assert etfm.bucket_index("09:31") == 0
    assert etfm.bucket_index("11:30") == 23
    assert etfm.bucket_index("13:01") == 24
    assert etfm.bucket_index("15:00") == 47
    # 跨午休桶 22,23 与 24,25 不得拼成 4 桶连续事件
    counts = [0] * 48
    for b in (22, 23, 24, 25):
        counts[b] = 5
    assert etfm.find_events(counts, min_count=3, min_buckets=3) == []
    # 午后 6 桶 5 只共振 -> 强 + 接跌护盘（上证 <= 0）
    counts2 = [0] * 48
    for b in range(42, 48):
        counts2[b] = 5
    evs = etfm.find_events(counts2, min_count=3, min_buckets=3)
    assert len(evs) == 1 and evs[0]["hit_buckets"] == 6
    ev_pub = [{
        "start": "14:31", "end": "14:56", "hit_buckets": 6, "segment": "尾盘",
        "strength": 150.0, "avg_count": 5.0, "peak": {"bucket": 42, "time": "14:31", "count": 5, "members": []},
    }]
    grade, ev_type, _ = etfm.judge(ev_pub, counts2, [], -0.5)
    assert grade == "强" and ev_type == "接跌护盘"


def test_build_etf_minute_writes_dated_and_latest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    panel_dir = data_dir / "panel"
    panel_dir.mkdir(parents=True)
    snap = {
        "date": "20261222",
        "rows": [
            {"code": "sh510050", "name": "上证50ETF", "cat": "宽基", "avg20_amount": 3e9},
            {"code": "sh510300", "name": "沪深300ETF", "cat": "宽基", "avg20_amount": 5e9},
            {"code": "sh510500", "name": "中证500ETF", "cat": "宽基", "avg20_amount": 2e9},
            {"code": "sh512100", "name": "中证1000ETF", "cat": "宽基", "avg20_amount": 2e9},
            {"code": "sz159915", "name": "创业板ETF", "cat": "宽基", "avg20_amount": 4e9},
            {"code": "sh588000", "name": "科创50ETF", "cat": "宽基", "avg20_amount": 3e9},
        ],
    }
    (panel_dir / "etf_snapshot_latest.json").write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")

    days = ["20261215", "20261216", "20261217", "20261218", "20261219", "20261222"]
    buckets_by_code = {}
    for row in snap["rows"]:
        per_day = {d: [100.0] * 48 for d in days[:-1]}
        today_b = [100.0] * 48
        for b in range(42, 48):
            today_b[b] = 350.0  # 3.5x 尾盘共振
        per_day["20261222"] = today_b
        buckets_by_code[row["code"]] = per_day

    monkeypatch.setattr(etfm, "_fetch_minutes_eltdx", lambda codes, target8, baseline_days, log=print: (days, buckets_by_code, -0.3))
    doc = etfm.build_etf_minute(data_dir, panel_dir, date8="20261222", baseline_days=5)
    assert doc["grade"] == "强"
    assert doc["event_type"] == "接跌护盘"
    assert (panel_dir / "etf_minute_flow_20261222.json").is_file()
    assert (panel_dir / "etf_minute_flow_latest.json").is_file()


def test_build_etf_minute_missing_snapshot_returns_nonzero(tmp_path: Path) -> None:
    assert etfm.main(["--data-dir", str(tmp_path / "empty"), "--date", "20261222"]) == 1


def test_pick_panel_matches_short_tdx_names_and_empty_minutes_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    short_rows = [
        {"code": "sh510050", "name": "50ETF", "cat": "宽基", "avg20_amount": 3e9},
        {"code": "sh510300", "name": "300ETF", "cat": "宽基", "avg20_amount": 5e9},
        {"code": "sh510500", "name": "500ETF", "cat": "宽基", "avg20_amount": 2e9},
        {"code": "sh512100", "name": "1000ETF", "cat": "宽基", "avg20_amount": 2e9},
        {"code": "sz159915", "name": "创业板ETF", "cat": "宽基", "avg20_amount": 4e9},
        {"code": "sh588000", "name": "科创50ETF", "cat": "宽基", "avg20_amount": 9e9},
    ]
    panel, notes = etfm.pick_panel(short_rows)
    assert len(panel) == 6 and not notes
    assert panel["上证50"]["code"] == "sh510050"
    assert panel["科创50"]["code"] == "sh588000"
    assert len({v["code"] for v in panel.values()}) == 6

    # P2: 全部拉取失败（空 buckets）必须抛错而非假写 grade=无
    data_dir = tmp_path / "data"
    panel_dir = data_dir / "panel"
    panel_dir.mkdir(parents=True)
    (panel_dir / "etf_snapshot_latest.json").write_text(
        json.dumps({"date": "20261222", "rows": short_rows}, ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(etfm, "_fetch_minutes_eltdx", lambda *a, **kw: (["20261222"], {}, 0.0))
    with pytest.raises(RuntimeError, match="分钟线拉取为空"):
        etfm.build_etf_minute(data_dir, panel_dir, date8="20261222", baseline_days=5)
