# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 · 契约校验与写盘安全护栏。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from .. import _common as _C
except ImportError:
    import _common as _C

SCHEMA_VERSION, DOCUMENT_TYPE = "1.0.0", "amv_mainline_v3"
OUTPUT_FILENAME_V3, V2_FILENAME = "amv_mainline_v3_latest.json", "amv_mainline_latest.json"
PROTECTED_FILENAMES = frozenset({V2_FILENAME, OUTPUT_FILENAME_V3})
REPO_DIR = _C.ROOT
PROD_WS_DIR = REPO_DIR.parents[1]
PROD_PANEL_DIR = (PROD_WS_DIR / "data" / "panel").resolve()
LIFECYCLE_META: Dict[str, str] = {
    "EMERGING": "起势萌芽", "MAIN_UP": "主升发酵", "BENIGN_PULLBACK": "良性回调",
    "CROWDED_WARN": "高位拥挤预警", "TRUE_BROKEN": "精准避坑C", "NON": "非主线", "PASSIVE_FADED_D": "被动退潮D",
}
LIFECYCLE_STAGES = ("EMERGING", "MAIN_UP", "BENIGN_PULLBACK", "CROWDED_WARN", "TRUE_BROKEN")
GRADES, BADGE_KEYS = ("S", "A", "B", "C", "D"), ("accel", "pullback", "watch", "broken")

_REQ_TOP = "meta macro_themes sectors by_code sector_roles stock_summary concept_clusters concept_to_cluster".split()
_REQ_META = "schema_version document_type v3_engine_version generated_at asof amv_regime mkt_state3 counts by_level_counts lifecycle_counts macro_theme_count parasite_blocked_concepts caliber concept_cluster_stats".split()
_REQ_THEME = "theme_id rank theme_name theme_grade theme_score theme_pct lifecycle_stage lifecycle_cn crowd_score crowd_warn echelon_health echelon_label ex_topK_breadth top3_ex_ret_5d n_sectors l2_sectors l3_sectors core_concepts folded_parasite_concepts u40_leaders micro_cap_leaders core_mids".split()
_REQ_SECTOR = "code name level grade state label badge_key reason mainline_score pct ex_ret_5d dd_20h zt_cnt_5d days_in_pool cooldown_left lifecycle_stage lifecycle_cn crowd_score crowd_warn ex_topK_breadth echelon_health echelon_label leaders core_mids".split()


def _is_under(path: Path, parent: Path) -> bool:
    rp, par = path.resolve(), parent.resolve()
    return rp == par or par in rp.parents

def resolve_out_path(out_arg: Optional[str], default_dir: Path) -> Path:
    if not out_arg:
        return default_dir.expanduser().resolve() / OUTPUT_FILENAME_V3
    raw = Path(out_arg).expanduser()
    raw = raw.resolve() if raw.is_absolute() else (Path.cwd() / raw).resolve()
    return raw if raw.suffix.lower() == ".json" else (raw / OUTPUT_FILENAME_V3)

def guard_out_path(target_file: Path) -> Path:
    """安全护栏：禁止覆写生产 data/panel/amv_mainline*.json 与仓库源码树。"""
    rp = target_file.expanduser().resolve()
    env_data = os.environ.get("PANEL_V2_DATA_DIR")
    env_panel = (Path(env_data).expanduser().resolve() / "panel").resolve() if env_data else None
    for cond, msg in (
        (rp.parent == rp, f"拒绝写入根目录：{rp}"),
        (rp.name == V2_FILENAME, f"安全护栏拦截：禁止覆写 v2 主线快照文件 {V2_FILENAME}（目标：{rp}）"),
        (_is_under(rp, REPO_DIR), f"安全护栏拦截：禁止写入开源仓库目录树内：{rp}"),
        (_is_under(rp, PROD_PANEL_DIR) or (env_panel == PROD_PANEL_DIR and _is_under(rp, env_panel)), f"安全护栏拦截：禁止覆写生产 data/panel 目录：{rp}"),
    ):
        if cond:
            raise ValueError(msg)
    return rp

def resolve_and_guard_out_path(out_arg: Optional[str], default_dir: Path) -> Path:
    return guard_out_path(resolve_out_path(out_arg, default_dir))

def write_json_atomic(path: Path, doc: Dict[str, Any], indent: int = 2) -> Path:
    return _C.write_json_atomic(path, doc, indent=indent)

def validate_v3_payload(doc: Any) -> List[str]:
    """校验 v3 JSON 产物是否满足 sector/mainline.py 与 mainline_v3.js 契约。"""
    if not isinstance(doc, dict):
        return ["顶层必须是 dict"]
    if errs := [f"缺少顶层字段：{k}" for k in _REQ_TOP if k not in doc]:
        return errs
    meta = doc.get("meta")
    if not isinstance(meta, dict):
        errs.append("meta 必须是 dict")
    else:
        errs.extend(f"meta 缺少字段：{k}" for k in _REQ_META if k not in meta)
        reg = meta.get("amv_regime")
        for cond, msg in (
            (meta.get("document_type") != DOCUMENT_TYPE, f"meta.document_type 应为 {DOCUMENT_TYPE!r}，实得 {meta.get('document_type')!r}"),
            (not isinstance(reg, dict) or not reg.get("state") or not reg.get("asof"), "meta.amv_regime 必须包含非空 state 与 asof"),
            (meta.get("mkt_state3") not in ("多", "转换", "空"), f"meta.mkt_state3 非法：{meta.get('mkt_state3')!r}"),
        ):
            if cond:
                errs.append(msg)
    for name, req in (("macro_themes", _REQ_THEME), ("sectors", _REQ_SECTOR)):
        if not isinstance(arr := doc.get(name), list):
            errs.append(f"{name} 必须是 list")
        else:
            for i, it in enumerate(arr):
                errs.extend([f"{name}[{i}] 必须是 dict"] if not isinstance(it, dict) else (f"{name}[{i}] 缺少字段：{k}" for k in req if k not in it))
    errs.extend(f"{k} 必须是 dict" for k in ("by_code", "sector_roles", "stock_summary", "concept_to_cluster") if not isinstance(doc.get(k), dict))
    if isinstance(by_code := doc.get("by_code"), dict) and isinstance(sectors := doc.get("sectors"), list):
        errs.extend(f"by_code 缺少活跃/避坑板块：{s['code']}" for s in sectors if isinstance(s, dict) and s.get("code") and s.get("grade") in ("S", "A", "B", "C") and s["code"] not in by_code)
    if not isinstance(clusters := doc.get("concept_clusters"), list):
        errs.append("concept_clusters 必须是 list")
    elif isinstance(c2c := doc.get("concept_to_cluster"), dict):
        cl_ids = {str(cl.get("cluster_id") or "") for cl in clusters if isinstance(cl, dict)}
        errs.extend(f"concept_to_cluster[{c}] 指向不存在的簇：{cid}" for c, cid in c2c.items() if str(cid) not in cl_ids)
    return errs
