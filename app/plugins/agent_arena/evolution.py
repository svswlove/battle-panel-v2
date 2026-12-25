# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/evolution.py · 单宠交易进化体检只读组装器与 /seats/{agent_id}/evolution 路由。"""
from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException, Query

from app.core import paths as _paths
from app.shared.arena_call_grader import grade_due_calls
from app.shared.arena_qfq import load_qfq_bars_from_track_pool
from app.shared.arena_evolution_math import (
    build_daily_regime_series,
    build_position_episodes,
    compute_clean_move_pass_audit,
    compute_planned_trade_and_ap_stats,
    compute_playbook_regime_stats,
    compute_regime_benchmark_alpha,
    compute_unfilled_limit_stats,
    format_evening_6line_summary,
    norm_d8,
)
from app.shared.plugin_kit import load_sibling_module

_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")
_DISC = load_sibling_module(__file__, __package__ or "", "agent_arena", "discipline")
_PERF = load_sibling_module(__file__, __package__ or "", "agent_arena", "performance")
_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")


def _load_kline_bars(ctx: Any, codes: list[str], *, min_date: str = "", anchor_date: str = "") -> dict[str, list[dict[str, Any]]]:
    return load_qfq_bars_from_track_pool(ctx, codes, min_date=min_date, anchor_date=anchor_date)


def _load_call_intraday_bars(ctx: Any, journal_rows: list[dict[str, Any]], eff_today: str) -> dict[str, list[dict[str, Any]]]:
    quotes_mod = getattr(ctx, "quotes", None) if ctx is not None else None
    if quotes_mod is None or not eff_today:
        return {}
    syms: set[str] = set()
    for j in (journal_rows or [])[-4:]:
        if isinstance(j, dict) and norm_d8(j.get("trade_date") or j.get("ts")) < eff_today:
            for c in (j.get("tomorrow_calls") or []):
                if isinstance(c, dict) and (sym := str(c.get("symbol") or c.get("ts_code") or "").strip().upper()):
                    syms.add(sym)
    out: dict[str, list[dict[str, Any]]] = {}
    for sym in sorted(syms):
        rows = _ALPHA._load_minute_bars_cached(quotes_mod, sym, eff_today)  # noqa: SLF001
        if rows:
            out[sym] = [{"time": hm, "low": px, "price": px} for hm, px, _ in rows]
    return out


def _load_sentiment_rows(ctx: Any, *, limit: int = 45) -> list[dict[str, Any]]:
    if ctx is None or not hasattr(ctx, "db_read"):
        return []
    rows: list[dict[str, Any]] = []
    with contextlib.suppress(Exception):
        conn = ctx.db_read("track_pool.db")
        try:
            sql = "SELECT trade_date, stage, up_cnt, down_cnt, zt_total, dt_total FROM sentiment ORDER BY trade_date DESC LIMIT ?"
            for r in conn.execute(sql, (max(5, int(limit)),)).fetchall():
                rows.append({"trade_date": norm_d8(r[0]), "stage": r[1], "up_cnt": r[2], "down_cnt": r[3], "zt_total": r[4], "dt_total": r[5]})
        finally:
            conn.close()
    return list(reversed(rows))


def _load_panel_regime_inputs(ctx: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    amv_doc: dict[str, Any] | None = None
    panic_series: list[dict[str, Any]] = []
    if ctx is not None and hasattr(ctx, "panel_json"):
        with contextlib.suppress(Exception):
            raw = ctx.panel_json("amv_regime_latest")
            if isinstance(raw, dict):
                amv_doc = raw
        with contextlib.suppress(Exception):
            pb = ctx.panel_json("panic_breadth")
            if isinstance(pb, dict) and isinstance(pb.get("series"), list):
                panic_series = [x for x in pb["series"] if isinstance(x, dict)]
    return amv_doc, panic_series


def _make_price_fn(bars_by_code: dict[str, list[dict[str, Any]]]) -> Callable[[str, str, str], list[dict[str, Any]]]:
    def _fn(code: str, start_d8: str, end_d8: str) -> list[dict[str, Any]]:
        s, e = norm_d8(start_d8), norm_d8(end_d8)
        return [b for b in bars_by_code.get(str(code).upper(), ()) if s <= b["trade_date"] <= e]
    return _fn


def _load_seat_playbooks(store: Any, agent_id: str) -> list[dict[str, Any]]:
    doc = _STORE.read_json_safe(store.agent_dir(agent_id) / "playbooks.json", None)
    if isinstance(doc, dict) and isinstance(doc.get("playbooks"), list):
        return [p for p in doc["playbooks"] if isinstance(p, dict)]
    return []


def _load_seat_journal(store: Any, agent_id: str, *, limit: int = 40) -> list[dict[str, Any]]:
    rows = _STORE.read_jsonl_safe(store.agent_dir(agent_id) / "journal.jsonl")
    return rows[-limit:] if limit > 0 else rows


def _load_seat_changelog(store: Any, agent_id: str, *, limit: int = 30) -> list[dict[str, Any]]:
    rows = _STORE.read_jsonl_safe(store.agent_dir(agent_id) / "strategy_changelog.jsonl")
    return rows[-limit:] if limit > 0 else rows


def _collect_scope_sim_files(
    store: Any,
    seat: dict[str, Any],
    sim_dir: Path,
    scope: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    aid = str(seat["agent_id"])
    live_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    uids: list[str] = []
    if scope in ("live", "all"):
        uids.append(live_uid)
    if scope in ("campaign", "all"):
        cdoc = store.load_replay_campaigns(aid)
        camp_ids = list((cdoc.get("campaigns") or {}).keys()) if isinstance(cdoc, dict) else []
        for u in dict.fromkeys([seat.get("active_replay_uid"), *(seat.get("replay_uids") or []), *camp_ids]):
            if u and str(u) != live_uid:
                uids.append(str(u))
    execs: list[dict[str, Any]] = []
    decs: list[dict[str, Any]] = []
    eq_pts: list[dict[str, Any]] = []
    for uid in uids:
        udir = sim_dir / "universes" / uid
        execs.extend(_STORE.read_jsonl_safe(udir / "executions.jsonl"))
        decs.extend(_STORE.read_jsonl_safe(udir / "decisions.jsonl"))
        if uid == live_uid:
            st = _STORE.read_json_safe(udir / "state.json", None)
            if isinstance(st, dict) and isinstance(st.get("equity_curve"), list):
                eq_pts = [x for x in st["equity_curve"] if isinstance(x, dict)]
    return execs, decs, eq_pts


def build_evolution_report(
    ctx: Any,
    store: Any,
    seat: dict[str, Any] | None,
    *,
    scope: str = "live",
    window_days: int = 20,
    sim_base_dir: Optional[Path] = None,
    today_date8: str = "",
) -> dict[str, Any]:
    """构建单宠交易进化只读体检报告（面板与 Agent 100% 同源）。"""
    clean_scope = scope if scope in ("live", "campaign", "all") else "live"
    win = max(5, min(120, int(window_days or 20)))
    if not isinstance(seat, dict):
        return {"ok": False, "error": "seat_not_found", "scope": clean_scope}

    aid = str(seat["agent_id"])
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    execs, decs, eq_pts = _collect_scope_sim_files(store, seat, sim_dir, clean_scope)
    events = store.read_events(aid, limit=0)
    playbooks = _load_seat_playbooks(store, aid)
    tag_ov_doc = _STORE.read_json_safe(store.agent_dir(aid) / "playbook_tag_overrides.json", None)
    tag_overrides = [x for x in (tag_ov_doc.get("overrides") or []) if isinstance(x, dict)] if isinstance(tag_ov_doc, dict) else []
    stop_ov_doc = _STORE.read_json_safe(store.agent_dir(aid) / "position_plan_overrides.json", None)
    stop_overrides = dict(stop_ov_doc.get("positions") or {}) if isinstance(stop_ov_doc, dict) and isinstance(stop_ov_doc.get("positions"), dict) else {}
    live_uid_s = str(seat.get("sim_uid") or f"arena_{aid}")
    live_state = _STORE.read_json_safe(sim_dir / "universes" / live_uid_s / "state.json", None)
    pos_qty_map = {
        str(k).upper(): int(v.get("qty") or 0)
        for k, v in (((live_state or {}).get("positions") or {}).items() if isinstance(live_state, dict) else ())
        if isinstance(v, dict) and int(v.get("qty") or 0) > 0
    }
    journal_rows = _load_seat_journal(store, aid, limit=60)
    changelog = _load_seat_changelog(store, aid, limit=30)
    wake_rules = store.load_wake_rules(aid)

    amv_doc, panic_series = _load_panel_regime_inputs(ctx)
    sent_rows = _load_sentiment_rows(ctx, limit=max(45, win + 20))
    fb_bench = _PERF._load_benchmark_series(ctx, "000001.SH") if not panic_series else []  # noqa: SLF001
    daily_regime = build_daily_regime_series(
        amv_regime_doc=amv_doc, panic_series=panic_series,
        sentiment_rows=sent_rows, fallback_bench_series=fb_bench,
    )
    eff_today = norm_d8(today_date8) or (max(daily_regime.keys()) if daily_regime else _STORE.today8())
    today_macro = (daily_regime.get(eff_today) or {}).get("macro_regime") or "CHOPPY"

    # 聚合所有涉及标的，批量单次查库
    codes: set[str] = set()
    for r in execs + decs:
        if isinstance(r, dict) and r.get("ts_code"):
            codes.add(str(r["ts_code"]).upper())
    for ev in events:
        if isinstance(ev, dict):
            pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            if pl.get("ts_code"):
                codes.add(str(pl["ts_code"]).upper())
            for rc in (pl.get("rejected_candidates") or []):
                if isinstance(rc, dict) and rc.get("ts_code"):
                    codes.add(str(rc["ts_code"]).upper())
    for j in journal_rows:
        for c in (j.get("tomorrow_calls") or []):
            if isinstance(c, dict) and (c.get("symbol") or c.get("ts_code")):
                codes.add(str(c.get("symbol") or c.get("ts_code")).upper())

    bars_by_code = _load_kline_bars(ctx, list(codes), anchor_date=eff_today)
    price_fn = _make_price_fn(bars_by_code)

    episodes = build_position_episodes(
        execs, decs, price_series_fn=price_fn, daily_regime_map=daily_regime,
        registered_playbooks=playbooks, tag_overrides=tag_overrides, stop_overrides=stop_overrides,
    )
    open_playbook_counts: dict[str, int] = {}
    for code_op, qty_op in pos_qty_map.items():
        if qty_op <= 0:
            continue
        code_execs = [e for e in execs if isinstance(e, dict) and str(e.get("ts_code") or "").upper() == code_op and str(e.get("side") or "").upper() == "BUY"]
        if code_execs:
            last_buy = code_execs[-1]
            pb_open = str(last_buy.get("playbook_id") or "").strip()
            if not pb_open:
                for ov in reversed(tag_overrides):
                    if (ov.get("order_id") and ov.get("order_id") == last_buy.get("order_id")) or (ov.get("exec_id") and ov.get("exec_id") == last_buy.get("exec_id")) or (str(ov.get("ts_code") or "").upper() == code_op and (not ov.get("trade_date") or norm_d8(ov.get("trade_date")) == norm_d8(last_buy.get("trade_date")))):
                        pb_open = str(ov.get("playbook_id") or "").strip()
                        break
            if pb_open:
                open_playbook_counts[pb_open] = open_playbook_counts.get(pb_open, 0) + 1
    pb_stats = compute_playbook_regime_stats(episodes, playbooks, today_macro_regime=today_macro, min_mature_samples=5)
    for row_pb in pb_stats:
        row_pb["open_positions_count"] = open_playbook_counts.get(str(row_pb.get("playbook_id") or ""), 0)
    bench_alpha = compute_regime_benchmark_alpha(eq_pts, daily_regime, window_days=win)
    pass_audit = compute_clean_move_pass_audit(events, playbooks, daily_regime, price_series_fn=price_fn)
    unfilled = compute_unfilled_limit_stats(decs, execs, price_series_fn=price_fn)
    planned_ap = compute_planned_trade_and_ap_stats(episodes, events, journal_rows, wake_rules)

    # 汇总病因分布与反刷分指标
    causes: dict[str, int] = {}
    for ep in episodes:
        c = str(ep.get("excursion_cause") or "other")
        causes[c] = causes.get(c, 0) + 1
    buy_decs = [d for d in decs if isinstance(d, dict) and str(d.get("action") or "").upper() == "BUY"]
    ov_oids = {str(ov.get("order_id") or "").strip() for ov in tag_overrides if ov.get("order_id")}
    untagged_cnt = sum(
        1 for d in buy_decs
        if not str(d.get("playbook_id") or "").strip()
        and str(d.get("order_id") or "").strip() not in ov_oids
        and str(d.get("logic_tag") or "").strip() in ("", "未标注", "未标记", "1-3d", "3-5d", "1-2w")
    )
    untagged_rate = round(untagged_cnt / len(buy_decs) * 100.0, 1) if buy_decs else 0.0

    day_orders = [d for d in decs if isinstance(d, dict) and str(d.get("action") or "").upper() in ("BUY", "SELL")]
    day_execs = [e for e in execs if isinstance(e, dict)]
    intraday_map = _load_call_intraday_bars(ctx, journal_rows, eff_today)
    graded_calls = grade_due_calls(
        journal_rows, today_date8=eff_today, bars_by_code=bars_by_code,
        day_orders=day_orders, day_executions=day_execs,
        intraday_by_code=intraday_map, positions_qty_by_code=pos_qty_map,
    )

    disc_sum = _DISC.build_discipline_audit(ctx, store, seat, sim_base_dir=sim_dir, events=events)["summary"]
    report: dict[str, Any] = {
        "ok": True,
        "agent_id": aid,
        "scope": clean_scope,
        "window_days": win,
        "as_of_date": eff_today,
        "today_macro_regime": today_macro,
        "episode_count": len(episodes),
        "playbooks": pb_stats,
        "episodes_recent": episodes[-20:],
        "regime_benchmark_alpha": bench_alpha,
        "pass_audit": pass_audit,
        "micro_diagnostics": {
            "excursion_causes": causes,
            "unfilled_limit": unfilled,
            "planned_vs_impulse": planned_ap,
        },
        "discipline_summary": disc_sum,
        "anti_gaming": {
            "untagged_buy_orders": untagged_cnt,
            "total_buy_orders": len(buy_decs),
            "untagged_rate_pct": untagged_rate,
            "emergency_reset_count": sum(1 for x in changelog if isinstance(x, dict) and x.get("emergency_reset")),
        },
        "graded_tomorrow_calls": graded_calls,
        "changelog_recent": changelog[-15:],
        "journal_recent": journal_rows[-10:],
    }
    report["summary_6lines"] = format_evening_6line_summary(report)
    return report


def register_evolution_routes(
    router: APIRouter,
    ctx: Any,
    store: Any,
    *,
    sim_base_dir: Optional[Path] = None,
) -> None:
    @router.get("/seats/{agent_id}/evolution")
    def get_seat_evolution(
        agent_id: str,
        scope: str = Query(default="live"),
        window_days: int = Query(default=20, ge=5, le=120),
        today_date: str = Query(default=""),
    ) -> dict[str, Any]:
        seat = store.get_seat(agent_id)
        if seat is None:
            raise HTTPException(status_code=404, detail=f"席位不存在: {agent_id}")
        return build_evolution_report(
            ctx, store, seat, scope=scope, window_days=window_days,
            sim_base_dir=sim_base_dir, today_date8=today_date,
        )
