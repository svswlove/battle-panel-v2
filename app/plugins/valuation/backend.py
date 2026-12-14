# -*- coding: utf-8 -*-
"""valuation 插件后端：PEG 估值雷达只读数据与产物托管（零写盘、零子进程、core 零改动）。

端点：
  - GET /meta              产物新鲜度与元信息（纯 os.stat）
  - GET /data              原生四页估值面板结构化快照（peg_latest.json → cache/peg_data_*.json → HTML __DATA__）
  - GET /view              独立版 peg_dashboard.html 原样字节透传（向后兼容）
  - GET /files/{name:path} 同目录其他 .html 报告（防目录穿越）
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from app.core import paths

#: 仪表盘产物文件名（`peg_dashboard.py --out` 的默认值）
DASHBOARD_FILE = "peg_dashboard.html"
#: 结构化 JSON 快照文件名（由 `peg_dashboard.py` 原子写入 output 目录）
DATA_FILE = "peg_latest.json"
#: 允许通过 `/files/{name}` 对外服务的后缀
ALLOWED_SUFFIXES = (".html",)

#: 面板侧访问前缀（插件路由，core 统一挂 `/api/p/<id>`）
VIEW_URL = "/api/p/valuation/view"
DATA_URL = "/api/p/valuation/data"

#: 超过这个秒数就提示「产物偏旧」（日频，20 小时容差）
STALE_AFTER_S = 20 * 3600

#: 允许缓存但每次强校验 ETag/Last-Modified
NO_CACHE = {"Cache-Control": "no-cache, must-revalidate"}

#: 产物缺失时的提示
REFRESH_HINT = "点页面顶部「刷新数据」重新生成，或跑 夏天-activity/工具/peg/refresh_dashboard.ps1"

#: 前端按钮触发的按需脚本名（白名单键，定义在旧仓 `engine/ops/ops_status.py::MANUAL_SCRIPTS`）
REFRESH_SCRIPT_KEY = "valuation_refresh"

_HTML_DATA_RE = re.compile(r"window\.__DATA__\s*=\s*(\{.*?\});\s*\r?\n", re.S)


def product_dir() -> Path:
    """产物目录。**调用时求值**，不缓存模块级常量——测试可 monkeypatch `paths.SUMMER_TOOLS_DIR`。"""
    return Path(paths.SUMMER_TOOLS_DIR) / "peg" / "output"


def cache_dir() -> Path:
    """历史快照与每日缓存目录（动态求值）。"""
    return Path(paths.SUMMER_TOOLS_DIR) / "peg" / "cache"


def resolve_product(name: str) -> Optional[Path]:
    """把 `/files/{name}` 的 name 解析成产物目录内的真实文件；越界/后缀不符/不存在一律 None。"""
    base = product_dir().resolve()
    try:
        target = (base / name).resolve()
    except (OSError, ValueError):
        return None
    if target == base or base not in target.parents:
        return None
    if target.suffix.lower() not in ALLOWED_SUFFIXES:
        return None
    return target if target.is_file() else None


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _file_response(path: Path) -> FileResponse:
    return FileResponse(path, media_type="text/html; charset=utf-8", headers=NO_CACHE)


def _read_json_dict(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _newest_cache_json() -> Optional[Path]:
    cdir = cache_dir()
    if not cdir.is_dir():
        return None
    cands = [p for p in cdir.glob("peg_data_*.json") if p.is_file()]
    if not cands:
        return None
    cands.sort(key=lambda p: (p.name, p.stat().st_mtime), reverse=True)
    return cands[0]


def load_latest_payload() -> Tuple[Optional[Dict[str, Any]], str]:
    """只读读取最新估值结构化快照：peg_latest.json → cache/peg_data_*.json → HTML __DATA__。"""
    latest = product_dir() / DATA_FILE
    doc = _read_json_dict(latest)
    if doc is not None:
        return doc, DATA_FILE

    cached = _newest_cache_json()
    if cached is not None:
        doc = _read_json_dict(cached)
        if doc is not None:
            return doc, cached.name

    html_path = product_dir() / DASHBOARD_FILE
    if html_path.is_file():
        try:
            txt = html_path.read_text(encoding="utf-8", errors="replace")
            m = _HTML_DATA_RE.search(txt)
            if m:
                doc = json.loads(m.group(1))
                if isinstance(doc, dict):
                    return doc, DASHBOARD_FILE
        except (OSError, ValueError):
            pass

    return None, "missing"


def build_meta() -> Dict[str, Any]:
    """产物元信息。文件不在不抛错——面板要能显示「还没生成」，而不是红屏。"""
    html_path = product_dir() / DASHBOARD_FILE
    json_path = product_dir() / DATA_FILE
    stat_path = html_path if html_path.is_file() else (json_path if json_path.is_file() else None)

    if stat_path is None:
        cached = _newest_cache_json()
        if cached is not None:
            stat_path = cached

    if stat_path is None:
        return {
            "ok": True,
            "available": False,
            "file": DASHBOARD_FILE,
            "dir": str(product_dir()),
            "url": VIEW_URL,
            "data_url": DATA_URL,
            "reason": REFRESH_HINT,
        }

    st = stat_path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    return {
        "ok": True,
        "available": True,
        "file": stat_path.name,
        "dir": str(product_dir()),
        "mtime": int(st.st_mtime),
        "mtime_text": _fmt_ts(st.st_mtime),
        "size": int(st.st_size),
        "age_seconds": int(age),
        "stale": age > STALE_AFTER_S,
        "url": VIEW_URL,
        "data_url": DATA_URL,
        "refresh_script": REFRESH_SCRIPT_KEY,
    }


def register(ctx) -> APIRouter:
    router = APIRouter()

    @router.get("/meta")
    def meta() -> Dict[str, Any]:
        """产物新鲜度。纯 `os.stat`，无 IO 内容读取、无外部依赖。"""
        return build_meta()

    @router.get("/data")
    def data():
        """原生四页估值面板结构化快照（只读）。缺失返回 503 + 刷新提示。"""
        payload, source = load_latest_payload()
        if payload is None:
            return JSONResponse(
                {
                    "error": "peg data missing",
                    "dir": str(product_dir()),
                    "hint": REFRESH_HINT,
                },
                status_code=503,
            )
        return JSONResponse(
            {
                "ok": True,
                "source": source,
                "meta": build_meta(),
                "data": payload,
            },
            headers=NO_CACHE,
        )

    @router.get("/view")
    def view():
        """独立版仪表盘 HTML 原样返回（保留向后兼容）。"""
        path = product_dir() / DASHBOARD_FILE
        if not path.is_file():
            return JSONResponse(
                {
                    "error": "peg output missing",
                    "path": str(path),
                    "hint": REFRESH_HINT,
                },
                status_code=503,
            )
        return _file_response(path)

    @router.get("/files/{name:path}")
    def files(name: str):
        """同目录其他产物（如 `peg_study_report.html`）：只服务 `.html`，越界一律 404。"""
        target = resolve_product(name)
        if target is None:
            raise HTTPException(status_code=404, detail="not found")
        return _file_response(target)

    return router
