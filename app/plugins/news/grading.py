# -*- coding: utf-8 -*-
"""news 插件统一分级引擎（S 必看 / A 重点 / B 常规 / C 噪音，向下兼容 importance/major）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.core import paths

RULE_FILE = Path(__file__).resolve().parent / "rules" / "grading_rules_v2.json"
LEGACY_RULE_FILE = Path(__file__).resolve().parent / "rules" / "importance_rules_v1.json"
TRADEABLE = ("U1", "U2")
GRADE_META: Dict[str, Tuple[str, int]] = {"S": ("S 必看", 3), "A": ("A 重点", 2), "B": ("B 常规", 1), "C": ("C 噪音", 1)}
_rule_cache: Dict[str, Any] = {}

_U1_MARKET_KW = ("涨停", "跌停", "连板", "封板", "炸板", "板块", "资金", "龙虎榜", "放量", "两融")
_U2_POLICY_KW = ("政策", "消费税", "出口管制", "全球许可", "关税", "降准", "降息", "加息", "利率")
_U2_GEO_KW = ("击落", "导弹", "空袭", "胡塞", "红海", "霍尔木兹", "油轮", "袭击", "停火", "制裁", "封锁")


def clear_rule_cache() -> None:
    _rule_cache.clear()


def _first_word(text: str, words: List[str]) -> str:
    return next((w for w in words if w and w in text), "")


def load_grading_rules(rule_file: Path | None = None) -> Dict[str, Any]:
    rf = Path(rule_file) if rule_file is not None else RULE_FILE
    key = str(rf.resolve())
    if key in _rule_cache:
        return _rule_cache[key]
    try:
        doc: Dict[str, Any] = json.loads(rf.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        doc = {}

    shock = set()
    ref = doc.get("event_words_ref") or {}
    rel, rid = ref.get("usability_rules"), ref.get("rule_id")
    if rel and rid:
        try:
            u_doc = json.loads((Path(paths.WS) / rel).read_text(encoding="utf-8"))
            for r in u_doc.get("rules") or []:
                if r.get("id") == rid:
                    shock.update(r.get("any") or [])
                    break
        except Exception:  # noqa: BLE001
            pass
    shock.update(doc.get("shock_words_extra") or [])
    shock.update((doc.get("event_words_extra") or {}).get("words") or [])

    doc["_shock_words"] = sorted(shock)
    for dst, src in (
        ("_major_subjects", "major_subjects"), ("_major_events", "major_events"),
        ("_digest_titles", "digest_titles"), ("_policy_direct", "policy_direct_titles"),
        ("_marketing_words", "marketing_words"),
    ):
        doc[dst] = list(doc.get(src) or [])
    _rule_cache[key] = doc
    return doc


def _is_marketing(head: str, rules: Dict[str, Any]) -> bool:
    return bool(_first_word(head, rules.get("_marketing_words") or []))


def _infer_category(head: str, usability: str, is_marketing: bool, major_why: str, rules: Dict[str, Any]) -> str:
    if is_marketing or usability == "U5":
        return "低噪杂讯"
    if usability == "U4":
        return "观点研报"
    if usability == "U3":
        return "行情数据"
    if major_why.startswith(("subject_and_event:", "policy_direct:")):
        return "宏观政策"
    if major_why.startswith("digest_title:"):
        return "要闻汇总"
    if usability == "U1":
        return "盘面异动" if any(k in head for k in _U1_MARKET_KW) else "公司公告"
    if usability == "U2":
        if _first_word(head, rules.get("_major_subjects") or []) or any(k in head for k in _U2_POLICY_KW):
            return "宏观政策"
        return "地缘能源" if any(k in head for k in _U2_GEO_KW) else "产业催化"
    return "常规快讯"


def compute_major(row: Dict[str, Any], rules: Dict[str, Any]) -> Tuple[int, str, str]:
    head = (row.get("title_show") or row.get("title") or "").strip()
    usability = str(row.get("usability") or "U0").strip().upper()
    lvl = str(row.get("source_level") or "").strip().upper()
    grp_src = int(row.get("group_sources") or 1)
    if _is_marketing(head, rules) or usability == "U5":
        return 0, "", ""
    if lvl == "A":
        return 1, "cls_level_a", ""
    if usability == "U4":
        return 0, "", ""
    if digest := _first_word(head, rules.get("_digest_titles") or []):
        return 1, f"digest_title:{digest}", ""
    if direct := _first_word(head, rules.get("_policy_direct") or []):
        return 1, f"policy_direct:{direct}", "政策"
    subj, evt = _first_word(head, rules.get("_major_subjects") or []), _first_word(head, rules.get("_major_events") or [])
    if subj and evt:
        return 1, f"subject_and_event:{subj}+{evt}", subj
    if (shock := _first_word(head, rules.get("_shock_words") or [])) and grp_src >= 2 and usability in TRADEABLE:
        return 1, f"event_multi:{shock}", ""
    return 0, "", ""


def grade_row(row: Dict[str, Any], rules: Dict[str, Any]) -> Dict[str, Any]:
    head = (row.get("title_show") or row.get("title") or "").strip()
    usability = str(row.get("usability") or "U0").strip().upper()
    lvl = str(row.get("source_level") or "").strip().upper()
    grp_src, mine, has_codes = int(row.get("group_sources") or 1), bool(row.get("mine")), bool(row.get("codes"))
    is_mkt = _is_marketing(head, rules)
    major, major_why, major_subject = compute_major(row, rules)
    shock = _first_word(head, rules.get("_shock_words") or [])

    if major == 1:
        grade, why = "S", major_why
    elif mine and usability in TRADEABLE and not is_mkt:
        grade, why = "S", f"focus_catalyst:{usability}"
    elif mine and usability != "U5":
        grade, why = "A", f"focus_watch:{usability}"
    elif usability == "U1" and not is_mkt:
        grade, why = "A", ("tradeable_with_code" if has_codes else "tradeable_u1")
    elif usability == "U2" and not is_mkt and (has_codes or grp_src >= 2 or lvl == "B" or shock):
        why = "tradeable_with_code" if has_codes else (f"event_single:{shock}" if shock else ("cls_level_b" if lvl == "B" else "tradeable_multi"))
        grade = "A"
    elif lvl == "B" and usability in ("U1", "U2", "U0") and not is_mkt:
        grade, why = "A", "cls_level_b"
    elif (usability == "U5" or is_mkt) and not mine:
        grade, why = "C", ("marketing_noise" if is_mkt else "noise:U5")
    else:
        grade, why = "B", ""

    label, imp = GRADE_META[grade]
    return {
        "grade": grade, "grade_label": label, "grade_why": why,
        "category": _infer_category(head, usability, is_mkt, major_why, rules),
        "is_noise": grade == "C", "importance": imp, "importance_why": why,
        "major": major, "major_why": major_why, "major_subject": major_subject,
    }


def fold_by_subject(rows: List[Dict[str, Any]], per_group: int = 3) -> List[Dict[str, Any]]:
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        buckets.setdefault(str(r.get("major_subject") or "") or "其他", []).append(r)
    return [{"subject": k, "total": len(v), "rows": v[:per_group], "hidden": v[per_group:]} for k, v in buckets.items()]
