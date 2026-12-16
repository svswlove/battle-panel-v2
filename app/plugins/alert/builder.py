# -*- coding: utf-8 -*-
"""alert/builder.py · 预警条目构建、结构自检与保护价冲突校验（插件内自包含）。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.core import paths as _paths
from app.shared.plugin_kit import load_sibling_module

AS = load_sibling_module(__file__, __package__ or "", "alert", "schema")

BP_FILE = str(_paths.PANEL_DIR / "battle_plan.json")
DEFAULT_WINDOW, TOUCH_WINDOW = "09:35-14:55", "14:45-14:56"
LINE_KINDS = ("yellow", "white", "ma5", "ma10", "ma20", "ma60")
LINE_CN = {"yellow": "黄线", "white": "白线"}
MA_CN = {"ma5": "5日线", "ma10": "10日线", "ma20": "20日线", "ma60": "60日线"}
TOUCH_TOL_FLOOR, TOUCH_TOL_RATIO, MIN_YELLOW_BARS, PRICE_EPS = 0.01, 0.001, 114, 1e-6
OPS, LOGICS = {"<", "<=", ">", ">=", "==", "!="}, {"AND", "OR"}
REQUIRED_PLAN_KEYS = ("dp_id", "theme", "severity", "condition", "confirm_points", "window")
ALERT_TYPES = (
    "PRICE_BELOW", "PRICE_ABOVE", "MA_BELOW", "MA_ABOVE", "LINE_BELOW",
    "CHANGE_PCT", "REVERSE_T_DEVIATION", "LINE_TOUCH_HOLD", "PRICE_TOUCH_HOLD",
    "PULLBACK_MA", "PULLBACK_KEYK",
    "INDEX_PCT_BELOW", "INDEX_PRICE_BELOW", "AMV_LEVEL_BELOW", "AMV_MA_GAP_BELOW", "BREADTH_UP_BELOW",
)
DYNAMIC_TYPES = ("MA_BELOW", "MA_ABOVE", "LINE_BELOW")
PULLBACK_TYPES = ("PULLBACK_MA", "PULLBACK_KEYK")
PULLBACK_TARGETS = {"PULLBACK_MA": ("auto", "white", "yellow"), "PULLBACK_KEYK": ("auto", "upper", "lower")}
L1_TYPES = {
    "INDEX_PCT_BELOW": ("index_pct", "<", "指数跌幅"),
    "INDEX_PRICE_BELOW": ("index_price", "<", "指数上方关键位"),
    "AMV_LEVEL_BELOW": ("amv", "<", "AMV 绝对值"),
    "AMV_MA_GAP_BELOW": ("amv_vs_ma10", "<", "AMV 离 MA10 缺口"),
    "BREADTH_UP_BELOW": ("breadth_up", "<", "市场广度（上涨家数占比）"),
}
_L1_TAGS = {"INDEX_PCT_BELOW": "指数", "INDEX_PRICE_BELOW": "指数位", "AMV_LEVEL_BELOW": "AMV", "AMV_MA_GAP_BELOW": "AMV均线", "BREADTH_UP_BELOW": "广度"}
TYPE_CN = {
    "PRICE_BELOW": "跌破价", "PRICE_ABOVE": "突破价", "MA_BELOW": "跌破均线", "MA_ABOVE": "站上均线",
    "LINE_BELOW": "跌破黄白线", "CHANGE_PCT": "涨跌幅", "REVERSE_T_DEVIATION": "反T偏离",
    "LINE_TOUCH_HOLD": "回踩线不破", "PRICE_TOUCH_HOLD": "回踩价不破",
    "PULLBACK_MA": "回踩均线不破", "PULLBACK_KEYK": "回踩关键K不破",
    "INDEX_PCT_BELOW": "指数跌幅", "INDEX_PRICE_BELOW": "指数破位",
    "AMV_LEVEL_BELOW": "AMV 绝对值", "AMV_MA_GAP_BELOW": "AMV 离均线", "BREADTH_UP_BELOW": "市场广度",
}
assert set(TYPE_CN) == set(ALERT_TYPES), "TYPE_CN 与 ALERT_TYPES 不一致"
_PRIORITY = {"ek_open": 0, "ek_close": 1, "yellow": 2, "white": 3}
_VERB = {"PRICE_BELOW": "跌破", "PRICE_ABOVE": "突破", "MA_BELOW": "跌破", "MA_ABOVE": "站上", "LINE_BELOW": "跌破"}
_PB_KIND_CN = {"white": "白线", "yellow": "黄线", "ek_close": "动能K上沿", "ek_open": "动能K下沿"}


def touch_tolerance(base_price: float) -> float:
    return max(TOUCH_TOL_FLOOR, float(base_price) * TOUCH_TOL_RATIO)


def ma_period(name: Any) -> Optional[int]:
    s = str(name or "")
    return int(s[2:]) if s[:2] == "ma" and s[2:].isdigit() and int(s[2:]) > 0 else None


def _tdx_sma(x: List[Optional[float]], n: int, m: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(x)
    start = next((i for i, v in enumerate(x) if v is not None), len(x))
    if start < len(x):
        out[start], a = x[start], m / n
        for i in range(start + 1, len(x)):
            if x[i] is not None:
                out[i] = x[i] if out[i - 1] is None else a * x[i] + (1.0 - a) * out[i - 1]
    return out


def calc_momentum_ks(daily_rows: List[Dict[str, Any]], max_age_days: int = 20, max_count: int = 3) -> List[Dict[str, Any]]:
    n = len(daily_rows)
    if n < 15:
        return []
    o = [float(r["open"]) for r in daily_rows]
    h = [float(r["high"]) for r in daily_rows]
    low = [float(r["low"]) for r in daily_rows]
    c = [float(r["close"]) for r in daily_rows]
    v = [float(r.get("volume", r.get("vol", 0.0))) for r in daily_rows]

    lc: List[Optional[float]] = [None] + c[:-1]
    diff = [None if p is None else cur - p for cur, p in zip(c, lc)]
    s1 = _tdx_sma([None if d is None else max(d, 0.0) for d in diff], 3, 1)
    s2 = _tdx_sma([None if d is None else abs(d) for d in diff], 3, 1)
    rsi3 = [0.0 if b == 0 else (None if a is None or b is None else a / b * 100.0) for a, b in zip(s1, s2)]

    rsv: List[Optional[float]] = [None] * 8 + [
        50.0 if max(h[i - 8:i + 1]) == min(low[i - 8:i + 1])
        else (c[i] - min(low[i - 8:i + 1])) / (max(h[i - 8:i + 1]) - min(low[i - 8:i + 1])) * 100.0
        for i in range(8, n)
    ]
    kv = _tdx_sma(rsv, 3, 1)
    dv = _tdx_sma(kv, 3, 1)
    jv = [None if a is None or b is None else 3 * a - 2 * b for a, b in zip(kv, dv)]
    n1 = [None if a is None or b is None else a - b for a, b in zip(jv, [None] + jv[:-1])]
    n2 = [None if a is None or b is None else a - b for a, b in zip(rsi3, [None] + rsi3[:-1])]
    vprev: List[Optional[float]] = [None] + v[:-1]
    volslope = 0.2 / 3.5

    out: List[Dict[str, Any]] = []
    for i in range(n):
        pv = vprev[i]
        if n1[i] is None or n2[i] is None or pv is None:
            continue
        yang = c[i] > o[i] and lc[i] is not None and c[i] > lc[i]
        vr = 1.0 if pv == 0 else v[i] / pv
        vm = (1.2 if vr >= 6.0 else 1.0 + volslope * (vr - 2.5)) if (yang and vr >= 2.5) else 1.0
        sd = h[i] - min(o[i], lc[i] if lc[i] is not None else o[i])
        base = (n1[i] + n2[i]) / 2.0 * ((0.70 - (0.0 if sd == 0 else (h[i] - c[i]) / sd)) * 1.3 if yang else 1.0) * vm
        days_ago = n - 1 - i
        if base > 20.0 and v[i] > pv * 1.5 and days_ago <= max_age_days:
            after = c[i + 1:]
            out.append({"date": str(daily_rows[i].get("date", i)), "open": o[i], "close": c[i], "days_ago": days_ago,
                        "broke_upper": any(x < c[i] for x in after), "broke_lower": any(x < o[i] for x in after)})
    out.sort(key=lambda x: x["days_ago"])
    return out[:max_count]


def select_levels(
    white: Optional[float], yellow: Optional[float],
    momentum_ks: List[Dict[str, Any]], price: float, gap_between: float = 0.04,
) -> List[Dict[str, Any]]:
    cands: List[Dict[str, Any]] = []
    if white and yellow and white > yellow and price > yellow:
        cands.append({"kind": "white" if price > white else "yellow", "price": float(white if price > white else yellow)})
    for mk in momentum_ks or []:
        o, c = float(mk["open"]), float(mk["close"])
        if c <= o or bool(mk.get("broke_lower")):
            continue
        if not bool(mk.get("broke_upper")) and price > c:
            cands.append({"kind": "ek_close", "price": c})
        if price > o:
            cands.append({"kind": "ek_open", "price": o})
    cands.sort(key=lambda x: (-x["price"], _PRIORITY[x["kind"]]))
    kept: List[Dict[str, Any]] = []
    for cd in cands:
        hit = next((k for k in kept if k["price"] == cd["price"] or (k["price"] - cd["price"]) / cd["price"] <= gap_between), None)
        if hit is not None:
            if _PRIORITY[cd["kind"]] < _PRIORITY[hit["kind"]]:
                kept[kept.index(hit)] = cd
        else:
            kept.append(cd)
    return sorted(kept, key=lambda x: -x["price"])


def _filter_pullback_target(pool: List[Dict[str, Any]], target: str) -> List[Dict[str, Any]]:
    tgt = str(target or "auto").lower()
    if tgt == "auto":
        return pool
    want = {"upper": "ek_close", "lower": "ek_open"}.get(tgt, tgt)
    return [c for c in pool if c.get("kind") == want]


def _pullback_from_quotes(code: str, mode: str, target: str, price: Optional[float], ctx: Any) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    quotes, lib_getter = getattr(ctx, "quotes", None), getattr(ctx, "lib", None)
    if quotes is None or not callable(lib_getter):
        return None
    glb = quotes.normalize(code)
    bars = quotes.daily_bars(glb, 160, adjust="qfq") if glb else None
    if not bars or len(bars) < MIN_YELLOW_BARS:
        return None
    rows = [{
        "date": b.time.strftime("%Y%m%d") if hasattr(getattr(b, "time", None), "strftime") else str(idx),
        "open": float(b.open), "high": float(b.high), "low": float(b.low), "close": float(b.close),
        "volume": float(b.volume_lots) * 100.0 if getattr(b, "volume_lots", None) is not None else float(getattr(b, "volume", getattr(b, "vol", 0.0)) or 0.0),
    } for idx, b in enumerate(bars)]
    closes = [r["close"] for r in rows]
    yellow, white = lib_getter("indicators").yellow_white_lines(closes)
    last = float(price) if price is not None else float(closes[-1])
    cands = select_levels(white[-1] if white else None, yellow[-1] if yellow else None,
                          calc_momentum_ks(rows) if mode == "PULLBACK_KEYK" else [], last)
    allowed = {"PULLBACK_MA": ("white", "yellow"), "PULLBACK_KEYK": ("ek_close", "ek_open")}.get(mode, ())
    pool = [c for c in cands if str(c.get("kind")) in allowed]
    if not pool:
        raise RuntimeError(f"{code} 当前无有效{'均线' if mode == 'PULLBACK_MA' else '关键K'}回踩档，拒落表")
    pool = _filter_pullback_target(pool, target)
    if not pool:
        raise RuntimeError(f"{code} 指定档位 {str(target or 'auto').lower()} 当前不是有效回踩位（可能已破），拒落表")
    return pool[0], {"white": white[-1] if white else None, "yellow": yellow[-1] if yellow else None, "last": last, "n_candidates": len(cands)}


def _pullback_from_focus(code: str, mode: str, target: str, focus_path: Optional[str] = None) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    doc = AS.read_json_dict(focus_path or str(_paths.PANEL_DIR / "focus_levels.json")) or {}
    tmap = {"PULLBACK_MA": {"WHITE": "white", "YELLOW": "yellow"}, "PULLBACK_KEYK": {"EK_CLOSE": "ek_close", "EK_OPEN": "ek_open"}}.get(mode, {})
    for it in doc.get("items") or []:
        if not isinstance(it, dict) or str(it.get("code") or "") != str(code):
            continue
        pool = _filter_pullback_target([
            {"kind": tmap[str(lv.get("level_type") or "")], "price": float(lv["price"])}
            for lv in (it.get("key_levels") or [])
            if isinstance(lv, dict) and lv.get("effective") is not False
            and str(lv.get("level_type") or "") in tmap and isinstance(lv.get("price"), (int, float)) and lv["price"] > 0
        ], target)
        if pool:
            return pool[0], {"n_candidates": len(pool), "source": "focus_levels"}
    return None


def pullback_level(code: str, mode: str, target: str = "auto", price: Optional[float] = None,
                   *, ctx: Any = None, focus_path: Optional[str] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    res = (_pullback_from_quotes(code, mode, target, price, ctx) if ctx is not None else None) or _pullback_from_focus(code, mode, target, focus_path=focus_path)
    if res is not None:
        return res
    raise RuntimeError(f"{code} K线不可得且无有效{'均线' if mode == 'PULLBACK_MA' else '关键K'}回踩档，拒落表")


def _mk_entry(dp_id: str, theme: str, terms: List[Dict[str, Any]], args: Any, level_tag: str,
              *, severity: str = "notify", min_confirm: int = 1, default_win: Optional[str] = None, **extra: Any) -> Dict[str, Any]:
    win = args.window if (default_win is None or args.window != DEFAULT_WINDOW) else default_win
    return {"dp_id": dp_id, "theme": theme, "severity": severity, "condition": {"logic": "AND", "terms": terms},
            "confirm_points": max(min_confirm, int(args.confirm)), "window": win, "level_tag": level_tag, **extra}


def _touch_terms(code: str, base: float) -> List[Dict[str, Any]]:
    return [{"metric": "day_low", "code": code, "op": "<=", "value": round(base + touch_tolerance(base), 4)},
            {"metric": "stock_price", "code": code, "op": ">=", "value": base}]


def build_entry(alert_type: str, code: str, name: str, value: Any, args: Any, *, ctx: Any = None) -> Dict[str, Any]:
    entry = _build_entry_core(alert_type, code, name, value, args, ctx=ctx)
    raw_ttl, raw_exp = getattr(args, "ttl_days", None), getattr(args, "expires_at", None)
    if raw_ttl is not None or raw_exp is not None:
        entry["ttl_days"], entry["expires_at"] = AS.coerce_expiry(raw_ttl, raw_exp)
    return entry


def _build_entry_core(alert_type: str, code: str, name: str, value: Any, args: Any, *, ctx: Any = None) -> Dict[str, Any]:
    if alert_type in L1_TYPES:
        metric, op, cn = L1_TYPES[alert_type]
        if value is None:
            raise RuntimeError(f"{alert_type} 需显式 --value（{cn}阈值）")
        subj = code or "880008.SH"
        return _mk_entry(f"AL-{alert_type}-{subj}-{f'{value:g}'.replace('-', 'm')}", f"{name or cn} {cn}跌破 {value:g}（系统级）",
                         [{"metric": metric, "code": subj, "op": op, "value": float(value)}], args, _L1_TAGS.get(alert_type, cn), severity="alert", kind=alert_type)
    if alert_type in PULLBACK_TYPES:
        target = str(getattr(args, "target", None) or "auto").lower()
        level, _ = pullback_level(code, alert_type, target, ctx=ctx)
        base, mode_cn = round(float(level["price"]), 4), ("均线" if alert_type == "PULLBACK_MA" else "关键K")
        return _mk_entry(f"AL-{alert_type}-{code}-{target}", f"{name} 回踩{mode_cn}（{_PB_KIND_CN.get(level['kind'], level['kind'])} {base:g}）不破提醒",
                         _touch_terms(code, base), args, mode_cn, kind=alert_type,
                         spec={"mode": alert_type, "target": target, "resolved_kind": level["kind"], "resolved_at": AS.now_str(), "basis": "alert.builder.select_levels"})
    if alert_type == "PRICE_TOUCH_HOLD":
        base = float(value)
        return _mk_entry(f"AL-PRICE_TOUCH_HOLD-{code}-{base:g}", f"{name} 回踩 {base:g} 不破（14:45 判定）提醒",
                         _touch_terms(code, base), args, "回踩价", default_win=TOUCH_WINDOW)
    if alert_type == "REVERSE_T_DEVIATION":
        thr = 5.0 if value is None else float(value)
        return _mk_entry(f"AL-REVERSE_T_DEVIATION-{code}-{thr:g}", f"{name} 非牛市极端偏离反T提醒（>=+{thr:g}%，回落均价或14:50回补，防涨停T飞）",
                         [{"metric": "reverse_t_excess_pct", "code": code, "op": ">=", "value": thr}], args, "反T偏离", min_confirm=2, default_win="09:40-14:40", kind=alert_type)
    if alert_type == "LINE_TOUCH_HOLD":
        line = args.line
        lcn = LINE_CN.get(line) or MA_CN.get(line) or line
        return _mk_entry(f"AL-LINE_TOUCH_HOLD-{code}-{line}", f"{name} 回踩{lcn}不破（14:45 判定）提醒",
                         [{"metric": "day_low", "code": code, "line": line, "op": "<=", "value": 0},
                          {"metric": "price_vs_line", "code": code, "line": line, "op": ">=", "value": 0}], args, lcn, default_win=TOUCH_WINDOW)

    op = {"PRICE_BELOW": "<", "MA_BELOW": "<", "LINE_BELOW": "<", "PRICE_ABOVE": ">", "MA_ABOVE": ">",
          "CHANGE_PCT": ">=" if (args.dir or "up") == "up" else "<="}[alert_type]
    if getattr(args, "dynamic", False) and alert_type in DYNAMIC_TYPES:
        line = args.line if alert_type == "LINE_BELOW" else args.ma
        lcn = LINE_CN.get(line) or MA_CN.get(line) or line
        return _mk_entry(f"AL-{alert_type}-{code}-{line}", f"{name} {_VERB[alert_type]} {lcn}（动态）提醒",
                         [{"metric": "price_vs_line", "code": code, "line": line, "dynamic": True, "op": op, "value": 0}],
                         args, lcn, **({"require_cross_down": True} if args.cross_down else {}))

    if alert_type == "CHANGE_PCT":
        param, tag = f"{'up' if op == '>=' else 'down'}{args.value:g}", ("跌幅" if op == "<=" else "涨幅")
        theme = f"{name} {'涨幅' if op == '>=' else '跌幅'}达 {args.value:g}% 提醒"
    elif alert_type in ("MA_BELOW", "MA_ABOVE"):
        param, tag = args.ma, MA_CN.get(str(args.ma)) or str(args.ma)
        theme = f"{name} {_VERB[alert_type]} {MA_CN.get(args.ma, args.ma)}({value:g}) 提醒"
    elif alert_type == "LINE_BELOW":
        param, tag, theme = args.line, LINE_CN.get(str(args.line)), f"{name} 跌破 {LINE_CN[args.line]}({value:g}) 提醒"
    else:
        param, tag, theme = f"{value:g}", (getattr(args, "tag", None) or "价位"), f"{name} {_VERB[alert_type]} {value:g} 提醒"
    return _mk_entry(f"AL-{alert_type}-{code}-{param}", theme,
                     [{"metric": "change_pct" if alert_type == "CHANGE_PCT" else "stock_price", "code": code, "op": op, "value": value}],
                     args, tag, **({"require_cross_down": True} if (alert_type == "PRICE_BELOW" or args.cross_down) else {}))


def structural_check(entry: Dict[str, Any]) -> List[str]:
    errs = [f"缺必填键 {k}" for k in REQUIRED_PLAN_KEYS if not entry.get(k) and entry.get(k) != 0]
    sev, ex_, cp = entry.get("severity"), str(entry.get("exit") or "").upper(), entry.get("confirm_points")
    c = entry.get("condition") or {}
    terms = c.get("terms") or []
    for bad, msg in (
        (sev not in ("notify", "alert"), f"severity 须为 notify（L2 直推）或 alert（L1 唤醒），收到 {sev}"),
        (ex_ == "L1" and sev != "alert", "exit=L1 的条目 severity 必须为 alert（系统级只唤醒夏天）"),
        (ex_ == "L2" and sev == "alert", "severity=alert 的条目不能挂 L2（互斥：不能既唤醒又直推）"),
        ("hysteresis_exit" in entry, "预警条目禁止写 hysteresis_exit（破坏「每天最多 1 次」语义）"),
        (not isinstance(cp, int) or isinstance(cp, bool) or cp < 1, f"confirm_points 须 ≥1 整数，收到 {cp}"),
        (str(c.get("logic") or "").upper() not in LOGICS, f"condition.logic 非法：{c.get('logic')}"),
        (not terms, "condition.terms 为空"),
        (entry.get("require_cross_down") is not None and not isinstance(entry.get("require_cross_down"), bool), f"require_cross_down 须布尔，收到 {entry.get('require_cross_down')}"),
    ):
        if bad:
            errs.append(msg)
    for t in terms:
        if not isinstance(t, dict):
            errs.append(f"term 非对象：{t}")
            continue
        for bad, msg in (
            (t.get("op") not in OPS, f"算子非白名单：{t.get('op')}"),
            (not t.get("metric"), "term 缺 metric"),
            (not t.get("code"), "term 缺 code（预警必须有标的）"),
            (t.get("line") is not None and t.get("line") not in LINE_KINDS, f"term.line 非法：{t.get('line')}（可选 {'/'.join(LINE_KINDS)}）"),
            (not isinstance(t.get("value"), (int, float)) or isinstance(t.get("value"), bool), f"term 阈值非数值：{t.get('value')}"),
        ):
            if bad:
                errs.append(msg)
    ttl, exp = entry.get("ttl_days"), entry.get("expires_at")
    if ttl is not None and (isinstance(ttl, bool) or not isinstance(ttl, int) or not (AS.TTL_DAYS_MIN <= ttl <= AS.TTL_DAYS_MAX)):
        errs.append(f"ttl_days 须为 {AS.TTL_DAYS_MIN}..{AS.TTL_DAYS_MAX} 整数或 None，收到 {ttl}")
    if exp is not None and (not isinstance(exp, str) or len(exp) != 10 or AS.parse_date10(exp) is None):
        errs.append(f"expires_at 须为 YYYY-MM-DD 或 None，收到 {exp}")
    return errs


def protection_conflicts(code: str, value: float, bp_path: Optional[str] = None) -> List[str]:
    bp, fv, out = AS.read_json_dict(bp_path or BP_FILE) or {}, float(value), []
    _hit = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and abs(float(v) - fv) < PRICE_EPS
    for op in bp.get("operations") or []:
        if isinstance(op, dict) and str(op.get("ts_code")) == str(code):
            out.extend(f"operations[{op.get('name') or code}].key_levels.{k}={v:g}" for k, v in (op.get("key_levels") or {}).items() if _hit(v))
    for wl in bp.get("watch_levels") or []:
        if isinstance(wl, dict) and str(wl.get("ts_code")) == str(code) and _hit(wl.get("price")):
            out.append(f"watch_levels[{wl.get('name') or code}].{wl.get('level_type')}={wl['price']:g}")
    return out
