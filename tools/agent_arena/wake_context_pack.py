# -*- coding: utf-8 -*-
"""tools/agent_arena/wake_context_pack.py · Spec v1.2 Perf：分级唤醒信封、点餐预取、CSV K 线与飞行互斥锁。"""
from __future__ import annotations

import copy, datetime as _dt, threading, time
from pathlib import Path
from typing import Any

from tools.agent_arena.storage import estimate_tokens, read_json_safe, redact_tokens

HANA_WS_COOLDOWN_S = 12.0
SESSION_ROLLOVER_BYTES = 384 * 1024
WAKE_TOKEN_BUDGET = 2500
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT: dict[str, dict[str, Any]] = {}


def _norm_code(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s or "." in s: return s
    d = "".join(ch for ch in s if ch.isdigit())
    if len(d) != 6: return s
    return f"{d}.SH" if d.startswith(("6", "9", "5")) else (f"{d}.BJ" if d.startswith(("4", "8", "92")) else f"{d}.SZ")


def _fmt_num(val: Any, nd: int = 2) -> str:
    if val in (None, ""): return ""
    try: return f"{float(val):.{nd}f}"
    except (TypeError, ValueError): return str(val)


def _fmt_d8(raw: Any) -> str:
    return "".join(ch for ch in str(raw or "") if ch.isdigit())[:8]


def _bar_val(b: dict[str, Any], *keys: str) -> Any:
    return next((b[k] for k in keys if b.get(k) not in (None, "")), None)


# ---------------- 1. 进程级飞行互斥锁 ----------------

def flight_key_for_seat(seat: dict[str, Any] | str) -> str:
    if isinstance(seat, str): return seat.strip()
    bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
    h, sid = str(bs.get("host") or "").strip().lower(), str(bs.get("session_id") or "").strip()
    return f"{h}:{sid}" if (h and sid) else str(seat.get("agent_id") or "").strip().lower()


def is_session_in_flight(seat_or_key: dict[str, Any] | str, *, now_mono: float | None = None) -> tuple[bool, str]:
    key = flight_key_for_seat(seat_or_key)
    if not key: return False, ""
    now_m = time.monotonic() if now_mono is None else float(now_mono)
    with _INFLIGHT_LOCK:
        entry = _INFLIGHT.get(key)
        if not entry: return False, ""
        proc = entry.get("proc")
        if proc is not None:
            if proc.poll() is None: return True, "cli_process_in_flight"
            _INFLIGHT.pop(key, None); return False, ""
        if now_m < float(entry.get("cooldown_until") or 0.0): return True, "hana_ws_cooldown"
        _INFLIGHT.pop(key, None); return False, ""


def mark_cli_in_flight(seat_or_key: dict[str, Any] | str, proc: Any) -> None:
    if key := flight_key_for_seat(seat_or_key):
        with _INFLIGHT_LOCK: _INFLIGHT[key] = {"proc": proc, "started_at": time.monotonic()}


def mark_hana_in_flight(seat_or_key: dict[str, Any] | str, *, cooldown_s: float = HANA_WS_COOLDOWN_S, now_mono: float | None = None) -> None:
    if key := flight_key_for_seat(seat_or_key):
        nm = time.monotonic() if now_mono is None else float(now_mono)
        with _INFLIGHT_LOCK: _INFLIGHT[key] = {"cooldown_until": nm + max(0.0, float(cooldown_s))}


def clear_in_flight(seat_or_key: dict[str, Any] | str | None = None) -> None:
    with _INFLIGHT_LOCK:
        if seat_or_key is None: _INFLIGHT.clear()
        elif key := flight_key_for_seat(seat_or_key): _INFLIGHT.pop(key, None)


# ---------------- 2. 紧凑 CSV K 线 ----------------

def format_daily_bars_compact(bars_series: dict[str, Any] | None) -> dict[str, Any]:
    items = [b for b in ((bars_series or {}).get("items") or []) if isinstance(b, dict)]
    rows, prev_c, last_pct = [], None, None
    for b in items:
        d8 = _fmt_d8(_bar_val(b, "date", "trade_date", "rq", "time_label"))
        o, h, l, c = _bar_val(b, "open", "o"), _bar_val(b, "high", "h"), _bar_val(b, "low", "l"), _bar_val(b, "close", "c")
        vol, pct = _bar_val(b, "vol", "volume"), _bar_val(b, "pct", "change_pct", "pct_chg")
        c_f = float(c) if c not in (None, "") else None
        if pct is None and c_f is not None and prev_c and prev_c > 0: pct = (c_f / prev_c - 1.0) * 100.0
        pct_f = round(float(pct), 2) if pct not in (None, "") else None
        vol_s = str(int(round(float(vol)))) if vol not in (None, "") else ""
        rows.append(f"{d8},{_fmt_num(o)},{_fmt_num(h)},{_fmt_num(l)},{_fmt_num(c)},{_fmt_num(pct_f)},{vol_s}")
        if c_f is not None: prev_c = c_f
        last_pct = pct_f
    raw_lt = (bars_series or {}).get("latest") if isinstance((bars_series or {}).get("latest"), dict) else None
    latest = None
    if raw_lt:
        d8 = _fmt_d8(_bar_val(raw_lt, "date", "trade_date", "rq", "time_label"))
        latest = {"date": d8, "close": raw_lt.get("close", raw_lt.get("c")), "pct": last_pct, "time_label": str(raw_lt.get("time_label") or d8)}
    return {"order": "asc", "cols": "date,o,h,l,c,pct,vol", "rows": rows, "latest": latest}


def extract_bars_vols(daily_bars: dict[str, Any] | None) -> list[float]:
    if not isinstance(daily_bars, dict): return []
    if isinstance(daily_bars.get("rows"), list) and daily_bars["rows"]:
        out: list[float] = []
        for r in daily_bars["rows"][-6:]:
            ps = str(r).split(",")
            if len(ps) >= 7 and ps[6]:
                try:
                    if (fv := float(ps[6])) > 0: out.append(fv)
                except ValueError: pass
        return out
    return [float(v) for b in (daily_bars.get("items") or [])[-6:] if isinstance(b, dict) and (v := _bar_val(b, "vol", "volume")) not in (None, "") and float(v) > 0]


# ---------------- 3. 日切体积水位 & wake_state ----------------

def inspect_session_rollover(seat: dict[str, Any] | None, *, threshold_bytes: int = SESSION_ROLLOVER_BYTES) -> dict[str, Any]:
    bs = (seat or {}).get("bound_session") if isinstance((seat or {}).get("bound_session"), dict) else {}
    sp, thr_kb = str(bs.get("session_path") or "").strip(), max(1, int(threshold_bytes // 1024))
    if not sp: return {"needs_rollover": False, "size_bytes": 0, "size_kb": 0.0, "threshold_kb": thr_kb, "hint": ""}
    try: sz = Path(sp).stat().st_size if Path(sp).is_file() else 0
    except OSError: sz = 0
    kb, needs = round(sz / 1024.0, 1), sz > threshold_bytes
    hint = f"当前会话文件已达 {kb:.1f} KB（>{thr_kb} KB），建议一键新开日度会话跑 arena_resume 轻装接续（≤1,500 tokens，凭 playbooks.json + soul_capsule 满血衔接）。" if needs else ""
    return {"needs_rollover": needs, "size_bytes": sz, "size_kb": kb, "threshold_kb": thr_kb, "hint": hint}


def normalize_wake_state(doc: Any, trade_date: str) -> dict[str, Any]:
    if not isinstance(doc, dict):
        return {"trade_date": trade_date, "fired": {}, "inline_pushed": {}, "loaded_routes_for_session": {}, "last_market_snap": {}, "last_nightly_date8": "", "last_weekly_date8": "", "skill_synced_notice": ""}
    sd = str(doc.get("trade_date") or "") == trade_date
    ri = doc.get("inline_pushed") if (sd and isinstance(doc.get("inline_pushed"), dict)) else {}
    rl = doc.get("loaded_routes_for_session") if (sd and isinstance(doc.get("loaded_routes_for_session"), dict)) else {}
    return {
        "trade_date": trade_date, "fired": dict(doc.get("fired") or {}) if sd else {},
        "inline_pushed": {str(k): list(v) for k, v in ri.items() if isinstance(v, list)},
        "loaded_routes_for_session": {str(k): list(v) for k, v in rl.items() if isinstance(v, list)},
        "last_market_snap": dict(doc.get("last_market_snap") or {}) if (sd and isinstance(doc.get("last_market_snap"), dict)) else {},
        "last_nightly_date8": str(doc.get("last_nightly_date8") or ""), "last_weekly_date8": str(doc.get("last_weekly_date8") or ""),
        "skill_synced_notice": str(doc.get("skill_synced_notice") or "") if sd else "",
    }


def load_inline_pushed_today(storage: Any, agent_id: str, trade_date: str) -> dict[str, list[str]]:
    return normalize_wake_state(read_json_safe(storage.agent_dir(agent_id) / "wake_state.json", None), trade_date)["inline_pushed"]


# ---------------- 4. 分级唤醒信封 ----------------

def compact_account_brief(acct_detail: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(acct_detail, dict): return {"available": False, "positions": []}
    uni = acct_detail.get("universe") if isinstance(acct_detail.get("universe"), dict) else {}
    pos = [{k: p.get(k) for k in ("ts_code", "name", "qty", "available_qty", "t1_locked_qty", "avg_cost", "last_price", "pnl_pct", "stop_loss_1r")} for p in (acct_detail.get("positions_list") or [])[:8] if isinstance(p, dict)]
    return {"available": True, "cash": uni.get("cash"), "realized_pnl": uni.get("realized_pnl"), "positions": pos}


def fit_wake_budget(packet: dict[str, Any], *, max_tokens: int = WAKE_TOKEN_BUDGET) -> dict[str, Any]:
    out = copy.deepcopy(packet)
    if estimate_tokens(out) <= max_tokens:
        out["token_estimate"] = estimate_tokens(out); return out
    acct = out.get("account_brief")
    if isinstance(acct, dict) and isinstance(acct.get("positions"), list): acct["positions"] = acct["positions"][:4]
    if estimate_tokens(out) > max_tokens:
        if isinstance(out.get("market_latest"), dict):
            ml = out["market_latest"]
            out["market_latest"] = {k: ml.get(k) for k in ("trade_date", "amv_regime", "trend_baseline_ref_pct", "position_cap_pct", "emotion_score", "panic_state")}
        if isinstance(out.get("target_snapshot"), dict):
            ts = out["target_snapshot"]
            out["target_snapshot"] = {k: ts.get(k) for k in ("ts_code", "sector_code", "last", "change_pct", "pct", "fresh")}
        if isinstance(acct, dict): acct["positions"] = []
    wp = str(out.get("wake_prompt") or "")
    while estimate_tokens(out) > max_tokens and len(wp) > 80:
        wp = wp[: max(80, len(wp) - 120)] + "..."; out["wake_prompt"] = wp
    out["token_estimate"] = estimate_tokens(out)
    return out


def _macro_3tier(ml: dict[str, Any], sector_doc: dict[str, Any] | None) -> str:
    if isinstance(sector_doc, dict) and (m3 := (sector_doc.get("latest") or {}).get("mkt_state3")): return str(m3)
    reg, emo = str(ml.get("amv_regime") or ""), ml.get("emotion_score")
    if reg in ("多", "进攻", "BULL") or (isinstance(emo, (int, float)) and emo >= 60): return "偏暖进攻"
    return "冰冷防守" if (reg in ("空", "防守", "BEAR") or (isinstance(emo, (int, float)) and emo <= 30)) else "震荡分化"


def _fmt_levels(levels: Any, n: int = 3) -> str:
    parts = [f"{lv.get('price')}/{lv.get('vol', lv.get('volume', ''))}" if isinstance(lv, dict) else f"{lv[0]}/{lv[1]}" for lv in (levels or [])[:n] if isinstance(lv, dict) or (isinstance(lv, (list, tuple)) and len(lv) >= 2)]
    return " ".join(parts) or "-"


def _extract_vr(brief: dict[str, Any]) -> float | None:
    st = (brief.get("quote") or {}).get("stats") if isinstance(brief.get("quote"), dict) else {}
    if isinstance(st, dict):
        for k in ("vol_ratio", "volume_ratio", "lb"):
            if st.get(k) not in (None, ""):
                try: return float(st[k])
                except (TypeError, ValueError): pass
    vols = extract_bars_vols(brief.get("daily_bars"))
    return round(vols[-1] / avg, 2) if (len(vols) >= 2 and (avg := sum(vols[:-1]) / len(vols[:-1])) > 0) else None


def _fmt_stock_line(
    ts: str, brief: dict[str, Any] | None, *, include_5d: bool = True,
    extra: dict[str, Any] | None = None, now_dt: _dt.datetime | None = None,
) -> tuple[list[str], list[str]]:
    if not isinstance(brief, dict) or not brief: return [f"  - {ts}: 暂无实时快照"], ["quote"]
    q = brief.get("quote") if isinstance(brief.get("quote"), dict) else {}
    lt = brief.get("latest") if isinstance(brief.get("latest"), dict) else {}
    if q.get("quote_kind") == "breadth_index" or brief.get("quote_kind") == "breadth_index" or ts in ("880005.SH", "880006.SH"):
        br_i = q.get("breadth") or brief.get("breadth") or {}
        if ts == "880005.SH":
            b_txt = f"上涨={br_i.get('up')} 下跌={br_i.get('down')} 平盘={br_i.get('flat')} 总家数={br_i.get('total')}" if br_i.get("up") is not None else "竞价未定格/统计暂空"
        else:
            b_txt = f"涨停={br_i.get('limit_up')} 跌停={br_i.get('limit_down')}" if br_i.get("limit_up") is not None else "竞价未定格/统计暂空"
        return [f"  - {ts}(宽度统计指数): {b_txt} 时点={br_i.get('asof') or q.get('asof') or '-'}"], ["quote"]
    q_fresh = q.get("fresh")
    last = q.get("last") if ("last" in q) else lt.get("last")
    pct = q.get("change_pct") if ("change_pct" in q) else lt.get("change_pct")
    pct_s = f"{float(pct):+.2f}%" if isinstance(pct, (int, float)) else "-"
    sec = ((brief.get("f10") or {}).get("sector") if isinstance(brief.get("f10"), dict) else "") or ""
    if last is None and q_fresh is False:
        st_vol = (q.get("stats") or {}).get("total_vol") if isinstance(q.get("stats"), dict) else None
        lines = [f"  - {ts}: 今日未开盘/竞价中(价=None, pre_close={q.get('pre_close') or '-'}, 已成交={st_vol if st_vol is not None else '-'}手)" + (f" 板块 {sec}" if sec else "")]
    else:
        stale_tag = "(非实时)" if q_fresh is False else ""
        lines = [f"  - {ts}: 现价 {last}{stale_tag}({pct_s}) 高/低 {q.get('high')}/{q.get('low')} 涨跌停 {q.get('limit_up')}/{q.get('limit_down')} 量比 {_extract_vr(brief) or '-'}" + (f" 板块 {sec}" if sec else "")]
    if q.get("bids") or q.get("asks"): lines.append(f"    买1-3: {_fmt_levels(q.get('bids'))} | 卖1-3: {_fmt_levels(q.get('asks'))}")
    secs = ["quote"]
    if include_5d:
        db = brief.get("daily_bars") if isinstance(brief.get("daily_bars"), dict) else {}
        rows = list(db.get("rows") if isinstance(db.get("rows"), list) else (format_daily_bars_compact(db).get("rows") or []))
        today_d8 = now_dt.strftime("%Y%m%d") if now_dt else ""
        is_unclosed = bool(now_dt and now_dt.weekday() < 5 and now_dt.strftime("%H:%M") < "15:00")
        vol_is_shares = str(brief.get("bars_vol_unit") or "").lower() in ("shares", "股")
        clean_rows: list[str] = []
        anchor_d8 = ""
        for r in rows:
            ps = str(r).split(",")
            rd8 = _fmt_d8(ps[0]) if ps else ""
            if is_unclosed and today_d8 and rd8 >= today_d8:
                continue
            if len(ps) >= 7 and ps[6] and vol_is_shares:
                try: ps[6] = str(int(round(float(ps[6]) / 100.0)))
                except ValueError: pass
            if rd8: anchor_d8 = rd8
            clean_rows.append(",".join(ps))
        if clean_rows:
            v_lbl = "v手" if vol_is_shares else "v"
            qfq_tag = f"qfq_base={anchor_d8}," if anchor_d8 else "qfq,"
            lines.append(f"    近5日日线CSV({qfq_tag}d,o,h,l,c,pct,{v_lbl}): " + " ; ".join(clean_rows[-5:]))
            secs.append("bars")
    for sk, sv in (extra or {}).items():
        if sv: lines.append(f"    [{sk}] {sv}"); secs.append(sk)
    return lines, secs


def build_tiered_wake_packet(
    *, seat: dict[str, Any], rules: list[dict[str, Any]], summaries: list[str], target_snapshots: list[dict[str, Any]],
    market_overview: dict[str, Any] | None, sector_doc: dict[str, Any] | None = None, acct_detail: dict[str, Any] | None = None,
    now_dt: _dt.datetime, stock_briefs: dict[str, dict[str, Any]] | None = None, focus_quotes: list[str] | None = None,
    attach_quotes: list[str] | None = None, attach_extras: dict[str, dict[str, str]] | None = None,
    prev_market_snap: dict[str, Any] | None = None, route_already_loaded: bool = False,
    rollover_info: dict[str, Any] | None = None, is_tier_a: bool = False, max_tokens: int = WAKE_TOKEN_BUDGET,
    skill_sync_note: str = "",
) -> dict[str, Any]:
    aid, name = str(seat.get("agent_id") or ""), str(seat.get("name") or seat.get("agent_id") or "")
    epoch, ap_b, ap_u = int(seat.get("session_epoch") or 0), int(seat.get("ap_daily_budget") or 8), int(seat.get("ap_used_today") or 0)
    ap_rem = max(0, ap_b - ap_u)
    ml = (market_overview or {}).get("latest") if isinstance(market_overview, dict) else {}
    skill_dir = str(seat.get("skill_dir") or f".agents/skills/agent-arena-{aid}").strip()
    rule0 = rules[0] if rules else {"rule_id": "hit", "type": "price_above"}
    rids = [str(r.get("rule_id") or "") for r in rules]
    r_tag, r_ref = ("EVENING_DEBRIEF", "evening-debrief.md") if "pulse_2115" in rids else ("LIVE_ARENA", "live-arena.md")
    route_line = "- [本会话已加载盘中规约，严禁重读本地 SKILL.md / references 文件]" if route_already_loaded else f"- 渐进式技能路标: 按需读取本地 `{skill_dir}/SKILL.md`、`{skill_dir}/references/{r_ref}` 与 `{skill_dir}/seat_profile.md`（切勿写全局置顶记忆），用同目录 `scripts/arena_client.py` 执行。"
    if skill_sync_note: route_line = f"{route_line}\n- {skill_sync_note}"
    br = ml.get("breadth") if isinstance(ml.get("breadth"), dict) else {}
    adv, dec, emo_s = br.get("advance", br.get("up")), br.get("decline", br.get("down")), ml.get("emotion_score")
    today_d8_w, hm_w = now_dt.strftime("%Y%m%d"), now_dt.strftime("%H:%M")
    emo_lag_tag = "(昨收)" if ml.get("emotion_is_prev_close") else ""
    br_d8 = _fmt_d8(br.get("asof") or ml.get("trade_date"))
    br_lag_tag = "(昨收)" if ((adv is not None or dec is not None) and ((br_d8 and br_d8 < today_d8_w) or (hm_w < "09:30" and ml.get("amv_stale")))) else ""
    stale_sfx = f"（⚠ AMV快照滞后于 {ml.get('asof')}）" if ml.get("amv_stale") else ""
    lb_sfx = f" 昨涨停={ml['zt_count_prev_day']}/最高{ml.get('max_lianban_prev_day') or '-'}板" if ml.get("zt_count_prev_day") is not None else ""
    macro3 = _macro_3tier(ml, sector_doc)
    uni = ((acct_detail or {}).get("universe") or {}) if isinstance(acct_detail, dict) else {}
    cash, positions = uni.get("cash"), ((acct_detail or {}).get("positions_list") if isinstance(acct_detail, dict) else [])
    inline_pushed: dict[str, list[str]] = {}
    briefs = stock_briefs or {}

    if is_tier_a:
        lines = [
            f"[ROUTE:{r_tag}] [Agent Arena 定时脉冲全景包] {name} (`{aid}`) · epoch={epoch} · 剩余AP={ap_rem}/{ap_b}",
            route_line, f"- 触发: {' | '.join(summaries[:4])}",
            f"- 大盘气象: [{macro3}] AMV={ml.get('amv_regime')} 情绪={emo_s}/{ml.get('emotion_stage') or '-'}{emo_lag_tag} 涨跌={adv or '-'}/{dec or '-'}{br_lag_tag} 恐慌={ml.get('panic_state')}{lb_sfx}{stale_sfx}",
        ]
        if secs := ((sector_doc or {}).get("mainline_top") or (sector_doc or {}).get("intraday_pct_top") or [])[:5]:
            s_rows = []
            for s in secs:
                g_raw = s.get("grade") or "-"
                g_lbl = f"评级{g_raw}(多日趋势·今日分歧)" if s.get("intraday_divergence") else (f"评级{g_raw}(多日)" if g_raw != "-" else "-")
                p_val = s.get("pct", s.get("real_pct", "-"))
                sibs = [str(x.get("name") or "") for x in (s.get("folded_siblings") or [])[:2] if isinstance(x, dict) and x.get("name")]
                sib_s = f"(同链:{','.join(sibs)})" if sibs else ""
                ld_s = " ".join(f"{x.get('name') or x.get('code6')}({x.get('pct', '-')}%)" for x in (s.get("leaders") or [])[:2] if isinstance(x, dict)) or "-"
                s_rows.append(f"{s.get('code') or ''}/{s.get('name') or ''}{sib_s}|{g_lbl}|今日{p_val}%|{ld_s}")
            lines.append("- 主线Top5: " + " ; ".join(s_rows))
        eq = ((acct_detail or {}).get("summary") or {}).get("equity") if isinstance(acct_detail, dict) else None
        mv = sum(float(p.get("market_value") or (int(p.get("qty") or 0) * float(p.get("last_price") or p.get("avg_cost") or 0))) for p in (positions or []) if isinstance(p, dict))
        pos_pct = f"{mv / float(eq) * 100:.1f}%" if eq and float(eq) > 0 else "-"
        p_txt = ", ".join(f"{p.get('ts_code')}(量{p.get('qty')}/可卖{p.get('available_qty')}/锁{p.get('t1_locked_qty', 0)}/浮盈{p.get('pnl_pct', '-')}%/1R:{p.get('stop_loss_1r', '-')})" for p in (positions or [])[:6] if isinstance(p, dict)) or "空仓"
        pend_n = len((uni.get("pending_orders") or []) if isinstance(uni, dict) else [])
        all_conds = (uni.get("cond_orders") or []) if isinstance(uni, dict) else []
        cond_n = sum(1 for c in all_conds if isinstance(c, dict) and str(c.get("status") or "").upper() == "ACTIVE")
        q_t1_n = sum(1 for c in all_conds if isinstance(c, dict) and str(c.get("status") or "").upper() == "QUEUED_T1")
        cond_lbl = f"{cond_n}(+预挂T1:{q_t1_n})" if q_t1_n > 0 else f"{cond_n}"
        lines.append(f"- 账本: 现金={cash} 总仓={pos_pct} 挂单={pend_n} 活跃条件单={cond_lbl} | 持仓: {p_txt}")
        if focus_quotes: lines.append("- 焦点现价: " + " ; ".join(focus_quotes[:6]))
        for r, sn in zip(rules, target_snapshots):
            if (ts_r := _norm_code(r.get("ts_code") or sn.get("ts_code") or "")) and ts_r in briefs:
                sl_lines, sl_secs = _fmt_stock_line(ts_r, briefs[ts_r], include_5d=False, extra=(attach_extras or {}).get(ts_r), now_dt=now_dt)
                lines.extend(sl_lines); inline_pushed[ts_r] = sorted(set(inline_pushed.get(ts_r, []) + sl_secs))
        if attach_quotes:
            lines.append("- 关联标的: " + " ; ".join(attach_quotes[:6]))
            for aq in attach_quotes[:6]:
                if aq.strip() and (ac := _norm_code(aq.split()[0])): inline_pushed.setdefault(ac, ["quote"])
        if rollover_info and rollover_info.get("needs_rollover") and "pulse_0900" in rids: lines.append(f"- [日切轻装提醒] {rollover_info.get('hint')}")
        lines.append("- [盘中快决模式] 上方已内联全景底座（免调 resume），核对后直接调 place_order / manage_cond_order / record_pass；T+1已解锁持仓硬止损优先用 manage_cond_order 0-Token 托管。本轮最终文字回复严控 ≤ 60 字。")
    else:
        prev_emo = (prev_market_snap or {}).get("emotion_score")
        delta = f"({'↑' if emo_s > prev_emo else ('↓' if emo_s < prev_emo else '→')}{emo_s - prev_emo:+.1f})" if (isinstance(emo_s, (int, float)) and isinstance(prev_emo, (int, float))) else ""
        first_ts = _norm_code(rule0.get("ts_code") or (target_snapshots[0].get("ts_code") if target_snapshots else ""))
        p_hit = next((p for p in (positions or []) if isinstance(p, dict) and _norm_code(p.get("ts_code")) == first_ts), {}) if first_ts else {}
        eq = ((acct_detail or {}).get("summary") or {}).get("equity") if isinstance(acct_detail, dict) else cash
        px_ref = (briefs.get(first_ts, {}).get("quote") or {}).get("last") if first_ts else None
        lot_hint = f"{max(0, min(int(float(cash) // (float(px_ref) * 100.0)) * 100, int((float(eq or cash) * 0.01) // (float(px_ref) * 4.0)) * 100))}股(1%R/4%止损参考)" if (px_ref and float(px_ref) > 0 and cash not in (None, "")) else "-"
        lines = [
            f"[ROUTE:{r_tag}] [Agent Arena 哨兵靶向包] {name} (`{aid}`) · epoch={epoch} · 剩余AP={ap_rem}/{ap_b}" + (f" · 合并{len(rules)}条" if len(rules) > 1 else ""),
            route_line, f"- 温差: [{macro3}] 情绪={emo_s}{emo_lag_tag}{delta} 涨跌={adv or '-'}/{dec or '-'}{br_lag_tag}{stale_sfx}",
            f"- 资金试算: 可用={cash} {first_ts or '目标'}持仓={p_hit.get('qty', 0)}/可卖={p_hit.get('available_qty', 0)} 整手上限参考={lot_hint}",
        ]
        for r, sm, sn in zip(rules, summaries, target_snapshots):
            lines.append(f"- 触发[{r.get('rule_id')}]: {sm}" + (f"（{str(r.get('note')).strip()[:60]}）" if str(r.get("note") or "").strip() else ""))
            if ts_r := _norm_code(r.get("ts_code") or sn.get("ts_code") or ""):
                sl_lines, sl_secs = _fmt_stock_line(ts_r, briefs.get(ts_r), include_5d=True, extra=(attach_extras or {}).get(ts_r), now_dt=now_dt)
                lines.extend(sl_lines); inline_pushed[ts_r] = sorted(set(inline_pushed.get(ts_r, []) + sl_secs))
        if attach_quotes:
            lines.append("- 关联标的: " + " ; ".join(attach_quotes[:6]))
            for aq in attach_quotes[:6]:
                if aq.strip() and (ac := _norm_code(aq.split()[0])): inline_pushed.setdefault(ac, ["quote"])
        lines.append("- [盘中快决模式] 上方已内联最新盘口与5日K线（免调 resume、免先调 get_stock_brief），核对后直接 1 步调用 place_order / manage_cond_order / record_pass。本轮最终文字回复严控 ≤ 60 字。")

    raw = {
        "id": f"wk_{int(now_dt.timestamp() * 1000)}_{rule0.get('rule_id') or 'hit'}",
        "rule_id": str(rule0.get("rule_id") or ""), "rule_ids": rids, "coalesced_count": len(rules),
        "rule_type": str(rule0.get("type") or ""),
        "ts_code": str(rule0.get("ts_code") or (target_snapshots[0].get("ts_code") if target_snapshots else "") or ""),
        "sector_code": str(rule0.get("sector_code") or (target_snapshots[0].get("sector_code") if target_snapshots else "") or ""),
        "summary": " | ".join(summaries)[:200], "note": str(rule0.get("note") or "")[:120],
        "triggered_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "trade_date": now_dt.strftime("%Y%m%d"), "sim_time": now_dt.strftime("%H:%M:%S"),
        "session_epoch": epoch, "ap": {"daily_budget": ap_b, "used_today": ap_u, "remaining": ap_rem},
        "market_latest": copy.deepcopy(ml) if isinstance(ml, dict) else {},
        "target_snapshot": copy.deepcopy(target_snapshots[0] if target_snapshots else {}),
        "account_brief": compact_account_brief(acct_detail), "inline_pushed": inline_pushed, "wake_prompt": "\n".join(lines),
    }
    return fit_wake_budget(redact_tokens(raw), max_tokens=max_tokens)


# ---------------- 5. 拖拽陪看 4 行紧凑截面 ----------------

def format_companion_stock_snapshot(brief: dict[str, Any] | None, *, sector_doc: dict[str, Any] | None = None, holdings_line: str = "") -> str:
    if not isinstance(brief, dict): return ""
    q = brief.get("quote") if isinstance(brief.get("quote"), dict) else {}
    last, pct = q.get("last"), q.get("change_pct")
    if last in (None, ""): return ""
    pct_s = f" ({float(pct):+.2f}%)" if isinstance(pct, (int, float)) else ""
    l1 = f"现价 {last}{pct_s} 高/低 {q.get('high')}/{q.get('low')} 买1/卖1 {_fmt_levels(q.get('bids'), 1)}/{_fmt_levels(q.get('asks'), 1)} 量比 {_extract_vr(brief) or '-'}"
    db = brief.get("daily_bars") if isinstance(brief.get("daily_bars"), dict) else {}
    rows = db.get("rows") if isinstance(db.get("rows"), list) else format_daily_bars_compact(db).get("rows") or []
    highs, lows = [], []
    for r in rows[-5:]:
        ps = str(r).split(",")
        if len(ps) >= 5:
            try:
                if ps[2]: highs.append(float(ps[2]))
                if ps[3]: lows.append(float(ps[3]))
            except ValueError: pass
    l2 = f"近5日区间: 支撑 {min(lows):.2f} / 压力 {max(highs):.2f}" if (highs and lows) else "近5日区间: 暂无日线"
    sec_name = ((brief.get("f10") or {}).get("sector") if isinstance(brief.get("f10"), dict) else "") or ""
    sec_pct = next((f" ({s.get('pct', s.get('real_pct', '-'))}%)" for s in ((sector_doc or {}).get("mainline_top") or []) + ((sector_doc or {}).get("intraday_pct_top") or []) if sec_name and isinstance(s, dict) and sec_name in str(s.get("name") or "")), "")
    return "\n".join([l1, l2, f"所属板块: {sec_name or '未标注'}{sec_pct}", f"持仓: {holdings_line}" if holdings_line else "持仓: 空仓"])
