# -*- coding: utf-8 -*-
"""intraday 插件后端：板块轨迹摘要、全A 日线、外盘分时、龙队穿透率与健康自省（全只读）。"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

from app.core.contract import get_sim_context as _core_get_sim_context, is_replay as _core_is_replay
from app.shared.plugin_kit import load_sibling_module

_GI = load_sibling_module(__file__, __package__ or "", "intraday", "global_indices")
_PV = load_sibling_module(__file__, __package__ or "", "intraday", "penetration_view")
_PI = load_sibling_module(__file__, __package__ or "", "intraday", "penetration_intraday")

TRACK_PANEL = "amv_live_sector_track"
CARD_ID = "intraday.main"
REFRESH_EVERY_MS = 20000
SESSION_OPEN, SESSION_CLOSE = "09:30", "15:00"
TOP_DEFAULT, TOP_MAX = 6, 20

DATA_SOURCES = (
    "/api/panic",
    "/api/amv_live.json",
    "/api/breadth_880.json",
    "/api/sector_intraday.json?codes=",
    "/api/p/intraday/summary",
    "/api/p/intraday/global-indices",
    "/api/p/intraday/penetration",
    "/api/p/intraday/penetration-intraday",
)

ALL_A_GLB = "sh880008"
ALL_A_TTL = 120.0
_ALL_A_CACHE: Dict[str, Any] = {"at": 0.0, "doc": None}
THERMO_PLUGIN = "thermometer"
THERMO_INDEX_OUTPUT = "index_880008_series"
THERMO_SOURCE = "thermometer:index_880008"
ELTDX_SOURCE = "eltdx:%s" % ALL_A_GLB


def _safe_call(obj: Any, *attrs: str, default: Any = None) -> Any:
    for attr in attrs:
        fn = getattr(obj, attr, None) if obj is not None else None
        if callable(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001
                return default
    return default


def _sim_context(ctx: Any = None) -> Any:
    cur = _safe_call(getattr(ctx, "sim", None), "current", "get_sim_context")
    return cur if cur is not None else _core_get_sim_context()


def _is_sim_replay(ctx: Any = None) -> bool:
    sim = getattr(ctx, "sim", None)
    if callable(getattr(sim, "is_replay", None)):
        return bool(_safe_call(sim, "is_replay", default=False))
    return bool(_core_is_replay())


def _sim_watermark8(ctx: Any = None) -> str:
    if not _is_sim_replay(ctx):
        return ""
    raw = _safe_call(getattr(ctx, "sim", None), "daily_watermark")
    d8 = _date_key(raw) if raw else ""
    if len(d8) == 8 and d8.isdigit():
        return d8
    sc = _sim_context(ctx)
    wm = _date_key(getattr(sc, "daily_watermark", "") or getattr(sc, "as_of_date", ""))
    return wm if (len(wm) == 8 and wm.isdigit()) else ""


def _bar_attr(bar: Any, *names: str) -> Any:
    for name in names:
        val = getattr(bar, name, None)
        if val is not None:
            return val
    return None


def _date_key(raw: Any) -> str:
    return raw.strftime("%Y%m%d") if hasattr(raw, "strftime") else str(raw or "").replace("-", "")[:8]


def _series_rows(bars: List[Any], n: int) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    prev: Optional[float] = None
    for date, close in bars:
        pct = None if not prev else round((close - prev) / prev * 100.0, 2)
        rows.append({"date": date, "close": round(close, 2), "pct": pct})
        prev = close
    return rows[-n:]


def _thermometer_bars(
    ctx: Any, want: int, min_date8: str = "", max_date8: str = "",
) -> Optional[List[Any]]:
    read = getattr(ctx, "output_read", None)
    if not callable(read):
        return None
    try:
        doc = read(THERMO_PLUGIN, THERMO_INDEX_OUTPUT, None)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict):
        return None
    raw = doc.get("series") if isinstance(doc.get("series"), list) else doc.get("bars")
    if not isinstance(raw, list):
        return None
    bars: List[Tuple[str, float]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        date = _date_key(item.get("date") if item.get("date") is not None else item.get("time"))
        close = _num(item.get("close"))
        if date and close is not None and close > 0.0 and (not max_date8 or date <= max_date8):
            bars.append((date, close))
    if not bars:
        return None
    bars.sort(key=lambda r: r[0])
    if min_date8:
        meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
        merged_last = _date_key(meta.get("merged_last"))
        if bars[-1][0] < min_date8 or (len(merged_last) == 8 and merged_last < min_date8):
            return None
    return bars[-want:]


def _live_880008_point(ctx: Any) -> Optional[Tuple[str, float]]:
    fn = getattr(getattr(ctx, "quotes", None), "live_indices", None)
    if not callable(fn):
        return None
    try:
        idx_map = fn(wait_s=0.5) or {}
    except TypeError:
        try:
            idx_map = fn() or {}
        except Exception:  # noqa: BLE001
            return None
    except Exception:  # noqa: BLE001
        return None
    rec = (idx_map.get("880008.SH") or idx_map.get("sh880008")) if isinstance(idx_map, dict) else None
    if not isinstance(rec, dict):
        return None
    close = _num(rec.get("price") if rec.get("price") is not None else rec.get("last"))
    if close is None or close <= 0.0:
        return None
    d8 = _date_key(rec.get("asof") or rec.get("trade_date"))
    if len(d8) != 8 or not d8.isdigit():
        d8 = _date_key(_safe_call(getattr(ctx, "trade_clock", None), "expected_data_date8", default=""))
    return (d8, close) if (len(d8) == 8 and d8.isdigit()) else None


def _quotes_daily_pairs(ctx: Any, n: int, max_date8: str = "") -> Tuple[List[Tuple[str, float]], str]:
    try:
        bars = ctx.quotes.daily_bars(ALL_A_GLB, max(n + 10, 80)) or []
    except Exception as exc:  # noqa: BLE001
        return [], "%s: %s" % (type(exc).__name__, exc)
    pairs: List[Tuple[str, float]] = []
    for bar in bars:
        date = _date_key(_bar_attr(bar, "time"))
        close = _bar_attr(bar, "close_price", "close")
        if date and close is not None and (not max_date8 or date <= max_date8):
            pairs.append((date, float(close)))
    pairs.sort(key=lambda r: r[0])
    return pairs, ""


def _all_a_series(ctx: Any, n: int) -> Dict[str, Any]:
    """全A 880008 最近 n 个交易日涨跌幅序列（盘后优先 thermometer 产物，否则回退 eltdx + 实时点）。"""
    if _is_sim_replay(ctx):
        wm8 = _sim_watermark8(ctx)
        pairs = _thermometer_bars(ctx, n + 1, max_date8=wm8)
        source, err = (THERMO_SOURCE, "") if pairs else ("", "")
        if not pairs:
            pairs, err = _quotes_daily_pairs(ctx, n, max_date8=wm8)
            if pairs:
                source = ELTDX_SOURCE
        rows = _series_rows(pairs, n) if pairs else []
        return {
            "ok": bool(rows), "code": ALL_A_GLB, "rows": rows, "source": source,
            "reason": err or ("" if rows else "回放态全A指数历史序列不可用"), "sim_replay": True,
        }

    now = time.time()
    cached = _ALL_A_CACHE.get("doc")
    if (cached is not None and now - float(_ALL_A_CACHE.get("at") or 0) < ALL_A_TTL
            and len(cached.get("rows") or []) >= n):
        return {**cached, "rows": (cached.get("rows") or [])[-n:]}

    tc = getattr(ctx, "trade_clock", None)
    postclose = bool(_safe_call(tc, "postclose", default=False))
    cand = _date_key(_safe_call(tc, "expected_data_date8", default=""))
    expected8 = cand if (len(cand) == 8 and cand.isdigit()) else ""

    pairs = _thermometer_bars(ctx, n + 1, min_date8=expected8) if postclose else None
    source, err = (THERMO_SOURCE, "") if pairs else ("", "")
    if not pairs:
        pairs, err = _quotes_daily_pairs(ctx, n)
        live_pt = _live_880008_point(ctx)
        if live_pt is not None:
            if pairs and live_pt[0] == pairs[-1][0]:
                pairs[-1] = live_pt
            elif not pairs or live_pt[0] > pairs[-1][0]:
                pairs.append(live_pt)
        if pairs:
            source = ELTDX_SOURCE
    rows = _series_rows(pairs, n) if pairs else []
    doc: Dict[str, Any] = {
        "ok": bool(rows), "code": ALL_A_GLB, "rows": rows, "source": source,
        "reason": err or ("" if rows else "thermometer 产物不可用、eltdx %s 返回空" % ALL_A_GLB),
    }
    _ALL_A_CACHE.update(at=now, doc=doc)
    return doc


def _dkey(x: Any) -> str:
    return str(x).replace("-", "")


def _in_session(ts: Any) -> bool:
    return SESSION_OPEN <= str(ts or "")[11:16] <= SESSION_CLOSE


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if (f != f or f in (float("inf"), float("-inf"))) else f


def _row(code: str, board: Dict[str, Any], all_v: Optional[float]) -> Dict[str, Any]:
    amv = _num(board.get("amv_pct"))
    return {
        "code": code,
        "name": board.get("name") or code,
        "amv_pct": None if amv is None else round(amv, 4),
        "rel": None if (amv is None or all_v is None) else round(amv - all_v, 4),
        "chg_e": _num(board.get("chg_e")),
        "chg_w": _num(board.get("chg_w")),
        "amt_share": _num(board.get("amt_share")),
    }


def build_summary(doc: Any, date: Any = "", top: int = TOP_DEFAULT) -> Dict[str, Any]:
    """把 `amv_live_sector_track` 文档裁成轻量摘要（全A 序列 + 领先/落后板块）。"""
    top = max(1, min(int(top or TOP_DEFAULT), TOP_MAX))
    if not isinstance(doc, dict) or not isinstance(doc.get("dates"), dict):
        return {"ok": False, "reason": "板块轨迹文件缺少 dates 段"}
    keys = [k for k in doc["dates"] if doc["dates"].get(k)]
    if not keys:
        return {"ok": False, "reason": "板块轨迹文件暂无任何交易日快照"}

    want = _dkey(date) if date else ""
    picked = next((k for k in keys if _dkey(k) == want), None) or max(keys, key=_dkey)
    snaps = [s for s in (doc["dates"].get(picked) or []) if isinstance(s, dict) and _in_session(s.get("ts"))]
    if not snaps:
        return {"ok": False, "reason": "当日快照均在盘中时段之外（09:30–15:00 无点）", "date": picked, "snaps": 0}

    series = [{"t": str(s.get("ts") or "")[11:16], "all": _num(s.get("all"))} for s in snaps]
    latest = snaps[-1]
    all_v = _num(latest.get("all"))
    rows = [_row(c, b, all_v) for c, b in (latest.get("boards") or {}).items() if isinstance(b, dict)]
    rated = sorted((r for r in rows if r["rel"] is not None), key=lambda r: r["rel"], reverse=True)

    first_all = next((p["all"] for p in series if p["all"] is not None), None)
    meta = doc.get("meta") or {}
    return {
        "ok": True, "date": picked,
        "asof": meta.get("generated_at") or "",
        "source": meta.get("source") or "",
        "last_ts": latest.get("ts") or "",
        "snaps": len(snaps), "boards_total": len(rows), "all_series": series,
        "first_all": first_all, "last_all": all_v,
        "all_delta": None if (first_all is None or all_v is None) else round(all_v - first_all, 4),
        "strong": sum(1 for r in rated if (r["rel"] or 0) > 0),
        "weak": sum(1 for r in rated if (r["rel"] or 0) < 0),
        "leaders": rated[:top], "laggards": list(reversed(rated[-top:])), "top": top,
    }


def build_health() -> Dict[str, Any]:
    return {
        "ok": True, "plugin": "intraday", "card": CARD_ID, "read_only": True,
        "refresh_every_ms": REFRESH_EVERY_MS, "sources": list(DATA_SOURCES),
        "write_ops": [], "summary_panel": TRACK_PANEL,
    }


def register(ctx: Any) -> APIRouter:
    router = APIRouter()
    reg_hook = getattr(ctx, "register_hook", None)
    if callable(reg_hook):
        reg_hook(
            "intraday.preload_replay_global_indices",
            lambda d8, force=False: _GI.preload_replay_global_indices(d8, ctx=ctx, force=bool(force)),
        )

    @router.get("/health")
    def health() -> Dict[str, Any]:
        return build_health()

    @router.get("/global-indices")
    def global_indices(force: bool = Query(default=False)) -> Dict[str, Any]:
        if _is_sim_replay(ctx):
            sc = _sim_context(ctx)
            as_of_date = getattr(sc, "as_of_date", "") if sc is not None else ""
            if not as_of_date:
                return {"ok": False, "sim_sealed": True, "items": [], "reason": "回放时钟未就绪"}
            as_of_time = getattr(sc, "as_of_time", "15:00:00") if sc is not None else "15:00:00"
            return _GI.fetch_replay_global_indices(ctx, str(as_of_date), str(as_of_time or "15:00:00"), force=bool(force))
        return _GI.fetch_global_indices(ctx, force=bool(force))

    @router.get("/index-series")
    def index_series(n: int = Query(default=160, ge=20, le=400)) -> Dict[str, Any]:
        return _all_a_series(ctx, n)

    @router.get("/penetration")
    def penetration(date: str = Query(default="")) -> Dict[str, Any]:
        return _PV.build_penetration_response(
            ctx, date=date, sim_replay=_is_sim_replay(ctx), watermark8=_sim_watermark8(ctx),
        )

    @router.get("/penetration-intraday")
    def penetration_intraday(date: str = Query(default=""), force: bool = Query(default=False)) -> Dict[str, Any]:
        replay = _is_sim_replay(ctx)
        sc = _sim_context(ctx) if replay else None
        return _PI.build_penetration_intraday_response(
            ctx, date=date, force=bool(force), sim_replay=replay, watermark8=_sim_watermark8(ctx),
            as_of_date=str(getattr(sc, "as_of_date", "") or "") if sc is not None else "",
            as_of_time=str(getattr(sc, "as_of_time", "15:00:00") or "15:00:00") if sc is not None else "",
        )

    @router.get("/summary")
    def summary(date: str = Query(default=""), top: int = Query(default=TOP_DEFAULT)) -> Dict[str, Any]:
        if TRACK_PANEL not in getattr(ctx.manifest, "panel_read", ()):
            raise HTTPException(status_code=500, detail="%s 未在 manifest.data.panel 声明（白名单双校验的第一半）" % TRACK_PANEL)
        try:
            doc = ctx.panel_json(TRACK_PANEL)
        except FileNotFoundError:
            if _is_sim_replay(ctx):
                return {"ok": False, "sim_sealed": True, "reason": "当前回放日无盘中板块轨迹快照"}
            raise HTTPException(status_code=404, detail="板块轨迹生产文件不存在：%s.json" % TRACK_PANEL)
        except PermissionError as exc:
            raise HTTPException(status_code=500, detail="板块轨迹未在插件清单声明：%s" % (exc,))
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=503, detail="板块轨迹文件读取失败：%s: %s" % (type(exc).__name__, exc))
        return build_summary(doc, date=date, top=top)

    return router
