# -*- coding: utf-8 -*-
"""ops 插件拓扑静态元数据、日志步骤解析与边/故障归因构建（纯只读）。"""
from __future__ import annotations

import re
from collections import Counter, deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.core import paths

__all__ = (
    "LANES", "HUB_SPECS", "ARTIFACT_TO_HUB", "DB_TO_HUB", "DB_TO_ARTIFACTS", "TEXT_TO_HUB",
    "PLUGIN_IMPLICIT_ARTIFACTS", "KNOWN_CROSS_PLUGIN_EDGES", "ENTRY_DAEMONS", "ENTRY_TASKS",
    "INTRADAY_NAMES", "SESSION_BOUND_DAEMONS", "POSTCLOSE_NAMES", "SAFE_MAINTENANCE_TASKS",
    "FALLBACK_STATIC_EDGES", "parse_postclose_steps",
)

LANES: List[Dict[str, Any]] = [
    {"id": "entry", "title": "启动与守护", "subtitle": "开机入口 · 看门狗 · 保活任务 · Hana 班次", "order": 1},
    {"id": "runtime", "title": "后台任务与常驻", "subtitle": "盘中实时常驻 · 盘后/维护任务 · Web/网关服务", "order": 2},
    {"id": "data", "title": "数据域与总线", "subtitle": "7 大数据域（41 份产物）· 行情/推送/预热总线", "order": 3},
    {"id": "plugins", "title": "面板插件", "subtitle": "19 个 panel-v2 插件页面与后端服务", "order": 4},
]

_HUB_ROWS: Tuple[Tuple[str, str, str, str, str, str], ...] = (
    ("hub:kline", "kline", "K 线与基础行情库", "日线 K 线库、THS 指数库、股票名称表、拼音索引、盘中快照",
     "K 线图、分时图、选股与多插件基础行情口径缺数或滞后", "检查盘后主链 track/stock_names 步或手动重跑 OH_PostCloseChain"),
    ("hub:sector_amv", "sector_amv", "板块与活跃市值", "0AMV 板块库、THS 板块池、大盘双轨状态、主线池、仓位上限与 HCL",
     "板块排行、主线池状态机、活跃市值与仓位上限展示滞后", "检查盘后主链 amv/board/amv_mainline 步或盘中 tick_feed 状态"),
    ("hub:selection", "selection", "选股与打分", "盘后/盘中选股快照、ETF 日度快照、六维打分、选股池与筛选偏好",
     "选股页、ETF 筛选与个股六维打分停留在旧交易日", "检查盘后主链 selectionsnap/etf_snapshot/stock_score 步"),
    ("hub:sentiment", "sentiment", "情绪与温度计", "情绪快照、880008 点位/主力资金序列、恐慌广度、大霄观测产物",
     "情绪温度计、恐慌广度与大霄观测页面降级或缺少当日点位", "检查盘后主链 eod/index_880008/index_flow/panic/daxiao_obs 步"),
    ("hub:portfolio", "portfolio", "持仓·自选与预警", "仪表盘汇总、持仓快照、作战表、自选池及行情、关注池关键位、预警待办",
     "仪表盘、自选池、预警页或持仓状态刷新延迟", "检查 dashboard_builder / alert_todo_builder / tick_feed 常驻进程"),
    ("hub:knowledge", "knowledge", "知识库与快讯", "概念追踪知识库、每日复盘 MD、事件台账 JSON 与快讯事件库 news.db",
     "概念追踪、每日复盘、事件时间轴或快讯消息页无法读取最新内容", "检查夏天-activity 知识库目录或手动触发快讯抓取"),
    ("hub:ops", "ops", "运维与监控快照", "后台监控聚合快照 ops_status.json 及运维观测状态",
     "后台看板停留在历史快照，无法及时反映最新任务与常驻状态", "点击顶部「刷新重算」或检查盘后主链 opssnap 步"),
)
HUB_SPECS: List[Dict[str, str]] = [
    {"id": i, "name": n, "title": t, "summary": s, "impact_if_down": imp, "recovery_hint": rec}
    for i, n, t, s, imp, rec in _HUB_ROWS
]
_HUB_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "hub:kline": ("track_pool", "ths_index", "stock_names", "pinyin_index", "kline_indicator_settings", "intraday"),
    "hub:sector_amv": ("amv_board", "ths_board", "amv_live", "amv_live_sector_track", "amv_regime_latest",
                       "amv_breadth_latest", "amv_mainline_latest", "amv_mainline_v3_latest",
                       "position_cap_latest", "all_a_latest", "etf_sector_map", "hcl_latest"),
    "hub:selection": ("selection_latest", "selection_live", "selection_pool", "selection_filter",
                      "etf_snapshot_latest", "score", "dna_events_latest"),
    "hub:sentiment": ("sentiment", "thermometer_880008", "index_flow_series_880008", "panic_breadth", "daxiao"),
    "hub:portfolio": ("dashboard", "battle_plan", "positions", "real_positions", "watchlist", "watchlist_quotes",
                      "watchlist_enrich_cache", "focus_levels", "alert_todo", "alert_plan_persistent", "risk_badges_latest"),
    "hub:ops": ("ops",),
}
ARTIFACT_TO_HUB: Dict[str, str] = {k: h for h, ks in _HUB_ARTIFACTS.items() for k in ks}
DB_TO_HUB: Dict[str, str] = {
    "track_pool.db": "hub:kline", "ths_index.db": "hub:kline", "amv_board.db": "hub:sector_amv",
    "ths_board.db": "hub:sector_amv", "amv_minute.db": "hub:sector_amv", "buy_signal.db": "hub:selection", "news.db": "hub:knowledge",
}
DB_TO_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "track_pool.db": ("track_pool",), "ths_index.db": ("ths_index",), "amv_board.db": ("amv_board",),
    "ths_board.db": ("ths_board",), "buy_signal.db": (), "news.db": (),
}
TEXT_TO_HUB: Dict[str, str] = {"concept_tracking": "hub:knowledge", "daily_review": "hub:knowledge", "event_ledger": "hub:knowledge"}
PLUGIN_IMPLICIT_ARTIFACTS: Dict[str, Tuple[str, ...]] = {
    "daxiao": ("daxiao",), "score": ("score",), "thermometer": ("thermometer_880008", "sentiment"), "emotion": ("sentiment",),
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

_TS_PFX = r"^\[(\d{4}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}\]"
_DATE_RE = re.compile(_TS_PFX)
_START_RE = re.compile(_TS_PFX + r"\s+>>>\s+\[([^\]]+)\]\s+([^:]+)")
_END_RE = re.compile(_TS_PFX + r"\s+<<<\s+\[([^\]]+)\]\s+exit=(-?\d+)(?:\s*\((\d+(?:\.\d+)?)s\))?")
_TIMEOUT_RE = re.compile(_TS_PFX + r"\s+<<<\s+\[([^\]]+)\]\s+超时\s*(\d+(?:\.\d+)?)s")
_SKIP_RE = re.compile(_TS_PFX + r"\s+---\s+\[([^\]]+)\]\s*(.*)")


def _read_text_tail(path: Path, max_bytes: int = 128 * 1024) -> str:
    if not path.is_file(): return ""
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > max_bytes: f.seek(size - max_bytes)
            raw = f.read()
    except OSError: return ""
    for enc in ("utf-8", "gbk"):
        try: return raw.decode(enc)
        except UnicodeDecodeError: continue
    return raw.decode("utf-8", errors="replace")

def parse_postclose_steps(log_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """只读解析 postclose_chain.log 最近一轮步骤执行情况。"""
    p = log_path or (paths.WS / "OH-Works" / "定时日志" / "postclose_chain.log")
    if not (text := _read_text_tail(p)): return None
    lines = text.splitlines()
    if not (last_date := next((m.group(1) for ln in reversed(lines) if (m := _DATE_RE.match(ln))), None)): return None
    steps_map: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []

    def _ensure(sid: str, name: Optional[str] = None) -> Dict[str, Any]:
        if sid not in steps_map:
            order.append(sid)
            steps_map[sid] = {"id": sid, "name": name or sid, "status": "running", "rc": None, "duration_s": None}
        elif name: steps_map[sid]["name"] = name
        return steps_map[sid]

    for line in lines:
        if not (dm := _DATE_RE.match(line)) or dm.group(1) != last_date: continue
        if m := _START_RE.match(line): _ensure(m.group(2).strip(), m.group(3).strip()).update(status="running", rc=None, duration_s=None)
        elif m := _END_RE.match(line):
            rc = int(m.group(3))
            _ensure(m.group(2).strip()).update(status="ok" if rc == 0 else "failed", rc=rc, duration_s=float(m.group(4)) if m.group(4) is not None else None)
        elif m := _TIMEOUT_RE.match(line): _ensure(m.group(2).strip()).update(status="failed", rc=-1, duration_s=float(m.group(3)))
        elif (m := _SKIP_RE.match(line)) and (sid := m.group(2).strip()) not in steps_map: _ensure(sid).update(status="skipped", rc=0, duration_s=0.0)
    if not order: return None
    steps = [steps_map[sid] for sid in order]
    cnt = Counter(s["status"] for s in steps)
    return {"date": last_date, "log_path": str(p), "total": len(steps), "steps": steps, **{k: cnt[k] for k in ("ok", "failed", "skipped", "running")}}


def build_edges_and_incidents(
    nodes: List[Dict[str, Any]], node_by_id: Dict[str, Dict[str, Any]],
    registry_doc: Optional[Dict[str, Any]], reg_by_id: Dict[str, Any], reg_by_name: Dict[str, Any],
    plugin_records: Dict[str, Any], plugin_consumed_hubs: Dict[str, Set[str]],
    plugin_depends_map: Dict[str, Set[str]], postclose_steps: Any, hana_failed_jobs: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    edges: List[Dict[str, Any]] = []
    seen_edges: Set[Tuple[str, str, str]] = set()

    def _add_edge(src: str, dst: str, rel: str, label: str, tags: Iterable[str] = ()) -> None:
        if src == dst or src not in node_by_id or dst not in node_by_id or (src, dst, rel) in seen_edges:
            return
        seen_edges.add((src, dst, rel))
        sh, dh = node_by_id[src].get("health", "ok"), node_by_id[dst].get("health", "ok")
        if sh == "error" or (rel == "guards" and dh == "error"):
            eh, anim = "error", True
        elif sh == "running":
            eh, anim = "running", True
        elif sh == "warn" or dh == "degraded" or (rel == "guards" and dh == "warn"):
            eh, anim = "warn", True
        else:
            eh, anim = ("idle", False) if (sh in ("idle", "retired") or dh in ("idle", "retired")) else ("ok", True)
        edges.append({"id": f"e:{len(edges) + 1}", "from": src, "to": dst, "rel": rel,
                      "label": label, "health": eh, "animated": anim, "tags": sorted(set(tags))})

    if registry_doc and isinstance(registry_doc.get("edges"), list):
        def _resolve_ref(ref: str) -> Optional[str]:
            if not (ref := str(ref or "").strip()): return None
            if ref.startswith("artifact:"): return ARTIFACT_TO_HUB.get(ref[9:], "hub:ops")
            if ref.startswith(("plugin:", "hub:", "core:", "entry:", "task:", "daemon:")): return ref if ref in node_by_id else None
            if ref.startswith(("S", "R")): return "entry:startup"
            if ref.startswith("H"): return "entry:hana_jobs"
            if ent := (reg_by_id.get(ref) or reg_by_name.get(ref)):
                en = str(ent.get("name") or "")
                return next((f"{p}{en}" for p in ("task:", "daemon:") if f"{p}{en}" in node_by_id), None)
            return None

        for it in registry_doc["edges"]:
            if not isinstance(it, dict): continue
            src, dst = _resolve_ref(it.get("from", "")), _resolve_ref(it.get("to", ""))
            rel = str(it.get("rel") or "serves").strip()
            rel = "serves" if rel == "connects" or rel not in ("guards", "triggers", "produces", "consumes", "serves", "depends") else rel
            if src and dst:
                etags = (["guard"] if rel == "guards" else []) + (["postclose"] if src in ("task:OH_PostCloseChain", "task:OH_BoardWeekly") else []) + (["intraday"] if src.startswith("daemon:") and src[7:] in INTRADAY_NAMES else [])
                _add_edge(src, dst, rel, str(it.get("label") or rel), etags)

    for src, dst, rel, label, etags in FALLBACK_STATIC_EDGES:
        _add_edge(src, dst, rel, label, etags)
    for pid in sorted(plugin_records):
        pn, m = f"plugin:{pid}", getattr(plugin_records[pid], "manifest", None)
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
                    seen.add(nxt); visited.append(nxt); q.append(nxt)
        return visited

    root_fault_ids: Set[str] = set()
    raw_incidents: List[Dict[str, Any]] = []

    def _add_inc(node: Dict[str, Any], sev: str, title: str, detail: str, *, is_root: bool = True, **extra: Any) -> None:
        nid = node["id"]
        if is_root:
            root_fault_ids.add(nid)
        raw_incidents.append({"id": f"inc:{nid}", "severity": sev, "title": title, "detail": detail,
                              "root_node_id": nid, "affected_node_ids": _bfs(nid),
                              "recovery_hint": node["recovery_hint"], **extra})

    for node in nodes:
        nid, kind, health, m = node["id"], node["kind"], node["health"], node["metrics"]
        if kind == "task" and health in ("error", "warn"):
            detail = (f"状态={node['status_text']}"
                      + (f"，退出码={m['last_result']}" if m.get("last_result") is not None else "")
                      + (f"，上次运行={m['last_run']}" if m.get("last_run") else ""))
            can_r = bool(node.get("can_run") and not node.get("redline"))
            extra: Dict[str, Any] = {"can_run": can_r, "redline": bool(node.get("redline")),
                                     "run_key": node.get("name") if can_r else None, "has_log": bool(m.get("has_log"))}
            if node.get("name") == "OH_PostCloseChain" and isinstance(postclose_steps, dict):
                fsteps = [str(s.get("name") or s.get("id") or "") for s in (postclose_steps.get("steps") or [])
                          if isinstance(s, dict) and str(s.get("status") or "").lower() in ("failed", "fail", "error")]
                if fsteps:
                    extra["failed_steps"] = fsteps
            _add_inc(node, health, f"计划任务「{node['title']}」{node['status_text']}", detail, **extra)
        elif kind == "daemon" and health in ("error", "warn"):
            detail = f"常驻状态={node['status_text']}" + (f"，watchdog={m['watchdog']}" if m.get("watchdog") else "")
            _add_inc(node, health, f"常驻进程「{node['title']}」{node['status_text']}", detail,
                     can_run=False, redline=bool(node.get("redline")), has_log=bool(m.get("has_log")))
        elif kind == "plugin" and health == "error":
            _add_inc(node, "error", f"插件「{node['title']}」加载失败", str(m.get("error") or "加载异常"))
        elif kind == "core_bus" and health == "error":
            _add_inc(node, "error", f"核心总线「{node['title']}」异常", node["status_text"])
        elif nid == "entry:hana_jobs" and health == "error":
            fdesc = "、".join(
                f"{c['label']}(连错{c['consecutive_errors']}次)" if c["consecutive_errors"] > 0 else f"{c['label']}({c['last_status']})"
                for c in hana_failed_jobs[:4]
            )
            _add_inc(node, "error", f"Hana 定时班次异常（{len(hana_failed_jobs)} 项失败）", fdesc or node["status_text"])

    for node in nodes:
        if node["kind"] == "data_hub" and node["health"] == "error" and not any(up in root_fault_ids for up in incoming.get(node["id"], ())):
            skeys = node["metrics"].get("critical_stale") or []
            _add_inc(node, "error", f"数据域「{node['title']}」关键产物陈旧",
                     f"陈旧关键产物：{', '.join(skeys)}" if skeys else node["status_text"], is_root=False)
    incidents = sorted(raw_incidents, key=lambda x: (0 if x["severity"] == "error" else 1, -len(x["affected_node_ids"]), x["id"]))
    return edges, incidents
