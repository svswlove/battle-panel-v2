# -*- coding: utf-8 -*-
"""Batch 2 回归测试：大盘 CLOSE 与 EOD 隔离、主线折叠与分歧标注、宽度指数盘口清洗、竞价快照、哨兵 fresh/除权守门与 5 日 CSV 口径。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.market_overview_ops import TZ_SH, build_market_overview, build_sector_leaders
from tools.agent_arena.panel_client import PanelClient, normalize_time_series
from tools.agent_arena.storage import ArenaStorage
from tools.agent_arena.validators import validate_wake_rules
from tools.agent_arena.wake_context_pack import build_tiered_wake_packet
from tools.agent_arena.wake_loop import evaluate_rule, run_once


def test_b1_p13_close_snapshot_preopen_and_eod_isolation() -> None:
    # 1. 盘中实时读 14:40 快照（当日 EOD 尚未写入，position_cap 为前一日 0%）：返回盘中值 position_cap_pct=0
    state: dict[str, Any] = {"eod_done": False}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/amv/summary":
            if not state["eod_done"]:
                return httpx.Response(200, json={
                    "trade_date": "2026-12-24", "asof": "2026-12-24 14:40:25", "phase": "AFTERNOON",
                    "amv_pct": -0.6474,
                    "regime": {"state": "空", "date": "2026-12-23", "pct": -3.12},
                    "position_cap": {"trade_date": "2026-12-23", "final_pct": 0},
                    "breadth": {"advance": 1450, "decline": 3620, "flat": 120},
                })
            return httpx.Response(200, json={
                "trade_date": "2026-12-24", "asof": "2026-12-24 14:40:25", "phase": "AFTERNOON",
                "amv_pct": -0.6474,
                "regime": {"state": "空", "date": "2026-12-24", "pct": -0.59, "generated_at": "2026-12-24 15:18:00"},
                "position_cap": {"trade_date": "2026-12-24", "final_pct": 20},
                "breadth": {"advance": 1450, "decline": 3620, "flat": 120},
            })
        if req.url.path == "/api/p/amv/all_a":
            return httpx.Response(200, json={"date": "2026-12-24", "up_count": 1520, "down_count": 3550})
        if req.url.path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"asof": "20261224", "score": 28.5, "stage": "弱修复", "is_live": False})
        if req.url.path == "/api/p/emotion/payload":
            return httpx.Response(200, json={
                "history": [
                    {"date": "2026-12-23", "zt_total": 35, "zt_ever": 50, "height": 5, "promotion_2b": 0.25},
                    {"date": "2026-12-24", "zt_total": 44, "zt_ever": 55, "height": 6, "promotion_2b": 0.32, "live_phase": "CLOSE"},
                ],
            })
        if req.url.path == "/api/panic":
            return httpx.Response(200, json={"asof": "2026-12-24 15:00:00", "value": 16.2, "state": "正常", "series": []})
        return httpx.Response(404, json={"detail": "not_found"})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    ov_intra = build_market_overview(pc, compact=True, now_dt=datetime(2026, 12, 24, 14, 41, 0, tzinfo=TZ_SH), normalize_series_fn=normalize_time_series)
    assert ov_intra["latest"]["phase"] == "AFTERNOON"
    assert ov_intra["latest"]["position_cap_pct"] == 0
    assert ov_intra["latest"]["position_cap_is_reference"] is True

    # 2. 盘后 21:00 与次日 09:00 盘前读取：均合成正式 CLOSE (15:00:00) 快照，且次日盘前 emotion_is_prev_close=True + 涨停梯队统计齐全
    state["eod_done"] = True
    pc._cache.clear()
    ov_2100 = build_market_overview(pc, compact=True, now_dt=datetime(2026, 12, 24, 21, 0, 0, tzinfo=TZ_SH), normalize_series_fn=normalize_time_series)
    lt_2100 = ov_2100["latest"]
    assert lt_2100["phase"] == "CLOSE"
    assert lt_2100["asof"] == "2026-12-24 15:00:00"
    assert lt_2100["amv_pct"] == -0.59
    assert lt_2100["eod"]["position_cap_pct"] == 20
    assert lt_2100["eod"]["position_cap_date"] == "2026-12-24"
    assert lt_2100["zt_count_prev_day"] == 35
    assert lt_2100["zb_rate_prev_day"] == 30.0
    assert lt_2100["max_lianban_prev_day"] == 5
    assert lt_2100["lianban_promotion_pct"] == 32.0

    pc._cache.clear()
    ov_next_pre = build_market_overview(pc, compact=True, now_dt=datetime(2026, 12, 25, 9, 0, 0, tzinfo=TZ_SH), normalize_series_fn=normalize_time_series)
    lt_pre = ov_next_pre["latest"]
    assert lt_pre["trade_date"] == "2026-12-24"
    assert lt_pre["phase"] == "CLOSE"
    assert lt_pre["asof"] == "2026-12-24 15:00:00"
    assert lt_pre["amv_pct"] == -0.59
    assert lt_pre["amv_stale"] is True
    assert lt_pre["emotion_is_prev_close"] is True
    assert lt_pre["zt_count_prev_day"] == 44
    assert lt_pre["zb_rate_prev_day"] == 20.0
    assert lt_pre["max_lianban_prev_day"] == 6


def test_p12_sector_mainline_dedup_and_divergence_labels() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/sector/mainline":
            return httpx.Response(200, json={
                "asof": "2026-12-25",
                "sectors": [
                    {"code": "885927.TI", "name": "CRO概念", "grade": "A", "pct": -3.02, "mainline_score": 82.0, "macro_theme_id": "MED_CRO", "macro_theme_name": "医药研发链", "leaders": [{"code6": "603259", "name": "药明康德", "pct": -2.8}, {"code6": "300759", "name": "康龙化成", "pct": -3.4}]},
                    {"code": "881175.TI", "name": "医疗服务", "grade": "A", "pct": -1.95, "mainline_score": 79.0, "macro_theme_id": "MED_CRO", "macro_theme_name": "医药研发链", "leaders": [{"code6": "603259", "name": "药明康德", "pct": -2.8}, {"code6": "300015", "name": "爱尔眼科", "pct": -1.1}]},
                    {"code": "884244.TI", "name": "医疗研发外包", "grade": "A", "pct": -2.67, "mainline_score": 77.0, "leaders": [{"code6": "603259", "name": "药明康德", "pct": -2.8}, {"code6": "300759", "name": "康龙化成", "pct": -3.4}]},
                    {"code": "885975.TI", "name": "电子身份证", "grade": "B", "pct": 2.15, "mainline_score": 71.0, "leaders": [{"code6": "300579", "name": "数字认证", "pct": 8.5}, {"code6": "002017", "name": "东信和平", "pct": 4.2}]},
                ],
            })
        if req.url.path == "/api/p/sector/rank":
            return httpx.Response(200, json={"date": "2026-12-25", "rows": []})
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-12-25", "regime": {"state": "震荡"}})
        return httpx.Response(404, json={"detail": "not_found"})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    sec_doc = build_sector_leaders(pc, top_n=5, compact=True, normalize_series_fn=normalize_time_series)
    ml_top = sec_doc["mainline_top"]
    assert len(ml_top) == 2
    assert ml_top[0]["code"] == "885927.TI"
    assert ml_top[0]["grade_basis"] == "multi_day_structure"
    assert ml_top[0]["intraday_divergence"] is True
    assert len(ml_top[0]["folded_siblings"]) == 2
    assert ml_top[1]["code"] == "885975.TI"

    pkt = build_tiered_wake_packet(
        seat={"agent_id": "cat_a", "name": "测试猫", "session_epoch": 3, "ap_daily_budget": 8, "ap_used_today": 0},
        rules=[{"rule_id": "pulse_0900", "type": "schedule_time", "at": "09:00"}],
        summaries=["定时脉冲 09:00 到达"],
        target_snapshots=[{}],
        market_overview={"latest": {"trade_date": "2026-12-24", "asof": "2026-12-24 15:00:00", "amv_regime": "空", "emotion_score": 28, "emotion_stage": "弱修复", "emotion_is_prev_close": True, "amv_stale": True, "zt_count_prev_day": 44, "max_lianban_prev_day": 6, "breadth": {"advance": 1520, "decline": 3550}}},
        sector_doc=sec_doc,
        acct_detail={"universe": {"cash": 500000.0}, "positions_list": [], "summary": {"equity": 500000.0}},
        now_dt=datetime(2026, 12, 25, 9, 0, 5, tzinfo=TZ_SH),
        is_tier_a=True,
    )
    wp = pkt["wake_prompt"]
    assert "评级A(多日趋势·今日分歧)|今日-3.02%" in wp
    assert "(同链:医疗服务,医疗研发外包)" in wp
    assert "(昨收)" in wp
    assert "昨涨停=44/最高6板" in wp


def test_p21_breadth_index_quote_and_p32_bars_truncated_and_p05_csv_format() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/kline/bars/880005.SH":
            return httpx.Response(200, json={"bars": [{"date": "2026-12-25", "open": 1800, "high": 5100, "low": 120, "close": 735, "volume": 1000}]})
        if req.url.path == "/api/p/kline/quote5/880005.SH":
            return httpx.Response(200, json={
                "last": 735.0, "pre_close": 2793.0, "change_pct": -73.684, "high": 5585.0, "low": 62.0,
                "limit_up": 3237.3, "limit_down": 2648.7, "quote_time": "15:30:10", "asof": "2026-12-25 22:50:58",
                "asks": [{"price": 735.0, "vol": 1822}], "bids": [{"price": 735.0, "vol": 584}],
                "stats": {"now_vol": 13840, "vol_ratio": 97.668},
                "ticks": [{"t": "15:00", "p": 735.0, "v": 0, "n": 4788000}],
            })
        if req.url.path == "/api/p/kline/bars/600256.SH":
            bars = [
                {"date": f"2026-12-{15 + i:02d}", "open": 8.0, "high": 8.2, "low": 7.9, "close": 8.1, "pct": 1.2, "volume": 250000.0}
                for i in range(10)
            ]
            bars.append({"date": "2026-12-25", "open": 8.05, "high": 8.12, "low": 8.01, "close": 8.08, "pct": -0.7, "volume": 50000.0})
            return httpx.Response(200, json={"vol_unit": "shares", "bars": bars[-10:]})
        if req.url.path == "/api/p/kline/quote5/600256.SH":
            return httpx.Response(200, json={"last": None, "pre_close": 8.14, "fresh": False, "freshness_reason": "preopen", "stats": {"total_vol": 320}})
        return httpx.Response(404, json={"detail": "not_found"})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    b880005 = pc.get_stock_brief("880005.SH", sections=["quote", "bars"], now_dt=datetime(2026, 12, 25, 22, 51, 0, tzinfo=TZ_SH))
    assert b880005["quote_kind"] == "breadth_index"
    q = b880005["quote"]
    assert q["change_pct"] is None and q["pre_close"] is None
    assert q["limit_up"] is None and q["limit_down"] is None
    assert q["bids"] == [] and q["asks"] == [] and q["stats"] == {}
    assert q["asof"] == "2026-12-25 15:00:00"
    assert q["breadth"]["up"] == 735 and q["breadth"]["down"] == 4788 and q["breadth"]["flat"] == 62

    sb = pc.get_stock_brief("600256.SH", daily_limit=30, compact=True, now_dt=datetime(2026, 12, 25, 9, 25, 10, tzinfo=TZ_SH))
    assert sb["bars_truncated"] is False
    assert sb["daily_bars"]["bars_truncated"] is False
    sb_trunc = pc.get_stock_brief("600256.SH", daily_limit=600, compact=True, now_dt=datetime(2026, 12, 25, 9, 25, 10, tzinfo=TZ_SH))
    assert sb_trunc["bars_truncated"] is True
    assert sb_trunc["daily_bars"]["bars_truncated"] is True

    pkt = build_tiered_wake_packet(
        seat={"agent_id": "cat_b", "name": "小乔", "session_epoch": 5, "ap_daily_budget": 8, "ap_used_today": 1},
        rules=[{"rule_id": "r1", "type": "auction_price_below", "ts_code": "600256.SH", "threshold": 8.10}],
        summaries=["600256.SH 竞价监控"],
        target_snapshots=[{"ts_code": "600256.SH", "last": 8.05}],
        market_overview={"latest": {"amv_regime": "震荡", "emotion_score": 40}},
        sector_doc={},
        acct_detail={"universe": {"cash": 300000.0}, "positions_list": []},
        stock_briefs={"600256.SH": sb, "880005.SH": b880005},
        now_dt=datetime(2026, 12, 25, 10, 15, 0, tzinfo=TZ_SH),
        is_tier_a=False,
    )
    wp = pkt["wake_prompt"]
    assert "今日未开盘/竞价中(价=None, pre_close=8.14, 已成交=320手)" in wp
    assert "v手):" in wp
    assert "qfq_base=20261224," in wp
    assert "20261225," not in wp  # 盘中未收盘当日日 K 已剔除
    assert ",2500" in wp  # 250000 股 -> 2500 手


def test_p02_wake_fresh_guard_auction_rules_and_ex_dividend_protection(tmp_path: Path) -> None:
    cleaned = validate_wake_rules([
        {"rule_id": "auc_dn", "type": "auction_price_below", "ts_code": "600256.SH", "threshold": 8.05, "adjust_for_corp_action": True},
    ])
    assert cleaned[0]["type"] == "auction_price_below"
    assert cleaned[0]["adjust_for_corp_action"] is True

    # 1. fresh=False 时 price_below / price_above 严禁拿昨收 latest.last 误触
    stale_brief = {"quote": {"last": None, "fresh": False, "bids": [{"price": 8.02, "vol": 100}], "asks": [{"price": 8.02, "vol": 100}], "pre_close": 8.14}, "latest": {"last": 7.95}}
    hit_stale, _, _ = evaluate_rule(
        {"rule_id": "p_dn", "type": "price_below", "ts_code": "600256.SH", "threshold": 8.10, "enabled": True},
        now_dt=datetime(2026, 12, 25, 9, 20, 0, tzinfo=TZ_SH),
        stock_brief=stale_brief,
    )
    assert hit_stale is False

    # 2. 竞价专用规则在 09:20 可凭虚拟撮合价触发，在 09:35 盘中不触发
    hit_auc, sum_auc, snap_auc = evaluate_rule(
        cleaned[0],
        now_dt=datetime(2026, 12, 25, 9, 20, 0, tzinfo=TZ_SH),
        stock_brief=stale_brief,
    )
    assert hit_auc is True
    assert snap_auc["last"] == 8.02
    assert "8.02" in sum_auc
    hit_auc_late, _, _ = evaluate_rule(
        cleaned[0],
        now_dt=datetime(2026, 12, 25, 9, 35, 0, tzinfo=TZ_SH),
        stock_brief=stale_brief,
    )
    assert hit_auc_late is False

    # 3. 除权跳空防误触：昨未复权收盘 8.35 -> 今日除权 pre_close 8.14，旧阈值 8.18 (>8.14)，折算阈值 ~7.974；现价 8.12 未破折算位 -> 免扣 AP 且仅提醒一次
    st = ArenaStorage(base_dir=tmp_path)
    auth = AuthManager(st)
    seat_info, _ = auth.create_seat("cat_xq", "小乔", ap_daily_budget=8, wake_transport="inbox_only")
    aid = seat_info["agent_id"]
    st.mutate_seat(aid, lambda s: s.update({"status": "ONLINE", "session_epoch": 1, "ap_date": "20261225", "ap_used_today": 0}))
    st.save_wake_rules(aid, [{"rule_id": "r_exdiv", "type": "price_below", "ts_code": "600256.SH", "threshold": 8.18, "cooldown_min": 5, "enabled": True}])

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/kline/bars/600256.SH":
            adj = req.url.params.get("adjust", "qfq")
            c24 = 8.35 if adj == "raw" else 8.14
            return httpx.Response(200, json={"bars": [{"date": "2026-12-24", "open": c24, "high": c24, "low": c24, "close": c24, "volume": 10000}]})
        if req.url.path == "/api/p/kline/quote5/600256.SH":
            return httpx.Response(200, json={"last": 8.12, "pre_close": 8.14, "change_pct": -0.25, "fresh": True, "quote_time": "09:31:05", "asof": "2026-12-25"})
        if req.url.path.startswith("/api/sim/universe/"):
            return httpx.Response(200, json={"universe": {"cash": 300000.0}, "positions_list": [], "summary": {"equity": 300000.0}})
        return httpx.Response(200, json={})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    r1 = run_once(st, pc, now=datetime(2026, 12, 25, 9, 31, 10, tzinfo=TZ_SH), force=True, include_fixed_pulses=False)
    assert len(r1["hits"]) == 1
    assert r1["hits"][0]["ap_exempt"] is True
    assert "corporate_action_suspected" in r1["hits"][0]["summary"]
    assert st.get_seat(aid)["ap_used_today"] == 0

    # 10 分钟后再次轮询：当日已发过除权保护提示，不再重复刷屏
    r2 = run_once(st, pc, now=datetime(2026, 12, 25, 9, 45, 10, tzinfo=TZ_SH), force=True, include_fixed_pulses=False)
    assert r2["hits"] == []


def test_p21_get_auction_snapshot_and_replay_anti_lookahead() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/kline/intraday/000573.SZ":
            sim_t = req.headers.get("X-Sim-Time", "09:25:59")
            pts = [
                {"t": "09:19:50", "price": 5.10, "matched": 1200, "unmatched": 300, "un_dir": 1},
                {"t": "09:24:50", "price": 5.05, "matched": 2000, "unmatched": 450, "un_dir": -1},
                {"t": "09:25:00", "price": 5.04, "matched": 3500, "unmatched": 0, "un_dir": 0},
            ]
            return httpx.Response(200, json={"pre_close": 5.00, "auction": [p for p in pts if p["t"] <= sim_t]})
        if req.url.path == "/api/p/kline/bars/000573.SZ":
            return httpx.Response(200, json={"bars": [{"date": "2026-12-23", "close": 5.00}, {"date": "2026-12-24", "close": 5.20}]})
        if req.url.path == "/api/f10_brief/000573.SZ":
            return httpx.Response(200, json={"free_float_shares": 350000000})
        return httpx.Response(200, json={})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    # 回放未来日期拦截
    with pytest.raises(ArenaValidationError) as exc:
        pc.get_auction_snapshot(["000573.SZ"], date="2026-12-25", sim_session="rep_1", sim_date="20261224", sim_time="09:20:00")
    assert exc.value.error_code == "future_date_forbidden"

    # 回放 09:20 仅能看到 09:19:50 虚拟撮合，绝不剧透 09:25 开盘定格价 5.04
    res_920 = pc.get_auction_snapshot(["000573.SZ"], sim_session="rep_1", sim_date="20261224", sim_time="09:20:00")
    it_920 = res_920["items"][0]
    assert it_920["stage"] == "CALL_AUCTION"
    assert it_920["auction_price"] == 5.10
    assert it_920["unmatched_signed_lots"] == 300.0

    # 回放推进到 09:25 后可读定格价 5.04 与竞价换手率
    res_925 = pc.get_auction_snapshot(["000573.SZ"], sim_session="rep_1", sim_date="20261224", sim_time="09:25:00")
    it_925 = res_925["items"][0]
    assert it_925["stage"] == "AUCTION_SETTLED"
    assert it_925["auction_price"] == 5.04
    assert it_925["auction_open_pct"] == 0.8
    assert it_925["auction_vol_lots"] == 3500.0
    assert it_925["turnover_float_pct"] == 0.1
    assert it_925["tail_tick_dir"] == -1


def test_volume_spike_rejects_stale_quote_with_cached_last() -> None:
    from tools.agent_arena.auction_ops import evaluate_stock_wake_rule

    stale_brief = {
        "quote": {"fresh": False, "last": 10.50, "change_pct": 2.0, "quote_time": "14:55:00"},
        "latest": {"quote_time": "14:55:00"},
    }
    hit, _, _ = evaluate_stock_wake_rule(
        {"rule_id": "r_vs", "type": "volume_spike", "ts_code": "600256.SH", "threshold": 1.5},
        ts="600256.SH",
        rtype="volume_spike",
        thr=1.5,
        now_dt=datetime(2026, 12, 25, 14, 56, 0, tzinfo=TZ_SH),
        stock_brief=stale_brief,
        vol_ratio_fn=lambda _: 2.5,
    )
    assert hit is False

    fresh_brief = {
        "quote": {"fresh": True, "last": 10.50, "change_pct": 2.0, "quote_time": "14:56:00"},
        "latest": {"quote_time": "14:56:00"},
    }
    hit_ok, msg_ok, _ = evaluate_stock_wake_rule(
        {"rule_id": "r_vs", "type": "volume_spike", "ts_code": "600256.SH", "threshold": 1.5},
        ts="600256.SH",
        rtype="volume_spike",
        thr=1.5,
        now_dt=datetime(2026, 12, 25, 14, 56, 5, tzinfo=TZ_SH),
        stock_brief=fresh_brief,
        vol_ratio_fn=lambda _: 2.5,
    )
    assert hit_ok is True
    assert "2.50x" in msg_ok
