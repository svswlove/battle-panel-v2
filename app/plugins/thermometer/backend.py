# -*- coding: utf-8 -*-
"""thermometer 插件后端：情绪温度计口径元信息、四维拆解与 880 涨跌家数（纯只读）。"""
from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query

from app.core import paths
from app.core.contract import get_hook, get_sim_context, is_replay
from app.shared.plugin_kit import load_sibling_module as _load_sibling

_dims = _load_sibling(__file__, __package__ or "", "thermometer", "dims")
_breadth = _load_sibling(__file__, __package__ or "", "thermometer", "breadth")

CALIBER_BREAK = "20261029"
CALIBER_BREAK_LABEL = "此前三项口径 / 此后四项含量能"
INDEX_FLOW_CODE = INDEX_880008_CODE = "sh880008"
INDEX_FLOW_TTL = INDEX_880008_TTL = 60.0
INDEX_FLOW_TIMEOUT = INDEX_880008_TIMEOUT = 5.0
_INDEX_FLOW_CACHE: Dict[str, Any] = {"at": 0.0, "doc": None, "ctx_id": 0}
_INDEX_880008_CACHE: Dict[str, Any] = {"at": 0.0, "rows": None, "ctx_id": 0, "count": 0}
_DEFAULT_CTX: Any = None

_REPLAY_CACHE_LOCK = threading.RLock()
_REPLAY_CACHE_MAX = 8
_REPLAY_META_CACHE: "OrderedDict[tuple[Any, ...], Dict[str, Any]]" = OrderedDict()
_REPLAY_DIMS_SRC_CACHE: "OrderedDict[tuple[Any, ...], Dict[str, Any]]" = OrderedDict()

INDEX_FILE = "index_880008_series.json"
MARGIN_FILE = "margin_market_series.json"
DRAGON_FILE = "dragon_market_series.json"
REFRESH_SCRIPT_KEY = "thermometer_refresh"
SNAPSHOT_FILES = (
    ("index_880008", INDEX_FILE, "880008 日线"),
    ("margin_market", MARGIN_FILE, "两融净买"),
    ("dragon_market", DRAGON_FILE, "龙虎榜汇总"),
)
FLOW_SERIES_NAME = "index_flow_series_880008"
DRAGON_CACHE_DIRNAME = "xiaoshi_cache"
THREE_ITEM_NOTE = "三项口径：跌停占比 / 上涨占比 / 全A中位"
FOUR_ITEM_NOTE = "四项口径：前三项 + 量能（当日全天额 ÷ 昨日全天额）"
FOUR_ITEM_FIELDS = ("amount", "amount_ratio")


def clear_replay_cache() -> None:
    with _REPLAY_CACHE_LOCK:
        _REPLAY_META_CACHE.clear()
        _REPLAY_DIMS_SRC_CACHE.clear()


def _replay_get(cache: OrderedDict, key: Optional[tuple], *, deep: bool = False) -> Any:
    if key is None:
        return None
    with _REPLAY_CACHE_LOCK:
        val = cache.get(key)
        if val is None:
            return None
        cache.move_to_end(key)
        return copy.deepcopy(val) if deep else val


def _replay_put(cache: OrderedDict, key: Optional[tuple], val: Any, *, deep: bool = False) -> None:
    if key is None:
        return
    with _REPLAY_CACHE_LOCK:
        cache[key] = copy.deepcopy(val) if deep else val
        cache.move_to_end(key)
        while len(cache) > _REPLAY_CACHE_MAX:
            cache.popitem(last=False)


def _now_dt() -> datetime:
    return datetime.now()


def _norm_d8(val: Any) -> str:
    s = str(val or "").replace("-", "").strip()[:8]
    return s if len(s) == 8 and s.isdigit() else ""


def _sim_watermark(ctx: Any = None) -> tuple[bool, str]:
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        if not sim.is_replay():
            return False, ""
        wm_fn = getattr(sim, "daily_watermark", None)
        return True, _norm_d8(wm_fn() if callable(wm_fn) else "")
    return (True, _norm_d8(getattr(get_sim_context(), "daily_watermark", ""))) if is_replay() else (False, "")


def _run_timeout(fn, timeout: float):
    with ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(fn).result(timeout=timeout)


def _index_flow(ctx: Any = None) -> Dict[str, Any]:
    active = ctx if ctx is not None else _DEFAULT_CTX
    if _sim_watermark(active)[0]:
        return {"rows": [], "reason": "回放态已禁用实时主力资金外部兜底"}
    ctx_id, now = (id(active) if active is not None else 0), time.time()
    cached = _INDEX_FLOW_CACHE.get("doc")
    if cached is not None and _INDEX_FLOW_CACHE.get("ctx_id") == ctx_id and now - float(_INDEX_FLOW_CACHE.get("at") or 0) < INDEX_FLOW_TTL:
        return cached
    fn = getattr(getattr(active, "quotes", None), "money_flow_daily", None)
    if not callable(fn):
        doc = {"rows": [], "reason": "ctx.quotes.money_flow_daily 不可用"}
    else:
        try:
            rows = _run_timeout(lambda: list(fn(INDEX_FLOW_CODE) or []), INDEX_FLOW_TIMEOUT)
            doc = {"rows": rows, "reason": "" if rows else "接口返回空"}
        except Exception as exc:  # noqa: BLE001
            doc = {"rows": [], "reason": "eltdx money_flow.daily(%s) 失败：%s" % (INDEX_FLOW_CODE, type(exc).__name__)}
    _INDEX_FLOW_CACHE.update(at=now, doc=doc, ctx_id=ctx_id)
    return doc


def _fetch_880008_bars(ctx: Any, count: int) -> List[Dict[str, Any]]:
    active = ctx if ctx is not None else _DEFAULT_CTX
    if _sim_watermark(active)[0]:
        return []
    ctx_id, now = (id(active) if active is not None else 0), time.time()
    cached = _INDEX_880008_CACHE.get("rows")
    if (
        isinstance(cached, list) and _INDEX_880008_CACHE.get("ctx_id") == ctx_id
        and int(_INDEX_880008_CACHE.get("count") or 0) >= count
        and now - float(_INDEX_880008_CACHE.get("at") or 0.0) < INDEX_880008_TTL
    ):
        return list(cached)
    fn = getattr(getattr(active, "quotes", None), "daily_bars", None)
    if not callable(fn):
        return []
    try:
        bars = _run_timeout(lambda: list(fn(INDEX_880008_CODE, count=count) or []), INDEX_880008_TIMEOUT)
    except Exception:  # noqa: BLE001
        return []

    rows: List[Dict[str, Any]] = []
    for b in bars:
        t = getattr(b, "time", None)
        d8 = _norm_d8(t.strftime("%Y%m%d") if hasattr(t, "strftime") else getattr(b, "date", ""))
        close_v = _dims._f(getattr(b, "close", None))
        if not d8 or close_v is None or close_v <= 0:
            continue
        rows.append({
            "date": d8,
            "open": _dims._f(getattr(b, "open", None)) or close_v,
            "high": _dims._f(getattr(b, "high", None)) or close_v,
            "low": _dims._f(getattr(b, "low", None)) or close_v,
            "close": close_v,
            "amount": _dims._f(getattr(b, "amount", None)) or 0.0,
            "source": "quotes_live_tail",
        })
    rows.sort(key=lambda r: r["date"])
    now_dt = _now_dt()
    if rows and rows[-1]["date"] == now_dt.strftime("%Y%m%d") and (now_dt.hour, now_dt.minute) < (15, 5):
        rows = rows[:-1]
    _INDEX_880008_CACHE.update(at=now, rows=list(rows), ctx_id=ctx_id, count=count)
    return rows


def _patch_index_880008(ctx: Any, index: Dict[str, Any], target_asof: str) -> Dict[str, Any]:
    if _sim_watermark(ctx)[0]:
        return index
    base_rows = list((index or {}).get("rows") or [])
    last_d8, target8 = (_norm_d8(base_rows[-1].get("date")) if base_rows else ""), _norm_d8(target_asof)
    need_full = len(base_rows) < _dims.POSITION_MIN_ROWS
    if not need_full and not (target8 and (not last_d8 or last_d8 < target8)):
        return index
    fetched = _fetch_880008_bars(ctx, 400 if need_full else 30)
    if not fetched:
        return index
    by_date = {_norm_d8(r.get("date")): r for r in base_rows if _norm_d8(r.get("date"))}
    by_date.update({r["date"]: r for r in fetched})
    merged = [by_date[d] for d in sorted(by_date)]
    meta = dict((index or {}).get("meta") or {})
    prev_eltdx = _norm_d8(meta.get("eltdx_last"))
    meta.update(
        tail_patched=True, merged_last=merged[-1]["date"],
        eltdx_last=max(prev_eltdx, fetched[-1]["date"]) if prev_eltdx else fetched[-1]["date"],
    )
    return {"rows": merged, "meta": meta, "reason": ""}


def _row_has_amount(row: Dict[str, Any]) -> bool:
    return any(row.get(k) is not None for k in FOUR_ITEM_FIELDS)


def _caliber_payload(ok: bool, store: Dict[str, Any], *, drift: Any = None, note: str, reason: Optional[str] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "ok": ok, "break_from": CALIBER_BREAK, "break_label": CALIBER_BREAK_LABEL,
        "three_item_note": THREE_ITEM_NOTE, "four_item_note": FOUR_ITEM_NOTE,
        "store": store, "drift": drift, "windows": {"emotion_days": 60, "panic_days": 250}, "note": note,
    }
    if reason is not None:
        out["reason"] = reason
    return out


def caliber(doc: Dict[str, Any]) -> Dict[str, Any]:
    rows = [r for r in (doc.get("series") or []) if isinstance(r, dict)]
    four = [r for r in rows if _row_has_amount(r)]
    dates = [str(r["date"]) for r in rows if r.get("date")]
    first_four = (str(four[0].get("date") or "") or None) if four else None
    drift = (
        {"store_four_item_first": first_four, "declared_break": CALIBER_BREAK,
         "why": "序列库首条四项行与常量不同：要么序列库被回填、要么口径又变了，需人工确认后改常量"}
        if (first_four and first_four != CALIBER_BREAK) else None
    )
    return _caliber_payload(
        True,
        {"rows": len(rows), "first": dates[0] if dates else None, "last": dates[-1] if dates else None,
         "three_item_rows": len(rows) - len(four), "four_item_rows": len(four), "four_item_first": first_four},
        drift=drift,
        note="恐慌广度序列库只读；今日读数由 /api/panic 快照现算（四项口径首日），断点左右不可直接连线比较",
    )


def _degraded(reason: str) -> Dict[str, Any]:
    return _caliber_payload(
        False,
        {k: None for k in ("rows", "first", "last", "three_item_rows", "four_item_rows", "four_item_first")},
        note="序列库不可读：断点常量照用，行数显示「缺」", reason=reason,
    )


def _snapshot_status(data_dir: Any) -> Dict[str, Any]:
    base = Path(data_dir) if data_dir is not None else None
    files: Dict[str, Any] = {}
    missing: list = []
    for key, filename, label in SNAPSHOT_FILES:
        exists, mtime = False, None
        if base is not None:
            p = base / filename
            try:
                st = p.stat()
                if p.is_file() and st.st_size > 0:
                    exists, mtime = True, int(st.st_mtime)
            except OSError:
                pass
        files[key] = {"exists": exists, "mtime": mtime, "file": filename, "label": label}
        if not exists:
            missing.append({"key": key, "file": filename, "label": label})
    return {"files": files, "missing": missing, "missing_count": len(missing)}


def _load_meta(ctx: Any, in_replay: bool, wm8: str, *, allow_degraded: bool = True) -> Optional[Dict[str, Any]]:
    meta_key = (id(ctx), str(getattr(ctx, "data_dir", "") or ""), wm8) if (in_replay and wm8) else None
    if (cached := _replay_get(_REPLAY_META_CACHE, meta_key, deep=True)) is not None:
        return cached
    snaps = _snapshot_status(getattr(ctx, "data_dir", None))
    try:
        doc = ctx.panel_json("panic_breadth")
    except (PermissionError, FileNotFoundError) as exc:
        return dict(_degraded("%s: %s" % (type(exc).__name__, exc)), refresh_script=REFRESH_SCRIPT_KEY, snapshots=snaps) if allow_degraded else None
    if not isinstance(doc, dict):
        return dict(_degraded("panic_breadth.json 结构不符（顶层不是对象）"), refresh_script=REFRESH_SCRIPT_KEY, snapshots=snaps) if allow_degraded else None
    if in_replay:
        doc = dict(doc, series=[
            r for r in (doc.get("series") or [])
            if isinstance(r, dict) and wm8 and str(r.get("date") or "").replace("-", "")[:8] <= wm8
        ])
    out = dict(caliber(doc), refresh_script=REFRESH_SCRIPT_KEY, snapshots=snaps)
    _replay_put(_REPLAY_META_CACHE, meta_key, out, deep=True)
    return out


def _load_dims_src(ctx: Any, in_replay: bool, wm8: str, target_asof: str = "") -> Dict[str, Any]:
    src_key = (id(ctx), str(getattr(ctx, "data_dir", "") or ""), str(paths.SUMMER_TOOLS_DIR), wm8) if (in_replay and wm8) else None
    if (cached := _replay_get(_REPLAY_DIMS_SRC_CACHE, src_key)) is not None:
        return cached
    kw = {"max_date8": wm8} if in_replay else {}
    data_dir = Path(ctx.data_dir)
    index = _dims.load_index_series(data_dir / INDEX_FILE, **kw)
    if not in_replay:
        index = _patch_index_880008(ctx, index, target_asof)
    try:
        panic_series = _dims.parse_panic_series(ctx.panel_json("panic_breadth"), **kw)
    except (FileNotFoundError, PermissionError, ValueError) as exc:
        panic_series = {"rows": [], "reason": "%s: %s" % (type(exc).__name__, exc)}
    try:
        flow_series = _dims.parse_index_flow_series(ctx.panel_json(FLOW_SERIES_NAME), **kw)
    except (FileNotFoundError, PermissionError, ValueError) as exc:
        flow_series = {"rows": [], "meta": {}, "latest": {}, "reason": "主力资金序列不可读（%s: %s）" % (type(exc).__name__, exc)}
    bundle = {
        "dragon": _dims.load_dragon_series(Path(paths.SUMMER_TOOLS_DIR) / DRAGON_CACHE_DIRNAME, **kw),
        "dragon_series": _dims.load_dragon_series_file(data_dir / DRAGON_FILE, **kw),
        "index": index,
        "margin_series": _dims.load_margin_series(data_dir / MARGIN_FILE, **kw),
        "panic_series": panic_series,
        "flow_series": flow_series,
    }
    _replay_put(_REPLAY_DIMS_SRC_CACHE, src_key, bundle)
    return bundle


def register(ctx) -> APIRouter:
    global _DEFAULT_CTX
    _DEFAULT_CTX = ctx
    router = APIRouter()

    @router.get("/meta")
    def meta() -> Dict[str, Any]:
        return _load_meta(ctx, *_sim_watermark(ctx)) or {}

    @router.get("/dims")
    def dims(
        promo_rate: Optional[float] = Query(None, ge=0.0, le=1.0),
        promo_base: Optional[int] = Query(None, ge=0),
        promo_label: Optional[str] = Query(None),
        panic_median_q: Optional[float] = Query(None, ge=0.0, le=100.0),
        panic_amount_q: Optional[float] = Query(None, ge=0.0, le=100.0),
        panic_median: Optional[float] = Query(None),
        panic_amount: Optional[float] = Query(None),
    ) -> Dict[str, Any]:
        in_replay, wm8 = _sim_watermark(ctx)
        rows, row_source = [], "sentiment"
        emo_hook = get_hook("emotion.daily_history")
        if callable(emo_hook):
            try:
                got = emo_hook(min_days=260)
                if isinstance(got, tuple) and len(got) == 2 and got[0]:
                    rows, row_source = list(got[0]), str(got[1] or "emotion_v2")
            except Exception:  # noqa: BLE001
                pass
        if not rows:
            conn = ctx.db_read("track_pool.db")
            try:
                rows = _dims.load_sentiment(conn)
            finally:
                conn.close()
        if not rows:
            return {"ok": False, "reason": "track_pool.db 里既无 emotion v2.0 日线也无 sentiment ts='close' 行", "dims": [], "missing": []}

        src = _load_dims_src(ctx, in_replay, wm8, _norm_d8(rows[-1].get("trade_date")))
        index_flow = None if (src["flow_series"]["rows"] or in_replay) else _index_flow(ctx)
        return _dims.build_dims(
            rows, src["index"],
            promo_rate=promo_rate, promo_base=promo_base, promo_label=promo_label,
            panic_median_q=panic_median_q, panic_amount_q=panic_amount_q,
            panic_median=panic_median, panic_amount=panic_amount,
            flow_series=src["flow_series"], index_flow=index_flow,
            dragon=src["dragon"], row_source=row_source,
            panic_series=src["panic_series"], margin_series=src["margin_series"],
            dragon_series=src["dragon_series"],
        )

    def _prewarm_replay(wm8: str) -> Dict[str, Any]:
        w8 = _norm_d8(wm8)
        if not w8:
            return {"ok": False, "reason": "invalid_wm8"}
        return {
            "ok": True, "wm8": w8,
            "meta_ready": _load_meta(ctx, True, w8, allow_degraded=False) is not None,
            "dims_src_ready": bool(_load_dims_src(ctx, True, w8)),
        }

    reg_hook = getattr(ctx, "register_hook", None)
    if callable(reg_hook):
        reg_hook("thermometer.prewarm_replay", _prewarm_replay)
        reg_hook("thermometer.clear_replay_cache", clear_replay_cache)

    @router.get("/breadth_880")
    def breadth_880() -> Dict[str, Any]:
        return _breadth.build_breadth_880(ctx)

    return router
