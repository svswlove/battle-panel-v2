# -*- coding: utf-8 -*-
"""alert 插件 · 条件条目格式化、距离徽标、收敛确认与卡片分组（从 backend.py 拆出，零下单依赖）。"""
from __future__ import annotations

import argparse as _ap
import datetime as _dt
from typing import Any, Callable, Dict, List, Optional

from app.shared.plugin_kit import load_sibling_module

AS = load_sibling_module(__file__, __package__ or "", "alert", "schema")
AA = load_sibling_module(__file__, __package__ or "", "alert", "builder")

DYNAMIC_REQUIRED = ("LINE_BELOW", "MA_BELOW", "MA_ABOVE")
FORM_TYPE_ORDER = (
    "PRICE_BELOW", "PRICE_ABOVE", "CHANGE_PCT", "REVERSE_T_DEVIATION",
    "LINE_BELOW", "MA_BELOW", "MA_ABOVE", "PULLBACK_MA", "PULLBACK_KEYK",
    "PRICE_TOUCH_HOLD", "LINE_TOUCH_HOLD", "INDEX_PCT_BELOW", "INDEX_PRICE_BELOW",
    "AMV_LEVEL_BELOW", "AMV_MA_GAP_BELOW", "BREADTH_UP_BELOW",
)
_FOCUS_KIND_MAP = {
    "LINE_BELOW": ("line", {"white": "WHITE", "yellow": "YELLOW"}),
    "PULLBACK_MA": ("resolved_kind", {"white": "WHITE", "yellow": "YELLOW"}),
    "PULLBACK_KEYK": ("resolved_kind", {"ek_close": "EK_CLOSE", "ek_open": "EK_OPEN"}),
}
_METRIC_CN: Dict[str, str] = {
    "stock_price": "股价", "stock_low": "最低价", "stock_high": "最高价", "stock_close": "收盘价",
    "day_low": "当日最低价", "price_vs_line": "股价相对线位", "line_value": "动态线位",
    "change_pct": "涨跌幅", "pct_chg": "涨跌幅", "reverse_t_dev": "反T偏离", "reverse_t_excess_pct": "反T偏离",
    "index_price": "指数点位", "index_pct": "指数涨跌幅", "amv": "活跃市值", "amv_level": "活跃市值",
    "amv_vs_ma10": "活跃市值距10日线", "amv_ma_gap": "活跃市值距10日线",
    "breadth_up": "上涨占比", "exec_failure": "执行失败数", "zt_total": "涨停家数", "zhaban_rate": "炸板率",
}
_OP_CN = {"<": "低于", "<=": "不高于", ">": "高于", ">=": "不低于", "==": "等于", "!=": "不等于", "cross_down": "跌破", "cross_up": "突破"}
_COND_LINE_CN = {**AA._PB_KIND_CN, "ma5": "5日均线", "ma10": "10日均线", "ma20": "20日均线", "ma60": "60日均线"}
_PRICE_METRICS = frozenset({"stock_price", "stock_low", "stock_high", "stock_close", "day_low"})
_PCT_METRICS = frozenset({"change_pct", "pct_chg", "reverse_t_dev", "reverse_t_excess_pct", "index_pct", "breadth_up"})
_L1_DESC = {
    "INDEX_PCT_BELOW": ("指数跌幅跌破 {v}%", "指数跌幅触发"), "INDEX_PRICE_BELOW": ("指数跌破 {v} 点", "指数破位触发"),
    "AMV_LEVEL_BELOW": ("AMV 跌破 {v}", "AMV 触发"), "AMV_MA_GAP_BELOW": ("AMV 离 MA10 缺口跌破 {v}", "AMV 均线缺口触发"),
    "BREADTH_UP_BELOW": ("市场广度跌破 {v}%", "市场广度触发"),
}

def _pos_num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None

def _level_for(p: Dict[str, Any], t0: Dict[str, Any], focus: Dict[Any, Any]) -> Any:
    code, kind = str(t0.get("code") or ""), AS.kind_of(p)
    if kind in _FOCUS_KIND_MAP:
        src_key, lt_map = _FOCUS_KIND_MAP[kind]
        raw = t0.get("line") if src_key == "line" else (p.get("spec") or {}).get(src_key)
        cand = focus.get((code, lt_map.get(str(raw or ""), ""))) or p.get("level_price")
    else:
        cand = _pos_num(p.get("level_price")) or _pos_num(t0.get("value"))
    return _pos_num(cand) or _pos_num((p.get("last_eval") or {}).get("level"))

def _pct_badge(tag: str, v: Any, *, do_round: bool = False) -> Dict[str, Any]:
    return {"text": f"{tag} {float(v):+.1f}%", "dist_pct": round(float(v), 2) if do_round else v} if isinstance(v, (int, float)) else {"text": tag, "dist_pct": None}

def _badge(p: Dict[str, Any], t0: Dict[str, Any], quotes: Dict[str, Any],
           focus: Dict[Any, Any], index_pct_fn: Optional[Callable[[str], Any]] = None) -> Dict[str, Any]:
    kind, code = AS.kind_of(p), str(t0.get("code") or "")
    tag, q = str(p.get("level_tag") or "") or AA.TYPE_CN.get(kind, kind), quotes.get(code) or {}
    if kind == "CHANGE_PCT": return _pct_badge(tag, q.get("change_pct"))
    if kind == "REVERSE_T_DEVIATION": return _pct_badge(tag, (p.get("last_eval") or {}).get("price"), do_round=True)
    if kind == "INDEX_PCT_BELOW": return _pct_badge(tag, index_pct_fn(code) if callable(index_pct_fn) else None)
    price = q.get("price") if isinstance(q.get("price"), (int, float)) else (p.get("last_eval") or {}).get("price")
    level = _level_for(p, t0, focus)
    if isinstance(price, (int, float)) and isinstance(level, (int, float)) and level > 0 and abs(dist := (float(price) - float(level)) / float(level) * 100.0) < 100:
        return {"text": f"{tag} {dist:+.1f}%", "dist_pct": round(dist, 2)}
    return {"text": tag, "dist_pct": None}

def _plan_name(theme: str, code: str) -> str:
    head = str(theme or "").strip().split(" ")[0].strip()
    return head if head and head != code and len(head) <= 12 else (code or "—")

def _delivery_view(p: Dict[str, Any]) -> Dict[str, Any]:
    lh = p.get("last_hit") or {}
    dv, exit_ = lh.get("delivery") or {}, str(p.get("exit") or AS.EXIT_L2).upper()
    st = AS.delivery_status(dv, exit_)
    key = ("qq" if isinstance(dv.get("qq"), dict) else "wake") if exit_ == AS.EXIT_L1 else "qq"
    ch = ch if isinstance(ch := dv.get(key), dict) else {}
    return {"status": st, "status_cn": AS.DELIVERY_CN.get(st, st), "msg_id": ch.get("msg_id"), "msg_ts": ch.get("msg_ts"),
            "sent_at": ch.get("sent_at"), "via": ch.get("via"), "ok": ch.get("ok") if ch else None, "at": lh.get("ts")}

def _fmt_cond_num(v: Any) -> str:
    try: s = f"{float(v):.4f}".rstrip("0").rstrip("."); return "0" if s in ("", "-0") else s
    except (TypeError, ValueError): return ""

def _cond_line_cn(line: Any) -> str:
    s = str(line or "").strip().lower()
    return _COND_LINE_CN.get(s) or (f"{s[2:]}日均线" if s.startswith("ma") and s[2:].isdigit() else "")

def _format_condition_cn(terms: List[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for t in terms or []:
        if not isinstance(t, dict): continue
        m_raw = str(t.get("metric") or "").strip().lower()
        m_cn, op_cn, l_cn, val = _METRIC_CN.get(m_raw, "指标"), _OP_CN.get(str(t.get("op") or "").strip().lower(), "满足"), _cond_line_cn(t.get("line")), t.get("value")
        has_num = isinstance(val, (int, float)) and not isinstance(val, bool)
        val_s = _fmt_cond_num(val) if has_num else ""
        if m_raw == "price_vs_line" and l_cn:
            parts.append(f"股价{op_cn}{l_cn}" if (not has_num or float(val) == 0.0) else f"股价相对{l_cn}{op_cn} {val_s}")
        elif l_cn and (not has_num or float(val) == 0.0):
            parts.append(f"{m_cn}{op_cn}{l_cn}")
        else:
            unit = " 元" if m_raw in _PRICE_METRICS else ("%" if m_raw in _PCT_METRICS else (" 点" if m_raw == "index_price" else ""))
            parts.append(f"{m_cn}{op_cn}{f'{l_cn} {val_s}{unit}' if (l_cn and val_s) else (f' {val_s}{unit}' if val_s else (l_cn or '设定条件'))}")
    return " 且 ".join(parts)

def _fmt_price(v: Any) -> str:
    try: return f"{float(v):.3f}"
    except (TypeError, ValueError): return str(v or "")

def _line_desc(line: Any) -> str:
    s = str(line or "").strip().lower()
    return AA.LINE_CN.get(s) or (s.upper() if s.startswith("ma") and s[2:].isdigit() else str(line or ""))

def _trigger_desc(p: Dict[str, Any], t0: Dict[str, Any], terms: List[Dict[str, Any]]) -> str:
    kind, val, op, line, dyn = AS.kind_of(p), t0.get("value"), str(t0.get("op") or ""), t0.get("line"), bool(t0.get("dynamic"))
    is_num = isinstance(val, (int, float))
    if kind in ("PRICE_BELOW", "PRICE_ABOVE"):
        w = "跌破" if kind == "PRICE_BELOW" else "突破"
        return f"{w} {_fmt_price(val)} 元" if is_num else f"{w}价位"
    if kind in ("LINE_BELOW", "MA_BELOW", "MA_ABOVE"):
        ln = _line_desc(line) or ("均线" if kind == "LINE_BELOW" else "MA")
        pre = "跌破" if kind == "LINE_BELOW" else ("跌破 " if kind == "MA_BELOW" else "突破 ")
        return f"{pre}{ln}（动态）" if (dyn or not is_num or val <= 0) else f"{pre}{ln} {_fmt_price(val)} 元"
    if kind == "LINE_TOUCH_HOLD": return f"回踩{_line_desc(line) or '均线'}不破"
    base = terms[1].get("value") if len(terms) > 1 and isinstance(terms[1], dict) else val
    if kind == "PRICE_TOUCH_HOLD":
        return f"回踩 {_fmt_price(base)} 元不破" if isinstance(base, (int, float)) else "回踩价位不破"
    if kind in ("PULLBACK_MA", "PULLBACK_KEYK"):
        rk_cn = AA._PB_KIND_CN.get(str((p.get("spec") or {}).get("resolved_kind") or ""), "均线" if kind == "PULLBACK_MA" else "关键K")
        return f"回踩{rk_cn}不破（{_fmt_price(base)} 元）" if isinstance(base, (int, float)) and base > 0 else f"回踩{rk_cn}不破"
    if kind == "CHANGE_PCT":
        if not is_num: return "涨跌幅触发"
        av = abs(float(val))
        return f"涨幅触发 +{av:.1f}%" if op in (">", ">=") else (f"跌幅触发 -{av:.1f}%" if op in ("<", "<=") else f"涨跌幅触发 ±{av:.1f}%")
    if kind == "REVERSE_T_DEVIATION": return f"反T偏离触发 ≥+{float(val):.1f}%" if is_num else "反T偏离触发"
    if kind in _L1_DESC:
        tpl, fb = _L1_DESC[kind]
        return tpl.format(v=f"{float(val):g}") if is_num else fb
    return str(p.get("theme") or AA.TYPE_CN.get(kind, kind) or "条件触发")

def _expiry_view(p: Dict[str, Any], *, today: Optional[_dt.date] = None) -> Dict[str, Any]:
    ref, created_d = today or _dt.date.today(), AS.parse_date10(p.get("created_at"))
    elapsed: Optional[int] = max(0, (ref - created_d).days) if created_d is not None else None
    raw_ttl = p.get("ttl_days")
    ttl = int(raw_ttl) if isinstance(raw_ttl, int) and not isinstance(raw_ttl, bool) else None
    exp_d = AS.parse_date10(p.get("expires_at")) if p.get("expires_at") else None
    if exp_d is None and ttl is not None: exp_d = (created_d or ref) + _dt.timedelta(days=ttl)
    rem = (exp_d - ref).days if exp_d is not None else ((ttl - (elapsed or 0)) if ttl is not None else None)
    return {"created_at": p.get("created_at"), "updated_at": p.get("updated_at"), "ttl_days": ttl,
            "expires_at": exp_d.strftime("%Y-%m-%d") if exp_d is not None else None,
            "days_elapsed": elapsed, "days_remaining": rem, "expired_ttl": bool(rem is not None and rem < 0)}

def _describe(p: Dict[str, Any], quotes: Dict[str, Any], focus: Dict[Any, Any] = None, *,
              focus_fn: Optional[Callable[[], Dict[Any, Any]]] = None,
              index_pct_fn: Optional[Callable[[str], Any]] = None,
              today: Optional[_dt.date] = None) -> Dict[str, Any]:
    terms = (p.get("condition") or {}).get("terms") or []
    t0 = terms[0] if terms else {}
    code, kind, state = str(t0.get("code") or ""), AS.kind_of(p), str(p.get("state") or "")
    enabled, broken = p.get("enabled") is not False, bool(p.get("broken_since"))
    lit = bool(enabled and state in (AS.PENDING, AS.MONITORING) and not broken)
    bg = _badge(p, t0, quotes, focus if focus is not None else (focus_fn() if callable(focus_fn) else {}), index_pct_fn=index_pct_fn)
    orig = AS.origin_of(p)
    out = {
        **{k: p.get(k) for k in ("dp_id", "theme", "window", "confirm_points", "exit", "source", "state_since", "last_hit", "spec", "close_review", "broken_since")},
        **{k: t0.get(k) for k in ("metric", "op", "value", "line")},
        "name": _plan_name(p.get("theme") or "", code), "kind": kind, "kind_cn": AA.TYPE_CN.get(kind, kind),
        "code": code, "dynamic": bool(t0.get("dynamic")), "exit_cn": AS.EXIT_CN.get(str(p.get("exit")), p.get("exit")),
        "source_cn": AS.SOURCE_CN.get(str(p.get("source")), p.get("source")), "origin": orig, "origin_cn": AS.ORIGIN_CN.get(orig, orig),
        "notify": AS.notify_allowed(p), "enabled": enabled, "state": state, "state_cn": AS.STATE_CN.get(state, state),
        "delivery": _delivery_view(p), "note": p.get("note") or "", "quote_covered": bool(code and code in quotes),
        "badge": bg["text"], "dist_pct": bg["dist_pct"], "prox": None, "hot": False, "level_tag": p.get("level_tag") or "",
        "broken": broken, "lit": lit, "trigger_desc": _trigger_desc(p, t0, terms), "condition_text": _format_condition_cn(terms), **_expiry_view(p, today=today),
    }
    if lit and kind not in ("CHANGE_PCT", "INDEX_PCT_BELOW") and isinstance(out["dist_pct"], (int, float)) and (ad := abs(float(out["dist_pct"]))) <= 5.0:
        out["prox"], out["hot"] = round(max(0.0, min(1.0, (5.0 - ad) / 4.0)), 2), ad <= 1.0
    if (p.get("close_review") or {}).get("result") == "回踩不破":
        out["badge"], out["held"] = out["badge"] + " ✓", True
    return out

def _build_args(payload: Dict[str, Any]) -> _ap.Namespace:
    return _ap.Namespace(
        confirm=max(1, int(payload.get("confirm") or 1)), window=str(payload.get("window") or AA.DEFAULT_WINDOW),
        line=str(payload.get("line") or "white"), ma=str(payload.get("ma") or "ma5"), dir=str(payload.get("dir") or "up"),
        cross_down=bool(payload.get("cross_down")), dynamic=bool(payload.get("dynamic")), value=payload.get("value"),
        target=str(payload.get("target") or "auto"), ttl_days=payload.get("ttl_days"), expires_at=payload.get("expires_at"),
    )

def _review_one(p: Dict[str, Any], quotes: Dict[str, Any], focus: Dict[Any, Any]) -> Any:
    terms = (p.get("condition") or {}).get("terms") or []
    t0 = terms[0] if terms else {}
    if not (code := str(t0.get("code") or "")): return None
    q = quotes.get(code) or {}
    low, close, level = q.get("low"), q.get("price"), _level_for(p, t0, focus)
    base = {"code": code, "low": low, "close": close, "level": level}
    if not all(isinstance(v, (int, float)) for v in (low, close, level)) or level <= 0:
        return {**base, "result": "无数据"}
    touched, held = float(low) <= float(level) + max(0.01, float(level) * 0.001), float(close) >= float(level)
    return {**base, "result": "回踩不破" if (touched and held) else ("跌破" if touched else "未触及"),
            "touched": touched, "held": held, "dist_pct": round((float(close) - float(level)) / float(level) * 100.0, 2)}

def _group_plans(plans: List[Dict[str, Any]], order: Any = None) -> List[Dict[str, Any]]:
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for p in plans:
        buckets.setdefault("__system__" if p.get("exit") == "L1" else (p.get("code") or "__unknown__"), []).append(p)
    groups: List[Dict[str, Any]] = []
    for key, items in buckets.items():
        en = sum(1 for x in items if x["enabled"])
        dists = [abs(float(x["dist_pct"])) for x in items if isinstance(x.get("dist_pct"), (int, float)) and abs(float(x["dist_pct"])) <= 99]
        created_list = sorted(str(x["created_at"]).strip() for x in items if AS.parse_date10(x.get("created_at")) is not None)
        elapsed_list = [int(x["days_elapsed"]) for x in items if isinstance(x.get("days_elapsed"), int) and not isinstance(x.get("days_elapsed"), bool)]
        groups.append({
            "key": key, "is_system": key == "__system__", "code": "" if key == "__system__" else key,
            "name": "大盘 / 全A" if key == "__system__" else (items[0].get("name") or key),
            "exit": items[0].get("exit"), "plans": items, "total": len(items), "lit": sum(1 for x in items if x["lit"]),
            "push": sum(1 for x in items if x.get("notify")), "enabled": en, "frozen": en == 0,
            "nearest": round(min(dists), 2) if dists else None,
            "last_hit_ts": max((str((x.get("last_hit") or {}).get("ts") or "") for x in items), default=""),
            "oldest_created_at": created_list[0] if created_list else None,
            "newest_created_at": created_list[-1] if created_list else None,
            "max_days_elapsed": max(elapsed_list) if elapsed_list else None,
        })
    idx = {str(k): i for i, k in enumerate(order or []) if isinstance(k, str)}
    groups.sort(key=lambda g: (0, idx[g["key"]], "", 0.0) if g["key"] in idx else (
        (1, 0, "", float(g["nearest"])) if isinstance(g.get("nearest"), (int, float)) else (2, 0, g["name"] or "", 0.0)))
    return groups
