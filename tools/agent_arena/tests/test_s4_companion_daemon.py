# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_s4_companion_daemon.py · S4 网关 1.5s 陪看队列直推 bound_session、isStreaming 避让与 zhixia 屏蔽单测。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tools.agent_arena.hana_wake import (
    build_companion_wake_prompt,
    deliver_bound_session_wake,
    drain_companion_queue,
    probe_bound_sessions_streaming,
)
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, read_json_safe
from tools.agent_arena.wake_daemon import EmbeddedWakeDaemon, run_companion_fast_tick


class _FakeResp:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class _StubPanel:
    def get_stock_brief(self, ts_code: str, **kwargs: Any) -> dict[str, Any]:
        return {"quote": {"ts_code": ts_code, "last": 26.88, "change_pct": 3.45}}


def _write_fake_hana_home(tmp_path: Path) -> Path:
    h = tmp_path / "hanako"
    h.mkdir(parents=True, exist_ok=True)
    (h / "server-info.json").write_text(json.dumps({"port": 19789, "token": "hana_tok_test", "pid": 1234}), encoding="utf-8")
    return h


def test_probe_streaming_zhixia_block_and_companion_queue_busy_retry(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    hana_home = _write_fake_hana_home(tmp_path)

    storage.save_seat({
        "agent_id": "cat01",
        "name": "小乔出击",
        "sim_uid": "arena_cat01",
        "status": "ONLINE",
        "ap_date": "20261219",
        "ap_daily_budget": 8,
        "ap_used_today": 1,
        "skill_dir": "C:/skills/agent-arena-cat01",
        "wake_transport": "bound_session",
        "bound_session": {
            "host": "hana",
            "host_label": "HANA",
            "agent_id": "xiaoqiao",
            "agent_name": "小乔",
            "session_id": "sess_cat01_bound",
            "session_path": "C:/sessions/sess_cat01_bound.jsonl",
            "state": "BOUND",
            "binding_source": "bind_tag",
            "auto_wake_enabled": True,
        },
    })
    storage.save_seat({
        "agent_id": "bad_zx",
        "name": "未验证历史绑定测试",
        "sim_uid": "arena_bad_zx",
        "status": "ONLINE",
        "wake_transport": "bound_session",
        "bound_session": {
            "host": "hana",
            "agent_id": "zhixia",
            "session_id": "sess_zx_unverified",
            "state": "BOUND",
        },
    })
    storage.save_seat({
        "agent_id": "good_zx",
        "name": "知夏专属绑定测试",
        "sim_uid": "arena_good_zx",
        "status": "ONLINE",
        "wake_transport": "bound_session",
        "bound_session": {
            "host": "hana",
            "agent_id": "zhixia",
            "session_id": "sess_zx_verified",
            "state": "BOUND",
            "binding_source": "bind_tag",
            "auto_wake_enabled": True,
        },
    })

    sessions_state: dict[str, Any] = {
        "isStreaming": True,
        "deletedAt": None,
    }
    ws_messages: list[dict[str, Any]] = []

    def fake_http_req(method: str, url: str, **kwargs: Any) -> _FakeResp:
        if "/api/sessions" in url:
            return _FakeResp(200, [
                {
                    "sessionId": "sess_cat01_bound",
                    "agentId": "xiaoqiao",
                    "agentName": "小乔",
                    "path": "C:/sessions/sess_cat01_bound.jsonl",
                    "isStreaming": sessions_state["isStreaming"],
                    "deletedAt": sessions_state["deletedAt"],
                },
                {
                    "sessionId": "sess_zx_unverified",
                    "agentId": "zhixia",
                    "isStreaming": True,
                },
                {
                    "sessionId": "sess_zx_verified",
                    "agentId": "zhixia",
                    "isStreaming": False,
                },
            ])
        if "/api/ws-ticket" in url:
            return _FakeResp(200, {"ticket": "tk_123"})
        return _FakeResp(404, {})

    def fake_ws_send(port: int, path_q: str, msg: dict[str, Any], **kw: Any) -> None:
        ws_messages.append({"port": port, "path": path_q, "msg": msg})

    s_map = probe_bound_sessions_streaming(storage.list_seats(), hana_home=hana_home, http_get=lambda u, **kw: fake_http_req("GET", u, **kw))
    assert "bad_zx" not in s_map
    assert "good_zx" in s_map and s_map["good_zx"]["is_streaming"] is False
    assert s_map["cat01"]["is_streaming"] is True

    zx_res = deliver_bound_session_wake(storage.get_seat("bad_zx"), "hello", hana_home=hana_home, http_request=fake_http_req, ws_sender=fake_ws_send)
    assert zx_res["delivered"] is False and zx_res["reason"] in ("wake_disabled", "binding_unverified")

    zx_ok = deliver_bound_session_wake(storage.get_seat("good_zx"), "hello_zx", hana_home=hana_home, http_request=fake_http_req, ws_sender=fake_ws_send)
    assert zx_ok["delivered"] is True and zx_ok["session_id"] == "sess_zx_verified"
    ws_messages.clear()

    q_path = storage.base_dir / "companion_queue.jsonl"
    q_items = [
        {
            "req_id": "cask_1",
            "agent_id": "cat01",
            "seat_name": "小乔出击",
            "ts_code": "600030.SH",
            "stock_name": "中信证券",
            "prompt_kind": "watch_together",
            "message": "帮我看看中信证券分时承接能不能上",
            "status": "QUEUED",
            "retry_count": 0,
        },
        {
            "req_id": "cask_zx",
            "agent_id": "bad_zx",
            "ts_code": "600030.SH",
            "prompt_kind": "watch_together",
            "message": "test",
            "status": "QUEUED",
            "retry_count": 0,
        },
    ]
    q_path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in q_items), encoding="utf-8")

    d1 = drain_companion_queue(
        storage, _StubPanel(), hana_home=hana_home, http_request=fake_http_req, ws_sender=fake_ws_send,
    )
    assert d1["busy"] == ["cask_1"]
    assert d1["failed"] == ["cask_zx"]
    assert len(ws_messages) == 0
    st1 = read_json_safe(storage.agent_dir("cat01") / "companion_status.json", {})
    assert st1["status"] == "BUSY_RETRY" and st1["retry_count"] == 1

    sessions_state["isStreaming"] = False
    tick_res = run_companion_fast_tick(
        storage,
        _StubPanel(),
        hana_home=hana_home,
        http_get=lambda u, **kw: fake_http_req("GET", u, **kw),
        bound_deliver_fn=lambda seat, prompt: deliver_bound_session_wake(
            seat, prompt, hana_home=hana_home, http_request=fake_http_req, ws_sender=fake_ws_send,
        ),
    )
    assert tick_res["queue"]["delivered"] == ["cask_1"]
    assert len(ws_messages) == 1
    sent_msg = ws_messages[0]["msg"]
    assert sent_msg["sessionId"] == "sess_cat01_bound"
    assert "C:/skills/agent-arena-cat01/" in sent_msg["text"]
    assert "600030.SH 中信证券" in sent_msg["text"]
    assert "现价 26.88 (+3.45%)" in sent_msg["text"]
    assert "帮我看看中信证券分时承接能不能上" in sent_msg["text"]

    assert storage.get_seat("cat01")["ap_used_today"] == 1
    st2 = read_json_safe(storage.agent_dir("cat01") / "companion_status.json", {})
    assert st2["status"] == "DELIVERED"
    hb = read_json_safe(storage.base_dir / "wake_heartbeat.json", {})
    assert hb["per_agent"]["cat01"]["is_streaming"] is True

    sessions_state["deletedAt"] = "2026-12-19T10:30:00Z"
    q_path.write_text(json.dumps({
        "req_id": "cask_2",
        "agent_id": "cat01",
        "ts_code": "600519.SH",
        "prompt_kind": "eval_1r",
        "message": "评估茅台1R止损",
        "status": "QUEUED",
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    d3 = drain_companion_queue(
        storage, _StubPanel(), hana_home=hana_home, http_request=fake_http_req, ws_sender=fake_ws_send,
    )
    assert d3["failed"] == ["cask_2"]
    assert storage.get_seat("cat01")["bound_session"]["state"] == "LOST"
    assert read_json_safe(storage.agent_dir("cat01") / "companion_status.json", {})["status"] == "LOST"


def test_embedded_wake_daemon_fast_tick_lifecycle(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena_daemon")
    atomic_write_json(storage.registry_path, {"schema_version": 1, "agents": {}})
    daemon = EmbeddedWakeDaemon(storage, "http://127.0.0.1:18810", interval_s=3.0, companion_tick_s=0.5)
    assert daemon.companion_tick_s == 0.5
    daemon.start()
    daemon.stop(timeout_s=2.0)


def test_anti_hallucination_non_stock_prompt_holdings_snapshot_and_active_replay_fence(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    sim_state_p = tmp_path / "sim" / "universes" / "arena_fox01" / "state.json"
    sim_state_p.parent.mkdir(parents=True, exist_ok=True)
    sim_state_p.write_text(json.dumps({
        "uid": "arena_fox01",
        "positions": {
            "300308.SZ": {"ts_code": "300308.SZ", "name": "中际旭创", "qty": 400},
            "000001.SZ": {"ts_code": "000001.SZ", "name": "平安银行", "qty": 0},
        },
    }, ensure_ascii=False), encoding="utf-8")

    seat = {
        "agent_id": "fox01",
        "name": "智谱小狐",
        "sim_uid": "arena_fox01",
        "status": "ONLINE",
        "skill_dir": "C:/skills/agent-arena-fox01",
        "bound_session": {"host": "hana", "agent_id": "glm_fox", "session_id": "sess_fox_1", "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True},
    }
    storage.save_seat(seat)

    # 1. 无股票代码（投喂板块/快讯/大盘）-> 注入真实持仓 + 反幻觉铁律，绝不出现“1R 攻守参考”个股诱导
    delivered_prompts: list[str] = []
    q_path = storage.base_dir / "companion_queue.jsonl"
    q_path.write_text(json.dumps({
        "req_id": "cask_sector_1",
        "agent_id": "fox01",
        "ts_code": "",
        "stock_name": "",
        "prompt_kind": "custom",
        "message": "【投喂·板块】板块「光通信」(+4.2%)。请判断处于启动还是分歧期。",
        "status": "QUEUED",
    }, ensure_ascii=False) + "\n", encoding="utf-8")

    res1 = drain_companion_queue(
        storage, None,
        bound_deliver_fn=lambda _s, prompt: (delivered_prompts.append(prompt) or {"delivered": True, "session_id": "sess_fox_1"}),
    )
    assert res1["delivered"] == ["cask_sector_1"]
    assert "本席位当前真实持仓(1只): 300308.SZ 中际旭创" in delivered_prompts[0]
    assert "[反幻觉硬约束]" in delivered_prompts[0]
    assert "000001.SZ" not in delivered_prompts[0]

    # 2. 有股票但缺少实时报价 -> 强制提示先跑 arena_client.py 核实，禁止凭记忆编股价
    p_no_quote = build_companion_wake_prompt(seat, {"ts_code": "600519.SH", "stock_name": "贵州茅台", "message": "看看茅台"}, quote_line="")
    assert "严禁凭记忆编造股价" in p_no_quote

    # 3. 活跃模拟战役期间，drain 阶段兜底拦截普通实盘陪看，但放行 campaign_wake
    storage.mutate_seat("fox01", lambda s: s.update({"active_replay_uid": "rep_exam_9"}))
    q_path.write_text(
        json.dumps({"req_id": "cask_leak", "agent_id": "fox01", "ts_code": "600519.SH", "prompt_kind": "watch_together", "message": "test", "status": "QUEUED"}, ensure_ascii=False) + "\n"
        + json.dumps({"req_id": "cwake_ok", "agent_id": "fox01", "ts_code": "", "prompt_kind": "campaign_wake", "message": "盲测开考", "exam_prompt": "开始考试", "status": "QUEUED"}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    res2 = drain_companion_queue(
        storage, None,
        bound_deliver_fn=lambda _s, prompt: (delivered_prompts.append(prompt) or {"delivered": True, "session_id": "sess_fox_1"}),
    )
    assert res2["failed"] == ["cask_leak"]
    assert res2["delivered"] == ["cwake_ok"]
    # 嗅嗅 P1 回归：campaign_wake 投递后，companion_status.json 与裁剪后的 companion_queue.jsonl 均不得残留 exam_prompt
    fox_st = read_json_safe(storage.agent_dir("fox01") / "companion_status.json", {})
    assert "exam_prompt" not in fox_st
    assert all("exam_prompt" not in json.loads(ln) for ln in q_path.read_text(encoding="utf-8").splitlines() if ln.strip())


def test_progressive_disclosure_router_and_reply_harvest_lifecycle(tmp_path: Path) -> None:
    import datetime as _dt
    from app.plugins.agent_arena import companion as _plugin_comp
    from tools.agent_arena.companion_harvest import (
        clean_assistant_reply_text,
        extract_reply_from_session_jsonl,
        harvest_pending_companion_replies,
    )
    from tools.agent_arena.prompt_router import (
        ROUTE_DAILY_COMPANION,
        ROUTE_EXAM_CAMPAIGN,
        VALID_ROUTES,
        describe_market_clock_window,
    )
    from tools.agent_arena.storage import TZ_SH

    # 1. 插件侧与网关侧路由枚举契约一致（零漂移）
    assert _plugin_comp.PROMPT_ROUTES == VALID_ROUTES

    # 2. 周末休市 vs 盘中连续竞价时段识别 + 渐进式披露唤醒信封分离（日常 vs 考场）
    sun_dt = _dt.datetime(2026, 12, 20, 16, 27, 0, tzinfo=TZ_SH)
    open_dt = _dt.datetime(2026, 12, 18, 10, 15, 0, tzinfo=TZ_SH)
    assert "周末休市" in describe_market_clock_window(sun_dt)
    assert "连续竞价" in describe_market_clock_window(open_dt)

    seat = {
        "agent_id": "xiaoqiao",
        "name": "小乔出击",
        "sim_uid": "arena_xiaoqiao",
        "status": "ONLINE",
        "skill_dir": "C:/skills/agent-arena-xiaoqiao",
        "bound_session": {
            "host": "hana",
            "agent_id": "xiaoqiao",
            "session_id": "sess_xq_harvest",
            "session_path": str(tmp_path / "sess_xq.jsonl"),
            "state": "BOUND",
            "binding_source": "bind_tag",
            "auto_wake_enabled": True,
        },
    }
    daily_prompt = build_companion_wake_prompt(
        seat,
        {"req_id": "cask_9001", "prompt_kind": "market_overview", "ts_code": "", "message": "聊聊大盘与持仓"},
        holdings_line="本席位当前真实持仓: 空仓",
        now_dt=sun_dt,
    )
    assert "<!-- CASK:cask_9001 -->" in daily_prompt
    assert f"[ROUTE:{ROUTE_DAILY_COMPANION}]" in daily_prompt
    assert "references/daily-companion.md" in daily_prompt
    assert "周末休市" in daily_prompt
    assert "references/exam-replay.md" not in daily_prompt

    exam_prompt = build_companion_wake_prompt(
        seat,
        {"req_id": "cwake_9002", "prompt_kind": "campaign_wake", "exam_prompt": "开始5日盲测推演"},
        now_dt=sun_dt,
    )
    assert f"[ROUTE:{ROUTE_EXAM_CAMPAIGN}]" in exam_prompt
    assert "references/exam-replay.md" in exam_prompt
    assert "<!-- CASK:" not in exam_prompt

    # 3. <pulse>/<think> 内心独白与明文 Token 脱敏清理
    dirty = "<pulse>\nVibe: 内部状态\n</pulse>\n\n<think>草稿</think>\n盘面情绪偏弱，凭证 arena_tok_secret123 已隐藏。"
    cleaned = clean_assistant_reply_text(dirty)
    assert "<pulse>" not in cleaned and "Vibe:" not in cleaned and "<think>" not in cleaned
    assert "arena_tok_secret123" not in cleaned and "arena_tok_<REDACTED>" in cleaned

    # 4. 会话 JSONL 采摘：跳过中间 toolUse/toolResult，仅在最终 stop 回复且 is_streaming=False 时落 ANSWERED
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    storage.save_seat(seat)
    sess_p = tmp_path / "sess_xq.jsonl"
    st_p = storage.agent_dir("xiaoqiao") / "companion_status.json"
    atomic_write_json(st_p, {
        "req_id": "cask_9001",
        "agent_id": "xiaoqiao",
        "prompt_kind": "market_overview",
        "status": "DELIVERED",
        "queued_at": "2026-12-20 16:27:06",
        "delivered_at": "2026-12-20 16:27:06",
        "updated_at": "2026-12-20 16:27:06",
        "session_path": str(sess_p),
        "feedback": "已送达原看盘会话，正在思考…",
    })

    lines = [
        {"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": daily_prompt}]}},
        {"type": "message", "message": {"role": "assistant", "stopReason": "toolUse", "content": [{"type": "thinking", "thinking": "查大盘"}, {"type": "toolCall", "name": "bash"}]}},
        {"type": "message", "message": {"role": "toolResult", "content": [{"type": "text", "text": "{\"amv_regime\":\"空\"}"}]}},
    ]
    sess_p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
    assert extract_reply_from_session_jsonl(sess_p, "cask_9001") == {"state": "IN_PROGRESS"}
    out_mid = harvest_pending_companion_replies(storage, {"xiaoqiao": {"is_streaming": False}}, now_dt=sun_dt)
    assert out_mid == {}
    assert read_json_safe(st_p, {})["status"] == "DELIVERED"

    # 追加最终 stop 回复，但若仍在 streaming 则暂不抢读；streaming=False 后立即落 ANSWERED
    lines.append({
        "type": "message",
        "timestamp": "2026-12-20T08:27:24Z",
        "message": {
            "role": "assistant",
            "stopReason": "stop",
            "content": [
                {"type": "thinking", "thinking": "准备输出3点"},
                {"type": "text", "text": "<pulse>\n内部脉搏不外露\n</pulse>\n\n- **盘面定性**：两市跌多涨少，情绪仍在分歧区间。\n- **持仓态度**：当前空手观望，不勉强试错。\n- **盯盘扳机**：等下周一竞价涨家数回到 3000 家以上且主线放量回流再看。"},
            ],
        },
    })
    sess_p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
    assert harvest_pending_companion_replies(storage, {"xiaoqiao": {"is_streaming": True}}, now_dt=sun_dt) == {}

    done_dt = _dt.datetime(2026, 12, 20, 16, 27, 25, tzinfo=TZ_SH)
    out_ok = harvest_pending_companion_replies(storage, {"xiaoqiao": {"is_streaming": False}}, now_dt=done_dt)
    assert out_ok == {"xiaoqiao": "ANSWERED"}
    ans_doc = read_json_safe(st_p, {})
    assert ans_doc["status"] == "ANSWERED"
    assert "内部脉搏不外露" not in ans_doc["reply_text"]
    assert "盘面定性" in ans_doc["reply_text"] and "盯盘扳机" in ans_doc["reply_text"]

    # 5. 超时兜底（DELIVERED 空闲 >=95s 转 TIMEOUT）+ 迟到回复自动晋升 ANSWERED + 新 req_id 防旧回复串扰
    atomic_write_json(st_p, {
        "req_id": "cask_slow",
        "agent_id": "xiaoqiao",
        "prompt_kind": "market_overview",
        "status": "DELIVERED",
        "delivered_at": "2026-12-20 16:30:00",
        "updated_at": "2026-12-20 16:30:00",
        "session_path": str(sess_p),
    })
    late_dt = _dt.datetime(2026, 12, 20, 16, 32, 0, tzinfo=TZ_SH)
    out_to = harvest_pending_companion_replies(storage, {"xiaoqiao": {"is_streaming": False}}, now_dt=late_dt, timeout_s=95.0)
    assert out_to == {"xiaoqiao": "TIMEOUT"}
    assert read_json_safe(st_p, {})["status"] == "TIMEOUT"

    # 迟到回复抵达 -> TIMEOUT 自动翻转为 ANSWERED
    lines.extend([
        {"type": "message", "message": {"role": "user", "content": "<!-- CASK:cask_slow -->\n聊聊慢请求"}},
        {"type": "message", "message": {"role": "assistant", "stopReason": "stop", "content": [{"type": "text", "text": "迟到但完整的盘面结论"}]}},
    ])
    sess_p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
    out_late = harvest_pending_companion_replies(
        storage, {"xiaoqiao": {"is_streaming": False}},
        now_dt=_dt.datetime(2026, 12, 20, 16, 32, 10, tzinfo=TZ_SH),
    )
    assert out_late == {"xiaoqiao": "ANSWERED"}
    assert read_json_safe(st_p, {})["reply_text"] == "迟到但完整的盘面结论"

    # 6. 嗅嗅盲审回归：Codex response_item 格式 + >256KB 大工具输出回退窗口 + is_streaming 卡死 240s 硬超时
    codex_p = tmp_path / "sess_codex.jsonl"
    big_blob = "X" * 300000
    codex_lines = [
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<!-- CASK:cask_codex_1 -->\n看大盘"}]}},
        {"type": "response_item", "payload": {"type": "function_call", "name": "shell"}},
        {"type": "response_item", "payload": {"type": "function_call_output", "output": big_blob}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Codex 大工具后正常采摘结论"}]}},
    ]
    codex_p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in codex_lines) + "\n", encoding="utf-8")
    cx_hit = extract_reply_from_session_jsonl(codex_p, "cask_codex_1")
    assert cx_hit is not None and cx_hit["state"] == "ANSWERED" and cx_hit["reply_text"] == "Codex 大工具后正常采摘结论"

    atomic_write_json(st_p, {
        "req_id": "cask_stuck_stream",
        "agent_id": "xiaoqiao",
        "prompt_kind": "market_overview",
        "status": "DELIVERED",
        "delivered_at": "2026-12-20 16:30:00",
        "updated_at": "2026-12-20 16:30:00",
        "session_path": str(sess_p),
    })
    out_stuck = harvest_pending_companion_replies(
        storage, {"xiaoqiao": {"is_streaming": True}},
        now_dt=_dt.datetime(2026, 12, 20, 16, 34, 15, tzinfo=TZ_SH),
    )
    assert out_stuck == {"xiaoqiao": "TIMEOUT"}, "is_streaming 卡死 >=240s 必须兜底转 TIMEOUT 防永久挂起"

