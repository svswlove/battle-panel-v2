# -*- coding: utf-8 -*-
"""复盘判断台账 · 只读读取器（data/panel/hyp_ledger.json）。

职责
    给 8810 `review` 插件提供 `GET /api/review_ledger.json` 所需近 30 日判断兑现率、
    待核销（pending）清单与当日刚核销记录。
    - 100% 只读，零写盘、零数据库连接；
    - 支持 `sim` 回放态防前视掩码：只纳入 `raised <= cutoff_d8`，对 `verified > cutoff_d8`
      的条目还原为 `pending` 隐藏未来结果，严防时光机剧透。
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core import paths
from app.core.contract import get_sim_context, is_replay

_DATE_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$")


def ledger_path() -> Path:
    return paths.PANEL_DIR / "hyp_ledger.json"


def _norm_d8(raw: Optional[str]) -> Optional[str]:
    s = str(raw or "").strip()
    if not s:
        return None
    m = _DATE_RE.match(s)
    if not m:
        return None
    y, mo, d = m.groups()
    try:
        dt.date(int(y), int(mo), int(d))
    except ValueError:
        return None
    return f"{y}{mo}{d}"


def _d8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 else d8


def _replay_cutoff_d8() -> Optional[str]:
    if not is_replay():
        return None
    sc = get_sim_context()
    d8 = _norm_d8(getattr(sc, "as_of_date", None))
    if not d8:
        return None
    if bool(getattr(sc, "reveal", False)):
        return d8
    # 未破壁揭晓前，回放可见水线止于前一日
    prev = dt.datetime.strptime(d8, "%Y%m%d").date() - dt.timedelta(days=1)
    return prev.strftime("%Y%m%d")


def _read_raw_records(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    p = path or ledger_path()
    if not p.is_file():
        return []
    try:
        raw = p.read_text(encoding="utf-8-sig")
        doc = json.loads(raw) if raw.strip() else []
    except (OSError, ValueError):
        return []
    if not isinstance(doc, list):
        return []
    return [dict(r) for r in doc if isinstance(r, dict)]


def load_summary(date: Optional[str] = None, *, path: Optional[Path] = None) -> Dict[str, Any]:
    """加载近 30 日判断台账摘要（只读，含回放防前视掩码）。"""
    req_d8 = _norm_d8(date)
    replay_d8 = _replay_cutoff_d8()
    in_replay = replay_d8 is not None

    if in_replay and req_d8:
        cutoff_d8 = min(req_d8, replay_d8)  # type: ignore[type-var]
    elif in_replay:
        cutoff_d8 = replay_d8
    elif req_d8:
        cutoff_d8 = req_d8
    else:
        cutoff_d8 = dt.date.today().strftime("%Y%m%d")

    cutoff_iso = _d8_to_iso(cutoff_d8)  # type: ignore[arg-type]
    cutoff_date = dt.datetime.strptime(cutoff_d8, "%Y%m%d").date()  # type: ignore[arg-type]
    win_start_d8 = (cutoff_date - dt.timedelta(days=30)).strftime("%Y%m%d")

    raw_recs = _read_raw_records(path)
    visible: List[Dict[str, Any]] = []
    for rec in raw_recs:
        raised = _norm_d8(rec.get("raised"))
        if not raised or raised > cutoff_d8:  # type: ignore[operator]
            continue
        item = dict(rec)
        ver_d8 = _norm_d8(item.get("verified"))
        if ver_d8 and ver_d8 > cutoff_d8:  # type: ignore[operator]
            # 回放/历史日期防前视：掩码未来核销结果，还原为 pending
            item["status"] = "pending"
            item["verified"] = None
            item["actual"] = None
            item["error_type"] = None
        visible.append(item)

    hit_30 = 0
    miss_30 = 0
    void_30 = 0
    err_dist: Dict[str, int] = {}
    pending: List[Dict[str, Any]] = []
    today_verified: List[Dict[str, Any]] = []

    for item in visible:
        st = str(item.get("status") or "pending")
        ver_d8 = _norm_d8(item.get("verified"))
        if st == "pending":
            pending.append({
                "id": item.get("id") or "",
                "raised": item.get("raised") or "",
                "due": item.get("due") or "",
                "claim": item.get("claim") or "",
                "test": item.get("test") or "",
            })
        elif ver_d8 and ver_d8 >= win_start_d8:
            if st == "hit":
                hit_30 += 1
            elif st == "miss":
                miss_30 += 1
                et = str(item.get("error_type") or "未标")
                err_dist[et] = err_dist.get(et, 0) + 1
            elif st == "void":
                void_30 += 1
            if ver_d8 == cutoff_d8:
                today_verified.append({
                    "id": item.get("id") or "",
                    "status": st,
                    "claim": item.get("claim") or "",
                    "actual": item.get("actual") or "",
                    "error_type": item.get("error_type") or "",
                })

    pending.sort(key=lambda x: str(x.get("due") or "99999999"))
    closed_30 = hit_30 + miss_30
    hit_rate = round(hit_30 / closed_30 * 100.0, 1) if closed_30 else None

    return {
        "ok": True,
        "asof": cutoff_iso,
        "sim_replay": in_replay,
        "window_days": 30,
        "stats_30d": {
            "closed": closed_30,
            "hit": hit_30,
            "miss": miss_30,
            "void": void_30,
            "hit_rate_pct": hit_rate,
            "error_types": err_dist,
        },
        "pending_count": len(pending),
        "pending": pending[:6],
        "today_verified": today_verified[:6],
        "has_miss": any(x["status"] == "miss" for x in today_verified),
    }
