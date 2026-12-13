# -*- coding: utf-8 -*-
"""统一渐进式 AI Skill 目录结构与 tools/bootstrap_standalone.py 冷启动自愈单测。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from tools import bootstrap_standalone

ROOT = Path(__file__).resolve().parents[2]


def test_unified_progressive_disclosure_skill_layout():
    skills_root = ROOT / "examples" / "agent_skills"
    assert not (skills_root / "daily-review").exists(), "旧拆分目录 daily-review 应已合并移除"
    assert not (skills_root / "concept-tracker").exists(), "旧拆分目录 concept-tracker 应已合并移除"

    bp_dir = skills_root / "battle-panel"
    skill_md = bp_dir / "SKILL.md"
    assert skill_md.is_file()
    text = skill_md.read_text(encoding="utf-8")
    assert "name: battle-panel" in text
    assert "workspace.json" in text
    assert len(text.splitlines()) <= 120, "SKILL.md 入口文件应保持精简以遵守渐进式披露"

    for ref_name in ("daily-review.md", "concept-tracker.md", "migrate-old-data.md", "data-sources.md"):
        ref_path = bp_dir / "references" / ref_name
        assert ref_path.is_file(), f"缺少参考文件: {ref_path}"
        assert f"references/{ref_name}" in text
        assert ref_path.stat().st_size > 300

    mig_text = (bp_dir / "references" / "migrate-old-data.md").read_text(encoding="utf-8")
    assert "demo_ws" in mig_text
    assert "sqlite3" in mig_text
    assert "bootstrap_standalone.py" in mig_text


def test_bootstrap_standalone_offline_heals_legacy_data_pack_and_is_idempotent(tmp_path: Path):
    ws = tmp_path / "portable_ws"
    data_dir = ws / "data"
    panel_dir = data_dir / "panel"
    panel_dir.mkdir(parents=True, exist_ok=True)

    # 1. 构造老版 track_pool.db（sentiment 表缺少 zt_ever 等 6 列，且保留 1 行历史数据）
    db_path = data_dir / "track_pool.db"
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            """CREATE TABLE sentiment (
                trade_date TEXT NOT NULL,
                ts TEXT NOT NULL,
                zt_total REAL,
                dt_total REAL,
                lb2plus REAL,
                height REAL,
                up_cnt REAL,
                down_cnt REAL,
                stage TEXT,
                stage_note TEXT,
                premium REAL,
                PRIMARY KEY (trade_date, ts)
            )"""
        )
        con.execute(
            "INSERT INTO sentiment (trade_date, ts, zt_total, dt_total, lb2plus, height, up_cnt, down_cnt, stage) "
            "VALUES ('20261211', 'close', 58, 4, 12, 5, 3100, 1900, '温和')"
        )
        con.commit()
    finally:
        con.close()

    # 2. 放入最小 amv_regime_latest.json 模拟外部基础包
    (panel_dir / "amv_regime_latest.json").write_text(
        json.dumps({"date": "2026-12-11", "state": "偏多"}, ensure_ascii=False),
        encoding="utf-8",
    )

    # 3. 执行第一轮离线自愈
    res1 = bootstrap_standalone.bootstrap_offline(ws, data_dir, panel_dir, force_standalone=True, log=lambda *_: None)
    assert res1["ok"] is True
    assert "sentiment_schema_migrated" in res1["actions"]
    assert "news_db_init_offline" in res1["actions"]
    assert "valuation_peg_offline" in res1["actions"]
    assert "starter_concept_doc" in res1["actions"]
    assert "starter_review_doc" in res1["actions"]
    assert "ops_snapshot" in res1["actions"]

    # 验证 sentiment 6 列已补齐且历史行完整保留
    con = sqlite3.connect(str(db_path))
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(sentiment)")}
        for col in ("zt_ever", "reseal_rate", "promotion_2b", "promotion_3b", "promotion_4b", "promotion_5b"):
            assert col in cols
        row = con.execute("SELECT zt_total, stage FROM sentiment WHERE trade_date='20261211'").fetchone()
        assert row == (58.0, "温和")
    finally:
        con.close()

    # 验证 news.db 6 表 + 兼容 PYTHONPATH 的垫片
    assert (data_dir / "news" / "news.db").is_file()
    shim_py = ws / "projects" / "news-events" / "run_ingest.py"
    assert shim_py.is_file()
    assert "PYTHONPATH" in shim_py.read_text(encoding="utf-8")

    # 验证估值页、ops 快照、概念总表、首日复盘全部就位
    assert (ws / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html").is_file()
    ops_path = panel_dir / "ops_status.json"
    assert ops_path.is_file()
    ops_doc = json.loads(ops_path.read_text(encoding="utf-8"))
    assert isinstance(ops_doc.get("freshness"), list) and len(ops_doc["freshness"]) >= 40
    assert ops_doc["daemons"][0]["status"] == "活"
    assert ops_doc["tasks"][0]["status"] == "成功"
    concept_master = ws / "夏天-activity" / "概念追踪" / "概念与催化总表.md"
    assert concept_master.is_file()
    review_files = list((ws / "夏天-activity" / "每日复盘").glob("日复盘 *.md"))
    assert len(review_files) == 1

    # 4. 模拟用户手工修改概念表和复盘，二次运行自愈绝不覆盖
    concept_master.write_text("# 用户自定义概念表\n", encoding="utf-8")
    review_files[0].write_text("# 用户自定义复盘\n", encoding="utf-8")
    res2 = bootstrap_standalone.bootstrap_offline(ws, data_dir, panel_dir, force_standalone=True, log=lambda *_: None)
    assert res2["ok"] is True
    assert "starter_concept_doc" not in res2["actions"]
    assert "starter_review_doc" not in res2["actions"]
    assert concept_master.read_text(encoding="utf-8") == "# 用户自定义概念表\n"
    assert review_files[0].read_text(encoding="utf-8") == "# 用户自定义复盘\n"
