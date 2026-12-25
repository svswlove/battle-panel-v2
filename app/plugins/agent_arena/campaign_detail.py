# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/campaign_detail.py · 副本战役历史战报聚合、pet_strength 联动与零消耗本地回放路由。"""
from __future__ import annotations

import contextlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from app.core import paths as _paths
from app.shared.arena_qfq import qfq_price_on_date
from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")
_PS = load_sibling_module(__file__, __package__ or "", "agent_arena", "pet_strength")
_STRENGTH = load_sibling_module(__file__, __package__ or "", "agent_arena", "pet_strength_adapter")
_RDATA = load_sibling_module(__file__, __package__ or "", "agent_arena", "campaign_replay_data")
_DISC = load_sibling_module(__file__, __package__ or "", "agent_arena", "discipline")

EVENTS_SCAN_MAX_BYTES = 32 * 1024 * 1024  # 单次复盘事件日志扫描字节上限
EVENTS_SCAN_MAX_LINES = 200000             # 单次复盘事件日志扫描行数上限


def read_campaign_events(store: Any, agent_id: str, uid: str) -> tuple[list[dict[str, Any]], bool]:
    """流式逐行扫描事件日志，仅保留 mode=replay_campaign 且 sim_uid 命中的事件；超出上限则截断并返回 True。"""
    path = store.events_path(agent_id)
    out: list[dict[str, Any]] = []
    truncated = False
    if not path.is_file():
        return out, False
    budget = int(EVENTS_SCAN_MAX_BYTES)
    max_lines = int(EVENTS_SCAN_MAX_LINES)
    scanned = 0
    try:
        with open(path, "rb") as f:
            for raw in f:
                scanned += 1
                budget -= len(raw)
                if scanned > max_lines or budget < 0:
                    truncated = True
                    break
                line = raw.strip()
                if not line:
                    continue
                with contextlib.suppress(ValueError, UnicodeDecodeError):
                    obj = json.loads(line.decode("utf-8", errors="replace"))
                    if isinstance(obj, dict) and str(obj.get("mode") or "") == "replay_campaign" and str(obj.get("sim_uid") or "") == uid:
                        out.append(obj)
    except OSError:
        return out, truncated
    return out, truncated


def build_campaign_detail(
    ctx: Any,
    store: Any,
    seat: dict[str, Any],
    replay_uid: str,
    *,
    sim_base_dir: Path | None = None,
    stock_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """聚合单场历史/进行中全景战役的完整复盘战报与零消耗本地回放数据包。"""
    aid = str(seat["agent_id"])
    uid = str(replay_uid or "").strip()
    if not uid:
        raise ValueError("缺少 replay_uid")
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    names = stock_names if isinstance(stock_names, dict) else _ALPHA.load_stock_names(ctx)
    camp_doc = store.load_replay_campaigns(aid)
    campaigns_map = camp_doc.get("campaigns") if isinstance(camp_doc.get("campaigns"), dict) else {}
    owned_uids = set(campaigns_map.keys()) | {str(u) for u in (seat.get("replay_uids") or []) if u}
    if seat.get("active_replay_uid"):
        owned_uids.add(str(seat["active_replay_uid"]))
    if uid not in owned_uids:
        raise KeyError(f"席位 {aid} 下未找到战役记录: {uid}")

    rec = campaigns_map.get(uid) or {"replay_uid": uid}
    u_dir = sim_dir / "universes" / uid
    st = _STORE.read_json_safe(u_dir / "state.json", None) or {}
    rm = (st.get("meta") or {}).get("replay") if isinstance(st.get("meta"), dict) else {}
    rm = rm if isinstance(rm, dict) else {}
    fs = rec.get("final_summary") if isinstance(rec.get("final_summary"), dict) else {}
    execs = _STORE.read_jsonl_safe(u_dir / "executions.jsonl")
    decs = _STORE.read_jsonl_safe(u_dir / "decisions.jsonl")

    # 流式按 sim_uid 过滤该席位战役事件（带扫描上限，不再全量载入 events.jsonl）
    camp_evs, events_truncated = read_campaign_events(store, aid, uid)

    init_cash = _RDATA.sf(st.get("initial_cash")) or _RDATA.sf(rec.get("initial_cash")) or 500000.0
    final_eq = _RDATA.sf(fs.get("final_equity"))
    if final_eq is None and st:
        pos_mv = sum(int(p.get("qty") or 0) * (_RDATA.sf(p.get("last_price")) or _RDATA.sf(p.get("avg_cost")) or 0.0) for p in (st.get("positions") or {}).values() if isinstance(p, dict))
        final_eq = round((_RDATA.sf(st.get("cash")) or 0.0) + pos_mv, 2)
    if final_eq is None:
        final_eq = _RDATA.sf(rec.get("equity")) or init_cash
    ret_pct = _RDATA.sf(fs.get("return_pct"))
    if ret_pct is None and init_cash > 0:
        ret_pct = round((final_eq / init_cash - 1.0) * 100.0, 2)

    eq_pts, calc_mdd = _RDATA.build_equity_points(ctx, st, rec, init_cash)
    mdd = _RDATA.sf(fs.get("max_drawdown_pct"))
    if mdd is None:
        mdd = calc_mdd

    fifo = _RDATA.analyze_campaign_fifo(execs, decs, camp_evs)
    blind_spec = rec.get("blind_spec") if (rec.get("blind_mode") and isinstance(rec.get("blind_spec"), dict)) else None
    timeline, trades, counters = _RDATA.build_timeline_and_trades(
        fifo=fifo, decs=decs, camp_evs=camp_evs, eq_pts=eq_pts, blind_spec=blind_spec, stock_names=names,
    )

    code_trade_cnt: dict[str, int] = defaultdict(int)
    code_pnl: dict[str, float] = defaultdict(float)
    markers_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
    stops_by_code: dict[str, list[float]] = defaultdict(list)
    for row in timeline:
        c = str(row.get("ts_code") or "").upper()
        if not c:
            continue
        if row.get("is_trade"):
            code_trade_cnt[c] += 1
            if row.get("realized_pnl") is not None:
                code_pnl[c] += float(row["realized_pnl"])
            markers_by_code[c].append({
                "timeline_idx": row["idx"], "trade_date": row["trade_date"], "sim_time": row["sim_time"][:5],
                "side": row["side"], "price": row["price"], "qty": row["qty"],
                "realized_pnl": row.get("realized_pnl"), "realized_pnl_pct": row.get("realized_pnl_pct"),
                "stop_loss_1r": row.get("stop_loss_1r"), "thesis": row.get("thesis") or "",
            })
        elif row.get("category") in ("stop_loss", "cancel"):
            code_trade_cnt.setdefault(c, 0)
        if row.get("stop_loss_1r") and float(row["stop_loss_1r"]) > 0:
            val = round(float(row["stop_loss_1r"]), 3)
            if val not in stops_by_code[c]:
                stops_by_code[c].append(val)

    ordered_codes = sorted(code_trade_cnt.keys(), key=lambda c: (-code_trade_cnt[c], c))
    start_d8 = _RDATA.d8(rec.get("start_date") or rm.get("start_date") or (eq_pts[0]["date"] if eq_pts else ""))
    end_d8 = _RDATA.d8(fs.get("end_date") or st.get("trade_date") or rec.get("trade_date") or (eq_pts[-1]["date"] if eq_pts else start_d8))
    kline_by_code = _RDATA.load_campaign_kline_bars(ctx, ordered_codes, start_d8, end_d8)
    for c in ordered_codes:
        cbars = kline_by_code.get(c) or []
        if not cbars:
            continue
        adj_stops: list[float] = []
        for mk in markers_by_code[c]:
            md8 = _RDATA.d8(mk.get("trade_date"))
            if (mp := _RDATA.sf(mk.get("price"))) and mp > 0:
                mk["price"] = qfq_price_on_date(cbars, md8, mp, decimals=3) or mp
            if (msl := _RDATA.sf(mk.get("stop_loss_1r"))) and msl > 0:
                qsl = qfq_price_on_date(cbars, md8, msl, decimals=3) or msl
                mk["stop_loss_1r"] = qsl
                if qsl not in adj_stops:
                    adj_stops.append(qsl)
        if adj_stops:
            stops_by_code[c] = adj_stops

    stocks = [
        {
            "ts_code": c, "name": _RDATA.name_of(c, names), "trade_count": code_trade_cnt[c],
            "realized_pnl": round(code_pnl[c], 2), "markers": markers_by_code[c],
            "stop_levels": stops_by_code[c][:4], "has_kline": bool(kline_by_code.get(c)),
        }
        for c in ordered_codes
    ]

    status_raw = str(rec.get("status") or "FINISHED").upper()
    cid = str(rec.get("cohort_id") or "").strip().lower()
    is_squad = cid.startswith("coh_") or int(rec.get("peer_count") or 0) >= 2 or bool(rec.get("is_squad"))
    xp_awarded = int(fs["xp_awarded"]) if fs.get("xp_awarded") is not None else (
        0 if status_raw == "ACTIVE" else int(round(_PS.XP_DUNGEON_COMPLETION * (_PS.SQUAD_BONUS_MULTIPLIER if is_squad else 1.0)))
    )
    pass_cnt = int(fs.get("pass_count") if fs.get("pass_count") is not None else sum(1 for d in decs if str(d.get("action") or "").upper() == "PASS"))
    dec_viols = sum(1 for d in decs if any(f in _DISC._VIOLATION_FLAGS for f in (d.get("discipline_flags") or [])))
    viol_cnt = max(int(fs.get("violation_count") or 0), dec_viols, int(fifo.get("violation_buy_count") or 0), int(counters.get("force_override_events") or 0))
    days_done = max(1, int(fs.get("days_completed") or rm.get("day_index") or rec.get("day_index") or 1))
    camp_strength = _PS.compute_pet_strength({
        "return_pct": ret_pct, "recent_return_pct": ret_pct, "best_win_pct": fifo["best_win_pct"],
        "max_drawdown_pct": mdd, "stop_loss_1r_rate": fifo["discipline_1r_rate_pct"],
        "closed_trades": fifo["roundtrip_count"],
        "gross_profit": fifo["gross_profit"] if fifo["roundtrip_count"] > 0 else None,
        "gross_loss": fifo["gross_loss"] if fifo["roundtrip_count"] > 0 else None,
        "expectancy_r": fifo["expectancy_r"],
        "tilt_violations": viol_cnt + counters["breach_count"] + counters["cond_stop_cancelled"],
        "dungeon_completions": 1 if status_raw != "ACTIVE" else 0,
        "squad_appearances": 1 if is_squad else 0,
        "avg_ops_per_period": round((fifo["fill_count"] + pass_cnt) / days_done, 2),
    })
    career_prof = _STRENGTH.build_pet_strength_profile(ctx, store, seat, sim_base_dir=sim_dir)
    career_radar = (career_prof or {}).get("strength", {}).get("radar", {})
    dim_deltas = [
        {
            "key": d["key"], "label": d["label"], "campaign_score": d["score"],
            "career_score": career_radar.get(d["key"]),
            "delta": round(d["score"] - float(career_radar[d["key"]]), 1) if career_radar.get(d["key"]) is not None else None,
        }
        for d in camp_strength["dimensions"]
    ]

    has_exec, has_evs, has_eq = bool(fifo["fill_count"] > 0), bool(len(camp_evs) > 0), bool(len(eq_pts) >= 2)
    missing_parts: list[str] = []
    if not has_exec:
        missing_parts.append("逐笔成交明细")
    if not has_evs:
        missing_parts.append("事件与想法气泡日志")
    if not has_eq:
        missing_parts.append("盘中净值曲线")
    if not timeline:
        level, notice = "summary_only", "该局为早期历史记录，未落盘完整逐笔与事件轨迹，当前展示已有战报摘要。"
    elif missing_parts:
        level, notice = "partial", f"该局部分历史明细缺失（缺：{'、'.join(missing_parts)}），已自动基于现有记录展示可用图表与账本。"
    else:
        level, notice = "full", ""
    if events_truncated:
        if level == "full":
            level = "partial"
        notice = f"{notice} 事件日志超出扫描上限，仅统计已扫描部分。".strip()

    return {
        "ok": True,
        "agent_id": aid,
        "agent_name": str(seat.get("name") or aid),
        "replay_uid": uid,
        "summary": {
            "replay_uid": uid, "name": str(rec.get("name") or st.get("name") or "历史全景战役"),
            "blind_mode": bool(rec.get("blind_mode")), "status": status_raw,
            "status_label": "进行中" if status_raw == "ACTIVE" else ("已归档" if status_raw == "ARCHIVED" else "已结束"),
            "start_date": _RDATA.fmt_d8(start_d8), "end_date": _RDATA.fmt_d8(end_d8),
            "days_completed": days_done, "campaign_days": int(rec.get("campaign_days") or rm.get("campaign_days") or 5),
            "ended_at": str(rec.get("ended_at") or rec.get("updated_at") or st.get("updated_at") or ""),
            "initial_cash": round(init_cash, 2), "final_equity": round(final_eq, 2),
            "return_pct": ret_pct, "max_drawdown_pct": mdd,
            "win_rate_pct": fifo["win_rate_pct"] if fifo["win_rate_pct"] is not None else _RDATA.sf(fs.get("win_rate")),
            "profit_factor": fifo["profit_factor"], "profit_factor_capped": fifo["profit_factor_capped"],
            "gross_profit": fifo["gross_profit"], "gross_loss": fifo["gross_loss"],
            "best_win_pct": fifo["best_win_pct"], "worst_loss_pct": fifo["worst_loss_pct"], "expectancy_r": fifo["expectancy_r"],
            "fill_count": fifo["fill_count"], "buy_count": fifo["buy_count"], "sell_count": fifo["sell_count"],
            "roundtrip_count": fifo["roundtrip_count"], "win_trades": fifo["win_trades"], "loss_trades": fifo["loss_trades"],
            "pass_count": pass_cnt, "cancel_count": counters["cancel_count"], "violation_count": viol_cnt,
            "stop_loss_1r": {
                "planned_buys": fifo["buy_count"], "with_1r_count": fifo["with_1r_count"],
                "coverage_pct": fifo["coverage_1r_pct"], "discipline_1r_rate_pct": fifo["discipline_1r_rate_pct"],
                "cond_stop_added": counters["cond_stop_added"], "cond_stop_triggered": counters["cond_stop_triggered"],
                "cond_stop_cancelled": counters["cond_stop_cancelled"], "breach_count": counters["breach_count"],
            },
        },
        "pet_growth": {
            "xp_awarded": xp_awarded, "is_squad": is_squad,
            "current_xp_level": (career_prof or {}).get("xp_level"),
            "campaign_strength": camp_strength, "dimension_deltas": dim_deltas,
        },
        "equity_curve": eq_pts, "stocks": stocks, "kline_by_code": kline_by_code,
        "trades": trades, "timeline": timeline, "day_reports": list(rec.get("day_reports") or []),
        "data_completeness": {
            "level": level, "notice": notice, "missing_parts": missing_parts,
            "has_executions": has_exec, "has_events": has_evs, "has_equity_curve": has_eq,
            "has_thoughts": any(bool(r.get("thought")) for r in timeline),
            "event_count": len(camp_evs), "timeline_count": len(timeline),
            "events_truncated": events_truncated,
        },
    }


def register_campaign_detail_routes(router: APIRouter, ctx: Any, store: Any, *, sim_base_dir: Path | None = None) -> None:
    @router.get("/seats/{agent_id}/campaigns/{replay_uid}/detail")
    def get_campaign_detail(agent_id: str, replay_uid: str) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            return build_campaign_detail(ctx, store, seat, replay_uid, sim_base_dir=sim_base_dir, stock_names=_ALPHA.load_stock_names(ctx))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=str(exc)) from None
