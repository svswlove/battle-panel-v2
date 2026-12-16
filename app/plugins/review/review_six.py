# -*- coding: utf-8 -*-
"""复盘六格 · 产物读取器（只读，校验源日期一致性与回放封存）。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core import paths
from app.core.contract import get_sim_context, is_replay

DATED_RE = re.compile(r"^review_six_cells_(\d{8})\.json$")
DATED_FMT = "review_six_cells_%s.json"
LATEST_NAME = "review_six_cells_latest.json"


class ReviewSixError(Exception):
    """产物缺失 / 日期非法 / 源日期不自洽。"""


class ReviewSixSealedError(ReviewSixError):
    """回放态下请求当日（破壁揭晓前）或未来六格产物，封存禁读（423 Locked）。"""

    def __init__(self, detail: str, *, as_of_date: str = "", reveal: bool = False) -> None:
        super().__init__(detail)
        self.detail, self.as_of_date, self.reveal = detail, as_of_date, reveal


def _sim_cutoff() -> tuple[bool, str, bool]:
    if not is_replay():
        return False, "", True
    sc = get_sim_context()
    d8 = str(getattr(sc, "as_of_date", "") or "").strip()
    iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 and d8.isdigit() else ""
    return True, iso, bool(getattr(sc, "reveal", False))


def panel_dir() -> Path:
    return paths.PANEL_DIR


def _norm_date(raw: Optional[str]) -> Optional[str]:
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$", s)
    if not m:
        raise ValueError(f"日期格式不认识：{raw!r}（要 YYYY-MM-DD 或 YYYYMMDD）")
    y, mo, d = m.groups()
    try:
        datetime(int(y), int(mo), int(d))
    except ValueError as exc:
        raise ValueError(f"日期不存在：{raw!r}") from exc
    return f"{y}-{mo}-{d}"


def available_dates() -> List[str]:
    out = sorted(f"{m.group(1)[:4]}-{m.group(1)[4:6]}-{m.group(1)[6:]}"
                 for p in panel_dir().glob("review_six_cells_*.json") if (m := DATED_RE.match(p.name)))
    in_replay, as_of_iso, reveal = _sim_cutoff()
    if not in_replay:
        return out
    if not as_of_iso:
        return []
    return [d for d in out if (d <= as_of_iso if reveal else d < as_of_iso)]


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError as exc:
        raise ReviewSixError(f"产物不存在：{path.name}") from exc
    except (OSError, ValueError) as exc:
        raise ReviewSixError(f"产物读取失败：{path.name}（{exc}）") from exc
    if not isinstance(doc, dict):
        raise ReviewSixError(f"产物顶层必须是对象：{path.name}")
    return doc


def _check_sources(doc: Dict[str, Any]) -> None:
    meta = doc.get("meta") or {}
    target = _norm_date(meta.get("target_date"))
    if not target:
        raise ReviewSixError("产物缺 meta.target_date")
    sources = meta.get("sources") or {}
    if not isinstance(sources, dict) or not sources:
        raise ReviewSixError("产物缺 meta.sources（源日期台账）")
    bad = []
    for name, item in sources.items():
        if not isinstance(item, dict) or item.get("date") in (None, ""):
            continue
        raw = item["date"]
        try:
            got = _norm_date(str(raw))
        except ValueError:
            bad.append(f"{name}={raw!r}")
            continue
        if got != target:
            bad.append(f"{name}={raw}≠{target}")
    if bad:
        raise ReviewSixError("源日期与目标日不一致：" + "；".join(bad))


def load(date: Optional[str] = None) -> Dict[str, Any]:
    in_replay, as_of_iso, reveal = _sim_cutoff()
    dates = available_dates()
    if in_replay:
        if date:
            norm = _norm_date(date)
            if not as_of_iso or (not reveal and norm and norm >= as_of_iso):
                msg = ("当日复盘已封存，请推进至 15:00 并点击「破壁揭晓」解锁"
                       if (as_of_iso and norm == as_of_iso) else "未来复盘已封存，不可提前剧透")
                raise ReviewSixSealedError(msg, as_of_date=as_of_iso, reveal=reveal)
            if reveal and norm and norm > as_of_iso:
                raise ReviewSixSealedError("未来复盘已封存，不可提前剧透", as_of_date=as_of_iso, reveal=reveal)
            path = panel_dir() / (DATED_FMT % norm.replace("-", ""))
            if not path.is_file():
                raise ReviewSixError(f"没有 {norm} 的六格产物（已有：{', '.join(dates) or '无'}）")
            doc, artifact = _read_json(path), norm
        else:
            if not dates:
                msg = ("当日复盘已封存，请推进至 15:00 并点击「破壁揭晓」解锁"
                       if not reveal else f"没有 {as_of_iso or '当前回放日'} 及之前的六格产物")
                raise ReviewSixSealedError(msg, as_of_date=as_of_iso, reveal=reveal)
            pick_d = dates[-1]
            doc, artifact = _read_json(panel_dir() / (DATED_FMT % pick_d.replace("-", ""))), pick_d
    elif date:
        norm = _norm_date(date)
        path = panel_dir() / (DATED_FMT % norm.replace("-", ""))
        if not path.is_file():
            raise ReviewSixError(f"没有 {norm} 的六格产物（已有：{', '.join(dates) or '无'}）")
        doc, artifact = _read_json(path), norm
    else:
        doc, artifact = _read_json(panel_dir() / LATEST_NAME), "latest"

    _check_sources(doc)
    target = _norm_date((doc.get("meta") or {}).get("target_date"))
    if date and target != _norm_date(date):
        raise ReviewSixError(f"产物目标日 {target} ≠ 请求日 {date}")
    if in_replay and target and as_of_iso and ((not reveal and target >= as_of_iso) or (reveal and target > as_of_iso)):
        raise ReviewSixSealedError("当日复盘已封存，请推进至 15:00 并点击「破壁揭晓」解锁", as_of_date=as_of_iso, reveal=reveal)
    return {**doc, "available_dates": dates, "artifact": artifact}
