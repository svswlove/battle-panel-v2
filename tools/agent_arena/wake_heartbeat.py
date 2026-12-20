# -*- coding: utf-8 -*-
"""tools/agent_arena/wake_heartbeat.py · 外置盘中哨兵心跳与命中统计持久化。"""
from __future__ import annotations

import copy
import datetime as _dt
import os
from pathlib import Path
from typing import Any

from tools.agent_arena.storage import (
    ArenaStorage,
    atomic_write_json,
    exclusive_lock,
    read_json_safe,
    redact_tokens,
)


def wake_heartbeat_path(storage: ArenaStorage) -> Path:
    return storage.base_dir / "wake_heartbeat.json"


def _empty_heartbeat(trade_date: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "status": "IDLE",
        "mode": "once",
        "pid": os.getpid(),
        "interval_s": None,
        "trade_date": trade_date,
        "started_at": None,
        "last_heartbeat_at": None,
        "stopped_at": None,
        "trading_window": False,
        "skipped_reason": "",
        "seats_checked": 0,
        "cycle_count": 0,
        "total_hits_today": 0,
        "total_t1_muted_today": 0,
        "last_cycle_hits": 0,
        "ap_exhausted": [],
        "recent_hits": [],
        "per_agent": {},
        "hana_agents": [],
    }


def record_wake_heartbeat(
    storage: ArenaStorage,
    *,
    now_dt: _dt.datetime,
    result: dict[str, Any],
    mode: str = "once",
    interval_s: float | None = None,
    trading_window: bool = False,
) -> dict[str, Any]:
    """原子更新 data/panel_v2/agent_arena/wake_heartbeat.json。"""
    path = wake_heartbeat_path(storage)
    trade_date = now_dt.strftime("%Y%m%d")
    now_s = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    hits = [h for h in (result.get("hits") or []) if isinstance(h, dict)]
    t1_muted = [m for m in (result.get("t1_muted") or []) if isinstance(m, dict)]
    ap_exh = [str(x) for x in (result.get("ap_exhausted") or []) if x]
    skipped = str(result.get("skipped") or "")

    with exclusive_lock(path):
        prev = read_json_safe(path, None)
        prev_hana = list(prev.get("hana_agents") or []) if isinstance(prev, dict) else []
        if not isinstance(prev, dict) or str(prev.get("trade_date") or "") != trade_date:
            doc = _empty_heartbeat(trade_date)
            doc["started_at"] = now_s
            doc["hana_agents"] = prev_hana
        else:
            doc = {**_empty_heartbeat(trade_date), **copy.deepcopy(prev)}
            if not doc.get("started_at"):
                doc["started_at"] = now_s

        doc["status"] = "OFF_HOURS" if skipped == "off_trading_hours" else "RUNNING"
        doc["mode"] = str(mode or "once")
        doc["pid"] = os.getpid()
        if interval_s is not None:
            doc["interval_s"] = round(float(interval_s), 1)
        doc["last_heartbeat_at"] = now_s
        doc["stopped_at"] = None
        doc["trading_window"] = bool(trading_window)
        doc["skipped_reason"] = skipped
        doc["seats_checked"] = int(result.get("seats_checked") or doc.get("seats_checked") or 0)
        doc["cycle_count"] = int(doc.get("cycle_count") or 0) + 1
        doc["last_cycle_hits"] = len(hits)
        doc["total_hits_today"] = int(doc.get("total_hits_today") or 0) + len(hits)
        doc["total_t1_muted_today"] = int(doc.get("total_t1_muted_today") or 0) + len(t1_muted)
        doc["ap_exhausted"] = sorted(set(ap_exh))

        per_agent = dict(doc.get("per_agent") or {})
        recent = list(doc.get("recent_hits") or [])
        for h in hits:
            aid = str(h.get("agent_id") or "")
            if not aid:
                continue
            ent = dict(per_agent.get(aid) or {"hits_today": 0, "t1_muted_today": 0, "last_hit_at": None, "last_rule_id": "", "last_summary": ""})
            ent["hits_today"] = int(ent.get("hits_today") or 0) + 1
            ent["last_hit_at"] = now_s
            ent["last_rule_id"] = str(h.get("rule_id") or "")
            ent["last_summary"] = str(h.get("summary") or "")[:160]
            per_agent[aid] = ent
            recent.append({
                "ts": now_s,
                "agent_id": aid,
                "wake_id": str(h.get("wake_id") or ""),
                "rule_id": str(h.get("rule_id") or ""),
                "summary": str(h.get("summary") or "")[:160],
                "delivered": bool((h.get("delivery") or {}).get("delivered", True)),
            })
        for m in t1_muted:
            aid = str(m.get("agent_id") or "")
            if not aid:
                continue
            ent = dict(per_agent.get(aid) or {"hits_today": 0, "t1_muted_today": 0, "last_hit_at": None, "last_rule_id": "", "last_summary": ""})
            ent["t1_muted_today"] = int(ent.get("t1_muted_today") or 0) + 1
            per_agent[aid] = ent

        doc["per_agent"] = per_agent
        doc["recent_hits"] = recent[-20:]
        safe = redact_tokens(doc)
        atomic_write_json(path, safe)
        return safe


def mark_wake_stopped(storage: ArenaStorage, *, now_dt: _dt.datetime) -> dict[str, Any]:
    path = wake_heartbeat_path(storage)
    now_s = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    trade_date = now_dt.strftime("%Y%m%d")
    with exclusive_lock(path):
        prev = read_json_safe(path, None)
        doc = {**_empty_heartbeat(trade_date), **(prev if isinstance(prev, dict) else {})}
        doc["status"] = "STOPPED"
        doc["stopped_at"] = now_s
        doc["last_heartbeat_at"] = now_s
        safe = redact_tokens(doc)
        atomic_write_json(path, safe)
        return safe


def update_heartbeat_extras(
    storage: ArenaStorage,
    *,
    hana_agents: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    path = wake_heartbeat_path(storage)
    with exclusive_lock(path):
        prev = read_json_safe(path, None)
        doc = copy.deepcopy(prev) if isinstance(prev, dict) else _empty_heartbeat("")
        if hana_agents is not None:
            doc["hana_agents"] = redact_tokens(hana_agents)
        safe = redact_tokens(doc)
        atomic_write_json(path, safe)
        return safe


def sync_agent_streaming_heartbeat(
    storage: ArenaStorage,
    streaming_map: dict[str, dict[str, Any]],
    *,
    now_dt: _dt.datetime,
    force_write: bool = False,
) -> bool:
    """将绑定会话实时 is_streaming 状态轻量同步进 wake_heartbeat.json 的 per_agent[aid]（状态未变时免写盘）。"""
    if not streaming_map and not force_write:
        return False
    path = wake_heartbeat_path(storage)
    trade_date = now_dt.strftime("%Y%m%d")
    now_s = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    with exclusive_lock(path):
        prev = read_json_safe(path, None)
        if not isinstance(prev, dict) or str(prev.get("trade_date") or "") != trade_date:
            doc = _empty_heartbeat(trade_date)
            doc["started_at"] = now_s
            doc["last_heartbeat_at"] = now_s
            changed = True
        else:
            doc = copy.deepcopy(prev)
            changed = bool(force_write)
        per_agent = dict(doc.get("per_agent") or {})
        for aid, info in streaming_map.items():
            if not aid or not isinstance(info, dict):
                continue
            ent = dict(per_agent.get(aid) or {"hits_today": 0, "t1_muted_today": 0, "last_hit_at": None, "last_rule_id": "", "last_summary": ""})
            want_stream = bool(info.get("is_streaming"))
            if bool(ent.get("is_streaming")) != want_stream or force_write:
                ent["is_streaming"] = want_stream
                ent["streaming_updated_at"] = now_s
                per_agent[aid] = ent
                changed = True
        if not changed:
            return False
        doc["per_agent"] = per_agent
        if not doc.get("last_heartbeat_at"):
            doc["last_heartbeat_at"] = now_s
        atomic_write_json(path, redact_tokens(doc))
        return True
