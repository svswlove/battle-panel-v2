# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_findings_20261219_sim.py · 小乔实测清单 sim/sector 侧（A1, A3, A4, B7, C1）隔离单测。"""
from __future__ import annotations

from typing import Any

from app.plugins.sim import analytics as sim_analytics
from app.plugins.sim.env_live_gate import resolve_intraday_replay_gate
from app.plugins.sim.matching import audit_discipline


def test_a1_arena_universe_skips_unified_over_cap_and_concentrated_flags() -> None:
    env = {"gate_status": "green", "position_cap_pct": 20.0}
    order = {"ts_code": "300308.SZ", "side": "BUY", "qty": 100, "price": 408.0}

    # 人类模拟盘：10万账户买 1 手 408 元（40.8% 仓位）在 20% 上限下仍触发 OVER_CAP + OVER_CONCENTRATED
    human_state = {"uid": "live_human", "initial_cash": 100000.0, "cash": 100000.0, "positions": {}, "meta": {}}
    disc_human = audit_discipline(order, human_state, env)
    assert "OVER_CAP" in disc_human["flag_codes"]
    assert "OVER_CONCENTRATED" in disc_human["flag_codes"]
    assert disc_human["requires_cooldown"] is True

    # Agent Arena 宇宙（meta.arena_agent_id 存在）：去统一系统仓位帽，0 违纪放行
    arena_state = {"uid": "arena_cat01", "initial_cash": 100000.0, "cash": 100000.0, "positions": {}, "meta": {"arena_agent_id": "cat01"}}
    disc_arena = audit_discipline(order, arena_state, env)
    assert "OVER_CAP" not in disc_arena["flag_codes"]
    assert "OVER_CONCENTRATED" not in disc_arena["flag_codes"]
    assert disc_arena["requires_cooldown"] is False
    assert disc_arena["is_compliant"] is True


def test_a3_intraday_replay_gate_lifts_yesterday_ice_red_on_rebound() -> None:
    class _StubMD:
        def __init__(self, up: int, down: int, lu: int, ld: int) -> None:
            self._today = {"up": up, "down": down, "limit_up": lu, "limit_down": ld}

        def get_breadth_880_replay(self, d8: str, hms: str, session_id: str = "default") -> dict[str, Any]:
            return {"today": dict(self._today)}

    prev_sent = {"trade_date": "20261120", "stage": "冰点", "zt_total": 18, "dt_total": 42}

    # 次日盘中 10:15 普涨反核（3300 涨 / 1600 跌，涨停 48 / 跌停 3）-> 红灯解除升为黄灯
    sent_rep, cap_rep, gate_rep = resolve_intraday_replay_gate(
        _StubMD(3300, 1600, 48, 3), "20261123", 1015, "空", prev_sent, 20.0, "red",
    )
    assert gate_rep == "yellow"
    assert float(cap_rep) >= 30.0
    assert sent_rep is not None and sent_rep["intraday_repair"] is True
    assert sent_rep["prev_close_stage"] == "冰点" and sent_rep["stage"] == "修复"

    # 若盘中继续冰点杀跌（900 涨 / 4100 跌）-> 维持红灯不松口
    _, _, gate_keep = resolve_intraday_replay_gate(
        _StubMD(900, 4100, 12, 55), "20261123", 1015, "空", prev_sent, 20.0, "red",
    )
    assert gate_keep == "red"


def test_a4_plan_stop_not_counted_as_sold_too_early_and_gap_slippage_isolated() -> None:
    execs = [
        {"exec_id": "e1", "order_id": "o1", "ts": "2026-11-20 10:00:00", "trade_date": "20261120", "ts_code": "300308.SZ", "name": "中际旭创", "side": "BUY", "qty": 200, "price": 66.0, "fee": 5.0, "stop_loss_1r": 61.0},
        {"exec_id": "e2", "order_id": "o2", "ts": "2026-11-24 09:31:00", "trade_date": "20261124", "ts_code": "300308.SZ", "name": "中际旭创", "side": "SELL", "qty": 200, "price": 59.6, "fee": 10.0},
    ]

    # 卖后 5 日大幅反弹到 75.5（+26.68%），但因属于按 1R 止损（61.0 -> 跳空成交 59.6）出局，绝不算“卖飞”
    def _bars_fn(code: str, s8: str, e8: str) -> list[dict[str, Any]]:
        return [
            {"trade_date": "20261120", "raw_high": 66.5, "raw_low": 65.0},
            {"trade_date": "20261124", "raw_high": 60.0, "raw_low": 59.2},
            {"trade_date": "20261125", "raw_high": 75.5, "raw_low": 60.5},
        ]

    rts = sim_analytics.build_round_trips(execs, [], price_series_fn=_bars_fn)
    assert len(rts) == 1
    rt = rts[0]
    assert rt["is_plan_stop"] is True
    assert rt["exit_kind"] == "plan_stop"
    assert rt["is_sold_too_early"] is False
    assert rt["post_exit_mfe_pct"] > 20.0
    assert rt["r_multiple"] < -1.2
    assert rt["gap_slippage_r"] is not None and rt["gap_slippage_r"] < -0.2

    state = {"uid": "tm_1", "name": "测试战役", "mode": "tm_campaign", "trade_date": "20261124", "initial_cash": 100000.0, "cash": 98705.0, "realized_pnl": rt["pnl"], "positions": {}, "equity_curve": []}
    summary = sim_analytics.compute_summary(state, execs, [], rts)
    assert summary["sold_too_early_count"] == 0
    assert summary["plan_stop_count"] == 1
    assert summary["gap_through_1r_count"] == 1
    assert summary["roundtrip_count"] == 1
    assert summary["fill_count"] == 2

    md_text = sim_analytics.generate_postmortem_markdown(state, summary, rts)
    assert "卖飞 `1` 笔" not in md_text
    assert "计划止损遭跳空/滑点穿透 `1` 笔" in md_text


def test_s5_seen_breakpoints_dedup_and_limit_up_price_message(tmp_path, monkeypatch) -> None:
    import datetime as _dt
    import sqlite3
    import pytest
    pytest.importorskip("pyarrow")
    from app.core import contract
    from app.plugins.sim import replay
    from app.plugins.sim.tests.test_replay import _TZ_SH, _build_replay_fixture
    from app.shared.ashare_matching import match_historical_bar

    monkeypatch.delitem(contract._HOOKS, "news.replay_delta", raising=False)  # noqa: SLF001

    # 1. 涨停封板拒单明确报出涨停价 X 元
    rej = match_historical_bar(
        "BUY", 100, order_type="market",
        bar={"is_spot": True, "sealed_up": True, "open": 5.65, "high": 5.65, "low": 5.65, "close": 5.65, "last": 5.65, "limit_up": 5.65, "limit_down": 4.63, "volume_shares": 900000},
        ts_code="000001.SZ", limit_up=5.65, limit_down=4.63,
    )
    assert rej["status"] == "REJECTED" and rej["code"] == "ONE_WORD_LIMIT_UP"
    assert "涨停价 5.65 元" in rej["reason"]

    # 2. 同一交易日内带秒级 source_ts（10:15:35）的快讯与异动断点只急停 1 次，seen_breakpoints 绝不重复死循环卡住 step_campaign
    ctx, store, md = _build_replay_fixture(tmp_path, monkeypatch)
    conn3 = sqlite3.connect(tmp_path / "news.db")
    ts_1015_35 = int(_dt.datetime(2025, 1, 22, 10, 15, 35, tzinfo=_TZ_SH).timestamp())
    conn3.execute("INSERT INTO news_raw VALUES ('n2','20250122',?, '10:15', '五粮液 10:15:35 秒级追单快讯', '000858')", (ts_1015_35,))
    conn3.commit()
    conn3.close()

    sess, _ = replay.start_campaign(store, md, start_date="20250122", campaign_days=2, watchlist=["000858.SZ"])
    uid = sess["session_id"]

    s1 = replay.step_campaign(store, md, session_id=uid, target_time="11:30:00")
    assert s1["breakpoint_hit"] is True and s1["session"]["as_of_time"] == "09:45:00"

    s2 = replay.step_campaign(store, md, session_id=uid, target_time="11:30:00")
    assert s2["breakpoint_hit"] is True and s2["session"]["as_of_time"] == "10:15:00"

    # 第三次 step 必须顺畅直达 11:30:00，绝不被 10:15:35 或已读 09:45/10:15 二次拦截！
    s3 = replay.step_campaign(store, md, session_id=uid, target_time="11:30:00")
    assert s3["breakpoint_hit"] is False
    assert s3["session"]["as_of_time"] == "11:30:00"
    st_saved = store.get_universe(uid)
    assert st_saved is not None
    assert 945 in st_saved["meta"]["replay"]["seen_breakpoints"]
    assert 1015 in st_saved["meta"]["replay"]["seen_breakpoints"]

    # 收盘揭晓推进至下一交易日后，seen_breakpoints 自动清空重置
    replay.step_campaign(store, md, session_id=uid, target_time="15:00:00")
    replay.reveal_campaign(store, md, session_id=uid)
    replay.next_day_campaign(store, md, session_id=uid)
    st_day2 = store.get_universe(uid)
    assert st_day2 is not None and st_day2["meta"]["replay"]["seen_breakpoints"] == []


def test_replay_0930_opening_snapshot_under_daily_time_veil(monkeypatch) -> None:
    """盲测清单 #1：09:30:00 当日 daily 被时间帷幕隐藏且首个 1m bar 为 09:31 时，仍应返回 09:30 真实开盘价而非昨收。"""
    from app.plugins.sim.market_data import SimMarketData

    md = SimMarketData(ctx=None)
    # 模拟时间帷幕：strict_before=True 返回昨收 582.05；strict_before=False 也因 <15:00 被帷幕屏蔽当日 daily
    monkeypatch.setattr(
        md,
        "get_daily_bars",
        lambda code, d8, **kw: [{"trade_date": "20261029", "open": 580.0, "high": 585.0, "low": 578.0, "close": 582.05, "raw_open": 580.0, "raw_high": 585.0, "raw_low": 578.0, "raw_close": 582.05, "volume": 100000.0, "amount": 58000000.0}],
    )
    monkeypatch.setattr(md, "get_auction_series", lambda *a, **kw: [])
    # 首个 1m bar 时间戳为 09:31，其 open=545.7 即为 09:30 开盘价（严禁泄露 09:31 的 close=542.0）
    monkeypatch.setattr(
        md.mem_cache,
        "get_1m_day",
        lambda sid, code, d8, **kw: ("1m_hist", 582.05, ((931, 545.7, 548.0, 541.0, 542.0, 1200.0, 65000000.0),)),
    )
    pack = md.get_bars_with_intraday_synthesis("300308.SZ", "20261030", "09:30:00", limit=5, adjust="raw")
    assert pack["prev_close"] == 582.05
    assert pack["last_price"] == 545.7
    assert pack["today_bar"] is not None and pack["today_bar"]["open"] == 545.7 and pack["today_bar"]["close"] == 545.7



