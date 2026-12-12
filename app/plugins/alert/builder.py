# -*- coding: utf-8 -*-
"""alert/builder.py · 预警条目构建、结构自检与保护价冲突校验（插件内自包含）。"""
from __future__ import annotations

import importlib.util
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from app.core import paths as _paths

try:
    from . import schema as AS  # type: ignore
except ImportError:  # pragma: no cover - core 按文件加载时走这里
    try:
        from app.plugins.alert import schema as AS  # type: ignore
    except ImportError:
        _spec = importlib.util.spec_from_file_location(
            "_panel_v2_alert_schema",
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.py"),
        )
        if _spec is None or _spec.loader is None:
            raise ImportError("无法加载 alert 插件的 schema 模块")
        AS = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(AS)

BP_FILE = str(_paths.PANEL_DIR / "battle_plan.json")
DEFAULT_WINDOW = "09:35-14:55"
TOUCH_WINDOW = "14:45-14:56"
LINE_KINDS = ("yellow", "white", "ma5", "ma10", "ma20", "ma60")
LINE_CN = {"yellow": "黄线", "white": "白线"}
MA_CN = {"ma5": "5日线", "ma10": "10日线", "ma20": "20日线", "ma60": "60日线"}
TOUCH_TOL_FLOOR = 0.01
TOUCH_TOL_RATIO = 0.001

OPS = {"<", "<=", ">", ">=", "==", "!="}
LOGICS = {"AND", "OR"}
REQUIRED_PLAN_KEYS = ("dp_id", "theme", "severity", "condition", "confirm_points", "window")
ALERT_TYPES = (
    "PRICE_BELOW", "PRICE_ABOVE", "MA_BELOW", "MA_ABOVE", "LINE_BELOW",
    "CHANGE_PCT", "REVERSE_T_DEVIATION", "LINE_TOUCH_HOLD", "PRICE_TOUCH_HOLD",
    "PULLBACK_MA", "PULLBACK_KEYK",
    "INDEX_PCT_BELOW", "INDEX_PRICE_BELOW", "AMV_LEVEL_BELOW",
    "AMV_MA_GAP_BELOW", "BREADTH_UP_BELOW",
)
DYNAMIC_TYPES = ("MA_BELOW", "MA_ABOVE", "LINE_BELOW")
PULLBACK_TYPES = ("PULLBACK_MA", "PULLBACK_KEYK")
PULLBACK_TARGETS = {
    "PULLBACK_MA": ("auto", "white", "yellow"),
    "PULLBACK_KEYK": ("auto", "upper", "lower"),
}
L1_TYPES = {
    "INDEX_PCT_BELOW": ("index_pct", "<", "指数跌幅"),
    "INDEX_PRICE_BELOW": ("index_price", "<", "指数上方关键位"),
    "AMV_LEVEL_BELOW": ("amv", "<", "AMV 绝对值"),
    "AMV_MA_GAP_BELOW": ("amv_vs_ma10", "<", "AMV 离 MA10 缺口"),
    "BREADTH_UP_BELOW": ("breadth_up", "<", "市场广度（上涨家数占比）"),
}
TYPE_CN = {
    "PRICE_BELOW": "跌破价", "PRICE_ABOVE": "突破价",
    "MA_BELOW": "跌破均线", "MA_ABOVE": "站上均线",
    "LINE_BELOW": "跌破黄白线", "CHANGE_PCT": "涨跌幅",
    "REVERSE_T_DEVIATION": "反T偏离",
    "LINE_TOUCH_HOLD": "回踩线不破", "PRICE_TOUCH_HOLD": "回踩价不破",
    "PULLBACK_MA": "回踩均线不破", "PULLBACK_KEYK": "回踩关键K不破",
    "INDEX_PCT_BELOW": "指数跌幅", "INDEX_PRICE_BELOW": "指数破位",
    "AMV_LEVEL_BELOW": "AMV 绝对值", "AMV_MA_GAP_BELOW": "AMV 离均线",
    "BREADTH_UP_BELOW": "市场广度",
}
assert set(TYPE_CN) == set(ALERT_TYPES), "TYPE_CN 与 ALERT_TYPES 不一致"
MIN_YELLOW_BARS = 114
PRICE_EPS = 1e-6
_PRIORITY = {"ek_open": 0, "ek_close": 1, "yellow": 2, "white": 3}


def touch_tolerance(base_price: float) -> float:
    """回踩容错 = max(0.01, 0.001 * 基准价)。"""
    return max(TOUCH_TOL_FLOOR, float(base_price) * TOUCH_TOL_RATIO)


def ma_period(name: Any) -> Optional[int]:
    s = str(name or "")
    return int(s[2:]) if s[:2] == "ma" and s[2:].isdigit() and int(s[2:]) > 0 else None


def _read_json(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _tdx_sma(x: List[Optional[float]], n: int, m: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(x)
    start = 0
    while start < len(x) and x[start] is None:
        start += 1
    if start == len(x):
        return out
    out[start] = x[start]
    a = m / n
    for i in range(start + 1, len(x)):
        xi = x[i]
        if xi is None:
            continue
        prev = out[i - 1]
        out[i] = xi if prev is None else a * xi + (1.0 - a) * prev
    return out


def calc_momentum_ks(
    daily_rows: List[Dict[str, Any]],
    max_age_days: int = 20,
    max_count: int = 3,
) -> List[Dict[str, Any]]:
    """纯 Python 计算近 20 日有效动能 K（对齐 buy_module/signals/common.calc_momentum_ks）。"""
    n = len(daily_rows)
    if n < 15:
        return []
    o = [float(r["open"]) for r in daily_rows]
    h = [float(r["high"]) for r in daily_rows]
    low = [float(r["low"]) for r in daily_rows]
    c = [float(r["close"]) for r in daily_rows]
    v = [float(r.get("volume", r.get("vol", 0.0))) for r in daily_rows]

    def sub(a: List[Optional[float]], b: List[Optional[float]]) -> List[Optional[float]]:
        return [None if (x is None or y is None) else x - y for x, y in zip(a, b)]

    def sm(a: List[Optional[float]], b: List[Optional[float]]) -> List[Optional[float]]:
        return [None if (x is None or y is None) else x + y for x, y in zip(a, b)]

    lc: List[Optional[float]] = [None] + c[:-1]
    diff = sub(c, lc)
    sma1 = _tdx_sma([None if d is None else max(d, 0.0) for d in diff], 3, 1)
    sma2 = _tdx_sma([None if d is None else abs(d) for d in diff], 3, 1)
    rsi3 = [
        0.0 if (s2 is not None and s2 == 0) else (None if (s1 is None or s2 is None) else s1 / s2 * 100.0)
        for s1, s2 in zip(sma1, sma2)
    ]

    llv9: List[Optional[float]] = [None] * n
    hhv9: List[Optional[float]] = [None] * n
    for i in range(8, n):
        llv9[i] = min(low[i - 8:i + 1])
        hhv9[i] = max(h[i - 8:i + 1])
    rsv: List[Optional[float]] = []
    for i in range(n):
        if llv9[i] is None or hhv9[i] is None:
            rsv.append(None)
        elif hhv9[i] == llv9[i]:
            rsv.append(50.0)
        else:
            rsv.append((c[i] - llv9[i]) / (hhv9[i] - llv9[i]) * 100.0)
    k_val = _tdx_sma(rsv, 3, 1)
    d_val = _tdx_sma(k_val, 3, 1)
    j_val = [None if (kv is None or dv is None) else 3 * kv - 2 * dv for kv, dv in zip(k_val, d_val)]

    n1 = sub(j_val, [None] + j_val[:-1])
    n2 = sub(rsi3, [None] + rsi3[:-1])
    vol_prev: List[Optional[float]] = [None] + v[:-1]
    vol_ratio = [
        1.0 if (pv is not None and pv == 0) else (None if pv is None else v[i] / pv)
        for i, pv in enumerate(vol_prev)
    ]
    is_yang = [bool(c[i] > o[i] and lc[i] is not None and c[i] > lc[i]) for i in range(n)]
    mino = [min(x, y) for x, y in zip(o, [lc[i] if lc[i] is not None else o[i] for i in range(n)])]
    sdenom = [h[i] - mino[i] for i in range(n)]
    usr = [0.0 if sd == 0 else (h[i] - c[i]) / sd for i, sd in enumerate(sdenom)]

    volslope = (1.200 - 1.0) / (6.0 - 2.5)
    vol_mult: List[float] = []
    for i in range(n):
        vr = vol_ratio[i]
        if is_yang[i] and vr is not None and vr >= 2.5:
            vol_mult.append(1.200 if vr >= 6.0 else 1.0 + volslope * (vr - 2.5))
        else:
            vol_mult.append(1.0)
    shadow_coef = [(0.70 - usr[i]) * 1.3 if is_yang[i] else 1.0 for i in range(n)]
    half = sm(n1, n2)
    base = [None if x is None else x / 2.0 * shadow_coef[i] * vol_mult[i] for i, x in enumerate(half)]

    out: List[Dict[str, Any]] = []
    for i in range(n):
        b = base[i]
        pv = vol_prev[i]
        if b is None or pv is None:
            continue
        if not (b > 20.0 and v[i] > pv * 1.5):
            continue
        days_ago = n - 1 - i
        if days_ago > max_age_days:
            continue
        k_open, k_close = o[i], c[i]
        after = c[i + 1:]
        out.append({
            "date": str(daily_rows[i].get("date", i)),
            "open": k_open,
            "close": k_close,
            "days_ago": days_ago,
            "broke_upper": any(x < k_close for x in after),
            "broke_lower": any(x < k_open for x in after),
        })
    out.sort(key=lambda x: x["days_ago"])
    return out[:max_count]


def select_levels(
    white: Optional[float],
    yellow: Optional[float],
    momentum_ks: List[Dict[str, Any]],
    price: float,
    gap_between: float = 0.04,
) -> List[Dict[str, Any]]:
    """纯函数选回踩档位（与 buy_module.signals.support_low_buy.select_levels 同口径）。"""
    cands: List[Dict[str, Any]] = []
    if white and yellow and white > yellow and price > yellow:
        cands.append({"kind": "white" if price > white else "yellow",
                      "price": float(white if price > white else yellow)})
    for mk in momentum_ks or []:
        o = float(mk["open"])
        c = float(mk["close"])
        if c <= o or bool(mk.get("broke_lower")):
            continue
        if not bool(mk.get("broke_upper")) and price > c:
            cands.append({"kind": "ek_close", "price": c})
        if price > o:
            cands.append({"kind": "ek_open", "price": o})

    cands.sort(key=lambda x: (-x["price"], _PRIORITY[x["kind"]]))
    kept: List[Dict[str, Any]] = []
    for cd in cands:
        dup = next((k for k in kept if k["price"] == cd["price"]), None)
        if dup is not None:
            if _PRIORITY[cd["kind"]] < _PRIORITY[dup["kind"]]:
                kept[kept.index(dup)] = cd
            continue
        near = next((k for k in kept if (k["price"] - cd["price"]) / cd["price"] <= gap_between), None)
        if near is not None:
            if _PRIORITY[cd["kind"]] < _PRIORITY[near["kind"]]:
                kept[kept.index(near)] = cd
            continue
        kept.append(cd)
    kept.sort(key=lambda x: -x["price"])
    return kept


def _pullback_from_quotes(code: str, mode: str, target: str, price: Optional[float], ctx: Any) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    quotes = getattr(ctx, "quotes", None)
    lib_getter = getattr(ctx, "lib", None)
    if quotes is None or not callable(lib_getter):
        return None
    glb = quotes.normalize(code)
    if not glb:
        return None
    bars = quotes.daily_bars(glb, 160, adjust="qfq")
    if not bars or len(bars) < MIN_YELLOW_BARS:
        return None
    ind = lib_getter("indicators")
    rows = []
    for idx, b in enumerate(bars):
        t = getattr(b, "time", None)
        vol = getattr(b, "volume_lots", None)
        v_val = float(vol) * 100.0 if vol is not None else float(getattr(b, "volume", getattr(b, "vol", 0.0)) or 0.0)
        rows.append({
            "date": t.strftime("%Y%m%d") if hasattr(t, "strftime") else str(idx),
            "open": float(b.open),
            "high": float(b.high),
            "low": float(b.low),
            "close": float(b.close),
            "volume": v_val,
        })
    closes = [r["close"] for r in rows]
    yellow, white = ind.yellow_white_lines(closes)
    last = float(price) if price is not None else float(closes[-1])
    mks = calc_momentum_ks(rows) if mode == "PULLBACK_KEYK" else []
    cands = select_levels(white[-1] if white else None, yellow[-1] if yellow else None, mks, last)
    allowed = {"PULLBACK_MA": ("white", "yellow"), "PULLBACK_KEYK": ("ek_close", "ek_open")}.get(mode, ())
    pool = [c for c in cands if str(c.get("kind")) in allowed]
    if not pool:
        raise RuntimeError(f"{code} 当前无有效{'均线' if mode == 'PULLBACK_MA' else '关键K'}回踩档，拒落表")
    tgt = str(target or "auto").lower()
    if tgt != "auto":
        want = {"upper": "ek_close", "lower": "ek_open"}.get(tgt, tgt)
        pool = [c for c in pool if c.get("kind") == want]
        if not pool:
            raise RuntimeError(f"{code} 指定档位 {tgt} 当前不是有效回踩位（可能已破），拒落表")
    return pool[0], {
        "white": white[-1] if white else None,
        "yellow": yellow[-1] if yellow else None,
        "last": last,
        "n_candidates": len(cands),
    }


def _pullback_from_focus(code: str, mode: str, target: str, focus_path: Optional[str] = None) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    doc = _read_json(focus_path or str(_paths.PANEL_DIR / "focus_levels.json")) or {}
    type_map = {
        "PULLBACK_MA": {"WHITE": "white", "YELLOW": "yellow"},
        "PULLBACK_KEYK": {"EK_CLOSE": "ek_close", "EK_OPEN": "ek_open"},
    }.get(mode, {})
    for it in doc.get("items") or []:
        if not isinstance(it, dict) or str(it.get("code") or "") != str(code):
            continue
        pool = []
        for lv in it.get("key_levels") or []:
            if not isinstance(lv, dict) or lv.get("effective") is False:
                continue
            lt = str(lv.get("level_type") or "")
            kind = type_map.get(lt)
            pr = lv.get("price")
            if kind and isinstance(pr, (int, float)) and pr > 0:
                pool.append({"kind": kind, "price": float(pr)})
        if not pool:
            continue
        tgt = str(target or "auto").lower()
        if tgt != "auto":
            want = {"upper": "ek_close", "lower": "ek_open"}.get(tgt, tgt)
            pool = [c for c in pool if c["kind"] == want]
        if pool:
            return pool[0], {"n_candidates": len(pool), "source": "focus_levels"}
    return None


def pullback_level(
    code: str,
    mode: str,
    target: str = "auto",
    price: Optional[float] = None,
    *,
    ctx: Any = None,
    focus_path: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """回踩档位选择：优先 ctx.quotes + indicators，不可用时查 focus_levels，无有效档则拒。"""
    if ctx is not None:
        res = _pullback_from_quotes(code, mode, target, price, ctx)
        if res is not None:
            return res
    res2 = _pullback_from_focus(code, mode, target, focus_path=focus_path)
    if res2 is not None:
        return res2
    raise RuntimeError(f"{code} K线不可得且无有效{'均线' if mode == 'PULLBACK_MA' else '关键K'}回踩档，拒落表")


def _attach_expiry(entry: Dict[str, Any], args: Any) -> Dict[str, Any]:
    """若入参带 ttl_days / expires_at，校验并附到条目上。"""
    raw_ttl = getattr(args, "ttl_days", None)
    raw_exp = getattr(args, "expires_at", None)
    if raw_ttl is not None or raw_exp is not None:
        ttl_val, exp_val = AS.coerce_expiry(raw_ttl, raw_exp)
        entry["ttl_days"] = ttl_val
        entry["expires_at"] = exp_val
    return entry


def build_entry(alert_type: str, code: str, name: str, value: Any, args: Any, *, ctx: Any = None) -> Dict[str, Any]:
    """主人条件 → 结构化 alert 条目。"""
    entry = _build_entry_core(alert_type, code, name, value, args, ctx=ctx)
    return _attach_expiry(entry, args)


def _build_entry_core(alert_type: str, code: str, name: str, value: Any, args: Any, *, ctx: Any = None) -> Dict[str, Any]:
    if alert_type in L1_TYPES:
        metric, op, cn = L1_TYPES[alert_type]
        if value is None:
            raise RuntimeError(f"{alert_type} 需显式 --value（{cn}阈值）")
        subj = code or "880008.SH"
        vtag = f"{value:g}".replace("-", "m")
        return {
            "dp_id": f"AL-{alert_type}-{subj}-{vtag}",
            "kind": alert_type,
            "theme": f"{name or cn} {cn}跌破 {value:g}（系统级）",
            "severity": "alert",
            "condition": {"logic": "AND", "terms": [
                {"metric": metric, "code": subj, "op": op, "value": float(value)},
            ]},
            "confirm_points": max(1, int(args.confirm)),
            "window": args.window,
            "level_tag": {
                "INDEX_PCT_BELOW": "指数", "INDEX_PRICE_BELOW": "指数位",
                "AMV_LEVEL_BELOW": "AMV", "AMV_MA_GAP_BELOW": "AMV均线",
                "BREADTH_UP_BELOW": "广度",
            }.get(alert_type, cn),
        }
    if alert_type in PULLBACK_TYPES:
        target = str(getattr(args, "target", None) or "auto").lower()
        level, _meta = pullback_level(code, alert_type, target, ctx=ctx)
        base = round(float(level["price"]), 4)
        tol = touch_tolerance(base)
        kind_cn = {"white": "白线", "yellow": "黄线", "ek_close": "动能K上沿", "ek_open": "动能K下沿"}.get(level["kind"], level["kind"])
        mode_cn = "均线" if alert_type == "PULLBACK_MA" else "关键K"
        return {
            "dp_id": f"AL-{alert_type}-{code}-{target}",
            "kind": alert_type,
            "theme": f"{name} 回踩{mode_cn}（{kind_cn} {base:g}）不破提醒",
            "severity": "notify",
            "condition": {"logic": "AND", "terms": [
                {"metric": "day_low", "code": code, "op": "<=", "value": round(base + tol, 4)},
                {"metric": "stock_price", "code": code, "op": ">=", "value": base},
            ]},
            "confirm_points": max(1, int(args.confirm)),
            "window": args.window,
            "level_tag": "均线" if alert_type == "PULLBACK_MA" else "关键K",
            "spec": {
                "mode": alert_type,
                "target": target,
                "resolved_kind": level["kind"],
                "resolved_at": AS.now_str(),
                "basis": "alert.builder.select_levels",
            },
        }
    if alert_type == "PRICE_TOUCH_HOLD":
        base = float(value)
        tol = touch_tolerance(base)
        return {
            "dp_id": f"AL-PRICE_TOUCH_HOLD-{code}-{base:g}",
            "theme": f"{name} 回踩 {base:g} 不破（14:45 判定）提醒",
            "severity": "notify",
            "condition": {"logic": "AND", "terms": [
                {"metric": "day_low", "code": code, "op": "<=", "value": round(base + tol, 4)},
                {"metric": "stock_price", "code": code, "op": ">=", "value": base},
            ]},
            "confirm_points": max(1, int(args.confirm)),
            "window": args.window if args.window != DEFAULT_WINDOW else TOUCH_WINDOW,
            "level_tag": "回踩价",
        }
    if alert_type == "REVERSE_T_DEVIATION":
        thr = 5.0 if value is None else float(value)
        win = args.window if args.window != DEFAULT_WINDOW else "09:40-14:40"
        return {
            "dp_id": f"AL-REVERSE_T_DEVIATION-{code}-{thr:g}",
            "kind": alert_type,
            "theme": f"{name} 非牛市极端偏离反T提醒（>=+{thr:g}%，回落均价或14:50回补，防涨停T飞）",
            "severity": "notify",
            "condition": {"logic": "AND", "terms": [
                {"metric": "reverse_t_excess_pct", "code": code, "op": ">=", "value": thr},
            ]},
            "confirm_points": max(2, int(args.confirm)),
            "window": win,
            "level_tag": "反T偏离",
        }
    if alert_type == "LINE_TOUCH_HOLD":
        line = args.line
        line_cn = LINE_CN.get(line) or MA_CN.get(line) or line
        return {
            "dp_id": f"AL-LINE_TOUCH_HOLD-{code}-{line}",
            "theme": f"{name} 回踩{line_cn}不破（14:45 判定）提醒",
            "severity": "notify",
            "condition": {"logic": "AND", "terms": [
                {"metric": "day_low", "code": code, "line": line, "op": "<=", "value": 0},
                {"metric": "price_vs_line", "code": code, "line": line, "op": ">=", "value": 0},
            ]},
            "confirm_points": max(1, int(args.confirm)),
            "window": args.window if args.window != DEFAULT_WINDOW else TOUCH_WINDOW,
            "level_tag": line_cn,
        }

    op = {
        "PRICE_BELOW": "<", "MA_BELOW": "<", "LINE_BELOW": "<",
        "PRICE_ABOVE": ">", "MA_ABOVE": ">",
        "CHANGE_PCT": ">=" if (args.dir or "up") == "up" else "<=",
    }[alert_type]
    verb_map = {"PRICE_BELOW": "跌破", "PRICE_ABOVE": "突破",
                "MA_BELOW": "跌破", "MA_ABOVE": "站上", "LINE_BELOW": "跌破"}

    if getattr(args, "dynamic", False) and alert_type in DYNAMIC_TYPES:
        line = args.line if alert_type == "LINE_BELOW" else args.ma
        line_cn = LINE_CN.get(line) or MA_CN.get(line) or line
        entry: Dict[str, Any] = {
            "dp_id": f"AL-{alert_type}-{code}-{line}",
            "theme": f"{name} {verb_map[alert_type]} {line_cn}（动态）提醒",
            "severity": "notify",
            "condition": {"logic": "AND", "terms": [
                {"metric": "price_vs_line", "code": code, "line": line,
                 "dynamic": True, "op": op, "value": 0},
            ]},
            "confirm_points": max(1, int(args.confirm)),
            "window": args.window,
            "level_tag": line_cn,
        }
        if args.cross_down:
            entry["require_cross_down"] = True
        return entry

    if alert_type == "CHANGE_PCT":
        param = f"{'up' if op == '>=' else 'down'}{args.value:g}"
        theme = f"{name} {'涨幅' if op == '>=' else '跌幅'}达 {args.value:g}% 提醒"
    elif alert_type in ("MA_BELOW", "MA_ABOVE"):
        param = args.ma
        theme = f"{name} {verb_map[alert_type]} {MA_CN.get(args.ma, args.ma)}({value:g}) 提醒"
    elif alert_type == "LINE_BELOW":
        param = args.line
        theme = f"{name} 跌破 {LINE_CN[args.line]}({value:g}) 提醒"
    else:
        param = f"{value:g}"
        theme = f"{name} {verb_map[alert_type]} {value:g} 提醒"

    entry = {
        "dp_id": f"AL-{alert_type}-{code}-{param}",
        "theme": theme,
        "severity": "notify",
        "condition": {"logic": "AND", "terms": [
            {"metric": "stock_price" if alert_type != "CHANGE_PCT" else "change_pct",
             "code": code, "op": op, "value": value},
        ]},
        "confirm_points": max(1, int(args.confirm)),
        "window": args.window,
        "level_tag": (
            ("跌幅" if op == "<=" else "涨幅") if alert_type == "CHANGE_PCT"
            else ((MA_CN.get(str(args.ma)) or str(args.ma)) if alert_type in ("MA_BELOW", "MA_ABOVE")
                  else (LINE_CN.get(str(args.line)) if alert_type == "LINE_BELOW"
                        else (getattr(args, "tag", None) or "价位")))
        ),
    }
    if alert_type == "PRICE_BELOW" or args.cross_down:
        entry["require_cross_down"] = True
    return entry


def structural_check(entry: Dict[str, Any]) -> List[str]:
    """预警条目自检。"""
    errs: List[str] = []
    for k in REQUIRED_PLAN_KEYS:
        if not entry.get(k) and entry.get(k) != 0:
            errs.append(f"缺必填键 {k}")
    if entry.get("severity") not in ("notify", "alert"):
        errs.append(f"severity 须为 notify（L2 直推）或 alert（L1 唤醒），收到 {entry.get('severity')}")
    ex_ = str(entry.get("exit") or "").upper()
    if ex_ == "L1" and entry.get("severity") != "alert":
        errs.append("exit=L1 的条目 severity 必须为 alert（系统级只唤醒夏天）")
    if ex_ == "L2" and entry.get("severity") == "alert":
        errs.append("severity=alert 的条目不能挂 L2（互斥：不能既唤醒又直推）")
    if "hysteresis_exit" in entry:
        errs.append("预警条目禁止写 hysteresis_exit（破坏「每天最多 1 次」语义）")
    cp = entry.get("confirm_points")
    if not isinstance(cp, int) or isinstance(cp, bool) or cp < 1:
        errs.append(f"confirm_points 须 ≥1 整数，收到 {cp}")
    c = entry.get("condition") or {}
    if str(c.get("logic") or "").upper() not in LOGICS:
        errs.append(f"condition.logic 非法：{c.get('logic')}")
    terms = c.get("terms") or []
    if not terms:
        errs.append("condition.terms 为空")
    for t in terms:
        if not isinstance(t, dict):
            errs.append(f"term 非对象：{t}")
            continue
        if t.get("op") not in OPS:
            errs.append(f"算子非白名单：{t.get('op')}")
        if not t.get("metric"):
            errs.append("term 缺 metric")
        if not t.get("code"):
            errs.append("term 缺 code（预警必须有标的）")
        if t.get("line") is not None and t.get("line") not in LINE_KINDS:
            errs.append(f"term.line 非法：{t.get('line')}（可选 {'/'.join(LINE_KINDS)}）")
        if not isinstance(t.get("value"), (int, float)) or isinstance(t.get("value"), bool):
            errs.append(f"term 阈值非数值：{t.get('value')}")
    rc = entry.get("require_cross_down")
    if rc is not None and not isinstance(rc, bool):
        errs.append(f"require_cross_down 须布尔，收到 {rc}")
    ttl = entry.get("ttl_days")
    if ttl is not None:
        if isinstance(ttl, bool) or not isinstance(ttl, int) or not (AS.TTL_DAYS_MIN <= ttl <= AS.TTL_DAYS_MAX):
            errs.append(f"ttl_days 须为 {AS.TTL_DAYS_MIN}..{AS.TTL_DAYS_MAX} 整数或 None，收到 {ttl}")
    exp = entry.get("expires_at")
    if exp is not None:
        if not isinstance(exp, str) or len(exp) != 10 or AS.parse_date10(exp) is None:
            errs.append(f"expires_at 须为 YYYY-MM-DD 或 None，收到 {exp}")
    return errs


def protection_conflicts(code: str, value: float, bp_path: Optional[str] = None) -> List[str]:
    """同票同价位与持仓保护价重复冲突检查（只读 battle_plan.json）。"""
    bp = _read_json(bp_path or BP_FILE) or {}
    out: List[str] = []
    for op in bp.get("operations") or []:
        if not isinstance(op, dict) or str(op.get("ts_code")) != str(code):
            continue
        for k, v in (op.get("key_levels") or {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(float(v) - float(value)) < PRICE_EPS:
                out.append(f"operations[{op.get('name') or code}].key_levels.{k}={v:g}")
    for wl in bp.get("watch_levels") or []:
        if not isinstance(wl, dict) or str(wl.get("ts_code")) != str(code):
            continue
        p = wl.get("price")
        if isinstance(p, (int, float)) and not isinstance(p, bool) and abs(float(p) - float(value)) < PRICE_EPS:
            out.append(f"watch_levels[{wl.get('name') or code}].{wl.get('level_type')}={p:g}")
    return out
