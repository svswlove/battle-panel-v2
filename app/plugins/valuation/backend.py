# -*- coding: utf-8 -*-
"""valuation 插件后端：PEG 估值雷达只读数据与产物托管（零写盘、零子进程）。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from app.core import paths

DASHBOARD_FILE = "peg_dashboard.html"
DATA_FILE = "peg_latest.json"
ALLOWED_SUFFIXES = (".html",)
VIEW_URL = "/api/p/valuation/view"
DATA_URL = "/api/p/valuation/data"
STALE_AFTER_S = 20 * 3600
NO_CACHE = {"Cache-Control": "no-cache, must-revalidate"}
REFRESH_HINT = "点页面顶部「刷新数据」重新生成，或跑 夏天-activity/工具/peg/refresh_dashboard.ps1"
REFRESH_SCRIPT_KEY = "valuation_refresh"

_HTML_DATA_RE = re.compile(r"window\.__DATA__\s*=\s*(\{.*?\});\s*\r?\n", re.S)


def product_dir() -> Path:
    return Path(paths.SUMMER_TOOLS_DIR) / "peg" / "output"


def cache_dir() -> Path:
    return Path(paths.SUMMER_TOOLS_DIR) / "peg" / "cache"


def resolve_product(name: str) -> Optional[Path]:
    base = product_dir().resolve()
    try:
        target = (base / name).resolve()
    except (OSError, ValueError):
        return None
    if target == base or base not in target.parents or target.suffix.lower() not in ALLOWED_SUFFIXES:
        return None
    return target if target.is_file() else None


def _read_json_dict(path: Path) -> Optional[Dict[str, Any]]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _newest_cache_json() -> Optional[Path]:
    cdir = cache_dir()
    cands = [p for p in cdir.glob("peg_data_*.json") if p.is_file()] if cdir.is_dir() else []
    return max(cands, key=lambda p: (p.name, p.stat().st_mtime), default=None)


def load_latest_payload() -> Tuple[Optional[Dict[str, Any]], str]:
    """只读读取最新快照：peg_latest.json → cache/peg_data_*.json → HTML __DATA__。"""
    for path in (product_dir() / DATA_FILE, _newest_cache_json()):
        if path is not None and (doc := _read_json_dict(path)) is not None:
            return doc, path.name
    html_path = product_dir() / DASHBOARD_FILE
    if html_path.is_file():
        try:
            m = _HTML_DATA_RE.search(html_path.read_text(encoding="utf-8", errors="replace"))
            if m and isinstance(doc := json.loads(m.group(1)), dict):
                return doc, DASHBOARD_FILE
        except (OSError, ValueError):
            pass
    return None, "missing"


def build_meta() -> Dict[str, Any]:
    pdir = product_dir()
    stat_path = next((p for p in (pdir / DASHBOARD_FILE, pdir / DATA_FILE) if p.is_file()), _newest_cache_json())
    base: Dict[str, Any] = {"ok": True, "dir": str(pdir), "url": VIEW_URL, "data_url": DATA_URL}
    if stat_path is None:
        return {**base, "available": False, "file": DASHBOARD_FILE, "reason": REFRESH_HINT}
    st = stat_path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    return {
        **base, "available": True, "file": stat_path.name,
        "mtime": int(st.st_mtime), "mtime_text": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "size": int(st.st_size), "age_seconds": int(age),
        "stale": age > STALE_AFTER_S, "refresh_script": REFRESH_SCRIPT_KEY,
    }


def register(ctx) -> APIRouter:
    router = APIRouter()
    html_resp = lambda p: FileResponse(p, media_type="text/html; charset=utf-8", headers=NO_CACHE)

    @router.get("/meta")
    def meta() -> Dict[str, Any]:
        return build_meta()

    @router.get("/data")
    def data():
        payload, source = load_latest_payload()
        if payload is None:
            return JSONResponse({"error": "peg data missing", "dir": str(product_dir()), "hint": REFRESH_HINT}, status_code=503)
        return JSONResponse({"ok": True, "source": source, "meta": build_meta(), "data": payload}, headers=NO_CACHE)

    @router.get("/view")
    def view():
        path = product_dir() / DASHBOARD_FILE
        if not path.is_file():
            return JSONResponse({"error": "peg output missing", "path": str(path), "hint": REFRESH_HINT}, status_code=503)
        return html_resp(path)

    @router.get("/files/{name:path}")
    def files(name: str):
        target = resolve_product(name)
        if target is None:
            raise HTTPException(status_code=404, detail="not found")
        return html_resp(target)

    return router
