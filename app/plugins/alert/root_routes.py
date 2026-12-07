# -*- coding: utf-8 -*-
"""alert 插件根路径兼容路由（/alert_todo.json, /alert_plan.json, /alerts, /push_types.json，批 4 迁入）。"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter

from app.shared.holdings import (
    label_stale as _label_stale,
    paper_holdings_view as _paper_holdings_view,
    prev_close as _prev_close,
    quote_of as _quote_of,
    quotes_for as _quotes_for,
    resolve_holdings as _resolve_holdings,
    stop_distance_state as _stop_distance_state,
    trade_mode as _trade_mode,
    worst_severity as _worst,
)
from app.shared.panel_io import (
    name_index as _name_index,
    name_of as _name_of,
    read_panel as _panel,
    read_panel_or_404 as _panel_or_404,
    read_state as _state,
)
from app.shared.values import fmt_num as _num, is_finite as _finite, now_str as _now, parse_ts as _parse_ts

ALERTS_VERSION = "v1-20260912"

STATE_ENGINE = "engine_state"
STATE_KILL = "kill_switch"

ALERT_NEAR_PCT = 1.0                  # 预案触发价黄档：距线 <1%
ALERT_PNL_STOP_YELLOW_PCT = 10.0      # 持仓止损距离黄档：<10%
ALERT_PNL_STOP_RED_PCT = 5.0          # 持仓止损距离红档：<5%
ALERT_STALE_SECONDS = 900             # 数据源新鲜度阈值
ALERT_FUTURE_TOLERANCE_SECONDS = 60   # 时间戳未来容差

STATE_ORDER = {"RED": 3, "YELLOW": 2, "GREEN": 1, "UNKNOWN": 0}

LABEL_STALE_TRADING_DAYS = 1          # 标签源（positions.json）陈旧阈值
_PUSH_TYPE_KEYS = (
    "ORDER_FILLED", "ORDER_PARTIAL", "ORDER_CANCELLED", "ORDER_REJECTED",
    "SIGNAL_TRIGGERED", "STOP_TRIGGERED", "TAKE_PROFIT_TRIGGERED",
    "DO_T_TRIGGERED", "MODULE_OFF",
)
_PUSH_TYPE_LABELS = {
    "ORDER_FILLED": "买入成交",
    "ORDER_PARTIAL": "部分成交",
    "ORDER_CANCELLED": "撤单",
    "ORDER_REJECTED": "废单",
    "SIGNAL_TRIGGERED": "信号/择机触发",
    "STOP_TRIGGERED": "止损触发",
    "TAKE_PROFIT_TRIGGERED": "止盈触发",
    "DO_T_TRIGGERED": "做T触发",
    "MODULE_OFF": "模块关闭/降级",
    "MODULE_ON": "模块启用",
    "BATCH_CAP_CONFLICT": "批次超单笔上限",
}
_PUSH_EVENT_WHITELIST = (
    "ORDER_FILLED", "ORDER_PARTIAL", "ORDER_CANCELLED", "ORDER_REJECTED",
    "SIGNAL_TRIGGERED", "STOP_TRIGGERED", "TAKE_PROFIT_TRIGGERED",
    "DO_T_TRIGGERED", "MODULE_OFF", "MODULE_ON", "BATCH_CAP_CONFLICT",
    "CHAIN_STEP_FAILED",
)
_PUSH_CHANNEL = {
    "mode": "instant",
    "transport": "qq_bot_api",
    "queue_file": "state/push_queue.jsonl",
    "note": "事件发生即推 QQ（直连官方 API，非轮询排队）；notify 关=仅落盘不推；"
            "落盘队列供审计与失败尾注，不参与投递时序",
    "levels": {"error": "严重告警无条件推（旁路类型白名单）",
               "warn": "受类型白名单约束", "info": "受类型白名单约束"},
}

# 信号来源最小中文映射（旧端 cnSigSource 同表）
_SIG_SOURCE_CN = {"POOL_OVERLAP": "池内买点", "FIVE_DAY": "五日线", "RESONANCE": "共振",
                  "B1B2B3": "通达信选股", "COMMAND_B": "指令B", "MASTER_DIRECT": "主人直指"}


def _pnl_items(holdings: Sequence[Dict[str, Any]], quotes_fn) -> Dict[str, Any]:
    """持仓实时盈亏 + 止损距离（旧端 `_pnl_items_from_holdings` 同字段）。

    与旧端一致：**先按需收集代码再批量取价**（`quotes_fn(need)`），不是全量取。
    """
    need = [h.get("ts_code") for h in holdings if h.get("ts_code")]
    quotes = quotes_fn(need) if need else {}
    out: List[Dict[str, Any]] = []
    states: List[str] = []
    for holding in holdings:
        quote = _quote_of(quotes, holding.get("ts_code"))
        price = float(quote["price"]) if _finite(quote.get("price")) else None
        cost, qty = holding.get("cost_price"), holding.get("qty")
        pnl_amount = pnl_pct = None
        if price is not None and _finite(cost) and _finite(qty):
            pnl_amount = round((price - float(cost)) * float(qty), 2)
            pnl_pct = round((price - float(cost)) / float(cost) * 100.0, 3) if float(cost) else None
        exit_watch = holding.get("exit_watch") or {}
        stops = [lv for lv in (exit_watch.get("trigger_levels") or [])
                 if lv.get("level_type") == "STOP_LOSS" and lv.get("armed") and _finite(lv.get("price"))]
        stop = min(float(lv["price"]) for lv in stops) if stops else None
        state = _stop_distance_state(price, stop)
        states.append(state)
        out.append({"ts_code": holding.get("ts_code"), "name": holding.get("name"),
                    "qty": qty, "cost_price": cost, "price": price,
                    "price_source": quote.get("source") if price is not None else None,
                    "pnl_amount": pnl_amount, "pnl_pct": pnl_pct,
                    "stop_price": stop,
                    "stop_distance_pct": (round((price - stop) / stop * 100.0, 3)
                                          if price is not None and stop else None),
                    "stop_state": state})
    return {"state": _worst(states), "items": out}


def _plan_trigger(price: Optional[float], key_levels: Any, enabled: Any = True) -> Optional[Dict[str, Any]]:
    """单预案触发三态（旧端 `evaluate_plan_trigger`）：判据 = key_levels.stop_loss。"""
    if enabled is False:
        return None
    trigger = (key_levels or {}).get("stop_loss")
    if not _finite(trigger):
        return None
    trigger = float(trigger)
    if not _finite(price) or float(price) <= 0:
        return {"state": "UNKNOWN", "trigger_price": trigger, "triggered": False,
                "inferred_status": None, "distance_pct": None}
    p = float(price)
    if p <= trigger:
        return {"state": "RED", "trigger_price": trigger, "triggered": True,
                "inferred_status": "EXECUTING", "distance_pct": 0.0}
    dist = (p - trigger) / trigger * 100.0
    if dist < ALERT_NEAR_PCT:
        return {"state": "YELLOW", "trigger_price": trigger, "triggered": False,
                "inferred_status": None, "distance_pct": round(dist, 3)}
    return {"state": "GREEN", "trigger_price": trigger, "triggered": False,
            "inferred_status": None, "distance_pct": round(dist, 3)}


def _near_triggers(battle_plan: Optional[Dict[str, Any]], quotes_fn) -> Dict[str, Any]:
    """作战表临近触发（旧端 `build_near_triggers` 同字段）。"""
    if not battle_plan:
        return {"state": "UNKNOWN", "reason": "battle_plan.json 缺失", "items": []}
    ops = battle_plan.get("operations") or []
    need = [o.get("ts_code") for o in ops
            if o.get("enabled") is not False
            and _finite((o.get("key_levels") or {}).get("stop_loss")) and o.get("ts_code")]
    quotes = quotes_fn(need) if need else {}
    items: List[Dict[str, Any]] = []
    states: List[str] = []
    for op in ops:
        key_levels = op.get("key_levels") or {}
        quote = _quote_of(quotes, op.get("ts_code"))
        price = float(quote["price"]) if _finite(quote.get("price")) else None
        result = _plan_trigger(price, key_levels,
                               op.get("enabled") if op.get("enabled") is not None else True)
        if result is None:
            continue
        states.append(result["state"])
        items.append({"ts_code": op.get("ts_code"), "name": op.get("name"),
                      "plan": op.get("plan"), "action_type": op.get("action_type"),
                      "trigger_price": result["trigger_price"], "price": price,
                      "price_source": quote.get("source") if price is not None else None,
                      "distance_pct": result["distance_pct"], "state": result["state"],
                      "triggered": result["triggered"],
                      "inferred_status": result["inferred_status"]})
    return {"state": _worst(states), "items": items}


def _source_health(intraday: Optional[Dict[str, Any]], quote_src: Optional[Dict[str, Any]],
                   now_dt: Optional[datetime] = None) -> Dict[str, Any]:
    """数据源连续降级判定（旧端 `evaluate_source_health` 同阈值同文案）。"""
    now = now_dt or datetime.now()
    subs: List[Dict[str, Any]] = []
    for label, doc, ts_key in (("intraday", intraday, "generated_at"),
                               ("watchlist_quotes", quote_src, "quote_asof")):
        if not doc:
            subs.append({"source": label, "state": "RED", "reason": f"{label}.json 缺失"})
            continue
        meta = doc.get("meta") or {}
        src = str(meta.get("source") or "")
        if "降级" in src:
            subs.append({"source": label, "state": "RED",
                         "reason": f"{label} meta.source 标注降级（{src}）"})
            continue
        ts = _parse_ts(meta.get(ts_key) if label == "intraday" else doc.get(ts_key))
        if ts is None:
            subs.append({"source": label, "state": "YELLOW",
                         "reason": f"{label} 无有效时间戳，新鲜度不可判"})
            continue
        age = (now - ts).total_seconds()
        if age < -ALERT_FUTURE_TOLERANCE_SECONDS:
            subs.append({"source": label, "state": "YELLOW",
                         "reason": f"{label} 时间戳在未来（时钟倒挂或数据异常）：超前 {int(-age)}s >{ALERT_FUTURE_TOLERANCE_SECONDS}s"})
        elif age > ALERT_STALE_SECONDS:
            subs.append({"source": label, "state": "RED",
                         "reason": f"{label} 连续降级：最后刷新 {int(age)}s 前 >{ALERT_STALE_SECONDS}s"})
        else:
            subs.append({"source": label, "state": "GREEN", "reason": f"{label} 新鲜（{int(age)}s 前）"})
    return {"state": _worst([s["state"] for s in subs]), "subs": subs}


def build_alerts(ctx: Any, quotes_fn=None, now_dt: Optional[datetime] = None) -> Dict[str, Any]:
    """全局告警三源合一（旧端 `build_alerts_payload` 同字段）：

    `{version,updated_at,alerts,worst,near_triggers,pnl,source_health,holdings}`。
    三源：①持仓触线 ②买点信号触发（intraday.signals status=TRIGGERED）③数据源连续降级。
    **只读**：内存态装配，绝不写生产 JSON、不改 battle_plan 状态。
    """
    quotes_fn = quotes_fn or (lambda codes: _quotes_for(ctx, codes))
    positions = _panel(ctx, "positions")
    battle_plan = _panel(ctx, "battle_plan")
    intraday = _panel(ctx, "intraday")
    view = _resolve_holdings(ctx, positions)

    holdings = view.get("items") or []
    if view.get("source_missing"):
        pnl = {"state": "UNKNOWN",
               "reason": f"{view.get('source')} 缺失（{view.get('trade_mode')} 模式持仓权威源未生成）",
               "items": []}
    else:
        pnl = _pnl_items(holdings, quotes_fn)

    near = _near_triggers(battle_plan, quotes_fn)
    wq = _panel(ctx, "watchlist_quotes")
    quote_src = ({"quote_asof": wq.get("asof"),
                  "meta": {"source": (wq.get("meta") or {}).get("source")}}
                 if isinstance(wq, dict) else None)
    health = _source_health(intraday, quote_src, now_dt)

    alerts: List[Dict[str, Any]] = []
    for item in pnl.get("items") or []:
        if item["stop_state"] == "RED":
            alerts.append({"level": "RED", "source": "holding_line", "tab": "battle_plan",
                           "ts_code": item["ts_code"], "name": item["name"],
                           "message": f"现价 {_num(item['price'])} 已触/破武装止损线 {_num(item['stop_price'])}"})
        elif item["stop_state"] == "YELLOW":
            alerts.append({"level": "YELLOW", "source": "holding_line", "tab": "battle_plan",
                           "ts_code": item["ts_code"], "name": item["name"],
                           "message": f"现价 {_num(item['price'])} 距止损线 {_num(item['stop_price'])} <{ALERT_PNL_STOP_YELLOW_PCT:.0f}%"})
    for sig in ((intraday or {}).get("signals") or []):
        if sig.get("status") == "TRIGGERED":
            alerts.append({"level": "RED", "source": "signal_fired", "tab": "intraday",
                           "ts_code": sig.get("ts_code"), "name": sig.get("name"),
                           "message": f"买点信号触发 {sig.get('signal_id') or ''} "
                                      f"{_SIG_SOURCE_CN.get(sig.get('source'), sig.get('source') or '')}".strip()})
    if health["state"] != "GREEN":
        for sub in health.get("subs") or []:
            if sub["state"] != "GREEN":
                alerts.append({"level": sub["state"], "source": "source_degrade",
                               "tab": "dashboard", "ts_code": None, "name": None,
                               "message": sub["reason"]})

    return {"version": ALERTS_VERSION,
            "updated_at": (now_dt or datetime.now()).strftime("%Y-%m-%d %H:%M:%S"),
            "alerts": alerts, "worst": _worst([a["level"] for a in alerts]),
            "near_triggers": near, "pnl": pnl, "source_health": health,
            "holdings": {"trade_mode": view.get("trade_mode"),
                         "source": view.get("source"),
                         "source_missing": view.get("source_missing"),
                         "labels_available": view.get("labels_available"),
                         "label_stale": view.get("stale")}}

def build_push_types() -> Dict[str, Any]:
    """推送能力自省（旧端 `api_push_types` 同字段）：常量端点，见模块头注释。"""
    return {"types": list(_PUSH_TYPE_KEYS),
            "labels": dict(_PUSH_TYPE_LABELS),
            "all_whitelist": sorted(_PUSH_EVENT_WHITELIST),
            "channel": dict(_PUSH_CHANNEL)}


def build_alert_plan(ctx: Any) -> Dict[str, Any]:
    """长期预警清单（旧端 `_alert_plan_doc` 同口径）：文件缺失/坏 → **空骨架 + 200**（非 404）。"""
    data = _panel(ctx, "alert_plan_persistent")
    if not isinstance(data, dict) or not isinstance(data.get("plans"), list):
        return {"meta": {"persistent": True, "generated_at": "", "source": "server"},
                "plans": []}
    return data

def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/alert_todo.json")
    def alert_todo_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "alert_todo")

    @router.get("/alert_plan.json")
    def alert_plan_json() -> Dict[str, Any]:
        return build_alert_plan(ctx)

    @router.get("/push_types.json")
    def push_types_json() -> Dict[str, Any]:
        return build_push_types()

    @router.get("/alerts")
    def alerts() -> Dict[str, Any]:
        return build_alerts(ctx)

    return router
