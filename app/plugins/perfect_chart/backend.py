# -*- coding: utf-8 -*-
"""perfect_chart 插件后端：纯量价「完美图」多策略初筛产物只读托管。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.core import paths

PRODUCT_DIRNAME, LATEST_FILE = "perfect_chart", "latest.json"
STALE_AFTER_S, REFRESH_SCRIPT_KEY = 20 * 3600, "perfect_chart_refresh"
REFRESH_HINT = "点击「立即生成」按钮，或运行每日数据更新（tools/perfect_chart_engine.py，纯本地纯量价双塔推理约 4 秒）"
STRATEGIES = ("B1", "B2", "B3", "BRICK", "NEEDLE")
ALLOWED_VIEWS = frozenset({"ALL", "RESONANCE", *STRATEGIES})
MAP_FIELDS = ("best_strategy", "best_score", "best_grade", "b1_score", "b2_score", "b3_score", "brick_score", "needle_score", "has_resonance", "r_vol_1d")
BADGE_FIELDS = ("best_strategy", "best_score", "best_grade", "best_proto", "has_resonance", "b1_score", "b2_score", "b3_score", "brick_score", "needle_score")
_LATEST_CACHE: Dict[str, Any] = {"key": None, "data": None}
_INDEX_CACHE: Dict[str, Any] = {"key": None, "by_code": None}


def product_dir() -> Path:
    return Path(paths.OUT_DIR) / PRODUCT_DIRNAME


def latest_path() -> Path:
    return product_dir() / LATEST_FILE


def _file_key(path: Path) -> Optional[tuple]:
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _read_latest() -> Optional[Dict[str, Any]]:
    path = latest_path()
    key = _file_key(path) if path.is_file() else None
    if key is None:
        return None
    if _LATEST_CACHE["key"] == key and _LATEST_CACHE["data"] is not None:
        return _LATEST_CACHE["data"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    _LATEST_CACHE["key"], _LATEST_CACHE["data"] = key, data
    return data


def _read_index() -> Optional[Dict[str, Dict[str, Any]]]:
    path = latest_path()
    key = _file_key(path) if path.is_file() else None
    if key is None:
        return None
    if _INDEX_CACHE["key"] == key and _INDEX_CACHE["by_code"] is not None:
        return _INDEX_CACHE["by_code"]
    if (payload := _read_latest()) is None:
        return None
    by_code = {c6: r for r in (payload.get("rows") or []) if (c6 := str(r.get("code6") or "").strip())}
    _INDEX_CACHE["key"], _INDEX_CACHE["by_code"] = key, by_code
    return by_code


def _ruler_scores(rulers: Dict[str, Any], nd: Optional[int] = None) -> List[Any]:
    return [
        round(float(v or 0.0), nd) if nd is not None else (0.0 if v is None else v)
        for sk in STRATEGIES for v in [(rulers.get(sk) or {}).get("score")]
    ]


def build_meta() -> Dict[str, Any]:
    path = latest_path()
    base = {"ok": True, "file": LATEST_FILE, "dir": str(product_dir()), "refresh_script": REFRESH_SCRIPT_KEY}
    if not path.is_file():
        return {**base, "available": False, "reason": REFRESH_HINT}
    if (payload := _read_latest()) is None:
        return {**base, "available": False, "reason": "产物存在但解析失败，请点击「立即生成」重跑 tools/perfect_chart_engine.py"}
    st, meta = path.stat(), payload.get("meta") or {}
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    return {
        **base, "available": True, "mtime": int(st.st_mtime),
        "mtime_str": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "stale": age > STALE_AFTER_S,
        **{k: meta.get(k, d) for k, d in (
            ("asof", ""), ("generated_at", ""), ("version", ""), ("trained_on_gpu", ""),
            ("universe_scored", 0), ("volume_anchor", "V[t]/V[t-1]"), ("strategies", list(STRATEGIES)),
            ("strategy_labels", {}), ("strategy_counts", {}), ("resonance_candidates", 0),
        )},
    }


def build_map() -> Optional[Dict[str, Any]]:
    if (payload := _read_latest()) is None:
        return None
    meta, mapping, protos, res_map = payload.get("meta") or {}, {}, {}, {}
    for r in payload.get("rows") or []:
        if not (c6 := str(r.get("code6") or "")):
            continue
        rulers, res_tags = r.get("rulers") or {}, list(r.get("resonance_tags") or [])
        mapping[c6] = [r.get("best_strategy", ""), r.get("best_score", 0.0), r.get("best_grade", "D"), *_ruler_scores(rulers), int(bool(res_tags)), r.get("r_vol_1d", 1.0)]
        p_hit = {sk: sp for sk in STRATEGIES for ru in [rulers.get(sk) or {}] if ru.get("active") and float(ru.get("score") or 0.0) >= 75.0 and (sp := str(ru.get("sub_prototype") or "").strip())}
        if p_hit:
            protos[c6] = p_hit
            if res_tags:
                res_map[c6] = res_tags
    return {"ok": True, "asof": meta.get("asof", ""), "version": meta.get("version", ""), "fields": list(MAP_FIELDS), "count": len(mapping), "map": mapping, "protos": protos, "res": res_map}


def build_badges(min_score: float = 75.0) -> Dict[str, Any]:
    thr = float(min_score)
    if (payload := _read_latest()) is None:
        return {"ok": True, "available": False, "min_score": thr, "fields": list(BADGE_FIELDS), "count": 0, "badges": {}, "protos": {}, "res": {}, "reason": REFRESH_HINT}
    meta, badges, protos, res_map = payload.get("meta") or {}, {}, {}, {}
    for r in payload.get("rows") or []:
        if not (c6 := str(r.get("code6") or "").strip()):
            continue
        rulers, best_sk, best_sc, best_gr, best_pr, p_hit = r.get("rulers") or {}, "", -1.0, "D", "", {}
        for sk in STRATEGIES:
            ru = rulers.get(sk) or {}
            sc = float(ru.get("score") or 0.0) if ru.get("active") else -1.0
            if sc < thr:
                continue
            if (sp := str(ru.get("sub_prototype") or "").strip()):
                p_hit[sk] = sp
            if sc > best_sc:
                best_sk, best_sc, best_gr, best_pr = sk, sc, str(ru.get("grade") or "D"), sp
        if not best_sk:
            continue
        res_tags = list(r.get("resonance_tags") or [])
        badges[c6] = [best_sk, round(best_sc, 1), best_gr, best_pr, int(bool(res_tags)), *_ruler_scores(rulers, 1)]
        if p_hit:
            protos[c6] = p_hit
        if res_tags:
            res_map[c6] = res_tags
    return {"ok": True, "available": True, "asof": meta.get("asof", ""), "version": meta.get("version", ""), "min_score": thr, "fields": list(BADGE_FIELDS), "count": len(badges), "badges": badges, "protos": protos, "res": res_map}


def build_detail(code: str = "") -> Dict[str, Any]:
    c6 = str(code or "").strip().split(".")[0]
    if (payload := _read_latest()) is None:
        return {"ok": True, "available": False, "code6": c6, "row": None, "reason": REFRESH_HINT}
    meta, row = payload.get("meta") or {}, ((_read_index() or {}).get(c6) if c6 else None)
    return {"ok": True, "available": row is not None, "asof": meta.get("asof", ""), "version": meta.get("version", ""), "code6": c6, "row": row}


def register(ctx) -> APIRouter:
    router = APIRouter()
    router.add_api_route("/meta", build_meta, methods=["GET"])

    @router.get("/rows")
    def api_rows(strategy: str = Query(default="ALL"), min_score: float = Query(default=0.0, ge=0.0, le=100.0),
                 resonance_only: int = Query(default=0), exclude_dirty: int = Query(default=0), limit: int = Query(default=300, ge=1, le=6000)):
        if (payload := _read_latest()) is None:
            return JSONResponse(status_code=503, content={"ok": False, "error": "product_missing", "reason": REFRESH_HINT})
        if (st := strategy.upper().strip()) not in ALLOWED_VIEWS:
            return JSONResponse(status_code=400, content={"ok": False, "error": "invalid_strategy", "allowed": sorted(ALLOWED_VIEWS)})
        filtered: List[Dict[str, Any]] = []
        for r in payload.get("rows") or []:
            if (exclude_dirty and r.get("dirty_flags")) or ((resonance_only or st == "RESONANCE") and not r.get("resonance_tags")):
                continue
            if st in STRATEGIES:
                ru = (r.get("rulers") or {}).get(st) or {}
                if ru.get("active") and (sc := float(ru.get("score", 0.0))) >= min_score:
                    filtered.append({**r, "_view_strategy": st, "_view_score": sc, "_view_grade": ru.get("grade", "D"), "_view_proto": ru.get("sub_prototype", ""), "_view_twins": ru.get("twins_top3", [])})
            elif float(r.get("best_score", 0.0)) >= min_score:
                filtered.append(r)
        sort_k = "_view_score" if st in STRATEGIES else "best_score"
        filtered.sort(key=lambda x: (-float(x.get(sort_k, 0.0)), x.get("code6", "")))
        return {"ok": True, "meta": payload.get("meta") or {}, "strategy": st, "total_matched": len(filtered), "rows": filtered[:limit]}

    @router.get("/map")
    def api_map():
        if (res := build_map()) is None:
            return JSONResponse(status_code=503, content={"ok": False, "error": "product_missing", "reason": REFRESH_HINT})
        return res

    @router.get("/badges")
    def api_badges(min_score: float = Query(default=75.0, ge=0.0, le=100.0)):
        return build_badges(min_score=min_score)

    @router.get("/detail")
    def api_detail(code: str = Query(default="")):
        return build_detail(code=code)

    return router
