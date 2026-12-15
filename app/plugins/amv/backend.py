# -*- coding: utf-8 -*-
"""amv 插件：只读活跃市值（AMV）快照、regime 与仓位上限，以及**板块份额口径状态**。

数据契约见 docs/CONTRACT.md；本文件不直连文件系统：面板 JSON 走 ctx.panel_json，
库表走 ctx.db_read（只读连接），不自己 sqlite3.connect。

口径状态（`GET /api/p/amv/caliber.json`，2026-11-20）：六格的「钱」维度是 AMV 份额，阈值按
AMV 校准；独立部署只能用替代口径（成交额份额等），数字长得一样但含义不对。能分辨口径的唯一
线索是 `amv_board.db::store_meta` 的 `engine`/`caliber`，而这张表属于本插件的数据 → 判断与
端点都放这里（原先放在 core，被契约测试拦下：core 不许碰业务表与业务词）。
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import re
import sys
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from app.core.contract import get_sim_context as _core_get_sim_context, is_replay as _core_is_replay
from app.shared.live_overlay import lookup_quote, should_overlay
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float, is_postclose as _shared_is_postclose


_rc = load_sibling_module(__file__, __package__ or "", "amv", "research_cache")
_research = load_sibling_module(__file__, __package__ or "", "amv", "research")

RS_TTL = _rc.RS_TTL
RS_TTL_LIVE = _rc.RS_TTL_LIVE
RS_MEMBER_CAP = _rc.RS_MEMBER_CAP
RS_ALL_CAP = _rc.RS_ALL_CAP
RS_DAYS_MIN, RS_DAYS_MAX = _rc.RS_DAYS_MIN, _rc.RS_DAYS_MAX
RS_DAYS_DEFAULT = _rc.RS_DAYS_DEFAULT
RS_PREHEAT = _rc.RS_PREHEAT
RS_SPARK_W, RS_SPARK_H, RS_SPARK_PAD = _rc.RS_SPARK_W, _rc.RS_SPARK_H, _rc.RS_SPARK_PAD
RS_LEVELS = _rc.RS_LEVELS
RS_LEVEL_LABEL = _rc.RS_LEVEL_LABEL
RS_BJ_PREFIXES = _rc.RS_BJ_PREFIXES
_RS_CACHE = _rc._RS_CACHE
_RS_CACHE_LOCK = _rc._RS_CACHE_LOCK
_RS_CACHE_MAX = _rc._RS_CACHE_MAX


def _owner() -> Any:
    return sys.modules[__name__]


def _rs_is_postclose(ctx: Any) -> bool:
    """收盘后（数据固定）时段；保留可 monkeypatch 出口。"""
    return _shared_is_postclose(ctx)


def _rs_base(ctx: Any, level: str, days: int) -> Dict[str, Any]:
    return _research._rs_base(ctx, level, days, owner=_owner())

DB = "amv_board.db"
PANEL_LIVE = "amv_live"
PANEL_REGIME = "amv_regime_latest"
PANEL_CAP = "position_cap_latest"
PANEL_BREADTH = "amv_breadth_latest"
PANEL_ALL_A = "all_a_latest"
HCL_JSON = "hcl_latest"


def _load(ctx: Any, name: str) -> Dict[str, Any]:
    getter = getattr(ctx, "panel_json", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    try:
        return getter(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="%s 不存在: %s" % (name, exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="%s 读取失败: %s" % (name, exc))


def _db_read(ctx: Any):
    getter = getattr(ctx, "db_read", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.db_read 不可用")
    try:
        return getter(DB)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="%s 不可读: %s" % (DB, exc))


# ---------------------------------------------------------------- 口径状态
# engine 里出现 v9 = 死筹源有界递推（AMV 本体）。改口径判定标记时，同步 docs/DATA_SOURCES.md §3。
CALIBER_ENGINE_MARK = "v9"
CALIBER_MSG = (
    "当前板块份额口径：{caliber}，不是 AMV 活跃市值。"
    "六格与板块资金维度的阈值是按 AMV 校准的，这里只作参考。"
    "要用完整口径，需自行实现 AMV 计算（见 docs/DATA_SOURCES.md §3）。"
)
CALIBER_MSG_NO_ENGINE = (
    "当前板块份额口径：{caliber}（库内未写 engine 标记），无法确认是 AMV 活跃市值。"
    "六格与板块资金维度的阈值是按 AMV 校准的，这里只作参考。"
    "要用完整口径，需自行实现 AMV 计算（见 docs/DATA_SOURCES.md §3）。"
)


def _caliber_unreadable(reason: str) -> Dict[str, Any]:
    """读不到就说读不到，不 500 拖垮面板（面板其余部分照常）。"""
    return {
        "ok": False,
        "is_amv": False,
        "caliber": None,
        "engine": None,
        "latest_date": None,
        "message": "口径状态不可读（%s），六格阈值是否可比无法确认。" % reason,
    }


def build_caliber(ctx: Any) -> Dict[str, Any]:
    """当前板块份额口径：`ok` = 读库成功；`is_amv` = engine 含 v9。

    只 `SELECT store_meta`；不缓存（盘后重建会改 engine/latest_date，缓存只会让提示说谎）。
    """
    try:
        conn = _db_read(ctx)
    except HTTPException as exc:
        return _caliber_unreadable(str(exc.detail))
    try:
        rows = conn.execute("SELECT key, value FROM store_meta").fetchall()
    except Exception as exc:  # noqa: BLE001 - 读异常一律降级成状态，绝不 500
        return _caliber_unreadable(("%s: %s" % (type(exc).__name__, exc))[:200])
    finally:
        with contextlib.suppress(Exception):
            conn.close()

    meta = {str(k): ("" if v is None else str(v)) for k, v in rows}
    engine = meta.get("engine") or ""
    caliber = meta.get("caliber") or ""
    is_amv = CALIBER_ENGINE_MARK in engine.lower()
    out: Dict[str, Any] = {
        "ok": True,
        "is_amv": is_amv,
        "caliber": caliber or None,
        "engine": engine or None,
        "latest_date": meta.get("latest_date") or None,
        "message": None,
    }
    if not is_amv:
        template = CALIBER_MSG if engine else CALIBER_MSG_NO_ENGINE
        out["message"] = template.format(caliber=caliber or "未知")
    return out


def _sim_watermark_iso(ctx: Any) -> Optional[str]:
    """回放态下返回严格日频水线 ISO 日期（YYYY-MM-DD）；实盘返回 None。"""
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    sim_ctx = None
    if sim is not None:
        fn = getattr(sim, "current", None) or getattr(sim, "get_sim_context", None)
        if callable(fn):
            try:
                sim_ctx = fn()
            except Exception:  # noqa: BLE001
                sim_ctx = None
    if sim_ctx is None:
        try:
            sim_ctx = _core_get_sim_context()
        except Exception:  # noqa: BLE001
            sim_ctx = None
    in_rep = bool(sim_ctx and getattr(sim_ctx, "mode", None) == "replay")
    if not in_rep:
        try:
            in_rep = bool(_core_is_replay())
        except Exception:  # noqa: BLE001
            in_rep = False
    if not in_rep or sim_ctx is None:
        return None
    w8 = _norm_date8(getattr(sim_ctx, "daily_watermark", None)) or _norm_date8(getattr(sim_ctx, "as_of_date", None))
    if not w8:
        return None
    return f"{w8[:4]}-{w8[4:6]}-{w8[6:8]}"


def build_daily(ctx: Any, days: int) -> Dict[str, Any]:
    """GET /daily：daily_total 的最近 N 日 + MA10（只读，不重算 AMV；回放态按水线严格截断）。"""
    days = max(1, min(2000, int(days or 250)))
    w_iso = _sim_watermark_iso(ctx)
    conn = _db_read(ctx)
    try:
        if w_iso:
            cur = conn.execute(
                "SELECT date, total FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT ?",
                (w_iso, days),
            )
        else:
            cur = conn.execute(
                "SELECT date, total FROM daily_total ORDER BY date DESC LIMIT ?", (days,)
            )
        rows = [dict(zip([d[0] for d in cur.description], row)) for row in cur.fetchall()]
    finally:
        with contextlib.suppress(Exception):
            conn.close()
    rows.reverse()
    if not rows:
        raise HTTPException(status_code=404, detail="daily_total 无数据")
    totals = [float(r["total"]) if r.get("total") is not None else None for r in rows]
    ma10 = []
    for i, value in enumerate(totals):
        window = [x for x in totals[max(0, i - 9):i + 1] if x is not None]
        ma10.append(round(sum(window) / len(window), 2) if window and value is not None else None)
    return {
        "days": len(rows),
        "unit": "元",
        "dates": [r["date"] for r in rows],
        "total": totals,
        "total_yi": [round(v / 1e8, 2) if v is not None else None for v in totals],
        "ma10": ma10,
    }


def _date_of(payload: Dict[str, Any]) -> str | None:
    for key in ("trade_date", "date"):
        value = payload.get(key)
        if value:
            return str(value)
    meta = payload.get("meta")
    if isinstance(meta, dict) and meta.get("trade_date"):
        return str(meta["trade_date"])
    return None


def build_summary(ctx: Any) -> Dict[str, Any]:
    live = _load(ctx, PANEL_LIVE)
    regime = _load(ctx, PANEL_REGIME)
    cap = _load(ctx, PANEL_CAP)

    live_date = _date_of(live)
    # regime 是“上一收盘”口径，盘中 live 的 trade_date 必然比 regime 新一天；
    # 与 regime 对齐应使用 live.state_date，而不是 live.trade_date。
    state_date = str(live.get("state_date") or live_date or "") or None
    regime_date = _date_of(regime)
    cap_date = _date_of(cap)

    all_block = live.get("all") or {}
    coverage = live.get("coverage") or {}
    forecast = live.get("forecast") or {}
    breadth = live.get("breadth") or {}
    last_switch = regime.get("last_switch") or {}

    stale = {
        "live_vs_regime": bool(state_date and regime_date and state_date != regime_date),
        "cap_vs_live": bool(cap_date and live_date and cap_date != live_date),
    }

    return {
        "trade_date": live_date or regime_date,
        "asof": live.get("asof"),
        "phase": live.get("phase"),
        "amv": all_block.get("amv"),
        "amv_pct": all_block.get("amv_pct"),
        "coverage": coverage,
        "forecast": forecast,
        "breadth": breadth,
        "regime": {
            "date": regime_date,
            "state": regime.get("state"),
            "resonance": regime.get("resonance"),
            "ma10": regime.get("ma10"),
            "pct": regime.get("pct"),
            "amv": regime.get("amv"),
            "last_switch": last_switch,
            "generated_at": regime.get("generated_at"),
        },
        "position_cap": {
            "trade_date": cap_date,
            "regime": cap.get("regime"),
            "base_pct": cap.get("base_pct"),
            "final_pct": cap.get("final_pct"),
            "cap_amount": cap.get("cap_amount"),
            "total_asset": cap.get("total_asset"),
            "degraded": cap.get("degraded"),
            "warning": cap.get("warning"),
        },
        "consistency": {
            "live_date": live_date,
            "live_state_date": state_date,
            "regime_date": regime_date,
            "position_cap_date": cap_date,
            "stale": stale,
        },
    }


def _json(ctx: Any, name: str) -> Dict[str, Any]:
    getter = getattr(ctx, "json_read", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.json_read 不可用")
    try:
        data = getter(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="%s 不存在: %s" % (name, exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="%s 读取失败: %s" % (name, exc))
    if not isinstance(data, dict):
        raise HTTPException(status_code=503, detail="%s 顶层不是对象" % name)
    return data


def build_hcl(ctx: Any) -> Dict[str, Any]:
    """GET /hcl ← 旧 8002 `api_hcl`：只读 hcl_calc.py 的落盘结果，不重算、不写任何东西。

    口径唯一源 = `夏天-activity/工具/hcl_calc.py`（行业口径：TQ 二级行业 90 日累计收益
    横截面标准差×4）；本插件只转发。指数口径（`/api/hcl_idx`）需要读 vipdoc 二进制日线，
    不在只读白名单内，未迁移。
    """
    data = dict(_json(ctx, HCL_JSON))
    data["ok"] = True
    # 2026-11-10（主人「一并清理」）：唯一口径源 hcl_calc.py 走通达信客户端本机的 TQ 服务
    #   （127.0.0.1:17709 ·「研究二级行业 128 个」），客户端已退役 → 产物停更在旧交易日。
    #   此处按权威交易日历算期望数据日，显式标 stale：不让旧值冒充当日读数。
    #   不把 stale 当故障：换源 = 口径变更（行业集合与历史序列不可直接比），需主人拍板，
    #   未拍板前只做标注，不改算法、不编造新值。
    try:
        want = str(ctx.trade_clock.expected_data_date8() or "")
        got = str(data.get("date") or "")
        data["stale"] = bool(want and got and got < want)
        if data["stale"]:
            data["stale_expected"] = want
            data["stale_note"] = "数据源已停用（通达信客户端 TQ 接口），读数停在 %s" % got
    except Exception:  # noqa: BLE001 - 日历不可用不影响读数转发
        data["stale"] = None
    return data


def build_breadth(ctx: Any) -> Dict[str, Any]:
    """GET /breadth ← 全 A 广度（AMV≥MA10 占比）+ 分层广度序列。

    数据源 = `amv_breadth_latest.json`（生产链 16:10 落盘），只读不重算。
    """
    return _load(ctx, PANEL_BREADTH)


_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")


def _norm_date8(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    m = _DATE8_RE.match(str(value).strip())
    if not m:
        return None
    d8 = "".join(m.groups())
    try:
        _dt.datetime.strptime(d8, "%Y%m%d")
    except ValueError:
        return None
    return d8


def _live_indices_opt(ctx: Any) -> Dict[str, Dict[str, Any]]:
    try:
        q = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        q = None
    fn = getattr(q, "live_indices", None) if q is not None else None
    if not callable(fn):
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
    """GET /all_a ← 全 A 指数快照（`all_a_latest.json`，盘中/盘后过渡期叠加 880008.SH 实时行情）。

    字段：close/prev_close/pct/high/low/up_count/down_count/spark/ma5/ma10/dist5_pct。
    当已固化或 `ctx.quotes.live_indices` 不可用/无当日读数时，原样透传落盘快照。
    """
    doc = _load(ctx, PANEL_ALL_A)
    if not isinstance(doc, dict):
        return doc
    doc_date = doc.get("date")
    use_live, phase = should_overlay(ctx, doc_date)
    if not use_live:
        return doc
    idx_map = _live_indices_opt(ctx)
    if not idx_map:
        return doc
    q = lookup_quote(idx_map, "880008.SH")
    if not isinstance(q, dict):
        return doc

    price = as_float(q.get("price"))
    if price is None:
        price = as_float(q.get("last"))
    if price is None or price <= 0:
        return doc

    snap_d8 = _norm_date8(q.get("trade_date")) or _norm_date8(q.get("asof"))
    doc_d8 = _norm_date8(doc_date)
    if not snap_d8:
        return doc
    if doc_d8 and snap_d8 <= doc_d8:
        return doc
    tc = getattr(ctx, "trade_clock", None)
    status_fn = getattr(tc, "status", None) if tc is not None else None
    if callable(status_fn):
        try:
            tc_today = _norm_date8((status_fn() or {}).get("today"))
            if tc_today and snap_d8 != tc_today:
                return doc
        except Exception:  # noqa: BLE001
            pass

    out = dict(doc)
    out["close"] = round(price, 2)
    pct = as_float(q.get("pct"))
    if pct is None:
        pct = as_float(q.get("change_pct"))
    if pct is not None:
        out["pct"] = round(pct, 2)
    for dst_k, src_k in (("prev_close", "pre_close"), ("open", "open"), ("high", "high"), ("low", "low")):
        v = as_float(q.get(src_k))
        if v is not None and v > 0:
            out[dst_k] = round(v, 2)
    out["date"] = snap_d8
    out["live_phase"] = phase
    if q.get("asof"):
        out["live_asof"] = q.get("asof")

    for ma_k, dist_k in (("ma5", "dist5_pct"), ("ma10", "dist10_pct"), ("ma20", "dist20_pct")):
        ma_v = as_float(out.get(ma_k))
        if ma_v is not None and ma_v > 0:
            out[dist_k] = round((price / ma_v - 1.0) * 100.0, 2)

    b8805 = lookup_quote(idx_map, "880005.SH")
    if isinstance(b8805, dict):
        up_v = as_float(b8805.get("last"))
        if up_v is None:
            up_v = as_float(b8805.get("price"))
        dn_v = as_float(b8805.get("open"))
        if up_v is not None and up_v >= 0:
            out["up_count"] = int(round(up_v))
        if dn_v is not None and dn_v >= 0:
            out["down_count"] = int(round(dn_v))
    return out


def build_amv_research(ctx: Any, level: Any = "L2", code: Any = "", days: Any = 30,
                       live: Any = 0, scope: Any = "board") -> Dict[str, Any]:
    """AMV 板块与个股研究接口（委托 research.py）。"""
    return _research.build_amv_research(
        ctx, level=level, code=code, days=days, live=live, scope=scope, owner=_owner(),
    )


def register(ctx: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/caliber.json")
    def caliber_json() -> JSONResponse:
        """板块份额口径状态（只读）。永远 200：`ok=false` 表示读不到，不是请求失败。

        前端按 `is_amv` 决定要不要挂提示条；`message` 是可直接显示的中文一句话。
        """
        return JSONResponse(build_caliber(ctx), headers={"Cache-Control": "no-store"})

    @router.get("/summary")
    def summary() -> Dict[str, Any]:
        return build_summary(ctx)

    @router.get("/live")
    def live() -> Dict[str, Any]:
        return _load(ctx, PANEL_LIVE)

    @router.get("/regime")
    def regime() -> Dict[str, Any]:
        return _load(ctx, PANEL_REGIME)

    @router.get("/position_cap")
    def position_cap() -> Dict[str, Any]:
        return _load(ctx, PANEL_CAP)

    @router.get("/indices")
    def indices() -> Dict[str, Any]:
        data = _load(ctx, PANEL_LIVE)
        return {"trade_date": _date_of(data), "indices": data.get("indices") or []}

    @router.get("/sectors")
    def sectors() -> Dict[str, Any]:
        data = _load(ctx, PANEL_LIVE)
        return {"trade_date": _date_of(data), "sectors": data.get("sectors") or {}}

    @router.get("/daily")
    def daily(days: int = Query(default=250)) -> Dict[str, Any]:
        return build_daily(ctx, days)

    @router.get("/history")
    def history(code: str = Query(default="ALL"), days: int = Query(default=60)) -> Dict[str, Any]:
        if code.upper() != "ALL":
            raise HTTPException(status_code=400, detail="v0.1 仅支持 code=ALL（daily_total）")
        data = build_daily(ctx, days)
        return {"code": "ALL", **data}

    @router.get("/hcl")
    def hcl() -> Dict[str, Any]:
        return build_hcl(ctx)

    @router.get("/breadth")
    def breadth() -> Dict[str, Any]:
        return build_breadth(ctx)

    @router.get("/all_a")
    def all_a() -> Dict[str, Any]:
        return build_all_a(ctx)

    @router.get("/research")
    def research(level: str = Query(default="L2"), code: str = Query(default=""),
                 days: int = Query(default=30), live: int = Query(default=0),
                 scope: str = Query(default="board")) -> Dict[str, Any]:
        return build_amv_research(
            ctx, level=level, code=code, days=days, live=live, scope=scope,
        )

    return router
