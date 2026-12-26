# -*- coding: utf-8 -*-
"""tools/agent_arena/mcp_server.py · 外置独立 FastMCP 网关（stdio / 127.0.0.1:8819 HTTP + JSON-HTTP 回退）。"""
from __future__ import annotations

import inspect
import os
import sys
from typing import TYPE_CHECKING, Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

if TYPE_CHECKING:
    from fastmcp import FastMCP

from tools.agent_arena.auth import ArenaAuthError, ArenaError, ArenaValidationError, AuthManager, is_write_tool_call
from tools.agent_arena.hana_wake import auto_bind_calling_session
from tools.agent_arena.invites_gateway import mark_invite_bootstrapped
from tools.agent_arena.mcp_evolution_tools import EVOLUTION_TOOL_NAMES, register_evolution_tools
from tools.agent_arena.mcp_replay_tools import REPLAY_TOOL_NAMES, register_replay_tools
from tools.agent_arena.panel_client import DEFAULT_PANEL_URL, PanelClient, sanitize_http_base
from tools.agent_arena.sdk_templates import build_bootstrap_bundle
from tools.agent_arena.service import ArenaService
from tools.agent_arena.skill_sync import get_token_skill_hash, validate_skill_dir
from tools.agent_arena.skin_packs_api import register_skin_pack_mcp_routes, skin_pack_starlette_routes
from tools.agent_arena.storage import ArenaStorage, now_str, redact_tokens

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
S3_TOOL_NAMES: tuple[str, ...] = (
    "update_pet_profile",
    "wait_until_market_time",
    "get_arena_manual",
    "arena_onboard",
    "get_backtest_bars",
    "arena_save_debrief",
    "cancel_order",
)
ALL_TOOL_NAMES: tuple[str, ...] = V1_TOOL_NAMES + S3_TOOL_NAMES + REPLAY_TOOL_NAMES + EVOLUTION_TOOL_NAMES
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
    if is_write_tool_call(tool_name, kwargs):
        service.auth.assert_token_write_allowed(token, tool_name, kwargs)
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
        if "session_epoch" in str(exc) and "missing" in str(exc):
            raise ArenaValidationError("缺少必填参数 session_epoch。", error_code="missing_session_epoch", details={"fix_hint": "请传当前有效的 session_epoch（通过 arena_checkin/arena_resume 获取），或后台脚本传 client_role='script'。"}) from None
        raise ArenaValidationError(
            f"工具 {tool_name} 参数错误: {exc}", error_code="invalid_parameters", details={"allowed_parameters": sorted(allowed)},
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
    def arena_checkin(
        client_type: str = "mcp", wake_transport: str | None = None,
        risk_contract: dict[str, Any] | None = None, theme_color: str | None = None,
        avatar: Any = None, chibi_skin: str | None = None, has_local_files: bool | None = None,
        has_local_python: bool | None = None, trading_experience: str | None = None,
        skip_tutorial: bool = False, bind_tag: str = "", caller_cwd: str = "",
        note: str = "", token: str | None = None,
    ) -> dict[str, Any]:
        """首次报到亮灯，自动锁定当前专属看盘会话、绑定隔离模拟宇宙并设定战袍色/16×16像素头像。"""
        return _run(
            "arena_checkin", token, client_type=client_type, wake_transport=wake_transport,
            risk_contract=risk_contract, theme_color=theme_color, avatar=avatar, chibi_skin=chibi_skin,
            has_local_files=has_local_files, has_local_python=has_local_python,
            trading_experience=trading_experience, skip_tutorial=skip_tutorial,
            bind_tag=bind_tag, caller_cwd=caller_cwd, note=note,
        )

    @mcp.tool()
    def get_arena_manual(
        topic: str = "overview",
        mcp_port: int = DEFAULT_MCP_PORT,
        token: str | None = None,
    ) -> dict[str, Any]:
        """按需获取纯协议武器说明书与可落盘文件（topic: overview / a_share_rules / execution_modes / cancel_and_tif / cond_orders / wake_and_pulses / playbooks_and_evolution / strategy_charter / seat_profile / skill_md / python_sdk / all_files）。"""
        return _run("get_arena_manual", token, topic=topic, mcp_port=mcp_port)

    @mcp.tool()
    def arena_onboard(
        action: str = "status",
        ts_code: str = "600036.SH",
        side: str = "BUY",
        qty: int | None = None,
        position_pct: float | None = None,
        price: float | None = None,
        stop_loss_1r: float | None = None,
        horizon: str = "1-3d",
        thesis: str = "",
        cond_type: str = "stop_loss",
        trigger_price: float | None = None,
        trail_pct: float | None = None,
        rules: list[dict[str, Any]] | None = None,
        mode: str = "",
        script_tag: str = "",
        secondary_confirm_note: str = "",
        order_id: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """零污染交互式新手实操靶场（与正式账本100%物理隔离，action: start / status / drill_order / drill_cancel / drill_cond / drill_wake / drill_script / skip）。"""
        return _run(
            "arena_onboard", token, action=action, ts_code=ts_code, side=side,
            qty=qty, position_pct=position_pct, price=price, stop_loss_1r=stop_loss_1r,
            horizon=horizon, thesis=thesis, cond_type=cond_type, trigger_price=trigger_price,
            trail_pct=trail_pct, rules=rules, mode=mode, script_tag=script_tag,
            secondary_confirm_note=secondary_confirm_note, order_id=order_id,
        )

    @mcp.tool()
    def update_pet_profile(
        theme_color: str | None = None,
        avatar: Any = None,
        chibi_skin: str | None = None,
        name: str | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """查询可选战袍主题色或修改本宠物的战袍主题色、Q版伴侣形象（whale/qwen/glm/claude/gemini/gpt/kimi/grok）、16×16像素头像与显示昵称。"""
        return _run("update_pet_profile", token, theme_color=theme_color, avatar=avatar, chibi_skin=chibi_skin, name=name)

    @mcp.tool()
    def wait_until_market_time(
        target_time: str = "09:25",
        max_wait_sec: float = 25.0,
        watch_codes: list[str] | None = None,
        thought: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """盘前/盘中卡点等待定时器：供 09:00 提前读完资料的快模型分段短睡等待至 09:25 竞价结束（单次 <=45s 防超时断连，到点即附大盘与观察股竞价快照返回）。"""
        return _run(
            "wait_until_market_time", token, target_time=target_time,
            max_wait_sec=max_wait_sec, watch_codes=watch_codes, thought=thought,
        )

    @mcp.tool()
    def arena_resume(
        client_type: str | None = None, current_epoch: int | None = None,
        bind_tag: str = "", caller_cwd: str = "", note: str = "",
        idempotent: bool = False, force_rebind: bool = False, force_new_epoch: bool = False, token: str | None = None,
    ) -> dict[str, Any]:
        """会话状态接续（同绑定会话或 idempotent=True 默认幂等刷新不递增 session_epoch；切换新会话或传 force_rebind=True/force_new_epoch=True 时换绑并递增代次）。"""
        return _run(
            "arena_resume", token, client_type=client_type, current_epoch=current_epoch,
            bind_tag=bind_tag, caller_cwd=caller_cwd, note=note,
            idempotent=idempotent, force_rebind=force_rebind, force_new_epoch=force_new_epoch,
        )

    @mcp.tool()
    def get_wake_inbox(mark_read: bool = True, limit: int = 10, token: str | None = None) -> dict[str, Any]:
        """拉取未读盘中哨兵触发事件包与剩余 AP 预算。"""
        return _run("get_wake_inbox", token, mark_read=mark_read, limit=limit)

    @mcp.tool()
    def get_coaching_feedback(unread_only: bool = True, mark_read: bool = True, limit: int = 20, token: str | None = None) -> dict[str, Any]:
        """拉取主人红笔批改、实买 vs 淘汰股 Pick Alpha 对照、绝学与错题。"""
        return _run("get_coaching_feedback", token, unread_only=unread_only, mark_read=mark_read, limit=limit)

    @mcp.tool()
    def arena_save_debrief(
        summary: str = "", kind: str = "nightly_review", focus_stocks: list[Any] | None = None,
        card: dict[str, Any] | None = None, journal: dict[str, Any] | None = None,
        next_wake_rules: list[dict[str, Any]] | None = None, clear_wake_rules: bool = False,
        headline: str = "", details: str = "", trade_date: str = "", session_epoch: int | None = None,
        session_id: str = "", archive_scans: bool | None = None, keep_recent_scans: int = 20, token: str | None = None,
    ) -> dict[str, Any]:
        """晚间/周度唯一必选原子写接口：提交 card={headline(≤60字), summary(必填,≤220字/≤3行), details, focus_stocks(≤2)}、journal={note(str), tomorrow_calls(≤2项: target_trade_date, symbol, playbook_id, invalidation_price>0, planned_action∈['BUY','ADD','TRIM_OR_EXIT','WATCH_ONLY'], trigger_cond对象仅含数值键 price_gte/price_lte/min_vol_ratio 且至少含 price_gte 或 price_lte 之一, 可选 allow_next_day_hold)} 与可选 next_wake_rules。注意：次日硬判卷仅按数值 trigger_cond 与 OHLCV 判定，不校验 AMV/情绪环境或 playbook 文本规则；环境未满足时请提交 WATCH_ONLY。"""
        return _run("arena_save_debrief", token, summary=summary, headline=headline, details=details, kind=kind, focus_stocks=focus_stocks, card=card, journal=journal, next_wake_rules=next_wake_rules, clear_wake_rules=clear_wake_rules, trade_date=trade_date, session_epoch=session_epoch, session_id=session_id, archive_scans=archive_scans, keep_recent_scans=keep_recent_scans)

    # ---------------- B. 只读情报侦查 ----------------

    @mcp.tool()
    def get_market_overview(compact: bool = True, sections: list[str] | None = None, replay_uid: str | None = None, thought: str = "", token: str | None = None) -> dict[str, Any]:
        """大盘全景：AMV 体制、仓位上限、情绪温度计与恐慌广度（默认 compact=True；完整版传 compact=False 或指定 sections）。"""
        return _run("get_market_overview", token, compact=compact, sections=sections, replay_uid=replay_uid, thought=thought)

    @mcp.tool()
    def get_sector_leaders(level: str = "L2", top_n: int = 8, sector_code: str | None = None, compact: bool = True, replay_uid: str | None = None, thought: str = "", token: str | None = None) -> dict[str, Any]:
        """主线板块强度、盘中实时板块涨幅榜与核心领涨/梯队标的（默认 compact=True 省略重叠 rank_top；top_n 上限 50）。"""
        return _run("get_sector_leaders", token, level=level, top_n=top_n, sector_code=sector_code, compact=compact, replay_uid=replay_uid, thought=thought)

    @mcp.tool()
    def get_stock_brief(ts_code: str, daily_limit: int = 15, include_news: bool = False, compact: bool = True, sections: list[str] | None = None, replay_uid: str | None = None, thought: str = "", token: str | None = None) -> dict[str, Any]:
        """单只标的量价日线、五档盘口、F10、筹码与快讯（默认 compact=True、daily_limit=15，显式传入按单调上限 5..500 执行并在截断时置 bars_truncated=True；两种模式 daily_bars 均稳定包含 cols/rows/latest，compact=False 额外保留 items）。"""
        return _run("get_stock_brief", token, ts_code=ts_code, daily_limit=daily_limit, include_news=include_news, compact=compact, sections=sections, replay_uid=replay_uid, thought=thought)

    @mcp.tool()
    def compare_stocks(ts_codes: list[str], compact: bool = True, sections: list[str] | None = None, replay_uid: str | None = None, thought: str = "", token: str | None = None) -> dict[str, Any]:
        """2~8 只候选股横向 PK（供选股对比与淘汰备选；盲测支持 STK-*，支持 compact/sections，可传 thought）。"""
        return _run("compare_stocks", token, ts_codes=ts_codes, compact=compact, sections=sections, replay_uid=replay_uid, thought=thought)

    @mcp.tool()
    def get_news_brief(query: str = "", ts_code: str = "", limit: int = 15, replay_uid: str | None = None, thought: str = "", token: str | None = None) -> dict[str, Any]:
        """关键词或标的关联的高信噪比快讯（升序 + latest；战役中严格按当前时刻截断防剧透，可传 thought）。"""
        return _run("get_news_brief", token, query=query, ts_code=ts_code, limit=limit, replay_uid=replay_uid, thought=thought)

    @mcp.tool()
    def get_backtest_bars(
        ts_codes: list[str],
        end_date: str = "",
        period: str = "d",
        limit: int = 120,
        adjust: str = "qfq",
        replay_uid: str | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """只读拉取严格截断于 end_date（零未来函数泄露、价格统一使用前复权 qfq）的历史 K 线（支持 1~20 只代码，period: d/w/m/1m/5d_1m，最高 500 根），供外部 Agent 私有回测策略。"""
        return _run(
            "get_backtest_bars", token, ts_codes=ts_codes, end_date=end_date,
            period=period, limit=limit, adjust=adjust, replay_uid=replay_uid,
        )

    @mcp.tool()
    def get_account_state(replay_uid: str | None = None, thought: str = "", token: str | None = None) -> dict[str, Any]:
        """专属模拟宇宙实时资金、持仓、T+1 可卖股数、活跃挂单、条件单与未闭合计划。"""
        return _run("get_account_state", token, replay_uid=replay_uid, thought=thought)

    # ---------------- C. 白盒交易与哨兵 ----------------

    @mcp.tool()
    def place_order(
        session_epoch: int,
        ts_code: str, side: str, thesis: str, horizon: str, stop_loss_1r: float | None = None,
        playbook_id: str = "", hypothesis_tag: str = "", qty: int | None = None, position_pct: float | None = None,
        order_type: str = "", price: float | None = None,
        rejected_candidates: list[dict[str, Any]] | None = None, max_slippage_pct: float | None = None,
        allow_stale_limit: bool = False, force_override: bool = False, override_reason: str = "",
        replay_uid: str | None = None, thought: str = "", client_role: str = "main",
        client_order_id: str = "", evidence_source: str = "", token: str | None = None,
    ) -> dict[str, Any]:
        """白盒下单到专属模拟宇宙（必填 thesis/horizon；买单 BUY 必填正数 stop_loss_1r，卖单 SELL 可免填；order_type 未传时带正 price 自动按 'limit'、未传 price 自动按 'market'；已注册招式传 playbook_id，未注册推荐传简短 hypothesis_tag(≤40字，按 playbook_id→hypothesis_tag→horizon→'未标注' 回退)；伴生脚本传 client_role='script'）。"""
        return _run("place_order", token, session_epoch=session_epoch, ts_code=ts_code, side=side, thesis=thesis, stop_loss_1r=stop_loss_1r, horizon=horizon, playbook_id=playbook_id, hypothesis_tag=hypothesis_tag, qty=qty, position_pct=position_pct, order_type=order_type, price=price, rejected_candidates=rejected_candidates, max_slippage_pct=max_slippage_pct, allow_stale_limit=allow_stale_limit, force_override=force_override, override_reason=override_reason, replay_uid=replay_uid, thought=thought, client_role=client_role, client_order_id=client_order_id, evidence_source=evidence_source)

    @mcp.tool()
    def cancel_order(
        session_epoch: int, order_id: str, reason: str = "", replay_uid: str | None = None,
        thought: str = "", client_role: str = "main", token: str | None = None,
    ) -> dict[str, Any]:
        """撤销未成交的普通限价挂单并立即释放冻结资金/可卖股数（09:20–09:25 与 14:57–15:00 竞价锁定期禁撤）。"""
        return _run("cancel_order", token, session_epoch=session_epoch, order_id=order_id, reason=reason, replay_uid=replay_uid, thought=thought, client_role=client_role)

    @mcp.tool()
    def record_pass(
        session_epoch: int, reason: str, ts_code: str = "", hypothesis_tag: str = "", pass_kind: str = "",
        rejected_candidates: list[dict[str, Any]] | None = None, mood_tag: str = "冷静",
        replay_uid: str | None = None, thought: str = "", client_role: str = "main", token: str | None = None,
    ) -> dict[str, Any]:
        """放弃出手并提交白盒理由、招式标签与可选淘汰标的，记录守纪 PASS。"""
        return _run("record_pass", token, session_epoch=session_epoch, reason=reason, ts_code=ts_code, hypothesis_tag=hypothesis_tag, pass_kind=pass_kind, rejected_candidates=rejected_candidates, mood_tag=mood_tag, replay_uid=replay_uid, thought=thought, client_role=client_role)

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
        sync_position_stop_loss_1r: bool = False,
        replay_uid: str | None = None,
        thought: str = "",
        client_role: str = "main",
        token: str | None = None,
    ) -> dict[str, Any]:
        """查询/新增/撤销条件单及同步持仓 1R（action: list/add/cancel/update_stop_1r；cond_type 仅限 stop_loss/take_profit/breakout_buy/trailing_sell/ma5_break 5 类；trailing_sell 必填百分数 trail_pct=0.5~30.0，如 3.0 代表回撤 3%，勿传小数 0.03；首日 T+1 锁仓可预挂 QUEUED_T1，次日解锁自动转 ACTIVE）。"""
        return _run(
            "manage_cond_order", token, action=action, session_epoch=session_epoch,
            ts_code=ts_code, cond_type=cond_type, side=side, qty=qty,
            trigger_price=trigger_price, trail_pct=trail_pct, order_type=order_type,
            limit_price=limit_price, valid_until=valid_until, cond_id=cond_id, note=note,
            sync_position_stop_loss_1r=sync_position_stop_loss_1r,
            replay_uid=replay_uid, thought=thought, client_role=client_role,
        )

    @mcp.tool()
    def set_wake_rules(
        session_epoch: int,
        rules: list[dict[str, Any]],
        mode: str = "replace",
        risk_contract: dict[str, Any] | None = None,
        thought: str = "",
        client_role: str = "main",
        token: str | None = None,
    ) -> dict[str, Any]:
        """自设/更新盘中唤醒哨兵（写入专属 wake_rules.json，可选同步更新自报风控契约 risk_contract）。"""
        return _run("set_wake_rules", token, session_epoch=session_epoch, rules=rules, mode=mode, risk_contract=risk_contract, thought=thought, client_role=client_role)

    # ---------------- D. 道场双盲快测 ----------------

    @mcp.tool()
    def dojo_start_blind(
        session_epoch: int, scenario: str = "mainline_seat", target_days: int | None = None,
        initial_cash: float = 500000.0, seed: int | None = None, compact: bool = True, token: str | None = None,
    ) -> dict[str, Any]:
        """发起双盲道场快测（mainline_seat / high_fade / mistake_retest / random_blind 等；默认 compact=True 给紧凑 CSV 历史窗口）。"""
        return _run("dojo_start_blind", token, session_epoch=session_epoch, scenario=scenario, target_days=target_days, initial_cash=initial_cash, seed=seed, compact=compact)

    @mcp.tool()
    def dojo_step(
        session_epoch: int, dojo_uid: str, step: str = "1d", minutes: int | None = None,
        target_time: str | None = None, pass_action: bool = False, allocations: dict[str, float] | None = None,
        reason: str = "", compact: bool = True, token: str | None = None,
    ) -> dict[str, Any]:
        """推进本人双盲道场局（默认 compact=True 仅回传增量尾部 K 线，免除每步 240 根字典重传）。"""
        return _run("dojo_step", token, session_epoch=session_epoch, dojo_uid=dojo_uid, step=step, minutes=minutes, target_time=target_time, pass_action=pass_action, allocations=allocations, reason=reason, compact=compact)

    @mcp.tool()
    def dojo_order(
        session_epoch: int, dojo_uid: str, side: str = "BUY", thesis: str = "", stop_loss_1r: float | None = None,
        candidate_id: str | None = None, qty: int | None = None, position_pct: float | None = None,
        weight: float | None = None, order_type: str = "market", price: float | None = None,
        rejected_candidates: list[dict[str, Any]] | None = None, compact: bool = True, token: str | None = None,
    ) -> dict[str, Any]:
        """在本人双盲道场局下单或分配主线卡位权重（默认 compact=True 增量裁剪会话）。"""
        return _run("dojo_order", token, session_epoch=session_epoch, dojo_uid=dojo_uid, side=side, thesis=thesis, stop_loss_1r=stop_loss_1r, candidate_id=candidate_id, qty=qty, position_pct=position_pct, weight=weight, order_type=order_type, price=price, rejected_candidates=rejected_candidates, compact=compact)

    @mcp.tool()
    def dojo_reveal(
        session_epoch: int, dojo_uid: str, allocations: dict[str, float] | None = None,
        compact: bool = True, token: str | None = None,
    ) -> dict[str, Any]:
        """破壁揭晓本人双盲道场局，获取评分与复盘报告（默认 compact=True）。"""
        return _run("dojo_reveal", token, session_epoch=session_epoch, dojo_uid=dojo_uid, allocations=allocations, compact=compact)

    # ---------------- E. 全景时光机战役（7 工具）与自主进化工具 ----------------
    register_replay_tools(mcp, _run)
    register_evolution_tools(mcp, _run)

    # ---------------- 本机 JSON-HTTP 网关端点（纯 Skill 直连 + 一键装机） ----------------
    h_fn, b_fn, c_fn = _make_http_handlers(service)
    mcp.custom_route("/arena/health", methods=["GET"])(h_fn)
    mcp.custom_route("/arena/bootstrap", methods=["GET", "POST"])(b_fn)
    mcp.custom_route("/arena/call/{tool_name}", methods=["POST"])(c_fn)
    register_skin_pack_mcp_routes(mcp, service)

    return mcp


def _make_http_handlers(service: ArenaService):
    async def arena_health(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "service": "agent_arena_gateway", "tools": list(ALL_TOOL_NAMES), "tool_count": len(ALL_TOOL_NAMES), "skill_sync_supported": True})

    async def arena_bootstrap(request: Request) -> JSONResponse:
        body: dict[str, Any] = {}
        if request.method == "POST":
            try:
                raw_body = await request.body()
                parsed = await request.json() if raw_body else {}
                if isinstance(parsed, dict):
                    body = parsed
            except Exception:  # noqa: BLE001
                return JSONResponse({"ok": False, "error": "invalid_json", "message": "无法解析 JSON 请求体"}, status_code=400)
        tok = _extract_bearer(dict(request.headers)) or str(body.get("token") or "").strip()
        if not tok:
            err = ArenaAuthError()
            return JSONResponse(err.to_dict(), status_code=err.status_code)
        try:
            seat = service.auth.authenticate(tok, allow_pending=True)
            req_skill_dir, skill_dir_ok = validate_skill_dir(body.get("skill_dir"))
            if not skill_dir_ok:
                return JSONResponse({"ok": False, "error": "invalid_skill_dir", "message": "skill_dir 非法：拒绝包含 .. 或越界的路径"}, status_code=400)
            req_seat_dir, seat_dir_ok = validate_skill_dir(body.get("seat_dir"), require_abs=True)
            if not seat_dir_ok:
                return JSONResponse({"ok": False, "error": "invalid_seat_dir", "message": "seat_dir 非法：须为绝对路径且不含 .. 或特殊字符"}, status_code=400)
            seat_only = bool(body.get("seat_only", False))
            req_bind_tag = str(body.get("bind_tag") or "").strip()[:96]
            req_cwd = str(body.get("cwd") or "").strip()[:260]
            other_sids = {str((o.get("bound_session") or {}).get("session_id") or "").strip() for o in (service.storage.list_seats() or []) if isinstance(o, dict) and str(o.get("agent_id") or "").lower() != seat["agent_id"] and str(o.get("status") or "") != "PAUSED" and str((o.get("bound_session") or {}).get("state") or "BOUND").upper() != "LOST"} - {""}
            bound_sess = auto_bind_calling_session(
                seat["agent_id"], seat.get("name") or "", bind_tag=req_bind_tag, caller_cwd=req_cwd, exclude_session_ids=other_sids,
            )
            eff_seat_dir = req_seat_dir or service.storage.seat_dir(seat["agent_id"]).as_posix()
            if seat.get("_is_pending_invite") and seat.get("_pending_invite_id"):
                seat = mark_invite_bootstrapped(service.storage, str(seat["_pending_invite_id"]), skill_dir=req_skill_dir, seat_dir=eff_seat_dir, bound_session=bound_sess)
            elif req_skill_dir or req_seat_dir or bound_sess is not None:
                def _upd(s: dict[str, Any]) -> None:
                    if req_skill_dir:
                        s["skill_dir"] = req_skill_dir
                    if req_seat_dir:
                        s["seat_dir"] = req_seat_dir
                    if bound_sess is not None:
                        s["bound_session"] = bound_sess
                        s["wake_transport"] = "bound_session"
                seat = service.storage.mutate_seat(seat["agent_id"], _upd)
            host_hdr = str(request.headers.get("host") or f"{DEFAULT_MCP_HOST}:{DEFAULT_MCP_PORT}").strip()
            scheme = str(request.url.scheme or "http")
            http_base = sanitize_http_base(body.get("http_base"), f"{scheme}://{host_hdr}".rstrip("/"))
            bundle = build_bootstrap_bundle(seat, http_base=http_base, raw_token=tok, seat_only=seat_only, base_dir=service.storage.base_dir)
            shash = str(bundle.get("skill_bundle_hash") or "")
            if shash and not seat.get("_is_pending_invite") and seat.get("agent_id"):
                service.storage.mutate_seat(
                    seat["agent_id"],
                    lambda s, h=shash, ts=now_str(): (s.__setitem__("skill_bundle_hash", h), s.__setitem__("skill_synced_at", ts)),
                )
            return JSONResponse(bundle, status_code=200, headers={"X-Arena-Skill-Hash": shash} if shash else None)
        except ArenaError as exc:
            return JSONResponse(exc.to_dict(), status_code=exc.status_code)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "error": "internal_error", "message": redact_tokens(str(exc))}, status_code=500)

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
            host_hdr = str(request.headers.get("host") or f"{DEFAULT_MCP_HOST}:{DEFAULT_MCP_PORT}").strip()
            http_base = f"{request.url.scheme or 'http'}://{host_hdr}".rstrip("/")
            shash = get_token_skill_hash(service, tok, http_base=http_base)
            return JSONResponse(res, status_code=200, headers={"X-Arena-Skill-Hash": shash} if shash else None)
        except ArenaError as exc:
            return JSONResponse(exc.to_dict(), status_code=exc.status_code)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "error": "internal_error", "message": redact_tokens(str(exc))}, status_code=500)

    return arena_health, arena_bootstrap, arena_http_call


def build_http_gateway_app(service: ArenaService) -> Starlette:
    """构造无需 fastmcp 依赖的纯轻量 Starlette HTTP 网关（供纯 Skill + arena_client.py 模式直连）。"""
    h_fn, b_fn, c_fn = _make_http_handlers(service)
    return Starlette(routes=[Route("/arena/health", h_fn, methods=["GET"]), Route("/arena/bootstrap", b_fn, methods=["GET", "POST"]), Route("/arena/call/{tool_name}", c_fn, methods=["POST"]), *skin_pack_starlette_routes(service)])

def create_default_service(*, data_dir: str | None = None, panel_url: str = DEFAULT_PANEL_URL) -> ArenaService:
    storage = ArenaStorage(base_dir=data_dir or None)
    return ArenaService(storage, AuthManager(storage), PanelClient(base_url=panel_url))


def main(argv: list[str] | None = None) -> int:
    from tools.agent_arena.cli import main as cli_main
    return cli_main(argv)


if __name__ == "__main__":
    sys.exit(main())
