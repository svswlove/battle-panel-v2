# -*- coding: utf-8 -*-
"""event 插件后端：「事件」卡的唯一只读端点。

契约：`docs/CONTRACT.md`；本插件的数据契约：`docs/event_contract.md`。
数据正本：`OH-Works/任务书/2026-11-21_事件时间轴设计.md` §2（字段/值域全在那份，这里不另立）。

## 边界

- **只读**：经 `ctx.text_dir("event_ledger")` 拿目录 Path，只 `open(..., "r")` 读 JSON；
  不写台账、不改 schema、不做自动抽取（任务书 §3.4）。
- **不重算任何指标**：状态/一句话结论原样取自台账，页面不二次判定。
- **时间口径**：`距今 N 天`、`跨度`、`间隔` 一律用 **Asia/Shanghai 的今天**现场算，
  不落盘、不用台账里的 `_meta.录入日期` 冒充今天（验收 §3）。
- 节点日期有**月精度**（`date_precision = "month"`，如 `2026-06`）：一律按当月 1 日参与
  排序与相减，并把 `gap_approx` 标出来——间隔是近似值，页面必须显示「约」，不许当精确值。

## 排序（任务书 §3.2）

1. 安静（`距今 > 90 天`）的事件沉底；
2. 同组内按 `最近进展日` 倒序；
3. 再按名称，保证同一天多事件顺序稳定（不随文件系统遍历顺序漂）。

## 端点

| 端点 | 用途 |
|---|---|
| `GET /api/p/event/data` | 全部台账（列表 + 节点 + 间隔），5 份合计几十个节点，一次下发 |
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException

from app.core.contract import get_sim_context, is_replay

TZ = timezone(timedelta(hours=8))
TEXT_DIR_NAME = "event_ledger"     # manifest.data.text 里声明的只读文本目录名
QUIET_DAYS = 90                    # 安静超过这个天数 → 沉底 + 标灰（任务书 §3.2）
STATUSES = ("发酵中", "已落地", "已消退", "待观察")
NODE_TYPES = ("政策", "产业", "公司", "盘面")

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _today() -> date:
    """今天的自然日（Asia/Shanghai）。回放态返回模拟交易日。"""
    if is_replay():
        sc = get_sim_context()
        d8 = str(getattr(sc, "as_of_date", "") or "").replace("-", "")[:8]
        if len(d8) == 8 and d8.isdigit():
            try:
                return datetime.strptime(d8, "%Y%m%d").date()
            except ValueError:
                pass
    return datetime.now(TZ).date()


def _parse_date(raw: Any) -> Tuple[Optional[date], str]:
    """`YYYY-MM-DD` → (date, "day")；`YYYY-MM` → (当月 1 日, "month")；其余 → (None, "")。

    月精度按 1 日归一，只用于排序与相减；**区间天数必须配 `approx` 一起用**。
    """
    s = str(raw or "").strip()
    try:
        if _DAY_RE.match(s):
            return datetime.strptime(s, "%Y-%m-%d").date(), "day"
        if _MONTH_RE.match(s):
            return datetime.strptime(s + "-01", "%Y-%m-%d").date(), "month"
    except ValueError:
        return None, ""
    return None, ""


def _text(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _display(d: date, precision: str) -> str:
    """日期展示：月精度只到月（`2025-06`），日精度到日。"""
    return d.strftime("%Y-%m") if precision == "month" else d.isoformat()


def _targets(raw: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for it in raw if isinstance(raw, list) else []:
        if not isinstance(it, dict):
            continue
        out.append({
            "code": _text(it.get("code")),
            "name": _text(it.get("name")),
            "role": _text(it.get("角色")),
        })
    return out


def _nodes(raw: Any, warnings: List[str], label: str) -> List[Dict[str, Any]]:
    """节点归一：算间隔、判月精度、原样保留事实/影响/来源。"""
    rows: List[Dict[str, Any]] = []
    for i, it in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(it, dict):
            warnings.append("%s 第 %d 个节点不是对象，已跳过" % (label, i + 1))
            continue
        d, precision = _parse_date(it.get("date"))
        if d is None:
            warnings.append("%s 第 %d 个节点日期无法解析（%r），已跳过"
                            % (label, i + 1, it.get("date")))
            continue
        declared = _text(it.get("date_precision"))
        if declared and declared not in ("day", "month"):
            warnings.append("%s 节点 %s 的 date_precision=%r 不认识" % (label, it.get("date"), declared))
        kind = _text(it.get("类型"))
        if kind not in NODE_TYPES:
            warnings.append("%s 节点 %s 的类型 %r 不在四值内" % (label, it.get("date"), kind))
        rows.append({
            "date": _text(it.get("date")),
            "date_iso": d.isoformat(),
            "precision": precision,
            "type": kind,
            "title": _text(it.get("标题")),
            "fact": _text(it.get("事实")),
            "impact": _text(it.get("影响")),
            "source": _text(it.get("来源")),
            "note": _text(it.get("备注")),
            "_d": d,
        })
    # 排序：月精度节点在同一天排前面（6 月整月节点 vs 6-27 节点，先粗后细）
    rows.sort(key=lambda n: (n["_d"], n["precision"] != "month"))
    prev: Optional[Dict[str, Any]] = None
    for n in rows:
        if prev is None:
            n["gap_days"] = None
            n["gap_approx"] = False
        else:
            n["gap_days"] = (n["_d"] - prev["_d"]).days
            n["gap_approx"] = (n["precision"] != "day") or (prev["precision"] != "day")
        prev = n
    for n in rows:
        n.pop("_d", None)
    return rows


def _load_one(path: Path, warnings: List[str]) -> Optional[Dict[str, Any]]:
    """读一份台账 → 归一后的载荷；坏文件只记 warning，不拖垮整页。"""
    label = path.name
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        warnings.append("%s 读取失败：%s" % (label, exc))
        return None
    if not isinstance(doc, dict):
        warnings.append("%s 顶层不是对象，已跳过" % label)
        return None

    nodes = _nodes(doc.get("节点"), warnings, label)
    status = _text(doc.get("状态"))
    if status not in STATUSES:
        warnings.append("%s 的状态 %r 不在四值内" % (label, status))

    start_raw = _text(doc.get("起始日"))
    last_raw = _text(doc.get("最近进展日"))
    start_d, start_p = _parse_date(start_raw)
    last_d, last_p = _parse_date(last_raw)
    if start_d is None and nodes:
        start_d = datetime.strptime(nodes[0]["date_iso"], "%Y-%m-%d").date()
        start_p = nodes[0]["precision"]
        start_raw = _display(start_d, start_p)
        if _text(doc.get("起始日")):
            warnings.append("%s 起始日 %r 无法解析，退回首个节点" % (label, doc.get("起始日")))
    if last_d is None and nodes:
        last_d = datetime.strptime(nodes[-1]["date_iso"], "%Y-%m-%d").date()
        last_p = nodes[-1]["precision"]
        last_raw = _display(last_d, last_p)
        if _text(doc.get("最近进展日")):
            warnings.append("%s 最近进展日 %r 无法解析，退回末个节点" % (label, doc.get("最近进展日")))
    if last_d is None:
        warnings.append("%s 没有任何可用日期，已跳过" % label)
        return None

    today = _today()
    in_rep = is_replay()
    if in_rep:
        today_iso = today.isoformat()
        had_nodes = bool(nodes)
        nodes = [n for n in nodes if str(n.get("date_iso") or "") <= today_iso]
        if start_d is not None and start_d > today:
            return None
        if had_nodes and not nodes:
            return None
        if last_d is not None and last_d > today:
            if nodes:
                last_d = datetime.strptime(nodes[-1]["date_iso"], "%Y-%m-%d").date()
                last_p = nodes[-1]["precision"]
                last_raw = _display(last_d, last_p)
            else:
                return None
    days_ago = (today - last_d).days
    return {
        "id": _text(doc.get("id")) or path.stem,
        "name": _text(doc.get("名称")) or path.stem,
        "topic": _text(doc.get("主题")),
        "concept_slug": _text(doc.get("concept_slug")),
        "status": status,
        "start": start_raw,
        "start_precision": start_p,
        "last": last_raw,
        "last_precision": last_p,
        "span_days": (last_d - start_d).days if start_d else None,
        "days_ago": days_ago,
        "quiet": days_ago > QUIET_DAYS,
        "node_count": len(nodes),
        "conclusion": _text(doc.get("一句话结论")),
        "targets": _targets(doc.get("关联标的")),
        "nodes": nodes,
    }


def _sort_key(ev: Dict[str, Any]):
    """安静沉底 → 最近进展日倒序 → 名称。"""
    d, _ = _parse_date(ev["last"])
    return (1 if ev["quiet"] else 0, -d.toordinal() if d else 10 ** 9, ev["name"])


def load_events(root: Path) -> Dict[str, Any]:
    """扫描台账目录 → 页面载荷（列表 + 节点 + 间隔）。纯读，无缓存、无落盘。"""
    warnings: List[str] = []
    events: List[Dict[str, Any]] = []
    if not root.is_dir():
        raise FileNotFoundError("事件台账目录不存在: %s" % root)
    for path in sorted(root.glob("*.json")):
        if path.name.startswith("_"):
            continue
        ev = _load_one(path, warnings)
        if ev is not None:
            events.append(ev)
    events.sort(key=_sort_key)
    return {
        "ok": True,
        "today": _today().isoformat(),
        "dir": str(root),
        "quiet_days": QUIET_DAYS,
        "count": len(events),
        "quiet_count": sum(1 for e in events if e["quiet"]),
        "events": events,
        "warnings": warnings,
    }


def build_payload(ctx: Any) -> Dict[str, Any]:
    """端点主体：目录白名单 → 扫台账。目录缺失抛 503（同 concept 口径）。"""
    root = ctx.text_dir(TEXT_DIR_NAME)
    return load_events(root)


def register(ctx: Any) -> APIRouter:
    """挂载 `/api/p/event`（默认 plugin 挂载，不改 core 路由）。"""
    router = APIRouter()

    @router.get("/data")
    def data() -> Dict[str, Any]:
        """全部事件台账（任务书 §3：左列表 + 右顺序轴一次取齐）。

        · 正常：{ok, today, dir, quiet_days, count, quiet_count, events[], warnings[]}
        · 台账目录缺失 → 503（「数据未部署」语义，不伪造成“今天没有事件”）
        · 单个台账坏 → 跳过该份并进 warnings，其余照常出
        """
        try:
            return build_payload(ctx)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503,
                                detail="事件台账不可用：%s" % exc) from exc
        except Exception as exc:  # noqa: BLE001 - 兜底：不拖垮面板其它卡
            raise HTTPException(status_code=500, detail="事件台账读取失败：%s" % exc) from exc

    return router
