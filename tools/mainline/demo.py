# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 · 零外部依赖 DEMO 样例生成器（纯标准库）。"""
from __future__ import annotations

import random
from datetime import date as _date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .contract import DOCUMENT_TYPE, LIFECYCLE_META, SCHEMA_VERSION

DEMO_ENGINE_VERSION = "ml_v3_demo_1.0"
DEMO_CALIBER = "DEMO 演示数据（非真实行情，不含私有精调参数，仅用于 0AMV 主线雷达 v3 界面与契约演示）"


def default_weekday() -> str:
    d = _date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def normalize_date(raw: Optional[str]) -> str:
    if not raw:
        return default_weekday()
    digits = str(raw).strip().replace("-", "")
    if len(digits) != 8 or not digits.isdigit():
        raise ValueError(f"日期格式非法：{raw!r}（需要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"


def _j(rng: random.Random, val: float, span: float = 0.3, ndigits: int = 2) -> float:
    return round(val + rng.uniform(-span, span), ndigits)


def _mk_leader(code6: str, name: str, streak: int, zt_15d: int, ret_15d: float, pct: float, ew20: float, is_micro_cap: bool, from_sector: str) -> Dict[str, Any]:
    return {"code6": code6, "name": name, "streak": streak, "zt_15d": zt_15d, "ret_15d": ret_15d, "pct": pct, "leader_ew20": ew20, "is_micro_cap": is_micro_cap, "from_sector": from_sector}


def _mk_mid(code6: str, name: str, rel_w_pct: float, ret_15d: float, pct: float, ew20: float, bias_ma20: float, from_sector: str) -> Dict[str, Any]:
    return {"code6": code6, "name": name, "rel_w_pct": rel_w_pct, "ret_15d": ret_15d, "pct": pct, "leader_ew20": ew20, "bias_ma20": bias_ma20, "from_sector": from_sector}


def _strip_from_sector(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{k: v for k, v in it.items() if k != "from_sector"} for it in items]


def _mk_sub_chip(sec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "code": sec["code"], "name": sec["name"], "grade": sec["grade"], "score": sec["mainline_score"],
        "pct": sec["pct"], "lifecycle": sec["lifecycle_stage"], "crowd_score": sec["crowd_score"],
        "ex_topK_breadth": sec["ex_topK_breadth"], "ex_ret_5d": sec["ex_ret_5d"],
    }


def _mk_sector_record(
    *, code: str, name: str, level: str, l1: str, grade: str, state: str, label: str, badge_key: str,
    reason: str, score: float, pct: float, amv_state: str, d5_pp: float, d20_pp: float,
    ex_ret_5d: float, ex_ret_10d: float, dd_20h: float, flow_main_wan: float, zt_cnt: int, zt_cnt_5d: int,
    breadth: float, days_in_pool: int, cooldown_left: int, n_members: int, lifecycle_stage: str,
    crowd_score: float, crowd_warn: bool, echelon_health: float, echelon_label: str,
    theme_id: str, theme_name: str, leaders: List[Dict[str, Any]], core_mids: List[Dict[str, Any]],
    is_parasite: bool = False, folded_into_code: str = "", c_type: int = 0, c_type_name: str = "",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    common: Dict[str, Any] = {
        "code": code, "name": name, "level": level, "l1": l1, "grade": grade, "state": state,
        "label": label, "badge_key": badge_key, "reason": reason, "mainline_score": round(score, 2),
        "pct": round(pct, 2), "amv_state": amv_state, "d5_pp": round(d5_pp, 3), "d20_pp": round(d20_pp, 3),
        "resid_5d": round(ex_ret_5d * 0.8, 2), "ex_ret_5d": round(ex_ret_5d, 2), "ex_ret_10d": round(ex_ret_10d, 2),
        "dd_20h": round(dd_20h, 2), "flow_ratio_5d": round(0.08 if flow_main_wan >= 0 else -0.05, 4),
        "flow_main_wan": round(flow_main_wan, 1), "zt_cnt": zt_cnt, "zt_cnt_5d": zt_cnt_5d,
        "amv_breadth": round(min(0.95, breadth + 0.06), 3), "rel_breadth_5d": round(breadth, 3),
        "ws_5d": round(score / 100.0, 3), "days_in_pool": days_in_pool, "cooldown_left": cooldown_left,
        "n_members": n_members, "lifecycle_stage": lifecycle_stage,
        "lifecycle_cn": LIFECYCLE_META.get(lifecycle_stage, "主升发酵"), "crowd_score": round(crowd_score, 1),
        "crowd_warn": crowd_warn, "is_parasite": is_parasite, "ex_topK_pass": not is_parasite and breadth >= 0.45,
        "ex_topK_breadth": round(breadth, 3), "attr_purity": None, "folded_into_code": folded_into_code,
        "c_type": c_type, "c_type_name": c_type_name, "echelon_health": round(echelon_health, 1),
        "echelon_label": echelon_label, "macro_theme_id": theme_id, "macro_theme_name": theme_name,
    }
    full = {
        **common,
        "n_tier1": len(leaders), "n_tier2": len(core_mids),
        "n_tier1_u40": sum(1 for x in leaders if not x.get("is_micro_cap")),
        "n_tier1_micro": sum(1 for x in leaders if x.get("is_micro_cap")),
        "leaders": _strip_from_sector(leaders), "core_mids": _strip_from_sector(core_mids),
    }
    return full, common


def _count_grades_and_lifecycle(by_code: Dict[str, Dict[str, Any]]) -> Tuple[Dict[str, int], Dict[str, Dict[str, int]], Dict[str, int]]:
    counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0, "total": len(by_code)}
    by_level = {lv: {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0} for lv in ("L2", "L3", "CONCEPT")}
    lc_counts = {k: 0 for k in LIFECYCLE_META}
    for item in by_code.values():
        g, lv, lc = item.get("grade") or "D", item.get("level") or "L2", item.get("lifecycle_stage") or "NON"
        if g in counts:
            counts[g] += 1
        if lv in by_level and g in by_level[lv]:
            by_level[lv][g] += 1
        lc_counts[lc] = lc_counts.get(lc, 0) + 1
    return counts, by_level, lc_counts


def _mk_cluster(cluster_id: str, secs: List[Dict[str, Any]], theme_id: str, theme_name: str) -> Dict[str, Any]:
    rep = max(secs, key=lambda s: float(s["mainline_score"]))
    return {
        "cluster_id": cluster_id, "rep_code": rep["code"], "rep_name": rep["name"], "rep_grade": rep["grade"],
        "rep_badge_key": rep["badge_key"], "rep_score": rep["mainline_score"], "max_score": rep["mainline_score"],
        "rep_pct": rep["pct"], "cluster_size": len(secs), "member_codes": [s["code"] for s in secs],
        "members": [{k: s[k] for k in ("code", "name", "grade", "badge_key", "mainline_score", "pct", "lifecycle_stage", "crowd_score")} for s in secs],
        "macro_theme_id": theme_id, "macro_theme_name": theme_name,
    }


def _mk_stock_summary_item(sec: Dict[str, Any], role: Dict[str, Any], *, is_leader: bool, is_mid: bool, any_broken_c: bool = False) -> Dict[str, Any]:
    return {
        "best_role": role["tier"], "role_label": role["label"], "role_key": role["key"],
        "role_sector_code": sec["code"], "role_sector_name": sec["name"], "role_reason": role["reason"],
        "is_sa_leader": is_leader and sec["grade"] in ("S", "A"), "is_core_mid": is_mid,
        "primary_sector_code": sec["code"], "primary_sector_name": sec["name"], "primary_grade": sec["grade"],
        "primary_state": sec["state"], "primary_label": sec["label"], "primary_key": sec["badge_key"],
        "best_ml_code": sec["code"], "best_ml_name": sec["name"], "best_ml_level": sec["level"],
        "best_ml_grade": sec["grade"], "best_ml_state": sec["state"], "best_ml_label": sec["label"],
        "best_ml_key": sec["badge_key"], "best_ml_score": sec["mainline_score"],
        "any_broken_c": any_broken_c, "broken_c_names": [sec["name"]] if any_broken_c else [],
        "lifecycle_stage": sec["lifecycle_stage"], "crowd_warn": sec["crowd_warn"],
        "is_micro_cap": bool(role.get("is_micro_cap")),
        "macro_theme_id": sec["macro_theme_id"], "macro_theme_name": sec["macro_theme_name"],
    }


def _build_demo_roles_and_summary(sectors: List[Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, Dict[str, Any]]], Dict[str, Dict[str, Any]]]:
    sector_roles: Dict[str, Dict[str, Dict[str, Any]]] = {}
    stock_summary: Dict[str, Dict[str, Any]] = {}
    for sec in sectors:
        rmap: Dict[str, Dict[str, Any]] = {}
        for x in sec.get("leaders") or []:
            c6, is_mic = x["code6"], bool(x.get("is_micro_cap"))
            rmap[c6] = {
                "tier": "TIER1_UP_LEADER", "label": "龙头(微)" if is_mic else "龙头", "key": "leader",
                "reason": (f"<40亿微盘警示龙（15日{x['zt_15d']}板，联动ew20={x['leader_ew20']:.2f}）" if is_mic else f"U40主龙（15日{x['zt_15d']}板，联动ew20={x['leader_ew20']:.2f}）"),
                "streak_15d": int(x["streak"]), "zt_15d": int(x["zt_15d"]), "rel_w_pct": 0.0,
                "leader_ew20": float(x["leader_ew20"]), "is_micro_cap": is_mic,
            }
            stock_summary.setdefault(c6, _mk_stock_summary_item(sec, rmap[c6], is_leader=True, is_mid=False))
        for x in sec.get("core_mids") or []:
            c6 = x["code6"]
            if c6 in rmap:
                continue
            rmap[c6] = {
                "tier": "TIER2_WEIGHT_LEADER", "label": "中军", "key": "core",
                "reason": f"容量趋势中军（板块占比{x['rel_w_pct']:.2f}%，MA20乖离{x['bias_ma20']:.1f}%）",
                "streak_15d": 0, "zt_15d": 0, "rel_w_pct": float(x["rel_w_pct"]),
                "leader_ew20": float(x["leader_ew20"]), "is_micro_cap": False,
            }
            stock_summary.setdefault(c6, _mk_stock_summary_item(sec, rmap[c6], is_leader=False, is_mid=True))
        if rmap:
            sector_roles[sec["code"]] = rmap

    if "600901" in stock_summary:
        stock_summary["600901"]["true_cluster"] = {"code": "88D501.TI", "name": "示例概念·具身智能", "ew20": 0.78, "c60": 0.64, "cohit": 0.72, "is_implicit": True}
    if sectors:
        stock_summary["600999"] = _mk_stock_summary_item(
            sectors[0], {"tier": "TIER3_WEAK_LAGGARD", "label": "弱", "key": "weak", "reason": "DEMO：弱势掉队（跌破MA20且AMV非多头）", "is_micro_cap": False},
            is_leader=False, is_mid=False,
        )
    return sector_roles, stock_summary


def build_demo_payload(asof: Optional[str] = None, seed: int = 20261211, scenario: str = "mixed") -> Dict[str, Any]:
    """生成 100% 契约对齐的 0AMV 主线雷达 v3 DEMO 快照（零外部依赖）。"""
    day, rng, now_str = normalize_date(asof), random.Random(seed), datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    scn = str(scenario or "mixed").strip().lower()
    if scn not in ("mixed", "bear"):
        raise ValueError(f"不支持的 scenario={scenario!r}（可选 mixed / bear）")
    if scn == "bear":
        return _build_bear_demo(day, rng, now_str)

    th1_u40 = [_mk_leader("600901", "示例装备龙一", 3, 4, 34.5, _j(rng, 6.2), 0.78, False, "示例行业·自动化设备"), _mk_leader("300901", "示例传感龙二", 1, 2, 24.8, _j(rng, 4.4), 0.71, False, "示例概念·具身智能")]
    th1_micro = [_mk_leader("002901", "示例微盘龙01", 2, 3, 29.1, _j(rng, 9.9, 0.1), 0.63, True, "示例细分·工业控制")]
    th1_mids = [_mk_mid("601901", "示例装备中军", 14.6, 16.2, _j(rng, 2.6), 0.74, 4.1, "示例行业·自动化设备"), _mk_mid("603901", "示例工控中军", 9.8, 13.4, _j(rng, 1.9), 0.69, 3.2, "示例细分·工业控制")]
    th2_u40 = [_mk_leader("300902", "示例光联龙一", 1, 2, 18.6, _j(rng, 5.1), 0.72, False, "示例行业·通信设备")]
    th2_micro = [_mk_leader("002902", "示例微盘龙02", 2, 2, 21.4, _j(rng, 7.8), 0.58, True, "示例细分·高速光模块")]
    th2_mids = [_mk_mid("601902", "示例算力中军", 12.1, 11.5, _j(rng, 2.1), 0.66, 2.7, "示例行业·通信设备")]
    th3_u40 = [_mk_leader("600903", "示例储能龙一", 4, 5, 42.3, _j(rng, 4.8), 0.79, False, "示例行业·储能变流"), _mk_leader("300903", "示例快充龙二", 2, 3, 31.0, _j(rng, 3.5), 0.70, False, "示例概念·固态电池")]
    th3_micro = [_mk_leader("002903", "示例微盘龙03", 3, 4, 38.2, _j(rng, 10.0, 0.05), 0.61, True, "示例概念·固态电池")]
    th3_mids = [_mk_mid("601903", "示例能源中军", 16.4, 21.7, _j(rng, 2.9), 0.76, 6.8, "示例行业·储能变流")]
    th4_u40 = [_mk_leader("600904", "示例医药龙一", 0, 1, 14.2, _j(rng, -1.1), 0.64, False, "示例行业·创新药械")]
    th4_mids = [_mk_mid("601904", "示例药械中军", 11.3, 9.4, _j(rng, -0.6), 0.62, 1.5, "示例行业·创新药械")]

    # (code, name, lv, l1, g, st, lbl, bk, reason, sc, pct, amv, d5, d20, ex5, ex10, dd, flw, zt, zt5, br, dip, cd, nm, lc, crd, cw, ech, elbl, tid, tnm, ldrs, mids, extra)
    rows_spec = [
        ("88D101.TI", "示例行业·自动化设备", "L2", "示例机械", "S", "MAIN_ACCEL", "主升", "accel", "DEMO：S级主升发酵，广度与资金连续走强", _j(rng, 91.4, 0.5), _j(rng, 3.15), "多", 0.42, 0.95, 4.8, 7.9, -0.8, 48500.0, 4, 11, 0.72, 6, 0, 48, "MAIN_UP", 52.4, False, 88.5, "梯队齐涨", "TH_01", "示例赛道·智能装备", th1_u40 + th1_micro, th1_mids, {}),
        ("88D401.TI", "示例细分·工业控制", "L3", "示例机械", "S", "MAIN_ACCEL", "主升", "accel", "DEMO：L3细分主升，梯队完整", _j(rng, 88.7, 0.5), _j(rng, 2.95), "多", 0.31, 0.74, 4.3, 7.1, -1.1, 26400.0, 3, 8, 0.69, 5, 0, 26, "MAIN_UP", 50.1, False, 86.0, "梯队齐涨", "TH_01", "示例赛道·智能装备", th1_micro, th1_mids[1:], {}),
        ("88D501.TI", "示例概念·具身智能", "CONCEPT", "题材", "S", "MAIN_ACCEL", "主升", "accel", "DEMO：簇代表概念，去头广度达标", _j(rng, 90.2, 0.5), _j(rng, 3.40), "多", 0.39, 0.88, 5.1, 8.3, -0.6, 39200.0, 4, 10, 0.71, 5, 0, 42, "MAIN_UP", 54.0, False, 87.0, "梯队齐涨", "TH_01", "示例赛道·智能装备", th1_u40[1:], th1_mids[:1], {}),
        ("88D502.TI", "示例概念·机器视觉", "CONCEPT", "题材", "A", "MAIN_ACCEL", "主升", "accel", "DEMO：同源概念簇成员（演示去重折叠）", _j(rng, 83.6, 0.5), _j(rng, 2.55), "多", 0.22, 0.51, 3.7, 6.0, -1.4, 19800.0, 2, 6, 0.65, 4, 0, 35, "MAIN_UP", 48.5, False, 79.0, "梯队齐涨", "TH_01", "示例赛道·智能装备", th1_u40[1:], th1_mids[1:], {}),
        ("88D102.TI", "示例行业·通信设备", "L2", "示例通信", "A", "WATCH", "起势", "watch", "DEMO：A级起势萌芽，份额初现正迁移", _j(rng, 78.9, 0.5), _j(rng, 2.15), "多", 0.19, 0.33, 3.2, 4.4, -1.9, 22100.0, 2, 5, 0.63, 2, 0, 52, "EMERGING", 38.6, False, 76.2, "中军带队", "TH_02", "示例赛道·算力光联", th2_u40, th2_mids, {}),
        ("88D402.TI", "示例细分·高速光模块", "L3", "示例通信", "A", "WATCH", "起势", "watch", "DEMO：L3细分起势萌芽", _j(rng, 77.4, 0.5), _j(rng, 2.40), "多", 0.15, 0.28, 3.0, 4.1, -2.1, 15200.0, 1, 4, 0.61, 2, 0, 20, "EMERGING", 36.8, False, 74.0, "龙头独行", "TH_02", "示例赛道·算力光联", th2_micro, th2_mids, {}),
        ("88D503.TI", "示例概念·算力网络", "CONCEPT", "题材", "A", "WATCH", "起势", "watch", "DEMO：概念层起势萌芽", _j(rng, 76.1, 0.5), _j(rng, 1.95), "多", 0.17, 0.25, 2.8, 3.9, -2.4, 14100.0, 1, 3, 0.58, 1, 0, 44, "EMERGING", 34.2, False, 71.5, "中军带队", "TH_02", "示例赛道·算力光联", th2_u40, th2_mids, {}),
        ("88D103.TI", "示例行业·储能变流", "L2", "示例新能源", "S", "MAIN_ACCEL", "拥挤", "accel", "DEMO：S级高位拥挤预警，切忌盲目追高", _j(rng, 87.3, 0.5), _j(rng, 3.85), "多", 0.46, 1.12, 5.6, 9.4, -0.5, 51200.0, 5, 13, 0.68, 8, 0, 39, "CROWDED_WARN", 84.2, True, 91.0, "梯队齐涨", "TH_03", "示例赛道·绿色能源", th3_u40[:1], th3_mids, {}),
        ("88D403.TI", "示例细分·高压快充", "L3", "示例新能源", "A", "MAIN_ACCEL", "拥挤", "accel", "DEMO：细分方向拥挤分偏高", _j(rng, 81.2, 0.5), _j(rng, 3.10), "多", 0.25, 0.64, 4.1, 7.5, -0.9, 21900.0, 2, 7, 0.62, 7, 0, 24, "CROWDED_WARN", 81.6, True, 82.4, "梯队齐涨", "TH_03", "示例赛道·绿色能源", th3_u40[1:], th3_mids, {}),
        ("88D504.TI", "示例概念·固态电池", "CONCEPT", "题材", "S", "MAIN_ACCEL", "拥挤", "accel", "DEMO：热点概念高位拥挤预警（簇代表）", _j(rng, 85.9, 0.5), _j(rng, 3.62), "多", 0.38, 0.99, 5.2, 8.9, -0.7, 41800.0, 4, 11, 0.66, 8, 0, 46, "CROWDED_WARN", 86.0, True, 89.0, "梯队齐涨", "TH_03", "示例赛道·绿色能源", th3_u40[1:] + th3_micro, th3_mids, {}),
        ("88D505.TI", "示例概念·新型储能", "CONCEPT", "题材", "B", "MAIN_ACCEL", "拥挤", "accel", "DEMO：同源簇成员（演示折叠）", _j(rng, 75.2, 0.5), _j(rng, 2.25), "多", 0.14, 0.45, 3.1, 5.5, -1.5, 13500.0, 1, 4, 0.56, 6, 0, 40, "CROWDED_WARN", 79.5, True, 75.0, "中军带队", "TH_03", "示例赛道·绿色能源", th3_micro, th3_mids, {}),
        ("88D104.TI", "示例行业·创新药械", "L2", "示例医药", "B", "PULLBACK", "回调", "pullback", "DEMO：B级良性缩量回调，中军未破位", _j(rng, 68.4, 0.5), _j(rng, -0.85), "多", 0.06, 0.22, 1.4, 3.1, -3.2, -4200.0, 0, 2, 0.51, 4, 0, 54, "BENIGN_PULLBACK", 44.0, False, 68.0, "缩量蓄势", "TH_04", "示例赛道·生物医药", th4_u40, th4_mids, {}),
        ("88D404.TI", "示例细分·分子诊断", "L3", "示例医药", "B", "PULLBACK", "回调", "pullback", "DEMO：L3细分良性回调", _j(rng, 65.1, 0.5), _j(rng, -0.62), "多", 0.03, 0.16, 1.1, 2.4, -3.6, -1800.0, 0, 1, 0.49, 3, 0, 19, "BENIGN_PULLBACK", 41.5, False, 65.0, "缩量蓄势", "TH_04", "示例赛道·生物医药", [], th4_mids, {}),
        ("88D506.TI", "示例概念·合成生物", "CONCEPT", "题材", "B", "PULLBACK", "回调", "pullback", "DEMO：概念层良性回调", _j(rng, 64.5, 0.5), _j(rng, -0.74), "多", 0.04, 0.15, 0.9, 2.1, -3.8, -2100.0, 0, 1, 0.47, 3, 0, 31, "BENIGN_PULLBACK", 40.2, False, 64.0, "缩量蓄势", "TH_04", "示例赛道·生物医药", th4_u40, [], {}),
        ("88D105.TI", "示例行业·退潮煤炭", "L2", "示例周期", "C", "BROKEN", "走坏", "broken", "DEMO：精准避坑C，跌破均线且资金连续净流出", _j(rng, 28.5, 0.5), _j(rng, -2.65), "空", -0.38, -0.81, -4.9, -7.8, -11.4, -34500.0, 0, 0, 0.21, 0, 3, 32, "TRUE_BROKEN", 22.0, False, 18.0, "无梯队", "", "", [], [], {"c_type": 1, "c_type_name": "趋势破位型C"}),
        ("88D507.TI", "示例概念·退潮旧题材", "CONCEPT", "题材", "C", "BROKEN", "走坏", "broken", "DEMO：精准避坑C，冲高派发后广度坍塌", _j(rng, 24.1, 0.5), _j(rng, -3.10), "空", -0.42, -0.92, -5.6, -9.1, -13.2, -28900.0, 0, 0, 0.18, 0, 4, 29, "TRUE_BROKEN", 25.0, False, 12.0, "无梯队", "", "", [], [], {"c_type": 2, "c_type_name": "冲高派发型C"}),
    ]
    extra_spec = [
        ("88D508.TI", "示例寄生概念·外延题材甲", "CONCEPT", "题材", "D", "NON", "寄生", "watch", "DEMO：被反寄生折叠进示例概念·具身智能", 41.0, 1.05, "多", 0.01, 0.05, 0.4, 0.9, -4.0, 1200.0, 0, 1, 0.28, 0, 0, 30, "NON", 31.0, False, 0.0, "无梯队", "TH_01", "示例赛道·智能装备", [], [], {"is_parasite": True, "folded_into_code": "88D501.TI"}),
        ("88D106.TI", "示例行业·平淡基建", "L2", "示例周期", "D", "NON", "平淡", "watch", "DEMO：被动退潮D，不在活跃主线池", 38.2, -0.35, "空", -0.05, -0.12, -0.8, -1.5, -5.6, -3500.0, 0, 0, 0.35, 0, 0, 41, "PASSIVE_FADED_D", 28.0, False, 20.0, "无梯队", "", "", [], [], {}),
    ]
    _keys = ("code", "name", "level", "l1", "grade", "state", "label", "badge_key", "reason", "score", "pct", "amv_state", "d5_pp", "d20_pp", "ex_ret_5d", "ex_ret_10d", "dd_20h", "flow_main_wan", "zt_cnt", "zt_cnt_5d", "breadth", "days_in_pool", "cooldown_left", "n_members", "lifecycle_stage", "crowd_score", "crowd_warn", "echelon_health", "echelon_label", "theme_id", "theme_name", "leaders", "core_mids")

    sectors, by_code, sec_by_code = [], {}, {}
    for row in rows_spec:
        full, compact = _mk_sector_record(**dict(zip(_keys, row[:-1])), **row[-1])
        sectors.append(full); by_code[compact["code"]] = compact; sec_by_code[compact["code"]] = full
    for row in extra_spec:
        _, compact = _mk_sector_record(**dict(zip(_keys, row[:-1])), **row[-1])
        by_code[compact["code"]] = compact

    theme_defs = [
        ("TH_01", 1, "示例赛道·智能装备", "示例概念·具身智能", "示例行业·自动化设备", "S", "MAIN_UP", "主升发酵", 4, 52.4, False, 88.5, "梯队齐涨", 0.72, 5.9, 4.7, ["88D101.TI"], ["88D401.TI"], ["88D501.TI", "88D502.TI"], ["示例寄生概念·外延题材甲", "示例寄生概念·外延题材乙"], th1_u40, th1_micro, th1_mids),
        ("TH_02", 2, "示例赛道·算力光联", "示例概念·算力网络", "示例行业·通信设备", "A", "EMERGING", "起势萌芽", 3, 38.6, False, 76.2, "中军带队", 0.63, 4.1, 3.0, ["88D102.TI"], ["88D402.TI"], ["88D503.TI"], ["示例寄生概念·云边协同"], th2_u40, th2_micro, th2_mids),
        ("TH_03", 3, "示例赛道·绿色能源", "示例概念·固态电池", "示例行业·储能变流", "S", "CROWDED_WARN", "高位拥挤预警", 4, 84.2, True, 91.0, "梯队齐涨", 0.68, 6.4, 5.0, ["88D103.TI"], ["88D403.TI"], ["88D504.TI", "88D505.TI"], ["示例寄生概念·电化学延伸"], th3_u40, th3_micro, th3_mids),
        ("TH_04", 4, "示例赛道·生物医药", "示例概念·合成生物", "示例行业·创新药械", "B", "BENIGN_PULLBACK", "良性回调", 3, 44.0, False, 68.0, "缩量蓄势", 0.51, 2.3, 1.1, ["88D104.TI"], ["88D404.TI"], ["88D506.TI"], [], th4_u40, [], th4_mids),
    ]
    macro_themes = [
        {
            "theme_id": tid, "rank": rk, "theme_name": tnm, "mother_concept": mc, "core_l2": cl2,
            "theme_grade": tg, "theme_score": round(sec_by_code[l2c[0]]["mainline_score"], 1),
            "theme_pct": round((sec_by_code[l2c[0]]["pct"] + sec_by_code[l3c[0]]["pct"] + sec_by_code[cc[0]]["pct"]) / 3.0, 2),
            "lifecycle_stage": lc, "lifecycle_cn": lccn, "lifecycle_counts": {lc: nsec},
            "crowd_score": crd, "crowd_warn": cw, "echelon_health": ech, "echelon_label": elbl,
            "ex_topK_breadth": br, "top3_ret_5d": t3r, "top3_ex_ret_5d": t3ex, "n_sectors": nsec,
            "l2_sectors": [_mk_sub_chip(sec_by_code[c]) for c in l2c],
            "l3_sectors": [_mk_sub_chip(sec_by_code[c]) for c in l3c],
            "core_concepts": [_mk_sub_chip(sec_by_code[c]) for c in cc],
            "folded_parasite_concepts": fp, "u40_leaders": u40, "micro_cap_leaders": mic, "core_mids": mids,
        }
        for tid, rk, tnm, mc, cl2, tg, lc, lccn, nsec, crd, cw, ech, elbl, br, t3r, t3ex, l2c, l3c, cc, fp, u40, mic, mids in theme_defs
    ]

    concept_clusters = [
        _mk_cluster(f"CL_{cc[0]}", [sec_by_code[c] for c in cc], tid, tnm)
        for tid, _, tnm, *_, cc, _, _, _, _ in theme_defs
    ]
    concept_to_cluster = {m["code"]: cl["cluster_id"] for cl in concept_clusters for m in cl["members"]}
    sector_roles, stock_summary = _build_demo_roles_and_summary(sectors)
    counts, by_level, lc_counts = _count_grades_and_lifecycle(by_code)
    parasite_n = sum(len(th["folded_parasite_concepts"]) for th in macro_themes)

    return {
        "meta": {
            "schema_version": SCHEMA_VERSION, "document_type": DOCUMENT_TYPE, "v3_engine_version": DEMO_ENGINE_VERSION,
            "demo": True, "mode": "demo", "generated_at": now_str, "asof": day,
            "amv_regime": {"state": "空", "asof": day, "amv": 141280.5, "ma10": 143910.2, "pct": 0.86},
            "mkt_state3": "转换", "counts": counts, "by_level_counts": by_level, "lifecycle_counts": lc_counts,
            "macro_theme_count": len(macro_themes), "parasite_blocked_concepts": parasite_n, "caliber": DEMO_CALIBER,
            "concept_cluster_stats": {"method": "DEMO_Concept_Cluster_v3", "n_concepts": len(concept_to_cluster), "n_clusters": len(concept_clusters), "n_macro_themes": len(macro_themes), "n_parasite_blocked": parasite_n},
            "warnings": ["当前产物为 --demo 合成样例数据，非真实市场行情"],
        },
        "macro_themes": macro_themes, "sectors": sectors, "by_code": by_code,
        "sector_roles": sector_roles, "stock_summary": stock_summary,
        "concept_clusters": concept_clusters, "concept_to_cluster": concept_to_cluster,
    }


def _build_bear_demo(day: str, rng: random.Random, now_str: str) -> Dict[str, Any]:
    full, compact = _mk_sector_record(
        code="88D105.TI", name="示例行业·退潮煤炭", level="L2", l1="示例周期", grade="C",
        state="BROKEN", label="走坏", badge_key="broken", reason="DEMO：空头防御日，趋势破位触发精准避坑C",
        score=_j(rng, 25.0, 0.5), pct=_j(rng, -2.9), amv_state="空", d5_pp=-0.41, d20_pp=-0.90,
        ex_ret_5d=-5.2, ex_ret_10d=-8.5, dd_20h=-12.0, flow_main_wan=-38000.0, zt_cnt=0, zt_cnt_5d=0,
        breadth=0.19, days_in_pool=0, cooldown_left=4, n_members=32, lifecycle_stage="TRUE_BROKEN",
        crowd_score=20.0, crowd_warn=False, echelon_health=10.0, echelon_label="无梯队",
        theme_id="", theme_name="", leaders=[], core_mids=[], c_type=1, c_type_name="趋势破位型C",
    )
    by_code = {compact["code"]: compact}
    counts, by_level, lc_counts = _count_grades_and_lifecycle(by_code)
    return {
        "meta": {
            "schema_version": SCHEMA_VERSION, "document_type": DOCUMENT_TYPE, "v3_engine_version": DEMO_ENGINE_VERSION,
            "demo": True, "mode": "demo", "scenario": "bear", "generated_at": now_str, "asof": day,
            "amv_regime": {"state": "空", "asof": day, "amv": 124500.0, "ma10": 134200.0, "pct": -1.85},
            "mkt_state3": "空", "counts": counts, "by_level_counts": by_level, "lifecycle_counts": lc_counts,
            "macro_theme_count": 0, "parasite_blocked_concepts": 0, "caliber": DEMO_CALIBER + "（空头防御日演示）",
            "concept_cluster_stats": {"method": "DEMO_Concept_Cluster_v3", "n_concepts": 0, "n_clusters": 0, "n_macro_themes": 0, "n_parasite_blocked": 0},
            "warnings": ["当前产物为 --demo 空头防御日合成样例，非真实市场行情"],
        },
        "macro_themes": [], "sectors": [full], "by_code": by_code,
        "sector_roles": {}, "stock_summary": {}, "concept_clusters": [], "concept_to_cluster": {},
    }
