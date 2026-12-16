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

DATED_RE, DATED_FMT, LATEST_NAME = re.compile(r"^review_six_cells_(\d{8})\.json$"), "review_six_cells_%s.json", "review_six_cells_latest.json"
_SEALED_TODAY = "当日复盘已封存，请推进至 15:00 并点击「破壁揭晓」解锁"
_SEALED_FUTURE = "未来复盘已封存，不可提前剧透"


class ReviewSixError(Exception):
    """产物缺失 / 日期非法 / 源日期不自洽。"""


class ReviewSixSealedError(ReviewSixError):
    def __init__(self, detail: str, *, as_of_date: str = "", reveal: bool = False) -> None:
        super().__init__(detail)
        self.detail, self.as_of_date, self.reveal = detail, as_of_date, reveal


def _sim_cutoff() -> tuple[bool, str, bool]:
    if not is_replay():
        return False, "", True
    sc = get_sim_context()
    d8 = str(getattr(sc, "as_of_date", "") or "").strip()
    return True, (f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 and d8.isdigit() else ""), bool(getattr(sc, "reveal", False))


panel_dir = lambda: paths.PANEL_DIR


def _norm_date(raw: Optional[str]) -> Optional[str]:
    if not (s := str(raw or "").strip()):
        return None
    if not (m := re.match(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$", s)):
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
    return out if not in_replay else ([d for d in out if (d <= as_of_iso if reveal else d < as_of_iso)] if as_of_iso else [])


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
    if not (target := _norm_date(meta.get("target_date"))):
        raise ReviewSixError("产物缺 meta.target_date")
    sources = meta.get("sources") or {}
    if not isinstance(sources, dict) or not sources:
        raise ReviewSixError("产物缺 meta.sources（源日期台账）")
    bad = []
    for name, item in sources.items():
        if isinstance(item, dict) and item.get("date") not in (None, ""):
            raw = item["date"]
            try:
                if _norm_date(str(raw)) != target:
                    bad.append(f"{name}={raw}≠{target}")
            except ValueError:
                bad.append(f"{name}={raw!r}")
    if bad:
        raise ReviewSixError("源日期与目标日不一致：" + "；".join(bad))


def load(date: Optional[str] = None) -> Dict[str, Any]:
    in_replay, as_of_iso, reveal = _sim_cutoff()
    dates = available_dates()
    if date:
        norm = _norm_date(date)
        if in_replay and (not as_of_iso or (not reveal and norm >= as_of_iso) or (reveal and norm > as_of_iso)):
            raise ReviewSixSealedError(_SEALED_TODAY if (as_of_iso and not reveal and norm == as_of_iso) else _SEALED_FUTURE,
                                       as_of_date=as_of_iso, reveal=reveal)
        path = panel_dir() / (DATED_FMT % norm.replace("-", ""))
        if not path.is_file():
            raise ReviewSixError(f"没有 {norm} 的六格产物（已有：{', '.join(dates) or '无'}）")
        doc, artifact = _read_json(path), norm
    elif in_replay:
        if not dates:
            raise ReviewSixSealedError(_SEALED_TODAY if not reveal else f"没有 {as_of_iso or '当前回放日'} 及之前的六格产物",
                                       as_of_date=as_of_iso, reveal=reveal)
        doc, artifact = _read_json(panel_dir() / (DATED_FMT % dates[-1].replace("-", ""))), dates[-1]
    else:
        doc, artifact = _read_json(panel_dir() / LATEST_NAME), "latest"

    _check_sources(doc)
    target = _norm_date((doc.get("meta") or {}).get("target_date"))
    if date and target != _norm_date(date):
        raise ReviewSixError(f"产物目标日 {target} ≠ 请求日 {date}")
    if in_replay and target and as_of_iso and ((not reveal and target >= as_of_iso) or (reveal and target > as_of_iso)):
        raise ReviewSixSealedError(_SEALED_TODAY, as_of_date=as_of_iso, reveal=reveal)
    return {**doc, "available_dates": dates, "artifact": artifact}
