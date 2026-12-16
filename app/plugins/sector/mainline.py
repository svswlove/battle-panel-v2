# -*- coding: utf-8 -*-
"""sector 插件 · 0AMV 主线池（v3 优先 + v2 回退）与个股龙头/中军角色读取助手（严格只读）。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.shared.live_overlay import lookup_quote
from app.shared.plugin_kit import load_sibling_module

_store, _live_pct = (load_sibling_module(__file__, __package__ or "", "sector", n) for n in ("store", "live_pct"))
PANEL_KEY_V3, PANEL_KEY_V2 = "amv_mainline_v3_latest", "amv_mainline_latest"
PANEL_KEY = PANEL_KEY_V2
_BASE_SEC_KEYS = ("code", "name", "level", "grade", "state", "label", "badge_key", "reason", "mainline_score", "days_in_pool", "cooldown_left")
_V3_SEC_KEYS = ("lifecycle_stage", "lifecycle_cn", "crowd_score", "crowd_warn", "is_parasite", "ex_topK_breadth",
                "c_type", "c_type_name", "echelon_health", "echelon_label", "macro_theme_id", "macro_theme_name",
                "sr250_d_overhead", "sr250_near_ceiling")
_THEME_SUB_KEYS, _THEME_STK_KEYS = ("l2_sectors", "l3_sectors", "core_concepts"), ("u40_leaders", "micro_cap_leaders", "core_mids")


def _read_panel_key(ctx: Any, key: str) -> Dict[str, Any]:
    if callable(fn := getattr(ctx, "panel_json", None)):
        try:
            doc = fn(key)
            return doc if isinstance(doc, dict) else {}
        except Exception:  # noqa: BLE001
            pass
    return {}


def _load_doc(ctx: Any, ver: Optional[str] = None) -> Tuple[Dict[str, Any], str]:
    v = str(ver or "auto").strip().lower()
    if v in ("v2", "v3"):
        return _read_panel_key(ctx, PANEL_KEY_V3 if v == "v3" else PANEL_KEY_V2), v
    doc_v3 = _read_panel_key(ctx, PANEL_KEY_V3)
    return (doc_v3, "v3") if (doc_v3 and isinstance(doc_v3.get("meta"), dict)) else (_read_panel_key(ctx, PANEL_KEY_V2), "v2")


def _copy_dict_lists(d: Dict[str, Any], list_keys: Iterable[str]) -> Dict[str, Any]:
    out = dict(d)
    for k in list_keys:
        if isinstance(out.get(k), list):
            out[k] = [dict(x) if isinstance(x, dict) else x for x in out[k]]
    return out


def _pick_sec(src: Dict[str, Any], extra: Tuple[str, ...] = (), code: Optional[str] = None) -> Dict[str, Any]:
    item = {k: src.get(k) for k in _BASE_SEC_KEYS + extra}
    if code is not None:
        item["code"] = code
    item.update({vk: src[vk] for vk in _V3_SEC_KEYS if src.get(vk) is not None})
    return item


def _overlay_stocks(obj: Dict[str, Any], keys: Iterable[str], q_idx: Dict[str, Any]) -> bool:
    hit = False
    for lk in keys:
        for x in (obj.get(lk) or ()):
            if isinstance(x, dict) and (spct := _live_pct.quote_pct(lookup_quote(q_idx, x.get("code6") or x.get("code")))) is not None:
                x["pct"], hit = round(spct, 2), True
    return hit


def build_mainline(ctx: Any, level: Optional[str] = None, ver: Optional[str] = None) -> Dict[str, Any]:
    doc, active_ver = _load_doc(ctx, ver=ver)
    if not doc or not isinstance(doc.get("meta"), dict):
        in_replay = _store._is_sim_replay(ctx)
        res: Dict[str, Any] = {
            "available": False, "version": active_ver, "v3_engine_version": "",
            "reason": ("回放态已封存现态 0AMV 主线（防未来函数剧透；无历史归档时自动降级）" if in_replay
                       else "0AMV 主线产物尚未生成（请跑 夏天-activity\\工具\\amv_mainline_v3.py 或 amv_mainline.py）"),
            "asof": "", "amv_regime": {}, "mkt_state3": "", "counts": {}, "by_level_counts": {}, "lifecycle_counts": {},
            "macro_theme_count": 0, "parasite_blocked_concepts": 0,
            "macro_themes": [], "sectors": [], "by_code": {}, "concept_clusters": [], "concept_to_cluster": {},
        }
        return {**res, "sim_sealed": True} if in_replay else res

    meta = doc.get("meta") or {}
    lv = lv if (lv := str(level or "ALL").strip().upper()) in ("L2", "L3", "CONCEPT", "ALL") else "ALL"
    sectors = [_copy_dict_lists(s, ("leaders", "core_mids")) for s in (doc.get("sectors") or [])
               if isinstance(s, dict) and (lv == "ALL" or str(s.get("level") or "").upper() == lv)]
    by_code = {code: {**_pick_sec(v, code=code), **({"pct": v["pct"]} if v.get("pct") is not None else {})}
               for code, v in (doc.get("by_code") or {}).items()
               if isinstance(v, dict) and v.get("grade") in ("S", "A", "B", "C") and (lv == "ALL" or str(v.get("level") or "").upper() == lv)}
    concept_clusters = ([_copy_dict_lists(cl, ("members",)) for cl in doc["concept_clusters"] if isinstance(cl, dict)]
                        if lv in ("ALL", "CONCEPT") and isinstance(doc.get("concept_clusters"), list) else [])
    concept_to_cluster = ({str(k): str(v) for k, v in doc["concept_to_cluster"].items()}
                          if lv in ("ALL", "CONCEPT") and isinstance(doc.get("concept_to_cluster"), dict) else {})
    macro_themes: List[Dict[str, Any]] = []
    if lv == "ALL" and isinstance(doc.get("macro_themes"), list):
        for th in doc["macro_themes"]:
            if not isinstance(th, dict):
                continue
            th2 = _copy_dict_lists(th, _THEME_SUB_KEYS + _THEME_STK_KEYS)
            if isinstance(th2.get("folded_parasite_concepts"), list):
                th2["folded_parasite_concepts"] = list(th2["folded_parasite_concepts"])
            if isinstance(th2.get("lifecycle_counts"), dict):
                th2["lifecycle_counts"] = dict(th2["lifecycle_counts"])
            macro_themes.append(th2)

    meta_asof = meta.get("asof") or ""
    extra_codes = set(by_code) | {str(s["code"]) for s in sectors if s.get("code")}
    for cl in concept_clusters:
        if cl.get("rep_code"):
            extra_codes.add(str(cl["rep_code"]))
        extra_codes.update(str(m["code"]) for m in (cl.get("members") or ()) if isinstance(m, dict) and m.get("code"))
    for th in macro_themes:
        extra_codes.update(str(sub["code"]) for sk in _THEME_SUB_KEYS for sub in (th.get(sk) or ()) if isinstance(sub, dict) and sub.get("code"))

    board_pct, phase, live_meta = _live_pct.get_board_live_pct(ctx, meta_asof, extra_codes=extra_codes)
    applied = False
    if live_meta and (board_pct or live_meta.get("quote_index")):
        q_idx = live_meta.get("quote_index") or {}
        for s in sectors:
            if (bc := str(s.get("code") or "")) in board_pct:
                s["pct"], applied = board_pct[bc], True
            applied = _overlay_stocks(s, ("leaders", "core_mids"), q_idx) or applied
        for code, item in by_code.items():
            if code in board_pct:
                item["pct"], applied = board_pct[code], True
        for cl in concept_clusters:
            if (rc := str(cl.get("rep_code") or "")) in board_pct:
                cl["rep_pct"], applied = board_pct[rc], True
            for m in (cl.get("members") or ()):
                if isinstance(m, dict) and (mc := str(m.get("code") or "")) in board_pct:
                    m["pct"], applied = board_pct[mc], True
        for th in macro_themes:
            sub_scored, th_hit = [], False
            for sk in _THEME_SUB_KEYS:
                for sub in (th.get(sk) or ()):
                    if not isinstance(sub, dict):
                        continue
                    if (sc := str(sub.get("code") or "")) in board_pct:
                        sub["pct"], th_hit, applied = board_pct[sc], True, True
                    if sub.get("pct") is not None:
                        sub_scored.append((float(sub.get("score") or 0.0), float(sub["pct"])))
            if th_hit and sub_scored:
                top3 = [p for _, p in sorted(sub_scored, key=lambda x: x[0], reverse=True)[:3]]
                th["theme_pct"] = round(sum(top3) / len(top3), 2)
            applied = _overlay_stocks(th, _THEME_STK_KEYS, q_idx) or applied

    out: Dict[str, Any] = {
        "available": True, "version": active_ver, "v3_engine_version": meta.get("v3_engine_version") or "",
        "asof": meta_asof, "generated_at": meta.get("generated_at") or "",
        "amv_regime": meta.get("amv_regime") or {}, "mkt_state3": meta.get("mkt_state3") or "",
        "counts": meta.get("counts") or {}, "by_level_counts": meta.get("by_level_counts") or {},
        "lifecycle_counts": meta.get("lifecycle_counts") or {}, "macro_theme_count": len(macro_themes),
        "parasite_blocked_concepts": int(meta.get("parasite_blocked_concepts") or 0),
        "caliber": meta.get("caliber") or "", "level": lv,
        "macro_themes": macro_themes, "sectors": sectors, "by_code": by_code,
        "concept_clusters": concept_clusters, "concept_to_cluster": concept_to_cluster,
    }
    if applied and live_meta:
        la = live_meta.get("asof")
        out.update(meta={**meta, "live_phase": phase, "live_asof": la, "live_pct_applied": True},
                   live_phase=phase, live_asof=la, live_date=live_meta.get("date"), live_pct_applied=True)
    return out


def enrich_members(ctx: Any, code: str, rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    doc, _ = _load_doc(ctx, ver="auto")
    if not doc:
        return None
    sec_info, sec_roles, ssum = (doc.get("by_code") or {}).get(code), (doc.get("sector_roles") or {}).get(code) or {}, doc.get("stock_summary") or {}
    for row in rows:
        c6 = str(row.get("stock_code") or "").split(".")[0]
        st = ssum.get(c6) or {}
        if sec_roles.get(c6):
            row["role"] = sec_roles[c6]
        elif st.get("role_key") == "weak":
            row["role"] = {"tier": "TIER3_WEAK_LAGGARD", "label": "弱", "key": "weak",
                           "reason": st.get("role_reason") or "弱势掉队（跌破MA20且AMV非多头）"}
        else:
            row["role"] = None
        if isinstance(st.get("true_cluster"), dict):
            row["true_cluster"] = st["true_cluster"]
    return _pick_sec(sec_info, ("amv_state", "ex_ret_5d", "dd_20h")) if isinstance(sec_info, dict) else None
