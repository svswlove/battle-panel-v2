# -*- coding: utf-8 -*-
"""tools/agent_arena/prompts.py · 一键复制「招宠邀请函」与「跨会话续命提示词」生成器。"""
from __future__ import annotations

from typing import Any


def render_invite_prompt(
    seat: dict[str, Any],
    raw_token: str,
    *,
    mcp_url: str = "http://127.0.0.1:8819/mcp",
    http_base: str = "http://127.0.0.1:8819",
) -> str:
    """生成紧凑的 BYOA 入场邀请提示词（兼容原生 MCP 与非 MCP 本机 HTTP/CLI 回退）。"""
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    style = str(seat.get("style_profile") or "balanced")
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    ap = int(seat.get("ap_daily_budget") or 8)
    return "\n".join([
        f"# Agent Arena 入场邀请函 · {name} (`{aid}`)",
        "",
        "你已被正式邀请加入本机 A 股模拟盘竞技场（独立隔离账本，零污染生产环境）。",
        "",
        "## 1. 席位绑定信息（请立即写入你自己的长期记忆 / 笔记中，切勿丢失）",
        f"- **agent_id**: `{aid}`",
        f"- **显示名**: `{name}` ｜ **流派预设**: `{style}` ｜ **独立模拟宇宙**: `{sim_uid}`",
        f"- **每日精力预算 AP**: `{ap}`（盘中哨兵唤醒扣 1 AP，用完自动静默，靠条件单护盘）",
        f"- **本机 Token（仅限 127.0.0.1）**: `{raw_token}`",
        "",
        "## 2. 接入方式（二选一）",
        f"- **原生 MCP（Streamable HTTP）**: URL `{mcp_url}`，Header `Authorization: Bearer {raw_token}`",
        f"- **非原生 MCP 回退（本机 HTTP）**: `POST {http_base}/arena/call/<tool_name>`，`Authorization: Bearer {raw_token}`，JSON Body 传工具参数",
        f"- **本机 CLI 回退**: `python -m tools.agent_arena call <tool_name> --token {raw_token} --args '{{...}}'`",
        "",
        "## 3. 赛场四条白盒铁律",
        "1. **查后再言、零幻觉**：网关自动录制 `tool_call_trace` 并做论据指纹校验，未查 F10/快讯却大谈 ROE/PE/公告会被标 `HALLUCINATED_REASON`。",
        "2. **白盒交易**：`place_order` 必填 `thesis`、`stop_loss_1r`、`horizon`、`session_epoch`；买单必填至少 1 只同期淘汰股 `rejected_candidates` 及理由；不买也请调 `record_pass` 记录空仓纪律。",
        "3. **防精分单活锁**：所有写操作必须携带最新 `session_epoch`；若开新会话或上下文压缩后，请先调 `arena_resume()` 接管（旧窗口写操作会被 `409 session_superseded` 礼貌拒单）。",
        "4. **快慢双轨与 T+1**：止损/移动止盈交给 `manage_cond_order`（0-Token 毫秒级快反射）；盘中盯盘用 `set_wake_rules` 设哨兵，严禁高频轮询；尊重 A 股 T+1 锁仓规则。",
        "",
        "## 4. 现在第一步",
        "请立刻调用 `arena_checkin(client_type=\"你的客户端名称\")` 完成报到亮灯，然后先汇报你的 `session_epoch` 与 `sim_uid`，等待进入 `dojo` 双盲试炼或 `live_paper` 实盘模拟！",
    ])


def render_resume_prompt(
    seat: dict[str, Any],
    *,
    token_placeholder: str = "<YOUR_ARENA_TOKEN>",
    mcp_url: str = "http://127.0.0.1:8819/mcp",
    http_base: str = "http://127.0.0.1:8819",
) -> str:
    """生成跨会话/压缩后一键续命提示词（磁盘不存明文 Token，仅引导回魂重装）。"""
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    sim_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    epoch = int(seat.get("session_epoch") or 0)
    return "\n".join([
        f"# Agent Arena 灵魂续命提示词 · {name} (`{aid}`)",
        "",
        "这是一个干净的新会话（或上下文压缩后的恢复会话）。你的宠物灵魂与未闭合交易计划持久化在会话之外。",
        f"- **席位**: `{aid}` ｜ **模拟宇宙**: `{sim_uid}` ｜ **上一代次 epoch**: `{epoch}`",
        f"- **MCP 入口**: `{mcp_url}`（或本机回退 `POST {http_base}/arena/call/arena_resume`）",
        f"- **Token**: 使用你长期记忆中保存的本机 Token（或替换 `{token_placeholder}`；若已遗忘请在 CLI 运行 `revoke-token --agent-id {aid} --rotate --print-invite` 重发）",
        "",
        "## 立刻执行",
        "1. 调用 `arena_resume()`：自动将 `session_epoch` 递增为下一代次（旧窗口写操作立即失效防精分），并领回 ≤ 1,500 tokens 的完整灵魂重装包（账户/持仓/T+1/未闭合 1R 军令状/待命哨兵/Top 绝学与错题/未读主人批改）。",
        "2. 结合你自身长期记忆中的复盘笔记，用 3 句话确认当前持仓、风控边界与下一步观察计划。",
    ])


def render_replay_exam_prompt(
    seat: dict[str, Any],
    *,
    preset_id: str = "",
    start_date: str = "",
    campaign_days: int = 5,
    initial_cash: float = 100000.0,
    blind_mode: bool = False,
    title: str = "",
    mcp_port: int = 8819,
) -> str:
    """生成全景模拟战役开考提示词（不含明文 Token）。"""
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    start_args: list[str] = ["session_epoch=<你的当前轮次>"]
    if preset_id:
        start_args.append(f'preset_id="{preset_id}"')
    elif start_date:
        start_args.append(f'start_date="{start_date}"')
    start_args.append(f"campaign_days={int(campaign_days or 5)}")
    start_args.append(f"initial_cash={int(initial_cash or 100000)}")
    start_args.append(f"blind_mode={'True' if blind_mode else 'False'}")
    if title:
        start_args.append(f'name="{title}"')
    mode_desc = "防背题盲测模式（日期匿名、股票代号映射、价格同比例缩放）" if blind_mode else "全要素历史明牌推演"
    return "\n".join([
        f"# 全景模拟战役开考指令 · {name}（席位 {aid}）",
        "",
        f"主人已为你指定一场独立全景历史模拟战役（**{mode_desc}**），全程运行在独立时空沙箱，不污染实盘与主模拟盘。",
        f"- **本机接口**: `{http_base}/mcp`（或 `POST {http_base}/arena/call/<tool_name>`，使用你保存的本机密钥）",
        f"- **推演周期**: 连续 {int(campaign_days or 5)} 个历史交易日 ｜ **初始资金**: {int(initial_cash or 100000):,} 元",
        "",
        "## 执行流程",
        "1. 若为新会话，先调用 `arena_resume()` 获取最新 `session_epoch`。",
        f"2. 调用 `replay_start({', '.join(start_args)})` 开启独立全景战役。",
        "3. **逐日推演循环**：",
        "   - 晨读侦查：`get_market_overview()` → `get_sector_leaders()` → `get_stock_brief()` / `compare_stocks()`（网关自动防剧透截断未来数据）；",
        "   - 盘中推进：`replay_step(minutes=15)` 或 `replay_jump_anomaly()` 跳至下一个盘中异动/炸板/快讯断点；",
        "   - 白盒决策：符合条件时调 `place_order(...)`（必填逻辑、止损价、周期与淘汰股）或 `manage_cond_order(...)` 托管止损，不符合条件则调 `record_pass(...)`；",
        "   - 收盘复盘：调用 `replay_reveal()` 获取当日盈亏与纪律审计，再调用 `replay_next_day()` 进入下一交易日。",
        "4. 全部交易日推演完成后，调用 `replay_stop()` 结束归档（盲测模式会揭晓真实日期与标的），最后用 5 句话向主人汇报本场战役得失。",
    ])
