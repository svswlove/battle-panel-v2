# -*- coding: utf-8 -*-
"""app/plugins/sim/replay_preload.py · 全景时光机当日/半日预加载与恐慌度预计算引擎。"""
from __future__ import annotations

import bisect
import contextlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait as _cf_wait
from typing import Any

from app.core import paths as _paths
from app.core.contract import get_hook
from app.plugins.sim._helpers import norm_date8, read_json_ro as _read_json_ro
from app.plugins.sim.market_data import BREADTH_CODES, SimMarketData

__all__ = ["build_panic_day_table", "clear_session_preload", "ensure_half_preloaded", "get_panic_day_cache", "get_preload_status", "preload_replay_day"]

_PRELOAD_LOCK = threading.RLock()
_SESSION_PRELOAD_STATUS: dict[str, dict[str, Any]] = {}
_SESSION_CANCEL: dict[str, threading.Event] = {}
_PANIC_DAY_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_PANIC_CACHE_MAX = 12
_PANIC_STATE_EDGES: tuple[tuple[int, str], ...] = ((10, "极冰"), (25, "冰点"), (75, "正常"), (90, "乐观"))
_WIN_KEYS: tuple[tuple[str, str], ...] = (
    ("limit_down_pct", "q_limit_down"), ("limit_down", "q_limit_down_count"),
    ("up_pct", "q_up"), ("median_pct", "q_median"), ("limit_up", "q_limit_up"),
)
_TASK_KEYS: tuple[str, ...] = ("market_1m", "panic", "emotion_t1", "amv", "global_indices")

def _r2_opt(val: float | None) -> float | None:
    return None if val is None else round(float(val), 2)

def _panic_percentile_rank(legacy: Any, window: list[float], value: float) -> float | None:
    if callable(fn := getattr(legacy, "percentile_rank", None)):
        return fn(window, value)
    return (sum(1 for x in window if x < value) + 0.5 * sum(1 for x in window if x == value)) / len(window) * 100.0 if window else None

def _panic_score_call(legacy: Any, q_ld: float | None, q_up: float | None, q_med: float | None) -> float | None:
    if callable(fn := getattr(legacy, "panic_score", None)):
        return fn(q_ld, q_up, q_med)
    parts = [v for v in (
        float(q_ld) if q_ld is not None else None,
        100.0 - float(q_up) if q_up is not None else None,
        100.0 - float(q_med) if q_med is not None else None,
    ) if v is not None]
    return round(100.0 - sum(parts) / len(parts), 2) if parts else None

def _panic_state_of(legacy: Any, value: float | None) -> str | None:
    if callable(fn := getattr(legacy, "state_of", None)):
        return fn(value)
    return None if value is None else next((lbl for edge, lbl in _PANIC_STATE_EDGES if float(value) < edge), "过热")

def _legacy_sig(legacy: Any) -> tuple[Any, ...]:
    win_size, min_sample = int(getattr(legacy, "WINDOW", 250) or 250), int(getattr(legacy, "MIN_SAMPLE", 30) or 30)
    has_custom = legacy is not None and getattr(legacy, "__file__", None) is None and any(callable(getattr(legacy, k, None)) for k in ("percentile_rank", "panic_score", "state_of"))
    return (win_size, min_sample, id(legacy) if has_custom else "std")

def _raw_store_sig(store_doc: dict[str, Any] | None) -> tuple[Any, ...]:
    ser = store_doc.get("series") if isinstance(store_doc, dict) else None
    if not isinstance(ser, list) or not ser:
        return (0, "", None, "", None)
    f0, f1 = (ser[0] if isinstance(ser[0], dict) else {}), (ser[-1] if isinstance(ser[-1], dict) else {})
    return (len(ser), str(f0.get("date") or ""), f0.get("amount"), str(f1.get("date") or ""), f1.get("amount"))

def _norm_half(half: str | None) -> str:
    s = str(half or "full").strip().lower()
    return "am" if s in ("am", "morning") else ("pm" if s in ("pm", "afternoon") else "full")

def _clone_status(st: dict[str, Any]) -> dict[str, Any]:
    return {**st, "tasks": dict(st.get("tasks") or {})}

def _empty_status(half_n: str = "full") -> dict[str, Any]:
    return {"status": "idle", "date": "", "half": half_n, "am_ready": False, "pm_ready": False, "elapsed_ms": 0, "tasks": {}}

def panic_extract_windows(store_doc: dict[str, Any] | None, date8: str, legacy: Any) -> tuple[Any, ...]:
    """严格提取 < date8 的滚动分位母库，保证零未来泄露。"""
    raw_series = [r for r in ((store_doc or {}).get("series") or []) if isinstance(r, dict) and (rd := norm_date8(r.get("date"))) and rd <= date8]
    hist_before = [r for r in raw_series if norm_date8(r.get("date")) < date8]
    today_stored = next((r for r in reversed(raw_series) if norm_date8(r.get("date")) == date8), None)
    win_size, min_sample = int(getattr(legacy, "WINDOW", 250) or 250), int(getattr(legacy, "MIN_SAMPLE", 30) or 30)
    hist_win = hist_before[-win_size:]
    wins = {fld: [float(r[fld]) for r in hist_win if r.get(fld) is not None] for fld in ("limit_down_pct", "limit_down", "up_pct", "median_pct", "limit_up", "amount_ratio")}
    if len(wins["amount_ratio"]) < min_sample:
        amt_calc: list[float] = []
        for i in range(1, len(hist_before)):
            try:
                fc, fp = float(hist_before[i].get("amount") or 0.0), float(hist_before[i - 1].get("amount") or 0.0)
                if fc > 0 and fp > 0:
                    amt_calc.append(round(fc / fp, 4))
            except (TypeError, ValueError):
                pass
        if len(amt_calc) > len(wins["amount_ratio"]):
            wins["amount_ratio"] = amt_calc[-win_size:]
    return raw_series, hist_before, today_stored, win_size, min_sample, wins

def panic_score_safe(legacy: Any, wins: dict[str, list[float]], min_sample: int, raw: dict[str, Any]) -> dict[str, Any]:
    """2 维分母让位安全打分（绝不向 legacy.score_row 传 limit_down_pct=None）。"""
    qs = {qk: (_panic_percentile_rank(legacy, wins[fld], float(raw[fld])) if (raw.get(fld) is not None and len(wins[fld]) >= min_sample) else None) for fld, qk in _WIN_KEYS}
    w_amt = wins["amount_ratio"]
    q_amt = _panic_percentile_rank(legacy, w_amt, float(raw["amount_ratio"])) if (raw.get("amount_ratio") is not None and raw.get("median_pct") is not None and float(raw["median_pct"]) < 0 and len(w_amt) >= min_sample) else None
    val = _panic_score_call(legacy, qs["q_limit_down"], qs["q_up"], qs["q_median"])
    return {**{qk: _r2_opt(qv) for qk, qv in qs.items()}, "q_amount": _r2_opt(q_amt), "panic": val, "state": _panic_state_of(legacy, val)}

def panic_prev_day_amt(md: SimMarketData, sid: str, date8: str, hist_before: list[dict[str, Any]]) -> float | None:
    if hist_before:
        with contextlib.suppress(TypeError, ValueError):
            if (a_p := float(hist_before[-1].get("amount") or 0.0)) > 0:
                return a_p
    d5 = md.get_daily_bars("880005.SH", date8, limit=2, adjust="raw", strict_before=True, session_id=sid)
    return float(d5[-1]["amount"]) if (d5 and float(d5[-1].get("amount") or 0.0) > 0) else None

def panic_compute_intraday(md: SimMarketData, sid: str, date8: str, cap_hm: int, hist_before: list[dict[str, Any]], legacy: Any, wins: dict[str, list[float]], min_sample: int, *, allow_fallback_max: bool = False) -> tuple[str, float | None, list[int], list[dict[str, Any]], list[dict[str, Any]], list[float]] | None:
    m5 = md.get_intraday_1m("880005.SH", date8, as_of_time=cap_hm, session_id=sid)
    b5 = m5.get("bars") or []
    m6 = md.get_intraday_1m("880006.SH", date8, as_of_time=cap_hm, session_id=sid)
    b6 = m6.get("bars") or []
    b9 = md.get_intraday_1m("880009.SH", date8, as_of_time=cap_hm, session_id=sid).get("bars") or []
    freq5 = str(m5.get("freq") or "none")
    total_est = (int(round(float(b5[0]["high"]))) if freq5 == "1m" else (int(round(2.0 * float(m5["prev_close"]))) if (freq5 == "1m_hist" and m5.get("prev_close")) else 0)) if b5 else 0
    if total_est < 1000 and hist_before and (tot_p := int(hist_before[-1].get("up") or 0) + int(hist_before[-1].get("down") or 0)) >= 1000:
        total_est = tot_p
    if b5 and total_est < 1000:
        if not allow_fallback_max:
            return None
        total_est = max(total_est, int(round(max(float(x["high"]) for x in b5))))
    pc9 = md.mem_cache.get_880009_prev_close(sid, date8) if b9 else None
    map6, map9 = {int(b["hhmm"]): b for b in b6}, {int(b["hhmm"]): b for b in b9}
    hhmm_list, intraday_pts, raw_pts, cum_amt_list = [], [], [], []
    last_flat, last_lup, last_b9_c, cum_amt = 0, None, None, 0.0
    for bx in b5:
        hm, up_i = int(bx["hhmm"]), int(round(float(bx["close"])))
        if freq5 == "1m":
            bo, bh, bl, bc = float(bx["open"]), float(bx["high"]), float(bx["low"]), float(bx["close"])
            if not (abs(bo - bh) <= 1e-6 and abs(bh - bl) <= 1e-6 and abs(bl - bc) <= 1e-6) and (total_est <= 0 or bl < total_est * 0.2):
                last_flat = int(round(bl))
            flat_i = last_flat
        else:
            flat_i = 0
        down_i = max(0, max(total_est, up_i + flat_i) - up_i - flat_i)
        if (denom := up_i + down_i) <= 0:
            continue
        up_pct = round(up_i / denom * 100.0, 4)
        ld_i: int | None = None
        if (b6_c := map6.get(hm)) is not None:
            last_lup = int(round(float(b6_c["close"])))
            b6_open = b6_c.get("open")
            if b6_open is not None and (m6.get("freq") != "1m_hist" or abs(float(b6_open) - float(b6_c["close"])) > 1e-6):
                ld_i = int(round(float(b6_open)))
        ld_pct = round(ld_i / denom * 100.0, 4) if (ld_i is not None and denom > 0) else None
        if (b9_c := map9.get(hm)) is not None and float(b9_c["close"]) > 0:
            last_b9_c = float(b9_c["close"])
        med_pct = round((last_b9_c / pc9 - 1.0) * 100.0, 4) if (last_b9_c is not None and pc9 and pc9 > 0) else None
        cum_amt += float(bx.get("amount") or 0.0)
        pt_raw = {"up": up_i, "down": down_i, "up_pct": up_pct, "limit_down": ld_i, "limit_down_pct": ld_pct, "median_pct": med_pct, "limit_up": last_lup}
        sc_pt = panic_score_safe(legacy, wins, min_sample, pt_raw)
        hhmm_list.append(hm)
        intraday_pts.append({"t": str(bx["time"]), "value": sc_pt["panic"], "state": sc_pt["state"], "up_pct": up_pct, "limit_down_pct": ld_pct, "limit_down": ld_i, "median_pct": med_pct})
        raw_pts.append(pt_raw)
        cum_amt_list.append(cum_amt)
    return freq5, pc9, hhmm_list, intraday_pts, raw_pts, cum_amt_list

def build_panic_day_table(md: SimMarketData, sid: str, d8: str, *, store_doc: dict[str, Any] | None, legacy: Any = None, max_hhmm: int = 1500) -> dict[str, Any] | None:
    if not (date8 := norm_date8(d8)):
        return None
    cap_hm = min(1500, max(930, int(max_hhmm or 1500)))
    raw_series, hist_before, today_stored, win_size, min_sample, wins = panic_extract_windows(store_doc, date8, legacy)
    prev_d8 = "" if (pd := md.prev_trading_date(date8)) == date8 else pd
    with contextlib.suppress(Exception):
        md.mem_cache.batch_load_1m_days(sid, list(BREADTH_CODES), [date8, prev_d8] if prev_d8 else [date8])
    if (computed := panic_compute_intraday(md, sid, date8, cap_hm, hist_before, legacy, wins, min_sample, allow_fallback_max=False)) is None:
        return None
    freq5, pc9, hhmm_list, intraday_pts, raw_pts, cum_amt_list = computed
    prev_hhmm_list, prev_cum_amt_list = [], []
    if prev_d8:
        p_sum = 0.0
        for px in (md.get_intraday_1m("880005.SH", prev_d8, as_of_time=cap_hm, session_id=sid).get("bars") or []):
            p_sum += float(px.get("amount") or 0.0)
            prev_hhmm_list.append(int(px["hhmm"]))
            prev_cum_amt_list.append(p_sum)
    entry: dict[str, Any] = {
        "d8": date8, "sid": sid, "max_hhmm": cap_hm,
        "store_sig": _raw_store_sig(store_doc), "legacy_sig": _legacy_sig(legacy),
        "freq5": freq5, "pc9": pc9, "prev_d8": prev_d8, "prev_day_amt": panic_prev_day_amt(md, sid, date8, hist_before),
        "today_stored": today_stored, "hist_before_last": hist_before[-1] if hist_before else None,
        "hist_before_tail": [r for r in hist_before if r.get("panic") is not None][-125:],
        "raw_series_tail": [r for r in raw_series if r.get("panic") is not None][-125:],
        "win_size": win_size, "min_sample": min_sample, "wins": wins,
        "hhmm_list": hhmm_list, "intraday_pts": intraday_pts, "raw_pts": raw_pts,
        "cum_amt_list": cum_amt_list, "prev_hhmm_list": prev_hhmm_list, "prev_cum_amt_list": prev_cum_amt_list,
    }
    with _PRELOAD_LOCK:
        _PANIC_DAY_CACHE[(sid, date8)] = entry
        while len(_PANIC_DAY_CACHE) > _PANIC_CACHE_MAX:
            _PANIC_DAY_CACHE.pop(next(iter(_PANIC_DAY_CACHE)), None)
    return entry

def get_panic_day_cache(sid: str, d8: str, *, cutoff_hhmm: int = 1500, store_doc: dict[str, Any] | None = None, legacy: Any = None) -> dict[str, Any] | None:
    if not (date8 := norm_date8(d8)):
        return None
    with _PRELOAD_LOCK:
        entry = _PANIC_DAY_CACHE.get((str(sid), date8))
    if entry is None or int(entry.get("max_hhmm") or 0) < min(1500, int(cutoff_hhmm or 1500)) or (store_doc is not None and entry.get("store_sig") != _raw_store_sig(store_doc)) or entry.get("legacy_sig") != _legacy_sig(legacy):
        return None
    return entry

def slice_panic_day_cache(entry: dict[str, Any], cutoff_hhmm: int) -> tuple[list[dict[str, Any]], dict[str, Any] | None, float, float | None]:
    cap = min(1500, int(cutoff_hhmm or 1500))
    idx = bisect.bisect_right(entry["hhmm_list"], cap)
    cum_amt = float(entry["cum_amt_list"][idx - 1]) if idx > 0 else 0.0
    prev_same_amt = None
    if cum_amt > 0 and entry.get("prev_hhmm_list") and (p_idx := bisect.bisect_right(entry["prev_hhmm_list"], cap) - 1) >= 0 and (ps := float(entry["prev_cum_amt_list"][p_idx])) > 0:
        prev_same_amt = ps
    return list(entry["intraday_pts"][:idx]), (entry["raw_pts"][idx - 1] if idx > 0 else None), cum_amt, prev_same_amt

def _compute_status(tmap: dict[str, str]) -> str:
    vals = tmap.values()
    return "loading" if "loading" in vals else (("partial" if "ok" in vals else "error") if "error" in vals else ("ready" if "ok" in vals else "idle"))

def _apply_future(tmap: dict[str, str], kname: str, fut: Any) -> None:
    try:
        res = fut.result()
        if kname == "mp":
            tmap["market_1m"], tmap["panic"] = res
        else:
            tmap[kname] = res
    except Exception:  # noqa: BLE001
        if kname == "mp":
            tmap["market_1m"] = tmap["panic"] = "error"
        else:
            tmap[kname] = "error"

def preload_replay_day(store: Any, md: SimMarketData, sid: str, d8: str, *, half: str = "full", watch_codes: list[str] | None = None, legacy: Any = None, store_doc: dict[str, Any] | None = None, wait_budget_s: float | None = None) -> dict[str, Any]:
    t0, date8, sid_s, half_n = time.perf_counter(), norm_date8(d8), str(sid or "default"), _norm_half(half)
    cap_hm, cancel_ev = (1130 if half_n == "am" else 1500), threading.Event()
    with _PRELOAD_LOCK:
        prev_st = _SESSION_PRELOAD_STATUS.get(sid_s) or {}
        same_day = prev_st.get("date") == date8
        if (prev_ev := _SESSION_CANCEL.get(sid_s)) is not None and not same_day:
            prev_ev.set()
        _SESSION_CANCEL[sid_s] = cancel_ev
        prev_am, prev_pm = (bool(prev_st.get("am_ready")) if same_day else False), (bool(prev_st.get("pm_ready")) if same_day else False)
        _SESSION_PRELOAD_STATUS[sid_s] = {"status": "loading", "date": date8, "half": half_n, "am_ready": prev_am, "pm_ready": prev_pm, "elapsed_ms": 0, "tasks": {k: "loading" for k in _TASK_KEYS}}
    if not date8:
        empty = _empty_status(half_n)
        with _PRELOAD_LOCK:
            _SESSION_PRELOAD_STATUS[sid_s] = _clone_status(empty)
        return empty
    prev_d8 = "" if (pd := md.prev_trading_date(date8)) == date8 else pd
    tasks = {k: "skipped" for k in _TASK_KEYS}

    def _task_mp() -> tuple[str, str]:
        m_st = p_st = "ok"
        try:
            md.prewarm_day(sid_s, date8, watch_codes=watch_codes)
        except Exception:  # noqa: BLE001
            m_st = "error"
        try:
            s_doc = store_doc if store_doc is not None else _read_json_ro(_paths.panel_path("panic_breadth"))
            leg = legacy
            if leg is None and callable(lib_fn := getattr(getattr(md, "ctx", None), "lib", None)):
                try:
                    leg = lib_fn("panic_breadth")
                except Exception:  # noqa: BLE001
                    leg = None
            if build_panic_day_table(md, sid_s, date8, store_doc=s_doc if isinstance(s_doc, dict) else None, legacy=leg, max_hhmm=cap_hm) is None:
                p_st = "skipped"
        except Exception:  # noqa: BLE001
            p_st = "error"
        return m_st, p_st

    def _task_emo() -> str:
        if not (fns := [fn for h in ("emotion.prewarm_replay", "thermometer.prewarm_replay", "amv.prewarm_replay", "sector.prewarm_replay") if prev_d8 and callable(fn := get_hook(h))]):
            return "skipped"
        had_ok = had_err = False
        for fn in fns:
            try:
                had_ok = had_ok or bool(isinstance(res := fn(prev_d8), dict) and res.get("ok"))
            except Exception:  # noqa: BLE001
                had_err = True
        return "ok" if had_ok else ("error" if had_err else "skipped")

    def _task_amv() -> str:
        if cancel_ev.is_set():
            return "skipped"
        try:
            from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
            if not callable(fn := getattr(_replay_amv, "preload_day", None)):
                return "skipped"
            try:
                res = fn(md, sid_s, date8, half=half_n, cancel_event=cancel_ev)
            except TypeError:
                res = fn(md, sid_s, date8, half=half_n)
            return "skipped" if (isinstance(res, dict) and res.get("cancelled")) else ("error" if (isinstance(res, dict) and res.get("ok") is False) else "ok")
        except Exception:  # noqa: BLE001
            return "error"

    def _task_glb() -> str:
        if cancel_ev.is_set() or not callable(fn := get_hook("intraday.preload_replay_global_indices")):
            return "skipped"
        try:
            return "error" if (isinstance(res := fn(date8), dict) and res.get("ok") is False) else "ok"
        except Exception:  # noqa: BLE001
            return "error"
    pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="sim-preload")
    futs = [("mp", pool.submit(_task_mp)), ("emotion_t1", pool.submit(_task_emo)), ("amv", pool.submit(_task_amv)), ("global_indices", pool.submit(_task_glb))]
    pending: list[tuple[str, Any]] = []
    if wait_budget_s is None:
        try:
            for kname, fut in futs:
                _apply_future(tasks, kname, fut)
        finally:
            pool.shutdown(wait=True)
    else:
        budget = max(0.2, float(wait_budget_s))
        _cf_wait([f for _, f in futs], timeout=budget)
        if not futs[0][1].done():
            _cf_wait([futs[0][1]], timeout=min(2.0, budget))
        for kname, fut in futs:
            if fut.done():
                _apply_future(tasks, kname, fut)
            else:
                if kname == "mp":
                    tasks["market_1m"] = tasks["panic"] = "loading"
                else:
                    tasks[kname] = "loading"
                pending.append((kname, fut))
        pool.shutdown(wait=False)
    if pending:
        def _on_done(kname: str, fut: Any) -> None:
            if cancel_ev.is_set():
                return
            with _PRELOAD_LOCK:
                cur = _SESSION_PRELOAD_STATUS.get(sid_s)
                if cancel_ev.is_set() or _SESSION_CANCEL.get(sid_s) is not cancel_ev or not isinstance(cur, dict) or cur.get("date") != date8:
                    return
                tmap = dict(cur.get("tasks") or {})
                _apply_future(tmap, kname, fut)
                cur.update({"tasks": tmap, "status": _compute_status(tmap), "elapsed_ms": int(round((time.perf_counter() - t0) * 1000.0))})
        for kname, fut in pending:
            fut.add_done_callback(lambda f, _k=kname: _on_done(_k, f))
    am_ready, pm_ready = (True if half_n in ("am", "full") else (prev_am or True)), (True if half_n in ("pm", "full") else prev_pm)
    summary: dict[str, Any] = {
        "status": _compute_status(tasks), "date": date8, "half": "full" if (am_ready and pm_ready) else half_n,
        "am_ready": am_ready, "pm_ready": pm_ready, "elapsed_ms": int(round((time.perf_counter() - t0) * 1000.0)), "tasks": tasks,
    }
    with _PRELOAD_LOCK:
        _SESSION_PRELOAD_STATUS[sid_s] = _clone_status(summary)
    if half_n == "full" and callable(list_fn := getattr(md, "list_trading_dates", None)):
        def _lookahead() -> None:
            with contextlib.suppress(Exception):
                nxt = next((x for x in (list_fn(start_date=date8, limit=3) or []) if norm_date8(x) > date8), "")
                if not nxt or cancel_ev.is_set():
                    return
                md.prewarm_day(sid_s, nxt, watch_codes=watch_codes)
                s_doc = store_doc if store_doc is not None else _read_json_ro(_paths.panel_path("panic_breadth"))
                leg = legacy or (lib_fn("panic_breadth") if callable(lib_fn := getattr(getattr(md, "ctx", None), "lib", None)) else None)
                build_panic_day_table(md, sid_s, nxt, store_doc=s_doc if isinstance(s_doc, dict) else None, legacy=leg, max_hhmm=1500)
                from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
                if callable(p_fn := getattr(_replay_amv, "preload_day", None)):
                    p_fn(md, sid_s, nxt, half="full", cancel_event=cancel_ev)
        threading.Thread(target=_lookahead, name=f"sim-lookahead-{sid_s[:8]}", daemon=True).start()
    return summary

def ensure_half_preloaded(store: Any, md: SimMarketData, sid: str, d8: str, hhmm: int, *, watch_codes: list[str] | None = None) -> dict[str, Any] | None:
    date8, sid_s = norm_date8(d8), str(sid or "default")
    if not date8 or int(hhmm or 0) <= 1130:
        return None
    with _PRELOAD_LOCK:
        st = _SESSION_PRELOAD_STATUS.get(sid_s)
        if not st or st.get("date") != date8 or st.get("pm_ready"):
            return None
    return preload_replay_day(store, md, sid_s, date8, half="pm", watch_codes=watch_codes)

def get_preload_status(sid: str | None) -> dict[str, Any]:
    if sid_s := str(sid or "").strip():
        with _PRELOAD_LOCK:
            if (st := _SESSION_PRELOAD_STATUS.get(sid_s)) is not None:
                return _clone_status(st)
    return _empty_status("full")

def clear_session_preload(sid: str | None = None) -> None:
    sid_s = str(sid).strip() if sid is not None else None
    with _PRELOAD_LOCK:
        if sid_s is None:
            for ev in _SESSION_CANCEL.values():
                ev.set()
            _SESSION_CANCEL.clear()
            _SESSION_PRELOAD_STATUS.clear()
            _PANIC_DAY_CACHE.clear()
        else:
            if (ev := _SESSION_CANCEL.pop(sid_s, None)) is not None:
                ev.set()
            _SESSION_PRELOAD_STATUS.pop(sid_s, None)
            for k in [k for k in _PANIC_DAY_CACHE if k[0] == sid_s]:
                _PANIC_DAY_CACHE.pop(k, None)
    with contextlib.suppress(Exception):
        from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
        if callable(clear_fn := getattr(_replay_amv, "clear_cache", None)):
            clear_fn(sid_s)
