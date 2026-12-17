# -*- coding: utf-8 -*-
"""tools/agent_arena/replay_ops.py · 单宠全景时光机战役 7 工具与防剧透上下文解析。"""
from __future__ import annotations

import copy
from typing import Any

from tools.agent_arena import blind_mask as _bm
from tools.agent_arena.auth import ArenaError, ArenaForbiddenError, ArenaValidationError, AuthManager
from tools.agent_arena.panel_client import PanelClient, normalize_ts_code
from tools.agent_arena.storage import ArenaStorage, now_str


def resolve_replay_context(
    storage: ArenaStorage, seat: dict[str, Any], replay_uid: str | None = None,
) -> tuple[str, str, str | None, dict[str, Any] | None]:
    """解析当前工具调用的执行上下文：(target_sim_uid, mode, sim_session, campaign_record)。"""
    raw = str(replay_uid or "").strip()
    if raw.lower() == "live":
        return str(seat["sim_uid"]), "live_paper", None, None

    active_uid = str(seat.get("active_replay_uid") or "").strip()
    owned = {str(x) for x in (seat.get("replay_uids") or []) if x}
    if active_uid:
        owned.add(active_uid)

    if raw:
        if raw not in owned:
            raise ArenaForbiddenError(f"席位 {seat['agent_id']} 无权访问全景战役 {raw}（仅允许操作本人发起的战役）", error_code="replay_forbidden")
        return raw, "replay_campaign", raw, storage.get_replay_campaign(seat["agent_id"], raw)

    if active_uid:
        camp = storage.get_replay_campaign(seat["agent_id"], active_uid)
        if camp is None or str(camp.get("status") or "ACTIVE").upper() == "ACTIVE":
            return active_uid, "replay_campaign", active_uid, camp

    return str(seat["sim_uid"]), "live_paper", None, None


def _require_replay_owner(storage: ArenaStorage, seat: dict[str, Any], replay_uid: str = "") -> tuple[str, dict[str, Any]]:
    uid = str(replay_uid or seat.get("active_replay_uid") or "").strip()
    if not uid:
        raise ArenaValidationError("当前无活跃全景战役，请先调用 replay_start 或显式传入 replay_uid。", error_code="no_active_replay")
    owned = {str(x) for x in (seat.get("replay_uids") or []) if x}
    if seat.get("active_replay_uid"):
        owned.add(str(seat["active_replay_uid"]))
    if uid not in owned:
        raise ArenaForbiddenError(f"席位 {seat['agent_id']} 无权访问全景战役 {uid}", error_code="replay_forbidden")
    camp = storage.get_replay_campaign(seat["agent_id"], uid) or {
        "replay_uid": uid, "agent_id": seat["agent_id"], "status": "ACTIVE",
        "blind_mode": False, "blind_spec": None, "day_reports": [], "anomalies": [],
    }
    return uid, camp


def _snapshot_from_session(camp: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
    out = copy.deepcopy(camp)
    if not isinstance(session, dict):
        return out
    out.update({
        "name": str(session.get("name") or out.get("name") or out.get("replay_uid") or ""),
        "start_date": str(session.get("start_date") or out.get("start_date") or ""),
        "trade_date": str(session.get("trade_date") or session.get("as_of_date") or out.get("trade_date") or ""),
        "sim_time": str(session.get("sim_time") or session.get("as_of_time") or out.get("sim_time") or "08:30:00"),
        "day_index": int(session.get("day_index") or out.get("day_index") or 1),
        "campaign_days": int(session.get("campaign_days") or out.get("campaign_days") or 5),
        "phase": str(session.get("phase") or out.get("phase") or "premarket"),
        "phase_label": str(session.get("phase_label") or out.get("phase_label") or "盘前晨读"),
        "revealed": bool(session.get("revealed", out.get("revealed", False))),
        "can_next_day": bool(session.get("can_next_day", False)),
        "equity": session.get("equity"), "cash": session.get("cash"), "market_value": session.get("market_value"),
        "return_pct": session.get("return_pct"), "day_pnl_pct": session.get("day_pnl_pct"),
        "position_count": int(session.get("position_count") or 0),
    })
    return out


def _log_ev(
    storage: ArenaStorage, agent_id: str, uid: str, epoch: int, camp: dict[str, Any],
    event_type: str, payload: dict[str, Any], *, trade_date: str = "", sim_time: str = "",
) -> None:
    storage.append_event(
        agent_id=agent_id, sim_uid=uid, mode="replay_campaign", session_epoch=epoch,
        event_type=event_type,
        trade_date=trade_date or str(camp.get("trade_date") or ""),
        sim_time=sim_time or str(camp.get("sim_time") or "08:30:00"),
        payload=payload,
    )


def _maybe_mask_and_save(
    storage: ArenaStorage, agent_id: str, camp: dict[str, Any], payload: dict[str, Any], *, day_index: int | None = None,
) -> dict[str, Any]:
    if not camp.get("blind_mode") or not isinstance(camp.get("blind_spec"), dict):
        storage.upsert_replay_campaign(agent_id, camp)
        return payload
    spec = camp["blind_spec"]
    masked = _bm.mask_payload(spec, payload, current_day_index=day_index or camp.get("day_index"))
    camp["blind_spec"] = spec
    storage.upsert_replay_campaign(agent_id, camp)
    return masked


def mask_tool_output_if_blind(
    storage: ArenaStorage, seat: dict[str, Any], camp: dict[str, Any] | None, payload: dict[str, Any],
) -> dict[str, Any]:
    """供情报/交易工具在盲测战役中统一脱敏输出并持久化新增的代号映射。"""
    if not isinstance(camp, dict) or not camp.get("blind_mode") or not isinstance(camp.get("blind_spec"), dict):
        return payload
    spec = copy.deepcopy(camp["blind_spec"])
    masked = _bm.mask_payload(spec, payload, current_day_index=camp.get("day_index"))
    camp_updated = {**copy.deepcopy(camp), "blind_spec": spec}
    storage.upsert_replay_campaign(seat["agent_id"], camp_updated)
    return masked


# ============================================================ 7 个全景战役工具


def replay_list_presets(storage: ArenaStorage, panel: PanelClient, seat: dict[str, Any]) -> dict[str, Any]:
    doc = panel.request_json("GET", "/api/p/sim/replay/windows", use_cache=True)
    active_uid = str(seat.get("active_replay_uid") or "") or None
    active_camp = storage.get_replay_campaign(seat["agent_id"], active_uid) if active_uid else None
    return {
        "ok": True, "active_replay_uid": active_uid,
        "active_campaign": {k: active_camp.get(k) for k in ("replay_uid", "name", "day_index", "campaign_days", "phase", "blind_mode", "status")} if isinstance(active_camp, dict) else None,
        "windows": doc.get("windows") or {}, "presets": doc.get("presets") or [],
    }


def replay_start(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, start_date: str = "", preset_id: str = "", campaign_days: int = 5,
    initial_cash: float = 100000.0, name: str = "", watchlist: list[str] | None = None, blind_mode: bool = False,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    if cur_active := str(seat.get("active_replay_uid") or "").strip():
        cur_rec = storage.get_replay_campaign(seat["agent_id"], cur_active)
        if cur_rec is None or str(cur_rec.get("status") or "ACTIVE").upper() == "ACTIVE":
            raise ArenaError(
                f"当前已有进行中的全景战役 {cur_active}，请先调用 replay_stop() 结束并归档后再开启新战役。",
                status_code=409, error_code="active_replay_exists", details={"active_replay_uid": cur_active},
            )

    eff_start, eff_days, eff_name, pid = str(start_date or "").strip(), max(1, min(30, int(campaign_days or 5))), str(name or "").strip(), str(preset_id or "").strip()
    if pid and not eff_start:
        win_doc = panel.request_json("GET", "/api/p/sim/replay/windows", use_cache=True)
        matched = next((p for p in (win_doc.get("presets") or []) if isinstance(p, dict) and str(p.get("id") or "") == pid), None)
        if matched is None:
            raise ArenaValidationError(f"未找到预设战役 preset_id={pid!r}，请先调用 replay_list_presets() 查看可用预设。")
        eff_start = str(matched.get("start_date") or "")
        if campaign_days == 5 and matched.get("campaign_days"):
            eff_days = max(1, min(30, int(matched["campaign_days"])))
        eff_name = eff_name or str(matched.get("title") or "")
    if not eff_start:
        raise ArenaValidationError("replay_start 必须提供 start_date（YYYYMMDD）或有效的 preset_id。")

    wl_clean = [normalize_ts_code(c) for c in (watchlist or []) if normalize_ts_code(c)]
    body: dict[str, Any] = {
        "start_date": eff_start, "campaign_days": eff_days, "initial_cash": float(initial_cash or 100000.0),
        "name": eff_name or f"宠物战役·{seat['name']}", "preset_id": pid or None, "watchlist": wl_clean or None,
        "set_active": False,  # 硬红线：绝不抢占人类全局 active_replay_id
        "meta": {"arena_agent_id": seat["agent_id"], "blind_mode": bool(blind_mode), "preset_id": pid or None},
    }
    res = panel.request_json("POST", "/api/p/sim/replay/start", json_body=body)
    session = res.get("session") if isinstance(res, dict) else {}
    replay_uid = str((session or {}).get("uid") or (session or {}).get("session_id") or "")
    if not replay_uid:
        raise ArenaValidationError("全景战役启动失败：未返回 replay_uid")

    real_start = str((session or {}).get("start_date") or eff_start)
    blind_spec = _bm.create_blind_spec(replay_uid, real_start) if blind_mode else None
    if blind_spec is not None:
        for row in (session or {}).get("watchlist") or []:
            if isinstance(row, dict) and row.get("code"):
                _bm.register_code(blind_spec, str(row["code"]), str(row.get("name") or ""))

    camp = _snapshot_from_session({
        "replay_uid": replay_uid, "agent_id": seat["agent_id"], "preset_id": pid or None,
        "initial_cash": round(float(initial_cash or 100000.0), 2), "blind_mode": bool(blind_mode),
        "blind_spec": blind_spec, "status": "ACTIVE", "started_at": now_str(), "ended_at": None,
        "day_reports": [], "anomalies": [], "final_summary": None,
    }, session)

    def _bind(s: dict[str, Any]) -> None:
        s["active_replay_uid"] = replay_uid
        uids = list(s.get("replay_uids") or [])
        if replay_uid not in uids:
            uids.append(replay_uid)
        s["replay_uids"] = uids[-50:]

    storage.mutate_seat(seat["agent_id"], _bind)
    _log_ev(storage, seat["agent_id"], replay_uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_start", "replay_uid": replay_uid, "preset_id": pid or None,
        "name": camp.get("name"), "start_date": real_start, "campaign_days": eff_days, "blind_mode": bool(blind_mode),
    })
    out: dict[str, Any] = {"ok": True, "replay_uid": replay_uid, "mode": "replay_campaign", "blind_mode": bool(blind_mode), "session": session}
    if blind_mode:
        out["blind_notice"] = "防背题盲测罩已开启：日期已匿名化（Day-001 起），证券代码/名称已映射为 STK-*，价格与资金已同比例缩放；可直接传 STK-* 与缩放价格查票或下单。"
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out, day_index=1)


def replay_step(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "", minutes: int | None = None, step: str | None = None,
    target_time: str | None = None, ignore_breakpoints: bool = False, auto_pause: bool = True,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    body: dict[str, Any] = {"session_id": uid, "ignore_breakpoints": bool(ignore_breakpoints), "auto_pause": bool(auto_pause), "fast": False}
    if minutes is not None:
        body["minutes"] = int(minutes)
    if step is not None:
        body["step"] = str(step)
    if target_time is not None:
        body["target_time"] = str(target_time)

    res = panel.request_json("POST", "/api/p/sim/replay/step", json_body=body)
    panel.invalidate_session_cache(uid)
    session = res.get("session") if isinstance(res, dict) else {}
    camp = _snapshot_from_session(camp, session)
    events = list(res.get("events") or []) if isinstance(res, dict) else []

    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_step", "replay_uid": uid, "minutes": minutes, "step": step, "target_time": target_time,
        "breakpoint_hit": bool(res.get("breakpoint_hit", False)), "notice": str(res.get("notice") or ""), "event_count": len(events),
    })
    for ev in events:
        if isinstance(ev, dict) and str(ev.get("kind") or "") in ("cond_executed", "cond_trigger", "cond_pending"):
            _log_ev(storage, seat["agent_id"], uid, epoch, camp, "COND_TRIGGER", {"replay_uid": uid, **ev})

    out = {
        "ok": True, "replay_uid": uid, "blind_mode": bool(camp.get("blind_mode")),
        "breakpoint_hit": bool(res.get("breakpoint_hit", False)), "breakpoint_msg": res.get("breakpoint_msg") or "",
        "notice": res.get("notice") or "", "events": events, "triggered_alerts": res.get("triggered_alerts") or [], "session": session,
    }
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out)


def replay_jump_anomaly(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "", amp_pct: float = 1.5, vol_mult: float = 3.0,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    res = panel.request_json("POST", "/api/p/sim/replay/jump_anomaly", json_body={"session_id": uid, "amp_pct": float(amp_pct), "vol_mult": float(vol_mult)})
    panel.invalidate_session_cache(uid)
    session = res.get("session") if isinstance(res, dict) else {}
    camp = _snapshot_from_session(camp, session)
    anomaly = res.get("anomaly") if isinstance(res, dict) else None
    if res.get("found") and isinstance(anomaly, dict):
        camp["anomalies"] = (list(camp.get("anomalies") or []) + [{"trade_date": camp.get("trade_date"), "sim_time": camp.get("sim_time"), **anomaly}])[-40:]

    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_jump_anomaly", "replay_uid": uid, "found": bool(res.get("found", False)),
        "anomaly": anomaly, "notice": str(res.get("notice") or ""),
    })
    out = {
        "ok": True, "replay_uid": uid, "blind_mode": bool(camp.get("blind_mode")),
        "found": bool(res.get("found", False)), "anomaly": anomaly, "notice": res.get("notice") or "",
        "events": res.get("events") or [], "session": session,
    }
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out)


def replay_reveal(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    res = panel.request_json("POST", "/api/p/sim/replay/reveal", json_body={"session_id": uid})
    panel.invalidate_session_cache(uid)
    session = res.get("session") if isinstance(res, dict) else {}
    reveal = res.get("reveal") if isinstance(res, dict) else {}
    camp = _snapshot_from_session(camp, session)
    lp = (reveal.get("left_pane") or {}) if isinstance(reveal, dict) else {}

    day_rec = {
        "day_index": int(camp.get("day_index") or 1), "trade_date": str(camp.get("trade_date") or ""),
        "equity": camp.get("equity"), "day_pnl": lp.get("day_pnl"), "day_pnl_pct": lp.get("day_pnl_pct"),
        "return_pct": camp.get("return_pct"), "violation_count": int(lp.get("violation_count") or 0),
        "discipline_clean": bool(lp.get("discipline_clean", True)), "tilt_score": lp.get("tilt_score"),
    }
    camp["day_reports"] = [r for r in (camp.get("day_reports") or []) if int(r.get("day_index") or 0) != day_rec["day_index"]] + [day_rec]
    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_reveal", "replay_uid": uid, "day_index": day_rec["day_index"],
        "day_pnl_pct": day_rec["day_pnl_pct"], "return_pct": day_rec["return_pct"],
        "violation_count": day_rec["violation_count"], "discipline_clean": day_rec["discipline_clean"],
    }, sim_time="15:00:00")

    is_blind = bool(camp.get("blind_mode") and isinstance(camp.get("blind_spec"), dict))
    can_next = bool((session or {}).get("can_next_day", False))
    out: dict[str, Any] = {"ok": True, "replay_uid": uid, "blind_mode": is_blind, "notice": res.get("notice") or "", "reveal": reveal, "session": session}
    if is_blind and can_next:
        out["blind_locked_until_finish"] = True
        out["notice"] = f"第 {day_rec['day_index']} 日盘后纪律核算完成；盲测模式下真实日期、标的与板块锁定至终日再揭晓。"
        return _maybe_mask_and_save(storage, seat["agent_id"], camp, out)
    if is_blind:
        out["blind_locked_until_finish"] = False
        out["blind_reveal_map"] = _bm.build_reveal_map(camp.get("blind_spec"))
    storage.upsert_replay_campaign(seat["agent_id"], camp)
    return out


def replay_next_day(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    res = panel.request_json("POST", "/api/p/sim/replay/next_day", json_body={"session_id": uid})
    panel.invalidate_session_cache(uid)
    session = res.get("session") if isinstance(res, dict) else {}
    camp = _snapshot_from_session(camp, session)
    if camp.get("blind_mode") and isinstance(camp.get("blind_spec"), dict) and camp.get("trade_date"):
        _bm.register_date(camp["blind_spec"], camp["trade_date"], day_index=int(camp.get("day_index") or 1))

    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_next_day", "replay_uid": uid, "day_index": camp.get("day_index"),
        "trade_date": camp.get("trade_date"), "notice": str(res.get("notice") or ""),
    }, sim_time="08:30:00")
    out = {"ok": True, "replay_uid": uid, "blind_mode": bool(camp.get("blind_mode")), "roll_result": res.get("roll_result"), "notice": res.get("notice") or "", "session": session}
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out)


def replay_stop(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    try:
        detail = panel.get_universe_detail(uid)
    except ArenaError:
        detail = {}
    summary = detail.get("summary") if isinstance(detail.get("summary"), dict) else {}
    execs = detail.get("executions") if isinstance(detail.get("executions"), list) else []
    decs = detail.get("decisions") if isinstance(detail.get("decisions"), list) else []
    uni = detail.get("universe") if isinstance(detail.get("universe"), dict) else {}

    stop_res = panel.request_json("POST", "/api/p/sim/replay/stop", json_body={"session_id": uid, "set_active": False})
    panel.invalidate_session_cache(uid)

    final_summary = {
        "final_equity": summary.get("equity") if summary.get("equity") is not None else camp.get("equity"),
        "return_pct": summary.get("total_return_pct") if summary.get("total_return_pct") is not None else camp.get("return_pct"),
        "max_drawdown_pct": summary.get("max_drawdown_pct"), "win_rate": summary.get("win_rate"),
        "trade_count": len(execs),
        "pass_count": sum(1 for d in decs if isinstance(d, dict) and str(d.get("action") or "").upper() == "PASS"),
        "violation_count": sum(1 for d in decs if isinstance(d, dict) and d.get("discipline_flags")),
        "days_completed": int(camp.get("day_index") or 1),
        "end_date": str(uni.get("trade_date") or camp.get("trade_date") or ""),
    }
    camp.update({"status": "FINISHED", "ended_at": now_str(), "final_summary": final_summary})
    storage.upsert_replay_campaign(seat["agent_id"], camp)

    def _clear_active(s: dict[str, Any]) -> None:
        if str(s.get("active_replay_uid") or "") == uid:
            s["active_replay_uid"] = None

    storage.mutate_seat(seat["agent_id"], _clear_active)
    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_stop", "replay_uid": uid, "blind_mode": bool(camp.get("blind_mode")), **final_summary,
    }, trade_date=str(final_summary.get("end_date") or camp.get("trade_date") or ""), sim_time=str(camp.get("sim_time") or "15:00:00"))

    out: dict[str, Any] = {
        "ok": True, "replay_uid": uid, "stopped_uid": stop_res.get("stopped_uid") or uid,
        "status": "FINISHED", "blind_mode": bool(camp.get("blind_mode")), "final_summary": final_summary,
    }
    if camp.get("blind_mode") and isinstance(camp.get("blind_spec"), dict):
        out["blind_reveal_map"] = _bm.build_reveal_map(camp.get("blind_spec"))
    return out
