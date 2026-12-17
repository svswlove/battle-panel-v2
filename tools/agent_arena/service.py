# -*- coding: utf-8 -*-
"""tools/agent_arena/service.py · 传输无关的 Agent Arena 核心编排服务（18 个 V1 工具）。"""
from __future__ import annotations

import copy
from typing import Any

from tools.agent_arena import blind_mask as _bm, dojo_ops as _dojo_ops, replay_ops as _replay_ops, trade_ops as _trade_ops
from tools.agent_arena.auth import ArenaError, ArenaValidationError, AuthManager
from tools.agent_arena.panel_client import PanelClient, normalize_ts_code
from tools.agent_arena.storage import ArenaStorage, VALID_WAKE_TRANSPORTS, estimate_tokens
from tools.agent_arena.style_profiles import style_summary_for_agent
from tools.agent_arena.validators import ToolTraceRecorder

RESUME_TOKEN_BUDGET = 1500


def _ap_status(seat: dict[str, Any]) -> dict[str, Any]:
    budget = int(seat.get("ap_daily_budget") or 8)
    used = int(seat.get("ap_used_today") or 0)
    return {"daily_budget": budget, "used_today": used, "remaining": max(0, budget - used)}


def _compact_account_snapshot(detail: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(detail, dict):
        return {"available": False}
    uni = detail.get("universe") if isinstance(detail.get("universe"), dict) else {}
    pos_list = detail.get("positions_list") if isinstance(detail.get("positions_list"), list) else []
    compact_pos = [
        {k: p.get(k) for k in ("ts_code", "name", "qty", "available_qty", "t1_locked_qty", "avg_cost", "last_price", "pnl_pct", "stop_loss_1r")}
        for p in pos_list[:12]
        if isinstance(p, dict)
    ]
    active_conds = [
        {"cond_id": c.get("cond_id") or c.get("id"), "ts_code": c.get("ts_code"), "type": c.get("type"), "side": c.get("side"), "trigger_price": c.get("trigger_price")}
        for c in (uni.get("cond_orders") or [])
        if isinstance(c, dict) and str(c.get("status") or "").upper() == "ACTIVE"
    ][:10]
    return {
        "available": True,
        "uid": uni.get("uid"),
        "cash": uni.get("cash"),
        "frozen_cash": uni.get("frozen_cash"),
        "realized_pnl": uni.get("realized_pnl"),
        "positions": compact_pos,
        "pending_orders_count": len(uni.get("pending_orders") or []),
        "active_cond_orders": active_conds,
    }


def _fit_resume_budget(bundle: dict[str, Any], *, max_tokens: int = RESUME_TOKEN_BUDGET) -> dict[str, Any]:
    """严格裁剪 arena_resume 灵魂重装包，保证保守 token 估算恒 <= 1500。"""
    out = copy.deepcopy(bundle)
    if estimate_tokens(out) <= max_tokens:
        out["token_estimate"] = estimate_tokens(out)
        return out

    coaching = out.get("unread_coaching") or []
    for item in coaching:
        if isinstance(item, dict) and isinstance(item.get("note"), str) and len(item["note"]) > 80:
            item["note"] = item["note"][:77] + "..."
    out["unread_coaching"] = coaching[-5:]
    if estimate_tokens(out) <= max_tokens:
        out["token_estimate"] = estimate_tokens(out)
        return out

    soul = out.get("soul_capsule") or {}
    for p in soul.get("open_plans") or []:
        if isinstance(p, dict) and isinstance(p.get("thesis"), str) and len(p["thesis"]) > 60:
            p["thesis"] = p["thesis"][:57] + "..."
    soul["open_plans"] = (soul.get("open_plans") or [])[:6]
    soul["top_gems"] = [str(g)[:60] for g in (soul.get("top_gems") or [])[:3]]
    soul["top_mistakes"] = [str(m)[:60] for m in (soul.get("top_mistakes") or [])[:3]]
    if isinstance(soul.get("mood"), dict) and isinstance(soul["mood"].get("diary"), str):
        soul["mood"]["diary"] = soul["mood"]["diary"][:60]
    out["soul_capsule"] = soul
    if estimate_tokens(out) <= max_tokens:
        out["token_estimate"] = estimate_tokens(out)
        return out

    out["wake_rules"] = {"count": len(out.get("wake_rules") or []), "truncated": True}
    out["unread_coaching"] = out["unread_coaching"][-2:]
    while estimate_tokens(out) > max_tokens and out["unread_coaching"]:
        out["unread_coaching"].pop(0)
    while estimate_tokens(out) > max_tokens and (out["soul_capsule"].get("open_plans") or []):
        out["soul_capsule"]["open_plans"].pop(0)
    out["token_estimate"] = estimate_tokens(out)
    return out


class ArenaService:
    """Agent Arena 25 个标准工具（18 V1 + 7 全景战役）的完整编排实现。"""

    TOOL_DELEGATES: dict[str, Any] = {
        "place_order": _trade_ops.place_order_op,
        "record_pass": _trade_ops.record_pass_op,
        "manage_cond_order": _trade_ops.manage_cond_order_op,
        "set_wake_rules": _trade_ops.set_wake_rules_op,
        "dojo_start_blind": _dojo_ops.dojo_start_blind,
        "dojo_step": _dojo_ops.dojo_step,
        "dojo_order": _dojo_ops.dojo_order,
        "dojo_reveal": _dojo_ops.dojo_reveal,
        "replay_list_presets": _replay_ops.replay_list_presets,
        "replay_start": _replay_ops.replay_start,
        "replay_step": _replay_ops.replay_step,
        "replay_jump_anomaly": _replay_ops.replay_jump_anomaly,
        "replay_reveal": _replay_ops.replay_reveal,
        "replay_next_day": _replay_ops.replay_next_day,
        "replay_stop": _replay_ops.replay_stop,
    }

    def __init__(
        self,
        storage: ArenaStorage,
        auth: AuthManager,
        panel: PanelClient,
        *,
        tracer: ToolTraceRecorder | None = None,
    ) -> None:
        self.storage = storage
        self.auth = auth
        self.panel = panel
        self.tracer = tracer or ToolTraceRecorder()

    # ============================================================ A. 生命周期与灵魂

    def arena_checkin(self, token: str, *, client_type: str = "mcp", wake_transport: str | None = None, note: str = "") -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        if wake_transport is not None and str(wake_transport).strip().lower() not in VALID_WAKE_TRANSPORTS:
            raise ArenaValidationError(f"不支持的 wake_transport: {wake_transport!r}")

        uni = self.panel.ensure_live_universe(seat["sim_uid"], seat["name"], agent_id=seat["agent_id"])
        actual_uid = str(uni.get("uid") or seat["sim_uid"])

        def _mut(s: dict[str, Any]) -> None:
            s["sim_uid"] = actual_uid
            s["status"] = "ONLINE"
            s["client_type"] = str(client_type or s.get("client_type") or "mcp")[:64]
            if wake_transport is not None:
                s["wake_transport"] = str(wake_transport).strip().lower()
            if int(s.get("session_epoch") or 0) < 1:
                s["session_epoch"] = 1

        updated = self.storage.mutate_seat(seat["agent_id"], _mut)
        self.storage.append_event(
            agent_id=updated["agent_id"], sim_uid=updated["sim_uid"], mode="live_paper",
            session_epoch=updated["session_epoch"], event_type="CHECKIN",
            payload={"client_type": updated["client_type"], "wake_transport": updated["wake_transport"], "note": note[:200]},
        )
        return {
            "ok": True, "agent_id": updated["agent_id"], "name": updated["name"], "status": updated["status"],
            "sim_uid": updated["sim_uid"], "style_profile": updated["style_profile"],
            "style_rules": style_summary_for_agent(updated["style_profile"]),
            "session_epoch": updated["session_epoch"], "ap": _ap_status(updated),
            "rules_summary": [
                "查后再言，未查 F10/快讯谈估值公告将被标 HALLUCINATED_REASON",
                "买单必填 thesis + stop_loss_1r + horizon + >=1 rejected_candidates + session_epoch",
                "新会话或压缩后必须调 arena_resume() 接管 session_epoch（旧窗口写操作 409）",
                "止损/止盈托管 manage_cond_order，盯盘用 set_wake_rules，遵守 T+1、流派仓位上限与 AP 预算",
            ],
        }

    def arena_resume(self, token: str, *, client_type: str | None = None, note: str = "") -> dict[str, Any]:
        seat = self.auth.authenticate(token)

        def _bump(s: dict[str, Any]) -> None:
            s["session_epoch"] = int(s.get("session_epoch") or 0) + 1
            s["status"] = "ONLINE"
            if client_type:
                s["client_type"] = str(client_type)[:64]

        updated = self.storage.mutate_seat(seat["agent_id"], _bump)
        try:
            acct_detail = self.panel.get_universe_detail(updated["sim_uid"])
        except ArenaError:
            acct_detail = None
        soul = self.storage.load_soul_capsule(updated["agent_id"])
        wake_rules = self.storage.load_wake_rules(updated["agent_id"]).get("rules") or []
        inbox_items, inbox_unread = self.storage.read_wake_inbox(updated["agent_id"], unread_only=True, mark_read=False, limit=5)
        coaching_items, coach_unread = self.storage.read_coaching(updated["agent_id"], unread_only=True, mark_read=False, limit=5)
        active_replay_summary = None
        if active_rid := str(updated.get("active_replay_uid") or "").strip():
            rc = self.storage.get_replay_campaign(updated["agent_id"], active_rid)
            if isinstance(rc, dict) and str(rc.get("status") or "ACTIVE").upper() == "ACTIVE":
                bs = rc.get("blind_spec") if rc.get("blind_mode") else None
                td_lbl = _bm.register_date(bs, rc.get("trade_date"), day_index=rc.get("day_index")) if isinstance(bs, dict) else rc.get("trade_date")
                active_replay_summary = {
                    "replay_uid": active_rid,
                    "name": rc.get("name"),
                    "day_index": rc.get("day_index"),
                    "campaign_days": rc.get("campaign_days"),
                    "trade_date": td_lbl,
                    "sim_time": rc.get("sim_time"),
                    "phase": rc.get("phase"),
                    "blind_mode": bool(rc.get("blind_mode")),
                }

        bundle = {
            "ok": True, "agent_id": updated["agent_id"], "name": updated["name"], "sim_uid": updated["sim_uid"],
            "style_profile": updated["style_profile"], "style_rules": style_summary_for_agent(updated["style_profile"]),
            "session_epoch": updated["session_epoch"],
            "ap": _ap_status(updated), "account": _compact_account_snapshot(acct_detail),
            "active_replay": active_replay_summary,
            "soul_capsule": {
                "open_plans": soul.get("open_plans") or [],
                "top_gems": (soul.get("top_gems") or [])[:5],
                "top_mistakes": (soul.get("top_mistakes") or [])[:5],
                "mood": soul.get("mood") or {},
            },
            "wake_rules": wake_rules[:10],
            "wake_inbox_unread": inbox_unread,
            "wake_inbox_preview": [{"id": x.get("id"), "rule_id": x.get("rule_id"), "ts_code": x.get("ts_code"), "summary": str(x.get("summary") or "")[:80]} for x in inbox_items[:3]],
            "unread_coaching_count": coach_unread,
            "unread_coaching": coaching_items,
        }
        fitted = _fit_resume_budget(bundle, max_tokens=RESUME_TOKEN_BUDGET)
        self.storage.append_event(
            agent_id=updated["agent_id"], sim_uid=updated["sim_uid"], mode="live_paper",
            session_epoch=updated["session_epoch"], event_type="RESUME",
            payload={"token_estimate": fitted["token_estimate"], "note": note[:200]},
        )
        return fitted

    def get_wake_inbox(self, token: str, *, mark_read: bool = True, limit: int = 10) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        items, rem = self.storage.read_wake_inbox(seat["agent_id"], unread_only=True, mark_read=bool(mark_read), limit=max(1, min(50, int(limit))))
        return {"ok": True, "agent_id": seat["agent_id"], "items": items, "count": len(items), "unread_remaining": rem, "ap": _ap_status(seat)}

    def get_coaching_feedback(self, token: str, *, unread_only: bool = True, mark_read: bool = True, limit: int = 20) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        items, rem = self.storage.read_coaching(seat["agent_id"], unread_only=bool(unread_only), mark_read=bool(mark_read), limit=max(1, min(50, int(limit))))
        soul = self.storage.load_soul_capsule(seat["agent_id"])
        return {"ok": True, "agent_id": seat["agent_id"], "items": items, "count": len(items), "unread_remaining": rem, "top_gems": soul.get("top_gems") or [], "top_mistakes": soul.get("top_mistakes") or []}

    # ============================================================ B. 只读情报侦查

    def get_market_overview(self, token: str, *, replay_uid: str | None = None) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        res = self.panel.get_market_overview(sim_session=sim_session)
        res["mode"] = mode
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_market_overview", sections=["market"])
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "get_market_overview", "amv_regime": (res.get("latest") or {}).get("amv_regime")},
        )
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, res)

    def get_sector_leaders(self, token: str, *, level: str = "L2", top_n: int = 8, sector_code: str | None = None, replay_uid: str | None = None) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        real_sec = _bm.resolve_input_sector(blind_spec, sector_code) if blind_spec else sector_code
        res = self.panel.get_sector_leaders(level=level, top_n=top_n, sector_code=real_sec, style_profile=seat["style_profile"], sim_session=sim_session)
        res["mode"] = mode
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_sector_leaders", sections=["sector"])
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "get_sector_leaders", "level": level, "sector_code": real_sec or ""},
        )
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, res)

    def get_stock_brief(self, token: str, *, ts_code: str, daily_limit: int = 30, include_news: bool = True, replay_uid: str | None = None) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        real_ts = _bm.resolve_input_code(blind_spec, ts_code) if blind_spec else ts_code
        res = self.panel.get_stock_brief(real_ts, daily_limit=daily_limit, include_news=include_news, style_profile=seat["style_profile"], sim_session=sim_session)
        res["mode"] = mode
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_stock_brief", ts_codes=[res["ts_code"]], sections=res.get("sections_viewed") or [])
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "get_stock_brief", "ts_code": res["ts_code"], "fresh": (res.get("quote") or {}).get("fresh")},
        )
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, res)

    def compare_stocks(self, token: str, *, ts_codes: list[str], replay_uid: str | None = None) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        if not isinstance(ts_codes, list) or not (2 <= len(ts_codes) <= 8):
            raise ArenaValidationError("compare_stocks 需要传入 2~8 只证券代码 ts_codes")
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        norm_codes = [normalize_ts_code(_bm.resolve_input_code(blind_spec, c) if blind_spec else c) for c in ts_codes]
        if any(not c for c in norm_codes):
            raise ArenaValidationError(f"compare_stocks 含非法证券代码: {ts_codes!r}")
        items, all_sections = [], set()
        for code in norm_codes:
            brief = self.panel.get_stock_brief(code, daily_limit=20, include_news=False, style_profile=seat["style_profile"], sim_session=sim_session)
            all_sections.update(brief.get("sections_viewed") or [])
            items.append({
                "ts_code": code, "latest": brief["latest"],
                "quote": {k: (brief.get("quote") or {}).get(k) for k in ("last", "change_pct", "fresh", "quote_time", "stats")},
                "f10": brief.get("f10"), "daily_latest": (brief.get("daily_bars") or {}).get("latest"),
            })
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="compare_stocks", ts_codes=norm_codes, sections=sorted(all_sections))
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "compare_stocks", "ts_codes": norm_codes},
        )
        out = {"ok": True, "mode": mode, "count": len(items), "style_profile": seat["style_profile"], "items": items}
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, out)

    def get_news_brief(self, token: str, *, query: str = "", ts_code: str = "", limit: int = 15, replay_uid: str | None = None) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        real_ts = _bm.resolve_input_code(blind_spec, ts_code) if (blind_spec and ts_code) else ts_code
        res = self.panel.get_news_brief(query=query, ts_code=real_ts, limit=limit, style_profile=seat["style_profile"], sim_session=sim_session)
        res["mode"] = mode
        codes = [res["ts_code"]] if res.get("ts_code") else []
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_news_brief", ts_codes=codes, sections=["news"])
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "get_news_brief", "query": query, "ts_code": res.get("ts_code") or ""},
        )
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, res)

    def get_account_state(self, token: str, *, replay_uid: str | None = None) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        detail = self.panel.get_universe_detail(target_uid, sim_session=sim_session)
        soul = self.storage.load_soul_capsule(seat["agent_id"])
        out = {
            "ok": True, "mode": mode, "agent_id": seat["agent_id"], "sim_uid": target_uid,
            "style_profile": seat["style_profile"], "style_rules": style_summary_for_agent(seat["style_profile"]),
            "session_epoch": seat["session_epoch"], "ap": _ap_status(seat),
            "account": _compact_account_snapshot(detail),
            "summary": detail.get("summary") or {},
            "open_plans": (soul.get("open_plans") or []) if mode == "live_paper" else [],
        }
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, out)

    # ============================================================ C. 白盒交易与哨兵（委托 trade_ops）

    def place_order(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _trade_ops.place_order_op(self.storage, self.auth, self.panel, self.tracer, seat, **kwargs)

    def record_pass(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _trade_ops.record_pass_op(self.storage, self.auth, self.panel, seat, **kwargs)

    def manage_cond_order(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _trade_ops.manage_cond_order_op(self.storage, self.auth, self.panel, seat, **kwargs)

    def set_wake_rules(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _trade_ops.set_wake_rules_op(self.storage, self.auth, seat, **kwargs)

    # ============================================================ D. 道场双盲快测（委托 dojo_ops）

    def dojo_start_blind(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _dojo_ops.dojo_start_blind(self.storage, self.auth, self.panel, seat, **kwargs)

    def dojo_step(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _dojo_ops.dojo_step(self.storage, self.auth, self.panel, seat, **kwargs)

    def dojo_order(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _dojo_ops.dojo_order(self.storage, self.auth, self.panel, seat, **kwargs)

    def dojo_reveal(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _dojo_ops.dojo_reveal(self.storage, self.auth, self.panel, seat, **kwargs)

    # ============================================================ E. 全景时光机战役（委托 replay_ops）

    def replay_list_presets(self, token: str) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _replay_ops.replay_list_presets(self.storage, self.panel, seat)

    def replay_start(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _replay_ops.replay_start(self.storage, self.auth, self.panel, seat, **kwargs)

    def replay_step(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _replay_ops.replay_step(self.storage, self.auth, self.panel, seat, **kwargs)

    def replay_jump_anomaly(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _replay_ops.replay_jump_anomaly(self.storage, self.auth, self.panel, seat, **kwargs)

    def replay_reveal(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _replay_ops.replay_reveal(self.storage, self.auth, self.panel, seat, **kwargs)

    def replay_next_day(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _replay_ops.replay_next_day(self.storage, self.auth, self.panel, seat, **kwargs)

    def replay_stop(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _replay_ops.replay_stop(self.storage, self.auth, self.panel, seat, **kwargs)
