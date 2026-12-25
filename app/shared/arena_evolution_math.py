# -*- coding: utf-8 -*-
"""app/shared/arena_evolution_math.py · Agent Arena 自主进化零 IO 核心纯数学（3 档气象 + PositionEpisode + 招式分层）。"""
from __future__ import annotations

import datetime as _dt
from collections import defaultdict
from typing import Any, Callable

from app.shared.arena_qfq import qfq_price_on_date
from app.shared.arena_evolution_diag import (
    MACRO_REGIMES,
    MACRO_REGIME_CN,
    compute_clean_move_pass_audit,
    compute_planned_trade_and_ap_stats,
    compute_regime_benchmark_alpha,
    compute_unfilled_limit_stats,
    format_evening_6line_summary,
    norm_code as _norm_code,
    norm_d8,
    sf as _sf,
)

__all__ = [
    "MACRO_REGIMES",
    "MACRO_REGIME_CN",
    "norm_d8",
    "map_macro_regime",
    "build_daily_regime_series",
    "build_position_episodes",
    "compute_playbook_regime_stats",
    "compute_regime_benchmark_alpha",
    "compute_clean_move_pass_audit",
    "compute_unfilled_limit_stats",
    "compute_planned_trade_and_ap_stats",
    "format_evening_6line_summary",
]

_BULL_STAGES = frozenset({"发酵", "高潮", "主升", "修复"})
_BEAR_STAGES = frozenset({"冰点", "退潮", "恐慌", "杀跌"})
_HYST_LOW = 25.0
_HYST_HIGH = 60.0
_HYST_BAND = 3.0


def map_macro_regime(
    amv_regime: Any,
    sentiment_stage: Any = None,
    emotion_score: Any = None,
    *,
    prev_regime: str | None = None,
) -> str:
    """将 AMV 体制 + 情绪阶段/分值收敛为 TAILWIND / CHOPPY / HEADWIND（临界带 ±3 分滞后防抖）。"""
    amv = str(amv_regime or "").strip().upper()
    stage = str(sentiment_stage or "").strip()
    score = _sf(emotion_score)
    is_bull_amv = amv in ("多", "BULL", "UP", "STRONG", "TAILWIND")
    is_bear_amv = amv in ("空", "BEAR", "DOWN", "WEAK", "HEADWIND")

    if score is not None and prev_regime in MACRO_REGIMES:
        if prev_regime == "HEADWIND" and score <= _HYST_LOW + _HYST_BAND and not is_bull_amv:
            return "HEADWIND"
        if prev_regime == "TAILWIND" and score >= _HYST_HIGH - _HYST_BAND and not is_bear_amv:
            return "TAILWIND"
        if prev_regime == "CHOPPY" and (_HYST_LOW - _HYST_BAND <= score <= _HYST_HIGH + _HYST_BAND):
            if not (is_bear_amv and stage in _BEAR_STAGES) and not (is_bull_amv and stage in _BULL_STAGES):
                return "CHOPPY"

    if is_bear_amv and (stage in _BEAR_STAGES or (score is not None and score <= _HYST_LOW)):
        return "HEADWIND"
    if stage in ("冰点", "恐慌") or (score is not None and score <= _HYST_LOW - _HYST_BAND):
        return "HEADWIND"
    if is_bull_amv and (stage in _BULL_STAGES or (score is not None and score >= _HYST_HIGH) or (not stage and score is None)):
        return "TAILWIND"
    if score is not None and score >= _HYST_HIGH + _HYST_BAND and not is_bear_amv:
        return "TAILWIND"
    if is_bear_amv and not stage and score is None:
        return "HEADWIND"
    return "CHOPPY"


def _extract_env_fields(env: Any) -> tuple[str, str, float | None]:
    if not isinstance(env, dict):
        return "", "", None
    rb = env.get("regime")
    sb = env.get("sentiment") if isinstance(env.get("sentiment"), dict) else {}
    amv = str(rb.get("state") or "") if isinstance(rb, dict) else str(rb or env.get("amv_regime") or "")
    stage = str(sb.get("stage") or env.get("sentiment_stage") or env.get("emotion_stage") or "")
    score = _sf(sb.get("score") if sb.get("score") is not None else env.get("emotion_score"))
    return amv, stage, score


def build_daily_regime_series(
    *,
    amv_regime_doc: dict[str, Any] | None = None,
    panic_series: list[dict[str, Any]] | None = None,
    sentiment_rows: list[dict[str, Any]] | None = None,
    fallback_bench_series: list[tuple[str, float]] | None = None,
) -> dict[str, dict[str, Any]]:
    """合并 AMV 切换史、panic_breadth 序列与 sentiment 表，重建逐日 macro_regime 与全 A 基准日收益。"""
    switches: list[tuple[str, str]] = []
    if isinstance(amv_regime_doc, dict):
        for sw in (amv_regime_doc.get("recent_switches") or []):
            if isinstance(sw, dict) and (sd := norm_d8(sw.get("date"))):
                switches.append((sd, str(sw.get("dir") or sw.get("state") or "")))
        if (ld := norm_d8(amv_regime_doc.get("date"))) and amv_regime_doc.get("state"):
            switches.append((ld, str(amv_regime_doc.get("state"))))
    switches.sort(key=lambda x: x[0])

    def _amv_on(d8: str) -> str:
        cur = ""
        for sd, st in switches:
            if sd <= d8:
                cur = st
            else:
                break
        if not cur and isinstance(amv_regime_doc, dict):
            cur = str(amv_regime_doc.get("state") or "")
        return cur

    sent_by_d = {d8: r for r in (sentiment_rows or []) if isinstance(r, dict) and (d8 := norm_d8(r.get("trade_date") or r.get("date")))}
    panic_by_d = {d8: r for r in (panic_series or []) if isinstance(r, dict) and (d8 := norm_d8(r.get("date") or r.get("trade_date")))}

    fb_ret: dict[str, float] = {}
    if fallback_bench_series and len(fallback_bench_series) >= 2:
        ordered_fb = sorted([(norm_d8(d), float(c)) for d, c in fallback_bench_series if norm_d8(d) and float(c) > 0])
        for i in range(1, len(ordered_fb)):
            fb_ret[ordered_fb[i][0]] = round((ordered_fb[i][1] / ordered_fb[i - 1][1] - 1.0) * 100.0, 3)

    out: dict[str, dict[str, Any]] = {}
    prev_reg: str | None = None
    for d8 in sorted(set(panic_by_d) | set(sent_by_d) | set(fb_ret)):
        prow = panic_by_d.get(d8) or {}
        srow = sent_by_d.get(d8) or {}
        amv = _amv_on(d8)
        stage = str(srow.get("stage") or prow.get("state") or "")
        score = _sf(prow.get("panic"))
        mreg = map_macro_regime(amv, stage, score, prev_regime=prev_reg)
        prev_reg = mreg
        b_ret = _sf(prow.get("median_pct"))
        b_src = "panic_breadth_median" if b_ret is not None else None
        if b_ret is None and d8 in fb_ret:
            b_ret, b_src = fb_ret[d8], "index_fallback"
        out[d8] = {
            "trade_date": d8, "amv_regime": amv or "未知", "sentiment_stage": stage or "未知",
            "emotion_score": score, "macro_regime": mreg,
            "bench_ret_pct": round(b_ret, 3) if b_ret is not None else None, "bench_source": b_src,
        }
    return out


def _index_decisions(decisions: list[dict[str, Any]] | None) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str, str], list[dict[str, Any]]]]:
    by_oid: dict[str, dict[str, Any]] = {}
    by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for d in (decisions or []):
        if not isinstance(d, dict):
            continue
        oid = str(d.get("order_id") or "").strip()
        if oid and str(d.get("action") or "").upper() in ("BUY", "SELL"):
            by_oid[oid] = d
        by_key[(norm_d8(d.get("trade_date")), _norm_code(d.get("ts_code")), str(d.get("action") or "").upper())].append(d)
    return by_oid, by_key


def _classify_excursion_cause(
    *, pnl: float, pnl_pct: float, mae_pct: float | None, mfe_pct: float | None,
    post_mfe_pct: float | None, capture_ratio: float | None, stop_width_pct: float | None,
    day0_bar: dict[str, Any] | None, day1_bar: dict[str, Any] | None,
    entry_price: float, stop_loss_1r: float | None,
) -> str:
    """MAE/MFE 4 病因分类：t1_lock_trap / entry_wrong / stop_too_tight / exit_weak / clean_win / normal_loss。"""
    sw = max(1.5, float(stop_width_pct or 5.0))
    if pnl < 0:
        if day0_bar and day1_bar and entry_price > 0:
            d0_close = _sf(day0_bar.get("close")) or entry_price
            d1_open = _sf(day1_bar.get("open")) or d0_close
            d1_low = _sf(day1_bar.get("low")) or d1_open
            d0_ret = (d0_close / entry_price - 1.0) * 100.0
            d1_gap = (d1_open / d0_close - 1.0) * 100.0 if d0_close > 0 else 0.0
            breached_d1 = bool(stop_loss_1r and d1_open <= stop_loss_1r * 1.005) or (d1_low / entry_price - 1.0) * 100.0 <= -sw
            if (d0_ret <= -1.5 and d1_gap <= -1.5) or (d0_ret <= -1.0 and breached_d1):
                return "t1_lock_trap"
        if post_mfe_pct is not None and post_mfe_pct >= max(5.0, sw * 1.2):
            return "stop_too_tight"
        if mfe_pct is not None and mfe_pct >= max(4.0, sw * 0.9):
            return "exit_weak"
        if mfe_pct is None or mfe_pct < 2.0:
            return "entry_wrong"
        return "normal_loss"
    if (capture_ratio is not None and capture_ratio < 0.45 and (mfe_pct or 0.0) >= 4.0) or ((post_mfe_pct or 0.0) >= 6.0 and pnl_pct < 3.0):
        return "exit_weak"
    return "clean_win"


def _resolve_matched_playbook(
    ex: dict[str, Any], dec: dict[str, Any] | None, raw_tag: str, d8: str, code: str,
    pb_lookup: dict[str, str], tag_overrides: list[dict[str, Any]] | None,
) -> str:
    oid = str(ex.get("order_id") or "").strip()
    eid = str(ex.get("exec_id") or "").strip()
    for ov in reversed(tag_overrides or []):
        if not isinstance(ov, dict) or not (ov_pb := str(ov.get("playbook_id") or "").strip()):
            continue
        if ov.get("exec_id") and str(ov["exec_id"]).strip() == eid:
            return ov_pb
        if ov.get("order_id") and str(ov["order_id"]).strip() == oid:
            return ov_pb
        ov_ts = _norm_code(ov.get("ts_code")) if ov.get("ts_code") else ""
        ov_td = norm_d8(ov.get("trade_date")) if ov.get("trade_date") else ""
        ov_ltag = str(ov.get("match_logic_tag") or "").strip()
        ov_from = norm_d8(ov.get("date_from")) if ov.get("date_from") else ""
        ov_to = norm_d8(ov.get("date_to")) if ov.get("date_to") else ""
        if not (ov_ts or ov_td or ov_ltag or ov_from or ov_to):
            continue
        if ov_ts and ov_ts != code:
            continue
        if ov_td and ov_td != d8:
            continue
        if ov_from and d8 < ov_from:
            continue
        if ov_to and d8 > ov_to:
            continue
        if ov_ltag and ov_ltag != raw_tag:
            continue
        return ov_pb
    explicit_pb = str(ex.get("playbook_id") or (dec.get("playbook_id") if dec else "") or "").strip()
    if explicit_pb:
        return pb_lookup.get(explicit_pb.lower(), explicit_pb)
    if raw_tag and raw_tag.lower() in pb_lookup:
        return pb_lookup[raw_tag.lower()]
    return raw_tag or "未标注"


def build_position_episodes(
    executions: list[dict[str, Any]],
    decisions: list[dict[str, Any]] | None = None,
    *,
    price_series_fn: Callable[[str, str, str], list[dict[str, Any]]] | None = None,
    daily_regime_map: dict[str, dict[str, Any]] | None = None,
    max_date: str | None = None,
    registered_playbooks: list[dict[str, Any]] | None = None,
    tag_overrides: list[dict[str, Any]] | None = None,
    stop_overrides: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """按 0 -> >0 -> 0 完整持仓回合聚合 PositionEpisode（优先读 playbook_id 与旁路补标表，同票加仓继承首笔招式）。"""
    by_oid, by_key = _index_decisions(decisions)
    pb_lookup: dict[str, str] = {"explore": "EXPLORE"}
    for pb in (registered_playbooks or []):
        if isinstance(pb, dict) and (pid := str(pb.get("playbook_id") or "").strip()):
            pb_lookup[pid.lower()] = pid
            if pnm := str(pb.get("name") or "").strip():
                pb_lookup.setdefault(pnm.lower(), pid)
    ordered = sorted(
        [e for e in (executions or []) if isinstance(e, dict)],
        key=lambda e: (norm_d8(e.get("trade_date")), str(e.get("ts") or ""), str(e.get("exec_id") or "")),
    )
    open_ep: dict[str, dict[str, Any]] = {}
    episodes: list[dict[str, Any]] = []
    md8 = norm_d8(max_date) if max_date else ""

    for ex in ordered:
        code, side = _norm_code(ex.get("ts_code")), str(ex.get("side") or "").upper()
        qty, px, fee, d8 = int(ex.get("qty") or 0), _sf(ex.get("price")) or 0.0, _sf(ex.get("fee")) or 0.0, norm_d8(ex.get("trade_date"))
        if not code or qty <= 0 or px <= 0:
            continue
        oid = str(ex.get("order_id") or "").strip()
        dec = by_oid.get(oid) if (oid and oid in by_oid) else ((by_key.get((d8, code, side)) or [None])[0])
        raw_tag = str(ex.get("hypothesis_tag") or ex.get("logic_tag") or (dec.get("logic_tag") if dec else "") or "").strip()
        sl = _sf(ex.get("stop_loss_1r") if ex.get("stop_loss_1r") is not None else (dec.get("stop_loss_1r") if dec else None))

        if side == "BUY":
            if code not in open_ep:
                amv, stage, score = _extract_env_fields(dec.get("env_snapshot") if dec else ex.get("env_snapshot"))
                if (not amv and not stage) and daily_regime_map and d8 in daily_regime_map:
                    dm = daily_regime_map[d8]
                    amv, stage, score = dm["amv_regime"], dm["sentiment_stage"], dm["emotion_score"]
                entry_reg = map_macro_regime(amv, stage, score)
                if daily_regime_map and d8 in daily_regime_map and not amv:
                    entry_reg = daily_regime_map[d8]["macro_regime"]
                raw_pb_resolved = _resolve_matched_playbook(ex, dec, raw_tag, d8, code, pb_lookup, tag_overrides)
                ov_rec = (stop_overrides or {}).get(code) if isinstance(stop_overrides, dict) else None
                ov_sl = _sf((ov_rec or {}).get("effective_stop_loss_1r")) if isinstance(ov_rec, dict) else None
                ov_sl_d8 = norm_d8((ov_rec or {}).get("updated_at") or (ov_rec or {}).get("trade_date")) if isinstance(ov_rec, dict) else ""
                open_ep[code] = {
                    "ts_code": code, "name": str(ex.get("name") or ""), "playbook_id": raw_pb_resolved,
                    "hypothesis_note": raw_tag,
                    "entry_date": d8, "exit_date": d8, "entry_regime": entry_reg,
                    "open_qty": 0, "bought_qty": 0, "sold_qty": 0,
                    "buy_notional": 0.0, "sell_notional": 0.0, "fees": 0.0, "buy_fees": 0.0,
                    "risk_1r_total": 0.0, "first_stop_loss": sl, "effective_stop_loss": ov_sl or sl,
                    "stop_override_date": ov_sl_d8, "buy_legs": [], "sell_legs": [],
                    "entry_order_ids": [], "legs": 0,
                }
            ep = open_ep[code]
            ep["open_qty"] += qty
            ep["bought_qty"] += qty
            ep["buy_notional"] += qty * px
            ep["buy_legs"].append((d8, qty, px))
            ep["buy_fees"] += fee
            ep["fees"] += fee
            ep["legs"] += 1
            if oid:
                ep["entry_order_ids"].append(oid)
            eff_sl = sl if sl is not None else ep["first_stop_loss"]
            if eff_sl is not None and 0 < eff_sl < px:
                ep["risk_1r_total"] += qty * (px - eff_sl)
        elif side == "SELL" and code in open_ep:
            ep = open_ep[code]
            take = min(qty, ep["open_qty"])
            ep["open_qty"] -= take
            ep["sold_qty"] += take
            ep["sell_notional"] += take * px
            ep["sell_legs"].append((d8, take, px))
            ep["fees"] += fee * (take / qty) if qty > 0 else 0.0
            ep["exit_date"] = d8 or ep["exit_date"]
            if ep["open_qty"] <= 0:
                episodes.append(_finalize_episode(open_ep.pop(code), len(episodes) + 1, price_series_fn, daily_regime_map, md8))
    return episodes


def _finalize_episode(
    ep: dict[str, Any], idx: int,
    price_series_fn: Callable[[str, str, str], list[dict[str, Any]]] | None,
    daily_regime_map: dict[str, dict[str, Any]] | None, md8: str,
) -> dict[str, Any]:
    qty = max(1, int(ep["sold_qty"] or ep["bought_qty"] or 1))
    raw_entry_px = round(ep["buy_notional"] / max(1, ep["bought_qty"]), 4)
    raw_exit_px = round(ep["sell_notional"] / qty, 4)
    fees = round(ep["fees"], 2)
    pnl = round(ep["sell_notional"] - ep["buy_notional"] - fees, 2)
    cost_base = ep["buy_notional"] + ep["buy_fees"]
    pnl_pct = round(pnl / cost_base * 100.0, 2) if cost_base > 0 else 0.0
    r_mult = round(pnl / ep["risk_1r_total"], 2) if ep["risk_1r_total"] > 1e-6 else None
    raw_sl = ep["first_stop_loss"]
    raw_eff_sl = ep.get("effective_stop_loss") or raw_sl

    entry_px, exit_px, sl, eff_diag_sl = raw_entry_px, raw_exit_px, raw_sl, raw_eff_sl
    mae = mfe = post_mfe = None
    hold_tdays = 0
    day0_bar = day1_bar = None
    if callable(price_series_fn) and ep["entry_date"] and ep["exit_date"]:
        try:
            raw_end = (_dt.datetime.strptime(ep["exit_date"], "%Y%m%d").date() + _dt.timedelta(days=14)).strftime("%Y%m%d")
            bars = price_series_fn(ep["ts_code"], ep["entry_date"], min(raw_end, md8) if md8 else raw_end) or []
        except Exception:  # noqa: BLE001
            bars = []
        if bars:
            if ep.get("buy_legs"):
                q_bnot = sum(q * (qfq_price_on_date(bars, ld, lp) or lp) for ld, q, lp in ep["buy_legs"])
                entry_px = round(q_bnot / max(1, ep["bought_qty"]), 4)
            if ep.get("sell_legs"):
                q_snot = sum(q * (qfq_price_on_date(bars, ld, lp) or lp) for ld, q, lp in ep["sell_legs"])
                exit_px = round(q_snot / qty, 4)
            sl = qfq_price_on_date(bars, ep["entry_date"], raw_sl) if raw_sl is not None else None
            sl_d8 = ep.get("stop_override_date") or ep["entry_date"]
            eff_diag_sl = qfq_price_on_date(bars, sl_d8, raw_eff_sl) if raw_eff_sl is not None else sl
        hold_b, post_b = [], []
        for b in bars:
            if not isinstance(b, dict) or not (bd := norm_d8(b.get("trade_date") or b.get("date"))) or (md8 and bd > md8):
                continue
            (hold_b if ep["entry_date"] <= bd <= ep["exit_date"] else post_b).append(b) if bd >= ep["entry_date"] else None
        if hold_b:
            day0_bar, day1_bar = hold_b[0], (hold_b[1] if len(hold_b) >= 2 else (post_b[0] if post_b else None))
            lo = min((_sf(b.get("low")) or entry_px) for b in hold_b)
            hi = max((_sf(b.get("high")) or entry_px) for b in hold_b)
            mae = round(min(0.0, (lo / entry_px - 1.0) * 100.0), 2)
            mfe = round(max(0.0, (hi / entry_px - 1.0) * 100.0), 2)
            hold_tdays = max(0, len(hold_b) - 1)
        if post_b[:5] and (pmax := max((_sf(b.get("high")) or 0.0) for b in post_b[:5])) > 0 and exit_px > 0:
            post_mfe = round(max(0.0, (pmax / exit_px - 1.0) * 100.0), 2)
    sw_pct = round((entry_px - eff_diag_sl) / entry_px * 100.0, 2) if (eff_diag_sl and 0 < eff_diag_sl < entry_px) else None

    cap_ratio = round(pnl_pct / mfe, 3) if (mfe is not None and mfe > 0.1) else None
    cause = _classify_excursion_cause(
        pnl=pnl, pnl_pct=pnl_pct, mae_pct=mae, mfe_pct=mfe, post_mfe_pct=post_mfe,
        capture_ratio=cap_ratio, stop_width_pct=sw_pct, day0_bar=day0_bar, day1_bar=day1_bar,
        entry_price=entry_px, stop_loss_1r=eff_diag_sl,
    )
    rank = {"TAILWIND": 2, "CHOPPY": 1, "HEADWIND": 0}
    deteriorated = bool(daily_regime_map and any(
        ep["entry_date"] < d8 <= ep["exit_date"] and rank.get(info.get("macro_regime"), 1) < rank.get(ep["entry_regime"], 1)
        for d8, info in daily_regime_map.items()
    ))
    return {
        "episode_id": f"ep_{idx:04d}", "ts_code": ep["ts_code"], "name": ep["name"],
        "playbook_id": ep["playbook_id"], "entry_date": ep["entry_date"], "exit_date": ep["exit_date"],
        "entry_regime": ep["entry_regime"], "regime_deteriorated_during_hold": deteriorated,
        "hold_days": hold_tdays, "qty": qty, "legs": ep["legs"],
        "entry_price": entry_px, "exit_price": exit_px, "stop_loss_1r": sl,
        "fees": fees, "pnl": pnl, "net_return_pct": pnl_pct, "r_multiple": r_mult,
        "mae_pct": mae, "mfe_pct": mfe, "post_exit_mfe_pct": post_mfe,
        "capture_ratio": cap_ratio, "excursion_cause": cause, "entry_order_ids": ep["entry_order_ids"],
    }


def _agg_bucket(eps: list[dict[str, Any]], *, hide_stats_below: int = 5) -> dict[str, Any]:
    n = len(eps)
    rs = [float(e["r_multiple"]) for e in eps if e.get("r_multiple") is not None]
    net_pnl = round(sum(float(e.get("pnl") or 0.0) for e in eps), 2)
    avg_ret = round(sum(float(e.get("net_return_pct") or 0.0) for e in eps) / n, 2) if n else None
    worst_r = round(min(rs), 2) if rs else None
    mature = n >= hide_stats_below
    wins = sum(1 for e in eps if float(e.get("pnl") or 0.0) > 0)
    causes: dict[str, int] = defaultdict(int)
    for e in eps:
        causes[str(e.get("excursion_cause") or "other")] += 1
    return {
        "count": n, "mature": mature, "progress": f"{n}/{hide_stats_below}",
        "win_rate_pct": round(wins / n * 100.0, 1) if (n and mature) else None,
        "expectancy_r": round(sum(rs) / len(rs), 3) if (rs and mature) else None,
        "avg_net_return_pct": avg_ret, "total_net_pnl": net_pnl, "worst_r": worst_r, "causes": dict(causes),
    }


def compute_playbook_regime_stats(
    episodes: list[dict[str, Any]],
    playbooks: list[dict[str, Any]] | None = None,
    *,
    today_macro_regime: str | None = None,
    min_mature_samples: int = 5,
) -> list[dict[str, Any]]:
    """按招式拆分 in_regime（对口）vs off_regime（错配），并动态标记今日休眠态。"""
    pb_map = {pid: pb for pb in (playbooks or []) if isinstance(pb, dict) and (pid := str(pb.get("playbook_id") or "").strip())}
    by_pb: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ep in episodes:
        by_pb[str(ep.get("playbook_id") or "未标注")].append(ep)
    rows: list[dict[str, Any]] = []
    for pid in list(pb_map.keys()) + [k for k in sorted(by_pb) if k not in pb_map]:
        pb = pb_map.get(pid) or {}
        targets = [str(r).upper() for r in (pb.get("target_regimes") or []) if str(r).upper() in MACRO_REGIMES]
        eps = by_pb.get(pid, [])
        in_eps = [e for e in eps if (not targets) or (e.get("entry_regime") in targets)]
        off_eps = [e for e in eps if targets and (e.get("entry_regime") not in targets)]
        rows.append({
            "playbook_id": pid, "name": str(pb.get("name") or pid),
            "status": str(pb.get("status") or ("EXPLORE" if pid == "EXPLORE" else "UNREGISTERED")),
            "version": int(pb.get("version") or 1), "target_regimes": targets,
            "dormant_today": bool(today_macro_regime and targets and today_macro_regime not in targets),
            "in_regime": _agg_bucket(in_eps, hide_stats_below=min_mature_samples),
            "off_regime": _agg_bucket(off_eps, hide_stats_below=1),
        })
    return rows
