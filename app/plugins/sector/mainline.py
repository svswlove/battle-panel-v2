# -*- coding: utf-8 -*-
"""sector 插件 · 0AMV 主线池（v3 优先 + v2 回退）与个股龙头/中军角色读取助手（严格只读）。

全部经 `ctx.panel_json("amv_mainline_v3_latest" / "amv_mainline_latest")` 读取唯一快照，
绝不直连 DB、绝不自算第二套状态机；若测试上下文（如 FakeCtx）或磁盘尚无 v3 产物，
自动回退至 v2；两者皆缺时安全降级返回 `available=False`。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.shared.live_overlay import lookup_quote
from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")
_live_pct = load_sibling_module(__file__, __package__ or "", "sector", "live_pct")

PANEL_KEY_V3 = "amv_mainline_v3_latest"
PANEL_KEY_V2 = "amv_mainline_latest"
PANEL_KEY = PANEL_KEY_V2

_V3_SEC_KEYS = (
    "lifecycle_stage",
    "lifecycle_cn",
    "crowd_score",
    "crowd_warn",
    "is_parasite",
    "ex_topK_breadth",
    "c_type",
    "c_type_name",
    "echelon_health",
    "echelon_label",
    "macro_theme_id",
    "macro_theme_name",
    "sr250_d_overhead",
    "sr250_near_ceiling",
)


def _read_panel_key(ctx: Any, key: str) -> Dict[str, Any]:
    fn = getattr(ctx, "panel_json", None)
    if fn is None:
        return {}
    try:
        doc = fn(key)
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001 - 产物缺失/权限不可用时安全降级
        return {}


def _load_doc(ctx: Any, ver: Optional[str] = None) -> Tuple[Dict[str, Any], str]:
    """按 ver='auto'|'v3'|'v2' 读取主线快照，返回 (doc, active_ver)。"""
    v = str(ver or "auto").strip().lower()
    if v == "v2":
        return _read_panel_key(ctx, PANEL_KEY_V2), "v2"
    if v == "v3":
        return _read_panel_key(ctx, PANEL_KEY_V3), "v3"
    doc_v3 = _read_panel_key(ctx, PANEL_KEY_V3)
    if doc_v3 and isinstance(doc_v3.get("meta"), dict):
        return doc_v3, "v3"
    return _read_panel_key(ctx, PANEL_KEY_V2), "v2"


def _copy_macro_themes(raw_themes: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_themes, list):
        return []
    out: List[Dict[str, Any]] = []
    for th in raw_themes:
        if not isinstance(th, dict):
            continue
        th2 = dict(th)
        for lk in ("l2_sectors", "l3_sectors", "core_concepts", "u40_leaders", "micro_cap_leaders", "core_mids"):
            if isinstance(th2.get(lk), list):
                th2[lk] = [dict(x) if isinstance(x, dict) else x for x in th2[lk]]
        if isinstance(th2.get("folded_parasite_concepts"), list):
            th2["folded_parasite_concepts"] = list(th2["folded_parasite_concepts"])
        if isinstance(th2.get("lifecycle_counts"), dict):
            th2["lifecycle_counts"] = dict(th2["lifecycle_counts"])
        out.append(th2)
    return out


def build_mainline(ctx: Any, level: Optional[str] = None, ver: Optional[str] = None) -> Dict[str, Any]:
    """GET /api/p/sector/mainline：返回主线池状态机（v3 主题赛道+五段周期 / v2 回退）+ 轻量索引 by_code。"""
    doc, active_ver = _load_doc(ctx, ver=ver)
    if not doc or not isinstance(doc.get("meta"), dict):
        in_replay = _store._is_sim_replay(ctx)
        out_empty: Dict[str, Any] = {
            "available": False,
            "version": active_ver,
            "v3_engine_version": "",
            "reason": (
                "回放态已封存现态 0AMV 主线（防未来函数剧透；无历史归档时自动降级）"
                if in_replay
                else "0AMV 主线产物尚未生成（请跑 夏天-activity\\工具\\amv_mainline_v3.py 或 amv_mainline.py）"
            ),
            "asof": "",
            "amv_regime": {},
            "mkt_state3": "",
            "counts": {},
            "by_level_counts": {},
            "lifecycle_counts": {},
            "macro_theme_count": 0,
            "parasite_blocked_concepts": 0,
            "macro_themes": [],
            "sectors": [],
            "by_code": {},
            "concept_clusters": [],
            "concept_to_cluster": {},
        }
        if in_replay:
            out_empty["sim_sealed"] = True
        return out_empty

    meta = doc.get("meta") or {}
    lv = str(level or "ALL").strip().upper()
    if lv not in ("L2", "L3", "CONCEPT", "ALL"):
        lv = "ALL"

    sectors_all = doc.get("sectors") or []
    sectors: List[Dict[str, Any]] = []
    for s in sectors_all:
        if not isinstance(s, dict):
            continue
        if lv != "ALL" and str(s.get("level") or "").upper() != lv:
            continue
        s2 = dict(s)
        for lk in ("leaders", "core_mids"):
            if isinstance(s2.get(lk), list):
                s2[lk] = [dict(x) if isinstance(x, dict) else x for x in s2[lk]]
        sectors.append(s2)

    # 只下发前端列表/网格展示必需字段，控制体积
    raw_by = doc.get("by_code") or {}
    by_code: Dict[str, Dict[str, Any]] = {}
    for code, v in raw_by.items():
        if not isinstance(v, dict):
            continue
        if lv != "ALL" and str(v.get("level") or "").upper() != lv:
            continue
        if v.get("grade") not in ("S", "A", "B", "C"):
            continue
        item: Dict[str, Any] = {
            "code": code,
            "name": v.get("name"),
            "level": v.get("level"),
            "grade": v.get("grade"),
            "state": v.get("state"),
            "label": v.get("label"),
            "badge_key": v.get("badge_key"),
            "reason": v.get("reason"),
            "mainline_score": v.get("mainline_score"),
            "days_in_pool": v.get("days_in_pool"),
            "cooldown_left": v.get("cooldown_left"),
        }
        if v.get("pct") is not None:
            item["pct"] = v.get("pct")
        for vk in _V3_SEC_KEYS:
            if vk in v and v.get(vk) is not None:
                item[vk] = v.get(vk)
        by_code[code] = item

    raw_clusters = doc.get("concept_clusters") or []
    concept_clusters: List[Dict[str, Any]] = []
    concept_to_cluster: Dict[str, str] = {}
    if lv in ("ALL", "CONCEPT") and isinstance(raw_clusters, list):
        for cl in raw_clusters:
            if not isinstance(cl, dict):
                continue
            cl2 = dict(cl)
            if isinstance(cl2.get("members"), list):
                cl2["members"] = [dict(m) if isinstance(m, dict) else m for m in cl2["members"]]
            concept_clusters.append(cl2)
        raw_c2c = doc.get("concept_to_cluster") or {}
        if isinstance(raw_c2c, dict):
            concept_to_cluster = {str(k): str(v) for k, v in raw_c2c.items()}

    macro_themes = _copy_macro_themes(doc.get("macro_themes")) if lv == "ALL" else []

    meta_asof = meta.get("asof") or ""
    extra_codes = set(by_code.keys()) | {str(s.get("code") or "") for s in sectors if s.get("code")}
    for cl in concept_clusters:
        if cl.get("rep_code"):
            extra_codes.add(str(cl["rep_code"]))
        for m in (cl.get("members") or ()):
            if isinstance(m, dict) and m.get("code"):
                extra_codes.add(str(m["code"]))
    for th in macro_themes:
        for sk in ("l2_sectors", "l3_sectors", "core_concepts"):
            for sub in (th.get(sk) or ()):
                if isinstance(sub, dict) and sub.get("code"):
                    extra_codes.add(str(sub["code"]))
    board_pct, phase, live_meta = _live_pct.get_board_live_pct(
        ctx, meta_asof, extra_codes=extra_codes,
    )
    applied = False
    if live_meta and (board_pct or live_meta.get("quote_index")):
        q_idx = live_meta.get("quote_index") or {}
        for s in sectors:
            bc = str(s.get("code") or "")
            if bc and bc in board_pct:
                s["pct"] = board_pct[bc]
                applied = True
            for lk in ("leaders", "core_mids"):
                for x in (s.get(lk) or ()):
                    if not isinstance(x, dict):
                        continue
                    spct = _live_pct.quote_pct(lookup_quote(q_idx, x.get("code6") or x.get("code")))
                    if spct is not None:
                        x["pct"] = round(spct, 2)
                        applied = True
        for code, item in by_code.items():
            if code in board_pct:
                item["pct"] = board_pct[code]
                applied = True
        for cl in concept_clusters:
            rc = str(cl.get("rep_code") or "")
            if rc and rc in board_pct:
                cl["rep_pct"] = board_pct[rc]
                applied = True
            for m in (cl.get("members") or ()):
                if isinstance(m, dict):
                    mc = str(m.get("code") or "")
                    if mc and mc in board_pct:
                        m["pct"] = board_pct[mc]
                        applied = True
        for th in macro_themes:
            sub_scored: List[Tuple[float, float]] = []
            th_board_hit = False
            for sk in ("l2_sectors", "l3_sectors", "core_concepts"):
                for sub in (th.get(sk) or ()):
                    if not isinstance(sub, dict):
                        continue
                    sc = str(sub.get("code") or "")
                    if sc and sc in board_pct:
                        sub["pct"] = board_pct[sc]
                        th_board_hit = True
                        applied = True
                    if sub.get("pct") is not None:
                        sub_scored.append((float(sub.get("score") or 0.0), float(sub["pct"])))
            if th_board_hit and sub_scored:
                sub_scored.sort(key=lambda pair: pair[0], reverse=True)
                top3 = [p for _, p in sub_scored[:3]]
                th["theme_pct"] = round(sum(top3) / len(top3), 2)
            for lk in ("u40_leaders", "micro_cap_leaders", "core_mids"):
                for x in (th.get(lk) or ()):
                    if not isinstance(x, dict):
                        continue
                    spct = _live_pct.quote_pct(lookup_quote(q_idx, x.get("code6") or x.get("code")))
                    if spct is not None:
                        x["pct"] = round(spct, 2)
                        applied = True

    out: Dict[str, Any] = {
        "available": True,
        "version": active_ver,
        "v3_engine_version": meta.get("v3_engine_version") or "",
        "asof": meta_asof,
        "generated_at": meta.get("generated_at") or "",
        "amv_regime": meta.get("amv_regime") or {},
        "mkt_state3": meta.get("mkt_state3") or "",
        "counts": meta.get("counts") or {},
        "by_level_counts": meta.get("by_level_counts") or {},
        "lifecycle_counts": meta.get("lifecycle_counts") or {},
        "macro_theme_count": len(macro_themes),
        "parasite_blocked_concepts": int(meta.get("parasite_blocked_concepts") or 0),
        "caliber": meta.get("caliber") or "",
        "level": lv,
        "macro_themes": macro_themes,
        "sectors": sectors,
        "by_code": by_code,
        "concept_clusters": concept_clusters,
        "concept_to_cluster": concept_to_cluster,
    }
    if applied and live_meta:
        meta_out = dict(meta)
        meta_out["live_phase"] = phase
        meta_out["live_asof"] = live_meta.get("asof")
        meta_out["live_pct_applied"] = True
        out["meta"] = meta_out
        out["live_phase"] = phase
        out["live_asof"] = live_meta.get("asof")
        out["live_date"] = live_meta.get("date")
        out["live_pct_applied"] = True
    return out


def enrich_members(ctx: Any, code: str, rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """为板块成分股行附加龙头/中军/弱势角色，并返回该板块自身的主线状态摘要。"""
    doc, _ = _load_doc(ctx, ver="auto")
    if not doc:
        return None
    sec_info = (doc.get("by_code") or {}).get(code)
    sec_roles = (doc.get("sector_roles") or {}).get(code) or {}
    ssum = doc.get("stock_summary") or {}

    for row in rows:
        c6 = str(row.get("stock_code") or "").split(".")[0]
        r_info = sec_roles.get(c6)
        st = ssum.get(c6) or {}
        if r_info:
            row["role"] = r_info
        else:
            if st.get("role_key") == "weak":
                row["role"] = {
                    "tier": "TIER3_WEAK_LAGGARD",
                    "label": "弱",
                    "key": "weak",
                    "reason": st.get("role_reason") or "弱势掉队（跌破MA20且AMV非多头）",
                }
            else:
                row["role"] = None
        if isinstance(st.get("true_cluster"), dict):
            row["true_cluster"] = st["true_cluster"]

    if not isinstance(sec_info, dict):
        return None
    out: Dict[str, Any] = {
        "code": sec_info.get("code"),
        "name": sec_info.get("name"),
        "level": sec_info.get("level"),
        "grade": sec_info.get("grade"),
        "state": sec_info.get("state"),
        "label": sec_info.get("label"),
        "badge_key": sec_info.get("badge_key"),
        "reason": sec_info.get("reason"),
        "mainline_score": sec_info.get("mainline_score"),
        "days_in_pool": sec_info.get("days_in_pool"),
        "cooldown_left": sec_info.get("cooldown_left"),
        "amv_state": sec_info.get("amv_state"),
        "ex_ret_5d": sec_info.get("ex_ret_5d"),
        "dd_20h": sec_info.get("dd_20h"),
    }
    for vk in _V3_SEC_KEYS:
        if vk in sec_info and sec_info.get(vk) is not None:
            out[vk] = sec_info.get(vk)
    return out
