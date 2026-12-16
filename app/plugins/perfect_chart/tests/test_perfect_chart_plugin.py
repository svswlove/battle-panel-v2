# -*- coding: utf-8 -*-
"""perfect_chart 插件契约测试：manifest / arch_guard / /meta / /rows / /map。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths  # noqa: E402
from app.core.arch_guard import scan_plugin_source  # noqa: E402
from app.core.contract import PluginContext, load_manifest  # noqa: E402
from app.plugins.perfect_chart import backend as pc_backend  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
BACKEND = PLUGIN_DIR / "backend.py"


def _pc_client() -> TestClient:
    app = FastAPI()
    ctx = PluginContext(load_manifest(PLUGIN_DIR))
    app.include_router(pc_backend.register(ctx), prefix="/api/p/perfect_chart")
    return TestClient(app)


def _fake_payload() -> dict:
    return {
        "meta": {
            "version": "pc_v1_20261213",
            "trained_on_gpu": "NVIDIA A100-SXM4-40GB",
            "generated_at": "2026-12-13 21:00:00",
            "asof": "2026-12-11",
            "elapsed_sec": 3.4,
            "universe_scored": 2,
            "volume_anchor": "V[t]/V[t-1] (zero MA5_VOL)",
            "strategies": ["B1", "B2", "B3", "BRICK", "NEEDLE"],
            "strategy_counts": {
                "B1": {"S": 1, "A": 0, "active": 1},
                "B2": {"S": 0, "A": 1, "active": 1},
                "B3": {"S": 0, "A": 0, "active": 0},
                "BRICK": {"S": 1, "A": 0, "active": 1},
                "NEEDLE": {"S": 0, "A": 0, "active": 0},
            },
            "resonance_candidates": 1,
        },
        "rows": [
            {
                "code6": "600366",
                "ts_code": "600366.SH",
                "name": "宁波韵升",
                "asof": "2026-12-11",
                "close": 13.27,
                "pct_chg": 0.45,
                "r_vol_1d": 0.62,
                "kdj_j": 12.4,
                "brick": 6.5,
                "best_strategy": "B1",
                "best_score": 88.2,
                "best_grade": "S",
                "active_strategies": ["B1", "BRICK"],
                "resonance_tags": ["B1×砖型图共振"],
                "confirmed_b1_date": "",
                "anchor_b2_date": "",
                "brick_sub_style": "横盘起跳砖",
                "dirty_flags": [],
                "dims_5d": {"趋势双线": 86.0, "N型关键位": 82.0, "逐日量能呼吸": 91.0, "K线干净度": 85.0, "无出货瑕疵": 100.0},
                "rulers": {
                    "B1": {"active": True, "score": 88.2, "grade": "S", "sub_prototype": "白线缩量回踩B1", "twins_top3": []},
                    "B2": {"active": False, "score": 21.0, "grade": "D", "sub_prototype": "标准放量确认B2", "twins_top3": []},
                    "B3": {"active": False, "score": 0.0, "grade": "D", "sub_prototype": "贴上沿缩量十字星B3", "twins_top3": []},
                    "BRICK": {"active": True, "score": 85.4, "grade": "S", "sub_prototype": "横盘起跳砖", "twins_top3": []},
                    "NEEDLE": {"active": False, "score": 18.0, "grade": "D", "sub_prototype": "45°主升缩量阴洗单针", "twins_top3": []},
                },
            },
            {
                "code6": "688799",
                "ts_code": "688799.SH",
                "name": "华纳药厂",
                "asof": "2026-12-11",
                "close": 58.68,
                "pct_chg": 6.20,
                "r_vol_1d": 1.85,
                "kdj_j": 48.0,
                "brick": 15.2,
                "best_strategy": "B2",
                "best_score": 81.5,
                "best_grade": "A",
                "active_strategies": ["B2"],
                "resonance_tags": ["B1→B2确认链"],
                "confirmed_b1_date": "2026-12-10",
                "anchor_b2_date": "",
                "brick_sub_style": "",
                "dirty_flags": [],
                "dims_5d": {"趋势双线": 80.0, "N型关键位": 78.0, "逐日量能呼吸": 84.0, "K线干净度": 88.0, "无出货瑕疵": 100.0},
                "rulers": {
                    "B1": {"active": False, "score": 20.0, "grade": "D", "sub_prototype": "白线缩量回踩B1", "twins_top3": []},
                    "B2": {"active": True, "score": 81.5, "grade": "A", "sub_prototype": "标准放量确认B2", "twins_top3": []},
                    "B3": {"active": False, "score": 0.0, "grade": "D", "sub_prototype": "贴上沿缩量十字星B3", "twins_top3": []},
                    "BRICK": {"active": False, "score": 30.0, "grade": "D", "sub_prototype": "横盘起跳砖", "twins_top3": []},
                    "NEEDLE": {"active": False, "score": 15.0, "grade": "D", "sub_prototype": "45°主升缩量阴洗单针", "twins_top3": []},
                },
            },
        ],
    }


@pytest.fixture()
def fake_out(tmp_path, monkeypatch):
    out = tmp_path / "panel_v2"
    (out / "perfect_chart").mkdir(parents=True)
    monkeypatch.setattr(paths, "OUT_DIR", out)
    return out


def test_manifest_and_arch_guard():
    m = load_manifest(PLUGIN_DIR)
    assert m.id == "perfect_chart"
    assert m.enabled is True
    raw = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
    assert raw["data"]["write"] == []
    assert raw["data"]["read"] == []
    assert raw["data"]["quotes"] is False
    # Static arch_guard check (no sqlite3/eltdx/forbidden core imports)
    src = BACKEND.read_text(encoding="utf-8")
    violations = scan_plugin_source(src, "app/plugins/perfect_chart/backend.py", "perfect_chart")
    assert not violations, f"arch_guard violations: {violations}"


def test_endpoints_when_missing(fake_out):
    client = _pc_client()
    r_meta = client.get("/api/p/perfect_chart/meta")
    assert r_meta.status_code == 200
    mb = r_meta.json()
    assert mb["available"] is False
    assert mb["refresh_script"] == "perfect_chart_refresh"
    assert "夏天-activity" not in str(mb.get("reason", ""))
    assert client.get("/api/p/perfect_chart/rows").status_code == 503
    assert client.get("/api/p/perfect_chart/map").status_code == 503


def test_endpoints_when_present(fake_out):
    (fake_out / "perfect_chart" / "latest.json").write_text(
        json.dumps(_fake_payload(), ensure_ascii=False), encoding="utf-8"
    )
    client = _pc_client()

    r_meta = client.get("/api/p/perfect_chart/meta")
    assert r_meta.status_code == 200
    mb = r_meta.json()
    assert mb["available"] is True
    assert mb["asof"] == "2026-12-11"
    assert mb["strategy_counts"]["B1"]["S"] == 1

    r_b1 = client.get("/api/p/perfect_chart/rows?strategy=B1&min_score=80")
    assert r_b1.status_code == 200
    b1_rows = r_b1.json()["rows"]
    assert len(b1_rows) == 1
    assert b1_rows[0]["code6"] == "600366"

    r_b2 = client.get("/api/p/perfect_chart/rows?strategy=B2&min_score=75")
    assert r_b2.status_code == 200
    b2_rows = r_b2.json()["rows"]
    assert len(b2_rows) == 1
    assert b2_rows[0]["code6"] == "688799"

    # Invalid strategy enum must return 400
    r_bad = client.get("/api/p/perfect_chart/rows?strategy=INVALID_RULER")
    assert r_bad.status_code == 400
    assert r_bad.json()["error"] == "invalid_strategy"
    assert b2_rows[0]["confirmed_b1_date"] == "2026-12-10"

    r_map = client.get("/api/p/perfect_chart/map")
    assert r_map.status_code == 200
    mp = r_map.json()
    assert mp["count"] == 2
    assert mp["map"]["600366"][0] == "B1"
    assert mp["map"]["600366"][9] == 0.62
    assert mp["protos"]["600366"]["B1"] == "白线缩量回踩B1"
    assert mp["protos"]["600366"]["BRICK"] == "横盘起跳砖"
    assert mp["res"]["600366"] == ["B1×砖型图共振"]

    r_badges = client.get("/api/p/perfect_chart/badges")
    assert r_badges.status_code == 200
    bg = r_badges.json()
    assert bg["ok"] is True and bg["available"] is True
    assert bg["count"] == 2
    assert bg["badges"]["600366"][0] == "B1"
    assert bg["badges"]["600366"][1] == 88.2
    assert bg["badges"]["600366"][3] == "白线缩量回踩B1"
    assert bg["res"]["688799"] == ["B1→B2确认链"]

    r_det = client.get("/api/p/perfect_chart/detail?code=600366.SH")
    assert r_det.status_code == 200
    det = r_det.json()
    assert det["ok"] is True and det["available"] is True
    assert det["code6"] == "600366"
    assert det["row"]["dims_5d"]["逐日量能呼吸"] == 91.0

    r_miss = client.get("/api/p/perfect_chart/detail?code=000001")
    assert r_miss.status_code == 200
    assert r_miss.json()["available"] is False


def test_badges_and_detail_when_missing(fake_out):
    client = _pc_client()
    r_bg = client.get("/api/p/perfect_chart/badges")
    assert r_bg.status_code == 200
    assert r_bg.json()["available"] is False
    r_det = client.get("/api/p/perfect_chart/detail?code=600366")
    assert r_det.status_code == 200
    assert r_det.json()["available"] is False


def test_ops_runner_perfect_chart_refresh_script():
    from tools import ops_runner

    cmd, cwd, timeout_s = ops_runner.check_script("perfect_chart_refresh")
    assert any("perfect_chart_engine.py" in str(a) for a in cmd)
    assert Path(cwd) == ROOT
    assert timeout_s >= 120
