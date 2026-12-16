# -*- coding: utf-8 -*-
"""恐慌广度装配层（GET /api/panic，纯只读，算法委托旧仓 panic_breadth 的 load_store/store_path/score_row 等）。"""
from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core import paths
from app.core.contract import get_hook, get_sim_context, is_replay
from app.shared.plugin_kit import CtxBinder

LEGACY_PANIC = paths.WS / "engine" / "collectors" / "panic_breadth.py"
_LEGACY_NAME = "_panel_v2_legacy_panic_breadth"
_BINDER = CtxBinder("panic_calc_ctx")
_CTX_VAR = _BINDER._var
PANIC_SNAP_TTL_S, PANIC_STAGE_TTL_S, SNAP_LOCK_WAIT_S = 2.8, 60.0, 1.5
SNAP_CODES = ("880005", "880006", "880009")
VOL_FIELDS = ("amount", "amount_kind", "amount_prev", "amount_ratio", "amount_ratio_same_time", "amount_source")
_HIST_KEYS = ("q_limit_down_count", "up", "down", "up_pct", "limit_down", "limit_down_pct",
              "median_pct", "amount_ratio", "amount_kind", "limit_up", "q_limit_up")
_CACHE: dict[str, Any] = {}
_STORE: dict[str, Any] = {"mtime": None, "doc": None}
_SNAP: dict[str, Any] = {"at": 0.0, "data": None}
_STAGE: dict[str, Any] = {"at": 0.0, "data": None}
_SNAP_LOCK = threading.Lock()


class PanicError(Exception):
    """旧仓口径模块不可用（映射 503，不降级成假读数）。"""


def bind_ctx(ctx: Any) -> None: _BINDER.bind(ctx)
def _active_ctx(ctx: Any = None) -> Any: return _BINDER.active(ctx)
def _norm8(raw: Any) -> str:
    s = str(raw or "").replace("-", "")[:8]
    return s if len(s) == 8 and s.isdigit() else ""


def _sim_attr(ctx: Any, method: str) -> Any:
    fn = getattr(getattr(_active_ctx(ctx), "sim", None), method, None)
    if callable(fn):
        with contextlib.suppress(Exception): return fn()
    return None

def _is_sim_replay(ctx: Any = None) -> bool:
    return bool(v) if (v := _sim_attr(ctx, "is_replay")) is not None else bool(is_replay())

def _sim_context(ctx: Any = None) -> Any: return _sim_attr(ctx, "get_sim_context") or get_sim_context()

def _sim_slice_cap8(ctx: Any = None, sim_ctx: Any = None) -> str:
    wm8 = _norm8(_sim_attr(ctx, "daily_watermark")) or _norm8(getattr(get_sim_context(), "daily_watermark", ""))
    d8 = _norm8(getattr(sim_ctx if sim_ctx is not None else _sim_context(ctx), "as_of_date", ""))
    return min(wm8, d8) if (wm8 and d8) else wm8

def _sim_now(ctx: Any = None) -> datetime:
    if not _is_sim_replay(ctx): return datetime.now()
    if isinstance(dt := _sim_attr(ctx, "effective_now"), datetime): return dt
    sc = get_sim_context()
    d8, hms = str(getattr(sc, "as_of_date", "") or ""), str(getattr(sc, "as_of_time", "") or "") or "15:00:00"
    if len(d8) == 8 and d8.isdigit():
        with contextlib.suppress(ValueError): return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
    return datetime.now()

def _slice_store_doc(doc: dict[str, Any], wm8: str) -> dict[str, Any]:
    if not isinstance(doc, dict): return {"meta": {}, "series": []}
    series = [r for r in (doc.get("series") or []) if isinstance(r, dict) and str(r.get("date") or "").replace("-", "")[:8] <= wm8] if wm8 else []
    return {"meta": dict(doc.get("meta") or {}), "series": series}

def reset_cache() -> None:
    _CACHE.pop("module", None)
    _STORE.update(mtime=None, doc=None); _SNAP.update(at=0.0, data=None); _STAGE.update(at=0.0, data=None)

def _load_legacy() -> Any:
    if (cached := _CACHE.get("module")) is not None: return cached
    active_ctx = _active_ctx()
    if active_ctx is None or not callable(getattr(active_ctx, "lib", None)):
        raise PanicError("ops 插件上下文未就绪（缺少 ctx.lib 通道）")
    try: module = active_ctx.lib("panic_breadth")
    except Exception as exc: raise PanicError(f"旧仓口径模块不可用：{type(exc).__name__}: {exc}") from exc
    for sym in ("raw_from_snapshot", "score_row", "state_of", "WINDOW"):
        if not hasattr(module, sym): raise PanicError(f"旧仓口径模块缺少 {sym}")
    _CACHE["module"] = module
    return module

def store_file() -> Path:
    if env := os.environ.get("DSH_PANIC_STORE"): return Path(env)
    if (path := paths.panel_path("panic_breadth")) is None: raise PanicError("panic_breadth.json 未登记进 paths.READABLE_PANEL")
    return path

def load_store_doc() -> dict[str, Any]:
    if _is_sim_replay():
        active_ctx = _active_ctx()
        if callable(pfn := getattr(active_ctx, "panel_json", None)):
            with contextlib.suppress(Exception):
                if isinstance(raw := pfn("panic_breadth"), dict): return _slice_store_doc(raw, _sim_slice_cap8(active_ctx))
        return {"meta": {}, "series": []}
    path = store_file()
    try: mtime = os.path.getmtime(path)
    except OSError: return {"meta": {}, "series": []}
    if _STORE["mtime"] == mtime and isinstance(_STORE["doc"], dict): return _STORE["doc"]
    doc: dict[str, Any] = {"meta": {}, "series": []}
    with contextlib.suppress(OSError, ValueError), open(path, "r", encoding="utf-8") as f:
        if isinstance(loaded := json.load(f), dict) and isinstance(loaded.get("series"), list): doc = loaded
    _STORE.update(mtime=mtime, doc=doc)
    return doc


def _normalize_snap_code(raw: Any) -> str:
    code = str(raw or "")
    return code[2:] if code[:2].lower() in ("sh", "sz", "bj") else code


def snapshot(quotes: Any) -> dict[str, Any]:
    if _is_sim_replay():
        return {}
    now = time.time()
    if now - _SNAP["at"] < PANIC_SNAP_TTL_S:
        return _SNAP["data"] or {}
    if not _SNAP_LOCK.acquire(blocking=False):
        deadline = now + SNAP_LOCK_WAIT_S
        while time.time() < deadline:
            time.sleep(0.05)
            if time.time() - _SNAP["at"] < PANIC_SNAP_TTL_S:
                return _SNAP["data"] or {}
        return _SNAP["data"] or {}
    try:
        if time.time() - _SNAP["at"] < PANIC_SNAP_TTL_S:
            return _SNAP["data"] or {}
        data = _fetch_snapshot(quotes)
        _SNAP.update(at=time.time(), data=data)
        return data
    finally:
        _SNAP_LOCK.release()


def _fetch_from_live_indices(quotes: Any) -> dict[str, Any]:
    if not callable(fn := getattr(quotes, "live_indices", None)):
        return {}
    idx_map = {}
    with contextlib.suppress(Exception):
        try:
            idx_map = fn(wait_s=0.5) or {}
        except TypeError:
            idx_map = fn() or {}
    if not isinstance(idx_map, dict):
        return {}
    out: dict[str, Any] = {}
    for code in SNAP_CODES:
        rec = idx_map.get(f"{code}.SH") or idx_map.get(f"sh{code}") or idx_map.get(code)
        if isinstance(rec, dict) and (last := rec.get("price") if rec.get("price") is not None else rec.get("last")) is not None:
            out[code] = {"last": last, "open": rec.get("open"), "high": rec.get("high"), "pre_close": rec.get("pre_close")}
    return out


def _fetch_snapshot(quotes: Any) -> dict[str, Any]:
    out = _fetch_from_live_indices(quotes)
    if not (missing := [c for c in SNAP_CODES if c not in out]):
        return out
    try:
        res = quotes.call("quotes.get_snapshots", ["sh" + c for c in missing])
    except Exception:  # noqa: BLE001
        return out
    recs = list(res) if isinstance(res, (list, tuple)) else list(getattr(res, "snapshots", None) or getattr(res, "records", None) or ())
    for s in recs:
        if code := _normalize_snap_code(getattr(s, "code", "") or ""):
            out[code] = {"last": getattr(s, "last_price", None), "open": getattr(s, "open_price", None),
                         "high": getattr(s, "high_price", None), "pre_close": getattr(s, "pre_close_price", None)}
    return out


def _legacy_fn(legacy: Any, name: str) -> Any:
    return fn if callable(fn := getattr(legacy, name, None)) else None


def with_turnover(legacy: Any, raw: dict, day8: str, kind: str, series: list) -> dict:
    if (fn := _legacy_fn(legacy, "turnover_context")) is None:
        return raw
    amounts = {}
    for r in (series or []):
        if isinstance(r, dict) and r.get("amount") is not None:
            with contextlib.suppress(TypeError, ValueError):
                amounts[str(r.get("date"))] = float(r["amount"])
    fb = str(series[-1].get("date")) if series and series[-1].get("date") else None
    prev_fn = _legacy_fn(legacy, "prev_trading_day")
    prev_key = fb
    if prev_fn is not None:
        with contextlib.suppress(Exception):
            prev_key = prev_fn(day8, fb) or fb
    try:
        ctx = fn(day8, prev_key, kind, amounts=amounts or None)
    except Exception:  # noqa: BLE001
        return raw
    if isinstance(ctx, dict):
        for key in VOL_FIELDS:
            raw[key] = ctx.get(key)
        if amounts.get(prev_key) and ctx.get("amount_source"):
            raw["amount_source"] = str(ctx["amount_source"]).replace("prev=tdx:880005.day", "prev=store:panic_breadth.amount")
    return raw


def amount_window(legacy: Any, series: list, day8: str) -> list | None:
    if (fn := _legacy_fn(legacy, "amount_ratio_window")) is None: return None
    with contextlib.suppress(Exception): return list(fn([str(r.get("date")) for r in series if r.get("date")], end8=day8))
    return None

def score_row(legacy: Any, series: list, raw: dict, day8: str) -> dict:
    try: return legacy.score_row(series, raw, amount_window=amount_window(legacy, series, day8))
    except TypeError: return legacy.score_row(series, raw)

def vol_confirm(value: Any, ratio: Any) -> str | None:
    if value is None or ratio is None: return None
    with contextlib.suppress(TypeError, ValueError):
        return None if float(value) >= 25 else ("放量确认" if float(ratio) >= 1 else "缩量未出清")
    return None

def vol_state(row: dict) -> str:
    if row.get("q_amount") is not None: return "in"
    if row.get("amount_ratio") is not None and (med := row.get("median_pct")) is not None and med >= 0: return "up_day"
    return "no_amount" if row.get("amount_ratio") is None else "thin_sample"

def _query_stage() -> dict[str, Any] | None:
    if not callable(db_read := getattr(_active_ctx(), "db_read", None)): return None
    conn = None
    try:
        conn = db_read("track_pool.db")
        row = (conn.execute("select trade_date, stage from sentiment where ts='close' order by trade_date desc limit 1").fetchone()
               or conn.execute("select trade_date, stage from sentiment order by trade_date desc limit 1").fetchone())
        return {"date": str(row[0]), "label": row[1]} if row else None
    except Exception: return None
    finally:
        if conn is not None: conn.close()

def stage() -> dict[str, Any] | None:
    if _is_sim_replay(): return _query_stage()
    if (now := time.time()) - _STAGE["at"] < PANIC_STAGE_TTL_S: return _STAGE["data"]
    data = _query_stage()
    _STAGE.update(at=now, data=data)
    return data

def _intraday_path() -> Path:
    if env_p := os.environ.get("DSH_PANIC_INTRADAY_SERIES"): return Path(env_p)
    p_panel = paths.PANEL_DIR / "panic_intraday.json"
    return p_panel if p_panel.is_file() else (paths.WS / "data" / "panel" / "panic_intraday.json")


def intraday_series(store_doc: dict[str, Any], day8: str, legacy: Any = None) -> list[dict[str, Any]]:
    if _is_sim_replay():
        return []
    try:
        with open(_intraday_path(), encoding="utf-8") as f:
            doc = json.load(f)
        if not isinstance(doc, dict) or str(doc.get("date") or "") != str(day8 or ""):
            return []
        pts = [p for p in (doc.get("points") or []) if isinstance(p, dict) and p.get("t")]
        if not pts:
            return []
        lg = legacy or _load_legacy()
    except Exception:  # noqa: BLE001
        return []
    hist = [r for r in (store_doc.get("series") or []) if str(r.get("date") or "") < str(day8 or "")]
    out = []
    for p in pts:
        try:
            up_i, down_i = int(p.get("up")), int(p.get("down"))
        except (TypeError, ValueError):
            continue
        if (denom := up_i + down_i) <= 0:
            continue
        ld, med = p.get("limit_down"), p.get("median_pct")
        ld_ok, med_ok = isinstance(ld, (int, float)), isinstance(med, (int, float))
        raw = {"up": up_i, "down": down_i, "up_pct": round(up_i / denom * 100.0, 4),
               "limit_down": ld if ld_ok else None, "limit_down_pct": round(ld / denom * 100.0, 4) if ld_ok else None,
               "median_pct": med if med_ok else None, "limit_up": p.get("limit_up")}
        row: dict[str, Any] = {}
        if raw["limit_down_pct"] is not None and raw["median_pct"] is not None:
            with contextlib.suppress(Exception):
                row = lg.score_row(hist, raw)
        out.append({"t": p["t"], "value": row.get("panic"), "state": row.get("state"),
                    **{k: raw[k] for k in ("up_pct", "limit_down_pct", "limit_down", "median_pct")}})
    return out


def session_kind(now_dt: datetime) -> tuple[str, str]:
    day8, hm = now_dt.strftime("%Y%m%d"), now_dt.strftime("%H:%M")
    is_td = now_dt.weekday() < 5
    if is_td and callable(fn := getattr(getattr(_active_ctx(), "trade_clock", None), "is_trading_day", None)):
        with contextlib.suppress(Exception):
            is_td = bool(fn(now_dt.date()))
    if not is_td:
        return "closed", day8
    return ("live", day8) if "09:30" <= hm <= "15:00" else (("close", day8) if hm > "15:00" else ("closed", day8))


def build_payload(store_doc: dict[str, Any], snap: dict[str, Any] | None,
                  stage_info: dict[str, Any] | None, now_dt: datetime | None = None) -> dict[str, Any]:
    legacy, now_dt = _load_legacy(), now_dt or datetime.now()
    series, (kind, day8) = list(store_doc.get("series") or []), session_kind(now_dt)
    row, source = None, "store"
    if series and series[-1].get("date") == day8:
        row = dict(series[-1])
    elif (raw := legacy.raw_from_snapshot(snap) if snap else None) and kind in ("live", "close"):
        raw = with_turnover(legacy, raw, day8, kind, series)
        row = {**raw, **score_row(legacy, series, raw, day8), "date": day8, "live": kind == "live"}
        source = "eltdx:880005+880006+880009"
    elif series:
        row = dict(series[-1])
    if row is None:
        return {"ok": False, "error": "no_data", "asof": now_dt.strftime("%Y-%m-%d %H:%M:%S")}

    value = row.get("panic")
    items = [
        {"key": "limit_down", "label": "跌停占比", "unit": "%", "value": row.get("limit_down_pct"), "count": row.get("limit_down"), "percentile": row.get("q_limit_down")},
        {"key": "up_ratio", "label": "上涨占比", "unit": "%", "value": row.get("up_pct"), "count": row.get("up"), "percentile": row.get("q_up")},
        {"key": "median", "label": "全A中位涨跌", "unit": "%", "value": row.get("median_pct"), "count": None, "percentile": row.get("q_median")},
        {"key": "amount", "label": "量能（成交额/昨日）", "unit": "×", "value": row.get("amount_ratio"), "count": None,
         "percentile": row.get("q_amount"), "confirm": vol_confirm(value, row.get("amount_ratio")),
         "kind": row.get("amount_kind"), "active": False, "state": vol_state(row), "amount": row.get("amount"),
         "prev_amount": row.get("amount_prev"), "ratio_same_time": row.get("amount_ratio_same_time")},
    ]
    _hr = lambda it: {"date": it["date"], "value": it.get("panic"), **{k: it.get(k) for k in _HIST_KEYS}}
    hist = [_hr(r) for r in series if r.get("panic") is not None]
    if not series or series[-1].get("date") != row.get("date"):
        hist.append(_hr(row))
    return {
        "ok": True, "asof": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "trade_date": row.get("date"),
        "mode": kind, "live": bool(row.get("live", kind == "live" and source.startswith("eltdx"))),
        "source": source, "window": legacy.WINDOW, "value": value,
        "state": row.get("state") or legacy.state_of(value), "items": items, "series": hist[-120:],
        "stage": stage_info or None,
        "volume": {"amount": row.get("amount"), "kind": row.get("amount_kind"),
                   "prev_day_amount": row.get("amount_prev"), "ratio": row.get("amount_ratio"),
                   "ratio_same_time": row.get("amount_ratio_same_time"), "percentile": row.get("q_amount"),
                   "state": vol_state(row), "source": row.get("amount_source")},
        "intraday_series": intraday_series(store_doc, str(row.get("date") or day8), legacy),
        "note": ("恐慌广度=价三维（跌停占比/上涨占比/全A中位）+ 量一维（当日全天额÷昨日全天额，"
                 "盘中用预估、只在下跌日计入）250 日滚动分位（越高越恐慌）反向均值；低值=恐慌；涨停家数为展示项，不进分数"),
    }


def payload(quotes: Any, store_doc: dict[str, Any] | None = None,
            now_dt: datetime | None = None, ctx: Any = None) -> dict[str, Any]:
    token = _CTX_VAR.set(ctx) if ctx is not None else None
    try:
        if _is_sim_replay(ctx):
            sim_ctx = _sim_context(ctx)
            cap8 = _sim_slice_cap8(ctx, sim_ctx)
            doc = _slice_store_doc(store_doc, cap8) if isinstance(store_doc, dict) else load_store_doc()
            if cap8 and doc.get("series"):
                doc = _slice_store_doc(doc, cap8)
            now_dt, stage_info = now_dt or _sim_now(ctx), stage()
            if callable(hook := get_hook("sim.panic_live")):
                legacy, live_res = _load_legacy(), None
                with contextlib.suppress(Exception):
                    live_res = hook(doc, stage_info, legacy, sim_ctx)
                if isinstance(live_res, dict) and live_res.get("ok") is True:
                    return live_res
            return build_payload(doc, {}, stage_info, now_dt)
        doc = store_doc if isinstance(store_doc, dict) else load_store_doc()
        now_dt = now_dt or datetime.now()
        kind, day8 = session_kind(now_dt)
        series = list(doc.get("series") or [])
        need_snap = not (series and series[-1].get("date") == day8) and kind in ("live", "close")
        return build_payload(doc, snapshot(quotes) if need_snap else {}, stage(), now_dt)
    finally:
        if token is not None:
            _CTX_VAR.reset(token)
