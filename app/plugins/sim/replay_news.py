# -*- coding: utf-8 -*-
"""app/plugins/sim/replay_news.py · 全景模拟增量快讯评估、会话去重与 S 级自动暂停。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import threading
from typing import Any

from app.core.contract import get_hook
from app.plugins.sim._helpers import TZ_SH as _TZ_SH, norm_date8, norm_hms, open_db, parse_hhmm
from app.plugins.sim.matching import normalize_ts_code

GRADE_RANK: dict[str, int] = {"S": 3, "A": 2, "B": 1, "C": 0}
VALID_POPUP_MODES: frozenset[str] = frozenset({"mine_s_plus", "s_only", "sa", "off"})
VALID_AUTO_PAUSE_MODES: frozenset[str] = frozenset({"mine_s", "all_s", "off"})
_MODE_ALIASES: dict[str, str] = {
    "default": "mine_s_plus", "mine": "mine_s_plus", "s_or_mine_a": "mine_s_plus",
    "s": "s_only", "all_sa": "sa", "s_a": "sa", "silent": "off", "none": "off",
}
_PAUSE_ALIASES: dict[str, str] = {"true": "all_s", "1": "all_s", "s": "all_s", "false": "off", "0": "off", "none": "off"}

_EMIT_LOCK = threading.RLock()
_SESSION_EMITTED: dict[tuple[str, str], dict[str, str]] = {}
_BASELINE_SEEDED: set[tuple[str, str]] = set()
_MAX_TRACKED_SESSIONS = 64


def normalize_popup_mode(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    s = _MODE_ALIASES.get(s, s)
    return s if s in VALID_POPUP_MODES else "mine_s_plus"


def normalize_news_auto_pause(raw: Any) -> str:
    if isinstance(raw, bool):
        return "all_s" if raw else "off"
    s = str(raw or "").strip().lower()
    if not s:
        return "mine_s"
    s = _PAUSE_ALIASES.get(s, s)
    return s if s in VALID_AUTO_PAUSE_MODES else "mine_s"


def clear_replay_news_session(uid: str | None = None) -> None:
    with _EMIT_LOCK:
        if not uid:
            _SESSION_EMITTED.clear()
            _BASELINE_SEEDED.clear()
            return
        u = str(uid)
        for k in [k for k in _SESSION_EMITTED if k[0] == u]:
            _SESSION_EMITTED.pop(k, None)
        for k in [k for k in _BASELINE_SEEDED if k[0] == u]:
            _BASELINE_SEEDED.discard(k)


def _to_ts(date8: str, time_hms: str) -> int:
    d8, hms = norm_date8(date8), norm_hms(time_hms, "15:00:00")
    if len(d8) != 8:
        return 0
    try:
        return int(_dt.datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S").replace(tzinfo=_TZ_SH).timestamp())
    except ValueError:
        return 0


def _end_of_min_ts(date8: str, hhmm: int) -> int:
    return _to_ts(date8, f"{hhmm // 100:02d}:{hhmm % 100:02d}:59")


def _ts_to_hhmm(ts: int) -> int:
    dt_sh = _dt.datetime.fromtimestamp(int(ts), tz=_TZ_SH)
    return dt_sh.hour * 100 + dt_sh.minute


def focus_codes6_for_state(state: dict[str, Any] | None) -> set[str]:
    if not isinstance(state, dict):
        return set()
    raw = list(state.get("watchlist") or []) + [
        k for k, v in (state.get("positions") or {}).items() if isinstance(v, dict) and int(v.get("qty") or 0) > 0
    ]
    return {ts.split(".")[0] for x in raw if (ts := normalize_ts_code(str(x or "")))}


def _call_delta_hook(
    date8: str, prev_ts: int, curr_ts: int, focus_codes: set[str],
    *, md: Any = None, fallback: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]] | None:
    default_out = [] if fallback is None else fallback
    if not callable(hook := get_hook("news.replay_delta")):
        return None if fallback is None else default_out
    reader = getattr(getattr(md, "_ctx", None), "db_read", None) if md is not None else None
    try:
        kw: dict[str, Any] = {"date8": date8, "prev_ts": int(prev_ts), "curr_ts": int(curr_ts), "focus_codes": set(focus_codes)}
        if callable(reader):
            kw["db_read_fn"] = reader
        res = hook(**kw)
        return [dict(r) for r in res if isinstance(r, dict)] if isinstance(res, list) else default_out
    except TypeError:
        try:
            res = hook(date8=date8, prev_ts=int(prev_ts), curr_ts=int(curr_ts), focus_codes=set(focus_codes))
            return [dict(r) for r in res if isinstance(r, dict)] if isinstance(res, list) else default_out
        except Exception:  # noqa: BLE001
            return None if fallback is None else default_out
    except Exception:  # noqa: BLE001
        return None if fallback is None else default_out


def _ensure_baseline_seeded(uid: str, d8: str, init_ts: int, focus_codes: set[str], *, md: Any = None) -> dict[str, str]:
    skey = (str(uid), norm_date8(d8))
    with _EMIT_LOCK:
        if skey not in _SESSION_EMITTED:
            while len(_SESSION_EMITTED) >= _MAX_TRACKED_SESSIONS:
                oldest = next(iter(_SESSION_EMITTED))
                _SESSION_EMITTED.pop(oldest, None)
                _BASELINE_SEEDED.discard(oldest)
            _SESSION_EMITTED[skey] = {}
        already = skey in _BASELINE_SEEDED
    if not already and init_ts > 0:
        base_rows = _call_delta_hook(d8, 0, init_ts, focus_codes, md=md, fallback=[]) or []
        with _EMIT_LOCK:
            emitted = _SESSION_EMITTED.setdefault(skey, {})
            if skey not in _BASELINE_SEEDED:
                for r in base_rows:
                    if ckey := str(r.get("cluster_key") or r.get("uid") or "").strip():
                        g = str(r.get("grade") or "B").upper()
                        if GRADE_RANK.get(g, 0) > GRADE_RANK.get(emitted.get(ckey, ""), -1):
                            emitted[ckey] = g
                _BASELINE_SEEDED.add(skey)
    with _EMIT_LOCK:
        return dict(_SESSION_EMITTED.get(skey) or {})


def matches_popup_mode(row: dict[str, Any], mode: str) -> bool:
    m = normalize_popup_mode(mode)
    if m == "off" or row.get("is_noise"):
        return False
    g = str(row.get("grade") or "B").upper()
    if g not in ("S", "A"):
        return False
    if m == "s_only":
        return g == "S"
    if m == "sa":
        return True
    return g == "S" or (bool(row.get("mine")) and g in ("S", "A"))


def matches_auto_pause(row: dict[str, Any], pause_mode: str) -> bool:
    pm = normalize_news_auto_pause(pause_mode)
    if pm == "off" or row.get("is_noise") or str(row.get("grade") or "").upper() != "S":
        return False
    return bool(row.get("mine")) if pm == "mine_s" else True


def sort_popup_news(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _prio(r: dict[str, Any]) -> tuple[int, int, int, str]:
        g = str(r.get("grade") or "B").upper()
        tier = 3 if (g == "S" and r.get("mine")) else (2 if g == "S" else (1 if r.get("mine") else 0))
        ts = int(r.get("trigger_ts") or r.get("source_ts") or 0)
        return (-tier, -ts, -int(r.get("importance") or 1), str(r.get("uid") or ""))
    return sorted(rows, key=_prio)


def _is_unemitted_or_upgraded(row: dict[str, Any], emitted: dict[str, str]) -> tuple[bool, bool]:
    ckey = str(row.get("cluster_key") or row.get("uid") or "").strip()
    if not ckey:
        return False, False
    cur_g = str(row.get("grade") or "B").upper()
    prev_g = emitted.get(ckey)
    if prev_g is None:
        return True, False
    upgraded = GRADE_RANK.get(cur_g, 0) > GRADE_RANK.get(prev_g, 0)
    return upgraded, upgraded


def find_news_auto_pause_stop(
    uid: str, d8: str, prev_hms: str, planned_hms: str, focus_codes: set[str], auto_pause_mode: Any, *, md: Any = None,
) -> tuple[int | None, dict[str, Any] | None]:
    pm = normalize_news_auto_pause(auto_pause_mode)
    prev_hm, planned_hm = parse_hhmm(prev_hms), parse_hhmm(planned_hms)
    if pm == "off" or planned_hm <= prev_hm or not callable(get_hook("news.replay_delta")):
        return None, None
    prev_ts, planned_ts = _to_ts(d8, prev_hms), _to_ts(d8, planned_hms)
    if planned_ts <= prev_ts:
        return None, None
    emitted = _ensure_baseline_seeded(uid, d8, prev_ts, focus_codes, md=md)
    probe = _call_delta_hook(d8, prev_ts, planned_ts, focus_codes, md=md, fallback=[]) or []
    cand_minutes: set[int] = set()
    for r in probe:
        ok_emit, _ = _is_unemitted_or_upgraded(r, emitted)
        if not (ok_emit and matches_auto_pause(r, pm)):
            continue
        win_ts_list = [int(t) for t in (r.get("window_ts_list") or ()) if int(t) > prev_ts]
        if not win_ts_list and int(r.get("trigger_ts") or r.get("source_ts") or 0) > prev_ts:
            win_ts_list = [int(r.get("trigger_ts") or r.get("source_ts") or 0)]
        for ts in win_ts_list:
            hm = _ts_to_hhmm(ts)
            if prev_hm < hm <= planned_hm:
                cand_minutes.add(hm)
    for hm in sorted(cand_minutes):
        cap_ts = min(planned_ts, _end_of_min_ts(d8, hm))
        at_min = _call_delta_hook(d8, prev_ts, cap_ts, focus_codes, md=md, fallback=[]) or []
        hits = [r for r in at_min if _is_unemitted_or_upgraded(r, emitted)[0] and matches_auto_pause(r, pm)]
        if hits:
            top = sort_popup_news(hits)[0]
            return hm, top
    return None, None


def collect_step_news(
    uid: str, d8: str, prev_hms: str, final_hms: str, focus_codes: set[str],
    *, popup_mode: Any = "mine_s_plus", paused_on_news: bool = False, md: Any = None,
) -> list[dict[str, Any]]:
    if not callable(get_hook("news.replay_delta")):
        return []
    prev_hm, final_hm = parse_hhmm(prev_hms), parse_hhmm(final_hms)
    if final_hm < prev_hm:
        return []
    prev_ts = _to_ts(d8, prev_hms)
    end_ts = _end_of_min_ts(d8, final_hm) if paused_on_news else _to_ts(d8, final_hms)
    if end_ts <= prev_ts:
        return []
    emitted = _ensure_baseline_seeded(uid, d8, prev_ts, focus_codes, md=md)
    delta = _call_delta_hook(d8, prev_ts, end_ts, focus_codes, md=md, fallback=[]) or []
    eff_mode = normalize_popup_mode(popup_mode)
    out: list[dict[str, Any]] = []
    skey = (str(uid), norm_date8(d8))
    with _EMIT_LOCK:
        live_emitted = _SESSION_EMITTED.setdefault(skey, dict(emitted))
        for r in delta:
            if not matches_popup_mode(r, eff_mode):
                continue
            ok_emit, upgraded = _is_unemitted_or_upgraded(r, live_emitted)
            if not ok_emit:
                continue
            ckey = str(r.get("cluster_key") or r.get("uid") or "").strip()
            live_emitted[ckey] = str(r.get("grade") or "B").upper()
            item = {k: v for k, v in r.items() if k != "window_ts_list"}
            item["upgraded"] = upgraded
            out.append(item)
    return sort_popup_news(out)


def scan_news_breakpoints(d8: str, prev_ts: int, tgt_ts: int, monitored: list[str], md: Any) -> list[dict[str, Any]]:
    if prev_ts <= 0 or tgt_ts <= prev_ts or not monitored:
        return []
    code6_set = {c.split(".")[0] for c in monitored}
    events: list[dict[str, Any]] = []
    if callable(get_hook("news.replay_delta")) and (delta_rows := _call_delta_hook(d8, prev_ts, tgt_ts, code6_set, md=md, fallback=None)) is not None:
        for r in delta_rows:
            if r.get("is_noise"):
                continue
            rcodes = list(r.get("codes_all") or r.get("codes") or ())
            if hit_c6 := next((c6 for c6 in rcodes if c6 in code6_set), None):
                trig_ts = int(r.get("trigger_ts") or r.get("source_ts") or 0)
                if not (prev_ts < trig_ts <= tgt_ts):
                    continue
                dt_sh, ts_code = _dt.datetime.fromtimestamp(trig_ts, tz=_TZ_SH), normalize_ts_code(hit_c6)
                hm_s = dt_sh.strftime("%H:%M")
                g = str(r.get("grade") or "B").upper()
                events.append({
                    "hhmm": dt_sh.hour * 100 + dt_sh.minute, "time": hm_s, "kind": "news",
                    "ts_code": ts_code, "name": md.get_stock_name(ts_code) or ts_code,
                    "detail": f"快讯断点 [{hm_s}] [{g}] {str(r.get('title_show') or '')[:60]}",
                })
        return events
    if (conn_news := open_db(md, "news.db")) is not None:
        with contextlib.suppress(Exception), contextlib.closing(conn_news):
            for sts, ttxt, title, scodes in conn_news.execute(
                "SELECT source_ts, time_text, title, stock_codes FROM news_raw WHERE source_ts > ? AND source_ts <= ? ORDER BY source_ts ASC LIMIT 80",
                (prev_ts, tgt_ts),
            ).fetchall():
                if hit_c6 := next((c6 for c6 in code6_set if c6 in str(scodes or "")), None):
                    dt_sh, ts_code = _dt.datetime.fromtimestamp(int(sts), tz=_TZ_SH), normalize_ts_code(hit_c6)
                    events.append({
                        "hhmm": dt_sh.hour * 100 + dt_sh.minute, "time": str(ttxt or dt_sh.strftime("%H:%M")),
                        "kind": "news", "ts_code": ts_code, "name": md.get_stock_name(ts_code) or ts_code,
                        "detail": f"快讯断点 [{dt_sh.strftime('%H:%M')}] {str(title or '')[:60]}",
                    })
    return events
