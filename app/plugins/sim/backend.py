# -*- coding: utf-8 -*-
"""app/plugins/sim/backend.py · 模拟道场插件完整 HTTP 路由表（`/api/p/sim/*`）。

装配三态后端（模式一盘中模拟 / 模式二 K 线道场 / 模式三全盘时光机）+ 统一归因与错题本，
并在 register(ctx) 中挂载 Core 0.4.0 的 5+1 时光机钩子与 `paper.service` 接管钩子。
"""
from __future__ import annotations

import copy
import os
import uuid
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.plugins.sim import analytics as _analytics
from app.plugins.sim import dojo as _dojo
from app.plugins.sim import matching as _matching
from app.plugins.sim import paper_bridge as _paper_bridge
from app.plugins.sim import replay as _replay
from app.plugins.sim.market_data import (
    SimMarketData,
    build_instant_exec_bar,
    date8_to_iso,
    norm_date8,
)
from app.plugins.sim.matching import (
    audit_discipline,
    build_spot_bar_from_pack,
    calc_fees,
    can_cancel_order,
    compute_available_qty,
    compute_equity,
    ensure_live_date_rolled,
    execute_order,
    is_trading_session,
    live_can_cancel_status,
    live_session_status,
    match_order,
    normalize_ts_code,
    round_price,
    sync_frozen_fields,
    sync_position_fields,
    universe_lock,
)
from app.plugins.sim.store import (
    DEFAULT_INITIAL_CASH,
    SimStore,
    default_universe_state,
    now_str,
    today8,
)

__all__ = ["register"]


# ------------------------------------------------------------ Pydantic 请求模型


class CreateUniverseBody(BaseModel):
    name: str
    mode: str = "live_paper"
    initial_cash: float = DEFAULT_INITIAL_CASH
    trade_date: str = ""
    sim_time: str = "09:30:00"
    config: Optional[dict[str, Any]] = None
    set_active: bool = True


class ResetUniverseBody(BaseModel):
    initial_cash: Optional[float] = None


class OrderBody(BaseModel):
    ts_code: str = ""
    code: str = ""
    name: str = ""
    side: str = "BUY"
    qty: Optional[int] = None
    position_pct: Optional[float] = None
    price: Optional[float] = None
    limit_price: Optional[float] = None
    order_type: str = "limit"
    stop_loss_1r: Optional[float] = None
    logic_tag: str = ""
    mood_tag: str = ""
    note: str = ""
    in_plan: bool = False
    force_override: bool = False
    override_reason: str = ""
    quote: Optional[dict[str, Any]] = None
    allow_duplicate: bool = False


class CondOrderBody(BaseModel):
    ts_code: str = ""
    code: str = ""
    name: str = ""
    type: str = "stop_loss"
    side: Optional[str] = None
    qty: int = 0
    trigger_price: Optional[float] = None
    trail_pct: Optional[float] = None
    pct: Optional[float] = None
    order_type: str = "market"
    limit_price: Optional[float] = None
    valid_until: Optional[str] = None
    note: str = ""


class PassBody(BaseModel):
    ts_code: str = ""
    logic_tag: str = "空仓观望"
    mood_tag: str = "冷静"
    note: str = ""


class ImportLegacyBody(BaseModel):
    uid: Optional[str] = None
    create_new: bool = False


class DojoStartBody(BaseModel):
    scenario: str = "random_blind"
    blind: Optional[bool] = None
    mode: Optional[str] = None
    train_view: Optional[str] = None
    ts_code: Optional[str] = None
    code: Optional[str] = None
    start_date: Optional[str] = None
    start_time: Optional[str] = None
    filter_flat: bool = False
    base_pos_pct: float = 0.0
    initial_cash: float = DEFAULT_INITIAL_CASH
    mistake_id: Optional[str] = None
    seed: Optional[int] = None
    target_days: Optional[int] = None


class DojoCheckpointBody(BaseModel):
    label: str = ""


class DojoRestoreBody(BaseModel):
    checkpoint_id: Optional[str] = None


class DojoCondOrderBody(BaseModel):
    type: str = "stop_loss"
    side: Optional[str] = None
    qty: int = 0
    trigger_price: Optional[float] = None
    trail_pct: Optional[float] = None
    pct: Optional[float] = None
    note: str = ""


class DojoStepBody(BaseModel):
    step: str = "1d"
    minutes: Optional[int] = None
    target_time: Optional[str] = None
    pass_action: bool = False
    allocations: Optional[dict[str, float]] = None


class DojoOrderBody(BaseModel):
    side: str = "BUY"
    qty: Optional[int] = None
    position_pct: Optional[float] = None
    price: Optional[float] = None
    order_type: str = "market"
    stop_loss_1r: Optional[float] = None
    logic_tag: str = ""
    mood_tag: str = ""
    note: str = ""
    in_plan: bool = False
    candidate_id: Optional[str] = None
    weight: Optional[float] = None
    force_override: bool = False
    override_reason: str = ""


class DojoRevealBody(BaseModel):
    allocations: Optional[dict[str, float]] = None


class ReplayStartBody(BaseModel):
    start_date: str
    campaign_days: int = 5
    initial_cash: float = DEFAULT_INITIAL_CASH
    name: Optional[str] = None
    preset_id: Optional[str] = None
    watchlist: Optional[list[str]] = None


class ReplayStepBody(BaseModel):
    session_id: Optional[str] = None
    minutes: Optional[int] = None
    delta_min: Optional[int] = None
    target_time: Optional[str] = None
    step: Optional[str] = None
    ignore_breakpoints: bool = False
    fast: bool = False
    auto_pause: Optional[bool] = None


class ReplayJumpAnomalyBody(BaseModel):
    session_id: Optional[str] = None
    amp_pct: float = 1.5
    vol_mult: float = 3.0


class ReplaySessionBody(BaseModel):
    session_id: Optional[str] = None


class ReplayPremarketNoteBody(BaseModel):
    session_id: Optional[str] = None
    lines: Optional[list[str]] = None
    note: Optional[str] = None
    content: Optional[Any] = None


class ReplayWatchlistBody(BaseModel):
    session_id: Optional[str] = None
    action: str = "add"
    ts_code: Optional[str] = None
    code: Optional[str] = None
    codes: Optional[list[str]] = None


class MistakeCreateBody(BaseModel):
    source_uid: str = ""
    source_mode: str = ""
    ts_code: str
    name: str = ""
    entry_date: str = ""
    exit_date: str = ""
    pnl_pct: float = 0.0
    r_multiple: Optional[float] = None
    mistake_tags: list[str] = Field(default_factory=list)
    note: str = ""


# ------------------------------------------------------------ 行情解析与通用辅助


def _resolve_order_market(
    ctx: Any,
    md: SimMarketData,
    state: dict[str, Any],
    ts_code: str,
    explicit_quote: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, float | None, dict[str, Any]]:
    """按宇宙模式获取 (quote5, bar, prev_close, quote_summary)。"""
    mode = str(state.get("mode") or "live_paper")
    if mode != "live_paper":
        d8 = str(state.get("trade_date") or today8())
        hms = str(state.get("sim_time") or "15:00:00")
        sid = str(state.get("uid") or "default")
        pack = md.get_bars_with_intraday_synthesis(ts_code, d8, hms, limit=5, adjust="raw", session_id=sid)
        pc = pack.get("prev_close")
        nm = pack.get("name") or md.get_stock_name(ts_code) or ts_code
        if mode == "tm_campaign":
            bar = build_spot_bar_from_pack(pack, hms, prev_close=pc, ts_code=ts_code, name=nm)
        else:
            bar = build_instant_exec_bar(pack, hms)
        summary = {
            "ts_code": ts_code,
            "name": nm,
            "last": pack.get("last_price"),
            "prev_close": pc,
            "limit_up": pack.get("limit_up"),
            "limit_down": pack.get("limit_down"),
            "source": "sim:market_data",
        }
        return None, bar, pc, summary

    # 实时模拟盘模式：优先显式 quote → ctx.quotes.order_quote → 本地最近日线只读参考价（标 fresh=False，绝不盘外成交）
    raw_q: dict[str, Any] = {}
    if isinstance(explicit_quote, dict) and explicit_quote.get("last"):
        raw_q = dict(explicit_quote)
    else:
        quotes_mod = getattr(ctx, "quotes", None)
        if quotes_mod is not None and hasattr(quotes_mod, "order_quote"):
            try:
                got = quotes_mod.order_quote(ts_code)
                if isinstance(got, dict) and got.get("last"):
                    raw_q = got
            except Exception:  # noqa: BLE001
                raw_q = {}

    if raw_q and raw_q.get("last"):
        q5 = _paper_bridge.SimPaperServiceAdapter._normalize_quote5(raw_q)  # noqa: SLF001
        pc = q5.get("prev_close")
        summary = {
            "ts_code": ts_code,
            "name": md.get_stock_name(ts_code) or ts_code,
            "last": q5["last"],
            "prev_close": pc,
            "limit_up": raw_q.get("limit_up"),
            "limit_down": raw_q.get("limit_down"),
            "fresh": q5.get("fresh", True),
            "source": str(raw_q.get("source") or raw_q.get("src") or "ctx.quotes"),
        }
        return q5, None, pc, summary

    # 离线/收盘兜底：仅作参考价与涨跌停校验，标 fresh=False 严禁立刻成交
    bars = md.get_daily_bars(ts_code, today8(), limit=2, adjust="raw")
    if bars:
        last_bar = bars[-1]
        pc = float(bars[-2]["raw_close"]) if len(bars) >= 2 else float(last_bar["raw_open"])
        last_px = float(last_bar["raw_close"])
        q5_stale = {
            "last": last_px,
            "prev_close": pc,
            "ask1_p": last_px,
            "ask1_v": 0.0,
            "bid1_p": last_px,
            "bid1_v": 0.0,
            "fresh": False,
        }
        summary = {
            "ts_code": ts_code,
            "name": md.get_stock_name(ts_code) or ts_code,
            "last": last_px,
            "prev_close": pc,
            "fresh": False,
            "source": "local_daily_fallback",
        }
        return q5_stale, None, pc, summary

    return None, None, None, {"ts_code": ts_code, "name": md.get_stock_name(ts_code) or ts_code, "last": None, "source": "unavailable"}


def _sync_frozen_on_state(st: dict[str, Any]) -> None:
    sync_frozen_fields(st)


def _resolve_order_qty(
    state: dict[str, Any],
    ts_code: str,
    side: str,
    qty_in: int | None,
    position_pct: float | None,
    ref_price: float | None,
) -> int:
    if qty_in is not None and int(qty_in) > 0:
        return int(qty_in)
    if position_pct is not None and float(position_pct) > 0:
        frac = min(1.0, float(position_pct))
        if side == "BUY":
            avail_cash = max(0.0, float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0))
            if ref_price and ref_price > 0:
                return int((avail_cash * frac * 0.998) // (ref_price * 100.0)) * 100
        else:
            d8 = str(state.get("trade_date") or today8())
            pos = (state.get("positions") or {}).get(ts_code)
            avail = compute_available_qty(pos, d8, ts_code, state=state)
            if frac >= 0.99:
                return avail
            return min(avail, max(100, int((avail * frac) // 100) * 100)) if avail >= 100 else avail
    return 0


def _build_universe_detail(
    ctx: Any,
    store: SimStore,
    md: SimMarketData,
    state: dict[str, Any],
) -> dict[str, Any]:
    uid = str(state["uid"])
    mode = str(state.get("mode") or "live_paper")
    is_live = mode == "live_paper"
    d8 = today8() if is_live else str(state.get("trade_date") or today8())
    hms = now_str()[11:19] if is_live else str(state.get("sim_time") or "15:00:00")

    # 刷新持仓市值（离线/盘外自动回退 last_price 或 avg_cost）
    marks: dict[str, float] = {}
    positions_list: list[dict[str, Any]] = []
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0:
            continue
        q5, bar, _, qsum = _resolve_order_market(ctx, md, state, code)
        px = float(qsum["last"]) if (qsum.get("last") is not None and float(qsum["last"]) > 0) else float(pos.get("last_price") or pos.get("avg_cost") or 0.0)
        if px > 0:
            marks[code] = px
        qty = int(pos["qty"])
        avail = compute_available_qty(pos, d8, code, state=state)
        cost = float(pos.get("avg_cost") or 0.0)
        mv = round(qty * px, 2)
        pnl = round((px - cost) * qty, 2)
        pnl_pct = round((px / cost - 1.0) * 100.0, 2) if cost > 0 else 0.0
        positions_list.append({
            "ts_code": code,
            "name": pos.get("name") or md.get_stock_name(code) or code,
            "qty": qty,
            "available_qty": avail,
            "t1_locked_qty": max(0, qty - avail),
            "frozen_qty": int(pos.get("frozen_qty") or 0),
            "avg_cost": round(cost, 4),
            "last_price": round(px, 4),
            "market_value": mv,
            "pnl": pnl,
            "pnl_pct": pnl_pct,
            "stop_loss_1r": pos.get("stop_loss_1r"),
        })

    execs = store.load_executions(uid)
    decs = store.load_decisions(uid)

    def _price_series(code: str, s8: str, e8: str) -> list[dict[str, Any]]:
        bars_all = md.get_daily_bars(code, e8, limit=60, adjust="raw")
        return [b for b in bars_all if b["trade_date"] >= norm_date8(s8)]

    rts = _analytics.build_round_trips(execs, decs, price_series_fn=_price_series)
    state_view = copy.deepcopy(state)
    for code, px in marks.items():
        if code in (state_view.get("positions") or {}):
            sync_position_fields(state_view["positions"][code], d8, mark_price=px, state=state_view)
    summary = _analytics.compute_summary(state_view, execs, decs, rts)
    env_snap = md.build_env_snapshot(d8, hms, is_live=is_live)

    return {
        "ok": True,
        "universe": state_view,
        "positions_list": positions_list,
        "summary": summary,
        "executions": execs[-100:],
        "decisions": decs[-100:],
        "round_trips": rts,
        "env_snapshot": env_snap,
    }


# ------------------------------------------------------------ FastAPI 插件入口


def register(ctx: Any) -> APIRouter:
    """sim 插件入口：注册 Core 0.4.0 时光机钩子 + paper.service 钩子，返回 /api/p/sim/* APIRouter。"""
    store = SimStore(ctx=ctx)
    md = SimMarketData(ctx=ctx)

    _replay.register_sim_hooks(ctx, store, md)
    _paper_bridge.register_paper_bridge(ctx, store, md)

    router = APIRouter()

    # ============================================================ 引导与多宇宙账本

    @router.get("/bootstrap")
    def bootstrap() -> dict[str, Any]:
        live_st = _paper_bridge.ensure_live_universe(store)
        replay_sess = _replay.get_active_replay(store, md)
        idx = store.get_index()
        live_env = md.build_env_snapshot(today8(), now_str()[11:19], is_live=True)
        return {
            "ok": True,
            "active_live": live_st,
            "active_live_id": idx.get("active_live_id"),
            "active_replay": replay_sess,
            "active_replay_id": idx.get("active_replay_id"),
            "universes": store.list_universes(),
            "live_env": live_env,
            "data_windows": md.detect_data_windows(),
            "mistake_count": len(store.list_mistakes()),
            "takeover_paper": _paper_bridge.is_live_paper_takeover_enabled(),
        }

    @router.get("/universes")
    def list_universes(
        mode: Optional[str] = Query(default=None),
        include_archived: bool = Query(default=False),
    ) -> dict[str, Any]:
        idx = store.get_index()
        return {
            "ok": True,
            "universes": store.list_universes(mode=mode, include_archived=include_archived),
            "active_live_id": idx.get("active_live_id"),
            "active_replay_id": idx.get("active_replay_id"),
        }

    @router.post("/universes")
    def create_universe(body: CreateUniverseBody) -> dict[str, Any]:
        try:
            st = store.create_universe(
                name=body.name,
                mode=body.mode,
                initial_cash=body.initial_cash,
                trade_date=body.trade_date,
                sim_time=body.sim_time,
                config=body.config,
                set_active=body.set_active,
            )
            if st["mode"] in ("live_paper", "tm_campaign"):
                _paper_bridge.sync_paper_account_mirror(store, st)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, "universe": st}

    @router.get("/universe/{uid}")
    def get_universe_detail(uid: str) -> dict[str, Any]:
        st = store.get_universe(uid)
        if st is None:
            raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
        if st.get("mode") == "live_paper":
            with universe_lock(uid):
                st_cur = store.get_universe(uid)
                if st_cur is None:
                    raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
                cur_bj = _matching.now_beijing()
                if ensure_live_date_rolled(st_cur, cur_bj.strftime("%Y%m%d"), cur_bj.strftime("%H:%M:%S")) is not None:
                    st_cur = store.save_universe(st_cur)
                    _paper_bridge.sync_paper_account_mirror(store, st_cur)
                st = st_cur
        return _build_universe_detail(ctx, store, md, st)

    @router.post("/universe/{uid}/reset")
    def reset_universe(uid: str, body: Optional[ResetUniverseBody] = None) -> dict[str, Any]:
        with universe_lock(uid):
            _replay.sync_fast_state_to_disk(store, uid)
            st = store.get_universe(uid)
            if st is None:
                raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
            init_cash = float(body.initial_cash) if (body and body.initial_cash) else float(st.get("initial_cash") or DEFAULT_INITIAL_CASH)
            fresh = default_universe_state(
                uid=st["uid"],
                name=st["name"],
                mode=st["mode"],
                initial_cash=init_cash,
                trade_date=today8() if st["mode"] == "live_paper" else str(st.get("trade_date") or today8()),
                sim_time=now_str()[11:19] if st["mode"] == "live_paper" else str(st.get("sim_time") or "09:30:00"),
                config=st.get("config"),
                meta=st.get("meta"),
            )
            saved = store.save_universe(fresh, backup=True)
            _replay.invalidate_fast_state(uid)
            if saved["mode"] in ("live_paper", "tm_campaign"):
                _paper_bridge.sync_paper_account_mirror(store, saved)
            return {"ok": True, "universe": saved}

    def _delete_universe_impl(uid: str) -> dict[str, Any]:
        with universe_lock(uid):
            _replay.sync_fast_state_to_disk(store, uid)
            st = store.get_universe(uid)
            if st is None:
                raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
            idx = store.get_index()
            if st.get("mode") == "tm_campaign" and idx.get("active_replay_id") == uid:
                raise HTTPException(status_code=400, detail="请先退出当前正在运行的时光机战役后再删除该实验舱")
            ok = store.delete_universe(uid)
            _replay.invalidate_fast_state(uid)
            return {"ok": bool(ok), "uid": uid, "archived": True}

    @router.delete("/universe/{uid}")
    def delete_universe(uid: str) -> dict[str, Any]:
        return _delete_universe_impl(uid)

    @router.post("/universe/{uid}/delete")
    def delete_universe_post(uid: str) -> dict[str, Any]:
        return _delete_universe_impl(uid)

    @router.post("/universe/{uid}/order/preview")
    def preview_order(uid: str, body: OrderBody) -> dict[str, Any]:
        st = store.get_universe(uid)
        if st is None:
            raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
        ts = normalize_ts_code(body.ts_code or body.code)
        if not ts:
            raise HTTPException(status_code=400, detail="缺少合法证券代码 ts_code")
        side = str(body.side or "BUY").upper()
        q5, bar, pc, qsum = _resolve_order_market(ctx, md, st, ts, explicit_quote=body.quote)
        ref_px = body.price or body.limit_price or qsum.get("last")
        qty = _resolve_order_qty(st, ts, side, body.qty, body.position_pct, float(ref_px) if ref_px else None)
        is_live = st["mode"] == "live_paper"
        cur_bj = _matching.now_beijing()
        d8 = cur_bj.strftime("%Y%m%d") if is_live else str(st.get("trade_date") or today8())
        hms = cur_bj.strftime("%H:%M:%S") if is_live else str(st.get("sim_time") or "15:00:00")
        enforce_sess = st["mode"] in ("live_paper", "tm_campaign")
        if is_live:
            in_sess, sess_msg = live_session_status(ctx, now=cur_bj)
        elif st["mode"] == "tm_campaign":
            in_sess, sess_msg = is_trading_session(hms, d8)
        else:
            in_sess, sess_msg = True, "dojo"
        order_req = {
            "ts_code": ts,
            "name": body.name or qsum.get("name") or ts,
            "side": side,
            "qty": qty,
            "order_type": str(body.order_type or "limit").lower(),
            "price": body.price if body.price is not None else body.limit_price,
            "trade_date": d8,
            "stop_loss_1r": body.stop_loss_1r,
            "logic_tag": body.logic_tag,
            "mood_tag": body.mood_tag,
            "in_plan": body.in_plan,
        }
        match_preview = match_order(
            order_req,
            state=st,
            quote5=q5,
            bar=bar,
            prev_close=pc,
            as_of_time=hms,
            as_of_date=d8,
            enforce_session=enforce_sess,
            session_ok=in_sess if enforce_sess else None,
            session_reason=sess_msg,
        )
        env_snap = md.build_env_snapshot(d8, hms, is_live=(st["mode"] == "live_paper"), focus_ts_code=ts)
        q_or_bar = dict(q5 or bar or {})
        if pc is not None:
            q_or_bar.setdefault("prev_close", pc)
        disc = audit_discipline(order_req, st, env_snap, quote_or_bar=q_or_bar)

        est_px = float(match_preview.get("filled_price") or order_req["price"] or qsum.get("last") or 0.0)
        est_amt = round(qty * est_px, 2) if qty > 0 and est_px > 0 else 0.0
        est_fees = calc_fees(side, est_amt, ts, st.get("config"))
        risk_1r_pct = None
        if body.stop_loss_1r and est_px > 0 and body.stop_loss_1r < est_px:
            risk_1r_pct = round((est_px - float(body.stop_loss_1r)) / est_px * 100.0, 2)
        eq_info = compute_equity(st)
        proj_pos_ratio = round((eq_info["market_value"] + (est_amt if side == "BUY" else -est_amt)) / max(eq_info["equity"], 1.0) * 100.0, 2)

        return {
            "ok": True,
            "preview": {
                "ts_code": ts,
                "name": order_req["name"],
                "side": side,
                "qty": qty,
                "est_price": round_price(est_px, ts) if est_px > 0 else None,
                "est_amount": est_amt,
                "est_fees": est_fees,
                "risk_1r_pct": risk_1r_pct,
                "projected_position_pct": max(0.0, proj_pos_ratio),
                "match": match_preview,
            },
            "discipline": disc,
            "requires_cooldown": bool(disc["requires_cooldown"]),
            "quote": qsum,
            "env_gate": env_snap.get("gate_status"),
            "position_cap_pct": env_snap.get("position_cap_pct"),
        }

    @router.post("/universe/{uid}/order")
    def place_universe_order(uid: str, body: OrderBody) -> dict[str, Any]:
        with universe_lock(uid):
            _replay.sync_fast_state_to_disk(store, uid)
            st = store.get_universe(uid)
            if st is None:
                raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
            ts = normalize_ts_code(body.ts_code or body.code)
            if not ts:
                raise HTTPException(status_code=400, detail="缺少合法证券代码 ts_code")
            side = str(body.side or "BUY").upper()
            is_live = st["mode"] == "live_paper"
            cur_bj = _matching.now_beijing()
            d8 = cur_bj.strftime("%Y%m%d") if is_live else str(st.get("trade_date") or today8())
            hms = cur_bj.strftime("%H:%M:%S") if is_live else str(st.get("sim_time") or "15:00:00")
            enforce_sess = st["mode"] in ("live_paper", "tm_campaign")
            if is_live:
                in_sess, sess_msg = live_session_status(ctx, now=cur_bj)
            elif st["mode"] == "tm_campaign":
                in_sess, sess_msg = is_trading_session(hms, d8)
            else:
                in_sess, sess_msg = True, "dojo"
            if is_live and ensure_live_date_rolled(st, d8, hms) is not None:
                st = store.save_universe(st)
                _paper_bridge.sync_paper_account_mirror(store, st)

            eff_otype = str(body.order_type or "limit").lower()
            eff_px = body.price if body.price is not None else body.limit_price
            if not body.allow_duplicate and _paper_bridge.has_duplicate_active_order(st, ts, side, eff_otype, eff_px):
                raise HTTPException(
                    status_code=409,
                    detail=f"duplicate_active_order: 已存在相同标的({ts})、方向({side})与委托价({eff_px})的活跃挂单",
                )

            q5, bar, pc, qsum = _resolve_order_market(ctx, md, st, ts, explicit_quote=body.quote)
            ref_px = body.price if body.price is not None else (body.limit_price if body.limit_price is not None else qsum.get("last"))
            qty = _resolve_order_qty(st, ts, side, body.qty, body.position_pct, float(ref_px) if ref_px else None)

            oid = f"ord_{d8}_{uuid.uuid4().hex[:8]}"
            ts_str = f"{date8_to_iso(d8)} {hms}"
            order_req = {
                "order_id": oid,
                "ts": ts_str,
                "ts_code": ts,
                "name": body.name or qsum.get("name") or ts,
                "side": side,
                "qty": qty,
                "order_type": str(body.order_type or "limit").lower(),
                "price": body.price if body.price is not None else body.limit_price,
                "trade_date": d8,
                "stop_loss_1r": body.stop_loss_1r,
                "logic_tag": body.logic_tag,
                "mood_tag": body.mood_tag,
                "in_plan": body.in_plan,
            }

            env_snap = md.build_env_snapshot(d8, hms, is_live=is_live, focus_ts_code=ts)
            q_or_bar = dict(q5 or bar or {})
            if pc is not None:
                q_or_bar.setdefault("prev_close", pc)
            disc = audit_discipline(order_req, st, env_snap, quote_or_bar=q_or_bar)
            if disc["requires_cooldown"] and not body.force_override:
                return {
                    "ok": False,
                    "needs_confirm": True,
                    "discipline": disc,
                    "message": "触发交易纪律红线，请冷静 3 秒确认后再强制下单",
                }

            order_req["discipline_flags"] = list(disc["flag_codes"])
            execution, match_res = execute_order(
                st,
                order_req,
                quote5=q5,
                bar=bar,
                prev_close=pc,
                as_of_time=hms,
                as_of_date=d8,
                enforce_session=enforce_sess,
                session_ok=in_sess if enforce_sess else None,
                session_reason=sess_msg,
            )
            status = str(match_res.get("status") or "REJECTED")

            dec_rec = store.append_decision(uid, {
                "order_id": oid,
                "ts": ts_str,
                "trade_date": d8,
                "action": side,
                "ts_code": ts,
                "logic_tag": body.logic_tag,
                "mood_tag": body.mood_tag,
                "stop_loss_1r": body.stop_loss_1r,
                "note": body.override_reason or body.note,
                "discipline_flags": list(disc["flag_codes"]),
                "env_snapshot": {
                    "regime": env_snap.get("regime"),
                    "sentiment": env_snap.get("sentiment"),
                    "gate_status": env_snap.get("gate_status"),
                },
            })

            pending_rec = None
            if execution is not None:
                store.append_execution(uid, execution)
                rem_qty = int(match_res.get("remaining_qty") or 0)
                if status == "PARTIAL" and order_req["order_type"] == "limit" and rem_qty > 0:
                    pending_rec = {
                        "order_id": oid,
                        "ts_code": ts,
                        "name": order_req["name"],
                        "side": side,
                        "qty": qty,
                        "filled_qty": int(execution["qty"]),
                        "filled_price": float(execution["price"]),
                        "price": round_price(float(order_req["price"] or execution["price"]), ts),
                        "order_type": order_req["order_type"],
                        "trade_date": d8,
                        "created_at": ts_str,
                        "status": "PARTIAL",
                        "tif": "DAY",
                        "logic_tag": body.logic_tag,
                        "stop_loss_1r": body.stop_loss_1r,
                        "note": body.note,
                    }
                    st.setdefault("pending_orders", []).append(pending_rec)
                    _sync_frozen_on_state(st)
            elif status == "PENDING":
                pending_rec = {
                    "order_id": oid,
                    "ts_code": ts,
                    "name": order_req["name"],
                    "side": side,
                    "qty": qty,
                    "filled_qty": 0,
                    "price": round_price(float(order_req["price"] or qsum.get("last") or 0.0), ts),
                    "order_type": order_req["order_type"],
                    "trade_date": d8,
                    "created_at": ts_str,
                    "status": "REPORTED",
                    "tif": "DAY",
                    "logic_tag": body.logic_tag,
                    "stop_loss_1r": body.stop_loss_1r,
                    "note": body.note,
                }
                st.setdefault("pending_orders", []).append(pending_rec)
                _sync_frozen_on_state(st)

            eq = compute_equity(st)
            init_c = float(st.get("initial_cash") or DEFAULT_INITIAL_CASH)
            st.setdefault("equity_curve", []).append({
                "date": d8,
                "time": hms,
                "equity": eq["equity"],
                "cash": eq["cash"],
                "market_value": eq["market_value"],
                "return_pct": round((eq["equity"] / init_c - 1.0) * 100.0, 2) if init_c > 0 else 0.0,
            })
            st = store.save_universe(st)
            _replay.invalidate_fast_state(uid)
            if st["mode"] in ("live_paper", "tm_campaign"):
                _paper_bridge.sync_paper_account_mirror(store, st)
            if is_live:
                _paper_bridge._ensure_feed_codes(ctx, [ts])  # noqa: SLF001

            return {
                "ok": status in ("FILLED", "PARTIAL", "PENDING"),
                "needs_confirm": False,
                "status": status,
                "match": match_res,
                "execution": execution,
                "order": pending_rec or execution,
                "decision": dec_rec,
                "discipline": disc,
                "universe": st,
            }

    @router.post("/universe/{uid}/order/{order_id}/cancel")
    def cancel_universe_order(uid: str, order_id: str) -> dict[str, Any]:
        with universe_lock(uid):
            _replay.sync_fast_state_to_disk(store, uid)
            st = store.get_universe(uid)
            if st is None:
                raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
            pend = list(st.get("pending_orders") or [])
            idx = next((i for i, o in enumerate(pend) if isinstance(o, dict) and str(o.get("order_id") or "") == order_id), None)
            if idx is None:
                raise HTTPException(status_code=404, detail=f"挂单不存在或已终态: {order_id}")
            target_ord = pend[idx]
            mode_str = str(st.get("mode") or "live_paper")
            if mode_str in ("live_paper", "tm_campaign"):
                t_code = str(target_ord.get("ts_code") or "")
                if mode_str == "live_paper":
                    ok_c, c_reason = live_can_cancel_status(ctx, ts_code=t_code)
                else:
                    ok_c, c_reason = can_cancel_order(
                        str(st.get("sim_time") or "15:00:00"),
                        str(st.get("trade_date") or today8()),
                        ts_code=t_code,
                    )
                if not ok_c:
                    raise HTTPException(
                        status_code=409,
                        detail=f"cancel_locked: {c_reason or '集合竞价不可撤期（09:20–09:25 / 14:57–15:00），禁止撤单'}",
                    )
            removed = pend.pop(idx)
            st["pending_orders"] = pend
            _sync_frozen_on_state(st)
            st = store.save_universe(st)
            _replay.invalidate_fast_state(uid)
            store.append_decision(uid, {
                "order_id": order_id,
                "trade_date": str(st.get("trade_date") or today8()),
                "action": "CANCEL",
                "ts_code": str(removed.get("ts_code") or ""),
                "note": "手工撤单",
            })
            if st["mode"] in ("live_paper", "tm_campaign"):
                _paper_bridge.sync_paper_account_mirror(store, st)
            return {"ok": True, "order_id": order_id, "status": "CANCELLED", "universe": st}

    @router.post("/universe/{uid}/cond_order")
    def add_universe_cond_order(uid: str, body: CondOrderBody) -> dict[str, Any]:
        with universe_lock(uid):
            _replay.sync_fast_state_to_disk(store, uid)
            st = store.get_universe(uid)
            if st is None:
                raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
            ts = normalize_ts_code(body.ts_code or body.code)
            if not ts:
                raise HTTPException(status_code=400, detail="缺少合法证券代码 ts_code")
            cid = f"cond_{uuid.uuid4().hex[:10]}"
            d8 = today8() if st["mode"] == "live_paper" else str(st.get("trade_date") or today8())
            hms = now_str()[11:19] if st["mode"] == "live_paper" else str(st.get("sim_time") or "09:30:00")
            side_u = str(body.side or ("BUY" if body.type == "breakout_buy" else "SELL")).upper()
            rec = {
                "cond_id": cid,
                "id": cid,
                "ts_code": ts,
                "code": ts,
                "name": body.name or md.get_stock_name(ts) or ts,
                "type": body.type,
                "side": side_u,
                "qty": int(body.qty or 0),
                "trigger_price": body.trigger_price,
                "trail_pct": body.trail_pct if body.trail_pct is not None else body.pct,
                "order_type": str(body.order_type or "market"),
                "limit_price": float(body.limit_price) if body.limit_price is not None else None,
                "valid_until": norm_date8(body.valid_until) if body.valid_until else None,
                "status": "ACTIVE",
                "created_at": f"{date8_to_iso(d8)} {hms}",
                "note": body.note,
            }
            st.setdefault("cond_orders", []).append(rec)
            st = store.save_universe(st)
            _replay.invalidate_fast_state(uid)
            if st.get("mode") == "live_paper":
                _paper_bridge._ensure_feed_codes(ctx, [ts])  # noqa: SLF001
            return {"ok": True, "cond_order": rec, "universe": st}

    @router.post("/universe/{uid}/cond_order/{cond_id}/cancel")
    def cancel_universe_cond_order(uid: str, cond_id: str) -> dict[str, Any]:
        with universe_lock(uid):
            _replay.sync_fast_state_to_disk(store, uid)
            st = store.get_universe(uid)
            if st is None:
                raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
            found = False
            for co in (st.get("cond_orders") or []):
                if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cond_id:
                    co["status"] = "CANCELLED"
                    co["closed_at"] = now_str()
                    found = True
                    break
            if not found:
                raise HTTPException(status_code=404, detail=f"条件单不存在: {cond_id}")
            st = store.save_universe(st)
            _replay.invalidate_fast_state(uid)
            return {"ok": True, "cond_id": cond_id, "status": "CANCELLED", "universe": st}

    @router.post("/universe/{uid}/pass")
    def record_universe_pass(uid: str, body: Optional[PassBody] = None) -> dict[str, Any]:
        with universe_lock(uid):
            _replay.sync_fast_state_to_disk(store, uid)
            st = store.get_universe(uid)
            if st is None:
                raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
            b = body or PassBody()
            dec = store.append_decision(uid, {
                "trade_date": str(st.get("trade_date") or today8()),
                "action": "PASS",
                "ts_code": normalize_ts_code(b.ts_code) if b.ts_code else "",
                "logic_tag": b.logic_tag,
                "mood_tag": b.mood_tag,
                "note": b.note,
            })
            return {"ok": True, "decision": dec, "universe": st}

    @router.post("/live/import_legacy")
    def import_legacy(body: Optional[ImportLegacyBody] = None) -> dict[str, Any]:
        b = body or ImportLegacyBody()
        try:
            return _paper_bridge.import_legacy_paper(
                store, md, target_uid=b.uid, create_new=b.create_new
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None

    # ============================================================ 模式二：K 线训练道场

    @router.get("/dojo/scenarios")
    def dojo_scenarios() -> dict[str, Any]:
        return {
            "ok": True,
            "scenarios": _dojo.list_scenarios(),
            "data_windows": md.detect_data_windows(),
            "mistake_count": len(store.list_mistakes()),
        }

    @router.post("/dojo/start")
    def dojo_start(body: Optional[DojoStartBody] = None) -> dict[str, Any]:
        b = body or DojoStartBody()
        try:
            session = _dojo.start_session(
                store,
                md,
                scenario=b.scenario,
                blind=b.blind,
                mode=b.mode,
                train_view=b.train_view,
                ts_code=b.ts_code or b.code,
                start_date=b.start_date,
                start_time=b.start_time,
                filter_flat=b.filter_flat,
                base_pos_pct=b.base_pos_pct,
                initial_cash=b.initial_cash,
                mistake_id=b.mistake_id,
                seed=b.seed,
                target_days=b.target_days,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, "uid": session["uid"], "session": session}

    @router.get("/dojo/{uid}")
    def dojo_get(uid: str) -> dict[str, Any]:
        st = store.get_universe(uid)
        if st is None:
            raise HTTPException(status_code=404, detail=f"道场会话不存在: {uid}")
        rev = bool(((st.get("meta") or {}).get("dojo") or {}).get("revealed"))
        return {"ok": True, "uid": uid, "session": _dojo.build_dojo_view(st, store, md, include_post_reveal=rev)}

    @router.get("/dojo/{uid}/kline")
    def dojo_kline(
        uid: str,
        period: str = Query(default="d"),
        limit: int = Query(default=240),
        include_post_reveal: int = Query(default=0),
    ) -> dict[str, Any]:
        st = store.get_universe(uid)
        if st is None:
            raise HTTPException(status_code=404, detail=f"道场会话不存在: {uid}")
        try:
            return _dojo.build_dojo_kline(
                st, store, md, period=period, limit=limit, include_post_reveal=bool(include_post_reveal)
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @router.get("/dojo/{uid}/intraday")
    def dojo_intraday(uid: str) -> dict[str, Any]:
        st = store.get_universe(uid)
        if st is None:
            raise HTTPException(status_code=404, detail=f"道场会话不存在: {uid}")
        try:
            return _dojo.build_dojo_intraday(st, store, md)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @router.post("/dojo/{uid}/checkpoint")
    def dojo_checkpoint(uid: str, body: Optional[DojoCheckpointBody] = None) -> dict[str, Any]:
        b = body or DojoCheckpointBody()
        try:
            res = _dojo.save_checkpoint(uid, store, md, label=b.label)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, "uid": uid, **res}

    @router.post("/dojo/{uid}/restore")
    def dojo_restore(uid: str, body: Optional[DojoRestoreBody] = None) -> dict[str, Any]:
        b = body or DojoRestoreBody()
        try:
            res = _dojo.restore_checkpoint(uid, store, md, checkpoint_id=b.checkpoint_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, "uid": uid, **res}

    @router.post("/dojo/{uid}/cond_order")
    def dojo_add_cond_order(uid: str, body: DojoCondOrderBody) -> dict[str, Any]:
        try:
            res = _dojo.add_dojo_cond_order(uid, store, md, body.model_dump())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"uid": uid, **res}

    @router.post("/dojo/{uid}/cond_order/{cond_id}/cancel")
    def dojo_cancel_cond_order(uid: str, cond_id: str) -> dict[str, Any]:
        try:
            res = _dojo.cancel_dojo_cond_order(uid, store, md, cond_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"uid": uid, **res}

    @router.post("/dojo/{uid}/step")
    def dojo_step(uid: str, body: Optional[DojoStepBody] = None) -> dict[str, Any]:
        b = body or DojoStepBody()
        try:
            res = _dojo.step_session(
                uid,
                store,
                md,
                step=b.step,
                minutes=b.minutes,
                target_time=b.target_time,
                pass_action=b.pass_action,
                allocations=b.allocations,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, "uid": uid, **res}

    @router.post("/dojo/{uid}/order")
    def dojo_order(uid: str, body: DojoOrderBody) -> dict[str, Any]:
        try:
            res = _dojo.place_dojo_order(uid, store, md, body.model_dump())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"uid": uid, **res}

    @router.post("/dojo/{uid}/reveal")
    def dojo_reveal(uid: str, body: Optional[DojoRevealBody] = None) -> dict[str, Any]:
        b = body or DojoRevealBody()
        try:
            res = _dojo.reveal_session(uid, store, md, allocations=b.allocations)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, "uid": uid, **res}

    # ============================================================ 模式三：全盘时光机战役

    @router.get("/replay/windows")
    def replay_windows() -> dict[str, Any]:
        return {"ok": True, **_replay.get_windows_and_presets(md)}

    @router.get("/replay/active")
    def replay_active(session_id: Optional[str] = Query(default=None)) -> dict[str, Any]:
        sess = _replay.get_active_replay(store, md, session_id=session_id)
        return {"ok": True, "active": sess is not None, "session": sess}

    @router.post("/replay/start")
    def replay_start(body: ReplayStartBody) -> dict[str, Any]:
        try:
            session, state = _replay.start_campaign(
                store,
                md,
                start_date=body.start_date,
                campaign_days=body.campaign_days,
                initial_cash=body.initial_cash,
                name=body.name,
                watchlist=body.watchlist,
            )
            _paper_bridge.sync_paper_account_mirror(store, state)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, "session": session, "universe": state}

    @router.post("/replay/step")
    def replay_step(body: Optional[ReplayStepBody] = None) -> dict[str, Any]:
        b = body or ReplayStepBody()
        try:
            res = _replay.step_campaign(
                store,
                md,
                session_id=b.session_id,
                minutes=b.minutes,
                delta_min=b.delta_min,
                target_time=b.target_time,
                step=b.step,
                ignore_breakpoints=b.ignore_breakpoints,
                fast=b.fast,
                auto_pause=b.auto_pause,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, **res}

    @router.post("/replay/jump_anomaly")
    def replay_jump_anomaly(body: Optional[ReplayJumpAnomalyBody] = None) -> dict[str, Any]:
        b = body or ReplayJumpAnomalyBody()
        try:
            res = _replay.jump_anomaly_campaign(
                store,
                md,
                session_id=b.session_id,
                amp_pct=b.amp_pct,
                vol_mult=b.vol_mult,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, **res}

    @router.post("/replay/flush")
    def replay_flush(body: Optional[ReplaySessionBody] = None) -> dict[str, Any]:
        b = body or ReplaySessionBody()
        try:
            res = _replay.flush_campaign(store, md, session_id=b.session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"ok": True, **res}

    @router.post("/replay/reveal")
    def replay_reveal(body: Optional[ReplaySessionBody] = None) -> dict[str, Any]:
        b = body or ReplaySessionBody()
        try:
            res = _replay.reveal_campaign(store, md, session_id=b.session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"ok": True, **res}

    @router.post("/replay/next_day")
    def replay_next_day(body: Optional[ReplaySessionBody] = None) -> dict[str, Any]:
        b = body or ReplaySessionBody()
        try:
            res = _replay.next_day_campaign(store, md, session_id=b.session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, **res}

    @router.post("/replay/stop")
    def replay_stop(body: Optional[ReplaySessionBody] = None) -> dict[str, Any]:
        b = body or ReplaySessionBody()
        res = _replay.stop_campaign(store, session_id=b.session_id, md=md)
        return {"ok": True, **res}

    @router.post("/replay/premarket_note")
    def replay_premarket_note(body: ReplayPremarketNoteBody) -> dict[str, Any]:
        try:
            res = _replay.save_premarket_note(
                store,
                md,
                session_id=body.session_id,
                lines=body.lines,
                note=body.note,
                content=body.content,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"ok": True, **res}

    @router.post("/replay/watchlist")
    def replay_watchlist(body: ReplayWatchlistBody) -> dict[str, Any]:
        try:
            res = _replay.update_replay_watchlist(
                store,
                md,
                session_id=body.session_id,
                action=body.action,
                ts_code=body.ts_code or body.code,
                codes=body.codes,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return {"ok": True, **res}

    # ============================================================ 统一归因与错题本

    @router.get("/analytics/overview")
    def analytics_overview(
        mode: Optional[str] = Query(default=None),
        uid: Optional[str] = Query(default=None),
        include_paper: bool = Query(default=False),
    ) -> dict[str, Any]:
        target_states: list[dict[str, Any]] = []
        if uid:
            st = store.get_universe(uid)
            if st is None:
                raise HTTPException(status_code=404, detail=f"宇宙不存在: {uid}")
            target_states = [st]
        else:
            for item in store.list_universes(mode=mode):
                st = store.get_universe(item["uid"])
                if st is not None:
                    target_states.append(st)

        all_execs: list[dict[str, Any]] = []
        all_decs: list[dict[str, Any]] = []
        all_rts: list[dict[str, Any]] = []
        curve_merged: list[dict[str, Any]] = []
        total_init = 0.0
        total_cash = 0.0
        total_realized = 0.0
        merged_positions: dict[str, dict[str, Any]] = {}

        def _price_series(code: str, s8: str, e8: str) -> list[dict[str, Any]]:
            bars_all = md.get_daily_bars(code, e8, limit=60, adjust="raw")
            return [b for b in bars_all if b["trade_date"] >= norm_date8(s8)]

        for st in target_states:
            u = str(st["uid"])
            exs = store.load_executions(u)
            dcs = store.load_decisions(u)
            all_execs.extend(exs)
            all_decs.extend(dcs)
            rts = _analytics.build_round_trips(exs, dcs, price_series_fn=_price_series)
            for rt in rts:
                rt["source_uid"] = u
                rt["source_mode"] = st.get("mode")
            all_rts.extend(rts)
            total_init += float(st.get("initial_cash") or DEFAULT_INITIAL_CASH)
            total_cash += float(st.get("cash") or 0.0)
            total_realized += float(st.get("realized_pnl") or 0.0)
            for code, pos in (st.get("positions") or {}).items():
                if isinstance(pos, dict) and int(pos.get("qty") or 0) > 0:
                    key = f"{u}:{code}"
                    merged_positions[key] = pos
            if len(target_states) == 1:
                curve_merged = list(st.get("equity_curve") or [])

        # 可选只读聚合旧 data/panel_v2/paper/paper_trades.json（零写入、零侵入）
        legacy_pack = _paper_bridge.load_legacy_paper_executions(md)
        paper_available = bool(legacy_pack.get("available"))
        paper_merged_count = 0
        if include_paper and not uid and paper_available:
            leg_execs = list(legacy_pack.get("executions") or [])
            leg_decs = list(legacy_pack.get("decisions") or [])
            if leg_execs:
                all_execs.extend(leg_execs)
                all_decs.extend(leg_decs)
                leg_rts = _analytics.build_round_trips(leg_execs, leg_decs, price_series_fn=_price_series)
                for rt in leg_rts:
                    rt["source_uid"] = "paper_legacy"
                    rt["source_mode"] = "legacy_paper"
                all_rts.extend(leg_rts)
                total_init += float(legacy_pack.get("initial_cash") or DEFAULT_INITIAL_CASH)
                total_cash += float(legacy_pack.get("cash") or DEFAULT_INITIAL_CASH)
                total_realized += float(legacy_pack.get("realized_pnl") or 0.0)
                paper_merged_count = len(leg_execs)

        if len(target_states) != 1 and target_states:
            for st in target_states:
                for pt in (st.get("equity_curve") or [])[-30:]:
                    if isinstance(pt, dict):
                        curve_merged.append(pt)
            curve_merged.sort(key=lambda x: (str(x.get("date") or ""), str(x.get("time") or "")))
            curve_merged = curve_merged[-120:]

        agg_state = {
            "uid": uid or f"agg_{mode or 'all'}",
            "name": (target_states[0]["name"] if len(target_states) == 1 else f"全模式归因({mode or '全部'})"),
            "mode": mode or "all",
            "trade_date": today8(),
            "initial_cash": total_init if total_init > 0 else DEFAULT_INITIAL_CASH,
            "cash": total_cash if (target_states or paper_merged_count > 0) else DEFAULT_INITIAL_CASH,
            "realized_pnl": total_realized,
            "positions": merged_positions,
            "equity_curve": curve_merged,
        }
        summary = _analytics.compute_summary(agg_state, all_execs, all_decs, all_rts)
        postmortem_md = _analytics.generate_postmortem_markdown(agg_state, summary, all_rts)
        return {
            "ok": True,
            "mode": mode or "all",
            "uid": uid,
            "include_paper": bool(include_paper),
            "paper_trades_available": paper_available,
            "paper_merged_exec_count": paper_merged_count,
            "universes_count": len(target_states),
            "summary": summary,
            "round_trips": all_rts,
            "equity_curve": curve_merged,
            "tiltmeter": summary.get("tiltmeter"),
            "regime_logic_matrix": summary.get("regime_logic_matrix"),
            "postmortem_markdown": postmortem_md,
            "mistakes_count": len(store.list_mistakes()),
        }

    @router.get("/mistakes")
    def list_mistakes(
        ts_code: Optional[str] = Query(default=None),
        tag: Optional[str] = Query(default=None),
    ) -> dict[str, Any]:
        items = store.list_mistakes(ts_code=ts_code, tag=tag)
        return {"ok": True, "items": items, "count": len(items)}

    @router.post("/mistakes")
    def create_mistake(body: MistakeCreateBody) -> dict[str, Any]:
        ts = normalize_ts_code(body.ts_code)
        if not ts:
            raise HTTPException(status_code=400, detail="缺少合法证券代码 ts_code")
        item = store.add_mistake({
            "source_uid": body.source_uid,
            "source_mode": body.source_mode,
            "ts_code": ts,
            "name": body.name or md.get_stock_name(ts) or ts,
            "entry_date": body.entry_date,
            "exit_date": body.exit_date,
            "pnl_pct": body.pnl_pct,
            "r_multiple": body.r_multiple,
            "mistake_tags": body.mistake_tags,
            "note": body.note,
        })
        return {"ok": True, "item": item}

    return router
