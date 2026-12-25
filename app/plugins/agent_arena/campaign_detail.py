# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/campaign_detail.py · 副本战役历史战报聚合、pet_strength 联动与零消耗本地回放路由。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from app.core import paths as _paths
from app.shared.arena_qfq import qfq_price_on_date
from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_AV = load_sibling_module(__file__, __package__ or "", "agent_arena", "avatar_spec")
_PERF = load_sibling_module(__file__, __package__ or "", "agent_arena", "performance")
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
    uid_bytes = uid.encode("utf-8") if uid and uid.isascii() else b""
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
                if not line or (uid_bytes and uid_bytes not in line):
                    continue
                with contextlib.suppress(ValueError, UnicodeDecodeError):
                    obj = json.loads(line.decode("utf-8", errors="replace"))
                    if isinstance(obj, dict) and str(obj.get("mode") or "") == "replay_campaign" and str(obj.get("sim_uid") or "") == uid:
                        out.append(obj)
    except OSError:
        return out, truncated
    return out, truncated


def _status_label(status_raw: str) -> str:
    return "进行中" if status_raw == "ACTIVE" else ("已归档" if status_raw == "ARCHIVED" else "已结束")


def _parse_ts_sec(raw: Any, fallback_ts: Any = None) -> float | None:
    s = str(raw or "").strip()
    if s:
        with contextlib.suppress(ValueError):
            dt = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.timestamp() if dt.tzinfo else dt.replace(tzinfo=_STORE.TZ_SH).timestamp()
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y%m%d %H:%M:%S"):
            with contextlib.suppress(ValueError):
                return _dt.datetime.strptime(s[:19], fmt).replace(tzinfo=_STORE.TZ_SH).timestamp()
    fb = _RDATA.sf(fallback_ts)
    return float(fb) if (fb is not None and fb > 0) else None


def _extract_match_meta(
    u_dir: Path, rec: dict[str, Any], st_cached: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    cohort_id = str(rec.get("cohort_id") or "").strip()
    bs = rec.get("blind_spec") if isinstance(rec.get("blind_spec"), dict) else {}
    drs = rec.get("day_reports") if isinstance(rec.get("day_reports"), list) else []
    first_dr = _RDATA.d8(drs[0].get("trade_date")) if (drs and isinstance(drs[0], dict)) else ""
    start_d8 = _RDATA.d8(rec.get("start_date") or bs.get("start_date") or first_dr)
    raw_days = rec.get("campaign_days")
    has_blind = "blind_mode" in rec
    st = st_cached
    if (not start_d8 or raw_days is None or not has_blind) and st is None:
        st = _STORE.read_json_safe(u_dir / "state.json", None) or {}
    meta_d = (st or {}).get("meta") if isinstance((st or {}).get("meta"), dict) else {}
    rm = meta_d.get("replay") if isinstance(meta_d.get("replay"), dict) else {}
    if not start_d8:
        eq_raw = (st or {}).get("equity_curve") or []
        eq0 = _RDATA.d8(eq_raw[0].get("date") or eq_raw[0].get("trade_date")) if (eq_raw and isinstance(eq_raw[0], dict)) else ""
        start_d8 = _RDATA.d8(rm.get("start_date") or eq0)
    status_u = str(rec.get("status") or "FINISHED").upper()
    camp_days = int(raw_days or rm.get("campaign_days") or (len(drs) if (drs and status_u != "ACTIVE") else 0) or 5)
    blind_mode = bool(rec.get("blind_mode") if has_blind else (rm.get("blind_mode") or meta_d.get("blind_mode")))
    started_ts = _parse_ts_sec(
        rec.get("started_at") or rm.get("started_at") or rec.get("created_at")
        or rec.get("ended_at") or rec.get("updated_at") or (st or {}).get("updated_at"),
        rec.get("updated_ts"),
    )
    return {
        "cohort_id": cohort_id, "start_d8": start_d8, "campaign_days": camp_days,
        "blind_mode": blind_mode, "started_ts": started_ts,
    }, st


def _compact_sibling_curve(
    eq_pts: list[dict[str, Any]], start_d8: str, end_d8: str,
    init_cash: float, final_eq: float, ret_pct: float | None,
) -> list[dict[str, Any]]:
    pts = [
        {
            "date": p["date"], "time": p["time"], "sort_key": p["sort_key"], "label": p["label"],
            "equity": p["equity"], "return_pct": p["return_pct"],
            "drawdown_pct": p.get("drawdown_pct", 0.0),
            "sh_ret_pct": p.get("sh_ret_pct"), "alla_ret_pct": p.get("alla_ret_pct"),
        }
        for p in (eq_pts or [])
    ]
    if not pts and start_d8:
        ed = end_d8 or start_d8
        r_val = round(float(ret_pct), 2) if ret_pct is not None else (round((final_eq / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0)
        pts = [
            {"date": start_d8, "time": "08:30", "sort_key": f"{start_d8} 08:30:00", "label": f"{_RDATA.fmt_d8(start_d8)[5:]} 08:30".strip(), "equity": round(init_cash, 2), "return_pct": 0.0, "drawdown_pct": 0.0, "sh_ret_pct": None, "alla_ret_pct": None},
            {"date": ed, "time": "15:00", "sort_key": f"{ed} 15:00:00", "label": f"{_RDATA.fmt_d8(ed)[5:]} 15:00".strip(), "equity": round(final_eq, 2), "return_pct": r_val, "drawdown_pct": round(max(0.0, -r_val), 2), "sh_ret_pct": None, "alla_ret_pct": None},
        ]
    elif pts:
        sd = start_d8 or pts[0]["date"]
        if len(pts) == 1 or (pts[0]["time"] >= "15:00" and abs(float(pts[0].get("return_pct") or 0.0)) > 1e-6):
            pts.insert(0, {"date": sd, "time": "08:30", "sort_key": f"{sd} 08:30:00", "label": f"{_RDATA.fmt_d8(sd)[5:]} 08:30".strip(), "equity": round(init_cash, 2), "return_pct": 0.0, "drawdown_pct": 0.0, "sh_ret_pct": None, "alla_ret_pct": None})
    if len(pts) > 120:
        step = max(1, (len(pts) - 1) // 90)
        pts = [p for i, p in enumerate(pts) if i == 0 or i == len(pts) - 1 or p.get("time") == "15:00" or i % step == 0]
    return pts


def _build_peer_eq_fast(
    st: dict[str, Any], rec: dict[str, Any], init_cash: float,
    sh_series: Any, alla_series: Any,
) -> tuple[list[dict[str, Any]], float | None]:
    raw_eq = [p for p in (st.get("equity_curve") or []) if isinstance(p, dict) and (_RDATA.sf(p.get("equity")) or 0) > 0]
    pts_base: list[dict[str, Any]] = []
    if raw_eq:
        for p in raw_eq:
            td, tm = _RDATA.d8(p.get("date") or p.get("trade_date")), _RDATA.hms(p.get("time") or "09:30:00")
            pts_base.append({"date": td, "time": tm[:5], "sort_key": f"{td} {tm}", "label": f"{_RDATA.fmt_d8(td)[5:]} {tm[:5]}".strip(), "equity": round(float(_RDATA.sf(p.get("equity")) or init_cash), 2)})
    else:
        for r in (rec.get("day_reports") or []):
            if isinstance(r, dict) and _RDATA.d8(r.get("trade_date")) and (_RDATA.sf(r.get("equity")) or 0) > 0:
                td = _RDATA.d8(r.get("trade_date"))
                pts_base.append({"date": td, "time": "15:00", "sort_key": f"{td} 15:00:00", "label": f"{_RDATA.fmt_d8(td)[5:]} 15:00", "equity": round(float(_RDATA.sf(r.get("equity")) or init_cash), 2)})
    pts_base.sort(key=lambda x: x["sort_key"])
    if not pts_base:
        return [], None
    dates_list = [p["date"] for p in pts_base]
    sh_pts, _ = _PERF._bench_ret_for_dates(sh_series, dates_list)
    alla_pts, _ = _PERF._bench_ret_for_dates(alla_series, dates_list)
    peak, max_dd, out = pts_base[0]["equity"], 0.0, []
    for i, p in enumerate(pts_base):
        eq = p["equity"]
        peak = max(peak, eq)
        dd = round((peak - eq) / peak * 100.0, 2) if peak > 0 else 0.0
        max_dd = max(max_dd, dd)
        out.append({
            **p, "return_pct": round((eq / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0,
            "drawdown_pct": dd, "sh_ret_pct": sh_pts[i] if i < len(sh_pts) else None, "alla_ret_pct": alla_pts[i] if i < len(alla_pts) else None,
        })
    return out, round(max_dd, 2)


def _count_pass_events(fs: dict[str, Any], decs: list[dict[str, Any]], evs: list[dict[str, Any]]) -> int:
    if fs.get("pass_count") is not None:
        return int(fs["pass_count"])
    dec_p = sum(1 for d in decs if str(d.get("action") or "").upper() == "PASS")
    return dec_p or sum(1 for e in evs if str(e.get("event_type") or "").upper() == "ORDER_PASS")


def _seat_visual_fields(seat_obj: dict[str, Any], slot_idx: int) -> dict[str, Any]:
    vis = _AV.resolve_seat_visuals(seat_obj, slot_idx=slot_idx)
    return {
        "chibi_skin": str(seat_obj.get("chibi_skin") or vis.get("chibi_skin") or ""),
        "theme_color": str(seat_obj.get("theme_color") or vis.get("theme_color") or ""),
        "theme_color_var": str(seat_obj.get("theme_color_var") or vis.get("theme_color_var") or "--accent"),
        "avatar": seat_obj.get("avatar") if isinstance(seat_obj.get("avatar"), dict) else vis.get("avatar"),
    }


def _build_peer_sibling_entry(
    store: Any, sim_dir: Path, peer_seat: dict[str, Any], slot_idx: int,
    peer_uid: str, peer_rec: dict[str, Any], sh_series: Any, alla_series: Any,
    st_cached: dict[str, Any] | None = None,
) -> dict[str, Any]:
    paid = str(peer_seat["agent_id"])
    u_dir = sim_dir / "universes" / peer_uid
    st = st_cached if st_cached is not None else (_STORE.read_json_safe(u_dir / "state.json", None) or {})
    rm = ((st.get("meta") or {}).get("replay") or {}) if isinstance(st.get("meta"), dict) else {}
    fs = peer_rec.get("final_summary") if isinstance(peer_rec.get("final_summary"), dict) else {}
    execs = _STORE.read_jsonl_safe(u_dir / "executions.jsonl")
    decs = _STORE.read_jsonl_safe(u_dir / "decisions.jsonl")
    peer_evs, _ = read_campaign_events(store, paid, peer_uid)

    init_cash = _RDATA.sf(st.get("initial_cash")) or _RDATA.sf(peer_rec.get("initial_cash")) or 500000.0
    final_eq = _RDATA.sf(fs.get("final_equity"))
    if final_eq is None and st:
        pos_mv = sum(
            int(p.get("qty") or 0) * (_RDATA.sf(p.get("last_price")) or _RDATA.sf(p.get("avg_cost")) or 0.0)
            for p in (st.get("positions") or {}).values() if isinstance(p, dict)
        )
        final_eq = round((_RDATA.sf(st.get("cash")) or 0.0) + pos_mv, 2)
    if final_eq is None:
        final_eq = _RDATA.sf(peer_rec.get("equity")) or init_cash
    ret_pct = _RDATA.sf(fs.get("return_pct"))
    if ret_pct is None and init_cash > 0:
        ret_pct = round((final_eq / init_cash - 1.0) * 100.0, 2)

    eq_pts, calc_mdd = _build_peer_eq_fast(st, peer_rec, init_cash, sh_series, alla_series)
    mdd = _RDATA.sf(fs.get("max_drawdown_pct"))
    if mdd is None:
        mdd = calc_mdd

    fifo = _RDATA.analyze_campaign_fifo(execs, decs, peer_evs)
    status_raw = str(peer_rec.get("status") or "FINISHED").upper()
    pass_cnt = _count_pass_events(fs, decs, peer_evs)
    dec_viols = sum(1 for d in decs if any(f in _DISC._VIOLATION_FLAGS for f in (d.get("discipline_flags") or [])))
    ev_force = sum(
        1 for e in peer_evs
        if str(e.get("event_type") or "").upper() == "PLAN_BREACH"
        and str((e.get("payload") or {}).get("breach_type") or "").strip().lower() == "force_override"
        and (
            not ((e.get("payload") or {}).get("flag_codes"))
            or any(f in _DISC._VIOLATION_FLAGS for f in ((e.get("payload") or {}).get("flag_codes") or []))
        )
    )
    viol_cnt = max(int(fs.get("violation_count") or 0), dec_viols, int(fifo.get("violation_buy_count") or 0), ev_force)
    trade_cnt = int(fifo["fill_count"]) if fifo["fill_count"] > 0 else int(
        fs.get("fill_count") if fs.get("fill_count") is not None else (fs.get("trade_count") or 0)
    )
    bs = peer_rec.get("blind_spec") if isinstance(peer_rec.get("blind_spec"), dict) else {}
    drs = peer_rec.get("day_reports") if isinstance(peer_rec.get("day_reports"), list) else []
    first_dr = _RDATA.d8(drs[0].get("trade_date")) if (drs and isinstance(drs[0], dict)) else ""
    s_d8 = _RDATA.d8(peer_rec.get("start_date") or bs.get("start_date") or rm.get("start_date") or first_dr or (eq_pts[0]["date"] if eq_pts else ""))
    e_d8 = _RDATA.d8(fs.get("end_date") or st.get("trade_date") or peer_rec.get("trade_date") or (eq_pts[-1]["date"] if eq_pts else s_d8))

    return {
        "agent_id": paid, "agent_name": str(peer_seat.get("name") or paid),
        **_seat_visual_fields(peer_seat, slot_idx), "slot_idx": slot_idx,
        "replay_uid": peer_uid, "is_current": False,
        "status": status_raw, "status_label": _status_label(status_raw),
        "return_pct": ret_pct, "final_equity": round(final_eq, 2), "initial_cash": round(init_cash, 2),
        "max_drawdown_pct": mdd,
        "win_rate_pct": fifo["win_rate_pct"] if fifo["win_rate_pct"] is not None else _RDATA.sf(fs.get("win_rate")),
        "profit_factor": fifo["profit_factor"] if fifo["profit_factor"] is not None else _RDATA.sf(fs.get("profit_factor")),
        "profit_factor_capped": bool(fifo["profit_factor_capped"]),
        "discipline_1r_rate_pct": fifo["discipline_1r_rate_pct"] if fifo["discipline_1r_rate_pct"] is not None else _RDATA.sf(fs.get("discipline_1r_rate_pct")),
        "trade_count": trade_cnt, "pass_count": pass_cnt, "violation_count": viol_cnt,
        "equity_curve": _compact_sibling_curve(eq_pts, s_d8, e_d8, init_cash, final_eq, ret_pct),
    }


def _collect_campaign_siblings(
    ctx: Any, store: Any, cur_seat: dict[str, Any], cur_uid: str, cur_rec: dict[str, Any],
    cur_st: dict[str, Any], cur_summary: dict[str, Any], cur_eq_pts: list[dict[str, Any]],
    start_d8: str, end_d8: str, sim_dir: Path, *, include_peers: bool = True,
) -> list[dict[str, Any]]:
    cur_aid = str(cur_seat["agent_id"])
    cur_meta, _ = _extract_match_meta(sim_dir / "universes" / cur_uid, cur_rec, st_cached=cur_st)
    cur_cohort = cur_meta["cohort_id"]
    cur_sd8 = start_d8 or cur_meta["start_d8"]
    cur_days = int(cur_summary.get("campaign_days") or cur_meta["campaign_days"] or 5)
    cur_blind = bool(cur_meta["blind_mode"])
    cur_ts = cur_meta["started_ts"]

    all_seats = list(store.list_seats()) if hasattr(store, "list_seats") else []
    if not any(str(s.get("agent_id")) == cur_aid for s in all_seats):
        all_seats.append(dict(cur_seat))

    sl_1r = cur_summary.get("stop_loss_1r") or {}
    cur_trade_cnt = int(cur_summary.get("fill_count") or 0)
    if cur_trade_cnt == 0:
        fs = cur_rec.get("final_summary") if isinstance(cur_rec.get("final_summary"), dict) else {}
        cur_trade_cnt = int(fs.get("fill_count") if fs.get("fill_count") is not None else (fs.get("trade_count") or 0))

    sh_series, alla_series, bench_loaded = None, None, False
    siblings: list[dict[str, Any]] = []
    for slot_idx, s in enumerate(all_seats):
        said = str(s.get("agent_id") or "")
        if not said:
            continue
        if said == cur_aid:
            siblings.append({
                "agent_id": cur_aid, "agent_name": str(s.get("name") or cur_seat.get("name") or cur_aid),
                **_seat_visual_fields(s, slot_idx), "slot_idx": slot_idx,
                "replay_uid": cur_uid, "is_current": True,
                "status": str(cur_summary["status"]), "status_label": str(cur_summary["status_label"]),
                "return_pct": cur_summary.get("return_pct"),
                "final_equity": cur_summary["final_equity"], "initial_cash": cur_summary["initial_cash"],
                "max_drawdown_pct": cur_summary.get("max_drawdown_pct"),
                "win_rate_pct": cur_summary.get("win_rate_pct"), "profit_factor": cur_summary.get("profit_factor"),
                "profit_factor_capped": bool(cur_summary.get("profit_factor_capped")),
                "discipline_1r_rate_pct": sl_1r.get("discipline_1r_rate_pct"),
                "trade_count": cur_trade_cnt,
                "pass_count": int(cur_summary.get("pass_count") or 0),
                "violation_count": int(cur_summary.get("violation_count") or 0),
                "equity_curve": _compact_sibling_curve(
                    cur_eq_pts, cur_sd8, end_d8, cur_summary["initial_cash"], cur_summary["final_equity"], cur_summary.get("return_pct"),
                ),
            })
            continue
        if not include_peers:
            continue

        p_doc = store.load_replay_campaigns(said)
        p_map = p_doc.get("campaigns") if isinstance(p_doc.get("campaigns"), dict) else {}
        cand_uids = list(dict.fromkeys(
            list(p_map.keys())
            + [str(u) for u in (s.get("replay_uids") or []) if u]
            + ([str(s["active_replay_uid"])] if s.get("active_replay_uid") else [])
        ))
        candidates: list[tuple[tuple[int, float, int], str, dict[str, Any], dict[str, Any] | None]] = []
        for idx_u, cuid in enumerate(cand_uids):
            crec = p_map.get(cuid) if isinstance(p_map.get(cuid), dict) else {"replay_uid": cuid}
            if cur_cohort:
                if str(crec.get("cohort_id") or "").strip() != cur_cohort:
                    continue
                cmeta, cst = _extract_match_meta(sim_dir / "universes" / cuid, crec)
            else:
                if not cur_sd8 or str(crec.get("cohort_id") or "").strip():
                    continue
                cmeta, cst = _extract_match_meta(sim_dir / "universes" / cuid, crec)
                if cmeta["start_d8"] != cur_sd8 or cmeta["campaign_days"] != cur_days or cmeta["blind_mode"] != cur_blind:
                    continue
            cts = cmeta["started_ts"]
            sort_k = (0, abs(cts - cur_ts), -idx_u) if (cur_ts is not None and cts is not None) else ((1, -cts, -idx_u) if cts is not None else (2, 0.0, -idx_u))
            candidates.append((sort_k, cuid, crec, cst))

        if candidates:
            candidates.sort(key=lambda x: x[0])
            _, best_uid, best_rec, best_st = candidates[0]
            if not bench_loaded:
                sh_series = _PERF._load_benchmark_series(ctx, "000001.SH")
                alla_series = _PERF._load_benchmark_series(ctx, "880008.SH")
                bench_loaded = True
            siblings.append(_build_peer_sibling_entry(store, sim_dir, s, slot_idx, best_uid, best_rec, sh_series, alla_series, st_cached=best_st))

    return siblings


def build_campaign_detail(
    ctx: Any, store: Any, seat: dict[str, Any], replay_uid: str, *,
    sim_base_dir: Path | None = None, stock_names: dict[str, str] | None = None, include_siblings: bool = True,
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
    a2c = (blind_spec.get("alias_to_code") or {}) if isinstance(blind_spec, dict) else {}
    if a2c:
        for row in timeline:
            rc = str(row.get("ts_code") or "").upper()
            if rc in a2c:
                row["ts_code"] = str(a2c[rc]).upper()
                row["stock_name"] = _RDATA.name_of(row["ts_code"], names)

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
    bs_self = rec.get("blind_spec") if isinstance(rec.get("blind_spec"), dict) else {}
    drs_self = rec.get("day_reports") if isinstance(rec.get("day_reports"), list) else []
    first_dr_self = _RDATA.d8(drs_self[0].get("trade_date")) if (drs_self and isinstance(drs_self[0], dict)) else ""
    start_d8 = _RDATA.d8(rec.get("start_date") or bs_self.get("start_date") or rm.get("start_date") or first_dr_self or (eq_pts[0]["date"] if eq_pts else ""))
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
    pass_cnt = _count_pass_events(fs, decs, camp_evs)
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
    missing_parts = [
        lbl for ok_f, lbl in ((has_exec, "逐笔成交明细"), (has_evs, "事件与想法气泡日志"), (has_eq, "盘中净值曲线")) if not ok_f
    ]
    if not timeline:
        level, notice = "summary_only", "该局为早期历史记录，未落盘完整逐笔与事件轨迹，当前展示已有战报摘要。"
    elif missing_parts:
        level, notice = "partial", f"该局部分历史明细缺失（缺：{'、'.join(missing_parts)}），已自动基于现有记录展示可用图表与账本。"
    else:
        level, notice = "full", ""
    if events_truncated:
        level = "partial" if level == "full" else level
        notice = f"{notice} 事件日志超出扫描上限，仅统计已扫描部分。".strip()

    self_blind = bool(rec.get("blind_mode") if "blind_mode" in rec else (rm.get("blind_mode") or ((st.get("meta") or {}).get("blind_mode") if isinstance(st.get("meta"), dict) else False)))
    summary_obj = {
        "replay_uid": uid, "name": str(rec.get("name") or st.get("name") or "历史全景战役"),
        "blind_mode": self_blind, "status": status_raw,
        "status_label": _status_label(status_raw),
        "start_date": _RDATA.fmt_d8(start_d8), "end_date": _RDATA.fmt_d8(end_d8),
        "days_completed": days_done, "campaign_days": int(rec.get("campaign_days") or rm.get("campaign_days") or (len(drs_self) if (drs_self and status_raw != "ACTIVE") else 0) or 5),
        "ended_at": str(rec.get("ended_at") or rec.get("updated_at") or st.get("updated_at") or ""),
        "initial_cash": round(init_cash, 2), "final_equity": round(final_eq, 2),
        "return_pct": ret_pct, "max_drawdown_pct": mdd,
        "win_rate_pct": fifo["win_rate_pct"] if fifo["win_rate_pct"] is not None else _RDATA.sf(fs.get("win_rate")),
        "profit_factor": fifo["profit_factor"] if fifo["profit_factor"] is not None else _RDATA.sf(fs.get("profit_factor")),
        "profit_factor_capped": fifo["profit_factor_capped"],
        "gross_profit": fifo["gross_profit"], "gross_loss": fifo["gross_loss"],
        "best_win_pct": fifo["best_win_pct"], "worst_loss_pct": fifo["worst_loss_pct"], "expectancy_r": fifo["expectancy_r"],
        "fill_count": fifo["fill_count"], "buy_count": fifo["buy_count"], "sell_count": fifo["sell_count"],
        "roundtrip_count": fifo["roundtrip_count"], "win_trades": fifo["win_trades"], "loss_trades": fifo["loss_trades"],
        "pass_count": pass_cnt, "cancel_count": counters["cancel_count"], "violation_count": viol_cnt,
        "stop_loss_1r": {
            "planned_buys": fifo["buy_count"], "with_1r_count": fifo["with_1r_count"],
            "coverage_pct": fifo["coverage_1r_pct"],
            "discipline_1r_rate_pct": (
                fifo["discipline_1r_rate_pct"] if fifo["discipline_1r_rate_pct"] is not None else _RDATA.sf(fs.get("discipline_1r_rate_pct"))
            ),
            "cond_stop_added": counters["cond_stop_added"], "cond_stop_triggered": counters["cond_stop_triggered"],
            "cond_stop_cancelled": counters["cond_stop_cancelled"], "breach_count": counters["breach_count"],
        },
    }
    siblings = _collect_campaign_siblings(
        ctx, store, seat, uid, rec, st, summary_obj, eq_pts, start_d8, end_d8, sim_dir,
        include_peers=bool(include_siblings),
    )

    return {
        "ok": True, "agent_id": aid, "agent_name": str(seat.get("name") or aid), "replay_uid": uid,
        "summary": summary_obj, "siblings": siblings,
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
            "event_count": len(camp_evs), "timeline_count": len(timeline), "events_truncated": events_truncated,
        },
    }


def register_campaign_detail_routes(router: APIRouter, ctx: Any, store: Any, *, sim_base_dir: Path | None = None) -> None:
    @router.get("/seats/{agent_id}/campaigns/{replay_uid}/detail")
    def get_campaign_detail(agent_id: str, replay_uid: str, include_siblings: int = 1) -> dict[str, Any]:
        try:
            seat = store.get_seat(agent_id)
            if seat is None:
                raise KeyError(f"席位不存在: {agent_id}")
            return build_campaign_detail(
                ctx, store, seat, replay_uid, sim_base_dir=sim_base_dir,
                stock_names=_ALPHA.load_stock_names(ctx), include_siblings=bool(include_siblings),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=str(exc)) from None
