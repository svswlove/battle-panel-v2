# -*- coding: utf-8 -*-
"""alert 插件根路径兼容路由（/alert_todo.json, /alert_plan.json, /alerts, /push_types.json，批 4 迁入）。"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException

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

def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _finite(value: Any) -> bool:
    """旧端 `_finite` 同口径：可转 float 且非 NaN/Inf。"""
    try:
        f = float(value)
        return f == f and abs(f) != float("inf")
    except (TypeError, ValueError):
        return False


def _parse_ts(raw: Any) -> Optional[datetime]:
    """面板 JSON 时间戳（'YYYY-MM-DD HH:MM:SS'）→ datetime；不可解析 → None（不猜新鲜）。"""
    if not raw or not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            return datetime.fromisoformat(raw.strip())
        except ValueError:
            return None


def _worst(states: Sequence[str]) -> str:
    """多档聚合取最差（RED>YELLOW>GREEN>UNKNOWN；UNKNOWN 不遮蔽告警）。"""
    if not states:
        return "UNKNOWN"
    return max(states, key=lambda s: STATE_ORDER.get(s, 0))


def _num(value: Any, digits: int = 2) -> str:
    """告警文案数字格式化（None/非法 → '—'；与旧端 num() 同式）。"""
    if not _finite(value):
        return "—"
    return f"{float(value):.{digits}f}"


# ---------------------------------------------------------------- 只读取数
def _panel(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    """读 panel JSON；缺失/不可读 → None（调用方决定 404 还是降级，不抛穿）。"""
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        return None
    try:
        data = getter(name)
    except Exception:  # noqa: BLE001 - 缺文件/越权一律按「不可得」处理
        return None
    return data if isinstance(data, dict) else None


def _state(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    """读一个引擎状态文件；缺通道/缺文件/坏文件 → None（调用方决定降级口径）。

    只走 `ctx.state_json`（core 正式通道，白名单在 core，本插件不碰路径）。
    老 core 没有该方法时返回 None，**不**退到直读文件——插件读路径一律经 ctx。
    """
    getter = getattr(ctx, "state_json", None)
    if not callable(getter):
        return None
    try:
        data = getter(name)
    except Exception:  # noqa: BLE001 - 缺文件/越权/坏 JSON 一律按「不可得」处理
        return None
    return data if isinstance(data, dict) else None


def _panel_or_404(ctx: Any, name: str) -> Dict[str, Any]:
    """透传类端点：文件缺失 → 404 + detail（任务书 §2.1 口径）。"""
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    try:
        return getter(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="%s.json 不存在：%s" % (name, exc))
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail="%s 未在插件清单声明：%s" % (name, exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail="%s 读取失败：%s" % (name, exc))


def _name_index(ctx: Any) -> Dict[str, str]:
    """代码→名称（`ctx.json_read("stock_names")` 的 `names` 段：6 位码→名称）。"""
    reader = getattr(ctx, "json_read", None)
    if not callable(reader):
        return {}
    try:
        data = reader("stock_names")
    except Exception:  # noqa: BLE001 - 名表不可用不阻断持仓展示
        return {}
    names = data.get("names") if isinstance(data, dict) else None
    return names if isinstance(names, dict) else {}


def _name_of(raw_name: Any, code: Any, name_index: Dict[str, str]) -> str:
    """名称统一出口：显式名 → 名表 → 代码（**真查不到才回退代码**，与旧端同序）。"""
    if raw_name:
        return str(raw_name)
    key = str(code or "")
    hit = name_index.get(key) or name_index.get(key.split(".")[0])
    if hit:
        return str(hit)
    return key


def _prev_close(quote: Dict[str, Any]) -> Optional[float]:
    """由 现价 + 涨跌幅 反推昨收；缺一不可 → None（与旧端 `_prev_close` 同式）。"""
    price, chg = quote.get("price"), quote.get("change_pct")
    if not _finite(price) or not _finite(chg) or (1 + float(chg) / 100.0) == 0:
        return None
    return round(float(price) / (1 + float(chg) / 100.0), 4)


def _quotes_for(ctx: Any, codes: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    """批量实时价（只读）：→ {ts_code | code6: {price, change_pct, open, prev_close, asof, source}}。

    档位与旧端 `_live_quotes_for` 一致：
      ① `watchlist_quotes.json`（tick_feed 每轮全市场快照，零新连接）；
      ② `ctx.quotes`（eltdx 只读行情门面）补未命中票——不可用即静默降级，不编造。
    双键索引（带后缀 + 6 位码），调用方任一形态都能命中。
    """
    out: Dict[str, Dict[str, Any]] = {}
    want = {str(c) for c in (codes or []) if c}
    if not want:
        return out
    want |= {c.split(".")[0] for c in want}

    wq = _panel(ctx, "watchlist_quotes") or {}
    asof = wq.get("asof")
    for code, rec in (wq.get("quotes") or {}).items():
        if not isinstance(rec, dict):
            continue
        if str(code) not in want and str(code).split(".")[0] not in want:
            continue
        if not _finite(rec.get("price")):
            continue
        item = {"price": float(rec["price"]), "change_pct": rec.get("change_pct"),
                "open": rec.get("open"), "prev_close": _prev_close(rec),
                "asof": asof, "source": "watchlist_quotes"}
        out[str(code)] = item
        out[str(code).split(".")[0]] = item

    misses = [c for c in (codes or []) if c and str(c) not in out
              and str(c).split(".")[0] not in out]
    try:
        quotes_facade = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001 - 未声明 quotes 权限/门面不可用 → 只走 watchlist_quotes
        quotes_facade = None
    if misses and quotes_facade is not None:
        for code in misses:
            try:
                glb = quotes_facade.normalize(str(code))
                rec = quotes_facade.depth(glb) if glb else None
            except Exception:  # noqa: BLE001 - 行情源不可达 → 保持降级
                rec = None
            if rec is None:
                continue
            try:
                price = float(getattr(rec, "last_price", 0) or 0)
                pre = float(getattr(rec, "last_close_price", 0) or 0)
                open_px = float(getattr(rec, "open_price", 0) or 0)
            except (TypeError, ValueError):
                continue
            if not _finite(price) or price <= 0:
                continue
            item = {"price": round(price, 3),
                    "change_pct": round((price - pre) / pre * 100, 4) if (_finite(pre) and pre) else None,
                    "open": open_px if _finite(open_px) else None,
                    "prev_close": round(pre, 3) if (_finite(pre) and pre) else None,
                    "asof": _now(), "source": "eltdx:snapshot"}
            out[str(code)] = item
            out[str(code).split(".")[0]] = item
    return out


def _quote_of(quotes: Dict[str, Dict[str, Any]], code: Any) -> Dict[str, Any]:
    """按 ts_code 或 6 位码取值；都无 → 空 dict（调用方按缺价处理）。"""
    key = str(code or "")
    return quotes.get(key) or quotes.get(key.split(".")[0]) or {}


# ---------------------------------------------------------------- 持仓口径统一
def _label_stale(positions: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """positions.json（标签源）时效标注——交易日粒度。

    空 holdings **不算陈旧**（旧端 2026-10-22 同口径：无标签可陈旧 → state=empty，
    避免「陈旧 24 天」这种永远不会转绿的假警报）。
    """
    if not positions:
        return {"state": "missing", "age_seconds": None, "updated_at": None}
    ts = _parse_ts(positions.get("updated_at")) or _parse_ts(
        (positions.get("meta") or {}).get("generated_at"))
    if ts is None:
        return {"state": "unknown", "age_seconds": None, "updated_at": None}
    age_s = (datetime.now() - ts).total_seconds()
    age_days = age_s / 86400.0
    if not (positions.get("holdings") or []):
        return {"state": "empty", "age_seconds": int(age_s), "age_days": round(age_days, 2),
                "updated_at": ts.strftime("%Y-%m-%d %H:%M:%S"),
                "note": "标签源无持仓（holdings 为空）→ 无预案标签可陈旧"}
    state = "stale" if age_days >= LABEL_STALE_TRADING_DAYS else "fresh"
    return {"state": state, "age_seconds": int(age_s),
            "age_days": round(age_days, 2), "updated_at": ts.strftime("%Y-%m-%d %H:%M:%S")}


def _trade_mode(ctx: Any) -> str:
    """当前交易模式（`engine_state.json::trade_mode`，旧端同语义）。

    合法值只有 `live` / `paper`；文件缺失、读不到、值非法 → `live`（旧端
    `mode = trade_mode if trade_mode in ("live", "paper") else "live"` 同款保守默认）。
    只读：走 `ctx.state_json`（契约 §4.5），本函数不写任何文件。
    """
    doc = _state(ctx, STATE_ENGINE) or {}
    mode = str(doc.get("trade_mode") or "")
    return mode if mode in ("live", "paper") else "live"


def _paper_holdings_view(ctx: Any, positions: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """纸面模式的持仓权威源（旧端 `resolve_holdings` 的 paper 分支）。

    旧端读 `engine/state/paper_account.json`；8810 的纸面账本已经搬到 `app/core/paper/`
    （4.1.3b），对外由 `paper` 插件的 `/api/paper_account` 暴露，所以这里**复用同一个
    口子**（`ctx.paper`）而不另建一条读文件的路径 —— 两个端点对同一份账本各说一套
    才是真正的口径分裂。注意：纸面账本是**新账本**（`data/panel_v2/paper/`），
    与旧 8800 的 `engine/state/paper_account.json` 不是同一份数据。

    `source_updated_at` 给 `updated_at`（供 data_asof），`source_trade_date` 给
    `trade_date`（旧端用它判 stale：账本只在成交时写，`updated_at` 不是新鲜度信号）。
    取不到账本 → 空 items + `source_missing=True`（不编造、不回落实盘）。
    """
    name_index = _name_index(ctx)
    doc: Dict[str, Any] = {}
    trade_date: Optional[str] = None
    missing = True
    try:
        svc = ctx.paper                       # 未声明 data.paper → PermissionError
        acct = svc.account_view()
        if isinstance(acct, dict):
            doc = acct
            missing = False
        # trade_date 只在账本本体里（`account()`），`account_view()` 是精简视图不带它。
        # 旧端 paper_account.json 把 trade_date 写在顶层，持仓门的 stale 判据就靠它 ——
        # 这里补取一次，否则 data_basis 永远退到 updated_at，与 8800 不一致。
        raw_acct = svc.account()
        if isinstance(raw_acct, dict):
            trade_date = raw_acct.get("trade_date")
            doc.setdefault("updated_at", raw_acct.get("updated_at"))
    except Exception:  # noqa: BLE001 - 账本不可读 → 按缺失处理，不阻断持仓门
        doc = {}
    raw = doc.get("positions") or {}
    items: List[Dict[str, Any]] = []
    if isinstance(raw, dict):
        pairs = raw.items()
    elif isinstance(raw, list):
        pairs = ((p.get("ts_code") or p.get("code"), p) for p in raw if isinstance(p, dict))
    else:
        pairs = ()
    for code, payload in pairs:
        if not code or not isinstance(payload, dict):
            continue
        qty = payload.get("qty")
        if not _finite(qty) or float(qty or 0) <= 0:
            continue
        items.append({"ts_code": str(code), "name": payload.get("name"),
                      "qty": int(qty), "cost_price": float(payload.get("cost_price") or 0),
                      "plan": None, "exit_watch": None})
    labels: Dict[str, Dict[str, Any]] = {}
    for holding in ((positions or {}).get("holdings") or []):
        code = holding.get("ts_code")
        if code:
            labels[str(code)] = {"plan": holding.get("plan"),
                                 "exit_watch": holding.get("exit_watch"),
                                 "name": holding.get("name")}
    for item in items:
        label = labels.get(item["ts_code"])
        if label:
            item["plan"] = label.get("plan")
            item["exit_watch"] = label.get("exit_watch")
            item["name"] = item.get("name") or label.get("name")
        item["name"] = _name_of(item.get("name"), item["ts_code"], name_index)
    return {"trade_mode": "paper", "source": "paper_account.json",
            "source_file": "paper_account",
            "source_updated_at": doc.get("updated_at"),
            "source_trade_date": trade_date,
            "source_missing": missing, "items": items,
            "labels_available": bool(labels), "stale": _label_stale(positions)}


def _resolve_holdings(ctx: Any, positions: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """持仓标的 + positions.json 标签关联（旧端 `resolve_holdings` 只读复刻）。

    **trade_mode**（2026-10-24 01 修）：旧端读 `engine/state/engine_state.json` 的 `trade_mode`，
    合法值 `live`/`paper`，非法或缺失 → `live`（旧端同款保守默认）。
    原先这里写死 `mode = "live"`，理由是「engine_state.json 不在只读白名单」——
    那个前提已经过时：N2 批次落地了 `ctx.state_json()`（契约 §4.5），本插件 manifest
    已声明 `data.state: ["engine_state", "kill_switch"]`，`build_status` 一直在用。
    写死的后果：`trade_mode=paper` 时持仓门仍读 `real_positions.json`（实盘），
    与旧 8800 的持仓来源、data_basis、data_stale 三处判据全部不一致。
    """
    name_index = _name_index(ctx)
    mode = _trade_mode(ctx)
    if mode == "paper":
        # 纸面模式：权威源换成纸面账本（旧端 `STATE_PAPER_ACCOUNT`）
        return _paper_holdings_view(ctx, positions)
    rp = _panel(ctx, "real_positions")   # None = 文件缺失（与 {} 区分，旧端同口径）
    src_doc = rp or {}
    items: List[Dict[str, Any]] = []
    for row in (src_doc.get("positions") or []):
        if not isinstance(row, dict):
            continue
        if not _finite(row.get("qty")) or float(row.get("qty") or 0) <= 0:
            continue
        code = str(row.get("code") or "")
        if not code:
            continue
        items.append({"ts_code": code, "name": row.get("name"),
                      "qty": int(row.get("qty") or 0),
                      "cost_price": float(row.get("cost_price") or 0),
                      "plan": None, "exit_watch": None})
    source, source_file = "real_positions.json", "real_positions"
    source_missing = rp is None

    labels: Dict[str, Dict[str, Any]] = {}
    for holding in ((positions or {}).get("holdings") or []):
        code = holding.get("ts_code")
        if code:
            labels[str(code)] = {"plan": holding.get("plan"),
                                 "exit_watch": holding.get("exit_watch"),
                                 "name": holding.get("name")}
    for item in items:
        label = labels.get(item["ts_code"])
        if label:
            item["plan"] = label.get("plan")
            item["exit_watch"] = label.get("exit_watch")
            item["name"] = item.get("name") or label.get("name")
        item["name"] = _name_of(item.get("name"), item["ts_code"], name_index)
    return {"trade_mode": mode, "source": source, "source_file": source_file,
            "source_updated_at": src_doc.get("updated_at"),
            "source_trade_date": src_doc.get("trade_date"),
            "source_missing": source_missing, "items": items,
            "labels_available": bool(labels), "stale": _label_stale(positions)}

def _stop_distance_state(price: Any, stop_price: Any) -> str:
    """持仓距止损距离三态（旧端 `evaluate_stop_distance`）。"""
    if not _finite(price) or not _finite(stop_price) or float(stop_price) <= 0 or float(price) <= 0:
        return "UNKNOWN"
    dist = (float(price) - float(stop_price)) / float(stop_price) * 100.0
    if dist < ALERT_PNL_STOP_RED_PCT:
        return "RED"
    if dist < ALERT_PNL_STOP_YELLOW_PCT:
        return "YELLOW"
    return "GREEN"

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
