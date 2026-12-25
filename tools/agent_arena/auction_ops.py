# -*- coding: utf-8 -*-
"""tools/agent_arena/auction_ops.py · 集合竞价快照、统计宽度指数盘口清洗与哨兵个股评估辅助。"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from tools.agent_arena.auth import ArenaValidationError

TZ_SH = timezone(timedelta(hours=8))
BREADTH_INDEX_CODES: frozenset[str] = frozenset({"880005.SH", "880006.SH"})
MAX_AUCTION_CODES = 20


def _d8(raw: Any) -> str:
    return "".join(ch for ch in str(raw or "") if ch.isdigit())[:8]


def _d8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 and d8.isdigit() else d8


def _safe_float(val: Any) -> float | None:
    if val in (None, ""):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def format_breadth_index_quote(
    ts: str,
    q5_doc: dict[str, Any],
    bars_series: dict[str, Any],
    *,
    is_auction_breadth: bool,
    fresh: bool,
    fresh_reason: str,
    cur_sh: datetime,
    sim_date: str = "",
) -> dict[str, Any]:
    """清洗 880005.SH / 880006.SH 宽度统计指数盘口，剔除个股涨跌停笼子与伪涨跌幅。"""
    qt_raw = str(q5_doc.get("quote_time") or "").strip()
    m_qt = re.search(r"(\d{2}:\d{2}(?::\d{2})?)", qt_raw)
    qt_hms = (m_qt.group(1) + (":00" if len(m_qt.group(1)) == 5 else "")) if m_qt else ""
    bar_lt = bars_series.get("latest") if isinstance(bars_series.get("latest"), dict) else {}
    raw_asof_d8 = _d8(q5_doc.get("asof"))
    today_d8 = cur_sh.strftime("%Y%m%d")
    mkt_d8 = _d8(sim_date) or _d8(bar_lt.get("time_label") or bar_lt.get("date")) or (raw_asof_d8 if raw_asof_d8 and raw_asof_d8 <= today_d8 else today_d8)
    mkt_iso = _d8_to_iso(mkt_d8) if mkt_d8 else str(q5_doc.get("asof") or "")[:10]
    eff_hms = "15:00:00" if (qt_hms and qt_hms > "15:00:00") else qt_hms
    mkt_asof = f"{mkt_iso} {eff_hms}".strip() if mkt_iso else q5_doc.get("asof")

    last_v = None if is_auction_breadth else _safe_float(q5_doc.get("last"))
    hi_v = None if is_auction_breadth else _safe_float(q5_doc.get("high"))
    lo_v = None if is_auction_breadth else _safe_float(q5_doc.get("low"))
    ticks = q5_doc.get("ticks") if isinstance(q5_doc.get("ticks"), list) else []
    tick_n = None
    if ticks and isinstance(ticks[0], dict) and ticks[0].get("n") is not None:
        raw_n = _safe_float(ticks[0].get("n"))
        if raw_n is not None and raw_n >= 0 and int(round(raw_n)) % 1000 == 0:
            cand_n = int(round(raw_n)) // 1000
            if 0 <= cand_n <= 6000:
                tick_n = cand_n

    if ts == "880005.SH":
        up_c = int(round(last_v)) if last_v is not None else None
        tot_c = int(round(hi_v)) if (hi_v is not None and hi_v > 0) else None
        flat_c = int(round(lo_v)) if (lo_v is not None and (not tot_c or lo_v <= tot_c * 0.25)) else None
        dn_c = None
        if up_c is not None:
            if tick_n is not None and (not tot_c or abs((up_c + tick_n + (flat_c or 0)) - tot_c) <= 40):
                dn_c = tick_n
            elif tot_c is not None and tot_c >= up_c + (flat_c or 0):
                dn_c = tot_c - up_c - (flat_c or 0)
        breadth = {"index_kind": "advance_decline", "up": up_c, "down": dn_c, "flat": flat_c, "total": tot_c, "quote_time": qt_raw or None, "asof": mkt_asof}
    else:
        lu_c = int(round(last_v)) if last_v is not None else None
        ld_c = tick_n if (not is_auction_breadth and lu_c is not None) else None
        breadth = {"index_kind": "limit_up_down", "limit_up": lu_c, "limit_down": ld_c, "quote_time": qt_raw or None, "asof": mkt_asof}

    return {
        "ts_code": ts,
        "quote_kind": "breadth_index",
        "last": last_v,
        "pre_close": None,
        "change_pct": None,
        "high": hi_v,
        "low": lo_v,
        "limit_up": None,
        "limit_down": None,
        "quote_time": q5_doc.get("quote_time"),
        "asof": mkt_asof,
        "asks": [],
        "bids": [],
        "stats": {},
        "ticks": [],
        "breadth": breadth,
        "fresh": fresh,
        "freshness_reason": fresh_reason,
    }


def _resolve_ex_right_pre_close(panel: Any, ts: str, target_d8: str, *, sim_session: str | None = None, q5_doc: dict[str, Any] | None = None, intra_pc: float | None = None, today_d8: str = "") -> float | None:
    if isinstance(q5_doc, dict) and (not target_d8 or target_d8 == today_d8):
        if (q_pc := _safe_float(q5_doc.get("pre_close"))) is not None and q_pc > 0:
            return round(q_pc, 3)
    raw_doc = panel._get_optional(f"/api/p/kline/bars/{ts}", params={"limit": 15, "adjust": "raw"}, use_cache=True, sim_session=sim_session)
    qfq_doc = panel._get_optional(f"/api/p/kline/bars/{ts}", params={"limit": 15, "adjust": "qfq"}, use_cache=True, sim_session=sim_session)
    raw_bars = [b for b in (raw_doc.get("bars") or []) if isinstance(b, dict) and _d8(b.get("date") or b.get("trade_date")) <= target_d8]
    qfq_map = {_d8(b.get("date") or b.get("trade_date")): b for b in (qfq_doc.get("bars") or []) if isinstance(b, dict)}
    if len(raw_bars) >= 2 and _d8(raw_bars[-1].get("date") or raw_bars[-1].get("trade_date")) == target_d8:
        cur_b, prev_b = raw_bars[-1], raw_bars[-2]
        cur_q, prev_q = qfq_map.get(target_d8), qfq_map.get(_d8(prev_b.get("date") or prev_b.get("trade_date")))
        rc, qc, pq = _safe_float(cur_b.get("close")), _safe_float((cur_q or {}).get("close")), _safe_float((prev_q or {}).get("close"))
        if rc and qc and pq and rc > 0 and qc > 0:
            scale_t = qc / rc
            if scale_t > 0:
                return round(pq / scale_t, 3)
        if (p_rc := _safe_float(prev_b.get("close"))) and p_rc > 0:
            return round(p_rc, 3)
    if raw_bars and _d8(raw_bars[-1].get("date") or raw_bars[-1].get("trade_date")) < target_d8:
        if (p_rc := _safe_float(raw_bars[-1].get("close"))) and p_rc > 0:
            return round(p_rc, 3)
    return round(intra_pc, 3) if (intra_pc and intra_pc > 0) else None


def build_auction_snapshot(
    panel: Any,
    ts_codes: list[str],
    *,
    normalize_code_fn: Any,
    date: str = "",
    sim_session: str | None = None,
    sim_date: str = "",
    sim_time: str = "",
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """构建集合竞价快照（严格遵循回放 sim_clock，绝不泄露未来竞价结果）。"""
    if not isinstance(ts_codes, list) or not ts_codes:
        raise ArenaValidationError("ts_codes 必须为非空证券代码数组。", error_code="invalid_ts_codes")
    if len(ts_codes) > MAX_AUCTION_CODES:
        raise ArenaValidationError(f"单次最多查询 {MAX_AUCTION_CODES} 只标的竞价快照。", error_code="too_many_ts_codes")
    codes: list[str] = []
    bad: list[str] = []
    for raw_c in ts_codes:
        nc = normalize_code_fn(str(raw_c or ""))
        if not nc:
            bad.append(str(raw_c))
        elif nc not in codes:
            codes.append(nc)
    if bad:
        raise ArenaValidationError(f"存在非法证券代码: {bad}", error_code="invalid_ts_code", details={"invalid_codes": bad})

    cur_sh = now_dt or datetime.now(TZ_SH)
    today_d8, wall_hms = cur_sh.strftime("%Y%m%d"), cur_sh.strftime("%H:%M:%S")
    sim_d8 = _d8(sim_date)
    ref_d8 = sim_d8 if sim_session else today_d8
    req_d8 = _d8(date) if str(date or "").strip() else ref_d8
    if not req_d8 or len(req_d8) != 8:
        raise ArenaValidationError(f"非法日期参数 date={date!r}（需 YYYYMMDD 或 YYYY-MM-DD）", error_code="invalid_date")
    if sim_session and sim_d8 and req_d8 > sim_d8:
        raise ArenaValidationError(f"回放防未来拦截：请求竞价日期 {req_d8} 晚于当前仿真日期 {sim_d8}。", error_code="future_date_forbidden")

    if sim_session:
        eff_hms = (str(sim_time or "15:00:00").strip()[:8] or "15:00:00") if req_d8 == sim_d8 else "09:25:59"
    else:
        eff_hms = wall_hms if req_d8 == today_d8 else "09:25:59"
    if len(eff_hms) == 5:
        eff_hms = f"{eff_hms}:00"

    stage = "PRE_AUCTION" if eff_hms < "09:15:00" else ("CALL_AUCTION" if eff_hms < "09:25:00" else "AUCTION_SETTLED")
    items: list[dict[str, Any]] = []
    for ts in codes:
        q5 = panel._get_optional(f"/api/p/kline/quote5/{ts}", use_cache=True, sim_session=sim_session) if req_d8 == ref_d8 else {}
        hdrs = {"X-Sim-Session": sim_session or "arena_auc_ro", "X-Sim-Date": req_d8, "X-Sim-Time": min(eff_hms, "09:25:59")}
        try:
            resp = panel._client.request("GET", f"/api/p/kline/intraday/{ts}", headers=hdrs, timeout=6.0)
            intra = resp.json() if resp.status_code == 200 else {}
        except Exception:  # noqa: BLE001
            intra = {}
        raw_pts = [p for p in (intra.get("auction") or []) if isinstance(p, dict) and str(p.get("t") or "")[-8:] <= eff_hms] if stage != "PRE_AUCTION" else []
        pre_c = _resolve_ex_right_pre_close(panel, ts, req_d8, sim_session=sim_session, q5_doc=q5 if not sim_session else None, intra_pc=_safe_float(intra.get("pre_close") or intra.get("prev_close")), today_d8=today_d8)

        auc_px = auc_lots = auc_amt = unm_signed = None
        tail_dir: int | None = None
        asof_s = f"{_d8_to_iso(req_d8)} {min(eff_hms, '09:25:00')}"
        if raw_pts:
            last_pt = raw_pts[-1]
            auc_px = _safe_float(last_pt.get("price"))
            auc_lots = _safe_float(last_pt.get("matched") if last_pt.get("matched") is not None else last_pt.get("volume"))
            if auc_px is not None and auc_lots is not None:
                auc_amt = round(auc_px * auc_lots * 100.0, 2)
            unm = _safe_float(last_pt.get("unmatched"))
            udir = last_pt.get("un_dir")
            if unm is not None:
                unm_signed = 0.0 if unm == 0 else (round(unm * (1.0 if int(udir) >= 0 else -1.0), 2) if udir in (1, -1, "1", "-1") else None)
            if len(raw_pts) >= 2 and auc_px is not None and (prev_px := _safe_float(raw_pts[-2].get("price"))) is not None:
                tail_dir = 1 if auc_px > prev_px + 1e-6 else (-1 if auc_px < prev_px - 1e-6 else 0)
            elif auc_px is not None:
                tail_dir = 0
            if last_pt.get("t"):
                t_part = str(last_pt["t"]).split(" ")[-1]
                asof_s = f"{_d8_to_iso(req_d8)} {t_part}"
        elif stage == "CALL_AUCTION" and isinstance(q5, dict):
            bids, asks = q5.get("bids") or [], q5.get("asks") or []
            b1 = _safe_float(bids[0].get("price") if (bids and isinstance(bids[0], dict)) else None)
            a1 = _safe_float(asks[0].get("price") if (asks and isinstance(asks[0], dict)) else None)
            auc_px = b1 if (b1 and a1 and abs(b1 - a1) < 1e-6) else _safe_float(q5.get("last"))
        elif stage == "AUCTION_SETTLED":
            pts_m = intra.get("points") or intra.get("bars") or []
            if pts_m and isinstance(pts_m[0], dict):
                auc_px = _safe_float(pts_m[0].get("open") or pts_m[0].get("close"))

        open_pct = round((auc_px / pre_c - 1.0) * 100.0, 2) if (auc_px and pre_c and pre_c > 0) else None
        f10 = panel._get_optional(f"/api/f10_brief/{ts}", use_cache=True, sim_session=sim_session)
        ff_shares = _safe_float(f10.get("free_float_shares") or f10.get("float_shares"))
        if (not ff_shares or ff_shares <= 0) and (fmcap := _safe_float(f10.get("float_mcap"))) and fmcap > 0:
            ref_p = pre_c or auc_px or _safe_float((q5 or {}).get("last"))
            if ref_p and ref_p > 0:
                # float_mcap < 1e6 通常为亿元，否则为元
                mcap_yuan = fmcap * 1e8 if fmcap < 1e7 else fmcap
                ff_shares = round(mcap_yuan / ref_p, 0)
        to_pct = round((auc_lots * 100.0) / ff_shares * 100.0, 4) if (auc_lots is not None and ff_shares and ff_shares > 0) else None

        items.append({
            "ts_code": ts,
            "trade_date": _d8_to_iso(req_d8),
            "stage": stage,
            "pre_close": pre_c,
            "auction_price": auc_px,
            "auction_open_pct": open_pct,
            "auction_vol_lots": auc_lots,
            "auction_amount": auc_amt,
            "free_float_shares": ff_shares,
            "turnover_float_pct": to_pct,
            "unmatched_signed_lots": unm_signed,
            "tail_tick_dir": tail_dir,
            "tick_count": len(raw_pts),
            "asof": asof_s,
        })
    return {"ok": True, "trade_date": _d8_to_iso(req_d8), "stage": stage, "count": len(items), "items": items}


def evaluate_stock_wake_rule(
    rule: dict[str, Any],
    *,
    ts: str,
    rtype: str,
    thr: float,
    now_dt: datetime,
    stock_brief: dict[str, Any],
    vol_ratio_fn: Any,
    prev_raw_close: float | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    """评估个股哨兵规则：严格 fresh 守门、竞价专用规则隔离、文案与快照同源、除权跳空防误触。"""
    quote = stock_brief.get("quote") if isinstance(stock_brief.get("quote"), dict) else {}
    latest = stock_brief.get("latest") if isinstance(stock_brief.get("latest"), dict) else {}
    is_fresh = quote.get("fresh") is True
    q_last = _safe_float(quote.get("last"))
    q_chg = _safe_float(quote.get("change_pct"))
    pre_c = _safe_float(quote.get("pre_close"))
    hhmm = now_dt.strftime("%H:%M")

    if rtype in ("auction_price_above", "auction_price_below"):
        if not ("09:15" <= hhmm < "09:30"):
            return False, "", {}
        bids, asks = quote.get("bids") or [], quote.get("asks") or []
        b1 = _safe_float(bids[0].get("price") if (bids and isinstance(bids[0], dict)) else (bids[0][0] if (bids and isinstance(bids[0], (list, tuple)) and bids[0]) else None))
        a1 = _safe_float(asks[0].get("price") if (asks and isinstance(asks[0], dict)) else (asks[0][0] if (asks and isinstance(asks[0], (list, tuple)) and asks[0]) else None))
        auc_px = q_last if q_last is not None else (b1 if (b1 is not None and a1 is not None and abs(b1 - a1) < 1e-6) else b1)
        if auc_px is None or auc_px <= 0:
            return False, "", {}
        auc_chg = round((auc_px / pre_c - 1.0) * 100.0, 2) if (pre_c and pre_c > 0) else q_chg
        snap = {
            "ts_code": ts, "last": auc_px, "change_pct": auc_chg, "pre_close": pre_c,
            "fresh": is_fresh, "stage": "CALL_AUCTION",
            "quote_time": quote.get("quote_time") or latest.get("quote_time") or now_dt.strftime("%H:%M:%S"),
            "bid1": (bids or [None])[0], "ask1": (asks or [None])[0],
        }
        if rtype == "auction_price_above" and auc_px >= thr:
            return True, f"{ts} 竞价虚拟撮合 {float(snap['last']):.2f} 突破上沿 {thr:.2f}", snap
        if rtype == "auction_price_below" and auc_px <= thr:
            return True, f"{ts} 竞价虚拟撮合 {float(snap['last']):.2f} 跌破下沿 {thr:.2f}", snap
        return False, "", {}

    if rtype in ("price_above", "price_below", "pct_change"):
        if not is_fresh or q_last is None:
            return False, "", {}
        snap = {
            "ts_code": ts, "last": q_last, "change_pct": q_chg, "pre_close": pre_c,
            "fresh": True,
            "quote_time": quote.get("quote_time") or latest.get("quote_time"),
            "bid1": (quote.get("bids") or [None])[0], "ask1": (quote.get("asks") or [None])[0],
        }
        if rtype == "price_below" and q_last <= thr:
            prc = prev_raw_close if prev_raw_close is not None else _safe_float(stock_brief.get("prev_raw_close") or quote.get("prev_raw_close"))
            if pre_c and prc and prc > pre_c + 0.005 and thr > pre_c:
                adj_thr = round(thr * (pre_c / prc), 3)
                if q_last > adj_thr + 1e-6:
                    snap["corporate_action_suspected"] = True
                    snap["adjusted_threshold"] = round(adj_thr, 2)
                    snap["prev_raw_close"] = prc
                    return (
                        True,
                        f"[corporate_action_suspected] {ts} 除权跳空防误触：现价 {float(snap['last']):.2f} 低于除权前阈值 {thr:.2f}（今日除权参考价 {pre_c:.2f} < 昨未复权收盘 {prc:.2f}，折算阈值约 {adj_thr:.2f}，未破折算位，本次免扣 AP）",
                        snap,
                    )
            return True, f"{ts} 现价 {float(snap['last']):.2f} 跌破下沿 {thr:.2f}", snap
        if rtype == "price_above" and q_last >= thr:
            return True, f"{ts} 现价 {float(snap['last']):.2f} 突破上沿 {thr:.2f}", snap
        if rtype == "pct_change" and q_chg is not None:
            if (thr >= 0 and q_chg >= thr) or (thr < 0 and q_chg <= thr):
                return True, f"{ts} 现价 {float(snap['last']):.2f} 涨跌幅 {q_chg:+.2f}% 触发阈值 {thr:+.2f}%", snap
        return False, "", {}

    if rtype == "volume_spike":
        if not is_fresh and q_last is None:
            return False, "", {}
        if (vr := vol_ratio_fn(stock_brief)) is not None and vr >= thr:
            snap = {
                "ts_code": ts, "last": q_last, "change_pct": q_chg, "fresh": is_fresh,
                "quote_time": quote.get("quote_time") or latest.get("quote_time"),
                "bid1": (quote.get("bids") or [None])[0], "ask1": (quote.get("asks") or [None])[0],
                "vol_ratio": vr,
            }
            px_part = f"现价 {float(snap['last']):.2f} " if snap["last"] is not None else ""
            return True, f"{ts} {px_part}放量倍数 {vr:.2f}x >= 阈值 {thr:.2f}x", snap
    return False, "", {}


def get_auction_snapshot_op(
    storage: Any, panel: Any, tracer: Any, seat: dict[str, Any], *,
    ts_codes: list[str], date: str = "", replay_uid: str | None = None, thought: str = "",
) -> dict[str, Any]:
    from tools.agent_arena import blind_mask as _bm, replay_ops as _replay_ops, spectate_pacing as _pacing  # noqa: PLC0415
    target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid)
    blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
    ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
    ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
    real_codes = [_bm.resolve_input_code(blind_spec, c) if blind_spec else c for c in (ts_codes or [])]
    real_date = (_bm.resolve_input_date(blind_spec, date) if (blind_spec and date and hasattr(_bm, "resolve_input_date")) else date)
    res = panel.get_auction_snapshot(real_codes, date=real_date, sim_session=sim_session, sim_date=ev_td, sim_time=ev_tm)
    res["mode"] = mode
    norm_codes = [str(x.get("ts_code") or "") for x in (res.get("items") or []) if isinstance(x, dict) and x.get("ts_code")]
    tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_auction_snapshot", ts_codes=norm_codes, sections=["auction"])
    storage.append_event(
        agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
        session_epoch=seat["session_epoch"], event_type="TOOL_SCAN",
        trade_date=ev_td, sim_time=ev_tm,
        payload={"tool": "get_auction_snapshot", "ts_codes": norm_codes, "stage": res.get("stage"), "thought": _pacing.clean_thought(thought)},
    )
    return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, res)


def evaluate_sector_move_rule(rule: dict[str, Any], thr: float, sector_doc: dict[str, Any] | None) -> tuple[bool, str, dict[str, Any]]:
    sec_key = str(rule.get("sector_code") or "").strip().lower()
    rows = [r for b in ("mainline_top", "intraday_pct_top", "rank_top") for r in ((sector_doc or {}).get(b) or []) if isinstance(r, dict)]
    for r in rows:
        code_s = str(r.get("code") or r.get("sector_code") or "").strip().lower()
        name_s = str(r.get("name") or r.get("sector_name") or "").strip().lower()
        if sec_key and sec_key not in (code_s, name_s) and sec_key not in name_s:
            continue
        pct_v = r.get("pct") if r.get("pct") is not None else r.get("change_pct")
        if pct_v not in (None, ""):
            pct_f = float(pct_v)
            if (thr >= 0 and pct_f >= thr) or (thr < 0 and pct_f <= thr):
                nm = r.get("name") or r.get("code") or sec_key
                return True, f"板块异动 {nm} 涨跌幅 {pct_f:+.2f}% 触发阈值 {thr:+.2f}%", {"sector_code": r.get("code") or sec_key, "sector_name": nm, "pct": pct_f, "grade": r.get("grade")}
    return False, "", {}
