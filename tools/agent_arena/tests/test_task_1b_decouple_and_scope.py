# -*- coding: utf-8 -*-
"""Task 1B 单测：内置重技能、--seat-dir（含中文与空格路径）、老席位无损吸回迁移、readonly_companion 403 锁与考场防作弊。"""
from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from starlette.testclient import TestClient

from tools.agent_arena.auth import AuthManager
from tools.agent_arena.mcp_server import build_http_gateway_app
from tools.agent_arena.nightly_review import build_evening_review_prompt
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.prompt_router import build_companion_wake_prompt
from tools.agent_arena.prompts import render_invite_prompt, render_replay_exam_prompt, render_resume_prompt
from tools.agent_arena.seat_paths import builtin_client_script, builtin_skill_dir
from tools.agent_arena.service import ArenaService
from tools.agent_arena.skill_sync import sync_seat_skill_dir
from tools.agent_arena.storage import ArenaStorage, TZ_SH


def _load_builtin_client_module() -> Any:
    path = builtin_client_script()
    spec = importlib.util.spec_from_file_location("arena_client_builtin_1b", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_mock_panel() -> PanelClient:
    def handler(req: httpx.Request) -> httpx.Response:
        method, path = req.method, req.url.path
        if method == "POST" and path == "/api/p/sim/universes":
            body = json.loads(req.content.decode("utf-8"))
            uid = body["uid"]
            return httpx.Response(200, json={"ok": True, "universe": {"uid": uid, "cash": 500000.0, "positions": {}, "pending_orders": [], "cond_orders": []}})
        if method == "GET" and path.startswith("/api/p/sim/universe/"):
            uid = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"ok": True, "universe": {"uid": uid, "cash": 500000.0, "pending_orders": [], "cond_orders": []}, "positions_list": [], "summary": {"equity": 500000.0}})
        if method == "GET" and path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-12-26", "regime": {"state": "震荡"}})
        if method == "POST" and path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": "600036.SH", "last": 35.0, "limit_up": 38.5, "limit_down": 31.5, "fresh": True}})
        if method == "POST" and path.endswith("/order"):
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "order": {"order_id": "ord_1"}, "execution": {"qty": 100, "price": 35.0}, "universe": {"cash": 496500.0, "positions": {}, "cond_orders": [], "pending_orders": []}})
        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    return PanelClient(base_url="http://127.0.0.1:8810", cache_ttl_s=0.0, http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)))


def test_builtin_skill_files_complete_and_cli_seat_dir_chinese_spaces(tmp_path: Path) -> None:
    bdir = builtin_skill_dir()
    for rel in (
        "SKILL.md",
        "references/daily-companion.md",
        "references/live-arena.md",
        "references/exam-replay.md",
        "references/evening-debrief.md",
        "scripts/arena_client.py",
    ):
        assert (bdir / rel).is_file(), f"缺少内置技能文件: {rel}"

    exam_ref = (bdir / "references" / "exam-replay.md").read_text(encoding="utf-8")
    assert "WebSearch" in exam_ref and "WebFetch" in exam_ref and "夏天-activity/每日复盘/" in exam_ref

    mod = _load_builtin_client_module()
    seat_dir = tmp_path / "中文 目录" / "席位 一号"
    seat_dir.mkdir(parents=True)
    (seat_dir / ".arena_secret.json").write_text(
        json.dumps({"agent_id": "pet_cn", "base_url": "http://127.0.0.1:18819", "token": "arena_tok_cn_123"}, ensure_ascii=False),
        encoding="utf-8",
    )

    seen: list[str] = []

    def _fake_urlopen(req: Any, timeout: float = 20.0) -> Any:
        _ = timeout
        seen.append(f"{req.full_url}|{dict(req.header_items()).get('Authorization', '')}")
        raw = json.dumps({"ok": True, "agent_id": "pet_cn"}, ensure_ascii=False).encode("utf-8")

        class _R:
            headers: dict[str, str] = {}

            def __enter__(self_s) -> "_R":
                return self_s

            def __exit__(self_s, *exc: Any) -> bool:
                return False

            def read(self_s) -> bytes:
                return raw

        return _R()

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen), patch.dict(os.environ, {}, clear=False):
        os.environ.pop("ARENA_TOKEN", None)
        os.environ.pop("ARENA_SEAT_DIR", None)
        # 1. --seat-dir 放在子命令前与子命令后均可正确寻址中文+空格路径
        assert mod._cli_main(["--seat-dir", str(seat_dir), "call", "get_account_state"]) == 0
        assert mod._cli_main(["call", "get_account_state", "--seat-dir", str(seat_dir)]) == 0
        # 2. ARENA_SEAT_DIR 环境变量寻址
        with patch.dict(os.environ, {"ARENA_SEAT_DIR": str(seat_dir)}):
            cli = mod.ArenaClient(min_interval_s=0.05)
            assert cli.token == "arena_tok_cn_123"
            assert cli.base_url == "http://127.0.0.1:18819"
            # 外置席位模式下 sync_skill 不向 seats/<aid>/ 刷写整包代码
            sync_res = cli.sync_skill()
            assert sync_res["builtin_skill"] is True and sync_res["synced"] is False
            assert not (seat_dir / "SKILL.md").exists()

    assert len(seen) == 2
    assert all("Bearer arena_tok_cn_123" in s for s in seen)

    # 3. 向下兼容：不传 --seat-dir 时回退读取脚本父目录 .arena_secret.json
    legacy_dir = tmp_path / "legacy_skill"
    (legacy_dir / "scripts").mkdir(parents=True)
    legacy_py = legacy_dir / "scripts" / "arena_client.py"
    legacy_py.write_text(builtin_client_script().read_text(encoding="utf-8"), encoding="utf-8")
    (legacy_dir / ".arena_secret.json").write_text(
        json.dumps({"agent_id": "old_pet", "base_url": "http://127.0.0.1:19919", "token": "arena_tok_old_456"}),
        encoding="utf-8",
    )
    ns: dict[str, Any] = {"__file__": str(legacy_py), "__name__": "legacy_arena_client"}
    exec(compile(legacy_py.read_text(encoding="utf-8"), str(legacy_py), "exec"), ns)  # noqa: S102
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("ARENA_TOKEN", None)
        os.environ.pop("ARENA_SEAT_DIR", None)
        old_cli = ns["ArenaClient"](min_interval_s=0.05)
        assert old_cli.token == "arena_tok_old_456"


def test_legacy_seat_profile_auto_migrated_non_destructively(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "data" / "panel_v2" / "agent_arena")
    auth = AuthManager(storage)
    seat, tok = auth.create_seat("old_cat", "老席位猫")

    legacy_dir = tmp_path / "workspace" / ".agents" / "skills" / "agent-arena-old_cat"
    legacy_dir.mkdir(parents=True)
    profile_text = "# 主人手写策略哲学\n- 只做主线龙头二波确认\n"
    (legacy_dir / "seat_profile.md").write_text(profile_text, encoding="utf-8")
    sec_text = json.dumps({"agent_id": "old_cat", "base_url": "http://127.0.0.1:8819", "token": tok}, ensure_ascii=False)
    (legacy_dir / ".arena_secret.json").write_text(sec_text, encoding="utf-8")
    storage.mutate_seat("old_cat", lambda s: s.__setitem__("skill_dir", str(legacy_dir)))

    # 触发读取 -> 自动非破坏性复制到 seats/old_cat/
    loaded = storage.get_seat("old_cat")
    assert loaded is not None
    new_dir = storage.seat_dir("old_cat")
    assert loaded["seat_dir"] == new_dir.as_posix()
    assert loaded["legacy_skill_dir"] == legacy_dir.resolve().as_posix()
    assert (new_dir / "seat_profile.md").read_text(encoding="utf-8") == profile_text
    assert (new_dir / ".arena_secret.json").read_text(encoding="utf-8") == sec_text
    # 原目录文件绝不被删除
    assert (legacy_dir / "seat_profile.md").is_file()
    assert (legacy_dir / ".arena_secret.json").is_file()

    # 若新目录已存在更新后的 seat_profile.md，sync_seat_skill_dir 绝不覆盖
    newer_text = "# 更新后的私有哲学\n- 严守回撤\n"
    (new_dir / "seat_profile.md").write_text(newer_text, encoding="utf-8")
    sync_seat_skill_dir(storage, loaded)
    assert (new_dir / "seat_profile.md").read_text(encoding="utf-8") == newer_text


def test_readonly_companion_scope_blocks_writes_with_403(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel = _make_mock_panel()
    svc = ArenaService(storage, auth, panel)
    client = TestClient(build_http_gateway_app(svc))

    seat_ro, tok_ro = auth.create_seat("ro_cat", "只读陪看猫", scope="readonly_companion")
    assert seat_ro["scope"] == "readonly_companion"
    # 初始化上线 epoch
    storage.mutate_seat("ro_cat", lambda s: (s.__setitem__("status", "ONLINE"), s.__setitem__("session_epoch", 1)))
    hdr_ro = {"Authorization": f"Bearer {tok_ro}"}

    # 只读查询全部放行
    assert client.post("/arena/call/get_market_overview", headers=hdr_ro, json={}).status_code == 200
    r_acct = client.post("/arena/call/get_account_state", headers=hdr_ro, json={})
    assert r_acct.status_code == 200 and r_acct.json()["scope"] == "readonly_companion"
    assert client.post("/arena/call/manage_cond_order", headers=hdr_ro, json={"action": "list"}).status_code == 200
    assert client.post("/arena/call/arena_onboard", headers=hdr_ro, json={"action": "status"}).status_code == 200
    assert client.post("/arena/call/update_pet_profile", headers=hdr_ro, json={}).status_code == 200

    # 一切写操作硬拦截 HTTP 403 READONLY_COMPANION_FORBIDDEN
    for tool_name, body in (
        ("place_order", {"session_epoch": 1, "ts_code": "600036.SH", "side": "BUY", "qty": 100, "stop_loss_1r": 33.0, "horizon": "1-3d", "thesis": "只读模式禁止下单"}),
        ("cancel_order", {"session_epoch": 1, "order_id": "ord_1"}),
        ("manage_cond_order", {"action": "add", "session_epoch": 1, "ts_code": "600036.SH", "cond_type": "stop_loss", "trigger_price": 33.0}),
        ("manage_cond_order", {"action": "cancel", "session_epoch": 1, "cond_id": "co_1"}),
        ("manage_cond_order", {"action": "update_stop_1r", "session_epoch": 1, "ts_code": "600036.SH", "trigger_price": 32.5}),
        ("set_wake_rules", {"session_epoch": 1, "rules": []}),
        ("record_pass", {"session_epoch": 1, "reason": "只读模式禁止写PASS"}),
        ("reset_cash", {"session_epoch": 1}),
        ("arena_save_debrief", {"summary": "只读模式禁写复盘"}),
        ("arena_onboard", {"action": "start"}),
        ("arena_onboard", {"action": "skip"}),
        ("update_pet_profile", {"name": "改名测试"}),
    ):
        resp = client.post(f"/arena/call/{tool_name}", headers=hdr_ro, json=body)
        assert resp.status_code == 403, f"{tool_name} 应返回 403，实际 {resp.status_code}: {resp.text}"
        assert resp.json().get("error") == "READONLY_COMPANION_FORBIDDEN"

    # readonly_companion 禁经 arena_checkin 篡改风控/资料，且 inbox/coaching 强制不写已读标记
    r_rc = client.post("/arena/call/arena_checkin", headers=hdr_ro, json={"risk_contract": {"max_single_pos_pct": 50}})
    assert r_rc.status_code == 403 and r_rc.json().get("error") == "READONLY_COMPANION_FORBIDDEN"
    r_pr = client.post("/arena/call/arena_checkin", headers=hdr_ro, json={"theme_color": "amber"})
    assert r_pr.status_code == 403 and r_pr.json().get("error") == "READONLY_COMPANION_FORBIDDEN"
    storage.append_wake_inbox("ro_cat", {"id": "wk_ro_1", "rule_id": "r1", "ts_code": "600036.SH", "summary": "测试未读"})
    assert client.post("/arena/call/get_wake_inbox", headers=hdr_ro, json={"mark_read": True}).json()["count"] == 1
    assert client.post("/arena/call/get_wake_inbox", headers=hdr_ro, json={"mark_read": True}).json()["count"] == 1

    # full_trade 席位正常下单不受影响
    _, tok_ft = auth.create_seat("ft_cat", "实盘交易猫", scope="full_trade")
    svc.arena_checkin(tok_ft)
    r_ok = client.post("/arena/call/place_order", headers={"Authorization": f"Bearer {tok_ft}"}, json={
        "session_epoch": 1, "ts_code": "600036.SH", "side": "BUY", "qty": 100, "stop_loss_1r": 33.0, "horizon": "1-3d", "thesis": "full_trade 席位正常下单测试",
    })
    assert r_ok.status_code == 200 and r_ok.json()["ok"] is True

    # arena_client.py resume --bind-tag 传 current_epoch=None，避免误判同会话不作废旧代次；SELL 免填 stop_loss_1r
    mod = _load_builtin_client_module()
    sent_payloads: list[tuple[str, dict[str, Any]]] = []
    seat_d = tmp_path / "seats_cli"
    seat_d.mkdir(parents=True)
    (seat_d / ".arena_secret.json").write_text(json.dumps({"agent_id": "ft_cat", "base_url": "http://127.0.0.1:18819", "token": tok_ft}), encoding="utf-8")

    def _cap_call(self_c: Any, tool_name: str, **kw: Any) -> dict[str, Any]:
        sent_payloads.append((tool_name, kw))
        return {"ok": True, "session_epoch": 2}

    with patch.object(mod.ArenaClient, "call", _cap_call):
        assert mod._cli_main(["--seat-dir", str(seat_d), "resume", "--bind-tag", "ft_cat:abc123"]) == 0
        c_inst = mod.ArenaClient(seat_dir=seat_d, min_interval_s=0.05)
        c_inst.place_order(ts_code="600036.SH", side="SELL", thesis="止盈", qty=100)
    assert sent_payloads[0][0] == "arena_resume" and sent_payloads[0][1]["current_epoch"] is None and sent_payloads[0][1]["bind_tag"] == "ft_cat:abc123"
    assert sent_payloads[1][0] == "place_order" and "stop_loss_1r" not in sent_payloads[1][1]


def test_prompts_use_posix_portable_python_seat_dir_and_exam_anticheat(tmp_path: Path) -> None:
    import datetime as _dt

    seat = {
        "agent_id": "demo_pet",
        "name": "演示猫",
        "sim_uid": "arena_demo_pet",
        "session_epoch": 2,
        "seat_dir": (tmp_path / "中文 目录" / "seats" / "demo_pet").as_posix(),
    }
    inv = render_invite_prompt(seat, "arena_tok_demo")
    res = render_resume_prompt(seat)
    exam = render_replay_exam_prompt(seat, start_date="20261201", campaign_days=5)
    wake_exam = build_companion_wake_prompt(seat, {"prompt_kind": "campaign_wake", "exam_prompt": "开始考试"})
    debrief = build_evening_review_prompt(seat, kind="nightly_review", trade_date="20261226", now_dt=_dt.datetime(2026, 12, 26, 21, 0, tzinfo=TZ_SH))

    for txt in (inv, res, exam, wake_exam, debrief):
        assert "examples/agent_skills/agent-arena/" in txt
        assert "--seat-dir" in txt
        assert seat["seat_dir"] in txt
        assert 'seat_profile.md' in txt
        assert "\\" not in seat["seat_dir"]
    for txt in (inv, res, exam):
        assert '" "' in txt  # 双引号包裹 python 与脚本路径
    assert "seat_only" in inv
    for txt in (exam, wake_exam):
        assert "WebSearch" in txt and "WebFetch" in txt and "夏天-activity/每日复盘/" in txt
