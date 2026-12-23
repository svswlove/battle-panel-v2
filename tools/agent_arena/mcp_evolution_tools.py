# -*- coding: utf-8 -*-
"""tools/agent_arena/mcp_evolution_tools.py · 注册自主进化相关 MCP 工具（体检报告 + 招式库状态机）。"""
from __future__ import annotations

from typing import Any, Callable

EVOLUTION_TOOL_NAMES: tuple[str, ...] = (
    "get_my_evolution_report",
    "manage_playbooks",
)


def register_evolution_tools(mcp: Any, run_fn: Callable[..., dict[str, Any]]) -> None:
    """将自主进化体检与招式库工具注册到 FastMCP 实例。"""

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
        client_role: str = "main",
        token: str | None = None,
    ) -> dict[str, Any]:
        """维护席位唯一真理源 playbooks.json（action: list/create/update/promote/retire；含2→3槽上限、Campaign/Live双轨晋级、<5笔硬锁与emergency_reset重置阀）。"""
        return run_fn(
            "manage_playbooks", token, action=action, session_epoch=session_epoch,
            playbook_id=playbook_id, name=name, target_regimes=target_regimes,
            entry_rule=entry_rule, exit_rule=exit_rule, default_risk_r=default_risk_r,
            initial_status=initial_status, target_status=target_status,
            emergency_reset=emergency_reset, reason=reason, source_scope=source_scope,
            client_role=client_role,
        )
