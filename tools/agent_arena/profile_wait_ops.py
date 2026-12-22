# -*- coding: utf-8 -*-
"""tools/agent_arena/profile_wait_ops.py · 战袍主题色/像素头像更新与快模型盘前卡点等待定时器算子。"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Callable

from tools.agent_arena import avatar_spec as _av, replay_ops as _replay_ops, spectate_pacing as _pacing
from tools.agent_arena.auth import ArenaError, ArenaValidationError
from tools.agent_arena.panel_client import PanelClient, normalize_ts_code
from tools.agent_arena.storage import ArenaStorage, TZ_SH


def update_pet_profile_op(
    storage: ArenaStorage,
    seat: dict[str, Any],
    *,
    theme_color: str | None = None,
    avatar: Any = None,
    chibi_skin: str | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """更新席位战袍主题色（防撞色校验）、16×16 像素头像或显示昵称。"""
    if theme_color is None and avatar is None and chibi_skin is None and not (name and str(name).strip()):
        avail = _av.list_theme_color_availability(storage.list_seats(), exclude_agent_id=seat["agent_id"])
        vis = _av.resolve_seat_visuals(seat)
        return {"ok": True, "agent_id": seat["agent_id"], "name": seat["name"], **vis, "theme_colors": avail}

    all_seats = storage.list_seats()
    next_color = str(seat.get("theme_color") or "").strip().lower()
    if theme_color is not None and str(theme_color).strip():
        try:
            req_c = _av.normalize_theme_color(theme_color)
        except ValueError as exc:
            raise ArenaValidationError(str(exc), error_code="invalid_theme_color") from None
        avail = _av.list_theme_color_availability(all_seats, exclude_agent_id=seat["agent_id"])
        free_ids = [r["id"] for r in avail if r["available"]]
        row = next((r for r in avail if r["id"] == req_c), None)
        if row and not row["available"]:
            owner = row.get("occupied_by") or {}
            raise ArenaValidationError(
                f"主题色 {req_c} 已由席位「{owner.get('name') or owner.get('agent_id')}」选用；当前可选空闲主题色: {free_ids}",
                error_code="theme_color_occupied",
                details={"occupied_by": owner, "available_theme_colors": free_ids},
            )
        next_color = req_c

    next_av = seat.get("avatar")
    if avatar is not None:
        try:
            next_av = _av.normalize_avatar(avatar)
        except ValueError as exc:
            raise ArenaValidationError(str(exc), error_code="invalid_avatar") from None
        prev_rows = (seat.get("avatar") or {}).get("rows") if isinstance(seat.get("avatar"), dict) else None
        if next_av.get("rows") != prev_rows:
            av_pid = _av._preset_id_of_avatar(next_av)
            if av_pid:
                av_avail = _av.list_avatar_preset_availability(all_seats, exclude_agent_id=seat["agent_id"])
                av_free = [r["id"] for r in av_avail if r["available"]]
                av_row = next((r for r in av_avail if r["id"] == av_pid), None)
                if av_row and not av_row["available"]:
                    owner = av_row.get("occupied_by") or {}
                    raise ArenaValidationError(
                        f"像素头像 {av_pid} 已由席位「{owner.get('name') or owner.get('agent_id')}」选用；当前可选空闲头像: {av_free}",
                        error_code="avatar_occupied",
                        details={"occupied_by": owner, "available_avatar_presets": av_free},
                    )

    next_skin: str | None = None
    if chibi_skin is not None:
        cur_skin = str(seat.get("chibi_skin") or "").strip().lower()
        try:
            next_skin = _av.normalize_chibi_skin(chibi_skin, allow_empty=True, allowed_extra={cur_skin} if cur_skin else None)
        except ValueError as exc:
            raise ArenaValidationError(str(exc), error_code="invalid_chibi_skin") from None
        if next_skin and next_skin != cur_skin:
            sk_avail = _av.list_chibi_skin_availability(all_seats, exclude_agent_id=seat["agent_id"])
            sk_free = [r["id"] for r in sk_avail if r["available"]]
            sk_row = next((r for r in sk_avail if r["id"] == next_skin), None)
            if sk_row and not sk_row["available"]:
                owner = sk_row.get("occupied_by") or {}
                raise ArenaValidationError(
                    f"伙伴形象 {next_skin} 已由席位「{owner.get('name') or owner.get('agent_id')}」选用；当前可选空闲形象: {sk_free}",
                    error_code="chibi_skin_occupied",
                    details={"occupied_by": owner, "available_chibi_skins": sk_free},
                )
    clean_name = str(name).strip()[:48] if (name is not None and str(name).strip()) else ""

    def _mut(s: dict[str, Any]) -> None:
        if next_color:
            s["theme_color"] = next_color
        if next_av is not None:
            s["avatar"] = next_av
        if next_skin is not None:
            s["chibi_skin"] = next_skin
        if clean_name:
            s["name"] = clean_name

    updated = storage.mutate_seat(seat["agent_id"], _mut)
    vis = _av.resolve_seat_visuals(updated)
    avail_after = _av.list_theme_color_availability(storage.list_seats(), exclude_agent_id=seat["agent_id"])
    return {
        "ok": True, "agent_id": updated["agent_id"], "name": updated["name"],
        **vis, "available_theme_colors": [r["id"] for r in avail_after if r["available"]],
    }


def wait_until_market_time_op(
    storage: ArenaStorage,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    now_fn: Callable[[], _dt.datetime],
    sleep_fn: Callable[[float], None],
    target_time: str = "09:25",
    max_wait_sec: float = 25.0,
    watch_codes: list[str] | None = None,
    thought: str = "",
) -> dict[str, Any]:
    """快模型盘前/盘中卡点等待定时器（单次安全切片 <=45s 防 MCP 超时，到点即附大盘与观察股最新快照返回）。"""
    target_uid, mode, _, camp = _replay_ops.resolve_replay_context(storage, seat, None)
    raw_tm = str(target_time or "09:25").strip()
    parts = raw_tm.split(":")
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
        raise ArenaValidationError(f"target_time 格式必须为 HH:MM 或 HH:MM:SS（收到 {target_time!r}）", error_code="invalid_target_time")
    hh, mm = int(parts[0]), int(parts[1])
    ss = int(parts[2]) if len(parts) == 3 else 0
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        raise ArenaValidationError(f"target_time 超出 00:00~23:59 范围: {target_time!r}", error_code="invalid_target_time")
    norm_target = f"{hh:02d}:{mm:02d}:{ss:02d}" if ss else f"{hh:02d}:{mm:02d}"

    if mode == "replay_campaign" and isinstance(camp, dict):
        return {
            "ok": True, "mode": mode, "reached": False, "waited_sec": 0.0,
            "sim_time": camp.get("sim_time"), "target_time": norm_target,
            "guidance": f"当前处于历史回放战役（虚拟时钟 {camp.get('sim_time')}），无需等待真实时钟，请直接调用 replay_step(target_time='{norm_target[:5]}') 推进！",
        }

    cap_wait = max(0.0, min(45.0, float(max_wait_sec if max_wait_sec is not None else 25.0)))
    now0 = now_fn()
    now0 = now0.astimezone(TZ_SH) if now0.tzinfo is not None else now0.replace(tzinfo=TZ_SH)
    target_dt = now0.replace(hour=hh, minute=mm, second=ss, microsecond=0)
    rem0 = (target_dt - now0).total_seconds()

    waited = 0.0
    if rem0 > 0 and cap_wait > 0:
        sleep_dur = min(rem0, cap_wait)
        sleep_fn(sleep_dur)
        waited = round(sleep_dur, 2)

    now1 = now_fn()
    now1 = now1.astimezone(TZ_SH) if now1.tzinfo is not None else now1.replace(tzinfo=TZ_SH)
    if waited > 0 and now1 <= now0:
        now1 = now0 + _dt.timedelta(seconds=waited)
    rem1 = max(0.0, round((target_dt - now1).total_seconds(), 2))
    already_passed = rem0 < 0
    reached = rem1 <= 0.05

    if clean_th := _pacing.clean_thought(thought):
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode="live_paper",
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            payload={"tool": "wait_until_market_time", "target_time": norm_target, "reached": reached, "thought": clean_th},
        )

    out: dict[str, Any] = {
        "already_passed": already_passed,
        **({"guidance": f"目标时刻 {norm_target} 已过（当前 {now0.strftime('%H:%M:%S')}），无需等待。"} if already_passed else {}),
        "ok": True, "mode": "live_paper", "target_time": norm_target,
        "now_time": now1.strftime("%H:%M:%S"), "reached": reached,
        "waited_sec": waited, "remaining_sec": 0.0 if reached else rem1,
    }
    if not reached:
        out["guidance"] = (
            f"距离 {norm_target} 还有 {rem1:.0f} 秒（单次切片等待 {waited:.0f}s 以保持 MCP 连接不断线）。"
            f"你可继续调用 wait_until_market_time(target_time='{norm_target}') 直到 reached=True，或先行收工交由 09:25 哨兵唤醒。"
        )
        return out

    try:
        mkt = panel.get_market_overview()
        out["market_latest"] = mkt.get("latest") if isinstance(mkt, dict) else None
    except ArenaError:
        out["market_latest"] = None

    quotes: list[dict[str, Any]] = []
    for raw_c in (watch_codes or [])[:6]:
        nc = normalize_ts_code(str(raw_c or ""))
        if not nc:
            continue
        try:
            br = panel.get_stock_brief(nc, daily_limit=5, include_news=False, style_profile=seat["style_profile"])
            q = br.get("quote") if isinstance(br.get("quote"), dict) else {}
            quotes.append({
                "ts_code": nc, "last": q.get("last"), "change_pct": q.get("change_pct"),
                "quote_time": q.get("quote_time"), "vol_ratio": (q.get("stats") or {}).get("vol_ratio"),
            })
        except ArenaError:
            continue
    if quotes:
        out["watch_quotes"] = quotes
    if not already_passed:
        out["guidance"] = f"已到达 {norm_target}！请结合最新竞价/盘面快照做最后一次短思考并拍板。"
    return out
