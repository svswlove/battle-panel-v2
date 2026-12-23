# -*- coding: utf-8 -*-
"""tools/agent_arena/wake_loop.py · 外置独立盘中哨兵 --loop 调度器（零常驻系统服务，前台运行）。"""
from __future__ import annotations

import argparse
import copy
import datetime as _dt
import json
import logging
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from tools.agent_arena.auth import ArenaError, TokenRedactingFilter
from tools.agent_arena.hana_wake import deliver_bound_session_wake
from tools.agent_arena.nightly_review import is_evening_pulse_window, run_evening_reviews, update_wake_state_atomic
from tools.agent_arena.panel_client import DEFAULT_PANEL_URL, PanelClient, normalize_ts_code
from tools.agent_arena.skill_sync import prepare_seat_skill_before_wake
from tools.agent_arena.storage import (
    ArenaStorage, TZ_SH, atomic_write_json, exclusive_lock, now_sh, read_json_safe, read_jsonl_safe, redact_tokens,
)
from tools.agent_arena.style_profiles import MIN_GLOBAL_COOLDOWN_MIN
from tools.agent_arena.trade_calendar import is_trading_day as _is_trading_day
from tools.agent_arena.wake_context_pack import (
    WAKE_TOKEN_BUDGET, build_tiered_wake_packet, compact_account_brief as _compact_account_brief,
    extract_bars_vols, fit_wake_budget as _fit_wake_budget, inspect_session_rollover, normalize_wake_state,
)
from tools.agent_arena.wake_heartbeat import mark_wake_stopped, record_wake_heartbeat

LOGGER = logging.getLogger("agent_arena.wake_loop")
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
FIXED_PULSES: tuple[tuple[str, str, str], ...] = (
    ("pulse_0900", "09:00", "盘前晨读备战（读隔夜美股/昨晚复盘/早间消息，快模型可调 wait_until_market_time 卡点等 09:25 竞价）"),
    ("pulse_0925", "09:25", "竞价开奖快决（09:25 集合竞价定格，开盘前最后一次短思考拍板）"),
    ("pulse_1230", "12:30", "午间休市整理（复盘上午盘主线结构与午间公告，微调下午哨兵）"),
    ("pulse_1440", "14:40", "尾盘先手终审（T+1 尾盘先手与隔夜仓位风控核查）"),
    ("pulse_2115", "21:15", "晚间深度复盘（结合 21 点后复盘信息/龙虎榜/盘后消息面做全天自省）"),
)
FIXED_PULSE_ID_SET: frozenset[str] = frozenset(pid for pid, _, _ in FIXED_PULSES)


def _now_dt(now: _dt.datetime | None = None) -> _dt.datetime:
    if now is None:
        return now_sh()
    return now.astimezone(TZ_SH) if now.tzinfo is not None else now.replace(tzinfo=TZ_SH)


def is_trading_window(now: _dt.datetime | None = None) -> bool:
    dt = _now_dt(now)
    if not _is_trading_day(dt.date()):
        return False
    hhmm = dt.strftime("%H:%M")
    return ("09:15" <= hhmm <= "11:32") or ("12:58" <= hhmm <= "15:10")


def is_pulse_window(now: _dt.datetime | None = None) -> bool:
    """交易日全天定时脉冲窗口（08:55~23:35，按 A 股交易日历过滤法定休市日）。"""
    dt = _now_dt(now)
    if not _is_trading_day(dt.date()):
        return False
    hhmm = dt.strftime("%H:%M")
    return "08:55" <= hhmm <= "23:35"


def _wake_state_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "wake_state.json"


def _load_wake_state(storage: ArenaStorage, agent_id: str, trade_date: str) -> dict[str, Any]:
    return normalize_wake_state(read_json_safe(_wake_state_path(storage, agent_id), None), trade_date)


def _save_wake_state(storage: ArenaStorage, agent_id: str, state: dict[str, Any]) -> None:
    path = _wake_state_path(storage, agent_id)
    with exclusive_lock(path):
        atomic_write_json(path, state)


def _is_rule_cooled_down(rule: dict[str, Any], state: dict[str, Any], now_dt: _dt.datetime, *, min_cooldown_min: float = 0.0) -> bool:
    last_ts = state.get("fired", {}).get(str(rule.get("rule_id") or ""))
    if not last_ts:
        return True
    rtype = str(rule.get("type") or "").strip().lower()
    raw_cd = float(rule.get("cooldown_min") or 0)
    cd_min = raw_cd if rtype == "schedule_time" else max(raw_cd, float(min_cooldown_min or 0))
    if cd_min <= 0:
        return False
    try:
        prev = _dt.datetime.fromisoformat(str(last_ts))
        prev = prev if prev.tzinfo is not None else prev.replace(tzinfo=TZ_SH)
        return (now_dt - prev).total_seconds() >= cd_min * 60.0
    except ValueError:
        return False


def _is_sell_side_rule(rule: dict[str, Any]) -> bool:
    rtype = str(rule.get("type") or "").strip().lower()
    if str(rule.get("side") or "").strip().upper() == "SELL" or rtype == "price_below":
        return True
    if rtype == "pct_change":
        try:
            return float(rule.get("threshold")) < 0
        except (TypeError, ValueError):
            return False
    return False


def _is_t1_locked(positions: list[dict[str, Any]], ts_code: str) -> bool:
    ts = normalize_ts_code(ts_code)
    for p in positions:
        if isinstance(p, dict) and normalize_ts_code(str(p.get("ts_code") or "")) == ts:
            return int(p.get("qty") or 0) > 0 and int(p.get("available_qty") or 0) == 0
    return False


def _extract_vol_ratio(brief: dict[str, Any]) -> float | None:
    stats = (brief.get("quote") or {}).get("stats") if isinstance(brief.get("quote"), dict) else {}
    if isinstance(stats, dict):
        for k in ("vol_ratio", "volume_ratio", "lb"):
            if stats.get(k) not in (None, ""):
                try:
                    return float(stats[k])
                except (TypeError, ValueError):
                    pass
    vols = extract_bars_vols(brief.get("daily_bars"))
    if len(vols) >= 2 and (avg_prev := sum(vols[:-1]) / len(vols[:-1])) > 0:
        return round(vols[-1] / avg_prev, 3)
    return None


def evaluate_rule(
    rule: dict[str, Any], *, now_dt: _dt.datetime,
    stock_brief: dict[str, Any] | None = None, sector_doc: dict[str, Any] | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    if not rule.get("enabled", True):
        return False, "", {}
    rtype = str(rule.get("type") or "").strip().lower()
    rid, note = str(rule.get("rule_id") or rtype), str(rule.get("note") or "").strip()

    if rtype == "schedule_time":
        at = str(rule.get("at") or "").strip()
        if at and now_dt.strftime("%H:%M") >= at:
            return True, f"定时脉冲 {at} 到达（{note or rid}）", {"schedule_at": at, "now": now_dt.strftime("%H:%M:%S")}
        return False, "", {}

    try:
        thr = float(rule.get("threshold"))
    except (TypeError, ValueError):
        return False, "", {}

    if rtype == "sector_move":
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

    ts = normalize_ts_code(str(rule.get("ts_code") or ""))
    if not ts or not isinstance(stock_brief, dict):
        return False, "", {}
    quote = stock_brief.get("quote") if isinstance(stock_brief.get("quote"), dict) else {}
    latest = stock_brief.get("latest") if isinstance(stock_brief.get("latest"), dict) else {}
    last_px = quote.get("last") if quote.get("last") not in (None, "") else latest.get("last")
    chg_pct = quote.get("change_pct") if quote.get("change_pct") not in (None, "") else latest.get("change_pct")
    snap = {
        "ts_code": ts, "last": last_px, "change_pct": chg_pct,
        "fresh": bool(quote.get("fresh", latest.get("fresh", False))),
        "quote_time": quote.get("quote_time") or latest.get("quote_time"),
        "bid1": (quote.get("bids") or [None])[0], "ask1": (quote.get("asks") or [None])[0],
    }
    if rtype == "price_above" and last_px not in (None, "") and float(last_px) >= thr:
        return True, f"{ts} 现价 {float(last_px):.2f} 突破上沿 {thr:.2f}", snap
    if rtype == "price_below" and last_px not in (None, "") and float(last_px) <= thr:
        return True, f"{ts} 现价 {float(last_px):.2f} 跌破下沿 {thr:.2f}", snap
    if rtype == "pct_change" and chg_pct not in (None, ""):
        cf = float(chg_pct)
        if (thr >= 0 and cf >= thr) or (thr < 0 and cf <= thr):
            return True, f"{ts} 涨跌幅 {cf:+.2f}% 触发阈值 {thr:+.2f}%", snap
    if rtype == "volume_spike" and (vr := _extract_vol_ratio(stock_brief)) is not None and vr >= thr:
        snap["vol_ratio"] = vr
        return True, f"{ts} 放量倍数 {vr:.2f}x >= 阈值 {thr:.2f}x", snap
    return False, "", {}


def build_wake_packet(
    *, seat: dict[str, Any], rule: dict[str, Any], summary: str,
    target_snapshot: dict[str, Any], market_overview: dict[str, Any] | None,
    acct_detail: dict[str, Any] | None, now_dt: _dt.datetime,
    sector_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return build_tiered_wake_packet(
        seat=seat, rules=[rule], summaries=[summary], target_snapshots=[target_snapshot],
        market_overview=market_overview, sector_doc=sector_doc, acct_detail=acct_detail,
        now_dt=now_dt, is_tier_a=(str(rule.get("rule_id") or "") in FIXED_PULSE_ID_SET),
        max_tokens=WAKE_TOKEN_BUDGET,
    )


def _collect_focus_codes(storage: ArenaStorage, aid: str, positions: list[dict[str, Any]]) -> list[str]:
    codes: list[str] = []
    for p in positions:
        if isinstance(p, dict) and (c := normalize_ts_code(str(p.get("ts_code") or ""))):
            codes.append(c)
    for row in read_jsonl_safe(storage.agent_dir(aid) / "journal.jsonl")[-2:]:
        for call in (row.get("tomorrow_calls") or []):
            if isinstance(call, dict) and (c := normalize_ts_code(str(call.get("symbol") or call.get("ts_code") or ""))):
                codes.append(c)
    deb = read_json_safe(storage.agent_dir(aid) / "latest_debrief.json", None)
    if isinstance(deb, dict):
        for fs in (deb.get("focus_stocks") or []):
            tok = str(fs.get("ts_code") or fs.get("code") or "") if isinstance(fs, dict) else str(fs or "").split()[0]
            if c := normalize_ts_code(tok):
                codes.append(c)
    return list(dict.fromkeys(codes))[:6]


def _extract_attach_extras(brief: dict[str, Any], sections: set[str]) -> dict[str, str]:
    extras: dict[str, str] = {}
    if "news" in sections:
        n_items = ((brief.get("news") or {}).get("items") or []) if isinstance(brief.get("news"), dict) else []
        titles = [str(x.get("title") or x.get("title_show") or "")[:36] for x in n_items[-3:] if isinstance(x, dict)]
        if titles:
            extras["news"] = " | ".join(titles)
    if "chips" in sections and isinstance(brief.get("chips"), dict) and brief["chips"].get("asof"):
        ch = brief["chips"]
        extras["chips"] = f"asof={ch.get('asof')} total_v={ch.get('total_v')} max_v={ch.get('max_v')}"
    if "f10" in sections and isinstance(brief.get("f10"), dict):
        f10 = brief["f10"]
        extras["f10"] = f"PE={f10.get('pe_ttm')} PB={f10.get('pb_mrq')} ROE={f10.get('roe')} 板块={f10.get('sector')}"
    return extras


def _is_loopback_url(url: str) -> bool:
    try:
        p = urlparse(str(url or "").strip())
        return p.scheme in ("http", "https") and (p.hostname or "").lower() in LOOPBACK_HOSTS
    except Exception:  # noqa: BLE001
        return False


def deliver_wake(
    seat: dict[str, Any],
    packet: dict[str, Any],
    *,
    allow_cli_transport: bool = False,
    http_post: Any = None,
    bound_deliver_fn: Any = None,
) -> dict[str, Any]:
    bound = seat.get("bound_session")
    transport = str(seat.get("wake_transport") or "inbox_only").strip().lower()
    if isinstance(bound, dict) and bound.get("session_id") and transport in ("bound_session", "inbox_only", "hana_exec"):
        return (bound_deliver_fn or deliver_bound_session_wake)(seat, str(packet.get("wake_prompt") or ""))
    if transport == "bound_session":
        return {"transport": "bound_session", "delivered": False, "reason": "no_bound_session"}
    if transport == "inbox_only":
        return {"transport": "inbox_only", "delivered": True}
    target = seat.get("wake_target")
    payload = redact_tokens({k: packet.get(k) for k in ("id", "rule_id", "summary", "ts_code", "ap", "wake_prompt")} | {
        "agent_id": seat.get("agent_id"), "name": seat.get("name"), "sim_uid": seat.get("sim_uid"),
    })
    if transport in ("webhook", "hana_exec"):
        url = str(target or seat.get("webhook_url") or "").strip()
        if not url:
            return {"transport": transport, "delivered": False, "degraded": "inbox_only", "reason": "missing_wake_target"}
        if not _is_loopback_url(url):
            return {"transport": transport, "delivered": False, "reason": "non_loopback_rejected"}
        try:
            resp = (http_post or httpx.post)(url, json=payload, timeout=5.0)
            code = int(getattr(resp, "status_code", 200))
            return {"transport": transport, "delivered": 200 <= code < 300, "status_code": code}
        except Exception as exc:  # noqa: BLE001
            return {"transport": transport, "delivered": False, "degraded": "inbox_only", "reason": redact_tokens(str(exc))}
    if transport == "cli":
        if not allow_cli_transport:
            return {"transport": "cli", "delivered": False, "reason": "cli_transport_disabled"}
        if not isinstance(target, list) or not target or not all(isinstance(x, str) and x for x in target):
            return {"transport": "cli", "delivered": False, "reason": "invalid_cli_argv"}
        try:
            proc = subprocess.run(target, input=json.dumps(payload, ensure_ascii=False), text=True, capture_output=True, timeout=15, shell=False, check=False)
            return {"transport": "cli", "delivered": proc.returncode == 0, "returncode": proc.returncode}
        except Exception as exc:  # noqa: BLE001
            return {"transport": "cli", "delivered": False, "degraded": "inbox_only", "reason": redact_tokens(str(exc))}
    return {"transport": transport, "delivered": False, "reason": "unknown_transport"}


def _prepare_seat_for_day(storage: ArenaStorage, seat: dict[str, Any], trade_date: str) -> dict[str, Any]:
    if str(seat.get("ap_date") or "") == trade_date:
        return seat

    def _reset(s: dict[str, Any]) -> None:
        s["ap_date"], s["ap_used_today"] = trade_date, 0
        if s.get("status") == "SLEEPING":
            s["status"] = "ONLINE"

    return storage.mutate_seat(seat["agent_id"], _reset)


def _consume_ap(storage: ArenaStorage, agent_id: str, trade_date: str) -> dict[str, Any]:
    def _dec(s: dict[str, Any]) -> None:
        if str(s.get("ap_date") or "") != trade_date:
            s["ap_date"], s["ap_used_today"] = trade_date, 0
        s["ap_used_today"] = int(s.get("ap_used_today") or 0) + 1
        if s["ap_used_today"] >= int(s.get("ap_daily_budget") or 8):
            s["status"] = "SLEEPING"

    return storage.mutate_seat(agent_id, _dec)


def run_once(
    storage: ArenaStorage, panel: PanelClient, *, now: _dt.datetime | None = None,
    force: bool = False, include_fixed_pulses: bool = True, fixed_pulses_cost_ap: bool = False,
    allow_cli_transport: bool = False, http_post: Any = None, bound_deliver_fn: Any = None,
    mode: str = "once", interval_s: float | None = None, persist_heartbeat: bool = True,
) -> dict[str, Any]:
    now_dt = _now_dt(now)
    trade_date = now_dt.strftime("%Y%m%d")
    in_window = is_trading_window(now_dt)
    in_pulse_win = is_pulse_window(now_dt)
    in_evening_win = is_evening_pulse_window(now_dt)
    if not force and not storage.is_arena_enabled():
        res = {"ok": True, "skipped": "arena_disabled", "checked_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "hits": [], "t1_muted": [], "ap_exhausted": []}
        if persist_heartbeat:
            record_wake_heartbeat(storage, now_dt=now_dt, result=res, mode=mode, interval_s=interval_s, trading_window=False)
        return res
    if not force and not in_window and not in_pulse_win and not in_evening_win:
        res = {"ok": True, "skipped": "off_trading_hours", "checked_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "hits": [], "t1_muted": [], "ap_exhausted": []}
        if persist_heartbeat:
            record_wake_heartbeat(storage, now_dt=now_dt, result=res, mode=mode, interval_s=interval_s, trading_window=in_window)
        return res

    active_seats = [
        s for s in storage.list_seats()
        if str(s.get("status") or "") in ("ONLINE", "SLEEPING") and s.get("arena_enabled") is not False
    ]
    if not active_seats:
        res = {"ok": True, "checked_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "seats_checked": 0, "hits": [], "t1_muted": [], "ap_exhausted": []}
        if persist_heartbeat:
            record_wake_heartbeat(storage, now_dt=now_dt, result=res, mode=mode, interval_s=interval_s, trading_window=in_window or in_pulse_win)
        return res

    market_cache: dict[str, Any] | None = None
    sector_cache: dict[str, Any] | None = None
    stock_cache: dict[str, dict[str, Any]] = {}
    hits, t1_muted, ap_exhausted = [], [], []

    def _get_market() -> dict[str, Any]:
        nonlocal market_cache
        if market_cache is None:
            try: market_cache = panel.get_market_overview()
            except ArenaError: market_cache = {}
        return market_cache

    def _get_sector() -> dict[str, Any]:
        nonlocal sector_cache
        if sector_cache is None:
            try: sector_cache = panel.get_sector_leaders(top_n=30)
            except ArenaError: sector_cache = {}
        return sector_cache

    def _get_stock(ts: str) -> dict[str, Any]:
        if ts not in stock_cache:
            try: stock_cache[ts] = panel.get_stock_brief(ts, daily_limit=10, include_news=False)
            except ArenaError: stock_cache[ts] = {}
        return stock_cache[ts]

    for raw_seat in active_seats:
        try:
            acct_detail = panel.get_universe_detail(raw_seat["sim_uid"])
        except ArenaError:
            acct_detail = None
        bs_cur = raw_seat.get("bound_session")
        if isinstance(bs_cur, dict) and str(bs_cur.get("state") or "").upper() == "LOST":
            continue
        seat = _prepare_seat_for_day(storage, raw_seat, trade_date)
        aid = seat["agent_id"]
        ap_is_full = int(seat.get("ap_used_today") or 0) >= int(seat.get("ap_daily_budget") or 8)
        if ap_is_full:
            if seat.get("status") != "SLEEPING":
                storage.mutate_seat(aid, lambda s: s.__setitem__("status", "SLEEPING"))
            ap_exhausted.append(aid)
            if not include_fixed_pulses or fixed_pulses_cost_ap:
                continue

        positions = acct_detail.get("positions_list") if isinstance(acct_detail, dict) and isinstance(acct_detail.get("positions_list"), list) else []

        rules = list(storage.load_wake_rules(aid).get("rules") or [])
        if include_fixed_pulses and (in_window or in_pulse_win or force):
            existing_ids = {str(r.get("rule_id") or "") for r in rules}
            rules.extend(
                {"rule_id": pid, "type": "schedule_time", "at": at, "note": lbl, "enabled": True}
                for pid, at, lbl in FIXED_PULSES
                if pid not in existing_ids and pid != "pulse_2115"
            )

        wstate = _load_wake_state(storage, aid, trade_date)
        matched_items: list[tuple[dict[str, Any], str, dict[str, Any], dict[str, Any] | None, bool, bool]] = []
        for rule in rules:
            rid = str(rule.get("rule_id") or "")
            rtype = str(rule.get("type") or "").strip().lower()
            is_fixed_pulse = rid in FIXED_PULSE_ID_SET
            costs_ap = (not is_fixed_pulse) or bool(fixed_pulses_cost_ap)
            if rtype != "schedule_time" and not (in_window or force):
                continue
            if costs_ap and int(seat.get("ap_used_today") or 0) >= int(seat.get("ap_daily_budget") or 8):
                ap_exhausted.append(aid)
                continue
            if not rule.get("enabled", True) or not _is_rule_cooled_down(rule, wstate, now_dt, min_cooldown_min=float(MIN_GLOBAL_COOLDOWN_MIN)):
                continue
            ts_code = normalize_ts_code(str(rule.get("ts_code") or ""))
            if ts_code and _is_sell_side_rule(rule) and _is_t1_locked(positions, ts_code):
                t1_muted.append({"agent_id": aid, "rule_id": rid, "ts_code": ts_code})
                continue
            brief = _get_stock(ts_code) if ts_code and rtype in ("price_above", "price_below", "pct_change", "volume_spike") else None
            matched, summary, snap = evaluate_rule(rule, now_dt=now_dt, stock_brief=brief, sector_doc=_get_sector() if rtype == "sector_move" else None)
            if matched:
                matched_items.append((rule, summary, snap, brief, is_fixed_pulse, costs_ap))

        if not matched_items:
            continue
        any_fixed = any(x[4] for x in matched_items)
        tick_costs_ap = any(x[5] for x in matched_items)
        m_rules = [x[0] for x in matched_items]
        m_sums = [x[1] for x in matched_items]
        m_snaps = [x[2] for x in matched_items]
        m_rids = [str(r.get("rule_id") or "") for r in m_rules]
        stock_briefs_map: dict[str, dict[str, Any]] = {}
        attach_quotes: list[str] = []
        attach_extras: dict[str, dict[str, str]] = {}
        for r, _, _, br, _, _ in matched_items:
            ts_r = normalize_ts_code(str(r.get("ts_code") or ""))
            if ts_r and isinstance(br, dict) and br:
                stock_briefs_map[ts_r] = br
            for ac in (r.get("attach_codes") or [])[:3]:
                if (ac_n := normalize_ts_code(str(ac))) and (ab := _get_stock(ac_n)):
                    aq = ab.get("quote") if isinstance(ab.get("quote"), dict) else {}
                    apx, apct = aq.get("last"), aq.get("change_pct")
                    ap_s = f"{float(apct):+.2f}%" if isinstance(apct, (int, float)) else "-"
                    attach_quotes.append(f"{ac_n} {apx}({ap_s})")
            a_secs = {str(x).lower() for x in (r.get("attach_sections") or [])}
            if ts_r and a_secs:
                try:
                    ext_b = panel.get_stock_brief(ts_r, daily_limit=5, include_news=("news" in a_secs), compact=True, sections=sorted(a_secs | {"quote"}))
                except (ArenaError, TypeError):
                    ext_b = stock_briefs_map.get(ts_r) or {}
                if ex_d := _extract_attach_extras(ext_b, a_secs):
                    attach_extras[ts_r] = ex_d
        focus_quotes: list[str] = []
        if any_fixed:
            for fc in _collect_focus_codes(storage, aid, positions):
                fb = _get_stock(fc)
                fq = fb.get("quote") if isinstance(fb.get("quote"), dict) else {}
                if fq.get("last") not in (None, ""):
                    fp = f"{float(fq['change_pct']):+.2f}%" if isinstance(fq.get("change_pct"), (int, float)) else "-"
                    focus_quotes.append(f"{fc}:{fq.get('last')}({fp})")

        bs_sid = str((seat.get("bound_session") or {}).get("session_id") or "").strip() if isinstance(seat.get("bound_session"), dict) else ""
        r_tag = "EVENING_DEBRIEF" if "pulse_2115" in m_rids else "LIVE_ARENA"
        skill_note, skill_reloaded = prepare_seat_skill_before_wake(storage, seat, trade_date=trade_date)
        route_loaded = False if skill_reloaded else bool(bs_sid and r_tag in (wstate.get("loaded_routes_for_session") or {}).get(bs_sid, []))
        rollover = inspect_session_rollover(seat) if "pulse_0900" in m_rids else None
        preview_seat = copy.deepcopy(seat)
        if tick_costs_ap:
            preview_seat["ap_used_today"] = int(preview_seat.get("ap_used_today") or 0) + 1
        mkt_ov = _get_market()
        sec_ov = _get_sector() if any_fixed else None
        packet = build_tiered_wake_packet(
            seat=preview_seat, rules=m_rules, summaries=m_sums, target_snapshots=m_snaps,
            market_overview=mkt_ov, sector_doc=sec_ov, acct_detail=acct_detail, now_dt=now_dt,
            stock_briefs=stock_briefs_map, focus_quotes=focus_quotes, attach_quotes=list(dict.fromkeys(attach_quotes)),
            attach_extras=attach_extras, prev_market_snap=wstate.get("last_market_snap") or {},
            route_already_loaded=route_loaded, rollover_info=rollover, is_tier_a=any_fixed,
            max_tokens=WAKE_TOKEN_BUDGET, skill_sync_note=skill_note,
        )
        packet["ap_exempt"] = not tick_costs_ap
        delivery = deliver_wake(seat, packet, allow_cli_transport=allow_cli_transport, http_post=http_post, bound_deliver_fn=bound_deliver_fn)
        if delivery.get("busy"):
            continue
        if delivery.get("session_lost"):
            rec_lost = redact_tokens({"ts": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "rule_id": m_rids[0], "transport": delivery.get("transport"), "delivered": False, "session_id": delivery.get("session_id") or "", "reason": delivery.get("reason") or "bound_session_deleted"})
            def _mark_lost(s: dict[str, Any], r: dict[str, Any] = rec_lost) -> None:
                s["last_wake_delivery"] = r
                if isinstance(s.get("bound_session"), dict): s["bound_session"]["state"] = "LOST"
            storage.mutate_seat(aid, _mark_lost)
            hits.append({"agent_id": aid, "wake_id": packet["id"], "rule_id": packet["rule_id"], "rule_ids": m_rids, "ap_exempt": True, "summary": packet["summary"], "delivery": delivery})
            continue
        if tick_costs_ap:
            seat = _consume_ap(storage, aid, trade_date)
        storage.append_wake_inbox(aid, packet)
        storage.append_event(
            agent_id=aid, sim_uid=seat["sim_uid"], mode="live_paper", session_epoch=int(seat.get("session_epoch") or 0),
            event_type="WAKE_HIT", trade_date=trade_date, sim_time=now_dt.strftime("%H:%M:%S"),
            payload={"wake_id": packet["id"], "rule_id": packet["rule_id"], "rule_ids": m_rids, "coalesced_count": len(m_rids), "rule_type": packet["rule_type"], "ts_code": packet["ts_code"], "sector_code": packet["sector_code"], "summary": packet["summary"], "token_estimate": packet["token_estimate"], "ap_remaining": packet["ap"]["remaining"], "ap_exempt": not tick_costs_ap},
        )
        if delivery.get("transport") != "inbox_only":
            rec = redact_tokens({"ts": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "rule_id": m_rids[0], "transport": delivery.get("transport"), "delivered": bool(delivery.get("delivered")), "session_id": delivery.get("session_id") or "", "reason": delivery.get("reason") or ""})
            storage.mutate_seat(aid, lambda s, r=rec: s.__setitem__("last_wake_delivery", r))
        fired_now = {rid_i: now_dt.isoformat() for rid_i in m_rids}
        in_push = dict(packet.get("inline_pushed") or {})
        ml_now = (mkt_ov or {}).get("latest") if isinstance(mkt_ov, dict) else {}
        mkt_snap = {"emotion_score": ml_now.get("emotion_score"), "breadth": ml_now.get("breadth") or {}}
        delivered_ok = bool(delivery.get("delivered"))
        def _upd_ws(st: dict[str, Any], fp=fired_now, ip=in_push, sid=bs_sid, rt=r_tag, ms=mkt_snap, ok=delivered_ok) -> None:
            st["fired"].update(fp)
            cur_ip = st.setdefault("inline_pushed", {})
            for kc, secs in ip.items():
                cur_ip[kc] = sorted(set(cur_ip.get(kc, []) + list(secs)))
            st["last_market_snap"] = ms
            if ok:
                if sid:
                    cur_lr = st.setdefault("loaded_routes_for_session", {})
                    cur_lr[sid] = sorted(set(cur_lr.get(sid, []) + [rt]))
                st["skill_synced_notice"] = ""
        update_wake_state_atomic(storage, aid, trade_date, _upd_ws)
        one_shot_ids = {str(r.get("rule_id") or "") for r in m_rules if r.get("one_shot") and str(r.get("rule_id") or "") not in FIXED_PULSE_ID_SET}
        if one_shot_ids:
            saved_rules = list(storage.load_wake_rules(aid).get("rules") or [])
            for sr in saved_rules:
                if isinstance(sr, dict) and str(sr.get("rule_id") or "") in one_shot_ids:
                    sr["enabled"] = False
            storage.save_wake_rules(aid, saved_rules)
        hits.append({"agent_id": aid, "wake_id": packet["id"], "rule_id": packet["rule_id"], "rule_ids": m_rids, "coalesced_count": len(m_rids), "ap_exempt": not tick_costs_ap, "summary": packet["summary"], "delivery": delivery})

    if include_fixed_pulses and in_evening_win:
        ev_res = run_evening_reviews(storage, now=now_dt, market_overview=market_cache, bound_deliver_fn=bound_deliver_fn, panel=panel)
        hits.extend(ev_res.get("hits") or [])

    res = {"ok": True, "checked_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "seats_checked": len(active_seats), "hits": hits, "t1_muted": t1_muted, "ap_exhausted": sorted(set(ap_exhausted))}
    if persist_heartbeat:
        record_wake_heartbeat(storage, now_dt=now_dt, result=res, mode=mode, interval_s=interval_s, trading_window=in_window or in_pulse_win)
    return res


def run_loop(
    storage: ArenaStorage, panel: PanelClient, *, interval_s: float = 15.0,
    force: bool = False, include_fixed_pulses: bool = True, allow_cli_transport: bool = False, max_cycles: int = 0,
) -> int:
    sleep_s, cycles = max(2.0, float(interval_s)), 0
    try:
        while True:
            res = run_once(storage, panel, force=force, include_fixed_pulses=include_fixed_pulses, allow_cli_transport=allow_cli_transport, mode="loop", interval_s=sleep_s)
            cycles += 1
            if res.get("hits"):
                LOGGER.info("wake_loop hits=%d cycle=%d", len(res["hits"]), cycles)
            if max_cycles > 0 and cycles >= max_cycles:
                break
            time.sleep(sleep_s)
    except KeyboardInterrupt:
        LOGGER.info("wake_loop stopped by user after %d cycles", cycles)
    finally:
        mark_wake_stopped(storage, now_dt=_now_dt(None))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m tools.agent_arena.wake_loop", description="Agent Arena 外置盘中哨兵调度器")
    p.add_argument("--data-dir", default="")
    p.add_argument("--panel-url", default=DEFAULT_PANEL_URL)
    p.add_argument("--loop", action="store_true")
    p.add_argument("--once", action="store_true")
    p.add_argument("--interval", type=float, default=15.0)
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-fixed-pulses", action="store_true")
    p.add_argument("--allow-cli-transport", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    logging.getLogger().addFilter(TokenRedactingFilter())
    args = _build_parser().parse_args(argv)
    storage, panel = ArenaStorage(base_dir=args.data_dir or None), PanelClient(base_url=args.panel_url)
    try:
        if args.loop and not args.once:
            return run_loop(storage, panel, interval_s=args.interval, force=bool(args.force), include_fixed_pulses=not args.no_fixed_pulses, allow_cli_transport=bool(args.allow_cli_transport))
        res = run_once(storage, panel, force=bool(args.force), include_fixed_pulses=not args.no_fixed_pulses, allow_cli_transport=bool(args.allow_cli_transport))
        print(json.dumps(redact_tokens(res), ensure_ascii=False, indent=2))
        return 0
    finally:
        panel.close()


if __name__ == "__main__":
    sys.exit(main())
