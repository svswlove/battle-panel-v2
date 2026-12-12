# -*- coding: utf-8 -*-
"""app/plugins/sim/analytics.py · 账本行为归因、MAE/MFE、Tiltmeter 与毒舌复盘单生成器。

纯内存分析，零文件 IO、零数据库直连。
"""
from __future__ import annotations

import datetime as _dt
import math
from collections import defaultdict, deque
from typing import Any, Callable

from app.plugins.sim.matching import compute_equity

__all__ = [
    "build_round_trips",
    "compute_benchmarks",
    "compute_summary",
    "compute_tiltmeter",
    "generate_postmortem_markdown",
]

_VIOLATION_CODES: frozenset[str] = frozenset({
    "RED_GATE",
    "OVER_CAP",
    "NO_STOP_LOSS",
    "OVER_CONCENTRATED",
})
_TILT_MOOD_KEYWORDS: tuple[str, ...] = ("上头", "FOMO", "不甘", "恐慌", "报复", "急躁", "冲动", "赌")


def _d8(val: Any) -> str:
    s = "".join(ch for ch in str(val or "") if ch.isdigit())
    return s[:8] if len(s) >= 8 else ""


def _calendar_days(d1: str, d2: str) -> int:
    a, b = _d8(d1), _d8(d2)
    if not a or not b:
        return 0
    try:
        t1 = _dt.datetime.strptime(a, "%Y%m%d").date()
        t2 = _dt.datetime.strptime(b, "%Y%m%d").date()
        return max(0, (t2 - t1).days)
    except ValueError:
        return 0


def _extract_flag_codes(raw_flags: Any) -> list[str]:
    out: list[str] = []
    if not isinstance(raw_flags, list):
        return out
    for item in raw_flags:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict) and item.get("code"):
            out.append(str(item["code"]).strip())
    return out


def _is_violation_flags(flag_codes: list[str]) -> bool:
    return any(code in _VIOLATION_CODES for code in flag_codes)


def _index_decisions(decisions: list[dict[str, Any]] | None) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str, str], list[dict[str, Any]]]]:
    by_order: dict[str, dict[str, Any]] = {}
    by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for dec in (decisions or []):
        if not isinstance(dec, dict):
            continue
        oid = str(dec.get("order_id") or "")
        if oid:
            by_order[oid] = dec
        key = (_d8(dec.get("trade_date")), str(dec.get("ts_code") or "").upper(), str(dec.get("action") or "").upper())
        by_key[key].append(dec)
    return by_order, by_key


def _extract_env_regime(env: Any) -> tuple[str, str]:
    if not isinstance(env, dict):
        return "未知", "未知"
    regime = ""
    reg_block = env.get("regime")
    if isinstance(reg_block, dict):
        regime = str(reg_block.get("state") or "")
    elif isinstance(reg_block, str):
        regime = reg_block
    stage = ""
    sent_block = env.get("sentiment")
    if isinstance(sent_block, dict):
        stage = str(sent_block.get("stage") or "")
    elif isinstance(sent_block, str):
        stage = sent_block
    return regime or "未知", stage or "未知"


def _compute_excursion(
    ts_code: str,
    entry_date: str,
    exit_date: str,
    entry_price: float,
    exit_price: float,
    price_series_fn: Callable[[str, str, str], list[dict[str, Any]]] | None,
) -> tuple[float | None, float | None, float | None, int | None]:
    """用外部日线价源算 MAE%、MFE%、卖后 5 日最高再涨% 与交易日持有天数。"""
    if not callable(price_series_fn) or entry_price <= 0 or exit_price <= 0 or not entry_date or not exit_date:
        return None, None, None, None
    try:
        # 多取卖后约 12 自然日以覆盖 5 个交易日
        exit_dt = _dt.datetime.strptime(exit_date, "%Y%m%d").date()
        end_probe = (exit_dt + _dt.timedelta(days=14)).strftime("%Y%m%d")
        bars = price_series_fn(ts_code, entry_date, end_probe) or []
    except Exception:  # noqa: BLE001
        return None, None, None, None

    hold_bars: list[dict[str, Any]] = []
    post_bars: list[dict[str, Any]] = []
    for b in bars:
        if not isinstance(b, dict):
            continue
        bd = _d8(b.get("trade_date") or b.get("date") or b.get("t"))
        if not bd:
            continue
        if entry_date <= bd <= exit_date:
            hold_bars.append(b)
        elif bd > exit_date:
            post_bars.append(b)

    mae_pct: float | None = None
    mfe_pct: float | None = None
    hold_tdays: int | None = None
    if hold_bars:
        lows = [float(b.get("raw_low") or b.get("low") or b.get("l") or entry_price) for b in hold_bars]
        highs = [float(b.get("raw_high") or b.get("high") or b.get("h") or entry_price) for b in hold_bars]
        min_lo = min(lows)
        max_hi = max(highs)
        mae_pct = round(min(0.0, (min_lo / entry_price - 1.0) * 100.0), 2)
        mfe_pct = round(max(0.0, (max_hi / entry_price - 1.0) * 100.0), 2)
        hold_tdays = max(0, len(hold_bars) - 1)

    post_exit_mfe: float | None = None
    post5 = post_bars[:5]
    if post5:
        highs_after = [float(b.get("raw_high") or b.get("high") or b.get("h") or 0.0) for b in post5]
        max_after = max(highs_after) if highs_after else 0.0
        if max_after > 0:
            post_exit_mfe = round(max(0.0, (max_after / exit_price - 1.0) * 100.0), 2)

    return mae_pct, mfe_pct, post_exit_mfe, hold_tdays


def build_round_trips(
    executions: list[dict[str, Any]],
    decisions: list[dict[str, Any]] | None = None,
    price_series_fn: Callable[[str, str, str], list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """从不可变 Execution 流水经 FIFO 匹配聚合成 RoundTrip 列表（支持分批加减仓）。"""
    by_order, by_key = _index_decisions(decisions)
    ordered = sorted(
        [e for e in (executions or []) if isinstance(e, dict)],
        key=lambda e: (_d8(e.get("trade_date")), str(e.get("ts") or ""), str(e.get("exec_id") or "")),
    )

    open_lots: dict[str, deque[dict[str, Any]]] = defaultdict(deque)
    acc: dict[str, dict[str, Any]] = {}
    trips: list[dict[str, Any]] = []

    def _find_decision(ex: dict[str, Any]) -> dict[str, Any] | None:
        oid = str(ex.get("order_id") or "")
        if oid and oid in by_order:
            return by_order[oid]
        key = (_d8(ex.get("trade_date")), str(ex.get("ts_code") or "").upper(), str(ex.get("side") or "").upper())
        cands = by_key.get(key)
        return cands[0] if cands else None

    def _finalize(code: str, status: str) -> None:
        cur = acc.pop(code, None)
        if not cur or cur["closed_qty"] <= 0:
            return
        qty = cur["closed_qty"]
        entry_px = round(cur["buy_notional"] / qty, 4)
        exit_px = round(cur["sell_notional"] / qty, 4)
        fees = round(cur["fees"], 2)
        pnl = round(cur["sell_notional"] - cur["buy_notional"] - fees, 2)
        cost_base = cur["buy_notional"] + cur["buy_fees"]
        pnl_pct = round((pnl / cost_base) * 100.0, 2) if cost_base > 0 else 0.0

        r_mult: float | None = None
        if cur["risk_1r_total"] > 1e-6:
            r_mult = round(pnl / cur["risk_1r_total"], 2)

        mae, mfe, post_mfe, hold_tdays = _compute_excursion(
            code, cur["entry_date"], cur["exit_date"], entry_px, exit_px, price_series_fn
        )
        hold_days = hold_tdays if hold_tdays is not None else _calendar_days(cur["entry_date"], cur["exit_date"])
        capture: float | None = None
        if mfe is not None and mfe > 0.1:
            capture = round(pnl_pct / mfe, 3)

        flags = sorted(cur["flags"])
        disc_status = "violation" if _is_violation_flags(flags) else "plan"
        trips.append({
            "round_trip_id": f"rt_{len(trips) + 1:04d}",
            "ts_code": code,
            "name": cur["name"],
            "status": status,
            "entry_date": cur["entry_date"],
            "exit_date": cur["exit_date"],
            "hold_days": hold_days,
            "qty": qty,
            "entry_price": entry_px,
            "exit_price": exit_px,
            "fees": fees,
            "pnl": pnl,
            "pnl_pct": pnl_pct,
            "stop_loss_1r": cur["first_stop_loss"],
            "r_multiple": r_mult,
            "mae_pct": mae,
            "mfe_pct": mfe,
            "post_exit_mfe_pct": post_mfe,
            "capture_ratio": capture,
            "is_sold_too_early": bool(post_mfe is not None and post_mfe >= 5.0),
            "discipline_flags": flags,
            "discipline_status": disc_status,
            "logic_tag": cur["logic_tag"] or "未标记",
            "mood_tag": cur["mood_tag"] or "",
            "env_regime": cur["env_regime"] or "未知",
            "sentiment_stage": cur["sentiment_stage"] or "未知",
        })

    for ex in ordered:
        code = str(ex.get("ts_code") or "").upper()
        side = str(ex.get("side") or "").upper()
        qty = int(ex.get("qty") or 0)
        px = float(ex.get("price") or 0.0)
        fee = float(ex.get("fee") or 0.0)
        d8 = _d8(ex.get("trade_date"))
        if not code or qty <= 0 or px <= 0:
            continue

        dec = _find_decision(ex)
        flags = set(_extract_flag_codes(ex.get("discipline_flags")))
        if dec:
            flags.update(_extract_flag_codes(dec.get("discipline_flags")))
        logic_tag = str(ex.get("logic_tag") or ex.get("tag") or (dec.get("logic_tag") if dec else "") or "")
        mood_tag = str(ex.get("mood_tag") or (dec.get("mood_tag") if dec else "") or "")
        sl = ex.get("stop_loss_1r")
        if sl is None and dec:
            sl = dec.get("stop_loss_1r")
        env_regime, sent_stage = _extract_env_regime(dec.get("env_snapshot") if dec else ex.get("env_snapshot"))

        if side == "BUY":
            open_lots[code].append({
                "qty": qty,
                "price": px,
                "fee_per_share": fee / qty,
                "trade_date": d8,
                "name": str(ex.get("name") or ""),
                "stop_loss_1r": float(sl) if sl is not None else None,
                "flags": flags,
                "logic_tag": logic_tag,
                "mood_tag": mood_tag,
                "env_regime": env_regime,
                "sentiment_stage": sent_stage,
            })
        elif side == "SELL":
            lots_q = open_lots[code]
            if not lots_q:
                continue
            rem = qty
            sell_fee_per_sh = fee / qty
            cur = acc.get(code)
            if cur is None:
                cur = {
                    "name": str(ex.get("name") or ""),
                    "entry_date": d8,
                    "exit_date": d8,
                    "closed_qty": 0,
                    "buy_notional": 0.0,
                    "sell_notional": 0.0,
                    "buy_fees": 0.0,
                    "fees": 0.0,
                    "risk_1r_total": 0.0,
                    "first_stop_loss": None,
                    "flags": set(),
                    "logic_tag": "",
                    "mood_tag": "",
                    "env_regime": "",
                    "sentiment_stage": "",
                }
                acc[code] = cur

            while rem > 0 and lots_q:
                lot = lots_q[0]
                take = min(rem, int(lot["qty"]))
                if cur["closed_qty"] == 0 or (lot["trade_date"] and lot["trade_date"] < cur["entry_date"]):
                    cur["entry_date"] = lot["trade_date"] or cur["entry_date"]
                cur["exit_date"] = max(cur["exit_date"], d8)
                if not cur["name"]:
                    cur["name"] = lot["name"] or str(ex.get("name") or "")
                cur["closed_qty"] += take
                cur["buy_notional"] += take * lot["price"]
                cur["sell_notional"] += take * px
                bf = take * lot["fee_per_share"]
                sf = take * sell_fee_per_sh
                cur["buy_fees"] += bf
                cur["fees"] += bf + sf
                if lot["stop_loss_1r"] is not None and lot["stop_loss_1r"] < lot["price"]:
                    cur["risk_1r_total"] += take * (lot["price"] - lot["stop_loss_1r"])
                    if cur["first_stop_loss"] is None:
                        cur["first_stop_loss"] = lot["stop_loss_1r"]
                cur["flags"].update(lot["flags"])
                cur["flags"].update(flags)
                if not cur["logic_tag"] and lot["logic_tag"]:
                    cur["logic_tag"] = lot["logic_tag"]
                if not cur["mood_tag"] and lot["mood_tag"]:
                    cur["mood_tag"] = lot["mood_tag"]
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

    for code in list(acc.keys()):
        _finalize(code, "partial_closed")

    trips.sort(key=lambda r: (r["exit_date"], r["entry_date"], r["round_trip_id"]))
    return trips


# ------------------------------------------------------------ Tiltmeter & 基准对比


def compute_tiltmeter(
    decisions: list[dict[str, Any]] | None,
    round_trips: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """计算交易员上头指数（Tiltmeter 0~100 序列）。"""
    score = 0.0
    series: list[dict[str, Any]] = []
    decs = [d for d in (decisions or []) if isinstance(d, dict)]

    # 连续亏损记录用于加成
    loss_streak = 0
    rt_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rt in (round_trips or []):
        rt_by_date[_d8(rt.get("exit_date"))].append(rt)

    for d in decs:
        action = str(d.get("action") or "PASS").upper()
        flags = _extract_flag_codes(d.get("discipline_flags"))
        mood = str(d.get("mood_tag") or "")
        d8 = _d8(d.get("trade_date"))

        delta = 0.0
        for code in flags:
            delta += 25.0 if code in _VIOLATION_CODES else 10.0
        if any(kw in mood for kw in _TILT_MOOD_KEYWORDS):
            delta += 20.0
        if action == "PASS" and not flags:
            delta -= 12.0
        elif not flags and delta == 0.0:
            delta -= 8.0

        for rt in rt_by_date.get(d8, []):
            if float(rt.get("pnl") or 0.0) < 0:
                loss_streak += 1
                if loss_streak >= 2:
                    delta += 10.0
            else:
                loss_streak = 0

        score = max(0.0, min(100.0, score + delta))
        series.append({
            "ts": str(d.get("ts") or ""),
            "trade_date": d8,
            "action": action,
            "ts_code": str(d.get("ts_code") or ""),
            "mood_tag": mood,
            "flags": flags,
            "score": round(score, 1),
        })

    level = "calm"
    if score >= 75:
        level = "overheated"
    elif score >= 45:
        level = "tilted"
    elif score >= 20:
        level = "warm"

    return {
        "current_score": round(score, 1),
        "max_score": round(max((x["score"] for x in series), default=0.0), 1),
        "level": level,
        "series": series,
    }


def compute_benchmarks(
    benchmark_bars: list[dict[str, Any]] | None,
    total_return_pct: float,
) -> dict[str, Any]:
    """计算 Buy & Hold 与 MA5 机械止损基准对比。"""
    bars = [b for b in (benchmark_bars or []) if isinstance(b, dict)]
    if len(bars) < 2:
        return {
            "available": False,
            "buy_and_hold_pct": None,
            "ma5_stop_pct": None,
            "alpha_vs_bh_pct": None,
            "alpha_vs_ma5_pct": None,
        }

    closes = [float(b.get("close") or b.get("raw_close") or 0.0) for b in bars]
    first_px = float(bars[0].get("open") or bars[0].get("raw_open") or closes[0])
    last_px = closes[-1]
    if first_px <= 0 or last_px <= 0:
        return {
            "available": False,
            "buy_and_hold_pct": None,
            "ma5_stop_pct": None,
            "alpha_vs_bh_pct": None,
            "alpha_vs_ma5_pct": None,
        }

    bh_pct = round((last_px / first_px - 1.0) * 100.0, 2)

    # 机械 MA5 策略：首日开盘买入，收盘跌破 MA5 卖出，站回 MA5 次日重买
    holding = True
    entry = first_px
    nav = 1.0
    for i in range(len(closes)):
        c = closes[i]
        if i >= 4:
            ma5 = sum(closes[i - 4:i + 1]) / 5.0
            if holding and c < ma5:
                nav *= c / entry
                holding = False
            elif not holding and c > ma5:
                entry = c
                holding = True
    if holding and entry > 0:
        nav *= closes[-1] / entry
    ma5_pct = round((nav - 1.0) * 100.0, 2)

    return {
        "available": True,
        "buy_and_hold_pct": bh_pct,
        "ma5_stop_pct": ma5_pct,
        "alpha_vs_bh_pct": round(total_return_pct - bh_pct, 2),
        "alpha_vs_ma5_pct": round(total_return_pct - ma5_pct, 2),
    }


# ------------------------------------------------------------ 综合汇总与矩阵


def _bucket_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"count": 0, "win_rate": 0.0, "total_pnl": 0.0, "avg_pnl_pct": 0.0, "avg_r": None}
    wins = sum(1 for r in rows if float(r.get("pnl") or 0.0) > 0)
    tot_pnl = round(sum(float(r.get("pnl") or 0.0) for r in rows), 2)
    avg_pct = round(sum(float(r.get("pnl_pct") or 0.0) for r in rows) / n, 2)
    r_vals = [float(r["r_multiple"]) for r in rows if r.get("r_multiple") is not None]
    avg_r = round(sum(r_vals) / len(r_vals), 2) if r_vals else None
    return {
        "count": n,
        "win_rate": round(wins / n * 100.0, 2),
        "total_pnl": tot_pnl,
        "avg_pnl_pct": avg_pct,
        "avg_r": avg_r,
    }


def _curve_risk_metrics(curve: list[dict[str, Any]]) -> tuple[float, float | None]:
    vals = [float(pt.get("equity") or 0.0) for pt in curve if isinstance(pt, dict) and float(pt.get("equity") or 0.0) > 0]
    if not vals:
        return 0.0, None
    peak = vals[0]
    max_dd = 0.0
    for v in vals:
        if v > peak:
            peak = v
        dd = (peak - v) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd

    rets = [(vals[i] / vals[i - 1] - 1.0) for i in range(1, len(vals)) if vals[i - 1] > 0]
    if len(rets) < 2:
        return round(max_dd, 2), None
    mean_r = sum(rets) / len(rets)
    var = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
    std = math.sqrt(var)
    sharpe = round((mean_r / std) * math.sqrt(252.0), 2) if std > 1e-12 else None
    return round(max_dd, 2), sharpe


def compute_summary(
    state: dict[str, Any],
    executions: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    round_trips: list[dict[str, Any]],
    *,
    benchmark_bars: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """计算模拟宇宙全维绩效与行为归因摘要。"""
    eq = compute_equity(state)
    init_cash = float(state.get("initial_cash") or 500000.0)
    total_ret = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
    total_fees = round(sum(float(e.get("fee") or 0.0) for e in (executions or []) if isinstance(e, dict)), 2)

    rts = list(round_trips or [])
    n = len(rts)
    wins = [r for r in rts if float(r.get("pnl") or 0.0) > 0]
    losses = [r for r in rts if float(r.get("pnl") or 0.0) <= 0]
    win_rate = round(len(wins) / n * 100.0, 2) if n > 0 else 0.0
    avg_win_pct = round(sum(float(r["pnl_pct"]) for r in wins) / len(wins), 2) if wins else 0.0
    avg_loss_pct = round(sum(float(r["pnl_pct"]) for r in losses) / len(losses), 2) if losses else 0.0

    gross_win = sum(float(r["pnl"]) for r in wins)
    gross_loss = abs(sum(float(r["pnl"]) for r in losses))
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 1e-6 else (None if gross_win == 0 else 99.0)
    payoff_ratio = round(avg_win_pct / abs(avg_loss_pct), 2) if abs(avg_loss_pct) > 1e-6 else None

    p_win = len(wins) / n if n > 0 else 0.0
    expectancy_pct = round(p_win * avg_win_pct + (1.0 - p_win) * avg_loss_pct, 2) if n > 0 else 0.0

    r_vals = [float(r["r_multiple"]) for r in rts if r.get("r_multiple") is not None]
    avg_r = round(sum(r_vals) / len(r_vals), 2) if r_vals else None

    mae_vals = [float(r["mae_pct"]) for r in rts if r.get("mae_pct") is not None]
    mfe_vals = [float(r["mfe_pct"]) for r in rts if r.get("mfe_pct") is not None]
    cap_vals = [float(r["capture_ratio"]) for r in rts if r.get("capture_ratio") is not None]
    post_vals = [float(r["post_exit_mfe_pct"]) for r in rts if r.get("post_exit_mfe_pct") is not None]

    max_dd, sharpe = _curve_risk_metrics(state.get("equity_curve") or [])

    # 计划内 vs 违纪拆解
    plan_rts = [r for r in rts if r.get("discipline_status") != "violation"]
    viol_rts = [r for r in rts if r.get("discipline_status") == "violation"]
    plan_stats = _bucket_stats(plan_rts)
    viol_stats = _bucket_stats(viol_rts)

    # 分 Regime × 分逻辑标签热力矩阵
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rts:
        reg = str(r.get("env_regime") or "未知")
        tag = str(r.get("logic_tag") or "未标记")
        grouped[(reg, tag)].append(r)
    matrix: list[dict[str, Any]] = []
    for (reg, tag), grp in sorted(grouped.items()):
        matrix.append({"env_regime": reg, "logic_tag": tag, **_bucket_stats(grp)})

    tilt = compute_tiltmeter(decisions, rts)
    benchmarks = compute_benchmarks(benchmark_bars, total_ret)

    realized = round(float(state.get("realized_pnl") or 0.0), 2)
    unrealized = round(eq["equity"] - init_cash - realized, 2)

    return {
        "initial_cash": round(init_cash, 2),
        "equity": eq["equity"],
        "cash": eq["cash"],
        "market_value": eq["market_value"],
        "position_ratio": eq["position_ratio"],
        "total_return_pct": total_ret,
        "realized_pnl": realized,
        "unrealized_pnl": unrealized,
        "total_fees": total_fees,
        "trade_count": n,
        "exec_count": len(executions or []),
        "decision_count": len(decisions or []),
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate": win_rate,
        "avg_win_pct": avg_win_pct,
        "avg_loss_pct": avg_loss_pct,
        "payoff_ratio": payoff_ratio,
        "profit_factor": profit_factor,
        "expectancy_pct": expectancy_pct,
        "avg_r": avg_r,
        "max_drawdown_pct": max_dd,
        "sharpe_approx": sharpe,
        "avg_mae_pct": round(sum(mae_vals) / len(mae_vals), 2) if mae_vals else None,
        "avg_mfe_pct": round(sum(mfe_vals) / len(mfe_vals), 2) if mfe_vals else None,
        "avg_capture_ratio": round(sum(cap_vals) / len(cap_vals), 3) if cap_vals else None,
        "avg_post_exit_mfe_pct": round(sum(post_vals) / len(post_vals), 2) if post_vals else None,
        "sold_too_early_count": sum(1 for r in rts if r.get("is_sold_too_early")),
        "discipline_breakdown": {
            "plan": plan_stats,
            "violation": viol_stats,
            "violation_cost_pnl": viol_stats["total_pnl"],
        },
        "tiltmeter": tilt,
        "regime_logic_matrix": matrix,
        "benchmarks": benchmarks,
    }


# ------------------------------------------------------------ 毒舌纪律手术刀复盘单


def _fmt(val: Any, suffix: str = "", digits: int = 2) -> str:
    if val is None:
        return "—"
    try:
        return f"{float(val):.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return str(val)


def generate_postmortem_markdown(
    universe: dict[str, Any],
    summary: dict[str, Any],
    round_trips: list[dict[str, Any]],
    premarket_note: str = "",
) -> str:
    """生成「毒舌纪律手术刀复盘单」Markdown（可直接复制喂给 AI 深度复盘）。"""
    name = str(universe.get("name") or universe.get("uid") or "未命名宇宙")
    mode = str(universe.get("mode") or "")
    tdate = str(universe.get("trade_date") or "")
    disc = summary.get("discipline_breakdown") or {}
    plan = disc.get("plan") or {}
    viol = disc.get("violation") or {}
    tilt = summary.get("tiltmeter") or {}
    bench = summary.get("benchmarks") or {}

    lines: list[str] = [
        f"# 🔪 毒舌纪律手术刀复盘单 · {name}",
        "",
        f"- **模式 / 日期**：`{mode}` / `{tdate}`",
        f"- **总收益 / 净值**：`{_fmt(summary.get('total_return_pct'), '%')}`（净值 `{_fmt(summary.get('equity'))}` / 初始 `{_fmt(summary.get('initial_cash'))}`）",
        f"- **胜率 / 盈亏比 / 期望值**：`{_fmt(summary.get('win_rate'), '%')}` / `{_fmt(summary.get('payoff_ratio'))}` / `{_fmt(summary.get('expectancy_pct'), '%')}`（平均 R：`{_fmt(summary.get('avg_r'), 'R')}`）",
        f"- **最大回撤 / 近似 Sharpe / 总费用**：`{_fmt(summary.get('max_drawdown_pct'), '%')}` / `{_fmt(summary.get('sharpe_approx'))}` / `{_fmt(summary.get('total_fees'))}` 元",
        f"- **上头指数（Tiltmeter）**：当前 `{_fmt(tilt.get('current_score'), '', 1)}` / 峰值 `{_fmt(tilt.get('max_score'), '', 1)}`（状态：`{tilt.get('level', 'calm')}`）",
    ]
    if bench.get("available"):
        lines.append(
            f"- **基准对照**：Buy&Hold `{_fmt(bench.get('buy_and_hold_pct'), '%')}`（超额 `{_fmt(bench.get('alpha_vs_bh_pct'), '%')}`）"
            f" ｜ 机械 MA5 `{_fmt(bench.get('ma5_stop_pct'), '%')}`（超额 `{_fmt(bench.get('alpha_vs_ma5_pct'), '%')}`）"
        )

    if premarket_note and str(premarket_note).strip():
        lines.extend(["", "## 1. 盘前预判对照", "", str(premarket_note).strip()])

    # 毒舌解剖
    lines.extend(["", "## 2. 纪律解剖（计划内 vs 违纪冲动）", ""])
    lines.append("| 类别 | 回合数 | 胜率 | 累计盈亏(元) | 平均收益率 | 平均 R |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    lines.append(
        f"| ✅ 计划合规 | {plan.get('count', 0)} | {_fmt(plan.get('win_rate'), '%')} | "
        f"{_fmt(plan.get('total_pnl'))} | {_fmt(plan.get('avg_pnl_pct'), '%')} | {_fmt(plan.get('avg_r'), 'R')} |"
    )
    lines.append(
        f"| 🚨 违纪冲动 | {viol.get('count', 0)} | {_fmt(viol.get('win_rate'), '%')} | "
        f"{_fmt(viol.get('total_pnl'))} | {_fmt(viol.get('avg_pnl_pct'), '%')} | {_fmt(viol.get('avg_r'), 'R')} |"
    )

    verdicts: list[str] = []
    if int(viol.get("count") or 0) > 0:
        vpnl = float(viol.get("total_pnl") or 0.0)
        if vpnl < 0:
            verdicts.append(f"**违纪直接放血 `{vpnl:.2f}` 元**：管不住手是最大利润黑洞，把违纪单全删掉你的曲线立刻好看一截。")
        else:
            verdicts.append(f"**危险的“违纪赚钱”（`+{vpnl:.2f}` 元）**：市场这次奖励了你的坏习惯，下一次加倍奉还。")
    if int(summary.get("sold_too_early_count") or 0) > 0:
        verdicts.append(
            f"**卖飞 `{summary['sold_too_early_count']}` 笔**（卖后 5 日最高平均再涨 `{_fmt(summary.get('avg_post_exit_mfe_pct'), '%')}`），"
            "盈利单拿不住、稍微震荡就吓跑。"
        )
    cap_ratio = summary.get("avg_capture_ratio")
    if cap_ratio is not None and float(cap_ratio) < 0.45:
        verdicts.append(f"**MFE 捕获率仅 `{float(cap_ratio) * 100:.1f}%`**：做对方向却吐回大半利润，止盈退出机制亟待打磨。")
    if not verdicts:
        verdicts.append("本轮整体执行纪律干净，继续保持「计划内开仓 + 事前设 1R 止损」的节奏。")

    lines.append("")
    for v in verdicts:
        lines.append(f"> 🩺 {v}")

    # 回合明细
    lines.extend(["", "## 3. 逐回合解剖表（含 MAE/MFE 效率尺）", ""])
    if round_trips:
        lines.append("| 标的 | 进→出日 | 收益% | R倍数 | MAE% | MFE% | 捕获率 | 卖后5日+ | 逻辑 | 纪律 |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|---|---|")
        for rt in round_trips:
            tag_flag = "🚨" + ",".join(rt.get("discipline_flags") or []) if rt.get("discipline_status") == "violation" else "✅计划"
            lines.append(
                f"| {rt.get('ts_code')} {rt.get('name', '')} | {rt.get('entry_date')}→{rt.get('exit_date')} | "
                f"{_fmt(rt.get('pnl_pct'), '%')} | {_fmt(rt.get('r_multiple'), 'R')} | "
                f"{_fmt(rt.get('mae_pct'), '%')} | {_fmt(rt.get('mfe_pct'), '%')} | "
                f"{_fmt(rt.get('capture_ratio'))} | {_fmt(rt.get('post_exit_mfe_pct'), '%')} | "
                f"{rt.get('logic_tag', '未标记')} | {tag_flag} |"
            )
    else:
        lines.append("_本轮暂无已结案回合。_")

    # 环境 × 逻辑热力矩阵
    matrix = summary.get("regime_logic_matrix") or []
    if matrix:
        lines.extend(["", "## 4. 市场 Regime × 买点逻辑归因矩阵", ""])
        lines.append("| AMV Regime | 逻辑标签 | 回合数 | 胜率 | 累计盈亏(元) | 平均收益% |")
        lines.append("|---|---|---:|---:|---:|---:|")
        for row in matrix:
            lines.append(
                f"| {row['env_regime']} | {row['logic_tag']} | {row['count']} | "
                f"{_fmt(row['win_rate'], '%')} | {_fmt(row['total_pnl'])} | {_fmt(row['avg_pnl_pct'], '%')} |"
            )

    lines.extend([
        "",
        "## 5. 给 AI 复盘教练的三个拷问",
        "1. 对比上表中的违纪单与计划单，我当下最大的执行漏洞是「逆势硬干」「无止损裸奔」还是「盈利拿不住卖飞」？",
        "2. 结合我的 MAE/MFE 与卖后 5 日最高价，哪些买点位置过差（刚买就深套）、哪些卖点过早？",
        "3. 下一阶段进入 K 线道场重考时，最应该优先固化哪 1 条绝对不许破的交易铁律？",
    ])
    return "\n".join(lines) + "\n"
