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


class CreateSeatBody(BaseModel):
    agent_id: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=48)
    style_profile: str = Field(default="balanced")
    ap_daily_budget: int = Field(default=8, ge=1, le=30)
    wake_transport: str = Field(default="inbox_only")


class TokenActionBody(BaseModel):
    rotate: bool = Field(default=True)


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


class CampaignPromptBody(BaseModel):
    preset_id: str = Field(default="")
    start_date: str = Field(default="")
    campaign_days: int = Field(default=5, ge=1, le=30)
    initial_cash: float = Field(default=100000.0, gt=0)
    blind_mode: bool = Field(default=False)
    title: str = Field(default="", max_length=80)
    notify_inbox: bool = Field(default=False)


def register(ctx: Any, *, sim_base_dir: Optional[Path] = None) -> APIRouter:
    router = APIRouter()
    cfg = getattr(ctx, "config", None) or {}
    mcp_port = int(cfg.get("mcp_port") or 8819)
    store = _STORE.ArenaPluginStore(ctx=ctx, mcp_port=mcp_port)

    def _handle_err(exc: Exception) -> None:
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
            }

        names = _ALPHA.load_stock_names(ctx)
        events = store.read_events(active_id, limit=120)
        wake_rules = store.load_wake_rules(active_id)
        wake_inbox = store.read_wake_inbox(active_id, limit=20)
        soul = store.load_soul_capsule(active_id)
        account = _ALPHA.read_sim_account(seat["sim_uid"], sim_base_dir=sim_base_dir)
        hw = _ALPHA.build_pick_alpha_homework(ctx, events, names)
        funnel = _ALPHA.build_scout_funnel(events, wake_inbox, names)
        mood = _ALPHA.derive_pet_mood(seat, soul, account, hw["summary"])
        unread_cnt = sum(1 for w in wake_inbox if not w.get("read"))
        camp_ov = _CAMP.build_replay_overview(store, ctx, seat, sim_base_dir=sim_base_dir, stock_names=names)
        act_c = camp_ov.get("active")
        active_replay_brief = (
            {k: act_c.get(k) for k in ("replay_uid", "name", "blind_mode", "day_index", "campaign_days", "trade_date", "sim_time", "phase_label", "equity", "return_pct")}
            if isinstance(act_c, dict) else None
        )

        return {
            "ok": True,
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
            "discipline_summary": _DISC.build_discipline_audit(ctx, store, seat, sim_base_dir=sim_base_dir, stock_names=names, events=events)["summary"],
        }

    @router.post("/seats")
    def create_seat(body: CreateSeatBody) -> dict[str, Any]:
        try:
            seat, raw_tok, invite_prompt = store.create_seat(
                body.agent_id,
                body.name,
                style_profile=body.style_profile,
                ap_daily_budget=body.ap_daily_budget,
                wake_transport=body.wake_transport,
            )
            return {"ok": True, "seat": seat, "token": raw_tok, "invite_prompt": invite_prompt}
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
            coaching = list(reversed(store.read_coaching(seat["agent_id"], limit=30)))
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
            return store.apply_coach_action(
                agent_id,
                action=body.action,
                text=body.text,
                ts_code=body.ts_code,
                ref_event_ts=body.ref_event_ts,
                count=body.count,
            )
        except Exception as exc:  # noqa: BLE001
            _handle_err(exc)
            raise

    @router.post("/seats/{agent_id}/lifeline")
    def post_lifeline(agent_id: str, body: LifelineBody) -> dict[str, Any]:
        try:
            return store.use_lifeline(
                agent_id,
                lifeline_type=body.lifeline_type,
                message=body.message,
                ts_code=body.ts_code,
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
            return {"ok": True, "agent_id": seat["agent_id"], "exam_prompt": prompt, "notified_inbox": notified}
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

    return router
