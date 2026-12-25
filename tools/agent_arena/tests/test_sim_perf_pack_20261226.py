# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_sim_perf_pack_20261226.py · 模拟盘（replay_* & dojo_*）极速推演、内联脉冲、PIT 防前视、盲测零泄密与 CLI batch 验收测试。"""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import types
from typing import Any
import urllib.error

import httpx
import pytest

from app.plugins.agent_arena.campaigns import render_campaign_exam_prompt
from tools.agent_arena import blind_mask as _bm, spectate_pacing as _pacing
from tools.agent_arena.auth import AuthManager
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.prompt_router import (
    build_companion_wake_prompt,
    build_exam_replay_ref_markdown,
    build_progressive_skill_markdown,
)
from tools.agent_arena.prompts import render_replay_exam_prompt
from tools.agent_arena.sdk_templates import build_python_sdk_code, get_arena_manual_op
from tools.agent_arena.service import ArenaService
from tools.agent_arena.sim_context_pack import (
    compact_dojo_session,
    compact_replay_reveal,
    compact_replay_session,
)
from tools.agent_arena.storage import ArenaStorage, estimate_tokens


def _build_perf_mock_panel() -> tuple[PanelClient, dict[str, Any]]:
    st: dict[str, Any] = {
        "replays": {},
        "universes": {},
        "dojos": {},
        "kline_calls": 0,
        "codeless_sector_and_leader": False,
    }

    daily_bars_fixture = [
        {"date": "20261124", "open": 92.0, "high": 94.0, "low": 91.0, "close": 93.0, "pct": 1.0, "volume": 100000},
        {"date": "20261125", "open": 93.0, "high": 95.0, "low": 92.5, "close": 94.0, "pct": 1.08, "volume": 110000},
        {"date": "20261126", "open": 94.0, "high": 96.0, "low": 93.0, "close": 95.0, "pct": 1.06, "volume": 120000},
        {"date": "20261127", "open": 95.0, "high": 97.5, "low": 94.0, "close": 96.0, "pct": 1.05, "volume": 130000},
        {"date": "20261128", "open": 96.0, "high": 99.0, "low": 95.5, "close": 98.0, "pct": 2.08, "volume": 150000},
        # 当日与未来日线（盘中 <15:00 绝不可混入 prev_5d_bars / support_5d / resistance_5d / ma5！）
        {"date": "20261201", "open": 100.0, "high": 109.8, "low": 88.2, "close": 108.0, "pct": 10.2, "volume": 500000},
        {"date": "20261202", "open": 108.0, "high": 118.8, "low": 77.0, "close": 118.8, "pct": 10.0, "volume": 600000},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if method == "POST" and path == "/api/p/sim/universes":
            uid = body.get("uid") or "live_u"
            st["universes"][uid] = {"uid": uid, "name": body.get("name"), "mode": "live_paper", "cash": 500000.0, "frozen_cash": 0.0, "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": []}
            return httpx.Response(200, json={"ok": True, "universe": st["universes"][uid]})

        if method == "GET" and path.startswith("/api/p/sim/universe/"):
            uid = path.rsplit("/", 1)[-1]
            if uid not in st["universes"]:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={"ok": True, "universe": st["universes"][uid], "positions_list": [], "executions": [], "decisions": [], "summary": {"equity": 500000.0}})

        if method == "POST" and path == "/api/p/sim/replay/start":
            uid = f"tm_perf_{len(st['replays']) + 1}"
            bps = [{"idx": i, "time": f"10:{i % 60:02d}", "kind": "pulse", "msg": f"历史异动断点记录 #{i} 详情文本填充" * 2} for i in range(45)]
            sess = {
                "uid": uid, "session_id": uid, "name": body.get("name") or "极速战役",
                "mode": "tm_campaign", "start_date": body["start_date"], "trade_date": body["start_date"], "as_of_date": body["start_date"],
                "sim_time": "08:30:00", "as_of_time": "08:30:00", "day_index": 1, "campaign_days": body.get("campaign_days", 2),
                "phase": "premarket", "phase_label": "盘前晨读", "revealed": False, "can_next_day": False,
                "equity": float(body.get("initial_cash", 500000.0)), "cash": float(body.get("initial_cash", 500000.0)),
                "market_value": 0.0, "return_pct": 0.0, "day_pnl_pct": 0.0, "position_count": 0,
                "positions": [], "cond_orders": [], "pending_orders": [],
                "watchlist": [{"code": "600519.SH", "name": "贵州茅台", "last": 98.0, "pct": 0.0}],
                "watchlist_codes": ["600519.SH"],
                "breakpoints": bps,
                "account": {"redundant_copy": True, "equity": 500000.0, "logs": ["x" * 120 for _ in range(15)]},
                "preload": {"cached_keys": [f"k_{i}" for i in range(40)]},
                "locked_plugins": ["fupan", "screener", "macro", "chips"],
                "day_history": [{"day_index": i, "pnl": i * 10} for i in range(15)],
            }
            st["replays"][uid] = sess
            st["universes"][uid] = {"uid": uid, "name": sess["name"], "mode": "tm_campaign", "trade_date": body["start_date"], "cash": sess["cash"], "frozen_cash": 0.0, "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": []}
            return httpx.Response(200, json={"ok": True, "session": sess})

        if method == "POST" and path == "/api/p/sim/replay/step":
            sess = st["replays"][body["session_id"]]
            sess["sim_time"] = sess["as_of_time"] = body.get("target_time") or "09:45:00"
            sess["phase"], sess["phase_label"] = "intraday", "盘中推演"
            return httpx.Response(200, json={"ok": True, "session": sess, "breakpoint_hit": False, "notice": f"推进至 {sess['sim_time']}", "events": [], "triggered_alerts": []})

        if method == "POST" and path == "/api/p/sim/replay/jump_anomaly":
            sess = st["replays"][body["session_id"]]
            sess["sim_time"] = sess["as_of_time"] = "10:15:00"
            anom = {"time": "10:15", "ts_code": "300750.SZ", "name": "宁德时代", "detail": "宁德时代(300750.SZ) 放量异动 +4.5%"}
            return httpx.Response(200, json={"ok": True, "found": True, "anomaly": anom, "notice": "跳转异动", "events": [], "session": sess})

        if method == "POST" and path == "/api/p/sim/replay/reveal":
            sess = st["replays"][body["session_id"]]
            sess["sim_time"] = sess["as_of_time"] = "15:00:00"
            sess["revealed"] = True
            sess["can_next_day"] = sess["day_index"] < sess["campaign_days"]
            rev = {
                "trade_date": sess["trade_date"],
                "left_pane": {
                    "day_pnl": 1500.0, "day_pnl_pct": 0.3, "violation_count": 0, "discipline_clean": True, "tilt_score": 5.0,
                    "today_executions": [{"exec_id": "ex_1", "order_id": "ord_1", "trade_date": sess["trade_date"], "sim_time": "09:45:00", "ts_code": "600519.SH", "name": "贵州茅台", "side": "BUY", "qty": 100, "price": 100.5, "extra_blob": "z" * 400}],
                    "today_decisions": [{"trade_date": sess["trade_date"], "sim_time": "09:45:00", "ts_code": "600519.SH", "action": "ORDER", "side": "BUY", "note": "盘口承接极佳" * 30}],
                    "postmortem_markdown": "# 初始资金 500000 / 当前权益 501500\n" + ("复盘正文段落明细" * 350),
                },
                "right_pane": {"daily_review": "市场长篇复盘纪要" * 300},
            }
            sess["reveal_data"] = rev
            return httpx.Response(200, json={"ok": True, "session": sess, "reveal": rev, "notice": "收盘破壁完成"})

        if method == "POST" and path == "/api/p/sim/replay/next_day":
            sess = st["replays"][body["session_id"]]
            sess["day_index"] += 1
            sess["trade_date"] = sess["as_of_date"] = "20261202"
            sess["sim_time"] = sess["as_of_time"] = "08:30:00"
            sess["revealed"] = False
            sess["can_next_day"] = False
            return httpx.Response(200, json={"ok": True, "session": sess, "roll_result": {"unlocked": 1}, "notice": "进入第 2 日"})

        if path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-12-01", "asof": "2026-12-01 09:45:00", "phase": "MORNING", "amv": 1.5e13, "amv_pct": 0.65, "regime": {"state": "进攻"}, "position_cap": {"final_pct": 75}, "breadth": {"up": 3400, "down": 1500, "limit_up": 68, "limit_down": 4}})
        if path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"ok": True, "asof": "20261201", "score": 68.0, "stage": "升温", "zt_count_prev_day": 62, "max_lianban_prev_day": 6})
        if path == "/api/panic":
            return httpx.Response(200, json={"ok": True, "asof": "2026-12-01 09:45:00", "value": 32.0, "state": "温和"})
        if path == "/api/p/sector/mainline":
            if st["codeless_sector_and_leader"]:
                return httpx.Response(200, json={"asof": "2026-12-01", "sectors": [{"code": "", "name": "航运港口", "grade": "S", "mainline_score": 93.0, "pct": 4.2, "leaders": [{"name": "中远海控", "pct": 8.5}, {"code": "601919.SH", "name": "中远海能", "pct": 7.1}]}]})
            return httpx.Response(200, json={"asof": "2026-12-01", "sectors": [{"code": "886008.TI", "name": "白酒", "l1": "食品饮料", "grade": "S", "mainline_score": 91.0, "pct": 3.1, "leaders": [{"code": "600519.SH", "name": "贵州茅台", "pct": 2.5}]}]})
        if path == "/api/p/sector/rank":
            return httpx.Response(200, json={"date": "2026-12-01", "rows": []})
        if path.startswith("/api/p/kline/bars/"):
            st["kline_calls"] += 1
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "bars": daily_bars_fixture})
        if path.startswith("/api/p/kline/quote5/"):
            code = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"code": code, "ok": True, "last": 100.5, "pre_close": 98.0, "change_pct": 2.55, "high": 101.2, "low": 99.1, "limit_up": 107.8, "limit_down": 88.2, "quote_time": "09:45:00", "bids": [{"price": 100.4, "vol": 45}], "asks": [{"price": 100.6, "vol": 32}], "stats": {"vol_ratio": 1.85}, "fresh": True})
        if path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": body.get("ts_code"), "last": 100.5, "limit_up": 107.8, "limit_down": 88.2, "fresh": True}})
        if method == "POST" and path.startswith("/api/p/sim/universe/") and path.endswith("/order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/order", 1)[0]
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "needs_confirm": False, "execution": {"ts_code": body["ts_code"], "side": body["side"], "qty": 100, "price": body.get("price") or 100.5}, "order": {"order_id": "ord_perf_1"}, "universe": st["universes"][uid]})

        if method == "POST" and path == "/api/p/sim/dojo/start":
            duid = f"dojo_perf_{len(st['dojos']) + 1}"
            if body.get("scenario") == "mainline_seat":
                cands = [
                    {
                        "candidate_id": f"cand_{ci}", "label": f"候选-{ci}",
                        "mini_bars": [{"day_index": d, "day_label": f"D-{d:02d}", "o": 10.0 + d * 0.1, "h": 10.3 + d * 0.1, "l": 9.8 + d * 0.1, "c": 10.1 + d * 0.1, "v": 50000 + d * 100, "extra_noise": "pad" * 8} for d in range(25, 0, -1)],
                    }
                    for ci in range(1, 7)
                ]
                sess_d = {"uid": duid, "scenario": "mainline_seat", "multi_stock": True, "step_idx": 0, "target_days": 5, "cash": 500000.0, "equity": 500000.0, "candidates": cands}
            else:
                bars_240 = [{"day_index": d, "time": f"D{d:03d}", "open": 20.0 + d * 0.05, "high": 20.5 + d * 0.05, "low": 19.6 + d * 0.05, "close": 20.2 + d * 0.05, "volume": 120000 + d * 50, "ma5": 20.1, "ma10": 19.9, "ma20": 19.5} for d in range(1, 241)]
                ibars_60 = [{"time": f"09:{30 + (i % 30):02d}", "open": 32.0, "high": 32.3, "low": 31.9, "close": 32.1, "volume": 3500} for i in range(60)]
                sess_d = {"uid": duid, "scenario": body.get("scenario"), "multi_stock": False, "step_idx": 0, "target_days": 5, "cash": 500000.0, "equity": 500000.0, "bars": bars_240, "intraday_bars": ibars_60}
            st["dojos"][duid] = sess_d
            return httpx.Response(200, json={"ok": True, "uid": duid, "session": sess_d})

        if method == "POST" and path.startswith("/api/p/sim/dojo/") and path.endswith("/step"):
            duid = path.split("/api/p/sim/dojo/", 1)[1].split("/step", 1)[0]
            sess_d = st["dojos"][duid]
            sess_d["step_idx"] += 1
            return httpx.Response(200, json={"ok": True, "events": [], "session": sess_d})

        if method == "POST" and path.startswith("/api/p/sim/dojo/") and path.endswith("/order"):
            duid = path.split("/api/p/sim/dojo/", 1)[1].split("/order", 1)[0]
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "allocations": body.get("allocations"), "session": st["dojos"][duid]})

        if method == "POST" and path.startswith("/api/p/sim/dojo/") and path.endswith("/reveal"):
            duid = path.split("/api/p/sim/dojo/", 1)[1].split("/reveal", 1)[0]
            return httpx.Response(200, json={"ok": True, "reveal": {"grade": "A", "score": 91}, "session": st["dojos"][duid]})

        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    client = PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=4.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )
    return client, st


def test_replay_session_and_reveal_compaction_and_lossless_fallback(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _build_perf_mock_panel()
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("slim_cat", "瘦身猫")
    svc.arena_checkin(tok)

    full_res = svc.replay_start(tok, session_epoch=1, start_date="20261201", campaign_days=2, compact=False, include_pulse=False)
    raw_sess = full_res["session"]
    slim_sess = compact_replay_session(raw_sess, compact=True)
    raw_tok = estimate_tokens(raw_sess)
    slim_tok = estimate_tokens(slim_sess)

    assert slim_tok < raw_tok * 0.25, f"session 未显著瘦身: {slim_tok} vs {raw_tok}"
    for dropped in ("breakpoints", "account", "preload", "locked_plugins", "session_id", "as_of_date", "as_of_time"):
        assert dropped not in slim_sess
    for kept in ("uid", "trade_date", "sim_time", "day_index", "campaign_days", "equity", "cash", "positions", "watchlist"):
        assert kept in slim_sess
    assert len(slim_sess["day_history"]) == 10
    assert compact_replay_session(raw_sess, compact=False)["breakpoints"] == raw_sess["breakpoints"]

    rev_slim = svc.replay_reveal(tok, session_epoch=1, compact=True)
    assert "reveal_data" not in rev_slim["session"]
    assert rev_slim["reveal"]["left_pane"]["today_executions"][0]["trade_date"] == "20261201"
    assert "extra_blob" not in rev_slim["reveal"]["left_pane"]["today_executions"][0]
    assert len(rev_slim["reveal"]["left_pane"]["postmortem_markdown"]) < 2100
    assert rev_slim["reveal"]["left_pane"]["postmortem_markdown"].startswith("# 初始资金 500000 / 当前权益 501500")
    assert len(compact_replay_reveal(mock["replays"][full_res["replay_uid"]]["reveal_data"], compact=False)["left_pane"]["postmortem_markdown"]) > 2500


def test_replay_inline_pulse_pit_safety_focus_codes_and_pause_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _build_perf_mock_panel()
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("pit_cat", "防前视猫")
    svc.arena_checkin(tok)

    started = svc.replay_start(tok, session_epoch=1, start_date="20261201", campaign_days=2)
    pulse0 = started["pulse"]
    assert pulse0["market"]["up"] == 3400 and pulse0["market"]["emotion_score"] == 68.0
    assert pulse0["top_sectors"][0]["name"] == "白酒"
    fq0 = pulse0["focus_quotes"][0]
    assert fq0["ts_code"] == "600519.SH"
    # 08:30 盘前绝不可混入当日 20261201（high=109.8/low=88.2）或次日 20261202（high=118.8/low=77.0）未收盘日线！
    assert [b["date"] for b in fq0["prev_5d_bars"]] == ["20261124", "20261125", "20261126", "20261127", "20261128"]
    assert fq0["support_5d"] == pytest.approx(91.0)
    assert fq0["resistance_5d"] == pytest.approx(99.0)
    assert fq0["ma5"] == pytest.approx((93 + 94 + 95 + 96 + 98) / 5.0)

    # 盘中 09:45 传入 focus_codes=["000001.SZ"]：显式 focus_codes 附带 prev_5d_bars，自动自选股仅保留数值锚点省流
    stepped = svc.replay_step(tok, session_epoch=1, minutes=15, focus_codes=["000001.SZ"], thought="聚焦平安银行开盘承接")
    fqs = {q["ts_code"]: q for q in stepped["pulse"]["focus_quotes"]}
    assert "prev_5d_bars" in fqs["000001.SZ"]
    assert "prev_5d_bars" not in fqs["600519.SH"]
    assert all(b["date"] < "20261201" for b in fqs["000001.SZ"]["prev_5d_bars"])

    # 跳异动自动将异动标的 300750.SZ 纳入 focus_quotes
    jmp = svc.replay_jump_anomaly(tok, session_epoch=1, thought="捕捉盘中异动脉冲")
    assert any(q["ts_code"] == "300750.SZ" for q in jmp["pulse"]["focus_quotes"])

    # 主人暂停观战时跳过 pulse 拉取，零额外后端请求
    import time as _time
    monkeypatch.setattr(_pacing, "DEFAULT_PAUSE_WAIT_SEC", 0.05)
    cpath = _pacing.control_path(storage, "pit_cat")
    cpath.parent.mkdir(parents=True, exist_ok=True)
    cpath.write_text(json.dumps({"spectate_active": True, "paused": True, "viewer_heartbeat_ts": _time.time()}), encoding="utf-8")
    k_before = mock["kline_calls"]
    paused_res = svc.replay_step(tok, session_epoch=1, minutes=15)
    assert paused_res["paused_by_viewer"] is True and "pulse" not in paused_res
    assert mock["kline_calls"] == k_before


def test_blind_and_semi_blind_inline_pulse_zero_leak_and_1step_order(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _build_perf_mock_panel()
    mock["codeless_sector_and_leader"] = True
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("blind_cat", "双盲猎手")
    svc.arena_checkin(tok)

    started = svc.replay_start(tok, session_epoch=1, start_date="20261201", campaign_days=2, blind_mode=True)
    raw_dump = json.dumps(started, ensure_ascii=False)
    for secret in ("600519", "贵州茅台", "航运港口", "中远海控", "中远海能", "601919", "20261201", "2026-12-01", "20261128"):
        assert secret not in raw_dump, f"盲测开局 pulse 泄露真名/代码/日期: {secret}"
    assert started["pulse"]["top_sectors"][0]["name"].startswith("SEC-")

    # 用 STK-A + 新代码 000001.SZ 步进，并测试无需额外 get_stock_brief 直接 1 步下单通过证据审计
    step_res = svc.replay_step(tok, session_epoch=1, minutes=15, focus_codes=["STK-A", "000001.SZ"])
    q_codes = [q["ts_code"] for q in step_res["pulse"]["focus_quotes"]]
    assert "STK-A" in q_codes
    new_alias = next(c for c in q_codes if c != "STK-A")

    ok_order = svc.place_order(
        tok, session_epoch=1, ts_code=new_alias, side="BUY", qty=100, price=100.5,
        stop_loss_1r=95.0, horizon="1-3d", thesis="主线分时承接扎实且突破近五日压力位确认买点",
    )
    assert ok_order["ok"] is True
    assert ok_order["evidence_audit"]["hallucinated"] is False

    # 若在未查 F10 的情况下编造 ROE/PE 估值，依然严格抓出 HALLUCINATED_REASON
    bad_order = svc.place_order(
        tok, session_epoch=1, ts_code=new_alias, side="BUY", qty=100, price=100.5,
        stop_loss_1r=95.0, horizon="1-3d", thesis="该公司ROE高达25%且PE估值处于历史极低分位",
    )
    assert bad_order["evidence_audit"]["hallucinated"] is True
    assert "HALLUCINATED_REASON" in bad_order["evidence_audit"]["flags"]

    # 半盲模式（semi_blind=True）下，focus_quotes 的 bid1/ask1/support_5d/resistance_5d/ma5/prev_5d_bars 全部按基准价 100 归一化
    semi_spec = _bm.create_blind_spec("tm_semi", "20261201", semi_blind=True)
    masked_q = _bm.mask_payload(semi_spec, {
        "ts_code": "600519.SH", "pre_close": 200.0, "last": 210.0, "bid1": 209.8, "ask1": 210.2,
        "support_5d": 190.0, "resistance_5d": 220.0, "ma5": 200.0,
        "prev_5d_bars": [{"date": "20261128", "open": 196.0, "high": 204.0, "low": 194.0, "close": 200.0}],
    })
    assert masked_q["last"] == pytest.approx(105.0)
    assert masked_q["bid1"] == pytest.approx(104.9)
    assert masked_q["support_5d"] == pytest.approx(95.0)
    assert masked_q["prev_5d_bars"][0]["close"] == pytest.approx(100.0)
    assert masked_q["prev_5d_bars"][0]["date"] != "20261128"


def test_dojo_compact_csv_and_incremental_tail_90pct_token_drop(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, _ = _build_perf_mock_panel()
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("dojo_cat", "道场猫")
    svc.arena_checkin(tok)

    # 1. 单票 240 根日线 + 60 根分时：开局 35 根 CSV，步进/下单仅传 5 根增量尾部，省流 > 90%
    dj_full = svc.dojo_start_blind(tok, session_epoch=1, scenario="high_fade", compact=False)
    dj_start = svc.dojo_start_blind(tok, session_epoch=1, scenario="high_fade", compact=True)
    duid = dj_start["dojo_uid"]
    assert dj_start["session"]["bars_total_count"] == 240
    assert dj_start["session"]["bars_csv"]["count"] == 35
    assert len(dj_start["session"]["bars"]) == 5

    dj_step = svc.dojo_step(tok, session_epoch=1, dojo_uid=duid)
    full_tok = estimate_tokens(dj_full["session"])
    step_tok = estimate_tokens(dj_step["session"])
    assert step_tok < full_tok * 0.10, f"道场步进未达到 90% 省流: {step_tok} vs {full_tok}"
    assert dj_step["session"]["bars_tail_csv"]["count"] == 5
    assert len(dj_step["session"]["bars"]) == 3

    # 2. 主线多票（mainline_seat）：开局保留升序 mini_bars[0].day_index==1，步进省略历史 mini_bars 仅留 latest_bar
    ml_start = svc.dojo_start_blind(tok, session_epoch=1, scenario="mainline_seat")
    ml_uid = ml_start["dojo_uid"]
    assert ml_start["session"]["candidates"][0]["mini_bars"][0]["day_index"] == 1
    ml_step = svc.dojo_step(tok, session_epoch=1, dojo_uid=ml_uid)
    c0 = ml_step["session"]["candidates"][0]
    assert c0["mini_bars_omitted"] is True and "mini_bars" not in c0 and c0["latest_bar"]["day_index"] == 25
    assert estimate_tokens(ml_step["session"]) < estimate_tokens(compact_dojo_session(ml_start["session"], compact=False)) * 0.30


def test_sdk_batch_cli_fast_path_partial_receipt_and_prompt_sop(tmp_path: Path) -> None:
    seat = {"agent_id": "xiaoqiao", "name": "小乔", "sim_uid": "arena_xiaoqiao"}
    sdk_src = build_python_sdk_code(seat, http_base="http://127.0.0.1:8819")
    mod = types.ModuleType("arena_client_test_mod")
    mod.__dict__["__file__"] = str(tmp_path / "scripts" / "arena_client.py")
    exec(compile(sdk_src, "arena_client.py", "exec"), mod.__dict__)

    (tmp_path / "scripts").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".arena_secret.json").write_text(json.dumps({"agent_id": "xiaoqiao", "base_url": "http://127.0.0.1:8819", "token": "tok_test"}), encoding="utf-8")

    call_log: list[tuple[str, dict[str, Any]]] = []

    def fake_call(self_cli: Any, tool_name: str, **kwargs: Any) -> dict[str, Any]:
        call_log.append((tool_name, kwargs))
        if tool_name == "fail_http_400":
            raise mod.ArenaAPIError(400, {"ok": False, "error": "invalid_cond_type", "message": "非法条件单类型"})
        if tool_name == "fail_rejected":
            return {"ok": False, "status": "REJECTED", "match_code": "INSUFFICIENT_CASH", "message": "资金不足"}
        return {"ok": True, "tool": tool_name, "echo": kwargs}

    mod.ArenaClient.call = fake_call

    # 1. 合法 batch（支持嵌套 args 与扁平参数混写）
    buf_ok = io.StringIO()
    with contextlib.redirect_stdout(buf_ok):
        rc_ok = mod._cli_main(["batch", json.dumps([
            {"tool": "place_order", "args": {"session_epoch": 1, "ts_code": "600036.SH", "side": "BUY", "qty": 100}},
            {"tool": "manage_cond_order", "action": "add", "ts_code": "600036.SH", "cond_type": "stop_loss", "trigger_price": 32.5},
        ])])
    assert rc_ok == 0
    out_ok = json.loads(buf_ok.getvalue())
    assert out_ok["ok"] is True and out_ok["completed_count"] == 2 and len(call_log) == 2

    # 2. 单次 batch 严禁包含 >1 个推进时钟工具
    buf_err = io.StringIO()
    with contextlib.redirect_stderr(buf_err):
        rc_clk = mod._cli_main(["batch", json.dumps([
            {"tool": "replay_step", "args": {"session_epoch": 1, "minutes": 15}},
            {"tool": "replay_step", "args": {"session_epoch": 1, "minutes": 15}},
        ])])
    assert rc_clk == 1 and "multiple_clock_steps_forbidden" in buf_err.getvalue()

    # 3. 中途第 2 步报错（HTTP 400 或 HTTP 200 ok=False）时，stdout 完整打印第 1 步已成功回执 + stopped_at=1，返回码=1 防重单
    for fail_tool in ("fail_http_400", "fail_rejected"):
        buf_part = io.StringIO()
        with contextlib.redirect_stdout(buf_part):
            rc_part = mod._cli_main(["batch", json.dumps([
                {"tool": "place_order", "args": {"ts_code": "600519.SH", "qty": 100}},
                {"tool": fail_tool, "args": {"ts_code": "600519.SH"}},
                {"tool": "get_account_state"},
            ])])
        assert rc_part == 1
        part_doc = json.loads(buf_part.getvalue())
        assert part_doc["ok"] is False and part_doc["completed_count"] == 1 and part_doc["stopped_at"] == 1
        assert part_doc["results"][0]["tool"] == "place_order" and part_doc["results"][0]["ok"] is True

    # 4. 技能文档、说明书与唤醒提示词一致性校验（SKILL.md <= 55 行，且全部涵盖 pulse + focus_codes + batch）
    sk_md = build_progressive_skill_markdown(seat)
    assert len(sk_md.splitlines()) <= 55 and "batch" in sk_md
    exam_md = build_exam_replay_ref_markdown(seat)
    assert "pulse" in exam_md and "focus_codes" in exam_md and "batch" in exam_md
    p1 = render_replay_exam_prompt(seat, start_date="20261201", blind_mode=True)
    p2 = render_campaign_exam_prompt(seat, start_date="20261201", blind_mode=True)
    w_prompt = build_companion_wake_prompt(seat, {"prompt_kind": "campaign_wake", "exam_prompt": p2})
    for txt in (p1, p2, w_prompt):
        assert "pulse" in txt and "focus_codes" in txt and "batch" in txt and "arena_tok_" not in txt
    assert "真实股价" in p2

    manual_doc = get_arena_manual_op(seat, topic="exam_and_dojo")
    assert manual_doc["ok"] is True and "focus_codes" in manual_doc["content"] and "bars_tail_csv" in manual_doc["content"]


def test_hana_blind_review_regressions_p0_p1_p2(tmp_path: Path) -> None:
    from tools.agent_arena.sim_context_pack import _hm5
    from tools.agent_arena.validators import ToolTraceRecorder, check_evidence_fingerprint

    # P0: 单数字小时 "9:45:00" / "9:45" 正确解析为 "09:45" (< "15:00")，严防盘中混入当日未收盘日线
    assert _hm5("9:45:00") == "09:45"
    assert _hm5("9:45") == "09:45"
    assert _hm5("15:00:00") == "15:00"

    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _build_perf_mock_panel()
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("rev_cat", "审查猫")
    svc.arena_checkin(tok)
    svc.replay_start(tok, session_epoch=1, start_date="20261201", campaign_days=2)
    s_945 = svc.replay_step(tok, session_epoch=1, target_time="9:45:00", focus_codes=["000001.SZ"])
    fq_945 = next(q for q in s_945["pulse"]["focus_quotes"] if q["ts_code"] == "000001.SZ")
    assert all(b["date"] < "20261201" for b in fq_945["prev_5d_bars"])
    assert fq_945["resistance_5d"] == pytest.approx(99.0)  # 绝不被当日 109.8 污染

    # P2-C: compact=False 无损保留 session.reveal_data，compact=True 显式标注 *_total / *_truncated
    rev_full = svc.replay_reveal(tok, session_epoch=1, compact=False)
    assert "reveal_data" in rev_full["session"]
    big_rev = {
        "left_pane": {
            "today_executions": [{"exec_id": f"e{i}", "trade_date": "20261201"} for i in range(20)],
            "today_decisions": [{"trade_date": "20261201", "action": "PASS"} for i in range(18)],
            "postmortem_markdown": "复盘" * 1200,
        },
        "right_pane": {"daily_review": "纪要" * 700},
    }
    c_rev = compact_replay_reveal(big_rev, compact=True)
    assert c_rev["left_pane"]["today_executions_total"] == 20 and c_rev["left_pane"]["today_executions_truncated"] is True
    assert c_rev["left_pane"]["today_decisions_total"] == 18 and c_rev["left_pane"]["today_decisions_truncated"] is True
    assert c_rev["left_pane"]["postmortem_truncated"] is True and c_rev["right_pane"]["daily_review_truncated"] is True

    # P2-A:① "PS: 尾盘再看" 不误判 F10；淘汰候选股 B 已查 F10 时写 PE 理由不误伤目标股 A；② 100 步 pulse 合并不冲刷早期 F10 证据
    tr = ToolTraceRecorder(max_per_session=80)
    tr.record("rev_cat", 1, tool="get_stock_brief", ts_codes=["000001.SZ", "600519.SH"], sections=["f10", "bars", "quote5"])
    for i in range(100):
        tr.record("rev_cat", 1, tool="replay_inline_pulse", ts_codes=[f"6000{i % 50:02d}.SH"], sections=["quote5", "bars"])
    snap = tr.snapshot("rev_cat", 1)
    assert len(snap) == 2  # replay_inline_pulse 合并为单槽，早期 get_stock_brief F10 记录完好保留
    ev_ok = check_evidence_fingerprint(
        thesis="放量突破五日压力位确认买点；PS: 尾盘若炸板次日止损；公司ROE稳健",
        rejected_candidates=[{"ts_code": "000001.SZ", "reason": "PE市盈率偏高弹性不及龙头"}],
        trace_records=snap, ts_code="600519.SH", side="BUY",
    )
    assert ev_ok["hallucinated"] is False

    tr2 = ToolTraceRecorder()
    tr2.record("rev_cat", 2, tool="replay_inline_pulse", ts_codes=["600519.SH"], sections=["quote5", "bars"])
    tr2.record("rev_cat", 2, tool="get_stock_brief", ts_codes=["000001.SZ"], sections=["f10", "quote5"])
    ev_rej_ok = check_evidence_fingerprint(
        thesis="主线分时突破前高承接有力；ps：严格守住止损位",
        rejected_candidates=[{"ts_code": "000001.SZ", "reason": "PE估值过高先淘汰"}],
        trace_records=tr2.snapshot("rev_cat", 2), ts_code="600519.SH", side="BUY",
    )
    assert ev_rej_ok["hallucinated"] is False

    # P2-B: semi_blind 首次仅见 avg_cost 时不锁死错误基准，后续见到 pre_close 自动锁定正规基准价
    semi = _bm.create_blind_spec("tm_s2", "20261201", semi_blind=True)
    _ = _bm.mask_payload(semi, {"ts_code": "600519.SH", "avg_cost": 50.0})
    m2 = _bm.mask_payload(semi, {"ts_code": "600519.SH", "pre_close": 100.0, "last": 105.0})
    assert m2["pre_close"] == pytest.approx(100.0) and m2["last"] == pytest.approx(105.0)

    # P1: batch 中途触发 ArenaSeatPausedError 时，向 stdout 输出含 stopped_at 与已完成步骤回执的 JSON 并返回码 3
    seat = {"agent_id": "xiaoqiao", "name": "小乔", "sim_uid": "arena_xiaoqiao"}
    mod = types.ModuleType("arena_cli_pause_mod")
    mod.__dict__["__file__"] = str(tmp_path / "scripts" / "arena_client.py")
    exec(compile(build_python_sdk_code(seat), "arena_client.py", "exec"), mod.__dict__)
    (tmp_path / "scripts").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".arena_secret.json").write_text(json.dumps({"agent_id": "xiaoqiao", "token": "tok_p"}), encoding="utf-8")

    def fake_pause_call(self_cli: Any, tool_name: str, **kwargs: Any) -> dict[str, Any]:
        if tool_name == "manage_cond_order":
            raise mod.ArenaSeatPausedError(403, {"ok": False, "error": "seat_paused", "message": "席位已暂停休战"})
        return {"ok": True, "order_id": "ord_filled_1"}

    mod.ArenaClient.call = fake_pause_call
    buf_p = io.StringIO()
    with contextlib.redirect_stdout(buf_p):
        rc_p = mod._cli_main(["batch", json.dumps([
            {"tool": "place_order", "args": {"ts_code": "600519.SH"}},
            {"tool": "manage_cond_order", "args": {"action": "add"}},
        ])])
    assert rc_p == 3
    p_doc = json.loads(buf_p.getvalue())
    assert p_doc["paused"] is True and p_doc["completed_count"] == 1 and p_doc["stopped_at"] == 1
    assert p_doc["results"][0]["result"]["order_id"] == "ord_filled_1"

