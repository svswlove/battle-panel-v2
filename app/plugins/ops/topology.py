# -*- coding: utf-8 -*-
"""ops 插件：动态运维拓扑聚合与因果故障传播（纯只读）。

聚合 6 类只读数据源：
1. `ops_status.json`（`ctx.panel_json("ops")`）
2. `OH-Works/自动化治理/登记册/automation_registry.json`（缺失时优雅降级为从 ops_doc 合成）
3. `config/panel_artifacts.json`（`paths.load_artifacts_contract()`）
4. 实时插件加载表（`request.app.state.panel_v2["records"]`，裸 FastAPI 回退扫 `plugin.json`）
5. 核心子系统：`ctx.notify_status()`、`prewarm_state.json`/`prewarm_plan.json`
6. `postclose_steps`（优先 `ops_doc["meta"]["postclose_steps"]`，缺失时只读解析 `postclose_chain.log` 尾部）

硬约束：
- 仅允许 `from app.core import paths` 与 `from app.core.contract import load_manifest`；
- 严禁任何写盘/子进程/网络/直连库操作；
- 凡 `redline=True` 的节点，`can_run` 永远为 `False`。
"""
from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.core import paths
from app.core.contract import load_manifest
from app.shared.plugin_kit import load_sibling_module

_ops_extra = load_sibling_module(__file__, __package__ or "", "ops", "ops_extra")

# ---------------------------------------------------------------- 常量与映射表

LANES: List[Dict[str, Any]] = [
    {"id": "entry", "title": "启动与守护", "subtitle": "开机入口 · 看门狗 · 保活任务 · Hana 班次", "order": 1},
    {"id": "runtime", "title": "后台任务与常驻", "subtitle": "盘中实时常驻 · 盘后/维护任务 · Web/网关服务", "order": 2},
    {"id": "data", "title": "数据域与总线", "subtitle": "7 大数据域（41 份产物）· 行情/推送/预热总线", "order": 3},
    {"id": "plugins", "title": "面板插件", "subtitle": "19 个 panel-v2 插件页面与后端服务", "order": 4},
]

# 7 个数据域聚合节点元数据
HUB_SPECS: List[Dict[str, str]] = [
    {
        "id": "hub:kline",
        "name": "kline",
        "title": "K 线与基础行情库",
        "summary": "日线 K 线库、THS 指数库、股票名称表、拼音索引、盘中快照",
        "impact_if_down": "K 线图、分时图、选股与多插件基础行情口径缺数或滞后",
        "recovery_hint": "检查盘后主链 track/stock_names 步或手动重跑 OH_PostCloseChain",
    },
    {
        "id": "hub:sector_amv",
        "name": "sector_amv",
        "title": "板块与活跃市值",
        "summary": "0AMV 板块库、THS 板块池、大盘双轨状态、主线池、仓位上限与 HCL",
        "impact_if_down": "板块排行、主线池状态机、活跃市值与仓位上限展示滞后",
        "recovery_hint": "检查盘后主链 amv/board/amv_mainline 步或盘中 tick_feed 状态",
    },
    {
        "id": "hub:selection",
        "name": "selection",
        "title": "选股与打分",
        "summary": "盘后/盘中选股快照、ETF 日度快照、六维打分、选股池与筛选偏好",
        "impact_if_down": "选股页、ETF 筛选与个股六维打分停留在旧交易日",
        "recovery_hint": "检查盘后主链 selectionsnap/etf_snapshot/stock_score 步",
    },
    {
        "id": "hub:sentiment",
        "name": "sentiment",
        "title": "情绪与温度计",
        "summary": "情绪快照、880008 点位/主力资金序列、恐慌广度、大霄观测产物",
        "impact_if_down": "情绪温度计、恐慌广度与大霄观测页面降级或缺少当日点位",
        "recovery_hint": "检查盘后主链 eod/index_880008/index_flow/panic/daxiao_obs 步",
    },
    {
        "id": "hub:portfolio",
        "name": "portfolio",
        "title": "持仓·自选与预警",
        "summary": "仪表盘汇总、持仓快照、作战表、自选池及行情、关注池关键位、预警待办",
        "impact_if_down": "仪表盘、自选池、预警页或持仓状态刷新延迟",
        "recovery_hint": "检查 dashboard_builder / alert_todo_builder / tick_feed 常驻进程",
    },
    {
        "id": "hub:knowledge",
        "name": "knowledge",
        "title": "知识库与快讯",
        "summary": "概念追踪知识库、每日复盘 MD、事件台账 JSON 与快讯事件库 news.db",
        "impact_if_down": "概念追踪、每日复盘、事件时间轴或快讯消息页无法读取最新内容",
        "recovery_hint": "检查夏天-activity 知识库目录或手动触发快讯抓取",
    },
    {
        "id": "hub:ops",
        "name": "ops",
        "title": "运维与监控快照",
        "summary": "后台监控聚合快照 ops_status.json 及运维观测状态",
        "impact_if_down": "后台看板停留在历史快照，无法及时反映最新任务与常驻状态",
        "recovery_hint": "点击顶部「刷新重算」或检查盘后主链 opssnap 步",
    },
]

# 41 份契约产物 -> 7 个数据域的 100% 归属映射
ARTIFACT_TO_HUB: Dict[str, str] = {
    # hub:kline (6)
    "track_pool": "hub:kline",
    "ths_index": "hub:kline",
    "stock_names": "hub:kline",
    "pinyin_index": "hub:kline",
    "kline_indicator_settings": "hub:kline",
    "intraday": "hub:kline",
    # hub:sector_amv (12)
    "amv_board": "hub:sector_amv",
    "ths_board": "hub:sector_amv",
    "amv_live": "hub:sector_amv",
    "amv_live_sector_track": "hub:sector_amv",
    "amv_regime_latest": "hub:sector_amv",
    "amv_breadth_latest": "hub:sector_amv",
    "amv_mainline_latest": "hub:sector_amv",
    "amv_mainline_v3_latest": "hub:sector_amv",
    "position_cap_latest": "hub:sector_amv",
    "all_a_latest": "hub:sector_amv",
    "etf_sector_map": "hub:sector_amv",
    "hcl_latest": "hub:sector_amv",
    # hub:selection (6)
    "selection_latest": "hub:selection",
    "selection_live": "hub:selection",
    "selection_pool": "hub:selection",
    "selection_filter": "hub:selection",
    "etf_snapshot_latest": "hub:selection",
    "score": "hub:selection",
    # hub:sentiment (5)
    "sentiment": "hub:sentiment",
    "thermometer_880008": "hub:sentiment",
    "index_flow_series_880008": "hub:sentiment",
    "panic_breadth": "hub:sentiment",
    "daxiao": "hub:sentiment",
    # hub:portfolio (11)
    "dashboard": "hub:portfolio",
    "battle_plan": "hub:portfolio",
    "positions": "hub:portfolio",
    "real_positions": "hub:portfolio",
    "watchlist": "hub:portfolio",
    "watchlist_quotes": "hub:portfolio",
    "watchlist_enrich_cache": "hub:portfolio",
    "focus_levels": "hub:portfolio",
    "alert_todo": "hub:portfolio",
    "alert_plan_persistent": "hub:portfolio",
    "risk_badges_latest": "hub:portfolio",
    # hub:ops (1)
    "ops": "hub:ops",
}

# 数据库名 -> 数据域 hub 与对应契约产物 key
DB_TO_HUB: Dict[str, str] = {
    "track_pool.db": "hub:kline",
    "ths_index.db": "hub:kline",
    "amv_board.db": "hub:sector_amv",
    "ths_board.db": "hub:sector_amv",
    "amv_minute.db": "hub:sector_amv",
    "buy_signal.db": "hub:selection",
    "news.db": "hub:knowledge",
}

DB_TO_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "track_pool.db": ("track_pool",),
    "ths_index.db": ("ths_index",),
    "amv_board.db": ("amv_board",),
    "ths_board.db": ("ths_board",),
    "buy_signal.db": (),
    "news.db": (),
}

TEXT_TO_HUB: Dict[str, str] = {
    "concept_tracking": "hub:knowledge",
    "daily_review": "hub:knowledge",
    "event_ledger": "hub:knowledge",
}

# 插件直接消费但未在 data.panel/json 声明的契约产物（direct / db 子表）
PLUGIN_IMPLICIT_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "daxiao": ("daxiao",),
    "score": ("score",),
    "thermometer": ("thermometer_880008", "sentiment"),
    "emotion": ("sentiment",),
}

# 已知跨插件消费关系 (upstream_plugin, downstream_plugin, label)
KNOWN_CROSS_PLUGIN_EDGES: Tuple[Tuple[str, str, str], ...] = (
    ("emotion", "thermometer", "情绪分项"),
    ("ops", "thermometer", "恐慌广度"),
    ("score", "sector", "个股六维打分"),
    ("kline", "intraday", "分时/K 线底座"),
)

# 归入 entry 泳道的守护常驻与保活计划任务
ENTRY_DAEMONS: Set[str] = {"daemon_guard", "watchdog"}
ENTRY_TASKS: Set[str] = {"PanelV2_KeepAlive", "PanelV2_CondWatch", "wb2api-watchdog"}

# 盘中实时链路成员（用于标签筛选）
INTRADAY_NAMES: Set[str] = {
    "tick_feed", "exit_executor", "dashboard_builder", "alert_todo_builder",
    "wake_eval", "alert_eval",
}
# 仅交易时段运行（休市允许正常停机）的常驻进程集合（与 run_daemons.SESSION_BOUND_DAEMONS 同源）
SESSION_BOUND_DAEMONS: Set[str] = {
    "tick_feed", "exit_executor", "wake_eval", "alert_eval",
}
POSTCLOSE_NAMES: Set[str] = {
    "OH_PostCloseChain", "OH_BoardWeekly", "HanaTrack_Daily18_Resume",
}

# 非红线、幂等的数据/维护类计划任务安全兜底白名单（旧仓 manual.enabled 未收录时补全 can_run）
SAFE_MAINTENANCE_TASKS: Dict[str, str] = {
    "OH_WsLint_Daily": "每日工作区结构守门（幂等巡检）",
    "OH_LogRotate_Daily": "每日定时日志轮转（自动跳过活跃日志）",
    "OH_GitSnapshot_Daily": "每日工作区 Git 本地快照（仅本地 commit）",
    "OH-TempCleanup-Weekly": "每周临时区与 %TEMP% 清理（活引用保护，幂等）",
    "HanaTrack_Daily18_Resume": "睡眠唤醒自动补库（内置时段与当日幂等闸）",
}

_REDLINE_TASK_RE = re.compile(
    r"(?:^qmt[_-]|autobuy|auto_buy|exit_executor|cond_?watch|kill_?switch|order_?exec|trade_?(?:bot|exec|auto)|manual_?buy|manual_?sell)",
    re.IGNORECASE,
)

# 缺失 automation_registry.json 时的基础拓扑边（兜底，不编造不存在的节点）
FALLBACK_STATIC_EDGES: Tuple[Tuple[str, str, str, str, Tuple[str, ...]], ...] = (
    ("entry:startup", "daemon:daemon_guard", "triggers", "开机拉起守护", ("guard",)),
    ("entry:startup", "daemon:panel-8810", "triggers", "启动面板服务", ("guard",)),
    ("entry:startup", "daemon:panel_tray", "triggers", "启动托盘入口", ("guard",)),
    ("daemon:daemon_guard", "daemon:watchdog", "guards", "脱离会话守护", ("guard",)),
    ("daemon:daemon_guard", "daemon:dashboard_builder", "guards", "守护仪表盘聚合", ("guard",)),
    ("daemon:daemon_guard", "daemon:alert_todo_builder", "guards", "守护预警待办", ("guard",)),
    ("daemon:watchdog", "daemon:tick_feed", "guards", "盘中看门狗", ("guard", "intraday")),
    ("daemon:watchdog", "daemon:exit_executor", "guards", "交易守护", ("guard", "intraday")),
    ("daemon:watchdog", "daemon:wake_eval", "guards", "唤醒守护", ("guard", "intraday")),
    ("daemon:watchdog", "daemon:alert_eval", "guards", "预警守护", ("guard", "intraday")),
    ("daemon:watchdog", "daemon:dashboard_builder", "guards", "心跳巡检", ("guard",)),
    ("daemon:watchdog", "daemon:alert_todo_builder", "guards", "心跳巡检", ("guard",)),
    ("task:PanelV2_KeepAlive", "daemon:panel-8810", "guards", "5m HTTP 探活", ("guard",)),
    ("task:wb2api-watchdog", "daemon:wb2api", "guards", "TCP 7863 探活", ("guard",)),
    ("entry:hana_jobs", "task:OH_PostCloseChain", "triggers", "盘后巡检/对账", ("postclose",)),
    ("entry:hana_jobs", "daemon:watchdog", "guards", "班次巡检", ("guard",)),
    ("daemon:tick_feed", "hub:sector_amv", "produces", "盘中 AMV 实时写盘", ("intraday", "data")),
    ("daemon:tick_feed", "hub:kline", "produces", "盘中快照", ("intraday", "data")),
    ("daemon:tick_feed", "hub:portfolio", "produces", "自选实时行情", ("intraday", "data")),
    ("daemon:tick_feed", "core:quotes", "serves", "实时 tick 行情", ("intraday",)),
    ("daemon:dashboard_builder", "hub:portfolio", "produces", "60s 仪表盘汇总", ("intraday", "data")),
    ("daemon:alert_todo_builder", "hub:portfolio", "produces", "预警待办聚合", ("intraday", "data")),
    ("daemon:alert_eval", "core:notify", "serves", "盘中预警推送", ("intraday",)),
    ("daemon:panel-8810", "core:quotes", "serves", "面板行情通道", ("intraday",)),
    ("daemon:panel-8810", "core:prewarm", "triggers", "盘后缓存预热", ("postclose",)),
    ("daemon:panel-8810", "core:notify", "serves", "QQ 预警推送通道", ("intraday",)),
    ("task:OH_PostCloseChain", "hub:kline", "produces", "盘后 K 线/基础库", ("postclose", "data")),
    ("task:OH_PostCloseChain", "hub:sector_amv", "produces", "盘后 AMV/板块指标", ("postclose", "data")),
    ("task:OH_PostCloseChain", "hub:selection", "produces", "盘后选股/ETF/打分", ("postclose", "data")),
    ("task:OH_PostCloseChain", "hub:sentiment", "produces", "盘后情绪/温度/大霄", ("postclose", "data")),
    ("task:OH_PostCloseChain", "hub:ops", "produces", "链尾 ops 快照", ("postclose", "data")),
    ("task:OH_BoardWeekly", "hub:sector_amv", "produces", "周度 THS 板块重建", ("postclose", "data")),
    ("core:prewarm", "hub:sector_amv", "consumes", "预热就绪检测", ("postclose",)),
    ("core:prewarm", "hub:kline", "consumes", "预热就绪检测", ("postclose",)),
)


# ---------------------------------------------------------------- 只读文件读取辅助

def _read_json_optional(path: Path) -> Optional[Dict[str, Any]]:
    """纯只读解析 JSON 对象；不存在或损坏返回 None。"""
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _read_text_tail(path: Path, max_bytes: int = 128 * 1024) -> str:
    """只读文件尾部，兼容 UTF-8 与 GBK。"""
    if not path.is_file():
        return ""
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            raw = f.read()
    except OSError:
        return ""
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_postclose_steps(log_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """只读解析 postclose_chain.log 最近一轮步骤执行情况。"""
    p = log_path or (paths.WS / "OH-Works" / "定时日志" / "postclose_chain.log")
    text = _read_text_tail(p)
    if not text:
        return None

    lines = text.splitlines()
    # 找到最近一轮的起始行（包含 ">>> [" 或 "==== " 启动标记）
    # 按日期归属最近一轮：取最后一行时间戳的日期
    date_re = re.compile(r"^\[(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\]")
    start_re = re.compile(r"^\[(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\]\s+>>>\s+\[([^\]]+)\]\s+([^:]+)")
    end_re = re.compile(
        r"^\[(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\]\s+<<<\s+\[([^\]]+)\]\s+exit=(-?\d+)(?:\s*\((\d+(?:\.\d+)?)s\))?"
    )
    timeout_re = re.compile(
        r"^\[(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\]\s+<<<\s+\[([^\]]+)\]\s+超时\s*(\d+(?:\.\d+)?)s"
    )
    skip_re = re.compile(r"^\[(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\]\s+---\s+\[([^\]]+)\]\s*(.*)")

    last_date: Optional[str] = None
    for line in reversed(lines):
        m = date_re.match(line)
        if m:
            last_date = m.group(1)
            break
    if not last_date:
        return None

    steps_map: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []

    for line in lines:
        dm = date_re.match(line)
        if not dm or dm.group(1) != last_date:
            continue
        sm = start_re.match(line)
        if sm:
            sid = sm.group(2).strip()
            sname = sm.group(3).strip()
            if sid not in steps_map:
                order.append(sid)
            steps_map[sid] = {
                "id": sid,
                "name": sname,
                "status": "running",
                "rc": None,
                "duration_s": None,
            }
            continue
        em = end_re.match(line)
        if em:
            sid = em.group(2).strip()
            rc = int(em.group(3))
            dur = float(em.group(4)) if em.group(4) is not None else None
            if sid not in steps_map:
                order.append(sid)
                steps_map[sid] = {"id": sid, "name": sid}
            steps_map[sid]["status"] = "ok" if rc == 0 else "failed"
            steps_map[sid]["rc"] = rc
            steps_map[sid]["duration_s"] = dur
            continue
        tm = timeout_re.match(line)
        if tm:
            sid = tm.group(2).strip()
            dur = float(tm.group(3))
            if sid not in steps_map:
                order.append(sid)
                steps_map[sid] = {"id": sid, "name": sid}
            steps_map[sid]["status"] = "failed"
            steps_map[sid]["rc"] = -1
            steps_map[sid]["duration_s"] = dur
            continue
        km = skip_re.match(line)
        if km:
            sid = km.group(2).strip()
            if sid not in steps_map:
                order.append(sid)
                steps_map[sid] = {
                    "id": sid,
                    "name": sid,
                    "status": "skipped",
                    "rc": 0,
                    "duration_s": 0.0,
                }

    if not order:
        return None

    steps = [steps_map[sid] for sid in order]
    ok_cnt = sum(1 for s in steps if s["status"] == "ok")
    fail_cnt = sum(1 for s in steps if s["status"] == "failed")
    skip_cnt = sum(1 for s in steps if s["status"] == "skipped")
    run_cnt = sum(1 for s in steps if s["status"] == "running")
    return {
        "date": last_date,
        "log_path": str(p),
        "total": len(steps),
        "ok": ok_cnt,
        "failed": fail_cnt,
        "skipped": skip_cnt,
        "running": run_cnt,
        "steps": steps,
    }


def _load_registry(registry_path: Optional[Path] = None) -> Tuple[Optional[Dict[str, Any]], str, Path]:
    p = registry_path or (paths.WS / "OH-Works" / "自动化治理" / "登记册" / "automation_registry.json")
    doc = _read_json_optional(p)
    if doc and isinstance(doc.get("entries"), list):
        return doc, "json", p
    return None, "fallback", p


def _load_contracts() -> Dict[str, Dict[str, Any]]:
    try:
        return paths.load_artifacts_contract()
    except Exception:  # noqa: BLE001 - 单测环境契约缺失时降级
        return {}


def _load_plugin_records(request: Any) -> Dict[str, Any]:
    """从 request.app.state.panel_v2['records'] 读实时插件状态；裸 FastAPI 回退扫 plugin.json。"""
    app_obj = getattr(request, "app", None) if request is not None else None
    state = getattr(app_obj, "state", None)
    panel_v2 = getattr(state, "panel_v2", None)
    if isinstance(panel_v2, dict) and isinstance(panel_v2.get("records"), dict) and panel_v2["records"]:
        return dict(panel_v2["records"])

    # 回退扫描 paths.PLUGINS_DIR/*/plugin.json
    fallback: Dict[str, Any] = {}
    pdir = paths.PLUGINS_DIR
    if not pdir.is_dir():
        return fallback
    for child in sorted(pdir.iterdir(), key=lambda x: x.name):
        if not (child.is_dir() and (child / "plugin.json").is_file()):
            continue
        try:
            m = load_manifest(child)
            fallback[m.id] = _SimplePluginRecord(
                id=m.id, ok=True, error=None, load_ms=0.0, enabled=m.enabled, manifest=m
            )
        except Exception as exc:  # noqa: BLE001
            fallback[child.name] = _SimplePluginRecord(
                id=child.name, ok=False, error=str(exc), load_ms=0.0, enabled=True, manifest=None
            )
    return fallback


class _SimplePluginRecord:
    """裸 FastAPI 回退时的轻量 PluginRecord 替身。"""

    def __init__(
        self,
        *,
        id: str,
        ok: bool,
        error: Optional[str],
        load_ms: float,
        enabled: bool,
        manifest: Any,
    ) -> None:
        self.id = id
        self.ok = ok
        self.error = error
        self.load_ms = load_ms
        self.enabled = enabled
        self.manifest = manifest


# ---------------------------------------------------------------- 状态归一化

def _task_health(task: Dict[str, Any]) -> Tuple[str, str]:
    status = str(task.get("status") or "").strip()
    if not task.get("active", True) or status == "已退役":
        return "retired", "已退役"
    if status in ("运行中", "Running"):
        return "running", "运行中"
    if status in ("失败", "FAIL", "错误"):
        return "error", "失败"
    if status in ("成功", "OK", "就绪"):
        return "ok", "正常"
    return "warn", status or "未知"


def _daemon_health(
    daemon: Dict[str, Any],
    *,
    in_session: Optional[bool] = None,
    is_intraday: bool = False,
) -> Tuple[str, str]:
    status = str(daemon.get("status") or "").strip()
    if not daemon.get("active", True) or status == "已退役":
        return "retired", "已退役"
    wd = str(daemon.get("watchdog") or "").strip().upper()
    if status in ("停", "已停", "DOWN", "挂", "失败"):
        if status in ("停", "已停", "DOWN") and (wd == "IDLE" or (in_session is False and is_intraday)):
            return "idle", "休市待机"
        return "error", "已停"
    if status in ("窗口外", "休市待机", "IDLE"):
        return "idle", "休市待机"
    if status in ("休眠", "盘外休眠"):
        return "idle", status
    if status in ("活", "UP", "运行中"):
        if wd in ("STALE", "FAIL", "ERROR", "WARN"):
            return "warn", f"看门狗 {wd}"
        return "ok", "运行中"
    return "warn", status or "未知"


def _is_redline_task_name(name: str, reg: Optional[Dict[str, Any]] = None) -> bool:
    if reg and bool(reg.get("redline")):
        return True
    return bool(_REDLINE_TASK_RE.search(str(name or "").strip()))


def _hub_for_artifact(key: str) -> str:
    return ARTIFACT_TO_HUB.get(key, "hub:ops")


# ---------------------------------------------------------------- 核心聚合构建器

def build_topology(
    ops_doc: Dict[str, Any],
    ctx: Any,
    request: Any = None,
    *,
    refresh_info: Optional[Dict[str, Any]] = None,
    registry_path: Optional[Path] = None,
    postclose_log_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """构造完整拓扑响应体：{ok, meta, summary, lanes, nodes, edges, incidents, ops}。"""
    ops_meta = ops_doc.get("meta") if isinstance(ops_doc.get("meta"), dict) else {}
    tasks_raw = ops_doc.get("tasks") if isinstance(ops_doc.get("tasks"), list) else []
    daemons_raw = ops_doc.get("daemons") if isinstance(ops_doc.get("daemons"), list) else []
    freshness_raw = ops_doc.get("freshness") if isinstance(ops_doc.get("freshness"), list) else []

    manual_enabled_map = (
        ops_meta.get("manual", {}).get("enabled", {})
        if isinstance(ops_meta.get("manual"), dict)
        else {}
    )
    if not isinstance(manual_enabled_map, dict):
        manual_enabled_map = {}

    # 1. 加载登记册 & 产物契约
    registry_doc, registry_format, reg_path = _load_registry(registry_path)
    contracts = _load_contracts()

    reg_by_id: Dict[str, Dict[str, Any]] = {}
    reg_by_name: Dict[str, Dict[str, Any]] = {}
    startups_active: List[Dict[str, Any]] = []
    hana_active: List[Dict[str, Any]] = []

    if registry_doc:
        for ent in registry_doc.get("entries", []):
            if not isinstance(ent, dict):
                continue
            eid = str(ent.get("id") or "").strip()
            ename = str(ent.get("name") or "").strip()
            if eid:
                reg_by_id[eid] = ent
            if ename:
                reg_by_name[ename] = ent
            if ent.get("active", False):
                if eid.startswith(("S", "R")):
                    startups_active.append(ent)
                elif eid.startswith("H"):
                    hana_active.append(ent)

    # 2. postclose_steps（优先 ops_doc.meta，缺失时只读解析 log）
    postclose_steps = ops_meta.get("postclose_steps")
    if isinstance(postclose_steps, list):
        norm_steps = []
        for item in postclose_steps:
            if not isinstance(item, dict):
                continue
            st = str(item.get("status") or "").lower()
            if not st:
                st = "ok" if item.get("ok") is not False else "failed"
            norm_steps.append({
                "name": str(item.get("name") or item.get("id") or ""),
                "status": st,
            })
        ok_n = sum(1 for s in norm_steps if s["status"] not in ("failed", "fail", "error"))
        fail_n = len(norm_steps) - ok_n
        postclose_steps = {"total": len(norm_steps), "ok": ok_n, "failed": fail_n, "steps": norm_steps}
    elif not isinstance(postclose_steps, dict):
        postclose_steps = parse_postclose_steps(postclose_log_path)

    # 3. 读取核心子系统状态
    try:
        notify_st = ctx.notify_status() if hasattr(ctx, "notify_status") else {}
        if not isinstance(notify_st, dict):
            notify_st = {}
    except Exception:  # noqa: BLE001
        notify_st = {}

    prewarm_state = _read_json_optional(paths.OUT_DIR / "prewarm_state.json") or {}
    prewarm_plan = _read_json_optional(paths.PANEL_V2_DIR / "prewarm_plan.json") or {}

    # 3.1 读取 7 天健康热力历史（data/panel_v2/ops/health_history.json，纯只读）
    hist_doc: Any = {}
    try:
        if hasattr(ctx, "output_read"):
            hist_doc = ctx.output_read("ops", "health_history", default={})
    except Exception:  # noqa: BLE001
        hist_doc = {}
    history_dates, hist_nodes = _ops_extra.extract_history_7d(hist_doc, ops_meta.get("today"))

    # 4. 组装节点
    nodes: List[Dict[str, Any]] = []
    node_by_id: Dict[str, Dict[str, Any]] = {}

    def _add_node(node: Dict[str, Any]) -> None:
        nid = node["id"]
        if nid not in node_by_id:
            node_by_id[nid] = node
            nodes.append(node)

    # ---- 4.1 聚合入口节点（entry:startup, entry:hana_jobs）
    startup_children = [
        {
            "id": str(e.get("id") or ""),
            "name": str(e.get("name") or ""),
            "title": str(e.get("title") or e.get("name") or ""),
            "schedule": str(e.get("schedule") or "开机/登录"),
            "path": str(e.get("path") or ""),
        }
        for e in startups_active
    ]
    _add_node({
        "id": "entry:startup",
        "reg_id": "S/R",
        "name": "startup_chain",
        "title": "开机启动链",
        "lane": "entry",
        "kind": "group",
        "group": "启动入口",
        "health": "ok",
        "status_text": f"{len(startup_children)} 项现役" if startup_children else "现役入口",
        "redline": False,
        "can_run": False,
        "summary": "Windows 启动文件夹与 Run 键统一入口，拉起守护进程、面板服务与托盘",
        "impact_if_down": "重启电脑后常驻进程与 8810 面板不会自动拉起",
        "recovery_hint": "检查 Startup 目录快捷方式或手动运行 start_panel.bat / daemon_guard",
        "metrics": {
            "count": len(startup_children),
            "children": startup_children,
        },
        "tags": ["guard"],
    })

    # 融合真实 Hana AI 定时班次回执（优先 ops_meta.hana_jobs，缺失时回退登记册 hana_active）
    hana_meta = ops_meta.get("hana_jobs") if isinstance(ops_meta.get("hana_jobs"), dict) else None
    hana_reg_by_name: Dict[str, Dict[str, Any]] = {
        str(e.get("name") or "").strip(): e for e in hana_active if str(e.get("name") or "").strip()
    }
    hana_children: List[Dict[str, Any]] = []
    hana_failed_jobs: List[Dict[str, Any]] = []
    hana_source_ok = False

    if hana_meta is not None and isinstance(hana_meta.get("jobs"), list):
        hana_source_ok = bool(hana_meta.get("source_ok", False))
        for j in hana_meta["jobs"]:
            if not isinstance(j, dict):
                continue
            jid = str(j.get("id") or "").strip()
            if not jid:
                continue
            reg_ent = hana_reg_by_name.get(jid) or reg_by_name.get(jid) or {}
            reg_id = str(j.get("reg_id") or reg_ent.get("id") or "")
            label = str(j.get("label") or reg_ent.get("title") or jid)
            schedule = str(j.get("schedule") or reg_ent.get("schedule") or "")
            actor = str(j.get("actor") or j.get("actorAgentId") or reg_ent.get("owner") or "")
            enabled = bool(j.get("enabled", True))
            last_run = j.get("last_run") or j.get("lastRunAt")
            next_run = j.get("next_run") or j.get("nextRunAt")
            last_status = str(j.get("last_status") or "unknown").strip().lower()
            last_dur = j.get("last_duration_s")
            consec_err = int(j.get("consecutive_errors") if j.get("consecutive_errors") is not None else (j.get("consecutiveErrors") or 0))
            log_nid = f"hana:{jid}"

            raw_jhist = j.get("history_7d")
            if isinstance(raw_jhist, list) and len(raw_jhist) == 7:
                job_hist = [
                    {
                        "date": str(item.get("date") or history_dates[idx]),
                        "status": _ops_extra._norm_hist_status(item.get("status")),
                        "detail": str(item.get("detail") or ""),
                    }
                    for idx, item in enumerate(raw_jhist)
                    if isinstance(item, dict)
                ]
                if len(job_hist) != 7:
                    job_hist = hist_nodes.get(log_nid) or _ops_extra.empty_history_7d(history_dates)
            else:
                job_hist = hist_nodes.get(log_nid) or _ops_extra.empty_history_7d(history_dates)

            child = {
                "id": jid,
                "reg_id": reg_id,
                "label": label,
                "schedule": schedule,
                "actor": actor,
                "enabled": enabled,
                "last_run": last_run,
                "next_run": next_run,
                "last_status": last_status,
                "last_duration_s": last_dur,
                "consecutive_errors": consec_err,
                "has_log": _ops_extra.has_log_for_node(log_nid),
                "log_node_id": log_nid,
                "history_7d": job_hist,
            }
            hana_children.append(child)
            if enabled and (consec_err > 0 or last_status in ("error", "failed")):
                hana_failed_jobs.append(child)
    else:
        for e in hana_active:
            jid = str(e.get("name") or e.get("id") or "").strip()
            log_nid = f"hana:{jid}"
            hana_children.append({
                "id": jid,
                "reg_id": str(e.get("id") or ""),
                "label": str(e.get("title") or jid),
                "schedule": str(e.get("schedule") or ""),
                "actor": str(e.get("owner") or ""),
                "enabled": True,
                "last_run": None,
                "next_run": None,
                "last_status": "unknown",
                "last_duration_s": None,
                "consecutive_errors": 0,
                "has_log": _ops_extra.has_log_for_node(log_nid),
                "log_node_id": log_nid,
                "history_7d": hist_nodes.get(log_nid) or _ops_extra.empty_history_7d(history_dates),
            })

    hana_raw_sum = hana_meta.get("summary") if (hana_meta and isinstance(hana_meta.get("summary"), dict)) else {}
    hana_enabled_cnt = int(
        hana_raw_sum.get("enabled")
        if hana_raw_sum.get("enabled") is not None
        else sum(1 for c in hana_children if c.get("enabled"))
    )
    hana_failed_cnt = len(hana_failed_jobs)
    hana_ok_cnt = int(
        hana_raw_sum.get("ok")
        if hana_raw_sum.get("ok") is not None
        else sum(1 for c in hana_children if c.get("enabled") and c.get("last_status") in ("success", "ok"))
    )
    hana_running_cnt = int(hana_raw_sum.get("running") or 0)
    hana_summary: Dict[str, Any] = {
        "total": int(hana_raw_sum.get("total") if hana_raw_sum.get("total") is not None else len(hana_children)),
        "enabled": hana_enabled_cnt,
        "ok": hana_ok_cnt,
        "failed": hana_failed_cnt,
        "running": hana_running_cnt,
        "source_ok": hana_source_ok,
    }

    if hana_failed_jobs:
        hana_health = "error"
        hana_status_text = f"{hana_failed_cnt} 班次异常"
        failed_names = "、".join(c["label"] for c in hana_failed_jobs[:4])
        hana_recovery = f"异常班次：{failed_names}。请展开班次回执查看失败日志并复核 Hana 宿主状态"
    else:
        hana_health = "ok"
        hana_status_text = f"{len(hana_children)} 班次" if hana_children else "定时巡检"
        hana_recovery = "检查 Hana 客户端是否在线及自动化班次配置"

    _add_node({
        "id": "entry:hana_jobs",
        "reg_id": "H01-H09",
        "name": "hana_jobs",
        "title": "Hana 定时班次",
        "lane": "entry",
        "kind": "group",
        "group": "智能体班次",
        "health": hana_health,
        "status_text": hana_status_text,
        "redline": False,
        "can_run": False,
        "summary": "Hana 宿主定时班次（盘前准备、盘中巡检、盘后对账与周度维护）",
        "impact_if_down": "自动巡检、工单开单与盘后人工复核提醒暂停",
        "recovery_hint": hana_recovery,
        "metrics": {
            "count": len(hana_children),
            "enabled": hana_enabled_cnt,
            "ok": hana_ok_cnt,
            "failed": hana_failed_cnt,
            "source_ok": hana_source_ok,
            "children": hana_children,
        },
        "tags": ["guard", "postclose"],
    })

    # ---- 4.2 计划任务节点（只放现役）
    effective_manual_map: Dict[str, str] = {
        k: str(v) for k, v in SAFE_MAINTENANCE_TASKS.items()
        if not _is_redline_task_name(k, reg_by_name.get(k))
    }
    for k, v in manual_enabled_map.items():
        ks = str(k or "").strip()
        if ks and not _is_redline_task_name(ks, reg_by_name.get(ks)):
            effective_manual_map[ks] = str(v or "")

    tasks_total = 0
    tasks_ok = 0
    tasks_running = 0
    tasks_fail = 0
    tasks_warn = 0
    tasks_retired = 0

    for t in tasks_raw:
        if not isinstance(t, dict):
            continue
        tname = str(t.get("name") or "").strip()
        if not tname:
            continue
        health, status_text = _task_health(t)
        if health == "retired":
            tasks_retired += 1
            continue
        tasks_total += 1
        if health == "ok":
            tasks_ok += 1
        elif health == "running":
            tasks_running += 1
        elif health == "error":
            tasks_fail += 1
        else:
            tasks_warn += 1

        reg = reg_by_name.get(tname) or reg_by_id.get(str(t.get("id") or "")) or {}
        redline = bool(t.get("redline") or reg.get("redline")) or _is_redline_task_name(tname, reg)
        if redline:
            effective_manual_map.pop(tname, None)
        # 红线安全铁律：redline=True 时 can_run 永为 False
        can_run = (not redline) and (tname in effective_manual_map)
        tgroup = str(t.get("group") or reg.get("group") or "计划任务")
        lane = "entry" if (tname in ENTRY_TASKS or tgroup == "服务watchdog") else "runtime"

        tags: List[str] = []
        if lane == "entry":
            tags.append("guard")
        if tname in POSTCLOSE_NAMES:
            tags.append("postclose")
        if tname == "PanelV2_CondWatch":
            tags.append("intraday")

        metrics: Dict[str, Any] = {
            "state": t.get("state"),
            "last_run": t.get("last_run"),
            "last_result": t.get("last_result"),
            "next_run": t.get("next_run"),
            "schedule": t.get("schedule") or reg.get("schedule"),
            "log_path": t.get("log_path") or reg.get("log_path"),
        }
        if tname == "OH_PostCloseChain" and postclose_steps:
            metrics["postclose_ok"] = postclose_steps.get("ok")
            metrics["postclose_total"] = postclose_steps.get("total")
            metrics["postclose_failed"] = postclose_steps.get("failed")

        _add_node({
            "id": f"task:{tname}",
            "reg_id": str(t.get("id") or reg.get("id") or ""),
            "name": tname,
            "title": str(t.get("title") or reg.get("title") or tname),
            "lane": lane,
            "kind": "task",
            "group": tgroup,
            "health": health,
            "status_text": status_text,
            "redline": redline,
            "can_run": can_run,
            "run_key": tname if can_run else None,
            "summary": str(t.get("desc") or reg.get("summary") or ""),
            "impact_if_down": str(t.get("impact_if_down") or reg.get("impact_if_down") or ""),
            "recovery_hint": str(t.get("recovery_hint") or reg.get("recovery_hint") or (
                "可在节点面板点击「一键重跑」或「手动更新」触发" if can_run else "请检查任务计划程序与对应日志"
            )),
            "metrics": metrics,
            "tags": tags,
        })

    # ---- 4.3 常驻进程节点（只放现役）
    daemons_total = 0
    daemons_ok = 0
    daemons_warn = 0
    daemons_down = 0
    daemons_idle = 0
    daemons_retired = 0
    daemon_health_map: Dict[str, str] = {}
    in_session_opt: Optional[bool] = (
        ops_meta.get("in_session") if isinstance(ops_meta.get("in_session"), bool) else None
    )

    for d in daemons_raw:
        if not isinstance(d, dict):
            continue
        dname = str(d.get("name") or "").strip()
        if not dname:
            continue
        reg = reg_by_name.get(dname) or reg_by_id.get(str(d.get("id") or "")) or {}
        is_intraday = bool(d.get("session_bound") or reg.get("session_bound")) or (dname in SESSION_BOUND_DAEMONS)
        health, status_text = _daemon_health(d, in_session=in_session_opt, is_intraday=is_intraday)
        if health == "retired":
            daemons_retired += 1
            continue
        daemons_total += 1
        daemon_health_map[dname] = health
        if health == "ok":
            daemons_ok += 1
        elif health == "warn":
            daemons_warn += 1
        elif health == "error":
            daemons_down += 1
        elif health == "idle":
            daemons_idle += 1

        redline = bool(d.get("redline") or reg.get("redline"))
        lane = "entry" if dname in ENTRY_DAEMONS else "runtime"

        tags = []
        if lane == "entry":
            tags.append("guard")
        if dname in INTRADAY_NAMES:
            tags.append("intraday")
        if dname in ("panel-8810", "finqa-server", "wb2api", "panel_tray"):
            tags.append("service")

        metrics = {
            "pid": d.get("pid"),
            "started_at": d.get("started_at"),
            "signal": d.get("signal"),
            "proc_count": d.get("proc_count"),
            "watchdog": d.get("watchdog"),
            "port": d.get("port") or reg.get("port"),
            "log_path": d.get("log_path") or reg.get("log_path"),
        }

        _add_node({
            "id": f"daemon:{dname}",
            "reg_id": str(d.get("id") or reg.get("id") or ""),
            "name": dname,
            "title": str(d.get("title") or reg.get("title") or dname),
            "lane": lane,
            "kind": "daemon",
            "group": str(d.get("group") or reg.get("group") or "引擎常驻"),
            "health": health,
            "status_text": status_text,
            "redline": redline,
            "can_run": False,  # 常驻进程不走手动 schtasks 触发
            "summary": str(d.get("desc") or reg.get("summary") or ""),
            "impact_if_down": str(d.get("impact_if_down") or reg.get("impact_if_down") or ""),
            "recovery_hint": str(d.get("recovery_hint") or reg.get("recovery_hint") or (
                "红线交易进程，严禁面板直接重启，请在终端按 SOP 排查" if redline else "检查对应日志与看门狗守护状态"
            )),
            "metrics": metrics,
            "tags": tags,
        })

    # ---- 4.4 数据域节点（7 个 hub:*，100% 覆盖 41 份产物）
    fresh_by_key: Dict[str, Dict[str, Any]] = {}
    for item in freshness_raw:
        if isinstance(item, dict) and item.get("key"):
            fresh_by_key[str(item["key"])] = item

    # 合并契约与 freshness 列表中的所有产物 key
    all_artifact_keys: List[str] = sorted(set(contracts.keys()) | set(fresh_by_key.keys()))
    hub_children: Dict[str, List[Dict[str, Any]]] = {spec["id"]: [] for spec in HUB_SPECS}
    artifact_info: Dict[str, Dict[str, Any]] = {}

    artifacts_total = 0
    artifacts_fresh = 0
    artifacts_pending = 0
    artifacts_stale = 0

    for akey in all_artifact_keys:
        c_ent = contracts.get(akey) or {}
        f_ent = fresh_by_key.get(akey) or {}
        state = str(f_ent.get("state") or "未知").strip()
        tier = str(c_ent.get("tier") or "normal").strip()
        prod = c_ent.get("producer") if isinstance(c_ent.get("producer"), dict) else {}
        frule = c_ent.get("freshness_rule") if isinstance(c_ent.get("freshness_rule"), dict) else {}

        artifacts_total += 1
        if state == "新鲜":
            artifacts_fresh += 1
        elif state == "待更新":
            artifacts_pending += 1
        elif state == "陈旧":
            artifacts_stale += 1

        child = {
            "key": akey,
            "label": str(f_ent.get("label") or c_ent.get("label") or akey),
            "tier": tier,
            "state": state,
            "latest": f_ent.get("latest"),
            "cadence": str(f_ent.get("cadence") or prod.get("cadence") or ""),
            "chain_step": prod.get("chain_step"),
            "owner": str(c_ent.get("owner") or ""),
            "check_by": str(frule.get("check_by") or ""),
            "depends_on": list(c_ent.get("depends_on") or []),
            "source": str(f_ent.get("source") or ""),
            "path": str(c_ent.get("path") or ""),
        }
        artifact_info[akey] = child
        hid = _hub_for_artifact(akey)
        hub_children.setdefault(hid, []).append(child)

    for spec in HUB_SPECS:
        hid = spec["id"]
        children = hub_children.get(hid, [])
        crit_stale = [c for c in children if c["tier"] == "critical" and c["state"] == "陈旧"]
        any_stale = [c for c in children if c["state"] == "陈旧"]
        any_pending = [c for c in children if c["state"] == "待更新"]
        fresh_cnt = sum(1 for c in children if c["state"] == "新鲜")

        if crit_stale:
            h_health = "error"
            h_status = f"{len(crit_stale)} 项关键陈旧"
        elif any_stale or any_pending:
            h_health = "warn"
            h_status = f"{len(any_stale)} 陈旧 / {len(any_pending)} 待更新" if any_stale else f"{len(any_pending)} 项待更新"
        else:
            h_health = "ok"
            h_status = f"{fresh_cnt}/{len(children)} 新鲜" if children else "就绪"

        hint = spec["recovery_hint"]
        if crit_stale:
            names = "、".join(f"{c['label']}({c['key']})" for c in crit_stale[:4])
            hint = f"关键产物陈旧：{names}。{hint}"

        tags = ["data"]
        if hid in ("hub:kline", "hub:sector_amv", "hub:selection", "hub:sentiment", "hub:ops"):
            tags.append("postclose")
        if hid in ("hub:portfolio", "hub:sector_amv", "hub:kline"):
            tags.append("intraday")

        _add_node({
            "id": hid,
            "reg_id": hid,
            "name": spec["name"],
            "title": spec["title"],
            "lane": "data",
            "kind": "data_hub",
            "group": "数据域",
            "health": h_health,
            "status_text": h_status,
            "redline": False,
            "can_run": False,
            "summary": spec["summary"],
            "impact_if_down": spec["impact_if_down"],
            "recovery_hint": hint,
            "metrics": {
                "total": len(children),
                "fresh": fresh_cnt,
                "pending": len(any_pending),
                "stale": len(any_stale),
                "critical_stale": [c["key"] for c in crit_stale],
                "children": children,
            },
            "tags": tags,
        })

    # ---- 4.5 三个核心总线节点（core:quotes, core:notify, core:prewarm）
    tick_h = daemon_health_map.get("tick_feed", "ok")
    panel_h = daemon_health_map.get("panel-8810", "ok")
    in_session = bool(ops_meta.get("in_session"))
    if panel_h == "error":
        q_health, q_status = "error", "面板服务已停"
    elif tick_h == "error" and in_session:
        q_health, q_status = "warn", "tick_feed 已停"
    elif tick_h == "warn":
        q_health, q_status = "warn", "行情源告警"
    else:
        q_health, q_status = "ok", "盘中活跃" if in_session else "就绪"

    _add_node({
        "id": "core:quotes",
        "reg_id": "core:quotes",
        "name": "quotes",
        "title": "实时行情总线",
        "lane": "data",
        "kind": "core_bus",
        "group": "核心总线",
        "health": q_health,
        "status_text": q_status,
        "redline": False,
        "can_run": False,
        "summary": "面板实时行情与五档/分时通道（eltdx + tick_feed + 8810 core.quotes）",
        "impact_if_down": "K 线实时分时、自选池跳价、盘中看板与预警评估失去实时报价",
        "recovery_hint": "检查 tick_feed 与 panel-8810 状态及行情源连通性",
        "metrics": {
            "tick_feed": tick_h,
            "panel_8810": panel_h,
            "in_session": in_session,
        },
        "tags": ["intraday", "data"],
    })

    # core:notify
    n_enabled = bool(notify_st.get("enabled"))
    n_configured = bool(notify_st.get("configured"))
    n_fails = int(notify_st.get("consecutive_fails") or 0)
    if n_fails >= 3:
        n_health, n_status = "error", f"连续失败 {n_fails} 次"
    elif n_fails > 0:
        n_health, n_status = "warn", f"最近失败 {n_fails} 次"
    elif not n_configured:
        n_health, n_status = "warn", "未配置凭据"
    elif not n_enabled:
        n_health, n_status = "idle", "已关闭"
    else:
        n_health, n_status = "ok", "正常"

    _add_node({
        "id": "core:notify",
        "reg_id": "core:notify",
        "name": "notify",
        "title": "预警 QQ 推送总线",
        "lane": "data",
        "kind": "core_bus",
        "group": "核心总线",
        "health": n_health,
        "status_text": n_status,
        "redline": False,
        "can_run": False,
        "summary": "全系统唯一 QQ 推送通道（仅服务盘中预警提醒，core.notify）",
        "impact_if_down": "盘中预警命中后无法送达 QQ",
        "recovery_hint": str(notify_st.get("last_error") or "检查 /api/notify/status 与 QQ 机器人凭据"),
        "metrics": {
            "channel": notify_st.get("channel") or "qq",
            "enabled": n_enabled,
            "configured": n_configured,
            "queued": int(notify_st.get("queued") or 0),
            "sent": int(notify_st.get("sent") or 0),
            "failed": int(notify_st.get("failed") or 0),
            "consecutive_fails": n_fails,
            "last_ok_ts": notify_st.get("last_ok_ts"),
            "last_error": notify_st.get("last_error"),
        },
        "tags": ["intraday"],
    })

    # core:prewarm
    pw_tasks = prewarm_plan.get("tasks") if isinstance(prewarm_plan.get("tasks"), list) else []
    pw_done = prewarm_state.get("done") if isinstance(prewarm_state.get("done"), dict) else {}
    pw_failed = prewarm_state.get("failed") if isinstance(prewarm_state.get("failed"), dict) else {}
    pw_total = len(pw_tasks)
    pw_done_cnt = len(pw_done)
    pw_fail_cnt = len(pw_failed)
    if pw_fail_cnt > 0:
        pw_health, pw_status = "warn", f"{pw_done_cnt}/{pw_total or pw_done_cnt}（{pw_fail_cnt} 失败）"
    elif pw_done_cnt > 0:
        pw_health, pw_status = "ok", f"{pw_done_cnt}/{pw_total or pw_done_cnt} 已热"
    else:
        pw_health, pw_status = "idle", "待预热"

    _add_node({
        "id": "core:prewarm",
        "reg_id": "core:prewarm",
        "name": "prewarm",
        "title": "盘后缓存预热",
        "lane": "data",
        "kind": "core_bus",
        "group": "核心总线",
        "health": pw_health,
        "status_text": pw_status,
        "redline": False,
        "can_run": False,
        "summary": "盘后数据就绪后按 prewarm_plan.json 依次预热高耗时读端点",
        "impact_if_down": "首次打开板块/自选/温度计页面时首屏加载偏慢（不影响数据正确性）",
        "recovery_hint": "检查 prewarm_plan.json 中失败路径是否已迁移或退役" if pw_fail_cnt else "盘后自动运行，无需干预",
        "metrics": {
            "expected": prewarm_state.get("expected"),
            "total": pw_total,
            "done": pw_done_cnt,
            "failed": pw_fail_cnt,
            "last_run_at": prewarm_state.get("last_run_at"),
            "last_elapsed_ms": prewarm_state.get("last_elapsed_ms"),
            "failed_paths": sorted(pw_failed.keys())[:10],
        },
        "tags": ["postclose"],
    })

    # ---- 4.6 插件节点（全部 19 个 panel-v2 插件）
    plugin_records = _load_plugin_records(request)
    plugin_consumed_artifacts: Dict[str, Set[str]] = {}
    plugin_consumed_hubs: Dict[str, Set[str]] = {}
    plugin_depends_map: Dict[str, Set[str]] = {}

    # 第一轮：收集每个插件的消费关系与加载态
    for pid in sorted(plugin_records.keys()):
        rec = plugin_records[pid]
        m = getattr(rec, "manifest", None)
        consumed_arts: Set[str] = set(PLUGIN_IMPLICIT_ARTIFACTS.get(pid, ()))
        consumed_hubs: Set[str] = set()
        deps: Set[str] = set()

        if m is not None:
            for ak in getattr(m, "panel_read", ()) or ():
                consumed_arts.add(str(ak))
                consumed_hubs.add(_hub_for_artifact(str(ak)))
            for ak in getattr(m, "json_read", ()) or ():
                consumed_arts.add(str(ak))
                consumed_hubs.add(_hub_for_artifact(str(ak)))
            for db_name in getattr(m, "data_read", ()) or ():
                db_s = str(db_name)
                if db_s in DB_TO_HUB:
                    consumed_hubs.add(DB_TO_HUB[db_s])
                for ak in DB_TO_ARTIFACTS.get(db_s, ()):
                    consumed_arts.add(ak)
            for td in getattr(m, "text_read", ()) or ():
                td_s = str(td)
                if td_s in TEXT_TO_HUB:
                    consumed_hubs.add(TEXT_TO_HUB[td_s])
            for dep in getattr(m, "depends", ()) or ():
                deps.add(str(dep))

        for ak in consumed_arts:
            consumed_hubs.add(_hub_for_artifact(ak))

        if pid == "valuation" and not consumed_hubs:
            consumed_hubs.add("hub:kline")

        plugin_consumed_artifacts[pid] = consumed_arts
        plugin_consumed_hubs[pid] = consumed_hubs
        plugin_depends_map[pid] = deps

    # 补充已知跨插件依赖
    for up_pid, dn_pid, _ in KNOWN_CROSS_PLUGIN_EDGES:
        if up_pid in plugin_records and dn_pid in plugin_records:
            plugin_depends_map.setdefault(dn_pid, set()).add(up_pid)

    # 第二轮：计算插件健康态（含 critical 产物陈旧降级）
    plugins_total = 0
    plugins_ok = 0
    plugins_degraded = 0
    plugins_error = 0
    plugins_disabled = 0

    for pid in sorted(plugin_records.keys()):
        rec = plugin_records[pid]
        m = getattr(rec, "manifest", None)
        enabled = bool(getattr(rec, "enabled", True))
        ok = bool(getattr(rec, "ok", True))
        err = getattr(rec, "error", None)
        load_ms = float(getattr(rec, "load_ms", 0.0) or 0.0)

        cards = list(getattr(getattr(m, "frontend", None), "cards", ()) or ()) if m else []
        backend_only = len(cards) == 0
        card_key = f"{pid}::{cards[0].id}" if cards else None
        display_name = str(getattr(m, "name", "") or pid)
        version = str(getattr(m, "version", "") or "")

        stale_upstream: List[Dict[str, str]] = []
        for ak in sorted(plugin_consumed_artifacts.get(pid, set())):
            ai = artifact_info.get(ak)
            if ai and ai.get("tier") == "critical" and ai.get("state") == "陈旧":
                stale_upstream.append({"key": ak, "label": str(ai.get("label") or ak), "latest": str(ai.get("latest") or "")})

        plugins_total += 1
        if not enabled:
            p_health, p_status = "retired", "已禁用"
            plugins_disabled += 1
            p_hint = "插件已在 plugin.json 中设置 enabled=false"
        elif not ok:
            p_health, p_status = "error", "加载失败"
            plugins_error += 1
            p_hint = f"插件加载报错：{err or '未知错误'}，请检查后端代码与 manifest"
        elif stale_upstream:
            p_health, p_status = "degraded", "降级"
            plugins_degraded += 1
            names = "、".join(f"{x['label']}({x['key']})" for x in stale_upstream[:4])
            p_hint = f"上游关键产物陈旧：{names}。请先修复对应盘后链步骤后刷新"
        else:
            p_health, p_status = "ok", "正常"
            plugins_ok += 1
            p_hint = "运行正常"

        _add_node({
            "id": f"plugin:{pid}",
            "reg_id": f"plugin:{pid}",
            "name": pid,
            "title": display_name,
            "lane": "plugins",
            "kind": "plugin",
            "group": "后端服务插件" if backend_only else "面板页面插件",
            "health": p_health,
            "status_text": p_status,
            "redline": False,
            "can_run": False,
            "version": version,
            "load_ms": round(load_ms, 2),
            "backend_only": backend_only,
            "card_key": card_key,
            "summary": f"{display_name}插件（v{version or '?'}，{'仅后端接口' if backend_only else f'卡片 {card_key}'}）",
            "impact_if_down": f"面板「{display_name}」页面或接口不可用",
            "recovery_hint": p_hint,
            "metrics": {
                "version": version,
                "load_ms": round(load_ms, 2),
                "enabled": enabled,
                "ok": ok,
                "error": err,
                "backend_only": backend_only,
                "card_key": card_key,
                "stale_upstream": stale_upstream,
                "consumed_artifacts": sorted(plugin_consumed_artifacts.get(pid, set())),
            },
            "tags": ["plugin"],
        })

    # 第三轮：若依赖插件本身加载失败（error），把下游 ok 插件标为 degraded
    for pid, deps in plugin_depends_map.items():
        node = node_by_id.get(f"plugin:{pid}")
        if not node or node["health"] != "ok":
            continue
        bad_deps = [d for d in sorted(deps) if node_by_id.get(f"plugin:{d}", {}).get("health") == "error"]
        if bad_deps:
            node["health"] = "degraded"
            node["status_text"] = "降级"
            node["recovery_hint"] = f"上游依赖插件异常：{', '.join(bad_deps)}"
            node["metrics"]["failed_depends"] = bad_deps
            plugins_ok -= 1
            plugins_degraded += 1

    # 4.7 注入每个节点的 has_log 与 7 天健康热力 history_7d
    for node in nodes:
        nid = node["id"]
        kind = node["kind"]
        metrics = node.setdefault("metrics", {})
        metrics["has_log"] = _ops_extra.has_log_for_node(nid)

        if kind == "data_hub":
            member_series: List[List[Dict[str, str]]] = []
            member_labels: List[str] = []
            for ch in metrics.get("children") or []:
                akey = str(ch.get("key") or "")
                s = hist_nodes.get(f"artifact:{akey}")
                if s:
                    member_series.append(s)
                    member_labels.append(str(ch.get("label") or akey))
            metrics["history_7d"] = (
                _ops_extra.aggregate_history_7d(history_dates, member_series, member_labels=member_labels)
                if member_series
                else (hist_nodes.get(nid) or _ops_extra.empty_history_7d(history_dates))
            )
        elif kind == "plugin":
            pid = node["name"]
            member_series = []
            member_labels = []
            direct_p = hist_nodes.get(nid)
            if direct_p:
                member_series.append(direct_p)
                member_labels.append(node["title"])
            for akey in sorted(plugin_consumed_artifacts.get(pid, set())):
                s = hist_nodes.get(f"artifact:{akey}")
                if s:
                    member_series.append(s)
                    ai = artifact_info.get(akey) or {}
                    member_labels.append(str(ai.get("label") or akey))
            metrics["history_7d"] = (
                _ops_extra.aggregate_history_7d(history_dates, member_series, member_labels=member_labels)
                if member_series
                else _ops_extra.empty_history_7d(history_dates)
            )
        elif nid == "entry:hana_jobs":
            if nid in hist_nodes:
                metrics["history_7d"] = hist_nodes[nid]
            else:
                h_series = [c["history_7d"] for c in hana_children if isinstance(c.get("history_7d"), list)]
                h_labels = [str(c.get("label") or c.get("id") or "") for c in hana_children if isinstance(c.get("history_7d"), list)]
                metrics["history_7d"] = _ops_extra.aggregate_history_7d(
                    history_dates, h_series, member_labels=h_labels
                )
        else:
            metrics["history_7d"] = hist_nodes.get(nid) or _ops_extra.empty_history_7d(history_dates)

    # 5. 构建有向边
    edges: List[Dict[str, Any]] = []
    seen_edges: Set[Tuple[str, str, str]] = set()

    def _edge_health(src_id: str, dst_id: str, rel: str) -> Tuple[str, bool]:
        sh = node_by_id.get(src_id, {}).get("health", "ok")
        dh = node_by_id.get(dst_id, {}).get("health", "ok")
        if sh == "error" or (rel == "guards" and dh == "error"):
            return "error", True
        if sh == "running":
            return "running", True
        if sh == "warn" or dh == "degraded" or (rel == "guards" and dh == "warn"):
            return "warn", True
        if sh in ("idle", "retired") or dh in ("idle", "retired"):
            return "idle", False
        return "ok", True

    def _add_edge(src: str, dst: str, rel: str, label: str, tags: Iterable[str] = ()) -> None:
        if src == dst or src not in node_by_id or dst not in node_by_id:
            return
        key = (src, dst, rel)
        if key in seen_edges:
            return
        seen_edges.add(key)
        eh, anim = _edge_health(src, dst, rel)
        edges.append({
            "id": f"e:{len(edges) + 1}",
            "from": src,
            "to": dst,
            "rel": rel,
            "label": label,
            "health": eh,
            "animated": anim,
            "tags": sorted(set(tags)),
        })

    # 5.1 解析登记册显式边（如有）
    if registry_doc and isinstance(registry_doc.get("edges"), list):
        def _resolve_reg_endpoint(ref: str) -> Optional[str]:
            ref = str(ref or "").strip()
            if not ref:
                return None
            if ref.startswith("artifact:"):
                return _hub_for_artifact(ref[len("artifact:"):])
            if ref.startswith(("plugin:", "hub:", "core:", "entry:", "task:", "daemon:")):
                return ref if ref in node_by_id else None
            if ref.startswith(("S", "R")):
                return "entry:startup"
            if ref.startswith("H"):
                return "entry:hana_jobs"
            ent = reg_by_id.get(ref) or reg_by_name.get(ref)
            if ent:
                ename = str(ent.get("name") or "")
                if f"task:{ename}" in node_by_id:
                    return f"task:{ename}"
                if f"daemon:{ename}" in node_by_id:
                    return f"daemon:{ename}"
            return None

        for re_item in registry_doc.get("edges", []):
            if not isinstance(re_item, dict):
                continue
            src = _resolve_reg_endpoint(re_item.get("from", ""))
            dst = _resolve_reg_endpoint(re_item.get("to", ""))
            rel = str(re_item.get("rel") or "serves").strip()
            if rel == "connects":
                rel = "serves"
            if rel not in ("guards", "triggers", "produces", "consumes", "serves", "depends"):
                rel = "serves"
            label = str(re_item.get("label") or rel)
            if src and dst:
                etags: List[str] = []
                if rel == "guards":
                    etags.append("guard")
                if src in ("task:OH_PostCloseChain", "task:OH_BoardWeekly"):
                    etags.append("postclose")
                if src.startswith("daemon:") and src[len("daemon:"):] in INTRADAY_NAMES:
                    etags.append("intraday")
                _add_edge(src, dst, rel, label, etags)

    # 5.2 补齐基础静态守护/产出/总线边（去重，保证并行期与真源期均连通）
    for src, dst, rel, label, etags in FALLBACK_STATIC_EDGES:
        _add_edge(src, dst, rel, label, etags)

    # 5.3 数据域 / 核心总线 -> 插件消费边
    for pid in sorted(plugin_records.keys()):
        pnode_id = f"plugin:{pid}"
        m = getattr(plugin_records[pid], "manifest", None)
        for hid in sorted(plugin_consumed_hubs.get(pid, set())):
            h_title = node_by_id.get(hid, {}).get("title", hid)
            _add_edge(hid, pnode_id, "consumes", f"读取{h_title}", ("data", "plugin"))
        if m is not None and (getattr(m, "quotes_read", False) or getattr(m, "feed_read", False)):
            _add_edge("core:quotes", pnode_id, "serves", "实时行情", ("intraday", "plugin"))
        if pid == "alert":
            _add_edge("core:notify", pnode_id, "serves", "推送通道", ("intraday", "plugin"))

    # 5.4 插件间依赖与已知跨插件消费边
    for pid, deps in sorted(plugin_depends_map.items()):
        for dep in sorted(deps):
            label = "插件依赖"
            for up, dn, lbl in KNOWN_CROSS_PLUGIN_EDGES:
                if up == dep and dn == pid:
                    label = lbl
                    break
            _add_edge(f"plugin:{dep}", f"plugin:{pid}", "depends", label, ("plugin",))

    # 6. 故障聚类与前向 BFS 波及分析
    outgoing: Dict[str, List[str]] = {}
    incoming: Dict[str, List[str]] = {}
    for e in edges:
        outgoing.setdefault(e["from"], []).append(e["to"])
        incoming.setdefault(e["to"], []).append(e["from"])

    def _bfs_affected(root_id: str) -> List[str]:
        visited: List[str] = [root_id]
        seen: Set[str] = {root_id}
        q: deque[str] = deque([root_id])
        while q:
            cur = q.popleft()
            for nxt in outgoing.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    visited.append(nxt)
                    q.append(nxt)
        return visited

    root_fault_ids: Set[str] = set()
    raw_incidents: List[Dict[str, Any]] = []

    # 6.1 任务/常驻/插件/核心总线根因
    for node in nodes:
        nid = node["id"]
        kind = node["kind"]
        health = node["health"]
        if kind == "task" and health in ("error", "warn"):
            root_fault_ids.add(nid)
            sev = "error" if health == "error" else "warn"
            affected = _bfs_affected(nid)
            detail = f"状态={node['status_text']}"
            if node["metrics"].get("last_result") is not None:
                detail += f"，退出码={node['metrics']['last_result']}"
            if node["metrics"].get("last_run"):
                detail += f"，上次运行={node['metrics']['last_run']}"
            failed_steps: List[str] = []
            if node.get("name") == "OH_PostCloseChain" and isinstance(postclose_steps, dict):
                failed_steps = [
                    str(s.get("name") or s.get("id") or "")
                    for s in (postclose_steps.get("steps") or [])
                    if isinstance(s, dict) and str(s.get("status") or "").lower() in ("failed", "fail", "error")
                ]
            inc_item: Dict[str, Any] = {
                "id": f"inc:{nid}",
                "severity": sev,
                "title": f"计划任务「{node['title']}」{node['status_text']}",
                "detail": detail,
                "root_node_id": nid,
                "affected_node_ids": affected,
                "recovery_hint": node["recovery_hint"],
                "can_run": bool(node.get("can_run") and not node.get("redline")),
                "redline": bool(node.get("redline")),
                "run_key": node.get("name") if (node.get("can_run") and not node.get("redline")) else None,
                "has_log": bool(node["metrics"].get("has_log")),
            }
            if failed_steps:
                inc_item["failed_steps"] = failed_steps
            raw_incidents.append(inc_item)
        elif kind == "daemon" and health in ("error", "warn"):
            root_fault_ids.add(nid)
            sev = "error" if health == "error" else "warn"
            affected = _bfs_affected(nid)
            detail = f"常驻状态={node['status_text']}"
            if node["metrics"].get("watchdog"):
                detail += f"，watchdog={node['metrics']['watchdog']}"
            raw_incidents.append({
                "id": f"inc:{nid}",
                "severity": sev,
                "title": f"常驻进程「{node['title']}」{node['status_text']}",
                "detail": detail,
                "root_node_id": nid,
                "affected_node_ids": affected,
                "recovery_hint": node["recovery_hint"],
                "can_run": False,
                "redline": bool(node.get("redline")),
                "has_log": bool(node["metrics"].get("has_log")),
            })
        elif kind == "plugin" and health == "error":
            root_fault_ids.add(nid)
            affected = _bfs_affected(nid)
            raw_incidents.append({
                "id": f"inc:{nid}",
                "severity": "error",
                "title": f"插件「{node['title']}」加载失败",
                "detail": str(node["metrics"].get("error") or "加载异常"),
                "root_node_id": nid,
                "affected_node_ids": affected,
                "recovery_hint": node["recovery_hint"],
            })
        elif kind == "core_bus" and health == "error":
            root_fault_ids.add(nid)
            affected = _bfs_affected(nid)
            raw_incidents.append({
                "id": f"inc:{nid}",
                "severity": "error",
                "title": f"核心总线「{node['title']}」异常",
                "detail": node["status_text"],
                "root_node_id": nid,
                "affected_node_ids": affected,
                "recovery_hint": node["recovery_hint"],
            })
        elif nid == "entry:hana_jobs" and health == "error":
            root_fault_ids.add(nid)
            affected = _bfs_affected(nid)
            failed_desc = "、".join(
                f"{c['label']}(连错{c['consecutive_errors']}次)" if c["consecutive_errors"] > 0 else f"{c['label']}({c['last_status']})"
                for c in hana_failed_jobs[:4]
            )
            raw_incidents.append({
                "id": f"inc:{nid}",
                "severity": "error",
                "title": f"Hana 定时班次异常（{len(hana_failed_jobs)} 项失败）",
                "detail": failed_desc or node["status_text"],
                "root_node_id": nid,
                "affected_node_ids": affected,
                "recovery_hint": node["recovery_hint"],
            })

    # 6.2 无上游根故障解释的 critical 陈旧数据域
    for node in nodes:
        if node["kind"] != "data_hub" or node["health"] != "error":
            continue
        nid = node["id"]
        # 检查是否存在已登记的根故障上游指向本数据域
        explained = any(up in root_fault_ids for up in incoming.get(nid, ()))
        if explained:
            continue
        affected = _bfs_affected(nid)
        stale_keys = node["metrics"].get("critical_stale") or []
        raw_incidents.append({
            "id": f"inc:{nid}",
            "severity": "error",
            "title": f"数据域「{node['title']}」关键产物陈旧",
            "detail": f"陈旧关键产物：{', '.join(stale_keys)}" if stale_keys else node["status_text"],
            "root_node_id": nid,
            "affected_node_ids": affected,
            "recovery_hint": node["recovery_hint"],
        })

    # error 优先，其次按波及节点数降序
    incidents = sorted(
        raw_incidents,
        key=lambda x: (0 if x["severity"] == "error" else 1, -len(x["affected_node_ids"]), x["id"]),
    )

    # 7. 顶层 meta & summary
    meta_out: Dict[str, Any] = {
        "updated_at": ops_meta.get("updated_at"),
        "today": ops_meta.get("today"),
        "trade_date": ops_meta.get("trade_date"),
        "is_trading_day": ops_meta.get("is_trading_day"),
        "in_session": ops_meta.get("in_session"),
        "registry_format": registry_format,
        "registry_path": str(reg_path),
        "postclose_steps": postclose_steps,
        "history_dates": history_dates,
        "hana_summary": hana_summary,
        "manual_enabled": effective_manual_map,
    }
    if refresh_info is not None:
        meta_out["_refresh"] = refresh_info

    summary_out: Dict[str, Any] = {
        "plugins_total": plugins_total,
        "plugins_ok": plugins_ok,
        "plugins_degraded": plugins_degraded,
        "plugins_error": plugins_error,
        "plugins_disabled": plugins_disabled,
        "tasks_total": tasks_total,
        "tasks_ok": tasks_ok,
        "tasks_running": tasks_running,
        "tasks_fail": tasks_fail,
        "tasks_warn": tasks_warn,
        "tasks_retired": tasks_retired,
        "daemons_total": daemons_total,
        "daemons_ok": daemons_ok,
        "daemons_warn": daemons_warn,
        "daemons_down": daemons_down,
        "daemons_idle": daemons_idle,
        "daemons_retired": daemons_retired,
        "artifacts_total": artifacts_total,
        "artifacts_fresh": artifacts_fresh,
        "artifacts_pending": artifacts_pending,
        "artifacts_stale": artifacts_stale,
        "incidents_count": len(incidents),
    }

    return {
        "ok": True,
        "meta": meta_out,
        "summary": summary_out,
        "lanes": LANES,
        "nodes": nodes,
        "edges": edges,
        "incidents": incidents,
        "ops": ops_doc,
    }
