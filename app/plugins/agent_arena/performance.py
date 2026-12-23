# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/performance.py · 单宠净值曲线（对比大盘基准）与多维度战绩档案。"""
from __future__ import annotations

import contextlib
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.plugins.agent_arena import campaigns as _camp, discipline as _disc, pick_alpha as _alpha, sentinel_style as _ss, store as _store
from app.shared.plugin_kit import load_sibling_module

BENCHMARK_CODES: tuple[tuple[str, str, str], ...] = (
    ("sh", "000001.SH", "上证指数"),
    ("alla", "880008.SH", "全A等权"),
)


def _sf(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")[:8]
    return s if (len(s) == 8 and s.isdigit()) else ""


def _fmt_d8(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 and d8.isdigit() else d8


def _calc_max_drawdown(equities: list[float]) -> float | None:
    vals = [float(v) for v in equities if v is not None and float(v) > 0]
    if len(vals) < 2:
        return 0.0 if len(vals) == 1 else None
    peak, mdd = vals[0], 0.0
    for v in vals[1:]:
        if v > peak:
            peak = v
        elif peak > 0:
            mdd = max(mdd, (peak - v) / peak * 100.0)
    return round(mdd, 2)


def _compute_closed_win_stats(executions: list[dict[str, Any]]) -> dict[str, Any]:
    """基于 FIFO 成交流水核算已平仓回合胜率。"""
    ordered = sorted([e for e in executions if isinstance(e, dict)], key=lambda x: (_d8(x.get("trade_date")), str(x.get("ts") or "")))
    lots: dict[str, deque[list[float]]] = defaultdict(deque)
    pnls: list[float] = []
    for ex in ordered:
        code = str(ex.get("ts_code") or "").upper()
        side = str(ex.get("side") or "").upper()
        qty, px = int(ex.get("qty") or 0), _sf(ex.get("price")) or 0.0
        fee = _sf(ex.get("fee")) or 0.0
        if not code or qty <= 0 or px <= 0:
            continue
        if side == "BUY":
            lots[code].append([float(qty), px + fee / qty])
        elif side == "SELL" and lots[code]:
            rem = float(qty)
            sell_net_px = px - fee / qty
            trade_pnl = 0.0
            matched = 0.0
            while rem > 0 and lots[code]:
                lot = lots[code][0]
                take = min(rem, lot[0])
                trade_pnl += take * (sell_net_px - lot[1])
                matched += take
                lot[0] -= take
                rem -= take
                if lot[0] <= 1e-6:
                    lots[code].popleft()
            if matched > 0:
                pnls.append(round(trade_pnl, 2))
    if not pnls:
        return {"closed_trades": 0, "win_trades": 0, "win_rate_pct": None}
    wins = sum(1 for p in pnls if p > 0)
    return {"closed_trades": len(pnls), "win_trades": wins, "win_rate_pct": round(wins / len(pnls) * 100.0, 1)}


def _load_benchmark_series(ctx: Any, code: str) -> list[tuple[str, float]]:
    """只读获取基准指数日线 [(YYYYMMDD, close), ...]，优先 track_pool.db 并用 quotes 补全最新交易日。"""
    by_date: dict[str, float] = {}
    if ctx is not None and hasattr(ctx, "db_read"):
        with contextlib.suppress(Exception):
            conn = ctx.db_read("track_pool.db")
            try:
                rows = conn.execute(
                    "SELECT trade_date, close FROM kline WHERE ts_code = ? ORDER BY trade_date ASC",
                    (code,),
                ).fetchall()
                for r in rows:
                    d8 = _d8(r[0])
                    cl = _sf(r[1])
                    if d8 and cl is not None and cl > 0:
                        by_date[d8] = float(cl)
            finally:
                conn.close()

    quotes_mod = getattr(ctx, "quotes", None)
    if quotes_mod is not None:
        if code == "880008.SH" and hasattr(quotes_mod, "daily_bars"):
            with contextlib.suppress(Exception):
                for bar in (quotes_mod.daily_bars("sh880008", 60) or []):
                    d8 = _d8(getattr(bar, "time", None) or (bar.get("trade_date") if isinstance(bar, dict) else ""))
                    cl = _sf(getattr(bar, "close_price", None) or getattr(bar, "close", None) or (bar.get("close") if isinstance(bar, dict) else None))
                    if d8 and cl is not None and cl > 0:
                        by_date[d8] = float(cl)
        if hasattr(quotes_mod, "live_indices"):
            with contextlib.suppress(Exception):
                idx_map = quotes_mod.live_indices(wait_s=0.3) or {}
                alt = f"sh{code[:6]}"
                rec = idx_map.get(code) or idx_map.get(alt) if isinstance(idx_map, dict) else None
                if isinstance(rec, dict):
                    cl = _sf(rec.get("price") if rec.get("price") is not None else rec.get("last"))
                    d8 = _d8(rec.get("asof") or rec.get("trade_date")) or _store.today8()
                    if d8 and cl is not None and cl > 0:
                        by_date[d8] = float(cl)
    return sorted(by_date.items(), key=lambda x: x[0])


def _bench_ret_for_dates(series: list[tuple[str, float]], dates: list[str]) -> tuple[list[float | None], float | None]:
    if not series or not dates:
        return [None for _ in dates], None
    # 找到每个 date <= d 的最近收盘价
    def _close_at(d8: str) -> float | None:
        val = None
        for bd, cl in series:
            if bd <= d8:
                val = cl
            else:
                break
        return val

    distinct = sorted(set(dates))
    if len(distinct) == 1:
        # 单日模式：返回当日相对前一交易日的涨跌幅（用于首日曲线终点参照）
        d0 = distinct[0]
        cur = _close_at(d0)
        prev_vals = [cl for bd, cl in series if bd < d0]
        prev = prev_vals[-1] if prev_vals else None
        if cur is not None and prev and prev > 0:
            day_pct = round((cur / prev - 1.0) * 100.0, 2)
            out = [0.0] + [day_pct for _ in dates[1:]] if len(dates) > 1 else [day_pct]
            return out, day_pct
        return [0.0 for _ in dates], 0.0

    base_px = _close_at(dates[0]) or series[0][1]
    if not base_px or base_px <= 0:
        return [None for _ in dates], None
    pts: list[float | None] = []
    for d8 in dates:
        px = _close_at(d8)
        pts.append(round((px / base_px - 1.0) * 100.0, 2) if (px is not None and base_px > 0) else None)
    last_val = next((v for v in reversed(pts) if v is not None), None)
    return pts, last_val


def build_live_equity_curve(
    ctx: Any,
    seat: dict[str, Any] | None,
    account: dict[str, Any] | None,
    *,
    sim_base_dir: Path | None = None,
) -> dict[str, Any]:
    """构建实盘模拟净值曲线与上证/全A双基准对照。"""
    empty = {
        "available": False,
        "points": [],
        "latest_return_pct": None,
        "sh_return_pct": None,
        "alla_return_pct": None,
        "excess_vs_sh_pct": None,
        "excess_vs_alla_pct": None,
        "max_drawdown_pct": None,
        "benchmarks": [
            {"id": "sh", "code": "000001.SH", "name": "上证指数", "return_pct": None},
            {"id": "alla", "code": "880008.SH", "name": "全A等权", "return_pct": None},
        ],
    }
    if not isinstance(seat, dict):
        return empty
    uid = str(seat.get("sim_uid") or "")
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    st = _store.read_json_safe(sim_dir / "universes" / uid / "state.json", None) or {}
    if not st and not account:
        return empty

    init_cash = _sf((account or {}).get("initial_cash")) or _sf(st.get("initial_cash")) or 500000.0
    cur_equity = _sf((account or {}).get("equity"))
    cur_d8 = _d8(st.get("trade_date")) or _store.today8()
    raw_curve = [pt for pt in (st.get("equity_curve") or []) if isinstance(pt, dict)]

    # 按日期聚合；若仅有单日，则保留盘中多采样点
    distinct_dates = {_d8(pt.get("date") or pt.get("trade_date")) for pt in raw_curve if _d8(pt.get("date") or pt.get("trade_date"))}
    if cur_d8:
        distinct_dates.add(cur_d8)

    pts_raw: list[dict[str, Any]] = []
    if len(distinct_dates) > 1:
        by_day: dict[str, dict[str, Any]] = {}
        for pt in raw_curve:
            d8 = _d8(pt.get("date") or pt.get("trade_date"))
            eq = _sf(pt.get("equity"))
            if d8 and eq is not None and eq > 0:
                by_day[d8] = {"date": d8, "label": _fmt_d8(d8), "equity": round(eq, 2)}
        if cur_equity is not None and cur_equity > 0 and cur_d8:
            by_day[cur_d8] = {"date": cur_d8, "label": _fmt_d8(cur_d8), "equity": round(cur_equity, 2)}
        for d8 in sorted(by_day):
            pts_raw.append(by_day[d8])
    else:
        for pt in raw_curve:
            d8 = _d8(pt.get("date") or pt.get("trade_date")) or cur_d8
            tm = str(pt.get("time") or "")[:5]
            eq = _sf(pt.get("equity"))
            if eq is not None and eq > 0:
                pts_raw.append({"date": d8, "label": f"{_fmt_d8(d8)[5:]} {tm}".strip(), "equity": round(eq, 2)})
        if cur_equity is not None and cur_equity > 0:
            if not pts_raw:
                pts_raw.append({"date": cur_d8, "label": "起始", "equity": round(init_cash, 2)})
            if abs(pts_raw[-1]["equity"] - cur_equity) > 0.01 or len(pts_raw) == 1:
                pts_raw.append({"date": cur_d8, "label": "最新", "equity": round(cur_equity, 2)})

    if not pts_raw:
        return empty
    if len(pts_raw) == 1:
        pts_raw.insert(0, {"date": pts_raw[0]["date"], "label": "起点", "equity": round(init_cash, 2)})

    dates_list = [p["date"] for p in pts_raw]
    sh_series = _load_benchmark_series(ctx, "000001.SH")
    alla_series = _load_benchmark_series(ctx, "880008.SH")
    sh_pts, sh_ret = _bench_ret_for_dates(sh_series, dates_list)
    alla_pts, alla_ret = _bench_ret_for_dates(alla_series, dates_list)

    points: list[dict[str, Any]] = []
    equities: list[float] = []
    for idx, p in enumerate(pts_raw):
        eq = p["equity"]
        equities.append(eq)
        pet_ret = round((eq / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
        points.append({
            "date": p["date"],
            "label": p["label"],
            "equity": eq,
            "pet_ret_pct": pet_ret,
            "sh_ret_pct": sh_pts[idx] if idx < len(sh_pts) else None,
            "alla_ret_pct": alla_pts[idx] if idx < len(alla_pts) else None,
        })

    latest_ret = points[-1]["pet_ret_pct"]
    ex_sh = round(latest_ret - sh_ret, 2) if sh_ret is not None else None
    ex_alla = round(latest_ret - alla_ret, 2) if alla_ret is not None else None
    return {
        "available": True,
        "points": points,
        "latest_return_pct": latest_ret,
        "sh_return_pct": sh_ret,
        "alla_return_pct": alla_ret,
        "excess_vs_sh_pct": ex_sh,
        "excess_vs_alla_pct": ex_alla,
        "max_drawdown_pct": _calc_max_drawdown(equities),
        "benchmarks": [
            {"id": "sh", "code": "000001.SH", "name": "上证指数", "return_pct": sh_ret, "excess_pct": ex_sh},
            {"id": "alla", "code": "880008.SH", "name": "全A等权", "return_pct": alla_ret, "excess_pct": ex_alla},
        ],
    }


def build_performance_dashboard(
    ctx: Any,
    store: _store.ArenaPluginStore,
    seat: dict[str, Any] | None,
    *,
    sim_base_dir: Path | None = None,
    stock_names: dict[str, str] | None = None,
    account: dict[str, Any] | None = None,
    hw_summary: dict[str, Any] | None = None,
    camp_overview: dict[str, Any] | None = None,
    events: list[dict[str, Any]] | None = None,
    wake_inbox: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """聚合单宠 S2-B 完整战绩档案、净值对比基准、纪律审计与性格流派哨兵状态。"""
    names = stock_names if isinstance(stock_names, dict) else _alpha.load_stock_names(ctx)
    if not isinstance(seat, dict):
        return {
            "curve": build_live_equity_curve(ctx, None, None, sim_base_dir=sim_base_dir),
            "archive": {"live": {}, "campaign": {}, "dojo": {}, "overall": {}},
            "discipline": _disc.build_discipline_audit(ctx, store, None, sim_base_dir=sim_base_dir, stock_names=names),
            "style_meta": _ss.get_style_meta("balanced"),
            "sentinel": _ss.build_sentinel_status(store, None),
            "pet_profile": None,
        }

    aid = str(seat["agent_id"])
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    all_events = list(events) if events is not None else store.read_events(aid, limit=500)
    inbox = list(wake_inbox) if wake_inbox is not None else store.read_wake_inbox(aid, limit=30)
    acct = account if account is not None else _alpha.read_sim_account(seat["sim_uid"], sim_base_dir=sim_dir)
    hw_sum = hw_summary if hw_summary is not None else _alpha.build_pick_alpha_homework(ctx, all_events, names)["summary"]
    camp_ov = camp_overview if camp_overview is not None else _camp.build_replay_overview(store, ctx, seat, sim_base_dir=sim_dir, stock_names=names)

    curve = build_live_equity_curve(ctx, seat, acct, sim_base_dir=sim_dir)
    disc_audit = _disc.build_discipline_audit(ctx, store, seat, sim_base_dir=sim_dir, stock_names=names, events=all_events)
    disc_sum = disc_audit["summary"]

    # 实盘统计
    live_execs = _store.read_jsonl_safe(sim_dir / "universes" / str(seat["sim_uid"]) / "executions.jsonl")
    live_decs = _store.read_jsonl_safe(sim_dir / "universes" / str(seat["sim_uid"]) / "decisions.jsonl")
    live_win = _compute_closed_win_stats(live_execs)
    live_pass_cnt = sum(1 for d in live_decs if isinstance(d, dict) and str(d.get("action") or "").upper() == "PASS")
    live_arch = {
        "equity": (acct or {}).get("equity"),
        "initial_cash": (acct or {}).get("initial_cash"),
        "return_pct": (acct or {}).get("return_pct") if acct else curve.get("latest_return_pct"),
        "max_drawdown_pct": curve.get("max_drawdown_pct"),
        "win_rate_pct": live_win["win_rate_pct"],
        "closed_trades": live_win["closed_trades"],
        "win_trades": live_win["win_trades"],
        "trade_count": len(live_execs),
        "pass_count": live_pass_cnt,
        "avg_pick_alpha_pct": hw_sum.get("avg_pick_alpha_pct"),
        "hallucinated_count": int(hw_sum.get("hallucinated_count") or 0),
    }

    # 全景战役统计
    camp_hist = list(camp_ov.get("history") or [])
    camp_rets = [float(c["return_pct"]) for c in camp_hist if c.get("return_pct") is not None]
    camp_mdds = [float(c["max_drawdown_pct"]) for c in camp_hist if c.get("max_drawdown_pct") is not None]
    camp_wins = sum(1 for r in camp_rets if r > 0)
    camp_arch = {
        "total_campaigns": int((camp_ov.get("stats") or {}).get("total_campaigns") or 0),
        "finished_count": len(camp_hist),
        "active_count": int((camp_ov.get("stats") or {}).get("active_count") or 0),
        "avg_return_pct": round(sum(camp_rets) / len(camp_rets), 2) if camp_rets else None,
        "best_return_pct": round(max(camp_rets), 2) if camp_rets else None,
        "worst_return_pct": round(min(camp_rets), 2) if camp_rets else None,
        "win_rate_pct": round(camp_wins / len(camp_rets) * 100.0, 1) if camp_rets else None,
        "avg_max_drawdown_pct": round(sum(camp_mdds) / len(camp_mdds), 2) if camp_mdds else None,
        "total_trades": sum(int(c.get("trade_count") or 0) for c in camp_hist),
        "total_passes": sum(int(c.get("pass_count") or 0) for c in camp_hist),
        "total_violations": sum(int(c.get("violation_count") or 0) for c in camp_hist),
    }

    # 道场双盲快测统计
    dojos = list(camp_ov.get("dojo_history") or [])
    revealed_dojos = [d for d in dojos if d.get("revealed")]
    dojo_scores = [float(d["score"]) for d in revealed_dojos if d.get("score") is not None]
    dojo_rets = [float(d["return_pct"]) for d in revealed_dojos if d.get("return_pct") is not None]
    high_grades = sum(1 for d in revealed_dojos if str(d.get("grade") or "").upper() in ("S", "A"))
    dojo_wins = sum(1 for r in dojo_rets if r > 0)
    dojo_arch = {
        "total_count": len(dojos),
        "revealed_count": len(revealed_dojos),
        "avg_score": round(sum(dojo_scores) / len(dojo_scores), 1) if dojo_scores else None,
        "high_grade_count": high_grades,
        "high_grade_rate_pct": round(high_grades / len(revealed_dojos) * 100.0, 1) if revealed_dojos else None,
        "win_rate_pct": round(dojo_wins / len(dojo_rets) * 100.0, 1) if dojo_rets else None,
        "avg_return_pct": round(sum(dojo_rets) / len(dojo_rets), 2) if dojo_rets else None,
    }

    strength_adapter = load_sibling_module(__file__, __package__ or "", "agent_arena", "pet_strength_adapter")
    pet_profile = strength_adapter.build_pet_strength_profile(
        ctx, store, seat, account=acct, hw_summary=hw_sum, camp_overview=camp_ov,
        discipline_summary=disc_sum, live_curve=curve, sim_base_dir=sim_dir,
    )
    return {
        "curve": curve,
        "archive": {
            "live": live_arch,
            "campaign": camp_arch,
            "dojo": dojo_arch,
            "overall": {
                "discipline_1r_rate_pct": disc_sum.get("discipline_1r_rate_pct"),
                "total_planned_trades": disc_sum.get("total_planned_trades"),
                "breach_count": disc_sum.get("breach_count"),
                "total_equity_diff": disc_sum.get("total_equity_diff"),
                "total_decisions": len(live_decs) + camp_arch["total_trades"] + camp_arch["total_passes"] + dojo_arch["total_count"],
            },
        },
        "discipline": disc_audit,
        "style_meta": _ss.get_style_meta(seat.get("style_profile")),
        "sentinel": _ss.build_sentinel_status(store, seat, events=all_events, wake_inbox=inbox),
        "pet_profile": pet_profile,
    }
