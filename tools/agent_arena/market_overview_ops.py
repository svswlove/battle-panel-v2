# -*- coding: utf-8 -*-
"""tools/agent_arena/market_overview_ops.py · 大盘全景按需刷新、盘后 CLOSE 对齐、新旧混装防呆与主线排行组装。"""
from __future__ import annotations

import contextlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import threading
import time
from typing import Any

from tools.agent_arena.auth import ArenaValidationError
from tools.agent_arena.style_profiles import MAX_SECTOR_TOP_N, get_style_profile

TZ_SH = timezone(timedelta(hours=8))
AMV_LIVE_MAX_AGE_S = 180.0
AMV_REFRESH_COOLDOWN_S = 45.0
AMV_REFRESH_TIMEOUT_S = 22.0
_AMV_REFRESH_LOCK = threading.Lock()
_AMV_REFRESH_IN_PROGRESS: set[str] = set()


def _d8(val: Any) -> str:
    return "".join(ch for ch in str(val or "") if ch.isdigit())[:8]


def _d8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 and d8.isdigit() else d8


def _parse_sh_dt(raw: Any) -> datetime | None:
    s = str(raw or "").strip()
    if len(s) < 16:
        return None
    for fmt, cut in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%dT%H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16)):
        with contextlib.suppress(ValueError):
            return datetime.strptime(s[:cut], fmt).replace(tzinfo=TZ_SH)
    return None


def _refresh_stamp_path(client: Any) -> Path | None:
    if not getattr(client, "_owns_client", True):
        return None
    base = str(getattr(client, "base_url", "") or "")
    if not base.startswith(("http://127.0.0.1", "http://localhost")):
        return None
    return Path(tempfile.gettempdir()) / "panel_v2_arena_amv_refresh.stamp"


def _cooldown_active(client: Any, now_m: float) -> bool:
    last_m = float(getattr(client, "_last_amv_refresh_mono", 0.0) or 0.0)
    if last_m > 0.0 and (now_m - last_m) < AMV_REFRESH_COOLDOWN_S:
        return True
    sp = _refresh_stamp_path(client)
    if sp is not None and sp.is_file():
        with contextlib.suppress(OSError):
            if (time.time() - sp.stat().st_mtime) < AMV_REFRESH_COOLDOWN_S:
                return True
    return False


def _touch_cooldown(client: Any, now_m: float) -> None:
    client._last_amv_refresh_mono = now_m
    sp = _refresh_stamp_path(client)
    if sp is not None:
        with contextlib.suppress(OSError):
            sp.write_text(str(time.time()), encoding="utf-8")


def _maybe_refresh_live_amv(client: Any, amv: dict[str, Any], emo: dict[str, Any], now_dt: datetime) -> tuple[dict[str, Any], bool]:
    today_d8, hm = now_dt.strftime("%Y%m%d"), now_dt.strftime("%H:%M")
    amv_d8 = _d8(amv.get("trade_date"))
    reg_d8 = _d8((amv.get("regime") or {}).get("date"))
    emo_d8 = _d8(emo.get("asof"))
    if reg_d8 == today_d8 and hm >= "15:15":
        return amv, False
    asof_dt = _parse_sh_dt(amv.get("asof"))
    asof_hms = asof_dt.strftime("%H:%M:%S") if asof_dt else ""
    in_win = now_dt.weekday() < 5 and "09:25" <= hm <= "15:15"
    post_close_catchup = now_dt.weekday() < 5 and hm > "15:15" and (reg_d8 != today_d8 and (amv_d8 != today_d8 or asof_hms < "15:00:00"))
    need_clock = (in_win and (
        amv_d8 != today_d8
        or asof_dt is None
        or (now_dt - asof_dt).total_seconds() > AMV_LIVE_MAX_AGE_S
        or (hm >= "15:00" and asof_hms < "15:00:00")
    )) or post_close_catchup
    need_emo = bool(emo_d8 == today_d8 and (not amv_d8 or amv_d8 < emo_d8) and (not reg_d8 or reg_d8 < today_d8))
    if not (need_clock or need_emo):
        return amv, False
    refresh_key = f"{id(client)}:{getattr(client, 'base_url', '')}"
    with _AMV_REFRESH_LOCK:
        if refresh_key in _AMV_REFRESH_IN_PROGRESS:
            return amv, True
        now_m = time.monotonic()
        if _cooldown_active(client, now_m):
            return amv, False
        _touch_cooldown(client, now_m)
        _AMV_REFRESH_IN_PROGRESS.add(refresh_key)

    def _bg_refresh() -> None:
        try:
            refreshed = None
            with contextlib.suppress(Exception):
                refreshed = client.request_json("POST", "/api/amv_refresh", use_cache=False, allow_404=True, timeout_s=AMV_REFRESH_TIMEOUT_S)
            if isinstance(refreshed, dict) and refreshed.get("ok") is not False:
                with client._cache_lock:
                    for k in [k for k in client._cache if k.startswith("live|") and "/api/p/amv/summary" in k]:
                        client._cache.pop(k, None)
                with contextlib.suppress(Exception):
                    client._get_optional("/api/p/amv/summary", use_cache=False)
        finally:
            with _AMV_REFRESH_LOCK:
                _AMV_REFRESH_IN_PROGRESS.discard(refresh_key)

    threading.Thread(target=_bg_refresh, name="arena-amv-refresh", daemon=True).start()
    return amv, True


def build_market_overview(
    client: Any,
    *,
    sim_session: str | None = None,
    compact: bool = True,
    sections: list[str] | None = None,
    sim_day: str = "",
    now_dt: datetime | None = None,
    normalize_series_fn: Any,
) -> dict[str, Any]:
    day_tag = str(sim_day or "").strip()
    day_kw = {"cache_tag": day_tag} if day_tag else {}
    valid_secs = {"latest", "amv", "breadth", "emotion", "panic"}
    raw_secs = [sections] if isinstance(sections, str) else (sections or [])
    want = {str(x).strip().lower() for x in raw_secs if str(x).strip()}
    if bad := sorted(want - valid_secs):
        raise ArenaValidationError(
            f"非法 sections={bad}（可选: {sorted(valid_secs)}）",
            error_code="invalid_sections",
            details={"invalid_sections": bad, "valid_sections": sorted(valid_secs), "fix_hint": "请传 sections=['latest'/'amv'/'breadth'/'emotion'/'panic']，或省略返回全部。"},
        )
    need_amv = not want or bool(want & {"latest", "amv", "breadth"})
    need_emo = not want or bool(want & {"latest", "emotion"})
    need_panic = not want or bool(want & {"latest", "panic"})
    amv = client._get_optional("/api/p/amv/summary", use_cache=True, sim_session=sim_session, **day_kw) if need_amv else {}
    if sim_session and need_amv and ((amv.get("regime") or {}).get("state") is None or amv.get("_error")):
        retry_amv = client._get_optional("/api/p/amv/summary", use_cache=False, sim_session=sim_session, **day_kw)
        if isinstance(retry_amv, dict) and not retry_amv.get("_error"):
            amv = retry_amv
    emo = client._get_optional("/api/p/emotion/meta", use_cache=True, sim_session=sim_session, **day_kw) if need_emo else {}
    emo_pay = client._get_optional("/api/p/emotion/payload", params={"history_days": 3}, use_cache=True, sim_session=sim_session, **day_kw) if need_emo else {}
    panic = client._get_optional("/api/panic", use_cache=True, sim_session=sim_session, **day_kw) if need_panic else {}

    cur_now = now_dt or datetime.now(TZ_SH)
    amv_refreshing = False
    if sim_session is None and need_amv:
        amv, amv_refreshing = _maybe_refresh_live_amv(client, amv, emo, cur_now)

    reg_obj = dict(amv.get("regime") or {})
    cap_obj = dict(amv.get("position_cap") or {})
    breadth = dict(amv.get("breadth") or {}) if isinstance(amv.get("breadth"), dict) else {}
    eff_trade_date, eff_asof, eff_phase, eff_amv_pct = amv.get("trade_date"), amv.get("asof"), amv.get("phase"), amv.get("amv_pct")
    live_last_asof = amv.get("asof")

    today_d8, hm, is_weekday = cur_now.strftime("%Y%m%d"), cur_now.strftime("%H:%M"), cur_now.weekday() < 5
    orig_amv_d8, reg_d8, cap_d8, emo_d8 = _d8(eff_trade_date), _d8(reg_obj.get("date")), _d8(cap_obj.get("trade_date")), _d8(emo.get("asof"))
    amv_d8 = orig_amv_d8
    amv_probe_asof: str | None = None
    raw_asof_d8 = _d8(eff_asof)
    if sim_session is None and orig_amv_d8 and raw_asof_d8 and raw_asof_d8 > orig_amv_d8:
        amv_probe_asof = str(eff_asof)
        reg_asof = reg_obj.get("asof")
        eff_asof = str(reg_asof) if (reg_asof and _d8(reg_asof) == orig_amv_d8) else _d8_to_iso(orig_amv_d8)
    asof_dt = _parse_sh_dt(eff_asof)
    asof_hms = asof_dt.strftime("%H:%M:%S") if asof_dt else ""
    reg_gen_dt = _parse_sh_dt(reg_obj.get("generated_at"))
    reg_eod_confirmed = bool(cap_d8 == reg_d8 or (reg_gen_dt and reg_gen_dt.strftime("%H:%M:%S") >= "15:00:00") or (reg_obj.get("pct") is not None and reg_d8 == today_d8 and hm >= "15:05"))
    has_eod_metrics = bool(reg_d8 and reg_eod_confirmed)
    # 当日 15:05 后 EOD 已落盘、周末休市、或新交易日盘前（上游尚未写入今日新快照且前一日 EOD 已确权）均合成正式 CLOSE 基线
    allow_eod_close = bool(
        sim_session is None and need_amv and has_eod_metrics and amv_probe_asof is None
        and (
            (reg_d8 == today_d8 and hm >= "15:05")
            or ((not is_weekday) and (not amv_d8 or reg_d8 >= amv_d8))
            or (is_weekday and reg_d8 < today_d8 and (not amv_d8 or reg_d8 >= amv_d8))
        )
        and (not amv_d8 or reg_d8 > amv_d8 or (str(eff_phase or "").upper() not in ("CLOSE", "POST_CLOSE") and (not asof_hms or asof_hms < "15:00:00")))
    )
    breadth_lag_on_close = False
    reasons: list[str] = []
    if allow_eod_close:
        reg_iso = _d8_to_iso(reg_d8)
        eff_trade_date, eff_phase, eff_asof = reg_iso, "CLOSE", f"{reg_iso} 15:00:00"
        if reg_obj.get("pct") is not None:
            eff_amv_pct = reg_obj.get("pct")
        all_a = client._get_optional("/api/p/amv/all_a", use_cache=True)
        if isinstance(all_a, dict) and _d8(all_a.get("date")) == reg_d8 and all_a.get("up_count") is not None:
            breadth = {"advance": int(all_a["up_count"]), "decline": int(all_a.get("down_count") or 0), "source": "all_a_close"}
        elif orig_amv_d8 != reg_d8:
            breadth, breadth_lag_on_close = {}, True
            reasons.append("close_breadth_unavailable: 缺当日 all_a 收盘涨跌家数，已清空跨日旧广度")
        else:
            breadth = {**breadth, "asof": live_last_asof, "is_intraday_tail": True} if breadth else {}
            breadth_lag_on_close = True
            reasons.append(f"breadth_intraday_tail: 涨跌家数停在盘中 {live_last_asof}（缺收盘 all_a 汇总）")
        amv_d8 = reg_d8

    b_up = int(breadth.get("up") if breadth.get("up") is not None else (breadth.get("advance") or 0))
    b_dn = int(breadth.get("down") if breadth.get("down") is not None else (breadth.get("decline") or 0))
    intraday_mood = ("普涨修复" if (ur := b_up / float(b_up + b_dn)) >= 0.55 else ("分化震荡" if ur >= 0.40 else "普跌承压")) if (b_up + b_dn) > 0 else None

    amv_err = bool(need_amv and (amv.get("_error") or (reg_obj.get("state") is None and eff_amv_pct is None and not amv_d8)))
    amv_lag_emo = bool(amv_d8 and emo_d8 and amv_d8 < emo_d8)
    amv_lag_weekday = bool(sim_session is None and need_amv and is_weekday and hm >= "08:30" and amv_d8 and amv_d8 < today_d8 and (emo_d8 == today_d8 or reg_d8 == amv_d8))
    intraday_tail_pending_eod = bool(
        sim_session is None and need_amv and is_weekday and hm >= "15:05"
        and amv_d8 == today_d8 and str(eff_phase or "").upper() not in ("CLOSE", "POST_CLOSE")
        and (not asof_hms or asof_hms < "15:00:00")
    )
    replay_amv_empty = bool(sim_session and need_amv and reg_obj.get("state") is None)
    if not need_amv:
        amv_stale: bool | None = None
        fresh_reason = "amv_section_skipped"
    else:
        amv_stale = bool(
            amv_err or amv_lag_emo or amv_lag_weekday or replay_amv_empty
            or (intraday_tail_pending_eod and hm >= "15:15") or bool(amv.get("stale"))
        )
        if amv_err:
            reasons.append(f"amv_unavailable: {amv.get('_error') or 'empty_amv_summary'}")
        if amv_lag_emo:
            reasons.append(f"amv_stale_vs_emotion: AMV 快照停在 {eff_asof or eff_trade_date}，早于情绪日期 {emo.get('asof')}")
        elif amv_lag_weekday:
            lbl = "盘前尚未开盘" if hm < "09:25" else "盘中未刷新"
            reasons.append(f"amv_prev_trading_day: 当前 {today_d8} {lbl}，AMV 仍为上一交易日 {eff_asof or eff_trade_date} 快照")
        if intraday_tail_pending_eod:
            reasons.append(f"intraday_tail_pending_eod: 最新为盘中 {eff_asof or eff_trade_date} 快照（非收盘定格值，盘后日结 CLOSE 尚未落盘）")
        if replay_amv_empty:
            reasons.append("replay_amv_unavailable: 当前回放时点 AMV 体制未就绪")
        if amv.get("stale_reason"):
            reasons.append(str(amv["stale_reason"]))
        if amv_d8 and cap_d8 and cap_d8 != amv_d8:
            reasons.append(f"position_cap_eod_lag: 仓位上限沿用 {cap_obj.get('trade_date')} 盘后日结档位（盘中不重算）")
        if sim_session and breadth.get("limit_down") is None and breadth.get("limit_down_note"):
            reasons.append(f"replay_intraday_limit_down_unavailable: {breadth['limit_down_note']}")
        fresh_reason = "；".join(reasons) if reasons else "ok"

    mixed_asof = bool(breadth_lag_on_close or (amv_d8 and emo_d8 and amv_d8 != emo_d8) or (amv_d8 and cap_d8 and amv_d8 != cap_d8))
    cap_pct = cap_obj.get("final_pct")
    cap_note = str(cap_obj.get("note") or "")
    neutral_tail = "trend_baseline_ref_pct（兼容字段 position_cap_pct）仅为面板右侧趋势基准参考值（基于盘后 AMV≥MA10 趋势多头家数占比，非盘中涨跌家数 breadth.advance），竞技场零拦截零扣分，各流派可顺向或逆向自由使用"
    if "非盘中涨跌家数" not in cap_note:
        cap_note = (f"{cap_note}；" if cap_note else "") + neutral_tail

    ref_today_d8 = _d8(sim_day) if sim_session else (today_d8 if is_weekday else amv_d8)
    emo_is_prev = bool(emo_d8 and not emo.get("is_live") and ((ref_today_d8 and emo_d8 < ref_today_d8) or (amv_d8 and emo_d8 < amv_d8)))
    zt_prev = zb_prev = max_lb_prev = promo_pct = None
    if isinstance(emo_pay, dict) and not emo_pay.get("_error"):
        hist_e = [r for r in (emo_pay.get("history") or []) if isinstance(r, dict)]
        td_e = emo_pay.get("today") if isinstance(emo_pay.get("today"), dict) else None
        all_e = hist_e + ([td_e] if td_e and (not hist_e or _d8(td_e.get("date")) != _d8(hist_e[-1].get("date"))) else [])
        prev_cands = [r for r in all_e if ref_today_d8 and _d8(r.get("date")) and _d8(r.get("date")) < ref_today_d8]
        prev_er = prev_cands[-1] if prev_cands else (hist_e[-1] if len(all_e) >= 2 and hist_e else None)
        cur_er = next((r for r in reversed(all_e) if ref_today_d8 and _d8(r.get("date")) == ref_today_d8), None)
        if isinstance(prev_er, dict):
            if prev_er.get("zt_total") is not None: zt_prev = int(round(float(prev_er["zt_total"])))
            if prev_er.get("height") is not None: max_lb_prev = int(round(float(prev_er["height"])))
            zt_ev = float(prev_er.get("zt_ever") or 0.0)
            if zt_ev > 0 and zt_prev is not None:
                zb_prev = round(max(0.0, (zt_ev - zt_prev) / zt_ev * 100.0), 2)
            elif prev_er.get("reseal_rate") is not None:
                zb_prev = round(max(0.0, 100.0 - float(prev_er["reseal_rate"])), 2)
        if isinstance(cur_er, dict) and cur_er.get("promotion_2b") is not None and (not sim_session or eff_phase not in ("pre_open", "open_auction")):
            if sim_session or not is_weekday or hm >= "09:30" or cur_er.get("is_live") or str(cur_er.get("live_phase") or "").upper() == "CLOSE":
                promo_pct = round(float(cur_er["promotion_2b"]) * 100.0, 2)

    is_intraday_snap = str(eff_phase or "").upper() not in ("CLOSE", "POST_CLOSE", "")
    eod_backfilled_on_intraday = bool(sim_session is None and is_intraday_snap and amv_d8 and cap_d8 == amv_d8)

    latest: dict[str, Any] = {
        "trade_date": eff_trade_date or emo.get("asof") or panic.get("trade_date"),
        "asof": eff_asof or panic.get("asof"),
        "phase": eff_phase or emo.get("live_phase"),
        "amv_regime": reg_obj.get("state"),
        "amv_pct": eff_amv_pct,
        "amv_asof": eff_asof,
        "position_cap_pct": None if eod_backfilled_on_intraday else cap_pct,
        "trend_baseline_ref_pct": None if eod_backfilled_on_intraday else cap_pct,
        "position_cap_date": None if eod_backfilled_on_intraday else (cap_obj.get("trade_date") or eff_trade_date),
        "position_cap_is_reference": True,
        "emotion_score": emo.get("score"),
        "emotion_stage": emo.get("stage") or emo.get("band"),
        "emotion_asof": emo.get("asof"),
        "emotion_is_prev_close": emo_is_prev,
        "amv_stale": amv_stale,
        "mixed_asof": mixed_asof,
        "freshness_reason": fresh_reason,
        "intraday_breadth_mood": intraday_mood,
        "panic_value": panic.get("value"),
        "panic_state": panic.get("state") or panic.get("stage"),
        "breadth": breadth,
    }
    if has_eod_metrics:
        latest["eod"] = {
            "trade_date": cap_obj.get("trade_date") or _d8_to_iso(reg_d8),
            "position_cap_date": cap_obj.get("trade_date") or _d8_to_iso(reg_d8),
            "position_cap_pct": cap_pct,
            "amv_regime": reg_obj.get("state"),
            "amv_pct": reg_obj.get("pct"),
        }
    if zt_prev is not None or max_lb_prev is not None or promo_pct is not None:
        latest["zt_count_prev_day"] = zt_prev
        latest["zb_rate_prev_day"] = zb_prev
        latest["max_lianban_prev_day"] = max_lb_prev
        latest["lianban_promotion_pct"] = promo_pct
    if cap_note and not compact:
        latest["position_cap_note"] = cap_note
    if amv_refreshing:
        latest["amv_refreshing"] = True
    if live_last_asof and live_last_asof != eff_asof:
        latest["amv_live_last_asof"] = live_last_asof
    if amv_probe_asof:
        latest["amv_probe_asof"] = amv_probe_asof
    if (amv_lag_emo or amv_lag_weekday) and reg_d8 == amv_d8 and reg_obj.get("pct") is not None:
        latest["prev_eod_amv_pct"] = reg_obj.get("pct")
    if compact and not want:
        res_c: dict[str, Any] = {"ok": True, "compact": True, "latest": latest}
        if amv_refreshing:
            res_c["amv_refreshing"] = True
        return res_c

    panic_series = normalize_series_fn(panic.get("series") if isinstance(panic.get("series"), list) else [], limit=3 if compact else 15)
    reg_raw = {k: reg_obj.get(k) for k in ("state", "date", "asof", "pct", "amv", "ma10") if k in reg_obj} if compact else reg_obj
    cap_raw = {k: cap_obj.get(k) for k in ("trade_date", "final_pct", "base_pct", "regime") if k in cap_obj} if compact else cap_obj
    if cap_note and not compact and "note" not in cap_raw:
        cap_raw["note"] = cap_note
    out: dict[str, Any] = {"ok": True, "latest": latest}
    if compact:
        out["compact"] = True
    if amv_refreshing:
        out["amv_refreshing"] = True
    if not want or "amv" in want:
        out["amv"] = {"trade_date": eff_trade_date, "asof": eff_asof, "phase": eff_phase, "amv": amv.get("amv"), "amv_pct": eff_amv_pct, "regime": reg_raw, "position_cap": cap_raw, "breadth": breadth}
    if not want or "emotion" in want:
        out["emotion"] = {k: emo.get(k) for k in ("asof", "score", "band", "stage", "is_live", "live_phase", "live_time")}
    if not want or "panic" in want:
        out["panic"] = {"asof": panic.get("asof"), "value": panic.get("value"), "state": panic.get("state"), "stage": panic.get("stage"), **({} if compact else {"series": panic_series})}
    return out


def build_sector_leaders(
    client: Any,
    *,
    level: str = "L2",
    top_n: int = 8,
    sector_code: str | None = None,
    style_profile: str = "balanced",
    sim_session: str | None = None,
    compact: bool = True,
    sim_date: str = "",
    sim_time: str = "",
    normalize_series_fn: Any,
) -> dict[str, Any]:
    prof = get_style_profile(style_profile)
    req_top_n = int(top_n if top_n is not None else 8)
    eff_top_n = max(1, min(MAX_SECTOR_TOP_N, req_top_n))
    tag_s = f"{_d8(sim_date)}@{str(sim_time or '').strip()}".strip("@")
    tag_kw = {"cache_tag": tag_s} if tag_s else {}
    ml = client._get_optional("/api/p/sector/mainline", use_cache=True, sim_session=sim_session, **tag_kw)
    level_u = str(level or "L2").strip().upper()
    rank = client._get_optional("/api/p/sector/rank", params={"level": level_u, "period": 1}, use_cache=True, sim_session=sim_session, **tag_kw)
    raw_sectors = [s for s in (ml.get("sectors") if isinstance(ml.get("sectors"), list) else []) if isinstance(s, dict)]
    rank_rows = [r for r in (rank.get("rows") or []) if isinstance(r, dict)]
    rank_rows.sort(key=lambda r: int(r.get("rank") or 9999))
    intraday_pct_rows = sorted(
        [r for r in rank_rows if isinstance(r.get("real_pct"), (int, float))],
        key=lambda r: float(r.get("real_pct") or -999.0), reverse=True,
    )
    live_ml = [s for s in raw_sectors if isinstance(s.get("pct"), (int, float)) and str(s.get("state") or "").strip().upper() != "PRE_MARKET"]
    is_replay_ctx = bool(sim_session or ml.get("replay_synthesized"))
    has_intraday_pct = bool(live_ml or intraday_pct_rows)
    if raw_sectors and has_intraday_pct:
        if live_ml:
            non_pre = [s for s in raw_sectors if str(s.get("state") or "").strip().upper() != "PRE_MARKET"]
            if is_replay_ctx:
                raw_sectors = sorted(live_ml, key=lambda s: (-float(s.get("pct") or 0.0), -float(s.get("mainline_score") or 0.0)))
            else:
                tail_hist = [s for s in non_pre if not isinstance(s.get("pct"), (int, float))]
                raw_sectors = [s for s in non_pre if isinstance(s.get("pct"), (int, float))] + tail_hist
        elif is_replay_ctx and intraday_pct_rows:
            by_code_old = {str(s.get("code") or ""): s for s in raw_sectors if s.get("code")}
            synth_rows: list[dict[str, Any]] = []
            for idx_r, rk_row in enumerate(intraday_pct_rows):
                rc = str(rk_row.get("code") or "")
                old_s = by_code_old.get(rc, {})
                rp = float(rk_row["real_pct"])
                rk_num = int(rk_row.get("rank") or (idx_r + 1))
                sc = round(max(40.0, 95.0 - min(45.0, (rk_num - 1) * 1.5) + rp * 2.5), 1)
                grade = "S" if idx_r == 0 and rp >= 1.5 else ("A" if idx_r < 3 else "B")
                synth_rows.append({
                    "code": rc, "name": rk_row.get("name") or old_s.get("name"), "level": level_u,
                    "grade": grade, "state": "REPLAY_LIVE", "lifecycle_cn": "回放盘中领涨",
                    "mainline_score": sc, "pct": rp,
                    "leaders": old_s.get("leaders") or [], "core_mids": old_s.get("core_mids") or [],
                })
            raw_sectors = synth_rows
    lead_lim, mid_lim = (2, 1) if compact else (5, 3)
    mainline_top: list[dict[str, Any]] = []
    rep_meta: list[tuple[str, set[str]]] = []
    for s in raw_sectors:
        if not isinstance(s, dict):
            continue
        m_tid = str(s.get("macro_theme_id") or "").strip()
        m_tnm = str(s.get("macro_theme_name") or "").strip()
        s_lcodes = {str(x["code6"]).strip() for x in (s.get("leaders") or [])[:4] if isinstance(x, dict) and x.get("code6")}
        matched_idx: int | None = None
        for r_idx, (r_tid, r_codes) in enumerate(rep_meta):
            same_chain = bool(m_tid and r_tid and m_tid == r_tid)
            min_n = min(len(s_lcodes), len(r_codes))
            high_overlap = bool(min_n >= 2 and (len(s_lcodes & r_codes) / float(min_n)) >= 0.5)
            if same_chain or high_overlap:
                matched_idx = r_idx
                break
        if matched_idx is not None:
            mainline_top[matched_idx].setdefault("folded_siblings", []).append({
                "code": s.get("code"), "name": s.get("name"), "grade": s.get("grade"), "pct": s.get("pct"),
            })
            rep_meta[matched_idx] = (rep_meta[matched_idx][0], rep_meta[matched_idx][1] | s_lcodes)
            continue
        if len(mainline_top) >= eff_top_n:
            continue
        s_pct = s.get("pct")
        s_grade = s.get("grade")
        is_div = bool(s_grade in ("S", "A") and isinstance(s_pct, (int, float)) and float(s_pct) <= -1.5)
        item_ml: dict[str, Any] = {
            "rank": len(mainline_top) + 1, "code": s.get("code"), "name": s.get("name"), "level": s.get("level"),
            "grade": s_grade, "grade_basis": "multi_day_structure", "intraday_divergence": is_div,
            "state": s.get("state"), "lifecycle_cn": s.get("lifecycle_cn"),
            "mainline_score": s.get("mainline_score"), "pct": s_pct,
            "crowd_score": s.get("crowd_score"), "echelon_health": s.get("echelon_health"),
            "leaders": (s.get("leaders") or [])[:lead_lim], "core_mids": (s.get("core_mids") or [])[:mid_lim],
        }
        if m_tid or m_tnm:
            item_ml["chain_id"] = m_tid or s.get("code")
            item_ml["chain_name"] = m_tnm or s.get("name")
        mainline_top.append(item_ml)
        rep_meta.append((m_tid, s_lcodes))
    intraday_pct_top = intraday_pct_rows[:eff_top_n]
    if compact:
        _trim_rk = lambda rows: [{k: r.get(k) for k in ("code", "name", "rank", "weight", "amv_pct", "real_pct") if k in r} for r in rows]
        rank_slice, intraday_pct_top = _trim_rk(rank_rows[:eff_top_n]), _trim_rk(intraday_pct_top)
    else:
        rank_slice = rank_rows[:eff_top_n]
    amv_sum = client._get_optional("/api/p/amv/summary", use_cache=True, sim_session=sim_session, **tag_kw)
    amv_reg = (ml.get("amv_regime") or {}).get("state") or (amv_sum.get("regime") or {}).get("state")
    ref_d8, sol_asof = _d8(amv_sum.get("trade_date")), ml.get("asof") or rank.get("date")
    live_date = rank.get("real_pct_date") or ml.get("live_date")
    eff_asof = live_date or sol_asof
    eff_d8 = _d8(eff_asof)
    live_active = bool(rank.get("real_pct_live") or ml.get("live_pct_applied") or (is_replay_ctx and has_intraday_pct))
    is_stale = bool(ref_d8 and eff_d8 and eff_d8 < ref_d8 and not live_active)
    top_ml = mainline_top[0] if mainline_top else ({**(intraday_pct_top[0] if intraday_pct_top else rank_rows[0]), "source": "rank_top_fallback"} if rank_rows else None)
    scored_ml = [s for s in mainline_top if isinstance(s.get("mainline_score"), (int, float))]
    top_by_score = max(scored_ml, key=lambda s: float(s["mainline_score"])) if scored_ml else top_ml
    sorted_by = "replay_intraday_pct_desc" if (ml.get("replay_synthesized") or (is_replay_ctx and has_intraday_pct)) else "grade_desc_then_mainline_score_desc"
    out: dict[str, Any] = {
        "ok": True,
        "style_profile": prof["id"],
        "latest": {
            "asof": eff_asof, "solidified_asof": sol_asof, "live_asof": ml.get("live_asof") or live_date,
            "stale": is_stale,
            "stale_reason": f"板块静态日结库停留在 {sol_asof}（早于 {amv_sum.get('trade_date')} 且暂无盘中叠加）" if is_stale else "",
            "amv_regime": amv_reg, "mkt_state3": ml.get("mkt_state3") or None,
            "mainline_sorted_by": sorted_by,
            "top_mainline": top_ml, "top_by_score": top_by_score,
            "real_pct_live": live_active, "live_phase": rank.get("live_phase") or ml.get("live_phase"),
        },
        "mainline_top": mainline_top, "intraday_pct_top": intraday_pct_top,
    }
    if compact:
        out["compact"] = True
    else:
        out["rank_top"] = rank_slice
    if eff_top_n != req_top_n:
        out["top_n_requested"], out["top_n_effective"], out["top_n_clamped"] = req_top_n, eff_top_n, True
    if not rank_rows:
        out["rank_note"] = f"level={level_u} 暂无排行数据（当前板块排行主库通常提供 level='L2'）。"
    if not mainline_top and ml.get("sim_sealed"):
        out["mainline_sealed_note"] = "回放态已封存现态主线池防剧透，latest.top_mainline 已回退至实时/历史活跃市值榜首（详见 rank_top）。"
    if sector_code:
        ld = client._get_optional(f"/api/p/sector/leaders/{sector_code}", params={"days": 10, "top_n": eff_top_n}, use_cache=True, sim_session=sim_session, **tag_kw)
        out["sector_leaders"] = normalize_series_fn(ld.get("rows") if isinstance(ld.get("rows"), list) else [])
    return out
