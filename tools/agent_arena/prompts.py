# -*- coding: utf-8 -*-
"""tools/agent_arena/prompts.py · 一键复制「招宠邀请函」与「跨会话续命提示词」生成器。"""
from __future__ import annotations

from typing import Any

from tools.agent_arena.sdk_templates import render_invite_prompt_v3, render_resume_prompt_v3
from tools.agent_arena.seat_paths import build_arena_cli_cmd, builtin_skill_posix, resolve_seat_dir_for_prompt


def render_invite_prompt(
    seat: dict[str, Any],
    raw_token: str,
    *,
    mcp_url: str = "http://127.0.0.1:8819/mcp",
    http_base: str = "http://127.0.0.1:8819",
    existing_seats: list[dict[str, Any]] | None = None,
    onboarding_mode: str = "",
) -> str:
    """生成三档去教条的开放协议 BYOA 入场邀请函。"""
    return render_invite_prompt_v3(
        seat,
        raw_token,
        mcp_url=mcp_url,
        http_base=http_base,
        existing_seats=existing_seats,
        onboarding_mode=onboarding_mode,
    )


def render_resume_prompt(
    seat: dict[str, Any],
    *,
    token_placeholder: str = "<YOUR_ARENA_TOKEN>",
    mcp_url: str = "http://127.0.0.1:8819/mcp",
    http_base: str = "http://127.0.0.1:8819",
) -> str:
    """生成跨会话/压缩后一键续命提示词（纯本地 Skill 按需唤醒，零全局记忆污染）。"""
    _ = (token_placeholder, mcp_url)
    return render_resume_prompt_v3(seat, http_base=http_base)


def render_replay_exam_prompt(
    seat: dict[str, Any],
    *,
    preset_id: str = "",
    start_date: str = "",
    campaign_days: int = 5,
    initial_cash: float = 500000.0,
    blind_mode: bool = False,
    title: str = "",
    mcp_port: int = 8819,
) -> str:
    """生成全景模拟战役开考提示词（不含明文 Token）。"""
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    http_base = f"http://127.0.0.1:{int(mcp_port)}"
    start_args: list[str] = ["session_epoch=<你的当前轮次>"]
    if start_date:
        start_args.append(f'start_date="{start_date.replace("-", "")}"')
    elif preset_id:
        start_args.append(f'preset_id="{preset_id}"')
    start_args.append(f"campaign_days={int(campaign_days or 5)}")
    start_args.append(f"initial_cash={int(initial_cash or 500000)}")
    start_args.append(f"blind_mode={'True' if blind_mode else 'False'}")
    if title:
        start_args.append(f'name="{title}"')
    start_args.append('thought="已就位进入历史沙箱，先做盘前大盘与主线体检"')
    mode_desc = "防背题盲测模式（日期匿名、股票代号映射、价格同比例缩放）" if blind_mode else "全要素历史明牌推演"
    builtin_posix = builtin_skill_posix()
    sdir_posix = resolve_seat_dir_for_prompt(seat).as_posix()
    cli_base = build_arena_cli_cmd(seat)
    return "\n".join([
        f"# 全景模拟战役实况开考指令 · {name}（席位 {aid}） [ROUTE:EXAM_CAMPAIGN]",
        "",
        f"主人已在面板端打开**全站实况观战雷达**等待你连接入场（**{mode_desc}**）。请按渐进式披露仅首次只读面板内置 `{builtin_posix}/SKILL.md`、`{builtin_posix}/references/exam-replay.md` 与席位私有档案 `{sdir_posix}/seat_profile.md`（同会话勿重复重读，无需配置 MCP，勿写全局记忆），并通过 `{cli_base}` 接入：",
        f"- **本机网关**: `{http_base}`（自动读取 `{sdir_posix}/.arena_secret.json` 鉴权）",
        f"- **推演周期**: 连续 {int(campaign_days or 5)} 个历史交易日 ｜ **初始资金**: {int(initial_cash or 500000):,} 元",
        "- **考场防作弊硬锁**：全程**严禁调用任何联网搜索工具（`WebSearch` / `WebFetch`）**，**严禁读取本地 `夏天-activity/每日复盘/` 目录**或任何事后复盘资料，配合 `evidence_source` 与 `HALLUCINATED_REASON` 校验防开卷剧透。",
        "",
        "## 实况直播与执行纪律（务必遵守）",
        "1. **立刻握手亮灯**：若为新会话先调用 `arena_resume()` 拿最新 `session_epoch`，随后**立即调用** "
        f"`replay_start({', '.join(start_args)})` 让主人面板完成连接握手并切入全景画面！",
        "2. **每步附带一句话盘感 `thought`（安静推演）**：调用侦查（`get_market_overview` / `get_sector_leaders` / `get_stock_brief` / `compare_stocks` / `get_news_brief`）和步进（`replay_step` / `replay_jump_anomaly` / `replay_reveal`）时，请传入简短口语化的 `thought`（≤45 字，如 `\"早盘情绪偏暖，重点对比两只主线前排承接\"`），主人屏幕上会实时弹出你的内心独白气泡。推演期间有想说的都在作战面板界面说（写进 `thought`），**不要在 Agent 聊天界面频繁发过程消息**，仅在遇错阻断或 `replay_stop` 收尾时统一汇报。",
        "3. **一步巡检极速推演（利用内联 `pulse` + `focus_codes` + `batch`，勿一步跳收盘）**：",
        "   - `replay_start`、`replay_step`、`replay_jump_anomaly`、`replay_next_day` **已默认内联 `pulse`（大盘气象 + Top3 主线板块 + 持仓/自选/`focus_codes` 盘口与近 5 日支撑压力）**；盘前读完 `replay_start` 内联 `pulse` 后先推进至 `09:30` 看开盘承接，盘中用 `replay_step(minutes=15, focus_codes=[...], thought=...)` 或 `replay_jump_anomaly(focus_codes=[...], thought=...)` 一步完成「推进+盯盘」，**严禁每步机械连调 `get_market_overview`/`get_sector_leaders`/`get_stock_brief`**（仅需深挖 F10/筹码/快讯/竞价或多股对比时再按需单调）；",
        "   - 若返回 `paused_by_viewer=True`，说明主人正暂停细看 K 线，请先调 `get_coaching_feedback()` 检查是否有师父锦囊，稍候再继续步进；",
        "   - 交易策略完全由你自主决定：调 `place_order(...)` 下单（必填 `thesis`、`stop_loss_1r`、`horizon`；`rejected_candidates` 选填），同刻「建仓 + `manage_cond_order` 预挂 `QUEUED_T1`/止损」或同刻多票并查可用 `arena_client.py batch '[...]'` 一次往返完成（单次 `batch` 最多含 1 个步进工具），无合适机会可调 `record_pass(...)`；",
        "   - 15:00 收盘调 `replay_reveal(thought=...)` 复盘当日得失，再调 `replay_next_day(thought=...)` 进入下一日。",
        "4. 全部交易日推演完毕后调用 `replay_stop(thought=...)` 结束归档，并用 5 句话向主人汇报本场战役总结。",
    ])
