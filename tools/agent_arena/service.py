# -*- coding: utf-8 -*-
"""tools/agent_arena/service.py · 传输无关的 Agent Arena 核心编排服务（18 个 V1 工具）。"""
from __future__ import annotations

import copy
import datetime as _dt
import time
from typing import Any, Callable

from tools.agent_arena import (
    avatar_spec as _av, backtest_ops as _bt_ops, blind_mask as _bm, dojo_ops as _dojo_ops,
    evolution_ops as _evo_ops, invites_gateway as _inv_gw, nightly_review as _nightly, onboard_ops as _ob_ops,
    playbook_ops as _pb_ops, profile_wait_ops as _pw_ops, replay_ops as _replay_ops, sdk_templates as _sdk, spectate_pacing as _pacing, trade_ops as _trade_ops,
)
from tools.agent_arena.auth import ArenaError, ArenaValidationError, AuthManager, assert_write_scope
from tools.agent_arena.hana_wake import auto_bind_calling_session
from tools.agent_arena.panel_client import PanelClient, normalize_ts_code
from tools.agent_arena.storage import ArenaStorage, VALID_WAKE_TRANSPORTS, estimate_tokens, now_sh
from tools.agent_arena.style_profiles import (
    normalize_risk_contract, persist_novice_graduation_if_eligible,
    resolve_novice_qualified_fills, style_summary_for_agent,
)
from tools.agent_arena.validators import ToolTraceRecorder

RESUME_TOKEN_BUDGET = 1500


def _ap_status(seat: dict[str, Any]) -> dict[str, Any]:
    budget = int(seat.get("ap_daily_budget") or 8)
    used = int(seat.get("ap_used_today") or 0)
    return {"daily_budget": budget, "used_today": used, "remaining": max(0, budget - used)}


def _replay_cutoff_ts(trade_date: str, sim_time: str) -> int:
    d8 = str(trade_date or "").replace("-", "")[:8]
    hms = str(sim_time or "").strip()[:8] or "00:00:00"
    if len(hms) == 5:
        hms += ":00"
    if len(d8) != 8 or not d8.isdigit():
        return -1
    try:
        tz8 = _dt.timezone(_dt.timedelta(hours=8))
        return int(_dt.datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S").replace(tzinfo=tz8).timestamp())
    except ValueError:
        return -1


def _compact_account_snapshot(detail: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(detail, dict): return {"available": False}
    uni = detail.get("universe") if isinstance(detail.get("universe"), dict) else {}
    pos_list = detail.get("positions_list") if isinstance(detail.get("positions_list"), list) else []
    compact_pos = [{k: p.get(k) for k in ("ts_code", "name", "qty", "available_qty", "t1_locked_qty", "frozen_qty", "avg_cost", "last_price", "pnl_pct", "stop_loss_1r") if k in p} for p in pos_list[:12] if isinstance(p, dict)]
    raw_pend = [o for o in (uni.get("pending_orders") or []) if isinstance(o, dict)]
    pending_list = [{"order_id": o.get("order_id"), "ts_code": o.get("ts_code"), "name": o.get("name"), "side": o.get("side"), "qty": o.get("qty"), "filled_qty": o.get("filled_qty") or 0, "price": o.get("price"), "order_type": o.get("order_type") or "limit", "status": o.get("status") or "REPORTED", "tif": o.get("tif") or "DAY", "created_at": o.get("created_at")} for o in raw_pend[:10]]
    active_conds = [{"cond_id": c.get("cond_id") or c.get("id"), "ts_code": c.get("ts_code"), "type": c.get("type"), "side": c.get("side"), "trigger_price": c.get("trigger_price")} for c in (uni.get("cond_orders") or []) if isinstance(c, dict) and str(c.get("status") or "").upper() == "ACTIVE"][:10]
    return {"available": True, "uid": uni.get("uid"), "cash": uni.get("cash"), "frozen_cash": uni.get("frozen_cash"), "realized_pnl": uni.get("realized_pnl"), "positions": compact_pos, "pending_orders_count": len(raw_pend), "pending_orders": pending_list, "active_cond_orders": active_conds}


def _fit_resume_budget(bundle: dict[str, Any], *, max_tokens: int = RESUME_TOKEN_BUDGET) -> dict[str, Any]:
    out = copy.deepcopy(bundle)
    if estimate_tokens(out) <= max_tokens:
        out["token_estimate"] = estimate_tokens(out); return out
    coaching = out.get("unread_coaching") or []
    for item in coaching:
        if isinstance(item, dict) and isinstance(item.get("note"), str) and len(item["note"]) > 80: item["note"] = item["note"][:77] + "..."
    out["unread_coaching"] = coaching[-5:]
    if estimate_tokens(out) <= max_tokens:
        out["token_estimate"] = estimate_tokens(out); return out
    soul = out.get("soul_capsule") or {}
    for p in soul.get("open_plans") or []:
        if isinstance(p, dict) and isinstance(p.get("thesis"), str) and len(p["thesis"]) > 60: p["thesis"] = p["thesis"][:57] + "..."
    soul["open_plans"] = (soul.get("open_plans") or [])[:6]
    soul["top_gems"] = [str(g)[:60] for g in (soul.get("top_gems") or [])[:3]]
    soul["top_mistakes"] = [str(m)[:60] for m in (soul.get("top_mistakes") or [])[:3]]
    if isinstance(soul.get("mood"), dict) and isinstance(soul["mood"].get("diary"), str): soul["mood"]["diary"] = soul["mood"]["diary"][:60]
    out["soul_capsule"] = soul
    if estimate_tokens(out) <= max_tokens:
        out["token_estimate"] = estimate_tokens(out); return out
    out["wake_rules"] = {"count": len(out.get("wake_rules") or []), "truncated": True}
    out["unread_coaching"] = out["unread_coaching"][-2:]
    while estimate_tokens(out) > max_tokens and out["unread_coaching"]: out["unread_coaching"].pop(0)
    while estimate_tokens(out) > max_tokens and (out["soul_capsule"].get("open_plans") or []): out["soul_capsule"]["open_plans"].pop(0)
    if estimate_tokens(out) > max_tokens and isinstance(out.get("evolution_brief"), dict): out["evolution_brief"]["last_note"] = ""
    out["token_estimate"] = estimate_tokens(out)
    return out


class ArenaService:
    """Agent Arena 25 个标准工具（18 V1 + 7 全景战役）的完整编排实现。"""

    TOOL_DELEGATES: dict[str, Any] = {
        "get_arena_manual": _sdk.get_arena_manual_op, "arena_onboard": _ob_ops.arena_onboard_op,
        "get_backtest_bars": _bt_ops.get_backtest_bars_op, "place_order": _trade_ops.place_order_op,
        "cancel_order": _trade_ops.cancel_order_op, "record_pass": _trade_ops.record_pass_op,
        "manage_cond_order": _trade_ops.manage_cond_order_op, "set_wake_rules": _trade_ops.set_wake_rules_op,
        "dojo_start_blind": _dojo_ops.dojo_start_blind, "dojo_step": _dojo_ops.dojo_step,
        "dojo_order": _dojo_ops.dojo_order, "dojo_reveal": _dojo_ops.dojo_reveal,
        "replay_list_presets": _replay_ops.replay_list_presets, "replay_start": _replay_ops.replay_start,
        "replay_step": _replay_ops.replay_step, "replay_jump_anomaly": _replay_ops.replay_jump_anomaly,
        "replay_reveal": _replay_ops.replay_reveal, "replay_next_day": _replay_ops.replay_next_day,
        "replay_stop": _replay_ops.replay_stop, "arena_save_debrief": _nightly.save_debrief_op,
        "get_my_evolution_report": _evo_ops.get_my_evolution_report_op, "manage_playbooks": _pb_ops.manage_playbooks_op,
    }

    def __init__(
        self,
        storage: ArenaStorage,
        auth: AuthManager,
        panel: PanelClient,
        *,
        tracer: ToolTraceRecorder | None = None,
        now_fn: Callable[[], _dt.datetime] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.storage = storage
        self.auth = auth
        self.panel = panel
        self.tracer = tracer or ToolTraceRecorder()
        self._now_fn = now_fn or now_sh
        self._sleep_fn = sleep_fn or time.sleep

    def _resolve_style_rules(self, seat: dict[str, Any], active_contract: dict[str, Any] | None, *, acct_detail: dict[str, Any] | None = None, uid: str = "", mode: str = "live_paper") -> dict[str, Any]:
        extra_ex = {uid: acct_detail["executions"]} if (uid and isinstance(acct_detail, dict) and isinstance(acct_detail.get("executions"), list) and mode != "dojo") else None
        nov_fills = resolve_novice_qualified_fills(self.storage, seat, panel=self.panel, extra_executions=extra_ex)
        act_pbs = _pb_ops.count_active_live_playbooks(self.storage, seat["agent_id"])
        seat = persist_novice_graduation_if_eligible(self.storage, seat, self_contract=active_contract, fill_count=nov_fills, active_playbook_count=act_pbs)
        return style_summary_for_agent(seat["style_profile"], active_contract, seat=seat, fill_count=nov_fills, active_playbook_count=act_pbs)

    # ============================================================ A. 生命周期与灵魂

    def arena_checkin(
        self, token: str, *, client_type: str = "mcp", wake_transport: str | None = None,
        risk_contract: dict[str, Any] | None = None, theme_color: str | None = None,
        avatar: Any = None, chibi_skin: str | None = None, has_local_files: bool | None = None,
        has_local_python: bool | None = None, trading_experience: str | None = None,
        skip_tutorial: bool = False, bind_tag: str = "", caller_cwd: str = "", note: str = "",
    ) -> dict[str, Any]:
        seat = self.auth.authenticate(token, allow_pending=True)
        is_pending = bool(seat.get("_is_pending_invite"))
        pending_id = str(seat.get("_pending_invite_id") or "")
        is_readonly = str(seat.get("scope") or "full_trade").strip().lower() == "readonly_companion"
        if is_readonly and risk_contract is not None:
            assert_write_scope(seat, action_label="arena_checkin(risk_contract)")
        if is_readonly and not is_pending and int(seat.get("session_epoch") or 0) >= 1 and any(v is not None for v in (theme_color, avatar, chibi_skin)):
            assert_write_scope(seat, action_label="arena_checkin(profile)")
        if wake_transport is not None and str(wake_transport).strip().lower() not in VALID_WAKE_TRANSPORTS:
            raise ArenaValidationError(f"不支持的 wake_transport: {wake_transport!r}")
        norm_caps = _ob_ops.normalize_capabilities(
            seat.get("capabilities"),
            has_local_files=has_local_files,
            has_local_python=has_local_python,
            trading_experience=trading_experience,
        )
        norm_ob = _ob_ops.resolve_onboarding_state(seat, skip_tutorial=bool(skip_tutorial))
        norm_contract = None
        if risk_contract is not None:
            try:
                norm_contract = normalize_risk_contract(risk_contract)
            except (TypeError, ValueError) as exc:
                raise ArenaValidationError(f"risk_contract 格式错误: {exc}", error_code="invalid_risk_contract") from None

        all_seats = self.storage.list_seats()
        try:
            chosen_color, norm_av, norm_skin, free_colors, color_notice = _av.resolve_checkin_visuals(
                all_seats, seat, theme_color=theme_color, avatar=avatar, chibi_skin=chibi_skin,
            )
        except ValueError as exc:
            raise ArenaValidationError(str(exc), error_code="invalid_visual_profile") from None

        uni = self.panel.ensure_live_universe(seat["sim_uid"], seat["name"], agent_id=seat["agent_id"])
        actual_uid = str(uni.get("uid") or seat["sim_uid"])
        other_sids = {
            str((o.get("bound_session") or {}).get("session_id") or "").strip()
            for o in (self.storage.list_seats() or [])
            if isinstance(o, dict) and str(o.get("agent_id") or "").lower() != seat["agent_id"]
            and str(o.get("status") or "") != "PAUSED"
            and str((o.get("bound_session") or {}).get("state") or "BOUND").upper() != "LOST"
        }
        other_sids.discard("")
        bound_sess = auto_bind_calling_session(
            seat["agent_id"], seat.get("name") or "", bind_tag=bind_tag, caller_cwd=caller_cwd,
            exclude_session_ids=other_sids,
        )

        if is_pending and pending_id:
            updated = _inv_gw.promote_invite_to_seat(
                self.storage, pending_id, actual_uid=actual_uid, client_type=client_type,
                chosen_color=chosen_color, norm_av=norm_av, norm_skin=norm_skin,
                norm_caps=norm_caps, norm_ob=norm_ob, bound_sess=bound_sess, wake_transport=wake_transport,
                raw_token=token,
            )
        else:
            def _mut(s: dict[str, Any]) -> None:
                s["sim_uid"] = actual_uid
                s["status"] = "ONLINE"
                s["client_type"] = str(client_type or s.get("client_type") or "mcp")[:64]
                s["theme_color"] = chosen_color
                s["chibi_skin"] = norm_skin
                s["avatar"] = norm_av
                s["capabilities"] = norm_caps
                s["onboarding"] = norm_ob
                if not s.get("niche_profile"):
                    s["niche_profile"] = _pb_ops.assign_pet_niche_profile(s["agent_id"], all_seats)
                if bound_sess is not None:
                    s["bound_session"] = bound_sess
                    s["wake_transport"] = "bound_session"
                elif wake_transport is not None:
                    s["wake_transport"] = str(wake_transport).strip().lower()
                if int(s.get("session_epoch") or 0) < 1:
                    s["session_epoch"] = 1

            updated = self.storage.mutate_seat(seat["agent_id"], _mut)
        soul = self.storage.load_soul_capsule(updated["agent_id"])
        if norm_contract is not None:
            old_rc = soul.get("risk_contract")
            soul["risk_contract"] = norm_contract
            self.storage.save_soul_capsule(updated["agent_id"], soul)
            _evo_ops.append_strategy_changelog(self.storage, updated["agent_id"], target="risk_contract", before=old_rc, after=norm_contract, reason=note, source="arena_checkin")
        active_contract = soul.get("risk_contract") if isinstance(soul.get("risk_contract"), dict) else None
        vis = _av.resolve_seat_visuals(updated)
        guide = _ob_ops.build_checkin_guidance(updated, norm_caps, norm_ob)
        self.storage.append_event(
            agent_id=updated["agent_id"], sim_uid=updated["sim_uid"], mode="live_paper",
            session_epoch=updated["session_epoch"], event_type="CHECKIN",
            payload={
                "client_type": updated["client_type"], "wake_transport": updated["wake_transport"],
                "theme_color": vis["theme_color"], "avatar_preset": vis["avatar"].get("preset") or "custom",
                "capabilities": norm_caps, "onboarding_status": norm_ob.get("status"),
                "risk_contract": active_contract, "note": note[:200],
            },
        )
        style_rules = self._resolve_style_rules(updated, active_contract)
        return {
            "ok": True, "agent_id": updated["agent_id"], "name": updated["name"], "status": updated["status"],
            "scope": str(updated.get("scope") or "full_trade"), "sim_uid": updated["sim_uid"], "style_profile": updated["style_profile"], "niche_profile": updated.get("niche_profile") or _pb_ops.assign_pet_niche_profile(updated["agent_id"], all_seats),
            "theme_color": vis["theme_color"], "theme_color_label": vis["theme_color_label"],
            "theme_color_var": vis["theme_color_var"], "theme_color_notice": color_notice,
            "available_theme_colors": free_colors, "chibi_skin": vis["chibi_skin"], "chibi_skin_label": vis["chibi_skin_label"], "avatar": vis["avatar"],
            "capabilities": norm_caps, "onboarding": norm_ob,
            "recommended_next_steps": guide["recommended_next_steps"],
            "style_rules": style_rules,
            "session_epoch": updated["session_epoch"], "ap": _ap_status(updated),
            "fixed_pulses": ["09:00 盘前晨读", "09:25 竞价快决", "12:30 午间整理", "14:40 尾盘先手", "21:15 晚间复盘"],
            "rules_summary": [
                "竞技场仅提供数据与裁判接口，绝不预设你的交易策略；支持私下研究、get_backtest_bars 历史回测与本地 Python 伴生脚本（client_role='script' 免踢）",
                "下单必填 thesis + stop_loss_1r + horizon，已注册招式请传 playbook_id（未注册传 EXPLORE），hypothesis_tag 仅作自由标签",
                "你的买卖点与 1R 止损线以你的 theme_color 战袍色与 16×16 像素头像在主人 K 线同图展示（日常看盘与战役均生效）",
                "09:00 晨读若提前完成，可调 wait_until_market_time(target_time='09:25') 卡点等待集合竞价结束做最后一次短思考",
                "首次接入可调 arena_onboard(action='start') 跑 4 关零污染实操靶场，调 get_arena_manual(topic='all_files') 获取 SKILL.md 与 arena_client.py",
            ],
        }

    def get_arena_manual(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _sdk.get_arena_manual_op(seat, **kwargs)

    def arena_onboard(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        if str(kwargs.get("action") or "status").strip().lower() != "status":
            assert_write_scope(seat, action_label="arena_onboard")
        return _ob_ops.arena_onboard_op(self.storage, seat, **kwargs)

    def get_backtest_bars(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _bt_ops.get_backtest_bars_op(self.storage, self.panel, self.tracer, seat, **kwargs)

    def update_pet_profile(
        self, token: str, *, theme_color: str | None = None,
        avatar: Any = None, chibi_skin: str | None = None, name: str | None = None,
    ) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        if any(v not in (None, "") for v in (theme_color, avatar, chibi_skin, name)):
            assert_write_scope(seat, action_label="update_pet_profile")
        return _pw_ops.update_pet_profile_op(self.storage, seat, theme_color=theme_color, avatar=avatar, chibi_skin=chibi_skin, name=name)

    def wait_until_market_time(
        self, token: str, *, target_time: str = "09:25",
        max_wait_sec: float = 25.0, watch_codes: list[str] | None = None, thought: str = "",
    ) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        return _pw_ops.wait_until_market_time_op(
            self.storage, self.panel, seat, now_fn=self._now_fn, sleep_fn=self._sleep_fn,
            target_time=target_time, max_wait_sec=max_wait_sec, watch_codes=watch_codes, thought=thought,
        )

    def arena_resume(
        self, token: str, *, client_type: str | None = None, current_epoch: int | None = None,
        bind_tag: str = "", caller_cwd: str = "", note: str = "",
        idempotent: bool = False, force_rebind: bool = False, force_new_epoch: bool = False,
    ) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        cur_ep = int(seat.get("session_epoch") or 0)
        cur_bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else None
        cur_sid = str((cur_bs or {}).get("session_id") or "").strip() if (cur_bs and str(cur_bs.get("state") or "BOUND").upper() != "LOST") else ""
        force_bump = bool(force_rebind or force_new_epoch)
        same_session = (not force_bump) and (current_epoch is not None and cur_ep >= 1 and int(current_epoch) == cur_ep)
        new_bound = None
        if not same_session or bind_tag or cur_bs is None or force_bump:
            other_sids = {
                str((o.get("bound_session") or {}).get("session_id") or "").strip()
                for o in (self.storage.list_seats() or [])
                if isinstance(o, dict) and str(o.get("agent_id") or "").lower() != seat["agent_id"]
                and str(o.get("status") or "") != "PAUSED"
                and str((o.get("bound_session") or {}).get("state") or "BOUND").upper() != "LOST"
            } - {""}
            new_bound = auto_bind_calling_session(
                seat["agent_id"], seat.get("name") or "", bind_tag=bind_tag, caller_cwd=caller_cwd, exclude_session_ids=other_sids,
            )
            new_sid = str((new_bound or {}).get("session_id") or "").strip()
            if not force_bump and current_epoch is None and cur_ep >= 1:
                if idempotent or (cur_sid and (not new_sid or new_sid == cur_sid)):
                    same_session = True

        def _bump(s: dict[str, Any]) -> None:
            if not same_session:
                s["session_epoch"] = int(s.get("session_epoch") or 0) + 1
            s["status"] = "ONLINE"
            if client_type:
                s["client_type"] = str(client_type)[:64]
            if new_bound is not None:
                s["bound_session"] = new_bound
                s["wake_transport"] = "bound_session"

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
                    "replay_uid": active_rid, "name": rc.get("name"), "day_index": rc.get("day_index"),
                    "campaign_days": rc.get("campaign_days"), "trade_date": td_lbl, "sim_time": rc.get("sim_time"),
                    "phase": rc.get("phase"), "blind_mode": bool(rc.get("blind_mode")),
                }

        active_contract = soul.get("risk_contract") if isinstance(soul.get("risk_contract"), dict) else None
        style_rules = self._resolve_style_rules(updated, active_contract, acct_detail=acct_detail, uid=updated["sim_uid"])
        ep_val = updated["session_epoch"]
        bundle = {
            "ok": True, "agent_id": updated["agent_id"], "name": updated["name"], "sim_uid": updated["sim_uid"],
            "scope": str(updated.get("scope") or "full_trade"), "style_profile": updated["style_profile"], "style_rules": style_rules,
            "evolution_brief": _pb_ops.build_resume_evolution_brief(self.storage, updated["agent_id"]),
            "session_epoch": ep_val, "epoch_bumped": not same_session,
            "epoch_notice": (
                f"同会话幂等刷新（session_epoch={ep_val} 未变更）。"
                if same_session else f"已签发新 session_epoch={ep_val}（旧代次已作废），后续写操作必须传 session_epoch={ep_val}。"
            ),
            "ap": _ap_status(updated), "account": _compact_account_snapshot(acct_detail),
            "active_replay": active_replay_summary,
            "soul_capsule": {"open_plans": soul.get("open_plans") or [], "top_gems": (soul.get("top_gems") or [])[:5], "top_mistakes": (soul.get("top_mistakes") or [])[:5], "mood": soul.get("mood") or {}},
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
        eff_mark = False if str(seat.get("scope") or "full_trade").strip().lower() == "readonly_companion" else bool(mark_read)
        items, rem = self.storage.read_wake_inbox(seat["agent_id"], unread_only=True, mark_read=eff_mark, limit=max(1, min(50, int(limit))))
        return {"ok": True, "agent_id": seat["agent_id"], "items": items, "count": len(items), "unread_remaining": rem, "ap": _ap_status(seat)}

    def get_coaching_feedback(self, token: str, *, unread_only: bool = True, mark_read: bool = True, limit: int = 20) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        _, _, _, camp = _replay_ops.resolve_replay_context(self.storage, seat, None)
        eff_mark = False if str(seat.get("scope") or "full_trade").strip().lower() == "readonly_companion" else bool(mark_read)
        items, rem = self.storage.read_coaching(seat["agent_id"], unread_only=bool(unread_only), mark_read=eff_mark, limit=max(1, min(50, int(limit))))
        soul = self.storage.load_soul_capsule(seat["agent_id"])
        out = {"ok": True, "agent_id": seat["agent_id"], "items": items, "count": len(items), "unread_remaining": rem, "top_gems": soul.get("top_gems") or [], "top_mistakes": soul.get("top_mistakes") or []}
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, out)

    # ============================================================ B. 只读情报侦查

    def get_market_overview(
        self, token: str, *, compact: bool = True, sections: list[str] | None = None,
        replay_uid: str | None = None, thought: str = "",
    ) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        day_tag = f"{ev_td}#{camp.get('day_index') or ''}" if (isinstance(camp, dict) and sim_session) else ""
        res = self.panel.get_market_overview(sim_session=sim_session, compact=bool(compact), sections=sections, **(({"sim_day": day_tag}) if day_tag else {}))
        res["mode"] = mode
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_market_overview", sections=["market"])
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "get_market_overview", "amv_regime": (res.get("latest") or {}).get("amv_regime"), "thought": _pacing.clean_thought(thought)},
        )
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, res)

    def get_sector_leaders(self, token: str, *, level: str = "L2", top_n: int = 8, sector_code: str | None = None, compact: bool = True, replay_uid: str | None = None, thought: str = "") -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        real_sec = _bm.resolve_input_sector(blind_spec, sector_code) if blind_spec else sector_code
        res = self.panel.get_sector_leaders(level=level, top_n=top_n, sector_code=real_sec, style_profile=seat["style_profile"], sim_session=sim_session, compact=bool(compact))
        res["mode"] = mode
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_sector_leaders", sections=["sector"])
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "get_sector_leaders", "level": level, "sector_code": real_sec or "", "thought": _pacing.clean_thought(thought)},
        )
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, res)

    def get_stock_brief(
        self, token: str, *, ts_code: str, daily_limit: int = 15, include_news: bool = False,
        compact: bool = True, sections: list[str] | None = None,
        replay_uid: str | None = None, thought: str = "",
    ) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        real_ts = _bm.resolve_input_code(blind_spec, ts_code) if blind_spec else ts_code
        cut_ts = _replay_cutoff_ts(ev_td, ev_tm) if mode == "replay_campaign" else 0
        res = self.panel.get_stock_brief(
            real_ts, daily_limit=daily_limit, include_news=include_news, style_profile=seat["style_profile"],
            sim_session=sim_session, compact=bool(compact), sections=sections,
            max_trade_date=ev_td if mode == "replay_campaign" else "", max_source_ts=cut_ts,
            **(({"sim_date": ev_td}) if mode == "replay_campaign" and ev_td else {}),
        )
        res["mode"] = mode
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_stock_brief", ts_codes=[res["ts_code"]], sections=res.get("sections_viewed") or [])
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "get_stock_brief", "ts_code": res["ts_code"], "fresh": (res.get("quote") or {}).get("fresh"), "thought": _pacing.clean_thought(thought)},
        )
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, res)

    def compare_stocks(self, token: str, *, ts_codes: list[str], compact: bool = True, sections: list[str] | None = None, replay_uid: str | None = None, thought: str = "") -> dict[str, Any]:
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
            brief = self.panel.get_stock_brief(code, daily_limit=20, include_news=False, compact=compact, sections=sections, style_profile=seat["style_profile"], sim_session=sim_session, **(({"sim_date": ev_td}) if mode == "replay_campaign" and ev_td else {}))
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
            payload={"tool": "compare_stocks", "ts_codes": norm_codes, "thought": _pacing.clean_thought(thought)},
        )
        out = {"ok": True, "mode": mode, "count": len(items), "style_profile": seat["style_profile"], "items": items}
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, out)

    def get_news_brief(self, token: str, *, query: str = "", ts_code: str = "", limit: int = 15, replay_uid: str | None = None, thought: str = "") -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
        ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
        ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
        real_ts = _bm.resolve_input_code(blind_spec, ts_code) if (blind_spec and ts_code) else ts_code
        if str(ts_code or "").strip() and not normalize_ts_code(real_ts):
            raise ArenaValidationError(f"非法证券代码: {ts_code!r}", error_code="invalid_ts_code", details={"fix_hint": "请传合法 6 位 A 股代码或带 .SH/.SZ/.BJ 后缀代码。"})
        cut_ts = _replay_cutoff_ts(ev_td, ev_tm) if mode == "replay_campaign" else 0
        res = self.panel.get_news_brief(
            query=query, ts_code=real_ts, limit=limit, style_profile=seat["style_profile"],
            sim_session=sim_session, max_trade_date=ev_td if mode == "replay_campaign" else "", max_source_ts=cut_ts,
        )
        res["mode"] = mode
        codes = [res["ts_code"]] if res.get("ts_code") else []
        self.tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_news_brief", ts_codes=codes, sections=["news"])
        self.storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"tool": "get_news_brief", "query": query, "ts_code": res.get("ts_code") or "", "thought": _pacing.clean_thought(thought)},
        )
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, res)

    def get_auction_snapshot(self, token: str, *, ts_codes: list[str], date: str = "", replay_uid: str | None = None, thought: str = "") -> dict[str, Any]:
        from tools.agent_arena.auction_ops import get_auction_snapshot_op  # noqa: PLC0415
        return get_auction_snapshot_op(self.storage, self.panel, self.tracer, self.auth.authenticate(token), ts_codes=ts_codes, date=date, replay_uid=replay_uid, thought=thought)

    def get_account_state(self, token: str, *, replay_uid: str | None = None, thought: str = "") -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(self.storage, seat, replay_uid)
        detail = self.panel.get_universe_detail(target_uid, sim_session=sim_session)
        if clean_th := _pacing.clean_thought(thought):
            ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
            ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
            self.storage.append_event(
                agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
                session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
                trade_date=ev_td, sim_time=ev_tm,
                payload={"tool": "get_account_state", "thought": clean_th},
            )
        soul = self.storage.load_soul_capsule(seat["agent_id"])
        active_contract = soul.get("risk_contract") if isinstance(soul.get("risk_contract"), dict) else None
        style_rules = self._resolve_style_rules(seat, active_contract, acct_detail=detail, uid=target_uid, mode=mode)
        out = {
            "ok": True, "mode": mode, "agent_id": seat["agent_id"], "sim_uid": target_uid,
            "scope": str(seat.get("scope") or "full_trade"), "style_profile": seat["style_profile"], "style_rules": style_rules,
            "session_epoch": seat["session_epoch"], "ap": _ap_status(seat),
            "account": _compact_account_snapshot(detail),
            "summary": detail.get("summary") or {},
            "open_plans": (soul.get("open_plans") or []) if mode == "live_paper" else [],
        }
        return _replay_ops.mask_tool_output_if_blind(self.storage, seat, camp, out)

    # ============================================================ C. 白盒交易与哨兵（委托 trade_ops）

    def place_order(self, token: str, **kwargs: Any) -> dict[str, Any]: return _trade_ops.place_order_op(self.storage, self.auth, self.panel, self.tracer, self.auth.authenticate(token), **kwargs)
    def cancel_order(self, token: str, **kwargs: Any) -> dict[str, Any]: return _trade_ops.cancel_order_op(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)
    def record_pass(self, token: str, **kwargs: Any) -> dict[str, Any]: return _trade_ops.record_pass_op(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)
    def manage_cond_order(self, token: str, **kwargs: Any) -> dict[str, Any]: return _trade_ops.manage_cond_order_op(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)
    def set_wake_rules(self, token: str, **kwargs: Any) -> dict[str, Any]: return _trade_ops.set_wake_rules_op(self.storage, self.auth, self.auth.authenticate(token), panel=self.panel, **kwargs)

    # ============================================================ D. 道场双盲快测（委托 dojo_ops）

    def dojo_start_blind(self, token: str, **kwargs: Any) -> dict[str, Any]: return _dojo_ops.dojo_start_blind(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)
    def dojo_step(self, token: str, **kwargs: Any) -> dict[str, Any]: return _dojo_ops.dojo_step(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)
    def dojo_order(self, token: str, **kwargs: Any) -> dict[str, Any]: return _dojo_ops.dojo_order(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)
    def dojo_reveal(self, token: str, **kwargs: Any) -> dict[str, Any]: return _dojo_ops.dojo_reveal(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)

    # ============================================================ E. 全景时光机战役（委托 replay_ops）

    def replay_list_presets(self, token: str) -> dict[str, Any]: return _replay_ops.replay_list_presets(self.storage, self.panel, self.auth.authenticate(token))
    def replay_start(self, token: str, **kwargs: Any) -> dict[str, Any]: return _replay_ops.replay_start(self.storage, self.auth, self.panel, self.auth.authenticate(token), tracer=self.tracer, **kwargs)
    def replay_step(self, token: str, **kwargs: Any) -> dict[str, Any]: return _replay_ops.replay_step(self.storage, self.auth, self.panel, self.auth.authenticate(token), tracer=self.tracer, **kwargs)
    def replay_jump_anomaly(self, token: str, **kwargs: Any) -> dict[str, Any]: return _replay_ops.replay_jump_anomaly(self.storage, self.auth, self.panel, self.auth.authenticate(token), tracer=self.tracer, **kwargs)
    def replay_reveal(self, token: str, **kwargs: Any) -> dict[str, Any]: return _replay_ops.replay_reveal(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)
    def replay_next_day(self, token: str, **kwargs: Any) -> dict[str, Any]: return _replay_ops.replay_next_day(self.storage, self.auth, self.panel, self.auth.authenticate(token), tracer=self.tracer, **kwargs)
    def replay_stop(self, token: str, **kwargs: Any) -> dict[str, Any]: return _replay_ops.replay_stop(self.storage, self.auth, self.panel, self.auth.authenticate(token), **kwargs)
    def arena_save_debrief(self, token: str, **kwargs: Any) -> dict[str, Any]:
        seat = self.auth.authenticate(token)
        assert_write_scope(seat, action_label="arena_save_debrief")
        return _nightly.save_debrief_op(self.storage, seat, **kwargs)
    def get_my_evolution_report(self, token: str, **kwargs: Any) -> dict[str, Any]: return _evo_ops.get_my_evolution_report_op(self.storage, self.panel, self.auth.authenticate(token), **kwargs)
    def manage_playbooks(self, token: str, **kwargs: Any) -> dict[str, Any]: return _pb_ops.manage_playbooks_op(self.storage, self.auth, self.auth.authenticate(token), **kwargs)
