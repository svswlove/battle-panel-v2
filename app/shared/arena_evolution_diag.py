# -*- coding: utf-8 -*-
"""app/shared/arena_evolution_diag.py · Agent Arena 进化微观诊断（Clean Move 踏空、限价废单率、计划单转化与 6 行摘要）。"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Callable

MACRO_REGIMES: tuple[str, ...] = ("TAILWIND", "CHOPPY", "HEADWIND")
MACRO_REGIME_CN: dict[str, str] = {
    "TAILWIND": "顺风进攻",
    "CHOPPY": "震荡轮动",
    "HEADWIND": "逆风防守",
}


def norm_d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())[:8]
    return s if len(s) == 8 else ""


def sf(v: Any) -> float | None:
    if v in (None, "") or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def norm_code(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return ""
    if "." in s:
        return s
    if len(s) == 6 and s.isdigit():
        if s.startswith(("92", "4", "8")):
            return f"{s}.BJ"
        return f"{s}.SH" if s[0] in ("6", "5", "9") else f"{s}.SZ"
    return s


def compute_regime_benchmark_alpha(
    equity_points: list[dict[str, Any]],
    daily_regime_map: dict[str, dict[str, Any]],
    *,
    window_days: int = 20,
) -> dict[str, Any]:
    """按 3 档气象分桶计算近 N 交易日席位收益 vs 全 A 基准超额，识别顺风踏空 Cash Drag 与逆风防守 Alpha。"""
    eq_by_d: dict[str, float] = {}
    for pt in (equity_points or []):
        if isinstance(pt, dict) and (d8 := norm_d8(pt.get("date") or pt.get("trade_date"))):
            if (eq := sf(pt.get("equity"))) and eq > 0:
                eq_by_d[d8] = eq
    dates = sorted(daily_regime_map.keys())[-max(1, int(window_days)):]
    buckets: dict[str, dict[str, Any]] = {
        r: {"days": 0, "seat_ret_pct": 0.0, "bench_ret_pct": 0.0, "excess_pct": 0.0, "cash_drag": False, "defensive_alpha": False}
        for r in MACRO_REGIMES
    }
    prev_eq: float | None = None
    for d8 in sorted(eq_by_d):
        if dates and d8 < dates[0]:
            prev_eq = eq_by_d[d8]
    for d8 in dates:
        info = daily_regime_map[d8]
        reg = info.get("macro_regime") or "CHOPPY"
        b_ret = sf(info.get("bench_ret_pct"))
        cur_eq = eq_by_d.get(d8)
        s_ret = ((cur_eq / prev_eq - 1.0) * 100.0) if (cur_eq and prev_eq and prev_eq > 0) else 0.0
        if cur_eq:
            prev_eq = cur_eq
        if b_ret is None:
            continue
        bk = buckets[reg]
        bk["days"] += 1
        bk["seat_ret_pct"] = round(bk["seat_ret_pct"] + s_ret, 2)
        bk["bench_ret_pct"] = round(bk["bench_ret_pct"] + b_ret, 2)
        bk["excess_pct"] = round(bk["seat_ret_pct"] - bk["bench_ret_pct"], 2)

    flags: list[str] = []
    if buckets["TAILWIND"]["days"] >= 2 and buckets["TAILWIND"]["excess_pct"] <= -1.5:
        buckets["TAILWIND"]["cash_drag"] = True
        flags.append(f"CASH_DRAG(顺风期跑输全A {buckets['TAILWIND']['excess_pct']:+.2f}%)")
    if buckets["HEADWIND"]["days"] >= 2 and buckets["HEADWIND"]["excess_pct"] >= 1.0:
        buckets["HEADWIND"]["defensive_alpha"] = True
        flags.append(f"DEFENSIVE_ALPHA(逆风期跑赢全A {buckets['HEADWIND']['excess_pct']:+.2f}%)")
    return {"window_days": len(dates), "by_regime": buckets, "flags": flags}


def compute_clean_move_pass_audit(
    events: list[dict[str, Any]],
    playbooks: list[dict[str, Any]] | None,
    daily_regime_map: dict[str, dict[str, Any]],
    *,
    price_series_fn: Callable[[str, str, str], list[dict[str, Any]]] | None = None,
    default_stop_pct: float = 5.0,
) -> dict[str, Any]:
    """严苛 Clean Move 踏空审计：仅当命中自有招式对口气象 + 后 3 日未先破 -1R 即达 +1.5R 才记 Missed Edge。"""
    active_regs: set[str] = set()
    for pb in (playbooks or []):
        if isinstance(pb, dict) and str(pb.get("status") or "").upper() in ("INCUBATING", "ACTIVE"):
            active_regs.update(str(r).upper() for r in (pb.get("target_regimes") or []) if str(r).upper() in MACRO_REGIMES)
    pass_evs = [
        e for e in (events or [])
        if isinstance(e, dict) and str(e.get("event_type") or "") == "ORDER_PASS" and str(e.get("mode") or "live_paper") == "live_paper"
    ]
    good_pass = missed_edge = choppy_skip = 0
    examples: list[dict[str, Any]] = []
    for ev in pass_evs[-30:]:
        d8 = norm_d8(ev.get("trade_date") or ev.get("ts"))
        mreg = (daily_regime_map.get(d8) or {}).get("macro_regime")
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        cands = [r for r in (pl.get("rejected_candidates") or []) if isinstance(r, dict) and r.get("ts_code")]
        if not cands and pl.get("ts_code"):
            cands = [{"ts_code": pl["ts_code"], "reason": pl.get("reason") or ""}]
        for c in cands[:2]:
            code = norm_code(c.get("ts_code"))
            if not code or not d8 or not callable(price_series_fn):
                continue
            try:
                end_p = (_dt.datetime.strptime(d8, "%Y%m%d").date() + _dt.timedelta(days=10)).strftime("%Y%m%d")
                bars = [b for b in (price_series_fn(code, d8, end_p) or []) if isinstance(b, dict) and norm_d8(b.get("trade_date") or b.get("date")) >= d8]
            except Exception:  # noqa: BLE001
                continue
            if len(bars) < 2:
                continue
            base_px = sf(bars[0].get("close")) or 0.0
            if base_px <= 0:
                continue
            stop_px = base_px * (1.0 - default_stop_pct / 100.0)
            target_px = base_px * (1.0 + default_stop_pct * 1.5 / 100.0)
            hit_stop = hit_clean_target = False
            for fb in bars[1:4]:
                lo = sf(fb.get("low")) or base_px
                hi = sf(fb.get("high")) or base_px
                if lo <= stop_px:
                    hit_stop = True
                    break
                if hi >= target_px:
                    hit_clean_target = True
                    break
            in_pb_reg = (not active_regs) or (mreg in active_regs)
            if hit_clean_target and in_pb_reg:
                missed_edge += 1
                examples.append({"trade_date": d8, "ts_code": code, "macro_regime": mreg, "verdict": "MISSED_EDGE"})
            elif hit_stop:
                good_pass += 1
            else:
                choppy_skip += 1
    return {
        "pass_count": len(pass_evs),
        "good_pass_count": good_pass,
        "missed_edge_count": missed_edge,
        "choppy_skip_count": choppy_skip,
        "examples": examples[-5:],
    }


def compute_unfilled_limit_stats(
    decisions: list[dict[str, Any]] | None,
    executions: list[dict[str, Any]] | None,
    *,
    price_series_fn: Callable[[str, str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """统计 tif='DAY' 收盘失效未成交买单占比及次日平均涨跌（识别地板价逆向选择）。"""
    buy_decs: dict[str, dict[str, Any]] = {}
    expired_oids: list[tuple[str, str, str]] = []
    for d in (decisions or []):
        if not isinstance(d, dict):
            continue
        act = str(d.get("action") or "").upper()
        oid = str(d.get("order_id") or "").strip()
        if act == "BUY" and oid:
            buy_decs[oid] = d
        elif act == "CANCEL" and str(d.get("logic_tag") or "") == "收盘失效" and oid:
            expired_oids.append((oid, norm_d8(d.get("trade_date")), norm_code(d.get("ts_code"))))
    filled_oids = {str(e.get("order_id") or "") for e in (executions or []) if isinstance(e, dict) and str(e.get("side") or "").upper() == "BUY"}
    unfilled_buys = [(oid, d8, code) for oid, d8, code in expired_oids if oid in buy_decs and oid not in filled_oids]
    total_buy_attempts = len(buy_decs)
    rate = round(len(unfilled_buys) / total_buy_attempts * 100.0, 1) if total_buy_attempts else 0.0
    next_rets: list[float] = []
    if callable(price_series_fn):
        for _, d8, code in unfilled_buys[-15:]:
            if not d8 or not code:
                continue
            try:
                end_p = (_dt.datetime.strptime(d8, "%Y%m%d").date() + _dt.timedelta(days=7)).strftime("%Y%m%d")
                bars = [b for b in (price_series_fn(code, d8, end_p) or []) if isinstance(b, dict) and norm_d8(b.get("trade_date") or b.get("date")) >= d8]
                if len(bars) >= 2 and (sf(bars[0].get("close")) or 0) > 0 and (sf(bars[1].get("close")) or 0) > 0:
                    next_rets.append((float(bars[1]["close"]) / float(bars[0]["close"]) - 1.0) * 100.0)
            except Exception:  # noqa: BLE001
                continue
    avg_next = round(sum(next_rets) / len(next_rets), 2) if next_rets else None
    return {
        "total_buy_orders": total_buy_attempts,
        "expired_buy_orders": len(unfilled_buys),
        "unfilled_limit_missed_rate_pct": rate,
        "expired_buy_next_day_avg_pct": avg_next,
    }


def compute_planned_trade_and_ap_stats(
    episodes: list[dict[str, Any]],
    events: list[dict[str, Any]] | None,
    journal_rows: list[dict[str, Any]] | None,
    wake_rules: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """拆分计划单 vs 冲动单 E(R)，并统计盘中哨兵唤醒转化率。"""
    planned_pairs: set[tuple[str, str]] = set()
    for j in (journal_rows or []):
        if not isinstance(j, dict):
            continue
        for c in (j.get("tomorrow_calls") or []):
            if isinstance(c, dict) and (td := norm_d8(c.get("target_trade_date"))) and (sym := norm_code(c.get("symbol"))):
                planned_pairs.add((td, sym))
    rule_codes = {norm_code(r.get("ts_code")) for r in (wake_rules or []) if isinstance(r, dict) and r.get("ts_code")}

    planned_r: list[float] = []
    impulse_r: list[float] = []
    planned_cnt = 0
    for ep in episodes:
        is_plan = (ep["entry_date"], ep["ts_code"]) in planned_pairs or ep["ts_code"] in rule_codes
        if is_plan:
            planned_cnt += 1
        if ep.get("r_multiple") is not None:
            (planned_r if is_plan else impulse_r).append(float(ep["r_multiple"]))
    total_ep = len(episodes)

    ap_wakes = ap_converted = 0
    live_evs = [e for e in (events or []) if isinstance(e, dict) and str(e.get("mode") or "live_paper") == "live_paper"]
    action_days_codes = {
        (norm_d8(e.get("trade_date") or e.get("ts")), norm_code((e.get("payload") or {}).get("ts_code")))
        for e in live_evs if str(e.get("event_type") or "") in ("ORDER_SUBMIT", "ORDER_PASS")
    }
    for e in live_evs:
        if str(e.get("event_type") or "") == "WAKE_HIT":
            pl = e.get("payload") if isinstance(e.get("payload"), dict) else {}
            if not pl.get("ap_exempt", False):
                ap_wakes += 1
                d8 = norm_d8(e.get("trade_date") or e.get("ts"))
                sym = norm_code(pl.get("ts_code"))
                if (d8, sym) in action_days_codes or (d8, "") in action_days_codes:
                    ap_converted += 1

    return {
        "total_episodes": total_ep,
        "planned_episodes": planned_cnt,
        "planned_trade_ratio_pct": round(planned_cnt / total_ep * 100.0, 1) if total_ep else None,
        "planned_expectancy_r": round(sum(planned_r) / len(planned_r), 3) if planned_r else None,
        "impulse_expectancy_r": round(sum(impulse_r) / len(impulse_r), 3) if impulse_r else None,
        "ap_wake_hits": ap_wakes,
        "ap_hit_conversion_pct": round(ap_converted / ap_wakes * 100.0, 1) if ap_wakes else None,
    }


def format_evening_6line_summary(report: dict[str, Any]) -> list[str]:
    """将体检报告浓缩为 6 行高密度晚间 Prompt 首屏摘要（零鸡汤、全客观数据）。"""
    today_reg = str(report.get("today_macro_regime") or "CHOPPY")
    reg_cn = MACRO_REGIME_CN.get(today_reg, today_reg)
    ba = report.get("regime_benchmark_alpha") or {}
    by_reg = ba.get("by_regime") or {}
    alpha_parts = [
        f"{MACRO_REGIME_CN[r]}({by_reg[r]['days']}日)超额{by_reg[r]['excess_pct']:+.1f}%"
        for r in MACRO_REGIMES if isinstance(by_reg.get(r), dict) and by_reg[r].get("days", 0) > 0
    ]
    alpha_txt = " | ".join(alpha_parts) if alpha_parts else "近20日样本积累中"
    flags_txt = (" ⚠" + "、".join(ba.get("flags") or [])) if ba.get("flags") else ""

    pbs = report.get("playbooks") or []
    pb_parts = [
        f"{p['playbook_id']}[{p['status']}{'·休眠' if p.get('dormant_today') else ''} {p['in_regime']['progress']}"
        + (f" E(R)={p['in_regime']['expectancy_r']:+.2f}" if p['in_regime'].get('expectancy_r') is not None else "")
        + "]"
        for p in pbs[:4]
    ]
    pb_txt = "；".join(pb_parts) if pb_parts else "尚未建立正式招式（可用 manage_playbooks 建立 1~2 条）"

    micro = report.get("micro_diagnostics") or {}
    causes = micro.get("excursion_causes") or {}
    cause_txt = " ".join(f"{k}={v}" for k, v in sorted(causes.items()) if v) or "暂无已平仓回合"
    unf = micro.get("unfilled_limit") or {}
    pl_st = micro.get("planned_vs_impulse") or {}
    pa = report.get("pass_audit") or {}
    untagged = (report.get("anti_gaming") or {}).get("untagged_rate_pct", 0.0)

    return [
        f"1) 宏观气象: {today_reg}({reg_cn}) | 近{ba.get('window_days', 0)}日同气象基准超额: {alpha_txt}{flags_txt}",
        f"2) 招式台账: {pb_txt}",
        f"3) 病因分布: {cause_txt}（t1_lock_trap=T+1追高锁死 / stop_too_tight=1R洗出 / exit_weak=卖点差）",
        f"4) 踏空与废单: CleanMove踏空={pa.get('missed_edge_count', 0)} 有效避险={pa.get('good_pass_count', 0)} | 限价失效买单率={unf.get('unfilled_limit_missed_rate_pct', 0.0)}% (次日均涨={unf.get('expired_buy_next_day_avg_pct')})",
        f"5) 计划与AP: 计划单占比={pl_st.get('planned_trade_ratio_pct')}% (计划E(R)={pl_st.get('planned_expectancy_r')} vs 临时E(R)={pl_st.get('impulse_expectancy_r')}) | AP转化={pl_st.get('ap_hit_conversion_pct')}%",
        f"6) 标注与纪律: 未标注率={untagged}% | 实盘完整回合={report.get('episode_count', 0)}（详报仅周度或深查时按需调 get_my_evolution_report）",
    ]
