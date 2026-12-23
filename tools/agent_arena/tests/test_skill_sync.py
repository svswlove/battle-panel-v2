# -*- coding: utf-8 -*-
"""tests/test_skill_sync.py · Agent Arena Spec v1.2.1 Skill 自动热同步单元测试。"""
from __future__ import annotations

import datetime as _dt
import importlib.util
import io
import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from tools.agent_arena.auth import AuthManager
from tools.agent_arena.mcp_server import build_http_gateway_app
from tools.agent_arena.nightly_review import update_wake_state_atomic
from tools.agent_arena.sdk_templates import build_bootstrap_bundle, build_python_sdk_code, compute_bundle_hash
from tools.agent_arena.service import ArenaService
from tools.agent_arena.skill_sync import (
    SKILL_VERSION_FILENAME,
    _atomic_write_text,
    prepare_seat_skill_before_wake,
    resolve_syncable_skill_dir,
    sync_seat_skill_dir,
)
from tools.agent_arena.storage import ArenaStorage, TZ_SH, read_json_safe
from tools.agent_arena.wake_context_pack import normalize_wake_state
from tools.agent_arena.wake_loop import run_once


class _DummyPanel:
    def get_market_overview(self, **_: Any) -> dict[str, Any]:
        return {"ok": True, "latest": {"amv_regime": "震荡", "emotion_score": 50, "emotion_stage": "修复", "breadth": {"advance": 2500, "decline": 2000}}}

    def get_sector_leaders(self, **_: Any) -> dict[str, Any]:
        return {"ok": True, "mainline_top": [], "intraday_pct_top": []}

    def get_stock_brief(self, ts_code: str, **_: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "quote": {"ts_code": ts_code, "last": 10.50, "change_pct": 2.1, "high": 10.60, "low": 10.10, "limit_up": 11.30, "limit_down": 9.25, "fresh": True},
            "daily_bars": {"order": "asc", "cols": "date,o,h,l,c,pct,vol", "rows": ["20261223,10.10,10.40,10.05,10.28,1.20,100000"]},
        }

    def get_universe_detail(self, sim_uid: str) -> dict[str, Any]:
        return {"ok": True, "universe": {"sim_uid": sim_uid, "cash": 500000.0, "pending_orders": [], "cond_orders": []}, "summary": {"equity": 500000.0}, "positions_list": []}


def _make_seat(tmp_path: Path) -> tuple[ArenaStorage, AuthManager, dict[str, Any], str]:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    seat, raw_tok = auth.create_seat("pet01", "小白猫", style_profile="balanced")
    return storage, auth, seat, raw_tok


def test_bundle_hash_deterministic_and_sensitive(tmp_path: Path) -> None:
    _, _, seat, _ = _make_seat(tmp_path)
    b1 = build_bootstrap_bundle(seat, http_base="http://127.0.0.1:8819")
    b2 = build_bootstrap_bundle(seat, http_base="http://127.0.0.1:8819")
    assert len(b1["skill_bundle_hash"]) == 12
    assert b1["skill_bundle_hash"] == b2["skill_bundle_hash"]

    mutated = [dict(f) for f in b1["files"]]
    for f in mutated:
        if f["rel_path"] == "references/live-arena.md":
            f["content"] += "\n# extra rule\n"
    assert compute_bundle_hash(mutated) != b1["skill_bundle_hash"]


def test_local_sync_preserves_private_files_and_idempotent(tmp_path: Path) -> None:
    storage, _, seat, raw_tok = _make_seat(tmp_path)
    sk_dir = tmp_path / ".agents" / "skills" / "agent-arena-pet01"
    (sk_dir / "references").mkdir(parents=True, exist_ok=True)
    (sk_dir / "scripts").mkdir(parents=True, exist_ok=True)

    # 预置旧版系统文件 + 宠物私有文件
    (sk_dir / "SKILL.md").write_text("OLD_SKILL", encoding="utf-8")
    (sk_dir / "references" / "live-arena.md").write_text("OLD_LIVE", encoding="utf-8")
    (sk_dir / "scripts" / "arena_client.py").write_text("# OLD_CLI", encoding="utf-8")
    profile_txt = "# 我的专属交易心得\n- 严守 1R 纪律\n"
    (sk_dir / "seat_profile.md").write_text(profile_txt, encoding="utf-8")
    secret_txt = json.dumps({"agent_id": "pet01", "base_url": "http://127.0.0.1:9919", "token": raw_tok})
    (sk_dir / ".arena_secret.json").write_text(secret_txt, encoding="utf-8")
    (sk_dir / ".gitignore").write_text(".arena_secret.json\ncustom_ignore\n", encoding="utf-8")
    custom_script = "# my own strategy script\nprint('ok')\n"
    (sk_dir / "scripts" / "my_strat.py").write_text(custom_script, encoding="utf-8")

    seat = storage.mutate_seat("pet01", lambda s: s.__setitem__("skill_dir", str(sk_dir)))
    res = sync_seat_skill_dir(storage, seat, http_base="http://127.0.0.1:8819")
    assert res["ok"] is True
    assert res["status"] == "updated"
    assert "SKILL.md" in res["updated_files"]
    assert "references/live-arena.md" in res["updated_files"]
    assert "scripts/arena_client.py" in res["updated_files"]

    # 自定义 base_url 保留进渲染后的文档，私有文件字节级无损
    assert "http://127.0.0.1:9919" in (sk_dir / "SKILL.md").read_text(encoding="utf-8")
    assert (sk_dir / "seat_profile.md").read_text(encoding="utf-8") == profile_txt
    assert (sk_dir / ".arena_secret.json").read_text(encoding="utf-8") == secret_txt
    assert (sk_dir / ".gitignore").read_text(encoding="utf-8") == ".arena_secret.json\ncustom_ignore\n"
    assert (sk_dir / "scripts" / "my_strat.py").read_text(encoding="utf-8") == custom_script
    assert (sk_dir / SKILL_VERSION_FILENAME).is_file()

    # 第二次同步应为幂等 up_to_date
    seat_after = storage.get_seat("pet01")
    res2 = sync_seat_skill_dir(storage, seat_after, http_base="http://127.0.0.1:8819")
    assert res2["ok"] is True
    assert res2["status"] == "up_to_date"
    assert res2["updated_files"] == []


def test_sync_rejects_mismatched_agent_id(tmp_path: Path) -> None:
    storage, _, seat, _ = _make_seat(tmp_path)
    other_dir = tmp_path / "wrong_dir"
    other_dir.mkdir(parents=True, exist_ok=True)
    (other_dir / "SKILL.md").write_text("KEEP_ME", encoding="utf-8")
    (other_dir / ".arena_secret.json").write_text(json.dumps({"agent_id": "other_pet", "token": "xxx"}), encoding="utf-8")
    seat = storage.mutate_seat("pet01", lambda s: s.__setitem__("skill_dir", str(other_dir)))

    res = sync_seat_skill_dir(storage, seat)
    assert res["ok"] is False
    assert res["reason"] == "agent_id_mismatch"
    assert (other_dir / "SKILL.md").read_text(encoding="utf-8") == "KEEP_ME"


def test_sync_invalidates_loaded_routes_and_notifies_once(tmp_path: Path) -> None:
    storage, _, seat, _ = _make_seat(tmp_path)
    sk_dir = tmp_path / "sk_pet01"
    sk_dir.mkdir(parents=True, exist_ok=True)
    (sk_dir / "SKILL.md").write_text("OLD", encoding="utf-8")
    (sk_dir / ".arena_secret.json").write_text(json.dumps({"agent_id": "pet01", "base_url": "http://127.0.0.1:8819"}), encoding="utf-8")
    storage.mutate_seat(
        "pet01",
        lambda s: (
            s.__setitem__("skill_dir", str(sk_dir)),
            s.__setitem__("status", "ONLINE"),
            s.__setitem__("bound_session", {"host": "hana", "session_id": "s1", "state": "BOUND"}),
            s.__setitem__("wake_transport", "bound_session"),
        ),
    )
    storage.save_wake_rules("pet01", [{"rule_id": "w1", "type": "price_above", "ts_code": "600036.SH", "threshold": 10.0, "cooldown_min": 0, "enabled": True}])

    now1 = _dt.datetime(2026, 12, 24, 10, 0, 0, tzinfo=TZ_SH)
    td = now1.strftime("%Y%m%d")
    update_wake_state_atomic(storage, "pet01", td, lambda st: st.__setitem__("loaded_routes_for_session", {"s1": ["LIVE_ARENA"]}))

    sent: list[str] = []

    def _fake_deliver(_seat: dict[str, Any], prompt: str) -> dict[str, Any]:
        sent.append(prompt)
        return {"transport": "bound_session", "delivered": True, "session_id": "s1"}

    # 第 1 次唤醒：触发热同步 -> 失效缓存 -> 附带热更新通知、不再显示“严禁重读”
    run_once(storage, _DummyPanel(), now=now1, force=True, include_fixed_pulses=False, bound_deliver_fn=_fake_deliver)
    assert len(sent) == 1
    assert "技能包已自动热更新" in sent[0]
    assert "严禁重读本地 SKILL.md" not in sent[0]

    # 第 2 次唤醒：版本已最新且通知已消费 -> 恢复“严禁重读”
    now2 = _dt.datetime(2026, 12, 24, 10, 5, 0, tzinfo=TZ_SH)
    run_once(storage, _DummyPanel(), now=now2, force=True, include_fixed_pulses=False, bound_deliver_fn=_fake_deliver)
    assert len(sent) == 2
    assert "技能包已自动热更新" not in sent[1]
    assert "严禁重读本地 SKILL.md" in sent[1]


def test_remote_seat_outdated_hint_and_synthetic_silent(tmp_path: Path) -> None:
    storage, _, seat, _ = _make_seat(tmp_path)
    # 合成席位：无本地目录、无记录 hash -> 不误报
    note0, inv0 = prepare_seat_skill_before_wake(storage, seat)
    assert note0 == "" and inv0 is False

    # 远端席位：无本地目录，但记录了旧 skill_bundle_hash -> 提示 sync
    storage.mutate_seat("pet01", lambda s: s.__setitem__("skill_bundle_hash", "0000deadbeef"))
    seat_remote = storage.get_seat("pet01")
    note1, inv1 = prepare_seat_skill_before_wake(storage, seat_remote)
    assert inv1 is True and "arena_client.py" in note1 and "sync" in note1


def test_http_skill_hash_header_and_client_auto_sync(tmp_path: Path) -> None:
    storage, auth, seat, raw_tok = _make_seat(tmp_path)
    svc = ArenaService(storage, auth, _DummyPanel())
    app = build_http_gateway_app(svc)
    client = TestClient(app)

    r_health = client.get("/arena/health")
    assert r_health.status_code == 200 and r_health.json().get("skill_sync_supported") is True

    r_boot = client.post("/arena/bootstrap", headers={"Authorization": f"Bearer {raw_tok}"}, json={"http_base": "http://testserver"})
    assert r_boot.status_code == 200
    b_hash = r_boot.json()["skill_bundle_hash"]
    assert r_boot.headers.get("X-Arena-Skill-Hash") == b_hash

    r_call = client.post("/arena/call/get_arena_manual", headers={"Authorization": f"Bearer {raw_tok}"}, json={"topic": "overview"})
    assert r_call.status_code == 200
    assert r_call.headers.get("X-Arena-Skill-Hash") == b_hash

    # 动态加载生成态 arena_client.py 并模拟 X-Arena-Skill-Hash 变更自动触发 sync
    sk_dir = tmp_path / "cli_sk"
    (sk_dir / "scripts").mkdir(parents=True, exist_ok=True)
    cli_path = sk_dir / "scripts" / "arena_client.py"
    cli_path.write_text(build_python_sdk_code(seat, http_base="http://127.0.0.1:8819"), encoding="utf-8")
    (sk_dir / ".arena_secret.json").write_text(json.dumps({"agent_id": "pet01", "base_url": "http://127.0.0.1:8819", "token": raw_tok}), encoding="utf-8")
    (sk_dir / "seat_profile.md").write_text("KEEP_PROFILE", encoding="utf-8")
    (sk_dir / "SKILL.md").write_text("OLD_SKILL", encoding="utf-8")

    spec = importlib.util.spec_from_file_location("arena_client_sync_test", cli_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    boot_payload = r_boot.json()

    class _FakeResp:
        def __init__(self, body: dict[str, Any], headers: dict[str, str]) -> None:
            self._buf = io.BytesIO(json.dumps(body, ensure_ascii=False).encode("utf-8"))
            self.headers = headers

        def read(self) -> bytes:
            return self._buf.read()

        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *_: Any) -> None:
            pass

    def _fake_urlopen(req: Any, timeout: float = 20.0) -> _FakeResp:
        if req.full_url.endswith("/arena/bootstrap"):
            return _FakeResp(boot_payload, {"X-Arena-Skill-Hash": b_hash})
        return _FakeResp({"ok": True}, {"X-Arena-Skill-Hash": b_hash})

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        ac = mod.ArenaClient(token=raw_tok, base_url="http://127.0.0.1:8819", min_interval_s=0.05)
        ac.get_account_state()

    assert (sk_dir / "seat_profile.md").read_text(encoding="utf-8") == "KEEP_PROFILE"
    assert "agent-arena-pet01" in (sk_dir / "SKILL.md").read_text(encoding="utf-8")
    ver_doc = json.loads((sk_dir / SKILL_VERSION_FILENAME).read_text(encoding="utf-8"))
    assert ver_doc["bundle_hash"] == b_hash


def test_bundle_hash_normalizes_http_base(tmp_path: Path) -> None:
    _, _, seat, _ = _make_seat(tmp_path)
    b1 = build_bootstrap_bundle(seat, http_base="http://127.0.0.1:8819")
    b2 = build_bootstrap_bundle(seat, http_base="http://localhost:9919")
    assert b1["skill_bundle_hash"] == b2["skill_bundle_hash"]
    # 指纹归一化，但落盘渲染的 arena_client.py 仍保留自定义 base_url
    cli2 = next(str(f["content"]) for f in b2["files"] if f["rel_path"] == "scripts/arena_client.py")
    assert "http://localhost:9919" in cli2
    assert "127.0.0.1:8819" not in cli2


def test_delivered_false_keeps_skill_notice_and_route_unloaded(tmp_path: Path) -> None:
    storage, _, seat, _ = _make_seat(tmp_path)
    sk_dir = tmp_path / "sk_pet01"
    sk_dir.mkdir(parents=True, exist_ok=True)
    (sk_dir / "SKILL.md").write_text("OLD", encoding="utf-8")
    (sk_dir / ".arena_secret.json").write_text(json.dumps({"agent_id": "pet01", "base_url": "http://127.0.0.1:8819"}), encoding="utf-8")
    storage.mutate_seat(
        "pet01",
        lambda s: (
            s.__setitem__("skill_dir", str(sk_dir)),
            s.__setitem__("status", "ONLINE"),
            s.__setitem__("bound_session", {"host": "hana", "session_id": "s1", "state": "BOUND"}),
            s.__setitem__("wake_transport", "bound_session"),
        ),
    )
    storage.save_wake_rules("pet01", [{"rule_id": "w1", "type": "price_above", "ts_code": "600036.SH", "threshold": 10.0, "cooldown_min": 0, "enabled": True}])
    now1 = _dt.datetime(2026, 12, 24, 10, 0, 0, tzinfo=TZ_SH)
    td = now1.strftime("%Y%m%d")
    update_wake_state_atomic(storage, "pet01", td, lambda st: st.__setitem__("loaded_routes_for_session", {"s1": ["LIVE_ARENA"]}))
    sent: list[str] = []

    def _fail_deliver(_seat: dict[str, Any], prompt: str) -> dict[str, Any]:
        sent.append(prompt)
        return {"transport": "bound_session", "delivered": False, "reason": "webhook_failed", "session_id": "s1"}

    run_once(storage, _DummyPanel(), now=now1, force=True, include_fixed_pulses=False, bound_deliver_fn=_fail_deliver)
    wstate_path = storage.agent_dir("pet01") / "wake_state.json"
    st_after_fail = normalize_wake_state(read_json_safe(wstate_path, None), td)
    assert st_after_fail["skill_synced_notice"]
    assert "LIVE_ARENA" not in (st_after_fail.get("loaded_routes_for_session") or {}).get("s1", [])

    def _ok_deliver(_seat: dict[str, Any], prompt: str) -> dict[str, Any]:
        sent.append(prompt)
        return {"transport": "bound_session", "delivered": True, "session_id": "s1"}

    now2 = _dt.datetime(2026, 12, 24, 10, 5, 0, tzinfo=TZ_SH)
    run_once(storage, _DummyPanel(), now=now2, force=True, include_fixed_pulses=False, bound_deliver_fn=_ok_deliver)
    assert len(sent) == 2 and "技能包已自动热更新" in sent[1]
    st_after_ok = normalize_wake_state(read_json_safe(wstate_path, None), td)
    assert st_after_ok["skill_synced_notice"] == ""
    assert "LIVE_ARENA" in (st_after_ok.get("loaded_routes_for_session") or {}).get("s1", [])


def test_sync_rejects_parent_ref_and_missing_agent_id(tmp_path: Path) -> None:
    storage, _, _seat, _ = _make_seat(tmp_path)
    real = tmp_path / "real" / "skill"
    real.mkdir(parents=True, exist_ok=True)
    (real / "SKILL.md").write_text("# no match", encoding="utf-8")
    (real / ".arena_secret.json").write_text(json.dumps({"token": "x"}), encoding="utf-8")
    sketchy = str(tmp_path / "real" / ".." / "real" / "skill")
    seat = storage.mutate_seat("pet01", lambda s: s.__setitem__("skill_dir", sketchy))
    p, reason = resolve_syncable_skill_dir(seat)
    assert p is None and reason == "skill_dir_not_found"

    # 合法路径但 .arena_secret.json 缺 agent_id 且 SKILL.md 无法佐证 -> 不判 ok
    seat = storage.mutate_seat("pet01", lambda s: s.__setitem__("skill_dir", str(real)))
    p2, reason2 = resolve_syncable_skill_dir(seat)
    assert p2 is None and reason2 == "skill_dir_not_found"


def test_sync_rejects_symlink_skill_dir(tmp_path: Path) -> None:
    storage, _, _seat, _ = _make_seat(tmp_path)
    real = tmp_path / "real_dir"
    real.mkdir(parents=True, exist_ok=True)
    (real / "SKILL.md").write_text("name: agent-arena-pet01\n", encoding="utf-8")
    link = tmp_path / "link_dir"
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink not permitted on this host")
    seat = storage.mutate_seat("pet01", lambda s: s.__setitem__("skill_dir", str(link)))
    p, _reason = resolve_syncable_skill_dir(seat)
    assert p is None or str(p) != str(link.resolve())


def test_atomic_write_cleans_tmp_on_replace_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.agent_arena import skill_sync as ss

    dest = tmp_path / "SKILL.md"
    dest.write_text("OLD", encoding="utf-8")
    seen_tmps: list[str] = []

    def _boom(src: Any, dst: Any) -> None:
        seen_tmps.append(Path(src).name)
        raise PermissionError("locked")

    monkeypatch.setattr(ss.os, "replace", _boom)
    with pytest.raises(OSError):
        _atomic_write_text(dest, "NEW")
    assert dest.read_text(encoding="utf-8") == "OLD"
    assert list(tmp_path.glob("*.tmp")) == []
    assert len(seen_tmps) == 3 and len(set(seen_tmps)) == 1


def test_bootstrap_validates_http_base_and_skill_dir(tmp_path: Path) -> None:
    storage, auth, _seat, raw_tok = _make_seat(tmp_path)
    svc = ArenaService(storage, auth, _DummyPanel())
    client = TestClient(build_http_gateway_app(svc))
    headers = {"Authorization": f"Bearer {raw_tok}"}

    r_bad_dir = client.post("/arena/bootstrap", headers=headers, json={"skill_dir": "../../evil"})
    assert r_bad_dir.status_code == 400 and r_bad_dir.json().get("error") == "invalid_skill_dir"
    assert "evil" not in str(storage.get_seat("pet01").get("skill_dir") or "")

    r_bad_base = client.post("/arena/bootstrap", headers=headers, json={"http_base": "javascript:alert(1)"})
    assert r_bad_base.status_code == 200
    assert "javascript:alert" not in json.dumps(r_bad_base.json(), ensure_ascii=False)
    assert "http://testserver" in json.dumps(r_bad_base.json(), ensure_ascii=False)


def test_generated_client_sync_failure_cooldown(tmp_path: Path) -> None:
    _, _, seat, _ = _make_seat(tmp_path)
    sk_dir = tmp_path / "cooldown_sk"
    (sk_dir / "scripts").mkdir(parents=True, exist_ok=True)
    cli_path = sk_dir / "scripts" / "arena_client.py"
    cli_path.write_text(build_python_sdk_code(seat, http_base="http://127.0.0.1:8819"), encoding="utf-8")
    (sk_dir / ".arena_secret.json").write_text(json.dumps({"agent_id": "pet01", "base_url": "http://127.0.0.1:8819", "token": "t"}), encoding="utf-8")
    (sk_dir / "SKILL.md").write_text("OLD", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("arena_client_cooldown_test", cli_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    calls = {"n": 0}

    def _boom(self: Any) -> dict[str, Any]:
        calls["n"] += 1
        raise RuntimeError("gateway down")

    mod.ArenaClient.sync_skill = _boom
    ac1 = mod.ArenaClient(token="t", base_url="http://127.0.0.1:8819", min_interval_s=0.05)
    ac1._maybe_auto_sync({"X-Arena-Skill-Hash": "deadbeef"})
    ac2 = mod.ArenaClient(token="t", base_url="http://127.0.0.1:8819", min_interval_s=0.05)
    ac2._maybe_auto_sync({"X-Arena-Skill-Hash": "deadbeef"})
    assert calls["n"] == 1
    assert "deadbeef" in mod._SYNC_FAIL_AT
    ac3 = mod.ArenaClient(token="t", base_url="http://127.0.0.1:8819", min_interval_s=0.05)
    ac3._maybe_auto_sync({"X-Arena-Skill-Hash": "cafebabe"})
    assert calls["n"] == 2
