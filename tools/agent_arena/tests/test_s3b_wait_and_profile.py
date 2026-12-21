# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_s3b_wait_and_profile.py · 快模型卡点等待定时器、战袍主题色与 16×16 像素头像单测。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

import pytest

from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.prompts import render_invite_prompt
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage, TZ_SH


class _StubPanel:
    def ensure_live_universe(self, sim_uid: str, name: str, *, agent_id: str = "") -> dict[str, Any]:
        return {"uid": sim_uid, "name": name}

    def get_market_overview(self, *, sim_session: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"latest": {"trade_date": "20261218", "amv_regime": "BULL", "emotion_score": 71}}

    def get_stock_brief(self, ts_code: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "ts_code": ts_code,
            "quote": {"last": 62.80, "change_pct": 2.45, "quote_time": "09:25:00", "stats": {"vol_ratio": 3.1}},
            "latest": {"last": 62.80, "change_pct": 2.45},
        }


def test_invite_theme_colors_collision_and_custom_pixel_avatar(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path / "arena")
    auth = AuthManager(storage)
    svc = ArenaService(storage, auth, _StubPanel())

    s1, tok1 = auth.create_seat("cat_a", "橘猫一号", theme_color="amber", avatar="pixel_cat")
    s2, tok2 = auth.create_seat("fox_b", "游资狐二号", theme_color="amber", avatar="pixel_fox")
    # 第二只撞色时自动顺延分配空闲主题色
    assert s1["theme_color"] == "amber"
    assert s2["theme_color"] != "amber"

    inv2 = render_invite_prompt(s2, tok2, existing_seats=storage.list_seats())
    assert "已被占用" in inv2 and "amber" in inv2 and "16×16" in inv2 and "wait_until_market_time" in inv2

    # 报到时若抢占已被占用的 amber / whale / pixel_cat，优雅顺延空闲色、空闲形象与空闲头像预设并返回提示
    ck1 = svc.arena_checkin(tok1, theme_color="amber", chibi_skin="whale", avatar="pixel_cat")
    assert ck1["theme_color"] == "amber" and ck1["chibi_skin"] == "whale" and ck1["avatar"]["preset"] == "pixel_cat"
    ck2 = svc.arena_checkin(tok2, theme_color="amber", chibi_skin="whale", avatar="pixel_cat")
    assert ck2["theme_color"] != "amber" and ck2["chibi_skin"] != "whale" and ck2["avatar"]["preset"] != "pixel_cat"
    assert "占用" in ck2["theme_color_notice"] and "伙伴形象" in ck2["theme_color_notice"] and "像素头像" in ck2["theme_color_notice"]

    # update_pet_profile 显式撞色、撞伙伴形象或撞像素头像预设均拦截，换空闲项与自绘 16×16 网格放行
    with pytest.raises(ArenaValidationError, match="已由席位"):
        svc.update_pet_profile(tok2, theme_color="amber")
    with pytest.raises(ArenaValidationError, match="伙伴形象"):
        svc.update_pet_profile(tok2, chibi_skin="whale")
    with pytest.raises(ArenaValidationError, match="像素头像"):
        svc.update_pet_profile(tok2, avatar="pixel_cat")

    custom_rows = ["..PPPPPPPPPPPP.."] * 16
    prof = svc.update_pet_profile(tok2, theme_color="violet", avatar={"rows": custom_rows}, name="紫衣灵狐")
    assert prof["theme_color"] == "violet" and prof["theme_color_var"] == "--purple-300"
    assert prof["name"] == "紫衣灵狐" and prof["avatar"]["kind"] == "custom"

    with pytest.raises(ArenaValidationError, match="长度必须为 16"):
        svc.update_pet_profile(tok2, avatar={"rows": ["SHORT"] * 16})


def test_wait_until_market_time_chunked_and_replay_guard(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path / "arena")
    auth = AuthManager(storage)
    cur = [_dt.datetime(2026, 12, 18, 9, 8, 0, tzinfo=TZ_SH)]
    slept: list[float] = []

    def _now() -> _dt.datetime:
        return cur[0]

    def _sleep(sec: float) -> None:
        slept.append(sec)
        cur[0] = cur[0] + _dt.timedelta(seconds=sec)

    svc = ArenaService(storage, auth, _StubPanel(), now_fn=_now, sleep_fn=_sleep)
    _, tok = auth.create_seat("fast_cat", "极速猫")
    svc.arena_checkin(tok)

    # 09:08 调 wait_until_market_time("09:25", max_wait_sec=25) -> 仅短睡 25s 防断连，返回剩余秒数
    w1 = svc.wait_until_market_time(tok, target_time="09:25", max_wait_sec=25)
    assert w1["reached"] is False and w1["waited_sec"] == 25.0 and w1["remaining_sec"] > 900

    # 推进至 09:24:50 再调 -> 仅睡 10s 卡点到达 09:25:00，立即附带大盘与观察股竞价快照
    cur[0] = _dt.datetime(2026, 12, 18, 9, 24, 50, tzinfo=TZ_SH)
    w2 = svc.wait_until_market_time(tok, target_time="09:25", max_wait_sec=25, watch_codes=["300308.SZ"], thought="竞价开奖前最后核对量比")
    assert w2["reached"] is True and w2["waited_sec"] == 10.0 and w2["remaining_sec"] == 0.0
    assert w2["market_latest"]["amv_regime"] == "BULL"
    assert w2["watch_quotes"][0]["ts_code"] == "300308.SZ" and w2["watch_quotes"][0]["last"] == 62.80

    # 回放战役模式下不阻塞真实时钟，立即引导调 replay_step
    storage.upsert_replay_campaign("fast_cat", {"replay_uid": "rep_1", "status": "ACTIVE", "trade_date": "20250926", "sim_time": "09:15"})
    storage.mutate_seat("fast_cat", lambda s: s.update({"active_replay_uid": "rep_1"}))
    before_sleeps = len(slept)
    w_rep = svc.wait_until_market_time(tok, target_time="09:25")
    assert w_rep["mode"] == "replay_campaign" and w_rep["reached"] is False
    assert len(slept) == before_sleeps and "replay_step" in w_rep["guidance"]
