#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""8810 批 0 冻结基线结构比对器（OpenAPI 路由 + 顶层字段硬校验，只发 GET）。"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools._common import ROOT, now_str, utf8_stdout, write_json_atomic  # noqa: E402

try:
    import requests  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover
    requests = None  # type: ignore[assignment]

_OUT_ROOT = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (ROOT.parents[1] / "data" / "panel_v2")
)
OUT_DIR = _OUT_ROOT / "shadow"
DEFAULT_ROUTES_BASELINE = ROOT / "docs" / "baseline" / "routes_openapi_20261202.json"
DEFAULT_SHAPES_BASELINE = ROOT / "docs" / "baseline" / "shapes_20261202.json"

def _prefixed(prefix: str, items: dict[str, str] | tuple[str, ...], reason: str = "") -> dict[str, str]:
    if isinstance(items, dict):
        return {prefix + k: v for k, v in items.items()}
    return {prefix + k: reason for k in items}


DECLARED_NEW_ROUTES: dict[str, str] = {
    "/api/live_quotes/status": "统一实时行情中枢只读诊断状态（core，2026-12-10）",
    "/api/news/schedule": "快讯后台分时段自动抓取策略查询与配置（core，2026-12-15）",
    "/api/p/news/latest": "快讯增量轮询与全站实时横幅只读端点（news，2026-12-15）",
    "/api/review_ledger.json": "日复盘 30 日判断台账兑现摘要（review，2026-12-14）",
    "/api/health/factor": "因子健康汇总（kline，2026-12-07）",
    "/api/ops/topology": "后台动态运维拓扑聚合与因果故障传播（ops，2026-12-10）",
    "/api/ops/pulse": "后台 5 秒轻量真实心跳脉动（ops，2026-12-10）",
    "/api/ops/log": "后台白名单脱敏只读日志读取（ops，2026-12-10）",
    **_prefixed("/api/ops/tasks", ("", "/{job_id}/log", "/{job_id}/pause", "/{job_id}/run"), "Phase 1 影子期运维任务中心查询/日志/暂停/单跑接口（ops，2026-12-21）"),
    "/api/p/amv/research": "AMV 板块与个股研究（迁入 amv 插件）",
    "/api/p/thermometer/breadth_880": "880005/880006 涨跌家数（迁入 thermometer 插件）",
    "/api/p/dashboard/dashboard": "仪表盘状态快照（迁入 dashboard 插件）",
    "/api/p/dashboard/gates": "三道门风控汇总（迁入 dashboard 插件）",
    "/api/p/valuation/data": "估值雷达结构化快照只读接口（valuation，2026-12-14）",
    "/api/selection_slots": "选股公式插槽清单查询与自定义保存（selection，2026-12-15）",
    "/api/selection_slots/delete": "删除自定义选股公式插槽（selection，2026-12-15）",
    **_prefixed("/api/p/score/", ("hints_map", "left_div", "sector_map", "strategy_map"), "六维打分映射/背离只读接口（score，2026-12-08）"),
    **_prefixed("/api/p/sector/", ("card", "spark", "intraday", "track", "track_backfill_status", "mainline", "mainline_v3"), "板块迷你卡/轨迹/0AMV 主线只读接口（sector）"),
    **_prefixed("/api/themes", ("", "/import", "/{pack_id}"), "开源主题包发现/导入/移除接口（core，2026-12-11）"),
    **_prefixed("/api/ai/", ("hosts", "hosts/select", "runs", "runs/{run_id}", "runs/{run_id}/commit", "runs/{run_id}/cancel", "review/prompt", "ask/prompts", "ask/prompt"), "无 API 宿主桥接/工单/复盘提示词/随手问只读快照接口（core，2026-12-26）"),
    **_prefixed("/api/real_ledger", ("", "/parse", "/import", "/delete", "/batch_watchlist"), "只读真实账本查询/解析/导入/同步接口（core，2026-12-14）"),
    **_prefixed("/api/p/kline/", ("sparks", "dna/{ts_code}", "tianyan/{ts_code}"), "K 线迷你线/Stock-DNA/主力持仓接口（kline）"),
    **_prefixed("/api/p/watchlist/", ("enriched", "state", "search", "add", "remove", "move", "reorder", "group/add", "group/rename", "group/remove", "group/reorder"), "自选池列表/检索/增删移排接口（watchlist）"),
    **_prefixed("/api/p/intraday/", ("global-indices", "penetration", "penetration-intraday"), "外盘分时与多指数龙队穿透率只读接口（intraday）"),
    **_prefixed("/api/p/perfect_chart/", ("meta", "rows", "map", "badges", "detail"), "纯量价完美图产物与孪生详情只读接口（perfect_chart，2026-12-15）"),
    **_prefixed(
        "/api/p/sim/",
        (
            "bootstrap", "universes", "universe/{uid}", "universe/{uid}/reset", "universe/{uid}/delete",
            "universe/{uid}/order/preview", "universe/{uid}/order", "universe/{uid}/order/{order_id}/cancel",
            "universe/{uid}/cond_order", "universe/{uid}/cond_order/{cond_id}/cancel", "universe/{uid}/pass",
            "live/import_legacy", "dojo/scenarios", "dojo/start", "dojo/{uid}", "dojo/{uid}/kline",
            "dojo/{uid}/intraday", "dojo/{uid}/checkpoint", "dojo/{uid}/restore", "dojo/{uid}/cond_order",
            "dojo/{uid}/cond_order/{cond_id}/cancel", "dojo/{uid}/step", "dojo/{uid}/order", "dojo/{uid}/reveal",
            "replay/windows", "replay/active", "replay/start", "replay/step", "replay/jump_anomaly",
            "replay/flush", "replay/reveal", "replay/next_day", "replay/stop", "replay/premarket_note",
            "replay/watchlist", "analytics/overview", "mistakes",
        ),
        "模拟道场三态插件（sim，2026-12-13）",
    ),
    **_prefixed(
        "/api/p/agent_arena/",
        ("state", "enabled", "seats", "seats/{agent_id}/profile", "seats/{agent_id}/desktop", "seats/{agent_id}/token", "seats/{agent_id}/pause", "seats/{agent_id}/delete", "seats/{agent_id}/resume_prompt", "seats/{agent_id}/wake_inbox/{item_id}/ack", "seats/{agent_id}/homework", "seats/{agent_id}/coach", "seats/{agent_id}/lifeline", "seats/{agent_id}/campaigns", "seats/{agent_id}/campaign_prompt", "seats/{agent_id}/campaigns/{replay_uid}/archive", "seats/{agent_id}/campaigns/{replay_uid}/detail", "seats/{agent_id}/performance", "seats/{agent_id}/discipline", "seats/{agent_id}/evolution", "seats/{agent_id}/spectate/poll", "seats/{agent_id}/spectate/control", "derby", "derby/campaign_prompts", "kline_marks", "companion/state", "seats/{agent_id}/companion/ask", "skin_packs", "skin_packs/upload", "skin_packs/uninstall", "skin_packs/{pack_id}/{skin_id}/{pose}", "invites", "invites/{invite_id}", "invites/{invite_id}/cancel", "invites/{invite_id}/refresh", "invites/{invite_id}/skin"),
        "Agent Arena 单宠观战插件（agent_arena，2026-12-17）",
    ),
    **_prefixed("/api/p/ths_sync/", ("status", "auth/browser", "auth/login", "auth/logout", "config", "sync", "confirm", "local_push"), "同花顺双向同步独立扩展插件（ths_sync，2026-12-16）"),
}

DECLARED_RETIRED_ROUTES: dict[str, str] = {
    **_prefixed("/api/p/state_tree/", ("days", "intraday", "tree"), "第三阶段清理：state_tree 插件整插件退役"),
    **_prefixed("/api/sector_", ("card.json", "spark.json", "intraday.json", "track.json", "track_backfill_status"), "第三阶段清理：迁入 /api/p/sector/*"),
    **_prefixed("/api/watchlist/", ("groups", "state", "move", "reorder", "group/add", "group/rename", "group/remove", "group/reorder"), "第三阶段清理：迁入 /api/p/watchlist/*"),
    **_prefixed(
        "/api/",
        (
            "review_chart.json", "alert_todo.json", "alert_plan.json", "push_types.json", "alerts",
            "stock_amv/{ts_code}", "amv_live.json", "amv_regime_latest.json", "position_cap_latest.json",
            "amv_research.json", "amv_research", "breadth_880.json", "temperature_latest.json",
            "dashboard.json", "battle_plan.json", "shell/version", "positions.json", "gates",
            "status", "real_positions", "search/all", "sector/health", "sector_amv/{code}",
            "sector_kline/{code}", "kline_sparks",
        ),
        "第三阶段清理：旧兼容 root_routes 退役或迁入插件路由",
    ),
}

OLD_8800 = os.environ.get("PANEL_SHADOW_OLD_8800", "http://127.0.0.1:8800")
OLD_8002 = os.environ.get("PANEL_SHADOW_OLD_8002", "http://127.0.0.1:8002")
NEW_8810 = os.environ.get("PANEL_SHADOW_NEW_8810", "http://127.0.0.1:8810")

TOL = 1e-6
MAX_SAMPLES = 20
TIMEOUT = 30
RETRIES = 2
MIN_INTERVAL = 30
KLINE_FIELDS = [("o", "open"), ("h", "high"), ("l", "low"), ("c", "close"), ("v", "volume"), ("amount", "amount")]
KLINE_UNCOVERED_BAR_COLS = ["amv", "amvMa", "amvWhite", "chg", "amp", "turnover"]
SHAPE_ALLOWED_MISSING: dict[str, tuple[str, ...]] = {"/api/selection_live": (r"^error$",)}


@dataclass
class Case:
    domain: str
    name: str
    old_base: str
    old_path: str
    new_path: str
    old_params: dict[str, Any] | None = None
    new_params: dict[str, Any] | None = None
    comparator: str = "exact"
    version_fields: tuple[str, ...] = ()
    price_tol: float = 0.0101
    known_old_defect_patterns: tuple[str, ...] = ()
    known_old_defect_codes: tuple[str, ...] = ()
    known_old_defect_requires: tuple[str, ...] = ()
    tie_aware_rank: bool = False
    allowed_missing_old_keys: tuple[str, ...] = ()
    lag_explainable: tuple[str, ...] = ()
    old_null_ok: tuple[str, ...] = ()
    live_fields: tuple[str, ...] = ()
    live_tol_pct: float = 0.5


CASES: list[Case] = []


def _brief(v: Any, limit: int = 160) -> Any:
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if isinstance(v, list):
        if len(v) <= 3 and all(isinstance(x, (str, int, float, bool)) or x is None for x in v):
            return v
        return f"<list[{len(v)}]>"
    if isinstance(v, dict):
        return f"<dict[{len(v)}]>"
    return repr(v)[:limit]


def _f32(x: float) -> float:
    try:
        return struct.unpack("f", struct.pack("f", float(x)))[0]
    except (OverflowError, struct.error):
        return float(x)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _drop_tie_permutations(diffs: list[dict[str, Any]], old: dict, new: dict) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def _rank_map(payload: dict) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        for r in (payload.get("rows") or []) if isinstance(payload.get("rows"), list) else []:
            if isinstance(r, dict) and isinstance(r.get("trail"), list):
                for item in r["trail"]:
                    if isinstance(item, (list, tuple)) and len(item) >= 2 and item[0] is not None and isinstance(item[1], int):
                        out.setdefault(str(item[0]), []).append(item[1])
        return out

    o, n = _rank_map(old), _rank_map(new)
    if not o or not n or any(sorted(o.get(d) or []) != sorted(n.get(d) or []) for d in set(o) | set(n)):
        return diffs, []
    keep, skipped = [], []
    for d in diffs:
        (skipped if re.search(r"\.(sec_rank|trail)$", str(d.get("path") or "")) else keep).append(d)
    return keep, skipped


def _row_codes(payload: Any) -> dict[int, str]:
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        return {}
    return {
        i: str(code)
        for i, r in enumerate(payload["rows"])
        if isinstance(r, dict) and (code := r.get("code") or r.get("stock_code"))
    }


def _num_equal(old: Any, new: Any) -> tuple[bool, bool]:
    if abs(float(old) - float(new)) <= TOL:
        return True, False
    if _is_num(old) and _is_num(new) and (_f32(new) == float(old) or _f32(old) == float(new)):
        return False, True
    return False, False


def _empty_cmp(**extra: Any) -> dict[str, Any]:
    return {
        "diffs": [], "version_drift": [], "ignored_old_keys": [],
        "extra_new_keys": [], "uncovered_old_fields": [], "precision_fp32": 0, **extra,
    }


def compare_exact(case: Case, old: Any, new: Any) -> dict[str, Any]:
    skip = set(case.version_fields)
    allow_missing = [re.compile(p) for p in case.allowed_missing_old_keys]
    out = _empty_cmp(missing_in_new=[])

    def walk(o: Any, n: Any, path: str) -> None:
        if path in skip:
            if o != n:
                out["version_drift"].append({"path": path, "old": _brief(o), "new": _brief(n)})
            return
        if isinstance(o, dict) and isinstance(n, dict):
            for k in o:
                sub = f"{path}.{k}" if path else k
                if k not in n:
                    if sub in skip:
                        out["version_drift"].append({"path": sub, "old": _brief(o[k]), "new": "<MISSING>"})
                    elif any(p.match(sub) for p in allow_missing):
                        out["ignored_old_keys"].append(sub)
                    else:
                        out["missing_in_new"].append(sub)
                else:
                    walk(o[k], n[k], sub)
            for k in n:
                if k not in o:
                    sub = f"{path}.{k}" if path else k
                    if sub not in skip:
                        out["extra_new_keys"].append(sub)
            return
        if isinstance(o, list) and isinstance(n, list):
            if len(o) != len(n):
                out["diffs"].append({"path": path, "kind": "len", "old": len(o), "new": len(n)})
            for i in range(min(len(o), len(n))):
                walk(o[i], n[i], f"{path}[{i}]")
            return
        if o is None and n is None:
            return
        if isinstance(o, bool) or isinstance(n, bool):
            if o is not n:
                out["diffs"].append({"path": path, "kind": "value", "old": o, "new": n})
            return
        if _is_num(o) and _is_num(n):
            ok, fp32 = _num_equal(o, n)
            if not ok:
                if fp32:
                    out["precision_fp32"] += 1
                else:
                    out["diffs"].append({"path": path, "kind": "value", "old": o, "new": n})
            return
        if o != n:
            out["diffs"].append({"path": path, "kind": "value", "old": _brief(o), "new": _brief(n)})

    walk(old, new, "")
    return out


def compare_kline(case: Case, old: Any, new: Any) -> dict[str, Any]:
    out = _empty_cmp(precision_price=0, bars={})
    if not isinstance(old, dict) or not isinstance(new, dict):
        out["diffs"].append({"path": "", "kind": "shape", "old": type(old).__name__, "new": type(new).__name__})
        return out

    old_bars, new_bars = old.get("bars") or [], new.get("bars") or []
    ob = {b.get("t"): b for b in old_bars if isinstance(b, dict)}
    nb = {b.get("date"): b for b in new_bars if isinstance(b, dict)}
    common = sorted(set(ob) & set(nb))
    only_old, only_new = sorted(set(ob) - set(nb)), sorted(set(nb) - set(ob))
    out["bars"] = {"old": len(ob), "new": len(nb), "common": len(common), "only_old": only_old, "only_new": only_new}

    old_dates, new_dates = sorted(ob), sorted(nb)
    if old_dates and new_dates:
        win: dict[str, Any] = {"old_range": [old_dates[0], old_dates[-1]], "new_range": [new_dates[0], new_dates[-1]]}
        if tail := [d for d in only_old if d > new_dates[-1]]:
            win["old_tail_intraday"] = tail
        if head := [d for d in only_new if d < old_dates[0]]:
            win["new_head_backfill"] = head
        out["bars"]["window"] = win

    tail_n, yw_diffs, yw_checked = 5, [], 0
    aligned = bool(common and old_dates == new_dates)
    for d in (common if aligned else common[-tail_n:]):
        for k in ("yellow", "white"):
            ov, nv = ob[d].get(k), nb[d].get(k)
            if ov is None and nv is None:
                continue
            yw_checked += 1
            if not (_is_num(ov) and _is_num(nv)) or abs(float(ov) - float(nv)) > case.price_tol:
                yw_diffs.append({"path": f"bars[{d}].{k}", "kind": "value", "old": _brief(ov), "new": _brief(nv)})
    out["diffs"].extend(yw_diffs)
    out["bars"]["yellow_white"] = {"checked": yw_checked, "diffs": len(yw_diffs), "scope": "aligned" if aligned else f"tail{tail_n}"}

    for d in common:
        for ok, nk in KLINE_FIELDS:
            if ok not in ob[d] or nk not in nb[d]:
                out["diffs"].append({"path": f"bars[{d}].{nk}", "kind": "missing", "old": ok in ob[d], "new": nk in nb[d]})
                continue
            ov, nv = ob[d][ok], nb[d][nk]
            if not (_is_num(ov) and _is_num(nv)):
                if ov != nv:
                    out["diffs"].append({"path": f"bars[{d}].{nk}", "kind": "value", "old": _brief(ov), "new": _brief(nv)})
                continue
            ok_eq, fp32 = _num_equal(ov, nv)
            if not ok_eq:
                if nk in ("open", "high", "low", "close") and abs(float(ov) - float(nv)) <= case.price_tol:
                    out["precision_price"] += 1
                elif fp32:
                    out["precision_fp32"] += 1
                else:
                    out["diffs"].append({"path": f"bars[{d}].{nk}", "kind": "value", "old": ov, "new": nv})

    if not common:
        out["diffs"].append({"path": "bars", "kind": "empty_intersection", "old": len(ob), "new": len(nb)})
    out["ignored_old_keys"] = [k for k in old if k != "bars" and k not in new]
    out["extra_new_keys"] = [k for k in new if k != "bars" and k not in old]
    if old_bars:
        cols = [k for k in old_bars[0] if k not in ("t", "o", "h", "l", "c", "v", "amount")]
        out["uncovered_old_fields"] = [c for c in cols if c in KLINE_UNCOVERED_BAR_COLS] or cols
    return out


def compare_bg(case: Case, old: Any, new: Any) -> dict[str, Any]:
    out = _empty_cmp()
    if not isinstance(old, dict) or not isinstance(new, dict):
        out["diffs"].append({"path": "", "kind": "shape", "old": type(old).__name__, "new": type(new).__name__})
        return out
    oi, nd, ns = old.get("items") or {}, new.get("dates") or [], new.get("states") or []
    if len(nd) != len(ns):
        out["diffs"].append({"path": "states", "kind": "len", "old": len(nd), "new": len(ns)})
        return out
    nm = dict(zip(nd, ns))
    common = [d for d in nd if d in oi]
    for d in common:
        if oi[d] != nm[d]:
            out["diffs"].append({"path": f"states[{d}]", "kind": "value", "old": oi[d], "new": nm[d]})
    if not common:
        out["diffs"].append({"path": "states", "kind": "empty_intersection", "old": len(oi), "new": len(nd)})
    out["ignored_old_keys"] = [k for k in old if k not in new]
    out["extra_new_keys"] = [k for k in new if k not in old]
    out["bars"] = {"old": len(oi), "new": len(nd), "common": len(common)}
    return out


def fetch(session: Any, base: str, path: str, params: dict | None) -> dict[str, Any]:
    if requests is None:
        raise RuntimeError("需要 requests：pip install requests")
    url, t0, last_err = base.rstrip("/") + path, time.perf_counter(), None
    for attempt in range(RETRIES + 1):
        try:
            r = session.get(url, params=params, timeout=TIMEOUT)
            ms = round((time.perf_counter() - t0) * 1000, 1)
            if r.status_code >= 500:
                last_err = f"HTTP {r.status_code}"
                if attempt < RETRIES:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                return {"ok": False, "status": r.status_code, "ms": ms, "url": r.url, "error": last_err}
            if r.status_code >= 400:
                return {"ok": False, "status": r.status_code, "ms": ms, "url": r.url, "error": f"HTTP {r.status_code}", "body": r.text[:300]}
            try:
                return {"ok": True, "status": r.status_code, "ms": ms, "url": r.url, "data": r.json()}
            except ValueError as e:
                return {"ok": False, "status": r.status_code, "ms": ms, "url": r.url, "error": f"JSONDecodeError: {e}", "body": r.text[:300]}
        except requests.RequestException as e:
            last_err = f"{type(e).__name__}: {e}"
            if attempt < RETRIES:
                time.sleep(0.5 * (attempt + 1))
                continue
    return {"ok": False, "status": None, "ms": round((time.perf_counter() - t0) * 1000, 1), "url": url, "error": last_err}


def _live_skew_only(diffs: list[dict[str, Any]], live_fields: tuple[str, ...], tol_pct: float) -> bool:
    if not diffs or not live_fields:
        return False
    for d in diffs:
        if str(d.get("path", "")).rsplit(".", 1)[-1] not in live_fields:
            return False
        ov, nv = d.get("old"), d.get("new")
        if not (isinstance(ov, (int, float)) and isinstance(nv, (int, float))):
            return False
        if abs(float(ov) - float(nv)) / max(abs(float(ov)), abs(float(nv)), 1e-9) * 100.0 > tol_pct:
            return False
    return True


def detect_source_lag(session: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"lag": False, "new_last": None, "old_last": None}
    try:
        n = fetch(session, NEW_8810, "/api/p/kline/bars/000001.SH", {"limit": "1"})
        o = fetch(session, OLD_8800, "/api/kline/000001.SH", {"period": "d", "limit": "1"})
        nb, ob = (n.get("data") or {}).get("bars") or [], (o.get("data") or {}).get("bars") or []
        nl = str(nb[-1].get("date")) if nb else None
        ol = str(ob[-1].get("t"))[:8] if ob else None
        out.update(new_last=nl, old_last=ol, lag=bool(nl and ol and nl < ol))
    except Exception:  # noqa: BLE001
        pass
    return out


def _extract_openapi_methods(openapi_doc: dict[str, Any]) -> set[tuple[str, str]]:
    paths = openapi_doc.get("paths") or {}
    if not isinstance(paths, dict):
        return set()
    return {(str(p), str(m).lower()) for p, ops in paths.items() if isinstance(ops, dict) for m in ops}


def compare_openapi_routes(base_openapi: dict[str, Any], cur_openapi: dict[str, Any]) -> dict[str, Any]:
    base_paths = set((base_openapi.get("paths") or {}).keys())
    cur_paths = set((cur_openapi.get("paths") or {}).keys())
    raw_missing, raw_extra = sorted(base_paths - cur_paths), sorted(cur_paths - base_paths)
    missing_paths = [p for p in raw_missing if p not in DECLARED_RETIRED_ROUTES]
    declared_retired = [{"path": p, "reason": DECLARED_RETIRED_ROUTES[p]} for p in raw_missing if p in DECLARED_RETIRED_ROUTES]
    extra_paths = [p for p in raw_extra if p not in DECLARED_NEW_ROUTES]
    declared_new = [{"path": p, "reason": DECLARED_NEW_ROUTES[p]} for p in raw_extra if p in DECLARED_NEW_ROUTES]

    base_methods, cur_methods = _extract_openapi_methods(base_openapi), _extract_openapi_methods(cur_openapi)
    missing_methods = [list(x) for x in sorted(base_methods - cur_methods) if x[0] not in DECLARED_RETIRED_ROUTES]
    extra_methods = [list(x) for x in sorted(cur_methods - base_methods) if x[0] not in DECLARED_NEW_ROUTES]
    ok = not (missing_paths or extra_paths or missing_methods or extra_methods)
    return {
        "ok": ok, "base_paths_count": len(base_paths), "cur_paths_count": len(cur_paths),
        "missing_paths": missing_paths, "extra_paths": extra_paths,
        "declared_new": declared_new, "declared_retired": declared_retired,
        "base_methods_count": len(base_methods), "cur_methods_count": len(cur_methods),
        "missing_methods": missing_methods, "extra_methods": extra_methods,
    }


def compare_endpoint_shapes(base_shapes: dict[str, Any], fetch_raw_fn: Callable[[str], tuple[int, bytes]]) -> dict[str, Any]:
    endpoints = base_shapes.get("endpoints") or {}
    checked_json = checked_nonjson = skipped_non200 = skipped_retired = 0
    failures: list[dict[str, Any]] = []
    extras: list[dict[str, Any]] = []

    for path, spec in sorted(endpoints.items()):
        if path in DECLARED_RETIRED_ROUTES:
            skipped_retired += 1
            continue
        if spec.get("status") != 200:
            skipped_non200 += 1
            continue
        top = spec.get("top") or []
        status, raw = fetch_raw_fn(path)
        if top and str(top[0]) == "[non-json]":
            checked_nonjson += 1
            if status != 200 or not raw:
                failures.append({"path": path, "reason": "non_json_unavailable", "status": status, "len": len(raw)})
            continue

        checked_json += 1
        if status != 200:
            failures.append({"path": path, "reason": "http_status", "status": status})
            continue
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            failures.append({"path": path, "reason": "invalid_json", "detail": str(exc)})
            continue
        if not isinstance(obj, dict):
            failures.append({"path": path, "reason": "not_dict", "type": type(obj).__name__})
            continue

        cur_keys, base_keys = set(obj.keys()), {str(k) for k in top}
        raw_missing = sorted(base_keys - cur_keys)
        allow = [re.compile(p) for p in SHAPE_ALLOWED_MISSING.get(path, ())]
        missing = [k for k in raw_missing if not any(p.match(k) for p in allow)]
        exempt = [k for k in raw_missing if k not in missing]
        extra = sorted(cur_keys - base_keys)
        if missing:
            failures.append({"path": path, "reason": "missing_top_keys", "missing": missing})
        if exempt:
            extras.append({"path": path, "exempt_missing": exempt})
        if extra:
            extras.append({"path": path, "extra": extra})

    return {
        "ok": not failures, "total": len(endpoints), "checked_json": checked_json,
        "checked_nonjson": checked_nonjson, "skipped_non200": skipped_non200,
        "skipped_retired": skipped_retired, "failures": failures, "extras": extras,
    }


def _http_get_raw(base_url: str, path: str, timeout: int = 20) -> tuple[int, bytes]:
    req = urllib.request.Request(
        base_url.rstrip("/") + path,
        headers={"User-Agent": "panel-v2-baseline-check/1", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()
    except Exception:  # noqa: BLE001
        return 0, b""


def check_frozen_baseline(
    base_url: str = NEW_8810,
    routes_file: Path = DEFAULT_ROUTES_BASELINE,
    shapes_file: Path = DEFAULT_SHAPES_BASELINE,
    timeout: int = 20,
) -> tuple[bool, dict[str, Any]]:
    t0 = time.perf_counter()
    if not routes_file.is_file():
        return False, {"ok": False, "error": f"缺少路由基线: {routes_file}"}
    if not shapes_file.is_file():
        return False, {"ok": False, "error": f"缺少结构基线: {shapes_file}"}
    base_openapi = json.loads(routes_file.read_text(encoding="utf-8"))
    base_shapes = json.loads(shapes_file.read_text(encoding="utf-8"))

    st, raw_openapi = _http_get_raw(base_url, "/openapi.json", timeout=timeout)
    if st != 200:
        return False, {"ok": False, "base_url": base_url, "error": f"GET /openapi.json failed: HTTP {st}"}

    routes_cmp = compare_openapi_routes(base_openapi, json.loads(raw_openapi.decode("utf-8")))
    shapes_cmp = compare_endpoint_shapes(base_shapes, lambda p: _http_get_raw(base_url, p, timeout=timeout))
    ok = bool(routes_cmp["ok"] and shapes_cmp["ok"])
    return ok, {
        "tool": "shadow_check", "mode": "frozen_baseline", "checked_at": now_str(),
        "base_url": base_url, "routes_file": str(routes_file), "shapes_file": str(shapes_file),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        "ok": ok, "routes": routes_cmp, "shapes": shapes_cmp,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="8810 批 0 冻结基线比对（旧 8800/8002 双跑已废止）")
    ap.add_argument("--base", default=NEW_8810, help="目标服务根地址（默认 http://127.0.0.1:8810）")
    ap.add_argument("--routes", default=str(DEFAULT_ROUTES_BASELINE), help="OpenAPI 路由基线 JSON")
    ap.add_argument("--shapes", default=str(DEFAULT_SHAPES_BASELINE), help="端点顶层字段基线 JSON")
    ap.add_argument("--timeout", type=int, default=20, help="单请求超时秒数")
    ap.add_argument("--json-out", default="", help="将完整比对结果落盘到指定 JSON 路径")
    ap.add_argument("--loop", action="store_true", help="已废止的旧双跑循环参数")
    args = ap.parse_args(argv)

    if args.loop:
        print("shadow_check --loop 已废止：旧端 8800/8002 已退役，请改用批 0 基线比对。", file=sys.stderr)
        return 2

    ok, report = check_frozen_baseline(args.base, Path(args.routes), Path(args.shapes), args.timeout)
    if args.json_out:
        write_json_atomic(Path(args.json_out), report, indent=2)
    if "error" in report:
        print(f"FAIL  {report['error']}", file=sys.stderr)
        return 1

    r, s = report["routes"], report["shapes"]
    for d in (r.get("declared_new") or []):
        print(f"  declared_new {d['path']} — {d['reason']}")
    for d in (r.get("declared_retired") or []):
        print(f"  declared_retired {d['path']} — {d['reason']}")
    print(
        f"{'PASS' if ok else 'FAIL'}  "
        f"routes={r['cur_paths_count']}/{r['base_paths_count']} "
        f"methods={r['cur_methods_count']}/{r['base_methods_count']} "
        f"shapes_ok={s['checked_json']}+{s['checked_nonjson']} "
        f"skipped={s['skipped_non200']} retired_skipped={s.get('skipped_retired', 0)} "
        f"fails={len(s['failures'])} extras={len(s['extras'])} "
        f"declared_new={len(r.get('declared_new') or [])} "
        f"declared_retired={len(r.get('declared_retired') or [])} ({report['elapsed_ms']}ms)"
    )
    if not ok:
        if r["missing_paths"] or r["extra_paths"]:
            print(f"  route_diff missing={r['missing_paths']} extra={r['extra_paths']}")
        if r["missing_methods"] or r["extra_methods"]:
            print(f"  method_diff missing={r['missing_methods']} extra={r['extra_methods']}")
        for fail_item in s["failures"][:10]:
            print(f"  shape_fail {fail_item}")
    return 0 if ok else 1


if __name__ == "__main__":
    utf8_stdout()
    sys.exit(main())
