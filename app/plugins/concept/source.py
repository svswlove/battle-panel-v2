# -*- coding: utf-8 -*-
"""concept/source.py · 概念催化追踪按需数据源（纯函数，零 sqlite / 零 common 依赖）。"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Callable, Mapping

from app.shared.plugin_kit import load_sibling_module as _load_sibling_module

_THIS = Path(__file__).resolve()
_PANEL_V2_DIR = _THIS.parents[3] if len(_THIS.parents) >= 4 else _THIS.parent
_WS = _PANEL_V2_DIR.parents[1] if len(_PANEL_V2_DIR.parents) >= 2 else _PANEL_V2_DIR.parent
CONCEPT_DIR: Path = _WS / "夏天-activity" / "概念追踪"
MASTER_NAME, DETAIL_NAME, SCAN_TTL_S = "概念与催化总表.md", "概况.md", 30.0
_lock, _cache = threading.Lock(), {"at": 0.0, "sig": None, "data": None}
NameResolver = Callable[[str], str | None]

_mp = _load_sibling_module(__file__, __package__ or "", "concept", "md_parse")
for _sym in (
    "_COOL_KEYS _HOT_HEAD_KEYS _HOT_KEYS _WARM_KEYS _TAIL_DOWN_KEYS _THS_CODE_RE _NUM_RE _SLUG_SECTOR_MAP "
    "_clean _stage_short _heat _split_targets _resolve_code _targets_detail _name_slug _safe_slug _sections "
    "_table _table_dicts _field _pick_section _extract_updated _watch_kind _watch_sectors _watch_deltas "
    "_chain_segments _chain_detail _sector_resolve _active_sectors _build_sector_map"
).split():
    globals()[_sym] = getattr(_mp, _sym)

def reset_cache() -> None:
    with _lock:
        _cache.update({"at": 0.0, "sig": None, "data": None})

def _resolve_dir(concept_dir: str | Path | None) -> Path:
    return Path(CONCEPT_DIR if concept_dir is None else concept_dir)

def _read(path) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None

def _parse_active(sec, name_to_code: NameResolver | None = None) -> list[dict]:
    out = []
    for d in _table_dicts(sec["lines"]) if sec else []:
        if not (raw_name := _field(d, "概念")):
            continue
        name, slug = _name_slug(raw_name)
        stage, targets_cell = _field(d, "当前阶段"), _field(d, "核心标的", "标的")
        out.append({
            "name": name, "slug": slug, "stage": _clean(stage), "stage_short": _stage_short(stage),
            "heat": _heat(stage), "logic": _clean(_field(d, "逻辑")), "duration": _clean(_field(d, "持续性")),
            "updated": _clean(_field(d, "最近更新", "更新")), "next_node": _clean(_field(d, "验证节点", "下一个验证")),
            "targets": _split_targets(targets_cell), "targets_detail": _targets_detail(targets_cell, name_to_code),
        })
    return out

def _parse_watch(sec) -> list[dict]:
    out = []
    for d in _table_dicts(sec["lines"]) if sec else []:
        if not (name := _clean(_field(d, "方向", "概念"))):
            continue
        sectors, amv = _clean(_field(d, "参照板块", "板块")), _clean(_field(d, "多空", "AMV"))
        out.append({
            "name": name, "sectors": sectors, "codes": _THS_CODE_RE.findall(sectors),
            "amv": amv, "kind": _watch_kind(amv), "sectors_list": _watch_sectors(sectors),
            "deltas": _watch_deltas(amv), "question": _clean(_field(d, "待验证", "问题")),
        })
    return out

def _parse_chain(sec, name_to_code: NameResolver | None = None) -> list[dict]:
    out = []
    for d in _table_dicts(sec["lines"]) if sec else []:
        if not (name := _clean(_field(d, "概念"))):
            continue
        up, mid, down = _clean(_field(d, "上游")), _clean(_field(d, "本环节", "中游")), _clean(_field(d, "下游"))
        out.append({"name": name, "up": up, "mid": mid, "down": down, "up_detail": _chain_detail(up, name_to_code), "mid_detail": _chain_detail(mid, name_to_code), "down_detail": _chain_detail(down, name_to_code)})
    return out

def _parse_archived(sec) -> list[dict]:
    return [{"name": ns[0], "slug": ns[1], "note": _clean(_field(d, "说明", "备注"))} for d in (_table_dicts(sec["lines"]) if sec else []) if (raw := _field(d, "概念", "名称")) and (ns := _name_slug(raw))]

def _master_sig(path) -> tuple | None:
    try:
        st = os.stat(path)
        return int(st.st_mtime_ns), int(st.st_size)
    except OSError:
        return None

def load_index(concept_dir: str | Path | None = None, sector_names: Mapping[str, str] | None = None, name_to_code: NameResolver | None = None) -> dict:
    """解析概念与催化总表，按 (目录, mtime_ns, size) + 30s TTL 缓存。"""
    root = _resolve_dir(concept_dir)
    path = root / MASTER_NAME
    if (md := _read(path)) is None:
        return {"ok": False, "error": f"{MASTER_NAME} 缺失（{root}）"}
    sig, now = (str(root), _master_sig(path)), time.monotonic()
    with _lock:
        if _cache["data"] is not None and _cache["sig"] == sig and now - float(_cache["at"] or 0.0) < SCAN_TTL_S:
            return _cache["data"]  # type: ignore[return-value]
    try:
        secs = _sections(md)
        active = _parse_active(_pick_section(secs, "活跃概念"), name_to_code)
        watch = _parse_watch(_pick_section(secs, "观察池"))
        secnames, sector_unresolved = dict(sector_names or {}), []
        for a in active:
            a["sectors_list"] = _active_sectors(a["name"], secnames, slug=a.get("slug")) if secnames else []
            if not a["sectors_list"]:
                sector_unresolved.append(a["name"])
        chain = _parse_chain(_pick_section(secs, "产业链链位映射", "链位映射"), name_to_code)
        archived = _parse_archived(_pick_section(secs, "已归档"))
        data = {
            "ok": True, "updated": _extract_updated(md), "active": active, "watch": watch, "chain": chain, "archived": archived,
            "counts": {"active": len(active), "watch": len(watch), "chain": len(chain), "archived": len(archived), **{h: sum(1 for c in active if c["heat"] == h) for h in ("hot", "warm", "cool")}},
            "sector_map": _build_sector_map(active, watch),
            "unresolved_targets": sorted({t["name"] for a in active for t in (a.get("targets_detail") or []) if not t.get("code")}),
            "sector_unresolved": sector_unresolved,
        }
    except Exception as e:  # noqa: BLE001
        with _lock:
            prev = _cache["data"]
        return dict(prev, degraded=True, error=str(e)) if prev is not None else {"ok": False, "error": f"总表解析失败：{e}"}  # type: ignore[arg-type]
    with _lock:
        _cache.update({"at": now, "sig": sig, "data": data})
    return data

def load_detail(slug, concept_dir: str | Path | None = None) -> dict:
    if not (s := _safe_slug(slug)):
        return {"ok": False, "error": "非法概念标识"}
    root = os.path.realpath(str(_resolve_dir(concept_dir)))
    path = os.path.realpath(os.path.join(root, s, DETAIL_NAME))
    if not path.startswith(root + os.sep):
        return {"ok": False, "error": "路径越界"}
    return {"ok": True, "slug": s, "md": md} if (md := _read(path)) is not None else {"ok": False, "error": f"{s}/{DETAIL_NAME} 缺失"}
