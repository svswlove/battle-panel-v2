# -*- coding: utf-8 -*-
"""decisions.py · 预警卡「决策点」分区数据装配（纯只读，不做二次判定）。"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from app.core import paths as _paths
from app.shared.plugin_kit import load_sibling_module

S = load_sibling_module(__file__, __package__ or "", "alert", "schema")

PANEL_DIR = str(_paths.PANEL_DIR)
STATE_DIR = str(_paths.WS / "engine" / "state")
PLAN_TPL = "wake_plan_{date8}.json"
EVENTS_FILE = os.path.join(STATE_DIR, "wake_events.jsonl")
STATUS_FILE = os.path.join(STATE_DIR, "wake_eval_status.json")
DAY8_RE = re.compile(r"^\d{8}$")
HEARTBEAT_STALE_S, LATEST_PLAN_PROBE_DAYS = 180, 10
METRIC_LABELS: Dict[str, str] = {
    "exec_failure": "执行失败数", "index_price": "指数价", "zt_total": "涨停家数",
    "zhaban_rate": "炸板率", "stock_price": "股价", "change_pct": "涨跌幅%",
    "line_value": "动态线", "price_vs_line": "现价−线值", "day_low": "当日最低",
}


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _iso(date8: str) -> str:
    return f"{date8[:4]}-{date8[4:6]}-{date8[6:]}"


def _age_s(stamp: Any, now: datetime) -> Optional[int]:
    if not stamp:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return max(0, int((now - datetime.strptime(str(stamp), fmt)).total_seconds()))
        except (TypeError, ValueError):
            continue
    return None


def _fmt_val(v: Any) -> str:
    if isinstance(v, bool):
        return str(v)
    return f"{v:g}" if isinstance(v, (int, float)) else ("—" if v is None else str(v))


def _metric_head(d: Dict[str, Any]) -> str:
    m = str(d.get("metric") or "?")
    label = METRIC_LABELS.get(m, m)
    return f"{label}({d['code']})" if d.get("code") else label


def _cond_text(cond: Any) -> str:
    if not isinstance(cond, dict):
        return ""
    terms = [t for t in (cond.get("terms") or []) if isinstance(t, dict)]
    if not terms:
        return ""
    joiner = " 且 " if str(cond.get("logic") or "AND").upper() == "AND" else " 或 "
    return joiner.join(f"{_metric_head(t)} {t.get('op') or '?'} {_fmt_val(t.get('value'))}" for t in terms)


def _trigger_text(values: Any) -> str:
    if not isinstance(values, list) or not values:
        return ""
    return "、".join(
        f"{_metric_head(it)}={_fmt_val(it.get('value'))}（阈值 {it.get('op') or '?'} {_fmt_val(it.get('threshold'))}）"
        for it in values if isinstance(it, dict)
    )


def load_plan(date8: str) -> Dict[str, Any]:
    file_name = PLAN_TPL.format(date8=date8)
    base: Dict[str, Any] = {
        "present": False, "reason": "not_generated", "file": file_name,
        "trade_date": None, "generated_at": None, "source": None,
        "count": 0, "items": [], "latest_plan_date": None,
    }
    text = _read_text(os.path.join(PANEL_DIR, file_name))
    if text is None:
        return base
    try:
        doc = json.loads(text)
    except (TypeError, ValueError):
        return {**base, "reason": "unreadable"}
    if not isinstance(doc, dict):
        return {**base, "reason": "unreadable"}
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    td = str(meta.get("trade_date") or "")
    base.update(trade_date=td or None, generated_at=meta.get("generated_at"), source=meta.get("source"))
    if td != _iso(date8):
        return {**base, "reason": "trade_date_mismatch"}
    items = [{
        "dp_id": str(p.get("dp_id") or "?"), "theme": str(p.get("theme") or ""),
        "severity": str(p.get("severity") or ""), "window": str(p.get("window") or ""),
        "confirm_points": p.get("confirm_points"), "condition_text": _cond_text(p.get("condition")),
        "condition": p.get("condition"), "require_cross_down": bool(p.get("require_cross_down")),
        "hysteresis_text": _cond_text(p.get("hysteresis_exit")), "hysteresis_exit": p.get("hysteresis_exit"),
        "runbook": p.get("runbook") if isinstance(p.get("runbook"), dict) else {},
        "hits": 0, "last_hit_ts": None, "last_trigger_values": [], "last_trigger_text": "",
    } for p in (doc.get("plans") or []) if isinstance(p, dict)]
    return {**base, "present": True, "reason": None, "count": len(items), "items": items}


def latest_plan_date(date8: str) -> Optional[str]:
    try:
        base = datetime.strptime(date8, "%Y%m%d")
    except ValueError:
        return None
    for back in range(1, LATEST_PLAN_PROBE_DAYS + 1):
        d = (base - timedelta(days=back)).strftime("%Y%m%d")
        if os.path.isfile(os.path.join(PANEL_DIR, PLAN_TPL.format(date8=d))):
            return _iso(d)
    return None


def load_events(trade_date_iso: str) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    bad_lines = 0
    for line in (_read_text(EVENTS_FILE) or "").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            ev = json.loads(s)
        except (TypeError, ValueError):
            bad_lines += 1
            continue
        if not isinstance(ev, dict):
            bad_lines += 1
        elif str(ev.get("trade_date") or "") == trade_date_iso:
            rows.append(ev)
    rows.sort(key=lambda e: str(e.get("ts") or ""))
    timeline = [{
        "ts": str(ev.get("ts") or ""), "dp_id": str(ev.get("dp_id") or ""),
        "theme": str(ev.get("theme") or ""), "severity": str(ev.get("severity") or ""),
        "confirm_points": ev.get("confirm_points"), "trigger_values": ev.get("trigger_values") or [],
        "trigger_text": _trigger_text(ev.get("trigger_values")),
    } for ev in rows]
    return {"count": len(timeline), "timeline": timeline, "bad_lines": bad_lines}


def load_evaluator(now: datetime, plan_file: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "state": "UNKNOWN", "raw_status": None, "pid": None, "last_heartbeat": None,
        "heartbeat_age_s": None, "stale": False, "plan_path": None,
        "plan_path_matches_today": None, "note": None,
    }
    doc = S.read_json_dict(STATUS_FILE)
    if doc is None:
        return {**out, "note": "status_file_missing_or_unreadable"}
    raw = str(doc.get("status") or "").upper()
    age, pp = _age_s(doc.get("last_heartbeat"), now), doc.get("plan_path")
    out.update(
        raw_status=raw or None, pid=doc.get("pid"), last_heartbeat=doc.get("last_heartbeat"),
        heartbeat_age_s=age, plan_path=pp,
        plan_path_matches_today=(str(pp).replace("\\", "/").rsplit("/", 1)[-1] == plan_file) if pp else None,
    )
    if raw == "RUNNING":
        out.update(state="RUNNING", stale=age is not None and age > HEARTBEAT_STALE_S)
    elif raw == "EXITED":
        out["state"] = "EXITED"
    else:
        out["note"] = "status_unknown_value"
    return out


def switch_state() -> Dict[str, Any]:
    try:
        return load_sibling_module(__file__, __package__ or "", "alert", "wake_switch").read_switch()
    except Exception:  # noqa: BLE001
        return {"enabled": True, "ok": False, "reason": "module_unavailable_default_on",
                "updated_at": None, "by": None, "path": None}


def build(now: Optional[datetime] = None, date8: Optional[str] = None) -> Dict[str, Any]:
    now = now or datetime.now()
    today_d8 = now.strftime("%Y%m%d")
    date8 = date8 or today_d8
    iso = _iso(date8)
    plan = load_plan(date8)
    if not plan["present"]:
        plan["latest_plan_date"] = latest_plan_date(date8)
    hits = load_events(iso)

    by_dp: Dict[str, List[Dict[str, Any]]] = {}
    for row in hits["timeline"]:
        by_dp.setdefault(row["dp_id"], []).append(row)
    for item in plan["items"]:
        rows = by_dp.get(item["dp_id"]) or []
        item["hits"] = len(rows)
        if rows:
            last = rows[-1]
            item.update(last_hit_ts=last["ts"], last_trigger_values=last["trigger_values"], last_trigger_text=last["trigger_text"])

    plan_ids = {item["dp_id"] for item in plan["items"]}
    unplanned = sorted(
        [{"dp_id": dp_id, "theme": rows[-1]["theme"], "count": len(rows),
          "last_ts": rows[-1]["ts"], "last_trigger_text": rows[-1]["trigger_text"]}
         for dp_id, rows in by_dp.items() if dp_id not in plan_ids],
        key=lambda r: str(r.get("last_ts") or ""),
    )
    return {
        "ok": True, "now": now.strftime("%Y-%m-%d %H:%M:%S"), "date": iso, "date8": date8,
        "is_today": date8 == today_d8, "plan": plan, "hits": {**hits, "unplanned": unplanned},
        "evaluator": load_evaluator(now, plan["file"]), "switch": switch_state(),
        "caliber": {
            "readonly": True, "heartbeat_stale_s": HEARTBEAT_STALE_S,
            "no_recompute": "命中次数/触发值取 wake_events.jsonl 原值，不重算条件",
            "plan_items": "计划条目原样展示，不标已满足/未满足",
            "switch_scope": "关 = 不叫醒夏天（不调 wake_agent）；评估与事件落盘照常，alert 推送不受影响",
            "sources": {
                "plan": "data/panel/wake_plan_{YYYYMMDD}.json（build_wake_plan.py）",
                "events": "engine/state/wake_events.jsonl（wake_eval.py 追加）",
                "status": "engine/state/wake_eval_status.json（60s 心跳）",
                "switch": "engine/state/wake_switch.json（common/wake_switch.py）",
            },
        },
    }
