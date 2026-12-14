# -*- coding: utf-8 -*-
"""作战面板 v2 本地只读 MCP 外挂服务（基于 FastMCP，可选挂载至 `/mcp`）。

职责：
1. 将面板核心只读事实能力（大盘、个股快照、多股对比、快讯检索、自选/实盘持仓、Theme v2 校验）
   暴露为标准 MCP 工具，供 Cherry Studio / Claude Desktop / Open WebUI / Cursor 等外部 AI 直连；
2. 全程复用 `app.core.ai_ask` 与 `app.core.themes` 既有只读接口，零额外常驻进程、零生产写操作；
3. 支持两种运行形态：随 8810 挂载在 `/mcp`（Streamable HTTP），或 `python -m app.core.ai_mcp`（stdio）。
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from app.core import ai_ask, real_ledger, stock_extract, themes as theme_store

try:
    from fastmcp import FastMCP
except ImportError:  # pragma: no cover - 缺省依赖时降级不阻断主面板启动
    FastMCP = None  # type: ignore[assignment,misc]

_THEME_L1_TEMPLATE: dict[str, Any] = {
    "schemaVersion": 2,
    "id": "my-custom-theme",
    "name": "自定义暗夜主题",
    "base": "dark",
    "preset": "obsidian",
    "author": "user",
    "version": "1.0.0",
    "badge": "L1 单文件主题",
    "description": "基于 Theme v2 L1 极简模板，仅需填写 4–6 个核心色值。",
    "colors": {
        "bg": "#0e1116",
        "card": "#161b22",
        "fg": "#e6edf3",
        "accent": "#58a6ff",
    },
}


def mcp_status() -> dict[str, Any]:
    return {"enabled": FastMCP is not None, "path": "/mcp"}


def _blind_error() -> dict[str, Any] | None:
    if ai_ask.is_blind_replay():
        return {"ok": False, "error": "sim_blind_blocked", "detail": "双盲训练模式禁止调用 MCP 工具，防剧透历史走势"}
    return None


def _search_news(keyword: str = "", limit: int = 10) -> dict[str, Any]:
    lim = min(max(int(limit or 10), 1), 20)
    kw = str(keyword or "").strip()
    conn = ai_ask._ro_sqlite(ai_ask._news_db_path())
    if conn is None:
        return {"ok": True, "count": 0, "items": [], "detail": "news.db 不可用"}
    try:
        if kw:
            like = f"%{kw}%"
            rows = conn.execute(
                "SELECT r.uid, r.source, r.time_text, r.trade_date, r.title, r.stock_codes, t.usability "
                "FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid "
                "WHERE r.title LIKE ? OR r.content LIKE ? OR r.stock_codes LIKE ? OR r.stock_names LIKE ? "
                "ORDER BY r.source_ts DESC LIMIT ?",
                (like, like, like, like, lim),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT r.uid, r.source, r.time_text, r.trade_date, r.title, r.stock_codes, t.usability "
                "FROM news_raw r LEFT JOIN news_tag t ON t.uid = r.uid "
                "ORDER BY r.source_ts DESC LIMIT ?",
                (lim,),
            ).fetchall()
    except sqlite3.Error as exc:
        return {"ok": False, "error": f"news_query_error: {exc}"}
    finally:
        conn.close()

    holdings = set(ai_ask.get_holding_code6s())
    wl_map = ai_ask._watchlist_map()
    items = []
    for r in rows:
        codes = [c for c in str(r[5] or "").split() if c]
        c6s = [ai_ask._code6(c) for c in codes if ai_ask._code6(c)]
        items.append({
            "uid": r[0],
            "source": r[1] or "",
            "time": r[2] or r[3] or "",
            "title": str(r[4] or "")[:140],
            "usability": r[6] or "",
            "codes": codes[:6],
            "hits_holding": any(c in holdings for c in c6s),
            "hits_watchlist": any(c in wl_map for c in c6s),
        })
    return {"ok": True, "keyword": kw, "count": len(items), "items": items}


def build_mcp_server() -> Any:
    """每次创建独立的 FastMCP 实例（避免多次 create_app 复用同一个 lifespan 任务组）。"""
    if FastMCP is None:
        return None
    mcp = FastMCP("battle-panel")

    @mcp.tool()
    def get_market_overview() -> dict[str, Any]:
        """获取 A 股作战面板大盘全景：AMV 体制、仓位上限、主线 v3 强板块与恐慌广度。"""
        blocked = _blind_error()
        return blocked if blocked else ai_ask.build_market_context()

    @mcp.tool()
    def get_stock_brief(code: str) -> dict[str, Any]:
        """获取单只 A 股/ETF 的只读事实快照：近 20 日量价与均线、F10、v6 评分、DNA 排雷、主线归属、个人持仓及近 5 条快讯。"""
        blocked = _blind_error()
        return blocked if blocked else ai_ask.build_stock_context(code)

    @mcp.tool()
    def compare_stocks(codes: list[str]) -> dict[str, Any]:
        """横向对比 2–8 只股票的趋势量价、板块主线、评分排雷、估值与持仓状态，用于多股 PK 选优。"""
        blocked = _blind_error()
        return blocked if blocked else ai_ask.build_compare_context(codes)

    @mcp.tool()
    def get_news_detail(uid: str = "", keyword: str = "", limit: int = 10) -> dict[str, Any]:
        """查询单条快讯全文（传 uid）或按关键词检索最新快讯（传 keyword），并自动标注是否命中用户持仓/自选。"""
        blocked = _blind_error()
        if blocked:
            return blocked
        if str(uid or "").strip():
            return ai_ask.build_news_context(uid=str(uid).strip())
        return _search_news(keyword=keyword, limit=limit)

    @mcp.tool()
    def get_user_pools() -> dict[str, Any]:
        """只读获取用户的自选股分组/列表，以及只读真实账本中的持仓与近期交割记录。"""
        blocked = _blind_error()
        if blocked:
            return blocked
        groups, items = ai_ask._read_watchlist()
        ledger = real_ledger.get_ledger()
        return {
            "ok": True,
            "watchlist_groups": groups,
            "watchlist_items": items[:200],
            "real_positions": (ledger.get("positions") or []) if isinstance(ledger, dict) else [],
            "recent_trades": ((ledger.get("trades") or [])[:30]) if isinstance(ledger, dict) else [],
        }

    @mcp.tool()
    def validate_panel_theme(theme_json: str = "") -> dict[str, Any]:
        """留空返回 Theme v2 L1 模板与规范；传入 theme.json 文本则按官方 validate_theme 严格校验 WCAG 4.5:1 与红涨绿跌合规性。"""
        raw = str(theme_json or "").strip()
        if not raw:
            return {
                "ok": True,
                "mode": "template",
                "rules": [
                    "仅输出 L1 纯 theme.json，严禁使用内置 id（dark / light / eyecare）",
                    "严守 A 股红涨绿跌（--up 偏红、--down 偏绿）",
                    "正文与卡面/底色 WCAG AA 对比度均须 >= 4.5:1",
                    "用户可将通过校验的 theme.json 打包为 .paneltheme.zip 在设置→主题风格一键导入",
                ],
                "template": _THEME_L1_TEMPLATE,
            }
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            return {"ok": True, "valid": False, "errors": [f"JSON 语法错误：{exc}"], "warnings": []}
        if not isinstance(parsed, dict):
            return {"ok": True, "valid": False, "errors": ["theme.json 顶层必须是 JSON 对象"], "warnings": []}

        validator = theme_store._get_validator()
        raw_id = str(parsed.get("id") or "").strip()
        dir_name = raw_id if theme_store.THEME_SLUG_RE.match(raw_id) else "pack"
        with tempfile.TemporaryDirectory(prefix="panel_theme_val_") as td:
            pack_dir = Path(td) / dir_name
            pack_dir.mkdir(parents=True, exist_ok=True)
            (pack_dir / "theme.json").write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
            rep = validator.validate_pack_dir(pack_dir, allow_builtin_id=False)
            ok_flag = rep.get("ok") if isinstance(rep, dict) else getattr(rep, "ok", False)
            errs = rep.get("errors") if isinstance(rep, dict) else getattr(rep, "errors", [])
            warns = rep.get("warnings") if isinstance(rep, dict) else getattr(rep, "warnings", [])
            return {
                "ok": True,
                "valid": bool(ok_flag),
                "errors": list(errs or []),
                "warnings": list(warns or []),
                "contrast": rep.get("contrast") if isinstance(rep, dict) else None,
                "pack_id": raw_id,
            }

    return mcp


def mount_mcp(app: Any) -> Any | None:
    """将无状态 Streamable HTTP MCP 路由 `/mcp` 挂载到 FastAPI（零重定向、零 OpenAPI 污染）。"""
    mcp = build_mcp_server()
    if mcp is None:
        return None
    mcp_app = mcp.http_app(path="/mcp", stateless_http=True, json_response=True)
    for route in mcp_app.routes:
        app.router.routes.append(route)
    return mcp_app


if __name__ == "__main__":  # pragma: no cover
    srv = build_mcp_server()
    if srv is None:
        raise SystemExit("fastmcp 未安装，请先 pip install fastmcp")
    srv.run()
