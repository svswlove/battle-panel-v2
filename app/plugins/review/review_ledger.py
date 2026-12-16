# -*- coding: utf-8 -*-
"""复盘判断台账 · 只读读取器（data/panel/hyp_ledger.json，含回放防前视掩码）。"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core import paths
from app.core.contract import get_sim_context, is_replay

_DATE_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$")


ledger_path = lambda: paths.PANEL_DIR / "hyp_ledger.json"


def _norm_d8(raw: Optional[str]) -> Optional[str]:
    if not (m := _DATE_RE.match(str(raw or "").strip())):
        return None
    y, mo, d = m.groups()
    try:
        dt.date(int(y), int(mo), int(d))
        return f"{y}{mo}{d}"
    except ValueError:
        return None


def _replay_cutoff_d8() -> Optional[str]:
    if not is_replay():
        return None
    sc = get_sim_context()
    d8 = _norm_d8(getattr(sc, "as_of_date", None))
    if not d8 or bool(getattr(sc, "reveal", False)):
        return d8
    return (dt.datetime.strptime(d8, "%Y%m%d").date() - dt.timedelta(days=1)).strftime("%Y%m%d")


def _read_raw_records(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    p = path or ledger_path()
    try:
        raw = p.read_text(encoding="utf-8-sig") if p.is_file() else ""
        doc = json.loads(raw) if raw.strip() else []
    except (OSError, ValueError):
        return []
    return [dict(r) for r in doc if isinstance(r, dict)] if isinstance(doc, list) else []


def load_summary(date: Optional[str] = None, *, path: Optional[Path] = None) -> Dict[str, Any]:
    req_d8, replay_d8 = _norm_d8(date), _replay_cutoff_d8()
    in_replay = replay_d8 is not None
    cutoff_d8 = min(req_d8, replay_d8) if (in_replay and req_d8) else (replay_d8 or req_d8 or dt.date.today().strftime("%Y%m%d"))
    win_start_d8 = (dt.datetime.strptime(cutoff_d8, "%Y%m%d").date() - dt.timedelta(days=30)).strftime("%Y%m%d")
    hit_30 = miss_30 = void_30 = 0
    err_dist: Dict[str, int] = {}
    pending, today_verified = [], []
    for rec in _read_raw_records(path):
        raised = _norm_d8(rec.get("raised"))
        if not raised or raised > cutoff_d8:
            continue
        ver_d8 = _norm_d8(rec.get("verified"))
        st = "pending" if (ver_d8 and ver_d8 > cutoff_d8) else str(rec.get("status") or "pending")
        if st == "pending":
            pending.append({k: rec.get(k) or "" for k in ("id", "raised", "due", "claim", "test")})
        elif ver_d8 and ver_d8 >= win_start_d8:
            if st == "hit":
                hit_30 += 1
            elif st == "miss":
                miss_30 += 1
                et = str(rec.get("error_type") or "未标")
                err_dist[et] = err_dist.get(et, 0) + 1
            elif st == "void":
                void_30 += 1
            if ver_d8 == cutoff_d8:
                today_verified.append({k: rec.get(k) or "" for k in ("id", "claim", "actual", "error_type")} | {"status": st})
    pending.sort(key=lambda x: str(x.get("due") or "99999999"))
    closed_30 = hit_30 + miss_30
    return {
        "ok": True, "asof": f"{cutoff_d8[:4]}-{cutoff_d8[4:6]}-{cutoff_d8[6:8]}", "sim_replay": in_replay, "window_days": 30,
        "stats_30d": {"closed": closed_30, "hit": hit_30, "miss": miss_30, "void": void_30,
                      "hit_rate_pct": round(hit_30 / closed_30 * 100.0, 1) if closed_30 else None, "error_types": err_dist},
        "pending_count": len(pending), "pending": pending[:6], "today_verified": today_verified[:6],
        "has_miss": any(x["status"] == "miss" for x in today_verified),
    }
