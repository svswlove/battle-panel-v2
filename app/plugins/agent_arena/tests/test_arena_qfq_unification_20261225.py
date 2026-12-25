# -*- coding: utf-8 -*-
"""2026-12-25 价格统一使用前复权（QFQ）回归测试（evolution / call_grader / discipline / kline_marks / campaign / backtest）。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.plugins.agent_arena import campaign_replay_data as crd
from app.plugins.agent_arena import discipline as disc_mod
from app.plugins.agent_arena import evolution as evo_mod
from app.plugins.agent_arena import kline_marks as km_mod
from app.plugins.agent_arena.store import ArenaPluginStore
from app.shared.arena_qfq import load_qfq_bars_from_track_pool
from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.backtest_ops import get_backtest_bars_op
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.storage import ArenaStorage
from tools.agent_arena.validators import ToolTraceRecorder


class _MinBar:
    def __init__(self, dt_str: str, px: float, pc: float = 8.14) -> None:
        self.time = datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
        self.close = px
        self.prev_close = pc


class _StubQuotes:
    def normalize(self, code: str) -> str:
        c = code.strip().upper()
        body, _, sfx = c.partition(".")
        return f"{sfx.lower()}{body}"

    def minute_bars_history(self, glb: str, td: str) -> list[_MinBar]:
        if glb == "sh600256" and td == "20261225":
            return [
                _MinBar("2026-12-25 09:30", 8.25),
                _MinBar("2026-12-25 09:31", 8.28),
                _MinBar("2026-12-25 14:20", 7.99),
                _MinBar("2026-12-25 15:00", 8.09),
            ]
        return []


class _StubCtx:
    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self.quotes = _StubQuotes()

    def db_read(self, name: str) -> sqlite3.Connection:
        assert name == "track_pool.db"
        return sqlite3.connect(str(self._db_path))

    def json_read(self, name: str) -> dict[str, Any]:
        return {"600256.SH": "广汇能源"} if name == "stock_names" else {}

    def panel_json(self, name: str) -> dict[str, Any]:
        return {}


def _build_exdiv_db(db_path: Path, *, include_today_factor: bool = True) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL)"
    )
    conn.execute(
        "CREATE TABLE factor (ts_code TEXT, trade_date TEXT, qfq_scale REAL, qfq_offset REAL)"
    )
    conn.execute(
        "CREATE TABLE corp_action (ts_code TEXT, event_date INTEGER, m REAL, c REAL)"
    )
    conn.execute(
        "CREATE TABLE sentiment (trade_date TEXT, stage TEXT, up_cnt INT, down_cnt INT, zt_total INT, dt_total INT)"
    )
    raw_kline = [
        ("600256.SH", "20261221", 7.93, 8.11, 7.86, 7.89, 100000.0, 800000.0),
        ("600256.SH", "20261222", 7.89, 8.08, 7.87, 8.07, 110000.0, 880000.0),
        ("600256.SH", "20261223", 8.15, 8.46, 8.11, 8.35, 130000.0, 1080000.0),
        ("600256.SH", "20261224", 8.34, 8.40, 8.27, 8.35, 95000.0, 790000.0),
        ("600256.SH", "20261225", 8.25, 8.32, 7.99, 8.09, 105000.0, 850000.0),
    ]
    conn.executemany("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", raw_kline)
    if include_today_factor:
        factors = [
            ("600256.SH", "20261221", 1.0, -0.21),
            ("600256.SH", "20261222", 1.0, -0.21),
            ("600256.SH", "20261223", 1.0, -0.21),
            ("600256.SH", "20261224", 1.0, -0.21),
            ("600256.SH", "20261225", 1.0, 0.0),
        ]
    else:
        factors = [("600256.SH", d, 1.0, 0.0) for d in ("20261221", "20261222", "20261223", "20261224")]
    conn.executemany("INSERT INTO factor VALUES (?,?,?,?)", factors)
    conn.execute("INSERT INTO corp_action VALUES ('600256.SH', 20261225, 1.0, 0.21)")
    conn.execute("INSERT INTO sentiment VALUES ('20261225', '退潮', 1100, 3900, 35, 22)")
    conn.commit()
    conn.close()


def test_qfq_loader_factor_and_pre_sync_corp_action_fallback(tmp_path: Path) -> None:
    db1 = tmp_path / "tp_synced.db"
    _build_exdiv_db(db1, include_today_factor=True)
    bars1 = load_qfq_bars_from_track_pool(_StubCtx(db1), ["600256.SH"], anchor_date="20261225")["600256.SH"]
    by_d1 = {b["trade_date"]: b for b in bars1}
    assert by_d1["20261224"]["close"] == pytest.approx(8.14)
    assert by_d1["20261224"]["raw_close"] == pytest.approx(8.35)
    assert by_d1["20261225"]["close"] == pytest.approx(8.09)

    # 盘中未跑日终 factor 入库时，依靠 corp_action 同样精确前复权对齐
    db2 = tmp_path / "tp_intraday.db"
    _build_exdiv_db(db2, include_today_factor=False)
    bars2 = load_qfq_bars_from_track_pool(_StubCtx(db2), ["600256.SH"], anchor_date="20261225")["600256.SH"]
    by_d2 = {b["trade_date"]: b for b in bars2}
    assert by_d2["20261224"]["close"] == pytest.approx(8.14)
    assert by_d2["20261225"]["close"] == pytest.approx(8.09)


def test_evolution_discipline_marks_and_campaign_unified_qfq(tmp_path: Path) -> None:
    db_path = tmp_path / "track_pool.db"
    _build_exdiv_db(db_path, include_today_factor=True)
    ctx = _StubCtx(db_path)

    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    store = ArenaPluginStore(arena_dir)
    seat, _, _ = store.create_seat("xq_qfq", "小乔QFQ")
    aid = seat["agent_id"]
    uid = seat["sim_uid"]
    u_dir = sim_dir / "universes" / uid
    u_dir.mkdir(parents=True, exist_ok=True)

    # 1) 12-21..12-22 历史完整回合 + 12-25 09:31 除权日新开仓 9000@8.28（1R 止损 8.03）
    execs = [
        {"exec_id": "e1", "order_id": "o1", "ts_code": "600256.SH", "name": "广汇能源", "side": "BUY", "qty": 2400, "price": 8.08, "fee": 5.0, "trade_date": "20261221", "ts": "2026-12-21 10:05:00", "stop_loss_1r": 7.80},
        {"exec_id": "e2", "order_id": "o2", "ts_code": "600256.SH", "name": "广汇能源", "side": "SELL", "qty": 2400, "price": 8.015, "fee": 8.88, "trade_date": "20261222", "ts": "2026-12-22 10:30:00"},
        {"exec_id": "e3", "order_id": "o3", "ts_code": "600256.SH", "name": "广汇能源", "side": "BUY", "qty": 9000, "price": 8.28, "fee": 12.0, "trade_date": "20261225", "ts": "2026-12-25 09:31:15", "stop_loss_1r": 8.03},
    ]
    decs = [
        {"order_id": "o1", "ts_code": "600256.SH", "action": "BUY", "trade_date": "20261221", "price": 8.08, "stop_loss_1r": 7.80},
        {"order_id": "o2", "ts_code": "600256.SH", "action": "SELL", "trade_date": "20261222", "price": 8.015},
        {"order_id": "o3", "ts_code": "600256.SH", "action": "BUY", "trade_date": "20261225", "price": 8.28, "stop_loss_1r": 8.03},
    ]
    (u_dir / "executions.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in execs) + "\n", encoding="utf-8")
    (u_dir / "decisions.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in decs) + "\n", encoding="utf-8")
    (u_dir / "state.json").write_text(
        json.dumps({
            "uid": uid,
            "trade_date": "20261225",
            "cash": 420000.0,
            "initial_cash": 500000.0,
            "positions": {"600256.SH": {"ts_code": "600256.SH", "qty": 9000, "available_qty": 0, "avg_cost": 8.28, "last_price": 8.09, "stop_loss_1r": 8.03}},
            "cond_orders": [],
            "equity_curve": [{"date": "20261224", "equity": 500000.0}, {"date": "20261225", "equity": 498290.0}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    # 12-24 晚间按除息前价格写下两条分支预判
    ag_dir = store.agent_dir(aid)
    ag_dir.mkdir(parents=True, exist_ok=True)
    journal_row = {
        "trade_date": "20261224",
        "ts": "2026-12-24 21:02:13",
        "tomorrow_calls": [
            {"target_trade_date": "2026-12-25", "target_trade_date8": "20261225", "symbol": "600256.SH", "playbook_id": "EXPLORE", "trigger_cond": {"price_lte": 8.22, "min_vol_ratio": 0.7}, "planned_action": "BUY", "invalidation_price": 8.11},
            {"target_trade_date": "2026-12-25", "target_trade_date8": "20261225", "symbol": "600256.SH", "playbook_id": "EXPLORE", "trigger_cond": {"price_gte": 8.46, "min_vol_ratio": 1.3}, "planned_action": "BUY", "invalidation_price": 8.24},
        ],
    }
    (ag_dir / "journal.jsonl").write_text(json.dumps(journal_row, ensure_ascii=False) + "\n", encoding="utf-8")

    rep = evo_mod.build_evolution_report(ctx, store, seat, scope="live", sim_base_dir=sim_dir, today_date8="20261225")
    assert rep["ok"] is True

    # A. 历史 Episode 统一映射到前复权（8.08 -> 7.87, 8.015 -> 7.805, 7.80 -> 7.59），且跨除权日 post_exit_mfe 准确
    ep = rep["episodes_recent"][0]
    assert ep["entry_price"] == pytest.approx(7.87)
    assert ep["exit_price"] == pytest.approx(7.805)
    assert ep["stop_loss_1r"] == pytest.approx(7.59)
    assert ep["mae_pct"] == pytest.approx(-2.80, abs=0.02)
    assert ep["post_exit_mfe_pct"] == pytest.approx(6.60, abs=0.02)

    # B. 次日预判硬判卷：自动按前复权仿射偏移 -0.21 对齐（8.11->7.90, 8.22->8.01; 8.24->8.03, 8.46->8.25），涨跌=-0.61%，绝不误判破证伪强买
    g_calls = rep["graded_tomorrow_calls"]
    assert len(g_calls) == 2
    g1, g2 = g_calls[0], g_calls[1]
    assert g1["ex_div_adjusted"] is True and g1["effective_invalidation_price"] == pytest.approx(7.90)
    assert g1["effective_trigger_cond"]["price_lte"] == pytest.approx(8.01)
    assert "-0.61%" in g1["detail"]
    assert g1.get("price_window_mismatch") is True
    assert g2["ex_div_adjusted"] is True and g2["effective_invalidation_price"] == pytest.approx(8.03)
    assert g2["verdict"] != "INVALIDATED_BUT_FORCED"
    assert "未破证伪位" in g2["detail"]

    # C. K 线买卖点旗帜与战役日线全部统一前复权
    marks_doc = km_mod.build_kline_marks(ctx, store, code="600256.SH", sim_base_dir=sim_dir)
    m_21 = next(m for m in marks_doc["marks"] if m["trade_date"] == "20261221")
    assert m_21["price"] == pytest.approx(7.87)
    assert m_21["raw_price"] == pytest.approx(8.08)
    assert m_21["stop_loss_1r"] == pytest.approx(7.59)

    ck = crd.load_campaign_kline_bars(ctx, ["600256.SH"], "20261221", "20261225")["600256.SH"]
    assert next(b for b in ck if b["date"] == "20261224")["close"] == pytest.approx(8.14)

    # D. 纪律审计跨除权持仓不误报 stop_breach：12-24 买 @8.35 设 1R=8.15（前复权 7.94），12-25 现价 8.09 > 7.94
    seat2, _, _ = store.create_seat("cat_hold", "跨除权持仓猫")
    u2_dir = sim_dir / "universes" / seat2["sim_uid"]
    u2_dir.mkdir(parents=True, exist_ok=True)
    (u2_dir / "executions.jsonl").write_text(
        json.dumps({"exec_id": "eh1", "order_id": "oh1", "ts_code": "600256.SH", "side": "BUY", "qty": 1000, "price": 8.35, "trade_date": "20261224", "ts": "2026-12-24 14:50:00", "stop_loss_1r": 8.15}) + "\n",
        encoding="utf-8",
    )
    (u2_dir / "decisions.jsonl").write_text("", encoding="utf-8")
    (u2_dir / "state.json").write_text(
        json.dumps({"uid": seat2["sim_uid"], "trade_date": "20261225", "positions": {"600256.SH": {"qty": 1000, "available_qty": 1000, "avg_cost": 8.14, "last_price": 8.09, "stop_loss_1r": 7.94}}}),
        encoding="utf-8",
    )
    disc_res = disc_mod.build_discipline_audit(ctx, store, seat2, sim_base_dir=sim_dir, events=[])
    assert disc_res["summary"]["stop_breach_count"] == 0


def test_backtest_bars_enforces_qfq_only(tmp_path: Path) -> None:
    st = ArenaStorage(tmp_path / "arena")
    auth = AuthManager(st)
    seat, _ = auth.create_seat("bt_cat", "回测猫")
    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"bars": []})), base_url="http://test"))
    tracer = ToolTraceRecorder()
    for bad_adj in ("none", "hfq", "raw"):
        with pytest.raises(ArenaValidationError) as exc:
            get_backtest_bars_op(st, pc, tracer, seat, ts_codes=["600256.SH"], adjust=bad_adj)
        assert exc.value.error_code == "invalid_adjust"


def test_grade_due_calls_historical_post_exdiv_uses_tnow_qfq_frame() -> None:
    """历史预判跨后续除权日复评时，written_d8 原始阈值应直接映射到 T_now 前复权坐标系，与 day_bar / 成交同框。"""
    from app.shared.arena_call_grader import grade_due_calls

    # 12-23 写下 12-24 预判（当时原价 ~10.00，证伪位 9.80，触发 <= 9.95）；
    # 12-26 发生每股派息 1.00 元除权，使得 T_now=12-26 锚定下 12-23/12-24 的 QFQ offset 均为 -1.00（scale=1.0）。
    journal_rows = [
        {
            "trade_date": "20261223",
            "ts": "2026-12-23 21:00:00",
            "tomorrow_calls": [
                {
                    "target_trade_date": "2026-12-24",
                    "target_trade_date8": "20261224",
                    "symbol": "600256.SH",
                    "playbook_id": "EXPLORE",
                    "trigger_cond": {"price_lte": 9.95},
                    "planned_action": "BUY",
                    "invalidation_price": 9.80,
                }
            ],
        }
    ]
    bars_by_code = {
        "600256.SH": [
            {"trade_date": "20261223", "open": 9.00, "high": 9.10, "low": 8.95, "close": 9.00, "raw_close": 10.00, "vol": 1000, "qfq_scale": 1.0, "qfq_offset": -1.0},
            {"trade_date": "20261224", "open": 8.98, "high": 9.15, "low": 8.90, "close": 9.10, "raw_close": 10.10, "vol": 1200, "qfq_scale": 1.0, "qfq_offset": -1.0},
            {"trade_date": "20261226", "open": 9.10, "high": 9.20, "low": 9.05, "close": 9.15, "raw_close": 9.15, "vol": 1100, "qfq_scale": 1.0, "qfq_offset": 0.0},
        ]
    }
    res = grade_due_calls(
        journal_rows,
        bars_by_code=bars_by_code,
        today_date8="20261224",
        day_executions=[{"trade_date": "20261224", "ts_code": "600256.SH", "side": "BUY", "qty": 1000, "price": 9.92}],
    )
    assert len(res) == 1
    g = res[0]
    assert g["ex_div_adjusted"] is True
    # 9.80 - 1.00 = 8.80, 9.95 - 1.00 = 8.95 — 与 day_bar (low=8.90, close=9.10) 和投影后成交 (8.92) 同处 T_now QFQ 坐标系
    assert g["effective_invalidation_price"] == pytest.approx(8.80)
    assert g["effective_trigger_cond"]["price_lte"] == pytest.approx(8.95)
    assert g["verdict"] != "INVALIDATED_BUT_FORCED"
    assert "证伪位 9.80 已折算为 8.80" in g["detail"]
    assert "触达计划条件且在有效价格窗口内执行 BUY" in g["detail"]
