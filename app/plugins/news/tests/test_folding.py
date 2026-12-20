# -*- coding: utf-8 -*-
"""Unit tests for Layer 2 same-source/same-event folding (folding.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_MOD_PATH = Path(__file__).resolve().parents[1] / "folding.py"
_SPEC = importlib.util.spec_from_file_location("news_folding", _MOD_PATH)
assert _SPEC and _SPEC.loader
folding = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(folding)


def _row(uid: str, ts: int, time: str, title: str, content: str, grade: str = "B", usability: str = "U2", codes: list[str] | None = None) -> dict:
    return {
        "uid": uid,
        "source": "cls",
        "source_ts": ts,
        "time": time,
        "title_show": title,
        "content": content,
        "grade": grade,
        "grade_label": f"{grade} 级",
        "usability": usability,
        "codes": codes or [],
        "merged_count": 0,
        "group_n": 1,
    }


def test_f1_doc_folds_six_data_bureau_clauses():
    lead = "国家数据局综合司向社会公开征求《国家数据基础设施建设行动计划（公开征求意见稿）》意见。"
    base = 1797746820
    rows = [
        _row("1", base + 0, "14:07", "国家数据局：到2030年推动数据基础设施实现更广覆盖和按需互联", lead + "到2030年实现更广覆盖。", grade="B"),
        _row("2", base + 60, "14:08", "国家数据局：构建面向人工智能的数据就绪服务体系", lead + "构建数据就绪服务体系。", grade="B"),
        _row("3", base + 240, "14:11", "国家数据局：培育壮大数据基础设施企业", lead + "培育壮大企业。", grade="B"),
        _row("4", base + 660, "14:18", "国家数据局：深化数算融合应用", lead + "发展可信公共云、词元工厂。", grade="B"),
        _row("5", base + 1080, "14:25", "国家数据局：攻关数据计算存储技术", lead + "突破异构计算协同、长记忆存储。", grade="A"),
        _row("6", base + 1140, "14:26", "国家数据局：推动区块链技术在数据产权登记等应用", lead + "强化数据可信流通利用能力。", grade="B"),
    ]
    out = folding.fold_clusters(rows)
    assert len(out) == 1
    parent = out[0]
    assert parent["fold_count"] == 5
    assert parent["fold_reason"] == "F1_doc"
    assert parent["grade"] == "A"  # max(grade) propagates up
    assert parent["merged_count"] == 0  # never pollutes Layer 1 dedup count
    assert folding.fold_stats(out) == {"folded_total": 5, "fold_groups": 1}


def test_f2_conference_folds_han_wenxiu_speech():
    base = 1797740760
    lead = "中央财办分管日常工作的副主任、中央农办主任韩文秀20日在第18届中国经济年会（2026-2027）上说，"
    rows = [
        _row("h1", base, "12:26", "韩文秀：努力从源头上解决拖欠企业账款问题", lead + "深入整治内卷式竞争。", grade="B"),
        _row("h2", base + 60, "12:27", "韩文秀：制定实施以高质量发展促进居民增收政策措施", lead + "提高两个比重。", grade="A"),
    ]
    out = folding.fold_clusters(rows)
    assert len(out) == 1
    assert out[0]["fold_count"] == 1
    assert out[0]["fold_reason"] == "F2_conference"
    assert out[0]["grade"] == "A"


def test_generic_book_titles_and_unrelated_events_do_not_fold():
    base = 1797746820
    rows = [
        _row("g1", base, "14:00", "证监会：发布《意见》加强并购重组", "据《意见》内容，优化审核。", grade="A", codes=["600030"]),
        _row("g2", base + 60, "14:01", "发改委：印发《意见》支持新能源", "据《意见》内容，推动风电。", grade="A", codes=["002202"]),
        _row("u1", base + 120, "14:07", "克里米亚大桥再遭袭 交通中断", "当地行政长官通报称遭袭。", grade="S"),
        _row("u2", base + 180, "14:15", "担忧AI安全 美主要科技企业接连出现员工离职", "近一段时间以来，美国多家科技企业出现离职。", grade="B"),
        _row("d1", base + 200, "14:00", "周末要闻汇总：证监会召开专家企业家座谈会", "1、国常会听取改革汇报。", grade="B"),
    ]
    out = folding.fold_clusters(rows)
    assert len(out) == 5
    assert folding.fold_stats(out) == {"folded_total": 0, "fold_groups": 0}


def test_doc_anchor_strips_status_suffix():
    a = folding.extract_doc_anchor("《国家数据基础设施建设行动计划（公开征求意见稿）》")
    b = folding.extract_doc_anchor("《国家数据基础设施建设行动计划》")
    assert a == "国家数据基础设施建设行动计划"
    assert a == b
    assert folding.extract_doc_anchor("《意见》") == ""
    assert folding.extract_doc_anchor("《公司法》") == ""
