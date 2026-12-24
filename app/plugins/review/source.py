# -*- coding: utf-8 -*-
"""review/source.py · 复盘 MD 按需发现 / 指纹 / 缓存 / 降级（纯函数，不依赖 FastAPI）。"""
from __future__ import annotations

import os
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime

from app.core.contract import get_sim_context, is_replay

REVIEW_DIR: str | None = None
MAINLINE_DIR: str | None = None
CHARTS_DIRNAME = "charts"
FNAME_RE = re.compile(r"^日复盘 (\d{4})-(\d{2})-(\d{2})\.md$")
SCAN_TTL_S, CACHE_MAX, MAINLINE_TTL_S, RENDERER_VERSION = 30.0, 4, 30.0, "rv3"


@dataclass(frozen=True)
class ReviewPick:
    path: str
    date: str
    mtime_ns: int
    size: int


_scan_lock, _mainline_lock, _cache_lock = threading.Lock(), threading.Lock(), threading.Lock()
_scan_cache: dict = {"at": 0.0, "picks": None, "sig": None}
_mainline_cache: dict = {"at": 0.0, "ver": None}
_cache: "OrderedDict[tuple, dict]" = OrderedDict()
_last_good: dict = {}


_now = time.monotonic


def _iter_files_stat(directory: str):
    try:
        with os.scandir(directory) as it:
            for e in it:
                if e.is_file():
                    try:
                        yield e, e.stat()
                    except OSError:
                        pass
    except OSError:
        return


def _parse_date(name: str):
    if not (m := FNAME_RE.match(name)):
        return None
    iso = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    try:
        datetime.strptime(iso, "%Y-%m-%d")
        return iso
    except ValueError:
        return None


_resolve_dir = lambda review_dir=None: "" if (raw := REVIEW_DIR if review_dir is None else review_dir) is None else os.fspath(raw)


def _sim_cutoff_iso() -> tuple[str | None, bool]:
    if not is_replay():
        return None, False
    sc = get_sim_context()
    d8 = str(getattr(sc, "as_of_date", "") or "").strip()
    return (f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}", not bool(getattr(sc, "reveal", False))) if (len(d8) == 8 and d8.isdigit()) else ("", True)


def _filter_picks_by_cutoff(picks: list[ReviewPick], max_date: str | None = None, strict_before: bool = False) -> list[ReviewPick]:
    if max_date is None:
        max_date, strict_before = _sim_cutoff_iso()
    return picks if max_date is None else ([] if not max_date else [p for p in picks if (p.date < max_date if strict_before else p.date <= max_date)])


def scan_candidates(force: bool = False, review_dir=None, *, max_date: str | None = None, strict_before: bool = False):
    """扫描复盘目录下全部合法复盘 MD（节流 30s、目录变化立即重扫）。"""
    directory, now = _resolve_dir(review_dir), _now()
    with _scan_lock:
        if not force and _scan_cache["picks"] is not None and _scan_cache["sig"] == directory and now - _scan_cache["at"] < SCAN_TTL_S:
            return _filter_picks_by_cutoff(list(_scan_cache["picks"]), max_date, strict_before)
        picks = [ReviewPick(path=e.path, date=d, mtime_ns=st.st_mtime_ns, size=st.st_size)
                 for e, st in _iter_files_stat(directory) if (d := _parse_date(e.name)) is not None]
        _scan_cache.update(at=now, picks=picks, sig=directory)
        return _filter_picks_by_cutoff(list(picks), max_date, strict_before)


def pick_latest(date: str | None = None, review_dir=None, *, max_date: str | None = None, strict_before: bool = False):
    """选最新复盘：未指定 date 取最新交易日；指定则精确定位该日。"""
    picks = scan_candidates(review_dir=review_dir, max_date=max_date, strict_before=strict_before)
    if date:
        same = [p for p in picks if p.date == date]
        return max(same, key=lambda p: p.mtime_ns) if same else None
    return max(picks, key=lambda p: (p.date, p.mtime_ns)) if picks else None


def list_dates(review_dir=None, *, force: bool = False, max_date: str | None = None, strict_before: bool = False) -> list[str]:
    """返回可用复盘交易日降序去重列表（遵守回放防剧透水线）。"""
    picks = scan_candidates(force=force, review_dir=review_dir, max_date=max_date, strict_before=strict_before)
    return sorted({p.date for p in picks}, reverse=True)


def mainline_version():
    if not MAINLINE_DIR:
        return (0, 0)
    now = _now()
    with _mainline_lock:
        if _mainline_cache["ver"] is not None and now - _mainline_cache["at"] < MAINLINE_TTL_S:
            return _mainline_cache["ver"]
        stats = [st.st_mtime_ns for e, st in _iter_files_stat(MAINLINE_DIR)
                 if e.name.startswith("mainline_history_") and e.name.endswith(".json")]
        ver = (max(stats, default=0), len(stats))
        _mainline_cache.update(at=now, ver=ver)
        return ver


def charts_version(md_path: str | None) -> tuple:
    if not md_path:
        return ()
    charts_dir = os.path.join(os.path.dirname(os.path.abspath(os.fspath(md_path))), CHARTS_DIRNAME)
    return tuple(sorted((e.name, st.st_mtime_ns, st.st_size)
                        for e, st in _iter_files_stat(charts_dir) if e.name.lower().endswith(".svg")))


def _stat_pair(p) -> tuple:
    path = os.path.abspath(os.fspath(p))
    try:
        st = os.stat(path)
        return (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return (path, -1, -1)


def asset_files_version(paths) -> tuple:
    return tuple(_stat_pair(p) for p in (paths or ()))


def cache_key(pick: ReviewPick, theme: str, asset_paths=()) -> tuple:
    return (pick.path, pick.mtime_ns, pick.size, mainline_version(), charts_version(pick.path), asset_files_version(asset_paths), theme or "", RENDERER_VERSION)


def render_cached(pick: ReviewPick, theme: str, renderer, asset_paths=()):
    key = cache_key(pick, theme, asset_paths)
    with _cache_lock:
        if (hit := _cache.get(key)) is not None:
            _cache.move_to_end(key)
            return {**hit, "cache": "hit"}
    try:
        result = renderer(pick)
        out = {**(result if isinstance(result, dict) else {"html": result}), "degraded": False, "error": None}
        with _cache_lock:
            _cache[key] = dict(out)
            _cache.move_to_end(key)
            while len(_cache) > CACHE_MAX:
                _cache.popitem(last=False)
            _last_good[pick.path] = dict(out)
        return {**out, "cache": "miss"}
    except (Exception, SystemExit) as e:  # noqa: BLE001
        with _cache_lock:
            good = _last_good.get(pick.path)
        if good is not None:
            return {**good, "cache": "miss", "degraded": True, "error": f"渲染失败，已回退上一份成功内容：{e}"}
        return {"html": None, "title": None, "charts": None, "cache": "miss", "degraded": True, "error": f"渲染失败且无历史成功内容：{e}"}


def reset_scan() -> None:
    with _scan_lock:
        _scan_cache.update(at=0.0, picks=None, sig=None)


invalidate_scan = reset_scan


def reset_mainline() -> None:
    with _mainline_lock:
        _mainline_cache.update(at=0.0, ver=None)


def reset_caches() -> None:
    reset_scan()
    reset_mainline()
    with _cache_lock:
        _cache.clear()
        _last_good.clear()
