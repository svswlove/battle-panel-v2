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
from tools.agent_arena.panel_client import DEFAULT_PANEL_URL, PanelClient, normalize_ts_code
from tools.agent_arena.storage import (
    ArenaStorage, TZ_SH, atomic_write_json, estimate_tokens,
    exclusive_lock, now_sh, read_json_safe, redact_tokens,
)
from tools.agent_arena.style_profiles import MIN_GLOBAL_COOLDOWN_MIN
from tools.agent_arena.wake_heartbeat import mark_wake_stopped, record_wake_heartbeat

LOGGER = logging.getLogger("agent_arena.wake_loop")
WAKE_TOKEN_BUDGET = 2500
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
FIXED_PULSES: tuple[tuple[str, str, str], ...] = (
    ("pulse_0925", "09:25", "早盘竞价定策"),
    ("pulse_1440", "14:40", "尾盘终审"),
    ("pulse_1505", "15:05", "收盘自省"),
)


def _now_dt(now: _dt.datetime | None = None) -> _dt.datetime:
    if now is None:
        return now_sh()
    return now.astimezone(TZ_SH) if now.tzinfo is not None else now.replace(tzinfo=TZ_SH)


def is_trading_window(now: _dt.datetime | None = None) -> bool:
    dt = _now_dt(now)
    if dt.weekday() >= 5:
        return False
    hhmm = dt.strftime("%H:%M")
    return ("09:15" <= hhmm <= "11:32") or ("12:58" <= hhmm <= "15:10")


def _wake_state_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "wake_state.json"


def _load_wake_state(storage: ArenaStorage, agent_id: str, trade_date: str) -> dict[str, Any]:
    doc = read_json_safe(_wake_state_path(storage, agent_id), None)
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != trade_date:
        return {"trade_date": trade_date, "fired": {}}
    return {"trade_date": trade_date, "fired": dict(doc.get("fired") or {})}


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
    bars = ((brief.get("daily_bars") or {}).get("items") or []) if isinstance(brief.get("daily_bars"), dict) else []
    vols = [float(v) for b in bars[-6:] if isinstance(b, dict) and (v := (b.get("vol") if b.get("vol") is not None else b.get("volume"))) not in (None, "") and float(v) > 0]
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
        rows = [r for b in ("mainline_top", "rank_top") for r in ((sector_doc or {}).get(b) or []) if isinstance(r, dict)]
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


def _compact_account_brief(acct_detail: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(acct_detail, dict):
        return {"available": False, "positions": []}
    uni = acct_detail.get("universe") if isinstance(acct_detail.get("universe"), dict) else {}
    pos = [
        {k: p.get(k) for k in ("ts_code", "name", "qty", "available_qty", "avg_cost", "last_price", "pnl_pct", "stop_loss_1r")}
        for p in (acct_detail.get("positions_list") or [])[:8] if isinstance(p, dict)
    ]
    return {"available": True, "cash": uni.get("cash"), "realized_pnl": uni.get("realized_pnl"), "positions": pos}


def _fit_wake_budget(packet: dict[str, Any], *, max_tokens: int = WAKE_TOKEN_BUDGET) -> dict[str, Any]:
    out = copy.deepcopy(packet)
    if estimate_tokens(out) <= max_tokens:
        out["token_estimate"] = estimate_tokens(out)
        return out
    acct = out.get("account_brief")
    if isinstance(acct, dict) and isinstance(acct.get("positions"), list):
        acct["positions"] = acct["positions"][:4]
    if estimate_tokens(out) > max_tokens:
        if isinstance(out.get("market_latest"), dict):
            ml = out["market_latest"]
            out["market_latest"] = {k: ml.get(k) for k in ("trade_date", "amv_regime", "position_cap_pct", "emotion_score", "panic_state")}
        if isinstance(out.get("target_snapshot"), dict):
            ts = out["target_snapshot"]
            out["target_snapshot"] = {k: ts.get(k) for k in ("ts_code", "sector_code", "last", "change_pct", "pct", "fresh")}
        if isinstance(acct, dict):
            acct["positions"] = []
    wp = str(out.get("wake_prompt") or "")
    while estimate_tokens(out) > max_tokens and len(wp) > 80:
        wp = wp[: max(80, len(wp) - 120)] + "..."
        out["wake_prompt"] = wp
    out["token_estimate"] = estimate_tokens(out)
    return out


def build_wake_packet(
    *, seat: dict[str, Any], rule: dict[str, Any], summary: str,
    target_snapshot: dict[str, Any], market_overview: dict[str, Any] | None,
    acct_detail: dict[str, Any] | None, now_dt: _dt.datetime,
) -> dict[str, Any]:
    aid, name = str(seat.get("agent_id") or ""), str(seat.get("name") or seat.get("agent_id") or "")
    epoch = int(seat.get("session_epoch") or 0)
    ap_budget, ap_used = int(seat.get("ap_daily_budget") or 8), int(seat.get("ap_used_today") or 0)
    ap_rem = max(0, ap_budget - ap_used)
    ml = (market_overview or {}).get("latest") if isinstance(market_overview, dict) else {}
    note = str(rule.get("note") or "").strip()
    wake_prompt = "\n".join([
        f"[Agent Arena 哨兵唤醒] {name} (`{aid}`) · epoch={epoch} · 剩余AP={ap_rem}/{ap_budget}",
        f"- 触发事件: {summary}" + (f"（备注: {note[:80]}）" if note else ""),
        f"- 大盘环境: AMV={ml.get('amv_regime')} 仓位上限={ml.get('position_cap_pct')}% 情绪={ml.get('emotion_score')} 恐慌={ml.get('panic_state')}",
        "- 请先调用 `get_wake_inbox()` 签收战情包，按需核查后决策（买单须带 `stop_loss_1r` + `rejected_candidates`，观望调 `record_pass`）。",
    ])
    raw = {
        "id": f"wk_{int(now_dt.timestamp() * 1000)}_{rule.get('rule_id') or 'hit'}",
        "rule_id": str(rule.get("rule_id") or ""), "rule_type": str(rule.get("type") or ""),
        "ts_code": str(rule.get("ts_code") or target_snapshot.get("ts_code") or ""),
        "sector_code": str(rule.get("sector_code") or target_snapshot.get("sector_code") or ""),
        "summary": summary[:200], "note": note[:120],
        "triggered_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": now_dt.strftime("%Y%m%d"), "sim_time": now_dt.strftime("%H:%M:%S"),
        "session_epoch": epoch, "ap": {"daily_budget": ap_budget, "used_today": ap_used, "remaining": ap_rem},
        "market_latest": copy.deepcopy(ml) if isinstance(ml, dict) else {},
        "target_snapshot": copy.deepcopy(target_snapshot),
        "account_brief": _compact_account_brief(acct_detail),
        "wake_prompt": wake_prompt,
    }
    return _fit_wake_budget(redact_tokens(raw), max_tokens=WAKE_TOKEN_BUDGET)


def _is_loopback_url(url: str) -> bool:
    try:
        p = urlparse(str(url or "").strip())
        return p.scheme in ("http", "https") and (p.hostname or "").lower() in LOOPBACK_HOSTS
    except Exception:  # noqa: BLE001
        return False


def deliver_wake(
    seat: dict[str, Any], packet: dict[str, Any], *, allow_cli_transport: bool = False, http_post: Any = None,
) -> dict[str, Any]:
    transport = str(seat.get("wake_transport") or "inbox_only").strip().lower()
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
    force: bool = False, include_fixed_pulses: bool = True, allow_cli_transport: bool = False, http_post: Any = None,
    mode: str = "once", interval_s: float | None = None, persist_heartbeat: bool = True,
) -> dict[str, Any]:
    now_dt = _now_dt(now)
    trade_date = now_dt.strftime("%Y%m%d")
    in_window = is_trading_window(now_dt)
    if not force and not in_window:
        res = {"ok": True, "skipped": "off_trading_hours", "checked_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "hits": [], "t1_muted": [], "ap_exhausted": []}
        if persist_heartbeat:
            record_wake_heartbeat(storage, now_dt=now_dt, result=res, mode=mode, interval_s=interval_s, trading_window=in_window)
        return res

    active_seats = [s for s in storage.list_seats() if str(s.get("status") or "") in ("ONLINE", "SLEEPING")]
    if not active_seats:
        res = {"ok": True, "checked_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "seats_checked": 0, "hits": [], "t1_muted": [], "ap_exhausted": []}
        if persist_heartbeat:
            record_wake_heartbeat(storage, now_dt=now_dt, result=res, mode=mode, interval_s=interval_s, trading_window=in_window)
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
        seat = _prepare_seat_for_day(storage, raw_seat, trade_date)
        aid = seat["agent_id"]
        if int(seat.get("ap_used_today") or 0) >= int(seat.get("ap_daily_budget") or 8):
            if seat.get("status") != "SLEEPING":
                storage.mutate_seat(aid, lambda s: s.__setitem__("status", "SLEEPING"))
            ap_exhausted.append(aid)
            continue

        try: acct_detail = panel.get_universe_detail(seat["sim_uid"])
        except ArenaError: acct_detail = None
        positions = acct_detail.get("positions_list") if isinstance(acct_detail, dict) and isinstance(acct_detail.get("positions_list"), list) else []

        rules = list(storage.load_wake_rules(aid).get("rules") or [])
        if include_fixed_pulses:
            existing_ids = {str(r.get("rule_id") or "") for r in rules}
            rules.extend(
                {"rule_id": pid, "type": "schedule_time", "at": at, "note": lbl, "enabled": True}
                for pid, at, lbl in FIXED_PULSES
                if pid not in existing_ids
            )

        wstate, dirty = _load_wake_state(storage, aid, trade_date), False
        for rule in rules:
            if int(seat.get("ap_used_today") or 0) >= int(seat.get("ap_daily_budget") or 8):
                ap_exhausted.append(aid)
                break
            rtype = str(rule.get("type") or "").strip().lower()
            if not rule.get("enabled", True) or not _is_rule_cooled_down(rule, wstate, now_dt, min_cooldown_min=float(MIN_GLOBAL_COOLDOWN_MIN)):
                continue
            ts_code = normalize_ts_code(str(rule.get("ts_code") or ""))
            if ts_code and _is_sell_side_rule(rule) and _is_t1_locked(positions, ts_code):
                t1_muted.append({"agent_id": aid, "rule_id": rule.get("rule_id"), "ts_code": ts_code})
                continue

            brief = _get_stock(ts_code) if ts_code and rtype in ("price_above", "price_below", "pct_change", "volume_spike") else None
            matched, summary, snap = evaluate_rule(rule, now_dt=now_dt, stock_brief=brief, sector_doc=_get_sector() if rtype == "sector_move" else None)
            if not matched:
                continue

            seat = _consume_ap(storage, aid, trade_date)
            packet = build_wake_packet(seat=seat, rule=rule, summary=summary, target_snapshot=snap, market_overview=_get_market(), acct_detail=acct_detail, now_dt=now_dt)
            storage.append_wake_inbox(aid, packet)
            storage.append_event(
                agent_id=aid, sim_uid=seat["sim_uid"], mode="live_paper", session_epoch=int(seat.get("session_epoch") or 0),
                event_type="WAKE_HIT", trade_date=trade_date, sim_time=now_dt.strftime("%H:%M:%S"),
                payload={"wake_id": packet["id"], "rule_id": packet["rule_id"], "rule_type": packet["rule_type"], "ts_code": packet["ts_code"], "sector_code": packet["sector_code"], "summary": packet["summary"], "token_estimate": packet["token_estimate"], "ap_remaining": packet["ap"]["remaining"]},
            )
            delivery = deliver_wake(seat, packet, allow_cli_transport=allow_cli_transport, http_post=http_post)
            wstate["fired"][str(rule.get("rule_id") or "")] = now_dt.isoformat()
            dirty = True
            hits.append({"agent_id": aid, "wake_id": packet["id"], "rule_id": packet["rule_id"], "summary": summary, "delivery": delivery})

        if dirty:
            _save_wake_state(storage, aid, wstate)

    res = {"ok": True, "checked_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "seats_checked": len(active_seats), "hits": hits, "t1_muted": t1_muted, "ap_exhausted": sorted(set(ap_exhausted))}
    if persist_heartbeat:
        record_wake_heartbeat(storage, now_dt=now_dt, result=res, mode=mode, interval_s=interval_s, trading_window=in_window)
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
