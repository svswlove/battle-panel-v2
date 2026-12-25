# -*- coding: utf-8 -*-
"""app/plugins/sim/backend.py · 模拟道场插件完整 HTTP 路由表（`/api/p/sim/*`）。"""
from __future__ import annotations

import contextlib
import copy
import uuid
from typing import Any, Callable, Iterator, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field, create_model

from app.plugins.sim import analytics as _analytics, dojo as _dojo, matching as _matching, paper_bridge as _paper_bridge, replay as _replay
from app.plugins.sim._helpers import DEFAULT_INITIAL_CASH, append_equity_point, date8_to_iso, find_cond, make_pending_rec, make_price_series_fn, norm_date8, now_str, open_conds, promote_queued_t1_conds, resolve_order_qty_core, today8
from app.plugins.sim.market_data import SimMarketData, build_instant_exec_bar
from app.plugins.sim.matching import audit_discipline, build_spot_bar_from_pack, calc_fees, can_cancel_order, compute_available_qty, compute_equity, ensure_live_date_rolled, execute_order, is_trading_session, live_can_cancel_status, live_session_status, match_order, normalize_ts_code, round_price, sync_frozen_fields, sync_position_fields, universe_lock
from app.plugins.sim.replay_calendar import ReplayCalendarError, ReplayFinishedError, is_replay_finished, make_replay_day_checker
from app.plugins.sim.store import SimStore, default_universe_state

__all__ = ["register"]

# ------------------------------------------------------------ Pydantic 请求模型

_OptF = Optional[float]
_OptI = Optional[int]
_OptS = Optional[str]
_OptD = Optional[dict[str, Any]]
_OptAlloc = Optional[dict[str, float]]

CreateUniverseBody = create_model("CreateUniverseBody", name=(str, ...), mode=(str, "live_paper"), uid=(_OptS, None), initial_cash=(float, DEFAULT_INITIAL_CASH), trade_date=(str, ""), sim_time=(str, "09:30:00"), config=(_OptD, None), meta=(_OptD, None), set_active=(bool, True))
ResetUniverseBody = create_model("ResetUniverseBody", initial_cash=(_OptF, None))
PassBody = create_model("PassBody", ts_code=(str, ""), logic_tag=(str, "空仓观望"), mood_tag=(str, "冷静"), note=(str, ""))
ImportLegacyBody = create_model("ImportLegacyBody", uid=(_OptS, None), create_new=(bool, False))
DojoCheckpointBody = create_model("DojoCheckpointBody", label=(str, ""))
DojoRestoreBody = create_model("DojoRestoreBody", checkpoint_id=(_OptS, None))
DojoStepBody = create_model("DojoStepBody", step=(str, "1d"), minutes=(_OptI, None), target_time=(_OptS, None), pass_action=(bool, False), allocations=(_OptAlloc, None))
DojoRevealBody = create_model("DojoRevealBody", allocations=(_OptAlloc, None))
ReplayStartBody = create_model("ReplayStartBody", start_date=(str, ...), campaign_days=(int, 5), initial_cash=(float, DEFAULT_INITIAL_CASH), name=(_OptS, None), preset_id=(_OptS, None), watchlist=(Optional[list[str]], None), set_active=(bool, True), uid=(_OptS, None), meta=(_OptD, None), strict_date=(bool, False))
ReplaySessionBody = create_model("ReplaySessionBody", session_id=(_OptS, None))
ReplayStopBody = create_model("ReplayStopBody", __base__=ReplaySessionBody, set_active=(bool, True))
ReplayStepBody = create_model("ReplayStepBody", __base__=ReplaySessionBody, minutes=(_OptI, None), delta_min=(_OptI, None), target_time=(_OptS, None), step=(_OptS, None), ignore_breakpoints=(bool, False), fast=(bool, False), auto_pause=(Optional[bool | str], None), news_popup_mode=(_OptS, None), news_auto_pause=(Optional[str | bool], None))
ReplayJumpAnomalyBody = create_model("ReplayJumpAnomalyBody", __base__=ReplaySessionBody, amp_pct=(float, 1.5), vol_mult=(float, 3.0))
ReplayPremarketNoteBody = create_model("ReplayPremarketNoteBody", __base__=ReplaySessionBody, lines=(Optional[list[str]], None), note=(_OptS, None), content=(Optional[Any], None))
ReplayWatchlistBody = create_model("ReplayWatchlistBody", __base__=ReplaySessionBody, action=(str, "add"), ts_code=(_OptS, None), code=(_OptS, None), codes=(Optional[list[str]], None))

_OrderBase = create_model("_OrderBase", side=(str, "BUY"), qty=(_OptI, None), position_pct=(_OptF, None), price=(_OptF, None), stop_loss_1r=(_OptF, None), logic_tag=(str, ""), playbook_id=(str, ""), mood_tag=(str, ""), note=(str, ""), in_plan=(bool, False), force_override=(bool, False), override_reason=(str, ""))
OrderBody = create_model("OrderBody", __base__=_OrderBase, ts_code=(str, ""), code=(str, ""), name=(str, ""), limit_price=(_OptF, None), order_type=(str, "limit"), quote=(_OptD, None), allow_duplicate=(bool, False))
DojoOrderBody = create_model("DojoOrderBody", __base__=_OrderBase, order_type=(str, "market"), candidate_id=(_OptS, None), weight=(_OptF, None), arena_agent_id=(_OptS, None))
DojoCondOrderBody = create_model("DojoCondOrderBody", type=(str, "stop_loss"), side=(_OptS, None), qty=(int, 0), trigger_price=(_OptF, None), trail_pct=(_OptF, None), pct=(_OptF, None), note=(str, ""))
CondOrderBody = create_model("CondOrderBody", __base__=DojoCondOrderBody, ts_code=(str, ""), code=(str, ""), name=(str, ""), order_type=(str, "market"), limit_price=(_OptF, None), valid_until=(_OptS, None), sync_stop_loss_1r=(bool, False), only_sync_stop_1r=(bool, False))
DojoStartBody = create_model("DojoStartBody", scenario=(str, "random_blind"), blind=(Optional[bool], None), mode=(_OptS, None), train_view=(_OptS, None), ts_code=(_OptS, None), code=(_OptS, None), start_date=(_OptS, None), start_time=(_OptS, None), filter_flat=(bool, False), base_pos_pct=(float, 0.0), initial_cash=(float, DEFAULT_INITIAL_CASH), mistake_id=(_OptS, None), seed=(_OptI, None), target_days=(_OptI, None), meta=(_OptD, None))
MistakeCreateBody = create_model("MistakeCreateBody", source_uid=(str, ""), source_mode=(str, ""), ts_code=(str, ...), name=(str, ""), entry_date=(str, ""), exit_date=(str, ""), pnl_pct=(float, 0.0), r_multiple=(_OptF, None), mistake_tags=(list[str], Field(default_factory=list)), note=(str, ""))

# ------------------------------------------------------------ 行情解析与通用辅助

def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except ReplayFinishedError as exc:
        raise HTTPException(status_code=409, detail=exc.detail_dict) from None
    except ReplayCalendarError as exc:
        raise HTTPException(status_code=400, detail=exc.detail_dict) from None
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

def _guard_not_finished(st: dict[str, Any]) -> None:
    if is_replay_finished(st):
        raise HTTPException(status_code=409, detail=ReplayFinishedError(str(st.get("uid") or "")).detail_dict)

def _require_universe(store: SimStore, uid: str, *, label: str = "宇宙") -> dict[str, Any]:
    if (st := store.get_universe(uid)) is None:
        raise HTTPException(status_code=404, detail=f"{label}不存在: {uid}")
    return st

def _require_ts(raw_a: str, raw_b: str = "") -> str:
    if not (ts := normalize_ts_code(raw_a or raw_b)):
        raise HTTPException(status_code=400, detail="缺少合法证券代码 ts_code")
    return ts

def _session_ctx(st: dict[str, Any], ctx: Any, md: SimMarketData | None = None) -> tuple[bool, str, str, bool, bool, str]:
    mode = str(st.get("mode") or "live_paper")
    is_live, cur_bj = (mode == "live_paper"), _matching.now_beijing()
    d8 = cur_bj.strftime("%Y%m%d") if is_live else str(st.get("trade_date") or today8())
    hms = cur_bj.strftime("%H:%M:%S") if is_live else str(st.get("sim_time") or "15:00:00")
    enforce = mode in ("live_paper", "tm_campaign")
    in_sess, msg = live_session_status(ctx, now=cur_bj) if is_live else (is_trading_session(hms, d8, trading_day_checker=make_replay_day_checker(md) if md is not None else None) if mode == "tm_campaign" else (True, "dojo"))
    return is_live, d8, hms, enforce, in_sess, msg

def _resolve_order_market(ctx: Any, md: SimMarketData, state: dict[str, Any], ts_code: str, explicit_quote: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, dict[str, Any] | None, float | None, dict[str, Any]]:
    mode = str(state.get("mode") or "live_paper")
    if mode != "live_paper":
        d8, hms, sid = str(state.get("trade_date") or today8()), str(state.get("sim_time") or "15:00:00"), str(state.get("uid") or "default")
        pack = md.get_bars_with_intraday_synthesis(ts_code, d8, hms, limit=5, adjust="qfq_at_asof", session_id=sid)
        pc, nm = pack.get("prev_close"), pack.get("name") or md.get_stock_name(ts_code) or ts_code
        bar = build_spot_bar_from_pack(pack, hms, prev_close=pc, ts_code=ts_code, name=nm) if mode == "tm_campaign" else build_instant_exec_bar(pack, hms)
        return None, bar, pc, {"ts_code": ts_code, "name": nm, "last": pack.get("last_price"), "prev_close": pc, "limit_up": pack.get("limit_up"), "limit_down": pack.get("limit_down"), "source": "sim:market_data"}
    raw_q: dict[str, Any] = {}
    if isinstance(explicit_quote, dict) and explicit_quote.get("last"):
        raw_q = dict(explicit_quote)
    elif (quotes_mod := getattr(ctx, "quotes", None)) is not None and hasattr(quotes_mod, "order_quote"):
        with contextlib.suppress(Exception):
            if isinstance(got := quotes_mod.order_quote(ts_code), dict) and got.get("last"):
                raw_q = got
    nm = md.get_stock_name(ts_code) or ts_code
    if raw_q and raw_q.get("last"):
        q5 = _paper_bridge.SimPaperServiceAdapter._normalize_quote5(raw_q)  # noqa: SLF001
        return q5, None, q5.get("prev_close"), {"ts_code": ts_code, "name": nm, "last": q5["last"], "prev_close": q5.get("prev_close"), "limit_up": raw_q.get("limit_up"), "limit_down": raw_q.get("limit_down"), "fresh": q5.get("fresh", True), "source": str(raw_q.get("source") or raw_q.get("src") or "ctx.quotes")}
    if bars := md.get_daily_bars(ts_code, today8(), limit=2, adjust="qfq_at_asof"):
        pc = float(bars[-2].get("close") or bars[-2].get("raw_close") or 0.0) if len(bars) >= 2 else float(bars[-1].get("open") or bars[-1].get("raw_open") or 0.0)
        last_px = float(bars[-1].get("close") or bars[-1].get("raw_close") or 0.0)
        return {"last": last_px, "prev_close": pc, "ask1_p": last_px, "ask1_v": 0.0, "bid1_p": last_px, "bid1_v": 0.0, "fresh": False}, None, pc, {"ts_code": ts_code, "name": nm, "last": last_px, "prev_close": pc, "fresh": False, "source": "local_daily_fallback"}
    return None, None, None, {"ts_code": ts_code, "name": nm, "last": None, "source": "unavailable"}

def _prepare_order_ctx(ctx: Any, md: SimMarketData, st: dict[str, Any], body: OrderBody, *, with_oid: bool = False) -> tuple[Any, ...]:
    ts, side = _require_ts(body.ts_code, body.code), str(body.side or "BUY").upper()
    if body.position_pct is not None and (float(body.position_pct) <= 0.0 or float(body.position_pct) > 1.0):
        raise HTTPException(status_code=400, detail="invalid_position_pct: position_pct 必须为 (0, 1] 小数比例（如 20% 仓位请传 0.2，勿传 20）")
    is_live, d8, hms, enforce_sess, in_sess, sess_msg = _session_ctx(st, ctx, md)
    eff_otype, eff_px = str(body.order_type or "limit").lower(), (body.price if body.price is not None else body.limit_price)
    q5, bar, pc, qsum = _resolve_order_market(ctx, md, st, ts, explicit_quote=body.quote)
    ref_px = eff_px if eff_px is not None else qsum.get("last")
    qty = resolve_order_qty_core(st, ts, side, body.qty, body.position_pct, float(ref_px) if ref_px else None, lambda: compute_available_qty((st.get("positions") or {}).get(ts), str(st.get("trade_date") or today8()), ts, state=st))
    oid, ts_str = (f"ord_{d8}_{uuid.uuid4().hex[:8]}" if with_oid else ""), f"{date8_to_iso(d8)} {hms}"
    order_req: dict[str, Any] = {
        **({"order_id": oid, "ts": ts_str} if with_oid else {}),
        "ts_code": ts, "name": body.name or qsum.get("name") or ts, "side": side, "qty": qty,
        "order_type": eff_otype, "price": eff_px, "trade_date": d8, "stop_loss_1r": body.stop_loss_1r,
        "logic_tag": body.logic_tag, "mood_tag": body.mood_tag, "in_plan": body.in_plan,
        **({"playbook_id": str(body.playbook_id).strip()} if getattr(body, "playbook_id", "") else {}),
    }
    env_snap = md.build_env_snapshot(d8, hms, is_live=is_live, focus_ts_code=ts)
    disc = audit_discipline(order_req, st, env_snap, quote_or_bar={**(q5 or bar or {}), **({"prev_close": pc} if pc is not None else {})})
    return ts, side, eff_otype, eff_px, is_live, d8, hms, enforce_sess, in_sess, sess_msg, q5, bar, pc, qsum, qty, oid, ts_str, order_req, env_snap, disc

def _build_universe_detail(ctx: Any, store: SimStore, md: SimMarketData, state: dict[str, Any]) -> dict[str, Any]:
    uid, is_live = str(state["uid"]), str(state.get("mode") or "live_paper") == "live_paper"
    d8, hms = (today8() if is_live else str(state.get("trade_date") or today8())), (now_str()[11:19] if is_live else str(state.get("sim_time") or "15:00:00"))
    marks, positions_list = {}, []
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict) or (qty := int(pos.get("qty") or 0)) <= 0:
            continue
        qsum = _resolve_order_market(ctx, md, state, code)[3]
        px = float(qsum["last"]) if (qsum.get("last") is not None and float(qsum["last"]) > 0) else float(pos.get("last_price") or pos.get("avg_cost") or 0.0)
        if px > 0:
            marks[code] = px
        avail, frozen, cost = compute_available_qty(pos, d8, code, state=state), max(0, int(pos.get("frozen_qty") or 0)), float(pos.get("avg_cost") or 0.0)
        positions_list.append({"ts_code": code, "name": pos.get("name") or md.get_stock_name(code) or code, "qty": qty, "available_qty": avail, "t1_locked_qty": max(0, qty - avail - frozen), "frozen_qty": frozen, "avg_cost": round(cost, 4), "last_price": round(px, 4), "market_value": round(qty * px, 2), "pnl": round((px - cost) * qty, 2), "pnl_pct": round((px / cost - 1.0) * 100.0, 2) if cost > 0 else 0.0, "stop_loss_1r": pos.get("stop_loss_1r")})
    execs, decs = store.load_executions(uid), store.load_decisions(uid)
    ps_u = make_price_series_fn(md) if is_live else make_price_series_fn(md, session_id=uid, as_of_date=d8, as_of_time=hms)
    rts = _analytics.build_round_trips(execs, decs, price_series_fn=ps_u, max_date=None if is_live else norm_date8(d8), max_time=None if is_live else hms)
    state_view = copy.deepcopy(state)
    for code, px in marks.items():
        if code in (state_view.get("positions") or {}):
            sync_position_fields(state_view["positions"][code], d8, mark_price=px, state=state_view)
    return {"ok": True, "universe": state_view, "positions_list": positions_list, "summary": _analytics.compute_summary(state_view, execs, decs, rts), "executions": execs[-100:], "decisions": decs[-100:], "round_trips": rts, "env_snapshot": md.build_env_snapshot(d8, hms, is_live=is_live)}

# ------------------------------------------------------------ FastAPI 插件入口

def register(ctx: Any) -> APIRouter:
    store, md = SimStore(ctx=ctx), SimMarketData(ctx=ctx)
    _replay.register_sim_hooks(ctx, store, md)
    _paper_bridge.register_paper_bridge(ctx, store, md)
    router = APIRouter()

    @contextlib.contextmanager
    def _locked_st(uid: str) -> Iterator[dict[str, Any]]:
        with universe_lock(uid):
            _replay.sync_fast_state_to_disk(store, uid)
            yield _require_universe(store, uid)

    def _save_and_sync(st: dict[str, Any], uid: str, *, backup: bool = False, mirror: bool = True) -> dict[str, Any]:
        saved = store.save_universe(st, backup=backup)
        _replay.invalidate_fast_state(uid)
        if mirror and saved["mode"] in ("live_paper", "tm_campaign"):
            _paper_bridge.sync_paper_account_mirror(store, saved)
        return saved

    def _refresh_live_st(uid: str, *, throttle_s: float = 1.5) -> dict[str, Any]:
        adp = _paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=uid, is_replay_mode=False)
        with universe_lock(uid):
            adp._prepare_state(sync_fast=False, roll_live=True)  # noqa: SLF001
        adp.maybe_drive_pending(throttle_s=throttle_s)
        return _require_universe(store, uid)

    @router.get("/bootstrap")
    def bootstrap() -> dict[str, Any]:
        live_st, replay_sess, idx = _paper_bridge.ensure_live_universe(store), _replay.get_active_replay(store, md), store.get_index()
        return {"ok": True, "active_live": live_st, "active_live_id": idx.get("active_live_id"), "active_replay": replay_sess, "active_replay_id": idx.get("active_replay_id"), "universes": store.list_universes(), "live_env": md.build_env_snapshot(today8(), now_str()[11:19], is_live=True), "data_windows": md.detect_data_windows(), "mistake_count": len(store.list_mistakes()), "takeover_paper": _paper_bridge.is_live_paper_takeover_enabled()}

    @router.get("/universes")
    def list_universes(mode: _OptS = Query(default=None), include_archived: bool = Query(default=False)) -> dict[str, Any]:
        idx = store.get_index()
        return {"ok": True, "universes": store.list_universes(mode=mode, include_archived=include_archived), "active_live_id": idx.get("active_live_id"), "active_replay_id": idx.get("active_replay_id")}

    @router.post("/universes")
    def create_universe(body: CreateUniverseBody) -> dict[str, Any]:  # type: ignore[valid-type]
        st = _call(store.create_universe, name=body.name, mode=body.mode, uid=body.uid, initial_cash=body.initial_cash, trade_date=body.trade_date, sim_time=body.sim_time, config=body.config, meta=body.meta, set_active=body.set_active)
        if st["mode"] in ("live_paper", "tm_campaign"):
            _paper_bridge.sync_paper_account_mirror(store, st)
        return {"ok": True, "universe": st}

    @router.get("/universe/{uid}")
    def get_universe_detail(uid: str) -> dict[str, Any]:
        st = _require_universe(store, uid)
        if st.get("mode") == "live_paper":
            st = _refresh_live_st(uid, throttle_s=1.0)
        return _build_universe_detail(ctx, store, md, st)

    @router.post("/universe/{uid}/reset")
    def reset_universe(uid: str, body: Optional[ResetUniverseBody] = None) -> dict[str, Any]:  # type: ignore[valid-type]
        with _locked_st(uid) as st:
            _guard_not_finished(st)
            init_cash = float(body.initial_cash) if (body and body.initial_cash) else float(st.get("initial_cash") or DEFAULT_INITIAL_CASH)
            is_live = st["mode"] == "live_paper"
            fresh = default_universe_state(uid=st["uid"], name=st["name"], mode=st["mode"], initial_cash=init_cash, trade_date=today8() if is_live else str(st.get("trade_date") or today8()), sim_time=now_str()[11:19] if is_live else str(st.get("sim_time") or "09:30:00"), config=st.get("config"), meta=st.get("meta"))
            return {"ok": True, "universe": _save_and_sync(fresh, uid, backup=True)}

    def _delete_universe_impl(uid: str) -> dict[str, Any]:
        with _locked_st(uid) as st:
            if st.get("mode") == "tm_campaign" and store.get_index().get("active_replay_id") == uid:
                raise HTTPException(status_code=400, detail="请先退出当前正在运行的时光机战役后再删除该实验舱")
            ok = store.delete_universe(uid)
            _replay.invalidate_fast_state(uid)
            return {"ok": bool(ok), "uid": uid, "archived": True}

    @router.delete("/universe/{uid}")
    def delete_universe(uid: str) -> dict[str, Any]: return _delete_universe_impl(uid)

    @router.post("/universe/{uid}/delete")
    def delete_universe_post(uid: str) -> dict[str, Any]: return _delete_universe_impl(uid)

    @router.post("/universe/{uid}/order/preview")
    def preview_order(uid: str, body: OrderBody) -> dict[str, Any]:
        st = _require_universe(store, uid)
        ts, side, _, _, _, d8, hms, enforce_sess, in_sess, sess_msg, q5, bar, pc, qsum, qty, _, _, order_req, env_snap, disc = _prepare_order_ctx(ctx, md, st, body)
        match_preview = match_order(order_req, state=st, quote5=q5, bar=bar, prev_close=pc, as_of_time=hms, as_of_date=d8, enforce_session=enforce_sess, session_ok=in_sess if enforce_sess else None, session_reason=sess_msg)
        est_px = float(match_preview.get("filled_price") or order_req["price"] or qsum.get("last") or 0.0)
        est_amt = round(qty * est_px, 2) if qty > 0 and est_px > 0 else 0.0
        risk_1r_pct = round((est_px - float(body.stop_loss_1r)) / est_px * 100.0, 2) if (body.stop_loss_1r and est_px > 0 and body.stop_loss_1r < est_px) else None
        eq_info = compute_equity(st)
        proj_pos = round((eq_info["market_value"] + (est_amt if side == "BUY" else -est_amt)) / max(eq_info["equity"], 1.0) * 100.0, 2)
        return {"ok": True, "discipline": disc, "requires_cooldown": bool(disc["requires_cooldown"]), "quote": qsum, "env_gate": env_snap.get("gate_status"), "position_cap_pct": env_snap.get("position_cap_pct"), "preview": {"ts_code": ts, "name": order_req["name"], "side": side, "qty": qty, "est_price": round_price(est_px, ts) if est_px > 0 else None, "est_amount": est_amt, "est_fees": calc_fees(side, est_amt, ts, st.get("config")), "risk_1r_pct": risk_1r_pct, "projected_position_pct": max(0.0, proj_pos), "match": match_preview}}

    @router.post("/universe/{uid}/order")
    def place_universe_order(uid: str, body: OrderBody) -> dict[str, Any]:
        if _require_universe(store, uid).get("mode") == "live_paper":
            _refresh_live_st(uid, throttle_s=0.0)
        with _locked_st(uid) as st:
            _guard_not_finished(st)
            ts, side = _require_ts(body.ts_code, body.code), str(body.side or "BUY").upper()
            is_live, d8, hms, *_ = _session_ctx(st, ctx, md)
            if is_live and ensure_live_date_rolled(st, d8, hms) is not None:
                st = store.save_universe(st)
                _paper_bridge.sync_paper_account_mirror(store, st)
            eff_otype, eff_px = str(body.order_type or "limit").lower(), (body.price if body.price is not None else body.limit_price)
            if not body.allow_duplicate and _paper_bridge.has_duplicate_active_order(st, ts, side, eff_otype, eff_px):
                raise HTTPException(status_code=409, detail=f"duplicate_active_order: 已存在相同标的({ts})、方向({side})与委托价({eff_px})的活跃挂单")
            ts, side, eff_otype, eff_px, is_live, d8, hms, enforce_sess, in_sess, sess_msg, q5, bar, pc, qsum, qty, oid, ts_str, order_req, env_snap, disc = _prepare_order_ctx(ctx, md, st, body, with_oid=True)
            if disc["requires_cooldown"] and not body.force_override:
                return {"ok": False, "needs_confirm": True, "discipline": disc, "message": "触发交易纪律红线，请冷静 3 秒确认后再强制下单"}
            order_req["discipline_flags"] = list(disc["flag_codes"])
            execution, match_res = execute_order(st, order_req, quote5=q5, bar=bar, prev_close=pc, as_of_time=hms, as_of_date=d8, enforce_session=enforce_sess, session_ok=in_sess if enforce_sess else None, session_reason=sess_msg)
            status = str(match_res.get("status") or "REJECTED")
            dec_rec = store.append_decision(uid, {"order_id": oid, "ts": ts_str, "trade_date": d8, "action": side, "ts_code": ts, "logic_tag": body.logic_tag, "mood_tag": body.mood_tag, "stop_loss_1r": body.stop_loss_1r, "note": body.override_reason or body.note, "discipline_flags": list(disc["flag_codes"]), "env_snapshot": {"regime": env_snap.get("regime"), "sentiment": env_snap.get("sentiment"), "gate_status": env_snap.get("gate_status")}, **({"playbook_id": str(body.playbook_id).strip()} if getattr(body, "playbook_id", "") else {})})
            pending_rec = None
            if execution is not None:
                store.append_execution(uid, execution)
            if (execution is not None and status == "PARTIAL" and eff_otype == "limit" and int(match_res.get("remaining_qty") or 0) > 0) or (execution is None and status == "PENDING"):
                pending_rec = make_pending_rec(oid, ts, order_req["name"], side, qty, float(eff_px or (execution["price"] if execution else qsum.get("last") or 0.0)), eff_otype, d8, ts_str, status="PARTIAL" if execution else "REPORTED", filled_qty=int(execution["qty"]) if execution else 0, filled_price=float(execution["price"]) if execution else None, logic_tag=body.logic_tag, stop_loss_1r=body.stop_loss_1r, note=body.note, playbook_id=str(body.playbook_id).strip() or None)
                st.setdefault("pending_orders", []).append(pending_rec)
                sync_frozen_fields(st)
            append_equity_point(st, d8, hms, compute_equity(st))
            st = _save_and_sync(st, uid)
            if is_live:
                _paper_bridge._ensure_feed_codes(ctx, [ts])  # noqa: SLF001
            return {"ok": status in ("FILLED", "PARTIAL", "PENDING"), "needs_confirm": False, "status": status, "match": match_res, "execution": execution, "order": pending_rec or execution, "decision": dec_rec, "discipline": disc, "universe": st}

    @router.post("/universe/{uid}/order/{order_id}/cancel")
    def cancel_universe_order(uid: str, order_id: str) -> dict[str, Any]:
        with _locked_st(uid) as st:
            _guard_not_finished(st)
            pend = list(st.get("pending_orders") or [])
            if (idx := next((i for i, o in enumerate(pend) if isinstance(o, dict) and str(o.get("order_id") or "") == order_id), None)) is None:
                raise HTTPException(status_code=404, detail=f"挂单不存在或已终态: {order_id}")
            if (mode_str := str(st.get("mode") or "live_paper")) in ("live_paper", "tm_campaign"):
                t_code = str(pend[idx].get("ts_code") or "")
                ok_c, c_reason = live_can_cancel_status(ctx, ts_code=t_code) if mode_str == "live_paper" else can_cancel_order(str(st.get("sim_time") or "15:00:00"), str(st.get("trade_date") or today8()), ts_code=t_code, trading_day_checker=make_replay_day_checker(md))
                if not ok_c:
                    raise HTTPException(status_code=409, detail=f"cancel_locked: {c_reason or '集合竞价不可撤期（09:20–09:25 / 14:57–15:00），禁止撤单'}")
            removed = pend.pop(idx)
            st["pending_orders"] = pend
            sync_frozen_fields(st)
            st = _save_and_sync(st, uid)
            store.append_decision(uid, {"order_id": order_id, "trade_date": str(st.get("trade_date") or today8()), "action": "CANCEL", "ts_code": str(removed.get("ts_code") or ""), "note": "手工撤单"})
            return {"ok": True, "order_id": order_id, "status": "CANCELLED", "universe": st}

    @router.post("/universe/{uid}/cond_order")
    def add_universe_cond_order(uid: str, body: CondOrderBody) -> dict[str, Any]:
        with _locked_st(uid) as st:
            _guard_not_finished(st)
            ts, cid, is_live = _require_ts(body.ts_code, body.code), f"cond_{uuid.uuid4().hex[:10]}", st["mode"] == "live_paper"
            _, d8, hms, *_ = _session_ctx(st, ctx, md)
            if is_live:
                ensure_live_date_rolled(st, d8, hms)
            promote_queued_t1_conds(st, d8, compute_available_qty, ts_hms=hms)
            pos_obj = (st.get("positions") or {}).get(ts)
            if body.only_sync_stop_1r:
                if not isinstance(pos_obj, dict) or int(pos_obj.get("qty") or 0) <= 0:
                    raise HTTPException(status_code=400, detail={"error_code": "no_open_position", "message": f"当前无 {ts} 持仓，无法更新 stop_loss_1r。", "ts_code": ts})
                if body.trigger_price is None or float(body.trigger_price) <= 0:
                    raise HTTPException(status_code=400, detail={"error_code": "invalid_stop_loss_1r", "message": "更新 stop_loss_1r 需提供正数 trigger_price。"})
                old_sl = pos_obj.get("stop_loss_1r")
                pos_obj["stop_loss_1r"] = round_price(float(body.trigger_price), ts)
                st = _save_and_sync(st, uid, mirror=True)
                return {"ok": True, "ts_code": ts, "old_stop_loss_1r": old_sl, "stop_loss_1r": pos_obj["stop_loss_1r"], "universe": st}
            eff_side, req_qty = str(body.side or ("BUY" if body.type == "breakout_buy" else "SELL")).upper(), int(body.qty or 0)
            open_all = open_conds(st)
            def _same_opt_num(a: Any, b: Any) -> bool:
                if a is None and b is None: return True
                if a is None or b is None: return False
                try: return abs(float(a) - float(b)) <= 1e-6
                except (TypeError, ValueError): return str(a) == str(b)
            for ex_c in open_all:
                if normalize_ts_code(str(ex_c.get("ts_code") or ex_c.get("code") or "")) == ts and str(ex_c.get("type") or "").lower() == str(body.type or "").lower() and str(ex_c.get("side") or "SELL").upper() == eff_side:
                    req_trail = body.trail_pct if body.trail_pct is not None else body.pct
                    if _same_opt_num(ex_c.get("trigger_price"), body.trigger_price) and (str(body.type or "").lower() != "trailing_sell" or _same_opt_num(ex_c.get("trail_pct"), req_trail)):
                        raise HTTPException(status_code=400, detail={"error_code": "duplicate_cond_order", "message": f"已存在相同的活跃/预挂条件单（{ts} {body.type} {eff_side} 触发价 {body.trigger_price}）。", "ts_code": ts, "existing_cond_id": ex_c.get("cond_id") or ex_c.get("id")})
            cond_status = "ACTIVE"
            if eff_side == "SELL":
                total_qty = int(pos_obj.get("qty") or 0) if isinstance(pos_obj, dict) else 0
                frozen_qty = max(0, int(pos_obj.get("frozen_qty") or 0)) if isinstance(pos_obj, dict) else 0
                avail = compute_available_qty(pos_obj, d8, ts, state=st)
                hold_quota = max(0, total_qty - frozen_qty)
                if total_qty <= 0 or hold_quota <= 0:
                    raise HTTPException(status_code=400, detail={"error_code": "no_sellable_position", "message": f"当前 {ts} 无持仓（qty={total_qty}），无法挂出卖出条件单。", "ts_code": ts, "available_qty": avail})
                if req_qty > 0 and req_qty > hold_quota:
                    raise HTTPException(status_code=400, detail={"error_code": "insufficient_sellable_qty", "message": f"条件单卖出股数 {req_qty} 大于当前持仓可挂总额 {hold_quota}。", "ts_code": ts, "requested_qty": req_qty, "available_qty": avail, "hold_quota": hold_quota})
                same_sell_open = [c for c in open_all if normalize_ts_code(str(c.get("ts_code") or c.get("code") or "")) == ts and str(c.get("side") or "SELL").upper() == "SELL"]
                existing_sum = sum(int(c.get("qty") or 0) for c in same_sell_open)
                rem_quota = max(0, hold_quota - existing_sum)
                if any(int(c.get("qty") or 0) == 0 for c in same_sell_open):
                    raise HTTPException(status_code=400, detail={"error_code": "cond_qty_exceeds_available", "message": "已有覆盖全部持仓（qty=0）的活跃/预挂卖出条件单，剩余可挂额度为 0。", "ts_code": ts, "available_qty": avail, "existing_cond_qty": existing_sum, "remaining_quota": 0, "fix_hint": "请先撤销原 qty=0 条件单后再新增，或改用明确股数拆分挂单。"})
                if (req_qty > 0 and existing_sum + req_qty > hold_quota) or (req_qty == 0 and rem_quota <= 0):
                    raise HTTPException(status_code=400, detail={"error_code": "cond_qty_exceeds_available", "message": f"卖出条件单累计股数超过持仓可挂额度 {hold_quota}（已挂 {existing_sum}，剩余额度 {rem_quota}）。", "ts_code": ts, "available_qty": avail, "existing_cond_qty": existing_sum, "remaining_quota": rem_quota, "fix_hint": f"请将本次股数调低至 <= {rem_quota}，或先撤销旧卖出条件单。"})
                if avail <= 0 or (req_qty > 0 and existing_sum + req_qty > avail):
                    cond_status = "QUEUED_T1"
            if body.sync_stop_loss_1r and isinstance(pos_obj, dict) and body.trigger_price is not None and float(body.trigger_price) > 0:
                pos_obj["stop_loss_1r"] = round_price(float(body.trigger_price), ts)
            rec = {"cond_id": cid, "id": cid, "ts_code": ts, "code": ts, "name": body.name or md.get_stock_name(ts) or ts, "type": body.type, "side": eff_side, "qty": req_qty, "trigger_price": body.trigger_price, "trail_pct": body.trail_pct if body.trail_pct is not None else body.pct, "order_type": str(body.order_type or "market"), "limit_price": float(body.limit_price) if body.limit_price is not None else None, "valid_until": norm_date8(body.valid_until) if body.valid_until else None, "status": cond_status, "created_at": f"{date8_to_iso(d8)} {hms}", "note": body.note}
            st.setdefault("cond_orders", []).append(rec)
            st = _save_and_sync(st, uid, mirror=bool(body.sync_stop_loss_1r))
            if is_live:
                _paper_bridge._ensure_feed_codes(ctx, [ts])  # noqa: SLF001
            return {"ok": True, "cond_order": rec, "universe": st}

    @router.post("/universe/{uid}/cond_order/{cond_id}/cancel")
    def cancel_universe_cond_order(uid: str, cond_id: str) -> dict[str, Any]:
        with _locked_st(uid) as st:
            _guard_not_finished(st)
            if (target := find_cond(st, cond_id)) is None:
                raise HTTPException(status_code=404, detail=f"条件单不存在: {cond_id}")
            is_live = str(st.get("mode") or "live_paper") == "live_paper"
            if is_live:
                closed_ts = now_str()
            else:
                d8 = norm_date8(st.get("trade_date") or "") or ""
                hms = str(st.get("sim_time") or "09:30:00")
                closed_ts = f"{date8_to_iso(d8)} {hms}" if len(d8) == 8 else now_str()
            target["status"], target["closed_at"] = "CANCELLED", closed_ts
            return {"ok": True, "cond_id": cond_id, "status": "CANCELLED", "universe": _save_and_sync(st, uid, mirror=False)}

    @router.post("/universe/{uid}/pass")
    def record_universe_pass(uid: str, body: Optional[PassBody] = None) -> dict[str, Any]:  # type: ignore[valid-type]
        if _require_universe(store, uid).get("mode") == "live_paper":
            _refresh_live_st(uid, throttle_s=1.5)
        with _locked_st(uid) as st:
            _guard_not_finished(st)
            b = body or PassBody()
            is_live, td, hms, *_ = _session_ctx(st, ctx, md)
            if is_live and ensure_live_date_rolled(st, td, hms) is not None:
                st = _save_and_sync(st, uid)
            sim_t = hms if is_live else str(st.get("sim_time") or "").strip()
            rec: dict[str, Any] = {"trade_date": td, "action": "PASS", "ts_code": normalize_ts_code(b.ts_code) if b.ts_code else "", "logic_tag": b.logic_tag, "mood_tag": b.mood_tag, "note": b.note, "env_snapshot": {"trade_date": td, "sim_time": sim_t, "mode": st.get("mode"), "equity": st.get("equity"), "cash": st.get("cash")}}
            if sim_t:
                rec["ts"] = f"{td[:4]}-{td[4:6]}-{td[6:8]} {sim_t}" if len(td) == 8 and td.isdigit() else f"{td} {sim_t}"
            dec = store.append_decision(uid, rec)
            return {"ok": True, "decision": dec, "universe": st}

    @router.post("/live/import_legacy")
    def import_legacy(body: Optional[ImportLegacyBody] = None) -> dict[str, Any]:  # type: ignore[valid-type]
        b = body or ImportLegacyBody()
        return _call(_paper_bridge.import_legacy_paper, store, md, target_uid=b.uid, create_new=b.create_new)
    # ============================================================ 模式二：K 线训练道场

    @router.get("/dojo/scenarios")
    def dojo_scenarios() -> dict[str, Any]:
        return {"ok": True, "scenarios": _dojo.list_scenarios(), "data_windows": md.detect_data_windows(), "mistake_count": len(store.list_mistakes())}

    @router.post("/dojo/start")
    def dojo_start(body: Optional[DojoStartBody] = None) -> dict[str, Any]:
        b = body or DojoStartBody()
        session = _call(_dojo.start_session, store, md, scenario=b.scenario, blind=b.blind, mode=b.mode, train_view=b.train_view, ts_code=b.ts_code or b.code, start_date=b.start_date, start_time=b.start_time, filter_flat=b.filter_flat, base_pos_pct=b.base_pos_pct, initial_cash=b.initial_cash, mistake_id=b.mistake_id, seed=b.seed, target_days=b.target_days)
        if isinstance(b.meta, dict) and b.meta and (st := store.get_universe(session["uid"])) is not None:
            st.setdefault("meta", {}).update({k: v for k, v in b.meta.items() if k != "dojo"})
            store.save_universe(st)
        return {"ok": True, "uid": session["uid"], "session": session}

    @router.get("/dojo/{uid}")
    def dojo_get(uid: str) -> dict[str, Any]:
        st = _require_universe(store, uid, label="道场会话")
        return {"ok": True, "uid": uid, "session": _dojo.build_dojo_view(st, store, md, include_post_reveal=bool(((st.get("meta") or {}).get("dojo") or {}).get("revealed")))}

    @router.get("/dojo/{uid}/kline")
    def dojo_kline(uid: str, period: str = Query(default="d"), limit: int = Query(default=240), include_post_reveal: int = Query(default=0)) -> dict[str, Any]: return _call(_dojo.build_dojo_kline, _require_universe(store, uid, label="道场会话"), store, md, period=period, limit=limit, include_post_reveal=bool(include_post_reveal))

    @router.get("/dojo/{uid}/intraday")
    def dojo_intraday(uid: str) -> dict[str, Any]: return _call(_dojo.build_dojo_intraday, _require_universe(store, uid, label="道场会话"), store, md)

    @router.post("/dojo/{uid}/checkpoint")
    def dojo_checkpoint(uid: str, body: Optional[DojoCheckpointBody] = None) -> dict[str, Any]: return {"ok": True, "uid": uid, **_call(_dojo.save_checkpoint, uid, store, md, label=(body or DojoCheckpointBody()).label)}  # type: ignore[valid-type]

    @router.post("/dojo/{uid}/restore")
    def dojo_restore(uid: str, body: Optional[DojoRestoreBody] = None) -> dict[str, Any]: return {"ok": True, "uid": uid, **_call(_dojo.restore_checkpoint, uid, store, md, checkpoint_id=(body or DojoRestoreBody()).checkpoint_id)}  # type: ignore[valid-type]

    @router.post("/dojo/{uid}/cond_order")
    def dojo_add_cond_order(uid: str, body: DojoCondOrderBody) -> dict[str, Any]: return {"uid": uid, **_call(_dojo.add_dojo_cond_order, uid, store, md, body.model_dump())}

    @router.post("/dojo/{uid}/cond_order/{cond_id}/cancel")
    def dojo_cancel_cond_order(uid: str, cond_id: str) -> dict[str, Any]: return {"uid": uid, **_call(_dojo.cancel_dojo_cond_order, uid, store, md, cond_id)}

    @router.post("/dojo/{uid}/step")
    def dojo_step(uid: str, body: Optional[DojoStepBody] = None) -> dict[str, Any]:  # type: ignore[valid-type]
        b = body or DojoStepBody()
        return {"ok": True, "uid": uid, **_call(_dojo.step_session, uid, store, md, step=b.step, minutes=b.minutes, target_time=b.target_time, pass_action=b.pass_action, allocations=b.allocations)}

    @router.post("/dojo/{uid}/order")
    def dojo_order(uid: str, body: DojoOrderBody) -> dict[str, Any]:
        if body.arena_agent_id and (st := store.get_universe(uid)) is not None and not (st.get("meta") or {}).get("arena_agent_id"):
            st.setdefault("meta", {})["arena_agent_id"] = body.arena_agent_id
            store.save_universe(st)
        return {"uid": uid, **_call(_dojo.place_dojo_order, uid, store, md, body.model_dump())}

    @router.post("/dojo/{uid}/reveal")
    def dojo_reveal(uid: str, body: Optional[DojoRevealBody] = None) -> dict[str, Any]: return {"ok": True, "uid": uid, **_call(_dojo.reveal_session, uid, store, md, allocations=(body or DojoRevealBody()).allocations)}  # type: ignore[valid-type]
    # ============================================================ 模式三：全盘时光机战役

    @router.get("/replay/windows")
    def replay_windows() -> dict[str, Any]: return {"ok": True, **_replay.get_windows_and_presets(md)}

    @router.get("/replay/active")
    def replay_active(session_id: _OptS = Query(default=None)) -> dict[str, Any]:
        sess = _replay.get_active_replay(store, md, session_id=session_id)
        return {"ok": True, "active": sess is not None, "session": sess}

    @router.post("/replay/start")
    def replay_start(body: ReplayStartBody) -> dict[str, Any]:  # type: ignore[valid-type]
        session, state = _call(_replay.start_campaign, store, md, start_date=body.start_date, campaign_days=body.campaign_days, initial_cash=body.initial_cash, name=body.name, watchlist=body.watchlist, set_active=body.set_active, uid=body.uid, meta=body.meta, strict_date=body.strict_date)
        _paper_bridge.sync_paper_account_mirror(store, state)
        return {"ok": True, "session": session, "universe": state}

    @router.post("/replay/step")
    def replay_step(body: Optional[ReplayStepBody] = None) -> dict[str, Any]:  # type: ignore[valid-type]
        b = body or ReplayStepBody()
        return {"ok": True, **_call(_replay.step_campaign, store, md, session_id=b.session_id, minutes=b.minutes, delta_min=b.delta_min, target_time=b.target_time, step=b.step, ignore_breakpoints=b.ignore_breakpoints, fast=b.fast, auto_pause=b.auto_pause, news_popup_mode=b.news_popup_mode, news_auto_pause=b.news_auto_pause)}

    @router.post("/replay/jump_anomaly")
    def replay_jump_anomaly(body: Optional[ReplayJumpAnomalyBody] = None) -> dict[str, Any]:  # type: ignore[valid-type]
        b = body or ReplayJumpAnomalyBody()
        return {"ok": True, **_call(_replay.jump_anomaly_campaign, store, md, session_id=b.session_id, amp_pct=b.amp_pct, vol_mult=b.vol_mult)}

    @router.post("/replay/flush")
    def replay_flush(body: Optional[ReplaySessionBody] = None) -> dict[str, Any]: return {"ok": True, **_call(_replay.flush_campaign, store, md, session_id=(body or ReplaySessionBody()).session_id)}  # type: ignore[valid-type]

    @router.post("/replay/reveal")
    def replay_reveal(body: Optional[ReplaySessionBody] = None) -> dict[str, Any]: return {"ok": True, **_call(_replay.reveal_campaign, store, md, session_id=(body or ReplaySessionBody()).session_id)}  # type: ignore[valid-type]

    @router.post("/replay/next_day")
    def replay_next_day(body: Optional[ReplaySessionBody] = None) -> dict[str, Any]: return {"ok": True, **_call(_replay.next_day_campaign, store, md, session_id=(body or ReplaySessionBody()).session_id)}  # type: ignore[valid-type]

    @router.post("/replay/stop")
    def replay_stop(body: Optional[ReplayStopBody] = None) -> dict[str, Any]:  # type: ignore[valid-type]
        b = body or ReplayStopBody()
        return {"ok": True, **_replay.stop_campaign(store, session_id=b.session_id, md=md, set_active=b.set_active)}

    @router.post("/replay/premarket_note")
    def replay_premarket_note(body: ReplayPremarketNoteBody) -> dict[str, Any]: return {"ok": True, **_call(_replay.save_premarket_note, store, md, session_id=body.session_id, lines=body.lines, note=body.note, content=body.content)}  # type: ignore[valid-type]

    @router.post("/replay/watchlist")
    def replay_watchlist(body: ReplayWatchlistBody) -> dict[str, Any]: return {"ok": True, **_call(_replay.update_replay_watchlist, store, md, session_id=body.session_id, action=body.action, ts_code=body.ts_code or body.code, codes=body.codes)}  # type: ignore[valid-type]
    # ============================================================ 统一归因与错题本

    @router.get("/analytics/overview")
    def analytics_overview(mode: _OptS = Query(default=None), uid: _OptS = Query(default=None), include_paper: bool = Query(default=False)) -> dict[str, Any]:
        target_states = [_require_universe(store, uid)] if uid else [st for item in store.list_universes(mode=mode) if (st := store.get_universe(item["uid"])) is not None]
        all_execs, all_decs, all_rts, curve_merged = [], [], [], []
        total_init = total_cash = total_realized = 0.0
        merged_positions, price_series = {}, make_price_series_fn(md)

        def _acc(exs: list[dict[str, Any]], dcs: list[dict[str, Any]], src_uid: str, src_mode: Any, init_c: float, cash_v: float, real_v: float, *, ps_fn: Any = price_series, max_d: str | None = None, max_t: str | None = None) -> None:
            nonlocal total_init, total_cash, total_realized
            all_execs.extend(exs)
            all_decs.extend(dcs)
            all_rts.extend({**rt, "source_uid": src_uid, "source_mode": src_mode} for rt in _analytics.build_round_trips(exs, dcs, price_series_fn=ps_fn, max_date=max_d, max_time=max_t))
            total_init += init_c
            total_cash += cash_v
            total_realized += real_v
        for st in target_states:
            u, m_st = str(st["uid"]), str(st.get("mode") or "live_paper")
            is_pit = m_st != "live_paper"
            st_d8, st_hms = norm_date8(st.get("trade_date")), str(st.get("sim_time") or "15:00:00")
            ps_st = make_price_series_fn(md, session_id=u, as_of_date=st_d8, as_of_time=st_hms) if (is_pit and st_d8) else price_series
            _acc(store.load_executions(u), store.load_decisions(u), u, m_st, float(st.get("initial_cash") or DEFAULT_INITIAL_CASH), float(st.get("cash") or 0.0), float(st.get("realized_pnl") or 0.0), ps_fn=ps_st, max_d=st_d8 if (is_pit and st_d8) else None, max_t=st_hms if (is_pit and st_d8) else None)
            merged_positions.update({f"{u}:{code}": pos for code, pos in (st.get("positions") or {}).items() if isinstance(pos, dict) and int(pos.get("qty") or 0) > 0})
            if len(target_states) == 1:
                curve_merged = list(st.get("equity_curve") or [])
        legacy_pack = _paper_bridge.load_legacy_paper_executions(md)
        paper_available, paper_merged_count = bool(legacy_pack.get("available")), 0
        if include_paper and not uid and paper_available and (leg_execs := list(legacy_pack.get("executions") or [])):
            _acc(leg_execs, list(legacy_pack.get("decisions") or []), "paper_legacy", "legacy_paper", float(legacy_pack.get("initial_cash") or DEFAULT_INITIAL_CASH), float(legacy_pack.get("cash") or DEFAULT_INITIAL_CASH), float(legacy_pack.get("realized_pnl") or 0.0))
            paper_merged_count = len(leg_execs)
        if len(target_states) > 1:
            curve_merged = sorted([pt for st in target_states for pt in (st.get("equity_curve") or [])[-30:] if isinstance(pt, dict)], key=lambda x: (str(x.get("date") or ""), str(x.get("time") or "")))[-120:]
        agg_state = {"uid": uid or f"agg_{mode or 'all'}", "name": target_states[0]["name"] if len(target_states) == 1 else f"全模式归因({mode or '全部'})", "mode": mode or "all", "trade_date": today8(), "initial_cash": total_init or DEFAULT_INITIAL_CASH, "cash": total_cash if (target_states or paper_merged_count > 0) else DEFAULT_INITIAL_CASH, "realized_pnl": total_realized, "positions": merged_positions, "equity_curve": curve_merged}
        summary = _analytics.compute_summary(agg_state, all_execs, all_decs, all_rts)
        return {"ok": True, "mode": mode or "all", "uid": uid, "include_paper": bool(include_paper), "paper_trades_available": paper_available, "paper_merged_exec_count": paper_merged_count, "universes_count": len(target_states), "summary": summary, "round_trips": all_rts, "equity_curve": curve_merged, "tiltmeter": summary.get("tiltmeter"), "regime_logic_matrix": summary.get("regime_logic_matrix"), "postmortem_markdown": _analytics.generate_postmortem_markdown(agg_state, summary, all_rts), "mistakes_count": len(store.list_mistakes())}

    @router.get("/mistakes")
    def list_mistakes(ts_code: _OptS = Query(default=None), tag: _OptS = Query(default=None)) -> dict[str, Any]:
        items = store.list_mistakes(ts_code=ts_code, tag=tag)
        return {"ok": True, "items": items, "count": len(items)}

    @router.post("/mistakes")
    def create_mistake(body: MistakeCreateBody) -> dict[str, Any]:
        ts = _require_ts(body.ts_code)
        return {"ok": True, "item": store.add_mistake({"source_uid": body.source_uid, "source_mode": body.source_mode, "ts_code": ts, "name": body.name or md.get_stock_name(ts) or ts, "entry_date": body.entry_date, "exit_date": body.exit_date, "pnl_pct": body.pnl_pct, "r_multiple": body.r_multiple, "mistake_tags": body.mistake_tags, "note": body.note})}
    return router
