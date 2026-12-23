# -*- coding: utf-8 -*-
"""tools/agent_arena/style_profiles.py · 初始流派标签参考画像（数据视野与盯盘全开放，支持随复盘自主演化）。"""
from __future__ import annotations

import copy
from typing import Any

FIXED_PULSE_IDS: tuple[str, ...] = ("pulse_0900", "pulse_0925", "pulse_1230", "pulse_1440", "pulse_2115")

# 统一技术安全上限：全流派共享同等数据与规则权限，仅作防单次请求过大保护
MAX_DAILY_BARS = 500
DEFAULT_DAILY_BARS = 15
MAX_TICKS_LIMIT = 50
MAX_SECTOR_TOP_N = 50
MAX_NEWS_LIMIT = 50
MIN_GLOBAL_COOLDOWN_MIN = 1
NOVICE_MAX_SINGLE_POS_PCT = 30.0
NOVICE_MAX_1R_EQUITY_PCT = 2.0
NOVICE_GRADUATION_FILLS = 8
MIN_1R_STOP_PCT = 1.5
MIN_1R_STOP_TICKS = 3
TICK_SIZE_CN = 0.01
MIN_LOT_ROUND_RISK_PCT = 1.0
MIN_LOT_ROUND_MV_PCT = 25.0
OUT_OF_SCALE_RISK_PCT = 1.5
OUT_OF_SCALE_MV_PCT = 30.0

STYLE_PROFILES: dict[str, dict[str, Any]] = {
    "balanced": {
        "id": "balanced",
        "label": "全能均衡",
        "summary": "初始偏向均衡分仓与量价基本面结合；数据全量开放，可随复盘反馈自主演化策略与盯盘规则",
        "f10": True,
        "chips": True,
        "news": True,
        "max_daily_bars": MAX_DAILY_BARS,
        "default_daily_bars": DEFAULT_DAILY_BARS,
        "ticks_limit": MAX_TICKS_LIMIT,
        "sector_top_n_cap": MAX_SECTOR_TOP_N,
        "news_limit_cap": MAX_NEWS_LIMIT,
        "max_single_position_pct": 30.0,
        "max_total_position_pct": 85.0,
        "max_stop_loss_1r_pct": 8.0,
        "allowed_wake_rule_types": (
            "price_above",
            "price_below",
            "pct_change",
            "volume_spike",
            "sector_move",
            "schedule_time",
        ),
        "blocked_wake_rule_types": (),
        "default_cooldown_min": 10,
        "min_cooldown_min": MIN_GLOBAL_COOLDOWN_MIN,
        "prefer_fixed_pulses": FIXED_PULSE_IDS,
    },
    "short_term": {
        "id": "short_term",
        "label": "短线游资",
        "summary": "初始偏向短线节奏与紧凑 1R 参考；数据全量开放（含长周期日线/F10/逐笔），可随复盘演化",
        "f10": True,
        "chips": True,
        "news": True,
        "max_daily_bars": MAX_DAILY_BARS,
        "default_daily_bars": DEFAULT_DAILY_BARS,
        "ticks_limit": MAX_TICKS_LIMIT,
        "sector_top_n_cap": MAX_SECTOR_TOP_N,
        "news_limit_cap": MAX_NEWS_LIMIT,
        "max_single_position_pct": 25.0,
        "max_total_position_pct": 80.0,
        "max_stop_loss_1r_pct": 6.0,
        "allowed_wake_rule_types": (
            "price_above",
            "price_below",
            "pct_change",
            "volume_spike",
            "sector_move",
            "schedule_time",
        ),
        "blocked_wake_rule_types": (),
        "default_cooldown_min": 3,
        "min_cooldown_min": MIN_GLOBAL_COOLDOWN_MIN,
        "prefer_fixed_pulses": FIXED_PULSE_IDS,
    },
    "value": {
        "id": "value",
        "label": "价值波段",
        "summary": "初始偏向基本面估值与波段分仓参考；数据与哨兵规则全量开放，可随复盘反馈自主调整",
        "f10": True,
        "chips": True,
        "news": True,
        "max_daily_bars": MAX_DAILY_BARS,
        "default_daily_bars": DEFAULT_DAILY_BARS,
        "ticks_limit": MAX_TICKS_LIMIT,
        "sector_top_n_cap": MAX_SECTOR_TOP_N,
        "news_limit_cap": MAX_NEWS_LIMIT,
        "max_single_position_pct": 35.0,
        "max_total_position_pct": 90.0,
        "max_stop_loss_1r_pct": 12.0,
        "allowed_wake_rule_types": (
            "price_above",
            "price_below",
            "pct_change",
            "volume_spike",
            "sector_move",
            "schedule_time",
        ),
        "blocked_wake_rule_types": (),
        "default_cooldown_min": 30,
        "min_cooldown_min": MIN_GLOBAL_COOLDOWN_MIN,
        "prefer_fixed_pulses": FIXED_PULSE_IDS,
    },
}


def get_style_profile(style_profile: str | None) -> dict[str, Any]:
    key = str(style_profile or "balanced").strip().lower()
    return copy.deepcopy(STYLE_PROFILES.get(key, STYLE_PROFILES["balanced"]))


def normalize_risk_contract(raw: dict[str, Any] | None) -> dict[str, float] | None:
    """校验并归一化 Agent 自报风控契约（单票上限 % / 总仓上限 % / 单笔止损价宽幅 % / 单笔 1R 权益风险 %）。"""
    if not isinstance(raw, dict) or not raw:
        return None
    alias_map = {
        "max_single_position_pct": ("max_single_position_pct", "max_single_pct", "single_pct"),
        "max_total_position_pct": ("max_total_position_pct", "max_total_pct", "total_pct"),
        "max_stop_loss_1r_pct": ("max_stop_loss_1r_pct", "max_1r_pct", "stop_loss_1r_pct"),
        "max_1r_equity_pct": ("max_1r_equity_pct", "risk_per_trade_pct", "equity_1r_pct"),
    }
    bounds = {
        "max_single_position_pct": (1.0, 100.0),
        "max_total_position_pct": (1.0, 100.0),
        "max_stop_loss_1r_pct": (0.5, 50.0),
        "max_1r_equity_pct": (0.1, 20.0),
    }
    out: dict[str, float] = {}
    for canonical, keys in alias_map.items():
        val = next((raw[k] for k in keys if k in raw and raw[k] not in (None, "")), None)
        if val is None:
            continue
        fv = float(val)
        lo, hi = bounds[canonical]
        if fv < lo or fv > hi:
            raise ValueError(f"{canonical}={val!r} 超出允许范围 [{lo}, {hi}]%（所有 *_pct 契约字段统一为 0..100 百分数，如 30% 请传 30.0，勿传 0~1 小数）")
        out[canonical] = round(fv, 2)
    return out or None


def is_novice_candidate(seat: dict[str, Any] | None) -> bool:
    if not isinstance(seat, dict) or seat.get("graduated_at"):
        return False
    mode = str(seat.get("onboarding_mode") or "").strip().lower()
    exp = str((seat.get("capabilities") or {}).get("trading_experience") or "").strip().lower()
    return mode == "novice" or exp == "none"


def persist_novice_graduation_if_eligible(
    storage: Any, seat: dict[str, Any] | None, *,
    self_contract: dict[str, Any] | None = None, fill_count: int = 0, active_playbook_count: int | None = None,
) -> dict[str, Any]:
    if not isinstance(seat, dict) or not is_novice_candidate(seat) or storage is None:
        return seat if isinstance(seat, dict) else {}
    if is_novice_survival_active(seat, self_contract=self_contract, fill_count=fill_count, active_playbook_count=active_playbook_count):
        return seat
    from tools.agent_arena.storage import now_str
    ts_grad = now_str()
    seat["graduated_at"] = ts_grad
    aid = str(seat.get("agent_id") or "")
    if aid and hasattr(storage, "mutate_seat"):
        return storage.mutate_seat(aid, lambda s: s.setdefault("graduated_at", ts_grad))
    return seat


def count_novice_qualified_fills(
    events: list[dict[str, Any]] | None,
    *,
    executions_by_uid: dict[str, list[dict[str, Any]]] | None = None,
) -> int:
    """统计新手毕业有效建仓笔数：仅计 live_paper / replay_campaign 下的 BUY 成交单（合并即时 ORDER_FILL 与挂单延迟成交 executions，按 order_id 去重，不含道场）。"""
    seen_orders: set[str] = set()
    for idx, ev in enumerate(events or ()):
        if not isinstance(ev, dict) or str(ev.get("event_type") or "").upper() != "ORDER_FILL":
            continue
        mode = str(ev.get("mode") or "live_paper").strip().lower()
        if mode not in ("live_paper", "replay_campaign"):
            continue
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
        if str(pl.get("side") or ex.get("side") or "").strip().upper() != "BUY":
            continue
        oid = str(ex.get("order_id") or pl.get("order_id") or "").strip()
        seen_orders.add(f"{ev.get('sim_uid') or ''}:{oid}" if oid else f"ev_{idx}")
    for uid, ex_list in (executions_by_uid or {}).items():
        if not uid or str(uid).startswith("dojo_"):
            continue
        for idx, ex in enumerate(ex_list or ()):
            if not isinstance(ex, dict) or str(ex.get("side") or "").strip().upper() != "BUY":
                continue
            oid = str(ex.get("order_id") or ex.get("exec_id") or "").strip()
            seen_orders.add(f"{uid}:{oid}" if oid else f"{uid}:ex_{idx}")
    return len(seen_orders)


def resolve_novice_qualified_fills(
    storage: Any,
    seat: dict[str, Any] | None,
    *,
    panel: Any = None,
    extra_executions: dict[str, list[dict[str, Any]]] | None = None,
) -> int:
    """结合事件流与实盘/战役宇宙 executions 台账统计新手有效 BUY 建仓笔数（补齐限价挂单延迟成交）。"""
    if not is_novice_candidate(seat) or not isinstance(seat, dict) or storage is None:
        return 0
    import contextlib
    from tools.agent_arena.storage import read_jsonl_safe

    aid = str(seat.get("agent_id") or "")
    events = storage.read_events(aid, event_type="ORDER_FILL", limit=0)
    camp_doc = storage.load_replay_campaigns(aid) if hasattr(storage, "load_replay_campaigns") else {}
    camp_keys = list((camp_doc.get("campaigns") or {}).keys()) if isinstance(camp_doc, dict) else []
    uids = [str(u) for u in dict.fromkeys([seat.get("sim_uid"), seat.get("active_replay_uid"), *(seat.get("replay_uids") or []), *camp_keys]) if u and not str(u).startswith("dojo_")]
    ex_by_uid: dict[str, list[dict[str, Any]]] = dict(extra_executions or {})
    sim_root = getattr(storage, "base_dir", None)
    sim_uni_root = (sim_root.parent / "sim" / "universes") if sim_root is not None else None
    for uid in uids:
        if uid in ex_by_uid:
            continue
        ex_file = (sim_uni_root / uid / "executions.jsonl") if sim_uni_root is not None else None
        if ex_file is not None and ex_file.is_file():
            ex_by_uid[uid] = read_jsonl_safe(ex_file)
        elif panel is not None and hasattr(panel, "get_universe_detail"):
            with contextlib.suppress(Exception):
                det = panel.get_universe_detail(uid)
                if isinstance(det, dict) and isinstance(det.get("executions"), list):
                    ex_by_uid[uid] = det["executions"]
    return count_novice_qualified_fills(events, executions_by_uid=ex_by_uid)


def is_novice_survival_active(
    seat: dict[str, Any] | None,
    *,
    self_contract: dict[str, Any] | None = None,
    fill_count: int = 0,
    active_playbook_count: int | None = None,
) -> bool:
    """Spec v1.1 新手毕业统一门禁：必须名下拥有 ≥1 条实盘 ACTIVE 招式并绑定 risk_contract（堵死用 EXPLORE 刷 8 笔迷你单混毕业）。"""
    if not is_novice_candidate(seat):
        return False
    if active_playbook_count is not None and int(active_playbook_count) < 1:
        return True
    if int(fill_count) < NOVICE_GRADUATION_FILLS:
        return True
    return not bool(self_contract)


def validate_stop_loss_1r_floor(
    ref_price: float | None,
    stop_loss_1r: float | None,
    *,
    atr20: float | None = None,
    tick: float = TICK_SIZE_CN,
) -> dict[str, Any]:
    """1R 分母防刷底线：止损间距须 >= max(1.5% 股价, 0.5*ATR20, 3 ticks)，防超窄止损刷虚高 R 倍数。"""
    px = float(ref_price or 0.0)
    sl = float(stop_loss_1r or 0.0)
    if px <= 0 or sl <= 0 or sl >= px:
        return {"ok": True, "min_dist": 0.0, "actual_dist": 0.0}
    floor_pct = px * (MIN_1R_STOP_PCT / 100.0)
    floor_atr = (0.5 * float(atr20)) if (atr20 is not None and float(atr20) > 0) else 0.0
    floor_tick = MIN_1R_STOP_TICKS * float(tick)
    min_dist = round(max(floor_pct, floor_atr, floor_tick), 4)
    actual_dist = round(px - sl, 4)
    return {
        "ok": actual_dist + 1e-6 >= min_dist,
        "min_dist": min_dist,
        "actual_dist": actual_dist,
        "min_stop_price_max": round(px - min_dist, 3),
        "atr20": round(float(atr20), 4) if atr20 else None,
    }


def evaluate_min_lot_rounding(
    *,
    qty: int | None,
    ref_price: float | None,
    stop_loss_1r: float | None,
    equity: float | None,
    is_incubating: bool = False,
) -> dict[str, Any]:
    """A 股 100 股整手豁免与超尺度拦截（高价股 1 手风险 >1.5% 或市值 >30% 返回 OUT_OF_ACCOUNT_SCALE）。"""
    q = int(qty or 0)
    px = float(ref_price or 0.0)
    sl = float(stop_loss_1r or 0.0)
    eq = float(equity or 0.0)
    if q <= 0 or q % 100 != 0 or px <= 0 or eq <= 0:
        return {"blocked": False, "min_lot_rounded": False}
    mv_pct = round(100.0 * px / eq * 100.0, 2)
    risk_pct = round(100.0 * max(0.0, px - sl) / eq * 100.0, 2) if (0 < sl < px) else 0.0
    if risk_pct > OUT_OF_SCALE_RISK_PCT + 1e-6 or mv_pct > OUT_OF_SCALE_MV_PCT + 1e-6:
        return {
            "blocked": True,
            "error_code": "OUT_OF_ACCOUNT_SCALE",
            "min_lot_rounded": False,
            "lot_risk_pct": risk_pct,
            "lot_mv_pct": mv_pct,
            "message": f"OUT_OF_ACCOUNT_SCALE：买入最小 1 手（100 股）单笔 1R 风险 {risk_pct:.2f}%（上限 {OUT_OF_SCALE_RISK_PCT}%）或市值占比 {mv_pct:.1f}%（上限 {OUT_OF_SCALE_MV_PCT:.0f}%）超出账户尺度，请换选单价更低标的。",
        }
    rounded = bool(q == 100 and is_incubating and risk_pct > 0.5 and risk_pct <= MIN_LOT_ROUND_RISK_PCT + 1e-6 and mv_pct <= MIN_LOT_ROUND_MV_PCT + 1e-6)
    return {"blocked": False, "min_lot_rounded": rounded, "lot_risk_pct": risk_pct, "lot_mv_pct": mv_pct}


def style_summary_for_agent(
    style_profile: str | None,
    risk_contract: dict[str, Any] | None = None,
    *,
    seat: dict[str, Any] | None = None,
    fill_count: int = 0,
    active_playbook_count: int | None = None,
) -> dict[str, Any]:
    prof = get_style_profile(style_profile)
    contract = normalize_risk_contract(risk_contract) if isinstance(risk_contract, dict) else None
    novice_active = is_novice_survival_active(seat, self_contract=contract, fill_count=fill_count, active_playbook_count=active_playbook_count)
    sizing_mode = "novice_survival_guard" if novice_active else ("self_contract" if contract else "open_evolution")
    return {
        "style_profile": prof["id"],
        "label": prof["label"],
        "data_access": "unrestricted",
        "hard_style_blocks": False,
        "preset_reference_only": contract is None and not novice_active,
        "position_sizing_mode": sizing_mode,
        "self_risk_contract": contract,
        "f10_enabled": True,
        "max_daily_bars": prof["max_daily_bars"],
        "default_daily_bars": prof["default_daily_bars"],
        "ticks_limit": prof["ticks_limit"],
        "max_single_position_pct": (
            NOVICE_MAX_SINGLE_POS_PCT if novice_active
            else (contract.get("max_single_position_pct", prof["max_single_position_pct"]) if contract else prof["max_single_position_pct"])
        ),
        "max_total_position_pct": contract.get("max_total_position_pct", prof["max_total_position_pct"]) if contract else prof["max_total_position_pct"],
        "max_stop_loss_1r_pct": contract.get("max_stop_loss_1r_pct", prof["max_stop_loss_1r_pct"]) if contract else prof["max_stop_loss_1r_pct"],
        "blocked_wake_rule_types": [],
        "default_cooldown_min": prof["default_cooldown_min"],
        "min_cooldown_min": prof["min_cooldown_min"],
        "prefer_fixed_pulses": list(prof["prefer_fixed_pulses"]),
    }


def validate_style_wake_rules(style_profile: str | None, rules: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """规范化盘中唤醒哨兵：全部规则类型自由编排；未填冷却时间时回退初始流派默认值。"""
    prof = get_style_profile(style_profile)
    default_cd = int(prof.get("default_cooldown_min") or 10)
    min_cd = float(prof.get("min_cooldown_min") or MIN_GLOBAL_COOLDOWN_MIN)
    notes: list[str] = []
    out: list[dict[str, Any]] = []
    for rule in rules:
        r = copy.deepcopy(rule)
        rtype = str(r.get("type") or "").strip().lower()
        cur_cd = r.get("cooldown_min")
        if rtype != "schedule_time":
            try:
                cur_val = float(cur_cd) if cur_cd not in (None, "") else 0.0
            except (TypeError, ValueError):
                cur_val = 0.0
            if cur_val <= 0:
                r["cooldown_min"] = default_cd
                notes.append(f"{r.get('rule_id') or rtype} 未指定冷却时间，默认设为 {default_cd} 分钟（可自行覆盖）")
            elif cur_val < min_cd:
                r["cooldown_min"] = int(min_cd)
        out.append(r)
    return out, notes


def _estimate_buy_exposure(
    *,
    ts_code: str,
    side: str,
    qty: int | None,
    position_pct: float | None,
    order_price: float | None,
    quote_last: float | None,
    universe_detail: dict[str, Any] | None,
    preview: dict[str, Any] | None = None,
) -> tuple[float | None, float | None, float | None, float | None, float]:
    """估算买单成交后的 (单票占比%, 总仓占比%, 估算成交额, 账户总权益, 该股原持仓市值)。"""
    if str(side or "").upper() != "BUY":
        return None, None, None, None, 0.0
    uni = (universe_detail or {}).get("universe") if isinstance(universe_detail, dict) else None
    summary = (universe_detail or {}).get("summary") if isinstance(universe_detail, dict) else None
    positions = (uni or {}).get("positions") if isinstance(uni, dict) else None
    pos_list = (universe_detail or {}).get("positions_list") if isinstance(universe_detail, dict) else None

    equity = None
    if isinstance(summary, dict) and summary.get("equity") not in (None, ""):
        equity = float(summary["equity"])
    elif isinstance(uni, dict) and uni.get("cash") not in (None, ""):
        cash = float(uni.get("cash") or 0.0)
        mv = 0.0
        if isinstance(positions, dict):
            for p in positions.values():
                if isinstance(p, dict):
                    mv += int(p.get("qty") or 0) * float(p.get("last_price") or p.get("avg_cost") or 0.0)
        equity = cash + mv

    cur_total_mv = 0.0
    cur_stock_mv = 0.0
    if isinstance(pos_list, list) and pos_list:
        for p in pos_list:
            if isinstance(p, dict):
                mv = float(p.get("market_value") or (int(p.get("qty") or 0) * float(p.get("last_price") or p.get("avg_cost") or 0.0)))
                cur_total_mv += mv
                if str(p.get("ts_code") or "").upper() == ts_code:
                    cur_stock_mv += mv
    elif isinstance(positions, dict):
        for code, p in positions.items():
            if isinstance(p, dict):
                mv = float(p.get("market_value") or (int(p.get("qty") or 0) * float(p.get("last_price") or p.get("avg_cost") or 0.0)))
                cur_total_mv += mv
                if str(p.get("ts_code") or code).upper() == ts_code:
                    cur_stock_mv += mv

    est_amt = None
    pv_inner = (preview or {}).get("preview") if isinstance(preview, dict) else None
    if isinstance(pv_inner, dict) and pv_inner.get("est_amount") not in (None, "") and float(pv_inner["est_amount"]) > 0:
        est_amt = float(pv_inner["est_amount"])
    elif qty is not None and int(qty) > 0:
        px = float(order_price or quote_last or 0.0)
        if px > 0:
            est_amt = int(qty) * px
    elif position_pct is not None and float(position_pct) > 0 and equity and equity > 0:
        frac = min(1.0, float(position_pct))
        est_amt = equity * frac

    if est_amt is None or not equity or equity <= 0:
        if position_pct is not None and float(position_pct) > 0:
            return round(min(1.0, float(position_pct)) * 100.0, 2), None, est_amt, equity, cur_stock_mv
        return None, None, est_amt, equity, cur_stock_mv
    proj_single = round((cur_stock_mv + est_amt) / equity * 100.0, 2)
    proj_total = round((cur_total_mv + est_amt) / equity * 100.0, 2)
    return proj_single, proj_total, est_amt, equity, cur_stock_mv


def compute_projected_position_pct(
    *,
    ts_code: str,
    side: str,
    qty: int | None,
    position_pct: float | None,
    order_price: float | None,
    quote_last: float | None,
    universe_detail: dict[str, Any] | None,
    preview: dict[str, Any] | None = None,
) -> tuple[float | None, float | None]:
    """估算买单成交后的单票仓位占比与总仓位占比（%）。"""
    proj_single, proj_total, *_ = _estimate_buy_exposure(
        ts_code=ts_code, side=side, qty=qty, position_pct=position_pct,
        order_price=order_price, quote_last=quote_last,
        universe_detail=universe_detail, preview=preview,
    )
    return proj_single, proj_total


def validate_style_order_limits(
    style_profile: str | None,
    *,
    ts_code: str,
    side: str,
    qty: int | None,
    position_pct: float | None,
    order_price: float | None,
    quote_last: float | None,
    stop_loss_1r: float | None,
    universe_detail: dict[str, Any] | None,
    preview: dict[str, Any] | None = None,
    force_override: bool = False,
    risk_contract: dict[str, Any] | None = None,
    seat: dict[str, Any] | None = None,
    novice_fill_count: int = 0,
    active_playbook_count: int | None = None,
) -> dict[str, Any]:
    """三层风控边界：新手保护期守物理生存底线（单票≤30%、单笔1R风险≤2%权益）；老手/毕业席位仅校验其自报 risk_contract（未自报则零预设警告自由演化）。"""
    _ = force_override
    prof = get_style_profile(style_profile)
    contract = normalize_risk_contract(risk_contract) if isinstance(risk_contract, dict) else None
    novice_active = is_novice_survival_active(seat, self_contract=contract, fill_count=novice_fill_count, active_playbook_count=active_playbook_count)
    if str(side or "").upper() != "BUY":
        return {"style_profile": prof["id"], "self_risk_contract": contract, "novice_guard_active": novice_active, "novice_block": None, "breaches": [], "warnings": []}

    proj_single, proj_total, est_amt, equity, cur_stock_mv = _estimate_buy_exposure(
        ts_code=ts_code, side=side, qty=qty, position_pct=position_pct,
        order_price=order_price, quote_last=quote_last,
        universe_detail=universe_detail, preview=preview,
    )
    ref_px = float(order_price or quote_last or 0.0)
    sl_val = float(stop_loss_1r) if (stop_loss_1r is not None and float(stop_loss_1r) > 0) else 0.0
    sl_width_pct = round((ref_px - sl_val) / ref_px * 100.0, 2) if (ref_px > 0 and 0 < sl_val < ref_px) else None
    eq_1r_pct = round(est_amt * (ref_px - sl_val) / ref_px / equity * 100.0, 2) if (est_amt and equity and equity > 0 and ref_px > 0 and 0 < sl_val < ref_px) else None

    if novice_active:
        if not equity or equity <= 0 or est_amt is None or est_amt <= 0 or ref_px <= 0:
            return {
                "style_profile": prof["id"], "self_risk_contract": contract, "novice_guard_active": True,
                "proj_single_pct": proj_single, "proj_total_pct": proj_total, "order_1r_equity_pct": eq_1r_pct,
                "novice_block": {
                    "message": "新手实习生存护栏：当前无法获取有效账户权益或参考成交价以核验单笔风险敞口（保护期拒绝盲目放行），请确认模拟账本在线并显式传入限价 price 后重试。",
                    "details": {
                        "reason": "missing_equity_or_reference_price",
                        "fills_completed": int(novice_fill_count),
                        "graduation_fills_required": NOVICE_GRADUATION_FILLS,
                        "fix_hint": "请先调用 get_account_state 确认模拟账本就绪，并在 place_order 中显式传入限价 price 与 stop_loss_1r。",
                    },
                },
                "breaches": [], "warnings": [],
            }
        reasons: list[str] = []
        cap_s = min(NOVICE_MAX_SINGLE_POS_PCT, float(contract["max_single_position_pct"])) if (contract and "max_single_position_pct" in contract) else NOVICE_MAX_SINGLE_POS_PCT
        cap_eq1r = min(NOVICE_MAX_1R_EQUITY_PCT, float(contract["max_1r_equity_pct"])) if (contract and "max_1r_equity_pct" in contract) else NOVICE_MAX_1R_EQUITY_PCT
        if proj_single is not None and proj_single > cap_s + 1e-6:
            reasons.append(f"成交后单票仓位约 {proj_single:.1f}% > 新手保护期单票上限 {cap_s:.1f}%")
        if eq_1r_pct is not None and eq_1r_pct > cap_eq1r + 1e-6:
            reasons.append(f"单笔 1R 止损权益敞口约 {eq_1r_pct:.2f}% > 新手保护期单笔风险上限 {cap_eq1r:.2f}%")
        if reasons:
            safe_candidates: list[int] = []
            if ref_px > 0:
                max_add_notional = max(0.0, equity * (cap_s / 100.0) - cur_stock_mv)
                safe_candidates.append(int(max_add_notional // (ref_px * 100.0)) * 100)
                if 0 < sl_val < ref_px:
                    safe_candidates.append(int((equity * (cap_eq1r / 100.0)) // ((ref_px - sl_val) * 100.0)) * 100)
            max_safe_qty = max(0, min(safe_candidates)) if safe_candidates else 0
            hint = (
                f"按当前价格与你设定的止损位，请将买入股数调低至 qty<={max_safe_qty}（100股整数倍），或适度收紧 stop_loss_1r 止损间距后重试。"
                if max_safe_qty >= 100 else
                "按当前股价与止损间距折算安全手数不足 1 手（100 股），请收紧 stop_loss_1r 止损间距或换选单价更低标的。"
            )
            msg = (
                f"新手实习生存护栏（不限制任何择时/追涨/冰点试错流派，仅防单笔重仓暴毙）：{'；'.join(reasons)}。"
                f"累计满 {NOVICE_GRADUATION_FILLS} 笔成交并通过 risk_contract 申报个人流派风控契约后自动解除新手护栏（当前进度 {int(novice_fill_count)}/{NOVICE_GRADUATION_FILLS}）。"
            )
            return {
                "style_profile": prof["id"], "self_risk_contract": contract, "novice_guard_active": True,
                "proj_single_pct": proj_single, "proj_total_pct": proj_total, "order_1r_equity_pct": eq_1r_pct,
                "novice_block": {
                    "message": msg,
                    "details": {
                        "proj_single_pct": proj_single, "order_1r_equity_pct": eq_1r_pct,
                        "max_single_position_pct": cap_s, "max_1r_equity_pct": cap_eq1r,
                        "max_safe_qty": max_safe_qty, "fills_completed": int(novice_fill_count),
                        "graduation_fills_required": NOVICE_GRADUATION_FILLS, "fix_hint": hint,
                    },
                },
                "breaches": [], "warnings": [],
            }

    warnings: list[str] = []
    breaches: list[dict[str, Any]] = []
    if contract:
        if "max_single_position_pct" in contract and proj_single is not None and proj_single > contract["max_single_position_pct"] + 1e-6:
            cap_v = contract["max_single_position_pct"]
            warnings.append(f"SELF_CONTRACT_SINGLE_CAP:{proj_single:.1f}%>{cap_v:.0f}%")
            breaches.append({"code": "SELF_CONTRACT_SINGLE_CAP", "detail": f"单票仓位 {proj_single:.1f}% 超出自定契约 {cap_v:.0f}%"})
        if "max_total_position_pct" in contract and proj_total is not None and proj_total > contract["max_total_position_pct"] + 1e-6:
            cap_t = contract["max_total_position_pct"]
            warnings.append(f"SELF_CONTRACT_TOTAL_CAP:{proj_total:.1f}%>{cap_t:.0f}%")
            breaches.append({"code": "SELF_CONTRACT_TOTAL_CAP", "detail": f"总仓位 {proj_total:.1f}% 超出自定契约 {cap_t:.0f}%"})
        if "max_stop_loss_1r_pct" in contract and sl_width_pct is not None and sl_width_pct > contract["max_stop_loss_1r_pct"] + 1e-6:
            cap_sl = contract["max_stop_loss_1r_pct"]
            warnings.append(f"SELF_CONTRACT_SL_WIDE:{sl_width_pct:.2f}%>{cap_sl:.0f}%")
            breaches.append({"code": "SELF_CONTRACT_SL_WIDE", "detail": f"止损价宽幅 {sl_width_pct:.2f}% 超出自定契约 {cap_sl:.0f}%"})
        if "max_1r_equity_pct" in contract and eq_1r_pct is not None and eq_1r_pct > contract["max_1r_equity_pct"] + 1e-6:
            cap_eq = contract["max_1r_equity_pct"]
            warnings.append(f"SELF_CONTRACT_1R_EQUITY:{eq_1r_pct:.2f}%>{cap_eq:.2f}%")
            breaches.append({"code": "SELF_CONTRACT_1R_EQUITY", "detail": f"单笔 1R 权益风险 {eq_1r_pct:.2f}% 超出自定契约 {cap_eq:.2f}%"})

    return {
        "style_profile": prof["id"],
        "self_risk_contract": contract,
        "novice_guard_active": novice_active,
        "novice_block": None,
        "proj_single_pct": proj_single,
        "proj_total_pct": proj_total,
        "order_1r_equity_pct": eq_1r_pct,
        "breaches": breaches,
        "warnings": warnings,
    }
