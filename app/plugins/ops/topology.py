# -*- coding: utf-8 -*-
"""ops 插件：动态运维拓扑聚合与因果故障传播（纯只读）。"""
from __future__ import annotations

import json
import re
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.core import paths
from app.core.contract import load_manifest
from app.shared.plugin_kit import load_sibling_module

_ops_extra = load_sibling_module(__file__, __package__ or "", "ops", "ops_extra")

LANES: List[Dict[str, Any]] = [
    {"id": "entry", "title": "启动与守护", "subtitle": "开机入口 · 看门狗 · 保活任务 · Hana 班次", "order": 1},
    {"id": "runtime", "title": "后台任务与常驻", "subtitle": "盘中实时常驻 · 盘后/维护任务 · Web/网关服务", "order": 2},
    {"id": "data", "title": "数据域与总线", "subtitle": "7 大数据域（41 份产物）· 行情/推送/预热总线", "order": 3},
    {"id": "plugins", "title": "面板插件", "subtitle": "19 个 panel-v2 插件页面与后端服务", "order": 4},
]

_HUB_ROWS: Tuple[Tuple[str, str, str, str, str, str], ...] = (
    ("hub:kline", "kline", "K 线与基础行情库",
     "日线 K 线库、THS 指数库、股票名称表、拼音索引、盘中快照",
     "K 线图、分时图、选股与多插件基础行情口径缺数或滞后",
     "检查盘后主链 track/stock_names 步或手动重跑 OH_PostCloseChain"),
    ("hub:sector_amv", "sector_amv", "板块与活跃市值",
     "0AMV 板块库、THS 板块池、大盘双轨状态、主线池、仓位上限与 HCL",
     "板块排行、主线池状态机、活跃市值与仓位上限展示滞后",
     "检查盘后主链 amv/board/amv_mainline 步或盘中 tick_feed 状态"),
    ("hub:selection", "selection", "选股与打分",
     "盘后/盘中选股快照、ETF 日度快照、六维打分、选股池与筛选偏好",
     "选股页、ETF 筛选与个股六维打分停留在旧交易日",
     "检查盘后主链 selectionsnap/etf_snapshot/stock_score 步"),
    ("hub:sentiment", "sentiment", "情绪与温度计",
     "情绪快照、880008 点位/主力资金序列、恐慌广度、大霄观测产物",
     "情绪温度计、恐慌广度与大霄观测页面降级或缺少当日点位",
     "检查盘后主链 eod/index_880008/index_flow/panic/daxiao_obs 步"),
    ("hub:portfolio", "portfolio", "持仓·自选与预警",
     "仪表盘汇总、持仓快照、作战表、自选池及行情、关注池关键位、预警待办",
     "仪表盘、自选池、预警页或持仓状态刷新延迟",
     "检查 dashboard_builder / alert_todo_builder / tick_feed 常驻进程"),
    ("hub:knowledge", "knowledge", "知识库与快讯",
     "概念追踪知识库、每日复盘 MD、事件台账 JSON 与快讯事件库 news.db",
     "概念追踪、每日复盘、事件时间轴或快讯消息页无法读取最新内容",
     "检查夏天-activity 知识库目录或手动触发快讯抓取"),
    ("hub:ops", "ops", "运维与监控快照",
     "后台监控聚合快照 ops_status.json 及运维观测状态",
     "后台看板停留在历史快照，无法及时反映最新任务与常驻状态",
     "点击顶部「刷新重算」或检查盘后主链 opssnap 步"),
)
HUB_SPECS: List[Dict[str, str]] = [
    {"id": i, "name": n, "title": t, "summary": s, "impact_if_down": imp, "recovery_hint": rec}
    for i, n, t, s, imp, rec in _HUB_ROWS
]

_HUB_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "hub:kline": ("track_pool", "ths_index", "stock_names", "pinyin_index", "kline_indicator_settings", "intraday"),
    "hub:sector_amv": (
        "amv_board", "ths_board", "amv_live", "amv_live_sector_track", "amv_regime_latest",
        "amv_breadth_latest", "amv_mainline_latest", "amv_mainline_v3_latest",
        "position_cap_latest", "all_a_latest", "etf_sector_map", "hcl_latest",
    ),
    "hub:selection": (
        "selection_latest", "selection_live", "selection_pool", "selection_filter",
        "etf_snapshot_latest", "score", "dna_events_latest",
    ),
    "hub:sentiment": ("sentiment", "thermometer_880008", "index_flow_series_880008", "panic_breadth", "daxiao"),
    "hub:portfolio": (
        "dashboard", "battle_plan", "positions", "real_positions", "watchlist",
        "watchlist_quotes", "watchlist_enrich_cache", "focus_levels",
        "alert_todo", "alert_plan_persistent", "risk_badges_latest",
    ),
    "hub:ops": ("ops",),
}
ARTIFACT_TO_HUB: Dict[str, str] = {k: h for h, ks in _HUB_ARTIFACTS.items() for k in ks}

DB_TO_HUB: Dict[str, str] = {
    "track_pool.db": "hub:kline", "ths_index.db": "hub:kline",
    "amv_board.db": "hub:sector_amv", "ths_board.db": "hub:sector_amv", "amv_minute.db": "hub:sector_amv",
    "buy_signal.db": "hub:selection", "news.db": "hub:knowledge",
}
DB_TO_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "track_pool.db": ("track_pool",), "ths_index.db": ("ths_index",),
    "amv_board.db": ("amv_board",), "ths_board.db": ("ths_board",),
    "buy_signal.db": (), "news.db": (),
}
TEXT_TO_HUB: Dict[str, str] = {
    "concept_tracking": "hub:knowledge", "daily_review": "hub:knowledge", "event_ledger": "hub:knowledge",
}
PLUGIN_IMPLICIT_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "daxiao": ("daxiao",), "score": ("score",),
    "thermometer": ("thermometer_880008", "sentiment"), "emotion": ("sentiment",),
}
KNOWN_CROSS_PLUGIN_EDGES: Tuple[Tuple[str, str, str], ...] = (
    ("emotion", "thermometer", "情绪分项"), ("ops", "thermometer", "恐慌广度"),
    ("score", "sector", "个股六维打分"), ("kline", "intraday", "分时/K 线底座"),
)
ENTRY_DAEMONS: Set[str] = {"daemon_guard", "watchdog"}
ENTRY_TASKS: Set[str] = {"PanelV2_KeepAlive", "PanelV2_CondWatch", "wb2api-watchdog"}
INTRADAY_NAMES: Set[str] = {"tick_feed", "dashboard_builder", "alert_todo_builder", "wake_eval", "alert_eval"}
SESSION_BOUND_DAEMONS: Set[str] = {"tick_feed", "wake_eval", "alert_eval", "alert_todo_builder"}
POSTCLOSE_NAMES: Set[str] = {"OH_PostCloseChain", "OH_BoardWeekly", "HanaTrack_Daily18_Resume"}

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

FALLBACK_STATIC_EDGES: Tuple[Tuple[str, str, str, str, Tuple[str, ...]], ...] = (
    ("entry:startup", "daemon:daemon_guard", "triggers", "开机拉起守护", ("guard",)),
    ("entry:startup", "daemon:panel-8810", "triggers", "启动面板服务", ("guard",)),
    ("entry:startup", "daemon:panel_tray", "triggers", "启动托盘入口", ("guard",)),
    ("daemon:daemon_guard", "daemon:watchdog", "guards", "脱离会话守护", ("guard",)),
    ("daemon:daemon_guard", "daemon:dashboard_builder", "guards", "守护仪表盘聚合", ("guard",)),
    ("daemon:daemon_guard", "daemon:alert_todo_builder", "guards", "守护预警待办", ("guard",)),
    ("daemon:watchdog", "daemon:tick_feed", "guards", "盘中看门狗", ("guard", "intraday")),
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


def _read_json_optional(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _read_text_tail(path: Path, max_bytes: int = 128 * 1024) -> str:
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


_TS_PFX = r"^\[(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\]"
_DATE_RE = re.compile(_TS_PFX)
_START_RE = re.compile(_TS_PFX + r"\s+>>>\s+\[([^\]]+)\]\s+([^:]+)")
_END_RE = re.compile(_TS_PFX + r"\s+<<<\s+\[([^\]]+)\]\s+exit=(-?\d+)(?:\s*\((\d+(?:\.\d+)?)s\))?")
_TIMEOUT_RE = re.compile(_TS_PFX + r"\s+<<<\s+\[([^\]]+)\]\s+超时\s*(\d+(?:\.\d+)?)s")
_SKIP_RE = re.compile(_TS_PFX + r"\s+---\s+\[([^\]]+)\]\s*(.*)")


def parse_postclose_steps(log_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """只读解析 postclose_chain.log 最近一轮步骤执行情况。"""
    p = log_path or (paths.WS / "OH-Works" / "定时日志" / "postclose_chain.log")
    text = _read_text_tail(p)
    if not text:
        return None
    lines = text.splitlines()
    last_date = next((m.group(1) for ln in reversed(lines) if (m := _DATE_RE.match(ln))), None)
    if not last_date:
        return None

    steps_map: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []

    def _ensure(sid: str, name: Optional[str] = None) -> Dict[str, Any]:
        if sid not in steps_map:
            order.append(sid)
            steps_map[sid] = {"id": sid, "name": name or sid, "status": "running", "rc": None, "duration_s": None}
        elif name:
            steps_map[sid]["name"] = name
        return steps_map[sid]

    for line in lines:
        dm = _DATE_RE.match(line)
        if not dm or dm.group(1) != last_date:
            continue
        if m := _START_RE.match(line):
            s = _ensure(m.group(2).strip(), m.group(3).strip())
            s.update(status="running", rc=None, duration_s=None)
        elif m := _END_RE.match(line):
            rc = int(m.group(3))
            _ensure(m.group(2).strip()).update(
                status="ok" if rc == 0 else "failed", rc=rc,
                duration_s=float(m.group(4)) if m.group(4) is not None else None,
            )
        elif m := _TIMEOUT_RE.match(line):
            _ensure(m.group(2).strip()).update(status="failed", rc=-1, duration_s=float(m.group(3)))
        elif m := _SKIP_RE.match(line):
            sid = m.group(2).strip()
            if sid not in steps_map:
                _ensure(sid).update(status="skipped", rc=0, duration_s=0.0)

    if not order:
        return None
    steps = [steps_map[sid] for sid in order]
    cnt = Counter(s["status"] for s in steps)
    return {
        "date": last_date, "log_path": str(p), "total": len(steps),
        "ok": cnt["ok"], "failed": cnt["failed"], "skipped": cnt["skipped"], "running": cnt["running"],
        "steps": steps,
    }


def _load_registry(registry_path: Optional[Path] = None) -> Tuple[Optional[Dict[str, Any]], str, Path]:
    p = registry_path or (paths.WS / "OH-Works" / "自动化治理" / "登记册" / "automation_registry.json")
    doc = _read_json_optional(p)
    return (doc, "json", p) if (doc and isinstance(doc.get("entries"), list)) else (None, "fallback", p)


def _load_contracts() -> Dict[str, Dict[str, Any]]:
    try:
        return paths.load_artifacts_contract()
    except Exception:  # noqa: BLE001
        return {}


@dataclass
class _SimplePluginRecord:
    """裸 FastAPI 回退时的轻量 PluginRecord 替身。"""
    id: str
    ok: bool
    error: Optional[str]
    load_ms: float
    enabled: bool
    manifest: Any


def _load_plugin_records(request: Any) -> Dict[str, Any]:
    """从 request.app.state.panel_v2['records'] 读实时插件状态；裸 FastAPI 回退扫 plugin.json。"""
    panel_v2 = getattr(getattr(getattr(request, "app", None), "state", None), "panel_v2", None)
    if isinstance(panel_v2, dict) and isinstance(panel_v2.get("records"), dict) and panel_v2["records"]:
        return dict(panel_v2["records"])
    fallback: Dict[str, Any] = {}
    pdir = paths.PLUGINS_DIR
    if not pdir.is_dir():
        return fallback
    for child in sorted(pdir.iterdir(), key=lambda x: x.name):
        if not (child.is_dir() and (child / "plugin.json").is_file()):
            continue
        try:
            m = load_manifest(child)
            fallback[m.id] = _SimplePluginRecord(id=m.id, ok=True, error=None, load_ms=0.0, enabled=m.enabled, manifest=m)
        except Exception as exc:  # noqa: BLE001
            fallback[child.name] = _SimplePluginRecord(id=child.name, ok=False, error=str(exc), load_ms=0.0, enabled=True, manifest=None)
    return fallback


def _task_health(task: Dict[str, Any]) -> Tuple[str, str]:
    st = str(task.get("status") or "").strip()
    if not task.get("active", True) or st == "已退役":
        return "retired", "已退役"
    if st in ("运行中", "Running"):
        return "running", "运行中"
    if st in ("失败", "FAIL", "错误"):
        return "error", "失败"
    if st in ("成功", "OK", "就绪"):
        return "ok", "正常"
    return "warn", st or "未知"


def _daemon_health(daemon: Dict[str, Any], *, in_session: Optional[bool] = None, is_intraday: bool = False) -> Tuple[str, str]:
    st = str(daemon.get("status") or "").strip()
    if not daemon.get("active", True) or st == "已退役":
        return "retired", "已退役"
    wd = str(daemon.get("watchdog") or "").strip().upper()
    if st in ("停", "已停", "DOWN", "挂", "失败"):
        if st in ("停", "已停", "DOWN") and (wd == "IDLE" or (in_session is False and is_intraday)):
            return "idle", "休市待机"
        return "error", "已停"
    if st in ("窗口外", "休市待机", "IDLE"):
        return "idle", "休市待机"
    if st in ("休眠", "盘外休眠"):
        return "idle", st
    if st in ("活", "UP", "运行中"):
        return ("warn", f"看门狗 {wd}") if wd in ("STALE", "FAIL", "ERROR", "WARN") else ("ok", "运行中")
    return "warn", st or "未知"


def _is_redline_task_name(name: str, reg: Optional[Dict[str, Any]] = None) -> bool:
    return bool((reg and reg.get("redline")) or _REDLINE_TASK_RE.search(str(name or "").strip()))


def _hub_for_artifact(key: str) -> str:
    return ARTIFACT_TO_HUB.get(key, "hub:ops")


def _norm_postclose_steps(raw: Any, log_path: Optional[Path]) -> Any:
    if isinstance(raw, list):
        steps = [
            {"name": str(it.get("name") or it.get("id") or ""),
             "status": str(it.get("status") or "").lower() or ("ok" if it.get("ok") is not False else "failed")}
            for it in raw if isinstance(it, dict)
        ]
        ok_n = sum(1 for s in steps if s["status"] not in ("failed", "fail", "error"))
        return {"total": len(steps), "ok": ok_n, "failed": len(steps) - ok_n, "steps": steps}
    return raw if isinstance(raw, dict) else parse_postclose_steps(log_path)


def _build_hana_children(
    hana_meta: Optional[Dict[str, Any]], hana_active: List[Dict[str, Any]],
    reg_by_name: Dict[str, Dict[str, Any]], history_dates: List[str], hist_nodes: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    hana_reg = {str(e.get("name") or "").strip(): e for e in hana_active if str(e.get("name") or "").strip()}
    children: List[Dict[str, Any]] = []
    failed: List[Dict[str, Any]] = []
    source_ok = False
    if hana_meta is not None and isinstance(hana_meta.get("jobs"), list):
        source_ok = bool(hana_meta.get("source_ok", False))
        for j in hana_meta["jobs"]:
            if not isinstance(j, dict) or not (jid := str(j.get("id") or "").strip()):
                continue
            reg_ent = hana_reg.get(jid) or reg_by_name.get(jid) or {}
            log_nid = f"hana:{jid}"
            raw_jh = j.get("history_7d")
            if isinstance(raw_jh, list) and len(raw_jh) == 7:
                job_hist = [
                    {"date": str(it.get("date") or history_dates[idx]),
                     "status": _ops_extra._norm_hist_status(it.get("status")), "detail": str(it.get("detail") or "")}
                    for idx, it in enumerate(raw_jh) if isinstance(it, dict)
                ]
                if len(job_hist) != 7:
                    job_hist = hist_nodes.get(log_nid) or _ops_extra.empty_history_7d(history_dates)
            else:
                job_hist = hist_nodes.get(log_nid) or _ops_extra.empty_history_7d(history_dates)
            consec = int(j.get("consecutive_errors") if j.get("consecutive_errors") is not None else (j.get("consecutiveErrors") or 0))
            last_st = str(j.get("last_status") or "unknown").strip().lower()
            enabled = bool(j.get("enabled", True))
            child = {
                "id": jid, "reg_id": str(j.get("reg_id") or reg_ent.get("id") or ""),
                "label": str(j.get("label") or reg_ent.get("title") or jid),
                "schedule": str(j.get("schedule") or reg_ent.get("schedule") or ""),
                "actor": str(j.get("actor") or j.get("actorAgentId") or reg_ent.get("owner") or ""),
                "enabled": enabled, "last_run": j.get("last_run") or j.get("lastRunAt"),
                "next_run": j.get("next_run") or j.get("nextRunAt"),
                "last_status": last_st, "last_duration_s": j.get("last_duration_s"),
                "consecutive_errors": consec, "has_log": _ops_extra.has_log_for_node(log_nid),
                "log_node_id": log_nid, "history_7d": job_hist,
            }
            children.append(child)
            if enabled and (consec > 0 or last_st in ("error", "failed")):
                failed.append(child)
    else:
        for e in hana_active:
            jid = str(e.get("name") or e.get("id") or "").strip()
            log_nid = f"hana:{jid}"
            children.append({
                "id": jid, "reg_id": str(e.get("id") or ""), "label": str(e.get("title") or jid),
                "schedule": str(e.get("schedule") or ""), "actor": str(e.get("owner") or ""),
                "enabled": True, "last_run": None, "next_run": None, "last_status": "unknown",
                "last_duration_s": None, "consecutive_errors": 0,
                "has_log": _ops_extra.has_log_for_node(log_nid), "log_node_id": log_nid,
                "history_7d": hist_nodes.get(log_nid) or _ops_extra.empty_history_7d(history_dates),
            })
    raw_sum = hana_meta.get("summary") if (hana_meta and isinstance(hana_meta.get("summary"), dict)) else {}
    summary = {
        "total": int(raw_sum["total"]) if raw_sum.get("total") is not None else len(children),
        "enabled": int(raw_sum["enabled"]) if raw_sum.get("enabled") is not None else sum(1 for c in children if c.get("enabled")),
        "ok": int(raw_sum["ok"]) if raw_sum.get("ok") is not None else sum(1 for c in children if c.get("enabled") and c.get("last_status") in ("success", "ok")),
        "failed": len(failed), "running": int(raw_sum.get("running") or 0), "source_ok": source_ok,
    }
    return children, failed, summary


def build_topology(
    ops_doc: Dict[str, Any], ctx: Any, request: Any = None, *,
    refresh_info: Optional[Dict[str, Any]] = None,
    registry_path: Optional[Path] = None,
    postclose_log_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """构造完整拓扑响应体：{ok, meta, summary, lanes, nodes, edges, incidents, ops}。"""
    ops_meta = ops_doc.get("meta") if isinstance(ops_doc.get("meta"), dict) else {}
    tasks_raw = ops_doc.get("tasks") if isinstance(ops_doc.get("tasks"), list) else []
    daemons_raw = ops_doc.get("daemons") if isinstance(ops_doc.get("daemons"), list) else []
    freshness_raw = ops_doc.get("freshness") if isinstance(ops_doc.get("freshness"), list) else []
    manual_raw = ops_meta.get("manual", {}).get("enabled", {}) if isinstance(ops_meta.get("manual"), dict) else {}
    manual_enabled_map = manual_raw if isinstance(manual_raw, dict) else {}

    registry_doc, registry_format, reg_path = _load_registry(registry_path)
    contracts = _load_contracts()
    reg_by_id, reg_by_name, startups_active, hana_active = {}, {}, [], []
    if registry_doc:
        for ent in registry_doc.get("entries", []):
            if not isinstance(ent, dict):
                continue
            eid, ename = str(ent.get("id") or "").strip(), str(ent.get("name") or "").strip()
            if eid:
                reg_by_id[eid] = ent
            if ename:
                reg_by_name[ename] = ent
            if ent.get("active", False):
                if eid.startswith(("S", "R")):
                    startups_active.append(ent)
                elif eid.startswith("H"):
                    hana_active.append(ent)

    postclose_steps = _norm_postclose_steps(ops_meta.get("postclose_steps"), postclose_log_path)
    try:
        notify_st = ctx.notify_status() if hasattr(ctx, "notify_status") else {}
        notify_st = notify_st if isinstance(notify_st, dict) else {}
    except Exception:  # noqa: BLE001
        notify_st = {}
    prewarm_state = _read_json_optional(paths.OUT_DIR / "prewarm_state.json") or {}
    prewarm_plan = _read_json_optional(paths.PANEL_V2_DIR / "prewarm_plan.json") or {}
    try:
        hist_doc = ctx.output_read("ops", "health_history", default={}) if hasattr(ctx, "output_read") else {}
    except Exception:  # noqa: BLE001
        hist_doc = {}
    history_dates, hist_nodes = _ops_extra.extract_history_7d(hist_doc, ops_meta.get("today"))

    nodes: List[Dict[str, Any]] = []
    node_by_id: Dict[str, Dict[str, Any]] = {}

    def _add_node(nid: str, name: str, title: str, lane: str, kind: str, group: str,
                  health: str, status_text: str, *, reg_id: Optional[str] = None,
                  redline: bool = False, can_run: bool = False, summary: str = "",
                  impact_if_down: str = "", recovery_hint: str = "",
                  metrics: Optional[Dict[str, Any]] = None, tags: Optional[List[str]] = None,
                  **extra: Any) -> None:
        if nid in node_by_id:
            return
        node = {
            "id": nid, "reg_id": nid if reg_id is None else reg_id, "name": name, "title": title,
            "lane": lane, "kind": kind, "group": group, "health": health, "status_text": status_text,
            "redline": redline, "can_run": can_run, "summary": summary,
            "impact_if_down": impact_if_down, "recovery_hint": recovery_hint,
            "metrics": metrics or {}, "tags": tags or [], **extra,
        }
        node_by_id[nid] = node
        nodes.append(node)

    # 4.1 聚合入口节点
    startup_children = [
        {"id": str(e.get("id") or ""), "name": str(e.get("name") or ""),
         "title": str(e.get("title") or e.get("name") or ""),
         "schedule": str(e.get("schedule") or "开机/登录"), "path": str(e.get("path") or "")}
        for e in startups_active
    ]
    _add_node(
        "entry:startup", "startup_chain", "开机启动链", "entry", "group", "启动入口", "ok",
        f"{len(startup_children)} 项现役" if startup_children else "现役入口", reg_id="S/R",
        summary="Windows 启动文件夹与 Run 键统一入口，拉起守护进程、面板服务与托盘",
        impact_if_down="重启电脑后常驻进程与 8810 面板不会自动拉起",
        recovery_hint="检查 Startup 目录快捷方式或手动运行 start_panel.bat / daemon_guard",
        metrics={"count": len(startup_children), "children": startup_children}, tags=["guard"],
    )

    hana_meta = ops_meta.get("hana_jobs") if isinstance(ops_meta.get("hana_jobs"), dict) else None
    hana_children, hana_failed_jobs, hana_summary = _build_hana_children(
        hana_meta, hana_active, reg_by_name, history_dates, hist_nodes
    )
    if hana_failed_jobs:
        hana_health, hana_status = "error", f"{len(hana_failed_jobs)} 班次异常"
        hana_recovery = f"异常班次：{'、'.join(c['label'] for c in hana_failed_jobs[:4])}。请展开班次回执查看失败日志并复核 Hana 宿主状态"
    else:
        hana_health = "ok"
        hana_status = f"{len(hana_children)} 班次" if hana_children else "定时巡检"
        hana_recovery = "检查 Hana 客户端是否在线及自动化班次配置"
    _add_node(
        "entry:hana_jobs", "hana_jobs", "Hana 定时班次", "entry", "group", "智能体班次",
        hana_health, hana_status, reg_id="H01-H09",
        summary="Hana 宿主定时班次（盘前准备、盘中巡检、盘后对账与周度维护）",
        impact_if_down="自动巡检、工单开单与盘后人工复核提醒暂停", recovery_hint=hana_recovery,
        metrics={"count": len(hana_children), "enabled": hana_summary["enabled"],
                 "ok": hana_summary["ok"], "failed": hana_summary["failed"],
                 "source_ok": hana_summary["source_ok"], "children": hana_children},
        tags=["guard", "postclose"],
    )

    # 4.2 计划任务节点
    effective_manual_map: Dict[str, str] = {
        k: str(v) for k, v in SAFE_MAINTENANCE_TASKS.items() if not _is_redline_task_name(k, reg_by_name.get(k))
    }
    for k, v in manual_enabled_map.items():
        ks = str(k or "").strip()
        if ks and not _is_redline_task_name(ks, reg_by_name.get(ks)):
            effective_manual_map[ks] = str(v or "")

    task_cnt: Counter[str] = Counter()
    for t in tasks_raw:
        if not isinstance(t, dict) or not (tname := str(t.get("name") or "").strip()):
            continue
        health, status_text = _task_health(t)
        if health == "retired":
            task_cnt["retired"] += 1
            continue
        task_cnt["total"] += 1
        task_cnt[health if health in ("ok", "running", "error") else "warn"] += 1
        reg = reg_by_name.get(tname) or reg_by_id.get(str(t.get("id") or "")) or {}
        redline = bool(t.get("redline") or reg.get("redline")) or _is_redline_task_name(tname, reg)
        if redline:
            effective_manual_map.pop(tname, None)
        can_run = (not redline) and (tname in effective_manual_map)
        tgroup = str(t.get("group") or reg.get("group") or "计划任务")
        lane = "entry" if (tname in ENTRY_TASKS or tgroup == "服务watchdog") else "runtime"
        tags = (["guard"] if lane == "entry" else []) + (["postclose"] if tname in POSTCLOSE_NAMES else []) + (
            ["intraday"] if tname == "PanelV2_CondWatch" else []
        )
        metrics: Dict[str, Any] = {
            "state": t.get("state"), "last_run": t.get("last_run"), "last_result": t.get("last_result"),
            "next_run": t.get("next_run"), "schedule": t.get("schedule") or reg.get("schedule"),
            "log_path": t.get("log_path") or reg.get("log_path"),
        }
        if tname == "OH_PostCloseChain" and postclose_steps:
            metrics.update(postclose_ok=postclose_steps.get("ok"), postclose_total=postclose_steps.get("total"),
                           postclose_failed=postclose_steps.get("failed"))
        _add_node(
            f"task:{tname}", tname, str(t.get("title") or reg.get("title") or tname), lane, "task", tgroup,
            health, status_text, reg_id=str(t.get("id") or reg.get("id") or ""), redline=redline, can_run=can_run,
            run_key=tname if can_run else None, summary=str(t.get("desc") or reg.get("summary") or ""),
            impact_if_down=str(t.get("impact_if_down") or reg.get("impact_if_down") or ""),
            recovery_hint=str(t.get("recovery_hint") or reg.get("recovery_hint") or (
                "可在节点面板点击「一键重跑」或「手动更新」触发" if can_run else "请检查任务计划程序与对应日志"
            )), metrics=metrics, tags=tags,
        )

    # 4.3 常驻进程节点
    daemon_cnt: Counter[str] = Counter()
    daemon_health_map: Dict[str, str] = {}
    in_session_opt = ops_meta.get("in_session") if isinstance(ops_meta.get("in_session"), bool) else None
    for d in daemons_raw:
        if not isinstance(d, dict) or not (dname := str(d.get("name") or "").strip()):
            continue
        reg = reg_by_name.get(dname) or reg_by_id.get(str(d.get("id") or "")) or {}
        is_intraday = bool(d.get("session_bound") or reg.get("session_bound")) or (dname in SESSION_BOUND_DAEMONS)
        health, status_text = _daemon_health(d, in_session=in_session_opt, is_intraday=is_intraday)
        if health == "retired":
            daemon_cnt["retired"] += 1
            continue
        daemon_cnt["total"] += 1
        daemon_cnt[health] += 1
        daemon_health_map[dname] = health
        redline = bool(d.get("redline") or reg.get("redline"))
        lane = "entry" if dname in ENTRY_DAEMONS else "runtime"
        tags = (["guard"] if lane == "entry" else []) + (["intraday"] if dname in INTRADAY_NAMES else []) + (
            ["service"] if dname in ("panel-8810", "finqa-server", "wb2api", "panel_tray") else []
        )
        _add_node(
            f"daemon:{dname}", dname, str(d.get("title") or reg.get("title") or dname), lane, "daemon",
            str(d.get("group") or reg.get("group") or "引擎常驻"), health, status_text,
            reg_id=str(d.get("id") or reg.get("id") or ""), redline=redline,
            summary=str(d.get("desc") or reg.get("summary") or ""),
            impact_if_down=str(d.get("impact_if_down") or reg.get("impact_if_down") or ""),
            recovery_hint=str(d.get("recovery_hint") or reg.get("recovery_hint") or (
                "红线交易进程，严禁面板直接重启，请在终端按 SOP 排查" if redline else "检查对应日志与看门狗守护状态"
            )),
            metrics={"pid": d.get("pid"), "started_at": d.get("started_at"), "signal": d.get("signal"),
                     "proc_count": d.get("proc_count"), "watchdog": d.get("watchdog"),
                     "port": d.get("port") or reg.get("port"), "log_path": d.get("log_path") or reg.get("log_path")},
            tags=tags,
        )

    # 4.4 数据域节点
    fresh_by_key = {str(it["key"]): it for it in freshness_raw if isinstance(it, dict) and it.get("key")}
    hub_children: Dict[str, List[Dict[str, Any]]] = {spec["id"]: [] for spec in HUB_SPECS}
    artifact_info: Dict[str, Dict[str, Any]] = {}
    art_cnt: Counter[str] = Counter()
    for akey in sorted(set(contracts) | set(fresh_by_key)):
        c_ent, f_ent = contracts.get(akey) or {}, fresh_by_key.get(akey) or {}
        st = str(f_ent.get("state") or "未知").strip()
        prod = c_ent.get("producer") if isinstance(c_ent.get("producer"), dict) else {}
        frule = c_ent.get("freshness_rule") if isinstance(c_ent.get("freshness_rule"), dict) else {}
        art_cnt["total"] += 1
        art_cnt[st] += 1
        child = {
            "key": akey, "label": str(f_ent.get("label") or c_ent.get("label") or akey),
            "tier": str(c_ent.get("tier") or "normal").strip(), "state": st, "latest": f_ent.get("latest"),
            "cadence": str(f_ent.get("cadence") or prod.get("cadence") or ""),
            "chain_step": prod.get("chain_step"), "owner": str(c_ent.get("owner") or ""),
            "check_by": str(frule.get("check_by") or ""), "depends_on": list(c_ent.get("depends_on") or []),
            "source": str(f_ent.get("source") or ""), "path": str(c_ent.get("path") or ""),
        }
        artifact_info[akey] = child
        hub_children.setdefault(_hub_for_artifact(akey), []).append(child)

    for spec in HUB_SPECS:
        hid = spec["id"]
        children = hub_children.get(hid, [])
        crit_stale = [c for c in children if c["tier"] == "critical" and c["state"] == "陈旧"]
        any_stale = [c for c in children if c["state"] == "陈旧"]
        any_pending = [c for c in children if c["state"] == "待更新"]
        fresh_cnt = sum(1 for c in children if c["state"] == "新鲜")
        if crit_stale:
            h_health, h_status = "error", f"{len(crit_stale)} 项关键陈旧"
        elif any_stale or any_pending:
            h_health = "warn"
            h_status = f"{len(any_stale)} 陈旧 / {len(any_pending)} 待更新" if any_stale else f"{len(any_pending)} 项待更新"
        else:
            h_health, h_status = "ok", f"{fresh_cnt}/{len(children)} 新鲜" if children else "就绪"
        hint = spec["recovery_hint"]
        if crit_stale:
            names = "、".join(f"{c['label']}({c['key']})" for c in crit_stale[:4])
            hint = f"关键产物陈旧：{names}。{hint}"
        tags = ["data"] + (["postclose"] if hid in ("hub:kline", "hub:sector_amv", "hub:selection", "hub:sentiment", "hub:ops") else []) + (
            ["intraday"] if hid in ("hub:portfolio", "hub:sector_amv", "hub:kline") else []
        )
        _add_node(
            hid, spec["name"], spec["title"], "data", "data_hub", "数据域", h_health, h_status,
            summary=spec["summary"], impact_if_down=spec["impact_if_down"], recovery_hint=hint,
            metrics={"total": len(children), "fresh": fresh_cnt, "pending": len(any_pending),
                     "stale": len(any_stale), "critical_stale": [c["key"] for c in crit_stale], "children": children},
            tags=tags,
        )

    # 4.5 核心总线节点
    tick_h, panel_h, in_session = daemon_health_map.get("tick_feed", "ok"), daemon_health_map.get("panel-8810", "ok"), bool(ops_meta.get("in_session"))
    if panel_h == "error":
        q_h, q_s = "error", "面板服务已停"
    elif tick_h == "error" and in_session:
        q_h, q_s = "warn", "tick_feed 已停"
    elif tick_h == "warn":
        q_h, q_s = "warn", "行情源告警"
    else:
        q_h, q_s = "ok", "盘中活跃" if in_session else "就绪"
    _add_node(
        "core:quotes", "quotes", "实时行情总线", "data", "core_bus", "核心总线", q_h, q_s,
        summary="面板实时行情与五档/分时通道（eltdx + tick_feed + 8810 core.quotes）",
        impact_if_down="K 线实时分时、自选池跳价、盘中看板与预警评估失去实时报价",
        recovery_hint="检查 tick_feed 与 panel-8810 状态及行情源连通性",
        metrics={"tick_feed": tick_h, "panel_8810": panel_h, "in_session": in_session}, tags=["intraday", "data"],
    )

    n_en, n_cfg, n_fails = bool(notify_st.get("enabled")), bool(notify_st.get("configured")), int(notify_st.get("consecutive_fails") or 0)
    if n_fails >= 3:
        n_h, n_s = "error", f"连续失败 {n_fails} 次"
    elif n_fails > 0:
        n_h, n_s = "warn", f"最近失败 {n_fails} 次"
    elif not n_cfg:
        n_h, n_s = "warn", "未配置凭据"
    elif not n_en:
        n_h, n_s = "idle", "已关闭"
    else:
        n_h, n_s = "ok", "正常"
    _add_node(
        "core:notify", "notify", "预警 QQ 推送总线", "data", "core_bus", "核心总线", n_h, n_s,
        summary="全系统唯一 QQ 推送通道（仅服务盘中预警提醒，core.notify）",
        impact_if_down="盘中预警命中后无法送达 QQ",
        recovery_hint=str(notify_st.get("last_error") or "检查 /api/notify/status 与 QQ 机器人凭据"),
        metrics={"channel": notify_st.get("channel") or "qq", "enabled": n_en, "configured": n_cfg,
                 "queued": int(notify_st.get("queued") or 0), "sent": int(notify_st.get("sent") or 0),
                 "failed": int(notify_st.get("failed") or 0), "consecutive_fails": n_fails,
                 "last_ok_ts": notify_st.get("last_ok_ts"), "last_error": notify_st.get("last_error")},
        tags=["intraday"],
    )

    pw_tasks = prewarm_plan.get("tasks") if isinstance(prewarm_plan.get("tasks"), list) else []
    pw_done = prewarm_state.get("done") if isinstance(prewarm_state.get("done"), dict) else {}
    pw_failed = prewarm_state.get("failed") if isinstance(prewarm_state.get("failed"), dict) else {}
    pw_total, pw_done_cnt, pw_fail_cnt = len(pw_tasks), len(pw_done), len(pw_failed)
    if pw_fail_cnt > 0:
        pw_h, pw_s = "warn", f"{pw_done_cnt}/{pw_total or pw_done_cnt}（{pw_fail_cnt} 失败）"
    elif pw_done_cnt > 0:
        pw_h, pw_s = "ok", f"{pw_done_cnt}/{pw_total or pw_done_cnt} 已热"
    else:
        pw_h, pw_s = "idle", "待预热"
    _add_node(
        "core:prewarm", "prewarm", "盘后缓存预热", "data", "core_bus", "核心总线", pw_h, pw_s,
        summary="盘后数据就绪后按 prewarm_plan.json 依次预热高耗时读端点",
        impact_if_down="首次打开板块/自选/温度计页面时首屏加载偏慢（不影响数据正确性）",
        recovery_hint="检查 prewarm_plan.json 中失败路径是否已迁移或退役" if pw_fail_cnt else "盘后自动运行，无需干预",
        metrics={"expected": prewarm_state.get("expected"), "total": pw_total, "done": pw_done_cnt,
                 "failed": pw_fail_cnt, "last_run_at": prewarm_state.get("last_run_at"),
                 "last_elapsed_ms": prewarm_state.get("last_elapsed_ms"), "failed_paths": sorted(pw_failed)[:10]},
        tags=["postclose"],
    )

    # 4.6 插件节点
    plugin_records = _load_plugin_records(request)
    plugin_consumed_artifacts: Dict[str, Set[str]] = {}
    plugin_consumed_hubs: Dict[str, Set[str]] = {}
    plugin_depends_map: Dict[str, Set[str]] = {}
    for pid in sorted(plugin_records):
        m = getattr(plugin_records[pid], "manifest", None)
        arts: Set[str] = set(PLUGIN_IMPLICIT_ARTIFACTS.get(pid, ()))
        hubs: Set[str] = set()
        deps: Set[str] = set()
        if m is not None:
            for ak in (*(getattr(m, "panel_read", ()) or ()), *(getattr(m, "json_read", ()) or ())):
                arts.add(str(ak))
                hubs.add(_hub_for_artifact(str(ak)))
            for db_name in getattr(m, "data_read", ()) or ():
                db_s = str(db_name)
                if db_s in DB_TO_HUB:
                    hubs.add(DB_TO_HUB[db_s])
                arts.update(DB_TO_ARTIFACTS.get(db_s, ()))
            for td in getattr(m, "text_read", ()) or ():
                if str(td) in TEXT_TO_HUB:
                    hubs.add(TEXT_TO_HUB[str(td)])
            deps.update(str(dep) for dep in (getattr(m, "depends", ()) or ()))
        hubs.update(_hub_for_artifact(ak) for ak in arts)
        if pid == "valuation" and not hubs:
            hubs.add("hub:kline")
        plugin_consumed_artifacts[pid], plugin_consumed_hubs[pid], plugin_depends_map[pid] = arts, hubs, deps

    for up_pid, dn_pid, _ in KNOWN_CROSS_PLUGIN_EDGES:
        if up_pid in plugin_records and dn_pid in plugin_records:
            plugin_depends_map.setdefault(dn_pid, set()).add(up_pid)

    plug_cnt: Counter[str] = Counter()
    for pid in sorted(plugin_records):
        rec = plugin_records[pid]
        m = getattr(rec, "manifest", None)
        enabled, ok, err = bool(getattr(rec, "enabled", True)), bool(getattr(rec, "ok", True)), getattr(rec, "error", None)
        load_ms = round(float(getattr(rec, "load_ms", 0.0) or 0.0), 2)
        cards = list(getattr(getattr(m, "frontend", None), "cards", ()) or ()) if m else []
        backend_only = len(cards) == 0
        card_key = f"{pid}::{cards[0].id}" if cards else None
        display_name, version = str(getattr(m, "name", "") or pid), str(getattr(m, "version", "") or "")
        stale_up = [
            {"key": ak, "label": str(ai.get("label") or ak), "latest": str(ai.get("latest") or "")}
            for ak in sorted(plugin_consumed_artifacts.get(pid, set()))
            if (ai := artifact_info.get(ak)) and ai.get("tier") == "critical" and ai.get("state") == "陈旧"
        ]
        plug_cnt["total"] += 1
        if not enabled:
            p_h, p_s, p_hint = "retired", "已禁用", "插件已在 plugin.json 中设置 enabled=false"
            plug_cnt["disabled"] += 1
        elif not ok:
            p_h, p_s, p_hint = "error", "加载失败", f"插件加载报错：{err or '未知错误'}，请检查后端代码与 manifest"
            plug_cnt["error"] += 1
        elif stale_up:
            p_h, p_s = "degraded", "降级"
            plug_cnt["degraded"] += 1
            names = "、".join(f"{x['label']}({x['key']})" for x in stale_up[:4])
            p_hint = f"上游关键产物陈旧：{names}。请先修复对应盘后链步骤后刷新"
        else:
            p_h, p_s, p_hint = "ok", "正常", "运行正常"
            plug_cnt["ok"] += 1
        _add_node(
            f"plugin:{pid}", pid, display_name, "plugins", "plugin",
            "后端服务插件" if backend_only else "面板页面插件", p_h, p_s,
            version=version, load_ms=load_ms, backend_only=backend_only, card_key=card_key,
            summary=f"{display_name}插件（v{version or '?'}，{'仅后端接口' if backend_only else f'卡片 {card_key}'}）",
            impact_if_down=f"面板「{display_name}」页面或接口不可用", recovery_hint=p_hint,
            metrics={"version": version, "load_ms": load_ms, "enabled": enabled, "ok": ok, "error": err,
                     "backend_only": backend_only, "card_key": card_key, "stale_upstream": stale_up,
                     "consumed_artifacts": sorted(plugin_consumed_artifacts.get(pid, set()))},
            tags=["plugin"],
        )

    for pid, deps in plugin_depends_map.items():
        node = node_by_id.get(f"plugin:{pid}")
        if not node or node["health"] != "ok":
            continue
        bad_deps = [d for d in sorted(deps) if node_by_id.get(f"plugin:{d}", {}).get("health") == "error"]
        if bad_deps:
            node.update(health="degraded", status_text="降级", recovery_hint=f"上游依赖插件异常：{', '.join(bad_deps)}")
            node["metrics"]["failed_depends"] = bad_deps
            plug_cnt["ok"] -= 1
            plug_cnt["degraded"] += 1

    # 4.7 注入 has_log 与 7 天健康热力
    for node in nodes:
        nid, kind, metrics = node["id"], node["kind"], node.setdefault("metrics", {})
        metrics["has_log"] = _ops_extra.has_log_for_node(nid)
        if kind in ("data_hub", "plugin"):
            series, labels = [], []
            if kind == "data_hub":
                for ch in metrics.get("children") or []:
                    if s := hist_nodes.get(f"artifact:{ch.get('key') or ''}"):
                        series.append(s)
                        labels.append(str(ch.get("label") or ch.get("key") or ""))
            else:
                if s := hist_nodes.get(nid):
                    series.append(s)
                    labels.append(node["title"])
                for ak in sorted(plugin_consumed_artifacts.get(node["name"], set())):
                    if s := hist_nodes.get(f"artifact:{ak}"):
                        series.append(s)
                        labels.append(str((artifact_info.get(ak) or {}).get("label") or ak))
            metrics["history_7d"] = (
                _ops_extra.aggregate_history_7d(history_dates, series, member_labels=labels) if series
                else (hist_nodes.get(nid) if kind == "data_hub" else None) or _ops_extra.empty_history_7d(history_dates)
            )
        elif nid == "entry:hana_jobs" and nid not in hist_nodes:
            h_s = [c["history_7d"] for c in hana_children if isinstance(c.get("history_7d"), list)]
            h_l = [str(c.get("label") or c.get("id") or "") for c in hana_children if isinstance(c.get("history_7d"), list)]
            metrics["history_7d"] = _ops_extra.aggregate_history_7d(history_dates, h_s, member_labels=h_l)
        else:
            metrics["history_7d"] = hist_nodes.get(nid) or _ops_extra.empty_history_7d(history_dates)

    # 5. 构建有向边
    edges: List[Dict[str, Any]] = []
    seen_edges: Set[Tuple[str, str, str]] = set()

    def _edge_health(src: str, dst: str, rel: str) -> Tuple[str, bool]:
        sh, dh = node_by_id.get(src, {}).get("health", "ok"), node_by_id.get(dst, {}).get("health", "ok")
        if sh == "error" or (rel == "guards" and dh == "error"):
            return "error", True
        if sh == "running":
            return "running", True
        if sh == "warn" or dh == "degraded" or (rel == "guards" and dh == "warn"):
            return "warn", True
        return ("idle", False) if (sh in ("idle", "retired") or dh in ("idle", "retired")) else ("ok", True)

    def _add_edge(src: str, dst: str, rel: str, label: str, tags: Iterable[str] = ()) -> None:
        if src == dst or src not in node_by_id or dst not in node_by_id or (src, dst, rel) in seen_edges:
            return
        seen_edges.add((src, dst, rel))
        eh, anim = _edge_health(src, dst, rel)
        edges.append({"id": f"e:{len(edges) + 1}", "from": src, "to": dst, "rel": rel,
                      "label": label, "health": eh, "animated": anim, "tags": sorted(set(tags))})

    if registry_doc and isinstance(registry_doc.get("edges"), list):
        def _resolve_ref(ref: str) -> Optional[str]:
            ref = str(ref or "").strip()
            if not ref:
                return None
            if ref.startswith("artifact:"):
                return _hub_for_artifact(ref[9:])
            if ref.startswith(("plugin:", "hub:", "core:", "entry:", "task:", "daemon:")):
                return ref if ref in node_by_id else None
            if ref.startswith(("S", "R")):
                return "entry:startup"
            if ref.startswith("H"):
                return "entry:hana_jobs"
            ent = reg_by_id.get(ref) or reg_by_name.get(ref)
            if ent:
                en = str(ent.get("name") or "")
                for pfx in ("task:", "daemon:"):
                    if f"{pfx}{en}" in node_by_id:
                        return f"{pfx}{en}"
            return None

        for it in registry_doc["edges"]:
            if not isinstance(it, dict):
                continue
            src, dst = _resolve_ref(it.get("from", "")), _resolve_ref(it.get("to", ""))
            rel = str(it.get("rel") or "serves").strip()
            rel = "serves" if rel == "connects" or rel not in ("guards", "triggers", "produces", "consumes", "serves", "depends") else rel
            if src and dst:
                etags = (["guard"] if rel == "guards" else []) + (
                    ["postclose"] if src in ("task:OH_PostCloseChain", "task:OH_BoardWeekly") else []
                ) + (["intraday"] if src.startswith("daemon:") and src[7:] in INTRADAY_NAMES else [])
                _add_edge(src, dst, rel, str(it.get("label") or rel), etags)

    for src, dst, rel, label, etags in FALLBACK_STATIC_EDGES:
        _add_edge(src, dst, rel, label, etags)
    for pid in sorted(plugin_records):
        pn = f"plugin:{pid}"
        m = getattr(plugin_records[pid], "manifest", None)
        for hid in sorted(plugin_consumed_hubs.get(pid, set())):
            _add_edge(hid, pn, "consumes", f"读取{node_by_id.get(hid, {}).get('title', hid)}", ("data", "plugin"))
        if m is not None and (getattr(m, "quotes_read", False) or getattr(m, "feed_read", False)):
            _add_edge("core:quotes", pn, "serves", "实时行情", ("intraday", "plugin"))
        if pid == "alert":
            _add_edge("core:notify", pn, "serves", "推送通道", ("intraday", "plugin"))
    cross_lbl = {(up, dn): lbl for up, dn, lbl in KNOWN_CROSS_PLUGIN_EDGES}
    for pid, deps in sorted(plugin_depends_map.items()):
        for dep in sorted(deps):
            _add_edge(f"plugin:{dep}", f"plugin:{pid}", "depends", cross_lbl.get((dep, pid), "插件依赖"), ("plugin",))

    # 6. 故障聚类与前向 BFS 波及分析
    outgoing: Dict[str, List[str]] = {}
    incoming: Dict[str, List[str]] = {}
    for e in edges:
        outgoing.setdefault(e["from"], []).append(e["to"])
        incoming.setdefault(e["to"], []).append(e["from"])

    def _bfs(root_id: str) -> List[str]:
        visited, seen, q = [root_id], {root_id}, deque([root_id])
        while q:
            for nxt in outgoing.get(q.popleft(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    visited.append(nxt)
                    q.append(nxt)
        return visited

    root_fault_ids: Set[str] = set()
    raw_incidents: List[Dict[str, Any]] = []

    def _add_inc(node: Dict[str, Any], sev: str, title: str, detail: str, *, is_root: bool = True, **extra: Any) -> None:
        nid = node["id"]
        if is_root:
            root_fault_ids.add(nid)
        raw_incidents.append({
            "id": f"inc:{nid}", "severity": sev, "title": title, "detail": detail,
            "root_node_id": nid, "affected_node_ids": _bfs(nid),
            "recovery_hint": node["recovery_hint"], **extra,
        })

    for node in nodes:
        nid, kind, health = node["id"], node["kind"], node["health"]
        if kind == "task" and health in ("error", "warn"):
            detail = f"状态={node['status_text']}"
            if node["metrics"].get("last_result") is not None:
                detail += f"，退出码={node['metrics']['last_result']}"
            if node["metrics"].get("last_run"):
                detail += f"，上次运行={node['metrics']['last_run']}"
            extra: Dict[str, Any] = {
                "can_run": bool(node.get("can_run") and not node.get("redline")),
                "redline": bool(node.get("redline")),
                "run_key": node.get("name") if (node.get("can_run") and not node.get("redline")) else None,
                "has_log": bool(node["metrics"].get("has_log")),
            }
            if node.get("name") == "OH_PostCloseChain" and isinstance(postclose_steps, dict):
                fsteps = [str(s.get("name") or s.get("id") or "") for s in (postclose_steps.get("steps") or [])
                          if isinstance(s, dict) and str(s.get("status") or "").lower() in ("failed", "fail", "error")]
                if fsteps:
                    extra["failed_steps"] = fsteps
            _add_inc(node, "error" if health == "error" else "warn",
                     f"计划任务「{node['title']}」{node['status_text']}", detail, **extra)
        elif kind == "daemon" and health in ("error", "warn"):
            detail = f"常驻状态={node['status_text']}" + (f"，watchdog={node['metrics']['watchdog']}" if node["metrics"].get("watchdog") else "")
            _add_inc(node, "error" if health == "error" else "warn",
                     f"常驻进程「{node['title']}」{node['status_text']}", detail,
                     can_run=False, redline=bool(node.get("redline")), has_log=bool(node["metrics"].get("has_log")))
        elif kind == "plugin" and health == "error":
            _add_inc(node, "error", f"插件「{node['title']}」加载失败", str(node["metrics"].get("error") or "加载异常"))
        elif kind == "core_bus" and health == "error":
            _add_inc(node, "error", f"核心总线「{node['title']}」异常", node["status_text"])
        elif nid == "entry:hana_jobs" and health == "error":
            fdesc = "、".join(
                f"{c['label']}(连错{c['consecutive_errors']}次)" if c["consecutive_errors"] > 0 else f"{c['label']}({c['last_status']})"
                for c in hana_failed_jobs[:4]
            )
            _add_inc(node, "error", f"Hana 定时班次异常（{len(hana_failed_jobs)} 项失败）", fdesc or node["status_text"])

    for node in nodes:
        if node["kind"] != "data_hub" or node["health"] != "error":
            continue
        if any(up in root_fault_ids for up in incoming.get(node["id"], ())):
            continue
        skeys = node["metrics"].get("critical_stale") or []
        _add_inc(node, "error", f"数据域「{node['title']}」关键产物陈旧",
                 f"陈旧关键产物：{', '.join(skeys)}" if skeys else node["status_text"], is_root=False)

    incidents = sorted(raw_incidents, key=lambda x: (0 if x["severity"] == "error" else 1, -len(x["affected_node_ids"]), x["id"]))
    meta_out: Dict[str, Any] = {
        "updated_at": ops_meta.get("updated_at"), "today": ops_meta.get("today"),
        "trade_date": ops_meta.get("trade_date"), "is_trading_day": ops_meta.get("is_trading_day"),
        "in_session": ops_meta.get("in_session"), "registry_format": registry_format,
        "registry_path": str(reg_path), "postclose_steps": postclose_steps,
        "history_dates": history_dates, "hana_summary": hana_summary, "manual_enabled": effective_manual_map,
    }
    if refresh_info is not None:
        meta_out["_refresh"] = refresh_info

    summary_out = {
        "plugins_total": plug_cnt["total"], "plugins_ok": plug_cnt["ok"],
        "plugins_degraded": plug_cnt["degraded"], "plugins_error": plug_cnt["error"],
        "plugins_disabled": plug_cnt["disabled"],
        "tasks_total": task_cnt["total"], "tasks_ok": task_cnt["ok"], "tasks_running": task_cnt["running"],
        "tasks_fail": task_cnt["error"], "tasks_warn": task_cnt["warn"], "tasks_retired": task_cnt["retired"],
        "daemons_total": daemon_cnt["total"], "daemons_ok": daemon_cnt["ok"], "daemons_warn": daemon_cnt["warn"],
        "daemons_down": daemon_cnt["error"], "daemons_idle": daemon_cnt["idle"], "daemons_retired": daemon_cnt["retired"],
        "artifacts_total": art_cnt["total"], "artifacts_fresh": art_cnt["新鲜"],
        "artifacts_pending": art_cnt["待更新"], "artifacts_stale": art_cnt["陈旧"],
        "incidents_count": len(incidents),
    }
    return {"ok": True, "meta": meta_out, "summary": summary_out, "lanes": LANES,
            "nodes": nodes, "edges": edges, "incidents": incidents, "ops": ops_doc}
