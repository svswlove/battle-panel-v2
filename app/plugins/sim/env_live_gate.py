# -*- coding: utf-8 -*-
"""app/plugins/sim/env_live_gate.py · 回放盘中情绪动态修复与次日反核门控校准。"""
from __future__ import annotations

from typing import Any


def resolve_intraday_replay_gate(
    md: Any,
    d8: str,
    cutoff: int,
    regime_state: Any,
    sent: dict[str, Any] | None,
    cap_pct: Any,
    gate_status: str,
    *,
    session_id: str = "default",
) -> tuple[dict[str, Any] | None, Any, str]:
    """回放盘中（09:30~14:59）基于无剧透广度识别次日反核/情绪修复，解除昨日冰点静态红灯误拦。"""
    if cutoff < 930 or cutoff >= 1500 or md is None or not d8:
        return sent, cap_pct, gate_status
    hms = f"{cutoff // 100:02d}:{cutoff % 100:02d}:00"
    try:
        br = (md.get_breadth_880_replay(d8, hms, session_id=session_id) or {}).get("today") or {}
    except Exception:  # noqa: BLE001
        return sent, cap_pct, gate_status
    up = int(br.get("up") or 0)
    down = int(br.get("down") or 0)
    lu = int(br.get("limit_up") or 0)
    ld_raw = br.get("limit_down")
    ld = int(ld_raw) if ld_raw is not None else None
    tot = up + down
    if tot <= 0:
        return sent, cap_pct, gate_status
    up_ratio = up / float(tot)
    # 盘中 880006 跌停数缺失（None）时绝不当作 0，避免误触发反核修复条件
    repaired = up_ratio >= 0.48 or (lu >= 25 and ld is not None and ld <= 15 and up_ratio >= 0.42)
    prev_stage = (sent or {}).get("stage")
    if repaired and prev_stage in ("冰点", "退潮"):
        live_sent = {
            **(sent or {}),
            "prev_close_stage": prev_stage,
            "stage": "修复",
            "is_live": True,
            "live_phase": "INTRADAY",
            "live_time": hms[:5],
            "intraday_repair": True,
            "intraday_up_ratio": round(up_ratio, 4),
            "zt_total": lu or (sent or {}).get("zt_total"),
            "dt_total": ld if br.get("limit_down") is not None else (sent or {}).get("dt_total"),
            "up_cnt": up,
            "down_cnt": down,
        }
        eff_cap = max(float(cap_pct or 0.0), 30.0) if (cap_pct is None or float(cap_pct) < 30.0) else cap_pct
        eff_gate = "yellow" if gate_status == "red" else gate_status
        return live_sent, eff_cap, eff_gate
    return sent, cap_pct, gate_status
