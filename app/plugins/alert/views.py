# -*- coding: utf-8 -*-
"""alert 插件 · 条件条目格式化、距离徽标、收敛确认与卡片分组（从 backend.py 拆出，零下单依赖）。"""
from __future__ import annotations

import argparse as _ap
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
    terms_txt = " ".join(
        f"{t.get('metric')}{t.get('op')}{t.get('value')}"
        + (f"(line={t.get('line')})" if t.get("line") else "")
        for t in terms if isinstance(t, dict))
    out["condition_text"] = terms_txt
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

