# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_perf_v12.py · Spec v1.2 Perf 专项回归单测。"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
import time
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from app.plugins.agent_arena.companion import _build_single_companion
from app.plugins.agent_arena.store import ArenaPluginStore
from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.hana_wake import deliver_bound_session_wake, drain_companion_queue
from tools.agent_arena.market_overview_ops import build_market_overview
from tools.agent_arena.panel_client import PanelClient, normalize_time_series
from tools.agent_arena.prompt_router import build_companion_wake_prompt, build_live_arena_ref_markdown
from tools.agent_arena.sdk_templates import build_python_sdk_code
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage, TZ_SH, now_sh, read_json_safe, today8
from tools.agent_arena.style_profiles import resolve_novice_qualified_fills
from tools.agent_arena.validators import ToolTraceRecorder, check_evidence_fingerprint, validate_wake_rules
from tools.agent_arena.wake_context_pack import (
    clear_in_flight,
    format_companion_stock_snapshot,
    format_daily_bars_compact,
    inspect_session_rollover,
    mark_cli_in_flight,
)
from tools.agent_arena.wake_loop import run_once


class _StubPanel:
    def __init__(self, stocks: dict[str, dict[str, Any]] | None = None, account: dict[str, Any] | None = None) -> None:
        self.stocks = stocks or {}
        self.account = account or {"universe": {"cash": 100000.0, "cond_orders": [], "pending_orders": []}, "positions_list": [], "summary": {"equity": 100000.0}}

    def get_market_overview(self, **kw: Any) -> dict[str, Any]:
        return {"ok": True, "compact": True, "latest": {"trade_date": "20261224", "amv_regime": "BULL", "emotion_score": 65, "emotion_stage": "修复", "panic_state": "CALM", "breadth": {"advance": 3100, "decline": 1900}}}

    def get_sector_leaders(self, **kw: Any) -> dict[str, Any]:
        return {"ok": True, "compact": True, "latest": {"mkt_state3": "偏暖进攻"}, "mainline_top": [{"code": "885728", "name": "人工智能", "grade": "S", "pct": 3.5, "leaders": [{"name": "中际旭创", "pct": 6.2}]}], "intraday_pct_top": []}

    def get_stock_brief(self, ts_code: str, **kw: Any) -> dict[str, Any]:
        return self.stocks.get(ts_code, {"quote": {"ts_code": ts_code, "last": 10.0, "change_pct": 1.0, "fresh": True}, "daily_bars": {"order": "asc", "cols": "date,o,h,l,c,pct,vol", "rows": []}})

    def get_universe_detail(self, sim_uid: str, **kw: Any) -> dict[str, Any]:
        return self.account

    def preview_order(self, sim_uid: str, payload: dict[str, Any], **kw: Any) -> dict[str, Any]:
        return {"ok": True, "quote": {"ts_code": payload["ts_code"], "last": 8.20, "limit_up": 9.02, "limit_down": 7.38, "fresh": True}}

    def place_order(self, sim_uid: str, payload: dict[str, Any], **kw: Any) -> dict[str, Any]:
        return {"ok": True, "status": "FILLED", "needs_confirm": False, "execution": {"order_id": "o1", "ts_code": payload["ts_code"], "side": payload["side"], "qty": payload.get("qty") or 100, "price": payload.get("price") or 8.20}, "order": {"order_id": "o1"}, "universe": self.account["universe"]}


def test_coalescing_three_hits_one_ap_and_one_shot_and_zero_query_order(tmp_path: Path) -> None:
    from tools.agent_arena.wake_context_pack import build_tiered_wake_packet
    storage = ArenaStorage(tmp_path / "arena")
    auth = AuthManager(storage)
    _, tok = auth.create_seat("sniper", "狙击猫", ap_daily_budget=8, wake_transport="inbox_only")
    tday = today8()
    storage.mutate_seat("sniper", lambda s: s.update({
        "status": "ONLINE", "session_epoch": 2, "ap_date": tday, "ap_used_today": 0,
        "bound_session": {"host": "hana", "agent_id": "xiaoqiao", "session_id": "sess_s1", "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True},
    }))
    storage.save_wake_rules("sniper", [
        {"rule_id": "w1", "type": "price_above", "ts_code": "600256.SH", "threshold": 8.0, "one_shot": True, "attach_codes": ["600028.SH"], "attach_sections": ["news"]},
        {"rule_id": "w2", "type": "price_above", "ts_code": "600519.SH", "threshold": 1500.0},
        {"rule_id": "w3", "type": "price_above", "ts_code": "300750.SZ", "threshold": 200.0},
    ])
    stocks = {
        "600256.SH": {"quote": {"ts_code": "600256.SH", "last": 8.20, "change_pct": 2.5, "high": 8.25, "low": 7.98, "limit_up": 8.80, "limit_down": 7.20, "fresh": True, "bids": [[8.19, 100]], "asks": [[8.20, 80]], "stats": {"vol_ratio": 2.1}}, "daily_bars": {"order": "asc", "cols": "date,o,h,l,c,pct,vol", "rows": ["20261223,7.90,8.10,7.85,8.00,1.20,100000"]}, "news": {"items": [{"title": "广汇能源公告增持"}]}},
        "600028.SH": {"quote": {"ts_code": "600028.SH", "last": 6.10, "change_pct": 1.1, "fresh": True}},
        "600519.SH": {"quote": {"ts_code": "600519.SH", "last": 1520.0, "change_pct": 1.5, "fresh": True}},
        "300750.SZ": {"quote": {"ts_code": "300750.SZ", "last": 210.0, "change_pct": 3.2, "fresh": True}},
    }
    panel = _StubPanel(stocks=stocks)
    sent: list[str] = []

    def _deliver(seat: dict[str, Any], prompt: str) -> dict[str, Any]:
        sent.append(prompt)
        return {"transport": "bound_session", "delivered": True, "session_id": "sess_s1"}

    now = now_sh().replace(hour=10, minute=5, second=0, microsecond=0)
    res = run_once(storage, panel, now=now, force=True, include_fixed_pulses=False, bound_deliver_fn=_deliver)
    assert len(res["hits"]) == 1
    assert res["hits"][0]["coalesced_count"] == 3
    assert set(res["hits"][0]["rule_ids"]) == {"w1", "w2", "w3"}
    assert len(sent) == 1
    assert storage.get_seat("sniper")["ap_used_today"] == 1
    assert "arena_client.py resume" not in sent[0]
    assert "≤ 60 字" in sent[0]
    assert "600028.SH" in sent[0] and "广汇能源公告增持" in sent[0]

    # one_shot 规则投递后自动禁用
    saved_rules = {r["rule_id"]: r for r in storage.load_wake_rules("sniper")["rules"]}
    assert saved_rules["w1"]["enabled"] is False
    assert saved_rules["w2"].get("enabled", True) is True

    # 第二次唤醒同一 session_id -> 提示禁重读本地 SKILL.md / references
    storage.save_wake_rules("sniper", [{"rule_id": "w4", "type": "price_above", "ts_code": "600519.SH", "threshold": 1500.0}])
    run_once(storage, panel, now=now + _dt.timedelta(minutes=5), force=True, include_fixed_pulses=False, bound_deliver_fn=_deliver)
    assert "本会话已加载盘中规约，严禁重读本地 SKILL.md / references 文件" in sent[1]

    # A 档（include_5d=False）不虚写 bars，且 A+B 合并保留 attach_codes 报价
    pkt_a = build_tiered_wake_packet(
        seat={"agent_id": "sniper", "name": "狙击猫", "session_epoch": 2, "ap_daily_budget": 8, "ap_used_today": 0},
        rules=[{"rule_id": "pulse_0925", "type": "schedule_time"}, {"rule_id": "w1", "type": "price_above", "ts_code": "600256.SH"}],
        summaries=["09:25 竞价", "600256.SH 突破"], target_snapshots=[{}, {"ts_code": "600256.SH"}],
        market_overview=panel.get_market_overview(), sector_doc=panel.get_sector_leaders(), acct_detail=panel.account,
        now_dt=now, stock_briefs={"600256.SH": stocks["600256.SH"]}, attach_quotes=["600028.SH 6.10(+1.10%)"], is_tier_a=True,
    )
    assert "bars" not in pkt_a["inline_pushed"]["600256.SH"]
    assert "600028.SH" in pkt_a["inline_pushed"] and "600028.SH" in pkt_a["wake_prompt"]

    # 0 查询直接 1 步 place_order 不被误判 HALLUCINATED_REASON；但编造未推的 F10 ROE 仍被抓
    svc = ArenaService(storage, auth, panel)
    ok_ord = svc.place_order(tok, session_epoch=2, ts_code="600256.SH", side="BUY", qty=100, price=8.20, stop_loss_1r=7.80, horizon="1-3d", thesis="突破颈线放量承接直接跟进")
    assert ok_ord["evidence_audit"]["hallucinated"] is False

    # 盲测态不豁免内联凭证
    audit_blind = check_evidence_fingerprint(thesis="直接买", rejected_candidates=[], trace_records=[], ts_code="600256.SH", side="BUY", inline_pushed=None)
    assert audit_blind["hallucinated"] is True

    # 未推 f10 却大谈 ROE -> 仍抓 HALLUCINATED_REASON
    audit_f10 = check_evidence_fingerprint(thesis="该股 ROE 高达 30% 低估买入", rejected_candidates=[], trace_records=[], ts_code="600256.SH", side="BUY", inline_pushed={"600256.SH": ["quote", "bars", "news"]})
    assert audit_f10["hallucinated"] is True


def test_in_flight_guard_cli_and_hana_cooldown(tmp_path: Path) -> None:
    clear_in_flight()
    sess_f = tmp_path / "cc_sess.jsonl"
    sess_f.write_text("{}\n", encoding="utf-8")
    seat_cc = {"agent_id": "cc_cat", "bound_session": {"host": "claude_code", "session_id": "cc_1", "session_path": str(sess_f), "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True}}

    fake_proc = MagicMock()
    fake_proc.poll.return_value = None  # 仍在运行
    mark_cli_in_flight(seat_cc, fake_proc)
    r_busy = deliver_bound_session_wake(seat_cc, "hello")
    assert r_busy["busy"] is True and r_busy["delivered"] is False and r_busy["reason"] == "cli_process_in_flight"

    # HANA 12s 冷却窗 & deletedAt 优先报 session_lost
    hana_home = tmp_path / "hana"
    hana_home.mkdir()
    (hana_home / "server-info.json").write_text(json.dumps({"port": 19999, "token": "tk"}), encoding="utf-8")
    seat_h = {"agent_id": "h_cat", "bound_session": {"host": "hana", "agent_id": "xiaoqiao", "session_id": "hs_1", "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True}}
    state = {"deleted": False}

    class _Resp:
        def __init__(self, code: int, data: Any) -> None: self.status_code, self._d = code, data
        def json(self) -> Any: return self._d

    def _req(method: str, url: str, **kw: Any) -> _Resp:
        if "/api/sessions" in url:
            return _Resp(200, [{"sessionId": "hs_1", "agentId": "xiaoqiao", "isStreaming": False, "deletedAt": "2026-12-24" if state["deleted"] else None}])
        return _Resp(200, {"ticket": "t1"})

    ws_calls: list[Any] = []
    r1 = deliver_bound_session_wake(seat_h, "msg1", hana_home=hana_home, http_request=_req, ws_sender=lambda p, pq, m: ws_calls.append(m))
    assert r1["delivered"] is True and len(ws_calls) == 1
    r2 = deliver_bound_session_wake(seat_h, "msg2", hana_home=hana_home, http_request=_req, ws_sender=lambda p, pq, m: ws_calls.append(m))
    assert r2["busy"] is True and r2["reason"] == "hana_ws_cooldown" and len(ws_calls) == 1
    state["deleted"] = True
    r3 = deliver_bound_session_wake(seat_h, "msg3", hana_home=hana_home, http_request=_req, ws_sender=lambda p, pq, m: ws_calls.append(m))
    assert r3["session_lost"] is True
    clear_in_flight()


def test_amv_async_non_blocking_refresh() -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(f"{req.method} {req.url.path}")
        if req.method == "POST" and req.url.path == "/api/amv_refresh":
            time.sleep(0.35)
            return httpx.Response(200, json={"ok": True})
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-12-23", "asof": "2026-12-23 14:50:00", "regime": {"state": "空"}, "position_cap": {"final_pct": 10, "note": "long note"}})
        if req.url.path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"asof": "20261224", "score": 35.0, "stage": "冰点", "is_live": True})
        return httpx.Response(200, json={"asof": "2026-12-24 09:35:00", "value": 25.0, "state": "正常"})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://async-test"))
    t0 = time.monotonic()
    ov = build_market_overview(pc, now_dt=_dt.datetime(2026, 12, 24, 9, 35, tzinfo=TZ_SH), normalize_series_fn=normalize_time_series)
    elapsed = time.monotonic() - t0
    assert elapsed < 0.25
    assert ov["compact"] is True and ov["amv_refreshing"] is True and ov["latest"]["amv_refreshing"] is True
    assert "position_cap_note" not in ov["latest"]
    time.sleep(0.45)
    assert "POST /api/amv_refresh" in calls


def test_csv_bars_sdk_compact_attach_validation_and_system1_hint(tmp_path: Path) -> None:
    csv_out = format_daily_bars_compact({"items": [
        {"date": "2026-12-18", "open": 7.92, "high": 8.15, "low": 7.88, "close": 8.10, "vol": 142300},
        {"date": "2026-12-19", "open": 8.08, "high": 8.09, "low": 7.95, "close": 7.99, "vol": 98100},
    ], "latest": {"date": "2026-12-19", "close": 7.99}})
    assert csv_out["order"] == "asc" and csv_out["cols"] == "date,o,h,l,c,pct,vol"
    assert csv_out["rows"][0].startswith("20261218,7.92,8.15,7.88,8.10,")
    assert csv_out["latest"]["close"] == 7.99 and csv_out["latest"]["pct"] == -1.36

    code = build_python_sdk_code({"agent_id": "cat"})
    assert 'separators=(",", ":")' in code and "--pretty" in code and "compact: bool = True" in code

    with pytest.raises(ArenaValidationError):
        validate_wake_rules([{"type": "price_above", "ts_code": "600256.SH", "threshold": 8.0, "attach_codes": ["1", "2", "3", "4"]}])
    with pytest.raises(ArenaValidationError):
        validate_wake_rules([{"type": "price_above", "ts_code": "600256.SH", "threshold": 8.0, "attach_sections": ["bad_sec"]}])

    # System 1/2 温和提醒
    storage = ArenaStorage(tmp_path / "arena")
    auth = AuthManager(storage)
    _, tok = auth.create_seat("sys_cat", "快慢猫")
    storage.mutate_seat("sys_cat", lambda s: s.update({"status": "ONLINE", "session_epoch": 1}))
    panel = _StubPanel(account={"universe": {"cash": 50000.0, "cond_orders": []}, "positions_list": [{"ts_code": "600256.SH", "qty": 1000, "available_qty": 1000}]})
    svc = ArenaService(storage, auth, panel)
    wr = svc.set_wake_rules(tok, session_epoch=1, rules=[{"rule_id": "sl_watch", "type": "price_below", "ts_code": "600256.SH", "threshold": 7.8}])
    assert any("manage_cond_order" in n for n in wr["style_notes"])
    assert "System 1" in build_live_arena_ref_markdown({"agent_id": "sys_cat"})


def test_companion_4line_rollover_and_novice_graduation_o1_cache(tmp_path: Path) -> None:
    snap = format_companion_stock_snapshot(
        {"quote": {"last": 8.20, "change_pct": 2.5, "high": 8.30, "low": 7.95, "bids": [[8.19, 50]], "asks": [[8.20, 60]], "stats": {"vol_ratio": 1.8}}, "daily_bars": {"rows": ["20261219,7.90,8.10,7.80,8.00,1.0,1000"]}, "f10": {"sector": "石油石化"}},
        sector_doc={"mainline_top": [{"name": "石油石化", "pct": 1.5}]}, holdings_line="持仓1只",
    )
    assert len(snap.splitlines()) == 4 and snap.startswith("现价 8.2 (+2.50%)")
    p_inline = build_companion_wake_prompt({"agent_id": "c1", "name": "C1"}, {"ts_code": "600256.SH", "stock_name": "广汇能源", "message": "咋看"}, quote_line=snap)
    assert "无需再次启动 arena_client.py 重复查该股" in p_inline

    big_sess = tmp_path / "big.jsonl"
    big_sess.write_bytes(b"x" * (390 * 1024))
    roll = inspect_session_rollover({"bound_session": {"session_path": str(big_sess)}})
    assert roll["needs_rollover"] is True and roll["threshold_kb"] == 384

    # 新手毕业 O(1) 短路：有 graduated_at 后不再调用 read_events
    storage = ArenaStorage(tmp_path / "arena")
    auth = AuthManager(storage)
    auth.create_seat("grad_cat", "毕业猫", onboarding_mode="novice")
    seat = storage.mutate_seat("grad_cat", lambda s: s.update({"graduated_at": "2026-12-24 10:00:00"}))
    spy_storage = MagicMock(wraps=storage)
    assert resolve_novice_qualified_fills(spy_storage, seat) == 0
    spy_storage.read_events.assert_not_called()

    # 面板侧 session_rollover 透出
    store = ArenaPluginStore(tmp_path / "arena")
    comp = _build_single_companion(None, store, {**seat, "ap": {"remaining": 8}, "bound_session": {"session_path": str(big_sess)}}, names={}, norm_cur="", cur_name="", hb=None, cur_dt=_dt.datetime(2026, 12, 24, 10, 0, tzinfo=TZ_SH), today_d8="20261224", sim_base_dir=None, clash={"has_clash": False})
    assert comp["session_rollover"]["needs_rollover"] is True
