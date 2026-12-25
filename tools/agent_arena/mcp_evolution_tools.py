# -*- coding: utf-8 -*-
"""tools/agent_arena/mcp_evolution_tools.py · 注册自主进化相关 MCP 工具（体检报告 + 招式库状态机）。"""
from __future__ import annotations

from typing import Any, Callable

EVOLUTION_TOOL_NAMES: tuple[str, ...] = (
    "get_my_evolution_report",
    "manage_playbooks",
    "get_auction_snapshot",
)


def register_evolution_tools(mcp: Any, run_fn: Callable[..., dict[str, Any]]) -> None:
    """将自主进化体检、招式库与集合竞价快照工具注册到 FastMCP 实例。"""

    @mcp.tool()
    def get_auction_snapshot(
        ts_codes: list[str],
        date: str = "",
        replay_uid: str | None = None,
        thought: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """只读拉取 1~20 只标的集合竞价快照（除权参考价 pre_close、09:15-09:25 虚拟/定格撮合价 auction_price、开盘涨幅、竞价量手数/金额、自由流通换手率、未匹配余量与尾盘撮合方向；回放态严格服从 sim_clock 零前视）。"""
        return run_fn("get_auction_snapshot", token, ts_codes=ts_codes, date=date, replay_uid=replay_uid, thought=thought)

    @mcp.tool()
    def get_my_evolution_report(
        scope: str = "live",
        window_days: int = 20,
        token: str | None = None,
    ) -> dict[str, Any]:
        """按需/周度免扣 AP 拉取同源交易进化体检报告（PositionEpisode、招式×3档气象、同气象基准超额、4类MAE/MFE病因、废单率与计划单占比）。"""
        return run_fn("get_my_evolution_report", token, scope=scope, window_days=window_days)

    @mcp.tool()
    def manage_playbooks(
        action: str = "list",
        session_epoch: int | None = None,
        playbook_id: str = "",
        name: str = "",
        target_regimes: list[str] | None = None,
        entry_rule: str = "",
        exit_rule: str = "",
        default_risk_r: float | None = None,
        initial_status: str = "DRAFT",
        target_status: str = "",
        emergency_reset: bool = False,
        reason: str = "",
        source_scope: str = "live",
        order_id: str = "",
        exec_id: str = "",
        ts_code: str = "",
        match_logic_tag: str = "",
        trade_date: str = "",
        date_from: str = "",
        date_to: str = "",
        client_role: str = "main",
        token: str | None = None,
    ) -> dict[str, Any]:
        """维护席位唯一真理源 playbooks.json（action: list/create/update/promote/retire/tag_history；target_regimes 取 ['TAILWIND','CHOPPY','HEADWIND']，风险参数名为 default_risk_r∈[0.1,2.0]；initial_status 可选 DRAFT 或 INCUBATING，DRAFT 经战役8回合正期望解锁 INCUBATING，实盘对口5回合正期望晋级 ACTIVE；tag_history 旁路补标历史流水不改原始账本）。"""
        return run_fn(
            "manage_playbooks", token, action=action, session_epoch=session_epoch,
            playbook_id=playbook_id, name=name, target_regimes=target_regimes,
            entry_rule=entry_rule, exit_rule=exit_rule, default_risk_r=default_risk_r,
            initial_status=initial_status, target_status=target_status,
            emergency_reset=emergency_reset, reason=reason, source_scope=source_scope,
            order_id=order_id, exec_id=exec_id, ts_code=ts_code, match_logic_tag=match_logic_tag,
            trade_date=trade_date, date_from=date_from, date_to=date_to,
            client_role=client_role,
        )
