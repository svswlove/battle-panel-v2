# -*- coding: utf-8 -*-
"""tools/agent_arena/spectate_pacing.py · 全景观战握手票据、防瞬移限幅与导播暂停门控。"""
from __future__ import annotations

import datetime as _dt
import re
import time
from pathlib import Path
from typing import Any, Callable

from tools.agent_arena.storage import TZ_SH, ArenaStorage, atomic_write_json, exclusive_lock, now_str, read_json_safe

HEARTBEAT_TTL_SEC = 18.0
DEFAULT_PAUSE_WAIT_SEC = 15.0
PEER_MAX_LEAD_MINUTES = 30
PEER_STALE_TIMEOUT_SEC = 90.0
DEFAULT_PEER_SYNC_WAIT_SEC = 5.0
SIM_DEFAULT_STEP_MINUTES = 15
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


def mark_ticket_connected(storage: ArenaStorage, agent_id: str, replay_uid: str) -> str:
    path = control_path(storage, agent_id)
    if not path.is_file():
        return ""
    with exclusive_lock(path):
        doc = read_json_safe(path, None)
        if not isinstance(doc, dict):
            return ""
        tk = doc.get("launch_ticket")
        if not isinstance(tk, dict):
            return ""
        cohort_id = str(tk.get("cohort_id") or "").strip()
        if str(tk.get("status") or "WAITING").upper() == "WAITING":
            tk["status"] = "CONNECTED"
            tk["connected_replay_uid"] = str(replay_uid or "")
            tk["connected_at"] = now_str()
            doc["launch_ticket"] = tk
            doc["updated_at"] = now_str()
            atomic_write_json(path, doc)
            return cohort_id
        if str(tk.get("connected_replay_uid") or "") == str(replay_uid or ""):
            return cohort_id
        return ""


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


def _trading_idx_to_hhmm(idx: int) -> str:
    i = max(0, min(240, int(idx)))
    mins = (570 + i) if i <= 120 else (780 + (i - 120))
    return f"{mins // 60:02d}:{mins % 60:02d}:00"


def _norm_d8(raw: Any) -> str:
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def _parse_iso_ts(raw: Any) -> float:
    s = str(raw or "").strip()
    if not s:
        return 0.0
    try:
        dt = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ_SH)
        return float(dt.timestamp())
    except ValueError:
        return 0.0


def _peer_last_active_ts(storage: ArenaStorage, peer_id: str, peer_camp: dict[str, Any]) -> float:
    best = max(_parse_iso_ts(peer_camp.get("updated_at")), _parse_iso_ts(peer_camp.get("started_at")))
    if peer_camp.get("updated_ts") is not None:
        try:
            best = max(best, float(peer_camp["updated_ts"]))
        except (TypeError, ValueError):
            pass
    ev_path = storage.events_path(peer_id)
    if ev_path.is_file():
        try:
            best = max(best, float(ev_path.stat().st_mtime))
        except OSError:
            pass
    return best


def list_active_peer_campaigns(
    storage: ArenaStorage,
    agent_id: str,
    camp: dict[str, Any] | None,
    *,
    now_ts: float | None = None,
    stale_timeout_s: float = PEER_STALE_TIMEOUT_SEC,
) -> list[dict[str, Any]]:
    """查找同一场多宠战役（相同 start_date + campaign_days）中仍在活跃推演的同伴席位。"""
    if not isinstance(camp, dict):
        return []
    my_cohort = str(camp.get("cohort_id") or "").strip()
    if my_cohort.startswith("solo_"):
        return []
    my_start = _norm_d8(camp.get("start_date"))
    my_days = int(camp.get("campaign_days") or 0)
    if not my_cohort and (not my_start or my_days <= 0):
        return []
    cur = float(time.time() if now_ts is None else now_ts)
    peers: list[dict[str, Any]] = []
    for s in storage.list_seats():
        pid = str(s.get("agent_id") or "").strip()
        if not pid or pid == agent_id or str(s.get("status") or "").upper() == "PAUSED":
            continue
        puid = str(s.get("active_replay_uid") or "").strip()
        if not puid:
            continue
        pcamp = storage.get_replay_campaign(pid, puid)
        if not isinstance(pcamp, dict) or str(pcamp.get("status") or "ACTIVE").upper() != "ACTIVE":
            continue
        p_cohort = str(pcamp.get("cohort_id") or "").strip()
        if my_cohort:
            if p_cohort != my_cohort:
                continue
        else:
            if p_cohort or _norm_d8(pcamp.get("start_date")) != my_start or int(pcamp.get("campaign_days") or 0) != my_days:
                continue
        last_ts = _peer_last_active_ts(storage, pid, pcamp)
        if last_ts > 0.0 and stale_timeout_s > 0.0 and (cur - last_ts) > stale_timeout_s:
            continue
        phm = _parse_hhmm(str(pcamp.get("sim_time") or "08:30:00")) or 830
        peers.append({
            "agent_id": pid,
            "name": str(s.get("name") or pid),
            "replay_uid": puid,
            "day_index": int(pcamp.get("day_index") or 1),
            "sim_time": str(pcamp.get("sim_time") or "08:30:00")[:5],
            "hhmm": phm,
            "trading_idx": _hhmm_to_trading_idx(phm),
            "revealed": bool(pcamp.get("revealed", False)),
            "ready_next_day_at": int(pcamp.get("ready_next_day_at") or 0),
        })
    return peers


def load_effective_control(
    storage: ArenaStorage,
    agent_id: str,
    camp: dict[str, Any] | None = None,
    *,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """加载席位观战控制；若主人正在观战同场另一只伙伴，自动共享主人的暂停锁与倍速节拍。"""
    own = load_control(storage, agent_id)
    cur = float(time.time() if now_ts is None else now_ts)
    if is_viewer_watching(own, now_ts=cur) or not isinstance(camp, dict):
        return own
    for p in list_active_peer_campaigns(storage, agent_id, camp, now_ts=cur):
        pctrl = load_control(storage, p["agent_id"])
        if is_viewer_watching(pctrl, now_ts=cur):
            merged = dict(own)
            merged["spectate_active"] = True
            merged["viewer_heartbeat_ts"] = pctrl.get("viewer_heartbeat_ts")
            merged["paused"] = bool(pctrl.get("paused", False))
            merged["pace"] = pctrl.get("pace") or "normal"
            return merged
    return own


_STEP_MIN_RE = re.compile(r"^\+?\s*(\d+)\s*(?:m|min|mins|minute|minutes)$", re.IGNORECASE)
_COLON_HM_RE = re.compile(r"^(\d{1,2}):(\d{1,2})(?::\d{1,2})?$")


def _parse_step_minutes(raw: str | None) -> int | None:
    s = str(raw or "").strip()
    if not s:
        return None
    m = _STEP_MIN_RE.match(s)
    return int(m.group(1)) if m else None


def _canonical_hhmmss(hm: int) -> str:
    return f"{hm // 100:02d}:{hm % 100:02d}:00"


def _parse_hhmm(raw: str | None) -> int | None:
    s = str(raw or "").split(".")[0].strip()
    if not s or _parse_step_minutes(s) is not None:
        return None
    low = s.lower()
    if low in _JUMP_TARGETS_HHMM:
        return _JUMP_TARGETS_HHMM[low]
    cm = _COLON_HM_RE.match(s)
    if cm:
        h, m = int(cm.group(1)), int(cm.group(2))
        return (h * 100 + m) if (0 <= h <= 23 and 0 <= m <= 59) else None
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 4:
        h, m = int(digits[:2]), int(digits[2:4])
        return (h * 100 + m) if (0 <= h <= 23 and 0 <= m <= 59) else None
    if len(digits) == 3:
        h, m = int(digits[:1]), int(digits[1:3])
        return (h * 100 + m) if (0 <= h <= 23 and 0 <= m <= 59) else None
    return None


def normalize_step_inputs(
    minutes: int | None,
    step: str | None,
    target_time: str | None,
) -> tuple[int | None, str | None, str | None, bool]:
    """统一清洗并归一化 minutes / step / target_time，杜绝空白串或别名与 sim 端解析分歧。"""
    s_step = str(step or "").strip() or None
    s_tgt = str(target_time or "").strip() or None
    step_m = _parse_step_minutes(s_step)
    eff_min = int(minutes) if minutes is not None else step_m
    if step_m is not None:
        s_step = None
    had_unparsed_jump = False
    if s_tgt is not None:
        hm = _parse_hhmm(s_tgt)
        if hm is not None:
            s_tgt = _canonical_hhmmss(hm)
        else:
            s_tgt = None
            had_unparsed_jump = True
    if s_step is not None:
        hm_s = _parse_hhmm(s_step)
        if hm_s is not None:
            if s_tgt is None:
                s_tgt = _canonical_hhmmss(hm_s)
            s_step = None
        else:
            s_step = None
            had_unparsed_jump = True
    if had_unparsed_jump and eff_min is None and s_tgt is None:
        eff_min = SIM_DEFAULT_STEP_MINUTES
    return eff_min, s_step, s_tgt, had_unparsed_jump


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
    eff_min, eff_step, eff_tgt, had_unparsed_jump = normalize_step_inputs(minutes, step, target_time)
    if not is_viewer_watching(ctrl, now_ts=now_ts):
        return eff_min, eff_step, eff_tgt, ""
    pace = str(ctrl.get("pace") or "normal").strip().lower()
    prof = PACE_PROFILES.get(pace, PACE_PROFILES["normal"])
    max_m = int(prof["max_step_minutes"])

    cur_hm = _parse_hhmm(cur_sim_time) or 830
    tgt_hm = _parse_hhmm(eff_tgt)

    if cur_hm < 925:
        if tgt_hm is not None and tgt_hm <= 930:
            return eff_min, eff_step, eff_tgt, ""
        if eff_min is not None and int(eff_min) <= max_m and tgt_hm is None and not had_unparsed_jump:
            return eff_min, eff_step, eff_tgt, ""
        if (tgt_hm is not None and tgt_hm > 930) or had_unparsed_jump:
            return None, None, "09:30:00", "主人正在实时全屏观战，盘前跨时段跳步已先停靠在 09:30 开盘节点，请先观察开盘盘面后再逐步推进。"

    if eff_min is not None and int(eff_min) > max_m:
        return max_m, None, None, f"主人正在实时观战（{pace} 节拍），单步已自动限幅为 +{max_m} 分钟。"

    if tgt_hm is not None and tgt_hm > cur_hm:
        delta = _hhmm_to_trading_idx(tgt_hm) - _hhmm_to_trading_idx(max(cur_hm, 930))
        if delta > max_m:
            return max_m, None, None, f"主人正在实时观战（{pace} 节拍），大跨度跳转已自动拆解为单步 +{max_m} 分钟，请边走边观察盘面。"
    elif had_unparsed_jump:
        fb_m = min(int(eff_min), max_m) if eff_min is not None else max_m
        return fb_m, None, None, f"主人正在实时观战（{pace} 节拍），未知跨度跳步已自动限幅为 +{fb_m} 分钟。"
    return eff_min, eff_step, eff_tgt, ""


def gate_before_clock_advance(
    storage: ArenaStorage,
    agent_id: str,
    *,
    camp: dict[str, Any] | None = None,
    pause_wait_s: float | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.time,
) -> tuple[bool, dict[str, Any]]:
    """在时钟推进前检查主人暂停锁与导播呼吸间隔；返回 (paused_by_viewer, latest_ctrl)。"""
    now0 = clock_fn()
    ctrl = load_effective_control(storage, agent_id, camp, now_ts=now0)
    if not is_viewer_watching(ctrl, now_ts=now0):
        return False, ctrl

    eff_wait = DEFAULT_PAUSE_WAIT_SEC if pause_wait_s is None else float(pause_wait_s)
    deadline = now0 + max(0.05, eff_wait)
    while bool(ctrl.get("paused")) and is_viewer_watching(ctrl, now_ts=clock_fn()):
        rem = deadline - clock_fn()
        if rem <= 0:
            return True, ctrl
        sleep_fn(min(0.25, rem))
        ctrl = load_effective_control(storage, agent_id, camp, now_ts=clock_fn())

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
            ctrl = load_effective_control(storage, agent_id, camp, now_ts=clock_fn())
            if not is_viewer_watching(ctrl, now_ts=clock_fn()):
                return False, ctrl
            if bool(ctrl.get("paused")):
                return True, ctrl
            sleep_fn(min(0.2, max(0.01, end_iv - clock_fn())))

    path = control_path(storage, agent_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(path):
        doc = read_json_safe(path, None)
        if not isinstance(doc, dict):
            doc = {"schema_version": 1, "agent_id": agent_id}
        doc["last_step_ts"] = clock_fn()
        atomic_write_json(path, doc)
        ctrl = load_effective_control(storage, agent_id, camp, now_ts=clock_fn())
    return False, ctrl


def _public_peers(peers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {k: p[k] for k in ("agent_id", "name", "day_index", "sim_time", "revealed")}
        for p in peers
    ]


def gate_peer_next_day(
    storage: ArenaStorage,
    agent_id: str,
    camp: dict[str, Any],
    *,
    peer_wait_s: float | None = None,
    stale_timeout_s: float = PEER_STALE_TIMEOUT_SEC,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.time,
) -> tuple[bool, list[dict[str, Any]], str]:
    """多宠同场跨日门控：若有活跃同伴尚未完成当日收盘复盘（revealed），等待齐步跨日。"""
    cur_day = int(camp.get("day_index") or 1)
    wait_budget = DEFAULT_PEER_SYNC_WAIT_SEC if peer_wait_s is None else max(0.0, float(peer_wait_s))
    deadline = clock_fn() + wait_budget

    while True:
        now_v = clock_fn()
        peers = list_active_peer_campaigns(storage, agent_id, camp, now_ts=now_v, stale_timeout_s=stale_timeout_s)
        lagging = [
            p for p in peers
            if p["day_index"] < cur_day
            or (p["day_index"] == cur_day and not p["revealed"] and int(p.get("ready_next_day_at") or 0) < cur_day)
        ]
        if not lagging:
            return False, [], ""
        rem = deadline - clock_fn()
        if rem <= 0:
            desc = "、".join(f"「{p['name']}」(第{p['day_index']}日 {p['sim_time']})" for p in lagging[:3])
            msg = (
                f"⏳ 同场时钟同步门控：伙伴 {desc} 仍在完成第 {cur_day} 日盘中推演或收盘复盘，"
                f"你的时钟暂留第 {cur_day} 日收盘等待齐步跨入下一日；请稍候再调用 replay_next_day()。"
            )
            return True, _public_peers(lagging), msg
        sleep_fn(min(0.25, rem))


def gate_peer_intraday(
    storage: ArenaStorage,
    agent_id: str,
    camp: dict[str, Any],
    *,
    minutes: int | None = None,
    step: str | None = None,
    target_time: str | None = None,
    is_jump_anomaly: bool = False,
    max_lead_minutes: int = PEER_MAX_LEAD_MINUTES,
    peer_wait_s: float | None = None,
    stale_timeout_s: float = PEER_STALE_TIMEOUT_SEC,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """多宠同场盘中领跑限幅：防止快宠领先慢宠超过 max_lead_minutes（默认 30 交易分钟）或提前抢跑新交易日。"""
    cur_day = int(camp.get("day_index") or 1)
    cur_hm = _parse_hhmm(str(camp.get("sim_time") or "08:30:00")) or 830
    self_idx = _hhmm_to_trading_idx(cur_hm)
    wait_budget = DEFAULT_PEER_SYNC_WAIT_SEC if peer_wait_s is None else max(0.0, float(peer_wait_s))
    deadline = clock_fn() + wait_budget
    lead_cap = max(5, int(max_lead_minutes))

    eff_min, eff_step, eff_tgt, had_unparsed_jump = normalize_step_inputs(minutes, step, target_time)
    while True:
        now_v = clock_fn()
        peers = list_active_peer_campaigns(storage, agent_id, camp, now_ts=now_v, stale_timeout_s=stale_timeout_s)
        if not peers:
            return {"blocked": False, "minutes": eff_min, "step": eff_step, "target_time": eff_tgt, "clamped": False, "note": "", "force_step": False, "lagging_peers": []}

        prev_day_peers = [p for p in peers if p["day_index"] < cur_day]
        if prev_day_peers:
            rem = deadline - clock_fn()
            if rem <= 0:
                desc = "、".join(f"「{p['name']}」(第{p['day_index']}日 {p['sim_time']})" for p in prev_day_peers[:3])
                return {
                    "blocked": True,
                    "lagging_peers": _public_peers(prev_day_peers),
                    "notice": f"⏳ 同场时钟同步门控：伙伴 {desc} 尚未跨入第 {cur_day} 日，时钟暂留 {str(camp.get('sim_time') or '08:30')[:5]} 等待同日开盘；请稍候再调用 replay_step()。",
                }
            sleep_fn(min(0.25, rem))
            continue

        same_day_peers = [p for p in peers if p["day_index"] == cur_day]
        if not same_day_peers:
            return {"blocked": False, "minutes": eff_min, "step": eff_step, "target_time": eff_tgt, "clamped": False, "note": "", "force_step": False, "lagging_peers": []}

        slowest = min(same_day_peers, key=lambda p: p["trading_idx"])
        cap_idx = min(240, slowest["trading_idx"] + lead_cap)
        if cap_idx >= 240:
            return {"blocked": False, "minutes": eff_min, "step": eff_step, "target_time": eff_tgt, "clamped": False, "note": "", "force_step": False, "lagging_peers": []}

        if self_idx >= cap_idx:
            rem = deadline - clock_fn()
            if rem <= 0:
                lag = [p for p in same_day_peers if p["trading_idx"] + lead_cap <= self_idx] or [slowest]
                desc = "、".join(f"「{p['name']}」({p['sim_time']})" for p in lag[:3])
                return {
                    "blocked": True,
                    "lagging_peers": _public_peers(lag),
                    "notice": f"⏳ 同场时钟同步门控：你当前在 {str(camp.get('sim_time') or '')[:5]}，已领先伙伴 {desc} 达 {lead_cap} 分钟上限；时钟暂未推进，请稍候几秒再继续步进。",
                }
            sleep_fn(min(0.25, rem))
            continue

        allowed_m = max(1, cap_idx - self_idx)
        cap_time = _trading_idx_to_hhmm(cap_idx)
        cap_hm = _parse_hhmm(cap_time) or 1500
        if is_jump_anomaly:
            jmp_idx = min(cap_idx, self_idx + min(20, allowed_m))
            jmp_time = _trading_idx_to_hhmm(jmp_idx)
            return {
                "blocked": False,
                "force_step": True,
                "minutes": None if cur_hm < 930 else (jmp_idx - self_idx),
                "step": None,
                "target_time": jmp_time if cur_hm < 930 else None,
                "clamped": True,
                "note": f"多宠同场同步：伙伴「{slowest['name']}」当前在 {slowest['sim_time']}，异动跳转已限幅至 {jmp_time[:5]}（最大领跑 {lead_cap}m）。",
                "lagging_peers": _public_peers([slowest]),
            }

        tgt_hm = _parse_hhmm(eff_tgt)
        if tgt_hm is not None:
            if tgt_hm > cap_hm:
                note = f"多宠同场同步：伙伴「{slowest['name']}」当前在 {slowest['sim_time']}，本次跳转已先对齐至 {cap_time[:5]}（最大领跑 {lead_cap}m）。"
                if cur_hm < 930:
                    return {"blocked": False, "minutes": None, "step": None, "target_time": cap_time, "clamped": True, "note": note, "force_step": False, "lagging_peers": _public_peers([slowest])}
                return {"blocked": False, "minutes": allowed_m, "step": None, "target_time": None, "clamped": True, "note": note, "force_step": False, "lagging_peers": _public_peers([slowest])}
            return {"blocked": False, "minutes": eff_min, "step": eff_step, "target_time": eff_tgt, "clamped": False, "note": "", "force_step": False, "lagging_peers": []}
        if had_unparsed_jump:
            fb_m = min(int(eff_min), allowed_m) if eff_min is not None else min(20, allowed_m)
            note = f"多宠同场同步：伙伴「{slowest['name']}」当前在 {slowest['sim_time']}，未知跨度跳转已限幅为 +{fb_m} 分钟（最大领跑 {lead_cap}m）。"
            if cur_hm < 930:
                return {"blocked": False, "minutes": None, "step": None, "target_time": cap_time, "clamped": True, "note": note, "force_step": False, "lagging_peers": _public_peers([slowest])}
            return {"blocked": False, "minutes": fb_m, "step": None, "target_time": None, "clamped": True, "note": note, "force_step": False, "lagging_peers": _public_peers([slowest])}

        req_m = int(eff_min) if eff_min is not None else SIM_DEFAULT_STEP_MINUTES
        if req_m > allowed_m:
            note = f"多宠同场同步：伙伴「{slowest['name']}」当前在 {slowest['sim_time']}，单步已限幅至 {cap_time[:5]}（最大领跑 {lead_cap}m）。"
            if cur_hm < 930:
                return {"blocked": False, "minutes": None, "step": None, "target_time": cap_time, "clamped": True, "note": note, "force_step": False, "lagging_peers": _public_peers([slowest])}
            return {
                "blocked": False,
                "minutes": allowed_m,
                "step": None,
                "target_time": None,
                "clamped": True,
                "note": note,
                "force_step": False,
                "lagging_peers": _public_peers([slowest]),
            }
        return {"blocked": False, "minutes": eff_min, "step": eff_step, "target_time": eff_tgt, "clamped": False, "note": "", "force_step": False, "lagging_peers": []}
