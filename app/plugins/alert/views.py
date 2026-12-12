# -*- coding: utf-8 -*-
"""alert 插件 · 条件条目格式化、距离徽标、收敛确认与卡片分组（从 backend.py 拆出，零下单依赖）。"""
from __future__ import annotations

import argparse as _ap
import datetime as _dt
from typing import Any, Callable, Dict, List, Optional

from app.shared.plugin_kit import load_sibling_module

AS = load_sibling_module(__file__, __package__ or "", "alert", "schema")
AA = load_sibling_module(__file__, __package__ or "", "alert", "builder")

#: 均线类必须走动态线（阈值随交易日漂移的老坑，2026-11-04 已裁定）
DYNAMIC_REQUIRED = ("LINE_BELOW", "MA_BELOW", "MA_ABOVE")
#: 页面「新增」表单里给的类型顺序（按使用频率，不是枚举顺序）
FORM_TYPE_ORDER = ("PRICE_BELOW", "PRICE_ABOVE", "CHANGE_PCT", "REVERSE_T_DEVIATION",
                   "LINE_BELOW", "MA_BELOW",
                   "MA_ABOVE", "PULLBACK_MA", "PULLBACK_KEYK", "PRICE_TOUCH_HOLD",
                   "LINE_TOUCH_HOLD", "INDEX_PCT_BELOW", "INDEX_PRICE_BELOW",
                   "AMV_LEVEL_BELOW", "AMV_MA_GAP_BELOW", "BREADTH_UP_BELOW")


def _level_for(p: Dict[str, Any], t0: Dict[str, Any], focus: Dict[Any, Any]) -> Any:
    """这条预警对应的「防线价」：动态线取当日线值，固定价取存下的档位价。

    优先级：关注池当日线值 → 建条时存的档位价 → 条件阈值 → 内核上一轮算出的线值。
    最后一级很关键：白线/黄线在关注池里未必有档（只有 11 条 WHITE），但内核每轮都会算，
    不拿它兜底就会出现「白线」后面光秃秃没有距离。
    """
    code = str(t0.get("code") or "")
    kind = AS.kind_of(p)
    spec = p.get("spec") or {}
    cand = None
    if kind == "LINE_BELOW":
        lt = "WHITE" if str(t0.get("line")) == "white" else ("YELLOW" if str(t0.get("line")) == "yellow" else "")
        cand = focus.get((code, lt)) or p.get("level_price")
    elif kind == "PULLBACK_MA":
        rk = str(spec.get("resolved_kind") or "")
        lt = "WHITE" if rk == "white" else ("YELLOW" if rk == "yellow" else "")
        cand = focus.get((code, lt)) or p.get("level_price")
    elif kind == "PULLBACK_KEYK":
        rk = str(spec.get("resolved_kind") or "")
        lt = "EK_CLOSE" if rk == "ek_close" else ("EK_OPEN" if rk == "ek_open" else "")
        cand = focus.get((code, lt)) or p.get("level_price")
    else:
        lp = p.get("level_price")
        if isinstance(lp, (int, float)) and lp > 0:
            cand = lp
        else:
            v = t0.get("value")
            if isinstance(v, (int, float)) and v > 0:
                cand = v
    if isinstance(cand, (int, float)) and cand > 0:
        return float(cand)
    le = (p.get("last_eval") or {}).get("level")
    if isinstance(le, (int, float)) and le > 0:
        return float(le)
    return None


def _badge(p: Dict[str, Any], t0: Dict[str, Any], quotes: Dict[str, Any],
           focus: Dict[Any, Any], index_pct_fn: Optional[Callable[[str], Any]] = None) -> Dict[str, Any]:
    """徽标文案 = 防线名 + 当前距离（不外露阀值数字）。

    - 价格/线类：(现价 - 防线价) / 防线价 × 100，正数=在防线上方；
    - 涨跌幅类：直接给当前涨跌幅（它本身就是百分比），如「跌幅 -3.0%」；
    - 取不到行情/防线价：只给防线名，不编数字。
    """
    kind = AS.kind_of(p)
    code = str(t0.get("code") or "")
    tag = str(p.get("level_tag") or "")
    if not tag:
        tag = AA.TYPE_CN.get(kind, kind)
    q = quotes.get(code) or {}

    if kind == "CHANGE_PCT":
        v = q.get("change_pct")
        return {"text": f"{tag} {float(v):+.1f}%" if isinstance(v, (int, float)) else tag,
                "dist_pct": v if isinstance(v, (int, float)) else None}
    if kind == "REVERSE_T_DEVIATION":
        v = (p.get("last_eval") or {}).get("price")
        return {"text": f"{tag} {float(v):+.1f}%" if isinstance(v, (int, float)) else tag,
                "dist_pct": round(float(v), 2) if isinstance(v, (int, float)) else None}
    if kind == "INDEX_PCT_BELOW":
        v = index_pct_fn(code) if callable(index_pct_fn) else None
        return {"text": f"{tag} {float(v):+.1f}%" if isinstance(v, (int, float)) else tag,
                "dist_pct": v if isinstance(v, (int, float)) else None}

    price = q.get("price")
    if not isinstance(price, (int, float)):
        price = (p.get("last_eval") or {}).get("price")   # 行情文件缺该票 → 用内核上一轮的现价
    level = _level_for(p, t0, focus)
    if isinstance(price, (int, float)) and isinstance(level, (int, float)) and level > 0:
        dist = (float(price) - float(level)) / float(level) * 100.0
        if abs(dist) < 100:
            return {"text": f"{tag} {dist:+.1f}%", "dist_pct": round(dist, 2)}
    return {"text": tag, "dist_pct": None}


def _plan_name(theme: str, code: str) -> str:
    """从 theme 取股票名（add_alert 生成格式固定为 `{name} …`），取不到回代码。"""
    t = str(theme or "").strip()
    if t:
        head = t.split(" ")[0].strip()
        if head and head != code and len(head) <= 12:
            return head
    return code or "—"


def _delivery_view(p: Dict[str, Any]) -> Dict[str, Any]:
    """命中回执的送达程度（2026-11-07 夏天复核：入队 ≠ 送达）。

    旧记录没有 `status` 时按 ok/msg_id 推断：有 msg_id → 已确认；只 ok → 已入队（不谎报）。
    """
    lh = p.get("last_hit") or {}
    dv = lh.get("delivery") or {}
    exit_ = str(p.get("exit") or AS.EXIT_L2)
    st = AS.delivery_status(dv, exit_)
    ch = dv.get("wake" if exit_ == AS.EXIT_L1 else "qq") or {}
    if not isinstance(ch, dict):
        ch = {}
    return {
        "status": st,
        "status_cn": AS.DELIVERY_CN.get(st, st),
        "msg_id": ch.get("msg_id"),
        "msg_ts": ch.get("msg_ts"),
        "sent_at": ch.get("sent_at"),
        "via": ch.get("via"),
        "ok": ch.get("ok") if ch else None,
        "at": lh.get("ts"),
    }


_LINE_DESC_MAP = {"white": "白线", "yellow": "黄线"}
_PULLBACK_RK_MAP = {"white": "白线", "yellow": "黄线", "ek_close": "动能K上沿", "ek_open": "动能K下沿"}

_METRIC_CN: Dict[str, str] = {
    "stock_price": "股价",
    "stock_low": "最低价",
    "stock_high": "最高价",
    "stock_close": "收盘价",
    "day_low": "当日最低价",
    "price_vs_line": "股价相对线位",
    "line_value": "动态线位",
    "change_pct": "涨跌幅",
    "pct_chg": "涨跌幅",
    "reverse_t_dev": "反T偏离",
    "reverse_t_excess_pct": "反T偏离",
    "index_price": "指数点位",
    "index_pct": "指数涨跌幅",
    "amv": "活跃市值",
    "amv_level": "活跃市值",
    "amv_vs_ma10": "活跃市值距10日线",
    "amv_ma_gap": "活跃市值距10日线",
    "breadth_up": "上涨占比",
    "exec_failure": "执行失败数",
    "zt_total": "涨停家数",
    "zhaban_rate": "炸板率",
}
_OP_CN: Dict[str, str] = {
    "<": "低于",
    "<=": "不高于",
    ">": "高于",
    ">=": "不低于",
    "==": "等于",
    "!=": "不等于",
    "cross_down": "跌破",
    "cross_up": "突破",
}
_COND_LINE_CN: Dict[str, str] = {
    "white": "白线",
    "yellow": "黄线",
    "ma5": "5日均线",
    "ma10": "10日均线",
    "ma20": "20日均线",
    "ma60": "60日均线",
    "ek_open": "动能K下沿",
    "ek_close": "动能K上沿",
}
_PRICE_METRICS = frozenset({"stock_price", "stock_low", "stock_high", "stock_close", "day_low"})
_PCT_METRICS = frozenset({"change_pct", "pct_chg", "reverse_t_dev", "reverse_t_excess_pct", "index_pct", "breadth_up"})
_POINT_METRICS = frozenset({"index_price"})


def _fmt_cond_num(v: Any) -> str:
    try:
        fv = float(v)
        s = f"{fv:.4f}".rstrip("0").rstrip(".")
        return "0" if s in ("", "-0") else s
    except (TypeError, ValueError):
        return ""


def _cond_line_cn(line: Any) -> str:
    s = str(line or "").strip().lower()
    if not s:
        return ""
    if s in _COND_LINE_CN:
        return _COND_LINE_CN[s]
    if s.startswith("ma") and s[2:].isdigit():
        return f"{s[2:]}日均线"
    return ""


def _format_condition_cn(terms: List[Dict[str, Any]]) -> str:
    """将条件列表转成纯中文描述，严禁输出英文下划线字段名。"""
    parts: List[str] = []
    for t in terms or []:
        if not isinstance(t, dict):
            continue
        metric_raw = str(t.get("metric") or "").strip().lower()
        metric_cn = _METRIC_CN.get(metric_raw, "指标")
        op_raw = str(t.get("op") or "").strip().lower()
        op_cn = _OP_CN.get(op_raw, "满足")
        line_cn = _cond_line_cn(t.get("line"))
        val = t.get("value")
        has_num = isinstance(val, (int, float)) and not isinstance(val, bool)
        val_str = _fmt_cond_num(val) if has_num else ""

        if metric_raw == "price_vs_line" and line_cn:
            if not has_num or float(val) == 0.0:
                parts.append(f"股价{op_cn}{line_cn}")
            else:
                parts.append(f"股价相对{line_cn}{op_cn} {val_str}")
            continue

        if line_cn and (not has_num or float(val) == 0.0):
            parts.append(f"{metric_cn}{op_cn}{line_cn}")
            continue

        unit = " 元" if metric_raw in _PRICE_METRICS else (
            "%" if metric_raw in _PCT_METRICS else (
                " 点" if metric_raw in _POINT_METRICS else ""
            )
        )
        if line_cn and val_str:
            parts.append(f"{metric_cn}{op_cn}{line_cn} {val_str}{unit}")
        elif val_str:
            parts.append(f"{metric_cn}{op_cn} {val_str}{unit}")
        elif line_cn:
            parts.append(f"{metric_cn}{op_cn}{line_cn}")
        else:
            parts.append(f"{metric_cn}{op_cn}设定条件")
    return " 且 ".join(parts)


def _fmt_price(v: Any) -> str:
    try:
        return f"{float(v):.3f}"
    except (TypeError, ValueError):
        return str(v or "")


def _line_desc(line: Any) -> str:
    s = str(line or "").strip().lower()
    if s in _LINE_DESC_MAP:
        return _LINE_DESC_MAP[s]
    if s.startswith("ma") and s[2:].isdigit():
        return s.upper()
    return str(line or "")


def _trigger_desc(p: Dict[str, Any], t0: Dict[str, Any], terms: List[Dict[str, Any]]) -> str:
    """生成清晰中文触发方式描述（不改 badge 口径）。"""
    kind = AS.kind_of(p)
    val = t0.get("value")
    op = str(t0.get("op") or "")
    line = t0.get("line")
    dyn = bool(t0.get("dynamic"))

    if kind == "PRICE_BELOW":
        return f"跌破 {_fmt_price(val)} 元" if isinstance(val, (int, float)) else "跌破价位"
    if kind == "PRICE_ABOVE":
        return f"突破 {_fmt_price(val)} 元" if isinstance(val, (int, float)) else "突破价位"
    if kind == "LINE_BELOW":
        ln = _line_desc(line) or "均线"
        if dyn or not isinstance(val, (int, float)) or val <= 0:
            return f"跌破{ln}（动态）"
        return f"跌破{ln} {_fmt_price(val)} 元"
    if kind == "MA_BELOW":
        ln = _line_desc(line) or "MA"
        if dyn or not isinstance(val, (int, float)) or val <= 0:
            return f"跌破 {ln}（动态）"
        return f"跌破 {ln} {_fmt_price(val)} 元"
    if kind == "MA_ABOVE":
        ln = _line_desc(line) or "MA"
        if dyn or not isinstance(val, (int, float)) or val <= 0:
            return f"突破 {ln}（动态）"
        return f"突破 {ln} {_fmt_price(val)} 元"
    if kind == "LINE_TOUCH_HOLD":
        ln = _line_desc(line) or "均线"
        return f"回踩{ln}不破"
    if kind == "PRICE_TOUCH_HOLD":
        base = terms[1].get("value") if len(terms) > 1 and isinstance(terms[1], dict) else val
        return f"回踩 {_fmt_price(base)} 元不破" if isinstance(base, (int, float)) else "回踩价位不破"
    if kind in ("PULLBACK_MA", "PULLBACK_KEYK"):
        rk = str((p.get("spec") or {}).get("resolved_kind") or "")
        rk_cn = _PULLBACK_RK_MAP.get(rk, "均线" if kind == "PULLBACK_MA" else "关键K")
        base = terms[1].get("value") if len(terms) > 1 and isinstance(terms[1], dict) else val
        if isinstance(base, (int, float)) and base > 0:
            return f"回踩{rk_cn}不破（{_fmt_price(base)} 元）"
        return f"回踩{rk_cn}不破"
    if kind == "CHANGE_PCT":
        if isinstance(val, (int, float)):
            av = abs(float(val))
            if op in (">", ">="):
                return f"涨幅触发 +{av:.1f}%"
            if op in ("<", "<="):
                return f"跌幅触发 -{av:.1f}%"
            return f"涨跌幅触发 ±{av:.1f}%"
        return "涨跌幅触发"
    if kind == "REVERSE_T_DEVIATION":
        if isinstance(val, (int, float)):
            return f"反T偏离触发 ≥+{float(val):.1f}%"
        return "反T偏离触发"
    if kind == "INDEX_PCT_BELOW":
        return f"指数跌幅跌破 {float(val):g}%" if isinstance(val, (int, float)) else "指数跌幅触发"
    if kind == "INDEX_PRICE_BELOW":
        return f"指数跌破 {float(val):g} 点" if isinstance(val, (int, float)) else "指数破位触发"
    if kind == "AMV_LEVEL_BELOW":
        return f"AMV 跌破 {float(val):g}" if isinstance(val, (int, float)) else "AMV 触发"
    if kind == "AMV_MA_GAP_BELOW":
        return f"AMV 离 MA10 缺口跌破 {float(val):g}" if isinstance(val, (int, float)) else "AMV 均线缺口触发"
    if kind == "BREADTH_UP_BELOW":
        return f"市场广度跌破 {float(val):g}%" if isinstance(val, (int, float)) else "市场广度触发"
    return str(p.get("theme") or AA.TYPE_CN.get(kind, kind) or "条件触发")


def _expiry_view(p: Dict[str, Any], *, today: Optional[_dt.date] = None) -> Dict[str, Any]:
    """计算创建/过期展示字段（只读派生，不改存储）。"""
    ref_today = today or _dt.date.today()
    created_at = p.get("created_at")
    updated_at = p.get("updated_at")
    created_d = AS.parse_date10(created_at)
    days_elapsed = max(0, (ref_today - created_d).days) if created_d is not None else 0

    raw_ttl = p.get("ttl_days")
    ttl_days = int(raw_ttl) if isinstance(raw_ttl, int) and not isinstance(raw_ttl, bool) else None
    raw_exp = p.get("expires_at")
    exp_d = AS.parse_date10(raw_exp) if raw_exp else None
    expires_at = exp_d.strftime("%Y-%m-%d") if exp_d is not None else None

    if expires_at is None and ttl_days is not None:
        anchor = created_d or ref_today
        exp_d = anchor + _dt.timedelta(days=ttl_days)
        expires_at = exp_d.strftime("%Y-%m-%d")

    days_remaining: Optional[int] = None
    if exp_d is not None:
        days_remaining = (exp_d - ref_today).days
    elif ttl_days is not None:
        days_remaining = ttl_days - days_elapsed

    expired_ttl = bool(days_remaining is not None and days_remaining < 0)
    return {
        "created_at": created_at,
        "updated_at": updated_at,
        "ttl_days": ttl_days,
        "expires_at": expires_at,
        "days_elapsed": days_elapsed,
        "days_remaining": days_remaining,
        "expired_ttl": expired_ttl,
    }


def _describe(p: Dict[str, Any], quotes: Dict[str, Any],
              focus: Dict[Any, Any] = None, *,
              focus_fn: Optional[Callable[[], Dict[Any, Any]]] = None,
              index_pct_fn: Optional[Callable[[str], Any]] = None) -> Dict[str, Any]:
    """条目 → 页面友好形态（**只读整形**，不改存储结构）。"""
    terms = (p.get("condition") or {}).get("terms") or []
    t0 = terms[0] if terms else {}
    code = str(t0.get("code") or "")
    kind = AS.kind_of(p)
    state = str(p.get("state") or "")
    enabled = p.get("enabled") is not False
    # 防线亮灭：还在待命（未触发）才亮；已命中/已过期/已关闭、或关注池已判「跌破」都是不亮
    broken = bool(p.get("broken_since"))
    lit = bool(enabled and state in (AS.PENDING, AS.MONITORING) and not broken)
    eff_focus = focus if focus is not None else (focus_fn() if callable(focus_fn) else {})
    bg = _badge(p, t0, quotes, eff_focus, index_pct_fn=index_pct_fn)
    exp_info = _expiry_view(p)
    out = {
        "dp_id": p.get("dp_id"),
        "theme": p.get("theme"),
        "name": _plan_name(p.get("theme") or "", code),
        "kind": kind,
        "kind_cn": AA.TYPE_CN.get(kind, kind),
        "code": code,
        "metric": t0.get("metric"),
        "op": t0.get("op"),
        "value": t0.get("value"),
        "line": t0.get("line"),
        "dynamic": bool(t0.get("dynamic")),
        "window": p.get("window"),
        "confirm_points": p.get("confirm_points"),
        "exit": p.get("exit"),
        "exit_cn": AS.EXIT_CN.get(str(p.get("exit")), p.get("exit")),
        "source": p.get("source"),
        "source_cn": AS.SOURCE_CN.get(str(p.get("source")), p.get("source")),
        "origin": AS.origin_of(p),
        "origin_cn": AS.ORIGIN_CN.get(AS.origin_of(p), AS.origin_of(p)),
        "notify": AS.notify_allowed(p),
        "enabled": enabled,
        "state": state,
        "state_cn": AS.STATE_CN.get(state, state),
        "state_since": p.get("state_since"),
        "last_hit": p.get("last_hit"),
        "delivery": _delivery_view(p),
        "spec": p.get("spec"),
        "note": p.get("note") or "",
        "quote_covered": bool(code and code in quotes),
        "badge": bg["text"],
        "dist_pct": bg["dist_pct"],
        "prox": None,
        "hot": False,
        "level_tag": p.get("level_tag") or "",
        "close_review": p.get("close_review"),
        "broken": broken,
        "broken_since": p.get("broken_since"),
        "lit": lit,
        "trigger_desc": _trigger_desc(p, t0, terms),
        **exp_info,
    }
    # 靠近防线：5% 内越近越深，1% 内转红（主人 2026-11-07）
    # 只对「还亮着的价格/线类」算；涨跌幅类的数字本身是涨跌幅，不是离防线的距离。
    if lit and kind not in ("CHANGE_PCT", "INDEX_PCT_BELOW"):
        dpv = out.get("dist_pct")
        if isinstance(dpv, (int, float)):
            ad = abs(float(dpv))
            if ad <= 5.0:
                out["prox"] = round(max(0.0, min(1.0, (5.0 - ad) / 4.0)), 2)
                out["hot"] = bool(ad <= 1.0)
    # 收盘确认「回踩不破」→ 徽标尾巴加一个对钩（主人 2026-11-07：收盘后再确认一次）
    cr = p.get("close_review") or {}
    if cr.get("result") == "回踩不破":
        out["badge"] = out["badge"] + " ✓"
        out["held"] = True
    out["condition_text"] = _format_condition_cn(terms)
    return out


def _build_args(payload: Dict[str, Any]) -> _ap.Namespace:
    """HTTP payload → add_alert.build_entry 的入参（缺省与 CLI 对齐）。"""
    return _ap.Namespace(
        confirm=max(1, int(payload.get("confirm") or 1)),
        window=str(payload.get("window") or AA.DEFAULT_WINDOW),
        line=str(payload.get("line") or "white"),
        ma=str(payload.get("ma") or "ma5"),
        dir=str(payload.get("dir") or "up"),
        cross_down=bool(payload.get("cross_down")),
        dynamic=bool(payload.get("dynamic")),
        value=payload.get("value"),
        target=str(payload.get("target") or "auto"),
        ttl_days=payload.get("ttl_days"),
        expires_at=payload.get("expires_at"),
    )


def _review_one(p: Dict[str, Any], quotes: Dict[str, Any], focus: Dict[Any, Any]) -> Any:
    """收盘确认：当天最低碰过防线、收盘又没丢 → 「回踩不破」。

    口径（主人 2026-11-07 定）：
    - 触及：当日最低 ≤ 防线价 + 容差（容差 = max(0.01, 0.1%，同 touch_tolerance）；
    - 不破：收盘（用快照里的最新价，收盘后即收盘价）≥ 防线价；
    - 其余两态：碰了且收在下面 = 跌破；没碰过 = 未触及；缺行情/防线价 = 无数据。
    只给个股写；大盘类（无 low/close）不参与。
    """
    terms = (p.get("condition") or {}).get("terms") or []
    t0 = terms[0] if terms else {}
    code = str(t0.get("code") or "")
    if not code:
        return None
    q = quotes.get(code) or {}
    low = q.get("low")
    close = q.get("price")
    level = _level_for(p, t0, focus)
    base = {"code": code, "low": low, "close": close, "level": level}
    if not isinstance(low, (int, float)) or not isinstance(close, (int, float)) \
            or not isinstance(level, (int, float)) or level <= 0:
        return {**base, "result": "无数据"}
    tol = max(0.01, float(level) * 0.001)
    touched = float(low) <= float(level) + tol
    held = float(close) >= float(level)
    if touched and held:
        res = "回踩不破"
    elif touched and not held:
        res = "跌破"
    else:
        res = "未触及"
    return {**base, "result": res, "touched": touched, "held": held,
            "dist_pct": round((float(close) - float(level)) / float(level) * 100.0, 2)}


def _group_plans(plans: List[Dict[str, Any]], order: Any = None) -> List[Dict[str, Any]]:
    """按标的聚合卡片（2026-11-07 主人要卡片式）。

    排序规则（主人 2026-11-07 04:1x 定）：
    - 手动拖过的顺序（`meta.card_order`）优先，**冻结不改变位置**；
    - 默认：**离防线越近排越前**（取该票所有防线里最近的那道）；算不出距离的（没行情）排最后；
    - 卡片内的徽标**不重排**（按库里条目顺序），否则一冻结就跳位。
    """
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for p in plans:
        key = "__system__" if p.get("exit") == "L1" else (p.get("code") or "__unknown__")
        buckets.setdefault(key, []).append(p)
    groups: List[Dict[str, Any]] = []
    for key, items in buckets.items():
        total = len(items)
        lit = sum(1 for x in items if x["lit"])
        enabled_n = sum(1 for x in items if x["enabled"])
        # 最近一道防线的距离（不管亮着还是已破，都用它；否则一冻结就跳位）
        dists = [abs(float(x["dist_pct"])) for x in items
                 if isinstance(x.get("dist_pct"), (int, float)) and abs(float(x["dist_pct"])) <= 99]
        groups.append({
            "key": key,
            "code": "" if key == "__system__" else key,
            "name": "大盘 / 全A" if key == "__system__" else (items[0].get("name") or key),
            "exit": items[0].get("exit"),
            "plans": items,
            "total": total,
            "lit": lit,
            "push": sum(1 for x in items if x.get("notify")),
            "enabled": enabled_n,
            "frozen": enabled_n == 0,
            "nearest": round(min(dists), 2) if dists else None,
            "last_hit_ts": max([str((x.get("last_hit") or {}).get("ts") or "") for x in items] or [""]),
        })
    idx = {str(k): i for i, k in enumerate(order or []) if isinstance(k, str)}

    def _sk(g: Dict[str, Any]):
        if g["key"] in idx:
            return (0, idx[g["key"]], "", 0.0)
        # 默认：离防线最近的排在前；没行情的（算不出距离）排最后
        if isinstance(g.get("nearest"), (int, float)):
            return (1, 0, "", float(g["nearest"]))
        return (2, 0, g["name"] or "", 0.0)

    groups.sort(key=_sk)
    return groups

