# -*- coding: utf-8 -*-
"""ops 插件：动态运维拓扑聚合与因果故障传播（纯只读）。"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core import paths
from app.core.contract import load_manifest
from app.shared.plugin_kit import load_sibling_module

_ops_extra = load_sibling_module(__file__, __package__ or "", "ops", "ops_extra")
_specs = load_sibling_module(__file__, __package__ or "", "ops", "topology_specs")
globals().update({k: getattr(_specs, k) for k in _specs.__all__})

_REDLINE_TASK_RE = re.compile(
    r"(?:^qmt[_-]|autobuy|auto_buy|exit_executor|cond_?watch|kill_?switch|order_?exec|trade_?(?:bot|exec|auto)|manual_?buy|manual_?sell)",
    re.IGNORECASE,
)


def _read_json_optional(path: Path) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _load_registry(registry_path: Optional[Path] = None) -> Tuple[Optional[Dict[str, Any]], str, Path]:
    p = registry_path or (paths.WS / "OH-Works" / "自动化治理" / "登记册" / "automation_registry.json")
    doc = _read_json_optional(p)
    return (doc, "json", p) if (doc and isinstance(doc.get("entries"), list)) else (None, "fallback", p)


@dataclass
class _SimplePluginRecord:
    id: str; ok: bool; error: Optional[str]; load_ms: float; enabled: bool; manifest: Any


def _load_plugin_records(request: Any) -> Dict[str, Any]:
    panel_v2 = getattr(getattr(getattr(request, "app", None), "state", None), "panel_v2", None)
    if isinstance(panel_v2, dict) and isinstance(panel_v2.get("records"), dict) and panel_v2["records"]:
        return dict(panel_v2["records"])
    fallback: Dict[str, Any] = {}
    if paths.PLUGINS_DIR.is_dir():
        for child in sorted(paths.PLUGINS_DIR.iterdir(), key=lambda x: x.name):
            if not (child.is_dir() and (child / "plugin.json").is_file()):
                continue
            try:
                m = load_manifest(child)
                fallback[m.id] = _SimplePluginRecord(m.id, True, None, 0.0, m.enabled, m)
            except Exception as exc:  # noqa: BLE001
                fallback[child.name] = _SimplePluginRecord(child.name, False, str(exc), 0.0, True, None)
    return fallback


def _task_health(task: Dict[str, Any]) -> Tuple[str, str]:
    st = str(task.get("status") or "").strip()
    if not task.get("active", True) or st == "已退役": return "retired", "已退役"
    if st in ("运行中", "Running"): return "running", "运行中"
    if st in ("失败", "FAIL", "错误"): return "error", "失败"
    return ("ok", "正常") if st in ("成功", "OK", "就绪") else ("warn", st or "未知")


def _daemon_health(daemon: Dict[str, Any], *, in_session: Optional[bool] = None, is_intraday: bool = False) -> Tuple[str, str]:
    st, wd = str(daemon.get("status") or "").strip(), str(daemon.get("watchdog") or "").strip().upper()
    if not daemon.get("active", True) or st == "已退役": return "retired", "已退役"
    if st in ("停", "已停", "DOWN", "挂", "失败"):
        return ("idle", "休市待机") if (st in ("停", "已停", "DOWN") and (wd == "IDLE" or (in_session is False and is_intraday))) else ("error", "已停")
    if st in ("窗口外", "休市待机", "IDLE"): return "idle", "休市待机"
    if st in ("休眠", "盘外休眠"): return "idle", st
    if st in ("活", "UP", "运行中"):
        return ("warn", f"看门狗 {wd}") if wd in ("STALE", "FAIL", "ERROR", "WARN") else ("ok", "运行中")
    return "warn", st or "未知"


def _is_redline_task_name(name: str, reg: Optional[Dict[str, Any]] = None) -> bool:
    return bool((reg and reg.get("redline")) or _REDLINE_TASK_RE.search(str(name or "").strip()))


def _hub_for_artifact(key: str) -> str:
    return _specs.ARTIFACT_TO_HUB.get(key, "hub:ops")


def _norm_postclose_steps(raw: Any, log_path: Optional[Path]) -> Any:
    if isinstance(raw, list):
        steps = [{"name": str(it.get("name") or it.get("id") or ""),
                  "status": str(it.get("status") or "").lower() or ("ok" if it.get("ok") is not False else "failed")}
                 for it in raw if isinstance(it, dict)]
        ok_n = sum(1 for s in steps if s["status"] not in ("failed", "fail", "error"))
        return {"total": len(steps), "ok": ok_n, "failed": len(steps) - ok_n, "steps": steps}
    return raw if isinstance(raw, dict) else _specs.parse_postclose_steps(log_path)


def _build_hana_children(
    hana_meta: Optional[Dict[str, Any]], hana_active: List[Dict[str, Any]],
    reg_by_name: Dict[str, Dict[str, Any]], history_dates: List[str], hist_nodes: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    hana_reg = {str(e.get("name") or "").strip(): e for e in hana_active if str(e.get("name") or "").strip()}
    children, failed, source_ok = [], [], False
    if hana_meta is not None and isinstance(hana_meta.get("jobs"), list):
        source_ok = bool(hana_meta.get("source_ok", False))
        for j in hana_meta["jobs"]:
            if not isinstance(j, dict) or not (jid := str(j.get("id") or "").strip()):
                continue
            reg_ent, log_nid, raw_jh = hana_reg.get(jid) or reg_by_name.get(jid) or {}, f"hana:{jid}", j.get("history_7d")
            job_hist = (
                [{"date": str(it.get("date") or history_dates[idx]),
                  "status": _ops_extra._norm_hist_status(it.get("status")), "detail": str(it.get("detail") or "")}
                 for idx, it in enumerate(raw_jh) if isinstance(it, dict)]
                if isinstance(raw_jh, list) and len(raw_jh) == 7 else []
            )
            if len(job_hist) != 7:
                job_hist = hist_nodes.get(log_nid) or _ops_extra.empty_history_7d(history_dates)
            consec = int(j.get("consecutive_errors") if j.get("consecutive_errors") is not None else (j.get("consecutiveErrors") or 0))
            last_st, enabled = str(j.get("last_status") or "unknown").strip().lower(), bool(j.get("enabled", True))
            child = {
                "id": jid, "reg_id": str(j.get("reg_id") or reg_ent.get("id") or ""),
                "label": str(j.get("label") or reg_ent.get("title") or jid),
                "schedule": str(j.get("schedule") or reg_ent.get("schedule") or ""),
                "actor": str(j.get("actor") or j.get("actorAgentId") or reg_ent.get("owner") or ""),
                "enabled": enabled, "last_run": j.get("last_run") or j.get("lastRunAt"),
                "next_run": j.get("next_run") or j.get("nextRunAt"), "last_status": last_st,
                "last_duration_s": j.get("last_duration_s"), "consecutive_errors": consec,
                "has_log": _ops_extra.has_log_for_node(log_nid), "log_node_id": log_nid, "history_7d": job_hist,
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


def _safe_call(fn: Any, *args: Any, default: Any = None, **kwargs: Any) -> Any:
    try:
        res = fn(*args, **kwargs)
        return res if isinstance(res, dict) else default
    except Exception:  # noqa: BLE001
        return default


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
    contracts = _safe_call(paths.load_artifacts_contract, default={})
    reg_by_id, reg_by_name, startups_active, hana_active = {}, {}, [], []
    for ent in (registry_doc.get("entries", []) if registry_doc else []):
        if not isinstance(ent, dict): continue
        eid, ename = str(ent.get("id") or "").strip(), str(ent.get("name") or "").strip()
        if eid: reg_by_id[eid] = ent
        if ename: reg_by_name[ename] = ent
        if ent.get("active", False):
            (startups_active if eid.startswith(("S", "R")) else hana_active if eid.startswith("H") else []).append(ent)

    postclose_steps = _norm_postclose_steps(ops_meta.get("postclose_steps"), postclose_log_path)
    notify_st = _safe_call(ctx.notify_status, default={}) if hasattr(ctx, "notify_status") else {}
    prewarm_state = _read_json_optional(paths.OUT_DIR / "prewarm_state.json") or {}
    prewarm_plan = _read_json_optional(paths.PANEL_V2_DIR / "prewarm_plan.json") or {}
    hist_doc = _safe_call(ctx.output_read, "ops", "health_history", default={}) if hasattr(ctx, "output_read") else {}
    history_dates, hist_nodes = _ops_extra.extract_history_7d(hist_doc, ops_meta.get("today"))

    nodes: List[Dict[str, Any]] = []
    node_by_id: Dict[str, Dict[str, Any]] = {}

    def _add_node(nid: str, name: str, title: str, lane: str, kind: str, group: str,
                  health: str, status_text: str, *, reg_id: Optional[str] = None,
                  redline: bool = False, can_run: bool = False, summary: str = "",
                  impact_if_down: str = "", recovery_hint: str = "",
                  metrics: Optional[Dict[str, Any]] = None, tags: Optional[List[str]] = None, **extra: Any) -> None:
        if nid in node_by_id:
            return
        node = {
            "id": nid, "reg_id": nid if reg_id is None else reg_id, "name": name, "title": title,
            "lane": lane, "kind": kind, "group": group, "health": health, "status_text": status_text,
            "redline": redline, "can_run": can_run, "summary": summary, "impact_if_down": impact_if_down,
            "recovery_hint": recovery_hint, "metrics": metrics or {}, "tags": tags or [], **extra,
        }
        node_by_id[nid] = node
        nodes.append(node)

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
    hana_health, hana_status, hana_recovery = (
        ("error", f"{len(hana_failed_jobs)} 班次异常",
         f"异常班次：{'、'.join(c['label'] for c in hana_failed_jobs[:4])}。请展开班次回执查看失败日志并复核 Hana 宿主状态")
        if hana_failed_jobs else
        ("ok", f"{len(hana_children)} 班次" if hana_children else "定时巡检", "检查 Hana 客户端是否在线及自动化班次配置")
    )
    _add_node(
        "entry:hana_jobs", "hana_jobs", "Hana 定时班次", "entry", "group", "智能体班次",
        hana_health, hana_status, reg_id="H01-H09",
        summary="Hana 宿主定时班次（盘前准备、盘中巡检、盘后对账与周度维护）",
        impact_if_down="自动巡检、工单开单与盘后人工复核提醒暂停", recovery_hint=hana_recovery,
        metrics={"count": len(hana_children), **{k: hana_summary[k] for k in ("enabled", "ok", "failed", "source_ok")},
                 "children": hana_children}, tags=["guard", "postclose"],
    )

    effective_manual_map: Dict[str, str] = {
        ks: str(v or "") for src in (_specs.SAFE_MAINTENANCE_TASKS, manual_enabled_map)
        for k, v in src.items() if (ks := str(k or "").strip()) and not _is_redline_task_name(ks, reg_by_name.get(ks))
    }
    task_cnt: Counter[str] = Counter()
    for t in tasks_raw:
        if not isinstance(t, dict) or not (tname := str(t.get("name") or "").strip()):
            continue
        health, status_text = _task_health(t)
        if health == "retired":
            task_cnt["retired"] += 1; continue
        task_cnt["total"] += 1
        task_cnt[health if health in ("ok", "running", "error") else "warn"] += 1
        reg = reg_by_name.get(tname) or reg_by_id.get(str(t.get("id") or "")) or {}
        redline = bool(t.get("redline") or reg.get("redline")) or _is_redline_task_name(tname, reg)
        if redline:
            effective_manual_map.pop(tname, None)
        can_run = (not redline) and (tname in effective_manual_map)
        tgroup = str(t.get("group") or reg.get("group") or "计划任务")
        lane = "entry" if (tname in _specs.ENTRY_TASKS or tgroup == "服务watchdog") else "runtime"
        metrics: Dict[str, Any] = {
            **{k: t.get(k) for k in ("state", "last_run", "last_result", "next_run")},
            "schedule": t.get("schedule") or reg.get("schedule"), "log_path": t.get("log_path") or reg.get("log_path"),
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
            )), metrics=metrics,
            tags=(["guard"] if lane == "entry" else []) + (["postclose"] if tname in _specs.POSTCLOSE_NAMES else []) + (
                ["intraday"] if tname == "PanelV2_CondWatch" else []
            ),
        )

    daemon_cnt: Counter[str] = Counter()
    daemon_health_map: Dict[str, str] = {}
    in_session_opt = ops_meta.get("in_session") if isinstance(ops_meta.get("in_session"), bool) else None
    for d in daemons_raw:
        if not isinstance(d, dict) or not (dname := str(d.get("name") or "").strip()):
            continue
        reg = reg_by_name.get(dname) or reg_by_id.get(str(d.get("id") or "")) or {}
        is_intraday = bool(d.get("session_bound") or reg.get("session_bound")) or (dname in _specs.SESSION_BOUND_DAEMONS)
        health, status_text = _daemon_health(d, in_session=in_session_opt, is_intraday=is_intraday)
        if health == "retired":
            daemon_cnt["retired"] += 1; continue
        daemon_cnt["total"] += 1; daemon_cnt[health] += 1; daemon_health_map[dname] = health
        redline, lane = bool(d.get("redline") or reg.get("redline")), ("entry" if dname in _specs.ENTRY_DAEMONS else "runtime")
        _add_node(
            f"daemon:{dname}", dname, str(d.get("title") or reg.get("title") or dname), lane, "daemon",
            str(d.get("group") or reg.get("group") or "引擎常驻"), health, status_text,
            reg_id=str(d.get("id") or reg.get("id") or ""), redline=redline,
            summary=str(d.get("desc") or reg.get("summary") or ""),
            impact_if_down=str(d.get("impact_if_down") or reg.get("impact_if_down") or ""),
            recovery_hint=str(d.get("recovery_hint") or reg.get("recovery_hint") or (
                "红线交易进程，严禁面板直接重启，请在终端按 SOP 排查" if redline else "检查对应日志与看门狗守护状态"
            )),
            metrics={**{k: d.get(k) for k in ("pid", "started_at", "signal", "proc_count", "watchdog")},
                     "port": d.get("port") or reg.get("port"), "log_path": d.get("log_path") or reg.get("log_path")},
            tags=(["guard"] if lane == "entry" else []) + (["intraday"] if dname in _specs.INTRADAY_NAMES else []) + (
                ["service"] if dname in ("panel-8810", "finqa-server", "wb2api", "panel_tray") else []
            ),
        )

    fresh_by_key = {str(it["key"]): it for it in freshness_raw if isinstance(it, dict) and it.get("key")}
    hub_children: Dict[str, List[Dict[str, Any]]] = {spec["id"]: [] for spec in _specs.HUB_SPECS}
    artifact_info: Dict[str, Dict[str, Any]] = {}
    art_cnt: Counter[str] = Counter()
    for akey in sorted(set(contracts) | set(fresh_by_key)):
        c_ent, f_ent = contracts.get(akey) or {}, fresh_by_key.get(akey) or {}
        st = str(f_ent.get("state") or "未知").strip()
        prod = c_ent.get("producer") if isinstance(c_ent.get("producer"), dict) else {}
        frule = c_ent.get("freshness_rule") if isinstance(c_ent.get("freshness_rule"), dict) else {}
        art_cnt["total"] += 1; art_cnt[st] += 1
        child = {
            "key": akey, "label": str(f_ent.get("label") or c_ent.get("label") or akey),
            "tier": str(c_ent.get("tier") or "normal").strip(), "state": st, "latest": f_ent.get("latest"),
            "cadence": str(f_ent.get("cadence") or prod.get("cadence") or ""), "chain_step": prod.get("chain_step"),
            "owner": str(c_ent.get("owner") or ""), "check_by": str(frule.get("check_by") or ""),
            "depends_on": list(c_ent.get("depends_on") or []), "source": str(f_ent.get("source") or ""),
            "path": str(c_ent.get("path") or ""),
        }
        artifact_info[akey] = child
        hub_children.setdefault(_hub_for_artifact(akey), []).append(child)

    for spec in _specs.HUB_SPECS:
        hid, children = spec["id"], hub_children.get(spec["id"], [])
        crit_stale = [c for c in children if c["tier"] == "critical" and c["state"] == "陈旧"]
        any_stale = [c for c in children if c["state"] == "陈旧"]
        any_pending = [c for c in children if c["state"] == "待更新"]
        fresh_cnt = sum(1 for c in children if c["state"] == "新鲜")
        h_health, h_status = (
            ("error", f"{len(crit_stale)} 项关键陈旧") if crit_stale else
            ("warn", f"{len(any_stale)} 陈旧 / {len(any_pending)} 待更新" if any_stale else f"{len(any_pending)} 项待更新")
            if (any_stale or any_pending) else ("ok", f"{fresh_cnt}/{len(children)} 新鲜" if children else "就绪")
        )
        hint = (f"关键产物陈旧：{'、'.join(f'{c['label']}({c['key']})' for c in crit_stale[:4])}。" if crit_stale else "") + spec["recovery_hint"]
        _add_node(
            hid, spec["name"], spec["title"], "data", "data_hub", "数据域", h_health, h_status,
            summary=spec["summary"], impact_if_down=spec["impact_if_down"], recovery_hint=hint,
            metrics={"total": len(children), "fresh": fresh_cnt, "pending": len(any_pending),
                     "stale": len(any_stale), "critical_stale": [c["key"] for c in crit_stale], "children": children},
            tags=["data"] + (["postclose"] if hid in ("hub:kline", "hub:sector_amv", "hub:selection", "hub:sentiment", "hub:ops") else []) + (
                ["intraday"] if hid in ("hub:portfolio", "hub:sector_amv", "hub:kline") else []
            ),
        )

    tick_h, panel_h, in_session = daemon_health_map.get("tick_feed", "ok"), daemon_health_map.get("panel-8810", "ok"), bool(ops_meta.get("in_session"))
    q_h, q_s = (("error", "面板服务已停") if panel_h == "error" else ("warn", "tick_feed 已停") if tick_h == "error" and in_session else
                ("warn", "行情源告警") if tick_h == "warn" else ("ok", "盘中活跃" if in_session else "就绪"))
    _add_node("core:quotes", "quotes", "实时行情总线", "data", "core_bus", "核心总线", q_h, q_s,
              summary="面板实时行情与五档/分时通道（eltdx + tick_feed + 8810 core.quotes）",
              impact_if_down="K 线实时分时、自选池跳价、盘中看板与预警评估失去实时报价",
              recovery_hint="检查 tick_feed 与 panel-8810 状态及行情源连通性",
              metrics={"tick_feed": tick_h, "panel_8810": panel_h, "in_session": in_session}, tags=["intraday", "data"])

    n_en, n_cfg, n_fails = bool(notify_st.get("enabled")), bool(notify_st.get("configured")), int(notify_st.get("consecutive_fails") or 0)
    n_h, n_s = (("error", f"连续失败 {n_fails} 次") if n_fails >= 3 else ("warn", f"最近失败 {n_fails} 次") if n_fails > 0 else
                ("warn", "未配置凭据") if not n_cfg else ("idle", "已关闭") if not n_en else ("ok", "正常"))
    _add_node("core:notify", "notify", "预警 QQ 推送总线", "data", "core_bus", "核心总线", n_h, n_s,
              summary="全系统唯一 QQ 推送通道（仅服务盘中预警提醒，core.notify）", impact_if_down="盘中预警命中后无法送达 QQ",
              recovery_hint=str(notify_st.get("last_error") or "检查 /api/notify/status 与 QQ 机器人凭据"),
              metrics={"channel": notify_st.get("channel") or "qq", "enabled": n_en, "configured": n_cfg,
                       "queued": int(notify_st.get("queued") or 0), "sent": int(notify_st.get("sent") or 0),
                       "failed": int(notify_st.get("failed") or 0), "consecutive_fails": n_fails,
                       "last_ok_ts": notify_st.get("last_ok_ts"), "last_error": notify_st.get("last_error")}, tags=["intraday"])

    pw_tasks = prewarm_plan.get("tasks") if isinstance(prewarm_plan.get("tasks"), list) else []
    pw_done = prewarm_state.get("done") if isinstance(prewarm_state.get("done"), dict) else {}
    pw_failed = prewarm_state.get("failed") if isinstance(prewarm_state.get("failed"), dict) else {}
    pw_total, pw_done_cnt, pw_fail_cnt = len(pw_tasks), len(pw_done), len(pw_failed)
    pw_h, pw_s = (("warn", f"{pw_done_cnt}/{pw_total or pw_done_cnt}（{pw_fail_cnt} 失败）") if pw_fail_cnt > 0 else
                  ("ok", f"{pw_done_cnt}/{pw_total or pw_done_cnt} 已热") if pw_done_cnt > 0 else ("idle", "待预热"))
    _add_node("core:prewarm", "prewarm", "盘后缓存预热", "data", "core_bus", "核心总线", pw_h, pw_s,
              summary="盘后数据就绪后按 prewarm_plan.json 依次预热高耗时读端点",
              impact_if_down="首次打开板块/自选/温度计页面时首屏加载偏慢（不影响数据正确性）",
              recovery_hint="检查 prewarm_plan.json 中失败路径是否已迁移或退役" if pw_fail_cnt else "盘后自动运行，无需干预",
              metrics={"expected": prewarm_state.get("expected"), "total": pw_total, "done": pw_done_cnt,
                       "failed": pw_fail_cnt, "last_run_at": prewarm_state.get("last_run_at"),
                       "last_elapsed_ms": prewarm_state.get("last_elapsed_ms"), "failed_paths": sorted(pw_failed)[:10]}, tags=["postclose"])

    plugin_records = _load_plugin_records(request)
    plugin_consumed_artifacts: Dict[str, Set[str]] = {}
    plugin_consumed_hubs: Dict[str, Set[str]] = {}
    plugin_depends_map: Dict[str, Set[str]] = {}
    for pid in sorted(plugin_records):
        m = getattr(plugin_records[pid], "manifest", None)
        arts: Set[str] = set(_specs.PLUGIN_IMPLICIT_ARTIFACTS.get(pid, ()))
        hubs: Set[str] = set()
        deps: Set[str] = set()
        if m is not None:
            for ak in (*(getattr(m, "panel_read", ()) or ()), *(getattr(m, "json_read", ()) or ())):
                arts.add(str(ak)); hubs.add(_hub_for_artifact(str(ak)))
            for db_s in (str(x) for x in (getattr(m, "data_read", ()) or ())):
                if db_s in _specs.DB_TO_HUB:
                    hubs.add(_specs.DB_TO_HUB[db_s])
                arts.update(_specs.DB_TO_ARTIFACTS.get(db_s, ()))
            hubs.update(_specs.TEXT_TO_HUB[str(td)] for td in (getattr(m, "text_read", ()) or ()) if str(td) in _specs.TEXT_TO_HUB)
            deps.update(str(dep) for dep in (getattr(m, "depends", ()) or ()))
        hubs.update(_hub_for_artifact(ak) for ak in arts)
        if pid == "valuation" and not hubs:
            hubs.add("hub:kline")
        plugin_consumed_artifacts[pid], plugin_consumed_hubs[pid], plugin_depends_map[pid] = arts, hubs, deps
    for up_pid, dn_pid, _ in _specs.KNOWN_CROSS_PLUGIN_EDGES:
        if up_pid in plugin_records and dn_pid in plugin_records:
            plugin_depends_map.setdefault(dn_pid, set()).add(up_pid)

    plug_cnt: Counter[str] = Counter()
    for pid in sorted(plugin_records):
        rec, m = plugin_records[pid], getattr(plugin_records[pid], "manifest", None)
        enabled, ok, err = bool(getattr(rec, "enabled", True)), bool(getattr(rec, "ok", True)), getattr(rec, "error", None)
        load_ms = round(float(getattr(rec, "load_ms", 0.0) or 0.0), 2)
        cards = list(getattr(getattr(m, "frontend", None), "cards", ()) or ()) if m else []
        backend_only, card_key = len(cards) == 0, (f"{pid}::{cards[0].id}" if cards else None)
        display_name, version = str(getattr(m, "name", "") or pid), str(getattr(m, "version", "") or "")
        stale_up = [
            {"key": ak, "label": str(ai.get("label") or ak), "latest": str(ai.get("latest") or "")}
            for ak in sorted(plugin_consumed_artifacts.get(pid, set()))
            if (ai := artifact_info.get(ak)) and ai.get("tier") == "critical" and ai.get("state") == "陈旧"
        ]
        plug_cnt["total"] += 1
        if not enabled:
            p_h, p_s, p_hint = "retired", "已禁用", "插件已在 plugin.json 中设置 enabled=false"; plug_cnt["disabled"] += 1
        elif not ok:
            p_h, p_s, p_hint = "error", "加载失败", f"插件加载报错：{err or '未知错误'}，请检查后端代码与 manifest"; plug_cnt["error"] += 1
        elif stale_up:
            p_h, p_s, p_hint = "degraded", "降级", f"上游关键产物陈旧：{'、'.join(f'{x['label']}({x['key']})' for x in stale_up[:4])}。请先修复对应盘后链步骤后刷新"
            plug_cnt["degraded"] += 1
        else:
            p_h, p_s, p_hint = "ok", "正常", "运行正常"; plug_cnt["ok"] += 1
        _add_node(
            f"plugin:{pid}", pid, display_name, "plugins", "plugin", "后端服务插件" if backend_only else "面板页面插件",
            p_h, p_s, version=version, load_ms=load_ms, backend_only=backend_only, card_key=card_key,
            summary=f"{display_name}插件（v{version or '?'}，{'仅后端接口' if backend_only else f'卡片 {card_key}'}）",
            impact_if_down=f"面板「{display_name}」页面或接口不可用", recovery_hint=p_hint,
            metrics={"version": version, "load_ms": load_ms, "enabled": enabled, "ok": ok, "error": err,
                     "backend_only": backend_only, "card_key": card_key, "stale_upstream": stale_up,
                     "consumed_artifacts": sorted(plugin_consumed_artifacts.get(pid, set()))}, tags=["plugin"],
        )

    for pid, deps in plugin_depends_map.items():
        node = node_by_id.get(f"plugin:{pid}")
        if node and node["health"] == "ok" and (bad_deps := [d for d in sorted(deps) if node_by_id.get(f"plugin:{d}", {}).get("health") == "error"]):
            node.update(health="degraded", status_text="降级", recovery_hint=f"上游依赖插件异常：{', '.join(bad_deps)}")
            node["metrics"]["failed_depends"] = bad_deps; plug_cnt["ok"] -= 1; plug_cnt["degraded"] += 1

    for node in nodes:
        nid, kind, metrics = node["id"], node["kind"], node.setdefault("metrics", {})
        metrics["has_log"] = _ops_extra.has_log_for_node(nid)
        if kind in ("data_hub", "plugin"):
            pairs = (
                [(s, str(ch.get("label") or ch.get("key") or "")) for ch in (metrics.get("children") or []) if (s := hist_nodes.get(f"artifact:{ch.get('key') or ''}"))]
                if kind == "data_hub" else
                ([(hist_nodes[nid], node["title"])] if nid in hist_nodes else []) + [(s, str((artifact_info.get(ak) or {}).get("label") or ak)) for ak in sorted(plugin_consumed_artifacts.get(node["name"], set())) if (s := hist_nodes.get(f"artifact:{ak}"))]
            )
            metrics["history_7d"] = _ops_extra.aggregate_history_7d(history_dates, [p[0] for p in pairs], member_labels=[p[1] for p in pairs]) if pairs else ((hist_nodes.get(nid) if kind == "data_hub" else None) or _ops_extra.empty_history_7d(history_dates))
        elif nid == "entry:hana_jobs" and nid not in hist_nodes:
            hc = [c for c in hana_children if isinstance(c.get("history_7d"), list)]
            metrics["history_7d"] = _ops_extra.aggregate_history_7d(history_dates, [c["history_7d"] for c in hc], member_labels=[str(c.get("label") or c.get("id") or "") for c in hc])
        else: metrics["history_7d"] = hist_nodes.get(nid) or _ops_extra.empty_history_7d(history_dates)

    edges, incidents = _specs.build_edges_and_incidents(
        nodes, node_by_id, registry_doc, reg_by_id, reg_by_name,
        plugin_records, plugin_consumed_hubs, plugin_depends_map, postclose_steps, hana_failed_jobs,
    )
    meta_out: Dict[str, Any] = {
        **{k: ops_meta.get(k) for k in ("updated_at", "today", "trade_date", "is_trading_day", "in_session")},
        "registry_format": registry_format, "registry_path": str(reg_path), "postclose_steps": postclose_steps,
        "history_dates": history_dates, "hana_summary": hana_summary, "manual_enabled": effective_manual_map,
    }
    if refresh_info is not None:
        meta_out["_refresh"] = refresh_info
    summary_out = {
        **{f"plugins_{k}": plug_cnt[k] for k in ("total", "ok", "degraded", "error", "disabled")},
        "tasks_total": task_cnt["total"], "tasks_ok": task_cnt["ok"], "tasks_running": task_cnt["running"],
        "tasks_fail": task_cnt["error"], "tasks_warn": task_cnt["warn"], "tasks_retired": task_cnt["retired"],
        "daemons_total": daemon_cnt["total"], "daemons_ok": daemon_cnt["ok"], "daemons_warn": daemon_cnt["warn"],
        "daemons_down": daemon_cnt["error"], "daemons_idle": daemon_cnt["idle"], "daemons_retired": daemon_cnt["retired"],
        "artifacts_total": art_cnt["total"], "artifacts_fresh": art_cnt["新鲜"],
        "artifacts_pending": art_cnt["待更新"], "artifacts_stale": art_cnt["陈旧"], "incidents_count": len(incidents),
    }
    return {"ok": True, "meta": meta_out, "summary": summary_out, "lanes": _specs.LANES,
            "nodes": nodes, "edges": edges, "incidents": incidents, "ops": ops_doc}
