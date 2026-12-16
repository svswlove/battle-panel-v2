# -*- coding: utf-8 -*-
"""app/plugins/sim/replay_preload.py · 全景时光机当日/半日预加载与内存缓存引擎。

核心职责：
  1. 盘前启动（start_campaign）、切日（next_day_campaign）与半日切换（11:30 -> 13:00）时，
     用 ThreadPoolExecutor 容错并行预热当日全景数据：
       - market_1m + panic：预加载 10 大指数 / 880005/06/09 / 自选股 1m 序列，并预计算逐分钟恐慌度表，
         使 `_build_panic_live_replay` 退化为 O(1) bisect 前缀切片（<5ms，与非预加载 100% 数值一致）；
       - emotion_t1：通过 `emotion.prewarm_replay` + `thermometer.prewarm_replay` 钩子预热严格 `< d8` 的 T-1 静态缓存；
       - amv：容错触发同插件 `replay_amv.preload_day(md, sid, d8, half=half)`；
       - global_indices：容错触发 `intraday.preload_replay_global_indices` 钩子预热历史外盘。
  2. 支持 `half="am"`（09:30-11:30）、`"pm"`（13:00-15:00）、`"full"`（全日，默认）三档分块预热。
  3. 会话级纯内存缓存，`stop_campaign` / 切换会话时彻底清理，零未来泄露、零写生产目录。
"""
from __future__ import annotations

import bisect
import copy
import gzip
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait as _cf_wait
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.core.contract import get_hook
from app.plugins.sim.market_data import BREADTH_CODES, SimMarketData, norm_date8

__all__ = [
    "build_panic_day_table",
    "clear_session_preload",
    "ensure_half_preloaded",
    "get_panic_day_cache",
    "get_preload_status",
    "preload_replay_day",
]

_PRELOAD_LOCK = threading.RLock()
# sid -> compact status dict (exposed as session["preload"])
_SESSION_PRELOAD_STATUS: dict[str, dict[str, Any]] = {}
# sid -> cooperative cancel event for background preload tasks
_SESSION_CANCEL: dict[str, threading.Event] = {}
# (sid, d8) -> precomputed panic day table
_PANIC_DAY_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_PANIC_CACHE_MAX = 12

_PANIC_STATE_EDGES: tuple[tuple[int, str], ...] = (
    (10, "极冰"),
    (25, "冰点"),
    (75, "正常"),
    (90, "乐观"),
)


def _read_json_ro(path: Path | None) -> Any:
    if path is None:
        return None
    try:
        if path.is_file():
            if path.suffix == ".gz":
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    raw = fh.read()
            else:
                raw = path.read_text(encoding="utf-8")
            return json.loads(raw) if raw.strip() else None
        gz_path = Path(str(path) + ".gz")
        if gz_path.is_file():
            with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
                raw = fh.read()
            return json.loads(raw) if raw.strip() else None
        return None
    except (OSError, ValueError):
        return None


def _r2_opt(val: float | None) -> float | None:
    return None if val is None else round(float(val), 2)


def _panic_percentile_rank(legacy: Any, window: list[float], value: float) -> float | None:
    fn = getattr(legacy, "percentile_rank", None)
    if callable(fn):
        return fn(window, value)
    if not window:
        return None
    less = sum(1 for x in window if x < value)
    equal = sum(1 for x in window if x == value)
    return (less + 0.5 * equal) / len(window) * 100.0


def _panic_score_call(
    legacy: Any,
    q_ld: float | None,
    q_up: float | None,
    q_med: float | None,
) -> float | None:
    fn = getattr(legacy, "panic_score", None)
    if callable(fn):
        return fn(q_ld, q_up, q_med)
    parts: list[float] = []
    if q_ld is not None:
        parts.append(float(q_ld))
    if q_up is not None:
        parts.append(100.0 - float(q_up))
    if q_med is not None:
        parts.append(100.0 - float(q_med))
    if not parts:
        return None
    return round(100.0 - sum(parts) / len(parts), 2)


def _panic_state_of(legacy: Any, value: float | None) -> str | None:
    fn = getattr(legacy, "state_of", None)
    if callable(fn):
        return fn(value)
    if value is None:
        return None
    for edge, label in _PANIC_STATE_EDGES:
        if float(value) < edge:
            return label
    return "过热"


def _legacy_sig(legacy: Any) -> tuple[Any, ...]:
    win_size = int(getattr(legacy, "WINDOW", 250) or 250)
    min_sample = int(getattr(legacy, "MIN_SAMPLE", 30) or 30)
    has_custom = (
        legacy is not None
        and getattr(legacy, "__file__", None) is None
        and (
            callable(getattr(legacy, "percentile_rank", None))
            or callable(getattr(legacy, "panic_score", None))
            or callable(getattr(legacy, "state_of", None))
        )
    )
    return (win_size, min_sample, id(legacy) if has_custom else "std")


def _raw_store_sig(store_doc: dict[str, Any] | None) -> tuple[Any, ...]:
    """O(1) 轻量指纹，避免每次步进遍历 1300+ 行 series。"""
    if not isinstance(store_doc, dict):
        return (0, "", None, "", None)
    ser = store_doc.get("series")
    if not isinstance(ser, list) or not ser:
        return (0, "", None, "", None)
    first = ser[0] if isinstance(ser[0], dict) else {}
    last = ser[-1] if isinstance(ser[-1], dict) else {}
    return (
        len(ser),
        str(first.get("date") or ""),
        first.get("amount"),
        str(last.get("date") or ""),
        last.get("amount"),
    )


def _norm_half(half: str | None) -> str:
    s = str(half or "full").strip().lower()
    if s in ("am", "morning"):
        return "am"
    if s in ("pm", "afternoon"):
        return "pm"
    return "full"


def build_panic_day_table(
    md: SimMarketData,
    sid: str,
    d8: str,
    *,
    store_doc: dict[str, Any] | None,
    legacy: Any = None,
    max_hhmm: int = 1500,
) -> dict[str, Any] | None:
    """预计算当日（<= max_hhmm）的 880005/06/09 逐分钟恐慌度表与成交额前缀表。

    所有滚动分位母库严格取 `< d8`（零未来泄露），输出与 `_build_panic_live_replay` 逐分钟循环 100% 一致。
    """
    date8 = norm_date8(d8)
    if not date8:
        return None
    cap_hm = min(1500, max(930, int(max_hhmm or 1500)))

    raw_series = [
        r for r in ((store_doc or {}).get("series") or [])
        if isinstance(r, dict) and norm_date8(r.get("date")) and norm_date8(r.get("date")) <= date8
    ]
    hist_before = [r for r in raw_series if norm_date8(r.get("date")) < date8]
    today_stored = next((r for r in reversed(raw_series) if norm_date8(r.get("date")) == date8), None)

    win_size = int(getattr(legacy, "WINDOW", 250) or 250)
    min_sample = int(getattr(legacy, "MIN_SAMPLE", 30) or 30)
    hist_win = hist_before[-win_size:]

    win_ld_pct = [float(r["limit_down_pct"]) for r in hist_win if r.get("limit_down_pct") is not None]
    win_ld_cnt = [float(r["limit_down"]) for r in hist_win if r.get("limit_down") is not None]
    win_up_pct = [float(r["up_pct"]) for r in hist_win if r.get("up_pct") is not None]
    win_med_pct = [float(r["median_pct"]) for r in hist_win if r.get("median_pct") is not None]
    win_lup_cnt = [float(r["limit_up"]) for r in hist_win if r.get("limit_up") is not None]
    win_amt_ratio = [float(r["amount_ratio"]) for r in hist_win if r.get("amount_ratio") is not None]
    if len(win_amt_ratio) < min_sample:
        amt_calc: list[float] = []
        for i in range(1, len(hist_before)):
            try:
                fc = float(hist_before[i].get("amount") or 0.0)
                fp = float(hist_before[i - 1].get("amount") or 0.0)
                if fc > 0 and fp > 0:
                    amt_calc.append(round(fc / fp, 4))
            except (TypeError, ValueError):
                pass
        if len(amt_calc) > len(win_amt_ratio):
            win_amt_ratio = amt_calc[-win_size:]

    def _score_safe(raw: dict[str, Any]) -> dict[str, Any]:
        q_ld = (
            _panic_percentile_rank(legacy, win_ld_pct, float(raw["limit_down_pct"]))
            if (raw.get("limit_down_pct") is not None and len(win_ld_pct) >= min_sample)
            else None
        )
        q_ldc = (
            _panic_percentile_rank(legacy, win_ld_cnt, float(raw["limit_down"]))
            if (raw.get("limit_down") is not None and len(win_ld_cnt) >= min_sample)
            else None
        )
        q_up = (
            _panic_percentile_rank(legacy, win_up_pct, float(raw["up_pct"]))
            if (raw.get("up_pct") is not None and len(win_up_pct) >= min_sample)
            else None
        )
        q_med = (
            _panic_percentile_rank(legacy, win_med_pct, float(raw["median_pct"]))
            if (raw.get("median_pct") is not None and len(win_med_pct) >= min_sample)
            else None
        )
        q_lup = (
            _panic_percentile_rank(legacy, win_lup_cnt, float(raw["limit_up"]))
            if (raw.get("limit_up") is not None and len(win_lup_cnt) >= min_sample)
            else None
        )
        q_amt = None
        if (
            raw.get("amount_ratio") is not None
            and raw.get("median_pct") is not None
            and float(raw["median_pct"]) < 0
            and len(win_amt_ratio) >= min_sample
        ):
            q_amt = _panic_percentile_rank(legacy, win_amt_ratio, float(raw["amount_ratio"]))
        val = _panic_score_call(legacy, q_ld, q_up, q_med)
        return {
            "q_limit_down": _r2_opt(q_ld),
            "q_limit_down_count": _r2_opt(q_ldc),
            "q_limit_up": _r2_opt(q_lup),
            "q_up": _r2_opt(q_up),
            "q_median": _r2_opt(q_med),
            "q_amount": _r2_opt(q_amt),
            "panic": val,
            "state": _panic_state_of(legacy, val),
        }

    prev_d8 = md.prev_trading_date(date8)
    if prev_d8 == date8:
        prev_d8 = ""

    try:
        days_to_load = [date8, prev_d8] if prev_d8 else [date8]
        md.mem_cache.batch_load_1m_days(sid, list(BREADTH_CODES), days_to_load)
    except Exception:  # noqa: BLE001
        pass

    m5 = md.get_intraday_1m("880005.SH", date8, as_of_time=cap_hm, session_id=sid)
    m6 = md.get_intraday_1m("880006.SH", date8, as_of_time=cap_hm, session_id=sid)
    m9 = md.get_intraday_1m("880009.SH", date8, as_of_time=cap_hm, session_id=sid)
    b5 = m5.get("bars") or []
    b6 = m6.get("bars") or []
    b9 = m9.get("bars") or []
    freq5 = str(m5.get("freq") or "none")

    total_est = 0
    if b5:
        if freq5 == "1m":
            total_est = int(round(float(b5[0]["high"])))
        elif freq5 == "1m_hist" and m5.get("prev_close"):
            total_est = int(round(2.0 * float(m5["prev_close"])))
    if total_est < 1000 and hist_before:
        prev_r = hist_before[-1]
        u_p = int(prev_r.get("up") or 0)
        d_p = int(prev_r.get("down") or 0)
        if u_p + d_p >= 1000:
            total_est = u_p + d_p
    # 极端合成数据若 total_est < 1000，其全天 max(high) 依赖截断时刻，不走整日预计算以保 100% 因果一致
    if b5 and total_est < 1000:
        return None

    pc9: float | None = None
    if b9:
        pc9 = md.mem_cache.get_880009_prev_close(sid, date8)

    map6 = {int(b["hhmm"]): b for b in b6}
    map9 = {int(b["hhmm"]): b for b in b9}

    hhmm_list: list[int] = []
    intraday_pts: list[dict[str, Any]] = []
    raw_pts: list[dict[str, Any]] = []
    cum_amt_list: list[float] = []

    last_valid_flat = 0
    last_lup: int | None = None
    last_b9_c: float | None = None
    cum_amt = 0.0

    for bx in b5:
        hm = int(bx["hhmm"])
        t_lbl = str(bx["time"])
        up_i = int(round(float(bx["close"])))
        if freq5 == "1m":
            bo, bh, bl, bc = (
                float(bx["open"]),
                float(bx["high"]),
                float(bx["low"]),
                float(bx["close"]),
            )
            is_frozen = abs(bo - bh) <= 1e-6 and abs(bh - bl) <= 1e-6 and abs(bl - bc) <= 1e-6
            if not is_frozen and (total_est <= 0 or bl < total_est * 0.2):
                last_valid_flat = int(round(bl))
            flat_i = last_valid_flat
        else:
            flat_i = 0

        tot_i = max(total_est, up_i + flat_i)
        down_i = max(0, tot_i - up_i - flat_i)
        denom = up_i + down_i
        if denom <= 0:
            continue
        up_pct = round(up_i / denom * 100.0, 4)

        b6_cur = map6.get(hm)
        if b6_cur is not None:
            last_lup = int(round(float(b6_cur["close"])))
        b9_cur = map9.get(hm)
        if b9_cur is not None and float(b9_cur["close"]) > 0:
            last_b9_c = float(b9_cur["close"])

        med_pct: float | None = None
        if last_b9_c is not None and pc9 is not None and pc9 > 0:
            med_pct = round((last_b9_c / pc9 - 1.0) * 100.0, 4)

        cum_amt += float(bx.get("amount") or 0.0)
        pt_raw: dict[str, Any] = {
            "up": up_i,
            "down": down_i,
            "up_pct": up_pct,
            "limit_down": None,
            "limit_down_pct": None,
            "median_pct": med_pct,
            "limit_up": last_lup,
        }
        sc_pt = _score_safe(pt_raw)
        hhmm_list.append(hm)
        intraday_pts.append({
            "t": t_lbl,
            "value": sc_pt["panic"],
            "state": sc_pt["state"],
            "up_pct": up_pct,
            "limit_down_pct": None,
            "limit_down": None,
            "median_pct": med_pct,
        })
        raw_pts.append(pt_raw)
        cum_amt_list.append(cum_amt)

    # 昨日全天成交额 + 昨日 880005 1m 累计成交额前缀表（O(log N) 查任意同时刻 prev_same_amt）
    prev_day_amt: float | None = None
    if hist_before:
        try:
            a_p = float(hist_before[-1].get("amount") or 0.0)
            if a_p > 0:
                prev_day_amt = a_p
        except (TypeError, ValueError):
            prev_day_amt = None
    if prev_day_amt is None:
        d5_prev = md.get_daily_bars("880005.SH", date8, limit=2, adjust="raw", strict_before=True, session_id=sid)
        if d5_prev and float(d5_prev[-1].get("amount") or 0.0) > 0:
            prev_day_amt = float(d5_prev[-1]["amount"])

    prev_hhmm_list: list[int] = []
    prev_cum_amt_list: list[float] = []
    if prev_d8:
        prev_m5 = md.get_intraday_1m("880005.SH", prev_d8, as_of_time=cap_hm, session_id=sid)
        prev_b5 = prev_m5.get("bars") or []
        p_sum = 0.0
        for px in prev_b5:
            p_sum += float(px.get("amount") or 0.0)
            prev_hhmm_list.append(int(px["hhmm"]))
            prev_cum_amt_list.append(p_sum)

    hist_before_tail = [r for r in hist_before if r.get("panic") is not None][-125:]
    raw_series_tail = [r for r in raw_series if r.get("panic") is not None][-125:]

    entry: dict[str, Any] = {
        "d8": date8,
        "sid": sid,
        "max_hhmm": cap_hm,
        "store_sig": _raw_store_sig(store_doc),
        "legacy_sig": _legacy_sig(legacy),
        "freq5": freq5,
        "pc9": pc9,
        "prev_d8": prev_d8,
        "prev_day_amt": prev_day_amt,
        "today_stored": today_stored,
        "hist_before_last": hist_before[-1] if hist_before else None,
        "hist_before_tail": hist_before_tail,
        "raw_series_tail": raw_series_tail,
        "win_size": win_size,
        "min_sample": min_sample,
        "win_ld_pct": win_ld_pct,
        "win_ld_cnt": win_ld_cnt,
        "win_up_pct": win_up_pct,
        "win_med_pct": win_med_pct,
        "win_lup_cnt": win_lup_cnt,
        "win_amt_ratio": win_amt_ratio,
        "hhmm_list": hhmm_list,
        "intraday_pts": intraday_pts,
        "raw_pts": raw_pts,
        "cum_amt_list": cum_amt_list,
        "prev_hhmm_list": prev_hhmm_list,
        "prev_cum_amt_list": prev_cum_amt_list,
    }

    with _PRELOAD_LOCK:
        _PANIC_DAY_CACHE[(sid, date8)] = entry
        while len(_PANIC_DAY_CACHE) > _PANIC_CACHE_MAX:
            oldest_k = next(iter(_PANIC_DAY_CACHE))
            _PANIC_DAY_CACHE.pop(oldest_k, None)
    return entry


def get_panic_day_cache(
    sid: str,
    d8: str,
    *,
    cutoff_hhmm: int = 1500,
    store_doc: dict[str, Any] | None = None,
    legacy: Any = None,
) -> dict[str, Any] | None:
    """读取已预计算的当日恐慌度表；若签名不匹配或未覆盖到 cutoff_hhmm 返回 None。"""
    date8 = norm_date8(d8)
    if not date8:
        return None
    with _PRELOAD_LOCK:
        entry = _PANIC_DAY_CACHE.get((str(sid), date8))
    if entry is None:
        return None
    if int(entry.get("max_hhmm") or 0) < min(1500, int(cutoff_hhmm or 1500)):
        return None
    if store_doc is not None and entry.get("store_sig") != _raw_store_sig(store_doc):
        return None
    if entry.get("legacy_sig") != _legacy_sig(legacy):
        return None
    return entry


def slice_panic_day_cache(
    entry: dict[str, Any],
    cutoff_hhmm: int,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None, float, float | None]:
    """O(log N) 前缀切片，返回 `(intraday_pts, last_raw, cum_amt, prev_same_amt)`。"""
    cap = min(1500, int(cutoff_hhmm or 1500))
    hhmm_list: list[int] = entry["hhmm_list"]
    idx = bisect.bisect_right(hhmm_list, cap)
    intraday_pts = list(entry["intraday_pts"][:idx])
    last_raw = entry["raw_pts"][idx - 1] if idx > 0 else None
    cum_amt = float(entry["cum_amt_list"][idx - 1]) if idx > 0 else 0.0

    prev_same_amt: float | None = None
    if cum_amt > 0 and entry.get("prev_hhmm_list"):
        p_idx = bisect.bisect_right(entry["prev_hhmm_list"], cap) - 1
        if p_idx >= 0:
            ps = float(entry["prev_cum_amt_list"][p_idx])
            if ps > 0:
                prev_same_amt = ps
    return intraday_pts, last_raw, cum_amt, prev_same_amt


def _load_default_panic_legacy(md: SimMarketData) -> Any:
    ctx = getattr(md, "ctx", None)
    lib_fn = getattr(ctx, "lib", None) if ctx is not None else None
    if callable(lib_fn):
        try:
            return lib_fn("panic_breadth")
        except Exception:  # noqa: BLE001
            return None
    return None


def preload_replay_day(
    store: Any,
    md: SimMarketData,
    sid: str,
    d8: str,
    *,
    half: str = "full",
    watch_codes: list[str] | None = None,
    legacy: Any = None,
    store_doc: dict[str, Any] | None = None,
    wait_budget_s: float | None = None,
) -> dict[str, Any]:
    """并行预热回放当日（或半日）全景数据：1m 行情 + 恐慌度表 + T-1 情绪/温度计 + 0AMV + 外盘。"""
    t0 = time.perf_counter()
    date8 = norm_date8(d8)
    sid_s = str(sid or "default")
    half_n = _norm_half(half)
    cap_hm = 1130 if half_n == "am" else 1500

    cancel_ev = threading.Event()
    with _PRELOAD_LOCK:
        prev_st = dict(_SESSION_PRELOAD_STATUS.get(sid_s) or {})
        same_day = prev_st.get("date") == date8
        prev_ev = _SESSION_CANCEL.get(sid_s)
        if prev_ev is not None and not same_day:
            prev_ev.set()
        _SESSION_CANCEL[sid_s] = cancel_ev
        prev_am = bool(prev_st.get("am_ready")) if same_day else False
        prev_pm = bool(prev_st.get("pm_ready")) if same_day else False
        _SESSION_PRELOAD_STATUS[sid_s] = {
            "status": "loading",
            "date": date8,
            "half": half_n,
            "am_ready": prev_am,
            "pm_ready": prev_pm,
            "elapsed_ms": 0,
            "tasks": {
                "market_1m": "loading",
                "panic": "loading",
                "emotion_t1": "loading",
                "amv": "loading",
                "global_indices": "loading",
            },
        }

    if not date8:
        empty = {
            "status": "idle",
            "date": "",
            "half": half_n,
            "am_ready": False,
            "pm_ready": False,
            "elapsed_ms": 0,
            "tasks": {},
        }
        with _PRELOAD_LOCK:
            _SESSION_PRELOAD_STATUS[sid_s] = copy.deepcopy(empty)
        return empty

    prev_d8 = md.prev_trading_date(date8)
    if prev_d8 == date8:
        prev_d8 = ""
    tasks: dict[str, str] = {
        "market_1m": "skipped",
        "panic": "skipped",
        "emotion_t1": "skipped",
        "amv": "skipped",
        "global_indices": "skipped",
    }

    def _task_market_and_panic() -> tuple[str, str]:
        m_status = "ok"
        try:
            md.prewarm_day(sid_s, date8, watch_codes=watch_codes)
        except Exception:  # noqa: BLE001
            m_status = "error"
        p_status = "ok"
        try:
            s_doc = store_doc if store_doc is not None else _read_json_ro(_paths.panel_path("panic_breadth"))
            leg = legacy if legacy is not None else _load_default_panic_legacy(md)
            entry = build_panic_day_table(
                md,
                sid_s,
                date8,
                store_doc=s_doc if isinstance(s_doc, dict) else None,
                legacy=leg,
                max_hhmm=cap_hm,
            )
            if entry is None:
                p_status = "skipped"
        except Exception:  # noqa: BLE001
            p_status = "error"
        return m_status, p_status

    def _task_emotion_t1() -> str:
        if not prev_d8:
            return "skipped"
        emo_fn = get_hook("emotion.prewarm_replay")
        thm_fn = get_hook("thermometer.prewarm_replay")
        if not callable(emo_fn) and not callable(thm_fn):
            return "skipped"
        had_ok = False
        had_err = False
        if callable(emo_fn):
            try:
                res = emo_fn(prev_d8)
                if isinstance(res, dict) and res.get("ok"):
                    had_ok = True
            except Exception:  # noqa: BLE001
                had_err = True
        if callable(thm_fn):
            try:
                res2 = thm_fn(prev_d8)
                if isinstance(res2, dict) and res2.get("ok"):
                    had_ok = True
            except Exception:  # noqa: BLE001
                had_err = True
        if had_ok and not had_err:
            return "ok"
        if had_err and not had_ok:
            return "error"
        return "ok" if had_ok else "skipped"

    def _task_amv() -> str:
        if cancel_ev.is_set():
            return "skipped"
        try:
            from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
        except ImportError:
            return "skipped"
        fn = getattr(_replay_amv, "preload_day", None)
        if not callable(fn):
            return "skipped"
        try:
            try:
                res = fn(md, sid_s, date8, half=half_n, cancel_event=cancel_ev)
            except TypeError:
                res = fn(md, sid_s, date8, half=half_n)
            if isinstance(res, dict) and res.get("cancelled"):
                return "skipped"
            if isinstance(res, dict) and res.get("ok") is False:
                return "error"
            return "ok"
        except Exception:  # noqa: BLE001
            return "error"

    def _task_global_indices() -> str:
        if cancel_ev.is_set():
            return "skipped"
        fn = get_hook("intraday.preload_replay_global_indices")
        if not callable(fn):
            return "skipped"
        try:
            res = fn(date8)
            if isinstance(res, dict) and res.get("ok") is False:
                return "error"
            return "ok"
        except Exception:  # noqa: BLE001
            return "error"

    def _compute_status(tmap: dict[str, str]) -> str:
        vals = list(tmap.values())
        if "loading" in vals:
            return "loading"
        if "error" in vals:
            return "partial" if "ok" in vals else "error"
        if "ok" in vals:
            return "ready"
        return "idle"

    if wait_budget_s is None:
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="sim-preload") as pool:
            f_mp = pool.submit(_task_market_and_panic)
            f_emo = pool.submit(_task_emotion_t1)
            f_amv = pool.submit(_task_amv)
            f_glb = pool.submit(_task_global_indices)

            try:
                tasks["market_1m"], tasks["panic"] = f_mp.result()
            except Exception:  # noqa: BLE001
                tasks["market_1m"], tasks["panic"] = "error", "error"
            try:
                tasks["emotion_t1"] = f_emo.result()
            except Exception:  # noqa: BLE001
                tasks["emotion_t1"] = "error"
            try:
                tasks["amv"] = f_amv.result()
            except Exception:  # noqa: BLE001
                tasks["amv"] = "error"
            try:
                tasks["global_indices"] = f_glb.result()
            except Exception:  # noqa: BLE001
                tasks["global_indices"] = "error"
    else:
        budget = max(0.2, float(wait_budget_s))
        pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="sim-preload")
        f_mp = pool.submit(_task_market_and_panic)
        f_emo = pool.submit(_task_emotion_t1)
        f_amv = pool.submit(_task_amv)
        f_glb = pool.submit(_task_global_indices)
        all_futs = [f_mp, f_emo, f_amv, f_glb]
        _cf_wait(all_futs, timeout=budget)
        if not f_mp.done():
            _cf_wait([f_mp], timeout=min(2.0, budget))

        pending: list[tuple[str, Any]] = []
        if f_mp.done():
            try:
                tasks["market_1m"], tasks["panic"] = f_mp.result()
            except Exception:  # noqa: BLE001
                tasks["market_1m"], tasks["panic"] = "error", "error"
        else:
            tasks["market_1m"], tasks["panic"] = "loading", "loading"
            pending.append(("mp", f_mp))
        for key_name, fut in (("emotion_t1", f_emo), ("amv", f_amv), ("global_indices", f_glb)):
            if fut.done():
                try:
                    tasks[key_name] = fut.result()
                except Exception:  # noqa: BLE001
                    tasks[key_name] = "error"
            else:
                tasks[key_name] = "loading"
                pending.append((key_name, fut))
        pool.shutdown(wait=False)

        if pending:
            def _on_done(kname: str, fut: Any) -> None:
                if cancel_ev.is_set():
                    return
                with _PRELOAD_LOCK:
                    if cancel_ev.is_set() or _SESSION_CANCEL.get(sid_s) is not cancel_ev:
                        return
                    cur = _SESSION_PRELOAD_STATUS.get(sid_s)
                    if not isinstance(cur, dict) or cur.get("date") != date8:
                        return
                    tmap = dict(cur.get("tasks") or {})
                    if kname == "mp":
                        try:
                            tmap["market_1m"], tmap["panic"] = fut.result()
                        except Exception:  # noqa: BLE001
                            tmap["market_1m"], tmap["panic"] = "error", "error"
                    else:
                        try:
                            tmap[kname] = fut.result()
                        except Exception:  # noqa: BLE001
                            tmap[kname] = "error"
                    cur["tasks"] = tmap
                    cur["status"] = _compute_status(tmap)
                    cur["elapsed_ms"] = int(round((time.perf_counter() - t0) * 1000.0))

            for kname, fut in pending:
                fut.add_done_callback(lambda f, _k=kname: _on_done(_k, f))

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))
    am_ready = True if half_n in ("am", "full") else (prev_am or True)
    pm_ready = True if half_n in ("pm", "full") else prev_pm
    eff_half = "full" if (am_ready and pm_ready) else half_n

    status = _compute_status(tasks)

    summary: dict[str, Any] = {
        "status": status,
        "date": date8,
        "half": eff_half,
        "am_ready": am_ready,
        "pm_ready": pm_ready,
        "elapsed_ms": elapsed_ms,
        "tasks": tasks,
    }
    with _PRELOAD_LOCK:
        _SESSION_PRELOAD_STATUS[sid_s] = copy.deepcopy(summary)
    return summary


def ensure_half_preloaded(
    store: Any,
    md: SimMarketData,
    sid: str,
    d8: str,
    hhmm: int,
    *,
    watch_codes: list[str] | None = None,
) -> dict[str, Any] | None:
    """若会话仅预热了上午场（half='am'），当步进跨过 11:30 -> 13:00 时自动预热下半场（pm）。"""
    date8 = norm_date8(d8)
    sid_s = str(sid or "default")
    if not date8 or int(hhmm or 0) <= 1130:
        return None
    with _PRELOAD_LOCK:
        st = _SESSION_PRELOAD_STATUS.get(sid_s)
        if not st or st.get("date") != date8 or st.get("pm_ready"):
            return None
    return preload_replay_day(store, md, sid_s, date8, half="pm", watch_codes=watch_codes)


def get_preload_status(sid: str | None) -> dict[str, Any]:
    """返回指定会话的精简预加载状态（供 session.preload 透出给前端 UI）。"""
    sid_s = str(sid or "").strip()
    if sid_s:
        with _PRELOAD_LOCK:
            st = _SESSION_PRELOAD_STATUS.get(sid_s)
            if st is not None:
                return copy.deepcopy(st)
    return {
        "status": "idle",
        "date": "",
        "half": "full",
        "am_ready": False,
        "pm_ready": False,
        "elapsed_ms": 0,
        "tasks": {},
    }


def clear_session_preload(sid: str | None = None) -> None:
    """清理指定（或全部）回放会话的预加载缓存与状态，并通知 replay_amv 清理。"""
    sid_s = str(sid).strip() if sid is not None else None
    with _PRELOAD_LOCK:
        if sid_s is None:
            for ev in _SESSION_CANCEL.values():
                ev.set()
            _SESSION_CANCEL.clear()
            _SESSION_PRELOAD_STATUS.clear()
            _PANIC_DAY_CACHE.clear()
        else:
            ev = _SESSION_CANCEL.pop(sid_s, None)
            if ev is not None:
                ev.set()
            _SESSION_PRELOAD_STATUS.pop(sid_s, None)
            drop_keys = [k for k in _PANIC_DAY_CACHE if k[0] == sid_s]
            for k in drop_keys:
                _PANIC_DAY_CACHE.pop(k, None)
    try:
        from app.plugins.sim import replay_amv as _replay_amv  # noqa: PLC0415
        clear_fn = getattr(_replay_amv, "clear_cache", None)
        if callable(clear_fn):
            clear_fn(sid_s)
    except Exception:  # noqa: BLE001
        pass
