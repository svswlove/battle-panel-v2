# -*- coding: utf-8 -*-
"""tools/agent_arena/mcp_server.py · 外置独立 FastMCP 网关（stdio / 127.0.0.1:8819 HTTP + JSON-HTTP 回退）。"""
from __future__ import annotations

import inspect
import os
import sys
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse

if TYPE_CHECKING:
    from fastmcp import FastMCP

from tools.agent_arena.auth import ArenaAuthError, ArenaError, ArenaValidationError, AuthManager
from tools.agent_arena.mcp_replay_tools import REPLAY_TOOL_NAMES, register_replay_tools
from tools.agent_arena.panel_client import DEFAULT_PANEL_URL, PanelClient
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage, redact_tokens

DEFAULT_MCP_HOST = "127.0.0.1"
DEFAULT_MCP_PORT = 8819
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})

V1_TOOL_NAMES: tuple[str, ...] = (
    "arena_checkin",
    "arena_resume",
    "get_wake_inbox",
    "get_coaching_feedback",
    "get_market_overview",
    "get_sector_leaders",
    "get_stock_brief",
    "compare_stocks",
    "get_news_brief",
    "get_account_state",
    "place_order",
    "record_pass",
    "manage_cond_order",
    "set_wake_rules",
    "dojo_start_blind",
    "dojo_step",
    "dojo_order",
    "dojo_reveal",
)
ALL_TOOL_NAMES: tuple[str, ...] = V1_TOOL_NAMES + REPLAY_TOOL_NAMES
_INTERNAL_OP_ARGS: frozenset[str] = frozenset({"self", "storage", "auth", "panel", "tracer", "seat", "token"})


def assert_loopback_host(host: str) -> str:
    clean = str(host or "").strip().lower()
    if clean not in LOOPBACK_HOSTS:
        raise ValueError(f"安全红线：Agent Arena MCP 网关仅允许绑定本机回环地址 {sorted(LOOPBACK_HOSTS)}，拒绝 {host!r}")
    return clean


def _extract_bearer(headers: dict[str, str]) -> str:
    lower = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    auth = lower.get("authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return lower.get("x-arena-token", "").strip()


def _resolve_token(explicit_token: str | None, default_token: str | None) -> str:
    if explicit_token and str(explicit_token).strip():
        return str(explicit_token).strip()
    try:
        from fastmcp.server.dependencies import get_http_headers  # noqa: PLC0415

        hdrs = get_http_headers(include_all=True) or {}
        if tok := _extract_bearer(hdrs):
            return tok
    except Exception:  # noqa: BLE001
        pass
    if default_token and str(default_token).strip():
        return str(default_token).strip()
    return os.environ.get("ARENA_TOKEN", "").strip()


def _allowed_tool_params(service: ArenaService, tool_name: str) -> set[str]:
    delegates = getattr(service, "TOOL_DELEGATES", {}) or {}
    target_fn = delegates.get(tool_name) or getattr(service, tool_name)
    sig = inspect.signature(target_fn)
    return {
        name for name, p in sig.parameters.items()
        if name not in _INTERNAL_OP_ARGS and p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
    }


def dispatch_tool_call(service: ArenaService, tool_name: str, token: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    if tool_name not in ALL_TOOL_NAMES:
        raise ArenaError(f"未知工具: {tool_name}", status_code=404, error_code="unknown_tool")
    allowed = _allowed_tool_params(service, tool_name)
    raw_kw = dict(kwargs or {})
    raw_kw.pop("token", None)
    unknown = sorted(k for k in raw_kw if k not in allowed)
    if unknown:
        raise ArenaValidationError(
            f"工具 {tool_name} 收到未知参数: {', '.join(unknown)}（允许参数: {', '.join(sorted(allowed)) or '无'}）",
            error_code="unknown_parameter",
            details={"unknown_parameters": unknown, "allowed_parameters": sorted(allowed)},
        )
    fn = getattr(service, tool_name)
    try:
        return fn(token, **raw_kw)
    except TypeError as exc:
        raise ArenaValidationError(
            f"工具 {tool_name} 参数错误: {exc}",
            error_code="invalid_parameters",
            details={"allowed_parameters": sorted(allowed)},
        ) from None


def build_mcp_server(service: ArenaService, *, default_token: str | None = None) -> "FastMCP":
    """构造挂载全部 18 个 V1 MCP 工具与 /arena/* 本机回退路由的 FastMCP 实例。"""
    from fastmcp import FastMCP  # noqa: PLC0415

    mcp = FastMCP(
        name="agent-arena",
        instructions="panel-v2 Agent Arena 外置独立白盒竞技场网关（仅限 127.0.0.1 本机访问）。",
    )

    def _run(tool_name: str, token: str | None, **kwargs: Any) -> dict[str, Any]:
        try:
            tok = _resolve_token(token, default_token)
            return dispatch_tool_call(service, tool_name, tok, kwargs)
        except ArenaError as exc:
            return exc.to_dict()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": "internal_error", "status_code": 500, "message": redact_tokens(str(exc))}

    # ---------------- A. 生命周期与灵魂 ----------------

    @mcp.tool()
    def arena_checkin(client_type: str = "mcp", wake_transport: str | None = None, note: str = "", token: str | None = None) -> dict[str, Any]:
        """首次报到亮灯，绑定隔离模拟宇宙并返回初始 session_epoch 与赛场规则。"""
        return _run("arena_checkin", token, client_type=client_type, wake_transport=wake_transport, note=note)

    @mcp.tool()
    def arena_resume(client_type: str | None = None, note: str = "", token: str | None = None) -> dict[str, Any]:
        """跨会话或上下文压缩后灵魂重装：递增 session_epoch 并返回 <=1500 tokens 完整状态胶囊。"""
        return _run("arena_resume", token, client_type=client_type, note=note)

    @mcp.tool()
    def get_wake_inbox(mark_read: bool = True, limit: int = 10, token: str | None = None) -> dict[str, Any]:
        """拉取未读盘中哨兵触发事件包与剩余 AP 预算。"""
        return _run("get_wake_inbox", token, mark_read=mark_read, limit=limit)

    @mcp.tool()
    def get_coaching_feedback(unread_only: bool = True, mark_read: bool = True, limit: int = 20, token: str | None = None) -> dict[str, Any]:
        """拉取主人红笔批改、实买 vs 淘汰股 Pick Alpha 对照、绝学与错题。"""
        return _run("get_coaching_feedback", token, unread_only=unread_only, mark_read=mark_read, limit=limit)

    # ---------------- B. 只读情报侦查 ----------------

    @mcp.tool()
    def get_market_overview(replay_uid: str | None = None, token: str | None = None) -> dict[str, Any]:
        """大盘全景：AMV 体制、仓位上限、情绪温度计与恐慌广度（升序 + latest；战役中自动防剧透）。"""
        return _run("get_market_overview", token, replay_uid=replay_uid)

    @mcp.tool()
    def get_sector_leaders(level: str = "L2", top_n: int = 8, sector_code: str | None = None, replay_uid: str | None = None, token: str | None = None) -> dict[str, Any]:
        """主线板块强度与核心领涨/梯队标的（战役中自动防剧透）。"""
        return _run("get_sector_leaders", token, level=level, top_n=top_n, sector_code=sector_code, replay_uid=replay_uid)

    @mcp.tool()
    def get_stock_brief(ts_code: str, daily_limit: int = 60, include_news: bool = True, replay_uid: str | None = None, token: str | None = None) -> dict[str, Any]:
        """单只标的量价日线（全流派放开，最高支持 500 根，升序+latest）、五档盘口与逐笔、完整 F10、筹码与关联快讯（盲测支持 STK-*）。"""
        return _run("get_stock_brief", token, ts_code=ts_code, daily_limit=daily_limit, include_news=include_news, replay_uid=replay_uid)

    @mcp.tool()
    def compare_stocks(ts_codes: list[str], replay_uid: str | None = None, token: str | None = None) -> dict[str, Any]:
        """2~8 只候选股横向 PK（供选股对比与淘汰备选；盲测支持 STK-*）。"""
        return _run("compare_stocks", token, ts_codes=ts_codes, replay_uid=replay_uid)

    @mcp.tool()
    def get_news_brief(query: str = "", ts_code: str = "", limit: int = 15, replay_uid: str | None = None, token: str | None = None) -> dict[str, Any]:
        """关键词或标的关联的高信噪比快讯（升序 + latest；战役中严格按当前时刻截断防剧透）。"""
        return _run("get_news_brief", token, query=query, ts_code=ts_code, limit=limit, replay_uid=replay_uid)

    @mcp.tool()
    def get_account_state(replay_uid: str | None = None, token: str | None = None) -> dict[str, Any]:
        """专属模拟宇宙实时资金、持仓、T+1 可卖股数、活跃挂单、条件单与未闭合计划。"""
        return _run("get_account_state", token, replay_uid=replay_uid)

    # ---------------- C. 白盒交易与哨兵 ----------------

    @mcp.tool()
    def place_order(
        session_epoch: int,
        ts_code: str,
        side: str,
        thesis: str,
        stop_loss_1r: float,
        horizon: str,
        qty: int | None = None,
        position_pct: float | None = None,
        order_type: str = "limit",
        price: float | None = None,
        rejected_candidates: list[dict[str, Any]] | None = None,
        max_slippage_pct: float | None = None,
        allow_stale_limit: bool = False,
        force_override: bool = False,
        override_reason: str = "",
        replay_uid: str | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """白盒下单到专属模拟宇宙（必填 thesis/stop_loss_1r/horizon/session_epoch，买单必填 rejected_candidates；position_pct 为 0~1 小数如 0.2 表示 20% 仓位）。"""
        return _run(
            "place_order", token, session_epoch=session_epoch, ts_code=ts_code, side=side,
            thesis=thesis, stop_loss_1r=stop_loss_1r, horizon=horizon, qty=qty,
            position_pct=position_pct, order_type=order_type, price=price,
            rejected_candidates=rejected_candidates, max_slippage_pct=max_slippage_pct,
            allow_stale_limit=allow_stale_limit, force_override=force_override,
            override_reason=override_reason, replay_uid=replay_uid,
        )

    @mcp.tool()
    def record_pass(
        session_epoch: int,
        reason: str,
        ts_code: str = "",
        rejected_candidates: list[dict[str, Any]] | None = None,
        mood_tag: str = "冷静",
        replay_uid: str | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """放弃出手并提交白盒理由与淘汰标的，记录守纪 PASS。"""
        return _run(
            "record_pass", token, session_epoch=session_epoch, reason=reason,
            ts_code=ts_code, rejected_candidates=rejected_candidates, mood_tag=mood_tag,
            replay_uid=replay_uid,
        )

    @mcp.tool()
    def manage_cond_order(
        action: str,
        session_epoch: int | None = None,
        ts_code: str = "",
        cond_type: str = "stop_loss",
        side: str | None = None,
        qty: int = 0,
        trigger_price: float | None = None,
        trail_pct: float | None = None,
        order_type: str = "market",
        limit_price: float | None = None,
        valid_until: str | None = None,
        cond_id: str = "",
        note: str = "",
        replay_uid: str | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """查询/新增/撤销 sim 本地条件单（0-Token 快反射止损/止盈层）。"""
        return _run(
            "manage_cond_order", token, action=action, session_epoch=session_epoch,
            ts_code=ts_code, cond_type=cond_type, side=side, qty=qty,
            trigger_price=trigger_price, trail_pct=trail_pct, order_type=order_type,
            limit_price=limit_price, valid_until=valid_until, cond_id=cond_id, note=note,
            replay_uid=replay_uid,
        )

    @mcp.tool()
    def set_wake_rules(
        session_epoch: int,
        rules: list[dict[str, Any]],
        mode: str = "replace",
        token: str | None = None,
    ) -> dict[str, Any]:
        """自设/更新盘中唤醒哨兵（写入专属 wake_rules.json，不碰生产 alert）。"""
        return _run("set_wake_rules", token, session_epoch=session_epoch, rules=rules, mode=mode)

    # ---------------- D. 道场双盲快测 ----------------

    @mcp.tool()
    def dojo_start_blind(
        session_epoch: int,
        scenario: str = "mainline_seat",
        target_days: int | None = None,
        initial_cash: float = 100000.0,
        seed: int | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """发起双盲道场快测（mainline_seat / high_fade / mistake_retest / random_blind 等）。"""
        return _run(
            "dojo_start_blind", token, session_epoch=session_epoch, scenario=scenario,
            target_days=target_days, initial_cash=initial_cash, seed=seed,
        )

    @mcp.tool()
    def dojo_step(
        session_epoch: int,
        dojo_uid: str,
        step: str = "1d",
        minutes: int | None = None,
        target_time: str | None = None,
        pass_action: bool = False,
        allocations: dict[str, float] | None = None,
        reason: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """推进本人双盲道场局（支持 PASS 空仓或主线多票快进）。"""
        return _run(
            "dojo_step", token, session_epoch=session_epoch, dojo_uid=dojo_uid, step=step,
            minutes=minutes, target_time=target_time, pass_action=pass_action,
            allocations=allocations, reason=reason,
        )

    @mcp.tool()
    def dojo_order(
        session_epoch: int,
        dojo_uid: str,
        side: str = "BUY",
        thesis: str = "",
        stop_loss_1r: float | None = None,
        candidate_id: str | None = None,
        qty: int | None = None,
        position_pct: float | None = None,
        weight: float | None = None,
        order_type: str = "market",
        price: float | None = None,
        rejected_candidates: list[dict[str, Any]] | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """在本人双盲道场局下单或分配主线卡位权重。"""
        return _run(
            "dojo_order", token, session_epoch=session_epoch, dojo_uid=dojo_uid, side=side,
            thesis=thesis, stop_loss_1r=stop_loss_1r, candidate_id=candidate_id, qty=qty,
            position_pct=position_pct, weight=weight, order_type=order_type, price=price,
            rejected_candidates=rejected_candidates,
        )

    @mcp.tool()
    def dojo_reveal(
        session_epoch: int,
        dojo_uid: str,
        allocations: dict[str, float] | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """破壁揭晓本人双盲道场局，获取评分与复盘报告。"""
        return _run("dojo_reveal", token, session_epoch=session_epoch, dojo_uid=dojo_uid, allocations=allocations)

    # ---------------- E. 全景时光机战役（7 工具） ----------------
    register_replay_tools(mcp, _run)

    # ---------------- 本机 JSON-HTTP 回退端点（非原生 MCP 客户端直连） ----------------

    @mcp.custom_route("/arena/health", methods=["GET"])
    async def arena_health(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "service": "agent_arena_mcp", "tools": list(ALL_TOOL_NAMES), "tool_count": len(ALL_TOOL_NAMES)})

    @mcp.custom_route("/arena/call/{tool_name}", methods=["POST"])
    async def arena_http_call(request: Request) -> JSONResponse:
        tool_name = str(request.path_params.get("tool_name") or "").strip()
        try:
            raw_body = await request.body()
            body = await request.json() if raw_body else {}
            if not isinstance(body, dict):
                return JSONResponse({"ok": False, "error": "invalid_json", "message": "请求体必须为 JSON 对象"}, status_code=400)
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "error": "invalid_json", "message": "无法解析 JSON 请求体"}, status_code=400)
        tok = _extract_bearer(dict(request.headers)) or str(body.pop("token", "") or "").strip()
        if not tok:
            err = ArenaAuthError()
            return JSONResponse(err.to_dict(), status_code=err.status_code)
        try:
            res = dispatch_tool_call(service, tool_name, tok, body)
            return JSONResponse(res, status_code=200)
        except ArenaError as exc:
            return JSONResponse(exc.to_dict(), status_code=exc.status_code)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "error": "internal_error", "message": redact_tokens(str(exc))}, status_code=500)

    return mcp


def create_default_service(*, data_dir: str | None = None, panel_url: str = DEFAULT_PANEL_URL) -> ArenaService:
    storage = ArenaStorage(base_dir=data_dir or None)
    auth = AuthManager(storage)
    panel = PanelClient(base_url=panel_url)
    return ArenaService(storage, auth, panel)


def main(argv: list[str] | None = None) -> int:
    from tools.agent_arena.cli import main as cli_main
    return cli_main(argv)


if __name__ == "__main__":
    sys.exit(main())
