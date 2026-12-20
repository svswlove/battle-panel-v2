# -*- coding: utf-8 -*-
"""score 插件：三大窗口态标签（高位长阴/放量滞涨/假突破阴）触发日提示文案测试（2026-12-19）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.score import backend as score  # noqa: E402


def _hint(row):
    entry, _card = score._row_to_hint(row)
    return entry


def _row(**kw):
    base = {"code6": "600001", "name": "测试股", "sector_code": "881101.TI", "sector_name": "半导体", "risk_flags": []}
    base.update(kw)
    return base


def test_win_tag_notes_ago0_ago2_and_no_date():
    # 1) 高位长阴：前 2 日 2026-12-15 触发·未收复
    e = _hint(_row(risk_flags=["高位放量长阴"], win_tag_meta={"s1": {"d": "2026-12-15", "ago": 2}}))
    assert ["bad", "高位长阴"] in e[2]
    assert "（前2日 2026-12-15 触发·未收复）" in e[4]
    assert "高位长阴（" not in e[4]  # 短徽章名保持不变

    # 2) 放量滞涨：当日触发
    e = _hint(_row(risk_flags=["高位放量滞涨"], win_tag_meta={"f4c": {"d": "2026-12-18", "ago": 0}}))
    assert ["bad", "放量滞涨"] in e[2]
    assert e[4].endswith("（当日触发）")
    assert "高位放量滞涨/长上影3日未收复(硬封顶64.9)（当日触发）" in e[4]

    # 3) 假突破阴：前 1 日触发且无日期 → 无日期文案
    e = _hint(_row(f17_yin34_locked_3d=True, win_tag_meta={"f17": {"d": "", "ago": 1}}))
    assert ["bad", "假突破阴"] in e[2]
    assert "60日高点突破口3/4阴量假突破(硬封顶64.9)（前1日触发·未收复）" in e[4]


def test_win_tag_meta_absent_or_string_compat():
    # 旧快照无 win_tag_meta：提示文案保持原样，不附注
    e = _hint(_row(risk_flags=["高位放量长阴"]))
    assert e[4] == "高位放量长阴出货风险"

    # win_tag_meta 为 JSON 字符串（极端序列化）也能解析
    e = _hint(_row(risk_flags=["高位放量滞涨"], win_tag_meta='{"f4c": {"d": "2026-12-17", "ago": 1}}'))
    assert "（前1日 2026-12-17 触发·未收复）" in e[4]

    # 非窗口态标签的规则保持原样（不误附注）
    e = _hint(_row(is_dead_fish=True, win_tag_meta={"s1": {"d": "2026-12-15", "ago": 2}}))
    assert ["bad", "低波死鱼"] in e[2]
    assert e[4] == "低波无趋势·短线低弹性(禁入S级)"


def test_low_vol_trend_warn_not_bad_and_tier_not_zero():
    # 低波稳爬（is_dead_fish + is_low_vol_trend）：不进 bad 红灯，不改 tier=0，只给 warn 提示
    e = _hint(_row(is_dead_fish=True, is_low_vol_trend=True, risk_flags=["低波稳爬"], sector_pinch="core"))
    assert ["bad", "低波死鱼"] not in e[2]
    assert ["warn", "低波稳爬"] in e[2]
    assert "低波趋势上行·短线低弹性(禁入S级)" in e[4]
    assert e[0] != 0

    # 旧快照（缺 is_low_vol_trend）：仍走 bad 路径（兼容）并更新详情文案
    e_old = _hint(_row(is_dead_fish=True, risk_flags=["低波死鱼"]))
    assert ["bad", "低波死鱼"] in e_old[2]
    assert e_old[0] == 0
    assert "低波无趋势·短线低弹性(禁入S级)" in e_old[4]
