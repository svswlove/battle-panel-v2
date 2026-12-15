# -*- coding: utf-8 -*-
"""perfect_chart 插件后端：纯量价「完美图」多策略初筛产物只读托管。

分工（与 score 插件同一无侵入模式，core 零改动、shell.js 零改动）：
  - 推理落盘：tools/perfect_chart_engine.py → data/panel_v2/perfect_chart/latest.json
  - 只读托管：本插件 /meta、/rows、/map（绝不直连数据库、绝不重算模型、绝不写 data/panel/*）
  - 拆卸方式：直接删除 app/plugins/perfect_chart 目录，零核心副作用。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.core import paths

PRODUCT_DIRNAME = "perfect_chart"
LATEST_FILE = "latest.json"
STALE_AFTER_S = 20 * 3600
REFRESH_SCRIPT_KEY = "perfect_chart_refresh"
REFRESH_HINT = "点击「立即生成」按钮，或运行每日数据更新（tools/perfect_chart_engine.py，纯本地纯量价双塔推理约 4 秒）"
STRATEGIES = ("B1", "B2", "B3", "BRICK", "NEEDLE")
ALLOWED_VIEWS = frozenset({"ALL", "RESONANCE", *STRATEGIES})
BADGE_FIELDS = (
    "best_strategy",
    "best_score",
    "best_grade",
    "best_proto",
    "has_resonance",
    "b1_score",
    "b2_score",
    "b3_score",
    "brick_score",
    "needle_score",
)
_LATEST_CACHE: Dict[str, Any] = {"key": None, "data": None}
_INDEX_CACHE: Dict[str, Any] = {"key": None, "by_code": None}


def product_dir() -> Path:
    """产物目录（调用时求值，便于测试 monkeypatch paths.OUT_DIR）。"""
    return Path(paths.OUT_DIR) / PRODUCT_DIRNAME


def latest_path() -> Path:
    return product_dir() / LATEST_FILE


def _read_latest() -> Optional[Dict[str, Any]]:
    path = latest_path()
    if not path.is_file():
        return None
    try:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if _LATEST_CACHE["key"] == key and _LATEST_CACHE["data"] is not None:
            return _LATEST_CACHE["data"]
        data = json.loads(path.read_text(encoding="utf-8"))
        _LATEST_CACHE["key"] = key
        _LATEST_CACHE["data"] = data
        return data
    except (OSError, ValueError):
        return None


def _read_index() -> Optional[Dict[str, Dict[str, Any]]]:
    path = latest_path()
    if not path.is_file():
        return None
    try:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    if _INDEX_CACHE["key"] == key and _INDEX_CACHE["by_code"] is not None:
        return _INDEX_CACHE["by_code"]
    payload = _read_latest()
    if payload is None:
        return None
    by_code: Dict[str, Dict[str, Any]] = {}
    for r in payload.get("rows") or []:
        c6 = str(r.get("code6") or "").strip()
        if c6:
            by_code[c6] = r
    _INDEX_CACHE["key"] = key
    _INDEX_CACHE["by_code"] = by_code
    return by_code


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def build_meta() -> Dict[str, Any]:
    path = latest_path()
    if not path.is_file():
        return {
            "ok": True,
            "available": False,
            "file": LATEST_FILE,
            "dir": str(product_dir()),
            "reason": REFRESH_HINT,
            "refresh_script": REFRESH_SCRIPT_KEY,
        }
    payload = _read_latest()
    if payload is None:
        return {
            "ok": True,
            "available": False,
            "file": LATEST_FILE,
            "dir": str(product_dir()),
            "reason": "产物存在但解析失败，请点击「立即生成」重跑 tools/perfect_chart_engine.py",
            "refresh_script": REFRESH_SCRIPT_KEY,
        }
    st = path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    meta = payload.get("meta") or {}
    return {
        "ok": True,
        "available": True,
        "file": LATEST_FILE,
        "dir": str(product_dir()),
        "mtime": int(st.st_mtime),
        "mtime_str": _fmt_ts(st.st_mtime),
        "stale": age > STALE_AFTER_S,
        "asof": meta.get("asof", ""),
        "generated_at": meta.get("generated_at", ""),
        "version": meta.get("version", ""),
        "trained_on_gpu": meta.get("trained_on_gpu", ""),
        "universe_scored": meta.get("universe_scored", 0),
        "volume_anchor": meta.get("volume_anchor", "V[t]/V[t-1]"),
        "strategies": meta.get("strategies", list(STRATEGIES)),
        "strategy_labels": meta.get("strategy_labels", {}),
        "strategy_counts": meta.get("strategy_counts", {}),
        "resonance_candidates": meta.get("resonance_candidates", 0),
        "refresh_script": REFRESH_SCRIPT_KEY,
    }


def build_map() -> Optional[Dict[str, Any]]:
    payload = _read_latest()
    if payload is None:
        return None
    meta = payload.get("meta") or {}
    rows = payload.get("rows") or []
    mapping: Dict[str, List[Any]] = {}
    protos: Dict[str, Dict[str, str]] = {}
    res_map: Dict[str, List[str]] = {}
    for r in rows:
        c6 = str(r.get("code6") or "")
        if not c6:
            continue
        rulers = r.get("rulers") or {}
        res_tags = list(r.get("resonance_tags") or [])
        mapping[c6] = [
            r.get("best_strategy", ""),
            r.get("best_score", 0.0),
            r.get("best_grade", "D"),
            (rulers.get("B1") or {}).get("score", 0.0),
            (rulers.get("B2") or {}).get("score", 0.0),
            (rulers.get("B3") or {}).get("score", 0.0),
            (rulers.get("BRICK") or {}).get("score", 0.0),
            (rulers.get("NEEDLE") or {}).get("score", 0.0),
            1 if res_tags else 0,
            r.get("r_vol_1d", 1.0),
        ]
        p_hit: Dict[str, str] = {}
        for sk in STRATEGIES:
            ru = rulers.get(sk) or {}
            if ru.get("active") and float(ru.get("score") or 0.0) >= 75.0:
                sp = str(ru.get("sub_prototype") or "").strip()
                if sp:
                    p_hit[sk] = sp
        if p_hit:
            protos[c6] = p_hit
            if res_tags:
                res_map[c6] = res_tags
    return {
        "ok": True,
        "asof": meta.get("asof", ""),
        "version": meta.get("version", ""),
        "fields": [
            "best_strategy",
            "best_score",
            "best_grade",
            "b1_score",
            "b2_score",
            "b3_score",
            "brick_score",
            "needle_score",
            "has_resonance",
            "r_vol_1d",
        ],
        "count": len(mapping),
        "map": mapping,
        "protos": protos,
        "res": res_map,
    }


def build_badges(min_score: float = 75.0) -> Dict[str, Any]:
    """轻量印章映射：仅返回至少一个策略尺子 active 且匹配度 >= min_score 的稀缺标的（通常 < 15KB）。"""
    payload = _read_latest()
    if payload is None:
        return {
            "ok": True,
            "available": False,
            "min_score": float(min_score),
            "fields": list(BADGE_FIELDS),
            "count": 0,
            "badges": {},
            "protos": {},
            "res": {},
            "reason": REFRESH_HINT,
        }
    meta = payload.get("meta") or {}
    rows = payload.get("rows") or []
    badges: Dict[str, List[Any]] = {}
    protos: Dict[str, Dict[str, str]] = {}
    res_map: Dict[str, List[str]] = {}
    thr = float(min_score)
    for r in rows:
        c6 = str(r.get("code6") or "").strip()
        if not c6:
            continue
        rulers = r.get("rulers") or {}
        best_sk = ""
        best_sc = -1.0
        best_gr = "D"
        best_pr = ""
        p_hit: Dict[str, str] = {}
        for sk in STRATEGIES:
            ru = rulers.get(sk) or {}
            if not ru.get("active"):
                continue
            sc = float(ru.get("score") or 0.0)
            if sc >= thr:
                sp = str(ru.get("sub_prototype") or "").strip()
                if sp:
                    p_hit[sk] = sp
                if sc > best_sc:
                    best_sk = sk
                    best_sc = sc
                    best_gr = str(ru.get("grade") or "D")
                    best_pr = sp
        if not best_sk:
            continue
        res_tags = list(r.get("resonance_tags") or [])
        badges[c6] = [
            best_sk,
            round(best_sc, 1),
            best_gr,
            best_pr,
            1 if res_tags else 0,
            round(float((rulers.get("B1") or {}).get("score") or 0.0), 1),
            round(float((rulers.get("B2") or {}).get("score") or 0.0), 1),
            round(float((rulers.get("B3") or {}).get("score") or 0.0), 1),
            round(float((rulers.get("BRICK") or {}).get("score") or 0.0), 1),
            round(float((rulers.get("NEEDLE") or {}).get("score") or 0.0), 1),
        ]
        if p_hit:
            protos[c6] = p_hit
        if res_tags:
            res_map[c6] = res_tags
    return {
        "ok": True,
        "available": True,
        "asof": meta.get("asof", ""),
        "version": meta.get("version", ""),
        "min_score": thr,
        "fields": list(BADGE_FIELDS),
        "count": len(badges),
        "badges": badges,
        "protos": protos,
        "res": res_map,
    }


def build_detail(code: str = "") -> Dict[str, Any]:
    """O(1) 单票纯量价完美图详情（供 K 线右侧抽屉消费，永远 200）。"""
    c6 = str(code or "").strip().split(".")[0]
    payload = _read_latest()
    if payload is None:
        return {
            "ok": True,
            "available": False,
            "code6": c6,
            "row": None,
            "reason": REFRESH_HINT,
        }
    meta = payload.get("meta") or {}
    idx = _read_index() or {}
    row = idx.get(c6) if c6 else None
    return {
        "ok": True,
        "available": row is not None,
        "asof": meta.get("asof", ""),
        "version": meta.get("version", ""),
        "code6": c6,
        "row": row,
    }


def register(ctx) -> APIRouter:
    router = APIRouter()

    @router.get("/meta")
    def api_meta():
        return build_meta()

    @router.get("/rows")
    def api_rows(
        strategy: str = Query(default="ALL", description="B1|B2|B3|BRICK|NEEDLE|RESONANCE|ALL"),
        min_score: float = Query(default=0.0, ge=0.0, le=100.0),
        resonance_only: int = Query(default=0),
        exclude_dirty: int = Query(default=0),
        limit: int = Query(default=300, ge=1, le=6000),
    ):
        payload = _read_latest()
        if payload is None:
            return JSONResponse(
                status_code=503,
                content={"ok": False, "error": "product_missing", "reason": REFRESH_HINT},
            )
        rows = payload.get("rows") or []
        st = strategy.upper().strip()
        if st not in ALLOWED_VIEWS:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": "invalid_strategy", "allowed": sorted(ALLOWED_VIEWS)},
            )
        filtered: List[Dict[str, Any]] = []
        for r in rows:
            if exclude_dirty and r.get("dirty_flags"):
                continue
            if resonance_only and not r.get("resonance_tags"):
                continue
            if st == "RESONANCE":
                if not r.get("resonance_tags"):
                    continue
                sc = float(r.get("best_score", 0.0))
                if sc >= min_score:
                    filtered.append(r)
            elif st in STRATEGIES:
                ru = (r.get("rulers") or {}).get(st) or {}
                if not ru.get("active"):
                    continue
                sc = float(ru.get("score", 0.0))
                if sc >= min_score:
                    item = dict(r)
                    item["_view_strategy"] = st
                    item["_view_score"] = sc
                    item["_view_grade"] = ru.get("grade", "D")
                    item["_view_proto"] = ru.get("sub_prototype", "")
                    item["_view_twins"] = ru.get("twins_top3", [])
                    filtered.append(item)
            else:
                sc = float(r.get("best_score", 0.0))
                if sc >= min_score:
                    filtered.append(r)

        if st in STRATEGIES:
            filtered.sort(key=lambda x: (-float(x.get("_view_score", 0.0)), x.get("code6", "")))
        else:
            filtered.sort(key=lambda x: (-float(x.get("best_score", 0.0)), x.get("code6", "")))

        return {
            "ok": True,
            "meta": payload.get("meta") or {},
            "strategy": st,
            "total_matched": len(filtered),
            "rows": filtered[:limit],
        }

    @router.get("/map")
    def api_map():
        res = build_map()
        if res is None:
            return JSONResponse(
                status_code=503,
                content={"ok": False, "error": "product_missing", "reason": REFRESH_HINT},
            )
        return res

    @router.get("/badges")
    def api_badges(min_score: float = Query(default=75.0, ge=0.0, le=100.0)):
        return build_badges(min_score=min_score)

    @router.get("/detail")
    def api_detail(code: str = Query(default="", description="6位代码或 ts_code")):
        return build_detail(code=code)

    return router
