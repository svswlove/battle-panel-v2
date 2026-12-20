# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/sentinel_style.py · 性格流派规则卡与外置哨兵心跳可视化状态（零 import tools.*）。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from app.plugins.agent_arena import store as _store

STYLE_PROFILES_META: dict[str, dict[str, Any]] = {
    "balanced": {
        "id": "balanced",
        "label": "全能均衡",
        "summary": "初始偏向均衡分仓与量价基本面结合；数据全量开放，可随复盘反馈自主演化策略与盯盘规则",
        "data_access_text": "全量行情 · 长周期日线（至多 500 根）· F10 / 筹码 / 逐笔 / 快讯无限制",
        "f10_enabled": True,
        "f10_text": "全量开放 F10 财务估值",
        "max_daily_bars": 500,
        "ticks_limit": 50,
        "ticks_text": "全量开放逐笔盘口",
        "sector_top_n_cap": 50,
        "news_limit_cap": 50,
        "max_single_position_pct": 30.0,
        "max_total_position_pct": 85.0,
        "max_stop_loss_1r_pct": 8.0,
        "blocked_wake_rule_types": [],
        "blocked_wake_text": "全部 6 类哨兵自由编排",
        "default_cooldown_min": 10,
        "min_cooldown_min": 1,
        "prefer_fixed_pulses": ["pulse_0900", "pulse_0925", "pulse_1230", "pulse_1440", "pulse_2100_nightly", "pulse_2100_weekly"],
        "pulse_text": "09:00 晨读 · 09:25 竞价 · 12:30 午整 · 14:40 尾审 · 21:00 复盘（周五/六静默、周日周结 · 免扣AP）",
    },
    "short_term": {
        "id": "short_term",
        "label": "短线游资",
        "summary": "初始偏向短线节奏与紧凑 1R 参考；数据全量开放（含长周期日线/F10/逐笔），可随复盘自主演化",
        "data_access_text": "全量行情 · 长周期日线（至多 500 根）· F10 / 筹码 / 逐笔 / 快讯无限制",
        "f10_enabled": True,
        "f10_text": "全量开放 F10 财务估值",
        "max_daily_bars": 500,
        "ticks_limit": 50,
        "ticks_text": "全量开放逐笔盘口",
        "sector_top_n_cap": 50,
        "news_limit_cap": 50,
        "max_single_position_pct": 25.0,
        "max_total_position_pct": 80.0,
        "max_stop_loss_1r_pct": 6.0,
        "blocked_wake_rule_types": [],
        "blocked_wake_text": "全部 6 类哨兵自由编排",
        "default_cooldown_min": 3,
        "min_cooldown_min": 1,
        "prefer_fixed_pulses": ["pulse_0900", "pulse_0925", "pulse_1230", "pulse_1440", "pulse_2100_nightly", "pulse_2100_weekly"],
        "pulse_text": "09:00 晨读 · 09:25 竞价 · 12:30 午整 · 14:40 尾审 · 21:00 复盘（周五/六静默、周日周结 · 免扣AP）",
    },
    "value": {
        "id": "value",
        "label": "价值波段",
        "summary": "初始偏向基本面估值与波段分仓参考；数据与哨兵规则全量开放，可随复盘反馈自主调整",
        "data_access_text": "全量行情 · 长周期日线（至多 500 根）· F10 / 筹码 / 逐笔 / 快讯无限制",
        "f10_enabled": True,
        "f10_text": "全量开放 F10 财务估值",
        "max_daily_bars": 500,
        "ticks_limit": 50,
        "ticks_text": "全量开放逐笔盘口",
        "sector_top_n_cap": 50,
        "news_limit_cap": 50,
        "max_single_position_pct": 35.0,
        "max_total_position_pct": 90.0,
        "max_stop_loss_1r_pct": 12.0,
        "blocked_wake_rule_types": [],
        "blocked_wake_text": "全部 6 类哨兵自由编排",
        "default_cooldown_min": 30,
        "min_cooldown_min": 1,
        "prefer_fixed_pulses": ["pulse_0900", "pulse_0925", "pulse_1230", "pulse_1440", "pulse_2100_nightly", "pulse_2100_weekly"],
        "pulse_text": "09:00 晨读 · 09:25 竞价 · 12:30 午整 · 14:40 尾审 · 21:00 复盘（周五/六静默、周日周结 · 免扣AP）",
    },
}

RULE_TYPE_CN: dict[str, str] = {
    "price_above": "突破上沿",
    "price_below": "跌破下沿",
    "pct_change": "涨跌幅异动",
    "volume_spike": "放量脉冲",
    "sector_move": "板块异动",
    "schedule_time": "定时脉冲",
    "lifeline": "师父锦囊",
}


def get_style_meta(style_profile: str | None) -> dict[str, Any]:
    key = str(style_profile or "balanced").strip().lower()
    return dict(STYLE_PROFILES_META.get(key, STYLE_PROFILES_META["balanced"]))


def _parse_ts(ts_str: Any) -> _dt.datetime | None:
    raw = str(ts_str or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return _dt.datetime.strptime(raw[:19], fmt).replace(tzinfo=_store.TZ_SH)
        except ValueError:
            continue
    return None


def build_sentinel_status(
    store: _store.ArenaPluginStore,
    seat: dict[str, Any] | None,
    *,
    events: list[dict[str, Any]] | None = None,
    wake_inbox: list[dict[str, Any]] | None = None,
    now_dt: _dt.datetime | None = None,
) -> dict[str, Any]:
    """读取外置哨兵心跳 wake_heartbeat.json 与席位 AP / 近期命中统计。"""
    hb_path: Path = store.base_dir / "wake_heartbeat.json"
    hb = _store.read_json_safe(hb_path, None)
    cur_dt = now_dt or _store.now_sh()
    today_d8 = cur_dt.strftime("%Y%m%d")

    state = "NEVER_STARTED"
    state_label = "内置哨兵待命"
    tone = "dim"
    age_sec: int | None = None
    last_hb_at = ""
    interval_s: float | None = None
    pid: int | None = None
    cycle_count = 0
    global_hits_today = 0
    global_t1_muted = 0
    per_agent_hb: dict[str, Any] = {}
    recent_hb_hits: list[dict[str, Any]] = []

    if isinstance(hb, dict):
        last_hb_at = str(hb.get("last_heartbeat_at") or "")
        interval_s = float(hb["interval_s"]) if hb.get("interval_s") not in (None, "") else None
        pid = int(hb["pid"]) if hb.get("pid") not in (None, "") else None
        cycle_count = int(hb.get("cycle_count") or 0)
        same_day = str(hb.get("trade_date") or "") == today_d8
        global_hits_today = int(hb.get("total_hits_today") or 0) if same_day else 0
        global_t1_muted = int(hb.get("total_t1_muted_today") or 0) if same_day else 0
        per_agent_hb = dict(hb.get("per_agent") or {}) if same_day else {}
        recent_hb_hits = [r for r in (hb.get("recent_hits") or []) if isinstance(r, dict)]

        dt_hb = _parse_ts(last_hb_at)
        if dt_hb is not None:
            age_sec = max(0, int((cur_dt - dt_hb).total_seconds()))
        stale_limit = max(60.0, float(interval_s or 15.0) * 3.0)
        raw_status = str(hb.get("status") or "").upper()
        if raw_status == "STOPPED":
            state, state_label, tone = "STOPPED", "后台哨兵已暂停", "paused"
        elif age_sec is None or age_sec > stale_limit:
            state, state_label, tone = "STALE", "等待网关哨兵心跳", "warn"
        elif raw_status == "OFF_HOURS" or str(hb.get("skipped_reason") or "") == "off_trading_hours":
            state, state_label, tone = "OFF_HOURS", "休市待命（内置哨兵在线）", "sleeping"
        else:
            state, state_label, tone = "RUNNING", "内置哨兵自动巡检中", "online"

    aid = str(seat.get("agent_id") or "") if isinstance(seat, dict) else ""
    ap = (seat.get("ap") if isinstance(seat, dict) and isinstance(seat.get("ap"), dict) else {"daily_budget": 8, "used_today": 0, "remaining": 8})
    agent_hb = dict(per_agent_hb.get(aid) or {}) if aid else {}
    ev_list = list(events or [])
    wake_evs = [e for e in ev_list if str(e.get("event_type") or "") == "WAKE_HIT"]
    today_wake_evs = [e for e in wake_evs if str(e.get("trade_date") or "") == today_d8]

    hits_today = max(int(agent_hb.get("hits_today") or 0), len(today_wake_evs))
    t1_muted_today = int(agent_hb.get("t1_muted_today") or 0)
    unread_count = sum(1 for w in (wake_inbox or []) if isinstance(w, dict) and not w.get("read"))

    recent_items: list[dict[str, Any]] = []
    for e in reversed(wake_evs[-10:]):
        pl = e.get("payload") if isinstance(e.get("payload"), dict) else {}
        rtype = str(pl.get("rule_type") or "")
        recent_items.append({
            "ts": str(e.get("ts") or ""),
            "rule_id": str(pl.get("rule_id") or ""),
            "rule_label": RULE_TYPE_CN.get(rtype, "盘中哨兵"),
            "ts_code": str(pl.get("ts_code") or ""),
            "summary": str(pl.get("summary") or ""),
            "ap_remaining": pl.get("ap_remaining"),
        })
    if not recent_items and aid:
        for r in reversed(recent_hb_hits):
            if str(r.get("agent_id") or "") == aid:
                recent_items.append({
                    "ts": str(r.get("ts") or ""),
                    "rule_id": str(r.get("rule_id") or ""),
                    "rule_label": "哨兵命中",
                    "ts_code": "",
                    "summary": str(r.get("summary") or ""),
                    "ap_remaining": None,
                })

    s_doc = seat if isinstance(seat, dict) else {}
    bs = s_doc.get("bound_session") if isinstance(s_doc.get("bound_session"), dict) else {}
    bs_state = str(bs.get("state") or "").upper()
    if s_doc.get("status") == "PAUSED":
        wake_channel_label = "⏸ 休战静音中（0 Token 消耗）"
    elif bs_state == "LOST":
        wake_channel_label = "⚠️ 原看盘会话已清理 · 待换新会话接续"
    elif bs.get("session_id"):
        h_lbl = str(bs.get("host_label") or bs.get("host") or "本机")
        a_lbl = str(bs.get("agent_name") or bs.get("agent_id") or "").strip()
        who = f"{h_lbl} · {a_lbl}" if a_lbl and a_lbl != h_lbl else h_lbl
        wake_channel_label = f"🔒 原会话自动续聊（{who}）"
    else:
        wake_channel_label = "⏳ 报到后自动锁定看盘会话"

    return {
        "state": state,
        "state_label": state_label,
        "tone": tone,
        "wake_channel_label": wake_channel_label,
        "last_heartbeat_at": last_hb_at,
        "age_sec": age_sec,
        "interval_s": interval_s,
        "pid": pid,
        "cycle_count": cycle_count,
        "global_hits_today": global_hits_today,
        "global_t1_muted_today": global_t1_muted,
        "hits_today": hits_today,
        "t1_muted_today": t1_muted_today,
        "total_hits_history": len(wake_evs),
        "unread_count": unread_count,
        "ap": ap,
        "recent_hits": recent_items[:8],
        "start_command": "python -m tools.agent_arena serve --port 8819",
    }
