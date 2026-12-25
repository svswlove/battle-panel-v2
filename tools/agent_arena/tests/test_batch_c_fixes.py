"""Focused regression tests for Batch C (10 minor agent_arena/sim fixes)."""
from __future__ import annotations

import datetime as _dt
from unittest.mock import MagicMock

import pytest

from tools.agent_arena.panel_client import PanelClient, normalize_ts_code
from tools.agent_arena.profile_wait_ops import wait_until_market_time_op
from tools.agent_arena.sdk_templates import get_arena_manual_op
from tools.agent_arena.validators import ArenaValidationError, validate_place_order


def test_normalize_ts_code_rejects_bad_suffix() -> None:
    assert normalize_ts_code("600036.SH") == "600036.SH"
    assert normalize_ts_code("600036.XX") == ""
    assert normalize_ts_code("300750.US") == ""


def test_stock_brief_compact_reports_daily_limit_clamp() -> None:
    pc = PanelClient("http://127.0.0.1:8810")
    pc._get_optional = lambda path, params=None, use_cache=True, sim_session=None: (
        {"bars": [{"date": "20261222", "close": 10.0}]} if "kline/bars" in path else {"last": 10.0, "fresh": True}
    )
    res = pc.get_stock_brief("600036.SH", daily_limit=999, compact=True, include_news=False)
    assert res["daily_limit_requested"] == 999
    assert res["daily_limit_effective"] == 500
    assert res["daily_limit_clamped"] is True
    assert res["bars_truncated"] is True


def test_sector_leaders_empty_rank_note() -> None:
    pc = PanelClient("http://127.0.0.1:8810")
    pc._get_optional = lambda path, params=None, use_cache=True, sim_session=None: {}
    res = pc.get_sector_leaders(level="L1")
    assert "rank_note" in res and "L1" in res["rank_note"]


def test_limit_order_out_of_limit_rejected() -> None:
    with pytest.raises(ArenaValidationError) as exc:
        validate_place_order(
            ts_code="600036.SH",
            side="BUY",
            order_type="limit",
            price=50.0,
            qty=100,
            position_pct=None,
            thesis="龙头放量突破测试涨停边界拒单逻辑是否生效",
            stop_loss_1r=40.0,
            horizon="short",
            rejected_candidates=[],
            quote={"last": 45.0, "limit_up": 46.77, "limit_down": 38.27, "fresh": True},
        )
    assert exc.value.error_code == "PRICE_OUT_OF_LIMIT"


def test_wait_until_market_time_marks_already_passed() -> None:
    storage = MagicMock()
    storage.get_replay_campaign.return_value = None
    now_late = _dt.datetime(2026, 12, 22, 23, 6, 0, tzinfo=_dt.timezone(_dt.timedelta(hours=8)))
    res = wait_until_market_time_op(
        storage,
        MagicMock(),
        {"agent_id": "a1", "sim_uid": "u1", "session_epoch": 1, "active_replay_uid": ""},
        target_time="09:25",
        now_fn=lambda: now_late,
        sleep_fn=lambda _s: None,
    )
    assert res["already_passed"] is True
    assert res["waited_sec"] == 0.0
    assert "已过" in res["guidance"]


def test_manual_prefers_seat_skill_dir() -> None:
    res = get_arena_manual_op(
        {"agent_id": "a1", "name": "Cat", "skill_dir": "/custom/skills/my-cat"},
        topic="overview",
        mcp_port=8819,
    )
    assert res["skill_dir"] == "/custom/skills/my-cat"
