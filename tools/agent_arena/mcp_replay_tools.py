# -*- coding: utf-8 -*-
"""tools/agent_arena/mcp_replay_tools.py · 注册 7 个全景时光机战役 MCP 工具。"""
from __future__ import annotations

from typing import Any, Callable

REPLAY_TOOL_NAMES: tuple[str, ...] = (
    "replay_list_presets",
    "replay_start",
    "replay_step",
    "replay_jump_anomaly",
    "replay_reveal",
    "replay_next_day",
    "replay_stop",
)


def register_replay_tools(mcp: Any, run_fn: Callable[..., dict[str, Any]]) -> None:
    """将 7 个全景时光机战役工具注册到 FastMCP 实例。"""

    @mcp.tool()
    def replay_list_presets(token: str | None = None) -> dict[str, Any]:
        """查询可用的全景时光机战役预设（满血 20 日 / 65 日战役）与数据时间窗口。"""
        return run_fn("replay_list_presets", token)

    @mcp.tool()
    def replay_start(
        session_epoch: int,
        start_date: str = "",
        preset_id: str = "",
        campaign_days: int = 5,
        initial_cash: float = 500000.0,
        name: str = "",
        watchlist: list[str] | None = None,
        blind_mode: bool = False,
        strict_date: bool = False,
        focus_codes: list[str] | None = None,
        compact: bool = True,
        include_pulse: bool = True,
        thought: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """开启独立全景时光机战役（恒传 set_active=False；默认内联 pulse 盘前气象/Top3主线/焦点盘口并精简 session；支持 focus_codes、blind_mode 与 thought）。"""
        return run_fn(
            "replay_start", token, session_epoch=session_epoch, start_date=start_date,
            preset_id=preset_id, campaign_days=campaign_days, initial_cash=initial_cash,
            name=name, watchlist=watchlist, blind_mode=blind_mode, strict_date=strict_date,
            focus_codes=focus_codes, compact=compact, include_pulse=include_pulse, thought=thought,
        )

    @mcp.tool()
    def replay_step(
        session_epoch: int,
        replay_uid: str = "",
        minutes: int | None = None,
        step: str | None = None,
        target_time: str | None = None,
        ignore_breakpoints: bool = False,
        auto_pause: bool = True,
        focus_codes: list[str] | None = None,
        compact: bool = True,
        include_pulse: bool = True,
        thought: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """推进全景战役时钟并一步内联 pulse（大盘气象+Top3主线+持仓/focus_codes 盘口，最多6只；支持盲测 STK-* 代号与 ≤45 字 thought 直播气泡）。"""
        return run_fn(
            "replay_step", token, session_epoch=session_epoch, replay_uid=replay_uid,
            minutes=minutes, step=step, target_time=target_time,
            ignore_breakpoints=ignore_breakpoints, auto_pause=auto_pause,
            focus_codes=focus_codes, compact=compact, include_pulse=include_pulse, thought=thought,
        )

    @mcp.tool()
    def replay_jump_anomaly(
        session_epoch: int,
        replay_uid: str = "",
        amp_pct: float = 1.5,
        vol_mult: float = 3.0,
        focus_codes: list[str] | None = None,
        compact: bool = True,
        include_pulse: bool = True,
        thought: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """一键跳转到当日下一个盘中异动/脉冲/炸板/快讯断点并内联 pulse（自动纳入异动标的与 focus_codes，可传 thought）。"""
        return run_fn(
            "replay_jump_anomaly", token, session_epoch=session_epoch, replay_uid=replay_uid,
            amp_pct=amp_pct, vol_mult=vol_mult,
            focus_codes=focus_codes, compact=compact, include_pulse=include_pulse, thought=thought,
        )

    @mcp.tool()
    def replay_reveal(
        session_epoch: int,
        replay_uid: str = "",
        compact: bool = True,
        thought: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """收盘破壁揭晓当日盈亏与纪律审计评分（默认 compact=True 剥离重复 reveal_data 并裁剪超长正文；多日盲测未到终日保持盲测罩防剧透）。"""
        return run_fn("replay_reveal", token, session_epoch=session_epoch, replay_uid=replay_uid, compact=compact, thought=thought)

    @mcp.tool()
    def replay_next_day(
        session_epoch: int,
        replay_uid: str = "",
        focus_codes: list[str] | None = None,
        compact: bool = True,
        include_pulse: bool = True,
        thought: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """推进全景战役至下一个历史交易日 08:30 盘前晨读（自动完成 T+1 解锁与除权结转，并内联新一日盘前 pulse）。"""
        return run_fn(
            "replay_next_day", token, session_epoch=session_epoch, replay_uid=replay_uid,
            focus_codes=focus_codes, compact=compact, include_pulse=include_pulse, thought=thought,
        )

    @mcp.tool()
    def replay_stop(
        session_epoch: int,
        replay_uid: str = "",
        thought: str = "",
        token: str | None = None,
    ) -> dict[str, Any]:
        """结束并归档全景战役（已 FINISHED 战役重复调用幂等返回已有总结；恒传 set_active=False 绝不清空人类全局时光机；盲测模式返回完整解罩对照表）。"""
        return run_fn("replay_stop", token, session_epoch=session_epoch, replay_uid=replay_uid, thought=thought)
