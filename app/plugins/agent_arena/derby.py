# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/derby.py · S3 首期多宠「赛博斗蛐蛐」净值赛马跑道、同题擂台与风控契约分野（零 import tools.*）。"""
from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")
_CAMP = load_sibling_module(__file__, __package__ or "", "agent_arena", "campaigns")
_DISC = load_sibling_module(__file__, __package__ or "", "agent_arena", "discipline")
_PERF = load_sibling_module(__file__, __package__ or "", "agent_arena", "performance")
_STYLE = load_sibling_module(__file__, __package__ or "", "agent_arena", "sentinel_style")
_SPEC = load_sibling_module(__file__, __package__ or "", "agent_arena", "spectate")
_CF = load_sibling_module(__file__, __package__ or "", "agent_arena", "crossfire")
_COMP = load_sibling_module(__file__, __package__ or "", "agent_arena", "companion")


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
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if (len(d8) == 8 and d8.isdigit()) else str(d8 or "")


def _extract_risk_contract(seat: dict[str, Any], soul: dict[str, Any] | None) -> dict[str, Any]:
    style_meta = _STYLE.get_style_meta(seat.get("style_profile"))
    rc = (soul or {}).get("risk_contract") if isinstance((soul or {}).get("risk_contract"), dict) else {}
    single = _sf(rc.get("max_single_position_pct")) or _sf(rc.get("max_single_pct")) or _sf(style_meta.get("max_single_position_pct")) or 30.0
    total = _sf(rc.get("max_total_position_pct")) or _sf(rc.get("max_total_pct")) or _sf(style_meta.get("max_total_position_pct")) or 85.0
    r1 = _sf(rc.get("max_stop_loss_1r_pct")) or _sf(rc.get("max_1r_pct")) or _sf(style_meta.get("max_stop_loss_1r_pct")) or 8.0
    declared = bool(rc and any(rc.get(k) is not None for k in (
        "max_single_position_pct", "max_total_position_pct", "max_stop_loss_1r_pct", "max_1r_equity_pct",
        "max_single_pct", "max_total_pct", "max_1r_pct",
    )))
    return {
        "declared": declared,
        "source_label": "自报契约" if declared else "流派初设",
        "style_label": str(style_meta.get("label") or "全能均衡"),
        "max_single_pct": round(single, 1),
        "max_total_pct": round(total, 1),
        "max_1r_pct": round(r1, 1),
        "note": str(rc.get("note") or ""),
    }


def _build_diversity_audit(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if len(rows) < 2:
        return {
            "status": "single",
            "tone": "dim",
            "homogenized": False,
            "summary": "当前仅 1 个参赛席位；再招募 1 只不同性格或不同仓位契约的外部 AI 助手，即可形成多流派对照与同票交火碰撞。",
        }
    sigs = {(r["risk_contract"]["style_label"], r["risk_contract"]["max_single_pct"], r["risk_contract"]["max_1r_pct"]) for r in rows}
    pos_sets = [{p.get("ts_code") for p in (r.get("positions") or []) if p.get("ts_code")} for r in rows]
    non_empty = [s for s in pos_sets if s]
    overlap_pct = 0.0
    if len(non_empty) >= 2:
        union_all = set().union(*non_empty)
        inter_all = set(non_empty[0]).intersection(*non_empty[1:])
        overlap_pct = round(len(inter_all) / len(union_all) * 100.0, 1) if union_all else 0.0

    singles = sorted((r["risk_contract"]["max_single_pct"], r["name"]) for r in rows)
    if len(sigs) == 1:
        return {
            "status": "homogenized",
            "tone": "warn",
            "homogenized": True,
            "overlap_pct": overlap_pct,
            "summary": f"反同质化提醒：{len(rows)} 只宠物当前的流派标签与仓位风控上限完全一致（单票≤{singles[0][0]:.0f}%），建议通过轻投喂或引导自报差异化 risk_contract 拉开进攻/防守错位。",
        }
    return {
        "status": "diverse",
        "tone": "up",
        "homogenized": False,
        "overlap_pct": overlap_pct,
        "summary": (
            f"风格错位清晰：进攻端「{singles[-1][1]}」（单票≤{singles[-1][0]:.0f}%）vs "
            f"稳健端「{singles[0][1]}」（单票≤{singles[0][0]:.0f}%）"
            + (f" · 当前持仓重合度 {overlap_pct:.0f}%" if non_empty else " · 各自独立选股演化中")
        ),
    }


def _align_multi_track(
    ctx: Any,
    series_by_seat: list[dict[str, Any]],
) -> dict[str, Any]:
    """将多席位 [(date_d8, label, ret_pct, equity), ...] 对齐到统一时间轴并叠加双基准幽灵兔子。"""
    all_dates: list[str] = sorted({
        pt["date"]
        for s in series_by_seat
        for pt in (s.get("points") or [])
        if pt.get("date")
    })
    if not all_dates:
        return {"available": False, "dates": [], "labels": [], "sh_returns": [], "alla_returns": [], "series": []}
    if len(all_dates) == 1:
        d0 = all_dates[0]
        labels = ["起点", _fmt_d8(d0)]
        date_axis = [d0, d0]
        single_day = True
    else:
        date_axis = all_dates
        labels = [_fmt_d8(d) for d in all_dates]
        single_day = False

    sh_raw = _PERF._load_benchmark_series(ctx, "000001.SH")
    alla_raw = _PERF._load_benchmark_series(ctx, "880008.SH")
    sh_pts, sh_last = _PERF._bench_ret_for_dates(sh_raw, date_axis)
    alla_pts, alla_last = _PERF._bench_ret_for_dates(alla_raw, date_axis)

    out_series: list[dict[str, Any]] = []
    for idx, s in enumerate(series_by_seat):
        pts = s.get("points") or []
        by_d = {p["date"]: p for p in pts if p.get("date")}
        if not by_d:
            continue
        first_d = min(by_d.keys())
        aligned_ret: list[float | None] = []
        aligned_eq: list[float | None] = []
        if single_day:
            last_p = pts[-1]
            aligned_ret = [0.0, float(last_p["ret_pct"])]
            aligned_eq = [s.get("initial_cash"), last_p.get("equity")]
        else:
            cur_ret = 0.0
            cur_eq = s.get("initial_cash")
            for d8 in date_axis:
                if d8 < first_d:
                    aligned_ret.append(0.0)
                    aligned_eq.append(cur_eq)
                elif d8 in by_d:
                    cur_ret = float(by_d[d8]["ret_pct"])
                    cur_eq = by_d[d8].get("equity")
                    aligned_ret.append(cur_ret)
                    aligned_eq.append(cur_eq)
                else:
                    aligned_ret.append(cur_ret)
                    aligned_eq.append(cur_eq)
        out_series.append({
            "slot_idx": idx,
            "agent_id": s["agent_id"],
            "name": s["name"],
            "theme_color": s.get("theme_color") or "",
            "theme_color_var": s.get("theme_color_var") or "", "chibi_skin": s.get("chibi_skin") or "",
            "avatar": s.get("avatar"),
            "returns": aligned_ret,
            "equities": aligned_eq,
            "latest_return_pct": aligned_ret[-1] if aligned_ret else None,
        })

    return {
        "available": bool(out_series),
        "dates": date_axis,
        "labels": labels,
        "sh_returns": sh_pts,
        "alla_returns": alla_pts,
        "sh_latest_pct": sh_last,
        "alla_latest_pct": alla_last,
        "series": out_series,
    }


def _extract_campaign_points(sim_dir: Path, uid: str, rec: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    st = _STORE.read_json_safe(sim_dir / "universes" / uid / "state.json", None) or {}
    rm = ((st.get("meta") or {}).get("replay") or {}) if isinstance(st.get("meta"), dict) else {}
    fs = rec.get("final_summary") if isinstance(rec.get("final_summary"), dict) else {}
    init_cash = _sf(st.get("initial_cash")) or _sf(rec.get("initial_cash")) or 500000.0
    start_d8 = _d8(rec.get("start_date") or rm.get("start_date") or st.get("trade_date"))

    by_d: dict[str, float] = {}
    for pt in (st.get("equity_curve") or []):
        if isinstance(pt, dict) and _d8(pt.get("date") or pt.get("trade_date")) and (_sf(pt.get("equity")) or 0) > 0:
            by_d[_d8(pt.get("date") or pt.get("trade_date"))] = float(_sf(pt.get("equity")) or init_cash)
    for dh in (rm.get("day_history") or []):
        if isinstance(dh, dict) and _d8(dh.get("trade_date")) and (_sf(dh.get("end_equity")) or 0) > 0:
            by_d[_d8(dh.get("trade_date"))] = float(_sf(dh.get("end_equity")) or init_cash)

    positions: list[dict[str, Any]] = []
    pos_mv = 0.0
    for code, pos in (st.get("positions") or {}).items():
        if not isinstance(pos, dict) or (qty := int(pos.get("qty") or 0)) <= 0:
            continue
        cost = _sf(pos.get("avg_cost")) or 0.0
        lp = _sf(pos.get("last_price")) or cost
        mv = round(qty * lp, 2)
        pos_mv += mv
        positions.append({
            "ts_code": str(code), "name": str(pos.get("name") or code), "qty": qty,
            "avg_cost": round(cost, 3), "last_price": round(lp, 3),
            "pnl_pct": round((lp / cost - 1.0) * 100.0, 2) if cost > 0 else 0.0,
            "stop_loss_1r": _sf(pos.get("stop_loss_1r")),
        })

    cur_eq = _sf(fs.get("final_equity"))
    if cur_eq is None and st:
        cur_eq = round((_sf(st.get("cash")) or 0.0) + pos_mv, 2)
    if cur_eq is None:
        cur_eq = _sf(rec.get("equity")) or init_cash

    cur_d8 = _d8(fs.get("end_date") or st.get("trade_date") or rec.get("trade_date") or start_d8)
    if cur_d8 and cur_eq > 0:
        by_d[cur_d8] = round(cur_eq, 2)
    if start_d8 and start_d8 not in by_d:
        by_d[start_d8] = round(init_cash, 2)

    pts = [
        {"date": d8, "label": _fmt_d8(d8), "equity": eq, "ret_pct": round((eq / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0}
        for d8, eq in sorted(by_d.items())
    ]
    execs = _STORE.read_jsonl_safe(sim_dir / "universes" / uid / "executions.jsonl")
    win = _PERF._compute_closed_win_stats(execs)
    mdd = _sf(fs.get("max_drawdown_pct"))
    if mdd is None:
        mdd = _PERF._calc_max_drawdown([p["equity"] for p in pts])
    ret_pct = _sf(fs.get("return_pct"))
    if ret_pct is None and init_cash > 0:
        ret_pct = round((cur_eq / init_cash - 1.0) * 100.0, 2)

    meta = {
        "replay_uid": uid,
        "title": str(rec.get("name") or st.get("name") or "全景模拟战役"),
        "status": str(rec.get("status") or "ACTIVE").upper(),
        "blind_mode": bool(rec.get("blind_mode")),
        "blind_spec": rec.get("blind_spec") if isinstance(rec.get("blind_spec"), dict) else None,
        "start_date": start_d8,
        "end_date": cur_d8,
        "day_index": int(rm.get("day_index") or rec.get("day_index") or 1),
        "campaign_days": int(rm.get("campaign_days") or rec.get("campaign_days") or 5),
        "sim_time": str(st.get("sim_time") or rec.get("sim_time") or "15:00")[:5],
        "initial_cash": round(init_cash, 2),
        "equity": round(cur_eq, 2),
        "return_pct": ret_pct,
        "max_drawdown_pct": mdd,
        "trade_count": int(fs.get("trade_count") if fs.get("trade_count") is not None else len(execs)),
        "win_rate_pct": _sf(fs.get("win_rate")) if fs.get("win_rate") is not None else win["win_rate_pct"],
    }
    return pts, meta, positions


def build_derby_brief(
    ctx: Any,
    store: Any,
    seats: list[dict[str, Any]],
    *,
    sim_base_dir: Path | None = None,
    stock_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """供 /state 页签徽章轻量读取的多宠概览（席位数、活跃战役席位数、实盘交火数）。"""
    if not seats:
        return {"seat_count": 0, "active_replay_seats": 0, "crossfire_count": 0, "total_campaigns": 0}
    names = stock_names if isinstance(stock_names, dict) else _ALPHA.load_stock_names(ctx)
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()
    active_replays = 0
    total_campaigns = 0
    bundles: list[dict[str, Any]] = []
    for s in seats:
        aid = str(s["agent_id"])
        cdoc = store.load_replay_campaigns(aid).get("campaigns") or {}
        all_uids = set(cdoc.keys()) | {str(u) for u in (s.get("replay_uids") or []) if u}
        total_campaigns += len(all_uids)
        act_uid = str(s.get("active_replay_uid") or "").strip()
        if act_uid:
            if str((cdoc.get(act_uid) or {}).get("status") or "ACTIVE").upper() == "ACTIVE":
                active_replays += 1
        acct = _ALPHA.read_sim_account(s["sim_uid"], sim_base_dir=sim_dir)
        evs = [e for e in store.read_events(aid, limit=120) if str(e.get("mode") or "live_paper") == "live_paper"]
        bundles.append({
            "agent_id": aid, "name": str(s.get("name") or aid),
            "events": evs, "positions": (acct or {}).get("positions") or [],
            "wake_rules": store.load_wake_rules(aid), "blind_spec": None,
        })
    cf = _CF.detect_crossfire_alerts(ctx, bundles, scope="live", stock_names=names)
    return {
        "seat_count": len(seats),
        "active_replay_seats": active_replays,
        "crossfire_count": int(cf["summary"]["total"]),
        "total_campaigns": total_campaigns,
    }


def build_derby_dashboard(
    ctx: Any,
    store: Any,
    *,
    scope: str = "live",
    window_key: str = "",
    sim_base_dir: Path | None = None,
    stock_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """构建 S3 多宠净值赛马跑道、同题战役排行榜、风控契约分野与同票交火警报全量载荷。"""
    eff_scope = "campaign" if str(scope or "").strip().lower() == "campaign" else "live"
    seats = store.list_seats()
    names = stock_names if isinstance(stock_names, dict) else _ALPHA.load_stock_names(ctx)
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()

    # 扫描全席位历史/活跃战役，聚合「同起始交易日」可比窗口
    campaigns_by_win: dict[str, dict[str, tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]]] = {}
    win_titles: dict[str, str] = {}
    active_replay_by_seat: dict[str, dict[str, Any]] = {}
    career_by_seat: dict[str, dict[str, Any]] = {}

    for s in seats:
        aid = str(s["agent_id"])
        cdoc = (store.load_replay_campaigns(aid).get("campaigns") or {})
        act_uid = str(s.get("active_replay_uid") or "").strip()
        all_uids = list(dict.fromkeys(list(cdoc.keys()) + [str(u) for u in (s.get("replay_uids") or []) if u]))
        fin_rets: list[float] = []
        act_cnt = 0
        fin_cnt = 0
        for uid in all_uids:
            rec = cdoc.get(uid) or {"replay_uid": uid}
            pts, meta, pos = _extract_campaign_points(sim_dir, uid, rec)
            if meta["status"] == "ACTIVE":
                act_cnt += 1
            else:
                fin_cnt += 1
                if meta.get("return_pct") is not None:
                    fin_rets.append(float(meta["return_pct"]))
            if uid == act_uid and meta["status"] == "ACTIVE":
                active_replay_by_seat[aid] = meta
            wkey = meta["start_date"]
            if not wkey:
                continue
            win_titles.setdefault(wkey, meta["title"])
            prev = campaigns_by_win.setdefault(wkey, {}).get(aid)
            if prev is None or (meta["status"] == "ACTIVE" and prev[1]["status"] != "ACTIVE") or uid == all_uids[-1]:
                campaigns_by_win[wkey][aid] = (pts, meta, pos)
        career_by_seat[aid] = {
            "total_count": len(all_uids),
            "finished_count": fin_cnt,
            "active_count": act_cnt,
            "avg_return_pct": round(sum(fin_rets) / len(fin_rets), 2) if fin_rets else None,
            "best_return_pct": round(max(fin_rets), 2) if fin_rets else None,
            "dojo_count": len(s.get("dojo_uids") or []),
        }

    campaign_windows = sorted(
        [
            {
                "window_key": wk,
                "start_date": _fmt_d8(wk),
                "title": win_titles.get(wk) or "历史全景战役",
                "seat_count": len(m),
                "active_count": sum(1 for _, meta, _ in m.values() if meta["status"] == "ACTIVE"),
                "label": f"{_fmt_d8(wk)} 起 · {win_titles.get(wk) or '全景战役'}（{len(m)}宠参赛）",
            }
            for wk, m in campaigns_by_win.items()
        ],
        key=lambda w: (w["active_count"] > 0, w["seat_count"], w["window_key"]),
        reverse=True,
    )

    sel_win = _d8(window_key)
    if eff_scope == "campaign" and (not sel_win or sel_win not in campaigns_by_win):
        sel_win = campaign_windows[0]["window_key"] if campaign_windows else ""

    leaderboard: list[dict[str, Any]] = []
    track_inputs: list[dict[str, Any]] = []
    cf_bundles: list[dict[str, Any]] = []
    ref_end_d8 = ""

    for idx, s in enumerate(seats):
        aid, aname = str(s["agent_id"]), str(s.get("name") or s["agent_id"])
        soul = store.load_soul_capsule(aid)
        rc = _extract_risk_contract(s, soul)
        all_evs = store.read_events(aid, limit=0)
        disc_sum = _DISC.build_discipline_audit(ctx, store, s, sim_base_dir=sim_dir, stock_names=names, events=all_evs)["summary"]
        mood = _ALPHA.derive_pet_mood(s, soul, None, None)
        act_rep = active_replay_by_seat.get(aid)

        if eff_scope == "live":
            acct = _ALPHA.read_sim_account(s["sim_uid"], sim_base_dir=sim_dir)
            curve = _PERF.build_live_equity_curve(ctx, s, acct, sim_base_dir=sim_dir)
            live_execs = _STORE.read_jsonl_safe(sim_dir / "universes" / str(s["sim_uid"]) / "executions.jsonl")
            win_st = _PERF._compute_closed_win_stats(live_execs)
            pts = [
                {"date": p["date"], "label": p["label"], "ret_pct": p["pet_ret_pct"], "equity": p["equity"]}
                for p in (curve.get("points") or [])
                if p.get("pet_ret_pct") is not None
            ]
            ret_pct = (acct or {}).get("return_pct") if acct else curve.get("latest_return_pct")
            track_inputs.append({"agent_id": aid, "name": aname, "theme_color": s.get("theme_color"), "theme_color_var": s.get("theme_color_var"), "chibi_skin": s.get("chibi_skin"), "avatar": s.get("avatar"), "initial_cash": (acct or {}).get("initial_cash") or 500000.0, "points": pts})
            cf_bundles.append({
                "agent_id": aid, "name": aname,
                "events": [e for e in all_evs[-360:] if str(e.get("mode") or "live_paper") == "live_paper"],
                "positions": (acct or {}).get("positions") or [],
                "wake_rules": store.load_wake_rules(aid), "blind_spec": None,
            })
            leaderboard.append({
                "slot_idx": idx, "agent_id": aid, "name": aname, "status": s.get("status"),
                "theme_color": s.get("theme_color"), "theme_color_label": s.get("theme_color_label"),
                "theme_color_var": s.get("theme_color_var"), "chibi_skin": s.get("chibi_skin") or "", "avatar": s.get("avatar"),
                "mood_emoji": mood.get("emoji") or "🐾", "participating": bool(acct or pts),
                "equity": (acct or {}).get("equity"), "return_pct": ret_pct,
                "max_drawdown_pct": curve.get("max_drawdown_pct"),
                "win_rate_pct": win_st["win_rate_pct"], "trade_count": len(live_execs),
                "position_count": len((acct or {}).get("positions") or []),
                "positions": (acct or {}).get("positions") or [],
                "discipline_1r_rate_pct": disc_sum.get("discipline_1r_rate_pct"),
                "risk_contract": rc, "active_replay": act_rep, "campaign_meta": None, "career": career_by_seat.get(aid),
            })
        else:
            entry = (campaigns_by_win.get(sel_win) or {}).get(aid) if sel_win else None
            if entry is not None:
                pts, cmeta, cpos = entry
                ref_end_d8 = max(ref_end_d8, cmeta.get("end_date") or "")
                track_inputs.append({"agent_id": aid, "name": aname, "theme_color": s.get("theme_color"), "theme_color_var": s.get("theme_color_var"), "chibi_skin": s.get("chibi_skin"), "avatar": s.get("avatar"), "initial_cash": cmeta["initial_cash"], "points": pts})
                camp_evs = [e for e in all_evs if str(e.get("mode") or "") == "replay_campaign" and str(e.get("sim_uid") or "") == cmeta["replay_uid"]]
                cf_bundles.append({
                    "agent_id": aid, "name": aname, "events": camp_evs,
                    "positions": cpos, "wake_rules": [], "blind_spec": cmeta.get("blind_spec"),
                })
                leaderboard.append({
                    "slot_idx": idx, "agent_id": aid, "name": aname, "status": s.get("status"),
                    "theme_color": s.get("theme_color"), "theme_color_label": s.get("theme_color_label"),
                    "theme_color_var": s.get("theme_color_var"), "chibi_skin": s.get("chibi_skin") or "", "avatar": s.get("avatar"),
                    "mood_emoji": mood.get("emoji") or "🐾", "participating": True,
                    "equity": cmeta["equity"], "return_pct": cmeta["return_pct"],
                    "max_drawdown_pct": cmeta["max_drawdown_pct"],
                    "win_rate_pct": cmeta["win_rate_pct"], "trade_count": cmeta["trade_count"],
                    "position_count": len(cpos), "positions": cpos,
                    "discipline_1r_rate_pct": disc_sum.get("discipline_1r_rate_pct"),
                    "risk_contract": rc, "active_replay": act_rep, "campaign_meta": cmeta, "career": career_by_seat.get(aid),
                })
            else:
                leaderboard.append({
                    "slot_idx": idx, "agent_id": aid, "name": aname, "status": s.get("status"),
                    "theme_color": s.get("theme_color"), "theme_color_label": s.get("theme_color_label"),
                    "theme_color_var": s.get("theme_color_var"), "chibi_skin": s.get("chibi_skin") or "", "avatar": s.get("avatar"),
                    "mood_emoji": mood.get("emoji") or "🐾", "participating": False,
                    "equity": None, "return_pct": None, "max_drawdown_pct": None,
                    "win_rate_pct": None, "trade_count": 0, "position_count": 0, "positions": [],
                    "discipline_1r_rate_pct": disc_sum.get("discipline_1r_rate_pct"),
                    "risk_contract": rc, "active_replay": act_rep, "campaign_meta": None, "career": career_by_seat.get(aid),
                })

    track = _align_multi_track(ctx, track_inputs)
    sh_latest = track.get("sh_latest_pct")
    leaderboard.sort(
        key=lambda r: (1 if r.get("return_pct") is not None else 0, float(r.get("return_pct") or -9999.0)),
        reverse=True,
    )
    for rank_idx, row in enumerate(leaderboard, start=1):
        row["rank"] = rank_idx
        row["excess_vs_sh_pct"] = (
            round(float(row["return_pct"]) - float(sh_latest), 2)
            if (row.get("return_pct") is not None and sh_latest is not None) else None
        )

    crossfire = _CF.detect_crossfire_alerts(
        ctx, cf_bundles, scope=eff_scope, stock_names=names, ref_end_date=ref_end_d8,
    )
    diversity = _build_diversity_audit(leaderboard)

    return {
        "scope": eff_scope,
        "seat_count": len(seats),
        "selected_window": sel_win,
        "campaign_windows": campaign_windows,
        "track": track,
        "leaderboard": leaderboard,
        "diversity": diversity,
        "crossfire": crossfire,
    }


def build_batch_campaign_prompts(
    store: Any,
    params: dict[str, Any],
    *,
    mcp_port: int = 8819,
) -> dict[str, Any]:
    """为多只席位一键签发同题全景战役开考提示词（各自独立沙箱宇宙，同起始日同资金公平赛马）。"""
    preset_id = str(params.get("preset_id") or "").strip()
    start_date = str(params.get("start_date") or "").strip()
    if not preset_id and not start_date:
        raise ValueError("请选择预设战役或指定历史起始交易日")

    all_seats = store.list_seats()
    if not all_seats:
        raise ValueError("当前尚未招募任何席位，请先招募席位")

    req_ids = [str(x).strip().lower() for x in (params.get("agent_ids") or []) if str(x).strip()]
    if req_ids:
        target_seats = [s for s in all_seats if s["agent_id"] in req_ids]
    else:
        target_seats = [s for s in all_seats if str(s.get("status") or "") != "PAUSED"] or all_seats
    if not target_seats:
        raise ValueError("未找到匹配的参赛席位")

    raw_days = int(params.get("campaign_days") if params.get("campaign_days") is not None else 5)
    if raw_days < 2:
        raise ValueError("A 股实行 T+1 交割制度，全景模拟战役最少为 2 个交易日（推荐 5 日）")
    campaign_days = max(2, min(30, raw_days))
    initial_cash = float(params.get("initial_cash") or 500000.0)
    blind_mode = bool(params.get("blind_mode", False))
    title = str(params.get("title") or "").strip()
    notify_inbox = bool(params.get("notify_inbox", False))
    auto_wake = bool(params.get("auto_wake", True))
    default_title = title or ("全景模拟战役" if len(target_seats) == 1 else "多宠同题战役")
    cohort_prefix = "coh" if len(target_seats) >= 2 else "solo"
    cohort_id = f"{cohort_prefix}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"

    items: list[dict[str, Any]] = []
    for s in target_seats:
        aid = str(s["agent_id"])
        tk = _SPEC.create_launch_ticket(store, s, {
            "preset_id": preset_id, "start_date": start_date, "campaign_days": campaign_days,
            "initial_cash": initial_cash, "blind_mode": blind_mode, "title": default_title,
            "cohort_id": cohort_id,
        })
        prompt = _CAMP.render_campaign_exam_prompt(
            s,
            preset_id=preset_id,
            start_date=start_date,
            campaign_days=campaign_days,
            initial_cash=initial_cash,
            blind_mode=blind_mode,
            title=default_title,
            mcp_port=mcp_port,
        )
        if notify_inbox:
            mode_cn = "盲测" if blind_mode else "明牌"
            store.dispatch_campaign_notice(
                aid,
                f"全景模拟战役开考：{default_title}（{mode_cn}，{campaign_days}日，共{len(target_seats)}宠）",
                prompt,
            )
        wake_info = (
            _COMP.enqueue_campaign_wake(store, s, exam_prompt=prompt, title=default_title, blind_mode=blind_mode, campaign_days=campaign_days)
            if auto_wake else {"auto_wake": False, "wake_status": "MANUAL_COPY", "wake_label": "📋 手动复制开考指令", "req_id": ""}
        )
        items.append({
            "agent_id": aid,
            "name": str(s.get("name") or aid),
            "status": str(s.get("status") or ""),
            "chibi_skin": str(s.get("chibi_skin") or ""),
            "theme_color": str(s.get("theme_color") or ""),
            "ticket_id": tk["ticket_id"],
            "cursor_seq": tk["cursor_seq"],
            "notified_inbox": notify_inbox,
            "needs_manual_copy": not bool(wake_info.get("auto_wake")),
            "exam_prompt": prompt,
            **wake_info,
        })

    return {
        "count": len(items),
        "auto_woken_count": sum(1 for x in items if x.get("auto_wake")),
        "blind_mode": blind_mode,
        "campaign_days": campaign_days,
        "title": title or preset_id or start_date,
        "items": items,
    }
