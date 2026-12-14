# -*- coding: utf-8 -*-
"""温度计轻快照生产脚本与编排器单测（东财龙虎榜去重聚合 + refresh_thermometer_snapshots）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.market_temp import dragon_market_daily as dmd
from tools.market_temp import refresh_thermometer_snapshots as rts


def test_dragon_aggregate_prefers_1day_over_3day_and_deduplicates_reasons():
    """同股同日同时上 1 日榜与 3 日榜时优先取 1 日榜；多条 1 日原因绝不重复加总。"""
    raw = [
        # 000409：同时有 1 日与 3 日榜，应取 1 日 7000 万而非 3 日 1.5 亿
        {
            "TRADE_DATE": "2026-12-14 00:00:00",
            "SECURITY_CODE": "000409",
            "BILLBOARD_NET_AMT": 70_000_000.0,
            "BILLBOARD_BUY_AMT": 120_000_000.0,
            "BILLBOARD_SELL_AMT": 50_000_000.0,
            "EXPLANATION": "日涨幅偏离值达到7%的前5只证券",
        },
        {
            "TRADE_DATE": "2026-12-14 00:00:00",
            "SECURITY_CODE": "000409",
            "BILLBOARD_NET_AMT": 150_000_000.0,
            "BILLBOARD_BUY_AMT": 220_000_000.0,
            "BILLBOARD_SELL_AMT": 70_000_000.0,
            "EXPLANATION": "连续三个交易日内，涨幅偏离值累计达到20%的证券",
        },
        # 002086：两条 1 日原因，只计一次 1 亿
        {
            "TRADE_DATE": "2026-12-14 00:00:00",
            "SECURITY_CODE": "002086",
            "BILLBOARD_NET_AMT": 100_000_000.0,
            "BILLBOARD_BUY_AMT": 150_000_000.0,
            "BILLBOARD_SELL_AMT": 50_000_000.0,
            "EXPLANATION": "日换手率达到20%的前5只证券",
        },
        {
            "TRADE_DATE": "2026-12-14 00:00:00",
            "SECURITY_CODE": "002086",
            "BILLBOARD_NET_AMT": 100_000_000.0,
            "BILLBOARD_BUY_AMT": 150_000_000.0,
            "BILLBOARD_SELL_AMT": 50_000_000.0,
            "EXPLANATION": "日涨幅偏离值达到7%的前5只证券",
        },
        # 002197：只有 3 日榜，回退保留 -2000 万
        {
            "TRADE_DATE": "2026-12-14 00:00:00",
            "SECURITY_CODE": "002197",
            "BILLBOARD_NET_AMT": -20_000_000.0,
            "BILLBOARD_BUY_AMT": 30_000_000.0,
            "BILLBOARD_SELL_AMT": 50_000_000.0,
            "EXPLANATION": "连续三个交易日内，跌幅偏离值累计达到20%的证券",
        },
    ]
    rows = dmd.aggregate_dragon_rows(raw)
    assert len(rows) == 1
    r = rows[0]
    assert r["date"] == "20261214"
    assert r["n"] == 3 and r["n_net"] == 3
    assert r["net_sum"] == pytest.approx(150_000_000.0)
    assert r["net_yi"] == pytest.approx(1.5)


def test_dragon_merge_series_overwrites_same_day_and_trims():
    existing = [{"date": f"202601{i:02d}", "net_sum": float(i)} for i in range(1, 6)]
    incoming = [{"date": "20260105", "net_sum": 99.0}, {"date": "20260106", "net_sum": 100.0}]
    merged = dmd.merge_series(existing, incoming, keep_max=4)
    assert [r["date"] for r in merged] == ["20260103", "20260104", "20260105", "20260106"]
    assert merged[2]["net_sum"] == 99.0


def test_refresh_thermometer_snapshots_only_missing_and_fault_isolation(tmp_path: Path, monkeypatch):
    """--only-missing 跳过已存在文件；外网单步失败标降级但不拖垮其余轻快照。"""
    ddir = tmp_path / "data"
    thm_dir = ddir / "panel_v2" / "thermometer"
    thm_dir.mkdir(parents=True, exist_ok=True)
    # 预先放入 index_880008_series.json
    (thm_dir / "index_880008_series.json").write_text(json.dumps({"meta": {}, "series": []}), encoding="utf-8")

    called = []

    def _fake_run(script: Path, args, *, data_dir: Path, timeout_s: float = 60.0):
        called.append(script.name)
        if script.name == "margin_market_daily.py":
            return 0, "ok margin"
        return 1, "mock network error"

    monkeypatch.setattr(rts, "_run_sub_script", _fake_run)
    res = rts.refresh_snapshots(ddir, only_missing=True, log=lambda *_: None)
    assert res["ok"] is True
    assert called == ["margin_market_daily.py", "dragon_market_daily.py"]
    by_key = {r["key"]: r["status"] for r in res["results"]}
    assert by_key == {
        "index_880008": "skipped",
        "margin_market": "ok",
        "dragon_market": "degraded",
    }
