# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_store.py · 多宇宙账本、错题本与合规门禁单测。"""
from __future__ import annotations

import re
import threading
from pathlib import Path

import pytest

from app.core.arch_guard import scan_plugin_source
from app.core.manifest import load_manifest
from app.plugins.sim.store import SimStore

SIM_DIR = Path(__file__).resolve().parents[1]

CUTOVER_BANNED_TOKENS = [
    ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(",
    ".rmdir(", ".symlink_to(",
    "os.remove(", "os.unlink(", "os.rename(", "os.replace(",
    "os.makedirs(", "shutil.rmtree(", "shutil.move(", "shutil.copy",
    "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
    "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
    "requests.post", "requests.put", "requests.delete", "requests.patch",
    "urllib.request.urlopen", "httpx.post", "httpx.put",
    "subprocess.", "os.system(", "os.popen(", "Popen(",
]
OPEN_WRITE_RE = re.compile(r"open\s*\([^)]{0,240}?,\s*[\"'](?:w|a|wb|ab|x|xb)[\"']")
OPEN_KW_WRITE_RE = re.compile(r"open\s*\([^)]{0,240}?mode\s*=\s*[\"'](?:w|a|wb|ab|x|xb)[\"']")


def test_universe_crud_and_logical_archive(tmp_path: Path) -> None:
    store = SimStore(base_dir=tmp_path)

    u_live = store.create_universe(
        "实盘模拟主账户",
        mode="live_paper",
        uid="live_main",
        initial_cash=500000.0,
        trade_date="20261210",
        set_active=True,
    )
    u_tm = store.create_universe(
        "十二月主线战役",
        mode="tm_campaign",
        uid="tm_dec",
        initial_cash=200000.0,
        trade_date="20261201",
        set_active=True,
    )
    u_dojo = store.create_universe("盲测道场01", mode="dojo_run", uid="dojo_01")

    assert u_live["cash"] == 500000.0
    assert store.get_active_universe("live")["uid"] == "live_main"
    assert store.get_active_universe("replay")["uid"] == "tm_dec"

    all_u = store.list_universes()
    assert {u["uid"] for u in all_u} == {"live_main", "tm_dec", "dojo_01"}
    assert [u["uid"] for u in store.list_universes(mode="dojo_run")] == ["dojo_01"]

    # 修改并原子保存（含备份）
    u_live["cash"] = 480000.0
    saved = store.save_universe(u_live, backup=True)
    assert saved["cash"] == 480000.0
    assert store.get_universe("live_main")["cash"] == 480000.0
    assert list((tmp_path / "backups" / "live_main").glob("state.state.*"))

    # 逻辑归档：保留物理文件，清掉活跃指针
    assert store.delete_universe("tm_dec") is True
    assert store.state_path("tm_dec").is_file()
    assert store.get_universe("tm_dec")["archived"] is True
    assert store.get_active_universe("replay") is None
    assert "tm_dec" not in {u["uid"] for u in store.list_universes()}
    assert "tm_dec" in {u["uid"] for u in store.list_universes(include_archived=True)}


def test_executions_decisions_premarket_and_fork(tmp_path: Path) -> None:
    store = SimStore(base_dir=tmp_path)
    store.create_universe("战役A", mode="tm_campaign", uid="camp_a", trade_date="20261202")

    ex1 = store.append_execution("camp_a", {
        "order_id": "ord_1",
        "trade_date": "20261202",
        "ts_code": "600519.SH",
        "name": "贵州茅台",
        "side": "BUY",
        "qty": 100,
        "price": 1500.0,
        "commission": 15.0,
        "transfer_fee": 1.5,
        "stamp_duty": 0.0,
        "stop_loss_1r": 1450.0,
        "tag": "回踩白线",
    })
    assert ex1["fee"] == 16.5
    assert ex1["amount"] == 150000.0

    dec1 = store.append_decision("camp_a", {
        "trade_date": "20261202",
        "action": "BUY",
        "ts_code": "600519.SH",
        "logic_tag": "回踩白线",
        "mood_tag": "冷静",
        "stop_loss_1r": 1450.0,
        "env_snapshot": {"regime": {"state": "多"}},
    })
    store.append_decision("camp_a", {
        "trade_date": "20261202",
        "action": "PASS",
        "ts_code": "000001.SZ",
        "note": "未达买点观望",
    })

    assert len(store.load_executions("camp_a", ts_code="600519.SH")) == 1
    assert len(store.load_decisions("camp_a")) == 2
    assert len(store.load_decisions("camp_a", action="PASS")) == 1
    assert dec1["action"] == "BUY"

    # 盘前预判卡
    st = store.save_premarket_note("camp_a", "20261203", "1. 看AI硬件分歧承接\n2. 严禁追高\n3. 守1R止损")
    assert "20261203" in st["premarket_notes"]

    # 时空分叉
    forked = store.fork_universe("camp_a", "战役A-激进分支", new_uid="camp_b")
    assert forked["meta"]["forked_from"] == "camp_a"
    assert len(store.load_executions("camp_b")) == 1
    assert len(store.load_decisions("camp_b")) == 2
    # 分支隔离：向分支追加不影响源宇宙
    store.append_execution("camp_b", {
        "trade_date": "20261203",
        "ts_code": "600519.SH",
        "side": "SELL",
        "qty": 100,
        "price": 1560.0,
    })
    assert len(store.load_executions("camp_a")) == 1
    assert len(store.load_executions("camp_b")) == 2


def test_mistake_book_lifecycle(tmp_path: Path) -> None:
    store = SimStore(base_dir=tmp_path)
    m = store.add_mistake({
        "source_uid": "live_1",
        "source_mode": "live_paper",
        "ts_code": "300308.SZ",
        "name": "中际旭创",
        "entry_date": "20261203",
        "exit_date": "20261205",
        "pnl_pct": -6.4,
        "r_multiple": -1.6,
        "mistake_tags": ["CHASING_HIGH", "NO_STOP_LOSS"],
        "note": "高潮日追高无止损",
    })
    assert m["retest_count"] == 0
    assert m["best_retest_pnl_pct"] is None

    assert len(store.list_mistakes(tag="CHASING_HIGH")) == 1
    assert len(store.list_mistakes(ts_code="300308.SZ")) == 1

    upd = store.update_mistake(m["id"], {"note": "复盘补充：应等次日分歧低吸"})
    assert upd is not None and "分歧低吸" in upd["note"]

    r1 = store.record_retest_result(m["id"], -1.2)
    r2 = store.record_retest_result(m["id"], 4.8)
    r3 = store.record_retest_result(m["id"], 2.1)
    assert r1["retest_count"] == 1 and r1["best_retest_pnl_pct"] == -1.2
    assert r2["retest_count"] == 2 and r2["best_retest_pnl_pct"] == 4.8
    assert r3["retest_count"] == 3 and r3["best_retest_pnl_pct"] == 4.8


def test_concurrent_execution_appends(tmp_path: Path) -> None:
    store = SimStore(base_dir=tmp_path)
    store.create_universe("并发测试", uid="conc_1")
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            for j in range(10):
                store.append_execution("conc_1", {
                    "trade_date": "20261210",
                    "ts_code": "000001.SZ",
                    "side": "BUY",
                    "qty": 100,
                    "price": 10.0 + idx * 0.01 + j * 0.001,
                })
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(store.load_executions("conc_1")) == 40


def test_uid_path_traversal_rejected(tmp_path: Path) -> None:
    store = SimStore(base_dir=tmp_path)
    with pytest.raises(ValueError):
        store.create_universe("bad", uid="../escape")
    with pytest.raises(ValueError):
        store.get_universe("a/b")


def test_sim_plugin_zero_arch_guard_and_cutover_gate_violations() -> None:
    """硬门禁自检：app/plugins/sim 非测试源码必须零 AST 违规且零 cutover_gate 禁用词。"""
    py_files = sorted(
        p for p in SIM_DIR.rglob("*.py")
        if "tests" not in p.parts and "__pycache__" not in p.parts
    )
    assert py_files, "未发现 sim 插件源码文件"

    ast_hits = set()
    static_hits: list[str] = []
    for path in py_files:
        rel = f"app/plugins/sim/{path.relative_to(SIM_DIR).as_posix()}"
        src = path.read_text(encoding="utf-8")
        ast_hits.update(
            scan_plugin_source(
                src,
                rel,
                "sim",
                declared_targets={"thermometer"},
                all_plugin_ids={"sim", "thermometer", "paper", "amv", "kline"},
            )
        )
        for token in CUTOVER_BANNED_TOKENS:
            if token in src:
                static_hits.append(f"{rel}:{token.strip()}")
        m = OPEN_WRITE_RE.search(src) or OPEN_KW_WRITE_RE.search(src)
        if m:
            static_hits.append(f"{rel}:open-write:{m.group(0)[:40]}")

    assert not ast_hits, f"AST arch_guard 违规: {sorted(ast_hits)}"
    assert not static_hits, f"cutover_gate 禁用词违规: {static_hits}"


def test_sim_plugin_manifest_valid() -> None:
    m = load_manifest(SIM_DIR)
    assert m.id == "sim"
    assert m.name == "模拟道场"
    assert m.enabled is True
    assert set(m.parquet_read) == {"tdx_5m", "tdx_1m"}
    assert "thermometer" in m.outputs_read
    assert m.nav is not None and m.nav.order == 42
