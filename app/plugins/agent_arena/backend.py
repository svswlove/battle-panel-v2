# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/backend.py · Agent Arena 单宠观战面板插件路由（/api/p/agent_arena/*）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")
_CAMP = load_sibling_module(__file__, __package__ or "", "agent_arena", "campaigns")
_STYLE = load_sibling_module(__file__, __package__ or "", "agent_arena", "sentinel_style")
_DISC = load_sibling_module(__file__, __package__ or "", "agent_arena", "discipline")
_PERF = load_sibling_module(__file__, __package__ or "", "agent_arena", "performance")
_SPEC = load_sibling_module(__file__, __package__ or "", "agent_arena", "spectate")
_DERBY = load_sibling_module(__file__, __package__ or "", "agent_arena", "derby")
_AV = load_sibling_module(__file__, __package__ or "", "agent_arena", "avatar_spec")
_KMARKS = load_sibling_module(__file__, __package__ or "", "agent_arena", "kline_marks")
_LIFE = load_sibling_module(__file__, __package__ or "", "agent_arena", "seat_lifecycle")
_COMP = load_sibling_module(__file__, __package__ or "", "agent_arena", "companion")
_SKINS = load_sibling_module(__file__, __package__ or "", "agent_arena", "skin_packs")
_STRENGTH = load_sibling_module(__file__, __package__ or "", "agent_arena", "pet_strength_adapter")
_INV = load_sibling_module(__file__, __package__ or "", "agent_arena", "invites")
_CDET = load_sibling_module(__file__, __package__ or "", "agent_arena", "campaign_detail")
_EVO = load_sibling_module(__file__, __package__ or "", "agent_arena", "evolution")


class CreateSeatBody(BaseModel):
    agent_id: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=48)
    style_profile: str = Field(default="balanced")
    ap_daily_budget: int = Field(default=8, ge=1, le=30)
    wake_transport: str = Field(default="inbox_only")
    theme_color: str = Field(default="")
    chibi_skin: str = Field(default="")
    avatar: Any = Field(default=None)
    onboarding_mode: str = Field(default="standard")


class UpdateSeatProfileBody(BaseModel):
    theme_color: Optional[str] = Field(default=None)
    chibi_skin: Optional[str] = Field(default=None)
    avatar: Any = Field(default=None)
    name: Optional[str] = Field(default=None, max_length=48)


class TokenActionBody(BaseModel):
    rotate: bool = Field(default=True)


class PauseSeatBody(BaseModel):
    paused: bool = Field(default=True)
    reason: str = Field(default="", max_length=160)


class DeleteSeatBody(BaseModel):
    archive_ledger: bool = Field(default=True)


class CoachBody(BaseModel):
    action: str = Field(..., description="gem | mistake | note")
    text: str = Field(..., min_length=2, max_length=240)
    ts_code: str = Field(default="")
    ref_event_ts: str = Field(default="")
    count: int = Field(default=1, ge=1, le=999)


class LifelineBody(BaseModel):
    lifeline_type: str = Field(..., description="block_hint | clue_drop")
    message: str = Field(..., min_length=2, max_length=240)
    ts_code: str = Field(default="")
    replay_uid: str = Field(default="")
    trade_date: str = Field(default="")
    sim_time: str = Field(default="")


class CampaignPromptBody(BaseModel):
    preset_id: str = Field(default="")
    start_date: str = Field(default="")
    campaign_days: int = Field(default=5, ge=2, le=30)
    initial_cash: float = Field(default=500000.0, gt=0)
    blind_mode: bool = Field(default=False)
    title: str = Field(default="", max_length=80)
    notify_inbox: bool = Field(default=False)
    auto_wake: bool = Field(default=True)


class SpectateControlBody(BaseModel):
    spectate_active: Optional[bool] = Field(default=None)
    paused: Optional[bool] = Field(default=None)
    pace: Optional[str] = Field(default=None)
    clear_ticket: bool = Field(default=False)


class CompanionAskBody(BaseModel):
    ts_code: str = Field(default="", max_length=24)
    stock_name: str = Field(default="", max_length=48)
    prompt_kind: str = Field(default="watch_together", max_length=32)
    message: str = Field(default="", max_length=280)


class CompanionToggleBody(BaseModel):
    enabled: bool = Field(default=True)


class BatchCampaignPromptBody(BaseModel):
    agent_ids: list[str] = Field(default_factory=list)
    preset_id: str = Field(default="")
    start_date: str = Field(default="")
    campaign_days: int = Field(default=5, ge=2, le=30)
    initial_cash: float = Field(default=500000.0, gt=0)
    blind_mode: bool = Field(default=False)
    title: str = Field(default="", max_length=80)
    notify_inbox: bool = Field(default=False)
    auto_wake: bool = Field(default=True)


def register(ctx: Any, *, sim_base_dir: Optional[Path] = None) -> APIRouter:
    router = APIRouter()
    cfg = getattr(ctx, "config", None) or {}
    mcp_port = int(cfg.get("mcp_port") or 8819)
    store = _STORE.ArenaPluginStore(ctx=ctx, mcp_port=mcp_port)

    def _handle_err(exc: Exception) -> None:
        if isinstance(exc, FileExistsError):
            raise HTTPException(status_code=409, detail=str(exc)) from None
        if isinstance(exc, KeyError):
            raise HTTPException(status_code=404, detail=str(exc)) from None
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=400, detail=str(exc)) from None
        raise HTTPException(status_code=500, detail=str(exc)) from None

    @router.get("/state")
    def get_state(agent_id: str = Query(default="")) -> dict[str, Any]:
        seats = store.list_seats()
        active_id = str(agent_id or "").strip().lower()
        seat = None
        if active_id:
            seat = next((s for s in seats if s["agent_id"] == active_id), None)
        if seat is None and seats:
            seat = seats[0]
            active_id = seat["agent_id"]

        if seat is None:
            return {
                "ok": True,
                "arena_enabled": _COMP.is_arena_enabled(store),
                "mcp_port": mcp_port,
                "seats": [],
                "active_agent_id": "",
                "seat": None,
                "account": None,
                "wake_rules": [],
                "wake_inbox": [],
                "unread_wake_count": 0,
                "funnel": {"stage1_wake": [], "stage2_scans": [], "stage3_rejects": [], "stage4_verdict": []},
                "soul_capsule": None,
                "mood": _ALPHA.derive_pet_mood(None, None, None, None),
                "lifeline": {"daily_limit": 1, "used_today": False, "remaining": 1, "last_used": None},
                "homework_summary": {"total_decisions": 0, "compared_pairs": 0, "avg_pick_alpha_pct": None, "win_vs_rejected_count": 0, "hallucinated_count": 0},
                "active_replay": None,
                "style_meta": _STYLE.get_style_meta("balanced"),
                "sentinel": _STYLE.build_sentinel_status(store, None),
                "discipline_summary": _DISC.build_discipline_audit(ctx, store, None, sim_base_dir=sim_base_dir)["summary"],
                "derby_brief": {"seat_count": 0, "active_replay_seats": 0, "crossfire_count": 0},
                "theme_colors": _AV.list_theme_color_availability([], exclude_agent_id=""),
                "avatar_presets": _AV.list_avatar_preset_availability([], exclude_agent_id=""),
                "chibi_skins": _AV.list_chibi_skin_availability([], exclude_agent_id="", extra_skins=_SKINS.list_skin_packs(store).get("skins")),
                "skin_packs": _SKINS.public_skin_packs_summary(store),
                "pet_profile": None,
                "pending_invites": _INV.list_pending_invites(store),
            }

        names = _ALPHA.load_stock_names(ctx)
        all_events = store.read_events(active_id, limit=0)
        events = all_events[-120:]
        wake_rules = [{**r, "name": _ALPHA.stock_name_of(str(r.get("ts_code") or ""), names)} if (isinstance(r, dict) and r.get("ts_code") and not r.get("name")) else r for r in store.load_wake_rules(active_id)]
        wake_inbox_all = store.read_wake_inbox(active_id, limit=30)
        wake_inbox = [w for w in wake_inbox_all if str(w.get("mode") or "live_paper") != "replay_campaign"][-20:]
        soul = store.load_soul_capsule(active_id)
        account = _ALPHA.read_sim_account(seat["sim_uid"], sim_base_dir=sim_base_dir)
        hw = _ALPHA.build_pick_alpha_homework(ctx, all_events, names)
        funnel = _ALPHA.build_scout_funnel(events, wake_inbox, names)
        mood = _ALPHA.derive_pet_mood(seat, soul, account, hw["summary"])
        unread_cnt = sum(1 for w in wake_inbox if not w.get("read"))
        camp_ov = _CAMP.build_replay_overview(store, ctx, seat, sim_base_dir=sim_base_dir, stock_names=names)
        act_c = camp_ov.get("active")
        active_replay_brief = (
            {k: act_c.get(k) for k in ("replay_uid", "name", "blind_mode", "day_index", "campaign_days", "trade_date", "sim_time", "phase_label", "equity", "return_pct")}
            if isinstance(act_c, dict) else None
        )

        disc_sum = _DISC.build_discipline_audit(ctx, store, seat, sim_base_dir=sim_base_dir, stock_names=names, events=all_events)["summary"]
        pet_profile = _STRENGTH.build_pet_strength_profile(ctx, store, seat, all_seats=seats, account=account, hw_summary=hw["summary"], camp_overview=camp_ov, discipline_summary=disc_sum, sim_base_dir=sim_base_dir)
        return {
            "ok": True,
            "arena_enabled": _COMP.is_arena_enabled(store),
            "mcp_port": mcp_port,
            "seats": seats,
            "active_agent_id": active_id,
            "seat": seat,
            "account": account,
            "wake_rules": wake_rules,
            "wake_inbox": list(reversed(wake_inbox[-12:])),
            "unread_wake_count": unread_cnt,
            "funnel": funnel,
            "soul_capsule": soul,
            "mood": mood,
            "lifeline": store.lifeline_status(active_id),
            "homework_summary": hw["summary"],
            "active_replay": active_replay_brief,
            "campaign_stats": camp_ov.get("stats"),
            "style_meta": _STYLE.get_style_meta(seat.get("style_profile")),
            "sentinel": _STYLE.build_sentinel_status(store, seat, events=events, wake_inbox=wake_inbox),
            "discipline_summary": disc_sum,
            "derby_brief": _DERBY.build_derby_brief(ctx, store, seats, sim_base_dir=sim_base_dir, stock_names=names),
            "theme_colors": _AV.list_theme_color_availability(seats, exclude_agent_id=active_id),
            "avatar_presets": _AV.list_avatar_preset_availability(seats, exclude_agent_id=active_id),
            "chibi_skins": _AV.list_chibi_skin_availability(seats, exclude_agent_id=active_id, extra_skins=_SKINS.list_skin_packs(store).get("skins")),
            "skin_packs": _SKINS.public_skin_packs_summary(store),
            "pet_profile": pet_profile,
            "pending_invites": _INV.list_pending_invites(store),
        }

    @router.post("/seats")
    def create_seat(body: CreateSeatBody) -> dict[str, Any]:
        try:
            seat, raw_tok, invite_prompt = store.create_seat(
                body.agent_id, body.name, style_profile=body.style_profile,
                ap_daily_budget=body.ap_daily_budget, wake_transport=body.wake_transport,
                theme_color=body.theme_color, chibi_skin=body.chibi_skin, avatar=body.avatar,
                onboarding_mode=body.onboarding_mode, sim_base_dir=sim_base_dir,
            )
            return {"ok": True, "seat": seat, "token": raw_tok, "invite_prompt": invite_prompt}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/profile")
    def update_seat_profile(agent_id: str, body: UpdateSeatProfileBody) -> dict[str, Any]:
        try:
            seat = store.update_seat_profile(agent_id, theme_color=body.theme_color, chibi_skin=body.chibi_skin, avatar=body.avatar, name=body.name)
            return {"ok": True, "seat": seat}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/token")
    def token_action(agent_id: str, body: TokenActionBody) -> dict[str, Any]:
        try:
            seat, new_tok, prompt = store.revoke_or_rotate_token(agent_id, rotate=bool(body.rotate))
            out: dict[str, Any] = {"ok": True, "seat": seat, "rotated": bool(new_tok)}
            if new_tok:
                out["token"] = new_tok
                out["invite_prompt"] = prompt
            return out
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/pause")
    def pause_or_resume_seat(agent_id: str, body: PauseSeatBody) -> dict[str, Any]:
        try:
            return _LIFE.set_seat_paused(store, agent_id, paused=bool(body.paused), reason=body.reason)
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/delete")
    def delete_seat(agent_id: str, body: DeleteSeatBody) -> dict[str, Any]:
        try:
            return _LIFE.delete_seat(
                store, agent_id, archive_ledger=bool(body.archive_ledger), sim_base_dir=sim_base_dir,
            )
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/seats/{agent_id}/resume_prompt")
    def get_resume_prompt(agent_id: str) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            return {
                "ok": True,
                "agent_id": seat["agent_id"],
                "resume_prompt": _STORE.render_resume_prompt(seat, mcp_port=mcp_port),
            }
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/wake_inbox/{item_id}/ack")
    def ack_wake_item(agent_id: str, item_id: str) -> dict[str, Any]:
        try:
            changed = store.ack_wake_inbox(agent_id, item_id)
            return {"ok": True, "agent_id": agent_id, "item_id": item_id, "acked": changed}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/seats/{agent_id}/homework")
    def get_homework(agent_id: str) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            names = _ALPHA.load_stock_names(ctx)
            events = store.read_events(seat["agent_id"], limit=160)
            hw = _ALPHA.build_pick_alpha_homework(ctx, events, names)
            soul = store.load_soul_capsule(seat["agent_id"])
            raw_coaching = store.read_coaching(seat["agent_id"], limit=40)
            coaching = list(reversed([c for c in raw_coaching if str(c.get("mode") or "live_paper") != "replay_campaign"][-30:]))
            return {
                "ok": True,
                "agent_id": seat["agent_id"],
                "items": hw["items"],
                "summary": hw["summary"],
                "top_gems": soul.get("top_gems") or [],
                "top_mistakes": soul.get("top_mistakes") or [],
                "fish_count": int(soul.get("fish_count") or 0),
                "woodfish_count": int(soul.get("woodfish_count") or 0),
                "coaching": coaching,
            }
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/coach")
    def post_coach(agent_id: str, body: CoachBody) -> dict[str, Any]:
        try:
            return store.apply_coach_action(agent_id, action=body.action, text=body.text, ts_code=body.ts_code, ref_event_ts=body.ref_event_ts, count=body.count)
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/lifeline")
    def post_lifeline(agent_id: str, body: LifelineBody) -> dict[str, Any]:
        try:
            ruid = str(body.replay_uid or "").strip()
            td, tm = str(body.trade_date or "").strip(), str(body.sim_time or "").strip()
            if ruid and (not td or not tm):
                from app.core import paths as _paths  # noqa: PLC0415
                sdir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
                st_doc = _STORE.read_json_safe(sdir / "universes" / ruid / "state.json", None)
                if isinstance(st_doc, dict):
                    td = td or str(st_doc.get("trade_date") or "")
                    tm = tm or str(st_doc.get("sim_time") or "")
            return store.use_lifeline(
                agent_id,
                lifeline_type=body.lifeline_type,
                message=body.message,
                ts_code=body.ts_code,
                replay_uid=ruid,
                trade_date=td,
                sim_time=tm,
            )
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/seats/{agent_id}/campaigns")
    def get_campaigns(agent_id: str) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            names = _ALPHA.load_stock_names(ctx)
            ov = _CAMP.build_replay_overview(store, ctx, seat, sim_base_dir=sim_base_dir, stock_names=names)
            return {"ok": True, "agent_id": seat["agent_id"], **ov}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/campaign_prompt")
    def post_campaign_prompt(agent_id: str, body: CampaignPromptBody) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            if not body.preset_id and not body.start_date:
                raise ValueError("请选择预设战役或指定历史起始交易日")
            ticket_info = _SPEC.create_launch_ticket(store, seat, body.model_dump())
            prompt = _CAMP.render_campaign_exam_prompt(
                seat,
                preset_id=body.preset_id,
                start_date=body.start_date,
                campaign_days=body.campaign_days,
                initial_cash=body.initial_cash,
                blind_mode=body.blind_mode,
                title=body.title,
                mcp_port=mcp_port,
            )
            notified = False
            if body.notify_inbox:
                mode_cn = "盲测" if body.blind_mode else "明牌"
                summary = f"全景模拟战役开考：{body.title or body.preset_id or body.start_date}（{mode_cn}，{body.campaign_days}日）"
                store.dispatch_campaign_notice(seat["agent_id"], summary, prompt)
                notified = True
            wake_info = (
                _COMP.enqueue_campaign_wake(
                    store, seat, exam_prompt=prompt,
                    title=body.title or body.preset_id or body.start_date or "全景模拟战役",
                    blind_mode=body.blind_mode, campaign_days=body.campaign_days,
                )
                if body.auto_wake else {"auto_wake": False, "wake_status": "MANUAL_COPY", "wake_label": "📋 手动复制开考指令", "req_id": ""}
            )
            return {
                "ok": True,
                "agent_id": seat["agent_id"],
                "exam_prompt": prompt,
                "notified_inbox": notified,
                **ticket_info,
                **wake_info,
            }
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/campaigns/{replay_uid}/archive")
    def archive_campaign(agent_id: str, replay_uid: str) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            return store.archive_replay_campaign(seat["agent_id"], replay_uid)
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/seats/{agent_id}/performance")
    def get_performance(agent_id: str) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            names = _ALPHA.load_stock_names(ctx)
            data = _PERF.build_performance_dashboard(store=store, ctx=ctx, seat=seat, sim_base_dir=sim_base_dir, stock_names=names)
            return {"ok": True, "agent_id": seat["agent_id"], **data}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/seats/{agent_id}/discipline")
    def get_discipline(agent_id: str) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            names = _ALPHA.load_stock_names(ctx)
            audit = _DISC.build_discipline_audit(ctx, store, seat, sim_base_dir=sim_base_dir, stock_names=names)
            return {"ok": True, "agent_id": seat["agent_id"], **audit}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/seats/{agent_id}/spectate/poll")
    def get_spectate_poll(
        agent_id: str,
        since_seq: int = Query(default=0),
        ticket_id: str = Query(default=""),
        replay_uid: str = Query(default=""),
        heartbeat: bool = Query(default=True),
    ) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            names = _ALPHA.load_stock_names(ctx)
            return _SPEC.poll_spectate(
                store, seat, since_seq=since_seq, ticket_id=ticket_id,
                replay_uid=replay_uid, heartbeat=bool(heartbeat),
                sim_base_dir=sim_base_dir, stock_names=names,
            )
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/spectate/control")
    def post_spectate_control(agent_id: str, body: SpectateControlBody) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            ctrl = _SPEC.update_control(
                store, seat["agent_id"],
                spectate_active=body.spectate_active,
                paused=body.paused,
                pace=body.pace,
                clear_ticket=body.clear_ticket,
            )
            return {"ok": True, "agent_id": seat["agent_id"], "control": ctrl}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/derby")
    def get_derby(
        scope: str = Query(default="live"),
        window_key: str = Query(default=""),
    ) -> dict[str, Any]:
        try:
            names = _ALPHA.load_stock_names(ctx)
            data = _DERBY.build_derby_dashboard(
                ctx, store, scope=scope, window_key=window_key,
                sim_base_dir=sim_base_dir, stock_names=names,
            )
            return {"ok": True, **data}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/derby/campaign_prompts")
    def post_derby_campaign_prompts(body: BatchCampaignPromptBody) -> dict[str, Any]:
        try:
            data = _DERBY.build_batch_campaign_prompts(store, body.model_dump(), mcp_port=mcp_port)
            return {"ok": True, **data}
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/kline_marks")
    def get_kline_marks(
        code: str = Query(default=""),
        replay_uid: str = Query(default=""),
        as_of_date: str = Query(default=""),
        as_of_time: str = Query(default=""),
    ) -> dict[str, Any]:
        try:
            names = _ALPHA.load_stock_names(ctx)
            return _KMARKS.build_kline_marks(
                ctx, store, code=code, replay_uid=replay_uid,
                as_of_date=as_of_date, as_of_time=as_of_time,
                sim_base_dir=sim_base_dir, stock_names=names,
            )
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/companion/state")
    def get_companion_state(agent_id: str = Query(default=""), code: str = Query(default="")) -> dict[str, Any]:
        try:
            return _COMP.build_companion_state(ctx, store, agent_id=agent_id, current_code=code, sim_base_dir=sim_base_dir)
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/companion/state")
    def post_companion_toggle(body: CompanionToggleBody) -> dict[str, Any]:
        try:
            return _COMP.set_arena_enabled(store, bool(body.enabled))
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.get("/enabled")
    def get_arena_enabled() -> dict[str, Any]:
        return {"ok": True, "arena_enabled": _COMP.is_arena_enabled(store)}

    @router.post("/enabled")
    def post_arena_enabled(body: CompanionToggleBody) -> dict[str, Any]:
        try:
            return _COMP.set_arena_enabled(store, bool(body.enabled))
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/companion/ask")
    def post_companion_ask(agent_id: str, body: CompanionAskBody) -> dict[str, Any]:
        try:
            return _COMP.enqueue_companion_ask(store, agent_id, ts_code=body.ts_code, stock_name=body.stock_name, prompt_kind=body.prompt_kind, message=body.message, ctx=ctx)
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/desktop")
    def post_seat_desktop(agent_id: str, body: CompanionToggleBody) -> dict[str, Any]:
        try:
            return _COMP.set_seat_desktop_enabled(store, agent_id, bool(body.enabled))
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    _SKINS.register_skin_pack_routes(router, store)
    _INV.register_invite_routes(router, store, sim_base_dir=sim_base_dir)
    _CDET.register_campaign_detail_routes(router, ctx, store, sim_base_dir=sim_base_dir)
    _EVO.register_evolution_routes(router, ctx, store, sim_base_dir=sim_base_dir)
    return router
