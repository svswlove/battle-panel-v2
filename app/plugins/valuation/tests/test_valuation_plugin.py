# -*- coding: utf-8 -*-
"""估值卡契约与数据引擎测试（v0.3.0 原生四页估值面板 + ELTDX 主源 + 向后兼容 /view）。"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths  # noqa: E402
from app.core.contract import load_manifest  # noqa: E402
from app.plugins.valuation import backend as valuation  # noqa: E402
from tools.peg import eltdx_source  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
FRONTEND = PLUGIN_DIR / "frontend.js"
FRONTEND_DIR = PLUGIN_DIR / "frontend"
CORE_DIR = ROOT / "app" / "core"


def _valuation_app() -> FastAPI:
    app = FastAPI()
    app.include_router(valuation.register(ctx=None), prefix="/api/p/valuation")
    return app

TITLE = "<title>PEG 估值选股仪表盘 · 低估成长股雷达</title>"

SAMPLE_PAYLOAD = {
    "generated": {"date": "2026-12-14", "time": "16:05:00", "weekday": "周一"},
    "meta": {
        "report_period": "2026-09-30（2026年 三季报）",
        "report_period_short": "2026三季报",
        "quantile": {"q": 0.2, "threshold": 0.65, "n_valid": 2, "n_selected": 1},
        "peg_metrics": {"n_triple": 2, "spearman_1y_cagr": 0.91, "consistent_n": 2, "consistent_pct": 100.0},
        "neutral": {},
        "health": {"ELTDX一致预期": "正常"},
    },
    "pool": [
        {
            "code": "601138", "name": "工业富联", "industry": "消费电子",
            "price": 24.5, "change_pct": 1.2, "pe_ttm": 13.8, "pe_fwd": 11.2,
            "g_pct": 30.0, "cagr_fwd2y_pct": 26.0, "peg": 0.37, "peg_cagr": 0.43,
            "peg_cons": 0.43, "peg_consistent": True, "ind_pct": 10, "pe3y_pct": 22.0,
            "mcap_yi": 4800, "roe_pct": 21.2, "np_yoy_pct": 45.0,
            "eps_cur": 3.06, "eps_min": 2.82, "eps_max": 3.27, "analyst_count": 16,
            "data_ok": True, "score_total": 82.4, "score_grade": "A",
        }
    ],
    "market": {"idx": [{"name": "上证指数", "price": 3632.58, "chg": 0.1}], "width": {"up": 3743, "down": 1673, "strong_up": 51, "strong_dn": 15, "n": 5416}},
    "notices": [{"code": "601138", "name": "工业富联", "title": "回购进展公告", "date": "2026-12-12", "url": ""}],
    "reports": [{"code": "601138", "name": "工业富联", "title": "AI 服务器高增点评", "date": "2026-12-10", "rating": "买入", "analyst": "测试团队"}],
    "news": [],
    "revision": {"ok": True, "latest": "2026-12-14", "base_date": "2026-12-03", "report_period": "2026-09-30（2026年 三季报）", "dist": {"n": 1, "up": 1, "flat": 0, "down": 0, "up_pct": 100.0, "flat_pct": 0.0, "down_pct": 0.0, "median_pct": 2.1, "move_thr_pct": 0.5}, "industries": [], "up_top": [], "down_top": [], "neutral": {}},
}


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _fake_output(tmp_path: Path) -> Path:
    peg = tmp_path / "夏天-activity" / "工具" / "peg" / "output"
    peg.mkdir(parents=True)
    html_body = (
        "<!DOCTYPE html><html><head>" + TITLE + "</head><body>"
        "<script>window.__DATA__ = " + json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False) + ";\n</script>"
        "</body></html>"
    )
    (peg / "peg_dashboard.html").write_text(html_body, encoding="utf-8")
    (peg / "peg_latest.json").write_text(json.dumps(SAMPLE_PAYLOAD, ensure_ascii=False), encoding="utf-8")
    (peg / "peg_study_report.html").write_text("<html><body>study</body></html>", encoding="utf-8")
    (peg / "snapshots.csv").write_text("code,peg\n600519,0.8\n", encoding="utf-8")
    return peg


@pytest.fixture()
def fake_ws(tmp_path, monkeypatch):
    _fake_output(tmp_path)
    monkeypatch.setattr(paths, "SUMMER_TOOLS_DIR", tmp_path / "夏天-activity" / "工具")
    return tmp_path


# ---------------------------------------------------------------- manifest / 路由


def test_manifest_loads_and_declares_card():
    m = load_manifest(PLUGIN_DIR)
    assert m.id == "valuation"
    assert m.enabled is True
    assert m.version == "0.3.0"
    assert [c.id for c in m.frontend.cards] == ["valuation.main"]
    assert m.frontend.cards[0].title == "估值"
    assert m.frontend.cards[0].slot == "main"
    assert list(m.data_read) == []
    assert list(m.panel_read) == []
    assert list(m.json_read) == []
    assert m.quotes_read is False
    assert list(m.data_write) == []


def test_router_routes():
    router = valuation.register(ctx=None)
    assert isinstance(router, APIRouter)
    assert [r.path for r in router.routes] == ["/meta", "/data", "/view", "/files/{name:path}"]


# ---------------------------------------------------------------- 防回潮：core 不认识估值页


def test_core_has_no_peg_reference():
    offenders = {}
    for path in sorted(CORE_DIR.rglob("*.py")):
        src = path.read_text(encoding="utf-8", errors="replace")
        if "peg" in src.lower():
            offenders[str(path.relative_to(ROOT))] = [
                i + 1 for i, line in enumerate(src.splitlines()) if "peg" in line.lower()
            ]
    assert not offenders, "core 出现 peg 引用（托管应留在 app/plugins/valuation）：%s" % offenders


def test_core_mount_route_is_gone(fake_ws):
    app = _valuation_app()
    with TestClient(app) as client:
        res = client.get("/peg/peg_dashboard.html")
    assert res.status_code == 404


# ---------------------------------------------------------------- /meta & /data


def test_meta_missing_artifact_is_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "SUMMER_TOOLS_DIR", tmp_path / "nope")
    meta = valuation.build_meta()
    assert meta["ok"] is True
    assert meta["available"] is False
    assert "refresh_dashboard.ps1" in meta["reason"]
    assert meta["url"] == "/api/p/valuation/view"
    assert meta["data_url"] == "/api/p/valuation/data"


def test_meta_reports_stat_facts_only(fake_ws):
    html = fake_ws / "夏天-activity" / "工具" / "peg" / "output" / valuation.DASHBOARD_FILE
    os.utime(html, (1_700_000_000, 1_700_000_000))
    meta = valuation.build_meta()
    assert meta["available"] is True
    assert meta["file"] == "peg_dashboard.html"
    assert meta["url"] == "/api/p/valuation/view"
    assert meta["data_url"] == "/api/p/valuation/data"
    assert meta["refresh_script"] == "valuation_refresh"
    assert meta["size"] == html.stat().st_size
    assert meta["mtime"] == 1_700_000_000
    assert isinstance(meta["mtime"], int)
    assert meta["stale"] is True


def test_data_endpoint_priority_and_fallbacks(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "SUMMER_TOOLS_DIR", tmp_path / "夏天-activity" / "工具")
    out_dir = tmp_path / "夏天-activity" / "工具" / "peg" / "output"
    cache_dir = tmp_path / "夏天-activity" / "工具" / "peg" / "cache"
    out_dir.mkdir(parents=True)
    cache_dir.mkdir(parents=True)

    app = _valuation_app()
    with TestClient(app) as client:
        # 1. 全缺失 -> 503
        assert client.get("/api/p/valuation/data").status_code == 503

        # 2. 仅 HTML __DATA__ -> 从 HTML 提取
        html_doc = "<html><script>window.__DATA__ = " + json.dumps(SAMPLE_PAYLOAD) + ";\n</script></html>"
        (out_dir / "peg_dashboard.html").write_text(html_doc, encoding="utf-8")
        r_html = client.get("/api/p/valuation/data")
        assert r_html.status_code == 200
        assert r_html.json()["source"] == "peg_dashboard.html"
        assert r_html.json()["data"]["pool"][0]["code"] == "601138"

        # 3. cache/peg_data_*.json 优先于 HTML
        (cache_dir / "peg_data_2026-12-14.json").write_text(json.dumps(SAMPLE_PAYLOAD), encoding="utf-8")
        r_cache = client.get("/api/p/valuation/data")
        assert r_cache.status_code == 200
        assert r_cache.json()["source"] == "peg_data_2026-12-14.json"

        # 4. output/peg_latest.json 最高优先级
        (out_dir / "peg_latest.json").write_text(json.dumps(SAMPLE_PAYLOAD), encoding="utf-8")
        r_latest = client.get("/api/p/valuation/data")
        assert r_latest.status_code == 200
        assert r_latest.json()["source"] == "peg_latest.json"


# ---------------------------------------------------------------- /view & /files（向后兼容）


def test_view_serves_artifact_verbatim(fake_ws):
    app = _valuation_app()
    with TestClient(app) as client:
        res = client.get("/api/p/valuation/view")
    html = fake_ws / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html"
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert res.headers["cache-control"] == "no-cache, must-revalidate"
    assert len(res.content) == html.stat().st_size


def test_view_missing_returns_503_with_hint(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "SUMMER_TOOLS_DIR", tmp_path / "missing")
    app = _valuation_app()
    with TestClient(app) as client:
        res = client.get("/api/p/valuation/view")
    assert res.status_code == 503
    assert "refresh_dashboard.ps1" in res.json()["hint"]


def test_files_serves_sibling_html_and_blocks_traversal(fake_ws):
    app = _valuation_app()
    with TestClient(app) as client:
        assert client.get("/api/p/valuation/files/peg_study_report.html").status_code == 200
        assert client.get("/api/p/valuation/files/snapshots.csv").status_code == 404
        assert client.get("/api/p/valuation/files/%2e%2e%2f%2e%2e%2fapp%2fcore%2fmain.py").status_code == 404


# ---------------------------------------------------------------- 前端静态契约与主题零豁免


def test_valuation_frontend_zero_raw_colors_and_line_budget():
    files = [FRONTEND] + sorted(FRONTEND_DIR.glob("*.js"))
    assert len(files) >= 6
    assert not (FRONTEND_DIR / "skin.js").exists(), "旧 iframe skin.js 应已移除"
    for p in files:
        src = _read(p)
        lines = src.splitlines()
        assert len(lines) <= 600, f"{p.name} 超过 600 行: {len(lines)}"
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", src), f"{p.name} 含裸 hex"
        assert not re.search(r"\b(?:rgb|hsl)a?\(", src, flags=re.I), f"{p.name} 含裸 rgb/hsl"
        assert "::-webkit-scrollbar" not in src, f"{p.name} 不得私自覆写滚动条"
        assert "../daxiao" not in src, f"{p.name} 严禁跨插件源码 import"
        assert not re.search(r"\bfetch\s*\(", src), f"{p.name} 严禁裸 fetch"
        assert "window.confirm" not in src, f"{p.name} 严禁 window.confirm"


def test_frontend_native_architecture_and_refresh_contract():
    src = _read(FRONTEND)
    helpers_src = _read(FRONTEND_DIR / "helpers.js")
    for marker in (
        "valuation.main",
        "ctx.api.get('/meta')",
        "ctx.api.get('/data')",
        "/api/p/daxiao/latest",
        "ctx.api.post('/api/shell/run-script'",
        "baseMtime",
        "meta.mtime !== baseMtime",
        "REFRESH_TIMEOUT_S",
        "panel:open-kline",
        "panel:open-card",
        "panel:theme-change",
        "val-bar card pv-card",
        "val-frame-box card pv-card",
        "val-loading",
    ):
        assert marker in src, f"frontend.js 缺 {marker}"
    assert "成长低估池" in helpers_src and "行业估值走廊" in helpers_src and "预期修正雷达" in helpers_src
    assert "{ id: 'news'" not in helpers_src, "事件资讯 Tab 应已摘除"
    assert "<iframe" not in src.lower(), "原生四页估值面板不应再使用 iframe"
    be = _read(PLUGIN_DIR / "backend.py")
    assert "subprocess" not in be and "Popen(" not in be and "requests.post" not in be


# ---------------------------------------------------------------- ELTDX 数据源纯逻辑单测


def test_eltdx_source_digest_yoy_and_spread_parsing():
    rows = [
        {"T002": "2026-09-30", "T056": 2.04, "T064": 21.19, "T003": 9414e8, "T019": 403.7e8},
        {"T002": "2025-09-30", "T056": 1.13, "T064": 13.92, "T003": 6039e8, "T019": 224.8e8},
    ]
    parsed = eltdx_source._parse_digest_row_yoy(rows, "2026-09-30")
    assert parsed is not None
    assert parsed["eps_q"] == 2.04
    assert parsed["roe_pct"] == 21.2
    assert parsed["np_yoy_pct"] == pytest.approx(79.6, abs=0.2)
    assert parsed["rev_yoy_pct"] == pytest.approx(55.9, abs=0.2)

    mx_rows = [
        {"T012": 20261201, "T014": 3.20},
        {"T012": 20261115, "T014": 2.80},
        {"T012": 20240101, "T014": 9.99},  # 超过 180 天的旧预测必须被过滤
    ]
    emin, emax = eltdx_source._parse_ylycmx_spread(mx_rows, 20260614)
    assert (emin, emax) == (2.8, 3.2)

    fake_recs = [
        SimpleNamespace(bao_liu_2_raw_float=9.0, updated_date=SimpleNamespace(year=2026, month=10)),
        SimpleNamespace(bao_liu_2_raw_float=9.0, updated_date=SimpleNamespace(year=2026, month=10)),
    ]
    rp, label = eltdx_source._detect_quarter_from_records(fake_recs)
    assert rp == "2026-09-30"
    assert label == "2026-09-30（2026年 三季报）"


def test_valuation_node_unit_tests_pass():
    import shutil
    import subprocess

    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 .mjs 单测")
    mjs = PLUGIN_DIR / "tests" / "js" / "valuation_frontend.test.mjs"
    res = subprocess.run([node_bin, "--test", str(mjs)], capture_output=True, text=True)
    assert res.returncode == 0, f"valuation .mjs 单测失败:\n{res.stdout}\n{res.stderr}"
