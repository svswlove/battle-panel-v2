# -*- coding: utf-8 -*-
"""tools/agent_arena/sim_context_pack.py · 模拟盘（全景战役 replay_* 与双盲道场 dojo_*）载荷瘦身与步进内联脉冲包。"""
from __future__ import annotations

import copy
import re
from typing import Any

from tools.agent_arena import blind_mask as _bm
from tools.agent_arena.panel_client import normalize_ts_code

_PSEUDO_INDEX_CODES: frozenset[str] = frozenset({"880005.SH", "880006.SH", "880008.SH", "000001.SH", "399001.SZ", "399006.SZ"})
_REPLAY_SESSION_CORE_KEYS: tuple[str, ...] = (
    "uid", "name", "mode", "start_date", "trade_date", "sim_time",
    "day_index", "campaign_days", "phase", "phase_label",
    "revealed", "can_next_day", "equity", "cash", "market_value",
    "return_pct", "day_pnl_pct", "position_count",
    "positions", "cond_orders", "pending_orders", "watchlist",
)


def _d8(raw: Any) -> str:
    return "".join(ch for ch in str(raw or "") if ch.isdigit())[:8]


_HM_RE = re.compile(r"(\d{1,2}):(\d{2})")


def _hm5(raw: Any) -> str:
    s = str(raw or "").strip()
    if m := _HM_RE.search(s):
        hh, mm = int(m.group(1)), int(m.group(2))
        return f"{hh:02d}:{mm:02d}" if (0 <= hh <= 23 and 0 <= mm <= 59) else "08:30"
    d = "".join(ch for ch in s if ch.isdigit())
    if len(d) in (3, 5):
        d = "0" + d
    if len(d) >= 4:
        hh, mm = int(d[:2]), int(d[2:4])
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}:{mm:02d}"
    return "08:30"


def _num(raw: Any, nd: int | None = None) -> float | int | None:
    if raw in (None, "") or isinstance(raw, bool):
        return None
    try:
        fv = float(raw)
        return round(fv, nd) if nd is not None else fv
    except (TypeError, ValueError):
        return None


def _fmt_csv_val(raw: Any, nd: int = 2) -> str:
    if raw in (None, "") or isinstance(raw, bool):
        return ""
    if isinstance(raw, int):
        return str(raw)
    try:
        fv = float(raw)
        return str(int(fv)) if fv.is_integer() and nd == 0 else f"{fv:.{nd}f}"
    except (TypeError, ValueError):
        return str(raw).replace(",", ";")


def compact_replay_session(session: dict[str, Any] | None, *, compact: bool = True) -> dict[str, Any]:
    """剥离每步重复回传的 50 条历史 breakpoints、重复 account/reveal_data 及别名键，保留全部决策与状态核心字段。"""
    if not isinstance(session, dict):
        return {}
    if not compact:
        return copy.deepcopy(session)
    out: dict[str, Any] = {}
    for k in _REPLAY_SESSION_CORE_KEYS:
        if k in session:
            out[k] = copy.deepcopy(session[k])
    if "uid" not in out and session.get("session_id"):
        out["uid"] = session.get("session_id")
    if "trade_date" not in out and session.get("as_of_date"):
        out["trade_date"] = session.get("as_of_date")
    if "sim_time" not in out and session.get("as_of_time"):
        out["sim_time"] = session.get("as_of_time")
    for flag_k in ("finished", "readonly"):
        if session.get(flag_k):
            out[flag_k] = True
    for opt_bool in ("news_available", "review_available"):
        if opt_bool in session:
            out[opt_bool] = bool(session[opt_bool])
    if session.get("premarket_note"):
        out["premarket_note"] = copy.deepcopy(session["premarket_note"])
    if isinstance(session.get("day_history"), list) and session["day_history"]:
        out["day_history"] = copy.deepcopy(session["day_history"][-10:])
    for opt_k in ("auto_rolled_from", "notice"):
        if session.get(opt_k):
            out[opt_k] = session[opt_k]
    return out


def compact_replay_reveal(reveal: dict[str, Any] | None, *, compact: bool = True) -> dict[str, Any]:
    """裁剪收盘破壁 reveal 中的超长复盘正文与冗余决策明细，避免单次收盘打爆上下文。"""
    if not isinstance(reveal, dict):
        return {}
    out = copy.deepcopy(reveal)
    if not compact:
        return out
    lp = out.get("left_pane")
    if isinstance(lp, dict):
        if isinstance(lp.get("today_executions"), list):
            raw_ex = [e for e in lp["today_executions"] if isinstance(e, dict)]
            keep_ex = ("exec_id", "order_id", "trade_date", "sim_time", "ts_code", "name", "side", "qty", "price", "fee", "realized_pnl", "realized_pnl_pct", "logic_tag", "playbook_id")
            lp["today_executions_total"] = len(raw_ex)
            if len(raw_ex) > 16:
                lp["today_executions_truncated"] = True
            lp["today_executions"] = [{k: e[k] for k in keep_ex if k in e} for e in raw_ex[-16:]]
        if isinstance(lp.get("today_decisions"), list):
            raw_dc = [d for d in lp["today_decisions"] if isinstance(d, dict)]
            keep_dc = ("trade_date", "sim_time", "ts_code", "action", "side", "logic_tag", "discipline_flags")
            lp["today_decisions_total"] = len(raw_dc)
            if len(raw_dc) > 16:
                lp["today_decisions_truncated"] = True
            lp["today_decisions"] = [
                {**{k: d[k] for k in keep_dc if k in d}, **({"note": str(d["note"])[:100]} if d.get("note") else {})}
                for d in raw_dc[-16:]
            ]
        pm = lp.get("postmortem_markdown")
        if isinstance(pm, str) and len(pm) > 2000:
            lp["postmortem_markdown"] = pm[:2000] + "\n...(已紧凑截断，完整版可传 compact=False)"
            lp["postmortem_truncated"] = True
    rp = out.get("right_pane")
    if isinstance(rp, dict):
        dr = rp.get("daily_review")
        if isinstance(dr, str) and len(dr) > 1200:
            rp["daily_review"] = dr[:1200] + "...(已紧凑截断)"
            rp["daily_review_truncated"] = True
        elif isinstance(dr, dict) and isinstance(dr.get("content"), str) and len(dr["content"]) > 1200:
            dr["content"] = dr["content"][:1200] + "...(已紧凑截断)"
            dr["content_truncated"] = True
    return out


def _extract_top_level(levels: Any) -> tuple[float | None, int | float | None]:
    if not isinstance(levels, list) or not levels:
        return None, None
    lv = levels[0]
    if isinstance(lv, dict):
        return _num(lv.get("price"), 3), _num(lv.get("vol", lv.get("volume")), 0)
    if isinstance(lv, (list, tuple)) and len(lv) >= 2:
        return _num(lv[0], 3), _num(lv[1], 0)
    return None, None


def _parse_pit_closed_bars(rows: Any, *, sim_d8: str, sim_hm: str, vol_is_shares: bool) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []
    intraday_unclosed = bool(sim_d8 and sim_hm < "15:00")
    parsed: list[dict[str, Any]] = []
    for r in rows:
        ps = str(r).split(",")
        if len(ps) < 5:
            continue
        rd8 = _d8(ps[0])
        if sim_d8 and rd8:
            if (intraday_unclosed and rd8 >= sim_d8) or ((not intraday_unclosed) and rd8 > sim_d8):
                continue
        o, h, l, c = _num(ps[1], 3), _num(ps[2], 3), _num(ps[3], 3), _num(ps[4], 3)
        if c is None:
            continue
        pct = _num(ps[5], 2) if len(ps) > 5 else None
        vol = _num(ps[6], 0) if len(ps) > 6 else None
        if vol is not None and vol_is_shares:
            vol = int(round(float(vol) / 100.0))
        elif vol is not None:
            vol = int(round(float(vol)))
        item: dict[str, Any] = {"date": rd8 or ps[0], "open": o, "high": h, "low": l, "close": c}
        if pct is not None:
            item["pct"] = pct
        if vol is not None:
            item["vol"] = vol
        parsed.append(item)
    return parsed


def build_replay_step_pulse(
    panel: Any,
    *,
    uid: str,
    camp: dict[str, Any],
    session: dict[str, Any] | None,
    seat: dict[str, Any],
    focus_codes: list[str] | None = None,
    extra_codes: list[str] | None = None,
    include_5d_bars: bool = False,
    tracer: Any = None,
    session_epoch: int = 0,
) -> dict[str, Any] | None:
    """在步进/开局/跨日回执中内联紧凑大盘气象、Top3 主线板块及焦点股盘口（严格 PIT 防前视 + 盲测友好）。"""
    sess = session if isinstance(session, dict) else {}
    trade_date = str(camp.get("trade_date") or sess.get("trade_date") or "")
    sim_time = str(camp.get("sim_time") or sess.get("sim_time") or "08:30:00")
    sim_d8, sim_hm = _d8(trade_date), _hm5(sim_time)
    style = str(seat.get("style_profile") or "balanced")
    blind_spec = camp.get("blind_spec") if (camp.get("blind_mode") and isinstance(camp.get("blind_spec"), dict)) else None

    name_hints: dict[str, str] = {}
    for row in (sess.get("watchlist") or []):
        if isinstance(row, dict) and (tc := normalize_ts_code(str(row.get("code") or row.get("ts_code") or ""))):
            nm = str(row.get("name") or "").strip()
            if nm:
                name_hints[tc] = nm
            if blind_spec is not None:
                _bm.register_code(blind_spec, tc, nm)
    for pos in (sess.get("positions") or []):
        if isinstance(pos, dict) and (tc := normalize_ts_code(str(pos.get("ts_code") or ""))):
            nm = str(pos.get("name") or "").strip()
            if nm:
                name_hints[tc] = nm
            if blind_spec is not None:
                _bm.register_code(blind_spec, tc, nm)

    market_block: dict[str, Any] = {}
    try:
        ov = panel.get_market_overview(sim_session=uid, compact=True, sim_day=trade_date, sim_time=sim_time)
        ml = ov.get("latest") if (isinstance(ov, dict) and isinstance(ov.get("latest"), dict)) else {}
    except Exception:  # noqa: BLE001
        ml = {}
    if ml:
        br = ml.get("breadth") if isinstance(ml.get("breadth"), dict) else {}
        up_v = br.get("up") if br.get("up") is not None else br.get("advance")
        dn_v = br.get("down") if br.get("down") is not None else br.get("decline")
        cand_mkt = {
            "phase": ml.get("phase"),
            "amv_regime": ml.get("amv_regime"),
            "trend_baseline_ref_pct": ml.get("trend_baseline_ref_pct"),
            "emotion_score": ml.get("emotion_score"),
            "emotion_stage": ml.get("emotion_stage"),
            "panic_state": ml.get("panic_state"),
            "intraday_breadth_mood": ml.get("intraday_breadth_mood"),
            "up": up_v,
            "down": dn_v,
            "limit_up": br.get("limit_up"),
            "limit_down": br.get("limit_down"),
            "zt_count_prev_day": ml.get("zt_count_prev_day"),
            "max_lianban_prev_day": ml.get("max_lianban_prev_day"),
        }
        if any(cand_mkt[k] is not None for k in ("amv_regime", "emotion_score", "panic_state", "up", "down")):
            market_block = {k: v for k, v in cand_mkt.items() if v is not None}

    top_sectors: list[dict[str, Any]] = []
    try:
        sec_doc = panel.get_sector_leaders(top_n=3, style_profile=style, sim_session=uid, compact=True, sim_date=trade_date, sim_time=sim_time)
    except Exception:  # noqa: BLE001
        sec_doc = {}
    if isinstance(sec_doc, dict):
        raw_secs = list((sec_doc.get("mainline_top") or sec_doc.get("intraday_pct_top") or [])[:3])
        if not raw_secs and isinstance((sec_doc.get("latest") or {}).get("top_mainline"), dict):
            raw_secs = [sec_doc["latest"]["top_mainline"]]
        for s in raw_secs:
            if not isinstance(s, dict) or not (s.get("code") or s.get("name")):
                continue
            lds: list[dict[str, Any]] = []
            for ld in (s.get("leaders") or [])[:2]:
                if not isinstance(ld, dict):
                    continue
                lc = normalize_ts_code(str(ld.get("code") or ld.get("ts_code") or ld.get("stock_code") or ld.get("code6") or ""))
                if blind_spec is not None and not lc:
                    continue
                lnm = str(ld.get("name") or ld.get("stock_name") or "").strip()
                if lc and lnm:
                    name_hints.setdefault(lc, lnm)
                ld_row: dict[str, Any] = {"code": lc or str(ld.get("code") or ld.get("code6") or ""), "name": lnm}
                if ld.get("pct") is not None:
                    ld_row["pct"] = _num(ld.get("pct"), 2)
                if ld_row["code"] or ld_row["name"]:
                    lds.append(ld_row)
            s_pct = s.get("pct") if s.get("pct") is not None else s.get("real_pct")
            s_row: dict[str, Any] = {"code": s.get("code") or "", "name": s.get("name") or ""}
            if s.get("grade"):
                s_row["grade"] = s["grade"]
            if s_pct is not None:
                s_row["pct"] = _num(s_pct, 2)
            if s.get("intraday_divergence"):
                s_row["intraday_divergence"] = True
            if lds:
                s_row["leaders"] = lds
            top_sectors.append(s_row)

    explicit_codes: list[str] = []
    for raw_fc in (focus_codes or [])[:6]:
        resolved = _bm.resolve_input_code(blind_spec, str(raw_fc)) if blind_spec is not None else str(raw_fc or "")
        tc = normalize_ts_code(resolved)
        if tc and tc not in explicit_codes:
            explicit_codes.append(tc)
    explicit_set = set(explicit_codes)

    ordered_codes = list(explicit_codes)
    auto_cap = max(4, len(ordered_codes))
    max_total = 6 if explicit_codes else 4

    def _add_auto(raw_c: Any) -> None:
        if len(ordered_codes) >= min(max_total, auto_cap + 2):
            return
        tc = normalize_ts_code(str(raw_c or ""))
        if tc and tc not in ordered_codes and tc not in _PSEUDO_INDEX_CODES:
            ordered_codes.append(tc)

    for ec in (extra_codes or []):
        _add_auto(ec)
    for pos in (sess.get("positions") or []):
        if isinstance(pos, dict):
            _add_auto(pos.get("ts_code"))
    for w in (sess.get("watchlist") or []):
        if len(ordered_codes) >= max_total:
            break
        if isinstance(w, dict):
            _add_auto(w.get("code") or w.get("ts_code"))

    focus_quotes: list[dict[str, Any]] = []
    traced_codes: list[str] = []
    traced_has_bars = False
    for ts in ordered_codes[:6]:
        try:
            brief = panel.get_stock_brief(
                ts, daily_limit=7, include_news=False, compact=True, sections=["bars", "quote5"],
                style_profile=style, sim_session=uid, max_trade_date=sim_d8, sim_date=sim_d8, sim_time=sim_time,
            )
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(brief, dict):
            continue
        q = brief.get("quote") if isinstance(brief.get("quote"), dict) else {}
        db = brief.get("daily_bars") if isinstance(brief.get("daily_bars"), dict) else {}
        vol_is_shares = str(brief.get("bars_vol_unit") or "").lower() in ("shares", "股")
        closed_bars = _parse_pit_closed_bars(db.get("rows"), sim_d8=sim_d8, sim_hm=sim_hm, vol_is_shares=vol_is_shares)
        closed_5 = closed_bars[-5:]
        has_quote = q.get("last") is not None or q.get("pre_close") is not None
        if not has_quote and not closed_5:
            continue

        lows = [float(b["low"]) for b in closed_5 if b.get("low") is not None and float(b["low"]) > 0]
        highs = [float(b["high"]) for b in closed_5 if b.get("high") is not None and float(b["high"]) > 0]
        closes = [float(b["close"]) for b in closed_5 if b.get("close") is not None and float(b["close"]) > 0]
        bid1, bid1_v = _extract_top_level(q.get("bids"))
        ask1, ask1_v = _extract_top_level(q.get("asks"))
        st_q = q.get("stats") if isinstance(q.get("stats"), dict) else {}
        vr = _num(st_q.get("vol_ratio", st_q.get("volume_ratio")), 2)

        fq: dict[str, Any] = {"ts_code": ts}
        if ts in name_hints:
            fq["name"] = name_hints[ts]
        for k_src, k_dst, nd in (
            ("last", "last", 3), ("pre_close", "pre_close", 3), ("change_pct", "change_pct", 2),
            ("high", "high", 3), ("low", "low", 3), ("limit_up", "limit_up", 3), ("limit_down", "limit_down", 3),
        ):
            if (nv := _num(q.get(k_src), nd)) is not None:
                fq[k_dst] = nv
        if bid1 is not None:
            fq["bid1"] = bid1
            if bid1_v is not None:
                fq["bid1_vol"] = int(bid1_v)
        if ask1 is not None:
            fq["ask1"] = ask1
            if ask1_v is not None:
                fq["ask1_vol"] = int(ask1_v)
        if vr is not None:
            fq["vol_ratio"] = vr
        if "fresh" in q:
            fq["fresh"] = bool(q["fresh"])
        if lows:
            fq["support_5d"] = round(min(lows), 3)
        if highs:
            fq["resistance_5d"] = round(max(highs), 3)
        if len(closes) >= 5:
            fq["ma5"] = round(sum(closes[-5:]) / 5.0, 3)
        if (include_5d_bars or ts in explicit_set) and closed_5:
            fq["prev_5d_bars"] = closed_5
        focus_quotes.append(fq)
        traced_codes.append(ts)
        if closed_5:
            traced_has_bars = True
    if traced_codes and tracer is not None and int(session_epoch or 0) > 0 and seat.get("agent_id"):
        secs_tr = ["quote5"] + (["bars"] if traced_has_bars else [])
        tracer.record(str(seat["agent_id"]), int(session_epoch), tool="replay_inline_pulse", ts_codes=traced_codes, sections=secs_tr)

    pulse: dict[str, Any] = {}
    if market_block:
        pulse["market"] = market_block
    if top_sectors:
        pulse["top_sectors"] = top_sectors
    if focus_quotes:
        pulse["focus_quotes"] = focus_quotes
    return pulse or None


def _dojo_daily_bars_to_csv(bars: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [
        ",".join([
            str(b.get("day_index") or ""),
            str(b.get("time") or b.get("day_label") or ""),
            _fmt_csv_val(b.get("open")), _fmt_csv_val(b.get("high")),
            _fmt_csv_val(b.get("low")), _fmt_csv_val(b.get("close")),
            _fmt_csv_val(b.get("volume"), 0),
            _fmt_csv_val(b.get("ma5")), _fmt_csv_val(b.get("ma10")), _fmt_csv_val(b.get("ma20")),
        ])
        for b in bars if isinstance(b, dict)
    ]
    return {"cols": "day_index,time,o,h,l,c,vol,ma5,ma10,ma20", "count": len(rows), "rows": rows}


def _dojo_intraday_bars_to_csv(bars: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [
        ",".join([
            str(b.get("time") or b.get("hhmm") or ""),
            _fmt_csv_val(b.get("open")), _fmt_csv_val(b.get("high")),
            _fmt_csv_val(b.get("low")), _fmt_csv_val(b.get("close")),
            _fmt_csv_val(b.get("volume"), 0),
        ])
        for b in bars if isinstance(b, dict)
    ]
    return {"cols": "time,o,h,l,c,vol", "count": len(rows), "rows": rows}


def compact_dojo_session(session: dict[str, Any] | None, *, stage: str = "step", compact: bool = True) -> dict[str, Any] | None:
    """道场双盲会话分级瘦身：首局给紧凑 CSV 历史窗口，后续步进/下单仅传增量尾部，消除每步 240 根字典 K 线重发。"""
    if not isinstance(session, dict) or not compact:
        return copy.deepcopy(session)
    out = copy.deepcopy(session)
    out["compact"] = True
    if (out.get("multi_stock") or "candidates" in out) and isinstance(out.get("candidates"), list):
        for cand in out["candidates"]:
            if not isinstance(cand, dict) or not isinstance(cand.get("mini_bars"), list):
                continue
            mbs = [b for b in cand["mini_bars"] if isinstance(b, dict)]
            if stage == "start":
                cand["mini_bars"] = [{k: b[k] for k in ("day_index", "day_label", "o", "h", "l", "c", "v") if k in b} for b in mbs]
            else:
                if mbs and "latest_bar" not in cand:
                    cand["latest_bar"] = {k: mbs[-1][k] for k in ("day_index", "day_label", "o", "h", "l", "c", "v") if k in mbs[-1]}
                cand.pop("mini_bars", None)
                cand["mini_bars_omitted"] = True
        return out

    if isinstance(out.get("bars"), list):
        all_bars = [b for b in out["bars"] if isinstance(b, dict)]
        out["bars_total_count"] = len(all_bars)
        if stage == "start":
            win = all_bars[-35:]
            out["bars_csv"] = _dojo_daily_bars_to_csv(win)
            out["bars_truncated"] = len(all_bars) > len(win)
            out["bars"] = all_bars[-5:]
        else:
            out["bars_tail_csv"] = _dojo_daily_bars_to_csv(all_bars[-5:])
            out["bars_truncated"] = len(all_bars) > 5
            out["bars"] = all_bars[-3:]
    if isinstance(out.get("intraday_bars"), list) and out["intraday_bars"]:
        ibars = [b for b in out["intraday_bars"] if isinstance(b, dict)]
        out["intraday_total_count"] = len(ibars)
        if stage == "start":
            out["intraday_bars_csv"] = _dojo_intraday_bars_to_csv(ibars[-30:])
            out["intraday_bars"] = ibars[-3:]
        else:
            out["intraday_tail_csv"] = _dojo_intraday_bars_to_csv(ibars[-10:])
            out["intraday_bars"] = ibars[-2:]
    return out
