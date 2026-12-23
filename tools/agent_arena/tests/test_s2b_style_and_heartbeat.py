# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_s2b_style_and_heartbeat.py · 流派真生效、越红灯/撤止损审计记录与哨兵心跳持久化单测。"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.service import ArenaService, RESUME_TOKEN_BUDGET
from tools.agent_arena.storage import ArenaStorage, TZ_SH
from tools.agent_arena.wake_loop import run_loop, run_once


def _mock_panel_for_style() -> tuple[PanelClient, dict[str, Any]]:
    st: dict[str, Any] = {
        "universes": {},
        "bars_limits_seen": [],
        "news_limits_seen": [],
        "cond_seq": 0,
        "force_needs_confirm": False,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-12-17", "asof": "2026-12-17 10:30:00", "regime": {"state": "进攻"}, "position_cap": {"final_pct": 80}})
        if path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"ok": True, "asof": "20261217", "score": 65.0, "stage": "修复"})
        if path == "/api/panic":
            return httpx.Response(200, json={"ok": True, "asof": "2026-12-17 10:30:00", "value": 40.0, "state": "常态", "series": [{"date": "20261217", "value": 40.0}]})
        if path == "/api/p/sector/mainline":
            sectors = [{"code": f"88{i:04d}.TI", "name": f"板块{i}", "grade": "A", "mainline_score": 80 - i} for i in range(25)]
            return httpx.Response(200, json={"asof": "2026-12-17", "sectors": sectors})
        if path == "/api/p/sector/rank":
            rows = [{"code": f"88{i:04d}.TI", "name": f"板块{i}", "rank": i + 1} for i in range(25)]
            return httpx.Response(200, json={"date": "2026-12-17", "rows": rows})
        if path.startswith("/api/p/kline/bars/"):
            lim = int(request.url.params.get("limit") or 30)
            st["bars_limits_seen"].append(lim)
            bars = [{"date": f"202611{10 + (i % 20):02d}", "close": 10.0 + i * 0.01} for i in range(lim)]
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "bars": bars})
        if path.startswith("/api/p/kline/quote5/"):
            ticks = [{"time": f"10:{i:02d}:00", "price": 10.0} for i in range(30)]
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "ok": True, "last": 10.0, "pre_close": 9.8, "change_pct": 2.04, "limit_up": 10.78, "limit_down": 8.82, "quote_time": "10:15:00", "asks": [{"price": 10.01, "vol": 100}], "bids": [{"price": 9.99, "vol": 100}], "ticks": ticks, "fresh": True})
        if path.startswith("/api/f10_brief/"):
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "pe_ttm": 18.0, "pb_mrq": 2.1})
        if path.startswith("/api/p/kline/volume_profile/"):
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "asof": "2026-12-17", "total_v": 1000, "buckets": [1, 2]})
        if path in ("/api/p/news/list", "/api/p/news/latest"):
            lim = int(request.url.params.get("limit") or 15)
            st["news_limits_seen"].append(lim)
            return httpx.Response(200, json={"ok": True, "rows": [{"uid": f"n{i}", "source_ts": 100 + i, "trade_date": "20261217", "time": "10:00", "title_show": f"快讯{i}"} for i in range(lim)]})
        if method == "POST" and path == "/api/p/sim/universes":
            uid = body["uid"]
            st["universes"][uid] = {"uid": uid, "name": body.get("name"), "mode": "live_paper", "cash": 100000.0, "frozen_cash": 0.0, "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": []}
            return httpx.Response(200, json={"ok": True, "universe": st["universes"][uid]})
        if method == "GET" and path.startswith("/api/p/sim/universe/"):
            uid = path.split("/api/p/sim/universe/", 1)[1]
            uni = st["universes"].get(uid)
            if uni is None:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={"ok": True, "universe": uni, "positions_list": [], "summary": {"equity": 100000.0}})
        if method == "POST" and path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": body.get("ts_code"), "last": 10.0, "limit_up": 10.78, "limit_down": 8.82, "fresh": True}})
        if method == "POST" and path.startswith("/api/p/sim/universe/") and path.endswith("/order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/order", 1)[0]
            uni = st["universes"][uid]
            if st["force_needs_confirm"] and not body.get("force_override"):
                return httpx.Response(200, json={"ok": False, "needs_confirm": True, "discipline": {"requires_cooldown": True, "flag_codes": ["RED_GATE"]}, "message": "红灯拦单"})
            qty = int(body.get("qty") or 1000)
            px = float(body.get("price") or 10.0)
            ts = body["ts_code"]
            if body.get("side") == "BUY":
                uni["positions"][ts] = {"ts_code": ts, "qty": qty, "available_qty": 0, "avg_cost": px, "last_price": px}
                uni["cash"] = round(uni["cash"] - qty * px, 2)
            disc = {"requires_cooldown": bool(st["force_needs_confirm"]), "flag_codes": ["RED_GATE"] if st["force_needs_confirm"] else []}
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "needs_confirm": False, "discipline": disc, "execution": {"ts_code": ts, "side": body["side"], "qty": qty, "price": px}, "order": {"order_id": "ord_1"}, "universe": uni})
        if method == "POST" and path.endswith("/cond_order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/cond_order", 1)[0]
            st["cond_seq"] += 1
            cid = f"cond_{st['cond_seq']}"
            rec = {"cond_id": cid, "ts_code": body["ts_code"], "type": body["type"], "status": "ACTIVE", "trigger_price": body.get("trigger_price")}
            st["universes"][uid]["cond_orders"].append(rec)
            return httpx.Response(200, json={"ok": True, "cond_order": rec})
        if method == "POST" and "/cond_order/" in path and path.endswith("/cancel"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/cond_order/", 1)[0]
            cid = path.split("/cond_order/", 1)[1].split("/cancel", 1)[0]
            uni = st["universes"][uid]
            for c in uni["cond_orders"]:
                if c["cond_id"] == cid:
                    c["status"] = "CANCELLED"
            return httpx.Response(200, json={"ok": True, "cond_id": cid, "status": "CANCELLED", "universe": uni})
        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    return PanelClient(base_url="http://127.0.0.1:8810", cache_ttl_s=0.0, http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler))), st


def test_open_data_access_soft_style_reference_and_flexible_wake_rules(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _mock_panel_for_style()
    svc = ArenaService(storage, auth, panel)

    _, tok_st = auth.create_seat("st_cat", "游资猫", style_profile="short_term")
    _, tok_val = auth.create_seat("val_cat", "价值龟", style_profile="value")

    ck_st = svc.arena_checkin(tok_st)
    ck_val = svc.arena_checkin(tok_val)
    assert ck_st["style_rules"]["data_access"] == "unrestricted"
    assert ck_val["style_rules"]["data_access"] == "unrestricted"
    assert ck_st["style_rules"]["hard_style_blocks"] is False
    assert ck_st["style_rules"]["f10_enabled"] is True
    assert ck_st["style_rules"]["max_daily_bars"] == 500
    assert ck_val["style_rules"]["ticks_limit"] == 50
    assert ck_st["style_rules"]["max_single_position_pct"] == 25.0
    assert ck_val["style_rules"]["max_single_position_pct"] == 35.0

    # 1. 全流派数据全量开放：short_term / value 都可拿长周期 200 根日线、完整 F10、逐笔、板块与快讯
    b_st = svc.get_stock_brief(tok_st, ts_code="000001.SZ", daily_limit=200, compact=False)
    assert b_st["f10"]["pe_ttm"] == 18.0
    assert len(b_st["quote"]["ticks"]) == 30
    assert mock["bars_limits_seen"][-1] == 200

    b_val = svc.get_stock_brief(tok_val, ts_code="000001.SZ", daily_limit=200, compact=False)
    assert b_val["f10"]["pe_ttm"] == 18.0
    assert len(b_val["quote"]["ticks"]) == 30
    assert mock["bars_limits_seen"][-1] == 200

    sec_st = svc.get_sector_leaders(tok_st, top_n=25)
    assert len(sec_st["mainline_top"]) == 25
    news_val = svc.get_news_brief(tok_val, limit=30)
    assert news_val["news"]["count"] == 30

    # 2. 未自报 risk_contract 时彻底去除预设模板警告（零 STYLE_REF 思想钢印，自由演化仓位风格）
    rej = [{"ts_code": "600519.SH", "reason": "估值过高暂缓介入"}]
    ok_st = svc.place_order(
        tok_st, session_epoch=1, ts_code="000001.SZ", side="BUY", position_pct=0.28, price=10.0,
        stop_loss_1r=9.5, horizon="1-3d", thesis="短线放量突破前高且自主动态重仓出击", rejected_candidates=rej,
    )
    assert ok_st["ok"] is True
    ev_last = storage.read_events("st_cat", event_type="ORDER_SUBMIT")[-1]
    assert not any(w.startswith("STYLE_REF_") for w in ev_last["payload"]["warnings"])

    ok_val = svc.place_order(
        tok_val, session_epoch=1, ts_code="000001.SZ", side="BUY", position_pct=0.28, price=10.0,
        stop_loss_1r=9.2, horizon="10-20d", thesis="PE 处于低位且股息率较高适合波段配置", rejected_candidates=rej,
    )
    assert ok_val["ok"] is True

    # 3. 真实 sim 红灯 force_override=True 仍写入 PLAN_BREACH；撤保护条件单仍写入 PLAN_BREACH(cond_stop_cancelled)
    mock["force_needs_confirm"] = True
    ov_st = svc.place_order(
        tok_st, session_epoch=1, ts_code="000001.SZ", side="BUY", qty=2800, price=10.0,
        stop_loss_1r=9.5, horizon="1-3d", thesis="确认板块回流强行重仓出击", rejected_candidates=rej,
        force_override=True, override_reason="主线龙头二波强确认",
    )
    assert ov_st["ok"] is True
    mock["universes"]["arena_st_cat"]["positions"]["000001.SZ"] = {"qty": 2800, "available_qty": 2800}
    co = svc.manage_cond_order(tok_st, action="add", session_epoch=1, ts_code="000001.SZ", cond_type="stop_loss", trigger_price=9.5, qty=2800)
    svc.manage_cond_order(tok_st, action="cancel", session_epoch=1, cond_id=co["cond_order"]["cond_id"])

    breaches = storage.read_events("st_cat", event_type="PLAN_BREACH")
    b_types = [b["payload"]["breach_type"] for b in breaches]
    assert "force_override" in b_types
    assert "cond_stop_cancelled" in b_types

    # 4. 全部盯盘规则自由编排：value 也可自设 volume_spike；显式 cooldown_min=5 原样保留；未填时按流派默认补全
    wr_val = svc.set_wake_rules(
        tok_val,
        session_epoch=1,
        rules=[
            {"rule_id": "v_vol", "type": "volume_spike", "ts_code": "000001.SZ", "threshold": 2.5, "cooldown_min": 5},
            {"rule_id": "v_def", "type": "price_below", "ts_code": "000001.SZ", "threshold": 9.3},
        ],
    )
    assert wr_val["rules"][0]["cooldown_min"] == 5
    assert wr_val["rules"][1]["cooldown_min"] == 30

    wr_st = svc.set_wake_rules(tok_st, session_epoch=1, rules=[{"rule_id": "s1", "type": "volume_spike", "ts_code": "000001.SZ", "threshold": 2.5}])
    assert wr_st["rules"][0]["cooldown_min"] == 3

    # arena_resume 含 style_rules 且严控 <= 1500 tokens
    res = svc.arena_resume(tok_val)
    assert res["style_rules"]["style_profile"] == "value"
    assert res["style_rules"]["data_access"] == "unrestricted"
    assert res["token_estimate"] <= RESUME_TOKEN_BUDGET


def test_wake_loop_style_pulses_and_heartbeat_persistence(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, _ = _mock_panel_for_style()

    _, _ = auth.create_seat("st_cat", "游资猫", style_profile="short_term")
    _, _ = auth.create_seat("val_cat", "价值龟", style_profile="value")
    for aid in ("st_cat", "val_cat"):
        storage.mutate_seat(aid, lambda s: s.update({"status": "ONLINE", "session_epoch": 1, "ap_date": "20261217", "ap_used_today": 0}))

    # 14:41 时：同 Tick 合并投递，每席 1 封合并唤醒包含 4 段脉冲
    t_1441 = _dt.datetime(2026, 12, 17, 14, 41, tzinfo=TZ_SH)
    r1 = run_once(storage, panel, now=t_1441, include_fixed_pulses=True, mode="loop", interval_s=15.0)
    st_hit = [h for h in r1["hits"] if h["agent_id"] == "st_cat"]
    val_hit = [h for h in r1["hits"] if h["agent_id"] == "val_cat"]
    expected_pulses = {"pulse_0900", "pulse_0925", "pulse_1230", "pulse_1440"}
    assert len(st_hit) == 1 and set(st_hit[0]["rule_ids"]) == expected_pulses
    assert len(val_hit) == 1 and set(val_hit[0]["rule_ids"]) == expected_pulses

    hb_path = storage.base_dir / "wake_heartbeat.json"
    assert hb_path.is_file()
    hb = json.loads(hb_path.read_text(encoding="utf-8"))
    assert hb["status"] == "RUNNING"
    assert hb["cycle_count"] == 1
    assert hb["total_hits_today"] == 2
    assert hb["per_agent"]["st_cat"]["hits_today"] == 1
    assert hb["per_agent"]["val_cat"]["hits_today"] == 1
    assert "arena_tok_" not in hb_path.read_text(encoding="utf-8")

    # run_loop 单周期退出的同时落盘 STOPPED 状态
    rc = run_loop(storage, panel, interval_s=2.0, force=True, max_cycles=1)
    assert rc == 0
    hb_stopped = json.loads(hb_path.read_text(encoding="utf-8"))
    assert hb_stopped["status"] == "STOPPED" and hb_stopped["stopped_at"]
