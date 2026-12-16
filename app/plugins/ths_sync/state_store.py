# -*- coding: utf-8 -*-
"""ths_sync 插件本地配置、基准快照（base）、挂起熔断项与变更流水存储。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

_STATE_NAME = "state"
_VALID_MODES = frozenset({"two_way", "push_only", "pull_only"})
_MAX_HISTORY = 30


def default_state() -> Dict[str, Any]:
    return {
        "auto_sync": False,
        "debounce_s": 15,
        "poll_min": 5,
        "groups": {},
        "daily_selection": {"enabled": False, "keep_count": 3},
        "holdings_pull": {"enabled": False, "remote_name": "持仓"},
        "bases": {},
        "pending_confirm": {},
        "history": [],
        "last_sync_at": "",
    }


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def normalize_state(raw: Any) -> Dict[str, Any]:
    base = default_state()
    if not isinstance(raw, dict):
        return base
    base["auto_sync"] = bool(raw.get("auto_sync", False))
    base["debounce_s"] = _clamp_int(raw.get("debounce_s"), 5, 120, 15)
    base["poll_min"] = _clamp_int(raw.get("poll_min"), 0, 60, 5)

    groups_out: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw.get("groups"), dict):
        for gid, cfg in raw["groups"].items():
            if not isinstance(cfg, dict) or not str(gid or "").strip():
                continue
            mode = str(cfg.get("mode") or "two_way")
            groups_out[str(gid)] = {
                "enabled": bool(cfg.get("enabled", False)),
                "mode": mode if mode in _VALID_MODES else "two_way",
                "remote_name": str(cfg.get("remote_name") or "").strip(),
            }
    base["groups"] = groups_out

    ds = raw.get("daily_selection") if isinstance(raw.get("daily_selection"), dict) else {}
    base["daily_selection"] = {
        "enabled": bool(ds.get("enabled", False)),
        "keep_count": _clamp_int(ds.get("keep_count"), 0, 30, 3),
    }

    hp = raw.get("holdings_pull") if isinstance(raw.get("holdings_pull"), dict) else {}
    base["holdings_pull"] = {
        "enabled": bool(hp.get("enabled", False)),
        "remote_name": str(hp.get("remote_name") or "持仓").strip() or "持仓",
    }

    if isinstance(raw.get("bases"), dict):
        base["bases"] = {
            str(k): [str(c).strip().upper() for c in v if str(c).strip()]
            for k, v in raw["bases"].items()
            if isinstance(v, list)
        }
    if isinstance(raw.get("pending_confirm"), dict):
        base["pending_confirm"] = {str(k): v for k, v in raw["pending_confirm"].items() if isinstance(v, dict)}
    if isinstance(raw.get("history"), list):
        base["history"] = [x for x in raw["history"] if isinstance(x, dict)][-_MAX_HISTORY:]
    base["last_sync_at"] = str(raw.get("last_sync_at") or "")
    return base


def load_state(ctx: Any) -> Dict[str, Any]:
    return normalize_state(ctx.output_read("ths_sync", _STATE_NAME, default=None))


def save_state(ctx: Any, state: Dict[str, Any]) -> Dict[str, Any]:
    clean = normalize_state(state)
    ctx.output_write(_STATE_NAME, clean)
    return clean


def append_history(state: Dict[str, Any], entry: Dict[str, Any]) -> None:
    hist: List[Dict[str, Any]] = list(state.get("history") or [])
    row = {"at": datetime.now().strftime("%H:%M:%S"), **entry}
    hist.append(row)
    state["history"] = hist[-_MAX_HISTORY:]
