# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/pet_strength_adapter.py · 单宠真实战绩聚合适配器（只读，零写盘，零 import tools.*）。

从单个席位（seat）的真实事件流、模拟账本成交流水、全景战役/道场记录、纪律审计与 Pick Alpha 作业本中
提取统计输入，调用 `pet_strength.compute_pet_profile()` 生成等级/称号/经验进度与五维战力雷达。
缺失指标一律传 None 或保持默认值，让 `pet_strength.py` 内置的小样本收缩至中性分 50 机制自然生效。
"""
from __future__ import annotations

import math
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_PS = load_sibling_module(__file__, __package__ or "", "agent_arena", "pet_strength")
_PERF = load_sibling_module(__file__, __package__ or "", "agent_arena", "performance")
_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")
_DISC = load_sibling_module(__file__, __package__ or "", "agent_arena", "discipline")

_WATCH_EVENT_TYPES: frozenset[str] = frozenset({"CHECKIN", "RESUME", "WAKE_HIT"})
_LIVE_ACTIVITY_TYPES: frozenset[str] = frozenset({
    "CHECKIN", "RESUME", "WAKE_HIT", "TOOL_SCAN", "ORDER_SUBMIT", "ORDER_FILL", "ORDER_PASS", "COMPANION_ASK",
})
_NON_SNIPER_WAKE_TYPES: frozenset[str] = frozenset({"schedule_time", "lifeline", "campaign_exam"})
_OP_EVENT_TYPES: frozenset[str] = frozenset({"ORDER_SUBMIT", "ORDER_PASS"})


def _sf(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        parsed = float(val)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")[:8]
    return s if (len(s) == 8 and s.isdigit()) else ""


def _analyze_universe_closed_trades(
    sim_dir: Path,
    uid: str,
    events_for_uid: list[dict[str, Any]],
) -> dict[str, Any]:
    """基于 FIFO 成交流水核算单宇宙已平仓盈亏、最大单笔盈利与 1R 期望值样本。"""
    u_dir = sim_dir / "universes" / uid
    execs = _STORE.read_jsonl_safe(u_dir / "executions.jsonl")
    decs = _STORE.read_jsonl_safe(u_dir / "decisions.jsonl")
    dec_by_order = {
        str(d.get("order_id") or ""): d
        for d in decs
        if isinstance(d, dict) and d.get("order_id")
    }
    submit_sl_by_key: dict[tuple[str, str], deque[float | None]] = defaultdict(deque)
    for ev in events_for_uid:
        if str(ev.get("event_type") or "").upper() != "ORDER_SUBMIT":
            continue
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        if str(pl.get("side") or "").upper() != "BUY":
            continue
        code = str(pl.get("ts_code") or "").upper()
        if code:
            submit_sl_by_key[(_d8(ev.get("trade_date")), code)].append(_sf(pl.get("stop_loss_1r")))

    ordered = sorted(
        [e for e in execs if isinstance(e, dict)],
        key=lambda x: (_d8(x.get("trade_date")), str(x.get("ts") or "")),
    )
    lots: dict[str, deque[list[Any]]] = defaultdict(deque)
    closed_trades = 0
    gross_profit = 0.0
    gross_loss = 0.0
    best_win_pct: float | None = None
    r_multiples: list[float] = []
    active_dates: set[str] = set()

    for ex in ordered:
        code = str(ex.get("ts_code") or "").upper()
        side = str(ex.get("side") or "").upper()
        qty = int(ex.get("qty") or 0)
        px = _sf(ex.get("price")) or 0.0
        fee = _sf(ex.get("fee")) or 0.0
        d8 = _d8(ex.get("trade_date"))
        if d8:
            active_dates.add(d8)
        if not code or qty <= 0 or px <= 0:
            continue
        if side == "BUY":
            dec = dec_by_order.get(str(ex.get("order_id") or "")) or {}
            sl_q = submit_sl_by_key.get((d8, code))
            ev_sl = sl_q.popleft() if sl_q else None
            sl = _sf(ex.get("stop_loss_1r")) or _sf(dec.get("stop_loss_1r")) or ev_sl
            lots[code].append([float(qty), px + fee / qty, px, sl])
        elif side == "SELL" and lots[code]:
            rem = float(qty)
            sell_net_px = px - fee / qty
            trade_pnl = 0.0
            cost_basis = 0.0
            risk_total = 0.0
            has_risk = True
            matched = 0.0
            while rem > 0 and lots[code]:
                lot = lots[code][0]
                take = min(rem, float(lot[0]))
                entry_net = float(lot[1])
                entry_px = float(lot[2])
                sl = lot[3]
                trade_pnl += take * (sell_net_px - entry_net)
                cost_basis += take * entry_net
                if sl is not None and 0.0 < sl < entry_px:
                    risk_total += take * (entry_px - sl)
                else:
                    has_risk = False
                matched += take
                lot[0] = float(lot[0]) - take
                rem -= take
                if lot[0] <= 1e-6:
                    lots[code].popleft()
            if matched > 0:
                closed_trades += 1
                if trade_pnl > 0:
                    gross_profit += trade_pnl
                elif trade_pnl < 0:
                    gross_loss += abs(trade_pnl)
                if cost_basis > 0:
                    ret_pct = trade_pnl / cost_basis * 100.0
                    if ret_pct > 0 and (best_win_pct is None or ret_pct > best_win_pct):
                        best_win_pct = ret_pct
                if has_risk and risk_total > 1e-6:
                    r_multiples.append(trade_pnl / risk_total)

    pass_count = sum(
        1 for d in decs
        if isinstance(d, dict) and str(d.get("action") or "").upper() == "PASS"
    )
    return {
        "trade_count": len(ordered),
        "pass_count": pass_count,
        "closed_trades": closed_trades,
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "best_win_pct": best_win_pct,
        "r_multiples": r_multiples,
        "active_dates": active_dates,
    }


def _count_squad_appearances(
    own_campaigns: dict[str, dict[str, Any]],
) -> int:
    """仅依据本宠持久化战役记录统计多宠同台次数（删除他宠绝不回退，保 XP 单调不掉级）。"""
    squad_hits = 0
    for rec in own_campaigns.values():
        if not isinstance(rec, dict):
            continue
        cid = str(rec.get("cohort_id") or "").strip().lower()
        peer_cnt = int(rec.get("peer_count") or 0)
        if cid.startswith("coh_") or peer_cnt >= 2 or bool(rec.get("is_squad")):
            squad_hits += 1
    return squad_hits


def _compute_recent_return(
    curve: dict[str, Any] | None,
    camp_history: list[dict[str, Any]],
    *,
    has_live_activity: bool,
) -> float | None:
    pts = list((curve or {}).get("points") or []) if isinstance(curve, dict) else []
    if has_live_activity and len(pts) >= 3:
        tail = pts[-min(len(pts), 6):]
        eq0 = _sf(tail[0].get("equity"))
        eq1 = _sf(tail[-1].get("equity"))
        if eq0 and eq0 > 0 and eq1 is not None and eq1 > 0:
            return round((eq1 / eq0 - 1.0) * 100.0, 2)
    camp_rets = [_sf(c.get("return_pct")) for c in camp_history if _sf(c.get("return_pct")) is not None]
    if camp_rets:
        return round(float(camp_rets[0]), 2)
    return None


def _compute_wake_metrics(
    events: list[dict[str, Any]],
    wake_inbox: list[dict[str, Any]],
) -> tuple[float | None, int | None]:
    """计算狙击唤醒规则的响应命中率（0..100 百分数）与样本量，无样本返回 (None, None)。"""
    live_events = [e for e in events if str(e.get("mode") or "live_paper") == "live_paper"]
    followed_pairs: set[tuple[str, str]] = set()
    for ev in live_events:
        et = str(ev.get("event_type") or "").upper()
        if et not in ("TOOL_SCAN", "ORDER_SUBMIT", "ORDER_PASS", "ORDER_FILL"):
            continue
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        d8 = _d8(ev.get("trade_date"))
        codes: list[str] = []
        if pl.get("ts_code"):
            codes.append(str(pl["ts_code"]).upper())
        if isinstance(pl.get("ts_codes"), list):
            codes.extend(str(c).upper() for c in pl["ts_codes"] if c)
        for c in codes:
            if c and d8:
                followed_pairs.add((d8, c))

    sniper_wakes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for w in wake_inbox:
        if not isinstance(w, dict):
            continue
        if str(w.get("mode") or "live_paper") == "replay_campaign":
            continue
        rtype = str(w.get("rule_type") or "").strip().lower()
        if rtype in _NON_SNIPER_WAKE_TYPES:
            continue
        wid = str(w.get("id") or "")
        if wid:
            seen_ids.add(wid)
        sniper_wakes.append(w)

    for ev in live_events:
        if str(ev.get("event_type") or "").upper() != "WAKE_HIT":
            continue
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        rtype = str(pl.get("rule_type") or "").strip().lower()
        if rtype in _NON_SNIPER_WAKE_TYPES:
            continue
        wid = str(pl.get("wake_id") or pl.get("id") or "")
        if wid and wid in seen_ids:
            continue
        sniper_wakes.append({
            "read": False,
            "trade_date": _d8(ev.get("trade_date")),
            "ts_code": str(pl.get("ts_code") or "").upper(),
        })

    if not sniper_wakes:
        return None, None
    hits = 0
    for w in sniper_wakes:
        code = str(w.get("ts_code") or "").upper()
        d8 = _d8(w.get("trade_date") or str(w.get("ts") or "")[:10])
        matched = bool(code and d8 and (d8, code) in followed_pairs)
        if bool(w.get("read")) or matched:
            hits += 1
    sample_n = len(sniper_wakes)
    return round(hits / sample_n * 100.0, 1), sample_n


def _compute_timing_quality(
    hw_summary: dict[str, Any] | None,
    dojo_history: list[dict[str, Any]],
) -> float | None:
    """结合 Pick Alpha 选股超额与道场双盲评分推导时机质量分（0..100），无样本返回 None。"""
    scores: list[float] = []
    hw = hw_summary if isinstance(hw_summary, dict) else {}
    pairs = int(hw.get("compared_pairs") or 0)
    avg_alpha = _sf(hw.get("avg_pick_alpha_pct"))
    if pairs > 0 and avg_alpha is not None:
        scores.append(max(0.0, min(100.0, 50.0 + 50.0 * math.tanh(avg_alpha / 6.0))))

    dojo_vals = [
        _sf(d.get("score"))
        for d in dojo_history
        if isinstance(d, dict) and d.get("revealed") and _sf(d.get("score")) is not None
    ]
    if dojo_vals:
        scores.append(max(0.0, min(100.0, sum(float(v) for v in dojo_vals) / len(dojo_vals))))

    if not scores:
        return None
    return round(sum(scores) / len(scores), 1)


def collect_pet_strength_inputs(
    ctx: Any,
    store: Any,
    seat: dict[str, Any],
    *,
    all_seats: list[dict[str, Any]] | None = None,
    account: dict[str, Any] | None = None,
    hw_summary: dict[str, Any] | None = None,
    camp_overview: dict[str, Any] | None = None,
    discipline_summary: dict[str, Any] | None = None,
    live_curve: dict[str, Any] | None = None,
    sim_base_dir: Path | None = None,
) -> tuple[dict[str, Any], bool]:
    """聚合单个席位的真实统计输入，返回 `(stats_dict, has_data)`，严格按席位隔离。"""
    aid = str(seat["agent_id"])
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()

    # 读取全量事件与收件箱，确保 XP 单调不因窗口截断而掉级
    all_events = store.read_events(aid, limit=0)
    all_wake_inbox = store.read_wake_inbox(aid, limit=0)
    lesson_cards = _STORE.read_jsonl_safe(store.agent_dir(aid) / "lesson_cards.jsonl")
    camp_doc = store.load_replay_campaigns(aid)
    campaigns_map = camp_doc.get("campaigns") if isinstance(camp_doc.get("campaigns"), dict) else {}

    camp_hist = list((camp_overview or {}).get("history") or [])
    dojo_hist = list((camp_overview or {}).get("dojo_history") or [])
    if camp_overview is None:
        finished_camp_cnt = sum(
            1 for rec in campaigns_map.values()
            if isinstance(rec, dict) and str(rec.get("status") or "FINISHED").upper() != "ACTIVE"
        )
        revealed_dojo_cnt = sum(
            1 for e in all_events
            if str(e.get("mode") or "") == "dojo_run"
            and isinstance(e.get("payload"), dict)
            and e["payload"].get("tool") == "dojo_reveal"
        )
    else:
        finished_camp_cnt = len(camp_hist)
        revealed_dojo_cnt = sum(1 for d in dojo_hist if isinstance(d, dict) and d.get("revealed"))
    dungeon_completions = finished_camp_cnt + revealed_dojo_cnt

    # 晚间/周度复盘次数（兼容事件流与 lesson_cards 落盘，取大值保单调）
    nightly_ev = sum(1 for e in all_events if str(e.get("event_type") or "").upper() == "NIGHTLY_REVIEW")
    weekly_ev = sum(1 for e in all_events if str(e.get("event_type") or "").upper() == "WEEKLY_REVIEW")
    nightly_card = sum(1 for c in lesson_cards if str(c.get("kind") or "").lower() == "nightly_review")
    weekly_card = sum(1 for c in lesson_cards if str(c.get("kind") or "").lower() == "weekly_review")
    nightly_reviews = max(nightly_ev, nightly_card)
    weekly_reviews = max(weekly_ev, weekly_card)

    # 看盘/值守次数（只增不减）
    live_events = [e for e in all_events if str(e.get("mode") or "live_paper") == "live_paper"]
    explicit_watch = 0
    active_live_dates: set[str] = set()
    op_events = 0
    for ev in live_events:
        et = str(ev.get("event_type") or "").upper()
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        d8 = _d8(ev.get("trade_date"))
        if et in _LIVE_ACTIVITY_TYPES and d8:
            active_live_dates.add(d8)
        if et in _WATCH_EVENT_TYPES:
            explicit_watch += 1
        elif et == "COMPANION_ASK" and str(pl.get("prompt_kind") or "").lower() != "campaign_wake":
            explicit_watch += 1
        if et in _OP_EVENT_TYPES and pl.get("kind") not in ("cond_order_add", "cond_order_cancel", "order_cancel"):
            op_events += 1
    watch_sessions = max(explicit_watch, len(active_live_dates), max(0, int(seat.get("session_epoch") or 0)))

    # 组队同台次数（仅读本宠自身战役元数据，杜绝删他宠掉级）
    squad_appearances = _count_squad_appearances(campaigns_map)

    # 统一事件口径窗口（500 条），避免 /state(120) 与 /performance(500) 雷达分叉
    eff_hw_summary = hw_summary
    eff_disc_summary = discipline_summary
    if len(all_events) > 120 or eff_hw_summary is None or eff_disc_summary is None:
        canonical_events = all_events[-500:]
        stock_names = _ALPHA.load_stock_names(ctx) if ctx is not None else {}
        eff_hw_summary = _ALPHA.build_pick_alpha_homework(ctx, canonical_events, stock_names)["summary"]
        eff_disc_summary = _DISC.build_discipline_audit(
            ctx, store, seat, sim_base_dir=sim_dir, stock_names=stock_names, events=canonical_events,
        )["summary"]

    # 汇总实盘与全部副本宇宙的 FIFO 平仓指标
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    universe_ids = list(dict.fromkeys([
        sim_uid,
        *campaigns_map.keys(),
        *(str(u) for u in (seat.get("replay_uids") or []) if u),
    ]))
    events_by_uid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ev in all_events:
        u = str(ev.get("sim_uid") or "")
        if u:
            events_by_uid[u].append(ev)

    total_trades = 0
    total_passes = 0
    closed_trades = 0
    gross_profit = 0.0
    gross_loss = 0.0
    best_win_pct: float | None = None
    all_r: list[float] = []
    all_trade_dates: set[str] = set(active_live_dates)
    live_trade_count = 0

    for uid in universe_ids:
        u_stat = _analyze_universe_closed_trades(sim_dir, uid, events_by_uid.get(uid) or [])
        if uid == sim_uid:
            live_trade_count = u_stat["trade_count"]
        total_trades += u_stat["trade_count"]
        total_passes += u_stat["pass_count"]
        closed_trades += u_stat["closed_trades"]
        gross_profit += u_stat["gross_profit"]
        gross_loss += u_stat["gross_loss"]
        if u_stat["best_win_pct"] is not None and (best_win_pct is None or u_stat["best_win_pct"] > best_win_pct):
            best_win_pct = u_stat["best_win_pct"]
        all_r.extend(u_stat["r_multiples"])
        all_trade_dates.update(u_stat["active_dates"])

    # 收益率与回撤（空仓无交易的全新宠物保持 None -> 中性 50）
    curve = live_curve if isinstance(live_curve, dict) else _PERF.build_live_equity_curve(ctx, seat, account, sim_base_dir=sim_dir)
    live_ret = _sf((account or {}).get("return_pct"))
    if live_ret is None and isinstance(curve, dict):
        live_ret = _sf(curve.get("latest_return_pct"))
    has_live_trade_or_pnl = bool(live_trade_count > 0 or (live_ret is not None and abs(live_ret) > 1e-6))

    camp_rets = [_sf(c.get("return_pct")) for c in camp_hist if _sf(c.get("return_pct")) is not None]
    if has_live_trade_or_pnl and live_ret is not None:
        return_pct: float | None = round(live_ret, 2)
    elif camp_rets:
        return_pct = round(sum(float(r) for r in camp_rets) / len(camp_rets), 2)
    else:
        return_pct = None

    recent_return_pct = _compute_recent_return(curve, camp_hist, has_live_activity=has_live_trade_or_pnl)

    mdd_candidates: list[float] = []
    live_mdd = _sf((curve or {}).get("max_drawdown_pct"))
    if live_mdd is not None and (has_live_trade_or_pnl or live_mdd > 0.0):
        mdd_candidates.append(abs(live_mdd))
    for c in camp_hist:
        cm = _sf(c.get("max_drawdown_pct"))
        if cm is not None and (int(c.get("trade_count") or 0) > 0 or abs(cm) > 0.0):
            mdd_candidates.append(abs(cm))
    max_drawdown_pct = round(max(mdd_candidates), 2) if mdd_candidates else None

    # 纪律字段
    disc = eff_disc_summary if isinstance(eff_disc_summary, dict) else {}
    stop_loss_1r_rate = _sf(disc.get("discipline_1r_rate_pct"))
    planned_trades = int(disc.get("total_planned_trades") or 0)
    raw_tilt = (
        int(disc.get("cond_cancel_count") or 0)
        + int(disc.get("stop_breach_count") or 0)
        + int(disc.get("force_override_count") or 0)
        + int((eff_hw_summary or {}).get("hallucinated_count") or 0)
    )
    has_disc_data = bool(planned_trades > 0 or raw_tilt > 0)
    tilt_violations: int | None = raw_tilt if has_disc_data else None
    # 无纪律审计样本但存在平仓时显式给中性分 50，避免 pet_strength.py 按 closed_trades>0 默认 100 分
    tilt_avoidance_rate: float | None = None if has_disc_data else (_PS.NEUTRAL_SCORE if closed_trades > 0 else None)
    expectancy_r = round(sum(all_r) / len(all_r), 3) if all_r else None

    # 敏锐字段
    wake_hit_rate, wake_sample_count = _compute_wake_metrics(all_events, all_wake_inbox)
    timing_quality_score = _compute_timing_quality(eff_hw_summary, dojo_hist)

    # 勤奋：每周期平均操作次数
    total_ops = max(total_trades + total_passes, op_events)
    active_periods = max(len(all_trade_dates), finished_camp_cnt, 1 if total_ops > 0 else 0)
    avg_ops_per_period = round(total_ops / active_periods, 2) if active_periods > 0 else 0.0

    stats: dict[str, Any] = {
        "watch_sessions": watch_sessions,
        "dungeon_completions": dungeon_completions,
        "nightly_reviews": nightly_reviews,
        "weekly_reviews": weekly_reviews,
        "is_squad": squad_appearances > 0,
        "squad_appearances": squad_appearances,
        "avg_ops_per_period": avg_ops_per_period,
        "return_pct": return_pct,
        "recent_return_pct": recent_return_pct,
        "best_win_pct": round(best_win_pct, 2) if best_win_pct is not None else (0.0 if closed_trades > 0 else None),
        "max_drawdown_pct": max_drawdown_pct,
        "stop_loss_1r_rate": stop_loss_1r_rate,
        "closed_trades": closed_trades,
        "gross_profit": round(gross_profit, 2) if closed_trades > 0 else None,
        "gross_loss": round(gross_loss, 2) if closed_trades > 0 else None,
        "expectancy_r": expectancy_r,
        "tilt_violations": tilt_violations,
        "tilt_avoidance_rate": tilt_avoidance_rate,
        "wake_hit_rate": wake_hit_rate,
        "wake_sample_count": wake_sample_count,
        "timing_quality_score": timing_quality_score,
    }
    has_data = bool(
        watch_sessions > 0
        or dungeon_completions > 0
        or nightly_reviews > 0
        or weekly_reviews > 0
        or total_trades > 0
        or closed_trades > 0
        or return_pct is not None
        or stop_loss_1r_rate is not None
        or wake_sample_count
        or timing_quality_score is not None
    )
    return stats, has_data


def build_pet_strength_profile(
    ctx: Any,
    store: Any,
    seat: dict[str, Any] | None,
    *,
    all_seats: list[dict[str, Any]] | None = None,
    account: dict[str, Any] | None = None,
    hw_summary: dict[str, Any] | None = None,
    camp_overview: dict[str, Any] | None = None,
    discipline_summary: dict[str, Any] | None = None,
    live_curve: dict[str, Any] | None = None,
    sim_base_dir: Path | None = None,
) -> dict[str, Any] | None:
    """为单个席位生成完整的等级/称号/经验进度 + 五维战力雷达档案。"""
    if not isinstance(seat, dict) or not seat.get("agent_id"):
        return None
    stats, has_data = collect_pet_strength_inputs(
        ctx,
        store,
        seat,
        all_seats=all_seats,
        account=account,
        hw_summary=hw_summary,
        camp_overview=camp_overview,
        discipline_summary=discipline_summary,
        live_curve=live_curve,
        sim_base_dir=sim_base_dir,
    )
    profile = _PS.compute_pet_profile(stats)
    return {
        "agent_id": str(seat["agent_id"]),
        "has_data": has_data,
        "xp_level": profile["xp_level"],
        "strength": profile["strength"],
    }
