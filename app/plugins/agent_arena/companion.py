# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/companion.py · 全站悬浮陪伴小玩偶 6 态实时聚合与原会话陪看入队（零 import tools.*，经 contract 原子写盘）。"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any

from app.core.contract import append_jsonl_line, atomic_write_json_file, exclusive_lock
from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_ALPHA = load_sibling_module(__file__, __package__ or "", "agent_arena", "pick_alpha")
_STYLE = load_sibling_module(__file__, __package__ or "", "agent_arena", "sentinel_style")
_MOOD = load_sibling_module(__file__, __package__ or "", "agent_arena", "companion_mood")
_SKINS = load_sibling_module(__file__, __package__ or "", "agent_arena", "skin_packs")

_COMP_CACHE_LOCK = threading.Lock()
_STATE_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
_PX_CACHE: dict[tuple[int, str, str], tuple[float, float]] = {}
_EV_LINE_CACHE: dict[str, tuple[int, int, int]] = {}
_STATE_CACHE_TTL_S = 2.0
_PX_CACHE_TTL_S = 30.0


def _count_lines_incremental(path: Path, fallback: int) -> int:
    try:
        st = path.stat()
    except OSError:
        return fallback
    key, size, mtime = str(path), int(st.st_size), int(st.st_mtime_ns)
    with _COMP_CACHE_LOCK:
        prev = _EV_LINE_CACHE.get(key)
    if prev is not None and prev[0] == size and prev[1] == mtime:
        return prev[2]
    try:
        with open(path, "rb") as f:
            if prev is not None and size >= prev[0]:
                f.seek(prev[0])
                cnt = prev[2] + f.read().count(b"\n")
            else:
                cnt = f.read().count(b"\n")
    except OSError:
        return fallback
    with _COMP_CACHE_LOCK:
        if len(_EV_LINE_CACHE) > 128:
            _EV_LINE_CACHE.clear()
        _EV_LINE_CACHE[key] = (size, mtime, cnt)
    return cnt


def invalidate_companion_cache(base_dir: Path | str | None = None) -> None:
    prefix = str(base_dir or "")
    with _COMP_CACHE_LOCK:
        if not prefix:
            _STATE_CACHE.clear()
        else:
            for k in [k for k in _STATE_CACHE if k[0] == prefix]:
                _STATE_CACHE.pop(k, None)

VALID_PROMPT_KINDS: tuple[str, ...] = ("watch_together", "eval_1r", "market_overview", "custom", "campaign_wake")
PROMPT_ROUTES: tuple[str, ...] = ("DAILY_COMPANION", "LIVE_ARENA", "EXAM_CAMPAIGN", "EVENING_DEBRIEF")
_TERMINAL_ASK_STATUSES: frozenset[str] = frozenset({"ANSWERED", "FAILED", "LOST", "TIMEOUT"})


def route_for_prompt_kind(prompt_kind: str) -> str:
    return "EXAM_CAMPAIGN" if str(prompt_kind or "").strip().lower() == "campaign_wake" else "DAILY_COMPANION"
_CODE6_RE = re.compile(r"^(\d{6})(?:\.(SH|SZ|BJ))?$", re.IGNORECASE)
_FIXED_PULSE_IDS: frozenset[str] = frozenset({"pulse_0900", "pulse_0925", "pulse_1230", "pulse_1440", "pulse_2115"})
POSE_META: dict[str, tuple[str, str]] = {"SESSION_LOST": ("⚠️", "会话待接续"), "THINKING": ("🧠", "思考看盘中"), "ALERT_ACTION": ("⚡", "异动刚出手"), "POSITION_GUARD": ("🛡️", "持仓盯防中"), "SNIPER_WATCH": ("🔭", "盘中蹲草中"), "SLEEPING": ("💤", "安静陪伴中")}


def is_arena_enabled(store: Any) -> bool:
    reg_p = Path(store.base_dir) / "registry.json"
    doc = _STORE.read_json_safe(reg_p, None)
    return bool(doc.get("arena_enabled", True)) if isinstance(doc, dict) else True


def set_arena_enabled(store: Any, enabled: bool) -> dict[str, Any]:
    reg_p = Path(store.base_dir) / "registry.json"
    flag = bool(enabled)
    with exclusive_lock(reg_p):
        doc = _STORE.read_json_safe(reg_p, None)
        if not isinstance(doc, dict):
            doc = {"schema_version": 1, "agents": {}}
        doc["arena_enabled"] = flag
        doc["updated_at"] = _STORE.now_str()
        atomic_write_json_file(reg_p, doc, indent=2)
    invalidate_companion_cache(store.base_dir)
    return {"ok": True, "arena_enabled": flag}


def is_seat_desktop_enabled(seat: dict[str, Any] | None) -> bool:
    if not isinstance(seat, dict):
        return False
    if "desktop_enabled" not in seat:
        return True
    return bool(seat.get("desktop_enabled"))


def set_seat_desktop_enabled(store: Any, agent_id: str, enabled: bool) -> dict[str, Any]:
    aid = _STORE.validate_agent_id(agent_id)
    flag = bool(enabled)
    reg_p = Path(store.base_dir) / "registry.json"
    with exclusive_lock(reg_p):
        doc = _STORE.read_json_safe(reg_p, None)
        agents = doc.get("agents") if isinstance(doc, dict) else None
        if not isinstance(agents, dict) or aid not in agents:
            raise KeyError(f"席位不存在: {aid}")
        agents[aid]["desktop_enabled"] = flag
        agents[aid]["updated_at"] = _STORE.now_str()
        doc["updated_at"] = _STORE.now_str()
        atomic_write_json_file(reg_p, doc, indent=2)
    return {"ok": True, "agent_id": aid, "desktop_enabled": flag, "seat": store.get_seat(aid)}


def is_valid_stock_code(raw: Any) -> bool:
    return bool(_CODE6_RE.fullmatch(str(raw or "").strip()))


def normalize_stock_code(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return ""
    m = _CODE6_RE.fullmatch(s)
    if not m:
        return ""
    d6, suf = m.group(1), m.group(2)
    if suf:
        return f"{d6}.{suf.upper()}"
    if d6.startswith("92") or d6[0] in ("4", "8"):
        return f"{d6}.BJ"
    return f"{d6}.SH" if d6[0] in ("6", "5", "9") else f"{d6}.SZ"


def _resolve_active_replay(store: Any, seat: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(seat, dict):
        return None
    act_uid = str(seat.get("active_replay_uid") or "").strip()
    if not act_uid:
        return None
    aid = str(seat.get("agent_id") or "").strip().lower()
    cdoc = (store.load_replay_campaigns(aid).get("campaigns") or {}).get(act_uid) if aid else None
    if isinstance(cdoc, dict) and str(cdoc.get("status") or "ACTIVE").upper() != "ACTIVE":
        return None
    return {
        "replay_uid": act_uid,
        "blind_mode": bool(cdoc.get("blind_mode", False)) if isinstance(cdoc, dict) else False,
        "name": str((cdoc or {}).get("name") or "全景模拟战役")[:48],
    }


def companion_queue_path(store: Any) -> Path:
    return Path(store.base_dir) / "companion_queue.jsonl"


def companion_status_path(store: Any, agent_id: str) -> Path:
    return store.agent_dir(agent_id) / "companion_status.json"


def latest_debrief_path(store: Any, agent_id: str) -> Path:
    return store.agent_dir(agent_id) / "latest_debrief.json"


def _fmt_focus_chip(x: Any) -> str:
    if isinstance(x, dict):
        c, n = str(x.get("ts_code") or x.get("code") or "").strip(), str(x.get("name") or x.get("stock_name") or "").strip()
        return (n if (n and c and c in n) else f"{n} {c}".strip())[:32]
    s = str(x or "").strip()
    if s.startswith("{") and ("'ts_code'" in s or "'name'" in s or '"ts_code"' in s):
        m_c, m_n = re.search(r"\d{6}(?:\.(?:SH|SZ|BJ))?", s), re.search(r"['\"]name['\"]\s*:\s*['\"]([^'\"]+)", s)
        if m_c or m_n:
            return f"{m_n.group(1) if m_n else ''} {m_c.group(0) if m_c else ''}".strip()[:32]
    return s[:32]


def _compact_debrief(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict): return None
    summary = str(raw.get("summary") or "").replace("\r\n", "\n").strip()
    headline = str(raw.get("headline") or "").strip()[:60]
    if not summary and not headline: return None
    lines = [re.sub(r"^[#>\s]+", "", ln).strip() for ln in (summary or headline).splitlines() if ln.strip()]
    clean = "\n".join(lines[:3])
    if len(clean) > 220: clean = clean[:219].rstrip(" ，,;；:：") + "…"
    kind = "weekly_review" if str(raw.get("kind") or "").strip().lower() == "weekly_review" else "nightly_review"
    focus = [v for x in (raw.get("focus_stocks") or []) if (v := _fmt_focus_chip(x))][:2]
    details = str(raw.get("details") or "").strip()[:1200]
    return {"kind": kind, "kind_label": "周度复盘" if kind == "weekly_review" else "晚间简报", "trade_date": str(raw.get("trade_date") or "")[:12], "headline": headline or lines[0][:60], "summary": clean, "details": details, "playbook_version": raw.get("playbook_version"), "focus_stocks": focus, "continuation_hook": str(raw.get("continuation_hook") or "如需深聊，请在你的专属绑定会话里继续。")[:80], "updated_at": str(raw.get("updated_at") or "")[:19]}


def _parse_dt(ts_str: Any) -> _dt.datetime | None:
    if not (raw := str(ts_str or "").strip()): return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try: return _dt.datetime.strptime(raw[:19], fmt).replace(tzinfo=_STORE.TZ_SH)
        except ValueError: pass
    return None


def _is_market_open_clock(dt: _dt.datetime) -> bool:
    return dt.weekday() < 5 and (("09:15" <= (hm := dt.strftime("%H:%M")) <= "11:32") or ("12:58" <= hm <= "15:10"))


def _format_event_bubble(seq: int, ev: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    et = str(ev.get("event_type") or "").upper()
    pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
    code = normalize_stock_code(pl.get("ts_code") or "")
    sname = _ALPHA.stock_name_of(code, names) if code else ""
    thought = str(pl.get("thought") or pl.get("thesis") or pl.get("summary") or pl.get("reason") or pl.get("message") or "").strip()
    side = str(pl.get("side") or "").upper()
    base = {"seq": seq, "event_type": et, "ts": str(ev.get("ts") or ""), "sim_time": str(ev.get("sim_time") or "")[:5], "ts_code": code, "stock_name": sname}
    if et in ("ORDER_SUBMIT", "ORDER_FILL"):
        act = "买入" if side == "BUY" else ("卖出" if side == "SELL" else "出手")
        px = pl.get("price") or ((pl.get("execution") or {}).get("price") if isinstance(pl.get("execution"), dict) else "")
        head = f"{act} {sname or code}" + (f" @ {px}" if px else "")
        return {**base, "icon": "⚡", "kind_label": act, "tone": "up" if side == "BUY" else "down", "text": (f"{head}：{thought}" if thought else head)[:140]}
    if et == "ORDER_PASS":
        txt = f"观察放弃 {sname or code}：{thought}" if (code and thought) else (thought or f"按兵不动 {sname or code}").strip()
        return {**base, "icon": "🛑", "kind_label": "放弃出手", "tone": "warn", "text": txt[:140]}
    if et == "WAKE_HIT":
        rlbl = _STYLE.RULE_TYPE_CN.get(str(pl.get("rule_type") or ""), "哨兵异动")
        return {**base, "icon": "📡", "kind_label": rlbl, "tone": "warn", "text": (thought or f"{sname or code} 触发{rlbl}")[:140]}
    if et == "TOOL_SCAN":
        tool = str(pl.get("tool") or "行情侦查")
        return {**base, "icon": "🧠", "kind_label": "研判中", "tone": "accent", "text": (thought or (f"正在查看 {sname or code} ({tool})" if code else f"正在执行 {tool}"))[:140]}
    if et in ("NIGHTLY_REVIEW", "WEEKLY_REVIEW"):
        is_wk = et == "WEEKLY_REVIEW"
        return {**base, "icon": "🗂️" if is_wk else "🌙", "kind_label": "周度复盘" if is_wk else "晚间复盘", "tone": "accent", "text": (thought or ("周日 21:00 周度总结与清理" if is_wk else "晚 21:00 复盘与次日计划"))[:140]}
    return {**base, "icon": "👀", "kind_label": "陪看", "tone": "accent", "text": (thought or "收到陪看召唤")[:140]}


def _build_single_companion(
    ctx: Any, store: Any, seat: dict[str, Any], *, names: dict[str, str],
    norm_cur: str, cur_name: str, hb: Any, cur_dt: _dt.datetime,
    today_d8: str, sim_base_dir: Path | None, clash: Any,
) -> dict[str, Any]:
    aid = seat["agent_id"]
    is_streaming, hb_off_hours, gw_online, gw_hb_at = False, None, False, ""
    if isinstance(hb, dict):
        gw_hb_at = str(hb.get("last_heartbeat_at") or "")
        hb_dt = _parse_dt(gw_hb_at)
        hb_fresh = hb_dt is not None and abs((cur_dt - hb_dt).total_seconds()) <= 75.0
        gw_online = hb_fresh and str(hb.get("status") or "").upper() != "STOPPED"
        ag_hb = (hb.get("per_agent") or {}).get(aid) if isinstance(hb.get("per_agent"), dict) else None
        if isinstance(ag_hb, dict) and bool(ag_hb.get("is_streaming")):
            st_dt = _parse_dt(ag_hb.get("streaming_updated_at") or gw_hb_at)
            if st_dt is None or abs((cur_dt - st_dt).total_seconds()) <= 45.0:
                is_streaming = True
        if hb_fresh and str(hb.get("trade_date") or "") == today_d8:
            if str(hb.get("status") or "").upper() == "OFF_HOURS":
                hb_off_hours = True
            elif "trading_window" in hb:
                hb_off_hours = not bool(hb.get("trading_window"))

    gw_hint = "" if gw_online else "伴侣网关 (:8819) 未运行，请启动 python -m tools.agent_arena serve --port 8819（桌面版会随主面板按需自动拉起）"
    off_hours = (not _is_market_open_clock(cur_dt)) if hb_off_hours is None else hb_off_hours
    raw_events = store.read_events(aid, limit=160)
    live_events = [(idx + 1, e) for idx, e in enumerate(raw_events) if str(e.get("mode") or "live_paper") == "live_paper"]
    ev_path = store.events_path(aid)
    ev_total_lines = _count_lines_incremental(ev_path, len(raw_events)) if ev_path.is_file() else 0
    seq_base = max(0, ev_total_lines - len(raw_events))
    event_seq = (seq_base + live_events[-1][0]) if live_events else 0

    rules = [r for r in store.load_wake_rules(aid) if isinstance(r, dict) and r.get("enabled", True)]
    sniper_rules = [r for r in rules if str(r.get("rule_id") or "") not in _FIXED_PULSE_IDS and str(r.get("type") or "") != "schedule_time"]
    watch_stocks = [{"rule_id": str(r.get("rule_id") or ""), "ts_code": (rc := normalize_stock_code(r.get("ts_code") or "")), "name": _ALPHA.stock_name_of(rc, names) if rc else str(r.get("sector_code") or "盘中异动"), "rule_label": _STYLE.RULE_TYPE_CN.get(str(r.get("type") or ""), "盘中哨兵"), "threshold": r.get("threshold")} for r in sniper_rules[:8]]

    acct = _ALPHA.read_sim_account(seat["sim_uid"], sim_base_dir=sim_base_dir)
    positions = list(acct.get("positions") or []) if isinstance(acct, dict) else []
    if positions and ctx is not None:
        now_m, ctx_id = time.monotonic(), id(ctx)
        missing_pairs: list[tuple[str, str]] = []
        cached_px: dict[str, float] = {}
        with _COMP_CACHE_LOCK:
            for p in positions:
                pc = str(p.get("ts_code") or "")
                hit = _PX_CACHE.get((ctx_id, pc, today_d8))
                if hit is not None and (now_m - hit[0]) <= _PX_CACHE_TTL_S:
                    cached_px[pc] = hit[1]
                elif pc:
                    missing_pairs.append((pc, today_d8))
        if missing_pairs:
            _, fresh_px = _ALPHA._resolve_prices(ctx, missing_pairs)
            with _COMP_CACHE_LOCK:
                if len(_PX_CACHE) > 256:
                    _PX_CACHE.clear()
                for pc, px in fresh_px.items():
                    if px and px > 0:
                        _PX_CACHE[(ctx_id, pc, today_d8)] = (now_m, float(px))
                        cached_px[pc] = float(px)
        for p in positions:
            if (live_p := cached_px.get(str(p.get("ts_code") or ""))) and live_p > 0:
                p["last_price"] = round(live_p, 3)

    near_1r: list[dict[str, Any]] = []
    for p in positions:
        sl, lp = p.get("stop_loss_1r"), p.get("last_price")
        if isinstance(sl, (int, float)) and sl > 0 and isinstance(lp, (int, float)) and lp > 0:
            dist_pct = round(((float(lp) - float(sl)) / float(lp)) * 100.0, 2)
            if dist_pct <= 1.5:
                near_1r.append({"ts_code": p["ts_code"], "name": _ALPHA.stock_name_of(p["ts_code"], names) or p.get("name") or p["ts_code"], "last_price": lp, "stop_loss_1r": sl, "dist_1r_pct": dist_pct, "pnl_pct": p.get("pnl_pct") or 0.0})
    ret_pct = float(acct.get("return_pct") or 0.0) if isinstance(acct, dict) else 0.0

    last_ask = _STORE.read_json_safe(companion_status_path(store, aid), None)
    last_ask = {k: v for k, v in last_ask.items() if k != "exam_prompt"} if isinstance(last_ask, dict) else None
    debrief = _compact_debrief(_STORE.read_json_safe(latest_debrief_path(store, aid), None))
    ask_waiting, ask_terminal, ask_done_dt = False, False, None
    if last_ask is not None:
        ask_st = str(last_ask.get("status") or "").upper()
        ask_terminal = ask_st in _TERMINAL_ASK_STATUSES
        ask_dt = _parse_dt(last_ask.get("updated_at") or last_ask.get("queued_at"))
        ask_age = abs((cur_dt - ask_dt).total_seconds()) if ask_dt is not None else 999.0
        if ask_terminal:
            ask_done_dt = _parse_dt(last_ask.get("answered_at") or last_ask.get("updated_at"))
        else:
            ask_waiting = (ask_st in ("QUEUED", "BUSY_RETRY") and ask_age <= 75.0) or (
                ask_st == "DELIVERED" and (is_streaming or ask_age <= 25.0) and ask_age <= 95.0
            )

    latest_bubble, recent_scan, recent_alert = None, False, False
    for seq, ev in reversed(live_events[-16:]):
        et = str(ev.get("event_type") or "").upper()
        if et in ("WAKE_HIT", "ORDER_SUBMIT", "ORDER_FILL", "ORDER_PASS", "TOOL_SCAN", "COMPANION_ASK", "NIGHTLY_REVIEW", "WEEKLY_REVIEW"):
            latest_bubble = _format_event_bubble(seq, ev, names)
            ev_dt = _parse_dt(ev.get("ts"))
            age_s = abs((cur_dt - ev_dt).total_seconds()) if ev_dt is not None else 9999.0
            scan_settled = ask_terminal and (not is_streaming) and (ask_done_dt is None or (ev_dt is not None and ev_dt <= ask_done_dt))
            recent_scan = (et == "TOOL_SCAN" and age_s <= 35.0) and not scan_settled
            recent_alert = et in ("WAKE_HIT", "ORDER_SUBMIT", "ORDER_FILL", "ORDER_PASS", "NIGHTLY_REVIEW", "WEEKLY_REVIEW") and age_s <= 120.0
            break

    bs_state = str((seat.get("bound_session") or {}).get("state") or (seat.get("session_binding") or {}).get("state") or "").upper()
    ap = seat.get("ap") if isinstance(seat.get("ap"), dict) else {"daily_budget": 8, "used_today": 0, "remaining": 8}
    ap_rem = int(ap.get("remaining") if ap.get("remaining") is not None else 8)
    status = str(seat.get("status") or "")

    if bs_state == "LOST":
        pose_state, submode = "SESSION_LOST", "lost"
    elif is_streaming or ask_waiting or recent_scan:
        pose_state, submode = "THINKING", ("streaming" if is_streaming else ("ask_pending" if ask_waiting else "tool_scan"))
    elif recent_alert:
        pose_state, submode = "ALERT_ACTION", str((latest_bubble or {}).get("event_type") or "WAKE_HIT").lower()
    elif status != "PAUSED" and (near_1r or ret_pct >= 2.0):
        pose_state, submode = "POSITION_GUARD", ("near_1r" if near_1r else "profit_proud")
    elif status == "ONLINE" and ap_rem > 0 and len(rules) > 0 and not off_hours:
        pose_state, submode = "SNIPER_WATCH", "watching"
    else:
        pose_state, submode = "SLEEPING", ("paused" if status == "PAUSED" else ("ap_zero" if ap_rem <= 0 else "off_hours"))

    emoji, label = POSE_META[pose_state]
    mood = _MOOD.derive_pet_mood(seat, acct, live_events, now_dt=cur_dt)
    cur_pos = next((p for p in positions if normalize_stock_code(p.get("ts_code")) == norm_cur), None) if norm_cur else None
    cur_sniper = any(w.get("ts_code") == norm_cur for w in watch_stocks) if norm_cur else False
    return {
        "pose_state": pose_state, "pose_submode": submode, "pose_emoji": emoji, "pose_label": label,
        "is_streaming": is_streaming, "off_hours": off_hours, "ap": ap, "session_binding": seat.get("session_binding"),
        "gateway_online": gw_online, "gateway_heartbeat_at": gw_hb_at, "gateway_hint": gw_hint,
        "sniper_summary": {"active_count": len(sniper_rules), "total_enabled_rules": len(rules), "watch_stocks": watch_stocks},
        "guard_summary": {
            "near_1r": near_1r, "return_pct": round(ret_pct, 2), "position_count": len(positions),
            "positions": [{"ts_code": c, "pnl_pct": p.get("pnl_pct")} for p in positions if (c := normalize_stock_code(p.get("ts_code")))],
        },
        "event_seq": event_seq, "latest_bubble": latest_bubble, "last_ask": last_ask, "debrief": debrief,
        "mood": mood, "clash": clash, "active_replay": _resolve_active_replay(store, seat),
        "session_rollover": _MOOD.inspect_session_rollover(seat),
        "current_stock": {"ts_code": norm_cur, "name": cur_name, "in_positions": cur_pos is not None, "position": cur_pos, "in_sniper": cur_sniper} if norm_cur else None,
    }


def build_companion_state(
    ctx: Any, store: Any, *, agent_id: str = "", current_code: str = "",
    sim_base_dir: Path | None = None, now_dt: _dt.datetime | None = None,
) -> dict[str, Any]:
    req_id = str(agent_id or "").strip().lower()
    norm_cur = normalize_stock_code(current_code)
    cache_key = (str(store.base_dir), req_id, norm_cur)
    if now_dt is None and sim_base_dir is None:
        now_m = time.monotonic()
        with _COMP_CACHE_LOCK:
            hit = _STATE_CACHE.get(cache_key)
            if hit is not None and (now_m - hit[0]) <= _STATE_CACHE_TTL_S:
                return hit[1]

    cur_dt = now_dt or _STORE.now_sh()
    today_d8 = cur_dt.strftime("%Y%m%d")
    seats = store.list_seats()
    for s in seats:
        s["desktop_enabled"] = is_seat_desktop_enabled(s)
    seat = next((s for s in seats if s["agent_id"] == req_id), None) if req_id else None
    if seat is None and seats:
        seat = next((s for s in seats if s.get("status") == "ONLINE"), None) or seats[0]
    seat_briefs = [
        {k: s.get(k) for k in ("agent_id", "name", "status", "theme_color", "theme_color_label", "chibi_skin", "avatar", "ap", "session_binding", "desktop_enabled", "active_replay_uid")}
        for s in seats
    ]
    arena_on = is_arena_enabled(store)
    skin_packs = _SKINS.public_skin_packs_summary(store)
    if seat is None:
        out_empty = {"ok": True, "arena_enabled": arena_on, "has_seats": False, "seats": [], "desktop_pets": [], "active_agent_id": "", "seat": None, "companion": None, "skin_packs": skin_packs}
        if now_dt is None and sim_base_dir is None:
            with _COMP_CACHE_LOCK:
                _STATE_CACHE[cache_key] = (time.monotonic(), out_empty)
        return out_empty

    names = _ALPHA.load_stock_names(ctx)
    cur_name = _ALPHA.stock_name_of(norm_cur, names) if norm_cur else ""
    hb = _STORE.read_json_safe(Path(store.base_dir) / "wake_heartbeat.json", None)
    clash = _MOOD.derive_multi_pet_clash(store, seats, current_code=norm_cur, stock_name=cur_name, sim_base_dir=sim_base_dir)

    companion = _build_single_companion(
        ctx, store, seat, names=names, norm_cur=norm_cur, cur_name=cur_name,
        hb=hb, cur_dt=cur_dt, today_d8=today_d8, sim_base_dir=sim_base_dir, clash=clash,
    )
    desktop_pets: list[dict[str, Any]] = []
    for s in seats:
        if not s.get("desktop_enabled", True):
            continue
        c_data = companion if s["agent_id"] == seat["agent_id"] else _build_single_companion(
            ctx, store, s, names=names, norm_cur=norm_cur, cur_name=cur_name,
            hb=hb, cur_dt=cur_dt, today_d8=today_d8, sim_base_dir=sim_base_dir, clash=clash,
        )
        desktop_pets.append({"agent_id": s["agent_id"], "seat": s, "companion": c_data})
    out = {
        "ok": True, "arena_enabled": arena_on, "has_seats": True, "seats": seat_briefs,
        "desktop_pets": desktop_pets, "active_agent_id": seat["agent_id"], "seat": seat, "companion": companion,
        "gateway_online": bool(companion.get("gateway_online")), "skin_packs": skin_packs,
    }
    if now_dt is None and sim_base_dir is None:
        with _COMP_CACHE_LOCK:
            if len(_STATE_CACHE) > 64:
                _STATE_CACHE.clear()
            _STATE_CACHE[cache_key] = (time.monotonic(), out)
    return out


def enqueue_companion_ask(
    store: Any, agent_id: str, *, ts_code: str = "", stock_name: str = "",
    prompt_kind: str = "watch_together", message: str = "", ctx: Any = None,
) -> dict[str, Any]:
    seat = store.get_seat(agent_id)
    if seat is None:
        raise KeyError(f"席位不存在: {agent_id}")
    aid, status = seat["agent_id"], str(seat.get("status") or "")
    if status == "PAUSED":
        raise ValueError("当前席位正处于休战省流状态，请先恢复参战后再喊它陪看")
    if status == "PENDING_CHECKIN":
        raise ValueError("当前席位尚未完成首次报到，请先粘贴邀请函入场")

    bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
    sb = seat.get("session_binding") if isinstance(seat.get("session_binding"), dict) else {}
    if str(bs.get("state") or sb.get("state") or "").upper() == "LOST":
        raise ValueError("原绑定看盘会话已失效，请点击小玩偶复制接续指令换新会话")
    if not str(bs.get("session_id") or sb.get("session_id") or "").strip():
        raise ValueError("当前席位尚未锁定专属看盘会话，请先执行一次报到或接续指令")

    kind = str(prompt_kind or "watch_together").strip().lower()
    if kind not in VALID_PROMPT_KINDS:
        raise ValueError(f"不支持的 prompt_kind: {prompt_kind!r}")

    if _resolve_active_replay(store, seat) is not None:
        raise ValueError("当前席位正在进行全景模拟战役，请先完赛或归档后再召唤实盘陪看，防止场外泄题")

    raw_ts = str(ts_code or "").strip()
    if raw_ts and not is_valid_stock_code(raw_ts):
        raise ValueError(f"无效的股票代码: {raw_ts[:24]}（仅支持6位沪深北证券代码，聊大盘/板块/快讯请留空代码）")

    norm_code = normalize_stock_code(raw_ts)
    if kind in ("watch_together", "eval_1r") and not norm_code:
        raise ValueError("未检测到有效股票代码，请先打开 K 线或将股票拖拽投喂给桌宠")

    names = _ALPHA.load_stock_names(ctx) if ctx is not None else {}
    clean_name = str(stock_name or "").strip()[:48] or (_ALPHA.stock_name_of(norm_code, names) if norm_code else "")
    if clean_name == norm_code:
        clean_name = ""
    target_lbl = f"{norm_code} {clean_name}".strip() if norm_code else "当前大盘与持仓"

    clean_msg = str(message or "").strip()[:280]
    if not clean_msg:
        if kind == "eval_1r":
            clean_msg = f"帮我评估 {target_lbl} 当前是否有舒服的买点或加减仓点，若出手 1R 止损防线设在哪里最合理？"
        elif kind == "watch_together":
            clean_msg = f"陪我一起看看 {target_lbl} 当前盘面、分时承接与主线地位，说说你的真实判断。"
        elif kind == "market_overview":
            clean_msg = "结合当前大盘环境、涨跌广度与主线冷暖，聊聊整体仓位上限建议、当前持仓去留态度与下一步盯盘扳机（说干脆人话，仅基于真实数据与持仓，切勿凭空编造具体个股）。"
        else:
            raise ValueError("请输入想和宠物探讨的内容")

    now_s = _STORE.now_str()
    st_path = companion_status_path(store, aid)
    prev_st = _STORE.read_json_safe(st_path, None)
    if isinstance(prev_st, dict) and str(prev_st.get("status") or "").upper() in ("QUEUED", "BUSY_RETRY"):
        prev_dt = _parse_dt(prev_st.get("queued_at") or prev_st.get("updated_at"))
        same_req = (
            str(prev_st.get("ts_code") or "") == norm_code
            and str(prev_st.get("prompt_kind") or "") == kind
            and str(prev_st.get("message") or "") == clean_msg
        )
        if same_req and prev_dt is not None and abs((_STORE.now_sh() - prev_dt).total_seconds()) <= 4.0:
            return {"ok": True, "agent_id": aid, "request": prev_st, "deduped": True}

    req_id = f"cask_{int(time.time() * 1000)}_{secrets.token_hex(3)}"
    q_item = {
        "req_id": req_id, "agent_id": aid, "seat_name": seat.get("name") or aid,
        "ts_code": norm_code, "stock_name": clean_name, "prompt_kind": kind,
        "prompt_route": route_for_prompt_kind(kind),
        "message": clean_msg, "ap_exempt": True, "status": "QUEUED",
        "retry_count": 0, "queued_at": now_s, "updated_at": now_s,
    }
    q_path = companion_queue_path(store)
    with exclusive_lock(q_path):
        append_jsonl_line(q_path, json.dumps(q_item, ensure_ascii=False))

    st_doc = {**q_item, "feedback": "已排入原绑定会话直连队列，1.5s 内唤醒思考…"}
    with exclusive_lock(st_path):
        atomic_write_json_file(st_path, st_doc, indent=2)

    store.append_event(seat, "COMPANION_ASK", {"req_id": req_id, "ts_code": norm_code, "stock_name": clean_name, "prompt_kind": kind, "message": clean_msg, "ap_exempt": True})
    invalidate_companion_cache(store.base_dir)
    return {"ok": True, "agent_id": aid, "request": st_doc}


_VERIFIED_BIND_SOURCES: frozenset[str] = frozenset({"bind_tag", "manual"})


def evaluate_wake_eligibility(store: Any, seat: dict[str, Any]) -> dict[str, Any]:
    """统一评估席位是否可自动入队唤醒（默认拒绝未验证绑定，杜绝界面假绿灯）。"""
    aid = str(seat.get("agent_id") or "").strip().lower()
    status = str(seat.get("status") or "")
    bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
    sb = seat.get("session_binding") if isinstance(seat.get("session_binding"), dict) else {}
    bs_state = str(bs.get("state") or sb.get("state") or "").upper()
    sid = str(bs.get("session_id") or sb.get("session_id") or "").strip()
    bind_src = str(bs.get("binding_source") or sb.get("binding_source") or "legacy_unverified").strip().lower()
    raw_enabled = bs.get("auto_wake_enabled") if "auto_wake_enabled" in bs else sb.get("auto_wake_enabled")
    auto_on = raw_enabled if isinstance(raw_enabled, bool) else (bind_src in _VERIFIED_BIND_SOURCES)

    if not is_arena_enabled(store):
        return {"eligible": False, "wake_status": "ARENA_DISABLED", "reason_code": "ARENA_DISABLED", "wake_label": "🔇 桌宠陪伴已关闭（复制指令或先开启陪伴）"}
    if status == "PAUSED":
        return {"eligible": False, "wake_status": "PAUSED", "reason_code": "PAUSED", "wake_label": "⏸ 休战省流中（复制指令或先恢复参战）"}
    if status == "PENDING_CHECKIN":
        return {"eligible": False, "wake_status": "PENDING_CHECKIN", "reason_code": "PENDING_CHECKIN", "wake_label": "⏳ 待首次报到（请先执行邀请函）"}
    if bs_state == "LOST":
        return {"eligible": False, "wake_status": "SESSION_LOST", "reason_code": "BINDING_LOST", "wake_label": "⚠️ 会话待接续（请复制指令到新会话）"}
    if not sid:
        return {"eligible": False, "wake_status": "MANUAL_COPY", "reason_code": "UNBOUND", "wake_label": "📋 未绑定会话（请复制开考指令发送）"}
    for other in store.list_seats() or []:
        if not isinstance(other, dict):
            continue
        oaid = str(other.get("agent_id") or "").strip().lower()
        if not oaid or oaid == aid or str(other.get("status") or "") == "PAUSED":
            continue
        obs = other.get("bound_session") if isinstance(other.get("bound_session"), dict) else {}
        if str(obs.get("state") or "BOUND").upper() != "LOST" and str(obs.get("session_id") or "").strip() == sid:
            return {"eligible": False, "wake_status": "COLLISION", "reason_code": "COLLISION", "wake_label": f"⚠️ 专属会话与席位 {oaid} 冲突（请重新绑定）"}
    if bind_src not in _VERIFIED_BIND_SOURCES:
        return {"eligible": False, "wake_status": "BINDING_UNVERIFIED", "reason_code": "BINDING_UNVERIFIED", "wake_label": "🟡 当前绑定非专属会话（请用 ARENA-BIND 握手或手动开启）"}
    if not auto_on:
        return {"eligible": False, "wake_status": "WAKE_DISABLED", "reason_code": "WAKE_DISABLED", "wake_label": "⚪ 已关闭自动唤醒（点击复制开考指令）"}
    return {"eligible": True, "wake_status": "QUEUED", "reason_code": "OK", "wake_label": "🟢 已入队唤醒专属会话（1.5s 内入场）"}


def enqueue_campaign_wake(
    store: Any, seat: dict[str, Any], *, exam_prompt: str, title: str = "", blind_mode: bool = False, campaign_days: int = 5,
) -> dict[str, Any]:
    aid = str(seat.get("agent_id") or "").strip().lower()
    elig = evaluate_wake_eligibility(store, seat)
    if not elig["eligible"]:
        return {"auto_wake": False, "wake_status": elig["wake_status"], "reason_code": elig["reason_code"], "wake_label": elig["wake_label"], "req_id": ""}

    now_s = _STORE.now_str()
    req_id = f"cwake_{int(time.time() * 1000)}_{secrets.token_hex(3)}"
    mode_cn = "防背题盲测" if blind_mode else "全要素明牌"
    clean_title = (str(title or "全景模拟战役").strip()[:60]) + f"（{mode_cn} · {int(campaign_days)}日）"
    q_item = {
        "req_id": req_id, "agent_id": aid, "seat_name": seat.get("name") or aid,
        "ts_code": "", "stock_name": "", "prompt_kind": "campaign_wake",
        "prompt_route": "EXAM_CAMPAIGN",
        "message": clean_title, "exam_prompt": str(exam_prompt or ""),
        "ap_exempt": True, "status": "QUEUED", "retry_count": 0, "queued_at": now_s, "updated_at": now_s,
    }
    q_path = companion_queue_path(store)
    with exclusive_lock(q_path):
        append_jsonl_line(q_path, json.dumps(q_item, ensure_ascii=False))

    st_doc = {k: v for k, v in q_item.items() if k != "exam_prompt"} | {"feedback": "已入队唤醒原绑定专属会话，1.5s 内投递…"}
    st_path = companion_status_path(store, aid)
    with exclusive_lock(st_path):
        atomic_write_json_file(st_path, st_doc, indent=2)

    store.append_event(seat, "COMPANION_ASK", {"req_id": req_id, "prompt_kind": "campaign_wake", "message": clean_title, "ap_exempt": True})
    return {"auto_wake": True, "wake_status": "QUEUED", "reason_code": "OK", "wake_label": elig["wake_label"], "req_id": req_id}
