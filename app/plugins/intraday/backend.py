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
_BD = load_sibling_module(__file__, __package__ or "", "intraday", "breadth_dist")

TRACK_PANEL, CARD_ID, REFRESH_EVERY_MS = "amv_live_sector_track", "intraday.main", 20000
SESSION_OPEN, SESSION_CLOSE, TOP_DEFAULT, TOP_MAX = "09:30", "15:00", 6, 20
DATA_SOURCES = ("/api/panic", "/api/amv_live.json", "/api/breadth_880.json", "/api/sector_intraday.json?codes=", "/api/p/intraday/breadth-dist", "/api/p/intraday/summary", "/api/p/intraday/global-indices", "/api/p/intraday/penetration", "/api/p/intraday/penetration-intraday")
ALL_A_GLB, ALL_A_TTL = "sh880008", 120.0
_ALL_A_CACHE: Dict[str, Any] = {"at": 0.0, "doc": None}
THERMO_PLUGIN = "thermometer"
THERMO_INDEX_OUTPUT = "index_880008_series"
THERMO_SOURCE = "thermometer:index_880008"
ELTDX_SOURCE = f"eltdx:{ALL_A_GLB}"

def _safe_call(obj: Any, *attrs: str, default: Any = None) -> Any:
    for attr in attrs:
        if callable(fn := getattr(obj, attr, None) if obj is not None else None):
            try: return fn()
            except Exception: return default  # noqa: BLE001
    return default

def _date_key(raw: Any) -> str: return raw.strftime("%Y%m%d") if hasattr(raw, "strftime") else str(raw or "").replace("-", "")[:8]
def _d8(raw: Any) -> str: d = _date_key(raw); return d if (len(d) == 8 and d.isdigit()) else ""
def _sim_context(ctx: Any = None) -> Any: cur = _safe_call(getattr(ctx, "sim", None), "current", "get_sim_context"); return cur if cur is not None else _core_get_sim_context()
def _is_sim_replay(ctx: Any = None) -> bool: sim = getattr(ctx, "sim", None); return bool(_safe_call(sim, "is_replay", default=False)) if callable(getattr(sim, "is_replay", None)) else bool(_core_is_replay())
def _sim_watermark8(ctx: Any = None) -> str:
    if not _is_sim_replay(ctx): return ""
    return _d8(_safe_call(getattr(ctx, "sim", None), "daily_watermark")) or _d8(getattr(sc := _sim_context(ctx), "daily_watermark", "") or getattr(sc, "as_of_date", ""))

def _num(v: Any) -> Optional[float]:
    try: f = float(v)
    except (TypeError, ValueError): return None
    return None if (f != f or f in (float("inf"), float("-inf"))) else f

def _series_rows(bars: List[Any], n: int) -> List[Dict[str, Any]]:
    rows, prev = [], None
    for date, close in bars:
        rows.append({"date": date, "close": round(close, 2), "pct": None if not prev else round((close - prev) / prev * 100.0, 2)})
        prev = close
    return rows[-n:]

def _thermometer_bars(ctx: Any, want: int, min_date8: str = "", max_date8: str = "") -> Optional[List[Any]]:
    try: doc = read(THERMO_PLUGIN, THERMO_INDEX_OUTPUT, None) if callable(read := getattr(ctx, "output_read", None)) else None
    except Exception: return None  # noqa: BLE001
    if not isinstance(doc, dict) or not isinstance(raw := (doc.get("series") if isinstance(doc.get("series"), list) else doc.get("bars")), list): return None
    bars = sorted(((d, c) for it in raw if isinstance(it, dict) and (d := _date_key(it.get("date") if it.get("date") is not None else it.get("time"))) and (c := _num(it.get("close"))) is not None and c > 0.0 and (not max_date8 or d <= max_date8)), key=lambda r: r[0])
    if not bars: return None
    if min_date8:
        merged_last = _date_key((doc.get("meta") if isinstance(doc.get("meta"), dict) else {}).get("merged_last"))
        if bars[-1][0] < min_date8 or (len(merged_last) == 8 and merged_last < min_date8): return None
    return bars[-want:]

def _live_880008_point(ctx: Any) -> Optional[Tuple[str, float]]:
    if not callable(fn := getattr(getattr(ctx, "quotes", None), "live_indices", None)): return None
    try: idx_map = fn(wait_s=0.5) or {}
    except TypeError:
        try: idx_map = fn() or {}
        except Exception: return None  # noqa: BLE001
    except Exception: return None  # noqa: BLE001
    rec = (idx_map.get("880008.SH") or idx_map.get("sh880008")) if isinstance(idx_map, dict) else None
    if not isinstance(rec, dict) or (close := _num(rec.get("price") if rec.get("price") is not None else rec.get("last"))) is None or close <= 0.0: return None
    d8 = _d8(rec.get("asof") or rec.get("trade_date")) or _d8(_safe_call(getattr(ctx, "trade_clock", None), "expected_data_date8", default=""))
    return (d8, close) if d8 else None

def _quotes_daily_pairs(ctx: Any, n: int, max_date8: str = "") -> Tuple[List[Tuple[str, float]], str]:
    try: bars = ctx.quotes.daily_bars(ALL_A_GLB, max(n + 10, 80)) or []
    except Exception as exc: return [], f"{type(exc).__name__}: {exc}"  # noqa: BLE001
    return sorted(((d, float(c)) for bar in bars if (d := _date_key(getattr(bar, "time", None))) and (c := getattr(bar, "close_price", None) if getattr(bar, "close_price", None) is not None else getattr(bar, "close", None)) is not None and (not max_date8 or d <= max_date8)), key=lambda r: r[0]), ""

def _all_a_series(ctx: Any, n: int) -> Dict[str, Any]:
    """全A 880008 最近 n 个交易日涨跌幅序列（盘后优先 thermometer 产物，否则回退 eltdx + 实时点）。"""
    if _is_sim_replay(ctx):
        wm8 = _sim_watermark8(ctx)
        pairs, source, err = _thermometer_bars(ctx, n + 1, max_date8=wm8), THERMO_SOURCE, ""
        if not pairs:
            pairs, err = _quotes_daily_pairs(ctx, n, max_date8=wm8)
            source = ELTDX_SOURCE if pairs else ""
        rows = _series_rows(pairs, n) if pairs else []
        return {"ok": bool(rows), "code": ALL_A_GLB, "rows": rows, "source": source, "reason": err or ("" if rows else "回放态全A指数历史序列不可用"), "sim_replay": True}

    now, cached = time.time(), _ALL_A_CACHE.get("doc")
    if cached is not None and now - float(_ALL_A_CACHE.get("at") or 0) < ALL_A_TTL and len(cached.get("rows") or []) >= n:
        return {**cached, "rows": (cached.get("rows") or [])[-n:]}
    tc = getattr(ctx, "trade_clock", None)
    pairs = _thermometer_bars(ctx, n + 1, min_date8=_d8(_safe_call(tc, "expected_data_date8", default=""))) if bool(_safe_call(tc, "postclose", default=False)) else None
    source, err = (THERMO_SOURCE, "") if pairs else ("", "")
    if not pairs:
        pairs, err = _quotes_daily_pairs(ctx, n)
        if (live_pt := _live_880008_point(ctx)) is not None:
            if pairs and live_pt[0] == pairs[-1][0]: pairs[-1] = live_pt
            elif not pairs or live_pt[0] > pairs[-1][0]: pairs.append(live_pt)
        source = ELTDX_SOURCE if pairs else ""
    rows = _series_rows(pairs, n) if pairs else []
    doc = {"ok": bool(rows), "code": ALL_A_GLB, "rows": rows, "source": source, "reason": err or ("" if rows else f"thermometer 产物不可用、eltdx {ALL_A_GLB} 返回空")}
    _ALL_A_CACHE.update(at=now, doc=doc)
    return doc

def _row(code: str, board: Dict[str, Any], all_v: Optional[float]) -> Dict[str, Any]:
    amv = _num(board.get("amv_pct"))
    return {"code": code, "name": board.get("name") or code, "amv_pct": None if amv is None else round(amv, 4), "rel": None if (amv is None or all_v is None) else round(amv - all_v, 4), "chg_e": _num(board.get("chg_e")), "chg_w": _num(board.get("chg_w")), "amt_share": _num(board.get("amt_share"))}

def _idx_amv_series(snaps: List[Dict[str, Any]]) -> Dict[str, Any]:
    idx_snaps = [s for s in snaps if isinstance(s.get("idx_amv"), dict) and s["idx_amv"]]
    if not idx_snaps:
        return {"ts": [], "codes": {}}
    ts_list = [str(s.get("ts") or "")[11:16] for s in idx_snaps]
    codes = sorted({k for s in idx_snaps for c in s["idx_amv"] if (k := str(c).strip().upper()) and k != "ALL"})
    series: Dict[str, List[Optional[float]]] = {}
    for code in codes:
        vals = [None if (v := _num(s["idx_amv"].get(code))) is None else round(v, 4) for s in idx_snaps]
        if any(v is not None for v in vals):
            series[code] = vals
    return {"ts": ts_list, "codes": series} if series else {"ts": [], "codes": {}}


def build_summary(doc: Any, date: Any = "", top: int = TOP_DEFAULT) -> Dict[str, Any]:
    """把 `amv_live_sector_track` 文档裁成轻量摘要（全A 序列 + 领先/落后板块）。"""
    top = max(1, min(int(top or TOP_DEFAULT), TOP_MAX))
    if not isinstance(doc, dict) or not isinstance(doc.get("dates"), dict): return {"ok": False, "reason": "板块轨迹文件缺少 dates 段"}
    if not (keys := [k for k in doc["dates"] if doc["dates"].get(k)]): return {"ok": False, "reason": "板块轨迹文件暂无任何交易日快照"}
    dkey = lambda x: str(x).replace("-", "")
    picked = next((k for k in keys if date and dkey(k) == dkey(date)), None) or max(keys, key=dkey)
    if not (snaps := [s for s in (doc["dates"].get(picked) or []) if isinstance(s, dict) and SESSION_OPEN <= str(s.get("ts") or "")[11:16] <= SESSION_CLOSE]):
        return {"ok": False, "reason": "当日快照均在盘中时段之外（09:30–15:00 无点）", "date": picked, "snaps": 0}
    series = [{"t": str(s.get("ts") or "")[11:16], "all": _num(s.get("all"))} for s in snaps]
    latest, all_v = snaps[-1], _num(snaps[-1].get("all"))
    rows = [_row(c, b, all_v) for c, b in (latest.get("boards") or {}).items() if isinstance(b, dict)]
    rated = sorted((r for r in rows if r["rel"] is not None), key=lambda r: r["rel"], reverse=True)
    first_all, meta = next((p["all"] for p in series if p["all"] is not None), None), (doc.get("meta") or {})
    return {
        "ok": True, "date": picked, "asof": meta.get("generated_at") or "", "source": meta.get("source") or "",
        "last_ts": latest.get("ts") or "", "snaps": len(snaps), "boards_total": len(rows), "all_series": series,
        "idx_amv_series": _idx_amv_series(snaps),
        "first_all": first_all, "last_all": all_v, "all_delta": None if (first_all is None or all_v is None) else round(all_v - first_all, 4),
        "strong": sum(1 for r in rated if (r["rel"] or 0) > 0), "weak": sum(1 for r in rated if (r["rel"] or 0) < 0),
        "leaders": rated[:top], "laggards": list(reversed(rated[-top:])), "top": top,
    }

def build_health() -> Dict[str, Any]:
    return {"ok": True, "plugin": "intraday", "card": CARD_ID, "read_only": True, "refresh_every_ms": REFRESH_EVERY_MS, "sources": list(DATA_SOURCES), "write_ops": [], "summary_panel": TRACK_PANEL}

def register(ctx: Any) -> APIRouter:
    router = APIRouter()
    if callable(reg_hook := getattr(ctx, "register_hook", None)):
        reg_hook("intraday.preload_replay_global_indices", lambda d8, force=False: _GI.preload_replay_global_indices(d8, ctx=ctx, force=bool(force)))

    @router.get("/health")
    def health() -> Dict[str, Any]: return build_health()

    @router.get("/breadth-dist")
    def breadth_dist() -> Dict[str, Any]:
        return _BD.build_breadth_dist_response(ctx, sim_replay=_is_sim_replay(ctx))

    @router.get("/global-indices")
    def global_indices(force: bool = Query(default=False)) -> Dict[str, Any]:
        if _is_sim_replay(ctx):
            sc = _sim_context(ctx)
            if not (as_of_date := getattr(sc, "as_of_date", "") if sc is not None else ""):
                return {"ok": False, "sim_sealed": True, "items": [], "reason": "回放时钟未就绪"}
            return _GI.fetch_replay_global_indices(ctx, str(as_of_date), str(getattr(sc, "as_of_time", "15:00:00") or "15:00:00"), force=bool(force))
        return _GI.fetch_global_indices(ctx, force=bool(force))

    @router.get("/index-series")
    def index_series(n: int = Query(default=160, ge=20, le=400)) -> Dict[str, Any]: return _all_a_series(ctx, n)

    @router.get("/penetration")
    def penetration(date: str = Query(default="")) -> Dict[str, Any]:
        return _PV.build_penetration_response(ctx, date=date, sim_replay=_is_sim_replay(ctx), watermark8=_sim_watermark8(ctx))

    @router.get("/penetration-intraday")
    def penetration_intraday(date: str = Query(default=""), force: bool = Query(default=False)) -> Dict[str, Any]:
        replay = _is_sim_replay(ctx)
        sc = _sim_context(ctx) if replay else None
        return _PI.build_penetration_intraday_response(ctx, date=date, force=bool(force), sim_replay=replay, watermark8=_sim_watermark8(ctx), as_of_date=str(getattr(sc, "as_of_date", "") or "") if sc is not None else "", as_of_time=str(getattr(sc, "as_of_time", "15:00:00") or "15:00:00") if sc is not None else "")

    @router.get("/summary")
    def summary(date: str = Query(default=""), top: int = Query(default=TOP_DEFAULT)) -> Dict[str, Any]:
        if TRACK_PANEL not in getattr(ctx.manifest, "panel_read", ()):
            raise HTTPException(status_code=500, detail=f"{TRACK_PANEL} 未在 manifest.data.panel 声明（白名单双校验的第一半）")
        try: doc = ctx.panel_json(TRACK_PANEL)
        except FileNotFoundError:
            if _is_sim_replay(ctx): return {"ok": False, "sim_sealed": True, "reason": "当前回放日无盘中板块轨迹快照"}
            raise HTTPException(status_code=404, detail=f"板块轨迹生产文件不存在：{TRACK_PANEL}.json")
        except PermissionError as exc: raise HTTPException(status_code=500, detail=f"板块轨迹未在插件清单声明：{exc}")
        except (ValueError, OSError) as exc: raise HTTPException(status_code=503, detail=f"板块轨迹文件读取失败：{type(exc).__name__}: {exc}")
        return build_summary(doc, date=date, top=top)

    return router
