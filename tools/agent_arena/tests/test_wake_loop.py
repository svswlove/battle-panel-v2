# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_wake_loop.py · 外置哨兵 --loop 调度器隔离单测。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from tools.agent_arena.auth import AuthManager
from tools.agent_arena.storage import ArenaStorage, TZ_SH, estimate_tokens
from tools.agent_arena.wake_loop import (
    WAKE_TOKEN_BUDGET,
    build_wake_packet,
    deliver_wake,
    evaluate_rule,
    is_trading_window,
    run_once,
)


class _FakePanel:
    def __init__(
        self,
        *,
        stocks: dict[str, dict[str, Any]] | None = None,
        sectors: dict[str, Any] | None = None,
        account: dict[str, Any] | None = None,
        market: dict[str, Any] | None = None,
    ) -> None:
        self.stocks = stocks or {}
        self.sectors = sectors or {"mainline_top": [], "rank_top": []}
        self.account = account or {"universe": {"cash": 100000.0, "realized_pnl": 0.0}, "positions_list": []}
        self.market = market or {"latest": {"trade_date": "20261217", "amv_regime": "BULL", "position_cap_pct": 80, "emotion_score": 68, "panic_state": "CALM"}}

    def get_market_overview(self) -> dict[str, Any]:
        return self.market

    def get_sector_leaders(self, *, level: str = "L2", top_n: int = 8, sector_code: str | None = None) -> dict[str, Any]:
        return self.sectors

    def get_stock_brief(self, ts_code: str, *, daily_limit: int = 30, include_news: bool = True, style_profile: str = "balanced") -> dict[str, Any]:
        return self.stocks.get(ts_code, {})

    def get_universe_detail(self, sim_uid: str) -> dict[str, Any]:
        return self.account


def _online_seat(storage: ArenaStorage, agent_id: str = "cat1", *, ap_budget: int = 6, transport: str = "inbox_only") -> dict[str, Any]:
    auth = AuthManager(storage)
    seat, _ = auth.create_seat(agent_id, "狙击猫", ap_daily_budget=ap_budget, wake_transport=transport)
    return storage.mutate_seat(agent_id, lambda s: s.update({"status": "ONLINE", "session_epoch": 1, "ap_date": "20261217", "ap_used_today": 0}))


def test_trading_window_and_six_rule_types() -> None:
    assert is_trading_window(_dt.datetime(2026, 12, 17, 9, 30, tzinfo=TZ_SH)) is True
    assert is_trading_window(_dt.datetime(2026, 12, 17, 12, 0, tzinfo=TZ_SH)) is False
    assert is_trading_window(_dt.datetime(2026, 12, 19, 10, 0, tzinfo=TZ_SH)) is False  # Saturday

    now = _dt.datetime(2026, 12, 17, 10, 30, tzinfo=TZ_SH)
    brief = {
        "quote": {"last": 12.80, "change_pct": 5.2, "fresh": True, "quote_time": "10:30:00", "stats": {"vol_ratio": 3.4}, "bids": [[12.79, 100]], "asks": [[12.80, 80]]},
        "latest": {"last": 12.80, "change_pct": 5.2, "fresh": True},
    }
    sec = {"mainline_top": [{"code": "885728", "name": "人工智能", "pct": 3.8, "grade": "S"}], "rank_top": []}

    assert evaluate_rule({"rule_id": "r1", "type": "price_above", "ts_code": "000001.SZ", "threshold": 12.5}, now_dt=now, stock_brief=brief)[0] is True
    assert evaluate_rule({"rule_id": "r2", "type": "price_below", "ts_code": "000001.SZ", "threshold": 12.0}, now_dt=now, stock_brief=brief)[0] is False
    assert evaluate_rule({"rule_id": "r3", "type": "pct_change", "ts_code": "000001.SZ", "threshold": 5.0}, now_dt=now, stock_brief=brief)[0] is True
    assert evaluate_rule({"rule_id": "r4", "type": "volume_spike", "ts_code": "000001.SZ", "threshold": 2.5}, now_dt=now, stock_brief=brief)[0] is True
    assert evaluate_rule({"rule_id": "r5", "type": "sector_move", "sector_code": "885728", "threshold": 3.0}, now_dt=now, sector_doc=sec)[0] is True
    assert evaluate_rule({"rule_id": "r6", "type": "schedule_time", "at": "10:15", "note": "盘中巡检"}, now_dt=now)[0] is True


def test_fixed_pulses_dedup_and_ap_exhaustion_sleeping(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path)
    _online_seat(storage, "cat1", ap_budget=2)
    panel = _FakePanel()

    t1 = _dt.datetime(2026, 12, 17, 9, 26, tzinfo=TZ_SH)
    r1 = run_once(storage, panel, now=t1, include_fixed_pulses=True)
    assert len(r1["hits"]) == 1 and r1["hits"][0]["rule_id"] == "pulse_0925"

    # 同日重复扫描不重复触发
    r2 = run_once(storage, panel, now=t1, include_fixed_pulses=True)
    assert r2["hits"] == []

    # 14:41 触发第二脉冲，AP 达到 2/2 后自动切 SLEEPING
    t2 = _dt.datetime(2026, 12, 17, 14, 41, tzinfo=TZ_SH)
    r3 = run_once(storage, panel, now=t2, include_fixed_pulses=True)
    assert len(r3["hits"]) == 1 and r3["hits"][0]["rule_id"] == "pulse_1440"
    seat_after = storage.get_seat("cat1")
    assert seat_after is not None and seat_after["status"] == "SLEEPING" and seat_after["ap_used_today"] == 2

    # 15:06 因 AP 耗尽不再唤醒
    t3 = _dt.datetime(2026, 12, 17, 15, 6, tzinfo=TZ_SH)
    r4 = run_once(storage, panel, now=t3, include_fixed_pulses=True)
    assert r4["hits"] == [] and "cat1" in r4["ap_exhausted"]

    # 跨日自动重置 AP 并恢复 ONLINE
    next_day = _dt.datetime(2026, 12, 18, 9, 26, tzinfo=TZ_SH)
    r5 = run_once(storage, panel, now=next_day, include_fixed_pulses=True)
    assert len(r5["hits"]) == 1
    seat_next = storage.get_seat("cat1")
    assert seat_next is not None and seat_next["status"] == "ONLINE" and seat_next["ap_used_today"] == 1


def test_t1_lock_mutes_sell_rules_but_allows_buy_breakout(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path)
    _online_seat(storage, "cat_t1", ap_budget=6)
    storage.save_wake_rules("cat_t1", [
        {"rule_id": "sell_stop", "type": "price_below", "ts_code": "000001.SZ", "threshold": 11.0, "enabled": True},
        {"rule_id": "drop_pct", "type": "pct_change", "ts_code": "000001.SZ", "threshold": -3.0, "enabled": True},
        {"rule_id": "buy_break", "type": "price_above", "ts_code": "600519.SH", "threshold": 1500.0, "enabled": True},
    ])
    panel = _FakePanel(
        stocks={
            "000001.SZ": {"quote": {"last": 10.2, "change_pct": -5.0, "fresh": True}, "latest": {"last": 10.2, "change_pct": -5.0}},
            "600519.SH": {"quote": {"last": 1520.0, "change_pct": 2.1, "fresh": True}, "latest": {"last": 1520.0, "change_pct": 2.1}},
        },
        account={
            "universe": {"cash": 50000.0},
            "positions_list": [{"ts_code": "000001.SZ", "qty": 1000, "available_qty": 0, "t1_locked_qty": 1000}],
        },
    )
    now = _dt.datetime(2026, 12, 17, 10, 15, tzinfo=TZ_SH)
    res = run_once(storage, panel, now=now, include_fixed_pulses=False)
    assert [h["rule_id"] for h in res["hits"]] == ["buy_break"]
    muted_ids = {m["rule_id"] for m in res["t1_muted"]}
    assert muted_ids == {"sell_stop", "drop_pct"}


def test_wake_packet_budget_and_transport_security() -> None:
    now = _dt.datetime(2026, 12, 17, 10, 20, tzinfo=TZ_SH)
    big_positions = [
        {"ts_code": f"0000{i:02d}.SZ", "name": f"超长股票名称样本{i}" * 6, "qty": 1000, "available_qty": 1000, "avg_cost": 10.0, "last_price": 11.0, "pnl_pct": 10.0, "stop_loss_1r": 9.5}
        for i in range(15)
    ]
    pkt = build_wake_packet(
        seat={"agent_id": "cat1", "name": "狙击猫", "session_epoch": 2, "ap_daily_budget": 8, "ap_used_today": 1},
        rule={"rule_id": "r_big", "type": "price_above", "ts_code": "000001.SZ", "note": "突破观察" * 40},
        summary="000001.SZ 突破上沿，含意外令牌 arena_tok_secret_1234567890",
        target_snapshot={"ts_code": "000001.SZ", "last": 12.5, "extra": "x" * 6000},
        market_overview={"latest": {"amv_regime": "BULL", "position_cap_pct": 80, "blob": "y" * 4000}},
        acct_detail={"universe": {"cash": 50000.0}, "positions_list": big_positions},
        now_dt=now,
    )
    assert pkt["token_estimate"] <= WAKE_TOKEN_BUDGET
    assert estimate_tokens(pkt) <= WAKE_TOKEN_BUDGET
    assert "arena_tok_secret" not in str(pkt)

    # 非回环 webhook 拒发
    bad_wh = deliver_wake({"agent_id": "cat1", "wake_transport": "webhook", "wake_target": "https://evil.example.com/hook"}, pkt)
    assert bad_wh["delivered"] is False and bad_wh["reason"] == "non_loopback_rejected"

    # 回环 webhook 正常投递且零明文 Token
    captured: list[dict[str, Any]] = []

    def _fake_post(url: str, *, json: dict[str, Any], timeout: float) -> Any:
        captured.append({"url": url, "json": json, "timeout": timeout})
        return type("Resp", (), {"status_code": 200})()

    ok_wh = deliver_wake(
        {"agent_id": "cat1", "name": "狙击猫", "sim_uid": "arena_cat1", "wake_transport": "webhook", "wake_target": "http://127.0.0.1:9999/wake"},
        pkt,
        http_post=_fake_post,
    )
    assert ok_wh["delivered"] is True and len(captured) == 1
    assert "arena_tok_secret" not in str(captured[0]["json"])

    # cli 默认关闭
    cli_off = deliver_wake({"agent_id": "cat1", "wake_transport": "cli", "wake_target": ["echo", "hi"]}, pkt, allow_cli_transport=False)
    assert cli_off["delivered"] is False and cli_off["reason"] == "cli_transport_disabled"
