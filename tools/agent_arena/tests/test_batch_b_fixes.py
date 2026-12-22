# -*- coding: utf-8 -*-
"""Batch B regression tests for the 5 major agent_arena/sim bugs."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.mcp_server import dispatch_tool_call
from tools.agent_arena.panel_client import PanelClient, _infer_quote_fresh
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage


def _make_client(handler: Any) -> PanelClient:
    return PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=0.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )


def test_market_overview_rejects_invalid_sections() -> None:
    cli = _make_client(lambda req: httpx.Response(200, json={}))
    with pytest.raises(ArenaValidationError) as exc:
        cli.get_market_overview(sections=["quote"])
    assert exc.value.error_code == "invalid_sections"
    assert "amv" in exc.value.details["valid_sections"]


def test_infer_quote_fresh_rejects_cached_or_stale_date() -> None:
    ok_c, r_c = _infer_quote_fresh({"last": 10.0, "quote_time": "14:55:00", "source": "cached_snapshot"})
    assert ok_c is False and r_c == "cached_or_stale_quote"
    ok_d, r_d = _infer_quote_fresh({"last": 10.0, "quote_time": "14:55:00", "asof": "2020-01-01"})
    assert ok_d is False and r_d == "stale_quote_date"
    ok_l, r_l = _infer_quote_fresh({"last": 10.0, "quote_time": "14:55:00", "is_live": False})
    assert ok_l is False and r_l == "quote_not_live"


def test_news_brief_rejects_invalid_ts_code() -> None:
    cli = _make_client(lambda req: httpx.Response(200, json={"ok": True, "rows": []}))
    with pytest.raises(ArenaValidationError) as exc:
        cli.get_news_brief(ts_code="XYZ")
    assert exc.value.error_code == "invalid_ts_code"


def test_missing_session_epoch_and_empty_position_sell_cond(tmp_path: Path) -> None:
    uni: dict[str, Any] = {"uid": "arena_bb", "name": "BB", "mode": "live_paper", "cash": 100000.0, "positions": {}, "cond_orders": []}

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/api/p/sim/universes":
            return httpx.Response(200, json={"ok": True, "universe": uni})
        if req.method == "GET" and p.startswith("/api/p/sim/universe/"):
            return httpx.Response(200, json={"ok": True, "universe": uni, "positions_list": [], "summary": {}})
        return httpx.Response(200, json={"ok": True, "cond_order": {"cond_id": "c1"}})

    storage = ArenaStorage(tmp_path / "arena")
    auth = AuthManager(storage)
    svc = ArenaService(storage, auth, _make_client(handler))
    _, tok = auth.create_seat("bb", "BB")
    svc.arena_checkin(tok)

    with pytest.raises(ArenaValidationError) as exc_co:
        svc.manage_cond_order(tok, action="add", ts_code="600036.SH", cond_type="stop_loss", side="SELL", trigger_price=40.0)
    assert exc_co.value.status_code == 400 and exc_co.value.error_code == "missing_session_epoch"
    assert exc_co.value.details.get("fix_hint")

    with pytest.raises(ArenaValidationError) as exc_po:
        dispatch_tool_call(svc, "place_order", tok, {"ts_code": "600036.SH", "side": "BUY", "thesis": "test thesis 1234", "stop_loss_1r": 30.0, "horizon": "1-3d", "qty": 100})
    assert exc_po.value.status_code == 400 and exc_po.value.error_code == "missing_session_epoch"
    assert exc_po.value.details.get("fix_hint")

    with pytest.raises(ArenaValidationError) as exc_pos:
        svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type="stop_loss", side="SELL", trigger_price=40.0)
    assert exc_pos.value.error_code == "no_sellable_position"

    uni["positions"]["600036.SH"] = {"qty": 100, "available_qty": 100}
    with pytest.raises(ArenaValidationError) as exc_qty:
        svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type="stop_loss", side="SELL", trigger_price=40.0, qty=200)
    assert exc_qty.value.error_code == "insufficient_sellable_qty"
