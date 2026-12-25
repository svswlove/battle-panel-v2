# -*- coding: utf-8 -*-
"""app/plugins/sim/analytics.py · 账本行为归因、MAE/MFE、Tiltmeter 与毒舌复盘单生成器。"""
from __future__ import annotations

import datetime as _dt
import math
from collections import defaultdict, deque
from typing import Any, Callable

from app.plugins.sim._helpers import DEFAULT_INITIAL_CASH, calc_return_pct, norm_date8 as _d8, parse_hhmm as _parse_hhmm
from app.plugins.sim.matching import compute_equity

__all__ = ["build_round_trips", "compute_benchmarks", "compute_summary", "compute_tiltmeter", "generate_postmortem_markdown"]

_VIOLATION_CODES: frozenset[str] = frozenset({"RED_GATE", "OVER_CAP", "NO_STOP_LOSS", "OVER_CONCENTRATED"})
_TILT_MOOD_KEYWORDS: tuple[str, ...] = ("上头", "FOMO", "不甘", "恐慌", "报复", "急躁", "冲动", "赌")

def _calendar_days(d1: str, d2: str) -> int:
    a, b = _d8(d1), _d8(d2)
    if not a or not b:
        return 0
    try:
        return max(0, (_dt.datetime.strptime(b, "%Y%m%d").date() - _dt.datetime.strptime(a, "%Y%m%d").date()).days)
    except ValueError:
        return 0

def _extract_flag_codes(raw_flags: Any) -> list[str]:
    return [c for item in raw_flags if (c := item.strip() if isinstance(item, str) else (str(item.get("code") or "").strip() if isinstance(item, dict) else ""))] if isinstance(raw_flags, list) else []

def _index_decisions(decisions: list[dict[str, Any]] | None) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str, str], list[dict[str, Any]]]]:
    by_order: dict[str, dict[str, Any]] = {}
    by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for dec in (decisions or []):
        if not isinstance(dec, dict):
            continue
        if oid := str(dec.get("order_id") or ""):
            by_order[oid] = dec
        by_key[(_d8(dec.get("trade_date")), str(dec.get("ts_code") or "").upper(), str(dec.get("action") or "").upper())].append(dec)
    return by_order, by_key

def _extract_env_regime(env: Any) -> tuple[str, str]:
    if not isinstance(env, dict):
        return "未知", "未知"
    rb, sb = env.get("regime"), env.get("sentiment")
    reg = str(rb.get("state") or "") if isinstance(rb, dict) else (rb if isinstance(rb, str) else "")
    stg = str(sb.get("stage") or "") if isinstance(sb, dict) else (sb if isinstance(sb, str) else "")
    return reg or "未知", stg or "未知"

def _ts_hm(ts_raw: Any) -> int | None:
    s = str(ts_raw or "").strip()
    if " " in s:
        s = s.split(" ", 1)[1].strip()
    elif "T" in s:
        s = s.split("T", 1)[1].strip()
    else:
        return None
    hm = _parse_hhmm(s)
    return hm if 915 <= hm <= 1500 else None

def _compute_excursion(
    ts_code: str, entry_date: str, exit_date: str, entry_price: float, exit_price: float,
    price_series_fn: Callable[[str, str, str], list[dict[str, Any]]] | None, *,
    max_date: str | None = None, max_time: str | None = None, entry_ts: str = "", exit_ts: str = "",
) -> tuple[float | None, float | None, float | None, int | None, int, bool]:
    if not callable(price_series_fn) or entry_price <= 0 or exit_price <= 0 or not entry_date or not exit_date:
        return None, None, None, None, 0, False
    md8, mhm = (_d8(max_date) if max_date else ""), (_parse_hhmm(max_time) if max_time else 1500)
    try:
        raw_end = (_dt.datetime.strptime(exit_date, "%Y%m%d").date() + _dt.timedelta(days=14)).strftime("%Y%m%d")
        end_probe = min(raw_end, md8) if md8 else raw_end
        if end_probe < entry_date:
            return None, None, None, None, 0, False
        bars = price_series_fn(ts_code, entry_date, end_probe) or []
    except Exception:  # noqa: BLE001
        return None, None, None, None, 0, False
    iw_fn = getattr(price_series_fn, "intraday_window_bar", None)
    en_hm, ex_hm = _ts_hm(entry_ts), _ts_hm(exit_ts)
    if md8 and exit_date == md8 and mhm < 1500:
        ex_hm = min(ex_hm, mhm) if ex_hm is not None else mhm
    hold_bars, post_bars = [], []
    entry_dbar = exit_dbar = None
    for b in bars:
        if isinstance(b, dict) and (bd := _d8(b.get("trade_date") or b.get("date") or b.get("t"))):
            if md8 and bd > md8:
                continue
            if bd == entry_date:
                entry_dbar = b
            if bd == exit_date:
                exit_dbar = b
            if entry_date <= bd <= exit_date:
                hb = b
                if callable(iw_fn):
                    lo_hm = en_hm if (bd == entry_date and en_hm is not None and en_hm > 930) else None
                    hi_hm = ex_hm if (bd == exit_date and ex_hm is not None and ex_hm < 1500) else None
                    if lo_hm is not None or hi_hm is not None:
                        try:
                            ib = iw_fn(ts_code, bd, min_hm=lo_hm, max_hm=hi_hm, ref_daily_bar=b)
                        except TypeError:
                            ib = iw_fn(ts_code, bd, min_hm=lo_hm, max_hm=hi_hm)
                        if ib is not None:
                            hb = ib
                hold_bars.append(hb)
            elif bd > exit_date:
                post_bars.append(b)

    def _reanchor_px(px: float, dbar: dict[str, Any] | None) -> float:
        if not isinstance(dbar, dict):
            return px
        rc, ac = float(dbar.get("raw_close") or 0.0), float(dbar.get("close") or 0.0)
        rh, rl = float(dbar.get("raw_high") or 0.0), float(dbar.get("raw_low") or 0.0)
        ah, al = float(dbar.get("high") or 0.0), float(dbar.get("low") or 0.0)
        if rc <= 0 or ac <= 0 or (abs(ac - rc) <= 1e-6 and abs(ah - rh) <= 1e-6):
            return px
        s = ((ah - al) / (rh - rl)) if (rh - rl > 1e-4 and ah > al) else (ac / rc)
        adj = px * s + (ac - rc * s)
        return adj if adj > 0 else px

    q_entry = _reanchor_px(entry_price, entry_dbar or (hold_bars[0] if hold_bars else None))
    q_exit = _reanchor_px(exit_price, exit_dbar or (hold_bars[-1] if hold_bars else None))
    mae = mfe = post_mfe = hold_tdays = None
    if hold_bars:
        min_lo = min(min(float(b.get("low") or b.get("l") or b.get("raw_low") or q_entry) for b in hold_bars), q_entry, q_exit)
        max_hi = max(max(float(b.get("high") or b.get("h") or b.get("raw_high") or q_entry) for b in hold_bars), q_entry, q_exit)
        mae, mfe, hold_tdays = round(min(0.0, (min_lo / q_entry - 1.0) * 100.0), 2), round(max(0.0, (max_hi / q_entry - 1.0) * 100.0), 2), max(0, len(hold_bars) - 1)
    p5 = post_bars[:5]
    if p5 and (max_after := max(float(b.get("high") or b.get("h") or b.get("raw_high") or 0.0) for b in p5)) > 0:
        post_mfe = round(max(0.0, (max_after / q_exit - 1.0) * 100.0), 2)
    comp_days = sum(1 for b in p5 if not (md8 and _d8(b.get("trade_date") or b.get("date")) == md8 and mhm < 1500))
    win_complete = (comp_days >= 5) if md8 else bool(p5)
    return mae, mfe, post_mfe, hold_tdays, comp_days, win_complete

def build_round_trips(executions: list[dict[str, Any]], decisions: list[dict[str, Any]] | None = None, price_series_fn: Callable[[str, str, str], list[dict[str, Any]]] | None = None, *, max_date: str | None = None, max_time: str | None = None) -> list[dict[str, Any]]:
    by_order, by_key = _index_decisions(decisions)
    md8_lim, mhm_lim = (_d8(max_date) if max_date else ""), (_parse_hhmm(max_time) if max_time else 2400)
    filtered_execs = []
    for e in (executions or []):
        if not isinstance(e, dict):
            continue
        ed8 = _d8(e.get("trade_date"))
        if md8_lim and ed8 > md8_lim:
            continue
        if md8_lim and max_time and ed8 == md8_lim and (ehm := _ts_hm(e.get("ts"))) is not None and ehm > mhm_lim:
            continue
        filtered_execs.append(e)
    ordered = sorted(filtered_execs, key=lambda e: (_d8(e.get("trade_date")), str(e.get("ts") or ""), str(e.get("exec_id") or "")))
    open_lots: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
    acc: dict[str, dict[str, Any]] = {}
    trips: list[dict[str, Any]] = []

    def _finalize(code: str, status: str) -> None:
        if not (cur := acc.pop(code, None)) or cur["closed_qty"] <= 0:
            return
        qty = cur["closed_qty"]
        entry_px, exit_px = round(cur["buy_notional"] / qty, 4), round(cur["sell_notional"] / qty, 4)
        fees = round(cur["fees"], 2)
        pnl = round(cur["sell_notional"] - cur["buy_notional"] - fees, 2)
        cost_base = cur["buy_notional"] + cur["buy_fees"]
        pnl_pct = round((pnl / cost_base) * 100.0, 2) if cost_base > 0 else 0.0
        r_mult = round(pnl / cur["risk_1r_total"], 2) if cur["risk_1r_total"] > 1e-6 else None
        mae, mfe, post_mfe, hold_tdays, post_win_days, post_win_ok = _compute_excursion(
            code, cur["entry_date"], cur["exit_date"], entry_px, exit_px, price_series_fn,
            max_date=max_date, max_time=max_time, entry_ts=cur.get("entry_ts") or "", exit_ts=cur.get("exit_ts") or "",
        )
        flags = sorted(cur["flags"])
        sl_first = cur["first_stop_loss"]
        is_plan_stop = bool(pnl < 0 and sl_first is not None and exit_px <= float(sl_first) * 1.015)
        gap_slip_r = round(r_mult + 1.0, 2) if (is_plan_stop and r_mult is not None and r_mult < -1.05) else None
        trips.append({
            "round_trip_id": f"rt_{len(trips) + 1:04d}", "ts_code": code, "name": cur["name"], "status": status,
            "entry_date": cur["entry_date"], "exit_date": cur["exit_date"],
            "hold_days": hold_tdays if hold_tdays is not None else _calendar_days(cur["entry_date"], cur["exit_date"]),
            "qty": qty, "entry_price": entry_px, "exit_price": exit_px, "fees": fees, "pnl": pnl, "pnl_pct": pnl_pct,
            "stop_loss_1r": sl_first, "r_multiple": r_mult, "is_plan_stop": is_plan_stop,
            "exit_kind": "plan_stop" if is_plan_stop else ("profit_take" if pnl > 0 else "loss_cut"),
            "gap_slippage_r": gap_slip_r,
            "mae_pct": mae, "mfe_pct": mfe, "post_exit_mfe_pct": post_mfe,
            "post_exit_window_days": post_win_days, "post_exit_window_complete": post_win_ok,
            "capture_ratio": round(pnl_pct / mfe, 3) if (mfe is not None and mfe > 0.1) else None,
            "is_sold_too_early": bool(post_win_ok and (not is_plan_stop) and pnl > 0 and post_mfe is not None and post_mfe >= 5.0),
            "discipline_flags": flags, "discipline_status": "violation" if any(c in _VIOLATION_CODES for c in flags) else "plan",
            "logic_tag": cur["logic_tag"] or "未标记", "mood_tag": cur["mood_tag"] or "",
            "env_regime": cur["env_regime"] or "未知", "sentiment_stage": cur["sentiment_stage"] or "未知",
        })
    for ex in ordered:
        code, side = str(ex.get("ts_code") or "").upper(), str(ex.get("side") or "").upper()
        qty, px, fee, d8 = int(ex.get("qty") or 0), float(ex.get("price") or 0.0), float(ex.get("fee") or 0.0), _d8(ex.get("trade_date"))
        if not code or qty <= 0 or px <= 0:
            continue
        oid = str(ex.get("order_id") or "")
        dec = by_order.get(oid) if (oid and oid in by_order) else ((cands := by_key.get((d8, code, side))) and cands[0] or None)
        flags = set(_extract_flag_codes(ex.get("discipline_flags"))) | (set(_extract_flag_codes(dec.get("discipline_flags"))) if dec else set())
        logic_tag = str(ex.get("logic_tag") or ex.get("tag") or (dec.get("logic_tag") if dec else "") or "")
        mood_tag = str(ex.get("mood_tag") or (dec.get("mood_tag") if dec else "") or "")
        sl = ex.get("stop_loss_1r") if ex.get("stop_loss_1r") is not None else (dec.get("stop_loss_1r") if dec else None)
        env_regime, sent_stage = _extract_env_regime(dec.get("env_snapshot") if dec else ex.get("env_snapshot"))
        if side == "BUY":
            open_lots[code].append({
                "qty": qty, "price": px, "fee_per_share": fee / qty, "trade_date": d8, "ts": str(ex.get("ts") or ""),
                "name": str(ex.get("name") or ""), "stop_loss_1r": float(sl) if sl is not None else None,
                "flags": flags, "logic_tag": logic_tag, "mood_tag": mood_tag,
                "env_regime": env_regime, "sentiment_stage": sent_stage,
            })
        elif side == "SELL" and open_lots[code]:
            lots_q, rem, sell_fps = open_lots[code], qty, fee / qty
            cur = acc.setdefault(code, {
                "name": str(ex.get("name") or ""), "entry_date": d8, "exit_date": d8, "entry_ts": "", "exit_ts": "",
                "closed_qty": 0, "buy_notional": 0.0, "sell_notional": 0.0, "buy_fees": 0.0, "fees": 0.0,
                "risk_1r_total": 0.0, "first_stop_loss": None, "flags": set(),
                "logic_tag": "", "mood_tag": "", "env_regime": "", "sentiment_stage": "",
            })
            while rem > 0 and lots_q:
                lot = lots_q[0]
                take = min(rem, int(lot["qty"]))
                if cur["closed_qty"] == 0 or (lot["trade_date"] and lot["trade_date"] < cur["entry_date"]):
                    cur["entry_date"], cur["entry_ts"] = (lot["trade_date"] or cur["entry_date"]), str(lot.get("ts") or cur["entry_ts"])
                ex_ts_s = str(ex.get("ts") or "")
                if d8 > cur["exit_date"] or (d8 == cur["exit_date"] and ex_ts_s >= cur["exit_ts"]):
                    cur["exit_date"], cur["exit_ts"] = d8, ex_ts_s
                cur["name"] = cur["name"] or lot["name"] or str(ex.get("name") or "")
                cur["closed_qty"] += take
                cur["buy_notional"] += take * lot["price"]
                cur["sell_notional"] += take * px
                bf = take * lot["fee_per_share"]
                cur["buy_fees"] += bf
                cur["fees"] += bf + take * sell_fps
                if lot["stop_loss_1r"] is not None and lot["stop_loss_1r"] < lot["price"]:
                    cur["risk_1r_total"] += take * (lot["price"] - lot["stop_loss_1r"])
                    cur["first_stop_loss"] = cur["first_stop_loss"] if cur["first_stop_loss"] is not None else lot["stop_loss_1r"]
                cur["flags"].update(lot["flags"], flags)
                cur["logic_tag"] = cur["logic_tag"] or lot["logic_tag"]
                cur["mood_tag"] = cur["mood_tag"] or lot["mood_tag"]
                if not cur["env_regime"] and lot["env_regime"] != "未知":
                    cur["env_regime"] = lot["env_regime"]
                if not cur["sentiment_stage"] and lot["sentiment_stage"] != "未知":
                    cur["sentiment_stage"] = lot["sentiment_stage"]
                lot["qty"] -= take
                rem -= take
                if lot["qty"] <= 0:
                    lots_q.popleft()
            if not lots_q:
                _finalize(code, "closed")
    for code in list(acc):
        _finalize(code, "partial_closed")
    trips.sort(key=lambda r: (r["exit_date"], r["entry_date"], r["round_trip_id"]))
    return trips

def compute_tiltmeter(decisions: list[dict[str, Any]] | None, round_trips: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    score, loss_streak, series = 0.0, 0, []
    rt_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rt in (round_trips or []):
        rt_by_date[_d8(rt.get("exit_date"))].append(rt)
    for d in (decisions or []):
        if not isinstance(d, dict):
            continue
        action, flags = str(d.get("action") or "PASS").upper(), _extract_flag_codes(d.get("discipline_flags"))
        mood, d8 = str(d.get("mood_tag") or ""), _d8(d.get("trade_date"))
        delta = sum(25.0 if c in _VIOLATION_CODES else 10.0 for c in flags) + (20.0 if any(kw in mood for kw in _TILT_MOOD_KEYWORDS) else 0.0)
        if action == "PASS" and not flags:
            delta -= 12.0
        elif not flags and delta == 0.0:
            delta -= 8.0
        for rt in rt_by_date.get(d8, []):
            if float(rt.get("pnl") or 0.0) < 0:
                loss_streak += 1
                delta += 10.0 if loss_streak >= 2 else 0.0
            else:
                loss_streak = 0
        score = max(0.0, min(100.0, score + delta))
        series.append({
            "ts": str(d.get("ts") or ""), "trade_date": d8, "action": action,
            "ts_code": str(d.get("ts_code") or ""), "mood_tag": mood, "flags": flags, "score": round(score, 1),
        })
    level = "overheated" if score >= 75 else ("tilted" if score >= 45 else ("warm" if score >= 20 else "calm"))
    return {"current_score": round(score, 1), "max_score": round(max((x["score"] for x in series), default=0.0), 1), "level": level, "series": series}

def compute_benchmarks(benchmark_bars: list[dict[str, Any]] | None, total_return_pct: float) -> dict[str, Any]:
    """计算 Buy & Hold 与 MA5 机械止损基准对比。"""
    empty = {"available": False, "buy_and_hold_pct": None, "ma5_stop_pct": None, "alpha_vs_bh_pct": None, "alpha_vs_ma5_pct": None}
    bars = [b for b in (benchmark_bars or []) if isinstance(b, dict)]
    if len(bars) < 2:
        return empty
    closes = [float(b.get("close") or b.get("raw_close") or 0.0) for b in bars]
    first_px, last_px = float(bars[0].get("open") or bars[0].get("raw_open") or closes[0]), closes[-1]
    if first_px <= 0 or last_px <= 0:
        return empty
    bh_pct, holding, entry, nav = round((last_px / first_px - 1.0) * 100.0, 2), True, first_px, 1.0
    for i, c in enumerate(closes):
        if i >= 4:
            ma5 = sum(closes[i - 4:i + 1]) / 5.0
            if holding and c < ma5:
                nav, holding = nav * (c / entry), False
            elif not holding and c > ma5:
                entry, holding = c, True
    if holding and entry > 0:
        nav *= closes[-1] / entry
    ma5_pct = round((nav - 1.0) * 100.0, 2)
    return {
        "available": True, "buy_and_hold_pct": bh_pct, "ma5_stop_pct": ma5_pct,
        "alpha_vs_bh_pct": round(total_return_pct - bh_pct, 2), "alpha_vs_ma5_pct": round(total_return_pct - ma5_pct, 2),
    }

def _avg(vals: list[float], digits: int = 2) -> float | None:
    return round(sum(vals) / len(vals), digits) if vals else None

def _bucket_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not (n := len(rows)):
        return {"count": 0, "win_rate": 0.0, "total_pnl": 0.0, "avg_pnl_pct": 0.0, "avg_r": None}
    return {
        "count": n, "win_rate": round(sum(1 for r in rows if float(r.get("pnl") or 0.0) > 0) / n * 100.0, 2),
        "total_pnl": round(sum(float(r.get("pnl") or 0.0) for r in rows), 2),
        "avg_pnl_pct": round(sum(float(r.get("pnl_pct") or 0.0) for r in rows) / n, 2),
        "avg_r": _avg([float(r["r_multiple"]) for r in rows if r.get("r_multiple") is not None]),
    }

def _curve_risk_metrics(curve: list[dict[str, Any]]) -> tuple[float, float | None]:
    vals = [v for pt in curve if isinstance(pt, dict) and (v := float(pt.get("equity") or 0.0)) > 0]
    if not vals:
        return 0.0, None
    peak, max_dd = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        max_dd = max(max_dd, (peak - v) / peak * 100.0)
    rets = [vals[i] / vals[i - 1] - 1.0 for i in range(1, len(vals)) if vals[i - 1] > 0]
    if len(rets) < 2:
        return round(max_dd, 2), None
    mean_r = sum(rets) / len(rets)
    std = math.sqrt(sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1))
    return round(max_dd, 2), (round((mean_r / std) * math.sqrt(252.0), 2) if std > 1e-12 else None)

def compute_summary(state: dict[str, Any], executions: list[dict[str, Any]], decisions: list[dict[str, Any]], round_trips: list[dict[str, Any]], *, benchmark_bars: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    eq, init_cash = compute_equity(state), float(state.get("initial_cash") or DEFAULT_INITIAL_CASH)
    total_ret = calc_return_pct(eq["equity"], init_cash)
    rts = list(round_trips or [])
    n = len(rts)
    wins, losses = [r for r in rts if float(r.get("pnl") or 0.0) > 0], [r for r in rts if float(r.get("pnl") or 0.0) <= 0]
    avg_win = round(sum(float(r["pnl_pct"]) for r in wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(sum(float(r["pnl_pct"]) for r in losses) / len(losses), 2) if losses else 0.0
    gross_win, gross_loss, p_win = sum(float(r["pnl"]) for r in wins), abs(sum(float(r["pnl"]) for r in losses)), (len(wins) / n if n > 0 else 0.0)
    max_dd, sharpe = _curve_risk_metrics(state.get("equity_curve") or [])
    plan_stats = _bucket_stats([r for r in rts if r.get("discipline_status") != "violation"])
    viol_stats = _bucket_stats([r for r in rts if r.get("discipline_status") == "violation"])
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rts:
        grouped[(str(r.get("env_regime") or "未知"), str(r.get("logic_tag") or "未标记"))].append(r)
    realized = round(float(state.get("realized_pnl") or 0.0), 2)
    open_pos_cnt = sum(1 for p in (state.get("positions") or {}).values() if isinstance(p, dict) and int(p.get("qty") or 0) > 0)
    return {
        "initial_cash": round(init_cash, 2), "equity": eq["equity"], "cash": eq["cash"],
        "market_value": eq["market_value"], "position_ratio": eq["position_ratio"],
        "total_return_pct": total_ret, "realized_pnl": realized,
        "unrealized_pnl": round(eq["equity"] - init_cash - realized, 2),
        "total_fees": round(sum(float(e.get("fee") or 0.0) for e in (executions or []) if isinstance(e, dict)), 2),
        "trade_count": n, "roundtrip_count": n, "open_position_count": open_pos_cnt,
        "trade_count_note": "trade_count 统计已平仓回合数（roundtrip_count）；未平仓持仓见 open_position_count，单笔成交见 fill_count。",
        "exec_count": len(executions or []), "fill_count": len(executions or []), "decision_count": len(decisions or []),
        "win_count": len(wins), "loss_count": len(losses), "win_rate": round(p_win * 100.0, 2),
        "avg_win_pct": avg_win, "avg_loss_pct": avg_loss,
        "payoff_ratio": round(avg_win / abs(avg_loss), 2) if abs(avg_loss) > 1e-6 else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 1e-6 else (None if gross_win == 0 else 99.0),
        "expectancy_pct": round(p_win * avg_win + (1.0 - p_win) * avg_loss, 2) if n > 0 else 0.0,
        "avg_r": _avg([float(r["r_multiple"]) for r in rts if r.get("r_multiple") is not None]),
        "max_drawdown_pct": max_dd, "sharpe_approx": sharpe,
        "avg_mae_pct": _avg([float(r["mae_pct"]) for r in rts if r.get("mae_pct") is not None]),
        "avg_mfe_pct": _avg([float(r["mfe_pct"]) for r in rts if r.get("mfe_pct") is not None]),
        "avg_capture_ratio": _avg([float(r["capture_ratio"]) for r in rts if r.get("capture_ratio") is not None], 3),
        "avg_post_exit_mfe_pct": _avg([float(r["post_exit_mfe_pct"]) for r in rts if r.get("post_exit_window_complete") is True and r.get("post_exit_mfe_pct") is not None]),
        "sold_too_early_count": sum(1 for r in rts if r.get("is_sold_too_early")),
        "plan_stop_count": sum(1 for r in rts if r.get("is_plan_stop")),
        "gap_through_1r_count": sum(1 for r in rts if r.get("gap_slippage_r") is not None),
        "avg_gap_slippage_r": _avg([float(r["gap_slippage_r"]) for r in rts if r.get("gap_slippage_r") is not None]),
        "discipline_breakdown": {"plan": plan_stats, "violation": viol_stats, "violation_cost_pnl": viol_stats["total_pnl"]},
        "tiltmeter": compute_tiltmeter(decisions, rts),
        "regime_logic_matrix": [{"env_regime": reg, "logic_tag": tag, **_bucket_stats(grp)} for (reg, tag), grp in sorted(grouped.items())],
        "benchmarks": compute_benchmarks(benchmark_bars, total_ret),
    }

def _fmt(val: Any, suffix: str = "", digits: int = 2) -> str:
    if val is None:
        return "—"
    try:
        return f"{float(val):.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return str(val)

def generate_postmortem_markdown(universe: dict[str, Any], summary: dict[str, Any], round_trips: list[dict[str, Any]], premarket_note: str = "") -> str:
    name = str(universe.get("name") or universe.get("uid") or "未命名宇宙")
    disc, tilt, bench = summary.get("discipline_breakdown") or {}, summary.get("tiltmeter") or {}, summary.get("benchmarks") or {}
    plan, viol = disc.get("plan") or {}, disc.get("violation") or {}
    lines = [
        f"# 🔪 毒舌纪律手术刀复盘单 · {name}", "",
        f"- **模式 / 日期**：`{universe.get('mode') or ''}` / `{universe.get('trade_date') or ''}`",
        f"- **总收益 / 净值**：`{_fmt(summary.get('total_return_pct'), '%')}`（净值 `{_fmt(summary.get('equity'))}` / 初始 `{_fmt(summary.get('initial_cash'))}`）",
        f"- **胜率 / 盈亏比 / 期望值**：`{_fmt(summary.get('win_rate'), '%')}` / `{_fmt(summary.get('payoff_ratio'))}` / `{_fmt(summary.get('expectancy_pct'), '%')}`（平均 R：`{_fmt(summary.get('avg_r'), 'R')}`）",
        f"- **最大回撤 / 近似 Sharpe / 总费用**：`{_fmt(summary.get('max_drawdown_pct'), '%')}` / `{_fmt(summary.get('sharpe_approx'))}` / `{_fmt(summary.get('total_fees'))}` 元",
        f"- **上头指数（Tiltmeter）**：当前 `{_fmt(tilt.get('current_score'), '', 1)}` / 峰值 `{_fmt(tilt.get('max_score'), '', 1)}`（状态：`{tilt.get('level', 'calm')}`）",
    ]
    if bench.get("available"):
        lines.append(f"- **基准对照**：Buy&Hold `{_fmt(bench.get('buy_and_hold_pct'), '%')}`（超额 `{_fmt(bench.get('alpha_vs_bh_pct'), '%')}`） ｜ 机械 MA5 `{_fmt(bench.get('ma5_stop_pct'), '%')}`（超额 `{_fmt(bench.get('alpha_vs_ma5_pct'), '%')}`）")
    if premarket_note and str(premarket_note).strip():
        lines.extend(["", "## 1. 盘前预判对照", "", str(premarket_note).strip()])
    lines.extend([
        "", "## 2. 纪律解剖（计划内 vs 违纪冲动）", "",
        "| 类别 | 回合数 | 胜率 | 累计盈亏(元) | 平均收益率 | 平均 R |", "|---|---:|---:|---:|---:|---:|",
        f"| ✅ 计划合规 | {plan.get('count', 0)} | {_fmt(plan.get('win_rate'), '%')} | {_fmt(plan.get('total_pnl'))} | {_fmt(plan.get('avg_pnl_pct'), '%')} | {_fmt(plan.get('avg_r'), 'R')} |",
        f"| 🚨 违纪冲动 | {viol.get('count', 0)} | {_fmt(viol.get('win_rate'), '%')} | {_fmt(viol.get('total_pnl'))} | {_fmt(viol.get('avg_pnl_pct'), '%')} | {_fmt(viol.get('avg_r'), 'R')} |",
    ])
    verdicts: list[str] = []
    if int(viol.get("count") or 0) > 0:
        vpnl = float(viol.get("total_pnl") or 0.0)
        verdicts.append(
            f"**违纪直接放血 `{vpnl:.2f}` 元**：管不住手是最大利润黑洞，把违纪单全删掉你的曲线立刻好看一截。"
            if vpnl < 0 else f"**危险的“违纪赚钱”（`+{vpnl:.2f}` 元）**：市场这次奖励了你的坏习惯，下一次加倍奉还。"
        )
    if int(summary.get("sold_too_early_count") or 0) > 0:
        verdicts.append(f"**卖飞 `{summary['sold_too_early_count']}` 笔**（盈利单卖后 5 日最高平均再涨 `{_fmt(summary.get('avg_post_exit_mfe_pct'), '%')}`），盈利单拿不住、稍微震荡就吓跑。")
    if int(summary.get("gap_through_1r_count") or 0) > 0:
        verdicts.append(f"**计划止损遭跳空/滑点穿透 `{summary['gap_through_1r_count']}` 笔**（相对 `-1.00R` 平均额外滑点 `{_fmt(summary.get('avg_gap_slippage_r'), 'R')}`；按纪律止损不计入卖飞）。")
    if (cap_ratio := summary.get("avg_capture_ratio")) is not None and float(cap_ratio) < 0.45:
        avg_mfe = summary.get("avg_mfe_pct")
        if avg_mfe is not None and float(avg_mfe) < 3.0:
            verdicts.append(f"**MFE 捕获率仅 `{float(cap_ratio) * 100:.1f}%`（平均 MFE `{float(avg_mfe):.2f}%`）**：持有期最大浮盈有限，买点位置偏差较大。")
        else:
            verdicts.append(f"**MFE 捕获率仅 `{float(cap_ratio) * 100:.1f}%`**：做对方向却吐回大半利润，止盈退出机制亟待打磨。")
    lines.append("")
    lines.extend(f"> 🩺 {v}" for v in (verdicts or ["本轮整体执行纪律干净，继续保持「计划内开仓 + 事前设 1R 止损」的节奏。"]))
    lines.extend(["", "## 3. 逐回合解剖表（含 MAE/MFE 效率尺）", ""])
    if round_trips:
        lines.extend(["| 标的 | 进→出日 | 收益% | R倍数 | MAE% | MFE% | 捕获率 | 卖后5日+ | 逻辑 | 纪律 |", "|---|---|---:|---:|---:|---:|---:|---:|---|---|"])
        for rt in round_trips:
            tf = "🚨" + ",".join(rt.get("discipline_flags") or []) if rt.get("discipline_status") == "violation" else "✅计划"
            pe_col = _fmt(rt.get("post_exit_mfe_pct"), "%") if rt.get("post_exit_window_complete") is not False else f"—(仅{int(rt.get('post_exit_window_days') or 0)}日)"
            lines.append(f"| {rt.get('ts_code')} {rt.get('name', '')} | {rt.get('entry_date')}→{rt.get('exit_date')} | {_fmt(rt.get('pnl_pct'), '%')} | {_fmt(rt.get('r_multiple'), 'R')} | {_fmt(rt.get('mae_pct'), '%')} | {_fmt(rt.get('mfe_pct'), '%')} | {_fmt(rt.get('capture_ratio'))} | {pe_col} | {rt.get('logic_tag', '未标记')} | {tf} |")
    else:
        lines.append("_本轮暂无已结案回合。_")
    if matrix := (summary.get("regime_logic_matrix") or []):
        lines.extend(["", "## 4. 市场 Regime × 买点逻辑归因矩阵", "", "| AMV Regime | 逻辑标签 | 回合数 | 胜率 | 累计盈亏(元) | 平均收益% |", "|---|---|---:|---:|---:|---:|"])
        lines.extend(f"| {r['env_regime']} | {r['logic_tag']} | {r['count']} | {_fmt(r['win_rate'], '%')} | {_fmt(r['total_pnl'])} | {_fmt(r['avg_pnl_pct'], '%')} |" for r in matrix)
    lines.extend([
        "", "## 5. 给 AI 复盘教练的三个拷问",
        "1. 对比上表中的违纪单与计划单，我当下最大的执行漏洞是「逆势硬干」「无止损裸奔」还是「盈利拿不住卖飞」？",
        "2. 结合我的 MAE/MFE 与卖后 5 日最高价，哪些买点位置过差（刚买就深套）、哪些卖点过早？",
        "3. 下一阶段进入 K 线道场重考时，最应该优先固化哪 1 条绝对不许破的交易铁律？",
    ])
    return "\n".join(lines) + "\n"
