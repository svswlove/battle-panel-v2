# -*- coding: utf-8 -*-
"""amv 插件：只读活跃市值（AMV）快照、regime、仓位上限与板块份额口径状态。"""
from __future__ import annotations

import contextlib
import sys
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from app.shared.live_overlay import lookup_quote, should_overlay
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float, is_postclose as _shared_is_postclose

_rc = load_sibling_module(__file__, __package__ or "", "amv", "research_cache")
_research = load_sibling_module(__file__, __package__ or "", "amv", "research")

for _k in (
    "RS_TTL", "RS_TTL_LIVE", "RS_MEMBER_CAP", "RS_ALL_CAP", "RS_DAYS_MIN", "RS_DAYS_MAX",
    "RS_DAYS_DEFAULT", "RS_PREHEAT", "RS_SPARK_W", "RS_SPARK_H", "RS_SPARK_PAD",
    "RS_LEVELS", "RS_LEVEL_LABEL", "RS_BJ_PREFIXES", "_RS_CACHE", "_RS_CACHE_LOCK", "_RS_CACHE_MAX",
):
    globals()[_k] = getattr(_rc, _k)
_norm_date8 = _rc._norm_date8

DB = "amv_board.db"
PANEL_LIVE, PANEL_REGIME, PANEL_CAP = "amv_live", "amv_regime_latest", "position_cap_latest"
PANEL_BREADTH, PANEL_ALL_A, HCL_JSON = "amv_breadth_latest", "all_a_latest", "hcl_latest"
CALIBER_ENGINE_MARK = "v9"
_CALIBER_TAIL = "六格与板块资金维度的阈值是按 AMV 校准的，这里只作参考。要用完整口径，需自行实现 AMV 计算（见 docs/DATA_SOURCES.md §3）。"
CALIBER_MSG = "当前板块份额口径：{caliber}，不是 AMV 活跃市值。" + _CALIBER_TAIL
CALIBER_MSG_NO_ENGINE = "当前板块份额口径：{caliber}（库内未写 engine 标记），无法确认是 AMV 活跃市值。" + _CALIBER_TAIL


def _owner() -> Any:
    return sys.modules[__name__]


def _rs_is_postclose(ctx: Any) -> bool:
    return _shared_is_postclose(ctx)


def _rs_base(ctx: Any, level: str, days: int) -> Dict[str, Any]:
    return _research._rs_base(ctx, level, days, owner=_owner())


def _ctx_read(ctx: Any, attr: str, name: str, expect_dict: bool = False) -> Any:
    if not callable(getter := getattr(ctx, attr, None)):
        raise HTTPException(status_code=500, detail=f"ctx.{attr} 不可用")
    try:
        data = getter(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=f"{name} 不存在: {exc}")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"{name} 读取失败: {exc}")
    if expect_dict and not isinstance(data, dict):
        raise HTTPException(status_code=503, detail=f"{name} 顶层不是对象")
    return data


def _load(ctx: Any, name: str) -> Dict[str, Any]:
    return _ctx_read(ctx, "panel_json", name)


def _json(ctx: Any, name: str) -> Dict[str, Any]:
    return _ctx_read(ctx, "json_read", name, expect_dict=True)


def _db_read(ctx: Any):
    if not callable(getter := getattr(ctx, "db_read", None)):
        raise HTTPException(status_code=500, detail="ctx.db_read 不可用")
    try:
        return getter(DB)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"{DB} 不可读: {exc}")


def _caliber_unreadable(reason: str) -> Dict[str, Any]:
    return {"ok": False, "is_amv": False, "caliber": None, "engine": None, "latest_date": None,
            "message": f"口径状态不可读（{reason}），六格阈值是否可比无法确认。"}


def build_caliber(ctx: Any) -> Dict[str, Any]:
    try:
        conn = _db_read(ctx)
    except HTTPException as exc:
        return _caliber_unreadable(str(exc.detail))
    try:
        rows = conn.execute("SELECT key, value FROM store_meta").fetchall()
    except Exception as exc:  # noqa: BLE001
        return _caliber_unreadable(f"{type(exc).__name__}: {exc}"[:200])
    finally:
        with contextlib.suppress(Exception):
            conn.close()
    meta = {str(k): ("" if v is None else str(v)) for k, v in rows}
    engine, caliber = meta.get("engine") or "", meta.get("caliber") or ""
    is_amv = CALIBER_ENGINE_MARK in engine.lower()
    msg = None if is_amv else (CALIBER_MSG if engine else CALIBER_MSG_NO_ENGINE).format(caliber=caliber or "未知")
    return {"ok": True, "is_amv": is_amv, "caliber": caliber or None, "engine": engine or None, "latest_date": meta.get("latest_date") or None, "message": msg}


def _sim_watermark_iso(ctx: Any) -> Optional[str]:
    return _rc._replay_info(ctx)[1]


def build_daily(ctx: Any, days: int) -> Dict[str, Any]:
    days, w_iso, conn = max(1, min(2000, int(days or 250))), _sim_watermark_iso(ctx), _db_read(ctx)
    try:
        cur = (conn.execute("SELECT date, total FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT ?", (w_iso, days))
               if w_iso else conn.execute("SELECT date, total FROM daily_total ORDER BY date DESC LIMIT ?", (days,)))
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        with contextlib.suppress(Exception):
            conn.close()
    rows.reverse()
    if not rows:
        raise HTTPException(status_code=404, detail="daily_total 无数据")
    totals = [float(r["total"]) if r.get("total") is not None else None for r in rows]
    ma10 = [round(sum(w) / len(w), 2) if (val is not None and (w := [x for x in totals[max(0, i - 9):i + 1] if x is not None])) else None for i, val in enumerate(totals)]
    return {"days": len(rows), "unit": "元", "dates": [r["date"] for r in rows], "total": totals, "total_yi": [round(v / 1e8, 2) if v is not None else None for v in totals], "ma10": ma10}


def _date_of(payload: Dict[str, Any]) -> str | None:
    for key in ("trade_date", "date"):
        if payload.get(key):
            return str(payload[key])
    return str(meta["trade_date"]) if isinstance(meta := payload.get("meta"), dict) and meta.get("trade_date") else None


def build_summary(ctx: Any) -> Dict[str, Any]:
    live, regime, cap = _load(ctx, PANEL_LIVE), _load(ctx, PANEL_REGIME), _load(ctx, PANEL_CAP)
    live_date, regime_date, cap_date = _date_of(live), _date_of(regime), _date_of(cap)
    state_date, all_block = str(live.get("state_date") or live_date or "") or None, live.get("all") or {}
    return {
        "trade_date": live_date or regime_date, "asof": live.get("asof"), "phase": live.get("phase"),
        "amv": all_block.get("amv"), "amv_pct": all_block.get("amv_pct"),
        "coverage": live.get("coverage") or {}, "forecast": live.get("forecast") or {}, "breadth": live.get("breadth") or {},
        "regime": {"date": regime_date, "last_switch": regime.get("last_switch") or {}, **{k: regime.get(k) for k in ("state", "resonance", "ma10", "pct", "amv", "generated_at")}},
        "position_cap": {"trade_date": cap_date, **{k: cap.get(k) for k in ("regime", "base_pct", "final_pct", "cap_amount", "total_asset", "degraded", "warning")}},
        "consistency": {
            "live_date": live_date, "live_state_date": state_date, "regime_date": regime_date, "position_cap_date": cap_date,
            "stale": {"live_vs_regime": bool(state_date and regime_date and state_date != regime_date), "cap_vs_live": bool(cap_date and live_date and cap_date != live_date)},
        },
    }


def build_hcl(ctx: Any) -> Dict[str, Any]:
    data = {**_json(ctx, HCL_JSON), "ok": True}
    try:
        want, got = str(ctx.trade_clock.expected_data_date8() or ""), str(data.get("date") or "")
        data["stale"] = bool(want and got and got < want)
        if data["stale"]:
            data["stale_expected"], data["stale_note"] = want, f"数据源已停用（通达信客户端 TQ 接口），读数停在 {got}"
    except Exception:  # noqa: BLE001
        data["stale"] = None
    return data


def build_breadth(ctx: Any) -> Dict[str, Any]:
    return _load(ctx, PANEL_BREADTH)


def _live_indices_opt(ctx: Any) -> Dict[str, Dict[str, Any]]:
    if not callable(fn := getattr(getattr(ctx, "quotes", None), "live_indices", None)):
        return {}
    try:
        res = fn(allow_fetch=True, wait_s=1.0)
    except TypeError:
        try:
            res = fn()
        except Exception:  # noqa: BLE001
            return {}
    except Exception:  # noqa: BLE001
        return {}
    return res if isinstance(res, dict) else {}


def build_all_a(ctx: Any) -> Dict[str, Any]:
    doc = _load(ctx, PANEL_ALL_A)
    if not isinstance(doc, dict):
        return doc
    use_live, phase = should_overlay(ctx, doc_date := doc.get("date"))
    if not use_live or not (idx_map := _live_indices_opt(ctx)) or not isinstance(q := lookup_quote(idx_map, "880008.SH"), dict):
        return doc
    price = as_float(q.get("price")) if as_float(q.get("price")) is not None else as_float(q.get("last"))
    snap_d8, doc_d8 = _norm_date8(q.get("trade_date")) or _norm_date8(q.get("asof")), _norm_date8(doc_date)
    if price is None or price <= 0 or not snap_d8 or (doc_d8 and snap_d8 <= doc_d8):
        return doc
    if callable(status_fn := getattr(getattr(ctx, "trade_clock", None), "status", None)):
        with contextlib.suppress(Exception):
            if (tc_today := _norm_date8((status_fn() or {}).get("today"))) and snap_d8 != tc_today:
                return doc

    out = {**doc, "close": round(price, 2), "date": snap_d8, "live_phase": phase}
    if (pct := as_float(q.get("pct")) if as_float(q.get("pct")) is not None else as_float(q.get("change_pct"))) is not None:
        out["pct"] = round(pct, 2)
    for dk, sk in (("prev_close", "pre_close"), ("open", "open"), ("high", "high"), ("low", "low")):
        if (v := as_float(q.get(sk))) is not None and v > 0:
            out[dk] = round(v, 2)
    if q.get("asof"):
        out["live_asof"] = q["asof"]
    for mk, dk in (("ma5", "dist5_pct"), ("ma10", "dist10_pct"), ("ma20", "dist20_pct")):
        if (mv := as_float(out.get(mk))) is not None and mv > 0:
            out[dk] = round((price / mv - 1.0) * 100.0, 2)
    if isinstance(b8805 := lookup_quote(idx_map, "880005.SH"), dict):
        up_v = as_float(b8805.get("last")) if as_float(b8805.get("last")) is not None else as_float(b8805.get("price"))
        if up_v is not None and up_v >= 0:
            out["up_count"] = int(round(up_v))
        if (dn_v := as_float(b8805.get("open"))) is not None and dn_v >= 0:
            out["down_count"] = int(round(dn_v))
    return out


def build_amv_research(ctx: Any, level: Any = "L2", code: Any = "", days: Any = 30, live: Any = 0, scope: Any = "board") -> Dict[str, Any]:
    return _research.build_amv_research(ctx, level=level, code=code, days=days, live=live, scope=scope, owner=_owner())


def register(ctx: Any) -> APIRouter:
    router = APIRouter()
    for p, fn in (
        ("/caliber.json", lambda: JSONResponse(build_caliber(ctx), headers={"Cache-Control": "no-store"})),
        ("/summary", lambda: build_summary(ctx)), ("/live", lambda: _load(ctx, PANEL_LIVE)),
        ("/regime", lambda: _load(ctx, PANEL_REGIME)), ("/position_cap", lambda: _load(ctx, PANEL_CAP)),
        ("/indices", lambda: (lambda d: {"trade_date": _date_of(d), "indices": d.get("indices") or []})(_load(ctx, PANEL_LIVE))),
        ("/sectors", lambda: (lambda d: {"trade_date": _date_of(d), "sectors": d.get("sectors") or {}})(_load(ctx, PANEL_LIVE))),
        ("/hcl", lambda: build_hcl(ctx)), ("/breadth", lambda: build_breadth(ctx)), ("/all_a", lambda: build_all_a(ctx)),
    ):
        router.add_api_route(p, fn, methods=["GET"])

    @router.get("/daily")
    def daily(days: int = Query(default=250)) -> Dict[str, Any]:
        return build_daily(ctx, days)

    @router.get("/history")
    def history(code: str = Query(default="ALL"), days: int = Query(default=60)) -> Dict[str, Any]:
        if code.upper() != "ALL":
            raise HTTPException(status_code=400, detail="v0.1 仅支持 code=ALL（daily_total）")
        return {"code": "ALL", **build_daily(ctx, days)}

    @router.get("/research")
    def research(level: str = Query(default="L2"), code: str = Query(default=""), days: int = Query(default=30),
                 live: int = Query(default=0), scope: str = Query(default="board")) -> Dict[str, Any]:
        return build_amv_research(ctx, level=level, code=code, days=days, live=live, scope=scope)

    def _prewarm_replay(wm8: str) -> Dict[str, Any]:
        d8 = _norm_date8(wm8)
        if not d8:
            return {"ok": False}
        w_iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"
        res = _research._rs_base(ctx, "L2", RS_DAYS_DEFAULT, owner=_owner(), w_iso_override=w_iso)
        return {"ok": bool(res.get("ok")), "wm_iso": w_iso}

    if callable(reg_hook := getattr(ctx, "register_hook", None)):
        reg_hook("amv.prewarm_replay", _prewarm_replay)

    return router
