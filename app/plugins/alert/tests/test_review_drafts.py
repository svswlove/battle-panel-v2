# -*- coding: utf-8 -*-
"""test_review_drafts.py · alert 插件复盘盯盘草案读取、去重隐藏与回放隔离单测"""
from __future__ import annotations

import datetime as dt
from app.plugins.alert import backend as alert_backend


class _StubCtx:
    def __init__(self, payload, replay=False):
        self._payload = payload
        self._replay = replay

    @property
    def sim(self):
        r = self._replay

        class _S:
            def is_replay(self):
                return r

        return _S()

    def output_read(self, plugin_id, name, default=None):
        if plugin_id == "review" and name == "alert_drafts_latest":
            return self._payload
        return default


def test_load_review_drafts_filters_and_dedups() -> None:
    today_iso = dt.date.today().strftime("%Y-%m-%d")
    payload = {
        "asof": today_iso,
        "drafts": [
            {"draft_id": "rv_1", "code": "000001.SH", "name": "上证指数", "type": "INDEX_PRICE_BELOW", "value": 3280.0, "ttl_days": 2},
            {"draft_id": "rv_2", "code": "300001.SZ", "name": "特锐德", "type": "PRICE_ABOVE", "value": 25.0, "ttl_days": 2},
            {"draft_id": "rv_bad_ti", "code": "881145.TI", "name": "电力", "type": "CHANGE_PCT", "value": 2.0},
            {"draft_id": "rv_bad_type", "code": "600000.SH", "name": "浦发", "type": "NO_SUCH_TYPE", "value": 10.0},
        ],
    }
    # 模拟 000001.SH 同规则已加入活跃预警 → 应自动去重隐藏
    existing = [{
        "dp_id": "AL-INDEX_PRICE_BELOW-000001.SH-3280",
        "kind": "INDEX_PRICE_BELOW",
        "enabled": True,
        "state": "MONITORING",
        "condition": {"terms": [{"code": "000001.SH", "value": 3280.0}]},
    }]
    out = alert_backend._load_review_drafts(_StubCtx(payload, replay=False), existing)
    assert len(out) == 1
    assert out[0]["draft_id"] == "rv_2"
    assert out[0]["type_cn"] == "突破价"

    # 回放态一律返回空列表
    assert alert_backend._load_review_drafts(_StubCtx(payload, replay=True), []) == []

    # 陈旧超过 4 天自动隐匿
    stale_payload = {**payload, "asof": "2020-01-01"}
    assert alert_backend._load_review_drafts(_StubCtx(stale_payload, replay=False), []) == []
