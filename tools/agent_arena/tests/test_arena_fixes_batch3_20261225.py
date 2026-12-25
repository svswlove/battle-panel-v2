# -*- coding: utf-8 -*-
"""Batch 3 回归测试：判卷防前视/除权/多分支/减仓比例、招式 playbook_id 归因与 tag_history、QUEUED_T1 预挂与 1R 同步、批量 field_errors、epoch 报错区分与幂等 resume、unscouted_symbol。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.shared.arena_call_grader import grade_due_calls, grade_tomorrow_call, is_one_word_limit_bar, validate_tomorrow_calls
from app.shared.arena_evolution_math import build_position_episodes
from tools.agent_arena.auth import ArenaEpochConflictError, ArenaError, ArenaValidationError, AuthManager
from tools.agent_arena.evolution_ops import save_debrief_atomic_op
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.playbook_ops import manage_playbooks_op
from tools.agent_arena.prompt_router import build_evening_debrief_ref_markdown
from tools.agent_arena.sdk_templates import get_arena_manual_op
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage, read_jsonl_safe
from tools.agent_arena.trade_ops import manage_cond_order_op, place_order_op
from tools.agent_arena.validators import ToolTraceRecorder, check_evidence_fingerprint


def test_p01_c1_p11_grader_intraday_order_ex_dividend_multibranch_and_sell_ratio() -> None:
    # 用例 A：09:31 买入价 8.28、证伪位 8.00，09:25–09:31 最低 8.14、全天最低 7.90（下午才跌）-> 绝不判 INVALIDATED_BUT_FORCED
    call_a = {"symbol": "600256.SH", "planned_action": "BUY", "trigger_cond": {"price_lte": 8.30}, "invalidation_price": 8.00}
    res_a = grade_tomorrow_call(
        call_a,
        day_bar={"open": 8.25, "high": 8.32, "low": 7.90, "close": 8.05},
        day_executions=[{"ts_code": "600256.SH", "side": "BUY", "price": 8.28, "qty": 9000, "ts": "2026-12-25 09:31:28"}],
        intraday_bars=[
            {"t": "09:30:00", "low": 8.18},
            {"t": "09:31:00", "low": 8.14},
            {"t": "14:20:00", "low": 7.90},
        ],
    )
    assert res_a["verdict"] == "TRIGGERED_AND_EXECUTED"
    assert res_a["verdict"] != "INVALIDATED_BUT_FORCED"

    # 知夏 C1 复现 1：纯日线无分时，同日穿越触发位 10.0 与证伪位 9.5，早盘 10.1 买入 -> 明示日线无法确认先后，不扣逆计划强买帽子
    res_c1 = grade_tomorrow_call(
        {"symbol": "000001.SZ", "planned_action": "BUY", "trigger_cond": {"price_lte": 10.0}, "invalidation_price": 9.5},
        day_bar={"open": 10.2, "high": 10.3, "low": 9.4, "close": 9.6},
        day_executions=[{"ts_code": "000001.SZ", "side": "BUY", "price": 10.1, "qty": 1000}],
    )
    assert res_c1["verdict"] != "INVALIDATED_BUT_FORCED"

    # 知夏 C1 复现 2：计划 price_lte=10.0，但实际在 11.0 买入或仅有已撤单/未成交挂单 -> 不得判 TRIGGERED_AND_EXECUTED
    res_off_px = grade_tomorrow_call(
        {"symbol": "000001.SZ", "planned_action": "BUY", "trigger_cond": {"price_lte": 10.0}, "invalidation_price": 9.5},
        day_bar={"open": 10.2, "high": 11.1, "low": 9.8, "close": 10.0},
        day_executions=[{"ts_code": "000001.SZ", "side": "BUY", "price": 11.0, "qty": 1000}],
        day_orders=[{"ts_code": "000001.SZ", "side": "BUY", "price": 9.9, "status": "CANCELLED"}],
    )
    assert res_off_px["verdict"] != "TRIGGERED_AND_EXECUTED"
    assert res_off_px.get("price_window_mismatch") is True

    # 用例 B：除权日 昨收=8.35，今日 pre_close=8.14，昨写证伪位 8.11 -> 折算 inv≈7.906，今日 low=7.99 不破证伪；一字板按 8.14 算涨幅
    res_ex = grade_tomorrow_call(
        {"symbol": "600256.SH", "planned_action": "BUY", "trigger_cond": {"price_lte": 8.40}, "invalidation_price": 8.11},
        day_bar={"open": 8.25, "high": 8.32, "low": 7.99, "close": 8.09, "pre_close": 8.14},
        prev_close=8.35,
        day_executions=[{"ts_code": "600256.SH", "side": "BUY", "price": 8.15, "qty": 1000}],
    )
    assert res_ex["ex_div_adjusted"] is True
    assert res_ex["verdict"] == "TRIGGERED_AND_EXECUTED"
    assert "7.91" in res_ex["detail"] or "7.90" in res_ex["detail"]
    ow, ow_k = is_one_word_limit_bar({"open": 8.95, "high": 8.95, "low": 8.95, "close": 8.95, "pre_close": 8.14}, 8.35, "600256.SH")
    assert ow is True and ow_k == "one_word_limit_up"

    # 用例 C：同股同日两条 BUY（低吸 price_lte 8.22 与突破 price_gte 8.46）-> grade_due_calls 输出 2 条判词
    j_rows = [{
        "trade_date": "20261224",
        "tomorrow_calls": [
            {"target_trade_date": "2026-12-25", "symbol": "600256.SH", "planned_action": "BUY", "trigger_cond": {"price_lte": 8.22}, "invalidation_price": 7.80},
            {"target_trade_date": "2026-12-25", "symbol": "600256.SH", "planned_action": "BUY", "trigger_cond": {"price_gte": 8.46}, "invalidation_price": 7.90},
        ],
    }]
    bars_map = {"600256.SH": [{"trade_date": "20261224", "close": 8.14}, {"trade_date": "20261225", "open": 8.25, "high": 8.32, "low": 8.15, "close": 8.20}]}
    due = grade_due_calls(j_rows, today_date8="20261225", bars_by_code=bars_map, day_executions=[{"ts_code": "600256.SH", "side": "BUY", "price": 8.20, "qty": 1000}])
    assert len(due) == 2
    assert {d["verdict"] for d in due} == {"TRIGGERED_AND_EXECUTED", "UNTRIGGERED"}

    # P1-1：TRIM_OR_EXIT 卖出比例 <30% 标 PARTIAL_EXECUTION + allow_next_day_hold 1+1 观察容错
    res_trim = grade_tomorrow_call(
        {"symbol": "688343.SH", "planned_action": "TRIM_OR_EXIT", "trigger_cond": {"price_gte": 53.91}, "invalidation_price": 48.68},
        day_bar={"open": 53.0, "high": 54.2, "low": 52.5, "close": 53.8},
        day_executions=[{"ts_code": "688343.SH", "side": "SELL", "price": 54.0, "qty": 100}],
        held_qty=2300,
    )
    assert res_trim["partial_execution"] is True
    assert "100/2300=4.3%" in res_trim["detail"]
    res_hold = grade_tomorrow_call(
        {"symbol": "688343.SH", "planned_action": "TRIM_OR_EXIT", "trigger_cond": {"price_gte": 56.0}, "invalidation_price": 48.68, "allow_next_day_hold": True},
        day_bar={"open": 52.1, "high": 53.0, "low": 51.5, "close": 52.6},
    )
    assert res_hold["verdict"] == "UNTRIGGERED"
    assert "1+1 容错内" in res_hold["detail"]


def test_p03_p04_p13_p14_playbook_attribution_queued_t1_stop_sync_and_unscouted(tmp_path: Path) -> None:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    st = ArenaStorage(arena_dir)
    auth = AuthManager(st)
    seat, tok = auth.create_seat("xq", "小乔")
    seat = st.mutate_seat("xq", lambda s: s.update({"status": "ONLINE", "session_epoch": 2}))

    manage_playbooks_op(st, auth, seat, action="create", session_epoch=2, playbook_id="N4", name="双创大阳反杀", target_regimes=["CHOPPY", "TAILWIND"], entry_rule="双创前一日大阳次日缩量反杀承接", exit_rule="次日脉冲止盈或跌破-7%无条件止损", initial_status="INCUBATING")

    # 1. P1-3：非盲测未先调 get_stock_brief 下单 -> unscouted_symbol=True, hallucinated=False；盲测仍为 hallucinated=True
    aud_live = check_evidence_fingerprint(thesis="按主人小抄反杀低吸承接", rejected_candidates=[], trace_records=[], ts_code="688343.SH", side="BUY", allow_external_evidence=True)
    assert aud_live["hallucinated"] is False and aud_live["unscouted_symbol"] is True
    aud_blind = check_evidence_fingerprint(thesis="按盘口买点", rejected_candidates=[], trace_records=[], ts_code="688343.SH", side="BUY", allow_external_evidence=False)
    assert aud_blind["hallucinated"] is True and "HALLUCINATED_REASON" in aud_blind["flags"]

    # 2. P0-3 + P0-4 + P1-4：place_order 传 playbook_id="N4" + T+1 首日回执 t1_overnight_unprotected + 预挂 QUEUED_T1 + 超额拦截 + update_stop_1r
    sim_state: dict[str, Any] = {
        "cash": 300000.0,
        "positions": {},
        "cond_orders": [],
    }

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p.endswith("/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"last": 52.34, "limit_up": 62.81, "limit_down": 41.87, "fresh": True}})
        if p.endswith("/order") and req.method == "POST":
            body = json.loads(req.content.decode("utf-8"))
            sim_state["positions"][body["ts_code"]] = {"ts_code": body["ts_code"], "qty": 2300, "available_qty": 0, "t1_locked_qty": 2300, "stop_loss_1r": body["stop_loss_1r"]}
            ex = {"exec_id": "ex_1", "order_id": "ord_1", "ts_code": body["ts_code"], "side": "BUY", "qty": 2300, "price": 52.34, "fee": 36.0, "trade_date": "20261225", "playbook_id": body.get("playbook_id"), "logic_tag": body.get("logic_tag")}
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "order": {"order_id": "ord_1", **body}, "execution": ex, "universe": sim_state})
        if p.endswith("/cond_order") and req.method == "POST":
            body = json.loads(req.content.decode("utf-8"))
            if body.get("only_sync_stop_1r"):
                sim_state["positions"][body["ts_code"]]["stop_loss_1r"] = body["stop_loss_1r"]
                return httpx.Response(200, json={"ok": True, "stop_loss_1r": body["stop_loss_1r"], "universe": sim_state})
            co = {"cond_id": f"co_{len(sim_state['cond_orders']) + 1}", "ts_code": body["ts_code"], "side": "SELL", "qty": body.get("qty") or 2300, "trigger_price": body.get("trigger_price"), "status": "QUEUED_T1"}
            sim_state["cond_orders"].append(co)
            return httpx.Response(200, json={"ok": True, "cond_order": co, "universe": sim_state})
        if "/api/p/sim/universe/" in p:
            return httpx.Response(200, json={"ok": True, "universe": sim_state, "positions_list": list(sim_state["positions"].values()), "summary": {"equity": 500000.0}})
        return httpx.Response(200, json={"ok": True})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    tracer = ToolTraceRecorder()
    ord_res = place_order_op(
        st, auth, pc, tracer, seat, session_epoch=2, ts_code="688343.SH", side="BUY",
        thesis="双创大阳次日缩量回踩承接买点", stop_loss_1r=50.25, horizon="1-3d",
        playbook_id="N4", hypothesis_tag="N4 双创大阳次日反杀", qty=2300, price=52.34,
    )
    assert ord_res["playbook_id"] == "N4"
    assert ord_res["hypothesis_note"] == "N4 双创大阳次日反杀"
    assert ord_res["t1_overnight_unprotected"] is True

    # 首日 T+1 锁仓预挂 QUEUED_T1 成功，再次超额挂单被拒
    co_res = manage_cond_order_op(st, auth, pc, seat, action="add", session_epoch=2, ts_code="688343.SH", cond_type="stop_loss", side="SELL", qty=2300, trigger_price=48.68)
    assert co_res["cond_order"]["status"] == "QUEUED_T1"
    with pytest.raises(ArenaValidationError) as exc_over:
        manage_cond_order_op(st, auth, pc, seat, action="add", session_epoch=2, ts_code="688343.SH", cond_type="stop_loss", side="SELL", qty=100, trigger_price=48.50)
    assert exc_over.value.error_code == "insufficient_sellable_qty"

    # 更新未平仓持仓 stop_loss_1r 并落入 changelog
    upd_sl = manage_cond_order_op(st, auth, pc, seat, action="update_stop_1r", session_epoch=2, ts_code="688343.SH", trigger_price=48.68, note="按-7%铁律修正止损")
    assert upd_sl["old_stop_loss_1r"] == 50.25 and upd_sl["new_stop_loss_1r"] == 48.68
    assert sim_state["positions"]["688343.SH"]["stop_loss_1r"] == 48.68

    # tag_history 旁路映射把旧中文 logic_tag 归因到 N4（零原始流水修改）
    udir = sim_dir / "universes" / seat["sim_uid"]
    udir.mkdir(parents=True, exist_ok=True)
    raw_execs = [
        {"exec_id": "ex_014f00b99896", "order_id": "ord_20261225_535ff55d", "ts_code": "688343.SH", "side": "BUY", "qty": 2300, "price": 52.34, "fee": 36.0, "trade_date": "20261225", "logic_tag": "N4 双创大阳次日反杀"},
        {"exec_id": "ex_sell_1", "order_id": "ord_sell_1", "ts_code": "688343.SH", "side": "SELL", "qty": 2300, "price": 55.00, "fee": 60.0, "trade_date": "20261228"},
    ]
    (udir / "executions.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in raw_execs) + "\n", encoding="utf-8")
    manage_playbooks_op(st, auth, seat, action="tag_history", session_epoch=2, playbook_id="N4", order_id="ord_20261225_535ff55d", reason="补标688343到N4")
    pb_list = manage_playbooks_op(st, auth, seat, action="list")
    n4_row = next(p for p in pb_list["playbooks"] if p["playbook_id"] == "N4")
    assert n4_row["current_version_samples"] == 1
    assert n4_row["tagged_buy_fills"] == 1


def test_p22_p23_p12_batch_field_errors_epoch_direction_idempotent_resume_and_doc_example(tmp_path: Path) -> None:
    st = ArenaStorage(tmp_path / "agent_arena")
    auth = AuthManager(st)
    seat, tok = auth.create_seat("xt", "夏天")
    seat = st.mutate_seat("xt", lambda s: s.update({"status": "ONLINE", "session_epoch": 13, "bound_session": {"session_id": "sess_xt_1", "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True, "agent_id": "xt"}}))

    # 1. P2-3：provided > current -> epoch_invalid；provided < current -> session_superseded；均提示 session_epoch=13 且不诱导 resume
    err_hi = ArenaEpochConflictError(provided=14, current=13)
    assert err_hi.error_code == "epoch_invalid"
    assert "session_epoch=13" in err_hi.details["fix_hint"]
    err_lo = ArenaEpochConflictError(provided=12, current=13)
    assert err_lo.error_code == "session_superseded"
    assert "session_epoch=13" in err_lo.details["fix_hint"]

    # 2. P1-2：同一绑定会话省略 current_epoch 重复调用 arena_resume 保持幂等不递增 epoch
    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"ok": True})), base_url="http://test"))
    svc = ArenaService(st, auth, pc)
    r_idem = svc.arena_resume(tok)
    assert r_idem["session_epoch"] == 13 and r_idem["epoch_bumped"] is False
    r_force = svc.arena_resume(tok, force_rebind=True)
    assert r_force["session_epoch"] == 14 and r_force["epoch_bumped"] is True

    # 3. P2-2：manage_playbooks & arena_save_debrief 一次性收集返回全部 field_errors
    with pytest.raises(ArenaValidationError) as exc_pb:
        manage_playbooks_op(st, auth, st.get_seat("xt"), action="create", session_epoch=14, playbook_id="", target_regimes=["BAD"], entry_rule="短", exit_rule="短", default_risk_r=9.9)
    assert len(exc_pb.value.details["field_errors"]) >= 4

    with pytest.raises(ArenaValidationError) as exc_db:
        save_debrief_atomic_op(
            st, st.get_seat("xt"), session_epoch=14,
            card={"summary": ""},
            journal={"tomorrow_calls": [{"symbol": "", "planned_action": "随便买点", "trigger_cond": "环境翻多就买", "invalidation_price": -1}]},
        )
    f_names = {e["field"] for e in exc_db.value.details["field_errors"]}
    assert "card.summary" in f_names
    assert "journal.tomorrow_calls[0].planned_action" in f_names
    assert "journal.tomorrow_calls[0].trigger_cond" in f_names
    assert "journal.tomorrow_calls[0].invalidation_price" in f_names

    # 4. 文档示例可直接通过 validate_tomorrow_calls 服务端校验，且 manual 包含 playbooks_and_evolution
    ev_md = build_evening_debrief_ref_markdown(st.get_seat("xt"))
    m_start = ev_md.index("```json") + len("```json")
    m_end = ev_md.index("```", m_start)
    sample_payload = json.loads(ev_md[m_start:m_end].strip())
    checked_calls = validate_tomorrow_calls(sample_payload["journal"]["tomorrow_calls"])
    assert len(checked_calls) == 1 and checked_calls[0]["planned_action"] == "WATCH_ONLY"

    man = get_arena_manual_op(st.get_seat("xt"), topic="playbooks_and_evolution")
    assert man["ok"] is True and "tag_history" in man["content"]
