# -*- coding: utf-8 -*-
"""tools/agent_arena/style_profiles.py · 初始流派标签参考画像（数据视野与盯盘全开放，支持随复盘自主演化）。"""
from __future__ import annotations

import copy
from typing import Any

FIXED_PULSE_IDS: tuple[str, ...] = ("pulse_0925", "pulse_1440", "pulse_1505")

# 统一技术安全上限：全流派共享同等数据与规则权限，仅作防单次请求过大保护
MAX_DAILY_BARS = 500
DEFAULT_DAILY_BARS = 60
MAX_TICKS_LIMIT = 50
MAX_SECTOR_TOP_N = 50
MAX_NEWS_LIMIT = 50
MIN_GLOBAL_COOLDOWN_MIN = 1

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


def style_summary_for_agent(style_profile: str | None) -> dict[str, Any]:
    prof = get_style_profile(style_profile)
    return {
        "style_profile": prof["id"],
        "label": prof["label"],
        "data_access": "unrestricted",
        "hard_style_blocks": False,
        "f10_enabled": True,
        "max_daily_bars": prof["max_daily_bars"],
        "default_daily_bars": prof["default_daily_bars"],
        "ticks_limit": prof["ticks_limit"],
        "max_single_position_pct": prof["max_single_position_pct"],
        "max_total_position_pct": prof["max_total_position_pct"],
        "max_stop_loss_1r_pct": prof["max_stop_loss_1r_pct"],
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
    if str(side or "").upper() != "BUY":
        return None, None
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
            return round(min(1.0, float(position_pct)) * 100.0, 2), None
        return None, None
    proj_single = round((cur_stock_mv + est_amt) / equity * 100.0, 2)
    proj_total = round((cur_total_mv + est_amt) / equity * 100.0, 2)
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
) -> dict[str, Any]:
    """计算初始流派参考提示（软提醒写入 warnings，不做人为流派硬拒单；真实风控交由 sim AMV 红灯处理）。"""
    prof = get_style_profile(style_profile)
    if str(side or "").upper() != "BUY":
        return {"style_profile": prof["id"], "breaches": [], "warnings": []}

    proj_single, proj_total = compute_projected_position_pct(
        ts_code=ts_code, side=side, qty=qty, position_pct=position_pct,
        order_price=order_price, quote_last=quote_last,
        universe_detail=universe_detail, preview=preview,
    )
    warnings: list[str] = []
    cap_single = float(prof["max_single_position_pct"])
    cap_total = float(prof["max_total_position_pct"])
    cap_sl = float(prof["max_stop_loss_1r_pct"])

    if proj_single is not None and proj_single > cap_single + 1e-6:
        warnings.append(f"STYLE_REF_SINGLE_CAP:{proj_single:.1f}%>{cap_single:.0f}%")
    if proj_total is not None and proj_total > cap_total + 1e-6:
        warnings.append(f"STYLE_REF_TOTAL_CAP:{proj_total:.1f}%>{cap_total:.0f}%")

    ref_px = float(order_price or quote_last or 0.0)
    if ref_px > 0 and stop_loss_1r is not None and 0 < float(stop_loss_1r) < ref_px:
        risk_pct = round((ref_px - float(stop_loss_1r)) / ref_px * 100.0, 2)
        if risk_pct > cap_sl + 1e-6:
            warnings.append(f"STYLE_SL_WIDE:{risk_pct:.2f}%>{cap_sl:.0f}%")

    return {
        "style_profile": prof["id"],
        "proj_single_pct": proj_single,
        "proj_total_pct": proj_total,
        "breaches": [],
        "warnings": warnings,
    }
