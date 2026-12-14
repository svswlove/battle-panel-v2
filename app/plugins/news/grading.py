# -*- coding: utf-8 -*-
"""news 插件统一分级引擎（S 必看 / A 重点 / B 常规 / C 噪音）。

设计原则：
  1. 单一真相、零矛盾：
     - `major=1`（全市场必看）严格只查清洗后标题、绝不全文乱捞、并排除 U4 观点软文与 U5 噪音；
     - 所有 `major=1` 必为 `grade="S"`（`importance=3`），杜绝「★ 快讯 + 必看」矛盾；
     - `mine=True`（跟我有关）按事件性质分级：U1/U2 实质催化 → `S`（★★★），U3/U4/U0 → `A`（★★），
       U5 → `B`（★），杜绝「瑞芯微慈善捐款」被强行吹成 `★★★ 重要`；
  2. 100% 向后兼容：同时产出 `grade/grade_label/grade_why/category/is_noise` 与旧字段
     `importance/importance_why/major/major_why/major_subject`。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.core import paths

RULE_FILE = Path(__file__).resolve().parent / "rules" / "grading_rules_v2.json"
LEGACY_RULE_FILE = Path(__file__).resolve().parent / "rules" / "importance_rules_v1.json"

TRADEABLE = ("U1", "U2")
GRADE_META: Dict[str, Tuple[str, int]] = {
    "S": ("S 必看", 3),
    "A": ("A 重点", 2),
    "B": ("B 常规", 1),
    "C": ("C 噪音", 1),
}

_rule_cache: Dict[str, Any] = {}


def clear_rule_cache() -> None:
    _rule_cache.clear()


def _first_word(text: str, words: List[str]) -> str:
    for w in words:
        if w and w in text:
            return w
    return ""


def load_grading_rules(rule_file: Path | None = None) -> Dict[str, Any]:
    """加载统一分级规则，并与采集侧 u2_geo_military 单源地缘词表拼接。"""
    rf = Path(rule_file) if rule_file is not None else RULE_FILE
    cache_key = str(rf.resolve())
    if cache_key in _rule_cache:
        return _rule_cache[cache_key]

    doc: Dict[str, Any] = {}
    try:
        doc = json.loads(rf.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 规则缺失时安全降级，不阻断页面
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
    # 兼容旧版 importance_rules_v1.json 结构（测试可能 monkeypatch RULE_FILE）
    shock.update((doc.get("event_words_extra") or {}).get("words") or [])

    doc["_shock_words"] = sorted(shock)
    doc["_major_subjects"] = list(doc.get("major_subjects") or [])
    doc["_major_events"] = list(doc.get("major_events") or [])
    doc["_digest_titles"] = list(doc.get("digest_titles") or [])
    doc["_policy_direct"] = list(doc.get("policy_direct_titles") or [])
    doc["_marketing_words"] = list(doc.get("marketing_words") or [])
    _rule_cache[cache_key] = doc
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
        if any(k in head for k in ("涨停", "跌停", "连板", "封板", "炸板", "板块", "资金", "龙虎榜", "放量", "两融")):
            return "盘面异动"
        return "公司公告"
    if usability == "U2":
        if _first_word(head, rules.get("_major_subjects") or []) or any(
            k in head for k in ("政策", "消费税", "出口管制", "全球许可", "关税", "降准", "降息", "加息", "利率")
        ):
            return "宏观政策"
        if any(k in head for k in ("击落", "导弹", "空袭", "胡塞", "红海", "霍尔木兹", "油轮", "袭击", "停火", "制裁", "封锁")):
            return "地缘能源"
        return "产业催化"
    return "常规快讯"


def compute_major(row: Dict[str, Any], rules: Dict[str, Any]) -> Tuple[int, str, str]:
    """全市场必看判定（0/1, reason, subject）。严格只看清洗后标题，排除 U4/U5 与营销软文。"""
    head = (row.get("title_show") or row.get("title") or "").strip()
    usability = str(row.get("usability") or "U0").strip().upper()
    lvl = str(row.get("source_level") or "").strip().upper()
    grp_src = int(row.get("group_sources") or 1)
    is_mkt = _is_marketing(head, rules)

    if is_mkt or usability == "U5":
        return 0, "", ""
    if lvl == "A":
        return 1, "cls_level_a", ""
    if usability == "U4":
        return 0, "", ""

    digest = _first_word(head, rules.get("_digest_titles") or [])
    if digest:
        return 1, "digest_title:%s" % digest, ""

    direct = _first_word(head, rules.get("_policy_direct") or [])
    if direct:
        return 1, "policy_direct:%s" % direct, "政策"

    subj = _first_word(head, rules.get("_major_subjects") or [])
    evt = _first_word(head, rules.get("_major_events") or [])
    if subj and evt:
        return 1, "subject_and_event:%s+%s" % (subj, evt), subj

    shock = _first_word(head, rules.get("_shock_words") or [])
    if shock and grp_src >= 2 and usability in TRADEABLE:
        return 1, "event_multi:%s" % shock, ""

    return 0, "", ""


def grade_row(row: Dict[str, Any], rules: Dict[str, Any]) -> Dict[str, Any]:
    """为单条（或已折叠事件簇）计算统一分级字段，返回写入 row 的 dict。"""
    head = (row.get("title_show") or row.get("title") or "").strip()
    usability = str(row.get("usability") or "U0").strip().upper()
    lvl = str(row.get("source_level") or "").strip().upper()
    grp_src = int(row.get("group_sources") or 1)
    mine = bool(row.get("mine"))
    has_codes = bool(row.get("codes"))
    is_mkt = _is_marketing(head, rules)

    major, major_why, major_subject = compute_major(row, rules)
    shock = _first_word(head, rules.get("_shock_words") or [])

    if major == 1:
        grade, why = "S", major_why
    elif mine and usability in TRADEABLE and not is_mkt:
        grade, why = "S", "focus_catalyst:%s" % usability
    elif mine and usability != "U5":
        grade, why = "A", "focus_watch:%s" % usability
    elif usability == "U1" and not is_mkt:
        grade, why = "A", ("tradeable_with_code" if has_codes else "tradeable_u1")
    elif usability == "U2" and not is_mkt and (has_codes or grp_src >= 2 or lvl == "B" or shock):
        if has_codes:
            grade, why = "A", "tradeable_with_code"
        elif shock:
            grade, why = "A", "event_single:%s" % shock
        elif lvl == "B":
            grade, why = "A", "cls_level_b"
        else:
            grade, why = "A", "tradeable_multi"
    elif lvl == "B" and usability in ("U1", "U2", "U0") and not is_mkt:
        grade, why = "A", "cls_level_b"
    elif (usability == "U5" or is_mkt) and not mine:
        grade, why = "C", ("marketing_noise" if is_mkt else "noise:U5")
    else:
        grade, why = "B", ""

    label, imp = GRADE_META[grade]
    category = _infer_category(head, usability, is_mkt, major_why, rules)
    return {
        "grade": grade,
        "grade_label": label,
        "grade_why": why,
        "category": category,
        "is_noise": grade == "C",
        "importance": imp,
        "importance_why": why,
        "major": major,
        "major_why": major_why,
        "major_subject": major_subject,
    }


def fold_by_subject(rows: List[Dict[str, Any]], per_group: int = 3) -> List[Dict[str, Any]]:
    """必看段按主体折叠：同族最多露 per_group 条，其余进 hidden（计数保留）。"""
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []
    for r in rows:
        key = str(r.get("major_subject") or "") or "其他"
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(r)
    return [
        {"subject": k, "total": len(buckets[k]), "rows": buckets[k][:per_group], "hidden": buckets[k][per_group:]}
        for k in order
    ]
