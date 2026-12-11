# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 · 零外部依赖 DEMO 样例生成器（纯标准库）。

职责
    在没有任何本地数据库或私有计算模块的情况下，一键生成与
    `app/plugins/sector/mainline.py`、`frontend/mainline_v3.js`、
    `frontend/mainline_view.js` 及 `frontend/detail.js` 100% 契约对齐的
    `amv_mainline_v3_latest.json` 演示快照。

设计初心
    1. 全部代码与数值均为脱敏合成的 DEMO 数据（前缀 `88D*` / `示例赛道` / `示例个股`），
       不含任何私有策略精调阈值，也不映射真实实盘持仓或推荐标的；
    2. 全覆盖展示面：常态混合日覆盖五段生命周期（起势 / 主升 / 回调 / 拥挤预警 / 精准避坑C）、
       三档个股角色（U40 主龙 / <40亿微盘警示 / 容量中军）以及弱势掉队、隐式真簇 `true_cluster`、
       同源概念簇折叠与寄生概念拦截；空头防御日覆盖 `mkt_state3="空"` 零赛道自动收口态；
    3. 同一个 `--seed` 与 `--date` 产出的结构与数值确定可复现，便于 UI 联调与回归测试。

上下游
    上游：mainline_engine.py `--demo`（或测试直接调用 `build_demo_payload`）。
    下游：contract.validate_v3_payload、sector/mainline.py、frontend/mainline_v3.js。
"""
from __future__ import annotations

import random
from datetime import date as _date
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from .contract import DOCUMENT_TYPE, LIFECYCLE_META, SCHEMA_VERSION

DEMO_ENGINE_VERSION = "ml_v3_demo_1.0"
DEMO_CALIBER = (
    "DEMO 演示数据（非真实行情，不含私有精调参数，仅用于 0AMV 主线雷达 v3 界面与契约演示）"
)


def default_weekday() -> str:
    """默认目标日：最近一个工作日（演示用途，不做节假日表）。"""
    d = _date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def normalize_date(raw: Optional[str]) -> str:
    """将 YYYY-MM-DD / YYYYMMDD 规整为 YYYY-MM-DD。"""
    if not raw:
        return default_weekday()
    digits = str(raw).strip().replace("-", "")
    if len(digits) != 8 or not digits.isdigit():
        raise ValueError(f"日期格式非法：{raw!r}（需要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"


def _j(rng: random.Random, val: float, span: float = 0.3, ndigits: int = 2) -> float:
    return round(val + rng.uniform(-span, span), ndigits)


def _mk_leader(
    code6: str,
    name: str,
    streak: int,
    zt_15d: int,
    ret_15d: float,
    pct: float,
    ew20: float,
    is_micro_cap: bool,
    from_sector: str,
) -> Dict[str, Any]:
    return {
        "code6": code6,
        "name": name,
        "streak": streak,
        "zt_15d": zt_15d,
        "ret_15d": ret_15d,
        "pct": pct,
        "leader_ew20": ew20,
        "is_micro_cap": is_micro_cap,
        "from_sector": from_sector,
    }


def _mk_mid(
    code6: str,
    name: str,
    rel_w_pct: float,
    ret_15d: float,
    pct: float,
    ew20: float,
    bias_ma20: float,
    from_sector: str,
) -> Dict[str, Any]:
    return {
        "code6": code6,
        "name": name,
        "rel_w_pct": rel_w_pct,
        "ret_15d": ret_15d,
        "pct": pct,
        "leader_ew20": ew20,
        "bias_ma20": bias_ma20,
        "from_sector": from_sector,
    }


def _strip_from_sector(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{k: v for k, v in it.items() if k != "from_sector"} for it in items]


def _mk_sub_chip(sec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "code": sec["code"],
        "name": sec["name"],
        "grade": sec["grade"],
        "score": sec["mainline_score"],
        "pct": sec["pct"],
        "lifecycle": sec["lifecycle_stage"],
        "crowd_score": sec["crowd_score"],
        "ex_topK_breadth": sec["ex_topK_breadth"],
        "ex_ret_5d": sec["ex_ret_5d"],
    }


def _mk_sector_record(
    *,
    code: str,
    name: str,
    level: str,
    l1: str,
    grade: str,
    state: str,
    label: str,
    badge_key: str,
    reason: str,
    score: float,
    pct: float,
    amv_state: str,
    d5_pp: float,
    d20_pp: float,
    ex_ret_5d: float,
    ex_ret_10d: float,
    dd_20h: float,
    flow_main_wan: float,
    zt_cnt: int,
    zt_cnt_5d: int,
    breadth: float,
    days_in_pool: int,
    cooldown_left: int,
    n_members: int,
    lifecycle_stage: str,
    crowd_score: float,
    crowd_warn: bool,
    echelon_health: float,
    echelon_label: str,
    theme_id: str,
    theme_name: str,
    leaders: List[Dict[str, Any]],
    core_mids: List[Dict[str, Any]],
    is_parasite: bool = False,
    folded_into_code: str = "",
    c_type: int = 0,
    c_type_name: str = "",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    n_u40 = sum(1 for x in leaders if not x.get("is_micro_cap"))
    n_micro = sum(1 for x in leaders if x.get("is_micro_cap"))
    common: Dict[str, Any] = {
        "code": code,
        "name": name,
        "level": level,
        "l1": l1,
        "grade": grade,
        "state": state,
        "label": label,
        "badge_key": badge_key,
        "reason": reason,
        "mainline_score": round(score, 2),
        "pct": round(pct, 2),
        "amv_state": amv_state,
        "d5_pp": round(d5_pp, 3),
        "d20_pp": round(d20_pp, 3),
        "resid_5d": round(ex_ret_5d * 0.8, 2),
        "ex_ret_5d": round(ex_ret_5d, 2),
        "ex_ret_10d": round(ex_ret_10d, 2),
        "dd_20h": round(dd_20h, 2),
        "flow_ratio_5d": round(0.08 if flow_main_wan >= 0 else -0.05, 4),
        "flow_main_wan": round(flow_main_wan, 1),
        "zt_cnt": zt_cnt,
        "zt_cnt_5d": zt_cnt_5d,
        "amv_breadth": round(min(0.95, breadth + 0.06), 3),
        "rel_breadth_5d": round(breadth, 3),
        "ws_5d": round(score / 100.0, 3),
        "days_in_pool": days_in_pool,
        "cooldown_left": cooldown_left,
        "n_members": n_members,
        "lifecycle_stage": lifecycle_stage,
        "lifecycle_cn": LIFECYCLE_META.get(lifecycle_stage, "主升发酵"),
        "crowd_score": round(crowd_score, 1),
        "crowd_warn": crowd_warn,
        "is_parasite": is_parasite,
        "ex_topK_pass": not is_parasite and breadth >= 0.45,
        "ex_topK_breadth": round(breadth, 3),
        "attr_purity": None,
        "folded_into_code": folded_into_code,
        "c_type": c_type,
        "c_type_name": c_type_name,
        "echelon_health": round(echelon_health, 1),
        "echelon_label": echelon_label,
        "macro_theme_id": theme_id,
        "macro_theme_name": theme_name,
    }
    full = dict(common)
    full.update({
        "n_tier1": len(leaders),
        "n_tier2": len(core_mids),
        "n_tier1_u40": n_u40,
        "n_tier1_micro": n_micro,
        "leaders": _strip_from_sector(leaders),
        "core_mids": _strip_from_sector(core_mids),
    })
    return full, common


def _count_grades_and_lifecycle(
    by_code: Dict[str, Dict[str, Any]],
) -> Tuple[Dict[str, int], Dict[str, Dict[str, int]], Dict[str, int]]:
    counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0, "total": len(by_code)}
    by_level: Dict[str, Dict[str, int]] = {
        lv: {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
        for lv in ("L2", "L3", "CONCEPT")
    }
    lc_counts = {k: 0 for k in LIFECYCLE_META}
    for item in by_code.values():
        g = item.get("grade") or "D"
        lv = item.get("level") or "L2"
        lc = item.get("lifecycle_stage") or "NON"
        if g in counts:
            counts[g] += 1
        if lv in by_level and g in by_level[lv]:
            by_level[lv][g] += 1
        lc_counts[lc] = lc_counts.get(lc, 0) + 1
    return counts, by_level, lc_counts


def build_demo_payload(
    asof: Optional[str] = None,
    seed: int = 20261211,
    scenario: str = "mixed",
) -> Dict[str, Any]:
    """生成 100% 契约对齐的 0AMV 主线雷达 v3 DEMO 快照（零外部依赖）。"""
    day = normalize_date(asof)
    rng = random.Random(seed)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    scn = str(scenario or "mixed").strip().lower()
    if scn not in ("mixed", "bear"):
        raise ValueError(f"不支持的 scenario={scenario!r}（可选 mixed / bear）")

    if scn == "bear":
        return _build_bear_demo(day, rng, now_str)

    # ---------------------------------------------------------------- 常态混合场景：覆盖 5 段周期 + 3 种角色 + 簇折叠 + 弱势/隐式簇
    th1_u40 = [
        _mk_leader("600901", "示例装备龙一", 3, 4, 34.5, _j(rng, 6.2), 0.78, False, "示例行业·自动化设备"),
        _mk_leader("300901", "示例传感龙二", 1, 2, 24.8, _j(rng, 4.4), 0.71, False, "示例概念·具身智能"),
    ]
    th1_micro = [
        _mk_leader("002901", "示例微盘龙01", 2, 3, 29.1, _j(rng, 9.9, 0.1), 0.63, True, "示例细分·工业控制"),
    ]
    th1_mids = [
        _mk_mid("601901", "示例装备中军", 14.6, 16.2, _j(rng, 2.6), 0.74, 4.1, "示例行业·自动化设备"),
        _mk_mid("603901", "示例工控中军", 9.8, 13.4, _j(rng, 1.9), 0.69, 3.2, "示例细分·工业控制"),
    ]

    th2_u40 = [
        _mk_leader("300902", "示例光联龙一", 1, 2, 18.6, _j(rng, 5.1), 0.72, False, "示例行业·通信设备"),
    ]
    th2_micro = [
        _mk_leader("002902", "示例微盘龙02", 2, 2, 21.4, _j(rng, 7.8), 0.58, True, "示例细分·高速光模块"),
    ]
    th2_mids = [
        _mk_mid("601902", "示例算力中军", 12.1, 11.5, _j(rng, 2.1), 0.66, 2.7, "示例行业·通信设备"),
    ]

    th3_u40 = [
        _mk_leader("600903", "示例储能龙一", 4, 5, 42.3, _j(rng, 4.8), 0.79, False, "示例行业·储能变流"),
        _mk_leader("300903", "示例快充龙二", 2, 3, 31.0, _j(rng, 3.5), 0.70, False, "示例概念·固态电池"),
    ]
    th3_micro = [
        _mk_leader("002903", "示例微盘龙03", 3, 4, 38.2, _j(rng, 10.0, 0.05), 0.61, True, "示例概念·固态电池"),
    ]
    th3_mids = [
        _mk_mid("601903", "示例能源中军", 16.4, 21.7, _j(rng, 2.9), 0.76, 6.8, "示例行业·储能变流"),
    ]

    th4_u40 = [
        _mk_leader("600904", "示例医药龙一", 0, 1, 14.2, _j(rng, -1.1), 0.64, False, "示例行业·创新药械"),
    ]
    th4_mids = [
        _mk_mid("601904", "示例药械中军", 11.3, 9.4, _j(rng, -0.6), 0.62, 1.5, "示例行业·创新药械"),
    ]

    sector_specs = [
        # TH_01: 主升发酵 (MAIN_UP)
        dict(code="88D101.TI", name="示例行业·自动化设备", level="L2", l1="示例机械", grade="S",
             state="MAIN_ACCEL", label="主升", badge_key="accel",
             reason="DEMO：S级主升发酵，广度与资金连续走强",
             score=_j(rng, 91.4, 0.5), pct=_j(rng, 3.15), amv_state="多",
             d5_pp=0.42, d20_pp=0.95, ex_ret_5d=4.8, ex_ret_10d=7.9, dd_20h=-0.8,
             flow_main_wan=48500.0, zt_cnt=4, zt_cnt_5d=11, breadth=0.72, days_in_pool=6,
             cooldown_left=0, n_members=48, lifecycle_stage="MAIN_UP", crowd_score=52.4,
             crowd_warn=False, echelon_health=88.5, echelon_label="梯队齐涨",
             theme_id="TH_01", theme_name="示例赛道·智能装备",
             leaders=th1_u40 + th1_micro, core_mids=th1_mids),
        dict(code="88D401.TI", name="示例细分·工业控制", level="L3", l1="示例机械", grade="S",
             state="MAIN_ACCEL", label="主升", badge_key="accel",
             reason="DEMO：L3细分主升，梯队完整",
             score=_j(rng, 88.7, 0.5), pct=_j(rng, 2.95), amv_state="多",
             d5_pp=0.31, d20_pp=0.74, ex_ret_5d=4.3, ex_ret_10d=7.1, dd_20h=-1.1,
             flow_main_wan=26400.0, zt_cnt=3, zt_cnt_5d=8, breadth=0.69, days_in_pool=5,
             cooldown_left=0, n_members=26, lifecycle_stage="MAIN_UP", crowd_score=50.1,
             crowd_warn=False, echelon_health=86.0, echelon_label="梯队齐涨",
             theme_id="TH_01", theme_name="示例赛道·智能装备",
             leaders=th1_micro, core_mids=th1_mids[1:]),
        dict(code="88D501.TI", name="示例概念·具身智能", level="CONCEPT", l1="题材", grade="S",
             state="MAIN_ACCEL", label="主升", badge_key="accel",
             reason="DEMO：簇代表概念，去头广度达标",
             score=_j(rng, 90.2, 0.5), pct=_j(rng, 3.40), amv_state="多",
             d5_pp=0.39, d20_pp=0.88, ex_ret_5d=5.1, ex_ret_10d=8.3, dd_20h=-0.6,
             flow_main_wan=39200.0, zt_cnt=4, zt_cnt_5d=10, breadth=0.71, days_in_pool=5,
             cooldown_left=0, n_members=42, lifecycle_stage="MAIN_UP", crowd_score=54.0,
             crowd_warn=False, echelon_health=87.0, echelon_label="梯队齐涨",
             theme_id="TH_01", theme_name="示例赛道·智能装备",
             leaders=th1_u40[1:], core_mids=th1_mids[:1]),
        dict(code="88D502.TI", name="示例概念·机器视觉", level="CONCEPT", l1="题材", grade="A",
             state="MAIN_ACCEL", label="主升", badge_key="accel",
             reason="DEMO：同源概念簇成员（演示去重折叠）",
             score=_j(rng, 83.6, 0.5), pct=_j(rng, 2.55), amv_state="多",
             d5_pp=0.22, d20_pp=0.51, ex_ret_5d=3.7, ex_ret_10d=6.0, dd_20h=-1.4,
             flow_main_wan=19800.0, zt_cnt=2, zt_cnt_5d=6, breadth=0.65, days_in_pool=4,
             cooldown_left=0, n_members=35, lifecycle_stage="MAIN_UP", crowd_score=48.5,
             crowd_warn=False, echelon_health=79.0, echelon_label="梯队齐涨",
             theme_id="TH_01", theme_name="示例赛道·智能装备",
             leaders=th1_u40[1:], core_mids=th1_mids[1:]),

        # TH_02: 起势萌芽 (EMERGING)
        dict(code="88D102.TI", name="示例行业·通信设备", level="L2", l1="示例通信", grade="A",
             state="WATCH", label="起势", badge_key="watch",
             reason="DEMO：A级起势萌芽，份额初现正迁移",
             score=_j(rng, 78.9, 0.5), pct=_j(rng, 2.15), amv_state="多",
             d5_pp=0.19, d20_pp=0.33, ex_ret_5d=3.2, ex_ret_10d=4.4, dd_20h=-1.9,
             flow_main_wan=22100.0, zt_cnt=2, zt_cnt_5d=5, breadth=0.63, days_in_pool=2,
             cooldown_left=0, n_members=52, lifecycle_stage="EMERGING", crowd_score=38.6,
             crowd_warn=False, echelon_health=76.2, echelon_label="中军带队",
             theme_id="TH_02", theme_name="示例赛道·算力光联",
             leaders=th2_u40, core_mids=th2_mids),
        dict(code="88D402.TI", name="示例细分·高速光模块", level="L3", l1="示例通信", grade="A",
             state="WATCH", label="起势", badge_key="watch",
             reason="DEMO：L3细分起势萌芽",
             score=_j(rng, 77.4, 0.5), pct=_j(rng, 2.40), amv_state="多",
             d5_pp=0.15, d20_pp=0.28, ex_ret_5d=3.0, ex_ret_10d=4.1, dd_20h=-2.1,
             flow_main_wan=15200.0, zt_cnt=1, zt_cnt_5d=4, breadth=0.61, days_in_pool=2,
             cooldown_left=0, n_members=20, lifecycle_stage="EMERGING", crowd_score=36.8,
             crowd_warn=False, echelon_health=74.0, echelon_label="龙头独行",
             theme_id="TH_02", theme_name="示例赛道·算力光联",
             leaders=th2_micro, core_mids=th2_mids),
        dict(code="88D503.TI", name="示例概念·算力网络", level="CONCEPT", l1="题材", grade="A",
             state="WATCH", label="起势", badge_key="watch",
             reason="DEMO：概念层起势萌芽",
             score=_j(rng, 76.1, 0.5), pct=_j(rng, 1.95), amv_state="多",
             d5_pp=0.17, d20_pp=0.25, ex_ret_5d=2.8, ex_ret_10d=3.9, dd_20h=-2.4,
             flow_main_wan=14100.0, zt_cnt=1, zt_cnt_5d=3, breadth=0.58, days_in_pool=1,
             cooldown_left=0, n_members=44, lifecycle_stage="EMERGING", crowd_score=34.2,
             crowd_warn=False, echelon_health=71.5, echelon_label="中军带队",
             theme_id="TH_02", theme_name="示例赛道·算力光联",
             leaders=th2_u40, core_mids=th2_mids),

        # TH_03: 高位拥挤预警 (CROWDED_WARN)
        dict(code="88D103.TI", name="示例行业·储能变流", level="L2", l1="示例新能源", grade="S",
             state="MAIN_ACCEL", label="拥挤", badge_key="accel",
             reason="DEMO：S级高位拥挤预警，切忌盲目追高",
             score=_j(rng, 87.3, 0.5), pct=_j(rng, 3.85), amv_state="多",
             d5_pp=0.46, d20_pp=1.12, ex_ret_5d=5.6, ex_ret_10d=9.4, dd_20h=-0.5,
             flow_main_wan=51200.0, zt_cnt=5, zt_cnt_5d=13, breadth=0.68, days_in_pool=8,
             cooldown_left=0, n_members=39, lifecycle_stage="CROWDED_WARN", crowd_score=84.2,
             crowd_warn=True, echelon_health=91.0, echelon_label="梯队齐涨",
             theme_id="TH_03", theme_name="示例赛道·绿色能源",
             leaders=th3_u40[:1], core_mids=th3_mids),
        dict(code="88D403.TI", name="示例细分·高压快充", level="L3", l1="示例新能源", grade="A",
             state="MAIN_ACCEL", label="拥挤", badge_key="accel",
             reason="DEMO：细分方向拥挤分偏高",
             score=_j(rng, 81.2, 0.5), pct=_j(rng, 3.10), amv_state="多",
             d5_pp=0.25, d20_pp=0.64, ex_ret_5d=4.1, ex_ret_10d=7.5, dd_20h=-0.9,
             flow_main_wan=21900.0, zt_cnt=2, zt_cnt_5d=7, breadth=0.62, days_in_pool=7,
             cooldown_left=0, n_members=24, lifecycle_stage="CROWDED_WARN", crowd_score=81.6,
             crowd_warn=True, echelon_health=82.4, echelon_label="梯队齐涨",
             theme_id="TH_03", theme_name="示例赛道·绿色能源",
             leaders=th3_u40[1:], core_mids=th3_mids),
        dict(code="88D504.TI", name="示例概念·固态电池", level="CONCEPT", l1="题材", grade="S",
             state="MAIN_ACCEL", label="拥挤", badge_key="accel",
             reason="DEMO：热点概念高位拥挤预警（簇代表）",
             score=_j(rng, 85.9, 0.5), pct=_j(rng, 3.62), amv_state="多",
             d5_pp=0.38, d20_pp=0.99, ex_ret_5d=5.2, ex_ret_10d=8.9, dd_20h=-0.7,
             flow_main_wan=41800.0, zt_cnt=4, zt_cnt_5d=11, breadth=0.66, days_in_pool=8,
             cooldown_left=0, n_members=46, lifecycle_stage="CROWDED_WARN", crowd_score=86.0,
             crowd_warn=True, echelon_health=89.0, echelon_label="梯队齐涨",
             theme_id="TH_03", theme_name="示例赛道·绿色能源",
             leaders=th3_u40[1:] + th3_micro, core_mids=th3_mids),
        dict(code="88D505.TI", name="示例概念·新型储能", level="CONCEPT", l1="题材", grade="B",
             state="MAIN_ACCEL", label="拥挤", badge_key="accel",
             reason="DEMO：同源簇成员（演示折叠）",
             score=_j(rng, 75.2, 0.5), pct=_j(rng, 2.25), amv_state="多",
             d5_pp=0.14, d20_pp=0.45, ex_ret_5d=3.1, ex_ret_10d=5.5, dd_20h=-1.5,
             flow_main_wan=13500.0, zt_cnt=1, zt_cnt_5d=4, breadth=0.56, days_in_pool=6,
             cooldown_left=0, n_members=40, lifecycle_stage="CROWDED_WARN", crowd_score=79.5,
             crowd_warn=True, echelon_health=75.0, echelon_label="中军带队",
             theme_id="TH_03", theme_name="示例赛道·绿色能源",
             leaders=th3_micro, core_mids=th3_mids),

        # TH_04: 良性回调 (BENIGN_PULLBACK)
        dict(code="88D104.TI", name="示例行业·创新药械", level="L2", l1="示例医药", grade="B",
             state="PULLBACK", label="回调", badge_key="pullback",
             reason="DEMO：B级良性缩量回调，中军未破位",
             score=_j(rng, 68.4, 0.5), pct=_j(rng, -0.85), amv_state="多",
             d5_pp=0.06, d20_pp=0.22, ex_ret_5d=1.4, ex_ret_10d=3.1, dd_20h=-3.2,
             flow_main_wan=-4200.0, zt_cnt=0, zt_cnt_5d=2, breadth=0.51, days_in_pool=4,
             cooldown_left=0, n_members=54, lifecycle_stage="BENIGN_PULLBACK", crowd_score=44.0,
             crowd_warn=False, echelon_health=68.0, echelon_label="缩量蓄势",
             theme_id="TH_04", theme_name="示例赛道·生物医药",
             leaders=th4_u40, core_mids=th4_mids),
        dict(code="88D404.TI", name="示例细分·分子诊断", level="L3", l1="示例医药", grade="B",
             state="PULLBACK", label="回调", badge_key="pullback",
             reason="DEMO：L3细分良性回调",
             score=_j(rng, 65.1, 0.5), pct=_j(rng, -0.62), amv_state="多",
             d5_pp=0.03, d20_pp=0.16, ex_ret_5d=1.1, ex_ret_10d=2.4, dd_20h=-3.6,
             flow_main_wan=-1800.0, zt_cnt=0, zt_cnt_5d=1, breadth=0.49, days_in_pool=3,
             cooldown_left=0, n_members=19, lifecycle_stage="BENIGN_PULLBACK", crowd_score=41.5,
             crowd_warn=False, echelon_health=65.0, echelon_label="缩量蓄势",
             theme_id="TH_04", theme_name="示例赛道·生物医药",
             leaders=[], core_mids=th4_mids),
        dict(code="88D506.TI", name="示例概念·合成生物", level="CONCEPT", l1="题材", grade="B",
             state="PULLBACK", label="回调", badge_key="pullback",
             reason="DEMO：概念层良性回调",
             score=_j(rng, 64.5, 0.5), pct=_j(rng, -0.74), amv_state="多",
             d5_pp=0.04, d20_pp=0.15, ex_ret_5d=0.9, ex_ret_10d=2.1, dd_20h=-3.8,
             flow_main_wan=-2100.0, zt_cnt=0, zt_cnt_5d=1, breadth=0.47, days_in_pool=3,
             cooldown_left=0, n_members=31, lifecycle_stage="BENIGN_PULLBACK", crowd_score=40.2,
             crowd_warn=False, echelon_health=64.0, echelon_label="缩量蓄势",
             theme_id="TH_04", theme_name="示例赛道·生物医药",
             leaders=th4_u40, core_mids=[]),

        # 精准避坑 C (TRUE_BROKEN)
        dict(code="88D105.TI", name="示例行业·退潮煤炭", level="L2", l1="示例周期", grade="C",
             state="BROKEN", label="走坏", badge_key="broken",
             reason="DEMO：精准避坑C，跌破均线且资金连续净流出",
             score=_j(rng, 28.5, 0.5), pct=_j(rng, -2.65), amv_state="空",
             d5_pp=-0.38, d20_pp=-0.81, ex_ret_5d=-4.9, ex_ret_10d=-7.8, dd_20h=-11.4,
             flow_main_wan=-34500.0, zt_cnt=0, zt_cnt_5d=0, breadth=0.21, days_in_pool=0,
             cooldown_left=3, n_members=32, lifecycle_stage="TRUE_BROKEN", crowd_score=22.0,
             crowd_warn=False, echelon_health=18.0, echelon_label="无梯队",
             theme_id="", theme_name="", leaders=[], core_mids=[],
             c_type=1, c_type_name="趋势破位型C"),
        dict(code="88D507.TI", name="示例概念·退潮旧题材", level="CONCEPT", l1="题材", grade="C",
             state="BROKEN", label="走坏", badge_key="broken",
             reason="DEMO：精准避坑C，冲高派发后广度坍塌",
             score=_j(rng, 24.1, 0.5), pct=_j(rng, -3.10), amv_state="空",
             d5_pp=-0.42, d20_pp=-0.92, ex_ret_5d=-5.6, ex_ret_10d=-9.1, dd_20h=-13.2,
             flow_main_wan=-28900.0, zt_cnt=0, zt_cnt_5d=0, breadth=0.18, days_in_pool=0,
             cooldown_left=4, n_members=29, lifecycle_stage="TRUE_BROKEN", crowd_score=25.0,
             crowd_warn=False, echelon_health=12.0, echelon_label="无梯队",
             theme_id="", theme_name="", leaders=[], core_mids=[],
             c_type=2, c_type_name="冲高派发型C"),
    ]

    # 额外非主线 / 被折寄生（仅入 by_code）
    extra_by_code_specs = [
        dict(code="88D508.TI", name="示例寄生概念·外延题材甲", level="CONCEPT", l1="题材", grade="D",
             state="NON", label="寄生", badge_key="watch",
             reason="DEMO：被反寄生折叠进示例概念·具身智能",
             score=41.0, pct=1.05, amv_state="多",
             d5_pp=0.01, d20_pp=0.05, ex_ret_5d=0.4, ex_ret_10d=0.9, dd_20h=-4.0,
             flow_main_wan=1200.0, zt_cnt=0, zt_cnt_5d=1, breadth=0.28, days_in_pool=0,
             cooldown_left=0, n_members=30, lifecycle_stage="NON", crowd_score=31.0,
             crowd_warn=False, echelon_health=0.0, echelon_label="无梯队",
             theme_id="TH_01", theme_name="示例赛道·智能装备",
             leaders=[], core_mids=[], is_parasite=True, folded_into_code="88D501.TI"),
        dict(code="88D106.TI", name="示例行业·平淡基建", level="L2", l1="示例周期", grade="D",
             state="NON", label="平淡", badge_key="watch",
             reason="DEMO：被动退潮D，不在活跃主线池",
             score=38.2, pct=-0.35, amv_state="空",
             d5_pp=-0.05, d20_pp=-0.12, ex_ret_5d=-0.8, ex_ret_10d=-1.5, dd_20h=-5.6,
             flow_main_wan=-3500.0, zt_cnt=0, zt_cnt_5d=0, breadth=0.35, days_in_pool=0,
             cooldown_left=0, n_members=41, lifecycle_stage="PASSIVE_FADED_D", crowd_score=28.0,
             crowd_warn=False, echelon_health=20.0, echelon_label="无梯队",
             theme_id="", theme_name="", leaders=[], core_mids=[]),
    ]

    sectors: List[Dict[str, Any]] = []
    by_code: Dict[str, Dict[str, Any]] = {}
    sec_by_code: Dict[str, Dict[str, Any]] = {}
    for sp in sector_specs:
        full, compact = _mk_sector_record(**sp)
        sectors.append(full)
        by_code[compact["code"]] = compact
        sec_by_code[compact["code"]] = full
    for sp in extra_by_code_specs:
        _, compact = _mk_sector_record(**sp)
        by_code[compact["code"]] = compact

    macro_themes = [
        {
            "theme_id": "TH_01",
            "rank": 1,
            "theme_name": "示例赛道·智能装备",
            "mother_concept": "示例概念·具身智能",
            "core_l2": "示例行业·自动化设备",
            "theme_grade": "S",
            "theme_score": round(sec_by_code["88D101.TI"]["mainline_score"], 1),
            "theme_pct": round((sec_by_code["88D101.TI"]["pct"] + sec_by_code["88D401.TI"]["pct"] + sec_by_code["88D501.TI"]["pct"]) / 3.0, 2),
            "lifecycle_stage": "MAIN_UP",
            "lifecycle_cn": "主升发酵",
            "lifecycle_counts": {"MAIN_UP": 4},
            "crowd_score": 52.4,
            "crowd_warn": False,
            "echelon_health": 88.5,
            "echelon_label": "梯队齐涨",
            "ex_topK_breadth": 0.72,
            "top3_ret_5d": 5.9,
            "top3_ex_ret_5d": 4.7,
            "n_sectors": 4,
            "l2_sectors": [_mk_sub_chip(sec_by_code["88D101.TI"])],
            "l3_sectors": [_mk_sub_chip(sec_by_code["88D401.TI"])],
            "core_concepts": [_mk_sub_chip(sec_by_code["88D501.TI"]), _mk_sub_chip(sec_by_code["88D502.TI"])],
            "folded_parasite_concepts": ["示例寄生概念·外延题材甲", "示例寄生概念·外延题材乙"],
            "u40_leaders": th1_u40,
            "micro_cap_leaders": th1_micro,
            "core_mids": th1_mids,
        },
        {
            "theme_id": "TH_02",
            "rank": 2,
            "theme_name": "示例赛道·算力光联",
            "mother_concept": "示例概念·算力网络",
            "core_l2": "示例行业·通信设备",
            "theme_grade": "A",
            "theme_score": round(sec_by_code["88D102.TI"]["mainline_score"], 1),
            "theme_pct": round((sec_by_code["88D102.TI"]["pct"] + sec_by_code["88D402.TI"]["pct"] + sec_by_code["88D503.TI"]["pct"]) / 3.0, 2),
            "lifecycle_stage": "EMERGING",
            "lifecycle_cn": "起势萌芽",
            "lifecycle_counts": {"EMERGING": 3},
            "crowd_score": 38.6,
            "crowd_warn": False,
            "echelon_health": 76.2,
            "echelon_label": "中军带队",
            "ex_topK_breadth": 0.63,
            "top3_ret_5d": 4.1,
            "top3_ex_ret_5d": 3.0,
            "n_sectors": 3,
            "l2_sectors": [_mk_sub_chip(sec_by_code["88D102.TI"])],
            "l3_sectors": [_mk_sub_chip(sec_by_code["88D402.TI"])],
            "core_concepts": [_mk_sub_chip(sec_by_code["88D503.TI"])],
            "folded_parasite_concepts": ["示例寄生概念·云边协同"],
            "u40_leaders": th2_u40,
            "micro_cap_leaders": th2_micro,
            "core_mids": th2_mids,
        },
        {
            "theme_id": "TH_03",
            "rank": 3,
            "theme_name": "示例赛道·绿色能源",
            "mother_concept": "示例概念·固态电池",
            "core_l2": "示例行业·储能变流",
            "theme_grade": "S",
            "theme_score": round(sec_by_code["88D103.TI"]["mainline_score"], 1),
            "theme_pct": round((sec_by_code["88D103.TI"]["pct"] + sec_by_code["88D403.TI"]["pct"] + sec_by_code["88D504.TI"]["pct"]) / 3.0, 2),
            "lifecycle_stage": "CROWDED_WARN",
            "lifecycle_cn": "高位拥挤预警",
            "lifecycle_counts": {"CROWDED_WARN": 4},
            "crowd_score": 84.2,
            "crowd_warn": True,
            "echelon_health": 91.0,
            "echelon_label": "梯队齐涨",
            "ex_topK_breadth": 0.68,
            "top3_ret_5d": 6.4,
            "top3_ex_ret_5d": 5.0,
            "n_sectors": 4,
            "l2_sectors": [_mk_sub_chip(sec_by_code["88D103.TI"])],
            "l3_sectors": [_mk_sub_chip(sec_by_code["88D403.TI"])],
            "core_concepts": [_mk_sub_chip(sec_by_code["88D504.TI"]), _mk_sub_chip(sec_by_code["88D505.TI"])],
            "folded_parasite_concepts": ["示例寄生概念·电化学延伸"],
            "u40_leaders": th3_u40,
            "micro_cap_leaders": th3_micro,
            "core_mids": th3_mids,
        },
        {
            "theme_id": "TH_04",
            "rank": 4,
            "theme_name": "示例赛道·生物医药",
            "mother_concept": "示例概念·合成生物",
            "core_l2": "示例行业·创新药械",
            "theme_grade": "B",
            "theme_score": round(sec_by_code["88D104.TI"]["mainline_score"], 1),
            "theme_pct": round((sec_by_code["88D104.TI"]["pct"] + sec_by_code["88D404.TI"]["pct"] + sec_by_code["88D506.TI"]["pct"]) / 3.0, 2),
            "lifecycle_stage": "BENIGN_PULLBACK",
            "lifecycle_cn": "良性回调",
            "lifecycle_counts": {"BENIGN_PULLBACK": 3},
            "crowd_score": 44.0,
            "crowd_warn": False,
            "echelon_health": 68.0,
            "echelon_label": "缩量蓄势",
            "ex_topK_breadth": 0.51,
            "top3_ret_5d": 2.3,
            "top3_ex_ret_5d": 1.1,
            "n_sectors": 3,
            "l2_sectors": [_mk_sub_chip(sec_by_code["88D104.TI"])],
            "l3_sectors": [_mk_sub_chip(sec_by_code["88D404.TI"])],
            "core_concepts": [_mk_sub_chip(sec_by_code["88D506.TI"])],
            "folded_parasite_concepts": [],
            "u40_leaders": th4_u40,
            "micro_cap_leaders": [],
            "core_mids": th4_mids,
        },
    ]

    # 概念簇与映射
    concept_clusters = [
        _mk_cluster("CL_88D501.TI", [sec_by_code["88D501.TI"], sec_by_code["88D502.TI"]], "TH_01", "示例赛道·智能装备"),
        _mk_cluster("CL_88D503.TI", [sec_by_code["88D503.TI"]], "TH_02", "示例赛道·算力光联"),
        _mk_cluster("CL_88D504.TI", [sec_by_code["88D504.TI"], sec_by_code["88D505.TI"]], "TH_03", "示例赛道·绿色能源"),
        _mk_cluster("CL_88D506.TI", [sec_by_code["88D506.TI"]], "TH_04", "示例赛道·生物医药"),
    ]
    concept_to_cluster = {
        m["code"]: cl["cluster_id"]
        for cl in concept_clusters
        for m in cl["members"]
    }

    sector_roles, stock_summary = _build_demo_roles_and_summary(sectors)

    counts, by_level, lc_counts = _count_grades_and_lifecycle(by_code)
    parasite_n = sum(len(th["folded_parasite_concepts"]) for th in macro_themes)

    return {
        "meta": {
            "schema_version": SCHEMA_VERSION,
            "document_type": DOCUMENT_TYPE,
            "v3_engine_version": DEMO_ENGINE_VERSION,
            "demo": True,
            "mode": "demo",
            "generated_at": now_str,
            "asof": day,
            "amv_regime": {
                "state": "空",
                "asof": day,
                "amv": 141280.5,
                "ma10": 143910.2,
                "pct": 0.86,
            },
            "mkt_state3": "转换",
            "counts": counts,
            "by_level_counts": by_level,
            "lifecycle_counts": lc_counts,
            "macro_theme_count": len(macro_themes),
            "parasite_blocked_concepts": parasite_n,
            "caliber": DEMO_CALIBER,
            "concept_cluster_stats": {
                "method": "DEMO_Concept_Cluster_v3",
                "n_concepts": len(concept_to_cluster),
                "n_clusters": len(concept_clusters),
                "n_macro_themes": len(macro_themes),
                "n_parasite_blocked": parasite_n,
            },
            "warnings": ["当前产物为 --demo 合成样例数据，非真实市场行情"],
        },
        "macro_themes": macro_themes,
        "sectors": sectors,
        "by_code": by_code,
        "sector_roles": sector_roles,
        "stock_summary": stock_summary,
        "concept_clusters": concept_clusters,
        "concept_to_cluster": concept_to_cluster,
    }


def _mk_cluster(
    cluster_id: str,
    secs: List[Dict[str, Any]],
    theme_id: str,
    theme_name: str,
) -> Dict[str, Any]:
    rep = max(secs, key=lambda s: float(s["mainline_score"]))
    return {
        "cluster_id": cluster_id,
        "rep_code": rep["code"],
        "rep_name": rep["name"],
        "rep_grade": rep["grade"],
        "rep_badge_key": rep["badge_key"],
        "rep_score": rep["mainline_score"],
        "max_score": rep["mainline_score"],
        "rep_pct": rep["pct"],
        "cluster_size": len(secs),
        "member_codes": [s["code"] for s in secs],
        "members": [
            {
                "code": s["code"],
                "name": s["name"],
                "grade": s["grade"],
                "badge_key": s["badge_key"],
                "mainline_score": s["mainline_score"],
                "pct": s["pct"],
                "lifecycle_stage": s["lifecycle_stage"],
                "crowd_score": s["crowd_score"],
            }
            for s in secs
        ],
        "macro_theme_id": theme_id,
        "macro_theme_name": theme_name,
    }


def _build_demo_roles_and_summary(
    sectors: List[Dict[str, Any]],
) -> Tuple[Dict[str, Dict[str, Dict[str, Any]]], Dict[str, Dict[str, Any]]]:
    sector_roles: Dict[str, Dict[str, Dict[str, Any]]] = {}
    stock_summary: Dict[str, Dict[str, Any]] = {}

    for sec in sectors:
        scode = sec["code"]
        roles_map: Dict[str, Dict[str, Any]] = {}
        for x in sec.get("leaders") or []:
            c6 = x["code6"]
            is_micro = bool(x.get("is_micro_cap"))
            roles_map[c6] = {
                "tier": "TIER1_UP_LEADER",
                "label": "龙头(微)" if is_micro else "龙头",
                "key": "leader",
                "reason": (
                    f"<40亿微盘警示龙（15日{x['zt_15d']}板，联动ew20={x['leader_ew20']:.2f}）"
                    if is_micro
                    else f"U40主龙（15日{x['zt_15d']}板，联动ew20={x['leader_ew20']:.2f}）"
                ),
                "streak_15d": int(x["streak"]),
                "zt_15d": int(x["zt_15d"]),
                "rel_w_pct": 0.0,
                "leader_ew20": float(x["leader_ew20"]),
                "is_micro_cap": is_micro,
            }
            if c6 not in stock_summary:
                stock_summary[c6] = _mk_stock_summary_item(sec, roles_map[c6], is_leader=True, is_mid=False)

        for x in sec.get("core_mids") or []:
            c6 = x["code6"]
            if c6 in roles_map:
                continue
            roles_map[c6] = {
                "tier": "TIER2_WEIGHT_LEADER",
                "label": "中军",
                "key": "core",
                "reason": f"容量趋势中军（板块占比{x['rel_w_pct']:.2f}%，MA20乖离{x['bias_ma20']:.1f}%）",
                "streak_15d": 0,
                "zt_15d": 0,
                "rel_w_pct": float(x["rel_w_pct"]),
                "leader_ew20": float(x["leader_ew20"]),
                "is_micro_cap": False,
            }
            if c6 not in stock_summary:
                stock_summary[c6] = _mk_stock_summary_item(sec, roles_map[c6], is_leader=False, is_mid=True)
        if roles_map:
            sector_roles[scode] = roles_map

    # 补充 1 只弱势掉队样板与隐式真簇 true_cluster 样板（供 members 富化与跨插件契约验证）
    if "600901" in stock_summary:
        stock_summary["600901"]["true_cluster"] = {
            "code": "88D501.TI",
            "name": "示例概念·具身智能",
            "ew20": 0.78,
            "c60": 0.64,
            "cohit": 0.72,
            "is_implicit": True,
        }
    stock_summary["600999"] = {
        "best_role": "TIER3_WEAK_LAGGARD",
        "role_label": "弱",
        "role_key": "weak",
        "role_sector_code": "88D101.TI",
        "role_sector_name": "示例行业·自动化设备",
        "role_reason": "DEMO：弱势掉队（跌破MA20且AMV非多头）",
        "is_sa_leader": False,
        "is_core_mid": False,
        "primary_sector_code": "88D101.TI",
        "primary_sector_name": "示例行业·自动化设备",
        "primary_grade": "S",
        "primary_state": "MAIN_ACCEL",
        "primary_label": "主升",
        "primary_key": "accel",
        "best_ml_code": "88D101.TI",
        "best_ml_name": "示例行业·自动化设备",
        "best_ml_level": "L2",
        "best_ml_grade": "S",
        "best_ml_state": "MAIN_ACCEL",
        "best_ml_label": "主升",
        "best_ml_key": "accel",
        "best_ml_score": 91.4,
        "any_broken_c": False,
        "broken_c_names": [],
        "lifecycle_stage": "MAIN_UP",
        "crowd_warn": False,
        "is_micro_cap": False,
        "macro_theme_id": "TH_01",
        "macro_theme_name": "示例赛道·智能装备",
    }
    return sector_roles, stock_summary


def _mk_stock_summary_item(
    sec: Dict[str, Any],
    role: Dict[str, Any],
    *,
    is_leader: bool,
    is_mid: bool,
) -> Dict[str, Any]:
    return {
        "best_role": role["tier"],
        "role_label": role["label"],
        "role_key": role["key"],
        "role_sector_code": sec["code"],
        "role_sector_name": sec["name"],
        "role_reason": role["reason"],
        "is_sa_leader": is_leader and sec["grade"] in ("S", "A"),
        "is_core_mid": is_mid,
        "primary_sector_code": sec["code"],
        "primary_sector_name": sec["name"],
        "primary_grade": sec["grade"],
        "primary_state": sec["state"],
        "primary_label": sec["label"],
        "primary_key": sec["badge_key"],
        "best_ml_code": sec["code"],
        "best_ml_name": sec["name"],
        "best_ml_level": sec["level"],
        "best_ml_grade": sec["grade"],
        "best_ml_state": sec["state"],
        "best_ml_label": sec["label"],
        "best_ml_key": sec["badge_key"],
        "best_ml_score": sec["mainline_score"],
        "any_broken_c": False,
        "broken_c_names": [],
        "lifecycle_stage": sec["lifecycle_stage"],
        "crowd_warn": sec["crowd_warn"],
        "is_micro_cap": bool(role.get("is_micro_cap")),
        "macro_theme_id": sec["macro_theme_id"],
        "macro_theme_name": sec["macro_theme_name"],
    }


def _build_bear_demo(day: str, rng: random.Random, now_str: str) -> Dict[str, Any]:
    """空头防御日演示数据：0 条合格主线赛道 + 精准避坑C，测试前端空仓收口态。"""
    full, compact = _mk_sector_record(
        code="88D105.TI", name="示例行业·退潮煤炭", level="L2", l1="示例周期", grade="C",
        state="BROKEN", label="走坏", badge_key="broken",
        reason="DEMO：空头防御日，趋势破位触发精准避坑C",
        score=_j(rng, 25.0, 0.5), pct=_j(rng, -2.9), amv_state="空",
        d5_pp=-0.41, d20_pp=-0.90, ex_ret_5d=-5.2, ex_ret_10d=-8.5, dd_20h=-12.0,
        flow_main_wan=-38000.0, zt_cnt=0, zt_cnt_5d=0, breadth=0.19, days_in_pool=0,
        cooldown_left=4, n_members=32, lifecycle_stage="TRUE_BROKEN", crowd_score=20.0,
        crowd_warn=False, echelon_health=10.0, echelon_label="无梯队",
        theme_id="", theme_name="", leaders=[], core_mids=[],
        c_type=1, c_type_name="趋势破位型C",
    )
    by_code = {compact["code"]: compact}
    counts, by_level, lc_counts = _count_grades_and_lifecycle(by_code)
    return {
        "meta": {
            "schema_version": SCHEMA_VERSION,
            "document_type": DOCUMENT_TYPE,
            "v3_engine_version": DEMO_ENGINE_VERSION,
            "demo": True,
            "mode": "demo",
            "scenario": "bear",
            "generated_at": now_str,
            "asof": day,
            "amv_regime": {
                "state": "空",
                "asof": day,
                "amv": 124500.0,
                "ma10": 134200.0,
                "pct": -1.85,
            },
            "mkt_state3": "空",
            "counts": counts,
            "by_level_counts": by_level,
            "lifecycle_counts": lc_counts,
            "macro_theme_count": 0,
            "parasite_blocked_concepts": 0,
            "caliber": DEMO_CALIBER + "（空头防御日演示）",
            "concept_cluster_stats": {
                "method": "DEMO_Concept_Cluster_v3",
                "n_concepts": 0,
                "n_clusters": 0,
                "n_macro_themes": 0,
                "n_parasite_blocked": 0,
            },
            "warnings": ["当前产物为 --demo 空头防御日合成样例，非真实市场行情"],
        },
        "macro_themes": [],
        "sectors": [full],
        "by_code": by_code,
        "sector_roles": {},
        "stock_summary": {},
        "concept_clusters": [],
        "concept_to_cluster": {},
    }
