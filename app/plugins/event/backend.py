# -*- coding: utf-8 -*-
"""event 插件后端：只读扫描 `event_ledger`，提供 `GET /api/p/event/data`。"""
from __future__ import annotations

import json, re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, HTTPException
from app.core.contract import get_sim_context, is_replay

TZ, TEXT_DIR_NAME, QUIET_DAYS = timezone(timedelta(hours=8)), "event_ledger", 90
STATUSES, NODE_TYPES = ("发酵中", "已落地", "已消退", "待观察"), ("政策", "产业", "公司", "盘面")
_DAY_RE, _MONTH_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$"), re.compile(r"^\d{4}-\d{2}$")

def _today() -> date:
    if is_replay():
        d8 = str(getattr(get_sim_context(), "as_of_date", "") or "").replace("-", "")[:8]
        if len(d8) == 8 and d8.isdigit():
            try:
                return datetime.strptime(d8, "%Y%m%d").date()
            except ValueError:
                pass
    return datetime.now(TZ).date()

def _parse_date(raw: Any) -> Tuple[Optional[date], str]:
    s = str(raw or "").strip()
    try:
        if _DAY_RE.match(s):
            return datetime.strptime(s, "%Y-%m-%d").date(), "day"
        if _MONTH_RE.match(s):
            return datetime.strptime(s + "-01", "%Y-%m-%d").date(), "month"
    except ValueError:
        pass
    return None, ""

def _text(v: Any) -> str: return "" if v is None else str(v).strip()
def _display(d: date, precision: str) -> str: return d.strftime("%Y-%m") if precision == "month" else d.isoformat()
def _targets(raw: Any) -> List[Dict[str, str]]:
    return [{"code": _text(it.get("code")), "name": _text(it.get("name")), "role": _text(it.get("角色"))}
            for it in (raw if isinstance(raw, list) else []) if isinstance(it, dict)]

def _nodes(raw: Any, warnings: List[str], label: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for i, it in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(it, dict):
            warnings.append(f"{label} 第 {i + 1} 个节点不是对象，已跳过")
            continue
        d, precision = _parse_date(it.get("date"))
        if d is None:
            warnings.append(f"{label} 第 {i + 1} 个节点日期无法解析（{it.get('date')!r}），已跳过")
            continue
        if (declared := _text(it.get("date_precision"))) and declared not in ("day", "month"):
            warnings.append(f"{label} 节点 {it.get('date')} 的 date_precision={declared!r} 不认识")
        if (kind := _text(it.get("类型"))) not in NODE_TYPES:
            warnings.append(f"{label} 节点 {it.get('date')} 的类型 {kind!r} 不在四值内")
        rows.append({
            "date": _text(it.get("date")), "date_iso": d.isoformat(), "precision": precision, "type": kind,
            "title": _text(it.get("标题")), "fact": _text(it.get("事实")), "impact": _text(it.get("影响")),
            "source": _text(it.get("来源")), "note": _text(it.get("备注")), "_d": d,
        })
    rows.sort(key=lambda n: (n["_d"], n["precision"] != "month"))
    prev: Optional[Dict[str, Any]] = None
    for n in rows:
        n["gap_days"] = None if prev is None else (n["_d"] - prev["_d"]).days
        n["gap_approx"] = False if prev is None else (n["precision"] != "day" or prev["precision"] != "day")
        prev = n
    for n in rows:
        n.pop("_d", None)
    return rows

def _node_date(node: Dict[str, Any]) -> Tuple[date, str, str]:
    d, p = datetime.strptime(node["date_iso"], "%Y-%m-%d").date(), node["precision"]
    return d, p, _display(d, p)

def _load_one(path: Path, warnings: List[str]) -> Optional[Dict[str, Any]]:
    label = path.name
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        warnings.append(f"{label} 读取失败：{exc}")
        return None
    if not isinstance(doc, dict):
        warnings.append(f"{label} 顶层不是对象，已跳过")
        return None
    nodes = _nodes(doc.get("节点"), warnings, label)
    if (status := _text(doc.get("状态"))) not in STATUSES:
        warnings.append(f"{label} 的状态 {status!r} 不在四值内")
    start_raw, last_raw = _text(doc.get("起始日")), _text(doc.get("最近进展日"))
    start_d, start_p = _parse_date(start_raw)
    last_d, last_p = _parse_date(last_raw)
    if start_d is None and nodes:
        start_d, start_p, start_raw = _node_date(nodes[0])
        if _text(doc.get("起始日")):
            warnings.append(f"{label} 起始日 {doc.get('起始日')!r} 无法解析，退回首个节点")
    if last_d is None and nodes:
        last_d, last_p, last_raw = _node_date(nodes[-1])
        if _text(doc.get("最近进展日")):
            warnings.append(f"{label} 最近进展日 {doc.get('最近进展日')!r} 无法解析，退回末个节点")
    if last_d is None:
        warnings.append(f"{label} 没有任何可用日期，已跳过")
        return None
    today = _today()
    in_rep = is_replay()
    revealed = (not in_rep) or bool(getattr(get_sim_context(), "reveal", False))
    if in_rep:
        today_iso, had_nodes = today.isoformat(), bool(nodes)
        nodes = [n for n in nodes if str(n.get("date_iso") or "") <= today_iso]
        if (start_d is not None and start_d > today) or (had_nodes and not nodes):
            return None
        if last_d > today:
            if not nodes:
                return None
            last_d, last_p, last_raw = _node_date(nodes[-1])
    eff_status = status if revealed else "待观察"
    eff_conclusion = _text(doc.get("一句话结论")) if revealed else ""
    days_ago = (today - last_d).days
    return {
        "id": _text(doc.get("id")) or path.stem, "name": _text(doc.get("名称")) or path.stem,
        "topic": _text(doc.get("主题")), "concept_slug": _text(doc.get("concept_slug")), "status": eff_status,
        "start": start_raw, "start_precision": start_p, "last": last_raw, "last_precision": last_p,
        "span_days": (last_d - start_d).days if start_d else None, "days_ago": days_ago, "quiet": days_ago > QUIET_DAYS,
        "node_count": len(nodes), "conclusion": eff_conclusion, "causal_masked": not revealed,
        "targets": _targets(doc.get("关联标的")), "nodes": nodes,
    }

def _sort_key(ev: Dict[str, Any]):
    d, _ = _parse_date(ev["last"])
    return (1 if ev["quiet"] else 0, -d.toordinal() if d else 10 ** 9, ev["name"])

def load_events(root: Path) -> Dict[str, Any]:
    if not root.is_dir():
        raise FileNotFoundError(f"事件台账目录不存在: {root}")
    warnings: List[str] = []
    in_rep = is_replay()
    revealed = (not in_rep) or bool(getattr(get_sim_context(), "reveal", False))
    events = sorted((ev for p in sorted(root.glob("*.json")) if not p.name.startswith("_") and (ev := _load_one(p, warnings)) is not None), key=_sort_key)
    return {"ok": True, "today": _today().isoformat(), "dir": str(root), "quiet_days": QUIET_DAYS,
            "replay": in_rep, "revealed": revealed,
            "count": len(events), "quiet_count": sum(1 for e in events if e["quiet"]), "events": events, "warnings": warnings}

def build_payload(ctx: Any) -> Dict[str, Any]: return load_events(ctx.text_dir(TEXT_DIR_NAME))

def register(ctx: Any) -> APIRouter:
    router = APIRouter()
    @router.get("/data")
    def data() -> Dict[str, Any]:
        try:
            return build_payload(ctx)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"事件台账不可用：{exc}") from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"事件台账读取失败：{exc}") from exc
    return router
