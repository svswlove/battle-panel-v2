# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 · 契约校验与写盘安全护栏。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1.0.0"
DOCUMENT_TYPE = "amv_mainline_v3"
OUTPUT_FILENAME_V3 = "amv_mainline_v3_latest.json"
V2_FILENAME = "amv_mainline_latest.json"
PROTECTED_FILENAMES = frozenset({V2_FILENAME, OUTPUT_FILENAME_V3})

REPO_DIR = Path(__file__).resolve().parents[2]
PROD_WS_DIR = REPO_DIR.parents[1]
PROD_PANEL_DIR = (PROD_WS_DIR / "data" / "panel").resolve()

LIFECYCLE_META: Dict[str, str] = {
    "EMERGING": "起势萌芽", "MAIN_UP": "主升发酵", "BENIGN_PULLBACK": "良性回调",
    "CROWDED_WARN": "高位拥挤预警", "TRUE_BROKEN": "精准避坑C", "NON": "非主线", "PASSIVE_FADED_D": "被动退潮D",
}
LIFECYCLE_STAGES = ("EMERGING", "MAIN_UP", "BENIGN_PULLBACK", "CROWDED_WARN", "TRUE_BROKEN")
GRADES = ("S", "A", "B", "C", "D")
BADGE_KEYS = ("accel", "pullback", "watch", "broken")

_REQ_TOP = ("meta", "macro_themes", "sectors", "by_code", "sector_roles", "stock_summary", "concept_clusters", "concept_to_cluster")
_REQ_META = (
    "schema_version", "document_type", "v3_engine_version", "generated_at", "asof", "amv_regime",
    "mkt_state3", "counts", "by_level_counts", "lifecycle_counts", "macro_theme_count",
    "parasite_blocked_concepts", "caliber", "concept_cluster_stats",
)
_REQ_THEME = (
    "theme_id", "rank", "theme_name", "theme_grade", "theme_score", "theme_pct", "lifecycle_stage",
    "lifecycle_cn", "crowd_score", "crowd_warn", "echelon_health", "echelon_label", "ex_topK_breadth",
    "top3_ex_ret_5d", "n_sectors", "l2_sectors", "l3_sectors", "core_concepts",
    "folded_parasite_concepts", "u40_leaders", "micro_cap_leaders", "core_mids",
)
_REQ_SECTOR = (
    "code", "name", "level", "grade", "state", "label", "badge_key", "reason", "mainline_score",
    "pct", "ex_ret_5d", "dd_20h", "zt_cnt_5d", "days_in_pool", "cooldown_left", "lifecycle_stage",
    "lifecycle_cn", "crowd_score", "crowd_warn", "ex_topK_breadth", "echelon_health",
    "echelon_label", "leaders", "core_mids",
)


def _is_under(path: Path, parent: Path) -> bool:
    rp, par = path.resolve(), parent.resolve()
    return rp == par or par in rp.parents


def resolve_out_path(out_arg: Optional[str], default_dir: Path) -> Path:
    if out_arg:
        raw = Path(out_arg).expanduser()
        raw = raw.resolve() if raw.is_absolute() else (Path.cwd() / raw).resolve()
        return raw if raw.suffix.lower() == ".json" else (raw / OUTPUT_FILENAME_V3)
    return default_dir.expanduser().resolve() / OUTPUT_FILENAME_V3


def guard_out_path(target_file: Path) -> Path:
    """安全护栏：禁止覆写生产 data/panel/amv_mainline*.json 与仓库源码树。"""
    rp = target_file.expanduser().resolve()
    if rp.parent == rp:
        raise ValueError(f"拒绝写入根目录：{rp}")
    if rp.name == V2_FILENAME:
        raise ValueError(f"安全护栏拦截：禁止覆写 v2 主线快照文件 {V2_FILENAME}（目标：{rp}）")
    if _is_under(rp, REPO_DIR):
        raise ValueError(f"安全护栏拦截：禁止写入开源仓库目录树内：{rp}")
    if _is_under(rp, PROD_PANEL_DIR):
        raise ValueError(f"安全护栏拦截：禁止覆写生产 data/panel 目录：{rp}")
    env_data = os.environ.get("PANEL_V2_DATA_DIR")
    if env_data:
        env_panel = (Path(env_data).expanduser().resolve() / "panel").resolve()
        if env_panel == PROD_PANEL_DIR and _is_under(rp, env_panel):
            raise ValueError(f"安全护栏拦截：禁止覆写生产 PANEL_V2_DATA_DIR/panel：{rp}")
    if rp.parent.name == "panel" and rp.parent.parent == PROD_WS_DIR / "data":
        raise ValueError(f"安全护栏拦截：禁止覆写生产 data/panel：{rp}")
    return rp


def resolve_and_guard_out_path(out_arg: Optional[str], default_dir: Path) -> Path:
    return guard_out_path(resolve_out_path(out_arg, default_dir))


def write_json_atomic(path: Path, doc: Dict[str, Any], indent: int = 2) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def validate_v3_payload(doc: Any) -> List[str]:
    """校验 v3 JSON 产物是否满足 sector/mainline.py 与 mainline_v3.js 契约。"""
    if not isinstance(doc, dict):
        return ["顶层必须是 dict"]
    errs = [f"缺少顶层字段：{k}" for k in _REQ_TOP if k not in doc]
    if errs:
        return errs

    meta = doc.get("meta")
    if not isinstance(meta, dict):
        errs.append("meta 必须是 dict")
    else:
        errs.extend(f"meta 缺少字段：{k}" for k in _REQ_META if k not in meta)
        if meta.get("document_type") != DOCUMENT_TYPE:
            errs.append(f"meta.document_type 应为 {DOCUMENT_TYPE!r}，实得 {meta.get('document_type')!r}")
        reg = meta.get("amv_regime")
        if not isinstance(reg, dict) or not reg.get("state") or not reg.get("asof"):
            errs.append("meta.amv_regime 必须包含非空 state 与 asof")
        if meta.get("mkt_state3") not in ("多", "转换", "空"):
            errs.append(f"meta.mkt_state3 非法：{meta.get('mkt_state3')!r}")

    for name, req_keys in (("macro_themes", _REQ_THEME), ("sectors", _REQ_SECTOR)):
        arr = doc.get(name)
        if not isinstance(arr, list):
            errs.append(f"{name} 必须是 list")
        else:
            for idx, item in enumerate(arr):
                if not isinstance(item, dict):
                    errs.append(f"{name}[{idx}] 必须是 dict")
                else:
                    errs.extend(f"{name}[{idx}] 缺少字段：{k}" for k in req_keys if k not in item)

    by_code = doc.get("by_code")
    if not isinstance(by_code, dict):
        errs.append("by_code 必须是 dict")
    elif isinstance(doc.get("sectors"), list):
        for sec in doc["sectors"]:
            if isinstance(sec, dict) and sec.get("code") and sec.get("grade") in ("S", "A", "B", "C") and sec["code"] not in by_code:
                errs.append(f"by_code 缺少活跃/避坑板块：{sec['code']}")

    for k in ("sector_roles", "stock_summary", "concept_to_cluster"):
        if not isinstance(doc.get(k), dict):
            errs.append(f"{k} 必须是 dict")
    clusters, c2c = doc.get("concept_clusters"), doc.get("concept_to_cluster")
    if not isinstance(clusters, list):
        errs.append("concept_clusters 必须是 list")
    elif isinstance(c2c, dict):
        cl_ids = {str(cl.get("cluster_id") or "") for cl in clusters if isinstance(cl, dict)}
        errs.extend(f"concept_to_cluster[{code}] 指向不存在的簇：{cid}" for code, cid in c2c.items() if str(cid) not in cl_ids)
    return errs
