# -*- coding: utf-8 -*-
"""二轮收尾修复：未来复盘拦截、盘中门控 None 语义、复盘字典透传（不依赖 pyarrow）。"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from app.plugins.sim import dojo
from app.plugins.sim.env_live_gate import resolve_intraday_replay_gate
from app.plugins.sim.market_data import SimMarketData


def _review_md(tmp_path: Path, text: str) -> SimMarketData:
    (tmp_path / "日复盘 2026-12-04.md").write_text(text, encoding="utf-8")
    md = SimMarketData.__new__(SimMarketData)
    md._get_text_dir = lambda name: tmp_path if name == "daily_review" else None
    return md


def test_get_daily_review_blocks_note_written_after_trade_date(tmp_path: Path) -> None:
    md = _review_md(tmp_path, "> 写作日期：2026-12-07\n\n今日大盘走强，下次继续观察。\n")
    res = md.get_daily_review("20261204")
    assert res["found"] is True and res["future_filtered"] is True
    assert res["content"] == ""
    assert res["written_date"] == "2026-12-07"
    assert "已拦截" in res["notice"]


def test_get_daily_review_ignores_next_update_date_and_returns_same_day(tmp_path: Path) -> None:
    md = _review_md(tmp_path, "> 下次更新日期：2026-12-08\n\n当日复盘正文：情绪修复，关注主线。\n")
    res = md.get_daily_review("20261204")
    assert res["found"] is True and res["future_filtered"] is False
    assert "情绪修复" in res["content"]
    assert "notice" not in res


def test_resolve_intraday_gate_never_treats_limit_down_none_as_zero() -> None:
    md = MagicMock()
    md.get_breadth_880_replay.return_value = {"today": {"up": 45, "down": 55, "limit_up": 30, "limit_down": None}}
    sent = {"stage": "冰点", "zt_total": 12, "dt_total": 8}
    out_sent, cap, gate = resolve_intraday_replay_gate(md, "20261204", 1000, "冰点", sent, 20.0, "red")
    assert out_sent is sent and cap == 20.0 and gate == "red"
    # 正对照：真实跌停数存在（<=15）且涨停 >=25、涨比 >=0.42 才允许盘中修复
    md.get_breadth_880_replay.return_value = {"today": {"up": 45, "down": 55, "limit_up": 30, "limit_down": 10}}
    out_sent2, cap2, gate2 = resolve_intraday_replay_gate(md, "20261204", 1000, "冰点", sent, 20.0, "red")
    assert out_sent2["stage"] == "修复" and out_sent2["intraday_repair"] is True
    assert cap2 == 30.0 and gate2 == "yellow"


def test_review_dict_passes_future_filtered_and_notice() -> None:
    rev = {
        "found": True, "trade_date": "20261204", "content": "复" * 1500,
        "future_filtered": True, "notice": "该日复盘写于 2026-12-07，已拦截。",
        "filename": "日复盘 2026-12-04.md",
    }
    out = dojo._review_dict(rev)
    assert out["found"] is True and out["future_filtered"] is True
    assert out["notice"] == "该日复盘写于 2026-12-07，已拦截。"
    assert len(out["excerpt"]) == 1200
    assert "filename" not in out
    assert dojo._review_dict({"found": False, "trade_date": "20261204"})["future_filtered"] is False
    assert "notice" not in dojo._review_dict({"found": False, "trade_date": "20261204"})
