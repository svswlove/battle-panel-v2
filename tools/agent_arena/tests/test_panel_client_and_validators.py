# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_panel_client_and_validators.py · 缓存、时序升序、新鲜度守门与论据指纹单测。"""
from __future__ import annotations

import httpx
import pytest

from tools.agent_arena.auth import ArenaValidationError
from tools.agent_arena.panel_client import PanelClient, normalize_time_series, normalize_ts_code
from tools.agent_arena.validators import (
    ToolTraceRecorder,
    check_evidence_fingerprint,
    validate_place_order,
    validate_wake_rules,
)


def test_normalize_ts_code_and_ascending_time_series() -> None:
    assert normalize_ts_code("600519") == "600519.SH"
    assert normalize_ts_code("sz000001") == "000001.SZ"
    assert normalize_ts_code("830799") == "830799.BJ"

    # 故意喂入降序输入，必须归一化为升序 + 显式 time_label + latest
    desc_rows = [
        {"date": "2026-12-17", "close": 105.0},
        {"date": "2026-12-15", "close": 100.0},
        {"date": "2026-12-16", "close": 102.0},
    ]
    res = normalize_time_series(desc_rows)
    assert res["order"] == "ascending_old_to_new"
    assert [r["date"] for r in res["items"]] == ["2026-12-15", "2026-12-16", "2026-12-17"]
    assert all("time_label" in r for r in res["items"])
    assert res["latest"]["date"] == "2026-12-17"
    assert res["latest"]["close"] == 105.0


def test_panel_client_shared_ttl_cache_and_style_profile_scoping() -> None:
    hits: dict[str, int] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        hits[path] = hits.get(path, 0) + 1
        if path.startswith("/api/p/kline/bars/"):
            return httpx.Response(200, json={
                "code": "600519.SH",
                "bars": [
                    {"date": "20261217", "close": 1520.0},
                    {"date": "20261216", "close": 1510.0},
                ],
            })
        if path.startswith("/api/p/kline/quote5/"):
            return httpx.Response(200, json={
                "code": "600519.SH", "ok": True, "last": 1520.0, "pre_close": 1510.0,
                "change_pct": 0.66, "quote_time": "14:30:00", "asks": [{"price": 1520.1, "vol": 10}], "bids": [], "fresh": True,
            })
        if path.startswith("/api/f10_brief/"):
            return httpx.Response(200, json={"code": "600519.SH", "pe_ttm": 22.5, "pb_mrq": 8.1})
        if path.startswith("/api/p/kline/volume_profile/"):
            return httpx.Response(200, json={"code": "600519.SH", "asof": "2026-12-17", "total_v": 1000, "buckets": [1, 2]})
        if path == "/api/p/news/list":
            return httpx.Response(200, json={
                "ok": True,
                "rows": [
                    {"uid": "n2", "source_ts": 2000, "trade_date": "20261217", "time": "14:00", "title_show": "较新快讯"},
                    {"uid": "n1", "source_ts": 1000, "trade_date": "20261217", "time": "10:00", "title_show": "较早快讯"},
                ],
            })
        return httpx.Response(404, json={"detail": "not found"})

    client = PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=4.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )

    # balanced 默认 compact=True：CSV K 线且无 news
    bc = client.get_stock_brief("600519.SH", style_profile="balanced")
    assert bc["compact"] is True and bc["daily_bars"]["cols"] == "date,o,h,l,c,pct,vol"
    assert bc["daily_bars"]["rows"][0].startswith("20261216,")
    assert "news" not in bc

    # 全量模式：显式传 compact=False, include_news=True，调两次命中 4s 短缓存
    b1 = client.get_stock_brief("600519.SH", style_profile="balanced", compact=False, include_news=True)
    b2 = client.get_stock_brief("600519.SH", style_profile="balanced", compact=False, include_news=True)
    assert hits["/api/p/kline/bars/600519.SH"] == 1
    assert hits["/api/f10_brief/600519.SH"] == 1
    assert [x["date"] for x in b1["daily_bars"]["items"]] == ["20261216", "20261217"]
    assert b1["daily_bars"]["latest"]["close"] == 1520.0
    assert [x["uid"] for x in b1["news"]["items"]] == ["n1", "n2"]
    assert b1["quote"]["fresh"] is True
    assert "f10" in b2["sections_viewed"]

    # short_term 流派同样享有完整 F10 与长周期日线（不再按流派限制情报）
    b_st = client.get_stock_brief("600519.SH", daily_limit=200, style_profile="short_term", compact=False)
    assert b_st["f10"]["pe_ttm"] == 22.5
    assert "f10" in b_st["sections_viewed"]
    assert hits["/api/p/kline/bars/600519.SH"] == 2


def test_whitebox_order_validation_freshness_and_slippage() -> None:
    fresh_q = {"last": 100.0, "limit_up": 110.0, "limit_down": 90.0, "fresh": True}
    stale_q = {"last": 100.0, "limit_up": 110.0, "limit_down": 90.0, "fresh": False}
    rej = [{"ts_code": "000001.SZ", "reason": "板块强度偏弱且量能不足"}]

    # 1. 缺 stop_loss_1r 拒单
    with pytest.raises(ArenaValidationError) as e1:
        validate_place_order(
            ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=None,
            horizon="1-3d", qty=100, rejected_candidates=rej, quote=fresh_q,
        )
    assert e1.value.error_code == "missing_stop_loss_1r"

    # 2. S3-C 去机械化：买单默认选填 rejected_candidates（脚本/单标的信号免凑数）；显式开启 require_rejected_candidates=True 时仍强校验
    ok_no_rej = validate_place_order(
        ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=95.0,
        horizon="1-3d", qty=100, rejected_candidates=[], quote=fresh_q,
    )
    assert ok_no_rej["rejected_candidates"] == []

    with pytest.raises(ArenaValidationError) as e2:
        validate_place_order(
            ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=95.0,
            horizon="1-3d", qty=100, rejected_candidates=[], require_rejected_candidates=True, quote=fresh_q,
        )
    assert e2.value.error_code == "missing_rejected_candidates"

    # 3. 买单止损价 >= 现价拒单
    with pytest.raises(ArenaValidationError) as e3:
        validate_place_order(
            ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=101.0,
            horizon="1-3d", qty=100, price=100.0, rejected_candidates=rej, quote=fresh_q,
        )
    assert e3.value.error_code == "invalid_stop_loss_1r"

    # 4. fresh=False 强拒市价单 & 默认拒限价单；allow_stale_limit=True 放行并标警告
    with pytest.raises(ArenaValidationError) as e4:
        validate_place_order(
            ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=95.0,
            horizon="1-3d", qty=100, order_type="market", rejected_candidates=rej, quote=stale_q,
        )
    assert e4.value.error_code == "STALE_QUOTE_REJECTED"

    with pytest.raises(ArenaValidationError) as e5:
        validate_place_order(
            ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=95.0,
            horizon="1-3d", qty=100, order_type="limit", price=100.0, rejected_candidates=rej, quote=stale_q,
        )
    assert e5.value.error_code == "STALE_QUOTE_REJECTED"

    ok_stale = validate_place_order(
        ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=95.0,
        horizon="1-3d", qty=100, order_type="limit", price=100.0, rejected_candidates=rej,
        allow_stale_limit=True, quote=stale_q,
    )
    assert "STALE_QUOTE_WARNING" in ok_stale["warnings"]

    # 5. max_slippage_pct 保护：市价单自动转保护限价；显式超限价拒单
    prot = validate_place_order(
        ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=95.0,
        horizon="1-3d", qty=100, order_type="market", max_slippage_pct=1.0, rejected_candidates=rej, quote=fresh_q,
    )
    assert prot["order_type"] == "limit" and prot["price"] == 101.0

    with pytest.raises(ArenaValidationError) as e6:
        validate_place_order(
            ts_code="600519.SH", side="BUY", thesis="主线回踩缩量企稳介入", stop_loss_1r=95.0,
            horizon="1-3d", qty=100, order_type="limit", price=103.0, max_slippage_pct=1.0,
            rejected_candidates=rej, quote=fresh_q,
        )
    assert e6.value.error_code == "SLIPPAGE_EXCEEDED"


def test_evidence_fingerprint_catches_hallucination_and_allows_verified_claims() -> None:
    tracer = ToolTraceRecorder()
    # 未查 F10（仅查了 bars/quote5）却大谈 ROE 与市盈率 -> 标 HALLUCINATED_REASON
    tracer.record("cat_a", 1, tool="get_stock_brief", ts_codes=["600519.SH"], sections=["bars", "quote5"])
    audit_bad = check_evidence_fingerprint(
        thesis="该股 ROE 高达 30% 且 PE 处于低位，适合中线建仓",
        rejected_candidates=[{"ts_code": "000001.SZ", "reason": "走势偏弱"}],
        trace_records=tracer.snapshot("cat_a", 1),
        ts_code="600519.SH",
        side="BUY",
    )
    assert audit_bad["hallucinated"] is True
    assert "HALLUCINATED_REASON" in audit_bad["flags"]

    # 补查 F10 后同论据通过，无幻觉标记
    tracer.record("cat_a", 1, tool="get_stock_brief", ts_codes=["600519.SH"], sections=["bars", "quote5", "f10"])
    audit_ok = check_evidence_fingerprint(
        thesis="该股 ROE 高达 30% 且 PE 处于低位，适合中线建仓",
        rejected_candidates=[{"ts_code": "000001.SZ", "reason": "走势偏弱"}],
        trace_records=tracer.snapshot("cat_a", 1),
        ts_code="600519.SH",
        side="BUY",
    )
    assert audit_ok["hallucinated"] is False
    assert audit_ok["flags"] == []

    # 哨兵规则校验
    rules = validate_wake_rules([
        {"rule_id": "r1", "type": "price_above", "ts_code": "600519", "threshold": 1550.0},
        {"rule_id": "r2", "type": "schedule_time", "at": "14:40"},
    ])
    assert rules[0]["ts_code"] == "600519.SH"
    assert len(rules) == 2


def test_infer_quote_fresh_respects_quote5_stats_total_vol() -> None:
    from tools.agent_arena.panel_client import _infer_quote_fresh

    # 盘中平盘股（last == pre_close）但 stats.total_vol > 0 必须判 fresh，绝不能误杀拒单
    ok_flat, reason_flat = _infer_quote_fresh({
        "code": "600519.SH", "last": 100.0, "pre_close": 100.0,
        "quote_time": "10:15:00", "stats": {"total_vol": 15230, "now_vol": 120},
    })
    assert ok_flat is True and reason_flat == "live_or_cached_depth"

    # 昨收占位（last == pre_close 且 stats.total_vol == 0/None）才判 stale
    bad_ph, reason_ph = _infer_quote_fresh({
        "code": "600519.SH", "last": 100.0, "pre_close": 100.0,
        "quote_time": "09:30:00", "stats": {"total_vol": 0, "now_vol": 0},
    })
    assert bad_ph is False and reason_ph == "prev_close_placeholder"

