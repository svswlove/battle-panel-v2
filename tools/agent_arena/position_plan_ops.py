# -*- coding: utf-8 -*-
"""tools/agent_arena/position_plan_ops.py · 招式 ID 归因解析、未平仓 1R 止损更新与 T+1 预挂条件单额度校验。"""
from __future__ import annotations

import copy
from pathlib import Path
import time
from typing import Any

from tools.agent_arena import evolution_ops as _evo_ops, playbook_ops as _pb_ops
from tools.agent_arena.auth import ArenaValidationError
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, exclusive_lock, now_str, read_json_safe

_PB_ID_SIMPLE_RE = _pb_ops._PB_ID_RE  # noqa: SLF001

VALID_COND_TYPES: tuple[str, ...] = (
    "stop_loss",
    "take_profit",
    "breakout_buy",
    "trailing_sell",
    "ma5_break",
)
COND_TYPE_FIX_HINT = (
    "合法 cond_type 仅限 5 种：stop_loss（破位止损卖出，配 trigger_price）、"
    "take_profit（到价止盈卖出，配 trigger_price）、breakout_buy（突破买入，配 trigger_price）、"
    "trailing_sell（峰值回撤移动止盈卖出，必填百分数 trail_pct=0.5~30.0，如 3.0 代表回撤 3%）、"
    "ma5_break（跌破 MA5 均线卖出）。"
)


def validate_cond_order_add(
    *, cond_type: Any, side: Any, qty: Any, trail_pct: Any,
) -> tuple[str, str, int, float | None]:
    """校验并规范化新增条件单参数：(ctype, eff_side, req_qty, eff_trail_pct)。"""
    ctype = ("stop_loss" if cond_type is None else str(cond_type)).strip().lower()
    if ctype not in VALID_COND_TYPES:
        raise ArenaValidationError(
            f"非法条件单类型 cond_type={cond_type!r}。{COND_TYPE_FIX_HINT}",
            error_code="invalid_cond_type",
            details={"cond_type": cond_type, "valid_cond_types": list(VALID_COND_TYPES), "fix_hint": COND_TYPE_FIX_HINT},
        )
    expected_side = "BUY" if ctype == "breakout_buy" else "SELL"
    raw_side = str(side or "").strip().upper()
    eff_side = raw_side or expected_side
    if eff_side not in ("BUY", "SELL"):
        raise ArenaValidationError(
            f"非法条件单方向 side={side!r}，仅支持 BUY 或 SELL。",
            error_code="invalid_side",
            details={"side": side, "fix_hint": f"当前 cond_type={ctype!r} 请传 side={expected_side!r} 或省略 side。"},
        )
    if eff_side != expected_side:
        raise ArenaValidationError(
            f"条件单类型 cond_type={ctype!r} 方向必须为 {expected_side}，收到 side={eff_side!r}。",
            error_code="invalid_side",
            details={"cond_type": ctype, "side": eff_side, "expected_side": expected_side, "fix_hint": f"请传 side={expected_side!r} 或省略 side 自动推导。"},
        )
    req_qty = int(qty or 0)
    if req_qty < 0:
        raise ArenaValidationError(f"条件单股数 qty={req_qty} 不能为负数。", error_code="invalid_qty")
    eff_trail: float | None = None
    if ctype == "trailing_sell":
        trail_hint = "单位为百分数（合法范围 0.5 ~ 30.0），3% 请传 3.0，勿传小数 0.03。"
        if trail_pct in (None, "") or isinstance(trail_pct, bool):
            raise ArenaValidationError(
                f"cond_type='trailing_sell' 必填 trail_pct：{trail_hint}",
                error_code="invalid_trail_pct",
                details={"trail_pct": trail_pct, "min": 0.5, "max": 30.0, "unit": "percent", "fix_hint": trail_hint},
            )
        try:
            tv = float(trail_pct)
        except (TypeError, ValueError):
            raise ArenaValidationError(
                f"非法 trail_pct={trail_pct!r}：{trail_hint}",
                error_code="invalid_trail_pct",
                details={"trail_pct": trail_pct, "min": 0.5, "max": 30.0, "unit": "percent", "fix_hint": trail_hint},
            ) from None
        if not (0.5 <= tv <= 30.0):
            raise ArenaValidationError(
                f"trail_pct={trail_pct!r} 越界：{trail_hint}",
                error_code="invalid_trail_pct",
                details={"trail_pct": trail_pct, "min": 0.5, "max": 30.0, "unit": "percent", "fix_hint": trail_hint},
            )
        eff_trail = round(tv, 4)
    elif trail_pct not in (None, ""):
        raise ArenaValidationError(
            f"参数 trail_pct={trail_pct!r} 仅对 cond_type='trailing_sell' 生效（当前 cond_type={ctype!r}）。",
            error_code="invalid_trail_pct",
            details={"cond_type": ctype, "trail_pct": trail_pct, "fix_hint": f"当前 cond_type={ctype!r} 请去掉 trail_pct（定值触发请用 trigger_price）；若需峰值回撤移动止盈请改传 cond_type='trailing_sell'。"},
        )
    return ctype, eff_side, req_qty, eff_trail


def tag_overrides_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "playbook_tag_overrides.json"


def position_plan_overrides_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "position_plan_overrides.json"


def load_tag_overrides(storage: ArenaStorage, agent_id: str) -> list[dict[str, Any]]:
    doc = read_json_safe(tag_overrides_path(storage, agent_id), None)
    if isinstance(doc, dict) and isinstance(doc.get("overrides"), list):
        return [x for x in doc["overrides"] if isinstance(x, dict)]
    return []


def load_position_plan_overrides(storage: ArenaStorage, agent_id: str) -> dict[str, Any]:
    doc = read_json_safe(position_plan_overrides_path(storage, agent_id), None)
    if isinstance(doc, dict) and isinstance(doc.get("positions"), dict):
        return copy.deepcopy(doc["positions"])
    return {}


def resolve_order_playbook_id(
    storage: ArenaStorage,
    agent_id: str,
    *,
    playbook_id: str = "",
    hypothesis_tag: str = "",
) -> tuple[str, str]:
    """解析并校验下单 playbook_id（显式传入强校验；未传时尝试按已注册 playbook_id/name 精确映射，保留 hypothesis_note）。"""
    doc = _pb_ops.load_playbooks_doc(storage, agent_id)
    pbs = [p for p in (doc.get("playbooks") or []) if isinstance(p, dict)]
    by_id = {str(p.get("playbook_id") or "").strip(): str(p.get("playbook_id") or "").strip() for p in pbs if p.get("playbook_id")}
    by_id_lower = {k.lower(): v for k, v in by_id.items()}
    by_name_lower = {str(p.get("name") or "").strip().lower(): str(p.get("playbook_id") or "").strip() for p in pbs if p.get("name") and p.get("playbook_id")}

    raw_pb = str(playbook_id or "").strip()
    raw_note = str(hypothesis_tag or "").strip()[:40]
    if raw_pb:
        if raw_pb.upper() == "EXPLORE":
            return "EXPLORE", raw_note
        if raw_pb in by_id:
            return by_id[raw_pb], raw_note
        if raw_pb.lower() in by_id_lower:
            return by_id_lower[raw_pb.lower()], raw_note
        raise ArenaValidationError(
            f"未知 playbook_id={raw_pb!r}：请先通过 manage_playbooks(action='create') 注册，或临时试错传 playbook_id='EXPLORE'（可用招式: {sorted(by_id) or ['EXPLORE']}）。",
            error_code="unregistered_playbook_id",
            details={"playbook_id": raw_pb, "registered_playbooks": sorted(by_id) + ["EXPLORE"]},
        )

    if raw_note:
        if raw_note.upper() == "EXPLORE":
            return "EXPLORE", raw_note
        if raw_note.lower() in by_id_lower:
            return by_id_lower[raw_note.lower()], raw_note
        if raw_note.lower() in by_name_lower:
            return by_name_lower[raw_note.lower()], raw_note
    return "", raw_note


def check_sell_cond_quota(det: dict[str, Any] | None, ts: str, req_qty: int) -> tuple[int, int, bool]:
    """校验卖出条件单持仓额度：无持仓报 no_sellable_position；T+1 锁仓按总持仓减已占用额度放行 QUEUED_T1。"""
    uni = (det.get("universe") or {}) if isinstance(det, dict) else {}
    pos_map = uni.get("positions") if isinstance(uni, dict) else None
    if not isinstance(pos_map, dict):
        raise ArenaValidationError(
            "无法读取当前持仓快照，暂拒绝新增卖出条件单。",
            error_code="position_snapshot_unavailable",
            details={"ts_code": ts, "fix_hint": "请先调用 get_account_state() 确认持仓后再重试。"},
        )
    pos = pos_map.get(ts) if isinstance(pos_map.get(ts), dict) else {}
    total_qty = int(pos.get("qty") or 0)
    avail = int(pos["available_qty"]) if pos.get("available_qty") is not None else max(0, total_qty - int(pos.get("t1_locked_qty") or 0))
    if total_qty <= 0:
        raise ArenaValidationError(
            f"当前 {ts} 无持仓（qty=0），无法新增卖出条件单。",
            error_code="no_sellable_position",
            details={"ts_code": ts, "qty": 0, "available_qty": 0, "fix_hint": "请先买入建仓后再挂卖出止损/止盈条件单。"},
        )
    frozen_qty = int(pos.get("frozen_qty") or 0)
    conds = uni.get("cond_orders") if isinstance(uni.get("cond_orders"), list) else []
    occupied_cond = sum(
        (int(c.get("qty") or 0) or total_qty)
        for c in conds
        if isinstance(c, dict)
        and str(c.get("ts_code") or "").upper() == ts
        and str(c.get("side") or "SELL").upper() == "SELL"
        and str(c.get("status") or "").upper() in ("ACTIVE", "QUEUED_T1")
    )
    hold_quota = max(0, total_qty - frozen_qty)
    quota = max(0, hold_quota - occupied_cond)
    is_t1_queued = (avail <= 0) or ((req_qty or quota) + occupied_cond > avail)
    if quota <= 0:
        raise ArenaValidationError(
            f"当前 {ts} 持仓可挂/可预挂卖出条件单额度已满（总持仓 {total_qty}，已占用 {occupied_cond + frozen_qty}），请勿重复超额预挂。",
            error_code="insufficient_sellable_qty",
            details={"ts_code": ts, "total_qty": total_qty, "available_qty": avail, "occupied_qty": occupied_cond + frozen_qty, "remaining_quota": 0},
        )
    if req_qty > 0 and req_qty > quota:
        raise ArenaValidationError(
            f"卖出条件单股数 {req_qty} 大于当前可用/可预挂持仓额度 {quota}。",
            error_code="insufficient_sellable_qty",
            details={"ts_code": ts, "requested_qty": req_qty, "available_qty": avail, "remaining_quota": quota, "fix_hint": f"请将 qty 调整为不超过 {quota} 或传 qty=0。"},
        )
    return total_qty, avail, is_t1_queued


def update_open_position_stop_1r(
    storage: ArenaStorage,
    panel: Any,
    seat: dict[str, Any],
    *,
    target_uid: str,
    sim_session: str | None,
    ts_code: str,
    new_stop_1r: float,
    reason: str = "",
) -> dict[str, Any]:
    """同步更新未平仓多头的生效 stop_loss_1r（sim 持仓 + soul_capsule.open_plans + position_plan_overrides + changelog）。"""
    if new_stop_1r is None or float(new_stop_1r) <= 0:
        raise ArenaValidationError("更新持仓 stop_loss_1r 必须提供大于 0 的新止损价（通过 trigger_price 传入）。", error_code="invalid_stop_loss_1r")
    new_sl = round(float(new_stop_1r), 4)
    det = panel.get_universe_detail(target_uid, sim_session=sim_session)
    pos_map = ((det.get("universe") or {}).get("positions") or {}) if isinstance(det, dict) else {}
    pos = pos_map.get(ts_code) if isinstance(pos_map, dict) and isinstance(pos_map.get(ts_code), dict) else None
    if not pos or int(pos.get("qty") or 0) <= 0:
        raise ArenaValidationError(f"当前 {ts_code} 无未平仓多头持仓，无法修改持仓 stop_loss_1r。", error_code="no_open_position")
    old_sl = pos.get("stop_loss_1r")
    panel.add_cond_order(
        target_uid,
        {"ts_code": ts_code, "only_sync_stop_1r": True, "sync_position_stop_loss_1r": True, "sync_stop_loss_1r": True, "trigger_price": new_sl, "stop_loss_1r": new_sl},
        sim_session=sim_session,
    )
    aid = str(seat["agent_id"])
    cap = storage.load_soul_capsule(aid)
    plans = [p for p in (cap.get("open_plans") or []) if isinstance(p, dict)]
    matched_plan = False
    for p in plans:
        if str(p.get("ts_code") or "").upper() == ts_code:
            if old_sl is None:
                old_sl = p.get("stop_loss_1r")
            p["stop_loss_1r"] = new_sl
            p["updated_at"] = now_str()
            matched_plan = True
    if not matched_plan:
        plans.append({"ts_code": ts_code, "playbook_id": "EXPLORE", "thesis": reason[:160] or "持仓止损同步", "stop_loss_1r": new_sl, "horizon": "1-3d", "opened_at": now_str()})
    cap["open_plans"] = plans[-12:]
    storage.save_soul_capsule(aid, cap)

    ov_path = position_plan_overrides_path(storage, aid)
    with exclusive_lock(ov_path):
        doc = read_json_safe(ov_path, None)
        positions_ov = dict(doc.get("positions") or {}) if isinstance(doc, dict) else {}
        cur_entry = dict(positions_ov.get(ts_code) or {})
        hist = list(cur_entry.get("history") or [])
        hist.append({"ts": now_str(), "old_stop_loss_1r": old_sl, "new_stop_loss_1r": new_sl, "reason": str(reason or "更新持仓止损位")[:200]})
        cur_entry.update({"ts_code": ts_code, "effective_stop_loss_1r": new_sl, "updated_at": now_str(), "history": hist[-20:]})
        positions_ov[ts_code] = cur_entry
        atomic_write_json(ov_path, {"schema_version": 1, "agent_id": aid, "positions": positions_ov})

    _evo_ops.append_strategy_changelog(
        storage, aid, target=f"position_stop_1r:{ts_code}",
        before={"stop_loss_1r": old_sl}, after={"stop_loss_1r": new_sl},
        reason=reason or "调整持仓生效 1R 止损位", source="manage_cond_order:update_stop_1r",
    )
    return {"ts_code": ts_code, "old_stop_loss_1r": old_sl, "new_stop_loss_1r": new_sl, "updated_at": now_str()}


IDEMPOTENCY_TTL_S = 300.0


def build_replay_final_summary(
    *, summary: dict[str, Any], execs: list[Any], decs: list[Any], uni: dict[str, Any],
    camp: dict[str, Any], camp_evs: list[dict[str, Any]],
) -> dict[str, Any]:
    """汇总完赛全景战役的净值、胜率、盈亏比、1R 守纪率与交易统计。"""
    fill_cnt = len(execs)
    rt_cnt = int(summary["trade_count"]) if summary.get("trade_count") is not None else (fill_cnt // 2)
    g_prof = sum(float(e.get("realized_pnl") or 0.0) for e in execs if isinstance(e, dict) and float(e.get("realized_pnl") or 0.0) > 0)
    g_loss = sum(abs(float(e.get("realized_pnl") or 0.0)) for e in execs if isinstance(e, dict) and float(e.get("realized_pnl") or 0.0) < 0)
    pf_val = round(min(3.0, g_prof / g_loss), 2) if g_loss > 1e-9 else (3.0 if g_prof > 0 else None)
    sc_flags = {"SELF_CONTRACT_SINGLE_CAP", "SELF_CONTRACT_TOTAL_CAP", "SELF_CONTRACT_SL_WIDE", "SELF_CONTRACT_1R_EQUITY"}
    ev_viol_cnt = sum(
        1 for e in camp_evs
        if str(e.get("event_type") or "") == "ORDER_SUBMIT"
        and not (e.get("payload") or {}).get("kind")
        and any(isinstance(b, dict) and b.get("code") in sc_flags for b in ((e.get("payload") or {}).get("style_breaches") or []))
    )
    dec_viol_cnt = sum(1 for d in decs if isinstance(d, dict) and any(f in sc_flags for f in (d.get("discipline_flags") or [])))
    viol_total = max(ev_viol_cnt, dec_viol_cnt)
    buy_decs = [d for d in decs if isinstance(d, dict) and str(d.get("action") or "").upper() == "BUY"]
    c_1r = round(max(0, sum(1 for d in buy_decs if float(d.get("stop_loss_1r") or 0) > 0) - viol_total) / len(buy_decs) * 100.0, 1) if buy_decs else None
    is_sq = str(camp.get("cohort_id") or "").lower().startswith("coh_") or int(camp.get("peer_count") or 0) >= 2
    return {
        "final_equity": summary.get("equity") if summary.get("equity") is not None else camp.get("equity"),
        "return_pct": summary.get("total_return_pct") if summary.get("total_return_pct") is not None else camp.get("return_pct"),
        "max_drawdown_pct": summary.get("max_drawdown_pct"), "win_rate": summary.get("win_rate"),
        "profit_factor": pf_val, "gross_profit": round(g_prof, 2), "gross_loss": round(g_loss, 2),
        "discipline_1r_rate_pct": c_1r, "xp_awarded": 60 if is_sq else 50,
        "traded_codes": sorted({str(e.get("ts_code") or "").upper() for e in execs if isinstance(e, dict) and e.get("ts_code")}),
        "trade_count": rt_cnt, "roundtrip_count": rt_cnt, "fill_count": fill_cnt,
        "pass_count": sum(1 for d in decs if isinstance(d, dict) and str(d.get("action") or "").upper() == "PASS"),
        "violation_count": viol_total, "days_completed": int(camp.get("day_index") or 1),
        "end_date": str(uni.get("trade_date") or camp.get("trade_date") or ""),
    }


def idempotency_lookup(storage: ArenaStorage, agent_id: str, target_uid: str, client_order_id: str) -> dict[str, Any] | None:
    path = storage.agent_dir(agent_id) / "order_idempotency.json"
    now_ts, key = time.time(), f"{target_uid}::{client_order_id}"
    with exclusive_lock(path):
        doc = read_json_safe(path, {})
        entries = doc.get("entries") if isinstance(doc, dict) and isinstance(doc.get("entries"), dict) else {}
        hit = entries.get(key)
        if isinstance(hit, dict) and (now_ts - float(hit.get("saved_at") or 0.0)) <= IDEMPOTENCY_TTL_S:
            if isinstance(resp := hit.get("response"), dict):
                return copy.deepcopy(resp)
    return None


def idempotency_store(storage: ArenaStorage, agent_id: str, target_uid: str, client_order_id: str, response: dict[str, Any]) -> None:
    path = storage.agent_dir(agent_id) / "order_idempotency.json"
    now_ts, key = time.time(), f"{target_uid}::{client_order_id}"
    with exclusive_lock(path):
        doc = read_json_safe(path, {})
        raw_entries = doc.get("entries") if isinstance(doc, dict) and isinstance(doc.get("entries"), dict) else {}
        kept = {k: v for k, v in raw_entries.items() if isinstance(v, dict) and (now_ts - float(v.get("saved_at") or 0.0)) <= IDEMPOTENCY_TTL_S}
        kept[key] = {"saved_at": now_ts, "response": copy.deepcopy(response)}
        atomic_write_json(path, {"schema_version": 1, "entries": kept})
