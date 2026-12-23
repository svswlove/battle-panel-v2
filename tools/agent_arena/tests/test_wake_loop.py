# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_wake_loop.py · 外置哨兵 --loop 调度器隔离单测。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from tools.agent_arena.auth import AuthManager
from tools.agent_arena.storage import ArenaStorage, TZ_SH, estimate_tokens
from tools.agent_arena.wake_loop import (
    WAKE_TOKEN_BUDGET,
    build_wake_packet,
    deliver_wake,
    evaluate_rule,
    is_pulse_window,
    is_trading_window,
    run_once,
)


class _FakePanel:
    def __init__(
        self,
        *,
        stocks: dict[str, dict[str, Any]] | None = None,
        sectors: dict[str, Any] | None = None,
        account: dict[str, Any] | None = None,
        market: dict[str, Any] | None = None,
    ) -> None:
        self.stocks = stocks or {}
        self.sectors = sectors or {"mainline_top": [], "rank_top": []}
        self.account = account or {"universe": {"cash": 100000.0, "realized_pnl": 0.0}, "positions_list": []}
        self.market = market or {"latest": {"trade_date": "20261217", "amv_regime": "BULL", "position_cap_pct": 80, "emotion_score": 68, "panic_state": "CALM"}}

    def get_market_overview(self) -> dict[str, Any]:
        return self.market

    def get_sector_leaders(self, *, level: str = "L2", top_n: int = 8, sector_code: str | None = None) -> dict[str, Any]:
        return self.sectors

    def get_stock_brief(self, ts_code: str, *, daily_limit: int = 30, include_news: bool = True, style_profile: str = "balanced") -> dict[str, Any]:
        return self.stocks.get(ts_code, {})

    def get_universe_detail(self, sim_uid: str) -> dict[str, Any]:
        return self.account


def _online_seat(storage: ArenaStorage, agent_id: str = "cat1", *, ap_budget: int = 6, transport: str = "inbox_only") -> dict[str, Any]:
    auth = AuthManager(storage)
    seat, _ = auth.create_seat(agent_id, "狙击猫", ap_daily_budget=ap_budget, wake_transport=transport)
    return storage.mutate_seat(agent_id, lambda s: s.update({"status": "ONLINE", "session_epoch": 1, "ap_date": "20261217", "ap_used_today": 0}))


def test_trading_window_and_six_rule_types() -> None:
    assert is_trading_window(_dt.datetime(2026, 12, 17, 9, 30, tzinfo=TZ_SH)) is True
    assert is_trading_window(_dt.datetime(2026, 12, 17, 12, 0, tzinfo=TZ_SH)) is False
    assert is_trading_window(_dt.datetime(2026, 12, 19, 10, 0, tzinfo=TZ_SH)) is False  # Saturday

    now = _dt.datetime(2026, 12, 17, 10, 30, tzinfo=TZ_SH)
    brief = {
        "quote": {"last": 12.80, "change_pct": 5.2, "fresh": True, "quote_time": "10:30:00", "stats": {"vol_ratio": 3.4}, "bids": [[12.79, 100]], "asks": [[12.80, 80]]},
        "latest": {"last": 12.80, "change_pct": 5.2, "fresh": True},
    }
    sec = {"mainline_top": [{"code": "885728", "name": "人工智能", "pct": 3.8, "grade": "S"}], "rank_top": []}

    assert evaluate_rule({"rule_id": "r1", "type": "price_above", "ts_code": "000001.SZ", "threshold": 12.5}, now_dt=now, stock_brief=brief)[0] is True
    assert evaluate_rule({"rule_id": "r2", "type": "price_below", "ts_code": "000001.SZ", "threshold": 12.0}, now_dt=now, stock_brief=brief)[0] is False
    assert evaluate_rule({"rule_id": "r3", "type": "pct_change", "ts_code": "000001.SZ", "threshold": 5.0}, now_dt=now, stock_brief=brief)[0] is True
    assert evaluate_rule({"rule_id": "r4", "type": "volume_spike", "ts_code": "000001.SZ", "threshold": 2.5}, now_dt=now, stock_brief=brief)[0] is True
    assert evaluate_rule({"rule_id": "r5", "type": "sector_move", "sector_code": "885728", "threshold": 3.0}, now_dt=now, sector_doc=sec)[0] is True
    assert evaluate_rule({"rule_id": "r6", "type": "schedule_time", "at": "10:15", "note": "盘中巡检"}, now_dt=now)[0] is True


def test_fixed_pulses_dedup_and_ap_exhaustion_sleeping(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path)
    _online_seat(storage, "cat1", ap_budget=2)
    storage.save_wake_rules("cat1", [
        {"rule_id": "r_intraday_1", "type": "price_above", "ts_code": "000001.SZ", "threshold": 12.0, "enabled": True},
        {"rule_id": "r_intraday_2", "type": "price_above", "ts_code": "600519.SH", "threshold": 1500.0, "enabled": True},
        {"rule_id": "r_intraday_3", "type": "price_above", "ts_code": "300750.SZ", "threshold": 200.0, "enabled": True},
    ])
    panel = _FakePanel(stocks={
        "000001.SZ": {"quote": {"last": 12.8, "change_pct": 3.0, "fresh": True}, "latest": {"last": 12.8}},
        "600519.SH": {"quote": {"last": 1520.0, "change_pct": 1.5, "fresh": True}, "latest": {"last": 1520.0}},
        "300750.SZ": {"quote": {"last": 210.0, "change_pct": 4.2, "fresh": True}, "latest": {"last": 210.0}},
    })

    # 08:30 早于定时脉冲窗口，直接休市跳过
    assert is_pulse_window(_dt.datetime(2026, 12, 17, 8, 30, tzinfo=TZ_SH)) is False
    r_early = run_once(storage, panel, now=_dt.datetime(2026, 12, 17, 8, 30, tzinfo=TZ_SH), include_fixed_pulses=True)
    assert r_early.get("skipped") == "off_trading_hours"

    # 09:01 盘前晨读脉冲放行（此时尚未进入 09:15 行情窗口，个股行情哨兵静音，且固定脉冲免扣 AP）
    t0901 = _dt.datetime(2026, 12, 17, 9, 1, tzinfo=TZ_SH)
    r0901 = run_once(storage, panel, now=t0901, include_fixed_pulses=True)
    assert [h["rule_id"] for h in r0901["hits"]] == ["pulse_0900"]
    assert r0901["hits"][0]["ap_exempt"] is True
    assert storage.get_seat("cat1")["ap_used_today"] == 0

    # 同日重复扫描 09:01 不重复触发
    assert run_once(storage, panel, now=t0901, include_fixed_pulses=True)["hits"] == []

    # 09:26 同 Tick 合并触发 09:25 竞价快决脉冲 + 盘中价格哨兵（整个 Tick 仅扣 1 AP）
    t0926 = _dt.datetime(2026, 12, 17, 9, 26, tzinfo=TZ_SH)
    r0926 = run_once(storage, panel, now=t0926, include_fixed_pulses=True)
    hit_ids = set(r0926["hits"][0]["rule_ids"])
    assert {"pulse_0925", "r_intraday_1", "r_intraday_2", "r_intraday_3"} <= hit_ids
    assert storage.get_seat("cat1")["ap_used_today"] == 1

    # 再加一条扣费哨兵消耗第 2/2 AP -> SLEEPING
    storage.save_wake_rules("cat1", [
        {"rule_id": "r_intraday_4", "type": "price_above", "ts_code": "000001.SZ", "threshold": 12.0, "enabled": True},
    ])
    r0927 = run_once(storage, panel, now=_dt.datetime(2026, 12, 17, 9, 27, tzinfo=TZ_SH), include_fixed_pulses=True)
    assert "r_intraday_4" in r0927["hits"][0]["rule_ids"]
    seat_after = storage.get_seat("cat1")
    assert seat_after is not None and seat_after["status"] == "SLEEPING" and seat_after["ap_used_today"] == 2

    # 12:31 午间休市与 21:20 晚间深度复盘：即使盘中机动 AP 已耗尽（SLEEPING），免扣 AP 固定脉冲依然准点送达
    r1231 = run_once(storage, panel, now=_dt.datetime(2026, 12, 17, 12, 31, tzinfo=TZ_SH), include_fixed_pulses=True)
    assert [h["rule_id"] for h in r1231["hits"]] == ["pulse_1230"]
    r1441 = run_once(storage, panel, now=_dt.datetime(2026, 12, 17, 14, 41, tzinfo=TZ_SH), include_fixed_pulses=True)
    assert r1441["hits"][0]["rule_id"] == "pulse_1440"
    # S6 接管 21:00 复盘，21:15 不再重复触发旧 pulse_2115（未绑定专属会话时不发 21:00 唤醒）
    r2120 = run_once(storage, panel, now=_dt.datetime(2026, 12, 17, 21, 20, tzinfo=TZ_SH), include_fixed_pulses=True)
    assert "pulse_2115" not in [h["rule_id"] for h in r2120["hits"]]

    # 跨日自动重置 AP 并恢复 ONLINE
    next_day = _dt.datetime(2026, 12, 18, 9, 26, tzinfo=TZ_SH)
    r_next = run_once(storage, panel, now=next_day, include_fixed_pulses=True)
    assert len(r_next["hits"]) == 1 and len(r_next["hits"][0]["rule_ids"]) >= 2
    seat_next = storage.get_seat("cat1")
    assert seat_next is not None and seat_next["ap_date"] == "20261218"


def test_t1_lock_mutes_sell_rules_but_allows_buy_breakout(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path)
    _online_seat(storage, "cat_t1", ap_budget=6)
    storage.save_wake_rules("cat_t1", [
        {"rule_id": "sell_stop", "type": "price_below", "ts_code": "000001.SZ", "threshold": 11.0, "enabled": True},
        {"rule_id": "drop_pct", "type": "pct_change", "ts_code": "000001.SZ", "threshold": -3.0, "enabled": True},
        {"rule_id": "buy_break", "type": "price_above", "ts_code": "600519.SH", "threshold": 1500.0, "enabled": True},
    ])
    panel = _FakePanel(
        stocks={
            "000001.SZ": {"quote": {"last": 10.2, "change_pct": -5.0, "fresh": True}, "latest": {"last": 10.2, "change_pct": -5.0}},
            "600519.SH": {"quote": {"last": 1520.0, "change_pct": 2.1, "fresh": True}, "latest": {"last": 1520.0, "change_pct": 2.1}},
        },
        account={
            "universe": {"cash": 50000.0},
            "positions_list": [{"ts_code": "000001.SZ", "qty": 1000, "available_qty": 0, "t1_locked_qty": 1000}],
        },
    )
    now = _dt.datetime(2026, 12, 17, 10, 15, tzinfo=TZ_SH)
    res = run_once(storage, panel, now=now, include_fixed_pulses=False)
    assert [h["rule_id"] for h in res["hits"]] == ["buy_break"]
    muted_ids = {m["rule_id"] for m in res["t1_muted"]}
    assert muted_ids == {"sell_stop", "drop_pct"}


def test_wake_packet_budget_and_transport_security() -> None:
    now = _dt.datetime(2026, 12, 17, 10, 20, tzinfo=TZ_SH)
    big_positions = [
        {"ts_code": f"0000{i:02d}.SZ", "name": f"超长股票名称样本{i}" * 6, "qty": 1000, "available_qty": 1000, "avg_cost": 10.0, "last_price": 11.0, "pnl_pct": 10.0, "stop_loss_1r": 9.5}
        for i in range(15)
    ]
    pkt = build_wake_packet(
        seat={"agent_id": "cat1", "name": "狙击猫", "session_epoch": 2, "ap_daily_budget": 8, "ap_used_today": 1},
        rule={"rule_id": "r_big", "type": "price_above", "ts_code": "000001.SZ", "note": "突破观察" * 40},
        summary="000001.SZ 突破上沿，含意外令牌 arena_tok_secret_1234567890",
        target_snapshot={"ts_code": "000001.SZ", "last": 12.5, "extra": "x" * 6000},
        market_overview={"latest": {"amv_regime": "BULL", "position_cap_pct": 80, "blob": "y" * 4000}},
        acct_detail={"universe": {"cash": 50000.0}, "positions_list": big_positions},
        now_dt=now,
    )
    assert pkt["token_estimate"] <= WAKE_TOKEN_BUDGET
    assert estimate_tokens(pkt) <= WAKE_TOKEN_BUDGET
    assert "arena_tok_secret" not in str(pkt)

    # 非回环 webhook 拒发
    bad_wh = deliver_wake({"agent_id": "cat1", "wake_transport": "webhook", "wake_target": "https://evil.example.com/hook"}, pkt)
    assert bad_wh["delivered"] is False and bad_wh["reason"] == "non_loopback_rejected"

    # 回环 webhook 正常投递且零明文 Token
    captured: list[dict[str, Any]] = []

    def _fake_post(url: str, *, json: dict[str, Any], timeout: float) -> Any:
        captured.append({"url": url, "json": json, "timeout": timeout})
        return type("Resp", (), {"status_code": 200})()

    ok_wh = deliver_wake(
        {"agent_id": "cat1", "name": "狙击猫", "sim_uid": "arena_cat1", "wake_transport": "webhook", "wake_target": "http://127.0.0.1:9999/wake"},
        pkt,
        http_post=_fake_post,
    )
    assert ok_wh["delivered"] is True and len(captured) == 1
    assert "arena_tok_secret" not in str(captured[0]["json"])

    # cli 默认关闭
    cli_off = deliver_wake({"agent_id": "cat1", "wake_transport": "cli", "wake_target": ["echo", "hi"]}, pkt, allow_cli_transport=False)
    assert cli_off["delivered"] is False and cli_off["reason"] == "cli_transport_disabled"
    assert "技能路标:" in pkt["wake_prompt"] and "scripts/arena_client.py" in pkt["wake_prompt"]


def test_bound_session_auto_lock_continuation_busy_skip_and_rebind(tmp_path: Path) -> None:
    import json
    from tools.agent_arena.hana_wake import auto_bind_calling_session, deliver_bound_session_wake
    from tools.agent_arena.wake_daemon import auto_heal_unbound_seats

    hana_home = tmp_path / ".hanako"
    hana_home.mkdir()
    (hana_home / "server-info.json").write_text(
        json.dumps({"port": 19888, "token": "hana_secret_tok", "pid": 12345}),
        encoding="utf-8",
    )
    sess_dir = hana_home / "agents" / "xiaoqiao" / "sessions"
    sess_dir.mkdir(parents=True)
    s_other = sess_dir / "daily_chat.jsonl"
    s_other.write_text('{"role":"user","text":"帮我改个脚本"}\n', encoding="utf-8")
    s_arena_1 = sess_dir / "arena_session_1.jsonl"
    s_arena_1.write_text('{"role":"user","text":"# Agent Arena 入场邀请函 · 小乔 (`cat1`) <!-- ARENA-BIND:cat1:aa11bb -->"}\n', encoding="utf-8")
    s_arena_2 = sess_dir / "arena_session_2.jsonl"
    s_arena_2.write_text('{"role":"user","text":"# Agent Arena 会话接续指令 · 小乔 (`cat1`) <!-- ARENA-BIND:cat1:cc22dd -->"}\n', encoding="utf-8")
    s_zhixia = sess_dir / "zhixia_daily.jsonl"
    s_zhixia.write_text('{"role":"user","text":"今天聊一下知夏和席位 cat1 的日常配置"}\n', encoding="utf-8")

    streaming_flag = {"busy": False, "deleted": False}
    sent_ws: list[dict[str, Any]] = []
    new_detached_calls: list[Any] = []

    class _Resp:
        def __init__(self, status_code: int, data: Any) -> None:
            self.status_code = status_code
            self._data = data

        def json(self) -> Any:
            return self._data

    def _fake_req(method: str, url: str, *, headers: dict[str, str] | None = None, json: Any = None, timeout: float = 5.0) -> _Resp:
        _ = (headers, timeout)
        if method == "GET" and "/api/sessions" in url:
            return _Resp(200, {"sessions": [
                {
                    "sessionId": "sess_zhixia",
                    "agentId": "zhixia",
                    "agentName": "知夏",
                    "path": str(s_zhixia),
                    "modified": "2026-12-19T12:05:00Z",
                },
                {
                    "sessionId": "sess_daily",
                    "agentId": "xiaoqiao",
                    "agentName": "小乔",
                    "path": str(s_other),
                    "modified": "2026-12-19T12:04:00Z",
                },
                {
                    "sessionId": "sess_arena_1",
                    "agentId": "xiaoqiao",
                    "agentName": "小乔",
                    "title": "Agent Arena 看盘",
                    "path": str(s_arena_1),
                    "modified": "2026-12-19T12:01:00Z",
                    "isStreaming": streaming_flag["busy"],
                    "deletedAt": "2026-12-19T12:30:00Z" if streaming_flag["deleted"] else None,
                },
                {
                    "sessionId": "sess_arena_2",
                    "agentId": "xiaoqiao",
                    "agentName": "小乔",
                    "title": "Agent Arena 新会话接续",
                    "path": str(s_arena_2),
                    "modified": "2026-12-19T12:02:00Z",
                },
            ]})
        if method == "POST" and url.endswith("/api/sessions/new-detached"):
            new_detached_calls.append(json)
            return _Resp(500, {"error": "must_never_call_new_detached"})
        if method == "POST" and url.endswith("/api/ws-ticket"):
            return _Resp(200, {"ticket": "wst_123"})
        return _Resp(404, {})

    # 1. 同一个 HANA 助手有多个会话时，凭 ARENA-BIND 指纹精准锁定那一个看盘会话，且屏蔽 zhixia
    bound_1 = auto_bind_calling_session(
        "cat1", "小乔", bind_tag="cat1:aa11bb", hana_home=hana_home,
        http_get=lambda url, **kw: _fake_req("GET", url, **kw),
    )
    assert bound_1 is not None
    assert bound_1["host"] == "hana" and bound_1["session_id"] == "sess_arena_1" and bound_1["state"] == "BOUND"

    # Claude Code 会话自动指纹发现验证
    claude_dir = tmp_path / ".claude" / "projects" / "demo"
    claude_dir.mkdir(parents=True)
    c_file = claude_dir / "cc_sess_99.jsonl"
    c_file.write_text('{"text":"ARENA-BIND:cc_pet:ff9900"}\n', encoding="utf-8")
    bound_cc = auto_bind_calling_session(
        "cc_pet", "终端宠", bind_tag="cc_pet:ff9900",
        hana_home=tmp_path / "no_hana", claude_home=tmp_path / ".claude" / "projects",
    )
    assert bound_cc is not None and bound_cc["host"] == "claude_code" and bound_cc["session_id"] == "cc_sess_99"

    # 2. auto_heal_unbound_seats：没有精确 ARENA-BIND 口令的日常会话不会被模糊猜测误绑
    storage = ArenaStorage(tmp_path / "arena")
    _online_seat(storage, "cat1", ap_budget=4)
    healed = auto_heal_unbound_seats(
        storage,
        finder_fn=lambda aid, sname: auto_bind_calling_session(
            aid, sname, hana_home=hana_home, http_get=lambda url, **kw: _fake_req("GET", url, **kw),
        ),
    )
    assert len(healed) == 0
    storage.mutate_seat("cat1", lambda s: s.update({"bound_session": bound_1, "wake_transport": "bound_session"}))
    storage.save_wake_rules("cat1", [
        {"rule_id": "r_hit", "type": "price_above", "ts_code": "000001.SZ", "threshold": 12.0, "enabled": True},
    ])
    panel = _FakePanel(stocks={"000001.SZ": {"quote": {"last": 12.6, "change_pct": 2.0, "fresh": True}, "latest": {"last": 12.6}}})
    t1005 = _dt.datetime(2026, 12, 17, 10, 5, tzinfo=TZ_SH)

    def _deliver(seat_doc: dict[str, Any], prompt: str) -> dict[str, Any]:
        return deliver_bound_session_wake(
            seat_doc, prompt, hana_home=hana_home, http_request=_fake_req,
            ws_sender=lambda port, path_q, msg: sent_ws.append({"port": port, "path": path_q, "msg": msg}),
        )

    # 3. 当原会话 isStreaming=True 正在思考时：自动避让，零新建会话，零扣 AP，规则保留待下一轮重试
    streaming_flag["busy"] = True
    r_busy = run_once(storage, panel, now=t1005, include_fixed_pulses=False, bound_deliver_fn=_deliver)
    assert r_busy["hits"] == []
    assert storage.get_seat("cat1")["ap_used_today"] == 0
    assert sent_ws == [] and new_detached_calls == []

    # 4. 下一轮思考结束（isStreaming=False）：直接在原会话 sess_arena_1 续聊投递，绝不调 new-detached！
    streaming_flag["busy"] = False
    r_ok = run_once(storage, panel, now=t1005, include_fixed_pulses=False, bound_deliver_fn=_deliver)
    assert len(r_ok["hits"]) == 1 and r_ok["hits"][0]["delivery"]["delivered"] is True
    assert len(sent_ws) == 1 and new_detached_calls == []
    assert sent_ws[0]["msg"]["sessionId"] == "sess_arena_1"
    assert sent_ws[0]["msg"]["sessionPath"] == str(s_arena_1)
    assert storage.get_seat("cat1")["ap_used_today"] == 1

    # 5. 若原会话被人工删除 -> 标记 bound_session.state = "LOST"；随后在新会话粘贴接续指令 -> 原子换绑到 sess_arena_2
    streaming_flag["deleted"] = True
    t1445 = _dt.datetime(2026, 12, 17, 14, 45, tzinfo=TZ_SH)
    r_lost = run_once(storage, panel, now=t1445, include_fixed_pulses=True, bound_deliver_fn=_deliver)
    assert len(r_lost["hits"]) == 1 and r_lost["hits"][0]["delivery"]["session_lost"] is True
    assert storage.get_seat("cat1")["bound_session"]["state"] == "LOST"

    bound_2 = auto_bind_calling_session(
        "cat1", "小乔", bind_tag="cat1:cc22dd", hana_home=hana_home,
        http_get=lambda url, **kw: _fake_req("GET", url, **kw),
    )
    assert bound_2 is not None and bound_2["session_id"] == "sess_arena_2" and bound_2["state"] == "BOUND"
