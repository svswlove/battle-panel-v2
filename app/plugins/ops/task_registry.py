# -*- coding: utf-8 -*-
"""ops 插件任务中心注册表（Phase 1 影子模式 + Phase 2 DAG 元数据 + 外部 OS 任务）。"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class TaskSpec:
    id: str
    title: str
    tier: str  # "phase1" | "phase2" | "external"
    group: str
    schedule: str
    interpreter: str = ""
    script: str = ""
    windows_task: str = ""
    log_node_id: str = ""
    ops_runner_mode: str = ""  # "action" | "script" | "manual" | "" (shadow read-only)
    ops_runner_key: str = ""
    timeout_s: int = 1800
    earliest_time: str = ""
    depends_on: Tuple[str, ...] = ()
    redline: bool = False
    auto_schedule_default: bool = False
    cutover_note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["depends_on"] = list(self.depends_on)
        return d


TASK_REGISTRY: Tuple[TaskSpec, ...] = (
    # ── Phase 1：面板归属任务（影子模式，默认 auto_schedule=False 防双写）──
    TaskSpec(
        id="dragon_penetration",
        title="龙队穿透率日更（官档）",
        tier="phase1",
        group="Phase 1 · 面板接管（影子模式）",
        schedule="周一~五 22:15（--wait-retry）",
        interpreter="py314/qmt312",
        script="projects/panel-v2/tools/dragon_penetration_build.py",
        windows_task="OH_DragonPenetration_Daily",
        log_node_id="task:OH_DragonPenetration_Daily",
        ops_runner_mode="script",
        ops_runner_key="dragon_penetration_backfill",
        timeout_s=3600,
        earliest_time="22:15",
        auto_schedule_default=True,
        cutover_note="已切流至 panel-v2 任务中心自动调度（周一~五 22:15 CST，--update-today --wait-retry）；Windows OH_DragonPenetration_Daily 已停用保留 XML 备份。手动按钮保留 --backfill 供空态初始化。",
    ),
    TaskSpec(
        id="daily_check",
        title="面板 v2 每日自检与门禁",
        tier="phase1",
        group="Phase 1 · 面板接管（影子模式）",
        schedule="周一~五 08:50 / 19:20",
        interpreter="qmt312",
        script="projects/panel-v2/tools/scheduled_check.ps1",
        windows_task="PanelV2_DailyCheck",
        log_node_id="task:PanelV2_DailyCheck",
        timeout_s=1800,
        earliest_time="08:50",
        auto_schedule_default=False,
        cutover_note="影子期由 Windows PanelV2_DailyCheck 实跑；待切流验收后由任务中心接管。",
    ),
    TaskSpec(
        id="amv_refresh",
        title="按需刷新实时活跃市值",
        tier="phase1",
        group="Phase 1 · 面板接管（影子模式）",
        schedule="手动 / 按需触发",
        ops_runner_mode="action",
        ops_runner_key="amv_refresh",
        timeout_s=60,
        cutover_note="已接入 ops_runner action 通道，单飞锁保护。",
    ),
    TaskSpec(
        id="sector_backfill",
        title="板块轨迹缺口补齐",
        tier="phase1",
        group="Phase 1 · 面板接管（影子模式）",
        schedule="手动 / 按需触发",
        ops_runner_mode="action",
        ops_runner_key="sector_backfill",
        timeout_s=1800,
        cutover_note="已接入 ops_runner action 通道，有缺口时转后台线程补齐。",
    ),
    TaskSpec(
        id="ops_snapshot",
        title="重算后台监控快照",
        tier="phase1",
        group="Phase 1 · 面板接管（影子模式）",
        schedule="手动 / 链尾触发",
        ops_runner_mode="action",
        ops_runner_key="ops_snapshot",
        log_node_id="task:OH_PostCloseChain",
        timeout_s=180,
        cutover_note="已接入 ops_runner action 通道，刷新 ops_status.json。",
    ),
    TaskSpec(
        id="valuation_refresh",
        title="估值仪表盘数据刷新",
        tier="phase1",
        group="Phase 1 · 面板接管（影子模式）",
        schedule="手动 / 按需触发",
        ops_runner_mode="script",
        ops_runner_key="valuation_refresh",
        timeout_s=300,
    ),
    TaskSpec(
        id="thermometer_refresh",
        title="温度计快照刷新",
        tier="phase1",
        group="Phase 1 · 面板接管（影子模式）",
        schedule="手动 / 按需触发",
        ops_runner_mode="script",
        ops_runner_key="thermometer_refresh",
        timeout_s=120,
    ),
    TaskSpec(
        id="perfect_chart_refresh",
        title="纯量价完美图初筛刷新",
        tier="phase1",
        group="Phase 1 · 面板接管（影子模式）",
        schedule="手动 / 按需触发",
        ops_runner_mode="script",
        ops_runner_key="perfect_chart_refresh",
        timeout_s=180,
    ),
    # ── Phase 2：盘后主链 DAG 元数据（只读状态展示，仍由 Windows 实跑）──
    TaskSpec(
        id="postclose_eod",
        title="复盘备料 (eod 轮)",
        tier="phase2",
        group="Phase 2 · 盘后主链 DAG（Windows 实跑）",
        schedule="周一~五 16:10（主链组 A）",
        interpreter="py314",
        script="夏天-activity/工具/eod_prefetch.py",
        windows_task="OH_PostCloseChain",
        log_node_id="task:OH_PostCloseChain",
        timeout_s=1800,
    ),
    TaskSpec(
        id="postclose_amv_board",
        title="AMV 产包 → 自建指数 → 板块指标",
        tier="phase2",
        group="Phase 2 · 盘后主链 DAG（Windows 实跑）",
        schedule="周一~五 16:10（主链组 B）",
        interpreter="qmt312",
        script="engine/tools/postclose_chain.py",
        windows_task="OH_PostCloseChain",
        log_node_id="task:OH_PostCloseChain",
        timeout_s=3600,
    ),
    TaskSpec(
        id="postclose_panel",
        title="板块面板（温度/双轨/仓位/快照/异动）",
        tier="phase2",
        group="Phase 2 · 盘后主链 DAG（Windows 实跑）",
        schedule="组 A+B 就绪后",
        interpreter="py314",
        script="engine/tools/postclose_chain.py",
        windows_task="OH_PostCloseChain",
        log_node_id="task:OH_PostCloseChain",
        depends_on=("postclose_eod", "postclose_amv_board"),
        timeout_s=3600,
    ),
    TaskSpec(
        id="track_daily_18",
        title="追踪池全链 + 唤醒补库",
        tier="phase2",
        group="Phase 2 · 盘后主链 DAG（Windows 实跑）",
        schedule="主链组 A 后 / 唤醒 EventID 507",
        interpreter="py314/qmt312",
        script="夏天-activity/工具/track_daily_18.py",
        windows_task="HanaTrack_Daily18_Resume",
        log_node_id="task:OH_PostCloseChain",
        ops_runner_mode="manual",
        ops_runner_key="HanaTrack_Daily18_Resume",
        depends_on=("postclose_eod",),
        timeout_s=3600,
        cutover_note="内置时段与数据就绪闸（R1/R2/R3 显式 incomplete 放锁）。",
    ),
    TaskSpec(
        id="postclose_downstream",
        title="复权对账 → 主线 → 买点 → 打分 → 选股快照",
        tier="phase2",
        group="Phase 2 · 盘后主链 DAG（Windows 实跑）",
        schedule="track_daily_18 就绪后",
        interpreter="py314/qmt312",
        script="engine/tools/postclose_chain.py",
        windows_task="OH_PostCloseChain",
        log_node_id="task:OH_PostCloseChain",
        depends_on=("track_daily_18",),
        timeout_s=3600,
    ),
    TaskSpec(
        id="postclose_evening",
        title="晚间补取（龙虎榜/快讯/大霄指数/恐慌广度）",
        tier="phase2",
        group="Phase 2 · 盘后主链 DAG（Windows 实跑）",
        schedule="19:00 后窗口",
        interpreter="py314/qmt312",
        script="engine/tools/postclose_chain.py",
        windows_task="OH_PostCloseChain",
        log_node_id="task:OH_PostCloseChain",
        earliest_time="19:00",
        timeout_s=1800,
    ),
    TaskSpec(
        id="board_weekly",
        title="THS 板块池周度维护",
        tier="phase2",
        group="Phase 2 · 盘后主链 DAG（Windows 实跑）",
        schedule="每周日 20:00",
        interpreter="qmt312",
        script="夏天-activity/工具/board_weekly.py",
        windows_task="OH_BoardWeekly",
        log_node_id="task:OH_BoardWeekly",
        timeout_s=14400,
        auto_schedule_default=False,
        cutover_note="本地生产工作区仍由 Windows OH_BoardWeekly 实跑（含概念追踪等本地 Agent 步骤）；GitHub/便携版仅跑成分股周更 tools/board_weekly.py。",
    ),
    # ── 外部 OS 任务（保持 Windows 计划任务托管）──
    TaskSpec(
        id="ext_keepalive",
        title="面板 8810 进程保活",
        tier="external",
        group="外部系统任务（Windows 托管）",
        schedule="每 5 分钟",
        script="projects/panel-v2/tools/ensure_8810_once.ps1",
        windows_task="PanelV2_KeepAlive",
        cutover_note="进程无法自举，永久保留在 Windows 计划任务。",
    ),
    TaskSpec(
        id="ext_git_snapshot",
        title="每日 Git 本地快照",
        tier="external",
        group="外部系统任务（Windows 托管）",
        schedule="每日 23:30",
        script="scripts/daily_git_snapshot.ps1",
        windows_task="OH_GitSnapshot_Daily",
        ops_runner_mode="manual",
        ops_runner_key="OH_GitSnapshot_Daily",
    ),
    TaskSpec(
        id="ext_log_rotate",
        title="每日定时日志轮转",
        tier="external",
        group="外部系统任务（Windows 托管）",
        schedule="每日 23:10",
        script="scripts/log_rotate.ps1",
        windows_task="OH_LogRotate_Daily",
        ops_runner_mode="manual",
        ops_runner_key="OH_LogRotate_Daily",
    ),
    TaskSpec(
        id="ext_ws_lint",
        title="每日工作区结构守门",
        tier="external",
        group="外部系统任务（Windows 托管）",
        schedule="每日 23:20",
        script="scripts/ws_lint_daily.ps1",
        windows_task="OH_WsLint_Daily",
        ops_runner_mode="manual",
        ops_runner_key="OH_WsLint_Daily",
    ),
    TaskSpec(
        id="ext_temp_cleanup",
        title="每周临时区与 %TEMP% 清理",
        tier="external",
        group="外部系统任务（Windows 托管）",
        schedule="每周日 03:00",
        script="Hubagent/01/_tools/temp_cleanup_weekly.ps1",
        windows_task="OH-TempCleanup-Weekly",
        ops_runner_mode="manual",
        ops_runner_key="OH-TempCleanup-Weekly",
    ),
    TaskSpec(
        id="ext_cf_auto",
        title="CF-Auto 代理看门狗",
        tier="external",
        group="外部系统任务（Windows 托管）",
        schedule="每 5 分钟 + 登录",
        windows_task="CF-Auto-Watchdog",
    ),
    TaskSpec(
        id="ext_wb2api",
        title="wb2api 网关看门狗 (:7863)",
        tier="external",
        group="外部系统任务（Windows 托管）",
        schedule="每 5 分钟",
        windows_task="wb2api-watchdog",
    ),
)

_BY_ID: Dict[str, TaskSpec] = {spec.id: spec for spec in TASK_REGISTRY}


def list_registry() -> List[TaskSpec]:
    return list(TASK_REGISTRY)


def get_task_spec(job_id: str) -> Optional[TaskSpec]:
    return _BY_ID.get(str(job_id or "").strip())


def is_redline_job(job_id: str) -> bool:
    spec = get_task_spec(job_id)
    if spec is not None:
        return bool(spec.redline)
    low = str(job_id or "").lower()
    return any(tok in low for tok in ("autobuy", "auto_buy", "exit_executor", "cond_watch", "kill_switch", "order_exec", "trade_bot"))
