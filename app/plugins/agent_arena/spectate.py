# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/spectate.py · 全站沉浸式观战握手、1s 游标事件流、盲测同声传译与导播控制（零 import tools.*）。"""
from __future__ import annotations

import re
import time
import uuid
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.core.contract import atomic_write_json_file, exclusive_lock
from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")

VALID_PACES: tuple[str, ...] = ("slow", "normal", "fast")
DEFAULT_LOCKED_PLUGINS: list[str] = ["concept", "valuation", "ops", "daxiao"]
PHASE_LABELS: dict[str, str] = {
    "premarket": "盘前晨读",
    "open_auction": "集合竞价",
    "intraday": "盘中推演",
    "closed": "已收盘",
    "revealed": "已破壁揭晓",
}
TOOL_STATUS_META: dict[str, tuple[str, str]] = {
    "replay_start": ("🚀", "已进入历史时空沙箱"),
    "replay_step": ("⏩", "正在推进盘中时间"),
    "replay_jump_anomaly": ("⚡", "正在追踪盘中异动断点"),
    "replay_reveal": ("🔓", "收盘破壁复盘核算"),
    "replay_next_day": ("⏭", "跨入下一交易日晨读"),
    "replay_stop": ("🏁", "战役完赛归档"),
    "get_market_overview": ("🌐", "正在扫描大盘体制与情绪温度"),
    "get_sector_leaders": ("🔭", "正在扫描主线板块与领涨梯队"),
    "get_stock_brief": ("📈", "正在侦查个股量价与盘口"),
    "compare_stocks": ("⚖️", "正在横向比对候选标的"),
    "get_news_brief": ("📰", "正在排查盘中关联快讯"),
    "get_account_state": ("💼", "正在核查仓位与可用资金"),
    "set_wake_rules": ("🎯", "正在布设盘中盯盘哨兵"),
}
_STK_RE = re.compile(r"\b(STK-[A-Z]+)\b", re.IGNORECASE)
_SEC_RE = re.compile(r"\b(SEC-N?[A-Z]+)\b", re.IGNORECASE)
_DAY_RE = re.compile(r"\b((?:Day|Pre)-\d{3})\b", re.IGNORECASE)


def _sf(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _fmt_d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else str(raw or "")


def _name_of(code: str, stock_names: dict[str, str]) -> str:
    if not code:
        return ""
    return stock_names.get(code) or stock_names.get(code.split(".")[0]) or code


def control_path(store: Any, agent_id: str) -> Path:
    return store.agent_dir(agent_id) / "spectate_control.json"


def load_spectate_control(store: Any, agent_id: str) -> dict[str, Any]:
    aid = _STORE.validate_agent_id(agent_id)
    base: dict[str, Any] = {
        "schema_version": 1,
        "agent_id": aid,
        "spectate_active": False,
        "paused": False,
        "pace": "normal",
        "viewer_heartbeat_ts": 0.0,
        "last_step_ts": 0.0,
        "launch_ticket": None,
        "updated_at": _STORE.now_str(),
    }
    doc = _STORE.read_json_safe(control_path(store, aid), None)
    if isinstance(doc, dict):
        base.update(doc)
    if base.get("pace") not in VALID_PACES:
        base["pace"] = "normal"
    return base


def _mutate_control(store: Any, agent_id: str, mut_fn: Any) -> dict[str, Any]:
    aid = _STORE.validate_agent_id(agent_id)
    path = control_path(store, aid)
    with exclusive_lock(path):
        doc = load_spectate_control(store, aid)
        mut_fn(doc)
        if doc.get("pace") not in VALID_PACES:
            doc["pace"] = "normal"
        doc["agent_id"] = aid
        doc["updated_at"] = _STORE.now_str()
        atomic_write_json_file(path, doc, indent=2)
        return doc


def create_launch_ticket(store: Any, seat: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    aid = str(seat["agent_id"])
    all_evs = store.read_events(aid, limit=0)
    base_seq = len(all_evs)
    base_uid = str(seat.get("active_replay_uid") or "").strip()
    now_ts = time.time()
    ticket_id = f"tk_{int(now_ts * 1000)}_{uuid.uuid4().hex[:6]}"
    ticket = {
        "ticket_id": ticket_id,
        "status": "WAITING",
        "created_ts": now_ts,
        "created_at": _STORE.now_str(),
        "baseline_event_seq": base_seq,
        "baseline_replay_uid": base_uid,
        "connected_replay_uid": "",
        "connected_at": "",
        "title": str(params.get("title") or params.get("preset_id") or params.get("start_date") or "全景模拟战役"),
        "blind_mode": bool(params.get("blind_mode", False)),
        "cohort_id": str(params.get("cohort_id") or "").strip(),
    }

    def _mut(doc: dict[str, Any]) -> None:
        doc["spectate_active"] = True
        doc["paused"] = False
        doc["viewer_heartbeat_ts"] = now_ts
        doc["launch_ticket"] = ticket

    saved = _mutate_control(store, aid, _mut)
    return {"ticket_id": ticket_id, "cursor_seq": base_seq, "control": _public_control(saved)}


def update_control(
    store: Any,
    agent_id: str,
    *,
    spectate_active: bool | None = None,
    paused: bool | None = None,
    pace: str | None = None,
    clear_ticket: bool = False,
) -> dict[str, Any]:
    if pace is not None and str(pace).strip().lower() not in VALID_PACES:
        raise ValueError(f"不支持的导播倍速: {pace!r}（可选 {VALID_PACES}）")
    now_ts = time.time()

    def _mut(doc: dict[str, Any]) -> None:
        if spectate_active is not None:
            doc["spectate_active"] = bool(spectate_active)
            if doc["spectate_active"]:
                doc["viewer_heartbeat_ts"] = now_ts
            else:
                doc["paused"] = False
        if paused is not None:
            doc["paused"] = bool(paused) and bool(doc.get("spectate_active", True))
            if doc.get("spectate_active"):
                doc["viewer_heartbeat_ts"] = now_ts
        if pace is not None:
            doc["pace"] = str(pace).strip().lower()
            if doc.get("spectate_active"):
                doc["viewer_heartbeat_ts"] = now_ts
        if clear_ticket:
            doc["launch_ticket"] = None

    saved = _mutate_control(store, agent_id, _mut)
    return _public_control(saved)


def _public_control(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "spectate_active": bool(doc.get("spectate_active")),
        "paused": bool(doc.get("paused")),
        "pace": str(doc.get("pace") or "normal"),
    }


def translate_blind_text(
    text: Any, blind_spec: dict[str, Any] | None, stock_names: dict[str, str],
) -> tuple[str, bool]:
    """将 Agent 盲测视角下的 STK-* / SEC-* / Day-* 同声传译为真实股票简称、板块与历史日期。"""
    raw = str(text or "").strip()
    if not raw or not isinstance(blind_spec, dict) or not blind_spec.get("enabled"):
        return raw, False
    a2c = {str(k).upper(): str(v) for k, v in (blind_spec.get("alias_to_code") or {}).items() if k and v}
    c2n = {str(k): str(v) for k, v in (blind_spec.get("code_to_name") or {}).items() if k and v}
    a2sn = {str(v).upper(): str(k) for k, v in (blind_spec.get("sector_name_to_alias") or {}).items() if k and v}
    a2s = {str(k).upper(): str(v) for k, v in (blind_spec.get("alias_to_sector") or {}).items() if k and v}
    a2d = {str(v).upper(): _fmt_d8(k) for k, v in (blind_spec.get("date_to_alias") or {}).items() if k and v}
    changed = False

    def _rep_stk(m: re.Match[str]) -> str:
        nonlocal changed
        key = m.group(1).upper()
        code = a2c.get(key)
        if not code:
            return m.group(0)
        changed = True
        nm = c2n.get(code) or _name_of(code, stock_names)
        c6 = code.split(".")[0]
        return f"{nm}({c6})" if (nm and nm != code) else code

    def _rep_sec(m: re.Match[str]) -> str:
        nonlocal changed
        key = m.group(1).upper()
        real = a2sn.get(key) or a2s.get(key)
        if not real:
            return m.group(0)
        changed = True
        return real

    def _rep_day(m: re.Match[str]) -> str:
        nonlocal changed
        key = m.group(1).upper()
        real = a2d.get(key)
        if not real:
            return m.group(0)
        changed = True
        return real

    out = _STK_RE.sub(_rep_stk, raw)
    out = _SEC_RE.sub(_rep_sec, out)
    out = _DAY_RE.sub(_rep_day, out)
    return out, changed


def build_sim_session_for_shell(
    replay_uid: str,
    sim_dir: Path,
    stock_names: dict[str, str],
    *,
    agent_name: str = "AI",
) -> dict[str, Any] | None:
    """从 sim 宇宙 state.json 组装与 shell_sim.js 100% 同构的回放会话载荷。"""
    if not replay_uid:
        return None
    st = _STORE.read_json_safe(sim_dir / "universes" / replay_uid / "state.json", None)
    if not isinstance(st, dict) or st.get("mode") != "tm_campaign":
        return None
    rm = (st.get("meta") or {}).get("replay") if isinstance(st.get("meta"), dict) else {}
    if not isinstance(rm, dict):
        rm = {}
    d8 = str(st.get("trade_date") or "").replace("-", "").strip()
    hms = str(st.get("sim_time") or "08:30:00").strip()
    if len(hms) == 5:
        hms += ":00"
    revealed = bool(rm.get("revealed", False))
    phase = "revealed" if revealed else ("premarket" if hms < "09:25:00" else ("open_auction" if hms < "09:30:00" else ("intraday" if hms < "15:00:00" else "closed")))
    init_cash = _sf(st.get("initial_cash")) or 500000.0
    cash = _sf(st.get("cash"))
    cash_v = init_cash if cash is None else cash
    pos_mv = 0.0
    positions: list[dict[str, Any]] = []
    for code, pos in (st.get("positions") or {}).items():
        if not isinstance(pos, dict) or (qty := int(pos.get("qty") or 0)) <= 0:
            continue
        cost = _sf(pos.get("avg_cost")) or 0.0
        lp = _sf(pos.get("last_price")) or cost
        mv = round(qty * lp, 2)
        pos_mv += mv
        avail = int(pos.get("available_qty") if pos.get("available_qty") is not None else qty)
        positions.append({
            "ts_code": str(code), "name": str(pos.get("name") or _name_of(str(code), stock_names)),
            "qty": qty, "available_qty": avail, "avg_cost": round(cost, 3), "last_price": round(lp, 3),
            "market_value": mv, "pnl_pct": round((lp / cost - 1.0) * 100.0, 2) if cost > 0 else 0.0,
            "stop_loss_1r": _sf(pos.get("stop_loss_1r")),
        })
    equity = round(cash_v + pos_mv, 2)
    ret_pct = round((equity / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
    day_start = _sf(rm.get("day_start_equity")) or init_cash
    day_pnl_pct = round((equity / day_start - 1.0) * 100.0, 2) if day_start > 0 else ret_pct
    day_idx, camp_days = int(rm.get("day_index") or 1), int(rm.get("campaign_days") or 5)
    base_tier = str(rm.get("tier_label") or "时光回放")
    locked = [p for p in (rm.get("locked_plugins") or DEFAULT_LOCKED_PLUGINS) if p not in ("alert", "selection", "event")]
    cond_list = [{"cond_id": str(c.get("cond_id") or c.get("id") or ""), "ts_code": str(c.get("ts_code") or c.get("code") or ""), "type": str(c.get("type") or "stop_loss"), "side": str(c.get("side") or "SELL").upper(), "trigger_price": _sf(c.get("trigger_price")), "status": str(c.get("status") or "ACTIVE")} for c in (st.get("cond_orders") or []) if isinstance(c, dict) and str(c.get("status") or "ACTIVE").upper() == "ACTIVE"]
    pend_list = [{"order_id": str(o.get("order_id") or ""), "ts_code": str(o.get("ts_code") or ""), "side": str(o.get("side") or "BUY").upper(), "qty": int(o.get("qty") or 0), "price": _sf(o.get("price")), "status": str(o.get("status") or "PENDING")} for o in (st.get("pending_orders") or []) if isinstance(o, dict) and str(o.get("status") or "PENDING").upper() in ("PENDING", "PARTIAL", "OPEN", "SUBMITTED")]
    return {
        "session_id": replay_uid, "uid": replay_uid, "name": str(st.get("name") or replay_uid), "mode": "tm_campaign",
        "as_of_date": d8, "as_of_date_iso": _fmt_d8(d8), "as_of_time": hms, "trade_date": d8, "sim_time": hms,
        "phase": phase, "phase_label": PHASE_LABELS.get(phase, "推演中"), "reveal": revealed, "revealed": revealed,
        "can_next_day": bool(revealed and day_idx < camp_days), "tier_label": f"{base_tier} · 🤖 {agent_name}",
        "locked_plugins": locked, "day_index": day_idx, "campaign_days": camp_days,
        "initial_cash": round(init_cash, 2), "equity": equity, "nav": equity, "cash": round(cash_v, 2),
        "frozen_cash": round(_sf(st.get("frozen_cash")) or 0.0, 2),
        "market_value": round(pos_mv, 2), "return_pct": ret_pct, "pnl_pct": ret_pct, "day_pnl_pct": day_pnl_pct,
        "position_count": len(positions), "positions": positions, "cond_orders": cond_list, "pending_orders": pend_list,
    }


def _format_live_event(
    seq: int,
    ev: dict[str, Any],
    blind_spec: dict[str, Any] | None,
    stock_names: dict[str, str],
) -> dict[str, Any]:
    et = str(ev.get("event_type") or "")
    pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
    td = _fmt_d8(ev.get("trade_date"))
    tm = str(ev.get("sim_time") or "")[:5]
    ts_code = str(pl.get("ts_code") or "")
    sname = _name_of(ts_code, stock_names) if ts_code else ""
    raw_thought = pl.get("thought") or ""
    thought, tr_t = translate_blind_text(raw_thought, blind_spec, stock_names)
    icon, kind, tone, is_bubble = "🔭", "盘中侦查", "dim", bool(thought)
    detail, price_pill = "", ""
    tr_d = False

    if et == "ORDER_SUBMIT":
        k_sub = str(pl.get("kind") or "")
        if k_sub == "cond_order_add":
            co = pl.get("cond_order") if isinstance(pl.get("cond_order"), dict) else {}
            ts_code = str(co.get("ts_code") or ts_code)
            sname = _name_of(ts_code, stock_names)
            trig = co.get("trigger_price")
            icon, kind, tone, is_bubble = "🛡️", "布设保护条件单", "warn", True
            detail = f"{sname or ts_code} 触发价 ¥{trig}" if trig is not None else f"{sname or ts_code} 条件单已挂出"
        elif k_sub == "cond_order_cancel":
            icon, kind, tone, is_bubble = "↩️", "撤销条件单", "dim", False
            detail = f"撤销 {sname or ts_code} 原条件单".strip()
        else:
            side = str(pl.get("side") or "BUY").upper()
            is_buy = side == "BUY"
            icon = "🔥" if is_buy else "📤"
            kind = "拍板买入" if is_buy else "果断卖出"
            tone = "up" if is_buy else "down"
            is_bubble = True
            detail, tr_d = translate_blind_text(pl.get("thesis") or "", blind_spec, stock_names)
            px, sl, qty = _sf(pl.get("price")), _sf(pl.get("stop_loss_1r")), pl.get("qty")
            pills = [
                f"{qty}股" if qty else "",
                f"委托 ¥{px:.2f}" if px else "市价",
                f"1R止损 ¥{sl:.2f}" if (is_buy and sl) else "",
            ]
            price_pill = " · ".join(x for x in pills if x)
    elif et == "ORDER_FILL":
        ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
        side = str(pl.get("side") or ex.get("side") or "BUY").upper()
        px, qty = _sf(ex.get("price") or ex.get("fill_price")), ex.get("qty")
        icon = "✅" if side == "BUY" else "💰"
        kind = "买入成交" if side == "BUY" else "卖出落袋"
        tone = "up" if side == "BUY" else "down"
        is_bubble = True
        detail = f"{sname or ts_code} {'买入' if side == 'BUY' else '卖出'} {qty or ''}股" + (f" @ ¥{px:.2f}" if px else "")
    elif et == "ORDER_PASS":
        icon, kind, tone, is_bubble = "🧘", "克制空仓 PASS", "accent", True
        detail, tr_d = translate_blind_text(pl.get("reason") or "不符合买点，继续空仓等待", blind_spec, stock_names)
    elif et == "CANDIDATE_REJECT":
        icon, kind, tone, is_bubble = "🚫", "淘汰备选标的", "warn", True
        detail, tr_d = translate_blind_text(pl.get("reason") or "", blind_spec, stock_names)
    elif et == "COND_TRIGGER":
        icon, kind, tone, is_bubble = "⚡", "条件单触发", "warn", True
        detail, tr_d = translate_blind_text(pl.get("detail") or "盘中触发条件单", blind_spec, stock_names)
    elif et == "PLAN_BREACH":
        icon, kind, tone, is_bubble = "⚠️", "纪律越界警示", "warn", True
        detail, tr_d = translate_blind_text(pl.get("override_reason") or pl.get("breach_type") or "", blind_spec, stock_names)
    elif et == "LIFELINE_USED":
        icon, kind, tone, is_bubble = "🧧", "收到师父锦囊", "accent", True
        detail = str(pl.get("message") or "")
    else:
        tool = str(pl.get("tool") or "")
        icon, base_lbl = TOOL_STATUS_META.get(tool, ("🔭", "盘中侦查"))
        kind = base_lbl
        tone = "accent" if tool.startswith("replay_") else "dim"
        if tool == "compare_stocks":
            codes = [str(c) for c in (pl.get("ts_codes") or []) if c]
            if codes and not ts_code:
                ts_code, sname = codes[0], _name_of(codes[0], stock_names)
            detail = "PK：" + " vs ".join(_name_of(c, stock_names) for c in codes[:4])
        elif tool == "get_stock_brief" and sname:
            kind = f"正在细看 {sname}"
            detail = f"{sname} ({ts_code})"
        elif tool == "replay_step":
            detail = str(pl.get("notice") or f"推进至 {tm}")
            if pl.get("breakpoint_hit") or pl.get("news_auto_paused"):
                is_bubble, tone = True, "warn"
        elif tool == "replay_jump_anomaly":
            detail = str(pl.get("notice") or "跳转盘中异动断点")
            is_bubble = bool(pl.get("found") or thought)
        elif tool in ("replay_start", "replay_reveal", "replay_next_day", "replay_stop"):
            is_bubble = True
            if tool == "replay_start":
                detail = f"开启「{pl.get('name') or '全景战役'}」· 共 {pl.get('campaign_days') or 5} 交易日"
            elif tool == "replay_reveal":
                dp = _sf(pl.get("day_pnl_pct"))
                detail = f"第 {pl.get('day_index') or 1} 日收盘复盘" + (f"（当日 {dp:+.2f}%）" if dp is not None else "")
            elif tool == "replay_next_day":
                detail = f"跨入第 {pl.get('day_index') or ''} 交易日 {_fmt_d8(pl.get('trade_date'))}"
            else:
                rp = _sf(pl.get("return_pct"))
                detail = "本场战役推演完毕归档" + (f"（总收益 {rp:+.2f}%）" if rp is not None else "")

    return {
        "seq": seq, "ts": str(ev.get("ts") or ""), "at": f"{td} {tm}".strip(), "trade_date": td, "sim_time": tm,
        "event_type": et, "tool": str(pl.get("tool") or ""), "icon": icon, "kind": kind, "tone": tone,
        "ts_code": ts_code, "stock_name": sname, "thought": thought, "detail": detail, "price_pill": price_pill,
        "is_bubble": is_bubble, "blind_translated": bool(tr_t or tr_d),
    }


def poll_spectate(
    store: Any,
    seat: dict[str, Any],
    *,
    since_seq: int = 0,
    ticket_id: str = "",
    replay_uid: str = "",
    heartbeat: bool = True,
    sim_base_dir: Path | None = None,
    stock_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    aid = str(seat["agent_id"])
    aname = str(seat.get("name") or aid)
    names = stock_names if isinstance(stock_names, dict) else {}
    sim_dir = Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()

    ctl = load_spectate_control(store, aid)
    all_evs = store.read_events(aid, limit=0)
    total_seq = len(all_evs)
    active_uid = str(seat.get("active_replay_uid") or "").strip()

    tk = ctl.get("launch_ticket") if isinstance(ctl.get("launch_ticket"), dict) else None
    tk_match = tk is not None and (not ticket_id or str(tk.get("ticket_id") or "") == str(ticket_id))
    hs_status, hs_uid, hs_msg = "none", "", ""
    mark_connected_uid = ""

    if tk_match and tk is not None:
        base_seq = max(0, min(int(tk.get("baseline_event_seq") or 0), total_seq))
        base_uid = str(tk.get("baseline_replay_uid") or "")
        post_evs = all_evs[base_seq:]
        started_ev = next(
            (e for e in reversed(post_evs) if isinstance(e.get("payload"), dict) and e["payload"].get("tool") == "replay_start"),
            None,
        )
        if str(tk.get("status") or "").upper() == "CONNECTED":
            hs_status = "connected"
            hs_uid = str(tk.get("connected_replay_uid") or active_uid)
        elif started_ev is not None:
            hs_status = "connected"
            hs_uid = str((started_ev.get("payload") or {}).get("replay_uid") or started_ev.get("sim_uid") or active_uid)
            mark_connected_uid = hs_uid
        elif active_uid and active_uid != base_uid:
            hs_status = "connected"
            hs_uid = active_uid
            mark_connected_uid = hs_uid
        elif any(str(e.get("event_type") or "") in ("CHECKIN", "RESUME") for e in post_evs):
            hs_status = "awake"
            hs_msg = f"⚡ {aname} 已唤醒接管席位，正在初始化历史时空沙箱…"
        else:
            hs_status = "waiting"
            hs_msg = f"📡 正在等待 {aname} 接入战役房间…"
        if hs_status == "connected":
            hs_msg = f"🟢 {aname} 已连接就位！正在一同切入全景时空…"

    now_ts = time.time()
    need_hb_write = bool(heartbeat and ctl.get("spectate_active") and (now_ts - float(ctl.get("viewer_heartbeat_ts") or 0.0)) >= 2.2)
    if mark_connected_uid or need_hb_write:
        def _touch(doc: dict[str, Any]) -> None:
            if heartbeat and doc.get("spectate_active"):
                doc["viewer_heartbeat_ts"] = now_ts
            dtk = doc.get("launch_ticket")
            if mark_connected_uid and isinstance(dtk, dict):
                dtk["status"] = "CONNECTED"
                dtk["connected_replay_uid"] = mark_connected_uid
                dtk["connected_at"] = _STORE.now_str()

        ctl = _mutate_control(store, aid, _touch)

    eff_uid = str(replay_uid or hs_uid or active_uid or ((tk or {}).get("connected_replay_uid") if tk_match else "") or "").strip()
    camp_doc = store.load_replay_campaigns(aid)
    camp_map = camp_doc.get("campaigns") if isinstance(camp_doc.get("campaigns"), dict) else {}
    camp_rec = camp_map.get(eff_uid) if (eff_uid and isinstance(camp_map.get(eff_uid), dict)) else {}
    blind_mode = bool(camp_rec.get("blind_mode"))
    blind_spec = camp_rec.get("blind_spec") if (blind_mode and isinstance(camp_rec.get("blind_spec"), dict)) else None

    is_delta = (since_seq > 0) or (bool(ticket_id) and since_seq == 0)
    start_idx = max(0, min(int(since_seq), total_seq)) if is_delta else max(0, total_seq - 10)

    feed_items: list[dict[str, Any]] = []
    bubble_items: list[dict[str, Any]] = []
    trig_news: list[dict[str, Any]] = []
    trig_alerts: list[dict[str, Any]] = []

    for idx in range(start_idx, total_seq):
        ev = all_evs[idx]
        ev_mode = str(ev.get("mode") or "")
        ev_uid = str(ev.get("sim_uid") or "")
        et = str(ev.get("event_type") or "")
        if eff_uid:
            if ev_mode != "replay_campaign" or ev_uid != eff_uid:
                continue
        elif ev_mode != "replay_campaign":
            continue
        item = _format_live_event(idx + 1, ev, blind_spec, names)
        feed_items.append(item)
        if is_delta and item["is_bubble"]:
            bubble_items.append(item)
        if is_delta:
            pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
            for nw in (pl.get("triggered_news") or []):
                if isinstance(nw, dict):
                    trig_news.append(nw)
            for al in (pl.get("triggered_alerts") or []):
                if isinstance(al, dict):
                    trig_alerts.append(al)

    latest_camp_item = feed_items[-1] if feed_items else None
    if latest_camp_item is None and eff_uid:
        for idx in range(total_seq - 1, -1, -1):
            ev = all_evs[idx]
            if str(ev.get("mode") or "") == "replay_campaign" and str(ev.get("sim_uid") or "") == eff_uid:
                latest_camp_item = _format_live_event(idx + 1, ev, blind_spec, names)
                break

    sim_sess = build_sim_session_for_shell(eff_uid, sim_dir, names, agent_name=aname) if eff_uid else None
    camp_status = str(camp_rec.get("status") or ("ACTIVE" if active_uid == eff_uid and eff_uid else "")).upper()
    finished = bool(eff_uid and camp_status in ("FINISHED", "ARCHIVED"))

    if ctl.get("paused") and not finished:
        agent_status = {"icon": "⏸", "label": "已为你暂停时钟，等待继续推演", "thought": latest_camp_item["thought"] if latest_camp_item else "", "ts_code": latest_camp_item["ts_code"] if latest_camp_item else "", "stock_name": latest_camp_item["stock_name"] if latest_camp_item else "", "blind_translated": bool(latest_camp_item and latest_camp_item["blind_translated"])}
    elif finished:
        agent_status = {"icon": "🏁", "label": "本场全景战役已完赛归档", "thought": latest_camp_item["thought"] if latest_camp_item else "", "ts_code": "", "stock_name": "", "blind_translated": False}
    elif latest_camp_item:
        agent_status = {"icon": latest_camp_item["icon"], "label": latest_camp_item["kind"], "thought": latest_camp_item["thought"] or latest_camp_item["detail"], "ts_code": latest_camp_item["ts_code"], "stock_name": latest_camp_item["stock_name"], "blind_translated": latest_camp_item["blind_translated"]}
    else:
        agent_status = {"icon": "📡", "label": "等待 AI 发起下一步动作…", "thought": "", "ts_code": "", "stock_name": "", "blind_translated": False}

    return {
        "ok": True, "agent_id": aid, "agent_name": aname, "seat_status": seat.get("status"),
        "theme_color": seat.get("theme_color"), "theme_color_var": seat.get("theme_color_var"), "chibi_skin": seat.get("chibi_skin") or "", "avatar": seat.get("avatar"),
        "control": _public_control(ctl),
        "handshake": {
            "ticket_id": str(tk.get("ticket_id") or "") if (tk_match and tk) else "",
            "status": hs_status, "replay_uid": hs_uid or active_uid, "message": hs_msg,
        },
        "active_replay_uid": active_uid, "watched_replay_uid": eff_uid, "blind_mode": blind_mode,
        "campaign_finished": finished, "final_summary": camp_rec.get("final_summary") if finished else None,
        "sim_session": sim_sess, "agent_status": agent_status,
        "lifeline": store.lifeline_status(aid, replay_uid=eff_uid, trade_date=str((sim_sess or {}).get("as_of_date") or "")) if eff_uid else store.lifeline_status(aid),
        "cursor_seq": total_seq, "feed_items": feed_items[-16:], "bubble_items": bubble_items[-6:],
        "triggered_news": trig_news[-6:], "triggered_alerts": trig_alerts[-5:],
        "peer_active_replays": _list_peer_active_replays(store, sim_dir, names),
    }


def _recent_peer_ops(
    events: list[dict[str, Any]],
    ruid: str,
    blind_spec: dict[str, Any] | None,
    stock_names: dict[str, str],
    limit: int = 4,
) -> list[dict[str, Any]]:
    """取该战役最近 limit 条买/卖委托或成交（新→旧，按 order_id 去重保留最新状态），供桌宠详情卡片极简操作流展示。"""
    ops: list[dict[str, Any]] = []
    seen_oids: set[str] = set()
    for ev in reversed(events):
        if len(ops) >= limit:
            break
        if not isinstance(ev, dict) or str(ev.get("mode") or "") != "replay_campaign" or str(ev.get("sim_uid") or "") != ruid:
            continue
        if str(ev.get("event_type") or "") not in ("ORDER_SUBMIT", "ORDER_FILL"):
            continue
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        if str(pl.get("kind") or "") in ("cond_order_add", "cond_order_cancel", "order_cancel"):
            continue
        oid = str(pl.get("order_id") or pl.get("orderId") or "").strip()
        if oid and oid in seen_oids:
            continue
        if oid:
            seen_oids.add(oid)
        try:
            it = _format_live_event(0, ev, blind_spec, stock_names)
            ex = pl.get("execution") if isinstance(pl.get("execution"), dict) else {}
            side = str(pl.get("side") or ex.get("side") or "BUY").upper()
            px = pl.get("price") if pl.get("price") is not None else (ex.get("price") if ex.get("price") is not None else ex.get("fill_price"))
            qty_raw = _sf(pl.get("qty") if pl.get("qty") is not None else ex.get("qty"))
            ops.append({
                "sim_time": it.get("sim_time") or "",
                "side": "SELL" if side == "SELL" else "BUY",
                "ts_code": it.get("ts_code") or "",
                "stock_name": it.get("stock_name") or "",
                "reason": str(it.get("thought") or it.get("detail") or "")[:60],
                "price": _sf(px),
                "qty": int(qty_raw) if qty_raw is not None else 0,
            })
        except (TypeError, ValueError):
            continue
    return ops


def _list_peer_active_replays(store: Any, sim_dir: Path, stock_names: dict[str, str]) -> list[dict[str, Any]]:
    peers: list[dict[str, Any]] = []
    for s in store.list_seats():
        aid, ruid = str(s.get("agent_id") or ""), str(s.get("active_replay_uid") or "").strip()
        if not aid or not ruid:
            continue
        try:
            cdoc = (store.load_replay_campaigns(aid).get("campaigns") or {}).get(ruid) or {}
            if str(cdoc.get("status") or "ACTIVE").upper() != "ACTIVE":
                continue
            sess = build_sim_session_for_shell(ruid, sim_dir, stock_names, agent_name=str(s.get("name") or aid))
            if not sess:
                continue
            p_blind = cdoc.get("blind_spec") if (cdoc.get("blind_mode") and isinstance(cdoc.get("blind_spec"), dict)) else None
            evs = store.read_events(aid, limit=80)
            last_ev = next((ev for ev in reversed(evs) if str(ev.get("mode") or "") == "replay_campaign" and str(ev.get("sim_uid") or "") == ruid), None)
            fmt_ev = _format_live_event(0, last_ev, p_blind, stock_names) if isinstance(last_ev, dict) else None
            peers.append({
                "agent_id": aid, "name": str(s.get("name") or aid), "replay_uid": ruid,
                "theme_color": s.get("theme_color"), "theme_color_var": s.get("theme_color_var"), "chibi_skin": s.get("chibi_skin") or "", "avatar": s.get("avatar"),
                "day_index": sess.get("day_index") or 1, "campaign_days": sess.get("campaign_days") or 5,
                "sim_time": str(sess.get("as_of_time") or "08:30")[:5], "phase_label": sess.get("phase_label") or "", "revealed": bool(sess.get("revealed")),
                "blind_mode": bool(cdoc.get("blind_mode")),
                "return_pct": sess.get("return_pct"), "day_pnl_pct": sess.get("day_pnl_pct"),
                "equity": sess.get("equity"), "cash": sess.get("cash"), "frozen_cash": sess.get("frozen_cash"),
                "initial_cash": sess.get("initial_cash"), "market_value": sess.get("market_value"),
                "last_icon": fmt_ev["icon"] if fmt_ev else "🔭",
                "last_label": fmt_ev["kind"] if fmt_ev else (sess.get("phase_label") or "参战中"),
                "last_thought": (fmt_ev["thought"] or fmt_ev["detail"]) if fmt_ev else "",
                "ts_code": fmt_ev["ts_code"] if fmt_ev else "",
                "stock_name": fmt_ev["stock_name"] if fmt_ev else "",
                "positions": sess.get("positions") or [],
                "cond_orders": sess.get("cond_orders") or [],
                "pending_orders": sess.get("pending_orders") or [],
                "recent_ops": _recent_peer_ops(evs, ruid, p_blind, stock_names),
            })
        except Exception:
            continue
    return peers
