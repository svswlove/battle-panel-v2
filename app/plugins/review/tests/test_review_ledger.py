# -*- coding: utf-8 -*-
"""test_review_ledger.py · review 插件判断台账只读聚合与回放防前视掩码单测"""
from __future__ import annotations

import json
from pathlib import Path
from fastapi.testclient import TestClient

from app.core.main import app
from app.plugins.review import review_ledger


def test_ledger_summary_and_replay_masking(tmp_path: Path, monkeypatch) -> None:
    p = tmp_path / "hyp_ledger.json"
    p.write_text(json.dumps([
        {
            "id": "H20261209-1", "raised": "20261209", "due": "20261210",
            "claim": "消费延续", "test": "pct>0 且 d1>0",
            "status": "hit", "verified": "2026-12-10", "actual": "pct+1.2%", "error_type": None,
        },
        {
            "id": "H20261210-1", "raised": "20261210", "due": "20261211",
            "claim": "半导体延续", "test": "pct>0 且 d1>0",
            "status": "miss", "verified": "2026-12-11", "actual": "pct-2.1%", "error_type": "口径",
        },
        {
            "id": "H20261212-1", "raised": "20261212", "due": "20261214",
            "claim": "未来才立的假设", "test": "pct>0",
            "status": "pending", "verified": None, "actual": None, "error_type": None,
        },
    ], ensure_ascii=False), encoding="utf-8")

    # 1) 在 2026-12-11 视角：应看见 12-09(hit) 与 12-10(miss)，不看见 12-12 未来条目
    s11 = review_ledger.load_summary("20261211", path=p)
    assert s11["stats_30d"]["hit"] == 1
    assert s11["stats_30d"]["miss"] == 1
    assert s11["stats_30d"]["hit_rate_pct"] == 50.0
    assert s11["has_miss"] is True
    assert s11["pending_count"] == 0

    # 2) 在 2026-12-10 历史视角：H20261210-1 的 12-11 核销结果必须被掩码还原为 pending（防前视剧透！）
    s10 = review_ledger.load_summary("20261210", path=p)
    assert s10["stats_30d"]["hit"] == 1
    assert s10["stats_30d"]["miss"] == 0
    assert s10["pending_count"] == 1
    assert s10["pending"][0]["id"] == "H20261210-1"
    assert s10["has_miss"] is False


def test_review_ledger_http_endpoint() -> None:
    res = TestClient(app).get("/api/review_ledger.json")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert "stats_30d" in body and "pending" in body
