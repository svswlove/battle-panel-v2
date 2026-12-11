# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 · 契约校验与写盘安全护栏。

职责
    1. 定义 v3 产物顶层与子结构的唯一契约常量（生命周期、评级、角标、文件名）；
    2. 在落盘前做结构自检（`validate_v3_payload`），确保产出的 JSON 能被
       `app/plugins/sector/mainline.py` 与 `frontend/mainline_v3.js` 完整消费；
    3. 提供不可绕过的写盘护栏（`resolve_and_guard_out_path`），默认禁止覆写生产
       `data/panel/amv_mainline_latest.json`、`data/panel/amv_mainline_v3_latest.json`
       以及开源仓库 `projects/panel-v2/` 目录树。

上下游
    上游：demo.py（演示数据）、degraded.py（开源降级计算）。
    下游：mainline_engine.py（落盘与控制台汇总）、test_mainline_engine.py。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = "1.0.0"
DOCUMENT_TYPE = "amv_mainline_v3"
OUTPUT_FILENAME_V3 = "amv_mainline_v3_latest.json"
V2_FILENAME = "amv_mainline_latest.json"
PROTECTED_FILENAMES = frozenset({V2_FILENAME, OUTPUT_FILENAME_V3})

REPO_DIR = Path(__file__).resolve().parents[2]      # projects/panel-v2
PROD_WS_DIR = REPO_DIR.parents[1]                   # 工作区根
PROD_PANEL_DIR = (PROD_WS_DIR / "data" / "panel").resolve()

LIFECYCLE_META: Dict[str, str] = {
    "EMERGING": "起势萌芽",
    "MAIN_UP": "主升发酵",
    "BENIGN_PULLBACK": "良性回调",
    "CROWDED_WARN": "高位拥挤预警",
    "TRUE_BROKEN": "精准避坑C",
    "NON": "非主线",
    "PASSIVE_FADED_D": "被动退潮D",
}
LIFECYCLE_STAGES = ("EMERGING", "MAIN_UP", "BENIGN_PULLBACK", "CROWDED_WARN", "TRUE_BROKEN")
GRADES = ("S", "A", "B", "C", "D")
BADGE_KEYS = ("accel", "pullback", "watch", "broken")


def _is_under(path: Path, parent: Path) -> bool:
    rp = path.resolve()
    par = parent.resolve()
    return rp == par or par in rp.parents


def resolve_out_path(out_arg: Optional[str], default_dir: Path) -> Path:
    """解析目标输出路径：`.json` 结尾视为文件路径，否则视为目录并拼 `amv_mainline_v3_latest.json`。"""
    if out_arg:
        raw = Path(out_arg).expanduser()
        if not raw.is_absolute():
            raw = (Path.cwd() / raw).resolve()
        else:
            raw = raw.resolve()
        if raw.suffix.lower() == ".json":
            return raw
        return raw / OUTPUT_FILENAME_V3
    return default_dir.expanduser().resolve() / OUTPUT_FILENAME_V3


def guard_out_path(target_file: Path) -> Path:
    """安全护栏：禁止覆写生产 `data/panel/amv_mainline*.json` 与仓库源码树。"""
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
    """组合解析与安全护栏检查，返回允许写入的目标 JSON 绝对路径。"""
    target = resolve_out_path(out_arg, default_dir)
    return guard_out_path(target)


def write_json_atomic(path: Path, doc: Dict[str, Any], indent: int = 2) -> Path:
    """原子替换写 JSON，不留半截文件、不产生 `.bak`。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def validate_v3_payload(doc: Any) -> List[str]:
    """校验 v3 JSON 产物是否满足 `sector/mainline.py` 与 `mainline_v3.js` 契约，返回错误列表。"""
    errs: List[str] = []
    if not isinstance(doc, dict):
        return ["顶层必须是 dict"]

    required_top = (
        "meta", "macro_themes", "sectors", "by_code",
        "sector_roles", "stock_summary", "concept_clusters", "concept_to_cluster",
    )
    for k in required_top:
        if k not in doc:
            errs.append(f"缺少顶层字段：{k}")
    if errs:
        return errs

    meta = doc.get("meta")
    if not isinstance(meta, dict):
        errs.append("meta 必须是 dict")
    else:
        for mk in (
            "schema_version", "document_type", "v3_engine_version", "generated_at", "asof",
            "amv_regime", "mkt_state3", "counts", "by_level_counts", "lifecycle_counts",
            "macro_theme_count", "parasite_blocked_concepts", "caliber", "concept_cluster_stats",
        ):
            if mk not in meta:
                errs.append(f"meta 缺少字段：{mk}")
        if meta.get("document_type") != DOCUMENT_TYPE:
            errs.append(f"meta.document_type 应为 {DOCUMENT_TYPE!r}，实得 {meta.get('document_type')!r}")
        reg = meta.get("amv_regime")
        if not isinstance(reg, dict) or not reg.get("state") or not reg.get("asof"):
            errs.append("meta.amv_regime 必须包含非空 state 与 asof")
        if meta.get("mkt_state3") not in ("多", "转换", "空"):
            errs.append(f"meta.mkt_state3 非法：{meta.get('mkt_state3')!r}")

    themes = doc.get("macro_themes")
    if not isinstance(themes, list):
        errs.append("macro_themes 必须是 list")
    else:
        for idx, th in enumerate(themes):
            if not isinstance(th, dict):
                errs.append(f"macro_themes[{idx}] 必须是 dict")
                continue
            for tk in (
                "theme_id", "rank", "theme_name", "theme_grade", "theme_score", "theme_pct",
                "lifecycle_stage", "lifecycle_cn", "crowd_score", "crowd_warn",
                "echelon_health", "echelon_label", "ex_topK_breadth", "top3_ex_ret_5d",
                "n_sectors", "l2_sectors", "l3_sectors", "core_concepts",
                "folded_parasite_concepts", "u40_leaders", "micro_cap_leaders", "core_mids",
            ):
                if tk not in th:
                    errs.append(f"macro_themes[{idx}] 缺少字段：{tk}")

    sectors = doc.get("sectors")
    by_code = doc.get("by_code")
    if not isinstance(sectors, list):
        errs.append("sectors 必须是 list")
    if not isinstance(by_code, dict):
        errs.append("by_code 必须是 dict")
    if isinstance(sectors, list) and isinstance(by_code, dict):
        for idx, sec in enumerate(sectors):
            if not isinstance(sec, dict):
                errs.append(f"sectors[{idx}] 必须是 dict")
                continue
            for sk in (
                "code", "name", "level", "grade", "state", "label", "badge_key", "reason",
                "mainline_score", "pct", "ex_ret_5d", "dd_20h", "zt_cnt_5d",
                "days_in_pool", "cooldown_left", "lifecycle_stage", "lifecycle_cn",
                "crowd_score", "crowd_warn", "ex_topK_breadth", "echelon_health",
                "echelon_label", "leaders", "core_mids",
            ):
                if sk not in sec:
                    errs.append(f"sectors[{idx}] 缺少字段：{sk}")
            code = sec.get("code")
            if code and sec.get("grade") in ("S", "A", "B", "C") and code not in by_code:
                errs.append(f"by_code 缺少活跃/避坑板块：{code}")

    if not isinstance(doc.get("sector_roles"), dict):
        errs.append("sector_roles 必须是 dict")
    if not isinstance(doc.get("stock_summary"), dict):
        errs.append("stock_summary 必须是 dict")

    clusters = doc.get("concept_clusters")
    c2c = doc.get("concept_to_cluster")
    if not isinstance(clusters, list):
        errs.append("concept_clusters 必须是 list")
    if not isinstance(c2c, dict):
        errs.append("concept_to_cluster 必须是 dict")
    if isinstance(clusters, list) and isinstance(c2c, dict):
        cl_ids = {str(cl.get("cluster_id") or "") for cl in clusters if isinstance(cl, dict)}
        for code, cid in c2c.items():
            if str(cid) not in cl_ids:
                errs.append(f"concept_to_cluster[{code}] 指向不存在的簇：{cid}")

    return errs
