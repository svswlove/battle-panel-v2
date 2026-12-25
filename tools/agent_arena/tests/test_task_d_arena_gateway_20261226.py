# -*- coding: utf-8 -*-
"""Task D 回归测试：完赛 FINISHED 战役串场拦截与 replay_stop 幂等/顺延、条件单三连防呆与 T+1 预挂、place_order 人性化默认与 hypothesis_tag 回退、行情/板块单调与盘中去占位。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from tools.agent_arena.auth import ArenaError, ArenaValidationError, AuthManager
from tools.agent_arena.mcp_server import build_http_gateway_app, build_mcp_server, dispatch_tool_call
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.playbook_ops import manage_playbooks_op
from tools.agent_arena.prompt_router import build_exam_replay_ref_markdown, build_live_arena_ref_markdown
from tools.agent_arena.sdk_templates import get_arena_manual_op
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage


def _make_gateway_fixture(tmp_path: Path) -> tuple[ArenaStorage, AuthManager, PanelClient, ArenaService, dict[str, Any]]:
    st_mock: dict[str, Any] = {
        "start_calls": [],
        "stop_calls": [],
        "orders": [],
        "cond_orders_sent": [],
        "sector_hits": 0,
        "sim_time": "08:30:00",
        "trade_date": "20261008",
        "roll_holiday": False,
        "universes": {},
        "replays": {},
    }

    def handler(req: httpx.Request) -> httpx.Response:
        method, path = req.method, req.url.path
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        if method == "POST" and path == "/api/p/sim/universes":
            uid = body.get("uid") or "live_u"
            st_mock["universes"][uid] = {
                "uid": uid, "mode": "live_paper", "cash": 500000.0, "frozen_cash": 0.0,
                "positions": {"600036.SH": {"ts_code": "600036.SH", "qty": 2000, "available_qty": 1000, "t1_locked_qty": 1000, "stop_loss_1r": 33.0}},
                "pending_orders": [{"order_id": "ord_pend_1", "ts_code": "600036.SH", "side": "BUY", "qty": 100, "price": 34.0}],
                "cond_orders": [],
            }
            return httpx.Response(200, json={"ok": True, "universe": st_mock["universes"][uid]})
        if method == "POST" and path == "/api/p/sim/replay/start":
            st_mock["start_calls"].append(body)
            uid = f"tm_d_{len(st_mock['replays']) + 1}"
            req_sd = str(body["start_date"])
            rolled_from = None
            notice = ""
            real_sd = req_sd
            if st_mock["roll_holiday"] and req_sd == "20261006":
                real_sd = "20261008"
                rolled_from = "20261006"
                notice = "起始日 2026-10-06 为法定休市日，已自动顺延至首个交易日 2026-10-08。"
            sess = {
                "uid": uid, "session_id": uid, "name": body.get("name") or "战役D",
                "start_date": real_sd, "trade_date": real_sd, "as_of_date": real_sd,
                "sim_time": "08:30:00", "as_of_time": "08:30:00", "day_index": 1,
                "campaign_days": body.get("campaign_days", 2), "phase": "premarket",
                "revealed": False, "can_next_day": False, "equity": 500000.0, "cash": 500000.0,
                "watchlist": [{"code": "600036.SH", "name": "招商银行", "last": 35.0, "pct": 0.0}],
            }
            if rolled_from:
                sess["auto_rolled_from"] = rolled_from
            st_mock["replays"][uid] = sess
            st_mock["universes"][uid] = {
                "uid": uid, "mode": "tm_campaign", "trade_date": real_sd, "cash": 500000.0, "frozen_cash": 0.0,
                "positions": {"600036.SH": {"ts_code": "600036.SH", "qty": 1000, "available_qty": 0, "t1_locked_qty": 1000, "stop_loss_1r": 33.0}},
                "pending_orders": [], "cond_orders": [],
            }
            resp_doc: dict[str, Any] = {"ok": True, "session": sess, "universe": st_mock["universes"][uid]}
            if rolled_from:
                resp_doc["auto_rolled_from"] = rolled_from
                resp_doc["notice"] = notice
            return httpx.Response(200, json=resp_doc)
        if method == "POST" and path == "/api/p/sim/replay/step":
            uid = body["session_id"]
            sess = st_mock["replays"][uid]
            sess["sim_time"] = sess["as_of_time"] = body.get("target_time") or "09:35:00"
            st_mock["sim_time"] = sess["sim_time"]
            sess["phase"] = "intraday"
            return httpx.Response(200, json={"ok": True, "session": sess, "events": [], "notice": f"推进至 {sess['sim_time']}"})
        if method == "POST" and path == "/api/p/sim/replay/stop":
            st_mock["stop_calls"].append(body)
            return httpx.Response(200, json={"ok": True, "stopped_uid": body.get("session_id"), "active": False})
        if method == "GET" and path.startswith("/api/p/sim/universe/"):
            uid = path.rsplit("/", 1)[-1]
            uni = st_mock["universes"].get(uid)
            if not uni:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={
                "ok": True, "universe": uni, "positions_list": list(uni["positions"].values()),
                "executions": [], "decisions": [], "summary": {"equity": 502000.0, "total_return_pct": 0.4, "trade_count": 1},
            })
        if method == "POST" and path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": body["ts_code"], "last": 35.0, "limit_up": 38.5, "limit_down": 31.5, "fresh": True}})
        if method == "POST" and path.endswith("/order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/order", 1)[0]
            st_mock["orders"].append(body)
            return httpx.Response(200, json={
                "ok": True, "status": "FILLED", "needs_confirm": False,
                "order": {"order_id": f"ord_{len(st_mock['orders'])}", **body},
                "execution": {"ts_code": body["ts_code"], "side": body["side"], "qty": body.get("qty") or 100, "price": body.get("price") or 35.0, "logic_tag": body.get("logic_tag")},
                "universe": st_mock["universes"][uid],
            })
        if method == "POST" and path.endswith("/cond_order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/cond_order", 1)[0]
            st_mock["cond_orders_sent"].append(body)
            uni = st_mock["universes"][uid]
            pos = uni["positions"].get(body["ts_code"]) or {}
            avail = int(pos.get("available_qty") or 0)
            req_q = int(body.get("qty") or 0)
            c_status = "QUEUED_T1" if (body.get("side") == "SELL" and (avail <= 0 or req_q > avail)) else "ACTIVE"
            co = {"cond_id": f"co_{len(uni['cond_orders']) + 1}", **body, "status": c_status}
            uni["cond_orders"].append(co)
            return httpx.Response(200, json={"ok": True, "cond_order": co, "universe": uni})
        if path.startswith("/api/p/kline/bars/"):
            lim = int(req.url.params.get("limit") or 15)
            all_bars = [
                {"date": f"2026{(i // 28) + 1:02d}{(i % 28) + 1:02d}", "open": 30.0, "high": 31.0, "low": 29.5, "close": 30.5, "volume": 100000}
                for i in range(520)
            ]
            return httpx.Response(200, json={"code": "600036.SH", "vol_unit": "shares", "bars": all_bars[-lim:]})
        if path.startswith("/api/p/kline/quote5/"):
            return httpx.Response(200, json={"code": "600036.SH", "ok": True, "last": 35.0, "pre_close": 34.5, "change_pct": 1.45, "limit_up": 38.5, "limit_down": 31.5, "quote_time": "10:00:00", "asks": [{"price": 35.01, "vol": 10}], "bids": [{"price": 35.0, "vol": 10}], "fresh": True})
        if path.startswith("/api/f10_brief/"):
            return httpx.Response(200, json={"code": "600036.SH", "pe_ttm": 6.5, "pb_mrq": 0.9})
        if path.startswith("/api/p/kline/volume_profile/"):
            return httpx.Response(200, json={"code": "600036.SH", "asof": "2026-10-08", "total_v": 500, "buckets": [1]})
        if path == "/api/p/sector/mainline":
            st_mock["sector_hits"] += 1
            if st_mock["sim_time"] < "09:30:00":
                return httpx.Response(200, json={
                    "asof": "2026-10-08", "replay_synthesized": True,
                    "sectors": [
                        {"code": "881101.TI", "name": "种植业", "level": "L2", "grade": "A", "state": "PRE_MARKET", "mainline_score": 50.0, "pct": None, "leaders": []},
                    ],
                })
            return httpx.Response(200, json={
                "asof": "2026-10-08", "replay_synthesized": True,
                "sectors": [
                    {"code": "881101.TI", "name": "静态占位A", "level": "L2", "grade": "A", "state": "PRE_MARKET", "mainline_score": 95.0, "pct": None, "leaders": []},
                    {"code": "881102.TI", "name": "静态无涨跌B", "level": "L2", "grade": "B", "state": "REPLAY_HIST", "mainline_score": 50.0, "pct": None, "leaders": []},
                    {"code": "881155.TI", "name": "半导体", "level": "L2", "grade": "S", "state": "REPLAY_LIVE", "mainline_score": 88.0, "pct": 4.25, "leaders": [{"code6": "688981", "code": "688981.SH", "name": "中芯国际", "pct": 8.1}]},
                    {"code": "881130.TI", "name": "航运港口", "level": "L2", "grade": "A", "state": "REPLAY_LIVE", "mainline_score": 81.0, "pct": 2.10, "leaders": []},
                ],
            })
        if path == "/api/p/sector/rank":
            rows = (
                [{"code": "881101.TI", "name": "种植业", "rank": 1}]
                if st_mock["sim_time"] < "09:30:00"
                else [
                    {"code": "881155.TI", "name": "半导体", "rank": 1, "real_pct": 4.25},
                    {"code": "881130.TI", "name": "航运港口", "rank": 2, "real_pct": 2.10},
                ]
            )
            return httpx.Response(200, json={"date": "2026-10-08", "real_pct_live": st_mock["sim_time"] >= "09:30:00", "rows": rows})
        if path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-10-08", "regime": {"state": "进攻"}})
        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel = PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=4.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )
    svc = ArenaService(storage, auth, panel)
    return storage, auth, panel, svc, st_mock


def test_d1_finished_replay_blocks_step_and_orders_idempotent_stop_and_holiday_rollover(tmp_path: Path) -> None:
    storage, auth, _panel, svc, mock = _make_gateway_fixture(tmp_path)
    _, tok = auth.create_seat("zhixia_test", "知夏测试")
    svc.arena_checkin(tok)

    # 1. 非交易日顺延透传 auto_rolled_from 与 notice，同步更新 camp 与 blind_spec 基准日；strict_date 可透传
    mock["roll_holiday"] = True
    started = svc.replay_start(tok, session_epoch=1, start_date="20261006", campaign_days=3, blind_mode=False, strict_date=True)
    ruid = started["replay_uid"]
    assert mock["start_calls"][-1]["strict_date"] is True
    assert started["auto_rolled_from"] == "20261006"
    assert "2026-10-08" in started["notice"]
    assert started["session"]["trade_date"] == "20261008"
    saved_camp = storage.get_replay_campaign("zhixia_test", ruid)
    assert saved_camp is not None
    assert saved_camp["start_date"] == "20261008" and saved_camp["trade_date"] == "20261008"

    # 2. replay_stop 完赛 + 幂等重复调用（显式 replay_uid 与省略 replay_uid 均直接幂等返回，不二次打后端 /replay/stop）
    stop1 = svc.replay_stop(tok, session_epoch=1)
    assert stop1["status"] == "FINISHED" and stop1["idempotent"] is False
    assert len(mock["stop_calls"]) == 1

    stop2 = svc.replay_stop(tok, session_epoch=1, replay_uid=ruid)
    assert stop2["status"] == "FINISHED" and stop2["idempotent"] is True
    assert stop2["final_summary"]["final_equity"] == 502000.0
    assert len(mock["stop_calls"]) == 1

    stop3 = svc.replay_stop(tok, session_epoch=1)
    assert stop3["status"] == "FINISHED" and stop3["idempotent"] is True and stop3["replay_uid"] == ruid
    assert len(mock["stop_calls"]) == 1

    # 3. 完赛后对已 FINISHED 战役调步进/揭晓/跨日/跳异动 & 写交易工具一律抛 409 replay_already_finished
    for fn, kw in (
        (svc.replay_step, {"session_epoch": 1, "replay_uid": ruid, "minutes": 15}),
        (svc.replay_jump_anomaly, {"session_epoch": 1, "replay_uid": ruid}),
        (svc.replay_reveal, {"session_epoch": 1, "replay_uid": ruid}),
        (svc.replay_next_day, {"session_epoch": 1, "replay_uid": ruid}),
        (svc.place_order, {"session_epoch": 1, "replay_uid": ruid, "ts_code": "600036.SH", "side": "SELL", "qty": 100, "thesis": "完赛后禁止继续向旧战役串单", "horizon": "exit"}),
        (svc.cancel_order, {"session_epoch": 1, "replay_uid": ruid, "order_id": "ord_1"}),
        (svc.record_pass, {"session_epoch": 1, "replay_uid": ruid, "reason": "完赛后禁止继续记PASS"}),
        (svc.manage_cond_order, {"action": "add", "session_epoch": 1, "replay_uid": ruid, "ts_code": "600036.SH", "cond_type": "stop_loss", "trigger_price": 32.0}),
        (svc.manage_cond_order, {"action": "cancel", "session_epoch": 1, "replay_uid": ruid, "cond_id": "co_1"}),
        (svc.manage_cond_order, {"action": "update_stop_1r", "session_epoch": 1, "replay_uid": ruid, "ts_code": "600036.SH", "trigger_price": 32.5}),
    ):
        with pytest.raises(ArenaError) as exc_fin:
            fn(tok, **kw)
        assert exc_fin.value.status_code == 409
        assert exc_fin.value.error_code == "replay_already_finished"
        assert "replay_start" in exc_fin.value.details.get("fix_hint", "")

    # 只读 list 条件单不受阻断
    ro_list = svc.manage_cond_order(tok, action="list", replay_uid=ruid)
    assert ro_list["ok"] is True

    # 盲测战役非交易日顺延：blind_spec.start_date 对齐到 20261008 -> Day-001，不泄露真实年份
    started_blind = svc.replay_start(tok, session_epoch=1, start_date="20261006", campaign_days=2, blind_mode=True)
    b_uid = started_blind["replay_uid"]
    b_camp = storage.get_replay_campaign("zhixia_test", b_uid)
    assert b_camp is not None and b_camp["blind_spec"]["start_date"] == "20261008"
    assert started_blind["session"]["trade_date"] == "Day-001"
    assert "20261008" not in json.dumps(started_blind, ensure_ascii=False)
    svc.replay_stop(tok, session_epoch=1)


def test_d2_manage_cond_order_triple_validation_and_t1_queued_prehang(tmp_path: Path) -> None:
    storage, auth, _panel, svc, mock = _make_gateway_fixture(tmp_path)
    _, tok = auth.create_seat("xt_cond", "夏天条件单")
    svc.arena_checkin(tok)

    # 1. 非法 cond_type 立即 400 invalid_cond_type，fix_hint 列出全部 5 个合法枚举
    for bad_type in ("", "   ", "trailing_stop", "take-profit", "trailing", "grid_buy"):
        with pytest.raises(ArenaValidationError) as exc_ct:
            svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type=bad_type, trigger_price=33.0)
        assert exc_ct.value.status_code == 400 and exc_ct.value.error_code == "invalid_cond_type"
        for valid_name in ("stop_loss", "take_profit", "breakout_buy", "trailing_sell", "ma5_break"):
            assert valid_name in exc_ct.value.details["fix_hint"]

    # 2. 大小写/空格 cond_type=" Breakout_Buy " 且 side=None -> 正确推导 eff_side="BUY" 并透传规范化 type/side
    res_bb = svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type=" Breakout_Buy ", trigger_price=36.5, qty=200)
    assert res_bb["ok"] is True
    sent_bb = mock["cond_orders_sent"][-1]
    assert sent_bb["type"] == "breakout_buy"
    assert sent_bb["side"] == "BUY"

    # 方向与 cond_type 冲突拦截
    with pytest.raises(ArenaValidationError) as exc_sd:
        svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type="stop_loss", side="BUY", trigger_price=33.0)
    assert exc_sd.value.error_code == "invalid_side"

    # 3. trail_pct 百分数校验：0.03 / None / >30 均报 400 invalid_trail_pct；非 trailing_sell 传 trail_pct 亦报 400
    for bad_trail in (None, 0.03, 0.49, 30.5, -2.0):
        with pytest.raises(ArenaValidationError) as exc_tr:
            svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type="trailing_sell", trail_pct=bad_trail, qty=500)
        assert exc_tr.value.status_code == 400 and exc_tr.value.error_code == "invalid_trail_pct"
        assert "3.0" in exc_tr.value.details["fix_hint"] and "0.03" in exc_tr.value.details["fix_hint"]

    with pytest.raises(ArenaValidationError) as exc_wrong_tr:
        svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type="stop_loss", trigger_price=33.0, trail_pct=3.0)
    assert exc_wrong_tr.value.error_code == "invalid_trail_pct"

    ok_tr = svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type="TRAILING_SELL", trail_pct=3.5, qty=1000)
    assert ok_tr["ok"] is True
    assert mock["cond_orders_sent"][-1]["type"] == "trailing_sell"
    assert mock["cond_orders_sent"][-1]["side"] == "SELL"
    assert mock["cond_orders_sent"][-1]["trail_pct"] == 3.5

    # 4. 首日 T+1 锁仓（战役中 available_qty=0, total_qty=1000）正常放行存为 QUEUED_T1；无持仓才报 no_sellable_position
    svc.replay_start(tok, session_epoch=1, start_date="20261008", campaign_days=2)
    q_t1 = svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="600036.SH", cond_type="stop_loss", trigger_price=33.2, qty=1000)
    assert q_t1["cond_order"]["status"] == "QUEUED_T1"
    with pytest.raises(ArenaValidationError) as exc_nopos:
        svc.manage_cond_order(tok, action="add", session_epoch=1, ts_code="000001.SZ", cond_type="stop_loss", trigger_price=10.0)
    assert exc_nopos.value.error_code == "no_sellable_position"

    # 文档同步核验
    seat_doc = storage.get_seat("xt_cond")
    live_md = build_live_arena_ref_markdown(seat_doc)
    exam_md = build_exam_replay_ref_markdown(seat_doc)
    cond_man = get_arena_manual_op(seat_doc, topic="cond_orders")["content"]
    for txt in (live_md, cond_man):
        for kw in ("stop_loss", "take_profit", "breakout_buy", "trailing_sell", "ma5_break", "0.03", "QUEUED_T1"):
            assert kw in txt
    assert "FINISHED" in exam_md


def test_d3_place_order_sell_optional_stop_smart_order_type_and_hypothesis_fallback(tmp_path: Path) -> None:
    storage, auth, _panel, svc, mock = _make_gateway_fixture(tmp_path)
    seat, tok = auth.create_seat("xq_ord", "小乔下单")
    svc.arena_checkin(tok)
    seat = storage.get_seat("xq_ord")
    manage_playbooks_op(
        storage, auth, seat, action="create", session_epoch=1, playbook_id="N4",
        name="双创反杀", target_regimes=["CHOPPY"], entry_rule="前日大阳次日缩量反杀低吸", exit_rule="冲高止盈或破位止损", initial_status="INCUBATING",
    )
    svc.get_stock_brief(tok, ts_code="600036.SH")

    # 1. BUY 缺 stop_loss_1r 仍强制报错；SELL 平仓免传 stop_loss_1r 且不传 price 自动走 market
    with pytest.raises(ArenaValidationError) as exc_buy_sl:
        dispatch_tool_call(svc, "place_order", tok, {
            "session_epoch": 1, "ts_code": "600036.SH", "side": "BUY", "qty": 100,
            "thesis": "买单漏填止损必须被网关拦截", "horizon": "1-3d",
        })
    assert exc_buy_sl.value.error_code == "missing_stop_loss_1r"

    sell_mkt = dispatch_tool_call(svc, "place_order", tok, {
        "session_epoch": 1, "ts_code": "600036.SH", "side": "SELL", "qty": 200,
        "thesis": "跌破分时均线主动市价平仓离场", "horizon": "exit",
    })
    assert sell_mkt["ok"] is True and sell_mkt["status"] == "FILLED"
    assert mock["orders"][-1]["order_type"] == "market"
    assert mock["orders"][-1]["stop_loss_1r"] is None
    # 未传 playbook_id 与 hypothesis_tag 时回退至 horizon="exit" 而非 '未标注'
    assert mock["orders"][-1]["logic_tag"] == "exit"

    # 2. 未传 order_type：传正 price 自动视为 limit；未传 price 自动视为 market；显式传 limit 无 price 报 INVALID_PRICE + fix_hint
    buy_lim = svc.place_order(
        tok, session_epoch=1, ts_code="600036.SH", side="BUY", qty=100, price=35.0,
        stop_loss_1r=33.5, horizon="1-3d", hypothesis_tag="招行缩量回踩承接", thesis="测试带正价格自动推断为限价单",
    )
    assert buy_lim["ok"] is True
    assert mock["orders"][-1]["order_type"] == "limit" and mock["orders"][-1]["price"] == 35.0
    assert mock["orders"][-1]["logic_tag"] == "招行缩量回踩承接"

    svc.get_stock_brief(tok, ts_code="000001.SZ")
    buy_mkt = svc.place_order(
        tok, session_epoch=1, ts_code="000001.SZ", side="BUY", qty=100,
        stop_loss_1r=33.5, horizon="3-5d", thesis="测试不带价格自动推断为市价单且回退horizon",
    )
    assert buy_mkt["ok"] is True
    assert mock["orders"][-1]["order_type"] == "market" and mock["orders"][-1]["price"] is None
    assert mock["orders"][-1]["logic_tag"] == "3-5d"
    assert not mock["orders"][-1]["playbook_id"]

    svc.get_stock_brief(tok, ts_code="300750.SZ")
    buy_pb = svc.place_order(
        tok, session_epoch=1, ts_code="300750.SZ", side="BUY", qty=100, price=35.0,
        stop_loss_1r=33.5, horizon="1-3d", playbook_id="N4", hypothesis_tag="附带假说备注", thesis="已注册招式优先使用playbook_id作为logic_tag",
    )
    assert buy_pb["ok"] is True and mock["orders"][-1]["logic_tag"] == "N4"

    with pytest.raises(ArenaValidationError) as exc_lim_nopx:
        svc.place_order(
            tok, session_epoch=1, ts_code="600036.SH", side="SELL", qty=100,
            order_type="limit", horizon="exit", thesis="显式传limit却不传price必须报错并给fix_hint",
        )
    assert exc_lim_nopx.value.error_code == "INVALID_PRICE"
    assert exc_lim_nopx.value.details.get("fix_hint")

    with pytest.raises(ArenaValidationError) as exc_bad_px:
        svc.place_order(
            tok, session_epoch=1, ts_code="600036.SH", side="SELL", qty=100,
            price="not_a_number", horizon="exit", thesis="非数字price必须报400 INVALID_PRICE而非500",  # type: ignore[arg-type]
        )
    assert exc_bad_px.value.status_code == 400 and exc_bad_px.value.error_code == "INVALID_PRICE"

    # update_stop_1r 同时向后端传 trigger_price 与 stop_loss_1r，兼容 sim/backend.py 强校验
    upd_1r = svc.manage_cond_order(tok, action="update_stop_1r", session_epoch=1, ts_code="600036.SH", trigger_price=32.8, note="上移1R防守线")
    assert upd_1r["ok"] is True and mock["cond_orders_sent"][-1]["trigger_price"] == 32.8

    # HTTP /arena/call/place_order 端到端校验（兼容 Starlette/FastMCP 入口）
    app = build_mcp_server(svc).http_app() if importlib.util.find_spec("fastmcp") is not None else build_http_gateway_app(svc)
    with TestClient(app) as client:
        r_sell = client.post(
            "/arena/call/place_order",
            headers={"Authorization": f"Bearer {tok}"},
            json={"session_epoch": 1, "ts_code": "600036.SH", "side": "SELL", "qty": 100, "horizon": "exit", "thesis": "HTTP网关免填stop_loss_1r直接市价卖出"},
        )
        assert r_sell.status_code == 200 and r_sell.json()["ok"] is True


def test_d4_stock_brief_monotonic_daily_limit_unified_schema_and_replay_sector_deplaceholder(tmp_path: Path) -> None:
    storage, auth, panel, svc, mock = _make_gateway_fixture(tmp_path)
    _, tok = auth.create_seat("d4_cat", "行情侦查猫")
    svc.arena_checkin(tok)

    # 1. daily_limit 全域单调递增（0 -> 钳制下限 5，29 -> 29，30 -> 30，200 -> 200，600 -> 钳制上限 500 且 bars_truncated=True）
    b0 = svc.get_stock_brief(tok, ts_code="600036.SH", daily_limit=0, compact=True)
    assert len(b0["daily_bars"]["rows"]) == 5 and b0["daily_limit_effective"] == 5 and b0["bars_truncated"] is False
    b29 = svc.get_stock_brief(tok, ts_code="600036.SH", daily_limit=29, compact=True)
    b30 = svc.get_stock_brief(tok, ts_code="600036.SH", daily_limit=30, compact=True)
    b200 = svc.get_stock_brief(tok, ts_code="600036.SH", daily_limit=200, compact=True)
    b600 = svc.get_stock_brief(tok, ts_code="600036.SH", daily_limit=600, compact=True)
    assert len(b29["daily_bars"]["rows"]) == 29 and b29["bars_truncated"] is False
    assert len(b30["daily_bars"]["rows"]) == 30 and b30["bars_truncated"] is False
    assert len(b200["daily_bars"]["rows"]) == 200 and b200["bars_truncated"] is False
    assert len(b600["daily_bars"]["rows"]) == 500 and b600["bars_truncated"] is True and b600["daily_bars"]["bars_truncated"] is True

    # 2. compact=True 与 compact=False 下 daily_bars 统一拥有 cols / rows / latest / count / bars_truncated（compact=False 额外保留 items）
    bfull = svc.get_stock_brief(tok, ts_code="600036.SH", daily_limit=30, compact=False)
    for shared_key in ("order", "count", "cols", "rows", "latest", "bars_truncated"):
        assert shared_key in b30["daily_bars"]
        assert shared_key in bfull["daily_bars"]
    assert len(bfull["daily_bars"]["rows"]) == 30 and len(bfull["daily_bars"]["items"]) == 30

    # 3. 回放盘前 09:25 -> 盘中 09:35：缓存键含模拟日期+时间绝不串用 09:25 缓存，且盘中自动剔除 PRE_MARKET / pct=None 静态占位板块
    started = svc.replay_start(tok, session_epoch=1, start_date="20261008", campaign_days=2)
    ruid = started["replay_uid"]
    base_hits = mock["sector_hits"]
    assert base_hits == 1 and "pulse" in started
    mock["sim_time"] = "09:25:00"
    storage.upsert_replay_campaign("d4_cat", {**(storage.get_replay_campaign("d4_cat", ruid) or {}), "sim_time": "09:25:00"})

    sec_pre = svc.get_sector_leaders(tok)
    assert mock["sector_hits"] == base_hits + 1
    assert sec_pre["mainline_top"][0]["state"] == "PRE_MARKET"

    # 模拟时钟在 4s TTL 窗口内推进至 09:35:00（即使不手动清缓存，仅凭回放模拟时钟变化也必须穿透缓存重新拉取）
    mock["sim_time"] = "09:35:00"
    storage.upsert_replay_campaign("d4_cat", {**(storage.get_replay_campaign("d4_cat", ruid) or {}), "sim_time": "09:35:00"})
    sec_intra = svc.get_sector_leaders(tok)
    assert mock["sector_hits"] == base_hits + 2
    codes_intra = [s["code"] for s in sec_intra["mainline_top"]]
    assert codes_intra == ["881155.TI", "881130.TI"]
    assert all(s.get("state") != "PRE_MARKET" and s.get("pct") is not None for s in sec_intra["mainline_top"])
    assert sec_intra["latest"]["top_mainline"]["code"] == "881155.TI"
    assert sec_intra["latest"]["top_by_score"]["code"] == "881155.TI"

    # 直接调用 PanelClient 时传入 sim_date/sim_time 同样隔离缓存键
    _ = panel.get_sector_leaders(sim_session=ruid, sim_date="20261008", sim_time="09:35:00")
    assert mock["sector_hits"] == base_hits + 2  # 同一模拟时刻命中缓存
    _ = panel.get_sector_leaders(sim_session=ruid, sim_date="20261008", sim_time="09:40:00")
    assert mock["sector_hits"] == base_hits + 3  # 模拟时刻变化立即穿透缓存
