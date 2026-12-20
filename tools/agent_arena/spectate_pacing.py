# -*- coding: utf-8 -*-
"""tools/agent_arena/spectate_pacing.py · 全景观战握手票据、防瞬移限幅与导播暂停门控。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from tools.agent_arena.storage import ArenaStorage, atomic_write_json, exclusive_lock, now_str, read_json_safe

HEARTBEAT_TTL_SEC = 18.0
DEFAULT_PAUSE_WAIT_SEC = 15.0
PACE_PROFILES: dict[str, dict[str, float | int]] = {
    "slow": {"min_interval_s": 3.2, "max_step_minutes": 15},
    "normal": {"min_interval_s": 1.8, "max_step_minutes": 20},
    "fast": {"min_interval_s": 0.35, "max_step_minutes": 60},
}
_JUMP_TARGETS_HHMM: dict[str, int] = {
    "open_auction": 925, "open": 930, "10:00": 1000, "10:30": 1030,
    "midday": 1130, "11:30": 1130, "13:00": 1300, "14:30": 1430, "close": 1500, "15:00": 1500,
}


def clean_thought(raw: Any, limit: int = 160) -> str:
    s = " ".join(str(raw or "").strip().split())
    return s[:limit] if s else ""


def control_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "spectate_control.json"


def load_control(storage: ArenaStorage, agent_id: str) -> dict[str, Any]:
    doc = read_json_safe(control_path(storage, agent_id), None)
    return doc if isinstance(doc, dict) else {"schema_version": 1, "agent_id": agent_id}


def is_viewer_watching(ctrl: dict[str, Any], *, now_ts: float | None = None) -> bool:
    if not isinstance(ctrl, dict) or not ctrl.get("spectate_active"):
        return False
    hb = float(ctrl.get("viewer_heartbeat_ts") or 0.0)
    cur = float(time.time() if now_ts is None else now_ts)
    return hb > 0.0 and (cur - hb) <= HEARTBEAT_TTL_SEC


def mark_ticket_connected(storage: ArenaStorage, agent_id: str, replay_uid: str) -> None:
    path = control_path(storage, agent_id)
    if not path.is_file():
        return
    with exclusive_lock(path):
        doc = read_json_safe(path, None)
        if not isinstance(doc, dict):
            return
        tk = doc.get("launch_ticket")
        if isinstance(tk, dict) and str(tk.get("status") or "WAITING").upper() == "WAITING":
            tk["status"] = "CONNECTED"
            tk["connected_replay_uid"] = str(replay_uid or "")
            tk["connected_at"] = now_str()
            doc["launch_ticket"] = tk
            doc["updated_at"] = now_str()
            atomic_write_json(path, doc)


def _hhmm_to_trading_idx(hhmm: int) -> int:
    h, m = hhmm // 100, hhmm % 100
    mins = h * 60 + m
    if mins <= 570:
        return 0
    if mins <= 690:
        return mins - 570
    if mins <= 780:
        return 120
    if mins >= 900:
        return 240
    return 120 + (mins - 780)


def _parse_hhmm(raw: str | None) -> int | None:
    s = str(raw or "").strip()
    if not s:
        return None
    if s in _JUMP_TARGETS_HHMM:
        return _JUMP_TARGETS_HHMM[s]
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 4:
        return int(digits[:4])
    return None


def clamp_step_args(
    ctrl: dict[str, Any],
    cur_sim_time: str,
    *,
    minutes: int | None,
    step: str | None,
    target_time: str | None,
    now_ts: float | None = None,
) -> tuple[int | None, str | None, str | None, str]:
    """观战激活时防瞬移：盘中将超大步幅拆解为导播单步上限，盘前跳竞价/开盘不拦截。"""
    if not is_viewer_watching(ctrl, now_ts=now_ts):
        return minutes, step, target_time, ""
    pace = str(ctrl.get("pace") or "normal").strip().lower()
    prof = PACE_PROFILES.get(pace, PACE_PROFILES["normal"])
    max_m = int(prof["max_step_minutes"])

    cur_hm = _parse_hhmm(cur_sim_time) or 830
    if cur_hm < 925:
        tgt_hm = _parse_hhmm(target_time) or _parse_hhmm(step)
        if tgt_hm is not None and tgt_hm <= 930:
            return minutes, step, target_time, ""
        if minutes is not None and int(minutes) <= max_m:
            return minutes, step, target_time, ""
        if tgt_hm is not None and tgt_hm > 930:
            return None, None, "09:30:00", "主人正在实时全屏观战，盘前跨时段跳步已先停靠在 09:30 开盘节点，请先观察开盘盘面后再逐步推进。"

    if minutes is not None and int(minutes) > max_m:
        return max_m, None, None, f"主人正在实时观战（{pace} 节拍），单步已自动限幅为 +{max_m} 分钟。"

    tgt_hm = _parse_hhmm(target_time) or _parse_hhmm(step)
    if tgt_hm is not None and tgt_hm > cur_hm:
        delta = _hhmm_to_trading_idx(tgt_hm) - _hhmm_to_trading_idx(max(cur_hm, 930))
        if delta > max_m:
            return max_m, None, None, f"主人正在实时观战（{pace} 节拍），大跨度跳转已自动拆解为单步 +{max_m} 分钟，请边走边观察盘面。"
    return minutes, step, target_time, ""


def gate_before_clock_advance(
    storage: ArenaStorage,
    agent_id: str,
    *,
    pause_wait_s: float = DEFAULT_PAUSE_WAIT_SEC,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.time,
) -> tuple[bool, dict[str, Any]]:
    """在时钟推进前检查主人暂停锁与导播呼吸间隔；返回 (paused_by_viewer, latest_ctrl)。"""
    ctrl = load_control(storage, agent_id)
    now0 = clock_fn()
    if not is_viewer_watching(ctrl, now_ts=now0):
        return False, ctrl

    deadline = now0 + max(0.05, float(pause_wait_s))
    while bool(ctrl.get("paused")) and is_viewer_watching(ctrl, now_ts=clock_fn()):
        rem = deadline - clock_fn()
        if rem <= 0:
            return True, ctrl
        sleep_fn(min(0.25, rem))
        ctrl = load_control(storage, agent_id)

    now1 = clock_fn()
    if not is_viewer_watching(ctrl, now_ts=now1):
        return False, ctrl

    pace = str(ctrl.get("pace") or "normal").strip().lower()
    min_iv = float(PACE_PROFILES.get(pace, PACE_PROFILES["normal"])["min_interval_s"])
    last_ts = float(ctrl.get("last_step_ts") or 0.0)
    wait_iv = min_iv - (now1 - last_ts)
    if 0.02 < wait_iv <= 4.0:
        end_iv = now1 + wait_iv
        while clock_fn() < end_iv:
            ctrl = load_control(storage, agent_id)
            if not is_viewer_watching(ctrl, now_ts=clock_fn()):
                return False, ctrl
            if bool(ctrl.get("paused")):
                return True, ctrl
            sleep_fn(min(0.2, max(0.01, end_iv - clock_fn())))

    path = control_path(storage, agent_id)
    if path.is_file():
        with exclusive_lock(path):
            doc = read_json_safe(path, None)
            if isinstance(doc, dict):
                doc["last_step_ts"] = clock_fn()
                atomic_write_json(path, doc)
                ctrl = doc
    return False, ctrl
