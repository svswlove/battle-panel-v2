# -*- coding: utf-8 -*-
"""tools/agent_arena/replay_ops.py · 单宠全景时光机战役 7 工具与防剧透上下文解析。"""
from __future__ import annotations

import copy
import re
from typing import Any

from tools.agent_arena import blind_mask as _bm, position_plan_ops as _pp_ops, sim_context_pack as _sim_pack, spectate_pacing as _pacing
from tools.agent_arena.auth import ArenaError, ArenaForbiddenError, ArenaValidationError, AuthManager
from tools.agent_arena.panel_client import PanelClient, clear_session_clock, normalize_ts_code, register_session_clock
from tools.agent_arena.storage import ArenaStorage, now_str


def _assert_replay_active(uid: str, camp: dict[str, Any] | None) -> None:
    if isinstance(camp, dict) and (st := str(camp.get("status") or "ACTIVE").upper()) != "ACTIVE":
        raise ArenaError(
            f"全景战役 {uid} 已结束（status={st}），禁止继续步进或下单；请重新调用 replay_start 开启新战役。",
            status_code=409, error_code="replay_already_finished",
            details={"replay_uid": uid, "status": st, "fix_hint": "请重新调用 replay_start 开启新战役，或去掉 replay_uid / 传 replay_uid='live' 操作日常模拟盘。"},
        )


def resolve_replay_context(storage: ArenaStorage, seat: dict[str, Any], replay_uid: str | None = None, *, require_active: bool = False) -> tuple[str, str, str | None, dict[str, Any] | None]:
    """解析当前工具调用的执行上下文：(target_sim_uid, mode, sim_session, campaign_record)。"""
    raw = str(replay_uid or "").strip()
    if raw.lower() == "live":
        return str(seat["sim_uid"]), "live_paper", None, None
    active_uid = str(seat.get("active_replay_uid") or "").strip()
    owned = {str(x) for x in (seat.get("replay_uids") or []) if x} | ({active_uid} if active_uid else set())
    if raw:
        if raw not in owned:
            raise ArenaForbiddenError(f"席位 {seat['agent_id']} 无权访问全景战役 {raw}（仅允许操作本人发起的战役）", error_code="replay_forbidden")
        camp = storage.get_replay_campaign(seat["agent_id"], raw)
        if require_active:
            _assert_replay_active(raw, camp)
        if isinstance(camp, dict):
            register_session_clock(raw, camp.get("trade_date"), camp.get("sim_time"))
        return raw, "replay_campaign", raw, camp
    if active_uid:
        camp = storage.get_replay_campaign(seat["agent_id"], active_uid)
        if camp is None or str(camp.get("status") or "ACTIVE").upper() == "ACTIVE":
            if isinstance(camp, dict):
                register_session_clock(active_uid, camp.get("trade_date"), camp.get("sim_time"))
            return active_uid, "replay_campaign", active_uid, camp
        if require_active:
            _assert_replay_active(active_uid, camp)
    return str(seat["sim_uid"]), "live_paper", None, None


def _require_replay_owner(storage: ArenaStorage, seat: dict[str, Any], replay_uid: str = "", *, require_active: bool = True) -> tuple[str, dict[str, Any]]:
    uid = str(replay_uid or seat.get("active_replay_uid") or "").strip()
    if not uid:
        raise ArenaValidationError("当前无活跃全景战役，请先调用 replay_start 或显式传入 replay_uid。", error_code="no_active_replay")
    owned = {str(x) for x in (seat.get("replay_uids") or []) if x} | ({str(seat["active_replay_uid"])} if seat.get("active_replay_uid") else set())
    if uid not in owned:
        raise ArenaForbiddenError(f"席位 {seat['agent_id']} 无权访问全景战役 {uid}", error_code="replay_forbidden")
    camp = storage.get_replay_campaign(seat["agent_id"], uid) or {"replay_uid": uid, "agent_id": seat["agent_id"], "status": "ACTIVE", "blind_mode": False, "blind_spec": None, "day_reports": [], "anomalies": []}
    if require_active:
        _assert_replay_active(uid, camp)
    register_session_clock(uid, camp.get("trade_date"), camp.get("sim_time"))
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
    register_session_clock(str(out.get("replay_uid") or ""), out.get("trade_date"), out.get("sim_time"))
    return out


def _log_ev(
    storage: ArenaStorage, agent_id: str, uid: str, epoch: int, camp: dict[str, Any],
    event_type: str, payload: dict[str, Any], *, trade_date: str = "", sim_time: str = "",
) -> None:
    storage.append_event(
        agent_id=agent_id, sim_uid=uid, mode="replay_campaign", session_epoch=epoch, event_type=event_type,
        trade_date=trade_date or str(camp.get("trade_date") or ""), sim_time=sim_time or str(camp.get("sim_time") or "08:30:00"), payload=payload,
    )


def _maybe_mask_and_save(storage: ArenaStorage, agent_id: str, camp: dict[str, Any], payload: dict[str, Any], *, day_index: int | None = None) -> dict[str, Any]:
    if not camp.get("blind_mode") or not isinstance(camp.get("blind_spec"), dict):
        storage.upsert_replay_campaign(agent_id, camp)
        return payload
    spec = camp["blind_spec"]
    masked = _bm.mask_payload(spec, payload, current_day_index=day_index or camp.get("day_index"))
    camp["blind_spec"] = spec
    storage.upsert_replay_campaign(agent_id, camp)
    return masked


def mask_tool_output_if_blind(storage: ArenaStorage, seat: dict[str, Any], camp: dict[str, Any] | None, payload: dict[str, Any]) -> dict[str, Any]:
    """供情报/交易工具在盲测战役中统一脱敏输出并持久化新增的代号映射。"""
    if not isinstance(camp, dict) or not camp.get("blind_mode") or not isinstance(camp.get("blind_spec"), dict):
        return payload
    spec = copy.deepcopy(camp["blind_spec"])
    masked = _bm.mask_payload(spec, payload, current_day_index=camp.get("day_index"))
    storage.upsert_replay_campaign(seat["agent_id"], {**copy.deepcopy(camp), "blind_spec": spec})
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
    initial_cash: float = 500000.0, name: str = "", watchlist: list[str] | None = None,
    blind_mode: bool = False, strict_date: bool = False, focus_codes: list[str] | None = None,
    compact: bool = True, include_pulse: bool = True, thought: str = "", tracer: Any = None,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    if cur_active := str(seat.get("active_replay_uid") or "").strip():
        cur_rec = storage.get_replay_campaign(seat["agent_id"], cur_active)
        if cur_rec is None or str(cur_rec.get("status") or "ACTIVE").upper() == "ACTIVE":
            raise ArenaError(
                f"当前已有进行中的全景战役 {cur_active}，请先调用 replay_stop() 结束并归档后再开启新战役。",
                status_code=409, error_code="active_replay_exists", details={"active_replay_uid": cur_active},
            )

    raw_days = int(campaign_days if campaign_days is not None else 5)
    if raw_days < 2:
        raise ArenaValidationError(
            "A 股实行 T+1 交割制度，为确保首日建仓在次日拥有完整平仓出局窗口，全景战役 campaign_days 最少为 2 个交易日（推荐 5 日）。",
            error_code="invalid_campaign_days",
        )
    eff_start, eff_days, eff_name, pid = str(start_date or "").strip(), max(2, min(30, raw_days)), str(name or "").strip(), str(preset_id or "").strip()
    if pid and not eff_start:
        win_doc = panel.request_json("GET", "/api/p/sim/replay/windows", use_cache=True)
        matched = next((p for p in (win_doc.get("presets") or []) if isinstance(p, dict) and str(p.get("id") or "") == pid), None)
        if matched is None:
            raise ArenaValidationError(f"未找到预设战役 preset_id={pid!r}，请先调用 replay_list_presets() 查看可用预设。")
        eff_start = str(matched.get("start_date") or "")
        if campaign_days == 5 and matched.get("campaign_days"):
            eff_days = max(2, min(30, int(matched["campaign_days"])))
        eff_name = eff_name or str(matched.get("title") or "")
    if not eff_start:
        raise ArenaValidationError("replay_start 必须提供 start_date（YYYYMMDD）或有效的 preset_id。")

    wl_clean = [normalize_ts_code(c) for c in (watchlist or []) if normalize_ts_code(c)]
    real_init_cash = round(float(initial_cash or 500000.0), 2)
    body: dict[str, Any] = {
        "start_date": eff_start, "campaign_days": eff_days, "initial_cash": real_init_cash,
        "name": eff_name or f"宠物战役·{seat['name']}", "preset_id": pid or None, "watchlist": wl_clean or None,
        "strict_date": bool(strict_date), "set_active": False,
        "meta": {"arena_agent_id": seat["agent_id"], "blind_mode": bool(blind_mode), "preset_id": pid or None},
    }
    res = panel.request_json("POST", "/api/p/sim/replay/start", json_body=body, timeout_s=30.0)
    session = res.get("session") if isinstance(res, dict) else {}
    replay_uid = str((session or {}).get("uid") or (session or {}).get("session_id") or "")
    if not replay_uid:
        raise ArenaValidationError("全景战役启动失败：未返回 replay_uid")

    rolled_from = (res.get("auto_rolled_from") if isinstance(res, dict) else None) or (session or {}).get("auto_rolled_from")
    roll_notice = str((res.get("notice") if isinstance(res, dict) else "") or (session or {}).get("notice") or "").strip()
    sess_td = str((session or {}).get("trade_date") or (session or {}).get("as_of_date") or "")
    real_start = str(sess_td or (session or {}).get("start_date") or eff_start) if rolled_from else str((session or {}).get("start_date") or sess_td or eff_start)
    if isinstance(session, dict) and real_start:
        session["start_date"], session["trade_date"] = real_start, (sess_td or real_start)
    blind_spec = _bm.create_blind_spec(replay_uid, real_start) if blind_mode else None
    if blind_spec is not None:
        for row in (session or {}).get("watchlist") or []:
            if isinstance(row, dict) and row.get("code"):
                _bm.register_code(blind_spec, str(row["code"]), str(row.get("name") or ""))

    camp = _snapshot_from_session({
        "replay_uid": replay_uid, "agent_id": seat["agent_id"], "preset_id": pid or None,
        "initial_cash": real_init_cash, "blind_mode": bool(blind_mode),
        "blind_spec": blind_spec, "status": "ACTIVE", "started_at": now_str(), "ended_at": None,
        "day_reports": [], "anomalies": [], "final_summary": None,
    }, session)
    camp["start_date"], camp["trade_date"] = real_start, str(sess_td or real_start)
    if rolled_from:
        camp["auto_rolled_from"] = str(rolled_from)
    panel.set_session_clock(replay_uid, camp["trade_date"], camp.get("sim_time"))
    storage.mutate_seat(
        seat["agent_id"],
        lambda s: (s.__setitem__("active_replay_uid", replay_uid), s.__setitem__("replay_uids", ([u for u in (s.get("replay_uids") or []) if u != replay_uid] + [replay_uid])[-50:])),
    )
    if cohort_id := _pacing.mark_ticket_connected(storage, seat["agent_id"], replay_uid):
        camp["cohort_id"] = cohort_id
    _log_ev(storage, seat["agent_id"], replay_uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_start", "replay_uid": replay_uid, "preset_id": pid or None,
        "name": camp.get("name"), "start_date": real_start, "auto_rolled_from": rolled_from,
        "campaign_days": eff_days, "blind_mode": bool(blind_mode), "thought": _pacing.clean_thought(thought),
    })
    pulse = _sim_pack.build_replay_step_pulse(panel, uid=replay_uid, camp=camp, session=session, seat=seat, focus_codes=focus_codes, include_5d_bars=True, tracer=tracer, session_epoch=epoch) if include_pulse else None
    out: dict[str, Any] = {
        "ok": True, "replay_uid": replay_uid, "mode": "replay_campaign",
        "blind_mode": bool(blind_mode), "initial_cash": real_init_cash,
        "session": _sim_pack.compact_replay_session(session, compact=compact),
    }
    if pulse:
        out["pulse"] = pulse
    if rolled_from:
        out["auto_rolled_from"] = rolled_from
    if roll_notice:
        out["notice"] = roll_notice
    if blind_mode:
        out.update({
            "effective_initial_cash": real_init_cash, "min_lot_shares": 100,
            "blind_notice": f"防背题盲测罩已开启：仅匿名化历史日期（Day-001 起）与证券/板块代码名称（STK-* / SEC-*），保留真实股价、涨跌停与初始资金 {real_init_cash:.2f} 元（最小 1 手=100 股）；可直接传 STK-* 与真实报价查票或下单。",
        })
    if isinstance(seat.get("bound_session"), dict) and seat["bound_session"].get("session_id"):
        out["session_isolation_notice"] = "考场防污染提示：检测到绑定为日常实盘会话，80~160步战役推演建议使用独立考场会话或完赛后立即日切 arena_resume。"
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out, day_index=1)


def _paused_response(storage: ArenaStorage, seat: dict[str, Any], uid: str, camp: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": True, "advanced": False, "retry_after_sec": 3, "paused_by_viewer": True, "replay_uid": uid,
        "blind_mode": bool(camp.get("blind_mode")), "notice": "⏸ 主人当前已暂停观战正在查看盘面/K线，时钟暂未推进；请稍候几秒再继续步进。",
        "session": {k: camp.get(k) for k in ("name", "trade_date", "sim_time", "day_index", "campaign_days", "phase", "phase_label", "equity", "cash", "return_pct")},
    }
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out)


def _peer_paused_response(storage: ArenaStorage, seat: dict[str, Any], uid: str, camp: dict[str, Any], lagging_peers: list[dict[str, Any]], notice: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": True, "advanced": False, "retry_after_sec": 3, "paused_by_peer": True, "waiting_for_peers": True, "replay_uid": uid,
        "blind_mode": bool(camp.get("blind_mode")), "lagging_peers": lagging_peers, "notice": notice,
        "session": {k: camp.get(k) for k in ("name", "trade_date", "sim_time", "day_index", "campaign_days", "phase", "phase_label", "revealed", "equity", "cash", "return_pct")},
    }
    return mask_tool_output_if_blind(storage, seat, camp, out)


def _compact_news(items: Any) -> list[dict[str, Any]]:
    keys = ("uid", "cluster_key", "grade", "mine", "upgraded", "time", "source_ts", "trigger_ts", "title_show", "category_label", "codes", "names", "is_noise")
    return [{k: r.get(k) for k in keys if k in r} for r in (items[:6] if isinstance(items, list) else []) if isinstance(r, dict)]


def _attach_urgent_lifelines(storage: ArenaStorage, agent_id: str, uid: str, out: dict[str, Any]) -> None:
    hits = storage.pop_unread_replay_lifelines(agent_id, uid)
    if not hits:
        return
    compact = [{"id": h.get("id"), "lifeline_type": h.get("lifeline_type"), "ts_code": h.get("ts_code") or "", "note": h.get("note") or ""} for h in hits]
    out["urgent_lifeline"] = compact
    lead = f"🧧 收到师父盘中锦囊：{compact[-1]['note']}"
    out["notice"] = f"{lead} ｜ {out['notice']}" if out.get("notice") else lead


def _fix_step_note_actual(note: str, prev_sim: str, next_sim: str) -> tuple[str, str]:
    """按响应里的真实时钟跨度校正「+N 分钟」限幅文案（跨午休按交易分钟计算），返回 (校正后 note, 实际跨度说明)。"""
    def _hm_min(s: Any) -> tuple[int, str] | None:
        m = re.search(r"(\d{1,2}):(\d{2})", str(s or ""))
        if not m or not (0 <= (hh := int(m.group(1))) <= 23 and 0 <= (mm := int(m.group(2))) <= 59):
            return None
        return hh * 60 + mm, f"{hh:02d}:{mm:02d}"
    pre_t, post_t = _hm_min(prev_sim), _hm_min(next_sim)
    if not note or pre_t is None or post_t is None or post_t[0] <= pre_t[0]:
        return note, ""
    pre, pre_lbl = pre_t
    post, post_lbl = post_t
    actual = post - pre - max(0, min(post, 13 * 60) - max(pre, 11 * 60 + 30))
    claimed = {int(x) for x in re.findall(r"\+(\d+)\s*分钟", note)}
    if claimed and actual not in claimed:
        add = f"（本次时钟实际推进 {pre_lbl}→{post_lbl}，共 +{actual} 分钟）"
        return f"{note.rstrip('。；; ')}{add}。", add
    return note, ""


def replay_step(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "", minutes: int | None = None, step: str | None = None,
    target_time: str | None = None, ignore_breakpoints: bool = False, auto_pause: bool = True,
    focus_codes: list[str] | None = None, compact: bool = True, include_pulse: bool = True,
    thought: str = "", tracer: Any = None,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    paused_hit, ctrl = _pacing.gate_before_clock_advance(storage, seat["agent_id"], camp=camp)
    if paused_hit:
        return _paused_response(storage, seat, uid, camp)

    eff_min, eff_step, eff_tgt, clamp_note = _pacing.clamp_step_args(
        ctrl, str(camp.get("sim_time") or "08:30:00"),
        minutes=minutes, step=step, target_time=target_time,
    )
    prev_sim_time = str(camp.get("sim_time") or "08:30:00")
    peer_gate = _pacing.gate_peer_intraday(
        storage, seat["agent_id"], camp,
        minutes=eff_min, step=eff_step, target_time=eff_tgt,
    )
    if peer_gate.get("blocked"):
        return _peer_paused_response(storage, seat, uid, camp, peer_gate["lagging_peers"], peer_gate["notice"])
    eff_min, eff_step, eff_tgt = peer_gate["minutes"], peer_gate["step"], peer_gate["target_time"]
    if peer_gate.get("clamped") and peer_gate.get("note"):
        clamp_note = f"{clamp_note} ｜ {peer_gate['note']}" if clamp_note else str(peer_gate["note"])
    body: dict[str, Any] = {
        "session_id": uid, "ignore_breakpoints": bool(ignore_breakpoints),
        "auto_pause": bool(auto_pause), "fast": False,
        "news_popup_mode": "sa", "news_auto_pause": "mine_s" if auto_pause else "off",
    }
    if eff_min is not None:
        body["minutes"] = int(eff_min)
    if eff_step and str(eff_step).strip():
        body["step"] = str(eff_step).strip()
    if eff_tgt and str(eff_tgt).strip():
        body["target_time"] = str(eff_tgt).strip()

    res = panel.request_json("POST", "/api/p/sim/replay/step", json_body=body)
    panel.invalidate_session_cache(uid)
    session = res.get("session") if isinstance(res, dict) else {}
    camp = _snapshot_from_session(camp, session)
    events = list(res.get("events") or []) if isinstance(res, dict) else []
    trig_news = _compact_news(res.get("triggered_news") if isinstance(res, dict) else None)
    trig_alerts = list((res.get("triggered_alerts") or [])[:5]) if isinstance(res, dict) else []

    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_step", "replay_uid": uid, "minutes": eff_min, "step": eff_step, "target_time": eff_tgt,
        "breakpoint_hit": bool(res.get("breakpoint_hit", False)),
        "news_auto_paused": bool(res.get("news_auto_paused", False)),
        "notice": str(res.get("notice") or ""), "event_count": len(events),
        "triggered_news": trig_news, "triggered_alerts": trig_alerts,
        "thought": _pacing.clean_thought(thought),
    })
    for ev in events:
        if isinstance(ev, dict) and str(ev.get("kind") or "") in ("cond_executed", "cond_trigger", "cond_pending"):
            _log_ev(storage, seat["agent_id"], uid, epoch, camp, "COND_TRIGGER", {"replay_uid": uid, **ev})

    ev_codes = [str(x.get("ts_code") or x.get("code") or "") for x in [*events, *trig_alerts] if isinstance(x, dict)]
    for nw in trig_news:
        ev_codes.extend(str(c) for c in (nw.get("codes") or [])[:2])
    pulse = _sim_pack.build_replay_step_pulse(panel, uid=uid, camp=camp, session=session, seat=seat, focus_codes=focus_codes, extra_codes=ev_codes, tracer=tracer, session_epoch=epoch) if include_pulse else None
    out: dict[str, Any] = {
        "ok": True, "advanced": True, "replay_uid": uid, "blind_mode": bool(camp.get("blind_mode")),
        "breakpoint_hit": bool(res.get("breakpoint_hit", False)), "breakpoint_msg": res.get("breakpoint_msg") or "",
        "news_auto_paused": bool(res.get("news_auto_paused", False)), "notice": res.get("notice") or "", "events": events,
        "triggered_alerts": trig_alerts, "triggered_news": trig_news, "session": _sim_pack.compact_replay_session(session, compact=compact),
    }
    if pulse:
        out["pulse"] = pulse
    if clamp_note:
        out["pacing_clamped"] = True
        clamp_note, actual_note = _fix_step_note_actual(clamp_note, prev_sim_time, str(camp.get("sim_time") or ""))
        out["pacing_note"] = clamp_note
        if actual_note:
            out["pacing_actual_note"] = actual_note
        cur_notice = str(out.get("notice") or "").strip()
        if clamp_note not in cur_notice:
            out["notice"] = f"{cur_notice}；{clamp_note}" if cur_notice else clamp_note
    elif ctrl.get("spectate_active") and not _pacing.is_viewer_watching(ctrl):
        out["pacing_clamped"] = False
        out["pacing_note"] = "观战心跳已超时，本次按未限幅步幅推进。"
    _attach_urgent_lifelines(storage, seat["agent_id"], uid, out)
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out)


def replay_jump_anomaly(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "", amp_pct: float = 1.5, vol_mult: float = 3.0,
    focus_codes: list[str] | None = None, compact: bool = True, include_pulse: bool = True,
    thought: str = "", tracer: Any = None,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    paused_hit, _ = _pacing.gate_before_clock_advance(storage, seat["agent_id"], camp=camp)
    if paused_hit:
        return _paused_response(storage, seat, uid, camp)
    peer_gate = _pacing.gate_peer_intraday(storage, seat["agent_id"], camp, is_jump_anomaly=True)
    if peer_gate.get("blocked"):
        return _peer_paused_response(storage, seat, uid, camp, peer_gate["lagging_peers"], peer_gate["notice"])
    if peer_gate.get("force_step"):
        step_body: dict[str, Any] = {"session_id": uid, "ignore_breakpoints": False, "auto_pause": True, "fast": False, "news_popup_mode": "sa", "news_auto_pause": "mine_s"}
        if peer_gate.get("minutes") is not None:
            step_body["minutes"] = int(peer_gate["minutes"])
        if peer_gate.get("target_time") is not None:
            step_body["target_time"] = str(peer_gate["target_time"])
        res = panel.request_json("POST", "/api/p/sim/replay/step", json_body=step_body)
    else:
        res = panel.request_json("POST", "/api/p/sim/replay/jump_anomaly", json_body={"session_id": uid, "amp_pct": float(amp_pct), "vol_mult": float(vol_mult)})
    panel.invalidate_session_cache(uid)
    session = res.get("session") if isinstance(res, dict) else {}
    camp = _snapshot_from_session(camp, session)
    anomaly = res.get("anomaly") if isinstance(res, dict) else None
    trig_news = _compact_news(res.get("triggered_news") if isinstance(res, dict) else None)
    trig_alerts = list((res.get("triggered_alerts") or [])[:5]) if isinstance(res, dict) else []
    if res.get("found") and isinstance(anomaly, dict):
        camp["anomalies"] = (list(camp.get("anomalies") or []) + [{"trade_date": camp.get("trade_date"), "sim_time": camp.get("sim_time"), **anomaly}])[-40:]

    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_jump_anomaly", "replay_uid": uid, "found": bool(res.get("found", False)),
        "anomaly": anomaly, "notice": str(res.get("notice") or ""),
        "triggered_news": trig_news, "triggered_alerts": trig_alerts,
        "thought": _pacing.clean_thought(thought),
    })
    anom_c = [str(anomaly.get("ts_code") or anomaly.get("code") or "")] if isinstance(anomaly, dict) else []
    pulse = _sim_pack.build_replay_step_pulse(panel, uid=uid, camp=camp, session=session, seat=seat, focus_codes=focus_codes, extra_codes=anom_c, tracer=tracer, session_epoch=epoch) if include_pulse else None
    out = {
        "ok": True, "advanced": bool(res.get("found", False)), "replay_uid": uid, "blind_mode": bool(camp.get("blind_mode")),
        "found": bool(res.get("found", False)), "anomaly": anomaly, "notice": res.get("notice") or "",
        "events": res.get("events") or [], "triggered_news": trig_news, "triggered_alerts": trig_alerts,
        "session": _sim_pack.compact_replay_session(session, compact=compact),
    }
    if pulse:
        out["pulse"] = pulse
    if peer_gate.get("clamped") and peer_gate.get("note"):
        out["pacing_clamped"] = True
        out["pacing_note"] = peer_gate["note"]
    _attach_urgent_lifelines(storage, seat["agent_id"], uid, out)
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out)


def replay_reveal(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "", compact: bool = True, thought: str = "",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    paused_hit, _ = _pacing.gate_before_clock_advance(storage, seat["agent_id"], camp=camp)
    if paused_hit:
        return _paused_response(storage, seat, uid, camp)
    peer_gate = _pacing.gate_peer_intraday(storage, seat["agent_id"], camp, target_time="15:00:00")
    if peer_gate.get("blocked") or peer_gate.get("clamped"):
        hold_msg = str(peer_gate.get("notice") or f"⏳ 同场时钟同步门控：{peer_gate.get('note')} 暂不可提前跳至 15:00 收盘破壁，请先用 replay_step() 按步跟进盘面。")
        return _peer_paused_response(storage, seat, uid, camp, peer_gate["lagging_peers"], hold_msg)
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
        "thought": _pacing.clean_thought(thought),
    }, sim_time="15:00:00")

    is_blind = bool(camp.get("blind_mode") and isinstance(camp.get("blind_spec"), dict))
    can_next = bool((session or {}).get("can_next_day", False))
    out: dict[str, Any] = {
        "ok": True, "advanced": True, "replay_uid": uid, "blind_mode": is_blind,
        "notice": res.get("notice") or "", "reveal": _sim_pack.compact_replay_reveal(reveal, compact=compact),
        "session": _sim_pack.compact_replay_session(session, compact=compact),
        "day_reports": copy.deepcopy(camp.get("day_reports") or []),
    }
    if is_blind and can_next:
        out["blind_locked_until_finish"] = True
        out["notice"] = f"第 {day_rec['day_index']} 日盘后纪律核算完成；盲测模式下真实日期、标的与板块锁定至终日再揭晓。"
        return _maybe_mask_and_save(storage, seat["agent_id"], camp, out, day_index=day_rec["day_index"])
    if is_blind:
        out["blind_locked_until_finish"] = False
        masked_final = _maybe_mask_and_save(storage, seat["agent_id"], camp, out, day_index=day_rec["day_index"])
        masked_final["blind_reveal_map"] = _bm.build_reveal_map(camp.get("blind_spec"))
        return masked_final
    storage.upsert_replay_campaign(seat["agent_id"], camp)
    return out


def replay_next_day(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "", focus_codes: list[str] | None = None,
    compact: bool = True, include_pulse: bool = True, thought: str = "", tracer: Any = None,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid, camp = _require_replay_owner(storage, seat, replay_uid)
    cur_hm_digits = "".join(ch for ch in str(camp.get("sim_time") or "08:30:00") if ch.isdigit())[:4]
    cur_hm = int(cur_hm_digits) if len(cur_hm_digits) == 4 else 830
    if not camp.get("revealed") and cur_hm < 1500:
        raise ArenaValidationError(
            f"当前第 {camp.get('day_index') or 1} 日尚处盘前/盘中（{camp.get('sim_time')}）未收盘揭晓，禁止直接跳下一交易日；请先推进至 15:00 并调用 replay_reveal() 收盘结算。",
            error_code="trading_day_not_closed",
        )
    cur_day = int(camp.get("day_index") or 1)
    max_days = int(camp.get("campaign_days") or 0)
    if max_days > 0 and cur_day >= max_days:
        raise ArenaValidationError(
            f"当前已是战役第 {cur_day}/{max_days} 日，已达战役天数上限，请调用 replay_stop() 结束并查看总结。",
            error_code="campaign_days_exhausted",
        )
    paused_hit, _ = _pacing.gate_before_clock_advance(storage, seat["agent_id"], camp=camp)
    if paused_hit:
        return _paused_response(storage, seat, uid, camp)
    if int(camp.get("ready_next_day_at") or 0) != cur_day:
        camp["ready_next_day_at"] = cur_day
        storage.upsert_replay_campaign(seat["agent_id"], camp)
    peer_blocked, lagging_peers, peer_msg = _pacing.gate_peer_next_day(storage, seat["agent_id"], camp)
    if peer_blocked:
        return _peer_paused_response(storage, seat, uid, camp, lagging_peers, peer_msg)
    res = panel.request_json("POST", "/api/p/sim/replay/next_day", json_body={"session_id": uid})
    panel.invalidate_session_cache(uid)
    session = res.get("session") if isinstance(res, dict) else {}
    camp = _snapshot_from_session(camp, session)
    if camp.get("blind_mode") and isinstance(camp.get("blind_spec"), dict) and camp.get("trade_date"):
        _bm.register_date(camp["blind_spec"], camp["trade_date"], day_index=int(camp.get("day_index") or 1), explicit_bind=True)

    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_next_day", "replay_uid": uid, "day_index": camp.get("day_index"),
        "trade_date": camp.get("trade_date"), "notice": str(res.get("notice") or ""),
        "thought": _pacing.clean_thought(thought),
    }, sim_time="08:30:00")
    pulse = _sim_pack.build_replay_step_pulse(panel, uid=uid, camp=camp, session=session, seat=seat, focus_codes=focus_codes, include_5d_bars=True, tracer=tracer, session_epoch=epoch) if include_pulse else None
    out: dict[str, Any] = {"ok": True, "advanced": True, "replay_uid": uid, "blind_mode": bool(camp.get("blind_mode")), "roll_result": res.get("roll_result"), "notice": res.get("notice") or "", "session": _sim_pack.compact_replay_session(session, compact=compact)}
    if pulse:
        out["pulse"] = pulse
    return _maybe_mask_and_save(storage, seat["agent_id"], camp, out)


def _format_stop_response(camp: dict[str, Any], uid: str, *, stopped_uid: str, idempotent: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": True, "replay_uid": uid, "stopped_uid": stopped_uid or uid,
        "status": "FINISHED", "idempotent": bool(idempotent), "blind_mode": bool(camp.get("blind_mode")),
        "initial_cash": camp.get("initial_cash"), "day_reports": copy.deepcopy(camp.get("day_reports") or []),
        "final_summary": copy.deepcopy(camp.get("final_summary") or {}),
        "context_rollover_hint": "战役推演已完赛；建议新开日度会话运行 arena_resume 轻装接续（≤1,500 tokens），避免历史虚拟K线滞留日常看盘会话。",
    }
    if camp.get("blind_mode") and isinstance(camp.get("blind_spec"), dict):
        masked_stop = _bm.mask_payload(camp["blind_spec"], out, current_day_index=camp.get("day_index"))
        masked_stop["blind_reveal_map"] = _bm.build_reveal_map(camp.get("blind_spec"))
        return masked_stop
    return out


def replay_stop(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, seat: dict[str, Any], *,
    session_epoch: int, replay_uid: str = "", thought: str = "",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    eff_uid = str(replay_uid or seat.get("active_replay_uid") or "").strip()
    if not eff_uid and (hist_uids := [str(x) for x in (seat.get("replay_uids") or []) if x]):
        last_c = storage.get_replay_campaign(seat["agent_id"], hist_uids[-1])
        if isinstance(last_c, dict) and str(last_c.get("status") or "").upper() == "FINISHED":
            eff_uid = hist_uids[-1]
    uid, camp = _require_replay_owner(storage, seat, eff_uid, require_active=False)
    if str(camp.get("status") or "ACTIVE").upper() == "FINISHED":
        if str(seat.get("active_replay_uid") or "") == uid:
            storage.mutate_seat(seat["agent_id"], lambda s: s.__setitem__("active_replay_uid", None) if str(s.get("active_replay_uid") or "") == uid else None)
        panel.invalidate_session_cache(uid)
        clear_session_clock(uid)
        return _format_stop_response(camp, uid, stopped_uid=uid, idempotent=True)
    try:
        detail = panel.get_universe_detail(uid, timeout_s=45.0)
    except ArenaError:
        detail = {}
    summary = detail.get("summary") if isinstance(detail.get("summary"), dict) else {}
    execs = detail.get("executions") if isinstance(detail.get("executions"), list) else []
    decs = detail.get("decisions") if isinstance(detail.get("decisions"), list) else []
    uni = detail.get("universe") if isinstance(detail.get("universe"), dict) else {}

    stop_res = panel.request_json("POST", "/api/p/sim/replay/stop", json_body={"session_id": uid, "set_active": False}, timeout_s=45.0)
    panel.invalidate_session_cache(uid)
    clear_session_clock(uid)
    camp_evs = [e for e in storage.read_events(seat["agent_id"], limit=0) if str(e.get("sim_uid") or "") == uid]
    final_summary = _pp_ops.build_replay_final_summary(summary=summary, execs=execs, decs=decs, uni=uni, camp=camp, camp_evs=camp_evs)
    camp.update({"status": "FINISHED", "ended_at": now_str(), "final_summary": final_summary})
    storage.upsert_replay_campaign(seat["agent_id"], camp)
    storage.mutate_seat(seat["agent_id"], lambda s: s.__setitem__("active_replay_uid", None) if str(s.get("active_replay_uid") or "") == uid else None)
    _log_ev(storage, seat["agent_id"], uid, epoch, camp, "TOOL_SCAN", {
        "tool": "replay_stop", "replay_uid": uid, "blind_mode": bool(camp.get("blind_mode")),
        "thought": _pacing.clean_thought(thought), **final_summary,
    }, trade_date=str(final_summary.get("end_date") or camp.get("trade_date") or ""), sim_time=str(camp.get("sim_time") or "15:00:00"))
    return _format_stop_response(camp, uid, stopped_uid=str((stop_res if isinstance(stop_res, dict) else {}).get("stopped_uid") or uid))
