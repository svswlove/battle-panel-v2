# -*- coding: utf-8 -*-
"""sector 插件 · 0AMV 主线池（v3 优先 + v2 回退）与个股龙头/中军角色读取助手（严格只读）。"""
from __future__ import annotations

import contextlib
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
        with contextlib.suppress(Exception):
            if isinstance((doc := fn(key)), dict): return doc
    return {}

def _load_doc(ctx: Any, ver: Optional[str] = None) -> Tuple[Dict[str, Any], str]:
    v = str(ver or "auto").strip().lower()
    if v in ("v2", "v3"): return _read_panel_key(ctx, PANEL_KEY_V3 if v == "v3" else PANEL_KEY_V2), v
    doc_v3 = _read_panel_key(ctx, PANEL_KEY_V3)
    return (doc_v3, "v3") if (doc_v3 and isinstance(doc_v3.get("meta"), dict)) else (_read_panel_key(ctx, PANEL_KEY_V2), "v2")

def _copy_dict_lists(d: Dict[str, Any], list_keys: Iterable[str]) -> Dict[str, Any]:
    return {**d, **{k: [dict(x) if isinstance(x, dict) else x for x in d[k]] for k in list_keys if isinstance(d.get(k), list)}}

def _pick_sec(src: Dict[str, Any], extra: Tuple[str, ...] = (), code: Optional[str] = None) -> Dict[str, Any]:
    item = {k: src.get(k) for k in _BASE_SEC_KEYS + extra}
    if code is not None: item["code"] = code
    item.update({vk: src[vk] for vk in _V3_SEC_KEYS if src.get(vk) is not None})
    return item

def _overlay_stocks(obj: Dict[str, Any], keys: Iterable[str], q_idx: Dict[str, Any]) -> bool:
    hit = False
    for lk in keys:
        for x in (obj.get(lk) or ()):
            if isinstance(x, dict) and (spct := _live_pct.quote_pct(lookup_quote(q_idx, x.get("code6") or x.get("code")))) is not None:
                x["pct"], hit = round(spct, 2), True
    return hit

def _build_replay_fallback_mainline(ctx: Any, level: Optional[str] = None) -> List[Dict[str, Any]]:
    lv_q = lv if (lv := str(level or "L2").strip().upper()) in ("L1", "L2", "L3", "CONCEPT") else "L2"
    rows: List[Dict[str, Any]] = []
    ds = ""
    with contextlib.suppress(Exception), _store._db_conn(ctx, _store.AMV_DB) as conn:
        ds, _ = _store._resolve_date_latest(conn, None)
        if not ds:
            return []
        meta = _store._meta_map(conn, lv_q)
        raw = [r for r in _store._fetch(conn, "SELECT code, name, amv, share, rank FROM sector_daily WHERE date=? AND level=? ORDER BY rank", (ds, lv_q)) if not (m := meta.get(r["code"], {})).get("exclude") and not m.get("is_unmap")]
        board_pct, _, live_meta = _live_pct.get_board_live_pct(ctx, ds, extra_codes=[r["code"] for r in raw])
        q_idx = (live_meta.get("quote_index") or {}) if isinstance(live_meta, dict) else {}
        scored = []
        for r in raw:
            pct = board_pct.get(r["code"])
            rk = int(r.get("rank") or 999)
            score = round(max(40.0, 95.0 - min(45.0, (rk - 1) * 1.5) + (float(pct) * 2.5 if pct is not None else 0.0)), 1)
            scored.append((pct if pct is not None else -999.0, -rk, score, r, pct))
        scored.sort(key=lambda x: (-x[0], x[1]))
        is_pre_mkt = _store._sim_now(ctx).strftime("%H:%M") < "09:30"
        for idx, (_, _, sc, r, pct) in enumerate(scored[:12]):
            tops = _store._top_of_sector(conn, ds, r["code"], 5) if lv_q == "L2" else []
            leaders = []
            for t in tops:
                c6 = str(t.get("code") or "").split(".")[0]
                spct = _live_pct.quote_pct(lookup_quote(q_idx, c6)) if q_idx else None
                leaders.append({"code6": c6, "code": t.get("code"), "name": t.get("name"), "rank": t.get("rank"), "contrib": t.get("contrib"), **({"pct": round(spct, 2)} if spct is not None else {})})
            grade = "S" if idx == 0 and (pct or 0) >= 1.5 else ("A" if idx < 3 else "B")
            rows.append({
                "code": r["code"], "name": r["name"], "level": lv_q, "grade": grade,
                "state": "REPLAY_LIVE" if pct is not None else ("PRE_MARKET" if is_pre_mkt else "REPLAY_HIST"),
                "lifecycle_cn": "回放盘中领涨" if pct is not None else ("盘前暂无实时主线" if is_pre_mkt else "回放历史前排"),
                "mainline_score": sc, "pct": pct, "leaders": leaders, "core_mids": [],
            })
    return rows

def build_mainline(ctx: Any, level: Optional[str] = None, ver: Optional[str] = None) -> Dict[str, Any]:
    doc, active_ver = _load_doc(ctx, ver=ver)
    if not doc or not isinstance(doc.get("meta"), dict):
        in_replay = _store._is_sim_replay(ctx)
        fb_sectors = _build_replay_fallback_mainline(ctx, level=level) if in_replay else []
        sim_d8 = _live_pct.fmt_date_dash(_store._sim_now(ctx).strftime("%Y%m%d")) if in_replay else ""
        res: Dict[str, Any] = {
            "available": bool(fb_sectors), "version": "replay_synth" if fb_sectors else active_ver, "v3_engine_version": "",
            "reason": ("回放态已按当前回放时刻实时合成板块主线与贡献龙头（零未来函数泄露）" if fb_sectors
                       else ("回放态已封存现态 0AMV 主线（防未来函数剧透；无历史归档时自动降级）" if in_replay
                             else "0AMV 主线产物尚未生成（请运行 python tools/mainline_v3.py 或 python tools/daily_update.py；无 numpy/pandas 环境可用 tools/mainline_engine.py）")),
            "asof": sim_d8 or "", "amv_regime": {}, "mkt_state3": "", "counts": {}, "by_level_counts": {}, "lifecycle_counts": {},
            "macro_theme_count": 0, "parasite_blocked_concepts": 0, "macro_themes": [], "sectors": fb_sectors, "by_code": {s["code"]: s for s in fb_sectors},
            "concept_clusters": [], "concept_to_cluster": {},
        }
        return {**res, "sim_sealed": not bool(fb_sectors), "replay_synthesized": bool(fb_sectors)} if in_replay else res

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
        "asof": meta_asof, "generated_at": meta.get("generated_at") or "", "amv_regime": meta.get("amv_regime") or {},
        "mkt_state3": meta.get("mkt_state3") or "", "counts": meta.get("counts") or {},
        "by_level_counts": meta.get("by_level_counts") or {}, "lifecycle_counts": meta.get("lifecycle_counts") or {},
        "macro_theme_count": len(macro_themes), "parasite_blocked_concepts": int(meta.get("parasite_blocked_concepts") or 0),
        "caliber": meta.get("caliber") or "", "level": lv, "macro_themes": macro_themes, "sectors": sectors,
        "by_code": by_code, "concept_clusters": concept_clusters, "concept_to_cluster": concept_to_cluster,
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
        row["role"] = sec_roles.get(c6) or (
            {"tier": "TIER3_WEAK_LAGGARD", "label": "弱", "key": "weak", "reason": st.get("role_reason") or "弱势掉队（跌破MA20且AMV非多头）"}
            if st.get("role_key") == "weak" else None
        )
        if isinstance(st.get("true_cluster"), dict):
            row["true_cluster"] = st["true_cluster"]
    return _pick_sec(sec_info, ("amv_state", "ex_ret_5d", "dd_20h")) if isinstance(sec_info, dict) else None
