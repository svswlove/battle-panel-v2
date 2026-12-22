# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/spectate_peers.py · 同行席位最近动态、最近买卖操作与多宠气泡合并排序（无反向依赖 spectate）。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable


def _sf(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def recent_peer_ops(
    events: list[dict[str, Any]],
    ruid: str,
    blind_spec: dict[str, Any] | None,
    stock_names: dict[str, str],
    format_event: Callable[..., dict[str, Any]],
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
            it = format_event(0, ev, blind_spec, stock_names)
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


def _peer_bubble_seq(ev: dict[str, Any]) -> str:
    """同行气泡唯一去重键：整条事件 canonical JSON 摘要（含 payload 全字段，避免同秒同类事件碰撞）；跨席位再拼 agent_id:seq。"""
    canon = json.dumps(ev, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return "pb_" + hashlib.sha1(canon.encode("utf-8")).hexdigest()[:16]


def _recent_peer_bubbles(
    events: list[dict[str, Any]],
    ruid: str,
    blind_spec: dict[str, Any] | None,
    stock_names: dict[str, str],
    meta: dict[str, str],
    format_event: Callable[..., dict[str, Any]],
    limit: int = 2,
) -> list[dict[str, Any]]:
    """取同行席位本战役最近 limit 条气泡级动态（新→旧），带席位署名与盲测同声传译口径，供全场播报聚合。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ev in reversed(events):
        if len(out) >= limit:
            break
        if not isinstance(ev, dict) or str(ev.get("mode") or "") != "replay_campaign" or str(ev.get("sim_uid") or "") != ruid:
            continue
        try:
            seq = _peer_bubble_seq(ev)
            if seq in seen:
                continue
            it = format_event(seq, ev, blind_spec, stock_names)
            if not it.get("is_bubble"):
                continue
            seen.add(seq)
            out.append({
                "seq": seq, "ts": it["ts"], "at": it["at"], "trade_date": it["trade_date"], "sim_time": it["sim_time"],
                "event_type": it["event_type"], "icon": it["icon"], "kind": it["kind"], "tone": it["tone"],
                "ts_code": it["ts_code"], "stock_name": it["stock_name"], "thought": it["thought"], "detail": it["detail"],
                "price_pill": it["price_pill"], "blind_translated": it["blind_translated"],
                "agent_id": meta.get("agent_id", ""), "agent_name": meta.get("agent_name", ""),
                "chibi_skin": meta.get("chibi_skin", ""), "theme_color": meta.get("theme_color", ""), "is_peer": True,
            })
        except Exception:
            continue
    return out


def list_peer_active_replays(
    store: Any,
    sim_dir: Path,
    stock_names: dict[str, str],
    format_event: Callable[..., dict[str, Any]],
    build_session: Callable[..., dict[str, Any] | None],
) -> list[dict[str, Any]]:
    peers: list[dict[str, Any]] = []
    for s in store.list_seats():
        aid, ruid = str(s.get("agent_id") or ""), str(s.get("active_replay_uid") or "").strip()
        if not aid or not ruid:
            continue
        try:
            cdoc = (store.load_replay_campaigns(aid).get("campaigns") or {}).get(ruid) or {}
            if str(cdoc.get("status") or "ACTIVE").upper() != "ACTIVE":
                continue
            sess = build_session(ruid, sim_dir, stock_names, agent_name=str(s.get("name") or aid))
            if not sess:
                continue
            p_blind = cdoc.get("blind_spec") if (cdoc.get("blind_mode") and isinstance(cdoc.get("blind_spec"), dict)) else None
            evs = store.read_events(aid, limit=80)
            last_ev = next((ev for ev in reversed(evs) if str(ev.get("mode") or "") == "replay_campaign" and str(ev.get("sim_uid") or "") == ruid), None)
            fmt_ev = format_event(0, last_ev, p_blind, stock_names) if isinstance(last_ev, dict) else None
            meta = {
                "agent_id": aid, "agent_name": str(s.get("name") or aid),
                "chibi_skin": str(s.get("chibi_skin") or ""), "theme_color": str(s.get("theme_color") or ""),
            }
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
                "recent_ops": recent_peer_ops(evs, ruid, p_blind, stock_names, format_event),
                "recent_bubbles": _recent_peer_bubbles(evs, ruid, p_blind, stock_names, meta, format_event),
            })
        except Exception:
            continue
    return peers


def merge_peer_bubbles(
    delta_bubbles: list[dict[str, Any]],
    peers: list[dict[str, Any]],
    current_aid: str,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """合并本席增量气泡与同行最近动态：按 (trade_date, sim_time, is_current) 排序后截断，确保本席最新气泡不被同行淹没。"""
    cur = str(current_aid or "")
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _take(item: Any, fallback_aid: str = "") -> None:
        if not isinstance(item, dict) or not item.get("seq"):
            return
        item_aid = str(item.get("agent_id") or fallback_aid or "")
        key = f"{item_aid}:{item.get('seq')}"
        if key in seen:
            return
        seen.add(key)
        merged.append(item if item.get("agent_id") or not item_aid else {**item, "agent_id": item_aid})

    for b in delta_bubbles or []:
        _take(b, cur)
    for p in peers or []:
        pid = str((p or {}).get("agent_id") or "")
        if not pid or pid == cur:
            continue
        for bub in reversed((p or {}).get("recent_bubbles") or []):
            _take(bub, pid)

    def _sort_key(b: dict[str, Any]) -> tuple[str, str, int]:
        return (str(b.get("trade_date") or ""), str(b.get("sim_time") or ""), 1 if str(b.get("agent_id") or "") == cur else 0)

    merged.sort(key=_sort_key)
    if limit <= 0 or len(merged) <= limit:
        return merged
    kept = merged[-limit:]
    kept_keys = {f"{b.get('agent_id') or ''}:{b.get('seq')}" for b in kept}
    own = [b for b in merged if str(b.get("agent_id") or "") == cur]
    if own:
        own_latest = own[-1]
        own_key = f"{own_latest.get('agent_id') or ''}:{own_latest.get('seq')}"
        if own_key not in kept_keys:
            drop_idx = next((i for i, b in enumerate(kept) if str(b.get("agent_id") or "") != cur), 0)
            kept.pop(drop_idx)
            kept.append(own_latest)
            kept.sort(key=_sort_key)
    return kept
