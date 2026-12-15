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


def test_bootstrap_offline_does_not_create_empty_amv_db_on_empty_dir(tmp_path: Path):
    ws = tmp_path / "empty_ws"
    data_dir = ws / "data"
    panel_dir = data_dir / "panel"
    res = bootstrap_standalone.bootstrap_offline(ws, data_dir, panel_dir, force_standalone=True, log=lambda *_: None)
    assert res["ok"] is True
    assert not (data_dir / "amv_board.db").exists(), "空数据目录绝不能伪造 0 行 amv_board.db 误导健康检测"


def test_bootstrap_offline_rebuilds_amv_board_from_ths_and_track_pool(tmp_path: Path):
    ws = tmp_path / "partial_ws"
    data_dir = ws / "data"
    panel_dir = data_dir / "panel"
    panel_dir.mkdir(parents=True, exist_ok=True)

    # 1. 构造最小 ths_board.db（1 个 L2 板块 + 2 只成分股）
    ths_con = sqlite3.connect(str(data_dir / "ths_board.db"))
    try:
        ths_con.execute(
            "CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER, l1 TEXT, l1_src TEXT, n_members INTEGER, updated_at TEXT)"
        )
        ths_con.execute(
            "CREATE TABLE board_member (board_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (board_code, stock))"
        )
        ths_con.execute("INSERT INTO board VALUES ('881101.TI', '半导体', 2, '电子', 'sw', 2, '2026-12-13')")
        ths_con.executemany("INSERT INTO board_member VALUES (?, ?)", [("881101.TI", "600001"), ("881101.TI", "600002")])
        ths_con.commit()
    finally:
        ths_con.close()

    # 2. 构造最小 track_pool.db（kline + float_anchor），不放 amv_board.db
    tr_con = sqlite3.connect(str(data_dir / "track_pool.db"))
    try:
        tr_con.execute(
            "CREATE TABLE kline (ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY (ts_code, trade_date))"
        )
        tr_con.execute(
            "CREATE TABLE float_anchor (code TEXT PRIMARY KEY, float_shares REAL NOT NULL, total_shares REAL, free_float_shares REAL, updated_at TEXT)"
        )
        tr_con.executemany(
            "INSERT INTO float_anchor VALUES (?, ?, ?, ?, ?)",
            [("600001", 1.0e8, 1.2e8, 1.0e8, "2026-12-13"), ("600002", 2.0e8, 2.2e8, 2.0e8, "2026-12-13")],
        )
        for d8, p1, p2 in (("20261210", 10.0, 20.0), ("20261211", 10.5, 20.4), ("20261212", 10.8, 21.0)):
            tr_con.execute("INSERT INTO kline VALUES ('600001.SH', ?, ?, ?, ?, ?, 5000000, ?)", (d8, p1, p1, p1, p1, p1 * 5e6))
            tr_con.execute("INSERT INTO kline VALUES ('600002.SH', ?, ?, ?, ?, ?, 6000000, ?)", (d8, p2, p2, p2, p2, p2 * 6e6))
        tr_con.commit()
    finally:
        tr_con.close()

    res = bootstrap_standalone.bootstrap_offline(ws, data_dir, panel_dir, force_standalone=True, log=lambda *_: None)
    assert res["ok"] is True
    assert "amv_board_rebuilt_offline" in res["actions"]
    assert (data_dir / "amv_board.db").is_file()
    assert (panel_dir / "sector_temp_latest.json").is_file()
    assert (panel_dir / "amv_regime_latest.json").is_file()

    # 验证 sector 插件可直接读出 L2 目录树
    from app.plugins.sector import backend as sector_backend

    class _MiniCtx:
        def db_read(self, name: str):
            p = data_dir / name
            if not p.is_file():
                raise FileNotFoundError(str(p))
            return sqlite3.connect(str(p))

    tree = sector_backend.build_tree(_MiniCtx())
    assert tree["counts"]["L2"] == 1
    assert tree["l2"][0]["code"] == "881101.TI"


def test_bootstrap_offline_heals_two_table_amv_board_schema(tmp_path: Path):
    ws = tmp_path / "twotbl_ws"
    data_dir = ws / "data"
    panel_dir = data_dir / "panel"
    panel_dir.mkdir(parents=True, exist_ok=True)

    # 模拟 build_boards.py 只写了 sector_daily + store_meta 两张表
    con = sqlite3.connect(str(data_dir / "amv_board.db"))
    try:
        con.execute(
            "CREATE TABLE sector_daily (date TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, amv REAL NOT NULL, share REAL NOT NULL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL, PRIMARY KEY (date, level, code))"
        )
        con.execute("CREATE TABLE store_meta (key TEXT PRIMARY KEY, value TEXT)")
        con.execute(
            "INSERT INTO sector_daily VALUES ('2026-12-12', 'L2', '881001', '煤炭开采', 1200000000.0, 1.0, 1, 0.0, 0.0, NULL)"
        )
        con.execute("INSERT INTO store_meta VALUES ('latest_date', '2026-12-12')")
        con.commit()
    finally:
        con.close()

    res = bootstrap_standalone.bootstrap_offline(ws, data_dir, panel_dir, force_standalone=True, log=lambda *_: None)
    assert res["ok"] is True
    assert "amv_board_schema_healed" in res["actions"]

    con = sqlite3.connect(str(data_dir / "amv_board.db"))
    try:
        meta_cnt = con.execute("SELECT COUNT(*) FROM sector_meta WHERE level='L2'").fetchone()[0]
        tot_cnt = con.execute("SELECT COUNT(*) FROM daily_total").fetchone()[0]
        assert meta_cnt == 1
        assert tot_cnt == 1
    finally:
        con.close()


def test_daily_update_blocks_when_amv_missing_and_optional_steps_do_not_call_six_hits(tmp_path: Path, monkeypatch):
    from tools import daily_update

    data_dir = tmp_path / "du_data"
    panel_dir = data_dir / "panel"
    data_dir.mkdir(parents=True, exist_ok=True)

    # 预先放入 ths_board.db，使 boards(ths) 步通过但无 amv_board.db
    tcon = sqlite3.connect(str(data_dir / "ths_board.db"))
    try:
        tcon.execute("CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER)")
        tcon.execute("INSERT INTO board VALUES ('881101.TI', '半导体', 2)")
        tcon.commit()
    finally:
        tcon.close()

    monkeypatch.setenv("HITHINK_KEY", "dummy-key-for-unit-test")

    ran_steps = []

    def _fake_run_step(step, log_path, timeout, quiet):
        ran_steps.append(step.name)
        if step.name == "amv":
            step.exit_code = 1
        elif step.name == "sector":
            step.exit_code = 1
        else:
            step.exit_code = 0

    monkeypatch.setattr(daily_update, "_run_step", _fake_run_step)
    rc = daily_update.main([
        "--data-dir", str(data_dir),
        "--panel-dir", str(panel_dir),
        "--board-source", "ths",
        "--quiet",
    ])
    assert rc == 1, "amv_board.db 未生成时必须阻断并返回退出码 1"
    assert "stock_names" in ran_steps
    assert "boards" in ran_steps
    assert "amv" in ran_steps
    assert "six" not in ran_steps, "amv 阻断后不应继续运行 six"


def test_peg_valuation_offline_works_without_requests_package(tmp_path: Path, monkeypatch):
    """便携版 runtime 仅含 requirements-full.txt（不含 requests），离线估值页必须能经 httpx/urllib 兜底正常渲染。"""
    import importlib
    import sys

    monkeypatch.setitem(sys.modules, "requests", None)
    sys.modules.pop("tools.peg.peg_dashboard", None)
    sys.modules.pop("tools.build_valuation_peg", None)

    peg_mod = importlib.import_module("tools.peg.peg_dashboard")
    assert peg_mod._requests is None
    assert peg_mod.EM_SESSION is not None

    bvp = importlib.import_module("tools.build_valuation_peg")
    ws = tmp_path / "ws_no_req"
    ddir = ws / "data"
    ddir.mkdir(parents=True, exist_ok=True)
    out = bvp.build_valuation_html(ws, ddir, offline=True, log=lambda *_: None)
    assert out.is_file()
    html = out.read_text(encoding="utf-8")
    assert len(html) > 10_000
    assert "PEG" in html


def test_bootstrap_enrich_checks_panel_v2_thermometer_dir_and_is_idempotent(tmp_path: Path, monkeypatch):
    """Phase 2 --enrich 必须检查 data/panel_v2/thermometer/（而非 data/panel/thermometer/）并幂等补缺。"""
    ws = tmp_path / "enrich_ws"
    ddir = ws / "data"
    pdir = ddir / "panel"
    thm_dir = ddir / "panel_v2" / "thermometer"
    pdir.mkdir(parents=True, exist_ok=True)
    thm_dir.mkdir(parents=True, exist_ok=True)

    # 预先放好其它无关文件，只让温度计三件套缺失
    (ddir / "stock_names.json").write_text("{}", encoding="utf-8")
    (pdir / "etf_snapshot_latest.json").write_text("{}", encoding="utf-8")
    (pdir / "daxiao_latest.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(bootstrap_standalone, "_count_news_rows", lambda *_: 10)

    calls = []

    def _fake_sub(script_rel, args, **kwargs):
        calls.append((script_rel, list(args)))
        if script_rel == "tools/market_temp/refresh_thermometer_snapshots.py":
            for fn in ("index_880008_series.json", "margin_market_series.json", "dragon_market_series.json"):
                (thm_dir / fn).write_text('{"meta":{},"series":[]}', encoding="utf-8")
        return True

    monkeypatch.setattr(bootstrap_standalone, "_run_tool_subprocess", _fake_sub)

    r1 = bootstrap_standalone.bootstrap_enrich(ws, ddir, pdir, force_standalone=True, log=lambda *_: None)
    assert "thermometer_snapshots" in r1["actions"]
    assert calls == [("tools/market_temp/refresh_thermometer_snapshots.py", ["--data-dir", str(ddir), "--only-missing"])]

    # 二次调用：三份文件已在 data/panel_v2/thermometer/ 就位，必须完全跳过不再重复拉取
    calls.clear()
    r2 = bootstrap_standalone.bootstrap_enrich(ws, ddir, pdir, force_standalone=True, log=lambda *_: None)
    assert "thermometer_snapshots" not in r2["actions"]
    assert calls == []


def test_bootstrap_enrich_runs_perfect_chart_when_kline_present_and_is_idempotent(tmp_path: Path, monkeypatch):
    """Phase 2 --enrich 在本地已有 track_pool.db::kline 且缺 perfect_chart/latest.json 时自动补算，落盘后幂等跳过。"""
    import sqlite3

    ws = tmp_path / "enrich_pc_ws"
    ddir = ws / "data"
    pdir = ddir / "panel"
    thm_dir = ddir / "panel_v2" / "thermometer"
    pc_dir = ddir / "panel_v2" / "perfect_chart"
    pdir.mkdir(parents=True, exist_ok=True)
    thm_dir.mkdir(parents=True, exist_ok=True)

    (ddir / "stock_names.json").write_text("{}", encoding="utf-8")
    (pdir / "etf_snapshot_latest.json").write_text("{}", encoding="utf-8")
    (pdir / "daxiao_latest.json").write_text("{}", encoding="utf-8")
    for fn in ("index_880008_series.json", "margin_market_series.json", "dragon_market_series.json"):
        (thm_dir / fn).write_text('{"meta":{},"series":[]}', encoding="utf-8")
    monkeypatch.setattr(bootstrap_standalone, "_count_news_rows", lambda *_: 10)

    con = sqlite3.connect(str(ddir / "track_pool.db"))
    try:
        con.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, close REAL)")
        con.execute("INSERT INTO kline VALUES ('600366.SH', '20261215', 13.2)")
        con.commit()
    finally:
        con.close()

    calls = []

    def _fake_sub(script_rel, args, **kwargs):
        calls.append((script_rel, list(args)))
        if script_rel == "tools/perfect_chart_engine.py":
            pc_dir.mkdir(parents=True, exist_ok=True)
            (pc_dir / "latest.json").write_text('{"meta":{},"rows":[]}', encoding="utf-8")
        return True

    monkeypatch.setattr(bootstrap_standalone, "_run_tool_subprocess", _fake_sub)

    r1 = bootstrap_standalone.bootstrap_enrich(ws, ddir, pdir, force_standalone=True, log=lambda *_: None)
    assert "perfect_chart" in r1["actions"]
    assert calls == [("tools/perfect_chart_engine.py", ["--data-dir", str(ddir), "--out-dir", str(pc_dir)])]

    calls.clear()
    r2 = bootstrap_standalone.bootstrap_enrich(ws, ddir, pdir, force_standalone=True, log=lambda *_: None)
    assert "perfect_chart" not in r2["actions"]
    assert calls == []


