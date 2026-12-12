# -*- coding: utf-8 -*-
"""K 线 F10 基本面 B2 段（估值/市值/北向/预测/增减持/两融/业绩/股东户数）解析与按日缓存。

批 3b 从 `app/core/quotes.py` 下沉至 `kline` 插件：
- 上游传输（`F10Client` 选优、代理旁路、连接复用与重试）留在 `ctx.quotes.f10_call` / `f10_no_proxy`；
- 9 段业务解析、预算/熔断、内存与交易日落盘缓存归属本域（落盘走 `ctx.cache_read` / `ctx.cache_write`）。
"""
from __future__ import annotations

import contextlib
import math
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Any, Optional

from app.core.contract import is_replay as _is_replay

F10_BUDGET = 12.0
F10_TTL = 86400.0
F10_FAIL_STREAK = 2
F10_SKIP_TTL = 120.0


class _Cache:
    """进程内短 TTL LRU 缓存。"""

    def __init__(self, keep: int = 64) -> None:
        self.keep = keep
        self._data: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Any, ttl: float) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return None
            ts, val = hit
            if now - ts > ttl:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return val

    def put(self, key: Any, val: Any) -> None:
        with self._lock:
            self._data[key] = (time.monotonic(), val)
            self._data.move_to_end(key)
            while len(self._data) > self.keep:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


_f10_cache = _Cache(keep=64)
_F10_STATE_LOCK = threading.Lock()
_f10_state: dict[str, Any] = {"fail_streak": 0, "skip_until": 0.0}


def reset() -> None:
    """清 B2 内存缓存与熔断计数（测试隔离用）。"""
    _f10_cache.clear()
    with _F10_STATE_LOCK:
        _f10_state["fail_streak"] = 0
        _f10_state["skip_until"] = 0.0


def _today_str(ctx: Any = None) -> str:
    """缓存归属交易日：优先 trade_clock.expected_data_date8()，缺省退回自然日（凌晨 8 点前算前一天）。"""
    tc = getattr(ctx, "trade_clock", None) if ctx is not None else None
    fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
    if callable(fn):
        try:
            v = str(fn() or "").replace("-", "")[:8]
            if len(v) == 8 and v.isdigit():
                return v
        except Exception:  # noqa: BLE001
            pass
    now = datetime.now()
    if now.hour < 8:
        now = now - timedelta(days=1)
    return now.strftime("%Y%m%d")


def _b2_cache_name(glb: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(glb or "").strip()) or "_"
    return f"f10_b2_{safe}"[:64]


def clear_b2_cache(ctx: Any, glb: str) -> None:
    """使单个代码的 B2 落盘缓存失效（通过覆盖空交易日实现，零直接删文件动作）。"""
    writer = getattr(ctx, "cache_write", None)
    if not callable(writer):
        return
    try:
        writer(_b2_cache_name(glb), {"glb": glb, "trade_date": "", "saved_at": "", "payload": {}})
    except Exception:  # noqa: BLE001
        pass


def _f10_b2_load(ctx: Any, glb: str) -> Optional[dict]:
    """读 B2 落盘缓存；仅同一交易日有效，损坏/缺日 → None。"""
    reader = getattr(ctx, "cache_read", None)
    if not callable(reader):
        return None
    try:
        doc = reader(_b2_cache_name(glb))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != _today_str(ctx):
        return None
    payload = doc.get("payload")
    if not isinstance(payload, dict):
        return None
    if not payload.get("fetched_at"):
        payload = dict(payload)
        payload["fetched_at"] = doc.get("saved_at")
    return payload


def _f10_b2_save(ctx: Any, glb: str, payload: dict) -> None:
    writer = getattr(ctx, "cache_write", None)
    if not callable(writer):
        return
    try:
        doc = {
            "glb": glb,
            "trade_date": _today_str(ctx),
            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "payload": payload,
        }
        writer(_b2_cache_name(glb), doc)
    except Exception:  # noqa: BLE001
        pass


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _f10_float(v: Any) -> float | None:
    """F10 数值（字符串/数字）→ float；空/非法 → None（不补 0）。"""
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if _finite(f) else None


def _f10_date(v: Any) -> str | None:
    """'20261019' / '2026-10-19' / date 对象 → 'YYYY-MM-DD'；空/非法 → None。"""
    if v is None or v == "":
        return None
    s = str(v)[:10]
    d = "".join(ch for ch in s if ch.isdigit())
    if len(d) >= 8:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return s or None


def _f10_year(v: Any) -> int | None:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return int(d[:4]) if len(d) >= 4 else None


def _f10_rows(resp: Any) -> list[dict[str, Any]]:
    return list(getattr(resp, "rows", None) or ())


def _f10_tables(resp: Any) -> list[Any]:
    return list(getattr(resp, "result_sets", None) or ())


def _f10_parse_valuation(resp: Any) -> dict[str, Any]:
    """估值 200191 → 6 字段；数据在 `result_sets[1]`。"""
    out: dict[str, Any] = {
        "pe_ttm": None, "pe_pct": None, "pb_mrq": None,
        "pb_pct": None, "total_mcap": None, "float_mcap": None,
    }
    tables = _f10_tables(resp)
    if len(tables) < 2 or not getattr(tables[1], "rows", None):
        return out
    row = tables[1].rows[0]
    out["pe_ttm"] = _f10_float(row.get("PETTM"))
    out["pe_pct"] = _f10_float(row.get("PEBFW"))
    out["pb_mrq"] = _f10_float(row.get("PBMRQ"))
    out["pb_pct"] = _f10_float(row.get("PBBFW"))
    out["float_mcap"] = _f10_float(row.get("AVGMVM"))
    out["total_mcap"] = _f10_float(row.get("ALIQMV"))
    return out


def _f10_parse_plans(resp: Any, keep: int = 2) -> list[dict[str, Any]]:
    """增减持计划；新→旧取 keep 条。"""
    out: list[dict[str, Any]] = []
    for row in _f10_rows(resp):
        d = _f10_date(row.get("N001"))
        if not d:
            continue
        out.append({
            "date": d,
            "dir": str(row.get("N002") or "") or None,
            "who": str(row.get("N003") or "") or None,
            "role": str(row.get("N004") or "") or None,
            "status": str(row.get("N011") or "") or None,
        })
    out.sort(key=lambda x: x["date"], reverse=True)
    return out[:keep]


def _f10_parse_north(resp: Any) -> dict[str, Any] | None:
    """北向季度持股；0 行 → None。"""
    rows = _f10_rows(resp)
    if not rows:
        return None
    r0 = rows[0]
    return {
        "date": _f10_date(r0.get("N001")),
        "ratio": _f10_float(r0.get("N002")),
        "chg_pct": _f10_float(r0.get("N005")),
    }


def _f10_parse_forecast(resp: Any) -> dict[str, Any] | None:
    """盈利预测：result_sets[1] 未来三年 EPS，result_sets[4] 机构数 t023。"""
    tables = _f10_tables(resp)
    eps = None
    org = None
    year = None
    if len(tables) > 1 and tables[1].rows:
        row = tables[1].rows[0]
        for col in ("T036", "T037", "T038"):
            v = _f10_float(row.get(col))
            if v is not None:
                eps = v
                break
    if len(tables) > 4 and tables[4].rows:
        org = _f10_float(tables[4].rows[0].get("t023"))
        year = _f10_year(tables[4].rows[0].get("rq"))
    if eps is None and org is None:
        return None
    return {"year": year, "eps": eps, "org_count": int(org) if org is not None else None}


def _f10_parse_sector(resp: Any) -> str | None:
    """行业：stock_score N012（无该列 → None）。"""
    rows = _f10_rows(resp)
    if rows and rows[0].get("N012"):
        return str(rows[0]["N012"])
    return None


def _f10_parse_rzrq(resp: Any, keep: int = 8) -> list[dict[str, Any]]:
    """融资融券（stock_score section='rzrq'，新→旧）。"""
    out: list[dict[str, Any]] = []
    for row in _f10_rows(resp)[:keep]:
        d8 = "".join(ch for ch in str(row.get("N001") or "") if ch.isdigit())[:8]
        if len(d8) != 8:
            continue
        out.append({
            "date": f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}",
            "rz_net_buy": _f10_float(row.get("N002")),
            "rz_balance": _f10_float(row.get("N003")),
            "rz_vol": _f10_float(row.get("N004")),
            "rq_balance": _f10_float(row.get("N005")),
        })
    return out


def _f10_parse_perf(resp: Any) -> dict[str, Any] | None:
    """业绩历史（profit_forecast 5 表）：t2 历史实际 + t1 未来预测 + t0 起始年，单位亿元。"""
    tables = _f10_tables(resp)
    out: dict[str, list[Any]] = {"years": [], "revenue": [], "net": [], "yoy_rev": [], "yoy_net": []}
    hist: list[dict[str, Any]] = []
    if len(tables) > 2:
        for row in tables[2].rows:
            y = _f10_year(row.get("T002"))
            if y is None:
                continue
            rev = _f10_float(row.get("T012"))
            if rev is None:
                rev = _f10_float(row.get("T003"))
            hist.append({"year": y, "revenue": rev, "net": _f10_float(row.get("T018"))})
    hist.sort(key=lambda x: x["year"])
    for h in hist:
        out["years"].append(h["year"])
        out["revenue"].append(round(h["revenue"] / 1e4, 4) if h["revenue"] is not None else None)
        out["net"].append(round(h["net"] / 1e4, 4) if h["net"] is not None else None)
    if len(tables) > 1 and tables[0].rows and tables[1].rows:
        base_year = _f10_year(tables[0].rows[0].get("nyear"))
        row = tables[1].rows[0]
        if base_year is not None:
            for off, (rev_k, net_k) in enumerate((("T021", "T033"), ("T022", "T034"), ("T023", "T035"))):
                y = base_year + off
                if y in out["years"]:
                    continue
                rev = _f10_float(row.get(rev_k))
                net = _f10_float(row.get(net_k))
                out["years"].append(y)
                out["revenue"].append(round(rev / 1e4, 4) if rev is not None else None)
                out["net"].append(round(net / 1e4, 4) if net is not None else None)
    order = sorted(range(len(out["years"])), key=lambda i: out["years"][i])
    for k in ("years", "revenue", "net"):
        out[k] = [out[k][i] for i in order]
    yoy_r: list[Any] = []
    yoy_n: list[Any] = []
    for i in range(len(out["years"])):
        prev_r = out["revenue"][i - 1] if i > 0 else None
        cur_r = out["revenue"][i]
        if i == 0 or prev_r in (None, 0) or cur_r is None:
            yoy_r.append(None)
        else:
            yoy_r.append(round((cur_r - prev_r) / abs(prev_r) * 100, 2))
        prev_n = out["net"][i - 1] if i > 0 else None
        cur_n = out["net"][i]
        if i == 0 or prev_n in (None, 0) or cur_n is None:
            yoy_n.append(None)
        else:
            yoy_n.append(round((cur_n - prev_n) / abs(prev_n) * 100, 2))
    out["yoy_rev"], out["yoy_net"] = yoy_r, yoy_n
    if not any(v is not None for v in out["net"] + out["revenue"]):
        return None
    return out


def _f10_parse_perf_q(resp: Any, keep: int = 12, agg_keep: int = 24) -> dict[str, Any] | None:
    """季度单季业绩（`CWServ.tdxf10_gg_cwfx`）。"""
    tables = _f10_tables(resp)
    if not tables or not getattr(tables[0], "rows", None):
        return None
    out: list[dict[str, Any]] = []
    for row in tables[0].rows:
        rq = _f10_date(row.get("T002"))
        if not rq:
            continue
        d = "".join(ch for ch in rq if ch.isdigit())
        if len(d) != 8:
            continue
        year, month = int(d[:4]), int(d[4:6])
        net = _f10_float(row.get("jyr"))
        out.append({
            "rq": rq, "year": year, "q": (month + 2) // 3,
            "net": round(net / 1e8, 4) if net is not None else None,
            "yoy_net": _f10_float(row.get("jlrtbzzl")),
            "rev_yoy": _f10_float(row.get("yysrtb")),
            "eps": _f10_float(row.get("mgsy")),
            "gross": _f10_float(row.get("xsmll")),
        })
    if not out:
        return None
    out.sort(key=lambda x: x["rq"], reverse=True)
    years: dict[str, dict[str, Any]] = {}
    for item in out[:agg_keep]:
        if item["net"] is None:
            continue
        slot = years.get(str(item["year"]))
        if slot is None:
            years[str(item["year"])] = {"sum": round(float(item["net"]), 2), "count": 1}
        else:
            slot["sum"] = round(slot["sum"] + float(item["net"]), 2)
            slot["count"] += 1
    out = out[:keep]
    if not any(x["net"] is not None for x in out):
        return None
    return {"periods": out, "count": len(out), "years": years}


def _f10_parse_gdhs(resp: Any, keep: int = 12) -> dict[str, Any] | None:
    """股东户数历史（`CWServ.tdxf10_gg_gdyj`）。"""
    out: list[dict[str, Any]] = []
    for row in _f10_rows(resp):
        rq = _f10_date(row.get("T002"))
        if not rq or len("".join(ch for ch in rq if ch.isdigit())) != 8:
            continue
        holders = _f10_float(row.get("T003"))
        if holders is None or holders <= 0:
            continue
        out.append({
            "rq": rq, "holders": int(round(holders)),
            "avg_hold": _f10_float(row.get("T004")),
            "chg_pct": _f10_float(row.get("T005")),
            "avg_chg_pct": _f10_float(row.get("T006")),
            "close": _f10_float(row.get("T007")),
        })
    if not out:
        return None
    out.sort(key=lambda x: x["rq"], reverse=True)
    return {"periods": out[:keep], "count": len(out[:keep])}


def _quote_transport(ctx: Any) -> tuple[Any, Any]:
    q = getattr(ctx, "quotes", None)
    if q is None:
        return None, None
    no_proxy = getattr(q, "f10_no_proxy", None) or getattr(q, "_f10_no_proxy", None)
    call_fn = getattr(q, "f10_call", None) or getattr(q, "_f10_call", None)
    return no_proxy, call_fn


def _step_valuation(ctx: Any, key: str) -> dict[str, Any]:
    """只跑 valuation 一步（不写缓存、不动熔断计数）。"""
    no_proxy, call_fn = _quote_transport(ctx)
    if not callable(call_fn):
        return {}
    cm = no_proxy() if callable(no_proxy) else contextlib.nullcontext()
    out: dict[str, Any] = {}
    with cm:
        try:
            val = _f10_parse_valuation(call_fn("valuation", key, req_id="200191"))
            if val and any(v is not None for v in val.values()):
                out = val
        except Exception:  # noqa: BLE001 - 轻量口失败当无值，不抛
            out = {}
    return out


def f10_valuation_only(ctx: Any, glb: str) -> dict[str, Any]:
    """轻量 F10：只拉 valuation（PE/PB/市值），其余段不碰。"""
    key = str(glb or "")
    if not key:
        return {}
    sim = getattr(ctx, "sim", None)
    in_replay = bool(sim.is_replay()) if (sim is not None and callable(getattr(sim, "is_replay", None))) else bool(_is_replay())
    if in_replay:
        return {"val": {}, "fetched_at": None, "sim_sealed": True}
    disk = _f10_b2_load(ctx, key)
    if disk is not None:
        return {"val": disk.get("val") or {}, "fetched_at": disk.get("fetched_at")}
    val = _step_valuation(ctx, key)
    return {"val": val or {}, "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


def f10_brief(ctx: Any, glb: str, force: bool = False) -> dict[str, Any]:
    """F10 B2 段（HTTP 批）一次取全，逐项独立降级。"""
    key = str(glb or "")
    empty = {
        "val": {}, "plans": [], "north": None, "forecast": None, "sector": None,
        "perf": None, "rzrq": [], "perf_q": None, "gdhs": None,
        "source": "eltdx:f10(200191)", "errors": [], "fetched_at": None,
    }
    if not key:
        empty["errors"] = ["bad_code"]
        return empty
    sim = getattr(ctx, "sim", None)
    in_replay = bool(sim.is_replay()) if (sim is not None and callable(getattr(sim, "is_replay", None))) else bool(_is_replay())
    if in_replay:
        empty["errors"] = ["sim_sealed"]
        return empty

    hit = None if force else _f10_cache.get(key, F10_TTL)
    if hit is not None:
        return dict(hit)

    disk = None if force else _f10_b2_load(ctx, key)
    if disk is not None:
        out_d = dict(empty)
        out_d.update(disk)
        out_d["errors"] = list(disk.get("errors") or [])
        out_d["fetched_at"] = disk.get("fetched_at")
        _f10_cache.put(key, dict(out_d))
        return out_d

    with _F10_STATE_LOCK:
        skip_until = float(_f10_state.get("skip_until") or 0.0)
    if time.monotonic() < skip_until:
        out = dict(empty)
        out["errors"] = ["circuit_open"]
        return out

    no_proxy, call_fn = _quote_transport(ctx)
    if not callable(call_fn):
        out = dict(empty)
        out["errors"] = ["F10Client_unavailable"]
        out["fetched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return out

    code6 = key[-6:] if key[:2] in ("sh", "sz", "bj") else key[:6]
    out = dict(empty)
    errors: list[str] = []
    deadline = time.monotonic() + F10_BUDGET

    def _step(name: str, fn: Any) -> Any:
        if time.monotonic() > deadline:
            if "budget_exhausted" not in errors:
                errors.append("budget_exhausted")
            return None
        try:
            return fn()
        except Exception:  # noqa: BLE001 - 单项失败不影响其它项
            errors.append(name)
            return None

    cm = no_proxy() if callable(no_proxy) else contextlib.nullcontext()
    with cm:
        val = _step("valuation", lambda: _f10_parse_valuation(call_fn("valuation", key, req_id="200191")))
        if val and any(v is not None for v in val.values()):
            out["val"] = val
        plans = _step("plans", lambda: _f10_parse_plans(call_fn("shareholder_change_plans", key)))
        if plans:
            out["plans"] = plans
        north = _step("north", lambda: _f10_parse_north(call_fn("northbound_holding", key, section="bszj")))
        if north:
            out["north"] = north
        fc = _step("forecast", lambda: call_fn("profit_forecast", key))
        if fc is not None:
            out["forecast"] = _f10_parse_forecast(fc)
            out["perf"] = _step("perf", lambda: _f10_parse_perf(fc))
        rzrq = _step("rzrq", lambda: _f10_parse_rzrq(call_fn("stock_score", key, section="rzrq")))
        if rzrq:
            out["rzrq"] = rzrq
        out["perf_q"] = _step("perf_q", lambda: _f10_parse_perf_q(
            call_fn("call", "CWServ.tdxf10_gg_cwfx", params=[code6, "zyzb", ""])
        ))
        out["gdhs"] = _step("gdhs", lambda: _f10_parse_gdhs(
            call_fn("call", "CWServ.tdxf10_gg_gdyj", params=[code6, "gdrs", "", "", "1", "1", "40"])
        ))
        out["sector"] = _step("sector", lambda: _f10_parse_sector(call_fn("stock_score", key)))

    out["errors"] = errors
    out["fetched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    got_any = bool(
        out["val"] or out["plans"] or out["north"] or out["forecast"]
        or out["sector"] or out["perf"] or out["rzrq"] or out["perf_q"] or out["gdhs"]
    )
    if got_any:
        with _F10_STATE_LOCK:
            _f10_state["fail_streak"] = 0
        _f10_cache.put(key, dict(out))
        _f10_b2_save(ctx, key, dict(out))
    else:
        with _F10_STATE_LOCK:
            _f10_state["fail_streak"] = int(_f10_state.get("fail_streak") or 0) + 1
            if _f10_state["fail_streak"] >= F10_FAIL_STREAK:
                _f10_state["skip_until"] = time.monotonic() + F10_SKIP_TTL
    return out
